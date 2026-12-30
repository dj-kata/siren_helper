"""ゲームの値段の数字を、見本の絵と1文字ずつ見比べて読む。

値段は店の種類によらず同じ字形の水色の数字（0〜9とカンマ）で出る。汎用の OCR は縁取りや背景の模様・
黄色い帯で「4」と「1」、「,」と「.」を取り違えるので、水色の部分だけを抜き出して見本と比べる。
見本は data/digits/<文字>.png（白黒、DIGIT_SIZE）。見本の無い字や似ていない字があれば None を返し、
呼び出し側は今までの OCR に任せる。
"""

import re
from pathlib import Path

import numpy as np
from PIL import Image

from src.logger import get_logger

logger = get_logger(__name__, always_write=True)
DIGIT_DIR = Path("data") / "digits"
DIGIT_SIZE = (24, 32)  # 幅, 高さ
MAX_DISTANCE = 0.13  # 見本との違いがこれを超えたら読まない。実物は 0.10 以下、似た見本どうし（3と8）は 0.16（2026-12-19 実測）。見本の無い 9 を 8 などと読まないための線
_templates = None


def digit_mask(image):
    """水色の数字の部分を True にした配列。"""
    pixels = np.asarray(image.convert("RGB"), dtype=np.int16)
    r, g, b = pixels[..., 0], pixels[..., 1], pixels[..., 2]
    return (b > 190) & (g > 160) & (b > r + 15)


def split_glyphs(mask):
    """左から順に、1文字ずつの (切り出した配列, 高さの比) を返す。カンマは低く小さい。"""
    columns = mask.any(axis=0)
    glyphs = []
    x, width = 0, mask.shape[1]
    while x < width:
        if not columns[x]:
            x += 1
            continue
        start = x
        while x < width and columns[x]:
            x += 1
        part = mask[:, start:x]
        rows = np.where(part.any(axis=1))[0]
        glyph = part[rows.min(): rows.max() + 1]
        if glyph.sum() >= 6:  # 点のような雑音は捨てる
            glyphs.append((glyph, rows.min(), rows.max() + 1))
    if not glyphs:
        return []
    top = min(item[1] for item in glyphs)
    bottom = max(item[2] for item in glyphs)
    full = max(1, bottom - top)
    return [(glyph, (end - begin) / full) for glyph, begin, end in glyphs]


def normalize(glyph):
    """高さをそろえ、幅は比を保って中央に置く。"""
    height, width = glyph.shape
    target_w, target_h = DIGIT_SIZE
    scaled_w = max(1, min(target_w, round(width * target_h / height)))
    image = Image.fromarray((glyph * 255).astype(np.uint8)).resize((scaled_w, target_h), Image.Resampling.BILINEAR)
    canvas = np.zeros((target_h, target_w), dtype=np.float32)
    left = (target_w - scaled_w) // 2
    canvas[:, left:left + scaled_w] = np.asarray(image, dtype=np.float32) / 255.0
    return canvas


def load_templates():
    global _templates
    if _templates is None:
        templates = {}
        if DIGIT_DIR.exists():
            for path in sorted(DIGIT_DIR.glob("*.png")):
                char = "," if path.stem == "comma" else path.stem
                with Image.open(path) as image:
                    templates[char] = np.asarray(image.convert("L"), dtype=np.float32) / 255.0
        missing = sorted(set("0123456789") - templates.keys())
        if missing:
            logger.warning("数字の見本が不足（%s）: %s。見本を使わずOCRで読みます", ", ".join(missing), DIGIT_DIR)
            _templates = {}
        else:
            logger.info("数字の見本を%d枚読み込みました: %s", len(templates), DIGIT_DIR)
            _templates = templates
    return _templates


def read_price_digits(image):
    """値段の欄の画像から数字を読む。読めなければ None。"""
    templates = load_templates()
    digits = {char: tpl for char, tpl in templates.items() if char != ","}
    if not digits:
        return None
    text = ""
    for glyph, height_ratio in split_glyphs(digit_mask(image)):
        if height_ratio < 0.55:
            text += ","  # 背の低い字はカンマ（数字の下にある）
            continue
        sample = normalize(glyph)
        char, distance = min(
            ((char, float(np.abs(sample - tpl).mean())) for char, tpl in digits.items()),
            key=lambda item: item[1],
        )
        if distance > MAX_DISTANCE:
            return None
        text += char
    if "," in text:
        if not re.fullmatch(r"\d{1,3}(,\d{3})+", text):
            return None
        text = text.replace(",", "")
    if not text.isdecimal():
        return None
    return int(text)
