#!/usr/bin/env python3
"""Check games/wingcommander/wcasm.py without a Thumby.

Runs its assembler functions in a small interpreter of the Thumb
instructions they use, on random pictures and numbers, and compares what
they draw and return with the PC's versions in wcpix.py. Every memory
access is checked: a byte outside the frame buffer, palette, picture or
parameters is an error, and so is a result that needs more than 32 bits.
It also checks the operand limits of MicroPython's inline
assembler, the range of short branches and that r4-r12 and the stack come
back unchanged, and estimates cycles per pixel.

    python3 tool/wc1_asm.py
"""
import ast
import os
import random
import struct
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
import wcmath as M                                             # noqa: E402
import wcpix                                                   # noqa: E402

M32 = 0xFFFFFFFF


def single(x):
    """x rounded to the 32 bits of the chip's floating point."""
    return struct.unpack('<f', struct.pack('<f', x))[0]


def bits(x):
    return struct.unpack('<I', struct.pack('<f', x))[0]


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
        # these and the floating point ones are 4 bytes long, all others 2
        self.at = [0]
        for op, a, line in self.code:
            self.at.append(self.at[-1] + (4 if op[0] == 'v' or op in (
                'bl', 'sdiv', 'udiv', 'movw', 'movt') else 2))
        for i, (op, a, line) in enumerate(self.code):
            self.check(i, op, a, line)

    @staticmethod
    def operand(x):
        if isinstance(x, ast.Name):
            if x.id == 'lr':
                return ('lr', 14)
            return (x.id[0], int(x.id[1:])) if x.id[0] in 'rs' and \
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
        if op in ('vldr', 'vstr'):
            if kinds != ['s', 'mem'] or a[0][1] > 15 or a[1][1] > 7 or \
                    a[1][2] % 4 or not 0 <= a[1][2] <= 1020:
                bad('form')
            return
        if op == 'bx':
            if kinds != ['lr']:
                bad('form')
            return
        if op[0] == 'v':
            # s0 to s15 may be changed by a function
            want = {'vmov': (['s', 'r'], ['r', 's']),
                    'vadd': (['s', 's', 's'],), 'vsub': (['s', 's', 's'],),
                    'vmul': (['s', 's', 's'],), 'vdiv': (['s', 's', 's'],),
                    'vsqrt': (['s', 's'],), 'vcvt_f32_s32': (['s', 's'],),
                    'vcvt_s32_f32': (['s', 's'],)}.get(op, ())
            if kinds not in want or max(x[1] for x in a) > 15:
                bad('form')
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
        elif op == 'mov':
            if kinds != ['r', 'i'] or not 0 <= a[1][1] <= 255:
                bad('form')
        elif op in ('movw', 'movt'):
            if kinds != ['r', 'i'] or not 0 <= a[1][1] <= 65535:
                bad('form')
        elif op in ('lsl', 'lsr', 'asr'):
            if kinds != ['r', 'r'] and (kinds != ['r', 'r', 'i'] or
                                        not 1 <= a[2][1] <= 31):
                bad('form')
        elif op in ('orr', 'and_', 'eor', 'mul', 'neg'):
            if kinds != ['r', 'r']:
                bad('form')
        elif op in ('sdiv', 'udiv'):
            if kinds != ['r', 'r', 'r']:
                bad('form')
        elif op == 'cmp':
            if kinds != ['r', 'r'] and (
                    kinds != ['r', 'i'] or not 0 <= a[1][1] <= 255):
                bad('form')
        elif op == 'bl':
            if kinds != ['label']:
                bad('form')
        elif op in ('b', 'beq', 'bne', 'blt', 'bgt', 'bge', 'ble', 'bpl',
                    'bmi', 'bhi', 'bls'):
            if kinds != ['label']:
                bad('form')
            dist = self.at[self.labels[a[0][1]]] - self.at[i] - 4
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
        s = [0] * 16
        for i, v in enumerate(args):
            r[i] = v & M32
        stack = []
        z = n = c = v = False
        pc = cycles = 0
        lr = None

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
                r[a[0][1]] = r[a[1][1]] if a[1][0] == 'r' else a[1][1]
                if a[1][0] == 'i':
                    n, z = nz(a[1][1])
            elif op == 'movw':
                r[a[0][1]] = a[1][1]
            elif op == 'movt':
                r[a[0][1]] = r[a[0][1]] & 0xFFFF | a[1][1] << 16
            elif op in ('vldr', 'vstr'):
                d, o = find((r[a[1][1]] + a[1][2]) & M32, 4)
                if (r[a[1][1]] + a[1][2]) & 3:
                    raise Fault('%s line %d: unaligned' % (self.name, line))
                if op == 'vldr':
                    s[a[0][1]] = int.from_bytes(d[o:o + 4], 'little')
                    cycles += 1
                else:
                    d[o:o + 4] = s[a[0][1]].to_bytes(4, 'little')
            elif op == 'vmov':
                if a[0][0] == 's':
                    s[a[0][1]] = r[a[1][1]]
                else:
                    r[a[0][1]] = s[a[1][1]]
            elif op == 'vcvt_f32_s32':
                s[a[0][1]] = bits(float(signed(s[a[1][1]])))
            elif op == 'vcvt_s32_f32':
                x = int(struct.unpack('<f', struct.pack(
                    '<I', s[a[1][1]]))[0])
                s[a[0][1]] = max(-(1 << 31), min((1 << 31) - 1, x)) & M32
            elif op[0] == 'v':
                x, y = (struct.unpack('<f', struct.pack('<I', s[k[1]]))[0]
                        for k in (a[-2] if len(a) > 2 else a[1], a[-1]))
                s[a[0][1]] = bits(
                    x + y if op == 'vadd' else x - y if op == 'vsub'
                    else x * y if op == 'vmul' else x / y if op == 'vdiv'
                    else y ** 0.5)
                cycles += 13 if op in ('vdiv', 'vsqrt') else 0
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
                    y = r[a[1][1]] if a[1][0] == 'r' else a[1][1]
                else:
                    x = r[a[1][1]]
                    y = r[a[2][1]] if a[2][0] == 'r' else a[2][1]
                res = x + y if op == 'add' else x - y
                n, z = nz(res)
                c = (x & M32) >= (y & M32) if op != 'add' else res > M32
                sx, sy = signed(x), signed(y)
                ss = sx + sy if op == 'add' else sx - sy
                v = not -(1 << 31) <= ss < (1 << 31)
                if op != 'cmp':
                    r[a[0][1]] = res & M32
            elif op in ('lsl', 'lsr', 'asr'):
                x = r[a[len(a) - 2][1]]
                k = a[2][1] if len(a) > 2 else r[a[1][1]] & 255
                res = (x << k if op == 'lsl' else x >> k if op == 'lsr'
                       else signed(x) >> k) & M32
                r[a[0][1]] = res
                n, z = nz(res)
            elif op in ('orr', 'and_', 'eor', 'mul', 'neg'):
                x, y = r[a[0][1]], r[a[1][1]]
                if op == 'mul' and not -(1 << 31) <= \
                        signed(x) * signed(y) < 1 << 31:
                    raise Fault('%s line %d: too much for 32 bits' % (
                        self.name, line))
                res = (x | y if op == 'orr' else x & y if op == 'and_' else
                       x ^ y if op == 'eor' else x * y if op == 'mul' else
                       -y) & M32
                r[a[0][1]] = res
                n, z = nz(res)
            elif op in ('sdiv', 'udiv'):
                x, y = r[a[1][1]], r[a[2][1]]
                if op == 'sdiv':
                    x, y = signed(x), signed(y)
                if y == 0:
                    raise Fault('%s line %d: division by 0' % (
                        self.name, line))
                res = abs(x) // abs(y)
                r[a[0][1]] = (res if (x < 0) == (y < 0) else -res) & M32
                cycles += 7
            elif op == 'bl':
                lr = pc
                pc = self.labels[a[0][1]]
                cycles += 2
            elif op == 'bx':
                pc = lr
                cycles += 2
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
                        or op == 'bpl' and not n or op == 'bmi' and n \
                        or op == 'blt' and n != v \
                        or op == 'bge' and n == v \
                        or op == 'ble' and (z or n != v) \
                        or op == 'bgt' and not z and n == v \
                        or op == 'bhi' and c and not z \
                        or op == 'bls' and (z or not c):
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
        self.result = signed(r[0])
        if self.name != 'mag' and not -(1 << 30) <= self.result < 1 << 30:
            raise Fault('%s returns %#x, which would make garbage' % (
                self.name, r[0]))
        return cycles


def check_numbers(fn, rnd):
    """The arithmetic and the letters against wcpix.py: the same numbers go
    through both, and every table they write to must agree."""
    cost = {}
    BASE = 0x20000000
    one = M.matrix()

    def ints(v):
        return array('i', v)

    def run(name, *args, near=0, returns=True):
        """args: integers and tables. near: how far a number in a table may
        be off (the PC calculates with 64 bits, the chip with 32)."""
        mem = []
        regs = []
        mine = []
        for a in args:
            if isinstance(a, int):
                regs.append(a)
                mine.append(a)
                continue
            raw = bytearray(a.tobytes() if isinstance(a, array) else a)
            base = BASE + 0x20000 * len(mem)
            mem.append((base, raw, name))
            regs.append(base)
            mine.append(a[:])
        c = fn[name].run(regs, mem)
        cost.setdefault(name, []).append(c)
        want = getattr(wcpix, name)(*mine)
        got = fn[name].result
        if returns and got != want:
            raise Fault('%s%r is %r, not %r' % (name, args, got, want))
        k = 0
        for a in mine:
            if isinstance(a, int):
                continue
            raw = mem[k][1]
            k += 1
            if name == 'place' and got == 0:
                break                   # not to be drawn
            if isinstance(a, array):
                b = array(a.typecode, bytes(raw))
                if max([abs(x - y) for x, y in zip(a, b)] + [0]) > near:
                    raise Fault('%s%r: %r, not %r' % (name, args, b, a))
            elif bytes(raw) != bytes(a):
                raise Fault('%s: pictures differ' % name)
        return got, mine

    def vector(r):
        return [rnd.randint(-r, r) for _ in range(3)]

    def turned():
        m = one[:]
        M.yaw(m, rnd.randint(-180, 180))
        M.pitch(m, rnd.randint(-90, 90))
        M.roll(m, rnd.randint(-180, 180))
        return m

    def size_of(*v):
        """mag() as single precision numbers have it."""
        x, y, z = (single(float(i)) for i in v)
        n = single(single(x * x) + single(y * y))
        return int(single(single(n + single(z * z)) ** 0.5))
    dirs = M.view_dirs()
    real = wcpix.mag
    wcpix.mag = size_of
    for k in range(3000):
        run('mag', *vector(10 ** rnd.randint(1, 8)))
        r = 10 ** rnd.randint(1, 7)
        run('degrees', *vector(r)[:2], M.TAN)
        run('degrees', *rnd.choice(((0, 0), (0, r), (r, 0), (r, r), (-r, r),
                                    (0, -r), (-r, 0), (r, -r))), M.TAN)
        n = rnd.randint(0, 44)
        r = rnd.choice((300, 3000, 60000))
        things = ints([rnd.randint(-r, r) if i % 4 < 3 else
                       rnd.randint(0, 900) for i in range(n * 4 + 1)])
        run('near', things, rnd.randint(0, n), n,
            ints(vector(r // 2) + [rnd.randint(1, 1700)]))
        m = turned()
        for i in range(9):
            m[i] += rnd.randint(-300, 300)
        if k % 5 == 0:
            m[6:9] = ints(vector(10 ** rnd.randint(1, 8)))
        run('fix', m, near=2, returns=False)
        m = turned()
        run('thrust', m, ints(vector(rnd.choice((900, 200000)))),
            rnd.randint(0, 9000), rnd.randint(0, 9000), returns=False)
        eye = turned()
        run('shape', m, ints(vector(10 ** rnd.randint(1, 4) * 4) +
                             list(eye[3:6])), dirs, M.TAN)
        run('enter', m, ints([0] * 130), rnd.randrange(26) * 5,
            ints([M.isin(k), M.icos(k), M.isin(k * 7), M.icos(k * 7)]),
            returns=False)
    # the pictures: a camera, a window and what is in front of it
    seen = 0
    for k in range(400):
        cam = turned()
        x0, y0 = rnd.randint(0, 40), rnd.randint(0, 40)
        x1, y1 = rnd.randint(70, 128), rnd.randint(70, 112)
        view = ints([0] * wcgfx.VIEW)
        eye = vector(10 ** rnd.randint(1, 8))
        view[0:3] = ints(eye)
        view[3] = rnd.choice((0, rnd.randint(0, 255)))
        view[4:12] = ints((x0, y0, x1, y1, (x0 + x1) // 2, (y0 + y1) // 2,
                           64, 77))
        view[12:16] = ints((rnd.randint(30, 97), rnd.randint(30, 97),
                            rnd.randint(3, 30), rnd.randint(3, 30)))
        n = rnd.randint(0, 44)
        T = wcgfx.TABLE
        table = ints([0] * (T * n + 1))
        for j in range(n):
            # most of them ahead
            d = 10 ** rnd.uniform(1.5, 5)
            side = rnd.choice((0.3, 1.5, 20))
            a, b = (rnd.uniform(-side, side) for _ in range(2))
            for i in range(3):
                table[j * T + i] = eye[i] + max(-(1 << 29), min(
                    1 << 29, int(d * (cam[6 + i] + a * cam[i] +
                                      b * cam[3 + i]) / 64)))
                table[j * T + 3 + i] = rnd.randint(-200000, 200000)
            table[j * T + 6] = rnd.choice((30, 200, 1700))
        got, (_, found, order, _) = run('objects', cam, table, view, n,
                                        near=1 << 30)
        # of the objects that were not found nothing has to agree
        order = order.tolist()
        raw = view[:]
        mem = [(BASE, bytearray(cam.tobytes()), ''),
               (BASE + 0x20000, bytearray(table.tobytes()), ''),
               (BASE + 0x40000, bytearray(raw.tobytes()), '')]
        fn['objects'].run([b for b, _, _ in mem] + [n], mem)
        mine = array('i', bytes(mem[1][1]))
        if array('i', bytes(mem[2][1])).tolist() != order:
            raise Fault('objects: another order')
        for i in order[16:16 + got]:
            j = i & 63
            seen += 1
            if mine[j * T:j * T + T] != found[j * T:j * T + T]:
                raise Fault('objects: number %d differs' % j)
            view[60] = rnd.choice((64, 256, 700, 2000))
            view[61] = rnd.choice((8, 16, 32, 64))
            frames = bytes(rnd.randint(1, 100) for _ in range(8 * 20))
            s, (view, _, _, _) = run('size', view, found, frames,
                                     j << 8 | rnd.randrange(20))
            if s:
                view[65] = rnd.randint(0, view[62])
                view[66] = rnd.randint(0, view[63])
                view[67] = rnd.randrange(4)
                a = rnd.choice((0, rnd.randrange(360)))
                view[68] = M.icos(a)
                view[69] = M.isin(a)
                run('place', view, found, j, ints([0] * 13))
        fb = bytearray(32768)
        spot = ints(vector(10 ** rnd.randint(0, 6)) + [0xFFFF])
        if k % 4 == 0:
            spot[0:3] = ints(cam[6:9])
            if k % 8:
                spot[0] = -spot[0]
                spot[1] = -spot[1]
                spot[2] = -spot[2]
        b = bytearray(fb)
        wcpix.blip(b, cam, view, spot)
        fn['blip'].run([BASE, BASE + 0x20000, BASE + 0x40000, BASE + 0x60000],
                       [(BASE, fb, ''),
                        (BASE + 0x20000, bytearray(cam.tobytes()), ''),
                        (BASE + 0x40000, bytearray(view.tobytes()), ''),
                        (BASE + 0x60000, bytearray(spot.tobytes()), '')])
        i, j = (x.find(255) // 2 for x in (fb, b))
        if (i < 0) != (j < 0) or \
                max(abs(i % 128 - j % 128), abs(i // 128 - j // 128)) > 1:
            raise Fault('blip: %d, not %d' % (i, j))
        # stars and dust
        box = ints([0] * 17)
        box[0:8] = view[4:12]
        box[8:11] = ints(eye)
        box[11:14] = ints(vector(20000))
        sd = array('i')
        for j in range(26):
            v = [cam[6 + i] + rnd.uniform(-1, 1) * cam[i] +
                 rnd.uniform(-1, 1) * cam[3 + i] for i in range(3)]
            n = 16383 / sum(i * i for i in v) ** 0.5
            sd.extend([int(i * n) for i in v] + [
                rnd.randrange(65536) | rnd.choice((0, 65536)),
                rnd.randrange(5)])
        run('stars', bytearray(32768), cam, sd, box, returns=False)
        specks = array('i')
        for j in range(15):
            d = rnd.choice((30, 300, 1500))
            a, b = (rnd.uniform(-1, 1) for _ in range(2))
            specks.extend(eye[i] + int(d * (
                cam[6 + i] + a * cam[i] + b * cam[3 + i]) / 64)
                for i in range(3))
        run('dust', cam, specks, box, ints([0] * 75), near=1 << 30)
        n, (_, _, _, want) = run('dust', cam, specks, box, ints([0] * 75),
                                 near=1 << 30)
        out = bytearray(300)
        fn['dust'].run([BASE, BASE + 0x20000, BASE + 0x40000, BASE + 0x60000],
                       [(BASE, bytearray(cam.tobytes()), ''),
                        (BASE + 0x20000, bytearray(specks.tobytes()), ''),
                        (BASE + 0x40000, bytearray(box.tobytes()), ''),
                        (BASE + 0x60000, out, '')])
        if array('i', bytes(out))[:n] != want[:n]:
            raise Fault('dust: %r, not %r' % (
                array('i', bytes(out))[:n], want[:n]))
        run('lost', cam, specks, box, ints(eye + [rnd.choice((30, 200))]),
            near=1 << 30)
        # letters, also half outside
        wide = 1 + (k & 1)
        h = rnd.randint(5, 11)
        font = bytes([h, wide]) + bytes(
            rnd.randint(2, 9) for _ in range(256)) + bytes(
            rnd.randrange(256) for _ in range(256 * h * wide))
        text = bytes(rnd.randrange(256) for _ in range(rnd.randint(0, 25)))
        x, y = rnd.randint(-40, 140), rnd.randint(-12, 130)
        a = bytearray(32768)
        b = bytearray(32768)

        def letters(fb, font, s, par):
            got, (a, _, _, _) = run('letters', fb, font, s, par, near=1 << 30)
            fb[:] = a
            return got
        wcgfx.letters = letters
        end = wcgfx.text(a, font, text, len(text), x, y, 0x1234)
        wcgfx.letters = wcpix.letters
        for ch in text:
            for row in range(h):
                for col in range(8 * wide):
                    byte = font[258 + (ch * h + row) * wide + col // 8]
                    if byte & 0x80 >> col % 8 and 0 <= y + row < 128 and \
                            0 <= x + col < 128:
                        struct.pack_into('<H', b, (
                            (y + row) * 128 + x + col) * 2, 0x1234)
            x += font[2 + ch]
        if a != b or end != x:
            raise Fault('text differs')
    wcpix.mag = real
    for name in fn:
        if name in cost:
            print('%-7s %5d calls agree, %3d instructions, %5d cycles' % (
                name, len(cost[name]), len(fn[name].code),
                sum(cost[name]) // len(cost[name])))
    print('%d objects on the screen, %d bytes of code' % (
        seen, sum(f.at[-1] for f in fn.values())))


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

    viper = (wcpix.fill, wcpix.spans, wcpix.turn, wcpix.turn_axis)
    asm = tuple(on_asm(n) for n in ('fill', 'spans', 'turn', 'turn_axis'))
    pal = bytearray(rnd.randrange(256) for _ in range(512))
    pixels = [0]

    def both(draw):
        a = bytearray(rnd.randrange(256) for _ in range(32768))
        b = bytearray(a)
        wcgfx.fill, wcgfx.spans, wcgfx.turn, wcgfx.turn_axis = viper
        draw(a)
        wcgfx.fill, wcgfx.spans, wcgfx.turn, wcgfx.turn_axis = asm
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
        if k % 4 == 0:
            p[4] = f if k & 8 else -f
            p[5] = 0
            p[6] = 0
            p[7] = f if k & 16 else -f
        both(lambda fb: wcgfx.blit_rs(fb, pal, pic, w, h, p))
        both(lambda fb: wcgfx.fill_rows(fb, y0, y1, rnd.choice(
            (0, 0xFFFF, 0x8410, 0x1234)) if False else (k * 0x1357) & 0xFFFF))
    for name, (calls, cyc) in sorted(done.items()):
        print('%-6s %4d calls agree, %d instructions' % (
            name, calls, len(fn[name].code)))
    check_numbers(fn, rnd)
    # a cockpit-sized picture, half of it transparent
    pic = bytes(0 if 20 < i // 128 < 68 else 7 for i in range(128 * 96))
    done.clear()
    wcgfx.fill, wcgfx.spans, wcgfx.turn, wcgfx.turn_axis = asm
    fb = bytearray(32768)
    wcgfx.blit_indexed(fb, pal, pic, 0, 16, 128, 96, 16, 112)
    print('cockpit: %.1f cycles a pixel, %.2f ms at 250 MHz' % (
        done['spans'][1] / len(pic), done['spans'][1] / 250000))
    pic = bytes(7 for i in range(64 * 64))
    done.clear()
    wcgfx.blit_rs(fb, pal, pic, 64, 64, [64, 64, 32 << 16, 32 << 16, 32768,
                                         0, 0, 32768, 0, 0, 128, 128])
    axis = done['turn_axis'] if 'turn_axis' in done else done['turn']
    print('scaled full screen: %.1f cycles a pixel, %.2f ms' % (
        axis[1] / 16384, axis[1] / 250000))
    print('ok')


if __name__ == '__main__':
    main()
