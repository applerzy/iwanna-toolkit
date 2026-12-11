"""Assemble the structured GML subset used by the toolkit's injected events."""

import json
import re
import struct

from ..models import FormatError, pack
from .decompiler import COMPARISONS, OLD_OPCODE, Reference


GLOBAL, SELF, NORMAL = -5, -1, 0xA0000000
BUILTIN_PUSH = {"room", "room_speed", "room_width", "room_height", "mouse_x", "mouse_y",
                "view_current", "view_enabled", "fps"}
BUILTIN_VARS = {
    "x", "y", "xprevious", "yprevious", "xstart", "ystart",
    "hspeed", "vspeed", "direction", "speed", "friction", "gravity", "gravity_direction",
    "sprite_index", "sprite_width", "sprite_height", "sprite_xoffset", "sprite_yoffset",
    "image_index", "image_single", "image_number", "image_speed",
    "image_xscale", "image_yscale", "image_angle", "image_alpha", "image_blend",
    "mask_index", "bbox_left", "bbox_right", "bbox_top", "bbox_bottom",
    "visible", "solid", "persistent", "depth", "id", "object_index", "alarm",
    "layer", "in_sequence", "sequence_instance", "managed",
    "path_index", "path_position", "path_positionprevious", "path_speed",
    "path_scale", "path_orientation", "path_endaction",
    "timeline_index", "timeline_position", "timeline_speed", "timeline_running", "timeline_loop",
    "phy_active", "phy_angular_damping", "phy_angular_velocity", "phy_bullet",
    "phy_col_normal_x", "phy_col_normal_y", "phy_collision_points",
    "phy_collision_x", "phy_collision_y", "phy_com_x", "phy_com_y",
    "phy_dynamic", "phy_fixed_rotation", "phy_inertia", "phy_kinematic",
    "phy_linear_damping", "phy_linear_velocity_x", "phy_linear_velocity_y",
    "phy_mass", "phy_position_x", "phy_position_xprevious",
    "phy_position_y", "phy_position_yprevious", "phy_rotation",
    "phy_sleeping", "phy_speed", "phy_speed_x", "phy_speed_y",
    "room", "room_first", "room_last", "room_speed", "room_width", "room_height",
    "room_caption", "room_persistent",
    "mouse_x", "mouse_y", "cursor_sprite",
    "view_enabled", "view_current", "view_visible", "view_angle", "view_object",
    "view_xview", "view_yview", "view_wview", "view_hview",
    "view_xport", "view_yport", "view_wport", "view_hport",
    "view_hborder", "view_vborder", "view_hspeed", "view_vspeed",
    "view_surface_id", "view_camera",
    "background_color", "background_colour", "background_showcolor", "background_showcolour",
    "background_visible", "background_foreground", "background_index",
    "background_x", "background_y", "background_width", "background_height",
    "background_htiled", "background_vtiled", "background_xscale", "background_yscale",
    "background_hspeed", "background_vspeed", "background_blend", "background_alpha",
    "fps", "fps_real", "delta_time",
    "current_time", "current_year", "current_month", "current_day",
    "current_weekday", "current_hour", "current_minute", "current_second",
    "score", "lives", "health",
    "working_directory", "temp_directory", "program_directory",
    "game_id", "game_save_id", "game_display_name", "game_project_name",
    "keyboard_key", "keyboard_lastkey", "keyboard_lastchar", "keyboard_string",
    "instance_count", "instance_id",
    "event_type", "event_number", "event_object", "event_action",
    "os_type", "os_device", "os_browser", "os_version",
    "browser_width", "browser_height", "display_aa", "webgl_enabled", "debug_mode",
    "application_surface", "async_load", "undefined",
    "argument", "argument_count",
} | {f"argument{i}" for i in range(16)}
CONSTANTS = {
    "true": 1, "false": 0, "all": -3, "self": -1,
    "ds_type_map": 1, "ds_type_list": 2, "ds_type_stack": 3,
    "ds_type_queue": 4, "ds_type_grid": 5, "ds_type_priority": 6,
    "vk_shift": 16, "vk_control": 17, "vk_home": 36, "vk_end": 35, "vk_insert": 45,
    "vk_pageup": 33, "vk_pagedown": 34, "vk_prior": 33, "vk_next": 34,
    "vk_escape": 27, "vk_enter": 13, "vk_delete": 46, "vk_left": 37, "vk_up": 38,
    "vk_right": 39, "vk_down": 40, "mb_left": 1, "mb_right": 2, "mb_middle": 3,
    "c_aqua": 0xFFFF00, "c_black": 0, "c_dkgray": 0x404040, "c_gray": 0x808080,
    "c_green": 0x008000, "c_lime": 0x00FF00, "c_maroon": 0x000080, "c_navy": 0x800000,
    "c_olive": 0x008080, "c_red": 0x0000FF, "c_silver": 0xC0C0C0, "c_teal": 0x808000,
    "c_white": 0xFFFFFF, "c_yellow": 0x00FFFF,
} | {f"vk_f{i}": 111 + i for i in range(1, 13)}
ARITHMETIC = {"*": 0x08, "/": 0x09, "div": 0x0A, "mod": 0x0B, "+": 0x0C, "-": 0x0D}
COMPARE = {op: code for code, op in COMPARISONS.items()}
PRECEDENCE = {op: i for i, group in enumerate(
    ("||", "&&", "== !=", "< <= > >=", "+ -", "* / div mod"), 1) for op in group.split()}


class Symbols:
    def __init__(self, form):
        self.form = form
        self.variables = list(form.variables)
        self.variable_lookup = {}
        for ref in self.variables:
            key = (ref.name, 0 if form.bytecode <= 14 else ref.instance)
            self.variable_lookup.setdefault(key, ref)
        self.functions = list(form.functions)
        self.extra_strings = []
        self.string_ids = {text: i for i, text in reversed(list(enumerate(form.strings)))}
        self.counts = list(form.variable_counts or (0, 0, 0))

    def string(self, name):
        if name not in self.string_ids:
            self.string_ids[name] = len(self.form.strings) + len(self.extra_strings)
            self.extra_strings.append(name)
        return self.string_ids[name]

    def var(self, name, scope):
        old_code = self.form.bytecode <= 14
        if scope == -2:
            scope = SELF
        key = (name, 0 if old_code else scope)
        if key in self.variable_lookup:
            return self.variable_lookup[key]
        if scope == SELF and name in BUILTIN_VARS:
            variable_id = -6
        elif old_code:
            variable_id = 0  # bc14 VARI has no variable ID field.
        elif self.form.bytecode == 15:
            slot = 0 if scope == GLOBAL else 1
            variable_id = self.counts[slot]
            self.counts[slot] += 1
        else:
            variable_id = max(self.counts[0], self.counts[1])
            self.counts[0] = self.counts[1] = variable_id + 1
        ref = Reference(name, 0, self.string(name), [], scope, variable_id)
        self.variables.append(ref)
        self.variable_lookup[key] = ref
        return ref

    def function(self, name):
        for ref in self.functions:
            if ref.name == name:
                return ref
        ref = Reference(name, 0, self.string(name), [])
        self.functions.append(ref)
        return ref



class Assembler:
    def __init__(self, symbols):
        self.symbols = symbols
        self.version = symbols.form.bytecode
        self.data = bytearray()
        self.references = []

    def emit(self, opcode, low=0, types=0):
        if self.version <= 14:
            if opcode == 0x15:
                opcode, low = 0x10 + (low >> 8), 0
            else:
                opcode = OLD_OPCODE.get(opcode, opcode)
        self.data.extend(pack((opcode << 24) | (types << 16) | (low & 65535)))

    def ref(self, entry, flags):
        self.references.append((entry, len(self.data) - 4, flags))
        self.data.extend(pack(flags | entry.string_id))

    @staticmethod
    def scope(name):
        prefix, dot, member = name.partition(".")
        if dot and prefix in ("global", "self", "other"):
            return {"global": GLOBAL, "self": SELF, "other": -2}[prefix], member
        return SELF, name

    def push(self, name, scope=SELF):
        opcode = 0xC2 if scope == GLOBAL else 0xC3 if name in BUILTIN_PUSH else 0xC0
        self.emit(opcode, scope, 5)
        self.ref(self.symbols.var(name, scope), NORMAL)

    def number(self, value):
        if isinstance(value, float):
            self.emit(0xC0, types=0)
            self.data.extend(struct.pack("<d", value))
            return 0
        if -32768 <= value < 32768:
            self.emit(0x84, value, 15)
            return 2
        if -(1 << 31) <= value < (1 << 31):
            self.emit(0xC0, types=2)
            self.data.extend(pack(value))
            return 2
        self.emit(0xC0, types=3)
        self.data.extend(struct.pack("<q", value))
        return 3

    def convert(self, a, b):
        if a != b:
            self.emit(0x07, types=(b << 4) | a)
        return b

    def array_index(self, name, index):
        scope, name = self.scope(name)
        self.number(scope)
        self.convert(self.expression(index), 2)
        return self.symbols.var(name, scope)

    def expression(self, value):
        if isinstance(value, (int, float)):
            return self.number(value)
        if isinstance(value, str):
            if value.startswith('"'):
                index = self.symbols.string(json.loads(value))
                self.emit(0xC0, types=6)
                self.data.extend(pack(index))
                return 6
            if value in CONSTANTS:
                return self.number(CONSTANTS[value])
            scope, name = self.scope(value)
            self.push(name, scope)
            return 5
        operator, *args = value
        if operator == "[]":
            ref = self.array_index(*args)
            self.emit(0xC0, types=5)
            self.ref(ref, 0)
            return 5
        if operator in ("!", "-") and len(args) == 1:
            value_type = self.expression(args[0])
            if operator == "!":
                value_type = self.convert(value_type, 4)
            self.emit(0x12 if operator == "!" else 0x11, types=value_type)
            return value_type
        if operator in ("&&", "||"):
            for arg in args:
                self.convert(self.expression(arg), 4)
            self.emit(0x0E if operator == "&&" else 0x0F, types=0x44)
            return 4
        if operator in ARITHMETIC or operator in COMPARE:
            left = self.expression(args[0])
            # BC14 DIV accepts boxed operands. Its DoConv dispatch has no
            # double-to-double entry after unboxing an already-real value.
            if operator == "/" and (self.version > 14 or left != 5):
                left = self.convert(left, 0)
            right = self.expression(args[1])
            if operator == "/" and (self.version > 14 or right != 5):
                right = self.convert(right, 0)
            types = (left << 4) | right
            if operator in COMPARE:
                self.emit(0x15, COMPARE[operator] << 8, types)
                return 4
            self.emit(ARITHMETIC[operator], types=types)
            order = (4, 2, 3, 0, 6, 5)
            return max((left, right), key=order.index)
        for arg in reversed(args):
            self.convert(self.expression(arg), 5)
        self.emit(0xD9, len(args), 2)
        self.ref(self.symbols.function(operator), 0)
        return 5

    def assign(self, destination, expression):
        value_type = self.expression(expression)
        if isinstance(destination, tuple):
            _, name, index = destination
            ref = self.array_index(name, index)
            self.emit(0x45, types=(value_type << 4) | 5)
            self.ref(ref, 0)
        else:
            self.store(destination, value_type)

    def store(self, destination, value_type):
        scope, name = self.scope(destination)
        self.emit(0x45, scope, (value_type << 4) | 5)
        self.ref(self.symbols.var(name, scope), NORMAL)

    def call(self, name, *args):
        self.expression((name, *args))
        self.emit(0x9E, types=5)

    def jump(self, opcode, target=None):
        at = len(self.data)
        self.emit(opcode)
        if target is not None:
            self.link(at, target)
        return at

    def link(self, at, target=None):
        target = len(self.data) if target is None else target
        width = 24 if self.version <= 14 else 23
        displacement = (target - at) // 4
        if not -(1 << (width - 1)) <= displacement < (1 << (width - 1)):
            raise FormatError("VM 分支超出跳转范围")
        self.data[at:at + 3] = (displacement & ((1 << width) - 1)).to_bytes(3, "little")

    def if_(self, expression, then_fn, else_fn=None):
        self.convert(self.expression(expression), 4)
        otherwise = self.jump(0xB8)
        then_fn()
        if else_fn is None:
            self.link(otherwise)
        else:
            end = self.jump(0xB6)
            self.link(otherwise)
            else_fn()
            self.link(end)

    def while_(self, expression, body_fn):
        start = len(self.data)
        self.convert(self.expression(expression), 4)
        end = self.jump(0xB8)
        body_fn()
        self.jump(0xB6, start)
        self.link(end)

    def with_(self, target_expr, body_fn):
        self.convert(self.expression(target_expr), 2)
        enter = self.jump(0xBA)
        start = len(self.data)
        body_fn()
        self.link(enter)
        self.jump(0xBB, start)

    def init(self, name, value):
        self.if_(("!", ("variable_global_exists", f'"{name}"')),
                 lambda: self.assign("global." + name, value))

    def compile(self, source):
        self.block(Snippet(source).block())
        return self

    def block(self, statements):
        for command, *args in statements:
            if command == "if":
                cond, yes, no = args
                self.if_(cond, lambda: self.block(yes), (lambda: self.block(no)) if no else None)
            elif command == "while":
                cond, body = args
                self.while_(cond, lambda: self.block(body))
            elif command == "with":
                target, body = args
                self.with_(target, lambda: self.block(body))
            elif command == "set":
                self.assign(*args)
            elif command == "exit":
                self.emit(0x9D, types=2)
            else:
                self.call(*args[0])


TOKEN = re.compile(r'\s+|//[^\n]*|"(?:\\.|[^"\\])*"|[0-9]+(?:\.[0-9]+)?|'
                   r'[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)?|&&|\|\||[=!<>+\-]=|[!<>=+\-*/;,()[\]{}]')


class Snippet:
    """Parse only the syntax generated by cheats.py. Reject unsupported text at assembly time."""

    def __init__(self, source):
        self.tokens = []
        pos = 0
        while pos < len(source):
            match = TOKEN.match(source, pos)
            if not match:
                raise FormatError(f"无法组装补丁语句：{source[pos:pos + 50]!r}")
            pos = match.end()
            token = match.group()
            if not token.isspace() and not token.startswith("//"):
                self.tokens.append(token)
        self.tokens.append("")
        self.pos = 0
        self.scratch = set()

    def peek(self):
        return self.tokens[self.pos]

    def take(self, expected=None):
        token = self.peek()
        if not token or (expected is not None and token != expected):
            raise FormatError(f"补丁语句需要 {expected or '表达式'}，实际为 {token!r}")
        self.pos += 1
        return token

    def accept(self, token):
        if self.peek() == token:
            self.take()
            return True
        return False

    def parens(self):
        self.take("(")
        value = self.expression()
        self.take(")")
        return value

    def expression(self, minimum=1):
        token = self.take()
        if token in ("!", "-"):
            operand = self.expression(max(PRECEDENCE.values()) + 1)
            lhs = -operand if token == "-" and isinstance(operand, (int, float)) else (token, operand)
        elif token == "(":
            lhs = self.expression()
            self.take(")")
        elif token[0].isdigit():
            lhs = float(token) if "." in token else int(token)
        elif self.accept("("):
            args = []
            if self.peek() != ")":
                args.append(self.expression())
                while self.accept(","):
                    args.append(self.expression())
            self.take(")")
            lhs = (token, *args)
        else:
            lhs = f"global.__iw_tmp_{token[3:]}" if token in self.scratch else token
        if self.accept("["):
            lhs = ("[]", lhs, self.expression())
            self.take("]")
        while PRECEDENCE.get(self.peek(), 0) >= minimum:
            op = self.take()
            lhs = (op, lhs, self.expression(PRECEDENCE[op] + 1))
        return lhs

    def body(self):
        if self.accept("{"):
            return self.block("}")
        return self.statement()

    def block(self, end=""):
        result = []
        while self.peek() != end:
            result.extend(self.statement())
        if end:
            self.take(end)
        return result

    def statement(self):
        if self.accept("var"):
            self.scratch.add(self.take())
            while self.accept(","):
                self.scratch.add(self.take())
            self.take(";")
            return []
        if self.accept("if"):
            cond = self.parens()
            yes = self.body()
            no = self.body() if self.accept("else") else None
            return [("if", cond, yes, no)]
        if self.peek() in ("while", "with"):
            return [(self.take(), self.parens(), self.body())]
        if self.accept("exit"):
            self.take(";")
            return [("exit",)]
        value = self.expression()
        if self.peek() in ("=", "+=", "-="):
            op = self.take()
            rhs = self.expression()
            result = ("set", value, rhs if op == "=" else (op[0], value, rhs))
        else:
            if not isinstance(value, tuple) or value[0] in PRECEDENCE or value[0] in ("!", "[]"):
                raise FormatError(f"补丁语句需要赋值或函数调用：{value!r}")
            result = ("call", value)
        self.take(";")
        return [result]
