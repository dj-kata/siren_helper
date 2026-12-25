import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts import package_windows as package, release
from src import app_version, update


class Versions(unittest.TestCase):
    def test_inputs(self):
        self.assertEqual(app_version.validate("2.10.0"), "2.10.0")
        for invalid in ("", "01.0.1", "2.0", "v2.0.0", "2.0.0\n", "2.0.0;exit", "65536.1.1"):
            with self.assertRaises(ValueError):
                app_version.validate(invalid)

    def test_frozen_and_source(self):
        self.assertEqual(app_version.current(), app_version.DEV)
        with tempfile.TemporaryDirectory() as d, patch.object(sys, "frozen", True, create=True), \
                patch.object(sys, "executable", str(Path(d) / "app.exe")):
            self.assertEqual(app_version.current(), app_version.DEV)
            (Path(d) / "version.txt").write_text("2.10.0")
            self.assertEqual(app_version.current(), "2.10.0")

    @patch("src.update._write_update_trace")
    def test_updater(self, trace):
        releases = [{"tag_name": "siren5_9.0.0"}, {"tag_name": "siren6_invalid"},
                    {"tag_name": "siren6_3.0.0", "prerelease": True},
                    {"tag_name": "siren6_2.10.0",
                     "assets": [{"name": "siren6_helper.zip", "url": "asset"}]}]
        with patch.object(update, "_fetch_json", return_value=releases):
            self.assertEqual(update.check_for_qt_updates("2.9.9").asset_url, "asset")
            self.assertIsNone(update.check_for_qt_updates("2.10.0"))


class Distribution(unittest.TestCase):
    def test_source_selection(self):
        paths = ["data/config.json", "data/user.jpg", "src/.env", "template/saved.json",
                 "data/6_items.json", "data/6_dungeons/sample.json"]
        with patch.object(package.subprocess, "check_output", return_value="\0".join(paths).encode()):
            self.assertEqual(package.inputs(), set(paths[-2:]))

    def test_archive(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "test.zip"
            for extra in ("", ".env", "config.json", "log/app.log", "captures/a.png",
                          ".venv-win/python.exe", "../escape", "credentials.py"):
                with zipfile.ZipFile(path, "w") as z:
                    for name in package.REQUIRED | ({extra} if extra else set()):
                        z.writestr(package.APP + "/" + name, "2.6.0")
                if extra:
                    with self.assertRaises(ValueError):
                        package.verify(path, "2.6.0", set())
                else:
                    package.verify(path, "2.6.0", set())
                    with self.assertRaises(ValueError):
                        package.verify(path, "2.6.1", set())
                    with self.assertRaises(ValueError):
                        package.verify(path, "2.6.0", {"data/missing.json"})
            path.write_bytes(b"broken")
            with self.assertRaises(zipfile.BadZipFile):
                package.verify(path, "2.6.0", set())


class Publication(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(temp.name)
        Path("artifact").mkdir()
        Path("artifact/siren6_helper.zip").write_bytes(b"zip")
        digest = hashlib.sha256(b"zip").hexdigest()
        checksum = f"{digest}  siren6_helper.zip\n"
        Path("artifact/siren6_helper.zip.sha256").write_bytes(checksum.encode())
        self.env = dict(VERSION="2.6.0", MODE="publish", GITHUB_SHA="abc",
                        GITHUB_REF="refs/heads/main", TITLE="", PRERELEASE="false")
        self.api = self.enterContext(patch.object(release, "api"))
        self.api.side_effect = [[], [], dict(id=1, draft=True, target_commitish="abc",
            tag_name="siren6_2.6.0", upload_url="mock", html_url="mock"),
            {"object": {"sha": "abc"}}, {}]
        self.upload = self.enterContext(patch.object(release.subprocess, "check_output"))
        self.upload.side_effect = [json.dumps(dict(state="uploaded", size=n, digest="sha256:" + digest))
                                   for n in (3, len(checksum))]

    def test_publish(self):
        release.release(self.env)
        calls = self.api.call_args_list
        self.assertEqual(calls[2].args[1]["name"], "シレン6版v2.6.0")
        self.assertEqual(calls[3].args, ("git/refs", {"ref": "refs/tags/siren6_2.6.0", "sha": "abc"}))
        self.api.assert_called_with("releases/1", {"draft": False})

    def test_draft(self):
        release.release(dict(self.env, MODE="draft", TITLE="補足", PRERELEASE="true"))
        self.assertEqual(self.api.call_count, 3)
        self.assertEqual(self.upload.call_count, 2)
        self.assertTrue(self.api.call_args.args[1]["prerelease"])

    def test_collision(self):
        for responses in ([[{"tag_name": "siren6_2.6.0"}]], [[], [{"ref": "refs/tags/siren6_2.6.0"}]]):
            self.api.side_effect = responses
            with self.assertRaises(ValueError):
                release.release(self.env)
            self.upload.assert_not_called()

    def test_wrong_target(self):
        self.api.side_effect = [[], [], {"draft": True, "target_commitish": "other"}]
        with self.assertRaises(ValueError):
            release.release(self.env)
        self.upload.assert_not_called()

    def test_failed_upload(self):
        self.upload.side_effect = RuntimeError
        with self.assertRaises(RuntimeError):
            release.release(self.env)
        self.assertEqual(self.api.call_count, 3)

    def test_guard(self):
        with self.assertRaises(ValueError):
            release.release(dict(self.env, GITHUB_REF="refs/heads/other"))
        Path("artifact/siren6_helper.zip").write_bytes(b"bad")
        with self.assertRaises(ValueError):
            release.release(self.env)
        self.api.assert_not_called()
