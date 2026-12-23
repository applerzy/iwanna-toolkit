"""Regression tests for local detection and safe publication."""

import os
from pathlib import Path
import stat
import struct
import unittest
from unittest.mock import patch

from iwtoolkit.detector import LINK_HEADER, detect, find_data_win
from iwtoolkit.gm8.opengmk import diagnose_runner_log
from iwtoolkit.models import FormatError, GameSource, copy_game_files, pack, replace_file, workspace_temp
from iwtoolkit.web.server import ProjectCache, ProjectEntry, browse


def win_form():
    gen = b"\0\x0e" + bytes(58)
    payload = b"GEN8" + pack(len(gen)) + gen + b"CODE" + pack(4, 1)
    return b"FORM" + pack(len(payload)) + payload


def relative_link(target):
    encoded = target.encode("utf-16le")
    header = (LINK_HEADER + pack(0x88)).ljust(76, b"\0")
    return header + struct.pack("<H", len(encoded) // 2) + encoded


def local_link(target):
    base = target.encode("utf-16le") + b"\0\0"
    suffix = b"\0\0"
    info = pack(36 + len(base) + len(suffix), 36, 1, 0, 0, 0, 0, 36, 36 + len(base))
    return (LINK_HEADER + pack(2)).ljust(76, b"\0") + info + base + suffix


def executable(overlay):
    data = bytearray(144)
    data[:2] = b"MZ"
    data[60:64] = pack(64)
    data[64:72] = b"PE\0\0\0\0\1\0"
    data[88:96] = b".text\0\0\0"
    data[96:112] = pack(16, 4096, 16, 128)
    return bytes(data) + overlay


class Beta02HardeningTests(unittest.TestCase):
    def test_gm7_requires_runner_marker_and_matching_game_header(self):
        marker = rb"Game Maker\Version 7\Preferences"
        runner = bytearray(executable(b""))
        runner[8:8 + len(marker)] = marker
        with workspace_temp() as tmp:
            game = Path(tmp) / "old.exe"
            game.write_bytes(runner + bytes(48) + pack(1234321, 700, 0, 702))
            source = detect(game)
            self.assertEqual(source.engine, "gm7")
            self.assertIn("Game Maker 7.0", ProjectEntry(source).status())
            self.assertNotIn("非 GameMaker", ProjectEntry(source).status())
            game.write_bytes(runner + pack(1234321, 600))
            self.assertEqual(detect(game).engine, "unknown")
            game.write_bytes(executable(pack(1234321, 700)))
            self.assertEqual(detect(game).engine, "unknown")

    def test_game_win_requires_form_and_beats_invalid_data_win(self):
        with workspace_temp() as tmp:
            base = Path(tmp)
            (base / "data.win").write_bytes(b"FORM\0\0\0\0")
            game = base / "Game.win"
            game.write_bytes(win_form())
            self.assertEqual(find_data_win(base), game)
            self.assertEqual(detect(base).path, game)
            self.assertIn("Game.win", {row["name"] for row in browse(base)["games"]})

    def test_shortcuts_resolve_unicode_and_reject_remote_or_cycles(self):
        with workspace_temp() as tmp:
            base = Path(tmp)
            target = base / "游戏.win"
            target.write_bytes(win_form())
            alias = base / "启动.lnk"
            alias.write_bytes(relative_link(r".\游戏.win"))
            self.assertEqual(detect(alias).path, target)
            if os.name == "nt":
                alias.write_bytes(local_link(str(target)))
                self.assertEqual(detect(alias).path, target)
            for bad in (r"\\example.invalid\share\game.exe", r"D:game.exe", alias.name):
                alias.write_bytes(relative_link(bad))
                with self.subTest(bad=bad), self.assertRaises(FormatError):
                    detect(alias)
            alias.write_bytes(relative_link(target.name)[:-1])
            with self.assertRaises(FormatError):
                detect(alias)

    def test_shortcut_retargeting_does_not_reuse_cached_alias(self):
        with workspace_temp() as tmp:
            base = Path(tmp)
            cache = ProjectCache()
            a, b = base / "one.exe", base / "two.exe"
            for path in (a, b):
                path.write_bytes(b"unrecognised")
            alias = base / "shortcut.lnk"
            alias.write_bytes(relative_link(a.name))
            self.assertEqual(cache.get(alias).source.path, a)
            alias.write_bytes(relative_link(b.name))
            self.assertEqual(cache.get(alias).source.path, b)

    def test_installers_get_actionable_status(self):
        with workspace_temp() as tmp:
            path = Path(tmp) / "download.exe"
            for marker in (b"Inno Setup Setup Data", b"\xef\xbe\xad\xdeNullsoftInst", b"7z\xbc\xaf\x27\x1c"):
                with self.subTest(marker=marker):
                    path.write_bytes(executable(marker))
                    self.assertEqual(ProjectEntry(detect(path)).status(),
                                     "检测到安装程序，请先运行安装后再选择安装目录中的游戏主程序。")
            path.write_bytes(executable(b"arbitrary program"))
            self.assertFalse(detect(path).installer)

    def test_auxiliary_executables_are_ranked_below_games(self):
        with workspace_temp() as tmp:
            base = Path(tmp) / "game-client"
            base.mkdir()
            helper, game = base / "game-client.exe", base / "launch.exe"
            helper.write_bytes(executable(b"\0" * 100))
            game.write_bytes(executable(b""))
            with patch("iwtoolkit.detector.inspect_file", side_effect=lambda p: GameSource(p, "gm80")):
                self.assertEqual(detect(base).path, game)

    def test_failed_rename_aside_restores_original(self):
        with workspace_temp() as tmp:
            path = Path(tmp) / "game.exe"
            path.write_bytes(b"original")
            with patch.object(Path, "replace", side_effect=PermissionError("file in use")), \
                    patch("iwtoolkit.models.time.sleep"):
                with self.assertRaises(FormatError):
                    replace_file(path, b"replacement")
            self.assertEqual(path.read_bytes(), b"original")
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_copy_and_replace_clear_destination_read_only(self):
        with workspace_temp() as tmp:
            root = Path(tmp)
            source, output = root / "source", root / "output"
            source.mkdir()
            original = source / "data.win"
            original.write_bytes(b"original")
            original.chmod(stat.S_IREAD)
            try:
                copy_game_files(source, output)
                copied = output / original.name
                self.assertTrue(copied.stat().st_mode & stat.S_IWRITE)
                copied.chmod(stat.S_IREAD)
                replace_file(copied, b"new")
                self.assertEqual(copied.read_bytes(), b"new")
                self.assertFalse(original.stat().st_mode & stat.S_IWRITE)
            finally:
                original.chmod(stat.S_IREAD | stat.S_IWRITE)

    def test_compatibility_log_deduplicates_missing_apis(self):
        with workspace_temp() as tmp:
            log = Path(tmp) / "runner.log"
            log.write_text("[GML_COMPAT] api=mp_grid_path reason=unavailable\n" * 2
                           + "[GML_COMPAT] api=ds_queue_read reason=unavailable\n[GAME_END]\n",
                           encoding="utf-8")
            diagnosis = diagnose_runner_log(log, 0)
            self.assertEqual(diagnosis.count("mp_grid_path"), 1)
            self.assertIn("ds_queue_read", diagnosis)
            self.assertIn("游戏主动结束了运行", diagnosis)

