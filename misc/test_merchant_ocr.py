"""Run: uv run python -B -m unittest misc.test_merchant_ocr"""

import unittest
from unittest.mock import Mock

from PIL import Image

from src.define import (
    BASE_CAPTURE_SIZE,
    LIVE_EXPLORATION_MODE_1,
    LIVE_EXPLORATION_MODE_2,
    LIVE_EXPLORATION_MODE_3,
    LIVE_EXPLORATION_MODE_NONE,
)
from src.merchant_ocr import LIVE_MODE_SCALE, MERCHANT_LIST_XYWH, ROW_PITCH, _scaled, _selected_row_index, read_merchant

PANEL = (45, 25, 70)
BAND = (235, 185, 60)
TEXT = (255, 255, 255)
FIRST_ROW_Y = 249  # ライブ探索モードなしの、1行目の真ん中


def list_screen(rows, selected, scale=1.0, change=lambda color: color):
    """行商人の一覧に似せた画像と、各行の真ん中の高さ。selected の行にだけ帯を付ける。"""
    image = Image.new("RGB", BASE_CAPTURE_SIZE, change(PANEL))
    left, _top, width, _height = MERCHANT_LIST_XYWH
    centers = []
    for index in range(rows):
        center = FIRST_ROW_Y + ROW_PITCH * index
        centers.append(center * scale)
        parts = [(TEXT, (left, center - 12, left + 160, center + 12))]
        if index == selected:
            parts.insert(0, (BAND, (left, center - 16, left + width, center + 16)))
        for color, box in parts:
            image.paste(change(color), tuple(round(value * scale) for value in box))
    return image, centers


class SelectedRowTest(unittest.TestCase):
    def find(self, rows, selected, mode=LIVE_EXPLORATION_MODE_NONE, **kwargs):
        scale = LIVE_MODE_SCALE[mode]
        image, centers = list_screen(rows, selected, scale, **kwargs)
        return _selected_row_index(image, _scaled(MERCHANT_LIST_XYWH, scale), centers, scale)

    def test_selected_row_in_every_position_and_mode(self):
        for mode in (
            LIVE_EXPLORATION_MODE_NONE, LIVE_EXPLORATION_MODE_1, LIVE_EXPLORATION_MODE_2, LIVE_EXPLORATION_MODE_3,
        ):
            for rows, selected in ((1, 0), (2, 1), (12, 0), (12, 6), (12, 11)):
                with self.subTest(mode=mode, rows=rows, selected=selected):
                    self.assertEqual(self.find(rows, selected, mode), selected)

    def test_selected_row_does_not_depend_on_color(self):
        changes = {
            "暗い": lambda color: tuple(round(value * 0.3) for value in color),
            "白っぽい": lambda color: tuple(round(value * 0.5 + 100) for value in color),
            "白黒": lambda color: (round(sum(color) / 3),) * 3,
            "赤が弱い": lambda color: (round(color[0] * 0.7), color[1], color[2]),
        }
        for name, change in changes.items():
            with self.subTest(name=name):
                self.assertEqual(self.find(8, 3, change=change), 3)

    def test_no_row_when_nothing_is_selected(self):
        self.assertIsNone(self.find(8, None))
        self.assertIsNone(self.find(0, None))


class ListPanelTest(unittest.TestCase):
    """一覧の窓が無い画面では、題名の文字認識を動かさない。"""

    def ocr_calls(self, image, mode=LIVE_EXPLORATION_MODE_NONE):
        engine = Mock()
        engine.ocr.return_value = []
        self.assertIsNone(read_merchant(image, engine, Mock(), mode))
        return engine.ocr.call_count

    def test_title_is_read_when_list_is_shown(self):
        for mode in (
            LIVE_EXPLORATION_MODE_NONE, LIVE_EXPLORATION_MODE_1, LIVE_EXPLORATION_MODE_2, LIVE_EXPLORATION_MODE_3,
        ):
            for rows, selected in ((1, 0), (12, 5)):
                with self.subTest(mode=mode, rows=rows):
                    image, _centers = list_screen(rows, selected, LIVE_MODE_SCALE[mode])
                    self.assertEqual(self.ocr_calls(image, mode), 1)

    def test_title_is_read_in_dark_low_resolution_capture(self):
        image, _centers = list_screen(8, 2, change=lambda color: tuple(round(value * 0.3) for value in color))
        self.assertEqual(self.ocr_calls(image.resize((960, 540))), 1)

    def test_no_ocr_without_list(self):
        noise = Image.effect_noise(BASE_CAPTURE_SIZE, 60).convert("RGB")
        for name, image in (("模様のある背景", noise), ("一色", Image.new("RGB", BASE_CAPTURE_SIZE, "white"))):
            with self.subTest(name=name):
                self.assertEqual(self.ocr_calls(image), 0)


if __name__ == "__main__":
    unittest.main()
