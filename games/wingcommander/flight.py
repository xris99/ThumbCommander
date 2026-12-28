# flight.py - the cockpit: input, drawing and the flight loop.
#
# Screen layout (128x128): the original 320x200 picture is shown as a
# square-pixel 128x96 picture in rows 16..111; the bars above and below
# carry what would be unreadable at this size inside the cockpit art
# (radio messages, speeds, gun energy, missiles). With the cockpit
# switched off the space view fills rows 0..111.
#
# Projection is the original's (wc1-re src/geom.c
# transform_objects_to_your_view): focal length = half the screen width,
# sprite scale = type scale * 160 / (distance - radius), view picked by
# get_right_shape from 62 directions with mirrored frames.

from thumby_engine.platform import (display, buttonA, buttonB, buttonU,
                                    buttonD, buttonL, buttonR, buttonLB,
                                    buttonRB, buttonMENU, rumble)
from array import array
from struct import unpack_from
from gc import collect, mem_free
import sys
from time import ticks_ms, ticks_diff, ticks_add
import ui
import wcmath as M
import wcgfx as G
import wcdata as D
import world as W
import ai
import sky
import wckeys as keys   # the key map the player edits in the options menu
from micropython import const

# Numbers of world.py, as constants of this file (see ai.py)
NSHIP = const(10)
NOBJ = const(44)
C_NULL = const(0)
C_EXPLOSION = const(5)
C_DEBRIS = const(6)
C_PROJECTILE = const(8)
C_ASTEROID = const(9)
C_MINE = const(10)
C_MISSILE = const(11)
C_SHIP = const(12)
C_CAPITAL = const(13)
SM_AFTERBURNER = const(1)
SM_DYING = const(9)
SIDE_KILRATHI = const(1)
OT_MINE_FIELD = const(23)
OT_EXPLOSION0 = const(48)
OT_EXPLOSION1 = const(49)
R_LANDED = const(1)
R_EJECTED = const(2)
R_DEAD = const(4)
R_ABORT = const(5)

# Game time. One game turn (World.update) is a tenth of a second: the
# original's numbers are per turn and read "times ten per second" - its
# cockpit shows speed * 10 as KPS (wc1-re src/cockpt.c), and the ships'
# turn rates times ten are the degrees per second of the manual. The
# 1990 game ran a turn per frame at whatever the PC managed; Kilrathi
# Saga caps the flight at 20 frames a second and lets the player move
# that cap between 8 and 32 (src/dib.c ReportSpaceFlightMaxFps). Here a
# turn lasts TURN_MS[option 'speed'] by the clock, and frames drawn
# between two turns show the view a fraction of a turn further on.
TURN_MS = (100, 80, 67, 50)
SPEED_NAMES = (b'original', b'1.25x', b'1.5x', b'2x')
# Picture-rate cap in flight. 25, not 30: the firmware rounds the wait
# to whole ms (33) but ticks on the exact period (33.33 ms), and at 30
# the ThumbyColor flickered black under load (device test). 25 = 40 ms.
PICTURES = const(25)
PACE = True             # False: a turn every frame (the test tools)

PIC_Y = const(16)              # top row of the 128x96 picture
FX = const(64)                 # focal length in pixels, horizontal
FY = const(77)                 # vertical (the original's 1:1.2 pixels)

TABLE = const(13)       # numbers for each object, see wcgfx.py

WHITE = const(0xFFFF)
GREY = const(0x8410)
DGREY = const(0x4208)
RED = const(0xF800)
GREEN = const(0x07E0)
BLUE = const(0x3DFF)
YELLOW = const(0xFFE0)
ORANGE = const(0xFD20)

# sprite set per effect type
_BOLT_SET = {24: 'fx06.wcs', 25: 'fx08.wcs', 26: 'fx07.wcs',
             27: 'fx06.wcs'}
# explosion0..2, spark, jump flash
_EXPL_SET = ('fx01.wcs', 'fx02.wcs', 'fx03.wcs', 'fx09.wcs', 'fx14.wcs')
GAME_OVER_TEXT = b'Game Over'

# The pilot's hand on the flight stick: PILOTANM.VGA section 3 in
# pil03.wcs, composited over the cockpit art the way the original draws
# it (cockpt.c:2665 DrawPilotHandFrame). The grip sits at the fixed
# origin of data.c:285 - 154,187 in every view - scaled to the device
# here; the hand is clipped to the rectangle of data.c:274, which
# differs per ship; and the sleeve, the 18th frame, hangs from the grip
# at the per-pose offsets of cockpt.c:20-24 asPilotHandOffsets.
HAND_GX = int(round(154 * 128 / 320))           # grip column: 62
HAND_GY = PIC_Y + int(round(187 * 96 / 200))    # grip row: 106
HAND_RECTS = ((120, 152, 203, 199), (120, 152, 205, 199),   # data.c:274
              (120, 151, 213, 199), (120, 152, 205, 199),
              (120, 152, 203, 199))
HAND_CLIP = tuple((round(l * 128 / 320), round(r * 128 / 320),
                   PIC_Y + round(t * 96 / 200), PIC_Y + round(b * 96 / 200))
                  for l, t, r, b in HAND_RECTS)
HAND_SO = tuple((round(dx * 128 / 320), round(dy * 96 / 200))
                for dx, dy in
                ((6, -3), (7, 2), (7, 9), (7, 12), (8, 13), (0, -1),
                 (-1, -1), (-4, -1), (-6, -1), (6, 0), (8, 0), (10, 0),
                 (13, 3), (8, -7), (6, -9), (5, -11), (5, -14)))

# The flight stick the hand grips. The original never draws one: its
# cockpit art carries the legs and the seat cushion and the hand only
# moves over them (logic.c:83 loads no stick shape). The device adds
# one between the knees - a base on the cushion, a grey shaft and a
# red ball at the grip origin - and the ball travels with the same
# -9 .. 9 axes of controls() that pick the hand's pose.
STICK_PIVOT = (59, 110)              # shaft foot, between the knees
STICK_BASE = (56, 109, 7, 3)         # base plate, above the 112 bar
STICK_TRAVEL = const(3)                     # px of knob travel at a full axis


def stick_knob(st_x, st_y):
    """Knob position of the device's stick: the grip origin bent by the
    pitch and yaw axes, the same axes determine_pilot_hand reads."""
    return (HAND_GX + tdiv(st_y * STICK_TRAVEL, 9),
            HAND_GY - tdiv(st_x * STICK_TRAVEL, 9))


# Free heap below which a flight stays silent: the effects player takes
# some 10 KB, and the flight must keep the rest. Below MUSIC_ROOM it has
# effects but no music, which takes some 8 KB more.
AUDIO_ROOM = const(26000)
MUSIC_ROOM = const(34000)
MUSIC_TRACKS = const(13)               # the most any flight song (0 to 18) has


def num(n):
    return str(n).encode()


def tdiv(a, b):
    """C division (truncates toward zero)."""
    return a // b if a >= 0 else -((-a) // b)


class Flight:
    def __init__(self, types, tables, fonts, pal, state, mission, opts,
                 sfx=False, cache=None, ckbuf=None, arcade=None):
        # cache and ckbuf are the two large buffers of a flight. The
        # game allocates the cache once at start-up (MainGame) and
        # hands it in; a caller that passes nothing for the cockpit
        # buffer gets a fresh one claimed at load time, and the flight
        # gives it back whole when the flight is deleted.
        self.T = types
        self.font = fonts[0]            # small
        self.pal = pal
        self.opts = opts
        self.sfx = sfx
        self.audio = None
        self.tune = None                # wctune.Tune: the flight has music
        self.music_on = False
        self.arcade = arcade
        self.view_target = None
        self.rapid_fire_tag = 0
        self.afterburner_sound_deadline = 0
        self.damage_alarm = False
        self.previous_near = bytearray(NOBJ)  # rocks beside the ship
        self.passing_ship = -1
        self.passing_count = 0
        self.flyby_cooldown = 0
        self.fb = display.buffer
        self.w = W.World(types, tables, mission, state, arcade)
        self.brain = ai.Brain(self.w)
        self.w.launch()
        self.sets = {}
        self.ship_names = {}
        self.msg_lines = ()
        if cache is None:
            cache = D.FrameCache()
        cache.reset()
        self.cache = cache
        self.ckbuf = ckbuf
        self.p = [0] * 12               # blit parameters
        # what the drawing functions work on, see wcgfx.py
        self.view = array('i', [0] * G.VIEW)
        self.table = array('i', [0] * (NOBJ * TABLE))
        self.spot = array('i', [0] * 4)
        self.drawn = []                 # the objects in the table
        self.sky = None
        M.view_dirs()                   # made once, before the pictures come
        self.cockpit = None
        self.load_cockpit()
        # The pilot's hand on the stick (pil03.wcs). Its buffers are
        # allocated here and never while flying; the frame is re-read
        # only when the pose changes, as animate_pilot (cockpt.c:2708)
        # redraws only on a pose change too.
        hs = self.sset('pil03.wcs')
        self.handset = hs if hs else None
        if self.handset is not None:
            tab = self.handset.table
            self.hand_tab = [unpack_from('<IBBbb', tab, i * 8)
                             for i in range(self.handset.n)]
            size = self.handset.largest
            self.hand_buf = bytearray(size)
            self.sleeve_buf = bytearray(size)
            self.hand_mv = memoryview(self.hand_buf)
            self.sleeve_mv = memoryview(self.sleeve_buf)
        else:
            self.hand_tab = None
            self.hand_buf = self.sleeve_buf = None
            self.hand_mv = self.sleeve_mv = None
        self.hand_pose = -1               # pose last read into hand_buf
        self.hand_hw = (0, 0, 0, 0)       # w, h, hx, hy of that frame
        self.sleeve_ready = False         # frame 17 read into sleeve_buf
        self.sleeve_w = self.sleeve_h = self.sleeve_hx = self.sleeve_hy = 0
        # the pilot stick, like the original's stRotationInput: -9 .. 9,
        # ramped one notch per turn by controls()
        self.st_x = self.st_y = 0
        # stars and space dust (sky.py); needs the view set by the cockpit
        self.sky = sky.Sky(self.w.o[0], FX, FY,
                           (self.vx0, self.vy0, self.vx1, self.vy1,
                            self.cx, self.cy))
        if self.arcade is None:
            try:
                self.sky.load_planets(state.campaign, state.series)
            except MemoryError:
                self.sky.ps = None
        self.msg = None
        self.msg_time = 0
        self.b_combo = False
        self.b_held = 0
        # pacing: when the next turn is due, whether this frame ran one,
        # and the view between turns (camera, eye, fraction f / 256)
        sp = opts.get('speed', 0)
        self.turn_ms = TURN_MS[sp if 0 <= sp < len(TURN_MS) else 0]
        self.due = ticks_ms()
        self.t0 = self.due              # for rates()
        self.pictures = 0
        self.turned = True
        self.fr = 256
        self.bk = 0                     # 256 - fr: how far to step back
        self.cam = array('i', [0] * 9)
        self.fresh = True               # draw the texts around the window
        self.ex = self.ey = self.ez = 0
        self.set_view(256)
        # frame times, for the 'WC rate' line
        self.t_last = self.due
        self.slow = 0                   # frames over 50 ms
        self.worst = 0                  # longest frame, ms
        # button events seen since the last turn
        self.l_b = self.l_up = self.l_dn = self.l_a = False
        self.locked = False
        self.auto_blink = 0

    # --- phase-owned FM sound --------------------------------------------------
    def open_audio(self):
        """Load the player for the effects and, if the option is on, the
        music, and start its output. Called before the first turn: at the
        first shot it would hold up the fight. What the music needs is all
        claimed here. If there is no room for it, the flight has effects
        only."""
        if not self.sfx or self.audio is not None:
            return
        if self.opts.get('music', 1):
            try:
                self._load_audio(True)
                return
            except Exception as exc:
                print('WC audio: no flight music:', repr(exc))
            self._close_audio()
        try:
            self._load_audio(False)
        except Exception as exc:
            self._audio_failed(exc)

    def _load_audio(self, music):
        collect()
        if mem_free() < (MUSIC_ROOM if music else AUDIO_ROOM):
            raise MemoryError('%d bytes free' % mem_free())
        if music:
            import wcmusic          # noqa: before wcsfx, which builds on it
            del wcmusic
        import wcsfx
        audio = wcsfx.EffectPlayer(start_output=False)
        del wcsfx
        self.audio = audio
        if audio.effects is None:
            raise OSError('no tim.wc or sfx.wc')
        audio.set_volume(self.opts.get('volume', 75))
        if music:
            audio.reserve(MUSIC_TRACKS)
            if self.arcade is not None:
                if not audio.play_music(20, True):
                    raise OSError('no simulator music')
                self.music_on = True
            else:
                import wctune
                self.tune = wctune.Tune(self.w, self.brain, audio)
                del wctune
                self.music_on = True
        if not audio._start_output():
            raise audio._output_error
        collect()
        print('WC mem', 'music and effects' if music else 'effects',
              mem_free())

    def _audio_failed(self, exc):
        # Say why, and do not try again at every shot.
        print('WC audio: no effects:', repr(exc))
        self._close_audio()
        self.sfx = False

    def _close_audio(self):
        audio = self.audio
        self.audio = self.tune = None
        self.music_on = False
        try:
            if audio is not None:
                audio.close()
        except Exception:
            pass
        del audio
        # No Flight method keeps a module-global reference to these. wcfm
        # and wcout stay: core 1 uses wcout as long as the game runs.
        for name in ('wctune', 'wcsfx', 'wcmusic', 'wcaudio'):
            sys.modules.pop(name, None)
        collect()

    def _service_arcade_music(self):
        a = self.arcade
        if a is None or self.audio is None or not self.music_on:
            return
        if a.music_request >= 0:
            number = a.music_request
            a.music_request = -1
            if not self.audio.play_music(number, False):
                self.audio.play_music(20, True)
            else:
                a.music_one_shot = True
        elif a.music_one_shot and self.audio.music_finished():
            a.music_one_shot = False
            self.audio.play_music(20, True)

    def _play_sound(self, event):
        if not self.sfx:
            return
        number, source, priority = event
        if source < -1 or source >= len(self.w.o):
            return
        volume = 127
        if source >= 0:
            # PlaySfxWaveFileByNumber: the fixed-point vector magnitude is
            # divided by 500 before the 8-bit shift.  Distances below the
            # audible threshold do not start an effect at all.
            ob = self.w.o[source]
            player = self.w.o[0]
            magnitude = M.mag(ob.x - player.x, ob.y - player.y,
                              ob.z - player.z)
            volume = 127 - ((magnitude // 500) >> 8)
            if volume < 10:
                return
        note = target = None
        if number == 2:
            # UpdateFlightSound overrides the fly-by record before every
            # shot: it rises from note 0 to target 127.
            note = 0
            target = 127
        if number == 8:
            # SdlPlayDosSoundEffect alternates two tags for every laser or
            # neutron shot, rather than deriving the tag from the frame.
            tag = 64 + (self.rapid_fire_tag & 1)
            self.rapid_fire_tag += 1
        else:
            tag = source
        try:
            if self.audio is None:
                self.open_audio()
                if self.audio is None:
                    return
            if self.audio._output_error is not None:
                raise self.audio._output_error
            self.audio.play_effect(number, tag=tag, priority=priority,
                                   volume=volume, note=note, target=target)
        except Exception as exc:
            self._audio_failed(exc)

    def _sound_source_active(self, source):
        """Whether a queued or playing effect owns this source object."""
        for event in self.w.sfx:
            if event[1] == source:
                return True
        return self.audio is not None and self.audio.effect_active(source)

    def _service_flight_sounds(self):
        """Queue the turn-based effects driven by the flight state."""
        if not self.sfx:
            return
        w = self.w
        p = w.o[0]
        low_shields = w.damage_level() >= 3 and p.sh[0] + p.sh[1] < 10
        if low_shields:
            # update_lights starts immediately, then retriggers every ten
            # turns while the repeating alarm remains active.
            if not self.damage_alarm or w.tick % 10 == 0:
                w.sound(32)
            self.damage_alarm = True
        else:
            self.damage_alarm = False
        if self.passing_ship >= 0:
            ob = w.o[self.passing_ship]
            if ob.cls != C_SHIP and ob.cls != C_CAPITAL:
                self.passing_ship = -1
        px = p.x
        py = p.y
        pz = p.z
        near = self.previous_near
        for i in w.live:
            ob = w.o[i]
            c = ob.cls
            if i == 0 or (c != C_ASTEROID and c < C_SHIP):
                continue
            dx = ob.x - px
            dy = ob.y - py
            dz = ob.z - pz
            if c == C_ASTEROID:
                # it scrapes along the ship: 0 units away, and less than
                # 50 the turn before
                if -12800 < dx < 12800 and -12800 < dy < 12800 and \
                        -12800 < dz < 12800:
                    distance = M.mag(dx, dy, dz) >> 8
                    if distance == 0 and near[i] and \
                            not self._sound_source_active(i):
                        w.sound(6, i)
                    near[i] = distance < 50
                else:
                    near[i] = 0
            elif -0x55A00 < dx < 0x55A00 and -0x55A00 < dy < 0x55A00 and \
                    -0x55A00 < dz < 0x55A00:
                distance = M.mag(dx, dy, dz) >> 8
                if distance < 0x55A:
                    # servicetrack hides objects behind the eye or outside
                    # its view cone. The port evaluates that geometric test
                    # here instead of keeping a second screenX table.
                    vx, vy, vz = M.to_frame(p.m, dx, dy, dz)
                    visible = vz > 0 and vz * 256 >= distance * 0x94
                    if visible:
                        if self.passing_ship == -1:
                            # Predict twenty turns ahead and look for a
                            # non-positive approach dot product. Products
                            # are shifted individually like MultiplyFixed().
                            fx = ob.x + ((ob.vx * 0x1400) >> 8) - p.x
                            fy = ob.y + ((ob.vy * 0x1400) >> 8) - p.y
                            fz = ob.z + ((ob.vz * 0x1400) >> 8) - p.z
                            dot = ((fx * dx) >> 8) + ((fy * dy) >> 8) + \
                                  ((fz * dz) >> 8)
                            if dot < 0xDD:
                                self.passing_ship = i
                                self.passing_count = 10
                                if w.tick > self.flyby_cooldown:
                                    self.flyby_cooldown = w.tick + 6
                                    w.sound(2, i)
                        elif self.passing_ship == i:
                            self.passing_count -= 1
                            if self.passing_count <= 0:
                                self.passing_ship = -1

    def close(self):
        """Release the effects core before the flight module is popped."""
        self._close_audio()

    # --- assets ----------------------------------------------------------------
    def load_cockpit(self):
        self.cockpit = None
        self.ck = None
        ship = 4 if self.arcade is not None else self.w.o[0].typ
        self.hand_clip = HAND_CLIP[ship if ship < len(HAND_CLIP)
                                   else len(HAND_CLIP) - 1]
        name = 'ck%d.wc' % ship
        if self.opts.get('cockpit', 1) and D.exists(name):
            if self.ckbuf is None:
                # the cockpit's 12 KB are the flight's own: claimed at
                # flight start and given back when the flight ends. If
                # the hole is not this wide the flight flies without
                # the cockpit art instead of ending the game: the
                # device log 2026-11-27 died on this very allocation,
                # 12,308 bytes in 19,920 free. The guard below gives
                # the space view the whole screen. docs/12 12.1.
                try:
                    self.ckbuf = bytearray(D.CK_SIZE)
                except MemoryError:
                    self.ckbuf = None
            if self.ckbuf is not None:
                d = self.ckbuf
                f = D.asset(name)
                n = f.readinto(d)
                f.close()
                if n == len(d):
                    self.ck = bytes(d[4:20])
                    self.cockpit = memoryview(d)[20:]
        if self.cockpit is not None:
            k = self.ck
            self.vx0 = k[0]; self.vy0 = PIC_Y + k[1]
            self.vx1 = min(128, k[0] + k[2]); self.vy1 = self.vy0 + k[3]
        else:
            self.vx0 = 0; self.vy0 = 0
            self.vx1 = 128; self.vy1 = 112
        self.cx = (self.vx0 + self.vx1) // 2
        self.cy = (self.vy0 + self.vy1) // 2
        self.window()

    def window(self):
        """Tell the drawing functions where the space window is."""
        v = self.view
        v[4] = self.vx0
        v[5] = self.vy0
        v[6] = self.vx1
        v[7] = self.vy1
        v[8] = self.cx
        v[9] = self.cy
        v[10] = FX
        v[11] = FY
        if self.sky is not None:
            self.sky.set_view((self.vx0, self.vy0, self.vx1, self.vy1,
                               self.cx, self.cy))

    def ship_set_name(self, typ):
        n = self.ship_names.get(typ)
        if n is None:
            n = 'sh%02d.wcs' % typ
            self.ship_names[typ] = n
        return n

    def sset(self, name):
        """The first load of a name reads its table plain. The set
        dict belongs to the flight and goes with the flight."""
        s = self.sets.get(name)
        if s is None:
            if D.exists(name):
                s = D.SpriteSet(name)
            else:
                s = 0
            self.sets[name] = s
        return s

    # --- view ---------------------------------------------------------------------
    def set_view(self, f):
        """Show the world f/256 of the way from the turn before the last
        one to the last one (f = 256: the last turn itself).

        Nothing is guessed: a turn moves every object by its velocity
        after changing it (World.move) and turns the player by its rates
        (rotate_object), so stepping back (256 - f)/256 of that velocity
        and those rates lands exactly between two states the game really
        had. A guess ahead jumps back whenever a rate or a course
        changes; this cannot. The price is that a turn is fully on
        screen one turn later."""
        p = self.w.o[0]
        cam = self.cam
        m = p.m
        for i in range(9):
            cam[i] = m[i]
        self.fr = f
        g = 256 - f
        self.bk = g
        if g > 0:
            if p.rp or p.ry or p.rr:
                M.unturn256(cam, p.rp * g, p.ry * g, p.rr * g)
            self.ex = p.x - ((p.vx * g) >> 8)
            self.ey = p.y - ((p.vy * g) >> 8)
            self.ez = p.z - ((p.vz * g) >> 8)
        else:
            self.ex = p.x
            self.ey = p.y
            self.ez = p.z

    def draw_object(self, j, vis):
        """Draw object j of the table, which objects() has put on the
        screen; vis: its centre is in the window."""
        v = self.view
        t = self.table
        k = j * TABLE
        ob = self.drawn[j]
        c = ob.cls
        typ = ob.typ
        frame = 0
        flip = 0
        ang = 0
        if c >= C_SHIP:
            name = self.ship_set_name(typ)
            frame, flip, ang = M.right_shape(
                self.T, ob.m, t[k + 10], t[k + 11], t[k + 12], self.cam,
                2 if typ == 21 else 0)
        elif c == C_ASTEROID:
            name = 'fx16.wcs' if typ & 1 == 0 else 'fx17.wcs'
            # four phases, not eight: the frame cache holds that many, and
            # every frame it does not hold is read from the flash
            frame = ((self.w.tick >> 1) + (ob.counter & 3)) % 13
        elif c == C_PROJECTILE:
            name = _BOLT_SET.get(typ, 'fx06.wcs')
        elif c == C_MISSILE:
            name = 'ms.wcs'
            frame, flip, ang = M.right_shape(
                self.T, ob.m, t[k + 10], t[k + 11], t[k + 12], self.cam, 1)
        elif c == C_EXPLOSION:
            name = _EXPL_SET[min(4, typ - OT_EXPLOSION0)]
            frame = ob.turns
        elif c == C_DEBRIS:
            name, frame, flip = W.debris_shape(ob)
        elif c == C_MINE:
            name = 'fx15.wcs'
            frame = (self.w.tick >> 2) % 3
        else:
            return
        sset = self.sets.get(name)
        if sset is None:
            sset = self.sset(name)
        slot = -1
        if sset and frame < sset.n:
            v[60] = ob.scale
            v[61] = sset.res
            if G.size(v, t, sset.table, j << 8 | frame):
                cache = self.cache
                slot = cache.get(sset, frame)
                if slot < 0:
                    c = 0               # a grey point
        if slot < 0:
            # too far to resolve: a point of light, nothing to load
            if vis:
                display.setPixel(
                    t[k + 7], t[k + 8],
                    WHITE if c == C_PROJECTILE or c == C_EXPLOSION
                    else GREY)
            return
        v[65] = cache.hx[slot]
        v[66] = cache.hy[slot]
        v[67] = flip
        if ang:
            v[68] = M.icos(ang)
            v[69] = M.isin(ang)
            draw = G.turn
        else:
            v[68] = 16384
            v[69] = 0
            draw = G.turn_axis
        rad = G.place(v, t, j, G.PAR)
        if rad:
            draw(self.fb, self.pal, cache.buf[slot], G.PAR)
            ob.rad = rad

    def draw_space(self):
        w = self.w
        o = w.o
        fb = self.fb
        cam = self.cam
        G.fill_rows(fb, self.vy0, self.vy1, 0)
        # stars, then the dust; ships are drawn over both
        sk = self.sky
        me = self.view_target
        p = o[0] if me is None else me
        sk.draw_planets(fb, self.pal, self.cache, cam)
        sk.draw(fb, display, cam, self.ex, self.ey, self.ez, p, True)
        sk.draw(fb, display, cam, self.ex, self.ey, self.ez, p, False)
        v = self.view
        t = self.table
        drawn = self.drawn
        # The objects change in a turn. For the pictures in between,
        # objects() steps back along their velocity.
        if self.turned or self.fresh or me is not None:
            del drawn[:]
            k = 0
            for i in w.live:
                if i == 0 and me is None:
                    continue
                ob = o[i]
                drawn.append(ob)
                t[k] = ob.x
                t[k + 1] = ob.y
                t[k + 2] = ob.z
                t[k + 3] = ob.vx
                t[k + 4] = ob.vy
                t[k + 5] = ob.vz
                t[k + 6] = ob.radius
                k += TABLE
        v[0] = self.ex
        v[1] = self.ey
        v[2] = self.ez
        v[3] = self.bk
        target = o[o[0].target] if w.active(o[0].target) else None
        if target is not None:
            target.vis = False
        # far to near
        n = 16 + G.objects(cam, t, v, len(drawn))
        i = 16
        while i < n:
            j = v[i]
            i += 1
            if j & 64:
                j &= 63
                ob = drawn[j]
                if ob is target:        # for its brackets
                    ob.vis = True
                    ob.sx = t[j * TABLE + 7]
                    ob.sy = t[j * TABLE + 8]
                self.draw_object(j, True)
            else:
                self.draw_object(j & 63, False)

    def _game_over_turn(self):
        w = self.w
        w.tick += 1
        for i in range(NOBJ):
            ob = w.o[i]
            c = ob.cls
            if c == C_EXPLOSION:
                if not W.animate(ob):
                    w.remove(ob)
            elif c == C_DEBRIS:
                ob.counter -= 1
                if ob.counter < 0:
                    w.remove(ob)
            elif c >= C_SHIP and ob.special == SM_DYING:
                if ob.counter > 0:
                    ob.counter -= 1
                    if ob.counter == 0:
                        w.wreckage(ob)
            if ob.cls != C_NULL or i == 0:
                ob.x += ob.vx
                ob.y += ob.vy
                ob.z += ob.vz

    def _game_over_camera(self, initial=False):
        p = self.view_target
        m = p.m
        M.copy(m, self.cam)
        distance = 300 if initial else 700
        x = p.x - ((m[6] * distance) >> 6)
        y = p.y - ((m[7] * distance) >> 6)
        z = p.z - ((m[8] * distance) >> 6)
        if initial:
            self.ex = x
            self.ey = y
            self.ez = z
        else:
            self.ex += (x - self.ex) // 25
            self.ey += (y - self.ey) // 25
            self.ez += (z - self.ez) // 25

    def _draw_scaled_sprite(self, sset, frame, scale, x, y):
        slot = self.cache.get(sset, frame)
        if slot < 0:
            return
        cache = self.cache
        res = cache.res[slot]
        s16 = scale << 8
        cap = (32 * 64 << 16) // res
        if s16 > cap:
            s16 = cap
        cw = cache.w[slot]
        ch = cache.h[slot]
        hx = cache.hx[slot]
        hy = cache.hy[slot]
        rad = ((M.mag(max(hx, cw - hx), max(hy, ch - hy), 0) * s16) >> 16) + 2
        x0 = max(self.vx0, x - rad)
        x1 = min(self.vx1, x + rad + 1)
        y0 = max(self.vy0, y - rad)
        y1 = min(self.vy1, y + rad + 1)
        if x0 >= x1 or y0 >= y1:
            return
        inv = (1 << 24) // (s16 >> 8)
        p = self.p
        p[0] = x; p[1] = y
        p[2] = (hx << 16) + 0x8000; p[3] = (hy << 16) + 0x8000
        p[4] = inv; p[5] = 0; p[6] = 0; p[7] = inv
        p[8] = x0; p[9] = y0; p[10] = x1; p[11] = y1
        G.blit_rs(self.fb, self.pal, cache.buf[slot], cw, ch, p)

    def _game_over_advance(self, ch, font, widths, scale):
        if ch == 32:
            return ((6 * scale) >> 8) * 2 // 5
        frame = ch - 65
        if widths is not None and 0 <= frame < len(widths):
            return (((widths[frame] + 2) * scale) >> 8) * 2 // 5
        off, w, h, hx, hy = unpack_from('<IBBbb', font.table, frame * 8)
        return ((w + 2) * scale) >> 8

    def _draw_game_over_text(self, font, widths, distance):
        if not font:
            ui.text.centre(self.fb, GAME_OVER_TEXT, self.cy, WHITE)
            return
        scale = 0xc800 // distance
        if scale < 1:
            scale = 1
        width = 0
        for ch in GAME_OVER_TEXT:
            width += self._game_over_advance(ch, font, widths, scale)
        x = 64 - width // 2
        y = self.cy - (((scale * 16) >> 9) * 14 // 25)
        for ch in GAME_OVER_TEXT:
            if ch != 32:
                self._draw_scaled_sprite(font, ch - 65, scale, x, y)
            x += self._game_over_advance(ch, font, widths, scale)

    def game_over(self, frames=80):
        if self.arcade is None:
            return False
        w = self.w
        p = w.o[0]
        explosion = w.spawn_explosion(p, OT_EXPLOSION1, p.scale)
        if explosion is None:
            return False
        p.special = SM_DYING
        p.counter = 8
        self.view_target = p
        self.vx0 = 0; self.vy0 = 0; self.vx1 = 128; self.vy1 = 112
        self.cx = 64; self.cy = 56
        self.window()
        display.fill(0)
        self._game_over_camera(True)
        self.bk = 0
        self.fr = 256
        if self.audio is not None and self.music_on:
            self.arcade.music_request = -1
            self.arcade.music_one_shot = False
            if self.audio.play_music(22, False):
                self.arcade.game_over_music = True
        font = self.sset('ti1.wcs')
        widths = D.load('ti1wd.wc') if D.exists('ti1wd.wc') else None
        if font:
            for ch in GAME_OVER_TEXT:
                if ch != 32:
                    self.cache.get(font, ch - 65)
        ui.wait_release()
        distance = 700
        frame = 0
        while frame < frames:
            self._game_over_turn()
            self._game_over_camera()
            self.draw_space()
            if frame > 20:
                self._draw_game_over_text(font, widths, distance)
            display.poll()
            if (buttonA.justPressed() or buttonB.justPressed() or
                    buttonU.justPressed() or buttonD.justPressed() or
                    buttonL.justPressed() or buttonR.justPressed() or
                    buttonLB.justPressed() or buttonRB.justPressed() or
                    buttonMENU.justPressed()):
                break
            display.cinematic_slam()
            if distance > 100:
                distance -= 10
            frame += 1
        ui.wait_release()
        return True

    # --- instruments -----------------------------------------------------------
    def level_colour(self, val, full):
        if full <= 0 or val * 3 < full:
            return RED
        if val * 3 < full * 2:
            return YELLOW
        return GREEN

    def draw_radar(self, cx, cy, rx, ry):
        w = self.w
        p = w.o[0]
        fb = self.fb
        cam = self.cam
        o = w.o
        v = self.view
        v[12] = cx
        v[13] = cy
        v[14] = rx
        v[15] = ry
        s = self.spot
        x = p.x
        y = p.y
        z = p.z
        for i in w.live:
            ob = o[i]
            c = ob.cls
            if c < C_MISSILE or i == 0:
                continue
            if c == C_MISSILE:
                col = YELLOW
            elif i == p.target and (w.tick & 2):
                col = WHITE
            elif ob.side == SIDE_KILRATHI:
                col = RED
            elif c == C_CAPITAL:
                col = GREY
            else:
                col = BLUE
            s[0] = (ob.x - x) >> 8
            s[1] = (ob.y - y) >> 8
            s[2] = (ob.z - z) >> 8
            s[3] = col
            G.blip(fb, cam, v, s)

    def draw_cockpit(self):
        w = self.w
        p = w.o[0]
        T = self.T.f
        fb = self.fb
        font = self.font
        tg = w.o[p.target] if w.active(p.target) else None
        # gun sight and target brackets (inside the space window)
        cx = self.cx; cy = self.cy
        col = GREEN
        display.drawLine(cx - 5, cy, cx - 2, cy, col)
        display.drawLine(cx + 2, cy, cx + 5, cy, col)
        display.drawLine(cx, cy - 5, cx, cy - 2, col)
        display.drawLine(cx, cy + 2, cx, cy + 5, col)
        if tg is not None and tg.vis:
            r = min(18, max(4, getattr(tg, 'rad', 6)))
            c2 = RED if tg.side == SIDE_KILRATHI else BLUE
            x = tg.sx; y = tg.sy
            for sx_, sy_ in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                bx = x + sx_ * r
                by = y + sy_ * r
                if self.vx0 <= bx < self.vx1 and self.vy0 + 2 <= by < self.vy1 - 2:
                    display.drawLine(bx, by, bx - sx_ * 3, by, c2)
                    display.drawLine(bx, by, bx, by - sy_ * 3, c2)
        # destination marker: a small cross where the nav point lies
        if w.dest < len(w.mis.objectives):
            x, y, z = w.objective_pos(w.dest)
            lx, ly, lz = M.to_frame(self.cam, (x - self.ex) >> 8,
                                    (y - self.ey) >> 8, (z - self.ez) >> 8)
            if lz > 0:
                sx = cx + FX * lx // lz
                sy = cy + FY * ly // lz
                if self.vx0 + 2 <= sx < self.vx1 - 2 and \
                        self.vy0 + 2 <= sy < self.vy1 - 2:
                    display.drawLine(sx - 2, sy, sx + 2, sy, WHITE)
                    display.drawLine(sx, sy - 2, sx, sy + 2, WHITE)
        if w.flash:
            G.tint_rows(fb, self.vy0, self.vy1, RED)
        if self.cockpit is not None:
            G.blit_indexed(fb, self.pal, self.cockpit, 0, PIC_Y, 128, 96,
                           PIC_Y, PIC_Y + 96)
            self.draw_stick(fb)            # the stick between the knees
            self.draw_pilot_hand(fb)       # the hand grips its knob
            k = self.ck
            self.draw_radar(k[4], PIC_Y + k[5], k[6], k[7])
            lx0 = k[8] + 1; ly0 = PIC_Y + k[9] + 1
            rx0 = k[12] + 1; ry0 = PIC_Y + k[13] + 1
            vw = max(12, k[10] - k[8] - 2)
            display.drawFilledRectangle(lx0, ly0, vw, k[11] - k[9] - 2, 0)
            display.drawFilledRectangle(rx0, ry0, max(12, k[14] - k[12] - 2),
                                        k[15] - k[13] - 2, 0)
        else:
            display.drawFilledRectangle(0, 96, 128, 16, 0)
            self.draw_radar(64, 104, 7, 7)
            display.drawRectangle(56, 96, 17, 16, DGREY)
            lx0 = 2; ly0 = 97; rx0 = 76; ry0 = 97; vw = 50
        # left display: own shields and armour
        self.draw_status(p, lx0, ly0, vw)
        # right display: the target
        if tg is not None:
            name = self.T.names[tg.typ]
            font.draw(fb, name[:6], rx0 + 1, ry0, RED if tg.side == 1
                      else BLUE)
            if self.cockpit is not None:
                self.draw_status(tg, rx0, ry0 + 7, vw)
                rng = w.dist(p, tg)
                font.draw(fb, num(min(99999, rng)), rx0 + 1, ry0 + 25,
                          GREY)
            else:
                self.draw_status(tg, rx0 + 26, ry0 - 1, 22)
        if self.cockpit is not None and not (self.turned or self.fresh):
            # The bars above and below the picture change with the turns.
            # In between they are still on the screen: nothing draws over
            # them, and the display keeps what was drawn.
            if self.arcade is not None:
                self.draw_arcade(False)
            return
        # bottom bar
        y = 113
        display.drawFilledRectangle(0, 112, 128, 16, 0)
        font.draw(fb, b'SET ' + num((p.speed >> 8) * 10), 1, y, GREEN)
        kps = (M.mag(p.vx, p.vy, p.vz) >> 8) * 10
        font.draw(fb, b'KPS ' + num(kps), 44, y,
                  ORANGE if p.special == SM_AFTERBURNER else GREEN)
        nm = w.missile_count(p)
        font.draw(fb, b'MSL ' + num(nm), 92, y, YELLOW if nm else DGREY)
        y = 121
        font.draw(fb, b'GUN', 1, y, GREY)
        rect = display.drawFilledRectangle
        G.bar(rect, 18, y + 1, 24, 4, p.energy, 100, BLUE)
        font.draw(fb, b'FUEL', 46, y, GREY)
        G.bar(rect, 66, y + 1, 22, 4, max(0, p.fuel),
              T[D.T_LIFETIME][p.typ], ORANGE)
        if w.landing_ok:
            font.draw(fb, b'LAND', 96, y, GREEN)
        elif (w.tick & 8) and w.autopilot_ok() == 0:
            font.draw(fb, b'AUTO', 96, y, WHITE)
        # top bar: radio and status messages
        if self.cockpit is not None:
            display.drawFilledRectangle(0, 0, 128, PIC_Y, 0)
        if self.arcade is None and self.msg is None and w.messages:
            self.msg = w.messages.pop(0)
            self.msg_time = 25              # turns
            self.msg_lines = font.wrap(self.msg[0], 126)[:2]
        if self.msg is not None:
            yy = 1
            for ln in self.msg_lines:
                font.draw(fb, ln, 1, yy, self.msg[1])
                yy += 7
            if self.turned:
                self.msg_time -= 1
            if self.msg_time <= 0:
                self.msg = None
        elif self.arcade is None and w.dest < len(w.mis.objectives):
            ob = w.mis.objectives[w.dest]
            x, y, z = w.objective_pos(w.dest)
            d = M.mag((x - p.x) >> 8, (y - p.y) >> 8, (z - p.z) >> 8)
            font.draw(fb, ob[2][:30], 1, 1, DGREY)
            font.draw(fb, num(d // 10) + b' klicks', 1, 8, DGREY)
        if self.arcade is not None:
            self.draw_arcade()

    def draw_arcade(self, bar=True):
        a = self.arcade
        fb = self.fb
        if bar:
            display.drawFilledRectangle(0, 0, 128, PIC_Y, 0)
            self.font.draw(fb, a.score_line, 1, 1, YELLOW)
            self.font.draw(fb, a.time_line, 1, 8, GREEN)
        if a.countdown:
            line = a.mission_line if self.w.wave == -1 else a.wave_line
            ui.small.centre(fb, line, 48, WHITE)
            ui.small.centre(fb, a.bonus_line, 58, YELLOW)

    def draw_status(self, ob, x, y, w):
        """Shield and armour gauges of a ship in a w x 24 box."""
        f = self.T.f
        t = ob.typ
        lc = self.level_colour
        bar = G.bar
        rect = display.drawFilledRectangle
        sh = ob.sh
        ar = ob.ar
        bw = w - 4
        half = bw // 2 - 1
        x += 2
        # fore shield / front armour / rear armour / aft shield
        bar(rect, x, y + 1, bw, 2, sh[0], f[D.T_SHIELD_F][t], BLUE)
        k = f[D.T_ARMOR_F][t]
        bar(rect, x, y + 5, bw, 3, ar[0], k, lc(ar[0], k))
        k = f[D.T_ARMOR_L][t]
        bar(rect, x, y + 9, half, 3, ar[2], k, lc(ar[2], k))
        k = f[D.T_ARMOR_RT][t]
        bar(rect, x + 2 + half, y + 9, half, 3, ar[3], k, lc(ar[3], k))
        k = f[D.T_ARMOR_R][t]
        bar(rect, x, y + 13, bw, 3, ar[1], k, lc(ar[1], k))
        bar(rect, x, y + 18, bw, 2, sh[1], f[D.T_SHIELD_A][t], BLUE)

    def pilot_hand_pose(self):
        """determine_pilot_hand (cockpt.c:2634-2662): the pose of the
        hand from the stick, yaw beating pitch. C divisions truncate
        toward zero, hence tdiv. yaw 1..4 maps to frames 9..12 and yaw
        -1..-4 to 5..8; pitch 1..4 to 13..16 and -1..-4 to 1..4; a dead
        stick, or a deflection below two notches, is the centred frame
        0."""
        yaw = tdiv(self.st_y, 2)
        pitch = tdiv(self.st_x, 2)
        if yaw:
            if yaw > 0:
                pose = yaw + 8
                return 12 if pose > 12 else pose
            pose = 4 - yaw
            return 8 if pose > 8 else pose
        if pitch:
            if pitch > 0:
                pose = pitch + 12
                return 16 if pose > 16 else pose
            pose = -pitch
            return 4 if pose > 4 else pose
        return 0

    def draw_pilot_hand(self, fb):
        """The hand on the stick and the sleeve that comes with it
        (pil03.wcs, PILOTANM.VGA section 3) over the cockpit art. The
        pose frame is blitted so its hot spot - the grip pixel - lands
        on the fixed origin; the sleeve, frame 17, follows at the pose's
        offset; both are cut to the ship's hand rectangle, as the
        original clips them to the hand bounds. The pose frame is read
        again only when the pose changes."""
        if self.handset is None:
            return
        pose = self.pilot_hand_pose()
        if pose != self.hand_pose:
            off, w, h, hx, hy = self.hand_tab[pose]
            self.handset.read(off, self.hand_mv)
            self.hand_pose = pose
            self.hand_hw = (w, h, hx, hy)
        w, h, hx, hy = self.hand_hw
        x0, x1, y0, y1 = self.hand_clip
        G.blit_indexed_clip(fb, self.pal, self.hand_buf, HAND_GX - hx,
                            HAND_GY - hy, w, h, x0, x1, y0, y1)
        if not self.sleeve_ready:
            off, w, h, hx, hy = self.hand_tab[17]
            self.handset.read(off, self.sleeve_mv)
            self.sleeve_w, self.sleeve_h = w, h
            self.sleeve_hx, self.sleeve_hy = hx, hy
            self.sleeve_ready = True
        dx, dy = HAND_SO[pose]
        G.blit_indexed_clip(fb, self.pal, self.sleeve_buf,
                            HAND_GX + dx - self.sleeve_hx,
                            HAND_GY + dy - self.sleeve_hy,
                            self.sleeve_w, self.sleeve_h, x0, x1, y0, y1)

    def draw_stick(self, fb):
        """The joystick between the pilot's knees. The original flight
        data holds no stick: PCSHIP section 4 is the pilot's damage
        overlay and section 1 a cutaway for the scenes, so animate_pilot
        just moves the hand over the baked seat. The device draws the
        stick under the hand - base plate, shaft, red ball - and the
        ball follows the pitch/yaw axes the hand pose reads from, so the
        whole stick bends with the input. Drawn before the hand, which
        then grips the ball; only display primitives, nothing allocated
        while flying."""
        kx, ky = stick_knob(self.st_x, self.st_y)
        display.drawFilledRectangle(STICK_BASE[0], STICK_BASE[1],
                                    STICK_BASE[2], STICK_BASE[3], DGREY)
        display.drawLine(STICK_PIVOT[0], STICK_PIVOT[1], kx, ky, DGREY)
        display.drawFilledRectangle(kx - 1, ky - 1, 3, 3, RED)

    def draw(self):
        self.draw_space()
        self.draw_cockpit()

    # --- input -------------------------------------------------------------------
    def next_target(self):
        """Cycle through the hostile ships, then everything else."""
        w = self.w
        p = w.o[0]
        o = w.o
        start = p.target if p.target > 0 else 0
        for want_enemy in (True, False):
            for k in range(1, NSHIP):
                i = (start + k - 1) % (NSHIP - 1) + 1
                ob = o[i]
                if ob.cls >= C_SHIP and ob.special != SM_DYING and \
                        (ob.side == SIDE_KILRATHI) == want_enemy:
                    if i != p.target or not want_enemy:
                        p.target = i
                        w.say(b'Target: ' + self.T.names[ob.typ], WHITE)
                        return
        p.target = -1

    def auto_target(self):
        """Without a target, lock the hostile nearest the gun sight."""
        w = self.w
        p = w.o[0]
        if w.active(p.target):
            return
        best = -1
        bf = -200
        for i in range(1, NSHIP):
            ob = w.o[i]
            if ob.cls >= C_SHIP and ob.side == SIDE_KILRATHI and \
                    ob.special != SM_DYING:
                w.ship_vs_ship(p, ob)
                if w.FACE > bf:
                    bf = w.FACE
                    best = i
        p.target = best

    def do_autopilot(self):
        if self.arcade is not None:
            return
        w = self.w
        why = w.autopilot_ok()
        if why == 1:
            w.say(b'Autopilot: enemies near', RED)
        elif why == 2:
            w.say(b'Autopilot: hazard near', RED)
        else:
            why = w.autopilot()
            if why:
                self.cache_flush_view()
            if why == 0:
                w.say(b'Autopilot: destination reached', YELLOW)
            elif why == 1:
                w.say(w.mis.objectives[w.dest][2], GREEN)
            elif why == 2:
                w.say(b'Autopilot stopped: enemies ahead', RED)
            else:
                h = w.in_hazard()
                w.say(b'Autopilot stopped: ' +
                      (b'mines' if h is not None and
                       h[4] == OT_MINE_FIELD else b'asteroids') +
                      b' ahead', RED)

    def cache_flush_view(self):
        for i in self.w.live:
            self.w.o[i].vis = False

    def latch(self):
        """Note the button events of this frame. Turns come less often
        than frames, and a tap that begins and ends between two turns
        must not be lost; controls() uses up what is noted here."""
        sh = keys.shift_down()
        if sh:
            self.l_b = True
        if keys.key(keys.TGT).justPressed() and (
                not keys.SHIFT_REQ[keys.TGT] or sh):
            self.l_up = True
        if keys.key(keys.AUTO).justPressed() and (
                not keys.SHIFT_REQ[keys.AUTO] or sh):
            self.l_dn = True
        if keys.wanted(keys.FIRE):
            self.l_a = True

    def controls(self):
        """Player input for one turn (HandleSpaceFlightControls)."""
        w = self.w
        p = w.o[0]
        f = self.T.f
        t = p.typ
        up = keys.key(keys.M_UP).pressed()
        dn = keys.key(keys.M_DOWN).pressed()
        lf = keys.key(keys.M_LEFT).pressed()
        rt = keys.key(keys.M_RIGHT).pressed()
        b = keys.shift_down()
        # The pilot stick for the hand overlay, read off the mapped
        # keys - the art mirrors the MOVE lines of the mapping, so a
        # remap moves the stick with them, and it is unaffected by the
        # 'invert' option. Like the original key handling (main.c:798-
        # 898) a turn steps the held axis one notch toward +-9 and the
        # opposite key first snaps the axis to centre; letting go returns
        # it to centre (main.c:1014-1034). Roll is not on the stick:
        # determine_pilot_hand only reads x and y.
        if up:
            if self.st_x < 0:
                self.st_x = 0
            elif self.st_x < 9:
                self.st_x += 1
        elif dn:
            if self.st_x > 0:
                self.st_x = 0
            elif self.st_x > -9:
                self.st_x -= 1
        else:
            self.st_x = 0
        if rt:
            if self.st_y < 0:
                self.st_y = 0
            elif self.st_y < 9:
                self.st_y += 1
        elif lf:
            if self.st_y > 0:
                self.st_y = 0
            elif self.st_y > -9:
                self.st_y -= 1
        else:
            self.st_y = 0
        want_p = 0
        want_y = 0
        want_r = 0
        if b or self.l_b:
            self.b_held += 1
            # the shift key held: its target and autopilot taps were
            # noted between turns by latch()
            if self.l_up:
                self.next_target()
                self.b_combo = True
            if self.l_dn:
                self.do_autopilot()
                self.b_combo = True
        # Read both roll buttons even when shift is not held.  Otherwise
        # a short-circuit read leaves their PC edges pending and a later
        # shifted turn can inherit an old tap.
        roll_l = keys.key(keys.ROLL_L).pressed()
        roll_r = keys.key(keys.ROLL_R).pressed()
        if b:
            # Roll is a shifted gesture whatever SHIFT_REQ says for
            # it: the MOVE LEFT and RIGHT lines already drive yaw
            # without the shift on the same default keys, so an
            # unshifted roll there would fight them; the options
            # screen therefore does not offer the roll lines for the
            # shift toggle (options.GATE_LO, options.GATE_HI).
            if roll_l:
                want_r = f[D.T_ROLL][t]
                self.b_combo = True
            if roll_r:
                want_r = -f[D.T_ROLL][t]
                self.b_combo = True
        else:
            if self.b_held and not self.b_combo:
                if w.fire_missile(p) is None:
                    w.say(b'No missile', RED)
            self.b_held = 0
            self.b_combo = False
            inv = -1 if self.opts.get('invert', 0) else 1
            if up:                      # stick forward: the nose drops
                want_p = f[D.T_PITCH][t] * inv
            if dn:
                want_p = -f[D.T_PITCH][t] * inv
            if lf:
                want_y = f[D.T_YAW][t]
            if rt:
                want_y = -f[D.T_YAW][t]
        # Sample FIRE even when the latch already requests guns; the latch
        # is game state, not a reason to strand the button's input edge.
        fire = keys.wanted(keys.FIRE)
        if self.l_a:
            fire = True
        self.l_b = self.l_up = self.l_dn = self.l_a = False
        # the stick moves the rates a third of the way each turn
        p.rp += self._ease(p.rp, want_p)
        p.ry += self._ease(p.ry, want_y)
        p.rr += self._ease(p.rr, want_r)
        # The bumpers, read through the mapping. Afterburner outranks
        # throttle outranks brake, as the old LB + RB / RB / LB chain
        # did; the gesture itself is the shift key plus the ABURN line
        # now (wckeys.py header), so both bumpers together on their
        # default keys brake and throttle at once and net out to
        # nothing.
        # Read every bumper action before choosing the priority branch.
        # The branch itself still gives afterburner, then throttle, then brake.
        aburn = keys.wanted(keys.ABURN)
        throttle = keys.wanted(keys.THROTTLE)
        brake = keys.wanted(keys.BRAKE)
        if aburn:
            if p.fuel > 0:
                # your_afterburner: eight turns initially, then a two-turn
                # continuation.  While the timer is above two the reference
                # returns before both fire_afterburner and its sound.
                if p.special != SM_AFTERBURNER or p.abtimer == 0:
                    time = 8
                elif p.abtimer > 2:
                    time = 0
                else:
                    time = 2
                if time:
                    p.special = SM_AFTERBURNER
                    p.abtimer = time
                    if w.tick + 6 < self.afterburner_sound_deadline:
                        self.afterburner_sound_deadline = 0
                    if w.tick > self.afterburner_sound_deadline:
                        self.afterburner_sound_deadline = w.tick + 6
                        w.sound(12)
        elif throttle:
            w.celerate(p, 0x100)
        elif brake:
            w.celerate(p, -0x100)
        if self.arcade is None and w.result == 0 and keys.wanted(keys.EJECT):
            # EJECT by button, straight out as ThumbCommander's EJECT
            # key does; the flight computer's EJECT keeps its confirm
            # (pause() below).
            w.result = R_EJECTED
        if fire:
            w.fire_guns(p)
        self.auto_target()

    def _ease(self, cur, want):
        d = want - cur
        if d == 0:
            return 0
        step = max(2, abs(d) // 2)
        if d > step:
            return step
        if d < -step:
            return -step
        return d

    # --- loop -----------------------------------------------------------------------
    def frame(self):
        """One picture, and a game turn whenever one is due by the clock
        (see TURN_MS). Returns the flight result (0 while flying).

        If a frame takes longer than a turn, every frame runs one turn
        and the game slows down; it never runs two turns to catch up.
        """
        w = self.w
        self.latch()
        ms = self.turn_ms
        now = ticks_ms()
        dt = ticks_diff(now, self.t_last)
        self.t_last = now
        if 50 < dt < 1000:              # (longer: the flight computer)
            self.slow += 1
            if dt > self.worst:
                self.worst = dt
        late = ticks_diff(now, self.due) if PACE else 0
        if late >= 0:
            if late > ms:               # a pause or a slow frame: start anew
                self.due = ticks_add(self.due, late)
                late = 0
            self.due = ticks_add(self.due, ms)
            self.turned = True
            self.controls()
            w.update()
            if self.arcade is not None and w.result == 0:
                event = self.arcade.turn()
                if event == 4:
                    w.result = R_DEAD
                elif event == 1:
                    if w.wave == -1:
                        w.result = R_LANDED
                    else:
                        self.arcade.wave += 1
            self._service_flight_sounds()
            self.sky.turn(w.o[0])
            if w.tick % 8 == 0:
                w.check_sphere()
            if w.sfx:
                if self.sfx:
                    for event in w.sfx:
                        self._play_sound(event)
                del w.sfx[:]
            if self.tune is not None:
                self.tune.turn()
            if w.shake == 3 and rumble and self.opts.get('rumble', 1):
                rumble(40)
            if w.tick % 64 == 0:
                collect()
        else:
            self.turned = False
            late += ms                  # time since the last turn was due
        if self.arcade is not None:
            self._service_arcade_music()
        self.set_view(min(256, late * 256 // ms) if PACE else 256)
        self.draw()
        self.fresh = False
        self.pictures += 1
        return w.result

    def rates(self):
        """(pictures, turns) per second since the flight began, x10.
        Time spent in the flight computer counts, so read it after a
        flight without long pauses."""
        ms = max(1, ticks_diff(ticks_ms(), self.t0))
        return self.pictures * 10000 // ms, self.w.tick * 10000 // ms

    # --- pause menu ------------------------------------------------------------------
    def training_pause(self):
        sel = 0
        while True:
            self.draw()
            sel = ui.menu(b'TRAINING SIMULATOR', [
                b'Resume',
                b'Cockpit: on' if self.opts.get('cockpit', 1)
                else b'Cockpit: off',
                b'Music: on' if self.music_on else b'Music: off',
                b'End simulator'], sel, True)
            if sel <= 0:
                return 0
            if sel == 1:
                self.opts['cockpit'] = 0 if self.opts.get('cockpit', 1) else 1
                self.load_cockpit()
            elif sel == 2:
                self.toggle_music()
            elif sel == 3:
                self.draw()
                if ui.menu(b'END SIMULATOR?', [b'No', b'Yes'], 0, True) == 1:
                    return R_ABORT

    def pause(self):
        """In-flight computer. Returns a flight result (0 = keep flying)."""
        self.fresh = True               # the menus draw over everything
        if self.arcade is not None:
            return self.training_pause()
        w = self.w
        p = w.o[0]
        sel = 0
        while True:
            self.draw()
            sel = ui.menu(b'FLIGHT COMPUTER', [
                b'Resume', b'Autopilot', b'Nav map', b'Communications',
                b'Guns', b'Missiles',
                b'Cockpit: on' if self.opts.get('cockpit', 1)
                else b'Cockpit: off',
                b'Music: on' if self.music_on else b'Music: off',
                b'Eject', b'Abort mission'], sel, True)
            if sel <= 0:
                return 0
            if sel == 1:
                self.do_autopilot()
                return 0
            if sel == 2:
                self.nav_map()
            elif sel == 3:
                if self.comm():
                    return 0
            elif sel == 4:
                self.select_weapons(C_PROJECTILE, b'GUNS')
            elif sel == 5:
                self.select_weapons(C_MISSILE, b'MISSILES')
            elif sel == 6:
                self.opts['cockpit'] = 0 if self.opts.get('cockpit', 1) else 1
                self.load_cockpit()
            elif sel == 7:
                self.toggle_music()
            elif sel == 8:
                self.draw()
                if ui.menu(b'EJECT?', [b'No', b'Yes, eject'], 0, True) == 1:
                    return R_EJECTED
            elif sel == 9:
                self.draw()
                if ui.menu(b'ABORT?', [b'No', b'Yes, give up'], 0,
                           True) == 1:
                    return R_ABORT

    def toggle_music(self):
        """The option 'flight music', from within the flight. The player
        is built anew, with or without the music's code and buffers."""
        self.opts['music'] = 0 if self.music_on else 1
        self._close_audio()
        self.open_audio()
        if self.opts['music'] and not self.music_on:
            if self.sfx:
                ui.message(b'MUSIC', b'Not enough memory for the music.')
            else:
                ui.message(b'MUSIC', b'The sound is switched off.')

    def nav_map(self):
        w = self.w
        p = w.o[0]
        fb = self.fb
        display.fill(0)
        ui.frame_title(b'NAV MAP')
        ui.draw_map(w.mis, 13, 62, p.x >> 8, p.z >> 8, w.dest)
        y = 78
        objs = w.mis.objectives
        for i in range(min(6, len(objs))):
            o = objs[i]
            col = ui.GREEN if o[3] & 1 else \
                (ui.YELLOW if i == w.dest else 0xBDF7)
            self.font.draw(fb, o[2][:31], 3, y, col)
            y += 7
        ui.wait_key()

    def comm(self):
        """Orders for the wingman and the landing request."""
        w = self.w
        self.draw()
        k = ui.menu(b'COMMUNICATIONS', [
            b'Break and attack', b'Form on my wing', b'Attack my target',
            b'Request landing'], 0, True)
        if k < 0:
            return False
        wm = w.o[w.wingman] if w.wingman >= 0 else None
        if k == 3:
            home = w.find_ship(w.mis.home_ship)
            if home < 0 or w.dist(w.o[0], w.o[home]) > 12000:
                w.say(b'No carrier in range', RED)
            elif w.enemies_left():
                w.say(b'Negative, hostiles in the area', RED)
            else:
                w.landing_ok = True
                w.say(b'Cleared to land', GREEN)
            return True
        if wm is None or not w.active(w.wingman):
            w.say(b'No wingman', RED)
            return True
        if k == 0:
            w.engage_ok = True
        elif k == 1:
            w.engage_ok = False
        else:
            w.engage_ok = True
            if w.active(w.o[0].target):
                wm.target = w.o[0].target
                wm.objective = ai.O_ENGAGE
        self.brain.message(wm, 0)
        return True

    def select_weapons(self, cls, title):
        """Choose which guns fire together / which missile goes next."""
        p = self.w.o[0]
        f = self.T.f
        while True:
            idx = [k for k in range(len(p.weapons))
                   if f[D.T_CLASS][p.weapons[k][0]] == cls]
            if not idx:
                self.w.say(b'None left', RED)
                return
            items = []
            for k in idx:
                wpn = p.weapons[k]
                items.append((b'[ ] ' if wpn[2] else b'[x] ') +
                             self.T.names[wpn[0]][:14])
            self.draw()
            k = ui.menu(title, items, 0, True)
            if k < 0:
                return
            wpn = p.weapons[idx[k]]
            if cls == C_MISSILE:
                # the chosen type becomes the next one off the rail
                for j in idx:
                    p.weapons[j][2] = 0 if p.weapons[j][0] == wpn[0] else 1
                return
            wpn[2] ^= 1
