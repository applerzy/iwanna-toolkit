"""2A regression checks for startup diagnostics and conservative injection."""

from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

from iwtoolkit.cheats import CheatConfig, assess_patch_safety, player_routes
from iwtoolkit.detector import detect, load_form
from iwtoolkit.gm8 import opengmk, patcher as gm8_patch
from iwtoolkit.gm8.crypto import pe_sections
from iwtoolkit.gm8.reader import read_game as read_gm8
from iwtoolkit.gms import patcher as gms_patch
from iwtoolkit.gms.reader import read_game as read_gms
from iwtoolkit.heuristics import Matches, analyze, event_code, safe_world_host
from iwtoolkit.models import Action, Event, FormatError, GameObject, GameSource, Project, Script, pack, workspace_temp
from iwtoolkit.web import server

from test_core import KAMILIA, MIGICAN, SAMPLES, requires_samples
from test_gms_snapshot import empty_room_form


class SafeStartup(unittest.TestCase):
    def test_directory_prefers_main_game_over_larger_helpers(self):
        with workspace_temp() as temp:
            folder = Path(temp) / "Orbit Game"
            folder.mkdir()
            names = {"a_keyconfig": 98, "b_OnlineScore": 99, "orbit_game": 15, "unrelated": 34}
            for name, size in names.items():
                (folder / f"{name}.exe").write_bytes(bytes(size))

            def inspect(path):
                return GameSource(path, "gm81")

            with patch("iwtoolkit.detector.inspect_file", side_effect=inspect):
                self.assertEqual(detect(folder).path.name, "orbit_game.exe")
                self.assertEqual(detect(folder / "a_keyconfig.exe").path.name, "a_keyconfig.exe")
                (folder / "data.win").write_bytes(empty_room_form(14))
                self.assertEqual(detect(folder).path.name, "data.win")

    def test_directory_uses_size_to_break_equal_name_similarity(self):
        with workspace_temp() as temp:
            folder = Path(temp) / "Orbit"
            folder.mkdir()
            (folder / "OrbitA.exe").write_bytes(b"a")
            (folder / "OrbitB.exe").write_bytes(b"bbb")
            (folder / "Orbit.exe").write_bytes(b"unknown")
            with patch("iwtoolkit.detector.inspect_file",
                       side_effect=lambda path: GameSource(path, "unknown" if path.stem == "Orbit" else "gm80")):
                self.assertEqual(detect(folder).path.name, "OrbitB.exe")

    @requires_samples(KAMILIA)
    def test_cab_detects_yyc_form_inside_main_executable(self):
        raw = (SAMPLES / KAMILIA).read_bytes()
        _, _, _, at = pe_sections(raw)[b".rsrc"]
        section = bytearray(raw[:at + 36])
        section[at:at + 36] = b"MSCF" + pack(0, 36) + bytes(24)
        section[at + 25] = 1

        def extract(_data, _offset, _size, target):
            target.mkdir()
            (target / "helper.exe").write_bytes(b"MZ")
            (target / "main.exe").write_bytes(raw)

        with workspace_temp() as temp, patch("iwtoolkit.detector.extract_cab", side_effect=extract) as cab:
            outer = Path(temp) / "packed.exe"
            outer.write_bytes(section)
            source = detect(outer)
            self.assertEqual((source.engine, source.yyc, source.member), ("gms_cab_sfx", True, "main.exe"))
            self.assertEqual(load_form(source), load_form(detect(SAMPLES / KAMILIA)))
            entry = server.ProjectCache().get(outer)
            self.assertFalse(entry.metadata()["can_patch"])
            self.assertTrue(entry.metadata()["can_export"])
            with self.assertRaisesRegex(FormatError, "YYC.*直接运行原版"):
                entry.patch_game(Path(temp) / "rejected", CheatConfig())
            self.assertEqual(cab.call_count, 1)

    def test_acrv_is_rejected_before_vm_rewrite(self):
        raw = empty_room_form(16)
        body = raw[8:] + b"ACRV" + pack(4, 0)
        project, form = read_gms(b"FORM" + pack(len(body)) + body)
        with patch.object(gms_patch, "relocate_form") as rewrite:
            with self.assertRaisesRegex(FormatError, "ACRV.*防止启动闪退.*直接运行原版"):
                gms_patch.patch_data(None, project.source, CheatConfig(), parsed=(project, form))
            rewrite.assert_not_called()

    @requires_samples(MIGICAN)
    def test_capabilities_require_an_active_movement_route(self):
        project, *_ = read_gm8((SAMPLES / MIGICAN).read_bytes(), lazy=True)
        matches = analyze(project)
        self.assertTrue(assess_patch_safety(project, matches, CheatConfig())["can_autofire"])
        self.assertTrue(assess_patch_safety(project, matches, CheatConfig())["can_god"])
        player = matches.player_objects[0]
        player.events = [e for e in player.events if e.kind != 3]
        safety = assess_patch_safety(project, matches, CheatConfig())
        self.assertFalse(safety["can_teleport"])
        self.assertFalse(safety["can_autofire"])
        self.assertFalse(safety["can_god"])
        self.assertTrue(safety["warnings"])

    @requires_samples(MIGICAN)
    def test_obfuscated_shoot_script_detected_from_player_step(self):
        project, *_ = read_gm8((SAMPLES / MIGICAN).read_bytes(), lazy=True)
        for scr in project.scripts:
            if scr and "shoot" in scr.name.casefold():
                scr.name = "c_obf_fire_123"
                scr.code = "if (ammo > 0) { instance_create(x, y, 12); ammo -= 1; }"
        player = analyze(project).player_objects[0]
        step = next(ev for ev in player.events if ev.kind == 3 and ev.subtype == 0)
        step.actions[0].code += "\nif (keyboard_check_pressed(ord('Z'))) { c_obf_fire_123(); }\n"
        matches = analyze(project)
        self.assertTrue(any(s.name == "c_obf_fire_123" for s in matches.shoot_scripts))

    def test_player_shot_with_optional_argument_outranks_other_key_skill(self):
        for name, call, kind in (
            ("playerShot", "playerShot(0)", 3),
            ("scrPlayerShot", "scrPlayerShot(false)", 9),
            ("playerShot", "playerShot()", 3),
            ("playerShoot", "playerShoot()", 3),
            ("scrPlayerShoot", "scrPlayerShoot()", 9),
        ):
            with self.subTest(name=name, call=call, event=kind):
                code = 'if (keyboard_check_pressed(ord("Q"))) instance_create(x, y, 2);'
                skill = Script(0, "castSpell", code)
                shot_code = "if (!argument0) instance_create(x, y, 1);" if "Shot" in name else (
                    "if (keyboard_check_pressed(global.shootButton)) instance_create(x, y, 1);"
                )
                shot = Script(1, name, shot_code)
                events = [Event(3, 0, [Action(code="hspeed = 0;")])]
                calls = f"castSpell(); {call};"
                if kind == 3:
                    events[0].actions.append(Action(code=f'if (keyboard_check_pressed(ord("Z"))) {{ {calls} }}'))
                else:
                    events.append(Event(9, 90, [Action(code=calls)]))
                player = GameObject(0, "objPlayer", events=events)
                project = Project(GameSource(Path("synthetic.exe"), "gm81"), "", "",
                                  scripts=[skill, shot], objects=[player])
                matches = analyze(project)
                self.assertEqual(matches.shoot_scripts, [shot])
                self.assertEqual(player_routes(project, matches, CheatConfig())[1][player.index], shot)

    @requires_samples(MIGICAN)
    def test_gm8_optional_shot_is_injected_into_the_player_step(self):
        source = detect(SAMPLES / MIGICAN)
        raw = source.path.read_bytes()
        parsed = read_gm8(raw, source, lazy=True)
        project = parsed[0]
        matches = analyze(project)
        player = matches.player_objects[0]
        shot = matches.shoot_scripts[0]
        shot.name = "playerShot"
        shot.code = "if (!argument0) instance_create(x, y, 1);"
        step = next(event for event in player.events if event.kind == 3 and event.subtype == 0)
        step.actions[0].code += "\nif (keyboard_check_pressed(90)) playerShot(false);\n"

        patched = gm8_patch.patch_data(raw, source, CheatConfig(rapid_fire=True), parsed=parsed)
        result, *_ = read_gm8(patched, source, lazy=True)
        updated = next(obj for obj in result.objects if obj.index == player.index)
        injected = event_code(next(event for event in updated.events if event.kind == 3 and event.subtype == 0))
        self.assertIn(f"script_execute({shot.index});", injected)

    def test_fallback_rejects_script_that_requires_another_key(self):
        skill = Script(0, "castSpell", 'if (keyboard_check_pressed(ord("Q"))) instance_create(x, y, 2);')
        player = GameObject(0, "objPlayer", events=[
            Event(3, 0, [Action(code='hspeed = 0; if (keyboard_check(ord("Z"))) castSpell();')]),
            Event(9, 90, [Action(code="castSpell();")]),
        ])
        project = Project(GameSource(Path("synthetic.exe"), "gm81"), "", "", scripts=[skill], objects=[player])
        self.assertEqual(analyze(project).shoot_scripts, [])

    @requires_samples(MIGICAN)
    def test_killer_subclass_boss_named_kid_is_not_tagged_as_player(self):
        project, *_ = read_gm8((SAMPLES / MIGICAN).read_bytes(), lazy=True)
        killer = next(o for o in project.objects if "killer" in o.name.casefold())
        fake_boss = SimpleNamespace(
            index=9999, name="lasKid", parent_index=killer.index, solid=False,
            visible=True, persistent=False, sprite_index=0, depth=0, tags=set(),
            events=[SimpleNamespace(kind=3, subtype=0, actions=[SimpleNamespace(function="", code="vspeed += gravity; hspeed = 2;", arguments=())])],
        )
        project.objects.append(fake_boss)
        matches = analyze(project)
        self.assertNotIn(fake_boss, matches.player_objects)
        self.assertIn("killer", fake_boss.tags)

    @requires_samples(MIGICAN)
    def test_gm8_overlay_follows_view_and_world_keeps_it_active(self):
        source = detect(SAMPLES / MIGICAN)
        raw = source.path.read_bytes()
        result = gm8_patch.patch_data(raw, source, CheatConfig(full_state=True))
        patched, _, _ = read_gm8(result, source)
        overlay = patched.objects[-1]
        step_code = "\n".join(event_code(e) for e in overlay.events if e.kind == 3)
        self.assertIn("view_xview[0]", step_code)
        world = next(o for o in patched.objects if o.name.casefold() == "world")
        world_end = "\n".join(event_code(e) for e in world.events if e.kind == 3 and e.subtype == 2)
        self.assertIn(f"instance_activate_object({overlay.index})", world_end)

    def test_gm8_controller_ignores_transient_or_effect_hosts(self):
        step = SimpleNamespace(kind=3, subtype=0)
        world = SimpleNamespace(index=1, name="world", persistent=True, events=[step])
        particles = SimpleNamespace(index=2, name="particles", persistent=True, events=[step])
        transient = SimpleNamespace(index=3, name="controller", persistent=False, events=[step])
        first = SimpleNamespace(index=8, instances=[SimpleNamespace(object_index=i) for i in (1, 2, 3)])
        project = SimpleNamespace(rooms=[first], metadata={"room_order": [8]})
        matches = Matches(world_objects=[particles, transient, world])
        self.assertIs(safe_world_host(project, matches), world)
        matches.world_objects.pop()
        self.assertIsNone(safe_world_host(project, matches))

    @requires_samples(MIGICAN)
    def test_gm8_minimal_preserves_all_game_object_and_script_bytes(self):
        source = detect(SAMPLES / MIGICAN)
        raw = source.path.read_bytes()
        config = CheatConfig(safe_minimal=True, god=True, inf_jump=True, rapid_fire=True, start_room=3)
        original, plain, _ = read_gm8(raw, source)
        result = gm8_patch.patch_data(raw, source, config)
        patched, patched_plain, _ = read_gm8(result, source)
        for group in ("objects", "scripts"):
            old = original.metadata["groups"][group]
            new = patched.metadata["groups"][group]
            self.assertEqual([plain[a:b] for a, b in old], [patched_plain[a:b] for a, b in new[:len(old)]])
        self.assertEqual(original.settings, patched.settings)
        first = original.metadata["room_order"][0]
        for before, after in zip(original.rooms, patched.rooms):
            data = asdict(after)
            if before.index == first:
                self.assertIn("instance_create(0, 0", after.creation_code)
                data["creation_code"] = before.creation_code
            self.assertEqual(asdict(before), data)
        controller = patched.objects[-1]
        self.assertTrue(controller.persistent)
        self.assertEqual({(e.kind, e.subtype) for e in controller.events}, {(3, 0), (7, 16000)})
        code = "\n".join(event_code(e) for e in controller.events)
        self.assertIn("__iw_cmd_save = 1", code)
        self.assertIn("__iw_cmd_load = 1", code)
        self.assertNotIn("room_goto(", code)
        self.assertNotIn("global.__iw_god = !", code)

    @requires_samples(MIGICAN)
    def test_gm8_selected_save_script_is_called_by_index(self):
        source = detect(SAMPLES / MIGICAN)
        raw = source.path.read_bytes()
        parsed = read_gm8(raw, source, lazy=True)
        project, *_ = parsed
        candidate = analyze(project).save_scripts[0]
        for name in ("", "is_real"):
            with self.subTest(name=name):
                candidate.name = name
                config = CheatConfig(use_save_script=True, save_override=candidate.index)
                patched, *_ = read_gm8(gm8_patch.patch_data(raw, source, config, parsed=parsed), source)
                code = "\n".join(event_code(event) for obj in patched.objects for event in obj.events)
                self.assertIn(f"script_execute({candidate.index});", code)

    def test_gms_minimal_emits_vm_slots_without_cheat_events(self):
        original = empty_room_form(16)
        project, form = read_gms(gms_patch.patch_data(original, None, CheatConfig(safe_minimal=True)))
        controller = project.objects[-1]
        self.assertTrue(controller.persistent)
        code_names = {code.name for code in form.codes if code}
        self.assertTrue(any("gml_Object___iw" in name for name in code_names))
        self.assertIn("__iw_cmd_save", {var.name for var in form.variables})
        self.assertNotIn("__iw_rf_fire", {ref.name for ref in form.functions})

    def test_runner_diagnosis_retains_text_dll_and_active_exit(self):
        with workspace_temp() as temp:
            path = Path(temp) / "runner.log"
            path.write_text("[EXT_DLL_STUB] reason=missing_bridge dll=Game Music.dll\n"
                            "[GAME_MESSAGE] room=515 action=show_message text=Wrong Savefile!\\nLine 2\n"
                            "[GAME_END] room=515 action=game_end\n", encoding="utf-8")
            diagnostic = opengmk.diagnose_runner_log(path, 0)
            self.assertIn("游戏主动弹出提示并退出：Wrong Savefile!\nLine 2", diagnostic)
            self.assertIn("Game Music.dll", diagnostic)
            self.assertIn("退出码 5", opengmk.diagnose_runner_log(path.with_suffix(".missing"), 5))
            path.write_text("[GML_ERROR] room=3 action=show_error abort=true text=找不到变量\n", encoding="utf-8")
            self.assertIn("找不到变量", opengmk.diagnose_runner_log(path, 0))

    def test_patched_output_isolates_same_name_and_imports_owned_legacy_slot(self):
        with workspace_temp() as temp, patch.object(server, "OUTPUT", Path(temp) / "output"):
            root = Path(temp)
            sources = [root / f"g{i}" / "source.exe" for i in (1, 2)]
            entries = [SimpleNamespace(source=SimpleNamespace(engine="gm80", path=game),
                                       project=SimpleNamespace(name="title"), parsed=(None, raw))
                       for game, raw in zip(sources, (b"first source", b"second source"))]
            old = root / "output" / "patched" / "title" / "iw_sl"
            old.mkdir(parents=True)
            legacy_file = old / "s1.txt"
            contents = ("label\n0\n0\n0\n0\n0\n0 0 0 " + str(zlib.crc32(entries[0].parsed[1])) + "\n")
            legacy_file.write_text(contents, encoding="ascii")
            stage = root / "stage"
            stage.mkdir()
            (stage / "source_iwmod.exe").touch()
            out1, out2 = [server.output_directory({}, entry, "patched", entry.source.path)
                          for entry in entries]
            self.assertNotEqual(out1, out2)
            server.publish_patch(stage, out1, entries[0])
            server.publish_patch(stage, out2, entries[1])
            self.assertEqual((out1 / "iw_sl/s1.txt").read_text(encoding="ascii"), contents)
            self.assertFalse((out2 / "iw_sl/s1.txt").exists())
            self.assertEqual(legacy_file.read_text(encoding="ascii"), contents)

    @requires_samples(MIGICAN)
    def test_gm8_deactivate_region_reactivates_overlay_and_follows_view(self):
        source = detect(SAMPLES / MIGICAN)
        raw = source.path.read_bytes()
        parsed = read_gm8(raw, source, lazy=True)
        project, *_ = parsed
        world = safe_world_host(project, analyze(project))
        self.assertIsNotNone(world)
        patched, *_ = read_gm8(gm8_patch.patch_data(raw, source, CheatConfig(full_state=True), parsed=parsed), source)
        overlay = patched.objects[-1]
        self.assertEqual({(e.kind, e.subtype) for e in overlay.events if e.kind == 3}, {(3, 0), (3, 1), (3, 2)})
        patched_world = next(o for o in patched.objects if o.index == world.index)
        world_end = "\n".join(event_code(e) for e in patched_world.events if (e.kind, e.subtype) == (3, 2))
        self.assertIn(f"instance_activate_object({overlay.index})", world_end)
        self.assertIn("view_xview[0]", world_end)
