"""Zlib blocks and asset records in GM8 executable overlays."""

from dataclasses import replace
from collections.abc import Sequence
from pathlib import Path
from threading import Lock
import zlib

from ..models import (
    Action, Background, Cursor, Event, FormatError, Frame, GameObject, GameSource,
    Instance, Project, Room, Script, Sprite, decode,
)
from .crypto import decrypt


SETTINGS_HEAD = (
    "fullscreen interpolate_pixels dont_draw_border display_cursor scaling allow_resize "
    "window_on_top clear_colour set_resolution colour_depth resolution frequency "
    "dont_show_buttons vertex_sync disable_screensaver f4_fullscreen_toggle f1_help_menu "
    "esc_close_game f5_save_f6_load f9_screenshot treat_close_as_esc priority "
    "freeze_on_lose_focus loading_bar"
).split()
SETTINGS_TAIL = (
    "transparent translucency scale_progress_bar show_error_messages log_errors "
    "always_abort error_flags"
).split()
BACKGROUND_KEYS = (
    "visible foreground background_index x y tile_x tile_y hspeed vspeed stretch"
).split()
VIEW_KEYS = (
    "visible x y width height port_x port_y port_width port_height "
    "hborder vborder hspeed vspeed object_index"
).split()
TILE_KEYS = "x y background_index tile_x tile_y width height depth id".split()
ASSET_GROUPS = (
    "sounds", "sprites", "backgrounds", "paths", "scripts", "fonts", "timelines",
    "objects", "rooms", "included_files",
)


def version(cur, *supported):
    value = cur.u()
    if value not in supported:
        raise FormatError(f"GM8 版本字段 {value} 无效（偏移 0x{cur.pos - 4:X}，预期 {supported}）")
    return value


def read_settings(raw, engine):
    cur = Cursor(raw)
    settings = dict(zip(SETTINGS_HEAD, cur.read("24I")))
    if settings["scaling"] & 0x80000000:
        settings["scaling"] -= 0x100000000
    if settings["loading_bar"]:
        for key in ("back_image", "front_image"):
            settings[key] = cur.blob() if cur.flag() else None
    settings["load_image"] = cur.blob() if cur.flag() else None
    settings.update(zip(SETTINGS_TAIL, cur.read("7I")))
    settings["vsync"] = bool(settings["vertex_sync"] if engine == "gm80" else settings["vertex_sync"] & 1)
    settings["force_cpu_render"] = engine == "gm80" or bool(settings["vertex_sync"] & 128)
    settings["zero_uninitialized_vars"] = bool(settings["error_flags"] if engine == "gm80" else settings["error_flags"] & 1)
    settings["error_on_uninitialized_args"] = engine == "gm81" and bool(settings["error_flags"] & 2)
    if cur.pos != cur.end:
        settings["webgl"] = cur.flag()
    if cur.pos != cur.end:
        settings["swap_creation_events"] = cur.flag()
    return settings


def read_extensions(cur):
    extensions = []
    for _ in range(cur.count()):
        version(cur, 700)
        extension = {"name": cur.string(), "folder": cur.string(), "files": []}
        for _ in range(cur.count()):
            version(cur, 700)
            name, kind = cur.string(), cur.u()
            initializer, finalizer = cur.string(), cur.string()
            functions = []
            for _ in range(cur.count()):
                version(cur, 700)
                name_gml, external = cur.string(), cur.string()
                convention, function_id, argc = cur.read("IIi")
                functions.append({
                    "name": name_gml, "external_name": external, "convention": convention,
                    "id": function_id, "arg_count": argc, "types": cur.read("17I"),
                    "return_type": cur.u(),
                })
            constants = []
            for _ in range(cur.count()):
                version(cur, 700)
                constants.append((cur.string(), cur.string()))
            extension["files"].append({
                "name": name, "kind": kind, "initializer": initializer, "finalizer": finalizer,
                "functions": functions, "constants": constants,
            })
        extension["packed_contents"] = cur.blob()
        extensions.append(extension)
    return extensions


def read_group(cur):
    version(cur, 800)
    blocks = []
    for _ in range(cur.count()):
        start = cur.pos
        cur.skip(cur.u())
        blocks.append((start, cur.pos))
    return blocks


def asset_data(data, block):
    start, end = block
    return zlib.decompress(data[start + 4:end])


class DeferredList(Sequence):
    """Materialize an Inspector-only collection once, including concurrent requests."""

    def __init__(self, load):
        self._load = load
        self._items = None
        self._lock = Lock()

    def _get(self):
        with self._lock:
            if self._items is None:
                self._items = self._load()
                self._load = None
            return self._items

    def __len__(self):
        return len(self._get())

    def __getitem__(self, index):
        return self._get()[index]


class DeferredAsset:
    """Keep the compressed asset untouched until a pixel/geometry field is requested."""

    def __init__(self, index, name, load):
        self.index, self.name = index, name
        self._asset = DeferredList(lambda: [load()])

    def __getattr__(self, name):
        return getattr(self._asset[0], name)


class InflatedCursor(Cursor):
    """Inflate only the prefix consumed by the directory or room summary reader."""

    def __init__(self, data, block):
        start, end = block
        self._compressed = memoryview(data)[start + 4:end]
        self._stream = zlib.decompressobj()
        self._input_pos = 0
        self._tail = b""
        super().__init__(bytearray(), end=1 << 32)

    def skip(self, size):
        required = self.pos + size
        while required > len(self.data):
            chunk = self._tail or self._compressed[self._input_pos:self._input_pos + 65536]
            if not self._tail:
                self._input_pos += len(chunk)
            if not chunk:
                raise FormatError("GM8 压缩资源提前结束")
            window = 65536 if self.data else 512
            self.data.extend(self._stream.decompress(chunk, max(window, required - len(self.data))))
            self._tail = self._stream.unconsumed_tail
        return super().skip(size)


def read_script(cur, index, block):
    name = cur.string()
    version(cur, 800)
    source_offset = cur.pos
    return Script(index, name, cur.string(), block=block, source_offset=source_offset)


def read_action(cur):
    start = cur.pos
    version(cur, 440)
    fields = "library id kind relative_allowed condition target_allowed execution".split()
    details = dict(zip(fields, cur.read("7I")))
    function, code = cur.string(), cur.string()
    details["parameter_count"] = cur.u()
    version(cur, 8)
    details["parameter_types"] = cur.read("8I")
    details["applies_to"], details["relative"] = cur.read("iI")
    version(cur, 8)
    arguments = [cur.string() for _ in range(8)]
    details["invert"] = cur.flag()
    if details["kind"] == 7:
        code = arguments[0] or code
    return Action(code, function, arguments, raw=bytes(cur.data[start:cur.pos]), details=details)


def read_object(cur, index, block):
    name = cur.string()
    version(cur, 430)
    sprite, solid, visible, depth, persistent, parent, mask = cur.read("iIIiIii")
    obj = GameObject(index, name, sprite, bool(solid), bool(visible), depth,
                     bool(persistent), parent, mask, block=block)
    for kind in range(version(cur, 11) + 1):
        while (subtype := cur.i()) >= 0:
            version(cur, 400)
            count_offset = cur.pos
            actions = [read_action(cur) for _ in range(cur.count(4))]
            obj.events.append(Event(kind, subtype, actions, count_offset))
        obj.event_ends.append(cur.pos - 4)
    return obj


def read_sprite(cur, index, _block):
    name = cur.string()
    sprite_version = version(cur, 800, 810)
    x, y = cur.read("ii")
    frames = []
    for _ in range(cur.count(16)):
        version(cur, 800)
        width, height = cur.read("II")
        pixels = cur.blob()
        if len(pixels) != width * height * 4:
            raise FormatError(f"精灵 {name} 像素长度无效")
        frames.append(Frame(width, height, pixels))
    sprite = Sprite(index, name, x, y, frames,
                    max((f.width for f in frames), default=0),
                    max((f.height for f in frames), default=0))
    if frames:
        if sprite_version == 810:
            sprite.details["shape"] = cur.u()
        separate = cur.flag()
        colliders = []
        for _ in range(len(frames) if separate else 1):
            version(cur, 800)
            width, height, left, right, bottom, top = cur.read("6I")
            pixels = cur.take(width * height * 4)
            colliders.append((width, height, left, right, bottom, top, pixels))
        sprite.details.update(colliders=colliders, separate_masks=separate)
    return sprite


def read_background(cur, index, _block):
    name = cur.string()
    version(cur, 710)
    version(cur, 800)
    width, height = cur.read("II")
    pixels = cur.blob() if width and height else b""
    if len(pixels) != width * height * 4:
        raise FormatError(f"背景 {name} 像素长度无效")
    return Background(index, name, Frame(width, height, pixels))


def read_room(cur, index, _block, *, tiles=True):
    name = cur.string()
    room_version = version(cur, 541, 810, 811)
    caption = cur.string()
    width, height, speed, persistent, color, clear = cur.read("6I")
    room = Room(index, name, caption, width, height, speed, bool(persistent), color,
                clear, cur.string(), version=room_version)
    for _ in range(cur.count(40)):
        room.backgrounds.append(dict(zip(BACKGROUND_KEYS, cur.read("IIiiiIIiiI"))))
    room.views_enabled = cur.flag()
    for _ in range(cur.count(56)):
        room.views.append(dict(zip(VIEW_KEYS, cur.read("IiiIIiiIIiiiii"))))
    for _ in range(cur.count(20)):
        inst = Instance(*cur.read("4i"), cur.string())
        if room_version >= 810:
            inst.scale_x, inst.scale_y, inst.blend = cur.read("ddI")
        if room_version >= 811:
            inst.rotation, = cur.read("d")
        room.instances.append(inst)
    count = cur.count(36)
    if not tiles:
        return room
    for _ in range(count):
        tile = dict(zip(TILE_KEYS, cur.read("iiiIIIIii")))
        if room_version >= 810:
            tile.update(zip(("scale_x", "scale_y", "blend"), cur.read("ddI")))
        room.tiles.append(tile)
    return room


def read_timeline(cur, index):
    name = cur.string()
    version(cur, 500)
    moments = []
    for _ in range(cur.count(12)):
        step = cur.u()
        version(cur, 400)
        actions = [read_action(cur) for _ in range(cur.count(56))]
        lines = []
        for a in actions:
            if a.code:
                lines.append(a.code)
            elif a.function:
                cnt = a.details.get("parameter_count", len(a.arguments))
                lines.append(f"{a.function}({', '.join(a.arguments[:cnt])});")
            elif any(a.arguments):
                lines.append("\n".join(v for v in a.arguments if v))
        moments.append({"step": step, "code": "\n".join(lines)})
    return {"index": index, "name": name, "moments": moments}


def read_game(data, source=None, *, lazy=False):
    """Read a complete asset directory while retaining compressed block spans."""
    buf, crypto = decrypt(data)
    if source is None:
        source = GameSource(Path("game.exe"), crypto.engine)
    source = replace(source, engine=crypto.engine, upx=crypto.upx, protection=crypto.protection)
    cur = Cursor(buf, crypto.header_offset)
    settings = read_settings(zlib.decompress(cur.blob()), crypto.engine)
    dll_name = cur.string()
    cur.skip(cur.u())
    cur = Cursor(buf, crypto.encryption_offset, crypto.encryption_offset + crypto.asset_length)
    cur.skip(cur.u() * 4)
    pro, game_id, *guid = cur.read("6I")
    version(cur, 700)
    extensions = read_extensions(cur)
    triggers = read_group(cur)
    version(cur, 800)
    constants = [(cur.blob(), cur.blob()) for _ in range(cur.count(8))]
    groups = {name: read_group(cur) for name in ASSET_GROUPS[:-1]}
    last_instance, last_tile = cur.read("ii")
    groups["included_files"] = read_group(cur)
    version(cur, 800)
    help_data = zlib.decompress(cur.blob())
    version(cur, 500)
    library = [cur.blob() for _ in range(cur.count())]
    version(cur, 700)
    order = [cur.i() for _ in range(cur.count())]
    metadata = {
        "game_id": game_id, "guid": guid, "pro": bool(pro), "dll_name": dll_name,
        "groups": groups, "extensions": extensions, "triggers": triggers,
        "constants": constants, "last_instance_id": last_instance, "last_tile_id": last_tile,
        "help": help_data, "library": library, "room_order": order, "assets_end": cur.pos,
    }
    project = Project(source, source.path.stem, "8.0" if crypto.engine == "gm80" else "8.1",
                      settings, metadata=metadata)
    for group, read in (("scripts", read_script), ("objects", read_object), ("rooms", read_room),
                        ("sprites", read_sprite), ("backgrounds", read_background)):
        assets = getattr(project, group)
        for index, block in enumerate(groups[group]):
            try:
                deferred = lazy and group in ("sprites", "backgrounds", "rooms")
                asset = InflatedCursor(buf, block) if deferred else Cursor(asset_data(buf, block))
                if asset.flag():
                    if lazy and group in ("sprites", "backgrounds"):
                        name = asset.string()
                        def load(read=read, index=index, block=block):
                            cur = Cursor(asset_data(buf, block))
                            cur.flag()
                            return read(cur, index, block)
                        assets.append(DeferredAsset(index, name, load))
                    elif lazy and group == "rooms":
                        room = read_room(asset, index, block, tiles=False)
                        def load_tiles(index=index, block=block):
                            cur = Cursor(asset_data(buf, block))
                            cur.flag()
                            return read_room(cur, index, block).tiles
                        room.tiles = DeferredList(load_tiles)
                        assets.append(room)
                    else:
                        assets.append(read(asset, index, block))
            except (FormatError, zlib.error) as error:
                raise FormatError(f"GM8 {group}[{index}]：{error}") from error
    def load_timelines():
        timelines = []
        for index, block in enumerate(groups["timelines"]):
            try:
                asset = Cursor(asset_data(buf, block))
                if asset.flag():
                    timelines.append(read_timeline(asset, index))
            except (FormatError, zlib.error) as error:
                raise FormatError(f"GM8 timelines[{index}]：{error}") from error
        return timelines
    metadata["timelines"] = DeferredList(load_timelines) if lazy else load_timelines()
    return project, buf, crypto

