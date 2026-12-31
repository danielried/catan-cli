"""The eval bar: everyone's chance to win right now, like the bar beside a chess board.

    meter = Meter()
    meter.set(game, seat=0)             # a first answer at once
    meter.refine(seconds=2)             # then futures played out, which make it steadier
    print(meter.chances, meter.futures)

With a seat, the bar only knows what that player may know, so it never gives away a rival's hidden
cards. Without one (watching bots) it sees everything.
"""
from __future__ import annotations

import random
import time

from .bots import Champion
from .predict import chances
from .search import play_on

DEALS = 24                      # ways to deal the hidden cards, for the first answer
SURE = 30                       # futures needed before they replace the first answer


def average(rows):
    return [sum(x) / len(rows) for x in zip(*rows)]


def quick(game, seat=None, rng=None, deals=DEALS):
    """Chances from the predictor alone, averaged over what ``seat`` can't see."""
    if game.over or seat is None:
        return chances(game)
    rng = rng or random.Random(len(game.history))
    return average([chances(game.sample(seat, rng)) for _ in range(deals)])


class Meter:
    def __init__(self, seed=0, rounds=2):
        self.rng, self.rounds = random.Random(seed), rounds
        self.policy = Champion(1)
        self.game = self.seat = None
        self.first = self.chances = []
        self.futures, self.sums = 0, []

    def set(self, game, seat=None):
        self.game, self.seat = game, seat
        self.first = self.chances = quick(game, seat)
        self.futures, self.sums = 0, [0.0] * game.n
        return self.chances

    def refine(self, seconds=2.0, report=None, stop=lambda: False, futures=None):
        """Play the round out again and again and average how it ends."""
        if self.game.over:
            return self.chances
        begun = told = time.monotonic()
        while not stop() and (time.monotonic() - begun < seconds if futures is None else self.futures < futures):
            if self.seat is None:       # the hands are open here, but the deck and the dice are not
                sim = self.game.clone(random.Random(self.rng.getrandbits(64)))
                self.rng.shuffle(sim.deck)
            else:
                sim = self.game.sample(self.seat, self.rng)
            for i, x in enumerate(play_on(sim, self.policy, self.rounds * sim.n)):
                self.sums[i] += x
            self.futures += 1
            weight = min(1.0, self.futures / SURE)      # slide from the first answer to the futures
            self.chances = [weight * s / self.futures + (1 - weight) * f for s, f in zip(self.sums, self.first)]
            if report and time.monotonic() - told > 0.4:
                told = time.monotonic()
                report()
        return self.chances


def shares(values, size):
    """Split ``size`` cells by the chances, so that they add up and every leftover goes where it is most due."""
    exact = [v * size for v in values]
    out = [int(x) for x in exact]
    for i in sorted(range(len(values)), key=lambda i: out[i] - exact[i])[:size - sum(out)]:
        out[i] += 1
    return out


def percents(values):
    return shares(values, 100)


def line(values, names, width=40):
    """The bar as one line of plain text."""
    marks = "#=+-"
    bar = "".join(marks[i] * k for i, k in enumerate(shares(values, width)))
    return f"[{bar}] " + "  ".join(f"{marks[i]} {names[i]} {p}%" for i, p in enumerate(percents(values)))
