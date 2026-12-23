"""Assemble VM snippets and relocate the affected FORM records and reference chains."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import json
import os
import re
import shutil
import stat
import struct
import tempfile
from zlib import crc32

from ..cheats import (
    InputSettings, SCRIPT_BUTTON_CHECK, _GM8_RESTART_PATH, _closing_delimiter, boot_cleanup_objects, boot_restart_guard,
    boot_world_objects, classic_shot_input, death_guard, game_over_objects, gms_practice_arrival, gms_practice_step,
    gms_speed_room_entry, gms_speed_sync, init_state, jump_cancel_actions,
    main_step, minimal_config, overlay,
    override_matches, pixel_nudge_blocks, player_jump_speed, player_routes, player_step, restore_player,
    startup_audio, StartupAudio, string_save_rooms, uses_reverse_gravity, world_draw,
)
from ..detector import load_form, unpack_game
from ..heuristics import analyze, endurance_controllers, event_code, normal, object_lineage
from ..hotkeys import native_allowed, reserved_bindings
from ..models import (
    FormatError, copy_game_files, output_path, pack, pascal, replace_file, u32, workspace_temp,
)
from .assembler import Assembler, GLOBAL, Snippet, Symbols
from .decompiler import BRANCHES, PUSHES
from .reader import read_game
from . import snapshot


KNOWN_CHUNKS = (b"GEN8", b"OPTN", b"LANG", b"EXTN", b"SOND", b"AGRP", b"SPRT", b"BGND",
             b"PATH", b"SCPT", b"GLOB", b"SHDR", b"FONT", b"TMLN", b"OBJT", b"ROOM",
             b"DAFL", b"EMBI", b"TPAG", b"TGIN", b"CODE", b"VARI", b"FUNC", b"STRG", b"TXTR", b"AUDO")


YYC_PATCH_MESSAGE = "此游戏使用 YYC 原生编译，没有 VM 字节码，可查看和导出资源。为防止启动闪退，请直接运行原版。"


def isolated_save_name(source_path, original_name: str = "") -> str:
    path = Path(source_path)
    prefix = re.sub(r"[^A-Za-z0-9_-]+", "_", original_name.strip() or path.stem).strip("_")[:24] or "game"
    digest = sha256(str(path.resolve()).casefold().encode("utf-8")).hexdigest()[:12]
    return f"iwtoolkit_{prefix}_{digest}"


def _save_entry(path: Path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode) or (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        return 0
    return info.st_mode


_SEED_EXCLUDED = {"iw_sl", ".iw_seeded", ".iw_seeding"}


def _has_native_progress(directory: Path, *, root=True):
    for entry in directory.iterdir():
        name = entry.name.casefold()
        if name in _SEED_EXCLUDED or (root and name == "config.ini"):
            continue
        mode = _save_entry(entry)
        if mode is None:
            continue
        if not stat.S_ISDIR(mode) or _has_native_progress(entry, root=False):
            return True
    return False


def _seed_save_files(source: Path, destination: Path):
    for entry in source.iterdir():
        if entry.name.casefold() in _SEED_EXCLUDED:
            continue
        mode = _save_entry(entry)
        if not mode:
            continue
        target = destination / entry.name
        existing = _save_entry(target)
        if stat.S_ISDIR(mode):
            if existing is None:
                try:
                    target.mkdir()
                except FileExistsError:
                    pass
                existing = _save_entry(target)
            if stat.S_ISDIR(existing or 0):
                _seed_save_files(entry, target)
        elif stat.S_ISREG(mode) and existing is None:
            pending = tempfile.NamedTemporaryFile(dir=destination, delete=False)
            temporary = Path(pending.name)
            try:
                with pending, entry.open("rb") as original:
                    shutil.copyfileobj(original, pending)
                # Publish a complete file without replacing a concurrently created save.
                if os.name == "nt":
                    temporary.rename(target)
                else:
                    os.link(temporary, target)
            except FileExistsError:
                pass
            finally:
                temporary.unlink(missing_ok=True)


def seed_isolated_saves(source_path, original_name: str):
    root = os.environ.get("LOCALAPPDATA")
    if (not root or not original_name or original_name in {".", ".."}
            or any(char in original_name for char in '<>:"/|?*' + chr(92))
            or any(ord(char) < 32 for char in original_name)
            or original_name.endswith((".", " ")) or not Path(root).is_absolute()):
        return
    original = Path(root) / original_name
    destination = Path(root) / isolated_save_name(source_path, original_name)
    if original.resolve() == destination.resolve() or not stat.S_ISDIR(_save_entry(original) or 0):
        return
    mode = _save_entry(destination)
    if mode is None:
        destination.mkdir(exist_ok=True)
        mode = _save_entry(destination)
    if not stat.S_ISDIR(mode or 0):
        raise FormatError("GMS 隔离存档目录不是普通目录")
    marker = destination / ".iw_seeded"
    if _save_entry(marker) is not None:
        return
    pending = destination / ".iw_seeding"
    if _save_entry(pending) is None:
        if _has_native_progress(destination):
            return
        try:
            with pending.open("xb"):
                pass
        except FileExistsError:
            pass
    if not stat.S_ISREG(_save_entry(pending) or 0):
        if marker.is_file():
            return
        raise FormatError("GMS 隔离存档继承状态无效")
    _seed_save_files(original, destination)
    try:
        with marker.open("xb"):
            pass
    except FileExistsError:
        pass
    pending.unlink(missing_ok=True)


def relocation_message(tag):
    return f"此游戏含 {tag.decode('ascii')} 资源，工具无法安全移动它。为防止启动闪退，请直接运行原版。"


def unsafe_patch_reason(form):
    if b"ACRV" in form.chunks:
        return relocation_message(b"ACRV")
    return ""


def code_relocation(form, injections, tails=None, inline=None, added_codes=()):
    start, end = form.chunks[b"CODE"]
    tails = tails or {}
    inline = inline or {}
    tail_at = {code.address + code.length: snippet for code, snippet in tails.values()}
    # BC15+ lays out all VM instruction blobs before the CODE record headers.
    # The legacy runner expects this layout and negative relative blob pointers.
    blob_at = min((code.header for code in form.codes if code), default=end)
    separate_blobs = bool(added_codes) and form.bytecode >= 15
    offsets = sorted(injections.keys() | tail_at.keys() | inline.keys()
                     | ({blob_at} if separate_blobs else set()))
    table_end = start + 4 * (len(form.codes) + 1)
    shifts = [4 * len(added_codes)]
    body = bytearray()
    if added_codes:
        body.extend(pack(len(form.codes) + len(added_codes)))
        body.extend(form.data[start + 4:table_end])
        body.extend(bytes(shifts[0]))
    previous = table_end if added_codes else start
    new_occurrences = defaultdict(list)
    new_blobs = []

    def append_snippet(snippet):
        address = start + len(body)
        for ref, rel, flags in snippet.references:
            new_occurrences[id(ref)].append((address + rel, flags))
        body.extend(snippet.data)
        return address

    for pos in offsets:
        body.extend(form.data[previous:pos])
        for snippet in (tail_at.get(pos), injections.get(pos), inline.get(pos)):
            if snippet is None:
                continue
            append_snippet(snippet)
        if separate_blobs and pos == blob_at:
            new_blobs = [append_snippet(snippet) for _, snippet in added_codes]
        shifts.append(start + len(body) - pos)
        previous = pos
    body.extend(form.data[previous:end])
    new_headers = []
    for i, (name, snippet) in enumerate(added_codes):
        header = start + len(body)
        new_headers.append((header, name))
        body.extend(pack(0, len(snippet.data)))
        if separate_blobs:
            body.extend(pack(0, new_blobs[i] - (header + 12), 0))
        else:
            append_snippet(snippet)

    def before(pos):
        return pos + shifts[bisect_left(offsets, pos)]

    def entry(pos):
        tail = tail_at.get(pos)
        return before(pos) + (len(tail.data) if tail else 0)

    def after(pos):
        return pos + shifts[bisect_right(offsets, pos)]

    def put(pos, value):
        struct.pack_into("<I", body, pos - start, value & 0xFFFFFFFF)

    width = 24 if form.bytecode <= 14 else 23
    old = form.bytecode <= 14
    rewritten = set()
    shared_roots = defaultdict(int)
    for code in form.codes:
        if code is not None and code.length:
            shared_roots[code.address] += 1
    for code in form.codes:
        if code is None:
            continue
        header = after(code.header)
        code_end = code.address + code.length
        address = entry(code.address) if code.length else after(code.address)
        put(header + 4, entry(code_end) - address if code.length else 0)
        if not old:
            put(header + 12, address - (header + 12))
            put(header + 16, entry(code.address + code.offset) - address if code.offset else 0)
        # Injected branches already use relative offsets. Rewrite only source instructions.
        for ins in code.instructions:
            if ins.address in rewritten:
                continue
            if ins.opcode in BRANCHES and ins.target is not None:
                target = before(ins.target) if ins.target == code_end else after(ins.target)
                if ins.target != code_end and ins.target in inline:
                    target -= len(inline[ins.target].data)
                opcode = ins.word >> 24
            elif ins.opcode == 0x9D and code.index in tails and shared_roots[code.address] == 1:
                target = before(code_end)
                opcode = 0xB7 if old else 0xB6
            else:
                continue
            rewritten.add(ins.address)
            pos = after(ins.address)
            displacement = (target - pos) // 4
            if not -(1 << (width - 1)) <= displacement < (1 << (width - 1)):
                raise FormatError(f"CODE {code.name} 跳转距离超出指令范围")
            put(pos, (opcode << 24) | (displacement & ((1 << width) - 1)))

    def chain(ref):
        occurrences = [(after(pos), u32(form.data, pos + 4) & 0xF8000000)
                       for pos in ref.occurrences] + new_occurrences[id(ref)]
        occurrences.sort()
        for (pos, flags), (next_pos, _) in zip(occurrences, occurrences[1:]):
            distance = next_pos - pos
            if not 0 < distance <= 0x07FFFFFF:
                raise FormatError(f"{ref.name} 引用链跳转超出范围")
            put(pos + 4, flags | distance)
        if not occurrences:
            return 0, -1
        last, flags = occurrences[-1]
        if ref.occurrences and last == after(ref.occurrences[-1]):
            flags = u32(form.data, ref.occurrences[-1] + 4) & 0xFF000000
        put(last + 4, flags | ref.string_id)
        return len(occurrences), occurrences[0][0]

    def move(pos):
        return pos if added_codes and pos < table_end else after(pos)

    return body, move, chain, new_headers


GMS14_MIN_SLEEP_MARGIN = 15


def _gms14_sleep_margin_field(form, min_margin: int = GMS14_MIN_SLEEP_MARGIN):
    """Return the OPTN byte offset of @@SleepMargin's value pointer if GMS 1.4 sets it below min_margin."""
    if form.version[0] >= 2 or b"OPTN" not in form.chunks:
        return None
    start, end = form.chunks[b"OPTN"]
    optn = form.data[start:end]
    if len(optn) < 4:
        return None
    c_off = 60 if u32(optn, 0) == 0x80000000 else 140
    if c_off + 4 > len(optn):
        return None
    count = u32(optn, c_off)
    if c_off + 4 + count * 8 > len(optn):
        return None
    for index in range(count):
        pos = c_off + 4 + index * 8
        key_ptr, val_ptr = struct.unpack_from("<2I", optn, pos)
        key_id = form.string_pointers.get(key_ptr)
        val_id = form.string_pointers.get(val_ptr)
        if key_id is None or val_id is None or form.strings[key_id] != "@@SleepMargin":
            continue
        try:
            current = int(form.strings[val_id].strip())
        except ValueError:
            return None
        return (pos + 4) if 0 <= current < min_margin else None
    return None


def relocate_form(form, symbols, injections, tails=None, inline=None, *, controller=None, save_name=None,
                  reserved_keys=frozenset()):
    if save_name is not None:
        symbols.string(save_name)
    sleep_margin_field = _gms14_sleep_margin_field(form)
    if sleep_margin_field is not None:
        symbols.string(str(GMS14_MIN_SLEEP_MARGIN))
    data = form.data
    code, move_code, chain, new_headers = code_relocation(
        form, injections, tails, inline, controller.codes if controller else ()
    )
    starts, payloads = {}, {}
    texture_shift = 0
    original_string_offsets = [0] * len(form.strings)
    for pointer, index in form.string_pointers.items():
        original_string_offsets[index] = pointer - 4
    str_start, str_end = form.chunks[b"STRG"]
    table_end = str_start + 4 * (len(form.strings) + 1)
    if not form.string_end or not table_end <= form.string_end <= str_end:
        raise FormatError("STRG 字符串区间无效")
    originals = data[table_end:form.string_end]
    string_shift = 4 * len(symbols.extra_strings)
    new_strings = bytearray()
    new_string_offsets = []
    align_strings = bool(original_string_offsets and all(p % 4 == 0 for p in original_string_offsets))
    for name in symbols.extra_strings:
        original_end = table_end + string_shift + len(originals) + len(new_strings)
        if align_strings:
            new_strings.extend(bytes(-original_end % 4))
        new_string_offsets.append(table_end + string_shift + len(originals) + len(new_strings))
        new_strings.extend(pascal(name) + b"\0")
    all_string_offsets = [p + string_shift for p in original_string_offsets] + new_string_offsets
    vari = bytearray(pack(*symbols.counts) if form.bytecode >= 15 else b"")
    func = bytearray(pack(len(symbols.functions)) if form.bytecode >= 15 else b"")
    var_refs, func_refs = [], []
    for ref in symbols.variables:
        var_refs.append((len(vari), ref))
        count, first = chain(ref)
        vari.extend(pack(0, ref.instance, ref.variable_id, count, first) if form.bytecode >= 15
                    else pack(0, count, first))
    for ref in symbols.functions:
        func_refs.append((len(func), ref))
        count, first = chain(ref)
        func.extend(pack(0, count, first + (4 if form.version >= (2, 3) and count else 0)))
    locals_start = len(func)
    if form.func_locals is not None:
        func.extend(data[form.func_locals:form.chunks[b"FUNC"][1]])

    pos = 16
    for tag, (old_start, old_end) in form.chunks.items():
        starts[tag] = pos
        if tag == b"CODE":
            body = code
        elif tag == b"VARI":
            body = vari
        elif tag == b"FUNC":
            body = func
        elif tag == b"STRG":
            shift = pos - old_start
            body = bytearray(pack(len(all_string_offsets),
                                  *(p + shift for p in all_string_offsets)))
            body.extend(originals)
            body.extend(new_strings)
        elif tag == b"TXTR" and form.texture_padding and (pos - old_start) % 128:
            header_end, first_blob = form.texture_padding
            padding = -(pos + header_end - old_start) % 128
            texture_shift = header_end + padding - first_blob
            body = bytearray(data[old_start:header_end])
            body.extend(bytes(padding))
            body.extend(data[first_blob:old_end])
        elif tag == b"OBJT" and controller:
            body, object_strings = controller.object_chunk(form, pos)
        else:
            body = bytearray(data[old_start:old_end])
        if tag == b"STRG":
            body.extend(bytes((old_end - pos - len(body)) % 128))
        elif tag in (b"CODE", b"VARI", b"FUNC") or (controller and tag == b"OBJT"):
            alignment = 16 if old_end % 16 == 0 and (
                form.version[0] >= 2 or form.version[3] >= 9999) else 4
            body.extend(bytes((old_end - pos - len(body)) % alignment))
        payloads[tag] = body
        pos += len(body) + 8

    offsets = [span[0] - 8 for span in form.chunks.values()]
    tags = list(form.chunks)

    def tag_at(pos):
        return tags[bisect_right(offsets, pos) - 1]

    def relocate(pos, tag):
        old_start, _ = form.chunks[tag]
        local = pos - old_start
        if tag == b"CODE":
            local = move_code(pos) - old_start
        elif tag == b"OBJT" and controller and pos >= controller.object_table_end:
            local += 4
        elif tag == b"TXTR" and texture_shift and pos >= form.texture_padding[1]:
            local += texture_shift
        elif tag == b"STRG" and pos >= table_end:
            local += string_shift
        elif tag == b"FUNC" and form.func_locals is not None and pos >= form.func_locals:
            local = locals_start + pos - form.func_locals
        return starts[tag] + local

    for field, pointer in form.pointers.items():
        tag = tag_at(field)
        if tag in (b"VARI", b"STRG") or (tag == b"FUNC" and
                (form.func_locals is None or field < form.func_locals)):
            continue
        target = tag_at(pointer)
        start, end = form.chunks[target]
        if not start <= pointer < end:
            raise FormatError(f"{target.decode()} 指针 0x{pointer:X} 超出区块范围（字段 0x{field:X}）")
        value = relocate(pointer, target)
        struct.pack_into("<I", payloads[tag], relocate(field, tag) - starts[tag], value)

    named_start = starts[b"STRG"] - str_start + 4

    def name_pointer(name):
        return all_string_offsets[symbols.string_ids[name]] + named_start

    if controller:
        code_start = form.chunks[b"CODE"][0]
        for i, (header, name) in enumerate(new_headers, len(form.codes) + 1):
            struct.pack_into("<I", code, i * 4, header - code_start + starts[b"CODE"])
            struct.pack_into("<I", code, header - code_start, name_pointer(name))
        for field, name in object_strings.items():
            struct.pack_into("<I", payloads[b"OBJT"], field, name_pointer(name))
        for field, code_id in controller.room_codes.items():
            struct.pack_into("<I", payloads[b"ROOM"], field - form.chunks[b"ROOM"][0], code_id)
    for tag, references in ((b"VARI", var_refs), (b"FUNC", func_refs)):
        for local, ref in references:
            name_id = (form.string_pointers[ref.name_pointer] if ref.name_pointer
                       else symbols.string_ids[ref.name])
            struct.pack_into("<I", payloads[tag], local, all_string_offsets[name_id] + named_start)
            count_offset = local + (12 if tag == b"VARI" and form.bytecode >= 15 else 4)
            count, first = struct.unpack_from("<2I", payloads[tag], count_offset)
            if count:
                struct.pack_into("<I", payloads[tag], count_offset + 4,
                                 first + starts[b"CODE"] - form.chunks[b"CODE"][0])

    # Refuse ambiguous relocation in chunks outside the modeled formats.
    moved_strings = {value for value in form.string_pointers
                     if relocate(value, b"STRG") != value}
    for tag, (old_start, old_end) in form.chunks.items():
        if tag not in KNOWN_CHUNKS:
            if starts[tag] != old_start:
                raise FormatError(relocation_message(tag))
            for offset in range(old_start, old_end - 3, 4):
                if u32(data, offset) in moved_strings:
                    raise FormatError(relocation_message(tag))

    # Runner modules used by the injected builtins. The existing categories are preserved.
    # Avoid setting 0x800000 / 0x4000000 which trigger runner access violations in GMS 1.4.
    categories = (
        0x20 | 0x400 | 0x2000 | 0x40000 | 0x100000 | 0x200000 | 0x400000
        | 0x1000000 | 0x2000000 | 0x8000000 | 0x20000000 | 0x40000000
        | 0x400000000 | 0x800000000 | 0x1000000000 | 0x80000000000 | 0x100000000000
    )
    if form.bytecode <= 15:
        categories &= 0xFFFFFFFF
    gen = payloads[b"GEN8"]
    if save_name is not None:
        struct.pack_into("<I", gen, 40, name_pointer(save_name))
    flags = struct.unpack_from("<Q", gen, 112)[0]
    struct.pack_into("<Q", gen, 112, flags | categories)
    # F4 stays native. Runner shortcuts live outside VM events, and F5/F6 share a flag.
    if b"OPTN" in payloads:
        options = payloads[b"OPTN"]
        disabled = [index for index, keys in ((10, {112}), (11, {27}), (12, {116, 117}), (13, {120}))
                    if reserved_keys & keys]
        if u32(options, 0) == 0x80000000:
            flags = struct.unpack_from("<Q", options, 8)[0]
            struct.pack_into("<Q", options, 8, flags & ~sum(1 << index for index in disabled))
        elif len(options) >= 80:
            for index in disabled:
                struct.pack_into("<I", options, 60 + (index - 9) * 4, 0)
        if sleep_margin_field is not None:
            struct.pack_into("<I", options, sleep_margin_field, name_pointer(str(GMS14_MIN_SLEEP_MARGIN)))
    output = bytearray(b"FORM" + pack(pos - 16))
    for tag, body in payloads.items():
        output.extend(tag + pack(len(body)))
        output.extend(body)
    output.extend(data[max(end for _, end in form.chunks.values()):])
    return bytes(output)


def death_sound(project, matches):
    sounds = project.metadata["sounds"]

    def music(name):
        return any(word in name.casefold()
                   for word in ("mus", "bgm", "song", "gameover", "ondeath", "on_death"))

    # Prefer a sound actually used by the game's death routine.
    candidates = []
    for text in [script.code for script in matches.kill_scripts] + [
        event_code(event) for _, event in matches.kill_events
    ]:
        for function, index in re.findall(r"\b(audio_play_sound|sound_play)\s*\(\s*(\d+)\s*[,)]", text):
            index = int(index)
            if index in sounds and not music(sounds[index]):
                candidates.append((function, index))

    def score(index):
        name = sounds[index].casefold().replace("_", "")
        if music(name):
            return 0
        if name in {"snddeath", "sounddeath", "death", "sdeath", "sedeath"}:
            return 100
        if "death" in name:
            return 70
        return 40 if any(word in name for word in ("die", "kill", "splat")) else 0

    if candidates:
        function, index = max(candidates, key=lambda pair: score(pair[1]))
    else:
        index = max(sounds, key=score, default=None)
        if index is None or score(index) == 0:
            return ""
        function = "audio_play_sound"
    return f"{function}({index}, 0, 0);" if function == "audio_play_sound" else f"sound_play({index});"


def endurance_controller(project):
    candidates = []
    for obj in project.objects:
        text = "\n".join(event_code(event) for event in obj.events if event.kind == 3)
        for name in set(re.findall(
            r"(?m)^\s*(?P<field>[a-zA-Z_]\w*)\s*(?:\+=\s*|=\s*\(?\s*(?P=field)\s*\+\s*)"
            r"1(?:\.0)?\s*\)?\s*;", text
        )):
            if not re.search(r"step|frame|tick", name, re.I):
                continue
            thresholds = len(re.findall(rf"\b{re.escape(name)}\s*>=\s*\d+", text))
            audio = bool(re.search(r"\baudio_sound_set_track_position\s*\(", text))
            if audio or thresholds >= 3:
                candidates.append((audio, thresholds, -obj.index, name))
    if candidates:
        _, _, index, name = max(candidates)
        return -index, name
    return None


def event_body(form, objects, kind, subtype):
    for obj in objects:
        for event in obj.events:
            if (event.kind, event.subtype) != (kind, subtype):
                continue
            for action in event.actions:
                if 0 <= action.code_id < len(form.codes):
                    code = form.codes[action.code_id]
                    if code is not None and code.length:
                        return obj, code
    return None


def alignment_tracking(symbols):
    """Record the legacy runner's write-only text alignment without consuming call arguments."""
    updates = {}
    for ref in symbols.form.functions:
        if ref.name not in ("draw_set_halign", "draw_set_valign"):
            continue
        snippet = Assembler(symbols)
        snippet.emit(0x86, types=5)
        snippet.store("global.__iw_" + ref.name.removeprefix("draw_set_"), 5)
        updates.update(dict.fromkeys(ref.occurrences, snippet))
    return updates


AUDIO_HANDLE_CALLS = {
    "audio_sound_set_track_position", "audio_sound_get_track_position",
    "audio_sound_gain", "audio_sound_get_gain", "audio_sound_pitch", "audio_sound_get_pitch",
    "audio_stop_sound", "audio_pause_sound", "audio_resume_sound", "audio_is_playing", "audio_is_paused",
}


def track_audio_calls(symbols, controller, inline, injections):
    form = symbols.form
    ready = ("instance_exists", controller.object_id)
    arg = "global.__iw_snd_arg0"
    handle = "global.__iw_snd_result"
    remap = snapshot.AUDIO_REMAP
    functions = {ref.name for ref in form.functions}
    streams = "audio_create_stream" in functions
    voices = streams or "audio_is_paused" in functions
    hooks = {}

    def call_snippets(name):
        before = Assembler(symbols)
        after = Assembler(symbols)
        loop_index = snapshot.AUDIO_PLAYS.get(name)
        sound_index = int(name == "audio_play_sound_on")
        count = loop_index + 1 if loop_index is not None else 1
        args = [f"global.__iw_snd_arg{i}" for i in range(count)]
        sound = args[sound_index]

        def capture():
            # CALL arguments are boxed and pushed right to left on BC14–17.
            for dest in args:
                before.store(dest, 5)
            if streams and name != "audio_create_stream":
                before.compile(f"""
if (ds_map_exists({snapshot.AUDIO_STREAM_REMAP}, {sound})) {{
    {sound} = ds_map_find_value({snapshot.AUDIO_STREAM_REMAP}, {sound});
}}
""")
            if name in AUDIO_HANDLE_CALLS:
                before.compile(f"if (ds_map_exists({remap}, {arg})) {arg} = ds_map_find_value({remap}, {arg});")
            for dest in reversed(args):
                before.expression(dest)

        def record():
            after.store(handle, 5)
            if name == "audio_create_stream":
                after.compile(f"""
if ({handle} >= 0) {{
    ds_map_delete({snapshot.AUDIO_STREAM_REMAP}, {handle});
    ds_map_replace({snapshot.AUDIO_STREAMS}, {handle}, {arg});
}}
""")
            elif name == "audio_destroy_stream":
                after.compile(f"if ({handle} == 1) ds_map_delete({snapshot.AUDIO_STREAMS}, {arg});")
            else:
                track_voice = (f"ds_map_replace({snapshot.AUDIO_VOICES}, {handle}, {sound});"
                               if voices else "")
                track_loop = (f"ds_map_replace({snapshot.AUDIO_VOICE_LOOPS}, {handle}, {args[-1]});"
                              if streams else "")
                after.compile(f"""
if ({handle} >= 100000) {{
    ds_map_replace({snapshot.AUDIO_HANDLES}, {sound}, {handle});
    ds_map_replace({snapshot.AUDIO_LOOPS}, {sound}, {args[-1]});
    {track_voice} {track_loop}
}}
""")
            after.expression(handle)

        before.if_(ready, capture)
        if name not in AUDIO_HANDLE_CALLS:
            after.if_(ready, record)
        return before, after

    # Shared GMS2 blobs may have additional entry points. An entry at the
    # next instruction must never run the preceding call's return hook.
    entries = {code.address + code.offset for code in form.codes if code}
    for code in form.codes:
        if not code:
            continue
        for ins in code.instructions:
            if ins.opcode != 0xD9 or ins.type1 != 2 or ins.address in inline:
                continue
            ref = form.references.get(ins.address)
            if not ref:
                continue
            argc = ins.word & 65535
            name = ref.name
            if name in AUDIO_HANDLE_CALLS:
                if not argc:
                    continue
            elif name in snapshot.AUDIO_PLAYS:
                if argc <= snapshot.AUDIO_PLAYS[name]:
                    continue
            elif not streams or name not in ("audio_create_stream", "audio_destroy_stream") or argc != 1:
                continue
            end = ins.address + ins.size
            record = name not in AUDIO_HANDLE_CALLS
            if record and (end >= code.address + code.length or end in injections or end in entries):
                continue
            if name not in hooks:
                hooks[name] = call_snippets(name)
            before, after = hooks[name]
            inline[ins.address] = before
            if record:
                injections[end] = after


def track_ds_calls(symbols, types, inline, injections):
    form = symbols.form
    calls = {f"ds_{snapshot.DS_KINDS[kind]}_{operation}": (snapshot.DS_KINDS[kind], operation)
             for kind in types for operation in ("create", "destroy")}
    entries = {code.address + code.offset for code in form.codes if code}
    hooks = {}
    handle = "global.__iw_vm_ds_hook"
    for code in form.codes:
        if not code:
            continue
        for ins in code.instructions:
            if ins.opcode != 0xD9 or ins.type1 != 2 or ins.address in hooks:
                continue
            ref = form.references.get(ins.address)
            if not ref or ref.name not in calls:
                continue
            kind, operation = calls[ref.name]
            argc = 1 if operation == "destroy" else 2 if kind == "grid" else 0
            if ins.word & 65535 != argc:
                continue
            pos = ins.address
            target = inline
            hook = Assembler(symbols)
            hook.store(handle, 5)
            registry = snapshot.ds_registry(kind)
            if operation == "create":
                pos += ins.size
                target = injections
                if pos in entries or pos >= code.address + code.length:
                    continue
                hook.compile(f"if ({handle} >= 0) ds_map_replace({registry}, {handle}, 1);")
            else:
                hook.call("ds_map_delete", registry, handle)
            hook.expression(handle)
            if pos in target:
                # Return hooks precede hooks for the following instruction.
                other = target[pos]
                offset = len(hook.data)
                hook.data.extend(other.data)
                hook.references.extend((ref, offset + rel, flags) for ref, rel, flags in other.references)
            target[pos] = hook
            hooks[ins.address] = hook


def _literal_key(form, ops, index):
    """Accept a boxed number or ord("Q"), leaving dynamic key selection intact."""
    if index >= 0 and ops[index].opcode == 0x07:
        index -= 1
    if index < 0:
        return None
    arg = ops[index]
    if arg.opcode in (0x84, 0xC0) and arg.type1 in (0, 2, 3, 15):
        if 0 < arg.operand <= 255 and arg.operand == int(arg.operand):
            return int(arg.operand)
    elif arg.opcode == 0xD9 and arg.word & 65535 == 1:
        ref = form.references.get(arg.address)
        if ref and ref.name == "ord":
            index -= 1
            if index >= 0 and ops[index].opcode == 0x07:
                index -= 1
            if index >= 0 and ops[index].opcode == 0xC0 and ops[index].type1 == 6:
                string = ops[index].operand
                if 0 <= string < len(form.strings) and len(form.strings[string]) == 1:
                    return ord(form.strings[string])
    return None


def native_hotkey_gates(symbols, *, initialized=False, pause_key=0, minimal=False, inputs=InputSettings()):
    """Gate native literal key checks only for the configured trainer combinations."""
    checks = {"keyboard_check", "keyboard_check_pressed", "keyboard_check_direct", "keyboard_check_released"}
    bindings = reserved_bindings(inputs, minimal) | ({pause_key} if pause_key else set())
    gates = {}
    for code in symbols.form.codes:
        if code is None:
            continue
        for index, ins in enumerate(code.instructions):
            ref = symbols.form.references.get(ins.address)
            if ins.opcode != 0xD9 or ref is None or ref.name not in checks or ins.word & 65535 != 1:
                continue
            key = _literal_key(symbols.form, code.instructions, index - 1)
            if key is None:
                continue
            allowed = native_allowed(key, bindings)
            if key == 27 and not minimal:
                allowed = "!global.__iw_sl_ui"
            if not allowed:
                continue
            # An insertion here belongs to the preceding call. Other branches to
            # the following instruction must skip it, as with entry injections.
            pos = ins.address + ins.size
            if pos >= code.address + code.length:
                continue
            gate = Assembler(symbols)
            if key == 27 and not initialized:
                gate.init("__iw_sl_ui", 0)
            gate.convert(5, 4)
            gate.convert(gate.expression(Snippet(allowed).expression()), 4)
            gate.emit(0x0E, types=0x44)
            gate.convert(4, 5)
            gates[pos] = gate
    return gates


def vm_shot_checks(project, player, movement, shot, functions):
    binding = classic_shot_input(project, player, movement, shot)
    if not binding:
        # Some wrappers populate a flag, which then gates the actual shot.
        gate = re.search(
            rf"\b({SCRIPT_BUTTON_CHECK}|input_check)\s*\(\s*"
            r"(global\.(?:shootButton|buttonShoot|shotButton|button4)(?:\[\d+\])?)\s*\)",
            movement, re.I,
        )
        if not gate:
            return None
        binding = gate.groups()
    button, key = binding
    # A decompiled helper's local variables are not in scope in the Step footer.
    key = key.strip()
    if not re.fullmatch(r"\d+|global\.[a-zA-Z_]\w*(?:\[\d+\])?", key):
        return None
    stem = button.casefold().removesuffix("pressed").removesuffix("_")
    if stem in ("keyboard_check", "keyboard_check_direct"):
        return f"keyboard_check({key})", f"keyboard_check_pressed({key})"
    held = functions.get(stem)
    pressed = functions.get(stem + "pressed") or functions.get(stem + "_pressed")
    if held and pressed:
        return f"{held}({key})", f"{pressed}({key})"
    return None


def native_air_jump_gates(symbols, step):
    """Extend only a player's air-jump allowance, keeping the game's launch, cut and effects."""
    form = symbols.form
    scripts = {s.name.casefold(): s for s in form.codes if s and s.name.startswith("gml_Script_")}
    pending = [step]
    seen = set()
    gates = {}
    for code in pending:
        if code.index in seen:
            continue
        seen.add(code.index)
        ops = code.instructions
        for i, ins in enumerate(ops):
            ref = form.references.get(ins.address)
            if ref is None:
                continue
            if ins.opcode == 0xD9 and "jump" in ref.name.lower():
                target = scripts.get("gml_script_" + ref.name.casefold())
                if target is not None:
                    pending.append(target)
            if (ins.opcode != 0xC0 or ins.instance != -1 or ins.type1 != 5
                    or ref.name.casefold() not in {"djump", "doublejump", "double_jump", "can_djump", "can_air_jump"}):
                continue
            # Match the positive test immediately before the conditional branch.
            # A gate on the result leaves the original counter and other checks intact.
            if i + 3 >= len(ops):
                continue
            bound, cmp, branch = ops[i + 1:i + 4]
            if bound.opcode == 0x07 and bound.type2 == 4:
                branch = cmp
            elif not (bound.opcode in (0x84, 0xC0) and bound.type1 != 5 and cmp.opcode == 0x15
                      and (cmp.comparison, bound.operand) in ((3, 1), (6, 0), (5, 1))):
                continue
            if branch.opcode not in (0xB7, 0xB8):
                continue
            # The allowed path must reach a native vertical launch, not a HUD / animation check.
            start = branch.target if branch.opcode == 0xB7 else branch.address + branch.size
            if start is None or start <= ins.address:
                continue
            limit = branch.target if branch.opcode == 0xB8 else None
            for n in range(i + 2, len(ops)):
                launch = ops[n]
                if launch.address < start:
                    continue
                if limit is not None and launch.address >= limit:
                    break
                if launch.opcode in (0x9C, 0x9D, 0xB6):
                    break
                if launch.opcode == 0xB8 and launch.target is not None:
                    limit = min(limit, launch.target) if limit else launch.target
                if launch.opcode != 0x45 or launch.instance != -1:
                    continue
                dest = form.references.get(launch.address)
                if (dest and dest.name in ("vspeed", "vs") and
                        (ops[n - 1].opcode in (0x11, 0x08) or
                         (ops[n - 1].opcode in (0x84, 0xC0) and ops[n - 1].type1 != 5
                          and ops[n - 1].operand and ops[n - 1].operand < 0))):
                    gate = Assembler(symbols)
                    gate.convert(gate.expression("global.__iw_jump"), 4)
                    gate.emit(0x0F, types=0x44)
                    gates[branch.address] = gate
                    break
    return gates


def map_player_input_reads(symbols, codes):
    form = symbols.form
    direct = next((ref for ref in form.functions if ref.name == "keyboard_check_direct"), None)
    if direct is None:
        return
    positions = {ins.address for code in codes for ins in code.instructions
                 if form.references.get(ins.address) is direct}
    if positions:
        mapped = symbols.function("keyboard_check")
        symbols.functions[symbols.functions.index(direct)] = replace(
            direct, occurrences=[pos for pos in direct.occurrences if pos not in positions])
        symbols.functions[symbols.functions.index(mapped)] = replace(
            mapped, occurrences=sorted(set(mapped.occurrences) | positions))


def http_response_guards(symbols, project):
    """Validate HTTP JSON only where the next statement blindly reads its decoded map."""
    form = symbols.form
    guards = {}
    for obj in project.objects:
        event = event_body(form, [obj], 7, 62)
        if event is None:
            continue
        # Ignore boxing conversions. GMS pushes call arguments in reverse order.
        ops = [ins for ins in event[1].instructions if ins.opcode != 0x07]
        refs = [form.references.get(ins.address) for ins in ops]

        def call(index, name):
            return ops[index].opcode == 0xD9 and refs[index] and refs[index].name == name

        def reload(store, read):
            return (ops[store].opcode == 0x45 and ops[read].opcode in PUSHES
                    and ops[store].ref_type == ops[read].ref_type == 0xA0
                    and ops[store].instance == ops[read].instance and refs[store] is refs[read])

        def consumers(store):
            """Follow this assignment until its next write or a native type check."""
            for j in range(store + 1, len(ops) - 1):
                if refs[j] is refs[store] and ops[j].instance == ops[store].instance and ops[j].opcode == 0x45:
                    break
                if not reload(store, j):
                    continue
                if ((refs[j + 1] and refs[j + 1].name in {"is_undefined", "is_string", "is_real", "undefined"})
                        or (refs[j - 1] and refs[j - 1].name == "undefined")):
                    break
                yield j + 1

        def literal(index):
            ins = ops[index]
            if ins.opcode in PUSHES and ins.type1 == 6 and ins.operand < len(form.strings):
                return form.strings[ins.operand]

        for index, ins in enumerate(ops):
            if index < 3 or not call(index, "json_decode"):
                continue
            # Both json_decode(result) and json_decode(ds_map_find_value(...)) occur.
            source = index - 3 if reload(index - 2, index - 1) else index - 1
            if (source < 2 or not call(source, "ds_map_find_value") or literal(source - 2) != "result"
                    or not refs[source - 1] or refs[source - 1].name != "async_load"):
                continue
            dest = index + 1
            cursor = dest + 1
            handle = "global.__iw_http_map"
            guard = Assembler(symbols)
            while (cursor + 2 < len(ops) and (key := literal(cursor)) is not None
                   and reload(dest, cursor + 1) and call(cursor + 2, "ds_map_find_value")):
                if cursor == dest + 1:
                    guard.store(handle, 5)
                    guard.compile(f"if (!is_real({handle})) exit; if (!ds_exists({handle}, ds_type_map)) exit;")
                cursor += 3
                # A legacy decoder can return a valid map for an HTML error page.
                # Check only fields immediately consumed as containers or used in arithmetic.
                value = f"ds_map_find_value({handle}, {json.dumps(key)})"
                invalid = f"{{ ds_map_destroy({handle}); exit; }}"
                if cursor + 2 < len(ops) and reload(cursor, cursor + 1) and call(cursor + 2, "ds_list_size"):
                    guard.compile(f"if (!is_real({value})) {invalid} if (!ds_exists({value}, ds_type_list)) {invalid}")
                    # The enclosing map is already owned by the game when it visits a row.
                    # Check only rows that are immediately passed to a map operation.
                    for j in consumers(cursor):
                        if (j + 3 < len(ops) and call(j, "ds_list_find_value")
                                and reload(j + 1, j + 2) and call(j + 3, "ds_map_find_first")):
                            row = "global.__iw_http_row"
                            check = Assembler(symbols)
                            check.store(row, 5)
                            check.compile(f"if (!is_real({row})) exit; if (!ds_exists({row}, ds_type_map)) exit;")
                            check.expression(row)
                            guards[ops[j].address + ops[j].size] = check
                elif any(ops[j].opcode == 0x0C for j in consumers(cursor)):
                    guard.compile(f"if (is_undefined({value})) {invalid}")
                if cursor >= len(ops) or ops[cursor].opcode != 0x45:
                    break
                cursor += 1
            if guard.data:
                guard.expression(handle)
                guards[ins.address + ins.size] = guard
    return guards


def save_marker_defaults(form, project):
    """Initialize visual state read by inherited save-marker events."""
    objects = {obj.index: obj for obj in project.objects}
    for obj in project.objects:
        parent = objects.get(obj.parent_index)
        if parent is None or parent.name.casefold() != "objsave" or not obj.name.casefold().startswith("objsave"):
            continue
        create = event_body(form, [obj], 0, 0)
        base_create = event_body(form, [parent], 0, 0)
        base_step = event_body(form, [parent], 3, 0)
        if not (create and base_create and base_step) or event_body(form, [obj], 3, 0):
            continue
        body, defaults, step = (form.gml(e[1].index) for e in (create, base_create, base_step))
        if "event_inherited(" in body:
            continue
        base_draw = event_body(form, [parent], 8, 0)
        visual_use = step + (form.gml(base_draw[1].index) if base_draw else "")
        initialization = []
        for field in ("textY", "textAlpha", "flareAlpha", "green", "simon"):
            assignment = re.search(rf"(?m)^\s*{field}\s*=\s*(?:y|0|\(room == \d+\));", defaults)
            if assignment and re.search(rf"\b{field}\b", visual_use) and not re.search(rf"\b{field}\s*=", body):
                initialization.append(assignment[0].strip())
        if initialization:
            code = create[1]
            yield code.address + code.offset, "\n".join(initialization)


# Some native starts consume an alternate-entry flag that only a preceding warp sets.
# The branch itself shows the neutral value by clearing the flag after use.
_SPAWN_OVERRIDE = re.compile(
    r"(?m)^(?P<indent>[ ]*)if \(\(room == (?P<room>\d+)\)\) \{\n"
    r"(?P=indent)    if \(\(global\.(?P<flag>start[xy]) == [1-9]\d*\)\) \{\n"
    r"(?P<body>(?:(?P=indent)        [^\n]*;\n)+)"
    r"(?P=indent)    \}\n"
    r"(?P=indent)    if \(\(!instance_exists\((?P<player>\d+)\)\)\) \{"
)


def spawn_entry_defaults(code, player_indices):
    assignments = []
    for hit in _SPAWN_OVERRIDE.finditer(code):
        flag = hit["flag"]
        if int(hit["player"]) not in player_indices or f"global.{flag} = 0;" not in hit["body"]:
            continue
        assignments.append(
            f'if (room == {hit["room"]}) {{ if (!variable_global_exists("{flag}")) global.{flag} = 0; }}'
        )
    return "\n".join(assignments)


_GML_LITERAL = re.compile(r"""//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'""")
_GLOBAL_USE = re.compile(r"\bglobal\.([a-zA-Z_]\w*)\b(?:[ \t]*(\[|=(?!=)))?", re.ASCII)
_SCRIPT_CALL = re.compile(r"\b(?:script_execute\(\s*(\d+)\b|([a-zA-Z_]\w*)\s*\()")
_ARRAY_BOUND = re.compile(r"(?<!<)(<=?)\s*(\d+)(?=\s*[);]|$)")
_PLAIN_STORE = re.compile(r"\s*=(?!=)")
_SAVE_DATA_SETTER = re.compile(
    _GML_LITERAL.pattern + r"|\bds_map_(?:set|replace)\s*\(\s*global\.(?P<map>\w+)\s*,\s*"
    r"argument(?:0|\[\s*0\s*\])\s*,\s*argument(?:1|\[\s*1\s*\])\s*\)"
)


def native_warp_save_map(project, functions):
    setter = next((name for name in ("ds_map_set", "ds_map_replace") if name in functions), None)
    if setter is None:
        return None

    helpers = {}
    for script in project.scripts:
        names = {hit["map"] for hit in _SAVE_DATA_SETTER.finditer(script.code) if hit["map"]}
        if len(names) == 1:
            name = script.name.removeprefix("gml_Script_")
            helpers[name] = helpers[f"gml_Script_{name}"] = names.pop()

    direct = r"\bds_map_(?:set|replace|add)\s*\(\s*global\.(?P<map>\w+)\s*,\s*"
    call = direct
    if helpers:
        call += rf"|\b(?P<helper>{'|'.join(map(re.escape, helpers))})\s*\(\s*"
    write = re.compile(
        _GML_LITERAL.pattern + rf"|(?:{call})"
        r'(?P<key>"(?:\\.|[^"\\])*")\s*,\s*'
        r'(?:(?P<room>room_get_name\s*\(\s*room\s*\))|(?P<room_id>room)|(?P<grav>global\.grav)|(?P<saved>1(?:\.0+)?)|'
        r'(?:(?:\w+|\(\s*\w+\s*\))\.)?(?P<player>x|y|image_xscale|xScale|grav))\s*\)'
    )
    names = {"saveMap", "saveData", "persistentSaveData", *helpers.values()}
    keys = defaultdict(lambda: defaultdict(set))
    code = [(script.code, True) for script in project.scripts]
    code.extend((event_code(event), False) for obj in project.objects for event in obj.events)
    for source, is_script in code:
        for hit in write.finditer(source):
            if hit["key"] is None:
                continue
            name = hit["map"] or helpers.get(hit.groupdict().get("helper"))
            if name not in names or (name == "saveMap" and (not is_script or not hit["map"])):
                continue
            field = hit["player"].casefold() if hit["player"] else hit.lastgroup
            if field == "saved" and (name == "saveMap" or hit["key"] != '"saved"'):
                continue
            if hit["player"] == "grav":
                if name == "saveMap":
                    continue
                field = "player_grav"
            keys[name][field].add(hit["key"])

    maps = {}
    for name, keys_by_field in keys.items():
        fields = {field: next(iter(options)) for field, options in keys_by_field.items() if len(options) == 1}
        if (not {"x", "y"} <= fields.keys() or not {"room", "room_id"} & fields.keys()
                or len(set(fields.values())) != len(fields)):
            continue
        if name != "saveMap":
            if "player_grav" not in fields:
                fields.setdefault("grav", '"grav"')
            if "xscale" not in fields and "image_xscale" not in fields:
                fields["image_xscale"] = '"image_xscale"'
            fields["saved"] = '"saved"'
        maps[name] = fields

    if "saveData" in maps:
        maps.setdefault("persistentSaveData", maps["saveData"])
    return (setter, maps) if maps else None


def native_load_scripts(project):
    return (script for script in project.scripts if re.fullmatch(
        r"(?:gmlscript)?(?:scr|script)?(?:loadgame|gameload|loadsave|loadsavedgame)\d*", normal(script.name)))


def defer_practice_saves(form, fragments, matches, players, controller):
    if not players:
        return "", ""
    player_ids = "|".join(map(str, players))
    player_names = "|".join(re.escape(obj.name) for obj in matches.player_objects if obj.index in players)
    player = rf"(?:\(\s*(?:{player_ids})\s*\)|{player_names})" if player_names else rf"\(\s*(?:{player_ids})\s*\)"
    depends = re.compile(rf"(?:{player}\s*\.\s*\w+|\bwith\s*\(\s*(?:{player_ids}|{player})\s*\))")
    init, replay = [], []
    for script in matches.save_scripts:
        if not 0 <= script.code_id < len(form.codes) or not (code := form.codes[script.code_id]):
            continue
        source = _GML_LITERAL.sub(" ", script.code)
        if not code.length or code.arguments or re.search(r"\bargument(?:\d+|_count)?\b", source):
            continue
        if not depends.search(source):
            continue
        pending = f"global.__iw_deferred_save_{script.index}"
        init.append(f"{pending} = -4;")
        fragments[code.address + code.offset].append(f"""
if (instance_exists({controller})) {{
    if (global.__iw_warp_room == room) {{ {pending} = id; exit; }}
}}
""")
        replay.append(f"""
if ({pending} != -4 && global.__iw_warp_room != room) {{
    var iw_deferred_actor;
    iw_deferred_actor = {pending}; {pending} = -4;
    if (global.__iw_practice_room == room) {{
        with (iw_deferred_actor) script_execute({script.index});
    }}
}}
""")
    return "\n".join(init), "\n".join(replay)


PRACTICE_RESTART = """
if (global.__iw_warp_room != room) {
    global.__iw_save_room = room;
    global.__iw_save_x = global.__iw_practice_x; global.__iw_save_y = global.__iw_practice_y;
    global.__iw_save_hspeed = 0; global.__iw_save_vspeed = 0;
    global.__iw_save_grav = global.__iw_practice_grav;
    global.__iw_restore = 1; global.__iw_warp_room = room;
}
exit;
"""


def practice_file_guard(handle):
    return f"""
if (global.__iw_practice_room == room || global.__iw_warp_room == room) {{
    if ({handle} < 0) {{ {PRACTICE_RESTART} }}
    if (file_text_eof({handle})) {{
        file_text_close({handle});
        {PRACTICE_RESTART}
    }}
}}
"""


def practice_file_path_guard(path):
    return f"""
if (global.__iw_practice_room == room || global.__iw_warp_room == room) {{
    if (!is_string({path})) {{ {PRACTICE_RESTART} }}
    if (!file_exists({path})) {{ {PRACTICE_RESTART} }}
}}
"""


def guard_practice_loads(symbols, project, inline, injections, controller):
    form = symbols.form
    entries = {code.address + code.offset for code in form.codes if code}
    seen = set()
    value = "global.__iw_practice_file"

    def snippet(guard):
        hook = Assembler(symbols)

        def check():
            hook.store(value, 5)
            hook.compile(guard(value))
            hook.expression(value)

        hook.if_(("instance_exists", controller), check)
        return hook

    path_guard = snippet(practice_file_path_guard)
    handle_guard = snippet(practice_file_guard)
    for script in native_load_scripts(project):
        if not 0 <= script.code_id < len(form.codes) or not (code := form.codes[script.code_id]):
            continue
        for ins in code.instructions:
            ref = form.references.get(ins.address)
            end = ins.address + ins.size
            if (ins.opcode != 0xD9 or ins.type1 != 2 or (ins.word & 65535) != 1
                    or not ref or ref.name != "file_text_open_read" or ins.address in seen):
                continue
            seen.add(ins.address)
            if ins.address not in inline:
                inline[ins.address] = path_guard
            if end not in entries and end < code.address + code.length and end not in injections:
                injections[end] = handle_guard


def _global_reads_before_write(code):
    """Read the decompiler's structured statements in source order."""
    scalar_reads, array_reads = set(), set()
    paths, alternatives = [set()], {}
    exits = []
    for line in code.splitlines():
        line = line.strip()
        if line == "} else {":
            alternatives[len(paths)] = paths[-1]
            paths[-1] = paths[-2].copy()
            continue
        if line == "}":
            other = alternatives.pop(len(paths), None)
            branch = paths.pop()
            if other is not None:
                paths[-1].update(branch & other)
            continue
        assigned = paths[-1]
        stores = set()
        for use in _GLOBAL_USE.finditer(line):
            name, access = use.groups()
            if access == "=":
                stores.add((name, "="))
            elif access == "[":
                start = use.end() - 1
                while line[start:start + 1] == "[":
                    start = _closing_delimiter(line, start, "[", "]") + 1
                if _PLAIN_STORE.match(line, start):
                    stores.add((name, "["))
                elif (name, "=") not in assigned:
                    array_reads.add(name)
            elif (name, "=") not in assigned:
                scalar_reads.add(name)
        assigned.update(stores)
        if line.endswith(" {"):
            paths.append(assigned.copy())
        elif line == "exit;" or line.startswith("return "):
            exits.append(assigned.copy())
    return scalar_reads, array_reads, paths[0].intersection(*exits)


def native_save_defaults(form, project, matches, early):
    save_and_load = {script.code_id for script in matches.save_scripts}
    save_and_load.update(script.code_id for script in native_load_scripts(project))
    if not save_and_load:
        return ""

    names = {ref.name for ref in form.variables if form.bytecode < 15 or ref.instance == GLOBAL}

    def source(code_id):
        return _GML_LITERAL.sub(lambda m: "\n" * m[0].count("\n"), form.gml(code_id))

    scalar_reads, array_sizes = set(), {}
    for code_id in save_and_load:
        code = source(code_id)
        scalars, arrays, _ = _global_reads_before_write(code)
        scalar_reads.update(scalars & names)
        arrays &= names
        if arrays:
            bound = max((int(n) + (op == "<=") for op, n in _ARRAY_BOUND.findall(code)), default=256)
            size = min(2048, max(256, bound))
            for name in arrays:
                array_sizes[name] = max(size, array_sizes.get(name, 0))
    if not (scalar_reads or array_sizes):
        return ""

    # Startup roots include the first room, global initializers, and native startup events.
    first = next(iter(project.metadata.get("room_order", ())), -1)
    room = next((room for room in project.rooms if room.index == first), None)
    startup = set()
    initial_objects = {obj.index for obj in matches.world_objects}
    if room is not None:
        startup.add(room.creation_code_id)
        for inst in room.instances:
            initial_objects.add(inst.object_index)
            startup.update((inst.creation_code_id, inst.details.get("pre_creation_code_id", -1)))
    for obj in project.objects:
        for event in obj.events:
            if (event.kind, event.subtype) == (7, 2) or (event.kind == 0 and obj.index in initial_objects):
                startup.update(action.code_id for action in event.actions)
    if b"GLOB" in form.chunks and form.chunks[b"GLOB"][0] < form.chunks[b"GLOB"][1]:
        cur = form.cursor(b"GLOB")
        startup.update(cur.i() for _ in range(cur.count(4)))
    by_name = {script.name: script.code_id for script in project.scripts}
    by_name.update(("gml_Script_" + script.name, script.code_id) for script in project.scripts)
    by_index = {script.index: script.code_id for script in project.scripts}
    seen = set()
    while startup and (scalar_reads or array_sizes):
        code_id = startup.pop()
        if code_id < 0 or code_id in seen:
            continue
        seen.add(code_id)
        code = source(code_id)
        for name, access in _global_reads_before_write(code)[2]:
            if access == "=":
                scalar_reads.discard(name)
            array_sizes.pop(name, None)
        for line in code.splitlines():
            if line and not line[0].isspace() and line.endswith(";"):
                for call in _SCRIPT_CALL.finditer(line):
                    startup.add(by_index.get(int(call[1]), -1) if call[1] else by_name.get(call[2], -1))

    for code in form.codes:
        if not scalar_reads:
            break
        if code is not None:
            scalar_reads.difference_update(use[1] for use in _GLOBAL_USE.finditer(source(code.index)) if use[2] == "[")

    defaults = []
    for name in sorted(scalar_reads):
        value = int(any(word in name.casefold() for word in ("scale", "grav", "savenum")))
        mark = " " + snapshot.mark(GLOBAL, name) if early else ""
        defaults.append(f'if (!variable_global_exists("{name}")) {{ global.{name} = {value};{mark} }}\n')
    if array_sizes:
        defaults.append("var iw_native_i;\n")
    for name, size in sorted(array_sizes.items()):
        mark = " " + snapshot.mark(GLOBAL, name) if early else ""
        defaults.append(f"""if (!variable_global_exists("{name}")) {{
    iw_native_i = {size - 1};
    while (iw_native_i >= 0) {{
        global.{name}[iw_native_i] = 0;
        iw_native_i -= 1;
    }}{mark}
}}
""")
    return "".join(defaults)


def patch_data(data, source, config, *, parsed=None):
    project, form = parsed if parsed is not None else read_game(data, source)
    if project.source.yyc:
        raise FormatError(YYC_PATCH_MESSAGE)
    if (reason := unsafe_patch_reason(form)):
        raise FormatError(reason)
    if form.bytecode not in (14, 15, 16, 17):
        raise FormatError(f"暂不支持 bytecode v{form.bytecode} 的补丁")
    if not all(tag in form.chunks for tag in (b"CODE", b"VARI", b"FUNC", b"STRG")):
        raise FormatError("缺少 VM 重写需要的 CODE/VARI/FUNC/STRG")
    if any(ref.name == "__iw_god" for ref in form.variables):
        raise FormatError("游戏已经包含 iwtoolkit 补丁")

    if config.safe_minimal:
        config = minimal_config(config)
    matches = override_matches(project, analyze(project), config)
    player_steps, shoot_routes = player_routes(project, matches, config)
    worlds = [] if config.safe_minimal else sorted(matches.world_objects,
        key=lambda obj: (obj.name.casefold() != "objworld", not obj.persistent))
    player_events = []
    seen_player_codes = set()
    for candidate_obj in matches.player_objects:
        if candidate_obj.index not in player_steps:
            continue
        ev = next((event for subtype in (0, 1, 2)
                   if (event := event_body(form, [candidate_obj], 3, subtype)) is not None), None)
        if ev is not None:
            pobj, pcode = ev
            if pcode.index not in seen_player_codes:
                seen_player_codes.add(pcode.index)
                player_events.append((pobj, pcode))
    if not player_events:
        matches.kill_scripts.clear()
        matches.kill_events.clear()
    players = [player_events[0][0]] if player_events else []
    player_indices = [pobj.index for pobj, _ in player_events]
    objects_by_id = {obj.index: obj for obj in project.objects}
    persistent_ancestors = {}
    for pobj, _ in player_events:
        if pobj.persistent:
            continue
        parent = pobj.parent_index
        seen = {pobj.index}
        while parent in objects_by_id and parent not in seen:
            seen.add(parent)
            ancestor = objects_by_id[parent]
            if ancestor.persistent and parent in player_indices:
                persistent_ancestors.setdefault(pobj.index, []).append(parent)
            parent = ancestor.parent_index
    exclusive_rooms = {}
    for room in project.rooms:
        placed = [inst.object_index for inst in room.instances if inst.object_index in player_indices]
        if len(placed) == 1 and placed[0] in persistent_ancestors:
            exclusive_rooms[room.index, placed[0]] = persistent_ancestors[placed[0]]

    def uses_frozen(obj):
        seen = {obj.index}
        cur = obj
        while cur is not None:
            if any(re.search(r"\bfrozen\b", event_code(e)) for e in cur.events):
                return True
            parent = cur.parent_index
            if parent in seen or parent not in objects_by_id:
                break
            seen.add(parent)
            cur = objects_by_id[parent]
        return False

    ui = None
    for subtype in (75, 64, 74, 73, 0):
        ui = event_body(form, worlds + players, 8, subtype)
        if ui:
            break
    world = event_body(form, players, 8, 0) or event_body(form, worlds, 8, 0)
    gui = bool(ui and any(
        event.kind == 8 and event.subtype in (64, 74, 75) and
        any(action.code_id == ui[1].index for action in event.actions)
        for event in ui[0].events
    ))
    symbols = Symbols(form)
    if config.inputs.aliases:
        player_codes = []
        for pobj, _ in player_events:
            for subtype in (0, 1, 2):
                event = event_body(form, [pobj], 3, subtype)
                if event:
                    player_codes.append(event[1])
        map_player_input_reads(symbols, player_codes)
    fragments = defaultdict(list)
    footers = {}
    def address(code):
        return code.address + code.offset

    def footer(code, source):
        footers.setdefault(code.index, (code, []))[1].append(source)

    for position, defaults in (() if config.safe_minimal else save_marker_defaults(form, project)):
        fragments[position].append(defaults)

    # Early Studio runners do not provide the variable-by-name API.
    native_functions = {ref.name for ref in form.functions}
    ds_types = tuple(kind for kind, name in snapshot.DS_KINDS.items() if f"ds_{name}_create" in native_functions)
    code_entries = {code.name: address(code) for code in form.codes if code and code.length}
    extn_boot = next((code_entries[name] for name in form.extension_initializers if name in code_entries), None)
    global_boot = None
    if b"GLOB" in form.chunks and form.chunks[b"GLOB"][0] < form.chunks[b"GLOB"][1]:
        cur = form.cursor(b"GLOB")
        for index in (cur.i() for _ in range(cur.count(4))):
            if 0 <= index < len(form.codes) and (code := form.codes[index]) and code.length:
                global_boot = address(code)
                break
    ds_boot = extn_boot if extn_boot is not None else global_boot
    functions_by_name = {name.casefold(): name for name in sorted(native_functions)}
    early_vm = (form.version[0] == 1 and form.bytecode < 16
                and not {"variable_instance_exists", "variable_global_exists"} <= native_functions)
    if not early_vm and not config.safe_minimal:
        for obj in project.objects:
            event = next((event for event in obj.events if (event.kind, event.subtype) == (7, 4)), None)
            if event is None:
                continue
            for action in event.actions:
                if 0 <= action.code_id < len(form.codes):
                    defaults = spawn_entry_defaults(action.code, player_indices)
                    if defaults:
                        native_spawn = form.codes[action.code_id]
                        fragments[address(native_spawn)].append(defaults)

    def compile_snippet(source):
        if early_vm:
            source = re.sub(
                r'variable_global_exists\("([a-zA-Z_]\w*)"\)',
                lambda m: "true" if m[1].startswith("__iw_") else snapshot.presence(-5, m[1]),
                source,
            )
        return Assembler(symbols).compile(source)

    controller = endurance_controller(project)
    controllers = endurance_controllers(project)
    if controller and controller not in controllers:
        controllers = [controller, *controllers]
    gms2 = form.version[0] >= 2
    has_reverse = uses_reverse_gravity(project)
    slot_identity = crc32(form.data)
    vm_config = replace(config, start_slot=None, full_state=False)
    world_index = matches.world_objects[0].index if matches.world_objects else None
    startup = StartupAudio() if config.safe_minimal else startup_audio(project)
    string_rooms = () if config.safe_minimal else string_save_rooms(project)
    warp_save_map = (native_warp_save_map(project, native_functions)
                     if player_indices and not config.safe_minimal else None)
    create_player_function = "instance_create_depth" if gms2 else "instance_create"
    practice_init = room_arrival = room_ready = practice_step = speed_keepalive = speed_room_entry = ""
    if not config.safe_minimal:
        player_room_start = bool(player_indices) and any(
            (event.kind, event.subtype) == (7, 4)
            for obj in object_lineage(objects_by_id, objects_by_id[player_indices[0]])
            for event in obj.events
        )
        placed_rooms = [room.index for room in project.rooms
                        if any(inst.object_index in player_indices for inst in room.instances)]
        room_arrival = gms_practice_arrival(player_indices, create_player_function, placed_rooms)
        room_ready = gms_practice_arrival(player_indices, create_player_function)
        practice_step = gms_practice_step(player_indices, create_player_function, warp_save_map, string_rooms,
                                          early_vm, player_room_start=player_room_start)
        controller_index = len(form.table(b"OBJT"))
        practice_init, replay = defer_practice_saves(form, fragments, matches, player_indices, controller_index)
        practice_step += replay
        speed_keepalive = gms_speed_sync(gms2)
        speed_room_entry = gms_speed_room_entry(gms2)
    practice_main = main_step(
        vm_config, player_indices, gui=gui, controller=controllers or None,
        create_function="instance_create_depth" if gms2 else "instance_create",
        escape_ends_game=bool(project.settings.get("quit_key", 0) or
                              project.settings.get("flags", 0) & 0x800),
        game_overs=game_over_objects(project), has_reverse=has_reverse,
        slot_identity=slot_identity, vm_slots=True, early_vm=early_vm, world_index=world_index,
        boot_cleanup=boot_cleanup_objects(project, matches, config.start_room, startup),
        boot_world=boot_world_objects(project, matches) if config.start_room is not None else (), startup=startup,
    )
    if config.start_slot is not None:
        slot = int(config.start_slot)
        if not 1 <= slot <= 50:
            raise FormatError("VM 槽位必须在 1–50 之间")
        if config.start_room is None and not config.safe_minimal:
            practice_main += boot_restart_guard()
        practice_main += f"""
if (!global.__iw_start_done) {{
    global.__iw_start_done = 1;
    global.__iw_sl_slot = {slot}; global.__iw_sl_page = {(slot - 1) // 10};
    global.__iw_cmd_load = 1;
}}
"""
    seen_create_addrs = set()
    frozen_exists = ('variable_instance_exists(id, "frozen")' if not early_vm
                     else snapshot.presence(snapshot.SELF, "frozen"))
    platform_exists = ('variable_instance_exists(id, "onPlatform")' if not early_vm
                       else snapshot.presence(snapshot.SELF, "onPlatform"))
    bh_end_step = []
    air_jump_gates = {}
    for pobj, pcode in player_events:
        fragments[address(pcode)].append(restore_player(config, skip_original=True, has_reverse=has_reverse,
                                                         exclusive_rooms=exclusive_rooms))
        create = event_body(form, [pobj], 0, 0)
        if create and address(create[1]) not in seen_create_addrs:
            seen_create_addrs.add(address(create[1]))
            fragments[address(create[1])].append(init_state(config) + """
if ((global.__iw_restore || global.__iw_pp) && room == global.__iw_save_room) {
    x = global.__iw_save_x; y = global.__iw_save_y;
}
""")
        movement = form.gml(pcode.index)
        speed = player_jump_speed(movement, project=project, player=pobj)
        air_jump = native_air_jump_gates(symbols, pcode) if speed else {}
        air_jump_gates.update(air_jump)
        shoot = shoot_routes.get(pobj.index)
        shoot_call = ""
        if shoot:
            if form.version >= (2, 3):
                shoot_call = f"script_execute({shoot.index});"
            elif shoot.name in native_functions:
                shoot_call = f"{shoot.name}();"
        blocks = (pixel_nudge_blocks(project, movement, player=pobj)
                  if config.inputs.nudge or config.inputs.bunny_hop else None)
        jc = None
        if config.inputs.jump_cancel or config.inputs.bunny_hop:
            numeric_scripts = form.version >= (2, 3)
            pair = jump_cancel_actions(project, movement, numeric_scripts=numeric_scripts, player=pobj)
            if pair:
                held, pressed, jump, cut, dash_guard = pair
                if numeric_scripts:
                    jump_call = f"script_execute({jump.index});"
                    cut_call = cut if isinstance(cut, str) else f"script_execute({cut.index});"
                    jc = (held, pressed, jump_call, cut_call, dash_guard)
                else:
                    native_names = {jump.name} if isinstance(cut, str) else {jump.name, cut.name}
                    native_names.update(call.split("(", 1)[0] for call in (held, pressed) if call)
                    if native_names <= native_functions | {"keyboard_check", "keyboard_check_pressed"}:
                        cut_call = cut if isinstance(cut, str) else f"{cut.name}();"
                        jc = (held, pressed, f"{jump.name}();", cut_call, dash_guard)
            if config.inputs.bunny_hop and jc:
                bh = player_step(config, check_frozen=True, frozen_exists=frozen_exists, nudge_blocks=blocks,
                                 jc_actions=jc, player_indices=player_indices, platform_exists=platform_exists,
                                 phase="end_step", vertical_speed=speed or "vspeed")
                bh_end_step.append(f"with ({pobj.index}) {{ if (object_index == {pobj.index}) {{ {bh} }} }}")
        shoot_checks = None
        if shoot_call and not config.inputs.shoot_key:
            shoot_checks = vm_shot_checks(project, pobj, movement, shoot, functions_by_name)
        jump_pressed = None
        if form.version < (2, 3):
            jump = re.search(
                rf"\b(({SCRIPT_BUTTON_CHECK})_?pressed)\s*\(\s*global\.(?:jumpButton|buttonJump|button3)\s*\)",
                movement, re.I,
            )
            if jump and jump[1] in native_functions and jump[2].casefold() in functions_by_name:
                jump_pressed = jump[0]
        footer(pcode, player_step(config, shoot_call, check_frozen=uses_frozen(pobj),
                                  nudge_blocks=blocks, jc_actions=jc, shoot_checks=shoot_checks,
                                  jump_pressed=jump_pressed, frozen_exists=frozen_exists,
                                  native_jump=bool(air_jump), allow_jump=speed is not None, vertical_speed=speed or "vspeed",
                                  player_indices=player_indices, phase="step"))
    start = event_body(form, worlds, 7, 4)
    if start:
        room_start = init_state(config) + "global.__iw_rm_started = 1;\n"
        if config.inputs.bunny_hop:
            room_start += "global.__iw_bh_active = 0;\n"
        footer(start[1], room_start)
    if world:
        footer(world[1], init_state(config) + world_draw(player_indices))
    getters = {"draw_get_halign", "draw_get_valign"} <= {ref.name for ref in form.functions}
    if ui:
        footer(ui[1], overlay(config, gui, gms=True, camera=gms2, alignment_getters=getters,
                              player_index=player_indices))

    guards = set()
    pass_guards = set()
    for script in matches.kill_scripts:
        if 0 <= script.code_id < len(form.codes):
            code = form.codes[script.code_id]
            if code and code.length:
                guards.add(code.address + code.offset)
    # A collision that calls an already guarded script keeps its other effects,
    # unless it destroys/replaces the player before calling that script.
    guarded_names = {script.name.casefold() for script in matches.kill_scripts if script.name}
    for _, event in matches.kill_events:
        for action in event.actions:
            if not 0 <= action.code_id < len(form.codes):
                continue
            code = form.codes[action.code_id]
            text = action.code.casefold()
            if not (code and code.length):
                continue
            calls_guarded = any(re.search(rf"\b{re.escape(name)}\s*\(", text) for name in guarded_names)
            if calls_guarded:
                if "instance_destroy" in text or "instance_change" in text:
                    pass_guards.add(code.address + code.offset)
            else:
                guards.add(code.address + code.offset)
    all_guards = guards | pass_guards
    if player_events and config.kill_override is not None and (not all_guards or all_guards & fragments.keys()):
        raise FormatError("选定的死亡脚本或事件没有可独立注入的 VM 代码")
    sfx = death_sound(project, matches)
    guard = death_guard(config, sfx, gms2=gms2)
    pass_guard = death_guard(config, sfx, gms2=gms2, pass_through=True)
    for pos in guards:
        if pos not in fragments:
            fragments[pos].append(guard)
    for pos in pass_guards - guards:
        if pos not in fragments:
            fragments[pos].append(pass_guard)
    bindings = reserved_bindings(config.inputs, config.safe_minimal)
    if config.pause_key:
        bindings |= {config.pause_key}
    for obj in project.objects:
        for event in obj.events:
            if event.kind not in (5, 9, 10):
                continue
            allowed = native_allowed(event.subtype, bindings)
            if not allowed:
                continue
            for action in event.actions:
                if 0 <= action.code_id < len(form.codes) and (code := form.codes[action.code_id]) and code.length:
                    # Several events may share one CODE record.
                    condition = f"event_type == {event.kind} && event_number == {event.subtype}"
                    check = f"if ({condition} && !{allowed}) exit;"
                    if check not in fragments[address(code)]:
                        fragments[address(code)].append(check)
    vm_controller, writes = snapshot.install(
        form, project, symbols, fragments, compile_snippet, practice_main,
        init_state(vm_config, force=early_vm), slot_identity, early_vm, player_indices, gui or ui is None,
        "" if ui or config.safe_minimal else overlay(config, True, gms=True, camera=gms2,
                                                    alignment_getters=getters, player_index=player_indices),
        config.pause_key, inputs=config.inputs, world_index=world_index, sync_gain=not config.safe_minimal, startup=startup,
        ds_types=ds_types, ds_boot=ds_boot, room_arrival=room_arrival, room_ready=room_ready,
        practice_step=practice_step,
        speed=speed_keepalive, speed_room_entry=speed_room_entry,
        native_defaults="" if config.safe_minimal else practice_init + "\n" + native_save_defaults(
            form, project, matches, early_vm),
    )
    if bh_end_step:
        name = f"gml_Object_{vm_controller.name}_Step_2"
        paused = " || global.__iw_paused" if config.pause_key else ""
        code = f"if (global.__iw_restoring{paused}) exit;\n" + "\n".join(bh_end_step) + "\nexit;"
        symbols.string(name)
        vm_controller.events[3].append((2, len(form.codes) + len(vm_controller.codes)))
        vm_controller.codes.append((name, compile_snippet(code)))
    injections = {pos: compile_snippet("\n".join(parts))
                  for pos, parts in fragments.items()}
    gates = {} if config.safe_minimal else http_response_guards(symbols, project)
    gates.update(air_jump_gates)
    gates.update(native_hotkey_gates(symbols, initialized=early_vm, pause_key=config.pause_key,
                                    minimal=config.safe_minimal, inputs=config.inputs))
    for pos, gate in gates.items():
        if pos in injections:
            raise FormatError("原生热键检查与事件入口重合")
        injections[pos] = gate
    tails = {index: (code, compile_snippet("\n".join(parts)))
             for index, (code, parts) in footers.items()}
    inline = alignment_tracking(symbols) if (ui or not config.safe_minimal) and not getters else {}
    inline.update(writes)
    if not config.safe_minimal:
        deactivate_names = {"instance_deactivate_all", "instance_deactivate_region", "instance_deactivate_object"}
        reactivate_code = f"if (!instance_exists({vm_controller.object_id})) instance_activate_object({vm_controller.object_id});"
        reactivate_positions = set()
        reactivate_footer_codes = set()
        for code in form.codes:
            if code is None:
                continue
            ins_list = code.instructions
            for idx, ins in enumerate(ins_list):
                if ins.opcode == 0xD9 and (ref := form.references.get(ins.address)) and ref.name in deactivate_names:
                    after_idx = idx + 2 if (idx + 1 < len(ins_list) and ins_list[idx + 1].opcode == 0x9E) else None
                    if after_idx is not None and after_idx < len(ins_list):
                        pos = ins_list[after_idx].address
                        if pos not in inline and pos not in injections:
                            reactivate_positions.add(pos)
                            continue
                    reactivate_footer_codes.add(code.index)
        if reactivate_positions:
            reactivate_snippet = compile_snippet(reactivate_code)
            for pos in reactivate_positions:
                inline[pos] = reactivate_snippet
        for code_idx in reactivate_footer_codes:
            footers.setdefault(code_idx, (form.codes[code_idx], []))[1].append(reactivate_code)
        if reactivate_footer_codes:
            tails = {index: (code, compile_snippet("\n".join(parts)))
                     for index, (code, parts) in footers.items()}
    if not config.safe_minimal and (config.start_room is not None or config.start_slot is not None):
        restart_calls = {
            ins.address for code in form.codes if code for ins in code.instructions
            if ins.opcode == 0xD9 and (ref := form.references.get(ins.address)) and ref.name == "game_restart"
        }
        if restart_calls:
            marker = compile_snippet(f"""
if (instance_exists({vm_controller.object_id})) {{
    if (global.__iw_start_done) {{
        if (!directory_exists("iw_sl")) directory_create("iw_sl");
        global.__iw_restart_file = file_text_open_write({_GM8_RESTART_PATH});
        if (global.__iw_restart_file >= 0) file_text_close(global.__iw_restart_file);
    }}
}}
""")
            inline.update(dict.fromkeys(restart_calls, marker))
    if not config.safe_minimal and project.metadata["sounds"]:
        track_audio_calls(symbols, vm_controller, inline, injections)
    track_ds_calls(symbols, ds_types, inline, injections)
    if player_indices and not config.safe_minimal:
        guard_practice_loads(symbols, project, inline, injections, vm_controller.object_id)
    save_name = isolated_save_name(project.source.path, project.metadata.get("name") or "")
    reserved_keys = {code & 255 for code in bindings}
    if not config.safe_minimal:
        reserved_keys.add(27)  # The slot menu handles Escape before forwarding game exit.
    return relocate_form(form, symbols, injections, tails, inline, controller=vm_controller, save_name=save_name,
                         reserved_keys=reserved_keys)


def patch_game(source, out, config, *, parsed=None):
    if source.yyc:
        raise FormatError(YYC_PATCH_MESSAGE)
    if source.engine == "gms_embedded":
        raise FormatError("该内嵌 FORM 无独立 runner，暂不支持写回封装")
    out = output_path(out)
    original = source.path.parent.resolve()
    if out.is_relative_to(original):
        raise FormatError("GMS 补丁输出目录须位于原游戏目录之外")
    if source.engine == "gms_loose":
        if parsed is None:
            parsed = read_game(load_form(source), source)
        result = patch_data(None, source, config, parsed=parsed)
        destination = out / source.path.name
        if destination.resolve().is_relative_to(original):
            raise FormatError("data.win 输出与原游戏目录重合")
        copy_game_files(original, out, exclude=source.path, original=original, skip_blocked=True)
        replace_file(destination, result)
    else:
        with workspace_temp() as tmp:
            base = Path(tmp) / "game"
            win = unpack_game(source, base)
            if parsed is None:
                parsed = read_game(win.read_bytes(), source)
            result = patch_data(None, source, config, parsed=parsed)
            replace_file(win, result)
            copy_game_files(base, out, original=original)
            destination = out / win.relative_to(base)
    project, form = parsed
    for exe in destination.parent.glob("*.exe"):
        if not exe.resolve().is_relative_to(original):
            repair_gms_runner_pe(exe)
    if form.version[0] < 2 and not destination.parent.resolve().is_relative_to(original):
        repair_gms_options_ini(destination.parent)
    seed_isolated_saves(project.source.path, project.metadata.get("name") or "")
    return destination


def repair_gms_options_ini(out_dir: Path, *, min_margin: int = GMS14_MIN_SLEEP_MARGIN) -> bool:
    """Raise GMS 1.4 options.ini SleepMargin to avoid Win11 per-process 15.625ms timer stutter."""
    ini_path = Path(out_dir) / "options.ini"
    if not ini_path.is_file():
        replace_file(ini_path, f"[Windows]\nSleepMargin={min_margin}\n".encode("utf-8"))
        return True
    try:
        raw = ini_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    lines = raw.splitlines(keepends=True)
    in_windows = False
    has_windows = False
    windows_insert_at = len(lines)
    updated = False
    found_key = False
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_windows:
                windows_insert_at = index
            in_windows = stripped[1:-1].strip().casefold() == "windows"
            if in_windows:
                has_windows = True
                windows_insert_at = index + 1
            continue
        if in_windows:
            if stripped and not stripped.startswith((";", "#")):
                windows_insert_at = index + 1
            match = re.match(r"^(\s*SleepMargin\s*=\s*)(-?\d+)(.*)$", line, re.I)
            if match:
                found_key = True
                current = int(match.group(2))
                if 0 <= current < min_margin:
                    eol = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")
                    rest = match.group(3).rstrip("\r\n")
                    lines[index] = f"{match.group(1)}{min_margin}{rest}{eol}"
                    updated = True
                break
    if not found_key:
        eol = "\r\n" if "\r\n" in raw else "\n"
        if has_windows:
            if windows_insert_at > 0 and not lines[windows_insert_at - 1].endswith(("\n", "\r")):
                lines[windows_insert_at - 1] += eol
            lines.insert(windows_insert_at, f"SleepMargin={min_margin}{eol}")
        else:
            if lines and not lines[-1].endswith(("\n", "\r")):
                lines[-1] += eol
            lines.append(f"[Windows]{eol}SleepMargin={min_margin}{eol}")
        updated = True
    if not updated:
        return False
    replace_file(ini_path, "".join(lines).encode("utf-8"))
    return True


def repair_gms_runner_pe(exe_path: Path) -> bool:
    """Clear bogus IMAGE_SCN_MEM_WRITE on .rdata of 2015-2016 GMS 1.4 runners (fixes Win11 R6002)."""
    path = Path(exe_path)
    if not path.is_file():
        return False
    try:
        data = path.read_bytes()
    except OSError:
        return False
    if len(data) < 0x40 or not data.startswith(b"MZ"):
        return False
    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    if pe_off + 24 > len(data) or data[pe_off:pe_off + 4] != b"PE\0\0":
        return False
    machine, num_sections = struct.unpack_from("<HH", data, pe_off + 4)
    opt_size = struct.unpack_from("<H", data, pe_off + 20)[0]
    sec_off = pe_off + 24 + opt_size
    if machine != 0x014C or opt_size < 2 or sec_off + num_sections * 40 > len(data):
        return False
    if struct.unpack_from("<H", data, pe_off + 24)[0] != 0x010B:
        return False
    sections = {}
    for i in range(num_sections):
        entry = sec_off + i * 40
        name = data[entry:entry + 8].rstrip(b"\0")
        flags = struct.unpack_from("<I", data, entry + 36)[0]
        sections[name] = (entry + 36, flags)
    if not {b".text", b".rdata", b".mydata"} <= sections.keys():
        return False
    if any(name.upper().startswith(b"UPX") for name in sections):
        return False
    rdata_pos, rdata_flags = sections[b".rdata"]
    if not (rdata_flags & 0x80000000):
        return False
    buf = bytearray(data)
    struct.pack_into("<I", buf, rdata_pos, rdata_flags & ~0x80000000)
    replace_file(path, bytes(buf))
    return True
