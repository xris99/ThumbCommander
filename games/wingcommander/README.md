# Wing Commander for the ThumbyColor

The original *Wing Commander* (1990) on a 128x128 handheld: the real
missions, campaign tree, briefings, ships and cockpits, with the flight
model and pilot AI ported from the reconstructed game source
[neuromancer/wc1-re](https://github.com/neuromancer/wc1-re).

wc1-re runs the original game on PC, Mac and Linux by putting an SDL
layer under the recovered C code. That code needs a 320x200 screen and
several megabytes of RAM, so it cannot run on an RP2350 as it is. This
port does the same job one level up: it keeps the game's **data and
rules** and replaces everything underneath with `thumby_engine`.

No Origin data is in this repository. You convert your own copy of the
game once on a PC; the result stays on your machine and your device.

## Setting it up

You need the DOS version's `WC.EXE` and `GAMEDAT` folder (for example
from the GOG release), plus `numpy` and `Pillow` on the PC.

```bash
# 1. convert your game data (writes games/wingcommander/assets/)
python3 tool/wc1_convert.py /path/to/your/WING
python3 tool/wc1_convert.py /path/to/your/WING --preview   # + PNG sheets

# 2. play on the PC
python3 tool/run_pc.py --game wingcommander

# 3. put it on the ThumbyColor
python3 tool/deploy.py thumbycolor --game wingcommander
python3 tool/deploy.py thumbycolor --game wingcommander --remote
```

The Secret Missions are converted too when their files (`MODULE.001`,
`MODULE.002`, ...) are in `GAMEDAT`; they then appear in the main menu.
The converted pack is 5.2 MB with all three campaigns.

## Controls

| Button            | In flight                                   |
|-------------------|---------------------------------------------|
| D-pad             | pitch and yaw (up = nose down, as on a stick; can be inverted in Options) |
| A                 | fire the selected guns                      |
| B (tap)           | launch a missile                            |
| B + Up            | next target                                 |
| B + Down          | autopilot to the next nav point             |
| B + Left / Right  | roll                                        |
| RB / LB           | set speed up / down                         |
| B + LB            | afterburner                                 |
| B + RB            | eject                                       |
| MENU              | flight computer: autopilot, nav map, communications, gun and missile selection, cockpit on/off, music on/off, eject, abort |

Conversations run by themselves; A goes on at once, B leaves. The options
have a page each for the flight, the sound and the buttons; every button
but MENU can be given another action.

On the PC: arrows, `Y` = A, `X` = B, `A` / `S` = LB / RB, `Esc` = MENU.

Land by flying into the *Tiger's Claw* once the last objective is
"Return to Tiger's Claw" and the bottom bar shows `LAND` (clearance is
given when no enemy is left, or ask for it under Communications).

## What comes from the original

Read from your game files by the converter and used unchanged:

- every mission: nav points, ships, wings, formations, waves, triggers,
  objectives (`MODULE.00x`), the campaign tree with its score
  thresholds, medals and ship assignments (`CAMP.00x`);
- the briefing, debriefing and bar conversations (`BRIEFING.00x`),
  including all of their branches on your results;
- the talking heads with their lip and eye animation, the briefing room
  and the flight deck;
- the "Meanwhile..." scenes, and the pictures of the intro, the title and
  the scenes around a flight: hangar, launch, landing, death, ejection,
  funeral;
- all 41 songs and the instruments of the AdLib sound card;
- ship, missile, explosion and asteroid art in all 37 views, the five
  cockpits with their radar and display positions, the fonts and the
  palette;
- the planets, suns and nebulae of every star system (`PLANETS.VGA` and
  `PLANETS1.VGA`), placed by the original campaign records.

Ported from the wc1-re source, function by function (see the headers
of `world.py` and `ai.py` for the mapping):

- ship and weapon statistics, hardpoints, and the view tables;
- flight physics: speed and acceleration, afterburner, turn rates and
  the way a pilot's turn goals are worked off;
- guns (energy, refire delay, convergence, damage over range),
  missiles, shields, four-sided armour, internal damage for AI ships
  and the separate damage table of the player's ship, shock waves;
- pilot AI: the nine combat events, stress and morale, the manoeuvre
  tables of every named pilot and every Kilrathi skill level, and the
  manoeuvre scripts themselves;
- the projection, sprite scaling and view selection of the 3-D view;
- the constellation records that place up to four planets, suns or
  nebulae around each star system (`init_constellation`);
- mission scoring, kill scoring, promotions, medals and the series
  tree walk between missions;
- asteroid-field activation and mission density (three base rocks plus
  the field value);
- the scenes themselves, with the original's positions and timing, and the
  rules that choose the music in flight.

## What is different

- Music and sound effects are the AdLib versions, played by an
  emulation of that card's chip. In flight the music follows the
  original's rules: cruise, fight, the way home, and a few bars for
  every ship lost. Options -> Sound -> Flight music, or Music in the flight
  computer, switches it.
- The picture is 128x96 with square pixels (the original 320x200 has
  1:1.2 pixels); messages, speeds, gun energy, fuel and missiles moved
  from the cockpit art into the bars above and below it.
- The autopilot shows no picture of the journey. It stops, as in the
  original, where enemies wait or a field of asteroids or mines begins.
- Not there yet: most of the radio (there are four orders, the landing
  request and a few made-up lines), the wait for a missile lock, the scenes
  for the endings (text pages instead), and views to the side and the rear.
- Implemented differently on purpose: one saved game instead of eight
  bunks; medal ceremony and the colonel's office as text pages (the office
  has no scene or track 36); damage reported in text and bars rather than
  functional system failures and cockpit damage art; and the bar and
  barracks as menus over their pictures.
- Simplified: escort, defend and strike missions of the other ships,
  capital ships (they fire, but only hold their course), Kilrathi aces (no
  taunts, not tracked between missions), and landing (from any side). In
  Secret Missions 2 the captured Dralthi has no cockpit.
- Gun bolts use a swept hit test, so they cannot pass through a ship
  between two turns as they can in the original.

## Files

```
main.py       starts MainGame.py on the device
MainGame.py   menus, the Tiger's Claw, one mission from briefing to report

world.py      the simulation: ships, weapons, damage, action spheres
ai.py         pilot intelligence and manoeuvre scripts
flight.py     cockpit, 3-D view, controls, flight computer
sky.py        space dust, stars, planets, suns and nebulae of a flight
campaign.py   series tree, scoring, promotions, saved game
training.py   enemy selection, arcade waves, persistent MAVERIK high score in wc_save.json

talk.py       conversation director, talking heads, branch tests
roomseq.py    briefing room and flight deck with the pilots in them
scene.py      interpreter of the "Meanwhile..." scenes
scramble.py   hangar, flight deck, landing; helpers of the other scenes
launchseq.py  launch tube and fly-off
deathseq.py, ejectseq.py, funeralseq.py
introfx.py    the Origin FX intro
titleseq.py   the title

wcaudio.py    sound: the AdLib driver
wcmusic.py    songs            wcsfx.py   effects
wctune.py     which song a flight plays
wcfm.py       the sound chip   wcout.py, wcpc.py   output on Thumby and PC

ui.py         menus, text pages, nav map
options.py    the options      wckeys.py  which button does what
wcdata.py     loaders for the converted files
wcgfx.py      drawing
wcmath.py     integer 3-D math in the original's conventions
wcasm.py      what both do most, in assembler; wcpix.py is the same for the PC

tool/wc1_convert.py, tool/wc1/   the converter (PC only)
tool/wc1_inspect.py              looks inside the original files (PC only)
tool/wc1_selfplay.py             plays a whole sortie through the buttons
tool/wc1_check.py                flies every mission, plays every conversation
tool/wc1_heads.py                checks the converted heads (PC only)
tool/wc1_scene.py                checks the "Meanwhile..." scenes (PC only)
tool/wc1_asm.py                  checks the assembler functions (PC only)
tool/sound_check.py              tests speaker, music, effects (on the device)
tool/speed_check.py              measures what the speed depends on (device)
tool/flight_check.py             measures turns, pictures, collections (device)
docs/                            developer handbook - start at docs/README.md
```

## Continuing the work

[docs/README.md](docs/README.md) is a handbook for whoever develops
this further: how wc1-re is organised, the original file formats, the
converter, how the game works inside, and what is known about the parts
that are still missing. [docs/11-roadmap.md](docs/11-roadmap.md) is the
list of open work.

## Testing

```bash
python3 tool/wc1_selfplay.py     # title -> briefing -> flight -> landing -> save
python3 tool/wc1_check.py -v     # all missions and conversations
python3 tool/wc1_asm.py          # the assembler functions
```

All run headless on the PC; the first two need the converted assets.
`wc1_selfplay.py` writes screenshots to `build/wc1_selfplay/`.

## Status

December 2026: runs on the PC emulation and on a real ThumbyColor, with
sound and with music in flight. In the last log the device kept the game
speed (9.3 to 9.7 of 10 turns a second) and drew about 19 pictures a second
with music; the work on the speed since then still needs one (roadmap 11.3).
RAM is the tight resource; the last device log had 27 KB free
before flight sky art, and the added planet pass still needs a device
log. How the game stays inside it is described in
[docs/12-memory.md](docs/12-memory.md).

The game prints `WC mem <step> <free bytes>` lines to the serial
console at start-up and around each flight. If it runs out of memory,
those lines show where.

After an update of the converter run `tool/wc1_convert.py` again and
deploy again (`tool/deploy.py` packs the assets into one file). The game
shows a notice at start if the ships were converted by a version whose
frames no longer fit its buffers.

## Space dust, stars and planets

Dust specks stand in space and stream past as streaks that lengthen
with speed; stars that leave the view while turning come back at the
edge the view turns towards. Up to four planets, suns or nebulae are
placed by each star system's campaign record, with no parallax, behind
the stars and ships. The 27 pictures share one 7 KB sprite set and the
existing fixed frame cache; no new pixel buffer is allocated. Rules and
memory limits: docs/04-game-dynamics.md, 4.4.2, and
docs/12-memory.md.

## Game speed

The simulation runs by the clock, not by the frame rate: ten game
turns per second, the rate the original's own units are written for
(its speed display and the manual's turn rates both assume it).
Pictures are drawn as often as the device manages, up to 25 per
second, each showing the world part of the way between the last two
turns, so motion is smooth without guessing ahead. Device and PC
therefore fly at the same speed.

Options -> Flight -> Speed selects `original` (10 turns per second), `1.25x`,
`1.5x` or `2x` (20, the default cap of Kilrathi Saga on Windows).
After each flight the log shows what was reached:
`WC rate pictures/s 24.4 turns/s 9.8 slow 7 worst 100ms sound 1 music 1`
(`slow`: frames over 50 ms, `worst`: the longest one, `sound` and
`music`: 1 if the flight had them). If the device cannot keep up,
the game slows down rather than skipping turns.

## License

The game logic is derived from wc1-re and is therefore GPL-3.0; see
[LICENSE.txt](LICENSE.txt). Wing Commander is (c) Origin Systems /
Electronic Arts; no game data is distributed here.
