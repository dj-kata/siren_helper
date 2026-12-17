import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image, ImageDraw

from src.identification_book import IdentificationBook, capture_book_frame, detect_book_mode
from src.shop_ocr import ShopOcrReader


def book_screen(selected):
    image = Image.new("RGB", (1920, 1080), (50, 48, 85))
    draw = ImageDraw.Draw(image)
    draw.rectangle((150, 280, 890, 290), fill=(190, 125, 55))
    for x in (630, 770):
        for offset in range(0, 120, 10):
            draw.rectangle((x + offset, 257, x + offset + 5, 281), fill="white")
    for index, green in [(0, 697), (1, 842), (11, None)]:
        y = round(324 + 57.6 * index)
        if index == selected:
            draw.rectangle((175, y - 16, 905, y + 16), fill=(236, 190, 60))
            draw.rectangle((1010, 680, 1200, 708), fill="white")
        else:
            draw.rectangle((218, y - 15, 400, y + 15), fill="#777777")
        for x in (697, 842):
            draw.polygon(
                [(x - 20, y + 6), (x - 11, y - 7), (x - 2, y + 1),
                 (x + 20, y - 20), (x, y + 18)],
                fill="lime" if x == green else "#484848", outline="black", width=3,
            )
    return image


class IdentificationBookTest(unittest.TestCase):
    def setUp(self):
        self.reader = ShopOcrReader()
        self.reader._ocr = Mock()
        self.reader.detect_shop_message_state = Mock(side_effect=AssertionError("店OCR"))

    def test_page(self):
        names = ["ただの壺", "背中の壺", "魔物の壺"]
        self.reader._ocr.ocr.return_value = [[(name, .99) for name in names]]
        for mode, width in enumerate((1920, 1440, 1536, 1728)):
            for selected in (0, 1, 11):
                with self.subTest(mode=mode, selected=selected):
                    screen = Image.new("RGB", (1920, 1080))
                    screen.paste(book_screen(selected).resize((width, width * 9 // 16)))
                    screen = screen.resize((960, 540))
                    self.assertEqual(detect_book_mode(screen), f"type{mode}")
                    self.reader._book_cache.clear()
                    result = self.reader.read(screen, f"type{mode}")
                    self.assertEqual(result.rows, tuple(zip(names, (True, True, False))))
                    self.assertEqual(len(self.reader._ocr.ocr.call_args.args[0]), 3)

    def test_cached_names_still_read_checks(self):
        screen = book_screen(11)
        self.reader._ocr.ocr.return_value = [[("保存の壺", .99), ("保存の壺", .99), ("合成の壺", .99)]]
        self.assertFalse(self.reader.read(screen).rows[-1][1])
        screen.paste(screen.crop((673, 301, 721, 347)), (673, 935))
        self.assertTrue(self.reader.read(screen).rows[-1][1])
        self.reader._ocr.ocr.assert_called_once()

    def test_page_corrections(self):
        for anchor1, anchor2, raw, expected in [
            ("保存の壺", "変化の壺", "合成の査", "合成の壺"),
            ("守りのお香", "山彦のお香", "耐炎耐爆のお番", "耐炎耐爆のお香"),
            ("ただの杖", "封印の杖", "一時しのきの杖", "一時しのぎの杖"),
        ]:
            items = [SimpleNamespace(name=name, get=True, default_get=False)
                     for name in (anchor1, anchor2, expected)]
            uncertain = IdentificationBook(((anchor1, True), (raw, False)))
            self.assertEqual(uncertain.apply(items, str.strip), [])
            book = IdentificationBook(uncertain.rows + ((anchor2, True),))
            self.assertEqual(book.apply(items, str.strip), [expected])

    def test_detail_capture(self):
        detail = book_screen(0)
        small = detail.resize((960, 540))
        capture = Mock(side_effect=[small, detail, detail, None, small])
        self.assertEqual(capture_book_frame(capture, True, False), (detail, "type0"))
        capture.assert_called_with(detail=True)
        self.assertEqual(capture_book_frame(capture, True, True), (detail, "type0"))
        self.assertEqual(capture.call_count, 3)
        self.assertEqual(capture_book_frame(capture, True, True), (small, "type0"))

    def test_retry_only_unknown_and_low_score(self):
        self.reader._ocr.ocr.side_effect = [
            [[("薬草", .98), ("ドラゴン革", .96), ("高飛び草", .65)]],
            [[("ドラゴン草", .93), ("高飛び草", .94)]],
        ]
        result = self.reader.read(book_screen(1))
        self.assertEqual(result.rows, (("薬草", True), ("ドラゴン草", True), ("高飛び草", False)))
        self.assertEqual(len(self.reader._ocr.ocr.call_args.args[0]), 2)

    def test_retry_rejects_uncertain(self):
        self.reader._ocr.ocr.side_effect = [
            [[("印増大の巻物", .99), ("すばやさ草", .94), ("毒草", .55)]],
            [[("薬草", .6)]],
        ]
        result = self.reader.read(book_screen(11))
        self.assertEqual(result.rows, (("印増大の巻物", True), ("すばやさ草", True)))

    def test_unreadable(self):
        screen = book_screen(0)
        screen.paste("black", (0, 300, 940, 990))
        self.assertEqual(self.reader.read(screen), IdentificationBook(()))
        self.reader._ocr.ocr.assert_not_called()

    def test_normal_screen(self):
        self.reader.detect_shop_message_state.side_effect = RuntimeError("通常判定")
        with self.assertRaisesRegex(RuntimeError, "通常判定"):
            self.reader.read(Image.new("RGB", (1920, 1080), "white"))

    def test_apply(self):
        items = [SimpleNamespace(name=name, get=i != 0, default_get=i == 2)
                 for i, name in enumerate(("薬草", "ちからの草", "毒消し草", "毒草", "弟切草"))]
        book = IdentificationBook((("薬草", True), ("ちからの草", False), ("毒消し草", False),
                                   ("毒草", False), ("毒草", True), ("弟切", False)))
        self.assertEqual(book.apply(items, str.strip), ["薬草", "ちからの草"])
        self.assertEqual([item.get for item in items], [True, False, True, True, True])
        self.assertEqual(book.apply(items, str.strip), [])
