# roomseq.py - the briefing and debriefing rooms: the shots of a
# conversation that show no talking head (docs/05 5.8).
#
# Ports of (wc1-re, GPL-3.0, src/screens.c and src/cmpgn.c):
#   shot 0   EstablishingShot           the colonel walks to his podium,
#                                       the pilots sit and look around
#   shot 1   DrawBriefingLongShot       the same room, at rest
#   shot 2   DrawPodiumShot             the colonel, his lips moving
#   shot 3   Dismissed                  the camera pans to the screen
#   shot 5   ReturnToBriefingLongShot   "Squadron dismissed": the pilots
#                                       get up
#   shot 10  DebriefingEstablishingShot the flight deck, passing by
#   shot 11  CloseLook                  the colonel on the flight deck
#
# The pictures are br0..br6.wcs (tool/wc1_convert.py convert_rooms). They
# fill rows 16..77, like the heads. talk.py draws the text below, says how
# long a line lasts and loads this module for a briefing or a debriefing.

from struct import unpack_from
from time import ticks_ms, ticks_diff, ticks_add
from os import urandom
from thumby_engine.platform import display
import ui
import wcdata as D
import wcgfx as G

STEP_MS = 62                    # one picture, as everywhere (docs/04 1.4)
SHOTS = {0: (0, 1, 2, 3, 5), 1: (10, 11)}       # by scene type
SETS = {0: 6, 1: 1}             # br0..br5, or br6 alone
KEEP_FREE = 40000               # hold a set in memory if this stays free

# aBriefingCharacters: body x, y, head x, y, back row?, head's frame,
# its frame while looking aside. The last three sit in the front row.
SEATS = ((60, 123, 10, 95, 1, 0, 1), (316, 123, 264, 94, 1, 2, 2),
         (193, 123, 141, 95, 1, 3, 3), (250, 124, 199, 93, 1, 4, 4),
         (124, 123, 71, 94, 1, 5, 5), (103, 122, 29, 76, 0, 6, 7),
         (191, 122, 118, 76, 0, 8, 8), (287, 122, 212, 76, 0, 9, 9))
# abBriefingSmall/LargeCharacterAnimation: who looks aside when
ASIDE = (0x3F803F, 0x20FFE0)
# aBriefingPortraitOffsetX, Y: where the head goes while its owner gets up
HEAD_X = ((0, 0, -2, -2, -1, -2, -4, -3, -5, -7, -7, -4),
          (-1, 0, -2, -3, -3, -4, -3, -4, -6, -8, -7, -6),
          (0, 1, 0, 0, 0, 0, 0, -1, -2, -4, -5, -3),
          (0, -1, -2, -3, -1, -3, -2, -3, -4, -4, -5, -4),
          (2, 0, 0, 0, 0, 0, 0, 0, -2, -3, -4, -2),
          (1, 1, 1, 0, 1, 0, -6, -4, -4, -9, -8, -6),
          (-2, -1, -4, -4, -4, -7, -8, -7, -5, -8, -9, -7),
          (0, 0, 0, 0, 0, -3, -3, -7, -5, -7, -8, -7))
HEAD_Y = ((-6, -2, -3, -1, -4, -10, -12, -20, -32, -38, -42, -43),
          (-5, 0, -4, -4, -7, -12, -16, -23, -32, -37, -42, -42),
          (-5, -3, 0, 1, 0, -7, -13, -23, -33, -38, -42, -42),
          (-3, -2, -1, 0, -5, -10, -16, -25, -33, -38, -41, -41),
          (-6, 0, 2, 0, -6, -11, -18, -25, -33, -39, -42, -42),
          (-8, -2, 1, -3, -6, -16, -23, -35, -46, -55, -61, -61),
          (-6, -4, -3, -5, -9, -14, -23, -34, -49, -57, -61, -62),
          (-10, -5, 0, 0, -3, -7, -24, -32, -47, -55, -59, -60))
STANDING = 11                   # the last of the twelve poses

# Dismissed: pixels a picture for the wall, the colonel and his podium
PAN_WALL = (1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4)
PAN_COLONEL = (1, 2, 2, 3, 3, 4, 4, 4, 5, 5, 5, 6)
PAN_PODIUM = (2, 2, 3, 4, 4, 4, 5, 5, 5, 6, 7, 8)
# abDebriefingEstablishDeltas: the speed of the camera, 48 pictures
DECK_SPEED = (-2, -2, -1, -1, 0, 0, 1, 0, 1, 0, 1, 0, 1, 0) + \
    (1,) * 22 + (0, 1, 0, 1, 0, 1, 0, 1, 0, 0, -1, -1)

# pictures of each shot that moves; the lips are counted by talk.py
LENGTH = {0: 22, 3: 32, 5: 40, 10: 48}


def _x(v):
    return (v * 2 + 2) // 5             # 320 -> 128


def _y(v):
    return (v * 12 + 12) // 25 + 16     # 200 -> 96


class Room:
    """The room of one conversation. `view` is a scratch buffer of 128 x
    62 bytes, `pilot` the wingman who stands on the flight deck (-1: he is
    dead)."""

    def __init__(self, kind, view, pilot=-1):
        self.kind = kind
        self.view = view
        self.pilot = pilot
        names = range(6) if kind == 0 else (6,)
        self.sets = {}
        for i in names:
            self.sets[i] = D.SpriteSet('br%d.wcs' % i)
        self.pose = [0] * 8
        self.aside = 0
        self.colonel = 21               # his frame in the long shot
        self.lips = -1
        self.pan = None
        self.deck = None

    def hold(self, *sets):
        for i in sets:
            if self.sets[i].data is None:
                self.sets[i].hold(KEEP_FREE)

    def let_go(self):
        for ss in self.sets.values():
            ss.data = None

    def draw(self, i, frame, x, y):
        """DrawSpriteDefault: frame of set i, its hot spot at (x, y)."""
        ss = self.sets[i]
        if not 0 <= frame < ss.n:
            return
        off, w, h, hx, hy = unpack_from('<IBBbb', ss.table, frame * 8)
        if off:
            v = memoryview(self.view)[:w * h]
            ss.read(off, v)
            G.blit_indexed(display.buffer, ui.pal, v, _x(x) - hx,
                           _y(y) - hy, w, h, 16, 78)

    # --- the pictures ----------------------------------------------------
    def long_shot(self):
        self.draw(0, 0, 0, 0)
        self.draw(1, self.colonel, 241, 60)
        self.draw(1, 22, 241, 64)
        k = 0
        for bx, by, hx, hy, small, head, turned in SEATS:
            p = self.pose[k]
            if self.aside >> small & 1:
                head = turned
            self.draw(5, head + 10 * small, hx + HEAD_X[k][p],
                      hy + HEAD_Y[k][p])
            self.draw(4, p + 12 * small, bx, by + 10)
            k += 1

    def podium(self):
        wall, frame, colonel, front = self.pan or (-96, 0, 240, 252)
        self.draw(0, 1, wall, 0)
        self.draw(0, 2, wall + 320, 0)
        self.draw(2, frame, colonel, 127)
        self.draw(0, 3, front, 127)
        if self.lips >= 0:
            self.draw(3, self.lips, 225, 34)

    def flight_deck(self):
        """DrawDebriefingLongShot"""
        if self.deck is None:
            self.deck = [0, 80, 344, 200, 278]
            for i in range(LENGTH[10]):
                self.move_deck(i)
        wall, rail, colonel, wingman, player = self.deck
        self.draw(6, 2, wall, 0)
        self.draw(6, 3, wall + 320, 0)
        self.draw(6, 4, rail - 1, 127)
        self.draw(6, 5, rail, 127)
        self.draw(6, 8, colonel, 127)
        if self.pilot >= 0:
            # Spirit's hair falls over her collar, the others' does not
            if self.pilot > 0:
                self.draw(6, 9 + self.pilot, wingman, 32)
            self.draw(6, 6, wingman, 32)
            if self.pilot == 0:
                self.draw(6, 9, wingman, 32)
        self.draw(6, 7, player, 127)
        if self.lips >= 0:
            self.draw(6, 17 + self.lips, colonel, 53)

    def move_deck(self, i):
        d = self.deck
        v = DECK_SPEED[i]
        for k, extra in ((0, 0), (1, 1), (2, 2), (3, 3), (4, 3)):
            d[k] -= max(0, v + extra)

    # --- the shots -------------------------------------------------------
    def begin(self, shot, again):
        """Draw the first picture of a shot. again: the shot before this
        line was the same one, so the room looks as that one left it."""
        self.lips = -1
        self.aside = 0
        if shot == 10:
            self.deck = [0, 80, 344, 200, 278]
        elif shot == 2 or shot == 3:
            self.pan = None
        elif shot in (0, 5) or not again:
            self.pose = [0] * 8
        if shot in (0, 1, 5):
            self.colonel = 21 if shot == 1 else 0
            if shot == 0:
                self.hold(1, 5)
            elif shot == 5:
                self.hold(5, 4)
            self.long_shot()
        elif shot == 10 or shot == 11:
            self.flight_deck()
        else:
            self.podium()

    def play(self, shot, mouth, key):
        """Move until the shot is over. key() is asked after every picture;
        what it returns, if anything, ends the shot at once."""
        if shot == 0:
            return self.run(shot, self.walk_in, key)
        if shot == 3:
            self.pan = [-96, 0, 240, 252]
            return self.run(shot, self.pan_to_screen, key)
        if shot == 5:
            self.getting_up = 0
            return self.run(shot, self.get_up, key)
        if shot == 10:
            return self.run(shot, self.pass_by, key)
        if shot == 2:
            return self.speak(self.podium, mouth, key)
        if shot == 11:
            return self.speak(self.flight_deck, mouth, key)
        return None

    def run(self, shot, picture, key):
        n = LENGTH[shot]
        t0 = ticks_ms()
        for i in range(n):
            picture(i)
            display.update(True)
            display.cinematic_wait(ticks_add(t0, (i + 1) * STEP_MS))
            k = key()
            if k is not None:
                if i < n - 1:           # the picture it would end with
                    for j in range(i + 1, n - 1):
                        picture(j, False)
                    picture(n - 1)
                return k
        return None

    def walk_in(self, i, show=True):
        self.colonel = i
        self.aside = (ASIDE[0] >> i & 1) << 1 | (ASIDE[1] >> i & 1)
        if show:
            self.long_shot()

    def get_up(self, i, show=True):
        """Every pilot starts when he feels like it."""
        dice = urandom(8)
        for k in range(8):
            if not self.getting_up >> k & 1 and dice[k] < 43:   # 1 in 6
                self.getting_up |= 1 << k
        if show:
            self.long_shot()
        for k in range(8):
            if self.getting_up >> k & 1 and self.pose[k] < STANDING:
                self.pose[k] += 1

    def pan_to_screen(self, i, show=True):
        p = self.pan
        if show:
            self.podium()
        # abBriefingPodiumFrames: he turns to the screen and back
        p[1] = min(i + 1, 15) if i < 23 else 37 - i
        k = min(i, 11)
        p[0] += PAN_WALL[k] if i <= 24 else PAN_WALL[35 - i]
        p[2] += PAN_COLONEL[k]
        p[3] += PAN_PODIUM[k]

    def pass_by(self, i, show=True):
        self.move_deck(i)
        if show:
            self.flight_deck()

    def speak(self, picture, mouth, key):
        """CloseLook: the lips follow their script, (frame, ticks) pairs
        as LongTalk reads them: the first is skipped, -2 begins again."""
        pos = 0
        delay = 0
        t0 = ticks_ms()
        i = 0
        while mouth is not None and unpack_from('<h', mouth, pos)[0] != -1:
            if delay == 0:
                pos += 4
                f = unpack_from('<h', mouth, pos)[0]
                if f == -2:
                    pos = 0
                    f = unpack_from('<h', mouth, pos)[0]
                if f != -1:
                    delay = unpack_from('<h', mouth, pos + 2)[0] * 2
                if f != self.lips:
                    self.lips = f
                    picture()
            else:
                delay -= 1
            i += 1
            display.update(True)
            display.cinematic_wait(ticks_add(t0, i * STEP_MS))
            k = key()
            if k is not None:
                return k
        return None
