#!/usr/bin/env python3
"""Import dungeon tables from the public Dungeon Report Viewer export.

Run from the repository root with --export-js to reuse a downloaded export,
or without it to fetch exported_reports.js from the source site.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import zlib
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

BASE_URL = "https://tsuemaki-daisuki.vercel.app/"
INTERNAL_NAME_PATTERN = re.compile(r"\[[^\]]+\]")
DUNGEONS = {
    "D080": ("chinmoku_shinzui", "沈黙の神髄"),
    "D075": ("chihen_gakusha", "地変学者の実験場"),
    "D066": ("inishie_cave", "いにしえの洞窟"),
    "D067": ("furai_kaido", "風来街道"),
    "D074": ("floral_garden", "フローラルガーデン"),
    # 以下は Dungeon Report Viewer に収録されている残りのダンジョン（番号順）。
    # とぐろ島の神髄(D022)・超・神髄(D065)は fetch_siren6_dungeons.py 側で管理しているため含めない。
    "D001": ("toguro_island", "とぐろ島"),
    "D002": ("shinobi_michi", "忍び道"),
    "D003": ("yurei_sen", "幽霊船"),
    "D004": ("ougon_kaido", "黄金街道"),
    "D005": ("batsu_sakyu", "魃の砂丘"),
    "D006": ("suiryu_cave", "水龍の洞窟"),
    "D007": ("yamakagashi_touge", "ヤマカガシ峠"),
    "D008": ("onigi_island", "鬼木島"),
    "D009": ("suisoku_shugendo", "推測の修験道"),
    "D010": ("momoman_dungeon", "桃まんダンジョン"),
    "D011": ("dosukoi_dungeon", "ドスコイダンジョン"),
    "D012": ("kakaru_shini", "カカ・ルーの神意"),
    "D013": ("wanashi_nukemichi", "罠師の抜け道"),
    "D014": ("shikake_shugendo", "仕掛けの修験道"),
    "D015": ("kaimono_shugendo", "買い物上手の修験道"),
    "D016": ("dekkai_rush", "デッ怪ラッシュ"),
    "D017": ("jingi_kairou", "神器の海廊"),
    "D018": ("tue_makimono_ryoiki", "杖と巻物の領域"),
    "D019": ("suisoku_shugendo_ura", "推測の修験道 裏"),
    "D020": ("musou_island", "無双の島"),
    "D051": ("mononoke_dojo", "もののけ道場"),
    "D052": ("negai_yokoana", "願いの横穴"),
    "D068": ("gyoshuku_dangai", "凝縮の断崖"),
    "D070": ("shuryo_rensenjo", "首領の連戦場"),
    "D071": ("kunekune_tani", "くねくね谷"),
    "D072": ("ichigeki_shugendo", "一撃の修験道"),
    "D073": ("yarikuri_mori", "やりくり上手の森"),
    "D076": ("wakuwaku_mononoke", "ワクワクもののけ道"),
    "D077": ("yarisugoshi_shugendo", "やりすごしの修験道"),
    "D078": ("buki_tate_kosenjo", "武器と盾の古戦場"),
    "D079": ("wana_momoman_ryoiki", "罠と桃まんの領域"),
    "D081": ("gogo_dungeon", "ＧｏＧｏダンジョン"),
}
# Table types are positions in each floor's item_tables, not table IDs.
TABLE_TYPES = {
    0: ("floor", "enemy_drop"),
    1: ("shop",),
    2: ("change_pot",),
    3: ("todoroki_drop",),
    4: ("floating_island", "wall_pillar", "beaker_pot"),
    5: (),  # NPC exchange
    6: ("dekkai",),
    7: ("wall_pillar",),
    8: ("shop",),  # Buried shops
    9: (),  # Steal, knock, etc.
}
AVAILABILITY_KEYS = (
    "floor", "shop", "wish", "enemy_drop", "wall_pillar", "todoroki_drop",
    "floating_island", "change_pot", "beaker_pot", "fever", "dekkai", "sun", "rain",
)
MAZE_MONSTERS = {"マゼルン", "マゼモン", "マゼゴン", "マゼドン"}


def decode_export(source: str) -> tuple[list, dict, dict]:
    """Decode only the data constants; never execute downloaded JavaScript."""
    result = []
    for name in ("Reports", "Dicts", "Localization"):
        match = re.search(rf'const compressed{name}\s*=\s*"([A-Za-z0-9+/=]+)"', source)
        if not match:
            raise ValueError(f"compressed{name} was not found")
        result.append(json.loads(zlib.decompress(base64.b64decode(match[1], validate=True))))
    return tuple(result)


def localized(localization: dict, category: str, key: int) -> str:
    return localization.get(category, {}).get(str(key), {}).get("ja", "")


def convert_monsters(report: dict, dictionaries: dict, localization: dict) -> dict:
    floors = []
    for number, floor in sorted(report["floors"].items(), key=lambda pair: int(pair[0])):
        normal, maze = [], []
        dekkai = False
        for entry in sorted(floor["monster"]["monster_table"], key=lambda e: -e["weight"]):
            creature = dictionaries["creature_data"][str(entry["creature_id"])]
            if entry["weight"] <= 0 or creature["creature_kind_str"] != "monster":
                continue
            if creature["is_behemoth"]:
                dekkai = dekkai or floor["monster"]["behemoth_prob"] > 0
                continue
            name = localized(localization, "creature_name", entry["creature_id"])
            name = name or localized(localization, "actor_name", creature["actor_name"])
            if not name:
                raise ValueError(f"Unknown monster: {entry['creature_id']}")
            if INTERNAL_NAME_PATTERN.fullmatch(name):
                # 願いの横穴の [hero] のような、角かっこで囲まれた内部用の名前は実際の出現モンスターではない。
                continue
            flags = entry.get("flag", {})
            # The current UI lists naturally occurring monsters, like the existing tables.
            if any(flags.get(flag) for flag in ("MH_only", "summon_only", "boss")):
                continue
            target = maze if name in MAZE_MONSTERS else normal
            if name not in target:
                target.append(name)
        dark = bool(floor["dungeon"]["floor_type"] & 4)
        floors.append({
            "floor": int(number),
            "visibility": "暗" if dark else "明",
            "visibility_background": "#000000" if dark else "",
            "visibility_foreground": "#ffffff" if dark else "",
            "monsters": normal,
            "monster_cells": [{"name": name, "background": "", "foreground": ""} for name in normal],
            "dekkai": dekkai,
            "dekkai_monsters": ["デッ怪"] if dekkai else [],
            "dekkai_cells": [{"name": "デッ怪", "background": "#000000", "foreground": "#ffffff"}] if dekkai else [],
            "maze_monsters": maze,
            "maze_cells": [{"name": name, "background": "#00cdcd", "foreground": "#ffffff"} for name in maze],
        })
    return {"table_id": report["dungeon"]["dungeon_id"], "columns": ["階", "視界", "出現モンスター", "デッ怪", "マゼ種"], "floors": floors}


def convert_items(report: dict, dictionaries: dict, localization: dict, categories: dict) -> dict:
    table_types: dict[int, set[int]] = {}
    for floor in report["floors"].values():
        for table_type, table_id in enumerate(floor["item"]["item_tables"]):
            table_types.setdefault(table_id, set()).add(table_type)

    items = {}

    skipped_unnamed: set[int] = set()

    def add_item(item_id: int) -> dict | None:
        name = localized(localization, "item_name", item_id)
        if not name:
            # 願いの横穴などに含まれる、名前も値段も無い内部用の道具は表に出さない。
            # 値段がある道具で名前が取れない時は、データの読み違いなので止める。
            item_data = dictionaries["item_data"].get(str(item_id))
            if item_data is None:
                # 辞書に無いIDは形式の変化や入力の欠けなので、値段0の内部用アイテムとは扱わずに止める。
                raise ValueError(f"Unknown item: {item_id}")
            if item_data.get("buy_price", 0) == 0 and item_data.get("sell_price", 0) == 0:
                skipped_unnamed.add(item_id)
                return None
            raise ValueError(f"Unknown item: {item_id}")
        if name not in items:
            items[name] = {
                "name": name, "source_name": "", "category": categories.get(name, ""),
                "source_format": "tsuemaki_item_tables", "table_ids": [],
                "shop_only": False, "dekkai_reward": False,
                "available": dict.fromkeys(AVAILABILITY_KEYS, False),
                "raw_available": dict.fromkeys(AVAILABILITY_KEYS, ""),
                "other_methods": "",
            }
        return items[name]

    for table_id, types in sorted(table_types.items()):
        table = report["dungeon"]["item_tables"][str(table_id)]
        weights = {c["category_id"]: c["weight"] for c in table["categories"]}
        for entry in table["items"]:
            category_id = entry["category_id"]
            # The viewer splits sacred weapons/shields into separate categories.
            rarity = dictionaries["item_data"][str(entry["item_id"])]["rarity"]
            sacred_categories = {432758880: {1: 1045712042, 2: 1688617513}, 1852511598: {1: 1197509669, 2: 1773773493}}
            category_id = sacred_categories.get(category_id, {}).get(rarity, category_id)
            if entry["weight"] <= 0 or weights.get(category_id, 0) <= 0:
                continue
            item = add_item(entry["item_id"])
            if item is None:
                continue
            if table_id not in item["table_ids"]:
                item["table_ids"].append(table_id)
            for table_type in types:
                for method in TABLE_TYPES[table_type]:
                    item["available"][method] = True
            if types.intersection({5, 9}):
                item["other_methods"] = "交換系NPC・盗み等のテーブルを含む"

    for fixed in report["dungeon"]["item_attach"]["attach_info"].values():
        if fixed["floors"]:
            item = add_item(fixed["item_id"])
            if item is not None:
                item["other_methods"] = "確定出現"

    for item in items.values():
        # An item is shop-only if every active source table is a shop table.
        types = set().union(*(table_types[t] for t in item["table_ids"]))
        item["shop_only"] = bool(types) and types <= {1, 8} and not item["other_methods"]
        item["dekkai_reward"] = item["available"]["dekkai"]
        for method in AVAILABILITY_KEYS:
            ids = [t for t in item["table_ids"] if any(method in TABLE_TYPES[k] for k in table_types[t])]
            item["raw_available"][method] = ", ".join(f"Table #{t}" for t in ids)
    if skipped_unnamed:
        print(f"  skipped unnamed internal items: {len(skipped_unnamed)}")
    return {"columns": list(AVAILABILITY_KEYS), "table_count": len(table_types), "items": sorted(items.values(), key=lambda i: (i["category"], i["name"]))}


def convert_place_names(report: dict) -> list[str]:
    """Floor place names shown on screen instead of the dungeon name (e.g. story areas)."""
    names = []
    for _number, floor in sorted(report["floors"].items(), key=lambda pair: int(pair[0])):
        name = ((floor.get("dungeon") or {}).get("place_name") or {}).get("ja", "")
        if name and name not in names:
            names.append(name)
    return names


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export-js", type=Path)
    parser.add_argument("--output-dir", type=Path, default=Path("data/6_dungeons"))
    parser.add_argument("--item-data", type=Path, default=Path("data/6_items.json"))
    args = parser.parse_args()
    if args.export_js:
        source = args.export_js.read_text(encoding="utf-8")
    else:
        with urlopen(BASE_URL + "exported_reports.js", timeout=30) as response:
            source = response.read().decode("utf-8")
    reports, dictionaries, localization = decode_export(source)
    master = json.loads(args.item_data.read_text(encoding="utf-8"))
    categories = {i["名前"]: key for key, c in master["categories"].items() for i in c["items"]}
    by_id = {report["dungeon"]["dungeon_id"]: report for report in reports}
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for dungeon_id, (key, name) in DUNGEONS.items():
        report = by_id[dungeon_id]
        if localized(localization, "place_name", report["dungeon"]["dungeon_name"]) != name:
            raise ValueError(f"Dungeon name mismatch: {dungeon_id}")
        data = {
            "name": name, "key": key, "url": BASE_URL + f"?dungeon={dungeon_id}&lang=ja",
            "title": f"Report Viewer - {name}", "generated_at": "",
            "fetched_at": datetime.now(timezone.utc).isoformat(), "source_notes": [],
            "floor_counts": report["dungeon"]["floors"],
            "place_names": convert_place_names(report),
            "monster_table": convert_monsters(report, dictionaries, localization),
            "items": convert_items(report, dictionaries, localization, categories),
        }
        path = args.output_dir / f"{key}.json"
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"{name}: {len(data['monster_table']['floors'])} floors, {len(data['items']['items'])} items -> {path}")


if __name__ == "__main__":
    main()
