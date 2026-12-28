# engine_draw_speed.py - how long does drawing take on THIS device?
#
# Run it on the Thumby or the ThumbyColor, with the engine already copied
# to it:
#
#   mpremote run tool/engine_draw_speed.py
#
# Prints microseconds a call. The small shapes matter most: a picture of
# ThumbCommander on the Thumby has some 23 rectangles of a few pixels, one
# of MarioKart nearly 100. To compare two versions of the engine, deploy
# one, run this, deploy the other, run it again. The clock is the one the
# device starts with, not that of the games.

import gc
import time

from thumby_engine.platform import IS_THUMBY_COLOR, PC, Sprite, display

ITERATIONS = 200
W = PC.WIDTH
H = PC.HEIGHT


def make_sprite(size, key=0):
    if IS_THUMBY_COLOR:
        planes = bytearray(size * size * 2)
        for i in range(len(planes)):
            planes[i] = (i * 37 + 11) & 255
        return Sprite(size, size, planes, 4, 2, key)
    n = size * ((size + 7) // 8)
    planes = (bytearray(n), bytearray(n))
    for i in range(n):
        planes[0][i] = (i * 37 + 11) & 255
        planes[1][i] = (i * 53 + 7) & 255
    return Sprite(size, size, planes, 4, 2, key)


def measure(name, draw, *args):
    draw(*args)
    gc.collect()
    start = time.ticks_us()
    i = 0
    while i < ITERATIONS:
        draw(*args)
        i += 1
    elapsed = time.ticks_diff(time.ticks_us(), start)
    print('%-26s %7d us' % (name, elapsed // ITERATIONS))


def main():
    print('engine draw speed:', 'ThumbyColor' if IS_THUMBY_COLOR else 'Thumby')
    try:
        from engine import freq
    except ImportError:
        from machine import freq
    try:
        print('clock: %d MHz' % (freq() // 1000000))
    except Exception:
        pass
    print('free memory:', gc.mem_free())

    measure('nothing', lambda: None)
    measure('fill', display.fill, PC.BLACK)
    for w, h in ((1, 1), (4, 4), (20, 3), (W // 2, H // 2)):
        measure('rectangle %dx%d' % (w, h), display.drawFilledRectangle,
                4, 2, w, h, PC.WHITE)
    for size in (4, 8, 16, 32):
        sprite = make_sprite(size)
        measure('sprite %dx%d' % (size, size), display.drawSprite, sprite)
        for scale in (1 << 15, 1 << 17):
            sprite.setScale(scale)
            measure('  scaled to %dx%d' % (sprite.scaledWidth,
                                           sprite.scaledHeight),
                    display.drawSpriteWithScale, sprite)
        sprite = None
    if IS_THUMBY_COLOR and hasattr(display, '_copy_to_engine'):
        measure('copy to the engine', display._copy_to_engine)

    display.fill(PC.BLACK)
    display.update()


if __name__ == '__main__':
    main()
