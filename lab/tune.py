"""Tune the champion's weights by letting random variations of it play each other.

    python lab/tune.py --games 12000        # about 3 minutes on 4 cores

Every seat of every game gets its own random weights. A curve fitted through "these weights, won
or lost" then says which way each weight should go, and how far.
"""
import argparse
import json
import math
import random
from multiprocessing import Pool

import numpy as np

from hexhold.bots import WEIGHTS, Champion, GreedyBot
from hexhold.match import play_match

NAMES = list(WEIGHTS)


def game(seed):
    rng = random.Random(f"tune/{seed}")
    n = 3 if seed % 4 == 0 else 4
    moves = [[rng.uniform(-1, 1) for _ in NAMES] for _ in range(n)]
    base = {**WEIGHTS, **Champion.weights}
    bots = [GreedyBot(1, {k: base[k] * math.exp(0.7 * m) for k, m in zip(NAMES, row)}) for row in moves]
    _, result = play_match(bots, seed=rng.getrandbits(40), log=False)
    return [(row, float(result["winner"] == i) - 1 / n) for i, row in enumerate(moves)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=12000)
    ap.add_argument("--first", type=int, default=0)
    a = ap.parse_args()
    with Pool() as pool:
        rows = [r for g in pool.imap_unordered(game, range(a.first, a.first + a.games), 25) for r in g]
    x, y = np.array([r[0] for r in rows]), np.array([r[1] for r in rows])
    design = np.hstack([x, x * x - 1 / 3, np.ones((len(x), 1))])
    k = len(NAMES)
    gram = design.T @ design
    fit = np.linalg.solve(gram + np.diag([30.0] * k + [300.0] * k + [0]), design.T @ y)
    error = np.sqrt(np.diag(np.linalg.inv(gram)) * (y - design @ fit).var())
    base, out = {**WEIGHTS, **Champion.weights}, {}
    for i, name in enumerate(NAMES):
        slope, bend = fit[i], fit[k + i]
        best = max(np.linspace(-1, 1, 41), key=lambda m: slope * m + bend * m * m)
        if abs(slope) < 1.5 * error[i] and abs(bend) < 2 * error[k + i]:
            best = 0.0                      # no sign that it matters
        out[name] = round(float(base[name] * math.exp(0.7 * best)), 2)
        print(f"{name:11} slope {slope:+.3f} (+/- {error[i]:.3f}) bend {bend:+.3f}  {base[name]:.2f} -> {out[name]:.2f}")
    print(json.dumps(out))


if __name__ == "__main__":
    main()
