"""Patch selected compressed GameMaker Classic resources."""

from dataclasses import replace
import re
import zlib

from ..cheats import (
    GM8_PAUSED_IPC_EVENT, JUMP_PRESS, JUMP_RELEASE, _GML_TEXT, _GM8_RESTART_PATH, _closing_delimiter,
    _without_comments, classic_input_checks, classic_jump_input, classic_shot_input, classic_vflip,
    boot_cleanup_objects, boot_world_objects, death_guard,
    game_over_objects, gm8_draw, hit_counter_draw, init_state,
    jump_cancel_actions, live_sync_cmd, live_sync_state, main_step, minimal_config, override_matches,
    pixel_nudge_blocks, player_jump_speed, player_routes, player_step, refresh_air_jumps, restore_player, slot_sync_cmd,
    speed_tail, startup_audio, StartupAudio, string_save_rooms, uses_reverse_gravity,
)
from ..heuristics import (
    SCRIPT_CALL, SCRIPT_EXECUTE, SHOOT_PRESS, action_script_call, analyze, collision_player_roles, endurance_controllers,
    event_code, inherited_events, safe_world_host, shoot_key,
)
from ..hotkeys import native_allowed, reserved_bindings
from ..models import Cursor, FormatError, copy_game_files, output_path, pack, pascal, replace_file, u32
from .crypto import reencrypt
from .reader import SETTINGS_HEAD, InflatedCursor, asset_data, read_game


MARKER = b"// iwtoolkit\n"
_DIRECT_INPUT = re.compile(
    rb'//[^\r\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'
    rb"'[^']*'|(?P<input>\bkeyboard_check_direct)(?=\s*\()", re.I,
)
_KEY_CODES = {
    **{f"vk_f{n}".encode(): 111 + n for n in range(1, 13)},
    b"vk_pageup": 33, b"vk_pagedown": 34, b"vk_end": 35, b"vk_home": 36,
    b"vk_left": 37, b"vk_up": 38, b"vk_right": 39, b"vk_down": 40,
    b"vk_insert": 45, b"vk_delete": 46, b"vk_enter": 13, b"vk_space": 32,
}
_LITERAL_CHECK = re.compile(
    _GML_TEXT.pattern.encode("ascii")
    + rb"""|\.\s*keyboard_check|(?<![\w.\x80-\xff])keyboard_check(?:_direct|_pressed|_released)?\s*\(\s*"""
      rb"""(?:(?P<vk>vk_\w+)|(?P<number>\d{1,3})|ord\s*\(\s*(?P<q>["'])(?P<char>[A-Z0-9\[\]])(?P=q)\s*\))\s*\)""",
    re.I,
)


def guard_native_checks(code, bindings):
    """Preserve the source encoding while gating literal native keyboard reads."""
    def gate(match):
        if not match.lastgroup:
            return match[0]
        if match["vk"]:
            key = _KEY_CODES.get(match["vk"].lower())
        elif match["char"]:
            key = ord(match["char"])
        else:
            key = int(match["number"])
        if key and (allowed := native_allowed(key, bindings)):
            return b"(" + match[0] + b" && " + allowed.encode("ascii") + b")"
        return match[0]

    return _LITERAL_CHECK.sub(gate, code)


_RESTART_CALL = re.compile(
    _GML_TEXT.pattern.encode("ascii") + rb"|(?P<restart>(?<![\w.])game_restart\s*\(\s*\)\s*;)", re.I,
)
_RESTART_MARK = (
    'if (variable_global_exists("__iw_start_done")) { if (global.__iw_start_done) { '
    f'var iw_rf; iw_rf = file_text_open_write({_GM8_RESTART_PATH}); '
    'if (iw_rf >= 0) file_text_close(iw_rf); } } '
).encode("ascii")


_DEACTIVATE_CALLS = {"instance_deactivate_all", "instance_deactivate_region", "instance_deactivate_object"}


def _called_functions(code):
    return set(SCRIPT_CALL.findall(_GML_TEXT.sub(" ", code or "").casefold()))


def _deactivating_calls(scripts):
    script_calls = {script.name.casefold(): _called_functions(script.code) for script in scripts if script.name}
    deactivating = _DEACTIVATE_CALLS.copy()
    while True:
        wrappers = {name for name, calls in script_calls.items() if calls & deactivating}
        if wrappers <= deactivating:
            return deactivating
        deactivating.update(wrappers)


def _mark_restarts(code):
    return _RESTART_CALL.sub(lambda m: b"{ " + _RESTART_MARK + m[0] + b" }" if m["restart"] else m[0], code)


def _edit_action_code(action, *, map_input, guard_restart, air_jump=False, bindings=()):
    """Update the stored GML field without re-encoding the original action."""
    cur = Cursor(action.raw)
    cur.skip(32)
    cur.blob()  # Function name.
    offset = cur.pos
    code = cur.blob()
    if action.details["kind"] == 7:
        cur.skip(52)  # Parameter types, applies-to fields and argument count.
        argument_offset = cur.pos
        argument = cur.blob()
        if argument:
            offset, code = argument_offset, argument
    edited = _DIRECT_INPUT.sub(lambda m: b"keyboard_check" if m.lastgroup else m[0], code) if map_input else code
    if air_jump:
        refreshed = refresh_air_jumps(edited.decode("latin1"))
        if refreshed is not None:
            edited = refreshed.encode("latin1")
    if guard_restart:
        edited = _mark_restarts(edited)
    if bindings:
        edited = guard_native_checks(edited, bindings)
    return action.raw[:offset] + pascal(edited) + action.raw[offset + 4 + len(code):]


def find_death_sound_stmt(project, plain, matches):
    """Return a safe GML statement that plays the game's authentic IW death SFX (GM8 / FMOD / SS / Caster)."""
    bad_words = ("music", "bgm", "gameover", "song", "ondeath", "on_death")
    music_extensions = {"mp3", "ogg", "mid", "midi", "wma", "wmv"}
    default_names = {"snddeath", "snd_death", "sdeath", "sedeath", "death", "sound_death"}
    sounds = {}
    for idx, block in enumerate(project.metadata.get("groups", {}).get("sounds", ())):
        cur = InflatedCursor(plain, block)
        if cur.flag():
            name = cur.string().casefold()
            if name:
                kind, ext = 0, ""
                try:
                    cur.u()  # Sound resource version.
                    kind = cur.u()
                    ext = cur.string()
                except FormatError:
                    # Minimal sound blocks can end after the name.
                    pass
                is_music = (kind in (1, 3) or ext.strip().casefold().lstrip(".") in music_extensions
                            or any(word in name for word in bad_words))
                sounds[name] = None if is_music else idx

    code_blobs = [s.code for s in matches.kill_scripts]
    for obj in project.objects:
        low = obj.name.casefold()
        if "death" in low or "gameover" in low or "blood" in low:
            code_blobs.extend(event_code(e) for e in obj.events)

    global_names = {
        name.casefold()
        for blob in (
            [script.code for script in project.scripts]
            + [event_code(event) for obj in project.objects for event in obj.events if event.kind == 0]
            + [room.creation_code for room in project.rooms]
        )
        for declaration in re.findall(r"\bglobalvar\s+([\w,\s]+);", blob, re.I)
        for name in re.findall(r"\b[a-zA-Z_]\w*\b", declaration, re.ASCII)
    }
    constants = {name.decode('ascii', 'ignore').casefold() for name, _ in project.metadata['constants']}
    external_music_vars = set()
    load_call = re.compile(
        _GML_TEXT.pattern + r"|(?<![\w.])(?P<target>(?:global\.)?[a-zA-Z_]\w*)\s*=\s*"
        r"(?P<loader>SS_LoadSound|FMODSoundAdd|caster_load)\s*\(", re.I,
    )
    music_file = re.compile(r"\.(?:" + "|".join(sorted(music_extensions)) + r")\b", re.I)
    sources = [script.code for script in project.scripts]
    sources.extend(event_code(event) for obj in project.objects for event in obj.events)
    for source in sources:
        source = _without_comments(source)
        for match in load_call.finditer(source):
            if match["target"] is None:
                continue
            start = match.end() - 1
            args = source[start + 1:_closing_delimiter(source, start, "(", ")")]
            if music_file.search(args) or (match["loader"].casefold() == "ss_loadsound"
                                           and re.search(r",\s*1\s*$", args)):
                external_music_vars.add(match["target"].casefold().removeprefix("global."))

    def extension_call(function, argument, extra):
        low = argument.casefold()
        if (low.removeprefix("global.") in external_music_vars or
                (low in sounds and sounds[low] is None) or any(word in low for word in bad_words)):
            return ""
        if low in constants:
            return f"{function}({argument}{extra});"
        if low.startswith("global.") or low in global_names:
            field = argument.split(".")[-1]
            return f'if (variable_global_exists("{field}")) {function}({argument}{extra});'
        return ""

    def native_sound(index):
        return f"if (sound_exists({index})) {{ sound_stop({index}); sound_play({index}); }}"

    native_call = re.compile(
        r"\b(?:sound_play|audio_?play_?sound|play_?sound|scr_?play_?sound)\s*\(\s*([a-zA-Z_]\w*)\s*(?=[,)])",
        re.I,
    )
    auxiliary_sound = ""
    death_name = re.compile(r"death|die|kill|splat|oof|hurt|hit", re.I)
    for position, blob in enumerate(code_blobs):
        blob = _GML_TEXT.sub(" ", blob)
        for function in ("FMODSoundPlay", "SS_PlaySound", "caster_play"):
            pattern = rf"\b{function}\s*\(\s*((?:global\.)?[a-zA-Z_]\w*)\s*((?:,\s*-?\d+(?:\.\d+)?)*)\s*\)"
            for argument, extra in re.findall(pattern, blob, re.I | re.ASCII):
                statement = extension_call(function, argument, extra)
                if statement:
                    if position >= len(matches.kill_scripts) and not death_name.search(argument):
                        auxiliary_sound = auxiliary_sound or statement
                    else:
                        return statement
        rejected_music = False
        for m in native_call.finditer(blob):
            name = m[1].casefold()
            hit = sounds.get(name)
            if hit is not None:
                if position >= len(matches.kill_scripts) and not death_name.search(name):
                    auxiliary_sound = auxiliary_sound or native_sound(hit)
                else:
                    return native_sound(hit)
            rejected_music |= name in sounds
        if position == 0 and matches.kill_scripts and rejected_music:
            # Keep the generic cue when the primary death script plays music.
            default = next((idx for name, idx in sounds.items()
                            if idx is not None and name in default_names), None)
            if default is not None:
                return native_sound(default)

    # 2. Fallback: score GM8 sound resource names
    best = None
    for low, idx in sounds.items():
        if idx is None:
            continue
        score = 0
        if low in default_names:
            score = 100
        elif "death" in low:
            score = 70
        elif "die" in low or "kill" in low or "splat" in low:
            score = 40
        if score and (best is None or score > best[0]):
            best = (score, idx)
    if best is not None:
        return native_sound(best[1])
    return auxiliary_sound


_NATIVE_AIR_JUMP = re.compile(
    rb"(\bif[ \t]*\([ \t]*(?:djump|doublejump)[ \t]*==[ \t]*1[ \t]*\)[ \t]*(?:or|\|\|)[ \t]*)"
    rb"((?:global\.)?(?:infinite|infinite_?jumps?|infjump))\b",
    re.I,
)


def native_jump_patch(code):
    text = _GML_TEXT.sub(lambda match: " " * len(match[0]), code.decode("latin1"))
    matches = list(_NATIVE_AIR_JUMP.finditer(text.encode("latin1")))
    if len(matches) != 1:
        return None
    start, end = matches[0].span(2)
    return (b'var iw_allow_air_jump; iw_allow_air_jump = 0;\n'
            b'if (variable_global_exists("__iw_jump")) iw_allow_air_jump = global.__iw_jump;\n'
            + code[:start] + b"(" + code[start:end] + b" || iw_allow_air_jump)" + code[end:])


def _pulse_input(code, pattern, key, flag, *, normalize):
    pattern = re.compile(_GML_TEXT.pattern + rf"|(?P<input>{pattern.pattern})", re.I)
    matches_key = normalize(key)
    edited = pattern.sub(
        lambda m: f"({m[0]} || global.{flag})" if m["input"] and normalize(m[3]) == matches_key else m[0],
        code,
    )
    if edited != code:
        return f'if (!variable_global_exists("{flag}")) global.{flag} = 0;\n' + edited
    return code


def code_action(code):
    return (pack(440, 1, 603, 7, 0, 0, 1, 2) + pascal(b"") + pascal(b"")
            + pack(1, 8, 1, 0, 0, 0, 0, 0, 0, 0, -1, 0, 8)
            + pascal(MARKER + code.encode("ascii")) + pascal(b"0") * 7 + pack(0))


def _compress_opts(raw, level, mem=8, strategy=zlib.Z_DEFAULT_STRATEGY):
    co = zlib.compressobj(level, zlib.DEFLATED, 15, mem, strategy)
    return co.compress(raw) + co.flush(zlib.Z_FINISH)


def _compress_exact_size(raw, target):
    """Return a valid RFC 1950 zlib stream (zero trailing bytes) of exact length `target`, or None."""
    for level in (6, 7, 5, 8, 4, 9, 3, 2, 1):
        compressed = zlib.compress(raw, level)
        if len(compressed) == target:
            return compressed
    candidates = []
    for strat in (zlib.Z_DEFAULT_STRATEGY, zlib.Z_FILTERED, zlib.Z_RLE, zlib.Z_HUFFMAN_ONLY):
        for level in (9, 8, 7, 6, 5, 4, 3, 2, 1):
            for mem in (8, 9, 7, 6, 5, 4):
                compressed = _compress_opts(raw, level, mem, strat)
                if len(compressed) == target:
                    return compressed
                diff = target - len(compressed)
                if 0 < diff < 64 and strat == zlib.Z_DEFAULT_STRATEGY and mem == 8:
                    candidates.append(level)
    # Try split-point Z_SYNC_FLUSH inside the deflate stream to hit exact target size.
    n = len(raw)
    if n >= 2:
        levels = candidates[:3] if candidates else [9, 6, 1]
        for level in levels:
            for split in range(1, min(n, 256)):
                co = zlib.compressobj(level, zlib.DEFLATED, 15, 8, zlib.Z_DEFAULT_STRATEGY)
                out = co.compress(raw[:split]) + co.flush(zlib.Z_SYNC_FLUSH)
                out += co.compress(raw[split:]) + co.flush(zlib.Z_FINISH)
                if len(out) == target:
                    return out
    return None


def _compress_aligned_mod4(raw, target_mod4):
    """Keep GM8's dword alignment without trailing bytes after the zlib stream."""
    default = zlib.compress(raw, 6)
    if len(default) % 4 == target_mod4:
        return default
    for level in (5, 7, 4, 8, 3, 9, 2, 1):
        compressed = zlib.compress(raw, level)
        if len(compressed) % 4 == target_mod4:
            return compressed
    # Four empty, non-final fixed-Huffman blocks (10 bits each) add five
    # bytes inside DEFLATE, leaving the original block and Adler-32 intact.
    empty_blocks = bytes.fromhex("02 08 20 80 00")
    padding = empty_blocks * ((target_mod4 - len(default)) % 4)
    return default[:2] + padding + default[2:]


def runner_hotkey_edit(plain, context, settings, bindings):
    reserved = {key & 255 for key in bindings}
    keys = ["esc_close_game"]  # Forwarded by main_step when the slot menu is closed.
    if 112 in reserved:
        keys.append("f1_help_menu")
    if reserved.intersection((116, 117)):
        keys.append("f5_save_f6_load")
    if 120 in reserved:
        keys.append("f9_screenshot")
    conflicts = [key for key in keys if settings[key]]
    if not conflicts:
        return None
    start = context.header_offset
    orig_clen = u32(plain, start)
    end = start + 4 + orig_clen
    settings_raw = bytearray(asset_data(plain, (start, end)))
    for key in conflicts:
        field = 4 * SETTINGS_HEAD.index(key)
        settings_raw[field:field + 4] = pack(0)
    raw_bytes = bytes(settings_raw)
    compressed = _compress_exact_size(raw_bytes, orig_clen)
    if compressed is None:
        compressed = zlib.compress(raw_bytes, level=6)
    return start, end, pack(len(compressed)) + compressed


def boot_save_call(project, matches, config, numeric_script_calls, isolated_output):
    if not isolated_output or config.safe_minimal or config.start_room is None or not numeric_script_calls:
        return ""
    room = next((room for room in project.rooms if room.index == config.start_room), None)
    if room is None or re.search(r"menu|title", room.name, re.I):
        return ""
    for script in matches.save_scripts:
        code = _without_comments(script.code)
        if not re.search(r"\b(?:ini_write_\w+|file_(?:text|bin)_write_\w+|game_save)\s*\(", code, re.I):
            continue
        # The no-argument call supplies zero as argument0. Leave other calling
        # conventions and scripts that change directory or leave the room alone.
        if re.search(r"\bargument(?:[1-9]\d*|_count)\b|\bargument\s*\[(?!\s*0\s*\])"
                     r"|\b(?:set_working_directory|environment_get_variable|room_goto\w*|room_restart"
                     r"|game_(?:restart|end|load)|execute_(?:program|shell))\s*\("
                     r"""|["'](?:[a-z]:|[\\/]|\.{2}[\\/])""", code, re.I):
            continue
        return f"script_execute({script.index});"
    return ""


def patch_data(data, source, config, *, parsed=None, isolated_output=False):
    project, original, context = parsed if parsed is not None else read_game(data, source, lazy=True)
    plain = bytearray(original)
    if config.safe_minimal:
        config = replace(minimal_config(config), full_state=True)
    elif config.full_state and config.inputs.hotkey("slot_menu"):
        # OpenGMK manages slots externally, so its GML has no slot menu.
        overrides = dict(config.inputs.overrides, slot_menu=0)
        config = replace(config, inputs=replace(config.inputs, overrides=tuple(overrides.items())))
    bindings = reserved_bindings(config.inputs, config.safe_minimal)
    guard_restarts = not config.safe_minimal and (config.start_room is not None or config.start_slot is not None)
    matches = override_matches(project, analyze(project), config)
    shot_args = {}
    player_steps, shoot_routes = player_routes(project, matches, config, shot_args=shot_args)
    numeric_script_calls = all(script.name.casefold() != "script_execute" for script in project.scripts)
    if not numeric_script_calls:
        shoot_routes.clear()
    if not player_steps:
        matches.kill_scripts.clear()
        matches.kill_events.clear()
    if any(obj.name.startswith("iwtoolkit_overlay_") or any("// iwtoolkit" in event_code(e) for e in obj.events)
           for obj in project.objects):
        raise FormatError("游戏已经包含 iwtoolkit 补丁")
    script_call = ""
    if config.use_save_script and matches.save_scripts and numeric_script_calls:
        script_call = f"script_execute({matches.save_scripts[0].index});"
    edits = {}

    def edit_event(obj, kind, subtype, code, first=False):
        _obj, existing_edits, new_edits = edits.setdefault(obj.index, (obj, {}, {}))
        action = code_action(code)
        for event in obj.events:
            if (event.kind, event.subtype) == (kind, subtype):
                entry = existing_edits.setdefault((kind, subtype), [event, [], []])
                (entry[1] if first else entry[2]).append(action)
                return
        entry = new_edits.setdefault((kind, subtype), [[], []])
        (entry[0] if first else entry[1]).append(action)

    objects = {obj.index: obj for obj in project.objects}

    def has_event(obj, kind, subtype=0):
        return any((event.kind, event.subtype) == (kind, subtype) for event in obj.events)

    def inherits(obj, kind, subtype=0):
        seen = {obj.index}
        parent = obj.parent_index
        while parent in objects and parent not in seen:
            seen.add(parent)
            obj = objects[parent]
            if has_event(obj, kind, subtype):
                return True
            parent = obj.parent_index
        return False

    def ancestors(obj):
        seen = {obj.index}
        parent = obj.parent_index
        result = []
        while parent in objects and parent not in seen:
            seen.add(parent)
            anc = objects[parent]
            result.append(anc)
            parent = anc.parent_index
        return result

    def uses_frozen(obj):
        for cur in (obj, *ancestors(obj)):
            if any(re.search(r"\bfrozen\b", event_code(e)) for e in cur.events):
                return True
        return False

    player_objs = [obj for obj in matches.player_objects if obj.index in player_steps]
    player_indices = [obj.index for obj in player_objs]
    player_id_set = set(player_indices)
    mapped_inputs = set()
    pulse_scripts = {}
    shot_checks = {}
    rapid_pulses = set()
    practice_routes = {}
    ground_jumps = set()
    nudge_blocks = {}
    jump_speeds = {}
    jump_inputs = {}
    flipped = set()

    def register_pulse(script, pattern, key, flag, normalize):
        source = script.code
        if _pulse_input(source, pattern, key, flag, normalize=normalize) == source:
            return False
        pulse_scripts.setdefault(script.index, {})[pattern, normalize(key), flag] = (pattern, key, flag, normalize)
        return True

    def input_key(value):
        return re.sub(r"\s+", "", value).casefold()

    for obj in player_objs:
        index = obj.index
        movement = player_steps[index]
        jump_speeds[index] = player_jump_speed(movement, project=project, player=obj)
        if classic_vflip(project, obj, movement):
            flipped.add(index)
        if config.inputs.nudge or config.inputs.bunny_hop or config.inputs.jump_cancel:
            nudge_blocks[index] = pixel_nudge_blocks(project, movement, player=obj)
        if not numeric_script_calls:
            continue
        if shoot := shoot_routes.get(index):
            binding = classic_shot_input(project, obj, movement, shoot)
            if binding:
                shot_checks[index] = classic_input_checks(project, *binding)
            key = binding[1] if binding else "90"
            if register_pulse(shoot, SHOOT_PRESS, key, "__iw_rf_fire", shoot_key):
                rapid_pulses.add(index)
        jump_inputs[index] = classic_jump_input(project, obj, movement, original)
        if not (config.inputs.jump_cancel or config.inputs.bunny_hop):
            continue
        pair = jump_cancel_actions(project, movement, numeric_scripts=True, player=obj, gm8_data=original)
        if pair is None:
            continue
        held, pressed, jump, cut, dash_guard = pair
        if re.fullmatch(r"(?:\w+_)?ground_jump\d*", jump.name, re.I):
            ground_jumps.add(index)
        jump_call = f"script_execute({jump.index});"
        key = re.fullmatch(r"(?:keyboard_check_pressed\(|script_execute\(\d+,\s*|key_pressed\[)(.+)[)\]]", pressed)[1]
        if register_pulse(jump, JUMP_PRESS, key, "__iw_jc_fire", input_key):
            jump_call = f"global.__iw_jc_fire = 1; {jump_call} global.__iw_jc_fire = 0;"
        cut_call = cut if isinstance(cut, str) else f"script_execute({cut.index});"
        if not isinstance(cut, str) and register_pulse(cut, JUMP_RELEASE, key, "__iw_jc_release", input_key):
            cut_call = f"global.__iw_jc_release = 1; {cut_call} global.__iw_jc_release = 0;"
        practice_routes[index] = (held, pressed, jump_call, cut_call, dash_guard)
    frozen_exists = 'variable_local_exists("frozen")'

    def added_controls(obj):
        index = obj.index
        speed = jump_speeds[index]
        shoot = shoot_routes.get(index)
        shoot_call = ""
        if shoot:
            args = "".join(f", {arg}" for arg in shot_args[index])
            shoot_call = f"script_execute({shoot.index}{args});"
        return player_step(config, shoot_call, check_frozen=uses_frozen(obj),
                           rf_flag=index in rapid_pulses, shoot_checks=shot_checks.get(index),
                           native_jump=index in jump_actors, jump_pressed=jump_inputs.get(index),
                           nudge_blocks=nudge_blocks.get(index), jc_actions=practice_routes.get(index),
                           frozen_exists=frozen_exists, allow_jump=speed is not None,
                           vertical_speed=speed or "vspeed", vflip=index in flipped,
                           player_indices=player_indices, phase="step", ground_jump=index in ground_jumps)

    if config.inputs.aliases:
        for obj in player_objs:
            for subtype in range(3):
                source_event = next(((owner, event) for owner in (obj, *ancestors(obj))
                                     for event in owner.events if (event.kind, event.subtype) == (3, subtype)), None)
                if source_event:
                    owner, event = source_event
                    if "keyboard_check_direct" in event_code(event).lower():
                        se = edits.setdefault(owner.index, (owner, {}, {}))[1]
                        se.setdefault((3, subtype), [event, [], []])
                        mapped_inputs.add((owner.index, subtype))
    jump_scripts = {}
    jump_actions = set()
    jump_actors = set()
    scripts_by_token = {script.name.casefold(): script for script in project.scripts if script.name}
    scripts_by_token.update((str(script.index), script) for script in project.scripts)
    jump_edits = {}

    for obj in player_objs:
        codes = []
        for owner, event in inherited_events(objects, obj, (3, 5, 9, 10, 11)):
            codes.append(event_code(event))
            for action in event.actions:
                if action.code and refresh_air_jumps(action.code) is not None:
                    jump_actions.add(id(action))
                    jump_actors.add(obj.index)
                    edits.setdefault(owner.index, (owner, {}, {}))[1].setdefault((event.kind, event.subtype),
                                                                                  [event, [], []])
                if command := action_script_call(action):
                    codes.append(command)
        seen = set()
        for code in codes:
            code = _GML_TEXT.sub(" ", code)
            for token in SCRIPT_CALL.findall(code) + SCRIPT_EXECUTE.findall(code):
                script = scripts_by_token.get(token.casefold())
                if script is None or script.index in seen:
                    continue
                index = script.index
                seen.add(index)
                codes.append(script.code)
                if index not in jump_edits:
                    raw = asset_data(plain, script.block)
                    pos = script.source_offset
                    size = u32(raw, pos)
                    original_code = raw[pos + 4:pos + 4 + size]
                    patched_jump = native_jump_patch(original_code)
                    if patched_jump is None:
                        refreshed = refresh_air_jumps(original_code.decode("latin1"))
                        patched_jump = refreshed.encode("latin1") if refreshed is not None else None
                    jump_edits[index] = patched_jump
                if jump_edits[index] is not None:
                    jump_scripts[index] = script
                    jump_actors.add(obj.index)
    has_reverse = uses_reverse_gravity(project)
    controllers = endurance_controllers(project)
    host = None if config.full_state else safe_world_host(project, matches)
    object_blocks = project.metadata["groups"]["objects"]
    room_blocks = project.metadata["groups"]["rooms"]
    overlay_index = len(object_blocks)
    spawn_overlay = (
        f"if (!instance_exists({overlay_index})) {{\n"
        f"    instance_activate_object({overlay_index});\n"
        f"    if (!instance_exists({overlay_index})) instance_create(0, 0, {overlay_index});\n"
        f"}}\n"
    )
    slot_identity = zlib.crc32(original)
    if slot_identity >= 2**31:
        slot_identity -= 2**32  # GM8 text files write 32-bit integer fields as signed.
    arena = None
    if not config.full_state:
        from . import emperor, last_tis, museum, room_snapshot
        from .arena import arena_slot_code, find_arenas

        room_scene = {}
        for snapshot in (museum.SNAPSHOT, last_tis.SNAPSHOT, emperor.SNAPSHOT):
            if slot_identity == snapshot.identity:
                room_scene = {"room_scene": snapshot.code(), "value_limit": room_snapshot.LIMIT}
                if snapshot is emperor.SNAPSHOT:
                    room_scene["scene_timeline"] = snapshot.marker
                break
        arena = arena_slot_code(find_arenas(project, (*player_indices, *([host.index] if host else []))),
                                slot_identity, **room_scene)
    startup = StartupAudio() if config.safe_minimal else startup_audio(project)
    string_rooms = () if config.safe_minimal else string_save_rooms(project)
    step = main_step(config, player_indices or None, script_call, controller=controllers or None,
                     game_overs=game_over_objects(project),
                     escape_ends_game=bool(project.settings["esc_close_game"]), snapshots=False,
                     has_reverse=has_reverse, phase_variables="local", slot_identity=slot_identity, arena=arena,
                     boot_save=boot_save_call(project, matches, config, numeric_script_calls, isolated_output),
                     boot_cleanup=boot_cleanup_objects(project, matches, config.start_room, startup),
                     boot_world=boot_world_objects(project, matches) if config.start_room is not None else (),
                     world_index=matches.world_objects[0].index if matches.world_objects else None, startup=startup,
                     string_rooms=string_rooms)
    # A same-room restart can reapply room_speed without changing the room index.
    room_start = init_state(config) + "global.__iw_speed_room = -1; global.__iw_applied_speed = -1; global.__iw_rm_started = 1;\n"
    if config.inputs.bunny_hop:
        room_start += "global.__iw_bh_active = 0;\n"
    end_step = speed_tail(config)
    if config.inputs.bunny_hop:
        for index, route in practice_routes.items():
            bh = player_step(config, check_frozen=True, frozen_exists=frozen_exists,
                             nudge_blocks=nudge_blocks.get(index), jc_actions=route, player_indices=player_indices,
                             platform_exists='variable_local_exists("onPlatform")', phase="end_step",
                             vertical_speed=jump_speeds[index] or "vspeed", vflip=index in flipped)
            end_step += f"\nwith ({index}) {{ if (object_index == {index}) {{ {bh} }} }}\n"
    if host is not None:
        if not has_event(host, 3) and inherits(host, 3):
            step = "event_inherited();\n" + step
        edit_event(host, 3, 0, step)
        room_start += spawn_overlay
        if not has_event(host, 7, 4) and inherits(host, 7, 4):
            room_start = "event_inherited();\n" + room_start
        edit_event(host, 7, 4, room_start)
        if not has_event(host, 3, 2) and inherits(host, 3, 2):
            end_step = "event_inherited();\n" + end_step
        edit_event(host, 3, 2, end_step)

    for pobj in player_objs:
        if pobj is not host:
            controls = restore_player(config, has_reverse=has_reverse) + added_controls(pobj)
            child_ids = [child.index for child in player_objs
                         if child is not pobj and any(parent is pobj for parent in ancestors(child))]
            if child_ids:
                scope = " && ".join(f"object_index != {index}" for index in child_ids)
                controls = f"if ({scope}) {{\n{controls}\n}}"
            if not has_event(pobj, 3) and inherits(pobj, 3):
                controls = "event_inherited();\n" + controls
            edit_event(pobj, 3, 0, controls)

        inherits_patched_create = (
            not has_event(pobj, 0)
            and any(anc.index in player_id_set for anc in ancestors(pobj))
        )
        if not inherits_patched_create:
            # Position before native Create may call saveGame(), and retain the
            # pending flag so Step also reapplies state after native initialization.
            create = init_state(config) + """
if ((global.__iw_restore || global.__iw_pp) && room == global.__iw_save_room) {
    x = global.__iw_save_x; y = global.__iw_save_y;
}
"""
            if not has_event(pobj, 0) and inherits(pobj, 0):
                create += "event_inherited();\n"
            edit_event(pobj, 0, 0, create, first=True)

    death_sfx = find_death_sound_stmt(project, plain, matches)
    god_code = death_guard(config, death_sfx=death_sfx)
    god_code_pass = death_guard(config, death_sfx=death_sfx, pass_through=True)

    # OpenGMK unconditionally supports draw_set_alpha/draw_get_alpha even on GM8 Lite projects.
    pro = bool(config.full_state or project.metadata.get("pro", True))
    draw = gm8_draw(config, player_indices or None, pro=pro)
    hit_draw = hit_counter_draw(pro=pro, player_index=player_indices or None)
    depth = max(-0x80000000, min([-1000000, *(obj.depth for obj in project.objects)]) - 1)
    follow_view = (
        "if (view_enabled) {\n"
        "    if (view_visible[0]) { x = view_xview[0] + view_wview[0] * 0.5; y = view_yview[0] + view_hview[0] * 0.5; }\n"
        "}\n"
    )
    keep_overlay_active = (
        f"if (!instance_exists({overlay_index})) instance_activate_object({overlay_index});\n"
        f"with ({overlay_index}) {{\n{follow_view}}}\n"
    )
    events = [pack(-1)] * 12
    if not config.safe_minimal:
        events[8] = pack(0, 400, 2) + code_action(draw) + code_action(hit_draw) + events[8]
    if host is None:
        step_events = pack(0, 400, 1) + code_action(step + "\n" + follow_view)
        if not config.safe_minimal:
            step_events += pack(1, 400, 1) + code_action(follow_view)
            step_events += pack(2, 400, 1) + code_action(follow_view + "\n" + end_step)
            events[7] = pack(4, 400, 1) + code_action(room_start) + events[7]
        events[3] = step_events + events[3]
        if config.full_state:
            ipc = init_state(config) + (
                slot_sync_cmd() if config.safe_minimal else live_sync_cmd(
                    player_index=player_indices, startup=startup, string_rooms=string_rooms)
            ) + live_sync_state()
            events[7] = pack(GM8_PAUSED_IPC_EVENT, 400, 1) + code_action(ipc) + events[7]
    else:
        events[3] = (pack(0, 400, 1) + code_action(follow_view)
                     + pack(1, 400, 1) + code_action(follow_view)
                     + pack(2, 400, 1) + code_action(follow_view) + events[3])
    if not config.safe_minimal:
        keep_host = host or safe_world_host(project, matches)
        if keep_host is not None:
            edit_event(keep_host, 3, 2, spawn_overlay + f"with ({overlay_index}) {{\n{follow_view}}}\n")
        deactivating_scripts = _deactivating_calls(project.scripts)
        for obj in project.objects:
            for event in obj.events:
                if _called_functions(event_code(event)) & deactivating_scripts:
                    edit_event(obj, event.kind, event.subtype, keep_overlay_active)
    overlay_object = (pack(1) + pascal(f"iwtoolkit_overlay_{overlay_index}")
                      + pack(430, -1, 0, 1, depth, 1, -1, -1, 11) + b"".join(events))
    if not object_blocks and not room_blocks:
        raise FormatError("游戏没有有效的对象和房间资源区")
    objects_end = object_blocks[-1][1] if object_blocks else room_blocks[0][0] - 8
    objects_count = (object_blocks[0][0] if object_blocks else objects_end) - 4
    plain[objects_count:objects_count + 4] = pack(overlay_index + 1)
    blocks = [(objects_end, objects_end, overlay_object)]

    rooms = {room.index: room for room in project.rooms}
    initial_room = next((rooms[index] for index in project.metadata["room_order"] if index in rooms), None)
    if config.safe_minimal and initial_room is None:
        raise FormatError("游戏没有可放置纯净回档控制器的首房间")
    overlay_rooms = rooms.values() if config.full_state and not config.safe_minimal else (
        [initial_room] if initial_room else [])
    for room in overlay_rooms:
        room_block = project.metadata["groups"]["rooms"][room.index]
        raw = asset_data(plain, room_block)
        cursor = Cursor(raw)
        cursor.skip(4)  # presence flag
        cursor.skip(cursor.u())  # room name
        cursor.skip(4)  # room version
        cursor.skip(cursor.u())  # caption
        cursor.skip(24)  # width, height, speed, persistent, color, clear
        offset = cursor.pos
        code = cursor.blob()
        blocks.append((*room_block, raw[:offset] + pascal(spawn_overlay.encode("ascii") + code) + raw[cursor.pos:]))
    patched_script_blocks = set()
    guarded = set()
    for script in matches.kill_scripts:
        raw = asset_data(plain, script.block)
        pos = script.source_offset
        size = u32(raw, pos)
        source_code = raw[pos + 4:pos + 4 + size]
        if guard_restarts:
            source_code = _mark_restarts(source_code)
        if not config.safe_minimal and b"keyboard_check" in source_code.lower():
            source_code = guard_native_checks(source_code, bindings)
        prefix = MARKER + god_code.encode("ascii")
        patched = raw[:pos] + pascal(prefix + source_code) + raw[pos + 4 + size:]
        blocks.append((*script.block, patched))
        patched_script_blocks.add(script.block)
        guarded.add(str(script.index))
        if script.name:
            guarded.add(script.name.casefold())
    edited_scripts = jump_scripts | {index: scripts_by_token[str(index)] for index in pulse_scripts}
    if not config.safe_minimal:
        for script in project.scripts:
            if "keyboard_check" in script.code.casefold() or (guard_restarts and "game_restart" in script.code.casefold()):
                edited_scripts.setdefault(script.index, script)
    for index, script in edited_scripts.items():
        if script.block in patched_script_blocks:
            continue
        raw = asset_data(plain, script.block)
        pos = script.source_offset
        size = u32(raw, pos)
        source_code = raw[pos + 4:pos + 4 + size]
        new_src = jump_edits.get(index) or source_code
        if index in pulse_scripts:
            code = new_src.decode("latin1")
            for pattern, key, flag, normalize in pulse_scripts[index].values():
                code = _pulse_input(code, pattern, key, flag, normalize=normalize)
            new_src = code.encode("latin1")
        if guard_restarts:
            new_src = _mark_restarts(new_src)
        if not config.safe_minimal and b"keyboard_check" in new_src.lower():
            new_src = guard_native_checks(new_src, bindings)
        if new_src != source_code:
            blocks.append((*script.block, raw[:pos] + pascal(MARKER + new_src) + raw[pos + 4 + size:]))
    collision_owners, collision_targets = collision_player_roles(objects, player_objs)
    for obj, event in matches.kill_events:
        code = _GML_TEXT.sub(" ", event_code(event)).casefold()
        tokens = SCRIPT_CALL.findall(code) + SCRIPT_EXECUTE.findall(code)
        tokens.extend(a.arguments[0].casefold() for a in event.actions
                      if a.function.casefold() == "action_execute_script" and a.arguments)
        calls_guarded = not guarded.isdisjoint(tokens)
        direct_death = re.search(r"\b(?:instance_destroy|instance_change|game_restart|room_restart|room_goto)\s*\(", code)
        direct_death = direct_death or any(a.details.get("id") == 203 or a.function.casefold() == "action_kill_object"
                                           for a in event.actions)
        if calls_guarded and not direct_death:
            continue
        guard = god_code_pass if calls_guarded else god_code
        owners = collision_owners.get(id(event), ())
        targets = collision_targets.get(event.subtype, ())
        if obj.index not in owners and event.subtype not in targets:
            checks = [f"object_index == {index}" for index in sorted(owners)]
            checks += [f"other.object_index == {index}" for index in sorted(targets)]
            if checks:
                guard = f"if ({' || '.join(checks)}) {{\n{guard}\n}}"
        edit_event(obj, event.kind, event.subtype, guard, first=True)
        if calls_guarded:
            edit_event(obj, event.kind, event.subtype, "global.__iw_kill_pass = 0;\n")

    for obj in (() if config.safe_minimal else project.objects):
        for event in obj.events:
            if any("keyboard_check" in action.code.casefold() for action in event.actions):
                edits.setdefault(obj.index, (obj, {}, {}))[1].setdefault((event.kind, event.subtype), [event, [], []])
            if event.kind in (5, 9, 10) and (allowed := native_allowed(event.subtype, bindings)):
                edit_event(obj, event.kind, event.subtype, f"if (!{allowed}) exit;\n", first=True)
            elif event.kind in (5, 9, 10) and event.subtype == 27:
                code = event_code(event).casefold()
                if "game_end" in code and "// iwtoolkit" not in code:
                    edit_event(
                        obj, event.kind, 27,
                        'if (variable_global_exists("__iw_sl_ui")) { if (global.__iw_sl_ui) exit; }\n',
                        first=True,
                    )

    if guard_restarts:
        for obj in project.objects:
            for event in obj.events:
                if any("game_restart" in action.code.casefold() for action in event.actions):
                    existing_edits = edits.setdefault(obj.index, (obj, {}, {}))[1]
                    existing_edits.setdefault((event.kind, event.subtype), [event, [], []])

    for obj, existing_edits, new_edits in edits.values():
        raw = bytearray(asset_data(plain, obj.block))
        changes = []
        for event, before, after in existing_edits.values():
            offset = event.count_offset + 4
            original_payload = b"".join(a.raw for a in event.actions)
            map_input = event.kind == 3 and (obj.index, event.subtype) in mapped_inputs
            payload = b"".join(
                _edit_action_code(a, map_input=map_input, guard_restart=guard_restarts, air_jump=id(a) in jump_actions,
                                  bindings=bindings if not config.safe_minimal else ())
                if map_input or id(a) in jump_actions or (guard_restarts and "game_restart" in a.code.casefold())
                or (not config.safe_minimal and "keyboard_check" in a.code.casefold()) else a.raw
                for a in event.actions
            )
            if not (before or after or payload != original_payload):
                continue
            total_actions = len(before) + len(event.actions) + len(after)
            changes.append((
                offset - 4, offset + len(original_payload),
                pack(total_actions) + b"".join(before) + payload + b"".join(after),
            ))
        by_kind = {}
        for (kind, subtype), (before, after) in new_edits.items():
            by_kind.setdefault(kind, []).append((subtype, before + after))
        for kind, items in by_kind.items():
            items.sort(key=lambda item: item[0])
            offset = obj.event_ends[kind]
            inserted = b"".join(
                pack(subtype, 400, len(acts)) + b"".join(acts)
                for subtype, acts in items
            )
            changes.append((offset, offset, inserted))
        if changes:
            for start, end, patch in sorted(changes, key=lambda item: (item[0], item[1]), reverse=True):
                raw[start:end] = patch
            blocks.append((*obj.block, raw))

    settings_edit = None if config.safe_minimal else runner_hotkey_edit(plain, context, project.settings, bindings)
    settings_delta = 0
    if settings_edit:
        start, end, replacement = settings_edit
        settings_delta = len(replacement) - (end - start)

    delta = 0
    for i, (start, end, raw) in enumerate(sorted(blocks, reverse=True)):
        if (context.antidec or context.xor_offset) and i == len(blocks) - 1:
            # Preserve the end alignment of the two dword-based ciphers without
            # trailing bytes after the zlib stream (which hang GM8's ZDecompress).
            target_mod4 = (end - start - 4 - delta - settings_delta) % 4
            compressed = _compress_aligned_mod4(raw, target_mod4)
        else:
            compressed = zlib.compress(raw, level=6)
        delta += len(compressed) + 4 - (end - start)
        plain[start:end] = pack(len(compressed)) + compressed
    if settings_edit:
        start, end, replacement = settings_edit
        plain[start:end] = replacement
        context = replace(context, length_offset=context.length_offset + settings_delta,
                          encryption_offset=context.encryption_offset + settings_delta)
    return reencrypt(plain, context, context.asset_length + delta)


def patch_game(source, out, config, copy_aux=False, *, parsed=None):
    out = output_path(out)
    source_path = source.path.resolve()
    if copy_aux and out.is_relative_to(source_path.parent):
        raise FormatError("复制辅助文件时，请将输出设在原游戏目录之外")
    stem = re.sub(r"patch|setup|update", "_", source_path.stem, flags=re.I)
    output = out / (stem + "_iwmod.exe")
    if output.resolve() == source_path:
        raise FormatError("补丁输出与原文件重合")
    result = patch_data(source_path.read_bytes() if parsed is None else None, source, config, parsed=parsed,
                        isolated_output=not out.is_relative_to(source_path.parent))
    out.mkdir(parents=True, exist_ok=True)
    if copy_aux:
        copy_game_files(
            source_path.parent, out, exclude=source_path, original=source_path.parent,
            skip_exe=True, skip_blocked=True,
        )
    replace_file(output, result)
    return output

