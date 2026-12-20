"""Conversion helpers for Wing Commander 1's Origin FX audio data.

The DOS game uses MIDI plus an AdLib timbre bank, not sampled sound
effects.  These helpers only pack those structures for the device; they do
not contain or export a copy of the original game.

``mus.wc`` is an index followed by the original MIDI songs.  The index has
absolute offsets and sizes, so a device can read one song without reading
(or allocating) the complete archive::

    4s  'WCM1'
    u16 song count
    u16 reserved (zero)
    u32 offset[count]       absolute file offsets
    u32 size[count]
    ... original MThd/MTrk data ...

``tim.wc`` is ``WCT1`` followed by the AdLib bank from WINGLDR.TIM section
1.  ``sfx.wc`` is ``WCS1`` followed by 36 eight-byte effect records.  The
record layout is flags, timbre+1, note, velocity, duration (u16, 1/60 s),
target note, unused; a zero timbre+1 means no initial note.
"""

import struct


# Original FX sound table from docs/09-sound-effects.md.  Flags are
# chain=1, glide=2, held=4 and repeat=8.  Note/target are 64 unless the
# original call site states otherwise.
# number: flags, timbre, duration in 1/60 s, note, target
EFFECT_TABLE = (
    (0, 0, 60, 64, 64),       # 1 missile launch
    (2, 1, 1, 0, 127),        # 2 ship fly-by
    (0, 38, 60, 64, 64),      # 3 damaged engine
    (0, 3, 60, 64, 64),       # 4 explosion
    (0, 6, 6, 64, 64),        # 5 mass driver / turret
    (0, 7, 30, 64, 64),       # 6 asteroid
    (0, 8, 10, 64, 64),       # 7 target-lock malfunction
    (0, 9, 60, 64, 64),       # 8 laser / neutron gun
    (0, 10, 6, 64, 64),       # 9 shield hit
    (0, 11, 10, 64, 64),      # 10 armour hit
    (4, 12, 60, 64, 64),      # 11 launch tube
    (4, 13, 60, 64, 64),      # 12 afterburner
    (0, 14, 6, 64, 64),       # 13 tumbling debris
    (8, 18, 60, 64, 64),      # 14 hangar run
    (4, 19, 60, 64, 64),      # 15 flight deck
    (0, 20, 60, 64, 64),      # 16 flight deck
    (4, 21, 60, 64, 64),      # 17 flight deck
    (2, 22, 6, 84, 57),       # 18 launch
    (0, 23, 60, 64, 64),      # 19 launch
    (2, 40, 2, 24, 127),      # 20 canopy start
    (0, 41, 40, 64, 64),      # 21 missile lock
    (0, 42, 40, 64, 64),      # 22 lock acquired
    (0, 44, 5, 64, 64),       # 23 display static / rhythm timbre
    (0, 45, 5, 64, 64),       # 24 target locked
    (0, 46, 5, 64, 64),       # 25 menu click
    (0, 47, 40, 64, 64),      # 26 unused by the DOS core
    (0, 63, 40, 64, 64),      # 27 cockpit explosion
    (0, 124, 40, 64, 64),     # 28 collision
    (0, 61, 40, 64, 64),      # 29 funeral
    (0, 62, 40, 64, 64),      # 30 funeral rifle volley
    (0, 105, 60, 64, 64),     # 31 malfunction / funeral
    (8, 106, 40, 64, 64),     # 32 shields-low alarm
    (0, 108, 60, 64, 64),     # 33 ejection
    (0, 109, 80, 64, 64),     # 34 ejection
    (0, 110, 40, 64, 64),     # 35 barracks
    (0, 111, 60, 64, 64),     # 36 funeral
)


def effect_records():
    """Return the original eight-byte records, with timbre numbers +1."""
    out = bytearray()
    for flags, program, ticks, note, target in EFFECT_TABLE:
        out.extend((flags, program + 1, note, 64,
                    ticks & 0xFF, ticks >> 8, target, 0))
    return bytes(out)


def pack_music(sections):
    """Pack MIDI packet sections into the indexed ``mus.wc`` format."""
    songs = []
    for section in sections:
        if len(section) < 14 or section[:4] != b'MThd':
            raise ValueError('MUSIC.MID contains a non-MIDI section')
        songs.append(bytes(section))
    if not songs:
        raise ValueError('MUSIC.MID contains no songs')
    count = len(songs)
    header_size = 8 + count * 8
    offset = header_size
    offsets = []
    for song in songs:
        offsets.append(offset)
        offset += len(song)
    out = bytearray(struct.pack('<4sHH', b'WCM1', count, 0))
    out.extend(struct.pack('<%dI' % count, *offsets))
    out.extend(struct.pack('<%dI' % count, *(len(s) for s in songs)))
    for song in songs:
        out.extend(song)
    return bytes(out)


def pack_timbres(bank):
    """Validate and pack the AdLib bank from WINGLDR.TIM section 1."""
    if not bank:
        raise ValueError('WINGLDR.TIM has no AdLib bank')
    count = bank[0]
    size = 1 + count * 48
    if len(bank) < size:
        raise ValueError('truncated AdLib timbre bank')
    return b'WCT1' + bytes(bank[:size])


def pack_effects():
    return b'WCS1' + effect_records()
