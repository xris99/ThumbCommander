# wckeys.py - which button does what in flight: the key map, and the
# reads flight.py makes through it.
#
# The mapping is two plain lists, filled from keymap.json at every
# import. options.py edits them and writes the file. The two are apart
# because a flight needs the map but not the settings screen, whose 3 KB
# it has better use for (docs/12 12.1).
#
# One gesture moved from the old flight.py: the afterburner used to be
# LB and RB together. LB and RB are remappable now, so the pair they
# formed could not stay a gesture - afterburner is the shift key plus
# the ABURN button, B + LB by default. Both bumpers together on their
# default keys now brake and throttle at once and net out to nothing.

import json
from thumby_engine.platform import (buttonA, buttonB, buttonU, buttonD,
                                    buttonL, buttonR, buttonLB, buttonRB,
                                    buttonMENU)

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

JSON_KEYS = ('FIRE', 'SHIFT', 'MOVE_UP', 'MOVE_DOWN', 'MOVE_LEFT',
             'MOVE_RIGHT', 'ROLL_LEFT', 'ROLL_RIGHT', 'TGT_NEXT',
             'AUTOPILOT', 'BRAKE', 'THROTTLE', 'ABURNER', 'EJECT')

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
