# 3. The converter and the converted assets

The device never sees an original file. `tool/wc1_convert.py` reads
them on a PC and writes `games/wingcommander/assets/`: small files
with fixed layouts that MicroPython can `seek` into.

```
tool/wc1_convert.py     the pipeline (class Converter, one method per asset kind)
tool/wc1/packet.py      archive container + LZW
tool/wc1/shape.py       shape frames -> indexed bitmaps, palette reader
tool/wc1/gfx.py         resampling, palette matching, .wcs and .COL.bin writers
tool/wc1/mission.py     MODULE / CAMP / BRIEFING record readers (checks, --dump)
tool/wc1/tables.py      tables copied out of wc1-re (what WC.EXE compiles in)
tool/wc1/audio.py       packs songs, timbres and the effect records
tool/wc1_inspect.py     read-only viewer for everything not converted yet
```

Run: `python3 tool/wc1_convert.py WING [--out DIR] [--preview]
[--quiet] [--dump SERIES MISSION]`. `--preview` also writes PNG contact
sheets to `assets/_preview/` - use it after every change to a picture
converter. Needs numpy; Pillow for previews.

## 3.1 The scaling rule

The original is 320x200 with pixels 1.2 times taller than wide. The
ThumbyColor shows a 128x96 picture with square pixels. So:

```
x_thumby = x_orig * 128 / 320 = x * 0.40      (gfx.SCREEN_SX)
y_thumby = y_orig *  96 / 200 = y * 0.48      (gfx.SCREEN_SY)
```

The different factors are the aspect correction. Every coordinate
copied from wc1-re (a mouth origin, a sprite position in a cutscene,
a display rectangle) goes through these two factors.

Pictures are **resampled by area averaging in RGB with premultiplied
alpha**, then matched to the nearest palette entry (weights 2:4:3 for
R:G:B). Nearest-neighbour scaling to 40 % destroys thin features
(cockpit struts, eyes). Flight sprites are stored 1.25 times finer
than screen scale (`SHIP_RES = 80`, in 64ths) because the renderer
zooms them; effects that would exceed 1,400 pixels per frame, ships that
would exceed 3,600 and flight sky pictures that would exceed 640 are
stored coarser (the set's `res` says how much). The 640 limit is the
smallest frame-cache pool, so a planet can never need a new buffer.

`gfx.scale_frame` pads a frame so its hot spot falls on a whole output
pixel, and returns the scaled hot spot. Sprites that must line up with
each other after scaling (overlays on a head, tiles of a background)
need more care - see 5.6.

Area averaging dilutes sparse frames: the hot-spot padding can
surround a one-pixel dot with transparent cells, and its output
coverage then falls below quantize's alpha cut of 0.42 - the dot turns
transparent and is trimmed away. `gfx.scale_frame` takes a
`threshold` argument for that; `con.wcs` uses 0.05 so the funeral
constellation's dots survive with their true source colours.

One exception: the scene interpreter (6.1) keeps object positions and
deltas in original pixels and applies the two factors only at the
draw site, so goal tests stay exact integer comparisons in the space
the original uses.

## 3.2 Converted files

All little-endian. Loaders are in `wcdata.py`.

| File | Built from | Layout |
|------|-----------|--------|
| `pal.wc` | GAME.PAL | 256 x u16 RGB565 |
| `types.wc` | `tables.TYPES` etc. | header `u8 types, fields, max weapons, name size`; then one int32 array per field (struct of arrays), weapon loadouts, names, 56 child offsets, the 2 x 186 view-direction tables, animation streams |
| `ai.wc` | `tables.*` | `'WCA1'`, manoeuvre tables for 13 named pilots and 5 Kilrathi levels, aggression / recovery / turn interval, formations, gun delays, conversation colours, pilot roster, rank and medal names, player damage table |
| `sh<NN>.wcs` | SHIPTYPE / SHIP .Vnn | sprite set, 37 views |
| `scr<NN>.wcs` | SCRAMBLE.VGA 0-9 | sprite set, the hard-coded cutscene art (6.2) |
| `pil<NN>.wcs` | PILOTANM.VGA 0-3 | sprite set, the pilot faces, the ejection seat, the ejected pilot and the hand on the flight stick the cockpit animates (6.2) |
| `br0`-`br6.wcs` | BRIEFING.VGA 0-6 | sprite sets, the briefing room and the flight deck of the debriefing (5.9): room, colonel, podium, lips, pilots' bodies and heads (each full size, then 176/256 for the back row), deck; 97 KB. The close-ups are in `bdrop.wc` |
| `bunks_128_96.COL.bin` | RECROOM.VGA 12 | the barracks, behind the menu aboard the carrier; `recroom_128_96` (section 0) is the bar |
| `fun.wcs` | BRIEFING.VGA 9 | sprite set, the funeral composites: flag bearer, guard and rifle poses, casket, volley sparks, foreground trees, the talking-head overlays (6.2) |
| `con.wcs` | PLANETS.VGA 0 | sprite set, the funeral's 38 constellation particles and stars, one to four pixels each (6.2; threshold per 3.1) |
| `planets.wcs` | PLANETS.VGA 1-11, PLANETS1.VGA 0-15 | one 27-frame sprite set of the flight's planets, suns and nebulae; frame `n` is source section `n + 1`, and frame 11 onward is `PLANETS1.VGA` section `n - 11` (2.7, 4.4.2) |
| `ms.wcs`, `fx<NN>.wcs`, `hud.wcs` | SHIPTYPE.V29, OBJECTS.VGA, COCKPIT.VGA 0 | sprite sets |
| `opponents.wcs` | SHIPTYPE.V09-V12 section 1 | twelve frames, three for each simulator opponent; capped to the 640-byte tiny frame pool |
| `ck<N>.wc` | PCSHIP.V00-V04 sections 0 and 6 | `'WCK1'`, view window, radar, two display rectangles (u8 each, already scaled), then 128x96 palette indices, 0 = see-through; `ck4.wc` is the simulator cockpit |
| `cksc<NN>.wcs` | PCSHIP.V0N section 8 | sprite set, the fighter's canopy as seen from the flight deck and at landing (`scramble`, `landing`; 6.2) |
| `ckint<NN>.wcs`, `ckbg<NN>.wcs`, `ckslide<NN>.wcs` | PCSHIP.V0N sections 0, 3, 5 | 128 x 96 sprite sets, the cockpit interiors of the death and ejection scenes (6.2) |
| `font<N>.wc` | FONTS.FNT | `u8 height, u8 bytes per row, u8 width[256]`, 256 glyphs at 1 bit per pixel (MSB left); **not scaled** |
| `mod<C>.wc` | MODULE.00C | `'WCM1', u16 count, u16 stride`, 64 mission records (header + nav + objectives + ships + aux, unpacked and concatenated), then the series names |
| `camp<C>.wc` | CAMP.00C | `'WCC1', u8 n, u16 size[n]`, the sections |
| `brf<C>.wc` | BRIEFING.00C | `'WCB1', u32 n`, `n x (u32 offset, u32 size)`, the unpacked packets. Records are byte-identical to the original, **including the mouth and face strings** |
| `head<NN>.wc` | TALKING.VGA 0-10 | `'WCH1'`, `u8 head x, y, w, h`, `u8 mouth x, y, w, h`, `u8 eye x, y, w, h`; then head pixels (w*h indices, 0 = transparent), 10 mouth patches, 10 eye patches (rectangles of the head, opaque) |
| `bdrop.wc` | BRIEFING.VGA 0/6, RECROOM.VGA close-ups | `'WBD1', u8 n`, a key table of 2 bytes per entry (key = scene kind * 16 + conversation character, bit 0 = star field baked in), then n frames of 7,936 bytes, 128 x 62 palette indices |
| `ti0.wcs`, `ti0geo.wc`, `ti1.wcs`, `ti1wd.wc`, `ti4.wcs` | TITLE.VGA 0, 1, 4 | the title's logo, the big font with its widths, the six menu buttons (6.2; three of the buttons are made by the converter, 3.4) |
| `ti3.wcs`, `ti06`-`ti17.wcs` | TITLE.VGA 3, 6-17 | the Origin FX intro (`introfx.py`) |
| `ovl.wcs` | TALKING.VGA 11 | the overlay of a conversation (5.3) |
| `mid<NN>.wc` | MIDGAME.V0N | `'WCG1', u8 scene, u8 nvar, u16 npri, u32 pri_off`, the primary shape table (`npri x '<IBBbb'`), then `nvar x (6 x u16 counts + 5 x u32 offsets)`; objects `'<BBiiHhh'` with **x, y in original-pixel i32** (3.1's exception), a flat `'<BBh'` instruction stream, the secondary shape and the scene packet |
| `comm.wc`, `comm2.wc` | COMMUNIC.DAT, COMMSM2.DAT | byte copies; nothing reads them until the radio is built (chapter 7) |
| `*_128_NN.COL.bin` | RECROOM / BRIEFING / TITLE / PCSHIP .VGA | the engine's picture format: `u16 w, h, frames, flags`, RGB565 rows; `trainbg_128_96` is the simulator selector backdrop |
| `mus.wc` | MUSIC.MID | an index and the 41 songs, as they are (8.1) |
| `tim.wc` | WINGLDR.TIM 1 | the 79 AdLib timbres (8.2) |
| `sfx.wc` | the records in `tool/wc1/audio.py`, from wc1-re | 36 effects of eight bytes (9.1) |

### The sprite set (.wcs)

```
4s  'WCS1'
u8  frame count
u8  res            stored pixels per screen pixel, in 64ths (64 = 1:1)
u16 largest frame, bytes
per frame:  u32 data offset, u8 w, u8 h, i8 hot_x, i8 hot_y
pixels      8-bit palette indices, row major, 0 = transparent
```

Limits: a frame is at most 255 x 255 and the hot spot must fit an
`i8`. `wcdata.SpriteSet` keeps only the frame table in RAM and opens
the file when a frame is needed. `wcdata.FrameCache` holds decoded
frames in three fixed pools (`wcdata.POOLS`: 10 buffers of 640 bytes,
7 of 2,112, 2 of 3,600) so the flight loop never allocates. A frame
larger than 3,600 bytes cannot be shown, so the converter stores
capital ships coarser until every view fits (`MAX_SHIP_PIXELS`). Flight
sky frames also fit 640 (`MAX_SKY_PIXELS`), so planets use only the
existing tiny pool (4.4.2); see chapter 12.

Index 0 doubles as "transparent", so the palette matcher never
returns 0 for an opaque pixel.

On the device all these files are one, `pack.wc` (3.6).

## 3.3 What is *not* converted yet

The packages are those of chapter 11.

| Needed for | Source | Suggested output |
|-----------|--------|------------------|
| medal ceremony, office (C) | BRIEFING.VGA 7, 8, 10 | sprite sets, close-ups into `bdrop.wc` |
| endings (D) | TITLE.VGA 2, 5, OBJECTS.VGA 14 is `fx14.wcs` | sprite sets |
| bar with its pilots, barracks (F) | RECROOM.VGA 3-11, 12 (only frame 0 is there) | sprite sets |
| radio portraits (A) | WINGMEN.VGA, WINGMEN1.VGA | one small sprite set |
| cockpit and scenes of the Dralthi (I) | PCSHIP.V05 | like the other four ships |
| damage in the cockpit (E), views to the sides and rear (J) | PCSHIP.V0N 1, 2, 7, COCKPIT.VGA 4-7 | sprite sets, `ck<N>.wc` |

## 3.4 Adding an asset kind: the recipe

1. **Look first.** `wc1_inspect.py WING sections FILE`, then
   `shape FILE N --png /tmp/x` and view the frames. Note sizes and hot
   spots.
2. **Find the consumer in wc1-re** (grep `FetchDiskPacketRetrying(<logical>,`)
   and read how frames are positioned and timed.
3. **Add a `convert_<kind>` method** to `Converter`, call it from
   `run()`, write through `self.write` / `gfx.write_sprite_set` so the
   size total and `--preview` keep working. Give the file a 4-byte
   magic with a version digit. Where the packet has no picture to
   give - the unified menu's three extra buttons are lettered with
   the converted intro font into a copy of a baked one
   (`gfx.menu_extra_frames`) - synthesize from what is already
   converted, and keep a rebuild tool (`tool/wc_menu_frames.py`)
   that fixes an already-built asset folder without re-running the
   converter.
4. **Budget it.** Print the size in the converter's log. Flash is
   shared with every other game; a picture at screen scale costs
   `w * h` bytes as indices (128 x 62 = 7.9 KB).
5. **Add the loader** to `wcdata.py`: read the header once, `seek` for
   the rest, reuse buffers.
6. **Register it in `tool/deploy.py`.** New Python modules must be
   added to the `wingcommander` entry's module list or they will not
   reach the device; new asset extensions too (`.wc`, `.wcs` and
   `.COL.bin` are already copied).
7. **Extend `tool/wc1_selfplay.py`** so the new screen is reached
   without a human, and assert on something visible (a non-black
   pixel count in the picture area is enough to catch a blank screen).

## 3.5 Size budget

Measured in the built `assets/` folder, previews excluded: **5.3 MB** for
the three campaigns.

| | KB |
|---|---|
| ship sprites | 1,240 |
| "Meanwhile" scenes: Wing Commander 215, Secret Missions 773 | 987 |
| mission and campaign records | 705 |
| conversations | 667 |
| talking heads 196, close-up backdrops 254 | 450 |
| cockpits and their panels | 212 |
| songs | 207 |
| art of the hard-coded scenes (`scr` 185, `pil` 94, `fun` 22) | 302 |
| intro and title | 142 |
| pictures behind menus and conversations | 137 |
| briefing room and flight deck | 97 |
| planets, suns and nebulae (`planets.wcs`) | 7 |
| everything else (effects, fonts, tables, radio text, timbres, opponent art) | 120 |

What is not converted adds about half a megabyte at screen scale: the
pictures of TITLE.VGA 5 some 220 KB, the rest of BRIEFING.VGA and
RECROOM.VGA some 150 KB, the Dralthi some 60 KB and radio portraits
under 30 KB [guess, from the frame sizes].

## 3.6 Deployment

`python3 tool/deploy.py thumbycolor --game wingcommander` compiles the
Python files with `mpy-cross`, packs all assets into one file, `pack.wc`
(6.4), and builds a tree to copy to the device; `--remote` copies it. The game is registered for the ThumbyColor only
(the monochrome Thumby cannot run it). The asset folder is taken from
your local `assets/` - convert before deploying.
