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
| Origin FX intro and title | 6.2 | the same |
| Music: menus, scenes and flight, by the original's rules | 8.6, 8.7, 10.0 | against wc1-re's player on six songs (10.0); `wc1_check.py` for the rules; device |
| Sound effects of the flight | 9.4 | device |
| Options with pages for flight, sound and buttons | `options.py` | device |

## 11.2 Open: missing parts of the original

Sorted by what a player notices most, in the order proposed for the work.

| # | Package | Chapter | Size |
|---|---------|---------|------|
| L | Known errors: funeral, bar | below | small |
| A | Radio | 7 | large |
| B | Missile lock | 4.10, 9.4 | small |
| C | Medal ceremony and colonel's office | 6.2 | medium |
| D | Endings | 6.2 | medium |
| E | Damage that counts, and its display | 4.5, 4.10 | small |
| F | Bar and barracks as rooms | 6.2 | medium |
| G | Planets in the sky | 4.10 | small |
| H | Remaining sound effects | 9.4 | small |
| I | Secret Missions 2 specials | 4.10 | medium |
| J | More faithful flight | 4.10 | several small ones |
| K | Saved games, training simulator | 4.10 | medium |

**L. Known errors.** Parts that are built and do something wrong. None
needs new art.

1. *Funeral of a wingman*: all eight pilots are buried instead of the one
   who died. The colonel reads every eulogy, 33 lines instead of 5 or 6,
   and then the player says goodbye to all eight. Each part of the text is
   guarded by branch test 30, "died in this mission". It compares the
   mission of the death with `Talk.cur`, and `_Funeral._talk` makes its
   `Talk` without the flown mission, so `cur` is the next one, to which
   `post_mission` has moved on. No test is true and every part is read. The
   original sets series and mission back to the flown ones until the
   funeral is over (`gameflow.c:434-437`, `:494-495`). To do: hand the
   flown mission to the funeral, and test in `tool/wc1_check.py` that each
   of the eight gets his own lines only.
2. *Bar, dead pilots*: a pilot who has died still talks at his table (129
   of the 132 table conversations are the same whether he lives or not).
   The original leaves his seat empty. Who sits where is in 2.7.
3. *Bar, empty tables*: the menu always offers both tables. In eight
   missions nobody sits there, and choosing one shows nothing.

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

**C. Medal ceremony and office.** Both are text pages with the right music
for the medals; the office has neither picture nor its song (36), and its
conversation is not shown. Wanted: `AwardCampaignMedal` with the shots 6,
7, 8 and 16, and `Office`, a normal conversation of scene type 4. Their
lines are in the packets 2 and 1 of `BRIEFING.00x`, which are converted.
Art: BRIEFING.VGA 7, 8 and 10, not converted.

**D. Endings.** Three text pages with the right music. Wanted:
`ShowCampaignVictorySequence`, `ShowTigerClawEscapeScene` and
`ShowTheEndScreen`. Art: TITLE.VGA 2, 5 and OBJECTS.VGA 14; the sections
3 and 17 and the big font are converted already, for the intro.

**E. Damage that counts.** Of the player's systems the ion drive, power
plant (only up to its explosion), shield generator, guns, fuel, core and
pilot have an effect. "Ejection system", "Targeting", "Autopilot",
"Computer" and "Communications damaged" are messages without any
consequence. The original lets the instruments fail at random (`malf`),
slows the recharging of shields and guns with a damaged power plant, and
lets the ejection fail. It also draws the damage into the cockpit and
lists it on the left display (`src/damage.c`). Two of the port's messages
name the wrong system: "Targeting" and "Autopilot damaged" stand where
`your_internal_damage` hits the acceleration absorbers and the repair
systems.

**F. Bar and barracks.** Their pictures stand behind the menus. Wanted:
`RecRoom` with the barman and the two pilots who sit there (who, is known:
2.7), and `BarracksScreen` with its animation. The bar menu should name
the pilots. Two errors of that menu are in package L.

**G. Planets in the sky.** The original hangs up to four planets, suns or
nebulae into the sky of every star system (`init_constellation`, 2.7). The
port has stars and dust only. Art: PLANETS.VGA 1-11, for Secret Missions 2
PLANETS1.VGA.

**H. Remaining sound effects.** 11 of the 36 are used. Missing: the lock
tones (package B), menu click (25), damaged systems (3, 7, 23, 31; package
E), explosion inside the cockpit (27), debris (13), and all effects of the
scenes: hangar 14, deck 15-17, launch 11, 18-20, funeral 29-31 and 36,
ejection 33, 34, barracks 35.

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
rear, chase and missile camera, and the density of the asteroid fields.
The difficulty has never been tuned against the original.

**K. Saved games, simulator.** One saved game instead of the original's
eight bunks; no training simulator (`src/trainsim.c`, songs 20-22).

## 11.3 Open: speed

With music the ThumbyColor draws 19 pictures a second (log of 2026-12-27;
the cap is 25) and makes 9.3 to 9.7 of the 10 turns. The builds without
any sound reached 24, at 300 MHz instead of 250.

- Not known: how much of it is the music. Fly the same mission with
  `Music: off` and compare the `WC rate` lines.
- Not measured: a fight with six ships or a capital ship close by.
- The worst picture takes 240 to 250 ms. What it does is not known;
  loading sprites and starting a song are the candidates.

## 11.4 Open: checks nobody has made

- **Secret Missions 1 and 2 on a device.** No log of them exists. On the
  PC all their missions fly and all their conversations run.
- **A campaign from the first to the last mission**, with one of the
  endings. The tests take the missions one by one; no complete run is
  known.
- **Whether missions can be won.** `wc1_check.py` proves that they run.
  Its simple pilot dies in most of them.
- **Register log** of the music driver against wc1-re's for all 41 songs
  (10.3). Six songs were compared by level and spectrum.

## 11.5 Risks

| Risk | Why it matters | What to do |
|------|----------------|------------|
| RAM in flight | 27 KB are free with music (12.1). The radio with its portraits, and the planets, come on top | draw through the frame cache, read lines by `seek`; 12.6 lists the levers |
| Picture rate | 19 of 25 (11.3) | measure before and after every package that draws or runs in flight |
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
