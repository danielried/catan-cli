"""The app: a setup screen and the game table."""
from __future__ import annotations

import asyncio
import random
import threading
from pathlib import Path

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.screen import Screen
from textual.widgets import Button, OptionList, RichLog, Select, Static
from textual.widgets.option_list import Option

from ..bots import BUILTIN, Decision, make_bot
from ..engine import Game
from ..evalbar import Meter, quick
from ..match import save_game
from ..search import Finder
from ..text import log_line
from . import table
from .dialogs import GameOver, Help, Quit
from .table import ACCENT, BAD, DIM, GOOD, INK, SEATS

HUMAN = "you"
SPEEDS = (3.0, 1.5, 0.8, 0.35, 0.1, 0.0)
BIG = {"roll", "road", "settlement", "city", "buy_card", "play", "robber", "steal", "trade", "bank", "monopoly", "longest_road", "largest_army"}
UNDO, STEP, SKIP = "undo", "step", "skip"
PLACES = {"settlement": "node", "city": "node", "road": "edge", "robber": "hex"}


def seat_names(specs):
    out = []
    for s in specs:
        base = "You" if s == HUMAN else Path(s.split("@")[0].replace("cmd:", "").split(" ")[-1]).stem or "bot"
        same = sum(x.rstrip("0123456789") == base for x in out)
        out.append(f"{base}{same + 1}" if same else base)
    return out


def place_of(o):
    """("node", 12) for an option that belongs somewhere on the board, else None."""
    what = PLACES.get(o["type"])
    return (what, o[what]) if what else None


class Item:
    """A line of the action list: an option, or a door to a list of trades."""

    def __init__(self, label, index=None, menu=None):
        self.label, self.index, self.menu = label, index, menu


class Pane(Static):
    """A clickable text panel."""

    class Clicked(Message):
        def __init__(self, pane, x, y):
            super().__init__()
            self.pane, self.x, self.y = pane, x, y

    def on_click(self, event):
        self.post_message(self.Clicked(self, event.x, event.y))


class Table(Screen):
    """One game: played by a person, watched between bots, or replayed from a file."""

    BINDINGS = [
        Binding("escape", "back", "Back"), Binding("h", "chances", "Win chances"), Binding("v", "bar", "Eval bar"), Binding("u", "undo", "Undo"),
        Binding("r", "quick('roll')", "Roll", show=False), Binding("e", "quick('end')", "End turn", show=False),
        Binding("t", "menu('offer')", "Offer", show=False), Binding("b", "menu('bank')", "Bank", show=False),
        Binding("space", "space", "Skip/pause", priority=True), Binding("left", "step_back", show=False, priority=True),
        Binding("right", "step", show=False, priority=True), Binding("plus,equals_sign", "speed(1)", show=False),
        Binding("minus", "speed(-1)", show=False), Binding("l", "log", "Log"), Binding("tab", "seat", show=False, priority=True),
        Binding("question_mark", "help", "Help"), Binding("q", "quit", "Quit"),
        *[Binding(str(i), f"number({i})", show=False) for i in range(10)],
    ]

    def __init__(self, config):
        super().__init__()
        c = self.config = config
        self.specs = list(c["specs"])
        self.names = seat_names(self.specs)
        self.replay = c.get("choices")
        self.human = self.specs.index(HUMAN) if HUMAN in self.specs and not self.replay else None
        self.seed = c["seed"] if c.get("seed") is not None else random.randrange(10**6)
        self.game = Game(len(self.specs), seed=self.seed)
        self.bots = []
        self.shown = self.human or 0        # whose hand is at the bottom, and whose colour ends the bar
        self.snapshots = []
        self.decision = None                # set while the person must choose
        self.menu = None                    # "offer" or "bank" while a trade list is open
        self.items = []
        self.wait = None
        self.paused = bool(self.replay)
        self.speed = c.get("speed", 2)
        self.skipping = False
        self.log_wanted = False
        self.last = None                    # the newest piece on the board
        self.logged = 0
        self.finder = Finder()
        self.finding = threading.Lock()     # held by the thread that uses the finder
        self.chances_on = self.counting = False
        self.found = []                     # the moves with their chances, best first
        self.meter = Meter()
        self.metering = threading.Lock()
        self.bar_on = c.get("bar", True)
        self.evals = {}                     # number of choices made -> chances then
        self.turns = {}                     # number of choices made -> turn
        self.warned = False
        self.panels = {}

    # ------------------------------------------------------------ layout
    def compose(self) -> ComposeResult:
        yield Static(id="top")
        with Horizontal(id="middle"):
            with Vertical(id="gauge"):
                yield Static(id="barhead")
                yield Static(id="bar")
                yield Static(id="barfoot")
            with Container(id="sea"):
                yield Pane(id="board")
            with Vertical(id="side"):
                for p in range(len(self.specs)):
                    yield Pane(id=f"player{p}", classes="player")
                yield Static(id="prompt")
                yield OptionList(id="actions")
                yield RichLog(id="log", wrap=True, min_width=1, max_lines=2000)
        yield Static(id="hand")
        yield Static(id="keys")

    def on_mount(self):
        self.query_one("#actions").focus()
        self.on_resize()
        self.run_worker(self.play(), exclusive=True, group="play")

    def on_resize(self, event=None):
        size = event.size if event else self.app.size
        self.set_class(size.height >= 42 and size.width >= 130, "roomy")
        if self.is_mounted:
            self.query_one("#side").styles.width = max(36, min(60, size.width * 30 // 100))
            self.call_after_refresh(self.draw)
        if (size.height < 30 or size.width < 120) and not self.warned:
            self.warned = True
            self.notify(f"This window is {size.width} by {size.height}. Make it at least 120 by 30 to see everything.", timeout=8)

    def on_unmount(self):
        for bot in self.bots:
            if bot:
                bot.close()

    # ------------------------------------------------------------ the game loop
    async def play(self):
        try:
            for i, spec in enumerate(self.specs):
                bot = None
                if i != self.human and not self.replay:
                    bot = make_bot(spec, seed=random.Random(f"{self.seed}/{i}").getrandbits(32))
                    await asyncio.to_thread(bot.start, i, {"players": len(self.specs)})
                self.bots.append(bot)
            self.measure()
            self.draw()
            while True:
                if self.game.over:
                    if await self.finish():
                        return
                    self.rewind()
                    continue
                self.snapshots.append((self.game.clone(), len(self.game.log)))
                choice = await self.next_choice()
                if choice == UNDO:
                    self.rewind()
                    continue
                seen = len(self.game.log)
                self.game.apply(choice)
                self.measure()
                await self.show_events(self.game.log[seen:])
        except Exception as e:
            self.decision = None
            self.draw()
            self.put("#prompt", Text(f"The game stopped: {type(e).__name__}: {e}", style=f"bold {BAD}"))

    async def next_choice(self):
        g = self.game
        if g.player == self.human:
            self.skipping = False
            self.decision, self.menu, self.found = Decision(g), None, []
            self.draw()
            if self.chances_on:
                self.count()
            choice = await self.signal()
            self.decision = None
            return choice
        if self.paused:
            self.draw()
            if await self.signal() == UNDO:
                return UNDO
        if self.replay:
            return self.replay[len(g.history)]
        seat, decision = g.player, Decision(g)
        self.put("#prompt", Text(f"{self.names[seat]} is thinking", style=SEATS[seat]))
        return await asyncio.to_thread(self.bots[seat].choose, g.view(seat), decision)

    async def signal(self, timeout=None):
        """Wait for the person (or the clock)."""
        self.wait = asyncio.get_running_loop().create_future()
        try:
            return await asyncio.wait_for(self.wait, timeout)
        except asyncio.TimeoutError:
            return None
        finally:
            self.wait = None

    def send(self, value):
        if self.wait and not self.wait.done():
            self.wait.set_result(value)
            return True
        return False

    async def show_events(self, events):
        for e in events:
            if e["event"] in ("road", "settlement", "city"):
                self.last = ("edge", e["edge"]) if e["event"] == "road" else ("node", e["node"])
        self.draw()
        moved = any(e["event"] in BIG and e["player"] != self.human for e in events)
        if moved and not self.paused and not self.skipping and SPEEDS[self.speed]:
            await self.signal(SPEEDS[self.speed])

    def rewind(self):
        """Back to the person's last decision, or one move back when watching."""
        if not self.game.over and self.snapshots:
            self.snapshots.pop()        # the position we are in
        while self.snapshots:
            game, n = self.snapshots.pop()
            if self.human is None or game.player == self.human or not self.snapshots:
                game.log = self.game.log[:n]
                self.game = game
                break
        at = len(self.game.history)
        self.evals = {k: v for k, v in self.evals.items() if k <= at}
        self.last, self.logged = None, 0
        self.query_one("#log").clear()
        self.measure()
        self.draw()

    async def finish(self):
        """Show the result. True when this table is done, False to step back into the game."""
        self.draw()
        if self.config.get("save") and not self.replay:
            self.save(self.config["save"])
        while True:
            what = await self.app.push_screen_wait(GameOver(self.game, self.names, self.evals, self.turns, self.human))
            if what == "save":
                self.save(f"hexhold-game-{self.seed}.json")
            elif what == "again":
                self.app.switch_screen(Table({**self.config, "seed": self.config["seed"] if self.replay else None}))
                return True
            elif what == "setup":
                self.app.switch_screen(Setup())
                return True
            elif what == "quit":
                self.app.exit()
                return True
            else:
                self.paused = self.human is None
                self.put("#prompt", Text("Game over. Enter: result, u: step back", style=f"bold {ACCENT}"))
                if await self.signal() == UNDO:
                    return False

    def save(self, path):
        try:
            save_game(path, self.game, self.specs)
            self.notify(f"Saved. Watch it with: hexhold watch --replay {path}")
        except OSError as e:
            self.notify(f"Could not save: {e}", severity="error")

    # ------------------------------------------------------------ the eval bar
    def measure(self):
        """A first guess for the bar at once, then a better one in the background."""
        at = len(self.game.history)
        self.turns[at] = self.game.turn
        self.evals[at] = quick(self.game, self.human, deals=6)
        self.meter.futures = 0
        self.run_worker(self.find_eval, exclusive=True, group="eval")

    async def find_eval(self):
        game, meter, at = self.game, self.meter, len(self.game.history)
        if game.over:
            return

        def stale():
            return self.game is not game or len(game.history) != at or not self.is_running

        def show(values):
            if not stale():
                self.evals[at] = values
                self.draw_bar()

        def look():
            with self.metering:         # the thread of an earlier position may still be on its last future
                if stale():
                    return
                frozen = game.clone()   # the table may move on while this thread looks
                if stale():
                    return
                meter.set(frozen, self.human)
                self.app.call_from_thread(show, meter.chances)
                if self.config.get("eval_seconds", 3.0):
                    meter.refine(self.config.get("eval_seconds", 3.0), lambda: self.app.call_from_thread(show, meter.chances),
                                 lambda: stale() or self.counting)
                    self.app.call_from_thread(show, meter.chances)
        await asyncio.to_thread(look)

    def current_eval(self):
        """The newest chances, and those from the start of this turn."""
        if not self.evals:
            return None, None
        at = max(self.evals)
        turn = self.turns.get(at, 0)
        start = next((k for k in sorted(self.evals) if self.turns.get(k) == turn), at)
        if turn == 0 or start == at:
            start = max((k for k in self.evals if self.turns.get(k, 0) < turn), default=start)
        return self.evals[at], self.evals[start]

    def draw_bar(self):
        if not self.is_mounted or not hasattr(self, "view"):
            return
        now, before = self.current_eval()
        self.query_one("#gauge").display = self.bar_on
        if now and self.bar_on:
            height = max(4, self.query_one("#bar").content_size.height or 20)
            lead = max(range(len(now)), key=now.__getitem__)
            self.put("#barhead", Text(f"{self.names[lead][:6]:^6}", style=f"bold {INK} on {SEATS[lead]}"))
            self.put("#bar", table.eval_bar(now, height, self.shown))
            deep = self.meter.futures if len(self.game.history) == max(self.evals) else 0
            self.put("#barfoot", Text(f"{'n=' + str(deep) if deep else '':^6}", style=DIM))
        for p in range(self.game.n):
            pane = self.query_one(f"#player{p}")
            chance = now[p] if now and self.bar_on else None
            self.put(f"#player{p}", table.player_tile(self.view, self.names, p, max(30, pane.content_size.width or 36), chance,
                                                      before[p] if before else None, p == self.human or self.human is None))

    # ------------------------------------------------------------ drawing
    def draw(self):
        if not self.is_mounted:
            return
        g = self.game
        view = self.view = g.view(self.shown)
        if self.human is None or g.over:        # nothing is secret when bots play each other
            for p in g.players:
                view["players"][p.id]["total"] = p.points
        note = f"seed {self.seed}"
        if self.human is None:
            note += "   paused" if self.paused else f"   speed {self.speed + 1}/{len(SPEEDS)}"
        self.put("#top", table.top_bar(view, self.names, note))
        self.draw_bar()
        for p in range(g.n):
            self.query_one(f"#player{p}").set_class(p == g.player, "turn")
        self.put("#hand", table.hand_panel(view, self.names, self.shown, self.app.size.width))
        self.draw_log()
        self.draw_actions()
        self.draw_board()
        self.fit()

    def put(self, where, text):
        """Change a panel, if it is different."""
        new = (text.plain, tuple(text.spans))
        if self.panels.get(where) != new:
            self.panels[where] = new
            self.query_one(where).update(text)

    def island(self):
        size = self.query_one("#sea").content_size
        return table.shape(max(62, size.width), max(20, size.height))

    def draw_board(self):
        marks, cursor = {}, None
        if self.decision:
            for o in self.decision.options:
                if place_of(o) and (o["type"] != "road" or self.decision.kind != "main" or not self.menu):
                    marks[place_of(o)] = ""
            for n, item in reversed(list(enumerate(self.items[:10]))):
                spot = place_of(self.decision.options[item.index]) if item.index is not None else None
                if spot and spot[0] != "hex":
                    marks[spot] = str((n + 1) % 10)
            at = self.query_one("#actions").highlighted
            if at is not None and at < len(self.items) and self.items[at].index is not None:
                cursor = place_of(self.decision.options[self.items[at].index])
        self.put("#board", table.island(self.view, self.island(), marks, cursor, self.last))

    def draw_log(self):
        box = self.query_one("#log")
        for e in self.game.log[self.logged:]:
            text = log_line(e, self.names, self.game.board, None if self.game.over else self.human)
            if text:
                pid = e["player"]
                style = f"bold {SEATS[pid]}" if e["event"] == "turn" else f"bold {ACCENT}" if text[0] == "*" or e["event"] == "game_over" else \
                    SEATS[pid] if pid is not None and e["event"] in BIG else DIM
                box.write(Text(text, style=style))
        self.logged = len(self.game.log)

    def make_items(self):
        d, board = self.decision, self.game.board
        items, doors = [], {}
        for i, o in enumerate(d.options):
            if d.kind == "main" and o["type"] in ("offer", "bank"):
                doors[o["type"]] = doors.get(o["type"], 0) + 1
                if self.menu != o["type"] and not (self.chances_on and not self.menu):
                    continue
            elif self.menu:
                continue
            items.append(Item(table.label(o, board, self.names), i))
        if self.found:
            chance = {x.index: x.chance for x in self.found}
            items = [x for x in items if x.index in chance or d.options[x.index]["type"] != "offer" or self.menu]
            items.sort(key=lambda x: -chance.get(x.index, -1))
        else:
            if self.chances_on and not self.menu:
                items = [x for x in items if d.options[x.index]["type"] != "offer"]
            if any(o["type"] == "settlement" for o in d.options):       # the busiest corners first
                items.sort(key=lambda x: -board.pips[d.options[x.index]["node"]] if d.options[x.index]["type"] == "settlement" else
                           -99 if d.options[x.index]["type"] == "city" else 0)
        if not self.menu and not self.chances_on:
            end = next((k for k, x in enumerate(items) if d.options[x.index]["type"] == "end"), len(items))
            for kind, words in (("offer", "Offer rivals a trade"), ("bank", "Trade with the bank")):
                if kind in doors:
                    label = Text.assemble((words, "bold #ffffff"), (f"  {doors[kind]} ways", DIM), no_wrap=True)
                    items.insert(end, Item(label, menu=kind))
                    end += 1
        return items

    def draw_actions(self):
        box = self.query_one("#actions")
        box.clear_options()
        if not self.decision:
            self.items = []
            who = self.game.player
            text = Text("Paused. Space plays, right and left step.", style=ACCENT) if self.paused and not self.game.over else \
                Text(f"{self.names[who]} to move", style=SEATS[who]) if who is not None else Text("")
            self.put("#prompt", text)
            return
        d = self.decision
        self.items = self.make_items()
        by_index = {x.index: x for x in self.found}
        best = self.found[0] if self.found else None
        for n, item in enumerate(self.items):
            label = Text.assemble((f"{(n + 1) % 10} " if n < 10 else "  ", f"bold {ACCENT}"), no_wrap=True, overflow="ellipsis")
            line = by_index.get(item.index)
            if line:            # green: as good as the best move, as far as the futures can tell
                close = best.chance - line.chance <= 2 * (best.error ** 2 + line.error ** 2) ** 0.5
                label.append(f"{line.chance:>4.0%} ", style=f"bold {GOOD if close else DIM}")
            elif self.chances_on:
                label.append("  .. ", style=DIM)
            box.add_option(Option(label.append_text(item.label)))
        words = {"offer": "Offer a trade (Esc: back)", "bank": "Trade with the bank (Esc: back)"}.get(self.menu) or table.prompt(d.kind, d.context, self.names)
        if self.chances_on:
            words += "  counting..." if self.counting else f"  {self.finder.futures:,} futures"
        self.put("#prompt", Text(words, style=f"bold {ACCENT}"))
        if self.items:
            box.highlighted = 0
        box.focus()

    def fit(self):
        """The list and the log share a slot unless the window is tall."""
        choosing, roomy = bool(self.decision), self.has_class("roomy")
        self.query_one("#actions").display = choosing and (roomy or not self.log_wanted)
        self.query_one("#log").display = roomy or self.log_wanted or not choosing
        keys = f"?:help  h:{'hide' if self.chances_on else 'win'} chances  v:eval bar  u:undo  r:roll  e:end turn  t:offer  b:bank  l:log  space:skip ahead  q:quit" \
            if self.human is not None else "?:help  space:pause/play  left/right:step  +/-:speed  v:eval bar  Tab:other player's hand  q:quit"
        self.put("#keys", Text(" " + keys, style=DIM))

    # ------------------------------------------------------------ choosing
    def on_option_list_option_highlighted(self, event):
        if self.decision and 0 <= event.option_index < len(self.items):
            self.draw_board()

    def on_option_list_option_selected(self, event):
        self.take(event.option_index)

    def take(self, n):
        if not self.decision or not 0 <= n < len(self.items):
            return
        item = self.items[n]
        if item.menu:
            self.action_menu(item.menu)
        else:
            self.send(item.index)

    def on_pane_clicked(self, event):
        name = event.pane.id
        if name.startswith("player"):
            if self.human is None:
                self.shown = int(name[6:])
                self.draw()
            return
        if not self.decision:
            return
        s, options = self.island(), self.decision.options
        spots = {}
        for i, o in enumerate(options):
            spot = place_of(o)
            if spot:
                spots.setdefault(spot, []).append(i)
        points = {k: s.middle(k[1]) if k[0] == "edge" else getattr(s, k[0])[k[1]] for k in spots}
        hit = s.nearest(event.x, event.y, points, most=s.half if self.decision.kind == "robber" else 4)
        if hit is None:
            return
        if len(spots[hit]) == 1:
            self.send(spots[hit][0])
        else:                           # the same hex with different victims: mark the first one in the list
            at = next((n for n, x in enumerate(self.items) if x.index in spots[hit]), 0)
            self.query_one("#actions").highlighted = at
            self.notify("Pick whom to steal from in the list.", timeout=2)

    # ------------------------------------------------------------ keys
    def action_number(self, n):
        self.take((n - 1) % 10)

    def action_quick(self, what):
        for i, o in enumerate(self.decision.options if self.decision else ()):
            if o["type"] == what:
                self.send(i)
                return

    def action_menu(self, what):
        if self.decision and any(o["type"] == what for o in self.decision.options) and self.decision.kind == "main":
            self.menu = what
            self.draw()

    def action_back(self):
        if self.menu:
            self.menu = None
            self.draw()

    def action_undo(self):
        if self.human is None:
            self.action_step_back()
        elif self.decision and not any(g.player == self.human for g, _ in self.snapshots[:-1]):
            self.notify("Nothing to undo yet.")
        elif self.decision or self.game.over:
            self.send(UNDO)

    def action_space(self):
        if self.human is not None:
            if not self.decision:
                self.skipping = True
                self.send(SKIP)
            return
        self.paused = not self.paused
        if not self.game.over:
            self.send(STEP)
        self.draw()

    def action_step(self):
        if self.human is None and not self.game.over:
            self.paused = True
            self.send(STEP)

    def action_step_back(self):
        if self.human is None and (len(self.snapshots) > 1 or self.game.over):
            if self.paused:
                self.send(UNDO)
            else:
                self.paused = True
                self.send(STEP)

    def action_speed(self, by):
        self.speed = max(0, min(len(SPEEDS) - 1, self.speed + by))
        self.notify(f"Bot speed {self.speed + 1} of {len(SPEEDS)}", timeout=1.5)

    def action_seat(self):
        if self.human is None:
            self.shown = (self.shown + 1) % self.game.n
            self.draw()

    def action_log(self):
        self.log_wanted = not self.log_wanted
        self.fit()

    def action_bar(self):
        self.bar_on = not self.bar_on
        self.query_one("#gauge").display = self.bar_on
        self.call_after_refresh(self.draw)

    def action_help(self):
        self.app.push_screen(Help())

    def action_quit(self):
        def done(what):
            if what == "quit":
                self.app.exit()
            elif what == "setup":
                self.app.switch_screen(Setup())
        self.app.push_screen(Quit(), done)

    def on_key(self, event):
        if event.key == "enter" and self.game.over:
            self.send(STEP)

    # ------------------------------------------------------------ win chances
    def action_chances(self):
        """Switch the win chances on or off. They stay on for the choices that follow."""
        if self.human is None:
            return
        self.chances_on = not self.chances_on
        self.found = []
        self.counting = False
        if self.decision:
            if self.chances_on:
                self.count()
            self.draw()
        else:
            self.fit()
            self.notify("Win chances " + ("on" if self.chances_on else "off"), timeout=1.5)

    def count(self):
        self.counting = True
        self.run_worker(self.find_chances, exclusive=True, group="chances")

    async def find_chances(self):
        decision, game, finder = self.decision, self.game.clone(), self.finder

        def stale():
            return self.decision is not decision or not self.chances_on or not self.is_running

        def show():
            if not stale():
                self.found = finder.lines()
                self.reorder()

        def look():
            with self.finding:
                if not stale():
                    finder.look(game, self.config.get("hint_seconds", 4.0), lambda: self.app.call_from_thread(show), stale)
        await asyncio.to_thread(look)
        if not stale():
            self.counting = False
            show()

    def reorder(self):
        """Put the list in its new order. The cursor stays on its move, unless it was on the top line."""
        box = self.query_one("#actions")
        at = box.highlighted or 0
        held = self.items[at].index if 0 < at < len(self.items) else None
        self.draw_actions()
        if held is not None:
            box.highlighted = next((i for i, x in enumerate(self.items) if x.index == held), 0)
        self.draw_board()


class Setup(Screen):
    """Pick who sits where."""

    BINDINGS = [Binding("escape", "app.quit", "Quit"), Binding("question_mark", "help", "Help"), Binding("f5", "start", "Start")]
    ABOUT = {
        "random": "plays at random", "greedy": "follows the plan that pays off soonest", "settler": "spreads out, loves long roads",
        "city_builder": "wheat and ore, cities first", "general": "buys cards, wants the largest army", "hermit": "never trades with you",
        "champion": "the best fast bot", "lookahead": "plays its ideas out first, the strongest, slower",
    }

    def compose(self) -> ComposeResult:
        found = []
        for path in sorted(Path(".").glob("*.py")) + sorted(Path("bots").glob("*.py")):
            try:
                if "Bot)" in path.read_text(errors="ignore"):
                    found.append(str(path))
            except OSError:
                pass
        bots = [(f"{b} - {self.ABOUT[b]}" if b in self.ABOUT else b, b) for b in list(BUILTIN) + found]
        with VerticalScroll(id="setup"):
            yield Static(Text.assemble((" HEXHOLD ", f"bold {INK} on {ACCENT}"), ("   Who is playing?", "bold #ffffff")), id="title")
            for i, start in enumerate(("you", "champion", "settler", "general")):
                with Horizontal(classes="seat"):
                    yield Static(table.chip(i), classes="number")
                    who = ([("You", "you")] if i == 0 else []) + bots + ([("nobody (3 players)", "none")] if i == 3 else [])
                    yield Select(who, value=start, allow_blank=False, id=f"who{i}", classes="who")
            yield Static(Text("Put a bot in the first seat to watch bots play. Your own bot files in this folder appear in the lists too.\n"
                              "The bar on the left of the table shows who is winning; press v to hide it.", style=DIM), id="about")
            with Horizontal(classes="buttons"):
                yield Button("Start (F5)", id="start", variant="primary")
                yield Button("Help", id="help")
                yield Button("Quit", id="quit")

    def on_mount(self):
        self.query_one("#start").focus()

    def on_button_pressed(self, event):
        {"start": self.action_start, "help": self.action_help, "quit": self.app.exit}[event.button.id]()

    def action_help(self):
        self.app.push_screen(Help())

    def action_start(self):
        specs = [self.query_one(f"#who{i}").value for i in range(4)]
        self.app.switch_screen(Table({"specs": specs[:3] if specs[3] == "none" else specs}))


class HexholdApp(App):
    TITLE = "Hexhold"
    CSS_PATH = "hexhold.tcss"
    ENABLE_COMMAND_PALETTE = False

    def __init__(self, config=None):
        super().__init__()
        self.config = config

    def on_mount(self):
        self.push_screen(Table(self.config) if self.config else Setup())
