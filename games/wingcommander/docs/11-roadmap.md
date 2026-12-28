# 11. Roadmap

What is built, what is open, and in which order it makes sense. This is
the one list of open work; the other chapters describe their subject and
point here. State: December 28, 2026, checked against the code.

"PC" means a check that runs on the emulation; "device" means it needs a
real ThumbyColor.

## 11.1 Done

| Package | Where | How it was checked |
|---------|-------|--------------------|
| The game on a device: RAM plan, game speed by the clock, 25 pictures a second at most | chapter 12, 4.4.1 | device: whole runs with several sorties |
| All missions of the three campaigns, with escorts, ambushes, minefields and asteroids | chapter 4 | `wc1_check.py` flies all 76 |
| Campaign tree, scoring, promotions, medals (as text) | 4.2 | `wc1_selfplay.py` up to the saved game |
| Talking heads, lip sync, eyes, backdrops | 5.3 - 5.7 | `wc1_heads.py`; device |
| Briefing room and flight deck with everybody in them; lines go on by themselves | 5.9 | `wc1_check.py` runs all 3,963 lines without a key; device |
| "Meanwhile..." scenes | 6.1 | `wc1_scene.py`: 18 of 18 variants like a reference interpreter |
| Hangar, deck, launch, fly-off, landing, death, ejection, stranded, funeral | 6.2 | `wc1_selfplay.py`; device |
| A wingman's funeral speaks of him only, with the words of the campaign flown; the bar offers the pilots who sit there and are alive, by name; the debriefing is the one of the mission flown | 4.2, 5.8 | `wc1_check.py`: a funeral and a debriefing for each of the 76 missions, the bar before each with everybody alive and with one dead |
| Who survives a killing blow: wingmen and aces half of them, the player none | 4.5 | `wc1_check.py` |
| Origin FX intro and title | 6.2 | the same |
| Music: menus, scenes and flight, by the original's rules | 8.6, 8.7, 10.0 | against wc1-re's player on six songs (10.0); `wc1_check.py` for the rules; device |
| Sound effects of the flight | 9.4 | device |
| Options with pages for flight, sound and buttons | `options.py` | device |
| Planets in the sky (G) | 2.7, 4.4.2 | `wc1_check.py`: visibility, all 39 skies, frame limits and the fixed cache |
| Asteroid fields: mission density, activation and exit cleanup | 4.4.1 | `wc1_check.py`: density 0 starts three rocks, density 4 starts seven, exit clears the field |
| Training simulator: enemy selection, four wave missions, arcade score and timer, simulator cockpit, player-death animation, songs 20-22, persistent high score in `wc_save.json` (MAVERIK) | 4.8.1 | `wc1_check.py`: all four missions, wave transitions, score save/reload, campaign-save preservation and fixed name |

### Implemented differently on purpose

- **Eight-bunk saves:** one campaign save (`wc_save.json`); the eight-bunk
  barracks is not planned.
- **Medal ceremony and colonel's office:** text pages with the medal music;
  the office has no scene or track 36.
- **Functional damage and its display:** damage is reported in messages and
  bars; random malfunctions and cockpit damage art are not planned.
- **Bar and barracks as rooms:** menus over the existing pictures; animated
  rooms and seated pilots are not planned.

## 11.2 Open: missing parts of the original

Sorted by what a player notices most, in the order proposed for the work.

| # | Package | Chapter | Size |
|---|---------|---------|------|
| A | Radio | 7 | large |
| B | Missile lock | 4.10, 9.4 | small |
| D | Endings | 6.2 | medium |
| H | Remaining sound effects | 9.4 | small |
| I | Secret Missions 2 specials | 4.10 | medium |
| J | More faithful flight | 4.10 | several small ones |

**A. Radio.** Today: four orders, the landing request, and four made-up
lines for the wingman. The original's 154 lines are on the device
(`comm.wc`) and nothing reads them. Wanted: `send_message` with its
filter, the call sites of table 7.3, the two-step menu of 7.4, taunts, and
the portraits in the right display (7.5, 7.6).
Done when a test shows that every (personality, line) pair gives text and
walks every state of the menu, and a self-play sortie logs at least one
message of the wingman.

**B. Missile lock.** Missiles track at once. Wanted:
`decrement_lock_time` with the waiting time and the difference between
heat and image recognition, and its tones, effects 21, 22 and 24.

**D. Endings.** Three text pages with the right music. Wanted:
`ShowCampaignVictorySequence`, `ShowTigerClawEscapeScene` and
`ShowTheEndScreen`. Art: TITLE.VGA 2, 5 and OBJECTS.VGA 14; the sections
3 and 17 and the big font are converted already, for the intro. The
original goes from the last debriefing straight to the ending, without a
wingman's funeral (`gameflow.c`); the port still holds it.

**H. Remaining sound effects.** 11 of the 36 are used. Missing: the lock
tones (package B), menu click (25), explosion inside the cockpit (27),
debris (13), and all effects of the scenes: hangar 14, deck 15-17, launch
11, 18-20, funeral 29-31 and 36,
ejection 33, 34, barracks 35. The malfunction effects are intentionally
unused with the text-and-bar damage display.

**I. Secret Missions 2 specials.** In four missions the player flies a
captured Dralthi. They can be flown, but without a cockpit (the view fills
the screen), and the scenes that show the ship are left out: climbing in,
fly-off, landing, death and ejection. PCSHIP.V05 is not converted. The disguise is missing as well: in the
DOS game the Kilrathi ignore this ship until its guns hit one of theirs.
Also missing: this campaign's radio lines (`comm2.wc`), two portraits, and
the names above the lines of its two new pilots, whose heads are there.

**J. More faithful flight** (table 4.10): the autopilot's outside view and
its stricter conditions, the landing approach, capital ships that move and
react (now they hold course), escort, defend and strike as in `brains.c`
(simplified now), the
Kilrathi aces with greeting and memory, the views to the sides and the
rear, chase and missile camera, and the remaining asteroid/mine movement
rules. The difficulty has never been tuned against the original.

## 11.3 Open: speed

With music the ThumbyColor drew 19 pictures a second (log of 2026-12-27;
the cap is 25) and made 9.3 to 9.7 of the 10 turns. The builds without
any sound reached 24, at 300 MHz instead of 250. Later builds were slower,
even with few ships in sight.

Counting on the PC what the flight executes and allocates pointed at two
causes. **Collections**: `gc.threshold` counts every block handed out, and
MicroPython takes a block for the variables of each larger function that is
called. With the old threshold that was a collection every 13 KB, 35 to 60 a
second, and only a third of it was garbage. **Many small calls**: vector
lengths and angles in floating point, 16 bytes of garbage each, a dozen
calls for each object, star and speck of dust.

Since 2026-12-28 (calculated, not measured on a device):

| | a turn, ms | a picture without its pixels, ms | asked for, KB a second |
|---|---|---|---|
| 5 ships | 5.1 -> 2.9 | 8.5 -> 2.8 | 490 -> 170 |
| 7 ships, 20 rocks | 7.2 -> 3.6 | 10.4 -> 3.5 | 620 -> 160 |
| 9 ships, shots, explosions | 11 -> 7 | 12.3 -> 4.5 | 830 -> 280 |

Collections: 3 to 5 a second (12.2, rule 6). The changes:

- what is done for every object, star and speck is in `wcasm.py`
  (4 KB): lengths, angles, the choice of a ship's view, the projection and
  the sorting of all objects, scaling, radar, stars, dust, letters;
- `World.live` lists the used slots; the loops of a turn no longer visit
  all 44;
- `collide` and `prevent_collision` ask `near()`, which compares places
  only, before they look at a pair;
- the bars above and below the cockpit picture are drawn with the turns,
  not with every picture;
- rocks tumble in 4 phases instead of 8, so the frame cache holds them:
  half as many reads from the flash;
- numbers of `world.py` are `const` in the files that use them often, and
  lines, rectangles and pixels go straight to the frame buffer.

Open: the same on a device. `mpremote run tool/flight_check.py` measures
the three cases, and the `WC rate` line shows a real flight.

## 11.4 Open: checks nobody has made

- **Secret Missions 1 and 2 on a device.** No log of them exists. On the
  PC all their missions fly and all their conversations run.
- **A campaign from the first to the last mission**, with one of the
  endings. The tests take the missions one by one; no complete run is
  known.
- **Whether missions can be won.** `wc1_check.py` proves that they run.
  Its simple pilot dies in most of them.

## 11.5 Risks

| Risk | Why it matters | What to do |
|------|----------------|------------|
| RAM in flight | 27 KB were free with music before planets were added (12.1). The radio with its portraits comes on top | draw through the frame cache, read lines by `seek`; 12.6 lists the levers |
| Picture rate | 19 of 25 in the last log, not measured since the work of 11.3 | measure before and after every package that draws or runs in flight |
| Flash | assets 5.2 MB of 16 MB, which all games share; what is missing adds about 0.5 MB | convert only the frames in use |
| Pictures nobody has looked at | several entries of table 2.4 are inferred from the code | export and view them first |

## 11.6 Conventions

- One feature, one asset file, one fallback: a missing file must leave the
  game playable.
- Put tables copied from wc1-re into `tool/wc1/tables.py`, with source
  file and symbol. Coordinates of a hard-coded scene go into its module,
  each constant with its symbol.
- New formats get a 4-byte magic with a version digit and an entry in
  chapter 3.
- Refer to the port's code by function, not by line. The lines move with
  every change; the line numbers in these chapters are wc1-re's.
- When a package is finished: move it to 11.1, correct its chapter, the
  table in `README.md` and the lists in `../README.md`, all in the same
  change.
