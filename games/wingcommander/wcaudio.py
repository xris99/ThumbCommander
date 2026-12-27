"""AdLib driver for Wing Commander 1: voices, timbres, pitch and levels.

Port of the driver half of wc1-re's src/port/audio/originfx.cpp (function
names in the comments). It decides what the chip plays and writes that
into the queue of wcfm.py, which makes the samples. No sampled audio is
involved. The Thumby and the PC run the same code; only the output
differs: wcout.py (core 1 and PWM) or wcpc.py (pygame).

  wcaudio.Player        this file: the driver, silent on its own
  wcmusic.MusicPlayer   songs, for the menus and scenes
  wcsfx.EffectPlayer    the 36 effects, for the flight; with music it is
                        a MusicPlayer as well

Assets, written by tool/wc1/audio.py: tim.wc (the 48-byte timbre records),
sfx.wc (effect records), mus.wc (songs).

A player belongs to one phase of the game: close() it and drop it before
popping its modules - a live instance keeps their code in memory.
"""

from array import array
from micropython import const
import _thread
import sys

import wcdata as D
import wcfm

if sys.implementation.name == 'cpython':
    from wcpc import Output
else:
    from wcout import Output

# Time runs in blocks of 16 samples at 15,625 Hz: 1.024 ms.
BLOCKS = 15625                  # 16 times the blocks of a second
VOICES = const(9)               # as many as the chip has
SONG = const(26)                # channels of a song: MIDI 0..8, percussion
                                # 9..25; those behind are for effects

# Original 77-note percussion maps (OriginFxMapPercussionNote): channel
# (zero = not a percussion note), pitch, and the 17 channels' programs.
PERCUSSION_CHANNEL = (
    b'\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00'
    b'\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00'
    b'\x00\x00\x00\x0a\x0a\x12\x0b\x00\x0c\x0d\x11\x0d\x10\x0d\x0e\x0d'
    b'\x0d\x0f\x0d\x13\x00\x00\x00\x00\x15\x00\x00\x00\x1a\x1a\x19\x14'
    b'\x14\x00\x00\x15\x15\x16\x17\x00\x00\x18\x00\x14\x00')
PERCUSSION_PITCH = (
    b'\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00'
    b'\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00'
    b'\x00\x00\x00\x30\x30\x30\x30\x00\x30\x2a\x47\x2a\x47\x2f\x47\x2f'
    b'\x34\x4f\x34\x4d\x00\x00\x00\x00\x47\x00\x00\x00\x48\x4f\x4f\x40'
    b'\x3a\x00\x00\x59\x54\x30\x48\x00\x00\x24\x00\x60\x00')
PERCUSSION_PROGRAM = (
    b'\x80\x72\x83\x71\x86\x87\x85\x84\x81\x88\x8d\x8f\x90\x91\x93\x8c'
    b'\x8b')

# One voice: 17 words of Player.v
_ON = const(0)                  # sounding, as far as the driver knows
_CHANNEL = const(1)
_NOTE = const(2)
_VELOCITY = const(3)
_KEY = const(4)                 # held: note on seen, note off not yet
_AGE = const(5)
_TIMBRE = const(6)              # offset in the bank, -1 none
_PITCH_STAGE = const(7)
_PITCH = const(8)
_VIB_PHASE = const(9)
_VIB = const(10)
_FNUM = const(11)
_BLOCK = const(12)
_KEY_CODE = const(13)           # block and top bit of the number
_LEVEL_REG = const(14)          # register 0x40, modulator and carrier
_SINCE = const(16)              # song time of the note
_VS = const(17)

# The fields of wcfm's queue that are written here
_CONFIG = const(1)
_KEYED = const(5)
_WAIT = const(127)

# One channel: 6 words of Player.c
_C_PROGRAM = const(0)
_C_VOLUME = const(1)
_C_BEND = const(2)              # centred at zero
_C_MOD_RATE = const(3)          # -1: timbre not looked up yet
_C_MOD_DEPTH = const(4)
_C_RANGE = const(5)             # of the bend
_CS = const(6)


def percussion_note(note):
    """Map a MIDI note to (logical channel, fixed pitch), or None."""
    if note < 0 or note >= len(PERCUSSION_CHANNEL):
        return None
    channel = PERCUSSION_CHANNEL[note]
    if not channel:
        return None
    return channel - 1, PERCUSSION_PITCH[note]


class Player(Output):
    CHANNELS = SONG
    SOFTER = 0                  # for a song's notes, in steps of 0.75 dB

    def __init__(self, start_output=True):
        self.music_playing = False
        self.volume = 100
        self.bank = None
        self._stopping = False
        self._output = False
        self._output_error = None
        self._lock = _thread.allocate_lock()
        self._init_output()     # self.x, q and tab: wcfm's state, queue, table
        self.v = array('i', [0] * (VOICES * _VS))
        self.c = array('i', [0] * (self.CHANNELS * _CS))
        for off in range(0, VOICES * _VS, _VS):
            self.v[off + _TIMBRE] = -1
            self.v[off + _CHANNEL] = 255
        self.age = 0
        self.queued = 0         # song time written to the queue, blocks
        self.service_due = BLOCKS
        self.tick_due = 0       # 65536ths of a MIDI tick
        self.tick_step = 1      # the same, per block
        try:
            self._load_timbres()
        except (OSError, ValueError):
            # Audio is optional: without the converted files the rest of
            # the game must still start.
            return
        for i in range(self.CHANNELS):
            self.c[i * _CS + _C_VOLUME] = 255
            self._set_program(i, PERCUSSION_PROGRAM[i - 9]
                              if 9 <= i < SONG else self.programs[0])
        if start_output:
            self._start_output()

    # -------------------------------------------------------------- timbres
    def _load_timbres(self):
        """Read tim.wc: 'WCT1', a count, and records of 48 bytes."""
        data = D.load('tim.wc')
        if len(data) < 53 or data[:4] != b'WCT1' or \
                len(data) < 5 + data[4] * 48:
            raise ValueError('bad tim.wc')
        # which program each record is for
        self.programs = bytes(data[i] for i in range(52, len(data), 48))
        self.bank = data

    def _timbre(self, program):
        """OriginFxFindTimbre: offset of the program's record in bank.
        Unknown programs get the first record."""
        return 5 + 48 * max(0, self.programs.find(bytes((program,))))

    def _next_layer(self, t):
        """OriginFxNextTimbre: the record that sounds along with t, or 0."""
        return t + 48 if self.bank[t + 38] and \
            t + 96 <= len(self.bank) else 0

    def _s16(self, off):
        value = self.bank[off] | (self.bank[off + 1] << 8)
        return value - 65536 if value >= 32768 else value

    # --------------------------------------------------------------- output
    def set_volume(self, value):
        self.volume = max(0, min(100, int(value)))
        self._show_volume()

    def close(self):
        """Stop output and release every data buffer owned by the player."""
        self._stopping = True
        if self._close_output() is False:
            return              # called from the output thread itself
        self.unload_song()
        self.bank = None

    # The effects player has no song.  MusicPlayer overrides this hook.
    def unload_song(self):
        self.music_playing = False

    def _advance(self, lead):
        """Write the song's next events into the queue, until it holds
        `lead` blocks of song time. Caller holds the lock."""
        x = self.x                      # x[164]: song time played
        free = 255
        while ((self.queued - x[164]) & 0x3FFFFFFF) < lead and free > 128:
            if self.service_due <= 0:
                self.service_due += BLOCKS
                self._service()
            n = (self.service_due + 959) // 960     # 60 Hz
            if self.music_playing:
                while self.tick_due <= 0 and self.music_playing:
                    self.tick_due += self._tick()
                k = (self.tick_due + self.tick_step - 1) // self.tick_step
                if k < n:
                    n = k
                self.tick_due -= self.tick_step * n
            self.service_due -= 960 * n
            self.queued = (self.queued + n) & 0x3FFFFFFF
            free = self._send(_WAIT, n)

    def _send(self, code, value):
        """One word for wcfm.work(). Returns the free words left."""
        for _ in range(1000):
            free = wcfm.send(self.x, self.q, code, value)
            if free >= 0:
                return free
            self._make_room()
        return 0

    # ------------------------------------------------------------- channels
    def _set_program(self, channel, program):
        """OriginFxSetProgram: release the channel's notes and detach its
        voices. The vibrato follows with the first note."""
        self._all_notes_off(channel)
        v = self.v
        for off in range(0, VOICES * _VS, _VS):
            if v[off + _CHANNEL] == channel:
                v[off + _TIMBRE] = -1
                v[off + _CHANNEL] = 255
        c = channel * _CS
        self.c[c + _C_PROGRAM] = program
        self.c[c + _C_MOD_RATE] = -1

    def _channel_timbre(self, c):
        t = self._timbre(self.c[c + _C_PROGRAM])
        if self.c[c + _C_MOD_RATE] < 0:
            self.c[c + _C_MOD_RATE] = self.bank[t + 16]
            self.c[c + _C_MOD_DEPTH] = self.bank[t + 17]
            self.c[c + _C_RANGE] = self.bank[t + 14]
        return t

    def _bend(self, channel, value):
        self.c[channel * _CS + _C_BEND] = value
        for off in range(0, VOICES * _VS, _VS):
            if self.v[off + _KEY] and self.v[off + _CHANNEL] == channel:
                self._pitch(off // _VS)

    def _controller(self, channel, controller, value):
        """OriginFxApplyControlChange. Panning (10) has no meaning here."""
        c = channel * _CS
        if controller == 7:
            self.c[c + _C_VOLUME] = value + 128
        elif controller == 123:
            self._all_notes_off(channel)
        elif controller == 1:
            t = self._channel_timbre(c)
            self.c[c + _C_MOD_DEPTH] = \
                (self.bank[t + 15] * value >> 7) + self.bank[t + 17]
        elif controller == 121:
            if self.c[c + _C_MOD_RATE] >= 0:
                self.c[c + _C_MOD_RATE] = -1
                self._channel_timbre(c)
            self.c[c + _C_VOLUME] = 255
            self._bend(channel, 0)

    def _control_change(self, channel, controller, value):
        # MIDI channel 9 stands for all the percussion channels
        if channel == 9:
            for pseudo in range(10, SONG):
                self._controller(pseudo, controller, value)
        self._controller(channel, controller, value)

    # ---------------------------------------------------------------- notes
    def _choose_voice(self):
        """The free voice released longest ago, else the oldest note of
        the song, else the oldest effect that shares the chip with it."""
        v = self.v
        free = held = effect = -1
        for off in range(0, VOICES * _VS, _VS):
            age = v[off + _AGE]
            if not v[off + _KEY]:
                if free < 0 or age < v[free + _AGE]:
                    free = off
            elif v[off + _CHANNEL] < SONG:
                if held < 0 or age < v[held + _AGE]:
                    held = off
            elif effect < 0 or age < v[effect + _AGE]:
                effect = off
        if free >= 0:
            return free
        return held if held >= 0 else effect

    def _note_on(self, channel, note, velocity):
        t = self._channel_timbre(channel * _CS)
        while t:
            self._start_voice(channel, note, velocity, t)
            t = self._next_layer(t)

    def _start_voice(self, channel, note, velocity, t):
        """OriginFxStartTimbre + OriginFxProgramVoice."""
        off = self._choose_voice()
        v = self.v
        bank = self.bank
        self.age += 1
        v[off + _AGE] = self.age
        v[off + _CHANNEL] = channel
        v[off + _NOTE] = note
        v[off + _VELOCITY] = velocity
        v[off + _KEY] = 1
        v[off + _TIMBRE] = t
        v[off + _PITCH_STAGE] = 2
        v[off + _PITCH] = self._s16(t + 18)
        v[off + _VIB_PHASE] = 0
        v[off + _VIB] = 0
        v[off + _SINCE] = self.queued
        v[off + _ON] = 1
        code = off // _VS * 8
        m = bank[t]
        c = bank[t + 5]
        self._send(code + _CONFIG,
                   ((bank[t + 10] >> 1) & 7) | ((bank[t + 10] & 1) << 3) |
                   ((m & 15) << 4) | ((c & 15) << 8) |
                   (self._mode(m) << 12) | (self._mode(c) << 20) |
                   ((bank[t + 4] & 3) << 16) | ((bank[t + 9] & 3) << 18))
        self._levels(off, t)
        v[off + _BLOCK] = -1            # have _pitch send the levels
        v[off + _KEY_CODE] = -1         # and rates as well
        self._pitch(off // _VS)
        self._send(code + _KEYED, 1)

    def _mode(self, reg):
        """Register 0x20: tremolo, vibrato, sustained as bits 0, 1, 2."""
        return (reg >> 7) | ((reg >> 5) & 2) | ((reg >> 3) & 4)

    def _levels(self, off, t):
        """OriginFxWriteVoiceLevels: velocity and channel volume."""
        v = self.v
        bank = self.bank
        soft = 63 - v[off + _VELOCITY]
        volume = self.c[v[off + _CHANNEL] * _CS + _C_VOLUME]
        softer = self.SOFTER if v[off + _CHANNEL] < SONG else 0
        reg = bank[t + 6]
        sense = min(7, bank[t + 12])
        total = 63 - (reg & 63) - (soft >> (7 - sense))
        total = 63 - (volume * total >> 8)
        v[off + _LEVEL_REG + 1] = (reg & 0xC0) | \
            min(63, max(0, total) + softer)
        reg = bank[t + 1]
        sense = min(7, bank[t + 13])
        if sense:
            total = (reg & 63) + (soft >> (7 - sense))
            reg = (reg & 0xC0) | max(0, min(63, total))
        if softer and bank[t + 10] & 1:         # this one is heard as well
            reg = (reg & 0xC0) | min(63, (reg & 63) + softer)
        v[off + _LEVEL_REG] = reg

    def _release(self, off):
        v = self.v
        v[off + _KEY] = 0
        v[off + _PITCH_STAGE] = 0
        self.age += 1
        v[off + _AGE] = self.age
        self._send(off // _VS * 8 + _KEYED, 0)

    def _note_off(self, channel, note):
        """OriginFxNoteOff: one voice per layer of the timbre."""
        c = channel * _CS
        if self.c[c + _C_MOD_RATE] < 0:
            return                      # it has not played yet
        v = self.v
        t = self._timbre(self.c[c + _C_PROGRAM])
        while t:
            for off in range(0, VOICES * _VS, _VS):
                if v[off + _KEY] and v[off + _NOTE] == note and \
                        v[off + _CHANNEL] == channel and \
                        v[off + _TIMBRE] == t:
                    self._release(off)
                    break
            t = self._next_layer(t)

    def _all_notes_off(self, channel):
        """Release the notes of one channel, or of the song (-1)."""
        v = self.v
        for off in range(0, VOICES * _VS, _VS):
            c = v[off + _CHANNEL]
            if v[off + _KEY] and (c == channel or channel < 0 and c < SONG):
                self._release(off)

    # ------------------------------------------------------- 60 Hz service
    def _service(self):
        """OriginFxService: pitch envelopes and the driver's vibrato."""
        self._pitch(-1)

    def _pitch(self, voice):
        """Send the frequency of one voice; -1 is the service of all."""
        for _ in range(1000):
            if wcfm.pitch(self.x, self.q, self.tab, self.v, self.c,
                          self.bank, voice):
                return
            self._make_room()
