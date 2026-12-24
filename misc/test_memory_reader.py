"""src/memory_reader.py の試験。ゲームは使わず、偽のメモリ（アドレス→バイト列）で確かめる。

壊して試す: ゲームが無い・版が違う・途中で変わった・一覧が閉じている・行番号が範囲外・未識別の正体を渡さない。
実行: .venv-win/Scripts/python.exe -m unittest misc.test_memory_reader
"""

import struct
import unittest

from src.memory_reader import InventoryView, MemoryReadError, ShirenMemoryReader

PROFILE = {
    "game_assembly_sha256": "x",
    "typeinfo": {"GeneralToolbox": 0x100, "dsj_GeneralScreen": 0x200, "ItemBag": 0x300},
    "il2cpp": {"static_fields": 0xB8, "class_name": 0x10},
    "registry": {"instances": 0x08, "entry_size": 24, "item_manager_class": "ItemManagerSingleton"},
    "item_manager": {"items": 0x20, "kinds": 0x60},
    "kind_info": {"fake_name_id": 0x10, "display_name": 0x18, "identified_id": 0x20},
    "item": {"id": 0x10, "flags": 0x20, "unpaid_bit": 7, "coord": 0x28, "base": 0x3C, "value": 0x40},
    "screen": {"submenu": [0x98, 0x60, 0x40, 0x28], "list": [0x98, 0x60, 0x10], "pot_list": [0x98, 0x68, 0x10]},
    "list": {"closed_flag": 0x28, "index": 0x70, "rows": 0xB8, "row_item": 0x40, "views": 0x60, "view_item": 0x50, "view_price": 0x60, "view_name": 0x58},
    "item_classes": {"ItemWand": "tue", "ItemBracelet": "udewa", "ItemWeapon": "buki"},
    "detail_panel": {"path": [0x98, 0x78, 0x28], "name": 0x40, "label": 0x60, "price": 0x68},
    "tmp": {"text_info": 0x370, "count": 0x18, "chars": 0x38, "char_size": 0x178},
    "floor_menu": {"path": [0x98, 0x70, 0x10, 0xC8], "pool_path": [0x170, 0x10, 0xA8, 0xB8], "item": 0xA8, "price": 0xD0},
}
BASE = 0x10_0000_0000
WAND_ID, RING_ID = 201393262, 712966458


class FakeMemory:
    def __init__(self):
        self.mem = {}
        self.next = 0x20_0000_0000

    def alloc(self, size=0x200):
        address = self.next
        self.next += 0x1000
        self.mem[address] = bytearray(size)
        return address

    def put(self, address, fmt, *values):
        for start, buf in self.mem.items():
            if start <= address < start + len(buf):
                struct.pack_into(fmt, buf, address - start, *values)
                return
        raise KeyError(hex(address))

    def read(self, address, size):
        for start, buf in self.mem.items():
            if start <= address and address + size <= start + len(buf):
                return bytes(buf[address - start: address - start + size])
        return None


def build(pot_row_name=None, pot_closed=None, ring_chosen_id=None, first_row_price=None, first_unpaid=False, first_class="ItemWand", identified_ring=False, ring_name="", ring_fake_id=None, closed=0, index=0, rows=2, panel=("\ue11f混乱草", "売値", "\ue11e25"), floor=None):
    m = FakeMemory()
    m.mem[BASE] = bytearray(0x400)

    def klass(name):
        k = m.alloc()
        n = m.alloc(64)
        m.put(n, f"{len(name)}s", name.encode())
        m.put(k + 0x10, "<Q", n)
        return k

    def string(text):
        s = m.alloc(0x100)
        data = text.encode("utf-16-le")
        m.put(s + 0x10, "<i", len(text))
        m.put(s + 0x14, f"{len(data)}s", data)
        return s

    # GeneralToolbox の登録簿 → ItemManagerSingleton
    manager = m.alloc()
    m.put(manager, "<Q", klass("ItemManagerSingleton"))
    entries = m.alloc()
    m.put(entries + 0x20, "<iiQQ", 1, -1, 0, manager)
    table = m.alloc()
    m.put(table + 0x18, "<Q", entries)
    m.put(table + 0x20, "<i", 1)
    statics_gt = m.alloc()
    m.put(statics_gt + 0x08, "<Q", table)
    k_gt = m.alloc()
    m.put(k_gt + 0xB8, "<Q", statics_gt)
    m.put(BASE + 0x100, "<Q", k_gt)

    # 道具番号ごとの表
    def kind(item_id, identified, name, fake_id=None, chosen_id=None):
        info = m.alloc()
        # 未識別の種類には偽の名前の番号が付く（付いていない種類は、ゲームが本当の名前をそのまま出す）
        m.put(info + 0x10, "<I", (12345 if fake_id is None else fake_id) if not identified else 0)
        # +0x20 は名前を付ける一覧で選んだ道具の番号（識別した時も自分の番号が入る）
        m.put(info + 0x20, "<I", item_id if identified else (chosen_id or 0))
        if name:
            m.put(info + 0x18, "<Q", string(name))
        return info

    kind_entries = m.alloc()
    m.put(kind_entries + 0x20, "<iiIiQ", 1, -1, WAND_ID, 0, kind(WAND_ID, True, ""))
    m.put(kind_entries + 0x38, "<iiIiQ", 1, -1, RING_ID, 0, kind(RING_ID, identified_ring, ring_name, ring_fake_id, ring_chosen_id))
    kinds = m.alloc()
    m.put(kinds + 0x18, "<Q", kind_entries)
    m.put(kinds + 0x20, "<i", 2)
    m.put(manager + 0x60, "<Q", kinds)

    # 道具
    def item(cls, item_id, value, unpaid=False):
        obj = m.alloc()
        m.put(obj, "<Q", klass(cls))
        m.put(obj + 0x10, "<I", item_id)
        m.put(obj + 0x40, "<i", value)
        # 道具の印の並び（BitArray）。7 番目が「払っていない店の品物」
        words = m.alloc(0x40)
        m.put(words + 0x20, "<I", (1 << 7) if unpaid else (1 << 14))
        bits = m.alloc(0x40)
        m.put(bits + 0x10, "<Q", words)
        m.put(bits + 0x18, "<i", 36)
        m.put(obj + 0x20, "<Q", bits)
        return obj

    wand = item(first_class, WAND_ID, 6, first_unpaid)
    ring = item("ItemBracelet", RING_ID, 0)

    # 画面 → 一覧
    row_array = m.alloc()
    m.put(row_array + 0x18, "<i", rows)
    for i, obj in enumerate([wand, ring][:rows]):
        row = m.alloc()
        m.put(row + 0x40, "<Q", obj)
        m.put(row_array + 0x20 + 8 * i, "<Q", row)
    listing = m.alloc()
    m.put(listing + 0x28, "<i", closed)
    m.put(listing + 0x70, "<i", index)
    m.put(listing + 0xB8, "<Q", row_array)
    m.listing = listing
    ewu = m.alloc()
    m.put(ewu + 0x10, "<Q", listing)
    eul = m.alloc()
    m.put(eul + 0x60, "<Q", ewu)
    if pot_closed is not None:
        # 壺の中の一覧（中身は腕輪 1 つ、カーソルはその腕輪）
        pot_rows = m.alloc()
        m.put(pot_rows + 0x18, "<i", 1)
        pot_row = m.alloc()
        m.put(pot_row + 0x40, "<Q", ring)
        m.put(pot_rows + 0x20, "<Q", pot_row)
        pot_listing = m.alloc()
        m.put(pot_listing + 0x28, "<i", pot_closed)
        m.put(pot_listing + 0x70, "<i", 0)
        m.put(pot_listing + 0xB8, "<Q", pot_rows)
        ewp = m.alloc()
        m.put(ewp + 0x10, "<Q", pot_listing)
        m.put(eul + 0x68, "<Q", ewp)

    # 説明欄（TextMeshPro が描いている文字）
    def tmp(text):
        obj = m.alloc(0x400)
        info = m.alloc()
        chars = m.alloc(0x20 + 0x178 * max(1, len(text)))
        for i, ch in enumerate(text):
            m.put(chars + 0x20 + 0x178 * i, "<H", ord(ch))
        m.put(info + 0x18, "<i", len(text))
        m.put(info + 0x38, "<Q", chars)
        m.put(obj + 0x370, "<Q", info)
        return obj

    fqy = m.alloc()
    m.put(fqy + 0x40, "<Q", tmp(panel[0]))
    m.put(fqy + 0x60, "<Q", tmp(panel[1]))
    m.put(fqy + 0x68, "<Q", tmp(panel[2]))
    ews = m.alloc()
    m.put(ews + 0x28, "<Q", fqy)
    m.put(eul + 0x78, "<Q", ews)
    if floor:
        # 足元のメニュー（道具と値段の組）と、サブメニューの道具（足元の品物）
        floor_item, floor_price = floor
        menu = m.alloc(0x100)
        m.put(menu + 0xA8, "<Q", ring if floor_item == "same" else m.alloc())
        m.put(menu + 0xD0, "<i", floor_price)
        ewe = m.alloc(0x100)
        m.put(ewe + 0xC8, "<Q", menu)
        ewm = m.alloc()
        m.put(ewm + 0x10, "<Q", ewe)
        m.put(eul + 0x70, "<Q", ewm)
        sub_ewu_item = m.alloc()
        m.put(sub_ewu_item + 0x28, "<Q", ring)
        m.put(ewu + 0x40, "<Q", sub_ewu_item)
    if pot_closed is not None and pot_row_name is not None:
        # 壺の中の一覧の行の見た目（腕輪の行に描いている名前）
        pot_view = m.alloc()
        m.put(pot_view + 0x50, "<Q", ring)
        m.put(pot_view + 0x58, "<Q", tmp(pot_row_name))
        pot_view_array = m.alloc()
        m.put(pot_view_array + 0x20, "<Q", pot_view)
        pot_views = m.alloc()
        m.put(pot_views + 0x10, "<Q", pot_view_array)
        m.put(pot_views + 0x18, "<i", 1)
        m.put(pot_listing + 0x60, "<Q", pot_views)
    if first_row_price is not None:
        # 一覧の行の見た目（行の道具と、行の右に描いている値段）
        view = m.alloc()
        m.put(view + 0x50, "<Q", wand)
        m.put(view + 0x60, "<Q", tmp(first_row_price))
        view_array = m.alloc()
        m.put(view_array + 0x20, "<Q", view)
        views = m.alloc()
        m.put(views + 0x10, "<Q", view_array)
        m.put(views + 0x18, "<i", 1)
        m.put(listing + 0x60, "<Q", views)
    screen = m.alloc()
    m.put(screen + 0x98, "<Q", eul)
    statics_s = m.alloc()
    m.put(statics_s, "<Q", screen)
    k_s = m.alloc()
    m.put(k_s + 0xB8, "<Q", statics_s)
    m.put(BASE + 0x200, "<Q", k_s)
    m.ring, m.screen = ring, screen
    return m


class FakeReader(ShirenMemoryReader):
    def __init__(self, memory, names=None):
        self._names = names or {str(WAND_ID): "土塊の杖", str(RING_ID): "毒消しの腕輪"}
        self._profiles = [PROFILE]
        self._profile = PROFILE
        self._base = BASE
        self._memory = memory
        self._class_names = {}
        self.attach_error = None
        self.flip = None

    def _attach(self):
        if self.attach_error:
            raise MemoryReadError(self.attach_error)

    def _read(self, address, size):
        if not address or address < 0x10000:
            return None
        if self.flip:
            self.flip()
        return self._memory.read(address, size)


class MemoryReaderTest(unittest.TestCase):
    def test_identified_cursor(self):
        view = FakeReader(build(index=0)).read_inventory_view()
        self.assertTrue(view.list_open)
        self.assertEqual(view.cursor.display_name, "土塊の杖")
        self.assertEqual(view.cursor.category, "tue")
        # 杖の残り回数は画面に [?] と出ることがあるので、識別済みでも返さない
        self.assertIsNone(view.cursor.value)

    def test_unidentified_hides_true_identity(self):
        view = FakeReader(build(index=1, identified_ring=False)).read_inventory_view()
        self.assertFalse(view.cursor.identified)
        self.assertIsNone(view.cursor.display_name)
        self.assertIsNone(view.cursor.value)
        self.assertNotIn("毒消し", repr(view))

    def test_named_unidentified_shows_only_given_name(self):
        view = FakeReader(build(index=1, identified_ring=False, ring_name="忍び足or毒消し")).read_inventory_view()
        self.assertEqual(view.cursor.display_name, "忍び足or毒消し")
        self.assertTrue(view.cursor.named)
        self.assertIsNone(view.cursor.value)

    def test_closed_list_has_no_cursor(self):
        view = FakeReader(build(closed=1)).read_inventory_view()
        self.assertEqual(view, InventoryView(list_open=False, cursor=None, submenu=None))

    def test_index_out_of_range(self):
        view = FakeReader(build(index=5, rows=2)).read_inventory_view()
        self.assertIsNone(view.cursor)

    def test_game_not_running(self):
        reader = FakeReader(build())
        reader.attach_error = "ゲームが動いていない"
        with self.assertRaises(MemoryReadError):
            reader.read_inventory_view()

    def test_version_mismatch(self):
        reader = FakeReader(build())
        reader.attach_error = "ゲームの版が読み方の表に無い（更新された可能性）"
        with self.assertRaises(MemoryReadError):
            reader.read_inventory_view()

    def test_changed_between_reads(self):
        memory = build(index=0)
        reader = FakeReader(memory)
        listing_index = memory.listing + 0x70
        original = reader._read_once

        def read_once_then_move():
            # 1 回目を読み終えた直後に、カーソルを 0 → 1 に動かす（2 回目と食い違う）
            view = original()
            memory.put(listing_index, "<i", 1)
            return view

        reader._read_once = read_once_then_move
        with self.assertRaises(MemoryReadError):
            reader.read_inventory_view()

    def test_kind_table_unreadable_returns_nothing(self):
        memory = build(index=1, identified_ring=False)
        reader = FakeReader(memory)
        original = reader._read

        def broken(address, size):
            # 道具番号ごとの表（24 バイト×件数）だけ読めなくする
            if size == 48:
                return None
            return original(address, size)

        reader._read = broken
        view = reader.read_inventory_view()
        self.assertIsNone(view.cursor)
        self.assertNotIn("毒消し", repr(view))

    def test_panel_text_and_price(self):
        view = FakeReader(build(index=1)).read_inventory_view()
        self.assertEqual(view.panel.name, "混乱草")
        self.assertEqual(view.panel.label, "売値")
        self.assertEqual(view.panel.price, 25)

    def test_panel_broken_price_is_dropped(self):
        view = FakeReader(build(index=1, panel=("\ue11f混乱草", "売値", "\ue11e,160"))).read_inventory_view()
        self.assertIsNone(view.panel.price)
        self.assertEqual(view.panel.price_text, ",160")

    def test_panel_price_with_comma(self):
        view = FakeReader(build(index=1, panel=("\ue11f保存の壺[0]", "買値", "\ue11e1,680"))).read_inventory_view()
        self.assertEqual(view.panel.price, 1680)

    def test_real_attach_rejects_unknown_version(self):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as folder:
            dll = Path(folder) / "GameAssembly.dll"
            dll.write_bytes(b"not the known build")
            opened = []
            closed = []

            class Probe(ShirenMemoryReader):
                def __init__(self):
                    self._kernel = SimpleNamespace(
                        OpenProcess=lambda *a: opened.append(a) or 77,
                        CloseHandle=lambda h: closed.append(h),
                        WaitForSingleObject=lambda h, t: 0,
                    )
                    self._profiles = [PROFILE]
                    self._names = {}
                    self._handle = self._pid = self._base = self._profile = None
                    self._class_names = {}

                def _find_pid(self):
                    return 4242

                def _find_module(self, pid):
                    return BASE, str(dll)

                def _read(self, address, size):
                    raise AssertionError("版が合わないのにメモリを読んだ")

            reader = Probe()
            with self.assertRaises(MemoryReadError):
                reader.read_inventory_view()
            self.assertEqual(closed, [77])
            # 同じプロセスでもう一度読もうとしても、開き直さない
            with self.assertRaises(MemoryReadError):
                reader.read_inventory_view()
            self.assertEqual(len(opened), 1)

    def test_stale_panel_of_other_item_is_dropped(self):
        # 店の外では説明欄が書き換わらず、店で最後に見た道具の名前と値段が残る。カーソルの道具（識別済みの土塊の杖）と名前が違えば使わない
        view = FakeReader(build(index=0, panel=("\ue11f混乱草", "売値", "\ue11e25"))).read_inventory_view()
        self.assertIsNotNone(view.cursor)
        self.assertIsNone(view.panel)

    def test_panel_of_cursor_item_is_kept(self):
        view = FakeReader(build(index=0, panel=("\ue11f土塊の杖[3]", "売値", "\ue11e400"))).read_inventory_view()
        self.assertEqual(view.panel.price, 400)

    def test_kind_without_fake_name_is_identified(self):
        # 偽の名前の番号が 0 の種類（使って識別した等）は、ゲームが本当の名前を出すので識別済み
        view = FakeReader(build(index=1, identified_ring=False, ring_fake_id=0)).read_inventory_view()
        self.assertTrue(view.cursor.identified)
        self.assertEqual(view.cursor.display_name, "毒消しの腕輪")

    def test_panel_with_true_name_for_fake_named_item_is_dropped(self):
        # 偽の名前で見えている腕輪にカーソルがあるのに、説明欄が本当の道具名（手帳で別の道具を見ている等）なら使わない
        view = FakeReader(build(index=1, panel=("\ue008土塊の杖", "売値", "\ue11e400"))).read_inventory_view()
        self.assertTrue(view.cursor.fake_named)
        self.assertIsNone(view.panel)

    def test_panel_with_fake_name_is_kept(self):
        view = FakeReader(build(index=1, panel=("\ue008ムーンストーンの腕輪", "買値", "\ue11e4,000"))).read_inventory_view()
        self.assertEqual(view.panel.price, 4000)

    def test_unpaid_shop_item_ignores_panel(self):
        # 店の品物をまだ払わずに持っている時は、売値の欄が画面に出ず、説明欄の値段は前の道具のまま。使わない
        view = FakeReader(build(first_unpaid=True, index=0, panel=("\ue11f土塊の杖[3]", "売値", "\ue11e2,480"))).read_inventory_view()
        self.assertIsNotNone(view.cursor)
        self.assertIsNone(view.panel)

    def test_name_chosen_from_list_is_not_identification(self):
        # 一覧から本当の名前を選んで付けても（+0x20 が自分の番号になる）、識別済みにしない。
        # 識別済みにすると、付けた名前が当たっていることを先に教えてしまう
        view = FakeReader(build(index=1, ring_name="毒消しの腕輪", ring_chosen_id=RING_ID)).read_inventory_view()
        self.assertFalse(view.cursor.identified)
        self.assertTrue(view.cursor.named)
        self.assertEqual(view.cursor.display_name, "毒消しの腕輪")

    def test_pot_contents_cursor(self):
        # 壺の中の一覧の行に、説明欄と同じ名前が描いてあれば、カーソルは壺の中の道具
        panel = ("\ue008カルサイトの腕輪", "売値", "\ue11e1,000")
        view = FakeReader(build(index=0, pot_closed=0, pot_row_name="\ue008カルサイトの腕輪", panel=panel)).read_inventory_view()
        self.assertEqual(view.cursor.category, "udewa")
        self.assertEqual(view.panel.price, 1000)

    def test_pot_preview_without_focus_uses_inventory_cursor(self):
        # 持ち物の一覧で壺にカーソルを当てただけでも壺の中の一覧は開く。名前が合わなければ持ち物の一覧のカーソル
        view = FakeReader(build(index=0, pot_closed=0, pot_row_name="\ue008カルサイトの腕輪")).read_inventory_view()
        self.assertEqual(view.cursor.category, "tue")
        self.assertEqual(FakeReader(build(index=0, pot_closed=1)).read_inventory_view().cursor.category, "tue")

    def test_unpaid_shop_item_uses_row_buy_price(self):
        # 手に持った店の品物は、一覧のその行の右に出ている買値を使う
        view = FakeReader(build(first_row_price="\ue11e3,300", first_unpaid=True, index=0, panel=("\ue11f土塊の杖[3]", "売値", "\ue11e2,480"))).read_inventory_view()
        self.assertEqual((view.panel.label, view.panel.price), ("買値", 3300))

    def test_floor_window_price(self):
        memory = build(closed=1, panel=("\ue235あかりの巻物", "売値", "\ue11e25"), floor=("same", 600))
        view = FakeReader(memory).read_inventory_view()
        self.assertFalse(view.list_open)
        self.assertEqual((view.floor_name, view.floor_price), ("あかりの巻物", 600))
        self.assertIsNone(view.panel)

    def test_floor_window_stale_name_is_dropped(self):
        # 足元のメニューに前の品物の組が残っている（道具がサブメニューの道具と違う）時は使わない
        memory = build(closed=1, panel=("\ue235あかりの巻物", "売値", "\ue11e25"), floor=("other", 100))
        view = FakeReader(memory).read_inventory_view()
        self.assertEqual((view.floor_name, view.floor_price), (None, None))

    def test_floor_pair_found_in_pool(self):
        # 足元のメニューの欄に前の組が残り、今の組はメニューの項目を使い回す入れ物の中にある時
        memory = build(closed=1, panel=("\ue2a5金食い虫の盾", "売値", "\ue11e25"), floor=("other", 0))
        ring = memory.ring
        entry = memory.alloc(0x100)
        memory.put(entry + 0xA8, "<Q", ring)
        memory.put(entry + 0xD0, "<i", 6300)
        pool = memory.alloc(0x40)
        memory.put(pool + 0x18, "<i", 2)
        memory.put(pool + 0x20, "<Q", memory.alloc(0x100))
        memory.put(pool + 0x28, "<Q", entry)
        efx = memory.alloc(0x100); memory.put(efx + 0xB8, "<Q", pool)
        efj = memory.alloc(0x100); memory.put(efj + 0xA8, "<Q", efx)
        ebk = memory.alloc(); memory.put(ebk + 0x10, "<Q", efj)
        memory.put(memory.screen + 0x170, "<Q", ebk)
        view = FakeReader(memory).read_inventory_view()
        self.assertEqual((view.floor_name, view.floor_price), ("金食い虫の盾", 6300))

    def test_floor_zero_price_ignored(self):
        memory = build(closed=1, panel=("\ue235あかりの巻物", "売値", "\ue11e25"), floor=("same", 0))
        view = FakeReader(memory).read_inventory_view()
        self.assertEqual((view.floor_name, view.floor_price), (None, None))

    def test_missing_screen_root(self):
        memory = build()
        memory.put(BASE + 0x200, "<Q", 0)
        with self.assertRaises(MemoryReadError):
            FakeReader(memory).read_inventory_view()


if __name__ == "__main__":
    unittest.main()
