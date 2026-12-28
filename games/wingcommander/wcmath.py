# wcmath.py - integer vector math for the Wing Commander flight model.
#
# Conventions are the ones of the original game (wc1-re src/geom.c):
#   * x right, y DOWN, z forward - a positive screen y is the lower half
#     of the picture (geom.c transform_objects_to_your_view). The row the
#     original calls "up" therefore points to the ship's belly;
#   * angles are whole degrees;
#   * positions and velocities are 24.8 fixed point world units;
#   * an orientation is three unit vectors (right, up, forward). They are
#     kept here as one array('i') of nine with 14 fractional bits, made
#     with matrix() - the assembler functions read it, so no list:
#         m = [rx, ry, rz,  ux, uy, uz,  fx, fy, fz]
#     (the original uses 8 bits and re-normalises every turn; 14 bits
#     keep every product inside a MicroPython small int).
#
# Everything is plain integer code so the simulation allocates nothing
# per call except where a result tuple is returned.
#
# What is called most is in wcasm.py (on the PC in wcpix.py):
#   mag(x, y, z)            the length of a vector
#   fix(m)                  fix_objects_ijk: right angles, unit vectors again
#   thrust(m, v, s, a)      a turn's change of the velocity v
#   near(things, i, n, one) the next thing within reach
#   degrees(y, x, TAN)      atan2 in whole degrees

from array import array
from math import sin, tan, pi
import sys
if sys.implementation.name == 'cpython':
    from wcpix import mag, fix, thrust, near, degrees, shape    # noqa: F401
else:
    from wcasm import mag, fix, thrust, near, degrees, shape    # noqa: F401

ONE = 16384
R = 0
U = 3
F = 6

SIN = array('h', [int(round(sin(i * pi / 180) * 16384)) for i in range(360)])


def isin(a):
    return SIN[a % 360]


def icos(a):
    return SIN[(a + 90) % 360]


def matrix():
    """A new orientation: nothing turned."""
    return array('i', (ONE, 0, 0, 0, ONE, 0, 0, 0, ONE))


def identity(m):
    m[0] = ONE; m[1] = 0; m[2] = 0
    m[3] = 0; m[4] = ONE; m[5] = 0
    m[6] = 0; m[7] = 0; m[8] = ONE


@micropython.native
def _rot(m, a, b, deg):
    # va' = va*cos - vb*sin ; vb' = va*sin + vb*cos
    s = SIN[deg % 360]
    c = SIN[(deg + 90) % 360]
    i = 0
    while i < 3:
        x = m[a + i]
        y = m[b + i]
        m[a + i] = (x * c - y * s) >> 14
        m[b + i] = (x * s + y * c) >> 14
        i += 1


@micropython.native
def _rot256(m, a, b, d):
    # _rot for an angle in 1/256 degree (sine interpolated between table
    # entries): the camera between two game turns
    d %= 92160
    i = d >> 8
    f = d & 255
    s = SIN[i]
    s += ((SIN[(i + 1) % 360] - s) * f) >> 8
    i = (i + 90) % 360
    c = SIN[i]
    c += ((SIN[(i + 1) % 360] - c) * f) >> 8
    i = 0
    while i < 3:
        x = m[a + i]
        y = m[b + i]
        m[a + i] = (x * c - y * s) >> 14
        m[b + i] = (x * s + y * c) >> 14
        i += 1


def unturn256(m, p, y, r):
    """Undo a pitch, yaw, roll (1/256 degree) done in rotate_object's
    order: roll back first, then yaw, then pitch."""
    if r:
        _rot256(m, R, U, -r)
    if y:
        _rot256(m, F, R, -y)
    if p:
        _rot256(m, U, F, -p)


def pitch(m, deg):
    """alter_pitch: positive lowers the nose (y points down)."""
    _rot(m, U, F, deg)


def yaw(m, deg):
    """alter_yaw: positive turns the nose to the left."""
    _rot(m, F, R, deg)


def roll(m, deg):
    _rot(m, R, U, deg)


def copy(src, dst):
    for i in range(9):
        dst[i] = src[i]


@micropython.native
def dot(m, o, x, y, z):
    """(x, y, z) . row o of m, result in the units of the vector."""
    return (x * m[o] + y * m[o + 1] + z * m[o + 2]) >> 14


@micropython.native
def to_frame(m, x, y, z):
    """transform_to_objects_frame: world vector -> (right, up, forward)."""
    return ((x * m[0] + y * m[1] + z * m[2]) >> 14,
            (x * m[3] + y * m[4] + z * m[5]) >> 14,
            (x * m[6] + y * m[7] + z * m[8]) >> 14)


# tangents of 0.5, 1.5 ... 44.5 degrees x 32768, and an end for the search
TAN = array('i', [int(tan((i + 0.5) * pi / 180) * 32768 + 0.5)
                  for i in range(45)] + [1 << 30])


def spherical(x, y, z):
    """rectangular_to_spherical -> (yaw, pitch) in degrees. yaw is
    positive to the right, pitch is positive above the horizon and
    negative below it (y points down; the original computes
    acos(y / r) - 90)."""
    # (x 16: mag() cuts off what is behind the point)
    return (degrees(x, z, TAN),
            -degrees(y * 16, mag(x * 16, 0, z * 16), TAN))


def wrap(deg):
    """WrapDegrees -> -180..180."""
    deg %= 360
    if deg > 180:
        deg -= 360
    return deg


# --- which stored view of a ship to draw ------------------------------------
_dirs = None        # right and up row of the 62 view directions, 14 bits


def view_dirs():
    """initialize_direction_view_frames (init.c): 12 yaw sectors in 5
    pitch bands, straight above and straight below."""
    global _dirs
    if _dirs is None:
        d = array('h', [0] * 372)
        m = matrix()
        for i in range(62):
            identity(m)
            if i == 0:
                pitch(m, 90)
            elif i == 61:
                pitch(m, -90)
            else:
                yaw(m, (i - 1) % 12 * 30)
                pitch(m, 60 - (i - 1) // 12 * 30)
            for k in range(6):
                d[i * 6 + k] = m[k]
        _dirs = d
    return _dirs


_eye = array('i', [0] * 6)      # for shape()


def right_shape(T, m, dx, dy, dz, em, table):
    """get_right_shape (geom.c): what an eye with the matrix em sees of an
    object with the matrix m that lies at (dx, dy, dz) from it. Returns
    (frame, flip, angle): the stored view, 1 = mirrored / 2 = upside down,
    and the degrees to turn the picture clockwise.

    The one copy of this for the flight, the title and the ejection. It
    is only right together with a screen y that grows with the y of the
    eye's frame: seen from above (the eye at a negative y of the ship)
    come the views with the cockpit, from below those of the belly."""
    e = _eye
    e[0] = dx
    e[1] = dy
    e[2] = dz
    e[3] = em[3]
    e[4] = em[4]
    e[5] = em[5]
    k = shape(m, e, _dirs or view_dirs(), TAN)
    a = -(k & 1023)
    i = (k >> 10) + table * 62
    f = T.dir_frame[i]
    if f == 0:                          # these two are stored nose left
        a += 90
    elif f == 36 and table != 1:
        a -= 90
    return f, T.dir_flip[i], a % 360
