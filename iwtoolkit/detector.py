"""Find supported containers without executing their runners."""

import ctypes
from dataclasses import replace
from difflib import SequenceMatcher
from functools import lru_cache
from io import BytesIO
from pathlib import Path, PureWindowsPath
import os
import re
import shutil
import subprocess
import zipfile

from .gm8.crypto import Antidec, locate, pe_sections
from .models import Cursor, FormatError, GameSource, output_path, u32, workspace_temp


UNITY_CRASH_HANDLERS = ("UnityCrashHandler64.exe", "UnityCrashHandler32.exe")
HELPERS = {"bGM.exe".casefold(), "7z.exe", "makebackup.exe", "开始游戏.exe", "启动游戏.exe",
           *(name.casefold() for name in UNITY_CRASH_HANDLERS)}
RECOGNIZED_ENGINES = {
    "gm7": "Game Maker 7.0",
    "godot": "Godot", "unity": "Unity", "nwjs": "NW.js / 网页封装", "custom_iw": "非 GameMaker 独立引擎",
}
UPX_MESSAGE = "疑似含 UPX 加壳保护，请尝试选择游戏目录中的其他主程序或 data.win。"

AUXILIARY_EXE = re.compile(
    r"keyconfig|config|controls|settings?|setup|online|score|rank|record|updater|launcher|editor|tool"
    r"|joytokey|antimicro|x360ce|livesplit|autosplit|dxsetup|vcredist|crash|patch|server|client"
)
WIN_NAMES = ("data.win", "game.win")
LINK_HEADER = bytes.fromhex("4c0000000114020000000000c000000000000046")
INSTALLER_MARKERS = (
    b"Inno Setup Setup Data", b"\xef\xbe\xad\xdeNullsoftInst",
    b";!@Install@!UTF-8!", "Inno Setup Setup Data".encode("utf-16le"),
)
MMF2_MAGIC = bytes.fromhex("7777777749874712")
IFF_HEADER = re.compile(rb"FORM....GEN8", re.S)


def recognition_message(engine):
    name = RECOGNIZED_ENGINES[engine]
    if engine in ("gm7", "custom_iw"):
        description = name
    elif engine == "nwjs":
        description = f"{name}引擎（非 GameMaker）"
    else:
        description = f"{name} 引擎（非 GameMaker）"
    return f"检测到 {description}。当前仅做识别提示，暂不支持补丁与解析查看。"


def form_chunks(data, offset=0):
    cur = Cursor(data, offset)
    if cur.take(4) != b"FORM":
        raise FormatError("缺少 FORM 文件头")
    size = cur.u()
    cur.end = cur.pos + size
    if cur.end > len(data):
        raise FormatError("FORM 长度超出文件范围")
    chunks = {}
    while cur.pos < cur.end:
        start = cur.pos
        tag = cur.take(4)
        if tag in chunks or not re.fullmatch(rb"[A-Z0-9]{4}", tag):
            raise FormatError(f"无效的 IFF chunk {tag!r}（偏移 0x{start:X}）")
        length = cur.u()
        payload = cur.skip(length)
        chunks[tag] = (payload, cur.pos)
    if next(iter(chunks), None) != b"GEN8" or chunks[b"GEN8"][1] - chunks[b"GEN8"][0] < 60:
        raise FormatError("FORM 缺少有效的 GEN8")
    return chunks


def gms_source(source, data, offset=0):
    chunks = form_chunks(data, offset)
    code = chunks.get(b"CODE")
    has_code = code is not None and code[1] - code[0] >= 4 and u32(data, code[0]) > 0
    return replace(source, bytecode=data[chunks[b"GEN8"][0] + 1], yyc=not has_code)


def package_name(name):
    path = PureWindowsPath(name)
    if (not path.parts or path.is_absolute() or path.drive or path.root
            or any(part in ("..", ".") or part.rstrip(" .") != part
                   or re.search(r'[<>:"|?*\x00-\x1f]', part)
                   or re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\..*)?", part)
                   for part in path.parts)):
        raise FormatError(f"归档中的路径无效：{name!r}")
    return Path(*path.parts)


def extract_cab(data, offset, size, out):
    # Check every CFFILE name before passing a CAB to Windows expand.exe.
    cur = Cursor(data, offset + u32(data, offset + 16), offset + size)
    count = int.from_bytes(data[offset + 28:offset + 30], "little")
    for _ in range(count):
        cur.skip(15)
        flags = cur.take(1)[0]
        end = data.find(b"\0", cur.pos, cur.end)
        if end == -1:
            raise FormatError("CAB 文件表缺少名称结束符")
        name = cur.take(end - cur.pos).decode("utf-8" if flags & 128 else "mbcs")
        cur.skip(1)
        package_name(name)
    out = output_path(out)
    out.mkdir(parents=True, exist_ok=True)
    with workspace_temp() as tmp:
        cab = Path(tmp) / "payload.cab"
        cab.write_bytes(data[offset:offset + size])
        result = subprocess.run(["expand.exe", str(cab), "-F:*", str(out)],
                                stdin=subprocess.DEVNULL, capture_output=True, check=False, cwd=tmp,
                                env=os.environ | {"TEMP": tmp, "TMP": tmp},
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise FormatError(f"expand.exe 解包失败（退出码 {result.returncode}）")


def find_data_win(directory):
    candidates = (p for p in directory.rglob("*") if p.name.casefold() in WIN_NAMES)
    return next((p for p in sorted(candidates, key=lambda p: WIN_NAMES.index(p.name.casefold()))
                 if p.is_file() and loose_win(p) is not None), None)


def loose_win(path):
    try:
        data = path.read_bytes()
        return gms_source(GameSource(path, "gms_loose", size=len(data)), data)
    except FormatError:
        return None


def shortcut_candidates(data):
    # Shell Link header, optional IDList and LinkInfo, then StringData.
    cur = Cursor(data)
    if cur.take(len(LINK_HEADER)) != LINK_HEADER:
        raise FormatError("无效的 Windows 快捷方式")
    flags = cur.u()
    cur.skip(76 - cur.pos)
    if flags & 1:
        cur.skip(cur.read("H")[0])
    encoding = "mbcs" if os.name == "nt" else "cp1252"
    if flags & 2:
        start = cur.pos
        size = cur.u()
        cur.skip(size - 4)
        info = data[start:cur.pos]
        fields = Cursor(info)
        _, header, kind, _, base, _, suffix = fields.read("7I")
        if not 28 <= header <= size:
            raise FormatError("无效的快捷方式 LinkInfo")
        if kind & 1 and not flags & 0x100:
            def terminated(offset, width):
                if not header <= offset < size:
                    raise FormatError("快捷方式路径偏移无效")
                for end in range(offset, size - width + 1, width):
                    if info[end:end + width] == bytes(width):
                        return info[offset:end].decode("utf-16le" if width == 2 else encoding)
                raise FormatError("快捷方式路径缺少结束符")

            wide_base, wide_suffix = fields.read("2I") if header >= 36 else (0, 0)
            yield (terminated(wide_base or base, 2 if wide_base else 1)
                   + terminated(wide_suffix or suffix, 2 if wide_suffix else 1))
    width = 2 if flags & 0x80 else 1
    if flags & 4:
        cur.skip(cur.read("H")[0] * width)
    if flags & 8:
        yield cur.take(cur.read("H")[0] * width).decode("utf-16le" if width == 2 else encoding)


def local_shortcut_target(path):
    seen = set()
    while path.suffix.casefold() == ".lnk" and path.is_file():
        if path in seen or len(seen) >= 16:
            raise FormatError("Windows 快捷方式引用成环或层级过深")
        seen.add(path)
        with path.open("rb") as stream:
            data = stream.read(1024 * 1024 + 1)
        if len(data) > 1024 * 1024:
            raise FormatError("Windows 快捷方式文件过大")
        try:
            for name in shortcut_candidates(data):
                target = PureWindowsPath(name)
                if (not name or any(re.search(r'[<>:"|?*\x00-\x1f]', part) for part in
                                    (target.parts[1:] if target.anchor else target.parts))
                        or (target.anchor and (not target.is_absolute()
                                               or not re.fullmatch(r"[a-zA-Z]:", target.drive)))):
                    continue
                candidate = Path(os.path.abspath(path.parent / Path(*target.parts)))
                if os.name == "nt":
                    if ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(candidate.anchor)) not in (2, 3, 5, 6):
                        continue
                    # Inspect each component from the drive down before following any redirect.
                    try:
                        if any(parent.lstat().st_file_attributes & 0x400
                               for parent in (*reversed(candidate.parents), candidate)):
                            continue
                    except OSError:
                        continue
                if candidate.is_file() or candidate.is_dir():
                    path = candidate.resolve(strict=True)
                    break
            else:
                raise FormatError("Windows 快捷方式没有可用的本地目标")
        except UnicodeError as error:
            raise FormatError("Windows 快捷方式的路径编码无效") from error
    return path


def embedded_forms(path, data):
    for match in IFF_HEADER.finditer(data):
        pos = match.start()
        size = u32(data, pos + 4) + 8
        try:
            yield gms_source(GameSource(path, "gms_embedded", pos, size), data, pos)
        except FormatError:
            continue


@lru_cache(maxsize=2)
def _cab_form(path, mtime_ns, file_size, offset, size):
    """Share detection's extracted FORM with the immediately following session load."""
    data = path.read_bytes()
    with workspace_temp() as tmp:
        base = Path(tmp) / "extracted"
        extract_cab(data, offset, size, base)
        win = find_data_win(base)
        if win is not None:
            return win.read_bytes(), None
        executables = sorted((p for p in base.rglob("*") if is_game_candidate(p)),
                             key=lambda p: (p.stem.casefold() != path.stem.casefold(),
                                            -p.stat().st_size, str(p.relative_to(base)).casefold()))
        for exe in executables:
            payload = exe.read_bytes()
            if not pe_sections(payload):
                continue
            for embedded in embedded_forms(exe, payload):
                if embedded.yyc:
                    return (payload[embedded.offset:embedded.offset + embedded.size],
                            exe.relative_to(base).as_posix())
        raise FormatError("CAB 中未找到 data.win 或有效的内嵌 YYC 游戏资源")


def load_form(source):
    if source.engine == "gms_cab_sfx":
        stat = source.path.stat()
        return _cab_form(source.path, stat.st_mtime_ns, stat.st_size, source.offset, source.size)[0]
    data = source.path.read_bytes()
    if source.engine == "gms_embedded":
        return data[source.offset:source.offset + source.size]
    if source.engine == "gms_zip_sfx":
        with zipfile.ZipFile(BytesIO(data)) as archive:
            return archive.read(source.member)
    return data


def directory_engine(folder):
    if (folder / "nw.dll").is_file() and (folder / "package.nw").is_file():
        return "nwjs"
    data = folder / "data"
    if data.is_dir() and all((data / name).exists() for name in ("game", "texture", "uv", "sound")):
        return "custom_iw"
    return None


def inspect_file(path):
    data = path.read_bytes()
    if data.startswith(b"FORM"):
        return gms_source(GameSource(path, "gms_loose", size=len(data)), data)
    sections = pe_sections(data)
    if not sections:
        return GameSource(path)
    if b".rsrc" in sections:
        _, _, size, start = sections[b".rsrc"]
        end = min(len(data), start + size)
        pos = data.find(b"MSCF\0\0\0\0", start, end)
        cab = None
        while pos != -1 and pos + 36 <= end:
            length = u32(data, pos + 8)
            if 36 <= length <= end - pos and data[pos + 25] == 1:
                candidate = GameSource(path, "gms_cab_sfx", pos, length)
                try:
                    stat = path.stat()
                    form, member = _cab_form(path, stat.st_mtime_ns, stat.st_size, pos, length)
                    return gms_source(replace(candidate, member=member), form)
                except FormatError as error:
                    cab = error
            pos = data.find(b"MSCF\0\0\0\0", pos + 1, end)
        if cab:
            raise cab
    try:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            for member in archive.namelist():
                if PureWindowsPath(member).name.casefold() in WIN_NAMES:
                    source = GameSource(path, "gms_zip_sfx", member=member)
                    try:
                        return gms_source(source, archive.read(member))
                    except FormatError:
                        continue
    except zipfile.BadZipFile:
        pass
    embedded = next(embedded_forms(path, data), None)
    if embedded is not None:
        return embedded
    overlay = max((start + size for _, _, size, start in sections.values() if size), default=0)
    if data[overlay:overlay + 8] in (MMF2_MAGIC, MMF2_MAGIC[::-1]):
        return GameSource(path, "mmf2", overlay, len(data) - overlay)

    try:
        location = locate(data)
    except FormatError:
        location = None
    if location:
        engine, header, upx = location
        protection = None
        if isinstance(header, Antidec):
            protection = "antidec2"
        elif engine == "gm81":
            protection = "gm81_lazy" if header[1] else "gm81_xor"
        start = header.header if isinstance(header, Antidec) else header[0] if engine == "gm81" else header
        return GameSource(path, engine, start, len(data) - start, upx=upx, protection=protection)
    if path.suffix.casefold() == ".exe":
        # Legacy GM7 Delphi runners put the 1234321 / 700 header after a variable overlay prefix.
        if (overlay and rb"Game Maker\Version 7\Preferences" in data[:overlay]
                and data.find(b"\x91\xd5\x12\x00\xbc\x02\x00\x00", overlay) >= 0):
            return GameSource(path, "gm7")
        if (any(marker in data for marker in INSTALLER_MARKERS)
                or (overlay and data.startswith(b"7z\xbc\xaf\x27\x1c", overlay))):
            return GameSource(path, installer=True)
        for name in WIN_NAMES:
            sibling = path.with_name(name)
            if sibling.is_file() and (found := loose_win(sibling)) is not None:
                return found
        for name in (f"{path.stem}.pck", f"{path.name}.pck"):
            try:
                with path.with_name(name).open("rb") as pack:
                    if pack.read(4) == b"GDPC":
                        return GameSource(path, "godot")
            except OSError:
                continue
        unity_data = path.with_name(f"{path.stem}_Data")
        if (any(path.with_name(name).is_file() for name in ("UnityPlayer.dll", *UNITY_CRASH_HANDLERS))
                or (unity_data.is_dir()
                    and ((unity_data / "globalgamemanagers").is_file()
                         or (unity_data / "data.unity3d").is_file() or (unity_data / "Managed").is_dir()))):
            return GameSource(path, "unity")
        if engine := directory_engine(path.parent):
            return GameSource(path, engine)
    if any(name in sections for name in (b"UPX0", b"UPX1")):
        return GameSource(path, upx=True, protection="UPX")
    return GameSource(path)


def is_game_candidate(path):
    name = path.name.casefold()
    return (path.is_file() and path.suffix.casefold() == ".exe"
            and name not in HELPERS and not re.fullmatch(r"unins\d*\.exe", name))


def detect(path):
    path = local_shortcut_target(Path(path).resolve(strict=True))
    if path.is_file():
        return inspect_file(path)
    def scan_dir(folder, depth):
        candidates = sorted(folder.iterdir(), key=lambda p: p.name.casefold())
        for name in WIN_NAMES:
            for item in candidates:
                if item.name.casefold() == name and item.is_file() and (source := loose_win(item)) is not None:
                    return source, []
        games, helpers = [], []
        for item in candidates:
            if is_game_candidate(item):
                source = inspect_file(item)
                if source.engine != "unknown":
                    games.append((item, source))
                else:
                    helpers.append(source)
        if len(games) == 1:
            return games[0][1], helpers
        if games:
            directory_name = re.sub(r"[\W_]+", "", folder.name.casefold())

            def rank(candidate):
                item, _ = candidate
                stem = item.stem.casefold()
                name = re.sub(r"[\W_]+", "", stem)
                similarity = SequenceMatcher(None, directory_name, name, autojunk=False).ratio()
                return not AUXILIARY_EXE.search(stem), similarity, item.stat().st_size

            return max(games, key=rank)[1], helpers
        if engine := directory_engine(folder):
            return GameSource(folder, engine), helpers
        if depth > 0:
            for item in candidates:
                if item.is_dir() and item.name.casefold() not in ("bin", "players", "bgm", "music", "save", "saves", "__pycache__"):
                    found, sub_helpers = scan_dir(item, depth - 1)
                    if found is not None:
                        return found, helpers
                    helpers.extend(sub_helpers)
        return None, helpers

    found, helpers = scan_dir(path, 4)
    if found is not None:
        return found
    if helpers:
        return next((source for source in helpers if source.upx), helpers[0])
    return GameSource(path)


def unpack_game(source, out):
    if source.engine == "gms_cab_sfx":
        extract_cab(source.path.read_bytes(), source.offset, source.size, out)
    elif source.engine == "gms_zip_sfx":
        with zipfile.ZipFile(source.path) as archive:
            for member in archive.infolist():
                path = output_path(out / package_name(member.filename))
                if member.is_dir():
                    path.mkdir(parents=True, exist_ok=True)
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(member) as data, path.open("wb") as target:
                        shutil.copyfileobj(data, target)
    else:
        raise FormatError("游戏不是可拆分的 CAB/ZIP 安装包")
    win = find_data_win(out)
    if win is None:
        raise FormatError("游戏包中找不到 data.win")
    return win

