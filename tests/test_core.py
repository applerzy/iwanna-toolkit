"""End-to-end checks against the five read-only workspace samples."""

from contextlib import redirect_stdout
from dataclasses import asdict
from hashlib import sha256
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
import json
import re
import struct
import unittest
import xml.etree.ElementTree as ET
import zlib

from PIL import Image

from iwtoolkit.cheats import CheatConfig, InputSettings
from iwtoolkit.detector import detect, load_form
from iwtoolkit.gm8 import crypto as gm8_crypto, exporter as gm8_export, patcher as gm8_patch
from iwtoolkit.gm8.reader import read_action, read_game as read_gm8
from iwtoolkit.gms import exporter as gms_export, patcher as gms_patch
from iwtoolkit.gms.assembler import Assembler, Symbols
from iwtoolkit.gms.decompiler import Code, decompile, disassemble, instructions
from iwtoolkit.gms.reader import (
    Form, extra_pointers, read_game as read_gms, read_room_layers, read_source as read_gms_source, read_strings,
    read_timelines,
)
from iwtoolkit.heuristics import analyze, event_code
from iwtoolkit.models import Cursor, FormatError, ROOT, pack, pascal, u32, workspace_temp


SAMPLES = ROOT / "_samples"
MIGICAN = "I wanna be the Migican on paper ver1.1.exe"
PAYMENT = "I wanna be the Payment.exe"
CLASSIC = "I wanna Classic(OnlineScore) Ver.1.00.exe"
COINSTACK = "I wanna CoinStack 1000.exe"
KAMILIA = "I wanna Kill The Kamilia 2 Remake.exe"


def requires_samples(*names):
    return unittest.skipUnless(all((SAMPLES / name).is_file() for name in names),
                               "local game sample not available")


def sample_hashes():
    return {p.relative_to(SAMPLES): sha256(p.read_bytes()).hexdigest()
            for p in SAMPLES.rglob("*") if p.is_file()}


def gm8_runner_symbols():
    """Extract real built-in symbols and Pro-only functions directly from GM8.0 runner binary."""
    raw = (SAMPLES / PAYMENT).read_bytes()[:2_000_000]
    pe_off = struct.unpack_from("<I", raw, 0x3C)[0]
    n_sec = struct.unpack_from("<H", raw, pe_off + 6)[0]
    opt_sz = struct.unpack_from("<H", raw, pe_off + 20)[0]
    sec_off = pe_off + 24 + opt_sz
    image_base = struct.unpack_from("<I", raw, pe_off + 52)[0]
    sections = []
    for i in range(n_sec):
        s = sec_off + i * 40
        vsize, vaddr, rsize, raddr = struct.unpack_from("<4I", raw, s + 8)
        sections.append((vaddr, raddr, rsize))

    def va_to_off(va):
        rva = va - image_base
        for vaddr, raddr, rsize in sections:
            if vaddr <= rva < vaddr + rsize:
                return raddr + (rva - vaddr)
        return None

    pro_only = set()
    for m in re.finditer(rb"\x6a\x01\xba....(?:\x33\xc9|\xb9....|\x83\xc9\xff)\xb8(....)\xe8", raw, re.S):
        off = va_to_off(struct.unpack("<I", m.group(1))[0])
        if off and off < len(raw) - 40:
            end = raw.find(b"\x00", off, off + 64)
            if end > off:
                name = raw[off:end]
                if all(32 <= b < 127 for b in name):
                    pro_only.add(name.decode("ascii"))
    return raw, pro_only


def full_config(room, **kwargs):
    return CheatConfig(god=True, hit_count=True, hp_max=5, inf_jump=True, reveal=True,
                       sl_state=True, hud=True, timer=True, start_room=room,
                       start_x=120, start_y=136, start_tl_pos=180, **kwargs)


class PatchFormats(unittest.TestCase):
    def test_gms_extension_string_layouts(self):
        for version, count in (((1, 4), 3), ((2, 0), 3), ((2, 3), 3), ((2022, 6), 3),
                               ((2023, 2), 3), ((2023, 2), 4), ((2023, 4), 4)):
            with self.subTest(version=version, strings=count):
                gen = bytes(44) + pack(*version, 0, 0)
                extn_start = 8 + 8 + len(gen) + 8
                record = extn_start + 8
                files = record + count * 4
                modern = version >= (2022, 6)
                tail = pack(files + 8, files + 12, 0, 0) if modern else pack(0)
                strg_start = files + len(tail) + 8
                string = strg_start + 12
                extn = pack(1, record, *([string] * count)) + tail
                strg = pack(1, strg_start + 8) + pascal("extension") + b"\0"
                body = b"".join(tag + pack(len(data)) + data for tag, data in
                                ((b"GEN8", gen), (b"EXTN", extn), (b"STRG", strg)))
                form = Form(b"FORM" + pack(len(body)) + body)
                read_strings(form)
                extra_pointers(form, b"EXTN")
                self.assertEqual(form.version, (*version, 0, 0))
                self.assertEqual([form.pointers[record + 4 * i] for i in range(count)], [string] * count)
                if modern:
                    self.assertEqual([form.pointers[files], form.pointers[files + 4]], [files + 8, files + 12])
                else:
                    self.assertNotIn(files, form.pointers)

    def test_gms_room_tile_compression_is_detected_within_layer_bounds(self):
        def read_layers(version, tile_data):
            gen = bytes(44) + pack(*version, 0, 0)
            start = 24 + len(gen)
            first = start + 12
            base = pack(0, 1, 4) + bytes(24)
            if version >= (2022, 1):
                base += bytes(12)
            header = base + pack(0, 6, 1)
            second = first + len(header) + len(tile_data)
            zeros = b"\x85" + pack(0) if version >= (2024, 2) else pack(0, 0, 0, 0, 0, 0)
            room = pack(2, second, first) + header + tile_data + header + zeros
            body = b"GEN8" + pack(len(gen)) + gen + b"ROOM" + pack(len(room)) + room
            return [layer["tile_ids"] for layer in read_room_layers(Form(b"FORM" + pack(len(body)) + body), start)]

        tiles = [77, 77, 77, 77, 11, 12]
        rle = b"\x83" + pack(77) + b"\x02" + pack(11, 12)
        for version in ((2023, 2), (2024, 2)):
            with self.subTest(version=version):
                self.assertEqual([list(layer) for layer in read_layers(version, rle)], [[0] * 6, tiles])
                with self.assertRaises(FormatError):
                    read_layers(version, b"\x85\x01\x02")
        for version in ((2, 0), (2, 3), (2023, 2)):
            with self.subTest(version=version):
                self.assertEqual(read_layers(version, pack(*tiles)), [(0,) * 6, tuple(tiles)])

    def test_gms_font_glyph_pointers_follow_transition_fields(self):
        for version, bytecode, extra_fields in (
            ((1, 4), 16, ()), ((2, 0), 17, (0,)), ((2, 3), 17, (0,)),
            ((2022, 1), 17, (0, 2)), ((2022, 1), 17, (0, 2, 3)), ((2022, 1), 17, (0, 2, 3, 4)),
            ((2023, 2), 17, (0, 0, 0)), ((2023, 2), 17, (0, 0, 0, 2)),
            ((2023, 6), 17, (0, 0, 0, 2)),
        ):
            with self.subTest(version=version, extra_fields=extra_fields):
                gen = bytes((0, bytecode)) + bytes(42) + pack(*version, 0, 0)
                start = 24 + len(gen)
                record = start + 8
                count_offset = record + 40 + 4 * len(extra_fields)
                glyph = count_offset + 8
                font = pack(1, record) + bytes(40) + pack(*extra_fields, 1, glyph) + bytes(16)
                body = b"GEN8" + pack(len(gen)) + gen + b"FONT" + pack(len(font)) + font
                form = Form(b"FORM" + pack(len(body)) + body)
                extra_pointers(form, b"FONT")
                self.assertEqual(form.pointers, {start + 4: record, count_offset + 4: glyph})

    def test_gms_texture_groups_detect_the_version_header_and_record_layout(self):
        for version, header, has_paths, list_count in (
            ((2022, 8), False, False, 5), ((2022, 8), True, False, 5),
            ((2022, 8), True, True, 4), ((2022, 9), True, True, 5),
            ((2023, 1), True, True, 4),
        ):
            with self.subTest(version=version, header=header, lists=list_count, paths=has_paths):
                gen = bytes(44) + pack(*version, 0, 0)
                start = 24 + len(gen)
                table = start + 4 * header
                first = table + 12
                list_fields = 4 if has_paths else 1
                record_size = 4 * (list_fields + 2 * list_count)
                strg_start = first + 2 * record_size + 8
                string = strg_start + 12
                tgin = pack(1) if header else b""
                tgin += pack(2, first, first + record_size)
                pointers = {table + 4: first, table + 8: first + record_size}
                for record in (first, first + record_size):
                    offsets = [record + 4 * (list_fields + list_count + i) for i in range(list_count)]
                    tgin += pack(string, *((string, string, 0) if has_paths else ()), *offsets)
                    tgin += pack(*([0] * list_count))
                    pointers.update((record + 4 * i, string) for i in range(3 if has_paths else 1))
                    pointers.update((record + 4 * (list_fields + i), offset) for i, offset in enumerate(offsets))
                strg = pack(1, strg_start + 8) + pascal("texture group") + b"\0"
                body = b"".join(tag + pack(len(data)) + data for tag, data in
                                ((b"GEN8", gen), (b"TGIN", tgin), (b"STRG", strg)))
                form = Form(b"FORM" + pack(len(body)) + body)
                read_strings(form)
                extra_pointers(form, b"TGIN")
                self.assertEqual({field: value for field, value in form.pointers.items() if field < strg_start},
                                 pointers)

    def test_detects_godot_with_a_matching_external_pack(self):
        pe = bytearray(128)
        pe[:2] = b"MZ"
        struct.pack_into("<I", pe, 60, 64)
        pe[64:68] = b"PE\0\0"
        struct.pack_into("<H", pe, 70, 1)
        pe[88:93] = b".text"
        with workspace_temp() as temp:
            folder = Path(temp)
            exe = folder / "game.exe"
            exe.write_bytes(pe)
            (folder / "unrelated.pck").write_bytes(b"GDPC")
            for name in ("game.pck", "game.exe.pck"):
                with self.subTest(name=name):
                    pck = folder / name
                    pck.write_bytes(b"invalid")
                    self.assertEqual(detect(exe).engine, "unknown")
                    pck.write_bytes(b"GDPC")
                    self.assertEqual(detect(exe).engine, "godot")
                    self.assertEqual(detect(folder).path, exe)
                    pck.unlink()

    def test_detects_unity_from_sibling_markers(self):
        from iwtoolkit.web.server import ProjectEntry

        pe = bytearray(128)
        pe[:2] = b"MZ"
        struct.pack_into("<I", pe, 60, 64)
        pe[64:68] = b"PE\0\0"
        struct.pack_into("<H", pe, 70, 1)
        pe[88:93] = b".text"
        with workspace_temp() as temp:
            folder = Path(temp)
            exe = folder / "game.exe"
            exe.write_bytes(pe)
            data = folder / "game_Data"
            data.mkdir()
            self.assertEqual(detect(exe).engine, "unknown")
            for marker in ("UnityPlayer.dll", "UnityCrashHandler64.exe", "UnityCrashHandler32.exe",
                           "game_Data/globalgamemanagers", "game_Data/data.unity3d", "game_Data/Managed"):
                with self.subTest(marker=marker):
                    path = folder / marker
                    if path.name == "Managed":
                        path.mkdir()
                    else:
                        path.write_bytes(pe)
                    source = detect(exe)
                    self.assertEqual(source.engine, "unity")
                    self.assertEqual(detect(folder), source)
                    self.assertEqual(
                        ProjectEntry(source).status(),
                        "检测到 Unity 引擎（非 GameMaker）。当前仅做识别提示，暂不支持补丁与解析查看。",
                    )
                    if path.is_dir():
                        path.rmdir()
                    else:
                        path.unlink()

    def test_detects_web_and_independent_engines_from_complete_markers(self):
        from iwtoolkit.cli import print_summary, summary
        from iwtoolkit.qt_app.inspector_window import InspectorWindow
        from iwtoolkit.web.server import ProjectEntry

        pe = bytearray(128)
        pe[:2] = b"MZ"
        struct.pack_into("<I", pe, 60, 64)
        pe[64:68] = b"PE\0\0"
        struct.pack_into("<H", pe, 70, 1)
        pe[88:93] = b".text"
        for engine, label, description in (
            ("nwjs", "NW.js / 网页封装", "NW.js / 网页封装引擎（非 GameMaker）"),
            ("custom_iw", "非 GameMaker 独立引擎", "非 GameMaker 独立引擎"),
        ):
            with self.subTest(engine=engine), workspace_temp() as temp:
                folder = Path(temp)
                exe = folder / "game.exe"
                exe.write_bytes(pe)
                if engine == "nwjs":
                    (folder / "nw.dll").write_bytes(b"")
                    self.assertEqual(detect(exe).engine, "unknown")
                    (folder / "package.nw").write_bytes(b"")
                else:
                    data = folder / "data"
                    data.mkdir()
                    for name in ("game", "texture", "uv"):
                        (data / name).mkdir()
                    self.assertEqual(detect(exe).engine, "unknown")
                    (data / "sound").mkdir()
                source = detect(exe)
                self.assertEqual(source.engine, engine)
                self.assertEqual(detect(folder), source)
                message = f"检测到 {description}。当前仅做识别提示，暂不支持补丁与解析查看。"
                self.assertEqual(ProjectEntry(source).status(), message)
                self.assertEqual(InspectorWindow._engine_tag({"engine": engine}), label)
                with redirect_stdout(StringIO()) as stdout:
                    print_summary(summary(source))
                self.assertIn(message, stdout.getvalue())

    def test_retains_upx_marker_on_unknown_pe(self):
        from iwtoolkit.cli import print_summary, summary
        from iwtoolkit.web.server import ProjectEntry

        pe = bytearray(168)
        pe[:2] = b"MZ"
        struct.pack_into("<I", pe, 60, 64)
        pe[64:68] = b"PE\0\0"
        struct.pack_into("<H", pe, 70, 2)
        pe[88:92] = b"UPX0"
        pe[128:132] = b"UPX1"
        with workspace_temp() as temp:
            folder = Path(temp)
            (folder / "a_config.exe").write_bytes(b"")
            exe = folder / "game.exe"
            exe.write_bytes(pe)
            source = detect(exe)
            self.assertEqual((source.engine, source.upx, source.protection), ("unknown", True, "UPX"))
            self.assertEqual(detect(folder), source)
            self.assertIn("疑似含 UPX 加壳保护", ProjectEntry(source).status())
            with redirect_stdout(StringIO()) as stdout:
                print_summary(summary(source))
            self.assertIn("疑似含 UPX 加壳保护", stdout.getvalue())

    def test_ds_type_map_assembles_as_an_integer(self):
        form = SimpleNamespace(bytecode=17, variables=[], functions=[], strings=[], variable_counts=())
        symbols = Symbols(form)
        compiled = Assembler(symbols).compile("ds_exists(0, ds_type_map);")
        self.assertEqual(compiled.data, Assembler(symbols).compile("ds_exists(0, 1);").data)
        self.assertEqual(symbols.variables, [])

    def test_gm8_execute_code_action(self):
        raw = gm8_patch.code_action("iw_test = 1;")
        action = read_action(Cursor(raw))
        self.assertEqual(action.details["id"], 603)
        self.assertEqual(action.arguments, ["// iwtoolkit\niw_test = 1;"] + ["0"] * 7)
        self.assertEqual(raw[-39:], pascal(b"0") * 7 + pack(0))

    @requires_samples(PAYMENT)
    def test_gm8_restart_markers_in_native_scripts_and_events(self):
        source = detect(SAMPLES / PAYMENT)
        raw = source.path.read_bytes()
        parsed = read_gm8(raw, source, lazy=True)
        original = parsed[0]

        def restart_sources(project):
            return (
                [s.code for s in project.scripts if "game_restart();" in s.code]
                + [a.code for obj in project.objects for e in obj.events for a in e.actions
                   if "game_restart();" in a.code]
            )

        self.assertTrue(any("game_restart();" in s.code for s in original.scripts))
        self.assertTrue(any("game_restart();" in event_code(e) for obj in original.objects for e in obj.events))
        for config, guarded in (
            (CheatConfig(), False),
            (CheatConfig(start_room=original.rooms[1].index), True),
            (CheatConfig(start_slot=1), True),
        ):
            with self.subTest(config=config):
                result = gm8_patch.patch_data(raw, source, config, parsed=parsed)
                patched, *_ = read_gm8(result, source, lazy=True)
                codes = restart_sources(patched)
                self.assertEqual(len(codes), len(restart_sources(original)))
                for code in codes:
                    self.assertEqual('"restarted.tmp"' in code, guarded)

    def test_vm_assembly_all_bytecode_versions(self):
        source = """
        var iw_i;
        iw_i = 250000;
        if (iw_i < 2 || !(iw_i <= 3 && iw_i > 4)) {
            global.__iw_a[0] = -(iw_i + 8 - 2 * 5 / 2 div 3 mod 4);
        } else {
            global.__iw_a[0] = iw_i;
        }
        while (iw_i >= 2) {
            with (all) {
                if (iw_i != 3 && iw_i == 4) x = global.__iw_a[0];
            }
            iw_i -= 1;
        }
        """
        for version in (14, 15, 16, 17):
            with self.subTest(bytecode=version):
                form = SimpleNamespace(bytecode=version, variables=[], functions=[], strings=[],
                                       variable_counts=())
                symbols = Symbols(form)
                vm = Assembler(symbols).compile(source)
                code = Code(0, "test", 0, 0, len(vm.data),
                            instructions=tuple(instructions(vm.data, 0, len(vm.data), version)))
                refs = {pos: entry for entry, pos, _ in vm.references}
                addresses = {ins.address for ins in code.instructions} | {len(vm.data)}
                self.assertTrue(all(ins.target in addresses for ins in code.instructions
                                    if ins.target is not None))
                self.assertEqual({ins.comparison for ins in code.instructions if ins.opcode == 0x15},
                                 {1, 2, 3, 4, 5, 6})
                self.assertTrue(any(ins.opcode == 0x0F and ins.type1 == ins.type2 == 4
                                    for ins in code.instructions))
                self.assertTrue(any(ins.opcode == 0x11 for ins in code.instructions))
                text = decompile(code, refs, symbols.extra_strings)
                for expected in ("while (", "with (all)", "else", "global.__iw_a[0]", " div ",
                                 " mod ", " && ", " || ", "250000"):
                    self.assertIn(expected, text)
                self.assertNotIn("undefined /* stack */", text)
                self.assertNotIn("goto", text)

    def test_timeline_moments_and_action_pointers(self):
        gen = bytearray(120)
        gen[1] = 16
        tmln_at = 16 + len(gen) + 8
        timeline, moment, action = tmln_at + 8, tmln_at + 24, tmln_at + 32
        strg_at = action + 56 + 8
        name_at = strg_at + 8
        tmln = pack(1, timeline, name_at + 4, 1, 30, moment, 1, action)
        tmln += pack(1, 603, 7, 0, 0, 1, 2, 0, 0, 0, -1, 0, 0, 0)
        strings = pack(1, name_at) + pascal("boss") + b"\0"
        body = b"".join(tag + pack(len(data)) + data
                        for tag, data in ((b"GEN8", gen), (b"TMLN", tmln), (b"STRG", strings)))
        form = Form(b"FORM" + pack(len(body)) + body)
        read_strings(form)
        form.codes = [Code(0, "boss_moment", 0, 0, 0, _gml="x = 30;")]
        self.assertEqual(list(read_timelines(form)), [
            {"index": 0, "name": "boss", "moments": [{"step": 30, "code": "x = 30;"}]}])
        self.assertEqual(form.pointers[moment + 4], action)

    def test_gms2_patch_preserves_gen8_screen_key(self):
        gen = bytearray(128)
        gen[1] = 17
        struct.pack_into("<I", gen, 44, 2)
        struct.pack_into("<I", gen, 68, 0xF0)
        strg_at = 16 + len(gen) + 12 + 8
        strings = pack(1, strg_at + 8) + pascal("gms2") + b"\0"
        body = b"".join(tag + pack(len(data)) + data for tag, data in (
            (b"GEN8", gen), (b"CODE", pack(0)), (b"STRG", strings)))
        form = Form(b"FORM" + pack(len(body)) + body)
        read_strings(form)
        patched = Form(gms_patch.relocate_form(form, Symbols(form), {}))
        self.assertEqual(u32(patched.data, patched.chunks[b"GEN8"][0] + 68), 0xF0)

    def test_endurance_detection(self):
        from iwtoolkit.models import Action, Event, GameObject

        world = GameObject(12, "ba_controller")
        world.events = [Event(3, 0, [Action(
            "step = (step + 1);\nif ((step >= 30)) audio_sound_set_track_position(0, 3);")])]
        project = SimpleNamespace(objects=[world])
        self.assertEqual(gms_patch.endurance_controller(project), (12, "step"))


class RealGames(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = sample_hashes()

    @classmethod
    def tearDownClass(cls):
        if sample_hashes() != cls.before:
            raise AssertionError("只读样本发生变更")

    def check_gm8(self, name, upx=False):
        path = SAMPLES / name
        source = detect(path)
        self.assertEqual(source.engine, "gm80")
        self.assertEqual(source.upx, upx)
        self.assertEqual(source.protection, "antidec2" if upx else None)
        raw = path.read_bytes()
        project, plain, context = read_gm8(raw, source)
        self.assertEqual(project.name, path.stem)
        self.assertTrue(project.settings)
        self.assertTrue(project.rooms and project.objects and project.scripts and project.sprites)
        self.assertEqual(raw, gm8_crypto.reencrypt(plain, context))
        matches = analyze(project)
        if not upx:
            self.assertIn("player", [obj.name for obj in matches.player_objects])
            self.assertIn("killPlayer", [script.name for script in matches.kill_scripts])

        with workspace_temp() as temp:
            dest = Path(temp)
            config = full_config(project.rooms[1].index, use_save_script=True,
                                 inputs=InputSettings(nudge=True, jump_cancel=True, bunny_hop=True))
            patched = gm8_patch.patch_game(source, dest / "patched", config)
            reopened, new_plain, new_context = read_gm8(patched.read_bytes(), detect(patched))
            self.assertEqual(context.runner, new_context.runner)
            self.assertEqual(patched.read_bytes(), gm8_crypto.reencrypt(new_plain, new_context))
            for key in ("f1_help_menu", "f5_save_f6_load",
                        "f9_screenshot", "esc_close_game"):
                self.assertEqual(reopened.settings[key], 0)
            overlay = reopened.objects[-1]
            self.assertEqual(overlay.index, len(project.metadata["groups"]["objects"]))
            self.assertTrue(overlay.visible and overlay.persistent)
            self.assertLess(overlay.depth, min(obj.depth for obj in project.objects))
            self.assertEqual(len(project.rooms), len(reopened.rooms))
            first_room = project.metadata["room_order"][0]
            for original_room, patched_room in zip(project.rooms, reopened.rooms):
                expected = asdict(original_room)
                if original_room.index == first_room:
                    expected["creation_code"] = (
                        f"if (!instance_exists({overlay.index})) {{\n"
                        f"    instance_activate_object({overlay.index});\n"
                        f"    if (!instance_exists({overlay.index})) instance_create(0, 0, {overlay.index});\n"
                        f"}}\n"
                        + original_room.creation_code
                    )
                self.assertEqual(asdict(patched_room), expected)
            self.assertEqual([sprite.name for sprite in project.sprites],
                             [sprite.name for sprite in reopened.sprites])
            if not upx:
                kill = next(script for script in reopened.scripts if script.name == "killPlayer")
                self.assertTrue(kill.code.startswith("// iwtoolkit\n"))
                self.assertIn("global.__iw_god && global.__iw_hit_cd > 0", kill.code)
                self.assertIn("global.__iw_hits += 1;", kill.code)
                self.assertIn("max(5, round(room_speed * 0.5))", kill.code)
            events = [(e, event_code(e)) for o in reopened.objects for e in o.events
                      if "// iwtoolkit" in event_code(e)]
            injected = "\n".join(code for _, code in events)
            all_code = injected + "\n".join(
                script.code for script in reopened.scripts if script.code.startswith("// iwtoolkit"))
            self.assertIn("timeline_running = 1", all_code)
            self.assertNotIn("vk_prior", all_code)
            self.assertNotIn("vk_next", all_code)
            self.assertFalse(any(script.code.startswith("// iwtoolkit")
                                 for script in reopened.scripts
                                 if script.name.casefold() in ("savedeathtime", "loaddeathtime")))
            for fragment in ("keyboard_check_pressed(vk_pageup)", "keyboard_check_pressed(vk_pagedown)",
                             "keyboard_check_pressed(vk_home)",
                             "keyboard_check_pressed(vk_f7)", "keyboard_check_pressed(vk_f8)",
                             "keyboard_check_pressed(vk_f11)", "keyboard_check_pressed(vk_f12)",
                             "global.__iw_hp_max = 20", "global.__iw_tp_on = !global.__iw_tp_on",
                             "power(2, global.__iw_speed_idx - 2)", "if (timeline_index >= 0)",
                             "iw_splits.txt"):
                self.assertIn(fragment, injected)

            if name == MIGICAN:
                jump = next(script for script in reopened.scripts if script.name == "playerJump")
                self.assertIn("(keyboard_check_pressed(global.jumpbutton) || global.__iw_jc_fire)", jump.code)
                self.assertIn("!keyboard_check_pressed(ord('P'))", jump.code)
                self.assertIn('variable_local_exists("onPlatform")', injected)
                self.assertIn("iw_bh_ground", injected)
                self.assertNotIn("variable_instance_exists(", injected)
                self.assertNotIn("__iw_jc_actor", injected)

            # Verify EVERY injected function call & vk_/mb_/c_ constant exists in the real GM8.0 runner
            runner_raw, pro_only_funcs = gm8_runner_symbols()
            script_names = {s.name for s in project.scripts}
            injected_only = "\n".join(
                a.code for o in reopened.objects for e in o.events
                for a in e.actions if a.code.startswith("// iwtoolkit")
            )
            # Strip comments and string literals before scanning symbols
            clean_code = re.sub(r"//[^\n]*", "", injected_only)
            clean_code = re.sub(r'"[^"]*"', '""', clean_code)
            for sym in set(re.findall(r"\b(?:vk|mb|c)_[a-z0-9_]+\b", clean_code)):
                b_sym = sym.encode("ascii")
                self.assertTrue(
                    (b"\x00" + b_sym + b"\x00") in runner_raw or (bytes([len(b_sym)]) + b_sym) in runner_raw,
                    f"GM8.0 runner 缺少内置常量: {sym}",
                )
            gml_kw = {"if", "else", "while", "for", "with", "switch", "repeat", "until", "return", "exit"}
            for fn in set(re.findall(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s*\(", clean_code)):
                if fn in gml_kw or fn in script_names:
                    continue
                b_fn = fn.encode("ascii")
                self.assertTrue(
                    (b"\x00" + b_fn + b"\x00") in runner_raw or (bytes([len(b_fn)]) + b_fn) in runner_raw,
                    f"GM8.0 runner 缺少内置函数: {fn}",
                )
                if not project.metadata["pro"]:
                    self.assertNotIn(fn, pro_only_funcs, f"GM8.0 Lite 不可调用 Pro 函数: {fn}")
            if name == PAYMENT:
                world_obj = next(o for o in reopened.objects if o.name == "world")
                f2_ev = next(e for e in world_obj.events if (e.kind, e.subtype) == (9, 113))
                esc_ev = next(e for e in world_obj.events if (e.kind, e.subtype) == (9, 27))
                # F2 restart is left 100% native!
                self.assertNotIn("// iwtoolkit", event_code(f2_ev))
                self.assertIn('if (global.__iw_sl_ui) exit;', event_code(esc_ev))
            draw = next(action.code for event, _ in events if (event.kind, event.subtype) == (8, 0)
                        for action in event.actions if action.code.startswith("// iwtoolkit"))
            self.assertNotRegex(draw, r"\|\| object_index ==")
            self.assertLess(len(draw), 14000)
            for fragment in ("if (!visible || image_alpha < 0.25)",
                             "draw_set_color(iw_color)", "if (iw_vw <= 0)", "iw_wink"):
                self.assertIn(fragment, draw)
            if project.metadata["pro"]:
                self.assertIn("draw_set_alpha(iw_alpha)", draw)
            else:
                for pro_only in ("draw_set_alpha", "draw_get_alpha", "draw_sprite_ext"):
                    self.assertNotIn(pro_only, all_code)
            if not upx:
                self.assertIn("x = mouse_x; y = mouse_y", injected)

            changed = set()
            new_groups = reopened.metadata["groups"]
            for group, blocks in project.metadata["groups"].items():
                self.assertEqual(len(new_groups[group]), len(blocks) + (group == "objects"))
                for index, ((start, end), (new_start, new_end)) in enumerate(zip(blocks, new_groups[group])):
                    if plain[start:end] != new_plain[new_start:new_end]:
                        changed.add((group, index))
            self.assertTrue(changed)
            self.assertLessEqual({group for group, _ in changed}, {"scripts", "objects", "rooms"})
            self.assertEqual({index for group, index in changed if group == "rooms"}, {first_room})

            file = gm8_export.export_game(source, dest / "project", "gm81")
            self.assertEqual(file.suffix, ".gm81")
            gm81 = Cursor(file.read_bytes())
            self.assertEqual(gm81.read("3I"), (1234321, 810, project.metadata["game_id"]))
            gm81.skip(16)
            self.assertEqual(gm81.u(), 800)
            self.assertTrue(zlib.decompress(gm81.blob()))
            self.assertEqual(gm81.read("2I"), (800, len(project.metadata["triggers"])))
            for _ in project.metadata["triggers"]:
                self.assertTrue(zlib.decompress(gm81.blob()))
            gm81.skip(8)
            self.assertEqual(gm81.read("2I"), (800, len(project.metadata["constants"])))
            for _ in project.metadata["constants"]:
                gm81.blob()
                gm81.blob()
            gm81.skip(8)
            for group in ("sounds", "sprites", "backgrounds", "paths", "scripts", "fonts",
                          "timelines", "objects", "rooms"):
                self.assertEqual(gm81.read("2I"), (800, len(project.metadata["groups"][group])))
                for _ in project.metadata["groups"][group]:
                    block = Cursor(zlib.decompress(gm81.blob()))
                    if block.flag():
                        self.assertTrue(block.blob())
                        self.assertEqual(block.take(8), bytes(8))
            self.assertEqual(gm81.read("ii"),
                             (project.metadata["last_instance_id"], project.metadata["last_tile_id"]))
            self.assertTrue((file.parent / "project.json").is_file())
            self.assertTrue(any((file.parent / "sprites").glob("*.png")))
            self.assertEqual(len(list((file.parent / "rooms").glob("*.json"))), len(project.rooms))

    @requires_samples(MIGICAN, PAYMENT)
    def test_migican(self):
        self.check_gm8(MIGICAN)

    @requires_samples(PAYMENT)
    def test_payment(self):
        self.check_gm8(PAYMENT)

    @requires_samples(CLASSIC, PAYMENT)
    def test_classic_upx_antidec(self):
        self.check_gm8(CLASSIC, upx=True)

    @requires_samples(COINSTACK)
    def test_coinstack_cab_vm(self):
        path = SAMPLES / COINSTACK
        source = detect(path)
        self.assertEqual(source.engine, "gms_cab_sfx")
        self.assertEqual(source.bytecode, 16)
        self.assertFalse(source.yyc)
        original = load_form(source)
        project, before = read_gms(original, source)
        matches = analyze(project)
        player = next(obj for obj in matches.player_objects if obj.name == "objPlayer")
        death = next(script for script in matches.kill_scripts if script.name == "scrKillPlayer")
        self.assertIn("instance_destroy()", death.code)
        self.assertTrue(project.rooms and project.objects and project.sprites)
        step_id = next(e.actions[0].code_id for e in player.events if (e.kind, e.subtype) == (3, 0))

        with workspace_temp() as temp:
            dest = Path(temp)
            config = full_config(project.rooms[1].index, use_save_script=True,
                                 save_override="scrSaveGame")
            result = gms_patch.patch_game(source, dest / "patched", config)
            self.assertEqual(detect(result.parent).engine, "gms_loose")
            self.assertTrue(any(result.parent.glob("*.exe")))
            self.assertTrue(any(result.parent.glob("*.ogg")))
            changed = result.read_bytes()
            reopened, after = read_gms(changed, detect(result))
            self.assertEqual(len(changed), u32(changed, 4) + 8)
            self.assertEqual(list(before.chunks), list(after.chunks))
            self.assertEqual(before.strings, after.strings[:len(before.strings)])
            self.assertEqual([(r.index, r.name, r.width, r.height) for r in project.rooms],
                             [(r.index, r.name, r.width, r.height) for r in reopened.rooms])
            self.assertEqual([[i.id for i in r.instances] for r in project.rooms],
                             [[i.id for i in r.instances] for r in reopened.rooms])
            self.assertEqual(project.metadata["timelines"], reopened.metadata["timelines"])
            self.assertEqual(project.metadata["sounds"], reopened.metadata["sounds"])
            self.assertEqual([obj.name for obj in project.objects], [obj.name for obj in reopened.objects[:-1]])
            self.assertEqual(reopened.objects[-1].name, gms_patch.snapshot.NAME)
            self.assertTrue(reopened.objects[-1].persistent)
            self.assertEqual([[(e.kind, e.subtype) for e in obj.events] for obj in project.objects],
                             [[(e.kind, e.subtype) for e in obj.events] for obj in reopened.objects[:-1]])
            a, b = before.chunks[b"TPAG"]
            c, d = after.chunks[b"TPAG"]
            old_pages, new_pages = before.table(b"TPAG"), after.table(b"TPAG")
            self.assertEqual([p - a if p else None for p in old_pages],
                             [p - c if p else None for p in new_pages])
            table_size = 4 * (len(old_pages) + 1)
            self.assertEqual(original[a + table_size:b], changed[c + table_size:d])
            for index, (a, b) in before.textures.items():
                c, d = after.textures[index]
                self.assertEqual(original[a:b], changed[c:d])
            guard = after.gml(death.code_id)
            for fragment in ('variable_global_exists("__iw_dready")', "global.__iw_hp = 5",
                             "global.__iw_hp - 1", "max(5, round((room_speed * 0.5)))",
                             "audio_play_sound(4, 0, 0)", "exit;"):
                self.assertIn(fragment, guard)

            def code_named(name):
                return next(code for code in after.codes if code and code.name == f"gml_Object_{name}")

            world = code_named("objWorld_Step_0")
            gui = code_named("objWorld_Draw_64")
            world_draw = code_named("objPlayer_Draw_0")
            step = after.gml(step_id)
            jump = next(script for script in reopened.scripts if script.name == "scrPlayerJump")
            self.assertIn("global.__iw_jump", jump.code)
            self.assertIn("vspeed = (-jump2)", jump.code)
            self.assertNotIn("iw_press_jump =", step)
            for fragment in ("mouse_check_button(3)", "x = mouse_x", "y = mouse_y",
                             'variable_global_exists("grav")', "vspeed = 0", "__iw_save_grav",
                             "global.__iw_tp_on", "global.__iw_restore"):
                self.assertIn(fragment, step)
            controller = reopened.objects[-1]
            controller_code = {(e.kind, e.subtype): e.actions[0].code_id for e in controller.events}
            self.assertEqual(set(controller_code), {(0, 0), (3, 0), (3, 1), (8, 64), (8, 74), (8, 75)})
            main = after.gml(controller_code[3, 0])
            slots = after.gml(controller_code[8, 75])
            self.assertIn("global.__iw_restoring", after.gml(world.index))
            for fragment in ("instance_exists(10)", "with (10)", "instance_create(",
                             "room_goto_next()", "room_goto_previous()",
                             "room_speed = max(", "power(2,", '"iw_sl"',
                             'file_text_open_append("iw_splits.txt")', "file_text_open_write(",
                             "keyboard_check_pressed(219)", "keyboard_check_pressed(221)",
                             "keyboard_check_pressed(36)", "timeline_index >= 0",
                             "timeline_position = global.__iw_save_tl", "global.__iw_boot_t >= 3"):
                self.assertIn(fragment, main)
            self.assertFalse(any(f"{config.save_override}(" in after.gml(code_id)
                                 for code_id in controller_code.values()))
            for fragment in ("mod 50", "get_string(", "file_delete(",
                             "device_mouse_x_to_gui(0)", "global.__iw_slot_label["):
                self.assertIn(fragment, slots)
            for key in (112, 114, 116, 117, 120, 121, 122, 123, 35, 45):
                self.assertIn(f"keyboard_check_pressed({key})", main)
            for key in (118, 119, 46):
                self.assertIn(f"keyboard_check_pressed({key})", slots)
            for fragment in ("global.__iw_tmp_halign = global.__iw_halign",
                             "global.__iw_tmp_valign = global.__iw_valign", "display_get_gui_width()",
                             "draw_set_halign(global.__iw_tmp_halign)", '" TP:"',
                             "draw_set_valign(global.__iw_tmp_valign)", "__iw_tmp_wink", "draw_circle(",
                             "global.__iw_sp[", "global.__iw_slot_label["):
                self.assertIn(fragment, after.gml(gui.index))
            self.assertIn("global.__iw_halign =", after.gml(gui.index))
            for fragment in ("with (all)", "image_alpha < 0.25", "draw_rectangle(", "draw_line(",
                             "draw_set_alpha(global.__iw_tmp_world_alpha)"):
                self.assertIn(fragment, after.gml(world_draw.index))
            for index in (death.code_id, step_id, world.index, gui.index, world_draw.index):
                code = after.codes[index]
                self.assertNotRegex(after.gml(index), r"[<>]=?\(")
                self.assertIn("call", disassemble(code, after.references))
            for code in after.codes:
                if code is None:
                    continue
                addresses = {ins.address for ins in code.instructions} | {code.address + code.length}
                self.assertTrue(all(ins.target in addresses for ins in code.instructions
                                    if ins.target is not None), code.name)

            gmx = gms_export.export_game(detect(result), dest / "project")
            tree = ET.parse(gmx)
            self.assertEqual(tree.getroot().tag, "assets")
            self.assertEqual(len(tree.findall("rooms/room")), len(project.rooms))
            for group, kind in (("sprites", "sprite"), ("backgrounds", "background"),
                                ("scripts", "script"), ("objects", "object"), ("rooms", "room")):
                for node in tree.findall(f"{group}/{kind}"):
                    rel = Path(node.text)
                    resource = gmx.parent / (rel if kind == "script" else
                                             Path(str(rel) + f".{kind}.gmx"))
                    self.assertTrue(resource.is_file(), resource)
                    if kind != "script":
                        self.assertEqual(ET.parse(resource).getroot().tag, kind)
            self.assertTrue((gmx.parent / "project.json").is_file())
            png = next((gmx.parent / "sprites" / "images").glob("*.png"))
            with Image.open(png) as image:
                image.verify()

    @requires_samples(KAMILIA)
    def test_kamilia_embedded_yyc(self):
        path = SAMPLES / KAMILIA
        source = detect(path)
        self.assertEqual(source.engine, "gms_embedded")
        self.assertTrue(source.yyc)
        project, form = read_gms_source(source)
        self.assertEqual((len(project.rooms), len(project.objects), len(project.sprites)), (145, 1046, 853))
        self.assertFalse(form.codes)
        self.assertTrue(any(timeline["moments"] for timeline in project.metadata["timelines"]))
        with workspace_temp() as temp:
            dest = Path(temp)
            out = gms_export.export_game(source, dest / "assets", "folder")
            index = json.loads(out.read_text(encoding="utf-8"))
            self.assertTrue(index["yyc"])
            for group in ("rooms", "objects"):
                self.assertEqual(len(index[group]), len(getattr(project, group)))
                self.assertTrue(all((out.parent / asset["file"]).is_file() for asset in index[group]))
            self.assertTrue(any((out.parent / "sprites").glob("*.png")))
            with self.assertRaisesRegex(FormatError, "YYC.*没有 VM 字节码"):
                gms_patch.patch_game(source, dest / "patched", CheatConfig())
            self.assertFalse((dest / "patched").exists())

    def test_opengmk_isolated_env_redirects_appdata_and_registry(self):
        from iwtoolkit.gm8 import opengmk

        with workspace_temp() as temp:
            out = Path(temp) / "game_out"
            slots = out / "iw_sl"
            base = {"LOCALAPPDATA": r"C:\Users\orig\AppData\Local",
                    "APPDATA": r"C:\Users\orig\AppData\Roaming", "PATH": "x"}
            env_full = opengmk.isolated_env(out, slots, base_env=base)
            self.assertEqual(env_full["LOCALAPPDATA"], str(out / "iw_appdata" / "Local"))
            self.assertEqual(env_full["APPDATA"], str(out / "iw_appdata" / "Roaming"))
            self.assertEqual(env_full["XDG_DATA_HOME"], str(out / "iw_appdata" / "Local"))
            self.assertEqual(env_full["OPENGMK_REG_FILE"], str(slots / "gm8_registry.tsv"))
            self.assertTrue((out / "iw_appdata" / "Local").is_dir())
            self.assertTrue((out / "iw_appdata" / "Roaming").is_dir())
            self.assertTrue(slots.is_dir())
            self.assertEqual(base["LOCALAPPDATA"], r"C:\Users\orig\AppData\Local")

            env_native = opengmk.isolated_env(out, base_env=base)
            self.assertEqual(env_native["LOCALAPPDATA"], str(out / "iw_appdata" / "Local"))
            self.assertNotIn("OPENGMK_REG_FILE", env_native)

    def test_repair_gms_runner_pe_clears_writable_rdata_only_for_gms14(self):
        import struct
        from iwtoolkit.gms.patcher import repair_gms_runner_pe

        def make_pe(sections):
            pe_off = 0x80
            opt_size = 0xE0
            buf = bytearray(pe_off + 24 + opt_size + len(sections) * 40)
            buf[0:2] = b"MZ"
            struct.pack_into("<I", buf, 0x3C, pe_off)
            buf[pe_off:pe_off + 4] = b"PE\0\0"
            struct.pack_into("<HH", buf, pe_off + 4, 0x014C, len(sections))
            struct.pack_into("<H", buf, pe_off + 20, opt_size)
            struct.pack_into("<H", buf, pe_off + 24, 0x010B)
            sec_off = pe_off + 24 + opt_size
            for i, (name, flags) in enumerate(sections):
                entry = sec_off + i * 40
                buf[entry:entry + len(name)] = name
                struct.pack_into("<I", buf, entry + 36, flags)
            return bytes(buf)

        with workspace_temp() as temp:
            gms14 = Path(temp) / "gms14.exe"
            gms14.write_bytes(make_pe([(b".text", 0xE0000020), (b".rdata", 0xC0000040), (b".mydata", 0xD0000040)]))
            self.assertTrue(repair_gms_runner_pe(gms14))
            # Idempotent on second call
            self.assertFalse(repair_gms_runner_pe(gms14))
            data = gms14.read_bytes()
            rdata_flags = struct.unpack_from("<I", data, 0x80 + 24 + 0xE0 + 40 + 36)[0]
            self.assertEqual(rdata_flags, 0x40000040)

            non_gms = Path(temp) / "other.exe"
            non_gms.write_bytes(make_pe([(b".text", 0xE0000020), (b".rdata", 0xC0000040)]))
            self.assertFalse(repair_gms_runner_pe(non_gms))

            upx = Path(temp) / "upx.exe"
            upx.write_bytes(make_pe([(b"UPX0", 0xE0000080), (b".text", 0xE0000020), (b".rdata", 0xC0000040), (b".mydata", 0xD0000040)]))
            self.assertFalse(repair_gms_runner_pe(upx))


if __name__ == "__main__":
    unittest.main()

