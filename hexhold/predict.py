"""Predict who wins from a position, without playing the rest of the game.

A small network scores each player from what is on the table and in their hand, and the scores
become chances that add up to 1. It learned from simulated games (lab/predictor.py) and runs
without numpy. It looks at every hand, so call it on ``game.sample(seat)`` to stay fair:
``evalbar.quick`` does that.
"""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

from .board import EDGES, NEIGHBOURS, STEPS
from .engine import COSTS, GOAL, KNIGHT, VICTORY

FILE = Path(__file__).with_name("predictor.json")


def expansion(game, p):
    """The best corners this player can still reach: value of the best two, less for each road needed, and how many."""
    town, road, pips = game.town, game.road, game.board.pips
    seen = {n: 0 for e in p.roads for n in EDGES[e]}
    edge, best, second, count = list(seen), 0.0, 0.0, 0
    for d in range(3):
        following = []
        for n in edge:
            if town[n] is None and all(town[m] is None for m in NEIGHBOURS[n]):
                count += 1
                v = pips[n] * (1.0, 0.7, 0.45)[d]
                if v > best:
                    best, second = v, best
                elif v > second:
                    second = v
            if d == 2 or town[n] not in (None, p.id):
                continue
            for e, to in STEPS[n]:
                if road[e] is None and to not in seen:
                    seen[to] = d + 1
                    following.append(to)
        edge = following
    return best / 10, second / 10, min(count, 6) / 6


def features(game):
    """One list of numbers per player."""
    points = [p.points for p in game.players]
    lengths = [p.length for p in game.players]
    knights = [p.knights for p in game.players]
    board, robber, n = game.board, game.robber, game.n
    setup = game.turn == 0
    shared = [max(points) / 10, min(game.turn, 160) / 80, float(n == 3), float(setup)]
    out = []
    for p in game.players:
        i = p.id
        income, blocked = [0] * 5, 0
        for nodes, k in ((p.settlements, 1), (p.cities, 2)):
            for node in nodes:
                for h, r, pips in board.yields[node]:
                    income[r] += k * pips
                    if h == robber:
                        blocked += k * pips
        rivals = points[:i] + points[i + 1:]
        hand, size = p.hand, sum(p.hand)
        can = [float(all(a >= b for a, b in zip(hand, COSTS[c]))) for c in ("road", "settlement", "city", "card")]
        mine = game.current == i
        wait = (i - game.current) % n
        others = sum(p.cards) + sum(p.fresh) - p.cards[KNIGHT] - p.cards[VICTORY] - p.fresh[KNIGHT] - p.fresh[VICTORY]
        army, road = game.army == i, game.longest == i
        most_knights = max(knights[:i] + knights[i + 1:])
        longest = max(lengths[:i] + lengths[i + 1:])
        away = GOAL - points[i]
        waiting = game.placing.count(i) if setup else 0
        placed_town = setup and game.spot is not None and mine
        out.append(shared + [
            points[i] / 10, (points[i] - max(rivals)) / 4, (points[i] - sum(rivals) / len(rivals)) / 4,
            float(away <= 1), float(away <= 2), float(away <= 3),
            *(x / 10 for x in income), sum(income) / 25, blocked / 8, sum(x > 0 for x in income) / 5,
            *(min(x, 5) / 3 for x in hand), min(size, 12) / 8, max(0, size - 7) / 5, *can,
            sum(r == 2 for r in p.rates) / 2, float(min(p.rates) < 4), sum(x * (r == 2) for x, r in zip(income, p.rates)) / 10,
            (p.cards[KNIGHT] + p.fresh[KNIGHT]) / 2, p.knights / 3, (p.cards[VICTORY] + p.fresh[VICTORY]) / 2, others / 2,
            float(army), (p.knights + p.cards[KNIGHT] - max(2, most_knights)) / 4,
            float(road), p.length / 8, (p.length - max(4, longest)) / 5,
            (15 - len(p.roads)) / 15, len(p.settlements) / 5, len(p.cities) / 4, *expansion(game, p),
            float(mine and game.rolled), float(mine and not game.rolled), wait / 3,
            float(mine) * can[1] * float(away <= 1), float(mine) * can[2] * float(away <= 1), waiting / 2, float(placed_town)])
    return out


@lru_cache(maxsize=1)
def network():
    d = json.loads(FILE.read_text())
    return d["w1"], d["b1"], d["w2"]


def chances(game):
    """Each player's chance to win. Exact when the game is over."""
    if game.over:
        return [float(p.id == game.ranking[0]) for p in game.players]
    w1, b1, w2 = network()
    scores = []
    for x in features(game):
        known = [(i, v) for i, v in enumerate(x) if v]
        s = 0.0
        for row, b, out in zip(w1, b1, w2):
            for i, v in known:
                b += row[i] * v
            s += out * math.tanh(b)
        scores.append(s)
    top = max(scores)
    powers = [math.exp(s - top) for s in scores]
    total = sum(powers)
    return [x / total for x in powers]
