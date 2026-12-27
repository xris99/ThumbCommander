"""Which song a flight plays, and when (docs/08 8.7).

Port of gametrack, changetrack and new_space_music_changes of wc1-re's
src/music.c. It only picks numbers; wcmusic.MusicPlayer.queue_music lets
the playing song reach its next exit and then changes. flight.py loads
this module only for a flight with music.
"""

import world as W
import ai

NEAR = 16000                    # a Kilrathi this close makes it a fight


class Tune:
    def __init__(self, world, brain, audio):
        self.w = world
        self.brain = brain
        self.audio = audio
        self.combat = False
        self.wingman = world.wingman
        world.killed = -1
        self.turn()

    def turn(self):
        """Once a game turn, after World.update()."""
        w = self.w
        p = w.o[0]
        ask = self.audio.queue_music
        if w.killed >= 0:
            ask(self.ship_lost(w.killer, w.killed))
            w.killed = -1
        self.wingman = w.wingman
        missile = self.brain.missile_on_tail(p) >= 0
        if missile:
            ask(3)                      # update_missile_warning
        if w.tick & 15 and self.audio.music_playing:
            return
        if not self.combat:
            track = self.cruise()
            for i in range(1, W.NSHIP):
                t = w.o[i]
                if self.kilrathi(t) and t.objective == ai.O_ENGAGE:
                    self.combat = True
                    break
        else:
            if missile:
                track = 3
            elif self.tailed():
                track = 1
            elif self.tailing():
                track = 2
            else:
                track = (0, 5, 4, 4)[w.damage_level()]
            if not self.fight():
                self.combat = False
        ask(track)

    def kilrathi(self, t):
        return t.cls >= W.C_SHIP and t.side == W.SIDE_KILRATHI and \
            t.special != W.SM_DYING

    def fight(self):
        """report_kilrathi_rout(1): one near that is not running away."""
        w = self.w
        for i in range(1, W.NSHIP):
            t = w.o[i]
            if self.kilrathi(t) and t.mtype != W.MT_ROUT and \
                    w.dist(w.o[0], t) < NEAR:
                return True
        return False

    def behind(self, ob, other):
        """being_tailed: `other` is on the tail of `ob`."""
        w = self.w
        w.ship_vs_ship(ob, other)
        return w.FACE < -60 and w.TFACE > 85 and w.RANGE < 7000

    def tailed(self):
        w = self.w
        for i in range(1, W.NSHIP):
            t = w.o[i]
            if self.kilrathi(t) and t.target == 0 and \
                    self.behind(w.o[0], t):
                return True
        return False

    def tailing(self):
        w = self.w
        p = w.o[0]
        return w.active(p.target) and self.behind(w.o[p.target], p)

    def cruise(self):
        """changetrack: by the player's orders, and the way home by how
        he has carried them out."""
        w = self.w
        p = w.o[0]
        orders = p.mtype
        objectives = w.mis.objectives
        if w.dest < len(objectives) and objectives[w.dest][0] == 1:
            if orders == W.MT_PATROL:
                return 13
            lost = p.mtarget < 0 or w.mis.ship_state[p.mtarget] == 3
            if orders == W.MT_STRIKE:
                return 14 if lost else 12
            if orders in (W.MT_ESCORT, W.MT_DEFEND, W.MT_WINGMAN):
                return 12 if lost else 14
            return 12
        if orders == W.MT_ESCORT:
            return 18
        if orders == W.MT_STRIKE:
            return 17
        if orders == W.MT_DEFEND or orders == W.MT_RENDEZVOUS:
            return 16
        return 15

    def ship_lost(self, killer, victim):
        """new_space_music_changes: a few bars for a ship that has just
        been shot down. -1 for none."""
        w = self.w
        t = w.o[victim]
        if t.side == W.SIDE_KILRATHI:
            # the original asks before the ship counts as lost
            if not self.fight() and (t.mtype == W.MT_ROUT or
                                     w.dist(w.o[0], t) >= NEAR):
                return 10
            if killer != 0:
                return -1
            # three times in four; the game's own dice stay untouched
            return 6 if t.rating == -1 and w.tick & 3 else 9
        if victim == self.wingman:
            return 8
        p = w.o[0]
        if t.mship >= 0 and t.mship == p.mtarget and \
                p.mtype in (W.MT_DEFEND, W.MT_ESCORT):
            return 11
        return 7
