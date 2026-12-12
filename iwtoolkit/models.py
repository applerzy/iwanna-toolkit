from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import sys
import tempfile
import time


ROOT = (Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent.parent)


class FormatError(ValueError):
    """Invalid or unsupported GameMaker input."""


def workspace_temp():
    try:
        return tempfile.TemporaryDirectory(prefix=".iwtoolkit-", dir=ROOT, ignore_cleanup_errors=True)
    except OSError:
        return tempfile.TemporaryDirectory(prefix="iwtoolkit-", ignore_cleanup_errors=True)


def output_path(path):
    path = Path(path).resolve()
    if path.is_relative_to(ROOT / "_samples"):
        raise FormatError("输出路径位于只读样本目录")
    return path


def replace_file(path, contents):
    """Replace an output directory entry safely (handles read-only, Defender scan & running-EXE locks)."""
    path = Path(path)
    if path.is_symlink():
        raise FormatError(f"输出与符号链接重合：{path}")
    path = output_path(path)
    with tempfile.TemporaryDirectory(prefix=".iwtoolkit-write-", dir=path.parent,
                                     ignore_cleanup_errors=True) as staging:
        temp = Path(staging) / path.name
        if isinstance(contents, Path):
            shutil.copy2(contents, temp)
            temp.chmod(temp.stat().st_mode | stat.S_IWRITE)
        else:
            temp.write_bytes(contents)
        if path.exists():
            try:
                path.chmod(path.stat().st_mode | stat.S_IWRITE)
            except OSError:
                pass
        last_err = None
        for delay in (0.0, 0.08, 0.15, 0.25, 0.4, 0.6):
            if delay:
                time.sleep(delay)
            try:
                temp.replace(path)
                return
            except PermissionError as exc:
                last_err = exc
        # On Windows, a running .exe/.dll cannot be overwritten directly,
        # but CAN be renamed aside so the freshly patched file takes its place!
        if path.exists():
            aside = path.with_name(f".iwold_{os.getpid()}_{int(time.time() * 1000)}_{path.name}")
            try:
                path.rename(aside)
            except OSError as exc:
                last_err = exc
            else:
                try:
                    temp.replace(path)
                except OSError as exc:
                    last_err = exc
                    try:
                        aside.rename(path)
                    except OSError as rollback:
                        raise FormatError(f"无法恢复 {path.name}，原文件保存在 {aside}") from rollback
                else:
                    try:
                        aside.unlink()
                    except OSError:
                        pass
                    return
        raise FormatError(
            f"无法写入 {path.name}（旧游戏窗口仍在运行或被杀毒软件占用），请先关闭正在运行的游戏再重试"
        ) from last_err


_AV_BLOCK_WINERRORS = {5, 32, 225, 226}


def _is_companion_worm_exe(directory: Path, name: str, files_lower: set[str]) -> bool:
    """Detect classic Windows companion worm remnants (<Game>Srv.exe <= 512 KiB beside <Game>.exe)."""
    low = name.casefold()
    if not low.endswith("srv.exe") or len(low) <= 7:
        return False
    sibling = low[:-7] + ".exe"
    if sibling not in files_lower:
        return False
    try:
        return (directory / name).stat().st_size <= 512 * 1024
    except OSError:
        return True


def _is_blocked_aux_error(exc: Exception) -> bool:
    if isinstance(exc, PermissionError):
        return True
    if isinstance(exc, OSError) and getattr(exc, "winerror", None) in _AV_BLOCK_WINERRORS:
        return True
    cause = getattr(exc, "__cause__", None)
    if isinstance(cause, PermissionError):
        return True
    if isinstance(cause, OSError) and getattr(cause, "winerror", None) in _AV_BLOCK_WINERRORS:
        return True
    return False


def copy_game_files(source, out, *, exclude=None, original=None, skip_exe=False, skip_blocked=False):
    out = output_path(out)
    for directory, dirs, files in source.walk():
        dirs[:] = [name for name in dirs if not (directory / name).is_junction()]
        target = output_path(out / directory.relative_to(source))
        if not target.is_relative_to(out) or (original and target.is_relative_to(original)):
            raise FormatError(f"辅助文件输出路径超出目标目录：{target}")
        target.mkdir(parents=True, exist_ok=True)
        files_lower = {name.casefold() for name in files}
        for name in files:
            path = directory / name
            if path == exclude or path.is_symlink():
                continue
            if skip_exe and name.casefold().endswith(".exe"):
                continue
            if _is_companion_worm_exe(directory, name, files_lower):
                continue
            dest = target / name
            try:
                replace_file(dest, path)
            except (OSError, FormatError) as exc:
                if skip_blocked and _is_blocked_aux_error(exc):
                    continue
                raise


def decode(data):
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    cp932 = None
    gbk = None
    try:
        cp932 = data.decode("cp932")
    except UnicodeDecodeError:
        pass
    try:
        gbk = data.decode("gbk")
    except UnicodeDecodeError:
        pass
    if cp932 is not None and gbk is not None:
        # Prefer Japanese Shift-JIS when kana characters appear cleanly
        kana = sum(1 for ch in cp932 if "\u3040" <= ch <= "\u30ff")
        if kana >= 2:
            return cp932
        return gbk
    if gbk is not None:
        return gbk
    if cp932 is not None:
        return cp932
    return data.decode("latin1")


def u32(data, pos):
    return struct.unpack_from("<I", data, pos)[0]


def pack(*words):
    return struct.pack(f"<{len(words)}I", *(i & 0xFFFFFFFF for i in words))


def pascal(data):
    if isinstance(data, str):
        data = data.encode()
    return pack(len(data)) + data


class Cursor:
    def __init__(self, data, pos=0, end=None):
        self.data = data
        self.pos = pos
        self.end = len(data) if end is None else end

    def skip(self, size):
        old = self.pos
        self.pos += size
        if size < 0 or old < 0 or self.pos > self.end:
            raise FormatError(f"数据超出范围（偏移 0x{old:X}，长度 {size}）")
        return old

    def take(self, size):
        start = self.skip(size)
        return bytes(self.data[start:self.pos])

    def read(self, fmt):
        fmt = "<" + fmt
        return struct.unpack_from(fmt, self.data, self.skip(struct.calcsize(fmt)))

    def u(self):
        return self.read("I")[0]

    def i(self):
        return self.read("i")[0]

    def flag(self):
        return bool(self.u())

    def blob(self):
        return self.take(self.u())

    def string(self):
        return decode(self.blob())

    def count(self, minimum=4):
        value = self.u()
        if value > (self.end - self.pos) // minimum:
            raise FormatError(f"无效的项目数量 {value}（偏移 0x{self.pos - 4:X}）")
        return value


@dataclass(frozen=True)
class GameSource:
    path: Path
    engine: str = "unknown"
    offset: int = 0
    size: int = 0
    bytecode: int | None = None
    yyc: bool = False
    upx: bool = False
    protection: str | None = None
    member: str | None = None
    installer: bool = False


@dataclass
class Script:
    index: int
    name: str
    code: str
    code_id: int = -1
    block: tuple[int, int] | None = None
    source_offset: int = 0


@dataclass
class Action:
    code: str = ""
    function: str = ""
    arguments: list[str] = field(default_factory=list)
    code_id: int = -1
    raw: bytes = b""
    details: dict = field(default_factory=dict)


@dataclass
class Event:
    kind: int
    subtype: int
    actions: list[Action] = field(default_factory=list)
    count_offset: int = 0


@dataclass
class GameObject:
    index: int
    name: str
    sprite_index: int = -1
    solid: bool = False
    visible: bool = True
    depth: int = 0
    persistent: bool = False
    parent_index: int = -1
    mask_index: int = -1
    events: list[Event] = field(default_factory=list)
    tags: set[str] = field(default_factory=set)
    block: tuple[int, int] | None = None
    event_ends: list[int] = field(default_factory=list)
    physics: dict = field(default_factory=dict)


@dataclass
class Frame:
    width: int
    height: int
    bgra: bytes = b""
    texture_page: int = 0


@dataclass
class Sprite:
    index: int
    name: str
    origin_x: int = 0
    origin_y: int = 0
    frames: list[Frame] = field(default_factory=list)
    width: int = 0
    height: int = 0
    details: dict = field(default_factory=dict)


@dataclass
class Background:
    index: int
    name: str
    frame: Frame
    details: dict = field(default_factory=dict)


@dataclass
class Instance:
    x: int
    y: int
    object_index: int
    id: int
    creation_code: str = ""
    scale_x: float = 1
    scale_y: float = 1
    rotation: float = 0
    blend: int = 0xFFFFFFFF
    creation_code_id: int = -1
    details: dict = field(default_factory=dict)


@dataclass
class Room:
    index: int
    name: str
    caption: str
    width: int
    height: int
    speed: int
    persistent: bool
    background_color: int
    clear_flags: int = 0
    creation_code: str = ""
    backgrounds: list[dict] = field(default_factory=list)
    views: list[dict] = field(default_factory=list)
    instances: list[Instance] = field(default_factory=list)
    tiles: list[dict] = field(default_factory=list)
    layers: list[dict] = field(default_factory=list)
    views_enabled: bool = False
    version: int = 0
    creation_code_id: int = -1
    details: dict = field(default_factory=dict)


@dataclass
class Project:
    source: GameSource
    name: str
    version: str
    settings: dict = field(default_factory=dict)
    sprites: list[Sprite] = field(default_factory=list)
    backgrounds: list[Background] = field(default_factory=list)
    scripts: list[Script] = field(default_factory=list)
    objects: list[GameObject] = field(default_factory=list)
    rooms: list[Room] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)


def asset_path(name):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")[:120]
    if not name or re.fullmatch(
        r"(?i)(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\..*)?", name
    ):
        return "_" + name
    return name


def asset_names(assets):
    names = {}
    used = set()
    for asset in assets:
        base = asset_path(asset.name)
        name = base
        while name.casefold() in used:
            name += f"_{asset.index}"
        names[asset.index] = name
        used.add(name.casefold())
    return names


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

