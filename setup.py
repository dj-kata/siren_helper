"""
IIDX Helper - cx_Freeze ビルド設定（PySide6対応版）
"""

import sys
from cx_Freeze import setup, Executable
import os
from pathlib import Path

# PySide6のパスを取得
try:
    import PySide6
    pyside6_path = Path(PySide6.__file__).parent
    
    # PySide6のプラグインディレクトリを含める
    include_files = []
    
    # プラグインディレクトリ（platforms, stylesなど）
    plugins_dir = pyside6_path / "plugins"
    if plugins_dir.exists():
        include_files.append((str(plugins_dir), "lib/PySide6/plugins"))
    
    # Qt翻訳ファイル
    translations_dir = pyside6_path / "translations"
    if translations_dir.exists():
        include_files.append((str(translations_dir), "lib/PySide6/translations"))
    
    # Qt.conf（プラグインパスを指定）
    qt_conf_content = """[Paths]
Prefix = .
Binaries = .
Plugins = lib/PySide6/plugins
"""
    # Qt.confを一時的に作成
    with open("qt.conf", "w") as f:
        f.write(qt_conf_content)
    include_files.append(("qt.conf", "qt.conf"))

except ImportError:
    include_files = []
    print("Warning: PySide6 not found. Build may not work correctly.")

# 実行時に参照するリソース
for source, target in [
    ("data", "data"),
    ("template", "template"),
    ("version.txt", "version.txt"),
    ("stat.html", "stat.html"),
    ("soubi.html", "soubi.html"),
    ("icon.ico", "icon.ico"),
]:
    if os.path.exists(source):
        include_files.append((source, target))

# アイコンファイル
if os.path.exists('src/icon.ico'):
    include_files.append(('src/icon.ico', 'src/icon.ico'))

# ビルドオプション
build_exe_options = {
    # 含めるパッケージ
    "packages": [
        "PySide6.QtCore",
        "PySide6.QtGui", 
        "PySide6.QtWidgets",
        "PySide6.QtMultimedia",
        "PySide6.QtNetwork",
        "obsws_python",  # OBS WebSocket連携に必要
        "websocket",     # obsws_pythonの依存関係（websocket-client）
        "websockets",
        "requests",
        "packaging",
        "cv2",
        "onnxocr",
        "onnxruntime",
        "PIL",
        "numpy",
        "imagehash",
        "dxcam",
        "SpoutGL",
        "comtypes",
        "pickle",
        "bz2",
        "json",
        "traceback",
        "logging",
        "logging.handlers",
        "hashlib",
        "math",
        "datetime",
        "time",
        "threading",
        "os",
        "sys",
        "enum",
        "bs4",
        "html",
        "typing",
        "ctypes",
        "ctypes.wintypes",
        "tkinter",      # GUIに必要
        "winsound",     # サウンド再生に必要
        # infnotebookはinclude_filesで対応（パッケージスキャンを回避）
    ],
    
    # 含めるモジュール
    "includes": [
        "src",
        "src.config",
        "src.classes",
        "src.funcs",
        "src.logger",
        "src.obs_control",
        "src.config_dialog",
        "src.spout_capture",
        "src.obs_dialog",
        "src.shop_ocr",
        "src.dungeon_ocr",
        # ctypes関連（Windows APIアクセスに必要）
        "ctypes",
        "ctypes.wintypes",
        "ctypes.util",
        # GUI/サウンド関連
        "tkinter",
        "winsound",
        # obsws_pythonはpackagesで指定
        # infnotebookはinclude_filesで対応（パッケージスキャンを回避）
        "obsws_python.events", 
        "obsws_python.subs",
        # "obsws_python.base"
        # 認識用
    ],
    
    # 除外するパッケージ（サイズ削減のため）
    "excludes": [
        # 認証情報の平文版は除外（暗号化版を使用）
        "src.credentials",
        "credentials",
        # 以下既存の除外設定
        # tkinterとwinsoundは必要なので除外しない
        "matplotlib",
        # "scipy",
        "pandas",
        "test",
        "unittest",
        # "urllib",
        # "xml",
        # "pydoc",
        "distutils",
        "setuptools",
        "pip",
        # PySide6の不要なモジュール
        "PySide6.QtOpenGL",
        "PySide6.QtPrintSupport",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtSql",
        "PySide6.QtTest",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.Qt3DCore",
        "PySide6.Qt3DRender",
        "PySide6.QtCharts",
        "PySide6.QtDataVisualization",
        # obsws_pythonの存在しないサブモジュール（エラー回避）
        "obsws_python.requests",
        # infnotebookはpackagesに含めていないので、excludes不要
    ],
    
    # 含めるファイル
    "include_files": include_files,
    
    # MSVCランタイムを含める
    "include_msvcr": True,
    
    # zip圧縮の設定
    # zip圧縮を完全に無効化
    # infnotebookはinclude_filesで直接コピーされるため、zip設定は不要
    "zip_include_packages": [],  # 全て展開
    "zip_exclude_packages": ["obsws_python"],
    
    # 最適化レベル（2が最大）
    "optimize": 2,
    
    # ビルドディレクトリ名
    "build_exe": "siren6_helper",
}

# ベースの設定
base = None
if sys.platform == "win32":
    # Windowsの場合、コンソールを非表示にする
    base = "Win32GUI"
elif sys.platform == "darwin":
    # macOSの場合
    base = None

# 実行ファイルの設定
executables = [
    Executable(
        script="siren6_helper.pyw",
        base=base,
        target_name="siren6_helper.exe" if sys.platform == "win32" else "siren6Helper",
        icon='src/icon.ico',  # アイコンファイルがあれば指定: "resources/icon.ico"
        shortcut_name="siren6_helper",
        shortcut_dir="DesktopFolder",
    ),
    # デバッグ時だけコメントを外す（コンソール付きexe）
    # Executable(
    #     script="siren6_helper.pyw",
    #     base=None,
    #     target_name="siren6_helper_debug.exe" if sys.platform == "win32" else "siren6HelperDebug",
    #     icon='src/icon.ico',
    # ),
]

# セットアップ
setup(
    name="Siren6Helper",
    version=Path("version.txt").read_text(encoding="utf-8").strip(),
    description="OBS連携によるシレン6支援アプリケーション",
    options={
        "build_exe": build_exe_options,
    },
    executables=executables,
)
