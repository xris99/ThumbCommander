# sky.py - the backdrop of a flight: space dust and stars.
#
# Behaviour follows the original (wc1-re src/spc.c update_star_field,
# start_dust; src/geom.c); the specks
# are plain pixels and streaks:
#
# - Dust: 15 specks in space. One that is behind the ship, outside the
#   view, nearer than the ship's radius or further than 1400 units is
#   placed ahead again with chance 2/8 per turn: at a distance that grows
#   with the forward speed, off the axis by up to half that distance, led
#   by ten turns of the ship's sideways motion. They stand still, so the
#   ship flies through them. This port draws each as a streak from where
#   it was half a turn ago, so the speed shows.
# - Stars: directions only (no parallax). A star that leaves the view is
#   put back just beyond the edge the view is turning towards (the
#   original uses 45 degrees on the turning axis and a random angle on
#   the other). Here every lost star returns in the same turn, between
#   the edge and one turn's rotation beyond it, and the random angle
#   stays inside the view, so the field stays full while turning.

from array import array
from random import randint
from math import atan
from struct import unpack_from
import sys
import wcmath as M
import wcdata as D
import wcgfx as G
if sys.implementation.name == 'cpython':
    from wcpix import stars, dust, lost, enter
else:
    from wcasm import stars, dust, lost, enter

# how many there are; the functions in wcasm.py know these numbers too
NDUST = const(15)
NSTAR = const(26)

LGREY = const(0xC618)
GREY = const(0x8410)
DGREY = const(0x4208)
DDGREY = const(0x2104)
STAR_TINTS = (0x9EFF, 0xFFB5, 0xFE79)


class Sky:
    def __init__(self, player, fx, fy, view):
        self.fx = fx
        self.fy = fy
        # for the assembler functions: the window, its centre and the
        # focal lengths, then the eye and its motion, then room for one
        # vector; a place and a radius; what dust() finds out
        self.box = array('i', [0] * 17)
        self.four = array('i', [0] * 4)
        self.seen = array('i', [0] * (NDUST * 5))
        self.set_view(view)
        # half the view's opening angle, in degrees
        self.ah = int(atan((self.vx1 - self.vx0) / 2 / fx) * 57.3)
        self.av = int(atan((self.vy1 - self.vy0) / 2 / fy) * 57.3)
        # --- stars, 5 numbers each: unit direction x 16384; colour, and
        # 65536 for a faint cross around it; state (0 in view, 1 lost,
        # 2.. placed beyond the edge for that many turns)
        self.sd = array('i', [0] * (NSTAR * 5))
        m = player.m
        for i in range(NSTAR):
            self._star_on_screen(i, m)
            k = randint(0, 99)
            if k < 52:
                c = DGREY
            elif k < 82:
                c = GREY
            elif k < 95:
                c = LGREY
            else:
                c = STAR_TINTS[k % 3] | 65536
            self.sd[i * 5 + 3] = c
        # --- dust: positions in world units x 256, like the ships
        self.dp = array('i', [0] * (NDUST * 3))
        for i in range(NDUST):
            self._place_dust(i, player)
        self.pp = None
        self.ps = None

    # --- set-up -----------------------------------------------------------
    def set_view(self, view):
        """The space window: x0, y0, x1, y1 and its centre."""
        self.vx0, self.vy0, self.vx1, self.vy1, self.cx, self.cy = view
        for i in range(6):
            self.box[i] = view[i]
        self.box[6] = self.fx
        self.box[7] = self.fy

    def _star_on_screen(self, i, m):
        """A random direction inside the view of matrix m."""
        sx = randint(self.vx0, self.vx1 - 1) - self.cx
        sy = randint(self.vy0, self.vy1 - 1) - self.cy
        a = (sx << 14) // self.fx
        b = (sy << 14) // self.fy
        x = (a * m[0] + b * m[3]) // 16384 + m[6]
        y = (a * m[1] + b * m[4]) // 16384 + m[7]
        z = (a * m[2] + b * m[5]) // 16384 + m[8]
        self._set_star(i, x, y, z)

    def _set_star(self, i, x, y, z):
        n = M.mag(x, y, z)
        if n == 0:
            n = 1
        j = i * 5
        self.sd[j] = x * 16383 // n
        self.sd[j + 1] = y * 16383 // n
        self.sd[j + 2] = z * 16383 // n

    def _place_dust(self, i, p):
        """start_dust: ahead of the ship, spread by the forward speed."""
        vx, vy, vz = M.to_frame(p.m, p.vx >> 8, p.vy >> 8, p.vz >> 8)
        vx *= 10
        vy *= 10
        vz *= 10
        r = p.radius
        if vz >= 0:
            dist = (randint(0, vz) + r) * 2 + randint(0, 350)
            half = dist >> 1
            side = vx + randint(-half, half)
            up = vy + randint(-half, half)
        else:
            dist = randint(0, 40) + r
            half = dist >> 1
            side = vx + 2 * randint(-half, half)
            up = vy + 2 * randint(-half, half)
        m = p.m
        j = i * 3
        dp = self.dp
        dp[j] = p.x + ((m[6] * dist + m[0] * side + m[3] * up) >> 6)
        dp[j + 1] = p.y + ((m[7] * dist + m[1] * side + m[4] * up) >> 6)
        dp[j + 2] = p.z + ((m[8] * dist + m[2] * side + m[5] * up) >> 6)

    def load_planets(self, campaign, series):
        self.ps = None
        pp = self.pp
        if pp is not None:
            for i in range(4):
                pp[12 + i] = -1
        if not 1 <= series <= 13 or not D.exists('planets.wcs'):
            return
        name = 'camp%d.wc' % campaign
        if not D.exists(name):
            return
        f = D.asset(name)
        head = f.read(5)
        if len(head) != 5 or head[:4] != b'WCC1' or head[4] == 0:
            f.close()
            return
        n = head[4]
        sizes = f.read(n * 2)
        if len(sizes) != n * 2 or \
                (sizes[0] | sizes[1] << 8) < series * 32:
            f.close()
            return
        f.seek(5 + n * 2 + (series - 1) * 32)
        raw = f.read(32)
        f.close()
        if len(raw) != 32:
            return
        if pp is None:
            pp = self.pp = array('h', [0] * 16)
        m = M.matrix()
        any_frame = False
        for i in range(4):
            picture, yaw, pitch, roll = unpack_from('<4h', raw, i * 8)
            if picture < 0:
                pp[12 + i] = -1
                continue
            frame = picture if picture < 12 else picture - 1
            pp[12 + i] = frame
            any_frame = True
            M.identity(m)
            M.yaw(m, -yaw)
            M.fix(m)
            M.pitch(m, -pitch)
            M.fix(m)
            M.roll(m, roll)
            M.fix(m)
            j = i * 3
            pp[j] = m[6]
            pp[j + 1] = m[7]
            pp[j + 2] = m[8]
        if not any_frame:
            return
        self.ps = D.SpriteSet('planets.wcs')
        for i in range(4):
            if not self.ps.has(pp[12 + i]):
                pp[12 + i] = -1

    # --- once per game turn ---------------------------------------------
    def turn(self, p):
        # stars that left the view come back where the view is going
        if p.rp or p.ry:
            m = p.m
            sines = M.SIN
            sd = self.sd
            four = self.four
            ah = self.ah
            av = self.av
            ary = abs(p.ry)
            arp = abs(p.rp)
            for i in range(0, NSTAR * 5, 5):
                o = sd[i + 4]
                if o == 0:
                    continue
                if o >= 2:
                    # placed beyond the edge, waiting to come into view;
                    # given up after a dozen turns
                    sd[i + 4] = o + 1
                    if o < 12:
                        continue
                # the axis to enter from, weighted by how fast each turns
                if arp and randint(1, arp + ary) <= arp:
                    pi = av + randint(1, arp)
                    if p.rp < 0:
                        pi = -pi
                    ya = randint(-ah, ah)
                else:
                    ya = ah + randint(1, ary)
                    if p.ry < 0:
                        ya = -ya
                    pi = randint(-av, av)
                four[0] = sines[pi % 360]
                four[1] = sines[(pi + 90) % 360]
                four[2] = sines[ya % 360]
                four[3] = sines[(ya + 90) % 360]
                enter(m, sd, i, four)
                sd[i + 4] = 2
        # dust that is out of reach is set up ahead again
        k = self.four
        k[0] = p.x
        k[1] = p.y
        k[2] = p.z
        k[3] = p.radius
        gone = lost(p.m, self.dp, self.box, k)
        i = 0
        while gone:
            if gone & 1 and randint(0, 7) < 2:
                self._place_dust(i, p)
            gone >>= 1
            i += 1

    # --- every picture ----------------------------------------------------
    def draw_planets(self, fb, pal, cache, cam):
        ss = self.ps
        if ss is None:
            return
        pp = self.pp
        fx = self.fx; fy = self.fy
        cx = self.cx; cy = self.cy
        x0 = self.vx0; x1 = self.vx1; y0 = self.vy0; y1 = self.vy1
        for i in range(4):
            frame = pp[12 + i]
            if frame < 0:               # load_planets has looked at the rest
                continue
            j = i * 3
            vx, vy, vz = M.to_frame(cam, pp[j], pp[j + 1], pp[j + 2])
            if vz < 9472:
                continue
            sx = cx + fx * vx // vz
            sy = cy + fy * vy // vz
            k = frame * 8
            w = ss.table[k + 4]
            h = ss.table[k + 5]
            if sx < x0 - w or sx > x1 + w or sy < y0 - h or sy > y1 + h:
                continue
            slot = cache.get(ss, frame)
            if slot < 0:
                continue
            G.blit_indexed(fb, pal, cache.buf[slot],
                           sx - cache.hx[slot], sy - cache.hy[slot],
                           w, h, y0, y1)

    def draw(self, fb, display, cam, ex, ey, ez, p, back):
        """back: the stars; else the dust."""
        k = self.box
        if back:
            stars(fb, cam, self.sd, k)
            return
        k[8] = ex
        k[9] = ey
        k[10] = ez
        k[11] = p.vx >> 9               # half of its way in a turn
        k[12] = p.vy >> 9
        k[13] = p.vz >> 9
        s = self.seen
        n = dust(cam, self.dp, k, s)
        i = 0
        while i < n:
            x = s[i]
            y = s[i + 1]
            sx = s[i + 2]
            sy = s[i + 3]
            z = s[i + 4]
            i += 5
            c = LGREY if z < 180 else GREY if z < 520 else DGREY
            if x != sx or y != sy:
                display.drawLine(x, y, sx, sy, DGREY if z < 520 else DDGREY)
            if z < 110:                 # near: 2 x 2
                display.drawFilledRectangle(sx, sy, 2, 2, c)
            else:
                display.setPixel(sx, sy, c)
