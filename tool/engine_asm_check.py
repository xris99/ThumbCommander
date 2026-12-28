#!/usr/bin/env python3
"""
Check the engine's drawing assembler without a device.

Runs the functions of display/color_asm.py and display/grayscale_asm.py in
a small interpreter of the Thumb instructions they use, and compares

  * each function with a plain Python version of what it should do, and the
    ThumbyColor's also with pc/color_pix.py, which draws on the PC;
  * the sprite functions of color.py and grayscale.py around them with a
    pixel by pixel version of the same drawing.

Every memory access is checked, and so are the operand limits, the range
of the branches and that r8 to r12 come back unchanged. It cannot see
whether viper accepts the code (that is the build), nor how fast it is
(tool/engine_draw_speed.py, on the device).

    python3 tool/engine_asm_check.py [--iterations 200] [--seed N]
"""
import argparse
import ast
import os
from array import array
import random
import sys

M32 = 0xFFFFFFFF
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
DISPLAY = os.path.join(ROOT, "thumby_engine", "display")
BUFF_SIZE = 360
COLOR_SIZE = 128 * 128 * 2
NAMES = ("fb", "src1", "src2", "src", "pal", "par", "dst", "extra")
BASES = {name: 0x20000000 + i * 0x10000 for i, name in enumerate(NAMES)}


class Fault(Exception):
    pass


def signed(value):
    value &= M32
    return value - (1 << 32) if value & 0x80000000 else value


def check_slice(data, offset, size):
    if offset < 0 or offset + size > len(data):
        raise IndexError("reference access outside buffer at %d for %d bytes" % (offset, size))


def get16(data, offset):
    check_slice(data, offset, 2)
    return int.from_bytes(data[offset:offset + 2], "little")


def put16(data, offset, value):
    check_slice(data, offset, 2)
    data[offset:offset + 2] = (value & 0xFFFF).to_bytes(2, "little")


def get32(data, offset):
    check_slice(data, offset, 4)
    return int.from_bytes(data[offset:offset + 4], "little")


def put32(data, offset, value):
    check_slice(data, offset, 4)
    data[offset:offset + 4] = (value & M32).to_bytes(4, "little")


def write_params(buf, values):
    for i, value in enumerate(values):
        put32(buf.data, i * 4, value)


def param_summary(values, table=10):
    count = values[2] if len(values) > 2 else 0
    return "par=%s deltas=%s" % (values[:10], values[table:table + count])


class Buf:
    def __init__(self, name, data, base=None, guard=16):
        self.name = name
        self.data = bytearray(data)
        self.base = BASES[name] if base is None else base
        self.guard = bytearray([0xA5]) * guard

    def clone(self):
        return Buf(self.name, self.data, self.base, len(self.guard))


class Memory:
    def __init__(self, bufs):
        self.bufs = list(bufs)

    def access(self, address, size):
        if address & (size - 1):
            raise Fault("unaligned %d-byte access at %#x" % (size, address))
        for buf in self.bufs:
            if buf.base <= address and address + size <= buf.base + len(buf.data):
                return buf.data, address - buf.base
        raise Fault("access outside memory at %#x for %d bytes" % (address, size))

    def check_guards(self):
        for buf in self.bufs:
            if buf.guard != bytearray([0xA5]) * len(buf.guard):
                raise Fault("%s guard bytes were modified" % buf.name)


def clone_bufs(bufs):
    return {name: buf.clone() for name, buf in bufs.items()}


def random_bytes(rnd, size):
    return bytearray(rnd.randrange(256) for _ in range(size))


def make_bufs(specs):
    return {name: Buf(name, data) for name, data in specs.items()}


def addr(bufs, name, offset=0):
    return bufs[name].base + offset


class Thumb:
    def __init__(self, node, path):
        self.name = node.name
        self.path = path
        args = [arg.arg for arg in node.args.args]
        if args != ["r0", "r1", "r2", "r3"][:len(args)]:
            raise Fault("%s: expected r0-r3 arguments" % self.name)
        self.code = []
        self.labels = {}
        for statement in node.body:
            if not isinstance(statement, ast.Expr) or not isinstance(statement.value, ast.Call):
                raise Fault("%s line %d: expected an instruction call" % (self.name, statement.lineno))
            call = statement.value
            if call.keywords or not isinstance(call.func, ast.Name):
                raise Fault("%s line %d: invalid instruction" % (self.name, statement.lineno))
            op = call.func.id
            if op == "label":
                if len(call.args) != 1 or not isinstance(call.args[0], ast.Name):
                    raise Fault("%s line %d: invalid label" % (self.name, statement.lineno))
                label = call.args[0].id
                if label in self.labels:
                    raise Fault("%s line %d: duplicate label %s" % (self.name, statement.lineno, label))
                self.labels[label] = len(self.code)
                continue
            operands = [self.operand(value) for value in call.args]
            self.code.append((op, operands, statement.lineno))
        for i, (op, operands, line) in enumerate(self.code):
            self.check(i, op, operands, line)

    @staticmethod
    def integer(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            value = Thumb.integer(node.operand)
            if value is not None:
                return -value if isinstance(node.op, ast.USub) else value
        return None

    @classmethod
    def operand(cls, node):
        if isinstance(node, ast.Name):
            if node.id.startswith("r") and node.id[1:].isdigit():
                return "r", int(node.id[1:])
            return "label", node.id
        value = cls.integer(node)
        if value is not None:
            return "i", value
        if isinstance(node, ast.List) and len(node.elts) == 2:
            base = node.elts[0]
            offset = cls.integer(node.elts[1])
            if isinstance(base, ast.Name) and base.id.startswith("r") and base.id[1:].isdigit() and offset is not None:
                return "mem", int(base.id[1:]), offset
        if isinstance(node, ast.Set):
            registers = []
            for element in node.elts:
                if not isinstance(element, ast.Name) or not element.id.startswith("r") or not element.id[1:].isdigit():
                    raise Fault("invalid register set")
                registers.append(int(element.id[1:]))
            return "set", tuple(sorted(registers))
        raise Fault("invalid operand %s" % ast.dump(node))

    @staticmethod
    def low(operand):
        return operand[0] == "r" and 0 <= operand[1] < 8

    def bad(self, line, op, reason):
        raise Fault("%s line %d: %s %s" % (self.name, line, op, reason))

    def check(self, index, op, args, line):
        kinds = [arg[0] for arg in args]
        if op == "mov":
            if kinds == ["r", "r"]:
                if not all(self.low(arg) for arg in args):
                    self.bad(line, op, "needs r0-r7")
            elif kinds == ["r", "i"]:
                if not self.low(args[0]) or not 0 <= args[1][1] <= 255:
                    self.bad(line, op, "invalid destination or immediate")
            else:
                self.bad(line, op, "expected register or immediate form")
            return
        if op in ("and_", "orr", "eor"):
            if kinds != ["r", "r"] or not all(self.low(arg) for arg in args):
                self.bad(line, op, "expected two low registers")
            return
        if op in ("lsl", "lsr", "asr"):
            if kinds != ["r", "r", "i"] or not all(self.low(arg) for arg in args[:2]) or not 0 <= args[2][1] <= 31:
                self.bad(line, op, "expected low registers and shift 0..31")
            return
        if op in ("add", "sub"):
            if kinds == ["r", "i"]:
                if not self.low(args[0]) or not 0 <= args[1][1] <= 255:
                    self.bad(line, op, "invalid immediate form")
            elif kinds == ["r", "r"]:
                if not all(self.low(arg) for arg in args):
                    self.bad(line, op, "needs r0-r7")
            elif kinds == ["r", "r", "r"]:
                if not all(self.low(arg) for arg in args):
                    self.bad(line, op, "needs r0-r7")
            elif kinds == ["r", "r", "i"]:
                if not all(self.low(arg) for arg in args[:2]) or not 0 <= args[2][1] <= 7:
                    self.bad(line, op, "invalid three-operand immediate")
            else:
                self.bad(line, op, "unknown arithmetic form")
            return
        if op == "cmp":
            if kinds == ["r", "r"]:
                if not all(self.low(arg) for arg in args):
                    self.bad(line, op, "needs r0-r7")
            elif kinds == ["r", "i"]:
                if not self.low(args[0]) or not 0 <= args[1][1] <= 255:
                    self.bad(line, op, "invalid immediate form")
            else:
                self.bad(line, op, "expected register or immediate form")
            return
        if op in ("ldr", "str", "ldrb", "strb", "ldrh", "strh"):
            if kinds != ["r", "mem"] or not self.low(args[0]) or not self.low(("r", args[1][1])):
                self.bad(line, op, "expected low register memory form")
            size = {"b": 1, "h": 2}.get(op[3:], 4)
            offset = args[1][2]
            if offset < 0 or offset % size or offset // size > 31:
                self.bad(line, op, "invalid memory offset")
            return
        if op in ("push", "pop"):
            if kinds != ["set"] or not args[0][1] or any(reg > 7 for reg in args[0][1]):
                self.bad(line, op, "expected low register set")
            return
        if op in ("b", "beq", "bne", "bpl", "blt"):
            if kinds != ["label"] or args[0][1] not in self.labels:
                self.bad(line, op, "unknown label")
            distance = (self.labels[args[0][1]] - index - 1) * 2
            low, high = (-2048, 2046) if op == "b" else (-256, 254)
            if not low <= distance <= high:
                self.bad(line, op, "branch out of range %d" % distance)
            return
        self.bad(line, op, "unknown instruction")

    def run(self, args, memory):
        if len(args) != 4:
            raise Fault("%s: expected four arguments" % self.name)
        registers = [(0x11110000 + i) & M32 for i in range(13)]
        saved = registers[:]
        for i, value in enumerate(args):
            registers[i] = value & M32
        stack = []
        n = z = c = v = False
        pc = 0
        steps = 0

        def set_nz(value):
            nonlocal n, z
            value &= M32
            n = bool(value & 0x80000000)
            z = value == 0

        def add_flags(x, y, result):
            nonlocal c, v
            x &= M32
            y &= M32
            total = x + y
            c = total > M32
            result &= M32
            set_nz(result)
            ss = signed(x) + signed(y)
            v = not -(1 << 31) <= ss < (1 << 31)

        def sub_flags(x, y, result):
            nonlocal c, v
            x &= M32
            y &= M32
            c = x >= y
            result &= M32
            set_nz(result)
            ss = signed(x) - signed(y)
            v = not -(1 << 31) <= ss < (1 << 31)

        while pc < len(self.code):
            op, a, line = self.code[pc]
            pc += 1
            steps += 1
            if steps > 2000000:
                raise Fault("%s does not end after %d instructions" % (self.name, steps))
            try:
                if op == "mov":
                    registers[a[0][1]] = registers[a[1][1]] if a[1][0] == "r" else a[1][1] & M32
                elif op in ("ldr", "str", "ldrb", "strb", "ldrh", "strh"):
                    size = {"b": 1, "h": 2}.get(op[3:], 4)
                    address = (registers[a[1][1]] + a[1][2]) & M32
                    data, offset = memory.access(address, size)
                    if op[0] == "l":
                        registers[a[0][1]] = int.from_bytes(data[offset:offset + size], "little")
                    else:
                        data[offset:offset + size] = (registers[a[0][1]] & ((1 << (size * 8)) - 1)).to_bytes(size, "little")
                elif op in ("add", "sub", "cmp"):
                    if op == "cmp":
                        x = registers[a[0][1]]
                        y = registers[a[1][1]] if a[1][0] == "r" else a[1][1]
                        result = (x - y) & M32
                        sub_flags(x, y, result)
                    elif len(a) == 2:
                        destination = a[0][1]
                        x = registers[destination]
                        y = registers[a[1][1]] if a[1][0] == "r" else a[1][1]
                        result = (x + y if op == "add" else x - y) & M32
                        if op == "add":
                            add_flags(x, y, result)
                        else:
                            sub_flags(x, y, result)
                        registers[destination] = result
                    else:
                        destination = a[0][1]
                        x = registers[a[1][1]]
                        y = registers[a[2][1]] if a[2][0] == "r" else a[2][1]
                        result = (x + y if op == "add" else x - y) & M32
                        if op == "add":
                            add_flags(x, y, result)
                        else:
                            sub_flags(x, y, result)
                        registers[destination] = result
                elif op in ("lsl", "lsr", "asr"):
                    value = registers[a[1][1]]
                    shift = a[2][1]
                    if op == "lsl":
                        result = (value << shift) & M32
                        if shift:
                            c = bool((value >> (32 - shift)) & 1)
                    elif op == "lsr":
                        result = value >> shift
                        if shift:
                            c = bool((value >> (shift - 1)) & 1)
                    else:
                        result = (signed(value) >> shift) & M32
                        if shift:
                            c = bool((value >> (shift - 1)) & 1)
                    registers[a[0][1]] = result
                    set_nz(result)
                elif op in ("and_", "orr", "eor"):
                    if op == "and_":
                        result = registers[a[0][1]] & registers[a[1][1]]
                    elif op == "orr":
                        result = registers[a[0][1]] | registers[a[1][1]]
                    else:
                        result = registers[a[0][1]] ^ registers[a[1][1]]
                    registers[a[0][1]] = result & M32
                    set_nz(result)
                elif op == "push":
                    for reg in reversed(a[0][1]):
                        stack.append(registers[reg])
                elif op == "pop":
                    for reg in a[0][1]:
                        if not stack:
                            raise Fault("%s line %d: pop from empty stack" % (self.name, line))
                        registers[reg] = stack.pop()
                else:
                    take = op == "b" or op == "beq" and z or op == "bne" and not z or op == "bpl" and not n or op == "blt" and n != v
                    if take:
                        pc = self.labels[a[0][1]]
            except Fault as exc:
                if str(exc).startswith(self.name + " line"):
                    raise
                raise Fault("%s line %d: %s" % (self.name, line, exc)) from None
        if stack:
            raise Fault("%s leaves %d words on the stack" % (self.name, len(stack)))
        if registers[8:13] != saved[8:13]:
            raise Fault("%s changes callee-saved r8-r12" % self.name)
        registers[4:8] = saved[4:8]
        memory.check_guards()
        return registers


def load_thumb(path):
    with open(path, "r", encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)
    result = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            result[node.name] = Thumb(node, path)
    return result


class Reporter:
    def __init__(self, limit):
        self.limit = limit
        self.cases = 0
        self.failures = 0
        self.shown = 0

    def fail(self, case, message):
        self.failures += 1
        if self.shown < self.limit:
            print("FAIL %s: %s" % (case, message))
            self.shown += 1

    def finish(self):
        if self.failures > self.shown:
            print("... %d additional failures suppressed" % (self.failures - self.shown))
        print("checked %d differential cases; %d failures" % (self.cases, self.failures))
        return 1 if self.failures else 0


def first_difference(actual, expected, ignore=()):
    for name, buf in actual.items():
        if name in ignore:
            continue
        other = expected[name]
        if buf.data != other.data:
            index = next(i for i, (a, b) in enumerate(zip(buf.data, other.data)) if a != b)
            return "%s[%d]: expected %02x, assembly %02x" % (name, index, other.data[index], buf.data[index])
        if buf.guard != other.guard:
            return "%s guard bytes differ" % name
    return None


def compare_case(reporter, thumb, bufs, args, reference, case, ignore=()):
    reporter.cases += 1
    actual = clone_bufs(bufs)
    expected = clone_bufs(bufs)
    try:
        thumb.run(args, Memory(actual.values()))
    except Fault as exc:
        reporter.fail(case, "assembly: %s" % exc)
        return
    reference(expected)
    difference = first_difference(actual, expected, ignore)
    if difference:
        reporter.fail(case, difference)


def compare_high_level(reporter, reference, assembly, bufs, case, ignore=("par",)):
    reporter.cases += 1
    actual = clone_bufs(bufs)
    expected = clone_bufs(bufs)
    try:
        assembly(actual)
    except Fault as exc:
        reporter.fail(case, "assembly: %s" % exc)
        return
    reference(expected)
    difference = first_difference(actual, expected, ignore)
    if difference:
        reporter.fail(case, difference)


def gray_fill_ref(bufs, colour, words, shading_offset):
    data = bufs["fb"].data
    first = M32 if colour & 1 else 0
    second = M32 if colour & 2 else 0
    for i in range(words):
        put32(data, i * 4, first)
        put32(data, shading_offset + i * 4, second)


def gray_blit_row_ref(bufs, par, scaled=False):
    fb = bufs["fb"].data
    src1 = bufs["src1"].data
    src2 = bufs["src2"].data
    destination = par[0]
    source1 = par[1]
    source2 = par[1]
    count = par[2]
    dst_mask = par[3] & 0xFF
    dst_inverse = par[4] & 0xFF
    src_mask = par[5] & 0xFF
    key = par[6] & M32
    flags = par[7] & M32
    shading_offset = par[9]
    table = par[8] // 4
    for i in range(count):
        value = 1 if src1[source1] & src_mask else 0
        if flags & 1 and src2[source2] & src_mask:
            value |= 2
        if value != key:
            if value & 1:
                fb[destination] |= dst_mask
            else:
                fb[destination] &= dst_inverse
            if not scaled or flags & 1:
                shading = destination + shading_offset
                if value & 2:
                    fb[shading] |= dst_mask
                else:
                    fb[shading] &= dst_inverse
        delta = par[table + i]
        source1 += delta
        source2 += delta
        destination += 1
    put32(bufs["par"].data, 8 * 4, par[8] + count * 4)


def pc_gray_blit(bufs, shaded, x, y, width, height, key, mirror_x, mirror_y):
    fb = bufs["fb"].data
    src1 = bufs["src1"].data
    src2 = bufs["src2"].data
    if x + width < 0 or x >= 72 or y + height < 0 or y >= 40 or width <= 0 or height <= 0:
        return
    stride = width
    srcx = 0
    srcy = 0
    dstx = x
    dsty = y
    sdx = 1
    if mirror_x:
        sdx = -1
        srcx += width - 1
        if dstx < 0:
            srcx += dstx
            width += dstx
            dstx = 0
    elif dstx < 0:
        srcx = -dstx
        width += dstx
        dstx = 0
    if dstx + width > 72:
        width = 72 - dstx
    if mirror_y:
        srcy = height - 1
        if dsty < 0:
            srcy += dsty
            height += dsty
            dsty = 0
    elif dsty < 0:
        srcy = -dsty
        height += dsty
        dsty = 0
    if dsty + height > 40:
        height = 40 - dsty
    if width <= 0 or height <= 0:
        return
    srco = (srcy >> 3) * stride + srcx
    srcm = 1 << (srcy & 7)
    dsto = (dsty >> 3) * 72 + dstx
    dstm = 1 << (dsty & 7)
    dstim = 255 - dstm
    while height != 0:
        srcco = srco
        dstco = dsto
        for _ in range(width):
            value = 1 if src1[srcco] & srcm else 0
            if shaded and src2[srcco] & srcm:
                value |= 2
            if key == -1 or value != key:
                if value & 1:
                    fb[dstco] |= dstm
                else:
                    fb[dstco] &= dstim
                if value & 2:
                    fb[dstco + BUFF_SIZE] |= dstm
                else:
                    fb[dstco + BUFF_SIZE] &= dstim
            srcco += sdx
            dstco += 1
        dstm <<= 1
        if dstm & 0x100:
            dsto += 72
            dstm = 1
            dstim = 0xFE
        else:
            dstim = 255 - dstm
        if mirror_y:
            srcm >>= 1
            if srcm == 0:
                srco -= stride
                srcm = 0x80
        else:
            srcm <<= 1
            if srcm & 0x100:
                srco += stride
                srcm = 1
        height -= 1


class ParamArray:
    def __init__(self, buf):
        self.buf = buf

    def __getitem__(self, index):
        return signed(get32(self.buf.data, index * 4))

    def __setitem__(self, index, value):
        put32(self.buf.data, index * 4, value)


def wrapper_module(path, class_name, names, extra=()):
    with open(path, "r", encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)
    cls = next(node for node in tree.body
               if isinstance(node, ast.ClassDef) and node.name == class_name)
    body = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in extra:
            node.decorator_list = []
            body.append(node)
    for node in cls.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            node.decorator_list = []
            body.append(node)
    module = ast.Module(body=body, type_ignores=[])
    ast.fix_missing_locations(module)
    return module


class GrayAsmAdapter:
    def __init__(self, bufs, functions):
        self.bufs = bufs
        self.functions = functions

    def fill(self, draw, colour, words, shd_off):
        self.functions["fill"].run(
            (addr(self.bufs, "fb"), colour, words, shd_off),
            Memory(self.bufs.values()))

    def blit_row(self, draw, src1, src2, par):
        self.functions["blit_row"].run(
            (addr(self.bufs, "fb"), addr(self.bufs, "src1"),
             addr(self.bufs, "src2"), addr(self.bufs, "par")),
            Memory(self.bufs.values()))


class ColorAsmAdapter:
    def __init__(self, bufs, functions):
        self.bufs = bufs
        self.functions = functions

    def fill(self, draw, colour, words, dummy):
        self.functions["fill"].run(
            (addr(self.bufs, "fb"), colour, words, 0),
            Memory(self.bufs.values()))

    def blit_rgb_row(self, draw, src, dummy, par):
        self.functions["blit_rgb_row"].run(
            (addr(self.bufs, "fb"), addr(self.bufs, "src"),
             addr(self.bufs, "src"), addr(self.bufs, "par")),
            Memory(self.bufs.values()))

    def scaled_row(self, draw, src, dummy, par):
        self.functions["scaled_row"].run(
            (addr(self.bufs, "fb"), addr(self.bufs, "src"),
             addr(self.bufs, "src"), addr(self.bufs, "par")),
            Memory(self.bufs.values()))

    def copy32(self, dst, src, words, dummy):
        self.functions["copy32"].run(
            (addr(self.bufs, "dst"), addr(self.bufs, "src"), words, 0),
            Memory(self.bufs.values()))


def fpdiv(a, b):
    return a if (b >> 3) == 0 else ((a << 3) // (b >> 3)) << 10


def gray_wrapper(bufs, functions):
    path = os.path.join(DISPLAY, "grayscale.py")
    names = ("fill", "blit", "blitScaled")
    module = wrapper_module(path, "Grayscale", names)
    ns = {"array": array, "_WIDTH": 72, "_HEIGHT": 40,
          "_BUFF_SIZE": BUFF_SIZE, "_BUFF_INT_SIZE": BUFF_SIZE // 4,
          "_asm": GrayAsmAdapter(bufs, functions), "ptr32": lambda a: a,
          "_blit_par": ParamArray(bufs["par"])}
    exec(compile(module, path, "exec"), ns)
    cls = type("GrayWrapper", (object,), {})
    for name in names:
        setattr(cls, name, ns[name])
    obj = object.__new__(cls)
    obj.drawBuffer = bufs["fb"].data
    return obj


def color_wrapper(bufs, functions):
    path = os.path.join(DISPLAY, "color.py")
    names = ("fill", "drawSprite", "drawSpriteWithScale",
             "_blit_scaled", "_blit_rows", "_copy_to_engine")
    module = wrapper_module(path, "ColorDisplay", names)
    ns = {"array": array, "_asm": ColorAsmAdapter(bufs, functions),
          "_row_par": ParamArray(bufs["par"]), "_COPY_WORDS": 8192,
          "ptr32": lambda a: a, "fpdiv": fpdiv, "ticks_ms": lambda: 0,
          "TICK_CLEARS": True, "back_fb_data": lambda: bufs["dst"].data}
    exec(compile(module, path, "exec"), ns)
    cls = type("ColorWrapper", (object,), {})
    for name in names:
        setattr(cls, name, ns[name])
    obj = object.__new__(cls)
    obj.buffer = bufs["fb"].data
    obj._begun = 0
    return obj


def asm_gray_blit(bufs, functions, shaded, x, y, width, height, key, mirror_x, mirror_y):
    wrapper = gray_wrapper(bufs, functions)
    src = bufs["src1"].data
    if shaded:
        src = (src, bufs["src2"].data)
    wrapper.blit(src, x, y, width, height, key, mirror_x, mirror_y)


def pc_gray_blit_scaled(bufs, shaded, x, y, width, height, key, mirror_x, mirror_y, scale, real_width):
    fb = bufs["fb"].data
    src1 = bufs["src1"].data
    src2 = bufs["src2"].data
    if x + width < 0 or x > 71 or y + height < 0 or y > 39 or width <= 0 or height <= 0:
        return
    x_start = int(x)
    y_start = int(y)
    y_first = max(0, -y_start)
    blit_height = height
    if y_start + height > 40:
        blit_height = 40 - y_start
    x_first = max(0, -x_start)
    blit_width = width
    if x_start + width > 72:
        blit_width = 72 - x_start
    if x_first >= blit_width or y_first >= blit_height:
        return
    for dy in range(y_first, blit_height):
        sy = (((height - 1 - dy) if mirror_y else dy) * scale) >> 8
        for dx in range(x_first, blit_width):
            sx = (((width - 1 - dx) if mirror_x else dx) * scale) >> 8
            source = (sy >> 3) * real_width + sx
            value = 1 if src1[source] & (1 << (sy & 7)) else 0
            if shaded and src2[source] & (1 << (sy & 7)):
                value |= 2
            if value != key:
                pixel = ((y_start + dy) >> 3) * 72 + x_start + dx
                bit = 1 << ((y_start + dy) & 7)
                if value & 1:
                    fb[pixel] |= bit
                else:
                    fb[pixel] &= 0xFF ^ bit
                if shaded:
                    if value & 2:
                        fb[pixel + BUFF_SIZE] |= bit
                    else:
                        fb[pixel + BUFF_SIZE] &= 0xFF ^ bit


def asm_gray_blit_scaled(bufs, functions, shaded, x, y, width, height, key, mirror_x, mirror_y, scale, real_width):
    wrapper = gray_wrapper(bufs, functions)
    src = bufs["src1"].data
    if shaded:
        src = (src, bufs["src2"].data)
    wrapper.blitScaled(src, x, y, width, height, key, mirror_x, mirror_y,
                       scale, real_width)



def color_fill_ref(bufs, colour, words):
    colour &= 0xFFFF
    value = (colour << 16) | colour
    for i in range(words):
        put32(bufs["fb"].data, i * 4, value)


def color_blit_rgb_row_ref(bufs, par):
    fb = bufs["fb"].data
    src = bufs["src"].data
    destination, source, count, key = par[:4]
    for i in range(count):
        value = get16(src, source + i * 2)
        if value != (key & M32):
            put16(fb, destination + i * 2, value)


def color_scaled_row_ref(bufs, par):
    fb = bufs["fb"].data
    src = bufs["src"].data
    destination, source, count, key, flags = par[:5]
    for i in range(count):
        value = get16(src, source)
        if not flags & 1 or value != (key & M32):
            put16(fb, destination + i * 2, value)
        source += par[5 + i]


def color_copy32_ref(bufs, words):
    dst = bufs["dst"].data
    src = bufs["src"].data
    for i in range(words):
        put32(dst, i * 4, get32(src, i * 4))


def pc_color_blit(bufs, sw, sh, stride, x, y, key, indexed):
    fb = bufs["fb"].data
    src = bufs["src"].data
    pal = bufs["pal"].data
    if sw <= 0 or sh <= 0:
        return
    dx = x
    dy = y
    sx = 0
    sy = 0
    w = sw
    h = sh
    if dx < 0:
        sx = -dx
        w += dx
        dx = 0
    if dy < 0:
        sy = -dy
        h += dy
        dy = 0
    if dx >= 128 or dy >= 128:
        return
    if dx + w > 128:
        w = 128 - dx
    if dy + h > 128:
        h = 128 - dy
    if w <= 0 or h <= 0:
        return
    bpp = 1 if indexed else 2
    for row in range(h):
        for col in range(w):
            source = ((sy + row) * stride + sx + col) * bpp
            destination = ((dy + row) * 128 + dx + col) * 2
            if indexed:
                index = src[source]
                if index != key:
                    put16(fb, destination, get16(pal, index * 2))
            else:
                value = get16(src, source)
                if value != key:
                    put16(fb, destination, value)


def asm_color_blit(bufs, functions, sw, sh, stride, x, y, key, indexed):
    if indexed:
        raise ValueError("indexed framebuffer blits use the firmware path")
    wrapper = color_wrapper(bufs, functions)
    sprite = type("Sprite", (object,), {})()
    sprite.frame_data = bufs["src"].data
    sprite.width = sw
    sprite.height = sh
    sprite.x = x
    sprite.y = y
    sprite.key = key
    wrapper.drawSprite(sprite)


def pc_color_scaled(bufs, x, y, width, height, key, real_width, scale, mirror_x, mirror_y):
    fb = bufs["fb"].data
    src = bufs["src"].data
    if x + width < 0 or x >= 128 or y + height < 0 or y >= 128 or width <= 0 or height <= 0:
        return
    x_start = int(x)
    y_start = int(y)
    y_first = max(0, -y_start)
    blit_height = height
    if y_start + height > 128:
        blit_height = 128 - y_start
    x_first = max(0, -x_start)
    blit_width = width
    if x_start + width > 128:
        blit_width = 128 - x_start
    if x_first >= blit_width or y_first >= blit_height:
        return
    for dy in range(y_first, blit_height):
        sy = (((height - 1 - dy) if mirror_y else dy) * scale) >> 8
        for dx in range(x_first, blit_width):
            sx = (((width - 1 - dx) if mirror_x else dx) * scale) >> 8
            value = get16(src, (sy * real_width + sx) * 2)
            if value != key:
                put16(fb, ((y_start + dy) * 128 + x_start + dx) * 2, value)


def asm_color_scaled(bufs, functions, x, y, width, height, key, real_width, scale, mirror_x, mirror_y):
    wrapper = color_wrapper(bufs, functions)
    wrapper._blit_scaled(bufs["src"].data, x, y, width, height, key,
                         real_width, scale, int(mirror_x), int(mirror_y))


def color_pix_ref(name, *args):
    """The same call to pc/color_pix.py, as a reference."""
    from thumby_engine.pc import color_pix

    def reference(bufs):
        values = []
        for arg in args:
            if isinstance(arg, str):
                values.append(ParamArray(bufs[arg]) if arg == "par" else bufs[arg].data)
            else:
                values.append(arg)
        getattr(color_pix, name)(*values)
    return reference


def grayscale_tests(functions, reporter, iterations, seed):
    rnd = random.Random(seed)
    for i in range(iterations):
        words = 90 if i % 3 == 0 else rnd.randint(1, 90)
        colour = rnd.randrange(4) if i % 2 else rnd.randrange(256)
        bufs = make_bufs({"fb": random_bytes(rnd, 720)})
        args = (addr(bufs, "fb"), colour, words, BUFF_SIZE)
        case = "gray.fill seed=%d iter=%d colour=%d words=%d" % (seed, i, colour, words)
        compare_case(reporter, functions["fill"], bufs, args, lambda b: gray_fill_ref(b, colour, words, BUFF_SIZE), case)
    for scaled in (False, True):
        for i in range(iterations):
            count = rnd.randint(1, 8)
            source_offset = rnd.randint(32, 64)
            deltas = [rnd.choice((-1, 0, 1)) for _ in range(count)]
            flags = (3 if rnd.randrange(2) else 0) if scaled else (3 if rnd.randrange(2) else 2)
            key = rnd.choice((0, 1, 2, 3, 4))
            dst_mask = 1 << rnd.randrange(8)
            par = [rnd.randint(0, BUFF_SIZE - count), source_offset, count, dst_mask,
                   255 - dst_mask, 1 << rnd.randrange(8), key, flags, 40, BUFF_SIZE]
            par += deltas + [0] * (82 - len(par) - count)
            bufs = make_bufs({"fb": random_bytes(rnd, 720), "src1": random_bytes(rnd, 256),
                              "src2": random_bytes(rnd, 256), "par": bytearray(82 * 4)})
            write_params(bufs["par"], par)
            args = (addr(bufs, "fb"), addr(bufs, "src1"), addr(bufs, "src2"), addr(bufs, "par"))
            mode = "scaled" if scaled else "normal"
            case = "gray.blit_row-%s seed=%d iter=%d %s" % (mode, seed, i, param_summary(par))
            compare_case(reporter, functions["blit_row"], bufs, args,
                         lambda b: gray_blit_row_ref(b, par, scaled), case)
    high = max(4, iterations // 3)
    for scaled in (False, True):
        for i in range(high):
            if scaled:
                scale = rnd.choice((128, 192, 256, 320, 384, 512))
                width = rnd.randint(1, 16)
                height = rnd.randint(1, 16)
                real_width = max(1, (((width - 1) * scale) >> 8) + 1)
                source_height = max(1, (((height - 1) * scale) >> 8) + 1)
                source_size = real_width * ((source_height + 7) // 8)
                x = rnd.randint(-width - 2, 74)
                y = rnd.randint(-height - 2, 42)
            else:
                scale = 256
                real_width = 0
                width = rnd.randint(1, 12)
                height = rnd.randint(1, 16)
                source_size = width * ((height + 7) // 8)
                x = rnd.randint(-width - 2, 74)
                y = rnd.randint(-height - 2, 42)
            shaded = bool(rnd.randrange(2))
            key = rnd.choice((-1, 0, 1, 2, 3))
            mirror_x = bool(rnd.randrange(2))
            mirror_y = bool(rnd.randrange(2))
            bufs = make_bufs({"fb": random_bytes(rnd, 720), "src1": random_bytes(rnd, source_size),
                              "src2": random_bytes(rnd, source_size), "par": bytearray(82 * 4)})
            if scaled:
                case = "gray.blitScaled seed=%d iter=%d shaded=%d x=%d y=%d width=%d height=%d key=%d mirrorX=%d mirrorY=%d scale=%d realWidth=%d" % (seed, i, shaded, x, y, width, height, key, mirror_x, mirror_y, scale, real_width)
                reference = lambda b: pc_gray_blit_scaled(b, shaded, x, y, width, height, key, mirror_x, mirror_y, scale, real_width)
                assembly = lambda b: asm_gray_blit_scaled(b, functions, shaded, x, y, width, height, key, mirror_x, mirror_y, scale, real_width)
            else:
                case = "gray.blit seed=%d iter=%d shaded=%d x=%d y=%d width=%d height=%d key=%d mirrorX=%d mirrorY=%d" % (seed, i, shaded, x, y, width, height, key, mirror_x, mirror_y)
                reference = lambda b: pc_gray_blit(b, shaded, x, y, width, height, key, mirror_x, mirror_y)
                assembly = lambda b: asm_gray_blit(b, functions, shaded, x, y, width, height, key, mirror_x, mirror_y)
            compare_high_level(reporter, reference, assembly, bufs, case)

def color_tests(functions, reporter, iterations, seed):
    rnd = random.Random(seed)
    for i in range(iterations):
        words = COLOR_SIZE // 4 if i % 4 == 0 else rnd.randint(1, 256)
        colour = rnd.randrange(65536)
        size = max(COLOR_SIZE, words * 4)
        bufs = make_bufs({"fb": random_bytes(rnd, size)})
        args = (addr(bufs, "fb"), colour, words, 0)
        case = "color.fill seed=%d iter=%d colour=%04x words=%d" % (seed, i, colour, words)
        compare_case(reporter, functions["fill"], bufs, args, lambda b: color_fill_ref(b, colour, words), case)
        compare_case(reporter, functions["fill"], bufs, args, color_pix_ref("fill", "fb", colour, words, 0), "pc " + case)
    for i in range(iterations):
        count = rnd.randint(1, 16)
        destination = rnd.randrange(0, 256, 2)
        source = rnd.randrange(0, 256, 2)
        key = rnd.choice((0, 1, 255, 256, 65535, 65536))
        par = [destination, source, count, key]
        bufs = make_bufs({"fb": random_bytes(rnd, 512), "src": random_bytes(rnd, 512),
                          "pal": random_bytes(rnd, 512), "par": bytearray(16)})
        write_params(bufs["par"], par)
        args = (addr(bufs, "fb"), addr(bufs, "src"), addr(bufs, "pal"), addr(bufs, "par"))
        case = "color.blit_rgb_row seed=%d iter=%d %s" % (seed, i, par)
        compare_case(reporter, functions["blit_rgb_row"], bufs, args,
                     lambda b: color_blit_rgb_row_ref(b, par), case)
        compare_case(reporter, functions["blit_rgb_row"], bufs, args,
                     color_pix_ref("blit_rgb_row", "fb", "src", "src", "par"), "pc " + case)
    for i in range(iterations):
        count = rnd.randint(1, 16)
        destination = rnd.randrange(0, 256, 2)
        positions = [rnd.randint(16, 100)]
        for _ in range(count - 1):
            positions.append(max(8, min(120, positions[-1] + rnd.choice((-2, -1, 0, 1, 2)))))
        deltas = [(positions[j + 1] - positions[j]) * 2 for j in range(count - 1)] + [0]
        source = positions[0] * 2
        key = rnd.choice((0, 1, 0x1234, 0xFFFF, 0x10000))
        flags = rnd.randrange(2)
        par = [destination, source, count, key, flags] + deltas
        par += [0] * (134 - len(par))
        bufs = make_bufs({"fb": random_bytes(rnd, 512), "src": random_bytes(rnd, 512),
                          "par": bytearray(134 * 4)})
        write_params(bufs["par"], par)
        args = (addr(bufs, "fb"), addr(bufs, "src"), addr(bufs, "src"), addr(bufs, "par"))
        case = "color.scaled_row seed=%d iter=%d par=%s deltas=%s" % (seed, i, par[:5], deltas)
        compare_case(reporter, functions["scaled_row"], bufs, args, lambda b: color_scaled_row_ref(b, par), case)
        compare_case(reporter, functions["scaled_row"], bufs, args,
                     color_pix_ref("scaled_row", "fb", "src", "src", "par"), "pc " + case)
    for i in range(iterations):
        words = COLOR_SIZE // 4 if i % 4 == 0 else rnd.randint(1, 256)
        size = max(1024, words * 4)
        bufs = make_bufs({"dst": random_bytes(rnd, size), "src": random_bytes(rnd, size)})
        args = (addr(bufs, "dst"), addr(bufs, "src"), words, 0)
        case = "color.copy32 seed=%d iter=%d words=%d" % (seed, i, words)
        compare_case(reporter, functions["copy32"], bufs, args, lambda b: color_copy32_ref(b, words), case)
        compare_case(reporter, functions["copy32"], bufs, args, color_pix_ref("copy32", "dst", "src", words, 0), "pc " + case)
    high = max(4, iterations // 3)
    for i in range(high):
        sw = rnd.randint(1, 12) if i % 4 else rnd.randint(100, 140)
        sh = rnd.randint(1, 10)
        stride = sw
        x = rnd.choice((rnd.randint(-sw - 2, 130), rnd.randint(-sw, 0), rnd.randint(128 - sw, 128)))
        y = rnd.choice((rnd.randint(-sh - 2, 130), rnd.randint(-sh, 0), rnd.randint(128 - sh, 128)))
        key = rnd.choice((-1, 0, 1, 0x1234, 65535, 65536))
        source_size = stride * sh * 2
        bufs = make_bufs({"fb": random_bytes(rnd, COLOR_SIZE), "src": random_bytes(rnd, source_size),
                          "pal": random_bytes(rnd, 512), "par": bytearray(16)})
        case = "color.blit-rgb seed=%d iter=%d sw=%d sh=%d stride=%d x=%d y=%d key=%d" % (seed, i, sw, sh, stride, x, y, key)
        reference = lambda b: pc_color_blit(b, sw, sh, stride, x, y, key, False)
        assembly = lambda b: asm_color_blit(b, functions, sw, sh, stride, x, y, key, False)
        compare_high_level(reporter, reference, assembly, bufs, case)
    for i in range(high):
        scale = rnd.choice((128, 192, 256, 320, 384, 512))
        width = rnd.randint(1, 12) if i % 4 else rnd.randint(100, 180)
        height = rnd.randint(1, 12)
        real_width = max(1, (((width - 1) * scale) >> 8) + 1)
        source_height = max(1, (((height - 1) * scale) >> 8) + 1)
        source_size = real_width * source_height * 2
        x = rnd.choice((rnd.randint(-width - 2, 130), rnd.randint(-width, 0), rnd.randint(128 - width, 128)))
        y = rnd.choice((rnd.randint(-height - 2, 130), rnd.randint(-height, 0), rnd.randint(128 - height, 128)))
        key = rnd.choice((-1, 0, 1, 0x1234, 65535, 65536))
        mirror_x = bool(rnd.randrange(2))
        mirror_y = bool(rnd.randrange(2))
        bufs = make_bufs({"fb": random_bytes(rnd, COLOR_SIZE), "src": random_bytes(rnd, source_size),
                          "par": bytearray(134 * 4)})
        case = "color.scaled seed=%d iter=%d x=%d y=%d width=%d height=%d key=%d mirrorX=%d mirrorY=%d scale=%d realWidth=%d" % (seed, i, x, y, width, height, key, mirror_x, mirror_y, scale, real_width)
        reference = lambda b: pc_color_scaled(b, x, y, width, height, key, real_width, scale, mirror_x, mirror_y)
        assembly = lambda b: asm_color_scaled(b, functions, x, y, width, height, key, real_width, scale, mirror_x, mirror_y)
        compare_high_level(reporter, reference, assembly, bufs, case)


def directed_tests(grayscale, color, reporter):
    for colour in (0x10000, -1):
        bufs = make_bufs({"fb": bytearray(64)})
        compare_case(reporter, color["fill"], bufs,
                     (addr(bufs, "fb"), colour, 16, 0),
                     lambda b: color_fill_ref(b, colour, 16),
                     "color.fill-directed colour=%s" % colour)
    bufs = make_bufs({"fb": bytearray(COLOR_SIZE),
                      "dst": bytearray(COLOR_SIZE),
                      "src": bytearray((i * 17) & 255 for i in range(COLOR_SIZE)),
                      "par": bytearray(16)})
    def copy_assembly(b):
        wrapper = color_wrapper(b, color)
        wrapper.buffer = b["src"].data
        wrapper._copy_to_engine()
    compare_high_level(reporter, lambda b: color_copy32_ref(b, 8192),
                       copy_assembly, bufs, "color.copy_to_engine-directed")
    bufs = make_bufs({"fb": bytearray(720), "src": bytearray([0x11, 0x11, 0x22, 0x22, 0x33, 0x33]),
                      "par": bytearray(134 * 4)})
    par = [0, 0, 3, 0xFFFF, 1, 2, 2, 0] + [0] * (134 - 8)
    write_params(bufs["par"], par)
    compare_case(reporter, color["scaled_row"], bufs,
                 (addr(bufs, "fb"), addr(bufs, "src"), addr(bufs, "src"), addr(bufs, "par")),
                 lambda b: color_scaled_row_ref(b, par),
                 "color.scaled_row-directed src=[1111,2222,3333] par=%s deltas=[2,2,0]" % par[:5])


def pc_framebuffer_tests(reporter):
    from thumby_engine.pc import framebuf
    reporter.cases += 1
    src = framebuf.FrameBuffer(bytearray([0, 1]), 2, 1, framebuf.GS8)
    palette = framebuf.FrameBuffer(bytearray([0x11, 0x11, 0x22, 0x22]),
                                   2, 1, framebuf.RGB565)
    data = bytearray([0xAA, 0xAA, 0xAA, 0xAA])
    dst = framebuf.FrameBuffer(data, 2, 1, framebuf.RGB565)
    dst.blit(src, 0, 0, 0x1111, palette)
    expected = bytearray([0xAA, 0xAA, 0x22, 0x22])
    if data != expected:
        reporter.fail("pc.framebuf-palette-key", "palette lookup must precede key comparison")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check display Thumb assembly with PC-only differential tests")
    parser.add_argument("--seed", type=lambda value: int(value, 0), default=0xE16)
    parser.add_argument("--iterations", type=int, default=60)
    parser.add_argument("--max-failures", type=int, default=40)
    args = parser.parse_args(argv)
    if args.iterations < 1 or args.max_failures < 1:
        parser.error("iterations and max-failures must be positive")
    try:
        grayscale = load_thumb(os.path.join(DISPLAY, "grayscale_asm.py"))
        color = load_thumb(os.path.join(DISPLAY, "color_asm.py"))
        expected_gray = {"fill", "blit_row"}
        expected_color = {"fill", "blit_rgb_row", "scaled_row", "copy32"}
        if not expected_gray <= set(grayscale) or not expected_color <= set(color):
            raise Fault("missing display assembly functions")
    except (OSError, SyntaxError, Fault) as exc:
        print("ASSEMBLY %s" % exc)
        return 1
    reporter = Reporter(args.max_failures)
    directed_tests(grayscale, color, reporter)
    pc_framebuffer_tests(reporter)
    grayscale_tests(grayscale, reporter, args.iterations, args.seed)
    color_tests(color, reporter, args.iterations, args.seed + 0x10000)
    return reporter.finish()


if __name__ == "__main__":
    sys.exit(main())
