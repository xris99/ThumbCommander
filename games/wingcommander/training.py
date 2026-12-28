from struct import unpack_from
from thumby_engine.platform import (display, buttonA, buttonB, buttonU,
                                    buttonD, buttonL, buttonR, buttonMENU)
from gc import collect
import sys
import json
import wcdata as D
import wcgfx as G
import ui

ENEMIES = (b'Salthi', b'Dralthi', b'Krant', b'Gratha')
BUILT_IN = (b'BISHOP', b'GOBLIN', b'JEFFTEP', b'MANGLER', b'THE MAN',
            b'MONGO')
SAVE_FILE = 'wc_save.json'
SCORE_KEY = 'simulator_high_scores'
PLAYER_NAME = 'MAVERIK'


class Arcade:
    def __init__(self, mission=0):
        self.score = 0
        self.start_mission(mission)

    def start_mission(self, mission):
        self.mission = mission
        self.wave = 0
        self.time = 2400
        self.bonus = 0
        self.countdown = 0
        self.music_request = -1
        self.music_one_shot = False
        self.game_over_music = False
        self.wave_line = b''
        self.mission_line = b''
        self.bonus_line = b''
        self._update_score()
        self._update_time()

    def _update_score(self):
        self.score_line = b'Score ' + str(self.score).encode() + b'0'

    def _update_time(self):
        self.time_line = b'Time ' + str(self.time).encode()

    def begin_wave(self, current_wave):
        self.countdown = 5 if current_wave != -1 else 10
        self.bonus = 2 * (self.time * (self.mission + 1) +
                          (self.mission + (self.wave * 5 + 5) * 2) * 50)
        self.time = (self.wave + 6) * 400
        self.wave_line = b'Wave ' + str(self.wave + 1).encode() + b' complete'
        self.mission_line = b'Mission ' + str(self.mission + 1).encode() + \
            b' complete'
        self.bonus_line = b'Bonus ' + str(self.bonus).encode() + b'0'
        self._update_time()
        self.music_request = 21
        self.music_one_shot = False

    def add_kill(self, amount):
        self.score += amount * 10
        self._update_score()

    def turn(self):
        if self.countdown:
            self.countdown -= 1
            if self.countdown == 0:
                self.score += self.bonus
                self._update_score()
                return 1
            return 0
        self.score += 1
        self.time -= 6
        expired = self.time <= 0
        if expired:
            self.time = 0
        self._update_score()
        self._update_time()
        if expired:
            return 4
        return 0


class HighScores:
    def __init__(self, ai, state, filename=SAVE_FILE):
        self.ai = ai
        self.state = state
        self.filename = filename
        self.entries = [[9, 12000], [10, 11000], [11, 10000],
                        [12, 9000], [13, 8000], [8, 0]]
        self.load()

    def _sort(self):
        for outer in range(len(self.entries)):
            for inner in range(outer + 1, len(self.entries)):
                if self.entries[inner][1] > self.entries[outer][1]:
                    self.entries[outer], self.entries[inner] = \
                        self.entries[inner], self.entries[outer]

    def player_score(self):
        for pilot, score in self.entries:
            if pilot == 8:
                return score
        return 0

    def load(self):
        if not self.filename:
            return False
        try:
            with open(self.filename, 'r') as f:
                data = json.load(f)
            if type(data) is not dict:
                return False
            score_data = data.get(SCORE_KEY)
            if type(score_data) is not dict:
                return False
            entries = score_data['entries']
            if len(entries) != 6:
                return False
            loaded = []
            found_player = False
            for entry in entries:
                if len(entry) != 2:
                    return False
                pilot, score = entry
                if type(pilot) is not int or type(score) is not int:
                    return False
                if pilot < 0 or pilot > 14 or score < 0:
                    return False
                loaded.append([pilot, score])
                if pilot == 8:
                    found_player = True
            if not found_player:
                return False
            self.entries = loaded
            self._sort()
            return True
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            return False

    def save(self):
        if not self.filename:
            return False
        try:
            try:
                with open(self.filename, 'r') as f:
                    data = json.load(f)
            except OSError:
                data = self.state.to_dict() if self.state is not None else {}
            if type(data) is not dict:
                return False
            data[SCORE_KEY] = {'name': PLAYER_NAME, 'entries': self.entries}
            with open(self.filename, 'w') as f:
                json.dump(data, f)
            return True
        except (OSError, ValueError, TypeError, AttributeError):
            return False

    def name(self, pilot):
        if pilot == 8:
            return PLAYER_NAME.encode()
        if pilot > 8:
            return BUILT_IN[pilot - 9]
        if 0 <= pilot < len(self.ai.pilots):
            return self.ai.pilots[pilot][1]
        return b'PILOT'

    def insert(self, pilot, score):
        found = -1
        for i in range(len(self.entries)):
            if self.entries[i][0] == pilot:
                found = i
                break
        if found < 0:
            if score <= self.entries[-1][1]:
                return -1
            found = len(self.entries) - 1
            self.entries[found] = [pilot, score]
        elif score <= self.entries[found][1]:
            return found
        else:
            self.entries[found][1] = score
        self._sort()
        for i in range(len(self.entries)):
            if self.entries[i][0] == pilot:
                return i
        return -1

    def lines(self):
        lines = []
        for i in range(len(self.entries)):
            pilot, score = self.entries[i]
            lines.append(str(i + 1).encode() + b'. ' +
                         self.name(pilot)[:12] + b' ' +
                         str(score * 10).encode())
        return lines

    def show(self):
        return ui.page(b'HIGH SCORES', self.lines())


def fallback_select():
    return ui.menu(b'SELECT ENEMY', list(ENEMIES),
                   pic='trainbg_128_96.COL.bin')


def select_enemy():
    if not D.exists('opponents.wcs'):
        return fallback_select()
    try:
        sprites = D.SpriteSet('opponents.wcs')
        scratch = bytearray(sprites.largest)
    except (OSError, MemoryError):
        return fallback_select()
    ui.wait_release()
    selected = 0
    while True:
        display.fill(0)
        ui.backdrop('trainbg_128_96.COL.bin', 16)
        G.dim_rows(display.buffer, 16, 112)
        ui.frame_title(b'SELECT ENEMY')
        for i in range(4):
            x = 32 + (i & 1) * 64
            y = 38 + (i >> 1) * 44
            if i == selected:
                display.drawRectangle(x - 27, y - 22, 54, 42, ui.DGREY)
            for frame in (i * 3, i * 3 + 2):
                if not sprites.has(frame):
                    continue
                off, w, h, hx, hy = unpack_from('<IBBbb', sprites.table,
                                                frame * 8)
                sprites.read(off, scratch)
                G.blit_indexed(display.buffer, ui.pal, scratch,
                               x - hx, y - hy, w, h, 16, 112)
            name = ENEMIES[i]
            ui.small.draw(display.buffer, name,
                          x - ui.small.width(name) // 2, y + 24,
                          ui.YELLOW if i == selected else ui.WHITE)
        display.update()
        if buttonU.justPressed() or buttonD.justPressed():
            selected = (selected + 2) & 3
        elif buttonL.justPressed() or buttonR.justPressed():
            selected ^= 1
        elif buttonA.justPressed():
            return selected
        elif buttonB.justPressed() or buttonMENU.justPressed():
            return -1


def run(game):
    scores = HighScores(game.ai, game.st)
    game._play_music(30)
    scores.show()
    selected = select_enemy()
    if selected < 0:
        return
    arcade = Arcade(selected)
    while arcade.mission < 4:
        arcade.start_mission(arcade.mission)
        mission = D.Mission(0, 0, arcade.mission)
        if not mission.valid:
            game._play_music(22, loop=False)
            ui.page(b'GAME OVER', [b'Training mission data is missing.'])
            break
        ui.page(b'GET READY', [b'Enemy: ' + ENEMIES[arcade.mission],
                              b'Destroy every wave before time runs out.'])
        world, result = game.fly(mission, arcade)
        del world
        if result != 1:
            if not arcade.game_over_music:
                game._play_music(22, loop=False)
            ui.page(b'GAME OVER', [b'Score: ' +
                                   str(arcade.score * 10).encode()])
            break
        arcade.mission += 1
        if arcade.mission < 4:
            arcade.wave = 0
        else:
            ui.page(b'VICTORY', [b'Score: ' +
                                 str(arcade.score * 10).encode()])
    previous = scores.player_score()
    scores.insert(8, arcade.score)
    if arcade.score > previous:
        scores.save()
    game._play_music(30)
    scores.show()
    sys.modules.pop('world', None)
    sys.modules.pop('wcmath', None)
    collect()
