# wcpix.py - the assembler functions of wcasm.py for the PC, in Python.
#
# The Thumby never loads this file. What the functions do, and their
# parameters, is explained in wcasm.py; change the two together.
# tool/wc1_asm.py compares them.

from math import sqrt


# Plain access instead of the emulation's pointer objects: faster, and a
# read outside the picture is an error instead of a zero.
def ptr8(a):
    return a


def ptr16(a):
    return memoryview(getattr(a, '_data', a)).cast('B').cast('H')


def ptr32(a):
    return getattr(a, '_data', a)


def fill(fb, col: int, first: int, groups: int):
    f = ptr16(fb)
    i = first << 4
    n = i + (groups << 4)
    while i < n:
        f[i] = col
        i += 1


def spans(fb, pal, src, par):
    f = ptr16(fb)
    pl = ptr16(pal)
    s = ptr8(src)
    p = ptr32(par)
    di = p[0]
    si = p[1]
    w = p[2]
    h = p[3]
    while h > 0:
        e = si + w
        while si < e:
            pix = s[si]
            if pix != 0:
                f[di] = pl[pix]
            si += 1
            di += 1
        si += p[4]
        di += p[5] >> 1
        h -= 1


def turn(fb, pal, src, par):
    f = ptr16(fb)
    pl = ptr16(pal)
    s = ptr8(src)
    p = ptr32(par)
    di = p[0]
    a = p[6]
    c = p[7]
    um = p[10]
    vm = p[11]
    sw = p[12]
    h = p[2]
    while h > 0:
        u = p[4]
        v = p[5]
        n = p[1]
        while n > 0 and (u | v | (um - u) | (vm - v)) < 0:
            u += a
            v += c
            di += 1
            n -= 1
        while n > 0 and (u | v | (um - u) | (vm - v)) >= 0:
            pix = s[(v >> 16) * sw + (u >> 16)]
            if pix != 0:
                f[di] = pl[pix]
            u += a
            v += c
            di += 1
            n -= 1
        di += n + (p[3] >> 1)
        p[4] = p[4] + p[8]
        p[5] = p[5] + p[9]
        h -= 1
    p[2] = 0


def turn_axis(fb, pal, src, par):
    turn(fb, pal, src, par)


# --- text and arithmetic ----------------------------------------------------
# Whole numbers only, as in wcasm.py: // rounds down, >> too.

def letters(fb, font, s, par):
    f = ptr16(fb)
    h = font[0]
    wide = font[1]
    x = par[1]
    for ch in bytes(s)[:par[0]]:
        for row in range(par[5]):
            k = 258 + (ch * h + par[4] + row) * wide
            bits = font[k] << 8 | (font[k + 1] if wide == 2 else 0)
            for i in range(16):
                if bits & 0x8000 >> i and 0 <= x + i < 128:
                    f[(par[2] + row) * 128 + x + i] = par[3]
        x += font[2 + ch]
    return x


def mag(x, y, z):
    x = x * 1.0
    y = y * 1.0
    z = z * 1.0
    return int(sqrt(x * x + y * y + z * z))


def near(things, first, count, one):
    x = one[0]
    y = one[1]
    z = one[2]
    r = one[3]
    while first < count:
        k = first * 4
        d = things[k + 3] + r
        if -d <= things[k] - x <= d and -d <= things[k + 1] - y <= d and \
                -d <= things[k + 2] - z <= d:
            break
        first += 1
    return first


def degrees(y, x, tan):
    a = abs(y)
    b = abs(x)
    while a > 32767 or b > 32767:
        a >>= 1
        b >>= 1
    if a == 0 and b == 0:
        return 0
    steep = a > b
    if steep:
        a, b = b, a
    a = (a << 15) // b
    # how many of the tangents are not above it
    low = 0
    high = 45
    while low < high:
        k = (low + high) >> 1
        if a < tan[k]:
            high = k
        else:
            low = k + 1
    if steep:
        low = 90 - low
    if x < 0:
        low = 180 - low
    return -low if y < 0 else low


def _unit(x, y, z):
    n = sqrt(x * x + y * y + z * z)
    if n > 0:
        n = 16384 / n
    return int(x * n), int(y * n), int(z * n)


def fix(m):
    ux, uy, uz, fx, fy, fz = m[3], m[4], m[5], m[6], m[7], m[8]
    # a direction somebody has just put there may have any length
    while not (-20000 <= fx <= 20000 and -20000 <= fy <= 20000 and
               -20000 <= fz <= 20000):
        fx >>= 1
        fy >>= 1
        fz >>= 1
    rx = (uy * fz - uz * fy) >> 14
    ry = (uz * fx - ux * fz) >> 14
    rz = (ux * fy - uy * fx) >> 14
    m[0], m[1], m[2] = _unit(rx, ry, rz)
    m[3], m[4], m[5] = _unit((fy * rz - fz * ry) >> 14,
                             (fz * rx - fx * rz) >> 14,
                             (fx * ry - fy * rx) >> 14)
    m[6], m[7], m[8] = _unit(fx, fy, fz)


def thrust(m, v, s, a):
    dx = ((m[6] * s) >> 10) - v[0]
    dy = ((m[7] * s) >> 10) - v[1]
    dz = ((m[8] * s) >> 10) - v[2]
    n = mag(dx, dy, dz)
    if n == 0:
        return
    cos = (dx * (m[6] >> 6) + dy * (m[7] >> 6) + dz * (m[8] >> 6)) // n
    k = min(0x100, ((((a * (cos + 0x200)) >> 8) >> 1) << 8) // n)
    v[0] += (dx * k) >> 8
    v[1] += (dy * k) >> 8
    v[2] += (dz * k) >> 8


def shape(m, v, dirs, tan):
    x = (-v[0] * m[0] - v[1] * m[1] - v[2] * m[2]) >> 14
    y = (-v[0] * m[3] - v[1] * m[4] - v[2] * m[5]) >> 14
    z = (-v[0] * m[6] - v[1] * m[7] - v[2] * m[8]) >> 14
    yaw = degrees(x, z, tan)
    pitch = -degrees(y * 16, mag(x * 16, 0, z * 16), tan)
    # the nearest of the 7 bands and 12 sectors, 30 degrees each; a half
    # goes to the one nearer the middle, as in the original
    band = 3 + (pitch + 14) // 30 if pitch >= 0 else 3 - (14 - pitch) // 30
    if band <= 0:
        i = 0
    elif band >= 6:
        i = 61
    else:
        k = (yaw + 14) // 30 if yaw >= 0 else -((14 - yaw) // 30)
        i = band * 12 - 11 + (-k) % 12
    # the eye's up row against that direction's own right and up
    x = (v[3] * m[0] + v[4] * m[1] + v[5] * m[2]) >> 14
    y = (v[3] * m[3] + v[4] * m[4] + v[5] * m[5]) >> 14
    z = (v[3] * m[6] + v[4] * m[7] + v[5] * m[8]) >> 14
    k = i * 6
    a = degrees((x * dirs[k] + y * dirs[k + 1] + z * dirs[k + 2]) >> 13,
                (x * dirs[k + 3] + y * dirs[k + 4] + z * dirs[k + 5]) >> 13,
                tan)
    return (i << 10) + a % 360


# --- the flight's objects ----------------------------------------------------

def objects(m, table, v, count):
    found = []
    for j in range(count):
        k = j * 13
        x, y, z = ((table[k + i] - ((table[k + 3 + i] * v[3]) >> 8) - v[i])
                   >> 8 for i in range(3))
        if not (-40000 <= x <= 40000 and -80000 <= y <= 80000 and
                -40000 <= z <= 40000):
            continue
        ahead = (x * m[6] + y * m[7] + z * m[8]) >> 14
        if ahead < 60:
            continue
        d = mag(x, y, z)
        # outside the view cone: skip, unless the object is big enough
        # to reach into the picture from there (a carrier alongside)
        radius = table[k + 6]
        if ahead * 256 < d * 0x94 and radius * 3 < d:
            continue
        sx = v[8] + v[10] * ((x * m[0] + y * m[1] + z * m[2]) >> 14) // ahead
        sy = v[9] + v[11] * ((x * m[3] + y * m[4] + z * m[5]) >> 14) // ahead
        # far off screen (the margin grows with the object's projected
        # size, so a big ship is not dropped while its hull still shows)
        margin = 100 + v[10] * radius // ahead
        if sx < v[4] - margin or sx > v[6] + margin or \
                sy < v[5] - margin or sy > v[7] + margin:
            continue
        table[k + 7] = sx
        table[k + 8] = sy
        table[k + 9] = d
        table[k + 10] = x
        table[k + 11] = y
        table[k + 12] = z
        inside = v[4] <= sx < v[6] and v[5] <= sy < v[7]
        found.append(d * 128 + (64 if inside else 0) + j)
    found.sort(reverse=True)
    for j in range(len(found)):
        v[16 + j] = found[j]
    return len(found)


def size(v, table, frames, number):
    k = (number & 255) * 8
    w = v[62] = frames[k + 4]
    h = v[63] = frames[k + 5]
    k = (number >> 8) * 13
    d = max(1, table[k + 9] - table[k + 6])
    s = ((v[60] * 40) << 8) // (d * v[61])
    most = 0x8000000 // v[61]           # 32 times the original's size
    s = v[64] = most if s > most >> 8 else s << 8
    if s < 2048 or (max(w, h) * (s >> 4)) >> 12 < 2:
        return 0
    return s


def place(v, table, j, q):
    sx = table[j * 13 + 7]
    sy = table[j * 13 + 8]
    w, h, s, hx, hy, flip, cos, sin = (v[i] for i in range(62, 70))
    rad = ((mag(max(hx, w - hx), max(hy, h - hy), 0) * (s >> 4)) >> 12) + 2
    x0 = max(v[4], sx - rad)
    y0 = max(v[5], sy - rad)
    x1 = min(v[6], sx + rad + 1)
    y1 = min(v[7], sy + rad + 1)
    if x0 >= x1 or y0 >= y1:
        return 0
    s = (0x1000000 // (s >> 8)) >> 6    # step in the picture, x 1024
    a = (s * cos) >> 8
    b = (s * sin) >> 8
    c = -b
    d = a
    if flip & 1:
        a = -a
        b = -b
    if flip & 2:
        c = -c
        d = -d
    sx = x0 - sx
    sy = y0 - sy
    q[0] = y0 * 128 + x0
    q[1] = x1 - x0
    q[2] = y1 - y0
    q[3] = (128 - x1 + x0) * 2
    q[4] = a * sx + b * sy + (hx << 16) + 0x8000
    q[5] = c * sx + d * sy + (hy << 16) + 0x8000
    q[6] = a
    q[7] = c
    q[8] = b
    q[9] = d
    q[10] = (w << 16) - 1
    q[11] = (h << 16) - 1
    q[12] = w
    return rad


def blip(fb, m, v, spot):
    x, y, z = spot[0], spot[1], spot[2]
    right = x * m[0] + y * m[1] + z * m[2]
    up = x * m[3] + y * m[4] + z * m[5]
    ahead = x * m[6] + y * m[7] + z * m[8]
    side = sqrt(right * right + up * up)
    d = sqrt(side * side + ahead * ahead)
    if d == 0:
        return
    if side == 0:
        side = 1
    # the angle from dead ahead, as a part of 180 degrees (a polynomial for
    # the arc cosine, half a degree off at most)
    c = abs(ahead) / d
    k = sqrt(1 - c) * ((0.02368 * c - 0.06738) * c + 0.5)
    if ahead < 0:
        k = 1 - k
    x = int(v[12] + right * (k / side) * v[14])
    y = int(v[13] + up * (k / side) * v[15])
    if 0 <= x < 128 and 0 <= y < 128:
        ptr16(fb)[y * 128 + x] = spot[3]


# --- stars and dust ------------------------------------------------------------

def stars(fb, m, data, box):
    f = ptr16(fb)
    x0, y0, x1, y1, cx, cy, fx, fy = (box[i] for i in range(8))
    for j in range(0, 130, 5):
        x, y, z, c = data[j], data[j + 1], data[j + 2], data[j + 3]
        vz = (x * m[6] + y * m[7] + z * m[8]) >> 14
        if vz >= 1500:
            sx = cx + fx * ((x * m[0] + y * m[1] + z * m[2]) >> 14) // vz
            sy = cy + fy * ((x * m[3] + y * m[4] + z * m[5]) >> 14) // vz
            if x0 <= sx < x1 and y0 <= sy < y1:
                data[j + 4] = 0
                k = sy * 128 + sx
                f[k] = c & 0xFFFF
                if c >> 16:
                    # a tinted bright star: a faint cross around it
                    if sx > x0:
                        f[k - 1] = 0x2104
                    if sx < x1 - 1:
                        f[k + 1] = 0x2104
                    if sy > y0:
                        f[k - 128] = 0x2104
                    if sy < y1 - 1:
                        f[k + 128] = 0x2104
                continue
        if data[j + 4] < 2:
            data[j + 4] = 1


def dust(m, specks, box, out):
    x0, y0, x1, y1, cx, cy, fx, fy = (box[i] for i in range(8))
    # half a turn of the ship's motion, in the camera's frame: where
    # each speck was relative to the eye a moment ago
    x, y, z = box[11], box[12], box[13]
    hx = (x * m[0] + y * m[1] + z * m[2]) >> 14
    hy = (x * m[3] + y * m[4] + z * m[5]) >> 14
    hz = (x * m[6] + y * m[7] + z * m[8]) >> 14
    n = 0
    for i in range(0, 45, 3):
        x, y, z = ((specks[i + k] - box[8 + k]) >> 8 for k in range(3))
        if not (-1400 <= x <= 1400 and -1400 <= y <= 1400 and
                -1400 <= z <= 1400):
            continue
        lz = (x * m[6] + y * m[7] + z * m[8]) >> 14
        if lz < 12:
            continue
        lx = (x * m[0] + y * m[1] + z * m[2]) >> 14
        ly = (x * m[3] + y * m[4] + z * m[5]) >> 14
        sx = tx = cx + fx * lx // lz
        sy = ty = cy + fy * ly // lz
        if not (x0 <= sx < x1 and y0 <= sy < y1):
            continue
        tz = lz + hz
        if tz > 12:
            tx = cx + fx * (lx + hx) // tz
            ty = cy + fy * (ly + hy) // tz
            # the tail ends at the edge of the view: what is outside
            # is not drawn over by every scene
            if ty < y0 or ty >= y1:
                k = y0 if ty < y0 else y1 - 1
                tx = sx + (tx - sx) * (k - sy) // (ty - sy)
                ty = k
        out[n] = tx
        out[n + 1] = ty
        out[n + 2] = sx
        out[n + 3] = sy
        out[n + 4] = lz
        n += 5
    return n


def lost(m, specks, box, p):
    hw = ((box[2] - box[0]) >> 1) + 8   # half the view + a margin
    hh = ((box[3] - box[1]) >> 1) + 8
    gone = 0
    for i in range(15):
        x, y, z = ((specks[i * 3 + k] - p[k]) >> 8 for k in range(3))
        if -1400 < x < 1400 and -1400 < y < 1400 and -1400 < z < 1400:
            lx = abs((x * m[0] + y * m[1] + z * m[2]) >> 14)
            ly = abs((x * m[3] + y * m[4] + z * m[5]) >> 14)
            lz = (x * m[6] + y * m[7] + z * m[8]) >> 14
            if p[3] <= lz <= 1400 and lx * box[6] <= lz * hw and \
                    ly * box[7] <= lz * hh:
                continue
        gone |= 1 << i
    return gone


def enter(m, data, j, angles):
    sp, cp, sy, cy = (angles[i] for i in range(4))
    x, y, z = ((((m[3 + i] * sp + m[6 + i] * cp) >> 14) * cy - m[i] * sy)
               >> 14 for i in range(3))
    n = max(1, mag(x, y, z))
    data[j] = x * 16383 // n
    data[j + 1] = y * 16383 // n
    data[j + 2] = z * 16383 // n


def _strict(name, f):
    """The assembler reads the memory of what it gets. A list would work here
    and be nonsense on the Thumby, so it is an error here."""
    def call(*args):
        for a in args:
            if type(a) in (list, tuple):
                raise TypeError(name + " needs an array('i'), not a list")
            if getattr(a, 'typecode', 'i') != 'i' and name != 'shape':
                raise TypeError(name + ": array('%s')" % a.typecode)
        return f(*args)
    return call


for _name in ('fill', 'spans', 'turn', 'turn_axis', 'letters', 'mag', 'near',
              'degrees', 'fix', 'thrust', 'shape', 'objects', 'size', 'place',
              'blip', 'stars', 'dust', 'lost', 'enter'):
    globals()[_name] = _strict(_name, globals()[_name])
