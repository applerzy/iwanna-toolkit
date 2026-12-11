import unittest
from pathlib import Path

from iwtoolkit import cheats
from iwtoolkit.gm8.patcher import _edit_action_code, _pulse_input, code_action
from iwtoolkit.gm8.reader import read_action
from iwtoolkit.heuristics import SHOOT_PRESS, analyze, shoot_key
from iwtoolkit.models import Action, Cursor, Event, GameObject, GameSource, Project, Script
from tests.gml_static import Machine


def project(objects, scripts=(), constants=(), *, engine="gm81"):
    return Project(GameSource(Path("synthetic.exe"), engine), "", "",
                   objects=list(objects), scripts=list(scripts), metadata={"constants": constants})


class RenexPractice(unittest.TestCase):
    def test_inherited_jump_and_release_with_both_input_families(self):
        for array in (False, True):
            for jump_name in ("player_try_jump", "player_ground_jump", "player_jump"):
                with self.subTest(array=array, jump_name=jump_name):
                    held = "key_hold[key_jump]" if array else "script_execute(7, key_jump)"
                    pressed = "key_pressed[key_jump]" if array else "input_check_pressed(key_jump)"
                    released = "key_released[key_jump]" if array else "input_check_released(key_jump)"
                    expected_press = pressed if array else "script_execute(8, key_jump)"
                    begin = Event(3, 1, [Action(f"if ({pressed}) {jump_name}();")])
                    step = Event(3, 0, [Action("if (place_meeting(x, y - 1, 9)) vspeed = 0;")])
                    end = Event(3, 2, [Action(f"if ({released}) player_release_jump();")])
                    parent = GameObject(0, "movement_base", events=[begin, step, end])
                    player = GameObject(1, "objPlayer", parent_index=0,
                                        events=[Event(3, 0, [Action("event_inherited();")])])
                    jump = Script(3, jump_name, "vspeed = 8;")
                    cut = Script(4, "player_release_jump", "vspeed *= 0.5;")
                    game = project([parent, player], [jump, cut, Script(7, "input_check", ""),
                                                     Script(8, "input_check_pressed", ""),
                                                     Script(9, "input_init", "key_hold[0] = 0;")])
                    self.assertEqual(
                        cheats.jump_cancel_actions(game, "event_inherited();", player=player, numeric_scripts=True),
                        (held, expected_press, jump, cut, False),
                    )
                    if array:
                        game.scripts[-1].code = "global.key[0] = 0;"
                        self.assertEqual(
                            cheats.jump_cancel_actions(game, "event_inherited();", player=player, numeric_scripts=True)[0],
                            "global.key[key_jump]",
                        )
                    self.assertEqual(cheats.classic_jump_input(game, player, "", None), expected_press)
                    begin.actions[0].code = begin.actions[0].code.replace(jump_name, "unknown_action")
                    self.assertIsNone(cheats.jump_cancel_actions(game, "", player=player))

    def test_quota_refresh_uses_native_impulse_and_keeps_other_conditions(self):
        for check, counter, value, spend in (
            ("djump == 1", "djump", 0, "djump = 0"),
            ("can_djump", "can_djump", 0, "can_djump = 0"),
            ("air_jumps > 0", "air_jumps", 0, "air_jumps -= 1"),
            ("num_jumps < max_jumps", "num_jumps", 2, "num_jumps += 1"),
            ("curJumps == 1", "curJumps", 2, "curJumps += 1"),
            ("curJumps < max_jumps", "curJumps", 2, "curJumps += 1"),
            ("curJumps <= max_jumps", "curJumps", 3, "curJumps += 1"),
            ("jumps > 0", "jumps", 0, "jumps -= 1"),
            ("jump_count < 2", "jump_count", 2, "jump_count += 1"),
            ("djump_count > 0", "djump_count", 0, "djump_count -= 1"),
        ):
            with self.subTest(check=check):
                code = f"if (key_pressed[key_jump] && !frozen && {check}) {{ {spend}; vspeed = -8 * global.grav; }}"
                raw = read_action(Cursor(code_action(code)))
                edited = _edit_action_code(raw, map_input=False, guard_restart=False, air_jump=True)
                result = read_action(Cursor(edited)).code
                machine = Machine()
                machine.values.update({counter: value, "global.grav": -1, "max_jumps": 2,
                                       "frozen": 0, "key_jump": 1, "global.__iw_jump": 0})
                machine.arrays["key_pressed", 1] = 1
                machine.run(result)
                self.assertEqual(machine.values["vspeed"], 0)
                machine.values["global.__iw_jump"] = 1
                for _ in range(2):
                    machine.values["vspeed"] = 0
                    machine.run(result)
                    self.assertEqual(machine.values["vspeed"], 8)
                    self.assertEqual(machine.values[counter], value)
                machine.values.update(frozen=1, vspeed=0)
                machine.run(result)
                self.assertEqual(machine.values["vspeed"], 0)
        early_exit = cheats.refresh_air_jumps("if (djump_count <= 0) exit;\nvspeed = -8;")
        self.assertIn("djump_count <= 0 && !iw_allow_air_jump", early_exit)
        self.assertIsNone(cheats.refresh_air_jumps("if (instance_exists(jumps)) vspeed = -3;"))

    def test_reverse_bh_releases_once_after_a_missed_key_edge(self):
        class Ceiling(Machine):
            def call(self, name, args):
                if name == "place_free":
                    return args[1] != 199
                return super().call(name, args)

        config = cheats.CheatConfig(inputs=cheats.InputSettings(jump_cancel=True, bunny_hop=True))
        actions = ("key_hold[key_jump]", "key_pressed[key_jump]", "vspeed = 8;", "vspeed = vspeed * 0.5;", False)
        jc = cheats.player_step(config, jc_actions=actions, phase="step", vflip=True)
        bh = cheats.player_step(config, jc_actions=actions, phase="end_step", vflip=True)
        machine = Ceiling()
        machine.run(cheats.init_state(config))
        machine.values.update(vflip=1, key_jump=2)
        machine.arrays.update({("key_hold", 2): 0, ("key_pressed", 2): 0})
        machine.pressed = {config.inputs.jump_cancel_key}
        machine.run(jc)
        self.assertEqual(machine.values["vspeed"], 4)
        machine.values["vspeed"] = 0
        machine.held = {config.inputs.bunny_hop_key}
        machine.run(bh)
        self.assertEqual(machine.values["vspeed"], 8)
        machine.held.clear()
        machine.run(bh)
        self.assertEqual(machine.values["vspeed"], 4)
        machine.run(bh)
        self.assertEqual(machine.values["vspeed"], 4)

    def test_inherited_shoot_uses_native_literal_arguments_and_the_shoot_gate(self):
        for pressed in ("key_pressed[key_shoot]", "input_check_pressed(key_shoot)"):
            with self.subTest(pressed=pressed):
                shot = Script(3, "player_shoot", f"""
                    if (!{pressed}) exit;
                    if (keyboard_check_pressed(81)) mode = 1;
                    if (argument0 && cooldown <= 0) {{ instance_create(x, y, 8); cooldown = 3; }}
                """)
                parent = GameObject(0, "movement_base", events=[Event(3, 0, [Action(
                    f"if ({pressed}) player_shoot(true); h_input = input_check(key_right) - input_check(key_left);"
                )])])
                player = GameObject(1, "objPlayer", parent_index=0)
                game = project([parent, player], [shot, Script(7, "input_check", ""),
                                                 Script(8, "input_check_pressed", "")])
                matches = analyze(game)
                args = {}
                steps, shots = cheats.player_routes(game, matches, cheats.CheatConfig(), shot_args=args)
                self.assertEqual(shots[player.index], shot)
                self.assertEqual(args[player.index], ("true",))
                button, key = cheats.classic_shot_input(game, player, steps[player.index], shot)
                self.assertEqual(key, "key_shoot")
                held, edge = cheats.classic_input_checks(game, button, key)
                self.assertIn(key, held)
                self.assertIn(key, edge)
                patched = _pulse_input(shot.code, SHOOT_PRESS, key, "__iw_rf_fire", normalize=shoot_key)
                self.assertIn(f"({pressed} || global.__iw_rf_fire)", patched)
                self.assertIn("if (keyboard_check_pressed(81))", patched)
                self.assertIn("argument0 && cooldown <= 0", patched)

                class ShootingPlayer(Machine):
                    def call(self, name, args):
                        if name == "input_check_pressed":
                            return self.arrays["key_pressed", args[0]]
                        return super().call(name, args)

                machine = ShootingPlayer()
                machine.arrays["key_pressed", 1] = 0
                machine.values.update(key_shoot=1, argument0=1, cooldown=0)
                self.assertTrue(machine.run(patched))
                machine.values["global.__iw_rf_fire"] = 1
                machine.run(patched)
                machine.run(patched)
                self.assertEqual([args for name, args in machine.calls if name == "instance_create"], [[100, 200, 8]])

    def test_drag_and_drop_shoot_with_arguments_in_inherited_key_event(self):
        shot = Script(4, "playerShoot", "if (argument0) instance_create(x, y, 9);")
        parent = GameObject(0, "movement_base", events=[
            Event(3, 0, [Action("hspeed = 0;")]),
            Event(9, 88, [Action(function="action_execute_script", arguments=["4", "1", ""])]),
        ])
        player = GameObject(1, "objPlayer", parent_index=0)
        game = project([parent, player], [shot])
        matches = analyze(game)
        args = {}
        steps, shots = cheats.player_routes(game, matches, cheats.CheatConfig(), shot_args=args)
        self.assertEqual(shots[1], shot)
        self.assertEqual(args[1], ("1",))
        self.assertEqual(cheats.classic_shot_input(game, player, steps[1], shot), ("keyboard_check", "88"))

    def test_nudge_keeps_native_pixel_and_checks_custom_side_wall(self):
        class SideWall(Machine):
            def call(self, name, args):
                if name == "place_meeting":
                    return args[2] == 4 and args[0] == 101
                return super().call(name, args)

        config = cheats.CheatConfig(inputs=cheats.InputSettings(nudge=True))
        native = 'if (key_pressed[key_left]) h_input -= 1; hspeed = h_input;'
        movement = native + "\nif (place_meeting(x + h_input, y, terrain)) hspeed = 0;"
        game = project([GameObject(4, "terrain")], constants=[(b"key_left", b'ord("A")')])
        blocks = cheats.pixel_nudge_blocks(game, movement)
        code = cheats.player_step(config, nudge_blocks=blocks)
        self.assertNotIn("keyboard_check_pressed(65)", code)
        self.assertIn("place_meeting(x + iw_dx, y, 4)", code)
        machine = SideWall()
        machine.run(cheats.init_state(config))
        machine.values.update(bbox_left=95, bbox_right=105, xprevious=100)
        machine.pressed = {68}
        machine.run(code)
        self.assertEqual((machine.values["x"], machine.values["xprevious"]), (100, 100))
        machine.values.update(x=98, xprevious=98)
        machine.run(code)
        self.assertEqual((machine.values["x"], machine.values["xprevious"]), (99, 99))

    def test_inherited_collision_hooks_include_both_death_scripts_and_direct_restarts(self):
        parent = GameObject(0, "movement_base", events=[
            Event(3, 0, [Action("vspeed += 0.4;")]),
            Event(4, 2, [Action("instance_destroy();")]),
        ])
        player = GameObject(1, "objPlayer", parent_index=0)
        hazard = GameObject(2, "spike", events=[Event(4, 0, [Action("game_restart();")])])
        hazard_child = GameObject(3, "needleVariant", parent_index=2,
                                  events=[Event(4, 1, [Action("room_restart();")])])
        warp = GameObject(4, "portal", events=[Event(4, 0, [Action("room_restart();")])])
        keyed = GameObject(5, "spikeSwitch", events=[
            Event(4, 0, [Action("if (input_check_pressed(key_action)) game_restart();")]),
        ])
        kill = Script(6, "player_kill", "instance_destroy();")
        kill_alt = Script(7, "kill_player", "instance_destroy();")
        player.events.append(Event(4, 3, [Action("player_kill(); script_execute(7);")]))
        game = project([parent, player, hazard, hazard_child, warp, keyed], [kill, kill_alt])
        matches = analyze(game)
        self.assertCountEqual(matches.kill_scripts, [kill, kill_alt])
        self.assertEqual({(obj.index, event.subtype) for obj, event in matches.kill_events},
                         {(0, 2), (1, 3), (2, 0), (3, 1)})

    def test_player_override_without_event_inherited_does_not_find_parent_controls(self):
        jump = Script(3, "player_jump", "vspeed = -8;")
        cut = Script(4, "player_release_jump", "vspeed *= 0.5;")
        parent = GameObject(0, "movement_base", events=[Event(3, 0, [Action(
            "if (key_pressed[key_jump]) player_jump(); if (key_released[key_jump]) player_release_jump();"
        )])])
        player = GameObject(1, "objPlayer", parent_index=0, events=[Event(3, 0, [Action("vspeed = 0;")])])
        self.assertIsNone(cheats.jump_cancel_actions(project([parent, player], [jump, cut]),
                                                    "vspeed = 0;", player=player))

    def test_gms_prefixed_call_reaches_existing_shoot_script(self):
        shot = Script(1, "scrPlayerShoot", "instance_create(x, y, 9);")
        player = GameObject(0, "objPlayer", events=[Event(3, 0, [Action(
            "hspeed = 0; if (keyboard_check_pressed(90)) gml_Script_scrPlayerShoot();"
        )])])
        game = project([player], [shot], engine="gms_loose")
        self.assertEqual(cheats.player_routes(game, analyze(game), cheats.CheatConfig())[1], {0: shot})

    def test_ground_only_jc_does_not_grant_a_jump_in_midair(self):
        config = cheats.CheatConfig(inputs=cheats.InputSettings(jump_cancel=True))
        actions = (None, "keyboard_check_pressed(16)", "vspeed = -8;", "vspeed = vspeed * 0.5;", False)
        code = cheats.player_step(config, jc_actions=actions, ground_jump=True)
        machine = Machine()
        machine.run(cheats.init_state(config))
        machine.pressed = {config.inputs.jump_cancel_key}
        machine.run(code)
        self.assertEqual(machine.values["vspeed"], 0)
