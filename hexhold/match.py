"""Play games between bots and collect results."""
from __future__ import annotations

import json
import math
import random
from concurrent.futures import ProcessPoolExecutor

from .bots import Decision, make_bot
from .engine import Game, IllegalMove


class BotError(RuntimeError):
    """A bot crashed or answered with something illegal."""


def play_match(bots, seed=0, on_event=None, log=True):
    """Play one game. Returns (game, result). ``on_event(game, new_log_entries)`` runs after every choice."""
    game = Game(len(bots), seed=seed, log=log)
    for seat, bot in enumerate(bots):
        try:
            bot.start(seat, {"players": len(bots)})
        except Exception as e:
            raise BotError(f"seat {seat} ({bot.name}) failed to start: {e}") from e
    seen = 0
    if on_event and log:
        on_event(game, game.log[seen:])
        seen = len(game.log)
    while not game.over:
        seat, decision = game.player, Decision(game)
        where = f"seat {seat} ({bots[seat].name})", f"seed {seed}, turn {game.turn}, decision {decision.kind!r}"
        try:
            game.apply(bots[seat].choose(game.view(seat), decision))
        except IllegalMove as e:
            raise BotError(f"{where[0]}, {where[1]}: {e}") from e
        except (KeyboardInterrupt, EOFError):
            raise
        except Exception as e:
            raise BotError(f"{where[0]} crashed, {where[1]}: {type(e).__name__}: {e}") from e
        if on_event and log:
            on_event(game, game.log[seen:])
            seen = len(game.log)
    result = result_of(game)
    for bot in bots:
        bot.end(result)
    return game, result


def result_of(game):
    return {"seed": game.seed, "winner": game.ranking[0], "ranking": game.ranking, "turns": game.turn,
            "points": [p.points for p in game.players], "decisions": len(game.history)}


def save_game(path, game, specs):
    data = {"version": 1, "players": game.n, "seed": game.seed, "bots": specs, "choices": game.history, "result": result_of(game)}
    with open(path, "w") as f:
        json.dump(data, f)


def load_game(path):
    """Rebuild a saved game move by move."""
    with open(path) as f:
        data = json.load(f)
    game = Game(data["players"], seed=data["seed"])
    for choice in data["choices"]:
        game.apply(choice)
    return game, data


def _one(job):
    specs, seats, seed = job
    bots = []
    try:
        for seat, k in enumerate(seats):
            bots.append(make_bot(specs[k], seed=random.Random(f"{seed}/{seat}").getrandbits(32)))
        _, result = play_match(bots, seed=seed, log=False)
    finally:
        for bot in bots:
            bot.close()
    result["entrants"] = seats
    return result


def tournament(specs, games=100, seed=0, jobs=1, progress=None):
    """Every deal is replayed once per seating rotation, so no entrant is favoured by its seat or the island.

    ``games`` is rounded up to a whole number of rotations.
    """
    n = len(specs)
    deals = math.ceil(games / n)
    work = [(specs, [(s + r) % n for s in range(n)], seed + d) for d in range(deals) for r in range(n)]
    results = []
    if jobs > 1:
        with ProcessPoolExecutor(jobs) as pool:
            for r in pool.map(_one, work, chunksize=max(1, len(work) // (jobs * 8))):
                results.append(r)
                if progress:
                    progress(len(results), len(work))
    else:
        for w in work:
            results.append(_one(w))
            if progress:
                progress(len(results), len(work))
    return results


def wilson(wins, n, z=1.96):
    """95% interval for a win rate."""
    if not n:
        return 0.0, 1.0
    p = wins / n
    mid = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, mid - half), min(1.0, mid + half)


def summarize(specs, results):
    rows = []
    for k, spec in enumerate(specs):
        wins = points = place = 0
        for r in results:
            seat = r["entrants"].index(k)
            wins += r["winner"] == seat
            points += r["points"][seat]
            place += r["ranking"].index(seat) + 1
        n = len(results)
        low, high = wilson(wins, n)
        rows.append({"bot": spec, "games": n, "wins": wins, "win_rate": wins / n, "low": low, "high": high,
                     "avg_points": points / n, "avg_place": place / n})
    return {"bots": rows, "avg_turns": sum(r["turns"] for r in results) / len(results)}
