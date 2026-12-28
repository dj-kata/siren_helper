"""Run: QT_QPA_PLATFORM=offscreen uv run python -B -m unittest misc.test_shop_price"""

import importlib.machinery
import importlib.util
import os
from pathlib import Path
import shutil
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image

from src import digit_reader
from src.define import BASE_CAPTURE_SIZE, LIVE_EXPLORATION_MODE_1, PosMyItemPrice, PosShopItemPrice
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


def price_image(text):
    width, height = digit_reader.DIGIT_SIZE
    image = Image.new("RGB", ((width + 3) * len(text), height))
    cyan = (80, 220, 255)
    for index, char in enumerate(text):
        x = index * (width + 3)
        if char == ",":
            image.paste(cyan, (x, height - 5, x + 3, height))
        else:
            with Image.open(Path("data/digits") / f"{char}.png") as template:
                mask = template.convert("L").point(lambda value: 255 if value >= 128 else 0)
                image.paste(cyan, (x, 0, x + width, height), mask)
    return image


def read_shop_image(digits, ocr_price, name="ドレインバスター", color=None):
    screen = Image.new("RGB", BASE_CAPTURE_SIZE)
    x, y, width, height = PosShopItemPrice.get(None)
    if digits:
        image = price_image(digits)
        screen.paste(image, (x + width - image.width, y + (height - image.height) // 2))
    reader = ShopOcrReader()
    with (
        patch("src.shop_ocr.read_book", return_value=None),
        patch("src.shop_ocr.read_merchant", return_value=None),
        patch.object(reader, "_engine", return_value=None),
        patch.object(reader, "detect_shop_message_state", return_value=(True, True)),
        patch.object(reader, "detect_item_category", return_value=(None, 0.0)),
        patch.object(reader, "_text_color", return_value=color),
        patch.object(reader, "_read_crop", side_effect=[
            [ShopOcrText(name, 1.0, None)],
            [ShopOcrText("買値", 1.0, None), ShopOcrText(ocr_price, 1.0, None)],
        ]),
    ):
        return reader.read(screen)


class DigitReaderTest(unittest.TestCase):
    def test_price_digits(self):
        for text, expected in (
            ("3,600", 3600), (",600", None), (",160", None),
            ("1,44", None), ("1,440", 1440), ("600", 600),
        ):
            with self.subTest(text=text):
                self.assertEqual(digit_reader.read_price_digits(price_image(text)), expected)

    def test_missing_template_disables_digits(self):
        image = price_image("600")
        with tempfile.TemporaryDirectory() as temp:
            for digit in range(9):
                shutil.copyfile(Path("data/digits") / f"{digit}.png", Path(temp) / f"{digit}.png")
            with (
                patch.object(digit_reader, "DIGIT_DIR", Path(temp)),
                patch.object(digit_reader, "_templates", None),
                self.assertLogs("src.digit_reader", level="WARNING") as logs,
            ):
                self.assertIsNone(digit_reader.read_price_digits(image))
                self.assertIsNone(digit_reader.read_price_digits(image))
            self.assertEqual(len(logs.records), 1)
            message = logs.records[0].getMessage()
            self.assertIn(temp, message)
            self.assertIn("9", message.replace(temp, ""))
            self.assertIn("OCR", message)

    def test_package_includes_all_digits(self):
        from scripts.package_windows import inputs

        expected = {f"data/digits/{digit}.png" for digit in range(10)}
        self.assertEqual(expected - inputs(), set())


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

    def test_unused_staff_counts_stay_in_initial_range(self):
        # まだ振っていない杖（数の出ていない名前）は、その杖の初めの回数の幅の中だけ
        _category, names = self.apply("桜の杖", 1100, "tue")
        self.assertIn("鈍足の杖[4]", names)
        self.assertIn("かなしばりの杖[6]", names)
        self.assertNotIn("一時しのぎの杖[1]", names)
        self.assertNotIn("痛み分けの杖[1]", names)
        # 1 回振った杖は、幅から 1 を引いた中だけ（鈍足 4〜6 → 3〜5 なので [4] はありうる・[1] はありえない）
        _category, names = self.apply("桜の杖[-1]", 1100, "tue")
        self.assertIn("鈍足の杖[4]", names)
        self.assertNotIn("一時しのぎの杖[1]", names)
        # 4 回振った杖なら、初めが 4〜6 回の一時しのぎの杖の残り [1] はありうる
        _category, names = self.apply("桜の杖[-4]", 1100, "tue")
        self.assertIn("一時しのぎの杖[1]", names)
        # 「[-2]」の括弧が欠けて読まれた時は、振っていない杖とみなさず絞らない
        for text in ("桜の杖-2", "桜の杖-1]"):
            _category, names = self.apply(text, 1100, "tue")
            self.assertIn("一時しのぎの杖[1]", names)

    def test_partial_equipment_name_is_used_when_price_matches(self):
        category, names = self.apply("ドレイ", 3600, "tue")
        self.assertEqual((category, names), ("buki", ["ドレインバスター+0"]))

    def test_cut_digits_fall_back_to_ocr(self):
        result = read_shop_image(",600", "3,600")
        self.assertEqual((result.price, result.price_kind), (3600, "buy"))

    def test_cut_digits_and_ocr_keep_candidates(self):
        self.window.handle_shop_ocr_result(read_shop_image("3,600", "3,600"))
        self.assertTrue(self.window.shop_price_visible)
        result = read_shop_image(",600", ",600")
        self.assertEqual((result.price, result.price_kind, result.raw_texts[-1]), (None, "buy", ",600"))
        self.window.handle_shop_ocr_result(result)
        self.assertTrue(self.window.shop_price_visible)
        self.assertEqual(self.shown, [("buki", ["ドレインバスター+0"])])
        self.window.hide_shop_price_state.assert_not_called()

    def test_cut_price_keeps_green_name_unidentified(self):
        name = "値切りの腕輪"
        _, item = self.window.find_item_by_name(name, allow_partial=False)
        self.assertFalse(self.window.shop_price_visible)
        self.assertFalse(item.get)
        result = read_shop_image(None, ",500", name, "green")
        self.assertEqual((result.price, result.price_kind, result.raw_texts[-1]), (None, "buy", ",500"))
        self.window.handle_shop_ocr_result(result)
        self.assertEqual((result.name_color, item.get), ("green", False))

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


class MissingNameTest(unittest.TestCase):
    """持ち物の欄で名前だけ読み落とし、「売値」と値段だけになった時。"""

    def read(self, retry):
        reader = ShopOcrReader()
        sizes = []

        def ocr(image, cls=False):
            sizes.append(image.shape[1])
            if image.shape[1] == 580:
                return [[(box(392), ("売值", 0.8)), (box(540), ("25", 1.0))]]
            return [[(box(0), (retry, 0.98))]] if retry else [None]

        def box(x):
            return [[x, 8], [x + 40, 8], [x + 40, 40], [x, 40]]

        with (
            patch("src.shop_ocr.read_book", return_value=None),
            patch("src.shop_ocr.read_merchant", return_value=None),
            patch.object(reader, "_engine", return_value=SimpleNamespace(ocr=ocr)),
            patch.object(reader, "detect_shop_message_state", return_value=(False, True)),
            patch.object(reader, "detect_item_category", return_value=("kusa", 0.95)),
        ):
            return reader.read(Image.new("RGB", (1920, 1080)), LIVE_EXPLORATION_MODE_1), sizes, reader

    def test_name_is_read_again_enlarged(self):
        result, sizes, _reader = self.read("すばやさ草")
        self.assertEqual((result.item_text, result.price), ("すばやさ草", 25))
        self.assertEqual(sizes, [580, 696])

    def test_item_name_containing_price_letter_is_kept(self):
        self.assertEqual(self.read("値切りの腕輪")[0].item_text, "値切りの腕輪")

    def test_price_alone_does_not_give_other_items(self):
        # 名前が「売値」のまま値段だけで探すと、同じ値段の「めぐすり草」などが候補に出ていた
        self.assertIsNone(self.read("")[0])


if __name__ == "__main__":
    unittest.main()
