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


def check_numbers(D, W, fl):
    """ai.py and flight.py hold numbers of world.py as constants of their own,
    because a constant costs nothing on the device. Are they still the
    same? And does World.live list the used slots, in order, whatever
    comes and goes? Returns an error text or None."""
    import ast
    for name in ('ai.py', 'flight.py'):
        with open(os.path.join(GAME_DIR, name)) as f:
            tree = ast.parse(f.read())
        n = 0
        for st in tree.body:
            if isinstance(st, ast.Assign) and isinstance(st.value, ast.Call) \
                    and getattr(st.value.func, 'id', '') == 'const':
                what = st.targets[0].id
                if hasattr(W, what):
                    n += 1
                    if getattr(W, what) != ast.literal_eval(st.value.args[0]):
                        return '%s in %s is not that of world.py' % (
                            what, name)
        if n < 10:
            return 'no numbers of world.py in ' + name
    import flight
    if flight.TABLE != flight.G.TABLE or flight.NOBJ > 44:
        return 'flight.py and wcgfx.py differ about the table of objects'
    rnd = random.Random(3)
    w = fl.w
    for _ in range(400):
        w.update()
        w.result = 0
        i = rnd.randrange(1, W.NOBJ)
        if rnd.random() < 0.5 and w.o[i].cls != W.C_NULL:
            w.remove(w.o[i])
        elif rnd.random() < 0.5:
            w.set_objects_data(w.o[i], W.OT_EXPLOSION1, 0)
        if w.live != [ob.i for ob in w.o if ob.cls != W.C_NULL]:
            return 'World.live has %r' % w.live
    return None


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
        m = M.matrix()
        em = M.matrix()
        for q in (m, em):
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
    w.o[0].target = s                   # the flight tells it of the target
    fl.set_view(256)
    fl.draw()
    w.o[0].target = -1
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
    W.M.copy(p.m, t.m)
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


def check_blows(D, W, fl):
    """Who survives a killing blow (explode, src/ship.c): the player and
    pilots without a name never, wingmen and aces about half of them."""
    w = fl.w
    tries = 400

    def dies(slot, rating):
        ob = w.o[slot]
        keep = ob.cls, ob.special, ob.counter, w.wingman
        n = 0
        for i in range(tries):
            ob.rating = rating
            if w.explode(-1, slot):
                n += 1
            ob.cls, ob.special, ob.counter, w.wingman = keep
            w.result = 0
        return n
    if w.o[0].rating != W.RATING_PLAYER:
        return 'the player has the rating %d' % w.o[0].rating
    if dies(0, W.RATING_PLAYER) != tries:
        return 'the player survives killing blows'
    if dies(w.wingman, -1) != tries:
        return 'a pilot without a name survives killing blows'
    for rating in list(range(8)) + list(range(9, 13)):
        n = dies(w.wingman, rating)
        if not tries * 35 // 100 < n < tries * 65 // 100:
            return 'pilot %d dies from %d of %d killing blows' % (
                rating, n, tries)
    return None


def main_game():
    """MainGame.py without its last line, which starts the game."""
    import types
    path = os.path.join(GAME_DIR, 'MainGame.py')
    with open(path) as f:
        source = f.read().rstrip()
    if not source.endswith('\nmain()'):
        raise SystemExit('MainGame.py does not end with main()')
    m = types.ModuleType('MainGame')
    exec(compile(source[:-len('main()')], path, 'exec'), m.__dict__)
    return m


def check_burials(D, T, A, fonts, pal, campaign, flight, campaigns):
    """In every mission the wingman is shot down, the mission counts and
    his funeral is held: the colonel and the player must speak of this
    pilot and of nobody else. The debriefing before it must be the one of
    the mission just flown. Returns (funerals, error)."""
    import funeralseq
    import types
    MainGame = main_game()
    names = [p[1].lower() for p in A.pilots[:8]]
    said = []
    packets = []

    class Read:
        """Stands in for talk.Talk in the debriefing."""
        def __init__(self, *args, **kw):
            pass

        def run(self, title, packet, which, *rest):
            packets.append((packet, which))

    def line_only(self, title, speaker, line, *rest):
        said.append(bytes(line))
        return True
    real = funeralseq.talk.Talk.say, funeralseq._Funeral.shot17
    funeralseq.talk.Talk.say = line_only
    funeralseq._Funeral.shot17 = lambda self, line, *rest: said.append(
        bytes(line))
    held = 0
    buried = set()
    mods = dict(sys.modules)
    try:
        for c in campaigns:
            camp = D.Campaign(c)
            who = list(names)
            if c == 2:                  # Secret Missions 2: two new ones
                who[2] = b'jazz'
                who[5] = b'doomsday'
            for series in range(1, 16):
                for mission in range(4):
                    mis = D.Mission(c, series, mission)
                    if not mis.valid:
                        continue
                    tag = 'campaign %d series %d mission %d' % (
                        c, series, mission)
                    st = campaign.State(A)
                    st.campaign = c
                    st.series = series
                    st.mission = mission
                    w = flight.Flight(T, A, fonts, pal, st, mis,
                                      {'cockpit': 0}).w
                    pilot = w.o[w.wingman].rating
                    # somebody else has died long ago: not his funeral
                    st.death[(pilot + 3) % 8] = 1
                    slot = w.wingman
                    for i in range(200):
                        if w.wingman_lost:
                            break
                        w.explode(slot, slot)
                    if not w.wingman_lost:
                        return held, tag + ': the wingman does not die'
                    out = campaign.post_mission(st, camp, w,
                                                campaign.Outcome())
                    if not st.death[pilot]:
                        return held, '%s: the death of %s is not noted' % (
                            tag, who[pilot].decode())
                    # the debriefing, through the game's own code
                    g = MainGame.Game.__new__(MainGame.Game)
                    g.st = st
                    g.ai = A
                    g.camp = camp
                    g.audio = None
                    g._play_music = lambda *args, **kw: None
                    fake = types.ModuleType('talk')
                    fake.Talk = Read
                    sys.modules['talk'] = fake
                    del packets[:]
                    g.talk(b'DEBRIEFING', mis, 1, '', out, music=33)
                    if packets != [(D.briefing_packet(c, series, mission),
                                    1)]:
                        return held, tag + ': debriefing of another mission'
                    sys.modules.update(mods)
                    f = funeralseq._Funeral(A, st, False, out)
                    lines = []
                    for which in (f.which, f.follow):
                        del said[:]
                        f._talk(which)
                        lines.append(list(said))
                    held += 1
                    buried.add(who[pilot])
                    eulogy, bye = lines
                    # whole words: a eulogy may call somebody "spirited"
                    words = b' '.join(eulogy + bye).lower()
                    for ch in b'.,!?;:\'"':
                        words = words.replace(bytes((ch,)), b' ')
                    others = [n for n in who if n != who[pilot] and
                              n in words.split()]
                    if len(bye) != 1 or who[pilot] not in bye[0].lower():
                        return held, '%s: %s, but the goodbye is %r' % (
                            tag, who[pilot].decode(), bye)
                    if not 5 <= len(eulogy) <= 7 or others:
                        return held, '%s: %s, but the colonel reads %r' % (
                            tag, who[pilot].decode(), eulogy)
        if len(campaigns) == 3 and len(buried) != 10:
            return held, 'only %r were buried' % sorted(buried)
    finally:
        funeralseq.talk.Talk.say, funeralseq._Funeral.shot17 = real
        sys.modules.update(mods)
    return held, None


def check_bar(D, A, campaign, campaigns):
    """The menu of the rec room: who is offered must sit there, be alive,
    and be the one who then talks. Returns (tables, error)."""
    from struct import unpack_from
    MainGame = main_game()
    tables = 0
    empty = 0
    for c in campaigns:
        camp = D.Campaign(c)
        for series in range(1, 16):
            for mission in range(4):
                mis = D.Mission(c, series, mission)
                if not mis.valid:
                    continue
                tag = 'campaign %d series %d mission %d' % (
                    c, series, mission)
                packet = D.briefing_packet(c, series, mission)
                head = unpack_from('<10I', packet, 0)

                def faces(which):
                    o = head[which * 2]
                    got = set()
                    while o:
                        shot = unpack_from('<b', packet, o)[0]
                        if shot == -2:
                            break
                        # shot 20 + n shows face n: 1 to 8 are the pilots
                        # 0 to 7, 11 and 12 Doomsday and Jazz
                        n = (shot & 63) - 20
                        if 1 <= n <= 8:
                            got.add(n - 1)
                        elif n in (11, 12):
                            got.add(n)
                        o += 13
                    return got
                seats = camp.bar(series, mission)
                if seats == (-1, -1):
                    empty += 1
                for dead in (None, 0, 1):
                    g = MainGame.Game.__new__(MainGame.Game)
                    st = g.st = campaign.State(A)
                    st.campaign = c
                    st.series = series
                    st.mission = mission
                    g.ai = A
                    g.camp = camp
                    want = [2]
                    for i in (0, 1):
                        if seats[i] < 0:
                            continue
                        if i == dead:
                            st.death[{11: 5, 12: 2}.get(
                                seats[i], seats[i])] = 4
                        else:
                            want.append(4 - i)
                    items, conv = g.bar_menu(mis)
                    if conv != want or len(items) != len(want):
                        return tables, '%s: seats %r, dead %r, offered %r' \
                            % (tag, seats, dead, items)
                    for item, w in zip(items[1:], conv[1:]):
                        tables += 1
                        p = seats[4 - w]
                        if p not in faces(w):
                            return tables, '%s: %r, but %r talk there' % (
                                tag, item, faces(w))
                        name = A.pilots[p][1] if p < 9 else \
                            {11: b'DOOMSDAY', 12: b'JAZZ'}[p]
                        if name not in item:
                            return tables, '%s: pilot %d is called %r' % (
                                tag, p, item)
    return tables, None if empty == 8 or len(campaigns) < 3 else \
        '%d missions with an empty bar instead of 8' % empty


def check_planets(D, T, A, fonts, pal, campaign, flight, M):
    from thumby_engine.platform import display
    st = campaign.State(A)
    fl = flight.Flight(T, A, fonts, pal, st, D.Mission(0, 1, 0),
                       {'cockpit': 0})
    if fl.sky.ps is None or fl.sky.ps.n != 27:
        return 'the combined planet set did not load'
    if fl.sky.ps.largest > 640:
        return 'a planet frame needs a larger cache pool'
    if fl.sky.pp[12] != 2:
        return 'the first star system selected the wrong frame'
    M.identity(fl.w.o[0].m)
    fl.set_view(256)
    buffers = list(fl.cache.buf)
    display.fill(0)
    for _ in range(100):
        fl.sky.draw_planets(display.buffer, pal, fl.cache, fl.cam)
    if len(buffers) != 19 or not all(a is b for a, b in
                                     zip(buffers, fl.cache.buf)):
        return 'planet drawing changed the fixed frame cache'
    raw = bytes(display.buffer)
    count = sum(raw[i] != 0 or raw[i + 1] != 0
                for i in range(0, len(raw), 2))
    if count < 100:
        return 'the centred planet was not visible'
    for c in range(3):
        if not D.exists('mod%d.wc' % c):
            continue
        for series in range(1, 14):
            fl.sky.load_planets(c, series)
            if fl.sky.ps is None:
                return 'campaign %d series %d has no planet set' % (c, series)
            for i in range(4):
                frame = fl.sky.pp[12 + i]
                if frame >= 0 and not fl.sky.ps.has(frame):
                    return 'campaign %d series %d slot %d is invalid' % (
                        c, series, i)
    exists = D.exists
    D.exists = lambda name: False if name == 'planets.wcs' else exists(name)
    try:
        fl.sky.load_planets(0, 1)
        if fl.sky.ps is not None:
            return 'a missing planet set did not fall back'
        fl.sky.draw_planets(display.buffer, pal, fl.cache, fl.cam)
    finally:
        D.exists = exists
    return None


def check_cache(D):
    try:
        import struct

        class S:
            uid = 42
            n = 20
            res = 64

            def __init__(self):
                self.table = b''.join(
                    struct.pack('<IBBbb', i + 1, 1, 1, 0, 0)
                    for i in range(self.n))

            def read(self, off, view):
                view[:] = bytes([off]) * len(view)

        s = S()
        cache = D.FrameCache()
        first = cache.get(s, 3)
        if first < 0 or cache.get(s, 3) != first:
            return 'frame cache lookup is not stable'
        for i in range(20):
            cache.get(s, i)
        for i, key in enumerate(cache.key):
            if key >= 0 and (cache.map.get(key) != i or
                             cache.buf[i][0] != (key % 256) + 1):
                return 'frame cache map or pixels are wrong'
        if len(cache.map) != sum(k >= 0 for k in cache.key):
            return 'frame cache map has stale entries'
        cache.reset()
        if cache.map or any(k >= 0 for k in cache.key):
            return 'frame cache reset did not clear the map'
        return None
    except Exception as exc:
        return '%s: %s' % (type(exc).__name__, exc)


def check_asteroids(D, T, A, campaign, W):
    try:
        cases = ((0, 1, 0, 10, 3, 0, 3),
                 (2, 4, 0, 6, 2, 4, 7))
        for c, s, m, slot, nav, density, expected in cases:
            state = campaign.State(A)
            state.campaign = c
            state.series = s
            w = W.World(T, A, D.Mission(c, s, m), state)
            w.hazards = []
            w.haz_ms = []
            w.add_hazard_field(slot, nav)
            if len(w.hazards) != 1 or w.hazards[0][5] != density:
                return 'asteroid field density was not read'
            h = w.hazards[0]
            p = w.o[0]
            W.M.identity(p.m)
            p.x = h[0] << 8
            p.y = h[1] << 8
            p.z = h[2] << 8
            w.hazard_turn()
            count = sum(ob.cls in (W.C_ASTEROID, W.C_MINE)
                        for ob in w.o[W.NSHIP:])
            if count != expected or w.active_hazard is not h:
                return 'asteroid field has the wrong initial density'
            p.x = (h[0] + 100000) << 8
            w.hazard_turn()
            count = sum(ob.cls in (W.C_ASTEROID, W.C_MINE)
                        for ob in w.o[W.NSHIP:])
            if count or w.active_hazard is not None:
                return 'asteroid field did not reset after exit'
        return None
    except Exception as exc:
        return '%s: %s' % (type(exc).__name__, exc)


def check_training(D, T, A, fonts, pal, campaign, flight, training, W):
    try:
        arcade = training.Arcade(0)
        arcade.begin_wave(2)
        if arcade.bonus != 5800 or arcade.countdown != 5:
            return 'arcade bonus or countdown is wrong'
        event = 0
        for _ in range(5):
            event = arcade.turn()
        if event != 1 or arcade.score != arcade.bonus:
            return 'arcade bonus was not awarded'
        arcade.time = 6
        arcade.countdown = 0
        if arcade.turn() != 4 or arcade.time != 0:
            return 'arcade timer did not expire'
        state = campaign.State(A)
        state.callsign = 'OTHER'
        scores = training.HighScores(A, state, None)
        if scores.name(8) != b'MAVERIK':
            return 'arcade high score uses the wrong pilot name'
        if scores.insert(8, 13000) != 0 or scores.entries[0][1] != 13000:
            return 'arcade high score was not sorted'
        import os
        import json
        filename = 'wc1-test-save.json'
        old_save = campaign.SAVE_FILE
        try:
            os.remove(filename)
        except OSError:
            pass
        try:
            state.missions = 7
            state.callsign = 'KEEP'
            with open(filename, 'w') as f:
                json.dump(state.to_dict(), f)
            saved = training.HighScores(A, state, filename)
            saved.insert(8, 14000)
            if not saved.save():
                return 'arcade high score could not be saved'
            with open(filename, 'r') as f:
                data = json.load(f)
            if data['simulator_high_scores']['name'] != 'MAVERIK' or \
                    data['missions'] != 7 or data['callsign'] != 'KEEP':
                return 'arcade high score did not merge with the campaign save'
            loaded = training.HighScores(A, state, filename)
            if loaded.player_score() != 14000 or \
                    loaded.name(8) != b'MAVERIK':
                return 'arcade high score did not survive reload'
            loaded.insert(8, 100)
            if loaded.player_score() != 14000:
                return 'arcade high score was overwritten by a lower score'
            campaign.SAVE_FILE = filename
            if not state.save():
                return 'campaign save failed'
            campaign.SAVE_FILE = old_save
            reloaded = training.HighScores(A, state, filename)
            if reloaded.player_score() != 14000:
                return 'campaign save erased the simulator score'
        finally:
            campaign.SAVE_FILE = old_save
            try:
                os.remove(filename)
            except OSError:
                pass
        cockpit = D.load('ck4.wc')
        if len(cockpit) != D.CK_SIZE:
            return 'simulator cockpit has the wrong size'
        picture = D.load('trainbg_128_96.COL.bin')
        if len(picture) != 8 + 128 * 96 * 2 or \
                int.from_bytes(picture[:2], 'little') != 128 or \
                int.from_bytes(picture[2:4], 'little') != 96:
            return 'training backdrop has the wrong header'
        if D.SpriteSet('opponents.wcs').n != 12:
            return 'training opponent set does not have 12 frames'
        for mission in range(4):
            state = campaign.State(A)
            state.campaign = 0
            state.series = 0
            arcade = training.Arcade(mission)
            fl = flight.Flight(T, A, fonts, pal, state,
                               D.Mission(0, 0, mission),
                               {'cockpit': 1}, arcade=arcade)
            try:
                w = fl.w
                if fl.ck != cockpit[4:20]:
                    return 'simulator did not select ck4'
                if fl.sky.ps is not None:
                    return 'simulator loaded campaign planets'
                if w.o[0].typ != 0:
                    return 'simulator changed the player ship'
                before = arcade.score
                w.affect_mission_score(0, 1, -1)
                if arcade.score != before + 70 or \
                        not arcade.score_line.endswith(b'0'):
                    return 'simulator kill scoring is wrong'
                for ob in w.o[1:W.NSHIP]:
                    if ob.cls >= W.C_SHIP and ob.side == W.SIDE_KILRATHI and \
                            ob.typ != mission + 9:
                        return 'simulator spawned the wrong opponent'
                fl.draw()
                for _ in range(4):
                    for ob in w.o[1:W.NSHIP]:
                        if ob.cls >= W.C_SHIP and \
                                ob.side == W.SIDE_KILRATHI:
                            w.remove(ob)
                    w.set_up_next_wave()
                    while arcade.countdown:
                        event = arcade.turn()
                        if event == 1:
                            if w.wave == -1:
                                w.result = W.R_LANDED
                            else:
                                arcade.wave += 1
                    if w.result:
                        break
                if w.result != W.R_LANDED:
                    return 'simulator mission %d did not land' % mission
                if state.missions or state.series != 0:
                    return 'simulator changed campaign progress'
            finally:
                fl.close()
                del fl
        state = campaign.State(A)
        state.campaign = 0
        state.series = 0
        arcade = training.Arcade(0)
        fl = flight.Flight(T, A, fonts, pal, state,
                           D.Mission(0, 0, 0), {'cockpit': 1}, arcade=arcade)
        try:
            from thumby_engine.platform import display
            fl.w.explode(1, 0)
            calls = []
            original = fl._draw_game_over_text

            def record_text(*args):
                calls.append(args)
                return original(*args)

            fl._draw_game_over_text = record_text
            slam = display.cinematic_slam
            poll = display.poll
            display.cinematic_slam = lambda: None
            display.poll = lambda: None
            try:
                ok = fl.game_over(22)
            finally:
                display.cinematic_slam = slam
                display.poll = poll
            if not ok or fl.w.tick != 22 or \
                    fl.w.o[0].cls != W.C_NULL or len(calls) != 1:
                return 'simulator death animation did not run'
        finally:
            fl.close()
            del fl
        return None
    except Exception as exc:
        return '%s: %s' % (type(exc).__name__, exc)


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
    import training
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
    err = check_planets(D, T, A, fonts, pal, campaign, flight, M)
    print('planets, suns and nebulae:', err or 'ok')
    if err:
        failed += 1
    err = check_training(D, T, A, fonts, pal, campaign, flight, training, W)
    print('training simulator:', err or 'ok')
    if err:
        failed += 1
    err = check_asteroids(D, T, A, campaign, W)
    print('asteroid density:', err or 'ok')
    if err:
        failed += 1
    err = check_cache(D)
    print('frame cache map:', err or 'ok')
    if err:
        failed += 1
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
    there = [c for c in range(3) if args.campaign in (-1, c) and
             D.exists('mod%d.wc' % c)]
    held, err = check_burials(D, T, A, fonts, pal, campaign, flight, there)
    print('wingmen buried, each with his own words: %d: %s' % (
        held, err or 'ok'))
    if err:
        failed += 1
    tables, err = check_bar(D, A, campaign, there)
    print('pilots offered in the bar: %d: %s' % (tables, err or 'ok'))
    if err:
        failed += 1
    err = check_numbers(D, W, flight.Flight(
        T, A, fonts, pal, campaign.State(A), D.Mission(0, 2, 0),
        {'cockpit': 0}))
    print('constants and the list of objects:', err or 'ok')
    if err:
        failed += 1
    err = check_blows(D, W, flight.Flight(
        T, A, fonts, pal, campaign.State(A), D.Mission(0, 1, 0),
        {'cockpit': 0}))
    print('who survives a killing blow:', err or 'ok')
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
