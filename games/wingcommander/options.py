# options.py - the settings: a page of topics and one page for each. The
# key map edited here is wckeys.py.
#
# A module apart on purpose (docs/12 12.2): MainGame imports it only
# for the visit to the menu and pops it with flight when the menu
# closes, so the texts, the screen and its loop pay no rent through the
# title or a flight.
#
# Up and Down choose a line. Left and Right change its value, A does the
# same or opens the page or the question behind it. B goes back a page,
# MENU leaves. Every change counts at once and is saved on the way out.
# The two lines at the bottom explain the line that is chosen.
#
# To give an action another button one presses that button, and with it
# the shift button (B unless changed) if the action is to need both. Only
# the target, autopilot, speed, afterburner and eject lines can have the
# shift button or not: a yaw and a roll on one unshifted button would be
# a mess, so moving never needs it and rolling always does. Two actions on
# the same buttons are allowed, but shown in red. MENU always is the
# flight computer and cannot be given away.

import json
from thumby_engine.platform import (display, buttonA, buttonB, buttonU,
                                    buttonD, buttonL, buttonR, buttonMENU,
                                    rumble, audio_set_volume)
import ui
import wcdata as D
from wckeys import (FIRE, SHIFT, M_UP, M_DOWN, M_LEFT, M_RIGHT, ROLL_L,
                    ROLL_R, TGT, AUTO, BRAKE, THROTTLE, ABURN, EJECT,
                    DEFAULT_KEYS, DEFAULT_SHIFT, JSON_KEYS, BUTTONS,
                    KEYMAP, SHIFT_REQ, KEYMAP_FILE)

VOL_LEVELS = (0, 25, 50, 75, 100, 125, 150)
DEFAULTS = {'cockpit': 1, 'invert': 0, 'sound': 1, 'music': 1, 'rumble': 1,
            'speed': 0, 'volume': 75}
BUTTON_NAMES = {'A': b'A', 'B': b'B', 'U': b'Up', 'D': b'Down', 'L': b'Left',
                'R': b'Right', 'LB': b'LB', 'RB': b'RB', 'MENU': b'MENU'}

# The pages: a title and lines of (what to do, with what, label, help).
# The help has two lines of 18 letters, divided by '|'.
PAGE = 0                        # open that page
VALUE = 1                       # an entry of the option dict
KEY = 2                         # an action of wckeys
RESET = 3                       # 0 everything, 1 the buttons
PAGES = (
    (b'Options', (
        (PAGE, 1, b'Flight', b'Cockpit, speed,|vibration'),
        (PAGE, 2, b'Sound', b'Music, effects,|volume'),
        (PAGE, 3, b'Controls', b'The buttons in|flight'),
        (RESET, 0, b'Reset all', b'Everything as it|was at first'))),
    (b'Flight', (
        (VALUE, 'cockpit', b'Cockpit', b'Off: the view|fills the screen'),
        (VALUE, 'speed', b'Speed', b'How fast the game|runs'),
        (VALUE, 'rumble', b'Vibration', b'Shakes when you|are hit'))),
    (b'Sound', (
        (VALUE, 'sound', b'Sound', b'All music and all|effects'),
        (VALUE, 'music', b'Flight music', b'Off: only effects|while flying'),
        (VALUE, 'volume', b'Volume', b'More than 100% may|sound rough'))),
    (b'Controls', (
        (VALUE, 'invert', b'Stick', b'Normal: Up pushes|the nose down'),
        (PAGE, 4, b'Steering', b'Buttons to turn|and to roll'),
        (PAGE, 5, b'Actions', b'Weapons, speed,|autopilot, eject'),
        (RESET, 1, b'Reset', b'All buttons as|they were at first'))),
    (b'Steering', (
        (KEY, M_UP, b'Up', b'Stick forward|'),
        (KEY, M_DOWN, b'Down', b'Stick back|'),
        (KEY, M_LEFT, b'Left', b'Turn left|'),
        (KEY, M_RIGHT, b'Right', b'Turn right|'),
        (KEY, ROLL_L, b'Roll left', b'Always with the|shift button'),
        (KEY, ROLL_R, b'Roll right', b'Always with the|shift button'))),
    (b'Actions', (
        (KEY, FIRE, b'Guns', b'Fire the guns|'),
        (KEY, SHIFT, b'Missile', b'Tap: launch. Hold:|shift button'),
        (KEY, TGT, b'Target', b'Next target|'),
        (KEY, AUTO, b'Autopilot', b'To the next nav|point'),
        (KEY, THROTTLE, b'Faster', b'Set a higher speed|'),
        (KEY, BRAKE, b'Slower', b'Set a lower speed|'),
        (KEY, ABURN, b'Afterburner', b'Full speed, burns|fuel'),
        (KEY, EJECT, b'Eject', b'Leave the ship,|at once!'))),
)

ROWS = 5                        # lines on the screen
TOP = 19                        # the first one's row
STEP = 16
SELECTED = 0x0A91
LABEL = 0xDEFB
NAVY = 0x000B
RED = 0xFAAA


def shifted(i):
    """Whether action i needs the shift button."""
    if i == ROLL_L or i == ROLL_R:
        return 1
    return SHIFT_REQ[i] if i >= TGT else 0


def clash(i):
    """Another action on the same buttons, or -1."""
    for j in range(len(KEYMAP)):
        if j != i and KEYMAP[j] == KEYMAP[i] and shifted(j) == shifted(i):
            return j
    return -1


def label(i):
    for title, lines in PAGES[4:]:
        for kind, what, name, text in lines:
            if what == i:
                return name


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


def plain(text, x, y, colour):
    """The engine's font, set a little closer: 18 letters a line."""
    for ch in text:
        display.drawText(chr(ch), x, y, colour)
        x += 7


def arrow(x, y, d, colour):
    """A triangle, 4 wide, pointing right (1) or left (-1)."""
    for k in range(4):
        display.drawLine(x + k * d, y + k, x + k * d, y + 6 - k, colour)


class SettingsScreen:
    """run() returns when the player leaves, after saving keymap.json.
    The option dict is saved by the caller, which holds it."""

    def __init__(self, opts, turn_ms, speed_names, audio=None):
        self.o = opts
        self.names = speed_names
        self.audio = audio
        self.font = D.Font(0)           # the original's big letters
        self.page = 0
        self.sel = 0
        self.path = []                  # pages to go back to
        self.sure = False               # RESET was pressed once
        for k in DEFAULTS:
            if k not in opts:
                opts[k] = DEFAULTS[k]
        self.set_volume()

    # --- the values ------------------------------------------------------
    def set_volume(self):
        if self.audio is not None:
            self.audio.set_audio_volume(self.o['volume'])
        else:
            audio_set_volume(self.o['volume'])

    def value(self, line):
        """(text, colour) at the right end of a line."""
        kind, what = line[:2]
        if kind == VALUE:
            v = self.o[what]
            if what == 'speed':
                return self.names[v % len(self.names)], ui.YELLOW
            if what == 'volume':
                return ('%d%%' % v).encode(), ui.YELLOW
            if what == 'invert':
                return b'inverted' if v else b'normal', ui.YELLOW
            return (b'ON', ui.GREEN) if v else (b'OFF', 0xAD55)
        if kind == KEY:
            text = BUTTON_NAMES[KEYMAP[what]]
            if shifted(what):
                text = BUTTON_NAMES[KEYMAP[SHIFT]] + b'+' + text
            return text, RED if clash(what) >= 0 else ui.YELLOW
        if kind == RESET and self.sure:
            return b'sure?', RED
        return b'', 0

    def change(self, what, d, wrap):
        o = self.o
        if what == 'volume' or what == 'speed':
            levels = VOL_LEVELS if what == 'volume' else \
                range(len(self.names))
            i = 0
            for k in range(len(levels)):
                if levels[k] == o[what]:
                    i = k
            i += d
            if wrap:
                i %= len(levels)
            o[what] = levels[max(0, min(len(levels) - 1, i))]
            if what == 'volume':
                self.set_volume()
            return
        o[what] = 0 if o[what] else 1
        if what == 'sound' and self.audio is not None:
            self.audio.set_audio_sound(o[what])
        elif what == 'rumble' and o[what] and rumble:
            rumble(100)

    def reset(self, buttons_only):
        KEYMAP[:] = list(DEFAULT_KEYS)
        SHIFT_REQ[:] = list(DEFAULT_SHIFT)
        if not buttons_only:
            self.o.update(DEFAULTS)
            self.set_volume()
            if self.audio is not None:
                self.audio.set_audio_sound(self.o['sound'])

    # --- the screen ------------------------------------------------------
    def draw(self):
        fb = display.buffer
        font = self.font
        title, lines = PAGES[self.page]
        n = len(lines)
        display.fill(0)
        display.drawFilledRectangle(0, 0, 128, 15, NAVY)
        font.centre(fb, title, 2, ui.AMBER)
        top = max(0, min(self.sel - 2, n - ROWS))
        y = TOP
        for i in range(top, min(n, top + ROWS)):
            line = lines[i]
            chosen = i == self.sel
            if chosen:
                display.drawFilledRectangle(0, y - 2, 128, STEP - 1,
                                            SELECTED)
            font.draw(fb, line[2], 3, y, ui.WHITE if chosen else LABEL)
            text, colour = self.value(line)
            x = (117 if line[0] == VALUE else 123) - font.width(text)
            if text:
                font.draw(fb, text, x, y, colour)
            if line[0] == PAGE:
                arrow(116, y + 2, 1, ui.WHITE if chosen else ui.GREY)
            elif chosen and line[0] == VALUE:
                arrow(x - 4, y + 2, -1, ui.WHITE)
                arrow(120, y + 2, 1, ui.WHITE)
            y += STEP
        if n > ROWS:                    # more lines above or below
            h = ROWS * STEP
            display.drawFilledRectangle(126, TOP - 2, 2, h, ui.DGREY)
            display.drawFilledRectangle(126, TOP - 2 + h * top // n, 2,
                                        h * ROWS // n, ui.WHITE)
        line = lines[self.sel]
        text = line[3].split(b'|')
        keys = b'A: change  B: back'
        if line[0] == KEY:
            other = clash(line[1])
            if other >= 0:
                text = (b'Same buttons as', label(other))
        elif line[0] == PAGE:
            keys = b'A: open    B: back'
        elif line[0] == RESET:
            keys = b'A: reset   B: back'
            if self.sure:
                text = (b'Really? Press A', b'once more')
        display.drawLine(0, 99, 127, 99, ui.DGREY)
        plain(text[0], 1, 102, ui.WHITE)
        plain(text[1], 1, 111, ui.WHITE)
        plain(keys, 1, 120, ui.GREY)

    def ask_button(self, i):
        """Wait for the button that action i is to have from now on."""
        fb = display.buffer
        both = i >= TGT or i == ROLL_L or i == ROLL_R
        shift = KEYMAP[SHIFT]
        name = BUTTON_NAMES[shift]
        display.drawFilledRectangle(4, 22, 120, 84, 0)
        display.drawRectangle(4, 22, 120, 84, ui.AMBER)
        self.font.centre(fb, label(i), 28, ui.AMBER)
        plain(b'Press the new', 18, 48, ui.WHITE)
        plain(b'button', 43, 58, ui.WHITE)
        if both:
            text = (b'or hold ' + name + b' and', b'press another') \
                if i >= TGT else (name + b' is always', b'held with it')
            y = 72
            for ln in text:
                plain(ln, (128 - 7 * len(ln)) // 2, y, 0xAD55)
                y += 10
        plain(b'MENU: cancel', 22, 95, ui.GREY)
        ui.wait_release()
        while True:
            display.update()
            got = None
            for k, button in BUTTONS.items():
                if button.justPressed() and got is None:
                    got = k
            if got == 'MENU':
                break
            if got is None or both and got == shift:
                continue                # waiting, or shift is held now
            KEYMAP[i] = got
            if i >= TGT:
                SHIFT_REQ[i] = 1 if BUTTONS[shift].pressed() else 0
            break
        ui.wait_release()

    # --- the loop --------------------------------------------------------
    def pick(self, d=1, wrap=True):
        """A on the chosen line, or Right (d = 1) and Left (d = -1)."""
        kind, what = PAGES[self.page][1][self.sel][:2]
        if kind == VALUE:
            self.change(what, d, wrap)
        elif not wrap and (d < 0 or kind != PAGE):
            return                      # Left and Right only change values
        elif kind == PAGE:
            self.path.append((self.page, self.sel))
            self.page = what
            self.sel = 0
        elif kind == KEY:
            self.ask_button(what)
        elif self.sure:
            self.reset(what)
            self.sure = False
        else:
            self.sure = True

    def run(self):
        ui.wait_release()
        dirty = True
        while True:
            if dirty:
                dirty = False
                self.draw()
            display.update()
            up = buttonU.justPressed()
            down = buttonD.justPressed()
            left = buttonL.justPressed()
            right = buttonR.justPressed()
            a = buttonA.justPressed()
            b = buttonB.justPressed()
            menu = buttonMENU.justPressed()
            if up or down:
                self.sel = (self.sel + (1 if down else -1)) % \
                    len(PAGES[self.page][1])
                self.sure = False
                dirty = True
            elif a or left or right:
                self.pick(-1 if left else 1, a)
                dirty = True
            elif b and self.path:
                self.page, self.sel = self.path.pop()
                self.sure = False
                dirty = True
            elif b or menu:
                save_keymaps()
                return
