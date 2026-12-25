"""ナゾの行商人の一覧を、選ばなくても全行まとめて読む。

行商人の画面は普通の店と違い、右下の「名前と値段の欄」が出ず、左の一覧に名前と値段が並ぶ。
一覧を1回のOCRで読み、行ごとに (名前, 値段, アイコンが青いか) を返す。候補の計算は呼び出し側が行う。
座標は FullHD (1920x1080) でライブ探索モードなし（type0）の基準。ライブ探索モードでは
ゲームの表示が左上を起点に縮むので、モードごとの倍率を掛ける（PosItemIcons などの TYPE0〜3 と同じ比）。
2026-12-19 のライブ探索モード1の実画面（商品一覧・8行）から決めた。
"""

from dataclasses import dataclass, field

from src.define import (
    LIVE_EXPLORATION_MODE_1,
    LIVE_EXPLORATION_MODE_2,
    LIVE_EXPLORATION_MODE_3,
    LIVE_EXPLORATION_MODE_NONE,
    crop_for_ocr,
    normalize_live_exploration_mode,
)
from src.digit_reader import read_price_digits
from src.logger import get_logger
from PIL import Image


logger = get_logger(__name__)

MERCHANT_TITLE_XYWH = (700, 5, 520, 90)
# 題名の木の看板の、文字の左右の空いた所。買う・売るで背景の色は変わるが、看板の色は同じ
TITLE_BOARD_XYWHS = ((750, 24, 75, 46), (1095, 24, 75, 46))
# 看板とみなす、木の色の割合の下限（2026-12-26 実測: 行商人の画面は画質・明るさ・色味を変えても 0.99 以上、歩いている画面や床置きの店は 0.47 以下）
TITLE_BOARD_MIN_RATIO = 0.8
MERCHANT_HEADER_XYWH = (135, 160, 280, 60)
# 左端の道具アイコンを文字として読まないよう、アイコンの右から切り出す
MERCHANT_LIST_XYWH = (246, 215, 679, 700)
ROW_ICON_X = (205, 250)
# 右下の説明欄の名前。カーソルを当てた行の名前が、一覧と同じ色（識別済み=白・未識別=黄・名前を付けた=緑）で出る
DETAIL_NAME_XYWH = (1013, 603, 507, 32)
# 説明欄の名前の左のアイコン。普通の店の PosItemIcons と同じ絵で、位置だけ上にある（2026-12-19 の実画面から）
DETAIL_ICON_XYWH = (980, 608, 28, 24)
ROW_ICON_HEIGHT = 30
ROW_MERGE_PIXELS = 25
LIVE_MODE_SCALE = {
    LIVE_EXPLORATION_MODE_NONE: 1.0,
    LIVE_EXPLORATION_MODE_1: 0.75,
    LIVE_EXPLORATION_MODE_2: 0.8,
    LIVE_EXPLORATION_MODE_3: 0.9,
}


def _scaled(xywh, scale):
    return tuple(round(value * scale) for value in xywh)


@dataclass(frozen=True)
class MerchantRow:
    name: str
    price: int | None
    blue_icon: bool
    raw_texts: tuple[str, ...]
    selected: bool = False


@dataclass(frozen=True)
class MerchantList:
    price_kind: str
    rows: tuple[MerchantRow, ...] = field(default_factory=tuple)
    selected_color: str | None = None
    icon_category: str | None = None
    icon_category_score: float = 0.0


def _ocr_texts(engine, crop):
    import cv2
    import numpy as np

    image = cv2.cvtColor(np.array(crop), cv2.COLOR_RGB2BGR)
    texts = []
    for page in engine.ocr(image, cls=False) or []:
        for box, text_score in page or []:
            if not text_score:
                continue
            text = str(text_score[0]).strip()
            if text:
                texts.append((text, box))
    return texts


def _box_center(box):
    xs = [point[0] for point in box]
    ys = [point[1] for point in box]
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


def _is_blue_icon(screen, center_y, scale):
    """アイコンが青いか（青神器）。普通の装備のアイコンは茶色。

    背景の紫（青が強く緑が弱い）と選択中の黄色を数えないよう、緑と青の両方が赤より強い色（水色）だけを数える。
    """
    import numpy as np

    height = ROW_ICON_HEIGHT * scale
    xywh = (ROW_ICON_X[0] * scale, center_y - height / 2, (ROW_ICON_X[1] - ROW_ICON_X[0]) * scale, height)
    _box, crop = crop_for_ocr(screen, tuple(round(value) for value in xywh))
    pixels = np.asarray(crop.convert("RGB"), dtype=np.int16).reshape(-1, 3)
    r, g, b = pixels[:, 0], pixels[:, 1], pixels[:, 2]
    cyan = (g > r + 25) & (b > r + 25)
    return bool(cyan.mean() > 0.08)


def _is_selected_row(screen, list_xywh, center_y, scale):
    """カーソルが当たっている行か。選んでいる行は黄色い帯で塗られる。"""
    import numpy as np

    height = 16 * scale
    xywh = (list_xywh[0], center_y - height / 2, list_xywh[2], height)
    _box, crop = crop_for_ocr(screen, tuple(round(value) for value in xywh))
    pixels = np.asarray(crop.convert("RGB"), dtype=np.int16).reshape(-1, 3)
    r, g, b = pixels[:, 0], pixels[:, 1], pixels[:, 2]
    yellow = (r > 190) & (g > 150) & (b < 120)
    return bool(yellow.mean() > 0.25)


def merchant_detail_icon_xywh(live_mode=None):
    return _scaled(DETAIL_ICON_XYWH, LIVE_MODE_SCALE[normalize_live_exploration_mode(live_mode)])


def _detail_name_color(screen, scale):
    """説明欄の名前の色: white（識別済み）/ yellow（未識別）/ green（名前を付けた）/ None。"""
    import numpy as np

    _box, crop = crop_for_ocr(screen, _scaled(DETAIL_NAME_XYWH, scale))
    pixels = np.asarray(crop.convert("RGB"), dtype=np.int16).reshape(-1, 3)
    r, g, b = pixels[:, 0], pixels[:, 1], pixels[:, 2]
    counts = {
        "white": int(((r > 200) & (g > 200) & (b > 200)).sum()),
        "yellow": int(((r > 200) & (g > 190) & (b < 150)).sum()),
        "green": int(((g > 150) & (g > r + 40)).sum()),
    }
    color, count = max(counts.items(), key=lambda item: item[1])
    return color if count >= 200 * scale * scale else None


def _read_selected_price(screen, engine, list_xywh, center_y, scale, extract_price):
    """選んだ行の値段を読み直す。黄色い帯の上で数字を読み違える（4,000 を 1,000 など）ので、
    水色の数字だけを黒く抜き出して読む。"""
    import cv2
    import numpy as np

    left = list_xywh[0] + list_xywh[2] * 0.7
    height = 34 * scale
    xywh = (left, center_y - height / 2, list_xywh[0] + list_xywh[2] - left, height)
    _box, crop = crop_for_ocr(screen, tuple(round(value) for value in xywh))
    pixels = np.asarray(crop.convert("RGB"), dtype=np.int16)
    r, g, b = pixels[..., 0], pixels[..., 1], pixels[..., 2]
    digits = (b > 190) & (g > 160) & (b > r + 15)
    mask = np.where(digits, 0, 255).astype(np.uint8)
    mask = cv2.copyMakeBorder(mask, 10, 10, 10, 10, cv2.BORDER_CONSTANT, value=255)
    price = read_price_digits(crop)
    if price is not None:
        return price
    texts = [text for text, _box in _ocr_texts(engine, Image.fromarray(mask).convert("RGB"))]
    return extract_price(texts[-1]) if texts else None


def _has_title_board(screen, scale):
    """題名の木の看板が出ているか。文字を読む前に色だけで見て、歩いている時などに毎回 OCR を動かさないために使う。

    看板はほかの画面（あずかり屋など）でも出るので、行商人かどうかは続けて文字を読んで決める。
    """
    import numpy as np

    for xywh in TITLE_BOARD_XYWHS:
        _box, crop = crop_for_ocr(screen, _scaled(xywh, scale))
        pixels = np.asarray(crop.convert("RGB"), dtype=np.int16)
        r, g, b = pixels[..., 0], pixels[..., 1], pixels[..., 2]
        if ((r > g + 20) & (g > b) & (r > 90)).mean() < TITLE_BOARD_MIN_RATIO:
            return False
    return True


def read_merchant(screen, engine, extract_price, live_mode=None, sample_keeper=None):
    """行商人の画面なら MerchantList、そうでなければ None。"""
    if screen is None:
        return None
    scale = LIVE_MODE_SCALE[normalize_live_exploration_mode(live_mode)]
    if not _has_title_board(screen, scale):
        return None
    title_xywh = _scaled(MERCHANT_TITLE_XYWH, scale)
    header_xywh = _scaled(MERCHANT_HEADER_XYWH, scale)
    list_xywh = _scaled(MERCHANT_LIST_XYWH, scale)
    _box, title_crop = crop_for_ocr(screen, title_xywh)
    title = "".join(text for text, _box in _ocr_texts(engine, title_crop))
    if "行商" not in title:
        return None

    _box, header_crop = crop_for_ocr(screen, header_xywh)
    header = "".join(text for text, _box in _ocr_texts(engine, header_crop))
    if "商品" in header:
        price_kind = "buy"
    elif "持" in header:
        price_kind = "sell"
    else:
        # 見出しを読み損ねた時に、買値と売値を取り違えて計算しない
        logger.info("行商人OCR: 見出しを読めない header=%r", header)
        return None

    _box, list_crop = crop_for_ocr(screen, list_xywh)
    texts = sorted(_ocr_texts(engine, list_crop), key=lambda item: _box_center(item[1])[1])

    lines = []
    for text, box in texts:
        x, y = _box_center(box)
        if lines and abs(lines[-1]["y"] - y) <= ROW_MERGE_PIXELS * scale:
            lines[-1]["items"].append((x, text))
        else:
            lines.append({"y": y, "items": [(x, text)]})

    rows = []
    list_y = list_xywh[1]
    for line in lines:
        items = sorted(line["items"])
        raw = tuple(text for _x, text in items)
        # 右寄せの値段は一覧の右側、名前は左側
        name = "".join(text for x, text in items if x < list_xywh[2] * 0.7)
        price_texts = [text for x, text in items if x >= list_xywh[2] * 0.7]
        # 値段は数字の見本と見比べて読む。見本で読めない時（9 の見本が無い等）は OCR の結果を使う
        price_xywh = (
            list_xywh[0] + list_xywh[2] * 0.7,
            list_y + line["y"] - 17 * scale,
            list_xywh[2] * 0.3,
            34 * scale,
        )
        price_crop = crop_for_ocr(screen, tuple(round(value) for value in price_xywh))[1]
        price = read_price_digits(price_crop)
        digit_failed = price is None
        if price is None:
            price = extract_price(price_texts[-1]) if price_texts else None
        if not name:
            continue
        selected = _is_selected_row(screen, list_xywh, list_y + line["y"], scale)
        if selected:
            reread = _read_selected_price(screen, engine, list_xywh, list_y + line["y"], scale, extract_price)
            if reread is not None:
                price = reread
        # 数字の見本で読めなかった欄は、確定した値段（選んだ行は読み直した後）の名前で画像を残す
        if digit_failed and price is not None and sample_keeper is not None:
            sample_keeper(price_crop, price)
        rows.append(MerchantRow(
            name=name,
            price=price,
            blue_icon=_is_blue_icon(screen, list_y + line["y"], scale),
            raw_texts=raw,
            selected=selected,
        ))
    logger.info(
        "行商人OCR: kind=%s rows=%s",
        price_kind,
        tuple((row.name, row.price, "青" if row.blue_icon else "", "選択" if row.selected else "") for row in rows),
    )
    selected_color = _detail_name_color(screen, scale)
    logger.info("行商人OCR: 説明欄の名前の色=%s", selected_color)
    return MerchantList(price_kind=price_kind, rows=tuple(rows), selected_color=selected_color)
