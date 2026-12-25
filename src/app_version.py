"""Release builds supply version.txt next to the executable."""
import re
import sys
from pathlib import Path

DEV = "0.0.0.dev0"


def validate(value):
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}", value):
        raise ValueError("Expected X.Y.Z")
    if max(map(int, value.split("."))) > 65535:
        raise ValueError("Windows version component exceeds 65535")
    return value


def current():
    root = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parents[1])
    try:
        value = (root / "version.txt").read_text(encoding="utf-8").strip()
        return DEV if value == DEV else validate(value.removeprefix("v"))
    except (OSError, ValueError):
        return DEV
