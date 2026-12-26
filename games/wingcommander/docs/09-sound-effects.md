# 9. Sound effects

State today: `wcsfx.py` is the 36-record effect player on top of the
shared AdLib driver `wcaudio.py`; `wcmusic.py` is the menu sequencer;
conversion packs the original MIDI, timbre bank and effect records as
`mus.wc`, `tim.wc` and `sfx.wc` instead of synthesising the five old
numpy/IMA placeholder sounds. Out-of-flight scenes can play the menu
music. Flight background music is intentionally not started yet.

The DOS original has **no sampled sound at all**. Every effect is a
note (or a short series of notes) played on the same FM chip as the
music, with timbres from the same bank (8.2). Kilrathi Saga replaced
them with `sfxNN.wav` recordings, which the DOS data does not
contain. So "the original effects" on the ThumbyColor means: the FM
player of chapter 10 plus the table below.

Sources: wc1-re `src/sdl/originfx.cpp` (`g_aabOriginFxSoundRecords`,
`OriginFxServiceSoundEffects`, `SdlPlayOriginFxSoundEffect`) - cited
as **[ofx]** - and the `PlaySfxWaveFileByNumber(number, object,
looping)` call sites in the game core.

## 9.1 A sound-effect record

Eight bytes per effect, indexed by the game's sound number minus one
[ofx; the table sits inside `WC.EXE`]:

```
0  flags      1 = chain: when this record ends, continue with the next record
              2 = glide: step the note toward `target`, retriggering each step
              4 = held: lasts until stopped (no countdown)
              8 = repeat: retrigger when the duration ends
1  program + 1     (0 = no sound)
2  note
3  velocity
4  duration, low byte    in 1/60 s
5  duration, high byte
6  glide target note
7  unused
```

Playing one (`OriginFxStartSoundEffectRecord`): select the program on
the effect's channel, set channel volume and pan, note on. Then, 60
times a second (`OriginFxServiceSoundEffects`), unless the record is
"held":

```
remaining -= 1; when it reaches 0:
    note off
    glide:   if note != target: note += 1 or -= 1, retrigger
             else note = start note
    repeat:  retrigger
    if retriggered: note on again, remaining = duration
    elif chain:     continue with the next record in the table
    else:           finished: all notes off on the channel
```

The timbre does most of the work: a short duration with a percussive
timbre is a click, a long one with a noisy timbre an explosion. The
pitch envelope and vibrato of the timbre (8.3) apply as for music.

## 9.2 The table

[ofx, 36 records; note and velocity are 64 unless stated; the "use"
column is from the call sites in the game core]

| # | Flags | Program | Ticks | Use |
|---|-------|---------|-------|-----|
| 1 | | 0 | 60 | missile launch (`fire_weapon`, any missile type) |
| 2 | glide | 1 | 1 | ship fly-by; the game sets note 0 and target 127 before each one, so it sweeps the whole range (`servicetrack`) |
| 3 | | 38 | 60 | engine sputter with a damaged drive (`accelerate`, `your_afterburner`) |
| 4 | | 3 | 60 | explosion (`explode`; also death and ejection scenes) |
| 5 | | 6 | 6 | mass driver; a turret is converted to a laser before dispatch |
| 6 | | 7 | 30 | asteroid passing close (`servicetrack`) |
| 7 | | 8 | 10 | target-lock malfunction; an object effect in `src/spc.c:1328` (1 time in 4) |
| 8 | | 9 | 60 | laser and neutron gun shot |
| 9 | | 10 | 6 | shield broken by a projectile (`ship.c`, `inflict_damage`) |
| 10 | | 11 | 10 | projectile absorbed by a shield (`ship.c`, `inflict_damage`) |
| 11 | held | 12 | 60 | launch tube |
| 12 | held | 13 | 60 | afterburner |
| 13 | | 14 | 6 | tumbling debris |
| 14 | repeat | 18 | 60 | hangar run |
| 15 | held | 19 | 60 | flight deck / landing |
| 16 | | 20 | 60 | flight deck |
| 17 | held | 21 | 60 | flight deck / landing |
| 18 | glide | 22 | 6 | launch; note 84 gliding to 57 |
| 19 | | 23 | 60 | launch |
| 20 | glide | 40 | 2 | canopy / cockpit start; note 24 gliding to 127 |
| 21 | | 41 | 40 | missile lock: each tick while locking (`decrement_lock_time`) |
| 22 | | 42 | 40 | missile lock acquired |
| 23 | | 44 | 5 | display static (`malf_noise`); the only OPL rhythm-voice timbre |
| 24 | | 45 | 5 | target locked (`PlayTargetLockSfx`) |
| 25 | | 46 | 5 | menu click: displays, radio, nav map, weapon selection |
| 26 | | 47 | 40 | no call found |
| 27 | | 63 | 40 | explosion inside the cockpit (`cockpit_explosion`) |
| 28 | | 124 | 40 | collision (`object_collision`) |
| 29 | | 61 | 40 | funeral |
| 30 | | 62 | 40 | funeral: rifle volley |
| 31 | | 105 | 60 | malfunction (`malf_sound`); funeral |
| 32 | repeat | 106 | 40 | shields-low alarm (`update_lights`: both shields nearly gone) |
| 33 | | 108 | 60 | ejection |
| 34 | | 109 | 80 | ejection |
| 35 | | 110 | 40 | barracks |
| 36 | | 111 | 60 | funeral |

Kilrathi Saga's own table (`aabSoundEffectDescriptors`,
`src/music.c`) has the same 36 records plus a 37th; only the DOS list
above matters here.

## 9.3 Volume, position, priority

`PlaySfxWaveFileByNumber(number, object, looping)` [src]:

- `object` -1 means "in the cockpit": full volume, centred.
- Otherwise volume falls with distance from the camera:
  `127 - ((distance / 500) >> 8)` with distance in the game's 24.8
  units; under 10 the effect is not played at all. Pan follows the
  direction (mono: ignore).
- The DOS driver takes a *priority* where the Windows code passes
  `looping`; the fly-by uses priority 8.

`SdlPlayOriginFxSoundEffect` [ofx]: 32 effect slots share 8 channels.
An effect carries a **tag** (the source object). Starting an effect
whose tag is already playing replaces that one on the same channel -
so a gun that fires again restarts its own sound instead of piling
up. Sound 8 alternates between two tags so rapid laser fire overlaps
once. With all 8 channels busy, the oldest effect of equal or lower
priority is stopped; if none qualifies the new effect is dropped.

The Thumby port uses eight effect slots and eight FM voices. While
music is playing, six voices belong to MIDI and two are available to
effects; flight has no background music, so all eight are available to
effects. This is a small-budget approximation of the AdLib's shared
voice pool, not a separate effects chip. The tag/priority rules above
still decide replacement and stealing.

## 9.4 What the port plays now, and the mapping

`World.sound(number, source=-1, priority=0)` queues a short tuple of
the original effect number, source object and priority. The queue is
capped at four events. `Flight.frame` drains every event, rather than
only the last one; `Flight._play_sound` applies the original distance
attenuation, source tag, rapid-fire tag alternation and fly-by note
override before calling `wcsfx.EffectPlayer.play_effect`.

The currently wired event mapping is:

| Flight event | Original record(s) |
|--------------|--------------------|
| laser or neutron gun | 8 |
| mass driver | 5 |
| missile launch | 1 |
| ship/non-ship explosion | 4 |
| new ship collision | 28 |
| projectile shield break | 9 |
| projectile absorbed by shield | 10 |
| approaching visible ship fly-by | 2 |
| asteroid close pass | 6 |
| afterburner continuation | 12 |
| low-shield alarm | 32 |

The shield rows follow the actual `ship.c` call sites: record 10 is used
when a blow is absorbed, and record 9 when the shield breaks. They are
not interchangeable with a generic “armour hit” sound. The afterburner
uses the reference's frame/deadline comparison, including its strict
first-frame suppression. The low-shield alarm starts immediately and
then retriggers every ten turns while the condition remains.

Lock tones (21, 22, 24), lock malfunction, menu clicks (25), static
(23), and cutscene-specific effects are not wired yet. The port does
not yet have the missile-lock state machine needed to trigger the lock
tones faithfully; inventing such a state machine would not be a sound
implementation fix.

Audio lifetime is phase-owned. `MainGame` closes and drops the menu
`MusicPlayer` before flight, then pops `wcmusic` and `wcaudio` and runs
`gc.collect()`. Flight imports `wcsfx` (and with it `wcaudio`) before
its first turn, closes its player, and drops both on exit. This is the memory discipline required
by docs/12; the old sampled-file `audio_open_id`/`audio_stop` ownership
trap is no longer part of this path.

## 9.5 Implementation status and remaining work

The FM interpreter, MIDI/FE menu sequencer, effect records, positional
volume, tag replacement, chaining, glide/repeat handling and the main
flight event mappings are implemented. The remaining work is fidelity
and validation, not a return to sampled placeholders:

- compare the converted `mus.wc`, `tim.wc` and `sfx.wc` with the original
  `MUSIC.MID`, `WINGLDR.TIM` and effect records; the register-level
  reference comparison is still open;
- uninstrumented PC self-play and mission checks pass with the converted
  real assets; focused pygame mixer tests render non-zero PCM for every
  mapped out-of-flight track and the flight-effect path (dummy mixer, not
  a speaker-listening test); on the device `tool/sound_check.py` tests
  speaker, music and effects one after the other;
- measure the final Thumby memory footprint and exercise module
  unloading between repeated scenes and flights;
- add the remaining lock, malfunction, menu and cutscene effects when
  their corresponding game mechanics exist.
