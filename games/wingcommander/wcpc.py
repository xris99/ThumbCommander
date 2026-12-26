"""PC sound output for wcaudio.Player: pygame, fed by a thread.

Moved out of wcaudio.py so that the Thumby does not load it. The device
half is wcout.py; both offer the same three methods.
"""

from array import array
from struct import pack
import time

import wcfm

RATE = 15625
# CPython's pygame stream needs larger chunks than the device's ring.
PC_BLOCK = 512
PC_CHANNEL = 1                 # channel 0 belongs to legacy engine audio
QUEUE = 1024                   # words, a power of two
RING = 64                      # samples, a power of two


class Output:
    def _init_output(self):
        self._thread = None
        self._held = False
        self._channel = None
        self._last_sound = None
        # PC mixer calls and shutdown are serialized separately from the
        # renderer lock.
        self._output_lock = None
        self._pygame = None
        self._pc_audio = None
        self.pcm = array('h', [0] * PC_BLOCK)
        self.x = array('i', [0] * wcfm.STATE_WORDS)
        self.q = array('i', [0] * QUEUE)
        self._out = array('h', [0] * RING)
        self._tab, self._rates = wcfm.tables()
        self._taken = 0
        # as loud as the original's songs were recorded, times two; no
        # high pass, unlike on the Thumby
        wcfm.reset(self.x, QUEUE, RING, 256, 0, 0)

    def _show_volume(self):
        self.x[173] = self.volume * 128 // 100

    def _make_room(self):
        raise RuntimeError('FM queue is full')

    def render_into(self, out, count):
        """Render signed 16-bit mono samples into a preallocated array."""
        self._lock.acquire()
        try:
            x = self.x
            if out is None or self.bank is None:
                return out
            for i in range(count):
                while x[166] == self._taken:
                    # Before a block begins, have its events in the queue.
                    if not x[160] and not x[161]:
                        self._advance(1)
                    wcfm.work(x, self.q, self._out, self._tab, self._rates)
                out[i] = self._out[self._taken & (RING - 1)]
                self._taken += 1
            return out
        finally:
            self._lock.release()

    def begin(self):
        """Start the sound that _start_output(hold=True) has prepared."""
        if self._held:
            self._held = False
            self._thread.start()

    def _start_output(self, hold=False):
        # A previous output thread may have failed; a retry starts with a
        # clean error state so callers never mistake the old failure for a
        # successfully restarted stream.
        self._output_error = None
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
            self._held = hold
            if not hold:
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

    def _close_output(self):
        thread = self._thread
        if thread is not None and hasattr(thread, 'join'):
            import threading
            if thread is threading.current_thread():
                # Phase cleanup runs on the game thread.  If a caller does
                # close from the output thread itself, do not free buffers out
                # from under that thread; it will exit on the stopping flag.
                self._output = False
                return False
            # Let the output thread observe _stopping and exit before making
            # the final native channel call.  Holding _output_lock while joining
            # could deadlock if it is waiting for that lock.
            if thread.is_alive():
                thread.join()
            self._thread = None
        lock = self._output_lock
        if lock is not None:
            # No output-thread mixer call remains after the join.  Stop the
            # current and queued blocks once, under the mixer shutdown lock.
            with lock:
                self._stop_pc_channel()
        self._channel = None
        self._last_sound = None
        self._output_lock = None
        self._pygame = None
        if self._pc_audio is not None:
            self._pc_audio.unregister_fm_player(self)
            self._pc_audio = None
        self.pcm = None
        self._output = False
        return True
