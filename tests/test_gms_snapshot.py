"""Offline coverage of the GMS slot bytecode and primitive snapshot codec."""

from bisect import bisect_right
from collections import defaultdict
import bz2
from hashlib import md5
import json
import math
import os
from pathlib import Path
import random
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from gml_static import Machine
from test_audit import check_stack

from iwtoolkit.cheats import (
    CheatConfig, StartupAudio, gm8_boot_warp, gms_practice_arrival, gms_practice_step,
    gms_speed_room_entry, gms_speed_sync, hotkeys, init_state,
)
from iwtoolkit.gms import patcher, snapshot
from iwtoolkit.gms.assembler import Assembler, GLOBAL, SELF, Symbols
from iwtoolkit.gms.decompiler import Code, Reference, decompile, instructions
from iwtoolkit.gms.reader import read_game
from iwtoolkit.models import Action, Event, FormatError, GameSource, Script, pack, pascal, workspace_temp


def empty_room_form(version, name="", *, layout_minor=0):
    """One empty room, no game-specific resources and no player or existing Step."""
    chunks = bytearray()

    def append(tag, payload):
        chunks.extend(tag + pack(len(payload)) + payload)

    gen = bytearray(136)
    gen[1] = version
    struct.pack_into("<2I", gen, 44, 1 if version <= 15 else 2, layout_minor)
    struct.pack_into("<2I", gen, 128, 1, 0)
    append(b"GEN8", gen)
    objects = len(chunks) + 16
    obj = bytearray(pack(1, objects + 8, 0, -1, 1, 0, 0, 0, -100, -1, *([0] * 12)))
    kinds = 15 if version >= 16 else 12
    events = {0: 0, 1: 0, 7: 4}
    if version >= 16:
        events[12] = 0
    pointers = len(obj) + 4
    obj.extend(pack(kinds, *([0] * kinds)))
    for kind in range(kinds):
        struct.pack_into("<I", obj, pointers + kind * 4, objects + len(obj))
        if kind in events:
            here = objects + len(obj)
            obj.extend(pack(1, here + 8, events[kind], 1, here + 20))
            obj.extend(pack(1, 603, 7, 0, 0, 1, 2, 0, 0, 1, -1, 0, 0, 0))
        else:
            obj.extend(pack(0))
    append(b"OBJT", obj)
    room_table = len(chunks) + 16
    room = pack(0, 0, 640, 480, 50, 0, 0, 1, -1, 0, *([0] * (13 if version >= 16 else 12)))
    append(b"ROOM", pack(1, room_table + 8) + room + (pack(0) if layout_minor >= 3 else b""))
    code = len(chunks) + 16
    if version >= 15:
        append(b"CODE", pack(1, code + 12, 0x9D020000, 0, 4, 0, -16, 0))
    else:
        append(b"CODE", pack(1, code + 8, 0, 4, 0x9E020000))
    append(b"VARI", pack(0, 0, 0) if version >= 15 else b"")
    append(b"FUNC", pack(0, 0) if version >= 15 else b"")
    strg = len(chunks) + 16
    if name:
        struct.pack_into("<I", chunks, 8 + 40, strg + 21)
        append(b"STRG", pack(2, strg + 12, strg + 17) + pascal("") + b"\0" + pascal(name) + b"\0")
    else:
        append(b"STRG", pack(1, strg + 8) + pascal("") + b"\0")
    return b"FORM" + pack(len(chunks)) + chunks


def assert_resource_relocation(before, after):
    """Compare original pointer identities after patching an in-memory FORM."""
    def locations(form):
        return {tag: start for tag, (start, _) in form.chunks.items()}

    new = locations(after)
    spans = list(before.chunks.items())
    starts = [start for _, (start, _) in spans]
    object_table_end = 4 * (len(before.table(b"OBJT")) + 1)
    code_headers = {b.header: a.header for b, a in zip(before.codes, after.codes) if b}
    strings = dict(zip(before.string_pointers, after.string_pointers))
    texture_blobs = {span[0]: after.textures[index][0] for index, span in before.textures.items()}

    def location(pos):
        tag, (start, end) = spans[bisect_right(starts, pos) - 1]
        assert start <= pos < end, (tag, pos)
        return tag, pos - start

    def resource_address(tag, offset):
        if tag == b"OBJT" and offset >= object_table_end:
            offset += 4
        return new[tag] + offset

    checked = 0
    for field, target in before.pointers.items():
        source_tag, offset = location(field)
        if source_tag in (b"CODE", b"VARI", b"FUNC", b"STRG"):
            continue  # These records are rebuilt, including their pointers.
        tag, target_offset = location(target)
        if tag == b"STRG":
            expected = strings[target]
        elif tag == b"CODE":
            expected = code_headers[target]
        elif tag == b"TXTR" and target in texture_blobs:
            expected = texture_blobs[target]
        else:
            expected = resource_address(tag, target_offset)
        new_field = resource_address(source_tag, offset)
        assert after.pointers.get(new_field) == expected, (source_tag, offset, tag, expected)
        checked += 1

    for form in (before, after):
        for index, code in enumerate(form.codes):
            if code:
                assert form.pointers[form.chunks[b"CODE"][0] + 4 * (index + 1)] == code.header
        for pointer in form.string_pointers:
            assert form.chunks[b"STRG"][0] <= pointer < form.chunks[b"STRG"][1]
        for field, target in form.pointers.items():
            assert struct.unpack_from("<I", form.data, field)[0] == target
    for index, (start, end) in before.textures.items():
        new_start, new_end = after.textures[index]
        assert before.data[start:end] == after.data[new_start:new_end]
    return checked


def texture_room_form(bytecode):
    """Add linked resources on both sides of OBJT, with known pointer fields."""
    _, base = read_game(empty_room_form(bytecode))
    chunks = {tag: bytearray(base.data[a:b]) for tag, (a, b) in base.chunks.items()}
    modern = bytecode >= 16
    chunks[b"SPRT"] = bytearray(pack(1, 0, 0, 1, 1, *([0] * 11), 2, 0, 0, 0))
    chunks[b"BGND"] = bytearray(pack(1, 0, *([0] * (18 if modern else 5))))
    chunks[b"FONT"] = bytearray(pack(1, 0, *([0] * (10 + (bytecode >= 17))), 1, 0) + bytes(16))
    chunks[b"TPAG"] = bytearray(pack(1, 0) + struct.pack("<10Hh", *([1] * 10), 0))
    chunks[b"TXTR"] = bytearray(pack(1, 0, 1, 0))
    chunks[b"AUDO"] = bytearray(pack(1, 0, 4) + b"OggS")
    room = chunks[b"ROOM"]
    background_list = len(room)
    room.extend(pack(1, 0) + bytes(40))
    if modern:
        layer_list = len(room)
        room.extend(pack(1, 0, 0, 42, 3, *([0] * 7), 0, 1, 0) + bytes(36))
        sprite_list = layer_list + 52
        sprite = sprite_list + 8
        room.extend(pack(0))  # empty layer tile list
        tile_list = len(room) - 4
        chunks[b"EMBI"] = bytearray(pack(1, 1, 0, 0))
        chunks[b"TGIN"] = bytearray(pack(1, 1, 0, 0, *([0] * 5), 1, 0))
    before_object = (b"GEN8", b"SPRT", b"BGND", b"FONT")
    after_room = (b"EMBI", b"TPAG", b"TGIN", b"TXTR", b"AUDO")
    order = (*before_object, b"OBJT", b"ROOM", *(t for t in after_room if t in chunks),
             b"CODE", b"VARI", b"FUNC", b"STRG")
    starts = {}
    pos = 16
    for tag in order:
        starts[tag] = pos
        if tag == b"TXTR":
            chunks[tag].extend(bytes(-(pos + len(chunks[tag])) % 128))
            texture_blob = len(chunks[tag])
            chunks[tag].extend(b"texture\0")
        if tag == b"TGIN":
            prefix = -pos % 4
            chunks[tag][:0] = bytes(prefix)
        pos += 8 + len(chunks[tag])

    fields = {}

    def point(tag, offset, target, record):
        struct.pack_into("<I", chunks[tag], offset, starts[target] + record)
        fields[tag, offset] = (target, record)

    def old_location(address):
        return next((tag, address - a) for tag, (a, b) in base.chunks.items() if a <= address < b)

    for field, address in base.pointers.items():
        point(*old_location(field), *old_location(address))

    point(b"SPRT", 4, b"SPRT", 8)
    point(b"SPRT", 8, b"STRG", 12)
    point(b"SPRT", 68, b"TPAG", 8)
    point(b"SPRT", 72, b"TPAG", 8)
    point(b"BGND", 4, b"BGND", 8)
    point(b"BGND", 24, b"TPAG", 8)
    point(b"FONT", 4, b"FONT", 8)
    point(b"FONT", 36, b"TPAG", 8)
    glyph_field = 52 + (4 if bytecode >= 17 else 0)
    point(b"FONT", glyph_field, b"FONT", glyph_field + 4)
    point(b"TPAG", 4, b"TPAG", 8)
    point(b"TXTR", 4, b"TXTR", 8)
    point(b"TXTR", 12, b"TXTR", texture_blob)
    point(b"AUDO", 4, b"AUDO", 8)
    point(b"ROOM", 8, b"STRG", 12)
    point(b"ROOM", 48, b"ROOM", background_list)
    point(b"ROOM", background_list + 4, b"ROOM", background_list + 8)
    if modern:
        point(b"ROOM", 96, b"ROOM", layer_list)
        point(b"ROOM", layer_list + 4, b"ROOM", layer_list + 8)
        point(b"ROOM", layer_list + 44, b"ROOM", tile_list)
        point(b"ROOM", layer_list + 48, b"ROOM", sprite_list)
        point(b"ROOM", sprite_list + 4, b"ROOM", sprite)
        point(b"ROOM", sprite, b"STRG", 12)
        point(b"EMBI", 8, b"STRG", 12)
        point(b"EMBI", 12, b"TPAG", 8)
        point(b"TGIN", prefix + 8, b"TGIN", prefix + 12)
        point(b"TGIN", prefix + 12, b"STRG", 12)
        for offset in range(16, 36, 4):
            point(b"TGIN", prefix + offset, b"TGIN", prefix + 36)
    data = b"".join(tag + pack(len(chunks[tag])) + chunks[tag] for tag in order)
    return b"FORM" + pack(len(data)) + data, fields


class ModernTextureTests(unittest.TestCase):
    def texture_form(self, stride, blobs):
        raw = bytearray(empty_room_form(17, layout_minor=3))

        def append(tag, payload):
            raw.extend(tag + pack(len(payload)) + payload)

        page = len(raw) + 16
        append(b"TPAG", pack(1, page) + struct.pack("<10Hh", 0, 0, *([1] * 2),
                                                    0, 0, *([1] * 4), 0))
        sprite = len(raw) + 16
        append(b"SPRT", pack(1, sprite, 0, 1, 1, *([0] * 11), 1, page, 0))
        textures = len(raw) + 8
        record = textures + 4 * (1 + len(blobs))
        txtr = bytearray(pack(len(blobs), *(record + i * stride for i in range(len(blobs)))))
        for blob in blobs:
            if stride == 16:
                txtr.extend(pack(1, 0, len(blob), 0))
            else:
                txtr.extend(pack(1, 0, len(blob), 1, 1, 0, 0))
        for index, blob in enumerate(blobs):
            txtr.extend(bytes(-(textures + len(txtr)) % 128))
            struct.pack_into("<I", txtr, record - textures + (index + 1) * stride - 4,
                             textures + len(txtr))
            txtr.extend(blob)
        append(b"TXTR", txtr)
        append(b"ACRV", pack(0))
        struct.pack_into("<I", raw, 4, len(raw) - 8)
        return bytes(raw), record

    def test_modern_strides_and_qoi_sprite_preview(self):
        pixel = (40, 125, 180, 190)
        op = b"\xff" + bytes(pixel)
        qoif = b"qoif" + struct.pack(">IIBB", 1, 1, 4, 0) + op + b"\0" * 7 + b"\1"
        fioq = b"fioq" + struct.pack("<HHI", 1, 1, len(op)) + op
        wrapper = b"2zoq" + struct.pack("<HH", 1, 1)
        for stride in (16, 28):
            for blob in (qoif, wrapper + bz2.compress(qoif), wrapper + bz2.compress(op),
                         wrapper + pack(len(fioq)) + bz2.compress(fioq), fioq):
                for blobs in ((blob,), (blob, qoif)):
                    with self.subTest(stride=stride, magic=blob[:4], count=len(blobs)):
                        raw, record = self.texture_form(stride, blobs)
                        project, form = read_game(raw)
                        self.assertEqual(form.version, (2, 3, 0, 0))
                        self.assertEqual(len(project.rooms), 1)
                        self.assertEqual(form.image(project.sprites[0].frames[0]).getpixel((0, 0)), pixel)
                        self.assertEqual(form.texture_padding[0], record + stride * len(blobs))
                        for i in range(len(blobs)):
                            offset = form.textures[i][0]
                            self.assertEqual(form.pointers[record + stride * (i + 1) - 4], offset)
                            self.assertEqual(offset % 128, 0)
                        with self.assertRaisesRegex(FormatError, "ACRV.*直接运行原版"):
                            patcher.patch_data(raw, project.source, CheatConfig(), parsed=(project, form))

    def test_invalid_qoi_pixel_run_and_truncated_bzip2(self):
        header = b"qoif" + struct.pack(">IIBB", 1, 1, 4, 0)
        wrapper = b"2zoq" + struct.pack("<HH", 1, 1)
        for blob in (header + b"\xc1" + b"\0" * 7 + b"\1", wrapper + bz2.compress(header)[:-8]):
            raw, _ = self.texture_form(28, (blob,))
            project, form = read_game(raw)
            with self.assertRaises(FormatError):
                form.image(project.sprites[0].frames[0])


class ValuesMachine(Machine):
    def __init__(self, values, *, modern):
        super().__init__()
        self.values.update(values)
        self.values.update({snapshot.LIST: 0, snapshot.IDS: 1, snapshot.WRITES: 2,
                            snapshot.CURSOR: 0, "id": 100021})
        self.state = []
        self.modern = modern
        self.present = {"caption", "grid", "vector", "100021:target"}

    def call(self, name, args):
        if name == "ds_list_add":
            self.state.append(args[1])
            return 0
        if name == "ds_list_find_value":
            return self.state[args[1]]
        if name == "ds_map_exists":
            return args[1] in ({100030} if args[0] == 1 else self.present)
        if name == "ds_map_find_value":
            return 100144
        if name == "ds_map_replace":
            self.present.add(args[1])
            return 0
        if name == "variable_global_exists":
            return f"global.{args[0]}" in self.values
        if name == "is_array":
            return isinstance(args[0], list)
        if name == "is_string":
            return isinstance(args[0], str)
        if name == "is_real" and isinstance(args[0], bool):
            return False
        if name == "is_bool":
            return isinstance(args[0], bool)
        if name in ("is_int32", "is_int64"):
            return False
        if name in ("array_length", "array_height_2d"):
            return len(args[0])
        if name == "array_length_2d":
            return len(args[0][args[1]])
        if name == "array_length_1d":
            return len(args[0][0]) if args[0] else 0
        if name == "array_get":
            return args[0][args[1]]
        if name == "array_create":
            return [0] * args[0]
        if name == "array_set":
            args[0][args[1]] = args[2]
            return 0
        return super().call(name, args)

    def get(self, key):
        if isinstance(key, tuple) and not self.modern:
            _, name, sub = key
            row, col = divmod(self.expr(sub), 32000)
            return self.values[name][row][col]
        return super().get(key)

    def set(self, key, value):
        if isinstance(key, tuple) and not self.modern:
            _, name, sub = key
            row, col = divmod(self.expr(sub), 32000)
            if self.values[name] == 0:
                self.values[name] = []
            rows = self.values[name]
            while len(rows) <= row:
                rows.append([])
            while len(rows[row]) <= col:
                rows[row].append(0)
            rows[row][col] = value
        else:
            super().set(key, value)


class FrameMachine(ValuesMachine):
    def __init__(self):
        super().__init__({"instance_count": 0, "score": 8, "lives": 4, "health": 90,
                          "global.__iw_sl_slot": 50, "global.__iw_sl_ui": 0,
                          "global.__iw_cmd_save": 0, "global.__iw_cmd_load": 0,
                          "global.__iw_restoring": 0, "global.__iw_sl_load_id": 0,
                          "global.__iw_sl_page": 4, "global.__iw_paused": 0,
                          "__iw_pause_toggle": 0, "__iw_pause_frame": -1, "__iw_pause_ids": 3,
                          "application_surface": 7}, modern=False)
        self.instances.clear()
        self.seed = 123456789
        self.rng = random.Random(self.seed)
        self.pending_room = None
        self.window_size = (960, 720)
        self.fullscreen = False
        self.pause_ids = []
        self.frozen = set()
        self.activated = set()
        for name in snapshot.PORT_FIELDS + snapshot.LEGACY_VIEW_FIELDS:
            for i in range(8):
                self.arrays[name, i] = i

    def get(self, key):
        if key == "id" and getattr(self, "_with_key", None) is not None:
            return self._with_key
        return Machine.get(self, key)

    def set(self, key, value):
        Machine.set(self, key, value)

    def call(self, name, args):
        if name in ("surface_exists", "object_exists"):
            return True
        if name in ("surface_get_width", "surface_get_height"):
            return 16
        if name == "surface_save":
            self.files[args[1]] = "live frame"
            return 0
        if name == "sprite_create_from_surface":
            return 12
        if name == "sprite_save":
            self.files[args[2]] = f"frozen frame {args[0]}"
            return 0
        if name in ("sprite_delete", "audio_pause_all", "audio_resume_all"):
            self.calls.append((name, args))
            return 0
        if name == "ds_list_clear" and args[0] == 3:
            self.pause_ids.clear()
            return 0
        if name == "ds_list_add" and args[0] == 3:
            self.pause_ids.append(args[1])
            return 0
        if name == "ds_list_size" and args[0] == 3:
            return len(self.pause_ids)
        if name == "ds_list_find_value" and args[0] == 3:
            return self.pause_ids[args[1]]
        if name == "instance_activate_object":
            self.activated.add(args[0])
            return 0
        if name == "instance_deactivate_all":
            self.frozen.update(self.instances)
            self.values["instance_count"] = 0
            self.instances.clear()
            return 0
        if name == "ds_list_create":
            self.state = []
            return 0
        if name == "ds_list_destroy":
            self.state = []
            return 0
        if name == "ds_list_size":
            return len(self.state)
        if name == "ds_list_replace":
            self.state[args[1]] = args[2]
            return 0
        if name == "ds_list_write":
            return json.dumps(self.state)
        if name == "ds_list_read":
            self.state = json.loads(args[1])
            return 0
        if name in ("ds_map_create", "ds_map_destroy"):
            return 1
        if name == "md5_string_utf8":
            return md5(args[0].encode()).hexdigest()
        if name == "string_copy":
            return args[0][args[1] - 1:args[1] - 1 + args[2]]
        if name == "random":
            return self.rng.random() * args[0]
        if name == "random_get_seed":
            return self.seed
        if name == "random_set_seed":
            self.seed = args[0]
            self.rng.seed(self.seed)
            return 0
        if name == "randomize":
            return 0  # Exercise the same-seed collision branch.
        if name == "window_get_fullscreen":
            return self.fullscreen
        if name == "window_get_width":
            return self.window_size[0]
        if name == "window_get_height":
            return self.window_size[1]
        if name == "window_set_size":
            self.calls.append((name, args))
            self.window_size = tuple(args)
            return 0
        if name == "room_goto":
            self.pending_room = args[0]
            return 0
        return super().call(name, args)


class DSFrameMachine(FrameMachine):
    def __init__(self):
        super().__init__()
        self.maps, self.lists, self.grids = {}, {}, {}
        self.owned = {}
        self.ds_id = 20
        self.saved_fields = {"link": 0}

    def call(self, name, args):
        kind = name.split("_")[1] if name.startswith("ds_") else ""
        if name == "ds_exists":
            return args[0] in {1: self.maps, 2: self.lists, 5: self.grids}[args[1]]
        if name in ("ds_map_create", "ds_grid_create"):
            self.ds_id += 1
            if kind == "map":
                self.maps[self.ds_id] = {}
            else:
                self.grids[self.ds_id] = [[0] * args[0] for _ in range(args[1])]
            return self.ds_id
        if name == "ds_list_create" and self.state:
            self.ds_id += 1
            self.lists[self.ds_id] = []
            return self.ds_id
        handle = args[0] if args else None
        if kind == "map" and handle in self.maps:
            data = self.maps[handle]
            if name in ("ds_map_add", "ds_map_replace", "ds_map_add_list"):
                data[args[1]] = args[2]
                if name == "ds_map_add_list":
                    self.owned[handle, args[1]] = "list"
                return 0
            if name == "ds_map_is_list":
                return self.owned.get((handle, args[1])) == "list"
            if name == "ds_map_exists":
                return args[1] in data
            if name == "ds_map_find_value":
                return data[args[1]]
            if name == "ds_map_find_first":
                return next(iter(data))
            if name == "ds_map_find_next":
                return list(data)[list(data).index(args[1]) + 1]
            if name == "ds_map_size":
                return len(data)
            if name == "ds_map_delete":
                data.pop(args[1], None)
                return 0
            if name == "ds_map_clear":
                data.clear()
                return 0
            if name == "ds_map_destroy":
                for key in list(data):
                    if self.owned.pop((handle, key), None) == "list":
                        self.lists.pop(data[key])
                del self.maps[handle]
                return 0
        if kind == "list" and handle in self.lists:
            if name == "ds_list_add":
                self.lists[handle].append(args[1])
                return 0
            if name == "ds_list_size":
                return len(self.lists[handle])
            if name == "ds_list_find_value":
                return self.lists[handle][args[1]]
            if name == "ds_list_destroy":
                del self.lists[handle]
                return 0
        if kind == "grid":
            grid = self.grids[handle]
            if name == "ds_grid_destroy":
                del self.grids[handle]
                return 0
            if name == "ds_grid_width":
                return len(grid[0])
            if name == "ds_grid_height":
                return len(grid)
            if name == "ds_grid_get":
                return grid[args[2]][args[1]]
            if name == "ds_grid_set":
                grid[args[2]][args[1]] = args[3]
                return 0
        if name == "variable_instance_exists":
            return args[1] in self.instances.get(args[0], {})
        if name == "path_exists":
            return False
        if name == "instance_create":
            fields = {name: 0 for name in snapshot.INSTANCE_FIELDS + snapshot.PATH_FIELDS}
            fields.update(self.saved_fields, x=args[0], y=args[1], object_index=args[2], depth=0, path_index=-1)
            instance = 100031
            self.instances[instance] = fields
            return instance
        return super().call(name, args)


class AudioMachine(FrameMachine):
    def __init__(self):
        super().__init__()
        self.voices = {}
        self.next_handle = 100120
        self.audio_maps = {key: {} for key in range(4, 12)}
        self.streams = {}
        self.next_stream = 300001
        self.values.update({
            snapshot.AUDIO_STREAMS: 7, snapshot.AUDIO_STREAM_REMAP: 8,
            snapshot.AUDIO_VOICES: 9, snapshot.AUDIO_VOICE_LOOPS: 10, snapshot.AUDIO_PAUSED: 11,
        })
        self.values.update({snapshot.AUDIO_HANDLES: 4, snapshot.AUDIO_LOOPS: 5, snapshot.AUDIO_REMAP: 6,
                            snapshot.AUDIO_FORMAT: 3})
        self.controller_ready = True

    def call(self, name, args):
        if name == "instance_exists" and args == [1]:
            return self.controller_ready
        if name.startswith("ds_map_") and args and args[0] in self.audio_maps:
            data = self.audio_maps[args[0]]
            if name == "ds_map_exists":
                return args[1] in data
            if name == "ds_map_find_value":
                return data[args[1]]
            if name == "ds_map_replace":
                data[args[1]] = args[2]
                return 0
            if name == "ds_map_clear":
                data.clear()
                return 0
            if name == "ds_map_delete":
                data.pop(args[1], None)
                return 0
            if name == "ds_map_size":
                return len(data)
            if name == "ds_map_find_first":
                return next(iter(data))
            if name == "ds_map_find_next":
                keys = list(data)
                return keys[keys.index(args[1]) + 1]
        if name == "audio_is_playing":
            return args[0] in self.voices or any(v.sound == args[0] for v in self.voices.values())
        if name == "audio_is_paused":
            return any(voice.paused for handle, voice in self.voices.items() if args[0] in (handle, voice.sound))
        if name == "audio_create_stream":
            stream = self.next_stream
            self.next_stream += 1
            self.streams[stream] = args[0]
            return stream
        if name == "audio_destroy_stream":
            if args[0] not in self.streams:
                return -1
            del self.streams[args[0]]
            self.call("audio_stop_sound", args)
            return 1
        if name == "audio_sound_get_pitch":
            return self.voices[args[0]].pitch
        if name == "audio_sound_get_track_position":
            return self.voices[args[0]].position if args[0] in self.voices else 0
        if name == "audio_sound_get_gain":
            return self.voices[args[0]].gain if args[0] in self.voices else 1
        if name in snapshot.AUDIO_PLAYS:
            self.calls.append((name, args))
            handle = self.next_handle
            self.next_handle += 1
            sound = args[1] if name == "audio_play_sound_on" else args[0]
            self.voices[handle] = SimpleNamespace(sound=sound, loop=bool(args[snapshot.AUDIO_PLAYS[name]]),
                                                 position=0, gain=1, pitch=1, paused=False)
            return handle
        if name == "audio_stop_sound":
            self.calls.append((name, args))
            for handle, voice in list(self.voices.items()):
                if args[0] in (handle, voice.sound):
                    del self.voices[handle]
            return 0
        if name in ("audio_pause_all", "audio_resume_all"):
            for voice in self.voices.values():
                voice.paused = name == "audio_pause_all"
        if name in ("audio_resume_sound", "audio_pause_sound", "audio_sound_set_track_position",
                    "audio_sound_pitch", "audio_sound_gain"):
            self.calls.append((name, args))
            if args[0] in self.voices:
                voice = self.voices[args[0]]
                if name in ("audio_resume_sound", "audio_pause_sound"):
                    voice.paused = name == "audio_pause_sound"
                elif name == "audio_sound_pitch":
                    voice.pitch = args[1]
                elif name == "audio_sound_set_track_position":
                    voice.position = args[1]
                else:
                    voice.gain = args[1]
            return 0
        return super().call(name, args)

    def run_audio_code(self, form, code):
        """Execute the bytecode subset used by the synthetic native audio event."""
        stack = []
        by_address = {ins.address: ins for ins in code.instructions}
        pos = code.address
        while pos < code.address + code.length:
            ins = by_address[pos]
            pos += ins.size
            ref = form.references.get(ins.address)
            key = "global." + ref.name if ref and ins.instance == GLOBAL else ref.name if ref else None
            if ins.opcode in (0x84, 0xC0, 0xC2):
                operand = form.strings[ins.operand] if ins.type1 == 6 else ins.operand
                stack.append(self.values[key] if ref else operand)
            elif ins.opcode == 0x07:
                if ins.type2 == 4:
                    stack[-1] = bool(stack[-1])
            elif ins.opcode == 0x45:
                self.values[key] = stack.pop()
            elif ins.opcode == 0x15 and ins.comparison in (3, 5):
                right, left = stack.pop(), stack.pop()
                stack.append(left >= right if ins.comparison == 5 else left == right)
            elif ins.opcode == 0xD9:
                stack.append(self.call(ref.name, [stack.pop() for _ in range(ins.word & 65535)]))
            elif ins.opcode == 0x9E:
                stack.pop()
            elif ins.opcode == 0xB8:
                if not stack.pop():
                    pos = ins.target
            elif ins.opcode == 0xB6:
                pos = ins.target
            elif ins.opcode == 0x9D:
                break
            else:
                raise AssertionError(ins)
        assert not stack, stack


class GMSSnapshotTests(unittest.TestCase):
    def test_patch_generation_seeds_original_gms_saves_once(self):
        with workspace_temp() as temporary, patch.dict(os.environ, {"LOCALAPPDATA": temporary}):
            root = Path(temporary)
            source_path = root / "game" / "data.win"
            source_path.parent.mkdir()
            source_path.write_bytes(empty_room_form(16, "OriginalGame"))
            source = GameSource(source_path, "gms_loose")
            original = root / "OriginalGame"
            (original / "Data").mkdir(parents=True)
            (original / "iw_sl").mkdir()
            (original / "Data" / "save1").write_bytes(b"original")
            (original / "config.ini").write_bytes(b"Fullscreen_mode=1")
            (original / "iw_sl" / "s1.txt").write_bytes(b"foreign snapshot")
            originals = {path.relative_to(original): (path.read_bytes(), path.stat().st_mtime_ns)
                         for path in original.rglob("*") if path.is_file()}
            isolated = root / patcher.isolated_save_name(source_path, original.name)
            (isolated / "iw_sl").mkdir(parents=True)
            (isolated / "iw_sl" / "s2.txt").write_bytes(b"toolkit snapshot")

            patcher.patch_game(source, root / "patched", CheatConfig())
            self.assertEqual((isolated / "Data" / "save1").read_bytes(), b"original")
            self.assertEqual((isolated / "config.ini").read_bytes(), b"Fullscreen_mode=1")
            self.assertEqual([path.name for path in (isolated / "iw_sl").iterdir()], ["s2.txt"])
            self.assertTrue((isolated / ".iw_seeded").is_file())
            self.assertEqual(originals, {
                path.relative_to(original): (path.read_bytes(), path.stat().st_mtime_ns)
                for path in original.rglob("*") if path.is_file()
            })

            (isolated / "Data" / "save1").write_bytes(b"new")
            (isolated / "config.ini").unlink()
            patcher.patch_game(source, root / "patched", CheatConfig())
            self.assertEqual((isolated / "Data" / "save1").read_bytes(), b"new")
            self.assertFalse((isolated / "config.ini").exists())

    def test_seed_keeps_existing_config_and_only_fills_empty_save_directories(self):
        with workspace_temp() as temporary, patch.dict(os.environ, {"LOCALAPPDATA": temporary}):
            root = Path(temporary)
            source = root / "game.exe"
            original = root / "NativeGame"
            isolated = root / patcher.isolated_save_name(source, original.name)
            (original / "Data").mkdir(parents=True)
            (isolated / "Data").mkdir(parents=True)
            for path, contents in (
                (original / "config.ini", b"Fullscreen_mode=1"),
                (original / "Data" / "save1", b"old"),
                (original / "Data" / "save2", b"second slot"),
                (isolated / "config.ini", b"Fullscreen_mode=0"),
            ):
                path.write_bytes(contents)

            patcher.seed_isolated_saves(source, original.name)
            self.assertEqual((isolated / "config.ini").read_bytes(), b"Fullscreen_mode=0")
            self.assertEqual((isolated / "Data" / "save1").read_bytes(), b"old")
            self.assertEqual((isolated / "Data" / "save2").read_bytes(), b"second slot")
            self.assertTrue((isolated / ".iw_seeded").is_file())

    def test_seed_skips_existing_progress_and_resumes_interrupted_copy(self):
        with workspace_temp() as temporary, patch.dict(os.environ, {"LOCALAPPDATA": temporary}):
            root = Path(temporary)
            source = root / "game.exe"
            original = root / "NativeGame"
            isolated = root / patcher.isolated_save_name(source, original.name)
            original.mkdir()
            isolated.mkdir()
            (original / "save1").write_bytes(b"old")
            (original / "save2").write_bytes(b"second slot")
            (isolated / "save1").write_bytes(b"practice progress")
            patcher.seed_isolated_saves(source, original.name)
            self.assertEqual((isolated / "save1").read_bytes(), b"practice progress")
            self.assertFalse((isolated / "save2").exists())

            (isolated / "save1").unlink()
            copy = patcher.shutil.copyfileobj

            def interrupt_second_save(stream, destination):
                if Path(stream.name).name == "save2":
                    raise OSError("interrupted copy")
                copy(stream, destination)

            with patch.object(patcher.shutil, "copyfileobj", side_effect=interrupt_second_save):
                with self.assertRaisesRegex(OSError, "interrupted copy"):
                    patcher.seed_isolated_saves(source, original.name)
            self.assertFalse((isolated / ".iw_seeded").exists())
            self.assertFalse((isolated / "save2").exists())
            patcher.seed_isolated_saves(source, original.name)
            self.assertEqual((isolated / "save1").read_bytes(), b"old")
            self.assertEqual((isolated / "save2").read_bytes(), b"second slot")
            self.assertTrue((isolated / ".iw_seeded").is_file())
            self.assertFalse((isolated / ".iw_seeding").exists())

    def test_pause_frame_fits_wide_gui_without_stretching(self):
        class DrawMachine(FrameMachine):
            def call(self, name, args):
                if name == "sprite_get_width":
                    return 800
                if name == "sprite_get_height":
                    return 608
                if name == "display_get_gui_width":
                    return 2560
                if name == "display_get_gui_height":
                    return 1440
                if name.startswith("draw_"):
                    self.calls.append((name, args))
                    return 0
                return super().call(name, args)

        vm = DrawMachine()
        vm.values.update({"global.__iw_paused": 1, "__iw_pause_frame": 3, "c_white": 0xFFFFFF})
        vm.run(snapshot.pause_draw())
        draw, = (args for name, args in vm.calls if name == "draw_sprite_stretched_ext")
        sprite, subimage, x, y, width, height, _, _ = draw
        self.assertEqual((sprite, subimage, y), (3, 0, 0))
        self.assertAlmostEqual(height, 1440)
        self.assertAlmostEqual(width / height, 800 / 608)
        self.assertAlmostEqual(2 * x + width, 2560)

    def test_default_window_fits_and_centers_once(self):
        vm = self.window_fit_machine()
        code = snapshot.fit_default_window()
        vm.run(code)
        self.assertEqual(vm.window_size, (800, 608))
        vm.values["current_time"] += 250
        vm.run(code)
        self.assertEqual(vm.window_size, (1400, 1064))
        self.assertEqual(vm.window_size[0] * 608, vm.window_size[1] * 800)
        self.assertIn(("window_set_position", [580, 188]), vm.calls)

        vm.window_size = (1000, 760)
        vm.values["room"] += 1
        vm.run(code)
        self.assertEqual(vm.window_size, (1000, 760))
        self.assertEqual(vm.calls.count(("window_set_size", [1400, 1064])), 1)

    def test_default_window_respects_fullscreen_and_existing_window_sizes(self):
        code = snapshot.fit_default_window()
        for name, initial, changed, fullscreen, display in (
            ("fullscreen", (800, 608), (800, 608), True, (2560, 1440)),
            ("native integer zoom", (1600, 1216), (1600, 1216), False, (2560, 1440)),
            ("manual resize during startup", (800, 608), (835, 635), False, (2560, 1440)),
            ("small monitor", (800, 608), (800, 608), False, (1200, 850)),
        ):
            with self.subTest(name=name):
                vm = self.window_fit_machine()
                vm.window_size, vm.fullscreen, vm.display = initial, fullscreen, display
                vm.run(code)
                vm.window_size = changed
                vm.values["current_time"] += 250
                vm.run(code)
                vm.fullscreen = False
                vm.run(code)
                self.assertEqual(vm.window_size, changed)
                self.assertFalse(any(name.startswith("window_set_") for name, _ in vm.calls))

    @staticmethod
    def window_fit_machine():
        class WindowMachine(FrameMachine):
            display = (2560, 1440)

            def call(self, name, args):
                if name == "surface_exists":
                    return True
                if name == "surface_get_width":
                    return 800
                if name == "surface_get_height":
                    return 608
                if name == "display_get_width":
                    return self.display[0]
                if name == "display_get_height":
                    return self.display[1]
                if name == "window_set_position":
                    self.calls.append((name, args))
                    return 0
                return super().call(name, args)

        vm = WindowMachine()
        vm.values.update({"__iw_window_fit_at": 0, "current_time": 20, "application_surface": 1})
        vm.window_size = (800, 608)
        return vm

    def test_cross_room_restore_keeps_new_aspect_or_larger_window(self):
        form = SimpleNamespace(version=(1, 0, 0, 1657), bytecode=14, functions=[])
        project = SimpleNamespace(metadata={"sounds": {}})
        code = snapshot.frame_code(form, project, snapshot.Controller(5, 0), 0, True,
                                   {SELF: [], GLOBAL: []}, [], False)
        for width, height in ((800, 608), (1280, 960)):
            with self.subTest(width=width, height=height):
                vm = FrameMachine()
                vm.pressed = {118}
                vm.run(code)
                vm.pressed = {119}
                vm.values["room"] = 11
                vm.run(code)
                self.assertEqual(vm.pending_room, 10)
                vm.pressed.clear()
                vm.values["room"] = vm.pending_room
                vm.window_size = (width, height)
                vm.run(code)
                self.assertEqual(vm.values["global.__iw_sl_load_result"], 11)
                self.assertEqual(vm.window_size, (width, height))
                self.assertFalse(any(name == "window_set_size" for name, _ in vm.calls))

    def test_patch_save_identity_matches_live_directory_for_each_vm(self):
        from iwtoolkit.qt_app.trainer_window import _live_save_dir

        original_name = " Shared Project?! "
        source = GameSource(Path("games/one/main.exe"), "gms_cab_sfx")
        sibling = GameSource(Path("games/two/main.exe"), "gms_cab_sfx")
        for version in (14, 15, 16, 17):
            with self.subTest(bytecode=version):
                original = empty_room_form(version, original_name)
                project, form = read_game(original, source)
                self.assertEqual(project.metadata["name"], original_name)
                identities = []
                for candidate, config in (
                    (source, CheatConfig()),
                    (source, CheatConfig(start_room=0)),
                    (source, CheatConfig(start_slot=50)),
                    (sibling, CheatConfig()),
                ):
                    parsed = (project, form) if candidate == source else read_game(original, candidate)
                    result = patcher.patch_data(original, candidate, config, parsed=parsed)
                    patched, _ = read_game(result, candidate)
                    name = patched.metadata["name"]
                    identities.append(name)
                    self.assertEqual(name, patcher.isolated_save_name(candidate.path, original_name))
                    self.assertNotEqual(name, original_name)
                    entry = SimpleNamespace(source=candidate, project=project)
                    local = Path("isolated-appdata")
                    with patch.dict(os.environ, {"LOCALAPPDATA": str(local)}):
                        self.assertEqual(_live_save_dir(entry, Path("output")), local / name / "iw_sl")
                self.assertEqual(identities[:3], [identities[0]] * 3)
                self.assertNotEqual(identities[0], identities[3])

    def test_bc14_division_uses_native_boxed_operands(self):
        for version in (14, 15):
            _, form = read_game(empty_room_form(version))
            symbols = Symbols(form)
            compiled = Assembler(symbols).compile("a = global.total / 60; b = 1 / current; c = left / right;")
            code = list(instructions(compiled.data, 0, len(compiled.data), version))
            div_types = [i.word >> 16 & 0xFF for i in code if i.opcode == 0x09]
            conversions = [i.word >> 16 & 0xFF for i in code if i.opcode == 0x07]
            stores = [i.type2 for i in code if i.opcode == 0x45]
            if version == 14:
                self.assertEqual(div_types, [0x50, 0x05, 0x55])
                self.assertEqual(conversions, [0x02, 0x02])
                self.assertEqual(stores, [5, 5, 5])
            else:
                self.assertEqual(div_types, [0, 0, 0])
                self.assertEqual(conversions, [0x05, 0x02, 0x02, 0x05, 0x05, 0x05])
                self.assertEqual(stores, [0, 0, 0])

    def test_bc14_controller_and_draw_never_unbox_variables_to_double(self):
        for config in (CheatConfig(), CheatConfig(start_room=0, start_slot=50)):
            patched = patcher.patch_data(empty_room_form(14), None, config)
            _, form = read_game(patched)
            controller = [code for code in form.codes if code and code.name.startswith("gml_Object___iw_vm_snapshot")]
            self.assertTrue(any(i.opcode == 0x09 for code in controller for i in code.instructions))
            for code in controller:
                self.assertFalse(any(i.opcode == 0x07 and (i.type1, i.type2) == (5, 0)
                                     for i in code.instructions), code.name)

    def test_air_jump_gate_preserves_launch_speed_and_ground_branch(self):
        for version in (14, 15, 16, 17):
            with self.subTest(version=version):
                _, form = read_game(empty_room_form(version))
                symbols = Symbols(form)
                snippet = Assembler(symbols).compile("""
if (djump == 1) { image_index = 2; }
if (ground) { vspeed = -8.5; }
else if (djump == 1) { vspeed = -jump2; djump = 0; }
""")
                _, form = read_game(patcher.relocate_form(form, symbols, {form.codes[0].address: snippet}))
                symbols = Symbols(form)
                gates = patcher.native_air_jump_gates(symbols, form.codes[0])
                self.assertEqual(len(gates), 1)
                _, patched = read_game(patcher.relocate_form(form, symbols, gates))
                vm = Machine()
                vm.values.update({"ground": 1, "djump": 0, "jump2": 6.25, "global.__iw_jump": 1})
                vm.run(patched.gml(0))
                self.assertEqual(vm.values["vspeed"], -8.5)
                vm.values["ground"] = 0
                for _ in range(3):
                    vm.values["vspeed"] = 0
                    vm.run(patched.gml(0))
                    self.assertEqual(vm.values["vspeed"], -6.25)
                    self.assertEqual(vm.values["djump"], 0)
                self.assertNotEqual(vm.values.get("image_index"), 2)
                vm.values.update({"vspeed": 1, "global.__iw_jump": 0})
                vm.run(patched.gml(0))
                self.assertEqual(vm.values["vspeed"], 1)
                vm.values["djump"] = 1
                vm.run(patched.gml(0))
                self.assertEqual(vm.values["vspeed"], -6.25)

    def test_early_vm_start_events_bootstrap_before_native_global_writes(self):
        for subtype in (2, 3, 4):
            with self.subTest(subtype=subtype):
                _, form = read_game(empty_room_form(14))
                symbols = Symbols(form)
                startup = Assembler(symbols).compile("global.gameStarted = 1;")
                original = patcher.relocate_form(form, symbols, {form.codes[0].address: startup})
                project, form = read_game(original)
                project.objects[0].events = [Event(7, subtype, [Action(form.gml(0), code_id=0)])]
                _, patched = read_game(patcher.patch_data(original, None, CheatConfig(), parsed=(project, form)))
                body = patched.gml(0)
                self.assertIn('ds_map_replace(global.__iw_vm_writes, "gameStarted", 1);', body)
                if subtype in (2, 4):
                    self.assertLess(body.index("instance_create"), body.index("global.gameStarted = 1;"))
                else:
                    self.assertNotIn("instance_create", body)

    def test_extension_tracking_init_uses_first_live_gml_init_before_glob(self):
        _, form = read_game(empty_room_form(14))
        symbols = Symbols(form)
        symbols.string("fixture_extension")
        entries = ("ignored", "missing", "first", "later")
        for entry in entries:
            symbols.string(entry)
        obj_start = form.chunks[b"OBJT"][0]
        controller = snapshot.Controller(1, obj_start + 8)
        symbols.string(controller.name)
        for entry in ("later", "ignored", "first"):
            name = f"gml_Script_{entry}"
            symbols.string(name)
            body = Assembler(symbols).compile(f"global.{entry}_map = ds_map_create(); exit;")
            controller.codes.append((name, body))
        raw = patcher.relocate_form(form, symbols, {}, controller=controller)
        _, form = read_game(raw)
        strings = {form.strings[index]: pointer for pointer, index in form.string_pointers.items()}
        extn_start = len(raw) + 8
        extension = extn_start + 8
        first_file = extension + 4 * (4 + len(entries))
        files = [pack(strings["fixture_extension"], 0, strings[entry], kind, 0)
                 for entry, kind in zip(entries, (1, 2, 2, 2))]
        extn = (pack(1, extension, 0, 0, 0, len(files),
                     *(first_file + index * len(files[0]) for index in range(len(files))))
                + b"".join(files))
        for glob in (pack(0), pack(1, 0)):
            with self.subTest(glob=glob):
                chunks = raw[8:] + b"EXTN" + pack(len(extn)) + extn + b"GLOB" + pack(len(glob)) + glob
                original = b"FORM" + pack(len(chunks)) + chunks
                _, patched = read_game(patcher.patch_data(original, None, CheatConfig()))
                code_ids = {code.name: code.index for code in patched.codes if code}
                body = patched.gml(code_ids["gml_Script_first"])
                self.assertTrue(body.startswith(f"{snapshot.DS_FIELDS} = ds_map_create();"), body)
                self.assertIn(f"{snapshot.WRITES} = ds_map_create();", body)
                self.assertIn("global.first_map", body)
                for name in ("gml_Script_ignored", "gml_Script_later", "gml_Object___iw_vm_snapshot_Create_0"):
                    self.assertNotIn(f"{snapshot.WRITES} = ds_map_create();", patched.gml(code_ids[name]))
                self.assertNotIn(f"{snapshot.WRITES} = ds_map_create();", patched.gml(0))

    def test_audio_reuse_and_restore_current_music(self):
        save, load = snapshot.audio_values([7], {"audio_play_sound"})
        vm = AudioMachine()
        handle = vm.call("audio_play_sound", [7, 0, False])
        vm.values.update({"global.currentMusic": handle, "global.currentMusicID": 7})
        vm.voices[handle].position = 2.5
        vm.voices[handle].gain = 0.6
        vm.run(save)
        self.assertEqual(vm.state, [True, handle, True, 2.5, 0.6])
        vm.voices[handle].position = 9
        vm.voices[handle].gain = 1
        vm.calls.clear()
        vm.run(load)
        self.assertEqual(vm.calls, [("audio_resume_sound", [handle]),
                                    ("audio_sound_set_track_position", [handle, 2.5]),
                                    ("audio_sound_gain", [handle, 0.6, 0])])
        self.assertEqual(vm.audio_maps[vm.values[snapshot.AUDIO_HANDLES]], {7: handle})
        vm.values[snapshot.CURSOR] = 0
        vm.voices.clear()
        vm.run(load)
        self.assertEqual(vm.values["global.currentMusic"], handle + 1)
        vm.state = [False]
        vm.values[snapshot.CURSOR] = 0
        vm.run(load)
        self.assertEqual(vm.voices, {})

    def test_dynamic_stream_emitter_capture_and_cold_restore(self):
        for version in (14, 15, 16, 17):
            with self.subTest(bytecode=version):
                form = self.patch_audio_event(version, """
global.stream = audio_create_stream("music/theme.ogg");
global.first_voice = audio_play_sound_on(4, global.stream, true, 1);
global.voice = audio_play_sound_on(4, global.stream, false, 2);
global.other_stream = audio_create_stream("unused.ogg");
audio_destroy_stream(global.other_stream);
""")
                vm = AudioMachine()
                vm.run_audio_code(form, form.codes[0])
                stream = vm.values["global.stream"]
                first, old = vm.values["global.first_voice"], vm.values["global.voice"]
                self.assertEqual(vm.audio_maps[7], {stream: "music/theme.ogg"})
                self.assertEqual(vm.audio_maps[9], {first: stream, old: stream})
                self.assertEqual(vm.audio_maps[10], {first: 1, old: 0})
                vm.voices[old].position, vm.voices[old].gain = 4.5, 0.6
                vm.voices[old].pitch, vm.voices[old].paused = 0.8, True
                functions = {"audio_create_stream", "audio_play_sound_on", "audio_sound_pitch",
                             "audio_sound_get_pitch", "audio_is_paused"}
                save, load = snapshot.audio_values([], functions)
                vm.values[snapshot.AUDIO_FORMAT] = 4
                vm.run(save)
                saved = list(vm.state)
                vm.run(load)
                self.assertEqual(vm.streams, {stream: "music/theme.ogg"})
                vm.streams.clear()
                vm.voices.clear()
                vm.audio_maps[7].clear()
                vm.values[snapshot.CURSOR] = 0
                vm.state = saved
                vm.run(load)
                new_stream, = vm.streams
                self.assertEqual(vm.audio_maps[8][stream], new_stream)
                self.assertEqual(vm.streams[new_stream], "music/theme.ogg")
                voice = vm.voices[vm.audio_maps[6][old]]
                self.assertEqual((voice.sound, voice.loop, voice.position, voice.gain, voice.pitch, voice.paused),
                                 (new_stream, False, 4.5, 0.6, 0.8, True))
                self.assertTrue(vm.voices[vm.audio_maps[6][first]].loop)

    def test_tool_pause_resumes_only_its_voices_and_snapshot_keeps_pitch(self):
        vm = AudioMachine()
        form = SimpleNamespace(functions=[SimpleNamespace(name=name) for name in (
            "audio_play_sound", "audio_is_paused", "audio_sound_pitch", "audio_sound_get_pitch",
            "audio_pause_all", "audio_resume_all",
        )])
        first = vm.call("audio_play_sound", [7, 0, True])
        second = vm.call("audio_play_sound", [8, 0, False])
        vm.voices[first].paused = True
        vm.voices[first].pitch = 0.75
        vm.audio_maps[4].update({7: first, 8: second})
        vm.audio_maps[9].update({first: 7, second: 8})
        vm.run(snapshot.pause_audio(form))
        self.assertEqual(vm.audio_maps[11], {second: 1})
        self.assertTrue(vm.voices[second].paused)
        save, load = snapshot.audio_values([7, 8], {ref.name for ref in form.functions})
        vm.values[snapshot.AUDIO_FORMAT] = 4
        vm.run(save)
        vm.run(snapshot.pause_audio(form, resume=True))
        self.assertTrue(vm.voices[first].paused)
        self.assertFalse(vm.voices[second].paused)
        vm.voices[first].paused, vm.voices[first].pitch = False, 1.0
        vm.run(load)
        self.assertEqual(vm.voices[first].pitch, 0.75)
        self.assertTrue(vm.voices[first].paused)
        self.assertFalse(vm.voices[second].paused)

    def test_vm5_nested_ds_calls_require_supported_markers_and_writers(self):
        project, form = read_game(empty_room_form(16))
        for version, native, nested in (
            ((2, 0, 0, 0), ("ds_map_add_map",), False),
            ((2, 0, 0, 0), ("ds_map_add_map", "ds_map_is_map"), True),
            ((2, 0, 0, 0), ("ds_map_replace_map", "ds_map_is_map"), False),
            ((2, 2, 2, 0), ("ds_map_replace_map",), True),
            ((2, 2, 2, 0), ("ds_map_is_map",), False),
        ):
            with self.subTest(version=version, native=native):
                form.version = version
                form.functions = [Reference(name, 0, 0, []) for name in native]
                source = snapshot.frame_code(
                    form, project, snapshot.Controller(5, 0), 0, False,
                    {SELF: [], GLOBAL: []}, [], False, ds_types=(1,),
                )
                bytecode = Assembler(Symbols(form)).compile(source)
                calls = {ref.name for ref, _, _ in bytecode.references}
                self.assertEqual("ds_map_is_map" in calls, nested)
                self.assertEqual("ds_map_add_map" in calls, nested)
                self.assertIn("ds_map_add", calls)

    def test_vm5_rebuilds_colliding_ds_handles_and_rebinds_only_recorded_aliases(self):
        form = SimpleNamespace(version=(1, 0, 0, 1657), bytecode=15,
                               functions=[SimpleNamespace(name=name) for name in ("ds_map_add_list", "ds_map_is_list")])
        project = SimpleNamespace(metadata={"sounds": []})
        types = (1, 2, 5)
        names = {SELF: ["link"], GLOBAL: ["alias", "counter", "grid", "list", "root", "untracked"]}
        code = snapshot.frame_code(form, project, snapshot.Controller(5, 0), 0xDEADBEEF, True,
                                   names, [], False, ds_types=types)
        vm = DSFrameMachine()
        vm.run(snapshot.ds_init(types))
        old = 7
        vm.maps[old] = {"child": old, 3: "text", "number": old}
        vm.lists[old] = ["item", old]
        vm.grids[old] = [[1, "cell"], [2, 3]]
        vm.owned[old, "child"] = "list"
        for kind in ("map", "list", "grid"):
            vm.maps[vm.values[snapshot.ds_registry(kind)]][old] = 1
        vm.maps[vm.values[snapshot.DS_FIELDS]].update(
            root=1, alias=1, list=2, grid=5, untracked=1, **{"100031:link": 1})
        vm.present.update(names[GLOBAL] + ["100031:link"])
        vm.values.update({f"global.{name}": old for name in names[GLOBAL]})
        vm.values["global.untracked"] = 99
        instance = vm.call("instance_create", [12, 34, 8])
        vm.instances[instance]["link"] = old
        vm.values["instance_count"] = 1
        vm.arrays["instance_id", 0] = instance
        for i in range(12):
            vm.arrays["alarm", i] = -1
        vm.pressed = {118}
        vm.run(code)
        path, = (path for path in vm.files if path.endswith(".txt"))
        self.assertEqual(vm.files[path].splitlines()[6], "IWGMVM5-deadbeef")
        vm.pressed = {119}
        for _ in range(2):
            previous = [vm.values[f"global.{field}"] for field in ("root", "list", "grid")]
            vm.run(code)
            self.assertEqual(vm.values["global.__iw_sl_load_result"], 11)
            root, items, grid = [vm.values[f"global.{field}"] for field in ("root", "list", "grid")]
            self.assertEqual(vm.values["global.alias"], root)
            self.assertEqual(vm.instances[instance]["link"], root)
            self.assertEqual(vm.values["global.counter"], old)
            self.assertEqual(vm.values["global.untracked"], 99)
            self.assertEqual(vm.maps[root], {"child": items, 3: "text", "number": old})
            self.assertEqual(vm.lists[items], ["item", old])
            self.assertEqual(vm.grids[grid], [[1, "cell"], [2, 3]])
            self.assertNotIn(previous[0], vm.maps)
            self.assertEqual(set(vm.lists), {items})
            self.assertEqual(set(vm.grids), {grid})

    def test_native_ds_call_hooks_reopen_and_preserve_the_vm_stack(self):
        for version in (14, 15, 16, 17):
            with self.subTest(bytecode=version):
                raw = empty_room_form(version)
                _, original = read_game(raw)
                symbols = Symbols(original)
                position = original.codes[0].address
                snippet = Assembler(symbols).compile("""
global.collection = ds_map_create();
global.copy = global.collection;
global.entries = ds_list_create();
global.matrix = ds_grid_create(2, 3);
ds_map_add_list(global.collection, "entries", global.entries);
ds_grid_destroy(global.matrix);
""")
                native = patcher.relocate_form(original, symbols, {position: snippet})
                result = patcher.patch_data(native, None, CheatConfig())
                game, form = read_game(result)
                body = form.gml(0)
                for kind in ("map", "list", "grid"):
                    self.assertIn(f"ds_map_replace(global.__iw_vm_ds_{kind},", body)
                self.assertIn("ds_map_delete(global.__iw_vm_ds_grid,", body)
                self.assertIn('ds_map_find_value(global.__iw_vm_ds_fields, "collection")', body)
                controller = game.objects[-1]
                draw = next(action.code_id for event in controller.events for action in event.actions
                            if (event.kind, event.subtype) == (8, 75))
                for index in (0, draw):
                    code = form.codes[index]
                    check_stack(self, SimpleNamespace(data=result[code.address:code.address + code.length]), version)

    def test_vm4_scalar_layout_still_loads_with_tracking_enabled(self):
        form = SimpleNamespace(version=(1, 0, 0, 1657), bytecode=15, functions=[])
        project = SimpleNamespace(metadata={"sounds": []})
        controller = snapshot.Controller(5, 0)
        legacy = {SELF: [], GLOBAL: ["caption"]}
        current = {SELF: [], GLOBAL: ["caption", "extra"]}
        vm = DSFrameMachine()
        vm.values["global.caption"] = "old slot"
        vm.pressed = {118}
        vm.run(snapshot.frame_code(form, project, controller, 0xDEADBEEF, True, legacy, [], False))
        path, = (path for path in vm.files if path.endswith(".txt"))
        lines = vm.files[path].splitlines()
        payload = json.loads(lines[8])
        self.assertEqual(payload.pop(3), 0)
        lines[6] = "IWGMVM4-deadbeef"
        lines[8] = json.dumps(payload)
        lines[7] = md5(lines[8].encode()).hexdigest()
        vm.files[path] = "\n".join(lines) + "\n"
        vm.run(snapshot.ds_init((1,)))
        vm.values["global.caption"] = "current"
        vm.pressed = {119}
        vm.run(snapshot.frame_code(form, project, controller, 0xDEADBEEF, True, current, [], False,
                                   ds_types=(1,), legacy_names=legacy))
        self.assertEqual(vm.values["global.__iw_sl_load_result"], 11)
        self.assertEqual(vm.values["global.caption"], "old slot")

    def test_variable_collection_excludes_assets_and_marks_actual_write_owner(self):
        game, form = read_game(empty_room_form(15))
        symbols = Symbols(form)
        body = Assembler(symbols).compile("""
chapter = 1;
self.from_parent = 1;
other.from_helper = 2;
with (17) from_room = 3;
global.owned = ds_map_create();
global.alias = global.owned;
global.alias = 7;
exit;
""")
        game.rooms[0].name = "chapter"
        refs = {offset: ref for ref, offset, _ in body.references}
        form.references = refs
        form.codes = [Code(0, "event", 0, 0, len(body.data), instructions=tuple(
            instructions(body.data, 0, len(body.data), 15)))]
        names, hooks, assets = snapshot.snapshot_variables(form, game, True, (1,))
        self.assertEqual(assets & {"chapter"}, {"chapter"})
        self.assertEqual(names[SELF], ["from_helper", "from_parent", "from_room"])
        self.assertEqual(names[GLOBAL], ["alias", "owned"])
        self.assertIn('string(other.id) + ":" + "from_helper"', "\n".join(hooks.values()))
        self.assertIn('string(id) + ":" + "from_room"', "\n".join(hooks.values()))
        self.assertIn('ds_map_delete(global.__iw_vm_ds_fields, "alias")', "\n".join(hooks.values()))
        save, _ = snapshot.static_values(names[SELF], SELF, False, False, True)
        self.assertIn('variable_instance_exists(id, "from_helper")', save)
        self.assertNotIn("chapter", save)

    def test_practice_room_start_runs_only_for_new_player(self):
        class RoomStartMachine(DSFrameMachine):
            def call(self, name, args):
                if name == "event_perform":
                    self.calls.append((name, args))
                    self.room_start_instance = self._with_key
                    return 0
                return super().call(name, args)

        for bytecode, create in ((14, "instance_create"), (17, "instance_create_depth")):
            _, form = read_game(empty_room_form(bytecode))
            for generate in (gms_practice_arrival, gms_practice_step):
                args = (None, (), False) if generate is gms_practice_step else ()
                for has_event in (False, True):
                    with self.subTest(bytecode=bytecode, generator=generate.__name__, has_event=has_event):
                        source = generate([8], create, *args, player_room_start=has_event)
                        compiled = Assembler(Symbols(form)).compile(source)
                        check_stack(self, compiled, bytecode)
                        self.assertEqual("event_perform(7, 4)" in source, has_event)
                        for already_present in (False, True):
                            vm = RoomStartMachine()
                            vm.run(init_state(CheatConfig()))
                            vm.values["global.__iw_warp_room"] = 10
                            if already_present:
                                vm.call(create, [23, 45, 8])
                                vm.values["global.__iw_p_alive"] = 1
                            vm.run(source)
                            if generate is gms_practice_step:
                                vm.values["global.__iw_p_alive"] = 1
                            vm.values["global.__iw_warp_room"] = 10
                            vm.run(source)
                            events = [args for name, args in vm.calls if name == "event_perform"]
                            self.assertEqual(events, [[7, 4]] if has_event and not already_present else [])
                            if events:
                                instance = vm.instances[vm.room_start_instance]
                                self.assertEqual(instance.get("object_index", vm.room_start_instance), 8)
                        if generate is gms_practice_step and has_event:
                            # Player spawned mid-Room Start (e.g. by objPlayerStart) when not alive in previous room
                            vm = RoomStartMachine()
                            vm.run(init_state(CheatConfig()))
                            vm.call(create, [23, 45, 8])
                            vm.values["global.__iw_p_alive"] = 0
                            vm.values["global.__iw_warp_room"] = 10
                            vm.run(source)
                            events = [args for name, args in vm.calls if name == "event_perform"]
                            self.assertEqual(events, [[7, 4]])

    def test_practice_arrival_syncs_checkpoint_before_empty_file_restart(self):
        vm = DSFrameMachine()
        vm.run(init_state(CheatConfig()))
        vm.values.update({"global.__iw_warp_room": 10, "global.__iw_save_room": 10, "event_type": 0,
                          "global.__iw_restore": 1, "global.__iw_save_x": 23, "global.__iw_save_y": 45,
                          "global.__iw_save_grav": -1, "global.saveData": 7})
        vm.maps[7] = {}
        schema = ("ds_map_replace", {"saveData": {"room_id": '"room"', "x": '"x"', "y": '"y"',
                                                 "grav": '"grav"', "image_xscale": '"scale"'}})
        vm.run(gms_practice_arrival([8], "instance_create"))
        self.assertEqual(vm.maps[7], {})
        self.assertTrue(vm.call("instance_exists", [8]))
        vm.run(gms_practice_step([8], "instance_create", schema, (), False))
        self.assertEqual(vm.maps[7], {"room": 10, "x": 23, "y": 45, "grav": -1, "scale": 0})
        self.assertEqual(vm.values["global.__iw_warp_room"], -1)
        path_guard = patcher.practice_file_path_guard("read_path")
        vm.values["read_path"] = "absent"
        self.assertTrue(vm.run(path_guard))
        guard = patcher.practice_file_guard("read_handle")
        for contents in (None, "", "native checkpoint"):
            vm.values["global.__iw_warp_room"] = -1
            if contents is None:
                vm.values["read_handle"] = -1
            else:
                vm.files["progress"] = contents
                vm.values["read_handle"] = vm.call("file_text_open_read", ["progress"])
            self.assertEqual(vm.run(guard), not contents)
            self.assertEqual(vm.values["global.__iw_warp_room"], 10 if not contents else -1)
            if not contents:
                self.assertEqual(vm.values["global.__iw_save_x"], 23)
                self.assertNotIn(vm.values["read_handle"], vm.handles)
        vm.values.update({"global.__iw_warp_room": -1, "global.__iw_practice_room": -1, "read_handle": -1})
        self.assertFalse(vm.run(guard))

    def test_gms_speed_keeps_room_base_through_native_overwrites_and_restores_it(self):
        for gms2 in (False, True):
            with self.subTest(gms2=gms2):
                vm = Machine(zero_uninit=True)
                vm.run(init_state(CheatConfig()))
                vm.values["room_speed"] = 50
                frame = gms_speed_sync(gms2)
                step = hotkeys(gms2, gm8=False)
                vm.pressed = {116}
                vm.run(step)
                self.assertEqual(vm.values["room_speed"], 25)
                vm.values["room_speed"] = 42
                vm.run(frame)
                self.assertEqual(vm.values["room_speed"], 25)
                vm.values["room"] = 11
                if not gms2:
                    vm.values["room_speed"] = 80
                vm.run(gms_speed_room_entry(gms2))
                self.assertEqual(vm.values["room_speed"], 50 if gms2 else 80)
                vm.values["room_speed"] = 80
                vm.run(frame)
                self.assertEqual(vm.values["room_speed"], 40)
                vm.pressed, vm.held = {117}, {16}
                vm.run(step)
                self.assertEqual(vm.values["room_speed"], 80)
                vm.values["room_speed"] = 63
                vm.run(frame)
                self.assertEqual(vm.values["global.__iw_base_speed"], 63)

    def test_slot_layout_is_validated_before_replacing_instances(self):
        form = SimpleNamespace(version=(1, 0, 0, 1657), bytecode=14, functions=[])
        project = SimpleNamespace(metadata={"sounds": []})
        code = snapshot.frame_code(form, project, snapshot.Controller(5, 0), 0xDEADBEEF, True,
                                   {SELF: [], GLOBAL: ["custom"]}, [], False)
        vm = FrameMachine()
        vm.pressed = {118}
        vm.run(code)
        path, = (item for item in vm.files if item.endswith(".txt"))
        lines = vm.files[path].splitlines()
        payload = json.loads(lines[8])
        for invalid in (payload[:-1], payload[:8] + [9000] + payload[9:],
                        payload[:5] + ["not a world field"] + payload[6:]):
            with self.subTest(invalid=invalid[:8]):
                lines[8] = json.dumps(invalid)
                lines[7] = md5(lines[8].encode()).hexdigest()
                vm.files[path] = "\n".join(lines) + "\n"
                vm.pressed = {119}
                vm.values["score"] = 71
                vm.run(code)
                self.assertEqual(vm.values["global.__iw_sl_load_result"], 4)
                self.assertEqual(vm.values["global.__iw_restoring"], 0)
                self.assertEqual(vm.values["score"], 71)
                self.assertIsNone(vm.pending_room)

    def test_audio_gain_snapshot_accepts_existing_slots(self):
        form = SimpleNamespace(version=(1, 0, 0, 1657), bytecode=15)
        project = SimpleNamespace(metadata={"sounds": [7]})
        controller = snapshot.Controller(5, 0)
        form.functions = [SimpleNamespace(name=name) for name in (
            "audio_is_playing", "audio_sound_get_track_position", "audio_sound_get_gain", "audio_sound_gain",
        )]
        code = snapshot.frame_code(form, project, controller, 0xDEADBEEF, True, {SELF: [], GLOBAL: []}, [], False)
        for version in (1, 2, 3, 4):
            with self.subTest(version=version):
                vm = AudioMachine()
                handle = vm.call("audio_play_sound", [7, 0, True])
                voice = vm.voices[handle]
                voice.position = 2.5
                voice.gain = 0.6
                vm.audio_maps[4][7] = handle
                vm.pressed = {118}
                vm.run(code)
                path, = (path for path in vm.files if path.endswith(".txt"))
                lines = vm.files[path].splitlines()
                self.assertEqual(lines[6], "IWGMVM5-deadbeef")
                payload = json.loads(lines[8])
                self.assertEqual(payload.pop(3), 0)
                self.assertEqual(payload[-5:], [True, handle, True, 2.5, 0.6])
                if version < 3:
                    payload = payload[:-5] + ([True, 2.5] if version == 1 else [True, 2.5, 0.6])
                lines[6] = f"IWGMVM{version}-deadbeef"
                lines[8] = json.dumps(payload)
                lines[7] = md5(lines[8].encode()).hexdigest()
                vm.files[path] = "\n".join(lines) + "\n"
                voice.position, voice.gain = 9, 1
                vm.pressed = {119}
                vm.run(code)
                self.assertEqual(vm.values["global.__iw_sl_load_result"], 11)
                self.assertEqual(voice.position, 2.5)
                self.assertEqual(voice.gain, 1 if version == 1 else 0.6)

    def test_audio_play_hooks_preserve_typed_stacks_and_redirect_repeated_loads(self):
        for version in (14, 15, 16, 17):
            with self.subTest(bytecode=version):
                form = self.patch_audio_event(version, """
global.held_audio = audio_play_sound(7, 10, false);
audio_play_sound_at(8, 11, 22, 33, 44, 55, 66, true, 90);
""")
                vm = AudioMachine()
                vm.run_audio_code(form, form.codes[0])
                handle = vm.values["global.held_audio"]
                self.assertEqual(vm.calls[:2], [("audio_play_sound", [7, 10, 0]),
                                                ("audio_play_sound_at", [8, 11, 22, 33, 44, 55, 66, 1, 90])])
                self.assertEqual(vm.audio_maps[4], {7: handle, 8: handle + 1})
                self.assertEqual(vm.audio_maps[5], {7: 0, 8: 1})
                vm.voices[handle].position, vm.voices[handle].gain = 17.5, 0.4
                vm.voices[handle + 1].position = 30
                save, load = snapshot.audio_values([7, 8], {"audio_play_sound", "audio_play_sound_at"})
                vm.run(save)
                self.assertEqual(vm.state, [True, handle, 0, 17.5, 0.4, True, handle + 1, 1, 30, 1])
                cold = AudioMachine()
                cold.next_handle = 100200
                cold.state = vm.state[:]
                cold.values["global.held_audio"] = handle
                for previous in (handle, 100200):
                    cold.values[snapshot.CURSOR] = 0
                    cold.voices.clear()
                    cold.run(load)
                    fresh = cold.audio_maps[4][7]
                    self.assertEqual(cold.audio_maps[6][previous], fresh)
                    self.assertEqual(cold.audio_maps[6][handle], fresh)
                    self.assertEqual((cold.voices[fresh].position, cold.voices[fresh].gain,
                                      cold.voices[fresh].loop), (17.5, 0.4, False))
                    other = cold.voices[cold.audio_maps[4][8]]
                    self.assertEqual((other.position, other.loop), (30, True))
                controls = self.patch_audio_event(version, """
audio_sound_set_track_position(global.held_audio, 50);
audio_stop_sound(global.held_audio);
""")
                cold.run_audio_code(controls, controls.codes[0])
                self.assertEqual(cold.calls[-2:], [("audio_sound_set_track_position", [fresh, 50]),
                                                   ("audio_stop_sound", [fresh])])
                self.assertNotIn(fresh, cold.voices)
                cold.controller_ready = False
                cold.run_audio_code(controls, controls.codes[0])
                self.assertEqual(cold.calls[-1], ("audio_stop_sound", [handle]))
                self.assertEqual(cold.values["global.held_audio"], handle)

    def patch_audio_event(self, version, source):
        _, form = read_game(empty_room_form(version))
        symbols = Symbols(form)
        native = Assembler(symbols).compile(source)
        original = patcher.relocate_form(form, symbols, {form.codes[0].address: native})
        project, form = read_game(original)
        project.objects[0].events.clear()  # Treat this CODE as a standalone game script.
        project.metadata["sounds"] = {7: "track", 8: "spatial"}
        _, result = read_game(patcher.patch_data(original, None, CheatConfig(pause_key=0), parsed=(project, form)))
        for code in (result.codes[0], *[c for c in result.codes if c.name.endswith("_Draw_75")]):
            check_stack(self, SimpleNamespace(data=result.data[code.address:code.address + code.length]), version)
        self.assertIn("audio_", result.gml(0))
        return result

    def test_audio_snapshot_reads_paused_track_and_shift_f8_resumes_it(self):
        form = SimpleNamespace(version=(1, 0, 0, 1804), bytecode=16)
        form.functions = [SimpleNamespace(name=name) for name in
                          ("audio_play_sound", "audio_pause_all", "audio_resume_all")]
        project = SimpleNamespace(metadata={"sounds": [7]})
        code = snapshot.frame_code(form, project, snapshot.Controller(5, 0), 42, False,
                                   {SELF: [], GLOBAL: []}, [], False, pause_key=80)
        vm = AudioMachine()
        handle = vm.call("audio_play_sound", [7, 0, False])
        vm.audio_maps[4][7] = handle
        voice = vm.voices[handle]
        voice.position = 13
        vm.values["__iw_pause_toggle"] = 1
        vm.run(code)
        self.assertTrue(voice.paused)
        vm.pressed = {118}
        vm.run(snapshot.pause_prepare(False))
        vm.run(code)
        self.assertTrue(voice.paused)
        voice.position = 32
        vm.pressed = {119}
        vm.held = {16}
        vm.run(snapshot.pause_prepare(False))
        vm.run(code)
        self.assertFalse(voice.paused)
        self.assertFalse(vm.values["global.__iw_paused"])
        self.assertTrue(vm.values["global.__iw_vm_fresh"])
        self.assertEqual(voice.position, 13)

    def test_early_vm_compiles_audio_handle_guards_with_write_map(self):
        _, form = read_game(empty_room_form(14))
        symbols = Symbols(form)
        native = Assembler(symbols).compile("""
global.currentMusic = 4;
global.currentMusicID = 7;
global.currentGain = 0;
global.musicFading = 0;
audio_sound_get_gain(4);
audio_is_playing(7);
audio_sound_get_track_position(7);
audio_resume_sound(7);
""")
        original = patcher.relocate_form(form, symbols, {form.codes[0].address: native})
        project, form = read_game(original)
        project.metadata["sounds"] = {7: "soundTrack"}
        patched_project, patched_form = read_game(
            patcher.patch_data(original, None, CheatConfig(), parsed=(project, form))
        )
        controller = patched_project.objects[-1]
        draw_end = next(e for e in controller.events if (e.kind, e.subtype) == (8, 75))
        body = patched_form.gml(draw_end.actions[0].code_id)
        step = next(e for e in controller.events if (e.kind, e.subtype) == (3, 0))
        step_body = patched_form.gml(step.actions[0].code_id)
        self.assertIn(snapshot.presence(GLOBAL, "currentGain"), step_body)
        self.assertIn("audio_sound_get_gain(global.currentMusic)", step_body)
        self.assertIn("global.currentGain = global.__iw_tmp_vm_gain;", step_body)
        self.assertIn(snapshot.presence(GLOBAL, "currentMusic"), body)
        self.assertIn(snapshot.presence(GLOBAL, "currentMusicID"), body)
        audio_lines = [line.strip() for line in body.splitlines() if "vm_audio" in line]
        self.assertIn("global.currentMusic = global.__iw_tmp_vm_audio;", audio_lines)
        self.assertIn("audio_resume_sound(global.__iw_tmp_vm_audio);", audio_lines)

    def test_native_save_defaults_follow_guarded_scalar_and_array_reads(self):
        sources = [
            """if (instance_exists(8)) { global.actorScale = 2; }
            global.written = 7;
            if (room == 1) { global.both = 1; } else { global.both = 2; }
            file_text_write_real(1, global.actorScale + global.written + global.both
                                 + global.initialized + global.arrayValue + global.roomValue + global.worldValue);
            if (argument0) { global.lateArray[0] = 7; }
            global.wholeArray = array_create(2);
            global.onlyWritten[0] = 1;
            while (i <= 511) {
                file_text_write_real(1, global.lateArray[i] + global.wholeArray[0] + global.bootArray[global.indexArray[i]]);
                i += 1;
            }""",
            """checkpoint = global.checkpoint + global.saveGravity + global.savenum;
            checkpoint += global.loadArray[0] + global.roomArray[0] + global.worldArray[0] + global.startArray[0];""",
            "global.arrayValue[2] = 7;",
            "global.startArray[0] = 1; prepareState();",
            "global.initialized = 3; global.bootArray[0] = 1;",
            "global.roomValue = 2; global.roomArray[0] = 1;",
            "global.worldValue = 5; global.worldArray[0] = 1;",
            "while (i < 9999) { checkpoint += global.largeArray[i]; i += 1; }",
        ]
        scripts = [Script(0, "saveGame", sources[0], 0), Script(1, "load_game", sources[1], 1),
                   Script(4, "prepareState", sources[4], 4), Script(7, "load_game2", sources[7], 7)]
        world = SimpleNamespace(index=1, events=[
            Event(7, 2, [Action(sources[3], code_id=3)]),
            Event(0, 0, [Action(sources[6], code_id=6)]),
        ])
        room = SimpleNamespace(index=0, creation_code_id=5, instances=[])
        project = SimpleNamespace(scripts=scripts, objects=[world], rooms=[room], metadata={"room_order": [0]})
        matches = SimpleNamespace(save_scripts=[scripts[0]], world_objects=[world])
        for bytecode in (14, 17):
            with self.subTest(bytecode=bytecode):
                form = SimpleNamespace(bytecode=bytecode, variables=[], functions=[], strings=[],
                                       variable_counts=(), chunks={})
                symbols = Symbols(form)
                bodies = []
                form.codes = []
                for index, source in enumerate(sources):
                    snippet = Assembler(symbols).compile(source)
                    refs = {pos: ref for ref, pos, _ in snippet.references}
                    code = Code(index, "", 0, 0, len(snippet.data),
                                instructions=tuple(instructions(snippet.data, 0, len(snippet.data), bytecode)))
                    form.codes.append(code)
                    bodies.append(decompile(code, refs, symbols.extra_strings))
                form.variables = symbols.variables
                form.gml = bodies.__getitem__
                early = bytecode == 14
                defaults = patcher.native_save_defaults(form, project, matches, early)
                expected = {"actorScale": 1, "checkpoint": 0, "saveGravity": 1, "savenum": 1}
                for name, value in expected.items():
                    self.assertIn(f'if (!variable_global_exists("{name}")) {{ global.{name} = {value};', defaults)
                    self.assertEqual(snapshot.mark(GLOBAL, name) in defaults, early)
                sizes = {"indexArray": 512, "lateArray": 512, "loadArray": 256, "largeArray": 2048}
                for name, size in sizes.items():
                    self.assertIn(f'if (!variable_global_exists("{name}")) {{\n    iw_native_i = {size - 1};', defaults)
                    self.assertEqual(snapshot.mark(GLOBAL, name) in defaults, early)
                self.assertEqual(defaults.count("variable_global_exists"), len(expected) + len(sizes))
                Assembler(symbols).compile(defaults)
                if not early:
                    machine = Machine()
                    machine.values["global.actorScale"] = -1
                    machine.arrays["global.loadArray", 0] = 7
                    machine.run(defaults)
                    self.assertEqual(machine.values["global.actorScale"], -1)
                    self.assertEqual(machine.values["global.checkpoint"], 0)
                    for name, size in sizes.items():
                        cells = [(index, value) for (array, index), value in machine.arrays.items()
                                 if array == "global." + name]
                        self.assertEqual(cells, [(0, 7)] if name == "loadArray" else
                                         [(index, 0) for index in range(size - 1, -1, -1)])

    def test_relocates_resource_pointers_when_object_table_grows(self):
        for bytecode in (15, 17):
            with self.subTest(bytecode=bytecode):
                original, fields = texture_room_form(bytecode)
                _, before = read_game(original)
                result = patcher.patch_data(original, None, CheatConfig())
                project, after = read_game(result)
                self.assertEqual(project.objects[-1].name, snapshot.NAME)
                assert_resource_relocation(before, after)
                self.assertGreater(after.chunks[b"ROOM"][0], before.chunks[b"ROOM"][0])
                self.assertGreater(after.chunks[b"TPAG"][0], before.chunks[b"TPAG"][0])
                self.assertNotEqual(after.chunks[b"AUDO"][0], before.chunks[b"AUDO"][0])
                self.assertEqual(after.textures[0][0] % 128, 0)
                self.assertEqual(result[after.textures[0][0]:after.textures[0][1]], b"texture\0")
                for (tag, offset), (target, record) in fields.items():
                    with self.subTest(tag=tag, offset=offset, target=target):
                        old_field = before.chunks[tag][0] + offset
                        old_pointer = before.chunks[target][0] + record
                        self.assertEqual(before.pointers[old_field], old_pointer)
                        new_field = after.chunks[tag][0] + offset
                        if tag == b"OBJT" and offset >= 8:
                            new_field += 4
                        if target == b"OBJT":
                            expected = after.chunks[target][0] + record + 4
                        elif target == b"STRG":
                            expected = next(iter(after.string_pointers)) - (4 if tag == b"STRG" else 0)
                        elif target == b"CODE":
                            expected = after.codes[0].header
                        elif target == b"TXTR" and record > 8:
                            expected = after.textures[0][0]
                        else:
                            expected = after.chunks[target][0] + record
                        self.assertEqual(after.pointers[new_field], expected)
                        self.assertEqual(struct.unpack_from("<I", result, new_field)[0], expected)

    def test_reopens_with_controller_and_cold_slot_for_both_engines(self):
        for version in (14, 15, 16, 17):
            with self.subTest(bytecode=version):
                original = empty_room_form(version)
                result = patcher.patch_data(original, None, CheatConfig(start_slot=50))
                project, form = read_game(result)
                self.assertEqual(project.metadata["room_order"], [0])
                self.assertEqual(project.objects[1].name, snapshot.NAME)
                old_events = {(ev.kind, ev.subtype) for ev in project.objects[0].events}
                self.assertTrue({(0, 0), (1, 0), (7, 4)} <= old_events)
                if version >= 16:
                    self.assertIn((12, 0), old_events)
                for ev in project.objects[0].events:
                    guarded = form.gml(ev.actions[0].code_id)
                    self.assertIn("global.__iw_restoring", guarded)
                    self.assertLess(guarded.index("exit;"), guarded.index("instance_create"))
                self.assertTrue(project.objects[1].persistent)
                events = {(ev.kind, ev.subtype): ev.actions[0].code_id for ev in project.objects[1].events}
                self.assertEqual(set(events), {(0, 0), (3, 0), (3, 1), (8, 64), (8, 74), (8, 75)})
                self.assertTrue(project.rooms[0].creation_code)
                if version >= 15:
                    first_header = min(code.header for code in form.codes)
                    for code in form.codes:
                        self.assertLessEqual(code.address + code.length, first_header)
                step = form.gml(events[3, 0])
                self.assertIn("global.__iw_sl_slot = 50;", step)
                self.assertIn("global.__iw_cmd_load = 1;", step)
                frame = form.codes[events[8, 75]]
                calls = [form.references[i.address].name for i in frame.instructions if i.opcode == 0xD9]
                for name in ("random_get_seed", "random_set_seed", "randomize", "room_goto",
                             "ds_list_write", "ds_list_read", "md5_string_utf8"):
                    self.assertIn(name, calls)
                seeds = [i for i, name in enumerate(calls) if name == "random_set_seed"]
                self.assertLess(calls.index("random"), seeds[0])
                self.assertLess(seeds[0], calls.index("instance_destroy"))
                self.assertLess(calls.index("instance_destroy"), seeds[-1])
                if version <= 15:
                    self.assertNotIn("variable_instance_get_names", calls)
                    self.assertIn("instance_create", calls)
                else:
                    self.assertIn("instance_create_depth", calls)
                    self.assertIn("camera_set_view_pos", calls)

    def test_restart_guard_is_inline_and_one_shot_for_all_vms(self):
        marker = "iw_sl\\restarted.tmp"

        class RestartMachine(Machine):
            def call(self, name, args):
                if name == "directory_exists":
                    return self.directory
                if name == "directory_create":
                    self.directory = True
                    return 0
                if name == "file_text_open_write":
                    if args[0] == marker:
                        assert self.directory
                    return super().call(name, args)
                if name == "game_restart":
                    self.marked = marker in self.files
                    return 0
                return super().call(name, args)

        for version in (14, 15, 17):
            _, form = read_game(empty_room_form(version))
            symbols = Symbols(form)
            native = Assembler(symbols).compile("""
if (global.take_branch) global.native_flag = 1;
game_restart();
exit;
""")
            original = patcher.relocate_form(form, symbols, {form.codes[0].address: native})
            for config in (CheatConfig(start_room=0), CheatConfig(start_slot=4), CheatConfig()):
                with self.subTest(version=version, config=config):
                    project, patched = read_game(patcher.patch_data(original, None, config))
                    controller = project.objects[-1]
                    body = patched.gml(0)
                    enabled = config.start_room is not None or config.start_slot is not None
                    self.assertEqual("restarted.tmp" in body, enabled)
                    if not enabled:
                        continue
                    restart, = next(ref for ref in patched.functions if ref.name == "game_restart").occurrences
                    stop = body.index("game_restart();") + len("game_restart();")
                    for started in (0, 1):
                        vm = RestartMachine()
                        vm.directory = False
                        vm.instances[controller.index] = {}
                        vm.values.update({"global.take_branch": 0, "global.__iw_start_done": started,
                                          "global.__iw_paused": 0, "global.__iw_restoring": 0})
                        vm.run(body[:stop])
                        self.assertEqual(vm.marked, bool(started))
                        self.assertEqual(vm.directory, bool(started))
                        self.assertEqual(vm.handles, {})
                    for name in ("file_text_open_write", "file_text_close"):
                        ref = next(ref for ref in patched.functions if ref.name == name)
                        self.assertTrue(any(pos < restart for pos in ref.occurrences))
                        self.assertTrue(any(pos > restart for pos in ref.occurrences))
                        self.assertTrue(all(patched.references[pos] is ref for pos in ref.occurrences))
                    step = next(e for e in controller.events if (e.kind, e.subtype) == (3, 0))
                    step_body = patched.gml(step.actions[0].code_id)
                    self.assertIn("file_delete", step_body)
                    self.assertNotIn("temp.dat", step_body)
                    self.assertLess(step_body.index("restarted.tmp"), step_body.index(
                        "room_goto(0)" if config.start_room is not None else "global.__iw_sl_slot = 4;"))

        for active_marker in (False, True):
            vm = Machine()
            config = CheatConfig(start_room=12)
            vm.run(init_state(config))
            vm.files["temp.dat"] = ""
            if active_marker:
                vm.files[marker] = ""
            for _ in range(3):
                vm.run(gm8_boot_warp(config, gm8=False))
            self.assertEqual(vm.values["room"], 10 if active_marker else 12)
            self.assertNotIn(marker, vm.files)

    def test_startup_audio_warp_guard_compiles_for_each_gms_vm(self):
        startup = StartupAudio(alarms=((1, (0, 5)),))
        for version in (14, 15, 17):
            with self.subTest(version=version):
                with patch.object(patcher, "startup_audio", return_value=startup):
                    data = patcher.patch_data(empty_room_form(version), None, CheatConfig(start_room=0))
                project, form = read_game(data)
                controller = project.objects[-1]
                step = next(event for event in controller.events if (event.kind, event.subtype) == (3, 0))
                code = form.gml(step.actions[0].code_id)
                self.assertIn("alarm[0]", code)
                self.assertIn("alarm[5]", code)
                self.assertIn("__iw_tmp_boot_audio_busy", code)
                self.assertIn("__iw_tmp_audio_busy", code)
                self.assertIn("room_goto(0)", code)

    def test_unset_scalar_ragged_arrays_and_instance_references_round_trip(self):
        for modern, array, wanted in (
            (False, [[1, 100030], [2.25, "弹幕"]], [[1, 100144], [2.25, "弹幕"]]),
            (True, [1, [100030, "弹幕"], [], [2.25]], [1, [100144, "弹幕"], [], [2.25]]),
        ):
            with self.subTest(modern=modern):
                vector = [3, 100030] if modern else [[3, 100030]]
                new_vector = [3, 100144] if modern else [[3, 100144]]
                values = {"global.caption": "弹幕\\n波次 2", "global.grid": array,
                          "global.vector": vector, "target": 100030}
                vm = ValuesMachine(values, modern=modern)
                save, load = snapshot.static_values(("caption", "grid", "missing", "vector"), GLOBAL, not modern, modern, modern)
                own_save, own_load = snapshot.static_values(("target",), SELF, True, modern, modern)
                vm.run(save + own_save)
                for key in values:
                    del vm.values[key]
                vm.run(load + own_load)
                self.assertEqual(vm.values["global.caption"], values["global.caption"])
                self.assertEqual(vm.values["global.grid"], wanted)
                self.assertEqual(vm.values["global.vector"], new_vector)
                self.assertEqual(vm.values["target"], 100144)
                self.assertNotIn("global.missing", vm.values)
                self.assertEqual(vm.values[snapshot.CURSOR], len(vm.state))

    def test_legacy_empty_array_restores_or_preserves_the_array(self):
        for has_array_create, current, expected in (
            (True, 7, []), (True, [[3]], []), (False, [], []), (False, [[3]], [[3]]), (False, None, 0),
        ):
            with self.subTest(has_array_create=has_array_create, current=current):
                vm = ValuesMachine({"global.vector": [], "global.caption": "next"}, modern=False)
                save, load = snapshot.static_values(("vector", "caption"), GLOBAL, not has_array_create,
                                                    False, True, has_array_create=has_array_create)
                vm.run(save)
                if current is None:
                    del vm.values["global.vector"]
                    vm.present.remove("vector")
                else:
                    vm.values["global.vector"] = current
                vm.values["global.caption"] = ""
                vm.run(load)
                self.assertEqual(vm.values["global.vector"], expected)
                self.assertEqual(vm.values["global.caption"], "next")
                self.assertEqual(vm.values[snapshot.CURSOR], len(vm.state))
                self.assertEqual("array_create(" in load, has_array_create)

    def test_boolean_fields_survive_bc15_snapshot_without_changing_bc14_builtins(self):
        save, load = snapshot.static_values(("target",), SELF, True, False, True)
        vm = ValuesMachine({"target": False}, modern=False)
        vm.run(save)
        del vm.values["target"]
        vm.run(load)
        self.assertIs(vm.values["target"], False)
        bc14_save, _ = snapshot.static_values(("target",), SELF, True, False, False)
        self.assertNotIn("is_bool(", bc14_save)
        self.assertNotIn("is_int32(", bc14_save)

    def test_snapshot_only_uses_is_bool_on_runners_with_support(self):
        project = SimpleNamespace(metadata={"sounds": {}})
        controller = snapshot.Controller(5, 0)
        for version, bytecode, functions, has_bool in (
            ((1, 4, 0, 0), 16, [], False),
            ((1, 4, 0, 0), 16, [SimpleNamespace(name="is_bool")], True),
            ((2, 3, 0, 0), 17, [], True),
        ):
            with self.subTest(version=version, has_bool=has_bool):
                form = SimpleNamespace(version=version, bytecode=bytecode, functions=functions)
                code = snapshot.frame_code(form, project, controller, 0, False,
                                           {SELF: ["target"], GLOBAL: ["value"]}, [], False)
                self.assertEqual("is_bool(" in code, has_bool)
                for predicate in ("is_real", "is_int32", "is_int64"):
                    self.assertIn(f"{predicate}(iw_vm_raw)", code)
                    self.assertIn(f"{predicate}(iw_vm_cell)", code)

    def test_slot_payload_round_trip_cross_room_and_fresh_seed(self):
        form = SimpleNamespace(version=(1, 0, 0, 1657), bytecode=14, functions=[])
        project = SimpleNamespace(metadata={"sounds": {}})
        controller = snapshot.Controller(5, 0)
        code = snapshot.frame_code(form, project, controller, 0xDEADBEEF, True,
                                   {SELF: [], GLOBAL: []}, [], False)
        vm = FrameMachine()
        vm.rng.random()  # The original stream has already advanced.
        expected_seed = math.floor(vm.rng.random() * 2147483647) + 1
        vm.rng = random.Random(vm.seed)
        vm.rng.random()
        vm.pressed.add(118)
        vm.run(code)
        path, = (path for path in vm.files if path.endswith(".txt"))
        self.assertEqual(path.replace(chr(92), "/"), "iw_sl/s50.txt")
        self.assertIn("IWGMVM5-deadbeef", vm.files[path])
        self.assertEqual(json.loads(vm.files[path].splitlines()[-1])[1], expected_seed)
        self.assertEqual(vm.seed, expected_seed)
        continued = [vm.rng.random() for _ in range(6)]

        vm.pressed = {119}
        vm.values.update(room=11, score=999)
        vm.seed = 10
        self.assertTrue(vm.run(code))
        self.assertEqual(vm.pending_room, 10)
        self.assertEqual(vm.values["global.__iw_restoring"], 1)
        vm.pressed.clear()
        vm.values["room"] = vm.pending_room
        vm.window_size = (640, 480)
        vm.run(code)
        self.assertEqual(vm.window_size, (960, 720))
        self.assertEqual(vm.values["score"], 8)
        self.assertEqual(vm.values["global.__iw_sl_load_result"], 11)
        self.assertEqual(vm.seed, expected_seed)
        self.assertEqual([vm.rng.random() for _ in range(6)], continued)

        vm.pressed = {119}
        vm.held.add(16)
        vm.run(code)
        vm.pressed.clear()
        vm.held.clear()
        self.assertEqual(vm.values["score"], 8)
        fresh_seed = 1 + expected_seed % 2147483647
        self.assertEqual(vm.seed, fresh_seed)
        self.assertEqual([call for call in vm.calls if call[0] == "window_set_size"],
                         [("window_set_size", [960, 720])])
        self.assertNotEqual([vm.rng.random() for _ in range(6)], continued)

        original = vm.files[path]
        vm.files[path] = original.replace(str(expected_seed), str(expected_seed - 1))
        vm.values["global.__iw_cmd_load"] = 1
        vm.run(code)
        self.assertEqual(vm.values["global.__iw_sl_load_result"], 4)

        vm.files[path] = original.replace("deadbeef", "bad00000")
        vm.values["global.__iw_cmd_load"] = 1
        vm.run(code)
        self.assertEqual(vm.values["global.__iw_sl_load_result"], 5)
        self.assertEqual(vm.seed, fresh_seed)

    def test_paused_save_thaws_before_capture_and_load_releases_pause(self):
        form = SimpleNamespace(version=(1, 0, 0, 1657), bytecode=14, functions=[
            SimpleNamespace(name=name) for name in ("audio_pause_all", "audio_resume_all")])
        code = snapshot.frame_code(form, SimpleNamespace(metadata={"sounds": {}}),
                                   snapshot.Controller(5, 0), 0, True,
                                   {SELF: [], GLOBAL: []}, [], False)
        prepare = snapshot.pause_prepare(False)
        vm = FrameMachine()
        actor, inactive = 100120, 100121
        values = {name: 0 for name in snapshot.INSTANCE_FIELDS + snapshot.PATH_FIELDS if name not in vm.values}
        vm.values.update(values, instance_count=1, object_index=3, depth=0, __iw_pause_toggle=1)
        vm.instances[actor] = {}
        vm.frozen.add(inactive)
        vm.arrays["instance_id", 0] = actor
        for i in range(12):
            vm.arrays["alarm", i] = -1

        vm.run(code)
        self.assertEqual(vm.values["global.__iw_paused"], 1)
        self.assertEqual(vm.pause_ids, [actor])
        self.assertEqual(vm.frozen, {actor, inactive})

        vm.pressed = {118}
        vm.run(prepare)
        self.assertEqual(vm.activated, {actor})
        # Activated actors support `with` before the runner refreshes the
        # built-in instance list on the next frame.
        vm.instances[actor] = {}
        vm.frozen.remove(actor)
        vm.activated.clear()
        vm.run(code)
        path, = (path for path in vm.files if path.endswith(".txt"))
        self.assertEqual(json.loads(vm.files[path].splitlines()[-1])[2:5], [1, actor, 3])
        self.assertEqual(vm.files[path[:-3] + "png"], "live frame")
        self.assertNotIn("sprite_save(", code)
        self.assertEqual(vm.values["global.__iw_paused"], 1)
        self.assertEqual(vm.frozen, {actor, inactive})

        vm.pressed = {119}
        vm.held = {16}
        vm.values["room"] = 11  # Stop at the room-transition boundary.
        vm.run(prepare)
        self.assertEqual(vm.activated, {actor})
        vm.run(code)
        self.assertEqual(vm.pending_room, 10)
        self.assertEqual(vm.values["global.__iw_paused"], 0)
        self.assertEqual(vm.values["global.__iw_vm_fresh"], True)
        self.assertEqual(vm.pause_ids, [])
        self.assertLess(vm.calls.index(("audio_pause_all", [])), vm.calls.index(("audio_resume_all", [])))
        self.assertIn(("sprite_delete", [12]), vm.calls)

    def test_pause_events_follow_key_config_for_both_engines(self):
        for bytecode in (14, 17):
            for key in (ord("K"), 0):
                with self.subTest(bytecode=bytecode, key=key):
                    project, form = read_game(patcher.patch_data(
                        empty_room_form(bytecode), None, CheatConfig(pause_key=key)))
                    events = {(event.kind, event.subtype): event for event in project.objects[-1].events}
                    self.assertEqual((8, 74) in events, bool(key))
                    self.assertEqual((8, 64) in events, bool(key))
                    self.assertEqual((3, 1) in events, bool(key))
                    if key:
                        code = form.codes[events[3, 1].actions[0].code_id]
                        self.assertTrue(any(ins.operand == key for ins in code.instructions))
                        self.assertFalse(any(ref.name == "audio_pause_all" for ref in form.functions))

    def test_restore_replays_straight_line_constant_create_shader_setup(self):
        setup = (
            'u_size = shader_get_uniform(3, "u_size"); '
            'u_color = shader_get_uniform(3, "u_color"); '
            'shader_set(3); shader_set_uniform_f(u_size, 800, 600); shader_reset();'
        )
        event = SimpleNamespace(kind=0, subtype=0, actions=[SimpleNamespace(code_id=0)])
        project = SimpleNamespace(objects=[SimpleNamespace(index=12, events=[event])])
        for source, expected in (
            (setup + " alarm[0] = 10;", True),
            ("if (visible) exit; " + setup, False),
            (setup.replace("800, 600", "x, y"), False),
            (setup.replace("shader_get_uniform(3", "shader_get_uniform(5"), False),
        ):
            with self.subTest(source=source):
                form = SimpleNamespace(bytecode=17, variables=[], functions=[], strings=[], variable_counts=())
                symbols = Symbols(form)
                snippet = Assembler(symbols).compile(source)
                form.references = {pos: ref for ref, pos, _ in snippet.references}
                form.strings = symbols.extra_strings
                form.codes = [Code(0, "create", 0, 0, len(snippet.data),
                                   instructions=tuple(instructions(snippet.data, 0, len(snippet.data), 17)))]
                restore = snapshot.shader_initializers(form, project)
                self.assertEqual(bool(restore), expected)
                if expected:
                    self.assertIn("if (object_index == 12)", restore)
                    self.assertIn('u_color = shader_get_uniform(3, "u_color");', restore)
                    self.assertIn("shader_set_uniform_f(u_size, 800, 600);", restore)
                    self.assertNotIn("alarm[0]", restore)
                    Assembler(symbols).compile(restore)

    def test_path_restoration_uses_runner_api_in_both_engines(self):
        read_only = {"path_index", "id", "object_index", "view_current",
                     "instance_count", "instance_id", "bbox_left", "bbox_right",
                     "bbox_top", "bbox_bottom"}
        for version in (14, 15, 16, 17):
            with self.subTest(bytecode=version):
                project, form = read_game(patcher.patch_data(empty_room_form(version), None, CheatConfig()))
                draw_event = next(event for event in project.objects[-1].events if event.kind == 8)
                code = form.codes[draw_event.actions[0].code_id]
                calls = {form.references[ins.address].name for ins in code.instructions
                         if ins.opcode == 0xD9}
                self.assertTrue({"path_start", "path_end", "path_exists"} <= calls)
                stores = {form.references[ins.address].name for ins in code.instructions
                          if ins.opcode == 0x45 and ins.address in form.references}
                self.assertFalse(read_only & stores)
                self.assertTrue({"path_positionprevious", "xprevious", "yprevious",
                                 "view_enabled", "view_visible"} <= stores)

    def test_legacy_store_tracking_uses_array_scope_and_skips_builtins(self):
        form = SimpleNamespace(bytecode=14, variables=[], functions=[], strings=[], variable_counts=())
        symbols = Symbols(form)
        snippet = Assembler(symbols).compile("global.a[0] = 5; b[1] = 6; x = 1;")
        form.references = {pos: ref for ref, pos, _ in snippet.references}
        form.strings = symbols.extra_strings
        code = Code(0, "event", 0, 0, len(snippet.data),
                    instructions=tuple(instructions(snippet.data, 0, len(snippet.data), 14)))
        form.codes = [code]
        names, writes = snapshot.variables(form, True)
        self.assertEqual(names, {GLOBAL: ["a"], SELF: ["b"]})
        self.assertEqual(list(writes.values()), [(GLOBAL, "a"), (SELF, "b")])

    def test_snapshot_draw_arithmetic_rejects_boolean_operands(self):
        for version in (14, 15, 16, 17):
            with self.subTest(bytecode=version):
                project, form = read_game(empty_room_form(version))
                source = snapshot.frame_code(
                    form, project, snapshot.Controller(5, 0), 0xDEADBEEF, version <= 15,
                    {SELF: [], GLOBAL: ["custom"]}, [], False, ds_types=(1, 2, 5),
                )
                body = Assembler(Symbols(form)).compile(source)
                for ins in instructions(body.data, 0, len(body.data), version):
                    if ins.opcode in (0x08, 0x09, 0x0C, 0x0D):
                        self.assertNotIn(4, (ins.type1, ins.type2), f"boolean arithmetic at {ins.address:#x}")

    def test_install_skips_zero_length_code_entries_without_unbound_prefix(self):
        project, form = read_game(empty_room_form(16))
        # Prepend an empty-length code entry on an instance creation code to ensure no UnboundLocalError
        form.codes.append(Code(len(form.codes), "empty_cc", 0, 0, 0, instructions=()))
        empty_id = len(form.codes) - 1
        project.rooms[0].instances.append(
            SimpleNamespace(object_index=0, creation_code_id=empty_id, details={})
        )
        symbols = Symbols(form)
        fragments = defaultdict(list)
        controller, _ = snapshot.install(
            form, project, symbols, fragments, Assembler(symbols).compile,
            "exit;", init_state(CheatConfig()), 1, False, [], False, "", 0,
        )
        self.assertIsNotNone(controller)

    def test_overlay_without_ui_gates_alignment_getters_by_function_table(self):
        # BC16 form with no UI draw object and no draw_get_halign/draw_get_valign in FUNC
        patched = patcher.patch_data(empty_room_form(16), None, CheatConfig())
        project, form = read_game(patched)
        draw_event = next(event for event in project.objects[-1].events if event.kind == 8)
        code = form.codes[draw_event.actions[0].code_id]
        calls = {form.references[ins.address].name for ins in code.instructions if ins.opcode == 0xD9}
        self.assertNotIn("draw_get_halign", calls)
        self.assertNotIn("draw_get_valign", calls)
