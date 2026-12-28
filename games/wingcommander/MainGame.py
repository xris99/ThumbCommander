# Wing Commander for the ThumbyColor - a port harness in the spirit of
# https://github.com/neuromancer/wc1-re: the original game's missions,
# campaign tree, conversations, ships, cockpits, flight model and pilot
# AI, driven by this engine instead of DOS/Win32 and SDL.
#
# No Origin data is part of this repository. tool/wc1_convert.py turns
# your own copy of the game (WC.EXE + GAMEDAT) into the files under
# assets/; without them the game only shows how to make them.
#
#   world.py     the simulation (ships, weapons, damage, missions)
#   ai.py        pilot intelligence and the manoeuvre scripts
#   flight.py    cockpit, renderer, controls
#   talk.py      briefing / debriefing / bar conversations
#   campaign.py  series tree, scoring, promotions, the saved game
#   wcdata.py    asset loaders        wcgfx.py  pixel loops (viper)
#   wcmath.py    integer 3-D math     ui.py     menus and text pages
#   scene.py     cutscene interpreter ("Meanwhile..." between series)
#   titleseq.py  the opening cinematic (the menu is ui.gfx_menu)
#   introfx.py   the Origin FX startup intro (orchestra, Earth, logo)
#
# The game logic is derived from wc1-re and therefore GPL-3.0 (see
# LICENSE.txt in this directory).

from thumby_engine.platform import (display, IS_THUMBY_COLOR, buttonA,
                                    buttonB, buttonMENU)
from thumbyHardware import reset
from gc import collect, mem_free
import json
import sys

if IS_THUMBY_COLOR:
    from engine import freq
    freq(250_000_000)

# A Thumby, not the PC emulation of one
DEVICE = IS_THUMBY_COLOR and sys.implementation.name != 'cpython'


def release_engine_audio():
    """Unload the engine's sample player and its cutscene player. This
    game uses neither - its sound is wcaudio.py - and their code and
    buffers take some 11 KB, which the music needs. Both are gone once
    nothing refers to them: the platform's names, the packages'
    attributes and sys.modules."""
    platform = sys.modules['thumby_engine.platform']
    for name in ('load', 'play', 'stop', 'set_volume', 'set_loop',
                 'get_position', 'set_end_callback', 'clear_end_callback',
                 'open_id', 'play_id', 'close_ids', 'audio_load',
                 'audio_play', 'audio_stop', 'audio_set_loop',
                 'audio_get_position', 'audio_set_end_callback',
                 'audio_clear_end_callback', 'audio_open_id',
                 'audio_play_id', 'audio_close_ids', 'init_cutscene_utils',
                 'play_cutscene_animation', '_play_cutscene',
                 'create_cancel_callback', '_create_cancel'):
        if hasattr(platform, name):
            setattr(platform, name, None)
    # options.py imports this one
    platform.audio_set_volume = lambda value: None
    for package, part in (('audio', 'hardware'), ('cutscene', 'color')):
        name = 'thumby_engine.' + package
        for owner, attr in ((name, part), ('thumby_engine', package)):
            module = sys.modules.get(owner)
            if module is not None and hasattr(module, attr):
                delattr(module, attr)
        sys.modules.pop(name + '.' + part, None)
        sys.modules.pop(name, None)


import wcdata as D


def mem(tag):
    """Collect, then report the free heap. The lines tell where the RAM
    goes when the game runs out of it on a device."""
    collect()
    print('WC mem', tag, mem_free())


# Memory plan. The heap of the ThumbyColor is small (about 190 KB once
# the engine is up) and MicroPython's allocator does not move blocks,
# so a large block must be claimed before the heap is cut up:
#   1. the frame cache, the largest block the game ever needs, right
#      here, once, for the whole session. It is the one standing
#      reservation this game keeps; its content is forgotten (reset)
#      at every phase boundary, so no stale frames ride into the
#      phase that follows;
#   2. the code a flight needs is not claimed at start-up: a
#      cinematic never flies. Game.fly claims it at launch, where the
#      room is large again; a pop gives a module back in full, code
#      included, once nothing holds it, so the flight-free stretch
#      holds neither;
#   3. every other large buffer belongs to the phase that uses it:
#      claimed when that phase starts, after everything the last
#      phase held has been popped and collected, and given back whole
#      when the phase ends. Nothing is ever borrowed from a standing
#      reservation, so each phase begins with the room entire.
if DEVICE:
    release_engine_audio()
display.use_engine_buffer()     # gives back 32 KB; before any drawing
mem('start')
CACHE = D.FrameCache()
mem('buffers')

import ui
import wcgfx as G
# flight and ai are not here: they are claimed at launch and released
# when the flight lets go, so the flight-free stretch holds neither;
# booting them would hold some 44 KB through the title instead.
# world is not here either: the title's import of titleseq pulls it
# in itself, so a boot copy would spend the title's room twice. The
# mission flow binds the name where it needs the R_* constants; the
# name is free there because flight imported the module first.
# Game.fly claims flight and ai at launch; Game.options borrows
# flight briefly for the speed names.
mem('code')

OPT_FILE = 'wc_settings.json'
# Free heap the title movie needs before it starts: its module, canvas,
# world and font take some 107,000 bytes (docs/12: 'pop' minus 'font').
TITLE_ROOM = 122000
# and what has to be free before any other song starts: the music itself
# takes some 15 KB, the largest scenes 60 KB
SCENE_ROOM = 75000
SHIP_NAMES = (b'Hornet', b'Rapier', b'Scimitar', b'Raptor')
CAMPAIGNS = (b'Wing Commander', b'Secret Missions', b'Secret Missions 2')
SM2_PILOTS = (b'DOOMSDAY', b'JAZZ')     # 11 and 12, who are not in ai.wc
CAMPAIGN_FRAMES = (0, 2, 3)    # ti4.wcs button of each campaign: the set
                               # runs Vega, Continue, Secret, its sequel,
                               # Options, Exit, so campaigns 1 and 2 skip
                               # frame 1, which says "Continue Campaign"
def gc_pace():
    """Collect before garbage has spread over the whole heap, so that what
    stays free stays in larger pieces.

    The threshold counts every block handed out, also those that come back
    at once: the variables of each larger Python function that is called.
    Of what a flight asks for, at most a fifth is garbage, so twice the
    free heap is counted when two fifths of it are used up. (Half the free
    heap, as it was before, meant 40 collections a second.)"""
    try:
        from gc import threshold
        threshold(max(4096, mem_free() * 2))
    except (ImportError, AttributeError):
        pass                        # the PC emulation has no such call


def assets_stale():
    """True if a ship frame is larger than the biggest frame buffer:
    data written by an older tool/wc1_convert.py."""
    for i in range(32):
        try:
            f = D.asset('sh%02d.wcs' % i)
        except OSError:
            continue
        head = f.read(8)
        f.close()
        if len(head) == 8 and (head[6] | (head[7] << 8)) > D.MAX_FRAME:
            return True
    return False


def load_opts():
    opts = {'cockpit': 1, 'invert': 0, 'sound': 1, 'music': 1,
            'rumble': 1, 'speed': 0, 'volume': 75}
    try:
        with open(OPT_FILE, 'r') as f:
            opts.update(json.load(f))
    except (OSError, ValueError):
        pass
    return opts


def save_opts(opts):
    try:
        with open(OPT_FILE, 'w') as f:
            json.dump(opts, f)
    except OSError:
        pass


def no_data():
    """Shown when assets/ has not been filled by the converter."""
    display.setFPS(15)
    lines = ('WING COMMANDER', '', 'Game data missing.', '',
             'On a PC run', ' tool/', ' wc1_convert.py', 'with your own',
             'copy of the game,', 'then deploy again.', '', 'A: exit')
    while True:
        display.fill(0)
        y = 4
        for ln in lines:
            display.drawText(ln, 0, y, 0xFFFF)
            y += 10
        display.update()
        a = buttonA.justPressed()
        menu = buttonMENU.justPressed()
        if a or menu:
            reset()
            return


def ui_notice(lines):
    display.setFPS(15)
    while True:
        display.fill(0)
        y = 4
        for ln in lines:
            display.drawText(ln.decode(), 0, y, 0xFFFF)
            y += 10
        display.update()
        if buttonA.justPressed():
            return


class Game:
    def __init__(self):
        self.opts = load_opts()
        self.T = D.Types()
        # ai.wc - some 2 KB - parsed at start-up; the title world
        # rides the tables read here instead of parsing them again.
        self.ai = D.Ai()
        self.pal = bytearray(D.load('pal.wc'))
        ui.setup(D.Font(2), D.Font(1), self.pal)
        # Audio is optional and phase-owned.  In particular, do not open
        # the old sample handles at boot: the FM player reads tim.wc and
        # sfx.wc only while a menu or flight actually needs them.
        self.sfx = bool(IS_THUMBY_COLOR and D.exists('tim.wc') and
                        D.exists('sfx.wc'))
        for name in ('tim.wc', 'mus.wc', 'sfx.wc'):
            if not D.exists(name):
                print('WC audio: missing', D.A + name)
        self.audio = None
        self.audio_track = -1
        self.audio_branch = -1
        self.music_request = (-1, True, 0)
        if DEVICE and self.sfx and self.opts.get('sound', 1):
            # Core 1's loop and its stack stay for good: claim them now,
            # while the heap is in one piece.
            try:
                import wcout
                wcout.start()
            except Exception as exc:
                print('WC audio: core 1:', repr(exc))
        self.st = None
        self.camp = None
        # Ordinary menus, notices and scenes use this push rate. Video
        # presentations use the display's shared 62 ms cinematic clock;
        # flight sets its own rate. docs/06 6.1.
        display.setFPS(20)
        mem('ready')

    # --- phase-owned FM audio -------------------------------------------------
    def _new_music_player(self):
        # Keep the import local: once the player exists, no module global is
        # needed by the scene, and _unload_audio_modules can really pop it.
        import wcmusic
        player = wcmusic.MusicPlayer(music=True, start_output=False)
        del wcmusic
        return player

    def _unload_audio_modules(self):
        audio = self.audio
        self.audio = None
        self.audio_track = -1
        self.audio_branch = -1
        try:
            if audio is not None:
                audio.close()
        except Exception:
            # A missing/closed output backend must not strand the scene.
            pass
        del audio
        # A live Player keeps its class and module globals alive.  Drop the
        # instance first, then pop both modules and collect their code.
        # wcfm and wcout stay: core 1 uses wcout as long as the game runs.
        sys.modules.pop('wcmusic', None)
        sys.modules.pop('wcaudio', None)
        collect()

    def _play_music(self, number, loop=True, branch=0, hold=False):
        """Start a scene song, or keep the current one if it is unchanged.
        hold=True only prepares it: the scene calls audio.begin() with its
        first picture, so that loading does not put it behind the music."""
        self.music_request = (number, loop, branch)
        if not self.opts.get('sound', 1):
            self._stop_music(clear=False)
            return False
        if number < 0 or not self.sfx or not D.exists('mus.wc'):
            return False
        if self.audio is not None and self.audio_track == number and \
                self.audio_branch == branch and self.audio.music_playing:
            if self.audio._output and self.audio._output_error is None:
                if not hold:
                    self.audio.begin()
                return True
            # The sequencer may still be alive, but a dead mixer is not a
            # successfully playing scene.  Restart the output below.
        if DEVICE and self.audio is None:
            collect()
            if mem_free() < SCENE_ROOM:
                print('WC audio: no song %d, only %d bytes free' % (
                    number, mem_free()))
                return False
        try:
            if self.audio is None:
                self.audio = self._new_music_player()
            else:
                # Restart even for the same song when its branch changes.
                self.audio.unload_song()
                self.audio_track = -1
            self.audio.set_volume(self.opts.get('volume', 75))
            self.audio.set_branch(branch)
            if not self.audio.play_music(number, loop):
                self._unload_audio_modules()
                return False
            if not self.audio._output and \
                    not self.audio._start_output(hold):
                self._unload_audio_modules()
                return False
            if self.audio._output_error is not None:
                self._unload_audio_modules()
                return False
            self.audio_track = number
            self.audio_branch = branch
            return True
        except Exception as exc:
            # The game goes on without music, but says why.
            print('WC audio: song %d:' % number, repr(exc))
            self._unload_audio_modules()
            return False

    def _stop_music(self, clear=True):
        self._unload_audio_modules()
        if clear:
            self.music_request = (-1, True, 0)

    def set_audio_volume(self, value):
        if self.audio is not None:
            self.audio.set_volume(value)

    def set_audio_sound(self, enabled):
        self.opts['sound'] = 1 if enabled else 0
        if not enabled:
            self._stop_music(clear=False)
        elif self.music_request[0] >= 0:
            self._play_music(*self.music_request)

    # --- title and main menu ----------------------------------------------------
    def static_title(self):
        """The plain title screen: what shows when titleseq's art is
        missing."""
        self._play_music(23)
        fb = display.buffer
        display.fill(0)
        ui.text.centre(fb, b'WING COMMANDER', 50, ui.AMBER)
        ui.text.centre(fb, b'WING COMMANDER', 4, ui.AMBER)
        ui.small.centre(fb, b'THUMBYCOLOR EDITION  -  PRESS A', 118,
                        0xBDF7)
        ui.wait_release()
        while True:
            display.update()
            if buttonA.justPressed():
                return

    def intro(self):
        """SdlPlayDosStartupIntro (introfx.play, dos_intro.c:239): the
        Origin FX opening the DOS game shows before its title - the
        orchestra under its spotlight, the Earth behind it, the ORION
        logo zooming in and the fireworks that close it. The original
        plays it once per program start; it is skipped silently when
        its art is missing, as the title falls back to its static
        picture. The module is held only while it runs, like a
        funeral. scramble, its drawing engine, stays loaded
        afterwards; its frame scratch is claimed with the module and
        goes back to the heap when the title's pop list lets go."""
        # introfx owns the 62 ms picture schedule and its music-marker
        # waits; the ordinary menu rate stays untouched.
        self._play_music(19, loop=False, hold=True)
        import introfx
        introfx.play(self.audio)
        del introfx
        sys.modules.pop('introfx', None)
        self._stop_music()
        collect()

    def title(self):
        """The opening cinematic (titleseq.title, title.c:135): the movie
        only. The one menu, main_menu, is what follows the movie, whether
        it played to its end or the player left it early - so nothing but
        the static-picture fallback is decided here. The module is held
        only while it runs, like a conversation or a funeral."""
        # A phase starts with the room entire. Everything a flight or
        # a cutscene ever held - flight and pilot code included, the
        # title never flies - is popped and collected here first, so
        # titleseq and the world it pulls land in one fresh run of the
        # heap instead of small pieces carved out of a fragmented free
        # list. The cache forgets its frames too: what a flight cached
        # is done with.
        if 'flight' in sys.modules:
            sys.modules.pop('flight', None)
            sys.modules.pop('ai', None)
        self._drop_scenes()
        mem('pop')
        self._play_music(23, hold=True)
        if DEVICE and self.audio is not None:
            # The title movie comes first: it ends in a MemoryError if it
            # finds less than this, so rather show it without music.
            mem('music')
            if mem_free() < TITLE_ROOM:
                print('WC audio: no music in the title, it needs', TITLE_ROOM)
                self._stop_music(clear=False)
        try:
            r = self._title_movie()
        except MemoryError as exc:
            if self.audio is None:
                raise
            print('WC audio: title again without music:', repr(exc))
            self._stop_music(clear=False)
            sys.modules.pop('titleseq', None)
            self._drop_scenes()
            r = self._title_movie()
        if r is None:                # the art is missing: the picture
            self.static_title()      # plays the part of the cinematic

    def _drop_scenes(self):
        for m in ('world', 'wcmath', 'sky', 'scramble', 'launchseq',
                  'ejectseq', 'introfx', 'funeralseq', 'deathseq',
                  'scene', 'training'):
            sys.modules.pop(m, None)
        CACHE.reset()
        collect()

    def _title_movie(self):
        # The title's canvas, 14 KB in one block, is the title's own:
        # claimed now while the heap is fresh and given back whole when
        # the title ends. If the ask fails, titleseq runs its
        # text-less path instead of raising.
        try:
            TXT = bytearray(128 * 112)
        except MemoryError:
            TXT = None
        import titleseq
        mem('title')
        r = titleseq.title(self.T, CACHE, TXT, self.ai,
                           self.audio.begin if self.audio else None)
        CACHE.reset()                # the title's frames are done with
        del TXT                      # the canvas goes back to the heap
        del titleseq
        sys.modules.pop('titleseq', None)
        collect()
        return r

    def main_menu(self):
        """The game's one menu - at every start of the run and on every
        back, in the title menu's option graphics (ui.gfx_menu). Returns
        True when a campaign is ready to fly, False when the player
        chose Exit."""
        self._play_music(23)
        import campaign
        while True:
            saved = campaign.State(self.ai)
            has_save = saved.load() and saved.over == 0
            items = []
            acts = []
            frames = []          # ti4.wcs: 0 Vega, 1 Continue, 2 Secret
            if has_save:         # Missions, 3 its sequel, 4 Options,
                items.append(b'Continue')   # 5 Exit - the last three
                acts.append(-1)             # synthesized in frame 1's
                frames.append(1)            # style by wc_menu_frames
            for c in range(3):
                if D.exists('mod%d.wc' % c):
                    items.append(b'New: ' + CAMPAIGNS[c])
                    acts.append(c)
                    frames.append(CAMPAIGN_FRAMES[c])
            items.append(b'Options')
            acts.append(10)
            frames.append(4)
            items.append(b'Exit')
            acts.append(11)
            frames.append(5)
            k = ui.gfx_menu(items, frames)
            if k < 0:
                continue                # back re-shows the menu; the
                                        # static title screen is retired
            a = acts[k]
            if a == -1:
                self.st = saved
                return True
            if a == 10:
                self.options()
            elif a == 11:
                return False
            else:
                if has_save and ui.menu(b'OVERWRITE SAVE?',
                                        [b'No', b'Yes']) != 1:
                    continue
                self.st = campaign.State(self.ai)
                self.st.campaign = a
                self.st.save()
                return True

    def options(self):
        # The title lets the flight code go until a flight needs it
        # (docs/12 12.2); the speed names live there, so the module
        # comes back for this menu. options.py is the settings screen
        # itself - its own module so the menu can be loaded and let
        # go again, and it saves keymap.json when it closes.
        import flight
        import options
        scr = options.SettingsScreen(self.opts, flight.TURN_MS,
                                     flight.SPEED_NAMES, self)
        scr.run()
        save_opts(self.opts)
        # Let the flight code go again when the menu closes -
        # it came back only for the speed names, and it drags
        # ai with it (flight.py:29); the rest of the flight-
        # free stretch does not want either held in the heap
        # the title churned (docs/12 12.2). The options module
        # goes with them, popped and collected so the menu
        # leaves nothing behind.
        sys.modules.pop('flight', None)
        sys.modules.pop('ai', None)
        sys.modules.pop('options', None)
        sys.modules.pop('wckeys', None)
        collect()

    # --- aboard the Tiger's Claw ----------------------------------------------------
    def carrier(self):
        """The ship between missions. Returns False to leave the game."""
        import campaign
        st = self.st
        self.camp = D.Campaign(st.campaign)
        sel = 0
        while True:
            self._play_music(35)
            if st.over or st.series < 1:
                return True
            mis = D.Mission(st.campaign, st.series, st.mission)
            if not mis.valid:
                ui.message(b'CAMPAIGN', b'There are no more missions.')
                st.over = 1
                st.save()
                return True
            title = mis.series_name[:14] + b' ' + \
                str(st.mission + 1).encode()
            sel = ui.menu(title, [b'Mission briefing', b'Rec room',
                                  b'Kill board', b'Service record',
                                  b'Options', b'Save and exit'], sel,
                          hint=b'TCS TIGER\'S CLAW',
                          pic='bunks_128_96.COL.bin')
            if sel < 0 or sel == 5:
                st.save()
                return True
            if sel == 0:
                self.mission(mis)
                sel = 0
            elif sel == 1:
                self.rec_room(mis)
            elif sel == 2:
                self.kill_board()
            elif sel == 3:
                self.record()
            elif sel == 4:
                self.options()

    def talk(self, title, mis, which, picture, out=None, map_draw=None,
             music=None):
        """One conversation of this mission's packet. The packet (up to
        some 15 KB), the head and the backdrop are the conversation's
        own: claimed when it starts, given back whole when it ends, so
        the talking head runs in room that is all its own."""
        # Whatever a flight left loaded goes first: the head asks some
        # 18 KB in one block and the heap must be swept clean for it.
        # A later mission re-imports what it needs, and pays its
        # landing again - the price of starting each phase fresh.
        for m in ('flight', 'ai', 'world', 'wcmath', 'sky', 'scene'):
            sys.modules.pop(m, None)
        collect()
        if music is None:
            music = 30 if title == b'REC ROOM' else 25
        self._play_music(music)
        import talk
        st = self.st
        # of the mission `mis`: at the debriefing the campaign has moved
        # on to the next one already
        pk = D.briefing_packet(*mis.place)
        pilot = -1
        if which == 1:
            # who stands by at the debriefing, if he is alive
            # (nDebriefingPersonality, gameflow.c:344)
            p = self.camp.series(out.flown_series)[0]
            if 0 <= p < len(st.death) and st.death[p] == 0:
                pilot = p

        def salute():
            # MUSIC_SALUTE at the next exit of the song (screens.c:688)
            if self.audio is not None:
                self.audio.queue_music(26)
                self.audio_track = -1

        t = talk.Talk(self.ai, st, out, map_draw=map_draw,
                      picture=picture, pilot=pilot, salute=salute)
        t.run(title, pk, which, mis.series_name)
        del t, pk, talk
        sys.modules.pop('talk', None)
        sys.modules.pop('roomseq', None)
        collect()

    def bar_menu(self, mis):
        """Who can be talked to (RecRoom, killbrd.c): Shotglass, and the
        pilots who sit there, if they are still alive. Returns the menu's
        lines and the conversation of each."""
        items = [b'Talk to SHOTGLASS']
        talks = [2]
        seats = self.camp.bar(mis.place[1], mis.place[2])
        for i in (0, 1):
            p = seats[i]
            if p >= 0 and self.st.alive(p):
                items.append(b'Talk to ' + (
                    SM2_PILOTS[p - 11] if p > 10 else self.ai.pilots[p][1]))
                talks.append(4 - i)
        return items, talks

    def rec_room(self, mis):
        self._play_music(30)
        items, talks = self.bar_menu(mis)
        items.append(b'Training simulator')
        talks.append(-1)
        k = 0
        while True:
            k = ui.menu(b'REC ROOM', items, k,
                        pic='recroom_128_96.COL.bin')
            if k < 0:
                return
            if talks[k] < 0:
                self.training()
            else:
                self.talk(b'REC ROOM', mis, talks[k], 'bar_128_61.COL.bin')

    def training(self):
        training = None
        try:
            import training
            training.run(self)
        finally:
            if training is not None:
                del training
            sys.modules.pop('training', None)
            sys.modules.pop('world', None)
            sys.modules.pop('wcmath', None)
            collect()

    def kill_board(self):
        self._play_music(30)
        st = self.st
        rows = []
        for i in range(len(st.pilots)):
            if st.death[i] == 0:
                rows.append((st.pilots[i][1], st.pilots[i][0],
                             self.ai.pilots[i][1]))
        rows.append((st.kills, st.missions, st.callsign.encode()))
        rows.sort(reverse=True)
        fb = display.buffer
        display.fill(0)
        ui.frame_title(b'KILL BOARD')
        ui.small.draw(fb, b'PILOT', 4, 15, ui.GREY)
        ui.small.draw(fb, b'SORTIES', 68, 15, ui.GREY)
        ui.small.draw(fb, b'KILLS', 102, 15, ui.GREY)
        y = 24
        for r in rows:
            me = r[2] == st.callsign.encode()
            col = ui.YELLOW if me else ui.WHITE
            ui.text.draw(fb, r[2], 4, y, col)
            ui.text.draw(fb, str(r[1]).encode(), 76, y, col)
            ui.text.draw(fb, str(r[0]).encode(), 106, y, col)
            y += 10
        ui.wait_key()

    def record(self):
        # This is the barracks service-record page, not the colonel's
        # office (track 36, whose office scene is not implemented yet).
        self._play_music(35)
        st = self.st
        lines = [self.ai.ranks[min(4, st.rank)] + b' ' + st.name.encode(),
                 b'Callsign ' + st.callsign.encode(),
                 b'Sorties ' + str(st.missions).encode() +
                 b'   Kills ' + str(st.kills).encode(),
                 b'Flying: ' + SHIP_NAMES[st.ship if 0 <= st.ship < 4 else 0],
                 b'Date ' + ('%04d.%03d' % (st.year, st.day)).encode()]
        for i in range(5):
            if st.medals[i]:
                lines.append(self.ai.medals[i] + b' x' +
                             str(st.medals[i]).encode())
        ui.page(b'SERVICE RECORD', lines)

    # --- one mission -------------------------------------------------------------------
    def mission(self, mis):
        import campaign
        st = self.st

        def flight_plan(y0, h, dest):
            ui.draw_map(mis, y0, h, dest=dest)

        self.talk(b'BRIEFING', mis, 0, 'brief_128_61.COL.bin',
                  map_draw=flight_plan)
        k = ui.menu(b'LAUNCH?', [b'Launch', b'Flight plan', b'Back'])
        while k == 1:
            self.show_plan(mis)
            k = ui.menu(b'LAUNCH?', [b'Launch', b'Flight plan', b'Back'])
        if k != 0:
            return
        # The hard scenes the original plays around the launch
        # (gameflow.c:335-354): the walk through the hangar, the climb
        # onto the deck, the blast doors parting past the cockpit. The
        # ship is the type of the mission's player ship record
        # (gameflow.c:338-340) - the same one init_ship assigns to the
        # flight (world.py:465, 488).
        ship = mis.ship(mis.player_ship)[0]
        import scramble, launchseq
        self._play_music(27, loop=False)
        scramble.hangar()            # PlayScrambleHangarScene :337
        scramble.deck(ship)          # scramble() :341
        self._play_music(28, loop=False)
        launchseq.door(ship)         # LaunchPlayerShip() :354
        launchseq.cleanup()          # let go of the sets: the scenes
                                     # after the flight load them again
        # The two modules leave with this frame's names before the
        # flight is built. fly() pops them from sys.modules, but a pop
        # returns a module only when nothing holds it (docs/12 12.4):
        # these names are the holders, launchseq's globals hold
        # scramble with them, and scramble's hold its 12,288 byte
        # frame scratch. Dropping them here is what gives the flight
        # the room to claim the cockpit's 12 KB with its own code.
        del scramble, launchseq
        world, result = self.fly(mis)
        # world came with flight (flight.py:28), so binding the name
        # here is a hit on the already loaded module, not a copy of
        # code: it is only needed for the R_* constants of the result.
        import world as W
        out = campaign.Outcome()
        out.result = result
        if result == W.R_ABORT:
            return
        if result == W.R_DEAD:
            # Nobody asks for the flight's world any more. Its objects and
            # the module take some 45 KB, and the module only goes when
            # the last name for it goes, this frame's W. With both still
            # here the funeral had no room for its talking heads (device
            # log 2026-12-27, docs/12 12.1).
            del world, W
            sys.modules.pop('world', None)
            mem('death')
            self._play_music(32, branch=0)
            import deathseq          # the death scene draws with
                                     # scramble's helpers: scramble
                                     # lands again for it (docs/12
                                     # 12.2 - every phase pays its
                                     # landing when it starts fresh)
            deathseq.death(ship)     # death_sequence (gameflow.c:401)
            import scramble
            scramble.cleanup()       # free_3Space (:402) before the funeral
            # the scene is done with them: they go before the funeral
            # and the pages ask their room (docs/12 12.4)
            del scramble, deathseq
            sys.modules.pop('scramble', None)
            sys.modules.pop('deathseq', None)
            collect()
            self._play_music(32, branch=1)
            self.funeral(1)          # funeral_sequence (:407): the
                                     # player's own honour guard, played
                                     # before the campaign is ended
            ui.page(b'KILLED IN ACTION', [
                b'Your ship was destroyed.', b'',
                b'The mission can be flown again from the last saved '
                b'game.'], ui.AMBER)
            return
        if result == W.R_LANDED:
            # gameflow.c:362-369: after landing comes the carrier
            # fly-off, then the deck landing with the crew's look at
            # the damage (calculate_damage_level is world.py:1019-1036)
            # The fly-off's phase A - the 100-frame scripted approach
            # (launch.c:200-288) that gameflow.c:363-364 runs on the
            # object the player landed on - needs the live world for
            # the carrier's frame, position and radius and the player's
            # scale; without it flyoff plays the deck slide alone, as
            # the selfplay harness calls it (wc1_selfplay.py:220).
            # ShowCarrierLaunchSequence starts the launch fanfare (28),
            # then landing starts its own fanfare (29), as in launch.c
            # and cutscene.c.  Do not use the landing track for both.
            self._play_music(28, loop=False)
            import launchseq, scramble   # re-claim what fly() let go
                                         # after the flight (docs/12
                                         # 12.2): flyoff's 3-D approach
                                         # imports the sky and the
                                         # flight code for itself,
                                         # guarded - no room, deck
                                         # slide only
            launchseq.flyoff(ship, world)
            self._play_music(29, loop=False)
            scramble.landing(world.damage_level(), ship)
            scramble.cleanup()           # the scenes are done with
                                         # the sprite sets
            del scramble, launchseq
            sys.modules.pop('scramble', None)
            sys.modules.pop('launchseq', None)
            collect()                    # the debriefing's face asks
                                         # its 18 KB over none of this
        if result == W.R_EJECTED:
            self._play_music(31)
            # fly() let the flight code go with the flight (docs/12
            # 12.2); ejectseq lands its own 8.5 KB of code and
            # nothing else now - what the scene draws it imports
            # inside, guarded (docs/12 12.4) - and if even the
            # module does not fit, the pilot is picked up without
            # the chase scene, as a rescue the player never sees,
            # instead of an OOM ending the game.
            try:
                import ejectseq
            except MemoryError:
                ejectseq = None
            if ejectseq is not None:
                # ejection_sequence (:372). The live world, the type
                # table, the palette and the shared cache are what the
                # 3-D chase (eject.c:143-181) needs: the ship snapshot,
                # the pilot's class/radius/scale, the .wcs blits and
                # the sprite sets. Without them eject is the
                # sprite-only scene.
                def leave_music():
                    if self.audio is not None:
                        self.audio.set_leaving()
                try:
                    ejectseq.eject(ship, world, self.T, self.pal, CACHE,
                                   leave_music=leave_music)
                finally:
                    self._stop_music()
                stranded = ejectseq.check_stranded(world)  # :373
                if stranded:
                    ejectseq.stranded()                    # :374-375
                del ejectseq
                sys.modules.pop('ejectseq', None)
                # the seat scene's helper landed inside eject(),
                # guarded: if it fitted, this pop gives its 22.2 KB
                # back, scratch included (docs/12 12.2); if it did
                # not fit there is nothing to give back.
                if 'scramble' in sys.modules:
                    import scramble
                    scramble.cleanup()       # free_3Space (:402)
                    del scramble
                    sys.modules.pop('scramble', None)
                collect()
                if stranded:
                    return                   # the campaign ends here
            else:
                # the import died on the way in: all that can be
                # reclaimed is what a partial landing left behind -
                # with ejectseq's module-top imports gone there is
                # normally nothing in the modules to reclaim.
                if 'scramble' in sys.modules:
                    import scramble
                    scramble.cleanup()
                    del scramble
                    sys.modules.pop('scramble', None)
                collect()
                self._stop_music()
        world.cleanup_objectives()
        out.ejected = result == W.R_EJECTED
        campaign.post_mission(st, self.camp, world, out)
        # the debriefing and a wingman's funeral need the room of both,
        # see above
        del world, W
        sys.modules.pop('world', None)
        collect()
        debrief_music = 33 if out.full_score == 0 or \
            out.score * 10 > out.full_score * 7 else 34
        self._play_music(debrief_music)
        if out.ejected:
            ui.page(b'EJECTED', [
                b'You punched out and were picked up by a rescue '
                b'shuttle. Your fighter is lost.'], ui.AMBER)
        else:
            self.talk(b'DEBRIEFING', mis, 1, 'debrief_128_61.COL.bin', out,
                      music=debrief_music)
        # gameflow.c:468-469: a wingman who did not come back is buried
        # after the debriefing, before the office visit and the report
        if out.wingman_lost:
            self.funeral(0, out)
        self.summary(out, mis)
        campaign.apply_awards(st, out)
        st.save()
        # A finished series plays the scripted transition the original
        # puts between series (pilot.cpp:36 ShowMeanwhileTransition).
        # The campaign endings 0x40/0x41 are handled by ending().
        if 0 <= out.sequence <= 7:
            self.meanwhile(out.sequence, 1 if out.series_failed else 0,
                           out, mis.series_name)
        if out.finished:
            self.ending(out)

    def show_plan(self, mis):
        self._play_music(26)
        fb = display.buffer
        display.fill(0)
        ui.frame_title(b'FLIGHT PLAN')
        ui.draw_map(mis, 13, 62)
        y = 78
        for o in mis.objectives[:6]:
            ui.small.draw(fb, o[2][:31], 3, y, 0xBDF7)
            y += 7
        ui.wait_key()

    def fly(self, mis, arcade=None):
        # Release the menus' player before claiming the flight's larger
        # buffers. The flight loads its own, for effects and music.
        self._stop_music()
        # Nothing a video or a cutscene held is still around by the
        # time a flight starts: talk, introfx, titleseq, ejectseq, the
        # funeral and the death scene each dropped themselves in the
        # function that ran them, and the launch scenes' sprite sets
        # are freed by scramble.cleanup. The launch scenes' modules go
        # here with the caller's names dropped by mission() (docs/12
        # 12.4): scramble carries its 12,288 byte frame scratch, and
        # launchseq held the sky, the flight and the pilot code with
        # its own imports until those moved into _approach - landing
        # them at the launch is what left no hole for the flight
        # (device log 2026-11-27). With all of them collected, the
        # flight's code landing, its world and its cockpit buffer meet
        # a heap in one piece again.
        sys.modules.pop('scene', None)
        sys.modules.pop('launchseq', None)
        sys.modules.pop('scramble', None)
        collect()
        # The cockpit's 12 KB first, while there is a hole that wide:
        # claimed after the flight's code they did not fit, and the
        # flight began without its cockpit (device log 2026-12-26).
        try:
            cockpit = bytearray(D.CK_SIZE)
        except MemoryError:
            cockpit = None
        mem('launch')
        # The title let the flight code go for the flight-free
        # stretch (docs/12 12.2); it comes back here, where the
        # briefing has left its room behind.
        import flight                # noqa: comes back if unloaded
        # flight.py:28 imported world with itself; binding the name
        # now is free - the module is resident, and the end-of-flight
        # screens below read the R_* constants off it.
        import world as W
        # The cockpit's buffer is the flight's own: it goes back whole
        # when the flight ends.
        fl = flight.Flight(self.T, self.ai, (ui.small, ui.text), self.pal,
                           self.st, mis, self.opts,
                           self.sfx and self.opts.get('sound', 1),
                           CACHE, cockpit, arcade)
        del cockpit                 # the flight holds it now
        mem('flight')
        fl.open_audio()
        gc_pace()
        # pictures as fast as the device manages, up to flight.PICTURES (25) a second; game
        # turns come by the clock (flight.TURN_MS), not by the frame
        display.setFPS(flight.PICTURES)
        ui.wait_release()
        try:
            result = 0
            while result == 0:
                result = fl.frame()
                display.update()
                if result == 0 and buttonMENU.justPressed():
                    result = fl.pause()
                    ui.wait_release()
            w = fl.w
            pr, tr = fl.rates()
            print('WC rate pictures/s %d.%d turns/s %d.%d slow %d worst %dms'
                  ' sound %d music %d' % (
                      pr // 10, pr % 10, tr // 10, tr % 10, fl.slow,
                      fl.worst, 1 if fl.sfx else 0,
                      1 if fl.music_on else 0))
            if arcade is not None and result != W.R_LANDED:
                try:
                    fl.game_over()
                except (MemoryError, OSError):
                    pass
        finally:
            # A frame error must not leave the PC mixer thread or the
            # effects module alive while the exception unwinds.
            fl.close()
            display.setFPS(20)
        if arcade is None and result == W.R_DEAD:
            for i in range(24):
                G.fill_rows(display.buffer, 0, 128,
                            0xFFFF if i < 4 else (0xF800 if i < 10 else 0))
                display.update()
        elif arcade is None and result == W.R_LANDED:
            for i in range(10):
                G.dim_rows(display.buffer, 0, 128)
                display.update()
        save_opts(self.opts)
        del fl
        CACHE.reset()               # the flight's cached frames go too
        collect()                   # cockpit buffer and sets with it
        # flight, ai and sky leave with the flight. The room their
        # code landed into pays for the scenes after it - the fly-off
        # re-imports them through launchseq's _approach, the ejection
        # through ejectseq - and for the debriefing's face (docs/12
        # 12.2). world stays: its objects are the score and the fly-
        # off's carrier, and its constants are read off the name the
        # caller rebinds. The local name goes first: a module held by
        # a live frame's name does not come back on a pop (docs/12
        # 12.4).
        del flight
        sys.modules.pop('flight', None)
        sys.modules.pop('ai', None)
        sys.modules.pop('sky', None)
        sys.modules.pop('wckeys', None)
        collect()
        mem('landed')
        return w, result

    def summary(self, out, mis):
        st = self.st
        lines = [b'Kills: ' + str(out.kills).encode() +
                 b'   Wingman: ' + str(out.wing_kills).encode(), b'']
        for o in out.objectives:
            lines.append((b'+ ' if o[3] & 2 else b'- ') + o[2])
        if out.wingman_lost:
            lines.append(b'')
            lines.append(b'Your wingman did not return.')
        ui.page(b'MISSION REPORT', lines)
        if 0 <= out.medal < 5:
            # AwardCampaignMedal's three ceremony arrangements
            # (screens.c): medals 0/1, 2/4, then 3 respectively.
            self._play_music((39, 39, 40, 38, 40)[out.medal])
            ui.page(b'DECORATION', [
                b'For your conduct on this mission you are awarded the',
                b'', self.ai.medals[out.medal] + b'.'], ui.YELLOW)
        if out.promoted:
            ui.page(b'PROMOTION', [
                b'You are promoted to',
                b'', self.ai.ranks[min(4, st.rank + 1)]], ui.YELLOW)
        if out.ship_changed and not out.finished:
            ui.page(b'TRANSFER', [
                b'You are reassigned. Your new fighter is the',
                b'', SHIP_NAMES[st.ship if 0 <= st.ship < 4 else 0] + b'.'])

    def meanwhile(self, sc, variant, out=None, series=None):
        """The scripted cutscene between series (docs/06 6.1). The
        interpreter and the mid<NN>.wc block are held only while it
        runs, like a conversation."""
        # Start the scene's music even when its art is absent: the
        # fallback must not silently disable audio for the transition.
        self._play_music(34 if variant else 33)
        if not D.exists('mid%02d.wc' % sc):
            return
        import scene
        scene.show(sc, variant, self.st, self.ai, out, series)
        del scene
        sys.modules.pop('scene', None)
        collect()

    def funeral(self, kind, out=None):
        """funeral_sequence (docs/06 6.2): the honour guard at the
        casket. kind 1 when the player died (gameflow.c:407), kind 0
        when a wingman did not come back (:469), with the mission he
        died in as `out`. The scene module is
        held only while it runs, like a conversation or a meanwhile."""
        self._play_music(32, branch=1)

        def music_finished():
            audio = self.audio
            return None if audio is None else audio.music_finished()

        def leave_music():
            audio = self.audio
            if audio is not None:
                audio.set_leaving()

        import funeralseq
        mem('funeral')
        try:
            funeralseq.funeral(kind, self.ai, self.st, out,
                               music_finished=music_finished,
                               leave_music=leave_music)
        finally:
            # cutscene.c:1402 stops the funeral song after the scene.
            # Close the dynamic callbacks' player before unloading the
            # scene and its audio modules together.
            self._stop_music()
            del funeralseq
            sys.modules.pop('funeralseq', None)
            collect()

    def ending(self, out):
        st = self.st
        self._play_music(33 if out.sequence == 0x40 else
                         34 if out.sequence == 0x41 else 23)
        if out.sequence == 0x40:
            ui.page(b'VICTORY', [
                b'The Kilrathi are driven out of the Vega sector.', b'',
                b'The Terran Confederation owes that to the pilots of '
                b'the Tiger\'s Claw - and to you.'], ui.YELLOW)
        elif out.sequence == 0x41:
            ui.page(b'RETREAT', [
                b'The Tiger\'s Claw withdraws from the Vega sector. '
                b'The campaign is lost.'], ui.AMBER)
        else:
            ui.page(b'THE END', [b'The campaign is over.'])
        st.save()


def main():
    if not (D.exists('pal.wc') and D.exists('types.wc') and
            D.exists('ai.wc') and D.exists('mod0.wc')):
        no_data()
        return
    if assets_stale():
        ui_notice((b'GAME DATA IS OLD', b'', b'Large ships will be',
                   b'invisible. Run', b' tool/', b' wc1_convert.py',
                   b'again and deploy', b'the assets folder.', b'',
                   b'A: go on'))
    game = Game()
    game.intro()               # the Origin FX opening, once per
                               # program start, before the title
    game.title()               # the opening cinematic; the static
                               # picture stands in when its art is gone
    while True:                # the one menu, shown at every start
        if not game.main_menu():
            break
        game.carrier()
    game._stop_music()
    display.fill(0)
    display.update()
    reset()


main()
