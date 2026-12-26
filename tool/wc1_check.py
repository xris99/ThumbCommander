#!/usr/bin/env python3
"""
Smoke test over every mission of every converted campaign.

For each mission it builds the flight exactly as the game does, then
lets a simple pilot fly the objectives in order (autopilot, fight,
move on), draws a frame in every action sphere and settles the
objectives. Nothing is asserted about who wins - the point is that no
mission, ship type, sprite set or AI branch raises, and that the
mission records parse into something flyable.

Usage:
    python3 tool/wc1_check.py              # all campaigns
    python3 tool/wc1_check.py --campaign 0 --turns 400 -v
"""

import argparse
import os
import random
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GAME_DIR = os.path.join(REPO_ROOT, 'games', 'wingcommander')


def guard_lite(W):
    """world.Lite (bolts, missiles, explosions, ...) owns only the
    fields named in world.LITE and reads the rest as class defaults, to
    save RAM on the device. Two things must hold for that to be safe:
    the defaults equal what a full Obj starts with, and nothing ever
    writes another field through a Lite object (its clear() would not
    reset it). The first is checked here; the second by making such a
    write raise for the rest of this run."""
    full = W.Obj(0)
    lite = W.Lite(W.NSHIP)
    # fields live in the instances plainly again; the comparison reads
    # them through getattr
    for name in W.OBJF:
        if name == 'i':
            continue
        value = getattr(full, name)
        got = getattr(lite, name)
        if isinstance(value, list):
            got = list(got)
        if got != value:
            raise AssertionError('world.Lite.%s is %r, Obj has %r'
                                 % (name, got, value))
    allowed = set(W.LITE) | {'i', 'm'}
    missing = set(n for n in allowed if not hasattr(lite, n))
    if missing:
        raise AssertionError('Lite.clear() does not set %s' % sorted(missing))

    # Lite's __slots__ already refuse a write to a name outside i, m
    # and LITE; the guard only keeps the clearer message and lets an
    # allowed write through.
    orig = W.Lite.__setattr__

    def guarded(self, name, value):
        if name not in allowed:
            raise AttributeError(
                'write to %s on a Lite object: add it to world.LITE and '
                'Lite.clear()' % name)
        orig(self, name, value)
    W.Lite.__setattr__ = guarded


def check_headings(M, T):
    """Does the picture of a ship point where the ship is heading? The eye
    and the ship get random attitudes; the nose of the stored view that
    right_shape picks, turned as it says, must lie where the projected
    nose lies on the screen. Views are 30 degrees apart, so some 20
    degrees off is as good as it gets. Returns the share within 30."""
    from math import atan2, cos, degrees, hypot, radians, sin
    rnd = random.Random(1)
    dirs = M.view_dirs()
    near = n = 0
    for _ in range(4000):
        m = [0] * 9
        em = [0] * 9
        for q in (m, em):
            M.identity(q)
            M.yaw(q, rnd.randrange(360))
            M.pitch(q, rnd.randint(-90, 90))
            M.roll(q, rnd.randrange(360))
            M.fix(q)
        v = (rnd.randint(-600, 600), rnd.randint(-500, 500),
             rnd.randint(400, 1500))
        d = [sum(v[r] * em[r * 3 + i] for r in range(3)) >> 14
             for i in range(3)]
        f, flip, a = M.right_shape(T, m, d[0], d[1], d[2], em, 0)
        # the nose in the stored view, from the table's own direction
        if f == 0 or f == 36:
            nx, ny = -1.0, 0.0
        else:
            i = [k for k in range(62) if T.dir_frame[k] == f and
                 T.dir_flip[k] == flip][0] * 6
            nx = -dirs[i + 2] / 16384
            ny = dirs[i + 5] / 16384
        c = cos(radians(a))
        s = sin(radians(a))
        # the nose on the screen, y down
        p = [v[r] + 100 * sum(m[6 + i] * em[r * 3 + i]
                              for i in range(3)) / 2 ** 28 for r in range(3)]
        tx = p[0] / p[2] - v[0] / v[2]
        ty = p[1] / p[2] - v[1] / v[2]
        if hypot(tx, ty) * v[2] < 45 or hypot(nx, ny) < 0.3:
            continue                    # end on: no direction to see
        e = degrees(atan2(nx * s + ny * c, nx * c - ny * s) - atan2(ty, tx))
        n += 1
        if abs((e + 180) % 360 - 180) < 30:
            near += 1
    return near / n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--campaign', type=int, default=-1)
    ap.add_argument('--turns', type=int, default=500,
                    help='game turns flown per action sphere')
    ap.add_argument('-v', '--verbose', action='store_true')
    args = ap.parse_args()

    os.environ['SDL_VIDEODRIVER'] = 'dummy'
    os.environ['SDL_AUDIODRIVER'] = 'dummy'
    sys.path.insert(0, REPO_ROOT)
    from thumby_engine.pc import bootstrap
    bootstrap(local_root=GAME_DIR, mode='color')
    sys.path.insert(0, GAME_DIR)
    random.seed(7)

    import campaign
    import flight
    import ui
    import wcdata as D
    import wcmath as M
    import world as W

    guard_lite(W)
    T = D.Types()
    A = D.Ai()
    pal = bytearray(D.load('pal.wc'))
    fonts = (D.Font(2), D.Font(1))
    ui.setup(fonts[0], fonts[1], pal)
    flown = 0
    failed = 0
    types_seen = set()
    results = {}
    for c in range(3):
        if (args.campaign != -1 and c != args.campaign) or \
                not D.exists('mod%d.wc' % c):
            continue
        camp = D.Campaign(c)
        for series in range(1, 16):
            for mission in range(4):
                mis = D.Mission(c, series, mission)
                if not mis.valid:
                    continue
                tag = 'campaign %d series %2d mission %d (%s)' % (
                    c, series, mission, mis.series_name.decode('latin1'))
                try:
                    st = campaign.State(A)
                    st.campaign = c
                    st.series = series
                    st.mission = mission
                    for cockpit in (1, 0):
                        fl = flight.Flight(T, A, fonts, pal, st,
                                           D.Mission(c, series, mission),
                                           {'cockpit': cockpit})
                        fl.draw()
                    w = fl.w
                    p = w.o[0]
                    for leg in range(len(w.mis.objectives) + 1):
                        if w.result:
                            break
                        if not w.enemies_left() and w.autopilot_ok() == 0:
                            w.autopilot()
                        for ob in w.o:
                            if ob.cls >= W.C_SHIP:
                                types_seen.add(ob.typ)
                        for turn in range(args.turns):
                            if w.result:
                                break
                            e = fl.brain.scan_for_enemy(p, 30000)
                            if e != -1:
                                t = w.o[e]
                                p.target = e
                                x, y, z = t.x, t.y, t.z
                            else:
                                x, y, z = w.objective_pos(w.dest)
                            lx, ly, lz = M.to_frame(
                                p.m, (x - p.x) >> 8, (y - p.y) >> 8,
                                (z - p.z) >> 8)
                            yw, pt = M.spherical(lx, ly, lz)
                            p.ry = max(-8, min(8, -yw))
                            p.rp = max(-8, min(8, -pt))
                            w.celerate(p, 0x100)
                            if e != -1 and abs(yw) < 5 and abs(pt) < 5:
                                w.fire_guns(p)
                                if turn % 40 == 0:
                                    w.fire_missile(p)
                            w.update()
                            if w.tick % 8 == 0:
                                w.check_sphere()
                            if turn % 97 == 0:
                                fl.draw()
                            del w.messages[:]
                            del w.sfx[:]
                            if e == -1 and turn > 40 and \
                                    w.autopilot_ok() == 0:
                                break
                        fl.draw()
                    w.cleanup_objectives()
                    out = campaign.post_mission(st, camp, w,
                                                campaign.Outcome())
                    results[w.result] = results.get(w.result, 0) + 1
                    flown += 1
                    if args.verbose:
                        print('ok   %s: result %d, %d turns, kills %d+%d, '
                              'score %d/%d' % (tag, w.result, w.tick,
                                               w.kills, w.wing_kills,
                                               out.score, out.full_score))
                except Exception:       # noqa: BLE001
                    import traceback
                    failed += 1
                    print('FAIL', tag)
                    traceback.print_exc()
    share = check_headings(M, T)
    print('sprites that point where the ship is heading: %.1f %%' %
          (share * 100))
    if share < 0.98:
        failed += 1
    # the ejection with its chase, which needs a flight's world
    try:
        from thumby_engine.platform import display
        import ejectseq
        type(display).cinematic_slam = lambda self: None
        fl = flight.Flight(T, A, fonts, pal, campaign.State(A),
                           D.Mission(0, 1, 0), {'cockpit': 1})
        ejectseq.eject(fl.w.o[0].typ, fl.w, T, pal, fl.cache)
        print('ejection: ok')
    except Exception:                   # noqa: BLE001
        import traceback
        failed += 1
        traceback.print_exc()
    names = sorted(T.names[t].decode('latin1') for t in types_seen)
    print('%d missions flown, %d failed; flight results %s' % (
        flown, failed, results))
    print('ship types met: ' + ', '.join(names))
    sys.exit(1 if failed or not flown else 0)


if __name__ == '__main__':
    main()
