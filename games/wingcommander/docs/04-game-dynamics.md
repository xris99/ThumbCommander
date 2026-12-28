# 4. How the game works

This chapter describes the game as the port runs it, and names the
wc1-re function behind each rule. Numbers that matter are in the code;
the aim here is the structure, so you know where a behaviour lives
before you change it.

## 4.1 The outer loop (MainGame.py)

```
Origin FX intro -> title -> main menu (continue / new campaign / options / exit)
  loop:
    carrier menu:  briefing | rec room | kill board | service record | options | save and exit
    briefing -> hangar, deck, launch -> flight
      landed:   fly-off, landing -> debriefing
      ejected:  ejection -> a text page
      both:     -> (funeral of the wingman) -> mission report
                -> ("Meanwhile..." after a series) -> (ending)
      dead:     death, own funeral -> carrier menu
```

A dead pilot's mission does not count and can be flown again, and so can
one that ends stranded in space (ejected with the carrier lost). Medals,
promotions and transfers use text pages by design; so do the kill board and
service record. Endings are also text pages while their scenes remain open
(D). In the original these are scenes (chapters 6 and 11).

`campaign.State` is the saved game (`wc_save.json`): campaign, series,
mission, ship, rank, kills, medals, badges, score, wingman deaths and
kill counts. One save slot.

## 4.2 Campaign structure (campaign.py)

A campaign is a tree of **series** (star systems). A series has 2-4
missions. After the last mission of a series, the summed mission score
is compared with the series' required score: at or above it you move
to the *win* series, below it to the *lose* series, each with a ship
assignment (`UpdateSeries`, wc1-re `src/gameflow.c`). Series 12 and 13
are the two endings.

After every mission (`PostMission` + `UpdateSeries` ->
`campaign.post_mission`):

- kills and missions flown update badges; every fifth kill and every
  mission flown with a full score add a promotion point; you are
  promoted when a random 0-5 plus the points exceeds 7; ejecting
  costs a point (and the first ejection earns the Golden Sun);
- the mission's medal is awarded if the medal score reaches the value
  in `CAMP.00x` (losing your wingman lowers the score used);
- wingmen who died stay dead: conversation branches test for it, and the
  bar does not offer them any more (`Game.bar_menu`, `State.alive`). In
  Secret Missions 2 Doomsday and Jazz fly in the places of Paladin and
  Bossman, and their deaths are noted there.

From here on `State.series` and `State.mission` name the *next* mission,
and after the last one the series is -1. The debriefing and the funeral
still belong to the one just flown: they take it from the `Mission`
(`place`) or from the `Outcome`, never from the state.

Mission score is the sum of the per-objective scores of the objectives
achieved (16 score bytes per mission in `CAMP.00x`), computed by
`World.players_score` from the objective flags that
`cleanup_objectives` settles when the flight ends.

## 4.3 A mission as data

A mission (2.6) is 16 nav points, 16 objectives and 32 ships.
The ships are not all present at once: each nav point lists up to ten
ship records that exist *there*.

- **Action sphere** (`set_up_action_sphere`, wc1-re `src/mission.c`):
  arriving at a nav point removes every ship that belongs to another
  sphere, creates this sphere's ships (`init_ship`), places wingmen in
  formation (`set_formation_position`) and arms the nav point's
  triggers. A trigger changes the type of another nav point, which is
  how "the next wave is now allowed" is expressed.
- **Waves** (`set_up_next_wave`): the nav records after an active
  sphere can hold further ship lists. When no Kilrathi are left and
  the next wave record is armed, its ships jump in 5,000-10,000 units
  around the player.
- **Objectives** have a type (reach a nav point, destroy a ship,
  protect a ship, return home) and an index. `track_objectives` marks
  them during flight; `cleanup_objectives` decides success for the
  "protect" kinds at the end.
- **Ship records** give type, side, AI rating (which pilot table to
  use), mission type (patrol, escort, strike, defend, wingman, ...),
  leader and formation, and for named pilots the roster index.

## 4.4 Conventions of the simulation (wcmath.py, world.py)

| | |
|---|---|
| Game turn | 1/10 s by the clock (`flight.TURN_MS`, option "Speed"), independent of the picture rate - see 4.4.1 |
| Position | integers with 8 fractional bits (24.8), three per object |
| Axes | x right, **y down**, z forward: a positive y is the lower half of the picture. What the original names "up" points to a ship's belly |
| Orientation | a 3x3 matrix, `array('i')` of nine with 14 fractional bits; rows = right, up, forward. Make one with `wcmath.matrix()`, never as a list: the assembler functions read its memory (the PC reports a list as an error) |
| Angles | whole degrees; the sine table is indexed by degree |
| Rotation | applied as pitch, yaw, roll steps in degrees per turn (`rotate_object`) |
| Objects | 44 slots: 0-9 are ships (0 = the player), 10-43 bolts, missiles, explosions, debris, rocks, mines. `World.live` lists the used ones in order; only `set_objects_data` and `remove` change `cls` between used and unused, and they keep the list |
| Random | `rnd(n)` / `rndle(n)` mirror the original's `RandomWord` helpers |

`Obj` carries every per-object property; names follow the original
arrays (`aeShipMissionType` -> `mtype`, `acShipRating` -> `rating`).
Only the ten ship slots are full `Obj` instances. Slots 10-43 are
`Lite` objects that own just the fields a bolt or an explosion
changes and read the rest as class defaults - a RAM measure with one
rule attached (12.3).

### 4.4.1 Time: turns by the clock, pictures in between

The original has no time scaling: every number in the simulation
(speed, turn rate, gun delay, the pilots' intervals) is "per turn",
and a turn is a displayed frame. How long a turn lasts was the
machine's business in 1990 and is a setting in Kilrathi Saga (20
frames per second, adjustable 8-32, chapter 1.4). The game's own
units say what was meant [src]:

- the speed display multiplies the per-turn speed by ten to show
  km/s (`src/cockpt.c`: `speed = ((anShipSpeed[0] >> 8) * 10)`);
- the turn rates in the ship table, times ten, are the degrees per
  second printed in the manual (Hornet: 8, 9, 8 per turn; 80, 90, 80
  dps).

So the nominal rate is **10 turns per second**. At 20 a Hornet turns
180 degrees in a second and a Dralthi crosses gun range in half a
second - that is the "too fast" of the first device test.

The port separates the two rates (`flight.Flight.frame`):

| | |
|---|---|
| Turn | every `turn_ms` = `TURN_MS[speed]` = 100, 80, 67 or 50 ms (option "Speed": original, 1.25x, 1.5x, 2x; 2x is Kilrathi Saga's default). `controls()` and `World.update()` run only then |
| Picture | every frame the engine allows, up to 25 per second (`flight.PICTURES`, `display.setFPS` in `MainGame.fly`); device and PC use the same code, so both fly at the same speed. Not 30: the firmware's `time_to_next_tick()` rounds the period to whole ms while `tick()` compares with the exact period (33.33 ms), and at 30 the ThumbyColor flickered black under load - firing, enemies, long flights - at both speeds; at 25 (40 ms) it does not, with sound on or off (device test). Keep the cap at a whole number of ms |
| Between turns | `set_view(f)`, f = 0..256 = the part of a turn that has passed since the last one. The picture shows the world that far *between the last two turns*: the camera matrix `cam` is the player's matrix turned back by `rates * (256 - f) / 256` (`wcmath.unturn256`, roll then yaw then pitch, sine interpolated to 1/256 degree), the eye and every object are moved back by `velocity * (256 - f) / 256`. This is exact, not a guess: `World.move` changes a velocity first and then adds it to the position, and `rotate_object` turns by the rates the player has after the turn. Nothing in the world is changed by it |
| Buttons | presses are collected every frame (`latch`) and used at the next turn, so a tap between two turns is not lost |
| Slow device | a turn that is more than one turn late is not caught up: the game slows down, it never jumps |
| Counters | everything that counts time counts turns (`w.tick`, message time, blink). Do not count pictures |

`flight.PACE = False` gives the old behaviour, a turn per call of
`frame()`; the test tools set it so that their results do not depend
on the speed of the PC. After a flight the log has one line,
`WC rate pictures/s 19.3 turns/s 9.7 slow 1886 worst 248ms sound 1 music 1`;
if the second number is below the chosen rate, the device does not manage
a turn in `turn_ms`. `slow` counts frames over 50 ms, `worst` is the
longest frame, pauses not counted. (This one is from the device, a flight
with music; 11.3 says what is known about the speed.)

Why back and not ahead: the first version carried the view *forward*
by the current rates and velocities. Every change of a rate (the stick
eases in and out over three turns) or of a course (an enemy curving)
made the next real turn land behind the guess, and objects jumped
forward and back by a pixel or more - visible on the PC as a stutter
while turning. Stepping back between two real states cannot overshoot.
Measured over the same sortie with irregular frame times: screen
reversals of 2 pixels or more went from 222 to 13 (the rest are real
changes of direction by the test pilot), and a steady turn has none.
The cost is that a turn is completely on screen one turn (100 ms)
after it was computed; it starts to show at once.

Culling for big objects: an object is skipped when its centre is
outside the view cone *and* it is small for its distance
(`radius * 3 < dist`), and the off-screen margin grows with its
projected size (`100 + FX * radius / vz`). Before, a carrier alongside
vanished while its hull still filled half the picture.

### 4.4.2 Space dust, stars and planets (`sky.py`)

Ported behaviour of `update_star_field` and `start_dust` (wc1-re
`src/spc.c`) and the dust limits of `src/geom.c` [src]; the specks are
drawn as plain pixels, not the original's sprites.

- **Dust**: 15 specks standing still in space. Once per turn, a speck
  that is behind the ship, outside the view, nearer than the ship's
  radius or further than 1400 units is placed ahead again with chance
  2/8: forward distance `2 * (rand(0, v) + radius) + rand(0, 350)` with
  `v` = ten turns of forward speed (`rand(0, 40) + radius` when flying
  backwards), sideways and up by ten turns of the ship's sideways motion
  plus up to half the distance at random. The ship flies through them.
  Each is drawn as a line from where it was half a turn ago to where it
  is (so the streak grows with speed), brighter and 2 x 2 when near.
- **Stars**: 26 directions (no parallax). A star that leaves the view is
  put back, in the same turn, just beyond the edge the view turns
  towards - between the edge and one turn's rotation past it - at a
  random angle inside the view on the other axis, and left alone until
  it has come in (given up after 12 turns). The original uses 45 degrees
  and a 1-in-8 chance per turn; with that the field emptied while
  turning at this screen size (measured: 25 stars straight ahead, 5 to 9
  while turning; now 17 to 21).
- **Planets, suns and nebulae**: `load_planets` seeks to the current
  series' 32-byte record in section 0 of `camp<C>.wc` and keeps four
  directions plus their frame numbers. Picture 0-10 selects
  `PLANETS.VGA` section 1-11; picture 12 onward selects `PLANETS1.VGA`
  section 0 onward in the combined `planets.wcs` (the original
  `init_constellation`, 2.7 [data]). The directions have no parallax;
  the projection uses the same view cone as the other objects, and the
  pictures are drawn before stars, dust and ships. A missing set leaves
  the existing star/dust view unchanged.
- **Cost**: `sky.mpy` is 6,297 bytes with planets (5.2 KB before); per
  picture two projections per speck and one per star, plus at most four
  planet projections. The direction/frame array is allocated
  only in a flight that loads the set. The 27 frames occupy one sprite
  table and at most four existing 640-byte cache slots; there is no new
  pixel buffer. The added device RAM and picture cost still need a log.

## 4.5 One game turn (World.update = Update_3Space)

```
for every object:
    explosions age and disappear
    house_keep      lifetimes, afterburner fuel, gun cooling, dying ships
    collide         bolts and missiles against solids, ships against ships and rocks
    rotate_object   apply this turn's pitch / yaw / roll
    brain.think     AI ships and missiles decide (not the player)
    rotate_object_to_goal   work off the AI's turn goals at the ship's turn rates
    gun energy recharges (faster when shields are full)
for every object:
    move            accelerate towards the set speed, add velocity to position
    replenish_shields, burn fuel
every 10 turns:
    track_objectives; if no enemy is left, set_up_next_wave
hazard_turn         rocks and mines while the player is near a field
```

The player's inputs are applied by `flight.controls` before the turn
(rotation rates, set speed, afterburner, firing).

**Movement** (`move` = `accelerate_and_move_object`): each ship has a
set speed and a current speed that approaches it by the type's
acceleration; velocity is speed along the forward axis, except while
drifting (afterburner cut, "kill engines" manoeuvres), when the old
velocity persists.

**Guns** (`fire_guns` -> `fire_weapon`): each gun hardpoint fires a
bolt object if the ship has energy and the type's refire delay has
passed; bolts converge at the target's range, live a fixed number of
turns and lose damage with distance. **Missiles** are objects with
their own small brain (`Brain.missile`): dumbfire flies straight;
the guided kinds turn towards their target at the missile type's turn
rate; a heat-seeker gives up when the target leaves a 70-degree cone;
friend-or-foe picks the nearest ship of the other side by itself.

**Damage** (`inflict_damage`, wc1-re `src/ship.c`):

1. the blow's direction against the ship's forward axis picks the
   front or rear **shield**; the shield absorbs what it has;
2. what is left hits the **armour** of one of four sides (front, rear,
   left, right, chosen by the direction against the right axis);
3. what is left after armour is **internal damage**: for AI ships a
   table of systems that can fail (`internal_damage`), for the player
   the original's separate table (`your_internal_damage`, with the
   `PLAYER_DAMAGE_SYSTEMS` rows) that breaks guns, shields, engine, power
   plant and tanks, and can wound the pilot (`pilot_hit`, four hits kill).
   Damage to the ejection system, targeting, autopilot, computer and radio
   is only reported by design (11.1); functional malfunctions and cockpit
   damage art are not planned;
4. a ship whose core is gone starts dying (`SM_DYING`), tumbles, then
   `explode` spawns the explosion, a shock wave that damages neighbours,
   and scores the kill (`score_for_kill`). Eight turns later the wreck
   goes and seven pieces of it tumble on for 40 turns (`wreckage` =
   `Create_explosion_debris`; its eight specks of dust are left out).
   When all object slots are taken, a shot replaces a piece of wreckage.

**Explosions** (`animate`, `EXPLOSION_ANIM` = `animate_shape`, `spc.c`,
with the tables of `objdata.c`): one entry a turn, either the next frame
or "grow by 6/64". The fireball of a fighter starts at the scale of the
ship (`ShipExplosion`: type scale x ship scale / 256) and swells to three
and a half times that in 20 turns.

Shields recharge over time (`replenish_shields`); armour does not.

A **killing blow** (`explode`) does not always kill: pilots with a name,
your wingmen and the Kilrathi aces, survive every other one. You never do.
In wc1-re the test reads `RATING_ACE_ICEMAN`, but a rating is the pilot's
number less 5, so its 8 is pilot 13, the player (`RATING_PLAYER`).

**Collisions** (`collide`): the original tests positions once per
turn, so fast bolts can pass through thin targets. The port uses a
swept test along the turn's path. Ships that touch `bump` each other: they exchange
velocity and both take damage that grows with the square of the
closing speed (capped).

## 4.6 Pilots (ai.py)

A pilot does not think every turn: `anPilotTurnInterval` gives each
skill level a period. `Brain.think` dispatches on object class:
missile, capital ship, or fighter (`ship`).

A fighter's turn:

1. **Avoid collisions** (`prevent_collision`): if something is on the
   flight path within a distance scaled by closing speed, steer away.
   This runs every turn in the port (the original runs it at the
   pilot's interval), which was needed to stop AI ships from ramming.
2. **Follow the mission type**: `patrol` (fly the nav route, engage
   what is found), `wingman` (hold formation with the leader, obey
   radio orders, break to attack), `defend` / `strike` (go to the
   assigned ship), `run_away`, `reach_warp`, `coming_home`.
3. **When engaged, classify the situation**
   (`intelligence_events`, wc1-re `src/smart.c`) into an event:

   | Event | Situation |
   |-------|-----------|
   | 0 | ordinary engagement |
   | 1 | target nearly stopped |
   | 2 | target far away |
   | 3 | enemy behind me, close |
   | 4 | head-on pass |
   | 5 | I am on the target's tail |
   | 6 | missile chasing me |
   | 7 | just took a hit (cool-down) |
   | 8 | never produced by the classifier; the tables have the row |

   Each event moves **stress** (`handle_stress`): threatening events
   add the pilot's aggression value (a missile adds twice), being on
   the enemy's tail subtracts it, quiet moments subtract the recovery
   value; the ship's damage state shifts and caps the result.
4. **Pick a manoeuvre** (`process_maneuver_node` ->
   `pick_regular_maneuver`): a table per pilot - 13 named pilots, 5
   Kilrathi skill levels - with nine event rows; each row holds three
   (threshold, manoeuvre A, manoeuvre B) entries chosen by stress and
   chance. This table is why Maniac flies differently from Iceman.
5. **Run one step of the manoeuvre** (`perform_maneuver`, wc1-re
   `src/fl.c`): scripts such as tight loop, hard brake, sit-and-spin,
   burnout, fish hook, split, roll-over, kick-stop. A script sets turn
   goals in degrees, a set speed, and afterburner or drift flags, and
   says when it is complete.
6. **Fire** (`fire_when_ready` -> `fire`): when the target sits
   inside the aiming cone and range. Wingmen hold fire while the
   player is in their line of fire - except Maniac.

Capital ships (`capital`) follow their route and fire turrets at
enemies in range. In the port turret fire ignores ships of the same
side.

## 4.7 The view (flight.py, wcgfx.py)

- Camera = the player's orientation matrix. An object's position is
  transformed into camera space (`wcmath.to_frame`), projected with a
  focal length of half the picture width, and drawn back to front.
- **Sprite choice** (`right_shape` = `get_right_shape`, wc1-re
  `src/geom.c`): the direction from which the camera sees the ship, in
  the ship's own frame, is quantised to 62 directions; tables map each
  direction to one of 37 stored views plus a mirror flag.
- **Sprite size**: `type scale * 160 / (distance - radius)`; the
  sprite is also rotated by the roll difference between ship and
  camera. There is one copy of it, `wcmath.right_shape`, for the flight,
  the title and the ejection. It only fits a screen whose y grows
  downwards like the world's: until December 2026 the port drew y
  upwards, which showed the belly of a ship seen from above and turned
  its nose the wrong way, the more the further it was from the middle of
  the picture. `tool/wc1_check.py` measures it: the share of sprites that
  point where the ship is heading. `wcgfx.blit_rs` is the rotate-and-scale blitter.
- **Drawing** (`flight.draw_space`): at every turn the places and
  velocities of all objects go into one table. `wcgfx.objects` projects
  them for each picture, drops what is not in sight and sorts the rest by
  distance; `size` and `place` set up one picture each. All of it is in
  `wcasm.py`, and `wcgfx.py` explains the table. Rocks tumble in 4 phases,
  because the frame cache holds no more of them.
- What is outside the 128x96 picture, the messages and the two bars, is
  drawn with the turns. A radio line therefore appears with a turn, not
  between two.
- The cockpit is a 128x96 indexed overlay with a see-through window;
  radar, shield / armour display, target display, the pilot's hand on the
  stick (6.2) and the text line are drawn on top. Speeds, energy, fuel and missile count moved from the
  cockpit art into the two 16-row bars.

## 4.8 Controls and the flight computer

D-pad pitch / yaw; A guns; B tap missile; B + Up next target; B + Down
autopilot; B + Left / Right roll; RB / LB speed; B + LB afterburner;
B + RB eject; MENU opens the flight computer (autopilot, nav map,
communications, guns, missiles, cockpit on / off, music on / off, eject,
abort). These are the defaults: `wckeys.py` holds the map, `options.py`
edits it, `keymap.json` keeps it.

Autopilot (`autopilot_ok`, `autopilot`) is refused with enemies or
hazards nearby; otherwise it takes the flight to a short way out from the
next objective, pointing at it. The original plays an outside-view fly-by
here (`auto_pilot_sequence`, `src/auto.c`).

**Ambushes.** The journey goes in steps of 500 units (`travel`), and every
nav point on the way sets up its action sphere (`check_sphere`). The
flight stops where Kilrathi are within 10000 units or a field of asteroids
or mines begins, and says so: "Autopilot stopped: enemies ahead". Many
nav points are on no list the player sees and exist only for this: 66 legs
in about 40 of the 76 missions pass one. After the fight, or on the far
side of the field, the autopilot goes on. A field belongs to its nav point:
`set_up_action_sphere` drops the old fields and `init_ship` registers those
of the new point (`mission.c:611-618`).

Until December 2026 the autopilot went straight to the destination, so
these points were never entered. `tool/wc1_check.py` now tests three of
them.

**Transports.** Some ships do more than fight; the mission data says so in
the mission type (`ship_state`: 1 home, 2 jumped, 3 destroyed):

- *Go to a jump point* (type 6, the Drayman of the second mission):
  `ai.reach_warp` follows the nav points of the route, waits at its jump
  point, goes once the player looks at it (at the latest after 18 seconds),
  accelerates and jumps with a flash (`jump_flash`), shrinking away. A
  player with orders to escort it gets a nav point only when the transport
  is there ("Wait for Drayman"), and the autopilot takes it along.
- *Arrive from jump space* (type 7): the ship is there but unseen
  (`C_FUTURION`) until the player is near and looks that way, or after 100
  seconds (`futurion`, `arrive`). A friendly one then flies home with him.
- A ship of the player's flight that is also in the list of a nav point
  waits there (`Mission.sphere_of`); it does not start at the carrier.

Until December 2026 the port read the state of a ship from byte 36 of its
record instead of 38. Six missions have another value there, and their
transports counted as gone before the flight began. `tool/wc1_check.py`
now flies the escort of the second mission.

A flight ends with one of: landed (`R_LANDED` = 1), ejected (2), dead
(4), aborted (5).

### 4.8.1 Training simulator (training.py)

The Rec Room offers the simulator. Selecting an enemy starts at that
`MODULE.000` slot and continues through slot 3; the four slots contain the
1/2/3/4-enemy waves. `Arcade` keeps score, wave, time and bonus state
outside the campaign save. Player kills add the original score times ten,
and a completed wave awards its bonus before the next wave or mission.
The timer and bonus countdown use six original time units per game turn.
A non-landing run calls `Flight.game_over`: it creates the player's
explosion, runs the 80-frame external-camera pullback, draws the scaled
`Game Over` title after frame 20, and plays track 22 before the score page.

Simulator flights use `ck4.wc`, skip campaign planets, navigation,
autopilot, ejection and enemy rout, and never call `post_mission` or save
the campaign. Track 20 loops, track 21 announces a wave and track 22
plays game over. High scores are saved in `wc_save.json` under
`simulator_high_scores` with the fixed `MAVERIK` name; no name entry is
shown. Campaign saves preserve that key.

## 4.9 Conversations (talk.py)

`Talk.run(title, packet, which)` walks the 13-byte records of a scene.
For each record it evaluates the branch tests (`ParseTests`, codes
1-38: objective achieved, kills at least N, wingman alive, rank,
medal awarded, ...), and either jumps to another record or shows the
line: tokens expanded (`AddPCName`), text in the record's colour,
speaker name taken from the text colour, which is the number of the
speaker. The shot decides the picture: a talking head with moving lips and
eyes, a room (`roomseq.py`), or the nav map with the point in question
marked. A line ends by itself. Chapter 5 has all of it.

## 4.10 What is simplified, and where the original is

The letters are the packages of chapter 11.

| Port | Original | wc1-re |
|------|----------|--------|
| missiles track without waiting (B) | lock-on time, lock tone, heat vs image lock | `src/cockpt.c decrement_lock_time` |
| own systems: damage to ejection system, targeting, autopilot, computer and radio has no effect, a damaged power plant does not slow the recharging; shown as text and bars (implemented differently on purpose) | instruments fail at random, the ejection can fail; cockpit damage art, list of damaged systems | `src/cockpt.c malf`, `src/ship.c`, `src/damage.c` |
| autopilot: no picture of the journey; stops with enemies within 10000 (J) | fly-by camera, formation shots; stops with enemies within 16000 or any other ship within 4000 | `src/auto.c` |
| landing: fly into the carrier with clearance, from any side (J) | approach from the front, on request | `src/targ.c` |
| asteroid / mine fields: registered with their nav point (radius = speed + 3000, at most seven), activated by proximity (radius + 4300), initial count three plus the field ship's density, one spawn attempt per turn likelier the faster the player flies (215 vs speed + 30), cap 20; rocks still spawned in front of the player, drifting +-3, recycled past 4300 (remaining J) | rocks aimed ahead by travel time, Kilrathi nearby freezing the rocks, mines closing at 20 | `src/winmain.c`, `src/mission.c` |
| ships with orders to escort, defend or strike: one routine for the first two, simple rules (J) | separate state machines | `src/brains.c escort_mission`, `strike_mission`, `defend_mission` |
| capital ships hold course and work their turrets (J) | they circle their nav point, warships slow down to fire, tankers speed up and turn on an attacker, the Kilrathi base rotates | `src/brains.c capital_ship_intelligence` |
| Kilrathi aces: ordinary pilots with the ace tables (A, J) | named, taunt, tracked across missions | `src/comm.c`, `src/mission.c` |
| radio: 4 orders, stock replies (A) | full menus, taunts, all 11 message kinds | chapter 7 |
| one camera, cockpit front (J) | left / right / rear views, chase, missile camera | `src/view.c` |
| difficulty untuned: the test bot dies in most missions it does not win quickly (J) | - | - |
| one saved game (implemented differently on purpose) | eight, the bunks of the barracks | `src/barracks.c` |
| training simulator: persistent high score in `wc_save.json` under the fixed MAVERIK name, without name entry | random high-score table and name entry | `src/trainsim.c` |
| Secret Missions 2, four missions in a Dralthi: no cockpit, most scenes missing, no disguise (I) | the Kilrathi ignore the ship until its guns hit one of theirs | `src/port/game/campaign.c` |

## 4.11 Checks

- `tool/wc1_selfplay.py [--seed N]` drives the real buttons from the
  intro through briefing, a full sortie, landing and the save, then plays
  death, ejection, funeral and one "Meanwhile" scene, and writes
  screenshots to `build/wc1_selfplay/`. Seeds 1-3 pass.
- `tool/wc1_check.py -v` loads and flies every mission of every
  converted campaign with a simple bot: 76 missions, no crash. It
  proves that data loads and the simulation survives, not that a
  mission is winnable. It also tests the direction of the ship pictures,
  an escort, three ambushes, the rules of the flight music, that every
  conversation runs to its end without a key, that every star system
   selects valid planet frames and the planet pass reuses the fixed cache,
   all four training-simulator missions complete their wave transitions,
   the simulator score survives simulator and campaign save/reload under
   MAVERIK, and asteroid fields start with three plus their density and
   clear on exit, that `flight.py` and `ai.py` hold the same numbers as
   `world.py`, that `World.live` lists the used slots,
   that each wingman is buried with his own words after the debriefing of
  the mission he died in, who is offered in the bar, and who survives a
  killing blow.

Neither can see speed, memory or how it sounds. Those need a device; its
log lines are explained in 4.4.1 and 12.5.
