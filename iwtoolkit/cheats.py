"""Shared cheat settings and GM8 GML fragments."""

from dataclasses import dataclass
from re import IGNORECASE, compile, escape, finditer, fullmatch, search, sub
from zlib import crc32

from .heuristics import (
    SCRIPT_BUTTON_CHECK, SCRIPT_CALL, SCRIPT_EXECUTE, SHOOT_ARGUMENT, SHOOT_CALL, event_code, external_dlls,
    SHOOT_KEYS, SHOOT_PRESS, action_script_call, inherited_events, input_button, native_runner_dlls, reliable_player_steps,
    shoot_code, shoot_key,
)
from .hotkeys import (
    DEFAULT_KEYS, KEY_NAMES, SHIFT, SNAPSHOT_KEYS, key_name, pressed, reserved_bindings, shift_held, valid_key,
)
from .models import FormatError


GRAVITY_NOT_SAVED = 0
DEFAULT_PAUSE_KEY = ord("P")
GM8_PAUSED_IPC_EVENT = 16000
INPUT_KEYS = {code: chr(code) for code in (*range(48, 58), *range(65, 91))} | {
    13: "Enter", 16: "Shift", 17: "Ctrl", 32: "Space", 37: "←", 38: "↑", 39: "→", 40: "↓",
}

PAUSE_KEYS = KEY_NAMES


@dataclass(frozen=True)
class InputSettings:
    aliases: tuple[tuple[int, int], ...] = ()
    nudge: bool = False
    nudge_left: int = 65
    nudge_right: int = 68
    jump_cancel: bool = False
    jump_cancel_key: int = 86
    bunny_hop: bool = False
    bunny_hop_key: int = 66
    shoot_key: int = 0  # 0 follows the game's shoot binding.
    rapid_toggle_key: int = DEFAULT_KEYS["rapid"]
    overrides: tuple[tuple[str, int], ...] = ()

    def hotkey(self, name):
        if name == "rapid":
            return self.rapid_toggle_key
        return dict(self.overrides).get(name, DEFAULT_KEYS[name])

    def conflict(self, pause_key=0):
        occupied = {}
        for name, code in [("pause", pause_key), *((name, self.hotkey(name)) for name in DEFAULT_KEYS)]:
            if not code:
                continue
            if code in occupied:
                return code, occupied[code], name
            if pause_key and name != "pause" and code & 255 == pause_key:
                return code, "pause", name
            occupied[code] = name
        game_keys = [(key, "alias") for pair in self.aliases for key in pair]
        if self.nudge:
            game_keys.extend(((self.nudge_left, "nudge_left"), (self.nudge_right, "nudge_right")))
        if self.jump_cancel:
            game_keys.append((self.jump_cancel_key, "jc"))
        if self.bunny_hop:
            game_keys.append((self.bunny_hop_key, "bh"))
        if self.shoot_key:
            game_keys.append((self.shoot_key, "shoot"))
        for code, name in occupied.items():
            for key, action in game_keys:
                if code & 255 == key:
                    return code, name, action
        return None

    def __post_init__(self):
        if any(type(enabled) is not bool for enabled in (self.nudge, self.jump_cancel, self.bunny_hop)):
            raise ValueError("微移、JC 跳和 BH 的开关必须为布尔值")
        try:
            aliases = tuple(tuple(pair) for pair in self.aliases)
        except TypeError as exc:
            raise ValueError("改键需要提供新键与游戏原键") from exc
        if any(len(pair) != 2 for pair in aliases):
            raise ValueError("改键需要提供新键与游戏原键")
        practice = (self.nudge_left, self.nudge_right, self.jump_cancel_key, self.bunny_hop_key)
        keys = (*practice, *(key for pair in aliases for key in pair))
        if any(type(key) is not int or key not in INPUT_KEYS for key in keys):
            raise ValueError("请选择支持的键位")
        if type(self.shoot_key) is not int or (self.shoot_key and self.shoot_key not in INPUT_KEYS):
            raise ValueError("请选择支持的连射键位")
        try:
            overrides = dict(self.overrides)
        except (TypeError, ValueError) as exc:
            raise ValueError("无效的工具快捷键") from exc
        if (not valid_key(self.rapid_toggle_key) or len(overrides) != len(self.overrides)
                or any(name not in DEFAULT_KEYS or name == "rapid" or not valid_key(code)
                       for name, code in overrides.items())):
            raise ValueError("无效的工具快捷键")
        object.__setattr__(self, "overrides", tuple(
            (name, overrides[name]) for name, default in DEFAULT_KEYS.items()
            if name in overrides and overrides[name] != default))
        aliases = tuple((source, target) for source, target in aliases if source != target)
        used = [source for source, _ in aliases]
        if self.nudge:
            used.extend(practice[:2])
        if self.jump_cancel:
            used.append(self.jump_cancel_key)
        if self.bunny_hop:
            if self.bunny_hop_key in practice[:3]:
                raise ValueError("BH 键不能与微移键或 JC 键冲突")
            used.append(self.bunny_hop_key)
        if len(set(used)) != len(used) or any(target in used for _, target in aliases):
            raise ValueError("新键、微移键、JC 键和 BH 键不能冲突，也不能把映射串起来")
        if self.shoot_key in used[len(aliases):]:
            raise ValueError("射击触发键与练习键不能冲突")
        if ((self.nudge and 17 in practice[:2]) or (self.jump_cancel and self.jump_cancel_key == 17)
                or (self.bunny_hop and self.bunny_hop_key == 17)):
            raise ValueError("Ctrl 用于工具组合键，请为微移、JC 跳或 BH 另选按键")
        object.__setattr__(self, "aliases", aliases)
        if conflict := self.conflict():
            raise ShortcutConflict(*conflict)


class ShortcutConflict(ValueError):
    def __init__(self, key, first, second):
        self.key, self.first, self.second = key, first, second
        super().__init__(f"{key_name(key)} 键位冲突（{first} / {second}）")


@dataclass(frozen=True)
class CheatConfig:
    god: bool = True
    hit_count: bool = False
    hp_max: int = 0
    tp: str = "middle"
    inf_jump: bool = False
    reveal: bool = False
    rapid_fire: bool = False
    rf_interval: int = 4
    sl_state: bool = True
    use_save_script: bool = False
    hud: bool = False
    timer: bool = False
    start_room: int | None = None
    start_x: int | None = None
    start_y: int | None = None
    start_tl_pos: int | None = None
    start_grav: int | None = None
    player_override: int | str | None = None
    kill_override: int | str | dict | None = None
    save_override: int | str | None = None
    start_slot: int | None = None
    start_tl_index: int | None = None
    inputs: InputSettings = InputSettings()
    full_state: bool = False
    pause_key: int = DEFAULT_PAUSE_KEY
    safe_minimal: bool = False

    def __post_init__(self):
        if self.tp not in ("middle", "ctrl_left", "right"):
            raise ValueError("无效的鼠标瞬移键位")
        if type(self.pause_key) is not int or not 0 <= self.pause_key <= 255:
            raise ValueError("无效的暂停键位")
        if conflict := self.inputs.conflict(self.pause_key):
            raise ShortcutConflict(*conflict)


def minimal_config(config):
    inputs = InputSettings(rapid_toggle_key=0, overrides=tuple(
        (name, config.inputs.hotkey(name) if name in SNAPSHOT_KEYS else 0)
        for name in DEFAULT_KEYS if name != "rapid"))
    return CheatConfig(god=False, full_state=config.full_state, start_slot=config.start_slot,
                       inputs=inputs, pause_key=config.pause_key, safe_minimal=True)


def override_asset(assets, selection, label):
    for asset in assets:
        if selection == asset.index or (isinstance(selection, str)
                                         and selection.casefold() == asset.name.casefold()):
            return asset
    raise FormatError(f"找不到选定的{label}：{selection}")


def override_matches(project, matches, config):
    if config.player_override is not None:
        matches.player_objects = [override_asset(project.objects, config.player_override, "玩家对象")]
    if isinstance(config.kill_override, dict):
        selection = config.kill_override
        obj = override_asset(project.objects, selection.get("object_index"), "死亡事件所属对象")
        for event in obj.events:
            if (event.kind, event.subtype) == (selection.get("kind"), selection.get("subtype")):
                matches.kill_events = [(obj, event)]
                matches.kill_scripts = []
                break
        else:
            raise FormatError("对象中找不到选定的死亡事件")
    elif config.kill_override is not None:
        matches.kill_scripts = [override_asset(project.scripts, config.kill_override, "死亡脚本")]
        matches.kill_events = []
    if config.save_override is not None:
        script = override_asset(project.scripts, config.save_override, "存档脚本")
        if project.source.engine not in {"gm80", "gm81"} and not fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", script.name):
            raise FormatError("选定的存档脚本名称无法作为 GML 函数调用")
        matches.save_scripts = [script]
    return matches


def teleport_mode_index(config):
    return {"middle": 0, "ctrl_left": 1, "right": 2}[config.tp]


def init_globals(values, sentinel=None):
    if sentinel is None:
        return "\n".join(f'if (!variable_global_exists("__iw_{key}")) global.__iw_{key} = {value};'
                         for key, value in values.items())
    assigns = " ".join(f"global.__iw_{key} = {value};" for key, value in values.items())
    var_name = f"iw_init_{sentinel}"
    return f"""var {var_name};
{var_name} = !variable_global_exists("__iw_{sentinel}");
if (!{var_name}) {{
    if (global.__iw_{sentinel} != 1) {var_name} = 1;
}}
if ({var_name}) {{
    {assigns}
    global.__iw_{sentinel} = 1;
}}"""


def _normalize_players(player_index):
    if player_index is None:
        return ()
    if isinstance(player_index, int):
        return (player_index,)
    seen = []
    for idx in player_index:
        if idx is not None and idx not in seen:
            seen.append(int(idx))
    return tuple(seen)


def uses_reverse_gravity(project):
    import re
    from .heuristics import event_code
    pat = re.compile(r"\bglobal\.reverse\b", re.I)
    for script in project.scripts:
        if pat.search(script.code):
            return True
    for obj in project.objects:
        for ev in obj.events:
            if pat.search(event_code(ev)):
                return True
    return False


def death_guard(config, death_sfx="", gms2=False, pass_through=False):
    speed = "game_get_speed(0)" if gms2 else "room_speed"
    hp = max(0, int(config.hp_max))
    set_pass = ("if (global.__iw_god && global.__iw_hp_max > 0 && global.__iw_hp <= 0) "
                "global.__iw_kill_pass = 1;" if pass_through else "")
    check_pass = "" if pass_through else "if (global.__iw_kill_pass) { global.__iw_kill_pass = 0; } else {\n"
    close_pass = "" if pass_through else "}\n"
    return init_globals({"god": int(config.god), "hit_on": int(config.hit_count),
                         "hp_max": hp, "hp": hp, "hits": 0, "hit_cd": 0,
                         "kill_pass": 0}, sentinel="dready") + f"""
{check_pass}if (global.__iw_god && global.__iw_hit_cd > 0 && (global.__iw_hp_max == 0 || global.__iw_hp > 0)) exit;
if ((global.__iw_hit_on || (global.__iw_god && global.__iw_hp_max > 0 && global.__iw_hp > 0)) && global.__iw_hit_cd <= 0) {{
    if (global.__iw_hit_on) global.__iw_hits += 1;
    global.__iw_hit_cd = max(5, round({speed} * 0.5));
    if (global.__iw_god && global.__iw_hp_max > 0 && global.__iw_hp > 0) {{
        global.__iw_hp -= 1;
        if (global.__iw_hp <= 0) global.__iw_hp = 0;
    }}
    if (global.__iw_god && (global.__iw_hp_max == 0 || global.__iw_hp > 0)) {{
        {death_sfx}
        exit;
    }}
}}
if (global.__iw_god && global.__iw_hp_max == 0) exit;
{set_pass}
{close_pass}"""


def init_state(config, *, force=False):
    hp = max(0, int(config.hp_max))
    rf_int = max(1, min(60, int(config.rf_interval)))
    values = {
        "god": int(config.god), "hit_on": int(config.hit_count), "hits": 0, "hit_cd": 0,
        "hp_max": hp, "hp": hp, "kill_pass": 0, "tp_on": int(not config.safe_minimal), "tp_mode": teleport_mode_index(config),
        "jump": int(config.inf_jump),
        "reveal": int(config.reveal), "rapid": int(config.rapid_fire),
        "rf_int": rf_int, "rf_cd": rf_int, "rf_fire": 0,
        "hud": int(config.hud), "timer": int(config.timer),
        "sl_state": int(config.sl_state), "sl_slot": 1, "sl_page": 0, "sl_ui": 0,
        "sl_msg": 0, "sl_cache_page": -1, "sl_load_id": 0, "sl_load_slot": 0, "sl_load_result": 0,
        "view_x": 0, "view_y": 0,
        "t_total": 0, "t_room": 0, "t_last_rm": -1, "t_cnt": 0, "wm_t": 0,
        "speed_idx": 2, "speed": 1, "speed_room": -1, "base_speed": 50,
        "applied_speed": -1, "spd_msg": 0,
        "save_room": -1, "save_x": 0, "save_y": 0, "save_hspeed": 0, "save_vspeed": 0,
        "save_grav": GRAVITY_NOT_SAVED,
        "save_pobj": -1,
        "save_tl": -1, "save_tl_obj": -1, "save_tl_index": -1, "save_tl_exact": 0,
        "save_ctl": -1, "save_ctl_detail": 0, "save_arena_n": 0, "save_arena_ok": 0,
        "restore": 0, "pp": 0, "progress": -1, "tl_lock": 0, "lock_new": 0, "progress_wait": 0,
        "boot_t": 0, "start_done": 0, "start_pos": 0, "boot_tl": -1, "boot_tl_index": -1,
        "start_save": 0, "warp_room": -1,
        "practice_room": -1, "practice_x": 0, "practice_y": 0, "practice_grav": 0,
        "hready": 1, "rst_t": 0, "rm_started": 0, "p_room": -1, "p_id": -1, "p_alive": 0,
        "ppos": 1, "p_x": 0, "p_y": 0, "p_obj": -1,
        "ipc_t": 0, "cmd_seq": 0, "cmd_save": 0, "cmd_load": 0, "cmd_tl_delta": 0,
        "options_loaded": 0, "options_dirty": 0, "safe_minimal": int(config.safe_minimal),
    }
    if not config.full_state:
        values["fresh_trial"] = 0
    if config.inputs.aliases:
        values["input_mapped"] = 0
    if config.inputs.bunny_hop:
        values.update(bh_active=0, bh_actor=-1)
    death_values = {k: values.pop(k) for k in ("god", "hit_on", "hp_max", "hp", "hits", "hit_cd", "kill_pass")}
    init_death = init_globals(death_values, sentinel="dready")
    if force:
        values.update(halign=0, valign=0)
        init_death = " ".join(f"global.__iw_{key} = {value};" for key, value in death_values.items())
        init_death += " global.__iw_dready = 1;"
    defaults = f"""
    {init_death}
    {''.join(f'global.__iw_{key} = {value}; ' for key, value in values.items())}
    global.__iw_last_st = "";
    {''.join(f'global.__iw_slot_label[{i}] = "---"; ' for i in range(10))}
    {''.join(f'global.__iw_sp[{i}] = ""; ' for i in range(5))}
    global.__iw_ready = 1;
"""
    if force:
        return defaults
    return f"""
var iw_init;
iw_init = !variable_global_exists("__iw_ready");
if (!iw_init) {{
    if (global.__iw_ready != 1) iw_init = 1;
}}
if (iw_init) {{
    {defaults}
}}
"""



def view_origin(gui=False, camera=False):
    if gui:
        return """
iw_vx = 0; iw_vy = 0;
iw_vw = display_get_gui_width(); iw_vh = display_get_gui_height();
"""
    if camera:
        return """
var iw_camera;
iw_vx = 0; iw_vy = 0; iw_vw = room_width; iw_vh = room_height;
if (view_enabled && view_current >= 0 && view_current < 8) {
    iw_camera = view_camera[view_current];
    if (iw_camera >= 0) {
        iw_vx = camera_get_view_x(iw_camera); iw_vy = camera_get_view_y(iw_camera);
        iw_vw = camera_get_view_width(iw_camera); iw_vh = camera_get_view_height(iw_camera);
        if (iw_vw <= 0) { iw_vw = room_width; iw_vx = 0; }
        if (iw_vh <= 0) { iw_vh = room_height; iw_vy = 0; }
    }
}
"""
    return """
iw_vx = 0; iw_vy = 0; iw_vw = room_width; iw_vh = room_height;
if (view_enabled && view_current >= 0 && view_current < 8) {
    iw_vx = view_xview[view_current]; iw_vy = view_yview[view_current];
    iw_vw = view_wview[view_current]; iw_vh = view_hview[view_current];
    if (iw_vw <= 0) { iw_vw = room_width; iw_vx = 0; }
    if (iw_vh <= 0) { iw_vh = room_height; iw_vy = 0; }
}
"""


_NATIVE_SAVE_READY = """
if (variable_global_exists("gameStarted")) global.gameStarted = 1;
if (variable_global_exists("savenum")) { if (global.savenum <= 0) global.savenum = 1; }
"""


def _native_save_position(x, y, string_rooms=()):
    code = _NATIVE_SAVE_READY
    for name, px, py in (("savingRoom", "savingX", "savingY"), ("saveRoom", "savePlayerX", "savePlayerY")):
        target = f"global.{name}"
        assign = f"{target} = room_get_name(room);"
        if name not in string_rooms:
            assign = f"if (is_string({target})) {assign} else {target} = room;"
        code += f"""
if (variable_global_exists("{name}") && variable_global_exists("{px}") && variable_global_exists("{py}")) {{
    {assign}
    global.{px} = {x}; global.{py} = {y};
}}
"""
    return code + """
if (variable_global_exists("saveGrav") && variable_global_exists("grav")) global.saveGrav = global.grav;
"""


def _native_save_map_position(save_map, x, y, *, player=False, early_vm=None):
    if not save_map:
        return ""
    setter, maps = save_map
    values = {"room": "room_get_name(room)", "room_id": "room", "x": x, "y": y, "saved": "1"}
    setup = ""
    if early_vm is None:
        values["grav"] = "global.grav"
        if player:
            values.update(image_xscale="image_xscale", xscale="xScale", player_grav="grav")
    else:
        values["grav"] = "iw_checkpoint_grav"
        if player:
            values.update(image_xscale="image_xscale", xscale="iw_checkpoint_scale",
                          player_grav="iw_checkpoint_grav")

        def numeric(value):
            if early_vm:
                return f"is_real({value})"
            return f"(is_real({value}) || is_int32({value}) || is_int64({value}))"

        setup = f"""
var iw_checkpoint_grav, iw_checkpoint_scale;
iw_checkpoint_grav = 1;
iw_checkpoint_scale = {"image_xscale" if player else "1"};
if (variable_global_exists("grav")) {{
    if ({numeric("global.grav")}) iw_checkpoint_grav = global.grav;
}}
"""
        if player:
            for field, dest in (("grav", "grav"), ("xScale", "scale")):
                exists = (f'ds_map_exists(global.__iw_vm_writes, string(id) + ":" + "{field}")' if early_vm
                          else f'variable_instance_exists(id, "{field}")')
                setup += f"if ({exists}) {{ if ({numeric(field)}) iw_checkpoint_{dest} = {field}; }}\n"
        setup += """
if (global.__iw_practice_room == room && global.__iw_practice_grav != 0)
    iw_checkpoint_grav = global.__iw_practice_grav;
"""
    code = setup
    for name, fields in maps.items():
        writes = []
        for field, key in fields.items():
            if field not in values:
                continue
            write = f"{setter}(global.{name}, {key}, {values[field]});"
            if early_vm is None:
                if field == "grav":
                    write = f'if (variable_global_exists("grav")) {{ {write} }}'
                elif field in {"xscale", "player_grav"}:
                    write = f'if (variable_instance_exists(id, "{values[field]}")) {{ {write} }}'
            writes.append(write)
        body = "\n        ".join(writes)
        body = f"if (ds_exists(global.{name}, 1)) {{ {body} }}"
        if early_vm is not None:
            body = f"if ({numeric(f'global.{name}')}) {{ {body} }}"
        code += f'if (variable_global_exists("{name}")) {{ {body} }}\n'
    return code


def _sync_warp_save(players, pending, clear, save="", *, target_position=False, save_map=None, string_rooms=()):
    sync = _native_save_position("x", "y", string_rooms) + _native_save_map_position(save_map, "x", "y", player=True)
    actors = "\n".join(f"with ({p}) {{ if ({pending}) {{ {clear} {sync} {save} }} }}" for p in players)
    code = f"""
if ({pending} && (global.__iw_save_room != room || (!global.__iw_restore && !global.__iw_pp))) {{
    {actors}
}}
""" if players else ""
    if target_position:
        missing = "".join(f" && !instance_exists({p})" for p in players)
        code += f"""
if ({pending} && global.__iw_restore && global.__iw_save_room == room{missing}) {{
    {clear}
    {_native_save_position("global.__iw_save_x", "global.__iw_save_y", string_rooms)}
    {_native_save_map_position(save_map, "global.__iw_save_x", "global.__iw_save_y")}
}}
"""
    return code


def gms_practice_arrival(players, create_function, placed_rooms=(), *, player_room_start=False):
    players = _normalize_players(players)
    if not players:
        return ""
    x = "room_width * 0.5"
    y = "room_height * 0.5"
    if placed_rooms:
        placed = " || ".join(f"room == {room}" for room in placed_rooms)
        condition = f" && !({placed})"
    else:
        condition = ""
    position = " ".join(f"with ({player}) {{ x = global.__iw_save_x; y = global.__iw_save_y; }}"
                        for player in players)
    return f"""
if (global.__iw_warp_room == room{condition}) {{
    global.__iw_practice_room = room;
    if ((global.__iw_restore || global.__iw_pp) && global.__iw_save_room == room) {{
        {create_player(players, "global.__iw_save_x", "global.__iw_save_y", create_function, room_start=player_room_start)}
        {position}
    }} else {{
        {create_player(players, x, y, create_function, room_start=player_room_start)}
    }}
}}
"""


def gms_practice_step(players, create_function, save_map, string_rooms, early_vm, *, player_room_start=False):
    players = _normalize_players(players)
    if not players:
        return ""
    arrival = gms_practice_arrival(players, create_function)
    maps = _native_save_map_position(save_map, "x", "y", player=True, early_vm=early_vm)
    position = _native_save_position("x", "y", string_rooms)
    room_start_sync = "if (!global.__iw_p_alive) event_perform(7, 4);" if player_room_start else ""
    actors = "\n".join(f"""
with ({player}) if (global.__iw_warp_room == room) {{
    global.__iw_warp_room = -1;
    {room_start_sync if player == players[0] else ""}
    global.__iw_practice_x = x; global.__iw_practice_y = y;
    global.__iw_practice_grav = 0;
    if (variable_global_exists("grav")) {{
        if (global.grav == 1 || global.grav == -1) global.__iw_practice_grav = global.grav;
    }}
    if (global.__iw_save_room == room && global.__iw_save_grav != 0)
        global.__iw_practice_grav = global.__iw_save_grav;
    {position}
    {maps}
}}
""" for player in players)
    return f"""
if (global.__iw_practice_room != room) global.__iw_practice_room = -1;
{arrival}
if (global.__iw_warp_room == room) {{ {actors} }}
"""


_GM8_RESTART_PATH = '"iw_sl" + chr(92) + "restarted.tmp"'
_WARP_DIFFICULTY = "\n".join(
    f'if (variable_global_exists("{name}")) {{ '
    f'if (is_real(global.{name})) if (global.{name} >= 3) global.{name} = 0; }}'
    for name in ("difficulty", "nowDifficulty")
)


def _warp_difficulty(world_index, *, gm8, early_vm):
    if world_index is None or early_vm:
        return _WARP_DIFFICULTY
    exists = ('variable_local_exists("difficulty")' if gm8
              else 'variable_instance_exists(id, "difficulty")')
    return _WARP_DIFFICULTY + f"""
with ({world_index}) {{
    if ({exists}) {{
        if (is_real(difficulty)) if (difficulty >= 3) difficulty = 0;
    }}
}}
"""


_AUDIO_LOAD = (
    r"fmodinit|fmodsoundadd(?:asyncstream)?|ss_(?:init|initialize|loadsound)|"
    r"caster_(?:init|load|loadstream)|sound_add|audio_create_stream|audio_group_load"
)
_AUDIO_MIX = (
    r"fmodsound(?:play|loop)(?:3d)?|fmod(?:master|system|instance|sound)set(?:max)?volume|"
    r"ss_(?:playsound|setsoundvol(?:ume)?|setmastervol(?:ume)?)|caster_(?:play|loop|set_volume)|"
    r"sound_(?:play|loop|volume|global_volume)|audio_(?:play_sound|sound_gain|master_gain|group_set_gain)"
)
_AUDIO_BIND = compile(
    rf"""\b([a-z_]\w*)\s*[:=]+\s*external_define\s*\(\s*["'][^"']+["']\s*,\s*["']({_AUDIO_LOAD}|{_AUDIO_MIX})["']""",
    IGNORECASE,
)
_AUDIO_EXTERNAL = compile(
    r"\bexternal_call\s*\(\s*(?:\([^(),]*\)\s*\.\s*|[a-z_]\w*\s*\.\s*)?([a-z_]\w*)\s*[,)]",
    IGNORECASE,
)
_ARM_ALARM = compile(r"(?<![\w.])(?:alarm\s*\[\s*(\d+)\s*\]\s*=(?!=)|alarm_set\s*\(\s*(\d+)\s*,)",
                     IGNORECASE)
_STARTUP_ROOM = compile(r"open|intro|title|menu|logo|splash|warn|credit|start", IGNORECASE)


@dataclass(frozen=True)
class StartupAudio:
    alarms: tuple = ()
    controllers: tuple = ()
    opening: tuple = ()

    def prepare(self, target, create_function, *, busy="iw_audio_busy"):
        depth = ", 0" if create_function == "instance_create_depth" else ""
        code = []
        opening = " || ".join(f"room == {room}" for room in self.opening)
        for index, x, y, rooms in self.controllers:
            if rooms:
                unplaced = " && ".join(f"room != {room} && {target} != {room}" for room in rooms)
                code.append(f"if (({opening}) && {unplaced} && !instance_exists({index})) {{ "
                            f"{create_function}({x}, {y}{depth}, {index}); }}")
        for index, alarms in self.alarms:
            active = " || ".join(f"alarm[{alarm}] > 0" for alarm in alarms)
            code.append(f"with ({index}) {{ if ({active}) {busy} = 1; }}")
        return "\n".join(code)


def startup_audio(project):
    """Locate audio work reachable from native startup instances and script calls."""
    order = project.metadata.get("room_order") or [room.index for room in project.rooms]
    rooms = {room.index: room for room in project.rooms}
    opening = [rooms[index] for offset, index in enumerate(order[:8]) if index in rooms
               and (offset == 0 or _STARTUP_ROOM.search(rooms[index].name))]
    objects = {obj.index: obj for obj in project.objects}
    placements = {}
    for room in opening:
        for inst in room.instances:
            placements.setdefault(inst.object_index, (room.index, inst))
    if not placements:
        return StartupAudio()

    sources = {}
    for index in placements:
        events = {}
        parent = index
        visited = set()
        inherited = set()
        while parent in objects and parent not in visited:
            visited.add(parent)
            obj = objects[parent]
            for event in obj.events:
                key = event.kind, event.subtype
                if key in events and key not in inherited:
                    continue
                code = _without_comments(event_code(event))
                events[key] = events.get(key, "") + "\n" + code
                inherited.discard(key)
                if "event_inherited" in _GML_TEXT.sub(" ", code).casefold():
                    inherited.add(key)
            parent = obj.parent_index
        sources[index] = events
    scripts = {script.index: _without_comments(script.code or "") for script in project.scripts}
    def audio_bindings(code):
        bare = _GML_TEXT.sub(lambda match: " " * len(match[0]), code)
        return (match.groups() for match in _AUDIO_BIND.finditer(code) if not bare[match.start()].isspace())

    bindings = {
        name.casefold(): symbol.casefold() for code in (
            *scripts.values(), *(code for events in sources.values() for code in events.values()),
            *(room.creation_code for room in opening),
            *(inst.creation_code for room in opening for inst in room.instances),
        ) for name, symbol in audio_bindings(code)
    }
    script_names = _project_scripts(project)
    loaders = compile(_AUDIO_LOAD, IGNORECASE)
    mixers = compile(_AUDIO_MIX, IGNORECASE)

    def scan(code):
        bare = _GML_TEXT.sub(" ", code)
        calls = SCRIPT_CALL.findall(bare)
        refs = {s.index for s in _called_scripts(script_names, calls + SCRIPT_EXECUTE.findall(bare))}
        names = [call.casefold().removeprefix("gml_script_") for call in calls]
        names.extend(bindings.get(field.casefold(), "") for field in _AUDIO_EXTERNAL.findall(bare))
        names.extend(symbol for _, symbol in audio_bindings(code))
        return any(map(loaders.fullmatch, names)), any(map(mixers.fullmatch, names)), refs

    script_calls = {index: scan(code) for index, code in scripts.items()}
    reachable = []
    for effect in (0, 1):
        marked = {index for index, result in script_calls.items() if result[effect]}
        while callers := {index for index, (_, _, refs) in script_calls.items() if refs & marked} - marked:
            marked.update(callers)
        reachable.append(marked)
    loads, mixes = reachable

    alarms = []
    controllers = []
    for index, events in sources.items():
        if index not in objects:
            continue
        effects = {key: scan(code) for key, code in events.items()}
        load_events = {key for key, (load, _, refs) in effects.items() if load or refs & loads}
        mix_events = {key for key, (_, mix, refs) in effects.items() if mix or refs & mixes}
        pending = {subtype for kind, subtype in load_events if kind == 2}
        if pending:
            arms = {
                subtype: {int(index or slot) for index, slot in _ARM_ALARM.findall(_GML_TEXT.sub(" ", code))}
                for (kind, subtype), code in events.items() if kind == 2
            }
            while predecessors := {subtype for subtype, targets in arms.items() if pending & targets} - pending:
                pending.update(predecessors)
            alarms.append((index, tuple(sorted(pending))))
        obj = objects[index]
        lifecycle = {(0, 0), (7, 2), (7, 4)}
        if (obj.persistent and obj.sprite_index < 0 and not any(kind == 8 for kind, _ in events)
                and (load_events & lifecycle or mix_events & (lifecycle | {(3, 0), (3, 1), (3, 2)}))):
            source_room, inst = placements[index]
            # Game Start and instance creation code belong to the original placement.
            recreate = (source_room != order[0] and (7, 2) not in events and not inst.creation_code
                        and not inst.details.get("pre_creation_code"))
            placed = tuple(room.index for room in project.rooms
                           if any(p.object_index == index for p in room.instances)) if recreate else ()
            controllers.append((index, inst.x, inst.y, placed))
    return StartupAudio(tuple(alarms), tuple(controllers), tuple(room.index for room in opening))



def boot_cleanup_objects(project, matches, start_room, startup=StartupAudio()):
    if start_room is None:
        return ()
    order = project.metadata.get("room_order") or [room.index for room in project.rooms]
    if start_room not in order:
        return ()
    rooms = {room.index: room for room in project.rooms}
    excluded = {obj.index for obj in (*matches.world_objects, *matches.player_objects)}
    excluded.update(index for index, *_ in startup.controllers)
    excluded.update(inst.object_index for index in (order[0], start_room)
                    if index in rooms for inst in rooms[index].instances)
    seeds = {
        inst.object_index for index in order[1:min(8, order.index(start_room))]
        if index in rooms and _STARTUP_ROOM.search(rooms[index].name)
        for inst in rooms[index].instances
    }
    eligible = {obj.index: obj for obj in project.objects if obj.persistent and obj.index not in excluded}
    seeds &= eligible.keys()
    if not seeds:
        return ()

    names = {obj.name.casefold(): obj.index for obj in eligible.values()}

    def object_index(token):
        token = token.strip().casefold()
        return int(token) if token.isdecimal() else names.get(token)

    def body_range(code, start):
        start += len(code[start:]) - len(code[start:].lstrip())
        if code[start:start + 1] == "{":
            return start, _closing_delimiter(code, start, "{", "}") + 1
        end = code.find(";", start)
        return start, len(code) if end < 0 else end

    destroy = compile(r"(?<![\w.])instance_destroy\s*\(\s*\)", IGNORECASE)
    with_block = compile(r"\bwith\s*\(", IGNORECASE)
    singleton = compile(
        r"\bif\s*\(*\s*instance_number\s*\(\s*([a-z_]\w*|\d+)\s*\)\s*>\s*1(?:\.0+)?\b\s*\)*",
        IGNORECASE,
    )
    sources = {obj.index: _GML_TEXT.sub(" ", ";\n".join(event_code(event) for event in obj.events))
               for obj in project.objects}
    cleanup = set()
    for index, code in sources.items():
        scopes = []
        for match in with_block.finditer(code):
            end = _closing_delimiter(code, match.end() - 1, "(", ")")
            token = code[match.end():end].strip()
            target = index if token.casefold() == "self" else object_index(token)
            scopes.append((*body_range(code, end + 1), target))
        guarded = [body_range(code, match.end()) for match in singleton.finditer(code)
                   if match[1].casefold() == "object_index" or object_index(match[1]) == index]
        for hit in destroy.finditer(code):
            target = next((target for start, end, target in reversed(scopes) if start <= hit.start() < end), index)
            if target in seeds and (target != index or
                                    not any(start <= hit.start() < end for start, end in guarded)):
                cleanup.add(target)

    spawn = compile(r"\binstance_create(_depth|_layer)?\s*\(", IGNORECASE)
    delimiters = compile(r"[()[\]{},]")
    pending = list(cleanup)
    while pending:
        for call in spawn.finditer(sources[pending.pop()]):
            remaining = 3 if call[1] else 2
            depth, start = 0, call.end()
            for separator in delimiters.finditer(call.string, start):
                char = separator[0]
                if not depth and char in ",)":
                    if not remaining:
                        child = object_index(call.string[start:separator.start()])
                        if child in eligible and child not in cleanup:
                            cleanup.add(child)
                            pending.append(child)
                        break
                    if char == ")":
                        break
                    remaining -= 1
                    start = separator.end()
                elif char in "([{":
                    depth += 1
                elif char in ")]}":
                    depth -= 1
    return tuple(sorted(cleanup))


def boot_world_objects(project, matches):
    order = project.metadata.get("room_order") or [room.index for room in project.rooms]
    if not order:
        return ()
    first = next((room for room in project.rooms if room.index == order[0]), None)
    placed = {inst.object_index for inst in first.instances} if first else set()
    return tuple(obj.index for obj in matches.world_objects if obj.persistent and obj.index not in placed)


def boot_restart_guard():
    return f"""
if (!global.__iw_start_done && file_exists({_GM8_RESTART_PATH})) {{
    file_delete({_GM8_RESTART_PATH});
    global.__iw_start_done = 1;
}}
"""


def gm8_boot_warp(config, player_index=None, create_function="instance_create", *, boot_save="", gm8=True,
                  boot_cleanup=(), boot_world=(), world_index=None, early_vm=False, startup=StartupAudio(),
                  warp_save_map=None, string_rooms=()):
    tl_index = -1 if config.start_tl_index is None else int(config.start_tl_index)
    if config.start_slot is None and config.start_room is None:
        if config.start_tl_pos is None:
            return ""
        tl = int(config.start_tl_pos)
        return f"""
if (!global.__iw_start_done) {{
    global.__iw_start_done = 1;
    global.__iw_boot_tl = {tl}; global.__iw_boot_tl_index = {tl_index};
}}
"""
    restart_guard = boot_restart_guard()
    if gm8:
        restart_guard += """
if (!global.__iw_start_done && global.__iw_boot_t < 3) {
    if (file_exists("temp.dat") || file_exists("temp")) global.__iw_start_done = 1;
}
"""
    boot_tick = "if (!global.__iw_start_done) global.__iw_boot_t += 1;"
    boot_setup = _NATIVE_SAVE_READY + """
    if (variable_global_exists("bossByte") && !variable_global_exists("boss")) {
        iw_bi = 0;
        while (iw_bi < min(256, max(0, global.bossByte * 8))) { global.boss[iw_bi] = 0; iw_bi += 1; }
    }
    if (variable_global_exists("secretByte") && !variable_global_exists("secret")) {
        iw_bi = 0;
        while (iw_bi < min(256, max(0, global.secretByte * 8))) { global.secret[iw_bi] = 0; iw_bi += 1; }
    }
"""
    if config.start_slot is not None:
        slot = int(config.start_slot)
        return f"""
var iw_bi;
{restart_guard}
{boot_tick}
if (!global.__iw_start_done && global.__iw_boot_t >= 3) {{
    global.__iw_start_done = 1;
    {boot_setup}
    global.__iw_sl_slot = {slot}; global.__iw_sl_page = {(slot - 1) // 10};
    global.__iw_sl_cache_page = -1; global.__iw_cmd_load = 1;
}}
"""
    players = _normalize_players(player_index)
    sr = int(config.start_room)
    audio = startup.prepare(sr, create_function, busy="iw_boot_audio_busy")
    request = (f"((!global.__iw_start_done && global.__iw_boot_t >= 3) || {pressed(config.inputs, 'home')})"
               f" && room_exists({sr})")
    ready = ""
    if audio:
        ready = f"""
var iw_boot_audio_busy, iw_boot_request;
iw_boot_audio_busy = 0; iw_boot_request = {request};
if (iw_boot_request && room != {sr}) {{ {audio} }}
"""
        request = "iw_boot_request && !iw_boot_audio_busy"
    sx = "room_width * 0.5" if config.start_x is None else int(config.start_x)
    sy = "room_height * 0.5" if config.start_y is None else int(config.start_y)
    tl = -1 if config.start_tl_pos is None else int(config.start_tl_pos)
    sg = GRAVITY_NOT_SAVED if config.start_grav is None else int(config.start_grav)
    depth = ", 0" if create_function == "instance_create_depth" else ""
    first_warp = "\n".join(
        [f"with ({oid}) instance_destroy();" for oid in boot_cleanup]
        + [f"if (!instance_exists({oid})) {create_function}(0, 0{depth}, {oid});" for oid in boot_world]
    )
    if first_warp:
        first_warp = f"if (!global.__iw_start_done) {{ {first_warp} }}"
    position = ""
    if config.start_x is not None and config.start_y is not None:
        position = f"""
        global.__iw_save_room = {sr};
        global.__iw_save_x = {sx}; global.__iw_save_y = {sy};
        global.__iw_save_hspeed = 0; global.__iw_save_vspeed = 0;
        global.__iw_save_grav = {sg}; global.__iw_pp = 1;
"""
    elif sg != GRAVITY_NOT_SAVED:
        position = f"""
        global.__iw_save_room = {sr};
        global.__iw_save_grav = {sg};
"""
    if not gm8 and warp_save_map is None:
        return f"""
var iw_bi;
{restart_guard}
{boot_tick}
{ready}
if ({request}) {{
    {first_warp}
    global.__iw_start_done = 1;
    global.__iw_restore = 0; global.__iw_pp = 0; global.__iw_tl_lock = 0;
    global.__iw_warp_room = {sr};
    {boot_setup}
    {position}
    global.__iw_boot_tl = {tl}; global.__iw_boot_tl_index = {tl_index};
    {_warp_difficulty(world_index, gm8=gm8, early_vm=early_vm)}
    if (room != {sr}) room_goto({sr});
}}
"""
    spawn = create_player(players, sx, sy, create_function)
    arm_save = check_player = save = ""
    if boot_save and players:
        arm_save = "global.__iw_start_save = !global.__iw_start_done;"
        exists = " || ".join(f"instance_exists({p})" for p in players)
        # A player created by the toolkit alone does not establish a native checkpoint.
        check_player = f"global.__iw_start_save = global.__iw_start_save && ({exists});"
        save = f"if (global.__iw_start_save) {{ global.__iw_start_save = 0; {boot_setup} {boot_save} }}"
    sync = _sync_warp_save(players, f"global.__iw_start_pos == 2 && room == {sr}",
                           "global.__iw_start_pos = 0;", save, save_map=warp_save_map, string_rooms=string_rooms)
    return f"""
var iw_bi;
{restart_guard}
{boot_tick}
{ready}
if ({request}) {{
    {arm_save}
    {first_warp}
    global.__iw_start_done = 1; global.__iw_start_pos = 1;
    global.__iw_restore = 0; global.__iw_pp = 0; global.__iw_tl_lock = 0;
    {boot_setup}
    {position}
    {_warp_difficulty(world_index, gm8=gm8, early_vm=early_vm)}
    if (room != {sr}) room_goto({sr});
}}
if (global.__iw_start_pos == 1 && room == {sr}) {{
    global.__iw_start_pos = 2;
    {position}
    {check_player}
    {spawn}
    global.__iw_boot_tl = {tl}; global.__iw_boot_tl_index = {tl_index};
}}
{sync}
"""


def create_player(player_index, x, y, function, *, room_start=False):
    players = _normalize_players(player_index)
    if not players:
        return ""
    depth = ", 0" if function == "instance_create_depth" else ""
    exists = " || ".join(f"instance_exists({p})" for p in players)
    create = f"{function}({x}, {y}{depth}, {players[0]})"
    if room_start:
        return f"if (!({exists})) {{ var iw_p; iw_p = {create}; with (iw_p) event_perform(7, 4); }}"
    return f"if (!({exists})) {create};"


def time_string(value, dest):
    return f"""
iw_m = floor({value} / 60); iw_s = floor({value}) mod 60;
iw_cs = floor(({value} - floor({value})) * 100);
{dest} = string(iw_m) + ":";
if (iw_s < 10) {dest} += "0";
{dest} += string(iw_s) + ".";
if (iw_cs < 10) {dest} += "0";
{dest} += string(iw_cs);
"""


def hotkeys(gms2=False, *, slot_menu=True, player_index=None, game_overs=(), world_index=None,
            gm8=True, early_vm=False, inputs=InputSettings()):
    players = _normalize_players(player_index)
    menu = f"""
if ({pressed(inputs, "slot_menu")}) {{
    global.__iw_sl_ui = !global.__iw_sl_ui; global.__iw_sl_cache_page = -1;
}}
""" if slot_menu else ""
    toggles = "".join(f"""
if ({pressed(inputs, name)}) {{
    global.__iw_{flag} = !global.__iw_{flag}; global.__iw_options_dirty = 1;
}}
""" for name, flag in (("god", "god"), ("jump", "jump"), ("rapid", "rapid"), ("reveal", "reveal"),
                      ("teleport", "tp_on"), ("hud", "hud"), ("hits", "hit_on")))
    go_check = (
        "if (" + " || ".join(f"instance_exists({obj})" for obj in game_overs) + ") iw_refill_hp = 1;\n"
        if game_overs else ""
    )
    if players:
        find_player = "".join(f"""
with ({p}) {{
    if (iw_cur_p < 0) {{
        iw_cur_p = id; iw_cur_px = x; iw_cur_py = y; iw_cur_pobj = object_index;
    }}
}}
""" for p in players)
        # A portal can recreate a living player far away on Room Start. Only a broken
        # shield, an actual restart or Game Over should refill it on that frame.
        player_refill = init_globals({"p_x": 0, "p_y": 0, "p_obj": -1}, sentinel="ppos") + init_globals(
            {"mouse_tp_id": -1},
        ) + f"""
var iw_cur_px, iw_cur_py, iw_cur_pobj;
iw_cur_p = -1;
{find_player}if (global.__iw_p_room == room && (!global.__iw_rm_started || global.__iw_hp <= 0)) {{
    if (global.__iw_p_alive && iw_cur_p < 0) iw_refill_hp = 1;
    if (global.__iw_p_id >= 0 && iw_cur_p >= 0 && iw_cur_p != global.__iw_p_id && global.__iw_p_obj >= 0) {{
        if (abs(iw_cur_px - global.__iw_p_x) > 64 || abs(iw_cur_py - global.__iw_p_y) > 64) iw_refill_hp = 1;
    }}
    if (global.__iw_hp_max > 0 && global.__iw_hp <= 0 && iw_cur_p >= 0 && iw_cur_p == global.__iw_p_id
        && global.__iw_p_obj >= 0 && iw_cur_p != global.__iw_mouse_tp_id) {{
        if (abs(iw_cur_px - global.__iw_p_x) > 64 || abs(iw_cur_py - global.__iw_p_y) > 64) iw_refill_hp = 1;
    }}
}}
global.__iw_mouse_tp_id = -1;
if (global.__iw_rst_t > 0 && (iw_rm_changed || global.__iw_rm_started || iw_cur_p < 0 || (global.__iw_p_id >= 0 && iw_cur_p != global.__iw_p_id))) {{
    iw_refill_hp = 1;
}}
if (iw_cur_p >= 0) {{
    global.__iw_p_x = iw_cur_px; global.__iw_p_y = iw_cur_py; global.__iw_p_obj = iw_cur_pobj;
}}
"""
    else:
        player_refill = """
iw_cur_p = -1;
if (global.__iw_rst_t > 0 && (iw_rm_changed || global.__iw_rm_started)) iw_refill_hp = 1;
"""
    shield_refill = init_globals(
        {"rst_t": 0, "rm_started": 0, "p_room": -1, "p_id": -1, "p_alive": 0},
        sentinel="hready",
    ) + f"""
iw_rst_key = 82;
if (variable_global_exists("button5")) {{ if (is_real(global.button5)) if (global.button5 > 0) iw_rst_key = global.button5; }}
if (variable_global_exists("restartButton")) {{ if (is_real(global.restartButton)) if (global.restartButton > 0) iw_rst_key = global.restartButton; }}
if (variable_global_exists("buttonRestart")) {{ if (is_real(global.buttonRestart)) if (global.buttonRestart > 0) iw_rst_key = global.buttonRestart; }}
if (variable_global_exists("restartbutton")) {{ if (is_real(global.restartbutton)) if (global.restartbutton > 0) iw_rst_key = global.restartbutton; }}
if (!keyboard_check(vk_control) && keyboard_check_pressed(iw_rst_key)) global.__iw_rst_t = 6;
else if (global.__iw_rst_t > 0) global.__iw_rst_t -= 1;
iw_rm_changed = (global.__iw_p_room >= 0 && global.__iw_p_room != room);
iw_refill_hp = 0;
if (iw_rm_changed && global.__iw_hp_max > 0 && global.__iw_hp <= 0) iw_refill_hp = 1;
{go_check}{player_refill}if (iw_refill_hp) {{
    global.__iw_hp = global.__iw_hp_max;
    global.__iw_hit_cd = 0;
    global.__iw_rst_t = 0;
}}
global.__iw_p_room = room;
global.__iw_p_id = iw_cur_p;
if (iw_cur_p >= 0) global.__iw_p_alive = 1; else global.__iw_p_alive = 0;
global.__iw_rm_started = 0;
"""
    code = f"""
var iw_dt, iw_m, iw_s, iw_cs, iw_ts, iw_sf, iw_rst_key, iw_rm_changed, iw_refill_hp, iw_cur_p;
var iw_reset_timer, iw_slower, iw_normal_speed;
global.__iw_wm_t += 1;
global.__iw_kill_pass = 0;
if (global.__iw_hit_cd > 0) global.__iw_hit_cd -= 1;
if (global.__iw_sl_msg > 0) global.__iw_sl_msg -= 1;
if (global.__iw_spd_msg > 0) global.__iw_spd_msg -= 1;
{toggles}
if ({pressed(inputs, "shield")}) {{
    global.__iw_options_dirty = 1;
    if (global.__iw_hp_max < 3) global.__iw_hp_max = 3;
    else if (global.__iw_hp_max < 5) global.__iw_hp_max = 5;
    else if (global.__iw_hp_max < 10) global.__iw_hp_max = 10;
    else if (global.__iw_hp_max < 20) global.__iw_hp_max = 20;
    else global.__iw_hp_max = 0;
    global.__iw_hp = global.__iw_hp_max; global.__iw_hit_cd = 0;
    if (global.__iw_hp_max > 0) global.__iw_god = 1;
}}
if ({pressed(inputs, "reset_hits")}) {{
    global.__iw_hits = 0; global.__iw_hit_cd = 0; global.__iw_hp = global.__iw_hp_max;
}}
{menu}
iw_reset_timer = {pressed(inputs, "reset_timer")};
if (iw_reset_timer) {{
    global.__iw_t_total = 0; global.__iw_t_room = 0; global.__iw_t_cnt = 0;
    global.__iw_t_last_rm = room;
}}
if ({pressed(inputs, "timer")}) {{
    global.__iw_timer = !global.__iw_timer;
    global.__iw_options_dirty = 1;
    if (global.__iw_t_last_rm != room) global.__iw_t_room = 0;
    global.__iw_t_last_rm = room;
}}
""" + ("""
if (global.__iw_speed_idx == 2) global.__iw_base_speed = room_speed;
if (global.__iw_speed_room != room) {
    global.__iw_speed_room = room;
    if (room_speed > 0 && (global.__iw_speed_idx == 2 || room_speed != global.__iw_applied_speed)) {
        global.__iw_base_speed = room_speed;
    }
    if (global.__iw_speed_idx != 2) {
        room_speed = max(1, round(global.__iw_base_speed * global.__iw_speed));
        global.__iw_applied_speed = room_speed;
    } else {
        global.__iw_applied_speed = -1;
    }
}
""" if gm8 else gms_speed_sync(gms2)) + shield_refill + f"""
iw_slower = {pressed(inputs, "slower")};
iw_normal_speed = {pressed(inputs, "normal_speed")} || {pressed(inputs, "normal_speed_alt")};
if (iw_slower || {pressed(inputs, "faster")} || iw_normal_speed) {{
    global.__iw_options_dirty = 1;
    if (global.__iw_speed_idx == 2 && room_speed > 0) global.__iw_base_speed = room_speed;
    if (iw_normal_speed) global.__iw_speed_idx = 2;
    else if (iw_slower) global.__iw_speed_idx = max(0, global.__iw_speed_idx - 1);
    else global.__iw_speed_idx = min(4, global.__iw_speed_idx + 1);
    global.__iw_speed = power(2, global.__iw_speed_idx - 2);
    room_speed = max(1, round(global.__iw_base_speed * global.__iw_speed));
    global.__iw_applied_speed = room_speed;
    global.__iw_spd_msg = 150;
}}
""" + "".join(f"""
if ({pressed(inputs, name)}) {{
    if (room_exists({target}(room))) {{
        {_NATIVE_SAVE_READY}
        global.__iw_warp_room = {target}(room);
        {_warp_difficulty(world_index, gm8=gm8, early_vm=early_vm)}
        {warp}();
    }}
}}
""" for name, target, warp in (("previous_room", "room_previous", "room_goto_previous"),
                              ("next_room", "room_next", "room_goto_next"))) + """
if (global.__iw_timer) {
    if (global.__iw_t_last_rm != room) {
        if (global.__iw_t_last_rm >= 0) {
""" + time_string("global.__iw_t_total", "iw_ts") + """
            iw_ts = room_get_name(global.__iw_t_last_rm) + "  " + iw_ts;
            global.__iw_sp[global.__iw_t_cnt mod 5] = iw_ts;
            global.__iw_t_cnt += 1;
            iw_sf = file_text_open_append("iw_splits.txt");
            if (iw_sf >= 0) {
                file_text_write_string(iw_sf, iw_ts); file_text_writeln(iw_sf); file_text_close(iw_sf);
            }
        }
        global.__iw_t_last_rm = room; global.__iw_t_room = 0;
    }
    if (!iw_reset_timer) {
        iw_dt = 1 / max(1, global.__iw_base_speed);
        global.__iw_t_total += iw_dt; global.__iw_t_room += iw_dt;
    }
}
"""

    if gms2:
        code = code.replace(
            "room_speed = max(1, round(global.__iw_base_speed * global.__iw_speed));",
            "game_set_speed(max(1, round(global.__iw_base_speed * global.__iw_speed)), 0);",
        ).replace(
            "room_speed",
            "game_get_speed(0)",
        )
    return code


def normalize_controllers(controller):
    """Accept None, one (obj_index, var_name) pair, or a sequence of such pairs."""
    if not controller:
        return ()
    if (len(controller) == 2 and isinstance(controller[1], str)
            and not isinstance(controller[0], (tuple, list))):
        return ((controller[0], controller[1]),)
    result = []
    for item in controller:
        pair = (item[0], item[1])
        if pair not in result:
            result.append(pair)
    return tuple(result)


def progress_code(native, controller, timeline_code, controller_code):
    code = ""
    if native:
        code += f"with (all) {{ if (timeline_index >= 0) {{ {timeline_code} }} }}\n"
    for index, name in normalize_controllers(controller):
        code += f"with ({index}) {{ {controller_code.replace('{name}', name)} }}\n"
    return code


def skip_progress(native, controller, *, inputs=InputSettings()):
    controllers = normalize_controllers(controller)
    if not native and not controllers:
        return ""
    advance = progress_code(native, controllers,
                            "timeline_position = max(0, timeline_position + iw_delta);",
                            "{name} = max(0, {name} + iw_delta);")
    boot = progress_code(native, None, """
        if (global.__iw_boot_tl_index < 0 || (!iw_done && timeline_index == global.__iw_boot_tl_index)) {
            timeline_position = global.__iw_boot_tl; timeline_running = 1; iw_done = 1;
        }
    """, "")
    boot_counters = progress_code(False, controllers, "", "{name} = global.__iw_boot_tl; iw_done = 1;")
    hud = progress_code(native, controllers, "global.__iw_progress = round(timeline_position);",
                        "global.__iw_progress = round({name});")
    return f"""
var iw_delta, iw_done, iw_rewind;
iw_rewind = {pressed(inputs, "rewind")};
if (iw_rewind || {pressed(inputs, "forward")} || global.__iw_cmd_tl_delta != 0) {{
    if (global.__iw_cmd_tl_delta != 0) {{
        iw_delta = global.__iw_cmd_tl_delta;
        global.__iw_cmd_tl_delta = 0;
    }} else {{
        iw_delta = max(50, round(global.__iw_base_speed * 5));
        if (iw_rewind) iw_delta = -iw_delta;
    }}
    {advance}
}}
if (global.__iw_boot_tl >= 0 && !global.__iw_lock_new) {{
    iw_done = 0;
    {boot}
    if (global.__iw_boot_tl_index < 0) {{ {boot_counters} }}
    if (iw_done) global.__iw_boot_tl = -1;
}}
if (global.__iw_hud || global.__iw_ipc_t mod 5 == 0) {{
    global.__iw_progress = -1;
    {hud}
}}
"""


def restore_player(config, skip_original=False, has_reverse=False, exclusive_rooms=()):
    reverse_block = """
        if (!iw_grav_applied && variable_global_exists("reverse")) {
            global.reverse = (global.__iw_save_grav < 0);
            yflag = global.__iw_save_grav; image_yscale = yflag;
        }""" if has_reverse else ""
    choose_actor = ""
    discard_persistent_players = ""
    if exclusive_rooms:
        declared = " || ".join(f"(room == {room} && global.__iw_save_pobj == {player})"
                               for room, player in exclusive_rooms)
        choose_actor = f" && (global.__iw_pp || object_index == global.__iw_save_pobj || !({declared}))"
        discard_persistent_players = "\n".join(
            f"if (global.__iw_restore && room == {room} && object_index == {role}) {{\n"
            + "".join(f"    with ({obj}) if (object_index == {obj}) instance_destroy();\n" for obj in ancestors)
            + "}" for (room, role), ancestors in exclusive_rooms.items()
        )
    return init_state(config) + f"""
var iw_grav_applied;
if (!global.__iw_lock_new && (global.__iw_restore || global.__iw_pp) && room == global.__iw_save_room{choose_actor}) {{
    {discard_persistent_players}
    x = global.__iw_save_x; y = global.__iw_save_y;
    hspeed = global.__iw_save_hspeed; vspeed = global.__iw_save_vspeed;
    if (global.__iw_save_grav != {GRAVITY_NOT_SAVED}) {{
        iw_grav_applied = 0;
        if (variable_global_exists("grav")) {{
            if (abs(global.grav) == 1) {{
                global.grav = global.__iw_save_grav;
                gravity = abs(gravity) * global.grav;
                iw_grav_applied = 1;
            }}
        }}
{reverse_block}
    }}
    global.__iw_restore = 0; global.__iw_pp = 0;
    {'global.__iw_bh_active = 0;' if config.inputs.bunny_hop else ''}
    {'exit;' if skip_original else ''}
}}
"""


_GML_TEXT = compile(r"""//[^\r\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'""")
_COLLISION_CHECK = compile(r"\b(?:place_free|place_meeting|move_contact_solid|collision_line)\s*\(", IGNORECASE)
_JUMP_NAME = compile(r"((?:scr_?|script_?)?(?:player|kid)_?|scr_?)jumps?(\d*)", IGNORECASE)
_GROUND_JUMP_NAME = compile(r"((?:[a-z_]\w*_)?)ground_jump(\d*)", IGNORECASE)
_TRY_JUMP_NAME = compile(r"((?:[a-z_]\w*_)?)try_jump(\d*)", IGNORECASE)
_JUMP_KEY = r"""(?:[a-zA-Z_]\w*\.)?[a-zA-Z_]\w*|\d+|ord\s*\(\s*["'][A-Z0-9]["']\s*\)"""
_LEGACY_BUTTON = rf"(?:keyboard_check_|(?:gml_Script_)?{SCRIPT_BUTTON_CHECK}_?)"
_LEGACY_PRESS = compile(rf"\b({_LEGACY_BUTTON}pressed)\s*\(\s*({_JUMP_KEY})\s*\)", IGNORECASE)
JUMP_PRESS = compile(input_button("pressed"), IGNORECASE)
JUMP_RELEASE = compile(input_button("released"), IGNORECASE)
_LEGACY_RELEASE = compile(rf"\b({_LEGACY_BUTTON}released)\s*\(\s*({_JUMP_KEY})\s*\)", IGNORECASE)
_PRESS = compile(rf"\b([a-zA-Z_]\w*pressed)\s*\(\s*({_JUMP_KEY})\s*\)", IGNORECASE)
_RELEASE = compile(rf"\b([a-zA-Z_]\w*released)\s*\(\s*({_JUMP_KEY})\s*\)", IGNORECASE)
_ZERO_ARG_CALL = compile(r"\b(?:script_execute\s*\(\s*([a-zA-Z_]\w*|\d+)|([a-zA-Z_]\w*)\s*\()\s*\)", IGNORECASE)
_CUT_SPEED = r"\bvspeed\s*(?:\*=|=\s*\(?\s*vspeed\s*\*)"
_INLINE_CUT = compile(
    r"(?:if\s*(\([^{};]+\))\s*\{?\s*)?(vspeed|vs)\s*(?:\*=|=\s*\(?\s*\2\s*\*)"
    r"\s*(\d+(?:\.\d+)?)\s*\)?\s*;?\s*\}?",
    IGNORECASE,
)
_ASCENT_TEST = compile(r"[()\s]*(?:[a-zA-Z_]\w*(?:\.\w+)?\s*\*\s*)?(vspeed|vs)\s*(?:\*\s*(?:global\.)?\w+\s*)?\)?\s*[<>]\s*0[()\s]*", IGNORECASE)


def _without_comments(code):
    return _GML_TEXT.sub(lambda match: " " if match[0].startswith(("//", "/*")) else match[0], code)


_ROOM_GLOBAL = r"(?<![\w.])global\s*\.\s*(?:saveRoom|savingRoom)\b"
_ROOM_STRING = r'''(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')'''
_STRING_ROOM_USE = compile(
    rf"//[^\r\n]*|/\*[\s\S]*?\*/"
    rf"|(?P<assign>{_ROOM_GLOBAL})\s*(?::=|=)\s*\(*\s*room_get_name\s*\("
    rf"|{_ROOM_STRING}\s*\)*\s*\+\s*\(*\s*(?P<append>{_ROOM_GLOBAL})"
    rf"|(?P<prepend>{_ROOM_GLOBAL})\s*\)*\s*\+\s*\(*\s*{_ROOM_STRING}"
    rf"|\b(?:asset_get_index\s*\(\s*|jso_map_add_string\s*\((?:(?:{_ROOM_STRING}|[^(),;'\"\\])+,\s*){{2}})"
    rf"(?P<argument>{_ROOM_GLOBAL})\s*\)"
    rf"|{_ROOM_STRING}"
)


def string_save_rooms(project):
    code = [script.code for script in project.scripts]
    code.extend(event_code(event) for obj in project.objects for event in obj.events)
    return {match[match.lastgroup].rsplit(".", 1)[1].strip()
            for source in code for match in _STRING_ROOM_USE.finditer(source) if match.lastgroup}


def _project_scripts(project):
    scripts = {}
    for script in project.scripts:
        name = script.name.casefold().removeprefix("gml_script_")
        scripts[name] = None if name in scripts else script
        scripts[str(script.index)] = script
    return scripts


def _called_scripts(scripts, tokens):
    seen = set()
    for token in tokens:
        script = scripts.get(token.casefold().removeprefix("gml_script_"))
        if script is not None and script.index not in seen:
            seen.add(script.index)
            yield script


def _player_movement(project, step_code, player, scripts, *, jump_triggers=False, gm8_data=None):
    step_codes = [step_code]
    collisions = []
    triggers = {}
    if project is not None and player is not None:
        objects = {obj.index: obj for obj in project.objects}
        kinds = (3, 4, 11) if jump_triggers else (3, 4)
        for _, event in inherited_events(objects, player, kinds):
            if event.kind == 3:
                step_codes.append(event_code(event))
            elif event.kind == 4:
                collisions.append(event_code(event))
            else:
                triggers.setdefault(event.subtype, event_code(event))
    if triggers:
        step_codes.extend(_trigger_jump_sources(project, triggers, gm8_data))

    def with_called_scripts(sources):
        codes = list(dict.fromkeys(map(_without_comments, sources)))
        seen = set(codes)
        for code in codes:
            code = _GML_TEXT.sub(" ", code)
            for script in _called_scripts(scripts, SCRIPT_CALL.findall(code) + SCRIPT_EXECUTE.findall(code)):
                source = _without_comments(script.code)
                if source not in seen:
                    seen.add(source)
                    codes.append(source)
        return codes

    return with_called_scripts(step_codes), with_called_scripts(collisions)


def _trigger_jump_sources(project, events, plain):
    from .gm8.crypto import decrypt
    from .gm8.reader import asset_data
    from .models import Cursor

    blocks = project.metadata.get("triggers", ())
    events = {index: code for index, code in events.items()
              if 0 <= index < len(blocks) and search(r"\b\w*jump\w*\s*\(", _without_comments(code), IGNORECASE)}
    if not events:
        return
    if plain is None:
        if not project.source.path.is_file():
            return
        plain, _ = decrypt(project.source.path.read_bytes())
    for index, code in events.items():
        cursor = Cursor(asset_data(plain, blocks[index]))
        if cursor.flag() and cursor.u() == 800:
            cursor.blob()  # Editor name.
            condition = sub(r"^\s*return\b", "", cursor.string(), flags=IGNORECASE).strip().removesuffix(";")
            if condition:
                yield f"if ({condition}) {{\n{code}\n}}"


def _closing_delimiter(code, start, opening, closing):
    delimiters = r""""(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|""" + escape(opening) + "|" + escape(closing)
    depth = 0
    for match in compile(delimiters).finditer(code, start):
        if match[0] == opening:
            depth += 1
        elif match[0] == closing:
            depth -= 1
            if depth == 0:
                return match.start()
    return len(code)


def _input_blocks(code, button):
    for match in finditer(r"\bif\b\s*(?=\(|[a-zA-Z_])", code, IGNORECASE):
        start = match.end()
        if code[start] == "(":
            end = _closing_delimiter(code, start, "(", ")")
            key = button.search(code, start, end + 1)
            if key is None or search(r"(?:!|\bnot)\s*\(*\s*$", code[start:key.start()], IGNORECASE):
                continue
            start = end + 1
            suffix = compile(r"\s*(?:&&|\band\b)[^{};]*\{", IGNORECASE).match(code, start)
            if suffix:
                start = suffix.end() - 1
        else:
            key = button.match(code, start)
            if key is None:
                continue
            start = key.end()
        while start < len(code) and code[start].isspace():
            start += 1
        if code[start:start + 1] == "{":
            end = _closing_delimiter(code, start, "{", "}")
            body = code[start + 1:end]
        else:
            body = code[start:].splitlines()[0].split(";")[0] if start < len(code) else ""
        yield key, body


def jump_cancel_actions(project, step_code, *, numeric_scripts=False, player=None, gm8_data=None):
    """Find a native jump and the associated release script or inline speed cut."""
    scripts = _project_scripts(project)
    engine = getattr(getattr(project, "source", None), "engine", "")
    gms = bool(engine and engine not in ("gm80", "gm81"))
    codes, _ = _player_movement(project, step_code, player, scripts,
                                jump_triggers=engine in ("gm80", "gm81"), gm8_data=gm8_data)

    def called(code):
        return _called_scripts(scripts, (m[1] or m[2] for m in _ZERO_ARG_CALL.finditer(code)))

    def script_name(script):
        return script.name.casefold().removeprefix("gml_script_")

    def jump_name(script):
        name = script_name(script)
        return (_JUMP_NAME.fullmatch(name) or _TRY_JUMP_NAME.fullmatch(name)
                or (not gms and _GROUND_JUMP_NAME.fullmatch(name)))

    press_pattern, release_pattern = (_PRESS, _RELEASE) if gms else (JUMP_PRESS, JUMP_RELEASE)
    releases = [route for code in codes for route in _input_blocks(code, release_pattern)]
    jumps = [(key, script) for code in codes for key, body in _input_blocks(code, press_pattern)
             for script in called(body) if jump_name(script)]
    if not gms:
        jumps.extend((key, script) for code in codes for script in called(code) if jump_name(script)
                     for key, _ in _input_blocks(_without_comments(script.code), press_pattern))
    for button, jump in jumps:
        pressed, key = button.groups()
        pressed_name = pressed.casefold().removeprefix("gml_script_")
        stem = pressed_name.removesuffix("pressed")
        normalized_key = sub(r"\s+", "", key).casefold()
        jump_code = _without_comments(jump.code)
        if gms and (_LEGACY_PRESS.search(jump_code) or any(
            match[1].casefold().removeprefix("gml_script_") == pressed_name
            for match in _PRESS.finditer(jump_code)
        )):
            continue
        prefix, suffix = jump_name(jump).groups()
        renex = _TRY_JUMP_NAME.fullmatch(script_name(jump)) or _GROUND_JUMP_NAME.fullmatch(script_name(jump))
        release_name = f"{prefix}release_jump{suffix}" if renex else f"{prefix.rstrip('_')}_release_jump{suffix}"
        cut = None
        for release, body in releases:
            release_stem = release[1].casefold().removeprefix("gml_script_").removesuffix("released")
            strict_family = gms or pressed_name in ("key_pressed", "input_check_pressed")
            if ((strict_family and release_stem != stem)
                    or sub(r"\s+", "", release[2]).casefold() != normalized_key):
                continue
            cut = next((script for script in called(body)
                        if script_name(script) == release_name
                        or search(_CUT_SPEED, _without_comments(script.code), IGNORECASE)), None)
            if cut is not None:
                break
            inline = _INLINE_CUT.fullmatch(body.strip())
            if inline:
                guard, velocity, factor = inline.groups()
                ascent = _ASCENT_TEST.fullmatch(guard) if guard else None
                if guard and (ascent is None or ascent[1].casefold() != velocity.casefold()):
                    continue
                if velocity.casefold() == "vs" and not search(r"(?<![.\w])vs\s*=(?!=)", jump.code, IGNORECASE):
                    continue
                cut = f"{velocity} = {velocity} * {factor};"
                if guard:
                    cut = f"if {guard} {{ {cut} }}"
                break
        if cut is None:
            if renex or _LEGACY_PRESS.fullmatch(button[0]) is None:
                continue
            cut_names = (f"{prefix}vjump{suffix}",)
            if prefix in ("scr", "scr_"):
                cut_names = (f"{prefix}jump_release{suffix}", f"{prefix}jumprelease{suffix}")
            cut = next((script for name in cut_names if (script := scripts.get(name)) is not None
                        and search(_CUT_SPEED, _without_comments(script.code), IGNORECASE)), None)
            if cut is None:
                continue

        dash_guard = any(search(r"(?<![.\w])dashing\b", code, IGNORECASE) for code in (*codes, jump.code))
        if pressed_name == "key_pressed":
            return _array_held_check(project, key), f"key_pressed[{key}]", jump, cut, dash_guard
        if pressed_name == "keyboard_check_pressed":
            return f"keyboard_check({key})", f"keyboard_check_pressed({key})", jump, cut, dash_guard
        held_script = scripts.get(stem.removesuffix("_"))
        pressed_script = scripts.get(pressed_name)
        if ((not gms and held_script is None and not pressed_name.startswith("input_check"))
                or (numeric_scripts and pressed_script is None)):
            continue
        if numeric_scripts:
            held = f"script_execute({held_script.index}, {key})" if held_script is not None else None
            return held, f"script_execute({pressed_script.index}, {key})", jump, cut, dash_guard
        held = f"{held_script.name}({key})" if held_script is not None else None
        if held is None and pressed_name == "input_check_pressed" and not numeric_scripts:
            held = f"input_check({key})"
        if pressed_script is not None:
            pressed = pressed_script.name
        return held, f"{pressed}({key})", jump, cut, dash_guard
    return None


_SHOOT_ARGUMENT_WRITE = compile(
    r"(?:\+\+|--)\s*argument(?:\d+|\s*\[)"
    r"|\bargument(?:\d+|\s*\[[^\]\r\n]+\])\s*(?:\+\+|--|[+\-*/%&|^]?=(?!=))",
    IGNORECASE,
)


def _can_call_shot_without_args(script, calls, gm8):
    code = _without_comments(script.code)
    if not SHOOT_ARGUMENT.search(code) or () in calls:
        return True
    # GM8 initializes omitted positional arguments to 0. Writes and argument_count
    # still depend on the actual number of arguments supplied by the caller.
    return (gm8 and not search(r"\bargument_count\b", code, IGNORECASE)
            and not _SHOOT_ARGUMENT_WRITE.search(code)
            and any(all(arg == "false" or (arg != "true" and float(arg) == 0) for arg in args)
                    for args in calls))


def player_routes(project, matches, config, *, shot_args=None):
    if config.safe_minimal:
        return {}, {}
    steps = reliable_player_steps(project, matches.player_objects, manual=config.player_override is not None)
    scripts = _project_scripts(project)
    objects = {obj.index: obj for obj in project.objects}
    shots = {}
    for index in steps:
        events = [event for _, event in inherited_events(objects, objects[index], (3, 5, 9, 10))]
        codes = [event_code(event) for event in events]
        called = set()
        constant_calls = {}
        codes.extend(command for event in events for action in event.actions
                     if (command := action_script_call(action)))
        while codes:
            code = _GML_TEXT.sub(" ", codes.pop())
            for token in SCRIPT_CALL.findall(code) + SCRIPT_EXECUTE.findall(code):
                script = scripts.get(token.casefold().removeprefix("gml_script_"))
                if script is not None and script.index not in called:
                    called.add(script.index)
                    codes.append(script.code)
            for call in SHOOT_CALL.finditer(code):
                script = scripts.get((call["target"] or call["name"]).casefold().removeprefix("gml_script_"))
                if script is not None:
                    args = call["direct"] or (call["forwarded"] or "").strip().removeprefix(",")
                    values = tuple(arg.strip().casefold() for arg in args.split(",")) if args else ()
                    constant_calls.setdefault(script.index, set()).add(values)
        gm8 = project.source.engine in {"gm80", "gm81"}
        for script in matches.shoot_scripts:
            if script.index not in called or (not gm8 and not fullmatch(r"[a-zA-Z_]\w*", script.name)):
                continue
            calls = constant_calls.get(script.index, ())
            args = ()
            if not _can_call_shot_without_args(script, calls, gm8):
                if not gm8 or len(calls) != 1:
                    continue
                args = next(iter(calls))
            shots[index] = script
            if shot_args is not None:
                shot_args[index] = args
            break
    return steps, shots


def classic_shot_input(project, player, step, shot):
    scripts = _project_scripts(project)
    codes, _ = _player_movement(project, step, player, scripts)
    for pattern in SHOOT_KEYS:
        for code in codes:
            for gate in pattern.finditer(code):
                call = SHOOT_CALL.match(code, gate.end())
                if call and scripts.get((call["target"] or call["name"]).casefold().removeprefix("gml_script_")) is shot:
                    return gate[1], gate[2]
    internal = {shoot_key(gate[2]): gate for gate in SHOOT_PRESS.finditer(shoot_code(shot.code))}
    gate = internal.get("shoot")
    if gate is None and len(internal) == 1:
        gate = next(iter(internal.values()))
    if gate is not None:
        return gate[1], gate[2]
    objects = {obj.index: obj for obj in project.objects}
    for _, event in inherited_events(objects, player, (5, 9)):
        code = event_code(event)
        if event.subtype > 1 and any(script is shot for script in _called_scripts(
            scripts, SCRIPT_CALL.findall(code) + SCRIPT_EXECUTE.findall(code)
            + [a.arguments[0] for a in event.actions if a.function.casefold() == "action_execute_script" and a.arguments]
        )):
            return "keyboard_check", str(event.subtype)
    return None


def _array_held_check(project, key):
    sources = [s.code for s in project.scripts]
    sources.extend(action.code for obj in project.objects for ev in obj.events for action in ev.actions)
    for code in sources:
        if search(r"(?<![.\w])key_hold\s*\[", code, IGNORECASE):
            return f"key_hold[{key}]"
    for code in sources:
        if search(r"(?<![.\w])global\s*\.\s*key\s*\[", code, IGNORECASE):
            return f"global.key[{key}]"
    for code in sources:
        if search(r"(?<![.\w])key\s*\[", code, IGNORECASE):
            return f"key[{key}]"
    return f"key_pressed[{key}]"


def classic_input_checks(project, button, key):
    name = button.casefold().removeprefix("gml_script_")
    if name in ("key_pressed", "key_hold"):
        return _array_held_check(project, key), f"key_pressed[{key}]"
    stem = name.removesuffix("pressed").removesuffix("_")
    if stem in ("keyboard_check", "keyboard_check_direct"):
        return f"keyboard_check({key})", f"keyboard_check_pressed({key})"
    scripts = _project_scripts(project)
    held = scripts.get(stem)
    press = scripts.get(stem + "_pressed") or scripts.get(stem + "pressed")
    return (f"script_execute({held.index}, {key})" if held else None,
            f"script_execute({press.index}, {key})" if press else None)


_AIR_JUMP_QUOTA = compile(
    r"(?<![\w.])(?:!\s*|\bnot\s+)?(?:self\s*\.\s*|global\s*\.\s*)?"
    r"(?:d_?jump|double_?jump|can_?d_?jump|air_?jumps?|num_?jumps|cur_?jumps|jumps|jump_?count|d_?jump_?count)\b"
    r"(?:\s*(?:[<>!=]=|[<>=])\s*(?:-?\d+|true|false|(?:global\.)?\w*(?:max|limit)\w*))?"
    r"(?![.\w])", IGNORECASE,
)
_JUMP_LAUNCH = compile(
    r"\b(?:vspeed|vs)\s*=(?!=)\s*\(?\s*(?:[-+]\s*[\w.]|\d*[1-9]|[\w.]*jump[\w.]*)"
    r"|\b(?:player|kid)_air_jump\s*\(", IGNORECASE,
)


_QUOTA_BOUND = compile(
    r"(?P<counter>(?:(?:self|global)\s*\.\s*)?\w+)"
    r"(?:\s*(?P<comparison>[<>]=?|==|=)\s*(?P<bound>-?\d+|true|false|(?:global\.)?\w*(?:max|limit)\w*))?",
    IGNORECASE,
)


def refresh_air_jumps(code):
    """Replenish supported quotas at the native air-jump test, including in Begin Step."""
    cleaned = _GML_TEXT.sub(lambda m: " " * len(m[0]), code)
    if not _JUMP_LAUNCH.search(cleaned):
        return None
    edits = []
    for branch in finditer(r"\bif\s*(?=\(|[!\w])", cleaned, IGNORECASE):
        start = branch.end()
        if cleaned[start] == "(":
            end = _closing_delimiter(cleaned, start, "(", ")")
            if end >= len(code):
                continue
            start += 1
            tail = end + 1
        else:
            condition = compile(r"[^{};\r\n]+\{").match(cleaned, start)
            if condition is None:
                continue
            end = tail = condition.end() - 1
        body_start = len(cleaned) - len(cleaned[tail:].lstrip())
        block = cleaned[body_start:body_start + 1] == "{"
        if block:
            body = cleaned[body_start + 1:_closing_delimiter(cleaned, body_start, "{", "}")]
        else:
            body = cleaned[body_start:].split(";", 1)[0]
        exits = search(r"^\s*(?:exit|return)\b", body, IGNORECASE)
        if not exits and not _JUMP_LAUNCH.search(body):
            continue
        for quota in _AIR_JUMP_QUOTA.finditer(cleaned, start, end):
            before = cleaned[start:quota.start()]
            after = cleaned[quota.end():end]
            if (not fullmatch(r"[\s(]*|[\s\S]*(?:&&|\|\||\band\b|\bor\b)\s*\(*\s*", before, IGNORECASE)
                    or not search(r"^\s*\)*\s*(?:$|&&|\|\||\band\b|\bor\b)", after, IGNORECASE)):
                continue
            predicate = code[quota.start():quota.end()]
            operator = "&& !iw_allow_air_jump" if exits else "|| iw_allow_air_jump"
            replacement = f"({predicate} {operator})" if cleaned[branch.end()] == "(" else f"({predicate} {operator}) "
            edits.append((quota.start(), quota.end(), replacement))
            state = _QUOTA_BOUND.fullmatch(predicate.strip())
            if not block or exits or state is None:
                continue
            counter, comparison, bound = state.groups()
            if not search(rf"(?<![\w.]){escape(counter)}\s*(?:\+\+|--|[+\-]?=(?!=))", body, IGNORECASE):
                continue
            value = bound or "1"
            if comparison in ("<", ">"):
                value += " - 1" if comparison == "<" else " + 1"
            reset = f" if (iw_allow_air_jump && !({predicate})) {counter} = {value}; "
            edits.append((body_start + 1, body_start + 1, reset))
    if not edits:
        return None
    for start, end, replacement in sorted(edits, reverse=True):
        code = code[:start] + replacement + code[end:]
    return ('var iw_allow_air_jump; iw_allow_air_jump = 0;\n'
            'if (variable_global_exists("__iw_jump")) iw_allow_air_jump = global.__iw_jump;\n' + code)


def classic_jump_input(project, player, step, gm8_data):
    scripts = _project_scripts(project)
    codes, _ = _player_movement(project, step, player, scripts, jump_triggers=True, gm8_data=gm8_data)
    for code in codes:
        for button, body in _input_blocks(code, JUMP_PRESS):
            if (_JUMP_LAUNCH.search(body) or any(
                _JUMP_NAME.fullmatch(script.name) or _TRY_JUMP_NAME.fullmatch(script.name)
                or _GROUND_JUMP_NAME.fullmatch(script.name)
                for script in _called_scripts(scripts, SCRIPT_CALL.findall(body) + SCRIPT_EXECUTE.findall(body))
            )):
                return classic_input_checks(project, *button.groups())[1]
    return None


def classic_vflip(project, player, step):
    codes, _ = _player_movement(project, step, player, _project_scripts(project))
    return any(search(r"(?<![\w.])(?:self\s*\.\s*)?vflip\b", _GML_TEXT.sub(" ", code), IGNORECASE)
               for code in codes)


def player_jump_speed(step, *, project=None, player=None):
    scripts = _project_scripts(project) if project is not None else {}
    codes, collisions = _player_movement(project, step, player, scripts)
    movement = "\n".join((*codes, *collisions))
    if not _COLLISION_CHECK.search(movement):
        return None
    if search(r"\by\s*(?:\+=|=\s*\(?\s*y\s*\+)\s*(?:sign\s*\(\s*)?vs\b", movement, IGNORECASE):
        return "vs"
    if search(r"\b(?:gravity|vspeed)\b", movement, IGNORECASE):
        return "vspeed"
    return None


def standard_jump(step, *, project=None, player=None):
    return player_jump_speed(step, project=project, player=player) is not None


def assess_patch_safety(project, matches, config):
    steps, shots = player_routes(project, matches, config)
    players = [(obj, steps[obj.index]) for obj in matches.player_objects if obj.index in steps]
    dlls = external_dlls(project)
    native_dlls = native_runner_dlls(dlls, project=project)
    pairs = [jump_cancel_actions(project, step, player=obj) for obj, step in players]
    can_jc = any(pairs)
    routes = {
        "can_god": bool(steps and (matches.kill_scripts or matches.kill_events)),
        "can_inf_jump": any(standard_jump(step, project=project, player=obj) for obj, step in players)
                        or any(pair and search(r"\b(?:jumps?|djumps?)\b", pair[2].code, IGNORECASE)
                               for pair in pairs),
        "can_autofire": bool(shots),
        "can_nudge": any(pixel_nudge_blocks(project, step, player=obj) is not None for obj, step in players),
        "can_jc": can_jc,
        "can_bh": can_jc,
        "can_teleport": bool(steps),
    }
    labels = ("无敌与受击计次", "无限跳", "连射", "单像素移动", "一键 JC", "一键 BH", "瞬移")
    warnings = [] if config.safe_minimal else [
        f"{label}未找到可靠入口，已跳过" for label, available in zip(labels, routes.values()) if not available
    ]
    return {**routes, "has_ext_dll": bool(dlls), "external_dlls": dlls, "native_runner_dlls": native_dlls,
            "requires_native_runner": bool(native_dlls) and project.source.engine in ("gm80", "gm81"),
            "warnings": warnings}


_NUDGE_MOVE = compile(
    r"(?:^|[;){}])\s*(?:self\s*\.\s*)?(?P<axis>x|hspeed|h_input)\s*"
    r"(?:(?P<increment>\+\+|--)|(?P<compound>[+-])=\s*1(?:\.0+)?"
    r"|=\s*\(?\s*(?:self\s*\.\s*)?(?P=axis)\s*(?P<assign>[+-])\s*1(?:\.0+)?\s*\)?"
    r"|=\s*(?P<unit>[+-]?)(?P<one>1(?:\.0+)?))\s*(?=[;}]|$)",
    IGNORECASE,
)
_NUDGE_KEY = compile(r"""(?:([0-9]+)|ord\s*\(\s*(['"])([a-z0-9])\2\s*\))""", IGNORECASE)
_NAMED_WALL = compile(r"(?:obj_?|o|par_?)?(?:block|solid|wall)(?:_?parent)?", IGNORECASE)
_PLACE_FREE = compile(r"\bplace_free\s*\(", IGNORECASE)
_COLLISION_ARGUMENT = r"(?:[^(),;{}]|\([^()]*\))*"
_NUDGE_WALL_TARGET = compile(
    rf"\b(?:place_meeting\s*\(|collision_line\s*\((?:{_COLLISION_ARGUMENT},){{2}})"
    rf"({_COLLISION_ARGUMENT}),\s*({_COLLISION_ARGUMENT}),\s*([a-z_]\w*|\d+)\s*[,)]",
    IGNORECASE,
)
_NUDGE_CONTACT = compile(r"\bmove_contact_solid\s*\(\s*(0|180)\s*,\s*1(?:\.0+)?\s*\)", IGNORECASE)


class _NudgeBlocks(tuple):
    """Carry native key bindings and the existing BH floors with the nudge wall IDs."""

    def __new__(cls, walls, floor_ids, native_moves):
        route = super().__new__(cls, walls)
        route.floor_ids = floor_ids
        route.native_moves = native_moves
        return route


def pixel_nudge_blocks(project, step_code, *, player=None):
    codes, collisions = _player_movement(project, step_code, player, _project_scripts(project))
    physics = (*codes, *collisions)
    if not any(_COLLISION_CHECK.search(code) for code in physics):
        return None

    constants = {name.decode("latin1").casefold(): value.decode("latin1")
                 for name, value in getattr(project, "metadata", {}).get("constants", ())}

    def codepoint(key):
        key = constants.get(key.casefold(), key).strip()
        literal = _NUDGE_KEY.fullmatch(key)
        return (int(literal[1]) if literal[1] else ord(literal[3].upper())) if literal else None

    native_moves = set()
    uses_h_input = any(search(r"\b(?:hspeed\s*=|x\s*\+=)\s*h_input\s*[;\r\n}]",
                              code, IGNORECASE) for code in codes)

    def add_moves(key, body):
        for move in _NUDGE_MOVE.finditer(body):
            axis = move["axis"].casefold()
            if (axis == "h_input" and not uses_h_input) or (axis == "x" and move["one"]):
                continue
            direction = move["compound"] or move["assign"] or (move["increment"] or "")[:1] or move["unit"] or "+"
            native_moves.add((key, direction))
        native_moves.update((key, "+" if direction == "0" else "-") for direction in _NUDGE_CONTACT.findall(body))

    for code in codes:
        for key, body in _input_blocks(code, JUMP_PRESS):
            if (number := codepoint(key[2])) is not None:
                add_moves(number, body)
    if player is not None:
        objects = {obj.index: obj for obj in project.objects}
        for _, event in inherited_events(objects, player, (9,)):
            add_moves(event.subtype, _without_comments(event_code(event)))

    candidates = [obj for obj in project.objects if not obj.solid and _NAMED_WALL.fullmatch(obj.name)]
    walls = {obj.index for obj in candidates}
    floors = walls.copy()
    if candidates and any(obj.solid for obj in project.objects) and any(_PLACE_FREE.search(code) for code in codes):
        # place_free already checks solid geometry. Retain explicitly checked non-solids.
        targets = {target.casefold() for code in physics
                   for _, _, target in _NUDGE_WALL_TARGET.findall(_GML_TEXT.sub(" ", code))}
        walls = {obj.index for obj in candidates if obj.name.casefold() in targets or str(obj.index) in targets}
    explicit = {key: obj for obj in project.objects
                if not obj.solid and not obj.tags & {"killer", "warp", "save", "trigger"}
                for key in (obj.name.casefold(), str(obj.index))}
    for code in physics:
        for x, y, target in _NUDGE_WALL_TARGET.findall(_GML_TEXT.sub(" ", code)):
            obj = explicit.get(target.casefold())
            if obj is None:
                continue
            if search(r"\bx\s*[+-]", x, IGNORECASE):
                walls.add(obj.index)
            if y and search(r"\by\s*[+-]", y, IGNORECASE):
                floors.add(obj.index)
    floor_ids = tuple(sorted(floors))
    walls = tuple(sorted(walls))
    return _NudgeBlocks(walls, floor_ids, native_moves)


def _vertical_direction(direction, vertical, vflip=False):
    flip = (f'if (variable_local_exists("vflip")) {{ if (vflip) {direction} = -1; }}'
            if vflip else "")
    return f"""
    {direction} = 1;
    if (variable_global_exists("grav")) {{
        if (global.grav == -1) {direction} = -1;
    }}
    if (variable_global_exists("reverse")) {{
        if (global.reverse == 1) {direction} = -1;
    }}
    {vertical} = gravity * lengthdir_y(1, gravity_direction);
    if ({vertical} > 0.0001) {direction} = 1;
    else if ({vertical} < -0.0001) {direction} = -1;
    {flip}
"""


def player_step(config, shoot_script="", check_frozen=False, rf_flag=False, native_jump=False,
                nudge_blocks=None, jc_actions=None, shoot_checks=None, jump_pressed=None, frozen_exists="",
                allow_jump=True, player_indices=None, platform_exists="", phase="both", vertical_speed="vspeed",
                vflip=False, ground_jump=False):
    fire_call = (
        f"global.__iw_rf_fire = 1; {shoot_script} global.__iw_rf_fire = 0;"
        if rf_flag else shoot_script
    )
    frozen_guard = " && !frozen" if check_frozen else ""
    read_frozen = ""
    if check_frozen and frozen_exists:
        frozen_guard = " && !iw_frozen"
        read_frozen = f"var iw_frozen; iw_frozen = false; if ({frozen_exists}) iw_frozen = frozen;"
    shoot_held, shoot_pressed = shoot_checks or (None, None)
    lookup = ""
    if config.inputs.shoot_key:
        key = dict(config.inputs.aliases).get(config.inputs.shoot_key, config.inputs.shoot_key)
        shoot_held, shoot_pressed = f"keyboard_check({key})", f"keyboard_check_pressed({key})"
    elif shoot_script and not (shoot_held and shoot_pressed):
        # Only probe common scalar bindings if a native input check is missing.
        lookup = "iw_shoot_key = 90;\n" + "\n".join(
            f'        if (variable_global_exists("{name}")) {{ if (is_real(global.{name})) '
            f'if (global.{name} > 0) iw_shoot_key = global.{name}; }}'
            for name in ("button4", "shootButton", "buttonShoot", "shootbutton", "shotbutton")
        )
        shoot_held = shoot_held or "keyboard_check(iw_shoot_key)"
        shoot_pressed = shoot_pressed or "keyboard_check_pressed(iw_shoot_key)"
    rapid_fire = f"""
    if (global.__iw_rapid{frozen_guard}) {{
        {lookup}
        if ({shoot_held}) {{
            if (global.__iw_rf_cd > 0) global.__iw_rf_cd -= 1;
            if (global.__iw_rf_cd <= 0 && !{shoot_pressed}) {{
                {fire_call}
                global.__iw_rf_cd = max(1, global.__iw_rf_int);
            }}
        }} else global.__iw_rf_cd = max(1, global.__iw_rf_int);
    }}""" if shoot_script else ""
    shoot_var = ", iw_shoot_key" if lookup else ""
    nudge = ""
    if config.inputs.nudge and nudge_blocks is not None and phase != "end_step":
        native_moves = getattr(nudge_blocks, "native_moves", ())
        left = config.inputs.nudge_left
        right = config.inputs.nudge_right
        if (right, "+") not in native_moves:
            nudge += f"\n        if (keyboard_check_pressed({right})) iw_dx = 1;"
        if (left, "-") not in native_moves:
            nudge += f"\n        if (keyboard_check_pressed({left})) iw_dx -= 1;"
        walls = "".join(f" && !place_meeting(x + iw_dx, y, {obj})" for obj in nudge_blocks)
    if nudge:
        nudge = f"""
    var iw_dx;
    if (!keyboard_check(vk_control){frozen_guard}) {{
        iw_dx = 0;{nudge}
        if (iw_dx != 0 && bbox_left + iw_dx >= 0 && bbox_right + iw_dx < room_width
                && place_free(x + iw_dx, y){walls}) {{
            x += iw_dx; xprevious += iw_dx;
        }}
    }}"""
    jc = bh = practice_guards = ""
    do_jc = config.inputs.jump_cancel and phase != "end_step"
    do_bh = config.inputs.bunny_hop and phase != "step"
    if jc_actions is not None and (do_jc or do_bh):
        held, pressed, jump, cut, dash_guard = jc_actions
        available = frozen_guard + " && !iw_frozen_global"
        practice_guards = """
    var iw_frozen_global;
    iw_frozen_global = 0;
    if (variable_global_exists("frozen")) iw_frozen_global = global.frozen;
    if (variable_global_exists("frozen2")) iw_frozen_global = iw_frozen_global || global.frozen2;
"""
        if dash_guard or do_bh:
            if frozen_exists:
                dash_exists = frozen_exists.replace('"frozen"', '"dashing"')
                practice_guards += f"var iw_dashing; iw_dashing = 0; if ({dash_exists}) iw_dashing = dashing;"
                available += " && !iw_dashing"
            elif dash_guard:
                available += " && !dashing"
        floor_ids = getattr(nudge_blocks, "floor_ids", nudge_blocks)

        def ground_at(direction):
            floor = "".join(f" || place_meeting(x, y + {direction}, {obj})" for obj in floor_ids or ())
            return f"!place_free(x, y + {direction}){floor}"

        if do_jc:
            trigger = config.inputs.jump_cancel_key
            action = f"iw_jc_speed = {vertical_speed}; {jump} if ({vertical_speed} != iw_jc_speed) {{ {cut} }}"
            if ground_jump:
                action = f"""
        var iw_jc_dir, iw_jc_vertical;
        {_vertical_direction("iw_jc_dir", "iw_jc_vertical", vflip)}
        if ({ground_at("iw_jc_dir")}) {{ {action} }}
"""
            jc = f"""
    var iw_jc_speed;
    if (keyboard_check_pressed({trigger}) && !keyboard_check(vk_control)
            && !{pressed}{available}) {{
        {action}
    }}"""
        if do_bh:
            trigger = config.inputs.bunny_hop_key
            native_held = f" && !{held}" if held else ""
            platform = (f"if ({platform_exists}) iw_bh_ground = iw_bh_ground || onPlatform;"
                        if platform_exists else "")
            bh = f"""
    var iw_bh_dir, iw_bh_vertical, iw_bh_ground;
    {_vertical_direction("iw_bh_dir", "iw_bh_vertical", vflip)}
    if ((keyboard_check_released({trigger}) || !keyboard_check({trigger})) && global.__iw_bh_active && global.__iw_bh_actor == id) {{
        global.__iw_bh_active = 0;
        if ({vertical_speed} * iw_bh_dir < 0 && !keyboard_check(vk_control){native_held}{available}) {{ {cut} }}
    }}
    if (keyboard_check({trigger}) && !keyboard_check(vk_control){native_held} && !{pressed}{available}) {{
        iw_bh_ground = {ground_at("iw_bh_dir")};
        {platform}
        if (iw_bh_ground && {vertical_speed} * iw_bh_dir >= 0) {{
            {jump}
            if ({vertical_speed} * iw_bh_dir < 0) {{
                global.__iw_bh_active = 1;
                global.__iw_bh_actor = id;
            }}
        }}
    }}"""
    live = "instance_exists(id) && " if player_indices is not None else ""
    bh_clear = (f"else if (!keyboard_check({config.inputs.bunny_hop_key}) && global.__iw_bh_actor == id)"
                " global.__iw_bh_active = 0;" if bh else "")
    if phase == "end_step":
        return f"if ({live}!global.__iw_sl_ui) {{ {read_frozen} {practice_guards} {bh} }} {bh_clear}" if bh else ""
    jump_code = "" if native_jump or not allow_jump else """
var iw_vertical_gravity;
    if (global.__iw_jump__FROZEN__) {
        iw_jump_key = vk_shift;
        if (variable_global_exists("button3")) { if (is_real(global.button3)) if (global.button3 > 0) iw_jump_key = global.button3; }
        if (variable_global_exists("buttonJump")) { if (is_real(global.buttonJump)) if (global.buttonJump > 0) iw_jump_key = global.buttonJump; }
        if (variable_global_exists("jumpbutton")) { if (is_real(global.jumpbutton)) if (global.jumpbutton > 0) iw_jump_key = global.jumpbutton; }
        iw_press_jump = keyboard_check_pressed(iw_jump_key);
        if (""" + shift_held(config.inputs) + """) iw_press_jump = false;
        if (iw_press_jump) {
            __VERTICAL_DIRECTION__
            if (place_free(x, y + iw_jump_dir) && __VERTICAL_SPEED__ * iw_jump_dir > -7) {
                __VERTICAL_SPEED__ = -7 * iw_jump_dir;
            }
        }
    }
"""
    jump_code = jump_code.replace("__FROZEN__", frozen_guard).replace(
        "__VERTICAL_DIRECTION__", _vertical_direction("iw_jump_dir", "iw_vertical_gravity", vflip)).replace(
        "__VERTICAL_SPEED__", vertical_speed)
    if jump_pressed:
        jump_code = jump_code.replace("keyboard_check_pressed(iw_jump_key)", jump_pressed)
    tp_test = ""
    teleport = "x = mouse_x; y = mouse_y; hspeed = 0; vspeed = 0; global.__iw_mouse_tp_id = id;"
    if player_indices is not None:
        tp_test = (f"{frozen_guard} && mouse_x >= 0 && mouse_x < room_width"
                   " && mouse_y >= 0 && mouse_y < room_height && place_free(mouse_x, mouse_y)")
        actors = _normalize_players(player_indices)
        if len(actors) > 1:
            count = "".join(f"with ({actor}) if (object_index == {actor}) iw_tp_players += 1; "
                            for actor in actors)
        else:
            count = "iw_tp_players = instance_number(object_index);"
        teleport = f"var iw_tp_players; iw_tp_players = 0; {count} if (iw_tp_players == 1) {{ {teleport} }}"
    return f"""
var iw_jump_dir, iw_press_jump, iw_jump_key, iw_tp_btn{shoot_var};
if ({live}!global.__iw_sl_ui) {{
    {read_frozen}
    if (global.__iw_tp_mode == 0) iw_tp_btn = mouse_check_button(mb_middle);
    else if (global.__iw_tp_mode == 1) iw_tp_btn = keyboard_check_direct(vk_control) && mouse_check_button(mb_left);
    else iw_tp_btn = mouse_check_button(mb_right);
    if (global.__iw_tp_on && iw_tp_btn{tp_test}) {{
        {teleport}
    }}
    {jump_code}{rapid_fire}{nudge}{practice_guards}{jc}{bh}
}}
{bh_clear}
"""


def game_over_objects(project):
    names = {"gameover", "objgameover", "gameoverold", "objgameoverold"}
    return [obj.index for obj in project.objects
            if obj.name.casefold().replace("_", "") in names]


# Allow deferred native controllers to start, including room entry alarms.
SLOT_PROGRESS_WAIT = 300


def slot_path(slot, extension="txt"):
    return f'"iw_sl" + chr(92) + "s" + string({slot}) + ".{extension}"'


TIMELINE_STATE_FIELDS = (
    "timeline_speed", "timeline_loop", "x", "y", "hspeed", "vspeed",
    "image_index", "image_speed", "visible", "solid",
    *(f"alarm[{index}]" for index in range(12)),
    "timeline_running",
)
PHASE_VARIABLES = ("hp", "maxHP", "health", "maxHealth", "phase", "stage", "flag", "noDamage", "invincible")
TIMELINE_STATE_SIZE = len(TIMELINE_STATE_FIELDS) + 2 * len(PHASE_VARIABLES)


def _gms_slot_line(fields, *, series=""):
    # The Studio runner writes a space after numbers. Its real reader can then
    # skip across a newline while looking for an optional column.
    index = len(fields)
    return """
        iw_slot_line = file_text_read_string(iw_f); file_text_readln(iw_f);
        iw_slot_line += " "; iw_slot_token = ""; iw_slot_count = 0; iw_slot_c = 1;
        while (iw_slot_c <= string_length(iw_slot_line)) {
            iw_slot_char = string_char_at(iw_slot_line, iw_slot_c);
            if (iw_slot_char == " " || iw_slot_char == chr(9) || iw_slot_char == chr(13)) {
                if (iw_slot_token != "") {
                    iw_slot_numbers[iw_slot_count] = real(iw_slot_token);
                    iw_slot_count += 1; iw_slot_token = "";
                }
            } else iw_slot_token += iw_slot_char;
            iw_slot_c += 1;
        }
    """ + "\n".join(f"if (iw_slot_count > {i}) {name} = iw_slot_numbers[{i}];"
                     for i, name in enumerate(fields)) + series.replace("@", str(index))


def slot_actions(gui, *, inputs=InputSettings()):
    # A user may bind a command to a menu key. Never also apply the built-in
    # action (in particular, loading with Del must not delete the same slot).
    occupied = reserved_bindings(inputs)

    def menu_key(key, symbol):
        if key in occupied:
            return "false"
        shift = " && !keyboard_check(vk_shift)" if (key | SHIFT) in occupied else ""
        return f"(keyboard_check_pressed({symbol}) && !keyboard_check(vk_control){shift})"

    mouse = ("iw_mx = device_mouse_x_to_gui(0) - 16; iw_my = device_mouse_y_to_gui(0) - 16;"
             if gui else "iw_mx = mouse_x - global.__iw_view_x - 16; iw_my = mouse_y - global.__iw_view_y - 16;")
    return f"""
iw_save = {pressed(inputs, "save")};
iw_fresh_trial = {pressed(inputs, "reroll")};
iw_load = iw_fresh_trial || {pressed(inputs, "load")};
if (global.__iw_cmd_save) {{ iw_save = true; global.__iw_cmd_save = 0; }}
if (global.__iw_cmd_load) {{
    iw_load = true; iw_fresh_trial = global.__iw_cmd_load == 2; global.__iw_cmd_load = 0;
}}
iw_rename = false; iw_delete = false;
if (global.__iw_sl_ui) {{
    if (keyboard_check_pressed(vk_escape)) {{
        global.__iw_sl_ui = 0; global.__iw_sl_cache_page = -1;
        keyboard_clear(vk_escape);
    }} else {{
        if ({menu_key(38, "vk_up")}) global.__iw_sl_slot = (global.__iw_sl_slot + 48) mod 50 + 1;
        if ({menu_key(40, "vk_down")}) global.__iw_sl_slot = global.__iw_sl_slot mod 50 + 1;
        global.__iw_sl_page = floor((global.__iw_sl_slot - 1) / 10);
        if ({menu_key(37, "vk_left")}) global.__iw_sl_slot = ((global.__iw_sl_page + 4) mod 5) * 10 + 1;
        if ({menu_key(39, "vk_right")}) global.__iw_sl_slot = ((global.__iw_sl_page + 1) mod 5) * 10 + 1;
        global.__iw_sl_page = floor((global.__iw_sl_slot - 1) / 10);
        if ({menu_key(13, "vk_enter")}) iw_save = true;
        iw_rename = {menu_key(78, "78")};
        iw_delete = {menu_key(46, "vk_delete")};
        if (mouse_check_button_pressed(mb_left)) {{
            {mouse}
            if (iw_my >= 6 && iw_my <= 24) {{
                if (iw_mx >= 192 && iw_mx <= 230) global.__iw_sl_slot = ((global.__iw_sl_page + 4) mod 5) * 10 + 1;
                if (iw_mx >= 234 && iw_mx <= 272) global.__iw_sl_slot = ((global.__iw_sl_page + 1) mod 5) * 10 + 1;
                if (iw_mx >= 282 && iw_mx <= 310) global.__iw_sl_ui = 0;
            }}
            if (iw_mx >= 0 && iw_mx <= 316 && iw_my >= 32 && iw_my < 252) {{
                global.__iw_sl_slot = global.__iw_sl_page * 10 + floor((iw_my - 32) / 22) + 1;
            }}
            if (iw_my >= 258 && iw_my <= 284) {{
                if (iw_mx >= 8 && iw_mx <= 80) iw_save = true;
                if (iw_mx >= 84 && iw_mx <= 156) iw_load = true;
                if (iw_mx >= 160 && iw_mx <= 234) iw_rename = true;
                if (iw_mx >= 238 && iw_mx <= 308) iw_delete = true;
            }}
        }}
        global.__iw_sl_page = floor((global.__iw_sl_slot - 1) / 10);
    }}
}} else global.__iw_sl_cache_page = -1;
"""


def slot_labels():
    return f"""
if (global.__iw_sl_ui && global.__iw_sl_cache_page != global.__iw_sl_page) {{
    iw_i = 0;
    while (iw_i < 10) {{
        iw_path = {slot_path("global.__iw_sl_page * 10 + iw_i + 1")};
        iw_name = "---";
        if (file_exists(iw_path)) {{
            iw_f = file_text_open_read(iw_path);
            if (iw_f >= 0) {{
                iw_name = file_text_read_string(iw_f);
                file_text_close(iw_f);
            }}
        }}
        global.__iw_slot_label[iw_i] = iw_name;
        iw_i += 1;
    }}
    global.__iw_sl_cache_page = global.__iw_sl_page;
}}
"""


def slot_step(player_index, save_script, gui, native, controller, create_function, game_overs,
              snapshots=False, has_reverse=False, phase_variables=None, slot_identity=-1, arena=None,
              exclusive_rooms=None, gms_text=False, progress_only=False, inputs=InputSettings()):
    arena = arena or {}
    retire_departing_players = "\n".join(
        f"if (room != iw_room && iw_room == {room} && iw_pobj == {role}) {{\n"
        + "".join(f"    with ({obj}) if (object_index == {obj}) instance_destroy();\n" for obj in ancestors)
        + "}" for (room, role), ancestors in (exclusive_rooms or {}).items()
    )
    valid_identities = [slot_identity]
    if slot_identity < -1:
        valid_identities.append(slot_identity + 2**32)
    elif slot_identity >= 2**31:
        valid_identities.append(slot_identity - 2**32)
    if gms_text:
        valid_identities.extend(int(float(format(value, ".6g"))) for value in tuple(valid_identities))
    wrong_identity = " && ".join(f"iw_slot_identity != {value}" for value in valid_identities)
    text_vars = ""
    identity_write = "file_text_write_real(iw_f, iw_slot_identity);"
    read_progress = """
        iw_tl = file_text_read_real(iw_f);
        if (!file_text_eoln(iw_f) && !file_text_eof(iw_f)) iw_ctl = file_text_read_real(iw_f);
        file_text_readln(iw_f);
    """
    read_player = """
        iw_pobj = file_text_read_real(iw_f);
        if (!file_text_eoln(iw_f) && !file_text_eof(iw_f)) iw_hsp = file_text_read_real(iw_f);
        if (!file_text_eoln(iw_f) && !file_text_eof(iw_f)) iw_vsp = file_text_read_real(iw_f);
        if (!file_text_eoln(iw_f) && !file_text_eof(iw_f)) iw_slot_identity = file_text_read_real(iw_f);
        file_text_readln(iw_f);
    """
    read_timeline = f"""
        iw_tl_obj = file_text_read_real(iw_f); iw_tl_index = file_text_read_real(iw_f);
        if (!file_text_eoln(iw_f) && !file_text_eof(iw_f)) {{
            if (file_text_read_real(iw_f) == 1) {{
                iw_i = 0;
                while (iw_i < {TIMELINE_STATE_SIZE} && !file_text_eoln(iw_f) && !file_text_eof(iw_f)) {{
                    iw_tl_data[iw_i] = file_text_read_real(iw_f); iw_i += 1;
                }}
                iw_tl_exact = (iw_i == {TIMELINE_STATE_SIZE} && iw_tl_obj >= 0 && iw_tl_index >= 0);
            }}
        }}
        file_text_readln(iw_f);
    """
    if gms_text:
        text_vars = "var iw_slot_line, iw_slot_token, iw_slot_count, iw_slot_c, iw_slot_char, iw_slot_numbers;"
        identity_write = 'file_text_write_string(iw_f, string_format(iw_slot_identity, 0, 0));'
        read_progress = _gms_slot_line(("iw_tl", "iw_ctl"))
        read_player = _gms_slot_line(("iw_pobj", "iw_hsp", "iw_vsp", "iw_slot_identity"))
        read_timeline = _gms_slot_line(("iw_tl_obj", "iw_tl_index"), series=f"""
            if (iw_slot_count == @ + 1 + {TIMELINE_STATE_SIZE} && iw_slot_numbers[@] == 1) {{
                iw_i = 0;
                while (iw_i < {TIMELINE_STATE_SIZE}) {{ iw_tl_data[iw_i] = iw_slot_numbers[@ + 1 + iw_i]; iw_i += 1; }}
                iw_tl_exact = (iw_tl_obj >= 0 && iw_tl_index >= 0);
            }}
        """)
    players = _normalize_players(player_index)
    controllers = normalize_controllers(controller)
    ctl_slots = [(i, obj, name) for i, (obj, name) in enumerate(controllers)]
    ctl_vars = "\n".join(f"var iw_ctl_{i};" for i, _, _ in ctl_slots)
    ctl_reset = " ".join(f"iw_ctl_{i} = -1;" for i, _, _ in ctl_slots)
    ctl_read = "\n".join(
        f"if (!file_text_eof(iw_f)) {{ iw_ctl_{i} = file_text_read_real(iw_f); file_text_readln(iw_f); }}"
        for i, _, _ in ctl_slots
    )
    phase_capture = []
    phase_restore = []
    for index, name in enumerate(PHASE_VARIABLES):
        value_index = len(TIMELINE_STATE_FIELDS) + 2 * index
        present = f"iw_tl_data[{value_index}]"
        value = f"iw_tl_data[{value_index + 1}]"
        phase_capture.append(f"{present} = 0; {value} = 0;")
        if phase_variables:
            scope, prefix = ("id, ", "instance") if phase_variables == "instance" else ("", "local")
            key = f'{scope}"{name}"'
            phase_capture.append(f"""
            if (variable_{prefix}_exists({key})) {{
                {value} = variable_{prefix}_get({key});
                if (is_real({value})) {present} = 1; else {value} = 0;
            }}""")
            phase_restore.append(f"""
            if (global.__iw_save_tl_data[{value_index}] && variable_{prefix}_exists({key}))
                variable_{prefix}_set({key}, global.__iw_save_tl_data[{value_index + 1}]);""")
    timeline_capture = "\n".join(f"iw_tl_data[{index}] = {field};"
                                  for index, field in enumerate(TIMELINE_STATE_FIELDS))
    timeline_restore = "\n".join(f"{field} = global.__iw_save_tl_data[{index}];"
                                  for index, field in enumerate(TIMELINE_STATE_FIELDS))
    capture = progress_code(native, None, f"""
        if (timeline_running || (global.__iw_sl_state && iw_tl_obj < 0)) {{
            iw_tl = timeline_position; iw_tl_obj = object_index; iw_tl_index = timeline_index;
            if (global.__iw_sl_state) {{
                iw_tl_exact = 1; {timeline_capture} {''.join(phase_capture)}
            }}
        }}
    """, "") + "\n".join(
        f"with ({obj}) {{ iw_ctl_{i} = {name}; if (iw_ctl_{i} >= 0) iw_ctl = iw_ctl_{i}; }}"
        for i, obj, name in ctl_slots
    )
    ctl_write = "\n".join(
        f"file_text_write_real(iw_f, iw_ctl_{i}); file_text_writeln(iw_f);"
        for i, _, _ in ctl_slots
    )
    ctl_load = " ".join(f"global.__iw_save_ctl_value[{i}] = iw_ctl_{i};" for i, _, _ in ctl_slots)
    restore_timeline = f"""
        if (global.__iw_save_tl >= 0) {{
            if (global.__iw_save_tl_exact) {{
                with (global.__iw_save_tl_obj) {{
                    if (global.__iw_save_tl >= 0 && object_index == global.__iw_save_tl_obj &&
                        timeline_index == global.__iw_save_tl_index) {{
                        {''.join(phase_restore)}
                        timeline_position = global.__iw_save_tl;
                        {timeline_restore}
                        global.__iw_save_tl = -1;
                    }}
                }}
            }} else with (all) {{
                if (timeline_index >= 0 && global.__iw_save_tl >= 0) {{
                    if (global.__iw_save_tl_obj < 0 ||
                        (object_index == global.__iw_save_tl_obj && timeline_index == global.__iw_save_tl_index)) {{
                        timeline_position = global.__iw_save_tl; timeline_running = 1;
                        global.__iw_save_tl = -1;
                    }}
                }}
            }}
            if (global.__iw_save_tl >= 0) iw_pending = 1;
        }}
    """ if native else ""
    restore_controllers = ""
    if controllers:
        restore_controllers = """
        if (global.__iw_save_ctl_detail) {
""" + "\n".join(f"""
            if (global.__iw_save_ctl_value[{i}] >= 0) {{
                if (instance_exists({obj})) {{
                    with ({obj}) {name} = global.__iw_save_ctl_value[{i}];
                    global.__iw_save_ctl_value[{i}] = -1;
                }} else iw_pending = 1;
            }}""" for i, obj, name in ctl_slots) + """
        } else if (global.__iw_save_ctl >= 0) {
            iw_ctl_done = 0;
""" + progress_code(False, controllers, "", "{name} = global.__iw_save_ctl; iw_ctl_done = 1;") + """
            if (iw_ctl_done) global.__iw_save_ctl = -1; else iw_pending = 1;
        }
"""
    has_player = " || ".join(f"instance_exists({p})" for p in players) if players else "false"
    depth = ", 0" if create_function == "instance_create_depth" else ""
    if players:
        cleanup = "".join(f"with ({obj}) instance_destroy();\n" for obj in game_overs)
        rev_restore = (
            "if (variable_global_exists(\"reverse\")) global.reverse = (global.__iw_save_grav < 0);"
            if has_reverse else
            "if (variable_global_exists(\"reverse\")) { if (global.reverse == 1 || global.__iw_save_grav < 0) global.reverse = (global.__iw_save_grav < 0); }"
        )
        if len(players) == 1:
            p0 = players[0]
            spawn = f"""
    if (!({has_player})) {{
        {cleanup}
        if (global.__iw_save_grav != {GRAVITY_NOT_SAVED}) {{
            if (variable_global_exists("grav")) {{ if (abs(global.grav) == 1) global.grav = global.__iw_save_grav; }}
            {rev_restore}
        }}
        {create_function}(global.__iw_save_x, global.__iw_save_y{depth}, {p0});
    }}"""
        else:
            pick_pobj = f"iw_spawn_obj = {players[0]};\n" + "".join(
                f"    if (global.__iw_save_pobj == {p}) iw_spawn_obj = {p};\n" for p in players[1:]
            )
            clear_other = "".join(
                f"        if (iw_spawn_obj != {p}) with ({p}) instance_destroy();\n" for p in players
            )
            spawn = f"""
    {pick_pobj}
    if (global.__iw_save_pobj >= 0 && !instance_exists(iw_spawn_obj)) {{
{clear_other}    }}
    if (!({has_player})) {{
        {cleanup}
        if (global.__iw_save_grav != {GRAVITY_NOT_SAVED}) {{
            if (variable_global_exists("grav")) {{ if (abs(global.grav) == 1) global.grav = global.__iw_save_grav; }}
            {rev_restore}
        }}
        {create_function}(global.__iw_save_x, global.__iw_save_y{depth}, iw_spawn_obj);
    }}"""
    else:
        spawn = ""
    capture_player = "".join(
        f"with ({p}) {{ iw_x = x; iw_y = y; iw_hsp = hspeed; iw_vsp = vspeed; iw_pobj = {p}; }}\n            "
        for p in players
    )
    if save_script and players:
        branches = " else ".join(
            f"if (instance_exists({p})) {{ with ({p}) {{ {save_script} }} }}"
            for p in players
        )
        save_game = f"if (iw_save) {{ {branches} }}"
    else:
        save_game = ""
    grav_reverse_capture = (
        'if (iw_grav == 0 && variable_global_exists("reverse")) { if (global.reverse != 0) iw_grav = -1; else iw_grav = 1; }'
        if has_reverse else
        'if (iw_grav == 0 && variable_global_exists("reverse")) { if (global.reverse == 1) iw_grav = -1; }'
    )
    snapshot_path = slot_path("global.__iw_sl_slot", "sav")
    shot_path = slot_path("global.__iw_sl_slot", "png")
    save_snapshot = f"""
                if (iw_save) {{
                    if (global.__iw_sl_state) {{
                        global.__iw_sl_ui = 0;
                        game_save({snapshot_path});
                    }} else if (file_exists({snapshot_path})) file_delete({snapshot_path});
                }}
""" if snapshots else ""
    load_snapshot = f"""
        if (iw_load && global.__iw_sl_state) {{
            if (file_exists({snapshot_path})) {{
                game_load({snapshot_path}); iw_load = false;
            }}
        }}
""" if snapshots else ""
    delete_snapshot = f"if (file_exists({snapshot_path})) file_delete({snapshot_path});" if snapshots else ""
    progress = f"""
var iw_spawn_obj, iw_pending, iw_ctl_done;
if (!global.__iw_lock_new && room == global.__iw_save_room) {{
    if (global.__iw_restore) {{
        {spawn}
    }}
    if (global.__iw_tl_lock > 1) global.__iw_tl_lock -= 1;
    else if (global.__iw_tl_lock == 1) {{
        iw_pending = 0;
        {restore_timeline}
        if (global.__iw_save_tl < 0) {{ {restore_controllers} }}
        {arena.get("restore", "")}
        global.__iw_progress_wait -= 1;
        if (!iw_pending || global.__iw_progress_wait <= 0) {{
            global.__iw_tl_lock = 0;
            if (iw_pending) global.__iw_sl_load_result = 3;
            else {{ global.__iw_sl_load_result = 2; {arena.get("done", "")} }}
        }}
    }}
}} else if (!global.__iw_lock_new && global.__iw_sl_load_result == 1) {{
    global.__iw_restore = 0; global.__iw_tl_lock = 0; global.__iw_sl_load_result = 3;
}}
if (global.__iw_lock_new == 2) global.__iw_lock_new = 1;
"""
    if progress_only:
        return progress
    # lock_new is 2 through the Step requesting a room change and 1 until
    # the next host Step. Player Step can run on either side of the host.
    return f"""
var iw_save, iw_load, iw_fresh_trial, iw_rename, iw_delete, iw_mx, iw_my, iw_path, iw_f, iw_i;
var iw_name, iw_room, iw_x, iw_y, iw_hsp, iw_vsp, iw_grav, iw_tl, iw_ctl, iw_pobj, iw_spawn_obj;
var iw_tl_obj, iw_tl_index, iw_tl_exact, iw_tl_data, iw_ctl_detail, iw_pending, iw_ctl_done, iw_slot_identity;
{ctl_vars}
{text_vars}
{arena.get("vars", "")}
if (global.__iw_lock_new == 1) global.__iw_lock_new = 0;
{slot_actions(gui, inputs=inputs)}
if (iw_load) {{
    global.__iw_sl_load_id += 1; global.__iw_sl_load_slot = global.__iw_sl_slot;
    global.__iw_sl_load_result = 4;
}}
if (iw_save || iw_load || iw_rename || iw_delete) {{
    iw_path = {slot_path("global.__iw_sl_slot")};
    iw_name = ""; iw_room = -1; iw_x = 0; iw_y = 0; iw_grav = {GRAVITY_NOT_SAVED}; iw_tl = -1; iw_ctl = -1; iw_pobj = -1;
    iw_hsp = 0; iw_vsp = 0; iw_slot_identity = -1; {arena.get("reset", "")}
    iw_tl_obj = -1; iw_tl_index = -1; iw_tl_exact = 0; iw_ctl_detail = 0; {ctl_reset}
    if (file_exists(iw_path)) {{
        iw_f = file_text_open_read(iw_path);
        if (iw_f >= 0) {{
            iw_name = file_text_read_string(iw_f); file_text_readln(iw_f);
            if (!file_text_eof(iw_f)) {{
                iw_room = file_text_read_real(iw_f); file_text_readln(iw_f);
                iw_x = file_text_read_real(iw_f); file_text_readln(iw_f);
                iw_y = file_text_read_real(iw_f); file_text_readln(iw_f);
                if (!file_text_eof(iw_f)) {{
                    iw_grav = file_text_read_real(iw_f); file_text_readln(iw_f);
                    {read_progress}
                    if (!file_text_eof(iw_f)) {{
                        {read_player}
                        if (!file_text_eof(iw_f)) {{
                            {read_timeline}
                            iw_ctl_detail = 1;
                            {ctl_read}
                            {arena.get("read", "")}
                        }}
                    }}
                }}
            }}
            file_text_close(iw_f);
        }}
    }}
    if (iw_delete) {{
        if (file_exists(iw_path)) file_delete(iw_path);
        if (file_exists({shot_path})) file_delete({shot_path});
        {delete_snapshot}
        global.__iw_sl_cache_page = -1;
    }} else {{
        if (iw_save && ({has_player})) {{
            iw_room = room; iw_grav = {GRAVITY_NOT_SAVED}; iw_tl = -1; iw_ctl = -1; iw_pobj = -1;
            iw_slot_identity = {slot_identity};
            iw_tl_obj = -1; iw_tl_index = -1; iw_tl_exact = 0; iw_ctl_detail = 1; {ctl_reset}
            if (variable_global_exists("grav")) {{ if (abs(global.grav) == 1) iw_grav = global.grav; }}
            {grav_reverse_capture}
            {capture_player}
            {capture}
            {arena.get("capture", "")}
            iw_name = room_get_name(room);
        }} else iw_save = false;
        if (iw_rename) {{
            iw_name = get_string("SL #" + string(global.__iw_sl_slot) + " name:", iw_name);
            iw_name = string_replace_all(string_replace_all(iw_name, chr(10), " "), chr(13), " ");
            if (iw_name == "") iw_rename = false;
        }}
        if (iw_save || iw_rename) {{
            if (iw_name == "") iw_name = room_get_name(room);
            if (!directory_exists("iw_sl")) directory_create("iw_sl");
            iw_f = file_text_open_write(iw_path);
            if (iw_f >= 0) {{
                file_text_write_string(iw_f, iw_name); file_text_writeln(iw_f);
                if (iw_room >= 0) {{
                    file_text_write_real(iw_f, iw_room); file_text_writeln(iw_f);
                    file_text_write_real(iw_f, iw_x); file_text_writeln(iw_f);
                    file_text_write_real(iw_f, iw_y); file_text_writeln(iw_f);
                    file_text_write_real(iw_f, iw_grav); file_text_writeln(iw_f);
                    file_text_write_real(iw_f, iw_tl);
                    if (iw_ctl >= 0) {{
                        file_text_write_string(iw_f, " "); file_text_write_real(iw_f, iw_ctl);
                    }}
                    file_text_writeln(iw_f);
                    if (iw_pobj >= 0 || iw_ctl_detail) {{
                        file_text_write_real(iw_f, iw_pobj); file_text_write_string(iw_f, " ");
                        file_text_write_real(iw_f, iw_hsp); file_text_write_string(iw_f, " ");
                        file_text_write_real(iw_f, iw_vsp); file_text_write_string(iw_f, " ");
                        {identity_write} file_text_writeln(iw_f);
                    }}
                    if (iw_ctl_detail) {{
                        file_text_write_real(iw_f, iw_tl_obj); file_text_write_string(iw_f, " ");
                        file_text_write_real(iw_f, iw_tl_index);
                        if (iw_tl_exact) {{
                            file_text_write_string(iw_f, " 1"); iw_i = 0;
                            while (iw_i < {TIMELINE_STATE_SIZE}) {{
                                file_text_write_string(iw_f, " ");
                                file_text_write_real(iw_f, iw_tl_data[iw_i]); iw_i += 1;
                            }}
                        }}
                        file_text_writeln(iw_f);
                        {ctl_write}
                        {arena.get("write", "")}
                    }}
                }}
                file_text_close(iw_f);
                global.__iw_sl_msg = 45; global.__iw_sl_cache_page = -1;
                if (iw_save && global.__iw_sl_ui) global.__iw_sl_ui = 0;
                {save_game}
                {save_snapshot}
            }}
        }}
        if (iw_load && iw_slot_identity != -1 && {wrong_identity}) {{
            global.__iw_sl_load_result = 5; iw_load = false;
        }}
        {load_snapshot}
        if (iw_load && room_exists(iw_room)) {{
            {retire_departing_players}
            global.__iw_sl_load_result = 2;
            global.__iw_save_room = iw_room; global.__iw_save_x = iw_x; global.__iw_save_y = iw_y;
            global.__iw_save_hspeed = iw_hsp; global.__iw_save_vspeed = iw_vsp;
            global.__iw_save_grav = iw_grav; global.__iw_save_tl = iw_tl; global.__iw_save_ctl = iw_ctl;
            global.__iw_save_pobj = iw_pobj;
            global.__iw_fresh_trial = iw_fresh_trial;
            global.__iw_save_tl_obj = iw_tl_obj; global.__iw_save_tl_index = iw_tl_index;
            global.__iw_save_tl_exact = iw_tl_exact;
            if (iw_tl_exact) {{
                iw_i = 0;
                while (iw_i < {TIMELINE_STATE_SIZE}) {{
                    global.__iw_save_tl_data[iw_i] = iw_tl_data[iw_i]; iw_i += 1;
                }}
            }}
            global.__iw_save_ctl_detail = iw_ctl_detail; {ctl_load}
            global.__iw_restore = 1; global.__iw_pp = 0; global.__iw_sl_ui = 0;
            global.__iw_sl_msg = 45; global.__iw_boot_tl = -1;
            if (variable_global_exists("gameStarted")) global.gameStarted = 1;
            global.__iw_tl_lock = 0;
            {arena.get("clear", "")}
            {arena.get("queue", "")}
            if (iw_tl >= 0 || iw_ctl >= 0{arena.get("has_state", "")}) {{
                global.__iw_sl_load_result = 1;
                global.__iw_tl_lock = 2; global.__iw_progress_wait = {SLOT_PROGRESS_WAIT};
                global.__iw_lock_new = 2;
                if (room == iw_room) room_restart(); else room_goto(iw_room);
            }} else if (room != iw_room) {{
                global.__iw_lock_new = 2; room_goto(iw_room);
            }}
        }}
    }}
}}
{progress}
{slot_labels()}
"""


LIVE_OPTION_FIELDS = ("god", "hit_on", "hp_max", "tp_on", "tp_mode", "jump", "rapid",
                      "reveal", "hud", "timer", "speed_idx", "sl_slot", "rf_int")


def live_sync_cmd(gms2=False, *, before_warp="", player_index=None, world_index=None, gm8=True, early_vm=False,
                  startup=StartupAudio(), warp_save_map=None, string_rooms=()):
    """Apply real-time commands pushed from the desktop trainer (iw_sl/cmd.txt)."""
    set_spd = (
        "game_set_speed(max(1, round(global.__iw_base_speed * global.__iw_speed)), 0);"
        if gms2 else
        "room_speed = max(1, round(global.__iw_base_speed * global.__iw_speed));"
    )
    get_spd = "game_get_speed(0)" if gms2 else "room_speed"
    read_options = "\n".join(
        f"iw_opts[{i}] = file_text_read_real(iw_cf); file_text_readln(iw_cf);"
        for i in range(len(LIVE_OPTION_FIELDS) - 1)
    )
    apply_toggles = "\n".join(
        f"if (floor(iw_mask / {1 << i}) mod 2) global.__iw_{name} = iw_opts[{i}];"
        for i, name in enumerate(LIVE_OPTION_FIELDS)
        if name not in {"hp_max", "timer", "speed_idx", "sl_slot", "rf_int"}
    )
    sync = _sync_warp_save(_normalize_players(player_index), "global.__iw_warp_room == room",
                           "global.__iw_warp_room = -1;", target_position=True, save_map=warp_save_map,
                           string_rooms=string_rooms)
    if not gm8 and warp_save_map is None:
        # The controller's Step shares arrival handling for cold and live warps.
        sync = ""
    elif before_warp:
        sync = f"if (global.__iw_paused) {{ {sync} }}"
    audio = startup.prepare("iw_a1", "instance_create_depth" if gms2 else "instance_create")
    declare = reset = wait = close = ""
    delete = "file_delete(iw_cp);"
    if audio:
        declare = "var iw_audio_busy;"
        reset = "iw_audio_busy = 0;"
        # While GMS is paused, activate its instances before checking their alarms next Step.
        prepare = f"{before_warp} iw_audio_busy = 1;" if before_warp else audio
        wait = f"""
                if (iw_act == 1 && !global.__iw_safe_minimal && room_exists(iw_a1)) {{
                    if (room != iw_a1 || (iw_a2 >= 0 && iw_a3 >= 0 && iw_a5 >= 0)) {{
                        {prepare}
                    }}
                }}
                if (!iw_audio_busy) {{
"""
        close = "}"
        delete = f"if (!iw_audio_busy) {delete}"
    return f"""
{declare}
var iw_opts, iw_mask, iw_nstate;
var iw_cp, iw_cf, iw_cseq, iw_nhp, iw_ntm, iw_nspd, iw_nsl, iw_nrf, iw_act, iw_a1, iw_a2, iw_a3, iw_a4, iw_a5, iw_a6;
global.__iw_ipc_t += 1;
if (global.__iw_ipc_t mod 5 == 0) {{
    iw_cp = "iw_sl" + chr(92) + "cmd.txt";
    if (file_exists(iw_cp)) {{
        iw_cf = file_text_open_read(iw_cp);
        if (iw_cf >= 0) {{
            {reset}
            iw_cseq = file_text_read_real(iw_cf); file_text_readln(iw_cf);
            if (iw_cseq > global.__iw_cmd_seq) {{
                {read_options}
                iw_act = round(file_text_read_real(iw_cf)); file_text_readln(iw_cf);
                iw_a1 = file_text_read_real(iw_cf); file_text_readln(iw_cf);
                iw_a2 = file_text_read_real(iw_cf); file_text_readln(iw_cf);
                iw_a3 = file_text_read_real(iw_cf); file_text_readln(iw_cf);
                iw_a4 = file_text_read_real(iw_cf); file_text_readln(iw_cf);
                iw_a5 = file_text_read_real(iw_cf); file_text_readln(iw_cf);
                iw_a6 = file_text_read_real(iw_cf); file_text_readln(iw_cf);
                {wait}
                global.__iw_cmd_seq = iw_cseq;
                iw_mask = 4095;
                iw_nrf = global.__iw_rf_int;
                if (!file_text_eof(iw_cf)) {{
                    iw_nrf = max(1, min(60, round(file_text_read_real(iw_cf)))); file_text_readln(iw_cf);
                    iw_mask = 8191;
                    if (!file_text_eof(iw_cf)) {{
                        iw_nstate = file_text_read_real(iw_cf);
                        if (iw_nstate >= 0 && !global.__iw_safe_minimal) global.__iw_sl_state = iw_nstate;
                        file_text_readln(iw_cf);
                        if (!file_text_eof(iw_cf)) iw_mask = file_text_read_real(iw_cf);
                    }}
                }}
                if (global.__iw_safe_minimal) {{
                    iw_mask = 2048 * (floor(iw_mask / 2048) mod 2);
                    if (iw_act != 4 && iw_act != 5) iw_act = 0;
                }} else if (iw_mask) global.__iw_options_dirty = 1;
                {apply_toggles}
                iw_nhp = max(0, round(iw_opts[2]));
                if (floor(iw_mask / 4) mod 2 && iw_nhp != global.__iw_hp_max) {{
                    global.__iw_hp_max = iw_nhp; global.__iw_hp = iw_nhp; global.__iw_hit_cd = 0;
                }}
                iw_ntm = iw_opts[9];
                if (floor(iw_mask / 512) mod 2 && iw_ntm != global.__iw_timer) {{
                    global.__iw_timer = iw_ntm;
                    if (global.__iw_t_last_rm != room) global.__iw_t_room = 0;
                    global.__iw_t_last_rm = room;
                }}
                iw_nspd = round(iw_opts[10]);
                if (floor(iw_mask / 1024) mod 2 && iw_nspd >= 0 && iw_nspd <= 4 && iw_nspd != global.__iw_speed_idx) {{
                    if (global.__iw_speed_idx == 2 && {get_spd} > 0) global.__iw_base_speed = {get_spd};
                    global.__iw_speed_idx = iw_nspd;
                    global.__iw_speed = power(2, global.__iw_speed_idx - 2);
                    {set_spd}
                    global.__iw_applied_speed = {get_spd};
                    global.__iw_spd_msg = 90;
                }}
                iw_nsl = round(iw_opts[11]);
                if (floor(iw_mask / 2048) mod 2 && iw_nsl >= 1 && iw_nsl <= 50 && iw_nsl != global.__iw_sl_slot) {{
                    global.__iw_sl_slot = iw_nsl;
                    global.__iw_sl_page = floor((iw_nsl - 1) / 10);
                    global.__iw_sl_cache_page = -1;
                }}
                if (floor(iw_mask / 4096) mod 2) {{
                    global.__iw_rf_int = iw_nrf;
                    if (global.__iw_rf_cd > iw_nrf) global.__iw_rf_cd = iw_nrf;
                }}
                if (iw_act == 1 && room_exists(iw_a1)) {{
                    {before_warp}
                    if (global.__iw_sl_load_result == 1) global.__iw_sl_load_result = 3;
                    global.__iw_save_arena_n = 0; global.__iw_save_arena_ok = 0;
                    if (iw_a2 >= 0 && iw_a3 >= 0) {{
                        global.__iw_save_room = iw_a1; global.__iw_save_x = iw_a2; global.__iw_save_y = iw_a3;
                        global.__iw_save_hspeed = 0; global.__iw_save_vspeed = 0;
                        global.__iw_save_grav = iw_a4; global.__iw_save_tl = iw_a5; global.__iw_save_ctl = iw_a5;
                        global.__iw_save_pobj = iw_a6;
                        global.__iw_save_tl_obj = -1; global.__iw_save_tl_index = -1; global.__iw_save_tl_exact = 0;
                        global.__iw_save_ctl_detail = 0;
                        global.__iw_restore = 1; global.__iw_pp = 0; global.__iw_boot_tl = -1;
                        global.__iw_tl_lock = 0;
                        if (iw_a5 >= 0) {{ global.__iw_tl_lock = 2; global.__iw_progress_wait = {SLOT_PROGRESS_WAIT}; }}
                    }} else {{
                        global.__iw_restore = 0; global.__iw_pp = 0; global.__iw_boot_tl = iw_a5;
                        global.__iw_boot_tl_index = iw_a6;
                        global.__iw_tl_lock = 0;
                    }}
                    global.__iw_sl_ui = 0; global.__iw_sl_msg = 45;
                    {_NATIVE_SAVE_READY}
                    global.__iw_warp_room = iw_a1;
                    {_warp_difficulty(world_index, gm8=gm8, early_vm=early_vm)}
                    if (global.__iw_tl_lock > 0) {{
                        global.__iw_lock_new = 2;
                        if (room == iw_a1) room_restart(); else room_goto(iw_a1);
                    }} else if (room != iw_a1) {{
                        global.__iw_lock_new = 2; room_goto(iw_a1);
                    }}
                }} else if (iw_act == 2) {{
                    global.__iw_hits = 0; global.__iw_hit_cd = 0; global.__iw_hp = global.__iw_hp_max;
                }} else if (iw_act == 3) {{
                    global.__iw_t_total = 0; global.__iw_t_room = 0; global.__iw_t_cnt = 0;
                    global.__iw_t_last_rm = room;
                }} else if (iw_act == 4) {{
                    global.__iw_cmd_save = 1;
                }} else if (iw_act == 5) {{
                    global.__iw_cmd_load = 1;
                    if (iw_a1 == 1) global.__iw_cmd_load = 2;
                }} else if (iw_act == 6) {{
                    global.__iw_cmd_tl_delta = round(iw_a1);
                }}
                global.__iw_last_st = "";
                {close}
            }}
            file_text_close(iw_cf);
            {delete}
        }}
    }}
}}
{sync}
"""


def slot_sync_cmd():
    """Read the trainer command file and accept only slot operations."""
    return """
var iw_cp, iw_cf, iw_seq, iw_slot, iw_act, iw_arg, iw_i, iw_mask;
global.__iw_ipc_t += 1;
if (global.__iw_ipc_t mod 5 == 0) {
    iw_cp = "iw_sl" + chr(92) + "cmd.txt";
    if (file_exists(iw_cp)) {
        iw_cf = file_text_open_read(iw_cp);
        if (iw_cf >= 0) {
            iw_seq = file_text_read_real(iw_cf); file_text_readln(iw_cf);
            if (iw_seq > global.__iw_cmd_seq) {
                iw_i = 0;
                while (iw_i < 11) { file_text_readln(iw_cf); iw_i += 1; }
                iw_slot = round(file_text_read_real(iw_cf)); file_text_readln(iw_cf);
                iw_act = round(file_text_read_real(iw_cf)); file_text_readln(iw_cf);
                iw_arg = file_text_read_real(iw_cf); file_text_readln(iw_cf);
                iw_i = 0;
                while (iw_i < 7 && !file_text_eof(iw_cf)) { file_text_readln(iw_cf); iw_i += 1; }
                iw_mask = 2048;
                if (!file_text_eof(iw_cf)) iw_mask = file_text_read_real(iw_cf);
                if (floor(iw_mask / 2048) mod 2 && iw_slot >= 1 && iw_slot <= 50) {
                    global.__iw_sl_slot = iw_slot;
                    global.__iw_sl_page = floor((iw_slot - 1) / 10);
                }
                if (iw_act == 4) global.__iw_cmd_save = 1;
                if (iw_act == 5) {
                    global.__iw_cmd_load = 1;
                    if (iw_arg == 1) global.__iw_cmd_load = 2;
                }
                global.__iw_cmd_seq = iw_seq;
                global.__iw_last_st = "";
            }
            file_text_close(iw_cf);
            file_delete(iw_cp);
        }
    }
}
"""


def live_sync_state(gms2=False):
    """Publish current in-game trainer state to iw_sl/state.txt only when changed."""
    get_spd = "game_get_speed(0)" if gms2 else "room_speed"
    return f"""
var iw_sp, iw_sf2, iw_st_s;
if (global.__iw_ipc_t mod 5 == 0) {{
    iw_st_s = string(global.__iw_god) + " " + string(global.__iw_hit_on) + " " + string(global.__iw_hits);
    iw_st_s += " " + string(global.__iw_hp) + " " + string(global.__iw_hp_max) + " " + string(global.__iw_tp_on);
    iw_st_s += " " + string(global.__iw_tp_mode) + " " + string(global.__iw_jump) + " " + string(global.__iw_rapid);
    iw_st_s += " " + string(global.__iw_reveal) + " " + string(global.__iw_hud) + " " + string(global.__iw_timer);
    iw_st_s += " " + string(global.__iw_speed_idx) + " " + string(global.__iw_sl_slot);
    iw_st_s += " " + string(room) + " " + string({get_spd});
    iw_st_s += " " + string(global.__iw_rf_int) + " " + string(global.__iw_progress);
    iw_st_s += " " + string(round(global.__iw_t_total * 100)) + " " + string(round(global.__iw_t_room * 100));
    iw_st_s += " " + string(global.__iw_sl_load_id) + " " + string(global.__iw_sl_load_slot);
    iw_st_s += " " + string(global.__iw_sl_load_result);
    iw_st_s += " " + string(global.__iw_sl_state + 0) + " " + string(global.__iw_cmd_seq);
    if (iw_st_s != global.__iw_last_st) {{
        if (!directory_exists("iw_sl")) directory_create("iw_sl");
        iw_sp = "iw_sl" + chr(92) + "state.txt";
        iw_sf2 = file_text_open_write(iw_sp);
        if (iw_sf2 >= 0) {{
            file_text_write_string(iw_sf2, iw_st_s); file_text_writeln(iw_sf2);
            file_text_write_string(iw_sf2, room_get_name(room)); file_text_writeln(iw_sf2);
            file_text_close(iw_sf2);
            global.__iw_last_st = iw_st_s;
        }}
    }}
}}
"""


def practice_options(config, game_identity):
    """Keep live settings through a native restart of the same configured game."""
    defaults = {
        "god": config.god, "hit_on": config.hit_count, "hp_max": config.hp_max,
        "jump": config.inf_jump, "rapid": config.rapid_fire, "rf_int": config.rf_interval,
        "tp_on": 1, "tp_mode": teleport_mode_index(config), "reveal": config.reveal,
        "hud": config.hud, "timer": config.timer, "speed_idx": 2,
    }
    signature = crc32(repr((game_identity, tuple(defaults.items()))).encode("ascii")) & 0x3FFFFFFF
    path = '"iw_sl" + chr(92) + "settings.txt"'
    assign = "\n".join(f"global.__iw_{key} = iw_options[{index}];" for index, key in enumerate(defaults))
    write = "\n".join(f"file_text_write_real(iw_opts_file, global.__iw_{key} + 0); file_text_writeln(iw_opts_file);"
                      for key in defaults)
    load = f"""
var iw_opts_file, iw_opts_path, iw_opts_i, iw_options;
if (!global.__iw_options_loaded) {{
    global.__iw_options_loaded = 1;
    iw_opts_path = {path};
    if (file_exists(iw_opts_path)) {{
        iw_opts_file = file_text_open_read(iw_opts_path);
        if (iw_opts_file >= 0) {{
            if (!file_text_eof(iw_opts_file)) {{
                if (file_text_read_real(iw_opts_file) == {signature}) {{
                    file_text_readln(iw_opts_file); iw_opts_i = 0;
                    while (iw_opts_i < {len(defaults)} && !file_text_eof(iw_opts_file)) {{
                        iw_options[iw_opts_i] = file_text_read_real(iw_opts_file);
                        file_text_readln(iw_opts_file); iw_opts_i += 1;
                    }}
                    if (iw_opts_i == {len(defaults)}) {{
                        {assign}
                        global.__iw_hp = global.__iw_hp_max;
                        global.__iw_speed = power(2, global.__iw_speed_idx - 2);
                    }}
                }}
            }}
            file_text_close(iw_opts_file);
        }}
    }}
}}
"""
    save = f"""
if (global.__iw_options_dirty) {{
    global.__iw_options_dirty = 0;
    if (!directory_exists("iw_sl")) directory_create("iw_sl");
    iw_opts_path = {path};
    iw_opts_file = file_text_open_write(iw_opts_path);
    if (iw_opts_file >= 0) {{
        file_text_write_real(iw_opts_file, {signature}); file_text_writeln(iw_opts_file);
        {write}
        file_text_close(iw_opts_file);
    }}
}}
"""
    return load, save


def main_step(config, player_index, save_script="", gui=False, native=True, controller=None,
              create_function="instance_create", game_overs=(), escape_ends_game=False,
              snapshots=False, has_reverse=False, phase_variables=None, slot_identity=-1, arena=None,
              exclusive_rooms=None, gms_text=False, vm_slots=False, boot_save="", boot_cleanup=(), boot_world=(),
              world_index=None, early_vm=False, startup=StartupAudio(), warp_save_map=None, string_rooms=()):
    legacy_escape = """
if (!global.__iw_sl_ui && keyboard_check_pressed(vk_escape)) game_end();
""" if escape_ends_game else ""
    gms2 = create_function == "instance_create_depth"
    if config.safe_minimal:
        return init_state(config) + slot_sync_cmd() + live_sync_state(gms2)
    load_options, save_options = practice_options(config, slot_identity if slot_identity == -1 else slot_identity & 0xFFFFFFFF)
    aliases = ""
    if config.inputs.aliases:
        mapping = "".join(f"keyboard_set_map({key}, {native_key}); " for key, native_key in config.inputs.aliases)
        aliases = f"if (!global.__iw_input_mapped) {{ {mapping}global.__iw_input_mapped = 1; }}\n"
    slots = "if (global.__iw_lock_new == 1) global.__iw_lock_new = 0;\n" if config.full_state else slot_step(
        player_index, save_script, gui, native, controller, create_function, game_overs,
        snapshots, has_reverse=has_reverse, phase_variables=phase_variables,
        slot_identity=slot_identity, arena=arena, exclusive_rooms=exclusive_rooms, gms_text=gms_text,
        progress_only=vm_slots, inputs=config.inputs,
    )
    code = (init_state(config) + aliases + load_options
            + hotkeys(gms2, slot_menu=not config.full_state, player_index=player_index, game_overs=game_overs,
                      world_index=world_index, gm8=not vm_slots, early_vm=early_vm,
                      inputs=config.inputs)
            + legacy_escape + gm8_boot_warp(config, player_index, create_function, boot_save=boot_save,
                                           gm8=not vm_slots, boot_cleanup=boot_cleanup, boot_world=boot_world,
                                           world_index=world_index, early_vm=early_vm, startup=startup,
                                           warp_save_map=warp_save_map, string_rooms=string_rooms)
            + live_sync_cmd(gms2, player_index=player_index, world_index=world_index, gm8=not vm_slots,
                            early_vm=early_vm, startup=startup, warp_save_map=warp_save_map, string_rooms=string_rooms)
            + save_options + slots + skip_progress(native, controller, inputs=config.inputs)
            + live_sync_state(gms2))
    return code


def gms_speed_sync(gms2):
    speed = "game_get_speed(0)" if gms2 else "room_speed"
    scaled = "max(1, round(global.__iw_base_speed * global.__iw_speed))"
    apply = f"game_set_speed({scaled}, 0);" if gms2 else f"room_speed = {scaled};"
    sample = f"{speed} > 0"
    if gms2:
        sample += f" && (global.__iw_speed_idx == 2 || {speed} != global.__iw_applied_speed)"
    return f"""
if (global.__iw_speed_room != room || global.__iw_speed_idx == 2) {{
    global.__iw_speed_room = room;
    if ({sample}) global.__iw_base_speed = {speed};
}}
if (global.__iw_speed_idx != 2) {{
    {apply}
    global.__iw_applied_speed = {speed};
}}
"""


def gms_speed_room_entry(gms2):
    # GMS2's game speed can carry the previous room's multiplier across a transition.
    restore = """
if (global.__iw_speed_idx != 2 && game_get_speed(0) == global.__iw_applied_speed)
    game_set_speed(global.__iw_base_speed, 0);
""" if gms2 else ""
    return restore + "global.__iw_speed_room = -1; global.__iw_applied_speed = -1;"



def speed_tail(config):
    """Apply selected speed after native GM8 Step/Collision handlers write room_speed."""
    return init_state(config) + """
if (global.__iw_speed_idx != 2) {
    if (room_speed != global.__iw_applied_speed && room_speed > 0) global.__iw_base_speed = room_speed;
    room_speed = max(1, round(global.__iw_base_speed * global.__iw_speed));
    global.__iw_applied_speed = room_speed;
} else global.__iw_base_speed = room_speed;
"""


def world_draw(player_index, pro=True):
    players = _normalize_players(player_index)
    a_get = " iw_world_alpha = draw_get_alpha();" if pro else ""
    a_var = ", iw_world_alpha" if pro else ""
    a_55 = " draw_set_alpha(0.55);" if pro else ""
    a_rst = " draw_set_alpha(iw_world_alpha);" if pro else ""
    boxes = "".join(
        f"    with ({p}) draw_rectangle(bbox_left - 2, bbox_top - 2, bbox_right + 2, bbox_bottom + 2, true);\n"
        for p in players
    )
    flash = f"""
if (global.__iw_hit_cd > 0) {{
    draw_set_color(c_red);{a_55}
{boxes}}}
""" if players else ""
    return f"""
var iw_world_color{a_var}, iw_left, iw_right, iw_top, iw_bottom;
if (global.__iw_reveal || global.__iw_hit_cd > 0) {{
    iw_world_color = draw_get_color();{a_get}
    if (global.__iw_reveal) {{
        draw_set_color(c_yellow);{a_55}
        with (all) {{
            if (!visible || image_alpha < 0.25) {{
                iw_left = bbox_left; iw_right = bbox_right;
                iw_top = bbox_top; iw_bottom = bbox_bottom;
                if (sprite_index < 0) {{
                    iw_left = x - 8; iw_right = x + 8; iw_top = y - 8; iw_bottom = y + 8;
                }}
                draw_rectangle(iw_left, iw_top, iw_right, iw_bottom, true);
                draw_line(x - 6, y, x + 6, y);
                draw_line(x, y - 6, x, y + 6);
            }}
        }}
    }}
""" + flash + f"""
    draw_set_color(iw_world_color);{a_rst}
}}
"""


def overlay_hitbox_space(gui, camera):
    if not gui:
        return """
iw_cover_x = 0; iw_cover_y = 0;
iw_cover_sx = 1; iw_cover_sy = 1;
"""
    # GUI coordinates stay in screen space while collision boxes are in room space.
    primary_view = view_origin(camera=camera).replace("view_current", "iw_cover_view")
    for draw_var, world_var in (("iw_vx", "iw_cover_x"), ("iw_vy", "iw_cover_y"),
                                ("iw_vw", "iw_cover_w"), ("iw_vh", "iw_cover_h")):
        primary_view = primary_view.replace(draw_var, world_var)
    return f"""
var iw_cover_view, iw_cover_w, iw_cover_h;
iw_cover_view = 0;
if (view_enabled) {{
    while (iw_cover_view < 7 && !view_visible[iw_cover_view]) iw_cover_view += 1;
}}
{primary_view}
iw_cover_sx = iw_cover_w / max(1, iw_vw); iw_cover_sy = iw_cover_h / max(1, iw_vh);
"""


def overlay_occlusion(player_index, left, top, right, bottom):
    player_hits = "".join(f"""
    with ({player}) {{
        if (bbox_right >= iw_cover_l - 4 && bbox_left <= iw_cover_r + 4 &&
            bbox_bottom >= iw_cover_t - 4 && bbox_top <= iw_cover_b + 4) iw_cover_alpha = 0.38;
    }}
""" for player in _normalize_players(player_index))
    return f"""
    iw_cover_l = iw_cover_x + ({left}) * iw_cover_sx;
    iw_cover_t = iw_cover_y + ({top}) * iw_cover_sy;
    iw_cover_r = iw_cover_x + ({right}) * iw_cover_sx;
    iw_cover_b = iw_cover_y + ({bottom}) * iw_cover_sy;
    iw_cover_alpha = 1;
    {player_hits}
    if (iw_cover_alpha == 1) {{
        if (collision_rectangle(iw_cover_l, iw_cover_t, iw_cover_r, iw_cover_b, all, false, true) >= 0)
            iw_cover_alpha = 0.62;
    }}
"""


_HIT_GLYPHS = {  # Each digit encodes a row of the 3-by-5 glyph.
    " ": "00000", "A": "25755", "D": "65556", "G": "74557", "J": "11157",
    "K": "55655", "L": "44447", "M": "77555", "N": "57775", "P": "75744",
    "R": "75655", "S": "74717", "V": "55552", "X": "55255", "/": "11244",
    "[": "64446", "]": "31113", "H": "55755", "I": "72227", "T": "72222", ":": "02020", "0": "75557", "1": "26227",
    "2": "71747", "3": "71717", "4": "55711", "5": "74717", "6": "74757", "7": "71122",
    "8": "75757", "9": "75717", "(": "24442", "O": "75557", "F": "74744", ")": "21112",
    ".": "00002", "-": "00700", "+": "02720", "E": "74747", "e": "02743",
}


def hit_counter_draw(gui=False, camera=False, pro=True, player_index=None):
    # Primitive glyphs keep the counter independent of the game's font and alignment.
    cover = overlay_occlusion(player_index, "iw_vx", "iw_vy", "iw_hit_r", "iw_hit_b") if pro else ""
    cover_setup = """var iw_cover_x, iw_cover_y, iw_cover_sx, iw_cover_sy;
var iw_cover_l, iw_cover_t, iw_cover_r, iw_cover_b, iw_cover_alpha;""" if pro else ""
    fade = " * iw_cover_alpha" if pro else ""
    get_alpha = "iw_alpha = draw_get_alpha();" if pro else ""
    restore_alpha = "draw_set_alpha(iw_alpha);" if pro else ""
    panel_alpha = f"draw_set_alpha(0.72{fade});" if pro else ""
    text_alpha = f"draw_set_alpha(1{fade});" if pro else ""
    return f"""
var iw_color, iw_alpha, iw_vx, iw_vy, iw_vw, iw_vh;
var iw_hit_text, iw_hit_detail, iw_hit_len, iw_hit_scale, iw_hit_r, iw_hit_b, iw_hit_index, iw_hit_glyph;
var iw_hit_row, iw_hit_column, iw_hit_bits, iw_hit_x, iw_hit_y;
{cover_setup}
iw_hit_text = ""; iw_hit_detail = "";
if (!global.__iw_sl_ui) {{
    if (global.__iw_hit_on || global.__iw_hud) {{
        iw_hit_text = "HIT:" + string(global.__iw_hits);
        if (!global.__iw_hit_on) iw_hit_text += "(OFF)";
    }}
    if (global.__iw_hud) {{
        iw_hit_detail = "GOD:" + string(global.__iw_god);
        if (global.__iw_hp_max > 0) iw_hit_detail += " HP:" + string(global.__iw_hp) + "/" + string(global.__iw_hp_max);
        iw_hit_detail += " JMP:" + string(global.__iw_jump) + " RF:" + string(global.__iw_rapid);
        iw_hit_detail += " REV:" + string(global.__iw_reveal) + " TP:" + string(global.__iw_tp_on);
        iw_hit_detail += " SL No." + string(global.__iw_sl_slot) + " " + string(global.__iw_speed) + "x(" + string(fps) + "/" + string(room_speed) + ")";
        if (global.__iw_progress >= 0) iw_hit_detail += " TL:" + string(global.__iw_progress);
        if (global.__iw_sl_msg > 0) iw_hit_detail += " [OK]";
    }} else if (global.__iw_god || global.__iw_jump || global.__iw_rapid || global.__iw_reveal || global.__iw_hit_on || global.__iw_hp_max > 0 || global.__iw_sl_msg > 0 || global.__iw_speed_idx != 2 || global.__iw_spd_msg > 0) {{
        if (global.__iw_god) {{
            if (global.__iw_hp_max > 0) iw_hit_detail += "HP " + string(global.__iw_hp) + "/" + string(global.__iw_hp_max);
            else iw_hit_detail += "GOD";
        }}
        if (global.__iw_jump) {{ if (iw_hit_detail != "") iw_hit_detail += " "; iw_hit_detail += "JMP"; }}
        if (global.__iw_rapid) {{ if (iw_hit_detail != "") iw_hit_detail += " "; iw_hit_detail += "RF"; }}
        if (global.__iw_reveal) {{ if (iw_hit_detail != "") iw_hit_detail += " "; iw_hit_detail += "REV"; }}
        if (!global.__iw_tp_on) {{ if (iw_hit_detail != "") iw_hit_detail += " "; iw_hit_detail += "TP:OFF"; }}
        if (global.__iw_sl_msg > 0) {{
            if (iw_hit_detail != "") iw_hit_detail += " ";
            iw_hit_detail += "[SL No." + string(global.__iw_sl_slot) + " OK]";
        }}
        if (global.__iw_speed_idx != 2 || global.__iw_spd_msg > 0) {{
            if (iw_hit_detail != "") iw_hit_detail += " ";
            iw_hit_detail += "SPD " + string(global.__iw_speed) + "x(" + string(room_speed) + "fps)";
        }}
    }}
    if (iw_hit_detail != "") {{
        if (iw_hit_text != "") iw_hit_text += " ";
        iw_hit_text += iw_hit_detail;
    }}
}}
if (!global.__iw_sl_ui && iw_hit_text != "") {{
    {view_origin(gui, camera)}
    {overlay_hitbox_space(gui, camera) if pro else ""}
    iw_vx += 8; iw_vy += 8;
    iw_color = draw_get_color(); {get_alpha}
    iw_hit_text = string_upper(iw_hit_text);
    iw_hit_len = string_length(iw_hit_text);
    iw_hit_scale = min(2, max(1, iw_vw - 26) / (iw_hit_len * 4 - 1));
    iw_hit_r = iw_vx + (iw_hit_len * 4 - 1) * iw_hit_scale + 10;
    iw_hit_b = iw_vy + 5 * iw_hit_scale + 8;
    {cover}
    draw_set_color(c_black); {panel_alpha}
    draw_rectangle(iw_vx, iw_vy, iw_hit_r, iw_hit_b, false);
    if (global.__iw_hit_cd > 0) draw_set_color(c_red);
    else if (!global.__iw_hud && global.__iw_speed_idx != 2) draw_set_color(c_yellow);
    else draw_set_color(c_white);
    {text_alpha}
    iw_hit_index = 1;
    while (iw_hit_index <= iw_hit_len) {{
        iw_hit_glyph = string_pos(string_char_at(iw_hit_text, iw_hit_index), "{''.join(_HIT_GLYPHS)}");
        iw_hit_row = 0;
        while (iw_hit_glyph > 0 && iw_hit_row < 5) {{
            iw_hit_bits = real(string_char_at("{''.join(_HIT_GLYPHS.values())}", (iw_hit_glyph - 1) * 5 + iw_hit_row + 1));
            iw_hit_column = 2;
            while (iw_hit_bits > 0) {{
                if (iw_hit_bits mod 2) {{
                    iw_hit_x = iw_vx + 5 + ((iw_hit_index - 1) * 4 + iw_hit_column) * iw_hit_scale;
                    iw_hit_y = iw_vy + 4 + iw_hit_row * iw_hit_scale;
                    draw_rectangle(iw_hit_x, iw_hit_y, iw_hit_x + iw_hit_scale, iw_hit_y + iw_hit_scale, false);
                }}
                iw_hit_bits = floor(iw_hit_bits / 2);
                iw_hit_column -= 1;
            }}
            iw_hit_row += 1;
        }}
        iw_hit_index += 1;
    }}
    draw_set_color(iw_color); {restore_alpha}
}}
"""


def overlay(config, gui=False, gms=False, camera=False, alignment_getters=True, initialize=True, pro=True,
            player_index=None, hit_counter=True):
    cover_vars = """var iw_cover_x, iw_cover_y, iw_cover_sx, iw_cover_sy;
var iw_cover_l, iw_cover_t, iw_cover_r, iw_cover_b, iw_cover_alpha;""" if pro else ""
    hitbox_space = overlay_hitbox_space(gui, camera) if pro else ""
    apple_cover = overlay_occlusion(player_index, "iw_wx - 12", "iw_wy - 16",
                                    "iw_wx + 12", "max(iw_wy + 11, iw_vy + iw_vh - 10)") if pro else ""
    save_key = config.inputs.hotkey("save")
    load_key = config.inputs.hotkey("load")
    name_label = "NAME" if 78 in reserved_bindings(config.inputs) else "NAME N"
    save_label = "SAVE" + (f" {key_name(save_key)}" if save_key else "")
    load_label = "LOAD" + (f" {key_name(load_key)}" if load_key else "")
    # Shift combinations need more space than the 72-pixel buttons provide.
    menu_footer = ""
    if max(len(save_label), len(load_label)) > 8:
        menu_footer = f"""
    draw_text(iw_px + 10, iw_py + 288, "{save_label}");
    draw_text(iw_px + 162, iw_py + 288, "{load_label}");"""
        save_label, load_label = "SAVE", "LOAD"
    timer_bottom = "iw_vy + 4 + (2 + iw_sp_n) * iw_lh"
    timer_cover = overlay_occlusion(player_index, "iw_tx", "iw_vy", "iw_tx + 148", timer_bottom) if pro else ""
    fade = " * iw_cover_alpha" if pro else ""

    code = f"""
var iw_color, iw_alpha, iw_vx, iw_vy, iw_vw, iw_vh;
var iw_px, iw_py, iw_i, iw_slot, iw_ry, iw_label;
var iw_tm, iw_ts, iw_tcs, iw_tstr, iw_rm_m, iw_rm_s, iw_rm_cs, iw_rm_str, iw_tx, iw_sp_start, iw_sp_n, iw_lh;
var iw_wx, iw_wy, iw_bob, iw_sway, iw_wink;
{cover_vars}
iw_color = draw_get_color();
iw_alpha = draw_get_alpha();
{view_origin(gui, camera)}
{hitbox_space}
global.__iw_view_x = iw_vx; global.__iw_view_y = iw_vy;
iw_vx += 8; iw_vy += 8;
if (global.__iw_sl_ui) {{
    iw_px = iw_vx + 8; iw_py = iw_vy + 8;
    draw_set_color(c_black); draw_set_alpha(0.88);
    draw_rectangle(iw_px, iw_py, iw_px + 316, iw_py + {312 if menu_footer else 292}, false);
    draw_set_color(c_aqua); draw_set_alpha(0.95);
    draw_rectangle(iw_px, iw_py, iw_px + 316, iw_py + {312 if menu_footer else 292}, true);
    draw_set_color(c_white); draw_set_alpha(1);
    draw_text(iw_px + 8, iw_py + 7, "SL [" + string(global.__iw_sl_page + 1) + "/5]  #" + string(global.__iw_sl_slot));
    draw_set_color(c_dkgray); draw_rectangle(iw_px + 192, iw_py + 5, iw_px + 230, iw_py + 23, false);
    draw_rectangle(iw_px + 234, iw_py + 5, iw_px + 272, iw_py + 23, false);
    draw_set_color(c_maroon); draw_rectangle(iw_px + 282, iw_py + 5, iw_px + 310, iw_py + 23, false);
    draw_set_color(c_white);
    draw_text(iw_px + 199, iw_py + 7, "<Pg");
    draw_text(iw_px + 241, iw_py + 7, "Pg>");
    draw_text(iw_px + 291, iw_py + 7, "X");
    iw_i = 0;
    while (iw_i < 10) {{
        iw_slot = global.__iw_sl_page * 10 + iw_i + 1;
        iw_ry = iw_py + 32 + iw_i * 22;
        if (iw_slot == global.__iw_sl_slot) {{
            draw_set_color(c_teal); draw_set_alpha(0.75);
            draw_rectangle(iw_px + 6, iw_ry, iw_px + 310, iw_ry + 20, false);
        }}
        iw_label = global.__iw_slot_label[iw_i];
        iw_i += 1;
        draw_set_alpha(1);
        if (iw_label != "---") draw_set_color(c_white); else draw_set_color(c_gray);
        draw_text(iw_px + 10, iw_ry + 3, "#" + string(iw_slot) + "  " + iw_label);
    }}
    draw_set_alpha(0.95);
    draw_set_color(c_green); draw_rectangle(iw_px + 8, iw_py + 258, iw_px + 80, iw_py + 284, false);
    draw_set_color(c_navy); draw_rectangle(iw_px + 84, iw_py + 258, iw_px + 156, iw_py + 284, false);
    draw_set_color(c_olive); draw_rectangle(iw_px + 160, iw_py + 258, iw_px + 234, iw_py + 284, false);
    draw_set_color(c_maroon); draw_rectangle(iw_px + 238, iw_py + 258, iw_px + 308, iw_py + 284, false);
    draw_set_color(c_white); draw_set_alpha(1);
    draw_text(iw_px + 14, iw_py + 264, "{save_label}");
    draw_text(iw_px + 90, iw_py + 264, "{load_label}");
    draw_text(iw_px + 170, iw_py + 264, "{name_label}");
    draw_text(iw_px + 255, iw_py + 264, "DEL");{menu_footer}
}}
if (global.__iw_timer) {{
    iw_lh = max(15, string_height("0") + 2);
    iw_tm = floor(global.__iw_t_total / 60);
    iw_ts = floor(global.__iw_t_total) mod 60;
    iw_tcs = floor((global.__iw_t_total - floor(global.__iw_t_total)) * 100);
    iw_tstr = string(iw_tm) + ":";
    if (iw_ts < 10) iw_tstr += "0";
    iw_tstr += string(iw_ts) + ".";
    if (iw_tcs < 10) iw_tstr += "0";
    iw_tstr += string(iw_tcs);
    iw_rm_m = floor(global.__iw_t_room / 60);
    iw_rm_s = floor(global.__iw_t_room) mod 60;
    iw_rm_cs = floor((global.__iw_t_room - floor(global.__iw_t_room)) * 100);
    iw_rm_str = string(iw_rm_m) + ":";
    if (iw_rm_s < 10) iw_rm_str += "0";
    iw_rm_str += string(iw_rm_s) + ".";
    if (iw_rm_cs < 10) iw_rm_str += "0";
    iw_rm_str += string(iw_rm_cs);
    iw_sp_n = min(3, global.__iw_t_cnt);
    iw_tx = max(iw_vx, iw_vx + iw_vw - 160);
    {timer_cover}
    {f"draw_set_color(c_black); draw_set_alpha(0.25{fade}); draw_rectangle(iw_tx, iw_vy, iw_tx + 148, {timer_bottom}, false);" if pro else ""}
    draw_set_color(c_black); draw_set_alpha(0.85{fade});
    draw_text(iw_tx + 7, iw_vy + 4, iw_tstr);
    draw_text(iw_tx + 7, iw_vy + 4 + iw_lh, "RM " + iw_rm_str);
    draw_set_color(c_lime); draw_set_alpha(0.92{fade});
    draw_text(iw_tx + 6, iw_vy + 3, iw_tstr);
    draw_set_color(c_white); draw_set_alpha(0.88{fade});
    draw_text(iw_tx + 6, iw_vy + 3 + iw_lh, "RM " + iw_rm_str);
    iw_sp_start = max(0, global.__iw_t_cnt - 3);
    iw_i = 0;
    while (iw_i < iw_sp_n) {{
        draw_set_color(c_black); draw_set_alpha(0.80{fade});
        draw_text(iw_tx + 7, iw_vy + 4 + (2 + iw_i) * iw_lh, global.__iw_sp[(iw_sp_start + iw_i) mod 5]);
        draw_set_color(c_silver); draw_set_alpha(0.82{fade});
        draw_text(iw_tx + 6, iw_vy + 3 + (2 + iw_i) * iw_lh, global.__iw_sp[(iw_sp_start + iw_i) mod 5]);
        iw_i += 1;
    }}
}}
// Always-on dancing smiling apple anti-cheat watermark (bottom-right corner)
iw_bob = abs(sin(global.__iw_wm_t * 0.13)) * 4;
iw_sway = sin(global.__iw_wm_t * 0.065) * 3;
iw_wink = ((global.__iw_wm_t mod 95) > 86);
iw_wx = iw_vx + iw_vw - 26 + iw_sway;
iw_wy = iw_vy + iw_vh - 24 - iw_bob;
{apple_cover}
draw_set_alpha(0.32{fade}); draw_set_color(c_black);
draw_ellipse(iw_wx - 9, iw_vy + iw_vh - 14, iw_wx + 9, iw_vy + iw_vh - 10, false);
draw_set_alpha(0.95{fade});
draw_set_color(c_maroon); draw_circle(iw_wx, iw_wy, 11, false);
draw_set_color(c_red); draw_circle(iw_wx, iw_wy, 9.5, false);
draw_set_color(c_white); draw_circle(iw_wx - 4, iw_wy - 4, 2, false);
draw_set_color(c_olive); draw_line(iw_wx, iw_wy - 9, iw_wx + iw_sway * 0.6, iw_wy - 15);
draw_set_color(c_lime); draw_ellipse(iw_wx + 1, iw_wy - 15, iw_wx + 8, iw_wy - 11, false);
draw_set_color(c_black);
draw_circle(iw_wx - 3.5, iw_wy - 1, 1.4, false);
if (iw_wink) {{
    draw_line(iw_wx + 2, iw_wy - 1, iw_wx + 5, iw_wy - 1);
}} else {{
    draw_circle(iw_wx + 3.5, iw_wy - 1, 1.4, false);
}}
draw_line(iw_wx - 4, iw_wy + 2, iw_wx - 2, iw_wy + 4);
draw_line(iw_wx - 2, iw_wy + 4, iw_wx + 2, iw_wy + 4);
draw_line(iw_wx + 2, iw_wy + 4, iw_wx + 4, iw_wy + 2);
draw_set_color(iw_color);
draw_set_alpha(iw_alpha);
"""


    if not pro:
        import re as _re
        code = _re.sub(r"\biw_alpha\s*=\s*draw_get_alpha\s*\(\s*\)\s*;", "", code)
        code = _re.sub(r"\bdraw_set_alpha\s*\([^)]*\)\s*;", "", code)
        code = code.replace("var iw_color, iw_alpha,", "var iw_color,")
    if gms:
        alignment = """
iw_halign = draw_get_halign(); iw_valign = draw_get_valign();
""" if alignment_getters else init_globals({"halign": 0, "valign": 0}) + """
iw_halign = global.__iw_halign; iw_valign = global.__iw_valign;
"""
        code = code.replace("iw_color = draw_get_color();", f"""
var iw_halign, iw_valign;
{alignment}
draw_set_halign(0); draw_set_valign(0);
iw_color = draw_get_color();""")
        code += "draw_set_halign(iw_halign); draw_set_valign(iw_valign);\n"
    if not gms:
        # GM8 draw_text interprets an unescaped hash as a line break.
        code = code.replace('"/5]  #"', '"/5]  No."')
        code = code.replace('"#" + string(iw_slot)', '"No." + string(iw_slot)')
        code = code.replace('iw_label = global.__iw_slot_label[iw_i];',
                            'iw_label = string_replace_all(string(global.__iw_slot_label[iw_i]), "#", chr(92) + "#");')
    hit_draw = hit_counter_draw(gui, camera, pro, player_index) if hit_counter else ""
    return (init_state(config) if initialize else "") + "\n" + code + hit_draw


def gm8_draw(config, player_index=None, pro=True):
    return init_state(config) + world_draw(player_index, pro=pro) + overlay(
        config, initialize=False, pro=pro, player_index=player_index, hit_counter=False)
