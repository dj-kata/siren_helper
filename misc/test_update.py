"""Run: UV_PROJECT_ENVIRONMENT=.venv-linux uv run --no-sync python -B -m unittest misc.test_update"""

import ast
import os
from pathlib import Path
import shlex
import sys
import tempfile
import unittest
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1] / "src/update.py"
tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
function_names = {"_write_qt_update_script", "_powershell_literal"}
functions = [
    node
    for node in tree.body
    if isinstance(node, ast.FunctionDef) and node.name in function_names
]
namespace = dict(os=os, sys=sys, Path=Path, shlex=shlex)
exec(
    compile(ast.Module(body=functions, type_ignores=[]), str(SOURCE), "exec"),
    namespace,
)
write_update_script = namespace["_write_qt_update_script"]


class UpdateScriptTests(unittest.TestCase):
    def test_windows_script_preserves_unicode_paths_for_windows_powershell(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "日本語の更新テスト"
            source = root / "extract" / "siren6_helper"
            target = root / "アプリケーション" / "siren6_helper"
            executable = target / "siren6_helper.exe"
            source.mkdir(parents=True)

            with patch.object(sys, "platform", "win32"):
                script_path = write_update_script(source, target, executable)

            raw = script_path.read_bytes()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
            script = raw.decode("utf-8-sig")
            self.assertIn(f"$source = '{source}'", script)
            self.assertIn(f"$target = '{target}'", script)
            self.assertIn(f"$exe = '{executable}'", script)


if __name__ == "__main__":
    unittest.main()
