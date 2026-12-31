"""Drive the full-screen interface the way a person would."""
import asyncio

import pytest

pytest.importorskip("textual")

from hexhold.bots import Champion
from hexhold.engine import Game
from hexhold.match import play_match, make_bot, save_game
from hexhold.search import step
from hexhold.tui import table
from hexhold.tui.app import HexholdApp, Setup, Table, place_of, seat_names
from hexhold.tui.dialogs import GameOver, Help, turning_points


def drive(config, script, size=(120, 30)):
    async def go():
        app = HexholdApp(config)
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            return await script(app, pilot)
    return asyncio.run(go())


def config(**kw):
    return {"specs": ["you", "greedy", "random"], "seed": 4, "speed": 5, "hint_seconds": 0.2, "eval_seconds": 0.1, **kw}


async def until(pilot, test, tries=900):
    for _ in range(tries):
        if test():
            return
        await pilot.pause(0.02)
    raise AssertionError("timed out waiting")


async def my_choice(app, pilot, kind=None):
    await until(pilot, lambda: isinstance(app.screen, Table) and app.screen.decision and (kind is None or app.screen.decision.kind == kind))
    return app.screen


def kind_index(s, kind):
    return next(i for i, o in enumerate(s.decision.options) if o["type"] == kind)


async def reach_main(app, pilot):
    """Place both settlements and roll."""
    while True:
        s = await my_choice(app, pilot)
        if s.decision.kind == "main":
            return s
        now = s.decision
        s.send(0)
        await until(pilot, lambda: s.decision is not now)


def test_the_island_draws_at_every_size():
    g, bot = Game(4, seed=2), Champion(1)
    while g.turn < 40:
        step(g, bot)
    for size in ((62, 20), (80, 25), (120, 45)):
        s = table.shape(*size)
        text = table.island(g.view(0), s, {("node", 1): "1", ("edge", 3): "2", ("hex", 4): ""}, ("node", 1), ("edge", 3))
        lines = text.plain.split("\n")
        assert len(lines) == s.height and all(len(x) == s.width for x in lines)
        assert "ROBBER" in text.plain and len(set(s.cell)) == 54
    assert s.pitch > table.shape(80, 25).pitch


def test_the_bar_is_split_by_the_chances():
    bar = table.eval_bar([0.5, 0.3, 0.2, 0.0], 20, seat=0)
    assert bar.plain.count("\n") == 19 and "50%" in bar.plain and "30%" in bar.plain
    assert bar.plain.index("50%") > bar.plain.index("30%")          # your own colour is at the bottom
    assert table.flat_bar([0.5, 0.5], 20).cell_len == 20


def test_place_by_number_and_by_mouse():
    async def script(app, pilot):
        s = await my_choice(app, pilot, "place_settlement")
        assert len(s.evals) and s.query_one("#gauge").display
        pips = s.game.board.pips
        first = s.decision.options[s.items[0].index]["node"]
        assert pips[first] == max(pips[o["node"]] for o in s.decision.options)
        node = s.decision.options[s.items[5].index]["node"]
        await pilot.click("#board", offset=s.island().cell[node])
        s = await my_choice(app, pilot, "place_road")
        assert s.game.town[node] == 0
        await pilot.press("1")
        await until(pilot, lambda: s.game.players[0].roads)
    drive(config(), script)


def test_roll_trade_menu_undo_and_log():
    async def script(app, pilot):
        s = await reach_main(app, pilot)
        assert s.game.dice
        if any(o["type"] == "offer" for o in s.decision.options):
            assert any(x.menu == "offer" for x in s.items)
            await pilot.press("t")
            assert s.menu == "offer" and all(s.decision.options[x.index]["type"] == "offer" for x in s.items)
            await pilot.press("escape")
            assert s.menu is None
        before = len(s.game.history)
        await pilot.press("u")
        await until(pilot, lambda: s.decision and len(s.game.history) < before)
        assert max(s.evals, default=0) <= len(s.game.history)
        await pilot.press("l")
        assert s.query_one("#log").display and not s.query_one("#actions").display
    drive(config(), script)


def test_win_chances_and_the_bar_can_be_switched():
    async def script(app, pilot):
        s = await reach_main(app, pilot)
        await pilot.press("h")
        await until(pilot, lambda: s.found and not s.counting)
        assert [x.chance for x in s.found] == sorted((x.chance for x in s.found), reverse=True)
        assert s.items[0].index == s.found[0].index
        await pilot.press("v")
        assert not s.query_one("#gauge").display
        await pilot.press("v")
        assert s.query_one("#gauge").display
    drive(config(), script)


def test_a_rivals_hidden_cards_stay_hidden():
    async def script(app, pilot):
        s = await reach_main(app, pilot)
        g = s.game
        g.players[1].cards[1] = 3
        s.draw()
        assert "total" not in s.view["players"][1] and "hand" not in s.view["players"][1]
    drive(config(), script)


def test_watch_to_the_end_and_step_back():
    async def script(app, pilot):
        await until(pilot, lambda: isinstance(app.screen, GameOver), tries=6000)
        t = app.screen_stack[-2]
        assert t.game.over and max(t.evals[max(t.evals)]) == 1.0 and len(t.evals) > 10
        await pilot.press("escape")
        await until(pilot, lambda: app.screen is t and t.wait)
        n = len(t.game.history)
        await pilot.press("left")
        await until(pilot, lambda: len(t.game.history) == n - 1)
    drive(config(specs=["champion", "greedy", "random"], eval_seconds=0), script)


def test_replay_a_saved_game(tmp_path):
    game, _ = play_match([make_bot("greedy", 1) for _ in range(3)], seed=9)
    save_game(tmp_path / "g.json", game, ["greedy"] * 3)

    async def script(app, pilot):
        t = app.screen
        await until(pilot, lambda: t.wait)
        for n in range(1, 6):
            await pilot.press("right")
            await until(pilot, lambda: len(t.game.history) == n and t.wait)
        assert t.game.history == game.history[:5]
        await pilot.press("left")
        await until(pilot, lambda: len(t.game.history) == 4)
    drive(config(specs=["greedy"] * 3, seed=9, choices=game.history), script)


def test_setup_and_help():
    async def script(app, pilot):
        assert isinstance(app.screen, Setup)
        await pilot.press("question_mark")
        assert isinstance(app.screen, Help)
        await pilot.press("escape")
        await pilot.press("f5")
        await until(pilot, lambda: isinstance(app.screen, Table))
        assert app.screen.names == ["You", "champion", "settler", "general"]
    drive(None, script)


def test_names_and_turning_points():
    assert seat_names(["you", "greedy", "greedy", "cmd:python3 x/mine.py"]) == ["You", "greedy", "greedy2", "mine"]
    evals = {0: [0.5, 0.5], 4: [0.6, 0.4], 9: [0.2, 0.8]}
    assert turning_points(evals, {0: 1, 4: 2, 9: 3}, 1) == [(pytest.approx(0.4), 2, 1, 0.4, 0.8)]
    assert place_of({"type": "robber", "hex": 3, "victim": None}) == ("hex", 3) and place_of({"type": "end"}) is None


def test_a_player_fits_in_the_side_panel():
    g, bot = Game(4, seed=2), Champion(1)
    while not (g.army is not None and g.longest is not None):
        step(g, bot)
        if g.over:
            g = Game(4, seed=g.seed + 1)
    for p in range(4):
        rows = table.player_tile(g.view(0), ["a long name indeed"] * 4, p, 36, 0.451, 0.2, True).plain.split("\n")
        assert len(rows) == 3 and all(len(r) <= 36 for r in rows)
