"""Song sequencer for the AdLib driver in wcaudio.py: menus and scenes.

Port of the sequencer in wc1-re's originfx.cpp: standard MIDI events plus
Origin's 0xFE events (loops, exits, branches, marks). A song stays in
mus.wc and is read in small pieces - the title song alone has 22 KB,
which the Thumby does not have to spare next to the title's pictures.

The menus own a MusicPlayer; before a flight it is closed and wcmusic,
wcaudio and wcfm are popped (MainGame._unload_audio_modules).
"""

from array import array
from micropython import const

import wcdata as D
from wcaudio import Player, BLOCKS, percussion_note

MAX_TRACKS = const(32)
WINDOW = const(64)              # bytes of a track kept in memory
MAX_EVENTS = 4096               # in one tick; more is a loop without end


class MusicPlayer(Player):
    """A Player with the original's song sequencer."""

    def __init__(self, music=True, start_output=True):
        self.music_enabled = music
        self.file = None
        self.index = None
        self.song_number = -1
        self.song_count = 0
        self.tracks = 0
        self.division = 480
        self.song_finished = False
        self.loop = True
        self.leaving = False
        self.branch = 0
        self.marker = 0         # position zero until the first mark
        self.pending = 0        # ticks until the next event of any track
        super().__init__(start_output=False)
        if start_output and self.bank is not None:
            self._start_output()

    # ---------------------------------------------------------------- song
    def unload_song(self):
        self._lock.acquire()
        try:
            self._unload_song()
        finally:
            self._lock.release()

    unload_music = unload_song

    def _unload_song(self):
        self.music_playing = False
        self.song_finished = False
        self.song_number = -1
        self.tracks = 0
        f = self.file
        self.file = None
        if f is not None:
            f.close()
        self.window = self.view = None
        self.first = self.end = self.pos = self.wait = self.status = None
        self.base = None
        self._all_notes_off(-1)

    def play_music(self, number, loop=True):
        """Start song `number` of mus.wc. False if there is no such song."""
        self._lock.acquire()
        try:
            if not self.music_enabled or self.bank is None:
                return False
            if number == self.song_number and self.music_playing:
                return True
            self._unload_song()
            try:
                self._open_song(number)
            except (OSError, ValueError) as exc:
                print('WC audio: song %d:' % number, repr(exc))
                self._unload_song()
                return False
            self.song_number = number
            self.loop = loop
            self.leaving = False
            # branch belongs to the caller; a new song does not reset it
            self.marker = 0
            self.tick_due = 0           # the first tick is due at once
            self.music_playing = True
            return True
        finally:
            self._lock.release()

    def _open_song(self, number):
        """Find the song and its tracks; read the first delta times."""
        # its own handle: the song is read from a timer callback
        self.file = f = D.asset('mus.wc', own=True)
        head = f.read(6)
        if len(head) != 6 or head[:4] != b'WCM1':
            raise ValueError('bad mus.wc')
        self.song_count = count = head[4] | (head[5] << 8)
        if number < 0 or number >= count:
            raise ValueError('no such song')
        f.seek(8 + number * 4)
        at = int.from_bytes(f.read(4), 'little')
        f.seek(8 + (count + number) * 4)
        last = at + int.from_bytes(f.read(4), 'little')
        f.seek(at)
        head = f.read(14)
        if len(head) != 14 or head[:4] != b'MThd':
            raise ValueError('not MIDI')
        n = (head[10] << 8) | head[11]
        self.division = (head[12] << 8) | head[13]
        if not 0 < n <= MAX_TRACKS or not 0 < self.division < 32768:
            raise ValueError('bad MIDI header')
        self.first = array('i')
        self.end = array('i')
        at += 8 + int.from_bytes(head[4:8], 'big')
        while len(self.first) < n:
            f.seek(at)
            head = f.read(8)
            size = int.from_bytes(head[4:8], 'big')
            if len(head) != 8 or at + 8 + size > last:
                raise ValueError('short song')
            at += 8
            if head[:4] == b'MTrk':
                self.first.append(at)
                self.end.append(at + size)
            at += size
        self.pos = array('i', self.first)
        self.wait = array('i', self.first)      # ticks; -1 = track done
        self.base = array('i', [-WINDOW] * n)   # file offset of its window
        self.window = bytearray(n * WINDOW)
        self.view = memoryview(self.window)
        self.status = bytearray(n)
        self.tracks = n
        self._rewind()

    def _rewind(self):
        self._tempo(500000)
        self.pending = 0
        for t in range(self.tracks):
            self.pos[t] = self.first[t]
            self.status[t] = 0
            self.wait[t] = 0
            self._read_wait(t)

    def _tempo(self, tempo):
        # 65536ths of a tick per block
        self.tick_step = max(1, (self.division * 1000000 << 20) //
                             (tempo * BLOCKS))

    # --------------------------------------------------------------- bytes
    def _byte(self, t):
        """The next byte of track t. Past its end the track is done."""
        pos = self.pos[t]
        if pos >= self.end[t]:
            self.wait[t] = -1
            return 0
        i = pos - self.base[t]
        if i < 0 or i >= WINDOW:
            self.file.seek(pos)
            self.file.readinto(self.view[t * WINDOW:(t + 1) * WINDOW])
            self.base[t] = pos
            i = 0
        self.pos[t] = pos + 1
        return self.window[t * WINDOW + i]

    def _number(self, t):
        """A MIDI variable-length number."""
        value = 0
        for _ in range(4):
            b = self._byte(t)
            value = (value << 7) | (b & 127)
            if b < 128:
                break
        return value

    def _read_wait(self, t):
        value = self._number(t)
        if self.wait[t] >= 0:
            self.wait[t] = value

    # ----------------------------------------------------------- sequencer
    def _tick(self):
        """Play what is due now (OriginFxPlayDueEvents). Returns the time
        to the next event, in 65536ths of a tick."""
        wait = self.wait
        n = self.tracks
        if self.pending:
            for t in range(n):
                if wait[t] > 0:
                    wait[t] -= self.pending
        events = 0
        t = 0
        # Always the first due track: an event may make an earlier track
        # wait, never make one due, so going up and staying on a track
        # until it waits gives the original's order.
        while t < n:
            if wait[t]:
                t += 1
                continue
            events += 1
            if events > MAX_EVENTS:
                self._finish()
                self.loop = False
            else:
                self._event(t)
            if self.song_finished:
                break
        soonest = 0
        if not self.song_finished:
            for t in range(n):
                if wait[t] > 0 and (not soonest or wait[t] < soonest):
                    soonest = wait[t]
            if not soonest:
                self._finish()              # the last track has ended
        if self.song_finished:
            self.music_playing = False
            if self.loop and not self.leaving:
                self.song_finished = False
                self.music_playing = True
                self._rewind()
            return 65536
        if soonest > 4096:                  # keep the arithmetic small
            soonest = 4096
        self.pending = soonest
        return soonest << 16

    def _finish(self):
        """OriginFxFinishSong."""
        self._all_notes_off(-1)
        self.song_finished = True

    def _event(self, t):
        """OriginFxPlayTrackEvent: one event and the delta time after it."""
        status = self._byte(t)
        if self.wait[t] < 0:
            return
        if status == 0xFF:
            kind = self._byte(t)
            size = self._number(t)
            after = self.pos[t] + size
            if kind == 0x2F:
                self.wait[t] = -1
                return
            if kind == 0x51 and size == 3:
                tempo = (self._byte(t) << 16) | (self._byte(t) << 8)
                tempo |= self._byte(t)
                if tempo:
                    self._tempo(tempo)
            self.pos[t] = after
        elif status == 0xFE:
            if not self._origin_event(t):
                return
        elif status >= 0xF0:
            size = self._number(t)
            self.pos[t] += size
        else:
            if status >= 0x80:
                self.status[t] = status
                a = self._byte(t)
            else:
                a = status                  # running status
                status = self.status[t]
                if not status:
                    self.wait[t] = -1
                    return
            command = status >> 4
            b = 0 if command == 12 or command == 13 else self._byte(t)
            if self.wait[t] < 0:
                return
            self._channel_event(command, status & 15, a, b)
        self._read_wait(t)

    def _channel_event(self, command, channel, a, b):
        """OriginFxDispatchChannelEvent."""
        if command == 8 or command == 9:
            if channel == 9:
                mapped = percussion_note(a)
                if mapped is None:
                    return
                channel, a = mapped
            if command == 9 and b:
                self._note_on(channel, a, b)
            else:
                self._note_off(channel, a)
        elif command == 11:
            self._control_change(channel, a, b)
        elif command == 12:
            self._set_program(channel, a)
        elif command == 14:
            self._bend(channel, (a | (b << 7)) - 8192)

    def _origin_event(self, t):
        """0 loop, 1 end if leaving, 2 jump if leaving, 3 mark, 4/5 branch.
        False when the song or the track has ended here."""
        kind = self._byte(t)
        size = self._byte(t)
        data = self.pos[t]
        a = self._byte(t) if size else 0
        b = self._byte(t) if size > 1 else 0
        c = self._byte(t) if size > 2 else -1
        jump = False
        if kind == 0:
            jump = not self.leaving
        elif kind == 1:
            if self.leaving:
                self._finish()
                return False
        elif kind == 2:
            jump = self.leaving
        elif kind == 3:
            if size:
                self.marker = a
        elif kind == 4:
            jump = c >= 0 and c != self.branch
        elif kind == 5:
            jump = c == self.branch
        self.pos[t] = data + size
        if jump and size > 1:
            back = a | (b << 8)
            if back >= 32768:
                back -= 65536
            self._control_change(self.status[t] & 15, 123, 0)
            data -= back
            if data < self.first[t] or data >= self.end[t]:
                self.wait[t] = -1
                return False
            self.pos[t] = data
        return True

    # ------------------------------------------------------- for the scenes
    def set_leaving(self, value=True):
        """The song takes its exits from now on and ends there."""
        self.leaving = bool(value)

    def set_branch(self, value):
        self.branch = value

    def sequence_position(self):
        """The song's last mark, or -1 when no song is loaded. A finished
        song keeps its position."""
        return self.marker if self.tracks else -1

    def music_finished(self):
        """Whether the song has ended; None when no song is loaded (the
        funeral waits for this, the original's GetMusicMode)."""
        if not self.tracks:
            return None
        return self.song_finished or not self.music_playing
