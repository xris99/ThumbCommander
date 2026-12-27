"""The 36 AdLib sound effects, for the flight (and nothing else).

If wcmusic is loaded when this module is, the player can play songs too:
the flight's music. Both share the chip's nine voices, as on the original's
sound card; an effect takes a voice from the song, never the other way.

Port of the effect half of wc1-re's originfx.cpp. An effect is one or
more eight-byte records of sfx.wc, played as notes by wcaudio.Player:

  0 flags: 1 go on with the next record, 2 glide, 4 hold until stopped,
           8 repeat          1 program + 1     2 note       3 velocity
  4-5 length in 1/60 s       6 note a glide ends on
"""

from array import array
from micropython import const
import sys

import wcdata as D
from wcaudio import Player, SONG

SLOTS = const(8)                # effects at once; each has its channel

if 'wcmusic' in sys.modules:
    Player = sys.modules['wcmusic'].MusicPlayer
    FIRST = SONG                # the first effect's channel
else:
    FIRST = 0

# One slot: 8 words of EffectPlayer.e
_ACTIVE = const(0)
_TAG = const(1)
_PRIORITY = const(2)
_AGE = const(3)
_RECORD = const(4)
_NOTE = const(5)
_LEFT = const(6)
_VOLUME = const(7)
_ES = const(8)


class EffectPlayer(Player):
    CHANNELS = FIRST + SLOTS
    # Blocks the driver is ahead: 41 ms for effects alone, 66 ms with a
    # song, which stumbles when core 0 is busy for longer than that.
    LEAD = 64 if FIRST else 40
    # 6 dB: the songs are louder than most effects, and an explosion has
    # to be heard above them on the Thumby's speaker.
    SOFTER = 8 if FIRST else 0

    def __init__(self, start_output=True):
        self.effects = None
        self.e = array('i', [0] * (SLOTS * _ES))
        self.effect_age = 0
        self.start = array('b', [-1] * SLOTS)   # overrides of the record
        self.target = array('b', [-1] * SLOTS)
        super().__init__(start_output=False)
        if self.bank is None:
            return
        try:
            data = D.load('sfx.wc')
            if len(data) != 4 + 36 * 8 or data[:4] != b'WCS1':
                raise ValueError('bad sfx.wc')
        except (OSError, ValueError):
            return
        self.effects = data
        if start_output:
            self._start_output()

    def close(self):
        super().close()
        self.effects = None

    def play_effect(self, number, tag=-1, priority=0, volume=127,
                    note=None, target=None):
        """Start effect 1..36 (SdlPlayOriginFxSoundEffect). It replaces a
        playing effect of the same tag; with all slots taken it replaces
        the oldest one that is not more important. volume is 0..127; note
        and target override the record."""
        if number < 1 or number > 36 or self.effects is None:
            return False
        e = self.e
        self._lock.acquire()
        try:
            slot = victim = same = -1
            for off in range(0, SLOTS * _ES, _ES):
                if not e[off]:
                    slot = off
                elif e[off + _TAG] == tag:
                    same = off
                    break
                elif e[off + _PRIORITY] <= priority and (
                        victim < 0 or e[off + _AGE] < e[victim + _AGE]):
                    victim = off
            if same >= 0:
                slot = same             # keeps its age and priority
                self._stop_slot(slot)
            else:
                if slot < 0:
                    slot = victim
                    if slot < 0:
                        return False
                    self._stop_slot(slot)
                self.effect_age += 1
                e[slot + _AGE] = self.effect_age
                e[slot + _PRIORITY] = priority
            i = slot // _ES
            self.start[i] = -1 if note is None else note
            self.target[i] = -1 if target is None else target
            e[slot + _TAG] = tag
            e[slot + _VOLUME] = max(0, min(127, volume))
            e[slot + _RECORD] = 4 + (number - 1) * 8
            return self._start_record(slot)
        finally:
            self._lock.release()

    def effect_active(self, tag):
        """Whether an effect with this tag is playing."""
        self._lock.acquire()
        try:
            for off in range(0, SLOTS * _ES, _ES):
                if self.e[off] and self.e[off + _TAG] == tag:
                    return True
            return False
        finally:
            self._lock.release()

    def stop_effect(self, tag):
        self._lock.acquire()
        try:
            for off in range(0, SLOTS * _ES, _ES):
                if self.e[off] and self.e[off + _TAG] == tag:
                    self._stop_slot(off)
        finally:
            self._lock.release()

    def _stop_slot(self, off):
        self._note_off(FIRST + off // _ES, self.e[off + _NOTE])
        self.e[off] = 0

    def _start_note(self, off):
        rec = self.e[off + _RECORD]
        d = self.effects
        self.e[off + _LEFT] = d[rec + 4] | (d[rec + 5] << 8)
        self._note_on(FIRST + off // _ES, self.e[off + _NOTE], d[rec + 3])

    def _start_record(self, off):
        """OriginFxStartSoundEffectRecord."""
        rec = self.e[off + _RECORD]
        program = self.effects[rec + 1] - 1
        if program < 0:
            self.e[off] = 0
            return False
        i = off // _ES
        self.e[off] = 1
        self._set_program(FIRST + i, program)
        self._controller(FIRST + i, 7, self.e[off + _VOLUME])
        start = self.start[i]
        self.e[off + _NOTE] = self.effects[rec + 2] if start < 0 else start
        self._start_note(off)
        return True

    def _service(self):
        """OriginFxServiceSoundEffects, then the voices' own service."""
        e = self.e
        d = self.effects
        for off in range(0, SLOTS * _ES, _ES):
            if not e[off]:
                continue
            rec = e[off + _RECORD]
            flags = d[rec]
            if flags & 4:
                continue
            e[off + _LEFT] -= 1
            if e[off + _LEFT] > 0:
                continue
            i = off // _ES
            note = e[off + _NOTE]
            self._note_off(FIRST + i, note)
            again = flags & 8
            goal = note
            if flags & 2:
                goal = self.target[i]
                if goal < 0:
                    goal = d[rec + 6]
            if goal != note:
                e[off + _NOTE] = note + 1 if goal > note else note - 1
                again = 1
            else:
                start = self.start[i]
                e[off + _NOTE] = d[rec + 2] if start < 0 else start
            if again:
                self._start_note(off)
            elif flags & 1 and rec + 16 <= len(d):
                e[off + _RECORD] = rec + 8
                self.start[i] = self.target[i] = -1
                self._start_record(off)
            else:
                e[off] = 0
                self._controller(FIRST + i, 123, 0)
        super()._service()
