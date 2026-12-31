"""Is the eval bar right? Compare it with games played all the way to the end.

    python lab/accuracy.py --positions 80 --games 150      # about 2 minutes on 4 cores

Positions come from games between champions. For each one the bar is worked out as on the table,
from the seat of the player to move, and then the game is finished many times over.
"""
import argparse
import math
import random
from multiprocessing import Pool

from hexhold.bots import Champion
from hexhold.engine import Game
from hexhold.evalbar import Meter
from hexhold.search import step


def position(seed):
    rng = random.Random(f"accuracy/{seed}")
    bot = Champion(1)
    while True:
        game, stop = Game(4 if seed % 3 else 3, seed=rng.getrandbits(40), log=False), rng.randrange(1, 72)
        while not game.over and not (game.turn >= stop and game.kind == "roll"):
            step(game, bot)
        if not game.over:
            return game


def check(job):
    seed, games, futures, rounds = job
    game, meter, rng, bot = position(seed), Meter(seed, rounds), random.Random(seed), Champion(1)
    seat = game.player
    first = meter.set(game, seat)
    settled = meter.refine(futures=futures)
    wins = [0] * game.n
    for _ in range(games):
        sim = game.sample(seat, rng)
        while not sim.over:
            step(sim, bot)
        wins[sim.ranking[0]] += 1
    return game.turn / game.n, [(a, b, w / games) for a, b, w in zip(first, settled, wins)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--positions", type=int, default=80)
    ap.add_argument("--games", type=int, default=150)
    ap.add_argument("--futures", type=int, default=100)
    ap.add_argument("--rounds", type=int, default=2, help="rounds played before the prediction takes over")
    ap.add_argument("--first", type=int, default=0)
    a = ap.parse_args()
    with Pool() as pool:
        found = list(pool.imap_unordered(check, [(a.first + s, a.games, a.futures, a.rounds) for s in range(a.positions)]))
    print(f"{len(found)} positions, each finished {a.games} times")

    def miss(rows, k):
        """Typical error, after taking out the luck in the finished games."""
        return math.sqrt(max(0.0, sum((r[k] - r[2]) ** 2 - r[2] * (1 - r[2]) / a.games for r in rows) / len(rows)))
    for name, low, high in (("all", 0, 999), ("rounds 1-5", 0, 5), ("rounds 6-10", 5, 10), ("rounds 11+", 10, 999)):
        rows = [r for at, out in found if low < at <= high for r in out]
        if rows:
            print(f"  {name:12} typical miss: first answer {miss(rows, 0):.1%}, settled bar {miss(rows, 1):.1%}   ({len(rows)} chances)")
    leaders = [(max(range(len(o)), key=lambda i: o[i][1]), max(range(len(o)), key=lambda i: o[i][2])) for _, o in found]
    print(f"  the bar and the finished games agree on who is ahead in {sum(x == y for x, y in leaders) / len(leaders):.0%} of positions")


if __name__ == "__main__":
    main()
