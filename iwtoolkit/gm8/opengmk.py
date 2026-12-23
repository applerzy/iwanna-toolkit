"""Launch the bundled GM8 runner against a patched copy."""

from hashlib import file_digest, sha256
import os
from pathlib import Path
import re
import sys

from ..cheats import DEFAULT_PAUSE_KEY, InputSettings
from ..hotkeys import DEFAULT_KEYS, SHIFT, SNAPSHOT_KEYS, shift_keys
from ..models import FormatError


def runner_path() -> Path:
    package = Path(sys._MEIPASS) / "iwtoolkit" / "gm8" if getattr(sys, "frozen", False) else Path(__file__).parent
    return package / "runner" / "gm8emulator.exe"


def diagnose_runner_log(log_path: Path, exit_code: int) -> str:
    """Return the relevant game message, failure and DLL fallback from a runner log."""
    try:
        with Path(log_path).open("rb") as stream:
            length = stream.seek(0, 2)
            stream.seek(max(0, length - 64 * 1024))
            if length > 64 * 1024:
                stream.readline()
            lines = stream.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        lines = []

    def unescape(text):
        escapes = {"n": "\n", "r": "\r", "0": "\0", "\\": "\\"}
        return re.sub(r"\\([nr0\\])", lambda match: escapes[match[1]], text)

    message = error = ""
    ended = False
    dlls = {}
    compatibility = set()
    for line in lines:
        if line.startswith("[GAME_MESSAGE] "):
            message = unescape(line.partition(" text=")[2])
        elif line.startswith("[GAME_END]"):
            ended = True
        elif line.startswith("[GML_ERROR] "):
            header, _, text = line.partition(" text=")
            if "abort=false" not in header or not error:
                error = unescape(text)
        elif line.startswith("[EXT_DLL_STUB] "):
            dll = unescape(line.split(" dll=", 1)[-1] if " dll=" in line else line.split("] ", 1)[-1])
            if dll:
                dlls.setdefault(dll.casefold(), dll)
        elif match := re.match(r"\[GML_COMPAT\] api=(\w+)", line):
            compatibility.add(match[1])
        elif line.startswith(("Runtime error:", "Failed to launch game:", "failed to load ")):
            error = line

    if error:
        reason = f"游戏脚本或运行器报错：{error}"
    elif ended and message:
        reason = f"游戏主动弹出提示并退出：{message}"
    elif ended:
        reason = "游戏主动结束了运行。"
    elif message:
        reason = f"游戏退出前显示的提示：{message}"
    else:
        reason = f"游戏进程已退出（退出码 {exit_code}）。"
    if dlls:
        reason += "\n以下外置 DLL 暂未加载：{}。依赖它的音乐或其他功能可能不可用。".format("、".join(dlls.values()))
    if compatibility:
        names = sorted(compatibility)
        suffix = f"等 {len(names)} 项" if len(names) > 5 else ""
        reason += f"\n以下 GML 接口使用了兼容默认值：{'、'.join(names[:5])}{suffix}。"
    return reason


def game_directory_name(source: Path) -> str:
    return sha256(str(source.resolve()).casefold().encode("utf-8")).hexdigest()[:16]


def launch_args(source: Path, executable: Path, slots: Path, start_slot: int | None = None,
                *, pause_key: int = DEFAULT_PAUSE_KEY, inputs: InputSettings = InputSettings()) -> list[str]:
    runner = runner_path()
    if not runner.is_file():
        raise FormatError("缺少完整回档运行器")
    with source.open("rb") as game:
        identity = file_digest(game, "sha256").hexdigest()
    args = [str(runner), str(executable), "--practice-dir", str(slots), "--practice-game", identity,
            "--practice-pause-key", str(pause_key)]
    snapshots = {name: inputs.hotkey(name) for name in SNAPSHOT_KEYS}
    for name, key in snapshots.items():
        if key != DEFAULT_KEYS[name]:
            args.extend((f"--practice-{name}-key", str(key)))
    # Tell the runner when a GML Shift shortcut owns the same base key.
    # Whole-game snapshots do not use the GML slot menu.
    shared = shift_keys(inputs).intersection((*snapshots.values(), pause_key))
    native = {key & 255 for key in (*snapshots.values(), inputs.hotkey("slot_menu")) if key & SHIFT}
    if shifted := sorted(shared - native):
        args.extend(("--practice-shift-keys", ",".join(map(str, shifted))))
    if start_slot is not None:
        if type(start_slot) is not int or not 1 <= start_slot <= 50:
            raise FormatError("槽位须为 1–50")
        if not (slots / f"s{start_slot}.bin").is_file():
            raise FormatError(f"槽位 #{start_slot} 没有完整存档")
        args.extend(("--practice-slot", str(start_slot)))
    return args


def isolated_env(out_dir: Path, slots_dir: Path | None = None, *, base_env=None) -> dict[str, str]:
    """Return a child environment that isolates GM8 AppData and OpenGMK registry writes."""
    env = dict(os.environ if base_env is None else base_env)
    appdata_root = Path(out_dir) / "iw_appdata"
    local_dir = appdata_root / "Local"
    roaming_dir = appdata_root / "Roaming"
    local_dir.mkdir(parents=True, exist_ok=True)
    roaming_dir.mkdir(parents=True, exist_ok=True)
    env["LOCALAPPDATA"] = str(local_dir)
    env["APPDATA"] = str(roaming_dir)
    env["XDG_DATA_HOME"] = str(local_dir)
    if slots_dir is not None:
        slots = Path(slots_dir)
        slots.mkdir(parents=True, exist_ok=True)
        env["OPENGMK_REG_FILE"] = str(slots / "gm8_registry.tsv")
    return env
