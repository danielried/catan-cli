"""The rules, one at a time and then under random play."""
import random

import pytest

from hexhold.board import ANY, COAST, EDGES, HEX_NEIGHBOURS, HEX_NODES, NEIGHBOURS, NODE_EDGES, NODE_HEXES, Board
from hexhold.engine import BANK, CARDS, DECK, KNIGHT, MONOPOLY, PLENTY, ROADS, VICTORY, Game, IllegalMove, option_id, road_length


def started(players=4, seed=1):
    """A game after the first settlements, at the first roll."""
    g = Game(players, seed=seed)
    while g.turn == 0:
        g.apply(0)
    return g


def give(g, pid, *hand):
    p = g.players[pid]
    for r in range(5):
        g.bank[r] += p.hand[r] - hand[r]
        p.hand[r] = hand[r]


def main_phase(g, dice=None):
    """Skip the roll of the current player."""
    g.rolled, g.dice = True, dice or (1, 1)
    g._ask_main()


def ids(g):
    return [option_id(o) for o in g.options]


def test_the_island_has_the_right_shape():
    assert len(EDGES) == 72 and len(COAST) == 30 and len(NEIGHBOURS) == 54
    assert sorted(map(len, NODE_HEXES)).count(3) == 24
    for seed in range(30):
        b = Board(random.Random(seed))
        assert sorted(b.number) == [0, 2, 3, 3, 4, 4, 5, 5, 6, 6, 8, 8, 9, 9, 10, 10, 11, 11, 12]
        assert len(b.harbours) == 9 and len(b.harbour_at) == 18
        hot = [h for h in range(19) if b.number[h] in (6, 8)]
        assert not any(b2 in HEX_NEIGHBOURS[a] for a in hot for b2 in hot)


def test_the_first_settlements_go_round_and_back():
    g = Game(3, seed=5)
    order = []
    while g.turn == 0:
        if g.kind == "place_settlement":
            order.append(g.player)
        g.apply(0)
    f = g.first
    ring = [f, (f + 1) % 3, (f + 2) % 3]
    assert order == ring + ring[::-1] and g.player == f and g.kind == "roll"
    for p in g.players:
        assert len(p.settlements) == len(p.roads) == 2
        assert sum(p.hand) == len(g.board.yields[p.settlements[1]])


def test_settlements_keep_their_distance_and_need_a_road():
    g = started()
    p = g.players[g.current]
    give(g, p.id, 5, 5, 5, 5, 0)
    main_phase(g)
    for o in g.options:
        if o["type"] == "settlement":
            assert all(g.town[m] is None for m in NEIGHBOURS[o["node"]]) and any(e in p.roads for e in NODE_EDGES[o["node"]])


def test_production_and_the_robber():
    g = started()
    n = next(n for n in g.board.rolls if any(g.town[c] is not None for h in g.board.rolls[n] for c in HEX_NODES[h]))
    for blocked in (False, True):
        due = [[0] * 5 for _ in g.players]
        if blocked:
            g.robber = next(h for h in g.board.rolls[n] if any(g.town[c] is not None for c in HEX_NODES[h]))
        for h in g.board.rolls[n]:
            for c in HEX_NODES[h]:
                if g.town[c] is not None and h != g.robber:
                    due[g.town[c]][g.board.terrain[h]] += 1
        before = [p.hand[:] for p in g.players]

        class Dice:
            values = [n // 2, n - n // 2]

            def randrange(self, *_):
                return self.values.pop(0)
        Dice.values = [n // 2, n - n // 2]
        g.rng = Dice()
        g._roll()
        assert [[a - b for a, b in zip(p.hand, old)] for p, old in zip(g.players, before)] == due


def test_an_empty_bank_pays_nobody_when_two_are_due():
    g = started()
    h = next(h for h in range(19) if g.board.number[h] and h != g.robber)
    r, corners = g.board.terrain[h], HEX_NODES[h]
    g.town = [None] * 54
    g.board.rolls[g.board.number[h]] = (h,)
    g.town[corners[0]], g.town[corners[2]] = 0, 1
    g.level[corners[0]] = 2
    g.level[corners[2]] = 1

    def roll(left):
        for p in g.players:
            p.hand[r] = 0
        g.bank[r] = left
        n = g.board.number[h]
        a = max(1, n - 6)
        g.rng = type("Dice", (), {"values": [a, n - a], "randrange": lambda self, *_: self.values.pop(0)})()
        g._roll()
        return g.players[0].hand[r], g.players[1].hand[r]
    assert roll(3) == (2, 1)
    assert roll(2) == (0, 0)
    g.town[corners[2]] = None
    assert roll(1) == (1, 0)


def test_a_seven_makes_big_hands_discard_half():
    g = started()
    a, b = g.current, (g.current + 1) % 4
    give(g, a, 9, 0, 0, 0, 0)
    give(g, b, 0, 4, 3, 0, 0)
    g.rng = type("Dice", (), {"values": [3, 4], "randrange": lambda self, *_: self.values.pop(0)})()
    g._roll()
    assert (g.player, g.kind, g.context) == (a, "discard", {"left": 4})
    for _ in range(4):
        g.apply(0)
    assert g.players[a].hand[0] == 5 and g.kind == "robber" and g.player == a       # 7 cards are safe
    assert all(o["hex"] != g.robber for o in g.options)


def test_stealing_takes_one_card():
    g = started()
    v = (g.current + 1) % 4
    give(g, v, 0, 0, 2, 0, 0)
    before = sum(g.players[g.current].hand)
    g._ask_robber()
    g.apply(next(i for i, o in enumerate(g.options) if o["victim"] == v))
    assert sum(g.players[v].hand) == 1 and sum(g.players[g.current].hand) == before + 1


def test_road_length_and_a_rival_in_the_middle():
    ring = {e for e, (a, b) in enumerate(EDGES) if a in HEX_NODES[9] and b in HEX_NODES[9]}
    assert road_length(ring, set()) == 6
    path = sorted(ring)[:1]
    a, b = EDGES[path[0]]
    while len(path) < 5:
        e = next(e for e in ring if e not in path and b in EDGES[e])
        path.append(e)
        b = sum(EDGES[e]) - b
    assert road_length(set(path), set()) == 5
    middle = next(n for n in EDGES[path[2]] if n in EDGES[path[1]])
    assert road_length(set(path), {middle}) == 3
    assert road_length(set(path), {a, b}) == 5      # living at the ends does not matter


def test_longest_road_moves_only_when_beaten():
    g = started()
    p, q = g.players[0], g.players[1]
    p.length = q.length = 0
    real, wanted = road_length, {}
    import hexhold.engine as E
    E.road_length = lambda edges, blocked: wanted[len(blocked) and current[0]]
    current = [0]
    try:
        for who, length, holder in ((0, 4, None), (0, 5, 0), (1, 5, 0), (1, 6, 1), (0, 6, 1), (1, 4, 0)):
            current[0] = who
            wanted[who] = length
            g._measure(g.players[who])
            assert g.longest == holder
    finally:
        E.road_length = real
    assert p.bonus == 2 and q.bonus == 0


def test_largest_army_needs_three_and_then_more():
    g = started()
    p, q = g.players[g.current], g.players[(g.current + 1) % 4]
    p.knights, p.cards[KNIGHT] = 2, 1
    g._ask_roll()
    g.apply("play:knight")
    assert g.army == p.id and p.bonus == 2 and g.kind == "robber"
    q.knights, q.cards[KNIGHT] = 2, 2
    g.current, g.played = q.id, False
    g._ask_roll()
    g.apply("play:knight")
    assert g.army == p.id
    g.played = False
    g._ask_roll()
    g.apply("play:knight")
    assert g.army == q.id and (p.bonus, q.bonus) == (0, 2)


def test_a_new_card_waits_a_turn_and_only_one_is_played():
    g = started()
    p = g.players[g.current]
    give(g, p.id, 0, 0, 1, 1, 1)
    g.deck.append(KNIGHT)
    main_phase(g)
    g.apply("buy_card")
    assert p.fresh[KNIGHT] == 1 and "play:knight" not in ids(g)
    p.cards[KNIGHT] = 2
    main_phase(g)
    g.apply("play:knight")
    g.apply(0)
    assert "play:knight" not in ids(g)
    g.apply("end")
    assert p.cards[KNIGHT] == 2 and p.fresh[KNIGHT] == 0


def test_the_other_cards():
    g = started()
    p = g.players[g.current]
    for q in g.players:
        give(g, q.id, 0, 0, 0, 2, 0)
    p.cards[MONOPOLY] = p.cards[PLENTY] = p.cards[ROADS] = 1
    main_phase(g)
    g.apply("play:monopoly")
    g.apply("name:wheat")
    assert p.hand == [0, 0, 0, 8, 0] and all(q.hand[3] == 0 for q in g.players if q is not p)
    g.played = False
    main_phase(g)
    g.apply("play:plenty")
    g.apply("take:ore:ore")
    assert p.hand[4] == 2
    g.played = False
    main_phase(g)
    g.apply("play:roads")
    g.apply(0)
    assert g.kind == "free_road" and g.context["left"] == 1
    g.apply(0)
    assert g.kind == "main" and len(p.roads) == 4 and p.hand[:2] == [0, 0]


def test_trades():
    g = started()
    a, b, c, d = [(g.current + i) % 4 for i in range(4)]
    give(g, a, 4, 0, 0, 0, 0)
    give(g, b, 0, 1, 0, 0, 0)
    give(g, c, 0, 0, 1, 0, 0)
    give(g, d, 0, 2, 0, 0, 0)
    g.players[a].rates = [4] * 5
    main_phase(g)
    g.apply("offer:1:wood:1:brick")
    assert g.player == b and g.kind == "answer"
    g.apply("accept")
    assert g.player == d            # c has no brick and is passed over
    g.apply("accept")
    assert g.kind == "partner" and ids(g) == [f"partner:{x}" for x in g.willing] + ["cancel"]
    g.apply(f"partner:{d}")
    assert g.players[a].hand == [3, 1, 0, 0, 0] and g.players[d].hand == [1, 1, 0, 0, 0]
    assert "offer:1:wood:1:brick" not in ids(g) and not any(x.startswith("bank") for x in ids(g))
    g.players[a].rates[0] = 3
    main_phase(g)
    g.apply("bank:3:wood:1:ore")
    assert g.players[a].hand == [0, 1, 0, 0, 1]


def test_harbours_change_the_rates():
    g = Game(4, seed=3)
    for n, kind in g.board.harbour_at.items():
        p = g.players[0]
        p.rates = [4] * 5
        g._build_settlement(0, n)
        assert p.rates == ([3] * 5 if kind == ANY else [2 if r == kind else 4 for r in range(5)])


def test_ten_points_win_on_your_own_turn():
    g = started()
    p = g.players[g.current]
    p.cards[VICTORY] = 7            # 9 with two settlements
    g.deck.append(VICTORY)
    give(g, p.id, 0, 0, 1, 1, 1)
    main_phase(g)
    g.apply("buy_card")
    assert g.over and g.ranking[0] == p.id
    with pytest.raises(IllegalMove):
        g.apply(0)


def test_random_games_keep_the_books():
    for seed in range(12):
        g, rng = Game(3 + seed % 2, seed=seed), random.Random(seed)
        while not g.over:
            assert g.options and len(set(ids(g))) == len(g.options)
            g.apply(rng.randrange(len(g.options)))
            for r in range(5):
                assert g.bank[r] >= 0 and g.bank[r] + sum(p.hand[r] for p in g.players) == BANK
            for p in g.players:
                assert min(p.hand) >= 0 and len(p.roads) <= 15 and len(p.settlements) <= 5 and len(p.cities) <= 4
        assert max(p.points for p in g.players) == g.players[g.ranking[0]].points >= 10


def test_replays_and_clones_are_exact():
    g, rng = Game(4, seed=8), random.Random(1)
    for _ in range(300):
        g.apply(rng.randrange(len(g.options)))
    copy = g.clone()
    again = Game(4, seed=8)
    for c in g.history:
        again.apply(c)
    for _ in range(200):
        i = rng.randrange(len(g.options))
        for x in (g, copy, again):
            x.apply(i)
        assert ids(g) == ids(copy) == ids(again)
    assert [p.hand for p in g.players] == [p.hand for p in copy.players] == [p.hand for p in again.players]


def test_a_sample_hides_what_a_player_cannot_know():
    g, rng = Game(4, seed=8), random.Random(1)
    while not (g.kind == "main" and sum(sum(p.cards) for p in g.players) >= 4 and g.thefts):
        g.apply(rng.randrange(len(g.options)))
    me, piles = g.player, set()
    for i in range(40):
        s = g.sample(me, random.Random(i))
        assert s.players[me].cards == g.players[me].cards and s.players[me].hand == g.players[me].hand
        assert ids(s) == ids(g)
        assert [sum(p.hand) for p in s.players] == [sum(p.hand) for p in g.players]
        assert [sum(p.cards) + sum(p.fresh) for p in s.players] == [sum(p.cards) + sum(p.fresh) for p in g.players]
        total = s.deck + [c for p in s.players for pile in (p.cards, p.fresh) for c in range(5) for _ in range(pile[c])]
        assert len(total) + sum(e["event"] == "play" for e in g.log) == sum(DECK)
        piles.add(tuple(tuple(p.cards) for p in s.players))
    assert len(piles) > 3 and len(CARDS) == 5


def test_a_sample_keeps_what_is_on_offer():
    """A theft that is dealt again must not take the very card a rival is offering."""
    g = started()
    a, b, c, d = [(g.current + i) % 4 for i in range(4)]
    give(g, a, 1, 0, 0, 0, 0)
    give(g, b, 0, 1, 0, 0, 0)
    give(g, c, 0, 0, 0, 3, 0)
    give(g, d, 0, 1, 0, 0, 0)
    g.thefts = [(a, c, 0, (1, 0, 0, 3, 0)), (b, c, 1, (0, 1, 0, 3, 0))]
    main_phase(g)
    g.apply("offer:1:wood:1:brick")
    g.apply("accept")
    assert g.player == d
    for i in range(40):
        s = g.sample(d, random.Random(i))
        s.apply("accept")
        s.apply(f"partner:{b}")
        assert all(min(p.hand) >= 0 for p in s.players)


def test_a_sample_from_any_seat_can_be_played_on():
    """Whoever is to move, no deal may leave them options they can't pay for."""
    from hexhold.bots import Champion
    from hexhold.search import step
    bot, looked = Champion(1), 0
    for seed in range(6):
        g, rng = Game(3 + seed % 2, seed=seed), random.Random(seed)
        while not g.over:
            if g.thefts and g.kind in ("roll", "main", "answer", "partner", "discard"):
                for seat in range(g.n):
                    s = g.sample(seat, rng)
                    if seat == g.player:
                        assert ids(s) == ids(g)         # win chances rely on the same numbering
                    for _ in range(3):
                        if s.over:
                            break
                        s.apply(rng.randrange(len(s.options)))
                        assert all(min(p.hand + p.cards) >= 0 for p in s.players), (seed, g.turn, g.kind, seat)
                    looked += 1
            step(g, bot)
    assert looked > 1000
