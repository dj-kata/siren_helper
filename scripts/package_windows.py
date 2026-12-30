"""Build in isolation and promote only an extracted, smoke-tested archive."""
import argparse
import hashlib
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.app_version import DEV, validate

APP = "siren6_helper"
REQUIRED = {
    APP + ".exe", "version.txt", "qt.conf", "icon.ico", "src/icon.ico",
    "data/6_define.json", "data/6_items.json", "data/monster_icon_filenames.json",
    "data/6_dungeons/batsu_sakyu.json", "data/icons/monster_001.jpg",
    "data/category/kusa_det.png", "data/sound/Warning-Siren04-02(Low-Long).mp3",
    "template/overlay.html", "template/vertical_overlay.html",
    "template/shop_price_candidates.html", "template/monster_icons.html",
    "template/browser_viewer.html", "lib/PySide6/plugins/platforms/qwindows.dll",
    "lib/PySide6/Qt6Core.dll", "lib/SpoutGL/Spout.dll",
    "lib/onnxocr/models/ppocrv4/det/det.onnx",
    "lib/onnxocr/models/ppocrv4/rec/rec.onnx",
}


def inputs():
    # Never glob the working tree for user files.
    files = subprocess.check_output(
        ["git", "ls-files", "-z", "--", "data", "template", "src",
         "setup.py", APP + ".pyw", "icon.ico", "qt.conf"], cwd=ROOT
    ).decode().rstrip("\0").split("\0")
    patterns = ("src/*.py", "template/*.html", "data/6_dungeons/*.json",
                "data/category/*.png", "data/digits/*.png", "data/icons/monster_*.jpg", "data/icons/monster_*.png")
    selected = set()
    for name in files:
        path = PurePosixPath(name)
        if (name in REQUIRED or name in ("setup.py", APP + ".pyw")
                or any(path.match(pattern) for pattern in patterns)):
            if (ROOT / name).is_symlink():
                raise ValueError(f"Unexpected symlink: {name}")
            selected.add(name)
    return selected


def verify(archive, version, resources):
    with zipfile.ZipFile(archive) as z:
        files = set()
        for entry in z.infolist():
            path = PurePosixPath(entry.filename.lower())
            if (not entry.filename.startswith(APP + "/") or ".." in path.parts
                    or "\\" in entry.filename or ":" in entry.filename
                    or any(p.startswith((".env", ".venv", ".git")) for p in path.parts)
                    or {"captures", "log", "logs", ".built", ".prepared",
                        "credentials.py", "credentials.pyc"} & set(path.parts)
                    or path.suffix == ".log"
                    or (path.suffix == ".json" and path.parts[1] != "lib"
                        and entry.filename.split("/", 1)[1] not in (resources | REQUIRED))):
                raise ValueError(entry.filename)
            if entry.file_size:
                files.add(entry.filename.split("/", 1)[1])
        missing = (REQUIRED | resources) - files
        if missing or z.testzip() or z.read(APP + "/version.txt").decode().strip() != version:
            raise ValueError(f"Invalid distribution, missing={missing}")


def build(version):
    if sys.platform != "win32" or sys.maxsize <= 2**32:
        raise RuntimeError("Windows x64 required")
    with tempfile.TemporaryDirectory(dir=ROOT) as temp:
        stage = Path(temp)
        sources = inputs()
        for name in sources:
            dest = stage / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, dest)
        (stage / "version.txt").write_text(version + "\n", encoding="utf-8")
        subprocess.run([sys.executable, "setup.py", "build_exe"], cwd=stage, check=True)
        for dll in (stage / APP / "lib/PySide6").glob("Qt6WebEngine*.dll"):
            dll.unlink()
        archive = Path(shutil.make_archive(str(stage / APP), "zip", stage, APP))
        verify(archive, version, {f for f in sources if f.startswith(("data/", "template/"))})
        extracted = stage / "展開 test"
        shutil.unpack_archive(archive, extracted)
        exe = extracted / APP / (APP + ".exe")
        parts = subprocess.check_output([
            "powershell.exe", "-NoProfile", "-Command",
            "$v=(Get-Item -LiteralPath './siren6_helper.exe').VersionInfo; "
            "$v.FileMajorPart,$v.FileMinorPart,$v.FileBuildPart,$v.FilePrivatePart -join '.'"
        ], cwd=exe.parent, text=True).strip()
        if parts != version.split(".dev")[0] + ".0":
            raise ValueError(f"Unexpected PE version {parts}")
        subprocess.run([exe, "--self-test", version], cwd=extracted, check=True, timeout=90)
        with archive.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        archive.replace(ROOT / archive.name)
        (ROOT / (archive.name + ".sha256")).write_text(
            f"{digest}  {archive.name}\n", encoding="ascii", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", type=validate)
    build(parser.parse_args().version or DEV)
