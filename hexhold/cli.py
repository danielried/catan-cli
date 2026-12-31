"""Command line entry point: hexhold play | watch | match | tournament | replay | new-bot."""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import sys
from pathlib import Path

from .bots import BUILTIN, Bot, make_bot
from .board import RESOURCES
from .engine import CARDS
from .evalbar import Meter, line
from .match import BotError, load_game, play_match, save_game, summarize, tournament
from .search import Finder
from .text import CARD_NAMES, cards, log_line

TEMPLATE = Path(__file__).with_name("bot_template.py")


class Human(Bot):
    """Plain text play, for terminals that can't show the full screen."""
    name = "you"

    def __init__(self, names):
        super().__init__()
        self.names, self.finder, self.meter = names, Finder(), Meter()

    def choose(self, view, decision):
        you, labels = view["you"], decision.labels()
        me = view["players"][you]
        self.meter.set(decision._game, you)
        self.meter.refine(0.5)
        print("\n" + line(self.meter.chances, self.names))
        for p in view["players"]:
            print(f"  {self.names[p['id']]:16} {p['total'] if 'total' in p else p['points']:>2} points, {p['hand_size']} cards, "
                  f"{p['card_count']} dev, {p['knights']} knights, road {p['road_length']}")
        dev = ", ".join(f"{a + b} {CARD_NAMES[c]}" for c, a, b in zip(CARDS, me["cards"], me["fresh"]) if a + b)
        print(f"  You hold {cards(me['hand'])}" + (f"; {dev}" if dev else ""))
        if decision.kind == "discard":
            print(f"Discard {decision.context['left']} more")
        elif decision.kind == "answer":
            o = decision.context["offer"]
            print(f"{self.names[decision.context['by']]} offers you {o['give_n']} {o['give']} for {o['get_n']} {o['get']}")
        hidden = [i for i, o in enumerate(decision.options) if o["type"] == "offer"]
        show_all = decision.kind != "main"
        while True:
            for i, label in enumerate(labels):
                if show_all or i not in hidden:
                    print(f"  {i:>3}  {label}")
            more = "" if show_all or not hidden else ", 't' to list trade offers"
            text = input(f"Choose a number{more}, 'h' for win chances, or 'q' to quit: ").strip()
            if text == "q":
                raise EOFError
            if text == "t":
                show_all = True
            elif text == "h":
                print("Playing out your moves...")
                self.finder.look(decision._game)
                for x in self.finder.lines():
                    print(f"  {x.index:>3}  {x.chance:4.0%}  {labels[x.index]}")
            elif text.isdecimal() and int(text) < len(labels):
                return int(text)
            else:
                print(f"Enter a number from 0 to {len(labels) - 1}.")


def show_board(board):
    """The island in words, one line per hex row."""
    at = 0
    for count in (3, 4, 5, 4, 3):
        row = [f"{'desert' if not board.number[h] else RESOURCES[board.terrain[h]] + ' ' + str(board.number[h]):^10}" for h in range(at, at + count)]
        print(" " * (5 * (5 - count)) + "".join(row))
        at += count


def split_bots(text):
    return [s.strip() for s in text.split(",") if s.strip()]


def label_seats(specs):
    return [f"{i + 1}:{s.split('/')[-1] if not s.startswith('cmd:') else s[4:].split('/')[-1]}" for i, s in enumerate(specs)]


def print_result(result, names):
    print("\nFinal ranking")
    for place, seat in enumerate(result["ranking"], 1):
        print(f"  {place}. {names[seat]:20} {result['points'][seat]:>2} points")
    print(f"  {result['turns']} turns, seed {result['seed']}")


def run_match(args, specs, human=None):
    names = label_seats(specs)
    seed = args.seed if args.seed is not None else random.randrange(10**6)
    bots, show, meter = [], human is not None or args.verbose, Meter()

    def on_event(game, events):
        if human is not None and not on_event.shown:
            on_event.shown = True
            show_board(game.board)
        for e in events:
            text = log_line(e, names, game.board, human)
            if text:
                print(text)
            if e["event"] == "turn" and args.eval:
                print("  " + line(meter.set(game, human), names))
    on_event.shown = False
    try:
        for seat, spec in enumerate(specs):
            bots.append(Human(names) if seat == human else make_bot(spec, seed=random.Random(f"{seed}/{seat}").getrandbits(32)))
        game, result = play_match(bots, seed=seed, on_event=on_event if show else None, log=show)
    finally:
        for bot in bots:
            bot.close()
    if args.save:
        save_game(args.save, game, specs)
    if args.json:
        print(json.dumps(result))
    else:
        print_result(result, names)
        if args.save:
            print(f"  saved to {args.save}; watch it with: hexhold watch --replay {args.save}")


def visual():
    """True when the full-screen interface can run here."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return False
    try:
        import textual  # noqa: F401
    except ImportError:
        print("Tip: pip install textual shows the full game table.")
        return False
    return True


def open_ui(config=None):
    from .tui import run
    return run(config=config)


def check(specs):
    if len(specs) not in (3, 4):
        raise ValueError(f"a game needs 3 or 4 players, got {len(specs)}")
    for s in specs:
        if s != "you":
            make_bot(s).close()     # fail early on a bad spec


def cmd_play(args):
    if args.bots is None and not args.plain and visual():
        return open_ui()
    specs = split_bots(args.bots or "champion,settler,general")
    if len(specs) not in (2, 3):
        raise ValueError(f"name 2 or 3 opponents, got {len(specs)}")
    if not 0 <= args.seat <= len(specs):
        raise ValueError(f"--seat must be from 0 to {len(specs)}")
    specs.insert(args.seat, "you")
    check(specs)
    if not args.plain and visual():
        return open_ui({"specs": specs, "seed": args.seed, "save": args.save})
    run_match(args, specs, human=args.seat)


def cmd_watch(args):
    config = {"seed": args.seed, "save": args.save}
    if args.replay:
        game, data = load_game(args.replay)
        config.update(specs=data["bots"], seed=data["seed"], choices=data["choices"])
    else:
        config["specs"] = split_bots(args.bots)
        check(config["specs"])
    if visual():
        return open_ui(config)
    if args.replay:
        return cmd_replay(argparse.Namespace(file=args.replay))
    args.verbose, args.json = True, False
    run_match(args, config["specs"])


def cmd_match(args):
    specs = split_bots(args.bots)
    check(specs)
    run_match(args, specs)


def cmd_tournament(args):
    specs = split_bots(args.bots)
    check(specs)
    if args.games < 1:
        raise ValueError("--games must be at least 1")

    def progress(done, total):
        if sys.stderr.isatty():
            print(f"\r{done}/{total} games", end="" if done < total else "\n", file=sys.stderr, flush=True)
    results = tournament(specs, args.games, args.seed or 0, args.jobs, progress)
    summary = summarize(specs, results)
    if args.csv:
        with open(args.csv, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["seed", "seat", "bot", "points", "place", "turns"])
            for r in results:
                for seat, k in enumerate(r["entrants"]):
                    w.writerow([r["seed"], seat, specs[k], r["points"][seat], r["ranking"].index(seat) + 1, r["turns"]])
    if args.json:
        print(json.dumps(summary))
        return
    width = max(12, *(len(s) for s in specs))
    print(f"{len(results)} games, average {summary['avg_turns'] / len(specs):.1f} rounds. An even bot wins {100 / len(specs):.0f}%.\n")
    print(f"{'Bot':{width}}  {'Win rate':>8}  {'95% range':>13}  {'Avg points':>10}  {'Avg place':>9}")
    for r in sorted(summary["bots"], key=lambda r: -r["win_rate"]):
        interval = f"{r['low'] * 100:.0f}-{r['high'] * 100:.0f}%"
        print(f"{r['bot']:{width}}  {r['win_rate'] * 100:7.1f}%  {interval:>13}  {r['avg_points']:10.2f}  {r['avg_place']:9.2f}")


def cmd_replay(args):
    game, data = load_game(args.file)
    names = label_seats(data["bots"])
    for e in game.log:
        text = log_line(e, names, game.board)
        if text:
            print(text)


def cmd_new_bot(args):
    path = Path(args.file)
    if path.exists():
        raise ValueError(f"{path} already exists")
    path.write_text(TEMPLATE.read_text())
    print(f"Created {path}. Try it: hexhold tournament --bots {path},greedy,greedy,greedy --games 200")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="hexhold", description="A hex-island trading and building game in the terminal, with an eval bar and bots.",
                                     epilog=f"Bots: {', '.join(BUILTIN)}, a Python file (my_bot.py), greedy@weights.json, or 'cmd:<any program>'.")
    sub = parser.add_subparsers(dest="command")

    def add(cmd, func, help):
        p = sub.add_parser(cmd, help=help)
        p.set_defaults(func=func)
        return p

    def shared(p):
        p.add_argument("--seed", type=int, help="same seed and same bots give the same game")
        p.add_argument("--json", action="store_true", help="print the result as JSON")
    mixed = "champion,settler,city_builder,general"

    p = add("play", cmd_play, "play against bots yourself")
    p.add_argument("--bots", help="your 2 or 3 opponents (default: choose on screen)")
    p.add_argument("--plain", action="store_true", help="plain text instead of the full-screen interface")
    p.add_argument("--seat", type=int, default=0)
    shared(p)
    p.add_argument("--save", help="write the game to a file for replay")
    p.set_defaults(verbose=True, eval=False)

    p = add("watch", cmd_watch, "watch bots play, or step through a saved game")
    p.add_argument("--bots", default=mixed)
    p.add_argument("--replay", metavar="FILE", help="a game written with --save")
    p.add_argument("--seed", type=int)
    p.add_argument("--save", help="write the game to a file for replay")
    p.set_defaults(eval=True)

    p = add("match", cmd_match, "run one game between 3 or 4 bots")
    p.add_argument("--bots", default=mixed)
    shared(p)
    p.add_argument("-v", "--verbose", action="store_true", help="print every move")
    p.add_argument("--eval", action="store_true", help="with -v: print the eval bar at every turn")
    p.add_argument("--save", help="write the game to a file for replay")

    p = add("tournament", cmd_tournament, "run many games and compare win rates")
    p.add_argument("--bots", default=mixed)
    p.add_argument("--games", type=int, default=400, help="rounded up so every bot plays every seat equally")
    p.add_argument("--jobs", type=int, default=os.cpu_count() or 1, help="games to run in parallel")
    shared(p)
    p.add_argument("--csv", help="write one row per player per game")

    p = add("replay", cmd_replay, "print a saved game move by move")
    p.add_argument("file")
    p = add("new-bot", cmd_new_bot, "create a starter bot file")
    p.add_argument("file")

    args = parser.parse_args(argv)
    if not args.command:
        if not visual():
            parser.print_help()
            return 2
        args.func = lambda args: open_ui()
    try:
        args.func(args)
        sys.stdout.flush()
    except BrokenPipeError:     # e.g. piped into head
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    except (BotError, ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("\nStopped.", file=sys.stderr)
        return 130
    return 0
