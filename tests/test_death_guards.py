from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from zlib import compress

from iwtoolkit.cheats import CheatConfig, death_guard, hotkeys, init_state, player_step
from iwtoolkit.gm8.patcher import find_death_sound_stmt
from iwtoolkit.gms.patcher import death_sound
from iwtoolkit.heuristics import Matches, analyze
from iwtoolkit.models import Action, Event, GameObject, Instance, Room, Script, pack, pascal
from tests.gml_static import Machine


def gm8_sound_stmt(sound_headers, *scripts, loaders=(), objects=()):
    plain = bytearray()
    blocks = []
    for name, *header in sound_headers:
        data = pack(1) + pascal(name)
        if header:
            kind, ext = header
            data += pack(800, kind) + pascal(ext)
        compressed = compress(data)
        start = len(plain)
        plain.extend(pascal(compressed))
        blocks.append((start, len(plain)))
    matches = Matches(kill_scripts=[Script(index, f"killPlayer{index}", code)
                                    for index, code in enumerate(scripts)])
    project = SimpleNamespace(
        objects=objects, rooms=[], scripts=[*matches.kill_scripts, *loaders],
        metadata={"groups": {"sounds": blocks}, "constants": []},
    )
    return find_death_sound_stmt(project, plain, matches)


class DeathSounds(unittest.TestCase):
    def test_gm8_excludes_music_in_scripts_and_name_fallback(self):
        music = [
            ("death", 1, ".wav"),
            ("death", 3, ".wav"),
            *(("death", 0, ext) for ext in (".MP3", ".ogg", ".mid", ".midi", ".wma", ".wmv")),
            *(("death_" + word, 0, ".wav")
              for word in ("music", "bgm", "gameover", "song", "ondeath", "on_death")),
        ]
        for name, kind, ext in music:
            for code in (f"sound_play({name});", ""):
                with self.subTest(name=name, kind=kind, ext=ext, code=code):
                    statement = gm8_sound_stmt([(name, kind, ext), ("splat", 0, ".wav")], code)
                    self.assertEqual(statement, "if (sound_exists(1)) { sound_stop(1); sound_play(1); }")

    def test_gm8_uses_generic_cue_when_primary_death_script_plays_music(self):
        statement = gm8_sound_stmt(
            [("death_track", 3, ".mp3"), ("boss_hit", 0, ".wav"), ("sndDeath", 0, ".wav")],
            "sound_play(death_track);", "sound_play(boss_hit);",
        )
        self.assertEqual(statement, "if (sound_exists(2)) { sound_stop(2); sound_play(2); }")

    def test_gm8_accepts_minimal_sound_block(self):
        statement = gm8_sound_stmt([("death",)], "sound_play(death);")
        self.assertEqual(statement, "if (sound_exists(0)) { sound_stop(0); sound_play(0); }")

    def test_gm8_external_music_defers_to_wrapped_builtin_hit_sound(self):
        cases = (
            ("SS_LoadSound", "SS_PlaySound", '"hit.OGG", 0', "audio_playsound", False),
            ("SS_LoadSound", "SS_PlaySound", 'get_path("track.wav"), 1', "scr_play_sound", True),
            ("FMODSoundAdd", "FMODSoundPlay", '"music/" + "hit.MP3", 0', "audio_play_sound", True),
            ("caster_load", "caster_play", '"hit.MIDI"', "play_sound", False),
        )
        for loader, play, args, wrapper, object_loader in cases:
            with self.subTest(loader=loader, args=args):
                load = f"globalvar hitHandle; hitHandle = {loader}({args});"
                death = GameObject(0, "objDeathSound", events=[Event(0, 0, [Action(
                    f"{play}(hitHandle); {wrapper}(impactCue, 0);"
                )])])
                objects = [death]
                loaders = []
                if object_loader:
                    objects.append(GameObject(1, "objAudio", events=[Event(3, 0, [Action(
                        load.replace("hitHandle =", "global.hitHandle =")
                    )])]))
                    loaders.append(Script(0, "declareAudio", "globalvar hitHandle;"))
                else:
                    loaders.append(Script(0, "loadAudio", load))
                statement = gm8_sound_stmt([("impactCue", 0, ".wav")], loaders=loaders, objects=objects)
                self.assertEqual(statement, "if (sound_exists(0)) { sound_stop(0); sound_play(0); }")

    def test_gm8_preserves_nonstreaming_external_effects(self):
        loader = Script(1, "loadAudio", 'globalvar hitHandle; hitHandle = SS_LoadSound("hit.wav", 0);')
        loader.code += '\n// hitHandle = SS_LoadSound("unused.ogg", 1);'
        statement = gm8_sound_stmt([], "SS_PlaySound(hitHandle);", loaders=[loader])
        self.assertEqual(statement, 'if (variable_global_exists("hitHandle")) SS_PlaySound(hitHandle);')

    def test_gm8_auxiliary_external_sound_defers_to_death_cue(self):
        def obj(index, name, code):
            return GameObject(index, name, events=[Event(0, 0, [Action(code)])])

        incidental = obj(0, "gameover_overlay", "SS_PlaySound(global.menuCue);")
        external = obj(1, "blood_fx", "caster_play(global.splatCue);")
        builtin = obj(1, "blood_fx", "sound_play(sndOof);")
        self.assertEqual(gm8_sound_stmt([], "", objects=(incidental, external)),
                         'if (variable_global_exists("splatCue")) caster_play(global.splatCue);')
        self.assertEqual(gm8_sound_stmt([("sndOof",)], "", objects=(incidental, builtin)),
                         "if (sound_exists(0)) { sound_stop(0); sound_play(0); }")
        self.assertEqual(gm8_sound_stmt([], "", objects=(incidental,)),
                         'if (variable_global_exists("menuCue")) SS_PlaySound(global.menuCue);')

    def test_gms_excludes_death_music_in_scripts_and_name_fallback(self):
        project = SimpleNamespace(metadata={"sounds": {2: "sndOnDeath", 3: "snd_on_death", 4: "sndSplat"}})
        for code in ("audio_play_sound(2, 0, 0); sound_play(3);", ""):
            with self.subTest(code=code):
                matches = Matches(kill_scripts=[Script(0, "killPlayer", code)])
                self.assertEqual(death_sound(project, matches), "audio_play_sound(4, 0, 0);")


class CollisionDeathEvidence(unittest.TestCase):
    def classify(self, code, *, on_player=False, actions=(), scripts=()):
        player = GameObject(0, "player")
        hazard = GameObject(1, "parentHazard")
        owner, other = (player, hazard) if on_player else (hazard, player)
        event = Event(4, other.index, [Action(code), *actions])
        owner.events = [event]
        project = SimpleNamespace(objects=[player, hazard], scripts=scripts, rooms=[], metadata={})
        return (owner, event) in analyze(project).kill_events

    def test_self_and_other_cleanup_do_not_block_progress(self):
        for on_player, code in (
            (False, "instance_destroy();"),
            (False, "with (objFlash) { instance_destroy(); }"),
            (False, "global.mapScore *= 2; instance_create(x, y, objGameoverFade); with (objFlash) instance_destroy();"),
            (False, 'global.coins += 1; instance_destroy(); /* with (other) instance_destroy(); */'),
            (False, 'show_debug_message("blood"); instance_create(blood_x, y, objFlash);'),
            (True, "with (other) instance_destroy();"),
            (True, "with (objFlash) { if (visible) instance_destroy(); }"),
            (True, "with (objFlash) begin x += 1; instance_destroy(); end"),
        ):
            with self.subTest(on_player=on_player, code=code):
                self.assertFalse(self.classify(code, on_player=on_player))

    def test_destruction_follows_collision_scope(self):
        for on_player, code in (
            (True, "if (hurt) instance_destroy();"),
            (True, "with (other) { instance_destroy(); } instance_destroy();"),
            (True, "with (objFlash) { with (other) instance_destroy(); }"),
            (False, "with (other) if (hurt) { instance_destroy(); }"),
            (False, "with player instance_destroy();"),
            (False, "instance_destroy(other.id);"),
        ):
            with self.subTest(on_player=on_player, code=code):
                self.assertTrue(self.classify(code, on_player=on_player))

    def test_death_script_and_spawned_death_effects_are_guarded(self):
        scripts = [Script(7, "killPlayer", "with (player) instance_destroy();")]
        self.assertTrue(self.classify("killPlayer();", scripts=scripts))
        self.assertTrue(self.classify("script_execute(7);", scripts=scripts))
        self.assertTrue(self.classify("instance_create(x + offset(), y, objBloodBurst);"))

    def test_drag_and_drop_destroy_checks_action_target(self):
        action = Action(function="action_kill_object", details={"id": 203, "applies_to": -1})
        self.assertFalse(self.classify("", actions=[action]))
        self.assertTrue(self.classify("", on_player=True, actions=[action]))
        action.details["applies_to"] = -2
        self.assertTrue(self.classify("", actions=[action]))
        self.assertFalse(self.classify("", on_player=True, actions=[action]))


class RoomResetCollisions(unittest.TestCase):
    def test_same_room_killers_are_guarded(self):
        player = GameObject(0, "player")
        restart = GameObject(1, "restartSpike", events=[Event(4, 0, [Action("room_restart();")])])
        current = GameObject(2, "returnSpike", events=[Event(4, 0, [Action("room_goto(room);")])])
        parent = GameObject(3, "resetHazard", events=[
            Event(4, 0, [Action("with (other) { room_goto(rLobby); instance_destroy(); }")]),
        ])
        child = GameObject(4, "variant", parent_index=3)
        grandchild = GameObject(5, "variantFacingLeft", parent_index=4)
        numeric = GameObject(6, "numericSpike")
        player.events = [Event(4, 6, [Action("room_goto(12); instance_destroy();")])]
        room = Room(12, "rLobby", "", 800, 600, 50, False, 0,
                    instances=[Instance(0, 0, 5, 100001), Instance(0, 16, 6, 100002)])
        project = SimpleNamespace(
            objects=[player, restart, current, parent, child, grandchild, numeric],
            scripts=[], rooms=[room], metadata={},
        )
        self.assertEqual(
            analyze(project).kill_events,
            [(player, player.events[0]), (restart, restart.events[0]),
             (current, current.events[0]), (parent, parent.events[0])],
        )

    def test_save_reload_collisions_use_invincibility_counter_and_three_hit_shield(self):
        class CollisionMachine(Machine):
            def call(self, name, args):
                if name in ("sound_stop_all", "scrLoadGame", "loadGame", "gml_Script_loadGame",
                            "script_execute", "room_restart"):
                    self.calls.append((name, args))
                    return 0
                return super().call(name, args)

        scripts = [Script(7, "scrLoadGame", "room_goto(global.saved_room);"),
                   Script(8, "loadGame", "room_restart();")]
        for call, on_player in (("scrLoadGame()", True), ("loadGame()", False),
                                ("gml_Script_loadGame()", True), ("script_execute(7)", False),
                                ("room_restart()", True)):
            with self.subTest(call=call, on_player=on_player):
                player, hazard = GameObject(0, "player"), GameObject(1, "playerKiller")
                owner, other = (player, hazard) if on_player else (hazard, player)
                collision = Event(4, other.index, [Action(f"sound_stop_all(); {call};")])
                owner.events = [collision]
                project = SimpleNamespace(objects=[player, hazard], scripts=scripts, rooms=[], metadata={})
                matches = analyze(project)
                self.assertEqual(matches.kill_events, [(owner, collision)])
                self.assertEqual(matches.kill_scripts, [])

                for god, hp_max, reloads in ((True, 0, 0), (False, 0, 3), (True, 3, 1)):
                    with self.subTest(god=god, hp_max=hp_max):
                        machine = CollisionMachine()
                        guard = death_guard(CheatConfig(god=god, hp_max=hp_max, hit_count=True))
                        guarded = guard + matches.kill_events[0][1].actions[0].code
                        for _ in range(3):
                            machine.values["global.__iw_hit_cd"] = 0
                            machine.run(guarded)
                        self.assertEqual(machine.values["global.__iw_hits"], 3)
                        self.assertEqual(sum(name == call.split("(")[0] for name, _ in machine.calls), reloads)
                        self.assertEqual(sum(name == "sound_stop_all" for name, _ in machine.calls), reloads)
                        self.assertEqual(machine.values["global.__iw_hp"], 0)
                        self.assertGreater(machine.values["global.__iw_hit_cd"], 0)

    def test_save_reload_routes_exclude_warps_checkpoints_and_keyboard_gates(self):
        scripts = [Script(7, "scrLoadGame", "room_restart();"),
                   Script(8, "goNext", "room_goto_next();")]
        cases = [
            ("warpKiller", "scrLoadGame();"),
            ("roomChangerKiller", "scrLoadGame();"),
            ("checkpointKiller", "scrLoadGame();"),
            ("roomTrigger", "scrLoadGame();"),
            ("playerKiller", "if (keyboard_check_pressed(vk_up)) scrLoadGame();"),
            ("playerKiller", "if (scr_bcheck_pressed(global.upKey)) scrLoadGame();"),
            ("playerKiller", "scrLoadGame(); room_goto(destination);"),
            ("playerKiller", "goNext(); scrLoadGame();"),
            ("playerKiller", 'show_debug_message("scrLoadGame()"); // scrLoadGame();'),
        ]
        for name, code in cases:
            with self.subTest(name=name, code=code):
                player, hazard = GameObject(0, "player"), GameObject(1, name)
                hazard.events = [Event(4, 0, [Action(code)])]
                project = SimpleNamespace(objects=[player, hazard], scripts=scripts, rooms=[], metadata={})
                self.assertEqual(analyze(project).kill_events, [])

    def test_portals_and_unproven_resets_are_kept(self):
        cases = [
            ("spikeGotoAnnex", "room_goto(rLobby);"),
            ("startWarp", "room_goto(room);"),
            ("checkpointSpike", "room_restart();"),
            ("returnKiller", "if (keyboard_check_pressed(vk_up)) room_goto(room);"),
            ("spike", "room_goto(rAnnex);"),
            ("spike", "room_goto(global.destination);"),
            ("spike", "room_goto(rLobby + 1);"),
            ("spike", "room_goto(rLobby); room_goto(rAnnex);"),
            ("spike", "room_restart(); room_goto_next();"),
        ]
        for name, code in cases:
            with self.subTest(name=name, code=code):
                player = GameObject(0, "player")
                hazard = GameObject(1, name, events=[
                    Event(4, 0, [Action(f"with (other) {{ {code} instance_destroy(); }}")]),
                ])
                project = SimpleNamespace(
                    objects=[player, hazard], scripts=[], metadata={},
                    rooms=[Room(12, "rLobby", "", 800, 600, 50, False, 0,
                                instances=[Instance(0, 0, 1, 100001)]),
                           Room(13, "rAnnex", "", 800, 600, 50, False, 0)],
                )
                self.assertEqual(analyze(project).kill_events, [])



class ObfuscatedDeathScripts(unittest.TestCase):
    def project(self, scripts, *, engine="gm81"):
        player = GameObject(0, "", events=[Event(3, 0, [
            Action("if (keyboard_check(vk_left)) hspeed = -1; gravity = 0.4; vspeed += 1;"),
        ])])
        hazards = [GameObject(1, "zz_a"), GameObject(2, "zz_b"), GameObject(3, "")]
        return SimpleNamespace(objects=[player, *hazards], scripts=scripts, rooms=[], metadata={},
                               source=SimpleNamespace(engine=engine))

    def test_obfuscated_scripts_use_independent_player_collisions(self):
        death = Script(7, "", 'instance_destroy(); /* room_goto(2); argument0; */')
        sound = Script(8, "zz_f", 'sound_play(12); show_debug_message("instance_destroy()");')
        one_off = Script(9, "zz_g", "with (0) instance_destroy();")
        project = self.project([death, sound, one_off])
        player, a, b, c = project.objects
        player.events.append(Event(4, a.index, [Action("script_execute(7); zz_f();")]))
        a.events.append(Event(4, player.index, [Action("script_execute(7); zz_f(); zz_g(); zz_g();")]))
        b.events.append(Event(4, player.index, [
            Action("zz_f();"), Action(function="action_execute_script", arguments=["7"]),
        ]))
        c.events.append(Event(4, player.index, [Action("zz_f();")]))
        matches = analyze(project)
        self.assertEqual(matches.player_objects, [player])
        self.assertEqual(matches.kill_scripts, [death])
        self.assertEqual(matches.kill_events, [(player, player.events[-1]), (a, a.events[0]), (b, b.events[0])])

    def test_excluded_scripts_and_collisions_do_not_supply_death_evidence(self):
        cases = (
            ("one collision", "with (other) instance_destroy();", 1, ""),
            ("two collisions", "with (other) instance_destroy();", 2, ""),
            ("argument", "if (argument0) with (other) instance_destroy();", 3, ""),
            ("room transition", "room_goto(2); with (other) instance_destroy();", 3, ""),
            ("room restart", "room_restart(); with (other) instance_destroy();", 3, ""),
            ("game restart", "game_restart(); with (other) instance_destroy();", 3, ""),
            ("pickup progress", "global.coins += 1; with (other) instance_destroy();", 3, ""),
            ("hazard cleanup", "instance_destroy();", 3, ""),
            ("keyboard gate", "with (other) instance_destroy();", 2, "if (scr_bcheck_pressed(32)) "),
        )
        for reason, body, count, gate in cases:
            with self.subTest(reason=reason):
                project = self.project([Script(7, "zz_f", body)])
                for hazard in project.objects[1:count + 1]:
                    hazard.events = [Event(4, 0, [Action("zz_f(); zz_f();")])]
                project.objects[1].events.append(Event(4, 0, [Action("zz_f();")]))
                if gate:
                    project.objects[-1].events = [Event(4, 0, [Action(gate + "zz_f();")])]
                matches = analyze(project)
                self.assertEqual(matches.kill_scripts, [])
                self.assertEqual(matches.kill_events, [])

    def test_fallback_ranks_by_collision_count_and_stays_in_gm8(self):
        less_frequent = Script(7, "zz_f", "with (other) instance_destroy();")
        more_frequent = Script(8, "zz_g", "with (0) instance_destroy();")
        for engine, expected in (("gm80", [more_frequent, less_frequent]), ("gms_embedded", [])):
            with self.subTest(engine=engine):
                project = self.project([less_frequent, more_frequent], engine=engine)
                player, *hazards = project.objects
                player.events.append(Event(4, hazards[0].index, [Action("zz_g();")]))
                for hazard in hazards:
                    hazard.events = [Event(4, 0, [Action("zz_f(); zz_g();")])]
                self.assertEqual(analyze(project).kill_scripts, expected)

    def test_named_rules_take_precedence(self):
        named = Script(8, "killPlayer", "")
        project = self.project([Script(7, "zz_f", "with (other) instance_destroy();"), named])
        for hazard in project.objects[1:]:
            hazard.events = [Event(4, 0, [Action("zz_f();")])]
        matches = analyze(project)
        self.assertEqual(matches.kill_scripts, [named])
        self.assertEqual(matches.kill_events, [])


class PlayerShieldRefill(unittest.TestCase):
    def test_damage_script_passes_through_after_shield_breaks(self):
        config = CheatConfig(god=True, hp_max=3, hit_count=True)
        machine = Machine()
        machine.run(init_state(config))
        tick = hotkeys(player_index=0)
        machine.instances = {100001: dict(id=100001, object_index=0, x=100, y=200)}
        machine.run(tick)
        damage = death_guard(config, pass_through=True) + "damage = damage + 1;"
        kill = death_guard(config) + "destroyed = 1;"
        machine.values["damage"] = 0

        for hits, hp in ((1, 2), (2, 1), (3, 0)):
            machine.values["global.__iw_hit_cd"] = 0
            self.assertEqual(machine.run(damage), hp > 0)
            self.assertEqual(machine.values["global.__iw_hp"], hp)
            self.assertEqual(machine.values["global.__iw_hits"], hits)
        self.assertGreater(machine.values["global.__iw_hit_cd"], 0)
        self.assertEqual(machine.values["damage"], 1)

        for cooldown, damage_count, hits in ((5, 2, 3), (0, 3, 4), (1, 4, 4)):
            machine.values["global.__iw_hit_cd"] = cooldown
            self.assertFalse(machine.run(damage))
            self.assertEqual(machine.values["damage"], damage_count)
            self.assertEqual(machine.values["global.__iw_hits"], hits)
            self.assertEqual(machine.values["global.__iw_hp"], 0)
        self.assertFalse(machine.run(kill))
        self.assertEqual(machine.values["destroyed"], 1)
        self.assertEqual(machine.values["global.__iw_hits"], 4)
        self.assertEqual(machine.values["global.__iw_kill_pass"], 0)

        # An unconsumed pass from nonlethal damage expires at the next hotkey step.
        self.assertFalse(machine.run(damage))
        machine.run(tick)
        self.assertEqual(machine.values["global.__iw_hp"], 0)
        machine.values["global.__iw_hit_cd"] = 0
        self.assertFalse(machine.run(kill))
        self.assertEqual(machine.values["global.__iw_hits"], 5)
        machine.instances.clear()
        machine.run(tick)
        self.assertEqual(machine.values["global.__iw_hp"], 3)
        self.assertEqual(machine.values["global.__iw_hit_cd"], 0)

    def test_broken_shield_refills_after_room_change_or_same_player_reset(self):
        config = CheatConfig(god=True, hp_max=3, tp="middle")
        tick = hotkeys(player_index=0)
        for trigger, hp, expected in (("room", 0, 3), ("room", 1, 1), ("reset", 0, 3),
                                      ("reset", 1, 1), ("nearby", 0, 0), ("mouse", 0, 0)):
            with self.subTest(trigger=trigger, hp=hp):
                machine = Machine()
                machine.run(init_state(config))
                player = dict(id=100000, object_index=0, x=100, y=200)
                machine.instances = {player["id"]: player}
                machine.run(tick)
                del machine.values["global.__iw_mouse_tp_id"]
                machine.values["global.__iw_hp"] = hp
                if trigger == "room":
                    machine.values["room"] += 1
                elif trigger == "mouse":
                    machine.values["mouse_x"], machine.values["mouse_y"] = 300, 200
                    call = machine.call
                    with patch.object(machine, "call", side_effect=lambda name, args:
                                      name == "mouse_check_button" or call(name, args)):
                        machine.run(player_step(config))
                    player["x"], player["y"] = machine.values["x"], machine.values["y"]
                    self.assertEqual(player["x"], 300)
                else:
                    player["x"] += 64 if trigger == "nearby" else 65
                machine.run(tick)
                self.assertEqual(machine.values["global.__iw_hp"], expected)
                if trigger == "mouse":
                    player["x"] += 65
                    machine.run(tick)
                    self.assertEqual(machine.values["global.__iw_hp"], 3)

    def test_nearby_form_change_preserves_shield_and_respawn_refills(self):
        code = hotkeys(player_index=[0, 1], game_overs=[9])
        config = CheatConfig(god=True, hp_max=7)
        guard = death_guard(config)
        for trigger in ("distant_x", "distant_y", "missing", "game_over", "restart", "room_restart"):
            with self.subTest(trigger=trigger):
                machine = Machine()
                machine.run(init_state(config))
                machine.instances = {100001: dict(id=100001, object_index=0, x=100, y=200)}
                machine.run(code)
                self.assertEqual(machine.values["global.__iw_hp"], 7)
                for _ in range(3):
                    machine.values["global.__iw_hit_cd"] = 0
                    machine.run(guard)
                self.assertEqual(machine.values["global.__iw_hp"], 4)
                machine.instances = {100002: dict(id=100002, object_index=1, x=164, y=136)}
                machine.run(code)
                self.assertEqual(machine.values["global.__iw_hp"], 4)
                self.assertEqual([machine.values[f"global.__iw_{key}"]
                                  for key in ("p_id", "p_x", "p_y", "p_obj")], [100002, 164, 136, 1])

                if trigger in ("distant_x", "distant_y"):
                    x, y = (229, 136) if trigger == "distant_x" else (164, 71)
                    machine.instances = {100003: dict(id=100003, object_index=0, x=x, y=y)}
                elif trigger == "missing":
                    machine.instances.clear()
                elif trigger == "game_over":
                    machine.instances[100009] = dict(object_index=9)
                elif trigger == "restart":
                    machine.pressed.add(82)
                    machine.instances = {100003: dict(id=100003, object_index=0, x=164, y=136)}
                else:
                    machine.pressed.add(82)
                    machine.values["global.__iw_rm_started"] = 1
                machine.run(code)
                self.assertEqual(machine.values["global.__iw_hp"], 7)
                self.assertEqual(machine.values["global.__iw_hit_cd"], 0)

    def test_same_room_portal_preserves_remaining_shield_unless_dead_or_restarting(self):
        tick = hotkeys(player_index=0, game_overs=[9])
        for trigger, hp, expected in (("warp", 2, 2), ("delayed", 2, 2), ("warp", 0, 3),
                                      ("restart", 2, 3), ("game_over", 2, 3)):
            with self.subTest(trigger=trigger, hp=hp):
                machine = Machine()
                machine.run(init_state(CheatConfig(god=True, hp_max=3)))
                machine.instances = {100001: dict(id=100001, object_index=0, x=400, y=300)}
                machine.run(tick)
                machine.values["global.__iw_hp"] = hp
                machine.values["global.__iw_rm_started"] = 1
                if trigger == "delayed":
                    machine.instances.clear()
                    machine.run(tick)
                machine.instances = {100002: dict(id=100002, object_index=0, x=32, y=32)}
                if trigger == "restart":
                    machine.pressed.add(82)
                if trigger == "game_over":
                    machine.instances[100003] = dict(object_index=9)
                machine.run(tick)
                self.assertEqual(machine.values["global.__iw_hp"], expected)
                self.assertEqual(machine.values["global.__iw_p_id"], 100002)

    def test_old_snapshot_initializes_position_before_comparing(self):
        machine = Machine()
        machine.run(init_state(CheatConfig(god=True, hp_max=7)))
        for key in ("ppos", "p_x", "p_y", "p_obj"):
            del machine.values[f"global.__iw_{key}"]
        machine.values.update({
            "global.__iw_hp": 4, "global.__iw_p_id": 100001,
            "global.__iw_p_room": 10, "global.__iw_p_alive": 1,
        })
        self.assertEqual(machine.values["global.__iw_hready"], 1)
        code = hotkeys(player_index=[0, 1], game_overs=[9])
        machine.instances = {100002: dict(id=100002, object_index=1, x=200, y=300)}
        machine.run(code)
        self.assertEqual(machine.values["global.__iw_ppos"], 1)
        self.assertEqual(machine.values["global.__iw_hp"], 4)
        machine.instances = {100003: dict(id=100003, object_index=0, x=265, y=300)}
        machine.run(code)
        self.assertEqual(machine.values["global.__iw_hp"], 7)


@unittest.skipUnless(sys.platform == "win32", "Win32 window APIs required")
class DeepQaWindowRace(unittest.TestCase):
    def test_invalid_window_clears_handle_and_blocks_input_stage(self):
        qa_path = Path(__file__).resolve().parents[1] / "work" / "deep_qa"
        if not qa_path.is_dir():
            self.skipTest("internal deep_qa module not present")
        with patch.object(sys, "path", [str(qa_path), *sys.path]):
            import isolated
            import play

        process = object.__new__(isolated.HiddenProcess)
        process.hwnd, process.dialog_hwnd, process.dialogs = 101, 202, []
        process.exit_code = Mock(return_value=None)
        process.windows = Mock(return_value=None)
        session = play.Session(process, [], None, None, "test", None)
        error = OSError("invalid window")
        error.winerror = 1400

        with patch.object(isolated, "POST", side_effect=error):
            with self.assertRaises(play.StageError):
                with session.keys_down(82):
                    self.fail("input continued after its window was destroyed")
        self.assertIsNone(process.hwnd)
        process.windows.assert_called_once_with()

        process.hwnd = 101
        with patch.object(isolated, "CLIENT", side_effect=error):
            with self.assertRaises(OSError):
                process.window_capture(dialog=True)
            self.assertIsNone(process.dialog_hwnd)
            self.assertEqual(process.hwnd, 101)
            with self.assertRaises(OSError):
                process.geometry()
            self.assertIsNone(process.hwnd)


if __name__ == "__main__":
    unittest.main()
