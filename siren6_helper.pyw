"""
Siren 6 Helper - メインプログラム
OBS連携でゲーム画面を自動取得しながら識別情報を管理するための骨組み。
"""

import sys
from src import app_version

if sys.argv[1:2] == ["--self-test"]:
    import cv2
    import onnxruntime
    import SpoutGL
    from PySide6.QtWidgets import QApplication
    app = QApplication([sys.argv[0]])
    sys.exit(0 if sys.argv[2:] == [app_version.current()] else 1)

import asyncio
import ctypes
import datetime
import faulthandler
import json
import math
import os
import re
import unicodedata
import threading
import traceback
import time
from difflib import SequenceMatcher
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote


def is_debug_mode_enabled_from_config():
    try:
        with open("config.json", "r", encoding="utf-8") as f:
            return bool(json.load(f).get("debug_mode", False))
    except Exception:
        return False


if getattr(sys, "frozen", False):
    os.chdir(Path(sys.executable).resolve().parent)
    try:
        Path("log").mkdir(exist_ok=True)
        _native_crash_log = open(Path("log") / "native_crash.log", "a", encoding="utf-8")
        faulthandler.enable(_native_crash_log)
    except Exception:
        pass


def startup_trace(message):
    if not getattr(sys, "frozen", False):
        return
    try:
        log_dir = Path("log")
        log_dir.mkdir(exist_ok=True)
        with (log_dir / "startup_trace.log").open("a", encoding="utf-8") as f:
            f.write(f"[{datetime.datetime.now().isoformat(timespec='seconds')}] {message}\n")
    except Exception:
        pass


startup_trace("start")

from PySide6.QtCore import QEvent, QSize, QTimer, Qt, Signal, QUrl
from PySide6.QtGui import QBrush, QColor, QFont, QIcon
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import QApplication, QMessageBox, QTableWidgetItem
from PIL import Image
startup_trace("imported PySide6")

try:
    import keyboard

    KEYBOARD_AVAILABLE = True
except ImportError:
    KEYBOARD_AVAILABLE = False
    print("警告: keyboardライブラリがインストールされていません。グローバルホットキーは無効です。")
startup_trace("imported keyboard")

from src.config import (
    ALERT_OUTPUT_SOUND,
    ALERT_OUTPUT_VOICEVOX,
    CAPTURE_MODE_DIRECT,
    CAPTURE_MODE_FULLSCREEN,
    CAPTURE_MODE_OBS,
    CAPTURE_MODE_SPOUT,
    AUTO_CAPTURE_FLOOR_INTERVAL_10,
    AUTO_CAPTURE_FLOOR_INTERVAL_25,
    AUTO_CAPTURE_FLOOR_INTERVAL_5,
    AUTO_CAPTURE_FLOOR_INTERVAL_ALL,
    CAPTURE_RESOLUTION_FULLHD,
    CAPTURE_RESOLUTION_SIZES,
    Config,
    IMAGE_SAVE_FORMAT_JPG,
    IMAGE_SAVE_JPEG_QUALITY,
    OCR_CAPTURE_SIZE,
)
startup_trace("imported src.config")
from src.config_dialog import ConfigDialog
startup_trace("imported src.config_dialog")
from src.direct_capture import capture_shiren_window
startup_trace("imported src.direct_capture")
from src.fullscreen_capture import (
    capture_shiren_dxgi,
)
startup_trace("imported src.fullscreen_capture")
from src.game_overlay import GameOverlay
startup_trace("imported src.game_overlay")
from src.spout_capture import SpoutCapture
from src.http_server import BrowserHTTPServer
startup_trace("imported src.http_server")
from src.dungeon_ocr import DungeonOcrReader
from src.dungeon_ocr import normalize_ocr_text
startup_trace("imported src.dungeon_ocr")
from src.funcs import escape_for_filename
startup_trace("imported src.funcs")
from src.item import (
    DUNGEON_ITEM_FLAG_CATEGORIES,
    ItemList,
    dungeon_item_flag_headers,
    dungeon_item_flag_insert_index,
)
startup_trace("imported src.item")
from src.define import BASE_CAPTURE_SIZE, live_exploration_mode_has_status, live_exploration_mode_label
from src.adventure_result_detector import detect_adventure_result
from src.byoyon_wall import GRID_SIZE, find_byoyon_candidates
from src.live_exploration_mode import detect_live_exploration_mode
from src.logger import get_logger
startup_trace("imported src.logger")
from src.main_window import MainWindowUI
startup_trace("imported src.main_window")
from src.manpuku_ocr import ManpukuOcrReader
startup_trace("imported src.manpuku_ocr")
from src.obs_dialog import OBSControlDialog
startup_trace("imported src.obs_dialog")
from src.obs_websocket_manager import OBSWebSocketManager
startup_trace("imported src.obs_websocket_manager")
from src.identification_book import IdentificationBook, capture_book_frame
from src.shop_ocr import ShopOcrReader, ShopPriceResult, is_cut_price
from src.merchant_ocr import MerchantList
startup_trace("imported src.shop_ocr")
from src.status_ocr import StatusOcrReader
startup_trace("imported src.status_ocr")
from src.update import start_auto_update_check
startup_trace("imported src.update")
from src.websocket_server import DataWebSocketServer
startup_trace("imported src.websocket_server")
from src.voice_guidance import VoiceGuidance, shop_price_announcement
startup_trace("imported src.voice_guidance")

logger = get_logger("new_siren6_helper")
startup_trace("created logger")

SPOUT_VOICE_ERROR_DELAY_SECONDS = 5.0
WINDOWS_APP_USER_MODEL_ID = "dj-kata.Siren6Helper"


def set_windows_app_user_model_id():
    """Windowsがタスクバー上で本アプリを一意に識別できるようにする。"""
    if sys.platform != "win32":
        return
    try:
        set_app_id = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        set_app_id.argtypes = (ctypes.c_wchar_p,)
        set_app_id.restype = ctypes.c_long
        result = set_app_id(WINDOWS_APP_USER_MODEL_ID)
        if result != 0:
            raise OSError(f"HRESULT 0x{result & 0xFFFFFFFF:08X}")
    except Exception:
        logger.warning("Windows AppUserModelIDを設定できませんでした", exc_info=True)


def application_icon_path():
    """開発実行とcx_Freeze版の両方で利用できるアイコンを返す。"""
    if getattr(sys, "frozen", False):
        base_dir = Path(sys.executable).resolve().parent
    else:
        base_dir = Path(__file__).resolve().parent
    for relative_path in (Path("src/icon.ico"), Path("icon.ico")):
        icon_path = base_dir / relative_path
        if icon_path.is_file():
            return icon_path
    return None


def write_fatal_error(exc):
    try:
        log_dir = Path("log")
        log_dir.mkdir(exist_ok=True)
        with (log_dir / "fatal_error.log").open("a", encoding="utf-8") as f:
            f.write(f"[{datetime.datetime.now().isoformat(timespec='seconds')}] {exc}\n")
            f.write(traceback.format_exc())
            f.write("\n")
    except Exception:
        pass

SWVER = app_version.current()

ITEM_CATEGORIES = ["kusa", "makimono", "udewa", "tubo", "okou", "tue", "buki", "tate"]
STAT_CATEGORIES = ["kusa", "makimono", "udewa", "tubo", "okou", "tue"]
MIN_IDENTIFIED_ITEM_MATCH_SCORE = 0.82
EQUIPMENT_PRICE_CORRECTION_MAX = 99
EQUIPMENT_BUY_CORRECTION_UNIT = 100
EQUIPMENT_SELL_CORRECTION_UNIT = 40
SHOP_PRICE_HIDE_GRACE_SECONDS = 4.0
ADVENTURE_RESULT_LATCH_GRACE_SECONDS = 10.0
ADVENTURE_RESULT_MANUAL_SAVE_GRACE_SECONDS = 3.0
MANPUKU_WARNING_SOUND_PATH = Path("data/sound/Warning-Siren04-02(Low-Long).mp3")
ENTOU_STATUS_CLEAR_MISSES = 2
ITEM_CATEGORY_LABELS = {
    "kusa": "草",
    "makimono": "巻物",
    "udewa": "腕輪",
    "tubo": "壺",
    "okou": "お香",
    "tue": "杖",
    "buki": "武器",
    "tate": "盾",
    "shokuryo": "食料",
    "momoman": "桃まん",
    "merchant": "ナゾの行商人",
}
# 識別の対象外で、名前で分かる道具。食料・桃まんは値段で呪い・祝福だけ出し、矢・石は何も出さない
STATE_ONLY_ITEM_CATEGORIES = ("shokuryo", "momoman")
# 行商人の説明欄のアイコンで種類を決める一致度の下限（2026-12-19 の実画面で正解は 0.93〜0.97）
MERCHANT_ICON_MIN_SCORE = 0.9
# OCR が旧字体・中国の簡体字で読む字（実ログ: 連擊刀・钝足の杖・売值）
OCR_VARIANT_KANJI = str.maketrans({"擊": "撃", "钝": "鈍", "值": "値", "壳": "売", "黃": "黄"})
NO_DISPLAY_ITEM_CATEGORIES = ("ya_ishi",)
NON_BLESSABLE_ITEM_CATEGORIES = {"buki", "tate", "udewa", "tubo", "tue"}
SHOP_CANDIDATE_CATEGORY_COLORS = {
    "kusa": "#e4f4dc",
    "makimono": "#fff0bf",
    "udewa": "#eadfff",
    "tubo": "#dcedff",
    "okou": "#ffe1cc",
    "tue": "#eee3d6",
}
SHOP_CATEGORY_HINTS = {
    "草": "kusa",
    "種": "kusa",
    "巻物": "makimono",
    "腕輪": "udewa",
    "壺": "tubo",
    "香": "okou",
    "杖": "tue",
    "剣": "buki",
    "刀": "buki",
    "盾": "tate",
}
DISABLED_DUNGEON_KEYS = set()
# ダンジョンを絞らず、全アイテムを候補にする選択肢。データファイルは持たない。
GENERIC_DUNGEON_KEY = "generic"
GENERIC_DUNGEON_NAME = "汎用（全アイテム）"
# コンボボックスの並び順。ここに無いダンジョンは末尾に名前順で並ぶ。
DUNGEON_DISPLAY_ORDER = [
    "toguro_shinzui", "chinmoku_shinzui", "cho_shinzui",
    "chihen_gakusha", "inishie_cave", "furai_kaido", "floral_garden",
    # 以下は Dungeon Report Viewer の番号順
    "toguro_island", "shinobi_michi", "yurei_sen", "ougon_kaido",
    "batsu_sakyu", "suiryu_cave", "yamakagashi_touge", "onigi_island",
    "suisoku_shugendo", "momoman_dungeon", "dosukoi_dungeon", "kakaru_shini",
    "wanashi_nukemichi", "shikake_shugendo", "kaimono_shugendo", "dekkai_rush",
    "jingi_kairou", "tue_makimono_ryoiki", "suisoku_shugendo_ura", "musou_island",
    "mononoke_dojo", "negai_yokoana", "gyoshuku_dangai", "shuryo_rensenjo",
    "kunekune_tani", "ichigeki_shugendo", "yarikuri_mori", "wakuwaku_mononoke",
    "yarisugoshi_shugendo", "buki_tate_kosenjo", "wana_momoman_ryoiki", "gogo_dungeon",
]
INVALID_ICON_FILENAME_CHARS = re.compile(r'[\\/:*?"<>|]+')
ICON_EXTENSIONS = [".png", ".jpg", ".jpeg", ".webp", ".gif"]
CAPTURE_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
MONSTER_ICON_FILENAME_MAP_PATH = Path("data/monster_icon_filenames.json")
MONSTER_TABLE_FLOOR_COLUMN_WIDTH = 60
MONSTER_TABLE_TEXT_COLUMN_WIDTH = 140
MONSTER_TABLE_ICON_COLUMN_WIDTH = 48
MONSTER_TABLE_ICON_SIZES = {
    "small": 24,
    "medium": 36,
    "large": 48,
}
BYOYON_GRID_MIN_SIZE = 10
BYOYON_GRID_MAX_SIZE = 25
BYOYON_GRID_CELL_SIZE = 28
MONSTER_ICON_NAME_ALIASES = {
    "洞窟マムル": "どうくつマムル",
}


class UserSettings:
    """siren6_helper.pyw と互換性のある識別・メモ設定"""

    def __init__(self, savefile="settings.json"):
        self.savefile = savefile
        self.params = self.load_settings()

    def get_default_settings(self):
        tmp = ItemList()
        ret = {
            "lx": 0,
            "ly": 0,
            "lw": 970,
            "lh": 930,
            "memo": "",
            "memo_const": {},
            "selected_dungeon": "",
            "selected_monster_floor": 1,
            "monster_table_wrap": False,
            "monster_table_icon_only": False,
            "monster_table_icon_size": "small",
            "selected_dungeon_data_tab": "アイテム",
            "selected_item_tab": 0,
            "selected_item_monster_item_tab": 0,
            "item_monster_splitter_sizes": [],
        }
        for key in ITEM_CATEGORIES:
            ret[key] = [False] * len(getattr(tmp, key))
        return ret

    def load_settings(self):
        default_val = self.get_default_settings()
        ret = {}
        try:
            with open(self.savefile, "r", encoding="utf-8") as f:
                ret = json.load(f)
        except Exception:
            logger.info("有効な識別設定ファイルなし。デフォルト値を使います。")

        for key, value in default_val.items():
            if key not in ret:
                ret[key] = value

        for key in ITEM_CATEGORIES:
            ret[key] = self._normalize_bool_list(ret.get(key, []), len(default_val[key]))

        return ret

    def _normalize_bool_list(self, values, length):
        normalized = [bool(v) for v in values[:length]]
        normalized.extend([False] * (length - len(normalized)))
        return normalized

    def save_settings(self):
        with open(self.savefile, "w", encoding="utf-8") as f:
            json.dump(self.params, f, ensure_ascii=False, indent=2)


class MainWindow(MainWindowUI):
    """メインウィンドウクラス - 制御ロジックを担当"""

    capture_processed = Signal(object)
    book_processed = Signal(object)
    global_hotkey_pressed = Signal(str)
    http_action_requested = Signal(object)

    def __init__(self):
        self.config = Config()
        super().__init__(self.config)
        self._closing = False

        self.siren_settings = UserSettings()
        self.itemlist = ItemList()
        self.itemlist.load(self.siren_settings.params)
        self.monster_icon_filename_map = self.load_monster_icon_filename_map()
        self.monster_table_updating = False
        self.dungeons = self.load_dungeon_filters()
        self.dungeon_ocr_targets = self.load_dungeon_filters(include_disabled=True)
        self.selected_dungeon_key = self.default_dungeon_key()

        self.spout_capture = SpoutCapture()
        self.obs_manager = OBSWebSocketManager()
        self.obs_manager.set_config(self.config)
        self.obs_manager.connection_changed.connect(self.on_obs_connection_changed)

        self._start_time = int(datetime.datetime.now().timestamp())
        self.capture_count = 0
        self.last_capture_time = None
        self.capture_status = self.ui.main.waiting_capture
        self.latest_screen = None
        self.capture_screen_lock = threading.Lock()
        self.last_capture_attempt_time = 0.0
        self.capture_interval = self.config.obs_capture_interval_seconds
        self.dungeon_ocr_reader = DungeonOcrReader(self.config)
        self.last_dungeon_ocr_time = 0.0
        self.last_recognized_dungeon_floor = None
        self.dungeon_ocr_interval = 3.0
        self.last_live_mode = None
        self.book_open = False
        self.last_live_mode_detect_time = 0.0
        self.live_mode_detect_interval = self.dungeon_ocr_interval
        self.last_auto_capture_result_signature = None
        self.last_auto_capture_result_seen_time = 0.0
        self.last_auto_capture_result_saved_time = 0.0
        self.shop_ocr_reader = ShopOcrReader(self.config)
        self.manpuku_ocr_reader = ManpukuOcrReader(self.config)
        self.status_ocr_reader = StatusOcrReader(self.config)
        self.manpuku_warning_sound = None
        self.manpuku_warning_audio_output = None
        self.manpuku_warning_active = False
        self.manpuku_warning_sound_error_logged = False
        self.last_manpuku_warning_state = None
        self.manpuku_warning_status_message = ""
        self.dosukoi_alert_target_active = False
        self.entou_warning_latched = False
        self.entou_status_miss_count = 0
        self.obs_dosukoi_alert_trigger_active = False
        self.obs_entou_alert_trigger_active = False
        self.voice_dosukoi_alert_active = False
        self.voice_entou_alert_active = False
        self.last_shop_result_signature = None
        self.last_shop_status_message = ""
        self.manual_shop_controls_syncing = False
        self.byoyon_drag_wall_value = None
        self.byoyon_candidates = []
        self.item_identification_revision = 0
        self.shop_candidate_history = {}
        self.shop_price_visible = False
        self.last_shop_price_visible_time = 0.0
        self.latest_shop_price_data = {
            "visible": False,
            "candidates": [],
            "updated_at": "",
        }
        self.capture_worker = None
        self.capture_worker_running = False
        self.capture_worker_lock = threading.Lock()

        self.websocket_server = None
        self.websocket_loop = None
        self.websocket_thread = None
        self.http_server = None
        self.http_server_config_signature = None
        self.http_server_voice_error = None
        self.spout_voice_wait_started_at = None
        self.voice_guidance = VoiceGuidance(self.config)
        self.game_overlay = GameOverlay(self.config)
        self.http_action_requested.connect(self.handle_http_action)
        self.start_websocket_server()
        self.start_http_server_if_enabled()
        self.init_manpuku_warning_sound()

        self.init_ui()
        self.apply_main_font()
        self.init_identification_ui()
        self.setWindowFlag(Qt.WindowStaysOnTopHint, self.config.keep_on_top)

        self.update_spout_capture()
        if self.config.capture_mode == CAPTURE_MODE_OBS:
            QTimer.singleShot(0, self.start_obs_connection)
        else:
            self.update_obs_status_label(False)

        self.main_timer = QTimer()
        self.main_timer.timeout.connect(self.main_loop)
        self.main_timer.start(250)
        self.capture_processed.connect(self.on_capture_processed)
        self.book_processed.connect(self.handle_shop_ocr_result)

        self.display_timer = QTimer()
        self.display_timer.timeout.connect(self.update_display)
        self.display_timer.timeout.connect(self.poll_runtime_voice_errors)
        self.display_timer.timeout.connect(self.update_game_overlay)
        self.display_timer.start(500)

        self.global_hotkey_pressed.connect(self.handle_global_hotkey)
        self.setup_global_hotkeys()
        self.voice_guidance.announce("startup", "シレン6ヘルパーを起動しました")
        logger.info("アプリケーション起動完了")

    @property
    def start_time(self) -> int:
        return self._start_time

    def start_obs_connection(self):
        self.obs_manager.connect()
        QTimer.singleShot(1000, self.check_obs_configuration)
        self.execute_obs_triggers("app_start")

    def start_websocket_server(self):
        """画面取得状態を外部へ配信するWebSocketサーバーを開始"""
        self.websocket_server = DataWebSocketServer(self.config.websocket_data_port)
        self.websocket_loop = asyncio.new_event_loop()

        def run_loop():
            asyncio.set_event_loop(self.websocket_loop)
            self.websocket_server.start(self.websocket_loop)
            self.websocket_loop.run_forever()

        self.websocket_thread = threading.Thread(target=run_loop, daemon=True, name="DataWebSocketThread")
        self.websocket_thread.start()

    def stop_websocket_server(self):
        if self.websocket_server:
            self.websocket_server.stop()
        if self.websocket_loop:
            self.websocket_loop.call_soon_threadsafe(self.websocket_loop.stop)
        if self.websocket_thread:
            self.websocket_thread.join(timeout=2.0)

    def http_server_signature(self):
        return (
            bool(self.config.http_server_enabled),
            self.config.http_server_host,
            int(self.config.http_server_port),
        )

    def start_http_server_if_enabled(self):
        self.stop_http_server()
        self.http_server_config_signature = self.http_server_signature()
        if not self.config.http_server_enabled:
            self.http_server_voice_error = None
            self.voice_guidance.error_state("http_server")
            self.update_http_status_label()
            return
        self.http_server = BrowserHTTPServer(
            self,
            host=self.config.http_server_host or "0.0.0.0",
            port=self.config.http_server_port,
        )
        if not self.http_server.start():
            failed_port = self.config.http_server_port
            error = self.http_server.last_error
            error_code = getattr(error, "winerror", None) or getattr(
                error,
                "errno",
                None,
            )
            if error_code in (48, 98, 10048):
                self.http_server_voice_error = (
                    f"HTTPサーバー用のポート{failed_port}は、すでにほかのアプリで使用されています"
                )
            else:
                self.http_server_voice_error = (
                    f"HTTPサーバーをポート{failed_port}で起動できません。HTTP表示NICとポート設定を確認してください"
                )
            self.http_server = None
            self.statusBar().showMessage("HTTPサーバを起動できませんでした", 5000)
            self.voice_guidance.error_state(
                "http_server",
                self.http_server_voice_error,
            )
        else:
            self.http_server_voice_error = None
            self.voice_guidance.error_state("http_server")
        self.update_http_status_label()

    def stop_http_server(self):
        if self.http_server:
            self.http_server.stop()
            self.http_server = None

    def check_obs_configuration(self):
        if self.config.capture_mode != CAPTURE_MODE_OBS:
            return

        status = self.obs_manager.get_detailed_status()
        warnings = []

        if not status["is_connected"]:
            warnings.append("・OBS WebSocketに接続できていません")
        if not status["is_source_configured"]:
            warnings.append("・監視対象ソースが設定されていません")

        if warnings:
            warning_message = "OBS設定に問題があります:\n\n" + "\n".join(warnings)
            warning_message += "\n\nOBSが起動していること及び、本アプリの設定を確認してください。"
            warning_message += "\n(メニュー: ファイル → OBS制御設定)"

            msg_box = QMessageBox(self)
            msg_box.setIcon(QMessageBox.Warning)
            msg_box.setWindowTitle("OBS設定の警告")
            msg_box.setText(warning_message)
            msg_box.setStandardButtons(QMessageBox.Ok)
            msg_box.exec()

            logger.warning(f"OBS configuration warning: {warnings}")

    def open_config_dialog(self):
        dialog = ConfigDialog(self.config, self)
        if dialog.exec():
            self.update_all_configs()
            logger.info("設定を更新しました")
            self.statusBar().showMessage("設定を更新しました", 3000)

    def open_obs_dialog(self):
        main_timer_was_active = self.main_timer.isActive()
        display_timer_was_active = self.display_timer.isActive()
        obs_monitor_was_running = getattr(self.obs_manager, "monitor_running", False)
        obs_auto_reconnect = self.obs_manager.auto_reconnect

        if main_timer_was_active:
            self.main_timer.stop()
        if display_timer_was_active:
            self.display_timer.stop()
        self.obs_manager.auto_reconnect = False
        if obs_monitor_was_running:
            self.obs_manager.stop_monitor()
        if self.capture_worker and self.capture_worker.is_alive():
            self.capture_worker.join(timeout=3.0)

        dialog_accepted = False
        try:
            dialog = OBSControlDialog(self.config, self.obs_manager, self)
            if dialog.exec():
                dialog_accepted = True
                self.update_all_configs(connect_obs=False)
                logger.info("OBS制御設定を更新しました")
                self.statusBar().showMessage("OBS制御設定を更新しました", 3000)
        finally:
            self.obs_manager.auto_reconnect = obs_auto_reconnect
            if self.config.capture_mode == CAPTURE_MODE_OBS and obs_monitor_was_running and not dialog_accepted:
                self.obs_manager.start_monitor()
            if main_timer_was_active:
                self.main_timer.start(250)
            if display_timer_was_active:
                self.display_timer.start(500)
            if dialog_accepted and self.config.capture_mode == CAPTURE_MODE_OBS:
                QTimer.singleShot(250, self.connect_obs_after_dialog)

    def update_spout_capture(self):
        self.spout_voice_wait_started_at = None
        self.voice_guidance.error_state("spout_capture")
        if self.config.capture_mode == CAPTURE_MODE_SPOUT:
            self.spout_capture.start(self.config.spout_sender_name)
        else:
            self.spout_capture.stop()

    def poll_runtime_voice_errors(self):
        if self._closing:
            return

        if self.config.http_server_enabled and (
            self.http_server is None or not self.http_server.is_running()
        ):
            self.voice_guidance.error_state(
                "http_server",
                self.http_server_voice_error
                or f"HTTPサーバーがポート{self.config.http_server_port}で停止しました",
            )
        else:
            self.voice_guidance.error_state("http_server")

        if self.config.capture_mode == CAPTURE_MODE_OBS:
            if self.obs_manager.is_connected:
                self.voice_guidance.error_state("obs_connection")
            else:
                self.voice_guidance.error_state(
                    "obs_connection",
                    "OBSに接続できません。OBSの起動とOBS制御設定を確認してください",
                )
            if self.config.monitor_source_name:
                self.voice_guidance.error_state("obs_source")
            else:
                self.voice_guidance.error_state(
                    "obs_source",
                    "OBSの監視対象ソースが設定されていません",
                )
        else:
            self.voice_guidance.error_state("obs_connection")
            self.voice_guidance.error_state("obs_source")

        if self.config.capture_mode != CAPTURE_MODE_SPOUT:
            self.spout_voice_wait_started_at = None
            self.voice_guidance.error_state("spout_capture")
            return

        status = self.spout_capture.current_status()
        if self.spout_capture.is_connected:
            self.spout_voice_wait_started_at = None
            self.voice_guidance.error_state("spout_capture")
            return
        if status and status[0] == "error":
            self.spout_voice_wait_started_at = None
            self.voice_guidance.error_state(
                "spout_capture",
                "Spoutの受信を開始できません。Spoutの設定と必要な機能を確認してください",
            )
            return
        if not status or status[0] != "waiting":
            return
        now = time.monotonic()
        if self.spout_voice_wait_started_at is None:
            self.spout_voice_wait_started_at = now
        if now - self.spout_voice_wait_started_at >= SPOUT_VOICE_ERROR_DELAY_SECONDS:
            self.voice_guidance.error_state(
                "spout_capture",
                "Spoutの映像を受信できません。OBSの起動とSpout送信名を確認してください",
            )

    def update_all_configs(self, connect_obs: bool = True):
        old_port = self.config.websocket_data_port
        old_capture_mode = self.config.capture_mode
        old_http_signature = self.http_server_config_signature
        old_alert_output = self.config.alert_output
        self.config.load_config()
        self.voice_guidance.set_config(self.config)
        self.game_overlay.set_config(self.config)
        self.obs_manager.set_config(self.config)
        self.update_spout_capture()
        self.capture_interval = self.config.obs_capture_interval_seconds
        self.apply_manpuku_warning_volume()
        if (
            old_alert_output != self.config.alert_output
            or (not self.config.dosukoi_alert_enabled and not self.config.entou_alert_enabled)
        ):
            self.stop_manpuku_warning()

        self.setWindowFlag(Qt.WindowStaysOnTopHint, self.config.keep_on_top)
        self.apply_main_font()
        if self.item_tables:
            self.update_item_tables()
        self.show()

        if old_port != self.config.websocket_data_port:
            self.stop_websocket_server()
            self.start_websocket_server()
            self.broadcast_monster_floor_state()

        if old_http_signature != self.http_server_signature():
            self.start_http_server_if_enabled()
        else:
            self.update_http_status_label()

        if self.config.capture_mode != CAPTURE_MODE_OBS:
            if self.obs_manager.is_connected or old_capture_mode == CAPTURE_MODE_OBS:
                self.obs_manager.disconnect()
            self.update_obs_status_label(False)
            self.capture_status = self.ui.main.waiting_capture
            self.update_game_overlay()
            return

        if connect_obs and not self.obs_manager.is_connected:
            self.obs_manager.connect()

        self.update_game_overlay()

    def update_game_overlay(self):
        capture_ready = bool(
            self.latest_screen is not None
            and self.capture_status == self.ui.main.capture_ok
        )
        self.game_overlay.update(
            self.last_live_mode,
            self.current_monster_floor_payload(),
            self.latest_shop_price_data,
            self.current_game_overlay_alert_messages(),
            capture_ready=capture_ready,
        )

    def current_game_overlay_alert_messages(self):
        if not self.manpuku_warning_active:
            return ()
        status = self.manpuku_warning_status_message
        messages = []
        if "ドスコイ" in status:
            messages.append("満腹度が減少しています")
        if "遠投" in status:
            messages.append("遠投状態です")
        return tuple(messages)

    def get_http_items_data(self):
        categories = []
        counts = self.get_item_stats()
        for category in ITEM_CATEGORIES:
            target = self.get_target_items(category)
            previous_buy = target[0].buy if target else None
            is_odd_price_group = False
            items = []
            for item in target:
                if item.buy != previous_buy:
                    previous_buy = item.buy
                    is_odd_price_group = not is_odd_price_group
                items.append({
                    "name": item.name,
                    "category": category,
                    "identified": bool(item.get or item.default_get),
                    "default_identified": bool(item.default_get),
                    "can_identify": category not in ("buki", "tate") and not item.default_get,
                    "demerit": bool(item.demerit),
                    "buy": item.buy,
                    "sell": item.sell,
                    "price_group_odd": is_odd_price_group,
                    "values": self.get_item_table_values(category, item),
                })
            identified, total = counts.get(category, (0, 0))
            categories.append({
                "key": category,
                "label": ITEM_CATEGORY_LABELS.get(category, category),
                "headers": self.get_item_table_headers(category),
                "identified": identified,
                "total": total,
                "items": items,
            })

        dungeon = self.current_dungeon()
        if dungeon:
            dungeon_key, dungeon_name = dungeon.get("key", ""), dungeon.get("name", "")
        elif self.selected_dungeon_key == GENERIC_DUNGEON_KEY:
            # 汎用はダンジョンデータを持たないが、/api/dungeons と同じキーと名前を返す。
            dungeon_key, dungeon_name = GENERIC_DUNGEON_KEY, GENERIC_DUNGEON_NAME
        else:
            dungeon_key, dungeon_name = "", ""
        return {
            "dungeon_key": dungeon_key,
            "dungeon_name": dungeon_name,
            "selected_floor": self.current_monster_floor(),
            "revision": self.item_identification_revision,
            "categories": categories,
        }

    def get_http_dungeons_data(self):
        return {
            "selected_dungeon_key": self.selected_dungeon_key,
            "selected_floor": self.current_monster_floor(),
            "dungeons": [
                {
                    "key": dungeon.get("key", ""),
                    "name": dungeon.get("name", ""),
                    "floor_count": len(dungeon.get("monster_floors", [])),
                }
                for dungeon in self.dungeons
            ] + [
                # 汎用も選べる項目として返す。選択中に一覧から外れて表示が古いまま残らないようにするため。
                {"key": GENERIC_DUNGEON_KEY, "name": GENERIC_DUNGEON_NAME, "floor_count": 0},
            ],
        }

    def get_http_monsters_data(self, dungeon_key):
        dungeon = next(
            (item for item in self.dungeons if item.get("key") == dungeon_key),
            None,
        )
        if dungeon is None:
            return {"dungeon_key": dungeon_key, "dungeon_name": "", "start_floor": 1, "floors": []}
        start_floor = self.current_monster_floor() if dungeon.get("key") == self.selected_dungeon_key else 1
        floors = []
        for floor in dungeon.get("monster_floors", []):
            floor_number = floor.get("floor")
            if isinstance(floor_number, int) and floor_number < start_floor:
                continue
            floors.append(self.monster_floor_payload_part(floor, floor_number))
        return {
            "dungeon_key": dungeon.get("key", ""),
            "dungeon_name": dungeon.get("name", ""),
            "start_floor": start_floor,
            "floors": floors,
        }

    def get_http_byoyon_reset_state(self):
        return {
            "revision": self.item_identification_revision,
            "grid_size": self.byoyon_table.rowCount() if self.byoyon_table else GRID_SIZE,
        }

    def get_http_shop_price_data(self):
        return {
            "latest": dict(self.latest_shop_price_data),
            "history": self.http_shop_candidate_history_payload(),
            "revision": self.item_identification_revision,
        }

    def get_http_capture_images_data(self):
        capture_dir = Path(self.config.image_save_path).expanduser()
        files = []
        try:
            if capture_dir.exists() and capture_dir.is_dir():
                for path in capture_dir.iterdir():
                    if not path.is_file() or path.suffix.lower() not in CAPTURE_IMAGE_EXTENSIONS:
                        continue
                    stat = path.stat()
                    files.append({
                        "filename": path.name,
                        "size": stat.st_size,
                        "mtime": stat.st_mtime,
                        "mtime_text": datetime.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                        "tags": self.capture_image_tags(path.name),
                        "url": f"/api/captures/files/{quote(path.name)}",
                    })
        except Exception as e:
            logger.warning(f"保存画像一覧の取得に失敗しました: {capture_dir} {e}")

        files.sort(key=lambda item: item["mtime"], reverse=True)
        return {
            "directory": str(capture_dir),
            "files": files,
        }

    def get_http_capture_image_path(self, filename):
        if not filename or "/" in filename or "\\" in filename or filename in (".", ".."):
            return None
        capture_dir = Path(self.config.image_save_path).expanduser()
        path = capture_dir / filename
        try:
            resolved_dir = capture_dir.resolve()
            resolved_path = path.resolve()
            if resolved_path.parent != resolved_dir:
                return None
            if not resolved_path.is_file() or resolved_path.suffix.lower() not in CAPTURE_IMAGE_EXTENSIONS:
                return None
            return resolved_path
        except Exception:
            return None

    def capture_image_tags(self, filename):
        stem = Path(filename).stem
        match = re.match(r"^siren6_capture_\d{8}_\d{6}(?:_(?P<suffix>.+))?$", stem)
        if not match:
            return []

        suffix = match.group("suffix") or ""
        if not suffix or re.fullmatch(r"\d+", suffix):
            return []
        if re.search(r"_.+_\d+$", f"_{suffix}"):
            suffix = re.sub(r"_\d+$", "", suffix)

        tags = []
        if re.fullmatch(r"\d+F", suffix):
            tags.append({"label": suffix, "kind": "floor"})
        elif suffix == "clear":
            tags.append({"label": "クリア", "kind": "clear"})
        elif suffix.startswith("failed"):
            tags.append({"label": "失敗", "kind": "failed"})
            mode = suffix.removeprefix("failed").lstrip("_")
            if mode:
                tags.append({"label": mode, "kind": "mode"})
        else:
            tags.append({"label": suffix, "kind": "info"})
        return tags
    @staticmethod
    def capture_image_sort_key(path):
        try:
            mtime_ns = path.stat().st_mtime_ns
        except OSError:
            mtime_ns = 0

        match = re.match(r"^siren6_capture_(\d{8}_\d{6})", path.stem)
        if match:
            try:
                captured_at = datetime.datetime.strptime(
                    match.group(1),
                    "%Y%m%d_%H%M%S",
                )
                captured_at_ns = int(captured_at.timestamp() * 1_000_000_000)
                return captured_at_ns, mtime_ns, path.name
            except ValueError:
                pass
        return mtime_ns, mtime_ns, path.name


    def generate_http_capture_tile_image(self, filenames):
        capture_paths = []
        seen = set()
        for filename in filenames:
            if not filename or filename in seen:
                continue
            seen.add(filename)
            path = self.get_http_capture_image_path(filename)
            if path is not None:
                capture_paths.append(path)

        if not capture_paths:
            return None
        capture_paths.sort(key=self.capture_image_sort_key)

        images = []
        for path in capture_paths:
            try:
                with Image.open(path) as image:
                    images.append(image.convert("RGB"))
            except Exception as e:
                logger.warning(f"タイル画像用の保存画像読み込みに失敗しました: {path} {e}")
        if not images:
            return None

        cell_width = max(image.width for image in images)
        cell_height = max(image.height for image in images)
        count = len(images)
        grid_candidates = []
        for candidate_cols in range(1, count + 1):
            candidate_rows = math.ceil(count / candidate_cols)
            aspect_ratio = (
                cell_width * candidate_cols
                / (cell_height * candidate_rows)
            )
            grid_candidates.append((
                abs(math.log(aspect_ratio)),
                candidate_cols * candidate_rows - count,
                candidate_cols,
                candidate_rows,
            ))
        _score, _empty_cells, cols, rows = min(grid_candidates)
        canvas_width = cell_width * cols
        canvas_height = cell_height * rows
        max_side = 4096
        scale = min(1.0, max_side / max(canvas_width, canvas_height))
        if scale < 1.0:
            cell_width = max(1, int(cell_width * scale))
            cell_height = max(1, int(cell_height * scale))
            canvas_width = cell_width * cols
            canvas_height = cell_height * rows

        canvas = Image.new("RGB", (canvas_width, canvas_height), (0, 0, 0))
        for index, image in enumerate(images):
            ratio = min(cell_width / image.width, cell_height / image.height)
            resized = image.resize(
                (max(1, int(image.width * ratio)), max(1, int(image.height * ratio))),
                Image.Resampling.LANCZOS,
            )
            x = (index % cols) * cell_width + (cell_width - resized.width) // 2
            y = (index // cols) * cell_height + (cell_height - resized.height) // 2
            canvas.paste(resized, (x, y))

        output = BytesIO()
        canvas.save(output, format="JPEG", quality=90, optimize=True)
        return output.getvalue()

    def http_shop_candidate_history_payload(self):
        rows = []
        for entry in self.shop_candidate_history.values():
            visible_candidates = [
                candidate
                for candidate in entry["candidates"]
                if not candidate[0].get and not candidate[0].default_get
            ]
            visible_candidates = self.sort_shop_price_candidates(visible_candidates)
            if not visible_candidates:
                continue
            rows.append({
                "display_name": entry["display_name"],
                "category": entry["category"],
                "category_label": ITEM_CATEGORY_LABELS.get(entry["category"], entry["category"]),
                "candidates": [self.shop_candidate_payload(candidate) for candidate in visible_candidates],
            })
        return rows

    def set_http_item_identified(self, payload):
        action = {
            "type": "set_item_identified",
            "payload": payload,
            "event": threading.Event(),
            "response": None,
        }
        self.http_action_requested.emit(action)
        if not action["event"].wait(timeout=3.0):
            return {"ok": False, "error": "timeout"}
        return action["response"] or {"ok": False, "error": "no response"}

    def handle_http_action(self, action):
        try:
            if action.get("type") == "set_item_identified":
                action["response"] = self.apply_http_item_identified(action.get("payload") or {})
            else:
                action["response"] = {"ok": False, "error": "unknown action"}
        except Exception as e:
            logger.error(f"HTTP操作エラー: {e}\n{traceback.format_exc()}")
            action["response"] = {"ok": False, "error": str(e)}
        finally:
            event = action.get("event")
            if event:
                event.set()

    def apply_http_item_identified(self, payload):
        category = str(payload.get("category", ""))
        name = str(payload.get("name", ""))
        identified = bool(payload.get("identified", False))
        if category not in ITEM_CATEGORIES:
            return {"ok": False, "error": "invalid category"}
        if category in ("buki", "tate"):
            return {"ok": False, "error": "武器・盾は識別状態の変更対象外です"}

        target = self.get_target_items(category)
        item = next((candidate for candidate in target if candidate.name == name), None)
        if item is None:
            return {"ok": False, "error": "item not found"}
        if item.default_get:
            return {"ok": False, "error": f"{item.name} は常に識別済みです"}

        changed = item.get != identified
        item.get = identified
        if changed:
            self.touch_item_identification_state()
        self.update_item_tables()
        self.select_items_in_table(category, [item])
        status = "識別済" if identified else "未識別"
        self.statusBar().showMessage(f"HTTP: {item.name} を{status}にしました", 3000)
        return {
            "ok": True,
            "changed": changed,
            "category": category,
            "name": item.name,
            "identified": bool(item.get),
            "items": self.get_http_items_data(),
        }

    def connect_obs_after_dialog(self):
        """OBS設定ダイアログを閉じた後にOBSへ接続する"""
        if self.config.capture_mode != CAPTURE_MODE_OBS or self.obs_manager.is_connected:
            return

        auto_reconnect = self.obs_manager.auto_reconnect
        try:
            self.obs_manager.auto_reconnect = False
            self.obs_manager.connect()
        finally:
            self.obs_manager.auto_reconnect = auto_reconnect

    def apply_main_font(self):
        font = QFont(self.font())
        font.setPointSize(self.config.main_font_size)
        self.setFont(font)

    def show_about(self):
        QMessageBox.about(
            self,
            self.ui.window.about_title,
            f"Siren 6 Helper {SWVER}\n\nauthor: dj-kata",
        )

    def init_identification_ui(self):
        self.memo_edit.setPlainText(self.siren_settings.params.get("memo", ""))
        self.load_current_const_memo()
        self.init_dungeon_combo()
        for category, table in self.all_item_tables():
            table.cellDoubleClicked.connect(
                lambda row, _column, category=category: self.toggle_item_identification(category, row)
            )
        self.mark_identified_button.clicked.connect(lambda: self.set_selected_items_identified(True))
        self.mark_unknown_button.clicked.connect(lambda: self.set_selected_items_identified(False))
        if self.item_monster_mark_identified_button:
            self.item_monster_mark_identified_button.clicked.connect(lambda: self.set_selected_items_identified(True))
        if self.item_monster_mark_unknown_button:
            self.item_monster_mark_unknown_button.clicked.connect(lambda: self.set_selected_items_identified(False))
        self.manual_shop_category_combo.currentIndexChanged.connect(
            lambda _index: self.on_manual_shop_controls_changed("item")
        )
        self.manual_shop_price_edit.textChanged.connect(lambda _text: self.on_manual_shop_controls_changed("item"))
        self.manual_shop_price_kind_group.buttonClicked.connect(
            lambda _button: self.on_manual_shop_controls_changed("item")
        )
        self.manual_shop_add_button.clicked.connect(lambda: self.add_manual_shop_candidate("item"))
        if self.item_monster_manual_shop_category_combo:
            self.item_monster_manual_shop_category_combo.currentIndexChanged.connect(
                lambda _index: self.on_manual_shop_controls_changed("item_monster")
            )
            self.item_monster_manual_shop_price_edit.textChanged.connect(
                lambda _text: self.on_manual_shop_controls_changed("item_monster")
            )
            self.item_monster_manual_shop_price_kind_group.buttonClicked.connect(
                lambda _button: self.on_manual_shop_controls_changed("item_monster")
            )
            self.item_monster_manual_shop_add_button.clicked.connect(
                lambda: self.add_manual_shop_candidate("item_monster")
            )
        self.reset_button.clicked.connect(self.reset_identification)
        self.monster_table_wrap_checkbox.setChecked(
            bool(self.siren_settings.params.get("monster_table_wrap", False))
        )
        self.monster_table_icon_only_checkbox.setChecked(
            bool(self.siren_settings.params.get("monster_table_icon_only", False))
        )
        icon_size_key = self.siren_settings.params.get("monster_table_icon_size", "small")
        icon_size_index = self.monster_table_icon_size_combo.findData(icon_size_key)
        self.monster_table_icon_size_combo.setCurrentIndex(max(0, icon_size_index))
        self.monster_table_wrap_checkbox.toggled.connect(self.on_monster_table_option_changed)
        self.monster_table_icon_only_checkbox.toggled.connect(self.on_monster_table_option_changed)
        self.monster_table_icon_size_combo.currentIndexChanged.connect(self.on_monster_table_option_changed)
        for table in self.all_monster_tables():
            table.viewport().installEventFilter(self)
        self.init_byoyon_ui()
        self.restore_gui_state()
        self.connect_gui_state_signals()
        self.update_item_tables()

    def load_dungeon_filters(self, include_disabled=False):
        dungeon_dir = Path("data/6_dungeons")
        if not dungeon_dir.exists():
            return []

        preferred_order = DUNGEON_DISPLAY_ORDER
        reverse_categories = {
            json_key: category
            for category, json_key in ItemList.category_json_keys.items()
        }
        dungeons = []

        for path in sorted(dungeon_dir.glob("*.json")):
            try:
                with path.open(encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                logger.warning(f"ダンジョンデータの読み込みに失敗しました: {path}")
                continue
            key = data.get("key") or path.stem
            if not include_disabled and key in DISABLED_DUNGEON_KEYS:
                continue

            item_names_by_category = {category: set() for category in ITEM_CATEGORIES}
            item_info_by_category = {category: {} for category in ITEM_CATEGORIES}
            for item in data.get("items", {}).get("items", []):
                category = reverse_categories.get(item.get("category", ""))
                name = item.get("name", "")
                if category and name:
                    item_names_by_category[category].add(name)
                    item_info_by_category[category][name] = item

            dungeons.append({
                "key": key,
                "name": data.get("name") or path.stem,
                "place_names": data.get("place_names", []),
                "path": str(path),
                "item_names_by_category": item_names_by_category,
                "item_info_by_category": item_info_by_category,
                "monster_floors": data.get("monster_table", {}).get("floors", []),
            })

        order = {key: index for index, key in enumerate(preferred_order)}
        return sorted(dungeons, key=lambda dungeon: (order.get(dungeon["key"], 999), dungeon["name"]))

    def load_monster_icon_filename_map(self):
        try:
            with MONSTER_ICON_FILENAME_MAP_PATH.open(encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            logger.warning(f"モンスターアイコン名対応表の読み込みに失敗しました: {MONSTER_ICON_FILENAME_MAP_PATH}")
            return {}
        if not isinstance(data, dict):
            logger.warning(f"モンスターアイコン名対応表の形式が不正です: {MONSTER_ICON_FILENAME_MAP_PATH}")
            return {}
        return {str(name): str(filename) for name, filename in data.items()}

    def default_dungeon_key(self):
        saved_key = self.siren_settings.params.get("selected_dungeon", "")
        available_keys = {dungeon["key"] for dungeon in self.dungeons} | {GENERIC_DUNGEON_KEY}
        if saved_key in available_keys:
            return saved_key
        return self.dungeons[0]["key"] if self.dungeons else ""

    def init_dungeon_combo(self):
        self.dungeon_combo.blockSignals(True)
        self.dungeon_combo.clear()
        for dungeon in self.dungeons:
            self.dungeon_combo.addItem(dungeon["name"], dungeon["key"])
        # 汎用はダンジョンデータを持たないため current_dungeon() が None になり、全アイテムが候補になる。
        self.dungeon_combo.addItem(GENERIC_DUNGEON_NAME, GENERIC_DUNGEON_KEY)

        current_index = self.dungeon_combo.findData(self.selected_dungeon_key)
        if current_index < 0 and self.dungeon_combo.count() > 0:
            current_index = 0
            self.selected_dungeon_key = self.dungeon_combo.itemData(0)
        if current_index >= 0:
            self.dungeon_combo.setCurrentIndex(current_index)

        self.dungeon_combo.blockSignals(False)
        self.dungeon_combo.currentIndexChanged.connect(self.on_dungeon_changed)
        self.monster_floor_combo.currentIndexChanged.connect(self.on_monster_floor_changed)
        self.reset_monster_floor_filter(self.siren_settings.params.get("selected_monster_floor", 1))

    def on_dungeon_changed(self, *_args):
        previous_dungeon_key = self.selected_dungeon_key
        self.save_const_memo_for_dungeon(previous_dungeon_key)
        self.selected_dungeon_key = self.dungeon_combo.currentData() or ""
        self.load_current_const_memo()
        self.reset_monster_floor_filter()
        self.update_item_tables()
        self.update_monster_table()
        self.save_current_selection()
        name = self.dungeon_combo.currentText()
        if name:
            self.statusBar().showMessage(f"ダンジョンを変更しました: {name}", 3000)

    def on_monster_floor_changed(self, *_args):
        self.update_monster_table()
        self.save_current_selection()

    def on_monster_table_option_changed(self, *_args):
        self.update_monster_table()
        self.save_current_selection()

    def all_monster_tables(self):
        return [
            table
            for table in (self.monster_table, getattr(self, "item_monster_monster_table", None))
            if table is not None
        ]

    def reset_monster_table_scrollbars(self):
        for table in self.all_monster_tables():
            table.scrollToTop()
            table.verticalScrollBar().setValue(table.verticalScrollBar().minimum())

    def all_item_table_sets(self):
        tables = [self.item_tables]
        item_monster_tables = getattr(self, "item_monster_item_tables", None)
        if item_monster_tables:
            tables.append(item_monster_tables)
        return tables

    def all_item_tables(self):
        tables = []
        for table_set in self.all_item_table_sets():
            tables.extend(table_set.items())
        return tables

    def eventFilter(self, watched, event):
        if (
            watched in [table.viewport() for table in self.all_monster_tables()]
            and event.type() == QEvent.Resize
            and self.monster_table_wrap_checkbox.isChecked()
            and not self.monster_table_updating
        ):
            QTimer.singleShot(0, self.update_monster_table)
        return super().eventFilter(watched, event)

    def restore_gui_state(self):
        tab_label = self.siren_settings.params.get("selected_dungeon_data_tab", "アイテム")
        tab_index = self.find_dungeon_data_tab(tab_label)
        if tab_index >= 0:
            self.dungeon_data_tabs.setCurrentIndex(tab_index)

        self.restore_tab_index(self.identify_tabs, self.siren_settings.params.get("selected_item_tab", 0))
        self.restore_tab_index(
            self.item_monster_identify_tabs,
            self.siren_settings.params.get("selected_item_monster_item_tab", 0),
        )
        QTimer.singleShot(0, self.restore_item_monster_splitter_sizes)

    def restore_tab_index(self, tabs, index):
        if not tabs or tabs.count() <= 0:
            return
        try:
            index = int(index)
        except (TypeError, ValueError):
            index = 0
        tabs.setCurrentIndex(min(max(index, 0), tabs.count() - 1))

    def restore_item_monster_splitter_sizes(self):
        splitter = getattr(self, "item_monster_splitter", None)
        if not splitter:
            return
        sizes = self.siren_settings.params.get("item_monster_splitter_sizes", [])
        total = sum(sizes) if isinstance(sizes, list) else 0
        if (
            isinstance(sizes, list)
            and len(sizes) == 2
            and all(isinstance(size, int) and size > 0 for size in sizes)
            and total > 0
            and all(size / total >= 0.25 for size in sizes)
        ):
            splitter.setSizes(sizes)
        else:
            width = max(2, splitter.width())
            splitter.setSizes([width // 2, width - width // 2])

    def connect_gui_state_signals(self):
        self.dungeon_data_tabs.currentChanged.connect(lambda _index: self.save_current_selection())
        self.identify_tabs.currentChanged.connect(lambda _index: self.save_current_selection())
        self.item_monster_identify_tabs.currentChanged.connect(lambda _index: self.save_current_selection())
        if self.item_monster_splitter:
            self.item_monster_splitter.splitterMoved.connect(lambda _pos, _index: self.save_current_selection())

    def save_gui_state_to_params(self):
        if self.dungeon_data_tabs:
            self.siren_settings.params["selected_dungeon_data_tab"] = self.dungeon_data_tabs.tabText(
                self.dungeon_data_tabs.currentIndex()
            )
        if self.identify_tabs:
            self.siren_settings.params["selected_item_tab"] = self.identify_tabs.currentIndex()
        if self.item_monster_identify_tabs:
            self.siren_settings.params["selected_item_monster_item_tab"] = self.item_monster_identify_tabs.currentIndex()
        if self.item_monster_splitter:
            sizes = self.item_monster_splitter.sizes()
            if len(sizes) == 2 and all(size > 0 for size in sizes):
                self.siren_settings.params["item_monster_splitter_sizes"] = sizes

    def handle_global_hotkey(self, action):
        if action == "save_image":
            self.save_image()
        elif action == "item_tab_next":
            self.move_item_category_tab(1)
        elif action == "item_tab_previous":
            self.move_item_category_tab(-1)
        elif action == "item_scroll_down":
            self.scroll_current_item_table(1)
        elif action == "item_scroll_up":
            self.scroll_current_item_table(-1)
        elif action == "monster_scroll_down":
            self.scroll_current_monster_table(1)
        elif action == "monster_scroll_up":
            self.scroll_current_monster_table(-1)
        elif action.startswith("open_dungeon_data_tab:"):
            self.open_dungeon_data_tab(action.split(":", 1)[1])
        elif action.startswith("item_tab_index:"):
            try:
                self.open_item_category_tab(int(action.split(":", 1)[1]))
            except ValueError:
                logger.warning("不正な識別タブホットキーアクション: %s", action)

    def open_dungeon_data_tab(self, label):
        if not self.dungeon_data_tabs:
            return
        tab_index = self.find_dungeon_data_tab(label)
        if tab_index >= 0:
            self.dungeon_data_tabs.setCurrentIndex(tab_index)

    def open_item_category_tab(self, tab_index):
        tabs = self.active_item_tabs()
        if not tabs or not 0 <= tab_index < tabs.count():
            return
        tabs.setCurrentIndex(tab_index)

    def active_item_tabs(self):
        if not self.dungeon_data_tabs:
            return None

        if self.is_item_monster_tab_active() and getattr(self, "item_monster_identify_tabs", None):
            return self.item_monster_identify_tabs

        current_label = self.dungeon_data_tabs.tabText(self.dungeon_data_tabs.currentIndex())
        item_index = self.find_dungeon_data_tab("アイテム")
        if item_index >= 0 and current_label != "アイテム":
            self.dungeon_data_tabs.setCurrentIndex(item_index)
        return self.identify_tabs

    def is_item_monster_tab_active(self):
        if not self.dungeon_data_tabs:
            return False
        return self.dungeon_data_tabs.tabText(self.dungeon_data_tabs.currentIndex()) == "アイテム+モンスター"

    def find_dungeon_data_tab(self, label):
        if not self.dungeon_data_tabs:
            return -1
        for index in range(self.dungeon_data_tabs.count()):
            if self.dungeon_data_tabs.tabText(index) == label:
                return index
        return -1

    def move_item_category_tab(self, delta):
        tabs = self.active_item_tabs()
        if not tabs or tabs.count() <= 0:
            return
        tabs.setCurrentIndex((tabs.currentIndex() + delta) % tabs.count())

    def scroll_current_item_table(self, direction):
        tabs = self.active_item_tabs()
        if not tabs:
            return
        table = tabs.currentWidget()
        if not table:
            return
        scroll_bar = table.verticalScrollBar()
        scroll_bar.setValue(scroll_bar.value() + direction * scroll_bar.pageStep())

    def active_monster_table(self):
        if not self.dungeon_data_tabs:
            return None

        if self.is_item_monster_tab_active() and getattr(self, "item_monster_monster_table", None):
            return self.item_monster_monster_table

        monster_index = self.find_dungeon_data_tab("モンスター")
        current_label = self.dungeon_data_tabs.tabText(self.dungeon_data_tabs.currentIndex())
        if monster_index >= 0 and current_label != "モンスター":
            self.dungeon_data_tabs.setCurrentIndex(monster_index)
        return self.monster_table

    def scroll_current_monster_table(self, direction):
        table = self.active_monster_table()
        if not table:
            return
        scroll_bar = table.verticalScrollBar()
        scroll_bar.setValue(scroll_bar.value() + direction * scroll_bar.pageStep())

    def current_dungeon(self):
        for dungeon in self.dungeons:
            if dungeon["key"] == self.selected_dungeon_key:
                return dungeon
        return None

    def get_target_items(self, category):
        items = getattr(self.itemlist, category)
        dungeon = self.current_dungeon()
        if not dungeon:
            return items
        item_names = dungeon["item_names_by_category"].get(category, set())
        return [item for item in items if item.name in item_names]

    def get_dungeon_item_info(self, category, item):
        dungeon = self.current_dungeon()
        if not dungeon:
            return {}
        return dungeon.get("item_info_by_category", {}).get(category, {}).get(item.name, {})

    def get_item_table_headers(self, category):
        headers = self.itemlist.get_table_headers(category)
        if category in DUNGEON_ITEM_FLAG_CATEGORIES:
            index = dungeon_item_flag_insert_index(headers)
            return headers[:index] + dungeon_item_flag_headers(category) + headers[index:]
        return headers

    def get_item_table_values(self, category, item):
        values = [
            self.to_single_line(value)
            for value in self.itemlist.get_table_values(category, item)
        ]
        if category not in DUNGEON_ITEM_FLAG_CATEGORIES:
            return values
        item_info = self.get_dungeon_item_info(category, item)
        flag_values_by_header = {
            "店売限定": "○" if item_info.get("shop_only") else "",
            "デッ怪報酬": "○" if item_info.get("dekkai_reward") else "",
        }
        flag_values = [
            flag_values_by_header.get(header, "")
            for header in dungeon_item_flag_headers(category)
        ]
        index = dungeon_item_flag_insert_index(self.itemlist.get_table_headers(category))
        return values[:index] + flag_values + values[index:]

    def get_all_items(self, category):
        return getattr(self.itemlist, category)

    def reset_monster_floor_filter(self, preferred_floor=None):
        if not self.monster_floor_combo:
            return

        self.monster_floor_combo.blockSignals(True)
        self.monster_floor_combo.clear()
        dungeon = self.current_dungeon()
        floors = []
        if dungeon:
            floors = [
                floor.get("floor")
                for floor in dungeon.get("monster_floors", [])
                if isinstance(floor.get("floor"), int)
            ]
        max_floor = max(floors) if floors else 99
        for floor in range(1, max_floor + 1):
            self.monster_floor_combo.addItem(f"{floor}F以降", floor)
        index = 0 if self.monster_floor_combo.count() else -1
        if isinstance(preferred_floor, int):
            preferred_index = self.monster_floor_combo.findData(preferred_floor)
            if preferred_index >= 0:
                index = preferred_index
        self.monster_floor_combo.setCurrentIndex(index)
        self.monster_floor_combo.blockSignals(False)

    def update_monster_table(self, *_args):
        monster_tables = self.all_monster_tables()
        if not monster_tables:
            return
        if self.monster_table_updating:
            return

        dungeon = self.current_dungeon()
        floors = dungeon.get("monster_floors", []) if dungeon else []
        start_floor = self.monster_floor_combo.currentData() if self.monster_floor_combo else 1
        if not isinstance(start_floor, int):
            start_floor = 1
        target = [
            floor
            for floor in floors
            if not isinstance(floor.get("floor"), int) or floor.get("floor") >= start_floor
        ]

        self.monster_table_updating = True
        try:
            for table in monster_tables:
                table.setUpdatesEnabled(False)
                table.clearSpans()
                if self.monster_table_wrap_checkbox.isChecked():
                    self.update_wrapped_monster_table(table, target)
                else:
                    self.update_flat_monster_table(table, target)
        finally:
            for table in monster_tables:
                table.setUpdatesEnabled(True)
            self.monster_table_updating = False

        self.broadcast_monster_floor_state()

    def update_flat_monster_table(self, table, target):
        table.setRowCount(len(target))
        monster_slots = max((len(floor.get("monster_cells") or floor.get("monsters", [])) for floor in target), default=0)
        dekkai_slots = max((len(floor.get("dekkai_cells") or floor.get("dekkai_monsters", [])) for floor in target), default=0)
        maze_slots = max((len(floor.get("maze_cells") or floor.get("maze_monsters", [])) for floor in target), default=0)
        headers = (
            ["階"]
            + [f"M{i}" for i in range(1, monster_slots + 1)]
            + [f"デッ怪{i}" for i in range(1, dekkai_slots + 1)]
            + [f"マゼ種{i}" for i in range(1, maze_slots + 1)]
        )
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.horizontalHeader().setStretchLastSection(True)
        table.setColumnWidth(0, MONSTER_TABLE_FLOOR_COLUMN_WIDTH)
        table.setIconSize(self.monster_table_icon_size())
        monster_column_width = self.monster_table_column_width()
        for column in range(1, len(headers)):
            table.setColumnWidth(column, monster_column_width)

        row_height = self.monster_table_row_height(table)
        table.verticalHeader().setDefaultSectionSize(row_height)

        for row, floor in enumerate(target):
            self.set_monster_table_item(table, row, 0, self.format_floor_label(floor.get("floor", "")))

            column = 1
            column = self.fill_monster_cells(table, row, column, monster_slots, floor, "monster_cells", "monsters")
            column = self.fill_monster_cells(table, row, column, dekkai_slots, floor, "dekkai_cells", "dekkai_monsters")
            self.fill_monster_cells(table, row, column, maze_slots, floor, "maze_cells", "maze_monsters")
            table.setRowHeight(row, row_height)

    def update_wrapped_monster_table(self, table, target):
        cell_column_count = self.wrapped_monster_cell_column_count(table)
        headers = ["階"] + [f"M{i}" for i in range(1, cell_column_count + 1)]
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.horizontalHeader().setStretchLastSection(False)
        table.setColumnWidth(0, MONSTER_TABLE_FLOOR_COLUMN_WIDTH)
        table.setIconSize(self.monster_table_icon_size())
        monster_column_width = self.monster_table_column_width()
        for column in range(1, len(headers)):
            table.setColumnWidth(column, monster_column_width)

        row_height = self.monster_table_row_height(table)
        table.verticalHeader().setDefaultSectionSize(row_height)
        row = 0
        floor_rows = []
        for floor in target:
            cells = self.monster_floor_table_cells(floor)
            visual_row_count = max(1, (len(cells) + cell_column_count - 1) // cell_column_count)
            floor_rows.append((floor, cells, row, visual_row_count))
            row += visual_row_count

        table.setRowCount(row)
        for floor, cells, start_row, visual_row_count in floor_rows:
            self.set_monster_table_item(table, start_row, 0, self.format_floor_label(floor.get("floor", "")))
            if visual_row_count > 1:
                table.setSpan(start_row, 0, visual_row_count, 1)

            for visual_row in range(visual_row_count):
                table_row = start_row + visual_row
                table.setRowHeight(table_row, row_height)
                for column_offset in range(cell_column_count):
                    cell_index = visual_row * cell_column_count + column_offset
                    table_column = column_offset + 1
                    if cell_index < len(cells):
                        cell = cells[cell_index]
                        self.set_monster_table_item(
                            table,
                            table_row,
                            table_column,
                            self.monster_table_cell_text(cell),
                            cell.get("background", ""),
                            cell.get("foreground", ""),
                            cell.get("name", ""),
                            cell.get("group", ""),
                        )
                    else:
                        self.set_monster_table_item(table, table_row, table_column, "")

    def monster_table_column_width(self):
        icon_size = self.monster_table_icon_size().width()
        if self.monster_table_icon_only_checkbox.isChecked():
            return max(MONSTER_TABLE_ICON_COLUMN_WIDTH, icon_size + 24)
        return max(MONSTER_TABLE_TEXT_COLUMN_WIDTH, icon_size + 118)

    def monster_table_row_height(self, table):
        return max(table.fontMetrics().height() + 8, self.monster_table_icon_size().height() + 8)

    def monster_table_icon_size(self):
        size_key = self.monster_table_icon_size_combo.currentData()
        icon_size = MONSTER_TABLE_ICON_SIZES.get(size_key, MONSTER_TABLE_ICON_SIZES["small"])
        return QSize(icon_size, icon_size)

    def wrapped_monster_cell_column_count(self, table):
        available_width = max(1, table.viewport().width() - MONSTER_TABLE_FLOOR_COLUMN_WIDTH - 4)
        return max(1, available_width // self.monster_table_column_width())

    def monster_floor_table_cells(self, floor):
        cells = []
        for cell_key, names_key, group in (
            ("monster_cells", "monsters", "normal"),
            ("dekkai_cells", "dekkai_monsters", "dekkai"),
            ("maze_cells", "maze_monsters", "maze"),
        ):
            for cell in self.get_monster_cells(floor, cell_key, names_key):
                merged = dict(cell)
                merged["group"] = group
                cells.append(merged)
        return cells

    def get_monster_cells(self, floor, cell_key, names_key):
        cells = floor.get(cell_key)
        if not cells:
            cells = [{"name": name} for name in floor.get(names_key, [])]
        return cells

    def selected_monster_floor(self):
        dungeon = self.current_dungeon()
        floors = dungeon.get("monster_floors", []) if dungeon else []
        selected_floor = self.monster_floor_combo.currentData() if self.monster_floor_combo else 1
        if not isinstance(selected_floor, int):
            selected_floor = 1
        return self.monster_floor_by_number(floors, selected_floor)

    def monster_floor_by_number(self, floors, floor_number):
        for floor in floors:
            if floor.get("floor") == floor_number:
                return floor
        return None

    def monster_group_entries(self, floor, cell_key, names_key, group):
        cells = floor.get(cell_key) if floor else []
        if not cells:
            cells = [{"name": name} for name in floor.get(names_key, [])] if floor else []
        entries = []
        seen = set()
        for cell in cells:
            name = cell.get("name", "")
            if not name or name in seen:
                continue
            seen.add(name)
            entries.append({
                "name": name,
                "group": group,
                "icon_sources": self.monster_icon_sources(name),
                "background": cell.get("background", ""),
                "foreground": cell.get("foreground", ""),
            })
        return entries

    def safe_icon_filename(self, name):
        filename = INVALID_ICON_FILENAME_CHARS.sub("_", str(name).replace("\xa0", " "))
        return filename.strip(" .")

    def monster_icon_sources(self, name):
        filenames = []
        for candidate in (name, MONSTER_ICON_NAME_ALIASES.get(name, "")):
            filename = self.monster_icon_filename_map.get(candidate) or self.safe_icon_filename(candidate)
            if filename and filename not in filenames:
                filenames.append(filename)
        if not filenames:
            return []

        icon_dir = Path("data/icons")
        template_icon_dir = Path("../data/icons")
        if icon_dir.exists():
            existing = []
            for filename in filenames:
                existing.extend(
                    path
                    for path in icon_dir.glob(f"{filename}.*")
                    if path.suffix.lower() in ICON_EXTENSIONS
                )
            if existing:
                order = {extension: index for index, extension in enumerate(ICON_EXTENSIONS)}
                existing.sort(key=lambda path: order.get(path.suffix.lower(), 999))
                return [
                    (template_icon_dir / path.name).as_posix()
                    for path in existing
                ] + [path.as_posix() for path in existing]

        return [
            path.as_posix()
            for filename in filenames
            for extension in ICON_EXTENSIONS
            for path in (
                template_icon_dir / f"{filename}{extension}",
                icon_dir / f"{filename}{extension}",
            )
        ]

    def current_monster_floor_payload(self):
        dungeon = self.current_dungeon()
        floors = dungeon.get("monster_floors", []) if dungeon else []
        selected_floor = self.monster_floor_combo.currentData() if self.monster_floor_combo else 1
        if not isinstance(selected_floor, int):
            selected_floor = 1
        floor = self.monster_floor_by_number(floors, selected_floor)
        next_floor_number = selected_floor + 1
        next_floor = self.monster_floor_by_number(floors, next_floor_number)

        groups = self.monster_floor_groups(floor)

        return {
            "dungeon_key": dungeon.get("key", "") if dungeon else "",
            "dungeon_name": dungeon.get("name", "") if dungeon else "",
            "floor": selected_floor,
            "floor_label": self.format_floor_label(selected_floor),
            "visibility": floor.get("visibility", "") if floor else "",
            "groups": groups,
            "monsters": [monster for group in groups for monster in group["monsters"]],
            "next_floor": self.monster_floor_payload_part(next_floor, next_floor_number)
            if next_floor
            else None,
        }

    def hidden_monster_floor_payload(self, dungeon_key="", dungeon_name=""):
        return self.current_monster_floor_payload()

    def monster_floor_groups(self, floor):
        return [
            {
                "key": "normal",
                "label": "出現モンスター",
                "monsters": self.monster_group_entries(floor, "monster_cells", "monsters", "normal"),
            },
            {
                "key": "dekkai",
                "label": "デッ怪",
                "monsters": self.monster_group_entries(floor, "dekkai_cells", "dekkai_monsters", "dekkai"),
            },
            {
                "key": "maze",
                "label": "マゼ種",
                "monsters": self.monster_group_entries(floor, "maze_cells", "maze_monsters", "maze"),
            },
        ]

    def monster_floor_payload_part(self, floor, floor_number):
        groups = self.monster_floor_groups(floor)
        return {
            "floor": floor_number,
            "floor_label": self.format_floor_label(floor_number),
            "visibility": floor.get("visibility", "") if floor else "",
            "groups": groups,
            "monsters": [monster for group in groups for monster in group["monsters"]],
        }

    def broadcast_monster_floor_state(self):
        if not self.websocket_server:
            return
        self.websocket_server.update_monster_floor_data(self.current_monster_floor_payload())

    def hide_monster_floor_state(self, dungeon_key="", dungeon_name=""):
        if not self.websocket_server:
            return
        self.websocket_server.update_monster_floor_data(self.current_monster_floor_payload())

    def format_floor_label(self, floor):
        return f"{floor}F" if isinstance(floor, int) else str(floor)

    def fill_monster_cells(self, table, row, start_column, slot_count, floor, cell_key, names_key):
        cells = self.get_monster_cells(floor, cell_key, names_key)
        group = {
            "monster_cells": "normal",
            "dekkai_cells": "dekkai",
            "maze_cells": "maze",
        }.get(cell_key, "")
        for offset in range(slot_count):
            if offset < len(cells):
                cell = dict(cells[offset])
                cell["group"] = group
                self.set_monster_table_item(
                    table,
                    row,
                    start_column + offset,
                    self.monster_table_cell_text(cell),
                    cell.get("background", ""),
                    cell.get("foreground", ""),
                    cell.get("name", ""),
                    group,
                )
            else:
                self.set_monster_table_item(table, row, start_column + offset, "")
        return start_column + slot_count

    def monster_table_cell_text(self, cell):
        if self.monster_table_icon_only_checkbox.isChecked() and cell.get("group") != "dekkai":
            return ""
        return cell.get("name", "")

    def monster_icon_path(self, name):
        for candidate in (name, MONSTER_ICON_NAME_ALIASES.get(name, "")):
            filename = self.monster_icon_filename_map.get(candidate) or self.safe_icon_filename(candidate)
            if not filename:
                continue
            for extension in ICON_EXTENSIONS:
                path = Path("data/icons") / f"{filename}{extension}"
                if path.exists():
                    return path
        return None

    def set_monster_table_item(self, table, row, column, value, background="", foreground="", monster_name="", group=""):
        cell = QTableWidgetItem(str(value))
        background_color = QColor(background)
        if background and background_color.isValid():
            cell.setBackground(QBrush(background_color))
        foreground_color = QColor(foreground)
        if foreground and foreground != background and foreground_color.isValid():
            cell.setForeground(QBrush(foreground_color))
        if monster_name and group != "dekkai":
            icon_path = self.monster_icon_path(monster_name)
            if icon_path:
                cell.setIcon(QIcon(str(icon_path)))
                cell.setToolTip(monster_name)
        if monster_name and self.monster_table_icon_only_checkbox.isChecked():
            cell.setToolTip(monster_name)
        table.setItem(row, column, cell)

    def set_selected_items_identified(self, identified: bool):
        tabs = self.active_item_tabs()
        if not tabs:
            return
        category = ITEM_CATEGORIES[tabs.currentIndex()]
        if category in ("buki", "tate"):
            self.statusBar().showMessage("武器・盾は識別状態の変更対象外です", 3000)
            return

        table = tabs.currentWidget()
        selected_rows = sorted({index.row() for index in table.selectionModel().selectedRows()})
        if not selected_rows:
            self.statusBar().showMessage("変更する行を選択してください", 3000)
            return

        target = self.get_target_items(category)
        changed = False
        for row in selected_rows:
            if 0 <= row < len(target):
                if target[row].default_get:
                    continue
                changed = changed or target[row].get != identified
                target[row].get = identified

        if changed:
            self.touch_item_identification_state()
        self.update_item_tables()
        self.statusBar().showMessage("識別状態を更新しました", 3000)

    def toggle_item_identification(self, category, row):
        if category in ("buki", "tate"):
            self.statusBar().showMessage("武器・盾は識別状態の変更対象外です", 3000)
            return

        target = self.get_target_items(category)
        if not 0 <= row < len(target):
            return

        item = target[row]
        if item.default_get:
            self.statusBar().showMessage(f"{item.name} は常に識別済みです", 3000)
            return
        item.get = not item.get
        self.touch_item_identification_state()
        self.update_item_tables()
        self.select_items_in_table(category, [item])
        status = "識別済" if item.get else "未識別"
        self.statusBar().showMessage(f"{item.name} を{status}にしました", 3000)

    def reset_identification(self):
        self.itemlist.reset()
        self.shop_candidate_history.clear()
        self.touch_item_identification_state()
        self.memo_edit.clear()
        self.reset_manual_shop_search()
        self.reset_byoyon_wall()
        self.reset_monster_floor_filter()
        self.update_monster_table()
        self.update_item_tables()
        self.statusBar().showMessage("リセットしました", 3000)

    def init_byoyon_ui(self):
        if not self.byoyon_table:
            return
        self.byoyon_table.cellPressed.connect(self.start_byoyon_wall_drag)
        self.byoyon_table.cellEntered.connect(self.drag_byoyon_wall_cell)
        self.byoyon_calculate_button.clicked.connect(self.calculate_byoyon_wall)
        self.byoyon_reset_button.clicked.connect(self.reset_byoyon_wall)
        self.byoyon_size_minus_button.clicked.connect(
            lambda: self.resize_byoyon_grid(-1)
        )
        self.byoyon_size_plus_button.clicked.connect(
            lambda: self.resize_byoyon_grid(1)
        )
        self.byoyon_candidate_combo.currentIndexChanged.connect(
            self.on_byoyon_candidate_changed
        )
        self.setup_byoyon_grid(GRID_SIZE, set())
        self.clear_byoyon_candidates()
        self.update_byoyon_wall_cells()

    def setup_byoyon_grid(self, grid_size, walls):
        self.byoyon_table.setRowCount(grid_size)
        self.byoyon_table.setColumnCount(grid_size)
        self.byoyon_table.setFixedSize(
            grid_size * BYOYON_GRID_CELL_SIZE + 6,
            grid_size * BYOYON_GRID_CELL_SIZE + 6,
        )
        for index in range(grid_size):
            self.byoyon_table.setColumnWidth(index, BYOYON_GRID_CELL_SIZE)
            self.byoyon_table.setRowHeight(index, BYOYON_GRID_CELL_SIZE)
        for row in range(grid_size):
            for column in range(grid_size):
                item = self.byoyon_table.item(row, column)
                if item is None:
                    item = QTableWidgetItem("")
                    self.byoyon_table.setItem(row, column, item)
                item.setData(Qt.UserRole, (row, column) in walls)
        self.update_byoyon_size_controls()

    def resize_byoyon_grid(self, delta):
        grid_size = self.byoyon_table.rowCount()
        new_size = min(
            BYOYON_GRID_MAX_SIZE,
            max(BYOYON_GRID_MIN_SIZE, grid_size + delta),
        )
        if new_size == grid_size:
            return
        walls = {
            (row, column)
            for row, column in self.current_byoyon_walls()
            if row < new_size and column < new_size
        }
        self.byoyon_drag_wall_value = None
        self.clear_byoyon_candidates()
        self.setup_byoyon_grid(new_size, walls)
        self.update_byoyon_wall_cells()

    def update_byoyon_size_controls(self):
        grid_size = self.byoyon_table.rowCount()
        self.byoyon_size_label.setText(f"{grid_size} x {grid_size}")
        self.byoyon_size_minus_button.setEnabled(grid_size > BYOYON_GRID_MIN_SIZE)
        self.byoyon_size_plus_button.setEnabled(grid_size < BYOYON_GRID_MAX_SIZE)

    def start_byoyon_wall_drag(self, row, column):
        if not (QApplication.mouseButtons() & Qt.LeftButton):
            return
        item = self.byoyon_table.item(row, column)
        if item is None:
            return
        self.byoyon_drag_wall_value = not bool(item.data(Qt.UserRole))
        self.set_byoyon_wall_cell(row, column, self.byoyon_drag_wall_value)

    def drag_byoyon_wall_cell(self, row, column):
        if not (QApplication.mouseButtons() & Qt.LeftButton):
            self.byoyon_drag_wall_value = None
            return
        if self.byoyon_drag_wall_value is None:
            item = self.byoyon_table.item(row, column)
            if item is None:
                return
            self.byoyon_drag_wall_value = not bool(item.data(Qt.UserRole))
        self.set_byoyon_wall_cell(row, column, self.byoyon_drag_wall_value)

    def set_byoyon_wall_cell(self, row, column, wall_value):
        item = self.byoyon_table.item(row, column)
        if item is None or bool(item.data(Qt.UserRole)) == wall_value:
            return
        item.setData(Qt.UserRole, wall_value)
        self.clear_byoyon_candidates()
        self.update_byoyon_wall_cells()

    def reset_byoyon_wall(self):
        if not self.byoyon_table:
            return
        for row in range(self.byoyon_table.rowCount()):
            for column in range(self.byoyon_table.columnCount()):
                item = self.byoyon_table.item(row, column)
                if item is not None:
                    item.setData(Qt.UserRole, False)
        self.byoyon_drag_wall_value = None
        self.clear_byoyon_candidates()
        self.update_byoyon_wall_cells()

    def calculate_byoyon_wall(self):
        walls = self.current_byoyon_walls()
        self.clear_byoyon_candidates()
        if not walls:
            self.set_byoyon_message("壁を指定してください")
            return

        candidates = find_byoyon_candidates(walls, self.byoyon_table.rowCount())
        if not candidates:
            self.set_byoyon_message("不可能")
            self.update_byoyon_wall_cells()
            return

        self.byoyon_candidates = candidates
        self.byoyon_candidate_combo.blockSignals(True)
        self.byoyon_candidate_combo.clear()
        for index, candidate in enumerate(candidates, start=1):
            self.byoyon_candidate_combo.addItem(f"{index}: {candidate.display_text}")
        self.byoyon_candidate_combo.setCurrentIndex(0)
        self.byoyon_candidate_combo.blockSignals(False)
        self.show_selected_byoyon_candidate()

    def clear_byoyon_candidates(self):
        self.byoyon_candidates = []
        if self.byoyon_candidate_combo:
            self.byoyon_candidate_combo.blockSignals(True)
            self.byoyon_candidate_combo.clear()
            self.byoyon_candidate_combo.blockSignals(False)
        self.set_byoyon_message("")

    def on_byoyon_candidate_changed(self, _index):
        self.show_selected_byoyon_candidate()

    def show_selected_byoyon_candidate(self):
        index = self.byoyon_candidate_combo.currentIndex()
        if not 0 <= index < len(self.byoyon_candidates):
            self.update_byoyon_wall_cells()
            return
        candidate = self.byoyon_candidates[index]
        landing_cell = self.last_byoyon_path_cell(candidate)
        if candidate.path[-1].row is None:
            landing_text = " / 落下: 範囲外"
        elif landing_cell is not None:
            landing_text = f" / 落下: {landing_cell[0] + 1}行{landing_cell[1] + 1}列"
        else:
            landing_text = ""
        self.set_byoyon_message(
            f"{index + 1}/{len(self.byoyon_candidates)}  "
            f"{candidate.display_text}{landing_text}"
        )
        self.update_byoyon_wall_cells(candidate)

    def set_byoyon_message(self, message):
        if self.byoyon_message_label:
            self.byoyon_message_label.setText(message)

    def current_byoyon_walls(self):
        walls = set()
        if not self.byoyon_table:
            return walls
        for row in range(self.byoyon_table.rowCount()):
            for column in range(self.byoyon_table.columnCount()):
                item = self.byoyon_table.item(row, column)
                if item is not None and bool(item.data(Qt.UserRole)):
                    walls.add((row, column))
        return walls

    def update_byoyon_wall_cells(self, candidate=None):
        if not self.byoyon_table:
            return
        wall_brush = QBrush(QColor("#b12ad8"))
        candidate_brush = QBrush(QColor("#ffb3b8"))
        path_brush = QBrush(QColor("#fff3a6"))
        reflection_brush = QBrush(QColor("#8fd7ff"))
        landing_brush = QBrush(QColor("#7ee081"))
        empty_brush = QBrush(QColor("#ffffff"))
        direction_markers = {
            "右下": "↘",
            "左下": "↙",
            "左上": "↖",
            "右上": "↗",
        }
        path_cells = set()
        reflection_cells = {}
        candidate_cell = None
        landing_cell = None
        if candidate is not None:
            candidate_cell = (candidate.row, candidate.column)
            last_step = self.last_byoyon_path_cell(candidate)
            if last_step is not None and last_step != candidate_cell:
                landing_cell = last_step
            reflection_index = 1
            for step in candidate.path:
                if step.row is None or step.column is None:
                    continue
                path_cells.add((step.row, step.column))
            for step in candidate.split_path:
                if step.row is None or step.column is None:
                    continue
                if step.reflection_side:
                    reflection_cells[(step.row, step.column)] = str(reflection_index)
                    reflection_index += 1
        for row in range(self.byoyon_table.rowCount()):
            for column in range(self.byoyon_table.columnCount()):
                item = self.byoyon_table.item(row, column)
                if item is None:
                    continue
                item.setTextAlignment(Qt.AlignCenter)
                if bool(item.data(Qt.UserRole)):
                    item.setBackground(wall_brush)
                    item.setText("")
                elif (row, column) == candidate_cell:
                    item.setBackground(candidate_brush)
                    item.setText(direction_markers.get(candidate.direction, "候"))
                elif (row, column) in reflection_cells:
                    item.setBackground(reflection_brush)
                    item.setText(reflection_cells[(row, column)])
                elif (row, column) == landing_cell:
                    item.setBackground(landing_brush)
                    item.setText("落")
                elif (row, column) in path_cells:
                    item.setBackground(path_brush)
                    item.setText("")
                else:
                    item.setBackground(empty_brush)
                    item.setText("")

    def last_byoyon_path_cell(self, candidate):
        for step in reversed(candidate.path):
            if step.row is not None and step.column is not None:
                return step.row, step.column
        return None

    def reset_manual_shop_search(self):
        for controls in self.manual_shop_control_sets():
            if controls["price_kind_none"]:
                controls["price_kind_none"].setChecked(True)
            if controls["price_edit"]:
                controls["price_edit"].clear()
            if controls["name_edit"]:
                controls["name_edit"].clear()

    def touch_item_identification_state(self):
        self.item_identification_revision += 1
        self.last_shop_result_signature = None
        self.hide_shop_price_state()

    def update_item_tables(self):
        for category in ITEM_CATEGORIES:
            self.update_item_table(category)

        counts = self.get_item_stats()
        for category, (count, total) in counts.items():
            self.item_count_labels[category].setText(f"{count}/{total}")
            if category in self.item_monster_item_count_labels:
                self.item_monster_item_count_labels[category].setText(f"{count}/{total}")

        self.write_stat_xml(counts)
        self.update_monster_table()
        self.update_shop_candidate_history_table()

    def update_item_table(self, category):
        target = self.get_target_items(category)
        tables = [table_set[category] for table_set in self.all_item_table_sets() if category in table_set]
        headers = self.get_item_table_headers(category)
        for table in tables:
            if table.columnCount() != len(headers):
                table.setColumnCount(len(headers))
                table.setHorizontalHeaderLabels(headers)
            table.setRowCount(len(target))
            row_height = table.fontMetrics().height() + 6
            table.verticalHeader().setDefaultSectionSize(row_height)

        previous_buy = target[0].buy if target else None
        is_odd_price_group = False

        for row, item in enumerate(target):
            values = self.get_item_table_values(category, item)

            if item.buy != previous_buy:
                previous_buy = item.buy
                is_odd_price_group = not is_odd_price_group

            background = QColor("#ffffb0" if is_odd_price_group else "#b0ffff")
            if item.get or item.default_get:
                background = QColor("#666666")
            foreground = QColor("#888888" if item.demerit else "#000000")

            for table in tables:
                for column, value in enumerate(values):
                    cell = QTableWidgetItem(str(value))
                    cell.setBackground(QBrush(background))
                    cell.setForeground(QBrush(foreground))
                    table.setItem(row, column, cell)
                table.setRowHeight(row, table.fontMetrics().height() + 6)

    def to_single_line(self, value):
        return " ".join(str(value).replace("\r", " ").replace("\n", " ").split())

    def get_item_stats(self):
        counts = {}
        for category in STAT_CATEGORIES:
            total = 0
            count = 0
            for item in self.get_target_items(category):
                if item.default_get:
                    continue
                total += 1
                if item.get:
                    count += 1
            counts[category] = (count, total)
        return counts

    def write_stat_xml(self, counts):
        with open("stat.xml", "w", encoding="utf-8") as f:
            f.write('<?xml version="1.0" encoding="utf-8"?>\n')
            f.write("<Items>\n")
            for category in STAT_CATEGORIES:
                count, total = counts[category]
                f.write(f"<{category}>{count}/{total}</{category}>\n")
            f.write("</Items>\n")

    def save_identification_settings(self):
        self.itemlist.save(self.siren_settings.params)
        self.siren_settings.params["memo"] = self.memo_edit.toPlainText()
        self.save_const_memo_for_dungeon(self.selected_dungeon_key)
        self.siren_settings.params["selected_dungeon"] = self.selected_dungeon_key
        self.siren_settings.params["selected_monster_floor"] = self.current_monster_floor()
        self.siren_settings.params["monster_table_wrap"] = self.monster_table_wrap_checkbox.isChecked()
        self.siren_settings.params["monster_table_icon_only"] = self.monster_table_icon_only_checkbox.isChecked()
        self.siren_settings.params["monster_table_icon_size"] = self.monster_table_icon_size_combo.currentData()
        self.save_gui_state_to_params()
        self.siren_settings.save_settings()

    def const_memos(self):
        memos = self.siren_settings.params.get("memo_const", {})
        if isinstance(memos, dict):
            return memos

        memos = {
            self.selected_dungeon_key: str(memos)
        } if memos else {}
        self.siren_settings.params["memo_const"] = memos
        return memos

    def load_current_const_memo(self):
        if not self.memo_const_edit:
            return
        self.memo_const_edit.setPlainText(str(self.const_memos().get(self.selected_dungeon_key, "")))

    def save_const_memo_for_dungeon(self, dungeon_key):
        if not self.memo_const_edit or not dungeon_key:
            return
        self.const_memos()[dungeon_key] = self.memo_const_edit.toPlainText()

    def current_monster_floor(self):
        if not self.monster_floor_combo:
            return 1
        floor = self.monster_floor_combo.currentData()
        return floor if isinstance(floor, int) else 1

    def save_current_selection(self):
        self.siren_settings.params["selected_dungeon"] = self.selected_dungeon_key
        self.siren_settings.params["selected_monster_floor"] = self.current_monster_floor()
        self.siren_settings.params["monster_table_wrap"] = self.monster_table_wrap_checkbox.isChecked()
        self.siren_settings.params["monster_table_icon_only"] = self.monster_table_icon_only_checkbox.isChecked()
        self.siren_settings.params["monster_table_icon_size"] = self.monster_table_icon_size_combo.currentData()
        self.save_gui_state_to_params()
        self.siren_settings.save_settings()

    def save_image(self):
        """F6押下時点のゲーム画面を保存する"""
        try:
            if (
                time.monotonic() - self.last_auto_capture_result_saved_time
                < ADVENTURE_RESULT_MANUAL_SAVE_GRACE_SECONDS
            ):
                logger.info("リザルト自動キャプチャ直後の重複保存をスキップしました")
                self.statusBar().showMessage("リザルト画像は自動保存済みです", 3000)
                return False

            save_screen = None
            try:
                save_screen = self.capture_game_screen()
                if save_screen is not None:
                    self.latest_screen = save_screen
            except Exception:
                logger.warning("即時キャプチャに失敗したため直近の画面を保存します", exc_info=True)

            if save_screen is None:
                save_screen = self.latest_screen

            if save_screen is None:
                self.statusBar().showMessage("保存できる画面がまだありません", 3000)
                return False

            suffix = self.last_auto_capture_result_signature
            if not suffix:
                floor = self.last_recognized_dungeon_floor
                suffix = (
                    self.format_floor_label(floor)
                    if self.config.dungeon_ocr_enabled and isinstance(floor, int)
                    else None
                )
            filename = self.save_capture_screen(save_screen, suffix)
            logger.info("手動キャプチャ保存: %s", filename)
            self.statusBar().showMessage(f"保存しました -> {filename}", 10000)
            self.voice_guidance.announce(
                "capture_saved",
                "キャプチャ画像を保存しました",
            )
            return True
        except Exception as e:
            logger.error(f"画像保存エラー: {traceback.format_exc()}")
            self.statusBar().showMessage(f"画像保存エラー: {str(e)}", 3000)
            return False

    def save_capture_screen(self, screen, suffix=None):
        if screen is None:
            return None

        date = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        image_format = self.config.image_save_format
        suffix_part = f"_{suffix}" if suffix else ""
        filename = escape_for_filename(f"siren6_capture_{date}{suffix_part}.{image_format}")
        os.makedirs(self.config.image_save_path, exist_ok=True)
        full_path = self.unique_capture_path(Path(self.config.image_save_path) / filename)
        save_screen = screen
        fullhd_size = CAPTURE_RESOLUTION_SIZES[CAPTURE_RESOLUTION_FULLHD]
        if save_screen.size != fullhd_size:
            save_screen = save_screen.resize(fullhd_size, Image.Resampling.LANCZOS)
        if image_format == IMAGE_SAVE_FORMAT_JPG:
            save_screen.convert("RGB").save(
                full_path,
                format="JPEG",
                quality=IMAGE_SAVE_JPEG_QUALITY,
                optimize=True,
            )
        else:
            save_screen.save(full_path, format="PNG", optimize=True)
        return full_path.name

    def unique_capture_path(self, path):
        if not path.exists():
            return path
        for index in range(1, 1000):
            candidate = path.with_name(f"{path.stem}_{index}{path.suffix}")
            if not candidate.exists():
                return candidate
        return path.with_name(f"{path.stem}_{int(time.time() * 1000)}{path.suffix}")

    def auto_capture_enabled(self, capture_kind):
        if not self.config.dungeon_ocr_enabled or not self.config.auto_capture_enabled:
            return False
        if capture_kind == "floor_change":
            return self.config.auto_capture_on_floor_change
        if capture_kind == "adventure_result":
            return self.config.auto_capture_on_adventure_result
        return False

    def save_auto_capture(self, screen, suffix, voice_reason=None):
        try:
            filename = self.save_capture_screen(screen, suffix)
            if filename:
                self.statusBar().showMessage(f"自動キャプチャしました -> {filename}", 10000)
                logger.info("自動キャプチャ保存: %s", filename)
                message = "自動キャプチャしました"
                if voice_reason:
                    message = f"{voice_reason}なので自動キャプチャしました"
                self.voice_guidance.announce("capture_saved", message)
                return True
        except Exception:
            logger.error(f"自動キャプチャ保存エラー: {traceback.format_exc()}")
        return False

    def should_auto_capture_floor(self, floor):
        if floor in (1, 99):
            return True
        interval = self.config.auto_capture_floor_interval
        if interval == AUTO_CAPTURE_FLOOR_INTERVAL_ALL:
            return True
        interval_values = {
            AUTO_CAPTURE_FLOOR_INTERVAL_5: 5,
            AUTO_CAPTURE_FLOOR_INTERVAL_10: 10,
            AUTO_CAPTURE_FLOOR_INTERVAL_25: 25,
        }
        step = interval_values.get(interval)
        return bool(step and floor % step == 0)

    def on_obs_connection_changed(self, is_connected: bool, message: str):
        self.update_obs_status_label(is_connected)
        if is_connected:
            logger.info("OBS接続が確立されました")

    def main_loop(self):
        """設定された取得方法でゲーム画面を定期取得する"""
        try:
            if self.config.capture_mode not in (
                CAPTURE_MODE_OBS,
                CAPTURE_MODE_DIRECT,
                CAPTURE_MODE_FULLSCREEN,
                CAPTURE_MODE_SPOUT,
            ):
                self.capture_status = self.ui.main.waiting_capture
                return

            if (
                self.config.capture_mode == CAPTURE_MODE_OBS
                and (not self.obs_manager.is_connected or not self.config.monitor_source_name)
            ):
                self.capture_status = self.ui.main.waiting_capture
                return

            with self.capture_worker_lock:
                if self.capture_worker_running:
                    return

            now = time.monotonic()
            if now - self.last_capture_attempt_time < self.capture_interval:
                return
            self.last_capture_attempt_time = now

            self.start_capture_worker()
        except Exception:
            logger.error(f"メインループエラー: {traceback.format_exc()}")

    def start_capture_worker(self):
        with self.capture_worker_lock:
            if self.capture_worker_running:
                return
            self.capture_worker_running = True

        self.capture_worker = threading.Thread(
            target=self.run_capture_pipeline,
            daemon=True,
            name="CapturePipelineThread",
        )
        self.capture_worker.start()

    def run_capture_pipeline(self):
        result = {
            "screen": None,
            "capture_failed": False,
            "live_mode": None,
            "dungeon_result": None,
            "hide_monster_floor": False,
            "shop_result": None,
            "manpuku_result": None,
            "status_result": None,
            "adventure_result": None,
        }
        try:
            capture, frame = self.make_frame_capture()
            screen, book_mode = capture_book_frame(capture, self.config.shop_ocr_enabled, self.book_open)
            self.book_open = book_mode is not None
            if screen is None:
                result["capture_failed"] = True
                return
            result["screen"] = screen
            # 帳面はヘッダー位置でモードも確定する。警告用OCRを待たずに反映する。
            live_mode = book_mode or self.read_live_mode_from_screen(screen)
            result["live_mode"] = live_mode
            if book_mode:
                book = self.read_shop_from_screen(screen, live_mode)
                if isinstance(book, IdentificationBook):
                    self.book_processed.emit(book)
            elif self.config.dungeon_ocr_enabled:
                dungeon_result, hide_monster_floor = self.read_dungeon_from_screen(screen, live_mode)
                result["dungeon_result"] = dungeon_result
                result["hide_monster_floor"] = hide_monster_floor
                if self.auto_capture_enabled("adventure_result"):
                    result["adventure_result"] = detect_adventure_result(screen, live_mode)
            if self.config.shop_ocr_enabled and not book_mode:
                if self.config.item_read_source == "memory":
                    # 試験中: ゲームのメモリから、説明欄に今描いている名前と値段を読む（OCR を通さない）
                    result["shop_result"] = self.read_shop_from_memory()
                else:
                    # 店の名前・価格は細かい文字なので、縮める前の画像で読む
                    result["shop_result"] = self.read_shop_from_screen(frame.get("full") or screen, live_mode)
            if self.config.dosukoi_alert_enabled:
                result["manpuku_result"] = self.read_manpuku_from_screen(screen, live_mode)
            if live_exploration_mode_has_status(live_mode):
                if self.config.entou_alert_enabled:
                    result["status_result"] = self.read_status_from_screen(screen, live_mode)
            elif self.config.entou_alert_enabled:
                logger.info(
                    "状態OCRスキップ: ライブ探索表示に状態欄なし live_mode=%s (%s)",
                    live_mode,
                    live_exploration_mode_label(live_mode),
                )
        except Exception:
            result["capture_failed"] = True
            logger.error(f"画面取得/OCRワーカーエラー: {traceback.format_exc()}")
        finally:
            self.capture_processed.emit(result)

    def make_frame_capture(self):
        """1回の取得で撮った画像を、縮めた版と元の解像度の版で使い回す。

        店OCRが有効な時だけ元の解像度で撮る。帳面の判定と店OCRが同じ瞬間の画像を見る。
        """
        frame = {}

        def capture(*, detail=False):
            # OBS 経由では、毎回の取得を元の解像度にすると OBS 側の画像作りが重くなるので、今までどおり縮めた画像で撮る
            if not self.config.shop_ocr_enabled or self.config.capture_mode == CAPTURE_MODE_OBS:
                return self.capture_game_screen(detail=detail)
            if "full" not in frame:
                frame["full"] = self.capture_game_screen(detail=True)
            full = frame["full"]
            if full is None:
                # 高解像度の取得に失敗した時は、今までの取得（OBSのファイル経由の代替を含む）に戻す
                if "small" not in frame:
                    frame["small"] = self.capture_game_screen()
                return frame["small"]
            if detail:
                return full
            if "small" not in frame:
                frame["small"] = (
                    full if full.size == OCR_CAPTURE_SIZE
                    else full.resize(OCR_CAPTURE_SIZE, Image.Resampling.LANCZOS)
                )
            return frame["small"]

        return capture, frame

    def read_live_mode_from_screen(self, screen):
        now = time.monotonic()
        should_detect = (
            self.last_live_mode is None
            or now - self.last_live_mode_detect_time >= self.live_mode_detect_interval
        )
        if should_detect:
            self.last_live_mode = detect_live_exploration_mode(screen)
            self.last_live_mode_detect_time = now
            logger.info(
                "ライブ探索表示判定: %s (%s)",
                self.last_live_mode,
                live_exploration_mode_label(self.last_live_mode),
            )
        return self.last_live_mode

    def capture_game_screen(self, *, detail=False):
        size = BASE_CAPTURE_SIZE if detail else OCR_CAPTURE_SIZE
        with self.capture_screen_lock:
            if self.config.capture_mode == CAPTURE_MODE_OBS:
                if detail:
                    return self.obs_manager.get_screenshot(
                        self.config.monitor_source_name, quality=92, size=size
                    )
                self.obs_manager.screenshot()
                return self.obs_manager.screen
            if self.config.capture_mode == CAPTURE_MODE_SPOUT:
                frame = self.spout_capture.get_latest_frame(None if detail else size)
                return Image.fromarray(frame) if frame is not None else None
            if self.config.capture_mode == CAPTURE_MODE_DIRECT:
                return capture_shiren_window(size)
            if self.config.capture_mode == CAPTURE_MODE_FULLSCREEN:
                return capture_shiren_dxgi(size)
            return None

    def on_capture_processed(self, result):
        try:
            if result.get("capture_failed"):
                self.capture_status = self.ui.main.capture_failed
                return

            screen = result.get("screen")
            if screen is None:
                return

            self.latest_screen = screen
            dungeon_result = result.get("dungeon_result")
            if dungeon_result:
                self.apply_detected_dungeon_floor(
                    dungeon_result.dungeon_key,
                    dungeon_result.floor,
                    screen,
                )
            elif result.get("hide_monster_floor"):
                self.hide_monster_floor_state()

            adventure_result = result.get("adventure_result")
            if adventure_result:
                self.last_recognized_dungeon_floor = None
                now = time.monotonic()
                self.last_auto_capture_result_seen_time = now
                signature = adventure_result.label
                if self.last_auto_capture_result_signature is None:
                    if self.save_auto_capture(screen, signature, "冒険の結果"):
                        self.last_auto_capture_result_signature = signature
                        self.last_auto_capture_result_saved_time = now
            elif (
                time.monotonic() - self.last_auto_capture_result_seen_time
                >= ADVENTURE_RESULT_LATCH_GRACE_SECONDS
            ):
                self.last_auto_capture_result_signature = None

            shop_result = result.get("shop_result")
            if shop_result:
                self.handle_shop_ocr_result(shop_result)
            elif self.config.item_read_source == "memory" and getattr(self, "shop_price_source", "") == "memory":
                # メモリ読み取りの候補は「読めない・画面が閉じている」がはっきり分かるので、猶予を置かずに消す
                # （手動検索などメモリ以外で出した候補は、今までどおり猶予を置く）
                self.hide_shop_price_state()
                self.last_shop_result_signature = None
            else:
                self.hide_shop_price_state_if_stale()

            self.handle_manpuku_ocr_result(
                result.get("manpuku_result"),
                result.get("status_result"),
                live_exploration_mode_has_status(result.get("live_mode")),
            )

            self.capture_count += 1
            self.last_capture_time = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.capture_status = self.ui.main.capture_ok
            self.broadcast_capture_state()
        except Exception:
            logger.error(f"画面取得/OCR結果反映エラー: {traceback.format_exc()}")
        finally:
            with self.capture_worker_lock:
                self.capture_worker_running = False

    def update_dungeon_selection_from_screen(self, screen):
        result, hide_monster_floor = self.read_dungeon_from_screen(screen)
        if result:
            self.apply_detected_dungeon_floor(result.dungeon_key, result.floor, screen)
        elif hide_monster_floor:
            self.hide_monster_floor_state()

    def read_dungeon_from_screen(self, screen, live_mode=None):
        if not self.config.dungeon_ocr_enabled:
            return None, False

        now = time.monotonic()
        if now - self.last_dungeon_ocr_time < self.dungeon_ocr_interval:
            return None, False
        self.last_dungeon_ocr_time = now

        try:
            read = self.dungeon_ocr_reader.read_detail(screen, self.dungeon_ocr_targets, live_mode)
            if not read.result:
                return None, read.floor is not None
            return read.result, False
        except Exception:
            logger.error(f"ダンジョンOCRエラー: {traceback.format_exc()}")
            return None, False

    def apply_detected_dungeon_floor(self, dungeon_key, floor, screen=None):
        first_floor_recognition = self.last_recognized_dungeon_floor is None
        self.last_recognized_dungeon_floor = floor
        has_monster_floors = any(
            dungeon.get("key") == dungeon_key and dungeon.get("monster_floors")
            for dungeon in self.dungeon_ocr_targets
        )
        if not has_monster_floors:
            dungeon_name = next(
                (
                    dungeon.get("name", "")
                    for dungeon in self.dungeon_ocr_targets
                    if dungeon.get("key") == dungeon_key
                ),
                "",
            )
            self.hide_monster_floor_state(dungeon_key, dungeon_name)
            return

        dungeon_index = self.dungeon_combo.findData(dungeon_key) if self.dungeon_combo else -1
        if dungeon_index < 0:
            self.hide_monster_floor_state(dungeon_key)
            return

        previous_floor = self.current_monster_floor()
        floor_changed = floor != previous_floor
        auto_reset = floor < previous_floor
        if auto_reset:
            logger.info(
                "階層低下を検出したため自動リセットします: %sF -> %sF",
                previous_floor,
                floor,
            )
            self.reset_identification()

        changed = False
        # 汎用を選んでいる間は、画面から読んだダンジョンへ切り替えない（階層の追従と自動リセットは続ける）。
        keep_generic = self.dungeon_combo.currentData() == GENERIC_DUNGEON_KEY
        dungeon_changed = not keep_generic and self.dungeon_combo.currentData() != dungeon_key
        if dungeon_changed:
            self.dungeon_combo.setCurrentIndex(dungeon_index)
            changed = True

        floor_index = self.monster_floor_combo.findData(floor) if self.monster_floor_combo else -1
        if floor_index < 0:
            return

        if self.monster_floor_combo.currentData() != floor:
            self.monster_floor_combo.setCurrentIndex(floor_index)
            changed = True

        if changed:
            self.reset_monster_table_scrollbars()

        if (
            (first_floor_recognition or dungeon_changed or floor_changed)
            and self.auto_capture_enabled("floor_change")
            and self.should_auto_capture_floor(floor)
        ):
            self.save_auto_capture(
                screen or self.latest_screen,
                self.format_floor_label(floor),
                f"{floor}階",
            )

        if auto_reset:
            dungeon_name = self.dungeon_combo.currentText()
            self.statusBar().showMessage(
                f"階層低下を検出して自動リセットしました: {dungeon_name} {floor}F",
                3000,
            )
        elif changed:
            dungeon_name = self.dungeon_combo.currentText()
            self.statusBar().showMessage(f"OCRで更新しました: {dungeon_name} {floor}F", 3000)

    def update_shop_identification_from_screen(self, screen):
        result = self.read_shop_from_screen(screen)
        if result:
            self.handle_shop_ocr_result(result)
        else:
            self.hide_shop_price_state_if_stale()

    def read_shop_from_memory(self):
        """試験中: ゲームのメモリから、画面に描いている名前と値段だけを読んで ShopPriceResult にする。

        本当の正体は src/memory_reader.py の中で落としてある。読めない時は理由をログに出して None（画像認識に戻さない）。
        """
        from src.memory_reader import MemoryReadError, ShirenMemoryReader

        try:
            if getattr(self, "memory_reader", None) is None:
                self.memory_reader = ShirenMemoryReader()
            view = self.memory_reader.read_inventory_view()
        except MemoryReadError as exc:
            logger.info("メモリ読み取り: 読めない（%s）", exc)
            return None
        except Exception:
            logger.error(f"メモリ読み取りエラー: {traceback.format_exc()}")
            return None
        if view.place_name and not self.is_dungeon_place_name(view.place_name):
            # ダンジョンの外（宿場町・あずかり屋など）は全部識別済みなので、値段から絞り込む意味がない
            return None
        if view.list_open and view.panel and view.panel.price and view.panel.price > 0 and view.panel.label in ("売値", "買値"):
            cursor = view.cursor
            if cursor is None:
                # カーソルの道具が読めない時は、名前の色（名付け・未識別）が分からず識別済みと取り違えうるので出さない
                logger.info("メモリ読み取り: カーソルの道具を読めないので出さない（%s）", view.panel.name)
                return None
            # 名前の色は画面の色と同じ意味（緑＝名前を付けた、黄＝未識別、白＝識別済み）
            # 説明欄は店の外では前に見た道具の文字を残す。名前から分かる種類がカーソルの道具の種類と違えば、前の道具の説明欄なので出さない
            shown_category = self.detect_shop_item_category(view.panel.name)
            if shown_category and cursor.category and shown_category != cursor.category:
                logger.info("メモリ読み取り: 説明欄の種類がカーソルの道具と違うので出さない（%s）", view.panel.name)
                return None
            color = "green" if cursor.named else ("yellow" if not cursor.identified else "white")
            result = ShopPriceResult(
                item_text=view.panel.name,
                price=view.panel.price,
                price_kind="sell" if view.panel.label == "売値" else "buy",
                raw_texts=(view.panel.name, view.panel.label, str(view.panel.price)),
                category_hint=cursor.category if cursor else None,
                category_hint_score=1.0 if cursor and cursor.category else 0.0,
                name_color=color,
                source="memory",
                jinki=view.panel.jinki,
            )
        elif view.floor_name and view.floor_price is not None:
            submenu = view.submenu
            if submenu is None:
                logger.info("メモリ読み取り: 足元の道具を読めないので出さない（%s）", view.floor_name)
                return None
            result = ShopPriceResult(
                item_text=view.floor_name,
                price=view.floor_price,
                price_kind="buy",
                raw_texts=(view.floor_name, str(view.floor_price)),
                category_hint=submenu.category,
                category_hint_score=1.0 if submenu.category else 0.0,
                name_color="green" if submenu.named else ("yellow" if not submenu.identified else "white"),
                source="memory",
                jinki=view.floor_jinki,
            )
        else:
            return None
        logger.info("メモリ読み取り: %s kind=%s price=%s category=%s color=%s", result.item_text, result.price_kind, result.price, result.category_hint, result.name_color)
        return result

    def read_shop_from_screen(self, screen, live_mode=None):
        if not self.config.shop_ocr_enabled:
            return None

        try:
            result = self.shop_ocr_reader.read(screen, live_mode)
            if not result:
                return None
            return result
        except Exception:
            logger.error(f"店OCRエラー: {traceback.format_exc()}")
            return None

    def read_manpuku_from_screen(self, screen, live_mode=None):
        if not self.config.dosukoi_alert_enabled:
            return None
        try:
            return self.manpuku_ocr_reader.read(screen, live_mode)
        except Exception:
            logger.error(f"満腹度OCRエラー: {traceback.format_exc()}")
            return None

    def read_status_from_screen(self, screen, live_mode=None):
        if not self.config.entou_alert_enabled:
            return None
        try:
            return self.status_ocr_reader.read(screen, live_mode)
        except Exception:
            logger.error(f"状態OCRエラー: {traceback.format_exc()}")
            return None

    def init_manpuku_warning_sound(self):
        if not MANPUKU_WARNING_SOUND_PATH.exists():
            logger.warning("満腹度警告音ファイルが見つかりません: %s", MANPUKU_WARNING_SOUND_PATH)
            return

        audio_output = QAudioOutput(self)
        audio_output.setVolume(self.manpuku_warning_volume())

        player = QMediaPlayer(self)
        player.setAudioOutput(audio_output)
        player.setSource(QUrl.fromLocalFile(str(MANPUKU_WARNING_SOUND_PATH.resolve())))
        player.setLoops(QMediaPlayer.Infinite.value)
        self.manpuku_warning_audio_output = audio_output
        self.manpuku_warning_sound = player

    def manpuku_warning_volume(self):
        return max(0.0, min(1.0, self.config.dosukoi_alert_volume / 100))

    def apply_manpuku_warning_volume(self):
        if self.manpuku_warning_audio_output:
            self.manpuku_warning_audio_output.setVolume(self.manpuku_warning_volume())

    def handle_manpuku_ocr_result(self, result, status_result=None, status_available=True):
        if not self.config.dosukoi_alert_enabled and not self.config.entou_alert_enabled:
            self.dosukoi_alert_target_active = False
            self.entou_warning_latched = False
            self.entou_status_miss_count = 0
            self.update_obs_alert_triggers(False, False)
            self.stop_manpuku_warning()
            return

        if not status_available or not self.config.entou_alert_enabled:
            if self.config.entou_alert_enabled and not status_available:
                logger.info("遠投状態アラート判定: 状態欄がないため判定をリセットします")
            self.entou_warning_latched = False
            self.entou_status_miss_count = 0
            status_result = None

        entou_status_message = ""
        is_entou = bool(status_result and status_result.is_entou)
        if is_entou:
            self.entou_warning_latched = True
            self.entou_status_miss_count = 0
            state = (
                getattr(result, "current", None),
                getattr(result, "maximum", None),
                "start_entou",
                status_result.lines,
            )
            if state != self.last_manpuku_warning_state:
                logger.info(
                    "満腹度警告判定: 遠投状態のため開始 current=%s maximum=%s status_lines=%s status_raw=%s",
                    getattr(result, "current", None),
                    getattr(result, "maximum", None),
                    status_result.lines,
                    status_result.raw_texts,
                )
                self.last_manpuku_warning_state = state
            entou_status_message = "遠投状態アラート: 遠投状態を検出しました"

        if self.entou_warning_latched:
            if is_entou:
                pass
            else:
                self.entou_status_miss_count += 1
                if self.entou_status_miss_count < ENTOU_STATUS_CLEAR_MISSES:
                    status_lines = status_result.lines if status_result else ()
                    status_raw_texts = status_result.raw_texts if status_result else ()
                    state = (
                        getattr(result, "current", None),
                        getattr(result, "maximum", None),
                        "keep_entou",
                        self.entou_status_miss_count,
                        status_lines,
                    )
                    if state != self.last_manpuku_warning_state:
                        logger.info(
                            "満腹度警告判定: 遠投状態解除待ち miss=%s/%s status_lines=%s status_raw=%s",
                            self.entou_status_miss_count,
                            ENTOU_STATUS_CLEAR_MISSES,
                            status_lines,
                            status_raw_texts,
                        )
                        self.last_manpuku_warning_state = state
                    entou_status_message = "遠投状態アラート: 遠投状態を検出しました"
                else:
                    status_lines = status_result.lines if status_result else ()
                    status_raw_texts = status_result.raw_texts if status_result else ()
                    logger.info(
                        "満腹度警告判定: 遠投状態を解除 miss=%s/%s status_lines=%s status_raw=%s",
                        self.entou_status_miss_count,
                        ENTOU_STATUS_CLEAR_MISSES,
                        status_lines,
                        status_raw_texts,
                    )
                    self.entou_warning_latched = False
                    self.entou_status_miss_count = 0
                    if result is None:
                        self.update_obs_alert_triggers(False, False)
                        self.stop_manpuku_warning()
                        return

        if result is None:
            if entou_status_message:
                self.update_obs_alert_triggers(False, True)
                self.start_manpuku_warning(entou_status_message)
                return
            if not self.config.dosukoi_alert_enabled:
                self.dosukoi_alert_target_active = False
                self.update_obs_alert_triggers(False, False)
                self.stop_manpuku_warning()
                return
            self.update_obs_alert_triggers(False, False)
            if self.last_manpuku_warning_state != (None, None, "ocr_miss"):
                logger.info("満腹度警告判定: OCR結果なし。現在の警告状態を維持します")
                self.last_manpuku_warning_state = (None, None, "ocr_miss")
            if self.manpuku_warning_active:
                self.start_manpuku_warning()
            return

        if self.config.dosukoi_alert_enabled:
            if result.current >= 150:
                self.dosukoi_alert_target_active = True
            elif result.current <= 120:
                self.dosukoi_alert_target_active = False
        else:
            self.dosukoi_alert_target_active = False

        should_start = bool(
            self.dosukoi_alert_target_active
            and 120 < result.current <= self.config.dosukoi_alert_threshold
        )
        should_stop = (
            not entou_status_message
            and (
                not self.dosukoi_alert_target_active
                or result.current <= 120
                or result.current > self.config.dosukoi_alert_threshold
            )
        )
        action = "start" if should_start else "stop" if should_stop else "keep"
        state = (
            result.current,
            result.maximum,
            self.dosukoi_alert_target_active,
            action,
        )
        if state != self.last_manpuku_warning_state:
            logger.info(
                "満腹度警告判定: current=%s maximum=%s action=%s raw=%s",
                result.current,
                result.maximum,
                action,
                result.raw_texts,
            )
            self.last_manpuku_warning_state = state

        if should_start:
            messages = []
            if entou_status_message:
                messages.append(entou_status_message)
            messages.append(f"ドスコイアラート: 満腹度 {result.current}/{result.maximum}")
            self.update_obs_alert_triggers(True, bool(entou_status_message))
            self.start_manpuku_warning(" / ".join(messages))
        elif entou_status_message:
            self.update_obs_alert_triggers(False, True)
            self.start_manpuku_warning(entou_status_message)
        elif should_stop:
            self.update_obs_alert_triggers(False, False)
            self.stop_manpuku_warning()
        elif self.manpuku_warning_active:
            self.update_obs_alert_triggers(False, False)
            self.start_manpuku_warning()

    def update_obs_alert_triggers(self, dosukoi_active: bool, entou_active: bool):
        if dosukoi_active and not self.obs_dosukoi_alert_trigger_active:
            self.execute_obs_triggers("dosukoi_alert")
        if entou_active and not self.obs_entou_alert_trigger_active:
            self.execute_obs_triggers("entou_alert")
        self.obs_dosukoi_alert_trigger_active = dosukoi_active
        self.obs_entou_alert_trigger_active = entou_active

        voicevox_alerts = self.config.alert_output == ALERT_OUTPUT_VOICEVOX
        if voicevox_alerts and dosukoi_active and not self.voice_dosukoi_alert_active:
            self.voice_guidance.announce(
                "dosukoi_alert",
                "満腹度が減少しています",
            )
        if voicevox_alerts and entou_active and not self.voice_entou_alert_active:
            self.voice_guidance.announce(
                "entou_alert",
                "遠投状態です",
            )
        self.voice_dosukoi_alert_active = voicevox_alerts and dosukoi_active
        self.voice_entou_alert_active = voicevox_alerts and entou_active

    def start_manpuku_warning(self, status_message=None):
        if status_message:
            self.manpuku_warning_status_message = status_message
        if self.manpuku_warning_status_message:
            self.statusBar().showMessage(self.manpuku_warning_status_message)
        if self.manpuku_warning_active:
            if (
                self.config.alert_output == ALERT_OUTPUT_SOUND
                and self.manpuku_warning_sound
                and self.manpuku_warning_sound.playbackState() != QMediaPlayer.PlayingState
            ):
                self.manpuku_warning_sound.play()
                logger.info("満腹度警告音を再開しました")
            return
        if self.config.alert_output == ALERT_OUTPUT_VOICEVOX:
            self.manpuku_warning_active = True
            return
        if not self.manpuku_warning_sound:
            self.manpuku_warning_active = True
            if not self.manpuku_warning_sound_error_logged:
                logger.warning("満腹度警告音を再生できません。音声ファイル未設定です。")
                self.manpuku_warning_sound_error_logged = True
            return
        self.manpuku_warning_sound.play()
        self.manpuku_warning_active = True
        logger.info("満腹度警告音を開始しました")

    def stop_manpuku_warning(self):
        if not self.manpuku_warning_active:
            self.clear_manpuku_warning_status_message()
            return
        if self.manpuku_warning_sound:
            self.manpuku_warning_sound.stop()
        self.manpuku_warning_active = False
        self.clear_manpuku_warning_status_message()
        logger.info("満腹度警告音を停止しました")

    def clear_manpuku_warning_status_message(self):
        if not self.manpuku_warning_status_message:
            return
        if self.statusBar().currentMessage() == self.manpuku_warning_status_message:
            self.statusBar().clearMessage()
        self.manpuku_warning_status_message = ""

    def handle_shop_ocr_result(self, result):
        if isinstance(result, MerchantList):
            self.apply_merchant_list(result)
            return
        if isinstance(result, IdentificationBook):
            self.hide_shop_price_state()
            self.last_shop_result_signature = None
            items = (
                item for category in ITEM_CATEGORIES if category not in ("buki", "tate")
                for item in self.get_all_items(category)
            )
            changed = result.apply(items, self.normalize_item_match_text)
            if changed:
                self.touch_item_identification_state()
                self.update_item_tables()
                logger.info("名付け識別帳: 更新=%s 認識結果=%s", changed, result.rows)
                self.statusBar().showMessage(f"名付け識別帳で{len(changed)}件更新しました", 4000)
            return

        if (
            result.price is None
            and self.shop_price_visible
            and result.raw_texts
            and is_cut_price(result.raw_texts[-1])
            and self.last_shop_result_signature
            and self.last_shop_result_signature[0] == normalize_ocr_text(result.item_text)
            and self.last_shop_result_signature[1] == result.price_kind
            and time.monotonic() - self.last_shop_price_visible_time < SHOP_PRICE_HIDE_GRACE_SECONDS
        ):
            # 同じ道具の「1,160」と「,160」を交互に読むことがある。桁の欠けた回で表示を消さない
            # （別の道具に移った時と、欠けた読みが続いて時間が経った時は消す）
            return

        signature = (
            normalize_ocr_text(result.item_text),
            result.price_kind,
            result.price,
            getattr(result, "category_hint", None),
            getattr(result, "name_color", None),
            getattr(result, "jinki", False),
            self.selected_dungeon_key,
            self.item_identification_revision,
        )
        if signature == self.last_shop_result_signature:
            if self.shop_price_visible:
                self.last_shop_price_visible_time = time.monotonic()
                if self.last_shop_status_message:
                    self.statusBar().showMessage(self.last_shop_status_message, 8000)
            return
        self.last_shop_result_signature = signature
        logger.info(
            "店OCR: 判定結果 item=%r normalized=%r kind=%s price=%s category_hint=%s score=%.4f raw=%s",
            result.item_text,
            normalize_ocr_text(result.item_text),
            result.price_kind,
            result.price,
            getattr(result, "category_hint", None),
            getattr(result, "category_hint_score", 0.0),
            result.raw_texts,
        )
        self.apply_shop_price_result(result)
        if self.last_shop_result_signature is None and self.shop_price_visible:
            # 今の結果で道具を識別済みにすると判定の記録が消える。表示中なら残し、次の桁欠けや同じ読みで出し直さない
            self.last_shop_result_signature = (*signature[:-1], self.item_identification_revision)

    def apply_shop_price_result(self, result):
        # 識別済み・命名済みの札は、未識別の道具の候補を並べる時だけ付け直す（前の候補の札を残さない）
        self.shop_candidate_marks = {}
        exact = self.find_item_by_name(result.item_text, allow_partial=False)
        if not exact:
            # 名前の端が欠けた武器・盾の推定。値段が読めていて、その武器・盾の値段に合わない時は
            # 他の種類の道具（「切りの」= 値切りの腕輪など）かもしれないので、種類別の値段検索へ進む
            partial = self.find_equipment_by_partial_name(self.normalize_item_match_text(result.item_text))
            if partial and (
                result.price is None
                or self.find_item_price_candidates(partial[1], result.price, result.price_kind)
            ):
                exact = partial
        # 緑の名前は、自分で名前を付けた未識別の道具か、装備している道具（2026-12-19 装備中のバトルカウンター・道具感知の腕輪も緑）。
        # 名前だけでは本物か分からないので識別済みにせず、値段の候補にその名前の道具も入れる。
        # 武器・盾は名前が本物なので今までどおり（装備中の武器・盾の値段の候補を出すため）
        named = getattr(result, "name_color", None) == "green"
        named_item = None
        if exact and named and exact[0] not in ("buki", "tate"):
            logger.info("店OCR: 緑の名前なので識別済みにしない ocr=%r price=%s", result.item_text, result.price)
            named_item = exact[1]
            exact = None
        if exact:
            category, item = exact
            if result.price is not None and getattr(result, "jinki", False) and category in ("buki", "tate"):
                # 神器（青・金）は値段の決まりが普通と違い、値段から強化値を当てると「+26」のような外れた値になる。
                # 強化値は出さず、神器だとだけ出す（2026-12-24 本人「+26 とかになるのは不快だから、それはやめろ」）
                logger.info("店OCR: 神器なので強化値を出さない item=%s price=%s", item.name, result.price)
                self.broadcast_shop_price_state(result, category, [(item, "（神器）", "")], exact_item=item)
                price_label = "売値" if result.price_kind == "sell" else "買値"
                self.show_shop_status_message(f"店OCR: {item.name}（神器） {price_label}{result.price}", 4000)
                return
            if result.price is not None:
                candidates = self.filter_candidates_by_shown_capacity(
                    self.find_item_price_candidates(item, result.price, result.price_kind), result.item_text
                )
                if item.default_get:
                    item.get = True
                elif not item.get and category not in ("buki", "tate"):
                    item.get = True
                    self.touch_item_identification_state()
                    self.update_item_tables()
                self.broadcast_shop_price_state(result, category, candidates, exact_item=item)
                logger.info(
                    "店OCR: 識別済みアイテム価格候補 category=%s kind=%s price=%s candidates=%s",
                    category,
                    result.price_kind,
                    result.price,
                    tuple(self.format_shop_candidate(candidate) for candidate in candidates),
                )
                self.select_items_in_table(category, [item])

                price_label = "売値" if result.price_kind == "sell" else "買値"
                if candidates:
                    names = [self.format_shop_candidate(candidate) for candidate in candidates]
                    preview = "、".join(names[:8])
                    suffix = f" 他{len(names) - 8}件" if len(names) > 8 else ""
                    self.show_shop_status_message(
                        f"店OCR識別済: {price_label}{result.price} -> {preview}{suffix}",
                        8000,
                    )
                else:
                    self.show_shop_status_message(
                        f"店OCR識別済: {item.name} ({price_label}{result.price})",
                        4000,
                    )
                return

            logger.info(
                "店OCR: 識別済みアイテム一致 ocr=%r category=%s item=%s before_get=%s",
                result.item_text,
                category,
                item.name,
                item.get,
            )
            self.hide_shop_price_state()
            if category in ("buki", "tate"):
                self.select_items_in_table(category, [item])
                self.show_shop_status_message(f"OCR一致: {item.name} (武器・盾は識別チェック対象外)", 4000)
                return

            before_get = item.get
            item.get = True
            if not before_get:
                self.touch_item_identification_state()
            self.update_item_tables()
            self.select_items_in_table(category, [item])
            self.show_shop_status_message(f"OCR識別済: {item.name}", 4000)
            return

        if not named and self.apply_non_target_item(result):
            return

        if result.price is None:
            logger.info(
                "店OCR: アイテム名のみの結果がDB一致しないため破棄 ocr=%r normalized=%r kind=%s",
                result.item_text,
                self.normalize_item_match_text(result.item_text),
                result.price_kind,
            )
            self.hide_shop_price_state()
            return

        if not getattr(result, "has_detail_text", True):
            logger.info(
                "店OCR: 説明文欄textなしのためDB名一致しない結果を破棄 ocr=%r normalized=%r price=%s kind=%s",
                result.item_text,
                self.normalize_item_match_text(result.item_text),
                result.price,
                result.price_kind,
            )
            self.hide_shop_price_state()
            return

        text_category = self.detect_shop_item_category(result.item_text)
        icon_category = getattr(result, "category_hint", None)
        # 自分で付けた名前は種類の手がかりにならないことがある（未識別の巻物に「壺増大」と付ける等）ので、アイコンを先に使う
        category = (icon_category or text_category) if named else (text_category or icon_category)
        if not category:
            logger.info(
                "店OCR: 種別判定失敗 ocr=%r normalized=%r price=%s kind=%s icon_category=%s icon_score=%.4f",
                result.item_text,
                self.normalize_item_match_text(result.item_text),
                result.price,
                result.price_kind,
                icon_category,
                getattr(result, "category_hint_score", 0.0),
            )
            self.hide_shop_price_state()
            self.show_shop_status_message(f"店OCR: 種別を判定できません ({result.item_text})", 4000)
            return
        if icon_category and not text_category:
            logger.info(
                "店OCR: アイコン種別を採用 category=%s score=%.4f item=%r",
                category,
                getattr(result, "category_hint_score", 0.0),
                result.item_text,
            )

        if category in ("buki", "tate"):
            # 武器・盾は名前が見えている。名前が当たらない時に値段だけで全部の武器から探すと
            # 「つるはし+91」のような候補が並ぶので出さない
            logger.info("店OCR: 武器・盾の名前が一致しないため候補を出さない ocr=%r price=%s", result.item_text, result.price)
            self.hide_shop_price_state()
            return
        marks = self.read_memory_kind_marks() if getattr(result, "source", "ocr") == "memory" else None
        candidates = self.find_shop_price_candidates(
            category, result.price, result.price_kind, include_identified=marks is not None
        )
        candidates = self.add_named_item_candidates(candidates, named_item, category, result.price, result.price_kind)
        # 名前の道具を足した後に、名前に出ている数で絞る（足した候補も同じ決まりで絞るため）
        candidates = self.filter_candidates_by_shown_capacity(candidates, result.item_text)
        candidates = self.order_candidates_by_kind_marks(candidates, marks)
        self.remember_shop_price_candidates(result, category, candidates)
        self.broadcast_shop_price_state(result, category, candidates)
        logger.info(
            "店OCR: 価格候補 category=%s kind=%s price=%s candidates=%s",
            category,
            result.price_kind,
            result.price,
            tuple(self.format_shop_candidate(candidate) for candidate in candidates),
        )
        items = [candidate[0] for candidate in candidates]
        self.select_items_in_table(category, items)

        price_label = "売値" if result.price_kind == "sell" else "買値"
        category_label = ITEM_CATEGORY_LABELS.get(category, category)
        if candidates:
            names = [self.format_shop_candidate(candidate) for candidate in candidates]
            preview = "、".join(names[:8])
            suffix = f" 他{len(names) - 8}件" if len(names) > 8 else ""
            self.show_shop_status_message(
                f"店OCR候補: {category_label} {price_label}{result.price} -> {preview}{suffix}",
                8000,
            )
        else:
            self.show_shop_status_message(
                f"店OCR候補なし: {category_label} {price_label}{result.price}",
                5000,
            )

    def apply_merchant_list(self, merchant):
        """ナゾの行商人の一覧のうち、カーソルを当てている行の候補だけを出す。

        一覧は最大12行あり、全行を並べると文字が小さくなりすぎるため（2026-12-19 本人の指摘）。
        識別済みの印は付けない。
        """
        selected = next((row for row in merchant.rows if row.selected and row.price is not None), None)
        signature = (
            "merchant",
            merchant.price_kind,
            selected,
            merchant.selected_color,
            merchant.icon_category,
            self.item_identification_revision,
        )
        if signature == self.last_shop_result_signature:
            if self.shop_price_visible:
                self.last_shop_price_visible_time = time.monotonic()
            return
        self.last_shop_result_signature = signature

        # アイコンの一致度が低い時は種類を決めない（全部の種類から値段で探す）
        icon_category = merchant.icon_category if merchant.icon_category_score >= MERCHANT_ICON_MIN_SCORE else None
        entry = (
            self.merchant_row_entry(selected, merchant.price_kind, merchant.selected_color, icon_category)
            if selected
            else None
        )
        if not entry:
            logger.info("行商人: kind=%s 選択行=%s 表示なし", merchant.price_kind, selected.name if selected else None)
            self.hide_shop_price_state()
            return
        options = getattr(entry[0], "options", ()) or (entry[0].name,)
        # 候補が実際の道具なら、そのまま渡す（配信画面に買値・売値も出せる）
        cards = list(getattr(entry[0], "candidates", ())) or [entry]
        logger.info("行商人: kind=%s 選択行=%s 価格=%s 候補=%s", merchant.price_kind, selected.name, selected.price, options)
        result = SimpleNamespace(
            item_text=selected.name,
            price=selected.price,
            price_kind=merchant.price_kind,
            raw_texts=list(selected.raw_texts),
        )
        self.broadcast_shop_price_state(result, "merchant", cards)
        self.show_shop_status_message(f"行商人: {selected.name} {selected.price} -> " + "、".join(options), 15000)

    def merchant_text_entry(self, text, category, buy=0, sell=0, options=(), candidates=()):
        item = SimpleNamespace(
            name=text,
            category=SimpleNamespace(name=category, ja=ITEM_CATEGORY_LABELS.get(category, category)),
            buy=buy,
            sell=sell,
            options=tuple(options),
            candidates=tuple(candidates),
        )
        return (item, "", "")

    def merchant_row_entry(self, row, price_kind, name_color=None, icon_category=None):
        """行商人の1行を、表示用の (道具, "", "") にまとめる。出さない行は None。

        name_color が green（自分で名前を付けた）の時は、名前が本物の道具名と同じでも
        その道具とは扱わない（武器・盾は名前が本物なので除く）。
        yellow の名前は、本物の道具名と同じならその道具として値段を当てる（2026-12-19 ワクワクもののけ道の
        行商人で、黄色い「命の草 500」「ちからの草 700」「混乱草 売値25」「土塊の杖[?] 1300」が全部その道具自身の値段と
        合った。黄色でも本物の名前ならその道具で、未識別の偽の名前〔こうはくの草 等〕は本物の名前と一致しない）。
        """
        entry = self.merchant_text_entry
        unidentified = name_color in ("yellow", "green")
        named = name_color == "green"

        exact = self.find_item_by_name(row.name)
        named_item = None
        if exact and named and exact[0] not in ("buki", "tate"):
            named_item = exact[1]
            exact = None
        if not exact:
            # 食料・矢は最初から識別済みなので、自分で名前を付けた物（緑）は当てない
            other = None if named else self.find_non_target_item(row.name)
            if other:
                category, name, buy, sell = other
                base = buy if price_kind == "buy" else sell
                if category in NO_DISPLAY_ITEM_CATEGORIES or not base:
                    return None
                states = [state for state, value in (("", base), ("祝福", base * 2), ("呪い", base * 87 // 100)) if value == row.price]
                # ほかの候補と同じ書き方（ふつうは名前だけ、呪い・祝福は括弧で付ける）
                options = [f"{name}({state})" if state else name for state in states]
                return entry("・".join(options) or f"{name} 値段が合わない", category, buy, sell, options=options)
            if name_color == "green":
                # 自分で付けた名前は種類の手がかりにならない（未識別の巻物に「壺増大」と付けることもある）ので、
                # 説明欄のアイコンで種類を決める
                category = icon_category if icon_category in ITEM_CATEGORIES else None
            else:
                category = self.detect_shop_item_category(row.name)
            if category in ("buki", "tate"):
                return None
            if category:
                found = self.find_shop_price_candidates(category, row.price, price_kind)
                found = self.add_named_item_candidates(found, named_item, category, row.price, price_kind)
                found = self.filter_candidates_by_shown_capacity(found, row.name)
            elif unidentified:
                # 名前から種類が分からない（自分で名前を付けた等）時は、全部の種類から値段で探す
                found = [
                    candidate
                    for target in ITEM_CATEGORIES
                    if target not in ("buki", "tate")
                    for candidate in self.find_shop_price_candidates(target, row.price, price_kind)
                ]
                if named_item is not None:
                    found = self.add_named_item_candidates(found, named_item, named_item.category.name, row.price, price_kind)
                found = self.filter_candidates_by_shown_capacity(found, row.name)
                category = "merchant"
            else:
                return None
            options = [self.format_shop_candidate(candidate) for candidate in found]
            return entry(f"{row.name} → " + ("・".join(options) or "候補なし"), category, options=options, candidates=found)

        category, item = exact
        if row.blue_icon and category in ("buki", "tate"):
            # 神器の値段の決まりはまだ確かめられていないので、補正値の代わりに「青神器」と書く（2026-12-19 青神器おにおおかみ+5 が買値 3,200）
            return entry(f"{item.name}（青神器）", category, item.buy, item.sell)
        found = self.filter_candidates_by_shown_capacity(self.find_item_price_candidates(item, row.price, price_kind), row.name)
        if found:
            options = [self.format_shop_candidate(candidate) for candidate in found]
            return entry("・".join(options), category, item.buy, item.sell, options=options, candidates=found)
        if category in ("buki", "tate"):
            return entry(f"{item.name} 値段が合わない", category, item.buy, item.sell)
        return entry(item.name, category, item.buy, item.sell)

    def non_target_items(self):
        """識別の対象外の道具（食料・桃まん・矢・石）を、名前の正規化 -> (分類, 名前, 買値, 売値) で返す。"""
        if getattr(self, "_non_target_items", None) is None:
            items = {}
            try:
                with ItemList.data_path.open(encoding="utf-8") as f:
                    categories = json.load(f)["categories"]
                for category in STATE_ONLY_ITEM_CATEGORIES + NO_DISPLAY_ITEM_CATEGORIES:
                    for row in categories.get(category, {}).get("items", []):
                        name = row.get("名前", "")
                        try:
                            buy, sell = int(row.get("買値", 0)), int(row.get("売値", 0))
                        except (TypeError, ValueError):
                            buy, sell = 0, 0
                        if name:
                            items[self.normalize_item_match_text(name)] = (category, name, buy, sell)
            except Exception:
                logger.exception("店OCR: 識別対象外の道具の読み込みに失敗")
            self._non_target_items = items
        return self._non_target_items

    def find_non_target_item(self, text):
        target = self.normalize_item_match_text(text)
        if not target:
            return None
        items = self.non_target_items()
        if target in items:
            return items[target]
        # 「鉄の矢5本」「木の矢17本」のように数が付く
        stem = re.sub(r"\d+本$", "", target)
        if stem != target and stem in items and items[stem][0] in NO_DISPLAY_ITEM_CATEGORIES:
            return items[stem]
        return None

    def apply_non_target_item(self, result):
        found = self.find_non_target_item(result.item_text)
        if not found:
            return False
        category, name, buy, sell = found
        category_label = ITEM_CATEGORY_LABELS.get(category, "矢・石")
        if category in NO_DISPLAY_ITEM_CATEGORIES or result.price is None or not (buy and sell):
            # 値段が登録されていない道具（冥王まんなど）は判定しない
            logger.info("店OCR: 識別対象外の道具 category=%s item=%s price=%s", category, name, result.price)
            self.hide_shop_price_state()
            return True
        base = sell if result.price_kind == "sell" else buy
        states = []
        if base == result.price:
            states.append("")
        if base * 2 == result.price:
            states.append("祝福")
        if base * 87 // 100 == result.price:
            states.append("呪い")
        logger.info(
            "店OCR: 状態判定 category=%s item=%s kind=%s price=%s base=%s states=%s",
            category, name, result.price_kind, result.price, base, states,
        )
        price_label = "売値" if result.price_kind == "sell" else "買値"
        if not states:
            self.hide_shop_price_state()
            self.show_shop_status_message(f"店OCR: {name} {price_label}{result.price} は値段が合いません", 5000)
            return True
        item = SimpleNamespace(
            name=name,
            category=SimpleNamespace(name=category, ja=category_label),
            buy=buy,
            sell=sell,
        )
        candidates = [(item, "", state) for state in states]
        self.broadcast_shop_price_state(result, category, candidates, exact_item=item)
        state_text = "、".join(f"{name}({state})" if state else name for state in states)
        self.show_shop_status_message(f"店OCR: {price_label}{result.price} -> {state_text}", 8000)
        return True

    def show_shop_status_message(self, message, timeout=8000):
        self.last_shop_status_message = message
        self.statusBar().showMessage(message, timeout)

    def find_item_by_name(self, text, *, allow_partial=True):
        target = self.normalize_item_match_text(text)
        if not target:
            logger.info("店OCR: アイテム名照合 targetなし text=%r", text)
            return None

        containing_match = None
        best_match = None
        best_score = 0.0
        for category in ITEM_CATEGORIES:
            for item in self.get_all_items(category):
                item_name = self.normalize_item_match_text(item.name)
                if item_name == target:
                    logger.info(
                        "店OCR: アイテム名 完全一致 target=%r category=%s item=%s",
                        target,
                        category,
                        item.name,
                    )
                    return category, item
                if item_name and item_name in target:
                    # 「螺旋風魔の盾」に「風魔の盾」も含まれるので、いちばん長い名前を採る
                    if containing_match is None or len(item_name) > len(
                        self.normalize_item_match_text(containing_match[1].name)
                    ):
                        containing_match = (category, item)
                score = SequenceMatcher(None, item_name, target).ratio()
                if score > best_score:
                    best_match = (category, item)
                    best_score = score

        if containing_match:
            category, item = containing_match
            logger.info(
                "店OCR: アイテム名 部分一致 target=%r category=%s item=%s best_score=%.3f",
                target,
                category,
                item.name,
                best_score,
            )
            return containing_match
        if best_match and best_score >= MIN_IDENTIFIED_ITEM_MATCH_SCORE:
            category, item = best_match
            logger.info(
                "店OCR: アイテム名 近似一致 target=%r category=%s item=%s score=%.3f",
                target,
                category,
                item.name,
                best_score,
            )
            return best_match
        partial_match = self.find_equipment_by_partial_name(target) if allow_partial else None
        if partial_match:
            return partial_match
        if best_match:
            category, item = best_match
            logger.info(
                "店OCR: アイテム名 一致なし target=%r best_category=%s best_item=%s best_score=%.3f threshold=%.3f",
                target,
                category,
                item.name,
                best_score,
                MIN_IDENTIFIED_ITEM_MATCH_SCORE,
            )
        return None

    def find_equipment_by_partial_name(self, target):
        """名前の端が欠けて読まれた武器・盾（「ドレイ」「ドよけの盾+3」）を、ただ1つに決まる時だけ当てる。

        武器・盾は識別済みの印を付けないので、取り違えても道具の識別状態は変わらない。
        """
        # 正規化で「-」は消えるので、末尾の数字（補正値）ごと外す
        stem = re.sub(r"[+-]?\d+$", "", target)
        if len(stem) < 3:
            return None
        matches = [
            (category, item)
            for category in ("buki", "tate")
            for item in self.get_all_items(category)
            if stem in self.normalize_item_match_text(item.name)
        ]
        if len(matches) != 1:
            return None
        category, item = matches[0]
        logger.info("店OCR: アイテム名 欠け一致 target=%r category=%s item=%s", target, category, item.name)
        return matches[0]

    def normalize_item_match_text(self, text):
        normalized = normalize_ocr_text(text).translate(OCR_VARIANT_KANJI)
        return normalized.replace("力の草", "ちからの草")

    def detect_shop_item_category(self, text):
        target = normalize_ocr_text(text)
        for hint, category in SHOP_CATEGORY_HINTS.items():
            if hint in target:
                logger.info("店OCR: 種別判定 target=%r hint=%s category=%s", target, hint, category)
                return category
        logger.info("店OCR: 種別判定なし target=%r", target)
        return None

    def filter_candidates_by_shown_capacity(self, candidates, item_text):
        """名前に出ている回数・容量で候補を絞る。

        「[3]」のように数が出ていれば、その数の候補だけ。「[-2]」なら 2 回使った後の残りなので、
        最初の数の上限から 2 を引いた数まで。「[?]」や数の無い名前は絞らない。
        """
        text = unicodedata.normalize("NFKC", item_text or "")
        exact = re.search(r"\[(\d+)\]", text)
        used = re.search(r"\[-(\d+)\]", text)
        # 武器・盾は、名前に強化値が出ている時だけその強化値の候補に絞る。数が出ていない時は強化値が
        # 分からない（店の品物など）ので、値段から強化値を当てる今までどおりにする
        plus = re.search(r"([+-]\d+)$", text.strip())
        shown_plus = f"{'+' if plus.group(1).startswith('+') else ''}{int(plus.group(1))}" if plus else None
        kept = []
        for candidate in candidates:
            item, detail, _state = candidate
            if item.category.name in ("buki", "tate"):
                if shown_plus is None or detail == shown_plus:
                    kept.append(candidate)
                continue
            if not exact and not used:
                kept.append(candidate)
                continue
            match = re.fullmatch(r"\[(\d+)\]", detail or "")
            if not match:
                kept.append(candidate)
                continue
            capacity = int(match.group(1))
            if exact and capacity != int(exact.group(1)):
                continue
            if used and capacity > getattr(item, "capa_max", capacity) - int(used.group(1)):
                continue
            kept.append(candidate)
        return kept

    def is_dungeon_place_name(self, place_name):
        """画面左上の場所の名前が、ダンジョン名かダンジョンの中の場所の名前か（データの一覧で照らす）。"""
        names = getattr(self, "_dungeon_place_names", None)
        if names is None:
            names = set()
            for dungeon in self.dungeons:
                names.add(dungeon["name"])
                names.update(dungeon.get("place_names") or [])
            self._dungeon_place_names = names
        return place_name in names

    def read_memory_kind_marks(self):
        """ゲームのメモリから、この冒険で識別済みの種類の名前と、付けた名前を読む。読めない時は None（今までの並べ方）。"""
        from src.memory_reader import MemoryReadError, ShirenMemoryReader

        try:
            if getattr(self, "memory_reader", None) is None:
                self.memory_reader = ShirenMemoryReader()
            return self.memory_reader.read_kind_marks()
        except (MemoryReadError, OSError) as error:
            logger.info("メモリ読み取り: 識別済み・命名済みを読めない（%s）", error)
            return None

    def order_candidates_by_kind_marks(self, candidates, marks):
        """メモリ読み取りの時、候補を「どちらでもない → 命名済み → 識別済み」の順に並べ、印を覚える。

        識別済み・命名済みはゲームのメモリ（この冒険の状態）から決め、ヘルパーの手の印は使わない。
        命名済みは、ゲームで付けた名前が候補の名前と文字どおり同じ時だけ（名前を付ける一覧から選んだ名前）。
        """
        self.shop_candidate_marks = {}
        if marks is None:
            return candidates
        identified, named = marks
        rank = {"": 0, "named": 1, "identified": 2}
        for item, _detail, _state in candidates:
            if item.name in identified:
                self.shop_candidate_marks[item.name] = "identified"
            elif item.name in named:
                self.shop_candidate_marks[item.name] = "named"
        return sorted(candidates, key=lambda candidate: rank[self.shop_candidate_marks.get(candidate[0].name, "")])

    def find_shop_price_candidates(self, category, price, price_kind, include_identified=False):
        candidates = []
        for item in self.get_target_items(category):
            if item.default_get or (item.get and not include_identified):
                continue
            candidates.extend(self.find_item_price_candidates(item, price, price_kind))
        return self.sort_shop_price_candidates(candidates)

    def find_manual_shop_price_candidates(self, category, price, price_kind):
        # 手での検索には、メモリの識別済み・命名済みの札を付けない（前の検索の札を残さない）
        self.shop_candidate_marks = {}
        candidates = []
        seen = set()
        price_kinds = ("buy", "sell") if price_kind == "manual" else (price_kind,)
        for target_price_kind in price_kinds:
            for candidate in self.find_shop_price_candidates(category, price, target_price_kind):
                item, detail, price_state = candidate
                key = (id(item), detail, price_state)
                if key in seen:
                    continue
                seen.add(key)
                candidates.append(candidate)
        return self.sort_shop_price_candidates(candidates)

    def manual_shop_controls(self, source="item"):
        if source == "item_monster" and self.item_monster_manual_shop_category_combo:
            return {
                "category_combo": self.item_monster_manual_shop_category_combo,
                "price_edit": self.item_monster_manual_shop_price_edit,
                "price_kind_group": self.item_monster_manual_shop_price_kind_group,
                "price_kind_none": self.item_monster_manual_shop_price_kind_none,
                "name_edit": self.item_monster_manual_shop_name_edit,
            }
        return {
            "category_combo": self.manual_shop_category_combo,
            "price_edit": self.manual_shop_price_edit,
            "price_kind_group": self.manual_shop_price_kind_group,
            "price_kind_none": self.manual_shop_price_kind_none,
            "name_edit": self.manual_shop_name_edit,
        }

    def manual_shop_control_sets(self):
        controls = [self.manual_shop_controls("item")]
        if self.item_monster_manual_shop_category_combo:
            controls.append(self.manual_shop_controls("item_monster"))
        return controls

    def manual_shop_price_kind_from_controls(self, controls):
        checked = controls["price_kind_group"].checkedButton()
        if not checked:
            return "manual"
        return checked.property("price_kind") or "manual"

    def sync_manual_shop_controls(self, source):
        if self.manual_shop_controls_syncing:
            return

        source_controls = self.manual_shop_controls(source)
        category = source_controls["category_combo"].currentData()
        price_text = source_controls["price_edit"].text()
        price_kind = self.manual_shop_price_kind_from_controls(source_controls)
        name_text = source_controls["name_edit"].text()

        self.manual_shop_controls_syncing = True
        try:
            for controls in self.manual_shop_control_sets():
                if controls["category_combo"] is source_controls["category_combo"]:
                    continue
                widgets = [
                    controls["category_combo"],
                    controls["price_edit"],
                    controls["name_edit"],
                    controls["price_kind_group"],
                ]
                previous_blocks = [widget.blockSignals(True) for widget in widgets]
                try:
                    index = controls["category_combo"].findData(category)
                    if index >= 0:
                        controls["category_combo"].setCurrentIndex(index)
                    controls["price_edit"].setText(price_text)
                    controls["name_edit"].setText(name_text)
                    for button in controls["price_kind_group"].buttons():
                        if button.property("price_kind") == price_kind:
                            button.setChecked(True)
                            break
                finally:
                    for widget, blocked in zip(widgets, previous_blocks):
                        widget.blockSignals(blocked)
        finally:
            self.manual_shop_controls_syncing = False

    def on_manual_shop_controls_changed(self, source):
        if self.manual_shop_controls_syncing:
            return
        self.sync_manual_shop_controls(source)
        self.update_manual_shop_price_search(source)

    def current_manual_shop_price(self, source="item"):
        text = self.manual_shop_controls(source)["price_edit"].text().strip().replace(",", "")
        if not text:
            return None
        try:
            return int(text)
        except ValueError:
            return None

    def current_manual_shop_price_kind(self, source="item"):
        return self.manual_shop_price_kind_from_controls(self.manual_shop_controls(source))

    def manual_shop_result(self, category, price, price_kind, name=""):
        category_label = ITEM_CATEGORY_LABELS.get(category, category)
        item_text = name.strip() or f"手動サーチ: {category_label}"
        return SimpleNamespace(
            item_text=item_text,
            price=price,
            price_kind=price_kind,
            manual=True,
            raw_texts=[],
        )

    def update_manual_shop_price_search(self, source="item"):
        controls = self.manual_shop_controls(source)
        if not controls["category_combo"] or not controls["price_edit"]:
            return

        category = controls["category_combo"].currentData()
        price = self.current_manual_shop_price(source)
        price_kind = self.current_manual_shop_price_kind(source)
        if not category or price is None:
            self.hide_shop_price_state()
            return

        candidates = self.find_manual_shop_price_candidates(category, price, price_kind)
        result = self.manual_shop_result(category, price, price_kind, controls["name_edit"].text())
        self.broadcast_shop_price_state(result, category, candidates)
        items = [candidate[0] for candidate in candidates]
        self.select_items_in_table(category, items)

        price_kind_label = self.manual_shop_price_kind_label(price_kind)
        category_label = ITEM_CATEGORY_LABELS.get(category, category)
        if candidates:
            names = [self.format_shop_candidate(candidate) for candidate in candidates]
            preview = "、".join(names[:8])
            suffix = f" 他{len(names) - 8}件" if len(names) > 8 else ""
            self.statusBar().showMessage(
                f"手動サーチ候補: {category_label} {price_kind_label}{price}G -> {preview}{suffix}",
                8000,
            )
        else:
            self.statusBar().showMessage(f"手動サーチ候補なし: {category_label} {price_kind_label}{price}G", 5000)

    def add_manual_shop_candidate(self, source="item"):
        self.sync_manual_shop_controls(source)
        controls = self.manual_shop_controls(source)
        category = controls["category_combo"].currentData()
        price = self.current_manual_shop_price(source)
        price_kind = self.current_manual_shop_price_kind(source)
        name = controls["name_edit"].text().strip()
        if not category or price is None:
            self.statusBar().showMessage("カテゴリと値段を入力してください", 3000)
            return

        candidates = self.find_manual_shop_price_candidates(category, price, price_kind)
        result = self.manual_shop_result(category, price, price_kind, name)
        self.broadcast_shop_price_state(result, category, candidates)
        items = [candidate[0] for candidate in candidates]
        self.select_items_in_table(category, items)

        if name and candidates:
            self.remember_shop_price_candidates(result, category, candidates)
            for controls in self.manual_shop_control_sets():
                controls["price_edit"].clear()
                controls["name_edit"].clear()
            self.statusBar().showMessage(f"識別候補に追加しました: {name}", 4000)
        elif name:
            self.statusBar().showMessage(f"追加できる候補がありません: {name}", 4000)
        else:
            self.statusBar().showMessage("未識別名を入力すると識別候補に追加できます", 4000)

    def manual_shop_price_kind_label(self, price_kind):
        if price_kind == "buy":
            return "買値"
        if price_kind == "sell":
            return "売値"
        return "価格"

    def remember_shop_price_candidates(self, result, category, candidates):
        if category in ("buki", "tate") or not candidates:
            return

        key = normalize_ocr_text(result.item_text) or str(result.item_text)
        entry = self.shop_candidate_history.setdefault(
            key,
            {
                "display_name": result.item_text,
                "category": category,
                "candidates": [],
                "seen": set(),
            },
        )
        entry["display_name"] = result.item_text or entry["display_name"]
        entry["category"] = category

        changed = False
        for candidate in candidates:
            item, _detail, price_state = candidate
            if item.category.name in ("buki", "tate"):
                continue
            candidate_key = (id(item), price_state)
            if candidate_key in entry["seen"]:
                continue
            entry["seen"].add(candidate_key)
            entry["candidates"].append(candidate)
            changed = True

        if changed:
            self.update_shop_candidate_history_table()

    def update_shop_candidate_history_table(self):
        table = getattr(self, "shop_candidate_table", None)
        if not table:
            return

        rows = []
        for entry in self.shop_candidate_history.values():
            visible_candidates = [
                candidate
                for candidate in entry["candidates"]
                if not candidate[0].get and not candidate[0].default_get
            ]
            visible_candidates = self.sort_shop_price_candidates(visible_candidates)
            if not visible_candidates:
                continue
            rows.append((entry["display_name"], entry["category"], visible_candidates))

        table.setRowCount(len(rows))
        row_height = table.fontMetrics().height() + 8
        table.verticalHeader().setDefaultSectionSize(row_height)
        for row, (display_name, category, candidates) in enumerate(rows):
            values = [
                display_name,
                ITEM_CATEGORY_LABELS.get(category, category),
                "、".join(self.format_shop_history_candidate(candidate) for candidate in candidates),
            ]
            background = QColor(SHOP_CANDIDATE_CATEGORY_COLORS.get(category, "#ffffff"))
            for column, value in enumerate(values):
                cell = QTableWidgetItem(str(value))
                cell.setBackground(QBrush(background))
                table.setItem(row, column, cell)
            table.setRowHeight(row, row_height)

    def format_shop_history_candidate(self, candidate):
        item, _detail, price_state = candidate
        price_state_text = f"({price_state})" if price_state else ""
        return f"{item.name}{price_state_text}"

    def add_named_item_candidates(self, candidates, named_item, category, price, price_kind):
        """緑の名前（名前を付けた・装備中）の道具が識別済みで候補から外れていても、値段が合えば候補に入れる。"""
        if named_item is None or price is None or named_item.category.name != category:
            return candidates
        extra = [
            candidate
            for candidate in self.find_item_price_candidates(named_item, price, price_kind)
            if candidate not in candidates
        ]
        return self.sort_shop_price_candidates(list(candidates) + extra) if extra else candidates

    def find_item_price_candidates(self, item, price, price_kind):
        candidates = []
        can_be_blessed = item.category.name not in NON_BLESSABLE_ITEM_CATEGORIES
        for candidate_price, detail in self.iter_item_prices(item, price_kind):
            if candidate_price == price:
                candidates.append((item, detail, ""))
            if can_be_blessed and candidate_price * 2 == price:
                candidates.append((item, detail, "祝福"))
            if candidate_price * 87 // 100 == price:
                candidates.append((item, detail, "呪い"))
        return self.sort_shop_price_candidates(candidates)

    def sort_shop_price_candidates(self, candidates):
        return sorted(candidates, key=lambda candidate: candidate[2] == "祝福")

    def iter_item_prices(self, item, price_kind):
        attr = "sell" if price_kind == "sell" else "buy"
        unit_attr = "sell_unit" if price_kind == "sell" else "buy_unit"
        base = getattr(item, attr, 0)
        if item.category.name in ("buki", "tate"):
            unit = EQUIPMENT_SELL_CORRECTION_UNIT if price_kind == "sell" else EQUIPMENT_BUY_CORRECTION_UNIT
            correction_min = -self.get_equipment_base_power(item)
            for correction in range(correction_min, EQUIPMENT_PRICE_CORRECTION_MAX + 1):
                price = base + unit * correction
                if price <= 0:
                    continue
                # +0 も出す（補正値の分からない装備で、呪いの有無と合わせて判断できるように）
                sign = "+" if correction >= 0 else ""
                detail = f"{sign}{correction}"
                yield price, detail
            return

        unit = getattr(item, unit_attr, None)
        if unit is None:
            yield base, ""
            return

        # 使って減った杖・壺もあるので、最初の回数の下限ではなく 0 から数える
        for capacity in range(0, item.capa_max + 1):
            yield base + unit * capacity, f"[{capacity}]"

    def get_equipment_base_power(self, item):
        try:
            return max(0, int(item.raw_data.get("基礎値", 0)))
        except (TypeError, ValueError):
            return 0

    def format_shop_candidate(self, candidate):
        item, detail, price_state = candidate
        price_state_text = f"({price_state})" if price_state else ""
        return f"{item.name}{detail}{price_state_text}"

    def shop_candidate_payload(self, candidate):
        item, detail, price_state = candidate
        return {
            "name": item.name,
            "category": item.category.name,
            "category_label": ITEM_CATEGORY_LABELS.get(item.category.name, item.category.ja),
            "buy": item.buy,
            "sell": item.sell,
            "detail": detail,
            "price_state": price_state,
            "kind_mark": getattr(self, "shop_candidate_marks", {}).get(item.name, ""),
            "label": self.format_shop_candidate(candidate),
        }

    def broadcast_shop_price_state(self, result, category, candidates, exact_item=None):
        if not candidates:
            self.hide_shop_price_state()
            return

        if getattr(result, "manual", False):
            price_label = "買値/売値"
            if result.price_kind == "buy":
                price_label = "買値"
            elif result.price_kind == "sell":
                price_label = "売値"
        else:
            price_label = "買取価格" if result.price_kind == "sell" else "販売価格"
        if getattr(result, "source", "ocr") == "memory":
            price_label = f"{price_label}（メモリ・試験中）"
        category_label = ITEM_CATEGORY_LABELS.get(category, category or "判定不可")
        self.shop_price_visible = True
        self.shop_price_source = "manual" if getattr(result, "manual", False) else getattr(result, "source", "ocr")
        self.last_shop_price_visible_time = time.monotonic()
        payload = {
            "visible": True,
            "item_text": result.item_text,
            "price": result.price,
            "price_kind": result.price_kind,
            "price_label": price_label,
            "category": category,
            "category_label": category_label,
            "exact_item": exact_item.name if exact_item else "",
            "raw_texts": list(result.raw_texts),
            "candidates": [self.shop_candidate_payload(candidate) for candidate in candidates],
            "updated_at": datetime.datetime.now().strftime("%H:%M:%S"),
        }
        self.latest_shop_price_data = payload
        if self.websocket_server:
            self.websocket_server.update_shop_price_data(payload)
        if not getattr(result, "manual", False):
            candidate_names = []
            for candidate in candidates:
                name = candidate[0].name
                if getattr(self, "shop_candidate_marks", {}).get(name) == "identified":
                    continue
                if name not in candidate_names:
                    candidate_names.append(name)
            self.voice_guidance.announce(
                "shop_price",
                shop_price_announcement(result.price, category_label, candidate_names),
            )

    def hide_shop_price_state_if_stale(self):
        if not self.shop_price_visible:
            return
        if time.monotonic() - self.last_shop_price_visible_time < SHOP_PRICE_HIDE_GRACE_SECONDS:
            return
        self.hide_shop_price_state()

    def hide_shop_price_state(self):
        self.last_shop_status_message = ""
        if not self.shop_price_visible:
            return
        self.shop_price_visible = False
        self.last_shop_result_signature = None
        payload = {
            "visible": False,
            "candidates": [],
            "updated_at": datetime.datetime.now().strftime("%H:%M:%S"),
        }
        if self.latest_shop_price_data.get("candidates"):
            self.latest_shop_price_data = {
                **self.latest_shop_price_data,
                "visible": False,
            }
        else:
            self.latest_shop_price_data = payload
        if self.websocket_server:
            self.websocket_server.update_shop_price_data(payload)

    def select_items_in_table(self, category, items):
        if category in ("buki", "tate"):
            return

        current_tab_label = ""
        if self.dungeon_data_tabs:
            current_tab_label = self.dungeon_data_tabs.tabText(self.dungeon_data_tabs.currentIndex())
        if current_tab_label not in ("アイテム", "アイテム+モンスター"):
            return

        primary_table = self.item_tables.get(category)
        item_monster_table = self.item_monster_item_tables.get(category)
        table = item_monster_table if self.is_item_monster_tab_active() and item_monster_table else primary_table
        if not table:
            return

        if self.top_tabs:
            self.top_tabs.setCurrentIndex(0)
        tab_index = ITEM_CATEGORIES.index(category)
        if table is item_monster_table:
            item_monster_index = self.find_dungeon_data_tab("アイテム+モンスター")
            if item_monster_index >= 0:
                self.dungeon_data_tabs.setCurrentIndex(item_monster_index)
            self.item_monster_identify_tabs.setCurrentIndex(tab_index)
        else:
            item_index = self.find_dungeon_data_tab("アイテム")
            if item_index >= 0:
                self.dungeon_data_tabs.setCurrentIndex(item_index)
            self.identify_tabs.setCurrentIndex(tab_index)

        table.clearSelection()
        target = self.get_target_items(category)
        selected_rows = []
        for item in items:
            try:
                row = target.index(item)
            except ValueError:
                continue
            table.selectRow(row)
            selected_rows.append(row)
        if selected_rows:
            first_row = selected_rows[0]
            table.setCurrentCell(first_row, 0)
            for row in selected_rows:
                table.selectRow(row)
            table.scrollToItem(table.item(first_row, 0))

    def broadcast_capture_state(self):
        if not self.websocket_server:
            return
        self.websocket_server.update_capture_data(
            {
                "capture_count": self.capture_count,
                "last_capture_time": self.last_capture_time,
                "status": self.capture_status,
                "monitor_source_name": self.config.monitor_source_name,
            }
        )

    def execute_obs_triggers(self, trigger: str):
        """指定されたトリガーのOBS制御を実行"""
        if trigger not in ("app_start", "app_end", "dosukoi_alert", "entou_alert"):
            return
        if not self.config.obs_enabled:
            return

        try:
            from src.obs_control import OBSControlData

            control_data = OBSControlData()
            control_data.set_config(self.config)
            settings = control_data.get_settings_by_trigger(trigger)
            if not settings or not self.obs_manager.is_connected:
                return

            for setting in settings:
                try:
                    action = setting["action"]

                    if action == "switch_scene":
                        target_scene = setting.get("scene")
                        if target_scene:
                            self.obs_manager.change_scene(target_scene)

                    elif action in ("show_source", "hide_source"):
                        scene_name = setting.get("scene")
                        source_name = setting.get("source")
                        if scene_name and source_name:
                            mod_scene_name, scene_item_id = self.obs_manager.search_itemid(scene_name, source_name)
                            if scene_item_id:
                                if action == "show_source":
                                    self.obs_manager.enable_source(mod_scene_name, scene_item_id)
                                else:
                                    self.obs_manager.disable_source(mod_scene_name, scene_item_id)

                    elif action == "autosave_source":
                        scene_name = setting.get("scene")
                        source_name = setting.get("source")
                        if scene_name and source_name:
                            _, scene_item_id = self.obs_manager.search_itemid(scene_name, source_name)
                            if scene_item_id:
                                filename = os.path.splitext(source_name)[0]
                                image_format = self.config.image_save_format
                                filename += f"_{datetime.datetime.now().strftime('%Y%m%d_%H%M')}.{image_format}"
                                dst = Path(self.config.image_save_path).resolve() / filename
                                quality = (
                                    IMAGE_SAVE_JPEG_QUALITY
                                    if image_format == IMAGE_SAVE_FORMAT_JPG
                                    else 100
                                )
                                self.obs_manager.save_screenshot_dst(
                                    source_name,
                                    str(dst),
                                    disable_wh=True,
                                    img_format=image_format,
                                    quality=quality,
                                )
                except Exception as e:
                    logger.error(f"制御実行エラー (trigger: {trigger}, setting: {setting}): {e}")
        except Exception as e:
            logger.error(traceback.format_exc())
            logger.error(f"トリガー実行エラー ({trigger}): {e}")

    def closeEvent(self, event):
        if self._closing:
            if self.voice_guidance.is_finished():
                event.accept()
            else:
                event.ignore()
            return
        self._closing = True
        self.execute_obs_triggers("app_end")
        self.stop_manpuku_warning()
        self.voice_guidance.shutdown()
        self.game_overlay.close()
        self.remove_global_hotkeys()
        self.main_timer.stop()
        self.display_timer.stop()
        self.spout_capture.stop()
        if self.capture_worker and self.capture_worker.is_alive():
            self.capture_worker.join(timeout=3.0)
        if self.config.obs_enabled:
            self.obs_manager.disconnect()
        self.save_identification_settings()
        self.save_window_geometry()

        self.stop_http_server()
        self.stop_websocket_server()

        logger.info("アプリケーション終了")
        if self.voice_guidance.is_finished():
            event.accept()
        else:
            event.ignore()
            self.voice_close_timer = QTimer(self)
            self.voice_close_timer.timeout.connect(self.finish_voice_shutdown)
            self.voice_close_timer.start(100)

    def finish_voice_shutdown(self):
        if self.voice_guidance.is_finished():
            self.voice_close_timer.stop()
            self.close()


def main():
    set_windows_app_user_model_id()
    startup_trace("set Windows AppUserModelID")
    app = QApplication(sys.argv)
    startup_trace("created QApplication")
    app.setApplicationName("Siren 6 Helper")
    app.setOrganizationName("dj-kata")
    icon_path = application_icon_path()
    if icon_path is not None:
        app.setWindowIcon(QIcon(str(icon_path)))
        startup_trace(f"set application icon: {icon_path}")
    else:
        logger.warning("アプリケーションアイコンが見つかりませんでした")
    app.setStyle("Fusion")
    startup_trace("set app style")

    window = MainWindow()
    startup_trace("created MainWindow")
    if not app.windowIcon().isNull():
        window.setWindowIcon(app.windowIcon())
        startup_trace("set window icon")
    window.show()
    startup_trace("showed MainWindow")
    if SWVER != app_version.DEV:
        start_auto_update_check(window, SWVER)
    startup_trace("scheduled update check")

    sys.exit(app.exec())


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        write_fatal_error(exc)
        try:
            app = QApplication.instance() or QApplication(sys.argv)
            if is_debug_mode_enabled_from_config():
                detail = "\n\n詳細は log/fatal_error.log を確認してください。"
            else:
                detail = ""
            QMessageBox.critical(None, "Siren 6 Helper 起動エラー", f"{exc}{detail}")
        except Exception:
            pass
        raise
