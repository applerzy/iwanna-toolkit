"""Write a GameMaker Studio 1.4 GMX project and the shared asset index."""

from pathlib import Path
import re
import xml.etree.ElementTree as ET

from ..gm8.exporter import write_folder
from ..models import FormatError, asset_names, asset_path, output_path, write_json
from .decompiler import disassemble
from .reader import embedded_images, read_source, texture_frame


INVALID_XML = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\uFFFE\uFFFF]")


def value(text):
    return str(-int(text)) if isinstance(text, bool) else INVALID_XML.sub("", str(text))


def element(parent, tag, text=None, **attrs):
    node = ET.SubElement(parent, tag, {key: value(val) for key, val in attrs.items()})
    if text is not None:
        node.text = value(text)
    return node


def fields(parent, values):
    for key, val in values.items():
        element(parent, key, val)


def xml(path, root):
    ET.indent(root)
    ET.ElementTree(root).write(output_path(path), encoding="utf-8", xml_declaration=True)


def sprite_xml(sprite, files):
    node = ET.Element("sprite")
    details = sprite.details
    fields(node, {
        "xorig": sprite.origin_x, "yorig": sprite.origin_y, "yorigin": sprite.origin_y,
        "colkind": 0, "sepmasks": bool(details.get("separate_masks")), "bboxmode": 2,
        "bbox_left": details.get("left", 0), "bbox_right": details.get("right", sprite.width - 1),
        "bbox_top": details.get("top", 0), "bbox_bottom": details.get("bottom", sprite.height - 1),
        "coltolerance": 0, "HTile": 0, "VTile": 0, "For3D": 0,
        "width": sprite.width, "height": sprite.height,
    })
    frames = element(node, "frames")
    for index, file in files.items():
        element(frames, "frame", f"images\\{Path(file).name}", index=index)
    return node


def background_xml(background, files):
    node = ET.Element("background")
    details = background.details
    fields(node, {
        "istileset": bool(details.get("tile_count")), "tilewidth": details.get("tile_width", 16),
        "tileheight": details.get("tile_height", 16), "tilexoff": 0, "tileyoff": 0,
        "tilehsep": 0, "tilevsep": 0, "HTile": 0, "VTile": 0, "For3D": 0,
        "width": background.frame.width, "height": background.frame.height,
        "data": f"images\\{Path(files[0]).name}" if 0 in files else "",
    })
    return node


def object_xml(obj, names):
    node = ET.Element("object")
    objects, sprites = names["objects"], names["sprites"]
    fields(node, {
        "spriteName": sprites.get(obj.sprite_index, "<undefined>"), "solid": obj.solid,
        "visible": obj.visible, "depth": obj.depth, "persistent": obj.persistent,
        "maskName": sprites.get(obj.mask_index, "<undefined>"),
        "parentName": objects.get(obj.parent_index, "<undefined>"),
    })
    events = element(node, "events")
    for event in obj.events:
        event_args = ({"ename": objects.get(event.subtype, "<undefined>")} if event.kind == 4
                      else {"enumb": event.subtype})
        ev = element(events, "event", eventtype=event.kind, **event_args)
        for action in event.actions:
            if not action.code:
                continue
            act = element(ev, "action")
            fields(act, {
                "libid": 1, "id": 603, "kind": 7, "userelative": 0, "useapplyto": -1,
                "isquestion": 0, "exetype": 2, "functionname": "", "codestring": "",
                "whoName": "self", "relative": 0, "isnot": 0,
            })
            argument = element(element(act, "arguments"), "argument")
            fields(argument, {"kind": 1, "string": action.code})
    physics = obj.physics
    mapping = {
        "PhysicsObject": ("enabled", 0), "PhysicsObjectSensor": ("sensor", 0),
        "PhysicsObjectShape": ("shape", 0), "PhysicsObjectDensity": ("density", 0.5),
        "PhysicsObjectRestitution": ("restitution", 0.1), "PhysicsObjectGroup": ("group", 0),
        "PhysicsObjectLinearDamping": ("linear_damping", 0.1),
        "PhysicsObjectAngularDamping": ("angular_damping", 0.1),
        "PhysicsObjectFriction": ("friction", 0.2), "PhysicsObjectAwake": ("awake", 1),
        "PhysicsObjectKinematic": ("kinematic", 0),
    }
    fields(node, {key: physics.get(field, default) for key, (field, default) in mapping.items()})
    points = element(node, "PhysicsShapePoints")
    for x, y in physics.get("vertices", ()):
        element(points, "point", f"{x},{y}")
    return node


def room_xml(room, names):
    node = ET.Element("room")
    objects, backgrounds = names["objects"], names["backgrounds"]
    fields(node, {
        "caption": room.caption, "width": room.width, "height": room.height, "hsnap": 32,
        "vsnap": 32, "isometric": 0, "speed": room.speed, "persistent": room.persistent,
        "colour": room.background_color & 0xFFFFFF, "showcolour": bool(room.clear_flags & 1),
        "code": room.creation_code, "enableViews": room.views_enabled,
        "clearViewBackground": bool(room.details.get("flags", 0) & 2),
        "clearDisplayBuffer": bool(room.details.get("flags", 0) & 4),
    })
    maker = element(node, "makerSettings")
    fields(maker, {"isSet": 0, "w": 0, "h": 0, "showGrid": -1, "showObjects": -1, "showTiles": -1,
                   "showBackgrounds": -1, "showForegrounds": -1, "showViews": 0,
                   "deleteUnderlyingObj": 0, "deleteUnderlyingTiles": 0, "page": 0,
                   "xoffset": 0, "yoffset": 0})

    bgs = element(node, "backgrounds")
    for bg in room.backgrounds:
        element(bgs, "background", name=backgrounds.get(bg["background_index"], ""),
                visible=bool(bg["visible"]), foreground=bool(bg["foreground"]), x=bg["x"], y=bg["y"],
                htiled=bool(bg["tile_x"]), vtiled=bool(bg["tile_y"]), hspeed=bg["hspeed"],
                vspeed=bg["vspeed"], stretch=bool(bg["stretch"]))
    views = element(node, "views")
    for view in room.views:
        element(views, "view", visible=bool(view["visible"]), objName=objects.get(view["object_index"], ""),
                xview=view["x"], yview=view["y"], wview=view["width"], hview=view["height"],
                xport=view["port_x"], yport=view["port_y"], wport=view["port_width"],
                hport=view["port_height"], hborder=view["hborder"], vborder=view["vborder"],
                hspeed=view["hspeed"], vspeed=view["vspeed"])
    instances = element(node, "instances")
    for inst in room.instances:
        element(instances, "instance", objName=objects.get(inst.object_index, "<undefined>"),
                x=inst.x, y=inst.y, name=f"inst_{inst.id:08X}", id=inst.id, locked=0,
                code=inst.creation_code, scaleX=inst.scale_x, scaleY=inst.scale_y,
                colour=inst.blend, rotation=inst.rotation)
    tiles = element(node, "tiles")
    for tile in room.tiles:
        element(tiles, "tile", bgName=backgrounds.get(tile.get("background_index"), ""),
                x=tile["x"], y=tile["y"], w=tile["width"], h=tile["height"], xo=tile["tile_x"],
                yo=tile["tile_y"], id=tile["id"], name=f"tile_{tile['id']:08X}", depth=tile["depth"],
                locked=0, scaleX=tile.get("scale_x", 1), scaleY=tile.get("scale_y", 1),
                colour=tile.get("blend", 0xFFFFFFFF))
    properties = {
        "PhysicsWorld": "physics_world", "PhysicsWorldTop": "physics_top",
        "PhysicsWorldLeft": "physics_left", "PhysicsWorldRight": "physics_right",
        "PhysicsWorldBottom": "physics_bottom", "PhysicsWorldGravityX": "gravity_x",
        "PhysicsWorldGravityY": "gravity_y", "PhysicsWorldPixToMeters": "meters_per_pixel",
    }
    fields(node, {key: room.details.get(field, 0) for key, field in properties.items()})
    return node


def write_gmx(project, out, names, paths):
    root = ET.Element("assets")
    configs = element(root, "Configs", name="configs")
    element(configs, "Config", "Configs\\Default")
    config = ET.Element("Config")
    opts = element(config, "Options")
    fields(opts, {
        "option_gameid": project.metadata["game_id"],
        "option_game_speed": project.rooms[0].speed if project.rooms else 30,
        "option_windows_display_name": project.name,
    })
    config_dir = output_path(out / "Configs")
    config_dir.mkdir(exist_ok=True)
    xml(config_dir / "Default.config.gmx", config)

    constant_values = project.settings.get("constants", ())
    constants = element(root, "constants", number=len(constant_values))
    for name, raw in constant_values:
        element(constants, "constant", raw, name=name)

    groups = (
        ("sprites", "sprite", lambda asset: sprite_xml(asset, paths["sprites"][asset.index])),
        ("backgrounds", "background", lambda asset: background_xml(asset, paths["backgrounds"][asset.index])),
        ("scripts", "script", None), ("objects", "object", lambda asset: object_xml(asset, names)),
        ("rooms", "room", lambda asset: room_xml(asset, names)),
    )
    for group, singular, build in groups:
        container = element(root, group, name=group)
        assets = getattr(project, group)
        if group == "rooms":
            order = {index: i for i, index in enumerate(project.metadata["room_order"])}
            assets = sorted(assets, key=lambda room: order.get(room.index, len(order) + room.index))
        for asset in assets:
            name = names[group][asset.index]
            suffix = ".gml" if singular == "script" else ""
            element(container, singular, f"{group}\\{name}{suffix}")
            if build:
                xml(out / group / f"{name}.{singular}.gmx", build(asset))
    destination = output_path(out / f"{asset_path(project.name)}.project.gmx")
    xml(destination, root)
    return destination


def write_embedded_images(form, out):
    images = list(embedded_images(form))
    if not images:
        return
    folder = output_path(out / "embedded-images")
    folder.mkdir(exist_ok=True)
    index_rows = []
    for index, name, pointer in images:
        image = form.image(texture_frame(form, pointer))
        filename = f"{index:04d}-{asset_path(name)}.png" if image is not None else None
        if filename:
            image.save(output_path(folder / filename))
        index_rows.append({"id": index, "name": name, "file": filename})
    write_json(output_path(folder / "index.json"), index_rows)


def write_audio(form, out):
    sounds = []
    modern_group = form.version >= (1, 0, 0, 1250) or (1, 0, 0, 161) <= form.version < (1, 0, 0, 1000)
    builtin_group = 0 if modern_group else 1
    names = {}
    for index, cur in form.entries(b"SOND"):
        name, flags = form.string(cur), cur.u()
        kind, source_file = form.string(cur), form.string(cur)
        cur.skip(12)  # effects, volume and pitch
        group_field, audio_id = cur.read("ii")
        group = group_field if flags & 0x64 == 0x64 and form.bytecode >= 14 else builtin_group
        if group == builtin_group and audio_id >= 0 and flags & 3:
            names.setdefault(audio_id, name)
        sounds.append({"id": index, "name": name, "format": kind, "source": source_file,
                       "flags": flags, "group": group, "audio_id": audio_id})
    embedded = list(form.entries(b"AUDO"))
    if not (sounds or embedded):
        return
    folder = output_path(out / "sounds")
    folder.mkdir(exist_ok=True)
    files = {}
    for index, cur in embedded:
        data = cur.blob()
        suffix = ".ogg" if data.startswith(b"OggS") else ".bin"
        if data.startswith(b"RIFF") and data[8:12] == b"WAVE":
            suffix = ".wav"
        filename = f"{index:04d}-{asset_path(names.get(index, 'audio'))}{suffix}"
        output_path(folder / filename).write_bytes(data)
        files[index] = filename
    for sound in sounds:
        embedded_sound = sound["group"] == builtin_group and bool(sound["flags"] & 3)
        sound["file"] = files.get(sound["audio_id"]) if embedded_sound else None
    write_json(output_path(folder / "index.json"), {"sounds": sounds, "embedded": files})


def export_game(source, out, format="auto"):
    if format not in ("auto", "gmx", "folder"):
        raise FormatError("GMS 导出格式须为 auto、gmx 或 folder")
    out = output_path(out)
    project, form = read_source(source)
    if project.source.yyc and format == "gmx":
        raise FormatError("YYC 没有可导入 GMX 的 GML 源码，请使用 folder 导出")
    gmx = format == "gmx" or (format == "auto" and not project.source.yyc)
    out.mkdir(parents=True, exist_ok=True)
    names, paths = write_folder(project, out, form.image, gmx)
    write_embedded_images(form, out)
    write_audio(form, out)
    if form.codes and not gmx:
        root = output_path(out / "code")
        root.mkdir(exist_ok=True)
        codes = [code for code in form.codes if code is not None]
        filenames = asset_names(codes)
        for code in codes:
            name = filenames[code.index]
            output_path(root / f"{name}.asm").write_text(
                disassemble(code, form.references) + "\n", encoding="utf-8")
            output_path(root / f"{name}.gml").write_text(form.gml(code.index), encoding="utf-8")
    return write_gmx(project, out, names, paths) if gmx else out / "project.json"

