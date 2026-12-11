"""Decode GMS VM instructions and lift common stack expressions to GML."""

from dataclasses import dataclass
import json

from ..models import Cursor, FormatError


OPCODES = {
    0x07: "conv", 0x08: "mul", 0x09: "div", 0x0A: "rem", 0x0B: "mod",
    0x0C: "add", 0x0D: "sub", 0x0E: "and", 0x0F: "or", 0x10: "xor",
    0x11: "neg", 0x12: "not", 0x13: "shl", 0x14: "shr", 0x15: "cmp",
    0x45: "pop", 0x84: "pushi", 0x86: "dup", 0x99: "callv", 0x9C: "ret",
    0x9D: "exit", 0x9E: "popz", 0xB6: "b", 0xB7: "bt", 0xB8: "bf",
    0xBA: "pushenv", 0xBB: "popenv", 0xC0: "push", 0xC1: "pushloc",
    0xC2: "pushglb", 0xC3: "pushbltn", 0xD9: "call", 0xFF: "break",
}
OLD = dict(zip(range(3, 0x11), range(7, 0x15))) | {
    0x11: 0x15, 0x12: 0x15, 0x13: 0x15, 0x14: 0x15, 0x15: 0x15, 0x16: 0x15,
    0x41: 0x45, 0x82: 0x86, 0x9D: 0x9C, 0x9E: 0x9D, 0x9F: 0x9E,
    0xB7: 0xB6, 0xB8: 0xB7, 0xB9: 0xB8, 0xBB: 0xBA, 0xBC: 0xBB, 0xDA: 0xD9,
}
OLD_OPCODE = {new: old for old, new in OLD.items() if new != 0x15} | {
    0x84: 0xC0, 0xC1: 0xC0, 0xC2: 0xC0, 0xC3: 0xC0
}
PUSHES = {0x84, 0xC0, 0xC1, 0xC2, 0xC3}
BRANCHES = {0xB6, 0xB7, 0xB8, 0xBA, 0xBB}
OPERATORS = {
    0x08: "*", 0x09: "/", 0x0A: "div", 0x0B: "mod", 0x0C: "+",
    0x0D: "-", 0x0E: "&", 0x0F: "|", 0x10: "^", 0x13: "<<", 0x14: ">>",
}
COMPARISONS = {1: "<", 2: "<=", 3: "==", 4: "!=", 5: ">=", 6: ">"}
SCOPES = {-1: "self", -2: "other", -3: "all", -4: "noone", -5: "global",
          -6: "builtin", -7: "local", -9: "stacktop", -15: "arg", -16: "static"}


def signed(value, bits):
    sign = 1 << (bits - 1)
    return (value ^ sign) - sign


@dataclass(frozen=True)
class Instruction:
    address: int
    opcode: int
    word: int
    size: int
    operand: int | float | None = None
    target: int | None = None
    comparison: int = 0

    @property
    def type1(self):
        return (self.word >> 16) & 15

    @property
    def type2(self):
        return (self.word >> 20) & 15

    @property
    def instance(self):
        return signed(self.word & 65535, 16)

    @property
    def ref_type(self):
        return (self.operand >> 24) & 0xF8 if isinstance(self.operand, int) else 0


@dataclass
class Code:
    index: int
    name: str
    header: int
    address: int
    length: int
    locals: int = 0
    arguments: int = 0
    offset: int = 0
    instructions: tuple[Instruction, ...] = ()
    _gml: str | None = None


@dataclass
class Reference:
    name: str
    name_pointer: int
    string_id: int
    occurrences: list[int]
    instance: int = 0
    variable_id: int = 0


def instructions(data, address, length, version):
    cur = Cursor(data, address, address + length)
    while cur.pos < cur.end:
        pos = cur.pos
        word = cur.u()
        raw = word >> 24
        op = OLD.get(raw, raw) if version <= 14 else raw
        typ = (word >> 16) & 15
        operand = None
        target = None
        comp = 0
        if op not in OPCODES:
            raise FormatError(f"未知 GMS VM 操作码 0x{raw:02X}（偏移 0x{pos:X}）")
        if op in PUSHES:
            if typ in (0, 3):
                operand, = cur.read("d" if typ == 0 else "q")
            elif typ == 1:
                operand, = cur.read("f")
            elif typ in (2, 4, 5, 6):
                operand = cur.u()
                if typ == 2:
                    operand = signed(operand, 32)
            elif typ == 15:
                operand = signed(word & 65535, 16)
        elif (op == 0x45 and typ != 15) or op == 0xD9 or (op == 0xFF and typ == 2):
            operand = cur.u()
        elif op in BRANCHES:
            distance = word & 0xFFFFFF
            if not (op == 0xBB and distance == 0xF00000):
                bits = 24 if version <= 14 else 23
                target = pos + signed(distance & ((1 << bits) - 1), bits) * 4
        elif op == 0x15:
            comp = raw - 0x10 if version <= 14 else (word >> 8) & 255
        yield Instruction(pos, op, word, cur.pos - pos, operand, target, comp)


def disassemble(code, references):
    lines = []
    for ins in code.instructions:
        ref = references.get(ins.address)
        arg = ""
        if ins.target is not None:
            arg = f" -> {ins.target - code.address:+06X}"
        elif ins.opcode == 0xBB and (ins.word & 0xFFFFFF) == 0xF00000:
            arg = " -> <drop>"
        elif ins.operand is not None:
            arg = f" {ins.operand!r}"
        if ref:
            arg += f" [{ref.name}]"
        if ins.comparison:
            arg += f" {COMPARISONS.get(ins.comparison, ins.comparison)}"
        lines.append(f"{ins.address - code.address:06X}  {ins.word:08X}  "
                     f"{OPCODES[ins.opcode]}{arg}")
    return "\n".join(lines)


def decompile(code, references, strings, *, stores=None):
    """Recover structured forward conditions and preserve other control flow as labels."""
    if code._gml is not None and stores is None:
        return code._gml
    items = code.instructions
    end = code.address + code.length
    indices = {ins.address: i for i, ins in enumerate(items)} | {end: len(items)}
    structured_edges = set()
    loop_tests = set()
    for i, ins in enumerate(items):
        target = indices.get(ins.target, -1)
        if ins.opcode == 0xBA and i < target < len(items):
            close = items[target]
            if close.opcode == 0xBB and close.target == items[i + 1].address:
                structured_edges.update((ins.address, close.address))
        elif ins.opcode == 0xB8 and i < target <= len(items):
            close = items[target - 1]
            if close.opcode == 0xB6 and close.target is not None and close.target <= ins.address:
                structured_edges.add(close.address)
                loop_tests.add(ins.address)
    labels = {ins.target for ins in items if ins.target is not None and ins.address not in structured_edges and
              (ins.target <= ins.address or ins.opcode in (0xBA, 0xBB))}
    lines = []

    def label(address):
        return f"L_{address - code.address:04X}"

    def emit(text, depth):
        lines.append("    " * depth + text)

    def walk(first, stop, stack, depth):
        def pop():
            return stack.pop() if stack else "undefined /* stack */"

        def variable(ins):
            ref = references.get(ins.address)
            name = ref.name if ref else f"var_{(ins.operand or 0) & 0xFFFFFF}"
            scope = ins.instance
            prefix = {-5: "global.", -2: "other.", -16: "static."}.get(scope, "")
            if ins.ref_type in (0x00, 0x10, 0x90):
                sub = pop()
                base = pop()
                if scope in (-9, 0):
                    prefix = {"-1": "", "-2": "other.", "-5": "global."}.get(base, base + ".")
                return f"{prefix}{name}[{sub}]"
            if ins.ref_type == 0x80:
                prefix = pop() + "."
            if ins.ref_type == 0xE0:
                prefix = f"({scope + 100000})."
            if scope > 0 and not prefix:
                prefix = f"({scope})."
            return prefix + name

        i = first
        while i < stop:
            ins = items[i]
            op = ins.opcode
            if ins.address in labels:
                emit(f"// {label(ins.address)}:", depth)
            if op in PUSHES:
                ref = references.get(ins.address)
                if ins.type1 == 5:
                    stack.append(variable(ins))
                elif ins.type1 == 6:
                    j = ins.operand
                    stack.append(json.dumps(strings[j], ensure_ascii=False)
                                 if j < len(strings) else f"/* str:{j} */ \"\"")
                elif ref:
                    stack.append(ref.name)
                else:
                    stack.append(str(ins.operand) if ins.operand is not None
                                 else f"/* {OPCODES[op]} type {ins.type1} */ undefined")
            elif op == 0x45 and ins.type1 != 15:
                indexed = ins.ref_type in (0x00, 0x10, 0x90)
                if (ins.type1 == 5) == indexed:
                    name, value = variable(ins), pop()
                else:
                    value, name = pop(), variable(ins)
                if stores is not None:
                    stores[ins.address] = name.partition("[")[0]
                emit(f"{name} = {value};", depth)
            elif op in OPERATORS or op == 0x15:
                right, left = pop(), pop()
                operator = OPERATORS.get(op) if op != 0x15 else COMPARISONS.get(ins.comparison, "==")
                if ins.type1 == ins.type2 == 4:
                    operator = {"&": "&&", "|": "||", "^": "^^"}.get(operator, operator)
                stack.append(f"({left} {operator} {right})")
            elif op in (0x11, 0x12):
                operator = "-" if op == 0x11 else "!" if ins.type1 == 4 else "~"
                stack.append(f"({operator}{pop()})")
            elif op == 0x86:
                count = 1 + (ins.word & 255)
                stack.extend(stack[-count:])
            elif op == 0xD9:
                ref = references.get(ins.address)
                name = ref.name if ref else f"function_{ins.operand & 0xFFFFFF}"
                args = [pop() for _ in range(ins.word & 65535)]
                stack.append(f"{name}({', '.join(args)})")
            elif op == 0x99:
                function, _instance = pop(), pop()
                args = [pop() for _ in range(ins.word & 255)]
                stack.append(f"{function}({', '.join(args)})")
            elif op == 0x9E:
                emit(f"{pop()};", depth)
            elif op == 0x9C:
                emit(f"return {pop()};", depth)
            elif op == 0x9D:
                emit("exit;", depth)
            elif op in (0xB7, 0xB8):
                condition = pop()
                target = indices.get(ins.target, -1)
                if i < target <= stop and depth < 60:
                    condition = condition if op == 0xB8 else f"!({condition})"
                    if ins.address in loop_tests:
                        emit(f"while ({condition}) {{", depth)
                        walk(i + 1, target - 1, stack.copy(), depth + 1)
                        emit("}", depth)
                        i = target
                        continue
                    last = items[target - 1]
                    join = indices.get(last.target, -1) if last.opcode == 0xB6 else -1
                    has_else = target < join <= stop
                    left, right = stack.copy(), stack.copy()
                    start = len(lines)
                    walk(i + 1, target - 1 if has_else else target, left, depth + 1)
                    body = lines[start:]
                    del lines[start:]
                    if has_else:
                        walk(target, join, right, depth + 1)
                        target = join
                    alternative = lines[start:]
                    del lines[start:]
                    if body or alternative:
                        emit(f"if ({condition}) {{", depth)
                        lines.extend(body)
                        if has_else:
                            emit("} else {", depth)
                            lines.extend(alternative)
                        emit("}", depth)
                    if len(left) == len(right):
                        stack[:] = [a if a == b else f"({condition} ? {a} : {b})"
                                    for a, b in zip(left, right)]
                    i = target
                    continue
                condition = condition if op == 0xB7 else f"!({condition})"
                emit(f"// if ({condition}) goto {label(ins.target)}", depth)
            elif (op == 0xBA and (target := indices.get(ins.target, -1)) > i
                  and target < stop and items[target].opcode == 0xBB
                  and items[target].target == items[i + 1].address and depth < 60):
                target_name = pop()
                if target_name == "-3":
                    target_name = "all"
                emit(f"with ({target_name}) {{", depth)
                walk(i + 1, target, stack.copy(), depth + 1)
                emit("}", depth)
                i = target + 1
                continue
            elif op in BRANCHES:
                jump = label(ins.target) if ins.target is not None else "drop"
                subject = " " + pop() if op == 0xBA else ""
                emit(f"// {OPCODES[op]}{subject} {jump}", depth)
            elif op != 0x07:
                emit(f"// {OPCODES[op]} 0x{ins.word:08X}", depth)
            i += 1

    start = indices.get(code.address + code.offset, 0)
    walk(start, len(items), [], 0)
    result = "\n".join(lines)
    if stores is None:
        code._gml = result
    return result

