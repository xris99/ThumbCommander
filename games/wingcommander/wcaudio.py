"""Small AdLib/OPL-style player for Wing Commander 1.

The game and the PC emulator use this same integer renderer.  The only
platform-specific part is the output: PWM on the Thumby and pygame on a PC.
No sampled audio is involved.

Asset formats are written by tool/wc1/audio.py:
  tim.wc  the original 48-byte AdLib timbre records
  sfx.wc  the 36 original eight-byte effect records

The effects-only Player owns no song buffer.  wcmusic.MusicPlayer adds the
indexed mus.wc sequencer for menu phases.  Both deliberately keep large data
phase-owned; close() the player and drop it before popping its module from
sys.modules, because a live instance keeps the module's code alive.
"""

from array import array
from struct import pack
import os
import math
import time
import _thread

try:
    from machine import PWM, Pin
    _HARDWARE = True
except ImportError:
    _HARDWARE = False

RATE = 15625
BLOCK = 64
# CPython's pygame stream needs larger chunks than the device's tight
# hardware loop.  Keep the device allocation and timing unchanged.
PC_BLOCK = 512
PC_CHANNEL = 1                 # channel 0 belongs to legacy engine audio
VOICES = 8
MUSIC_VOICES = 6
MUSIC_CHANNELS = 26           # MIDI 0..8 and percussion 9..25
EFFECT_CHANNEL = 26           # eight private effect channels, 26..33
CHANNELS = 34
EFFECT_SLOTS = 8

# OPL frequency numbers, one octave.  The fractional part is interpolated
# by the pitch envelope and vibrato code below.
FNUM = (485, 514, 544, 577, 611, 647, 686,
        727, 770, 816, 864, 915, 970)
# OPL multiplier register low nibble -> twice the actual multiplier.
# The chip uses 0.5, 1, 2, ..., 9, 10, 10, 12, 12, 15, 15.
MULT2 = (1, 2, 4, 6, 8, 10, 12, 14,
         16, 18, 20, 20, 24, 24, 30, 30)

# Original 77-note percussion maps (wc1-re OriginFxMapPercussionNote).
# A zero channel means that the MIDI note is not a percussion note.
PERCUSSION_CHANNEL = (
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 10, 10, 18, 11, 0, 12, 13, 17, 13, 16, 13, 14, 13,
    13, 15, 13, 19, 0, 0, 0, 0, 21, 0, 0, 0, 26, 26, 25, 20,
    20, 0, 0, 21, 21, 22, 23, 0, 0, 24, 0, 20, 0)
PERCUSSION_PITCH = (
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 48, 48, 48, 48, 0, 48, 42, 71, 42, 71, 47, 71, 47,
    52, 79, 52, 77, 0, 0, 0, 0, 71, 0, 0, 0, 72, 79, 79, 64,
    58, 0, 0, 89, 84, 48, 72, 0, 0, 36, 0, 96, 0)
PERCUSSION_PROGRAM = (
    0x80, 0x72, 0x83, 0x71, 0x86, 0x87, 0x85, 0x84, 0x81,
    0x88, 0x8D, 0x8F, 0x90, 0x91, 0x93, 0x8C, 0x8B)


def percussion_note(note):
    """Map a MIDI note to (logical channel, fixed pitch), or None."""
    if note < 0 or note >= len(PERCUSSION_CHANNEL):
        return None
    channel = PERCUSSION_CHANNEL[note]
    if not channel:
        return None
    return channel - 1, PERCUSSION_PITCH[note]

# Flat voice state.  Keeping this in arrays rather than 8 objects with
# dozens of attributes matters on the MicroPython heap.
(V_ACTIVE, V_CHANNEL, V_NOTE, V_PROGRAM, V_KEY, V_AGE,
 V_PHASE_M, V_PHASE_C, V_INC_M, V_INC_C,
 V_ENV_M, V_ENV_C, V_STAGE_M, V_STAGE_C, V_ATT_M, V_ATT_C,
 V_MOD1, V_MOD2, V_FEEDBACK, V_CONNECTION,
 V_WAVE_M, V_WAVE_C, V_SUSTAIN_M, V_SUSTAIN_C,
 V_RATE_M, V_RATE_C, V_DECAY_M, V_DECAY_C, V_RELEASE_M, V_RELEASE_C,
 V_PITCH_STAGE, V_PITCH_VALUE, V_VIB_PHASE, V_VIB_VALUE,
 V_FNUM, V_BLOCK, V_EFFECT, V_TIMBRE, V_LAYER, V_MODE_M, V_MODE_C,
 V_VELOCITY) = range(42)
VS = 42

(C_PROGRAM, C_VOLUME, C_PAN, C_BEND, C_MOD_RATE, C_MOD_DEPTH) = range(6)
CS = 6

(E_ACTIVE, E_NUMBER, E_RECORD, E_VOICE, E_CHANNEL, E_NOTE, E_TARGET,
 E_START, E_REMAINING, E_FLAGS, E_PRIORITY, E_TAG, E_AGE) = range(13)
ES = 13

def _u32(value):
    value &= 0xFFFFFFFF
    return value if value < 0x80000000 else value - 0x100000000


def _s16(value):
    return value - 65536 if value >= 32768 else value


class Player:
    """One phase-owned AdLib player.

    This is the flight configuration: no mus.wc is opened and all eight
    voices are available to effects.  ``start_output=False`` is useful for
    renderer tests and headless PC runs.
    """

    def __init__(self, start_output=True, root='assets/'):
        self.root = root
        self.music_playing = False
        self.volume = 100
        self._stopping = False
        self._output = False
        self._thread = None
        self._channel = None
        self._pwm = None
        self._last_sound = None
        self._output_error = None
        # PC mixer calls and shutdown are serialized separately from the
        # renderer lock.  The hardware path does not use either object.
        self._output_lock = None
        self._pygame = None
        self._pc_audio = None
        self._lock = _thread.allocate_lock()

        self.bank = None
        self.bank_count = 0
        self.effects = None
        self.sin = array('h', [0] * 1024)
        for i in range(1024):
            self.sin[i] = int(4095 * math.sin(i * math.pi / 512.0))

        self.v = array('i', [0] * (VOICES * VS))
        self.c = array('i', [0] * (CHANNELS * CS))
        self.e = array('i', [0] * (EFFECT_SLOTS * ES))
        for i in range(CHANNELS):
            self.c[i * CS + C_VOLUME] = 255
            self.c[i * CS + C_PAN] = 64
        for i in range(VOICES):
            self.v[i * VS + V_EFFECT] = -1
            self.v[i * VS + V_TIMBRE] = -1
            self.v[i * VS + V_CHANNEL] = 255
        for i in range(EFFECT_SLOTS):
            self.e[i * ES + E_RECORD] = -1
            self.e[i * ES + E_VOICE] = -1
            self.e[i * ES + E_TAG] = -1

        self.pcm = array('h', [0] * (BLOCK if _HARDWARE else PC_BLOCK))
        self.service_acc = 0
        self.env_acc = 0

        try:
            self._load_timbres()
            self._load_effects()
        except (OSError, ValueError, IndexError, MemoryError):
            # Audio is optional when the player's own converted assets are
            # absent.  The rest of the game must still start.
            self.bank = None
            self.effects = None

        if self.bank is not None:
            self._initialize_channels()
        if start_output:
            self._start_output()

    # ---------------------------------------------------------- assets
    def _path(self, name):
        return os.path.join(self.root, name)

    def _load_timbres(self):
        with open(self._path('tim.wc'), 'rb') as f:
            data = f.read()
        if len(data) < 5 or data[:4] != b'WCT1':
            raise ValueError('bad tim.wc')
        self.bank = bytearray(data)
        self.bank_count = self.bank[4]
        if len(self.bank) < 5 + self.bank_count * 48:
            raise ValueError('short tim.wc')

    def _load_effects(self):
        with open(self._path('sfx.wc'), 'rb') as f:
            data = f.read()
        if len(data) < 4 + 36 * 8 or data[:4] != b'WCS1':
            raise ValueError('bad sfx.wc')
        self.effects = data[4:4 + 36 * 8]

    def _timbre_offset(self, program):
        if self.bank is None:
            return -1
        base = 5
        for i in range(self.bank_count):
            off = base + i * 48
            if self.bank[off + 47] == program:
                return off
        return base if self.bank_count else -1

    def _initialize_channels(self):
        """Set the driver's initial channel programs and modulation state."""
        default = self.bank[5 + 47] if self.bank_count else 0
        for i in range(CHANNELS):
            self.c[i * CS + C_VOLUME] = 255
            self.c[i * CS + C_PAN] = 64
            self.c[i * CS + C_BEND] = 0
            self._set_program(i, default)
        for i, program in enumerate(PERCUSSION_PROGRAM):
            self._set_program(9 + i, program)

    def _set_program(self, channel, program):
        """Select a program, silence its old notes, and load vibrato state."""
        if channel < 0 or channel >= CHANNELS:
            return
        self._all_notes_off(channel)
        # A program change also detaches inactive voice records, as the
        # original driver does.  This prevents a later note-off from finding
        # a voice belonging to the previous program.
        for i in range(VOICES):
            off = i * VS
            if self.v[off + V_CHANNEL] == channel and \
                    self.v[off + V_TIMBRE] >= 0:
                self.v[off + V_TIMBRE] = -1
                self.v[off + V_CHANNEL] = 255
        self.c[channel * CS + C_PROGRAM] = program
        timbre = self._timbre_offset(program)
        if timbre >= 0:
            self.c[channel * CS + C_MOD_RATE] = self.bank[timbre + 16]
            self.c[channel * CS + C_MOD_DEPTH] = self.bank[timbre + 17]

    def _update_channel_voices(self, channel, update_frequency=False,
                               update_level=False):
        for i in range(VOICES):
            off = i * VS
            if self.v[off + V_ACTIVE] and \
                    self.v[off + V_CHANNEL] == channel:
                if update_frequency:
                    self._write_frequency(i)
                if update_level:
                    self._write_levels(i)

    def _apply_controller(self, channel, controller, value):
        """Apply the OriginFX controllers used by the original songs."""
        if channel < 0 or channel >= CHANNELS:
            return
        timbre = self._timbre_offset(self.c[channel * CS + C_PROGRAM])
        if controller == 1:
            if timbre >= 0:
                self.c[channel * CS + C_MOD_DEPTH] = (
                    (self.bank[timbre + 15] * value >> 7) +
                    self.bank[timbre + 17])
        elif controller == 7:
            self.c[channel * CS + C_VOLUME] = value + 128
        elif controller == 10:
            # This renderer is mono.  Keep the controller value for parity
            # with the driver, but do not apply stereo panning to the mix.
            self.c[channel * CS + C_PAN] = min(127, value)
        elif controller == 123:
            self._all_notes_off(channel)
        elif controller == 121:
            if timbre >= 0:
                self.c[channel * CS + C_MOD_DEPTH] = self.bank[timbre + 17]
            self.c[channel * CS + C_VOLUME] = 255
            self.c[channel * CS + C_BEND] = 0
            self._update_channel_voices(channel, update_frequency=True)

    def _control_change(self, channel, controller, value):
        # MIDI channel 9 is fanned out to all percussion pseudo-channels,
        # and then applied to channel 9 itself.
        if channel == 9:
            for pseudo in range(9, MUSIC_CHANNELS):
                self._apply_controller(pseudo, controller, value)
        self._apply_controller(channel, controller, value)

    # ---------------------------------------------------------- output
    def _start_output(self):
        # A previous output thread may have failed; a retry starts with a
        # clean error state so callers never mistake the old failure for a
        # successfully restarted stream.
        self._output_error = None
        if _HARDWARE:
            try:
                self._pwm = PWM(Pin(23), freq=120000)
                _thread.start_new_thread(audio_loop, (self,))
                self._output = True
            except Exception as exc:
                self._output_error = exc
                self._pwm = None
                self._output = False
            return self._output
        try:
            import threading
            import pygame
            from thumby_engine.audio import pc as _pc_audio
            old_thread = self._thread
            if old_thread is not None and old_thread.is_alive():
                raise RuntimeError('FM output thread is already running')
            self._pygame = pygame
            self._pc_audio = _pc_audio
            self._output_lock = threading.Lock()
            # pygame's channel table is freed by mixer_quit().  Use the same
            # lock as the display shutdown path for initialization and all
            # native channel operations below.
            with _pc_audio.mixer_lock:
                pygame.mixer.pre_init(frequency=RATE, size=-16, channels=1,
                                      buffer=512)
                if not pygame.mixer.get_init():
                    pygame.mixer.init()
                self._channel = pygame.mixer.Channel(PC_CHANNEL)
                # Channel 1 is dedicated to this player.  The teardown helper
                # also flushes any stale current/queued Sound references.
                self._stop_pc_channel()
            _pc_audio.register_fm_player(self)
            self._stopping = False
            self._output = True
            self._thread = threading.Thread(target=self._pc_loop,
                                            name='wc-adlib', daemon=True)
            self._thread.start()
            return True
        except Exception as exc:
            # Do not report a successfully started scene when the mixer or
            # output thread could not be created.
            self._stopping = True
            thread = self._thread
            if thread is not None and thread.is_alive():
                thread.join()
            if self._pc_audio is not None:
                self._pc_audio.unregister_fm_player(self)
                self._pc_audio = None
            self._thread = None
            self._channel = None
            self._output_lock = None
            self._pygame = None
            self._output_error = exc
            self._output = False
            return False

    def _stop_pc_channel(self):
        """Halt channel 1 and clear pygame's current/queued Sound refs."""
        channel = self._channel
        pygame = self._pygame
        pc_audio = self._pc_audio
        if channel is None or pygame is None or pc_audio is None:
            return
        try:
            with pc_audio.mixer_lock:
                if pygame.mixer.get_init():
                    # Mix_HaltChannel() (Channel.stop()) does not clear
                    # pygame's Python queue reference.  A stop during the
                    # native end-callback handoff can therefore leave a stale
                    # queued Sound and no current Sound.  Channel.play()
                    # clears both references; use a temporary silent block
                    # and halt it immediately so no extra audio is audible.
                    channel.stop()
                    silent = pygame.mixer.Sound(
                        buffer=pack('<%dh' % PC_BLOCK, *([0] * PC_BLOCK)))
                    channel.play(silent)
                    channel.stop()
        except Exception:
            # The mixer may already be closing during interpreter teardown.
            # shutdown_audio() still joins the thread before pygame.quit().
            pass
        finally:
            self._last_sound = None

    def _pc_loop(self):
        pygame = self._pygame
        channel = self._channel
        lock = self._output_lock
        mixer_lock = self._pc_audio.mixer_lock
        while True:
            try:
                with lock:
                    if self._stopping:
                        break
                    with mixer_lock:
                        # get_sound() and get_queue() in pygame 2.6 do not check
                        # mixer initialization themselves.  Check it while the
                        # shutdown lock is held before touching the channel.
                        if not pygame.mixer.get_init():
                            break
                        current = channel.get_sound()
                        queued = channel.get_queue()
                        busy = channel.get_busy()
                        if current is None and not busy:
                            # Start a fresh block on an idle channel.  play()
                            # also clears a stale queued Sound left by a native
                            # callback/stop race; stop() alone cannot do that.
                            self.render_into(self.pcm, PC_BLOCK)
                            sound = pygame.mixer.Sound(
                                buffer=pack('<%dh' % PC_BLOCK, *self.pcm))
                            self._last_sound = sound
                            channel.play(sound)
                        elif current is not None and queued is None:
                            # Keep one successor queued.  If the current block
                            # has just ended, pygame's end callback will promote
                            # this successor instead of requiring another play().
                            self.render_into(self.pcm, PC_BLOCK)
                            sound = pygame.mixer.Sound(
                                buffer=pack('<%dh' % PC_BLOCK, *self.pcm))
                            self._last_sound = sound
                            channel.queue(sound)
                        # If current is non-None with a queued successor, or
                        # busy is true while current is None, wait for pygame's
                        # callback.  In particular, never call play(queued):
                        # get_busy() can briefly be false during that handoff.
                time.sleep(0.001)
            except Exception as exc:
                # Keep the game loop alive, but retain the failure for PC
                # tests and diagnostics instead of silently producing no
                # sound.  Closing the mixer can also interrupt this thread.
                if not self._stopping:
                    self._output_error = exc
                    self._output = False
                break
        if not self._stopping:
            self._output = False

    def _hardware_loop(self):
        pwm = self._pwm
        while not self._stopping and pwm is not None:
            self.render_into(self.pcm, BLOCK)
            for sample in self.pcm:
                pwm.duty_u16(sample + 32768)
                time.sleep_us(64)

    def close(self):
        """Stop output and release every data buffer owned by the player."""
        self._stopping = True
        thread = self._thread
        if thread is not None and hasattr(thread, 'join'):
            import threading
            if thread is threading.current_thread():
                # Phase cleanup runs on the game thread.  If a caller does
                # close from the output thread itself, do not free buffers out
                # from under that thread; it will exit on the stopping flag.
                self._output = False
                return
            # Let the output thread observe _stopping and exit before making
            # the final native channel call.  Holding _output_lock while joining
            # could deadlock if it is waiting for that lock.
            thread.join()
            self._thread = None
        lock = self._output_lock
        if lock is not None:
            # No output-thread mixer call remains after the join.  Stop the
            # current and queued blocks once, under the mixer shutdown lock.
            with lock:
                self._stop_pc_channel()
        if self._pwm is not None:
            try:
                self._pwm.duty_u16(32768)
            except Exception:
                pass
            self._pwm = None
        self._channel = None
        self._last_sound = None
        self._output_lock = None
        self._pygame = None
        if self._pc_audio is not None:
            self._pc_audio.unregister_fm_player(self)
            self._pc_audio = None
        self.unload_song()
        self.bank = None
        self.effects = None
        self.sin = None
        self.pcm = None
        self._output = False

    # The effects-only core has no song buffer.  MusicPlayer overrides this
    # hook; keeping it here lets close() use one lifecycle for both classes.
    def unload_song(self):
        self.music_playing = False

    unload_music = unload_song

    # ------------------------------------------------------- notes/FM
    def _alloc_voice(self, first, last):
        oldest = -1
        oldest_age = -1
        for i in range(first, last):
            off = i * VS
            if not self.v[off + V_ACTIVE]:
                return i
            age = self.v[off + V_AGE]
            if age > oldest_age:
                oldest_age = age
                oldest = i
        if oldest >= 0:
            off = oldest * VS
            effect = self.v[off + V_EFFECT]
            if effect >= 0:
                self.e[effect * ES + E_ACTIVE] = 0
                self.e[effect * ES + E_VOICE] = -1
            self.v[off + V_ACTIVE] = 0
        return oldest

    def _note_on(self, channel, note, velocity, program=None, effect=-1,
                 layer=0, voice=-1):
        if channel < 0 or channel >= CHANNELS or note < 0 or note > 127:
            return -1
        if program is None:
            program = self.c[channel * CS + C_PROGRAM]
        if channel >= EFFECT_CHANNEL:
            first = MUSIC_VOICES if self.music_playing else 0
            last = VOICES
        else:
            first = 0
            last = MUSIC_VOICES if self.music_playing else VOICES
        if voice < 0:
            voice = self._alloc_voice(first, last)
        elif voice < first or voice >= last:
            return -1
        if voice < 0:
            return -1
        timbre = self._timbre_offset(program)
        if timbre < 0:
            return -1
        off = voice * VS
        t = timbre
        # Operator register fields.
        mr20, mr40, mr60, mr80, mrE0 = self.bank[t:t + 5]
        cr20, cr40, cr60, cr80, crE0 = self.bank[t + 5:t + 10]
        c0 = self.bank[t + 10]
        self.v[off + V_ACTIVE] = 1
        self.v[off + V_CHANNEL] = channel
        self.v[off + V_NOTE] = note
        self.v[off + V_PROGRAM] = program
        self.v[off + V_VELOCITY] = max(0, min(127, velocity))
        self.v[off + V_KEY] = 1
        self.v[off + V_AGE] = 0
        self.v[off + V_PHASE_M] = 0
        self.v[off + V_PHASE_C] = 0
        self.v[off + V_MOD1] = 0
        self.v[off + V_MOD2] = 0
        self.v[off + V_FEEDBACK] = (c0 >> 1) & 7
        self.v[off + V_CONNECTION] = c0 & 1
        self.v[off + V_WAVE_M] = mrE0 & 3
        self.v[off + V_WAVE_C] = crE0 & 3
        self.v[off + V_RATE_M] = mr60 >> 4
        self.v[off + V_RATE_C] = cr60 >> 4
        self.v[off + V_DECAY_M] = mr60 & 15
        self.v[off + V_DECAY_C] = cr60 & 15
        self.v[off + V_RELEASE_M] = mr80 & 15
        self.v[off + V_RELEASE_C] = cr80 & 15
        self.v[off + V_SUSTAIN_M] = (mr80 >> 4) * 64
        self.v[off + V_SUSTAIN_C] = (cr80 >> 4) * 64
        self.v[off + V_MODE_M] = 1 if mr20 & 0x20 else 0
        self.v[off + V_MODE_C] = 1 if cr20 & 0x20 else 0
        self.v[off + V_ENV_M] = 1023
        self.v[off + V_ENV_C] = 1023
        self.v[off + V_STAGE_M] = 0
        self.v[off + V_STAGE_C] = 0
        self.v[off + V_PITCH_STAGE] = 2
        self.v[off + V_PITCH_VALUE] = _s16(
            self.bank[t + 18] | (self.bank[t + 19] << 8))
        self.v[off + V_VIB_PHASE] = 0
        self.v[off + V_VIB_VALUE] = 0
        self.v[off + V_EFFECT] = effect
        self.v[off + V_TIMBRE] = timbre
        self.v[off + V_LAYER] = layer
        self._write_levels(voice)
        if self.v[off + V_RATE_M] == 0:
            self.v[off + V_ENV_M] = 0
            self.v[off + V_STAGE_M] = 1
        if self.v[off + V_RATE_C] == 0:
            self.v[off + V_ENV_C] = 0
            self.v[off + V_STAGE_C] = 1
        self._write_frequency(voice)
        # A layer bit starts the following timbre as a second voice.  The
        # layer flag prevents recursive layering.
        if not layer and self.bank[t + 38] & 1:
            next_t = t + 48
            if next_t + 48 <= len(self.bank):
                next_program = self.bank[next_t + 47]
                self._note_on(channel, note, velocity, next_program,
                              effect, 1)
        return voice

    def _write_levels(self, voice):
        """Write the two OPL total-level registers for a voice.

        V_ATT_* keeps the complete register, including its two key-scale
        bits.  The operator uses the low six bits; retaining the high bits
        makes the register state faithful without another voice array.
        """
        off = voice * VS
        t = self.v[off + V_TIMBRE]
        if t < 0:
            return
        channel = self.v[off + V_CHANNEL]
        velocity = self.v[off + V_VELOCITY]
        volume = self.c[channel * CS + C_VOLUME]

        carrier_reg = self.bank[t + 6]
        sensitivity = self.bank[t + 12]
        if sensitivity == 0 and volume >= 256:
            carrier_level = carrier_reg
        else:
            sensitivity = min(7, sensitivity)
            total = (carrier_reg & 0x3F) + (
                (63 - velocity) >> (7 - sensitivity))
            total = 63 - ((volume * (63 - total)) >> 8)
            total = max(0, min(63, total))
            carrier_level = (carrier_reg & 0xC0) | total

        modulator_reg = self.bank[t + 1]
        sensitivity = self.bank[t + 13]
        if sensitivity:
            sensitivity = min(7, sensitivity)
            total = (modulator_reg & 0x3F) + (
                (63 - velocity) >> (7 - sensitivity))
            total = max(0, min(63, total))
            modulator_level = (modulator_reg & 0xC0) | total
        else:
            # With no modulator velocity sensitivity the original leaves
            # register 0x40 untouched; channel volume does not affect it.
            modulator_level = modulator_reg

        self.v[off + V_ATT_C] = carrier_level
        self.v[off + V_ATT_M] = modulator_level

    def _note_off(self, channel, note):
        for i in range(VOICES):
            off = i * VS
            if self.v[off + V_ACTIVE] and \
                    self.v[off + V_CHANNEL] == channel and \
                    self.v[off + V_NOTE] == note:
                self.v[off + V_KEY] = 0
                self.v[off + V_STAGE_M] = 3
                self.v[off + V_STAGE_C] = 3
                self.v[off + V_PITCH_STAGE] = 0

    def _all_notes_off(self, channel):
        """Immediately silence voices on one channel, or on all channels.

        Percussion fan-out is handled by _control_change(), not by this
        primitive.  Ordinary note-off still uses the release envelope; an
        all-notes-off/program change is a driver-level silence operation.
        """
        for i in range(VOICES):
            off = i * VS
            if not self.v[off + V_ACTIVE]:
                continue
            if channel >= 0 and self.v[off + V_CHANNEL] != channel:
                continue
            self.v[off + V_ACTIVE] = 0
            self.v[off + V_KEY] = 0
            self.v[off + V_ENV_M] = 1023
            self.v[off + V_ENV_C] = 1023
            self.v[off + V_STAGE_M] = 4
            self.v[off + V_STAGE_C] = 4
            self.v[off + V_PITCH_STAGE] = 1
            self.v[off + V_VIB_VALUE] = 0

    def note_on(self, channel, note, velocity, program=None):
        if channel == 9:
            mapped = percussion_note(note)
            if mapped is None:
                return -1
            channel, note = mapped
        self._lock.acquire()
        try:
            return self._note_on(channel, note, velocity, program)
        finally:
            self._lock.release()

    def note_off(self, channel, note):
        if channel == 9:
            mapped = percussion_note(note)
            if mapped is None:
                return
            channel, note = mapped
        self._lock.acquire()
        try:
            self._note_off(channel, note)
        finally:
            self._lock.release()

    def _write_frequency(self, voice):
        off = voice * VS
        t = self.v[off + V_TIMBRE]
        channel = self.v[off + V_CHANNEL]
        if t < 0 or channel < 0 or channel >= CHANNELS:
            return
        note = self.v[off + V_NOTE]

        # Key tracking is a signed byte.  Negative values reverse the
        # note displacement and use the complemented shift count; the
        # 60 * 256 term restores the OPL octave after that shift.
        keytrack = self.bank[t + 39]
        if keytrack >= 128:
            keytrack -= 256
        key_pitch = (note - 60) * 256
        if keytrack < 0:
            key_pitch = -key_pitch
            tracking_shift = (~keytrack) & 0xFF
        else:
            tracking_shift = keytrack
        key_pitch = (key_pitch >> tracking_shift) + 60 * 256

        # Pitch bend uses the range of the channel's selected program,
        # which can differ from a layered voice's own timbre.
        channel_t = self._timbre_offset(
            self.c[channel * CS + C_PROGRAM])
        if channel_t < 0:
            channel_t = t
        bend = self.c[channel * CS + C_BEND]       # centered at zero
        pitch = key_pitch + self.v[off + V_PITCH_VALUE]
        pitch += _s16(self.bank[t + 36] | (self.bank[t + 37] << 8))
        pitch += self.v[off + V_VIB_VALUE]
        pitch += (bend * self.bank[channel_t + 14]) >> 8

        # The C reference truncates pitch / 256 and pitch % 256, then
        # normalizes a negative fraction.  Do the same explicitly rather
        # than relying on Python's floor division at negative pitches.
        note_value = pitch // 256 if pitch >= 0 else -((-pitch) // 256)
        fraction = pitch - note_value * 256
        if fraction < 0:
            fraction += 256
            note_value -= 1
        index = (note_value + 6) % 12
        block = (note_value + 6) // 12 - 2
        block = max(0, min(7, block))
        f0 = FNUM[index]
        f1 = FNUM[index + 1]       # the thirteenth entry is intentional
        frequency = f0 + ((f1 - f0) * fraction) // 256
        frequency = min(0x3FF, frequency)
        self.v[off + V_FNUM] = frequency
        self.v[off + V_BLOCK] = block

        for carrier in (0, 1):
            treg = self.bank[t + (5 if carrier else 0)]
            mult2 = MULT2[treg & 15]
            # OPL has a 20-bit phase at 49716 Hz; this renderer has a
            # 32-bit phase at RATE.  With MULT2 = 2 * multiplier, the
            # conversion is exactly fnum * MULT2 * 49716 * 2^(block+11) / RATE.
            inc = (frequency * mult2 * 49716 << (block + 11)) // RATE
            self.v[off + (V_INC_C if carrier else V_INC_M)] = _u32(inc)

    def _update_pitch(self, voice):
        off = voice * VS
        t = self.v[off + V_TIMBRE]
        if t < 0:
            return
        changed = False
        stage = self.v[off + V_PITCH_STAGE]
        if stage in (0, 2, 3, 4):
            # Release, then the three timed envelope stages.  Rates and
            # targets are little-endian 16-bit values, including zero.
            roff = 32 if stage == 0 else (stage - 2) * 4 + 20
            rate = self.bank[t + roff] | (self.bank[t + roff + 1] << 8)
            target = _s16(self.bank[t + roff + 2] |
                          (self.bank[t + roff + 3] << 8))
            value = self.v[off + V_PITCH_VALUE]
            distance = target - value
            if distance < 0:
                distance = -distance
            if distance < rate:
                value = target
                stage += 1
                self.v[off + V_PITCH_STAGE] = stage
            elif value < target:
                value += rate
            else:
                value -= rate
            self.v[off + V_PITCH_VALUE] = value
            changed = True

        channel = self.v[off + V_CHANNEL]
        rate = self.c[channel * CS + C_MOD_RATE]
        depth = self.c[channel * CS + C_MOD_DEPTH]
        if rate:
            phase = (self.v[off + V_VIB_PHASE] + rate) & 255
            self.v[off + V_VIB_PHASE] = phase
            # Signed 8-bit triangle, folded back into the driver's range.
            triangle = phase if phase < 128 else phase - 256
            if triangle > 63 or triangle < -64:
                phase = (128 - phase) & 255
                triangle = phase if phase < 128 else phase - 256
            self.v[off + V_VIB_VALUE] = (depth * triangle) >> 4
            changed = True
        if changed:
            self._write_frequency(voice)

    def _update_envelopes(self):
        for voice in range(VOICES):
            off = voice * VS
            if not self.v[off + V_ACTIVE]:
                continue
            for carrier in (0, 1):
                env_field = V_ENV_C if carrier else V_ENV_M
                stage_field = V_STAGE_C if carrier else V_STAGE_M
                rate_field = V_RATE_C if carrier else V_RATE_M
                decay_field = V_DECAY_C if carrier else V_DECAY_M
                release_field = V_RELEASE_C if carrier else V_RELEASE_M
                sustain_field = V_SUSTAIN_C if carrier else V_SUSTAIN_M
                mode_field = V_MODE_C if carrier else V_MODE_M
                env = self.v[off + env_field]
                stage = self.v[off + stage_field]
                if stage == 0:
                    rate = self.v[off + rate_field]
                    env = max(0, env - (rate * 4 + 1))
                    if env == 0:
                        stage = 1
                elif stage == 1:
                    rate = self.v[off + decay_field]
                    target = self.v[off + sustain_field]
                    env = min(target, env + rate + 1)
                    if env >= target:
                        stage = 2 if self.v[off + mode_field] else 3
                elif stage == 3:
                    rate = self.v[off + release_field]
                    env = min(1023, env + rate + 1)
                    if env >= 1023:
                        stage = 4
                self.v[off + env_field] = env
                self.v[off + stage_field] = stage
            if self.v[off + V_STAGE_M] == 4 and \
                    self.v[off + V_STAGE_C] == 4:
                self.v[off + V_ACTIVE] = 0

    def _operator(self, voice, phase, carrier):
        off = voice * VS
        env = self.v[off + (V_ENV_C if carrier else V_ENV_M)]
        level_register = self.v[off + (V_ATT_C if carrier else V_ATT_M)]
        att = env + ((level_register & 0x3F) << 4)
        if att >= 1023:
            return 0
        amp = (4096 * (1023 - att)) >> 10
        p = (phase >> 22) & 1023
        wave = self.v[off + (V_WAVE_C if carrier else V_WAVE_M)]
        if wave == 1:
            value = self.sin[p] if p < 512 else 0
        elif wave == 2:
            value = abs(self.sin[p])
        elif wave == 3:
            value = self.sin[p + 256] if p < 256 else 0
        else:
            value = self.sin[p]
        return (value * amp) >> 12

    def _voice_sample(self, voice):
        off = voice * VS
        phase_m = self.v[off + V_PHASE_M]
        base_phase_m = phase_m
        phase_c = self.v[off + V_PHASE_C]
        feedback = self.v[off + V_FEEDBACK]
        if feedback:
            phase_m = (phase_m + ((self.v[off + V_MOD1] * feedback) >> 4))
        mod = self._operator(voice, phase_m & 0xFFFFFFFF, False)
        self.v[off + V_MOD2] = self.v[off + V_MOD1]
        self.v[off + V_MOD1] = mod
        if self.v[off + V_CONNECTION]:
            value = mod + self._operator(voice, phase_c, True)
        else:
            value = self._operator(voice, (phase_c + (mod >> 1)) &
                                   0xFFFFFFFF, True)
        self.v[off + V_PHASE_M] = _u32(
            base_phase_m + self.v[off + V_INC_M])
        self.v[off + V_PHASE_C] = _u32(phase_c + self.v[off + V_INC_C])
        return value

    def _restart_effect(self, slot, voice):
        """Retrigger an effect without leaving its slot pointing at an old voice."""
        off = slot * ES
        record = self.e[off + E_RECORD]
        channel = self.e[off + E_CHANNEL]
        note = self.e[off + E_NOTE]
        velocity = self.effects[record + 3]
        program = self.effects[record + 1] - 1
        if 0 <= voice < VOICES and self.v[voice * VS + V_ACTIVE] and \
                self.v[voice * VS + V_EFFECT] == slot:
            started = self._note_on(channel, note, velocity, program, slot,
                                    voice=voice)
        else:
            started = self._note_on(channel, note, velocity, program, slot)
        self.e[off + E_VOICE] = started
        if started < 0:
            self.e[off + E_ACTIVE] = 0

    def _service(self):
        for voice in range(VOICES):
            off = voice * VS
            if not self.v[off + V_ACTIVE]:
                continue
            self.v[off + V_AGE] += 1
            self._update_pitch(voice)
        for slot in range(EFFECT_SLOTS):
            off = slot * ES
            if not self.e[off + E_ACTIVE]:
                continue
            self.e[off + E_AGE] += 1
            flags = self.e[off + E_FLAGS]
            if flags & 4:                     # held until explicitly stopped
                continue
            remaining = self.e[off + E_REMAINING] - 1
            self.e[off + E_REMAINING] = remaining
            if remaining > 0:
                continue
            voice = self.e[off + E_VOICE]
            if voice >= 0:
                self._note_off(self.e[off + E_CHANNEL],
                               self.e[off + E_NOTE])
            if flags & 2:                     # glide and retrigger
                note = self.e[off + E_NOTE]
                target = self.e[off + E_TARGET]
                if note != target:
                    note += 1 if note < target else -1
                    self.e[off + E_NOTE] = note
                else:
                    note = self.e[off + E_START]
                    self.e[off + E_NOTE] = note
                record = self.e[off + E_RECORD]
                self.e[off + E_REMAINING] = self.effects[record + 4] | \
                    (self.effects[record + 5] << 8)
            elif flags & 8:                   # repeat
                record = self.e[off + E_RECORD]
                self.e[off + E_REMAINING] = self.effects[record + 4] | \
                    (self.effects[record + 5] << 8)
            if flags & (2 | 8):
                self._restart_effect(slot, voice)
            elif flags & 1 and self.e[off + E_NUMBER] < 36:
                # chain to the next original record on this effect channel
                number = self.e[off + E_NUMBER] + 1
                self.e[off + E_ACTIVE] = 0
                if not self._start_effect_record(
                        slot, number, self.e[off + E_TAG],
                        self.e[off + E_PRIORITY],
                        self.c[(EFFECT_CHANNEL + slot) * CS +
                               C_VOLUME] - 128):
                    self.e[off + E_VOICE] = -1
            else:
                self.e[off + E_ACTIVE] = 0
                self.e[off + E_VOICE] = -1

    def _start_effect_record(self, slot, number, tag=-1, priority=0,
                             volume=127, note=None, target=None):
        if number < 1 or number > 36 or self.effects is None:
            return False
        record = (number - 1) * 8
        program = self.effects[record + 1] - 1
        if program < 0:
            return False
        volume = max(0, min(127, volume))
        if note is None:
            note = self.effects[record + 2]
        else:
            note = max(0, min(127, note))
        if target is None:
            target = self.effects[record + 6]
        else:
            target = max(0, min(127, target))
        first = MUSIC_VOICES if self.music_playing else 0
        voice = self._alloc_voice(first, VOICES)
        if voice < 0:
            return False
        old = self.e[slot * ES + E_VOICE]
        if old >= 0 and old != voice:
            self.v[old * VS + V_ACTIVE] = 0
        channel = EFFECT_CHANNEL + slot
        self._set_program(channel, program)
        self.c[channel * CS + C_VOLUME] = volume + 128
        self.c[channel * CS + C_PAN] = 64
        self.c[channel * CS + C_BEND] = 0
        self.e[slot * ES + E_ACTIVE] = 1
        self.e[slot * ES + E_NUMBER] = number
        self.e[slot * ES + E_RECORD] = record
        self.e[slot * ES + E_VOICE] = voice
        self.e[slot * ES + E_CHANNEL] = channel
        self.e[slot * ES + E_NOTE] = note
        self.e[slot * ES + E_TARGET] = target
        self.e[slot * ES + E_START] = note
        self.e[slot * ES + E_REMAINING] = self.effects[record + 4] | \
            (self.effects[record + 5] << 8)
        self.e[slot * ES + E_FLAGS] = self.effects[record]
        self.e[slot * ES + E_PRIORITY] = priority
        self.e[slot * ES + E_TAG] = tag
        self.e[slot * ES + E_AGE] = 0
        started = self._note_on(channel, self.e[slot * ES + E_NOTE],
                                self.effects[record + 3], program, slot,
                                voice=voice)
        if started < 0:
            self.e[slot * ES + E_ACTIVE] = 0
            self.e[slot * ES + E_VOICE] = -1
            self.v[voice * VS + V_ACTIVE] = 0
            return False
        self.e[slot * ES + E_VOICE] = started
        return True

    def play_effect(self, number, tag=-1, priority=0, volume=127,
                    note=None, target=None):
        """Start one of the 36 original FM effects (1..36).

        ``volume`` is the game's 0..127 effect volume (the channel register
        adds the driver's 128 bias).  ``note`` and ``target`` are optional
        record overrides used by the fly-by effect.
        """
        if number < 1 or number > 36 or self.effects is None:
            return False
        volume = max(0, min(127, volume))
        self._lock.acquire()
        try:
            # The original replaces the first effect with the same tag,
            # including the -1 cockpit tag.  Rapid-fire sound 8 uses two
            # alternating tags so adjacent shots can overlap.
            for slot in range(EFFECT_SLOTS):
                off = slot * ES
                if self.e[off + E_ACTIVE] and self.e[off + E_TAG] == tag:
                    voice = self.e[off + E_VOICE]
                    self.e[off + E_ACTIVE] = 0
                    self.e[off + E_VOICE] = -1
                    if voice >= 0:
                        self.v[voice * VS + V_ACTIVE] = 0
                    break
            slot = -1
            oldest = -1
            oldest_age = -1
            for i in range(EFFECT_SLOTS):
                off = i * ES
                if not self.e[off + E_ACTIVE]:
                    slot = i
                    break
                if self.e[off + E_PRIORITY] <= priority and \
                        self.e[off + E_AGE] > oldest_age:
                    oldest_age = self.e[off + E_AGE]
                    oldest = i
            if slot < 0:
                slot = oldest
            if slot < 0:
                return False
            return self._start_effect_record(slot, number, tag, priority,
                                             volume, note, target)
        finally:
            self._lock.release()

    def effect_active(self, tag):
        """Return whether an effect slot is currently playing ``tag``."""
        self._lock.acquire()
        try:
            for slot in range(EFFECT_SLOTS):
                off = slot * ES
                if self.e[off + E_ACTIVE] and self.e[off + E_TAG] == tag:
                    return True
            return False
        finally:
            self._lock.release()

    def stop_effect(self, tag):
        self._lock.acquire()
        try:
            for slot in range(EFFECT_SLOTS):
                off = slot * ES
                if self.e[off + E_ACTIVE] and self.e[off + E_TAG] == tag:
                    voice = self.e[off + E_VOICE]
                    if voice >= 0:
                        self._note_off(self.e[off + E_CHANNEL],
                                       self.e[off + E_NOTE])
                    self.e[off + E_ACTIVE] = 0
                    self.e[off + E_VOICE] = -1
        finally:
            self._lock.release()

    def set_volume(self, value):
        self.volume = max(0, min(200, int(value)))

    # ------------------------------------------------------- renderer
    def _sample_clock(self):
        if self.music_playing:
            self.tick_acc += self.tick_step
            if self.tick_acc >= 65536:
                self.tick_acc -= 65536
                self._process_tick()
        self.service_acc += 60
        if self.service_acc >= RATE:
            self.service_acc -= RATE
            self._service()
        self.env_acc += 1
        if self.env_acc >= 16:
            self.env_acc = 0
            self._update_envelopes()

    def render_into(self, out, count=BLOCK):
        """Render signed 16-bit mono samples into a preallocated array."""
        self._lock.acquire()
        try:
            if out is None or self.sin is None:
                return out
            for i in range(count):
                self._sample_clock()
                value = 0
                for voice in range(VOICES):
                    if self.v[voice * VS + V_ACTIVE]:
                        value += self._voice_sample(voice)
                value = value * self.volume // 100
                if value > 32767:
                    value = 32767
                elif value < -32768:
                    value = -32768
                out[i] = value
            return out
        finally:
            self._lock.release()

    def render(self, count=BLOCK):
        out = array('h', [0] * count)
        return self.render_into(out, count)


def audio_loop(player):
    """Entry point named for the PC thread shim and the device scheduler."""
    player._hardware_loop()
