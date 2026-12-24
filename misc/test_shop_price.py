"""Run: QT_QPA_PLATFORM=offscreen uv run python -B -m unittest misc.test_shop_price"""

import importlib.machinery
import importlib.util
import os
from pathlib import Path
import time
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from src.define import PosMyItemPrice, PosShopItemPrice
from src.shop_ocr import ShopOcrReader, ShopOcrText, ShopPriceResult

APP_PATH = Path(__file__).resolve().parents[1] / "siren6_helper.pyw"


def load_app():
    loader = importlib.machinery.SourceFileLoader("siren6_helper_app", str(APP_PATH))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


def read_shop(shop_texts, my_texts=("ドレインバスター",)):
    """店売りの説明欄・値段欄の文字を決めて ShopOcrReader.read() を動かす。"""
    texts = {
        PosMyItemPrice.get(None): my_texts,
        PosShopItemPrice.get(None): shop_texts,
    }
    reader = ShopOcrReader()
    with (
        patch("src.shop_ocr.read_book", return_value=None),
        patch.object(reader, "detect_shop_message_state", return_value=(True, True)),
        # 数字の見本で読む方式は画像が要るので、この試験では使わない（文字の読み取りの結果だけで判定する）
        patch.object(reader, "_digit_price", return_value=None),
        patch.object(reader, "_keep_digit_sample", return_value=None),
        patch.object(reader, "detect_item_category", return_value=("buki", 0.9)),
        patch.object(
            reader, "_read_crop",
            side_effect=lambda _screen, crop, _label: [ShopOcrText(text, 1.0, None) for text in texts[crop]],
        ),
    ):
        return reader.read(object())


class ShopPriceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app()

    def setUp(self):
        app = self.app
        window = app.MainWindow.__new__(app.MainWindow)
        window.siren_settings = app.UserSettings()
        window.itemlist = app.ItemList()
        window.itemlist.load(window.siren_settings.params)
        for category in app.ITEM_CATEGORIES:
            for item in getattr(window.itemlist, category):
                item.get = False
        window.dungeons = []
        window.selected_dungeon_key = app.GENERIC_DUNGEON_KEY
        window.item_identification_revision = 0
        window.last_shop_result_signature = None
        window.last_shop_status_message = ""
        window.shop_price_visible = False
        window.last_shop_price_visible_time = 0.0
        for name in (
            "select_items_in_table", "show_shop_status_message", "touch_item_identification_state",
            "update_item_tables", "remember_shop_price_candidates",
        ):
            setattr(window, name, Mock())
        self.shown = []

        def show(_result, category, candidates, **_kwargs):
            window.shop_price_visible = True
            window.last_shop_price_visible_time = time.monotonic()
            self.shown.append((category, [window.format_shop_candidate(candidate) for candidate in candidates]))

        def hide():
            window.shop_price_visible = False

        window.broadcast_shop_price_state = Mock(side_effect=show)
        window.hide_shop_price_state = Mock(side_effect=hide)
        self.window = window

    def apply(self, text, price, category):
        self.window.apply_shop_price_result(ShopPriceResult(
            item_text=text, price=price, price_kind="buy", raw_texts=(text, str(price)), category_hint=category,
        ))
        return self.shown[-1]

    def test_obs_capture_keeps_previous_resolution(self):
        # OBS 経由では毎回の取得を元の解像度にしない（OBS 側の画像作りの負荷を上げないため）
        app = self.app
        window = app.MainWindow.__new__(app.MainWindow)
        calls = []
        window.capture_game_screen = lambda *, detail=False: calls.append(detail) or "image"
        window.config = Mock(shop_ocr_enabled=True, capture_mode=app.CAPTURE_MODE_OBS)
        capture, frame = window.make_frame_capture()
        self.assertEqual(capture(), "image")
        self.assertEqual(calls, [False])
        self.assertNotIn("full", frame)

    def test_partial_equipment_name_falls_back_when_price_does_not_match(self):
        category, names = self.apply("切りの", 3500, "udewa")
        self.assertEqual(category, "udewa")
        self.assertIn("値切りの腕輪", names)

        category, names = self.apply("斬りの", 300, "makimono")
        self.assertEqual(category, "makimono")
        self.assertIn("真空斬りの巻物", names)

    def test_partial_equipment_name_is_used_when_price_matches(self):
        category, names = self.apply("ドレイ", 3600, "tue")
        self.assertEqual((category, names), ("buki", ["ドレインバスター+0"]))

    def test_shop_price_with_missing_digits_is_returned_as_buy(self):
        result = read_shop(("ドレインバスター", ",600"))
        self.assertEqual((result.item_text, result.price, result.price_kind), ("ドレインバスター", None, "buy"))
        self.assertEqual(result.raw_texts[-1], ",600")

    def test_candidates_stay_visible_while_digits_are_missing(self):
        for price in ("3,600", ",600", "3,600"):
            self.window.handle_shop_ocr_result(read_shop(("ドレインバスター", price)))
            self.assertTrue(self.window.shop_price_visible, price)
        # 表示し直さない（音声案内も呼び直さない）
        self.assertEqual(self.shown, [("buki", ["ドレインバスター+0"])])
        self.window.hide_shop_price_state.assert_not_called()

    def test_candidates_stay_visible_right_after_item_is_identified(self):
        # 未識別の道具は最初の読みで識別済みになり、判定の記録が作り直される
        del self.window.touch_item_identification_state
        for price in ("3,500", ",500", "3,500"):
            self.window.handle_shop_ocr_result(read_shop(("値切りの腕輪", price), my_texts=("値切りの腕輪",)))
            self.assertTrue(self.window.shop_price_visible, price)
        self.assertEqual(self.shown, [("udewa", ["値切りの腕輪"])])

    def test_missing_digits_of_another_item_hide_candidates(self):
        self.window.handle_shop_ocr_result(read_shop(("ドレインバスター", "3,600")))
        self.window.handle_shop_ocr_result(read_shop(("見切りの盾", ",600"), my_texts=("見切りの盾",)))
        self.assertFalse(self.window.shop_price_visible)


if __name__ == "__main__":
    unittest.main()
