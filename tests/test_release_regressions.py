from pathlib import Path
import re
from types import SimpleNamespace
import unittest
import zlib

from iwtoolkit import cheats
from iwtoolkit.gm8.patcher import _called_functions, _deactivating_calls, _mark_restarts, boot_save_call
from iwtoolkit.gms.assembler import Assembler, Symbols
from iwtoolkit.gms.decompiler import Code, decompile, instructions
from iwtoolkit.gms.patcher import native_warp_save_map
from iwtoolkit.heuristics import Matches, analyze, reliable_player_steps
from iwtoolkit.models import Action, Event, GameObject, Instance, Room, Script, pack, pascal
from tests.gml_static import Machine


class ReleaseRegressions(unittest.TestCase):
    def test_gm8_overlay_detects_transitive_deactivation_wrappers(self):
        scripts = [
            Script(0, "update_activation", "pause_world();"),
            Script(1, "pause_world", "instance_deactivate_all_safe();"),
            Script(2, "instance_deactivate_all_safe", "instance_deactivate_all(true);"),
            Script(3, "unrelated", 'show_debug_message("update_activation()"); unrelated();'),
        ]
        deactivating = _deactivating_calls(scripts)
        self.assertEqual(_called_functions("Update_Activation ();") & deactivating, {"update_activation"})
        self.assertFalse(_called_functions("unrelated(); // update_activation()") & deactivating)

    def test_qa_selects_template_rooms_only_when_no_gameplay_room_is_available(self):
        if not (Path(__file__).resolve().parents[1] / "work/deep_qa").is_dir():
            self.skipTest("internal deep_qa module not present")
        from work.deep_qa.library import select_rooms

        def room(index, name):
            return Room(index, name, "", 320, 240, 60, False, 0,
                        instances=[Instance(64, 64, 0, 100000)])

        templates = [room(index, name) for index, name in enumerate(
            ("rSample", "rTestBoss", "rm_test_1", "room_testArena", "aaaa"))]
        gameplay = room(len(templates), "play")
        player = GameObject(0, "player")
        project = SimpleNamespace(rooms=templates + [gameplay], objects=[player], sprites=[], metadata={})
        matches = Matches(player_objects=[player])

        picks = select_rooms(project, matches, ())
        self.assertEqual({role: pick["name"] for role, pick in picks.items()}, {"needle_room": "play"})
        project.rooms = templates
        self.assertEqual(select_rooms(project, matches, ())["needle_room"]["name"], "rSample")

    def test_opengmk_path_arguments_are_decoded_from_gml_bytes(self):
        root = Path(__file__).resolve().parents[1]
        opengmk = root / ".bgm-build"
        if not opengmk.is_dir():
            opengmk = root / "third_party/opengmk"
        kernel = (opengmk / "gm8emulator/src/gml/kernel.rs").read_text(encoding="utf-8")
        for name in (
            "screen_save", "screen_save_part", "surface_save", "surface_save_part",
            "game_load", "game_save", "file_open_read", "file_open_write", "file_open_append",
            "sprite_save", "background_save", "d3d_model_load", "d3d_model_save",
        ):
            with self.subTest(api=name):
                body = re.search(rf"pub fn {name}\(.*?\n    }}", kernel, re.S)[0]
                self.assertRegex(body, r"expect_args!\(args, \[[^\]]*\bbytes\b")
                self.assertRegex(body, r"self\.decode_str\((?:fname|filename)\.as_ref\(\)\)")
        execute = re.search(r"pub fn execute_file\(.*?\n    }", kernel, re.S)[0]
        self.assertRegex(execute, r"ErrorKind::NotFound => \{[\s\S]*?Ok\(Default::default\(\)\)")

    def test_first_boot_cleans_temporary_objects_and_creates_missing_world(self):
        def obj(index, name, code="", persistent=True):
            return GameObject(index, name, persistent=persistent, events=[Event(0, 0, [Action(code)])])

        def room(index, name, *objects):
            return Room(index, name, "", 800, 600, 50, False, 0,
                        instances=[Instance(0, 0, oid, 100000 + oid) for oid in objects])

        world, player = obj(20, "controller"), obj(21, "player")
        objects = [
            obj(1, "title_screen", 'instance_create_layer(max(x, 0), y, "Effects", 3);'),
            obj(2, "logo", "if (finished) instance_destroy();"),
            obj(3, "effect", "instance_create_depth(0, 0, 0, 11); instance_create(0, 0, 6);"),
            obj(4, "singleton", "if ((instance_number(object_index) > 1)) { instance_destroy(); exit; }"),
            obj(5, "first_placement", "instance_destroy();"),
            obj(6, "target_placement", "instance_destroy();"),
            obj(7, "not_persistent", "instance_destroy();", False),
            obj(8, "title_transition", "with (title_screen) { if (done) instance_destroy(); }", False),
            obj(9, "late_screen", "instance_destroy();"),
            obj(10, "overlay", '// instance_destroy();\nwith (other) instance_destroy();'),
            obj(11, "particle"), world, player,
        ]
        rooms = [
            room(12, "stage", 6), room(10, "warning", 5),
            room(11, "Title", 1, 2, 4, 5, 6, 7, 10, 20, 21),
            room(15, "opening", 9),
        ]
        project = SimpleNamespace(objects=objects, rooms=rooms, metadata={"room_order": [10, 11, 12, 15]})
        matches = Matches(player_objects=[player], world_objects=[world])
        cleanup = cheats.boot_cleanup_objects(project, matches, 12)
        self.assertEqual(cleanup, (1, 2, 3, 11))
        self.assertEqual(cheats.boot_cleanup_objects(project, matches, 10), ())
        self.assertEqual(cheats.boot_world_objects(project, matches), (20,))

        class BootMachine(Machine):
            def call(self, name, args):
                if name == "instance_create_depth":
                    self.creations.append(args)
                    self.values["global.bossByte"] = 1
                if name == "room_goto":
                    self.assert_ready = ("global.boss", 0) in self.arrays and self.call("instance_exists", [20])
                return super().call(name, args)

        config = cheats.CheatConfig(start_room=12)
        machine = BootMachine()
        machine.creations = []
        machine.instances.update({oid: {"x": 0} for oid in (*cleanup, 4)})
        machine.run(cheats.init_state(config))
        boot = cheats.gm8_boot_warp(config, create_function="instance_create_depth", gm8=False,
                                    boot_cleanup=cleanup, boot_world=(20,))
        for _ in range(3):
            machine.run(boot)
        self.assertTrue(machine.assert_ready)
        self.assertEqual(machine.values["room"], 12)
        self.assertEqual(set(machine.instances), {0, 4, 20})
        self.assertEqual(machine.creations, [[0, 0, 0, 20]])
        machine.instances[1] = {"x": 0}
        machine.pressed.add(36)
        machine.run(boot)
        self.assertIn(1, machine.instances)
        self.assertEqual(len(machine.creations), 1)

        rooms[1].instances.append(Instance(0, 0, 20, 100020))
        self.assertEqual(cheats.boot_world_objects(project, matches), ())
        project.metadata.clear()
        self.assertEqual(cheats.boot_world_objects(project, matches), (20,))

    def test_audio_analysis_follows_native_load_alarms_and_keeps_the_music_controller(self):
        def obj(index, *events, **kwargs):
            return GameObject(index, f"object_{index}", events=[
                Event(kind, subtype, [Action(code)]) for kind, subtype, code in events
            ], **kwargs)

        def room(index, name, *objects):
            return Room(index, name, "", 800, 600, 50, False, 0,
                        instances=[Instance(2, 4, oid, 100000 + oid) for oid in objects])

        project = SimpleNamespace(
            rooms=[room(10, "", 2), room(11, "Title", 3, 4, 5), room(12, "stage", 6)],
            metadata={"room_order": [10, 11, 12]},
            scripts=[
                Script(0, "configure", 'global.binding = external_define("lib.dll", "FMODSoundAdd", 0, 0, 0);'),
                Script(1, "load_asset", 'return external_call((global).binding, argument0);'),
                Script(2, "load_bank", 'script_execute(1, "music.ogg");'),
                Script(3, "native_mix", "audio_play_sound(track, 1, true);"),
            ],
            objects=[
                obj(1, (2, 0, "alarm_set(5, 10);"), (2, 5, "load_bank();")),
                obj(2, (0, 0, "configure(); alarm[0] = 10;"), parent_index=1),
                obj(3, (7, 4, "native_mix();"), (2, 0, "instance_destroy();"), persistent=True),
                obj(4, (8, 0, "draw_self();"), (2, 0, "sound_play(effect); instance_destroy();"), persistent=True),
                obj(5, (2, 0, 'show_message("audio_group_load(1)"); // sound_add("track", 1, 0);')),
                obj(6, (2, 0, "audio_group_load(1);")),
            ],
        )
        startup = cheats.startup_audio(project)
        self.assertEqual(startup.alarms, ((2, (0, 5)),))
        self.assertEqual(cheats.boot_cleanup_objects(project, Matches(), 12, startup), (4,))

        for gm8, create in ((True, "instance_create"), (False, "instance_create_depth")):
            with self.subTest(gm8=gm8):
                config = cheats.CheatConfig(start_room=12)
                machine = Machine()
                machine.run(cheats.init_state(config))
                machine.instances[2] = {}
                machine.instances[4] = {}
                machine.arrays.update({("alarm", 0): 4, ("alarm", 5): -1})
                code = cheats.gm8_boot_warp(config, gm8=gm8, create_function=create,
                                           boot_cleanup=(4,), startup=startup)
                for _ in range(6):
                    machine.run(code)
                self.assertEqual(machine.values["room"], 10)
                self.assertFalse(machine.values["global.__iw_start_done"])
                self.assertIn(4, machine.instances)
                machine.arrays.update({("alarm", 0): -1, ("alarm", 5): 1})
                machine.run(code)
                self.assertEqual(machine.values["room"], 10)
                machine.arrays[("alarm", 5)] = -1
                machine.run(code)
                self.assertEqual(machine.values["room"], 12)
                self.assertNotIn(4, machine.instances)
                self.assertEqual([args[-1] for name, args in machine.calls if name == create], [3])

    def test_live_room_command_waits_to_acknowledge_while_startup_audio_loads(self):
        path = "iw_sl\\cmd.txt"
        args = [1, *([0] * (len(cheats.LIVE_OPTION_FIELDS) - 1)), 1, 12, -1, -1, 0, -1, -1]
        startup = cheats.StartupAudio(alarms=((2, (5,)),))
        for gm8, gms2 in ((True, False), (False, False), (False, True)):
            with self.subTest(gm8=gm8, gms2=gms2):
                machine = Machine()
                machine.run(cheats.init_state(cheats.CheatConfig()))
                machine.instances[2] = {}
                machine.arrays[("alarm", 5)] = 1
                machine.files[path] = "\n".join(map(str, args)) + "\n"
                code = cheats.live_sync_cmd(gms2, gm8=gm8, startup=startup)
                for alarm, room, ack in ((1, 10, 0), (6, 10, 0), (-1, 12, 1)):
                    machine.arrays[("alarm", 5)] = alarm
                    machine.values["global.__iw_ipc_t"] = 4
                    machine.run(code)
                    self.assertEqual(machine.values["room"], room)
                    self.assertEqual(machine.values["global.__iw_cmd_seq"], ack)
                    self.assertEqual(path in machine.files, not ack)
                    self.assertFalse(machine.handles)


    def test_page_warp_resets_both_global_and_present_world_difficulty(self):
        class WarpMachine(Machine):
            def call(self, name, args):
                if name == "variable_instance_exists":
                    return args[1] in self.instances[self._with_key]
                if name in ("room_goto_previous", "room_goto_next"):
                    self.at_warp = (self.values["global.difficulty"], self.values["global.nowDifficulty"],
                                    self.instances[20]["difficulty"])
                return super().call(name, args)

        for gm8, early, key in ((True, False, 33), (False, False, 34), (False, True, 34)):
            with self.subTest(gm8=gm8, early_vm=early, key=key):
                machine = WarpMachine()
                machine.run(cheats.init_state(cheats.CheatConfig()))
                machine.values.update({"room": 11, "global.difficulty": 3, "global.nowDifficulty": 4})
                machine.instances.update({20: {"difficulty": 5}, 21: {"object_index": 20}})
                machine.pressed.add(key)
                machine.run(cheats.hotkeys(world_index=20, gm8=gm8, early_vm=early))
                self.assertEqual(machine.at_warp, (0, 0, 5 if early else 0))
                self.assertNotIn("difficulty", machine.instances[21])

    def test_boot_native_save_waits_for_arrival_and_runs_once(self):
        class BootMachine(Machine):
            def call(self, name, args):
                if name == "room_goto":
                    self.pending_room = args[0]
                    return 0
                if name == "script_execute":
                    self.calls.append((name, args, self.values["x"], self.values["y"]))
                    return 0
                return super().call(name, args)

        cfg = cheats.CheatConfig(start_room=12, start_x=425, start_y=163, start_grav=-1)
        script = Script(7, "saveGame", 'if (argument0) sound_play(0); file_bin_write_byte(handle, room);')
        matches = SimpleNamespace(save_scripts=[script])
        room = SimpleNamespace(index=12, name="roomStage")
        project = SimpleNamespace(rooms=[room])
        call = boot_save_call(project, matches, cfg, True, True)
        self.assertEqual(call, "script_execute(7);")
        self.assertEqual(boot_save_call(project, matches, cfg, True, False), "")
        self.assertEqual(boot_save_call(project, matches, cfg, False, True), "")
        room.name = "roomTitle"
        self.assertEqual(boot_save_call(project, matches, cfg, True, True), "")
        room.name = "roomStage"
        script.code += "file_bin_write_byte(handle, argument1);"
        self.assertEqual(boot_save_call(project, matches, cfg, True, True), "")
        boot = cheats.gm8_boot_warp(cfg, 0, boot_save=call)
        restore = "with (0) {" + cheats.restore_player(cfg) + "}"
        for native_player in (True, False):
            with self.subTest(native_player=native_player):
                machine = BootMachine()
                machine.run(cheats.init_state(cfg))
                for name in ("gameStarted", "savenum", "savingRoom", "savingX", "savingY",
                             "saveRoom", "savePlayerX", "savePlayerY", "saveGrav"):
                    machine.values["global." + name] = 0
                machine.values["global.grav"] = 1
                for _ in range(3):
                    machine.run(boot)
                self.assertEqual((machine.pending_room, machine.values["global.saveRoom"]), (12, 0))
                machine.values["room"] = machine.pending_room
                machine.values["global.bossByte"] = 1
                if not native_player:
                    machine.instances.clear()
                machine.run(boot)
                self.assertEqual(machine.values["global.saveRoom"], 0)
                machine.run(restore)
                machine.run(boot)
                globals_ = ("gameStarted", "savenum", "savingRoom", "savingX", "savingY",
                            "saveRoom", "savePlayerX", "savePlayerY", "saveGrav")
                self.assertEqual([machine.values["global." + name] for name in globals_],
                                 [1, 1, 12, 425, 163, 12, 425, 163, -1])
                machine.pressed.add(36)
                machine.run(boot)
                machine.run(restore)
                machine.run(boot)
                calls = [call for call in machine.calls if call[0] == "script_execute"]
                self.assertEqual(calls, [("script_execute", [7], 425, 163)] if native_player else [])
                if native_player:
                    self.assertEqual([machine.arrays["global.boss", i] for i in range(8)], [0] * 8)

    def test_restart_mark_is_conditional_and_skips_comments_and_strings(self):
        class RestartMachine(Machine):
            def call(self, name, args):
                if name == "file_text_open_write" and self.write_fails:
                    return -1
                if name == "game_restart":
                    self.marked_at_restart = "iw_sl\\restarted.tmp" in self.files
                    return 0
                return super().call(name, args)

        untouched = b'// game_restart();\n/* game_restart(); */\ncaption = "game_restart();";\n'
        code = _mark_restarts(untouched + b"if (should_restart) game_restart(); else x = 0;")
        self.assertTrue(code.startswith(untouched))
        self.assertEqual(code.count(b'"restarted.tmp"'), 1)
        executable = code[len(untouched):].decode("ascii")
        for started, write_fails in ((None, False), (0, False), (1, False), (1, True)):
            with self.subTest(started=started, write_fails=write_fails):
                machine = RestartMachine()
                machine.write_fails = write_fails
                if started is not None:
                    machine.values["global.__iw_start_done"] = started
                machine.values["should_restart"] = 1
                machine.run(executable)
                self.assertEqual(machine.marked_at_restart, started == 1 and not write_fails)
                self.assertEqual(machine.handles, {})
                machine.values["should_restart"] = 0
                machine.run(executable)
                self.assertEqual(machine.values["x"], 0)

    def test_restart_suppresses_automatic_room_and_slot_boot_only(self):
        for config in (cheats.CheatConfig(start_room=12), cheats.CheatConfig(start_slot=4)):
            for marker in (None, "iw_sl\\restarted.tmp", "temp.dat", "temp"):
                with self.subTest(config=config, marker=marker):
                    machine = Machine()
                    machine.run(cheats.init_state(config))
                    if marker:
                        machine.files[marker] = ""
                    code = cheats.gm8_boot_warp(config)
                    for _ in range(4):
                        machine.run(code)
                    self.assertEqual(machine.values["global.__iw_start_done"], 1)
                    self.assertEqual(machine.values["room"], 12 if config.start_room and not marker else 10)
                    self.assertEqual(machine.values["global.__iw_cmd_load"], int(config.start_slot is not None and not marker))
                    self.assertNotIn("iw_sl\\restarted.tmp", machine.files)
                    if config.start_room and marker:
                        machine.pressed.add(36)
                        machine.run(code)
                        self.assertEqual(machine.values["room"], 12)
                        self.assertEqual(machine.values["global.__iw_start_save"], 0)

    def test_difficulty_is_corrected_before_direct_warps_and_preserved_for_slots(self):
        class WarpMachine(Machine):
            def call(self, name, args):
                if name == "room_goto":
                    self.difficulty_at_warp = self.values.get("global.difficulty")
                return super().call(name, args)

        for mode in ("boot_room", "boot_slot", "live"):
            for difficulty in (None, "3", 0, 1, 2, 3, 4):
                with self.subTest(mode=mode, difficulty=difficulty):
                    config = cheats.CheatConfig(start_room=12 if mode == "boot_room" else None,
                                                start_slot=4 if mode == "boot_slot" else None)
                    machine = WarpMachine()
                    machine.run(cheats.init_state(config))
                    if difficulty is not None:
                        machine.values["global.difficulty"] = difficulty
                    if mode == "live":
                        args = [1, *([0] * (len(cheats.LIVE_OPTION_FIELDS) - 1)), 1, 12, -1, -1, 0, -1, -1]
                        machine.files["iw_sl\\cmd.txt"] = "\n".join(map(str, args)) + "\n"
                        machine.values["global.__iw_ipc_t"] = 4
                        machine.run(cheats.live_sync_cmd())
                    else:
                        for _ in range(3):
                            machine.run(cheats.gm8_boot_warp(config))
                    if mode == "boot_slot":
                        self.assertEqual(machine.values["global.__iw_cmd_load"], 1)
                        self.assertEqual(machine.values.get("global.difficulty"), difficulty)
                    else:
                        expected = 0 if isinstance(difficulty, int) and difficulty >= 3 else difficulty
                        self.assertEqual(machine.difficulty_at_warp, expected)

    def test_native_save_position_preserves_each_room_field_type(self):
        for saving_room, save_room in (("", 10), (10, "")):
            with self.subTest(saving_room=saving_room, save_room=save_room):
                machine = Machine()
                machine.values.update({
                    "room": 12,
                    "global.savingRoom": saving_room, "global.savingX": 0, "global.savingY": 0,
                    "global.saveRoom": save_room, "global.savePlayerX": 0, "global.savePlayerY": 0,
                })
                machine.run(cheats._native_save_position(425, 163))
                self.assertEqual(machine.values["global.savingRoom"], "room12" if isinstance(saving_room, str) else 12)
                self.assertEqual(machine.values["global.saveRoom"], "room12" if isinstance(save_room, str) else 12)
                self.assertEqual([machine.values["global." + name] for name in
                                  ("savingX", "savingY", "savePlayerX", "savePlayerY")], [425, 163, 425, 163])

    def test_warp_uses_static_string_room_evidence_with_numeric_initialization(self):
        config = cheats.CheatConfig(start_room=12)
        for evidence in (
            'global.saveRoom = room_get_name(room);',
            'execute_string("room_goto(" + global.saveRoom + ");");',
            'jso_map_add_string(checkpoint, "room", global.saveRoom);',
            'room_goto(asset_get_index(global.saveRoom));',
            '',
        ):
            with self.subTest(evidence=evidence):
                project = SimpleNamespace(
                    scripts=[Script(0, "load_checkpoint", evidence)],
                    objects=[GameObject(0, "world", events=[Event(0, 0, [Action("""
                        global.saveRoom = 0;
                        global.savingRoom = 0;
                        // global.saveRoom = room_get_name(room);
                        text = "asset_get_index(global.saveRoom)";
                        global.savingRoom = room_get_name(room);
                    """)])])],
                )
                names = cheats.string_save_rooms(project)
                self.assertEqual(names, {"savingRoom", "saveRoom"} if evidence else {"savingRoom"})
                for source in (cheats.gm8_boot_warp(config, 0, string_rooms=names),
                               cheats.live_sync_cmd(player_index=0, string_rooms=names)):
                    self.assertIn("global.saveRoom = room_get_name(room);", source)
                    self.assertEqual("if (is_string(global.saveRoom))" in source, not evidence)
                    self.assertNotIn("if (is_string(global.savingRoom))", source)
                    machine = Machine()
                    machine.run(cheats.init_state(config))
                    machine.values.update({
                        "room": 12, "global.__iw_start_pos": 2, "global.__iw_start_done": 1,
                        "global.__iw_warp_room": 12, "global.saveRoom": 0, "global.savingRoom": 0,
                        "global.savePlayerX": 0, "global.savePlayerY": 0, "global.savingX": 0, "global.savingY": 0,
                    })
                    machine.run(source)
                    self.assertEqual(machine.values["global.saveRoom"], "room12" if evidence else 12)
                    self.assertEqual(machine.values["global.savingRoom"], "room12")

    def test_gms_warps_sync_save_data_and_persistent_map_in_memory(self):
        class SaveMachine(Machine):
            def call(self, name, args):
                if name == "ds_exists":
                    return args[1] == 1 and args[0] in self.checkpoints
                if name in ("ds_map_set", "ds_map_replace"):
                    handle, key, value = args
                    self.checkpoints[handle][key] = value
                    return 0
                if name == "variable_instance_exists":
                    return args[1] in self.instances[0]
                return super().call(name, args)

        setter = Script(0, "gml_Script_savedata_set", "ds_map_replace(global.saveData, argument0, argument1);")
        checkpoint = """
            gml_Script_savedata_set("room", room_get_name(room));
            gml_Script_savedata_set("playerX", x);
            gml_Script_savedata_set("playerY", y);
            gml_Script_savedata_set("grav", global.grav);
            gml_Script_savedata_set("xScale", xScale);
            gml_Script_savedata_set("saved", 1);
        """
        direct = """
            ds_map_set(global.persistentSaveData, "room", room_get_name(room));
            ds_map_set(global.persistentSaveData, "x", x);
            ds_map_set(global.persistentSaveData, "y", y);
            ds_map_set(global.persistentSaveData, "grav", global.grav);
            ds_map_set(global.persistentSaveData, "image_xscale", image_xscale);
            ds_map_set(global.persistentSaveData, "saved", 1);
        """
        config = cheats.CheatConfig(start_room=12)
        for mirror in (False, True):
            code = checkpoint if mirror else checkpoint + direct
            project = SimpleNamespace(scripts=[setter], objects=[GameObject(
                0, "checkpoint", events=[Event(0, 0, [Action(code)])])])
            save_map = native_warp_save_map(project, {"ds_map_replace", "ds_exists"})
            boot = cheats.gm8_boot_warp(config, 0, "instance_create_depth", gm8=False, warp_save_map=save_map)
            live = cheats.live_sync_cmd(True, gm8=False, player_index=0, warp_save_map=save_map)
            for source in (boot, live):
                with self.subTest(mirror=mirror, boot=source == boot):
                    form = SimpleNamespace(bytecode=17, variables=[], functions=[], strings=[], variable_counts=())
                    Assembler(Symbols(form)).compile(source)
                    machine = SaveMachine()
                    machine.checkpoints = {9: {}, 10: {}}
                    machine.run(cheats.init_state(config))
                    machine.values.update({
                        "room": 12, "global.__iw_start_pos": 2, "global.__iw_start_done": 1,
                        "global.__iw_warp_room": 12, "global.grav": -1,
                        "global.saveData": 9, "global.persistentSaveData": 10,
                    })
                    machine.instances[0].update(x=222, y=344, xScale=-1, image_xscale=1)
                    machine.run(source)
                    expected = dict(room="room12", grav=-1, saved=1)
                    primary = dict(expected, playerX=222, playerY=344, xScale=-1)
                    other = primary if mirror else dict(expected, x=222, y=344, image_xscale=1)
                    self.assertEqual(machine.checkpoints, {9: primary, 10: other})
                    self.assertEqual(machine.files, {})

    def test_gms_warps_sync_native_save_map_in_memory(self):
        form = SimpleNamespace(bytecode=17, variables=[], functions=[], strings=[], variable_counts=())
        symbols = Symbols(form)

        def round_trip(source):
            compiled = Assembler(symbols).compile(source)
            code = Code(0, "test", 0, 0, len(compiled.data), instructions=tuple(
                instructions(compiled.data, 0, len(compiled.data), form.bytecode)))
            return decompile(code, {pos: ref for ref, pos, _ in compiled.references}, symbols.extra_strings)

        native = round_trip("""
        if (ds_exists(global.saveMap, 1)) {
            ds_map_set(global.saveMap, "stage", room_get_name(room));
            ds_map_set(global.saveMap, "spawn_x", x);
            ds_map_set(global.saveMap, "spawn_y", y);
            ds_map_set(global.saveMap, "direction", xScale);
            ds_map_set(global.saveMap, "playerGrav", global.grav);
            ds_map_set(global.saveMap, "progress", 50);
        }
        """)
        project = SimpleNamespace(scripts=[Script(0, "write_checkpoint", native)], objects=[
            GameObject(0, "preview", events=[Event(0, 0, [Action(
                'ds_map_set(global.saveMap, "preview_x", x);'
            )])]),
        ])
        functions = {func.name for func in symbols.functions}
        save_map = native_warp_save_map(project, functions)
        self.assertEqual(save_map, ("ds_map_set", {"saveMap": {
            "room": '"stage"', "x": '"spawn_x"', "y": '"spawn_y"',
            "xscale": '"direction"', "grav": '"playerGrav"',
        }}))
        self.assertIsNotNone(native_warp_save_map(project, functions - {"ds_exists"}))
        self.assertIsNone(native_warp_save_map(project, functions - {"ds_map_set", "ds_map_replace"}))
        indexed = SimpleNamespace(scripts=[Script(0, "write_indexed", native.replace("spawn_x\", x", "spawn_x\", (9).x").replace("spawn_y\", y", "spawn_y\", (9).y"))], objects=[])
        self.assertEqual(native_warp_save_map(indexed, functions - {"ds_exists"}), save_map)
        commented = SimpleNamespace(scripts=[Script(0, "unused", "/*" + native + "*/")], objects=[])
        self.assertIsNone(native_warp_save_map(commented, functions))

        source = cheats._sync_warp_save((0,), "global.__iw_warp_room == room",
                                       "global.__iw_warp_room = -1;", save_map=save_map)
        text = round_trip(source)
        self.assertIn('ds_exists(global.saveMap, 1)', text)
        for key, value in (("stage", "room_get_name(room)"), ("spawn_x", "x"), ("spawn_y", "y"),
                           ("direction", "xScale"), ("playerGrav", "global.grav")):
            self.assertIn(f'ds_map_set(global.saveMap, "{key}", {value});', text)
        self.assertNotIn("file_", text)

        class SaveMachine(Machine):
            def call(self, name, args):
                if name == "ds_exists":
                    self.map_checks.append(tuple(args))
                    return args == [9, 1]
                if name == "ds_map_set":
                    handle, key, value = args
                    self.checkpoint[key] = value
                    return 0
                if name == "variable_instance_exists":
                    return args[1] in self.instances[0]
                return super().call(name, args)

        config = cheats.CheatConfig(start_room=12)
        boot = cheats.gm8_boot_warp(config, 0, "instance_create_depth", gm8=False, warp_save_map=save_map)
        live = cheats.live_sync_cmd(True, player_index=0, gm8=False, warp_save_map=save_map)
        for source in (boot, live):
            self.assertIn('ds_map_set(global.saveMap, "stage", room_get_name(room));', round_trip(source))
        for mode, handle, checkpoint in (
            ("boot", 9, {}),
            ("live", 9, {"stage": "old", "spawn_x": 20, "spawn_y": 30, "progress": 70}),
            ("boot", None, {}),
            ("live", 8, {}),
        ):
            with self.subTest(mode=mode, handle=handle):
                machine = SaveMachine()
                machine.checkpoint = checkpoint.copy()
                machine.map_checks = []
                machine.run(cheats.init_state(config))
                machine.values.update({
                    "room": 12, "global.__iw_start_pos": 2, "global.__iw_start_done": 1,
                    "global.__iw_warp_room": 12, "global.grav": -1,
                })
                if handle is not None:
                    machine.values["global.saveMap"] = handle
                machine.instances[0].update(x=222, y=344, xScale=-1)
                sync = boot if mode == "boot" else live
                machine.run(sync)
                expected = checkpoint.copy()
                if handle == 9:
                    expected.update(stage="room12", spawn_x=222, spawn_y=344, direction=-1, playerGrav=-1)
                self.assertEqual(machine.checkpoint, expected)
                self.assertEqual(machine.map_checks, [] if handle is None else [(handle, 1)])
                machine.instances[0].update(x=5, y=10)
                machine.run(sync)
                self.assertEqual(machine.checkpoint, expected)
                self.assertEqual(machine.files, {})

        machine = SaveMachine()
        machine.checkpoint = {}
        machine.map_checks = []
        machine.run(cheats.init_state(config))
        machine.values.update({
            "room": 12, "global.saveMap": 9, "global.grav": 1,
            "global.__iw_paused": 1, "global.__iw_ipc_t": 4,
        })
        paused = cheats.live_sync_cmd(True, before_warp="global.__iw_paused = 0;", player_index=0, gm8=False)
        args = [1, *([0] * (len(cheats.LIVE_OPTION_FIELDS) - 1)), 1, 12, 425, 163, 0, -1, -1]
        machine.files["iw_sl\\cmd.txt"] = "\n".join(map(str, args)) + "\n"
        player = machine.instances.pop(0)
        machine.run(paused)
        self.assertEqual(machine.values["global.__iw_warp_room"], 12)
        self.assertEqual(machine.checkpoint, {})
        machine.instances[0] = player
        player["xScale"] = 1
        machine.run(live)
        self.assertEqual(machine.checkpoint, {})
        machine.run("with (0) {" + cheats.restore_player(config) + "}")
        machine.run(live)
        self.assertEqual(machine.checkpoint, {
            "stage": "room12", "spawn_x": 425, "spawn_y": 163, "direction": 1, "playerGrav": 1,
        })
        self.assertEqual(machine.files, {})

    def test_live_and_page_warps_update_restart_position(self):
        class DeferredWarp(Machine):
            def call(self, name, args):
                if name in ("room_goto", "room_goto_next", "room_goto_previous"):
                    self.pending_room = args[0] if args else self.values["room"] + (1 if name.endswith("next") else -1)
                    return 0
                return super().call(name, args)

        cfg = cheats.CheatConfig()
        for live, player_present in ((True, True), (True, False), (False, True)):
            with self.subTest(live=live, player_present=player_present):
                machine = DeferredWarp()
                machine.run(cheats.init_state(cfg))
                machine.values.update({
                    "global.gameStarted": 0, "global.savenum": 0, "global.savingRoom": 10,
                    "global.savingX": 100, "global.savingY": 200,
                    "global.saveRoom": 10, "global.savePlayerX": 100, "global.savePlayerY": 200,
                    "global.grav": -1, "global.saveGrav": 1,
                })
                ipc = cheats.live_sync_cmd(player_index=0)
                if live:
                    args = [1, *([0] * (len(cheats.LIVE_OPTION_FIELDS) - 1)), 1, 11, 425, 163, 0, -1, -1]
                    machine.files["iw_sl\\cmd.txt"] = "\n".join(map(str, args)) + "\n"
                    machine.values["global.__iw_ipc_t"] = 4
                    machine.run(ipc)
                else:
                    machine.pressed.add(34)
                    machine.run(cheats.hotkeys())
                    machine.pressed.clear()
                self.assertEqual(machine.pending_room, 11)
                self.assertEqual(machine.values["global.gameStarted"], 1)
                self.assertEqual(machine.values["global.savenum"], 1)
                self.assertEqual(machine.values["global.saveRoom"], 10)
                machine.values["room"] = machine.pending_room
                machine.instances[0].update(x=222, y=344)
                if not player_present:
                    machine.instances.clear()
                if live and player_present:
                    machine.run(ipc)
                    self.assertEqual(machine.values["global.saveRoom"], 10)
                    machine.values["global.__iw_lock_new"] = 0
                    machine.run("with (0) {" + cheats.restore_player(cfg) + "}")
                machine.run(ipc)
                position = [11, 425, 163] if live else [11, 222, 344]
                self.assertEqual([machine.values["global." + k] for k in ("savingRoom", "savingX", "savingY")], position)
                self.assertEqual([machine.values["global." + k] for k in ("saveRoom", "savePlayerX", "savePlayerY")], position)
                self.assertEqual(machine.values["global.saveGrav"], -1)
                self.assertEqual(machine.values["global.__iw_warp_room"], -1)

    def test_early_vm_first_frame_initializes_trainer_globals(self):
        class EarlyVM(Machine):
            def get(self, key):
                name = key[1] if isinstance(key, tuple) else key
                if name.startswith("global.__iw_"):
                    if isinstance(key, tuple):
                        return self.arrays[name, int(self.expr(key[2]))]
                    return self.values[name]
                return super().get(key)

            def call(self, name, args):
                if name == "variable_global_exists":
                    return args[0].startswith("__iw_") or "global." + args[0] in self.values
                return super().call(name, args)

        cfg = cheats.CheatConfig(inf_jump=True, hit_count=True, hp_max=3, timer=True)
        machine = EarlyVM(zero_uninit=True)
        machine.run(cheats.init_state(cfg, force=True))
        for name, value in (("hready", 1), ("halign", 0), ("valign", 0)):
            self.assertEqual(machine.values["global.__iw_" + name], value)
        machine.run(cheats.main_step(cfg, 0, vm_slots=True))
        machine.pressed = {16}
        machine.run(cheats.player_step(cfg))
        self.assertTrue(machine.run(cheats.death_guard(cfg)))
        machine.run(cheats.overlay(cfg, gms=True, alignment_getters=False))
        self.assertEqual(machine.values["global.__iw_hits"], 1)
        self.assertEqual(machine.values["vspeed"], -8.5)

    def test_gravity_direction_and_capture_use_numeric_operands(self):
        class TypedVM(Machine):
            def expr(self, node):
                if isinstance(node, tuple) and node[0] == "*":
                    left, right = map(self.expr, node[1:])
                    if type(left) is bool or type(right) is bool:
                        raise TypeError((left, right))
                    return left * right
                return super().expr(node)

        cfg = cheats.CheatConfig(inf_jump=True)
        step = cheats.player_step(cfg)
        slots = cheats.slot_step(0, "", False, True, None, "instance_create", (), has_reverse=True)
        for reverse, direction, angle in ((0, 1, 270), (1, -1, 90)):
            with self.subTest(reverse=reverse):
                machine = TypedVM()
                machine.run(cheats.init_state(cfg))
                machine.values.update(gravity=0.4, gravity_direction=angle)
                machine.pressed = {16}
                machine.run(step)
                self.assertEqual(machine.values["vspeed"], -8.5 * direction)
                machine.values.update(gravity=0, **{"global.reverse": reverse})
                machine.pressed = {118}
                machine.run(slots)
                self.assertEqual(int(machine.files["iw_sl\\s1.txt"].splitlines()[4]), direction)

    def test_multiphase_step_routes_inherit_and_use_called_scripts(self):
        jump = Script(0, "playerJump", "vspeed = -8;")
        cut = Script(1, "shortenJump", "vspeed *= 0.4;")
        movement = Script(2, "movePlayer", "if (collision_line(x, y, x, y+vspeed, 3, 0, 0)) vspeed = 0;")
        begin = Event(3, 1, [Action(
            "movePlayer(); if (keyboard_check_pressed(controller.jumpKey)) and !place_free(x, y-4) { playerJump(); }"
        )])
        end = Event(3, 2, [Action("if (keyboard_check_released(controller.jumpKey)) shortenJump();")])
        parent = GameObject(1, "parent", events=[begin])
        tick = Event(3, 0, [Action("ticks += 1;")])
        player = GameObject(2, "player", parent_index=1, events=[tick, end])
        project = SimpleNamespace(objects=[parent, player], scripts=[jump, cut, movement])
        step = reliable_player_steps(project, [player])[2]
        self.assertIn("movePlayer", step)
        self.assertEqual(cheats.jump_cancel_actions(project, step, player=player), (
            "keyboard_check(controller.jumpKey)", "keyboard_check_pressed(controller.jumpKey)", jump, cut, False,
        ))
        self.assertEqual(cheats.pixel_nudge_blocks(project, step, player=player), ())
        self.assertTrue(cheats.standard_jump(step, project=project, player=player))
        parent.events.clear()
        self.assertIn("shortenJump", reliable_player_steps(project, [player])[2])
        tick.actions[0].code = "vspeed = 0;"
        self.assertIn("vspeed", reliable_player_steps(project, [player])[2])

    def test_classic_trigger_conditions_supply_native_jump_keys(self):
        data = bytearray()
        blocks = []
        for condition in ("return enabled && keyboard_check_pressed(controller.jumpKey)",
                          "return keyboard_check_released(controller.jumpKey);"):
            start = len(data)
            compressed = zlib.compress(pack(1, 800) + pascal("") + pascal(condition) + pack(0) + pascal(""))
            data.extend(pascal(compressed))
            blocks.append((start, len(data)))
        jump = Script(0, "playerJump", "vspeed = -8;")
        cut = Script(1, "halveJump", "vspeed *= 0.5;")
        player = GameObject(0, "player", events=[
            Event(3, 1, [Action("if (!place_free(x, y+1)) vspeed = 0;")]),
            Event(11, 0, [Action("playerJump();")]),
            Event(11, 1, [Action("halveJump();")]),
        ])
        project = SimpleNamespace(objects=[player], scripts=[jump, cut],
                                  source=SimpleNamespace(engine="gm80"), metadata={"triggers": blocks})
        step = reliable_player_steps(project, [player])[0]
        self.assertEqual(cheats.jump_cancel_actions(project, step, player=player, gm8_data=data), (
            "keyboard_check(controller.jumpKey)", "keyboard_check_pressed(controller.jumpKey)", jump, cut, False,
        ))

    def test_custom_vertical_speed_is_used_for_native_and_infinite_jump(self):
        jump = Script(0, "playerJump", "vs = -8;")
        step = """if (keyboard_check_pressed(vk_shift)) playerJump();
        if (keyboard_check_released(vk_shift)) { if (vs < 0) vs *= 0.5; }
        if (!place_meeting(x, y + sign(vs), 7)) y += sign(vs);"""
        project = SimpleNamespace(objects=[], scripts=[jump])
        held, pressed, _, cut, dash = cheats.jump_cancel_actions(project, step)
        velocity = cheats.player_jump_speed(step, project=project)
        self.assertEqual(velocity, "vs")
        self.assertEqual(cut, "if (vs < 0) { vs = vs * 0.5; }")
        cfg = cheats.CheatConfig(inf_jump=True, inputs=cheats.InputSettings(jump_cancel=True, bunny_hop=True))
        actions = (held, pressed, jump.code, cut, dash)
        machine = Machine()
        machine.run(cheats.init_state(cfg))
        machine.values.update(vs=0, onPlatform=1)
        machine.pressed = {16}
        machine.run(cheats.player_step(cfg, vertical_speed=velocity, phase="step", jc_actions=actions))
        self.assertEqual(machine.values["vs"], -8.5)
        machine.pressed = {cfg.inputs.jump_cancel_key}
        machine.run(cheats.player_step(cfg, vertical_speed=velocity, phase="step", jc_actions=actions))
        self.assertEqual(machine.values["vs"], -4)
        machine.pressed.clear()
        machine.values["vs"] = 0
        machine.held = {cfg.inputs.bunny_hop_key}
        machine.run(cheats.player_step(cfg, vertical_speed=velocity, phase="end_step", jc_actions=actions,
                                      platform_exists='variable_local_exists("onPlatform")'))
        self.assertEqual(machine.values["vs"], -8)

    def test_death_variants_require_evidence_and_exclude_helpers(self):
        scripts = [
            Script(0, "killPlayer", "exit;"),
            Script(1, "scr_mode_killRocket", "instance_destroy();"),
            Script(2, "scr_mode_damagePlayer", "shield.hp += -1;"),
            Script(3, "variant_killClone", "instance_create(x,y,blood); instance_destroy(); room_goto(2);"),
            Script(4, "stingHurt", "damage_pending = 1;"),
            Script(5, "variant_killKid", "// instance_destroy()\nscore += 1;"),
            Script(6, "killPlayerCutscene", "with (player) { instance_create(x,y,blood); instance_destroy(); }"),
            Script(7, "display_DamageNumber", "instance_destroy();"),
            Script(8, "handler_event_warp", "room_goto(2);"),
            Script(9, "buttonHurt", "damage_pending = 1;"),
            Script(10, "stage_hurtKid", "shield.hp -= 1; room_goto(2);"),
            Script(11, "portalHurt", "damage_pending = 1;"),
            Script(12, "updateSystem", "instance_destroy();"),
        ]
        player = GameObject(0, "player", events=[
            Event(4, 2, [Action("display_DamageNumber(); updateSystem();")]),
        ])
        hazard = GameObject(1, "spike", events=[
            Event(4, 0, [Action("script_execute(4);")]),
        ])
        keyed = GameObject(2, "killer_switch", events=[
            Event(4, 0, [Action("if (keyboard_check(vk_up)) buttonHurt();")]),
        ])
        portal = GameObject(3, "killer_portal", events=[
            Event(4, 0, [Action("portalHurt(); handler_event_warp();")]),
        ])
        project = SimpleNamespace(objects=[player, hazard, keyed, portal], scripts=scripts, rooms=[], metadata={})
        self.assertEqual({s.index for s in analyze(project).kill_scripts}, {0, 1, 2, 3, 4})

    def test_timer_draws_each_row_and_background_at_the_measured_height(self):
        class FontMachine(Machine):
            def call(self, name, args):
                if name == "string_height":
                    return self.height
                return super().call(name, args)

        cfg = cheats.CheatConfig(timer=True)
        for height, spacing in ((10, 15), (30, 32)):
            with self.subTest(height=height):
                machine = FontMachine()
                machine.height = height
                machine.run(cheats.init_state(cfg))
                machine.values["global.__iw_t_cnt"] = 1
                machine.arrays["global.__iw_sp", 0] = "split"
                machine.run(cheats.overlay(cfg))
                row_y = {text: y for x, y, text in machine.draw}
                self.assertEqual(row_y["RM 0:00.00"] - row_y["0:00.00"], spacing)
                self.assertEqual(row_y["split"] - row_y["RM 0:00.00"], spacing)
                frame = next(args for name, args in machine.calls if name == "draw_rectangle")
                self.assertEqual(frame[3] - frame[1], 4 + 3 * spacing)
                occlusion = next(args for name, args in machine.calls if name == "collision_rectangle")
                self.assertEqual(frame[:4], occlusion[:4])

    def test_publish_files_preserves_existing_saves_but_refreshes_patched_payload(self):
        import tempfile
        from pathlib import Path
        from iwtoolkit.web.server import publish_files

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            stage1, stage2, out = root / "stage1", root / "stage2", root / "out"
            stage1.mkdir()
            (stage1 / "game_iwmod.exe").write_bytes(b"exe_v1")
            (stage1 / "data.win").write_bytes(b"win_v1")
            (stage1 / "save3").write_bytes(b"orig_save3")
            (stage1 / "Data").mkdir()
            (stage1 / "Data" / "config.ini").write_text("vol=100", encoding="utf-8")

            publish_files(stage1, out, preserve_existing_aux=True)
            self.assertEqual((out / "save3").read_bytes(), b"orig_save3")
            self.assertEqual((out / "game_iwmod.exe").read_bytes(), b"exe_v1")

            # Simulate player making progress inside the toolkit output directory.
            (out / "save3").write_bytes(b"new_progress_stage5")
            (out / "Data" / "config.ini").write_text("vol=60", encoding="utf-8")

            stage2.mkdir()
            (stage2 / "game_iwmod.exe").write_bytes(b"exe_v2")
            (stage2 / "data.win").write_bytes(b"win_v2")
            (stage2 / "save3").write_bytes(b"orig_save3")
            (stage2 / "save4").write_bytes(b"new_seed_save4")
            (stage2 / "Data").mkdir()
            (stage2 / "Data" / "config.ini").write_text("vol=100", encoding="utf-8")

            publish_files(stage2, out, preserve_existing_aux=True)
            self.assertEqual((out / "game_iwmod.exe").read_bytes(), b"exe_v2")
            self.assertEqual((out / "data.win").read_bytes(), b"win_v2")
            self.assertEqual((out / "save3").read_bytes(), b"new_progress_stage5")
            self.assertEqual((out / "Data" / "config.ini").read_text(encoding="utf-8"), "vol=60")
            self.assertEqual((out / "save4").read_bytes(), b"new_seed_save4")

            # Export mode (preserve_existing_aux=False) still updates changed non-payload files.
            publish_files(stage2, out, preserve_existing_aux=False)
            self.assertEqual((out / "save3").read_bytes(), b"orig_save3")

    def test_publish_files_refreshes_gms_options_ini_but_preserves_gm8_options_ini(self):
        import tempfile
        from pathlib import Path
        from iwtoolkit.web.server import publish_files

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            # GMS payload refreshes options.ini even with preserve_existing_aux=True.
            s1, s2, out_gms = root / "gms1", root / "gms2", root / "out_gms"
            s1.mkdir(); s2.mkdir()
            (s1 / "data.win").write_bytes(b"v1")
            (s1 / "options.ini").write_text("[Windows]\nSleepMargin=1\n", encoding="utf-8")
            publish_files(s1, out_gms, preserve_existing_aux=True)
            (s2 / "data.win").write_bytes(b"v2")
            (s2 / "options.ini").write_text("[Windows]\nSleepMargin=15\n", encoding="utf-8")
            publish_files(s2, out_gms, preserve_existing_aux=True)
            self.assertIn("SleepMargin=15", (out_gms / "options.ini").read_text(encoding="utf-8"))

            # GM8 payload keeps player-modified options.ini intact.
            g1, g2, out_gm8 = root / "gm8_1", root / "gm8_2", root / "out_gm8"
            g1.mkdir(); g2.mkdir()
            (g1 / "game_iwmod.exe").write_bytes(b"v1")
            (g1 / "options.ini").write_text("volume=100\n", encoding="utf-8")
            publish_files(g1, out_gm8, preserve_existing_aux=True)
            (out_gm8 / "options.ini").write_text("volume=40\n", encoding="utf-8")
            (g2 / "game_iwmod.exe").write_bytes(b"v2")
            (g2 / "options.ini").write_text("volume=100\n", encoding="utf-8")
            publish_files(g2, out_gm8, preserve_existing_aux=True)
            self.assertEqual((out_gm8 / "options.ini").read_text(encoding="utf-8"), "volume=40\n")

    def test_repair_gms_options_ini_raises_low_sleep_margin(self):
        import tempfile
        from pathlib import Path
        from iwtoolkit.gms.patcher import repair_gms_options_ini

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Missing file -> creates [Windows] SleepMargin=15
            self.assertTrue(repair_gms_options_ini(root))
            self.assertIn("SleepMargin=15", (root / "options.ini").read_text(encoding="utf-8"))

            # Existing SleepMargin=1 -> upgraded while keeping other keys
            (root / "options.ini").write_text(
                "[Windows]\r\nCreateTexturesOnDemand=0\r\nAlternateSyncMethod=0\r\nSleepMargin=1\r\n",
                encoding="utf-8",
            )
            self.assertTrue(repair_gms_options_ini(root))
            text = (root / "options.ini").read_text(encoding="utf-8")
            self.assertIn("SleepMargin=15", text)
            self.assertIn("AlternateSyncMethod=0", text)

            # Already >= 15 -> untouched
            (root / "options.ini").write_text("[Windows]\nSleepMargin=20\n", encoding="utf-8")
            self.assertFalse(repair_gms_options_ini(root))
            self.assertIn("SleepMargin=20", (root / "options.ini").read_text(encoding="utf-8"))

    def test_copy_game_files_skips_companion_worm_sibling_exe_and_av_blocked_aux(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from iwtoolkit.models import copy_game_files, replace_file

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src, out_gm8, out_gms = root / "src", root / "out_gm8", root / "out_gms"
            src.mkdir()
            (src / "MyGame.exe").write_bytes(b"MZ" + b"\0" * 2048)
            (src / "MyGameSrv.exe").write_bytes(b"MZ" + b"\0" * 56000)
            (src / "OtherHelper.exe").write_bytes(b"MZ" + b"\0" * 2048)
            (src / "bgm.ogg").write_bytes(b"OggS")
            (src / "blocked.dll").write_bytes(b"MZ")

            real_replace = replace_file

            def flaky_replace(dest, content):
                if dest.name == "blocked.dll":
                    raise PermissionError(13, "Access denied", str(dest))
                return real_replace(dest, content)

            with patch("iwtoolkit.models.replace_file", side_effect=flaky_replace):
                copy_game_files(src, out_gm8, exclude=src / "MyGame.exe", skip_exe=True, skip_blocked=True)
                copy_game_files(src, out_gms, exclude=None, skip_exe=False, skip_blocked=True)

            # GM8 skips all sibling .exe (including worm) and AV-blocked aux, keeps real media
            self.assertTrue((out_gm8 / "bgm.ogg").is_file())
            self.assertFalse((out_gm8 / "MyGameSrv.exe").exists())
            self.assertFalse((out_gm8 / "OtherHelper.exe").exists())
            self.assertFalse((out_gm8 / "blocked.dll").exists())

            # GMS loose keeps real runner + other exes, skips companion *Srv.exe worm and AV-blocked aux
            self.assertTrue((out_gms / "MyGame.exe").is_file())
            self.assertTrue((out_gms / "OtherHelper.exe").is_file())
            self.assertTrue((out_gms / "bgm.ogg").is_file())
            self.assertFalse((out_gms / "MyGameSrv.exe").exists())
            self.assertFalse((out_gms / "blocked.dll").exists())



