"""Bot interface, built-in bots, and the loader for your own.

A bot subclasses :class:`Bot` and implements ``choose(view, decision)``:

* ``view``: a dict of everything you may legally know (see docs/BOT_API.md)
* ``decision.kind``: what is being asked ("place_settlement", "roll", "main", "robber", ...)
* ``decision.options``: list of dicts, each with a "type" and its details
* ``decision.sample()``: a private copy of the game with hidden cards dealt again,
  for looking ahead without cheating

Return the index of an option (or its id string).
"""
from __future__ import annotations

import importlib.util
import inspect
import json
import random
import shlex
import subprocess
import threading
from pathlib import Path
from queue import Empty, Queue

from .board import ANY, EDGES, HEX_NODES, NEIGHBOURS, PIPS, RESOURCES, STEPS
from .engine import CARDS, COSTS, GOAL, KNIGHT, MONOPOLY, PIECES, PLENTY, ROADS, R, option_id, road_length
from .text import describe


class Decision:
    """What is being asked of you, and the legal answers."""
    __slots__ = ("_game", "player", "kind", "context", "options")

    def __init__(self, game):
        self._game = game
        self.player, self.kind, self.context, self.options = game.player, game.kind, game.context, game.options

    def ids(self):
        return [option_id(o) for o in self.options]

    def labels(self):
        return [describe(o, self._game.board) for o in self.options]

    def sample(self, rng=None):
        return self._game.sample(self.player, rng)


class Bot:
    name = "bot"

    def __init__(self, seed=None):
        self.rng = random.Random(seed)

    def start(self, seat, info):
        """Called once before the game. info: {"players": 3 or 4}."""

    def choose(self, view, decision):
        raise NotImplementedError

    def end(self, result):
        """Called once after the game with the result dict."""

    def close(self):
        """Release resources (processes, files)."""


class RandomBot(Bot):
    name = "random"

    def choose(self, view, decision):
        return self.rng.randrange(len(decision.options))


WEIGHTS = {
    "wood": 1.0, "brick": 1.0, "sheep": 0.8, "wheat": 1.15, "ore": 1.1,     # what one pip of each is worth
    "variety": 2.0,         # a resource you don't make yet
    "harbour": 1.0,         # harbours
    "settlement": 1.0, "city": 1.0, "card": 1.0, "longest": 1.0, "army": 1.0,    # how much you want each of these
    "growth": 1.0,          # income against points
    "patience": 1.0,        # high: save up for the best plan. low: take what you can get now
    "trade": 1.0,           # how gladly you deal with rivals; 0 never trades with them
    "block": 1.0,           # how hard the robber goes for the leader
}


class GreedyBot(Bot):
    """Keeps a list of plans (a settlement there, a city here, a card...), estimates how many turns
    each is away, and scores every option by how much closer it brings the best of them.

    Change the weights and you have a different strategy; no code needed.
    """
    name = "greedy"
    weights = {}

    def __init__(self, seed=None, weights=None):
        super().__init__(seed)
        given = {**self.weights, **(weights or {})}
        unknown = set(given) - set(WEIGHTS)
        if unknown:
            raise ValueError(f"unknown weights {sorted(unknown)}; use {', '.join(WEIGHTS)}")
        self.w = {**WEIGHTS, **given}
        self.rw = [self.w[r] for r in RESOURCES]

    def choose(self, view, decision):
        if len(decision.options) == 1:
            return 0
        self.prepare(view, decision)
        best, pick = -1e9, 0
        for i, o in enumerate(decision.options):
            s = self.score(o)
            if s > best:
                best, pick = s, i
        return pick

    # ------------------------------------------------------------ reading the table
    def prepare(self, view, decision):
        """Everything ``score`` needs. Call it once per decision."""
        self.v, self.kind, self.ctx = view, decision.kind, decision.context
        self.board, self.town, self.road = view["board"], view["town"], view["road"]
        self.pid = view["you"]
        self.me = me = view["players"][self.pid]
        self.n = len(view["players"])
        self.income = self.income_of(me)
        self.total = me["total"]
        self.others = [p for p in view["players"] if p["id"] != self.pid]
        if self.kind not in ("place_settlement", "place_road"):
            self.plans = self.make_plans()
            self.now = self.worth(me["hand"])

    def income_of(self, p):
        """Pips per resource, not counting what the robber blocks half of the time."""
        out, robber = [0.0] * 5, self.v["robber"]
        for nodes, k in ((p["settlements"], 1), (p["cities"], 2)):
            for n in nodes:
                for h, r, pips in self.board.yields[n]:
                    out[r] += k * pips * (0.5 if h == robber else 1)
        return out

    def site(self, n):
        """How good a corner is for my next settlement."""
        s, have, extra = 0.0, self.income, [0.0] * 5
        for h, r, pips in self.board.yields[n]:
            extra[r] += pips
        for r in range(5):
            if extra[r]:
                s += self.rw[r] * extra[r] / (1 + 0.05 * have[r])
                if not have[r]:
                    s += self.w["variety"] * min(1, extra[r] / 3)
        kind = self.board.harbour_at.get(n)
        if kind == ANY:
            s += self.w["harbour"] * (1.2 if min(self.me["rates"]) == 4 else 0.4)
        elif kind is not None and self.me["rates"][kind] > 2:
            s += self.w["harbour"] * (0.4 + 0.22 * (have[kind] + extra[kind]))
        return s

    def free(self, n):
        return self.town[n] is None and all(self.town[m] is None for m in NEIGHBOURS[n])

    def reach(self, most=3):
        """Free corners I can get to: {corner: (roads needed, first road)}."""
        out, seen = {}, {}
        edge = [(n, 0, None) for n in sorted({n for e in self.me["roads"] for n in EDGES[e]})]
        for n, _, _ in edge:
            seen[n] = 0
        while edge:
            following = []
            for n, d, first in edge:
                if self.free(n):
                    out[n] = (d, first)
                if d == most or self.town[n] not in (None, self.pid):
                    continue
                for e, to in STEPS[n]:
                    if self.road[e] is None and to not in seen:
                        seen[to] = d + 1
                        following.append((to, d + 1, e if first is None else first))
            edge = following
        return out

    # ------------------------------------------------------------ plans
    def make_plans(self):
        """[(value, cost, kind, where, first road)], the most promising ones."""
        w, me, need = self.w, self.me, max(1, GOAL - self.total)
        point = 10.0 + 14.0 / need                      # a point is worth more the closer the end is
        growth = w["growth"] * min(1.0, need / 6)       # and income less
        out = []
        roads_left = PIECES["road"] - len(me["roads"])
        self.sites = {}
        if len(me["settlements"]) < PIECES["settlement"]:
            for n, (d, first) in self.reach().items():
                if d <= roads_left:
                    value = w["settlement"] * (point + growth * self.site(n))
                    self.sites[n] = d
                    out.append((value, (1 + d, 1 + d, 1, 1, 0), "settlement", n, first))
        if len(me["cities"]) < PIECES["city"]:
            for n in me["settlements"]:
                value = w["city"] * (point + growth * sum(self.rw[r] * p for _, r, p in self.board.yields[n]))
                out.append((value, COSTS["city"], "city", n, None))
        if self.v["deck_size"]:
            mine, best = me["knights"] + me["cards"][KNIGHT], max([2] + [p["knights"] for p in self.others])
            army = 0.0
            if self.v["army"] != self.pid:
                army = w["army"] * 2 * point * 0.55 / max(1, best + 1 - mine) if best + 1 - mine <= 3 else 0
            out.append((w["card"] * (0.2 * point + 4.5 * growth + army * 0.56), COSTS["card"], "card", None, None))
        self.chain = None
        if self.v["longest"] != self.pid and roads_left:
            goal = max([4] + [p["road_length"] for p in self.others]) + 1
            gap = goal - me["road_length"]
            if gap <= 3 and gap <= roads_left:
                e = self.lengthening()
                if e is not None:
                    self.chain = e
                    out.append((w["longest"] * 2 * point * 0.8, (gap, gap, 0, 0, 0), "longest", None, e))
        self.per_turn = [self.n * x / 36 for x in self.income]
        self.steady = sum(x / r for x, r in zip(self.per_turn, me["rates"])) + 0.05
        out.sort(key=lambda p: -p[0] / (2 + sum(p[1])))
        out = out[:7]
        self.goal = max(out, key=lambda p: self.merit(p, me["hand"]), default=None)
        return out

    def lengthening(self):
        """An edge that makes my longest road longer."""
        me = self.me
        mine, blocked = set(me["roads"]), {n for n in range(54) if self.town[n] not in (None, self.pid)}
        for e in {e for x in me["roads"] for n in EDGES[x] if n not in blocked for e, _ in STEPS[n] if self.road[e] is None}:
            if road_length(mine | {e}, blocked) > me["road_length"]:
                return e
        return None

    def wait(self, cost, hand):
        """About how many turns until this hand can pay the cost."""
        longest, missing, spare = 0.0, 0.0, 0.0
        rates, per_turn = self.me["rates"], self.per_turn
        for r in range(5):
            gap = cost[r] - hand[r]
            if gap > 0:
                missing += gap
                t = gap / per_turn[r] if per_turn[r] else 99.0
                if t > longest:
                    longest = t
            else:
                spare -= gap / rates[r]
        if not missing:
            return 0.0
        return min(longest, max(0.4, (missing - 0.6 * spare)) / self.steady)

    def merit(self, plan, hand):
        return plan[0] / (2.2 * self.w["patience"] + self.wait(plan[1], hand))

    def worth(self, hand):
        """How good a hand is: the best plan it leads to, a bit for the others, less for the risk of a 7."""
        best = total = 0.0
        for p in self.plans:
            m = self.merit(p, hand)
            total += m
            if m > best:
                best = m
        size = sum(hand)
        return best + 0.08 * total + 0.03 * min(size, 7) - (0.12 * (size - 7) if size > 7 else 0)

    def after(self, cost):
        """What a hand is worth once this is paid."""
        return self.worth([a - b for a, b in zip(self.me["hand"], cost)])

    # ------------------------------------------------------------ scoring
    def score(self, o):
        """How much I like an option. Ending the turn is 0."""
        return getattr(self, "on_" + o["type"])(o)

    def on_end(self, o):
        return 0.0

    on_cancel = on_decline = on_end

    def on_roll(self, o):
        return 0.0

    def on_settlement(self, o):
        n = o["node"]
        if self.kind == "place_settlement":
            second = bool(self.me["settlements"])
            s = self.site(n)
            around = sorted((self.site(m) for a in NEIGHBOURS[n] for m in NEIGHBOURS[a] if m != n and self.free(m)), reverse=True)
            s += 0.1 * sum(around[:2])
            if second:
                made = [a + sum(p for _, r, p in self.board.yields[n] if r == i) for i, a in enumerate(self.income)]
                s += 1.5 * min(made[0], made[1], 3) / 3 + 1.5 * min(made[3], made[4], 3) / 3
            return s
        value = next((p[0] for p in self.plans if p[2] == "settlement" and p[3] == n), 8.0)
        return self.gain_from(value, "settlement")

    def gain_from(self, value, what):
        """Build now, against keeping the cards for later."""
        if what != "card" and self.total + 1 >= GOAL:
            return 1e6
        return value / (2.2 * self.w["patience"]) + 0.5 * (self.after(COSTS[what]) - self.now)

    def on_city(self, o):
        n = o["node"]
        value = next((p[0] for p in self.plans if p[2] == "city" and p[3] == n), 8.0)
        return self.gain_from(value, "city") + 0.01 * self.board.pips[n]

    def on_buy_card(self, o):
        value = next((p[0] for p in self.plans if p[2] == "card"), 3.0)
        return self.gain_from(value, "card") if self.goal and self.goal[2] == "card" else 0.5 * self.gain_from(value, "card") + self.after(COSTS["card"]) - self.now

    def on_road(self, o):
        e = o["edge"]
        if self.kind == "place_road":
            a, b = EDGES[e]
            here = self.me["settlements"][-1]
            to = a + b - here
            return max((self.site(m) for m in NEIGHBOURS[to] if m != here and self.free(m)), default=0) + 0.2 * len(NEIGHBOURS[to])
        g = self.goal
        aim = 0.0
        for p in self.plans:
            if p[4] == e:
                aim = max(aim, self.merit(p, self.me["hand"]))
        if e == self.chain:
            aim = max(aim, 3.0)
        if self.kind == "free_road":
            return aim + 0.01 * (e % 7)
        if e == self.chain and max([4] + [p["road_length"] for p in self.others]) == self.me["road_length"]:
            return 1e6 if self.total + 2 >= GOAL else 8.0 * self.w["longest"]
        if g and g[4] == e:
            return 0.8              # it is on the way, and the spot may be gone later
        return self.after(COSTS["road"]) - self.now - 0.3 + 0.1 * aim

    def on_play(self, o):
        c = CARDS.index(o["card"])
        me = self.me
        if c == KNIGHT:
            best = max([2] + [p["knights"] for p in self.others])
            if self.v["army"] != self.pid and me["knights"] + 1 > best:
                return 1e6 if self.total + 2 >= GOAL else 20.0
            blocked = sum(p for n in me["settlements"] + 2 * me["cities"] for h, _, p in self.board.yields[n] if h == self.v["robber"])
            return -0.4 + 0.5 * blocked + 0.6 * (me["cards"][KNIGHT] - 1) + (0.6 if self.v["army"] == self.pid or me["knights"] else 0)
        if self.kind == "roll":
            return -1.0
        if c == PLENTY:
            return max(self.worth([h + (i == a) + (i == b) for i, h in enumerate(me["hand"])]) for a in range(5) for b in range(a, 5)) - self.now - 1.0
        if c == MONOPOLY:
            return max(self.loot(r) for r in range(5)) - 1.5
        if c == ROADS:
            wanted = [p for p in self.plans if p[4] is not None]
            return 1.5 if wanted else -1.0
        return -1.0

    def loot(self, r):
        """What naming this resource would bring, judged by what rivals produce."""
        n = 0.0
        for p in self.others:
            income = self.income_of(p)
            n += p["hand_size"] * (income[r] + 0.5) / (sum(income) + 2.5)
        return self.worth([h + (n if i == r else 0) for i, h in enumerate(self.me["hand"])]) - self.now

    def on_take(self, o):
        a, b = R[o["first"]], R[o["second"]]
        return self.worth([h + (i == a) + (i == b) for i, h in enumerate(self.me["hand"])])

    def on_name(self, o):
        r = R[o["resource"]]
        return self.loot(r) if self.kind == "monopoly" else self.worth([h + (i == r) for i, h in enumerate(self.me["hand"])])

    def on_discard(self, o):
        r = R[o["resource"]]
        return self.worth([h - (i == r) for i, h in enumerate(self.me["hand"])]) + 0.001 * self.me["hand"][r]

    def danger(self, p):
        """How much a rival's points should worry me: about 0.5 early on, 2 and more near the end."""
        return 0.5 + 0.02 * p["points"] ** 2 * self.w["block"]

    def on_robber(self, o):
        h, s = o["hex"], 0.0
        pips = PIPS.get(self.board.number[h], 0)
        for n in HEX_NODES[h]:
            who = self.town[n]
            if who is not None:
                k = pips * self.v["level"][n]
                s += -1.5 * k if who == self.pid else k * self.danger(self.v["players"][who])
        if o["victim"] is not None:
            p = self.v["players"][o["victim"]]
            s += 1.5 + 1.5 * self.danger(p) + 0.1 * min(p["hand_size"], 8)
        return s

    def swapped(self, give, n, get, m):
        a, b = R[give], R[get]
        hand = self.me["hand"][:]
        hand[a] -= n
        hand[b] += m
        return self.worth(hand) - self.now

    def on_bank(self, o):
        return self.swapped(o["give"], o["give_n"], o["get"], o["get_n"]) - 0.15

    def on_offer(self, o):
        """Ask rivals before the bank, but only for something the best plan is short of."""
        if not self.goal or not self.w["trade"]:
            return -1.0
        b = R[o["get"]]
        if self.goal[1][b] <= self.me["hand"][b]:
            return -1.0
        gain = self.swapped(o["give"], o["give_n"], o["get"], o["get_n"])
        return gain * self.w["trade"] - 0.25 if gain > 0 else -1.0

    def on_accept(self, o):
        t = self.ctx["offer"]
        by = self.v["players"][self.ctx["by"]]
        if by["points"] >= GOAL - 2:
            return -1.0
        gain = self.swapped(t["get"], t["get_n"], t["give"], t["give_n"])
        return gain * self.w["trade"] - 0.15 - 0.1 * self.danger(by)

    def on_partner(self, o):
        return 5.0 - self.danger(self.v["players"][o["player"]])


class LookaheadBot(GreedyBot):
    """Plays its best few ideas out on sampled copies of the game until its next turn, and keeps
    the one after which it wins most often, by the same prediction that drives the eval bar."""
    name = "lookahead"

    def __init__(self, seed=None, weights=None, samples=10, width=5):
        super().__init__(seed, weights)
        self.samples, self.width = samples, width
        self.policy = Champion(seed)

    def choose(self, view, decision):
        from .search import play_on
        options = decision.options
        if len(options) == 1:
            return 0
        self.policy.prepare(view, decision)
        scores = [self.policy.score(o) for o in options]
        ranked = sorted(range(len(options)), key=lambda i: -scores[i])[:self.width]
        if decision.kind in ("discard", "partner") or scores[ranked[0]] >= 1e5 or len(ranked) < 2:
            return ranked[0]
        totals = dict.fromkeys(ranked, 0.0)
        for _ in range(self.samples):
            world, luck = decision.sample(self.rng), self.rng.getrandbits(64)       # same cards and dice for every option
            for i in ranked:
                sim = world.clone(random.Random(luck))
                sim.apply(i)
                totals[i] += play_on(sim, self.policy)[view["you"]]
        return max(ranked, key=lambda i: totals[i] + 0.002 * self.samples * (i == ranked[0]))


class ProcessBot(Bot):
    """Runs a bot in any language: one JSON object per line on stdin and stdout."""
    name = "process"

    def __init__(self, command, seed=None, timeout=10.0):
        super().__init__(seed)
        self.command, self.timeout, self.seed = command, timeout, seed
        self.process = subprocess.Popen(shlex.split(command), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        self.lines = Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.process.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def _send(self, message):
        try:
            self.process.stdin.write(json.dumps(message) + "\n")
            self.process.stdin.flush()
        except (BrokenPipeError, OSError):
            raise RuntimeError(f"bot process has exited: {self.command}") from None

    def start(self, seat, info):
        self._send({"type": "start", "seat": seat, "seed": self.seed, **info})

    def choose(self, view, decision):
        options = [{"index": i, "id": x, "label": label, **o} for i, (x, label, o) in enumerate(zip(decision.ids(), decision.labels(), decision.options))]
        view = {**view, "board": view["board"].as_dict()}
        self._send({"type": "choose", "view": view, "decision": {"kind": decision.kind, "context": decision.context, "options": options}})
        try:
            line = self.lines.get(timeout=self.timeout)
        except Empty:
            raise RuntimeError(f"no answer within {self.timeout:g} s from: {self.command}") from None
        if line is None:
            raise RuntimeError(f"bot process has exited: {self.command}")
        try:
            return json.loads(line)["choice"]
        except (ValueError, KeyError, TypeError):
            raise RuntimeError(f'expected {{"choice": <index or id>}}, got: {line.strip()[:200]}') from None

    def end(self, result):
        try:
            self._send({"type": "end", **result})
        except RuntimeError:
            pass

    def close(self):
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.process.stdout.close()


def _style(name, about, **weights):
    return type(name.title().replace("_", ""), (GreedyBot,), {"name": name, "weights": weights, "__doc__": about, "__module__": __name__})


Settler = _style("settler", "Spreads out: many settlements and the longest road.", settlement=1.5, longest=1.5, card=0.6, city=0.8, wood=1.4, brick=1.4)
CityBuilder = _style("city_builder", "Lives on wheat and ore: cities first, then cards.", city=1.5, wheat=1.5, ore=1.5, wood=0.8, brick=0.8)
General = _style("general", "Buys cards for the largest army and keeps the robber busy.", card=1.8, army=1.6, block=1.6, sheep=1.1, ore=1.4, wheat=1.3)
Hermit = _style("hermit", "Never trades with rivals, only with the bank.", trade=0.0, harbour=2.0)
Champion = _style("champion", "The balanced player with every weight tuned by playing itself.", wood=1.1, brick=1.2, sheep=0.95,
                  wheat=1.55, ore=1.45, variety=5.0, settlement=1.8, city=0.8, card=1.4, longest=0.87, growth=2.0, patience=0.4)

STYLES = (Settler, CityBuilder, General, Hermit, Champion)
BUILTIN = {b.name: b for b in (RandomBot, GreedyBot, *STYLES, LookaheadBot)}


def _load_class(path):
    path, _, wanted = path.partition(":")
    file = Path(path)
    if not file.is_file():
        raise ValueError(f"no such bot file: {path}")
    spec = importlib.util.spec_from_file_location(f"hexhold_bot_{file.stem}", file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    found = [c for _, c in inspect.getmembers(module, inspect.isclass) if issubclass(c, Bot) and c.__module__ == module.__name__]
    if wanted:
        found = [c for c in found if c.__name__ == wanted]
    if len(found) != 1:
        raise ValueError(f"{path}: expected one Bot subclass" + (f" named {wanted}" if wanted else "; pick one with file.py:ClassName")
                         + f", found {len(found)}")
    return found[0]


def make_bot(spec, seed=None):
    """Build a bot from a command-line spec.

    greedy | greedy@weights.json | my_bot.py | my_bot.py:MyBot | "cmd:node bot.js"
    """
    if spec.startswith("cmd:"):
        return ProcessBot(spec[4:], seed)
    spec, _, weights = spec.partition("@")
    if spec in BUILTIN:
        cls = BUILTIN[spec]
    elif ".py" in spec:
        cls = _load_class(spec)
    else:
        raise ValueError(f"unknown bot {spec!r}; use {', '.join(BUILTIN)}, a .py file, or cmd:<command>")
    if weights:
        if not issubclass(cls, GreedyBot):
            raise ValueError(f"{spec} does not take a weights file")
        return cls(seed, weights=json.loads(Path(weights).read_text()))
    return cls(seed)
