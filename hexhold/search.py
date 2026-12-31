"""Win chances: play each of your moves out many times and count.

    finder = Finder()
    finder.look(game, seconds=3)
    for line in finder.lines(): print(line.option, line.chance)

One "future" deals the cards you can't see again, makes the move, lets champions play all seats
until the round is over, and asks ``predict.chances`` who is winning then. Moves are compared on
the same hidden cards and the same dice, and most of the time goes to the moves that look best.
"""
from __future__ import annotations

import math
import random
import time

from .bots import Champion, Decision
from .engine import option_id
from .predict import chances

TOGETHER = 6                    # moves compared on the same luck
MOST_OFFERS = 6                 # trade offers worth trying; there can be sixty


def step(game, policy):
    """One decision by the policy."""
    if len(game.options) == 1:
        game.apply(0)
    else:
        game.apply(policy.choose(game.view(game.player), Decision(game)))


def play_on(game, policy, turns=None):
    """Play until everybody had a turn, then predict. Returns each player's chance."""
    end = max(1, game.turn) + (turns or game.n)
    while not game.over and game.turn < end:
        step(game, policy)
    return chances(game)


class Line:
    """One move with its chance to win."""
    __slots__ = ("option", "index", "prior", "n", "total", "squares")

    def __init__(self, option, index, prior):
        self.option, self.index, self.prior = option, index, prior
        self.n, self.total, self.squares = 0, 0.0, 0.0

    @property
    def chance(self):
        return self.total / self.n if self.n else 0.0

    @property
    def error(self):
        """Standard error of the chance."""
        if self.n < 2:
            return 0.5
        return math.sqrt(max(1e-6, self.squares / self.n - self.chance ** 2) / (self.n - 1))


class Finder:
    """Works out the chances for one position at a time. Not safe to use from two threads at once."""

    def __init__(self, seed=None):
        self.rng = random.Random(seed)
        self.policy = Champion(1)
        self.game, self.all = None, []
        self.futures = 0

    def start(self, game):
        self.game, self.futures = game, 0
        if len(game.options) > 1:
            self.policy.prepare(game.view(game.player), Decision(game))
            self.all = [Line(o, i, self.policy.score(o)) for i, o in enumerate(game.options)]
        else:
            self.all = [Line(game.options[0], 0, 0.0)]
        offers = sorted((x for x in self.all if x.option["type"] == "offer"), key=lambda x: -x.prior)
        self.tried = [x for x in self.all if x.option["type"] != "offer"] + offers[:MOST_OFFERS]

    def look(self, game=None, seconds=3.0, report=None, stop=lambda: False, futures=None):
        """Simulate for a while. ``report()`` is called now and then."""
        if game is not None:
            self.start(game)
        seat, begun = self.game.player, time.monotonic()
        told = begun
        while not stop():
            fresh = [x for x in self.tried if x.n < 2]
            if not fresh and (time.monotonic() - begun > seconds if futures is None else self.futures >= futures):
                break
            spread = 0.12
            batch = fresh or sorted(self.tried, key=lambda x: -(x.chance + spread * math.sqrt(2 * math.log(self.futures) / x.n)))[:TOGETHER]
            world, luck = self.game.sample(seat, self.rng), self.rng.getrandbits(64)
            for x in batch:
                if stop():
                    return
                sim = world.clone(random.Random(luck))
                sim.apply(x.index)
                won = play_on(sim, self.policy)[seat]
                x.n += 1
                x.total += won
                x.squares += won * won
                self.futures += 1
            if report and time.monotonic() - told > 0.7:
                told = time.monotonic()
                report()

    def lines(self):
        """Every move that has been tried, best chance first."""
        return sorted((x for x in self.all if x.n), key=lambda x: -x.chance)


__all__ = ["Finder", "Line", "play_on", "step", "option_id"]
