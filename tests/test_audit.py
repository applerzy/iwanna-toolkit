"""Offline behavioral and lossless regressions for trainer injection and loading."""
from dataclasses import asdict
from pathlib import Path
import json
import os
import random
import struct
import zlib
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from iwtoolkit import cheats
from iwtoolkit.cheats import CheatConfig
from iwtoolkit.detector import detect
from iwtoolkit.gm8 import crypto, patcher
from iwtoolkit.gm8.reader import read_game
from iwtoolkit.gms.assembler import GLOBAL, SELF, Assembler, Snippet, Symbols
from iwtoolkit.gms.decompiler import Code, instructions
from iwtoolkit.gms.patcher import isolated_save_name, native_hotkey_gates
from iwtoolkit.heuristics import analyze, native_runner_dlls
from iwtoolkit.models import (
    Action, Event, FormatError, GameObject, GameSource, Project, Script, pack, pascal, u32, workspace_temp,
)
from iwtoolkit.web.server import ProjectEntry
from tests.gml_static import Machine
from test_core import MIGICAN, PAYMENT, SAMPLES, requires_samples


class SnippetBehavior(unittest.TestCase):
    def machine(self, **options):
        machine = Machine()
        machine.run(cheats.init_state(CheatConfig(**options)))
        return machine

    def press(self, machine, key, shift=False):
        machine.pressed = {key}
        machine.held = {16} if shift else set()
        machine.run(cheats.hotkeys())

    def test_f11_empty_directory_and_all_fifty_labels(self):
        machine = self.machine()
        # Rendering is also safe before the first Step/cache fill.
        machine.values["global.__iw_sl_ui"] = 1
        machine.run(cheats.overlay(CheatConfig(), pro=False))
        machine.values["global.__iw_sl_ui"] = 0
        self.press(machine, 122)
        slots = cheats.slot_step(0, "", False, True, None, "instance_create", ())
        for page in range(5):
            machine.values["global.__iw_sl_page"] = page
            machine.values["global.__iw_sl_slot"] = page * 10 + 1
            machine.run(slots)
            self.assertEqual(machine.values["global.__iw_sl_cache_page"], page)
            machine.run(cheats.overlay(CheatConfig(), pro=False))
            self.assertEqual([machine.arrays["global.__iw_slot_label", i] for i in range(10)], ["---"] * 10)
        paths = {args[0] for name, args in machine.calls if name == "file_exists"}
        self.assertEqual(paths, {f"iw_sl\\s{i}.txt" for i in range(1, 51)})
        self.assertFalse(machine.handles)

    def test_slots_position_snapshot_rename_delete_and_load(self):
        for snapshots in (False, True):
            with self.subTest(snapshots=snapshots):
                machine = self.machine()
                slots = cheats.slot_step(0, "", False, True, None, "instance_create", (), snapshots)
                machine.pressed = {118}  # F7
                machine.run(slots)
                self.assertIn("iw_sl\\s1.txt", machine.files)
                self.assertEqual("iw_sl\\s1.sav" in machine.files, snapshots)
                machine.instances[0]["x"] = 300
                machine.pressed = {119}  # F8
                machine.run(slots)
                if snapshots:
                    self.assertIn(("game_load", ["iw_sl\\s1.sav"]), machine.calls)
                else:
                    machine.run(cheats.restore_player(CheatConfig()))
                    self.assertEqual((machine.values["x"], machine.values["y"]), (100, 200))
                machine.values["global.__iw_sl_ui"] = 1
                machine.pressed = {78}
                machine.run(slots)
                machine.pressed = {46}
                machine.run(slots)
                self.assertNotIn("iw_sl\\s1.txt", machine.files)
                self.assertNotIn("iw_sl\\s1.sav", machine.files)
                self.assertFalse(machine.handles)

    def test_position_save_removes_previous_snapshot(self):
        machine = self.machine(sl_state=False)
        machine.files["iw_sl\\s1.sav"] = "old snapshot"
        machine.pressed = {118}
        machine.run(cheats.slot_step(0, "", False, True, None, "instance_create", (), True))
        self.assertNotIn("iw_sl\\s1.sav", machine.files)

    def test_start_saved_slot_preserves_position_and_movement(self):
        source = self.machine()
        source.values["global.__iw_sl_slot"] = 13
        source.instances[0].update(x=142.5, y=365.25, hspeed=3.5, vspeed=-5.25)
        source.pressed = {118}
        source.run(cheats.slot_step(0, "", False, True, None, "instance_create", (), slot_identity=12345))

        config = CheatConfig(start_slot=13)
        step = cheats.main_step(config, 0, slot_identity=12345)
        target = Machine()
        target.values.update(room=11, hspeed=-2, vspeed=4)
        target.files.update(source.files)
        target.run(step)
        target.run(step)
        self.assertEqual(target.values["room"], 11)
        target.run(step)
        self.assertEqual(target.values["global.__iw_sl_slot"], 13)
        self.assertEqual(target.values["room"], 10)
        target.run(step)
        target.run(cheats.restore_player(config))
        self.assertEqual(tuple(target.values[key] for key in ("x", "y", "hspeed", "vspeed")),
                         (142.5, 365.25, 3.5, -5.25))
        target.run(step)
        self.assertFalse(target.values["global.__iw_restore"])

        other_build = Machine()
        other_build.values["room"] = 11
        other_build.files.update(source.files)
        other_step = cheats.main_step(config, 0, slot_identity=54321)
        for _ in range(4):
            other_build.run(other_step)
        self.assertEqual(other_build.values["room"], 11)
        self.assertEqual(other_build.values["global.__iw_sl_load_result"], 5)

    def test_load_waits_for_the_native_boss_phase_and_reports_timeout(self):
        machine = self.machine()
        boss = dict(object_index=9, timeline_index=62, timeline_position=78.5, timeline_running=0,
                    timeline_loop=1, timeline_speed=0.35, x=500, y=125, hspeed=-2, vspeed=0,
                    image_index=1, image_speed=0.25, visible=1, solid=0, hp=8, maxHP=15,
                    flag=1, noDamage=1)
        machine.instances[9] = boss
        saved_alarms = tuple(40 if index == 7 else -1 for index in range(12))
        machine.arrays.update({("alarm", index): value for index, value in enumerate(saved_alarms)})
        slots = cheats.slot_step(0, "", False, True, None, "instance_create", (), phase_variables="local")
        machine.pressed = {118}
        machine.run(slots)
        self.assertTrue(machine.files["iw_sl\\s1.txt"].splitlines()[7].startswith("9 62 1 "))

        machine.values["room"] = 11
        boss.update(timeline_index=-1, timeline_position=0, timeline_running=1, hp=15, flag=0,
                    noDamage=0, x=0, y=0, hspeed=0, image_index=0)
        machine.arrays["alarm", 7] = -1
        machine.pressed = {119}
        machine.run(slots)
        machine.pressed.clear()
        machine.run(slots)
        self.assertEqual(boss["timeline_index"], -1)
        machine.run(slots)
        self.assertEqual((boss["timeline_index"], boss["hp"], boss["flag"]), (-1, 15, 0))
        self.assertEqual(machine.values["global.__iw_sl_load_result"], 1)
        boss["timeline_index"] = 62
        machine.run(slots)
        self.assertEqual((boss["timeline_index"], boss["timeline_position"], boss["timeline_running"]), (62, 78.5, 0))
        self.assertEqual((boss["hp"], boss["flag"], boss["noDamage"]), (8, 1, 1))
        self.assertEqual((boss["x"], boss["y"], boss["hspeed"], boss["image_index"]), (500, 125, -2, 1))
        self.assertEqual(tuple(machine.arrays["alarm", index] for index in range(12)), saved_alarms)
        self.assertFalse(machine.values["global.__iw_tl_lock"])
        self.assertEqual(machine.values["global.__iw_sl_load_result"], 2)

        boss.update(timeline_index=61, hp=15, flag=0)
        machine.values["room"] = 11
        machine.pressed = {119}
        machine.run(slots)
        machine.pressed.clear()
        machine.run(slots)
        machine.values["global.__iw_progress_wait"] = 1
        machine.run(slots)
        self.assertEqual((boss["timeline_index"], boss["hp"], boss["flag"]), (61, 15, 0))
        self.assertEqual(machine.values["global.__iw_sl_load_result"], 3)

    def test_stage_picker_updates_only_requested_timeline(self):
        config = CheatConfig(start_tl_pos=60, start_tl_index=14)
        machine = self.machine()
        machine.instances[1] = dict(timeline_index=3, timeline_position=9, timeline_running=1, timer=28)
        machine.instances[2] = dict(timeline_index=14, timeline_position=5, timeline_running=0)
        machine.run(cheats.gm8_boot_warp(config, 0))
        machine.run(cheats.skip_progress(True, (1, "timer")))
        self.assertEqual(machine.instances[1], dict(timeline_index=3, timeline_position=9, timeline_running=1, timer=28))
        self.assertEqual(machine.instances[2]["timeline_position"], 60)
        self.assertTrue(machine.instances[2]["timeline_running"])

    def test_corner_overlay_fades_only_the_covered_region(self):
        class CoverMachine(Machine):
            obstacle = False
            gui_width = 800

            def call(self, name, args):
                if name == "collision_rectangle":
                    self.calls.append((name, args))
                    return 100001 if self.obstacle and args[0] < 100 else -4
                if name == "display_get_gui_width": return self.gui_width
                if name == "display_get_gui_height": return 600
                if name == "string_upper": return args[0].upper()
                if name == "real": return float(args[0])
                if name == "string_char_at": return args[0][int(args[1]) - 1]
                if name == "string_pos": return args[1].find(args[0]) + 1
                return super().call(name, args)

        m = CoverMachine(zero_uninit=True)
        code = cheats.overlay(cheats.CheatConfig(god=True), player_index=2)

        def alphas():
            m.calls.clear()
            m.run(code)
            values = [args[0] for name, args in m.calls if name == "draw_set_alpha"]
            return values[3:5] + values[:2]

        self.assertEqual(alphas()[:4], [0.72, 1, 0.32, 0.95])
        m.obstacle = True
        self.assertEqual(alphas()[:4], [0.72 * 0.62, 0.62, 0.32, 0.95])
        m.instances[2] = dict(bbox_left=28, bbox_top=12, bbox_right=40, bbox_bottom=25)
        self.assertEqual(alphas()[:4], [0.72 * 0.38, 0.38, 0.32, 0.95])
        m.obstacle = False
        m.instances[2].update(bbox_left=778, bbox_top=576, bbox_right=788, bbox_bottom=591)
        self.assertEqual(alphas()[:4], [0.72, 1, 0.32 * 0.38, 0.95 * 0.38])
        m.instances[2].update(bbox_left=360, bbox_top=280, bbox_right=380, bbox_bottom=300)
        self.assertEqual(alphas()[:4], [0.72, 1, 0.32, 0.95])

        code = cheats.overlay(cheats.CheatConfig(god=True), gui=True, player_index=2)
        m.values["view_enabled"] = 1
        m.arrays.update({("view_visible", 0): 1, ("view_xview", 0): 1000,
                         ("view_yview", 0): 500, ("view_wview", 0): 400, ("view_hview", 0): 300})
        m.instances[2].update(bbox_left=1010, bbox_top=506, bbox_right=1018, bbox_bottom=517)
        self.assertEqual(alphas()[:4], [0.72 * 0.38, 0.38, 0.32, 0.95])

        m.gui_width = 128
        m.values.update({"global.__iw_hit_on": 1, "global.__iw_hits": 1, "global.__iw_hp_max": 7, "global.__iw_hp": 6})
        alphas()
        rectangles = [args for name, args in m.calls if name == "draw_rectangle"]
        left, top, right, bottom, _ = next(r for r in rectangles if r[:2] == [8, 8])
        self.assertEqual((left, top), (8, 8))
        self.assertLessEqual(right, 120)
        self.assertGreater(bottom, top)
        self.assertGreater(len([r for r in rectangles[1:] if top < r[1] < bottom]), 50)
        self.assertIn(("string_length", ["HIT:1 HP 6/7"]), m.calls)
        self.assertLessEqual(bottom - top, 18)

    def test_alarm_successor_registration_checks_native_transition(self):
        from types import SimpleNamespace
        from iwtoolkit.gm8.arena import arena_slot_code, find_arenas
        from iwtoolkit.models import Action, Event, GameObject, Instance

        root = GameObject(20, "boss", events=[
            Event(0, 0, [Action(code="nowHP = 7; alarm[0] = 120;")]),
            Event(1, 0, [Action(function="action_create_object", arguments=["21"],
                                details={"applies_to": -1})]),
            Event(2, 0, [Action(code="instance_create(x, y, intro);")]),
            Event(4, 0, [Action(code="nowHP -= 1; instance_create(10, 20, prize);")]),
        ])
        wave = GameObject(21, "wave", events=[
            Event(0, 0, [Action(code="image_speed = 1/25; alarm[2] = 1;")]),
            Event(2, 2, [Action(code="instance_create(x, 0, rain); alarm[2] = 3;")]),
        ])
        intro = GameObject(22, "intro", events=[
            Event(0, 0, [Action(code="player.frozen = true; instance_create(x, y, child);")]),
        ])
        rain = GameObject(23, "rain", events=[Event(0, 0, [Action(code="vspeed = 5;")])])
        child = GameObject(24, "child")
        prize = GameObject(25, "prize", events=[Event(3, 0, [Action(code="rewardNumber = 3;")])])
        room = SimpleNamespace(index=10, persistent=False, instances=[Instance(0, 0, 20, 100005)])
        project = SimpleNamespace(rooms=[room], objects=[root, wave, intro, rain, child, prize])
        arenas = find_arenas(project)
        self.assertEqual(arenas[0].successor.moving, (23,))
        self.assertEqual(arenas[0].successor.blocked, (22, 24))
        self.assertEqual(arenas[0].successor.rewards, ((25, "rewardNumber"),))
        self.assertIn("random_get_seed()", arena_slot_code(arenas, 923)["capture"])
        root.events[1].actions.append(Action(code="room_goto(30);"))
        self.assertIsNone(find_arenas(project)[0].successor)

    def test_alarm_boss_slot_restores_registered_state_after_restart(self):
        from types import SimpleNamespace
        from iwtoolkit.gm8.arena import _MOTION, arena_slot_code, find_arenas
        from iwtoolkit.models import Action, Event, GameObject, Instance

        actor_id, bar_id = 123456, 123457
        code_action = lambda code: Action(code=code)
        boss = GameObject(31, "object31", events=[
            Event(0, 0, [code_action("maxHP = 5; nowHP = maxHP; alarm[0] = 45;")]),
            Event(2, 0, [code_action("instance_create(x, y, shot); alarm[0] = 45;")]),
            Event(2, 1, [code_action("bar = instance_create(0, 0, meter); bar.image_xscale = 10;")]),
            Event(4, 0, [code_action("nowHP -= 1; noDamage = true; instance_create(x, y, reward);")]),
        ])
        shot = GameObject(32, "shot", events=[Event(0, 0, [code_action("image_speed = 0")])])
        room = SimpleNamespace(index=10, persistent=False, instances=[Instance(10, 20, 31, actor_id)])
        project = SimpleNamespace(rooms=[room], objects=[boss, shot, GameObject(33, "meter"), GameObject(34, "reward")])
        arenas = find_arenas(project)
        self.assertEqual(len(arenas), 1)
        self.assertEqual(arenas[0].projectiles, (32,))  # reward belongs to the clear path
        self.assertEqual(arenas[0].link_type, 33)

        identity = -1213889145
        code = cheats.init_state(cheats.CheatConfig()) + cheats.slot_step(
            0, "", False, True, None, "instance_create", (), slot_identity=identity,
            arena=arena_slot_code(arenas, identity),
        )

        class ArenaMachine(Machine):
            def actor(self, obj, instance_id, **values):
                self.instances[instance_id] = dict.fromkeys(_MOTION, 0) | {
                    "object_index": obj, "id": instance_id, "timeline_index": -1,
                } | values

            def get(self, key):
                if isinstance(key, tuple) and key[1] == "alarm":
                    return self.alarms.get((self._with_key, int(self.expr(key[2]))), -1)
                return super().get(key)

            def set(self, key, value):
                if isinstance(key, tuple) and key[1] == "alarm":
                    self.alarms[self._with_key, int(self.expr(key[2]))] = value
                else:
                    super().set(key, value)

            def call(self, name, args):
                if name == "random_get_seed":
                    return self.seed
                if name in ("randomize", "random_set_seed"):
                    self.seed = args[0] if args else 129
                    return 0
                if name == "room_restart":
                    self.instances = {0: self.instances[0]}
                    self.actor(31, actor_id, maxHP=5, nowHP=5)
                    self.alarms = {(actor_id, 0): 45}
                    return 0
                if name == "instance_create" and args[-1] == 32:
                    instance_id = 200000 + len(self.instances)
                    self.actor(32, instance_id, x=args[0], y=args[1])
                    return instance_id
                if name == "variable_local_set" and getattr(self, "_with_key", None) in self.instances:
                    self.instances[self._with_key][args[0]] = args[1]
                return super().call(name, args)

        m = ArenaMachine(zero_uninit=True)
        m.seed = 731
        m.alarms = {(actor_id, 0): 8, (actor_id, 4): 31}
        m.actor(31, actor_id, maxHP=5, nowHP=2, noDamage=1, bar=bar_id, x=250, y=150)
        m.actor(33, bar_id, image_xscale=4)
        m.actor(32, 142000, x=91.25, y=78, speed=4, direction=170)
        m.actor(32, 142001, x=253, y=26, speed=8, direction=300)
        m.pressed = {m.values["vk_f7"]}
        m.run(code)
        saved = m.files["iw_sl\\s1.txt"]
        self.assertIn("87101 ", saved)
        m.seed = 45
        m.pressed = {m.values["vk_f8"]}
        m.run(code)
        self.assertEqual(m.values["global.__iw_sl_load_result"], 1)
        self.assertEqual(m.instances[actor_id]["nowHP"], 5)
        m.pressed.clear()
        m.run(code)
        m.run(code)
        self.assertEqual(m.values["global.__iw_sl_load_result"], 1)  # wait for the native HP bar
        new_bar = bar_id + 100
        m.actor(33, new_bar, image_xscale=10)
        m.instances[actor_id]["bar"] = new_bar
        m.run(code)
        self.assertEqual(m.values["global.__iw_sl_load_result"], 7)
        self.assertEqual(m.seed, 731)
        self.assertEqual(m.instances[actor_id]["nowHP"], 2)
        self.assertEqual(m.instances[actor_id]["noDamage"], 1)
        self.assertEqual(m.instances[actor_id]["bar"], new_bar)
        self.assertEqual(m.instances[new_bar]["image_xscale"], 4)
        self.assertEqual(m.alarms[actor_id, 0], 8)
        self.assertEqual(m.alarms[actor_id, 4], 31)
        self.assertEqual(sorted(
            (ob["x"], ob["y"], ob["speed"], ob["direction"]) for ob in m.instances.values()
            if ob.get("object_index") == 32), [(91.25, 78, 4, 170), (253, 26, 8, 300)])

        m.pressed = {m.values["vk_f8"]}
        m.held = {m.values["vk_shift"]}
        m.run(code)
        m.pressed.clear()
        m.run(code)
        new_bar += 1
        m.actor(33, new_bar, image_xscale=10)
        m.instances[actor_id]["bar"] = new_bar
        m.run(code)
        self.assertEqual(m.values["global.__iw_sl_load_result"], 7)
        self.assertEqual(m.instances[actor_id]["nowHP"], 2)
        self.assertEqual(m.seed, 129)
        m.held.clear()

        # An older position-only slot still loads, but cannot report an arena restore.
        m.files["iw_sl\\s1.txt"] = saved.split("87101")[0]
        m.pressed = {m.values["vk_f8"]}
        m.run(code)
        self.assertEqual(m.values["global.__iw_sl_load_result"], 6)
        m.files["iw_sl\\s1.txt"] = saved.replace(str(identity), str(identity + 1))
        m.run(code)
        self.assertEqual(m.values["global.__iw_sl_load_result"], 5)

    def test_native_air_jump_is_kept_and_generic_jump_respects_gravity(self):
        from iwtoolkit.gm8.patcher import native_jump_patch
        native = b"if (djump == 1) or infinite { vspeed = -jump2 * check; }"
        self.assertIn(b"if (djump == 1) or (infinite || iw_allow_air_jump)", native_jump_patch(native))
        self.assertIsNone(native_jump_patch(b"if (djump == 1) { vspeed = -8; }"))

        cfg = cheats.CheatConfig(inf_jump=True)
        m = Machine(zero_uninit=True)
        m.values.update(gravity=-0.4, gravity_direction=270)
        m.pressed = {m.values["vk_shift"]}
        m.run(cheats.init_state(cfg) + cheats.player_step(cfg))
        self.assertEqual(m.values["vspeed"], 8.5)
        m.values["vspeed"] = 0
        m.run(cheats.player_step(cfg, native_jump=True))
        self.assertEqual(m.values["vspeed"], 0)

    def test_live_practice_options_survive_native_restart(self):
        config = CheatConfig(god=False)
        step = cheats.main_step(config, 0, native=False, slot_identity=123)
        before = Machine()
        before.files["save1.dat"] = "native checkpoint"
        before.files["iw_sl\\cmd.txt"] = "\n".join(map(str, (
            1, 1, 1, 7, 1, 0, 1, 1, 0, 0, 0, 3, 1, 0, -1, -1, -1, -1, -1, -1, 9,
        ))) + "\n"
        for _ in range(5):
            before.run(step)
        self.assertIn("iw_sl\\settings.txt", before.files)
        before.pressed = {45}  # Insert changes unlimited jump in-game.
        before.run(step)

        after = Machine()
        after.files.update(before.files)
        after.run(step)
        for name, value in (("god", 1), ("hp_max", 7), ("hp", 7), ("jump", 0),
                            ("rapid", 1), ("rf_int", 9), ("speed_idx", 3)):
            self.assertEqual(after.values["global.__iw_" + name], value)
        self.assertEqual(after.values["room_speed"], 100)
        self.assertEqual(after.files["save1.dat"], "native checkpoint")

        new_config = Machine()
        new_config.files.update(after.files)
        new_config.run(cheats.main_step(CheatConfig(god=False, hp_max=2), 0, native=False, slot_identity=123))
        self.assertEqual(new_config.values["global.__iw_hp_max"], 2)

    def test_every_toggle_hp_and_speed(self):
        machine = self.machine(god=False)
        for key, variable in ((112, "god"), (45, "jump"), (35, "rapid"),
                              (114, "reveal"), (120, "hud"), (123, "timer")):
            old = machine.values["global.__iw_" + variable]
            self.press(machine, key)
            self.assertEqual(machine.values["global.__iw_" + variable], not old)
        self.press(machine, 121, shift=True)
        self.assertEqual(machine.values["global.__iw_hit_on"], 1)
        for hp in (3, 5, 10, 20, 0):
            self.press(machine, 112, shift=True)
            self.assertEqual(machine.values["global.__iw_hp_max"], hp)
        self.press(machine, 114, shift=True)
        self.assertEqual(machine.values["global.__iw_tp_on"], 0)
        for expected in (25, 12, 12):
            self.press(machine, 116)
            self.assertEqual(machine.values["room_speed"], expected)
        for expected in (25, 50, 100, 200, 200):
            self.press(machine, 117)
            self.assertEqual(machine.values["room_speed"], expected)
        self.press(machine, 116, shift=True)
        self.assertEqual(machine.values["room_speed"], 50)
        machine.values.update({"global.__iw_hits": 9, "global.__iw_hp": 1})
        self.press(machine, 121)
        self.assertEqual(machine.values["global.__iw_hits"], 0)
        self.press(machine, 123, shift=True)
        self.assertEqual(machine.values["global.__iw_t_total"], 0)

    def test_default_and_low_room_speed_and_same_room_restart(self):
        for fps in (5, 10, 30, 50, 60):
            machine = self.machine()
            machine.values["room_speed"] = fps
            machine.run(cheats.hotkeys())
            self.assertEqual(machine.values["room_speed"], fps)
            self.assertEqual(machine.values["global.__iw_base_speed"], fps)
            self.press(machine, 116)
            self.assertEqual(machine.values["room_speed"], max(1, round(fps * .5)))
            # Model the injected Room Start tail after the game's native speed reset.
            machine.values.update(room_speed=fps)
            machine.run("global.__iw_speed_room = -1; global.__iw_applied_speed = -1;")
            machine.pressed = set()
            machine.run(cheats.hotkeys())
            self.assertEqual(machine.values["room_speed"], max(1, round(fps * .5)))

    def test_speed_shift_chords_do_not_jump(self):
        for key in (112, 114, 116, 117, 121, 123):
            machine = self.machine(inf_jump=True)
            machine.pressed = {16}
            machine.held = {16, key}
            machine.run(cheats.player_step(CheatConfig()))
            self.assertEqual(machine.values["vspeed"], 0)

    def test_jump_uses_native_binding_and_shoot_does_not_jump(self):
        machine = self.machine(inf_jump=True)
        machine.values["global.button3"] = 16  # Emperor: Shift jumps, Z shoots.
        machine.pressed = {90}
        machine.run(cheats.player_step(CheatConfig()))
        self.assertEqual(machine.values["vspeed"], 0)
        machine.pressed = {16}
        machine.run(cheats.player_step(CheatConfig()))
        self.assertEqual(machine.values["vspeed"], -8.5)
        machine.values.update({"global.button3": 88, "global.grav": -1, "vspeed": 0})
        machine.pressed = {88}
        machine.run(cheats.player_step(CheatConfig()))
        self.assertEqual(machine.values["vspeed"], 8.5)
        machine.values.pop("global.grav")
        machine.values.update({"global.reverse": 1, "vspeed": 0})  # Migican's gravity convention
        machine.run(cheats.player_step(CheatConfig()))
        self.assertEqual(machine.values["vspeed"], 8.5)

    def test_practice_input_nudge_and_jump_cancel(self):
        class ControlledPlayer(Machine):
            def call(self, name, args):
                if name == "place_free":
                    return args[0] != 102
                if name == "playerJump":
                    self.values["vspeed"] = -8.0
                    return 0
                if name == "playerVJump":
                    self.values["vspeed"] *= 0.45
                    return 0
                return super().call(name, args)

        settings = cheats.InputSettings(nudge=True, jump_cancel=True)
        cfg = CheatConfig(inputs=settings)
        machine = ControlledPlayer()
        machine.values.update(id=100001, bbox_left=95, bbox_right=105, frozen=0, xprevious=100)
        machine.run(cheats.init_state(cfg))
        step = cheats.player_step(cfg, check_frozen=True, nudge_blocks=(),
                                  jc_actions=("keyboard_check(16)", "keyboard_check_pressed(16)",
                                              "playerJump();", "playerVJump();", False))
        machine.pressed = {68}
        machine.run(step)
        self.assertEqual((machine.values["x"], machine.values["xprevious"]), (101, 101))
        # A solid collision restores x from xprevious in the same frame.
        machine.values["x"] = machine.values["xprevious"]
        machine.run(step)
        self.assertEqual((machine.values["x"], machine.values["xprevious"]), (101, 101))
        machine.pressed = {65}
        machine.run(step)
        self.assertEqual((machine.values["x"], machine.values["xprevious"]), (100, 100))
        machine.pressed = {86}
        machine.held = {16}
        machine.run(step)
        self.assertAlmostEqual(machine.values["vspeed"], -3.6)
        machine.values["vspeed"] = 0
        machine.pressed.add(16)
        machine.run(step)
        self.assertEqual(machine.values["vspeed"], 0)
        machine.values["vspeed"] = -3.6
        machine.pressed.clear()
        machine.run(step)
        self.assertAlmostEqual(machine.values["vspeed"], -3.6)
        machine.run(step)
        self.assertAlmostEqual(machine.values["vspeed"], -3.6)
        with self.assertRaises(ValueError):
            cheats.InputSettings(aliases=((65, 37),), nudge=True)

    def test_nudge_keeps_native_keys_and_injects_only_unbound_directions(self):
        class NudgePlayer(Machine):
            def call(self, name, args):
                if name == "ord":
                    return ord(args[0])
                return super().call(name, args)

        default = CheatConfig(inputs=cheats.InputSettings(nudge=True))
        rebound = CheatConfig(inputs=cheats.InputSettings(nudge=True, nudge_left=74, nudge_right=76))
        for left, right, x_move, speed_move in (
            ("ord('A')", 'ord("D")', "x -= 1;", "hspeed += 1;"),
            ("65", "68", "x -= 1;", "hspeed += 1;"),
            ("65", "68", "x = (x - 1);", "hspeed = (hspeed + 1);"),
        ):
            with self.subTest(left=left, right=right, x_move=x_move):
                native_left = f"if (keyboard_check_pressed({left})) {x_move}"
                movement = "if (!place_free(x + hspeed, y)) hspeed = 0;\n" + native_left
                helper = Script(1, "move_player", f"if (keyboard_check_pressed({right})) {{ {speed_move} }}")
                player = GameObject(2, "player", events=[Event(3, 1, [Action("move_player();")])])
                project = SimpleNamespace(objects=[player], scripts=[helper])
                blocks = cheats.pixel_nudge_blocks(project, movement, player=player)
                self.assertNotIn("iw_dx", cheats.player_step(default, nudge_blocks=blocks))

                blocks = cheats.pixel_nudge_blocks(project, movement)
                step = cheats.player_step(default, nudge_blocks=blocks)
                machine = NudgePlayer()
                machine.values.update(bbox_left=95, bbox_right=105, xprevious=100)
                machine.run(cheats.init_state(default))
                # The static evaluator accepts double-quoted GML strings.
                executable_left = native_left.replace("'", '"')
                machine.pressed = {65}
                machine.run(executable_left + step)
                self.assertEqual(machine.values["x"], 99)
                machine.pressed = {68}
                machine.run(executable_left + step)
                self.assertEqual(machine.values["x"], 100)

                blocks = cheats.pixel_nudge_blocks(project, movement, player=player)
                step = cheats.player_step(rebound, nudge_blocks=blocks)
                self.assertIn("keyboard_check_pressed(74)", step)
                self.assertIn("keyboard_check_pressed(76)", step)

    def test_nudge_respects_solid_geometry_and_explicit_non_solid_walls(self):
        class WalledPlayer(Machine):
            def call(self, name, args):
                if name == "place_free":
                    return args[0] != 102
                if name == "place_meeting":
                    return args[2] == 2
                return super().call(name, args)

        project = SimpleNamespace(objects=[GameObject(1, "wall", solid=True), GameObject(2, "wall"),
                                           GameObject(3, "obj_block")], scripts=[])
        config = CheatConfig(inputs=cheats.InputSettings(nudge=True))
        native = "if (!place_free(x + hspeed, y) || place_meeting(x + hspeed, y, obj_block)) hspeed = 0;"
        blocks = cheats.pixel_nudge_blocks(project, native)
        self.assertEqual(blocks, (3,))
        code = cheats.player_step(config, nudge_blocks=blocks)
        self.assertIn("place_meeting(x + iw_dx, y, 3)", code)
        self.assertNotIn("place_meeting(x + iw_dx, y, 2)", code)

        machine = WalledPlayer()
        machine.values.update(bbox_left=95, bbox_right=105, xprevious=100)
        machine.run(cheats.init_state(config))
        machine.pressed = {68}
        machine.run(code)
        self.assertEqual((machine.values["x"], machine.values["xprevious"]), (101, 101))
        machine.run(code)
        self.assertEqual((machine.values["x"], machine.values["xprevious"]), (101, 101))

    def test_practice_input_settings_bunny_hop(self):
        settings = cheats.InputSettings(**json.loads('{"nudge": true, "jump_cancel": true}'))
        self.assertFalse(settings.bunny_hop)
        self.assertEqual(settings.bunny_hop_key, ord("B"))
        for options in ({"bunny_hop": 1}, {"bunny_hop_key": 500}, {"bunny_hop_key": 17},
                        {"bunny_hop_key": 65}, {"bunny_hop_key": 68}, {"bunny_hop_key": 86},
                        {"aliases": ((66, 37),)}, {"aliases": ((37, 66),)}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                cheats.InputSettings(**({"bunny_hop": True} | options))

    def test_practice_routes_use_one_hop_and_inherited_collisions(self):
        collision = Event(4, 9, [Action(code="if (!place_free(x, y+vspeed)) vspeed = 0;")])
        parent = GameObject(1, "parent", events=[collision])
        player = GameObject(2, "player", parent_index=1)
        objects = [parent, player, GameObject(3, "obj_wall"), GameObject(4, "block"),
                   GameObject(5, "par_solid"), GameObject(6, "wall", solid=True)]
        project = SimpleNamespace(objects=objects, scripts=[])
        step = "playerMove();"
        self.assertIsNone(cheats.pixel_nudge_blocks(project, step))
        self.assertEqual(cheats.pixel_nudge_blocks(project, step, player=player), (3, 4, 5))
        self.assertTrue(cheats.standard_jump(step, project=project, player=player))
        project.scripts = [Script(0, "playerMove", "if (PLACE_MEETING(x, y+vspeed, 3)) vspeed = 0;")]
        self.assertEqual(cheats.pixel_nudge_blocks(project, step), (3, 4, 5))
        self.assertTrue(cheats.standard_jump(step, project=project))
        collision.actions[0].code = "resolveFloor();"
        project.scripts = [Script(0, "resolveFloor", "if (!place_free(x, y+vspeed)) vspeed = 0;")]
        self.assertTrue(cheats.standard_jump(step, project=project, player=player))

    def test_practice_routes_match_native_buttons_and_cut(self):
        scripts = [Script(10, "scrButtonCheck", ""), Script(11, "scrButtonCheckPressed", ""),
                   Script(12, "scrPlayerJump", "vspeed = -8.5;"), Script(13, "scrVPlayerJump", ""),
                   Script(14, "scrPlayerVJump", "vspeed = (vspeed * 0.45);"),
                   Script(15, "script_kid_jumps2", "vspeed = -8.5;"),
                   Script(16, "script_kid_vjump2", "vspeed *= 0.45;")]
        project = SimpleNamespace(scripts=scripts, objects=[], source=SimpleNamespace(engine="gms_loose"))
        step = """
        if (!dashing) {
            if ((scrButtonCheckPressed(global.jumpButton) ? (!instance_exists(92)) : 0)) {
                if (global.variant) scrVPlayerJump(); else scrPlayerJump();
            }
            if (scrButtonCheckReleased(global.jumpButton)) {
                if (ready) { scrPlayerVJump(); }
            }
        }
        """
        self.assertEqual(cheats.jump_cancel_actions(project, step),
                         ("scrButtonCheck(global.jumpButton)", "scrButtonCheckPressed(global.jumpButton)",
                          scripts[2], scripts[4], True))
        self.assertEqual(cheats.jump_cancel_actions(project, step, numeric_scripts=True)[:2],
                         ("script_execute(10, global.jumpButton)", "script_execute(11, global.jumpButton)"))
        self.assertEqual(cheats.jump_cancel_actions(project, step.replace("scrPlayerJump();", "script_execute(12);"))[2],
                         scripts[2])
        step = "if keyboard_check_pressed(16) script_kid_jumps2();"
        self.assertEqual(cheats.jump_cancel_actions(project, step)[2:4], (scripts[5], scripts[6]))
        scripts[5].code = "if (keyboard_check_pressed(16)) vspeed = -8.5;"
        self.assertIsNone(cheats.jump_cancel_actions(project, step))

    def test_practice_routes_match_bcheck_jump_and_release(self):
        for held, pressed, released, jump, cut in (
            ("scr_bcheck", "scr_bcheck_pressed", "scr_bcheck_released", "scr_jump", "scr_jump_release"),
            ("scrBCheck", "scrBCheckPressed", "scrBCheckReleased", "scrJump", "scrJumpRelease"),
        ):
            with self.subTest(jump=jump):
                scripts = [Script(10, held, ""), Script(11, pressed, ""), Script(12, released, ""),
                           Script(13, jump, "vspeed = -8;"), Script(14, cut, "vspeed *= 0.5;")]
                project = SimpleNamespace(scripts=scripts, objects=[], source=SimpleNamespace(engine="gms_loose"))
                press = f"if ({pressed}(global.jumpButton)) {jump}();"
                release = f"if ({released}(global.jumpButton)) {cut}();"
                self.assertEqual(cheats.jump_cancel_actions(project, press + release),
                                 (f"{held}(global.jumpButton)", f"{pressed}(global.jumpButton)",
                                  scripts[3], scripts[4], False))
                self.assertEqual(cheats.jump_cancel_actions(project, press, numeric_scripts=True),
                                 ("script_execute(10, global.jumpButton)", "script_execute(11, global.jumpButton)",
                                  scripts[3], scripts[4], False))
                scripts[4].code = "image_speed = 0;"
                self.assertIsNone(cheats.jump_cancel_actions(project, press + release))

    def test_custom_input_pairs_drive_jump_cancel_and_bunny_hop(self):
        class ScriptedPlayer(Machine):
            def call(self, name, args):
                if name == "place_free":
                    return args[1] != 201
                if name == "script_execute":
                    if args[0] in (12, 13, 14):
                        self.asserted_key = args[1]
                        return False
                    return self.run(scripts[args[0] - 10].code)
                return super().call(name, args)

        config = CheatConfig(inputs=cheats.InputSettings(jump_cancel=True, bunny_hop=True))
        for pressed, released, held, key in (
            ("input_check_pressed", "input_check_released", None, "4"),
            ("scrButtonCheckPressed", "scrButtonCheckReleased", "scrButtonCheck", "global.jumpButton"),
        ):
            with self.subTest(pressed=pressed):
                scripts = [Script(10, "player_try_jump", "vspeed = -8;"),
                           Script(11, "player_release_jump", "vspeed = max(vspeed, -3.6);"),
                           Script(12, pressed, ""), Script(13, released, "")]
                if held:
                    scripts.append(Script(14, held, ""))
                project = SimpleNamespace(scripts=scripts, objects=[], source=SimpleNamespace(engine="gms_loose"))
                press = f"if ({pressed.upper()}({key})) player_try_jump();"
                release = f"if ({released}({key})) player_release_jump();"
                self.assertIsNone(cheats.jump_cancel_actions(project, press + release.replace(key, "7")))
                self.assertIsNone(cheats.jump_cancel_actions(project, press + release.replace(released, "otherReleased")))
                route = cheats.jump_cancel_actions(project, press + release, numeric_scripts=True)
                held_call, pressed_call, jump, cut, dash_guard = route
                self.assertEqual((jump, cut), tuple(scripts[:2]))
                self.assertEqual(held_call, f"script_execute(14, {key})" if held else None)
                self.assertEqual(pressed_call, f"script_execute(12, {key})")
                actions = (held_call, pressed_call, "script_execute(10);", "script_execute(11);", dash_guard)

                machine = ScriptedPlayer()
                machine.run(cheats.init_state(config))
                machine.values["global.jumpButton"] = 4
                machine.pressed = {config.inputs.jump_cancel_key}
                machine.run(cheats.player_step(config, jc_actions=actions, phase="step"))
                self.assertEqual(machine.values["vspeed"], -3.6)
                self.assertEqual(machine.asserted_key, 4)

                bh = cheats.player_step(config, jc_actions=actions, phase="end_step")
                machine.values["vspeed"] = 0
                machine.pressed.clear()
                machine.held = {config.inputs.bunny_hop_key}
                machine.run(bh)
                self.assertEqual(machine.values["vspeed"], -8)
                machine.held.clear()
                machine.released = {config.inputs.bunny_hop_key}
                machine.run(bh)
                self.assertEqual(machine.values["vspeed"], -3.6)

    def test_try_jump_release_pair_drives_jump_cancel_and_bunny_hop(self):
        class ScriptedPlayer(Machine):
            def call(self, name, args):
                if name == "place_free":
                    return args[1] != 201
                if name == "script_execute":
                    return self.run(scripts[args[0] - 10].code)
                return super().call(name, args)

        config = CheatConfig(inputs=cheats.InputSettings(jump_cancel=True, bunny_hop=True))
        for prefix in ("player_", "scr_", "scr_actor_", "controller_", ""):
            with self.subTest(prefix=prefix):
                jump, release = f"{prefix}try_jump", f"{prefix}release_jump"
                scripts = [Script(10, jump, "vspeed = -8;"),
                           Script(11, release, "vspeed = max(vspeed, -3.6);")]
                project = SimpleNamespace(scripts=scripts, objects=[], source=SimpleNamespace(engine="gms_loose"))
                native = (f"if (keyboard_check_pressed(vk_shift)) {{ {jump}(); }} "
                          f"if (keyboard_check_released(vk_shift)) {{ {release}(); }}")
                routes = cheats.jump_cancel_actions(project, native, numeric_scripts=True)
                held, pressed, start, stop, dash_guard = routes
                self.assertEqual((start, stop), tuple(scripts))
                self.assertIsNone(cheats.jump_cancel_actions(
                    project, native.replace("released(vk_shift)", "released(vk_space)"),
                ))
                actions = (held, pressed, f"script_execute({start.index});",
                           f"script_execute({stop.index});", dash_guard)
                machine = ScriptedPlayer()
                machine.run(cheats.init_state(config))
                machine.pressed = {config.inputs.jump_cancel_key}
                machine.run(cheats.player_step(config, jc_actions=actions, phase="step"))
                self.assertEqual(machine.values["vspeed"], -3.6)

                bh = cheats.player_step(config, jc_actions=actions, phase="end_step")
                machine.values["vspeed"] = 0
                machine.pressed.clear()
                machine.held = {config.inputs.bunny_hop_key}
                machine.run(bh)
                self.assertEqual(machine.values["vspeed"], -8)
                machine.held.clear()
                machine.released = {config.inputs.bunny_hop_key}
                machine.run(bh)
                self.assertEqual(machine.values["vspeed"], -3.6)

    def test_practice_routes_find_internal_gate_and_inline_release(self):
        jump = Script(1, "playerJump", """
        if (!keyboard_check_pressed(ord('P'))) {
            if (keyboard_check_pressed(global.jumpbutton)) vspeed = -8.5;
        }
        """)
        move = Script(2, "playerMove", """
        playerJump();
        if (keyboard_check_released(global.jumpbutton)) {
            if (yflag*vspeed < 0) { vspeed *= 0.45; }
        }
        """)
        player = GameObject(4, "player", parent_index=3)
        parent = GameObject(3, "parent", events=[Event(3, 0, [Action(code="playerMove();")])])
        project = SimpleNamespace(scripts=[jump, move], objects=[parent, player],
                                  source=SimpleNamespace(engine="gm80"))
        self.assertEqual(cheats.jump_cancel_actions(project, "event_inherited();", player=player),
                         ("keyboard_check(global.jumpbutton)", "keyboard_check_pressed(global.jumpbutton)",
                          jump, "if (yflag*vspeed < 0) { vspeed = vspeed * 0.45; }", False))
        project.source.engine = "gms_loose"
        self.assertIsNone(cheats.jump_cancel_actions(project, "event_inherited();", player=player))

    def test_bunny_hop_lands_repeats_and_releases_for_both_gravities(self):
        class BunnyPlayer(Machine):
            released = set()
            floor = None
            block_floor = None
            jump_direction = 1

            def call(self, name, args):
                if name == "keyboard_check_released":
                    return args[0] in self.released
                if name == "place_free":
                    return args[1] != self.floor
                if name == "place_meeting":
                    return (args[1], args[2]) == self.block_floor
                if name == "playerJump":
                    self.values["vspeed"] = -8 * self.jump_direction
                    return 0
                if name == "playerVJump":
                    self.values["vspeed"] *= 0.45
                    return 0
                return super().call(name, args)

        config = CheatConfig(inputs=cheats.InputSettings(bunny_hop=True))
        step = cheats.player_step(config, check_frozen=True, nudge_blocks=(7,),
                                  jc_actions=("keyboard_check(16)", "keyboard_check_pressed(16)",
                                              "playerJump();", "playerVJump();", True),
                                  frozen_exists='variable_local_exists("frozen")',
                                  platform_exists='variable_local_exists("onPlatform")', phase="end_step")
        for direction, ground in ((1, "solid"), (-1, "block"), (1, "platform")):
            with self.subTest(direction=direction, ground=ground):
                machine = BunnyPlayer()
                machine.jump_direction = direction
                machine.values.update(gravity=0.4, gravity_direction=270 if direction == 1 else 90)
                machine.run(cheats.init_state(config))
                machine.held = {66}
                machine.values["vspeed"] = 2 * direction
                machine.run(step)
                self.assertEqual(machine.values["vspeed"], 2 * direction)
                if ground == "solid":
                    machine.floor = 200 + direction
                elif ground == "block":
                    machine.block_floor = (200 + direction, 7)
                else:
                    machine.values["onPlatform"] = 1
                for key in (16, 17):
                    machine.held.add(key)
                    machine.run(step)
                    self.assertEqual(machine.values["vspeed"], 2 * direction)
                    machine.held.remove(key)
                for guard in ("frozen", "global.frozen", "dashing"):
                    machine.values[guard] = 1
                    machine.run(step)
                    self.assertEqual(machine.values["vspeed"], 2 * direction)
                    machine.values[guard] = 0
                machine.run(step)
                self.assertEqual(machine.values["vspeed"], -8 * direction)
                self.assertEqual(machine.values["global.__iw_bh_active"], 1)
                machine.values["vspeed"] = -4 * direction
                machine.run(step)
                self.assertEqual(machine.values["vspeed"], -4 * direction)
                machine.values["vspeed"] = 0
                machine.run(step)
                self.assertEqual(machine.values["vspeed"], -8 * direction)
                machine.held.clear()
                machine.released = {66}
                machine.run(step)
                self.assertAlmostEqual(machine.values["vspeed"], -3.6 * direction)
                self.assertEqual(machine.values["global.__iw_bh_active"], 0)
                machine.run(step)
                self.assertAlmostEqual(machine.values["vspeed"], -3.6 * direction)

    def test_dynamic_native_speed_is_scaled_at_end_step(self):
        machine = self.machine()
        self.press(machine, 116)
        machine.values["room_speed"] = 75  # Noesis native Step writes 50/75.
        machine.run(cheats.speed_tail(CheatConfig()))
        self.assertEqual(machine.values["global.__iw_base_speed"], 75)
        self.assertEqual(machine.values["room_speed"], 38)
        self.press(machine, 117, shift=True)
        self.assertEqual(machine.values["room_speed"], 75)

    def test_ctrl_preserves_native_key_without_toggling_trainer(self):
        machine = self.machine()
        machine.held = {17}
        machine.pressed = {114}
        machine.run(cheats.main_step(CheatConfig(), 0, native=False))
        self.assertFalse(machine.values["global.__iw_reveal"])

    def test_death_hp_cooldown_and_hit_counter(self):
        machine = self.machine(hit_count=True, hp_max=3)
        code = cheats.death_guard(CheatConfig(hit_count=True, hp_max=3)) + "native_death = 1;"
        for hit, hp in ((1, 2), (2, 1), (3, 0)):
            machine.values["global.__iw_hit_cd"] = 0
            machine.run(code)
            self.assertEqual(machine.values["global.__iw_hits"], hit)
            self.assertEqual(machine.values["global.__iw_hp"], hp)
            if hit < 3:
                self.assertNotIn("native_death", machine.values)
                machine.run(code)
                self.assertEqual(machine.values["global.__iw_hits"], hit)
        self.assertEqual(machine.values["native_death"], 1)

    def test_timer_wrap_and_room_navigation_boundaries(self):
        machine = self.machine(timer=True)
        for n in range(9):
            machine.values["room"] = 10 + n % 3
            machine.run(cheats.hotkeys())
        self.assertEqual(machine.values["global.__iw_t_cnt"], 8)
        self.assertEqual(len(machine.arrays), 15)  # 10 slot labels, 5 split entries
        machine.run(cheats.overlay(CheatConfig(), pro=False))
        machine.values["room"] = 10
        self.press(machine, 33)
        self.assertEqual(machine.values["room"], 10)
        self.press(machine, 34)
        self.assertEqual(machine.values["room"], 11)

    def test_boot_position_is_ready_before_deferred_room_create(self):
        machine = self.machine()
        original_call = machine.call
        pending = []
        def call(name, args):
            if name == "room_goto": pending.append(args[0]); return 0
            return original_call(name, args)
        machine.call = call
        config = CheatConfig(start_room=12, start_x=456, start_y=234)
        code = cheats.gm8_boot_warp(config, 0)
        for _ in range(3): machine.run(code)
        self.assertEqual(pending, [12])
        self.assertEqual(machine.values["room"], 10)
        self.assertEqual((machine.values["global.__iw_save_room"], machine.values["global.__iw_save_x"],
                          machine.values["global.__iw_save_y"], machine.values["global.__iw_pp"]),
                         (12, 456, 234, 1))

    def test_rapid_fire_hold_z_and_end_toggle(self):
        machine = self.machine(rapid_fire=False)
        shots = []
        original_call = machine.call
        def call(name, args):
            if name == "playerShoot":
                shots.append(1)
                return 0
            return original_call(name, args)
        machine.call = call
        code = cheats.player_step(CheatConfig(), "playerShoot();")
        # Toggle ON via End without toggling reveal
        self.press(machine, 35)
        self.assertEqual(machine.values["global.__iw_rapid"], 1)
        self.assertEqual(machine.values["global.__iw_reveal"], 0)
        # Frame 0: initial press (native game fires, rapid fire should NOT double-fire)
        machine.held = {90}
        machine.pressed = {90}
        machine.run(code)
        self.assertEqual(len(shots), 0)
        # Holding Z for 8 more frames -> fires at frame 4 and frame 8
        machine.pressed = set()
        for _ in range(8):
            machine.run(code)
        self.assertEqual(len(shots), 2)
        # Release Z -> resets cooldown
        machine.held = set()
        machine.run(code)
        self.assertEqual(machine.values["global.__iw_rf_cd"], 4)
        # Rebound shoot key (global.button4 = 88) follows native key
        machine.values["global.button4"] = 88
        machine.held = {90}
        for _ in range(8):
            machine.run(code)
        self.assertEqual(len(shots), 2)
        machine.held = {88}
        for _ in range(4):
            machine.run(code)
        self.assertEqual(len(shots), 3)

        machine.values["global.button4"] = [88, 90]
        machine.held = {90}
        machine.pressed = set()
        for _ in range(4):
            machine.run(code)
        self.assertEqual(len(shots), 4)
        self.assertTrue(all(isinstance(args[0], (int, float)) for name, args in machine.calls
                            if name in ("keyboard_check", "keyboard_check_pressed")))

    def test_gm8_zero_uninitialized_vars_mode(self):
        """Simulate GM8.0 error_flags=1 (Emperor): variable_global_exists() always True, unset globals = 0."""
        cfg = CheatConfig(god=True, hit_count=True, hp_max=5, inf_jump=True, rapid_fire=True, reveal=False, sl_state=True)
        machine = Machine(zero_uninit=True)
        shots = []
        orig_call = machine.call
        def call(name, args):
            if name == "playerShoot":
                shots.append(1); return 0
            return orig_call(name, args)
        machine.call = call
        # Emperor native keys: Shift=16 jumps, Z=90 shoots
        machine.values["global.button3"] = 16
        machine.values["global.button4"] = 90
        machine.run(cheats.main_step(cfg, 0, native=False))
        # Must NOT drop to 0x / 1fps! Must initialize god, hit_on, hp, tp_on, speed=1, sl_slot=1!
        self.assertEqual(machine.values["global.__iw_ready"], 1)
        self.assertEqual(machine.values["global.__iw_god"], 1)
        self.assertEqual(machine.values["global.__iw_hit_on"], 1)
        self.assertEqual(machine.values["global.__iw_hp_max"], 5)
        self.assertEqual(machine.values["global.__iw_tp_on"], 1)
        self.assertEqual(machine.values["global.__iw_speed_idx"], 2)
        self.assertEqual(machine.values["global.__iw_speed"], 1)
        self.assertEqual(machine.values["room_speed"], 50)
        self.assertEqual(machine.values["global.__iw_sl_slot"], 1)
        # Infinite jump works on Shift (not overwritten by unset global.jumpbutton=0!)
        machine.pressed = {16}
        machine.run(cheats.player_step(cfg, "playerShoot();"))
        self.assertEqual(machine.values["vspeed"], -8.5)
        # Rapid fire works on Z (not overwritten by unset global.shootbutton=0!)
        machine.pressed = set()
        machine.held = {90}
        for _ in range(4):
            machine.run(cheats.player_step(cfg, "playerShoot();"))
        self.assertEqual(len(shots), 1)
        # Death hit counter works under error_flags=1!
        machine.run(cheats.death_guard(cfg))
        self.assertEqual(machine.values["global.__iw_hits"], 1)
        self.assertEqual(machine.values["global.__iw_hp"], 4)
        # F7 saves both txt and png screenshot; F11 draw succeeds with zero type errors!
        machine.pressed = {118}
        machine.held = set()
        machine.run(cheats.main_step(cfg, 0, native=False))
        self.assertIn("iw_sl\\s1.txt", machine.files)
        self.assertNotIn("iw_sl\\s1.png", machine.files)
        machine.pressed = {122}
        machine.run(cheats.main_step(cfg, 0, native=False))
        machine.run(cheats.overlay(cfg, pro=False))
        self.assertEqual(machine.values["global.__iw_sl_ui"], 1)


def check_stack(test, compiled, version):
    """Check typed operand stacks at every CFG join, independent of decompilation."""
    insns = list(instructions(compiled.data, 0, len(compiled.data), version))
    by_address = {ins.address: ins for ins in insns}
    states = {}
    pending = [(0, ())]
    while pending:
        address, stack = pending.pop()
        if address in states:
            test.assertEqual(states[address], stack, f"stack join at {address}")
            continue
        states[address] = stack
        if address == len(compiled.data):
            test.assertEqual(stack, ())
            continue
        ins = by_address[address]
        stack = list(stack)
        def pop(expected):
            test.assertTrue(stack, f"underflow at {address}")
            test.assertEqual(stack.pop(), expected, f"type at {address}")
        op = ins.opcode
        if op in (0x84, 0xC0, 0xC2, 0xC3):
            if ins.type1 == 5 and ins.ref_type == 0:
                pop(2); pop(2)
            stack.append(2 if ins.type1 == 15 else ins.type1)
        elif op == 0x07:
            pop(ins.type1); stack.append(ins.type2)
        elif op == 0x45:
            if ins.ref_type == 0: pop(2); pop(2)
            pop(ins.type2)
        elif op in range(0x08, 0x11) or op == 0x15:
            pop(ins.type1); pop(ins.type2)
            order = (4, 2, 3, 0, 6, 5)
            stack.append(4 if op == 0x15 else max((ins.type1, ins.type2), key=order.index))
        elif op in (0x11, 0x12):
            pop(ins.type1); stack.append(ins.type1)
        elif op == 0xD9:
            for _ in range(ins.word & 65535): pop(5)
            stack.append(5)
        elif op == 0x9E: pop(5)
        elif op == 0x9D:
            test.assertEqual(stack, [])
            continue
        elif op in (0xB7, 0xB8): pop(4)
        elif op == 0xBA: pop(2)
        elif op not in (0xB6, 0xBB): raise AssertionError(op)
        if ins.target is not None:
            pending.append((ins.target, tuple(stack)))
        if op != 0xB6:
            pending.append((address + ins.size, tuple(stack)))


class GeneratedBytecode(unittest.TestCase):
    def test_all_features_have_balanced_typed_stacks(self):
        config = CheatConfig(hit_count=True, hp_max=5, inf_jump=True, reveal=True,
                             timer=True, hud=True, start_room=10, start_x=123, start_y=234,
                             start_tl_pos=400)
        for version in (14, 15, 16, 17):
            for gms2 in (False, True):
                form = SimpleNamespace(bytecode=version, variables=[], functions=[], strings=[], variable_counts=())
                symbols = Symbols(form)
                source = (cheats.main_step(config, 0, gui=gms2, controller=(1, "step"),
                                           phase_variables="instance" if gms2 else None,
                                           create_function="instance_create_depth" if gms2 else "instance_create")
                          + cheats.player_step(config, "playerShoot();") + cheats.world_draw(0)
                          + cheats.overlay(config, gui=gms2, camera=gms2, gms=True)
                          + cheats.death_guard(config, gms2=gms2))
                compiled = Assembler(symbols).compile(source)
                with self.subTest(bytecode=version, gms2=gms2):
                    check_stack(self, compiled, version)
                    refs = {ref.name: ref for ref, _, _ in compiled.references}
                    self.assertEqual((refs["timeline_running"].instance,
                                      refs["timeline_running"].variable_id), (SELF, -6))
                    for name in ("__iw_tl_lock", "__iw_lock_new", "__iw_save_ctl_value"):
                        self.assertIn(name, refs)
                    for ref in symbols.variables:
                        if ref.name.startswith("__iw_"):
                            self.assertEqual(ref.instance, GLOBAL)
                            self.assertGreaterEqual(ref.variable_id, 0)
    def test_practice_input_bytecode_stacks_and_presence_apis(self):
        from iwtoolkit.gms import snapshot

        config = CheatConfig(inputs=cheats.InputSettings(nudge=True, jump_cancel=True, bunny_hop=True))
        for version in (14, 15, 16, 17):
            with self.subTest(bytecode=version):
                if version < 16:
                    frozen = snapshot.presence(SELF, "frozen")
                    platform = snapshot.presence(SELF, "onPlatform")
                else:
                    frozen = 'variable_instance_exists(id, "frozen")'
                    platform = 'variable_instance_exists(id, "onPlatform")'
                step = cheats.player_step(config, check_frozen=True, frozen_exists=frozen, platform_exists=platform,
                                          nudge_blocks=(7,), jc_actions=("keyboard_check(16)", "keyboard_check_pressed(16)",
                                                                        "script_execute(1);", "script_execute(2);", True))
                if version < 16:
                    step = step.replace('variable_global_exists("frozen")', snapshot.presence(GLOBAL, "frozen"))
                    step = step.replace('variable_global_exists("frozen2")', snapshot.presence(GLOBAL, "frozen2"))
                    step = step.replace('variable_global_exists("grav")', snapshot.presence(GLOBAL, "grav"))
                    step = step.replace('variable_global_exists("reverse")', snapshot.presence(GLOBAL, "reverse"))
                form = SimpleNamespace(bytecode=version, variables=[], functions=[], strings=[], variable_counts=())
                compiled = Assembler(Symbols(form)).compile("with (10) {" + step + "}")
                check_stack(self, compiled, version)
                used = {ref.name for ref, _, _ in compiled.references}
                self.assertNotIn("variable_local_exists", used)
                self.assertEqual("variable_instance_exists" in used, version >= 16)
                self.assertIn("keyboard_check_released", used)
                self.assertIn("__iw_bh_active", used)
                self.assertNotIn("__iw_jc_actor", used)


class NativeRunnerSafety(unittest.TestCase):
    def test_foxwriting_requires_native_runner_for_gm8(self):
        dll = "FOXWriting.DLL"
        self.assertEqual(native_runner_dlls((rf"plugins\{dll}",)), (rf"plugins\{dll}",))
        script = Script(0, "init", f'external_define("{dll}", "fw_init", 0, 0, 0);')
        for engine in ("gm80", "gm81", "gms_data"):
            with self.subTest(engine=engine):
                project = Project(GameSource(Path("game.exe"), engine), "", "", scripts=[script])
                caps = cheats.assess_patch_safety(project, analyze(project), CheatConfig())
                self.assertEqual(caps["native_runner_dlls"], (dll,))
                self.assertEqual(caps["requires_native_runner"], engine in ("gm80", "gm81"))

    def test_core_extensions_require_native_runner_only_for_gm8(self):
        script = Script(0, "init", 'external_define("ExtremePhysics.dll", "init", 0, 0, 0);')
        extensions = [{"files": [{"name": "support/GM82Core.DLL"}, {"name": "gm82dx8.dll"}]}]
        for engine in ("gm80", "gm81", "gms_data"):
            with self.subTest(engine=engine):
                project = Project(GameSource(Path("game.exe"), engine), "", "",
                                  scripts=[script], metadata={"extensions": extensions})
                caps = cheats.assess_patch_safety(project, analyze(project), CheatConfig())
                self.assertEqual(caps["native_runner_dlls"], ("ExtremePhysics.dll",))
                self.assertEqual(caps["requires_native_runner"], engine in ("gm80", "gm81"))

    def test_emulated_audio_and_cleanup_dlls_do_not_require_native_runner(self):
        dlls = ("gmfmodsimple.dll", "fmodex.dll", "supersound.dll", "cleanmem.dll",
                "caster.dll", "bass.dll", "sgaudio.dll", "crypt.dll", "39dll.dll", "Custom.DLL")
        scripts = [Script(i, f"init_{i}", f'external_define("{dll}", "init", 0, 0, 0);')
                   for i, dll in enumerate(dlls)]
        project = Project(GameSource(Path("game.exe"), "gm81"), "", "", scripts=scripts)
        caps = cheats.assess_patch_safety(project, analyze(project), CheatConfig())
        self.assertEqual(set(caps["external_dlls"]), set(dlls))
        self.assertEqual(caps["native_runner_dlls"], ())
        self.assertFalse(caps["requires_native_runner"])

    def test_d3d_and_unknown_gm82_dlls_require_native_runner(self):
        required = ("D3DX9_42.dll", "GM82Custom.dll", "plugins/D3D9.dll")
        self.assertEqual(native_runner_dlls((*required, "D3DX9_43.dll", "gm82dx9.dll")), required)

    def test_custom_pixel_shader_requires_dx9_dll_for_native_routing(self):
        script = Script(0, "draw", "shader_draw_shadertoy(12);")
        project = Project(GameSource(Path("game.exe"), "gm81"), "", "", scripts=[script])
        self.assertEqual(native_runner_dlls(("gm82dx8.dll",), project=project), ())


def verify_gm8_streams(exe, plain, ctx, project):
    if ctx.xor_offset:
        outer = bytearray(exe)
        if ctx.antidec:
            crypto.antidec_transform(outer, ctx.antidec)
        key_pos = ctx.header_offset - 28
        offset, seeds, _ = crypto.xor_parameters(outer, key_pos, False)
        crypto.xor_transform(outer, offset, seeds, ctx.multipliers)
        assert (zlib.crc32(memoryview(outer)[key_pos + 12:]) ^ crypto.MASK) == seeds[0], "runner CRC32"

    settings = ctx.header_offset
    dll_name = settings + 4 + u32(plain, settings)
    dll = dll_name + 4 + u32(plain, dll_name)
    asset_groups = project.metadata["groups"]
    # Walk back from Help through empty group headers. The two last-ID
    # fields sit between the rooms and included-files groups.
    help_start = 4  # Help version field
    for name, spans in reversed(list(asset_groups.items())):
        if spans:
            help_start += spans[-1][1]
            break
        help_start += 16 if name == "included_files" else 8
    groups = {**asset_groups, "triggers": project.metadata["triggers"],
              "settings": [(settings, dll_name)],
              "help": [(help_start, help_start + 4 + u32(plain, help_start))]}
    if u32(plain, dll):
        groups["dll"] = [(dll, dll + 4 + u32(plain, dll))]
    for name, spans in groups.items():
        for index, (start, end) in enumerate(spans):
            stream = zlib.decompressobj()
            stream.decompress(memoryview(plain)[start + 4:end])
            assert stream.eof and not stream.unused_data, (name, index, "incomplete zlib stream or trailing bytes")


class FastCrypto(unittest.TestCase):
    def test_gm81_overlay_skips_invalid_magic_and_decodes_settings_header(self):
        overlay = 2_500_000
        data = bytearray(overlay + 12)
        data[:2] = b"MZ"
        struct.pack_into("<I", data, 0x3C, 0x80)
        data[0x80:0x84] = b"PE\0\0"
        struct.pack_into("<H", data, 0x86, 1)
        data[0x98:0xA0] = b".text\0\0\0"
        struct.pack_into("<4I", data, 0xA0, 0, 0, overlay - 0x200, 0x200)

        def write_magic(key_pos):
            for pos, value in zip((key_pos - 4, key_pos - 7, key_pos - 2, key_pos - 5),
                                  pack(crypto.GM81_MAGIC)):
                data[pos] = value

        write_magic(overlay + 10)
        self.assertIsNone(crypto.gm81_header(data))
        key_pos = overlay + 160
        header = key_pos + 28
        data.extend(bytes(header - len(data)))
        write_magic(key_pos)
        settings = pascal(zlib.compress(bytes(128)))
        table = bytes(range(256))
        data += settings + pascal(b"") * 2 + pack(0, 0) + table + pascal(b"assets")
        for key in range(1000):
            struct.pack_into("<II", data, key_pos, key, 12345)
            offset, seeds, multipliers = crypto.xor_parameters(data, key_pos, False)
            if offset <= header:
                break
        else:
            self.fail("test needs a settings length covered by the outer XOR")
        plain = bytes(data)
        length_offset = header + len(settings) + 8 + 8 + 256
        context = crypto.CryptoContext("gm81", plain[:key_pos + 4], header, length_offset,
                                       length_offset + 4, len(b"assets"), table, offset, seeds,
                                       multipliers, lazy=True)
        encrypted = crypto.reencrypt(data, context)
        self.assertEqual(crypto.gm81_header(encrypted), (key_pos, True, False))
        decoded, _ = crypto.decrypt(encrypted)
        self.assertEqual(decoded[header:header + len(settings)], settings)
        self.assertEqual(decoded[length_offset + 4:], b"assets")

    def test_protected_patches_match_runner_crc_and_alignment(self):
        settings = [0] * 32
        settings[16] = settings[18] = settings[19] = 1
        step = patcher.code_action("x = x;").replace(patcher.MARKER, b"// untouched\n", 1)
        obj = pack(1) + pascal(b"player") + pack(430, -1, 0, 1, 0, 0, -1, -1, 11)
        obj += pack(-1, -1, -1, 0, 400, 1) + step + pack(*([-1] * 9))
        assets = pack(0, 1, 123, 0, 0, 0, 0, 700, 0, 800, 0, 800, 0)
        assets += pack(800, 0) * 7 + pack(800, 1) + pascal(zlib.compress(obj))
        assets += pack(800, 0, 0, 0, 800, 0, 800) + pascal(zlib.compress(b""))
        assets += pack(500, 0, 700, 0)

        for variant in ("gm81_xor", "gm81_lazy", "antidec2", "sudalv"):
            for remainder in (range(4) if variant == "antidec2" else (1,)):
                with self.subTest(variant=variant, remainder=remainder):
                    anti = (crypto.Antidec(0x1F0C80, 33, 79, 100)
                            if variant == "antidec2" else None)
                    lazy = variant == "gm81_lazy"
                    key_pos = anti.header + 80 if anti else 3800080 if lazy else 0x227080
                    buf = bytearray(key_pos + 28)
                    if anti:
                        buf[0x462CC:0x462CF] = b"\x80\x34\x08"
                        buf[0x462D0:0x462D3] = b"\xe2\xfa\xe9"
                        for pos, val in ((0x46255, anti.header), (0x46283, anti.xor),
                                         (0x46274, anti.add), (0x46293, anti.sub)):
                            struct.pack_into("<I", buf, pos, val)
                    if anti or lazy:
                        for pos, value in zip((key_pos - 4, key_pos - 7, key_pos - 2, key_pos - 5),
                                              pack(crypto.GM81_MAGIC)):
                            buf[pos] = value
                    else:
                        buf[0x226CF3:0x226CFB] = crypto.GM81_LOAD
                        struct.pack_into("<I", buf, 0x226CFB, key_pos - 8)
                    if variant == "sudalv":
                        buf[0x10BB83:0x10BB8B] = bytes.fromhex("8b02c1e0108b1181")
                        struct.pack_into("<H", buf, key_pos - 12, 0x9069)
                    struct.pack_into("<I", buf, key_pos, 12345)
                    xor_off, seeds, mult = crypto.xor_parameters(buf, key_pos, variant == "sudalv")
                    table = bytes(range(256))
                    buf += pascal(zlib.compress(pack(*settings))) + pascal(b"") * 2
                    buf += pack(0, 0) + table
                    length_offset = len(buf)
                    buf += pascal(assets)
                    buf += bytes((remainder - len(buf)) % 4)
                    prefix_end = (anti.header - 4 + (len(buf) - anti.header) % 4
                                  if anti else key_pos + 4)
                    ctx = crypto.CryptoContext("gm81", bytes(buf[:prefix_end]), key_pos + 28,
                                               length_offset, length_offset + 4, len(assets),
                                               table, xor_off, seeds, mult, anti, False, lazy)

                    exe = crypto.reencrypt(buf, ctx)
                    project, plain, read_ctx = read_game(exe, lazy=True)
                    self.assertEqual(read_ctx.protection, "gm81_xor" if variant == "sudalv" else variant)
                    self.assertEqual(read_ctx.multipliers, mult)
                    self.assertEqual(len(read_ctx.runner), prefix_end)
                    modified = patcher.patch_data(exe, None, CheatConfig(), parsed=(project, plain, read_ctx))
                    with patch.object(crypto, "_crypto", None):
                        self.assertEqual(patcher.patch_data(exe, None, CheatConfig()), modified)
                    reopened, changed, rebuilt = read_game(modified, lazy=True)
                    self.assertEqual(modified[:prefix_end], exe[:prefix_end])
                    self.assertEqual(len(modified) % 4, remainder)
                    verify_gm8_streams(modified, changed, rebuilt, reopened)
                    self.assertEqual(reopened.objects[0].events, project.objects[0].events)
                    controller = reopened.objects[-1]
                    self.assertTrue(controller.persistent)
                    self.assertEqual({e.subtype for e in controller.events if e.kind == 3}, {0, 1, 2})
                    work = next(e for e in controller.events if (e.kind, e.subtype) == (3, 0))
                    self.assertIn('global.__iw_cmd_seq', work.actions[0].code)
                    if anti:
                        changed[prefix_end - 1] ^= 1
                        with self.assertRaises(FormatError):
                            crypto.reencrypt(changed, rebuilt)

    def test_aligned_zlib_streams_cover_all_remainders(self):
        raw_blocks = (b"", b"X", bytes(range(256)), b"A" * 4096, random.Random(14).randbytes(8192))
        for raw in raw_blocks:
            for residue in range(4):
                with self.subTest(size=len(raw), residue=residue):
                    compressed = patcher._compress_aligned_mod4(raw, residue)
                    stream = zlib.decompressobj()
                    self.assertEqual(len(compressed) % 4, residue)
                    self.assertEqual(stream.decompress(compressed), raw)
                    self.assertTrue(stream.eof)
                    self.assertEqual(stream.unused_data, b"")
        for size in (len(zlib.compress(b"abc")), 1):
            exact = patcher._compress_exact_size(b"abc", size)
            if size == 1:
                self.assertIsNone(exact)
            else:
                self.assertEqual(len(exact), size)
                stream = zlib.decompressobj()
                self.assertEqual(stream.decompress(exact), b"abc")
                self.assertTrue(stream.eof)
                self.assertEqual(stream.unused_data, b"")

    def test_native_matches_reference_transforms(self):
        if crypto._crypto is None:
            self.skipTest("optional C accelerator is not built")
        rng = random.Random(1846)
        table = list(range(256)); rng.shuffle(table); table = bytes(table)
        for size in (0, 1, 2, 255, 256, 257, 4097, 65539):
            original = rng.randbytes(size + 33)
            for inverse in (False, True):
                native, reference = bytearray(original), bytearray(original)
                crypto.swap_transform(native, 17, size, table, inverse)
                with patch.object(crypto, "_crypto", None):
                    crypto.swap_transform(reference, 17, size, table, inverse)
                self.assertEqual(native, reference)
        for size in (*range(4, 17), 4097, 65539):
            original = rng.randbytes(size)
            for mult in ((0x9069, 0x4650), (0, 1, 65535, 219)):
                a, b = bytearray(original), bytearray(original)
                seeds = (rng.getrandbits(32), rng.getrandbits(32))
                crypto.xor_transform(a, 3, seeds, mult)
                with patch.object(crypto, "_crypto", None): crypto.xor_transform(b, 3, seeds, mult)
                self.assertEqual(a, b)
                end = max((pos + 4 for pos in range(3, size, 4) if pos < size - 5), default=3)
                self.assertEqual(a[end:], original[end:])
                if end > 3:
                    self.assertNotEqual(a[end - 4:end], original[end - 4:end])
            if size < 24:
                continue
            meta = crypto.Antidec(8, rng.getrandbits(32), rng.getrandbits(32), rng.getrandbits(32))
            for inverse in (False, True):
                a, b = bytearray(original), bytearray(original)
                crypto.antidec_transform(a, meta, inverse)
                with patch.object(crypto, "_crypto", None): crypto.antidec_transform(b, meta, inverse)
                self.assertEqual(a, b)


class LazyAndCached(unittest.TestCase):
    @requires_samples(PAYMENT)
    def test_lazy_matches_full_and_cached_patch_keeps_original(self):
        path = SAMPLES / PAYMENT
        source = detect(path)
        raw = path.read_bytes()
        full, _, _ = read_game(raw, source)
        parsed = read_game(raw, source, lazy=True)
        lazy, plain, _ = parsed
        self.assertTrue(all(sprite._asset._items is None for sprite in lazy.sprites))
        self.assertIsNone(lazy.metadata["timelines"]._items)
        self.assertTrue(all(room.tiles._items is None for room in lazy.rooms))
        original = bytes(plain)
        first = patcher.patch_data(None, source, CheatConfig(), parsed=parsed)
        second = patcher.patch_data(None, source, CheatConfig(), parsed=parsed)
        self.assertEqual(first, second)
        self.assertEqual(bytes(plain), original)
        self.assertTrue(all(sprite._asset._items is None for sprite in lazy.sprites))
        self.assertIsNone(lazy.metadata["timelines"]._items)
        for expected, asset in zip(full.sprites, lazy.sprites):
            self.assertEqual(asdict(expected), asdict(asset._asset[0]))
        for expected, asset in zip(full.backgrounds, lazy.backgrounds):
            self.assertEqual(asdict(expected), asdict(asset._asset[0]))
        self.assertEqual(full.metadata["timelines"], list(lazy.metadata["timelines"]))
        for expected, actual in zip(full.rooms, lazy.rooms):
            self.assertEqual(expected.tiles, list(actual.tiles))

    @requires_samples(PAYMENT)
    def test_entry_patch_reuses_parse_and_rejects_changed_source(self):
        source = detect(SAMPLES / PAYMENT)
        entry = ProjectEntry(source)
        with workspace_temp() as tmp, patch("iwtoolkit.gm8.patcher.read_game", side_effect=AssertionError("reparsed")):
            entry.patch_game(Path(tmp) / "patched", CheatConfig(), False)
            with patch("iwtoolkit.web.server.stamp", return_value=(-1, -1)):
                with self.assertRaisesRegex(FormatError, "文件已变化"):
                    entry.patch_game(Path(tmp) / "stale", CheatConfig(), False)

    @requires_samples(MIGICAN)
    def test_migican_native_f2_and_f4_are_untouched(self):
        from iwtoolkit.heuristics import event_code
        source = detect(SAMPLES / MIGICAN)
        changed = patcher.patch_data(source.path.read_bytes(), source, CheatConfig())
        project, _, _ = read_game(changed, source, lazy=True)
        world = next(obj for obj in project.objects if obj.name == "world")
        f2 = next(ev for ev in world.events if (ev.kind, ev.subtype) == (9, 113))
        self.assertIn("gameReset()", event_code(f2))
        self.assertNotIn("// iwtoolkit", event_code(f2))
        f4 = next(ev for ev in world.events if (ev.kind, ev.subtype) == (9, 115))
        self.assertNotIn("// iwtoolkit", event_code(f4))


class NativeKeyGates(unittest.TestCase):
    def test_gate_only_native_literal_keys_on_every_bytecode_version(self):
        for version in (14, 15, 16, 17):
            form = SimpleNamespace(bytecode=version, variables=[], functions=[], strings=[], variable_counts=())
            symbols = Symbols(form)
            compiled = Assembler(symbols).compile("if (keyboard_check_pressed(vk_f3)) game_restart(); if (keyboard_check_pressed(vk_f2)) game_restart(); if (keyboard_check_pressed(90)) x = 1;")
            form.codes = [Code(0, "native", 0, 0, len(compiled.data), instructions=tuple(instructions(compiled.data, 0, len(compiled.data), version)))]
            form.references = {pos: ref for ref, pos, _ in compiled.references}
            gates = native_hotkey_gates(symbols)
            self.assertEqual(len(gates), 1)
            gate = next(iter(gates.values()))
            self.assertEqual([ref.name for ref, _, _ in gate.references], ["keyboard_check"])


class RedTeamFixes(unittest.TestCase):
    def test_death_guard_does_not_claim_scripts_that_change_scenes(self):
        from iwtoolkit.heuristics import analyze
        from iwtoolkit.models import Action, Event, GameObject, Script

        player = GameObject(0, "player")
        shared_step = Script(0, "step_game",
                             "if (instance_exists(gameOver)) close_menu();\n"
                             "if (keyboard_check_pressed(vk_f2)) { with (player) instance_destroy(); advance(); }")
        kill = Script(1, "killPlayer", "instance_create(x, y, blood); instance_destroy(); room_goto(2);")
        advance = Script(2, "advance", "script_execute(3); ")
        warp = Script(3, "warp_to_room", "room_goto(1);")
        named_transition = Script(4, "killPlayerThenSwitch", "advance();")
        player.events = [Event(4, 1, [Action("instance_destroy();"), Action(function="action_another_room")])]
        project = SimpleNamespace(objects=[player], scripts=[shared_step, kill, advance, warp, named_transition],
                                  rooms=[], metadata={})
        matches = analyze(project)
        self.assertEqual(matches.kill_scripts, [kill])
        self.assertFalse(matches.kill_events)

    def test_jump_entry_flag_defaults_only_for_verified_native_spawn_branch(self):
        from iwtoolkit.gms.patcher import spawn_entry_defaults

        code = """
    if ((room == 71)) {
        if ((global.starty == 2)) {
            x = 768;
            y = 64;
            global.starty = 0;
        }
        if ((!instance_exists(3))) {
            instance_create(x, y, 3);
        }
    }
"""
        defaults = spawn_entry_defaults(code, [3])
        self.assertIn('room == 71', defaults)
        self.assertIn('!variable_global_exists("starty")', defaults)
        self.assertEqual(spawn_entry_defaults(code, [4]), "")
        self.assertEqual(spawn_entry_defaults(code.replace("global.starty = 0", "global.starty = 80"), [3]), "")

    def test_unnamed_manual_movement_wins_over_passive_physics(self):
        from iwtoolkit.heuristics import analyze
        from iwtoolkit.models import Action, Event, GameObject, Instance, Script

        runner = GameObject(10, "theRunner", sprite_index=1, persistent=True,
                            events=[Event(3, 0, [Action("walk_axis(); fall_axis(); check_landing();")])])
        ball = GameObject(11, "rolling_ball", sprite_index=2, persistent=True,
                          events=[Event(3, 0, [Action(
                              "hspeed = 4; gravity = 0.3; vspeed += 1; place_free(x + hspeed,y);"
                          )])])
        alternate = GameObject(12, "rider", sprite_index=3, persistent=True,
                               events=[Event(3, 0, [Action(
                                   "if (keyboard_check(vk_left)) x -= 2; "
                                   "if (place_free(x,y + 1)) y += 1;"
                               )])])
        scripts = [
            Script(0, "walk_axis", "if (keyboard_check(vk_left)) x -= 2;"),
            Script(1, "fall_axis", "if (place_free(x,y + 1)) y += 1;"),
            Script(2, "Runner_Die", "with theRunner { instance_destroy(); }"),
            Script(3, "Runner_DieAndAdvance", "with (theRunner) instance_destroy(); room_goto(3);"),
        ]
        room = SimpleNamespace(index=1, instances=[Instance(0, 0, 10, 100001)])
        matches = analyze(SimpleNamespace(objects=[runner, ball, alternate], rooms=[room], scripts=scripts,
                                          metadata={}))
        self.assertEqual(matches.player_objects, [runner, alternate])
        self.assertEqual(matches.kill_scripts, [scripts[2]])

    def test_p1_01_alternate_players_and_multiplayer_slot_restore(self):
        from iwtoolkit.cheats import CheatConfig, slot_step, init_state, restore_player
        from iwtoolkit.heuristics import analyze, event_code
        emp = Path(os.environ.get("IW_EMPEROR_EXE", ""))
        if emp.is_file():
            src = detect(emp)
            raw = emp.read_bytes()
            patched = patcher.patch_data(raw, src, CheatConfig(rapid_fire=True))
            proj, _, _ = read_game(patched, src, lazy=True)
            names = [o.name for o in analyze(proj).player_objects]
            self.assertIn("player", names)
            self.assertIn("player2", names)
            p2 = next(o for o in proj.objects if o.name == "player2")
            p2_step = next(e for e in p2.events if (e.kind, e.subtype) == (3, 0))
            self.assertIn("global.__iw_rapid", event_code(p2_step))

        # Runtime simulation: save as alternate player (index 2), switch to primary (index 1), F8 restores index 2
        cfg = CheatConfig(sl_state=False)
        code = init_state(cfg) + slot_step((1, 2), "", False, False, None, "instance_create", (), snapshots=False)
        m = Machine(zero_uninit=True)
        m.instances.clear()
        m.instances[2] = {"x": 321, "y": 456}
        m.pressed = {118}  # F7 save while only player2 exists
        m.run(code)
        self.assertTrue(m.files.get("iw_sl\\s1.txt"))
        self.assertIn("2", m.files["iw_sl\\s1.txt"])
        # Now only player1 exists at a different position
        m.instances.clear()
        m.instances[1] = {"x": 10, "y": 20}
        m.pressed = {119}  # F8 load
        m.run(code)
        self.assertNotIn(1, m.instances)
        self.assertIn(2, m.instances)
        self.assertEqual((m.instances[2]["x"], m.instances[2]["y"]), (321, 456))

    def test_p1_02_pass_through_death_guard_and_marathon_ovplayer(self):
        from iwtoolkit.cheats import CheatConfig, death_guard
        from iwtoolkit.detector import load_form
        from iwtoolkit.gms.reader import read_game as read_gms
        from iwtoolkit.gms import patcher as gms_patcher
        from iwtoolkit.heuristics import analyze

        # 1. Simulate collision guard (pass_through=True) + script guard (pass_through=False) with HP=2
        cfg = CheatConfig(god=True, hp_max=2, hit_count=True)
        col_guard = death_guard(cfg, pass_through=True)
        scr_guard = death_guard(cfg, pass_through=False)
        m = Machine(zero_uninit=True)
        killed = []
        def simulate_collision():
            if m.run(col_guard):
                return "blocked_before_destroy"
            if m.run(scr_guard):
                return "blocked_in_script"
            killed.append(1)
            return "killed"

        self.assertEqual(simulate_collision(), "blocked_before_destroy")
        self.assertEqual(m.values["global.__iw_hp"], 1)
        self.assertEqual(m.values["global.__iw_hits"], 1)
        m.values["global.__iw_hit_cd"] = 0
        self.assertEqual(simulate_collision(), "killed")
        self.assertEqual(len(killed), 1)
        self.assertEqual(m.values["global.__iw_kill_pass"], 0)
        self.assertEqual(m.values["global.__iw_hp"], 0)
        self.assertEqual(m.values["global.__iw_hits"], 2)
        m.run(cheats.hotkeys())
        m.values["room"] += 1
        m.run(cheats.hotkeys())
        self.assertEqual(m.values["global.__iw_hp"], 2)
        self.assertEqual(simulate_collision(), "blocked_before_destroy")

        # 2. Verify Marathon oVPlayer collision is guarded in patched FORM
        mar = Path(os.environ.get("IW_MARATHON_EXE", ""))
        if mar.is_file():
            src = detect(mar)
            form_data = load_form(src)
            proj0, _ = read_gms(form_data, src)
            m0 = analyze(proj0)
            p_names = [o.name for o in m0.player_objects]
            self.assertIn("objPlayer", p_names)
            self.assertIn("oVPlayer", p_names)
            patched = gms_patcher.patch_data(form_data, src, CheatConfig())
            proj1, _ = read_gms(patched, src)
            ov = next(o for o in proj1.objects if o.name == "oVPlayer")
            col32 = next(e for e in ov.events if (e.kind, e.subtype) == (4, 32))
            self.assertIn("__iw_god", col32.actions[0].code)
            self.assertLess(col32.actions[0].code.index("__iw_god"), col32.actions[0].code.index("instance_destroy"))

    def test_p1_03_migican_reverse_gravity_positive_save_and_boot_grav(self):
        from iwtoolkit.cheats import CheatConfig, gm8_boot_warp, init_state, restore_player, slot_step
        cfg = CheatConfig(sl_state=False)
        for zero_uninit in (False, True):
            m = Machine(zero_uninit=zero_uninit)
            m.values["global.reverse"] = 0
            m.instances.clear()
            m.instances[1] = {"x": 100, "y": 200}
            step = init_state(cfg) + slot_step(1, "", False, False, None, "instance_create", (), has_reverse=True)
            m.pressed = {118}  # F7 at normal gravity (reverse=0)
            m.run(step)
            self.assertEqual(m.values["global.__iw_save_grav"], 0)  # not loaded yet
            # Flip to upside-down
            m.values["global.reverse"] = 1
            m.pressed = {119}  # F8 restore
            m.run(step)
            self.assertEqual(m.values["global.__iw_save_grav"], 1)
            m.values["yflag"] = -1
            m.run(restore_player(cfg, has_reverse=True))
            self.assertEqual(m.values["global.reverse"], 0)
            self.assertEqual(m.values["yflag"], 1)
            # Non-reverse games must NOT emit yflag at all
            self.assertNotIn("yflag", restore_player(cfg, has_reverse=False))

        boot = gm8_boot_warp(CheatConfig(start_room=5, start_x=100, start_y=200, start_grav=-1), 1)
        self.assertIn("global.__iw_save_grav = -1;", boot)
        tl_only = gm8_boot_warp(CheatConfig(start_tl_pos=34), 1)
        self.assertIn("global.__iw_boot_tl = 34;", tl_only)

    @requires_samples(MIGICAN)
    def test_p2_02_rapid_fire_shotbutton_frozen_and_migican_script(self):
        from iwtoolkit.cheats import CheatConfig, init_state, player_step
        # 1. shotbutton + frozen guard
        cfg = CheatConfig(rapid_fire=True)
        code = init_state(cfg) + player_step(cfg, "shots += 1;", check_frozen=True)
        m = Machine(zero_uninit=True)
        m.values["global.shotbutton"] = 88  # X key
        m.values["shots"] = 0
        m.values["frozen"] = 1
        m.held = {88}
        for _ in range(8):
            m.run(code)
        self.assertEqual(m.values["shots"], 0)
        m.values["frozen"] = 0
        for _ in range(8):
            m.run(code)
        self.assertGreaterEqual(m.values["shots"], 2)

        # 2. Migican patched playerShoot actually fires on held Z via __iw_rf_fire
        src = detect(SAMPLES / MIGICAN)
        patched = patcher.patch_data(src.path.read_bytes(), src, CheatConfig(rapid_fire=True))
        proj, _, _ = read_game(patched, src, lazy=True)
        shoot = next(s for s in proj.scripts if s.name == "playerShoot")
        self.assertIn("global.__iw_rf_fire", shoot.code)

    def test_p2_05_web_config_rapid_fire_and_hotkeys(self):
        from iwtoolkit.web.server import cheat_config, hotkeys
        cfg = cheat_config({"config": {"rapid_fire": True}})
        self.assertTrue(cfg.rapid_fire)
        keys = {row["key"]: row["description"] for row in hotkeys(cfg, gm8=True)}
        self.assertIn("Insert", keys)
        self.assertIn("End", keys)
        self.assertNotIn("F2", keys)

    @requires_samples(PAYMENT, MIGICAN)
    def test_p1_04_p1_05_p2_01_p2_03_qt_offscreen_guards(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from iwtoolkit.qt_app.trainer_window import TrainerWindow
        from iwtoolkit.qt_app.inspector_window import InspectorWindow
        from iwtoolkit.qt_app.saves_window import SavesWindow

        app = QApplication.instance() or QApplication([])
        pay = ProjectEntry(detect(SAMPLES / PAYMENT))
        mig = ProjectEntry(detect(SAMPLES / MIGICAN))

        win = TrainerWindow()
        win._on_loaded(pay, pay.metadata())
        # P2-01: _resolve_sl_dir works BEFORE first patch (no TypeError)
        sl_pay = win._resolve_sl_dir()
        self.assertEqual(sl_pay.name, "iw_sl")

        # P1-04: switching game clears stale patch dir and updates open SavesWindow + guards stale signal
        win._last_patch_dir = str(sl_pay.parent)
        win._last_patch_key = str(pay.source.path.resolve())
        win._saves_win = SavesWindow()
        win._saves_win.playSlotRequested.connect(win._play_from_saves)
        win._saves_win.load_game(pay, sl_pay)
        win._on_loaded(mig, mig.metadata())
        self.assertIsNone(win._last_patch_dir)
        self.assertEqual(win._saves_win._game_key, str(mig.source.path.resolve()))
        with patch.object(win, "_run_patch") as mocked_patch:
            # Stale signal from Payment must be ignored when Migican is loaded
            win._play_from_saves(1, str(pay.source.path.resolve()))
            mocked_patch.assert_not_called()
            # Starting a saved slot lets the game read the complete record.
            win._play_from_saves(2, str(mig.source.path.resolve()))
            mocked_patch.assert_called_once_with(launch=True, start_slot=2)

        # P1-05: GMS slots use the patched project's isolated save name
        fake_gms = SimpleNamespace(
            source=SimpleNamespace(engine="gms_cab_sfx", path=Path("C:/dummy/marathon.exe")),
            project=SimpleNamespace(metadata={"name": "marathon"}, name="I Wanna Marathon"),
        )
        win._entry = fake_gms
        gms_sl = win._resolve_sl_dir()
        self.assertEqual(gms_sl.parent.name, isolated_save_name(fake_gms.source.path, "marathon"))
        self.assertEqual(gms_sl.name, "iw_sl")

        # P2-03: InspectorWindow code search uses 'type' without KeyError
        insp = InspectorWindow()
        insp.load_entry(pay)
        insp.ed_search.setText("instance_destroy")
        insp._run_search()
        top = insp.tree.topLevelItem(0)
        self.assertTrue(top.text(0).startswith("搜索结果"))
        self.assertGreater(top.childCount(), 0)
        insp._on_tree_click(top.child(0), 0)
        win.close()
        insp.close()
        app.processEvents()

    @requires_samples(PAYMENT)
    def test_f7_has_no_ingame_screen_save_and_external_watcher_captures(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from iwtoolkit.cheats import CheatConfig, slot_step
        from iwtoolkit.qt_app.trainer_window import TrainerWindow
        from iwtoolkit.qt_app.saves_window import SavesWindow

        # 1. Zero in-game screen_save / game_save calls on GM8 F7 (eliminates D3D8 freeze!)
        gml = slot_step(0, "", False, True, None, "instance_create", (), snapshots=False)
        self.assertNotIn("screen_save", gml)
        self.assertNotIn("game_save", gml)

        # 2. External watcher in TrainerWindow detects F7 s1.txt write and triggers capture_game_screenshot
        app = QApplication.instance() or QApplication([])
        pay = ProjectEntry(detect(SAMPLES / PAYMENT))
        win = TrainerWindow()
        win._on_loaded(pay, pay.metadata())
        # This fixture simulates the original runner's live protocol.
        win.runner_mode.setCurrentIndex(win.runner_mode.findData(False))
        with workspace_temp() as tmp:
            sl_dir = Path(tmp) / "iw_sl"
            sl_dir.mkdir()
            win._start_live_capture(12345, sl_dir, win._current_game_key())
            win._saves_win = SavesWindow()
            win._saves_win.load_game(pay, sl_dir, live_pid=12345)
            # Simulate game writing s1.txt on F7
            (sl_dir / "s1.txt").write_text("rTest\n1\n100\n200\n0\n-1\n", encoding="utf-8")
            with patch("iwtoolkit.qt_app.trainer_window.is_game_running", return_value=True), \
                 patch("iwtoolkit.qt_app.trainer_window.capture_game_screenshot", return_value=True) as mock_cap:
                win._poll_live_saves()
                mock_cap.assert_called_once_with(12345, sl_dir / "s1.png")
                # Second poll without new F7 does not re-capture
                win._poll_live_saves()
                mock_cap.assert_called_once()
        win.close()
        app.processEvents()

    @requires_samples(PAYMENT)
    def test_thprac_live_bidirectional_cmd_and_state_sync(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from iwtoolkit.cheats import CheatConfig, init_state, live_sync_cmd, live_sync_state
        from iwtoolkit.qt_app.trainer_window import TrainerWindow

        # 1. GML side: Trainer pushes cmd.txt -> running game applies ALL toggles/speed/slot/warp live and publishes state.txt!
        cfg = CheatConfig(god=True, inf_jump=False, rapid_fire=False, reveal=False)
        code = init_state(cfg) + live_sync_cmd(False) + live_sync_state(False)
        m = Machine(zero_uninit=True)
        m.values["room"] = 5
        m.values["room_speed"] = 50
        # Advance 5 frames so ipc_t mod 5 == 0 publishes initial state.txt
        for _ in range(5):
            m.run(code)
        self.assertIn("iw_sl\\state.txt", m.files)

        # Simulate TrainerWindow writing cmd.txt to toggle inf_jump=1, rapid=1, speed_idx=3 (2x), sl_slot=7, act=1 warp to room 12 (300,400)
        cmd_lines = [
            "1",      # seq
            "0",      # god=0
            "1",      # hit_on=1
            "5",      # hp_max=5
            "0",      # tp_on=0
            "2",      # tp_mode=right
            "1",      # jump=1
            "1",      # rapid=1
            "1",      # reveal=1
            "1",      # hud=1
            "1",      # timer=1
            "3",      # speed_idx=3 (2x -> 100fps)
            "7",      # sl_slot=7
            "1",      # act=1 (live warp!)
            "12", "300", "400", "-1", "55", "-1",
            "9", "0",  # rapid-fire interval and extended slot capture
        ]
        m.files["iw_sl\\cmd.txt"] = "\n".join(cmd_lines) + "\n"
        for _ in range(5):
            m.run(code)
        self.assertEqual(m.values["global.__iw_god"], 0)
        self.assertEqual(m.values["global.__iw_hit_on"], 1)
        self.assertEqual(m.values["global.__iw_hp_max"], 5)
        self.assertEqual(m.values["global.__iw_tp_on"], 0)
        self.assertEqual(m.values["global.__iw_tp_mode"], 2)
        self.assertEqual(m.values["global.__iw_jump"], 1)
        self.assertEqual(m.values["global.__iw_rapid"], 1)
        self.assertEqual(m.values["global.__iw_reveal"], 1)
        self.assertEqual(m.values["global.__iw_speed_idx"], 3)
        self.assertEqual(m.values["room_speed"], 100)
        self.assertEqual(m.values["global.__iw_sl_slot"], 7)
        self.assertEqual(m.values["global.__iw_rf_int"], 9)
        self.assertFalse(m.values["global.__iw_sl_state"])
        self.assertEqual(m.values["global.__iw_save_room"], 12)
        self.assertEqual(m.values["global.__iw_save_grav"], -1)
        self.assertEqual(m.values["room"], 12)
        self.assertNotIn("iw_sl\\cmd.txt", m.files)

        # 2. Qt TrainerWindow side: reading state.txt updates all switches live, and toggling a switch writes cmd.txt!
        app = QApplication.instance() or QApplication([])
        pay = ProjectEntry(detect(SAMPLES / PAYMENT))
        win = TrainerWindow()
        win._on_loaded(pay, pay.metadata())
        # This fixture simulates the original runner's live protocol.
        win.runner_mode.setCurrentIndex(win.runner_mode.findData(False))
        with workspace_temp() as tmp:
            sl_dir = Path(tmp) / "iw_sl"
            sl_dir.mkdir()
            win._start_live_capture(54321, sl_dir, win._current_game_key())
            (sl_dir / "state.txt").write_text(m.files["iw_sl\\state.txt"], encoding="utf-8")
            with patch("iwtoolkit.qt_app.trainer_window.is_game_running", return_value=True):
                win._poll_live_saves()
                self.assertFalse(win.sw_god.isChecked())
                self.assertTrue(win.sw_jump.isChecked())
                self.assertTrue(win.sw_rapid.isChecked())
                self.assertTrue(win.sw_reveal.isChecked())
                self.assertEqual(win.btn_saves.text(), "存档读档")
                self.assertTrue(win._build_config().sl_state)
                self.assertEqual(win.btn_spd_val.text(), "2x")
                self.assertEqual(win.lbl_live_slot.text(), "SL#7")
                # An older game state must not undo a pending desktop toggle,
                # and another setting changed in-game must remain independent.
                win.sw_god.setChecked(True)
                self.assertTrue((sl_dir / "cmd.txt").is_file())
                cmd_out = (sl_dir / "cmd.txt").read_text(encoding="ascii")
                self.assertEqual(cmd_out.splitlines()[1], "1")
                win.sw_rapid.setChecked(False)
                self.assertEqual((sl_dir / "cmd.txt").read_text(encoding="ascii"), cmd_out)
                m.values["global.__iw_jump"] = 0
                for _ in range(5):
                    m.run(code)
                (sl_dir / "state.txt").write_text(m.files["iw_sl\\state.txt"], encoding="utf-8")
                win._poll_live_saves()
                self.assertTrue(win.sw_god.isChecked())
                self.assertFalse(win.sw_jump.isChecked())
                self.assertFalse(win.sw_rapid.isChecked())
                m.files["iw_sl\\cmd.txt"] = cmd_out
                for _ in range(5):
                    m.run(code)
                self.assertEqual(m.values["global.__iw_jump"], 0)
                self.assertEqual(m.values["global.__iw_rapid"], 1)
                (sl_dir / "state.txt").write_text(m.files["iw_sl\\state.txt"], encoding="utf-8")
                win._poll_live_saves()
                cmd_rapid = (sl_dir / "cmd.txt").read_text(encoding="ascii")
                self.assertEqual(cmd_rapid.splitlines()[-1], "64")
                m.files["iw_sl\\cmd.txt"] = cmd_rapid
                for _ in range(5):
                    m.run(code)
                self.assertEqual(m.values["global.__iw_rapid"], 0)
                (sl_dir / "state.txt").write_text(m.files["iw_sl\\state.txt"], encoding="utf-8")
                win._poll_live_saves()
                with patch.object(win, "_run_patch") as mock_launch:
                    win._play_from_saves(3, win._current_game_key())
                    cmd_load = (sl_dir / "cmd.txt").read_text(encoding="ascii")
                    self.assertEqual(cmd_load.splitlines()[12:14], ["3", "5"])

                    # The live command must read the full slot, just like F8.
                    m.files["iw_sl\\cmd.txt"] = cmd_load
                    m.values["room"] = 5
                    m.files["iw_sl\\s3.txt"] = "boss\n10\n120.5\n240\n-1\n30 15\n0\n2409 62\n15\n42\n"
                    slots = cheats.slot_step(0, "", False, True, [(2409, "step"), (2425, "timer")],
                                             "instance_create", ())
                    for _ in range(5):
                        m.run(code + slots)
                    self.assertEqual(m.values["global.__iw_save_x"], 120.5)
                    self.assertEqual(m.values["global.__iw_save_tl_obj"], 2409)
                    self.assertEqual(m.values["global.__iw_save_tl_index"], 62)
                    self.assertEqual(m.arrays["global.__iw_save_ctl_value", 0], 15)
                    self.assertEqual(m.arrays["global.__iw_save_ctl_value", 1], 42)

                    for _ in range(5):
                        m.run(code)
                    (sl_dir / "state.txt").write_text(m.files["iw_sl\\state.txt"], encoding="utf-8")
                    win._poll_live_saves()
                    win._play_from_inspector(4, -1, -1, 30, 62)
                    cmd_warp = (sl_dir / "cmd.txt").read_text(encoding="ascii").splitlines()
                    self.assertEqual(cmd_warp[12:20], ["3", "1", "4", "-1", "-1", "0", "30", "62"])
                    mock_launch.assert_not_called()
        win.close()
        app.processEvents()

    def test_avoidance_slot_restores_after_deferred_room_change(self):
        class DeferredRoomMachine(Machine):
            def call(self, name, args):
                if name in ("room_restart", "room_goto"):
                    self.calls.append((name, args))
                    return 0
                return super().call(name, args)

        config = CheatConfig(sl_state=False)
        slots = cheats.slot_step(0, "", False, True, [(2409, "step"), (2425, "timer")],
                                 "instance_create", ())
        statements = Snippet(slots).block()
        player_restore = "with (0) {" + cheats.restore_player(config) + "}"
        for room, expected in ((10, ("room_restart", [])), (11, ("room_goto", [10.0]))):
            with self.subTest(room=room):
                machine = DeferredRoomMachine(zero_uninit=True)
                machine.run(cheats.init_state(config))
                machine.values["global.grav"] = -1
                machine.instances = {
                    0: {"x": 123, "y": 456, "gravity": -0.4},
                    2409: {"object_index": 2409, "timeline_index": 62, "timeline_position": 78,
                           "timeline_running": 1, "step": 15},
                    2425: {"object_index": 2425, "timeline_index": 60, "timeline_position": 99,
                           "timeline_running": 0, "timer": 42},
                }
                machine.pressed = {118}
                machine.block(statements)
                self.assertEqual(machine.files["iw_sl\\s1.txt"].splitlines()[7:],
                                 ["2409 62", "15", "42"])
                machine.values["room"] = room
                machine.values["global.grav"] = 1
                machine.instances[0].update(x=10, y=20, gravity=0.4)
                machine.instances[2409].update(timeline_position=100, step=101)
                machine.pressed = {119}
                machine.block(statements)
                machine.run(player_restore)
                self.assertIn(expected, machine.calls)
                self.assertEqual(machine.values["global.__iw_restore"], 1)
                self.assertEqual(machine.values["global.__iw_tl_lock"], 2)
                self.assertEqual(machine.instances[0]["x"], 10)
                self.assertEqual(machine.instances[2409]["timeline_position"], 100)

                machine.values["room"] = 10
                machine.instances[0].update(x=0, y=0)
                machine.instances[2409].update(timeline_index=61, timeline_position=3, step=0)
                machine.instances[2425].update(timer=0)
                machine.pressed.clear()
                machine.block(statements)
                self.assertEqual(machine.values["global.__iw_tl_lock"], 1)
                machine.run(player_restore)
                self.assertEqual((machine.instances[0]["x"], machine.instances[0]["y"]), (123, 456))
                self.assertEqual((machine.values["global.grav"], machine.instances[0]["gravity"]), (-1, -0.4))

                machine.block(statements)
                self.assertEqual(machine.instances[2409]["step"], 0)
                self.assertEqual(machine.instances[2425]["timer"], 0)
                for _ in range(223):
                    machine.block(statements)
                self.assertEqual(machine.values["global.__iw_tl_lock"], 1)
                self.assertEqual(machine.instances[2409]["timeline_position"], 3)
                machine.instances[2409].update(timeline_index=62, timeline_position=0, timeline_running=0)
                machine.block(statements)
                self.assertEqual(machine.instances[2409]["timeline_position"], 78)
                self.assertEqual(machine.instances[2409]["timeline_running"], 1)
                self.assertEqual(machine.instances[2409]["step"], 15)
                self.assertEqual(machine.instances[2425]["timer"], 42)
                self.assertEqual(machine.values["global.__iw_tl_lock"], 0)

                # An older slot has only one counter and no timeline owner.
                machine.files["iw_sl\\s1.txt"] = "old\n10\n21\n32\n1\n9 13\n"
                machine.pressed = {119}
                machine.block(statements)
                machine.pressed.clear()
                machine.block(statements)
                machine.block(statements)
                self.assertEqual(machine.instances[2409]["timeline_position"], 9)
                self.assertEqual(machine.instances[2409]["step"], 13)
                self.assertEqual(machine.instances[2425]["timer"], 13)

    def test_vm_allocates_distinct_non_builtin_ids_in_shared_pool(self):
        for bc, counts in ((15, (10, 12, 0)), (16, (10, 10, 0)), (17, (10, 10, 0))):
            with self.subTest(bytecode=bc):
                form = SimpleNamespace(bytecode=bc, variables=[], functions=[], strings=[], variable_counts=counts)
                symbols = Symbols(form)
                compiled = Assembler(symbols).compile("x = yflag; global.__iw_test = x;")
                refs = {ref.name: ref for ref, _, _ in compiled.references}
                self.assertEqual(refs["x"].variable_id, -6)
                self.assertEqual(refs["yflag"].variable_id, counts[1])
                self.assertEqual(refs["__iw_test"].variable_id, 10 if bc == 15 else 11)

    @patch("iwtoolkit.qt_app.trainer_window.opengmk.runner_path")
    def test_trainer_window_auto_selects_native_runner_for_core_dll_games(self, runner_path):
        runner_path.return_value.is_file.return_value = True
        from PySide6.QtWidgets import QApplication
        from iwtoolkit.qt_app.trainer_window import TrainerWindow

        app = QApplication.instance() or QApplication([])
        win = TrainerWindow()
        try:
            gm8_entry = SimpleNamespace(source=SimpleNamespace(path=Path("demo_gm82.exe"), engine="gm81"))
            meta_native = {
                "name": "DemoGM82", "path": "demo_gm82.exe", "engine": "gm81", "upx": False,
                "can_patch": True, "can_export": True, "status": "",
                "resources": {"rooms": 5, "objects": 10},
                "matches": {"player_objects": ["Player"], "kill_scripts": ["kill_player"],
                            "kill_events": [], "world_objects": ["World"]},
                "objects": [], "scripts": [],
                "capabilities": {"requires_native_runner": True, "native_runner_dlls": ("ExtremePhysics.dll",), "warnings": []},
            }
            win._on_loaded(gm8_entry, meta_native)
            self.assertIs(win.runner_mode.currentData(), False)
            self.assertFalse(win.runner_mode.isHidden())
            self.assertIn("原生扩展(原版)", win.lbl_status.text())

            normal_entry = SimpleNamespace(source=SimpleNamespace(path=Path("demo_gm80.exe"), engine="gm80"))
            meta_normal = {**meta_native, "name": "DemoGM80", "path": "demo_gm80.exe", "engine": "gm80",
                           "capabilities": {"requires_native_runner": False, "native_runner_dlls": (), "warnings": []}}
            win._on_loaded(normal_entry, meta_normal)
            self.assertIs(win.runner_mode.currentData(), True)
            self.assertTrue(win.runner_mode.isHidden())
        finally:
            win.close()
            app.processEvents()

    def test_redirected_subprocess_calls_set_stdin_devnull(self):
        # Windowed PyInstaller builds have no console stdin handle; redirected Popen/run must set stdin=DEVNULL.
        for rel in ("iwtoolkit/detector.py", "iwtoolkit/web/server.py", "iwtoolkit/qt_app/trainer_window.py"):
            source = Path(rel).read_text(encoding="utf-8")
            self.assertIn("stdin=subprocess.DEVNULL", source, rel)


if __name__ == "__main__":
    unittest.main()
