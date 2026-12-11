"""Save the audited actors used by a classic GameMaker endurance room."""

from dataclasses import dataclass, field

from .arena import _ALARMS, _MOTION, _add


LIMIT = 28000
FIELDS = _MOTION + _ALARMS + ("xstart", "ystart", "xprevious", "yprevious")
ARRAY = "global.__iw_save_arena"


def _record_locals(fields):
    return "\n".join(f'''
        iw_arena_has = 0; iw_arena_v = 0;
        if (variable_local_exists("{field}")) {{
            iw_arena_v = variable_local_get("{field}");
            if (is_real(iw_arena_v)) iw_arena_has = 1; else iw_arena_v = 0;
        }}
        {_add('iw_arena_has')}{_add('iw_arena_v')}
        ''' for field in fields)


def _apply_locals(fields, offset):
    return "\n".join(f'if ({ARRAY}[{offset} + {i * 2}])'
                     f' variable_local_set("{field}", {ARRAY}[{offset} + {i * 2 + 1}]);'
                     for i, field in enumerate(fields))


@dataclass(frozen=True)
class RoomSnapshot:
    identity: int
    room: int
    boss: int
    player: int
    inert_object: int
    marker: int
    actors: tuple[int | range, ...]
    locals: dict[int, tuple[str, ...]]
    player_locals: tuple[str, ...]
    room_fields: tuple[str, ...] = ()
    anchors: dict[int, int] = field(default_factory=dict)
    studio: bool = False
    capture_guard: str = ""
    capture_clock: tuple[str, int, int] | None = None
    after_restore: str = ""
    phases: tuple[int, ...] = ()
    extra_fields: tuple[str, ...] = ()
    player_fields: tuple[str, ...] = ()

    def _actor(self, value):
        choices = [f"{value} == {actor}" if isinstance(actor, int) else
                   f"({value} >= {actor.start} && {value} < {actor.stop} && {value} == floor({value}))"
                   for actor in self.actors]
        return "(" + " || ".join(choices) + ")"

    def _width(self, value):
        code = f"iw_arena_width = {1 + len(FIELDS) + len(self.extra_fields)};\n"
        for count in sorted({len(fields) for fields in self.locals.values()}):
            matches = " || ".join(f"{value} == {obj}" for obj, fields in self.locals.items()
                                  if len(fields) == count)
            code += f"if ({matches}) iw_arena_width += {count if self.studio else 2 * count};\n"
        return code

    def _record(self, fields):
        if self.studio:
            return "".join(_add(name) for name in fields)
        return _record_locals(fields)

    def _apply(self, fields, offset):
        if self.studio:
            return "".join(f"{name} = {ARRAY}[{offset} + {i}];" for i, name in enumerate(fields))
        return _apply_locals(fields, offset)

    def code(self):
        player_offset = 2 + len(self.room_fields)
        locals_offset = player_offset + len(self.player_fields)
        header = locals_offset + (1 if self.studio else 2) * len(self.player_locals)
        anchors_ready = "".join(f" && instance_exists({inst})" for inst in self.anchors.values())
        keep = "".join(f" && id != {inst}" for inst in self.anchors.values())
        instance = "".join(f"if (iw_arena_v == {obj}) iw_arena_new = {inst};" for obj, inst in self.anchors.items())
        fields = FIELDS + self.extra_fields
        motion = fields if self.studio else tuple(f + " + 0" for f in fields)
        phases = self.phases or (self.boss,)
        live_phases = " + ".join(f"instance_number({obj})" for obj in phases)
        phase_type = " || ".join(f"iw_arena_v == {obj}" for obj in phases)
        read_clock = clock_guard = ""
        if self.capture_clock:
            name, earliest, end = self.capture_clock
            read_clock = (f"var iw_arena_clock; iw_arena_clock = -1;\n"
                          f"if (room == {self.room}) with ({self.boss}) iw_arena_clock = {name};")
            clock_guard = f" && iw_arena_clock >= {earliest} && iw_arena_clock < {end}"
        capture = f"""
        {read_clock}
        if (room == {self.room} && global.__iw_sl_state && {live_phases} == 1 &&
            instance_number({self.player}) == 1{anchors_ready}{self.capture_guard}{clock_guard}) {{
            iw_arena_n = 0;
            {_add(self.marker)}{_add('random_get_seed()')}{''.join(_add(f) for f in self.room_fields)}
            with ({self.player}) {{
                {''.join(_add(f) for f in self.player_fields)}{self._record(self.player_locals)}
            }}
            with (all) {{
                if (iw_arena_n > 0 && {self._actor('object_index')}) {{
                    {self._width('object_index')}
                    if (iw_arena_n + iw_arena_width > {LIMIT}) iw_arena_n = 0;
                    else {{
                        {_add('object_index')}{''.join(_add(field) for field in motion)}
                        {''.join(f'if (object_index == {obj}) {{ {self._record(fields)} }}'
                                for obj, fields in self.locals.items())}
                    }}
                }}
            }}
        }}
    """
        check = f"""
        if (iw_room == {self.room}) {{
            iw_arena_room = 1;
            if (iw_slot_identity == {self.identity} && iw_arena_n >= {header + 1 + len(fields)}) {{
                if (iw_arena_data[0] == {self.marker}) {{
                    iw_arena_i = {header}; iw_arena_valid = 1; iw_arena_has = 0;
                    while (iw_arena_valid && iw_arena_i < iw_arena_n) {{
                        iw_arena_v = iw_arena_data[iw_arena_i];
                        iw_arena_valid = {self._actor('iw_arena_v')};
                        if ({phase_type}) iw_arena_has += 1;
                        {self._width('iw_arena_v')}
                        iw_arena_i += iw_arena_width;
                    }}
                    if (iw_arena_i != iw_arena_n || iw_arena_has != 1) iw_arena_valid = 0;
                }}
            }}
        }}
    """
        # Instantiate a type with an empty Create event before changing to the
        # saved type. DnD Create can play sound or spawn another copy of a wave.
        restore = f"""
        if (room == {self.room} && iw_arena_phase == {self.marker} && instance_number({self.player}) == 1{anchors_ready}) {{
            with (all) if ({self._actor('object_index')}{keep}) instance_destroy();
            iw_arena_j = {header};
            while (iw_arena_j < global.__iw_save_arena_n) {{
                iw_arena_v = {ARRAY}[iw_arena_j];
                iw_arena_new = -1; {instance}
                if (iw_arena_new < 0) {{
                    iw_arena_new = instance_create({ARRAY}[iw_arena_j + 1], {ARRAY}[iw_arena_j + 2], {self.inert_object});
                    if (iw_arena_v != {self.inert_object}) with (iw_arena_new) instance_change(iw_arena_v, false);
                }}
                with (iw_arena_v) if (object_index == iw_arena_v && id == iw_arena_new) {{
                    {''.join(f'{field} = {ARRAY}[iw_arena_j + {i}];' for i, field in enumerate(fields, 1))}
                    {''.join(f'if (object_index == {obj}) {{ {self._apply(locals_, f"iw_arena_j + {len(fields) + 1}")} }}'
                            for obj, locals_ in self.locals.items())}
                }}
                {self._width('iw_arena_v')}
                iw_arena_j += iw_arena_width;
            }}
            with ({self.player}) {{
                {''.join(f'{f} = {ARRAY}[{i}];' for i, f in enumerate(self.player_fields, player_offset))}
                {self._apply(self.player_locals, str(locals_offset))}
            }}
            {''.join(f'{field} = {ARRAY}[{i}];' for i, field in enumerate(self.room_fields, 2))}
            if (global.__iw_fresh_trial) randomize(); else random_set_seed({ARRAY}[1]);
            {self.after_restore}
            iw_arena_bad = 0; global.__iw_save_arena_ok = 3;
        }}
    """
        return capture, check, restore
