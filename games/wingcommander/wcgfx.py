# wcgfx.py - drawing for the Wing Commander renderer.
#
# All drawing goes into the frame buffer display.buffer, 128x128 RGB565.
# Sprites are 8-bit indexed in the game palette, index 0 = transparent;
# the palette is a bytearray of 256 little-endian RGB565 words.
#
# This module clips and prepares; the loops over the pixels, the letters and
# the arithmetic for the objects are in wcasm.py (assembler, on the Thumby)
# or wcpix.py (the same for the PC).

from array import array
import sys

if sys.implementation.name == 'cpython':
    from wcpix import (fill, spans, turn, turn_axis, letters,   # noqa: F401
                       objects, size, place, blip, ptr16)
else:
    from wcasm import (fill, spans, turn, turn_axis, letters,   # noqa: F401
                       objects, size, place, blip)

PAR = array('i', [0] * 13)      # the loops' parameters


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
    q = PAR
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
    if b == 0 and c == 0:
        turn_axis(fb, pal, src, q)
    else:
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
    q = PAR
    q[0] = y0 * 128 + x0
    q[1] = (y0 - y) * w + x0 - x
    q[2] = n
    q[3] = y1 - y0
    q[4] = w - n
    q[5] = (128 - n) * 2
    spans(fb, pal, src, q)


_line = array('i', [0] * 7)     # the parameters of letters()


def text(fb, font, s, n, x, y, col):
    """Draw the n characters of the bytes s with a font<N>.wc file;
    returns the x after the last one. What is outside is cut off."""
    p = _line
    p[0] = n
    p[1] = x
    p[3] = col
    h = font[0]
    if y < 0:
        p[2] = 0
        p[4] = -y
        h += y
    else:
        p[2] = y
        p[4] = 0
        if y + h > 128:
            h = 128 - y
    p[5] = h if h > 0 else 0
    return letters(fb, font, s, p)


@micropython.viper
def bar(rect, x: int, y: int, w: int, h: int, val: int, full: int, col: int):
    """A gauge of w x h pixels, val of full in col, the rest dark. rect:
    the display's drawFilledRectangle."""
    rect(x, y, w, h, 0x18E3)
    if full > 0 and val > 0:
        n = val * w // full
        if n < 1:
            n = 1
        if n > w:
            n = w
        rect(x, y, n, h, col)


# --- the flight's objects on the screen ---------------------------------------
# objects(), size(), place() and blip() work on two array('i') of the flight,
# so that a picture makes no garbage and needs little Python for an object.
#
# view:
#    0-2 the eye, 24.8     3 how far to step back from the last turn, x 256
#    4-7 the space window, x0 y0 x1 y1     8, 9 its centre
#    10, 11 the focal lengths
#    12-15 the radar: centre and radii
#    16-59 what may be seen, from objects()
#    for size() and place(), the picture to draw:
#    60 scale of the object    61 resolution of the picture
#    62, 63 its width and height, 64 its scale on the screen, 16.16
#    65, 66 its hot spot    67 1: mirrored, 2: upside down
#    68, 69 cosine and sine of the angle to turn it clockwise
#
# table, TABLE numbers for each object:
#    0-2 place    3-5 velocity    6 radius, all as in world.py
#    from objects(): 7, 8 its pixel    9 its distance    10-12 where it is
#    from the eye, in units
VIEW = 70
TABLE = 13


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
