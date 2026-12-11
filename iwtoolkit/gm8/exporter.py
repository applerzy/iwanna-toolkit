"""Write GMK/GM81 project records and a readable asset directory."""

from dataclasses import asdict
import struct
import zlib

from PIL import Image

from ..heuristics import analyze
from ..models import Cursor, FormatError, asset_names, asset_path, output_path, pack, pascal, write_json
from .reader import ASSET_GROUPS, SETTINGS_HEAD, SETTINGS_TAIL, asset_data, read_game


STAMP = bytes(8)
RESOURCE_TREE = (
    ("Sprites", "sprites", 2), ("Sounds", "sounds", 3), ("Backgrounds", "backgrounds", 6),
    ("Paths", "paths", 8), ("Scripts", "scripts", 7), ("Fonts", "fonts", 9),
    ("Time Lines", "timelines", 12), ("Objects", "objects", 1), ("Rooms", "rooms", 4),
)
EVENT_NAMES = ("Create", "Destroy", "Alarm", "Step", "Collision", "Keyboard", "Mouse",
               "Other", "Draw", "Key Press", "Key Release", "Trigger", "Clean Up",
               "Gesture", "Pre Create")


def raster(frame):
    if not frame.bgra or not frame.width or not frame.height:
        return None
    return Image.frombytes("RGBA", (frame.width, frame.height), frame.bgra, "raw", "BGRA")


def write_folder(project, out, image=raster, gmx=False):
    analyze(project)
    groups = ("scripts", "objects", "rooms", "sprites", "backgrounds")
    names = {g: asset_names(getattr(project, g)) for g in groups}
    files = {g: {} for g in groups}
    for group in groups:
        output_path(out / group).mkdir(parents=True, exist_ok=True)
    for asset in project.scripts:
        if not project.source.yyc:
            rel = f"scripts/{names['scripts'][asset.index]}.gml"
            output_path(out / rel).write_text(asset.code, encoding="utf-8", newline="\n")
            files["scripts"][asset.index] = rel
    for obj in project.objects:
        lines = [obj.name, f"sprite_index={obj.sprite_index} parent_index={obj.parent_index}",
                 f"solid={int(obj.solid)} visible={int(obj.visible)} depth={obj.depth}",
                 " ".join(sorted(obj.tags))]
        for event in obj.events:
            name = EVENT_NAMES[event.kind] if event.kind < len(EVENT_NAMES) else str(event.kind)
            lines.extend(("", f"[{name} {event.subtype}]"))
            for action in event.actions:
                detail = action.details
                lines.append(f"// Action {detail.get('library', 0)}.{detail.get('id', 0)}"
                             + (f" | CODE {action.code_id}" if action.code_id >= 0 else ""))
                if action.code:
                    lines.append(action.code)
                elif action.function:
                    count = detail.get("parameter_count", len(action.arguments))
                    lines.append(f"{action.function}({', '.join(action.arguments[:count])});")
                elif any(action.arguments):
                    lines.extend(value for value in action.arguments if value)
        rel = f"objects/{names['objects'][obj.index]}.txt"
        output_path(out / rel).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        files["objects"][obj.index] = rel
    for room in project.rooms:
        path = f"rooms/{names['rooms'][room.index]}.json"
        write_json(output_path(out / path), asdict(room))
        files["rooms"][room.index] = path
    for group in ("sprites", "backgrounds"):
        folder = group + ("/images" if gmx else "")
        output_path(out / folder).mkdir(exist_ok=True)
        for asset in getattr(project, group):
            relpaths = {}
            for n, frame in enumerate(asset.frames if group == "sprites" else (asset.frame,)):
                result = image(frame)
                if result is None:
                    continue
                base = names[group][asset.index]
                suffix = f"_{n}" if group == "sprites" else ""
                rel = f"{folder}/{base}{suffix}.png"
                result.save(output_path(out / rel))
                relpaths[n] = rel
            files[group][asset.index] = relpaths

    index = {
        "name": project.name, "version": project.version, "engine": project.source.engine,
        "bytecode": project.source.bytecode, "yyc": project.source.yyc,
        "upx": project.source.upx, "protection": project.source.protection,
        "settings": {key: value for key, value in project.settings.items() if not isinstance(value, bytes)},
        "room_order": project.metadata["room_order"],
    }
    for group in groups:
        rows = []
        for asset in getattr(project, group):
            row = {"id": asset.index, "name": asset.name, "file": files[group].get(asset.index)}
            if group == "objects":
                row["tags"] = sorted(asset.tags)
            elif group == "sprites":
                row.update(width=asset.width, height=asset.height, origin_x=asset.origin_x,
                           origin_y=asset.origin_y, frame_count=len(asset.frames))
            elif group == "backgrounds":
                row.update(width=asset.frame.width, height=asset.frame.height)
            rows.append(row)
        index[group] = rows
    write_json(output_path(out / "project.json"), index)
    return names, files


def compressed(data):
    return pascal(zlib.compress(data))


def write_settings(settings, version, ico):
    head = dict(settings)
    head["vertex_sync"] = int(settings["vsync"]) | (128 if version == 810 and settings["force_cpu_render"] else 0)
    head["error_flags"] = (int(settings["zero_uninitialized_vars"])
                           | (2 if version == 810 and settings["error_on_uninitialized_args"] else 0))
    result = bytearray(pack(*(head[key] for key in SETTINGS_HEAD)))
    if settings["loading_bar"] == 2:
        for key in ("back_image", "front_image"):
            image = settings[key]
            result.extend(pack(image is not None))
            if image is not None:
                result.extend(compressed(image))
    image = settings["load_image"]
    result.extend(pack(image is not None))
    if image is not None:
        result.extend(pack(1) + compressed(image))
    result.extend(pack(*(settings[key] for key in SETTINGS_TAIL[:3])))
    result.extend(pascal(ico))
    result.extend(pack(*(head[key] for key in SETTINGS_TAIL[3:])))
    result.extend(pack(0, 0) + STAMP + pack(0, 1, 0, 0, 0, 0, 0, 0, 0) + STAMP)
    return pack(800) + compressed(result)


def read_icon(data):
    """Convert the first RT_GROUP_ICON and its RT_ICON entries to an ICO."""
    from .crypto import pe_sections

    sections = pe_sections(data)
    if b".rsrc" not in sections:
        return b""
    _, _, size, base = sections[b".rsrc"]
    end = min(base + size, len(data))

    def resources(offset):
        cur = Cursor(data, base + offset, end)
        cur.skip(12)
        named, ids = cur.read("HH")
        return [cur.read("II") for _ in range(named + ids)]

    def leaf(offset):
        while offset & 0x80000000:
            children = resources(offset & 0x7FFFFFFF)
            if not children:
                raise FormatError("空 PE 图标资源目录")
            _, offset = children[0]
        cur = Cursor(data, base + offset, end)
        rva, length = cur.read("II")
        for _, address, raw_size, raw_offset in sections.values():
            if address <= rva and rva + length <= address + raw_size:
                return Cursor(data, raw_offset + rva - address).take(length)
        raise FormatError("PE 图标资源不在有效节内")

    root = dict(resources(0))
    if 14 not in root or 3 not in root:
        return b""
    group = Cursor(leaf(root[14]))
    header = group.take(6)
    entries = dict(resources(root[3] & 0x7FFFFFFF))
    directory, images = bytearray(header), bytearray()
    count = struct.unpack_from("<H", header, 4)[0]
    start = 6 + 16 * count
    for _ in range(count):
        metadata = group.take(8)
        _size, icon_id = group.read("IH")
        if icon_id not in entries:
            return b""
        image = leaf(entries[icon_id])
        directory.extend(metadata + pack(len(image), start + len(images)))
        images.extend(image)
    return bytes(directory + images)


def sprite_editor(sprite):
    masks = sprite.details.get("colliders", [])
    if masks:
        left = min(m[2] for m in masks)
        right = max(m[3] for m in masks)
        bottom = max(m[4] for m in masks)
        top = min(m[5] for m in masks)
    else:
        left, right, bottom, top = 31, 0, 0, 31
    shape = sprite.details.get("shape", 0)
    tolerance = 0
    if shape == 0 and masks:
        # Use a rectangle if each stored mask is exactly its bounding box.
        rectangle = True
        opaque_min = 256
        for i, (width, height, x0, x1, y1, y0, bits) in enumerate(masks):
            frame = sprite.frames[min(i, len(sprite.frames) - 1)]
            alpha = frame.bgra[3::4] if (width, height) == (frame.width, frame.height) else b""
            for p, (pixel,) in enumerate(struct.iter_unpack("<I", bits)):
                y, x = divmod(p, width)
                if bool(pixel) != (x0 <= x <= x1 and y0 <= y <= y1):
                    rectangle = False
                if pixel and alpha:
                    opaque_min = min(opaque_min, alpha[p])
            if alpha and i == 0 and len(masks) == 1:
                tolerance = max((a for (b,), a in zip(struct.iter_unpack("<I", bits), alpha) if not b),
                                default=0)
        if rectangle and all(m[2:6] == masks[0][2:6] for m in masks):
            shape = 1
        tolerance = min(tolerance, max(0, opaque_min - 1))

    data = bytearray(pack(800, sprite.origin_x, sprite.origin_y, len(sprite.frames)))
    for frame in sprite.frames:
        data.extend(pack(800, frame.width, frame.height))
        if frame.width and frame.height:
            data.extend(pascal(frame.bgra))
    data.extend(pack(shape, tolerance, sprite.details.get("separate_masks", False),
                     2, left, right, bottom, top))
    return data


def room_editor(cur, engine):
    version = cur.u()
    caption = cur.blob()
    width, height, speed, persistent, color, clear = cur.read("6I")
    data = bytearray(pack(541) + pascal(caption))
    data.extend(pack(width, height, 32, 32, 0, speed, persistent, color,
                     bool(clear) if engine == "gm80" else clear & 1))
    creation_code = cur.blob()
    background_count = cur.count(40)
    backgrounds = pack(background_count) + cur.take(background_count * 40)
    views_enabled = cur.u()
    view_count = cur.count(56)
    views = pack(views_enabled, view_count) + cur.take(view_count * 56)

    inst_count = cur.count(20)
    instances = bytearray(pack(inst_count))
    for _ in range(inst_count):
        instances.extend(cur.take(16))
        code = cur.blob()
        compat = []
        if version >= 810:
            sx, sy, blend = cur.read("ddI")
            if sx != 1:
                compat.append(f"image_xscale = {sx};")
            if sy != 1:
                compat.append(f"image_yscale = {sy};")
            if blend != 0xFFFFFFFF:
                compat.append(f"image_blend = {blend};")
        if version >= 811:
            angle, = cur.read("d")
            if angle:
                compat.append(f"image_angle = {angle};")
        if compat:
            code = ("\n".join(compat) + "\n").encode("ascii") + code
        instances.extend(pascal(code) + pack(0))

    tile_count = cur.count(36)
    tiles = bytearray(pack(tile_count))
    compat = []
    for _ in range(tile_count):
        tile = cur.take(36)
        tiles.extend(tile + pack(0))
        if version >= 810:
            sx, sy, blend = cur.read("ddI")
            tile_id = struct.unpack_from("<i", tile, 32)[0]
            if sx != 1 or sy != 1:
                compat.append(f"tile_set_scale({tile_id}, {sx}, {sy});")
            if blend != 0xFFFFFFFF:
                compat.append(f"tile_set_blend({tile_id}, {blend});")
    if compat:
        creation_code = ("\n".join(compat) + "\n").encode("ascii") + creation_code
    return data + pascal(creation_code) + backgrounds + views + instances + tiles + bytes(56)


def game_project(project, data, version):
    info = project.metadata
    out = bytearray(pack(1234321, version, info["game_id"], *info["guid"]))
    out.extend(write_settings(project.settings, version, read_icon(data)))
    groups = info["groups"]
    out.extend(pack(800, len(info["triggers"])))
    for start, end in info["triggers"]:
        out.extend(data[start:end])
    out.extend(STAMP)
    out.extend(pack(800, len(info["constants"])))
    for name, value in info["constants"]:
        out.extend(pascal(name) + pascal(value))
    out.extend(STAMP)
    names = {}
    sprites = {sprite.index: sprite for sprite in project.sprites}
    for group in ASSET_GROUPS[:-1]:
        blocks = groups[group]
        names[group] = {}
        out.extend(pack(800, len(blocks)))
        for index, (start, end) in enumerate(blocks):
            raw = asset_data(data, (start, end))
            cur = Cursor(raw)
            if not cur.flag():
                out.extend(data[start:end])
                continue
            name = cur.blob()
            names[group][index] = name
            if group == "sprites":
                asset = sprite_editor(sprites[index])
            elif group == "backgrounds":
                asset = raw[cur.pos:cur.pos + 4] + pack(0, 16, 16, 0, 0, 0, 0) + raw[cur.pos + 4:]
            elif group == "paths":
                asset = raw[cur.pos:cur.pos + 16] + pack(-1, 16, 16) + raw[cur.pos + 16:]
            elif group == "fonts":
                start_font = cur.pos
                cur.skip(4)
                cur.skip(cur.u())
                cur.skip(20)
                asset = raw[start_font:cur.pos]
            elif group == "rooms":
                asset = room_editor(cur, project.source.engine)
            else:
                asset = raw[cur.pos:]
            out.extend(compressed(pack(1) + pascal(name) + STAMP + asset))

    out.extend(pack(info["last_instance_id"], info["last_tile_id"]))
    out.extend(pack(800, len(groups["included_files"])))
    for block in groups["included_files"]:
        out.extend(compressed(STAMP + asset_data(data, block)))
    out.extend(pack(700, len(info["extensions"])))
    for extension in info["extensions"]:
        out.extend(pascal(extension["name"]))

    help_data = info["help"]
    cur = Cursor(help_data, 8)
    cur.skip(cur.u())
    cut = cur.pos + 32
    out.extend(pack(800) + compressed(help_data[:cut] + STAMP + help_data[cut:]))
    out.extend(pack(500, len(info["library"])))
    for code in info["library"]:
        out.extend(pascal(code))
    out.extend(pack(700, len(info["room_order"]), *info["room_order"]))
    for title, group, kind in RESOURCE_TREE:
        items = names[group]
        ordered = ([(idx, items[idx]) for idx in info["room_order"] if idx in items]
                   if group == "rooms" else list(items.items()))
        if group == "rooms":
            existing = {idx for idx, _ in ordered}
            ordered.extend((idx, name) for idx, name in items.items() if idx not in existing)
        out.extend(pack(1, kind, 0) + pascal(title) + pack(len(ordered)))
        for i, name in ordered:
            out.extend(pack(3, kind, i) + pascal(name) + pack(0))
    for kind, name in ((10, "Game Information"), (11, "Global Game Settings"), (13, "Extension Packages")):
        out.extend(pack(3, kind, 0) + pascal(name) + pack(0))
    return out


def export_game(source, out, format="auto"):
    if format not in ("auto", "gm81", "folder"):
        raise FormatError("GM8 导出格式须为 auto、gm81 或 folder")
    out = output_path(out)
    project, data, _ = read_game(source.path.read_bytes(), source)
    out.mkdir(parents=True, exist_ok=True)
    result = out / "project.json"
    if format != "folder":
        version = 810 if format == "gm81" or source.engine == "gm81" else 800
        suffix = ".gm81" if version == 810 else ".gmk"
        result = output_path(out / (asset_path(project.name) + suffix))
        result.write_bytes(game_project(project, data, version))
    write_folder(project, out)
    return result

