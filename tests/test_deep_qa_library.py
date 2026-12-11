import argparse
from hashlib import sha256
import json
from pathlib import Path
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "work" / "deep_qa"))

import library
import play
import run_deep_qa as qa
from iwtoolkit.heuristics import Matches
from iwtoolkit.models import Action, Event, GameObject, GameSource, Project, Script


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT)))

    def game(self, name, exe=b"game", win=None):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(exe)
        if win is not None:
            path.with_name("data.win").write_bytes(win)
        return path

    def test_numbered_library_is_unchanged(self):
        root = self.root / "new game"
        for name in ("15.4 second", "2.0 first", "--.- unnumbered", "_downloads"):
            (root / name).mkdir(parents=True)
        expected = {"version": 1, "root": str(root), "unnumbered": ["--.- unnumbered"], "entries": [
            {"id": "01", "difficulty": 2.0, "directory": "2.0 first"},
            {"id": "02", "difficulty": 15.4, "directory": "15.4 second"},
        ]}
        self.assertEqual(library.freeze_libraries([root]), expected)
        self.assertEqual(library.freeze(root), expected)
        self.assertEqual(qa.selected_ids("02, 002, 704B"), ["02", "704b"])
        self.assertEqual(qa.selected_ids("1,001, 024b, 1001", 3), ["001", "024b", "1001"])
        with self.assertRaises(argparse.ArgumentTypeError):
            qa.selected_ids("000", 3)

    def test_multiple_roots_categories_and_scattered_executables(self):
        needle, avoidance = self.root / "跳刺", self.root / "耐久"
        self.game("跳刺/loose.exe")
        self.game("跳刺/other.exe")
        self.game("跳刺/rukito-like/keyconfig.exe")
        for n in range(5):
            self.game(f"跳刺/rukito-like/分类/Game {n}/game.exe")
            self.game(f"耐久/合集/Game {n}/game.exe")
        self.game("耐久/合集/launcher.exe")
        self.game("耐久/通关的游戏/Example/game.exe")
        for name in ("_DOWNLOADS", "Output", "IW_SL", "__MACOSX", "ToOl", "new game", "连发器"):
            self.game(f"跳刺/rukito-like/{name}/game.exe")
        manifest = library.freeze_libraries([needle, avoidance], ["tool", "NEW GAME", "连发器"])
        self.assertEqual(manifest["version"], 2)
        self.assertEqual(manifest["roots"], [str(needle), str(avoidance)])
        rows = manifest["entries"]
        self.assertEqual([row["id"] for row in rows], [f"{n:03}" for n in range(1, 10)])
        self.assertEqual([row["directory"] for row in rows], [".", ".", *[
            f"rukito-like/分类/Game {n}" for n in range(5)], "合集", "通关的游戏/Example"])
        self.assertEqual([row["entry_exe"] for row in rows], ["loose.exe", "other.exe"] + [None] * 7)
        self.assertEqual(rows[-1]["source_key"], "耐久/通关的游戏/Example")
        self.assertEqual(library.inventory(needle, "001", entry_exe="loose.exe")["targets"][0]["exe"], "loose.exe")
        self.assertEqual(library.freeze_libraries([needle, avoidance], ["tool", "NEW GAME", "连发器"]), manifest)

    def test_discovery_skips_reparse_points_and_unreadable_subtrees(self):
        root = self.root / "库"
        junction = self.game("库/链接/nested/game.exe").parent.parent
        denied = self.game("库/拒绝/game.exe").parent
        self.game("库/正常/game.exe")
        original_iterdir = Path.iterdir
        original_lstat = Path.lstat

        def lstat(path):
            if path == junction:
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
            return original_lstat(path)

        def iterdir(path):
            if path == denied:
                raise PermissionError("模拟拒绝访问")
            if path == junction:
                self.fail("尝试遍历重解析点")
            return original_iterdir(path)

        with patch.object(Path, "lstat", lstat), patch.object(Path, "iterdir", iterdir):
            manifest = library.freeze_libraries([root])
        self.assertEqual([row["directory"] for row in manifest["entries"]], ["正常"])
        self.assertEqual({row["path"] for row in manifest["skipped_errors"]}, {str(junction), str(denied)})

    def test_inventory_cli_deduplicates_and_resumes(self):
        legacy = self.game("基线/Legacy/legacy.exe", b"old runner", b"old data")
        old_batch = self.root / "历史" / "results_batch1"
        old_batch.mkdir(parents=True)
        old_results = old_batch / "results.jsonl"
        old_line = json.dumps({"id": "02", "path": str(legacy)}) + "\n"
        old_results.write_text(old_line, encoding="utf-8")
        old_manifest = {"version": 1, "root": str(legacy.parent.parent), "entries": [
            {"id": "02", "directory": "Legacy", "inventory": {"targets": [{"id": "02", "exe": legacy.name}]}}]}
        (old_batch / "manifest.json").write_text(json.dumps(old_manifest), encoding="utf-8")

        saved = self.root / "inventory.jsonl"
        saved_reference = {"id": "704", "library": "存档清单", "path": str(self.root / "offline.exe"),
                           "fingerprint": {"exe": {"sha256_16": sha256(b"recorded").hexdigest()[:16], "bytes": 8}}}
        saved.write_text(json.dumps(saved_reference) + "\n", encoding="utf-8")
        first = self.game("新库/A/a.exe", b"shared runner", b"same data")
        self.game("新库/B/b.exe", b"shared runner", b"same data")
        self.game("新库/C/c.exe", b"shared runner", b"different data")
        self.game("耐久库/D/d.exe", b"old runner", b"old data")
        self.game("耐久库/E/e.exe", b"recorded")
        first.with_name("gm82core.dll").write_bytes(b"dll")
        declarations = "\n".join(f"external_define('GM82Core.dll', 'func{n}', 0, 0, 0)" for n in range(45))

        def inspect(path, config):
            with qa.detector.workspace_temp() as temp:
                self.assertEqual(Path(temp).parent, self.root / "out")
            project = Project(GameSource(path), "sample", "", scripts=[Script(0, "link", declarations)])
            info = dict(engine="gm81", bytecode=None, upx=False, yyc=False, protection=None,
                        can_patch=True, status="", external_dlls=["gm82core.dll"] if path == first else [],
                        player_objects=["player"], death_scripts=["kill"], shoot_scripts=[],
                        practice_capabilities={"can_autofire": False}, death_audit=[{}])
            return SimpleNamespace(project=project, form=None), info

        out = self.root / "out"
        args = ["run_deep_qa.py", "--library", str(self.root / "新库"), "--library", str(self.root / "耐久库"),
                "--inventory-only", "--out", str(out), "--workers", "2", "--dedup-against", str(self.root / "历史"),
                "--dedup-against", str(saved)]
        with (patch.object(sys, "argv", args), patch.object(qa, "inspect_entry", side_effect=inspect) as parsed,
              patch.object(qa, "execute", side_effect=AssertionError("静态模式启动了游戏")), patch("builtins.print")):
            self.assertEqual(qa.main(), 0)
            self.assertEqual(parsed.call_count, 5)
        journal = out / "inventory.jsonl"
        rows = qa.ledger(journal, repair=False)
        self.assertEqual(set(rows), {"001", "002", "003", "004", "005"})
        self.assertEqual(rows["001"]["fingerprint"], rows["002"]["fingerprint"])
        self.assertEqual(rows["001"]["fingerprint"]["exe"]["bytes"], len(b"shared runner"))
        self.assertEqual(rows["001"]["fingerprint"]["data.win"]["sha256_16"], sha256(b"same data").hexdigest()[:16])
        self.assertEqual(sum(rows[key]["duplicate_of"] is not None for key in ("001", "002")), 1)
        self.assertIsNone(rows["003"]["duplicate_of"])
        self.assertEqual(rows["004"]["duplicate_of"]["id"], "02")
        self.assertEqual(rows["005"]["duplicate_of"]["source"], "存档清单")
        self.assertTrue(rows["001"]["gm82_hint"])
        self.assertEqual(len(rows["001"]["dll_exports_hint"]["gm82core.dll"]), 40)
        self.assertEqual(rows["001"]["static"]["death_audit"], 1)
        self.assertNotIn("dll_exports_hint", rows["002"])

        summary = qa.json_file(out / "inventory_summary.json")
        self.assertEqual((summary["total_entries"], summary["total_targets"], summary["duplicates"]), (5, 5, 3))
        self.assertEqual(summary["engines"], {"gm81": 5})
        self.assertEqual(summary["gm82_native"]["dlls_top"], [["gm82core.dll", 1]])
        markdown = (out / "inventory_summary.md").read_text(encoding="utf-8")
        for label in ("新库", "耐久库", "ACRV", "YYC", "UPX", "GM8.2", "gm82core.dll", "func0", "静态识别异常"):
            self.assertIn(label, markdown)
        original = journal.read_bytes()
        with journal.open("ab") as stream:
            stream.write(b'{"id":')
        with patch.object(sys, "argv", args + ["--resume", "--only", "001,002"]), patch.object(qa, "inspect_entry") as parsed:
            self.assertEqual(qa.main(), 0)
            parsed.assert_not_called()
        self.assertEqual(journal.read_bytes(), original)
        self.assertEqual(old_results.read_text(encoding="utf-8"), old_line)
        self.assertEqual(list(out.glob("parse-*")), [])


class PlayTests(unittest.TestCase):
    def test_room_verdict_retains_strict_checks(self):
        def frame(x, *, room=3, count=1):
            return dict(room=room, px=x, py=40, room_w=300, room_h=300, player_count=count, player_id=1,
                        instance_count=1, moving_count=0, timeline_pos=-1)

        start, landed = frame(10), frame(110)
        sequences = [([start, landed], False, "pass"), ([start, landed, start], False, "fail"),
                     ([start, frame(10, room=1)], False, "fail"),
                     ([start, frame(10, room=1), landed], False, "fail"),
                     ([start, frame(10, count=0)], False, "fail"), ([start, landed], True, "fail"),
                     ([frame(10, room=1)], False, "fail")]
        for role in qa.ROLE_NAMES:
            for rows, dialog, expected in sequences:
                with self.subTest(role=role, rows=rows, dialog=dialog):
                    run = object.__new__(qa.GameRun)
                    run.register = Mock()
                    process = SimpleNamespace(exit_code=Mock(return_value=None), dialogs=[])
                    session = SimpleNamespace(process=process, audio={}, builtin_audio=[], last=None,
                                              warp=Mock(return_value=[]), log_problems=Mock(return_value=[]))

                    def wait(seconds):
                        session.last = rows[-1]
                        return rows

                    def picture(label, **kwargs):
                        if dialog:
                            process.dialogs.append(["游戏报错"])
                        return {"status": "ok"}

                    session.wait, session.picture = wait, picture
                    session.room = lambda room, cold: play.Session.room(session, room, cold=cold)
                    run.observe_room(role, session, {"name": "game", "index": 3})
                    _, verdict, evidence = run.register.call_args.args
                    self.assertEqual(verdict, expected)
                    if expected == "pass":
                        self.assertEqual(evidence["loss_or_reset"]["jumps_over_64"], 1)

    def test_diagnostics_keeps_the_first_issue_per_launch_mode(self):
        launches = [dict(name="normal", gml_errors=["首条 GML 错误", "后续"], exit_code=12),
                    dict(name="normal_noaudio", runner_error="后续尝试"),
                    dict(name="boss", dialogs=[["错误标题", "错误内容"]], exit_code=9),
                    dict(name="cold", exit_code=7)]
        diagnostics = qa.launch_diagnostics(launches)
        self.assertEqual(diagnostics["launches_with_issues"], [item["name"] for item in launches])
        self.assertEqual(diagnostics["first_error_by_mode"], {
            "normal": {"category": "code_error", "summary": "首条 GML 错误"},
            "boss": {"category": "dialog", "summary": "错误标题 错误内容"},
            "cold": {"category": "crash_exit", "summary": "退出码 7"},
        })
        launch = dict(name="cold_noaudio", first_log_error=("runner_error", "运行器初始化失败"), exit_code=1)
        first = qa.launch_diagnostics([launch])["first_error_by_mode"]
        self.assertEqual(first["cold"], {"category": "runner_error", "summary": "运行器初始化失败"})
        self.assertEqual(first["normal"], {"category": "none", "summary": None})

    def test_key_defaults_and_settling(self):
        player = GameObject(1, "player", events=[Event(3, 0, [Action(code="""
            if (keyboard_check_pressed(global.jump_key)) { vspeed = -9; }
            if (keyboard_check_pressed(ord('X'))) script_execute(4);
        """)])])
        world = GameObject(2, "world", events=[Event(0, 0, [Action(code="global.jump_key = vk_space;")])])
        shoot = Script(4, "scrShoot", "")
        project = Project(GameSource(Path("game.exe"), "gm81"), "game", "", objects=[player, world], scripts=[shoot])
        matches = Matches(player_objects=[player], shoot_scripts=[shoot])
        self.assertEqual(play.jump_input(project, matches), 32)
        self.assertEqual(play.shooting_keys(SimpleNamespace(project=project, matches=matches)), [ord("X"), ord("Z")])

        def frame(y):
            return dict(room=3, player_count=1, px=10, py=y, room_w=100, room_h=100, player_id=1)

        session = SimpleNamespace(last=frame(10), wait=Mock(side_effect=[[frame(11), frame(12), frame(13)],
                                                                          [frame(20)] * 3]))
        self.assertTrue(play.settle(session, {"index": 3, "safes": []}))
        self.assertEqual([call.args[0] for call in session.wait.call_args_list], [.65, .45])


if __name__ == "__main__":
    unittest.main()
