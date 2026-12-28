# 9. Sound effects

State today: `wcsfx.py` plays the original's 36 effect records on the FM
chip of chapter 10, alone or together with the flight's music. The flight
uses 11 of them (9.4); the others wait for their game events or scenes
(package H of chapter 11).

The DOS original has **no sampled sound at all**. Every effect is a
note (or a short series of notes) played on the same FM chip as the
music, with timbres from the same bank (8.2). Kilrathi Saga replaced
them with `sfxNN.wav` recordings, which the DOS data does not
contain. So "the original effects" on the ThumbyColor means: the FM
player of chapter 10 plus the table below.

Sources: wc1-re `src/port/audio/originfx.cpp` (`g_aabOriginFxSoundRecords`,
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

The port has eight effect slots, each with a channel of its own, and the
nine voices of the one chip. In a flight with music they are shared: an
effect takes a free voice, else the song's oldest note; a song never takes
a voice from an effect (8.7). The tag and priority rules above decide which
effect gives way to another.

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

Not played yet or intentionally unused:

| Effects | Wait for |
|---------|----------|
| 21, 22, 24 lock tones | the missile lock (package B); without it there is nothing to announce |
| 3, 7, 23, 31 malfunctions | not used: functional damage is intentionally reported in text and bars (11.1) |
| 25 menu click, 27 explosion in the cockpit, 13 debris | only their calls (H) |
| 14-17 hangar and deck, 11, 18-20 launch, 29-31 and 36 funeral, 33, 34 ejection, 35 barracks, 4 in the death scene | the scenes load no effects; they have the music's player (H) |
| 26 | no call found in the original |

Audio lifetime is phase-owned. `MainGame.fly` closes the menus' player
before the flight; `Flight.open_audio` loads the flight's before its first
turn and `Flight.close` drops it, together with `wctune`, `wcsfx`,
`wcmusic` and `wcaudio`. Only `wcfm` and `wcout`, which core 1 uses, stay
(10.0, 12.1).

## 9.5 What was checked

- On the device: speaker, music and effects one after the other with
  `tool/sound_check.py`, and whole flights with both.
- On the PC: the last change to the player left all 36 effects and 41
  songs the same, sample by sample; `tool/wc1_check.py` and the self-play
  run use the converted assets.
- Not checked: the effects against wc1-re's player, by register log or by
  ear (10.3).
