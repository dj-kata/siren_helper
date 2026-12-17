"""名付け識別帳。座標はライブ探索の枠を除いた1920×1080基準。"""
from dataclasses import dataclass

import numpy as np
from PIL import Image

from src.define import normalize_live_exploration_mode, scaled_xywh_to_box


GAME_SCALE = {"type0": 1.0, "type1": .75, "type2": .8, "type3": .9}


@dataclass(frozen=True)
class IdentificationBook:
    rows: tuple[tuple[str, bool], ...]

    def apply(self, items, normalize):
        # 部分一致や類似名で別アイテムのチェックを外さない。
        states = {}
        for name, checked in self.rows:
            states.setdefault(normalize(name), []).append(checked)
        changed = []
        for item in items:
            values = states.get(normalize(item.name), ())
            if len(values) == 1 and not item.default_get and item.get != values[0]:
                item.get = values[0]
                changed.append(item.name)
        return changed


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
    pixels = np.where(ink[:, :end], 0, 255).astype(np.uint8)
    return np.repeat(pixels[:, :, None], 3, axis=2)


def read_book(screen, live_mode, engine):
    """帳面を検出したら認識件数がゼロでも店OCRへ戻さない。"""
    scale = GAME_SCALE[normalize_live_exploration_mode(live_mode)]
    if not _is_header(_crop(screen, scale, (200, 250, 700, 45))):
        return None

    panel = _crop(screen, scale, (215, 300, 665, 685))
    images, flags = [], []
    for index in range(12):
        center = round(24 + 57.6 * index)
        row = panel[center - 23:center + 23]
        named, identified = (_check(row[:, x-22:x+22]) for x in (482, 627))
        if True not in (named, identified) and None in (named, identified):
            continue
        r, g, b = row[15:31, 390:445].transpose(2, 0, 1)
        selected = ((r > 175) & (g > 125) & (b < 115)).mean() > .6
        # 選択行の名前は右側で常に白く表示される。状態は左の2列のみで判定。
        name = _crop(screen, scale, (1010, 672, 450, 45)) if selected else row[:, :445]
        image = _name_image(name)
        if image is not None:
            images.append(image)
            flags.append(named or identified)

    if not images:
        return IdentificationBook(())
    results = engine().ocr(images, det=False, cls=False)[0]
    return IdentificationBook(tuple(
        (text.strip(), flag) for (text, score), flag in zip(results, flags)
        if text.strip() and score >= .8
    ))
