"""ナゾの行商人の一覧を、選ばなくても全行まとめて読む。

行商人の画面は普通の店と違い、右下の「名前と値段の欄」が出ず、左の一覧に名前と値段が並ぶ。
一覧を1回のOCRで読み、行ごとに (名前, 値段, アイコンが青いか) を返す。候補の計算は呼び出し側が行う。
座標は FullHD (1920x1080) 基準。2026-12-19 の実画面（商品一覧・8行）から決めた。
"""

from dataclasses import dataclass, field

from src.define import crop_for_ocr
from src.logger import get_logger


logger = get_logger(__name__)

MERCHANT_TITLE_XYWH = (820, 15, 520, 85)
MERCHANT_HEADER_XYWH = (160, 185, 300, 60)
MERCHANT_LIST_XYWH = (160, 245, 880, 780)
ROW_ICON_X = (240, 278)
ROW_MERGE_PIXELS = 28


@dataclass(frozen=True)
class MerchantRow:
    name: str
    price: int | None
    blue_icon: bool
    raw_texts: tuple[str, ...]


@dataclass(frozen=True)
class MerchantList:
    price_kind: str
    rows: tuple[MerchantRow, ...] = field(default_factory=tuple)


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


def _is_blue_icon(screen, center_y):
    """アイコンが青いか（青神器）。普通の装備のアイコンは茶色。"""
    import numpy as np

    _box, crop = crop_for_ocr(screen, (ROW_ICON_X[0], int(center_y) - 16, ROW_ICON_X[1] - ROW_ICON_X[0], 32))
    pixels = np.asarray(crop.convert("RGB"), dtype=np.int16).reshape(-1, 3)
    r, g, b = pixels[:, 0], pixels[:, 1], pixels[:, 2]
    colored = (np.abs(r - b) > 30) | (np.abs(g - b) > 30)
    if colored.sum() < 20:
        return False
    return bool(((b > r + 20) & colored).sum() > ((r > b + 20) & colored).sum())


def read_merchant(screen, engine, extract_price):
    """行商人の画面なら MerchantList、そうでなければ None。"""
    if screen is None:
        return None
    _box, title_crop = crop_for_ocr(screen, MERCHANT_TITLE_XYWH)
    title = "".join(text for text, _box in _ocr_texts(engine, title_crop))
    if "行商" not in title:
        return None

    _box, header_crop = crop_for_ocr(screen, MERCHANT_HEADER_XYWH)
    header = "".join(text for text, _box in _ocr_texts(engine, header_crop))
    if "商品" in header:
        price_kind = "buy"
    elif "持" in header:
        price_kind = "sell"
    else:
        # 見出しを読み損ねた時に、買値と売値を取り違えて計算しない
        logger.info("行商人OCR: 見出しを読めない header=%r", header)
        return None

    _box, list_crop = crop_for_ocr(screen, MERCHANT_LIST_XYWH)
    texts = sorted(_ocr_texts(engine, list_crop), key=lambda item: _box_center(item[1])[1])

    lines = []
    for text, box in texts:
        x, y = _box_center(box)
        if lines and abs(lines[-1]["y"] - y) <= ROW_MERGE_PIXELS:
            lines[-1]["items"].append((x, text))
        else:
            lines.append({"y": y, "items": [(x, text)]})

    rows = []
    list_x, list_y = MERCHANT_LIST_XYWH[0], MERCHANT_LIST_XYWH[1]
    for line in lines:
        items = sorted(line["items"])
        raw = tuple(text for _x, text in items)
        # 右寄せの値段は一覧の右側、名前は左側
        name = "".join(text for x, text in items if x < MERCHANT_LIST_XYWH[2] * 0.7)
        price_texts = [text for x, text in items if x >= MERCHANT_LIST_XYWH[2] * 0.7]
        price = extract_price(price_texts[-1]) if price_texts else None
        if not name:
            continue
        rows.append(MerchantRow(
            name=name,
            price=price,
            blue_icon=_is_blue_icon(screen, list_y + line["y"]),
            raw_texts=raw,
        ))
    logger.info(
        "行商人OCR: kind=%s rows=%s",
        price_kind,
        tuple((row.name, row.price, "青" if row.blue_icon else "") for row in rows),
    )
    return MerchantList(price_kind=price_kind, rows=tuple(rows))
