import re
import unicodedata
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from pathlib import Path

from src.define import DetectOnShop, PosItemIcons, PosMyItemPrice, PosShopItemPrice, crop_for_ocr
from src.dungeon_ocr import normalize_ocr_text
from src.identification_book import IdentificationBook, read_book
from src.merchant_ocr import MerchantList, merchant_detail_icon_xywh, read_merchant
from src.digit_reader import read_price_digits
from src.logger import get_logger


logger = get_logger(__name__)
MIN_SHOP_DETECT_SCORE = 0.72
DEBUG_CROP_DIR = Path("log") / "shop_ocr_crops"
DIGIT_SAMPLE_DIR = Path("log") / "digit_samples"
DIGIT_SAMPLE_LIMIT = 30
CATEGORY_ICON_DIR = Path("data") / "category"
CATEGORY_ICON_MATCH_MIN_SCORE = 0.0


@dataclass(frozen=True)
class ShopOcrText:
    text: str
    score: float
    box: object


@dataclass(frozen=True)
class ShopPriceResult:
    item_text: str
    price: int | None
    price_kind: str
    raw_texts: tuple[str, ...]
    has_detail_text: bool = True
    category_hint: str | None = None
    category_hint_score: float = 0.0
    # 説明欄の名前の色: white / yellow / green（自分で名前を付けた未識別の道具）/ None
    name_color: str | None = None


def normalize_price_text(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").replace(",", "")


FULLWIDTH_DIGITS = str.maketrans("０１２３４５６７８９，．", "0123456789,.")
# 3桁区切りは「,」のほか「.」と読まれることがある（例: 1,440 -> "1.440"）。
GROUPED_PRICE_PATTERN = re.compile(r"\d+(?:[.,]\d{3})*")


def _price_tokens(text: str) -> list[str]:
    text = re.sub(r"\s*([.,])\s*", r"\1", (text or "").translate(FULLWIDTH_DIGITS))
    return re.sub(r"[^0-9,.]", " ", text).split()


def is_price_label(text):
    """道具の名前でなく、値段の前の「売値」「買値」だけの文字か（簡体字で読まれることもある）。"""
    text = str(text)
    return len(text) <= 3 and any(mark in text for mark in ("値", "值"))


def is_cut_price(text: str) -> bool:
    """先頭の桁が欠けた価格（「,160」など）か。"""
    tokens = _price_tokens(text)
    return bool(tokens) and tokens[0][0] in ",." and any(c.isdigit() for c in tokens[0])


def extract_price(text: str) -> int | None:
    # 価格の前のギタン硬貨アイコンは「@」「③」などに読まれる。③ を NFKC で 3 にすると
    # 1,935 が 31935 になるため、全角数字だけを半角にし、それ以外の記号は捨てる。
    tokens = _price_tokens(text)
    if not tokens or tokens[0][0] in ",.":
        # 「,160」は先頭の桁が欠けている（1,160 の 1 が落ちた）。誤った価格で候補を出さない。
        return None
    match = GROUPED_PRICE_PATTERN.fullmatch(tokens[0].rstrip(",."))
    if not match:
        return None
    try:
        return int(re.sub(r"[.,]", "", match.group(0)))
    except ValueError:
        return None


def can_use_name_only_identification(text: str) -> bool:
    normalized = normalize_price_text(text).strip()
    return bool(normalized)


def _box_left(box) -> float:
    try:
        return min(point[0] for point in box)
    except Exception:
        return 0.0


class ShopOcrReader:
    def __init__(self, config=None):
        self.config = config
        self._ocr = None
        self._book_cache = {}
        self._category_templates = None
        self._digit_sample_prices = set()
        self._last_crops = {}

    def _debug_mode(self) -> bool:
        return bool(getattr(self.config, "debug_mode", False))

    def read(self, screen, live_mode=None) -> ShopPriceResult | IdentificationBook | MerchantList | None:
        if screen is None:
            logger.info("店OCR: screen is None")
            return None

        book = read_book(screen, live_mode, self._engine, self._book_cache)
        if book is not None:
            return book

        try:
            merchant = read_merchant(screen, self._engine(), extract_price, live_mode, self._keep_digit_crop)
            if merchant is not None:
                # 説明欄の名前の左のアイコンで種類を決める（名前を付けた未識別の道具用）
                category, score = self.detect_item_category(screen, live_mode, merchant_detail_icon_xywh(live_mode))
                merchant = replace(merchant, icon_category=category, icon_category_score=score)
        except Exception:
            logger.exception("行商人OCRエラー")
            merchant = None
        if merchant is not None:
            return merchant

        has_unknown_message, has_detail_text = self.detect_shop_message_state(screen, live_mode)
        if not has_detail_text:
            logger.info("店OCR: 説明文欄textなし。識別済みアイテム名一致確認のため価格欄OCRを継続")
        if not has_unknown_message:
            logger.info("店OCR: 未識別メッセージなし。識別済みアイテムの可能性があるため価格欄OCRを継続")

        category_hint, category_hint_score = self.detect_item_category(screen, live_mode)

        my_texts = self._read_crop(screen, PosMyItemPrice.get(live_mode), "PosMyItemPrice")
        my_texts = self._fill_missing_name(screen, PosMyItemPrice.get(live_mode), my_texts)
        logger.info("店OCR: 手持ち欄 text_count=%s", len(my_texts))
        if my_texts and is_price_label(my_texts[0].text):
            # 名前が読めないまま値段だけで候補を探すと、同じ値段の別の道具が出る。次の画面で読み直す
            logger.info("店OCR: 名前を読めないので候補を出さない raw=%s", tuple(text.text for text in my_texts))
            return None
        name_color = self._text_color("PosMyItemPrice", my_texts[0].box) if my_texts else None
        if name_color:
            logger.info("店OCR: 説明欄の名前の色=%s item=%r", name_color, my_texts[0].text)
        if len(my_texts) >= 2:
            price = self._digit_price(screen, PosMyItemPrice.get(live_mode))
            if price is None:
                price = extract_price(my_texts[-1].text)
                if any(mark in text.text for text in my_texts for mark in ("値", "值")):
                    self._keep_digit_sample(screen, PosMyItemPrice.get(live_mode), price)
            if price is not None:
                logger.info(
                    "店OCR: 手持ちアイテム判定 item=%r price=%s raw=%s",
                    my_texts[0].text,
                    price,
                    tuple(text.text for text in my_texts),
                )
                return ShopPriceResult(
                    item_text=my_texts[0].text,
                    price=price,
                    price_kind="sell",
                    raw_texts=tuple(text.text for text in my_texts),
                    has_detail_text=has_detail_text,
                    category_hint=category_hint,
                    category_hint_score=category_hint_score,
                    name_color=name_color,
                )
            logger.info("店OCR: 手持ち欄の価格抽出失敗 raw=%s", tuple(text.text for text in my_texts))
            if is_cut_price(my_texts[-1].text) and can_use_name_only_identification(my_texts[0].text):
                # 価格は読めなくても、名前が識別済みアイテムと一致すれば識別には使える。
                return ShopPriceResult(
                    item_text=my_texts[0].text,
                    price=None,
                    price_kind="sell",
                    raw_texts=tuple(text.text for text in my_texts),
                    has_detail_text=has_detail_text,
                    category_hint=category_hint,
                    category_hint_score=category_hint_score,
                    name_color=name_color,
                )

        if len(my_texts) != 1:
            logger.info("店OCR: 手持ち欄のtext数が想定外 raw=%s", tuple(text.text for text in my_texts))
            return None

        detail_item_text = my_texts[0].text if can_use_name_only_identification(my_texts[0].text) else ""

        shop_texts = self._read_crop(screen, PosShopItemPrice.get(live_mode), "PosShopItemPrice")
        logger.info("店OCR: 店売り欄 text_count=%s", len(shop_texts))
        if len(shop_texts) != 2:
            logger.info("店OCR: 店売り欄のtext数が想定外 raw=%s", tuple(text.text for text in shop_texts))
            if detail_item_text:
                logger.info(
                    "店OCR: 詳細欄アイテム名のみでDB照合 item=%r raw=%s",
                    detail_item_text,
                    tuple(text.text for text in my_texts),
                )
                return ShopPriceResult(
                    item_text=detail_item_text,
                    price=None,
                    price_kind="sell",
                    raw_texts=tuple(text.text for text in my_texts),
                    has_detail_text=has_detail_text,
                    category_hint=category_hint,
                    category_hint_score=category_hint_score,
                    name_color=name_color,
                )
            return None

        price = self._digit_price(screen, PosShopItemPrice.get(live_mode))
        if price is None:
            price = extract_price(shop_texts[-1].text)
            if any(mark in text.text for text in shop_texts for mark in ("値", "值")):
                self._keep_digit_sample(screen, PosShopItemPrice.get(live_mode), price)
        if price is None:
            logger.info("店OCR: 店売り欄の価格抽出失敗 raw=%s", tuple(text.text for text in shop_texts))
            if is_cut_price(shop_texts[-1].text):
                # 「3,600」が「,600」と読まれた回。買値の欄だと分かる形で返し、直前の候補表示を保てるようにする
                return ShopPriceResult(
                    item_text=detail_item_text or shop_texts[0].text,
                    price=None,
                    price_kind="buy",
                    raw_texts=tuple(text.text for text in my_texts + shop_texts),
                    has_detail_text=has_detail_text,
                    category_hint=category_hint,
                    category_hint_score=category_hint_score,
                    name_color=name_color,
                )
            if detail_item_text:
                logger.info(
                    "店OCR: 店売り欄価格抽出失敗のため詳細欄アイテム名のみでDB照合 item=%r raw=%s",
                    detail_item_text,
                    tuple(text.text for text in my_texts),
                )
                return ShopPriceResult(
                    item_text=detail_item_text,
                    price=None,
                    price_kind="sell",
                    raw_texts=tuple(text.text for text in my_texts),
                    has_detail_text=has_detail_text,
                    category_hint=category_hint,
                    category_hint_score=category_hint_score,
                    name_color=name_color,
                )
            return None
        item_text = detail_item_text or shop_texts[0].text
        logger.info(
            "店OCR: 店売りアイテム判定 item=%r price=%s raw=%s detail_raw=%s",
            item_text,
            price,
            tuple(text.text for text in shop_texts),
            tuple(text.text for text in my_texts),
        )
        return ShopPriceResult(
            item_text=item_text,
            price=price,
            price_kind="buy",
            raw_texts=tuple(text.text for text in my_texts + shop_texts),
            has_detail_text=has_detail_text,
            category_hint=category_hint,
            category_hint_score=category_hint_score,
            name_color=name_color,
        )

    def has_shop_buy_message(self, screen, live_mode=None) -> bool:
        matched, _has_text = self.detect_shop_message_state(screen, live_mode)
        return matched

    def detect_shop_message_state(self, screen, live_mode=None) -> tuple[bool, bool]:
        texts = self._read_crop(screen, DetectOnShop.get(live_mode), "DetectOnShop")
        if not texts:
            logger.info("店OCR: DetectOnShop textなし")
            return False, False

        target = normalize_ocr_text(DetectOnShop.target)
        joined = normalize_ocr_text("".join(text.text for text in texts))
        if not target or not joined:
            logger.info("店OCR: DetectOnShop 正規化後textなし target=%r joined=%r", target, joined)
            return False, False
        if target in joined:
            logger.info("店OCR: DetectOnShop 一致 target=%r joined=%r score=1.0", target, joined)
            return True, True
        score = SequenceMatcher(None, target, joined).ratio()
        matched = score >= MIN_SHOP_DETECT_SCORE
        logger.info(
            "店OCR: DetectOnShop 近似判定 matched=%s score=%.3f target=%r joined=%r",
            matched,
            score,
            target,
            joined,
        )
        return matched, True

    def _fill_missing_name(self, screen, crop_xywh, texts):
        """欄全体を読むと名前を取りこぼし「売値」と値段だけになることがある（2026-12-22「かなしばりの杖[-4]」）。
        その時は名前の部分（欄の左側）だけを2倍に広げて読み直し、読めた名前を先頭に足す。左側は欄と同じ左上から切るので、
        読めた位置はそのまま欄全体の画像の位置として使える（名前の色の判定用）。
        元の大きさのままでは、はっきり写っている「すばやさ草」「ドラゴンキラー+4」も読めなかった（2026-12-28）。"""
        if not texts or not is_price_label(texts[0].text):
            return texts
        x, y, width, height = crop_xywh
        names = self._read_crop(screen, (x, y, round(width * 0.6), height), "PosMyItemName", enlarge=2)
        names = [text for text in names if not any(mark in text.text for mark in ("値", "值"))]
        if not names:
            return texts
        logger.info("店OCR: 名前を取りこぼしたので左側で読み直した name=%r", names[0].text)
        return [names[0], *texts]

    def _digit_price(self, screen, crop_xywh):
        """値段の欄の右側を、数字の見本と見比べて読む。読めなければ None（OCR に任せる）。"""
        x, y, width, height = crop_xywh
        right = round(width * 0.35)
        _box, crop = crop_for_ocr(screen, (x + width - right, y, right, height))
        price = read_price_digits(crop)
        logger.info("店OCR: 数字の見本で読んだ値段=%s xywh=%s", price, crop_xywh)
        return price

    def _keep_digit_sample(self, screen, crop_xywh, ocr_price):
        """数字の見本で読めず OCR で値段が読めた時、その欄の画像を残す（見本の追加と原因調べ用）。

        log/digit_samples/ に「時刻_OCRの値段.png」で置き、最大 DIGIT_SAMPLE_LIMIT 枚（古い物から消す）。
        """
        if ocr_price is None or not self._debug_mode() or ocr_price in self._digit_sample_prices:
            return
        _box, crop = crop_for_ocr(screen, crop_xywh)
        self._keep_digit_crop(crop, ocr_price)

    def _keep_digit_crop(self, crop, ocr_price):
        # 同じ値段は1回だけ残す（毎秒同じ画面を読むので、書き込みを増やさない）
        if not self._debug_mode() or ocr_price in self._digit_sample_prices:
            return
        self._digit_sample_prices.add(ocr_price)
        try:
            import time

            DIGIT_SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
            crop.save(DIGIT_SAMPLE_DIR / f"{time.strftime('%Y%m%d_%H%M%S')}_{ocr_price}.png")
            samples = sorted(DIGIT_SAMPLE_DIR.glob("*.png"))
            for old in samples[: max(0, len(samples) - DIGIT_SAMPLE_LIMIT)]:
                old.unlink()
        except Exception:
            logger.exception("行商人OCR: 数字の見本用の画像を残せませんでした")

    def _read_crop(self, screen, crop_xywh, label, enlarge=1) -> list[ShopOcrText]:
        import cv2
        import numpy as np

        crop_box, crop = crop_for_ocr(screen, crop_xywh)
        self._save_debug_crop(label, crop)
        self._last_crops[label] = crop
        image = cv2.cvtColor(np.array(crop), cv2.COLOR_RGB2BGR)
        if enlarge != 1:
            image = cv2.resize(image, None, fx=enlarge, fy=enlarge, interpolation=cv2.INTER_CUBIC)
        result = self._engine().ocr(image, cls=False)
        texts = []
        for page in result or []:
            if not page:
                continue
            for ocr_box, text_score in page:
                if not text_score:
                    continue
                text, score = text_score
                text = str(text).strip()
                if text:
                    if enlarge != 1:
                        ocr_box = [[value / enlarge for value in point] for point in ocr_box]
                    texts.append(ShopOcrText(text=text, score=float(score), box=ocr_box))
        texts = sorted(texts, key=lambda data: _box_left(data.box))
        logger.info(
            "店OCR crop=%s xywh=%s crop_box=%s crop_size=%s texts=%s ocr_boxes=%s",
            label,
            crop_xywh,
            crop_box,
            crop.size,
            tuple((text.text, round(text.score, 3)) for text in texts),
            tuple(text.box for text in texts),
        )
        return texts

    def _text_color(self, label, box):
        """_read_crop で読んだ文字の枠の中の色: white / yellow / green / None。

        名前を付けた未識別の道具は名前が緑で出る。緑の名前を本物の道具と取り違えて識別済みにしないために使う
        （2026-12-19 名付けた「道具感知の腕輪」を持ち物の説明欄で読み、識別済みにしていた）。
        """
        import numpy as np

        crop = self._last_crops.get(label)
        if crop is None or box is None:
            return None
        try:
            xs = [point[0] for point in box]
            ys = [point[1] for point in box]
            area = crop.crop((max(0, int(min(xs))), max(0, int(min(ys))), int(max(xs)) + 1, int(max(ys)) + 1))
        except Exception:
            return None
        pixels = np.asarray(area.convert("RGB"), dtype=np.int16).reshape(-1, 3)
        if not len(pixels):
            return None
        r, g, b = pixels[:, 0], pixels[:, 1], pixels[:, 2]
        counts = {
            "white": int(((r > 200) & (g > 200) & (b > 200)).sum()),
            "yellow": int(((r > 200) & (g > 190) & (b < 150)).sum()),
            "green": int(((g > 150) & (g > r + 40)).sum()),
        }
        color, count = max(counts.items(), key=lambda item: item[1])
        return color if count >= 50 else None

    def detect_item_category(self, screen, live_mode=None, icon_crop_xywh=None) -> tuple[str | None, float]:
        import numpy as np

        icon_crop_xywh = icon_crop_xywh or PosItemIcons.get(live_mode)
        templates = self._load_category_templates(icon_crop_xywh)
        if not templates:
            logger.info("店OCR: カテゴリアイコンテンプレートなし dir=%s", CATEGORY_ICON_DIR)
            return None, 0.0

        crop_box, crop = crop_for_ocr(screen, icon_crop_xywh)
        self._save_debug_crop("PosItemIcons", crop)
        crop_array = np.asarray(crop.convert("RGB"), dtype=np.float32)

        best_category = None
        best_name = ""
        best_score = -1.0
        for category, template_name, template_array in templates:
            if template_array.shape != crop_array.shape:
                continue
            mse = float(np.mean((crop_array - template_array) ** 2))
            score = 1.0 - mse / (255.0 ** 2)
            if score > best_score:
                best_category = category
                best_name = template_name
                best_score = score

        if best_score < CATEGORY_ICON_MATCH_MIN_SCORE:
            logger.info(
                "店OCR: カテゴリアイコン判定失敗 crop_box=%s best=%s score=%.4f",
                crop_box,
                best_name,
                best_score,
            )
            return None, best_score

        logger.info(
            "店OCR: カテゴリアイコン判定 category=%s template=%s score=%.4f crop_box=%s",
            best_category,
            best_name,
            best_score,
            crop_box,
        )
        return best_category, best_score

    def _load_category_templates(self, icon_crop_xywh=None):
        icon_crop_xywh = icon_crop_xywh or PosItemIcons.CROP_XYWH
        template_size = (icon_crop_xywh[2], icon_crop_xywh[3])
        if self._category_templates is not None and template_size in self._category_templates:
            return self._category_templates.get(template_size, [])

        import numpy as np
        from PIL import Image

        templates = []
        if CATEGORY_ICON_DIR.exists():
            for path in sorted(CATEGORY_ICON_DIR.glob("*.png")):
                category = path.stem.split("_", 1)[0]
                try:
                    with Image.open(path) as image:
                        template = image.convert("RGB")
                        if template.size != template_size:
                            template = template.resize(template_size, Image.Resampling.LANCZOS)
                        templates.append((category, path.name, np.asarray(template, dtype=np.float32)))
                except Exception:
                    logger.exception("店OCR: カテゴリアイコンテンプレート読込エラー path=%s", path)
        if self._category_templates is None:
            self._category_templates = {}
        self._category_templates[template_size] = templates
        return templates

    def _save_debug_crop(self, label, crop):
        if not self._debug_mode():
            return
        try:
            DEBUG_CROP_DIR.mkdir(parents=True, exist_ok=True)
            crop.save(DEBUG_CROP_DIR / f"{label}.png")
        except Exception:
            logger.exception("店OCR debug crop保存エラー label=%s", label)

    def _engine(self):
        if self._ocr is None:
            from src.ocr_engine import create_ocr_engine

            self._ocr = create_ocr_engine()
        return self._ocr
