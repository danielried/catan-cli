"""Rules engine: a deterministic state machine that stops whenever a player must choose.

    game = Game(players=4, seed=1)
    while not game.over:
        game.apply(some_index_into(game.options))

``clone()`` is cheap, so a bot can search ahead. ``sample(player)`` clones the game with
everything that player cannot know dealt again, which is what a fair bot should search on.
"""
from __future__ import annotations

import random

from .board import ANY, EDGES, HEX_NODES, NEIGHBOURS, NODE_EDGES, RESOURCES, STEPS, Board

GOAL = 10
BANK = 19
HAND_LIMIT = 7
OFFERS = 3                      # trade offers a player may make in one turn
LONGEST = 1000                  # turns after which a game that goes nowhere is called off
COSTS = {"road": (1, 1, 0, 0, 0), "settlement": (1, 1, 1, 1, 0), "city": (0, 0, 0, 2, 3), "card": (0, 0, 1, 1, 1)}
PIECES = {"road": 15, "settlement": 5, "city": 4}
CARDS = ("knight", "victory", "roads", "plenty", "monopoly")
KNIGHT, VICTORY, ROADS, PLENTY, MONOPOLY = range(5)
DECK = (14, 5, 2, 2, 2)

# Every option there can be. They are shared between games, so treat them as read-only.
ROLL, END, CANCEL, BUY = {"type": "roll"}, {"type": "end"}, {"type": "cancel"}, {"type": "buy_card"}
ACCEPT, DECLINE = {"type": "accept"}, {"type": "decline"}
ROAD = [{"type": "road", "edge": e} for e in range(72)]
SETTLE = [{"type": "settlement", "node": n} for n in range(54)]
CITY = [{"type": "city", "node": n} for n in range(54)]
PLAY = [{"type": "play", "card": c} for c in CARDS]
DISCARD = [{"type": "discard", "resource": r} for r in RESOURCES]
NAME = [{"type": "name", "resource": r} for r in RESOURCES]
TAKE = {(a, b): {"type": "take", "first": RESOURCES[a], "second": RESOURCES[b]} for a in range(5) for b in range(a, 5)}
PARTNER = [{"type": "partner", "player": p} for p in range(4)]
ROBBER = {(h, v): {"type": "robber", "hex": h, "victim": v} for h in range(19) for v in (None, 0, 1, 2, 3)}


def _swap(kind, n, give, m, get):
    return {"type": kind, "give": RESOURCES[give], "give_n": n, "get": RESOURCES[get], "get_n": m}


PAIRS = [(a, b) for a in range(5) for b in range(5) if a != b]
BANK_TRADE = {(n, a, b): _swap("bank", n, a, 1, b) for n in (2, 3, 4) for a, b in PAIRS}
OFFER = {(n, a, m, b): _swap("offer", n, a, m, b) for n, m in ((1, 1), (2, 1), (1, 2)) for a, b in PAIRS}
R = {r: i for i, r in enumerate(RESOURCES)}


class IllegalMove(ValueError):
    pass


def option_id(o):
    """Stable, readable id for an option, e.g. ``road:12`` or ``offer:1:wood:1:ore``."""
    kind = o["type"]
    if kind in ("offer", "bank"):
        return f"{kind}:{o['give_n']}:{o['give']}:{o['get_n']}:{o['get']}"
    if kind == "robber":
        return f"robber:{o['hex']}" + ("" if o["victim"] is None else f":p{o['victim']}")
    return ":".join([kind, *(str(v) for k, v in o.items() if k != "type")])


def road_length(edges, blocked):
    """The longest unbroken chain in a set of edges. ``blocked``: corners where a rival lives."""
    best, used = 0, set()

    def walk(node, length):
        nonlocal best
        if length > best:
            best = length
        if length and node in blocked:
            return
        for e, to in STEPS[node]:
            if e in edges and e not in used:
                used.add(e)
                walk(to, length + 1)
                used.discard(e)
    for n in {n for e in edges for n in EDGES[e]}:
        walk(n, 0)
        if best == len(edges):
            break
    return best


class Player:
    __slots__ = ("id", "hand", "cards", "fresh", "roads", "settlements", "cities", "knights", "rates", "length", "bonus")

    def __init__(self, pid):
        self.id = pid
        self.hand = [0] * 5             # resources, in the order of RESOURCES
        self.cards = [0] * 5            # development cards that may be played, in the order of CARDS
        self.fresh = [0] * 5            # bought this turn
        self.roads, self.settlements, self.cities = set(), [], []
        self.knights = 0
        self.rates = [4] * 5            # what the bank asks for one card
        self.length = 0                 # longest chain of roads
        self.bonus = 0                  # points from longest road and largest army

    def copy(self):
        new = Player.__new__(Player)
        new.id, new.knights, new.length, new.bonus = self.id, self.knights, self.length, self.bonus
        new.hand, new.cards, new.fresh, new.rates = self.hand[:], self.cards[:], self.fresh[:], self.rates[:]
        new.roads, new.settlements, new.cities = set(self.roads), self.settlements[:], self.cities[:]
        return new

    @property
    def shown(self):
        """Points everyone can see."""
        return len(self.settlements) + 2 * len(self.cities) + self.bonus

    @property
    def points(self):
        return self.shown + self.cards[VICTORY] + self.fresh[VICTORY]


class Game:
    def __init__(self, players=4, seed=0, log=True):
        if players not in (3, 4):
            raise ValueError("the game is for 3 or 4 players")
        self.n, self.seed = players, seed
        self.rng = random.Random(seed)
        self.log = [] if log else None
        self.history = []
        self.board = Board(self.rng)
        self.robber = self.board.number.index(0)
        self.deck = [c for c, n in enumerate(DECK) for _ in range(n)]
        self.rng.shuffle(self.deck)
        self.bank = [BANK] * 5
        self.players = [Player(i) for i in range(players)]
        self.town = [None] * 54         # who lives at a corner
        self.level = [0] * 54           # 1 settlement, 2 city
        self.road = [None] * 72
        self.first = self.current = self.rng.randrange(players)
        self.turn = 0                   # 0 while the first settlements are placed
        self.dice = None
        self.rolled = self.played = False
        self.offers = []                # what was offered this turn
        self.offer = None
        self.waiting = []               # players who still have to answer or discard
        self.willing = []
        self.free = 0                   # free roads left from a card
        self.longest = self.army = None
        self.thefts = []                # (thief, victim, resource, the victim's hand before): only those two saw it
        self.over, self.ranking = False, None
        order = [(self.first + i) % players for i in range(players)]
        self.placing = order + order[::-1]
        self.spot = None
        self.player = self.kind = None
        self.options, self.context = [], {}
        self._place()

    # ------------------------------------------------------------ copies
    def clone(self, rng=None):
        new = Game.__new__(Game)
        for k in ("n", "seed", "board", "robber", "first", "current", "turn", "dice", "rolled", "played", "offer", "free", "longest",
                  "army", "over", "ranking", "spot", "player", "kind", "options", "context"):
            setattr(new, k, getattr(self, k))
        for k in ("history", "deck", "bank", "town", "level", "road", "offers", "waiting", "willing", "placing", "thefts"):
            setattr(new, k, getattr(self, k)[:])
        new.players = [p.copy() for p in self.players]
        new.log = None
        if rng is None:
            rng = random.Random()
            rng.setstate(self.rng.getstate())
        new.rng = rng
        return new

    def sample(self, player, rng=None):
        """A copy in which everything ``player`` can't know is dealt again: the deck, rivals'
        development cards and dice to come. Rivals' resources are known to anyone who counts
        cards, except for which card changed hands in a theft between two others."""
        rng = rng or random.Random()
        new = self.clone(random.Random(rng.getrandbits(64)))
        rivals = [p for p in new.players if p.id != player]
        pool = new.deck + [c for p in rivals for pile in (p.cards, p.fresh) for c, k in enumerate(pile) for _ in range(k)]
        for _ in range(8):
            rng.shuffle(pool)
            at = 0
            for p in rivals:
                for name in ("cards", "fresh"):
                    size = sum(getattr(p, name))
                    pile = [0] * 5
                    for c in pool[at:at + size]:
                        pile[c] += 1
                    at += size
                    setattr(p, name, pile)
            if all(p.points < GOAL for p in rivals):        # or that rival would have won already
                break
        new.deck = pool[at:]
        for thief, victim, was, hand in new.thefts[-8:]:
            if player in (thief, victim):
                continue
            now = rng.choices(range(5), hand)[0]
            a, b = new.players[thief].hand, new.players[victim].hand
            if now != was and a[was] > new._promised(thief, was) and b[now] > new._promised(victim, now):
                a[was] -= 1
                b[was] += 1
                b[now] -= 1
                a[now] += 1
        if new.player != player:        # the one to move may hold other cards now, so ask again
            {"main": new._ask_main, "roll": new._ask_roll, "discard": new._ask_discard}.get(new.kind, lambda: None)()
        return new

    def _promised(self, pid, r):
        """Cards a player must hold because they are on the table in the current offer."""
        o = self.offer
        if o is None:
            return 0
        if pid == self.current:
            return o["give_n"] if o["give"] == RESOURCES[r] else 0
        return o["get_n"] if (pid in self.willing or pid == self.player) and o["get"] == RESOURCES[r] else 0

    # ------------------------------------------------------------ small helpers
    def _note(self, event, player=None, **facts):
        if self.log is not None:
            self.log.append({"event": event, "player": player, "turn": self.turn, **facts})

    def _ask(self, player, kind, options, **context):
        self.player, self.kind, self.options, self.context = player, kind, options, context

    def _pay(self, p, cost):
        for r, n in enumerate(cost):
            p.hand[r] -= n
            self.bank[r] += n

    def _free_corner(self, n):
        return self.town[n] is None and all(self.town[m] is None for m in NEIGHBOURS[n])

    def _open_edges(self, pid):
        """Edges where this player may build a road."""
        out = set()
        for e in self.players[pid].roads:
            for n in EDGES[e]:
                if self.town[n] in (None, pid):
                    out.update(x for x in NODE_EDGES[n] if self.road[x] is None)
        return sorted(out)

    def _open_corners(self, p):
        return sorted({n for e in p.roads for n in EDGES[e] if self._free_corner(n)})

    # ------------------------------------------------------------ the first settlements
    def _place(self):
        if not self.placing:
            self.current = self.first
            self.turn = 1
            self._note("turn", self.current)
            self._ask_roll()
        elif self.spot is None:
            self.current = self.placing[0]
            self._ask(self.current, "place_settlement", [SETTLE[n] for n in range(54) if self._free_corner(n)])
        else:
            self._ask(self.current, "place_road", [ROAD[e] for e in NODE_EDGES[self.spot] if self.road[e] is None])

    # ------------------------------------------------------------ building
    def _build_road(self, pid, e):
        p = self.players[pid]
        self.road[e] = pid
        p.roads.add(e)
        self._note("road", pid, edge=e)
        self._measure(p)

    def _measure(self, p):
        p.length = road_length(p.roads, {n for n in range(54) if self.town[n] not in (None, p.id)})
        best = max(q.length for q in self.players)
        holder = self.longest
        if best < 5:
            new = None
        elif holder is not None and self.players[holder].length == best:
            new = holder
        else:
            lead = [q.id for q in self.players if q.length == best]
            new = lead[0] if len(lead) == 1 else None
        if new != holder:
            if holder is not None:
                self.players[holder].bonus -= 2
            if new is not None:
                self.players[new].bonus += 2
            self.longest = new
            self._note("longest_road", new, length=best, lost=holder)

    def _build_settlement(self, pid, n):
        p = self.players[pid]
        self.town[n], self.level[n] = pid, 1
        p.settlements.append(n)
        kind = self.board.harbour_at.get(n)
        if kind == ANY:
            p.rates = [min(3, x) for x in p.rates]
        elif kind is not None:
            p.rates[kind] = 2
        self._note("settlement", pid, node=n)
        for rival in {self.road[e] for e in NODE_EDGES[n]} - {None, pid}:       # it may cut a road in two
            self._measure(self.players[rival])

    # ------------------------------------------------------------ a turn
    def _playable(self, p):
        """Development cards that may be played now."""
        if self.played:
            return []
        out = [c for c in (KNIGHT, PLENTY, MONOPOLY) if p.cards[c]]
        if PLENTY in out and not any(self.bank):
            out.remove(PLENTY)
        if p.cards[ROADS] and len(p.roads) < PIECES["road"] and self._open_edges(p.id):
            out.append(ROADS)
        return [PLAY[c] for c in out]

    def _ask_roll(self):
        self._ask(self.current, "roll", [ROLL] + self._playable(self.players[self.current]))

    def _ask_main(self):
        p = self.players[self.current]
        hand, out = p.hand, []
        w, b, s, g, o = hand
        if g >= 2 and o >= 3 and len(p.cities) < PIECES["city"]:
            out += [CITY[n] for n in p.settlements]
        if w and b:
            if s and g and len(p.settlements) < PIECES["settlement"]:
                out += [SETTLE[n] for n in self._open_corners(p)]
            if len(p.roads) < PIECES["road"]:
                out += [ROAD[e] for e in self._open_edges(p.id)]
        if s and g and o and self.deck:
            out.append(BUY)
        out += self._playable(p)
        for a in range(5):
            if hand[a] >= p.rates[a]:
                out += [BANK_TRADE[p.rates[a], a, x] for x in range(5) if x != a and self.bank[x]]
        if len(self.offers) < OFFERS and any(q.id != p.id and any(q.hand) for q in self.players):
            for (n, a, m, x), option in OFFER.items():
                if hand[a] >= n and option not in self.offers:
                    out.append(option)
        out.append(END)
        self._ask(p.id, "main", out)

    def _resume(self):
        """Back to the player whose turn it is, before or after the roll."""
        if self.players[self.current].points >= GOAL:
            return self._finish(self.current)
        if self.rolled:
            self._ask_main()
        else:
            self._ask_roll()

    def _ask_robber(self):
        me, out = self.current, []
        for h in range(19):
            if h == self.robber:
                continue
            victims = sorted({self.town[n] for n in HEX_NODES[h]} - {None, me})
            victims = [v for v in victims if any(self.players[v].hand)]
            out += [ROBBER[h, v] for v in victims or (None,)]
        self._ask(me, "robber", out)

    def _ask_discard(self):
        if not self.waiting:
            return self._ask_robber()
        pid, left = self.waiting[0]
        self._ask(pid, "discard", [DISCARD[r] for r in range(5) if self.players[pid].hand[r]], left=left)

    def _ask_free_road(self):
        p = self.players[self.current]
        edges = self._open_edges(p.id) if self.free and len(p.roads) < PIECES["road"] else []
        if not edges or p.points >= GOAL:
            self.free = 0
            return self._resume()
        self._ask(p.id, "free_road", [ROAD[e] for e in edges], left=self.free)

    def _ask_answer(self):
        """Ask the others about the offer. Whoever can't pay is passed over."""
        o = self.offer
        while self.waiting:
            pid = self.waiting[0]
            if self.players[pid].hand[R[o["get"]]] >= o["get_n"]:
                return self._ask(pid, "answer", [ACCEPT, DECLINE], offer=o, by=self.current)
            self.waiting.pop(0)
            self._note("decline", pid)
        if self.willing:
            return self._ask(self.current, "partner", [PARTNER[q] for q in self.willing] + [CANCEL], offer=o)
        self.offer = None
        self._resume()

    def _roll(self):
        a, b = self.rng.randrange(1, 7), self.rng.randrange(1, 7)
        self.dice, self.rolled = (a, b), True
        total = a + b
        self._note("roll", self.current, dice=self.dice)
        if total == 7:
            order = [(self.current + i) % self.n for i in range(self.n)]
            self.waiting = [(p, sum(self.players[p].hand) // 2) for p in order if sum(self.players[p].hand) > HAND_LIMIT]
            return self._ask_discard()
        gains = [[0] * 5 for _ in self.players]
        for h in self.board.rolls[total]:
            if h != self.robber:
                r = self.board.terrain[h]
                for n in HEX_NODES[h]:
                    if self.town[n] is not None:
                        gains[self.town[n]][r] += self.level[n]
        for r in range(5):
            due = [p for p in range(self.n) if gains[p][r]]
            if sum(gains[p][r] for p in due) > self.bank[r]:        # too few left: only a single taker gets the rest
                left = self.bank[r] if len(due) == 1 else 0
                for p in due:
                    gains[p][r] = left
        for p, got in zip(self.players, gains):
            if any(got):
                self._gain(p, got)
        self._ask_main()

    def _gain(self, p, got):
        for r, k in enumerate(got):
            p.hand[r] += k
            self.bank[r] -= k
        self._note("gain", p.id, cards=list(got))

    def _next_turn(self):
        p = self.players[self.current]
        for c in range(5):
            p.cards[c] += p.fresh[c]
            p.fresh[c] = 0
        self.current = (self.current + 1) % self.n
        self.turn += 1
        self.rolled = self.played = False
        self.dice, self.offers = None, []
        if self.turn > LONGEST:
            best = max(self.players, key=lambda q: (q.points, sum(q.hand)))
            return self._finish(best.id)
        self._note("turn", self.current)
        self._resume()

    def _finish(self, winner):
        self.over = True
        rest = sorted((p for p in self.players if p.id != winner), key=lambda p: (-p.points, (p.id - self.first) % self.n))
        self.ranking = [winner] + [p.id for p in rest]
        self._ask(None, None, [])
        self._note("game_over", winner, points=[p.points for p in self.players])

    # ------------------------------------------------------------ the one way to change anything
    def apply(self, choice):
        """Take an option: its index, or its id string."""
        if self.over:
            raise IllegalMove("the game is over")
        if isinstance(choice, str):
            ids = [option_id(o) for o in self.options]
            if choice not in ids:
                raise IllegalMove(f"{choice!r} is not an option for {self.kind!r}")
            choice = ids.index(choice)
        if isinstance(choice, bool) or not isinstance(choice, int) or not 0 <= choice < len(self.options):
            raise IllegalMove(f"{choice!r} is not one of the {len(self.options)} options for {self.kind!r}")
        self.history.append(choice)
        o = self.options[choice]
        getattr(self, "_do_" + o["type"])(o)

    def _do_settlement(self, o):
        n, me = o["node"], self.current
        p = self.players[me]
        if self.kind == "place_settlement":
            self.spot = n
            self._build_settlement(me, n)
            if len(p.settlements) == 2:
                got = [0] * 5
                for _, r, _ in self.board.yields[n]:
                    got[r] += 1
                self._gain(p, got)
            return self._place()
        self._pay(p, COSTS["settlement"])
        self._build_settlement(me, n)
        self._resume()

    def _do_road(self, o):
        p = self.players[self.current]
        if self.kind == "main":
            self._pay(p, COSTS["road"])
        self._build_road(p.id, o["edge"])
        if self.kind == "place_road":
            self.placing.pop(0)
            self.spot = None
            self._place()
        elif self.kind == "free_road":
            self.free -= 1
            self._ask_free_road()
        else:
            self._resume()

    def _do_city(self, o):
        p, n = self.players[self.current], o["node"]
        self._pay(p, COSTS["city"])
        p.settlements.remove(n)
        p.cities.append(n)
        self.level[n] = 2
        self._note("city", p.id, node=n)
        self._resume()

    def _do_buy_card(self, o):
        p = self.players[self.current]
        self._pay(p, COSTS["card"])
        c = self.deck.pop()
        p.fresh[c] += 1
        self._note("buy_card", p.id, card=CARDS[c])
        self._resume()

    def _do_play(self, o):
        p, c = self.players[self.current], CARDS.index(o["card"])
        p.cards[c] -= 1
        self.played = True
        self._note("play", p.id, card=o["card"])
        if c == KNIGHT:
            p.knights += 1
            holder = self.army
            if holder != p.id and p.knights >= 3 and (holder is None or p.knights > self.players[holder].knights):
                if holder is not None:
                    self.players[holder].bonus -= 2
                p.bonus += 2
                self.army = p.id
                self._note("largest_army", p.id, knights=p.knights, lost=holder)
                if p.points >= GOAL:
                    return self._finish(p.id)
            self._ask_robber()
        elif c == ROADS:
            self.free = 2
            self._ask_free_road()
        elif c == PLENTY:
            self._ask(p.id, "plenty", [x for (a, b), x in TAKE.items() if self.bank[a] and self.bank[b] and (a != b or self.bank[a] > 1)]
                      or [NAME[r] for r in range(5) if self.bank[r]])
        else:
            self._ask(p.id, "monopoly", NAME)

    def _do_take(self, o):
        got = [0] * 5
        got[R[o["first"]]] += 1
        got[R[o["second"]]] += 1
        self._gain(self.players[self.current], got)
        self._resume()

    def _do_name(self, o):
        p, r = self.players[self.current], R[o["resource"]]
        if self.kind == "plenty":               # the bank has a single card left
            self._gain(p, [int(i == r) for i in range(5)])
            return self._resume()
        total = 0
        for q in self.players:
            if q is not p:
                total += q.hand[r]
                q.hand[r] = 0
        p.hand[r] += total
        self.thefts = []                        # who held what is common knowledge again, near enough
        self._note("monopoly", p.id, resource=o["resource"], n=total)
        self._resume()

    def _do_roll(self, o):
        self._roll()

    def _do_discard(self, o):
        pid, left = self.waiting[0]
        r = R[o["resource"]]
        self.players[pid].hand[r] -= 1
        self.bank[r] += 1
        self._note("discard", pid, resource=o["resource"])
        self.waiting[0] = (pid, left - 1)
        if left == 1:
            self.waiting.pop(0)
        self._ask_discard()

    def _do_robber(self, o):
        me, v = self.players[self.current], o["victim"]
        self.robber = o["hex"]
        self._note("robber", me.id, hex=o["hex"], victim=v)
        if v is not None:
            hand = self.players[v].hand
            r = self.rng.choices(range(5), hand)[0]
            self.thefts.append((me.id, v, r, tuple(hand)))
            hand[r] -= 1
            me.hand[r] += 1
            self._note("steal", me.id, victim=v, resource=RESOURCES[r])
        self._resume()

    def _do_bank(self, o):
        p, a, b = self.players[self.current], R[o["give"]], R[o["get"]]
        p.hand[a] -= o["give_n"]
        self.bank[a] += o["give_n"]
        p.hand[b] += 1
        self.bank[b] -= 1
        self._note("bank", p.id, **{k: o[k] for k in ("give", "give_n", "get", "get_n")})
        self._ask_main()

    def _do_offer(self, o):
        self.offers.append(o)
        self.offer, self.willing = o, []
        self.waiting = [(self.current + i) % self.n for i in range(1, self.n)]
        self._note("offer", self.current, **{k: o[k] for k in ("give", "give_n", "get", "get_n")})
        self._ask_answer()

    def _do_accept(self, o):
        self.willing.append(self.waiting.pop(0))
        self._note("accept", self.willing[-1])
        self._ask_answer()

    def _do_decline(self, o):
        self._note("decline", self.waiting.pop(0))
        self._ask_answer()

    def _do_partner(self, o):
        t, p, q = self.offer, self.players[self.current], self.players[o["player"]]
        a, b = R[t["give"]], R[t["get"]]
        p.hand[a] -= t["give_n"]
        q.hand[a] += t["give_n"]
        q.hand[b] -= t["get_n"]
        p.hand[b] += t["get_n"]
        self._note("trade", p.id, partner=q.id, **{k: t[k] for k in ("give", "give_n", "get", "get_n")})
        self.offer = None
        self._resume()

    def _do_cancel(self, o):
        self._note("cancel", self.current)
        self.offer = None
        self._resume()

    def _do_end(self, o):
        self._next_turn()

    # ------------------------------------------------------------ what one player may know
    def view(self, you):
        players = []
        for p in self.players:
            seen = {"id": p.id, "points": p.shown, "hand_size": sum(p.hand), "card_count": sum(p.cards) + sum(p.fresh), "knights": p.knights,
                    "road_length": p.length, "roads": sorted(p.roads), "settlements": p.settlements[:], "cities": p.cities[:],
                    "rates": p.rates[:]}
            if p.id == you:
                seen.update(hand=p.hand[:], cards=p.cards[:], fresh=p.fresh[:], total=p.points)
            players.append(seen)
        return {"you": you, "turn": self.turn, "current": self.current, "first": self.first, "dice": self.dice, "rolled": self.rolled,
                "robber": self.robber, "town": self.town[:], "level": self.level[:], "road": self.road[:], "bank": self.bank[:],
                "deck_size": len(self.deck), "longest": self.longest, "army": self.army, "played": self.played,
                "offers_left": OFFERS - len(self.offers), "board": self.board, "players": players}
