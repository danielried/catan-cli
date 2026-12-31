"""Bots, tournaments, the predictor, the eval bar and the command line."""
import json
import random
import sys

import pytest

from hexhold.bots import BUILTIN, Decision, GreedyBot, make_bot
from hexhold.cli import main
from hexhold.engine import Game
from hexhold.evalbar import Meter, line, percents, quick, shares
from hexhold.match import BotError, load_game, play_match, summarize, tournament
from hexhold.predict import chances
from hexhold.search import Finder, step


def middle(seed=3, turn=30, players=4):
    g, bot = Game(players, seed=seed), GreedyBot(1)
    while g.turn < turn or g.kind != "main":
        step(g, bot)
    return g


def test_every_builtin_bot_finishes_a_game():
    for name in BUILTIN:
        bots = [make_bot(name, 1)] + [make_bot("greedy", i) for i in range(2)]
        if name == "lookahead":
            bots[0].samples = 1
        game, result = play_match(bots, seed=5)
        assert result["points"][result["winner"]] >= 10


def test_planning_beats_luck():
    rows = summarize(["greedy", "random", "random"], tournament(["greedy", "random", "random"], 30, seed=1))["bots"]
    assert rows[0]["win_rate"] > 0.9


def test_a_tournament_repeats_and_rotates_seats():
    a, b = (tournament(["greedy", "settler", "random"], 6, seed=2) for _ in range(2))
    assert a == b and [r["entrants"] for r in a[:3]] == [[0, 1, 2], [1, 2, 0], [2, 0, 1]]


def test_bad_bots_are_reported(tmp_path):
    f = tmp_path / "bad.py"
    f.write_text("from hexhold.bots import Bot\nclass Bad(Bot):\n    def choose(self, view, decision):\n        return 999\n")
    with pytest.raises(BotError, match="999"):
        play_match([make_bot(str(f)), make_bot("random"), make_bot("random")])
    with pytest.raises(ValueError):
        make_bot("nobody")
    w = tmp_path / "w.json"
    w.write_text('{"luck": 3}')
    with pytest.raises(ValueError, match="luck"):
        make_bot(f"greedy@{w}")


def test_bots_in_other_languages(tmp_path):
    f = tmp_path / "bot.py"
    f.write_text("import sys, json\nfor l in sys.stdin:\n    m = json.loads(l)\n    if m['type'] == 'choose':\n"
                 "        assert len(m['view']['board']['hexes']) == 19\n        print(json.dumps({'choice': m['decision']['options'][-1]['id']}), flush=True)\n")
    bots = [make_bot(f"cmd:{sys.executable} {f}"), make_bot("greedy", 1), make_bot("greedy", 2)]
    try:
        _, result = play_match(bots, seed=1)
    finally:
        bots[0].close()
    assert result["winner"] in (1, 2)


def test_a_view_shows_only_your_own_cards():
    g = middle()
    v = g.view(2)
    assert "hand" in v["players"][2] and all("hand" not in p and "cards" not in p for p in v["players"] if p["id"] != 2)


def test_chances_add_up():
    g = middle()
    assert sum(chances(g)) == pytest.approx(1) and min(chances(g)) > 0
    while not g.over:
        step(g, GreedyBot(1))
    assert chances(g)[g.ranking[0]] == 1.0


def test_the_bar_does_not_peek():
    """Swapping a rival's hidden cards must not move the bar."""
    g = middle(turn=40)
    me = g.player
    rival = g.players[(me + 1) % 4]
    rival.cards, rival.fresh = [2, 0, 0, 0, 0], [0] * 5
    g.deck = [1, 1, 1, 0, 0, 2, 3, 4]
    other = g.clone()
    other.players[rival.id].cards = [0, 2, 0, 0, 0]
    other.deck = [0, 0, 0, 0, 1, 2, 3, 4]
    a, b = (quick(x, me, random.Random(1), 400) for x in (g, other))
    assert a == pytest.approx(b, abs=0.03)
    assert abs(chances(g)[rival.id] - chances(other)[rival.id]) > 0.03      # though it would matter


def test_the_bar_follows_a_lead():
    g = middle(turn=40)
    me = g.current
    before = quick(g, me)[me]
    g.players[me].bonus += 4
    assert quick(g, me)[me] > before + 0.1


def test_the_meter_settles():
    m = Meter()
    m.set(middle(), 0)
    m.refine(futures=40)
    assert m.futures == 40 and sum(m.chances) == pytest.approx(1)


def test_shares_fill_the_bar():
    rng = random.Random(1)
    for _ in range(200):
        x = [rng.random() for _ in range(4)]
        v = [a / sum(x) for a in x]
        assert sum(shares(v, 37)) == 37 and sum(percents(v)) == 100
    assert line([0.5, 0.25, 0.25], "abc", 8).startswith("[####==++]")


def test_the_finder_sees_a_win():
    """With 9 points and the cards for a city, building it wins at once."""
    g = middle(turn=40)
    p = g.players[g.current]
    if not p.settlements:
        pytest.skip("no settlement left to improve")
    p.hand = [0, 0, 0, 2, 3]
    p.bonus += 9 - p.points
    g._ask_main()
    f = Finder(1)
    f.look(g, futures=60)
    assert f.lines()[0].option["type"] == "city" and f.lines()[0].chance == 1.0


def test_the_template_and_command_line(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["new-bot", "my_bot.py"]) == 0
    assert main(["new-bot", "my_bot.py"]) == 1
    assert main(["tournament", "--bots", "my_bot.py,greedy,random", "--games", "3", "--jobs", "1", "--csv", "t.csv"]) == 0
    assert len((tmp_path / "t.csv").read_text().splitlines()) == 10
    assert main(["match", "--seed", "3", "--save", "g.json", "-v", "--eval"]) == 0
    out = capsys.readouterr().out
    assert "[#" in out and "Final ranking" in out
    game, data = load_game("g.json")
    assert game.over and data["result"]["winner"] == game.ranking[0]
    assert main(["watch", "--replay", "g.json"]) == 0
    assert "wins with" in capsys.readouterr().out
    assert main(["match", "--bots", "greedy,greedy"]) == 1
    assert json.loads((tmp_path / "g.json").read_text())["version"] == 1


def test_playing_in_plain_text(capsys, monkeypatch):
    answers = iter(["0", "x", "0", "0", "0", "q"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert main(["play", "--plain", "--seed", "1", "--bots", "greedy,random"]) == 130
    out = capsys.readouterr().out
    assert "Enter a number" in out and "You hold" in out and "desert" in out


def test_labels_cover_every_option():
    g, rng = Game(4, seed=2), random.Random(4)
    while not g.over:
        assert all(Decision(g).labels())
        g.apply(rng.randrange(len(g.options)))
