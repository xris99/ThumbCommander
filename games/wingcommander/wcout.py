# wcout.py - the Thumby's sound output (device only; the PC has wcpc.py).
#
# Core 1 runs one program for as long as the game does: wcfm.work(), which
# makes the samples and sets the speaker's PWM to one every 64 us. Core 0
# only runs the driver (wcaudio.py), from a 60 Hz timer, some 130 ms ahead.
#
# The program allocates nothing, so core 0 may collect garbage at any time,
# and everything it uses stays loaded for good. It is never ended:
# MicroPython pauses core 1 while it writes to flash, and does that
# through the thread's stack, which would be free memory after its end.
#
# What must not hold a player: the timer. MicroPython's queue of pending
# callbacks keeps its last entries after they have run, so a player's own
# method in there would keep the player and all its code in memory after
# the scene. Therefore the callback is _pump(), and it finds the player in
# this module.

from array import array
from machine import PWM, Pin, Timer, mem32
from micropython import const
from time import sleep_us, ticks_diff, ticks_us
import _thread

import wcfm

QUEUE = 256                     # words, a power of two
RING = 128                      # samples, a power of two
# The limiter's upper end: quiet songs are played up to eight times as
# loud as the PC plays them.
BOOST = 2048
HIGHPASS = 26                   # 250 Hz; the speaker plays nothing below

# RP2350: the timer behind ticks_us(), and slice 3 of the PWM, whose
# channel B drives the speaker on GPIO 23
TIMERAWL = 0x400B0028
PWM_CC = 0x400A8048
PWM_TOP = 0x400A804C

# in the state, see wcfm.py
_PLAY = const(178)
_BUSY = const(179)
_DRY = const(180)

X = array('i', [0] * wcfm.STATE_WORDS)
Q = array('i', [0] * QUEUE)
R = array('H', [0] * RING)
TAB, RATES = wcfm.tables()

_pwm = None
_timer = None
_player = None


def start():
    """Start core 1's program, once per run of the game."""
    global _pwm, _timer
    if _pwm is not None:
        return
    pwm = PWM(Pin(23), freq=120000)
    # Are the registers where this file expects them?
    pwm.duty_u16(1024)
    level = mem32[PWM_CC] >> 16
    levels = (mem32[PWM_TOP] & 0xFFFF) + 1
    pwm.duty_u16(0)
    late = ticks_diff(ticks_us(), mem32[TIMERAWL] & 0x3FFFFFFF)
    if abs(level - (levels >> 6)) > 2 or abs(late) > 1000:
        raise RuntimeError('unknown chip: PWM %d of %d, timer %d' % (
            level, levels, late))
    X[181] = 1
    X[182] = TIMERAWL
    X[183] = PWM_CC
    X[184] = levels
    _thread.stack_size(2048)            # the smallest; work() is shallow
    _thread.start_new_thread(wcfm.work, (X, Q, R, TAB, RATES))
    _thread.stack_size()                # back to the default
    _timer = Timer()
    _pwm = pwm


def _pump(timer=None):
    """Let the player write ahead. Runs between two bytecodes of the game.
    Never while the game itself is inside a player call: then the lock is
    taken, and the next callback catches up."""
    global _player
    p = _player
    if p is None or not p._lock.acquire(0):
        return
    try:
        p._advance(p.LEAD)
    except Exception as exc:
        print('WC audio: stopped:', repr(exc))
        p._output_error = exc
        p._output = False
        X[_PLAY] = 0
        _player = None
    finally:
        p._lock.release()


class Output:
    """The device half of wcaudio.Player."""
    LEAD = 128                  # blocks of 1.024 ms

    def _init_output(self):
        self.x = X
        self.q = Q
        self.tab = TAB

    def _show_volume(self):
        if _player is self:
            X[173] = self.volume * 128 // 100

    def _make_room(self):
        sleep_us(200)

    def _start_output(self, hold=False):
        """Get ready and play; with hold=True, begin() starts the sound."""
        global _player
        self._output_error = None
        try:
            start()
            _stop()
            wcfm.reset(X, QUEUE, RING, BOOST, HIGHPASS, 32768)
            self.queued = 0
            _player = self
            self._show_volume()
            self._stopping = False
            self._output = True
            _pump()
            if self._output_error is not None:
                raise self._output_error
            X[_DRY] = 0
            _timer.init(freq=60, mode=Timer.PERIODIC, callback=_pump)
            if not hold:
                X[_PLAY] = 1
            return True
        except Exception as exc:
            print('WC audio: no output:', repr(exc))
            _stop()
            self._output_error = exc
            self._output = False
            return False

    def begin(self):
        if _player is self:
            X[_PLAY] = 1

    def _close_output(self):
        if _player is self:
            _stop()
            if self.queued:
                print('WC audio: %d s, late %d ms, core 1 late %d' % (
                    X[164] // 977, X[165] * 1024 // 1000, X[_DRY]))
        self._output = False


def _stop():
    """Take the state away from core 1 and the player from the timer."""
    global _player
    if _timer is None:
        return
    _timer.deinit()
    X[_PLAY] = 0
    for _ in range(100):
        sleep_us(200)
        if not X[_BUSY]:
            break
    _player = None
