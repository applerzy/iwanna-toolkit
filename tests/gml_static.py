"""Small offline evaluator for generated snippets, with eager GM8 booleans.

This checks the toolkit's control flow and types. It does not run game code or
claim to implement a GameMaker runner.
"""
import json
import math
import operator

from iwtoolkit.gms.assembler import CONSTANTS, Snippet


class Exit(Exception):
    pass


class Machine:
    def __init__(self, zero_uninit=False):
        self.zero_uninit = zero_uninit
        self.values = dict(CONSTANTS, id=100000, room=10, room_speed=50, room_width=800, room_height=600,
                           view_enabled=0, view_current=0, mouse_x=0, mouse_y=0,
                           fps=50, visible=1, sprite_index=-1, image_alpha=1,
                           x=100, y=200, hspeed=0, vspeed=0, gravity=0, gravity_direction=270, timeline_index=-1)
        self.arrays = {}
        self.pressed = set()
        self.held = set()
        self.released = set()
        self.calls = []
        self.instances = {0: dict(x=100, y=200, timeline_index=-1)}
        self.files = {}
        self.handles = {}
        self.draw = []

    def get(self, key):
        if isinstance(key, tuple):
            _, name, sub = key
            idx = (name, int(self.expr(sub)))
            if self.zero_uninit and idx not in self.arrays:
                return 0
            return self.arrays[idx]
        if self.zero_uninit and key not in self.values:
            return 0
        return self.values[key]

    def set(self, key, value):
        if isinstance(key, tuple):
            _, name, sub = key
            self.arrays[name, int(self.expr(sub))] = value
        else:
            self.values[key] = value

    def expr(self, node):
        if isinstance(node, (int, float)):
            return node
        if isinstance(node, str):
            return json.loads(node) if node.startswith('"') else self.get(node)
        op, *args = node
        if op == "[]":
            return self.get(node)
        values = [self.expr(arg) for arg in args]
        if op == "!":
            return not values[0]
        if op == "-" and len(values) == 1:
            return -values[0]
        operations = {"+": operator.add, "-": operator.sub, "*": operator.mul,
                      "/": operator.truediv, "div": lambda a, b: math.trunc(a / b),
                      "mod": lambda a, b: a - math.trunc(a / b) * b,
                      "==": operator.eq, "!=": operator.ne, "<": operator.lt,
                      "<=": operator.le, ">": operator.gt, ">=": operator.ge,
                      "&&": lambda a, b: bool(a and b), "||": lambda a, b: bool(a or b)}
        if op in operations:
            if op in ("+", "-", "*", "/", "div", "mod") and any(isinstance(x, str) for x in values):
                if op != "+" or not all(isinstance(x, str) for x in values):
                    raise TypeError((op, values))
            return operations[op](*values)
        return self.call(op, values)

    def call(self, name, args):
        self.calls.append((name, args))
        if name == "real": return float(args[0])
        if name == "string_char_at": return args[0][int(args[1]) - 1]
        if name == "string_pos": return args[1].find(args[0]) + 1
        if name == "string_upper": return args[0].upper()
        if name == "string_height": return 12
        if name == "keyboard_check_pressed": return args[0] in self.pressed
        if name == "keyboard_check_released": return args[0] in self.released
        if name == "keyboard_check": return args[0] in self.held
        if name == "keyboard_clear": self.pressed.discard(args[0]); return 0
        if name == "variable_global_exists":
            if self.zero_uninit:
                return True
            key = "global." + args[0]
            return key in self.values or any(a == key for a, _ in self.arrays)
        if name.startswith("variable_local_"):
            target = self.instances.get(getattr(self, "_with_key", None), self.values)
            if name == "variable_local_exists": return args[0] in target
            if name == "variable_local_get": return target[args[0]]
            if name == "variable_local_set": self.values[args[0]] = args[1]; return 0
        if name == "is_real": return isinstance(args[0], (int, float))
        if name == "is_string": return isinstance(args[0], str)
        if name == "instance_exists":
            return args[0] in self.instances or any(
                instance.get("object_index") == args[0] for instance in self.instances.values()
            )
        if name in ("mouse_check_button", "mouse_check_button_pressed"): return False
        if name == "room_exists": return args[0] in (10, 11, 12)
        if name == "room_get_name": return "room" + str(args[0])
        if name == "room_previous": return args[0] - 1
        if name == "room_next": return args[0] + 1
        if name == "room_goto_previous": self.values["room"] -= 1; return 0
        if name == "room_goto_next": self.values["room"] += 1; return 0
        if name == "room_goto": self.values["room"] = args[0]; return 0
        if name == "file_exists": return args[0] in self.files
        if name == "directory_exists": return True
        if name == "directory_create": return 0
        if name == "screen_save": self.files[args[0]] = "png"; return 0
        if name == "file_delete": self.files.pop(args[0], None); return 0
        if name.startswith("file_text_open_"):
            handle = len(self.handles) + 1
            write = not name.endswith("read")
            self.handles[handle] = [args[0], 0, write]
            if write: self.files[args[0]] = ""
            return handle
        if name == "file_text_close": self.handles.pop(args[0]); return 0
        if name in ("file_text_eof", "file_text_eoln"):
            path, pos, _ = self.handles[args[0]]
            return pos >= len(self.files[path]) or (name.endswith("eoln") and self.files[path][pos] == "\n")
        if name in ("file_text_write_real", "file_text_write_string", "file_text_writeln"):
            path, _, write = self.handles[args[0]]
            assert write
            self.files[path] += "\n" if name.endswith("writeln") else str(args[1])
            return 0
        if name in ("file_text_read_string", "file_text_read_real", "file_text_readln"):
            path, pos, write = self.handles[args[0]]
            assert not write
            data = self.files[path]
            end = data.find("\n", pos)
            if end < 0: end = len(data)
            if name.endswith("readln"):
                self.handles[args[0]][1] = min(end + 1, len(data)); return 0
            if name.endswith("read_string"):
                self.handles[args[0]][1] = end; return data[pos:end]
            while pos < len(data) and data[pos].isspace(): pos += 1
            end = pos
            while end < len(data) and not data[end].isspace(): end += 1
            self.handles[args[0]][1] = end
            return float(data[pos:end])
        if name == "get_string": return args[1] or "name"
        if name in ("game_save", "game_load"): self.files.setdefault(args[0], "snapshot"); return 0
        if name == "draw_text": self.draw.append(tuple(args)); return 0
        if name.startswith("draw_get_"): return 1 if name.endswith("alpha") else 0
        if name.startswith("draw_"): return 0
        if name == "place_free": return True
        if name == "collision_rectangle": return -4
        if name == "instance_destroy":
            if getattr(self, "_with_key", None) in self.instances:
                self.instances.pop(self._with_key, None)
            return 0
        if name in ("instance_create", "instance_create_depth"):
            obj_id = int(args[-1])
            self.instances[obj_id] = {"x": args[0], "y": args[1]}
            return obj_id
        if name == "game_get_speed": return self.values["room_speed"]
        if name == "game_set_speed": self.values["room_speed"] = args[0]; return 0
        functions = {"min": min, "max": max, "floor": math.floor, "round": round,
                     "power": pow, "string": lambda x: str(int(x)) if isinstance(x, float) and x.is_integer() else str(x),
                     "string_length": len, "string_replace_all": lambda a, b, c: a.replace(b, c),
                     "sin": math.sin, "abs": abs, "chr": chr,
                     "lengthdir_y": lambda length, angle: -length * math.sin(math.radians(angle))}
        if name in functions: return functions[name](*args)
        raise NotImplementedError((name, args))

    def run(self, code):
        try:
            self.block(Snippet(code).block())
            return False
        except Exit:
            return True

    def block(self, statements):
        for command, *args in statements:
            if command == "set": self.set(args[0], self.expr(args[1]))
            elif command == "call": self.expr(args[0])
            elif command == "exit": raise Exit
            elif command == "if": self.block(args[1] if self.expr(args[0]) else (args[2] or []))
            elif command == "while":
                count = 0
                while self.expr(args[0]):
                    self.block(args[1]); count += 1
                    if count > 10000: raise AssertionError("unbounded snippet loop")
            elif command == "with":
                target = self.expr(args[0])
                prev_key = getattr(self, "_with_key", None)
                for key, instance in list(self.instances.items()):
                    if target == -3 or key == target or instance.get("object_index") == target:
                        self._with_key = key
                        prev_id = self.values.get("id")
                        previous = {k: self.values.get(k) for k in instance}
                        self.values.update(instance)
                        if "object_index" not in instance and 0 <= key < 100000:
                            previous["object_index"] = self.values.get("object_index")
                            self.values["object_index"] = key
                        self.values["id"] = instance.get("id", 100001 + int(key))
                        self.block(args[1])
                        instance.update({k: self.values[k] for k in instance})
                        self.values.update(previous)
                        self.values["id"] = prev_id
                self._with_key = prev_key
            else: raise NotImplementedError(command)
