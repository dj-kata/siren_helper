import json
import unittest
from pathlib import Path

from src.dungeon_ocr import match_dungeon


ROOT = Path(__file__).resolve().parents[1]


def bundled_dungeons():
    dungeons = []
    for path in sorted((ROOT / "data/6_dungeons").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        dungeons.append({"key": data["key"], "name": data["name"], "place_names": data.get("place_names", [])})
    return dungeons


class DungeonNameMatchTests(unittest.TestCase):
    def assert_match(self, text, expected_key):
        dungeons = bundled_dungeons()
        # 並び順で結果が変わらないことも確かめる
        for order in (dungeons, list(reversed(dungeons))):
            with self.subTest(text=text, reversed=order is not dungeons):
                dungeon, _score = match_dungeon(text, order)
                self.assertIsNotNone(dungeon)
                self.assertEqual(dungeon["key"], expected_key)

    def test_exact_names(self):
        cases = {
            "とぐろ島の神髄 5F": "toguro_shinzui",
            "とぐろ島 5F": "toguro_island",
            "推測の修験道 裏 12F": "suisoku_shugendo_ura",
            "推測の修験道 3F": "suisoku_shugendo",
            "超・神髄 10F": "cho_shinzui",
            "ワクワクもののけ道 4F": "wakuwaku_mononoke",
            "もののけ道場 1F": "mononoke_dojo",
            "罠と桃まんの領域 7F": "wana_momoman_ryoiki",
            "ＧｏＧｏダンジョン 2F": "gogo_dungeon",
        }
        for text, key in cases.items():
            self.assert_match(text, key)

    def test_longer_name_wins_when_its_tail_is_misread(self):
        # 後半を読み違えても、短い名前の部分一致に負けない
        self.assert_match("とぐろ島の神輝 1F", "toguro_shinzui")
        self.assert_match("とぐろ島の神輝 10F", "toguro_shinzui")
        self.assert_match("とぐろ島の神輝 1F Lv1 HP15/15", "toguro_shinzui")

    def test_floor_place_names(self):
        # ストーリーダンジョンなどは、階ごとに場所の名前が出る（実際の読み取り結果を含む）
        cases = {
            "そぞろケ浦 1F": "toguro_island",
            "大蛇のあぎと 30F": "toguro_island",
            "蛇頭山高層 29F": "toguro_island",
            "ジンガラ山 上り 5F": "toguro_island",
            "マムル道場 1F": "mononoke_dojo",
            "魃の砂丘 最奥 30F": "batsu_sakyu",
            "水龍の洞窟 最奥 20F": "suiryu_cave",
        }
        for text, key in cases.items():
            self.assert_match(text, key)

    def test_old_form_kanji_from_ocr(self):
        # OCR が「黄」を「黃」と読んでも黄金街道になる（実際の読み取り結果）
        self.assert_match("黃金街道 2F", "ougon_kaido")
        self.assert_match("黃金街道 L 6F", "ougon_kaido")

    def test_shorter_name_is_kept_when_followed_by_other_text(self):
        # 短い名前の後ろが階層表記や別の文字なら、長い名前へ寄せない
        self.assert_match("推測の修験道 3F Lv1 HP15/15", "suisoku_shugendo")
        self.assert_match("とぐろ島 12階", "toguro_island")


if __name__ == "__main__":
    unittest.main()
