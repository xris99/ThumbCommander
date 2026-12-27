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


def check_escort(W, fl):
    """The second mission: is the transport there, in front of the player at
    the start, and does it reach its jump point and jump? The enemies are
    taken away, so this is about the escort alone. Returns an error text
    or None."""
    w = fl.w
    s = w.find_ship(w.o[0].mtarget)
    if s < 1 or w.o[s].cls != W.C_CAPITAL:
        return 'the transport is not in the world'
    fl.set_view(256)
    fl.draw()
    if not w.o[s].vis:
        return 'the transport is not on the screen at the start'
    for _ in range(3000):
        for ob in w.o[1:W.NSHIP]:
            if ob.cls >= W.C_SHIP and ob.side == W.SIDE_KILRATHI:
                w.mis.ship_state[ob.mship] = 3
                w.remove(ob)
        if w.autopilot_ok() == 0 and w.dest < len(w.mis.objectives) - 1:
            w.autopilot()
        w.update()
        if w.tick % 8 == 0:
            w.check_sphere()
        del w.messages[:]
        del w.sfx[:]
        if w.mis.ship_state[w.o[0].mtarget] == 2:
            return None
    return 'the transport has not jumped after 3000 turns'


def check_ambush(W, fl, nav, want, sphere):
    """The autopilot home from nav point `nav`: does it stop at what waits
    on the way, 2 for enemies, 3 for a field, in the sphere `sphere`?"""
    w = fl.w
    p = w.o[0]
    w.set_up_action_sphere(nav)
    p.x, p.y, p.z = w.mis.nav_pos(nav)
    for ob in w.o[1:W.NSHIP]:
        if ob.cls >= W.C_SHIP and ob.side == W.SIDE_KILRATHI:
            w.mis.ship_state[ob.mship] = 3
            w.remove(ob)
    for ob in w.mis.objectives:
        if ob[0] != 1:
            ob[3] |= 1
    for i in range(W.NSHIP):            # the transport has jumped
        if w.o[i].mtype == W.MT_GOTO_WARP:
            w.mis.ship_state[w.o[i].mship] = 2
            w.remove(w.o[i])
    p.mtype = W.MT_PATROL
    w.hazards = []                      # out of the field it may stand in
    got = w.autopilot()
    if got != want or w.nav != sphere:
        return 'autopilot gave %d in sphere %d, not %d in %d' % (
            got, w.nav, want, sphere)
    return None


def check_music(W, ai, flight, fl):
    """The music of a flight, without making its samples: every song 0..18
    can be read into the buffers a flight reserves and gives way to the
    next one within half a minute, and the rules pick the right ones."""
    import wcmusic                      # noqa: first, wcsfx builds on it
    import wcsfx
    import wctune
    a = wcsfx.EffectPlayer(start_output=False)
    a.reserve(flight.MUSIC_TRACKS)
    window = a.window

    def play(seconds, until=-1):
        """Core 1's part: take the words out of the queue."""
        for i in range(int(seconds * 60)):
            a.x[162] = a.x[163]
            a.x[164] = a.queued
            a._advance(17)
            if a.song_number == until:
                return True
        return False
    for n in range(19):
        a.play_music(n, False)
        play(2)
        a.queue_music((n + 1) % 19)
        if not play(30, (n + 1) % 19):
            return 'song %d does not end for the next one' % n
    if a.window is not window:
        return 'a flight song has more than %d tracks' % flight.MUSIC_TRACKS

    w = fl.w
    p = w.o[0]
    for i in range(1, W.NSHIP):
        w.remove(w.o[i])
    tune = wctune.Tune(w, fl.brain, a)
    other = 1 if p.mship != 1 else 2
    w.mis.objectives[0][0] = 0
    last = len(w.mis.objectives) - 1
    w.mis.objectives[last][0] = 1       # home
    p.mtarget = other
    for orders, state, dest, want in (
            (W.MT_PATROL, 0, 0, 15), (W.MT_STRIKE, 0, 0, 17),
            (W.MT_ESCORT, 0, 0, 18), (W.MT_DEFEND, 0, 0, 16),
            (W.MT_PATROL, 0, last, 13), (W.MT_ESCORT, 0, last, 14),
            (W.MT_ESCORT, 3, last, 12), (W.MT_STRIKE, 3, last, 14),
            (W.MT_STRIKE, 0, last, 12)):
        p.mtype = orders
        w.mis.ship_state[other] = state
        w.dest = dest
        if tune.cruise() != want:
            return 'orders %d, target %d: song %d, not %d' % (
                orders, state, tune.cruise(), want)

    # a Kilrathi that attacks, behind the player, then in front of him
    t = w.o[1]
    w.set_objects_data(t, 1, -1)
    t.side = W.SIDE_KILRATHI
    t.objective = ai.O_ENGAGE
    t.mtype = W.MT_PATROL
    t.target = 0
    t.m[:] = p.m
    for i in range(3):
        setattr(t, 'xyz'[i], getattr(p, 'xyz'[i]) - (p.m[6 + i] * 2000 >> 6))
    asked = []
    a.queue_music = asked.append
    w.tick = 16
    w.dest = 0
    p.mtype = W.MT_PATROL
    for i in range(2):
        tune.turn()
    for i in range(3):
        setattr(t, 'xyz'[i], getattr(p, 'xyz'[i]) + (p.m[6 + i] * 2000 >> 6))
    p.target = 1
    tune.turn()
    w.killer = 0
    w.killed = 1
    tune.turn()
    t.x = p.x + (20000 << 8)
    tune.turn()
    tune.turn()
    if asked[:3] != [15, 1, 2] or asked[3] not in (6, 9) or \
            asked[4] != 2 or asked[-1] != 15:
        return 'the fight asks for the songs %s' % asked
    return None


def check_talks(D, T, A, ui, campaign, campaigns):
    """Every conversation must run to its end without a key, and every
    line must stay long enough to be read. The clock here only moves when
    a picture is shown, and hardly any picture is really drawn. Returns
    (lines, seconds of the longest line, error)."""
    import roomseq
    import talk
    import wcgfx
    from thumby_engine.platform import display
    clock = [0]
    seen = [0, 0, None]

    class Never:
        """A button nobody presses."""
        def pressed(self):
            return False
        justPressed = pressed

    def update(self, cinematic=False):
        if not cinematic:
            clock[0] += 50

    def wait(self, deadline):
        clock[0] = max(clock[0], deadline)

    def nothing(*args):
        pass
    saved = []

    def put(owner, name, value):
        saved.append((owner, name, getattr(owner, name)))
        setattr(owner, name, value)
    kind = type(display)
    put(kind, 'update', update)
    put(kind, 'cinematic_wait', wait)
    put(kind, 'draw_open_sprite', nothing)
    put(wcgfx, 'blit_indexed', nothing)
    put(D.Font, 'draw', nothing)
    for m in (talk, roomseq):
        put(m, 'ticks_ms', lambda: clock[0])
    for m in (talk, ui):
        for b in ('buttonA', 'buttonB', 'buttonMENU'):
            put(m, b, Never())
    real = talk.Talk.say

    def say(self, title, speaker, line, *rest):
        t0 = clock[0]
        ok = real(self, title, speaker, line, *rest)
        ms = clock[0] - t0
        seen[0] += 1
        seen[1] = max(seen[1], ms)
        if not ok or ms < 50 * len(line):
            seen[2] = '%r stays %d ms' % (line, ms)
        elif (self.page + 1) * self.rows < len(self.lines):
            seen[2] = '%r: not all of it was shown' % line
        return ok
    put(talk.Talk, 'say', say)
    try:
        for c in campaigns:
            for series in range(1, 16):
                for mission in range(4):
                    mis = D.Mission(c, series, mission)
                    if not mis.valid:
                        continue
                    st = campaign.State(A)
                    st.campaign = c
                    st.series = series
                    st.mission = mission
                    out = campaign.Outcome()
                    out.objectives = mis.objectives
                    out.flown_series = series
                    out.flown_mission = mission
                    pk = D.briefing_packet(c, series, mission)
                    for which in range(5):
                        talk.Talk(A, st, out if which == 1 else None,
                                  map_draw=nothing,
                                  pilot=mission % 8).run(
                                      b'', pk, which, mis.series_name)
                    if seen[2]:
                        return seen[0], seen[1] / 1000, seen[2]
    finally:
        for owner, name, value in reversed(saved):
            setattr(owner, name, value)
    return seen[0], seen[1] / 1000, None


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
    st = campaign.State(A)
    st.series = 1
    st.mission = 1
    err = check_escort(W, flight.Flight(T, A, fonts, pal, st,
                                        D.Mission(0, 1, 1), {'cockpit': 1}))
    print('escort of the second mission:', err or 'ok')
    if err:
        failed += 1
    lines, longest, err = check_talks(D, T, A, ui, campaign, [
        c for c in range(3) if args.campaign in (-1, c) and
        D.exists('mod%d.wc' % c)])
    print('conversations: %d lines run by themselves, the longest %.0f s: %s'
          % (lines, longest, err or 'ok'))
    if err:
        failed += 1
    st = campaign.State(A)
    st.series = 1
    st.mission = 0
    err = check_music(W, flight.ai, flight, flight.Flight(
        T, A, fonts, pal, st, D.Mission(0, 1, 0), {'cockpit': 1}))
    print('music of the flight:', err or 'ok')
    if err:
        failed += 1
    for se, mi, nav, want, sphere, what in (
            (1, 1, 2, 3, 3, 'the asteroids of the second mission'),
            (2, 2, 1, 2, 2, 'the ambush of McAuliffe 3'),
            (8, 0, 1, 2, 2, 'the ambush of Port Hedland 1')):
        st = campaign.State(A)
        st.series = se
        st.mission = mi
        err = check_ambush(W, flight.Flight(
            T, A, fonts, pal, st, D.Mission(0, se, mi), {'cockpit': 1}),
            nav, want, sphere)
        print('autopilot stops at %s: %s' % (what, err or 'ok'))
        if err:
            failed += 1
    names = sorted(T.names[t].decode('latin1') for t in types_seen)
    print('%d missions flown, %d failed; flight results %s' % (
        flown, failed, results))
    print('ship types met: ' + ', '.join(names))
    sys.exit(1 if failed or not flown else 0)


if __name__ == '__main__':
    main()
