"""Generate the GMS VM slot controller and its data-driven snapshot schema."""

from dataclasses import dataclass, field
from collections import defaultdict
import json
import re
import struct

from ..cheats import (
    DEFAULT_PAUSE_KEY, InputSettings, StartupAudio, live_sync_cmd, live_sync_state, slot_actions, slot_labels, slot_path,
)
from ..models import pack, u32
from .assembler import BUILTIN_VARS, GLOBAL, SELF
from .decompiler import BRANCHES, PUSHES, decompile


NAME = "__iw_vm_snapshot"
INSTANCE_FIELDS = (
    "sprite_index mask_index image_index image_speed image_xscale image_yscale "
    "image_angle image_alpha image_blend visible solid persistent "
    "x y xprevious yprevious xstart ystart direction speed hspeed vspeed friction gravity gravity_direction "
    "timeline_index timeline_position timeline_speed timeline_running timeline_loop"
).split()
PATH_FIELDS = "path_index path_position path_positionprevious path_speed path_scale path_orientation path_endaction".split()
ALARM_FIELDS = [f"alarm[{i}]" for i in range(12)]
WORLD_FIELDS = ("score", "lives", "health", "view_enabled")
PORT_FIELDS = "view_visible view_xport view_yport view_wport view_hport".split()
LEGACY_VIEW_FIELDS = "view_xview view_yview view_wview view_hview view_angle view_object view_hborder view_vborder view_hspeed view_vspeed".split()


@dataclass
class Controller:
    object_id: int
    object_table_end: int
    codes: list = field(default_factory=list)
    events: dict = field(default_factory=dict)
    room_codes: dict = field(default_factory=dict)
    name: str = NAME

    def object_chunk(self, form, start):
        old_start, old_end = form.chunks[b"OBJT"]
        body = bytearray(pack(self.object_id + 1))
        body.extend(form.data[old_start + 4:self.object_table_end])
        name_field = old_end - old_start + 4
        body.extend(pack(start + name_field))
        body.extend(form.data[self.object_table_end:old_end])

        def append(*words):
            ptr = start + len(body)
            body.extend(pack(*words))
            return ptr

        data = [0, -1, 1]  # Name pointer, sprite, visible (for Draw GUI End).
        if (2022, 5) <= form.version < (2026, 1):
            data.append(1)
        data.extend((0, 0, 1, -100, -1))
        data.extend([0] * 12)  # Physics fields and zero vertices.
        append(*data)
        original = next(form.entries(b"OBJT"), None)
        if original:
            _, cur = original
            cur.skip(64 + (4 if (2022, 5) <= form.version < (2026, 1) else 0))
            vertices = cur.u()
            cur.skip(12 + vertices * 8)
            event_types = cur.u()
        else:
            event_types = 15 if form.version[0] >= 2 else 12
        string_fields = {name_field: self.name}
        lists = append(event_types, *([0] * event_types)) - start
        for kind in range(event_types):
            events = self.events.get(kind, ())
            listing = append(len(events), *([0] * len(events)))
            struct.pack_into("<I", body, lists + 4 * (kind + 1), listing)
            for i, (subtype, code_id) in enumerate(events):
                event = append(subtype, 1, start + len(body) + 12)
                struct.pack_into("<I", body, listing - start + 4 * (i + 1), event)
                string_fields[len(body) + 28] = ""
                append(1, 603, 7, 0, 0, 1, 2, 0, code_id, 1, -1, 0, 0, 0)
        return body, string_fields


def allowed(name):
    return (
        bool(re.fullmatch(r"[A-Za-z_]\w*", name, re.ASCII))
        and name not in BUILTIN_VARS
        and not name.startswith(("__iw_", "argument", "phy_"))
    )


def variables(form, early):
    """Return addressable VARI names and the old-runner writes proving initialization."""
    names = {SELF: set(), GLOBAL: set()}
    writes = {}
    for code in form.codes:
        if not code:
            continue
        stores = {}
        if early and any(ins.opcode == 0x45 and ins.ref_type == 0 for ins in code.instructions):
            decompile(code, form.references, form.strings, stores=stores)
        for ins in code.instructions:
            ref = form.references.get(ins.address)
            if not ref or ref.variable_id == -6 or not allowed(ref.name):
                continue
            store = ins.opcode == 0x45 and ins.type1 != 15
            if not store and (ins.opcode not in PUSHES or ins.type1 != 5):
                continue
            scope = ins.instance
            if scope not in names and form.bytecode >= 15:
                scope = ref.instance
            direct_scope = ins.instance if ins.ref_type == 0xA0 else None
            if ins.ref_type == 0 and store and early:
                target = stores.get(ins.address)
                if target == ref.name:
                    direct_scope = SELF
                elif target == "global." + ref.name:
                    direct_scope = GLOBAL
            if scope in names:
                names[scope].add(ref.name)
            if early and store and direct_scope in names:
                names[direct_scope].add(ref.name)
                writes[ins.address] = (direct_scope, ref.name)
    return {scope: sorted(items) for scope, items in names.items()}, writes


LIST = "global.__iw_vm_list"
IDS = "global.__iw_vm_ids"
WRITES = "global.__iw_vm_writes"
V = "iw_vm_value"
INDEX = "iw_vm_index"
CURSOR = "iw_vm_cursor"
FORMAT = "global.__iw_vm_format"
DS_KINDS = {1: "map", 2: "list", 5: "grid"}
DS_FIELDS = "global.__iw_vm_ds_fields"
ASSETS = "global.__iw_vm_assets"
DS_REMAP = "global.__iw_vm_ds_remap"
FIELD = re.compile(r"(?:(global|self|other|\(?-?\d+\)?|[A-Za-z_]\w*)\.)?([A-Za-z_]\w*)$", re.ASCII)
ASSIGNMENT = re.compile(r"^\s*(.+?) = (.*);$", re.M)


def ds_registry(kind):
    return f"global.__iw_vm_ds_{kind}"


def ds_key(kind, handle):
    return f'string({kind}) + ":" + string({handle})'


def field_key(scope, name, owner="id"):
    quoted = json.dumps(name)
    if scope == GLOBAL:
        return quoted
    return f'string({owner}) + ":" + {quoted}'


def field_address(target, objects):
    match = FIELD.fullmatch(target)
    if not match:
        return None
    qualifier, name = match.groups()
    if qualifier:
        qualifier = qualifier.strip("()")
    qualifier = {"-1": "self", "-2": "other", "-5": "global"}.get(qualifier, qualifier)
    if qualifier in (None, "self", "other", "global"):
        return (GLOBAL, name, "") if qualifier == "global" else (
            SELF, name, "other.id" if qualifier == "other" else "id")
    if qualifier.isdigit():
        index = int(qualifier)
    elif qualifier in objects:
        index = objects[qualifier]
    else:
        return None
    owner = str(index) if index >= 100000 else f"instance_find({index}, 0)"
    return SELF, name, owner


def snapshot_variables(form, project, early, ds_types):
    """Use actual store destinations, with per-instance presence on old runners."""
    assets = {item.name for group in (project.objects, project.rooms, project.scripts,
                                     project.sprites, project.backgrounds) for item in group}
    assets.update(project.metadata["sounds"].values())
    for tag in (b"PATH", b"FONT", b"SHDR", b"TMLN", b"SEQN", b"AGRP"):
        for _, cur in form.entries(tag):
            if (ptr := cur.u()) in form.string_pointers:
                assets.add(form.strings[form.string_pointers[ptr]])
    objects = {obj.name: obj.index for obj in project.objects}
    names = {SELF: set(), GLOBAL: set()}
    writes, aliases = {}, set()
    typed = set()
    makers = {f"ds_{DS_KINDS[kind]}_create": kind for kind in ds_types}
    returns = {}
    for script in project.scripts:
        sources = re.findall(r"^\s*return (\w+)\(", script.code, re.M)
        if sources and len(set(sources)) == 1 and sources[0] in makers:
            if len(sources) == len(re.findall(r"^\s*return\b", script.code, re.M)):
                name = script.name.removeprefix("gml_Script_")
                returns[name] = returns[f"gml_Script_{name}"] = makers[sources[0]]
    makers.update(returns)
    for code in form.codes:
        if not code:
            continue
        if not any(ins.opcode == 0x45 and ins.type1 != 15 for ins in code.instructions):
            continue
        local_names = {ref.name for ins in code.instructions if ins.instance == -7
                       and (ref := form.references.get(ins.address))}
        destinations = {}
        gml = decompile(code, form.references, form.strings, stores=destinations)
        sources = defaultdict(list)
        for lhs, rhs in ASSIGNMENT.findall(gml):
            sources[lhs.partition("[")[0]].append((lhs, rhs))
        local_types = {}
        for name in local_names:
            kinds = {makers.get(rhs.partition("(")[0], 0) for lhs, rhs in sources[name] if lhs == name}
            if len(kinds) == 1 and 0 not in kinds:
                local_types[name] = kinds.pop()
        for ins in reversed(code.instructions):
            target = destinations.get(ins.address)
            parts = field_address(target, objects) if target else None
            if not parts:
                continue
            lhs, rhs = sources[target].pop() if sources[target] else ("", "")
            scope, name, owner = parts
            ref = form.references.get(ins.address)
            if (not ref or ref.variable_id == -6 or ins.instance in (-6, -7, -15, -16)
                    or not allowed(name) or name in assets):
                continue
            names[scope].add(name)
            kind = makers.get(rhs.partition("(")[0], 0)
            source = field_address(rhs, objects)
            if rhs in local_names:
                kind, source = local_types.get(rhs, 0), None
            if lhs != target or (source and (not allowed(source[1]) or source[1] in assets)):
                kind, source = 0, None
            if kind:
                typed.add((scope, name))
            if source:
                aliases.add(((scope, name), source[:2]))
            writes[ins.address] = (scope, name, owner, kind, source)
    while True:
        extra = {dest for dest, source in aliases if source in typed} - typed
        if not extra:
            break
        typed.update(extra)
    hooks = {}
    for pos, (scope, name, owner, kind, source) in writes.items():
        key = field_key(scope, name, owner)
        body = f"ds_map_replace({WRITES}, {key}, 1);" if early else ""
        if (scope, name) in typed:
            if source and source[:2] in typed:
                src = field_key(*source)
                condition = f"ds_map_exists({DS_FIELDS}, {src})"
                if source[2].startswith("instance_find"):
                    condition = f"{source[2]} != -4 && {condition}"
                body += f"""
if ({condition}) {{
    ds_map_replace({DS_FIELDS}, {key}, ds_map_find_value({DS_FIELDS}, {src}));
}} else ds_map_delete({DS_FIELDS}, {key});
"""
            elif kind:
                body += f"ds_map_replace({DS_FIELDS}, {key}, {kind});"
            else:
                body += f"ds_map_delete({DS_FIELDS}, {key});"
        if body and owner.startswith("instance_find"):
            body = f"if ({owner} != -4) {{ {body} }}"
        if body:
            hooks[pos] = body
    return {scope: sorted(items) for scope, items in names.items()}, hooks, assets


def presence(scope, name):
    return f"ds_map_exists({WRITES}, {field_key(scope, name)})"


def mark(scope, name):
    return f"ds_map_replace({WRITES}, {field_key(scope, name)}, 1);"


def add(value):
    return f"ds_list_add({LIST}, {value});"


def at(index):
    return f"ds_list_find_value({LIST}, {index})"


def take(dest):
    return f"{dest} = {at(CURSOR)}; {CURSOR} += 1;"


def ds_init(types):
    if not types:
        return ""
    return "\n".join(f"{name} = ds_map_create();" for name in (
        DS_FIELDS, *(ds_registry(DS_KINDS[kind]) for kind in types)))


def ds_record_code(types, functions, typed, has_bool, version):
    """Write explicit kind/handle pairs and restore references after allocating every container."""
    if not types:
        return add(0), f"{CURSOR} += 1;", ""
    has_nested_markers = version >= (2, 2, 2)
    h, w, height = "iw_ds_id", "iw_ds_w", "iw_ds_h"
    i, key, value, kind = "iw_ds_i", "iw_ds_key", "iw_ds_value", "iw_ds_kind"
    child, count, start = "iw_ds_child", "iw_ds_count", "iw_ds_start"
    header = (take(kind) + take(h) + take(w) + take(height))
    key_expr = ds_key(kind, h)
    captures, cleanups, allocate, fill = [], [], [], []
    for tag in types:
        name = DS_KINDS[tag]
        registry = ds_registry(name)
        loop = f"""
iw_ds_left = ds_map_size({registry});
if (iw_ds_left > 0) {h} = ds_map_find_first({registry});
while (iw_ds_left > 0) {{
    iw_ds_left -= 1;
    if (iw_ds_left > 0) iw_ds_next = ds_map_find_next({registry}, {h});
    if (ds_exists({h}, {tag})) {{ @BODY@ }} else ds_map_delete({registry}, {h});
    if (iw_ds_left > 0) {h} = iw_ds_next;
}}
"""
        nested_save = nested_load = ""
        for child_tag in types:
            sub = DS_KINDS[child_tag]
            if sub == "grid" or name == "grid":
                continue
            marker = f"ds_{name}_is_{sub}"
            writer = f"ds_map_add_{sub}" if name == "map" else f"ds_list_mark_as_{sub}"
            writers = {writer, f"ds_map_replace_{sub}"} if name == "map" else {writer}
            if not writers & functions or (
                not has_nested_markers and not {marker, writer} <= functions
            ):
                continue
            add_child = (f"{writer}({h}, {key}, {value});" if name == "map"
                         else f"ds_list_add({h}, {value}); {writer}({h}, {i});")
            nested_save += f"""
if ({marker}({h}, {key if name == 'map' else i})) {{
    if (ds_map_exists({ds_registry(sub)}, {value}) && ds_exists({value}, {child_tag})) {child} = {child_tag};
}}
"""
            nested_load += f"if ({child} == {child_tag}) {{ {add_child} }} else "
        if name == "map":
            shape = f"{w} = ds_map_size({h}); {height} = 1;"
            begin = f"if ({w} > 0) {key} = ds_map_find_first({h});"
            read = f"{add(key)} {value} = ds_map_find_value({h}, {key});"
            advance = f"if ({i} < {w}) {key} = ds_map_find_next({h}, {key});"
            write = f"{take(key)} @VALUE@ {nested_load} ds_map_add({h}, {key}, {value});"
            create = "ds_map_create()"
        elif name == "list":
            shape = f"{w} = ds_list_size({h}); {height} = 1;"
            begin = advance = ""
            read = f"{value} = ds_list_find_value({h}, {i});"
            write = f"@VALUE@ {nested_load} ds_list_add({h}, {value});"
            create = "ds_list_create()"
        else:
            shape = f"{w} = ds_grid_width({h}); {height} = ds_grid_height({h});"
            begin = advance = ""
            cell = f"{h}, {i} mod {w}, {i} div {w}"
            read = f"{value} = ds_grid_get({cell});"
            write = f"@VALUE@ ds_grid_set({cell}, {value});"
            create = f"ds_grid_create({w}, {height})"
        captures.append(loop.replace("@BODY@", f"""
{count} += 1;
{shape}
{add(tag)} {add(h)} {add(w)} {add(height)}
{i} = 0;
{begin}
while ({i} < {w} * {height}) {{
    {read}
    {child} = 0;
    {nested_save}
    {add(child)}
    if ({primitive(value, typed, has_bool)}) {{ {add(value)} }} else {add(0)}
    {i} += 1;
    {advance}
}}
"""))
        cleanups.append(loop.replace("@BODY@", f"ds_{name}_destroy({h});") + f"ds_map_clear({registry});")
        stride = 3 if name == "map" else 2
        allocate.append(f"""
if ({kind} == {tag}) {{
    iw_ds_new = {create};
    ds_map_replace({registry}, iw_ds_new, 1);
    ds_map_add({DS_REMAP}, {key_expr}, iw_ds_new);
    {CURSOR} += {w} * {height} * {stride};
}}
""")
        lookup = ds_key(child, value)
        fill.append(f"""
if ({kind} == {tag}) {{
    {h} = ds_map_find_value({DS_REMAP}, {key_expr});
    {i} = 0;
    while ({i} < {w} * {height}) {{
        {write.replace("@VALUE@", f"""
{take(child)} {take(value)}
if ({child} > 0) {{
    if (ds_map_exists({DS_REMAP}, {lookup})) {value} = ds_map_find_value({DS_REMAP}, {lookup});
    else {child} = 0;
}}
""")}
        {i} += 1;
    }}
}}
""")
    save = f"""
{start} = ds_list_size({LIST}); {add(0)}
{count} = 0;
{"".join(captures)}
ds_list_replace({LIST}, {start}, {count});
"""
    restore = f"""
{"".join(cleanups)}
ds_map_clear({DS_FIELDS});
{DS_REMAP} = ds_map_create();
{take(count)}
{start} = {CURSOR};
iw_ds_record = 0;
while (iw_ds_record < {count}) {{
    {header}
    {"".join(allocate)}
    iw_ds_record += 1;
}}
{CURSOR} = {start}; iw_ds_record = 0;
while (iw_ds_record < {count}) {{
    {header}
    {"".join(fill)}
    iw_ds_record += 1;
}}
"""
    return save, restore, f"ds_map_destroy({DS_REMAP});"


def path_restore():
    path = "iw_vm_path_index"
    pos = "iw_vm_path_position"
    scale = "iw_vm_path_scale"
    angle = "iw_vm_path_orientation"
    # Infer the relative path origin from the saved position and path transform.
    return f"""
{" ".join(take("iw_vm_" + name) for name in PATH_FIELDS)}
if ({path} != -1 && path_exists({path})) {{
    iw_vm_path_dx = path_get_x({path}, {pos}) - path_get_x({path}, 0);
    iw_vm_path_dy = path_get_y({path}, {pos}) - path_get_y({path}, 0);
    x = iw_vm_x - {scale} * (iw_vm_path_dx * dcos({angle}) + iw_vm_path_dy * dsin({angle}));
    y = iw_vm_y - {scale} * (iw_vm_path_dy * dcos({angle}) - iw_vm_path_dx * dsin({angle}));
    path_start({path}, iw_vm_path_speed, iw_vm_path_endaction, false);
    x = iw_vm_x; y = iw_vm_y;
}} else if (path_index != -1) path_end();
{" ".join(f"{name} = iw_vm_{name};" for name in PATH_FIELDS[1:])}
"""


def remap(source, dest, modern=False):
    numeric = [f"is_real({dest})"]
    if modern:
        numeric.extend((f"is_int32({dest})", f"is_int64({dest})"))
    condition = " || ".join(numeric)
    return f"""
{dest} = {source};
if ({condition}) {{
    if ({dest} >= 100000 && ds_map_exists({IDS}, {dest})) {dest} = ds_map_find_value({IDS}, {dest});
}}
"""


def primitive(value, typed_values, has_bool):
    types = ["is_real", "is_string"]
    if typed_values:
        if has_bool:
            types.append("is_bool")
        types.extend(("is_int32", "is_int64"))
    return " || ".join(f"{kind}({value})" for kind in types)


def add_value(value, typed_values, has_bool):
    return f"""
{V} = {value};
if ({primitive(V, typed_values, has_bool)}) {{ {add(1)} {add(V)} }}
else {add(0)}
"""


def read_value(modern):
    return f"""
{take("iw_vm_type")}
{V} = 0;
if (iw_vm_type) {{
    {take("iw_vm_cell")}
    {remap("iw_vm_cell", V, modern)}
}}
"""


def variable_value(name, get, put, exists, modern, typed_values, *, has_bool, has_array_create=False,
                   ds_types=(), ds_field=None, discard=False):
    """Serialize one scalar or up to two dimensions of primitive array cells."""
    raw, rows, width = "iw_vm_raw", "iw_vm_rows", "iw_vm_width"
    r, c = "iw_vm_r", "iw_vm_c"
    if modern:
        item = f"array_get({raw}, {r})"
        nested = f"""
iw_vm_row = {item};
if (is_array(iw_vm_row)) {{
    {width} = array_length(iw_vm_row); {add(width)}
    {c} = 0;
    while ({c} < {width}) {{
        {add_value(f"array_get(iw_vm_row, {c})", typed_values, has_bool)}
        {c} += 1;
    }}
}} else {{ {add(-1)} {add_value('iw_vm_row', typed_values, has_bool)} }}
"""
        shape = f"{rows} = array_length({raw});"
        make = f"{raw} = array_create({rows});"
        load_row = f"""
if ({width} < 0) {{
    {read_value(modern)}
    array_set({raw}, {r}, {V});
}} else {{
    iw_vm_row = array_create({width});
    {c} = 0;
    while ({c} < {width}) {{
        {read_value(modern)}
        array_set(iw_vm_row, {c}, {V}); {c} += 1;
    }}
    array_set({raw}, {r}, iw_vm_row);
}}
"""
        finish = put(raw)
    else:
        index = f"{r} * 32000 + {c}"
        nested = f"""
if ({rows} == 1) {width} = array_length_1d({raw}); else {width} = array_length_2d({raw}, {r});
{add(width)}
{c} = 0;
while ({c} < {width}) {{
    {add_value(f'{raw}[{index}]', typed_values, has_bool)}
    {c} += 1;
}}
"""
        shape = f"{rows} = max(1, array_height_2d({raw}));"
        reset = put("0")
        make = f"if ({rows} != 1) {{ {reset} }}"
        if has_array_create:
            empty = put("array_create(0)")
        else:
            empty = f"if ({exists}) {{ if (!is_array({get})) {{ {reset} }} }} else {{ {reset} }}"
        load_row = f"""
if ({rows} == 1) {{
    if ({width} == 0) {{ {empty} }} else {{ {reset} }}
}}
{c} = 0;
while ({c} < {width}) {{
    {read_value(modern)}
    {"" if discard else f"{name}[{index}] = {V};"} {c} += 1;
}}
"""
        finish = ""
    kind = "iw_ds_var_kind"
    token = ds_key(kind, V)
    ds_check = ds_write = ds_load = ""
    if ds_types:
        tests = " || ".join(
            f"({kind} == {tag} && ds_map_exists({ds_registry(DS_KINDS[tag])}, {raw}))"
            for tag in ds_types
        )
        ds_check = f"""
{kind} = 0;
if (ds_map_exists({DS_FIELDS}, {ds_field})) {{
    if (is_real({raw}){" || is_int32(" + raw + ") || is_int64(" + raw + ")" if typed_values else ""})
        {kind} = ds_map_find_value({DS_FIELDS}, {ds_field});
}}
"""
        ds_write = f"else if ({tests}) {{ {add(-3)} {add(kind)} {add(raw)} }}"
        ds_load = f"""
if ({rows} == -3) {{
    {take(kind)} {take(V)}
    if ({FORMAT} >= 5) {{ if (ds_map_exists({DS_REMAP}, {token})) {{
        {V} = ds_map_find_value({DS_REMAP}, {token});
        ds_map_replace({DS_FIELDS}, {ds_field}, {kind});
    }} }}
    {put(V)}
}} else
"""
    save = f"""
if ({exists}) {{
    {raw} = {get};
    {ds_check}
    if (is_array({raw})) {{
        {shape}
        {add(rows)}
        {r} = 0;
        while ({r} < {rows}) {{
            {nested}
            {r} += 1;
        }}
    }}
    {ds_write}
    else if ({primitive(raw, typed_values, has_bool)}) {{ {add(-1)} {add(raw)} }}
    else {add(-2)}
}} else {add(-2)}
"""
    load = f"""
{take(rows)}
{ds_load}
if ({rows} == -1) {{
    {take("iw_vm_cell")}
    {remap("iw_vm_cell", V, modern)}
    {put(V)}
}} else if ({rows} >= 0) {{
    {make}
    {r} = 0;
    while ({r} < {rows}) {{
        {take(width)}
        {load_row}
        {r} += 1;
    }}
    {finish}
}}
"""
    return save, load


def static_values(names, scope, early, modern, typed_values, *, has_bool=True, has_array_create=False,
                  assets=(), ds_types=()):
    saves, loads = [], []
    for name in names:
        target = f"global.{name}" if scope == GLOBAL else name
        quoted = json.dumps(name)
        exists = presence(scope, name) if early else (
            f"variable_global_exists({quoted})" if scope == GLOBAL
            else f"variable_instance_exists(id, {quoted})"
        )
        discard = name in assets
        if discard:
            exists = "false"

        def put(value):
            return "" if discard else f"{target} = {value}; " + (mark(scope, name) if early else "")

        save, load = variable_value(target, target, put, exists, modern, typed_values,
                                    has_bool=has_bool, has_array_create=has_array_create,
                                    ds_types=ds_types, ds_field=field_key(scope, name), discard=discard)
        saves.append(save)
        loads.append(load)
    return "\n".join(saves), "\n".join(loads)


def dynamic_values(scope, *, assets=(), ds_types=()):
    source = "id" if scope == SELF else "-5"
    name = "iw_vm_var"
    filtering = " && ".join(
        [f'{name} != {json.dumps(builtin)}' for builtin in sorted(BUILTIN_VARS)]
        + [f'string_copy({name}, 1, 5) != "__iw_"', f'string_copy({name}, 1, 4) != "phy_"']
    )
    if assets:
        filtering += f" && !ds_map_exists({ASSETS}, {name})"
    get = f"variable_instance_get(id, {name})" if scope == SELF else f"variable_global_get({name})"
    def put(value):
        setter = (f"variable_instance_set(id, {name}, {value});" if scope == SELF
                  else f"variable_global_set({name}, {value});")
        return f"if ({filtering}) {{ {setter} }}"
    key = name if scope == GLOBAL else f'string(id) + ":" + {name}'
    save, load = variable_value(name, get, put, "true", True, True, has_bool=True,
                                ds_types=ds_types, ds_field=key)
    return f"""
iw_vm_names = variable_instance_get_names({source});
iw_vm_var_i = 0;
while (iw_vm_var_i < array_length(iw_vm_names)) {{
    {name} = array_get(iw_vm_names, iw_vm_var_i);
    if ({filtering} && {name} != "") {{
        {add(name)}
        {save}
    }}
    iw_vm_var_i += 1;
}}
{add('""')}
""", f"""
{take(name)}
while ({name} != "") {{
    {load}
    {take(name)}
}}
"""


def view_values(gms2, modern):
    fields = PORT_FIELDS if gms2 else PORT_FIELDS + LEGACY_VIEW_FIELDS
    slots = [f"{name}[iw_vm_view]" for name in fields]
    save = "\n".join(add(slot) for slot in slots)
    load = "\n".join(take(slot) for slot in slots)
    if gms2:
        camera = "iw_vm_camera"
        save += f"""
{camera} = view_camera[iw_vm_view];
{add(f"{camera} >= 0")}
if ({camera} >= 0) {{
    {" ".join(add(f"camera_get_view_{name}({camera})") for name in ("x", "y", "width", "height", "angle", "target", "speed_x", "speed_y", "border_x", "border_y"))}
}}
"""
        load += f"""
{take("iw_vm_type")}
if (iw_vm_type) {{
    {" ".join(take(f"iw_vm_cam_{i}") for i in range(10))}
    {camera} = view_camera[iw_vm_view];
    if ({camera} >= 0) {{
        camera_set_view_pos({camera}, iw_vm_cam_0, iw_vm_cam_1);
        camera_set_view_size({camera}, iw_vm_cam_2, iw_vm_cam_3);
        camera_set_view_angle({camera}, iw_vm_cam_4);
        {remap("iw_vm_cam_5", V, modern)}
        camera_set_view_target({camera}, {V});
        camera_set_view_speed({camera}, iw_vm_cam_6, iw_vm_cam_7);
        camera_set_view_border({camera}, iw_vm_cam_8, iw_vm_cam_9);
    }}
}}
"""
    loop = "iw_vm_view = 0; while (iw_vm_view < 8) { %s iw_vm_view += 1; }"
    return loop % save, loop % load


AUDIO_PLAYS = {"audio_play_sound": 2, "audio_play_sound_at": 7, "audio_play_sound_on": 2}
AUDIO_GAIN_FUNCTIONS = {"audio_sound_get_gain", "audio_sound_gain"}
AUDIO_HANDLES = "global.__iw_snd_handles"
AUDIO_LOOPS = "global.__iw_snd_loops"
AUDIO_REMAP = "global.__iw_snd_remap"
AUDIO_FORMAT = "global.__iw_vm_audio_format"
AUDIO_STREAMS = "global.__iw_snd_streams"
AUDIO_STREAM_REMAP = "global.__iw_snd_stream_remap"
AUDIO_VOICES = "global.__iw_snd_voices"
AUDIO_VOICE_LOOPS = "global.__iw_snd_voice_loops"
AUDIO_PAUSED = "global.__iw_snd_tool_paused"


def extended_audio(functions):
    return (bool({"audio_create_stream", "audio_play_sound_on", "audio_is_paused"} & functions)
            or {"audio_sound_get_pitch", "audio_sound_pitch"} <= functions)


def live_audio(handle, functions):
    playing = f"audio_is_playing({handle})"
    if "audio_is_paused" in functions:
        return f"({playing} || audio_is_paused({handle}))"
    return playing


def audio_voice_loop(body):
    # Get the next key before the body can remove the current one.
    return f"""
iw_vm_voices_left = ds_map_size({AUDIO_VOICES});
if (iw_vm_voices_left > 0) iw_vm_voice = ds_map_find_first({AUDIO_VOICES});
while (iw_vm_voices_left > 0) {{
    iw_vm_voices_left -= 1;
    if (iw_vm_voices_left > 0) iw_vm_next_voice = ds_map_find_next({AUDIO_VOICES}, iw_vm_voice);
    {body}
    if (iw_vm_voices_left > 0) iw_vm_voice = iw_vm_next_voice;
}}
"""


def audio_layout(functions):
    legacy_position = {"audio_is_playing", "audio_sound_get_track_position"} <= functions
    legacy_gain = AUDIO_GAIN_FUNCTIONS <= functions
    has_history = f"{AUDIO_FORMAT} >= 3"
    has_position = f"{has_history} || {int(legacy_position)}"
    has_gain = f"{AUDIO_FORMAT} >= 2"
    history = bool({"audio_play_sound", "audio_play_sound_at"} & functions) or legacy_position or legacy_gain
    has_section = ("true" if legacy_position else
                   f"{AUDIO_FORMAT} >= 4 || ({int(history)} && {AUDIO_FORMAT} == 3) || "
                   f"({int(legacy_gain)} && {AUDIO_FORMAT} == 2)")
    return has_history, has_position, has_gain, has_section


def audio_values(sounds, functions):
    has_history, has_position, has_gain, has_section = audio_layout(functions)
    streams = "audio_create_stream" in functions
    has_pause = "audio_is_paused" in functions
    has_pitch = {"audio_sound_get_pitch", "audio_sound_pitch"} <= functions
    extended = extended_audio(functions)
    if not (AUDIO_PLAYS.keys() & functions or AUDIO_GAIN_FUNCTIONS <= functions
            or {"audio_is_playing", "audio_sound_get_track_position"} <= functions or extended):
        return "", ""
    save, load = [], []
    pitch = "audio_sound_get_pitch(iw_vm_audio)" if has_pitch else "1"
    paused = (f"audio_is_paused(iw_vm_audio) && !ds_map_exists({AUDIO_PAUSED}, iw_vm_audio)"
              if has_pause else "0")
    extra_save = f"{add(pitch)} {add(paused)}" if extended else ""
    extra_load = (f'iw_vm_paused = 0; '
                  f'if ({AUDIO_FORMAT} >= 4) {{ {take("iw_vm_pitch")} {take("iw_vm_paused")} }}'
                  if extended else "")
    restore_pitch = (f"if ({AUDIO_FORMAT} >= 4) audio_sound_pitch(iw_vm_audio, iw_vm_pitch);"
                     if has_pitch else "")
    resume = "audio_resume_sound(iw_vm_audio);"
    pause_or_resume = (f"if ({AUDIO_FORMAT} >= 4 && iw_vm_paused) audio_pause_sound(iw_vm_audio); "
                       f"else {resume}" if has_pause else "")
    restore_voice = (f"ds_map_replace({AUDIO_VOICES}, iw_vm_audio, iw_vm_sound);" if streams or has_pause else "")
    # Flatten aliases when a voice is replaced, including aliases of a voice
    # created by a previous load of the same slot.
    remap_voice = f"""
if (iw_vm_old_audio >= 100000 && iw_vm_old_audio != iw_vm_audio) {{
    iw_vm_previous_audio = iw_vm_old_audio;
    if (ds_map_exists({AUDIO_REMAP}, iw_vm_old_audio)) {{
        iw_vm_previous_audio = ds_map_find_value({AUDIO_REMAP}, iw_vm_old_audio);
    }}
    ds_map_delete({AUDIO_REMAP}, iw_vm_audio);
    iw_vm_alias_count = ds_map_size({AUDIO_REMAP});
    if (iw_vm_alias_count > 0) iw_vm_alias = ds_map_find_first({AUDIO_REMAP});
    while (iw_vm_alias_count > 0) {{
        iw_vm_target = ds_map_find_value({AUDIO_REMAP}, iw_vm_alias);
        if (iw_vm_target == iw_vm_previous_audio || iw_vm_target == iw_vm_old_audio) {{
            ds_map_replace({AUDIO_REMAP}, iw_vm_alias, iw_vm_audio);
        }}
        iw_vm_alias_count -= 1;
        if (iw_vm_alias_count > 0) iw_vm_alias = ds_map_find_next({AUDIO_REMAP}, iw_vm_alias);
    }}
    if (iw_vm_previous_audio != iw_vm_audio) ds_map_replace({AUDIO_REMAP}, iw_vm_previous_audio, iw_vm_audio);
    ds_map_replace({AUDIO_REMAP}, iw_vm_old_audio, iw_vm_audio);
}}
"""
    for sound in sounds:
        playing = live_audio(sound, functions)
        current = f"""
iw_vm_current = 0;
if (variable_global_exists("currentMusic") && variable_global_exists("currentMusicID")) {{
    iw_vm_current = (global.currentMusicID == {sound});
}}
"""
        tracked = f"""
if (iw_vm_audio < 100000 && ds_map_exists({AUDIO_HANDLES}, {sound})) {{
    iw_vm_candidate = ds_map_find_value({AUDIO_HANDLES}, {sound});
    if ({live_audio("iw_vm_candidate", functions)}) iw_vm_audio = iw_vm_candidate;
}}
if (iw_vm_audio < 100000 && iw_vm_current) {{
    if (global.currentMusic >= 100000) {{
        if ({live_audio("global.currentMusic", functions)}) iw_vm_audio = global.currentMusic;
    }}
}}
"""
        save.append(f"""
iw_vm_type = {playing};
{add("iw_vm_type")}
if (iw_vm_type) {{
    {current}
    iw_vm_audio = {sound};
    {tracked}
    iw_vm_loop = true;
    if (ds_map_exists({AUDIO_LOOPS}, {sound})) iw_vm_loop = ds_map_find_value({AUDIO_LOOPS}, {sound});
    {add("iw_vm_audio")} {add("iw_vm_loop")}
    {add("audio_sound_get_track_position(iw_vm_audio)")}
    {add("audio_sound_get_gain(iw_vm_audio)")}
    {extra_save}
}}
""")
        load.append(f"""
{take("iw_vm_type")}
if (iw_vm_type) {{
    iw_vm_old_audio = -1;
    iw_vm_loop = true;
    if ({has_history}) {{ {take("iw_vm_old_audio")} {take("iw_vm_loop")} }}
    if ({has_position}) {{ {take(V)} }}
    if ({has_gain}) {{ {take("iw_vm_gain")} }}
    {extra_load}
    {current}
    iw_vm_audio = -1;
    if (iw_vm_old_audio >= 100000) {{
        if ({live_audio("iw_vm_old_audio", functions)}) iw_vm_audio = iw_vm_old_audio;
    }}
    {tracked}
    if (iw_vm_audio < 100000) {{
        audio_stop_sound({sound});
        iw_vm_audio = audio_play_sound({sound}, 0, iw_vm_loop);
        if (iw_vm_audio >= 100000) ds_map_replace({AUDIO_LOOPS}, {sound}, iw_vm_loop);
    }}
    if (iw_vm_audio >= 100000) {{
        {resume if not has_pause else ""}
        if ({has_position}) audio_sound_set_track_position(iw_vm_audio, {V});
        if ({has_gain}) audio_sound_gain(iw_vm_audio, iw_vm_gain, 0);
        {restore_pitch}
        {pause_or_resume}
        ds_map_replace({AUDIO_HANDLES}, {sound}, iw_vm_audio);
        iw_vm_sound = {sound};
        {restore_voice}
        if (iw_vm_current) global.currentMusic = iw_vm_audio;
        {remap_voice}
    }}
}} else if ({playing}) audio_stop_sound({sound});
""")
    restore = f"if ({has_section}) {{ " + "\n".join(load) + " }" if load else ""
    if streams:
        voice_alive = live_audio("iw_vm_voice", functions)
        save.append(f"""
iw_vm_stream_count_at = ds_list_size({LIST});
iw_vm_stream_count = 0;
{add(0)}
{audio_voice_loop(f"""
iw_vm_sound = ds_map_find_value({AUDIO_VOICES}, iw_vm_voice);
if ({voice_alive}) {{
    if (ds_map_exists({AUDIO_STREAMS}, iw_vm_sound)) {{
        iw_vm_audio = iw_vm_voice;
        {add("iw_vm_sound")}
        {add(f"ds_map_find_value({AUDIO_STREAMS}, iw_vm_sound)")}
        {add("iw_vm_audio")}
        {add(f"ds_map_find_value({AUDIO_VOICE_LOOPS}, iw_vm_audio)")}
        {add("audio_sound_get_track_position(iw_vm_audio)")}
        {add("audio_sound_get_gain(iw_vm_audio)")}
        {extra_save}
        iw_vm_stream_count += 1;
    }}
}} else {{
    ds_map_delete({AUDIO_VOICES}, iw_vm_voice);
    ds_map_delete({AUDIO_VOICE_LOOPS}, iw_vm_voice);
}}
""")}
ds_list_replace({LIST}, iw_vm_stream_count_at, iw_vm_stream_count);
""")
        restore += f"""
if ({AUDIO_FORMAT} >= 4) {{
    {audio_voice_loop(f"""
    iw_vm_sound = ds_map_find_value({AUDIO_VOICES}, iw_vm_voice);
    if (ds_map_exists({AUDIO_STREAMS}, iw_vm_sound)) {{
        if ({voice_alive}) audio_stop_sound(iw_vm_voice);
        ds_map_delete({AUDIO_VOICES}, iw_vm_voice);
        ds_map_delete({AUDIO_VOICE_LOOPS}, iw_vm_voice);
    }}
    """)}
    {take("iw_vm_stream_count")}
    while (iw_vm_stream_count > 0) {{
        {take("iw_vm_old_stream")} {take("iw_vm_filename")} {take("iw_vm_old_audio")}
        {take("iw_vm_loop")} {take(V)} {take("iw_vm_gain")} {extra_load}
        iw_vm_sound = iw_vm_old_stream;
        if (ds_map_exists({AUDIO_STREAM_REMAP}, iw_vm_sound)) {{
            iw_vm_sound = ds_map_find_value({AUDIO_STREAM_REMAP}, iw_vm_sound);
        }}
        iw_vm_stream_live = 0;
        if (ds_map_exists({AUDIO_STREAMS}, iw_vm_sound)) {{
            iw_vm_stream_live = ds_map_find_value({AUDIO_STREAMS}, iw_vm_sound) == iw_vm_filename;
        }}
        if (!iw_vm_stream_live) {{
            iw_vm_sound = audio_create_stream(iw_vm_filename);
            if (iw_vm_sound >= 0) {{
                ds_map_delete({AUDIO_STREAM_REMAP}, iw_vm_sound);
                ds_map_replace({AUDIO_STREAMS}, iw_vm_sound, iw_vm_filename);
            }}
        }}
        if (iw_vm_sound >= 0) {{
            if (iw_vm_sound != iw_vm_old_stream) ds_map_replace({AUDIO_STREAM_REMAP}, iw_vm_old_stream, iw_vm_sound);
            iw_vm_audio = audio_play_sound(iw_vm_sound, 0, iw_vm_loop);
            if (iw_vm_audio >= 100000) {{
                audio_sound_set_track_position(iw_vm_audio, {V});
                audio_sound_gain(iw_vm_audio, iw_vm_gain, 0);
                {restore_pitch}
                {pause_or_resume}
                {restore_voice}
                ds_map_replace({AUDIO_VOICE_LOOPS}, iw_vm_audio, iw_vm_loop);
                {remap_voice}
            }}
        }}
        iw_vm_stream_count -= 1;
    }}
}}
"""
    return "\n".join(save), restore


PAUSE_ACTIONS = ("save", "load", "fresh_trial", "rename", "delete")


SHADER_BLOCK = re.compile(
    r"^shader_set\((\d+)\);\n"
    r"((?:shader_set_uniform_[fi]\([^\n]+\);\n)+)shader_reset\(\);$", re.MULTILINE)
SHADER_HANDLE = re.compile(r'^(\w+) = shader_get_uniform\((\d+), ("(?:[^"\\]|\\.)*")\);$', re.MULTILINE)
SHADER_WRITE = re.compile(r"shader_set_uniform_[fi]\((\w+)((?:, -?\d+(?:\.\d+)?)+)\);")


def shader_initializers(form, project):
    """Replay constant shader setup skipped when snapshot instances suppress Create."""
    replay = []
    for obj in project.objects:
        for event in obj.events:
            if (event.kind, event.subtype) != (0, 0):
                continue
            for action in event.actions:
                if not 0 <= action.code_id < len(form.codes):
                    continue
                code = form.codes[action.code_id]
                if not code or not any(
                    ins.opcode == 0xD9 and (ref := form.references.get(ins.address)) and ref.name == "shader_set"
                    for ins in code.instructions
                ):
                    continue
                if any(ins.opcode in BRANCHES | {0x9C, 0x9D} for ins in code.instructions[:-1]):
                    continue
                source = decompile(code, form.references, form.strings)
                for block in SHADER_BLOCK.finditer(source):
                    shader, body = block.groups()
                    handles = {m[1]: m[0] for m in SHADER_HANDLE.finditer(source, 0, block.start())
                               if m[2] == shader and allowed(m[1])}
                    writes = [SHADER_WRITE.fullmatch(line) for line in body.splitlines()]
                    if not all(write and write[1] in handles for write in writes):
                        continue
                    setup = "\n".join(handles.values())
                    replay.append(f"if (object_index == {obj.index}) {{\n{setup}\n{block[0]}\n}}")
    return "\n".join(replay)


def pause_audio(form, resume=False):
    functions = {ref.name for ref in form.functions}
    if "audio_is_paused" in functions:
        if resume:
            return f"""
var iw_vm_voice, iw_vm_voices_left;
iw_vm_voices_left = ds_map_size({AUDIO_PAUSED});
if (iw_vm_voices_left > 0) iw_vm_voice = ds_map_find_first({AUDIO_PAUSED});
while (iw_vm_voices_left > 0) {{
    if (audio_is_paused(iw_vm_voice)) audio_resume_sound(iw_vm_voice);
    iw_vm_voices_left -= 1;
    if (iw_vm_voices_left > 0) iw_vm_voice = ds_map_find_next({AUDIO_PAUSED}, iw_vm_voice);
}}
ds_map_clear({AUDIO_PAUSED});
"""
        cleanup = (f"ds_map_delete({AUDIO_VOICE_LOOPS}, iw_vm_voice);"
                   if "audio_create_stream" in functions else "")
        return "var iw_vm_voice, iw_vm_voices_left, iw_vm_next_voice;\n" + audio_voice_loop(f"""
if (!audio_is_paused(iw_vm_voice)) {{
    if (audio_is_playing(iw_vm_voice)) {{
        audio_pause_sound(iw_vm_voice);
        ds_map_replace({AUDIO_PAUSED}, iw_vm_voice, 1);
    }} else {{
        ds_map_delete({AUDIO_VOICES}, iw_vm_voice);
        {cleanup}
    }}
}}
""")
    if {"audio_pause_all", "audio_resume_all"} <= functions:
        return "audio_resume_all();" if resume else "audio_pause_all();"
    return ""


PAUSE_ACTIVATE = """
var iw_pause_i;
iw_pause_i = 0;
while (iw_pause_i < ds_list_size(__iw_pause_ids)) {
    instance_activate_object(ds_list_find_value(__iw_pause_ids, iw_pause_i));
    iw_pause_i += 1;
}
"""


def pause_release(form):
    return f"""
if (__iw_pause_frame >= 0) sprite_delete(__iw_pause_frame);
__iw_pause_frame = -1;
__iw_pause_toggle = 0;
ds_list_clear(__iw_pause_ids);
global.__iw_paused = 0;
{pause_audio(form, resume=True)}
"""


def pause_prepare(gui, *, inputs=InputSettings()):
    # Activation takes effect at the end of an event. Start in Draw GUI Begin
    # so the active instances are visible to the snapshot in Draw GUI End.
    keep = " ".join(f"__iw_pause_{name} = iw_{name};" for name in PAUSE_ACTIONS)
    return f"""
if (!global.__iw_paused) exit;
var iw_save, iw_load, iw_fresh_trial, iw_rename, iw_delete, iw_mx, iw_my;
{slot_actions(gui, inputs=inputs)}
{keep}
__iw_pause_thawed = iw_save || iw_load || __iw_pause_toggle;
if (__iw_pause_thawed) {{ {PAUSE_ACTIVATE} }}
"""


def pause_draw():
    return """
if (global.__iw_paused) {
    if (__iw_pause_frame >= 0) {
        var iw_pause_w, iw_pause_h, iw_pause_gui_w, iw_pause_gui_h, iw_pause_scale;
        iw_pause_w = sprite_get_width(__iw_pause_frame);
        iw_pause_h = sprite_get_height(__iw_pause_frame);
        iw_pause_gui_w = display_get_gui_width();
        iw_pause_gui_h = display_get_gui_height();
        iw_pause_scale = min(iw_pause_gui_w / iw_pause_w, iw_pause_gui_h / iw_pause_h);
        iw_pause_w = iw_pause_w * iw_pause_scale;
        iw_pause_h = iw_pause_h * iw_pause_scale;
        draw_sprite_stretched_ext(__iw_pause_frame, 0,
                                   (iw_pause_gui_w - iw_pause_w) / 2, (iw_pause_gui_h - iw_pause_h) / 2,
                                   iw_pause_w, iw_pause_h, c_white, 1);
    }
    draw_set_font(-1); draw_set_halign(0); draw_set_valign(0);
    draw_set_alpha(1); draw_set_color(c_white);
    draw_text(8, 8, "PAUSED");
}
"""


def fit_default_window():
    return """
if (__iw_window_fit_at >= 0) {
    if (window_get_fullscreen()) __iw_window_fit_at = -1;
    else {
        var iw_bw, iw_bh, iw_native_w, iw_native_h, iw_dw, iw_dh, iw_scale, iw_tw, iw_th;
        iw_bw = window_get_width(); iw_bh = window_get_height();
        // Let the runner present frames and finish native room-start setup first.
        if (__iw_window_fit_at == 0) {
            __iw_window_fit_at = current_time + 250;
            __iw_window_fit_room = room;
            __iw_window_fit_width = iw_bw; __iw_window_fit_height = iw_bh;
        }
        if (__iw_window_fit_room == room &&
            (iw_bw != __iw_window_fit_width || iw_bh != __iw_window_fit_height)) {
            __iw_window_fit_at = -1;
        }
        if (__iw_window_fit_at > 0 && current_time >= __iw_window_fit_at) {
            __iw_window_fit_at = -1;
            iw_native_w = room_width; iw_native_h = room_height;
            if (surface_exists(application_surface)) {
                iw_native_w = surface_get_width(application_surface);
                iw_native_h = surface_get_height(application_surface);
            }
            if (iw_bw > 0 && iw_bh > 0 &&
                abs(iw_bw - iw_native_w) <= 1 && abs(iw_bh - iw_native_h) <= 1) {
                iw_dw = display_get_width(); iw_dh = display_get_height();
                iw_scale = min(floor(iw_dw * 0.78) / iw_bw, floor(iw_dh * 0.74) / iw_bh);
                if (iw_scale > 1.05) {
                    // Prefer an exact integer-pixel aspect ratio when it fits near the target.
                    var iw_factor, iw_divisor, iw_remainder, iw_exact;
                    iw_factor = iw_bw; iw_divisor = iw_bh;
                    while (iw_divisor > 0) {
                        iw_remainder = iw_factor mod iw_divisor;
                        iw_factor = iw_divisor; iw_divisor = iw_remainder;
                    }
                    iw_exact = floor(iw_scale * iw_factor) / iw_factor;
                    if (iw_exact >= iw_scale * 0.99 && iw_exact > 1.05) iw_scale = iw_exact;
                    iw_tw = round(iw_bw * iw_scale); iw_th = round(iw_bh * iw_scale);
                    window_set_size(iw_tw, iw_th);
                    window_set_position(floor((iw_dw - iw_tw) / 2), floor((iw_dh - iw_th) / 2));
                }
            }
        }
    }
}
"""


def validate_payload(names, *, dynamic, modern, typed, gms2, sounds, functions, audio,
                     legacy_names, ds_types):
    """Walk the saved layout without allocating arrays or changing game state."""
    cursor, valid, limit = CURSOR, "iw_vm_valid", "iw_vm_payload_size"
    rows, width = "iw_vm_rows", "iw_vm_width"
    row, col, value = "iw_vm_r", "iw_vm_c", "iw_vm_cell"

    has_bool = gms2 or "is_bool" in functions
    types = ["is_real"]
    if typed:
        if has_bool:
            types.append("is_bool")
        types.extend(("is_int32", "is_int64"))

    def number(item):
        return "(" + " || ".join(f"{kind}({item})" for kind in types) + ")"

    def read(dest, test, default="0"):
        return f"""
if ({valid}) {{
    {valid} = {cursor} < {limit};
    if ({valid}) {{
        {take(dest)}
        {valid} = {test};
    }}
}}
if (!{valid}) {dest} = {default};
"""

    def fixed(count):
        return f"""
iw_vm_field_end = {cursor} + {count};
{valid} = {valid} && iw_vm_field_end <= {limit};
while ({valid} && {cursor} < iw_vm_field_end) {{
    {take("iw_vm_field")}
    {valid} = {number("iw_vm_field")};
}}
"""

    def flag(dest):
        return read(dest, f"!is_string({dest}) && ({dest} == 0 || {dest} == 1)")

    def integer(dest, minimum, maximum):
        return read(dest, number(dest)) + f"""
if ({valid}) {valid} = floor({dest}) == {dest} && {dest} >= {minimum} && {dest} <= {maximum};
"""

    cell = read(value, primitive(value, typed, has_bool))

    def handle_type(name, *, plain=False, kinds=ds_types):
        checks = ([f"{name} == 0"] if plain else []) + [f"{name} == {kind}" for kind in kinds]
        return read(name, f"{number(name)} && ({' || '.join(checks) or 'false'})")

    ds_handle = integer(value, 0, 2147483647)
    ds_row = (f"if ({rows} == -3) {{ {handle_type('iw_ds_var_kind')} {ds_handle} }}"
              if ds_types else "")
    min_rows = "iw_vm_min_rows" if ds_types else "-2"
    row_bounds = f"iw_vm_min_rows = -2; if ({FORMAT} >= 5) iw_vm_min_rows = -3;" if ds_types else ""
    value_layout = f"""
{integer(rows, min_rows, f"{limit} - {cursor}")}
if ({valid}) {{
    {ds_row}
    if ({rows} == -1) {{ {cell} }}
    {row} = 0;
    while ({valid} && {row} < {rows}) {{
        {integer(width, -1 if modern else 0, f"{limit} - {cursor}")}
        if ({valid}) {{
            {col} = 0;
            while ({valid} && ({width} == -1 || {col} < {width})) {{
                {flag("iw_vm_type")}
                if ({valid} && iw_vm_type) {{ {cell} }}
                {col} += 1;
                if ({width} == -1) {width} = 0;
            }}
        }}
        {row} += 1;
    }}
}}
"""

    def variables_layout(scope):
        if not dynamic:
            count, legacy_count = len(names[scope]), len(legacy_names[scope])
            if not (count or legacy_count):
                return ""
            return f"""
iw_vm_var_i = 0;
iw_vm_var_limit = {count};
if ({FORMAT} < 5) iw_vm_var_limit = {legacy_count};
while ({valid} && iw_vm_var_i < iw_vm_var_limit) {{
    {value_layout}
    iw_vm_var_i += 1;
}}
"""
        name = read("iw_vm_var", "is_string(iw_vm_var)", '""')
        return f"""
{name}
while ({valid} && iw_vm_var != "") {{
    {value_layout}
    {name}
}}
"""

    audio_layout_check = ""
    if audio:
        history, position, gain, section = audio_layout(functions)
        extra = (f"if ({AUDIO_FORMAT} >= 4) {{ {fixed(2)} }}" if extended_audio(functions) else "")
        audio_layout_check = f"""
if ({section}) {{
    {len(sounds) * f"""
    {flag("iw_vm_type")}
    if ({valid} && iw_vm_type) {{
        if ({history}) {{ {fixed(2)} }}
        if ({position}) {{ {fixed(1)} }}
        if ({gain}) {{ {fixed(1)} }}
        {extra}
    }}
    """}
}}
"""
        if "audio_create_stream" in functions:
            audio_layout_check += f"""
if ({AUDIO_FORMAT} >= 4) {{
    {integer("iw_vm_stream_count", 0, f"({limit} - {cursor}) div 8")}
    while ({valid} && iw_vm_stream_count > 0) {{
        {fixed(1)}
        {read("iw_vm_filename", 'is_string(iw_vm_filename)')}
        {fixed(6)}
        iw_vm_stream_count -= 1;
    }}
}}
"""
    views = fixed(8 * (len(PORT_FIELDS) + len(LEGACY_VIEW_FIELDS)))
    if gms2:
        views = f"""
iw_vm_view = 0;
while ({valid} && iw_vm_view < 8) {{
    {fixed(len(PORT_FIELDS))}
    {flag("iw_vm_type")}
    if ({valid} && iw_vm_type) {{ {fixed(10)} }}
    iw_vm_view += 1;
}}
"""
    record_checks = ""
    for kind in ds_types:
        stride = 3 if kind == 1 else 2
        shape = ("iw_ds_h == 1" if kind != 5 else "iw_ds_h <= 2147483647")
        dims = f"iw_ds_w * iw_ds_h <= ({limit} - {cursor}) div {stride}"
        record_checks += f"""
if (iw_ds_kind == {kind}) {{
    {valid} = {valid} && ({shape}) && ({dims});
    iw_ds_left = iw_ds_w * iw_ds_h;
    while ({valid} && iw_ds_left > 0) {{
        {cell if kind == 1 else ""}
        {handle_type("iw_ds_child", plain=True, kinds=() if kind == 5 else tuple(k for k in ds_types if k != 5))}
        if (iw_ds_child == 0) {{ {cell} }} else {{ {ds_handle} }}
        iw_ds_left -= 1;
    }}
}}
"""
    return f"""
{row_bounds}
if ({FORMAT} >= 5) {{
    {integer("iw_ds_count", 0, f"({limit} - {cursor}) div 4" if ds_types else "0")}
    while ({valid} && iw_ds_count > 0) {{
        {handle_type("iw_ds_kind")}
        {ds_handle}
        {integer("iw_ds_w", 0, 2147483647)}
        {integer("iw_ds_h", 0, 2147483647)}
        {record_checks}
        iw_ds_count -= 1;
    }}
}}
{fixed(len(WORLD_FIELDS))}
{variables_layout(GLOBAL)}
{INDEX} = 0;
while ({valid} && {INDEX} < iw_vm_count) {{
    {fixed(len(INSTANCE_FIELDS) + len(PATH_FIELDS) + len(ALARM_FIELDS))}
    {variables_layout(SELF)}
    {INDEX} += 1;
}}
{views}
{audio_layout_check}
{valid} = {valid} && {cursor} == {limit};
"""


def frame_code(form, project, controller, identity, early, names, players, gui, *,
               inputs=InputSettings(), pause_key=DEFAULT_PAUSE_KEY, shaders="", legacy_names=None, assets=(), ds_types=()):
    gms2 = form.version[0] >= 2
    modern = form.version >= (2, 3)
    functions = {ref.name for ref in form.functions}
    dynamic = modern and "variable_instance_get_names" in functions
    # The BC14 runner has no predicates for the newer VM value tags.
    typed_values = form.bytecode >= 15
    has_bool = gms2 or "is_bool" in functions
    has_array_create = "array_create" in functions
    legacy_names = names if legacy_names is None else legacy_names

    def field_layout(scope):
        if dynamic:
            return dynamic_values(scope, assets=assets, ds_types=ds_types)
        options = dict(has_bool=has_bool, has_array_create=has_array_create, assets=assets)
        save, load = static_values(names[scope], scope, early, modern, typed_values,
                                   ds_types=ds_types, **options)
        if ds_types or names[scope] != legacy_names[scope]:
            _, legacy_load = static_values(legacy_names[scope], scope, early, modern, typed_values, **options)
            load = f"if ({FORMAT} >= 5) {{ {load} }} else {{ {legacy_load} }}"
        return save, load

    own_save, own_load = field_layout(SELF)
    global_save, global_load = field_layout(GLOBAL)
    ds_save, ds_load, ds_release = ds_record_code(ds_types, functions, typed_values, has_bool, form.version)
    numeric_types = ("is_real", "is_int32", "is_int64") if typed_values else ("is_real",)

    def numeric(value):
        return "(" + " || ".join(f"{kind}({value})" for kind in numeric_types) + ")"

    view_save, view_load = view_values(gms2, modern)
    sounds = project.metadata["sounds"]
    audio_save, audio_load = audio_values(sounds, functions)
    headers = [f"IWGMVM{version}-{identity:08x}" for version in range(1, 6)]
    prefix = headers[-1]
    valid_header = " || ".join(f'iw_vm_header == "{header}"' for header in headers)
    audio_format = f"{AUDIO_FORMAT} = {FORMAT}; if ({FORMAT} == 5) {AUDIO_FORMAT} = {4 if extended_audio(functions) else 3};" if audio_load else ""
    known_prefixes = " || ".join(
        f'string_copy(iw_vm_header, 1, 8) == "IWGMVM{version}-"' for version in range(1, 6)
    )
    validate = validate_payload(names, dynamic=dynamic, modern=modern, typed=typed_values,
                                gms2=gms2, sounds=sounds, functions=functions, audio=bool(audio_load),
                                legacy_names=legacy_names, ds_types=ds_types)
    release = (f"if (global.__iw_paused) {{ {pause_release(form)} }}\n__iw_pause_toggle = 0;"
               if pause_key else "")
    obj = controller.object_id
    create = ("instance_create_depth(iw_vm_x, iw_vm_y, iw_vm_depth, iw_vm_obj)" if gms2 else
              "instance_create(iw_vm_x, iw_vm_y, iw_vm_obj)")
    instance = "iw_vm_instance"
    world_save = " ".join(add(name) for name in WORLD_FIELDS)
    world_load = " ".join(take(name) for name in WORLD_FIELDS)
    instance_save = " ".join(add(name) for name in INSTANCE_FIELDS + PATH_FIELDS + ALARM_FIELDS)
    instance_load = " ".join(take(name) for name in INSTANCE_FIELDS)
    instance_load += "\n" + path_restore() + " ".join(take(name) for name in ALARM_FIELDS)
    capture_player = " ".join(f"with ({n}) {{ iw_vm_px = x; iw_vm_py = y; }}" for n in players)
    scratch = """
var iw_save, iw_load, iw_fresh_trial, iw_rename, iw_delete, iw_mx, iw_my, iw_path, iw_f, iw_i, iw_name;
var iw_vm_valid, iw_vm_hash, iw_vm_payload, iw_vm_header, iw_vm_px, iw_vm_py;
var iw_vm_index, iw_vm_instance, iw_vm_count, iw_vm_total, iw_vm_cursor;
var iw_vm_obj, iw_vm_old, iw_vm_x, iw_vm_y, iw_vm_depth, iw_vm_seed, iw_vm_room;
var iw_vm_value, iw_vm_cell, iw_vm_type, iw_vm_raw, iw_vm_rows, iw_vm_width, iw_vm_row, iw_vm_r, iw_vm_c;
var iw_vm_var, iw_vm_names, iw_vm_var_i, iw_vm_view, iw_vm_camera, iw_vm_audio, iw_vm_current, iw_vm_gain;
var iw_vm_old_audio, iw_vm_candidate, iw_vm_loop, iw_vm_previous_audio, iw_vm_alias_count, iw_vm_alias, iw_vm_target;
var iw_vm_cam_0, iw_vm_cam_1, iw_vm_cam_2, iw_vm_cam_3, iw_vm_cam_4;
var iw_vm_cam_5, iw_vm_cam_6, iw_vm_cam_7, iw_vm_cam_8, iw_vm_cam_9;
var iw_vm_path_index, iw_vm_path_position, iw_vm_path_positionprevious, iw_vm_path_speed;
var iw_vm_path_scale, iw_vm_path_orientation, iw_vm_path_endaction, iw_vm_path_dx, iw_vm_path_dy;
var iw_vm_pitch, iw_vm_paused, iw_vm_sound, iw_vm_stream_count_at, iw_vm_stream_count, iw_vm_stream_live;
var iw_vm_voice, iw_vm_voices_left, iw_vm_next_voice, iw_vm_old_stream, iw_vm_filename, iw_vm_payload_size;
var iw_vm_field, iw_vm_field_end, iw_vm_current_width, iw_vm_current_height, iw_vm_var_limit, iw_vm_min_rows;
var iw_ds_count, iw_ds_record, iw_ds_start, iw_ds_left, iw_ds_next, iw_ds_var_kind;
var iw_ds_kind, iw_ds_id, iw_ds_new, iw_ds_w, iw_ds_h, iw_ds_i, iw_ds_key, iw_ds_child, iw_ds_value;
"""

    # A single record keeps renames and Qt screenshot polling on the existing sN.txt path.
    png = slot_path("global.__iw_sl_slot", "png")
    preview = f"if (surface_exists(application_surface)) surface_save(application_surface, {png});"
    # Some runners leave the instance list stale during the Draw GUI pass
    # even though reactivated instances already support `with`.
    total = "iw_vm_total = instance_count;"
    current = f"{instance} = instance_id[{INDEX}];"
    if pause_key:
        total = "if (global.__iw_paused) iw_vm_total = ds_list_size(__iw_pause_ids); else " + total
        current = f"if (global.__iw_paused) {instance} = ds_list_find_value(__iw_pause_ids, {INDEX}); else " + current
    save = f"""
{LIST} = ds_list_create();
{add("room")} {add(0)} {add(0)}
{INDEX} = 0; iw_vm_count = 0; {total}
while ({INDEX} < iw_vm_total) {{
    {current}
    with ({instance}) {{
        if (object_index != {obj}) {{
            {add("id")} {add("object_index")} {add("x")} {add("y")} {add("depth")}
            iw_vm_count += 1;
        }}
    }}
    {INDEX} += 1;
}}
ds_list_replace({LIST}, 2, iw_vm_count);
{ds_save}
{world_save}
{global_save}
{INDEX} = 0;
while ({INDEX} < iw_vm_count) {{
    {instance} = {at(f"3 + {INDEX} * 5")};
    with ({instance}) {{ {instance_save} {own_save} }}
    {INDEX} += 1;
}}
{view_save}
{audio_save}
iw_vm_px = 0; iw_vm_py = 0; {capture_player}
if (!directory_exists("iw_sl")) directory_create("iw_sl");
iw_f = file_text_open_write(iw_path);
if (iw_f >= 0) {{
    iw_vm_seed = floor(random(2147483647)) + 1;
    random_set_seed(iw_vm_seed);
    ds_list_replace({LIST}, 1, iw_vm_seed);
    iw_vm_payload = ds_list_write({LIST});
    file_text_write_string(iw_f, iw_name); file_text_writeln(iw_f);
    file_text_write_real(iw_f, room); file_text_writeln(iw_f);
    file_text_write_real(iw_f, iw_vm_px); file_text_writeln(iw_f);
    file_text_write_real(iw_f, iw_vm_py); file_text_writeln(iw_f);
    file_text_write_string(iw_f, "0"); file_text_writeln(iw_f);
    file_text_write_string(iw_f, "-1"); file_text_writeln(iw_f);
    file_text_write_string(iw_f, "{prefix}"); file_text_writeln(iw_f);
    file_text_write_string(iw_f, md5_string_utf8(iw_vm_payload)); file_text_writeln(iw_f);
    file_text_write_string(iw_f, iw_vm_payload); file_text_writeln(iw_f);
    file_text_close(iw_f);
    {preview}
    global.__iw_sl_msg = 45; global.__iw_sl_cache_page = -1;
    global.__iw_sl_ui = 0;

}}
ds_list_destroy({LIST});
"""
    queue = f"""
global.__iw_sl_load_id += 1;
global.__iw_sl_load_slot = global.__iw_sl_slot;
global.__iw_sl_load_result = 4;
if (file_exists(iw_path)) {{
    iw_f = file_text_open_read(iw_path);
    if (iw_f >= 0) {{
        iw_i = 0;
        while (iw_i < 6 && !file_text_eof(iw_f)) {{ file_text_readln(iw_f); iw_i += 1; }}
        iw_vm_header = file_text_read_string(iw_f); file_text_readln(iw_f);
        iw_vm_hash = file_text_read_string(iw_f); file_text_readln(iw_f);
        iw_vm_payload = file_text_read_string(iw_f);
        file_text_close(iw_f);
        if (({known_prefixes}) && !({valid_header})) {{
            global.__iw_sl_load_result = 5;
        }}
        if (({valid_header}) && iw_vm_payload != "" && md5_string_utf8(iw_vm_payload) == iw_vm_hash) {{
            {LIST} = ds_list_create();
            ds_list_read({LIST}, iw_vm_payload);
            iw_vm_valid = 0;
            iw_vm_payload_size = ds_list_size({LIST});
            if (iw_vm_payload_size >= 3) {{
                iw_vm_room = {at(0)};
                iw_vm_count = {at(2)};
                if ({numeric("iw_vm_room")} && {numeric("iw_vm_count")} && {numeric(at(1))}) {{
                    iw_vm_valid = room_exists(iw_vm_room) && iw_vm_count >= 0 &&
                        floor(iw_vm_count) == iw_vm_count && 3 + iw_vm_count * 5 <= iw_vm_payload_size;
                }}
                {INDEX} = 0; {CURSOR} = 3;
                while (iw_vm_valid && {INDEX} < iw_vm_count) {{
                    {" ".join(take(name) for name in ("iw_vm_old", "iw_vm_obj", "iw_vm_x", "iw_vm_y", "iw_vm_depth"))}
                    iw_vm_valid = {" && ".join(numeric(name) for name in
                        ("iw_vm_old", "iw_vm_obj", "iw_vm_x", "iw_vm_y", "iw_vm_depth"))};
                    if (iw_vm_valid) iw_vm_valid = iw_vm_obj != {obj} && object_exists(iw_vm_obj);
                    {INDEX} += 1;
                }}
                if (iw_vm_valid) {{
                    {FORMAT} = real(string_copy(iw_vm_header, 7, 1));
                    {audio_format}
                    {validate}
                }}
            }}
            if (iw_vm_valid) {{
                {release}
                global.__iw_vm_room = iw_vm_room;
                global.__iw_vm_fresh = iw_fresh_trial;
                global.__iw_restoring = 1;
                global.__iw_sl_load_result = 1;
                global.__iw_sl_ui = 0;
                global.__iw_restore = 0; global.__iw_pp = 0;
                global.__iw_warp_room = -1; global.__iw_practice_room = -1;
                global.__iw_tl_lock = 0; global.__iw_boot_tl = -1;
                global.__iw_vm_window_width = 0;
                global.__iw_vm_window_height = 0;
                if (room != global.__iw_vm_room) {{
                    if (!window_get_fullscreen()) {{
                        global.__iw_vm_window_width = window_get_width();
                        global.__iw_vm_window_height = window_get_height();
                    }}
                    room_goto(global.__iw_vm_room);
                }}
            }} else ds_list_destroy({LIST});
        }}
    }}
}}
"""
    restore = f"""
if (room != global.__iw_vm_room) exit;
with (all) {{
    if (object_index != {obj}) instance_destroy();
}}
{IDS} = ds_map_create();
iw_vm_seed = {at(1)}; iw_vm_count = {at(2)};
{CURSOR} = 3; {INDEX} = 0;
while ({INDEX} < iw_vm_count) {{
    {take("iw_vm_old")} {take("iw_vm_obj")} {take("iw_vm_x")} {take("iw_vm_y")} {take("iw_vm_depth")}
    {instance} = {create};
    with ({instance}) depth = iw_vm_depth;
    ds_map_add({IDS}, iw_vm_old, {instance});
    {INDEX} += 1;
}}
if ({FORMAT} >= 5) {{ {ds_load} }}
{world_load}
{global_load}
{INDEX} = 0;
while ({INDEX} < iw_vm_count) {{
    {instance} = ds_map_find_value({IDS}, {at(f"3 + {INDEX} * 5")});
    with ({instance}) {{ {instance_load} {own_load} {shaders} }}
    {INDEX} += 1;
}}
{view_load}
{audio_load}
if ({FORMAT} >= 5) {{ {ds_release} }}
ds_map_destroy({IDS}); ds_list_destroy({LIST});
if (global.__iw_vm_fresh) {{
    randomize();
    if (random_get_seed() == iw_vm_seed) random_set_seed(1 + (iw_vm_seed mod 2147483647));
}} else random_set_seed(iw_vm_seed);
if (global.__iw_vm_window_width > 0 && global.__iw_vm_window_height > 0 && !window_get_fullscreen()) {{
    iw_vm_current_width = window_get_width();
    iw_vm_current_height = window_get_height();
    // Carry the enlarged window across a room change only when the new room uses
    // the same aspect ratio, allowing one pixel of rounding during scaling.
    if (iw_vm_current_width > 0 && iw_vm_current_height > 0 &&
        iw_vm_current_width <= global.__iw_vm_window_width &&
        iw_vm_current_height <= global.__iw_vm_window_height &&
        (iw_vm_current_width < global.__iw_vm_window_width || iw_vm_current_height < global.__iw_vm_window_height) &&
        abs(global.__iw_vm_window_width * iw_vm_current_height -
            global.__iw_vm_window_height * iw_vm_current_width) <=
            max(global.__iw_vm_window_width, global.__iw_vm_window_height)) {{
        window_set_size(global.__iw_vm_window_width, global.__iw_vm_window_height);
    }}
}}
global.__iw_sl_load_result = 11; global.__iw_sl_msg = 45;
global.__iw_restoring = 0;
"""
    actions = slot_actions(gui, inputs=inputs)
    pause_after = ""
    if pause_key:
        pending = " ".join(f"iw_{name} = __iw_pause_{name};" for name in PAUSE_ACTIONS)
        actions = f"if (global.__iw_paused) {{ {pending} }} else {{ {actions} }}"
        pause_after = f"""
if (global.__iw_paused) {{
    if (__iw_pause_toggle) {{ {pause_release(form)} }}
    else if (__iw_pause_thawed) instance_deactivate_all(true);
}} else if (__iw_pause_toggle && !global.__iw_restoring) {{
    __iw_pause_toggle = 0;
    if (surface_exists(application_surface)) {{
        __iw_pause_frame = sprite_create_from_surface(application_surface, 0, 0,
            surface_get_width(application_surface), surface_get_height(application_surface), false, false, 0, 0);
    }}
    ds_list_clear(__iw_pause_ids);
    var iw_pause_i;
    iw_pause_i = 0;
    while (iw_pause_i < instance_count) {{
        if (instance_id[iw_pause_i] != id) ds_list_add(__iw_pause_ids, instance_id[iw_pause_i]);
        iw_pause_i += 1;
    }}
    instance_deactivate_all(true);
    {pause_audio(form)}
    global.__iw_paused = 1;
}}
"""
    return scratch + f"""
if (!global.__iw_restoring) {{
    {actions}
    iw_path = {slot_path("global.__iw_sl_slot")};
    if (iw_delete) {{
        if (file_exists(iw_path)) file_delete(iw_path);
        if (file_exists({slot_path("global.__iw_sl_slot", "png")})) file_delete({slot_path("global.__iw_sl_slot", "png")});
        if (file_exists({slot_path("global.__iw_sl_slot", "sav")})) file_delete({slot_path("global.__iw_sl_slot", "sav")});
        global.__iw_sl_cache_page = -1;
    }} else {{
        if (iw_save) iw_name = room_get_name(room);
        if (iw_rename) {{
            iw_name = room_get_name(room);
            if (file_exists(iw_path)) {{
                iw_f = file_text_open_read(iw_path);
                if (iw_f >= 0) {{ iw_name = file_text_read_string(iw_f); file_text_close(iw_f); }}
            }}
        }}
        if (iw_save && !iw_load) {{ {save} }}
        if (iw_rename && !iw_save && file_exists(iw_path)) {{
            iw_name = get_string("Slot name:", iw_name);
            iw_name = string_replace_all(string_replace_all(iw_name, chr(10), " "), chr(13), " ");
            if (iw_name != "") {{
                iw_f = file_text_open_read(iw_path); iw_vm_payload = "";
                if (iw_f >= 0) {{
                    file_text_readln(iw_f);
                    while (!file_text_eof(iw_f)) {{
                        iw_vm_payload += file_text_read_string(iw_f) + chr(10); file_text_readln(iw_f);
                    }}
                    file_text_close(iw_f);
                    iw_f = file_text_open_write(iw_path);
                    if (iw_f >= 0) {{
                        file_text_write_string(iw_f, iw_name); file_text_writeln(iw_f);
                        file_text_write_string(iw_f, iw_vm_payload); file_text_close(iw_f);
                        global.__iw_sl_cache_page = -1;
                    }}
                }}
            }}
        }}
        if (iw_load) {{ {queue} }}
    }}
}}
if (global.__iw_restoring) {{ {restore} }}
{pause_after}
{slot_labels()}
"""


def install(form, project, symbols, fragments, compile_snippet, main, config, identity,
            early, players, gui, overlay, pause_key, *, inputs=InputSettings(), native_defaults="", world_index=None, sync_gain=False,
            startup=StartupAudio(), ds_types=(), ds_boot=None, room_arrival="", room_ready="",
            practice_step="", speed="", speed_room_entry=""):
    object_start = form.chunks[b"OBJT"][0]
    obj = u32(form.data, object_start)
    controller = Controller(obj, object_start + 4 * (obj + 1))
    symbols.string(controller.name)
    symbols.string("")
    legacy_names, _ = variables(form, early)
    names, writes, assets = snapshot_variables(form, project, early, ds_types)
    if not early:
        names = {scope: sorted((set(items) | set(legacy_names[scope])) - assets)
                 for scope, items in names.items()}
    functions = {ref.name for ref in form.functions}
    tracking_init = ds_init(ds_types) + "\n"
    if early:
        tracking_init += f"{WRITES} = ds_map_create();\n"
    if ds_boot is not None:
        fragments[ds_boot].insert(0, tracking_init)

    def register(name, gml):
        symbols.string(name)
        code_id = len(form.codes) + len(controller.codes)
        controller.codes.append((name, compile_snippet(gml + "\nexit;")))
        return code_id

    init = "global.__iw_restoring = 0; __iw_window_fit_at = 0;\n"
    audio_maps = [AUDIO_HANDLES, AUDIO_LOOPS, AUDIO_REMAP]
    if ds_boot is None:
        init += tracking_init
    if assets and form.version >= (2, 3) and "variable_instance_get_names" in functions:
        init += f"{ASSETS} = ds_map_create();\n"
        init += "".join(f"ds_map_add({ASSETS}, {json.dumps(asset)}, 1);\n" for asset in sorted(assets))
    if "audio_create_stream" in functions:
        audio_maps.extend((AUDIO_STREAMS, AUDIO_STREAM_REMAP, AUDIO_VOICE_LOOPS))
    if "audio_create_stream" in functions or "audio_is_paused" in functions:
        audio_maps.append(AUDIO_VOICES)
    if "audio_is_paused" in functions:
        audio_maps.append(AUDIO_PAUSED)
    init += "".join(f"{name} = ds_map_create();\n" for name in audio_maps)
    if early or not {"draw_get_halign", "draw_get_valign"} <= functions:
        init += "global.__iw_halign = 0; global.__iw_valign = 0;\n"
    init += native_defaults
    step = "if (global.__iw_restoring) exit;\n"
    draw_end = fit_default_window()
    draw_end += frame_code(form, project, controller, identity, early, names, players, gui,
                           inputs=inputs, pause_key=pause_key, shaders=shader_initializers(form, project),
                           legacy_names=legacy_names, assets=assets, ds_types=ds_types)
    extra = []
    if pause_key:
        init += """
global.__iw_paused = 0;
__iw_pause_ids = ds_list_create();
__iw_pause_frame = -1;
__iw_pause_toggle = 0;
__iw_pause_thawed = 0;
"""
        gms2 = form.version[0] >= 2
        warp = PAUSE_ACTIVATE + pause_release(form)
        ipc = live_sync_cmd(gms2, before_warp=warp, player_index=players,
                            world_index=world_index, gm8=False, early_vm=early, startup=startup) + live_sync_state(gms2)
        step += f"if (global.__iw_paused) {{ {ipc} exit; }}\n"
        if overlay:
            draw_end += f"if (!global.__iw_paused) {{ {overlay} }}"
        extra += [
            (3, 1, "Step", f"""
if (!global.__iw_restoring && !keyboard_check(vk_control) && keyboard_check_pressed({pause_key})) {{
    keyboard_clear({pause_key});
    __iw_pause_toggle = 1;
}}
"""),
            (8, 74, "Draw", pause_prepare(gui, inputs=inputs)),
            (8, 64, "Draw", pause_draw()),
        ]
    else:
        draw_end += overlay
    if (sync_gain and {"currentGain", "musicFading", "currentMusic"} <= set(names[GLOBAL])
            and any(ref.name == "audio_sound_get_gain" for ref in form.functions)):
        step += """
var iw_vm_gain;
if (variable_global_exists("musicFading") && variable_global_exists("currentGain") &&
    variable_global_exists("currentMusic")) {
    if (!global.musicFading && global.currentGain <= 0 && audio_is_playing(global.currentMusic)) {
        iw_vm_gain = audio_sound_get_gain(global.currentMusic);
        if (iw_vm_gain > 0) global.currentGain = iw_vm_gain;
    }
}
"""
    gms2 = form.version[0] >= 2
    follow_view = (
        "if (view_enabled && view_visible[0]) {\n"
        "    x = camera_get_view_x(view_camera[0]) + camera_get_view_width(view_camera[0]) * 0.5;\n"
        "    y = camera_get_view_y(view_camera[0]) + camera_get_view_height(view_camera[0]) * 0.5;\n"
        "}\n"
        if gms2 else
        "if (view_enabled && view_visible[0]) {\n"
        "    x = view_xview[0] + view_wview[0] * 0.5;\n"
        "    y = view_yview[0] + view_hview[0] * 0.5;\n"
        "}\n"
    )
    step += follow_view
    for kind, subtype, name, body in (
        (0, 0, "Create", init + config),
        (3, 0, "Step", step + practice_step + main),
        (8, 75, "Draw", draw_end + speed),
        *extra,
    ):
        controller.events.setdefault(kind, []).append(
            (subtype, register(f"gml_Object_{NAME}_{name}_{subtype}", body))
        )
    create = (f"instance_create_depth(0, 0, -16000, {obj});" if form.version[0] >= 2
              else f"with (instance_create(0, 0, {obj})) depth = -16000;")
    bootstrap = f"if (!instance_exists({obj})) {{ instance_activate_object({obj}); if (!instance_exists({obj})) {{ {create} }} }}"
    guard = f"if (instance_exists({obj})) {{ if (global.__iw_restoring) exit; }}"
    if pause_key:
        guard = f"if (instance_exists({obj})) {{ if (global.__iw_restoring || global.__iw_paused) exit; }}"
    entries = {}
    arrivals, room_starts, room_entries = set(), set(), set()
    for game_obj in project.objects:
        for event in game_obj.events:
            for action in event.actions:
                if action.code_id >= 0:
                    # Game Start precedes room creation code, even when no object has a Create event.
                    boot = event.kind == 0 or (event.kind == 7 and (event.subtype == 2 or (early and event.subtype == 4)))
                    entries[action.code_id] = entries.get(action.code_id, False) or boot
                    if event.kind == 0 and game_obj.index not in players:
                        arrivals.add(action.code_id)
                    if (event.kind, event.subtype) == (7, 4):
                        room_starts.add(action.code_id)
    room_bootstrap = None
    for _, cur in form.entries(b"ROOM"):
        cur.skip(32)
        field = cur.pos
        code_id = cur.i()
        if 0 <= code_id < len(form.codes) and form.codes[code_id] and form.codes[code_id].length:
            entries[code_id] = True
            room_starts.add(code_id)
            room_entries.add(code_id)
        else:
            if room_bootstrap is None:
                room_bootstrap = register("gml_RoomCC_" + NAME,
                                          "\n".join((bootstrap, guard, speed_room_entry, room_ready)))
            controller.room_codes[field] = room_bootstrap
    for room in project.rooms:
        for inst in room.instances:
            for code_id in (inst.creation_code_id, inst.details.get("pre_creation_code_id", -1)):
                if code_id >= 0:
                    entries[code_id] = True
    for code_id, boot in entries.items():
        if 0 <= code_id < len(form.codes):
            code = form.codes[code_id]
            if code and code.length:
                pos = code.address + code.offset
                prefix = [guard, bootstrap] if boot else [guard]
                arrival = room_ready if code_id in room_starts else room_arrival if code_id in arrivals else ""
                if code_id in room_entries:
                    arrival = speed_room_entry + "\n" + arrival
                if arrival.strip():
                    prefix.append(f"if (instance_exists({obj})) {{ {arrival} }}")
                fragments[pos][:0] = prefix
    mark_snippets = {pos: compile_snippet(body) for pos, body in writes.items()}
    return controller, mark_snippets
