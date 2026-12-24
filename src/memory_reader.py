"""シレン6（Steam 版）の持ち物の一覧を、ゲームのメモリから読む（試験中・読むだけ）。

書き換え・注入はしない（OpenProcess は読み取りと状態照会の権限だけ）。読み方は版ごとの表
data/memory_profiles/<ビルドID>.json にあり、GameAssembly.dll のハッシュが表と合う時だけ読む。

画面に見えている物だけを返す:
- 一覧が開いている時の、カーソルを当てた道具（と、サブメニューを開いた道具）
- 道具の表示名は、識別済みなら本当の名前、名前を付けた物は付けた名前、未識別で名前なしは None
- 未識別の道具の本当の道具番号・正体は返さない（呼び出し側の候補計算に渡らないように、ここで落とす）

読み方の調べた記録は C:/claude-workspace/siren/knowledge/memory-read/findings.md（このプロジェクトの外）。
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import hashlib
import json
import re
import struct
from dataclasses import dataclass, replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROFILE_DIR = ROOT / "data" / "memory_profiles"
NAMES_PATH = ROOT / "data" / "memory_item_names.json"
EXE_NAME = "ShirenTheWanderer6.exe"
MODULE_NAME = "GameAssembly.dll"

PROCESS_VM_READ = 0x0010
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SYNCHRONIZE = 0x00100000
TH32CS_SNAPPROCESS = 0x2
TH32CS_SNAPMODULE = 0x8
TH32CS_SNAPMODULE32 = 0x10
WAIT_TIMEOUT = 0x102
INVALID_HANDLE = ctypes.c_void_p(-1).value


@dataclass(frozen=True)
class VisibleItem:
    """画面に見えている道具。category は helper の種類名（buki・tate・udewa・kusa・makimono・tue・tubo・okou など）。"""

    category: str | None
    display_name: str | None  # 識別済み: 本当の名前／名前を付けた: 付けた名前／未識別で名前なし: None
    identified: bool
    named: bool
    value: int | None  # 矢・石の本数だけ（ほかは画面に出ないことがあるので None）
    fake_named: bool = False  # 未識別で、画面には偽の名前で出ている（偽の名前の番号が付いている）


@dataclass(frozen=True)
class PanelText:
    """説明欄に今描いている文字（OCR を通さず、ゲームが描いた文字そのもの）。"""

    name: str  # アイコン（私用領域の文字）を除いた名前（例: 「封印の杖[-4]」）
    icons: tuple[int, ...]  # 名前の前のアイコンの文字番号（種類・未識別の印など）
    label: str  # 「売値」「買値」、店でない時は空
    price: int | None  # 値段の数字（出ていない・書式が合わない時は None）
    price_text: str = ""  # 値段の欄に描いている文字そのもの（2回読みの比べに使う）
    from_row: bool = False  # 値段を説明欄でなく一覧の行の右（手に持った店の品物の買値）から読んだ
    jinki: bool = False  # 名前の前に神器（青・金）のアイコンが出ている（値段の決まりが普通の武器・盾と違う）


@dataclass(frozen=True)
class InventoryView:
    list_open: bool
    cursor: VisibleItem | None
    submenu: VisibleItem | None
    panel: PanelText | None = None  # 一覧が開いている時の説明欄
    floor_name: str | None = None  # 足元の欄（サブメニュー）の名前
    floor_price: int | None = None  # 足元の欄の値段（店の品物の時）
    floor_jinki: bool = False  # 足元の品物の名前の前に神器のアイコンが出ている
    place_name: str | None = None  # 画面左上に出ている場所の名前（ダンジョン名・宿場町の名前など）


class MemoryReadError(RuntimeError):
    """読めない理由（ゲームが無い・版が違う・起点に届かない）。呼び出し側は候補を出さずに理由を出す。"""


class _Kernel:
    def __init__(self):
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wt.HANDLE
        k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
        k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        k32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
        self.k32 = k32


class _ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
        ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD),
        ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD),
        ("szExeFile", wt.WCHAR * 260),
    ]


class _ModuleEntry(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD), ("th32ModuleID", wt.DWORD), ("th32ProcessID", wt.DWORD),
        ("GlblcntUsage", wt.DWORD), ("ProccntUsage", wt.DWORD), ("modBaseAddr", ctypes.c_void_p),
        ("modBaseSize", wt.DWORD), ("hModule", wt.HMODULE), ("szModule", wt.WCHAR * 256),
        ("szExePath", wt.WCHAR * 260),
    ]


class ShirenMemoryReader:
    """ゲームのプロセスを1回開いて使い回す。ゲームが終わったら閉じて、次の呼び出しで開き直す。"""

    def __init__(self, profile_dir: Path = PROFILE_DIR, names_path: Path = NAMES_PATH):
        self._kernel = _Kernel().k32
        self._profiles = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(profile_dir.glob("*.json"))]
        self._names = json.loads(names_path.read_text(encoding="utf-8")) if names_path.exists() else {}
        self._handle = None
        self._pid = None
        self._base = None
        self._profile = None
        self._class_names: dict[int, str] = {}

    # --- プロセス ---------------------------------------------------------------

    def close(self):
        if self._handle:
            self._kernel.CloseHandle(self._handle)
        self._handle = self._pid = self._base = self._profile = None
        self._class_names = {}

    def _alive(self) -> bool:
        return bool(self._handle) and self._kernel.WaitForSingleObject(self._handle, 0) == WAIT_TIMEOUT

    def _attach(self):
        if self._alive():
            return
        self.close()
        pid = self._find_pid()
        if not pid:
            raise MemoryReadError("ゲームが動いていない")
        if getattr(self, "_rejected_pid", None) == pid:
            # 版が合わなかった同じプロセスは、開き直さず・ハッシュも取り直さない
            raise MemoryReadError("ゲームの版が読み方の表に無い（更新された可能性）")
        handle = self._kernel.OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, pid)
        if not handle:
            raise MemoryReadError(f"ゲームを開けない（エラー {ctypes.get_last_error()}）")
        base, path = self._find_module(pid)
        if not base:
            self._kernel.CloseHandle(handle)
            raise MemoryReadError("GameAssembly.dll が見つからない")
        try:
            digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        except OSError as exc:
            self._kernel.CloseHandle(handle)
            raise MemoryReadError(f"GameAssembly.dll を読めない（{exc}）") from exc
        profile = next((p for p in self._profiles if p.get("game_assembly_sha256") == digest), None)
        if profile is None:
            self._kernel.CloseHandle(handle)
            self._rejected_pid = pid
            raise MemoryReadError("ゲームの版が読み方の表に無い（更新された可能性）")
        self._handle, self._pid, self._base, self._profile = handle, pid, base, profile

    def _find_pid(self):
        snap = self._kernel.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or snap == INVALID_HANDLE:
            raise MemoryReadError("プロセスの一覧を取れない")
        entry = _ProcessEntry()
        entry.dwSize = ctypes.sizeof(entry)
        try:
            ok = self._kernel.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                if entry.szExeFile.lower() == EXE_NAME.lower():
                    return entry.th32ProcessID
                ok = self._kernel.Process32NextW(snap, ctypes.byref(entry))
        finally:
            self._kernel.CloseHandle(snap)
        return None

    def _find_module(self, pid):
        snap = self._kernel.CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, pid)
        if not snap or snap == INVALID_HANDLE:
            return None, None
        entry = _ModuleEntry()
        entry.dwSize = ctypes.sizeof(entry)
        try:
            ok = self._kernel.Module32FirstW(snap, ctypes.byref(entry))
            while ok:
                if entry.szModule.lower() == MODULE_NAME.lower():
                    return entry.modBaseAddr, entry.szExePath
                ok = self._kernel.Module32NextW(snap, ctypes.byref(entry))
        finally:
            self._kernel.CloseHandle(snap)
        return None, None

    # --- 読み取り ---------------------------------------------------------------

    def _read(self, address, size):
        if not address or address < 0x10000:
            return None
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t()
        if not self._kernel.ReadProcessMemory(self._handle, ctypes.c_void_p(address), buf, size, ctypes.byref(got)) or got.value != size:
            return None
        return buf.raw

    def _ptr(self, address):
        raw = self._read(address, 8)
        return struct.unpack("<Q", raw)[0] if raw else None

    def _i32(self, address):
        raw = self._read(address, 4)
        return struct.unpack("<i", raw)[0] if raw else None

    def _follow(self, start, offsets):
        address = start
        for offset in offsets:
            if not address:
                return None
            address = self._ptr(address + offset)
        return address

    def _class_name(self, obj):
        klass = self._ptr(obj)
        if not klass:
            return None
        if klass not in self._class_names:
            name_ptr = self._ptr(klass + self._profile["il2cpp"]["class_name"])
            raw = self._read(name_ptr, 64) if name_ptr else None
            self._class_names[klass] = raw.split(b"\0")[0].decode("latin-1") if raw else ""
        return self._class_names[klass] or None

    def _string(self, address):
        if not address:
            return None
        length = self._i32(address + 0x10)
        if length is None or not 0 <= length <= 64:
            return None
        raw = self._read(address + 0x14, length * 2)
        return raw.decode("utf-16-le", "replace") if raw else None

    def _statics(self, typeinfo_rva):
        klass = self._ptr(self._base + typeinfo_rva)
        return self._ptr(klass + self._profile["il2cpp"]["static_fields"]) if klass else None

    def _item_manager(self):
        registry = self._profile["registry"]
        statics = self._statics(self._profile["typeinfo"]["GeneralToolbox"])
        table = self._ptr(statics + registry["instances"]) if statics else None
        entries = self._ptr(table + 0x18) if table else None
        count = self._i32(table + 0x20) if table else None
        if not entries or count is None or not 0 <= count <= 256:
            return None
        for index in range(count):
            raw = self._read(entries + 0x20 + registry["entry_size"] * index, registry["entry_size"])
            if not raw:
                continue
            hash_code, _next, _key, value = struct.unpack("<iiQQ", raw)
            if hash_code >= 0 and value and self._class_name(value) == registry["item_manager_class"]:
                return value
        return None

    def _kind_info(self, manager, item_id, category):
        """道具番号ごとの表（識別済みか・付けた名前）。(表示名, 識別済みか, 名前を付けたか) を返す。"""
        kinds = self._ptr(manager + self._profile["item_manager"]["kinds"]) if manager else None
        entries = self._ptr(kinds + 0x18) if kinds else None
        count = self._i32(kinds + 0x20) if kinds else None
        if not entries or count is None or not 0 <= count <= 4096:
            return None
        layout = self._profile["kind_info"]
        raw_all = self._read(entries + 0x20, 24 * count)
        if raw_all is None:
            # 表を読めない時は識別済みかが分からないので、何も返さない（未識別を識別済みと取り違えないため）
            return None
        for index in range(count):
            hash_code, _next, key, _pad, value = struct.unpack_from("<iiIiQ", raw_all, 24 * index)
            if hash_code < 0 or key != item_id:
                continue
            ids_raw = self._read(value + layout["fake_name_id"], layout["identified_id"] - layout["fake_name_id"] + 4)
            if ids_raw is None:
                return None
            fake_id = struct.unpack_from("<I", ids_raw, 0)[0]
            # 識別済みは偽の名前の番号が 0 の時だけ（使って識別した・はじめから識別済みの種類は偽の名前を持たない）。
            # +0x20 の番号は「名前を付ける一覧で選んだ道具の番号」で、正しい名前を選ぶと自分の番号になる。
            # これを識別済みと読むと、付けた名前が当たっているかを先に教えてしまう（2026-12-24 本人が一覧から
            # しあわせの腕輪と付けたら白い名前・候補 1 つになった）ので使わない
            identified = fake_id == 0
            text = self._string(self._ptr(value + layout["display_name"]))
            return text, identified, bool(text) and not identified, not identified
        # 表に無い道具は、識別の無い種類（矢・石・食料・ギタンなど）だけ識別済みとして扱う。ほかは分からないので返さない
        if category in self._profile.get("always_identified", ("ya_ishi", "food", "gitan", "momoman")):
            return None, True, False, False
        return None

    def read_kind_marks(self):
        """この冒険で識別済みの種類の名前と、名前を付けた（命名済み）名前を返す。(識別済みの名前の集合, 付けた名前の集合)。

        どちらもプレイヤーの画面で分かること（識別済みの種類・自分で付けた名前）だけで、
        未識別の道具がどの種類かは渡さない。読めない時は MemoryReadError。
        """
        self._attach()
        manager = self._item_manager()
        kinds = self._ptr(manager + self._profile["item_manager"]["kinds"]) if manager else None
        entries = self._ptr(kinds + 0x18) if kinds else None
        count = self._i32(kinds + 0x20) if kinds else None
        if not entries or count is None or not 0 <= count <= 4096:
            raise MemoryReadError("道具の種類の表に届かない")
        raw_all = self._read(entries + 0x20, 24 * count)
        if raw_all is None:
            raise MemoryReadError("道具の種類の表を読めない")
        layout = self._profile["kind_info"]
        identified, named = set(), set()
        for index in range(count):
            hash_code, _next, key, _pad, value = struct.unpack_from("<iiIiQ", raw_all, 24 * index)
            if hash_code < 0 or not value:
                continue
            start = layout["fake_name_id"]
            raw = self._read(value + start, layout["identified_id"] - start + 4)
            if raw is None:
                # 1 件でも読めなければ、識別済みを並べ損ねる（灰色にならず上に出る）ので全体を読めない扱いにする
                raise MemoryReadError("道具の種類の表の項目を読めない")
            fake_id = struct.unpack_from("<I", raw, 0)[0]
            if fake_id == 0:
                name = self._names.get(str(key))
                if name:
                    identified.add(name)
                continue
            text = self._string(struct.unpack_from("<Q", raw, layout["display_name"] - start)[0])
            if text:
                named.add(text.strip())
        return identified, named

    def _visible(self, manager, item):
        layout = self._profile["item"]
        raw = self._read(item, 0x48)
        if not raw:
            return None
        item_id = struct.unpack_from("<I", raw, layout["id"])[0]
        category = self._profile["item_classes"].get(self._class_name(item) or "")
        info = self._kind_info(manager, item_id, category)
        if info is None:
            return None
        text, identified, named, fake_named = info
        if identified:
            name = self._names.get(str(item_id)) or text
            # 画面にいつも数字が出る種類（矢・石の本数）だけ値を返す。
            # 杖の残り回数・壺の容量・武器と盾の強化値は、種類が分かっていても画面に [?] や未表示のことがあり、
            # 内部の値は本当の数なので返さない（画面の表示を読む方法が分かるまで）
            value = struct.unpack_from("<i", raw, layout["value"])[0] if category == "ya_ishi" else None
        else:
            # 未識別: 本当の道具番号・名前・値は渡さない
            name, value = (text if named else None), None
        return VisibleItem(category=category, display_name=name, identified=identified, named=named, value=value, fake_named=fake_named)

    def _panel_belongs_to(self, manager, item, cursor, panel):
        """説明欄の名前が、一覧のカーソルの道具のものか。

        説明欄は店の外では書き換わらず、店で最後に見た道具の名前と値段を残す。カーソルの道具の
        画面に出る名前が分かる時（識別済み・名前を付けた・武器と盾）だけ照らし、違えば説明欄を使わない。
        未識別で名前の無い道具は照らせないので、そのまま使う。
        """
        base = re.sub(r"(?:[+-]\d+|\[[^\]]*\]|\d+個)$", "", panel.name or "").strip()
        expected = cursor.display_name if cursor and (cursor.identified or cursor.named) else None
        if expected is None and cursor and cursor.category in ("buki", "tate"):
            # 武器・盾の名前はいつも画面に出ているので、照らすためだけに道具番号から名前を引く（外へは渡さない）
            raw = self._read(item + self._profile["item"]["id"], 4)
            expected = self._names.get(str(struct.unpack("<I", raw)[0])) if raw else None
        if expected is None and cursor and cursor.fake_named and not cursor.named and base in set(self._names.values()):
            # 画面には偽の名前で出ている道具なのに、説明欄が本当の道具名を描いている＝別の道具の説明欄（手帳など）
            return False
        return expected is None or base == expected

    def _is_jinki_icon(self, icons):
        """名前の前のアイコンが神器（武器・盾の、普通とは別のアイコン。2026-12-24 秘剣カブラステギ・螺旋風魔の盾・トドよけの盾で確かめた）か。"""
        return bool(icons) and icons[0] in set(self._profile.get("jinki_icons", ()))

    def _cursor_item(self, listing):
        """一覧のカーソルの行の道具。"""
        layout = self._profile["list"]
        rows = self._ptr(listing + layout["rows"])
        index = self._i32(listing + layout["index"])
        size = self._i32(rows + 0x18) if rows else None
        if not rows or index is None or size is None or not 0 <= index < size:
            return None
        row = self._ptr(rows + 0x20 + 8 * index)
        return self._ptr(row + layout["row_item"]) if row else None

    def _row_view(self, listing, item):
        """一覧で、その道具を描いている行の見た目（画面に出ている行だけ）。"""
        layout = self._profile["list"]
        if "views" not in layout:
            return None
        views = self._ptr(listing + layout["views"])
        array = self._ptr(views + 0x10) if views else None
        size = self._i32(views + 0x18) if views else None
        if not array or size is None or not 0 <= size <= 64:
            return None
        raw = self._read(array + 0x20, 8 * size) or b""
        for index in range(len(raw) // 8):
            view = struct.unpack_from("<Q", raw, 8 * index)[0]
            if view and self._ptr(view + layout["view_item"]) == item:
                return view
        return None

    def _row_name(self, listing, item):
        """一覧で、その道具の行に描いている名前（アイコンを除く）。"""
        view = self._row_view(listing, item)
        key = self._profile["list"].get("view_name")
        text = self._tmp_chars(self._ptr(view + key)) if view and key else None
        return "".join(c for c in text if not 0xE000 <= ord(c) <= 0xF8FF).strip() if text else None

    def _row_price_text(self, listing, item):
        """一覧で、その道具の行の右に描いている値段の文字（払っていない店の品物の買値）。見つからなければ None。"""
        view = self._row_view(listing, item)
        text = self._tmp_chars(self._ptr(view + self._profile["list"]["view_price"])) if view else None
        return "".join(c for c in text if not 0xE000 <= ord(c) <= 0xF8FF).strip() if text else None

    def _is_unpaid(self, item):
        """店の品物をまだ払わずに持っている道具か（道具の印の並び BitArray の 7 番目。2026-12-24 手に持った店の品物 5 つだけが立っていた）。

        この道具では画面に売値の欄が出ず（一覧の右に買値が出る）、説明欄の値段は前の道具のまま残る。
        読めない時は True（説明欄を使わない側）にする。
        """
        layout = self._profile["item"]
        if "flags" not in layout:
            return False
        bits = self._ptr(item + layout["flags"])
        words = self._ptr(bits + 0x10) if bits else None
        length = self._i32(bits + 0x18) if bits else None
        bit = layout["unpaid_bit"]
        if not words or length is None or not bit < length:
            return True
        raw = self._read(words + 0x20 + 4 * (bit // 32), 4)
        if raw is None:
            return True
        return bool(struct.unpack("<I", raw)[0] >> (bit % 32) & 1)

    def _tmp_visible(self, tmp):
        """TextMeshPro の文字が画面に見えているか（濃さが 0 より大きいか）。

        2026-12-24 宿場町で印の窓が出ている時、名前は 1.0、売値・値段・説明は 0.0。店で値段が出ていた時の値段は 0.75。
        濃さの置き場が無いプロファイル・読めない時は見えている扱い（今までどおり）。
        """
        key = self._profile["tmp"].get("alpha")
        if key is None or not tmp:
            return True
        raw = self._read(tmp + key, 4)
        return raw is None or struct.unpack("<f", raw)[0] > 0.0

    def _tmp_chars(self, tmp):
        """TextMeshPro が実際に描いている文字（m_textInfo の characterInfo）。"""
        layout = self._profile["tmp"]
        info = self._ptr(tmp + layout["text_info"]) if tmp else None
        count = self._i32(info + layout["count"]) if info else None
        chars = self._ptr(info + layout["chars"]) if info else None
        if not chars or count is None or not 0 <= count <= 256:
            return None
        size = layout["char_size"]
        raw = self._read(chars + 0x20, size * count) if count else b""
        if raw is None:
            return None
        return "".join(chr(struct.unpack_from("<H", raw, size * i)[0]) for i in range(count))

    def _panel(self, screen):
        layout = self._profile.get("detail_panel")
        panel = self._follow(screen, layout["path"]) if layout else None
        if not panel:
            return None
        name = self._tmp_chars(self._ptr(panel + layout["name"]))
        label = self._tmp_chars(self._ptr(panel + layout["label"]))
        price_text = self._tmp_chars(self._ptr(panel + layout["price"]))
        if name is None or label is None or price_text is None:
            return None
        icons = tuple(ord(c) for c in name if 0xE000 <= ord(c) <= 0xF8FF)
        visible = "".join(c for c in name if not 0xE000 <= ord(c) <= 0xF8FF).strip()
        shown = "".join(c for c in price_text if not 0xE000 <= ord(c) <= 0xF8FF).strip()
        # 書式が「1,234」「25」の形の時だけ値段にする（「,160」のような欠けた描き方は使わない）
        price = int(shown.replace(",", "")) if re.fullmatch(r"\d{1,3}(,\d{3})*|\d+", shown) else None
        if not self._tmp_visible(self._ptr(panel + layout["price"])):
            # 値段の文字が画面に見えていない（店の外・印の窓が出ている時など）。文字は前の道具のまま残っているので使わない
            price = None
        return PanelText(
            name=visible, icons=icons, label=label.strip(), price=price, price_text=shown, jinki=self._is_jinki_icon(icons)
        )

    def _floor_menu(self, screen, submenu_item):
        """足元の窓（店の品物の上で決定した時の「足元」の窓）に描いている名前と値段。

        足元の窓は持ち物と同じ作りの一覧で、行に画面どおりの名前（強化値も含む）と値段を描いている。
        サブメニューの道具の行だけを読む（前に開いた時の行が残っていても、道具が違えば読まない）。
        """
        layout = self._profile.get("floor_menu")
        listing = self._follow(screen, layout["list"]) if layout and submenu_item else None
        if not listing:
            return None, None, False
        view = self._row_view(listing, submenu_item)
        text = self._tmp_chars(self._ptr(view + self._profile["list"]["view_name"])) if view else None
        name = "".join(c for c in text if not 0xE000 <= ord(c) <= 0xF8FF).strip() if text else None
        icons = tuple(ord(c) for c in text if 0xE000 <= ord(c) <= 0xF8FF) if text else ()
        price_text = self._row_price_text(listing, submenu_item)
        if not name or not price_text or not re.fullmatch(r"\d{1,3}(,\d{3})*|\d+", price_text):
            return None, None, False
        price = int(price_text.replace(",", ""))
        return (name, price, self._is_jinki_icon(icons)) if price > 0 else (None, None, False)

    def _read_once(self):
        screen = self._ptr(self._statics(self._profile["typeinfo"]["dsj_GeneralScreen"]) or 0)
        if not screen:
            raise MemoryReadError("画面の起点に届かない")
        manager = self._item_manager()
        if not manager:
            raise MemoryReadError("道具の管理役に届かない")
        layout = self._profile["list"]
        listing = self._follow(screen, self._profile["screen"]["list"])
        closed = self._i32(listing + layout["closed_flag"]) if listing else None
        list_open = closed == 0
        # 壺の中の一覧（持ち物の一覧の右に開く）。持ち物の一覧で壺にカーソルを当てただけでも開くので、
        # 開いているだけではどちらにカーソルがあるか決まらない。説明欄の名前と同じ名前を行に描いている方の
        # カーソルを今見ている道具にする（どちらとも合わない時は持ち物の一覧）
        panel = self._panel(screen) if list_open else None
        choices = []
        pot_path = self._profile["screen"].get("pot_list")
        pot_listing = self._follow(screen, pot_path) if pot_path and list_open else None
        if pot_listing and self._i32(pot_listing + layout["closed_flag"]) == 0:
            choices.append(pot_listing)
        choices.append(listing)
        cursor = None
        cursor_item = None
        if list_open:
            picked = None
            for candidate in choices:
                item = self._cursor_item(candidate)
                if item and panel is not None and self._row_name(candidate, item) == panel.name:
                    picked = (candidate, item)
                    break
            if picked is None:
                picked = (listing, self._cursor_item(listing))
            listing, cursor_item = picked
            cursor = self._visible(manager, cursor_item) if cursor_item else None

        submenu_item = self._follow(screen, self._profile["screen"]["submenu"])
        submenu = self._visible(manager, submenu_item) if submenu_item else None
        # 説明欄は、一覧が開いている時と、足元の窓（一覧は閉じてサブメニューだけ開いている）の時に読む
        if not list_open:
            panel = self._panel(screen) if submenu_item else None
        floor_name, floor_price, floor_jinki = (None, None, False)
        if submenu_item and not list_open and submenu and submenu.category:
            # 足元が道具の時だけ（階段などの上でも足元の窓は開き、行の値段の欄には前の品物の値段が残っている）
            floor_name, floor_price, floor_jinki = self._floor_menu(screen, submenu_item)
        if not list_open:
            panel = None
        elif panel is not None and cursor_item and self._is_unpaid(cursor_item):
            # 手に持った店の品物は、売値の欄が画面に出ず、説明欄の値段は前の道具のまま（2026-12-24 水斬りの剣「+29」）。
            # 画面では一覧のその行の右に買値が出ているので、行の値段を読む。名前は説明欄（名前は書き換わる）
            price_text = self._row_price_text(listing, cursor_item)
            if price_text is None or not self._panel_belongs_to(manager, cursor_item, cursor, panel):
                panel = None
            else:
                price = int(price_text.replace(",", "")) if re.fullmatch(r"\d{1,3}(,\d{3})*|\d+", price_text) else None
                panel = replace(panel, label="買値", price=price, price_text=price_text, from_row=True) if price else None
        elif panel is not None and cursor_item and not self._panel_belongs_to(manager, cursor_item, cursor, panel):
            panel = None
        place_path = self._profile["screen"].get("place_name")
        place_text = self._tmp_chars(self._follow(screen, place_path)) if place_path else None
        place_name = "".join(c for c in place_text if not 0xE000 <= ord(c) <= 0xF8FF).strip() if place_text else None
        return InventoryView(place_name=place_name or None, list_open=list_open, cursor=cursor, submenu=submenu, panel=panel, floor_name=floor_name, floor_price=floor_price, floor_jinki=floor_jinki)

    def read_inventory_view(self) -> InventoryView:
        """2 回読んで同じ時だけ返す。途中で変わった時は MemoryReadError（呼び出し側は次の回に読む）。"""
        self._attach()
        first = self._read_once()
        second = self._read_once()
        if first != second:
            raise MemoryReadError("読んでいる途中で画面が変わった")
        return first
