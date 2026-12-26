# wcfm.py - the AdLib chip (OPL2) as viper code.
#
# The driver (wcaudio.py) writes a stream of words into a queue: settings
# of a voice, key on, key off, "wait n blocks". work() reads the queue and
# makes the samples, 16 at a time (one block, 1.024 ms). On the Thumby it
# runs on core 1 (wcout.py), between two samples; the PC calls it from its
# audio thread (wcpc.py). Both run this same file, and every intermediate
# value fits 32 bits, so both give the same samples.
#
# Rates, levels, waveforms and modulation depth are the chip's, after ymfm
# (wc1-re, third_party/ymfm, BSD-3-Clause). Simplified for speed: the sine
# table is linear and multiplied by the level, where the chip adds
# logarithms, and envelopes step once a block, with the same rates on
# average.
#
# A word of the queue: (voice * 8 + field) << 23 | value.
#   0 FREQ    frequency number | block << 10
#   1 CONFIG  bits 0-2 feedback, 3 additive, 4-7 and 8-11 multiplier,
#             12 / 20 tremolo, 13 / 21 vibrato, 14 / 22 sustained,
#             16-17 and 18-19 waveform (modulator / carrier)
#   2, 3 RATES (modulator, carrier) attack << 17 | decay << 11 |
#             release << 5 | sustain level; rates 0..63, levels 0..31
#   4 LEVELS  modulator << 10 | carrier, attenuation 0..1023
#   5 KEY     1 on, 0 off
#   127 << 23 | n: wait n blocks
# Attenuation counts 64 to the halving (0.094 dB).

from array import array
from micropython import const
import math
import sys

if sys.implementation.name == 'cpython':
    def _plain(a):
        if isinstance(a, bytearray):
            return memoryview(a).cast('H')
        return getattr(a, '_data', a)
    ptr16 = ptr32 = _plain

# The state, 185 words. Nine voices of 16 words: 0 sounding, 1-5 FREQ to
# LEVELS, 6,7 phase (26 bits), 8,9 envelope x 1024, 10,11 stage (0 attack
# 1 decay 2 sustain 3 release 4 off), 12,13 last modulator outputs. Then:
_MIX = const(144)               # the block being mixed, 16 words
_STEP = const(160)              # 0 read the queue, 1-9 voices, 10 output
_WAIT = const(161)              # blocks left of the current wait
_READ = const(162)              # queue: read here, written by the driver
_WRITE = const(163)
_DONE = const(164)              # blocks of song time played
_LATE = const(165)              # blocks filled in because no word came
_MADE = const(166)              # samples made
_PLAYED = const(167)            # samples played (the output counts)
_TREMOLO = const(168)
_VIBRATO = const(169)
_LOW = const(170)               # what the high pass takes away, x 256
_GAIN = const(171)              # limiter: gain now, / 256
_BOOST = const(172)             # its upper end
_VOLUME = const(173)            # 0..128
_HIGHPASS = const(174)          # 0 off; 26 = 250 Hz
_BIAS = const(175)              # added to every sample
_QMASK = const(176)
_OMASK = const(177)
# core 1's program on the Thumby, see wcout.py:
_PLAY = const(178)              # set by core 0
_BUSY = const(179)              # set by core 1: it uses the state
_DRY = const(180)               # samples that were not ready in time
_LOOP = const(181)              # 1: work() is that program
_TIMER = const(182)             # address of the microsecond timer
_PWM = const(183)               # address of the PWM's compare register
_LEVELS = const(184)            # levels of the PWM
STATE_WORDS = 185


def tables():
    """The wave table, 512 steps a turn: rising quarter sine, half a turn
    of silence, positive half sine, negative half sine; the chip's four
    waveforms are windows of it (start, index mask). Behind it 64 levels
    of one halving, doubled multipliers and the windows. And the
    envelope's steps: [rate] attenuation added a block x 1024, [64 + rate]
    attack factor x 4096."""
    t = array('H', bytearray(2 * 984))
    for i in range(128):
        x = int(32767 * math.sin((i + 0.5) * math.pi / 256) + 0.5)
        t[i] = t[384 + i] = t[639 - i] = 32768 + x
        t[640 + i] = t[895 - i] = 32768 - x
        t[128 + i] = t[256 + i] = 32768
    for i in range(64):
        t[896 + i] = int(32672 * math.pow(2.0, -i / 64) + 0.5)
    i = 960
    for x in (1, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 20, 24, 24, 30, 30,
              384, 128, 384, 0, 511, 511, 255, 255):
        t[i] = x
        i += 1
    r = array('i', bytearray(512))
    for i in range(64):
        q = 4 + (i & 3)
        if i < 8:
            q = 0 if i < 2 else 4 + (i & 2)
        elif i > 60:
            q = 4
        per = q * (1 << (i >> 2)) / 16384       # per chip sample
        r[i] = int(per * 50.9092 * 1024 + 0.5)
        if i >= 62:
            x = 0
        elif i < 48:
            x = math.pow(0.9375, per * 50.9092)
        else:
            x = math.pow(1 - per / 16, 50.9092)
        r[64 + i] = int(x * 4096 + 0.5)
    return t, r


def reset(x, queue_size, out_size, boost, highpass, bias):
    """A silent chip with an empty queue."""
    for i in range(178):
        x[i] = 0
    for i in range(0, 144, 16):
        x[i + 8] = x[i + 9] = 1047552       # 1023 << 10, silence
        x[i + 10] = x[i + 11] = 4
    x[_GAIN] = x[_BOOST] = boost
    x[_VOLUME] = 128
    x[_HIGHPASS] = highpass
    x[_BIAS] = bias
    x[_QMASK] = queue_size - 1
    x[_OMASK] = out_size - 1


@micropython.viper
def send(state, queue, code: int, value: int) -> int:
    """Append one word. Returns the free words left, -1 if it was full."""
    x = ptr32(state)
    q = ptr32(queue)
    w = x[_WRITE]
    free = x[_QMASK] - ((w - x[_READ]) & 0x3FFFFFFF)
    if free <= 0:
        return -1
    q[w & x[_QMASK]] = (code << 23) | value
    x[_WRITE] = (w + 1) & 0x3FFFFFFF
    return free


@micropython.viper
def work(state, queue, out, tab, rates):
    """Make sound. A step reads the queue, adds one voice to the block, or
    hands the block out; it takes 35 us at most at 250 MHz, and a block of
    16 samples needs at most eleven steps.

    On the PC one call does one step. On the Thumby (x[_LOOP] set) this is
    core 1's program and never returns: every 64 us it sets the PWM to the
    next sample, then does a step if there is room for more samples. It
    reads the timer and writes the PWM directly. That way it needs nothing
    from flash: as long as core 1 called MicroPython's functions there, it
    fought core 0 for the flash cache, and the whole game ran slower."""
    x = ptr32(state)
    q = ptr32(queue)
    d = ptr16(out)
    t = ptr16(tab)
    r = ptr32(rates)
    tm = ptr32(x[_TIMER])
    pw = ptr32(x[_PWM])
    go = x[_LOOP]
    due = 0
    if go != 0:
        due = tm[0]
    y = 32768
    lift = 0                    # 0..32768: fades the resting level in/out
    while True:
        if go == 2:
            return
        if go == 0:
            go = 2              # this one step, then return
        else:
            n = x[_PLAYED]
            if x[_PLAY] != 0:
                x[_BUSY] = 1
                if n != x[_MADE]:
                    y = d[n & x[_OMASK]]
                    n = (n + 1) & 0x3FFFFFFF
                    x[_PLAYED] = n
                else:
                    x[_DRY] += 1
                if lift < 32768:
                    lift += 64
            else:
                x[_BUSY] = 0
                y = 32768
                if lift > 0:
                    lift -= 64
            i = y - 32768 + lift
            if i < 0:
                i = 0
            i = ((i * x[_LEVELS]) >> 16) << 16
            while (due - tm[0]) > 0:
                pass
            pw[0] = i
            due += 64
            if (tm[0] - due) > 2000:
                due = tm[0]     # core 1 was paused: do not hurry after it
            if x[_BUSY] == 0 or ((x[_MADE] - n) & 0x3FFFFFFF) > 112:
                continue
        k = x[_STEP]
        if k == 0:
            w = x[_WAIT]
            if w == 0:
                i = x[_READ]
                e = x[_WRITE]
                n = 32
                while i != e and n != 0 and w == 0:
                    c = q[i & x[_QMASK]]
                    i = (i + 1) & 0x3FFFFFFF
                    n -= 1
                    f = c >> 23
                    c = c & 0x7FFFFF
                    if f == 127:
                        w = c
                    else:
                        o = (f >> 3) << 4
                        f = f & 7
                        if f < 5:
                            x[o + 1 + f] = c
                        elif c != 0:
                            x[o + 12] = 0
                            x[o + 13] = 0
                            f = 0
                            while f < 2:
                                # waveform 1 begins with its sine, which is
                                # half a turn into its window
                                if ((x[o + 2] >> (16 + f + f)) & 3) == 1:
                                    x[o + 6 + f] = 0x2000000
                                else:
                                    x[o + 6 + f] = 0
                                # the attack starts at the level it finds
                                if (x[o + 3 + f] >> 17) >= 62:
                                    x[o + 8 + f] = 0
                                    x[o + 10 + f] = 1
                                else:
                                    x[o + 10 + f] = 0
                                f += 1
                            x[o] = 1
                        else:
                            f = 0
                            while f < 2:
                                if x[o + 10 + f] < 3:
                                    x[o + 10 + f] = 3
                                f += 1
                x[_READ] = i
                if w == 0:
                    if i != e:
                        continue              # more words: go on in the next step
                    # The driver is late. Hold the notes; time stands still.
                    x[_LATE] += 1
            if w != 0:
                w -= 1
                x[_DONE] = (x[_DONE] + 1) & 0x3FFFFFFF
            x[_WAIT] = w
            # the chip's two slow oscillators, 3.7 Hz and 6.1 Hz
            i = x[_TREMOLO] + 1
            if i >= 264:
                i = 0
            x[_TREMOLO] = i
            x[_VIBRATO] = (x[_VIBRATO] + 13) & 2047
            x[_STEP] = 1
            continue
        if k < 10:
            o = (k - 1) << 4
            while o < 144 and x[o] == 0:
                o += 16
            if o < 144:
                x[_STEP] = (o >> 4) + 2
                cfg = x[o + 2]
                k = 0
                while k < 2:
                    st = x[o + 10 + k]
                    en = x[o + 8 + k]
                    f = x[o + 3 + k]
                    if st == 0:
                        en = ((((en + 8704) >> 5) * r[64 + (f >> 17)]) >> 7) - 8704
                        if en <= 0:
                            en = 0
                            st = 1
                    elif st == 1:
                        en += r[(f >> 11) & 63]
                        if en >= (f & 31) << 15:
                            st = 2
                    elif st == 2:
                        if ((cfg >> (14 + (k << 3))) & 1) == 0:
                            en += r[(f >> 5) & 63]
                    else:
                        en += r[(f >> 5) & 63]
                    if en >= 1047552:
                        en = 1047552
                        if st >= 2:
                            st = 4
                    x[o + 10 + k] = st
                    x[o + 8 + k] = en
                    k += 1
                add = cfg & 8
                i = (x[o + 9] >> 10) + (x[o + 5] & 1023)
                if i >= 576 and x[o + 11] != 0:
                    # 54 dB down, and after the attack it only gets quieter
                    if add == 0 or x[o + 10] == 4:
                        x[o] = 0
                        continue
                # tremolo: a triangle, 0 .. 13 .. 0
                w = x[_TREMOLO]
                if w > 132:
                    w = 264 - w
                w = (w * 101) >> 10
                if (cfg & 0x100000) != 0:
                    i += w
                gc = t[896 + (i & 63)] >> (i >> 6)
                i = (x[o + 8] >> 10) + (x[o + 5] >> 10)
                if (cfg & 0x1000) != 0:
                    i += w
                gm = t[896 + (i & 63)] >> (i >> 6)
                # phase steps: fnum * mult * 2^(block - 20) * 49716 Hz, in
                # 1 / 2^26 of a turn per sample
                f = x[o + 1]
                i = 9 - (f >> 10)
                f = (f & 1023) * 52131
                im = ((f * t[960 + ((cfg >> 4) & 15)]) >> i) & 0x3FFFFFF
                ic = ((f * t[960 + ((cfg >> 8) & 15)]) >> i) & 0x3FFFFFF
                # vibrato: 0 2 4 2 0 -2 -4 -2, / 1024
                if (cfg & 0x202000) != 0:
                    w = x[_VIBRATO] >> 7
                    w = w & 14
                    if w > 12:
                        w = -2
                    elif w > 4:
                        w = 8 - w
                    if (cfg & 0x2000) != 0:
                        im += (im >> 10) * w
                    if (cfg & 0x200000) != 0:
                        ic += (ic >> 10) * w
                i = (cfg >> 16) & 3
                bm = t[976 + i]
                km = t[980 + i]
                i = (cfg >> 18) & 3
                bc = t[976 + i]
                kc = t[980 + i]
                fb = (1 << (cfg & 7)) & 254
                pm = x[o + 6]
                pc = x[o + 7]
                m1 = x[o + 12]
                m2 = x[o + 13]
                j = _MIX
                while j < _STEP:
                    i = (pm + (((m1 + m2) * fb) << 6)) >> 17
                    m2 = m1
                    m1 = ((t[(i & km) + bm] - 32768) * gm) >> 17
                    i = pc
                    if add != 0:
                        x[j] += m1
                    else:
                        i += m1 << 15
                    i = i >> 17
                    x[j] += ((t[(i & kc) + bc] - 32768) * gc) >> 17
                    pm += im
                    pc += ic
                    j += 1
                x[o + 6] = pm & 0x3FFFFFF
                x[o + 7] = pc & 0x3FFFFFF
                x[o + 12] = m1
                x[o + 13] = m2
                continue
        # Hand the block out. The high pass drops what a small speaker cannot
        # play. The limiter brings the rest up to 1.5 times full scale, and the
        # curve t - 4/27 t^3 rounds that off to full scale.
        f = x[_LOW]
        k = x[_HIGHPASS]
        n = 0
        j = _MIX
        while j < _STEP:
            i = x[j]
            f += (((i << 8) - f) >> 8) * k
            i -= f >> 8
            x[j] = i
            if i < 0:
                i = 0 - i
            if i > n:
                n = i
            j += 1
        x[_LOW] = f
        k = x[_GAIN]
        if ((n * k) >> 8) > 48000:
            while ((n * k) >> 8) > 48000:
                k -= (k >> 5) + 1
        elif k < x[_BOOST]:
            k += 1
        x[_GAIN] = k
        w = x[_VOLUME]
        n = x[_MADE]
        e = x[_BIAS]
        c = x[_OMASK]
        j = _MIX
        while j < _STEP:
            i = (x[j] * k) >> 8
            x[j] = 0
            f = i >> 1
            f = (((f * f) >> 15) * f) >> 15
            i -= (f * 1214) >> 10
            d[n & c] = ((i * w) >> 7) + e
            n += 1
            j += 1
        x[_MADE] = n & 0x3FFFFFFF
        x[_STEP] = 0
