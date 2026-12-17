"""名付け識別帳。座標はライブ探索の枠を除いた1920×1080基準。"""
from dataclasses import dataclass
from functools import lru_cache
import unicodedata

import numpy as np
from PIL import Image, ImageFilter

from src.item import ItemList
from src.logger import get_logger
from src.define import normalize_live_exploration_mode, scaled_xywh_to_box


logger = get_logger(__name__)
GAME_SCALE = {"type0": 1.0, "type1": .75, "type2": .8, "type3": .9}


@dataclass(frozen=True)
class IdentificationBook:
    rows: tuple[tuple[str, bool], ...]

    def apply(self, items, normalize):
        # 部分一致や類似名で別アイテムのチェックを外さない。
        names = {normalize(item.name): item for item in items}
        texts = [normalize(name) for name, _ in self.rows]
        # 同じページで複数の既知名が一致したときだけ、末尾の誤読を補う。
        suffixes = ("の壺", "の杖", "のお香")
        votes = [suffix for text in set(texts) if text in names
                 for suffix in suffixes if text.endswith(suffix)]
        suffix = votes[0] if len(votes) >= 2 and len(set(votes)) == 1 else None
        states = {}
        for text, (_, checked) in zip(texts, self.rows):
            if suffix and text not in names:
                # 「換金の费」「耐炎耐爆のお番」など。語幹の部分一致は使わない。
                if text[:-1].endswith(suffix[:-1]):
                    text = text[:-1] + suffix[-1]
                if text not in names and text.endswith(suffix):
                    matches = [name for name in names if name.endswith(suffix)
                               and _unvoice(name) == _unvoice(text)]
                    if len(matches) == 1:
                        text = matches[0]
            states.setdefault(text, []).append(checked)
        changed = []
        for name, item in names.items():
            values = states.get(name, ())
            if len(values) == 1 and not item.default_get and item.get != values[0]:
                item.get = values[0]
                changed.append(item.name)
        return changed


def _unvoice(text):
    return unicodedata.normalize("NFD", text).replace("\u3099", "").replace("\u309a", "")


def capture_book_frame(capture, enabled, was_open):
    """初回だけ帳面を再取得。ページ遷移時に別フレームの行と状態を混ぜない。"""
    if not enabled:
        return capture(), None
    if was_open:
        detail = capture(detail=True)
        mode = detect_book_mode(detail) if detail is not None else None
        if mode:
            return detail, mode
    screen = capture()
    mode = detect_book_mode(screen) if screen is not None else None
    if mode and not was_open:
        detail = capture(detail=True)
        if detail is not None:
            return detail, detect_book_mode(detail)
    return screen, mode


def detect_book_mode(screen):
    for mode, scale in GAME_SCALE.items():
        if _is_header(_crop(screen, scale, (200, 250, 700, 45))):
            return mode
    return None


def _crop(screen, scale, rect):
    box = scaled_xywh_to_box(tuple(v * scale for v in rect), screen.size)
    image = screen.crop(box).convert("RGB").resize(rect[2:], Image.Resampling.BILINEAR)
    return np.asarray(image, dtype=np.int16)


def _is_header(header):
    # 命名済み・識別済みの白文字、間の空白、左側まで続く金色の罫線。
    white = header[6:32].min(axis=2) > 180
    r, g, b = header[34:44, :300].transpose(2, 0, 1)
    gold = (r > 120) & (r > g + 25) & (g > b + 20)
    return (gold.mean(axis=1).max() > .75
            and white[:, 430:549].mean() > .14
            and white[:, 570:689].mean() > .14
            and white[:, 551:568].mean() < .10)


def _check(cell):
    r, g, b = cell.transpose(2, 0, 1)
    green = (g > 130) & (g > r + 65) & (g > b + 60)
    if green.mean() > .06:
        return True
    # 灰色の内部と黒い縁の両方を確認。空行や遷移中は未判定。
    gray = (cell.max(axis=2) - cell.min(axis=2) < 20) & (g > 40) & (g < 115)
    if not green.any() and gray.mean() > .065 and (cell.max(axis=2) < 40).mean() > .035:
        return False
    return None


def _name_image(rgb):
    # 白文字と暗い灰色文字を抽出し、黄色い帯と半透明の背景を除く。
    low = rgb.min(axis=2)
    ink = (low > 85) & (rgb.max(axis=2) - low < 42)
    columns = np.flatnonzero(ink.sum(axis=0) >= 3)
    if len(columns) < 18:
        return None
    end = columns[-1] + 5
    # 960×540で潰れやすい壺・香の細い画線を二値化せず残す。
    contrast = 255.0 / max(50, np.percentile(low[ink], 95) - 45)
    pixels = np.clip(255 - (low[:, :end] - 45) * contrast, 0, 255).astype(np.uint8)
    return np.repeat(pixels[:, :, None], 3, axis=2)


@lru_cache(maxsize=1)
def _book_names():
    items = ItemList()
    return {item.name for category in items.category_json_keys if category not in ("buki", "tate")
            for item in getattr(items, category)}


def _recognize(engine, batch):
    results = list(engine.ocr(batch, det=False, cls=False)[0])
    names = _book_names()
    retry = [i for i, (text, score) in enumerate(results) if text.strip() not in names or score < .8]
    if retry:
        # 誤読した行だけ輪郭を強調し、文字端に余白を付けて再認識する。
        alternate = []
        for i in retry:
            image = Image.fromarray(batch[i]).filter(ImageFilter.UnsharpMask(2, 160, 3))
            alternate.append(np.pad(np.asarray(image), ((0, 0), (6, 6), (0, 0)), constant_values=255))
        for i, (text, score) in zip(retry, engine.ocr(alternate, det=False, cls=False)[0], strict=True):
            if text.strip() in names and score >= .8:
                results[i] = (text, score)
    return results


def read_book(screen, live_mode, engine, cache=None):
    """帳面を検出したら認識件数がゼロでも店OCRへ戻さない。"""
    scale = GAME_SCALE[normalize_live_exploration_mode(live_mode)]
    if not _is_header(_crop(screen, scale, (200, 250, 700, 45))):
        return None

    panel = _crop(screen, scale, (215, 300, 665, 685))
    images, flags, indices = [], [], []
    for index in range(12):
        center = round(24 + 57.6 * index)
        row = panel[center - 23:center + 23]
        named, identified = (_check(row[:, x-22:x+22]) for x in (482, 627))
        if True not in (named, identified) and None in (named, identified):
            logger.info("名付け識別帳 %d行目: 空行またはチェック不明", index + 1)
            continue
        r, g, b = row[15:31, 390:445].transpose(2, 0, 1)
        selected = ((r > 175) & (g > 125) & (b < 115)).mean() > .6
        # 選択行の名前は右側で常に白く表示される。状態は左の2列のみで判定。
        name = _crop(screen, scale, (1010, 672, 450, 45)) if selected else row[:, :445]
        image = _name_image(name)
        if image is not None:
            images.append(image)
            flags.append(named or identified)
            indices.append(index + 1)
        else:
            logger.info("名付け識別帳 %d行目: 名前の切り出し失敗", index + 1)

    if not images:
        return IdentificationBook(())
    # 直前のページと同じ文字画像だけ再利用。チェックは毎フレーム読む。
    if cache is None:
        cache = {}
    keys = [(i, image[:, :, 0].tobytes()) for i, image in zip(indices, images)]
    missing = [i for i, key in enumerate(keys) if key not in cache]
    if missing:
        batch = [images[i] for i in missing]
        recognized = _recognize(engine(), batch)
        for i, result in zip(missing, recognized, strict=True):
            cache[keys[i]] = result
    results = [cache[key] for key in keys]
    if missing:
        logger.info("名付け識別帳 %s %s 行,チェック,名前,信頼度=%s", live_mode, screen.size,
                    [(i, flag, text, round(float(score), 3))
                     for i, flag, (text, score) in zip(indices, flags, results)])
    cache.clear()
    cache.update(zip(keys, results))
    return IdentificationBook(tuple(
        (text.strip(), flag) for (text, score), flag in zip(results, flags)
        if text.strip() and score >= .8
    ))
