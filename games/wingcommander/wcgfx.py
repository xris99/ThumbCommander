# wcgfx.py - drawing for the Wing Commander renderer.
#
# All drawing goes into the frame buffer display.buffer, 128x128 RGB565.
# Sprites are 8-bit indexed in the game palette, index 0 = transparent;
# the palette is a bytearray of 256 little-endian RGB565 words.
#
# This module clips and prepares; the loops over the pixels are in
# wcasm.py (assembler, on the Thumby) or wcpix.py (viper, on the PC).

from array import array
import sys

try:
    if sys.implementation.name == 'cpython':
        raise ImportError
    from wcasm import fill, spans, turn
except ImportError:
    from wcpix import fill, spans, turn

_par = array('i', [0] * 13)     # the loops' parameters


def blit_rs(fb, pal, src, sw, sh, p):
    """Rotated / scaled / flipped sprite blit.

    p (list of ints):
        0,1   cx, cy    where the sprite's hot spot lands on screen
        2,3   hx, hy    hot spot inside the source, 16.16
        4..7  a, b, c, d  inverse matrix, 16.16:
                            u = a*dx + b*dy ; v = c*dx + d*dy
        8..11 x0, y0, x1, y1  destination box, already clipped
    """
    cx, cy, hx, hy, a, b, c, d, x0, y0, x1, y1 = p
    if x0 >= x1 or y0 >= y1:
        return
    q = _par
    q[0] = y0 * 128 + x0
    q[1] = x1 - x0
    q[2] = y1 - y0
    q[3] = (128 - x1 + x0) * 2
    dx = x0 - cx
    dy = y0 - cy
    q[4] = a * dx + b * dy + hx
    q[5] = c * dx + d * dy + hy
    q[6] = a
    q[7] = c
    q[8] = b
    q[9] = d
    q[10] = (sw << 16) - 1
    q[11] = (sh << 16) - 1
    q[12] = sw
    turn(fb, pal, src, q)


def blit_indexed(fb, pal, src, x, y, w, h, y0, y1):
    """Unscaled 8-bit picture with transparency; rows clipped to
    [y0, y1), x to the screen."""
    blit_indexed_clip(fb, pal, src, x, y, w, h, 0, 128, y0, y1)


def blit_indexed_clip(fb, pal, src, x, y, w, h, x0, x1, y0, y1):
    """Unscaled 8-bit picture with transparency, clipped to a rectangle:
    columns [x0, x1), rows [y0, y1). The pilot's hand over the cockpit
    is cut to the hand bounds of its ship, as the original clips it to
    the rectangle in data.c:274."""
    if x > x0:
        x0 = x
    if y > y0:
        y0 = y
    if x + w < x1:
        x1 = x + w
    if y + h < y1:
        y1 = y + h
    n = x1 - x0
    if n <= 0 or y0 >= y1:
        return
    q = _par
    q[0] = y0 * 128 + x0
    q[1] = (y0 - y) * w + x0 - x
    q[2] = n
    q[3] = y1 - y0
    q[4] = w - n
    q[5] = (128 - n) * 2
    spans(fb, pal, src, q)


@micropython.viper
def glyph(fb, font, ch: int, x: int, y: int, col: int) -> int:
    """Draw one character of a font<N>.wc file; returns its advance."""
    f = ptr16(fb)
    g = ptr8(font)
    h = int(g[0])
    bpr = int(g[1])
    w = int(g[2 + ch])
    base = 258 + ch * h * bpr
    row = 0
    while row < h:
        dy = y + row
        if dy >= 0 and dy < 128:
            bits = int(g[base + row * bpr])
            if bpr == 2:
                bits = (bits << 8) | int(g[base + row * bpr + 1])
                mask = 0x8000
            else:
                mask = 0x80
            dx = x
            while mask != 0 and bits != 0:
                if (bits & mask) != 0:
                    bits ^= mask
                    if dx >= 0 and dx < 128:
                        f[dy * 128 + dx] = col
                mask >>= 1
                dx += 1
        row += 1
    return w


def fill_rows(fb, y0, y1, col):
    if y1 > y0:
        fill(fb, col, y0 * 8, (y1 - y0) * 8)


@micropython.viper
def dim_rows(fb, y0: int, y1: int):
    """Halve the brightness of whole rows (menu backdrops)."""
    f = ptr16(fb)
    i = y0 * 128
    n = y1 * 128
    while i < n:
        f[i] = (int(f[i]) >> 1) & 0x7BEF
        i += 1


@micropython.viper
def tint_rows(fb, y0: int, y1: int, col: int):
    """Average rows with a colour (hit flash)."""
    f = ptr16(fb)
    c = (col >> 1) & 0x7BEF
    i = y0 * 128
    n = y1 * 128
    while i < n:
        f[i] = ((int(f[i]) >> 1) & 0x7BEF) + c
        i += 1
