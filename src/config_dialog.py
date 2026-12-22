"""
設定ダイアログ
Configに残っている共通設定だけを編集する。
"""

import os

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src.config import (
    ALERT_OUTPUT_SOUND,
    ALERT_OUTPUT_VOICEVOX,
    CAPTURE_MODE_DIRECT,
    CAPTURE_MODE_FULLSCREEN,
    CAPTURE_MODE_NONE,
    CAPTURE_MODE_OBS,
    CAPTURE_MODE_SPOUT,
    AUTO_CAPTURE_FLOOR_INTERVAL_10,
    AUTO_CAPTURE_FLOOR_INTERVAL_25,
    AUTO_CAPTURE_FLOOR_INTERVAL_5,
    AUTO_CAPTURE_FLOOR_INTERVAL_ALL,
    Config,
    GAME_OVERLAY_SHOP_PRICE_SIZE_LARGE,
    GAME_OVERLAY_SHOP_PRICE_SIZE_MEDIUM,
    GAME_OVERLAY_SHOP_PRICE_SIZE_SMALL,
    IMAGE_SAVE_FORMAT_JPG,
    IMAGE_SAVE_FORMAT_PNG,
)
from src.funcs import load_ui_text
from src.logger import get_logger, set_debug_logging_enabled
from src.network_info import get_local_ipv4_interfaces
from src.voice_audio import audio_output_devices
from src.voice_guidance import start_voice_preview

logger = get_logger(__name__)


class ConfigDialog(QDialog):
    """基本設定ダイアログ"""

    def __init__(self, config: Config, parent=None):
        super().__init__(parent)
        self.config = config
        self.ui = load_ui_text(config)

        self.setWindowTitle(self.ui.window.settings_title)
        self.setMinimumWidth(520)

        self.init_ui()
        self.load_config_values()

    def init_ui(self):
        layout = QVBoxLayout()
        self.setLayout(layout)

        tab_widget = QTabWidget()
        tab_widget.addTab(self.create_general_tab(), self.ui.tab.feature)
        tab_widget.addTab(self.create_overlay_tab(), self.ui.tab.overlay)
        tab_widget.addTab(self.create_voicevox_tab(), self.ui.tab.voicevox)
        layout.addWidget(tab_widget)

        button_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

    def create_general_tab(self):
        widget = QWidget()
        layout = QVBoxLayout()
        widget.setLayout(layout)

        general_group = QGroupBox(self.ui.feature.other_group)
        form = QFormLayout()
        general_group.setLayout(form)

        self.image_save_path_edit = QLineEdit()
        browse_button = QPushButton(self.ui.dialog.browse)
        browse_button.clicked.connect(self.on_browse_clicked)
        path_layout = QHBoxLayout()
        path_layout.addWidget(self.image_save_path_edit)
        path_layout.addWidget(browse_button)
        form.addRow(self.ui.feature.image_save_path, path_layout)

        self.image_save_format_combo = QComboBox()
        self.image_save_format_combo.addItem(self.ui.feature.image_save_format_png, IMAGE_SAVE_FORMAT_PNG)
        self.image_save_format_combo.addItem(self.ui.feature.image_save_format_jpg, IMAGE_SAVE_FORMAT_JPG)
        form.addRow(self.ui.feature.image_save_format, self.image_save_format_combo)

        self.auto_capture_enabled_check = QCheckBox(self.ui.feature.auto_capture_enabled)
        form.addRow(self.auto_capture_enabled_check)

        auto_capture_detail_layout = QVBoxLayout()
        auto_capture_detail_layout.setContentsMargins(24, 0, 0, 0)
        floor_change_layout = QHBoxLayout()
        self.auto_capture_on_floor_change_check = QCheckBox(
            self.ui.feature.auto_capture_on_floor_change
        )
        self.auto_capture_on_floor_change_check.toggled.connect(self.update_auto_capture_controls)
        floor_change_layout.addWidget(self.auto_capture_on_floor_change_check)
        self.auto_capture_floor_interval_group = QButtonGroup(self)
        self.auto_capture_floor_interval_buttons = []
        for label, value in (
            (self.ui.feature.auto_capture_floor_interval_all, AUTO_CAPTURE_FLOOR_INTERVAL_ALL),
            (self.ui.feature.auto_capture_floor_interval_5, AUTO_CAPTURE_FLOOR_INTERVAL_5),
            (self.ui.feature.auto_capture_floor_interval_10, AUTO_CAPTURE_FLOOR_INTERVAL_10),
            (self.ui.feature.auto_capture_floor_interval_25, AUTO_CAPTURE_FLOOR_INTERVAL_25),
        ):
            button = QRadioButton(label)
            self.auto_capture_floor_interval_group.addButton(button)
            self.auto_capture_floor_interval_buttons.append((button, value))
            floor_change_layout.addWidget(button)
        floor_change_layout.addStretch()
        auto_capture_detail_layout.addLayout(floor_change_layout)
        self.auto_capture_on_adventure_result_check = QCheckBox(
            self.ui.feature.auto_capture_on_adventure_result
        )
        auto_capture_detail_layout.addWidget(self.auto_capture_on_adventure_result_check)
        form.addRow(auto_capture_detail_layout)

        self.websocket_data_port_edit = QLineEdit()
        self.websocket_data_port_edit.setValidator(QIntValidator(1000, 65535))
        form.addRow(self.ui.feature.websocket_port, self.websocket_data_port_edit)

        self.http_server_enabled_check = QCheckBox(self.ui.feature.http_server_enabled)
        form.addRow(self.http_server_enabled_check)

        self.http_server_port_edit = QLineEdit()
        self.http_server_port_edit.setValidator(QIntValidator(1000, 65535))
        form.addRow(self.ui.feature.http_server_port, self.http_server_port_edit)

        self.http_server_interface_combo = QComboBox()
        form.addRow(self.ui.feature.http_server_interface, self.http_server_interface_combo)

        self.keep_on_top_check = QCheckBox(self.ui.feature.keep_on_top)
        form.addRow(self.keep_on_top_check)

        self.debug_mode_check = QCheckBox(self.ui.feature.debug_mode)
        form.addRow(self.debug_mode_check)

        self.main_font_size_spin = QSpinBox()
        self.main_font_size_spin.setRange(8, 24)
        self.main_font_size_spin.setSuffix(" pt")
        form.addRow(self.ui.feature.main_font_size, self.main_font_size_spin)

        layout.addWidget(general_group)

        dosukoi_group = QGroupBox(self.ui.feature.dosukoi_alert_group)
        dosukoi_form = QFormLayout()
        dosukoi_group.setLayout(dosukoi_form)

        self.capture_mode_combo = QComboBox()
        self.capture_mode_combo.addItem(self.ui.feature.capture_mode_none, CAPTURE_MODE_NONE)
        self.capture_mode_combo.addItem(self.ui.feature.capture_mode_obs, CAPTURE_MODE_OBS)
        self.capture_mode_combo.addItem(self.ui.feature.capture_mode_direct, CAPTURE_MODE_DIRECT)
        self.capture_mode_combo.addItem(
            self.ui.feature.capture_mode_fullscreen,
            CAPTURE_MODE_FULLSCREEN,
        )
        self.capture_mode_combo.addItem(self.ui.feature.capture_mode_spout, CAPTURE_MODE_SPOUT)
        dosukoi_form.addRow(self.ui.feature.capture_mode, self.capture_mode_combo)
        self.spout_sender_edit = QLineEdit()
        self.spout_sender_edit.setPlaceholderText("Spout_OBS_Filter")
        self.spout_sender_edit.setToolTip(self.ui.feature.spout_sender_tip)
        dosukoi_form.addRow(self.ui.feature.spout_sender, self.spout_sender_edit)
        self.capture_mode_combo.currentIndexChanged.connect(self.update_spout_controls)

        self.obs_capture_interval_spin = QDoubleSpinBox()
        self.obs_capture_interval_spin.setRange(1.0, 30.0)
        self.obs_capture_interval_spin.setSingleStep(0.5)
        self.obs_capture_interval_spin.setDecimals(1)
        self.obs_capture_interval_spin.setSuffix(" sec")
        dosukoi_form.addRow(self.ui.feature.obs_capture_interval, self.obs_capture_interval_spin)

        self.dungeon_ocr_enabled_check = QCheckBox(self.ui.feature.dungeon_ocr_enabled)
        self.dungeon_ocr_enabled_check.toggled.connect(self.update_auto_capture_controls)
        dosukoi_form.addRow(self.dungeon_ocr_enabled_check)

        self.shop_ocr_enabled_check = QCheckBox(self.ui.feature.shop_ocr_enabled)
        dosukoi_form.addRow(self.shop_ocr_enabled_check)
        # 店・持ち物の読み方（試験中のメモリ読み取りを選べる）
        self.item_read_source_combo = QComboBox()
        self.item_read_source_combo.addItem("画像認識（今まで）", "ocr")
        self.item_read_source_combo.addItem("メモリ読み取り（試験中）", "memory")
        dosukoi_form.addRow("店・持ち物の読み方", self.item_read_source_combo)

        self.dosukoi_alert_enabled_check = QCheckBox(self.ui.feature.dosukoi_alert_enabled)
        self.dosukoi_alert_threshold_spin = QSpinBox()
        self.dosukoi_alert_threshold_spin.setRange(120, 200)
        dosukoi_alert_layout = QHBoxLayout()
        dosukoi_alert_layout.addWidget(self.dosukoi_alert_enabled_check)
        dosukoi_alert_layout.addStretch()
        dosukoi_alert_layout.addWidget(QLabel(self.ui.feature.dosukoi_alert_threshold))
        dosukoi_alert_layout.addWidget(self.dosukoi_alert_threshold_spin)
        dosukoi_form.addRow(dosukoi_alert_layout)

        self.entou_alert_enabled_check = QCheckBox(self.ui.feature.entou_alert_enabled)
        dosukoi_form.addRow(self.entou_alert_enabled_check)

        self.alert_output_combo = QComboBox()
        self.alert_output_combo.addItem(
            self.ui.feature.alert_output_sound,
            ALERT_OUTPUT_SOUND,
        )
        self.alert_output_combo.addItem(
            self.ui.feature.alert_output_voicevox,
            ALERT_OUTPUT_VOICEVOX,
        )
        self.alert_output_combo.currentIndexChanged.connect(self.update_alert_output_controls)
        dosukoi_form.addRow(self.ui.feature.alert_output, self.alert_output_combo)

        self.dosukoi_alert_volume_combo = QComboBox()
        for volume in range(0, 101, 20):
            self.dosukoi_alert_volume_combo.addItem(f"{volume}", volume)
        dosukoi_form.addRow(self.ui.feature.dosukoi_alert_volume, self.dosukoi_alert_volume_combo)

        self.auto_capture_enabled_check.toggled.connect(self.update_auto_capture_controls)

        layout.addWidget(dosukoi_group)
        layout.addStretch()
        return widget

    def create_overlay_tab(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)

        basic_group = QGroupBox(self.ui.overlay.basic_group)
        basic_layout = QVBoxLayout(basic_group)
        self.game_overlay_enabled_check = QCheckBox(self.ui.overlay.enable)
        basic_layout.addWidget(self.game_overlay_enabled_check)
        self.game_overlay_visible_in_capture_check = QCheckBox(self.ui.overlay.visible_in_capture)
        basic_layout.addWidget(self.game_overlay_visible_in_capture_check)
        layout.addWidget(basic_group)

        self.game_overlay_items_group = QGroupBox(self.ui.overlay.items_group)
        items_layout = QVBoxLayout(self.game_overlay_items_group)
        self.game_overlay_item_checks = {}
        for key in ("monsters", "shop_price", "alerts"):
            check = QCheckBox(getattr(self.ui.overlay, key))
            self.game_overlay_item_checks[key] = check
            items_layout.addWidget(check)
            if key == "shop_price":
                self.game_overlay_shop_price_size_widget = QWidget()
                size_layout = QHBoxLayout(self.game_overlay_shop_price_size_widget)
                size_layout.setContentsMargins(24, 0, 0, 0)
                size_layout.addWidget(QLabel(self.ui.overlay.shop_price_size))
                self.game_overlay_shop_price_size_group = QButtonGroup(self)
                self.game_overlay_shop_price_size_buttons = []
                for label, value in (
                    (self.ui.overlay.size_small, GAME_OVERLAY_SHOP_PRICE_SIZE_SMALL),
                    (self.ui.overlay.size_medium, GAME_OVERLAY_SHOP_PRICE_SIZE_MEDIUM),
                    (self.ui.overlay.size_large, GAME_OVERLAY_SHOP_PRICE_SIZE_LARGE),
                ):
                    button = QRadioButton(label)
                    self.game_overlay_shop_price_size_group.addButton(button)
                    self.game_overlay_shop_price_size_buttons.append((button, value))
                    size_layout.addWidget(button)
                size_layout.addStretch()
                items_layout.addWidget(self.game_overlay_shop_price_size_widget)
                check.toggled.connect(
                    self.game_overlay_shop_price_size_widget.setEnabled
                )
        layout.addWidget(self.game_overlay_items_group)

        help_label = QLabel(self.ui.overlay.help)
        help_label.setWordWrap(True)
        layout.addWidget(help_label)
        layout.addStretch()

        self.game_overlay_enabled_check.toggled.connect(
            self.game_overlay_items_group.setEnabled
        )
        return widget

    def create_voicevox_tab(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)

        basic_group = QGroupBox(self.ui.voice.basic_group)
        basic_layout = QVBoxLayout(basic_group)
        test_layout = QHBoxLayout()
        self.voice_test_button = QPushButton(self.ui.voice.test)
        self.voice_test_button.clicked.connect(self.on_voice_test)
        test_layout.addWidget(self.voice_test_button)
        test_layout.addStretch()
        basic_layout.addLayout(test_layout)

        form = QFormLayout()
        self.voicevox_url_edit = QLineEdit()
        self.voicevox_url_edit.setPlaceholderText("http://127.0.0.1:50021")
        self.voicevox_speaker_spin = QSpinBox()
        self.voicevox_speaker_spin.setRange(0, 2147483647)
        self.voicevox_timeout_spin = QSpinBox()
        self.voicevox_timeout_spin.setRange(1, 300)
        self.voicevox_timeout_spin.setSuffix(self.ui.voice.timeout_suffix)
        self.voice_output_combo = QComboBox()
        self.voice_output_combo.addItem(self.ui.voice.system_default, "")
        for device_id, name in audio_output_devices():
            self.voice_output_combo.addItem(name, device_id)
        self.voice_volume_spin = QSpinBox()
        self.voice_volume_spin.setRange(0, 100)
        self.voice_volume_spin.setSuffix("%")
        self.voice_pan_spin = QSpinBox()
        self.voice_pan_spin.setRange(-100, 100)
        self.voice_pan_spin.setToolTip(self.ui.voice.pan_tip)
        form.addRow(self.ui.voice.url, self.voicevox_url_edit)
        form.addRow(self.ui.voice.speaker, self.voicevox_speaker_spin)
        form.addRow(self.ui.voice.timeout, self.voicevox_timeout_spin)
        form.addRow(self.ui.voice.output_device, self.voice_output_combo)
        form.addRow(self.ui.voice.volume, self.voice_volume_spin)
        form.addRow(self.ui.voice.pan, self.voice_pan_spin)
        basic_layout.addLayout(form)
        layout.addWidget(basic_group)

        items_group = QGroupBox(self.ui.voice.items_group)
        items_layout = QVBoxLayout(items_group)
        self.voice_item_checks = {}
        for key in (
            "startup",
            "shutdown",
            "errors",
            "dosukoi_alert",
            "entou_alert",
            "capture_saved",
            "shop_price",
        ):
            check = QCheckBox(getattr(self.ui.voice, key))
            self.voice_item_checks[key] = check
            items_layout.addWidget(check)
        layout.addWidget(items_group)

        help_label = QLabel(self.ui.voice.help)
        help_label.setWordWrap(True)
        layout.addWidget(help_label)
        layout.addStretch()

        self.voice_test_timer = QTimer(self)
        self.voice_test_timer.setInterval(100)
        self.voice_test_timer.timeout.connect(self.poll_voice_test)
        self.voice_test_worker = None
        return widget

    def on_voice_test(self):
        if self.voice_test_timer.isActive():
            return
        url = (
            self.voicevox_url_edit.text().strip().rstrip("/")
            or "http://127.0.0.1:50021"
        )
        self.voice_test_worker = start_voice_preview(
            url,
            self.voicevox_speaker_spin.value(),
            self.voice_output_combo.currentData() or "",
            self.voice_volume_spin.value(),
            self.voice_pan_spin.value(),
            self.voicevox_timeout_spin.value(),
        )
        self.voice_test_button.setEnabled(False)
        self.voice_test_timer.start()

    def poll_voice_test(self):
        if self.voice_test_worker is not None and not self.voice_test_worker.is_alive():
            self.voice_test_timer.stop()
            self.voice_test_button.setEnabled(True)
            if self.voice_test_worker.failure:
                QMessageBox.warning(
                    self,
                    self.ui.voice.test_failed_title,
                    self.ui.voice.test_failed.format(
                        error=self.voice_test_worker.failure
                    ),
                )
            self.voice_test_worker = None

    def update_auto_capture_controls(self):
        dungeon_ocr_enabled = self.dungeon_ocr_enabled_check.isChecked()
        auto_capture_enabled = self.auto_capture_enabled_check.isChecked()
        self.auto_capture_enabled_check.setEnabled(dungeon_ocr_enabled)
        detail_enabled = dungeon_ocr_enabled and auto_capture_enabled
        floor_change_enabled = detail_enabled and self.auto_capture_on_floor_change_check.isChecked()
        self.auto_capture_on_floor_change_check.setEnabled(detail_enabled)
        for button, _value in self.auto_capture_floor_interval_buttons:
            button.setEnabled(floor_change_enabled)
        self.auto_capture_on_adventure_result_check.setEnabled(detail_enabled)

    def on_browse_clicked(self):
        current_dir = self.image_save_path_edit.text()
        if not os.path.exists(current_dir):
            current_dir = os.path.expanduser("~")

        dir_path = QFileDialog.getExistingDirectory(
            self, self.ui.dialog.select_image_path, current_dir
        )
        if dir_path:
            self.image_save_path_edit.setText(dir_path)

    def load_config_values(self):
        self.image_save_path_edit.setText(self.config.image_save_path)
        image_save_format_index = self.image_save_format_combo.findData(self.config.image_save_format)
        self.image_save_format_combo.setCurrentIndex(
            image_save_format_index if image_save_format_index >= 0 else 0
        )
        self.auto_capture_enabled_check.setChecked(bool(self.config.auto_capture_enabled))
        self.auto_capture_on_floor_change_check.setChecked(
            bool(self.config.auto_capture_on_floor_change)
        )
        floor_interval = self.config.auto_capture_floor_interval
        for button, value in self.auto_capture_floor_interval_buttons:
            if value == floor_interval:
                button.setChecked(True)
                break
        else:
            self.auto_capture_floor_interval_buttons[0][0].setChecked(True)
        self.auto_capture_on_adventure_result_check.setChecked(
            bool(self.config.auto_capture_on_adventure_result)
        )
        self.websocket_data_port_edit.setText(str(self.config.websocket_data_port))
        self.http_server_enabled_check.setChecked(bool(self.config.http_server_enabled))
        self.http_server_port_edit.setText(str(self.config.http_server_port))
        self.load_http_server_interfaces()
        index = self.capture_mode_combo.findData(self.config.capture_mode)
        self.capture_mode_combo.setCurrentIndex(index if index >= 0 else 0)
        self.spout_sender_edit.setText(self.config.spout_sender_name)
        self.update_spout_controls()
        self.obs_capture_interval_spin.setValue(self.config.obs_capture_interval_seconds)
        self.keep_on_top_check.setChecked(self.config.keep_on_top)
        self.game_overlay_visible_in_capture_check.setChecked(
            self.config.game_overlay_visible_in_capture
        )
        self.game_overlay_enabled_check.setChecked(
            self.config.game_overlay_enabled
        )
        for key, check in self.game_overlay_item_checks.items():
            check.setChecked(
                bool(getattr(self.config, f"game_overlay_{key}_enabled"))
            )
        shop_price_size = self.config.game_overlay_shop_price_size
        for button, value in self.game_overlay_shop_price_size_buttons:
            if value == shop_price_size:
                button.setChecked(True)
                break
        else:
            for button, value in self.game_overlay_shop_price_size_buttons:
                if value == GAME_OVERLAY_SHOP_PRICE_SIZE_MEDIUM:
                    button.setChecked(True)
                    break
        self.game_overlay_shop_price_size_widget.setEnabled(
            self.game_overlay_item_checks["shop_price"].isChecked()
        )
        self.game_overlay_items_group.setEnabled(
            self.game_overlay_enabled_check.isChecked()
        )
        self.debug_mode_check.setChecked(self.config.debug_mode)
        self.dungeon_ocr_enabled_check.setChecked(self.config.dungeon_ocr_enabled)
        self.shop_ocr_enabled_check.setChecked(self.config.shop_ocr_enabled)
        index = self.item_read_source_combo.findData(getattr(self.config, "item_read_source", "ocr"))
        self.item_read_source_combo.setCurrentIndex(index if index >= 0 else 0)
        self.dosukoi_alert_enabled_check.setChecked(self.config.dosukoi_alert_enabled)
        volume_index = self.dosukoi_alert_volume_combo.findData(self.config.dosukoi_alert_volume)
        self.dosukoi_alert_volume_combo.setCurrentIndex(volume_index if volume_index >= 0 else 5)
        self.dosukoi_alert_threshold_spin.setValue(self.config.dosukoi_alert_threshold)
        self.entou_alert_enabled_check.setChecked(self.config.entou_alert_enabled)
        alert_output_index = self.alert_output_combo.findData(self.config.alert_output)
        self.alert_output_combo.setCurrentIndex(
            alert_output_index if alert_output_index >= 0 else 0
        )
        self.voicevox_url_edit.setText(self.config.voicevox_url)
        self.voicevox_speaker_spin.setValue(self.config.voicevox_speaker_id)
        self.voicevox_timeout_spin.setValue(self.config.voicevox_timeout_seconds)
        output_index = self.voice_output_combo.findData(self.config.voice_output_device)
        if output_index < 0 and self.config.voice_output_device:
            self.voice_output_combo.addItem(
                self.ui.voice.output_unavailable,
                self.config.voice_output_device,
            )
            output_index = self.voice_output_combo.count() - 1
        self.voice_output_combo.setCurrentIndex(max(0, output_index))
        self.voice_volume_spin.setValue(self.config.voice_volume)
        self.voice_pan_spin.setValue(self.config.voice_pan)
        for key, check in self.voice_item_checks.items():
            check.setChecked(bool(getattr(self.config, f"voice_{key}")))
        self.main_font_size_spin.setValue(self.config.main_font_size)
        self.update_alert_output_controls()
        self.update_auto_capture_controls()

    def update_spout_controls(self, *_args):
        self.spout_sender_edit.setEnabled(self.capture_mode_combo.currentData() == CAPTURE_MODE_SPOUT)

    def update_alert_output_controls(self, *_args):
        self.dosukoi_alert_volume_combo.setEnabled(
            self.alert_output_combo.currentData() == ALERT_OUTPUT_SOUND
        )

    def accept(self):
        self.config.image_save_path = self.image_save_path_edit.text().strip() or "captures"
        self.config.image_save_format = self.image_save_format_combo.currentData() or IMAGE_SAVE_FORMAT_PNG
        self.config.auto_capture_enabled = self.auto_capture_enabled_check.isChecked()
        self.config.auto_capture_on_floor_change = self.auto_capture_on_floor_change_check.isChecked()
        self.config.auto_capture_floor_interval = AUTO_CAPTURE_FLOOR_INTERVAL_ALL
        for button, value in self.auto_capture_floor_interval_buttons:
            if button.isChecked():
                self.config.auto_capture_floor_interval = value
                break
        self.config.auto_capture_on_adventure_result = (
            self.auto_capture_on_adventure_result_check.isChecked()
        )
        try:
            port = int(self.websocket_data_port_edit.text())
            if 1000 <= port <= 65535:
                self.config.websocket_data_port = port
        except ValueError:
            logger.warning("ポート番号の変換に失敗しました。既存値を使用します")

        self.config.http_server_enabled = self.http_server_enabled_check.isChecked()
        try:
            port = int(self.http_server_port_edit.text())
            if 1000 <= port <= 65535:
                self.config.http_server_port = port
        except ValueError:
            logger.warning("HTTPポート番号の変換に失敗しました。既存値を使用します")
        self.config.http_server_interface = self.http_server_interface_combo.currentData() or ""

        self.config.capture_mode = self.capture_mode_combo.currentData() or CAPTURE_MODE_NONE
        self.config.spout_sender_name = self.spout_sender_edit.text().strip() or "Spout_OBS_Filter"
        self.config.obs_enabled = self.config.capture_mode == CAPTURE_MODE_OBS
        self.config.obs_capture_interval_seconds = self.obs_capture_interval_spin.value()
        self.config.keep_on_top = self.keep_on_top_check.isChecked()
        self.config.game_overlay_enabled = (
            self.game_overlay_enabled_check.isChecked()
        )
        self.config.game_overlay_visible_in_capture = (
            self.game_overlay_visible_in_capture_check.isChecked()
        )
        for key, check in self.game_overlay_item_checks.items():
            setattr(
                self.config,
                f"game_overlay_{key}_enabled",
                check.isChecked(),
            )
        self.config.game_overlay_shop_price_size = GAME_OVERLAY_SHOP_PRICE_SIZE_MEDIUM
        for button, value in self.game_overlay_shop_price_size_buttons:
            if button.isChecked():
                self.config.game_overlay_shop_price_size = value
                break
        self.config.debug_mode = self.debug_mode_check.isChecked()
        set_debug_logging_enabled(self.config.debug_mode)
        self.config.dungeon_ocr_enabled = self.dungeon_ocr_enabled_check.isChecked()
        self.config.shop_ocr_enabled = self.shop_ocr_enabled_check.isChecked()
        self.config.item_read_source = self.item_read_source_combo.currentData() or "ocr"
        self.config.dosukoi_alert_enabled = self.dosukoi_alert_enabled_check.isChecked()
        self.config.dosukoi_alert_volume = self.dosukoi_alert_volume_combo.currentData()
        self.config.dosukoi_alert_threshold = self.dosukoi_alert_threshold_spin.value()
        self.config.entou_alert_enabled = self.entou_alert_enabled_check.isChecked()
        self.config.alert_output = self.alert_output_combo.currentData() or ALERT_OUTPUT_SOUND
        self.config.voicevox_url = (
            self.voicevox_url_edit.text().strip().rstrip("/")
            or "http://127.0.0.1:50021"
        )
        self.config.voicevox_speaker_id = self.voicevox_speaker_spin.value()
        self.config.voicevox_timeout_seconds = self.voicevox_timeout_spin.value()
        self.config.voice_output_device = self.voice_output_combo.currentData() or ""
        self.config.voice_volume = self.voice_volume_spin.value()
        self.config.voice_pan = self.voice_pan_spin.value()
        for key, check in self.voice_item_checks.items():
            setattr(self.config, f"voice_{key}", check.isChecked())
        self.config.main_font_size = self.main_font_size_spin.value()
        self.config.save_config()
        logger.info("設定を保存しました")
        super().accept()

    def load_http_server_interfaces(self):
        selected = self.config.http_server_interface
        combo = self.http_server_interface_combo
        combo.clear()
        combo.addItem(self.ui.feature.http_server_interface_auto, "")
        found = False
        for interface in get_local_ipv4_interfaces():
            label = f"{interface.name} ({interface.address})"
            combo.addItem(label, interface.name)
            if interface.name == selected:
                found = True
        if selected and not found:
            combo.addItem(
                f"{selected} ({self.ui.feature.http_server_interface_missing})",
                selected,
            )
        index = combo.findData(selected)
        combo.setCurrentIndex(index if index >= 0 else 0)
