# options.py - the settings screen, the key map it edits, and the
# reads flight.py takes from it.
#
# A module apart on purpose (docs/12 12.2): MainGame imports it only
# for the visit to the menu and pops it with flight when the menu
# closes, so the item strings, the screen and its loop pay no rent
# through the title or a flight. The mapping itself is two plain
# lists, rebuilt from keymap.json at every import; flight.py reads it
# through the helpers at the end of this file.
#
# The screen mirrors ThumbCommander's color_enhancements.py: every
# flight action is a line - its button, plus whether the shift key
# must be held for it (the value then reads SHIFT+). U and D walk the
# list, A edits a line (a key line goes to the press-a-new-key screen,
# the rest toggle or step), L toggles the shift requirement of the
# gesture lines, B saves and closes. Vibration buzzes once when it is
# turned on, as there; volume steps through 0, 25, 50, 75, 100, 125,
# 150 percent and takes effect at once; Reset puts keys, shift flags,
# game settings, vibration and volume 75 back.
#
# Never remapped: MENU, and the d-pad of the menus. Whatever the
# mapping, the menus and the flight computer still work, and the
# flight computer's EJECT keeps its confirm.
#
# One gesture moved from the old flight.py: the afterburner used to be
# LB and RB together. LB and RB are remappable now, so the pair they
# formed could not stay a gesture - afterburner is the shift key plus
# the ABURN button, B + LB by default. Both bumpers together on their
# default keys now brake and throttle at once and net out to nothing.

import json
from array import array
from time import sleep_ms
from thumby_engine.platform import (display, buttonA, buttonB, buttonU,
                                    buttonD, buttonL, buttonR, buttonLB,
                                    buttonRB, buttonMENU, rumble,
                                    audio_set_volume)
import ui

# --- the mapping -----------------------------------------------------------
# Action lines, in the order the settings list shows them. The
# defaults reproduce the old flight.py gestures exactly: pitch and yaw
# ride the d-pad, roll needs the shift key, so do the target tap, the
# autopilot tap, the afterburner and the eject; the bumpers brake and
# throttle on their own.
FIRE = 0
SHIFT = 1
M_UP = 2
M_DOWN = 3
M_LEFT = 4
M_RIGHT = 5
ROLL_L = 6
ROLL_R = 7
TGT = 8
AUTO = 9
BRAKE = 10
THROTTLE = 11
ABURN = 12
EJECT = 13
NKEYS = 14

DEFAULT_KEYS = ('A', 'B', 'U', 'D', 'L', 'R', 'L', 'R', 'U', 'D',
                'LB', 'RB', 'LB', 'RB')
DEFAULT_SHIFT = (0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 0, 0, 1, 1)

NAMES = (b'FIRE', b'SHIFT', b'MOVE UP', b'MOVE DOWN', b'MOVE LEFT',
         b'MOVE RIGHT', b'ROLL LEFT', b'ROLL RIGHT', b'TGT NEXT',
         b'AUTOPILOT', b'BRAKE', b'THROTTLE', b'ABURNER', b'EJECT')
JSON_KEYS = ('FIRE', 'SHIFT', 'MOVE_UP', 'MOVE_DOWN', 'MOVE_LEFT',
             'MOVE_RIGHT', 'ROLL_LEFT', 'ROLL_RIGHT', 'TGT_NEXT',
             'AUTOPILOT', 'BRAKE', 'THROTTLE', 'ABURNER', 'EJECT')

# The lines L toggles the shift of: the tap and bumper gestures, not
# the movement keys (a yaw and a roll on one unshifted key would be a
# mess) and not the roll (roll stays a shifted gesture).
GATE_LO = TGT
GATE_HI = EJECT

BUTTONS = {'A': buttonA, 'B': buttonB, 'U': buttonU, 'D': buttonD,
           'L': buttonL, 'R': buttonR, 'LB': buttonLB, 'RB': buttonRB,
           'MENU': buttonMENU}

KEYMAP = list(DEFAULT_KEYS)
SHIFT_REQ = list(DEFAULT_SHIFT)

KEYMAP_FILE = 'keymap.json'


def load_keymaps():
    global KEYMAP, SHIFT_REQ
    try:
        with open(KEYMAP_FILE) as f:
            d = json.loads(f.read())
    except (OSError, ValueError):
        return
    for i, k in enumerate(JSON_KEYS):
        v = d.get(k)
        if v in BUTTONS:
            KEYMAP[i] = v
    req = d.get('SHIFT_REQ')
    if isinstance(req, list) and len(req) == NKEYS:
        SHIFT_REQ[:] = [1 if v else 0 for v in req]


load_keymaps()          # the saved mapping, if there is one


def save_keymaps():
    d = {}
    for i, k in enumerate(JSON_KEYS):
        d[k] = KEYMAP[i]
    d['SHIFT_REQ'] = SHIFT_REQ
    try:
        with open(KEYMAP_FILE, 'w') as f:
            f.write(json.dumps(d))
    except OSError:
        pass


def reset_defaults():
    KEYMAP[:] = list(DEFAULT_KEYS)
    SHIFT_REQ[:] = list(DEFAULT_SHIFT)


# --- the reads flight.py makes ---------------------------------------------
def key(i):
    return BUTTONS[KEYMAP[i]]


def shift_down():
    return BUTTONS[KEYMAP[SHIFT]].pressed()


def wanted(i):
    """Action i's button held, its shift requirement met."""
    required = SHIFT_REQ[i]
    action = key(i).pressed()
    shift = shift_down() if required else False
    return action and (not required or shift)


# --- the screen -------------------------------------------------------------
VOL_LEVELS = (0, 25, 50, 75, 100, 125, 150)
ROWS = 12               # lines visible at once
STEP = 9                # their pitch, in rows (8-pixel font plus 1)
TOP = 14                # the first line's row, under the title bar
TRACK = 107             # the scrollbar's run, TOP to TOP+TRACK

I_COCKPIT = NKEYS
I_STICK = NKEYS + 1
I_SPEED = NKEYS + 2
I_SOUND = NKEYS + 3
I_VIBRATION = NKEYS + 4
I_VOLUME = NKEYS + 5
I_RESET = NKEYS + 6
I_BACK = NKEYS + 7

# The settings lines' labels, in list order after the NKEYS key lines.
NAMES2 = (b'COCKPIT', b'STICK', b'SPEED', b'SOUND', b'VIBRATION',
          b'VOLUME')


class SettingsScreen:
    """The scrolling settings list, ThumbCommander's style on this
    game's fonts. run() returns when B, MENU or the BACK line closes
    it - after saving keymap.json; the option dict is saved by the
    caller, which holds it."""

    def __init__(self, opts, turn_ms, speed_names, audio=None):
        self.o = opts
        self.turn_ms = turn_ms
        self.names = speed_names
        self.audio = audio
        self.sel = 0
        self.remap = -1
        self.dirty = True
        if 'volume' not in self.o:
            self.o['volume'] = 75
        self.set_audio_volume(self.o['volume'])
        self.build()

    def set_audio_volume(self, value):
        if self.audio is not None:
            self.audio.set_audio_volume(value)
        else:
            audio_set_volume(value)

    def set_audio_sound(self, enabled):
        if self.audio is not None:
            self.audio.set_audio_sound(enabled)

    # item text ---------------------------------------------------------
    def key_value(self, i):
        v = (('SHIFT+' if SHIFT_REQ[i] else '') + KEYMAP[i])
        return v.encode()

    def value(self, i):
        o = self.o
        if i == I_COCKPIT:
            return b'ON' if o['cockpit'] else b'OFF'
        if i == I_STICK:
            return b'INVERTED' if o['invert'] else b'NORMAL'
        if i == I_SPEED:
            return self.names[o.get('speed', 0) % len(self.turn_ms)]
        if i == I_SOUND:
            return b'ON' if o['sound'] else b'OFF'
        if i == I_VIBRATION:
            return b'ON' if o['rumble'] else b'OFF'
        if i == I_VOLUME:
            return ('%d%%' % o['volume']).encode()
        return b''

    def build(self):
        its = []
        for i in range(NKEYS):
            its.append(NAMES[i] + b': ' + self.key_value(i))
        for i in range(I_COCKPIT, I_VOLUME + 1):
            its.append(NAMES2[i - I_COCKPIT] + b': ' + self.value(i))
        its.append(b'RESET DEFAULTS')
        its.append(b'BACK')
        self.items = its

    # drawing -----------------------------------------------------------
    def draw(self):
        fb = display.buffer
        display.fill(0)
        ui.frame_title(b'OPTIONS')
        n = len(self.items)
        top = max(0, min(self.sel - 2, n - ROWS))
        y = TOP
        for i in range(top, min(n, top + ROWS)):
            if i == self.sel:
                display.drawFilledRectangle(2, y - 1, 120, STEP, 0x0210)
                ui.text.draw(fb, b'>', 3, y, ui.YELLOW)
            ui.text.draw(fb, self.items[i], 8, y,
                         ui.WHITE if i == self.sel else 0xBDF7)
            y += STEP
        if n > ROWS:
            h = min(TRACK, TRACK * ROWS // n)
            pos = TOP + (TRACK - h) * self.sel // (n - 1)
            display.drawFilledRectangle(126, pos, 2, h, ui.WHITE)
        ui.small.centre(fb, b'A:EDIT  L:SHIFT  B:SAVE', 121, ui.GREY)

    def remap_screen(self):
        fb = display.buffer
        display.fill(0)
        ui.frame_title(b'CHANGE KEY')
        ui.text.centre(fb, b'PRESS NEW KEY FOR:', 18, ui.WHITE)
        ui.text.centre(fb, NAMES[self.remap], 44, ui.YELLOW)
        ui.small.centre(fb, b'A B U D L R LB RB MENU', 118, ui.GREY)
        while True:
            display.update()
            selected = None
            for name, btn in BUTTONS.items():
                pressed = btn.justPressed()
                if pressed and selected is None:
                    selected = name
            if selected is not None:
                KEYMAP[self.remap] = selected
                self.dirty = True
                sleep_ms(250)
                ui.wait_release()
                return

    # actions -----------------------------------------------------------
    def pick(self):
        s = self.sel
        if s < NKEYS:
            self.remap = s
            return
        o = self.o
        if s == I_COCKPIT:
            o['cockpit'] = 0 if o['cockpit'] else 1
        elif s == I_STICK:
            o['invert'] = 0 if o['invert'] else 1
        elif s == I_SPEED:
            o['speed'] = (o.get('speed', 0) + 1) % len(self.turn_ms)
        elif s == I_SOUND:
            o['sound'] = 0 if o['sound'] else 1
            self.set_audio_sound(o['sound'])
        elif s == I_VIBRATION:
            o['rumble'] = 0 if o['rumble'] else 1
            if o['rumble'] and rumble:
                rumble(100)
            sleep_ms(200)
        elif s == I_VOLUME:
            try:
                i = VOL_LEVELS.index(o['volume']) + 1
            except ValueError:
                i = 1
            o['volume'] = VOL_LEVELS[i % len(VOL_LEVELS)]
            self.set_audio_volume(o['volume'])
            sleep_ms(200)
        elif s == I_RESET:
            reset_defaults()
            o.update({'cockpit': 1, 'invert': 0, 'sound': 1, 'rumble': 1,
                      'speed': 0, 'volume': 75})
            self.set_audio_sound(o['sound'])
            self.set_audio_volume(o['volume'])
            sleep_ms(300)
        else:                       # BACK
            save_keymaps()
            self.closing = True

    def run(self):
        self.closing = False
        ui.wait_release()
        while True:
            if self.remap >= 0:
                self.remap_screen()
                self.remap = -1
                self.build()
                continue
            if self.dirty:
                self.dirty = False
                self.build()
                self.draw()
            display.update()
            up = buttonU.justPressed()
            down = buttonD.justPressed()
            lb = buttonLB.justPressed()
            a = buttonA.justPressed()
            b = buttonB.justPressed()
            menu = buttonMENU.justPressed()
            if up:
                self.sel = (self.sel - 1) % len(self.items)
                self.dirty = True
            elif down:
                self.sel = (self.sel + 1) % len(self.items)
                self.dirty = True
            elif lb:
                if GATE_LO <= self.sel <= GATE_HI:
                    SHIFT_REQ[self.sel] = 0 if SHIFT_REQ[self.sel] else 1
                    self.dirty = True
                    sleep_ms(200)
            elif a:
                self.pick()
                self.dirty = True
                sleep_ms(150)
            elif b or menu:
                save_keymaps()
                return
            if self.closing:
                return
