# speed_check.py - where does the time go on THIS ThumbyColor?
#
# Run it on the device, with the game already copied to it:
#
#   mpremote run tool/speed_check.py
#
# Takes about 15 seconds and writes nothing to the device. It measures
# what the game's speed depends on: opening a file, reading from the open
# pack of assets, a memory collection, drawing the cockpit, and how fast
# Python runs while core 1 does nothing, waits, or plays music. The last
# two should be nearly as fast as the first.

import gc
import os
import sys
import time

import engine_main          # sets the engine up
import engine

engine.freq(250_000_000)
os.chdir('/Games/WingCommander')
sys.path.insert(0, '.')


def ms(f, n=1):
    gc.collect()
    t = time.ticks_us()
    for _ in range(n):
        f()
    return time.ticks_diff(time.ticks_us(), t) / 1000 / n


def python():
    a = 0
    for i in range(20000):
        a = (a + i * 3) & 0xFFFF


print('files in assets:', len(os.listdir('assets')))
print('open a file       %6.2f ms' % ms(
    lambda: open('assets/pack.wc', 'rb').close(), 10))

import wcdata as D
import wcgfx as G

if D._pack is None:
    raise SystemExit('assets/pack.wc is missing: deploy the game again')

names = ('sh00.wcs', 'ti17.wcs', 'fx01.wcs', 'scr07.wcs')
buf = bytearray(2000)


def read():
    for n in names:
        f = D.asset(n)
        f.seek(8)
        f.readinto(buf)


print('read 2000 bytes   %6.2f ms' % (ms(read, 10) / len(names)))
print('collect           %6.2f ms, %d bytes used' % (
    ms(gc.collect, 5), gc.mem_alloc()))

fb = bytearray(32768)
pal = bytearray(D.load('pal.wc'))
pic = D.load('ck0.wc')
view = memoryview(pic)[20:]
print('draw the cockpit  %6.2f ms with %s' % (
    ms(lambda: G.blit_indexed(fb, pal, view, 0, 16, 128, 96, 16, 112), 20),
    G.spans.__name__ if hasattr(G.spans, '__name__') else 'assembler'))
print('clear 96 rows     %6.2f ms' % ms(
    lambda: G.fill_rows(fb, 16, 112, 0), 20))

base = ms(python, 5)
print('Python, core 1 off      %6.2f ms' % base)
import wcout
wcout.start()
t = ms(python, 5)
print('Python, core 1 waiting  %6.2f ms, %3d%%' % (t, t * 100 / base))
import wcmusic
p = wcmusic.MusicPlayer(start_output=False)
p.set_volume(60)
p.play_music(27)
p._start_output()
t = ms(python, 20)
print('Python, music playing   %6.2f ms, %3d%%' % (t, t * 100 / base))
time.sleep(3)
p.close()
print('done')
