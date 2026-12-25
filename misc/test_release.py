import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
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
        with patch.object(update, "_fetch_release_page", return_value=(releases, False)):
            self.assertEqual(update.check_for_qt_updates("2.9.9").asset_url, "asset")
            self.assertIsNone(update.check_for_qt_updates("2.10.0"))


class StableReleases(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(update, "_write_update_trace"))
        self.open = self.enterContext(patch.object(update.urllib.request, "urlopen"))

    @staticmethod
    def item(tag, **fields):
        return {"tag_name": tag, "assets": [{"name": "siren6_helper.zip", "url": tag}], **fields}

    @staticmethod
    def page(items, link=""):
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = json.dumps(items).encode()
        response.headers = {"Link": link}
        return response

    def test_out_of_order(self):
        self.open.return_value = self.page([self.item("siren6_2.5.3"), self.item("siren6_2.6.0")])
        self.assertEqual(update.check_for_qt_updates("2.5.3").version, "siren6_2.6.0")
        self.open.assert_called_once()

    def test_numeric_order(self):
        self.open.return_value = self.page([self.item("siren6_2.9.9"), self.item("siren6_2.10.0")])
        self.assertEqual(update.check_for_qt_updates("2.0.0").version, "siren6_2.10.0")

    def test_exclusions(self):
        for invalid in [self.item("siren6_3.0.0", prerelease=True), self.item("siren6_3.0.0", draft=True),
                        self.item("siren5_9.0.0"), self.item("siren6_broken"), self.item("siren6_9.0.0rc1"),
                        self.item("siren6_9"), {"name": "siren6_9.0.0"}]:
            with self.subTest(invalid=invalid):
                self.open.return_value = self.page([invalid, self.item("siren6_2.6.0")])
                self.assertEqual(update.check_for_qt_updates("2.5.3").version, "siren6_2.6.0")

    def test_legacy_tags(self):
        for tag in ("siren6-v2.6.0", "siren6.v.2.6.0", "siren6_2.6.0"):
            self.open.return_value = self.page([self.item(tag)])
            self.assertEqual(update.check_for_qt_updates("2.5.3").version, tag)

    def test_pagination(self):
        self.open.side_effect = [
            self.page([self.item("siren6_2.6.0")], '<https://api.github.com/x?page=2>; rel="next"'),
            self.page([self.item("siren6_2.10.0")], '<https://api.github.com/x?page=1>; rel="prev"')]
        self.assertEqual(update.check_for_qt_updates("2.5.3").version, "siren6_2.10.0")
        self.assertEqual(self.open.call_count, 2)
        self.assertIn("per_page=100&page=2", self.open.call_args.args[0].full_url)

    def test_no_fallback_when_latest_lacks_zip(self):
        self.open.return_value = self.page([self.item("siren6_2.6.0"), self.item("siren6_2.7.0", assets=[])])
        self.assertIsNone(update.check_for_qt_updates("2.5.3"))

    def test_no_update(self):
        for items in ([], [self.item("siren5_3.0.0")], [self.item("siren6_2.5.3")]):
            self.open.return_value = self.page(items)
            self.assertIsNone(update.check_for_qt_updates("2.5.3"))

    def test_network_error_discards_partial_result(self):
        self.open.side_effect = [
            self.page([self.item("siren6_2.6.0")], '<https://api.github.com/x?page=2>; rel="next"'),
            TimeoutError()]
        with self.assertRaises(TimeoutError):
            update.check_for_qt_updates("2.5.3")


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
        self.draft = dict(id=1, draft=True, target_commitish="abc",
            tag_name="siren6_2.6.0", upload_url="mock", html_url="mock")
        self.api.side_effect = [[], [], self.draft, {"object": {"sha": "abc"}}, {}]
        self.upload = self.enterContext(patch.object(release.subprocess, "check_output"))
        self.contents = (b"zip", checksum.encode())
        self.assets = [dict(state="uploaded", size=len(data),
                            digest="sha256:" + hashlib.sha256(data).hexdigest())
                       for data in self.contents]
        self.upload.side_effect = [json.dumps(asset) for asset in self.assets]

    def test_bad_asset_metadata(self):
        for index, content in enumerate(self.contents):
            same_size = b"X" + content[1:]
            wrong = "sha256:" + hashlib.sha256(same_size).hexdigest()
            for field, value in (("state", "new"), ("size", 0), ("digest", wrong), ("digest", None)):
                with self.subTest(index=index, field=field, value=value):
                    assets = [a.copy() for a in self.assets]
                    if value is None:
                        del assets[index][field]
                    else:
                        assets[index][field] = value
                    self.upload.side_effect = [json.dumps(a) for a in assets]
                    self.api.reset_mock()
                    self.api.side_effect = [[], [], self.draft, {"object": {"sha": "abc"}}, {}]
                    with self.assertRaises(ValueError):
                        release.release(self.env)
                    self.assertEqual(self.api.call_count, 3)

    def test_second_upload_failed(self):
        self.upload.side_effect = [json.dumps(self.assets[0]), RuntimeError()]
        with self.assertRaises(RuntimeError):
            release.release(self.env)
        self.assertEqual(self.api.call_count, 3)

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
