"""Command-line entry points for inspection, patches and exports."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import struct
import sys
import zipfile
import zlib

from .cheats import CheatConfig
from .detector import RECOGNIZED_ENGINES, UPX_MESSAGE, detect, is_game_candidate, recognition_message
from .gm8 import exporter as gm8_export
from .gm8 import patcher as gm8_patch
from .gm8.reader import read_game as read_gm8
from .gms import exporter as gms_export
from .gms import patcher as gms_patch
from .gms.reader import read_source as read_gms
from .heuristics import analyze
from .models import FormatError


GROUPS = ("sprites", "backgrounds", "scripts", "objects", "rooms")
FAILURES = (FormatError, OSError, ValueError, struct.error, zlib.error, zipfile.BadZipFile)


def summary(source):
    result = asdict(source)
    result["path"] = str(source.path)
    if source.engine in ("gm80", "gm81"):
        project = read_gm8(source.path.read_bytes(), source)[0]
    elif source.engine.startswith("gms_"):
        project = read_gms(source)[0]
    else:
        return result
    matches = analyze(project)
    result.update(
        name=project.name, version=project.version, yyc=project.source.yyc,
        resources={group: len(getattr(project, group)) for group in GROUPS},
        matches={
            "player_objects": [obj.name for obj in matches.player_objects],
            "kill_scripts": [script.name for script in matches.kill_scripts],
            "kill_events": [{"object": obj.name, "event": event.kind, "subtype": event.subtype}
                            for obj, event in matches.kill_events],
            "save_scripts": [script.name for script in matches.save_scripts],
            "world_objects": [obj.name for obj in matches.world_objects],
        },
    )
    if project.source.yyc:
        result["patch"] = "YYC 无 VM 字节码，可查看与导出资源"
    return result


def print_summary(result, as_json=False):
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    name = result.get("name", Path(result["path"]).name)
    status = [result["engine"]]
    if result["bytecode"] is not None:
        status.append(f"v{result['bytecode']} {'YYC' if result['yyc'] else 'VM'}")
    if result["upx"]:
        status.append("UPX")
    if result["protection"] and result["protection"] not in status:
        status.append(result["protection"])
    print(f"{name} [{' | '.join(status)}]")
    if "resources" in result:
        print("  " + "  ".join(f"{key}={count}" for key, count in result["resources"].items()))
        for key, matches in result["matches"].items():
            if matches:
                names = [f"{e['object']} Collision {e['subtype']}" for e in matches] if key == "kill_events" else matches
                print(f"  {key} {'、'.join(names)}")
    if "patch" in result:
        print(f"  {result['patch']}")
    if result["engine"] == "mmf2":
        print("  Clickteam Multimedia Fusion 2（非 GameMaker）")
    elif result["engine"] in RECOGNIZED_ENGINES:
        print(f"  {recognition_message(result['engine'])}")
    elif result["engine"] == "unknown" and result["upx"]:
        print(f"  {UPX_MESSAGE}")


def batch(directory, limit):
    if not directory.is_dir():
        raise FormatError("batch-test 需要目录")
    candidates = sorted(directory.iterdir(), key=lambda path: path.name.casefold())
    if any(p.is_file() and p.name.casefold() == "data.win" for p in candidates):
        candidates = [directory]
    else:
        candidates = [p for p in candidates if p.is_dir() or is_game_candidate(p)]
    tested, rejected = 0, 0
    seen = set()
    for path in candidates:
        if limit is not None and tested >= limit:
            break
        try:
            source = detect(path)
            if source.path in seen:
                continue
            seen.add(source.path)
            result = summary(source)
            print_summary(result)
            rejected += result["engine"] == "unknown"
        except FAILURES as error:
            print(f"{path.name} 解析失败，{error}", file=sys.stderr)
            rejected += 1
        tested += 1
    print(f"共检查 {tested} 项，{rejected} 项未识别或解析失败")
    return int(bool(rejected))


def parser():
    root = argparse.ArgumentParser(prog="python -m iwtoolkit", description="I Wanna GameMaker 工具")
    commands = root.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect", help="识别引擎、资源和玩家/死亡事件")
    inspect.add_argument("path", type=Path)
    inspect.add_argument("--json", action="store_true")
    patch = commands.add_parser("patch", help="在输出目录生成游戏补丁")
    patch.add_argument("path", type=Path)
    patch.add_argument("--out", required=True, type=Path)
    patch.add_argument("--god", type=int, choices=(0, 1), default=1)
    patch.add_argument("--tp", choices=("middle", "ctrl_left", "right"), default="middle")
    patch.add_argument("--inf-jump", type=int, choices=(0, 1), default=0)
    patch.add_argument("--reveal", type=int, choices=(0, 1), default=0)
    patch.add_argument("--copy-aux", action="store_true", help="复制 GM8 原目录的辅助文件")
    patch.add_argument("--use-save-script", action="store_true", help="GM8 的 F7 同时调用识别到的存档脚本")
    export = commands.add_parser("export", help="导出工程文件或结构化资产")
    export.add_argument("path", type=Path)
    export.add_argument("--out", required=True, type=Path)
    export.add_argument("--format", choices=("auto", "gm81", "gmx", "folder"), default="auto")
    bat = commands.add_parser("batch-test", help="批量识别并解析目录中的游戏")
    bat.add_argument("path", type=Path)
    bat.add_argument("--limit", type=int)
    serve = commands.add_parser("serve", help="打开本地 Web 工作台")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--no-browser", action="store_true")
    return root


def main(argv=None):
    root = parser()
    opts = root.parse_args(argv)
    if opts.command == "batch-test" and opts.limit is not None and opts.limit < 0:
        root.error("--limit 必须大于等于 0")
    try:
        if opts.command == "serve":
            from .web.server import serve

            serve(opts.host, opts.port, open_browser=not opts.no_browser)
            return 0
        if opts.command == "batch-test":
            return batch(opts.path, opts.limit)
        source = detect(opts.path)
        if opts.command == "inspect":
            print_summary(summary(source), opts.json)
            return 0
        gm8 = source.engine in ("gm80", "gm81")
        if not (gm8 or source.engine.startswith("gms_")):
            raise FormatError(f"无法处理引擎 {source.engine}")
        if opts.command == "patch":
            config = CheatConfig(bool(opts.god), opts.tp, bool(opts.inf_jump), bool(opts.reveal),
                                 opts.use_save_script)
            result = (gm8_patch.patch_game(source, opts.out, config, opts.copy_aux) if gm8
                      else gms_patch.patch_game(source, opts.out, config))
        else:
            exporter = gm8_export if gm8 else gms_export
            result = exporter.export_game(source, opts.out, opts.format)
        print(result)
        return 0
    except FAILURES as error:
        print(f"错误：{error}", file=sys.stderr)
        return 1

