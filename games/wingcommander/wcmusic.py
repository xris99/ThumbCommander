"""Menu music sequencer for the shared AdLib renderer in wcaudio.

This module is intentionally separate from the flight effects core.  A menu
owns a MusicPlayer; before flight it is closed and both wcmusic and
wcaudio can be popped.  Flight imports only the smaller wcaudio core.
"""

from array import array
from struct import unpack_from
import os

from wcaudio import (Player, RATE, MUSIC_VOICES, MUSIC_CHANNELS, VS,
                     V_ACTIVE, V_KEY, V_STAGE_M, V_STAGE_C, V_PITCH_STAGE,
                     percussion_note)

EV_META = 256
EV_FE = 257
EV_SYSEX = 258
MAX_TRACKS = 19


def _s16(value):
    return value - 65536 if value >= 32768 else value


class MusicPlayer(Player):
    """A Player with the original MIDI/FE song sequencer."""

    def __init__(self, music=True, start_output=True, root='assets/'):
        # The base constructor loads only timbres and effects.  The song
        # index is small, but the selected MIDI buffer is phase-owned here.
        # Do not start the output thread until every sequencer field exists.
        super().__init__(start_output=False, root=root)
        self.music_enabled = music
        self.song = None
        self.song_number = -1
        self.song_count = 0
        self.song_offsets = array('i')
        self.song_sizes = array('i')
        self.track_count = 0
        self.track_off = array('i')
        self.track_len = array('i')
        self.track_pos = array('i')
        self.track_wait = array('i')
        self.track_delta = array('i')
        self.track_status = array('i')
        self.track_active = array('i')
        self.division = 480
        self.tempo = 500000
        self.tick_step = 1
        self.tick_acc = 0
        self.service_acc = 0
        self.env_acc = 0
        self.music_playing = False
        self.song_finished = False
        self.loop = True
        self.leaving = False
        self.branch = 0
        self.marker = -1
        self.ev_kind = 0
        self.ev_a = 0
        self.ev_b = 0
        self.ev_data_pos = 0
        self.ev_data_len = 0
        self.ev_at = 0
        self.ev_end = 0
        self._varlen_value = 0
        self._varlen_pos = 0
        if music and self.bank is not None:
            try:
                self._read_music_index()
            except (OSError, ValueError, IndexError, MemoryError):
                self.song_count = 0
        if start_output:
            self._start_output()

    def close(self):
        super().close()
        self.song_offsets = None
        self.song_sizes = None

    def _read_music_index(self):
        with open(os.path.join(self.root, 'mus.wc'), 'rb') as f:
            head = f.read(8)
            if len(head) != 8 or head[:4] != b'WCM1':
                raise ValueError('bad mus.wc')
            self.song_count = head[4] | (head[5] << 8)
            if self.song_count <= 0 or self.song_count > 256:
                raise ValueError('bad song count')
            raw = f.read(self.song_count * 8)
            if len(raw) != self.song_count * 8:
                raise ValueError('short mus.wc index')
            for i in range(self.song_count):
                self.song_offsets.append(unpack_from('<I', raw, i * 4)[0])
                self.song_sizes.append(unpack_from(
                    '<I', raw, self.song_count * 4 + i * 4)[0])

    def _unload_song(self):
        self.song = None
        self.song_number = -1
        self.track_count = 0
        self.track_off = array('i')
        self.track_len = array('i')
        self.track_pos = array('i')
        self.track_wait = array('i')
        self.track_delta = array('i')
        self.track_status = array('i')
        self.track_active = array('i')
        self.music_playing = False
        self.song_finished = False
        for i in range(MUSIC_VOICES):
            off = i * VS
            if self.v[off + V_ACTIVE]:
                self.v[off + V_KEY] = 0
                self.v[off + V_STAGE_M] = 3
                self.v[off + V_STAGE_C] = 3
                self.v[off + V_PITCH_STAGE] = 0

    def unload_song(self):
        self._lock.acquire()
        try:
            self._unload_song()
        finally:
            self._lock.release()

    unload_music = unload_song

    def play_music(self, number, loop=True):
        self._lock.acquire()
        try:
            if not self.music_enabled or self.bank is None:
                return False
            if number == self.song_number and self.music_playing:
                return True
            self._unload_song()
            if number < 0 or number >= self.song_count:
                return False
            size = self.song_sizes[number]
            if size <= 0 or size > 1024 * 1024:
                return False
            with open(os.path.join(self.root, 'mus.wc'), 'rb') as f:
                f.seek(self.song_offsets[number])
                data = bytearray(size)
                if f.readinto(data) != size:
                    return False
            self.song = data
            if not self._parse_song():
                self.song = None
                return False
            self.song_number = number
            self.loop = loop
            self.music_playing = True
            self.song_finished = False
            return True
        except (OSError, ValueError, IndexError, MemoryError):
            self.song = None
            self.music_playing = False
            return False
        finally:
            self._lock.release()

    def _parse_song(self):
        song = self.song
        if song is None or len(song) < 14 or song[:4] != b'MThd':
            return False
        hlen = unpack_from('>I', song, 4)[0]
        ntrk = unpack_from('>H', song, 10)[0]
        division = unpack_from('>H', song, 12)[0]
        if ntrk <= 0 or ntrk > MAX_TRACKS or division == 0:
            return False
        pos = 8 + hlen
        self.track_count = ntrk
        self.division = division
        for i in range(ntrk):
            if pos + 8 > len(song) or song[pos:pos + 4] != b'MTrk':
                return False
            size = unpack_from('>I', song, pos + 4)[0]
            pos += 8
            if pos + size > len(song):
                return False
            self.track_off.append(pos)
            self.track_len.append(size)
            self.track_pos.append(pos)
            self.track_wait.append(0)
            self.track_delta.append(0)
            self.track_status.append(0)
            self.track_active.append(1)
            pos += size
        self.tick_acc = 0
        self.service_acc = 0
        self.env_acc = 0
        self.tempo = 500000
        self._set_tempo(500000)
        self.leaving = False
        # branch is a playback selector owned by the caller; do not reset
        # it while loading a new arrangement of the same song.
        self.marker = -1
        return True

    def _restart_song(self):
        for i in range(self.track_count):
            self.track_pos[i] = self.track_off[i]
            self.track_wait[i] = 0
            self.track_delta[i] = 0
            self.track_status[i] = 0
            self.track_active[i] = 1
        self.tick_acc = 0
        self.song_finished = False
        self.music_playing = True

    def set_leaving(self, value=True):
        self.leaving = bool(value)

    def set_branch(self, value):
        self.branch = value

    def _read_varlen(self, pos):
        value = 0
        while pos < len(self.song):
            b = self.song[pos]
            pos += 1
            value = (value << 7) | (b & 0x7F)
            if not b & 0x80:
                self._varlen_value = value
                self._varlen_pos = pos
                return
            if value > 0x0FFFFFFF:
                break
        self._varlen_value = 0
        self._varlen_pos = len(self.song)

    def _read_event(self, track):
        song = self.song
        pos = self.track_pos[track]
        end = self.track_off[track] + self.track_len[track]
        if pos >= end:
            self.track_active[track] = 0
            return
        self.ev_at = pos
        b = song[pos]
        if b == 0xFF:
            kind = song[pos + 1]
            self._read_varlen(pos + 2)
            length = self._varlen_value
            data_pos = self._varlen_pos
            self.ev_kind = EV_META
            self.ev_a = kind
            self.ev_b = length
            self.ev_data_pos = data_pos
            self.ev_data_len = length
            self.ev_end = min(end, data_pos + length)
            self.track_pos[track] = self.ev_end
            return
        if b == 0xFE:
            kind = song[pos + 1]
            length = song[pos + 2]
            data_pos = pos + 3
            self.ev_kind = EV_FE
            self.ev_a = kind
            self.ev_b = length
            self.ev_data_pos = data_pos
            self.ev_data_len = length
            self.ev_end = min(end, data_pos + length)
            self.track_pos[track] = self.ev_end
            return
        if b in (0xF0, 0xF7):
            self._read_varlen(pos + 1)
            length = self._varlen_value
            data_pos = self._varlen_pos
            self.ev_kind = EV_SYSEX
            self.ev_a = b
            self.ev_b = length
            self.ev_data_pos = data_pos
            self.ev_data_len = length
            self.ev_end = min(end, data_pos + length)
            self.track_pos[track] = self.ev_end
            return
        status = b
        if b & 0x80:
            pos += 1
            self.track_status[track] = b
        else:
            status = self.track_status[track]
            if status < 0x80:
                self.track_active[track] = 0
                return
        self.ev_kind = status
        self.ev_a = song[pos] if pos < end else 0
        self.ev_b = song[pos + 1] if pos + 1 < end else 0
        self.ev_data_pos = pos
        self.ev_data_len = 1 if (status & 0xE0) == 0xC0 else 2
        self.ev_end = min(end, pos + self.ev_data_len)
        self.track_pos[track] = self.ev_end

    def _set_tempo(self, tempo):
        if tempo <= 0:
            tempo = 500000
        self.tempo = tempo
        self.tick_step = ((self.division * 1000000) << 16) // max(
            1, tempo * RATE)

    def _jump(self, track):
        if self.ev_data_len < 2:
            return False
        p = self.ev_data_pos
        off = _s16(self.song[p] | (self.song[p + 1] << 8))
        target = self.ev_data_pos - off
        status = self.track_status[track]
        if status >= 0x80:
            self._control_change(status & 15, 123, 0)
        base = self.track_off[track]
        end = base + self.track_len[track]
        if target < base or target >= end:
            return False
        self.track_pos[track] = target
        self.track_wait[track] = 0
        self.track_delta[track] = 0
        return True

    def _handle_event(self, track):
        kind = self.ev_kind
        channel = kind & 15 if 0x80 <= kind <= 0xEF else -1
        command = kind & 0xF0 if 0x80 <= kind <= 0xEF else kind
        note = self.ev_a
        if command in (0x80, 0x90) and channel == 9:
            mapped = percussion_note(note)
            if mapped is None:
                return False
            channel, note = mapped
        if command == 0x80 or (command == 0x90 and self.ev_b == 0):
            self._note_off(channel, note)
        elif command == 0x90:
            self._note_on(channel, note, self.ev_b)
        elif command == 0xB0:
            self._control_change(channel, self.ev_a, self.ev_b)
        elif command == 0xC0:
            self._set_program(channel, self.ev_a)
        elif command == 0xE0:
            value = self.ev_a | (self.ev_b << 7)
            self.c[channel * 6 + 3] = value - 8192
            self._update_channel_voices(channel, update_frequency=True)
        elif kind == EV_META:
            if self.ev_a == 0x51 and self.ev_data_len >= 3:
                p = self.ev_data_pos
                self._set_tempo((self.song[p] << 16) |
                                (self.song[p + 1] << 8) | self.song[p + 2])
            elif self.ev_a == 0x2F:
                self.track_active[track] = 0
        elif kind == EV_FE:
            typ = self.ev_a
            if typ == 0:
                if not self.leaving and self._jump(track):
                    return True
            elif typ == 1:
                if self.leaving:
                    self._all_notes_off(-1)
                    for i in range(self.track_count):
                        self.track_active[i] = 0
                    self.loop = False
                    self.song_finished = True
                    self.music_playing = False
            elif typ == 2:
                if self.leaving and self._jump(track):
                    return True
            elif typ == 3:
                if self.ev_data_len:
                    self.marker = self.song[self.ev_data_pos]
            elif typ == 4 or typ == 5:
                if self.ev_data_len >= 3 and self.branch >= 0:
                    wanted = self.song[self.ev_data_pos + 2]
                    if (typ == 4 and wanted != self.branch) or \
                            (typ == 5 and wanted == self.branch):
                        if self._jump(track):
                            return True
        return False

    def _process_tick(self):
        any_active = False
        for track in range(self.track_count):
            if not self.track_active[track]:
                continue
            any_active = True
            if not self.track_delta[track]:
                self._read_varlen(self.track_pos[track])
                delta = self._varlen_value
                self.track_pos[track] = self._varlen_pos
                self.track_delta[track] = 1
                if delta:
                    self.track_wait[track] = delta - 1
                    continue
            elif self.track_wait[track] > 0:
                self.track_wait[track] -= 1
                continue
            guard = 0
            while self.track_active[track] and guard < 64:
                guard += 1
                self._read_event(track)
                if not self.track_active[track]:
                    break
                jumped = self._handle_event(track)
                self.track_delta[track] = 0
                self.track_wait[track] = 0
                if jumped:
                    break
                self._read_varlen(self.track_pos[track])
                delta = self._varlen_value
                self.track_pos[track] = self._varlen_pos
                self.track_delta[track] = 1
                if delta:
                    self.track_wait[track] = delta - 1
                    break
        if not any_active and self.music_playing:
            self.song_finished = True
            self.music_playing = False
            if self.loop:
                self._restart_song()
