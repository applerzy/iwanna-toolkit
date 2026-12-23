"""Rank I Wanna player/controllers and annotate gameplay objects."""

from dataclasses import dataclass, field
import re


PLAYER = {"player", "objplayer", "oplayer", "kid", "objkid", "thekid", "objthekid"}
ALT_PLAYER = re.compile(r"^(?:obj|o)?(?:[a-z0-9]{0,12})?(?:player|kid)(?:2p|iwana|\d*)$")
ALT_PLAYER_EXCLUDED = (
    "start", "spawn", "killer", "death", "dead", "blood", "bullet", "bow",
    "mask", "warp", "save", "trigger", "cutscene", "iframe", "entrance",
    "sound", "sfx", "jump", "fall", "face", "head", "corpse", "gib",
    "ghost", "clone", "shadow", "dummy", "effect", "particle", "sprite",
    "camera", "follow", "icon", "cursor", "menu", "title", "preview",
    "boss", "enemy", "evil", "dark", "fake", "last", "las", "final",
    "mirror", "rival", "dopple",
)
WORLD = {"world", "objworld", "controller", "objcontroller", "gamecontroller", "objgamecontroller"}
DEATH = re.compile(
    r"(?:scr|script)?(?:kill(?:the)?(?:player|kid)\w*|(?:player|kid)(?:kill|die|death)\w*|die|death|gameover)\d*"
)
DEATH_VARIANT = re.compile(
    r"[a-z0-9]{0,12}?(?:kill(?:the)?(?:player|kid|clone|rocket|jet\w*)\w*|"
    r"(?:player|kid)(?:kill|die|death)\w*|(?:damage|hurt)(?:player|kid)\w*|"
    r"(?:player|kid)(?:damage|hurt)\w*|killscr\w*)"
)
DEATH_EXCLUDED = (
    "save", "load", "deathtime", "count", "draw", "text", "sound", "music", "bgm", "damy", "dummy",
    "cutscene", "number", "menu", "warp", "room", "eff", "effect", "anim",
)
DAMAGE_EFFECT = re.compile(
    r"\b(?P<health>[a-z0-9_]*(?:hp|health|heart)[a-z0-9_]*)\b\s*"
    r"(?:--|-\s*=|\+=\s*\(?\s*-|=\s*\(?\s*(?:\w+\.)?(?P=health)\s*-(?!=))"
)
DEATH_BODY = re.compile(r"\b(?:instance_destroy\s*\(|\w*(?:game_?over|blood|death)\w*\b)")
ROOM_ACTIONS = {"action_another_room", "action_next_room", "action_previous_room"}
ROOM_TRANSITION = re.compile(r"\b(?:room_goto(?:_next|_previous)?|action_(?:another|next|previous)_room)\s*\(", re.I)
RELOAD_SCRIPT = re.compile(r"(?:scr|script)?(?:loadgame|gameload|loadsave|loadsavedgame)\d*")
SCRIPT_BUTTON_CHECK = r"(?:scrButtonCheck|scr_?bcheck)"
INPUT_BUTTON = rf"(?:keyboard_check|(?:gml_script_)?(?:{SCRIPT_BUTTON_CHECK}|input_check))"
INPUT_ARRAY = {"": "key_hold", "pressed": "key_pressed", "released": "key_released"}
INPUT_KEY = r"""(?:(?:[a-zA-Z_]\w*\s*\.\s*)?[a-zA-Z_]\w*|\d+|ord\s*\(\s*["'][a-zA-Z0-9]["']\s*\))"""


def input_button(mode, key=INPUT_KEY):
    suffix = rf"_?{mode}" if mode else ""
    return (rf"\b(?:(?={INPUT_BUTTON}{suffix}\s*\()|(?={INPUT_ARRAY[mode]}\s*\[))"
            rf"(\w+)\s*[(\[]\s*({key})\s*[)\]]")


RELOAD_KEYBOARD_GATE = re.compile(
    rf"\b(?:keyboard_\w*|action_if_key\w*|{INPUT_BUTTON}(?:_?(?:pressed|released))?|key_(?:hold|pressed|released))\b",
    re.I,
)
SCRIPT_CALL = re.compile(r"\b([a-zA-Z_]\w*)\s*\(")
SCRIPT_EXECUTE = re.compile(r"\bscript_execute\s*\(\s*([a-zA-Z_]\w*|\d+)\s*[,)]", re.I)
SHOOT_NAME = re.compile(r"(?:scr|script)?(?:player|kid)?(?:shoot|shot)\d*")
SHOOT_ARGUMENT = re.compile(r"\bargument(?:\d*|_count)\b", re.I)
_SHOOT_LITERAL = r"(?:true|false|[+-]?(?:\d+(?:\.\d*)?|\.\d+))"
SHOOT_CALL = re.compile(
    rf"\b(?:script_execute\s*\(\s*(?P<target>[a-zA-Z_]\w*|\d+)(?P<forwarded>(?:\s*,\s*{_SHOOT_LITERAL})*)"
    rf"|(?P<name>[a-zA-Z_]\w*)\s*\(\s*(?P<direct>(?:{_SHOOT_LITERAL}(?:\s*,\s*{_SHOOT_LITERAL})*)?))\s*\)",
    re.I,
)
_SHOOT_INDEX = r"\[\s*(?:\d+|(?:global\s*\.\s*)?[a-zA-Z_]\w*)\s*\]"
_SHOOT_KEY = rf"(?:[^()\[\]{{}};\r\n]|\([^()\[\]{{}};\r\n]*\)|{_SHOOT_INDEX}){{1,80}}"
SHOOT_PRESS = re.compile(input_button("pressed", _SHOOT_KEY), re.I)
SHOOT_KEYS = tuple(re.compile(input_button(mode, rf"{INPUT_KEY}(?:\s*{_SHOOT_INDEX})?") + r"\s*\)?\s*\{?\s*", re.I)
                   for mode in ("", "pressed")) + (
    re.compile(rf"\b(keyboard_check_direct)\s*\(\s*({_SHOOT_KEY})\)\s*\)?\s*\{{?\s*", re.I),
)
_SHOOT_BINDINGS = {"90", "global.button4", "global.shootbutton", "global.buttonshoot", "global.shotbutton",
                   "key_shoot", "key_shot", "key_fire"}
_GML_COMMENTS = re.compile(r"""//[^\r\n]*|/\*[\s\S]*?\*/|("(?:\\.|[^"\\])*"|'[^']*')""")
DEATH_EFFECT = re.compile(r"\b(?:blood\w*|game_?over|global\.death)\b", re.I)

# Restrict effect-only evidence to construction, and account for scoring and pickup code.
DEATH_ASSET = re.compile(r"[a-z0-9_]*(?:blood|game_?over|death)[a-z0-9_]*")
CREATION_TARGETS = {"instance_create": 2, "instance_create_depth": 3, "instance_create_layer": 3,
                    "instance_change": 0}
COLLISION_PROGRESS = re.compile(
    r"\b(?:\w*(?:score|points|bonus|rank|coin|pickup|collect|clear|complete|victory|reward|inventory)\w*)"
    r"\s*(?:\[[^\]]+\]\s*)?(?:[+\-*/]?=(?!=)|\+\+|--|\()"
)
COLLISION_TOKENS = re.compile(r"\w+|[^\s]")

MOVEMENT = re.compile(
    r"\b(?:[hv]speed|gravity|place_meeting|place_free|move_contact_solid|keyboard_check\w*|\w*(?:move|jump|shoot)\w*|input_check\w*|key_(?:pressed|released|hold)|h_input)\b",
    re.I,
)
COORDINATE_MOVE = re.compile(r"(?<![.\w])([xy])\s*(?:[+-]=|=(?!=))", re.I)
WORLD_SIGNALS = re.compile(
    r"\b(?:room_speed|game_restart|vk_f2|ord\s*\(\s*['\"]r['\"]\s*\)|room_caption|d3d_end|sound_stop_all)\b",
    re.I,
)
ENDURANCE_COUNTERS = ("step", "frame", "tick", "t", "time", "timer", "count", "cnt", "beat")
ENDURANCE_INC_RE = re.compile(
    r"(?<![.\w])(" + "|".join(ENDURANCE_COUNTERS) + r")\s*(?:\+=\s*1\b|=\s*\1\s*\+\s*1\b|\+\+)",
    re.I,
)
ENDURANCE_EXCLUDED = (
    "player", "kid", "cherry", "bullet", "apple", "spike", "needle", "block",
    "wall", "save", "warp", "menu", "option", "select", "title", "credit",
    "staff", "button", "cursor", "blood", "gib", "particle", "effect", "fade",
    "shake", "camera", "pause", "gameover", "bow", "mask", "platform", "trigger",
)
ENDURANCE_AUDIO_RE = re.compile(
    r"\b(?:sound_play|sound_loop|FMODSoundPlay|SS_PlaySound|caster_play|audio_play_sound|audio_sound_get_track_position)\b",
    re.I,
)
ENDURANCE_CONTEXT = (
    "boss", "avoid", "endur", "control", "ctrl", "miku", "phase", "pattern",
    "attack", "timeline", "music", "bgm", "song", "stage", "intro", "dance", "master",
)


@dataclass
class Matches:
    player_objects: list = field(default_factory=list)
    kill_scripts: list = field(default_factory=list)
    kill_events: list = field(default_factory=list)
    save_scripts: list = field(default_factory=list)
    shoot_scripts: list = field(default_factory=list)
    world_objects: list = field(default_factory=list)


def normal(name):
    return re.sub(r"[^a-z0-9]", "", name.casefold())


def event_code(event):
    return "\n".join("\n".join((a.function, a.code, *a.arguments)) for a in event.actions)


def action_script_call(action):
    if action.function.casefold() != "action_execute_script" or not action.arguments:
        return ""
    target, *args = action.arguments
    while args and not args[-1].strip():
        args.pop()
    return f"script_execute({target.strip()}{''.join(', ' + (arg.strip() or '0') for arg in args)});"


def shoot_key(value):
    key = re.sub(r"\s+", "", value).casefold()
    literal = re.fullmatch(r"""ord\((['"])([a-z0-9])\1\)""", key)
    if literal:
        key = str(ord(literal[2].upper()))
    return "shoot" if key in _SHOOT_BINDINGS else key


def shoot_code(code):
    return _GML_COMMENTS.sub(lambda match: match[1] or "\n" * match[0].count("\n") or " ", code)


def object_lineage(objects, obj):
    seen = set()
    while obj is not None and obj.index not in seen:
        seen.add(obj.index)
        yield obj
        obj = objects.get(obj.parent_index)


def inherited_events(objects, obj, kinds):
    events = {}
    for owner in object_lineage(objects, obj):
        for event in owner.events:
            key = event.kind, event.subtype
            if event.kind not in kinds or not events.get(key, True):
                continue
            yield owner, event
            events[key] = bool(re.search(r"\bevent_inherited\s*\(", shoot_code(event_code(event)), re.I))


def collision_player_roles(objects, players):
    owners, targets = {}, {}
    for player in players:
        for owner, event in inherited_events(objects, player, (4,)):
            owners.setdefault(id(event), set()).add(player.index)
        for ancestor in object_lineage(objects, player):
            targets.setdefault(ancestor.index, set()).add(player.index)
    return owners, targets


def reliable_player_steps(project, candidates, *, manual=False):
    objects = {obj.index: obj for obj in project.objects}
    steps = {}
    for obj in candidates:
        events = {}
        for _, event in inherited_events(objects, obj, (3,)):
            events.setdefault(event.subtype, []).append(event_code(event))
        for subtype in (0, 1, 2):
            if subtype in events:
                step = "\n".join(events[subtype])
                if manual or MOVEMENT.search(step):
                    steps[obj.index] = step
                    break
    return steps


def safe_world_host(project, matches):
    rooms = {room.index: room for room in project.rooms}
    first = next((rooms[index] for index in project.metadata.get("room_order", ()) if index in rooms), None)
    if first is None:
        return None
    placed = {inst.object_index for inst in first.instances}
    return next((obj for obj in matches.world_objects
                 if obj.persistent and obj.index in placed and obj not in matches.player_objects
                 and not re.search(r"particle|effect|blood|gib|fade|cursor", normal(obj.name))
                 and any((e.kind, e.subtype) in ((3, 0), (7, 4)) for e in obj.events)), None)


def _external_code(project):
    from itertools import chain

    return chain((script.code for script in project.scripts),
                 (event_code(event) for obj in project.objects for event in obj.events),
                 (room.creation_code for room in project.rooms),
                 (instance.creation_code for room in project.rooms for instance in room.instances),
                 (moment["code"] for timeline in project.metadata.get("timelines", ())
                  for moment in timeline.get("moments", ())))


def external_dlls(project):
    names = {match.group(1).replace("\\", "/").rsplit("/", 1)[-1]
             for code in _external_code(project)
             for match in re.finditer(r"""["']([^"'\r\n]+\.dll)["']""", shoot_code(code), re.I)}
    for extension in project.metadata.get("extensions", ()):
        for item in extension.get("files", ()):
            filename = item.get("name", "")
            if filename.casefold().endswith(".dll"):
                names.add(filename)
    return tuple(sorted(names, key=str.casefold))


_NATIVE_RUNNER_DLLS = frozenset((
    "extremephysics.dll", "ultimate3d.dll", "gmogre.dll", "gmphysics.dll", "gmbox2d.dll",
    "foxwriting.dll",
))
_OPENGMK_GM82_DLLS = frozenset((
    "gm82core.dll", "gm82snd.dll", "gm82net.dll", "gm82buf.dll", "gm82dx8.dll", "gm82dx9.dll",
    "gm82live.dll", "gm82joy.dll", "gm82drag.dll", "inst_meta.dll",
))
_CUSTOM_PIXEL_SHADER = re.compile(r"\b(?:shader_pixel_create_\w*|shader_draw_shadertoy)\s*\(", re.I)
_CUSTOM_PIXEL_EXPORT = re.compile(
    r"""\bexternal_define\s*\(\s*[^,]+,\s*["'](?:shader_pixel_create_\w*|shader_draw_shadertoy)["']""", re.I)


def native_runner_dlls(dlls, *, project=None):
    native = []
    dx9 = None
    for name in dlls:
        basename = name.replace("\\", "/").rsplit("/", 1)[-1].casefold()
        if (basename in _NATIVE_RUNNER_DLLS
                or (basename.startswith("d3d") and basename != "d3dx9_43.dll")
                or (basename.startswith("gm82") and basename not in _OPENGMK_GM82_DLLS)):
            native.append(name)
        elif basename == "gm82dx9.dll" and dx9 is None:
            dx9 = name

    if dx9 is not None and project is not None and project.source.engine in ("gm80", "gm81"):
        for source in _external_code(project):
            code = shoot_code(source)
            if (_CUSTOM_PIXEL_SHADER.search(_GML_COMMENTS.sub(" ", code))
                    or _CUSTOM_PIXEL_EXPORT.search(code)):
                native.append(dx9)
                break
    return tuple(sorted(native, key=str.casefold))


def timeline_room(project, timeline, preferred=None):
    """Find the nearest room that installs a timeline or creates its owner."""
    timeline_index = timeline.get("index")
    timeline_name = (timeline.get("name") or "").casefold()
    writes_timeline = re.compile(r"\btimeline_index\s*=(?!=)\s*([a-zA-Z_][\w]*|\d+)\b", re.I)
    spawn_call = re.compile(r"\b(instance_create(?:_depth|_layer)?|instance_change)\s*\(", re.I)
    spawn_argument = {"instance_change": 0, "instance_create": 2, "instance_create_depth": 3, "instance_create_layer": 3}
    indexes = {obj.index for obj in project.objects}
    names = {obj.name.casefold(): obj.index for obj in project.objects if obj.name}

    def refers(value):
        return (int(value) == timeline_index if value.isdecimal()
                else bool(timeline_name) and value.casefold() == timeline_name)

    def sets_timeline(code):
        return any(refers(match[1]) for match in writes_timeline.finditer(code))

    def object_index(value):
        return int(value) if value.isdecimal() else names.get(value.casefold(), -1)

    def spawn_targets(code):
        for match in spawn_call.finditer(code):
            argument = spawn_argument[match[1].casefold()]
            depth, start, quote = 0, match.end(), ""
            for token in re.finditer(r"\\.|['\"(),]", code[start:]):
                char = token[0]
                if quote:
                    if char == quote:
                        quote = ""
                elif char in ("'", '"'):
                    quote = char
                elif char == "(":
                    depth += 1
                elif char == ")" and depth:
                    depth -= 1
                elif not depth and char in (",", ")"):
                    end = match.end() + token.start()
                    if argument == 0:
                        yield object_index(code[start:end].strip())
                        break
                    if char == ")":
                        break
                    argument -= 1
                    start = end + 1

    rooms = []
    for room in project.rooms:
        code = [room.creation_code, *(inst.creation_code for inst in room.instances if inst.creation_code)]
        if any(map(sets_timeline, code)):
            if room.index == preferred:
                return room
            rooms.append(room)
    if rooms:
        return rooms[0]

    creators, owners = {}, set()
    for obj in project.objects:
        for event in obj.events:
            for action in event.actions:
                args = action.arguments
                if sets_timeline(action.code) or (action.function == "action_timeline_set"
                                                  and args and refers(args[0])):
                    owners.add(obj.index)
                targets = set(spawn_targets(action.code))
                if action.function in ("action_create_object", "action_create_object_motion", "action_change_object") and args:
                    targets.add(object_index(args[0]))
                for target in targets & indexes:
                    creators.setdefault(target, set()).add(obj.index)
        if obj.parent_index in indexes:
            creators.setdefault(obj.parent_index, set()).add(obj.index)

    placed = []
    for room in project.rooms:
        objects = {inst.object_index for inst in room.instances}
        objects.update(spawn_targets(room.creation_code))
        for inst in room.instances:
            objects.update(spawn_targets(inst.creation_code))
        placed.append((room, objects))
    visited = set()
    while owners:
        matches = [room for room, objects in placed if objects & owners]
        if matches:
            return next((room for room in matches if room.index == preferred), matches[0])
        visited.update(owners)
        owners = set().union(*(creators.get(owner, ()) for owner in owners)) - visited
    return None


def analyze(project):
    matches = Matches()
    players, kills = [], []
    by_id = {obj.index: obj for obj in project.objects}
    scripts_by_name = {s.name.casefold(): s for s in project.scripts if s.name}
    counts = {}
    for room in project.rooms:
        for inst in room.instances:
            counts[inst.object_index] = counts.get(inst.object_index, 0) + 1
    for obj in project.objects:
        name = normal(obj.name)
        if not obj.visible or any(word in name for word in ("invis", "fake", "trap", "trigger")):
            obj.tags.add("hidden")
        for tag, words in {
            "killer": ("killer", "death", "dead", "hazard"),
            "spike": ("spike", "needle"),
            "trigger": ("trigger", "switch", "trap"),
            "warp": ("warp", "portal", "teleport"),
            "save": ("save", "checkpoint"),
            "block": ("block", "wall"),
        }.items():
            if any(word in name for word in words):
                obj.tags.add(tag)
        if "solid" in name and obj.solid:
            obj.tags.add("block")
        if obj.tags & {"spike", "killer"}:
            obj.tags.add("killer")
        if name in WORLD:
            matches.world_objects.append(obj)
    # Propagate structural tags (killer, spike, block, warp, save, trigger) along parent_index chains
    # before ranking players so Boss/enemy subclasses of playerKiller (e.g. lasKid) are never misclassified as players.
    inherited_tags = {"killer", "spike", "block", "warp", "save", "trigger"}
    for obj in project.objects:
        seen = {obj.index}
        parent = by_id.get(obj.parent_index)
        while parent is not None and parent.index not in seen:
            seen.add(parent.index)
            obj.tags.update(parent.tags & inherited_tags)
            parent = by_id.get(parent.parent_index)
        if "spike" in obj.tags:
            obj.tags.add("killer")
    for obj in project.objects:
        name = normal(obj.name)
        step_events = [event for _, event in inherited_events(by_id, obj, (3,))]
        movement = " ".join(map(event_code, step_events))
        collisions = " ".join(event_code(e) for e in obj.events if e.kind == 4)
        keywords = {m.casefold() for m in MOVEMENT.findall(movement)}
        col_physics = bool(re.search(r"\b(?:place_free|move_contact_solid)\b", collisions, re.I))
        has_kbd = bool(RELOAD_KEYBOARD_GATE.search(movement))
        takes_bullet_damage = any(
            e.kind == 4
            and (other := by_id.get(e.subtype)) is not None
            and any(w in normal(other.name) for w in ("bullet", "shot"))
            and bool(re.search(r"\b(?:hp|health|boss)\b|with\s*\(\s*other\s*\)\s*\{?\s*instance_destroy", event_code(e), re.I))
            for e in obj.events
        )
        is_exact_player = name in PLAYER
        is_alt_player = (
            not is_exact_player
            and not takes_bullet_damage
            and bool(ALT_PLAYER.fullmatch(name))
            and not any(bad in name for bad in ALT_PLAYER_EXCLUDED)
            and bool(step_events)
            and (
                len(keywords) >= 2
                or bool(re.search(r"\b(?:keyboard_check\w*|hspeed|vspeed|gravity|place_free|place_meeting|playerMove|scrPlayer\w*)\b", movement, re.I))
            )
        )
        score = 12 if is_exact_player else (6 if is_alt_player else 0)
        has_physics = len(keywords) >= 3 and bool(re.search(r"\b(?:vspeed|gravity)\b", movement, re.I))
        input_moves = has_kbd and has_physics
        if not score and not input_moves and movement:
            movement_logic = movement + "\n" + "\n".join(
                scripts_by_name[call].code for call in dict.fromkeys(
                    token.casefold() for token in SCRIPT_CALL.findall(movement)
                ) if call in scripts_by_name
            )
            input_moves = (
                set(COORDINATE_MOVE.findall(movement_logic.casefold())) == {"x", "y"}
                and bool(RELOAD_KEYBOARD_GATE.search(movement_logic))
                and bool(re.search(r"\b(?:place_free|place_meeting|move_contact_solid)\s*\(", movement_logic, re.I))
            )
        if score or has_physics or input_moves:
            score += min(len(keywords), 8) + min(counts.get(obj.index, 0), 6)
            if obj.persistent:
                score += 8
            if has_kbd and col_physics:
                score += 4
            if not is_exact_player and not is_alt_player and obj.visible and obj.sprite_index >= 0:
                score += 4
            if not takes_bullet_damage and not obj.tags.intersection({"killer", "warp", "block", "save", "trigger"}):
                players.append((not is_exact_player, -score, obj.index, score, is_alt_player, obj, input_moves))
    players.sort(key=lambda item: (item[0], item[1], item[2]))
    if players:
        has_named = any(not item[0] or item[4] for item in players)
        controlled = [] if has_named else [item for item in players if item[6]]
        if not has_named:
            if controlled:
                players = sorted(controlled, key=lambda item: (-counts.get(item[2], 0), item[1], item[2]))
            pers_players = [item for item in players if item[5].persistent]
            if pers_players:
                players = pers_players
            vis_players = [item for item in players if item[5].visible and item[5].sprite_index >= 0]
            if vis_players:
                players = vis_players
        highest = max(item[3] for item in players)
        matches.player_objects = [
            obj for _not_exact, _neg, _idx, score, is_alt, obj, _input_moves in players
            if (controlled or score == highest or normal(obj.name) in PLAYER or is_alt)
        ]
        for obj in matches.player_objects:
            obj.tags.add("player")

    if not matches.world_objects:
        player_ids = {obj.index for obj in matches.player_objects}
        first_room = None
        room_order = project.metadata.get("room_order") or ()
        if room_order:
            first_room = next((r for r in project.rooms if r.index == room_order[0]), None)
        if first_room is None and project.rooms:
            first_room = project.rooms[0]
        first_room_objs = {inst.object_index for inst in first_room.instances} if first_room else set()
        world_cands = []
        for obj in project.objects:
            if not obj.persistent or obj.index in player_ids:
                continue
            ev_pairs = {(e.kind, e.subtype) for e in obj.events}
            has_core_ev = any(e.kind in (3, 7, 9) for e in obj.events)
            if not has_core_ev:
                continue
            wscore = 0
            if obj.index in first_room_objs:
                wscore += 6
            if (7, 4) in ev_pairs:
                wscore += 3
            if (7, 3) in ev_pairs or (7, 30) in ev_pairs:
                wscore += 2
            if (3, 0) in ev_pairs or (3, 2) in ev_pairs:
                wscore += 2
            sys_keys = sum((9, k) in ev_pairs or (5, k) in ev_pairs for k in (113, 115, 82, 27))
            wscore += min(sys_keys * 3, 9)
            all_code = " ".join(event_code(e) for e in obj.events if e.kind in (0, 3, 7, 9))
            sigs = {m.casefold() for m in WORLD_SIGNALS.findall(all_code)}
            wscore += min(len(sigs) * 2, 8)
            if obj.sprite_index < 0:
                wscore += 1
            if wscore >= 6:
                world_cands.append((-wscore, obj.index, obj))
        if world_cands:
            world_cands.sort(key=lambda item: (item[0], item[1]))
            matches.world_objects.append(world_cands[0][2])

    shoots = []
    scripts_by_index = {str(s.index): s for s in project.scripts}

    def script_index(value):
        value = value.strip().casefold()
        script = (scripts_by_index.get(value) if value.isdecimal() else
                  scripts_by_name.get(value) or scripts_by_name.get(value.removeprefix("gml_script_")))
        return script.index if script else -1

    def called_scripts(code):
        return {script_index(token) for token in SCRIPT_CALL.findall(code) + SCRIPT_EXECUTE.findall(code)} - {-1}

    non_code = re.compile(r"""//[^\r\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'[^']*'""")
    death_handlers = set()
    for script in project.scripts:
        name = normal(script.name)
        if not (DEATH.fullmatch(name) or DEATH_VARIANT.fullmatch(name)) or any(bad in name for bad in DEATH_EXCLUDED):
            continue
        code = non_code.sub(" ", script.code).casefold()
        if "instance_destroy" in code and DEATH_EFFECT.search(code):
            death_handlers.add(script.index)
    # Confirmed death handlers can return to a menu as part of normal death processing.
    def find_room_scripts(script_code):
        room_scripts = {sid for sid, code in script_code.items() if ROOM_TRANSITION.search(code)} - death_handlers
        if room_scripts:
            callers = {}
            for sid, code in script_code.items():
                for callee in called_scripts(code):
                    callers.setdefault(callee, set()).add(sid)
            pending = list(room_scripts)
            while pending:
                upstream = callers.get(pending.pop(), set()) - room_scripts - death_handlers
                room_scripts.update(upstream)
                pending.extend(upstream)
        return room_scripts

    room_scripts = find_room_scripts({script.index: script.code for script in project.scripts})

    player_ids = {obj.index for obj in matches.player_objects}
    engine = getattr(getattr(project, "source", None), "engine", None)
    gm8 = engine in (None, "gm80", "gm81")
    if gm8:
        collision_owners, collision_targets = collision_player_roles(by_id, matches.player_objects)

    def player_collision(obj, event):
        if gm8:
            return id(event) in collision_owners, event.subtype in collision_targets
        return obj.index in player_ids, event.subtype in player_ids

    hazard_calls = set()
    for obj in project.objects:
        for event in obj.events:
            if event.kind != 4:
                continue
            other = by_id.get(event.subtype)
            player, vs_player = player_collision(obj, event)
            hazard = other if player else obj if vs_player else None
            if hazard is None or "killer" not in hazard.tags or hazard.tags & {"warp", "save"}:
                continue
            code = non_code.sub(" ", event_code(event)).casefold()
            if (ROOM_TRANSITION.search(code) or RELOAD_KEYBOARD_GATE.search(code)
                    or any(a.function.casefold() in ROOM_ACTIONS for a in event.actions)):
                continue
            calls = called_scripts(code)
            calls.update(script_index(a.arguments[0]) for a in event.actions
                         if a.function.casefold() == "action_execute_script" and a.arguments)
            if not calls & room_scripts:
                hazard_calls.update(calls)

    shot_modes = {}
    shot_keys = {}
    simple_shots = set()
    player_inputs = []
    seen_events = set()
    for player in matches.player_objects:
        for _, event in inherited_events(by_id, player, (3, 5, 9, 10)):
            if id(event) in seen_events:
                continue
            seen_events.add(id(event))
            code = shoot_code(event_code(event))
            for call in SHOOT_CALL.finditer(code):
                simple_shots.add(script_index(call["target"] or call["name"].casefold()))
            calls = called_scripts(code)
            for action in event.actions:
                command = action_script_call(action)
                if command:
                    sid = script_index(action.arguments[0])
                    if sid >= 0:
                        calls.add(sid)
                        if SHOOT_CALL.match(command):
                            simple_shots.add(sid)
            player_inputs.append((event, calls))
            if event.kind in (5, 9) and event.subtype > 1:
                for sid in calls:
                    shot_keys.setdefault(sid, set()).add(shoot_key(str(event.subtype)))
            for gate in (m for pattern in SHOOT_KEYS for m in pattern.finditer(code)):
                call = SHOOT_CALL.match(code, gate.end())
                if call:
                    sid = script_index(call["target"] or call["name"].casefold())
                    shot_keys.setdefault(sid, set()).add(shoot_key(gate[2]))
                    shot_modes.setdefault(sid, set()).add("_pressed" if gate[1].casefold().endswith("pressed") else "")
            seen_helpers = set()
            pending = list(calls)
            while pending:
                helper_id = pending.pop()
                if helper_id in seen_helpers:
                    continue
                seen_helpers.add(helper_id)
                helper = scripts_by_index.get(str(helper_id))
                if helper is None or helper.index in room_scripts:
                    continue
                hcode = shoot_code(helper.code)
                pending.extend(called_scripts(hcode) - seen_helpers)
                for call in SHOOT_CALL.finditer(hcode):
                    simple_shots.add(script_index(call["target"] or call["name"].casefold()))
                for gate in (m for pattern in SHOOT_KEYS for m in pattern.finditer(hcode)):
                    call = SHOOT_CALL.match(hcode, gate.end())
                    if call:
                        sid = script_index(call["target"] or call["name"].casefold())
                        shot_keys.setdefault(sid, set()).add(shoot_key(gate[2]))
                        shot_modes.setdefault(sid, set()).add("_pressed" if gate[1].casefold().endswith("pressed") else "")

    def shoot_compatible(script, *, named=False):
        code = shoot_code(script.code)
        if SHOOT_ARGUMENT.search(code) and script.index not in simple_shots:
            return False
        keys = shot_keys.get(script.index)
        if keys is None and named:
            return True
        internal = {shoot_key(key) for _, key in SHOOT_PRESS.findall(code)}
        native = keys or {"shoot"}
        return internal <= native or (named and bool(internal & native))

    player_refs = [str(i) for i in player_ids]
    player_refs.extend(re.escape(obj.name) for obj in matches.player_objects if obj.name)
    destroys_player = re.compile(
        r"\bwith\s*(?:\(\s*(?:" + "|".join(player_refs) + r")\s*\)|(?:"
        + "|".join(player_refs) + r")\b)\s*\{?\s*instance_destroy\s*\(\s*\)",
        re.I,
    ) if player_refs else None
    for script in project.scripts:
        name = normal(script.name)
        if re.fullmatch(r"(?:scr|script)?(?:savegame|gamesave|save)\d*", name):
            matches.save_scripts.append(script)
        if SHOOT_NAME.fullmatch(name) and shoot_compatible(script, named="shoot" in name):
            shoots.append((bool(re.search(r"\d$", name)), "shoot" not in name, script.index, script))
        if script.index in room_scripts or any(bad in name for bad in DEATH_EXCLUDED):
            continue
        code = script.code.casefold()
        if DEATH.fullmatch(name):
            kills.append((10 + sum(word in code for word in ("instance_destroy", "blood", "death", "gameover")), script))
            continue
        code = non_code.sub(" ", code)
        if (DEATH_VARIANT.fullmatch(name)
                and (script.index in hazard_calls or DEATH_BODY.search(code) or DAMAGE_EFFECT.search(code))):
            kills.append((9, script))
        elif (destroys_player is not None and destroys_player.search(code)
              and re.search(r"(?:die|death)$", name)
              and not re.search(r"\b(?:instance_create|instance_change|game_restart)\s*\(", code)):
            kills.append((8, script))
        elif ("instance_destroy" in code and ("blood" in code or "gameover" in code)
              and (re.search(r"(?:with\s*\(\s*(?:obj_?)?(?:player|kid)|\bdeath\b)", code)
                   or any(re.search(rf"with\s*\(\s*\(?\s*{pid}\s*\)?\s*\)", code) for pid in player_ids))):
            kills.append((5, script))
        elif script.index in hazard_calls and len(name) <= 32 and re.search(r"kill|damage|hurt", name):
            kills.append((4, script))
    save_ids = {scr.index for scr in matches.save_scripts}
    collision_player_ids = collision_targets.keys() if gm8 else player_ids
    player_targets = {by_id[index].name.casefold() for index in collision_player_ids if by_id[index].name}
    player_targets.update(map(str, collision_player_ids))
    fallback_events = None
    if player_ids and not kills and gm8:
        script_code = {script.index: non_code.sub(" ", script.code).casefold() for script in project.scripts}
        fallback_room_scripts = find_room_scripts(script_code)
        collision_calls = {}
        eligible_events = set()
        for obj in project.objects:
            for event in obj.events:
                if event.kind != 4 or not any(player_collision(obj, event)):
                    continue
                other = by_id.get(event.subtype)
                if other is None or (obj.tags | other.tags) & {"warp", "save"}:
                    continue
                code = non_code.sub(" ", event_code(event)).casefold()
                if (ROOM_TRANSITION.search(code) or RELOAD_KEYBOARD_GATE.search(code)
                        or any(a.function.casefold() in ROOM_ACTIONS for a in event.actions)):
                    continue
                calls = called_scripts(code)
                calls.update(script_index(a.arguments[0]) for a in event.actions
                             if a.function.casefold() == "action_execute_script" and a.arguments)
                if calls & fallback_room_scripts:
                    continue
                for sid in calls:
                    collision_calls.setdefault(sid, {})[obj.index, event.subtype] = player_collision(obj, event)
                eligible_events.add(id(event))

        for script in project.scripts:
            sid = script.index
            events = collision_calls.get(sid, ())
            if len(events) < 3 or sid in fallback_room_scripts or sid in save_ids:
                continue
            name = normal(script.name)
            if any(bad in name for bad in DEATH_EXCLUDED):
                continue
            code = script_code[sid]
            if (SHOOT_ARGUMENT.search(code) or ROOM_TRANSITION.search(code)
                    or re.search(r"\b(?:room_restart|game_restart)\s*\(", code)
                    or COLLISION_PROGRESS.search(code) or not re.search(r"\binstance_destroy\s*\(", code)):
                continue
            scopes = set(events.values())
            if any(lethal_collision(code, player, other, player_targets, destruction_only=True)
                   for player, other in scopes):
                kills.append((len(events), script))
        if kills:
            fallback_events = eligible_events
    if not shoots and player_inputs and scripts_by_name:
        kill_ids = {scr.index for _, scr in kills}
        create_at_player = re.compile(r"\binstance_create\s*\(\s*(?:self\.)?x\b[^,\n)]*,\s*(?:self\.)?y\b[^,\n)]*,", re.I)
        direct_calls = set().union(*(calls for event, calls in player_inputs if event.kind in (5, 9)))
        called = set().union(*(calls for _, calls in player_inputs))
        for script in project.scripts:
            sid = script.index
            if sid in room_scripts or sid in kill_ids or sid in save_ids or not shoot_compatible(script):
                continue
            modes = shot_modes.get(sid, set())
            code = script.code.casefold()
            if not (modes or sid in direct_calls or (sid in called and SHOOT_PRESS.search(code))):
                continue
            if (create_at_player.search(code)
                    and not re.search(r"\b(?:instance_destroy|game_restart|room_goto|vspeed|gravity)\b", code)):
                shoots.append((not ("" in modes and "_pressed" in modes), False, sid, script))
    shoots.sort(key=lambda item: item[:3])
    matches.shoot_scripts = [script for _, _, _, script in shoots]
    kills.sort(key=lambda item: (-item[0], item[1].index))
    matches.kill_scripts = [script for _, script in kills]
    kill_ids = {script.index for script in matches.kill_scripts}

    reload_names = {}
    for script in project.scripts:
        name = script.name.casefold().removeprefix("gml_script_")
        if RELOAD_SCRIPT.fullmatch(normal(name)):
            reload_names[name] = script.index
    reload_ids = set(reload_names.values())
    rooms_by_target = {}
    for room in project.rooms:
        rooms_by_target[room.index] = room
        if name := getattr(room, "name", ""):
            rooms_by_target[name.casefold()] = room
    room_restart = re.compile(r"\b(?:room_restart|game_restart)\s*\(\s*\)" if gm8 else r"\broom_restart\s*\(\s*\)")
    goto_target = re.compile(r"room_goto\s*\(\s*([a-z_]\w*|[0-9]+)\s*\)")

    def room_contains_hazard(room, hazard):
        pending = {inst.object_index for inst in room.instances}
        seen = set()
        while pending:
            if hazard.index in pending:
                return True
            seen.update(pending)
            pending = {by_id[index].parent_index for index in pending if index in by_id} - seen
        return False

    def reset_hazard(hazard):
        return (hazard is not None and "killer" in hazard.tags and not hazard.tags & {"warp", "save"}
                and not any(word in normal(hazard.name)
                            for word in ("goto", "warp", "portal", "teleport", "roomchanger", "door")))

    def resets_room(hazard, code):
        if not reset_hazard(hazard):
            return False
        code = non_code.sub(" ", code)
        if RELOAD_KEYBOARD_GATE.search(code):
            return False
        targets = set()
        for call in ROOM_TRANSITION.finditer(code):
            target = goto_target.match(code, call.start())
            if target is None:
                return False
            targets.add(target[1])
        if targets - {"room"}:
            if not re.search(r"\binstance_destroy\s*\(", code):
                return False
            for target in targets - {"room"}:
                room = rooms_by_target.get(int(target) if target.isdecimal() else target)
                if room is None or not room_contains_hazard(room, hazard):
                    return False
        return bool(targets or room_restart.search(code))

    for obj in project.objects:
        for event in obj.events:
            if event.kind != 4:
                continue
            other = by_id.get(event.subtype)
            player, vs_player = player_collision(obj, event)
            if not (player or vs_player):
                continue
            code = non_code.sub(" ", event_code(event)).casefold()
            tokens = SCRIPT_CALL.findall(code) + SCRIPT_EXECUTE.findall(code)
            tokens.extend(a.arguments[0] for a in event.actions
                          if a.function.casefold() == "action_execute_script" and a.arguments)
            calls = {script_index(token) for token in tokens} - {-1}
            if any(a.function.casefold() in ROOM_ACTIONS for a in event.actions):
                continue
            hazard = other if player else obj
            transition = ROOM_TRANSITION.search(code)
            loaders = calls & reload_ids
            loaders.update(reload_names[name] for token in tokens
                           if (name := token.casefold().removeprefix("gml_script_")) in reload_names)
            # A save loader may itself change rooms to restore the saved location.
            if (loaders and not transition and player != vs_player and reset_hazard(hazard)
                    and not calls & (room_scripts - loaders)
                    and not RELOAD_KEYBOARD_GATE.search(code)
                    and not COLLISION_PROGRESS.search(code)):
                matches.kill_events.append((obj, event))
                continue
            calls_kill = calls & kill_ids and (fallback_events is None or id(event) in fallback_events)
            if calls & room_scripts and (fallback_events is None or not calls_kill):
                continue
            if transition or room_restart.search(code):
                if (player != vs_player and not COLLISION_PROGRESS.search(code)
                        and (resets_room(hazard, code) or (
                            gm8 and not transition and not RELOAD_KEYBOARD_GATE.search(code)
                            and hazard is not None and not hazard.tags & {"warp", "save"}
                            and lethal_collision(code, player, vs_player, player_targets, destruction_only=True)
                        ))):
                    matches.kill_events.append((obj, event))
                continue
            destroys = any(
                (player if target == -1 else vs_player if target == -2 else target in collision_player_ids)
                for a in event.actions if a.details.get("id") == 203 or a.function.casefold() == "action_kill_object"
                for target in (a.details.get("applies_to", -1),)
            )
            if calls_kill or destroys or lethal_collision(code, player, vs_player, player_targets):
                matches.kill_events.append((obj, event))
    return matches


def lethal_collision(code, player, other_player, targets, *, destruction_only=False):
    effects = not destruction_only and not COLLISION_PROGRESS.search(code)
    if "instance_destroy" not in code and not (effects and any(call in code for call in CREATION_TARGETS)):
        return False
    aliases = {"begin": "{", "end": "}"}
    tokens = [aliases.get(token, token) for token in COLLISION_TOKENS.findall(code)]
    closing = {}
    opened = []
    delimiters = {")": "(", "}": "{", "]": "["}
    for i, token in enumerate(tokens):
        if token in ("(", "{", "["):
            opened.append(i)
        elif opened and tokens[opened[-1]] == delimiters.get(token):
            closing[opened.pop()] = i

    def statement_end(start):
        head = tokens[start]
        if head == "{":
            return closing.get(start, start) + 1
        if head in ("if", "with", "while", "for", "repeat", "switch") and start + 1 in closing:
            end = statement_end(closing[start + 1] + 1) if closing[start + 1] + 1 < len(tokens) else len(tokens)
            if head == "if" and end + 1 < len(tokens) and tokens[end] == "else":
                return statement_end(end + 1)
            return end
        while start < len(tokens) and tokens[start] not in (";", "}", "else"):
            start = closing.get(start, start) + 1
        return start + (start < len(tokens) and tokens[start] == ";")

    def is_player(subject, self_player, other):
        if subject in (["self"], ["id"], ["self", ".", "id"], ["-", "1"]):
            return self_player
        if subject in (["other"], ["other", ".", "id"], ["-", "2"]):
            return other
        return len(subject) == 1 and subject[0] in targets

    scopes = [(len(tokens), player, other_player)]
    i = 0
    while i < len(tokens):
        while len(scopes) > 1 and scopes[-1][0] <= i:
            scopes.pop()
        _, self_player, other = scopes[-1]
        if tokens[i] == "with" and i + 2 < len(tokens):
            start = i + 1
            if tokens[start] == "(":
                end = closing.get(start)
                if end is None:
                    return False
                subject, body = tokens[start + 1:end], end + 1
            else:
                body = start + (2 if tokens[start] == "-" else 1)
                subject = tokens[start:body]
            if body < len(tokens):
                scopes.append((statement_end(body), is_player(subject, self_player, other), self_player))
                i = body
                continue
        if i + 1 in closing and tokens[i + 1] == "(":
            end = closing[i + 1]
            if tokens[i] == "instance_destroy":
                subject = tokens[i + 2:end] or ["self"]
                if is_player(subject, self_player, other):
                    return True
            if effects and tokens[i] in CREATION_TARGETS:
                args = [[]]
                j = i + 2
                while j < end:
                    if tokens[j] == ",":
                        args.append([])
                        j += 1
                    else:
                        next_token = closing.get(j, j) + 1
                        args[-1].extend(tokens[j:next_token])
                        j = next_token
                target = CREATION_TARGETS[tokens[i]]
                if target < len(args) and len(args[target]) == 1 and DEATH_ASSET.fullmatch(args[target][0]):
                    return True
        i += 1
    return False


def endurance_controllers(project):
    """Return a ranked list of (obj_index, var_name) pairs for custom-counter avoidance controllers."""
    room_names_by_obj = {}
    for room in project.rooms:
        rname = normal(room.name)
        for inst in room.instances:
            room_names_by_obj.setdefault(inst.object_index, set()).add(rname)

    candidates = []
    for obj in project.objects:
        if obj.tags.intersection({"player", "block", "save", "warp"}):
            continue
        oname = normal(obj.name)
        if any(bad in oname for bad in ENDURANCE_EXCLUDED):
            continue
        step_code = "\n".join(event_code(e) for e in obj.events if e.kind == 3)
        if not step_code:
            continue
        all_code = "\n".join(event_code(e) for e in obj.events if e.kind in (0, 3))
        has_audio = bool(ENDURANCE_AUDIO_RE.search(all_code))
        room_ctx = any(
            any(ctx in rn for ctx in ENDURANCE_CONTEXT)
            for rn in room_names_by_obj.get(obj.index, ())
        )
        name_ctx = any(ctx in oname for ctx in ENDURANCE_CONTEXT)
        is_moving_bullet = bool(re.search(r"\b(?:move_towards_point|gravity|friction)\b", all_code, re.I))

        best = None
        seen_vars = set()
        for match in ENDURANCE_INC_RE.finditer(step_code):
            var = match.group(1)
            vlow = var.casefold()
            if vlow in seen_vars:
                continue
            seen_vars.add(vlow)
            thresholds = {
                int(num) for num in re.findall(
                    rf"(?<![.\w]){re.escape(var)}\s*(?:==|=|>=|<=|>|<)\s*(\d+)\b",
                    step_code,
                    re.I,
                )
            }
            if re.search(rf"\bswitch\s*\(\s*{re.escape(var)}\s*\)", step_code, re.I):
                thresholds.update(int(num) for num in re.findall(r"\bcase\s+(\d+)\s*:", step_code))
            if len(thresholds) < 3:
                continue
            max_thr = max(thresholds)
            if is_moving_bullet and len(thresholds) < 10:
                continue
            if not (len(thresholds) >= 8 or max_thr >= 150 or has_audio or name_ctx or room_ctx):
                continue
            score = len(thresholds) + (10 if has_audio else 0) + (6 if (name_ctx or room_ctx) else 0) + (4 if max_thr >= 150 else 0)
            if best is None or score > best[0]:
                best = (score, obj.index, var)
        if best is not None:
            candidates.append(best)

    candidates.sort(key=lambda item: (-item[0], item[1]))
    return [(obj_index, var) for _, obj_index, var in candidates[:12]]

