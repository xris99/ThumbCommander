"""
The pixel loops of thumby_engine.display.color for the PC.

bootstrap() registers this module as thumby_engine.display.color_asm, the
name of the ThumbyColor's assembler version, so that color.py is the same
file on both. The functions and their parameters are explained there;
tool/engine_asm_check.py compares the two. A row that reaches outside the
buffer or the sprite is an error here, where the device would read or
write foreign memory.
"""


def _row(data, offset, count):
    if offset < 0 or offset & 1:
        raise IndexError('row starts at byte %d' % offset)
    row = memoryview(data).cast('H')[offset >> 1:(offset >> 1) + count]
    if len(row) != count:
        raise IndexError('row of %d pixels at byte %d ends outside' % (count, offset))
    return row


def fill(buf, color, words, _):
    size = words * 4
    buf[:size] = (color & 0xFFFF).to_bytes(2, 'little') * (words * 2)


def blit_rgb_row(buf, src, _, par):
    to = _row(buf, par[0], par[2])
    row = _row(src, par[1], par[2])
    key = par[3]
    if key > 65535:
        to[:] = row
        return
    for i, pixel in enumerate(row):
        if pixel != key:
            to[i] = pixel


def scaled_row(buf, src, _, par):
    count = par[2]
    to = _row(buf, par[0], count)
    pixels = memoryview(src).cast('H')
    at = par[1] >> 1
    key = par[3] if par[4] & 1 else -1
    for i in range(count):
        if at < 0:
            raise IndexError('source pixel %d' % at)
        pixel = pixels[at]
        if pixel != key:
            to[i] = pixel
        at += par[5 + i] >> 1


def copy32(to, src, words, _):
    size = words * 4
    to[:size] = src[:size]
