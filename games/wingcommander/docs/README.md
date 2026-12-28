# Wing Commander on the ThumbyColor - developer handbook

This folder is the handover for whoever continues the port (a person or
another model). It explains where the game comes from, how its data is
read and converted, how the running game works, and what is still
missing. The game can be played from the intro to the debriefing, with
all missions, conversations, music and the scenes around a flight; the
largest open part is the radio. Chapter 11 is the one list of open work.

Read `../README.md` first for what the game is and how to run it. Then:

| # | File | What it answers |
|---|------|-----------------|
| 1 | [01-wc1-re.md](01-wc1-re.md) | What wc1-re is, how its source is organised, how to read and run it as the reference |
| 2 | [02-original-data.md](02-original-data.md) | Every original file format the port touches, and which file holds what |
| 3 | [03-converter-and-assets.md](03-converter-and-assets.md) | The converter pipeline, the converted file formats, how to add a new asset type |
| 4 | [04-game-dynamics.md](04-game-dynamics.md) | Game flow, the simulation and its time base (10 turns per second), AI, damage, scoring - with the wc1-re function behind each part |
| 5 | [05-conversations-and-talking-heads.md](05-conversations-and-talking-heads.md) | The conversation director, lip sync and eye animation, how to extract and draw the heads |
| 6 | [06-cutscenes.md](06-cutscenes.md) | The scripted "Meanwhile..." animations (a bytecode) and the hard-coded scenes |
| 7 | [07-inflight-comm.md](07-inflight-comm.md) | Radio messages, who says what when, the VDU portraits |
| 8 | [08-music.md](08-music.md) | The OriginFX music format, the AdLib driver, and the rules that pick the music in flight |
| 9 | [09-sound-effects.md](09-sound-effects.md) | The original sound-effect records and which game event plays which |
| 10 | [10-thumby-music-interpreter.md](10-thumby-music-interpreter.md) | The FM music player: driver on one core, sound chip on the other |
| 11 | [11-roadmap.md](11-roadmap.md) | What is done, what is open and in which order, what nobody has checked yet |
| 12 | [12-memory.md](12-memory.md) | The RAM budget on the device, the rules that keep the game inside it, how to read the memory log |

## Status

December 28, 2026. What is open is described in chapter 11; the letters
are its packages.

| Area | State | Open |
|------|-------|------|
| Missions, campaign tree, scoring, promotions | done, all 3 campaigns | playing one through to its ending (11.4) |
| Flight model, weapons, damage, pilot AI, manoeuvres | done; damage reporting is intentional | what 4.10 lists as simplified (B, J) |
| 3-D view, cockpits, radar, displays, planets in the sky | done | other views (J) |
| Autopilot, escorts, ambushes, asteroid and mine fields | done | the picture of the journey (J) |
| Briefing, debriefing, bar conversations | done: talking heads, briefing room and flight deck, lines that go on by themselves, all branch tests; bar and barracks menus by design | |
| "Meanwhile..." scenes between series | done | |
| Scenes around a flight | done: hangar, deck, launch, fly-off, landing, death, ejection, stranded, funeral | their sound effects (H) |
| Intro, title, main menu | done | |
| Medals, promotion, transfer | done differently on purpose: text pages and medal music; office text without scene or track 36 | |
| Endings | text pages | the scenes (D) |
| Radio | four orders, the landing request, four made-up lines | nearly all of it (A) |
| Asteroid fields | done: mission density, activation and exit cleanup | remaining movement simplifications (J) |
| Training simulator | done: enemy selection, four wave missions, arcade scoring, player-death animation, songs 20-22 and persistent MAVERIK high score in `wc_save.json` | |
| Music | done: menus, scenes and flight | |
| Sound effects | done for the flight: 11 of 36; malfunction effects intentionally unused | remaining effects (H) |
| Secret Missions 2 | playable | cockpit and scenes of the captured Dralthi, its disguise (I) |
| Real hardware | runs with sound and music on a ThumbyColor; 27 KB free before flight sky art (12.1), 19 pictures a second (11.3) | more speed; Secret Missions on the device (11.4) |

The intentional differences are listed in chapter 11.1 and are not open
work.

## How sure each statement is

Statements in these chapters carry one of three marks where it matters:

- **[src]** read in the wc1-re source (file and function are named);
- **[data]** checked against a real DOS installation with
  `tool/wc1_inspect.py` - you can repeat the check on your own copy;
- **[guess]** an estimate that nobody has measured.

Line numbers such as `cutscene.c:1103` are wc1-re's and may be off by a few
lines in its current version. The port's own code is named by function.

wc1-re reconstructs the *Kilrathi Saga* (Windows, 1996) executable. Its
modern port also plays DOS data, and where the DOS game differs the port
says so in comments citing DOS addresses (`003:0587`, `STRAX.DRV ...`).
Those DOS-side statements are second-hand: wc1-re's authors read them
out of the DOS binaries, this project did not.

## Ground rules

1. **No Origin data in the repository.** `games/wingcommander/assets/`
   is git-ignored and built by each player from their own copy. That
   covers pictures, text, music and timbres alike. Keep quoted game
   text in docs and tests to the odd short example. Folders written by
   `wc1_inspect.py --png/--export` hold Origin data too.
2. **GPL-3.0.** Everything under `games/wingcommander/` and `tool/wc1*`
   derives from wc1-re and carries its licence. The engine
   (`thumby_engine/`) and the other games keep their own.
3. **Port names, not just behaviour.** Functions keep their wc1-re names
   (`inflict_damage`, `set_up_action_sphere`, `intelligence_events`) so
   both sources can be read side by side. Keep doing that.
4. **Convert on the PC, stay simple on the device.** Anything that can
   be decided at conversion time (scaling, palette matching, parsing
   variable-length formats) belongs in `tool/`. The device reads
   fixed-layout records with `struct.unpack_from` and `seek`.
5. **No allocation in the flight loop.** MicroPython's collector stops
   the game for milliseconds. Buffers are created once; byte strings
   are reused; sprite files are opened only on a cache miss.
6. **Test on the PC first.** `tool/wc1_selfplay.py` (a whole sortie
   through the buttons) and `tool/wc1_check.py` (every mission, every
   conversation, the music's rules) must stay green, `tool/wc1_asm.py`
   too after a change to the pixel loops. Add a self-running check for
   each new feature.

## The target machine in numbers

| | |
|---|---|
| CPU | RP2350, two Cortex-M33 cores; the game sets the clock to 250 MHz (`engine.freq`); at 300 MHz one of the two test devices crashed |
| RAM | 520 KB total; of the MicroPython heap about 140 KB are free before a flight is loaded and 27 KB were while flying with music before sky art - see chapter 12 before planning any buffer |
| Flash | 16 MB, shared by firmware, all games and their assets (this game's assets: 5.2 MB) |
| Screen | 128 x 128, RGB565, `display.buffer` is a `bytearray` |
| Sound | one PWM output (GPIO 23); Wing Commander plays it with its own FM synthesiser on core 1 (chapter 10), not with the engine's sample player |
| Code | MicroPython about 1.27; `@micropython.viper` / `.native` allowed; `.mpy` built with `-march=armv7emsp` |
| Screen layout used | rows 0-15 status bar, rows 16-111 the 128x96 picture, rows 112-127 status bar |

The PC emulation (`thumby_engine/pc`, CPython + pygame) is where most of
the development happened. It emulates viper pointer types but not
MicroPython's memory limits or speed: whatever costs memory or time has to
be tried on a device, and its log lines (12.5) read afterwards.

## Quick start for the next developer

```bash
# reference source (read-only)
git clone https://github.com/neuromancer/wc1-re

# convert your own game data, then run the checks
python3 tool/wc1_convert.py /path/to/WING
python3 tool/wc1_selfplay.py
python3 tool/wc1_check.py -v

# look inside the original files (chapters 5-9 use this throughout)
python3 tool/wc1_inspect.py /path/to/WING sections TALKING.VGA
python3 tool/wc1_inspect.py /path/to/WING talk 0 1 0
python3 tool/wc1_inspect.py /path/to/WING midgame 0 0
python3 tool/wc1_inspect.py /path/to/WING songs
```

Then read chapter 11 and choose a package. For anything that runs in
flight, read chapter 12 as well.
