"""Behavioral regressions for remapped practice inputs on both engines."""

from pathlib import Path
from types import SimpleNamespace
import unittest

from iwtoolkit import cheats
from iwtoolkit.gm8.patcher import _pulse_input
from iwtoolkit.gms.assembler import Assembler, Symbols
from iwtoolkit.gms.decompiler import Code, instructions
from iwtoolkit.gms.patcher import native_hotkey_gates, vm_shot_checks
from iwtoolkit.heuristics import SHOOT_PRESS, analyze, shoot_key
from iwtoolkit.models import Action, Event, GameObject, GameSource, Project, Script
from tests.gml_static import Machine


class PointerMachine(Machine):
    def __init__(self, button, ctrl):
        super().__init__()
        self.button, self.ctrl = button, ctrl
        self.held = {17}  # The game's cached Ctrl may be stuck after focus loss.

    def call(self, name, args):
        if name == "mouse_check_button":
            return args[0] == self.button
        if name == "keyboard_check_direct":
            return args[0] == 17 and self.ctrl
        return super().call(name, args)


def shooter(engine, button, key):
    movement = f"if ({button}({key})) player_shoot(); hspeed = keyboard_check(39) - keyboard_check(37);"
    actor = GameObject(0, "objPlayer", events=[Event(3, 0, [Action(movement)])])
    shot = Script(1, "player_shoot", f"if ({button}({key})) instance_create(x, y, 5);")
    game = Project(GameSource(Path("synthetic.exe"), engine), "", "", objects=[actor], scripts=[shot])
    return game, actor, movement, shot


class InputBindings(unittest.TestCase):
    def test_live_teleport_modes_are_exclusive_even_with_stale_ctrl(self):
        config = cheats.CheatConfig()
        for mode in range(3):
            for button in (1, 2, 3):
                for ctrl in (False, True):
                    with self.subTest(mode=mode, button=button, ctrl=ctrl):
                        machine = PointerMachine(button, ctrl)
                        machine.run(cheats.init_state(config))
                        machine.values["global.__iw_tp_mode"] = mode
                        machine.run(cheats.player_step(config))
                        moved = (button == 3, button == 1 and ctrl, button == 2)[mode]
                        self.assertEqual((machine.values["x"], machine.values["y"]),
                                         (0, 0) if moved else (100, 200))

    def test_native_array_rebind_and_synthetic_press(self):
        game, actor, movement, shot = shooter("gm81", "keyboard_check_pressed", "global.shootButton[0]")
        config = cheats.CheatConfig(rapid_fire=True, rf_interval=2)
        self.assertIn(shot, analyze(game).shoot_scripts)
        binding = cheats.classic_shot_input(game, actor, movement, shot)
        self.assertEqual(binding, ("keyboard_check_pressed", "global.shootButton[0]"))
        checks = cheats.classic_input_checks(game, *binding)
        code = cheats.player_step(config, "shots += 1;", shoot_checks=checks)
        self.assertNotIn("iw_shoot_key", code)
        machine = Machine()
        machine.run(cheats.init_state(config))
        machine.values["shots"] = 0
        for index, key in enumerate((88, 67)):
            machine.arrays["global.shootButton", 0] = key
            machine.held = {90, 88} - {key}
            for _ in range(4):
                machine.run(code)
            self.assertEqual(machine.values["shots"], index * 2)
            machine.held = machine.pressed = {key}
            machine.run(code)
            machine.pressed = set()
            for _ in range(4):
                machine.run(code)
            self.assertEqual(machine.values["shots"], (index + 1) * 2)
        pulse = _pulse_input(shot.code, SHOOT_PRESS, binding[1], "__iw_rf_fire", normalize=shoot_key)
        machine.values["global.__iw_rf_fire"] = 1
        machine.run(pulse)
        self.assertIn(5, machine.instances)

    def test_vm_global_array_and_wrapper_bindings_compile(self):
        functions = {"scrbcheck": "scrBCheck", "scrbcheckpressed": "scrBCheckPressed"}
        for button, expected in (("keyboard_check_pressed", "keyboard_check"),
                                 ("keyboard_check_direct", "keyboard_check"),
                                 ("scrBCheckPressed", "scrBCheck")):
            args = shooter("gms", button, "global.controls[2]")
            checks = vm_shot_checks(*args, functions)
            self.assertEqual(checks[0], f"{expected}(global.controls[2])")
            pressed = "scrBCheckPressed" if button == "scrBCheckPressed" else "keyboard_check_pressed"
            self.assertEqual(checks[1], f"{pressed}(global.controls[2])")
            code = cheats.player_step(cheats.CheatConfig(), "player_shoot();", shoot_checks=checks)
            for version in (14, 15, 16, 17):
                form = SimpleNamespace(bytecode=version, variables=[], functions=[], strings=[], variable_counts=())
                assembled = Assembler(Symbols(form)).compile(code)
                self.assertIn("controls", {ref.name for ref, _, _ in assembled.references})
        self.assertIsNone(vm_shot_checks(*shooter("gms", "keyboard_check_pressed", "helperLocal"), functions))

    def test_explicit_trigger_uses_mapped_key_and_custom_toggle(self):
        settings = cheats.InputSettings(aliases=((88, 67),), shoot_key=88, rapid_toggle_key=84)
        config = cheats.CheatConfig(inputs=settings, rf_interval=2)
        machine = Machine()
        machine.run(cheats.init_state(config))
        machine.values["shots"] = 0
        hotkeys = cheats.hotkeys(inputs=settings)
        self.assertIn("keyboard_check_pressed(84)", cheats.main_step(config, 0))
        for key, ctrl, enabled in ((35, False, False), (84, True, False), (84, False, True)):
            machine.pressed = {key}
            machine.held = {17} if ctrl else set()
            machine.run(hotkeys)
            self.assertEqual(machine.values["global.__iw_rapid"], enabled)
        original = ("keyboard_check(90)", "keyboard_check_pressed(90)")
        step = cheats.player_step(config, "shots += 1;", shoot_checks=original)
        machine.pressed = set()
        for key, count in ((90, 0), (67, 2)):
            machine.held = {key}
            for _ in range(4):
                machine.run(step)
            self.assertEqual(machine.values["shots"], count)

    def test_custom_toggle_releases_end_in_native_vm(self):
        form = SimpleNamespace(bytecode=16, variables=[], functions=[], strings=[], variable_counts=())
        symbols = Symbols(form)
        compiled = Assembler(symbols).compile(
            "if (keyboard_check_pressed(vk_end)) x = 1; if (keyboard_check_pressed(84)) x = 2;")
        size = len(compiled.data)
        form.codes = [Code(0, "native", 0, 0, size, instructions=tuple(instructions(compiled.data, 0, size, 16)))]
        form.references = {pos: ref for ref, pos, _ in compiled.references}
        default = native_hotkey_gates(symbols)
        changed = native_hotkey_gates(symbols, inputs=cheats.InputSettings(rapid_toggle_key=84))
        self.assertEqual(len(default), 1)
        self.assertEqual(len(changed), 1)
        self.assertGreater(next(iter(changed)), next(iter(default)))

    def test_conflicts_and_legacy_defaults(self):
        self.assertEqual(cheats.InputSettings().shoot_key, 0)
        self.assertEqual(cheats.InputSettings().rapid_toggle_key, 35)
        for options in (dict(shoot_key=300), dict(rapid_toggle_key=17), dict(shoot_key=88, rapid_toggle_key=88),
                        dict(nudge=True, shoot_key=65), dict(aliases=((88, 90),), rapid_toggle_key=90)):
            with self.subTest(**options), self.assertRaises(ValueError):
                cheats.InputSettings(**options)
