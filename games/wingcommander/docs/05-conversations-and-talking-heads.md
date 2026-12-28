# 5. Conversations and talking heads

State today: `talk.py` plays every conversation with branches, tokens,
colours and the nav map, with the talking heads of shots 20-32: head,
close-up backdrop, lip sync and eye animation driven by time. `roomseq.py`
shows the room shots of a briefing and a debriefing (5.9), `funeralseq.py`
those of the funeral (6.2). Lines go on by themselves. The medal shots,
colonel's office and bar are implemented differently on purpose as text
pages and menus (11.1), not as open room animations.

Source: `SceneDirector` and the shot functions in wc1-re
`src/screens.c`; `LoadFace`, `LongTalk`, `CloseTalk`, `CloseLook`,
`ParseMouthAnimation`, `ParseFaceAnimation` in `src/cmpgn.c`.
Inspect your data with

```bash
python3 tool/wc1_inspect.py WING talk 0 1 0             # series 1, mission 0: all five scenes
python3 tool/wc1_inspect.py WING sections TALKING.VGA
python3 tool/wc1_inspect.py WING shape TALKING.VGA 0 --png /tmp/halcyon
```

## 5.1 The director

A conversation is a list of 13-byte records (layout in 2.8). The
director runs them in order [src]:

```
for each record until shot == -2:
    shot & 0x40      -> overlay on for this record (then mask it off)
    tests != 0       -> ParseTests may redirect to another record
    talker != -2     -> nConversationCharacter = talker
    switch on shot   -> prepare the picture (load a face, draw the room, ...)
    colour changed   -> text colour = asConversationTextColours[colour]
    parse the mouth and face strings into command lists
    if the text is not empty:
        call the shot's function with (text, duration)
```

A record with shot -1 keeps the previous picture. The scene type
passed to `SceneDirector` says where we are and decides the backdrop:

| Type | Scene | Backdrop shape | Called from |
|------|-------|----------------|-------------|
| 0 | briefing | BRIEFING.VGA 0 | `LoadBriefingRoom` |
| 1 | debriefing | BRIEFING.VGA 6 | `DeBriefing` |
| 2 | bar | RECROOM.VGA 1 | `RecRoom` (`src/killbrd.c`) |
| 3 | funeral | black + stars | `funeral_sequence` |
| 4 | colonel's office | BRIEFING.VGA 7 | `Office` |
| 5 | medal ceremony | BRIEFING.VGA 10 | `AwardCampaignMedal` |
| 6 | "Meanwhile..." | none | `ShowMeanwhileTransition` |

## 5.2 Shots

How often each occurs in WC1's 2,885 records is in the last column
[data].

| Shot | Meaning | Function | Count |
|------|---------|----------|-------|
| -1 | keep the picture, new line | | 113 |
| 0 | briefing establishing shot: pilots walk in (22 frames) | `EstablishingShot` | 31 |
| 1 | briefing room long shot | `DrawBriefingLongShot` + `CloseLook` | 57 |
| 2 | colonel at the podium, lip-synced | `DrawPodiumShot` + `CloseLook` | 227 |
| 3 | "Dismissed": pilots get up | `Dismissed` | 38 |
| 4 | nav map; `abs(talker)` = objective to highlight | `UpdateMap` | 134 |
| 5 | back to the long shot | `ReturnToBriefingLongShot` | 40 |
| 6, 7, 8, 16 | medal ceremony: long shot, establishing, pinning, medal chest | `DrawMedalLongShot`, `MedalEstablish`, `PinMedal`, `DrawMedalChest` | 14 |
| 9, 12-15 | funeral long shots (12-15 with star field) | `DrawFuneralLongShot` | 12 |
| 10 | debriefing establishing shot | `DebriefingEstablishingShot` | 41 |
| 11 | debriefing long shot, colonel lip-synced | `CloseLook` | 250 |
| 17 | funeral, wingman | `funeral_wingman` | 8 |
| 20-30 | **talking head**, face = shot - 20 | `LoadFace` + `LongTalk` | 1,920 |
| 31, 32 | faces 11, 12 (Secret Missions 2 only) | `LoadFace` + `LongTalk` | - |
| 50-59 | scripted animation n = shot - 50 (only in MIDGAME scenes) | `PlaySceneAnimation` | chapter 6 |

Two thirds of all lines are talking heads. The functions of the other
shots are short, hard-coded scenes in `src/screens.c` (lines ~600-930 and
~1470-1580): each draws a backdrop frame plus a few sprites at fixed
coordinates and waits. `roomseq.py` has those of the briefing and the
debriefing.

Faces [src, data]:

| Face | Who | Lines in WC1 | | Face | Who | Lines |
|------|-----|------|-|------|-----|------|
| 0 | Colonel Halcyon | 692 | | 6 | Paladin | 118 |
| 1 | Spirit | 59 | | 7 | Maniac | 98 |
| 2 | Hunter | 117 | | 8 | Knight | 74 |
| 3 | Bossman | 92 | | 9 | the player | 275 |
| 4 | Iceman | 95 | | 10 | Shotglass (barman) | 232 |
| 5 | Angel | 68 | | 11, 12 | SM2: Doomsday, Jazz (TALKING1.VGA) | |

## 5.3 What a face is made of

`TALKING.VGA` section = face number. 21 frames [data]:

| Frame | Size (face 0) | Content | Drawn at |
|-------|---------------|---------|----------|
| 0 | 320 x 129, hot spot (0, 0) | head and shoulders; transparent around | (0, 0) |
| 1-10 | 45 x 44 | ten mouth shapes | the face's mouth origin |
| 11-20 | 95 x 30 | ten eye / brow expressions | the face's face origin |

The parts' sizes and hot spots differ per face (and can differ per
frame); always read them from the frame.

Origins `{faceX, faceY, mouthX, mouthY}` in 320x200 coordinates
(`aTalkingHeadOrigins`, `src/screens.c`) [src]:

| Face | Origins |
|------|---------|
| 0 | 161, 60, 161, 90 |
| 1 | 161, 60, 161, 87 |
| 2 | 160, 60, 159, 90 |
| 3-9 | 161, 60, 161, 90 |
| 10 | 160, 53, 160, 88 |
| 11 (SM2) | 161, 60, 160, 90 |
| 12 (SM2) | 160, 60, 160, 90 |

One displayed frame is composed by `CloseTalk(talker, mouthFrame,
faceFrame)` in this order [src]:

1. star field, if this conversation character has a window (see 5.4);
2. backdrop frame, or black;
3. head (frame 0) at (0, 0);
4. if `faceFrame > -1`: frame `faceFrame + 11` at the face origin;
5. if `mouthFrame > -1`: frame `mouthFrame + 1` at the mouth origin;
6. if the record had the 0x40 flag: `TALKING.VGA` section 11, frame
   `min(face, 1)`, at (0, 0) (155 x 129; occurs twice in WC1 [data]);
7. conversation characters 5 and 6 add frames 10 / 11 of a special
   shape.

The text is printed below the picture at y = 160, in the record's
colour.

## 5.4 The backdrop behind a head

`talker` sets the *conversation character*, which `LoadFace` turns
into a frame of the scene's backdrop shape [src]:

| Character | Backdrop frame | Stars | Seen in [data] |
|-----------|----------------|-------|----------------|
| 0 | 4 | | briefing: the colonel |
| 1 | 5 | | briefing: a pilot in the audience (the player or a wingman) |
| 2 | 0 | yes, upper part (rows 0-76) | bar: Shotglass, in front of the window |
| 3 | 1 | | bar: seat |
| 4 | 2 | | bar: seat |
| 8 | 1 | yes | briefing scenes of some missions: the colonel (16 lines) |
| 9 | 2 | | same scenes: the player (7 lines) |
| 10, 12 | 0 | | debriefing: the colonel |
| 11, 13 | 1 | | debriefing: the pilots' side (mostly the player) |
| other | none (black) | | |

All backdrop frames are 320 x 128/129 with hot spot (0, 0) [data]. So
seven backdrops cover nearly everything: two briefing, two
debriefing, three bar (plus two more briefing frames for characters
8 and 9).

The port's static pictures (`brief_128_61`, `debrief_128_61`,
`bar_128_61`) are frame 0 of BRIEFING.VGA 0 / 6 and RECROOM.VGA 0 -
the *room*, not the close-up backdrops above; they are what shows when a
room shot cannot be drawn. The close-ups are in `bdrop.wc` ('WBD1'): 128 x 62 indexed frames keyed by scene kind *
16 + conversation character, star-field frames flagged, read one
seek at a time (`wcdata.Backdrops`, 3.2).

## 5.5 Lip sync and eye animation

Each record carries two strings.

**Mouth string** (`ParseMouthAnimation`) - a rough phonetic spelling
of the line. Each character becomes one command:

- a letter `a`-`z` selects a mouth frame through this table [src]:

  ```
  a b c d e f g h i j k l m n o p q r s t u v w x y z
  0 5 4 4 1 8 4 7 0 4 4 7 5 4 2 5 6 4 4 4 3 4 6 4 4 4
  ```

- `$` selects frame 9 (closed, resting);
- decimal digits after it give the hold time in ticks (default 1);
- every other character is skipped (upper-case letters and
  punctuation occur a few times in the data and are ignored [data]).

Example: the line "Here are the assignments." has the mouth string
`herarteasinmants`; a listening pause looks like `p10$100`.

**Face string** (`ParseFaceAnimation`) - commands of the form
`<frame><ticks>,`: one hex digit `0`-`F` for the frame, a decimal
hold time, a comma. Frame `A` (10) means "no eye overlay" (the head's
own eyes show). `R` is a marker command (-2). Example:
`RA45,81,01,A35,81,01,` = neutral for 45 ticks, frame 8 for one,
frame 0 for one (a blink), neutral 35, ...

**Playback** (`LongTalk`) - two independent cursors, one per list,
stepped once per displayed frame [src]:

```
when a cursor's countdown is 0:
    if the current command is not the end:  advance one command
    command == end (-1):  frame = -1 (draw nothing)
                          mouth only: start the after-line wait
    command == marker (-2): go back to the first command, then use it
    otherwise:            frame = command.frame
                          (eyes: frame 10 -> -1)
                          countdown = command.ticks * 2
countdown -= 1
the line is over when both lists are at the end and `duration`
(1/60 s units) has passed, or when the player presses a key
```

Two consequences of this exact code, worth copying rather than
"fixing":

- the cursor advances *before* it reads, so the first command of each
  list is skipped on the first pass. Most face strings start with `R`
  (1,585 of 2,104 in WC1 [data]); that leading marker is what gets
  skipped, and the rest then plays once and ends with the eyes
  neutral;
- an `R` in the middle (518 strings) sends the cursor back to the
  start, so the part before it loops for as long as the line lasts.

**Time base.** The loop does one pass per displayed frame; the
reference port throttled those frames to 16 per second (62 ms,
`ThrottleFrameAndDrawFps`, chapter 1.4) [src], while the game ran a
turn per frame and a turn is 1/10 s (docs/04 4.4.1). The port first
held the passes to the turn, one every 100 ms and a tick of two
passes at 200 ms, and that ran every head 1.6 times slower than the
original looked (device report); the port now holds one pass to the
throttle's 62 ms (`talk.STEP_MS`), so a tick of two passes is the
original's 124 ms. `duration` stays in 1/60 s
(`SetMultimediaTimerCallback`). On the ThumbyColor, drive both from
`time.ticks_ms()`: one tick = 124 ms, `duration * 1000 // 60` ms
after the line. With no speech, the mouth finishes long before a
reader does, so a line stays at least as long as it takes to read (5.9).

The podium shots reuse the mouth list without a head [src
`CloseLook`]: shot 2 draws frame `mouth` of BRIEFING.VGA 2 at
(225, 34); shot 11 draws frame `mouth + 17` of the debriefing shape at
(`nDebriefingPodiumX`, 53).

## 5.6 Extraction (`convert_heads`)

Do not scale the 21 frames independently: after resampling to 40 % /
48 %, separately rounded hot spots put the mouth up to a pixel off the
face, and averaged edges leave a visible seam. Instead:

```
for each face:
    head = frame 0 on a 320x129 RGBA canvas
    for m in 0..9:   canvas_m = head with mouth frame m+1 drawn at the mouth origin
    for e in 0..9:   canvas_e = head with eye frame e+11 drawn at the face origin
    scale head and every canvas to 128x62 with gfx.resample
    head_small  = crop to the head's bounding box
    mouth patch = the rectangle (bounding box of all ten mouth frames,
                  in scaled coordinates) cut from each canvas_m
    eye patch   = likewise from each canvas_e
```

Patches cut from the *composited and scaled* picture line up exactly
and can be opaque rectangles (no transparency test when drawing). The
head keeps index 0 = transparent so the backdrop shows around it.

One deviation: the head is not cropped
to its bounding box. The converter keeps the whole 128 x 62 picture
with index 0 transparent - the original draws the head at (0, 0)
anyway, and the backdrop shows around it. The patches are cut from
the composited and scaled picture exactly as planned. File
`head<NN>.wc`:

```
4s  'WCH1'
u8  reserved, u8 reserved, u8 w, u8 h     (128, 62)
u8  mouth x0, y0, w, h
u8  eye x0, y0, w, h
base                           w*h indices, 0 = transparent
10 mouth patches               mouth w*h each, opaque
10 eye patches                 eye w*h each, opaque
```

A few of the original ten shapes are fully transparent (face 0
mouth shape 6 and eye shape 20, face 10 both, and similar [data]);
their patch is stored as all zeros and the index-0-transparent
`wcgfx.blit_indexed` draws nothing there, which is exactly the
original's result. `tool/wc1_heads.py` prints the zero patches it
finds.

Measured for WC1 at screen scale: a head's bounding box is about
70 x 60 pixels, a mouth patch about 22 x 21, an eye patch about
33 x 14; **11 to 16 KB per face** [data, computed from frame sizes].
The composite method added little: the thirteen faces measure
13,382 to 18,002 bytes each, 196 KB together [data, the built
files]. One face fits RAM comfortably (about 15 KB); `load_face`
drops the previous head and reads the new file into the
conversation's own heap (`Talk.load_face`, `wcdata.Head`,
cmpgn.c:258-274). `Game.talk` pops the flight code before it
imports the conversation, so the head's block-sized ask lands in
room that was just swept clean (docs/12 12.2). Each head change
collects the dropped face back into the heap before the new file is
read, so exactly one head's block is ever live (docs/12 12.1, the
device log of 2026-11-27); a face whose block cannot be
claimed shows text only instead of failing the conversation, and says so
in the log (`talk: no face N`).

Backdrops are 128 x 62 pictures as palette indices, 8 KB each: the head is
indexed too, and one `wcgfx.blit_indexed` path draws both.

The star field behind Shotglass is a fixed pattern, baked into the
backdrop; the original animates PLANETS.VGA stars
(`InitializeConstellationField`).

## 5.7 At run time (talk.py)

1. `Talk.run` calls `load_face(shot - 20)` when a shot 20-32 changes the
   face.
2. `parse_mouth` and `parse_face` build bytearrays of 4-byte (frame,
   ticks) pairs closed by a -1 sentinel; ticks are 16 bits because `$100`
   is common and larger values occur. The longest lists in WC1 are 73
   mouth commands and 13 face commands [data].
3. `long_talk` steps both cursors by elapsed time, one pass per 62 ms
   (`STEP_MS`), and `close_talk` redraws the whole composite each pass:
   backdrop, head, eye patch, mouth patch, overlay. Redrawing only the
   changed rectangles was the first plan; full blits cost the same because
   the patches are rectangles cut from the head, and the original redraws
   every pass as well (`nFrameSkip` is 1, init.c:202).
4. The text below row 77 is untouched during the animation.
5. A missing `head<NN>.wc` falls back to the text-only path, a missing
   `bdrop.wc` leaves the backdrop black.

Screen layout: the picture area is rows 16-111 (96 rows). A 128 x 62
conversation picture leaves 34 rows for text inside the picture area.

Test: `tool/wc1_heads.py` checks every `head<NN>.wc` and `bdrop.wc` -
header, patch rectangles, file size, transparent border, visible
patch content - and prints the zero patches it finds.
`tool/wc1_selfplay.py` hooks `load_face`, screenshots every face
it shows and asserts rows 16-77 of the picture are not black; after
the sortie it plays one scripted cutscene through `scene.show` (scene
2 variant 1, five subtitle records) and asserts the same for the
picture and for the subtitle rows. `--preview` writes a sheet per
face: the base plus all ten mouth and eye states - origin errors are
obvious there.

## 5.8 Special cases

- Characters 5 and 6 are the two eulogy speakers of the funeral. Their
  special shape is fetched in `funeral_sequence` (`cutscene.c:1166-1167`):
  BRIEFING.VGA section 9, converted as `fun.wcs` - character 5 draws
  frame 10 alone (`cmpgn.c:463-467`), character 6 frames 10 and 11
  (`:468-473`), both at the scene viewport's (0, 0) with the hot spot at
  the viewport's corner; on the device that is (-hx, 16 - hy), clipped to
  rows 16..78 (`Talk.close_talk`).
- The funeral of a wingman has one text for all eight pilots; branch test
  30 (`wing_status` 1, died in the mission just flown) picks the part.
  `Talk` therefore needs the `Outcome` of that mission: without it no test
  is true and all eight parts are read. The text is section 0 of the
  campaign's own `BRIEFING.00x`; the one of Secret Missions 2 speaks of
  Jazz and Doomsday instead of Bossman and Paladin.
- The overlay (0x40) is TALKING.VGA section 11, frame min(face, 1) at
  (0, 0) (`cmpgn.c:458-461`), here `ovl.wcs`.
- Conversation text colours: the 12-entry table is in `ai.wc`; Secret
  Missions 2 adds two (12 and 13 -> palette 9 and 13) [src], which are in
  `Talk.run`.
- Open: in Secret Missions 2 the colours 11 and 12 are the two new pilots,
  Doomsday and Jazz. Their heads show, their names above the text do not
  (`Talk.speaker`; package I).

## 5.9 The rooms, and how a line ends

`roomseq.py`, December 2026. A briefing is staged like this: the colonel
walks to his podium while the pilots sit and look around (shot 0); he
speaks there, his lips moving (2); the camera pans to the screen (3), which
gives way to the nav map (4); and when he dismisses the squadron the pilots
get up, each when he feels like it (5), to the song "salute" (26). The
debriefing begins with a ride along the flight deck (10) and goes on there
(11). A wingman stands by if he is alive: the first number of the series'
campaign record says which (`nDebriefingPersonality`).

| Shot | Function | Pictures | From |
|------|----------|----------|------|
| 0 | `walk_in` | 22 | `br0` room, `br1` colonel, `br4` bodies, `br5` heads |
| 1 | `long_shot` | still | the same; after shot 5 the pilots stay up |
| 2 | `podium`, `speak` | by the lips | `br0`, `br2` colonel, `br3` lips |
| 3 | `pan_to_screen` | 32 | `br0`, `br2` |
| 5 | `get_up` | 40 | as shot 0, twelve poses |
| 10 | `pass_by` | 48 | `br6` |
| 11 | `flight_deck`, `speak` | by the lips | `br6` |

Tables and coordinates are the original's. There are eight pilots, always
the same (the original's table has two empty places, and nothing in it
depends on who is alive). Their heads are not turned by the few degrees the
original gives them while they get up: at this size it would not show.

**A line ends by itself**, as in the original: when its mouth script and its
duration are over (`LongTalk`, `CloseLook`, `WaitForSceneAdvance`). Until
December 2026 the port waited for a key at every room shot and before every
second page of text. What it adds to the original's timing is a lower
limit, the time it takes to read the line (`READ_MS`, `READ_CHAR_MS`). Text
that does not fit turns its page by itself, in time with the voice. A goes
on at once, B and MENU leave the conversation.

The text colour of a record is the number of who speaks (0 Halcyon, 1-8 the
pilots, 9 the player, 10 Shotglass, 11 and 13 the narrator; see 5.8 for
Secret Missions 2). That gives the
name above the text, also when the camera shows somebody who listens.

`tool/wc1_check.py` runs all 3,963 lines without a key.
