# 12. Memory on the device

RAM is the tightest resource of this port. The first run on a real
ThumbyColor ended in `MemoryError` at launch; this chapter records
what the game needs now, what was learned on the way, how the heap is
budgeted, and what to do when a new feature needs room.

## 12.1 The numbers from a real device

**Now** (device log of 2026-12-27, two sorties of one run, all with sound
and flight music; free heap after a collection):

| Line | First sortie | Second | What the step is |
|------|-------------|--------|------------------|
| launch | 140,384 | 137,072 | the launch scenes are gone, the cockpit's 12 KB are claimed, nothing of the flight is loaded |
| flight | 47,904 | 47,248 | the flight's code, the world, the pilots |
| music and effects | 27,488 | 27,152 | the player: **what is left while flying** |
| landed | 76,592 | 76,576 | code and objects of the flight are gone, the world is still there for the score |

Without flight music some 8 KB more are free. Switching the cockpit off
frees nothing, its buffer is claimed all the same (12.6).
What follows is how it came to this. The older numbers are of builds that
held other things in memory; they are kept for their lessons.

**The first build** died at launch. Its log (figures taken without
collecting first, so they include garbage):

| Moment | Free heap (bytes) |
|--------|-------------------|
| engine audio and cutscene helpers loaded | 187,376 |
| game modules for the menus loaded, tables read | 88,672 |
| crash while allocating the third pool of the frame cache | 43,600 |

It failed asking for 8,000 contiguous bytes while 43 KB were free in
total: the heap was **fragmented**, and the margin was small as well.

**The clean build** was the first that flew. Its `WC mem` lines, each taken after a collection, on the same
device:

| Line | Free heap | Cost of the step | What the step is |
|------|-----------|------------------|------------------|
| start | 230,768 | | the engine is up; `MainGame` and `wcdata` are loaded |
| buffers | 188,512 | 42,256 | frame cache and cockpit buffer |
| code | 126,096 | 62,416 | `ui`, `wcgfx`, `flight`, `world`, `ai`, `wcmath` (53,929 bytes as `.mpy` files: loaded code takes about 1.16 times its file size) |
| ready | 96,896 | 29,200 | ship and AI tables, two fonts, palette, sound handles |
| launch | 87,776 | 9,120 | `campaign` module, saved game, campaign and mission records; the briefing is already released |
| flight | 63,360 | 24,416 | the world (44 objects), the pilot AI, sprite set tables |
| landed | 64,896 | | the `Flight` object is gone; the world is still held for scoring |
| launch (second sortie) | 87,744 | | 32 bytes below the first: nothing leaks between flights |
| flight (second sortie) | 63,456 | | |

Two `launch` lines 32 bytes apart: nothing leaks between flights.

The same build then died at the title on a second ThumbyColor. That
device runs its engine some 11 KB heavier, so its lines read `start`
222,864, `buffers` 180,608, `code` 114,752, `ready` 85,408, and when
the title built its own world only 17,136 bytes were left. The
allocation that failed was a fresh `wcdata.Ai()` reading `ai.wc`:
2,560 rounded bytes asked for inside `titleseq._title_world`. The file is 2,319 bytes in the current assets -
that log ran a stale conversion - but the shape stands: the cinematic
needs some 70 KB, its module and tables, its own AI tables, a
44-object world, and 47 KB of the missing room was held by the flight
window, which a title does not use: the loaded `flight` and `ai`
modules (some 30 KB of code) and the pilot tables `Game` had read at
start-up. The fix, in 12.2 step 2: the flight and AI code leaves
before the cinematic's tables arrive and returns lazily at launch -
and it is still the plan. What the release was counted on never
showed when the modules stayed boot-claimed: the pop gave back the
modules' objects only, some 2 KB - not the 30 KB of code (fact 1).

The build that let the flight code go cleared the title and died at
the first briefing: 39,552 left uncollected when it failed. The
request was this mission's briefing packet, 9,883 bytes read whole by
`wcdata.briefing_packet`: re-importing the flight code right after
the cinematic had landed it inside the heap the title had cut up, so
the menus stayed too fragmented for the packet to find one piece wide
enough. The release now spans the whole flight-free stretch -
menus, briefings, cut scenes - and the code comes back at launch,
where `launch` is high again by the room it was owed (12.2 step 4).

The build that carried the briefing fix cleared the title on that
device and died at the talking head of the first briefing: about 51
KB left uncollected when it failed. The ask was 7,936 bytes inside
`wcdata.Head` reading a face's file: head files run 13.4 to 18 KB and
`load` hands back one block of their size - the same
class of ask as the packet's: a file-sized block the heap, chopped by
the title's landing and the flight's leftovers, had in no one piece.
This is the failure the phase-owned plan exists to answer: before the
conversation imports, everything a flight or cutscene held is popped
and collected (`Game.talk`), so the head's ask lands in room
that is all its own.

The restored build, on the device (2026-11-27): `start` 223,104,
`buffers` 193,184 - the frame cache, 29,920, the one standing
reservation; `code` 190,512, a step of 2,672 because the boot holds
only `ui` and `wcgfx` - the flight code is not claimed until launch
(12.2 step 2), so the boot is some 60 KB lighter than the table's
clean build; `ready` 161,120 - the tables step, 29,392, the same
size as the clean build's; `pop` 156,352; `title` 52,192 - the
cinematic's landing, some 104,160: `titleseq` and the world and math
it pulls together with the 14,336-byte canvas claimed on the fresh
heap. The title's own steps print `preworld` 51,088 and `font`
28,128. The intro and the title ran through clean - the first device
run ever to clear the whole opening. The build then died at the
**third** talking head of the first briefing: `MemoryError:
allocating 15,360 bytes` in `talk.load_face` through `wcdata.load`,
`FREE 66,336` taken without collecting. The shape is facts 1 and 3
together: the dropped faces' blocks were dead but not freed -
MicroPython returns them only at a sweep - so their some 30 KB sat
inside the free total, and no piece was wide enough for the next
face. The fix, in 12.2 step 3: `load_face` collects the moment it
drops a face, so exactly one head's block is ever live and the hole
the previous face leaves is re-made before the ask.

The build with the one-face rule cleared the heads and the launch
scenes on the same device and died in the **flight's construction**:
`launch` 44,144, then `MemoryError: allocating 12,308 bytes` at
`flight.load_cockpit` inside `Game.fly`, `FREE 19,920` taken without
collecting. The arithmetic names the thief: 44,144 minus 19,920 is
24,224 - the whole flight build, the same figure the clean table pays
at its `flight` line - so at the `launch` line the flight had already
been paid for before it was asked for. The clean build read 87,776 at
`launch`; this one read 43,632 less because the flight's code was
already resident when the launch scenes ran: `launchseq` imported
`sky`, `flight` and `world` with its own module, so the launch
scenes' `import scramble, launchseq` landed the flight's some 36 KB
with them (fact 1) before `Game.fly` ever got to claim that code where
the room is, and `scramble`'s 12,288-byte frame scratch rode through
the launch held in its module's globals. The cockpit's 12,308-byte
ask then landed in a hole no wider. The fix is the same discipline one
link deeper: the launch scenes' modules leave by name and pop before
the flight is built (`Game.mission`, `Game.fly`), `launchseq`
imports the sky and the flight code only for its 3-D approach and
guards the ask (`launchseq._approach`), the flight lets its own code
go again at the flight's end so every post-flight scene re-claims it
in a guarded import, and a cockpit ask that
finds no hole gives the flight the full-screen view instead of ending
the game (`Flight.load_cockpit`).

The build that carried the flight fix cleared the flight on the same
device - `launch` 133,344, the launch room entire again (some 89 KB
returned by the release), a launch-to-flight step of 91,984 landing
the flight's code, its construction and the cockpit's 12,308,
`flight` 41,360 free while flying, `landed` 72,400 as the flight's
objects go back - and died at the **ejection's chase**:
`MemoryError: allocating 1,488 bytes` inside `ejectseq._dirv`
through `ejectseq.eject` and `_chase`, `FREE 6,400` taken without
collecting. The same disease one scene later, named by the same
arithmetic: 72,400 minus 6,400 is 66,000 - what `import ejectseq`
had claimed by landing its module-top imports: `ejectseq` itself
some 8.5 KB, `scramble` and its 12,288-byte scratch 22.2, `sky`
5.9, `flight` 15.2, `ai` 14.8. The room the flight had released was
spoken for before the scene drew its first picture, and the
direction bases' ask found no piece in what was left (fact 3). The
chase never needed the flight module: its projection is mirrored in its
own code - it
had borrowed only the flight's two focal lengths, two colours, its
explosion sets and its truncating divide. The fix is step 2's rule
one scene deeper: those numbers and `_tdiv` stand mirrored in
`ejectseq.py`; the scene imports what it draws with inside,
for itself - `scramble` in `eject` and `sky` in `_chase` - every ask
guarded, no room and the scene plays its simpler path instead of ending
the game: no seat scene, a chase without stars, a chase
skipped when the bases find no hole, the chase's sort
tuples swept one pass wide by a `collect()` in its loop. The flight itself was already gone when the scene
started: `fly` had released the `Flight` instance with its sprite
sets, the cockpit, the star field and the code; what stays is the
`World` the chase reads the ship from and the campaign scores with, gone
after `post_mission`. `mission` now checks `sys.modules` before popping
`scramble` after the scene - if the guarded import never fitted
there is nothing to pop. The
device's rate line printed that run: 15.1 pictures a second, 6.2
turns, worst 79 ms.

**The boot-arena experiment.** One round of work - reverted on
review, 2026-11-27 - held the whole heap's big buffers in one
50,040-byte reservation claimed at start-up, carved into regions
every scene borrowed from. It failed in exactly the way it was meant
to prevent, and the device logs say so:

- **intro**: the `scramble` frame scratch asked 12,288 bytes for its
  `bytearray(VIEW_N)` with 23,552 free, none of them in one piece -
  the reservation had bought the briefing's room by eating the
  intro's headroom (fact 3).
- **title import**: the module's globals dict, resizing its hash
  table to prime 167 slots (`WHITE = 0xFFFF` in `titleseq.py`),
  asked 1,336 bytes with `FREE 18,416` taken without collecting. The
  module's 99 bytecode arrays, landed earlier in the same import,
  had carved every free run narrower than 1,336 bytes. And the pop
  before the import had returned nothing worth naming: boot-claimed
  modules are on no pop list (fact 1's second corner).
- **title playback**: the file system's own buffer for one `open` -
  1,148 bytes - asked during a sprite-set load (`titleseq._sset`
  into `wcdata.SpriteSet`) with about 13 KB free, nothing of it wide
  enough.

`__slots__` on `Lite` proved the device does not honour the
declaration (fact 2): the same 296-byte attribute-table ask came back
at the first store in `world.Lite`, the slotted class.

The experiment is gone; `bootmem.py` does not exist. The heap is
asked for real blocks again, and 12.2's plan is the one the clean
build's numbers came from - every large buffer owned by the phase
that uses it, freed whole when the phase ends, so each phase starts
with the heap whole and the medium asks - the 1,148-byte open
buffer, a table step, a file-sized read - find one piece wide enough
where they land. What survives from the experiment: these facts, the
stat-instead-of-open rule (12.4), and the deferral and pop discipline
of 12.2 step 2.

**Three facts** explain most of it:

1. **Code lives in RAM, and it comes back only when nothing holds
   it.** A `.mpy` read from the file system copies its code to the
   heap: the byte arrays, the function objects naming them, the
   module's dict holding those functions. `sys.modules.pop` plus a
   collection frees all of it - once every object of the module is
   dead. A function stays alive as long as anything holds it, and it
   holds its module's globals dict with it; so a class instantiated
   by something that outlives the pop keeps the module's dict, and
   every byte of its code, resident too. The floor build measured
   this corner: its release was owed some 30 KB and grew the room by
   some 2 KB - something still held the flight code and the release
   never came; what held it was not chased. The crash build measured
   the other corner: a device that booted straight from the intro to
   the title had never loaded `flight` or `ai` at all, so its `pop`
   released nothing and its number was only what the intro had spent.
   What the two logs teach: a boot claim never returns by pop - the
   module is not on any pop list - and it lands while the heap is
   whole, then carves the free list for everything that comes after
   (fact 3). The lever is to never claim at boot what a phase imports
   anyway: the phase's fresh import lands in one large run, and it is
   the earlier phase's release that opens the run (12.2 step 2).
2. **An instance costs RAM per attribute.** MicroPython stores
   instance attributes in a hash table of 8 bytes per slot, sized in
   steps (..., 29, 37, 47, 59, 73, 97, ...). An object with 76
   attributes takes a 97-slot table: 776 bytes, about 1 KB with its
   lists. `__slots__` does not change that in MicroPython, and the
   device was made to prove it (fact 2's log): the port declares the
   slots anyway - CPython honours them, so PC runs are exact - but
   every world object's fields are plain attributes on the device,
   and the table step is paid per instance. The lever is few
   attributes and fresh room at every phase start, not storage
   routed away (12.3).
3. **The allocator never moves a block.** Whatever is allocated late
   lands in the gaps between older blocks; a large request can fail
   although the sum of the gaps would be enough. The collector is
   mark-and-sweep: it frees dead blocks and merges them with
   neighbouring dead ones, but it never moves a live object, so
   there is no compaction to run - defragmenting by relocation is
   not a lever. What the game does get is the hole re-forming at
   every phase boundary where popped modules and phase buffers die
   whole; the lever is keeping every long-lived large block in one
   piece from the start and giving every phase buffer back whole
   (12.2 step 3).

**Sound.** `MainGame.release_engine_audio` unloads the engine's sample
and cutscene players on the device before anything else is claimed (some
11 KB; this game uses neither). The sound takes some 16 KB for good
(`wcfm`, `wcout`, their arrays, core 1's stack) and per phase some 14 KB
for music or 10 KB for effects. These are estimates from the file sizes;
the lines `WC mem music` and `WC mem effects` give the real figures.

**Music in flight** (December 2026) takes some 8 KB more than effects: the
sequencer (4 KB), the rules (1.5 KB), and the buffers for 13 tracks and an
open file (2.5 KB). `Flight.open_audio` claims all of it before the first
turn, and a song that begins later reuses it: 64 bytes of every track are
in memory, never a whole song. Below `MUSIC_ROOM` the flight has effects
only, below `AUDIO_ROOM` it is silent; both say so in the log. The driver's
viper code (10.0) costs another 2.5 KB everywhere. In return the flight
loads only the key map (`wckeys.py`) and no longer the settings screen,
4 KB.

**The first flights with music** (device log, 2026-12-27): `launch` 140,384,
`flight` 47,904, `music and effects` 27,488, `landed` 76,592; the second
sortie 137,072, 47,248, 27,152, 76,576. That is as much as the flight had in
the log of 2026-12-26 below, but 8 KB less than was estimated. The pictures
came at 19 a second (`slow` 1886 of some 4000, `worst` 248 ms), the turns
at 9.7 and 9.3. `launch` and `flight` are taken with the cockpit's 12 KB
claimed, and `landed` still has them: the stack of `Game.fly` keeps a
pointer to the buffer until it returns.

After that the funeral showed its text without the talking heads.
`Game.mission` still held the flight's world, some 20 KB of objects, and
with its name `W` the module, 25 KB of code (fact 1). With the song, the
scene, `scramble` and its scratch, `talk` and the funeral's packet about
24 KB were left in pieces when the first face asked for 15 KB. Now
`mission` lets go of both before the death scene, and before the
debriefing, and the funeral no longer claims the 8 KB for a backdrop that
it does not have. The lines `death` and `funeral` show what is free, and a
face that does not fit says so: `talk: no face N`. `tool/wc1_selfplay.py`
fails if a face is loaded while `mission` holds the world.

**The title with sound** (device log, 2026-12-26) ended in a `MemoryError`:
`pop` 147,616, `title` 34,416. Two things had taken its room. Every
closed player stayed in memory, 9 KB of code each time, because the
timer's last callbacks still referred to it (10.0). And `titleseq`
imported `scramble`, 22 KB with its scratch, only to read the letters of
the intro font; it reads that 2 KB file itself now. The title plays
without music when less than `TITLE_ROOM` is free, and starts again
without music if it runs out of memory all the same.

**The first whole run with sound** (device log, 2026-12-26): `pop`
155,520, `music` 143,104, `title` 65,200, `font` 39,856, `launch` 124,672,
`flight` 36,144, `effects` 27,344, `landed` 64,016. The cockpit was
missing: its 12 KB were claimed after the flight's code and found no hole.
The funeral then died asking for 8,522 bytes with 30,176 free in pieces.
Since then the display draws into the engine's buffer, which frees 32 KB
everywhere (6.4), `MainGame.fly` claims the cockpit's buffer first, and a
song is only loaded when `SCENE_ROOM` is free.

## 12.2 The memory plan

The top of `MainGame.py` has it in short.

1. **What stays for the whole session**, claimed at start-up while the
   heap is in one piece:
   - the frame cache, 28 KB (`CACHE`, below). Its *content* is forgotten
     at every change of phase (`CACHE.reset()`), so that no old frames ride
     into the next one;
   - the sound that core 1 uses, some 16 KB: `wcfm`, `wcout`, their arrays
     and the thread's stack;
   - tables, fonts and palette, `ui` and `wcgfx`.

   Two things are given back instead: the engine's sample and cutscene
   players, which this game does not use (`release_engine_audio`, 11 KB),
   and the display's own picture (`use_engine_buffer`, 32 KB, 6.4).
2. **Code is claimed where the room is, and let go when its scene is
   done.** `flight` and `ai` are loaded by `Game.fly`, not at start-up, and
   go when the flight ends together with `sky` and `wckeys`; so does every
   scene's module, `talk`, and the players of the menus and of the flight.
   `world` and `wcmath` stay until something pops them: the title, a
   conversation, and `Game.mission` once the score is taken. A scene module
   must not import the flight's code or `scramble` at its top, only inside
   the function that draws with it, guarded: `launchseq` and `ejectseq` did
   that once and paid for it (12.1). `training.py` follows the same rule:
   `Game.training` imports it only for the simulator and pops it afterwards.
   Its selector needs one largest-frame scratch buffer, and simulator
   flights skip the planet set and its direction array.
3. **Every other large buffer belongs to the phase that uses it**: claimed
   when that phase starts, given back whole when it ends.
   - the title's text canvas, 14,336 bytes; without it the title shows no
     text;
   - the cockpit, 12,308 bytes, claimed by `Game.fly` *before* the
     flight's code and handed to the `Flight`; without it the flight has
     the full-screen view;
   - a conversation's packet (8 KB on average, 11.6 KB at most), one face at
     a time (13.4 to 18 KB; `Talk.load_face` drops the old one and collects
     before it claims the new one), and the backdrop's 7,936 bytes, which
     the room pictures use as their canvas too. The funeral does without
     the backdrop;
   - `scramble`'s scratch, 12,288 bytes, which comes and goes with the
     module;
   - the flight's music: 64 bytes for each of 13 tracks and the open file,
     all claimed before the first turn.
4. **Every phase starts with a clean heap.** `Game.title` pops everything a
   flight or a scene may have left (`_drop_scenes`), `Game.talk` pops
   flight, pilots, world and sky, `Game.fly` pops the scenes. Before a pop
   the running function drops its own names for the module (fact 1), and
   after it comes a `collect()`.
5. **Music gives way.** A song is only loaded if enough stays free for the
   scene: `TITLE_ROOM`, `SCENE_ROOM` in `MainGame.py`, `MUSIC_ROOM` and
   `AUDIO_ROOM` in `flight.py`. Otherwise the log says so and the scene
   runs without.
6. **Collect early, but not all the time.** `gc_pace()` sets `gc.threshold`
   at flight start, so a collection runs before the heap is full of garbage
   and what stays free stays in larger pieces; the title does the same with
   a quarter of it. The threshold counts every block handed out, also those
   that come back at once, like the variables of a larger function, and in a
   flight those are more than four fifths. So it stands at twice the free
   heap; half of it, as before, meant 35 to 60 collections a second (11.3).
   MicroPython has no reference counting: what is dropped is free only
   after a collection.
7. **Code is memory too.** Compiled Python takes about 2 bytes of the heap
   for a step, viper about 5, assembler 2 to 4 for an instruction. The
   first version of the work in 11.3 was in viper and took 12 KB, more than
   the music may cost; in assembler the flight's code is no larger than
   before (estimates).

What it saved against the first version:

| Change | Saves |
|--------|-------|
| the display draws into the engine's buffer | 32 KB |
| songs read in pieces instead of held in memory | up to 45 KB of buffers |
| `world.Lite` for the 34 non-ship object slots (12.3) | about 20 KB |
| frame cache 10 x 2,112 + 3 x 8,000 = 45.1 KB -> three pools, 28.4 KB (below) | 16.7 KB |
| briefing packet and `talk` module not held during the flight | 10 to 16 KB |
| cockpit read straight into its buffer (no second copy while loading) | 12 KB of peak |
| the engine's sample player unloaded | 11 KB |
| the settings screen split from the key map | 4 KB in flight |

The savings are estimates from sizes; what is measured is the result
(12.1).

### The frame cache

`wcdata.POOLS = ((10, 640), (7, 2112), (2, 3600))`:

| Pool | Slots x bytes | Holds |
|------|---------------|-------|
| tiny | 10 x 640 | bolts, missiles, sparks, debris |
| small | 7 x 2,112 | fighters, explosions |
| big | 2 x 3,600 | capital ships |

A frame goes to the smallest pool it fits; the least recently used
slot of that pool is replaced. A frame larger than the last pool
cannot be shown, so the converter guarantees the limit:
`MAX_SHIP_PIXELS = 3600` in `tool/wc1_convert.py` stores a capital
ship coarser until its largest view fits (the Tiger's Claw at `res`
56, the Exeter at 60, four others at 70-78; all fighters stay at 80).
**The two constants belong together.** At start-up `assets_stale()`
reads the header of every ship set and shows a notice if the data on
the device was converted for a larger buffer.

Measured on the PC over all 76 missions with a frame drawn every
turn: 0.25 sprite file reads per frame on average, at most 7 in one
frame, 3 or more in 1.3 % of the frames. The earlier 45 KB layout
did worse on the same run (0.33 reads per frame, at most 13, 1.9 %),
because it had 13 slots where this one has 19: small sprites no
longer occupy fighter-sized slots. A read is a file open, seek
and read on flash - if frames stutter when many objects appear at
once, give the tiny or small pool more slots before anything else.

## 12.3 Light objects

`World.o` has 44 slots: 0-9 are ships (`world.Obj`, every field),
10-43 are bolts, missiles, explosions, debris, rocks and mines
(`world.Lite`).

A `Lite` instance owns only the fields named in `world.LITE` (plus
`i` and `m`); all other `Obj` fields exist on `Lite` as **class
attributes** holding the value `Obj.clear()` would give them. Code
that reads `ob.rating` or `ob.sh[0]` on a bolt gets the default, as
before, and no instance attribute is created. `Lite` declares
`__slots__`: CPython honours it, so the PC measures the small owned
set exactly - but the device does not honour the declaration (fact
2), so on the device every `Lite` gets its attribute table and the
296-byte step is paid per instance. What makes that step survivable
is not routed storage - it is the fresh hole at every phase boundary
(12.2 step 4): `Obj` is built inside a flight, whose room was just
made, and the title's world is built after the title's own release.
The rule that keeps the defaults honest:

> Never write a field through a `Lite` object unless it is in
> `world.LITE` and reset in `Lite.clear()`.

A write to another field would land in the instance's own table,
where `clear()` does not reset it, so the value would leak into
whatever reuses the slot. On the PC the `__slots__` declaration
refuses such a write outright; `tool/wc1_check.py` guards every write
and checks that every `Lite` default equals what a fresh `Obj` starts
with (read through `getattr`), then flies every mission. Run it after
touching `world.py` or `ai.py`.

The shield, armour and weapon lists are tuples on `Lite`, so an
accidental `ob.sh[0] = ...` on a non-ship fails loudly.

## 12.4 Rules for new code

- **A buffer above about 2 KB that a feature needs is owned by the
  phase that uses it** (12.2 step 3): claimed when the phase starts,
  after the previous phase has popped and collected, and given back
  whole when the phase ends. The frame cache and the sound's
  arrays are the only standing reservations; nothing borrows from them. Two features that never run
  at the same time may reuse a buffer by claiming it at each of their
  starts - a talking head and a flight both want about 12 to 18 KB,
  and each claims its own while the other's is gone.
- **Read into buffers** (`f.readinto(buf)`), never
  `bytearray(f.read())` - the second form needs the memory twice.
- **A probe is a `stat`, never an `open`.** `open` allocates the
  file system's own buffer - 1,148 bytes on this device - and a
  fragmented heap refused that ask with about 13 KB free in no
  piece (12.1's playback log). `wcdata.exists` stats.
  Real reads still open, and the plan is what
  keeps a wide hole ready when the ask lands.
- **Do not hold a file's contents to use a few records.** `seek` and
  read the record (`wcdata.Mission`, `SpriteSet`).
- **Drop a big object only with a collection in the same breath.**
  A dropped object gives its bytes back only at a sweep (fact 1), so
  `self.big = None` followed by `collect()` before claiming the next
  block is what makes it a hole again: `talk.load_face` does this at
  every head change, and it is the rule behind
  "after each step the memory always starts fresh" - garbage kept
  without a sweep is heap held, and fact 3 refuses the next big ask
  if the sweep left no piece wide enough.
- **A name bound in a live frame holds its module.** Before a pop,
  `del` every local name the running frame binds to the module (fact
  1) - `mission` drops `scramble` and `launchseq` before `fly` pops
  them - and release holder and held
  together: `launchseq`'s globals hold `scramble`, so popping
  `scramble` while `launchseq` is alive returns nothing.
- **A big ask that may find no hole degrades instead of raising.**
  Guard the claim where the buffer is needed and give the scene its
  simpler path when the ask fails: no cockpit but the full-screen
  view, the fly-off's deck slide without its 3-D approach, the eject
  module skipped and the pilot picked up unseen, the seat scene skipped
  when `scramble` finds no room, the chase run without stars when `sky`
  does not land and skipped when the direction bases find no hole - a degraded scene is
  still a scene; an out-of-memory ends the game.
- **Classes with many instances get few attributes.** Mind the table
  steps (fact 2). Prefer one `bytearray` or `array` for N things over
  N objects.
- **Code that runs rarely goes in its own module** and is unloaded
  after use, like `talk`: import inside the function, `del` the local
  name, `sys.modules.pop(name)`, `collect()`. A module can only be
  freed if no object of its classes is still alive (fact 1).
- **No allocation per frame in the flight loop**, as before.
- **Flight sky art adds no pixel buffer.** `planets.wcs` keeps only its
  frame table in RAM. `sky.load_planets` reads just the current 32-byte
  campaign record and lazily keeps a 32-byte direction/frame array. At
  most four frames use the existing 640-byte tiny cache pool; a missing
  set or a failed load disables only the planet pass. The added code and
  device RAM/picture cost still need measurement (11.4).

## 12.5 Reading the log

The game prints the free heap after a collection at fixed points:

```
WC mem start    after the engine, its sample player already unloaded
WC mem buffers  frame cache allocated
WC mem code     the boot list's modules loaded
WC mem ready    tables, fonts, core 1's sound; the menu's baseline
WC mem pop      the title's release done, before titleseq lands
WC mem music    the title's song loaded
WC mem title    titleseq landed: what the cinematic costs to arrive
WC mem preworld titleseq's own step: before its world is built
WC mem font     titleseq's own step: after its ship art has arrived
WC mem launch   at "Launch", after the launch scenes are popped and
                collected; the cockpit's buffer is claimed
WC mem flight   flight built, with its code
WC mem music and effects
                the flight's sound loaded: what is left while flying
                (`WC mem effects` in a flight without music)
WC mem landed   flight objects released
WC mem death    the world as well: before the death scene
WC mem funeral  the funeral's code loaded, before its conversation
```

After a flight there is a line `WC rate` (4.4.1), and when a player closes
a line `WC audio` (10.0).

Differences between consecutive lines are the cost of each step. The
number that matters is `music and effects`: it must cover the garbage of a
few frames. With 27 KB before flight sky art the device flew whole
sorties (12.1); the planet pass has no device log yet. The limits
below are not tried: roughly 20 KB would mean stutter from frequent collections, 10 KB a crash
in a busy scene [guess]. Compare the `launch` and `landed` lines of
consecutive sorties to catch a leak: between the first two, `launch` lost
3 KB in the last log, `landed` nothing.

`main.py` also prints `FREE` when the game dies. That figure is taken
without collecting, so it is a lower bound.

A `.mpy` frame of a traceback prints `line 1`: the bytecode version
the deploy emits (6) carries no line table the firmware prints, so a
crash names the chain of calls but none of its lines - `.py` frames
still show real ones. `tool/deploy.py --lines` compiles with `-b 5`
in the hope the older load path prints real lines again; whether
this firmware loads a v5 `.mpy` at all is untested, so it is a debug
build only - if the device cannot load it, `main.py` prints `ERR`
and `FREE` at the first import. v5 also costs bytes, and not evenly
(measured: `titleseq` +475, `world` +3,915 - 20 percent - while
`scramble` came out 893 smaller), so never ship it.

## 12.6 If it is still not enough

In order of effort:

1. **`-O3 -s` - already in every module of a build, and measured**
   (the deploy compiles with both, `tool/deploy.py`). `-O1` and
   `-O2` compile byte-identical to `-O0`; only `-O3` does anything:
   some 6 to 8 percent off the file (with the deploy's toolchain:
   `titleseq` 20,639 -> 18,980 bytes, `world` 21,432 -> 19,644,
   `scramble` 9,136 -> 8,541) and some 11 to 12 percent off the raw
   code that lands in RAM (measured: `titleseq` 13,488 -> 11,832
   bytes, `world` 16,701 -> 14,913, `scramble` 5,035 -> 4,441).
   What it removes is the per-scope bytecode that stores docstrings -
   nothing else can: the qstr and object tables of a `-O0` and a
   `-O3` module are byte-identical (no name, string or constant
   object is dropped), the text of a docstring never enters either
   table at any level, and this build has no asserts to drop. `-s`
   swaps the 110-character staging-path module name for the short
   file name.
2. **No cockpit, no buffer.** `Game.fly` claims the cockpit's 12,308
   bytes before it looks at the option, and the flight keeps them. Claiming
   them only when the option is on would leave 12 KB more to flights
   without a cockpit (but switching it on in flight would then depend on
   finding a hole).
3. **Fewer object slots**: `NOBJ` 44 -> 36 saves about 3 KB and caps
   the number of simultaneous bolts and debris.
4. **Split `flight.py`**: the flight computer (pause menu, nav map,
   radio menu, weapon selection) is about a seventh of the module and
   could load on demand.
5. **Split `world.py` / `ai.py` by phase**: mission setup code
   (`init_ship`, `set_up_action_sphere`, formations) versus per-turn
   code. Harder, because both are needed during a flight.
6. **Unload the flight code between flights** - done, `world` included
   (12.2).
7. **Freeze the modules into the firmware.** Frozen bytecode runs
   from flash and costs no heap at all - this alone would free about
   80 KB. It needs a custom firmware build, which is why it is last.

## 12.7 What is free for the open packages

| Package (chapter 11) | Needs (estimate) | Runs | Room there |
|---------|------------------|-----------|------------|
| radio (A) | some 3 KB of code; lines by `seek`; portraits through the frame cache | in flight | 27 KB before sky art |
| missile lock (B) | below 1 KB each | in flight | fits |
| Dralthi (I) | the same as the other ships | in flight | fits |
| other views (J) | another 12 KB picture for each, read into the cockpit's buffer | in flight | fits only if they share the buffer |
| endings (D) | module and scratch, 15 to 20 KB, like the other scenes | between flights | fits |

The intentional text-page and menu implementations need no scene module.

`landed`, 76 KB in the last log, must not drift down from sortie to
sortie; neither must `ready`.

The tables step (29 KB at `ready`) is larger than its files suggest
(types 9 KB, AI 2 KB, fonts 8 KB) and has not been looked into;
it is the first place to look for a few more KB.
