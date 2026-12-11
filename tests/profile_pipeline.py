"""Time actual load/patch workers without launching runners or enabling cProfile.

--bundled-baseline imports toolkit code from the existing PyInstaller archive as
Python modules. The executable itself is only read as an archive, never started.
"""
import argparse
import importlib.abc
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--bundled-baseline", action="store_true")
    args = parser.parse_args()
    if args.bundled_baseline:
        from PyInstaller.archive.readers import CArchiveReader
        archive = CArchiveReader(str(next(ROOT.glob("*.exe")))).open_embedded_archive("PYZ.pyz")

        class Baseline(importlib.abc.MetaPathFinder, importlib.abc.Loader):
            def find_spec(self, fullname, path=None, target=None):
                if fullname.startswith("iwtoolkit") and fullname in archive.toc:
                    return importlib.util.spec_from_loader(fullname, self, is_package=bool(archive.toc[fullname][0]))
            def create_module(self, spec): return None
            def exec_module(self, module):
                file = ROOT.joinpath(*module.__name__.split("."))
                module.__file__ = str(file / "__init__.py" if hasattr(module, "__path__") else file.with_suffix(".py"))
                exec(archive.extract(module.__name__), module.__dict__)

        sys.meta_path.insert(0, Baseline())

    from iwtoolkit.cheats import CheatConfig
    from iwtoolkit.detector import detect, load_form
    from iwtoolkit.gm8 import patcher as gm8_patch
    from iwtoolkit.gm8.reader import read_game as read_gm8
    from iwtoolkit.gms import patcher as gms_patch
    from iwtoolkit.gms.reader import read_game as read_gms
    from iwtoolkit.models import workspace_temp
    from iwtoolkit.qt_app.trainer_window import LoadWorker, PatchWorker
    from iwtoolkit.web.server import ProjectCache

    results = {"baseline_archive": args.bundled_baseline, "path": str(args.path), "timings": {}}
    def measure(name, call):
        t = time.perf_counter()
        value = call()
        elapsed = time.perf_counter() - t
        results["timings"][name] = elapsed
        args.out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(name, round(elapsed, 4), flush=True)
        return value

    popen = subprocess.Popen
    def static_process(argv, *a, **kw):
        if not isinstance(argv, (list, tuple)) or Path(argv[0]).name.casefold() != "expand.exe":
            raise AssertionError(f"only CAB extraction is allowed: {argv!r}")
        return popen(argv, *a, **kw)

    with patch.object(subprocess, "Popen", static_process):
        source = measure("detect", lambda: detect(args.path))
        gm8 = source.engine in ("gm80", "gm81")
        raw = measure("read_source_bytes", source.path.read_bytes if gm8 else lambda: load_form(source))
        parsed = measure("read_game", lambda: (
            read_gm8(raw, source, **({} if args.bundled_baseline else {"lazy": True})) if gm8
            else read_gms(raw, source)))
        measure("patch_data", lambda: (gm8_patch if gm8 else gms_patch).patch_data(raw, source, CheatConfig()))
        del parsed, raw
        if not args.bundled_baseline:
            from iwtoolkit.detector import _cab_form
            _cab_form.cache_clear()
        cache = ProjectCache()
        errors = []
        entry = []
        worker = LoadWorker(cache, source.path)
        worker.loaded.connect(lambda value, meta: entry.append(value))
        worker.failed.connect(errors.append)
        measure("LoadWorker.run_cold", worker.run)
        if errors: raise AssertionError(errors)
        measure("LoadWorker.run_warm", worker.run)
        if errors: raise AssertionError(errors)
        with workspace_temp() as tmp:
            patch_worker = PatchWorker(entry[0], CheatConfig(), True, False)
            patch_worker.failed.connect(errors.append)
            with patch("iwtoolkit.qt_app.trainer_window.output_directory", return_value=Path(tmp) / "published"):
                measure("PatchWorker.run_copy_aux_no_launch", patch_worker.run)
            if errors: raise AssertionError(errors)


if __name__ == "__main__":
    main()
