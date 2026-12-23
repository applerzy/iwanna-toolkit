from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from iwtoolkit.cheats import CheatConfig, InputSettings, main_step
from iwtoolkit.gm8 import opengmk
from iwtoolkit.models import FormatError, ROOT


class FullStateTests(unittest.TestCase):
    def test_snapshot_shortcuts_pass_only_changed_bindings_and_shared_shift_keys(self):
        with TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            game = root / "game.exe"
            game.write_bytes(b"source")
            inputs = InputSettings(overrides=(
                ("save", ord("K")), ("load", 0), ("reroll", 256 | ord("U")),
                ("teleport", 256 | ord("K")), ("shield", 256 | ord("D")),
            ))
            with patch.object(opengmk, "runner_path", return_value=game):
                args = opengmk.launch_args(game, root / "copy.exe", root, inputs=inputs, pause_key=0)
            self.assertEqual(args[6:], [
                "--practice-pause-key", "0", "--practice-save-key", "75", "--practice-load-key", "0",
                "--practice-reroll-key", "341", "--practice-shift-keys", "75",
            ])

    def test_native_shift_pair_and_inactive_slot_menu_need_no_extra_gate(self):
        with TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            game = root / "game.exe"
            game.write_bytes(b"source")
            inputs = InputSettings(overrides=(("slot_menu", 256 | 118), ("load", 75), ("reroll", 256 | 75)))
            with patch.object(opengmk, "runner_path", return_value=game):
                args = opengmk.launch_args(game, root / "copy.exe", root, inputs=inputs)
            self.assertEqual(args[8:], ["--practice-load-key", "75", "--practice-reroll-key", "331"])

    def test_pause_key_config_defaults_and_validates(self):
        self.assertEqual(CheatConfig().pause_key, ord("P"))
        for key in (-1, 256, True, "P", None):
            with self.subTest(key=key), self.assertRaises(ValueError):
                CheatConfig(pause_key=key)

    def test_runner_args_bind_snapshot_to_game_and_slot(self):
        with TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            game, runner = root / "game.exe", root / "runner.exe"
            slots = root / "iw_sl"
            slots.mkdir()
            game.write_bytes(b"original")
            runner.touch()
            with patch.object(opengmk, "runner_path", return_value=runner):
                args = opengmk.launch_args(game, root / "patched.exe", slots)
                self.assertEqual(args, [
                    str(runner), str(root / "patched.exe"), "--practice-dir", str(slots),
                    "--practice-game", sha256(b"original").hexdigest(), "--practice-pause-key", "80",
                ])
                for key in (ord("K"), 0):
                    with self.subTest(key=key):
                        config = CheatConfig(pause_key=key)
                        custom = opengmk.launch_args(game, root / "patched.exe", slots, pause_key=config.pause_key)
                        self.assertEqual(custom[-2:], ["--practice-pause-key", str(key)])
                for slot in (0, 51, True):
                    with self.assertRaises(FormatError):
                        opengmk.launch_args(game, root / "patched.exe", slots, slot)
                with self.assertRaises(FormatError):
                    opengmk.launch_args(game, root / "patched.exe", slots, 50)
                (slots / "s50.bin").touch()
                self.assertEqual(
                    opengmk.launch_args(game, root / "patched.exe", slots, 50),
                    [*args, "--practice-slot", "50"],
                )

    def test_non_ascii_patch_paths_keep_full_slots_and_modes_isolated(self):
        from iwtoolkit.qt_app.trainer_window import _live_save_dir, _patch_output
        from iwtoolkit.web import server

        with TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            public = root / "public"
            primary = Path(root.anchor) / "iwanna_patched"
            game = root / "sources" / "game.exe"
            entry = SimpleNamespace(
                source=SimpleNamespace(path=game, engine="gm81"),
                project=SimpleNamespace(name="game"),
            )
            peer = SimpleNamespace(
                source=SimpleNamespace(path=root / "other" / game.name, engine="gm81"),
                project=entry.project,
            )
            mkdir = Path.mkdir

            def deny_drive_root(path, *args, **kwargs):
                if path.is_relative_to(primary):
                    raise PermissionError(path)
                return mkdir(path, *args, **kwargs)

            with (patch.object(server, "OUTPUT", root / "工具" / "output"),
                  patch.dict("os.environ", {"PUBLIC": str(public), "LOCALAPPDATA": str(public)}),
                  patch.object(server, "gettempdir", return_value=str(public)),
                  patch.object(Path, "mkdir", deny_drive_root)):
                full = _patch_output(entry, True)
                native = _patch_output(entry, False)
                self.assertTrue(str(full).isascii())
                self.assertTrue(full.is_relative_to(public))
                self.assertNotEqual(full, native)
                self.assertNotEqual(full, _patch_output(peer, True))
                self.assertEqual(native, server.output_directory({}, entry, "patched", game))
                game.parent.mkdir()
                game.write_bytes(b"original")
                runner = root / "runner.exe"
                runner.touch()
                slots = _live_save_dir(entry, full)
                slots.mkdir()
                (slots / "s50.bin").touch()
                self.assertEqual(_live_save_dir(entry, _patch_output(entry, True)), slots)
                self.assertEqual(_live_save_dir(entry, native), native / "iw_sl")
                with patch.object(opengmk, "runner_path", return_value=runner):
                    args = opengmk.launch_args(game, full / "game_iwmod.exe", slots, 50)
                self.assertEqual(args[2:4], ["--practice-dir", str(slots)])
                self.assertEqual(args[-2:], ["--practice-slot", "50"])

    def test_non_ascii_game_name_uses_ascii_output(self):
        from iwtoolkit.qt_app.trainer_window import _patch_output
        from iwtoolkit.web import server

        with TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            entry = SimpleNamespace(
                source=SimpleNamespace(path=root / "source" / "游戏.exe"),
                project=SimpleNamespace(name="游戏"),
            )
            fallback = root / "public"
            expected = fallback / "iwanna_patched" / "patched" / opengmk.game_directory_name(entry.source.path)
            expected.mkdir(parents=True)
            with (patch.object(server, "OUTPUT", root / "output"),
                  patch.dict("os.environ", {"PUBLIC": str(fallback)})):
                self.assertEqual(_patch_output(entry, False), expected)

    def test_runner_path_supports_pyinstaller_extraction(self):
        bundle = ROOT / "bundle"
        with patch("sys.frozen", True, create=True), patch("sys._MEIPASS", str(bundle), create=True):
            self.assertEqual(opengmk.runner_path(), bundle / "iwtoolkit/gm8/runner/gm8emulator.exe")

    def test_full_game_patch_keeps_ipc_and_leaves_slots_to_engine(self):
        gml = main_step(CheatConfig(full_state=True), 0, "native_save();")
        self.assertIn("cmd.txt", gml)
        self.assertIn("state.txt", gml)
        self.assertIn("global.__iw_cmd_load = 1", gml)
        self.assertNotIn("keyboard_check_pressed(vk_f8)", gml)
        self.assertNotIn("iw_fresh_trial", gml)
        self.assertNotIn("native_save();", gml)

    def test_gm8_selection_defaults_to_available_full_state_runner(self):
        from PySide6.QtWidgets import QApplication
        from iwtoolkit.qt_app.trainer_window import TrainerWindow

        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            runner = root / "runner.exe"
            runner.touch()
            window = TrainerWindow()
            self.addCleanup(window.close)
            meta = {"engine": "gm81", "can_patch": True, "can_export": False,
                    "name": "GM8", "path": str(root)}
            game = SimpleNamespace(source=SimpleNamespace(engine="gm81", path=root / "game.exe"))
            other = SimpleNamespace(source=SimpleNamespace(engine="gm81", path=root / "other.exe"))
            with (patch.object(opengmk, "runner_path", return_value=runner),
                  patch.object(window, "_update_status_line")):
                window._on_loaded(game, meta)
                self.assertTrue(window._full_state())
                window.runner_mode.setCurrentIndex(window.runner_mode.findData(False))
                window._on_loaded(game, meta)
                self.assertFalse(window._full_state())
                window._on_loaded(other, meta)
                self.assertTrue(window._full_state())
                runner.unlink()
                window._on_loaded(game, meta)
                self.assertFalse(window._full_state())
        app.processEvents()

    def test_full_slot_window_uses_binary_as_authoritative_record(self):
        from PySide6.QtWidgets import QApplication
        from iwtoolkit.qt_app.saves_window import SavesWindow

        app = QApplication.instance() or QApplication([])
        window = SavesWindow()
        with TemporaryDirectory(dir=ROOT) as directory:
            slots = Path(directory)
            entry = SimpleNamespace(
                source=SimpleNamespace(path=slots / "game.exe"),
                metadata=lambda: {"name": "GM8", "rooms": [], "timelines": []},
            )
            (slots / "s1.txt").write_text("native\n0\n1\n2\n", encoding="utf-8")
            (slots / "s2.bin").touch()
            window.load_game(entry, slots, full_state=True)
            self.assertEqual(window.lbl_count.text(), "1 / 50")
            requested = []
            window.playSlotRequested.connect(lambda slot, key: requested.append((slot, key)))
            window._on_launch_slot(2, {"room": -1})
            self.assertEqual(requested, [(2, str(entry.source.path))])
            with patch("iwtoolkit.qt_app.saves_window.QMessageBox") as msg_cls:
                dlg = msg_cls.return_value
                btn_del, btn_cancel = object(), object()
                dlg.addButton.side_effect = [btn_del, btn_cancel]
                dlg.clickedButton.return_value = btn_cancel
                window._on_delete_slot(2)
                self.assertEqual(window.lbl_count.text(), "1 / 50")
                dlg.addButton.side_effect = [btn_del, btn_cancel]
                dlg.clickedButton.return_value = btn_del
                window._on_delete_slot(2)
            self.assertEqual(window.lbl_count.text(), "0 / 50")
            self.assertTrue((slots / "s1.txt").exists())
        window.close()
        app.processEvents()

    def test_saves_window_quick_slot_click_highlights_red_and_syncs_trainer(self):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtWidgets import QApplication
        from iwtoolkit.qt_app.saves_window import SavesWindow
        from iwtoolkit.qt_app.trainer_window import TrainerWindow

        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            slots = root / "iw_sl"
            slots.mkdir()
            game_path = root / "game.exe"
            other_path = root / "other.exe"
            entry = SimpleNamespace(
                source=SimpleNamespace(engine="gm81", path=game_path),
                project=SimpleNamespace(name="GM8"),
                metadata=lambda: {"name": "GM8", "rooms": [], "timelines": []},
            )
            other = SimpleNamespace(
                source=SimpleNamespace(engine="gm81", path=other_path),
                project=SimpleNamespace(name="Other"),
                metadata=lambda: {"name": "Other", "rooms": [], "timelines": []},
            )
            meta = {"engine": "gm81", "can_patch": True, "can_export": False,
                    "name": "GM8", "path": str(root)}
            trainer = TrainerWindow()
            self.addCleanup(trainer.close)
            with patch.object(trainer, "_update_status_line"):
                trainer._on_loaded(entry, meta)
            trainer._saves_win = SavesWindow()
            self.addCleanup(trainer._saves_win.close)
            trainer._saves_win.activeSlotChanged.connect(trainer._select_slot_from_saves)
            trainer._saves_win.load_game(entry, slots, full_state=True, active_slot=trainer._live_slot)

            self.assertTrue(trainer._saves_win._cards[1].property("quickSlot"))
            self.assertFalse(trainer._saves_win._cards[5].property("quickSlot"))
            self.assertEqual(trainer._saves_win.btn_quick_slot.text(), "F7/F8: #01")

            card5 = trainer._saves_win._cards[5]
            ev = QMouseEvent(
                QMouseEvent.Type.MouseButtonPress,
                QPointF(10, 10),
                QPointF(10, 10),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            card5.mousePressEvent(ev)
            self.assertFalse(trainer._saves_win._cards[1].property("quickSlot"))
            self.assertTrue(trainer._saves_win._cards[5].property("quickSlot"))
            self.assertEqual(trainer._saves_win.btn_quick_slot.text(), "F7/F8: #05")
            self.assertEqual(trainer._live_slot, 5)
            self.assertEqual(trainer.lbl_live_slot.text(), "SL#5")

            # Launching without a cold-start slot keeps #5 and queues sl_slot command.
            trainer._start_live_capture(12345, slots, str(game_path.resolve()), full_state=trainer._full_state())
            self.assertEqual(trainer._live_slot, 5)
            cmd_text = (slots / "cmd.txt").read_text(encoding="ascii").splitlines()
            self.assertEqual(cmd_text[12], "5")
            self.assertEqual(cmd_text[-1], str(1 << 11))

            # Switching to another game resets quick slot to #1.
            trainer._shot_timer.stop()
            trainer._launched_pid = None
            with patch.object(trainer, "_update_status_line"):
                trainer._on_loaded(other, meta)
            self.assertEqual(trainer._live_slot, 1)
            self.assertEqual(trainer.lbl_live_slot.text(), "SL#1")
            self.assertEqual(trainer._saves_win.btn_quick_slot.text(), "F7/F8: #01")
        app.processEvents()

    def test_shield_hp_refills_only_on_death_or_r_reload_not_room_change(self):
        try:
            from tests.gml_static import Machine
        except ImportError:
            from gml_static import Machine

        step = main_step(CheatConfig(god=True, hp_max=7, full_state=True), 0, game_overs=(99,))
        m = Machine()
        m.instances = {0: dict(id=100100, x=100, y=200, timeline_index=-1)}
        m.run(step)
        self.assertEqual(m.values["global.__iw_hp"], 7)

        # Simulate taking 4 hits -> 3/7 HP remaining
        m.values["global.__iw_hp"] = 3
        m.run(step)
        self.assertEqual(m.values["global.__iw_hp"], 3)

        # Normal room transition (screen edge / boss phase warp) keeps 3/7 HP
        m.values["room"] = 11
        m.values["global.__iw_rm_started"] = 1
        m.run(step)
        self.assertEqual(m.values["global.__iw_hp"], 3)
        m.values["room"] = 10
        m.values["global.__iw_rm_started"] = 1
        m.run(step)
        self.assertEqual(m.values["global.__iw_hp"], 3)

        # Pressing R in a room where R is disabled (no room change, no respawn) does NOT refill HP
        m.pressed = {82}
        m.run(step)
        m.pressed.clear()
        for _ in range(7):
            m.run(step)
        self.assertEqual(m.values["global.__iw_hp"], 3)

        # Pressing R and actually reloading (same-room restart or cross-room load) refills HP to 7
        m.pressed = {82}
        m.run(step)
        m.pressed.clear()
        m.values["room"] = 12
        m.values["global.__iw_rm_started"] = 1
        m.run(step)
        self.assertEqual(m.values["global.__iw_hp"], 7)

        # Same-room player recreation on R reload refills HP
        m.values["global.__iw_hp"] = 2
        m.instances = {0: dict(id=100200, x=100, y=200, timeline_index=-1)}
        m.pressed = {82}
        m.run(step)
        m.pressed.clear()
        self.assertEqual(m.values["global.__iw_hp"], 7)

        # Spawning gameOver refills HP
        m.values["global.__iw_hp"] = 2
        m.instances[99] = dict(id=100999, x=0, y=0)
        m.run(step)
        self.assertEqual(m.values["global.__iw_hp"], 7)
        del m.instances[99]

        # Player dying (disappearing in same room) refills HP
        m.values["global.__iw_hp"] = 2
        m.instances.clear()
        m.run(step)
        self.assertEqual(m.values["global.__iw_hp"], 7)


if __name__ == "__main__":
    unittest.main()

