# wcpix.py - the pixel loops of wcgfx.py in viper, for the PC emulation.
#
# The Thumby uses the assembler versions in wcasm.py; wcgfx.py falls back
# to these if that module is not on the device. The parameters are
# explained there. tool/wc1_asm.py compares the two.

import sys

if sys.implementation.name == 'cpython':
    # plain access instead of the emulation's pointer objects: faster,
    # and a read outside the picture is an error instead of a zero
    def ptr8(a):
        return a

    def ptr16(a):
        return memoryview(a).cast('H')

    def ptr32(a):
        return getattr(a, '_data', a)


@micropython.viper
def fill(fb, col: int, first: int, groups: int):
    f = ptr16(fb)
    i = first << 4
    n = i + (groups << 4)
    while i < n:
        f[i] = col
        i += 1


@micropython.viper
def spans(fb, pal, src, par):
    f = ptr16(fb)
    pl = ptr16(pal)
    s = ptr8(src)
    p = ptr32(par)
    di = p[0]
    si = p[1]
    w = p[2]
    h = p[3]
    while h > 0:
        e = si + w
        while si < e:
            pix = s[si]
            if pix != 0:
                f[di] = pl[pix]
            si += 1
            di += 1
        si += p[4]
        di += p[5] >> 1
        h -= 1


@micropython.viper
def turn(fb, pal, src, par):
    f = ptr16(fb)
    pl = ptr16(pal)
    s = ptr8(src)
    p = ptr32(par)
    di = p[0]
    a = p[6]
    c = p[7]
    um = p[10]
    vm = p[11]
    sw = p[12]
    h = p[2]
    while h > 0:
        u = p[4]
        v = p[5]
        n = p[1]
        while n > 0 and (u | v | (um - u) | (vm - v)) < 0:
            u += a
            v += c
            di += 1
            n -= 1
        while n > 0 and (u | v | (um - u) | (vm - v)) >= 0:
            pix = s[(v >> 16) * sw + (u >> 16)]
            if pix != 0:
                f[di] = pl[pix]
            u += a
            v += c
            di += 1
            n -= 1
        di += n + (p[3] >> 1)
        p[4] = p[4] + p[8]
        p[5] = p[5] + p[9]
        h -= 1
    p[2] = 0
