"""Exercise remapped trainer shortcuts and the native keyboard reads they replace."""

import struct
from types import SimpleNamespace
import unittest
import zlib

from gml_static import Machine
from test_gms_http import event_form
from test_gms_snapshot import FrameMachine, empty_room_form

from iwtoolkit.cheats import CheatConfig, InputSettings
from iwtoolkit.gm8 import patcher as gm8
from iwtoolkit.gms import patcher as gms, snapshot
from iwtoolkit.gms.assembler import GLOBAL, SELF, Symbols
from iwtoolkit.gms.reader import read_game
from iwtoolkit.hotkeys import SHIFT, reserved_bindings
from iwtoolkit.models import Action, Event, pack, pascal


KEYS = InputSettings(overrides=(("save", 81), ("load", SHIFT | 87), ("reroll", 0)))


class NativeInputTests(unittest.TestCase):
    def test_classic_gml_preserves_strings_comments_identifiers_and_unbound_keys(self):
        bindings = reserved_bindings(KEYS)
        unchanged = (
            b"""msg = "keyboard_check(81)"; // keyboard_check_pressed(ord('Q'))\r\n"""
            b"""/* keyboard_check(81) */ msg = 'keyboard_check(vk_f1)';\n"""
            b"global.keyboard_check(81); obj. keyboard_check(81); mykeyboard_check(81);\n"
            b"\xc3\x83keyboard_check(81); keyboard_check(key); keyboard_check(81 + offset);\n"
            b"keyboard_check(vk_f2); keyboard_check(vk_f4); keyboard_check(vk_f7); keyboard_check(vk_f8);"
        )
        self.assertEqual(gm8.guard_native_checks(unchanged, bindings), unchanged)
        for read in (b"keyboard_check(vk_f1)", b"keyboard_check_direct(81)", b'keyboard_check_pressed(ord("Q"))'):
            self.assertEqual(gm8.guard_native_checks(read, bindings), b"(" + read + b" && keyboard_check(vk_control))")
        read = b"keyboard_check_released( ord('W') )"
        self.assertEqual(gm8.guard_native_checks(read, bindings),
                         b"(" + read + b" && (keyboard_check(vk_control) || !keyboard_check(vk_shift)))")

    def test_vm_literal_keys_respect_shift_ctrl_pause_and_disabled_shortcuts(self):
        for version in (14, 15, 16, 17):
            with self.subTest(version=version):
                _, form = event_form("""
saved = keyboard_check_pressed(81);
loaded = keyboard_check_pressed(87);
paused = keyboard_check_pressed(75);
old_save = keyboard_check_pressed(118);
old_load = keyboard_check_pressed(119);
dynamic = keyboard_check_pressed(user_key);
""", version=version)
                symbols = Symbols(form)
                gates = gms.native_hotkey_gates(symbols, inputs=KEYS, pause_key=75)
                _, result = read_game(gms.relocate_form(form, symbols, gates))
                for held in (set(), {16}, {17}, {16, 17}):
                    vm = Machine()
                    vm.values["user_key"] = 81
                    vm.pressed = {75, 81, 87, 118, 119}
                    vm.held = held
                    vm.run(result.gml(0))
                    self.assertEqual(vm.values["saved"], 17 in held)
                    self.assertEqual(vm.values["paused"], 17 in held)
                    self.assertEqual(vm.values["loaded"], 17 in held or 16 not in held)
                    for key in ("old_save", "old_load", "dynamic"):
                        self.assertTrue(vm.values[key])

    def test_vm_minimal_only_reserves_snapshot_literals(self):
        _, form = event_form("""
quick = keyboard_check_pressed(ord("Q"));
other = keyboard_check_pressed(ord(user_key));
god = keyboard_check_pressed(vk_f1);
""")
        symbols = Symbols(form)
        gates = gms.native_hotkey_gates(symbols, inputs=KEYS, minimal=True)
        self.assertEqual(len(gates), 1)
        _, result = read_game(gms.relocate_form(form, symbols, gates))
        self.assertIn('keyboard_check_pressed(ord("Q")) && keyboard_check(17)', result.gml(0))

    def test_shared_vm_event_preserves_other_uses_of_the_same_code(self):
        project, form = event_form("arrived = 1;")
        action = Action(form.gml(0), code_id=0)
        project.objects[0].events = [Event(9, 87, [action]), Event(10, 81, [action])]
        _, result = read_game(gms.patch_data(None, project.source, CheatConfig(inputs=KEYS), parsed=(project, form)))
        for kind, key, held, expected in (
            (9, 87, set(), True), (9, 87, {16}, False), (9, 87, {16, 17}, True),
            (10, 81, set(), False), (10, 81, {17}, True), (10, 87, {16}, True), (5, 81, set(), True),
        ):
            vm = Machine()
            vm.values.update(event_type=kind, event_number=key)
            vm.held = held
            vm.run(result.gml(0))
            self.assertEqual("arrived" in vm.values, expected)

    def test_runner_options_release_unbound_shortcuts_and_preserve_fullscreen(self):
        fields = gm8.SETTINGS_HEAD
        raw = pascal(zlib.compress(pack(*[1] * len(fields))))
        for bindings, expected in (({SHIFT | 112, 117}, (1, 0, 0, 0, 1)), ({120}, (1, 1, 0, 1, 0))):
            edit = gm8.runner_hotkey_edit(raw, SimpleNamespace(header_offset=0), dict.fromkeys(fields, 1), bindings)
            self.assertEqual(struct.unpack("<24I", zlib.decompress(edit[2][4:]))[15:20], expected)
            for modern in (True, False):
                options = bytearray(64 if modern else 144)
                if modern:
                    options[:16] = pack(0x80000000, 0, 0x3E00, 0)
                else:
                    options[60:80] = pack(1, 1, 1, 1, 1)
                chunks = empty_room_form(16 if modern else 14)[8:] + b"OPTN" + pack(len(options)) + options
                _, form = read_game(b"FORM" + pack(len(chunks)) + chunks)
                keys = {27} | {key & 255 for key in bindings}
                project, _ = read_game(gms.relocate_form(form, Symbols(form), {}, reserved_keys=keys))
                if modern:
                    self.assertEqual(project.settings["flags"], sum(bit << i for i, bit in enumerate(expected, 9)))
                else:
                    names = ("screen_key", "help_key", "quit_key", "save_key", "screenshot_key")
                    self.assertEqual(tuple(project.settings[key] for key in names), expected)


class SnapshotShortcutTests(unittest.TestCase):
    def test_remapped_save_and_load_while_paused_then_shift_reroll(self):
        keys = InputSettings(overrides=(("save", 81), ("load", 87), ("reroll", SHIFT | 87)))
        form = SimpleNamespace(version=(1, 0, 0, 1657), bytecode=14, functions=[])
        code = snapshot.frame_code(form, SimpleNamespace(metadata={"sounds": {}}), snapshot.Controller(5, 0),
                                   0xDEADBEEF, True, {SELF: [], GLOBAL: []}, [], False, inputs=keys)
        prepare = snapshot.pause_prepare(False, inputs=keys)
        vm = FrameMachine()
        vm.values["__iw_pause_toggle"] = 1
        vm.run(code)

        def frame(key, *held):
            vm.pressed = {key}
            vm.held = set(held)
            if vm.values["global.__iw_paused"]:
                vm.run(prepare)
            vm.run(code)

        frame(118)
        frame(81, 17)
        self.assertFalse(vm.files)
        frame(81, 16)
        self.assertTrue(any(path.endswith(".txt") for path in vm.files))
        self.assertEqual(vm.values["global.__iw_paused"], 1)
        seed = vm.seed
        vm.values["score"] = 999
        frame(119)
        frame(87, 17)
        self.assertEqual(vm.values["score"], 999)
        frame(87)
        self.assertEqual(vm.values["score"], 8)
        self.assertEqual(vm.values["global.__iw_paused"], 0)
        self.assertEqual(vm.values["global.__iw_sl_load_result"], 11)
        self.assertEqual(vm.seed, seed)
        frame(87, 16)
        self.assertEqual(vm.seed, 1 + seed % 2147483647)
