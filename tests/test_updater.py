"""Offline tests for GitHub release checks and update staging."""

from io import BytesIO
from pathlib import Path
from threading import Event
from urllib.error import HTTPError, URLError
from unittest.mock import patch
import json
import os
import tempfile
import unittest

from iwtoolkit import online, updater


def _response(data, **headers):
    response = BytesIO(data)
    response.headers = headers
    return response


def _asset(name, size=100):
    return {"name": name, "browser_download_url": f"https://github.invalid/releases/{name}", "size": size}


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"IWTOOLKIT_GITHUB_REPO": ""}))
        self.http = self.enterContext(patch.object(online, "urlopen", side_effect=AssertionError("Unmocked HTTP")))

    def respond(self, payload):
        self.http.side_effect = None
        self.http.return_value = _response(json.dumps(payload).encode())

    def test_normalize_repo_and_configuration_priority(self):
        for candidate in (" owner/repo ", "https://github.com/owner/repo", "https://github.com/owner/repo.git/"):
            self.assertEqual(updater.normalize_repo(candidate), "owner/repo")
        for candidate in (None, "", "owner", "https://example.com/owner/repo", "https://github.com@evil.test/o/r",
                          "https://github.com/o/r/releases", "x/..", "owner/a b", "https://github.com/o/r?foo=1"):
            self.assertEqual(updater.normalize_repo(candidate), "")
        with patch.object(updater, "GITHUB_REPO", "default/toolkit"):
            self.assertEqual(updater.resolve_repo(), "default/toolkit")
            with patch.dict(os.environ, {"IWTOOLKIT_GITHUB_REPO": "https://github.com/env/toolkit.git"}):
                self.assertEqual(updater.resolve_repo(), "env/toolkit")
                self.assertEqual(updater.resolve_repo("bad"), "env/toolkit")
                self.assertEqual(updater.resolve_repo("explicit/toolkit"), "explicit/toolkit")

    def test_version_tuple_and_stability_ordering(self):
        for version, expected in (
            ("Beta 0.9", (0, 0, 9, 0)), ("v0.9.1-beta", (0, 0, 9, 1)), ("v1.0.0", (1, 1, 0, 0)),
            ("v2.0-dev", (0, 2, 0, 0)), ("1.3.4-rc.1", (0, 1, 3, 4)),
            ("1.0-alpha", (0, 1, 0, 0)), ("v2.0-pre1", (0, 2, 0, 0)),
        ):
            with self.subTest(version=version):
                self.assertEqual(updater.parse_version(version), expected)
        self.assertTrue(updater.is_newer_version("v0.9.1-beta", "Beta 0.9"))
        self.assertTrue(updater.is_newer_version("v1.0", "v2.0.0-rc"))
        self.assertTrue(updater.is_newer_version("1.0", "0.0.0-dev"))
        for latest, current in (("1.0", "1.0.0"), ("2.0-beta", "1.0"), ("", "1.0"),
                                ("1.0", ""), ("1.0", "unknown"), ("unknown", "0.0.0-dev")):
            self.assertFalse(updater.is_newer_version(latest, current))

    def test_missing_repo_never_makes_http_request(self):
        self.assertEqual(updater.resolve_repo(), "applerzy/iwanna-toolkit")
        with patch.object(updater, "GITHUB_REPO", ""):
            self.assertEqual(updater.check_for_updates("Beta 0.9"),
                             updater.UpdateCheckResult("not_configured", "Beta 0.9"))
        self.http.assert_not_called()

    def test_check_release_prefers_windows_exe_and_returns_metadata(self):
        self.respond({
            "tag_name": "v1.0.0", "name": "First release", "body": "Release notes",
            "html_url": "https://github.com/owner/repo/releases/tag/v1.0.0",
            "assets": [_asset("tool-linux.zip"), _asset("tool.exe"), _asset("tool-win.zip"),
                       _asset("tool-windows-x64.exe", 1234)],
        })
        result = updater.check_for_updates("Beta 0.9", repo="owner/repo", timeout=6)
        self.assertEqual(result, updater.UpdateCheckResult(
            "update_available", "Beta 0.9", "v1.0.0", "First release", "Release notes",
            "https://github.com/owner/repo/releases/tag/v1.0.0", "tool-windows-x64.exe",
            "https://github.invalid/releases/tool-windows-x64.exe", 1234, "owner/repo",
        ))
        request = self.http.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.github.com/repos/owner/repo/releases/latest")
        self.assertEqual(request.get_header("Accept"), "application/vnd.github+json")
        self.assertEqual(request.get_header("User-agent"), "i-wanna-toolkit")
        self.assertEqual(self.http.call_args.kwargs, {"timeout": 6})

    def test_check_release_zip_fallback_and_up_to_date(self):
        self.respond({"tag_name": "v1.0", "assets": [_asset("tool-linux.exe"), _asset("tool-windows.zip")]})
        result = updater.check_for_updates("v1.0.0", repo="owner/repo")
        self.assertEqual((result.status, result.asset_name), ("up_to_date", "tool-windows.zip"))
        self.respond({"tag_name": "1.1"})
        result = updater.check_for_updates("1.0", repo="owner/repo")
        self.assertEqual((result.status, result.asset_name), ("update_available", ""))

    def test_check_release_reports_http_and_invalid_payload_errors(self):
        self.http.side_effect = HTTPError("https://github.invalid", 404, "Not Found", None, None)
        result = updater.check_for_updates("1.0", repo="owner/repo")
        self.assertEqual((result.status, result.repo), ("error", "owner/repo"))
        self.assertIn("404", result.error)
        self.http.side_effect = URLError("offline")
        self.assertIn("offline", updater.check_for_updates("1.0", repo="owner/repo").error)
        for payload in ([], {}, {"tag_name": "1.2", "assets": [0]}):
            self.respond(payload)
            self.assertEqual(updater.check_for_updates("1.0", repo="owner/repo").status, "error")


class AssetAndScriptTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.http = self.enterContext(patch.object(online, "urlopen", side_effect=AssertionError("Unmocked HTTP")))
        self.url = "https://github.invalid/releases/tool%20kit.exe?token=123"

    def respond(self, data, **headers):
        self.http.side_effect = None
        self.http.return_value = _response(data, **headers)

    def test_asset_download_streams_progress_and_publishes_atomically(self):
        payload = b"MZ" * (online._CHUNK + 1)
        final = self.root / "tool kit.exe"
        final.write_bytes(b"previous")
        self.respond(payload, **{"Content-Length": str(len(payload))})
        progress = []

        def on_progress(received, total, speed):
            self.assertEqual(final.read_bytes(), b"previous")
            progress.append((received, total, speed))

        result = updater.download_update_asset(self.url, self.root, progress_cb=on_progress, timeout=4)
        self.assertEqual(result, final)
        self.assertEqual(result.read_bytes(), payload)
        self.assertEqual([entry[0] for entry in progress], [online._CHUNK, online._CHUNK * 2, len(payload)])
        self.assertTrue(all(total == len(payload) and speed > 0 for _, total, speed in progress))
        self.assertEqual(list(self.root.iterdir()), [final])
        self.assertEqual(self.http.call_args.kwargs, {"timeout": 4})

    def test_asset_cancel_empty_response_and_invalid_filename(self):
        cancelled = Event()
        cancelled.set()
        with self.assertRaises(updater.DownloadCancelled):
            updater.download_update_asset(self.url, self.root, cancel_event=cancelled)
        with self.assertRaises(updater.OnlineError):
            updater.download_update_asset(self.url, self.root, filename="..\\escape.exe")
        self.http.assert_not_called()
        cancelled.clear()
        self.respond(b"partial")
        with self.assertRaises(updater.DownloadCancelled):
            updater.download_update_asset(self.url, self.root, cancel_event=cancelled,
                                          progress_cb=lambda *args: cancelled.set())
        self.respond(b"")
        with self.assertRaisesRegex(updater.OnlineError, "empty"):
            updater.download_update_asset(self.url, self.root)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_content_disposition_falls_back_to_url_when_filename_is_unsafe(self):
        self.respond(b"payload", **{"Content-Disposition": 'attachment; filename="NUL.exe"'})
        path = updater.download_update_asset(self.url, self.root)
        self.assertEqual(path.name, "tool kit.exe")

    def test_safe_cmd_generation_does_not_change_or_run_executables(self):
        current = self.root / "工具 & %PATH%!.exe"
        downloaded = self.root / "new (v2).exe"
        script = self.root / "update.cmd"
        current.write_bytes(b"old")
        downloaded.write_bytes(b"new")
        self.assertEqual(updater.prepare_self_update_script(current, downloaded, script, pid=1234), script)
        content = script.read_bytes()
        self.assertTrue(content.startswith(b"@echo off\r\n"))
        self.assertNotIn(b"\n", content.replace(b"\r\n", b""))
        command = content.decode("utf-8")
        self.assertIn("DisableDelayedExpansion", command)
        self.assertIn("Get-Process -Id 1234", command)
        self.assertIn('Wait-Process -InputObject $process -ErrorAction Stop }; exit 0" || goto failed', command)
        self.assertIn('工具 & %%PATH%%!.exe"', command)
        self.assertIn('工具 & %%PATH%%!.exe.bak"', command)
        self.assertIn('move /y "%staged%" "%target%" >nul || goto restore', command)
        self.assertIn('copy /b /y "%backup%" "%target%"', command)
        self.assertIn('start "" /d ', command)
        self.assertIn('del /f /q "%~f0"', command)
        self.assertEqual((current.read_bytes(), downloaded.read_bytes()), (b"old", b"new"))
        self.assertEqual(set(self.root.iterdir()), {current, downloaded, script})

    def test_cmd_default_pid_and_rejects_file_collisions(self):
        current = self.root / "tool.exe"
        downloaded = self.root / "other.exe"
        script = self.root / "update.cmd"
        with patch.object(updater.os, "getpid", return_value=4321):
            updater.prepare_self_update_script(current, downloaded, script)
        self.assertIn("Get-Process -Id 4321", script.read_text(encoding="utf-8"))
        for args in ((current, current, script), (current, downloaded, downloaded),
                     (current, current.with_suffix(".exe.bak"), script)):
            with self.assertRaises(ValueError):
                updater.prepare_self_update_script(*args)
        with self.assertRaises(ValueError):
            updater.prepare_self_update_script(current, downloaded, script, pid=0)


if __name__ == "__main__":
    unittest.main()
