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
from src.merchant_ocr import LIVE_MODE_SCALE, MERCHANT_TITLE_XYWH, TITLE_BOARD_XYWHS, read_merchant

WOOD = (199, 144, 109)  # 実際の看板の色
BUY_BACKGROUND = (130, 150, 190)
SELL_BACKGROUND = (200, 195, 105)


def screen(background, board=None, scale=1.0, areas=(MERCHANT_TITLE_XYWH,)):
    image = Image.new("RGB", BASE_CAPTURE_SIZE, background)
    if board:
        for x, y, width, height in areas:
            box = tuple(round(value * scale) for value in (x, y, x + width, y + height))
            image.paste(board, box)
    return image


class MerchantTitleBoardTest(unittest.TestCase):
    def ocr_calls(self, image, live_mode=LIVE_EXPLORATION_MODE_NONE):
        engine = Mock()
        engine.ocr.return_value = []
        self.assertIsNone(read_merchant(image, engine, Mock(), live_mode))
        return engine.ocr.call_count

    def test_title_is_read_when_board_is_shown(self):
        for mode in (
            LIVE_EXPLORATION_MODE_NONE, LIVE_EXPLORATION_MODE_1, LIVE_EXPLORATION_MODE_2, LIVE_EXPLORATION_MODE_3,
        ):
            for background in (BUY_BACKGROUND, SELL_BACKGROUND):
                with self.subTest(mode=mode, background=background):
                    image = screen(background, WOOD, LIVE_MODE_SCALE[mode])
                    self.assertEqual(self.ocr_calls(image, mode), 1)

    def test_dark_board_is_still_read(self):
        dark = tuple(round(value * 0.6) for value in WOOD)
        self.assertEqual(self.ocr_calls(screen(BUY_BACKGROUND, dark)), 1)

    def test_no_ocr_without_board(self):
        for background in (BUY_BACKGROUND, SELL_BACKGROUND, (0, 0, 0), (255, 255, 255)):
            with self.subTest(background=background):
                self.assertEqual(self.ocr_calls(screen(background)), 0)

    def test_no_ocr_when_only_one_side_is_wood(self):
        self.assertEqual(self.ocr_calls(screen(BUY_BACKGROUND, WOOD, areas=TITLE_BOARD_XYWHS[:1])), 0)


if __name__ == "__main__":
    unittest.main()
