#!/usr/bin/env python3
"""Regenerate the unified main menu's option graphics (docs/03 3.4).

The title's TITLE.VGA shape carries three option buttons - Start Vega
Campaign, Continue Campaign, Start Secret Missions. The one menu
MainGame draws carries up to six options, so three more buttons are
built in the same style by tool/wc1/gfx.py's menu_extra_frames: Start
Secret Missions II, Options and Exit. Run this after the converter has
made ti4.wcs, ti1.wcs, ti1wd.wc and pal.wc; it rewrites assets/ti4.wcs
with six frames and refreshes assets/_preview/ti4.png. Re-running is
harmless: the three frames the converter made are kept byte for byte
and the synthesized ones are rebuilt from them, so a full re-conversion
followed by this tool (or the converter's own extension) lands on the
same six-frame file.

With --check the tool only prints the button style it found - the
interior texture bands and per-label metrics - and writes nothing.
"""

import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np
from wc1 import gfx

A = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                 'games', 'wingcommander', 'assets')


def read_set(name):
    """One device .wcs as frames of (w, h, hot_x, hot_y, uint8 array)."""
    with open(os.path.join(A, name), 'rb') as f:
        assert f.read(4) == gfx.SPRITE_MAGIC, name + ' is not WCS1'
        head = f.read(4)
        n, res = head[0], head[1]
        table = f.read(n * 8)
        frames = []
        for i in range(n):
            off, w, h, hx, hy = struct.unpack_from('<IBBbb', table, i * 8)
            if off == 0:
                frames.append(None)
                continue
            f.seek(off)
            pix = np.frombuffer(f.read(w * h), dtype=np.uint8).reshape(h, w)
            frames.append((pix.copy(), hx, hy))
    return n, res, frames


def palette_rgb():
    """pal.wc's rgb565 words back as approximate 256 x 3 triplets."""
    pal = open(os.path.join(A, 'pal.wc'), 'rb').read()
    out = np.zeros((len(pal) // 2, 3), dtype=np.uint8)
    for i in range(len(out)):
        c = pal[2 * i] | (pal[2 * i + 1] << 8)
        out[i] = ((c >> 11) & 31) * 255 // 31, \
                 ((c >> 5) & 63) * 255 // 63, (c & 31) * 255 // 31
    return out


def save_preview(frames, rgb):
    """The converter's preview sheet: frames side by side, x3 nearest."""
    from PIL import Image
    frames = [f for f in frames if f is not None]
    cw = max(f[0].shape[1] for f in frames) + 1
    ch = max(f[0].shape[0] for f in frames) + 1
    cols = min(len(frames), 10)
    rows = (len(frames) + cols - 1) // cols
    img = np.zeros((rows * ch, cols * cw, 3), dtype=np.uint8)
    img[...] = (48, 0, 48)
    for i, (pix, _hx, _hy) in enumerate(frames):
        y = (i // cols) * ch
        x = (i % cols) * cw
        h, w = pix.shape
        mask = pix != 0
        img[y:y + h, x:x + w][mask] = rgb[pix][mask]
    pdir = os.path.join(A, '_preview')
    os.makedirs(pdir, exist_ok=True)
    Image.fromarray(img).resize((img.shape[1] * 3, img.shape[0] * 3),
                                Image.NEAREST).save(
        os.path.join(pdir, 'ti4.png'))


def report(buttons, font, widths):
    """The style facts the synthesis works from."""
    base = buttons[1][0]
    print('button %dx%d, texture bands per row:' % base.shape[::-1])
    for row in range(3, 15):
        left = [int(base[row, c]) for c in range(3, 9)]
        right = [int(base[row, c]) for c in range(86, 92)]
        print('  row %2d  left %s   right %s' % (row, left, right))

    def advance(ch):
        if ch == 32:
            return 2
        return int(round((widths[ch - 65] + 2) * gfx.SCREEN_SX))

    for label in gfx.EXTRA_LABELS + (b'Start Vega Campaign',
                                     b'Continue Campaign',
                                     b'Start Secret Missions'):
        total = sum(advance(ch) for ch in label)
        print('  %-24s %3d px, starts at %d'
              % (label.decode(), total, (94 - total) // 2))


def main():
    n4, res4, buttons = read_set('ti4.wcs')
    n1, res1, font = read_set('ti1.wcs')
    widths = open(os.path.join(A, 'ti1wd.wc'), 'rb').read()
    rgb = palette_rgb()
    # The converter's originals are frames 0..2 of whatever is there;
    # a previously generated file carries its synthesized frames after
    # them, which are dropped and rebuilt.
    buttons = buttons[:3]
    report(buttons, font, widths)
    if '--check' in sys.argv:
        return
    frames = gfx.menu_extra_frames(buttons, font, widths)
    size = gfx.write_sprite_set(os.path.join(A, 'ti4.wcs'), frames, 64)
    save_preview(frames, rgb)
    print('wrote ti4.wcs: %d frames, %d bytes, res %d'
          % (len(frames), size, res4))


if __name__ == '__main__':
    main()
