import unittest

from iwtoolkit import cheats
from iwtoolkit.hotkeys import DEFAULT_KEYS, SHIFT
from tests.gml_static import Machine


class PracticeHotkeys(unittest.TestCase):
    def setUp(self):
        self.vm = Machine()
        self.vm.run(cheats.init_state(cheats.CheatConfig()))
        self.values = self.vm.values

    def press(self, snippet, key, *modifiers):
        self.vm.pressed = {key}
        self.vm.held = {key, *modifiers}
        self.vm.run(snippet)

    def test_plain_and_shift_bindings_split_and_ctrl_passes_through(self):
        settings = cheats.InputSettings(overrides=(("god", 71), ("shield", SHIFT | 71),
                                                  ("jump", 74), ("teleport", 84), ("reveal", 0)))
        code = cheats.hotkeys(inputs=settings)
        self.press(code, 112)
        self.press(code, 71, 17)
        self.assertTrue(self.values["global.__iw_god"])
        self.press(code, 71)
        self.assertFalse(self.values["global.__iw_god"])
        self.press(code, 71, 16)
        self.assertEqual(self.values["global.__iw_hp"], 3)
        self.press(code, 74, 16)
        self.assertTrue(self.values["global.__iw_jump"])
        self.press(code, 114)
        self.assertFalse(self.values["global.__iw_reveal"])
        self.press(code, 84)
        self.assertFalse(self.values["global.__iw_tp_on"])

    def test_timer_and_speed_resets_are_independent(self):
        settings = cheats.InputSettings(overrides=(("slower", 65), ("faster", 68), ("normal_speed", 83),
                                                  ("normal_speed_alt", 0), ("reset_timer", 84)))
        code = cheats.hotkeys(inputs=settings)
        for key, expected in ((65, 25), (117, 25), (83, 50), (68, 100)):
            self.press(code, key)
            self.assertEqual(self.values["room_speed"], expected)
        self.press(code, 123)
        self.assertGreater(self.values["global.__iw_t_total"], 0)
        self.press(code, 84)
        self.assertTrue(self.values["global.__iw_timer"])
        self.assertEqual(self.values["global.__iw_t_total"], 0)

    def test_custom_room_and_timeline_keys_preserve_boot_and_ipc(self):
        settings = cheats.InputSettings(overrides=(("next_room", 74), ("previous_room", 75), ("home", 72),
                                                  ("rewind", SHIFT | 65), ("forward", 68)))
        config = cheats.CheatConfig(inputs=settings, start_room=12)
        code = cheats.hotkeys(inputs=settings)
        self.press(code, 74)
        self.assertEqual(self.values["room"], 11)
        self.press(code, 75)
        self.assertEqual(self.values["room"], 10)
        boot = cheats.gm8_boot_warp(config)
        self.values["global.__iw_start_done"] = 1
        self.press(boot, 36)
        self.assertEqual(self.values["room"], 10)
        self.press(boot, 72)
        self.assertEqual(self.values["room"], 12)
        skip = cheats.skip_progress(True, None, inputs=settings)
        inst = self.vm.instances[0]
        inst.update(timeline_index=1, timeline_position=500)
        self.press(skip, 65)
        self.assertEqual(inst["timeline_position"], 500)
        self.press(skip, 65, 16)
        self.assertEqual(inst["timeline_position"], 250)
        self.press(skip, 68)
        self.assertEqual(inst["timeline_position"], 500)
        self.values["global.__iw_cmd_tl_delta"] = -20
        self.press(skip, 68)
        self.assertEqual(inst["timeline_position"], 480)

    def test_remapped_legacy_slots_and_destructive_menu_key(self):
        settings = cheats.InputSettings(overrides=(("save", 75), ("load", 46), ("reroll", SHIFT | 75),
                                                  ("slot_menu", 77)))
        self.press(cheats.hotkeys(inputs=settings), 77)
        self.assertTrue(self.values["global.__iw_sl_ui"])
        code = cheats.slot_actions(False, inputs=settings)
        for key, modifiers, expected in ((118, (), (0, 0, 0)), (119, (16,), (0, 0, 0)),
                                         (75, (), (1, 0, 0)), (75, (16,), (0, 1, 1)),
                                         (46, (), (0, 1, 0)), (46, (17,), (0, 0, 0))):
            self.press(code, key, *modifiers)
            self.assertEqual(tuple(self.values[name] for name in ("iw_save", "iw_load", "iw_fresh_trial")), expected)
            self.assertFalse(self.values["iw_delete"])
        self.vm.run(cheats.overlay(cheats.CheatConfig(inputs=settings), pro=False))
        labels = {text for _, _, text in self.vm.draw}
        self.assertTrue({"SAVE K", "LOAD Del"} <= labels)

    def test_menu_shortcut_labels_match_long_and_disabled_keys(self):
        settings = cheats.InputSettings(overrides=(("save", SHIFT | 32), ("load", 0), ("slot_menu", 78)))
        self.press(cheats.hotkeys(inputs=settings), 78)
        self.press(cheats.slot_actions(False, inputs=settings), 78)
        self.assertFalse(self.values["iw_rename"])
        self.vm.run(cheats.overlay(cheats.CheatConfig(inputs=settings), pro=False))
        labels = {text for _, _, text in self.vm.draw}
        self.assertTrue({"SAVE Shift+Space", "LOAD", "NAME"} <= labels)
        self.assertFalse({"NAME N", "SAVE F7", "LOAD F8"} & labels)

    def test_shift_suppression_follows_new_combination_and_releases_old_one(self):
        settings = cheats.InputSettings(overrides=(("shield", SHIFT | 75),))
        config = cheats.CheatConfig(inf_jump=True, inputs=settings)
        self.vm.run(cheats.init_state(config, force=True))
        step = cheats.player_step(config)
        self.press(step, 16, 75)
        self.assertEqual(self.values["vspeed"], 0)
        self.press(step, 16, 112)
        self.assertEqual(self.values["vspeed"], -7)

    def test_disabling_every_shortcut_keeps_programmatic_actions(self):
        settings = cheats.InputSettings(rapid_toggle_key=0, overrides=tuple(
            (name, 0) for name in DEFAULT_KEYS if name != "rapid"))
        config = cheats.CheatConfig(inputs=settings, start_room=12)
        main = cheats.main_step(config, 0)
        for key in ("vk_home", "vk_insert", "vk_pageup", "vk_pagedown", "219", "221", "35"):
            self.assertNotIn(f"keyboard_check_pressed({key})", main)
        self.assertNotIn("keyboard_check_pressed(vk_f", main)
        self.values["global.__iw_cmd_load"] = 2
        self.vm.run(cheats.slot_actions(False, inputs=settings))
        self.assertTrue(self.values["iw_load"])
        self.assertTrue(self.values["iw_fresh_trial"])
        for _ in range(3):
            self.vm.run(cheats.gm8_boot_warp(config))
        self.assertEqual(self.values["room"], 12)
