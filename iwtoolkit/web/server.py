"""Serve the local workbench and its GameMaker resource API."""

from collections import OrderedDict
from concurrent.futures import Future
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import ipaddress
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
from tempfile import NamedTemporaryFile, gettempdir
from threading import Lock, Thread
from urllib.parse import parse_qs, unquote, urlsplit
import webbrowser
import zipfile
import zlib

from ..cheats import (
    DEFAULT_PAUSE_KEY, PAUSE_KEYS, CheatConfig, InputSettings, assess_patch_safety, minimal_config, override_matches,
)
from ..hotkeys import key_name
from ..detector import RECOGNIZED_ENGINES, UPX_MESSAGE, WIN_NAMES, detect, is_game_candidate, recognition_message
from ..gm8 import exporter as gm8_export, opengmk, patcher as gm8_patch
from ..gm8.reader import read_game as read_gm8
from ..gms import exporter as gms_export, patcher as gms_patch
from ..gms.reader import read_source as read_gms
from ..heuristics import analyze
from ..models import FormatError, ROOT, asset_path, replace_file, workspace_temp


STATIC = ((Path(sys._MEIPASS) / "iwtoolkit" / "web" / "static")
          if getattr(sys, "frozen", False)
          else Path(__file__).with_name("static"))
SAMPLES = ROOT / "_samples"
OUTPUT = ROOT / "output"
GM8 = ("gm80", "gm81")
GROUPS = ("sprites", "backgrounds", "scripts", "objects", "rooms")
RESOURCES = re.compile(r"/api/(room|object|script)/([0-9]+)|/api/(sprite|background)/([0-9]+)\.png")
STATIC_TYPES = {
    "index.html": "text/html; charset=utf-8",
    "style.css": "text/css; charset=utf-8",
    "app.js": "text/javascript; charset=utf-8",
    "art/hero_poster.png": "image/png",
    "art/app_icon.png": "image/png",
    "art/app_icon.ico": "image/x-icon",
}
READ_ERRORS = (FormatError, ValueError, struct.error, zlib.error, zipfile.BadZipFile)
LOGGER = logging.getLogger(__name__)


class RequestError(Exception):
    def __init__(self, message, status=HTTPStatus.BAD_REQUEST):
        super().__init__(message)
        self.status = status


def library_dir():
    return SAMPLES if SAMPLES.is_dir() else ROOT


def local_path(value):
    if not isinstance(value, str) or not value.strip():
        raise RequestError("请提供本地路径")
    return Path(value).expanduser().resolve(strict=True)


def directory(value):
    path = local_path(value)
    if not path.is_dir():
        raise RequestError("请选择一个本地目录")
    return path


def browse(path):
    folders, games = [], []
    for item in sorted(path.iterdir(), key=lambda entry: entry.name.casefold()):
        row = {"name": item.name, "path": str(item)}
        if item.is_dir():
            folders.append(row)
        elif item.name.casefold() in WIN_NAMES or item.suffix.casefold() == ".lnk" or is_game_candidate(item):
            if item.is_file():
                games.append(row)
    return {"dir": str(path), "parent": str(path.parent) if path.parent != path else None,
            "directories": folders, "games": games}


def stamp(path):
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_size


class ProjectCache:
    def __init__(self, capacity=3):
        self.capacity = capacity
        self.entries = OrderedDict()
        self.aliases = {}
        self.loading = {}
        self.lock = Lock()

    def get(self, path, source=None):
        # A directory selection also depends on the cached candidate's parent directories.
        with self.lock:
            alias = self.aliases.get(path)
            if alias is not None:
                key, parents = alias
                try:
                    current = stamp(key[0]) == key[1] and all(stamp(p) == s for p, s in parents)
                except FileNotFoundError:
                    current = False
                if current:
                    self.entries.move_to_end(key)
                    return self.entries[key]
                del self.aliases[path]
            key = path, stamp(path)
            if key in self.entries and not path.is_dir():
                self.entries.move_to_end(key)
                return self.entries[key]
            pending = self.loading.get(key)
            if pending is None:
                pending = self.loading[key] = Future()
                leader = True
            else:
                leader = False
        if not leader:
            return pending.result()
        try:
            source = source or detect(path)
            source_key = source.path, stamp(source.path)
            entry = ProjectEntry(source) if source_key == key else self.get(source.path, source)
            if stamp(source.path) != source_key[1] or stamp(path) != key[1]:
                raise RequestError("游戏文件在读取期间发生变化，请重新加载", HTTPStatus.CONFLICT)
            parents = []
            if path != source.path and source.path.is_relative_to(path):
                for parent in source.path.parents:
                    parents.append((parent, stamp(parent)))
                    if parent == path:
                        break
            with self.lock:
                self.entries[source_key] = entry
                self.entries.move_to_end(source_key)
                if path != source.path and path.suffix.casefold() != ".lnk":
                    self.aliases[path] = (source_key, parents)
                while len(self.entries) > self.capacity:
                    evicted, _ = self.entries.popitem(last=False)
                    self.aliases = {p: alias for p, alias in self.aliases.items() if alias[0] != evicted}
            pending.set_result(entry)
            return entry
        except Exception as error:
            pending.set_exception(error)
            raise
        finally:
            with self.lock:
                del self.loading[key]


def indexed(resources):
    return {resource.index: resource for resource in resources}


def event_name(event, objects):
    kind, subtype = event.kind, event.subtype
    label = gm8_export.EVENT_NAMES[kind] if 0 <= kind < len(gm8_export.EVENT_NAMES) else f"Event {kind}"
    if kind == 4:
        other = objects.get(subtype)
        return f"{label} ({other.name if other else f'#{subtype}'})"
    if kind == 3 and subtype in (1, 2):
        return ("Begin Step", "End Step")[subtype - 1]
    if kind in (2, 5, 6, 7, 9, 10, 11) or subtype:
        return f"{label} {subtype}"
    return label


def readable_code(event):
    lines = []
    for action in event.actions:
        if action.code:
            lines.append(action.code)
        elif action.function:
            count = action.details.get("parameter_count", len(action.arguments))
            lines.append(f"{action.function}({', '.join(action.arguments[:count])});")
        elif any(action.arguments):
            lines.append("\n".join(value for value in action.arguments if value))
    return "\n".join(lines)


def room_summary(room):
    return {"index": room.index, "name": room.name, "width": room.width, "height": room.height,
            "instance_count": len(room.instances)}


def object_summary(obj):
    return {"index": obj.index, "name": obj.name, "sprite_index": obj.sprite_index,
            "visible": obj.visible, "tags": sorted(obj.tags)}


def script_summary(script):
    return {"index": script.index, "name": script.name}


def finite(value, default=0):
    return value if math.isfinite(value) else default


class ProjectEntry:
    def __init__(self, source):
        self.source = source
        self.project = self.form = self.matches = None
        self.parsed = None
        self.source_stamp = stamp(source.path)
        self.patch_lock = Lock()
        if source.engine in GM8:
            self.parsed = read_gm8(source.path.read_bytes(), source, lazy=True)
            self.project = self.parsed[0]
        elif source.engine.startswith("gms_"):
            self.project, self.form = read_gms(source)
            self.parsed = self.project, self.form
        if self.project is not None:
            self.source = self.project.source
            self.matches = analyze(self.project)
        self.groups = {group: indexed(getattr(self.project, group, ())) for group in GROUPS}
        self.pngs = {}
        self.image_lock = Lock()

    def patch_game(self, out, config, copy_aux=True):
        with self.patch_lock:
            if stamp(self.source.path) != self.source_stamp:
                raise FormatError("游戏文件已变化，请重新加载后再打补丁")
            if self.source.engine in GM8:
                return gm8_patch.patch_game(self.source, out, config, copy_aux, parsed=self.parsed)
            return gms_patch.patch_game(self.source, out, config, parsed=self.parsed)

    def get(self, group, index):
        try:
            return self.groups[group][index]
        except KeyError:
            raise RequestError(f"找不到索引为 {index} 的资源", HTTPStatus.NOT_FOUND) from None

    def status(self):
        engine = self.source.engine
        if self.project is None and self.source.path.suffix.casefold() in {".zip", ".7z", ".rar"}:
            return "检测到压缩包文件，请先解压后再选择其中的游戏目录或主程序。"
        if self.project is None and self.source.installer:
            return "检测到安装程序，请先运行安装后再选择安装目录中的游戏主程序。"
        if engine == "mmf2":
            return "检测到 Clickteam Multimedia Fusion 2。当前工作台可以识别该引擎。"
        if engine in RECOGNIZED_ENGINES:
            return recognition_message(engine)
        if engine == "unknown" and self.source.upx:
            return UPX_MESSAGE
        if self.project is None:
            return "未识别到支持的游戏容器，请尝试选择游戏主程序或 data.win。"
        if self.source.yyc:
            return gms_patch.YYC_PATCH_MESSAGE
        if engine == "gms_embedded":
            return "此游戏使用内嵌 FORM，可查看房间、代码并导出工程。"
        return gms_patch.unsafe_patch_reason(self.form) if self.form is not None else ""

    def capabilities(self, config=None):
        if self.project is None or self.status():
            return {}
        config = config or CheatConfig()
        matches = (override_matches(self.project, analyze(self.project), config)
                   if any(value is not None for value in (config.player_override, config.kill_override,
                                                          config.save_override)) else self.matches)
        return assess_patch_safety(self.project, matches, config)

    def metadata(self):
        source = asdict(self.source)
        project = self.project
        matches = self.matches
        source.update(
            path=str(self.source.path),
            name=project.name if project else self.source.path.name,
            version=project.version if project else None,
            status=self.status(),
            can_patch=bool(project and not self.status()
                           and (self.form is None or self.form.bytecode in (14, 15, 16, 17))),
            can_export=project is not None,
            capabilities=self.capabilities(),
            resources={group: len(assets) for group, assets in self.groups.items()},
            rooms=[room_summary(room) for room in self.groups["rooms"].values()],
            scripts=[script_summary(script) for script in self.groups["scripts"].values()],
            objects=[object_summary(obj) for obj in self.groups["objects"].values()],
            matches={key: [item.name for item in getattr(matches, key, ())]
                     for key in ("player_objects", "kill_scripts", "save_scripts", "world_objects")},
        )
        source["matches"]["kill_events"] = [
            {"object": obj.name, "object_index": obj.index, "kind": event.kind,
             "event": event.kind, "subtype": event.subtype,
             "name": event_name(event, self.groups["objects"])}
            for obj, event in (matches.kill_events if matches else ())
        ]
        return source

    def image(self, group, index):
        asset = self.get(group, index)
        key = group, index
        with self.image_lock:
            if key not in self.pngs:
                frame = next(iter(asset.frames), None) if group == "sprites" else asset.frame
                png = None
                if frame is not None:
                    render = self.form.image if self.form is not None else gm8_export.raster
                    image = render(frame)
                    if image is not None:
                        with image, BytesIO() as target:
                            image.save(target, "PNG")
                            png = target.getvalue()
                self.pngs[key] = png
            return self.pngs[key]

    def room(self, index):
        room = self.get("rooms", index)
        objects = self.groups["objects"]
        sprites = self.groups["sprites"]
        layers = {inst_id: layer for layer in room.layers if layer["type"] == 2
                  for inst_id in layer["instances"]}
        instances = []
        for inst in room.instances:
            obj = objects.get(inst.object_index)
            sprite = sprites.get(obj.sprite_index) if obj else None
            layer = layers.get(inst.id)
            visible = bool(obj and obj.visible and (not layer or layer["visible"]))
            instances.append({
                "id": inst.id, "x": inst.x, "y": inst.y, "scale_x": finite(inst.scale_x, 1),
                "scale_y": finite(inst.scale_y, 1), "rotation": finite(inst.rotation),
                "object_index": inst.object_index, "object_name": obj.name if obj else f"#{inst.object_index}",
                "sprite_index": sprite.index if sprite else -1, "origin_x": sprite.origin_x if sprite else 0,
                "origin_y": sprite.origin_y if sprite else 0, "sprite_w": sprite.width if sprite else 0,
                "sprite_h": sprite.height if sprite else 0, "visible": visible,
                "depth": layer["depth"] if layer else obj.depth if obj else 0,
                "tags": sorted(obj.tags) if obj else [], "creation_code": inst.creation_code,
            })
        backgrounds = [
            {"background_index": bg["background_index"], "visible": bool(bg["visible"]),
             "foreground": bool(bg["foreground"]), "x": bg["x"], "y": bg["y"],
             "tile_h": bool(bg["tile_x"]), "tile_v": bool(bg["tile_y"]), "stretch": bool(bg["stretch"])}
            for bg in room.backgrounds
        ]
        backgrounds.extend(
            {"background_index": -1, "sprite_index": layer["sprite_index"],
             "visible": bool(layer["visible"] and layer["enabled"]), "foreground": bool(layer["foreground"]),
             "x": finite(layer["x"]), "y": finite(layer["y"]), "tile_h": bool(layer["tile_x"]),
             "tile_v": bool(layer["tile_y"]), "stretch": bool(layer["stretch"])}
            for layer in sorted(room.layers, key=lambda layer: -layer["depth"]) if layer["type"] == 1
        )
        tiles = [
            {"x": tile["x"], "y": tile["y"], "bg_index": tile.get("background_index", -1),
             "sprite_index": tile.get("sprite_index", -1), "bg_x": tile["tile_x"], "bg_y": tile["tile_y"],
             "w": tile["width"], "h": tile["height"], "depth": tile["depth"],
             "scale_x": finite(tile.get("scale_x", 1), 1), "scale_y": finite(tile.get("scale_y", 1), 1)}
            for tile in room.tiles
        ]
        # GameMaker stores color as 0xBBGGRR.
        color = room.background_color
        rgb = "#" + "".join(f"{(color >> shift) & 255:02x}" for shift in (0, 8, 16))
        return dict(room_summary(room), speed=room.speed, bg_color=rgb, creation_code=room.creation_code,
                    backgrounds=backgrounds, tiles=tiles,
                    instances=sorted(instances, key=lambda inst: -inst["depth"]))

    def object(self, index):
        obj = self.get("objects", index)
        objects = self.groups["objects"]
        parent = objects.get(obj.parent_index)
        return dict(object_summary(obj), solid=obj.solid, depth=obj.depth, parent_index=obj.parent_index,
                    parent_name=parent.name if parent else None, events=[
                        {"index": i, "name": event_name(event, objects), "kind": event.kind,
                         "subtype": event.subtype, "code": readable_code(event)}
                        for i, event in enumerate(obj.events)
                    ])

    def script(self, index):
        script = self.get("scripts", index)
        return dict(script_summary(script), code=script.code)

    def code_sources(self):
        for script in self.groups["scripts"].values():
            yield {"type": "script", **script_summary(script)}, script.code
        objects = self.groups["objects"]
        for obj in objects.values():
            for i, event in enumerate(obj.events):
                yield {"type": "object", "name": obj.name, "index": obj.index, "event_index": i,
                       "event_name": event_name(event, objects)}, readable_code(event)
        for room in self.groups["rooms"].values():
            yield {"type": "room", "index": room.index, "name": room.name}, room.creation_code
            for inst in room.instances:
                obj = objects.get(inst.object_index)
                yield {"type": "instance", "index": room.index, "instance_id": inst.id, "name": room.name,
                       "object_name": obj.name if obj else f"#{inst.object_index}"}, inst.creation_code

    def search(self, query):
        hits = []
        query = query.strip().casefold()
        if query:
            for source, code in self.code_sources():
                for number, line in enumerate(code.splitlines(), 1):
                    position = line.casefold().find(query)
                    if position < 0:
                        continue
                    start = max(0, position - 60)
                    excerpt = line[start:position + len(query) + 100].strip()
                    hits.append(dict(source, line=number, snippet=("…" if start else "") + excerpt))
                    if len(hits) == 100:
                        return hits
        return hits


def boolean(values, key, default):
    value = values.get(key, default)
    if type(value) is not bool:
        raise RequestError(f"{key} 必须为 true 或 false")
    return value


def selection(value):
    return value is None or type(value) is int or isinstance(value, str)


def cheat_config(body):
    values = body.get("config", {})
    if not isinstance(values, dict):
        raise RequestError("config 必须为 JSON 对象")
    player, kill, save = (values.get(key) for key in ("player_override", "kill_override", "save_override"))
    event_fields = ("object_index", "kind", "subtype")
    if not (selection(player) and selection(save) and
            (selection(kill) or isinstance(kill, dict) and set(kill) == set(event_fields)
             and all(type(kill[key]) is int for key in event_fields))):
        raise RequestError("手动选择请使用资源索引、资源名称或死亡事件标识")
    rf_raw = values.get("rf_interval", 4)
    try:
        rf_interval = max(1, min(60, int(rf_raw)))
    except (TypeError, ValueError):
        rf_interval = 4
    pause = values.get("pause_key", DEFAULT_PAUSE_KEY)
    if type(pause) is not int or (pause and pause not in PAUSE_KEYS):
        raise RequestError("无效的暂停键位")
    try:
        inputs = InputSettings(**values.get("input_settings", {}))
    except (TypeError, ValueError) as exc:
        raise RequestError("无效的键位设置") from exc
    if inputs.conflict(pause):
        raise RequestError("暂停键与其他功能冲突")
    return CheatConfig(
        inputs=inputs, pause_key=pause,
        god=boolean(values, "god_default", True), tp=values.get("teleport_button", "middle"),
        inf_jump=boolean(values, "inf_jump", False), reveal=boolean(values, "reveal", False),
        rapid_fire=boolean(values, "rapid_fire", False), rf_interval=rf_interval,
        hud=boolean(values, "hud", False), use_save_script=boolean(values, "use_save_script", False),
        player_override=player, kill_override=kill, save_override=save,
        safe_minimal=boolean(values, "safe_minimal", False),
    )


def hotkeys(config, gm8):
    def keys(*names):
        return " / ".join(key_name(config.inputs.hotkey(name)) for name in names)

    rows = [(key_name(config.pause_key), "暂停 / 继续"),
            (keys("save", "load", "reroll"), "存档 / 读档 / 重抽随机")]
    if not config.safe_minimal:
        teleport = {"middle": "中键", "ctrl_left": "Ctrl + 左键", "right": "右键"}[config.tp]
        rows.extend([
            (keys("god", "shield"), "切换无敌 / 循环血条上限"),
            (teleport, f"鼠标位置瞬移（{keys('teleport')} 开关）"),
            (keys("jump"), "切换无限跳"),
            (keys("rapid"), "切换长按射击键连射"),
            (keys("reveal"), "切换隐藏机关透视"),
            (keys("slower", "faster"), "减速 / 加速"),
            (keys("normal_speed", "normal_speed_alt"), "恢复原速"),
            (keys("slot_menu"), "游戏内槽位菜单"),
            (keys("hud"), "切换 HUD"),
            (keys("reset_hits", "hits"), "清零受击次数 / 开关受击计次"),
            (keys("timer", "reset_timer"), "开关计时器 / 清零计时"),
            (keys("previous_room", "next_room", "home"), "上一房间 / 下一房间 / 选房起点"),
            (keys("rewind", "forward"), "时间轴进度后退 / 快进"),
            ("F2 / F4", "保留游戏原生重开 / 全屏"),
        ])
    return [{"key": key, "description": description} for key, description in rows]


def output_directory(body, entry, operation, requested):
    value = body.get("out_dir")
    if value is not None and (not isinstance(value, str) or not value.strip()):
        raise RequestError("out_dir 必须为有效的目录路径")
    protected = [entry.source.path.parent.resolve()]
    if SAMPLES.is_dir():
        protected.append(SAMPLES.resolve())
    if requested.is_dir():
        protected.append(requested.resolve())
    if value is not None:
        path = Path(value).expanduser().resolve()
        if any(path.is_relative_to(root) or root.is_relative_to(path) for root in protected):
            raise RequestError("输出目录不能与原游戏目录重合")
    else:
        name = asset_path(entry.project.name or entry.source.path.stem)
        path = (OUTPUT / operation / name).resolve()
        if any(path.is_relative_to(root) or root.is_relative_to(path) for root in protected):
            fallback = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "iwanna_tool_output"
            path = (fallback / operation / name).resolve()
        if operation in ("full", "full-minimal", "patched"):
            path = path / opengmk.game_directory_name(entry.source.path)
        if operation in ("full", "full-minimal", "patched") and not str(path).isascii():
            path = _ascii_patch_directory(path, entry.source.path, operation, protected)
    if path.exists() and not path.is_dir():
        raise RequestError("输出路径必须为目录")
    return path


def _ascii_patch_directory(default, source, operation, protected):
    relative = Path("iwanna_patched") / operation / opengmk.game_directory_name(source)
    roots = [default.anchor, os.environ.get("PUBLIC"), os.environ.get("LOCALAPPDATA"), gettempdir()]
    candidates = {}
    for root in filter(None, roots):
        path = Path(root) / relative
        if not path.is_absolute() or not str(path).isascii():
            continue
        try:
            if path.resolve() != path or any(
                path.is_relative_to(parent) or parent.is_relative_to(path) for parent in protected
            ):
                continue
            candidates[path] = path.is_dir()
        except OSError:
            continue
    # Reuse an existing directory to keep later launches pointed at its slots.
    for path in sorted(candidates, key=lambda path: not candidates[path]):
        try:
            path.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=path):
                pass
        except OSError:
            continue
        return path
    raise RequestError("找不到可写的纯 ASCII 补丁输出目录")


def publish_files(stage, out, *, preserve_existing_aux=False):
    plan = []
    for path in stage.rglob("*"):
        target = out / path.relative_to(stage)
        if target.resolve() != target or target.is_symlink() or target.is_junction():
            raise RequestError(f"输出目录包含重定向路径：{target}")
        if target.exists() and target.is_dir() != path.is_dir():
            raise RequestError(f"输出路径与现有文件类型冲突：{target}")
        plan.append((path, target))
    has_gms_payload = any(
        path.is_file() and path.name.casefold() in (*WIN_NAMES, "game.unx", "game.ios")
        for path, _ in plan
    )
    out.mkdir(parents=True, exist_ok=True)
    for path, target in plan:
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            low = target.name.casefold()
            is_patched_payload = (
                low.endswith("_iwmod.exe")
                or low in (*WIN_NAMES, "game.unx", "game.ios")
                or (has_gms_payload and low == "options.ini")
            )
            if not is_patched_payload and target.is_file():
                if preserve_existing_aux:
                    continue
                try:
                    st_src, st_dst = path.stat(), target.stat()
                    if st_src.st_size == st_dst.st_size and int(st_src.st_mtime) == int(st_dst.st_mtime):
                        continue
                except OSError:
                    pass
            replace_file(target, path)


def publish_patch(stage, out, entry):
    publish_files(stage, out, preserve_existing_aux=True)
    # ASCII fallback directories are already source-scoped. For old name-only output,
    # carry forward classic slots that include the source's saved identity.
    if (entry.source.engine not in GM8
            or out.name != opengmk.game_directory_name(entry.source.path)
            or out.parent.name != asset_path(entry.project.name or entry.source.path.stem)):
        return
    legacy = out.parent / "iw_sl"
    if not legacy.is_dir() or legacy.resolve() != legacy:
        return
    identity = zlib.crc32(entry.parsed[1])
    slots = out / "iw_sl"
    if slots.resolve() != slots:
        raise FormatError("槽位目录不能使用重定向路径")
    for path in legacy.glob("s*.txt"):
        match = re.fullmatch(r"s([1-9]\d?)\.txt", path.name)
        if path.is_symlink() or not match or int(match[1]) > 50:
            continue
        try:
            with path.open(encoding="ascii") as stream:
                line = ""
                for _ in range(7):
                    line = stream.readline(256)
            fields = line.split()
            if len(fields) != 4 or int(fields[3]) & 0xFFFFFFFF != identity:
                continue
        except (OSError, ValueError):
            continue
        slots.mkdir(exist_ok=True)
        for old in (path, path.with_suffix(".png")):
            if old.is_file() and not old.is_symlink():
                try:
                    with old.open("rb") as source, (slots / old.name).open("xb") as target:
                        shutil.copyfileobj(source, target)
                except FileExistsError:
                    pass


def gms_runner(data_win, entry):
    names = {entry.source.path.stem.casefold(), entry.project.name.casefold(), data_win.parent.name.casefold()}
    # Packaged builds place the runner next to data.win; ignore bundled utilities.
    candidates = [path for path in data_win.parent.iterdir() if is_game_candidate(path)]
    return max(candidates, key=lambda path: (path.stem.casefold() in names, path.stat().st_size,
                                              path.name.casefold()), default=None)


class WorkbenchServer(ThreadingHTTPServer):
    def __init__(self, address=("127.0.0.1", 8765)):
        host, port = address
        host = "127.0.0.1" if host == "localhost" else host
        if ipaddress.IPv4Address(host) not in ipaddress.IPv4Network("127.0.0.0/8"):
            raise ValueError("本地工作台只允许监听 IPv4 回环地址")
        if not 0 <= port <= 65535:
            raise ValueError("端口须在 0 至 65535 之间")
        self.projects = ProjectCache()
        self.output_lock = Lock()
        super().__init__((host, port), Handler)

    @property
    def url(self):
        return f"http://{self.server_address[0]}:{self.server_port}"


class Handler(BaseHTTPRequestHandler):
    server_version = "IWToolkit/2"

    def log_message(self, format, *args):
        LOGGER.debug(format, *args)

    def respond(self, status, body=b"", content_type="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if status != HTTPStatus.NO_CONTENT:
            self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def json(self, value, status=HTTPStatus.OK):
        self.respond(status, json.dumps(value, ensure_ascii=False).encode("utf-8"),
                     "application/json; charset=utf-8")

    def body(self):
        if self.headers.get_content_type() != "application/json":
            raise RequestError("请求正文须为 application/json", HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 65536:
                raise RequestError("JSON 正文长度须在 1 至 65536 字节之间")
            result = json.loads(self.rfile.read(length))
        except ValueError as error:
            raise RequestError("请求正文不是有效的 JSON") from error
        if not isinstance(result, dict):
            raise RequestError("请求正文须为 JSON 对象")
        return result

    def do_GET(self):
        self.dispatch(False)

    def do_POST(self):
        self.dispatch(True)

    def dispatch(self, post):
        try:
            hosts = {self.server.url.removeprefix("http://"), f"localhost:{self.server.server_port}"}
            host = self.headers.get("Host")
            origin = self.headers.get("Origin")
            if host not in hosts or (origin is not None and origin != f"http://{host}"):
                raise RequestError("仅接受工作台本地页面的请求", HTTPStatus.FORBIDDEN)
            url = urlsplit(self.path)
            route = unquote(url.path)
            if post:
                self.post(route)
            else:
                self.get(route, {key: values[0] for key, values in
                                 parse_qs(url.query, keep_blank_values=True).items()})
        except RequestError as error:
            self.json({"error": str(error)}, error.status)
        except FileNotFoundError:
            self.json({"error": "找不到指定的本地文件或目录"}, HTTPStatus.NOT_FOUND)
        except PermissionError:
            self.json({"error": "当前账户无法访问指定路径"}, HTTPStatus.FORBIDDEN)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        except READ_ERRORS as error:
            self.json({"error": str(error)}, HTTPStatus.UNPROCESSABLE_ENTITY)
        except OSError as error:
            self.json({"error": str(error)}, HTTPStatus.INTERNAL_SERVER_ERROR)
        except Exception:
            LOGGER.exception("Workbench request failed")
            self.json({"error": "工作台处理请求时发生内部错误"}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def get(self, route, query):
        if route == "/" or route.startswith("/static/"):
            filename = "index.html" if route == "/" else route.removeprefix("/static/")
            if filename not in STATIC_TYPES:
                raise RequestError("找不到静态资源", HTTPStatus.NOT_FOUND)
            self.respond(HTTPStatus.OK, (STATIC / filename).read_bytes(), STATIC_TYPES[filename])
        elif route == "/api/config":
            self.json({"library_dir": str(library_dir()), "samples_dir": str(SAMPLES), "output_dir": str(OUTPUT)})
        elif route == "/api/browse":
            self.json(browse(directory(query.get("dir"))))
        elif route == "/api/search":
            entry = self.server.projects.get(local_path(query.get("path")))
            self.json({"results": entry.search(query.get("q", ""))})
        elif match := RESOURCES.fullmatch(route):
            entry = self.server.projects.get(local_path(query.get("path")))
            kind, index, image, image_index = match.groups()
            if image:
                png = entry.image(image + "s", int(image_index))
                if png is None:
                    self.respond(HTTPStatus.NO_CONTENT, content_type="image/png")
                else:
                    self.respond(HTTPStatus.OK, png, "image/png")
            else:
                self.json({"room": entry.room, "object": entry.object, "script": entry.script}[kind](int(index)))
        else:
            raise RequestError("找不到接口", HTTPStatus.NOT_FOUND)

    def post(self, route):
        if route not in ("/api/load", "/api/patch", "/api/export", "/api/open-folder"):
            raise RequestError("找不到接口", HTTPStatus.NOT_FOUND)
        body = self.body()
        if route == "/api/open-folder":
            path = directory(body.get("path"))
            os.startfile(str(path), "explore")
            self.json({"path": str(path)})
            return
        requested = local_path(body.get("path"))
        entry = self.server.projects.get(requested)
        if route == "/api/load":
            self.json(entry.metadata())
        elif entry.project is None:
            raise RequestError(entry.status(), HTTPStatus.UNPROCESSABLE_ENTITY)
        elif route == "/api/patch":
            self.json(self.patch(body, entry, requested))
        else:
            self.json(self.export(body, entry, requested))

    def patch(self, body, entry, requested):
        config = cheat_config(body)
        launch = boolean(body, "launch", False)
        copy_aux = boolean(body, "copy_aux", True)
        if entry.status():
            raise RequestError(entry.status(), HTTPStatus.UNPROCESSABLE_ENTITY)
        gm8 = entry.source.engine in GM8
        full_state = gm8 and config.safe_minimal
        out = output_directory(body, entry, "full-minimal" if full_state else "patched", requested)
        with self.server.output_lock, workspace_temp() as temp:
            stage = Path(temp) / "patched"
            if gm8:
                # The shared test library holds independent executables, not game sidecars.
                copy_aux = copy_aux and entry.source.path.parent != SAMPLES.resolve()
                runner = entry.patch_game(stage, config, copy_aux)
                result = runner
            else:
                result = entry.patch_game(stage, config)
                runner = gms_runner(result, entry)
            if launch and runner is None:
                raise RequestError("输出中缺少可启动的 GMS runner", HTTPStatus.UNPROCESSABLE_ENTITY)
            if full_state:
                publish_files(stage, out, preserve_existing_aux=True)
            else:
                publish_patch(stage, out, entry)
            executable = out / runner.relative_to(stage) if runner else None
            if not gm8 and executable is not None:
                gms_patch.repair_gms_runner_pe(executable)
            if launch and full_state:
                slots = out / "iw_sl"
                slots.mkdir(exist_ok=True)
                args = opengmk.launch_args(entry.source.path, executable, slots, pause_key=config.pause_key,
                                             inputs=minimal_config(config).inputs)
                child_env = opengmk.isolated_env(out, slots)
                with (slots / "runner.log").open("wb") as log:
                    subprocess.Popen(args, cwd=executable.parent, env=child_env, stdin=subprocess.DEVNULL,
                                     stdout=log, stderr=subprocess.STDOUT,
                                     creationflags=subprocess.CREATE_NO_WINDOW)
            elif launch:
                if gm8:
                    subprocess.Popen([str(executable)], cwd=executable.parent, env=opengmk.isolated_env(out))
                else:
                    subprocess.Popen([str(executable)], cwd=executable.parent)
        return {"output_dir": str(out), "launch_exe": str(executable) if executable else None,
                "patched_path": str(out / result.relative_to(stage)), "hotkeys": hotkeys(config, gm8),
                "capabilities": entry.capabilities(config)}

    def export(self, body, entry, requested):
        format = body.get("format", "auto")
        if format not in ("auto", "gm81", "gmk", "gmx", "folder"):
            raise RequestError("请选择 auto、gm81、gmk、gmx 或 folder")
        gm8 = entry.source.engine in GM8
        if format == "gmk":
            if entry.source.engine != "gm80":
                raise RequestError("GMK 格式适用于 GM8.0 游戏，请选择该引擎支持的导出格式",
                                   HTTPStatus.UNPROCESSABLE_ENTITY)
            format = "auto"
        out = output_directory(body, entry, "exported", requested)
        exporter = gm8_export if gm8 else gms_export
        with self.server.output_lock, workspace_temp() as temp:
            stage = Path(temp) / "exported"
            result = exporter.export_game(entry.source, stage, format)
            publish_files(stage, out)
        return {"output_path": str(out / result.relative_to(stage)), "output_dir": str(out),
                "stats": {key: len(entry.groups[key]) for key in ("rooms", "objects", "scripts", "sprites")}}


def serve(host="127.0.0.1", port=8765, *, open_browser=True):
    with WorkbenchServer((host, port)) as server:
        print(f"I Wanna 工作台 · {server.url}", flush=True)
        if open_browser:
            Thread(target=webbrowser.open, args=(server.url,), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass

