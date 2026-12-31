"""Teach hexhold/predict.py who wins, for the eval bar and the win chances.

    python lab/predictor.py --games 40000        # about 15 minutes on 4 cores

Every game starts with a random mix of styles, so that odd positions turn up too. From a random
turn on, champions play all the seats, because they also finish the simulated futures. After that,
some positions from each turn become lessons: the position, and who won.
"""
import argparse
import json
import random
from multiprocessing import Pool

import numpy as np

from hexhold.bots import STYLES, Champion, GreedyBot, RandomBot
from hexhold.engine import Game
from hexhold.predict import FILE, features
from hexhold.search import step


def lessons(seed):
    rng = random.Random(f"predictor/{seed}")
    n = 3 if seed % 3 == 0 else 4
    game = Game(n, seed=rng.getrandbits(40), log=False)
    mix = [rng.choice([Champion, Champion, GreedyBot, RandomBot, *STYLES])(rng.getrandbits(32)) for _ in range(n)]
    champion, switch, out = Champion(1), rng.choice([0, 0, rng.randrange(60)]), []
    while not game.over:
        if game.turn >= switch and rng.random() < (0.35 if game.turn == 0 else 0.5 if game.kind == "roll" else 0.12):
            out.append(features(game))
        step(game, champion if game.turn >= switch else mix[game.player])
    return seed, n, game.ranking[0], np.array(out, np.float32)


def collect(games, first=0):
    rows, wins, groups = [], [], []
    with Pool() as pool:
        for seed, n, winner, x in pool.imap_unordered(lessons, range(first, first + games), 50):
            if len(x):
                rows.append(np.pad(x, ((0, 0), (0, 4 - n), (0, 0))))
                wins += [winner] * len(x)
                groups += [(seed, n)] * len(x)
    x, y, g = np.concatenate(rows), np.array(wins), np.array(groups)
    order = np.argsort(g[:, 0], kind="stable")
    return x[order], y[order], g[order]


def forward(w, x, n):
    hidden = np.tanh(x @ w[0].T + w[1])
    score = hidden @ w[2]
    score[np.arange(4)[None] >= n[:, None]] = -1e9
    p = np.exp(score - score.max(1, keepdims=True))
    return hidden, p / p.sum(1, keepdims=True)


def loss(w, x, y, n):
    return float(-np.log(forward(w, x, n)[1][np.arange(len(y)), y] + 1e-12).mean())


def train(x, y, n, held, hidden=16, epochs=16, decay=1e-4, seed=0):
    rng = np.random.default_rng(seed)
    w = [rng.normal(0, 0.15, (hidden, x.shape[2])).astype(np.float32), np.zeros(hidden, np.float32), rng.normal(0, 0.15, hidden).astype(np.float32)]
    m, v, step, best = [0 * a for a in w], [0 * a for a in w], 0, (9.0, None)
    for epoch in range(epochs):
        rate = 0.004 * (1 - epoch / epochs) + 1e-4
        for ids in np.array_split(rng.permutation(len(y)), len(y) // 1024 + 1):
            xs = x[ids]
            h, p = forward(w, xs, n[ids])
            p[np.arange(len(ids)), y[ids]] -= 1         # slope of the loss for each score
            back = p[..., None] * w[2] * (1 - h * h)
            slopes = [back.reshape(-1, hidden).T @ xs.reshape(-1, xs.shape[2]) / len(ids), back.sum((0, 1)) / len(ids),
                      (p[..., None] * h).sum((0, 1)) / len(ids)]
            step += 1
            for i, s in enumerate(slopes):
                s = s + decay * w[i]
                m[i] = 0.9 * m[i] + 0.1 * s
                v[i] = 0.999 * v[i] + 0.001 * s * s
                w[i] = w[i] - rate * (m[i] / (1 - 0.9 ** step)) / (np.sqrt(v[i] / (1 - 0.999 ** step)) + 1e-8)
        now = loss(w, *held)
        if now < best[0]:
            best = now, [a.copy() for a in w]
        if epoch % 4 == 3:
            print(f"  epoch {epoch + 1}: held-out loss {now:.4f}", flush=True)
    return best[1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=40000)
    ap.add_argument("--first", type=int, default=0)
    ap.add_argument("--cache", help="keep the lessons in this .npz file")
    ap.add_argument("--hidden", type=int, default=16)
    a = ap.parse_args()
    try:
        d = np.load(a.cache)
        x, y, g = d["x"], d["y"], d["g"]
    except (TypeError, AttributeError, OSError):
        x, y, g = collect(a.games, a.first)
        if a.cache:
            np.savez(a.cache, x=x, y=y, g=g)
    test = g[:, 0] % 10 == 0            # whole games are held out, never single positions
    held = x[test], y[test], g[test, 1]
    print(f"{len(y)} positions, {test.sum()} held out", flush=True)
    w = train(x[~test], y[~test], g[~test, 1], held, a.hidden)
    _, p = forward(w, held[0], held[2])
    even = float(np.log(held[2]).mean())
    print(f"held-out loss {loss(w, *held):.4f}, against {even:.4f} for calling every seat even")
    print("predicted -> won, every seat of every held-out position")
    won = np.arange(4)[None] == held[1][:, None]
    real = np.arange(4)[None] < held[2][:, None]
    for low in np.arange(0, 1, 0.1):
        pick = real & (p >= low) & (p < low + 0.1)
        if pick.sum() > 50:
            print(f"  {p[pick].mean():5.1%} -> {won[pick].mean():5.1%}   ({pick.sum()})")
    for name, part in (("first settlements", held[0][:, 0, 3] == 1), ("early", (held[0][:, 0, 3] == 0) & (held[0][:, 0, 1] < 0.3)),
                       ("middle", (held[0][:, 0, 1] >= 0.3) & (held[0][:, 0, 1] < 0.7)), ("late", held[0][:, 0, 1] >= 0.7)):
        if part.sum():
            top = p[part].argmax(1)
            print(f"  {name}: loss {loss(w, held[0][part], held[1][part], held[2][part]):.3f}, the favourite won {(top == held[1][part]).mean():.0%}")
    FILE.write_text(json.dumps({"w1": w[0].round(4).tolist(), "b1": w[1].round(4).tolist(), "w2": w[2].round(4).tolist()}))


if __name__ == "__main__":
    main()
