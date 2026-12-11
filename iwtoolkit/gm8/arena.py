"""Recognize GM8 room-placed, alarm-driven actors and their passive projectiles."""

from collections import Counter
from dataclasses import dataclass
import re


_MOTION = (
    "x", "y", "direction", "speed", "gravity", "gravity_direction", "friction",
    "sprite_index", "mask_index", "visible", "solid", "depth",
    "image_angle", "image_xscale", "image_yscale", "image_alpha", "image_blend",
    "image_speed", "image_index",
)
_ALARMS = tuple(f"alarm[{i}]" for i in range(12))
_HEALTH = {"hp", "nowhp", "currenthp", "hitpoints"}
_LOCALS = _HEALTH | {"maxhp", "maxhealth", "phase", "stage", "nodamage", "invincible", "frozen"}
_TOKEN = r"[a-zA-Z_]\w*|\d+"
_SPAWN = re.compile(rf"(?:(?<![.\w])([a-zA-Z_]\w*)\s*=\s*)?"
                    rf"\binstance_create\s*\([^;\r\n]*,\s*({_TOKEN})\s*\)", re.ASCII)
_COMMENT = re.compile(r"/\*.*?\*/|//[^\r\n]*", re.S)
_FIELD = re.compile(r"(?<![.\w])([a-zA-Z_]\w*)\s*(?=[+\-*/]?=[^=]|\+\+|--)", re.ASCII)
_HIT = re.compile(r"(?<![.\w])([a-zA-Z_]\w*)\s*(?:-=|--|=\s*\1\s*-)", re.ASCII)
_NUMBER = r"[-+]?\d+(?:\.\d+)?"
_PASSIVE_CREATE = re.compile(
    r"\s*(?:(?:" + "|".join((*_MOTION, "hspeed", "vspeed", "visible"))
    + rf"|alarm\s*\[\s*\d+\s*\])\s*=\s*{_NUMBER}(?:\s*[/+*-]\s*{_NUMBER})?\s*;?\s*)*"
)
_MAX_VALUES = 8192
_ARENA_FORMAT = 87101


@dataclass(frozen=True)
class Successor:
    object_index: int
    anchors: tuple[tuple[int, int], ...]
    moving: tuple[int, ...]
    blocked: tuple[int, ...]
    rewards: tuple[tuple[int, str], ...]


@dataclass(frozen=True)
class Cutscene:
    animation: int
    timer: int
    player: int

    @property
    def actors(self):
        return (self.animation, self.timer)


@dataclass(frozen=True)
class Arena:
    room: int
    actor: int
    object_index: int
    health: str
    fields: tuple[str, ...]
    projectiles: tuple[int, ...]
    link: str
    link_type: int
    successor: Successor | None = None
    cutscene: Cutscene | None = None


def find_arenas(project, excluded=()):
    objects = {obj.index: obj for obj in project.objects}
    names = {obj.name.casefold(): obj.index for obj in project.objects}
    valid_objects = {obj.index for obj in project.objects if not obj.persistent}
    excluded = set(excluded)
    events = {obj.index: [(event.kind, event.subtype, action.function,
                           _COMMENT.sub("", action.code), action.arguments)
                          for event in obj.events for action in event.actions]
              for obj in project.objects}
    placed = {inst.object_index for room in project.rooms for inst in room.instances}

    def target(token):
        return int(token) if token.isdecimal() else names.get(token.casefold(), -1)

    def spawns(index, kinds=None):
        for kind, _, action, code, args in events[index]:
            if kinds is not None and kind not in kinds:
                continue
            if action in ("action_create_object", "action_create_object_motion") and args:
                yield "", target(args[0])
            yield from ((link or "", target(name)) for link, name in _SPAWN.findall(code))

    def passive(index):
        # Only Create runs during reconstruction. Walk inherited Create events too.
        while index in objects:
            obj = objects[index]
            create = [(action, code) for kind, _, action, code, _ in events[index] if kind == 0]
            if create:
                return all(not action and _PASSIVE_CREATE.fullmatch(code) for action, code in create)
            index = obj.parent_index
        return True

    def destroy_is_empty(index):
        while index in objects:
            destroy = [event for event in objects[index].events if event.kind == 1]
            if destroy:
                return all(not action.function and not _COMMENT.sub("", action.code).strip()
                           for event in destroy for action in event.actions)
            index = objects[index].parent_index
        return True

    def register_successor(inst, room, projectiles, link_type):
        destroy = [a for event in objects[inst.object_index].events if event.kind == 1 for a in event.actions]
        if any(a.function not in {"action_create_object", "action_move"} for a in destroy):
            return None
        creations = [a for a in destroy if a.function == "action_create_object"]
        if len(creations) != 1 or creations[0].details.get("applies_to") != -1:
            return None
        successor = target(creations[0].arguments[0])
        if successor not in valid_objects or successor in placed:
            return None
        create = [(action, code) for kind, _, action, code, _ in events[successor] if kind == 0]
        alarms = "\n".join(code for kind, _, _, code, _ in events[successor] if kind == 2)
        if not re.search(r"\balarm\s*\[\s*\d+\s*\]\s*=", alarms) or not all(
            (not action and _PASSIVE_CREATE.fullmatch(code))
            or action in {"action_sound", "action_end_sound"} for action, code in create
        ):
            return None
        anchors = []
        for action in destroy:
            if action.function == "action_move":
                obj = action.details.get("applies_to")
                matches = [instance.id for instance in room.instances if instance.object_index == obj]
                if len(matches) != 1 or obj == inst.object_index:
                    return None
                anchors.append((obj, matches[0]))
        if link_type >= 0 and (not passive(link_type) or not destroy_is_empty(link_type)):
            return None

        moving = set(projectiles)
        blocked = set()
        for owner in (inst.object_index, successor):
            pending = [obj for _, obj in spawns(owner, (2, 3))]
            while pending:
                obj = pending.pop()
                if obj not in objects or obj in blocked or obj in moving or obj in (successor, link_type):
                    continue
                if obj in valid_objects and obj not in placed and obj not in excluded and passive(obj):
                    moving.add(obj)
                else:
                    blocked.add(obj)
        pending = list(blocked)
        while pending:
            obj = pending.pop()
            for _, child in spawns(obj, (0, 1, 2, 3)):
                if child in objects and child not in blocked and child not in (successor, link_type):
                    blocked.add(child)
                    pending.append(child)
        moving.difference_update(blocked)
        # A dropped object from the clear path can be reinstated if Create and
        # Destroy are side-effect free. Its identifier must be a literal local.
        rewards = []
        for _, obj in set(spawns(inst.object_index, (4,))):
            if obj in moving or obj in placed or obj not in valid_objects or obj in excluded:
                continue
            if not (passive(obj) and destroy_is_empty(obj)):
                return None
            code = "\n".join(code for _, _, _, code, _ in events[obj])
            keys = set(re.findall(r"\b([a-zA-Z_]\w*(?:number|index))\s*=\s*\d+\b", code, re.I))
            if len(keys) != 1:
                return None
            rewards.append((obj, keys.pop()))
        if any(i.object_index in blocked for i in room.instances):
            return None
        return Successor(successor, tuple(dict.fromkeys(anchors)), tuple(sorted(moving)),
                         tuple(sorted(blocked)), tuple(sorted(rewards)))

    def register_cutscene(actor, successor):
        if successor is None:
            return None
        for _, animation in spawns(actor, (2,)):
            if animation not in successor.blocked or animation in placed:
                continue
            actions = events[animation]
            begin = [(action, code, args) for kind, _, action, code, args in actions if kind == 0]
            body = "\n".join(code for action, code, _ in begin if not action)
            freeze = re.search(r"(?i)\b([a-zA-Z_]\w*)\.frozen\s*=\s*true\s*;?", body)
            children = [target(args[0]) for action, _, args in begin
                        if action == "action_create_object" and args]
            if freeze is None or not _PASSIVE_CREATE.fullmatch(body[:freeze.start()] + body[freeze.end():]):
                continue
            if len(children) != 1 or any(action not in {"", "action_create_object", "action_sound"}
                                         for action, _, _ in begin):
                continue
            creates_child = [a for event in objects[animation].events if event.kind == 0 for a in event.actions
                             if a.function == "action_create_object"]
            if creates_child[0].details.get("applies_to") != -1:
                continue
            if not destroy_is_empty(animation) or not all(kind == 0 or (kind, subtype, action) == (
                    7, 7, "action_kill_object") for kind, subtype, action, _, _ in actions):
                continue
            child, player = children[0], target(freeze[1])
            if child not in successor.blocked or child in placed or player not in excluded or not passive(child):
                continue
            end = "\n".join(code for kind, _, _, code, _ in events[child] if kind == 1)
            if re.search(rf"(?i)\b{re.escape(freeze[1])}\.frozen\s*=\s*false\b", end):
                return Cutscene(animation, child, player)
        return None

    owners = {}
    for index in (placed & valid_objects) - excluded:
        entries = events[index]
        init = "\n".join(code for kind, _, _, code, _ in entries if kind == 0)
        damage = "\n".join(code for kind, _, _, code, _ in entries if kind == 4)
        if not re.search(r"\balarm\s*\[\s*\d+\s*\]", init) or not any(k == 2 for k, *_ in entries):
            continue
        initialized = {field.casefold() for field in _FIELD.findall(init)}
        hit_fields = {field.casefold() for field in _HIT.findall(damage)}
        health_fields = _HEALTH & initialized & hit_fields
        if not health_fields:
            continue
        all_code = "\n".join(code for _, _, _, code, _ in entries)
        fields = tuple(dict.fromkeys(field for field in _FIELD.findall(all_code)
                                     if field.casefold() in _LOCALS))
        spawned = list(dict.fromkeys(spawns(index)))
        links = [(link, obj) for link, obj in spawned if obj in valid_objects and link
                 and re.search(rf"\b{re.escape(link)}\.image_xscale\s*=", all_code)]
        if len(links) > 1:
            continue
        link, link_type = links[0] if links else ("", -1)
        wave = [obj for _, obj in spawns(index, (2, 3))]
        projectiles = set()
        while wave:
            obj = wave.pop()
            if obj in projectiles or obj in excluded or obj == link_type or obj in placed:
                continue
            if obj in valid_objects and passive(obj):
                projectiles.add(obj)
                wave.extend(child for _, child in spawns(obj))
        health = next(field for field in fields if field.casefold() in health_fields)
        owners[index] = (health, fields, tuple(sorted(projectiles)), link, link_type)

    arenas = []
    for room in project.rooms:
        if room.persistent:
            continue
        candidates = [inst for inst in room.instances if inst.object_index in owners]
        if len(candidates) == 1:
            inst = candidates[0]
            fields = owners[inst.object_index]
            successor = register_successor(inst, room, fields[2], fields[4])
            cutscene = register_cutscene(inst.object_index, successor)
            arenas.append(Arena(room.index, inst.id, inst.object_index, *fields, successor, cutscene))
    return arenas


def arena_slot_code(arenas, identity, *, room_scene=None, value_limit=_MAX_VALUES, studio=False,
                    scene_timeline=None):
    if not arenas and room_scene is None:
        return {}
    captures = []
    checks = []
    restores = []
    for arena in arenas:
        captures.append(_capture(arena))
        check, restore = _load(arena, identity)
        checks.append(check)
        restores.append(restore)
        if arena.successor:
            captures.append(_capture_successor(arena))
            check, restore = _load_successor(arena, identity)
            checks.append(check)
            restores.append(restore)
    if room_scene is not None:
        capture, check, restore = room_scene
        captures.append(capture)
        checks.append(check)
        restores.append(restore)
    value = "iw_arena_data[iw_arena_i]"
    write_value = (f"file_text_write_string(iw_f, string_format({value}, 0, 12));"
                   if studio else f"file_text_write_real(iw_f, {value});")
    variables = """var iw_arena_n, iw_arena_data, iw_arena_bad, iw_arena_room, iw_arena_valid;
var iw_arena_i, iw_arena_j, iw_arena_new, iw_arena_link, iw_arena_v, iw_arena_has, iw_arena_phase, iw_arena_width;"""
    rebuild = """
            iw_arena_phase = global.__iw_save_arena[0];
            iw_arena_bad = 1;
""" + "\n".join(restores) + """
            if (!iw_arena_bad) global.__iw_save_arena_n = 0;
"""
    if studio:
        # Instances created during the Studio Step are skipped by that Step's
        # scheduler. Rebuild between frames so spawned timers run from frame 0.
        restore = "if (global.__iw_save_arena_n > 0) iw_pending = 1;"
        restore_frame = variables + """
        if (!global.__iw_lock_new && global.__iw_tl_lock == 1 && room == global.__iw_save_room &&
            global.__iw_save_arena_n > 0) {
""" + rebuild + "}"
    else:
        restore = "if (global.__iw_save_arena_n > 0) {" + rebuild + "if (iw_arena_bad) iw_pending = 1; }"
        restore_frame = ""
    timeline_reset = (f"if (iw_arena_data[0] == {scene_timeline}) global.__iw_save_tl = -1;"
                      if scene_timeline is not None else "")
    return {
        "vars": variables,
        "reset": "iw_arena_n = 0;",
        "read": f"""
                            if (!file_text_eof(iw_f)) {{
                                if (file_text_read_real(iw_f) == {_ARENA_FORMAT}) {{
                                    iw_arena_n = file_text_read_real(iw_f);
                                    if (iw_arena_n < 1 || iw_arena_n > {value_limit}) iw_arena_n = 0;
                                    file_text_readln(iw_f); iw_arena_i = 0;
                                    while (iw_arena_i < iw_arena_n && !file_text_eof(iw_f)) {{
                                        iw_arena_data[iw_arena_i] = file_text_read_real(iw_f);
                                        file_text_readln(iw_f); iw_arena_i += 1;
                                    }}
                                    if (iw_arena_i != iw_arena_n) iw_arena_n = 0;
                                }}
                            }}
""",
        "capture": "iw_arena_n = 0;\n" + "\n".join(captures),
        "write": f"""
                        if (iw_arena_n > 0) {{
                            file_text_write_real(iw_f, {_ARENA_FORMAT}); file_text_write_string(iw_f, " ");
                            file_text_write_real(iw_f, iw_arena_n); file_text_writeln(iw_f);
                            iw_arena_i = 0;
                            while (iw_arena_i < iw_arena_n) {{
                                {write_value} file_text_writeln(iw_f);
                                iw_arena_i += 1;
                            }}
                        }}
""",
        "queue": """
            global.__iw_save_arena_n = 0; iw_arena_room = 0; iw_arena_valid = 0;
""" + "\n".join(checks) + f"""
            if (iw_arena_room && iw_tl < 0 && iw_ctl < 0) global.__iw_sl_load_result = 6;
            if (iw_arena_valid) {{
                {timeline_reset}
                global.__iw_save_arena_n = iw_arena_n; iw_arena_i = 0;
                while (iw_arena_i < iw_arena_n) {{
                    global.__iw_save_arena[iw_arena_i] = iw_arena_data[iw_arena_i];
                    iw_arena_i += 1;
                }}
            }}
""",
        "has_state": " || global.__iw_save_arena_n > 0",
        "restore": restore,
        "restore_frame": restore_frame,
        "done": """if (global.__iw_save_arena_ok == 1) global.__iw_sl_load_result = 7;
                     if (global.__iw_save_arena_ok == 2) global.__iw_sl_load_result = 8;
                     if (global.__iw_save_arena_ok == 3) global.__iw_sl_load_result = 9;""",
        "clear": "global.__iw_save_arena_n = 0; global.__iw_save_arena_ok = 0;",
    }


def _scope(arena, body):
    return f"with ({arena.actor}) {{ if (object_index == {arena.object_index}) {{ {body} }} }}"


def _capture(arena):
    def add(value):
        return f"iw_arena_data[iw_arena_n] = {value}; iw_arena_n += 1;\n"

    data = add("id") + "".join(add(f"{field} + 0") for field in (*_MOTION, *_ALARMS))
    for field in arena.fields:
        data += f'''iw_arena_has = 0; iw_arena_v = 0;
        if (variable_local_exists("{field}")) {{
            iw_arena_v = variable_local_get("{field}");
            if (is_real(iw_arena_v)) iw_arena_has = 1; else iw_arena_v = 0;
        }}
        {add("iw_arena_has")}{add("iw_arena_v + 0")}'''
    if arena.link:
        data += _link(arena) + add("(iw_arena_link >= 0) + 0")
        data += f"""if (iw_arena_link >= 0) {{ with (iw_arena_link) {{ {add('image_xscale')} }} }}
                     else {{ {add('0')} }}"""
    actors = arena.cutscene.actors if arena.cutscene else ()
    for obj in (*arena.projectiles, *actors):
        data += f"""with ({obj}) {{
            if (object_index == {obj} && iw_arena_n > 0) {{
                if (iw_arena_n + {1 + len(_MOTION) + len(_ALARMS)} > {_MAX_VALUES}) iw_arena_n = 0;
                else {{ {add('object_index')}{''.join(add(field + ' + 0') for field in (*_MOTION, *_ALARMS))} }}
            }}
        }}"""
    health = f'variable_local_get("{arena.health}")'
    body = f'if (variable_local_exists("{arena.health}")) {{ if (is_real({health})) {{ {data} }} }}'
    blocked = _blocked(arena.successor, actors) if arena.successor else ""
    capture = _scope(arena, body)
    if arena.cutscene:
        cutscene = arena.cutscene
        blocked += (f" && instance_number({cutscene.timer}) <= 1"
                    f" && instance_number({cutscene.animation}) <= instance_number({cutscene.timer})")
        capture = f"""
        iw_arena_has = 1;
        if (instance_exists({cutscene.timer})) {{
            iw_arena_has = 0;
            with ({cutscene.player}) if (frozen) iw_arena_has = 1;
        }}
        if (iw_arena_has) {{ {capture} }}"""
    return f"""if (room == {arena.room} && global.__iw_sl_state{blocked}) {{
        {capture}
        if (iw_arena_n > 0 && iw_arena_n < {_MAX_VALUES}) {{ {add('random_get_seed()')} }}
    }}"""


def _link(arena):
    return f"""
        iw_arena_link = -1;
        if (variable_local_exists("{arena.link}")) {{
            iw_arena_v = variable_local_get("{arena.link}");
            if (is_real(iw_arena_v)) {{
                if (iw_arena_v >= 100000 && instance_exists(iw_arena_v)) {{
                    with (iw_arena_v) {{ if (object_index == {arena.link_type}) iw_arena_link = id; }}
                }}
            }}
        }}
"""


def _load(arena, identity):
    motion = (*_MOTION, *_ALARMS)
    stride = len(motion) + 1
    base = 1 + len(motion) + 2 * len(arena.fields)
    size = base + 2 * bool(arena.link)
    valid_proj = " || ".join(f"iw_arena_v == {obj}" for obj in arena.projectiles) or "false"
    cutscene = arena.cutscene
    scan_cutscene = ""
    check_cutscene = ""
    if cutscene:
        scan_cutscene = f"""
                    if (iw_arena_v == {cutscene.animation} && iw_arena_has == 0) {{
                        iw_arena_has = 1; iw_arena_valid = 1;
                    }} else if (iw_arena_v == {cutscene.timer} && iw_arena_has < 2) {{
                        iw_arena_has += 2; iw_arena_valid = 1;
                    }}"""
        check_cutscene = "if (iw_arena_has == 1) iw_arena_valid = 0;"
    check = f"""
    if (iw_room == {arena.room}) {{
        iw_arena_room = 1;
        if (iw_arena_n >= {size} && (iw_arena_n - {size}) mod {stride} <= 1) {{
            if (iw_arena_data[0] == {arena.actor} && iw_slot_identity == {identity}) {{
                iw_arena_valid = 1; iw_arena_i = {size}; iw_arena_has = 0;
                while (iw_arena_valid && iw_arena_i + {stride} <= iw_arena_n) {{
                    iw_arena_v = iw_arena_data[iw_arena_i];
                    iw_arena_valid = ({valid_proj});
                    {scan_cutscene}
                    iw_arena_i += {stride};
                }}
                {check_cutscene}
            }}
        }}
    }}
"""
    array = "global.__iw_save_arena"
    assign = "\n".join(f"{field} = {array}[{i}];" for i, field in enumerate(motion, 1))
    for i, field in enumerate(arena.fields):
        offset = 1 + len(motion) + 2 * i
        assign += f'if ({array}[{offset}]) variable_local_set("{field}", {array}[{offset + 1}]);\n'
    readiness = "iw_arena_bad = 0;"
    if arena.link:
        readiness += _link(arena) + f"if ({array}[{base}] && iw_arena_link < 0) iw_arena_bad = 1;"
        assign += f"if ({array}[{base}]) with (iw_arena_link) image_xscale = {array}[{base + 1}];"
    actors = cutscene.actors if cutscene else ()
    for obj in (*arena.projectiles, *actors):
        readiness += f"if (instance_exists({obj})) iw_arena_bad = 1;"
    spawn = ""
    if arena.projectiles or actors:
        move = "\n".join(f"{field} = {array}[iw_arena_j + {i}];" for i, field in enumerate(motion, 1))
        reuse = ""
        if cutscene:
            # Create on the animation already makes the timer and freezes the player.
            reuse = f"""
            if (iw_arena_v == {cutscene.timer}) {{
                if (instance_exists({cutscene.timer})) iw_arena_new = instance_find({cutscene.timer}, 0);
                with ({cutscene.player}) frozen = true;
            }}"""
        spawn = f"""
        iw_arena_j = {size};
        while (iw_arena_j + {stride} <= global.__iw_save_arena_n) {{
            iw_arena_v = {array}[iw_arena_j]; iw_arena_new = -1;
            {reuse}
            if (iw_arena_new < 0) iw_arena_new = instance_create({array}[iw_arena_j + 1],
                                          {array}[iw_arena_j + 2], iw_arena_v);
            with (iw_arena_new) {{ {move} }}
            iw_arena_j += {stride};
        }}
"""
    restore = f"""
    if (room == {arena.room} && iw_arena_phase == {arena.actor}) {{
        {_scope(arena, f'{readiness} if (!iw_arena_bad) {{ {assign} }}')}
        if (!iw_arena_bad) {{
            {spawn}
            if (global.__iw_fresh_trial) randomize();
            else if ((global.__iw_save_arena_n - {size}) mod {stride} == 1)
                random_set_seed({array}[global.__iw_save_arena_n - 1]);
            global.__iw_save_arena_ok = 1;
        }}
    }}
"""
    return check, restore


def _blocked(phase, ignoring=()):
    return "".join(f" && !instance_exists({obj})" for obj in phase.blocked if obj not in ignoring)


def _add(value):
    return f"iw_arena_data[iw_arena_n] = {value}; iw_arena_n += 1;\n"


def _phase_fields(offset):
    return "".join(f"{field} = global.__iw_save_arena[{offset} + {i}];\n"
                   for i, field in enumerate((*_MOTION, *_ALARMS)))


def _capture_successor(arena):
    phase = arena.successor
    fields = (*_MOTION, *_ALARMS)
    width = len(fields) + 2
    record = "".join(_add(field + " + 0") for field in fields)
    fixed = f"with ({phase.object_index}) {{ {record} }}"
    for _, instance in phase.anchors:
        fixed += f"with ({instance}) {{ {record} }}"
    types = [*phase.moving, *(obj for obj, _ in phase.rewards)]
    if arena.link_type >= 0:
        types.append(arena.link_type)
    matches = " || ".join(f"object_index == {obj}" for obj in types) or "false"
    reward_values = "".join(
        f'if (object_index == {obj}) {{ if (variable_local_exists("{key}")) iw_arena_v = variable_local_get("{key}"); }}'
        for obj, key in phase.rewards
    )
    extras = f"""
        with (all) {{
            if (({matches}) && iw_arena_n > 0) {{
                if (iw_arena_n + {width} > {_MAX_VALUES}) iw_arena_n = 0;
                else {{
                    {_add('object_index')}{record}
                    iw_arena_v = -1; {reward_values}{_add('iw_arena_v + 0')}
                }}
            }}
        }}
"""
    anchors_alive = "".join(f" && instance_exists({instance})" for _, instance in phase.anchors)
    return f"""
    if (room == {arena.room} && global.__iw_sl_state && !instance_exists({arena.actor}) &&
        instance_number({phase.object_index}) == 1{anchors_alive}{_blocked(phase)}) {{
        {_add(-arena.actor)}{_add("random_get_seed()")}{fixed}{extras}
    }}
"""


def _load_successor(arena, identity):
    phase = arena.successor
    fields = (*_MOTION, *_ALARMS)
    size = 2 + len(fields) * (1 + len(phase.anchors))
    stride = len(fields) + 2
    movable = (*phase.moving, *(obj for obj, _ in phase.rewards))
    types = (*movable, *((arena.link_type,) if arena.link_type >= 0 else ()))
    valid = " || ".join(f"iw_arena_v == {obj}" for obj in types) or "false"
    check = f"""
    if (iw_room == {arena.room} && iw_slot_identity == {identity} && iw_arena_n >= {size}) {{
        if (iw_arena_data[0] == {-arena.actor} && (iw_arena_n - {size}) mod {stride} == 0) {{
            iw_arena_i = {size}; iw_arena_valid = 1; iw_arena_has = 0;
            while (iw_arena_valid && iw_arena_i < iw_arena_n) {{
                iw_arena_v = iw_arena_data[iw_arena_i];
                iw_arena_valid = ({valid});
                if (iw_arena_v == {arena.link_type}) iw_arena_has += 1;
                if (iw_arena_has > 1) iw_arena_valid = 0;
                iw_arena_i += {stride};
            }}
        }}
    }}
"""
    array = "global.__iw_save_arena"
    ready = "".join(f" && instance_exists({inst})" for _, inst in phase.anchors)
    empty = "".join(f" && !instance_exists({obj})" for obj in movable)
    fixed = f"with ({phase.object_index}) {{ {_phase_fields(2)} }}"
    for index, (_, inst) in enumerate(phase.anchors, 1):
        fixed += f"with ({inst}) {{ {_phase_fields(2 + len(fields) * index)} }}"
    rewards = "".join(
        f'if (object_index == {obj} && {array}[iw_arena_j + {stride - 1}] >= 0)'
        f' variable_local_set("{key}", {array}[iw_arena_j + {stride - 1}]);\n'
        for obj, key in phase.rewards
    )
    remove_bar = f"with ({arena.link_type}) instance_destroy();" if arena.link_type >= 0 else ""
    return check, f"""
    if (room == {arena.room} && iw_arena_phase == {-arena.actor}{ready}{empty}{_blocked(phase)}) {{
        if (instance_number({phase.object_index}) == 0) {{
            {_scope(arena, "instance_destroy();")}
        }}
        if (instance_number({phase.object_index}) == 1) {{
            {fixed}
            {remove_bar}
            iw_arena_j = {size};
            while (iw_arena_j < global.__iw_save_arena_n) {{
                iw_arena_new = instance_create({array}[iw_arena_j + 1],
                                              {array}[iw_arena_j + 2], {array}[iw_arena_j]);
                with (iw_arena_new) {{
                    {_phase_fields("iw_arena_j + 1")}
                    {rewards}
                }}
                iw_arena_j += {stride};
            }}
            if (global.__iw_fresh_trial) randomize(); else random_set_seed({array}[1]);
            iw_arena_bad = 0; global.__iw_save_arena_ok = 2;
        }}
    }}
"""
