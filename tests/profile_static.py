"""Offline profiling only: never invokes a GameMaker runner."""

import argparse
import cProfile
import io
import json
from pathlib import Path
import pstats
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from iwtoolkit.cheats import CheatConfig
from iwtoolkit.detector import detect, load_form
from iwtoolkit.gm8 import patcher as gm8_patch
from iwtoolkit.gm8.reader import read_game as read_gm8
from iwtoolkit.gms import patcher as gms_patch
from iwtoolkit.gms.reader import read_game as read_gms
from iwtoolkit.heuristics import analyze, event_code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--patch", action="store_true")
    parser.add_argument("--reference-crypto", action="store_true")
    args = parser.parse_args()
    if args.reference_crypto:
        from iwtoolkit.gm8 import crypto
        crypto._crypto = None
    results = {}

    def measure(name, call):
        profile = cProfile.Profile()
        start = time.perf_counter()
        value = profile.runcall(call)
        elapsed = time.perf_counter() - start
        stream = io.StringIO()
        pstats.Stats(profile, stream=stream).sort_stats("cumulative").print_stats(24)
        results[name] = {"seconds": elapsed, "profile": stream.getvalue()}
        args.out.write_text(json.dumps(results, ensure_ascii=False, indent=2,
                                       default=lambda value: {"bytes": len(value)}), encoding="utf-8")
        print(name, round(elapsed, 3), flush=True)
        return value

    source = measure("detect", lambda: detect(args.path))
    gm8 = source.engine in ("gm80", "gm81")
    raw = measure("read_bytes", source.path.read_bytes) if gm8 else measure("load_form", lambda: load_form(source))
    parsed = measure("read_game", lambda: (read_gm8 if gm8 else read_gms)(raw, source))
    project = parsed[0]
    matches = measure("analyze", lambda: analyze(project))
    results["source"] = {"path": str(source.path), "size": source.path.stat().st_size,
                         "engine": source.engine, "version": project.version,
                         "pro": project.metadata.get("pro"), "settings": project.settings}
    results["assets"] = {name: len(getattr(project, name)) for name in
                         ("sprites", "backgrounds", "objects", "scripts", "rooms")}
    results["matches"] = {name: [obj.name for obj in getattr(matches, name)] for name in
                          ("player_objects", "world_objects", "kill_scripts", "save_scripts")}
    results["events"] = {obj.name: [{"kind": ev.kind, "subtype": ev.subtype,
                                     "code": event_code(ev)} for ev in obj.events]
                         for obj in matches.world_objects + matches.player_objects}
    results["native_scripts"] = {script.name: script.code for script in project.scripts}
    results["rooms"] = [{"index": room.index, "name": room.name, "speed": room.speed,
                         "code": room.creation_code} for room in project.rooms]
    if args.patch:
        measure("patch_data", lambda: (gm8_patch if gm8 else gms_patch).patch_data(raw, source, CheatConfig()))
    args.out.write_text(json.dumps(results, ensure_ascii=False, indent=2,
                                   default=lambda value: {"bytes": len(value)}), encoding="utf-8")


if __name__ == "__main__":
    main()
