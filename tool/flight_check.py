# flight_check.py - what does the flight cost on THIS ThumbyColor?
#
# Run it on the device, with the game already copied to it:
#
#   mpremote run tool/flight_check.py
#
# Flies with a few ships, through 20 rocks and through a fight with seven
# Kilrathi, without sound and without sending the pictures to the screen.
# Takes about a minute and writes nothing to the device. It answers how long
# a turn, a picture and a garbage collection take, and how many pictures a
# second that makes: with a collection every 13 KB, as it was before the calls
# were counted right (Game.gc_pace), as now, and only when the heap is full.

import gc
import os
import random
import sys
import time

import engine_main          # noqa: F401  sets the engine up
import engine

engine.freq(250_000_000)
os.chdir('/Games/WingCommander')
sys.path.insert(0, '.')

from thumby_engine.platform import display
display.use_engine_buffer()
import wcdata as D
CACHE = D.FrameCache()
import campaign
import flight
import ui

T = D.Types()
A = D.Ai()
PAL = bytearray(D.load('pal.wc'))
FONTS = (D.Font(2), D.Font(1))
ui.setup(FONTS[0], FONTS[1], PAL)
COCKPIT = bytearray(D.CK_SIZE)
flight.PACE = False
PICTURES = 80


def threshold(n):
    if hasattr(gc, 'threshold'):
        gc.threshold(n)


def fly(series, mission):
    random.seed(5)
    CACHE.reset()
    st = campaign.State(A)
    st.series = series
    st.mission = mission
    return flight.Flight(T, A, FONTS, PAL, st, D.Mission(0, series, mission),
                         {'cockpit': 1}, False, CACHE, COCKPIT)


def turn(fl):
    w = fl.w
    w.update()
    fl.sky.turn(w.o[0])
    if w.tick % 8 == 0:
        w.check_sphere()
    del w.sfx[:]
    w.result = 0                    # nobody dies here
    p = w.o[0]
    p.dmg = p.plant = 0
    p.pilot_hp = 4
    for i in range(4):
        p.ar[i] = 200


def picture(fl, f):
    fl.set_view(f)
    fl.draw()


def few():
    fl = fly(1, 0)
    fl.w.autopilot()
    for i in range(25):
        turn(fl)
    return fl


def rocks():
    fl = fly(1, 1)
    w = fl.w
    p = w.o[0]
    w.hazards = [[p.x >> 8, p.y >> 8, p.z >> 8, 900000, 22, 17]]
    p.speed = p.maxspd << 8
    for i in range(30):
        turn(fl)
    return fl


def fight():
    fl = fly(9, 0)
    fl.w.autopilot()
    for i in range(45):
        turn(fl)
    return fl


def alone(f, *args):
    """Milliseconds, without a collection in it."""
    total = 0
    for i in range(10):
        gc.collect()
        t = time.ticks_us()
        f(*args)
        total += time.ticks_diff(time.ticks_us(), t)
    return total / 10000


def run(fl, limit):
    """Pictures a second, a turn with every second one."""
    gc.collect()
    threshold(limit)
    t = time.ticks_us()
    for i in range(PICTURES):
        fl.turned = i & 1 == 0
        if fl.turned:
            turn(fl)
        picture(fl, 128 if fl.turned else 256)
    t = time.ticks_diff(time.ticks_us(), t)
    threshold(-1)
    return PICTURES * 1000000 / t


threshold(-1)
for name, scene in (('a few ships', few), ('20 rocks', rocks),
                    ('fight', fight)):
    fl = None
    gc.collect()
    fl = scene()
    n = {}
    for ob in fl.w.o:
        n[ob.cls] = n.get(ob.cls, 0) + 1
    gc.collect()
    print('%s: %d rocks, %d ships, %d bolts; %d bytes free' % (
        name, n.get(9, 0), n.get(12, 0) + n.get(13, 0), n.get(8, 0),
        gc.mem_free()))
    print('  a collection   %6.1f ms' % alone(gc.collect))
    print('  a turn         %6.1f ms' % alone(turn, fl))
    print('  a picture      %6.1f ms' % alone(picture, fl, 256))
    for what, limit in (('every 13 KB, as before', 13500),
                        ('as now', max(4096, gc.mem_free() * 2)),
                        ('when the heap is full', -1)):
        try:
            print('  collecting %-23s %5.1f pictures a second' % (
                what, run(fl, limit)))
        except MemoryError:
            threshold(-1)
            print('  collecting %-23s out of memory' % what)
