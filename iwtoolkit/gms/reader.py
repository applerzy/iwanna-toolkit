"""Read GameMaker Studio FORM resources using absolute, file-relative pointers."""

import bz2
from dataclasses import replace
from io import BytesIO
from pathlib import Path
import struct

from PIL import Image

from ..detector import form_chunks, load_form
from ..gm8.reader import BACKGROUND_KEYS, TILE_KEYS, VIEW_KEYS
from ..models import (
    Action, Background, Cursor, Event, FormatError, Frame, GameObject, GameSource,
    Instance, Project, Room, Script, Sprite, decode, u32,
)
from .decompiler import Code, Reference, decompile, instructions


PNG = b"\x89PNG\r\n\x1a\n"
QOI_END = b"\0\0\0\0\0\0\0\1"
NEW_OPTIONS_FLAGS = (
    "fullscreen interpolate use_new_audio no_border show_cursor sizeable stay_on_top "
    "change_resolution no_buttons screen_key help_key quit_key save_key screenshot_key "
    "close_secondary freeze show_progress load_transparent scale_progress display_errors "
    "write_errors abort_errors variable_errors creation_event_order"
).split()


class Form:
    def __init__(self, data):
        self.data = data
        self.chunks = form_chunks(data)
        self.bytecode = data[self.chunks[b"GEN8"][0] + 1]
        self.version = struct.unpack_from("<4I", data, self.chunks[b"GEN8"][0] + 44)
        if self.version[0] == 2:
            if b"SEQN" in self.chunks and self.version < (2, 3):
                self.version = (2, 3, 0, 0)
            if b"FEDS" in self.chunks and self.version < (2022, 1):
                self.version = (2022, 1, 0, 0)
            if b"FEAT" in self.chunks and self.version < (2022, 8):
                self.version = (2022, 8, 0, 0)
            if (b"PSEM" in self.chunks or b"PSYS" in self.chunks) and self.version < (2023, 2):
                self.version = (2023, 2, 0, 0)
            if b"UILR" in self.chunks and self.version < (2024, 13):
                self.version = (2024, 13, 0, 0)
        self.pointers = {}
        self.textures = {}
        self.texture_padding = None
        self.texture_cache = {}
        self.texture_pages = {}
        self.strings = []
        self.string_pointers = {}
        self.codes = []
        self.extension_initializers = []
        self.functions = []
        self.variables = []
        self.references = {}
        self.func_locals = None
        self.variable_counts = ()
        self.string_end = None

    def cursor(self, tag, pos=None):
        begin, end = self.chunks[tag]
        return Cursor(self.data, begin if pos is None else pos, end)

    def ptr(self, cur, target=None):
        field = cur.pos
        value = cur.u()
        if value:
            if target is not None:
                start, end = self.chunks.get(target, (0, 0))
                if not start <= value < end:
                    raise FormatError(f"{target.decode()} ?? 0x{value:X} ????????? 0x{field:X}?")
            self.pointers[field] = value
        return value

    def string(self, cur):
        value = self.ptr(cur)
        if not value:
            return ""
        try:
            return self.strings[self.string_pointers[value]]
        except KeyError as error:
            raise FormatError(f"无效的 STRG 字符串指针 0x{value:X}（字段 0x{cur.pos - 4:X}）") from error

    def list_at(self, cur, target=None):
        return [self.ptr(cur, target) for _ in range(cur.count())]

    def list_pointer(self, tag, address):
        if not address:
            return []
        start, end = self.chunks[tag]
        if not start <= address < end:
            raise FormatError(f"{tag.decode()} 列表指针 0x{address:X} 超出范围")
        return self.list_at(self.cursor(tag, address), tag)

    def table(self, tag):
        if tag not in self.chunks:
            return []
        start, end = self.chunks[tag]
        if start == end:
            return []
        return self.list_at(self.cursor(tag), tag)

    def entries(self, tag):
        for index, offset in enumerate(self.table(tag)):
            if offset:
                yield index, self.cursor(tag, offset)

    def gml(self, index):
        if 0 <= index < len(self.codes) and self.codes[index] is not None:
            return decompile(self.codes[index], self.references, self.strings)
        return ""

    def image(self, frame):
        if frame.bgra:
            return Image.frombytes("RGBA", (frame.width, frame.height), frame.bgra, "raw", "BGRA")
        if not frame.texture_page:
            return None
        (sx, sy, sw, sh, dx, dy, dw, dh, bw, bh, texture) = self.texture_pages[frame.texture_page]
        if not (sw and sh and bw and bh and dw and dh):
            return None
        if texture not in self.textures:
            raise FormatError(f"TPAG 引用了缺失的 TXTR 贴图 {texture}")
        if texture not in self.texture_cache:
            offset, end = self.textures[texture]
            blob = self.data[offset:end]
            if blob.startswith(PNG):
                with Image.open(BytesIO(blob)) as raw:
                    self.texture_cache[texture] = raw.convert("RGBA")
            else:
                self.texture_cache[texture] = decode_qoi(blob)
        atlas = self.texture_cache[texture]
        if sx + sw > atlas.width or sy + sh > atlas.height or dx + dw > bw or dy + dh > bh:
            raise FormatError("TPAG 裁切区域超出贴图边界")
        image = atlas.crop((sx, sy, sx + sw, sy + sh))
        if (sw, sh) != (dw, dh):
            image = image.resize((dw, dh), Image.Resampling.NEAREST)
        frame_image = Image.new("RGBA", (bw, bh))
        frame_image.paste(image, (dx, dy))
        return frame_image


def read_strings(form):
    for index, cur in form.entries(b"STRG"):
        pos = cur.pos
        if index != len(form.strings):
            raise FormatError("STRG 字符串表包含空指针")
        form.strings.append(cur.string())
        if cur.take(1) != b"\0":
            raise FormatError("STRG 字符串缺少结束符")
        form.string_pointers[pos + 4] = index
        form.string_end = max(form.string_end or 0, cur.pos)


def read_general(form):
    cur = form.cursor(b"GEN8")
    debugger, bytecode, padding = cur.read("BBH")
    filename, config = form.string(cur), form.string(cur)
    last_instance, last_tile, game_id = cur.read("3I")
    guid = cur.take(16).hex()
    name = form.string(cur)
    major, minor, release, build = cur.read("4I")
    width, height, flags, crc = cur.read("4I")
    md5 = cur.take(16).hex()
    timestamp, = cur.read("Q")
    display_name = form.string(cur)
    targets, functions, steam = cur.read("QQi")
    port = cur.u() if bytecode >= 14 else None
    order = [cur.i() for _ in range(cur.count())]
    return {
        "debugger_disabled": bool(debugger), "bytecode": bytecode, "padding": padding,
        "filename": filename, "config": config, "last_instance_id": last_instance,
        "last_tile_id": last_tile, "game_id": game_id, "guid": guid, "name": name,
        "version": (major, minor, release, build), "width": width, "height": height,
        "flags": flags, "license_crc": crc, "license_md5": md5, "timestamp": timestamp,
        "display_name": display_name, "targets": targets, "function_flags": functions,
        "steam_id": steam, "debugger_port": port, "room_order": order,
    }


def read_options(form):
    if b"OPTN" not in form.chunks:
        return {}
    cur = form.cursor(b"OPTN")
    fields = "scale window_color color_depth resolution frequency vertex_sync priority".split()
    opts = {}
    if u32(cur.data, cur.pos) == 0x80000000:
        opts["extension_flag"], opts["extension_version"], opts["flags"] = cur.read("iIQ")
        opts.update(zip(fields, cur.read("i6I")))
        opts["loading_textures"] = [form.ptr(cur, b"TPAG") for _ in range(3)]
        opts["load_alpha"] = cur.u()
    else:
        opts.update(zip(NEW_OPTIONS_FLAGS[:5], cur.read("5I")))
        opts["scale"] = cur.i()
        opts.update(zip(("sizeable", "stay_on_top", "window_color", "change_resolution",
                         "color_depth", "resolution", "frequency", "no_buttons", "vertex_sync"),
                        cur.read("9I")))
        opts.update(zip(NEW_OPTIONS_FLAGS[9:15], cur.read("6I")))
        opts["priority"], opts["freeze"], opts["show_progress"] = cur.read("3I")
        opts["loading_textures"] = [form.ptr(cur, b"TPAG") for _ in range(3)]
        opts["load_transparent"], opts["load_alpha"] = cur.read("2I")
        opts.update(zip(NEW_OPTIONS_FLAGS[18:], cur.read("6I")))
    opts["constants"] = [(form.string(cur), form.string(cur)) for _ in range(cur.count(8))]
    return opts


def qoi_pixel_count(width, height):
    if not (0 < width <= 16384 and 0 < height <= 16384):
        raise FormatError("TXTR QOI 贴图尺寸超出范围")
    return width * height


def decode_qoi(data):
    size = None
    if data.startswith(b"2zoq"):
        header = Cursor(data, 4)
        size = header.read("2H")
        limit = 5 * qoi_pixel_count(*size) + 22
        # GameMaker 2022.5 added the uncompressed length before the BZip2 stream.
        length = None if data[8:11] == b"BZh" else header.u()
        decoder = bz2.BZ2Decompressor()
        try:
            data = decoder.decompress(data[header.pos:], max_length=limit + 1)
        except OSError as error:
            raise FormatError("TXTR 2zoq 的 BZip2 数据无效") from error
        if not decoder.eof or len(data) > limit or (length is not None and len(data) != length):
            raise FormatError("TXTR 2zoq 解压长度无效")

    game_maker = data.startswith(b"fioq")
    standard = data.startswith(b"qoif")
    if game_maker:
        header = Cursor(data, 4)
        dimensions = header.read("2H")
        length = header.u()
        pixels = Cursor(data, 12, 12 + length)
        if pixels.end > len(data):
            raise FormatError("TXTR fioq 贴图数据不完整")
    elif standard:
        header = Cursor(data, 4)
        width, height, channels, color_space = struct.unpack(">IIBB", header.take(10))
        if channels not in (3, 4) or color_space not in (0, 1):
            raise FormatError("TXTR qoif 贴图头无效")
        dimensions = (width, height)
        pixels = Cursor(data, 14)
    elif size is not None:
        dimensions = size
        pixels = Cursor(data)
    else:
        raise FormatError("TXTR 使用了未知贴图编码")
    if size is not None and dimensions != size:
        raise FormatError("TXTR 2zoq 与内部的 QOI 尺寸不一致")

    remaining = qoi_pixel_count(*dimensions)
    rgba = bytearray()
    index = [(0, 0, 0, 0)] * 64
    r, g, b, a = 0, 0, 0, 255

    def signed(value, bits):
        sign = 1 << (bits - 1)
        return (value & (sign - 1)) - (value & sign)

    while remaining:
        op = pixels.take(1)[0]
        run = 1
        if op < 0x40:
            r, g, b, a = index[op]
        elif game_maker:
            if op < 0x60:
                run += op & 31
            elif op < 0x80:
                run += (((op & 31) << 8) | pixels.take(1)[0]) + 32
            elif op < 0xC0:
                r += signed(op >> 4, 2)
                g += signed(op >> 2, 2)
                b += signed(op, 2)
            elif op < 0xE0:
                lo = pixels.take(1)[0]
                r += signed(op, 5)
                g += signed(lo >> 4, 4)
                b += signed(lo, 4)
            elif op < 0xF0:
                diff = (op << 16) | int.from_bytes(pixels.take(2), "big")
                r += signed(diff >> 15, 5)
                g += signed(diff >> 10, 5)
                b += signed(diff >> 5, 5)
                a += signed(diff, 5)
            else:
                r, g, b, a = (pixels.take(1)[0] if op & bit else channel
                              for bit, channel in zip((8, 4, 2, 1), (r, g, b, a)))
        elif op < 0x80:
            r += ((op >> 4) & 3) - 2
            g += ((op >> 2) & 3) - 2
            b += (op & 3) - 2
        elif op < 0xC0:
            green = (op & 63) - 32
            diff = pixels.take(1)[0]
            r += green + (diff >> 4) - 8
            g += green
            b += green + (diff & 15) - 8
        elif op < 0xFE:
            run += op & 63
        else:
            r, g, b = pixels.take(3)
            if op == 0xFF:
                a = pixels.take(1)[0]
        if run > remaining:
            raise FormatError("TXTR QOI 像素数超出贴图尺寸")
        r, g, b, a = pixel = (r & 255, g & 255, b & 255, a & 255)
        slot = r ^ g ^ b ^ a if game_maker else r * 3 + g * 5 + b * 7 + a * 11
        index[slot & 63] = pixel
        rgba.extend(bytes(pixel) * run)
        remaining -= run

    if standard and pixels.take(8) != QOI_END:
        raise FormatError("TXTR qoif 结束标记无效")
    if not (standard or game_maker) and data[pixels.pos:] not in (b"", QOI_END):
        raise FormatError("TXTR 2zoq 的原始 QOI 数据长度无效")
    return Image.frombytes("RGBA", dimensions, rgba)


def texture_stride(form, positions, table_end, end):
    positions = sorted(positions)
    gaps = [b - a for a, b in zip(positions, positions[1:])]
    if form.version >= (2022, 9):
        preferred = 28
    elif form.version >= (2022, 3):
        preferred = 16
    else:
        preferred = 12 if form.version >= (2, 0, 6) else 8
    scores = []
    for stride in (8, 12, 16, 28):
        header_end = positions[-1] + stride
        if positions[0] < table_end or header_end > end or (gaps and min(gaps) < stride):
            continue
        offsets = [u32(form.data, pos + stride - 4) for pos in positions]
        blobs = [offset for offset in offsets if offset]
        if any(not header_end <= offset < end for offset in blobs):
            continue
        if not blobs and any(form.data[header_end:end]):
            continue
        signatures = sum(form.data.startswith((PNG, b"qoif", b"fioq", b"2zoq"), offset, end)
                         for offset in blobs)
        scores.append((gaps.count(stride), signatures, stride == preferred, stride))
    if not scores:
        raise FormatError("TXTR 条目布局或贴图指针超出区块范围")
    return max(scores)[-1]


def read_textures(form):
    for _, cur in form.entries(b"TPAG"):
        pos = cur.pos
        form.texture_pages[pos] = cur.read("10Hh")
    table = form.table(b"TXTR")
    positions = [pos for pos in table if pos]
    if not positions:
        return
    start, end = form.chunks[b"TXTR"]
    stride = texture_stride(form, positions, start + 4 * (len(table) + 1), end)
    image_offsets = []
    header_end = max(positions) + stride
    for index, pos in enumerate(table):
        if not pos:
            continue
        offset = form.ptr(form.cursor(b"TXTR", pos + stride - 4), b"TXTR")
        if offset:
            image_offsets.append((offset, index))
    if image_offsets:
        image_offsets.sort()
        first_blob = image_offsets[0][0]
        if (all(offset % 128 == 0 for offset, _ in image_offsets)
                and first_blob - header_end == -header_end % 128
                and not any(form.data[header_end:first_blob])):
            form.texture_padding = (header_end, first_blob)
        for i, (offset, index) in enumerate(image_offsets):
            following = image_offsets[i + 1][0] if i + 1 < len(image_offsets) else end
            form.textures[index] = (offset, following)


def texture_frame(form, address, width=0, height=0):
    if not address:
        return Frame(width, height)
    if address not in form.texture_pages:
        raise FormatError(f"无效的 TPAG 纹理指针 0x{address:X}")
    page = form.texture_pages[address]
    return Frame(page[8], page[9], texture_page=address)


def embedded_images(form):
    if b"EMBI" not in form.chunks:
        return
    cur = form.cursor(b"EMBI")
    if cur.u() != 1:
        raise FormatError("不支持此 EMBI 版本")
    for index in range(cur.count(minimum=8)):
        yield index, form.string(cur), form.ptr(cur, b"TPAG")


def read_sprites(form):
    for index, cur in form.entries(b"SPRT"):
        name = form.string(cur)
        width, height = cur.read("2I")
        details = dict(zip(
            "left right bottom top transparent smooth preload bbox_mode separate_masks".split(),
            cur.read("4i5I")))
        x, y = cur.read("2i")
        if u32(cur.data, cur.pos) == 0xFFFFFFFF:
            _, version, kind = cur.read("3I")
            details.update(special_version=version, special_type=kind)
            if form.version[0] >= 2:
                details["playback_speed"], details["playback_speed_type"] = cur.read("fI")
                if version >= 2:
                    details["sequence_offset"] = form.ptr(cur)
                if version >= 3:
                    details["nine_slice_offset"] = form.ptr(cur)
            if kind == 1:
                has_frames = cur.u() == 8
            elif kind == 2:
                cur.skip(-cur.pos % 4)
                has_frames = form.version >= (2023, 1)
            elif kind == 3:
                cur.skip(4)  # vector format version
                has_frames = True
            else:
                has_frames = kind == 0
            if not has_frames:
                yield Sprite(index, name, x, y, width=width, height=height, details=details)
                continue
        frames = [texture_frame(form, address, width, height) for address in form.list_at(cur, b"TPAG")]
        # Normal raster sprites store the number of packed 1-bit collision masks.
        if details.get("special_type", 0) == 0:
            mask_count = cur.count(1)
            mask_width, mask_height = width, height
            if form.version >= (2024, 6):
                mask_width = details["right"] - details["left"] + 1
                mask_height = details["bottom"] - details["top"] + 1
            size = ((max(0, mask_width) + 7) // 8) * max(0, mask_height)
            details["collision_masks"] = [cur.take(size) for _ in range(mask_count)]
        yield Sprite(index, name, x, y, frames, width, height, details)


def read_backgrounds(form):
    for index, cur in form.entries(b"BGND"):
        name = form.string(cur)
        details = dict(zip(("transparent", "smooth", "preload"), cur.read("3I")))
        frame = texture_frame(form, form.ptr(cur, b"TPAG"))
        if form.version[0] >= 2:
            details["tileset_version"], details["tile_width"], details["tile_height"] = cur.read("3I")
            if form.version >= (2024, 14, 1):
                details["tile_separation_x"], details["tile_separation_y"] = cur.read("2I")
            details.update(zip(("border_x", "border_y", "columns", "frames_per_tile", "tile_count"),
                               cur.read("5I")))
            details["exported_sprite"], details["frame_length"] = cur.read("iq")
            count = details["frames_per_tile"] * details["tile_count"]
            details["tile_ids"] = cur.read(f"{count}I")
        yield Background(index, name, frame, details)


def read_code(form):
    roots = {}
    offsets = form.table(b"CODE")
    form.codes = [None] * len(offsets)
    if form.bytecode not in (14, 15, 16, 17):
        return
    for idx, start in enumerate(offsets):
        if not start:
            continue
        cur = form.cursor(b"CODE", start)
        name, size = form.string(cur), cur.u()
        entry = Code(idx, name, start, cur.pos, size)
        if form.bytecode >= 15:
            entry.locals, entry.arguments = cur.read("2H")
            relative_to = cur.pos
            entry.address = relative_to + cur.i()
            entry.offset = cur.u()
        if size % 4 or not form.chunks[b"CODE"][0] <= entry.address <= cur.end - size:
            raise FormatError(f"CODE {name} 指令区域无效")
        if size:
            key = (entry.address, size)
            if key not in roots:
                roots[key] = tuple(instructions(form.data, *key, form.bytecode))
            entry.instructions = roots[key]
        form.codes[idx] = entry
    addresses = {ins.address: ins for code in form.codes if code for ins in code.instructions}

    def entry(cur, function):
        name_pointer = u32(cur.data, cur.pos)
        name = form.string(cur)
        instance, variable_id = (cur.read("2i") if not function and form.bytecode >= 15 else (0, 0))
        count = cur.u()
        address = form.ptr(cur, b"CODE") if count else cur.u()
        if function and form.version >= (2, 3):
            address -= 4
        positions = []
        string_id = form.string_pointers.get(name_pointer, 0)
        for i in range(count):
            ins = addresses.get(address)
            if ins is None or ins.size < 8 or address in form.references:
                raise FormatError(f"{name} 引用链地址 0x{address:X} 无效")
            positions.append(address)
            form.references[address] = None
            next_value = u32(form.data, address + 4)
            if i == count - 1:
                string_id = next_value & 0xFFFFFF
            else:
                address += next_value & 0x07FFFFFF
        ref = Reference(name, name_pointer, string_id, positions, instance, variable_id)
        for pos in positions:
            form.references[pos] = ref
        return ref

    if b"VARI" in form.chunks:
        cur = form.cursor(b"VARI")
        if form.bytecode >= 15 and cur.end - cur.pos >= 12:
            form.variable_counts = cur.read("3I")
        width = 20 if form.bytecode >= 15 else 12
        while cur.end - cur.pos >= width:
            form.variables.append(entry(cur, False))
    if b"FUNC" in form.chunks:
        cur = form.cursor(b"FUNC")
        if form.bytecode <= 14:
            while cur.end - cur.pos >= 12:
                form.functions.append(entry(cur, True))
        elif cur.end - cur.pos >= 4:
            for _ in range(cur.count(12)):
                form.functions.append(entry(cur, True))
            form.func_locals = cur.pos
            if cur.end - cur.pos >= 4 and form.version < (2024, 8):
                for _ in range(cur.count(8)):
                    count = cur.count(8)
                    form.string(cur)
                    for _ in range(count):
                        cur.u()
                        form.string(cur)


def read_event_actions(form, tag, pointers):
    for action_pointer in pointers:
        action = form.cursor(tag, action_pointer)
        keys = "library id kind relative_allowed condition target_allowed execution".split()
        details = dict(zip(keys, action.read("7I")))
        function = form.string(action)
        code_id, argc, applies_to, relative, invert, unknown = action.read("iIiIII")
        details.update(parameter_count=argc, applies_to=applies_to, relative=relative,
                       invert=invert, unknown=unknown)
        yield Action(form.gml(code_id), function, code_id=code_id, details=details)


def read_timelines(form):
    for index, cur in form.entries(b"TMLN"):
        name = form.string(cur)
        entries = [(cur.u(), form.ptr(cur, b"TMLN")) for _ in range(cur.count(8))]
        moments = []
        for step, pointer in entries:
            actions = read_event_actions(form, b"TMLN", form.list_pointer(b"TMLN", pointer))
            moments.append({"step": step, "code": "\n".join(a.code for a in actions if a.code)})
        yield {"index": index, "name": name, "moments": moments}


def read_objects(form):
    for index, cur in form.entries(b"OBJT"):
        name = form.string(cur)
        sprite, visible = cur.read("iI")
        physics = {}
        if (2022, 5) <= form.version < (2026, 1):
            physics["managed"] = cur.flag()
        solid, depth, persistent, parent, mask = cur.read("IiIii")
        obj = GameObject(index, name, sprite, bool(solid), bool(visible), depth, bool(persistent),
                         -1 if parent == -100 else parent, mask, physics=physics)
        fields = "enabled sensor shape density restitution group linear_damping angular_damping".split()
        physics.update(zip(fields, cur.read("IIIffIff")))
        count = cur.u()
        physics.update(zip(("friction", "awake", "kinematic"), cur.read("fII")))
        if count > (cur.end - cur.pos) // 8:
            raise FormatError(f"对象 {name} 物理顶点数量无效")
        physics["vertices"] = [cur.read("2f") for _ in range(count)]
        for kind, address in enumerate(form.list_at(cur, b"OBJT")):
            for event_pointer in form.list_pointer(b"OBJT", address):
                event_cur = form.cursor(b"OBJT", event_pointer)
                event = Event(kind, event_cur.u())
                event.actions.extend(read_event_actions(form, b"OBJT", form.list_at(event_cur, b"OBJT")))
                obj.events.append(event)
        yield obj


def read_room_layers(form, pointer):
    layers = []
    addrs = form.list_pointer(b"ROOM", pointer)
    ordered = sorted(set(addrs))
    next_addr = dict(zip(ordered, ordered[1:]))
    for addr in addrs:
        cur = form.cursor(b"ROOM", addr)
        layer = {"name": form.string(cur)}
        layer.update(zip(("id", "type", "depth", "x", "y", "hspeed", "vspeed", "visible"),
                         cur.read("IIi4fI")))
        if form.version >= (2022, 1):
            layer["effect_enabled"] = cur.flag()
            layer["effect_name"] = form.string(cur)
            layer["effect_properties"] = [(cur.u(), form.string(cur), form.string(cur))
                                          for _ in range(cur.count(12))]
        kind = layer["type"]
        if kind == 2:
            layer["instances"] = [cur.u() for _ in range(cur.count())]
        elif kind == 1:
            keys = "enabled foreground sprite_index tile_x tile_y stretch blend frame speed speed_type"
            layer.update(zip(keys.split(), cur.read("IIiIIIIffI")))
        elif kind == 4:
            layer["background_index"], layer["width"], layer["height"] = cur.read("iII")
            count = layer["width"] * layer["height"]
            layer_end = next_addr.get(addr, cur.end)
            if (form.version >= (2024, 2)
                    or (form.version >= (2022, 1) and count > 0 and cur.pos + count * 4 > layer_end)):
                cur.end = layer_end
                tiles = []
                while len(tiles) < count:
                    opcode = cur.take(1)[0]
                    if not opcode or len(tiles) + (opcode - 127 if opcode >= 128 else opcode) > count:
                        raise FormatError(f"ROOM 图块游程长度无效：{layer['name']}")
                    tiles.extend([cur.u()] * (opcode - 127) if opcode >= 128 else cur.read(f"{opcode}I"))
            else:
                tiles = cur.read(f"{count}I")
            layer["tile_ids"] = tiles
        elif kind == 3:
            lists = ["tile_list", "sprite_list"]
            if form.version >= (2, 3):
                lists.append("sequence_list")
                if form.version < (2, 3, 2):
                    lists.append("nine_slice_list")
                if form.version >= (2023, 2):
                    lists.append("particle_list")
                if form.version >= (2024, 6):
                    lists.append("text_list")
            for key in lists:
                layer[key] = form.ptr(cur, b"ROOM")
            for key in lists:
                for asset in form.list_pointer(b"ROOM", layer[key]):
                    if asset and key != "tile_list":
                        record = form.cursor(b"ROOM", asset)
                        form.string(record)  # asset instance name
                        if key == "text_list":
                            record.skip(36)
                            form.string(record)
        elif kind == 6 and form.version < (2022, 1):
            layer["effect_name"] = form.string(cur)
            layer["effect_properties"] = [(cur.u(), form.string(cur), form.string(cur))
                                          for _ in range(cur.count(12))]
        layers.append(layer)
    return layers


def read_rooms(form):
    for index, cur in form.entries(b"ROOM"):
        name, caption = form.string(cur), form.string(cur)
        width, height, speed, persistent, color, draw_color, code_id, flags = cur.read("6IiI")
        room = Room(index, name, caption, width, height, speed, bool(persistent), color,
                    draw_color, form.gml(code_id), views_enabled=bool(flags & 1),
                    creation_code_id=code_id)
        bg, views, instances, tiles = (form.ptr(cur, b"ROOM") for _ in range(4))
        if form.version >= (2024, 13):
            form.ptr(cur, b"ROOM")  # explicit instance creation order
        keys = "physics_world physics_top physics_left physics_right physics_bottom gravity_x gravity_y meters_per_pixel"
        room.details.update(zip(keys.split(), cur.read("5I3f")))
        room.details["flags"] = flags
        if form.version[0] >= 2:
            room.layers = read_room_layers(form, form.ptr(cur, b"ROOM"))
            if form.version >= (2, 3):
                form.ptr(cur, b"ROOM")  # sequence IDs
        for pointer in form.list_pointer(b"ROOM", bg):
            room.backgrounds.append(dict(zip(BACKGROUND_KEYS, form.cursor(b"ROOM", pointer).read("IIiiiiiiiI"))))
        for pointer in form.list_pointer(b"ROOM", views):
            room.views.append(dict(zip(VIEW_KEYS, form.cursor(b"ROOM", pointer).read("I8iII3i"))))
        for pointer in form.list_pointer(b"ROOM", instances):
            record = form.cursor(b"ROOM", pointer)
            x, y, obj, inst_id, create, sx, sy = record.read("iiiIiff")
            inst = Instance(x, y, obj, inst_id, form.gml(create), sx, sy, creation_code_id=create)
            if form.version >= (2, 2, 2, 302):
                inst.details.update(zip(("image_speed", "image_index"), record.read("fi")))
            inst.blend, inst.rotation = record.read("If")
            if form.bytecode >= 16:
                pre_create = record.i()
                inst.details.update(pre_creation_code_id=pre_create, pre_creation_code=form.gml(pre_create))
            room.instances.append(inst)
        for pointer in form.list_pointer(b"ROOM", tiles):
            values = form.cursor(b"ROOM", pointer).read("5i2IiI2fI")
            keys = TILE_KEYS + ["scale_x", "scale_y", "blend"]
            if form.version[0] >= 2:
                keys = ["sprite_index" if key == "background_index" else key for key in keys]
            room.tiles.append(dict(zip(keys, values)))
        yield room


def pointer_table_fits(form, tag, offset, *, allow_null=False):
    start, end = form.chunks[tag]
    if offset + 4 > end:
        return False
    count = u32(form.data, offset)
    if count > (end - offset - 4) // 4:
        return False
    pointers = memoryview(form.data)[offset + 4:offset + 4 * (count + 1)]
    return all(start <= pointer < end or (allow_null and pointer == 0)
               for (pointer,) in struct.iter_unpack("<I", pointers))


def extra_pointers(form, tag):
    """Read pointer fields in chunks that are not fully decoded into the project."""
    if tag in (b"PATH", b"AGRP", b"FONT", b"SOND", b"SHDR"):
        for _, cur in form.entries(tag):
            form.string(cur)
            if tag == b"FONT":
                form.string(cur)
                cur.skip(20)  # size, style and character range
                texture_frame(form, form.ptr(cur, b"TPAG"))
                cur.skip(8)  # scale X and Y
                cur.skip(4 * sum((form.bytecode >= 17, form.version >= (2022, 2),
                                 form.version >= (2023, 2), form.version >= (2023, 6))))
                if (form.version >= (2022, 1)
                        and not pointer_table_fits(form, tag, cur.pos, allow_null=True)):
                    for delta in (4, 8, 12):
                        if pointer_table_fits(form, tag, cur.pos + delta):
                            cur.skip(delta)
                            break
                form.list_at(cur, tag)  # glyphs
            elif tag == b"SOND":
                cur.skip(4)
                form.string(cur)
                form.string(cur)
            elif tag == b"SHDR":
                cur.skip(4)
                for _ in range(6):
                    form.string(cur)
                form.ptr(cur, tag)
                form.ptr(cur, tag)
                for _ in range(cur.count()):
                    form.string(cur)
                if form.bytecode > 13:
                    version = cur.u()
                    for _ in range(6 if version >= 2 else 4):
                        form.ptr(cur, tag)
                        cur.skip(4)  # blob length
    elif tag == b"EMBI":
        for _, _, texture in embedded_images(form):
            texture_frame(form, texture)
    elif tag == b"TGIN":
        cur = form.cursor(tag)
        if cur.pos == cur.end:
            return
        cur.skip(-cur.pos % 4)
        table_start = cur.pos
        versioned = (cur.u() == 1 and pointer_table_fits(form, tag, cur.pos)
                     and not pointer_table_fits(form, tag, table_start))
        if not versioned:
            cur.pos = table_start
        for pointer in form.list_at(cur, tag):
            group = form.cursor(tag, pointer)
            form.string(group)
            has_paths = form.version >= (2022, 9)
            list_count = 4 if form.version >= (2023, 1) else 5
            if versioned and (2022, 8) <= form.version < (2022, 9) and group.pos + 28 <= group.end:
                # The older layout begins with five in-chunk offsets after the name.
                folder, filename, load_type, *lists = struct.unpack_from("<7I", form.data, group.pos)
                start, end = form.chunks[tag]
                if (all(not path or path in form.string_pointers for path in (folder, filename))
                        and all(not offset or start <= offset < end for offset in lists)
                        and (folder or filename or 0 < load_type < start or group.pos + 28 in lists)):
                    has_paths, list_count = True, 4
            if has_paths:
                form.string(group)
                form.string(group)
                group.skip(4)
            # The list headers are offsets. The entries are resource IDs.
            for _ in range(list_count):
                form.ptr(group, tag)
    elif tag == b"AUDO":
        # Each table entry points directly to a length-prefixed audio blob.
        for _, cur in form.entries(tag):
            cur.skip(cur.u())
    elif tag == b"LANG":
        cur = form.cursor(tag)
        if cur.pos == cur.end:
            return
        _, languages, entries = cur.read("III")
        for _ in range(entries):
            form.string(cur)
        for _ in range(languages):
            for _ in range(entries + 2):
                form.string(cur)
    elif tag == b"EXTN":
        begin, end = form.chunks[tag]
        for _, cur in form.entries(tag):
            for _ in range(3):
                form.string(cur)
            fourth = (u32(form.data, cur.pos)
                      if form.version >= (2022, 6) and cur.pos + 4 <= end else 0)
            if (form.version >= (2023, 4)
                    or (fourth in form.string_pointers and not begin <= fourth < end)):
                form.string(cur)
            if form.version >= (2022, 6):
                files = form.ptr(cur, tag)
                options = form.ptr(cur, tag)
                for option in form.list_pointer(tag, options):
                    record = form.cursor(tag, option)
                    form.string(record)
                    form.string(record)
                files = form.list_pointer(tag, files)
            else:
                files = form.list_at(cur, tag)
            for file in files:
                record = form.cursor(tag, file)
                form.string(record)  # filename
                form.string(record)  # cleanup
                init = form.string(record)
                kind = record.u()
                if kind == 2 and init:
                    form.extension_initializers.append(f"gml_Script_{init}")
                for function in form.list_at(record, tag):
                    fn = form.cursor(tag, function)
                    form.string(fn)
                    fn.skip(12)
                    form.string(fn)
    # DAFL is empty apart from padding. GLOB entries, GEN8 room order,
    # and TPAG texture indices are resource IDs.


def read_game(data, source=None):
    form = Form(data)
    read_strings(form)
    general = read_general(form)
    settings = read_options(form)
    read_textures(form)
    read_code(form)
    yyc = not form.codes
    if source is None:
        source = GameSource(Path("data.win"), "gms_loose", size=len(data))
    source = replace(source, bytecode=form.bytecode, yyc=yyc)
    title = general["display_name"] or general["name"] or source.path.stem
    project = Project(source, title, ".".join(map(str, general["version"])), settings,
                      metadata=general)
    project.metadata["layout_version"] = form.version
    project.metadata["timelines"] = list(read_timelines(form))
    project.metadata["sounds"] = {index: form.string(cur) for index, cur in form.entries(b"SOND")}
    project.sprites = list(read_sprites(form))
    project.backgrounds = list(read_backgrounds(form))
    for index, cur in form.entries(b"SCPT"):
        name, code_id = form.string(cur), cur.i()
        if code_id < -1 and form.version >= (2, 3):
            code_id &= 0x7FFFFFFF
        project.scripts.append(Script(index, name, form.gml(code_id), code_id))
    project.objects = list(read_objects(form))
    project.rooms = list(read_rooms(form))
    for tag in form.chunks:
        extra_pointers(form, tag)
    return project, form


def read_source(source):
    return read_game(load_form(source), source)

