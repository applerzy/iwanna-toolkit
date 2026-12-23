"""Settings persist the same shortcuts that the user sees in the launcher."""

from dataclasses import asdict
import json
import os
import unittest
from unittest.mock import patch

from iwtoolkit.cheats import CheatConfig, InputSettings, ShortcutConflict, minimal_config
from iwtoolkit.hotkeys import DEFAULT_KEYS, SHIFT, reserved_bindings
from iwtoolkit.qt_app import i18n
from iwtoolkit.web.server import RequestError, cheat_config, hotkeys


class ShortcutConfigTests(unittest.TestCase):
    def test_round_trip_and_minimal_slot_keys(self):
        keys = InputSettings(overrides=(("save", 112), ("god", 118), ("load", 0),
                                        ("reroll", SHIFT | 74)), rapid_toggle_key=0)
        self.assertEqual(InputSettings(**json.loads(json.dumps(asdict(keys)))), keys)
        self.assertEqual(InputSettings(overrides=(("god", 112),)), InputSettings())
        config = CheatConfig(inputs=keys)
        minimal = minimal_config(config)
        self.assertEqual(reserved_bindings(minimal.inputs), {112, SHIFT | 74})
        self.assertEqual(minimal.inputs.hotkey("load"), 0)
        self.assertEqual(minimal.inputs.hotkey("god"), 0)
        web = cheat_config({"config": {"input_settings": asdict(keys), "pause_key": 89}})
        self.assertEqual(web.inputs, keys)
        self.assertIn("F1 / - / Shift+J", {row["key"] for row in hotkeys(web, True)})

    def test_invalid_shortcuts_and_input_conflicts(self):
        for invalid in ((("timer", 113),), (("save", -1),), (("load", 512),), (("bad", 73),),
                        (("save", 115),), (("save", True),), (("save", 0), ("save", 0))):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                InputSettings(overrides=invalid)
        for options in (dict(nudge=True), dict(aliases=((77, 65),)), dict(shoot_key=65),
                        dict(jump_cancel=True, jump_cancel_key=65), dict(bunny_hop=True, bunny_hop_key=75)):
            code = 75 if "bunny_hop" in options else 65
            with self.subTest(options=options), self.assertRaises(ShortcutConflict):
                InputSettings(overrides=(("jump", SHIFT | code),), **options)
        with self.assertRaises(ShortcutConflict):
            CheatConfig(inputs=InputSettings(overrides=(("jump", SHIFT | 80),)))
        with self.assertRaises(RequestError):
            cheat_config({"config": {"pause_key": 118}})


class ShortcutUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def tearDown(self):
        i18n.set_shortcuts(InputSettings(), 80)
        i18n.set_lang("zh")

    def test_record_reassign_cancel_clear_and_reset(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from iwtoolkit.qt_app.input_dialog import InputDialog

        dialog = InputDialog(InputSettings())
        self.assertEqual(set(dialog.shortcuts), set(DEFAULT_KEYS) | {"pause"})

        def capture(action, key, modifier=Qt.KeyboardModifier.NoModifier):
            button = dialog.shortcuts[action]
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            QTest.keyClick(button, key, modifier)

        capture("jump", Qt.Key.Key_F7)
        self.assertIn("F7", dialog.status.text())
        for name in ("save", "jump"):
            self.assertTrue(dialog.shortcuts[name].property("conflict"))
        capture("save", Qt.Key.Key_K)
        self.assertFalse(dialog.shortcuts["jump"].property("conflict"))
        capture("load", Qt.Key.Key_J)
        capture("pause", Qt.Key.Key_Y)
        capture("reroll", Qt.Key.Key_L, Qt.KeyboardModifier.ShiftModifier)
        capture("shield", Qt.Key.Key_Backspace)
        capture("rapid", Qt.Key.Key_Escape)
        dialog.accept()
        self.assertEqual(dialog.pause_key, 89)
        self.assertEqual(dialog.settings, InputSettings(overrides=(("jump", 118), ("save", 75),
                                                                   ("load", 74), ("reroll", 332), ("shield", 0))))
        dialog.reset()
        dialog.accept()
        self.assertEqual(dialog.settings, InputSettings())
        self.assertEqual(dialog.pause_key, 80)
        dialog.deleteLater()

    def test_binding_labels_follow_saved_keys_in_all_languages(self):
        from iwtoolkit.qt_app.trainer_window import TrainerWindow, HelpDialog
        from iwtoolkit.qt_app.saves_window import SavesWindow
        from PySide6.QtWidgets import QLabel
        inputs = InputSettings(overrides=(("save", 75), ("load", 74), ("reroll", 332),
                                        ("jump", 118), ("teleport", 84), ("timer", 71)))
        cfg = dict(language="zh", auto_check_updates=False, input_settings=asdict(inputs), pause_key=89)
        with patch("iwtoolkit.qt_app.trainer_window._load_user_config", return_value=cfg):
            window = TrainerWindow()
            window._saves_win = SavesWindow()
            for language in ("zh", "en", "ja"):
                i18n.set_lang(language)
                window.retranslate_ui()
                self.assertEqual(window.key_tp.text(), "T")
                self.assertEqual(window.lbl_jump_key.text(), "F7")
                self.assertIn("G", window.chk_timer.text())
                self.assertIn("Shift+L", window.btn_live_load.toolTip())
                self.assertIn("K/J", window._saves_win.btn_quick_slot.text())
                self.assertIn("Shift+L", window.lbl_core_keys.text())
                help_dialog = HelpDialog(window, inputs=inputs, pause_key=89)
                labels = {x.text() for x in help_dialog.findChildren(QLabel)}
                self.assertIn("Shift+L", labels)
                self.assertNotIn("F8", labels)
                help_dialog.deleteLater()
            window._saves_win.deleteLater()
            window.deleteLater()
