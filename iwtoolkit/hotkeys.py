"""Practice shortcuts use a GameMaker virtual key and an optional Shift bit."""

SHIFT = 0x100
DEFAULT_KEYS = dict(
    save=118, load=119, reroll=SHIFT | 119, slot_menu=122,
    god=112, shield=SHIFT | 112, jump=45, rapid=35, reveal=114, teleport=SHIFT | 114,
    reset_hits=121, hits=SHIFT | 121, hud=120, timer=123, reset_timer=SHIFT | 123,
    slower=116, faster=117, normal_speed=SHIFT | 116, normal_speed_alt=SHIFT | 117,
    previous_room=33, next_room=34, home=36, rewind=219, forward=221,
)
SNAPSHOT_KEYS = ("save", "load", "reroll")
KEY_NAMES = {
    **{k: chr(k) for k in (*range(48, 58), *range(65, 91))},
    **{111 + i: f"F{i}" for i in range(1, 13) if i not in (2, 4)},
    13: "Enter", 32: "Space", 33: "PgUp", 34: "PgDn", 35: "End", 36: "Home",
    37: "Left", 38: "Up", 39: "Right", 40: "Down", 45: "Insert", 46: "Del",
    219: "[", 221: "]",
}
_GML_KEYS = {**{k: f"vk_f{k - 111}" for k in range(112, 124)},
             33: "vk_pageup", 34: "vk_pagedown", 36: "vk_home", 45: "vk_insert"}


def key_name(code: int) -> str:
    if not code:
        return "-"
    return ("Shift+" if code & SHIFT else "") + KEY_NAMES[code & 255]


def valid_key(code):
    return type(code) is int and (code == 0 or (0 < code < 512 and code & 255 in KEY_NAMES))


def reserved_bindings(inputs, minimal=False):
    actions = SNAPSHOT_KEYS if minimal else DEFAULT_KEYS
    return frozenset(code for name in actions if (code := inputs.hotkey(name)))


def native_allowed(key, bindings):
    """When a shortcut owns this key, return the condition for passing it to the game."""
    if not 0 < key <= 255:
        return None
    if key in bindings:
        return "keyboard_check(vk_control)"
    if (key | SHIFT) in bindings:
        return "(keyboard_check(vk_control) || !keyboard_check(vk_shift))"
    return None


def shift_keys(inputs):
    return frozenset(code & 255 for code in reserved_bindings(inputs) if code & SHIFT)


def pressed(inputs, name):
    """Keep ordinary shortcuts usable mid-jump unless Shift selects another command."""
    code = inputs.hotkey(name)
    if not code:
        return "false"
    key = code & 255
    checks = [f"keyboard_check_pressed({_GML_KEYS.get(key, key)})", "!keyboard_check(vk_control)"]
    if code & SHIFT:
        checks.append("keyboard_check(vk_shift)")
    elif key in shift_keys(inputs):
        checks.append("!keyboard_check(vk_shift)")
    return "(" + " && ".join(checks) + ")"


def shift_held(inputs):
    keys = sorted(shift_keys(inputs))
    held = " || ".join(f"keyboard_check({_GML_KEYS.get(key, key)})" for key in keys)
    return f"(keyboard_check(vk_shift) && !keyboard_check(vk_control) && ({held}))" if held else "false"
