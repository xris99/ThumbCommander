# 10. A music interpreter for the ThumbyColor

The player for the original's songs and effects: what is built (10.0), how
the chip works that it imitates (10.1), what became of the first design
(10.2), what was checked and what not (10.3). Facts about the original
come from chapters 8 and 9.

## 10.0 What is built

| Module | Runs on | Job |
|--------|---------|-----|
| `wcaudio.py` | both | the driver: channels, voice choice, pitch, levels, 60 Hz service; writes settings, key on / off and waits into a queue |
| `wcmusic.py` | both | the sequencer; reads the song from `mus.wc` in 64-byte pieces per track instead of holding it (the title song has 22 KB) |
| `wcsfx.py` | both | the 36 effects; in a flight with music it builds on `wcmusic.py`, so that one player does both |
| `wctune.py` | both | which song the flight plays (8.7) |
| `wcfm.py` | both | in viper: the chip, `work()`, which reads the queue and makes the samples, 16 at a time; and the busiest parts of the driver, `pitch()` and `due()` |
| `wcout.py` | device | the output: starts core 1's program, PWM on pin 23, the timer |
| `wcpc.py` | PC | the output: pygame; never deployed |

**Core 0 runs the driver, core 1 makes the sound.** A 60 Hz timer on
core 0 calls `wcout._pump`, which writes the next events into a queue of
256 words, 130 ms ahead (40 ms for effects, 65 ms for effects with
music). Core 1 runs `wcfm.work`: it
sets the PWM to the next sample every 64 us and in between does one step,
which reads the queue, adds one voice to the block of 16 samples, or hands
the block out. If the queue runs empty, because core 0 is busy, the notes
are held and the song waits.

The first version calculated the samples on core 0 and took 27% of it
(measured). The second did it on core 1, but that loop called
MicroPython's own functions for the time and the PWM. Those run from
flash, through a cache that both cores share, all the time and also when
nothing played. That is the likely reason, together with the file accesses
of 6.4, why the flight fell from 24 to 10 pictures a second (device log
2026-12-26; the clock also went from 300 to 250 MHz). `work` now reads
the timer and writes the PWM register itself and uses nothing from flash.
`tool/speed_check.py` measures how much core 1 costs core 0.

Core 1 allocates nothing: a collection on core 0 cannot see references
that only core 1's registers hold. Its program is started once and never
ends. MicroPython pauses core 1 for every flash write through the stack
of the thread that ran there last, and after the end of that thread the
stack is free memory.

**What else core 1 could do.** Not Python: MicroPython has no lock that
would let both cores use the heap. Pixel loops would be possible, between
two samples, but since they are in assembler (`wcasm.py`) they are a small
part of a picture; the rest is Python.

**Picture and sound together.** Loading takes the Thumby much longer than
a PC. `MainGame._play_music(..., hold=True)` only prepares a song, and the
scene calls `audio.begin()` with its first picture.

**Loudness.** The songs are quiet and the speaker plays nothing below
some 250 Hz. On the device a high pass removes that part, and a limiter
raises the rest up to eight times, to just below full scale. The PC plays
the songs without the high pass and without raising them.

What was wrong before, and must stay right:

- every sound module has to be in `tool/deploy.py`; a missing one only
  showed as silence, because the import error was swallowed. Failures
  now print a `WC audio:` line;
- MicroPython's `os` has no `path`;
- the modulator's output is a phase offset in 1/1024 turns: +-4,084
  steps, four full turns, at full level. Added to a phase of 28 or 32
  bits without scaling it does nothing, and the songs become plain sine
  tones;
- levels and envelopes are attenuations in dB, not linear factors;
- a timer must not call a player's own method. MicroPython's queue of
  pending callbacks keeps its last entries after they have run, and such
  an entry kept the player, its class and 9 KB of code in memory after
  every scene. The timer calls a function of `wcout`, which stays anyway.

**Accuracy.** Compared with wc1-re's `originfx.cpp` and ymfm on songs
19, 23, 25, 27, 32 and 35: the level is within 0.3 dB in the median, the
bands up to 4 kHz are within 1 dB, song 19 ends at the same time. Above
4 kHz there are 3 to 5 dB too much, from aliasing at 15,625 Hz.
Envelopes step every 16 samples; the percussion mode of the chip is not
emulated (one timbre uses it).

**The driver in flight.** Counted in bytecodes, on the PC: the flight itself
needs some 500,000 a second. The driver in Python needed 70,000 for
effects alone and up to 265,000 with a song, two thirds of it in the 60 Hz
service, because nearly every voice has a vibrato. That is `wcfm.pitch`
now, and `wcfm.due` looks for the next event of the tracks: 25,000 for
effects, 50,000 to 105,000 with a song. All 41 songs and 36 effects give
the same samples as before.

**Cost.** The longest step of `work` is about 35 us at 250 MHz, estimated
from the measured load of the first version; a block needs at most eleven
steps in the time of sixteen samples. When a player closes, the device
prints `WC audio: N s, late M ms, core 1 late K`: how long it played, how
much time the driver did not keep up with, and how many samples core 1 had
not ready. `tool/sound_check.py` prints the same without the game.

## 10.1 The chip

Model: Yamaha OPL2 two-operator FM, because the timbres are OPL2
register values (8.2). The reference implementation is in wc1-re:
`third_party/ymfm/ymfm_fm.ipp` and `ymfm_opl.cpp` (BSD-3-Clause).
The functions to read: `fm_operator::compute_volume`,
`fm_channel::output_2op`, `fm_operator::clock_envelope`,
`attenuation_increment`, `abs_sin_attenuation`,
`attenuation_to_volume`, and the OPL `cache_operator_data`.

**One voice, one sample** (from `output_2op`, all integers):

```
fb       = feedback amount 0-7 (register 0xC0 bits 1-3)
mod_in   = (m_prev1 + m_prev2) >> (10 - fb)      if fb else 0
m        = operator(phase_m + mod_in)            13-bit signed
m_prev2, m_prev1 = m_prev1, m
if connection == 0 (FM; every music timbre):
    out = operator(phase_c + (m >> 1))
else (additive; one effect timbre):
    out = m + operator(phase_c)
phase_m += inc_m;  phase_c += inc_c
```

**One operator** (`compute_volume`): the phase's top 10 bits index a
1024-step waveform table that stores *attenuation* in 4.8 fixed point
with the sign in bit 15; add the envelope's attenuation (10 bits,
4.6 fixed point, shifted left 2); convert to linear through an
exponent table:

```
la   = WAVE[w][phase10]                  w = register 0xE0 & 3
att  = (la & 0x7FFF) + (env << 2)
out  = EXP[att & 0xFF] >> (att >> 8)     13 bits; 0 once att is large
out  = -out if la & 0x8000
```

Both tables can be generated; they match the chip (checked against
the first entries of ymfm's tables):

```
LOGSIN[i] = round(-log2(sin((i + 0.5) * pi / 512)) * 256)      i = 0..255   (0x859, 0x6C3, ...)
EXP[i]    = (round((2 ** ((255 - i) / 256) - 1) * 1024) | 0x400) << 2       (0x3FA -> ...)
```

`LOGSIN` is a quarter wave; the four OPL2 waveforms are sine,
half-sine (negative half silent), absolute sine, and quarter-sine
pulses. The timbres use all four [data].

**Frequency.** The driver produces `fnum` and `block` (8.3). The
operator's frequency is `fnum * 2^(block - 20) * 49716 Hz * MULT`,
with MULT from register 0x20's low 4 bits through the table
`0.5 1 2 3 4 5 6 7 8 9 10 10 12 12 15 15`. For a 32-bit phase at
output rate R: `inc = fnum * MULT2 * 2^(block + 11) * 49716 / R`
(MULT2 = twice MULT). Precompute `49716 / R` as a fixed-point
constant; compute `inc` in the driver at note-on and on pitch
changes, not per sample. Mind the width: for high blocks with large
multipliers the product no longer fits 32 bits. Those partials lie
above half the sample rate anyway; clamp them, or use a narrower
phase accumulator.

**Envelope.** Per operator: attack, decay, sustain level, release
(registers 0x60, 0x80), sustained or percussive (0x20 bit 5), rate
scaling by key (0x20 bit 4), total level and key-scale level (0x40),
tremolo (0x20 bit 7), chip vibrato (0x20 bit 6). The music timbres
use every one of these somewhere [data]. ymfm's `clock_envelope` is
the exact algorithm; it steps at the chip's 49,716 Hz.

**What `wcfm.py` does differently**, for speed:

- the wave tables are linear and multiplied by a level (64 steps to the
  halving), where the chip adds logarithms; one table of 896 entries
  serves all four waveforms as windows;
- envelopes step once a block (16 samples, 1.024 ms) by what the chip
  would add in that time on average: `RATES`, made once by `tables()`.
  An attack is not linear, it multiplies by a factor;
- the phase has 26 bits; partials above half the sample rate are not
  removed, which gives the 3 to 5 dB too much above 4 kHz (10.0);
- the limiter and the high pass of 10.0 are not in the chip.

## 10.2 What became of the first design

The first version of this chapter was a proposal, written before anything
could be measured. For whoever finds traces of it, or wonders why it is
not built that way:

| Proposed | Built | Why |
|----------|-------|-----|
| sequencer, driver, effects and chip in one loop on core 1 | core 1 makes only the samples; the rest runs on core 0 from a 60 Hz timer, through a queue | Python code cannot run on core 1 (10.0), and viper for all of it would have been much more work |
| songs held in two buffers of 14 to 22 KB | 64 bytes of each track, read from the open file | RAM; this is what made music in flight possible |
| six voices for music, two for effects | nine voices for both, an effect takes the song's oldest | the original's sound card has one chip as well |
| envelopes at control rate | as proposed, once a block | |
| modules `music.py`, `ofx_seq.py`, `ofx_synth.py`, a reference `ofx_ref.py` for the PC | `wctune.py`, `wcmusic.py` and `wcaudio.py`, `wcfm.py`; no separate reference | the PC runs the same code as the device |
| measure one operator, the output and core 1's stalls first | measured with the whole player: `tool/speed_check.py`, `tool/sound_check.py`, the `WC audio` line | |
| pre-rendered music as the fallback (11 MB for all songs) | not needed | |

If the player has to become cheaper: fewer voices (`VOICES`) or a lower
sample rate relieve core 1, which is not the problem. On core 0 the driver
costs 50,000 to 105,000 bytecodes a second with a song (10.0), the flight
itself some 500,000. 11.3 has the open question of how much of the picture
rate that explains.

## 10.3 Checks

Done:

- six songs against wc1-re's `originfx.cpp` and ymfm, by level and
  spectrum (10.0);
- all 41 songs and 36 effects sample by sample against the version before,
  after the driver's busiest parts moved to viper;
- the rules that choose the flight's music, in `tool/wc1_check.py`;
- on the device: flights and scenes with sound, `late 0 ms`, and 3 to 9
  samples of a whole flight that core 1 had not ready.

Open:

- **the register log.** A small host program from wc1-re's `originfx.cpp`
  that plays a song and logs every `OriginFxWriteRegister(reg, value)`
  with its time, and the same from `wcaudio.Player`: they should be
  identical, also after a `leave` command. This would prove the driver for
  all songs, where the comparison above only shows that six sound the
  same;
- the effects against the original, by the same log or by ear;
- the percussion mode of the chip, which one effect (23) uses, is not
  emulated.
