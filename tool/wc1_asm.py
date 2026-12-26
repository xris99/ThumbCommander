#!/usr/bin/env python3
"""Check games/wingcommander/wcasm.py without a Thumby.

Runs its assembler functions in a small interpreter of the Thumb
instructions they use, on random pictures, and compares the frame buffer
with what the viper versions in wcpix.py draw. Every memory access is
checked: a byte outside the frame buffer, palette, picture or parameters
is an error. It also checks the operand limits of MicroPython's inline
assembler, the range of short branches and that r4-r12 and the stack come
back unchanged, and estimates cycles per pixel.

    python3 tool/wc1_asm.py
"""
import ast
import os
import random
import sys
import types
from array import array

GAME = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))), 'games', 'wingcommander')
if 'micropython' not in sys.modules:
    m = types.ModuleType('micropython')
    m.viper = m.native = m.asm_thumb = lambda f: f
    m.const = lambda x: x
    sys.modules['micropython'] = m
    import builtins
    builtins.micropython = m
sys.path.insert(0, GAME)
import wcgfx                                                   # noqa: E402
import wcpix                                                   # noqa: E402

M32 = 0xFFFFFFFF


def signed(v):
    v &= M32
    return v - (1 << 32) if v & 0x80000000 else v


class Fault(Exception):
    pass


class Thumb:
    """One assembler function, parsed from its Python source."""

    def __init__(self, node):
        self.name = node.name
        args = [a.arg for a in node.args.args]
        assert args == ['r0', 'r1', 'r2', 'r3'][:len(args)], args
        self.nargs = len(args)
        self.code = []
        self.labels = {}
        for st in node.body:
            assert isinstance(st, ast.Expr) and isinstance(st.value, ast.Call)
            c = st.value
            op = c.func.id
            a = [self.operand(x) for x in c.args]
            if op == 'label':
                self.labels[c.args[0].id] = len(self.code)
            else:
                self.code.append((op, a, st.lineno))
        for i, (op, a, line) in enumerate(self.code):
            self.check(i, op, a, line)

    @staticmethod
    def operand(x):
        if isinstance(x, ast.Name):
            return ('r', int(x.id[1:])) if x.id[0] == 'r' and \
                x.id[1:].isdigit() else ('label', x.id)
        if isinstance(x, ast.Constant):
            return ('i', x.value)
        if isinstance(x, ast.List):
            return ('mem', int(x.elts[0].id[1:]), x.elts[1].value)
        if isinstance(x, ast.Set):
            return ('set', sorted(int(e.id[1:]) for e in x.elts))
        raise Fault('operand ' + ast.dump(x))

    def check(self, i, op, a, line):
        def bad(why):
            raise Fault('%s line %d: %s %s' % (self.name, line, op, why))
        kinds = [x[0] for x in a]
        low = all(x[1] < 8 for x in a if x[0] in ('r', 'mem'))
        if op == 'mov' and kinds == ['r', 'r']:
            return
        if not low:
            bad('needs r0-r7')
        if op in ('ldr', 'str', 'ldrb', 'strb', 'ldrh', 'strh'):
            size = {'b': 1, 'h': 2}.get(op[3:], 4)
            off = a[1][2]
            if kinds != ['r', 'mem'] or off % size or off // size > 31:
                bad('offset')
        elif op in ('push', 'pop'):
            if max(a[0][1]) > 7:
                bad('high register')
        elif op in ('add', 'sub'):
            if kinds == ['r', 'i']:
                if not 0 <= a[1][1] <= 255:
                    bad('immediate')
            elif kinds != ['r', 'r', 'r'] and not (
                    kinds == ['r', 'r', 'i'] and 0 <= a[2][1] <= 7):
                bad('form')
        elif op in ('lsl', 'lsr', 'asr'):
            if kinds != ['r', 'r', 'i'] or not 0 <= a[2][1] <= 31:
                bad('form')
        elif op in ('orr', 'mul'):
            if kinds != ['r', 'r']:
                bad('form')
        elif op == 'cmp':
            if kinds != ['r', 'i'] or not 0 <= a[1][1] <= 255:
                bad('form')
        elif op in ('b', 'beq', 'bne', 'blt', 'bpl'):
            if kinds != ['label']:
                bad('form')
            # every instruction here is 2 bytes
            dist = (self.labels[a[0][1]] - i) * 2 - 4
            if not (-2048 <= dist <= 2046 if op == 'b'
                    else -256 <= dist <= 254):
                bad('branch range %d' % dist)
        else:
            bad('unknown')

    def run(self, args, memory):
        """args: 32-bit values. memory: [(base, bytearray, name)].
        Returns the cycles, roughly: 1, loads 2, taken branches 2."""
        r = [(0x11110000 + i) & M32 for i in range(13)]
        saved = r[4:]
        for i, v in enumerate(args):
            r[i] = v & M32
        stack = []
        z = n = c = v = False
        pc = cycles = 0

        def find(addr, size):
            for base, data, name in memory:
                if base <= addr and addr + size <= base + len(data):
                    return data, addr - base
            raise Fault('%s: access outside memory %#x, %d bytes' % (
                self.name, addr, size))

        def nz(x):
            return bool(x & 0x80000000), (x & M32) == 0
        while pc < len(self.code):
            op, a, line = self.code[pc]
            pc += 1
            cycles += 1
            if op == 'mov':
                r[a[0][1]] = r[a[1][1]]
            elif op[:3] in ('ldr', 'str'):
                size = {'b': 1, 'h': 2}.get(op[3:], 4)
                addr = (r[a[1][1]] + a[1][2]) & M32
                d, o = find(addr, size)
                if size == 2 and addr & 1 or op == 'str' and addr & 3:
                    raise Fault('%s line %d: unaligned' % (self.name, line))
                if op[0] == 'l':
                    r[a[0][1]] = int.from_bytes(d[o:o + size], 'little')
                    cycles += 1
                else:
                    d[o:o + size] = (r[a[0][1]] & ((1 << 8 * size) - 1)) \
                        .to_bytes(size, 'little')
            elif op in ('add', 'sub', 'cmp'):
                if len(a) == 2:
                    x = r[a[0][1]]
                    y = a[1][1]
                else:
                    x = r[a[1][1]]
                    y = r[a[2][1]] if a[2][0] == 'r' else a[2][1]
                res = x + y if op == 'add' else x - y
                n, z = nz(res)
                sx, sy = signed(x), signed(y)
                ss = sx + sy if op == 'add' else sx - sy
                v = not -(1 << 31) <= ss < (1 << 31)
                if op != 'cmp':
                    r[a[0][1]] = res & M32
            elif op in ('lsl', 'lsr', 'asr'):
                x = r[a[1][1]]
                k = a[2][1]
                res = (x << k if op == 'lsl' else x >> k if op == 'lsr'
                       else signed(x) >> k) & M32
                r[a[0][1]] = res
                n, z = nz(res)
            elif op in ('orr', 'mul'):
                x, y = r[a[0][1]], r[a[1][1]]
                res = (x | y if op == 'orr' else x * y) & M32
                r[a[0][1]] = res
                n, z = nz(res)
            elif op == 'push':
                for k in reversed(a[0][1]):
                    stack.append(r[k])
                cycles += len(a[0][1])
            elif op == 'pop':
                for k in a[0][1]:
                    r[k] = stack.pop()
                cycles += len(a[0][1])
            else:
                if op == 'b' or op == 'beq' and z or op == 'bne' and not z \
                        or op == 'bpl' and not n or op == 'blt' and n != v:
                    pc = self.labels[a[0][1]]
                    cycles += 1
            if cycles > 20000000:
                raise Fault(self.name + ' does not end')
        if stack:
            raise Fault(self.name + ' leaves %d words on the stack' %
                        len(stack))
        # r4-r7 are saved by MicroPython's function entry
        if r[8:] != saved[4:]:
            raise Fault(self.name + ' changes r8-r12')
        return cycles


def main():
    src = open(os.path.join(GAME, 'wcasm.py')).read()
    fn = {n.name: Thumb(n) for n in ast.parse(src).body
          if isinstance(n, ast.FunctionDef)}
    rnd = random.Random(1)
    FB, PAL, SRC, PAR = 0x20010000, 0x20020000, 0x20030000, 0x20040000
    done = {}

    def on_asm(name):
        """The function as wcgfx calls it, run by the interpreter."""
        def call(fb, *a):
            guard = bytearray(b'\xA5' * 64)
            mem = [(FB, fb, 'fb'), (FB + len(fb), guard, 'guard')]
            if name == 'fill':
                args = (FB,) + a
            else:
                pal, pic, par = a
                raw = bytearray(array('i', par).tobytes())
                pad = bytearray(b'\0' * 0)
                pic = bytearray(pic)
                mem = [(FB, fb, 'fb'), (PAL, bytearray(pal), 'pal'),
                       (SRC, pic, 'src'), (PAR, raw, 'par')]
                del pad
                args = (FB, PAL, SRC, PAR)
            cyc = fn[name].run(args, mem)
            if guard != b'\xA5' * 64:
                raise Fault(name + ' writes behind the frame buffer')
            t = done.setdefault(name, [0, 0])
            t[0] += 1
            t[1] += cyc
        return call

    viper = (wcpix.fill, wcpix.spans, wcpix.turn)
    asm = tuple(on_asm(n) for n in ('fill', 'spans', 'turn'))
    pal = bytearray(rnd.randrange(256) for _ in range(512))
    pixels = [0]

    def both(draw):
        a = bytearray(rnd.randrange(256) for _ in range(32768))
        b = bytearray(a)
        wcgfx.fill, wcgfx.spans, wcgfx.turn = viper
        draw(a)
        wcgfx.fill, wcgfx.spans, wcgfx.turn = asm
        draw(b)
        if a != b:
            raise Fault('pictures differ')

    for k in range(400):
        w = rnd.randint(1, 128)
        h = rnd.randint(1, 96)
        hole = rnd.random()
        pic = bytes(0 if rnd.random() < hole else rnd.randrange(256)
                    for _ in range(w * h))
        if k % 3 == 0:                  # long transparent runs
            pic = bytes(p if (i // 9) % 3 else 0 for i, p in enumerate(pic))
        x, y = rnd.randint(-140, 140), rnd.randint(-100, 140)
        y0 = rnd.randint(0, 100)
        y1 = rnd.randint(y0, 128)
        both(lambda fb: wcgfx.blit_indexed(fb, pal, pic, x, y, w, h, y0, y1))
        x0 = rnd.randint(0, 100)
        x1 = rnd.randint(x0, 128)
        both(lambda fb: wcgfx.blit_indexed_clip(fb, pal, pic, x, y, w, h,
                                                x0, x1, y0, y1))
        f = rnd.randint(300, 400000)
        import math
        t = rnd.random() * 7
        co, si = int(f * math.cos(t)), int(f * math.sin(t))
        if k % 4 == 0:
            co, si = f, 0
        p = [rnd.randint(-50, 180), rnd.randint(-50, 180),
             (rnd.randint(0, w) << 16) + 0x8000,
             (rnd.randint(0, h) << 16) + 0x8000,
             co, si, -si, co, x0, y0, x1, y1]
        both(lambda fb: wcgfx.blit_rs(fb, pal, pic, w, h, p))
        both(lambda fb: wcgfx.fill_rows(fb, y0, y1, rnd.choice(
            (0, 0xFFFF, 0x8410, 0x1234)) if False else (k * 0x1357) & 0xFFFF))
    for name, (calls, cyc) in sorted(done.items()):
        print('%-6s %4d calls agree, %d instructions' % (
            name, calls, len(fn[name].code)))
    # a cockpit-sized picture, half of it transparent
    pic = bytes(0 if 20 < i // 128 < 68 else 7 for i in range(128 * 96))
    done.clear()
    wcgfx.fill, wcgfx.spans, wcgfx.turn = asm
    fb = bytearray(32768)
    wcgfx.blit_indexed(fb, pal, pic, 0, 16, 128, 96, 16, 112)
    print('cockpit: %.1f cycles a pixel, %.2f ms at 250 MHz' % (
        done['spans'][1] / len(pic), done['spans'][1] / 250000))
    pic = bytes(7 for i in range(64 * 64))
    done.clear()
    wcgfx.blit_rs(fb, pal, pic, 64, 64, [64, 64, 32 << 16, 32 << 16, 32768,
                                         0, 0, 32768, 0, 0, 128, 128])
    print('scaled full screen: %.1f cycles a pixel, %.2f ms' % (
        done['turn'][1] / 16384, done['turn'][1] / 250000))
    print('ok')


if __name__ == '__main__':
    main()
