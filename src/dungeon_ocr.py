import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

from src.define import (
    LIVE_EXPLORATION_MODE_1,
    LIVE_EXPLORATION_MODE_2,
    LIVE_EXPLORATION_MODE_3,
    LIVE_EXPLORATION_MODE_NONE,
    crop_for_ocr,
    normalize_live_exploration_mode,
)
from src.logger import get_logger


logger = get_logger(__name__)
DUNGEON_INFO_CROP_XYWH = (0, 0, 500, 125)
DUNGEON_INFO_CROP_XYWH_BY_LIVE_MODE = {
    LIVE_EXPLORATION_MODE_NONE: DUNGEON_INFO_CROP_XYWH,
    LIVE_EXPLORATION_MODE_1: DUNGEON_INFO_CROP_XYWH,
    LIVE_EXPLORATION_MODE_2: DUNGEON_INFO_CROP_XYWH,
    LIVE_EXPLORATION_MODE_3: DUNGEON_INFO_CROP_XYWH,
}
DEBUG_CROP_PATH = Path("log") / "dungeon_ocr_crop.png"
MIN_DUNGEON_MATCH_SCORE = 0.72
MIN_EXTRA_NAME_MATCH_SCORE = 0.5
FLOOR_PATTERN = re.compile(r"(?<!\d)(\d{1,3})\s*(?:F|階)")
TEXT_NOISE_PATTERN = re.compile(r"[\s・･·\-_ー,，.。:：/／\\|｜()\[\]{}「」『』【】]+")


@dataclass(frozen=True)
class DungeonOcrResult:
    dungeon_key: str
    dungeon_name: str
    floor: int
    raw_text: str
    score: float


@dataclass(frozen=True)
class DungeonOcrRead:
    result: DungeonOcrResult | None
    floor: int | None
    raw_text: str
    score: float


def normalize_ocr_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text or "")
    normalized = normalized.replace("髓", "髄").replace("随", "髄")
    # OCR は「黄金街道」の「黄」を旧字体の「黃」と読むことがある（実ログで「黃金街道 2F」が一致しなかった）
    normalized = normalized.replace("黃", "黄")
    return TEXT_NOISE_PATTERN.sub("", normalized)


def extract_floor(text: str) -> int | None:
    normalized = unicodedata.normalize("NFKC", text or "").upper()
    normalized = normalized.replace("階層", "階")
    match = FLOOR_PATTERN.search(normalized)
    if not match:
        return None
    try:
        floor = int(match.group(1))
    except ValueError:
        return None
    return floor if floor > 0 else None


def match_dungeon(text: str, dungeons: list[dict]) -> tuple[dict | None, float]:
    target = normalize_ocr_text(text)
    if not target:
        return None, 0.0

    best_dungeon = None
    best_score = 0.0
    best_name = ""
    scored = []
    for dungeon in dungeons:
        # ストーリーダンジョンなどは、階ごとにダンジョン名ではなく場所の名前（「そぞろケ浦」など）が出る
        names = [dungeon.get("name", ""), *dungeon.get("place_names", [])]
        for name in names:
            normalized_name = normalize_ocr_text(name)
            if not normalized_name:
                continue
            if normalized_name in target:
                score = 1.0
            else:
                score = SequenceMatcher(None, normalized_name, target).ratio()
            scored.append((dungeon, normalized_name, score))
            if score > best_score:
                best_dungeon = dungeon
                best_score = score
                best_name = normalized_name

    # 「とぐろ島」と「とぐろ島の神髄」のように名前が包含関係にある場合、短い名前は
    # 長い名前の画面でも部分一致してしまう。短い名前の直後に続く文字が、長い名前の
    # 残りの部分（「の神髄」「裏」など）と半分以上一致する時は、長い名前を優先する。
    if best_dungeon is not None and best_name in target:
        following = _text_after(target, best_name)
        longer = []
        for dungeon, name, score in scored:
            if name == best_name or not name.startswith(best_name):
                continue
            extra = name[len(best_name):]
            read_name = best_name + following[: len(extra)]
            extra_score = SequenceMatcher(None, extra, read_name[len(best_name):]).ratio()
            if score == 1.0 or extra_score >= MIN_EXTRA_NAME_MATCH_SCORE:
                # 点数は読み取り全文ではなく、名前の位置に読めた文字列との一致率で付ける
                # （階数や後ろの文字が長いほど全文との一致率は下がるため）。
                name_score = 1.0 if score == 1.0 else SequenceMatcher(None, name, read_name).ratio()
                longer.append((name_score, extra_score, len(name), dungeon))
        if longer:
            best_score, _extra, _length, best_dungeon = max(longer, key=lambda entry: entry[:3])

    if best_score < MIN_DUNGEON_MATCH_SCORE:
        return None, best_score
    return best_dungeon, best_score


def _text_after(target: str, name: str) -> str:
    """target 中の name の直後の文字列。階層表記（3F・12階 など）は名前の続きとみなさない。"""
    following = target[target.index(name) + len(name):]
    return re.sub(r"^\d{1,3}(?:F|階)", "", unicodedata.normalize("NFKC", following).upper())


class DungeonOcrReader:
    def __init__(self, config=None):
        self.config = config
        self._ocr = None

    def _debug_mode(self) -> bool:
        return bool(getattr(self.config, "debug_mode", False))

    def read(self, screen, dungeons: list[dict], live_mode=None) -> DungeonOcrResult | None:
        return self.read_detail(screen, dungeons, live_mode).result

    def read_detail(self, screen, dungeons: list[dict], live_mode=None) -> DungeonOcrRead:
        if screen is None or not dungeons:
            return DungeonOcrRead(None, None, "", 0.0)

        raw_text = self._read_text(screen, live_mode)
        floor = extract_floor(raw_text)
        dungeon, score = match_dungeon(raw_text, dungeons)
        logger.info(
            "ダンジョンOCR: raw=%r floor=%s dungeon=%s score=%.3f",
            raw_text,
            floor,
            dungeon.get("name", "") if dungeon else None,
            score,
        )
        if floor is None or not dungeon:
            return DungeonOcrRead(None, floor, raw_text, score)

        result = DungeonOcrResult(
            dungeon_key=dungeon["key"],
            dungeon_name=dungeon["name"],
            floor=floor,
            raw_text=raw_text,
            score=score,
        )
        return DungeonOcrRead(result, floor, raw_text, score)

    def _read_text(self, screen, live_mode=None) -> str:
        import cv2
        import numpy as np

        crop_xywh = DUNGEON_INFO_CROP_XYWH_BY_LIVE_MODE[
            normalize_live_exploration_mode(live_mode)
        ]
        crop_box, crop = crop_for_ocr(screen, crop_xywh)
        self._save_debug_crop(crop)
        image = cv2.cvtColor(np.array(crop), cv2.COLOR_RGB2BGR)
        result = self._engine().ocr(image, cls=False)
        texts = []
        for page in result or []:
            if not page:
                continue
            for _box, text_score in page:
                if not text_score:
                    continue
                text, _score = text_score
                if text:
                    texts.append(str(text))
        logger.info(
            "ダンジョンOCR crop xywh=%s crop_box=%s crop_size=%s texts=%s",
            crop_xywh,
            crop_box,
            crop.size,
            tuple(texts),
        )
        return " ".join(texts)

    def _save_debug_crop(self, crop):
        if not self._debug_mode():
            return
        try:
            DEBUG_CROP_PATH.parent.mkdir(parents=True, exist_ok=True)
            crop.save(DEBUG_CROP_PATH)
        except Exception:
            logger.exception("ダンジョンOCR debug crop保存エラー")

    def _engine(self):
        if self._ocr is None:
            from onnxocr.onnx_paddleocr import ONNXPaddleOcr

            self._ocr = ONNXPaddleOcr(use_gpu=False, lang="japan", show_log=False)
        return self._ocr
