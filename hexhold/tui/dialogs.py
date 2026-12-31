"""Pop-up screens: help, final result, quit."""
from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Static

from ..engine import PIECES
from .table import ACCENT, DIM, INK, PAPER, SEATS, chip, graph


class Dialog(ModalScreen):
    BINDINGS = [("escape", "close", "Close"), ("enter", "close", "Close"), ("space", "close", "Close")]

    def action_close(self):
        self.dismiss(None)

    def on_button_pressed(self, event):
        self.dismiss(event.button.id)


KEYS = [
    ("1-9, arrows + Enter", "choose from the list; the same numbers stand on the board"), ("mouse", "click a corner, a road or a hex on the board"),
    ("r / e", "roll the dice / end your turn"), ("t / b", "offer a trade to rivals / trade with the bank"), ("Esc", "leave a trade list"),
    ("h", "show or hide your chance to win with each move, best first"), ("v", "show or hide the eval bar"),
    ("u", "undo your last choice"), ("space", "skip to your next choice, or pause when watching"), ("left / right", "step back or forward when watching"),
    ("+ / -", "faster or slower bots"), ("Tab", "watch another player's hand"), ("l", "show or hide the game log"), ("q", "quit"),
]


class Help(Dialog):
    def compose(self) -> ComposeResult:
        body = Text()

        def title(words):
            body.append(words + "\n", style=f"bold {ACCENT}")
        title("The eval bar")
        body.append("  The bar on the left shows everyone's chance to win right now. Each colour is a player and yours is\n"
                    "  at the bottom. It starts with a quick guess and settles while futures are played out. In your own\n"
                    "  games it only knows what you may know. The green or red number beside a player is the change this turn.\n\n")
        title("The board")
        body.append("  ")
        body.append(" \u25b2 ", style=f"{INK} on {SEATS[1]}")
        body.append(" settlement, 1 point    ")
        body.append("\u25b2\u2588\u2588\u25b2 ", style=f"{INK} on {SEATS[1]}")
        body.append(" city, 2 points    ")
        body.append("\u25aa", style="#cfe6f2")
        body.append(" corner with a harbour\n  The dots under a number are how many of the 36 dice rolls hit it.\n"
                    f"  You have {PIECES['settlement']} settlements, {PIECES['city']} cities and {PIECES['road']} roads. Settlements need an empty corner on every side.\n"
                    "  Longest road (5 or more) and largest army (3 knights or more) are worth 2 points each.\n\n")
        title("Keys")
        for key, words in KEYS:
            body.append(f"  {key:22}", style="bold")
            body.append(words + "\n")
        body.append("\n")
        title("Winning")
        body.append("  The first player with 10 points on their own turn wins.")
        with VerticalScroll(classes="dialog wide"):
            yield Static(body)


def turning_points(evals, turns, most=3):
    """The turns that moved somebody's chance the most: [(size, turn, player, before, after)]."""
    marks = {}
    for at in sorted(evals):
        marks.setdefault(turns.get(at, 0), evals[at])
    order = sorted(marks)
    found = []
    for a, b in zip(order, order[1:]):
        if b - a == 1:
            size, p = max((abs(y - x), i) for i, (x, y) in enumerate(zip(marks[a], marks[b])))
            found.append((size, a, p, marks[a][p], marks[b][p]))
    return sorted(sorted(found, reverse=True)[:most], key=lambda x: x[1])


class GameOver(Dialog):
    def __init__(self, game, names, evals, turns, human):
        super().__init__()
        self.game, self.names, self.evals, self.turns, self.human = game, names, evals, turns, human

    def compose(self) -> ComposeResult:
        g, first = self.game, self.game.ranking[0]
        body = Text()
        if self.human == first:
            body.append("You win!\n\n", style=f"bold {ACCENT}")
        else:
            body.append_text(chip(first))
            body.append(f" {self.names[first]}", style=f"bold {SEATS[first]}")
            body.append(" wins\n\n", style=f"bold {ACCENT}")
        for place, pid in enumerate(g.ranking, 1):
            p = g.players[pid]
            body.append(f" {place}  ")
            body.append_text(chip(pid))
            body.append(f" {self.names[pid][:12]:12} {p.points:>2} points  ", style=f"bold {SEATS[pid]}")
            parts = [f"{len(p.settlements)} settlements", f"{len(p.cities)} cities"]
            secret = p.cards[1] + p.fresh[1]
            parts += [f"{secret} hidden points"] * bool(secret) + ["longest road"] * (g.longest == pid) + ["largest army"] * (g.army == pid)
            body.append(", ".join(parts) + "\n", style=PAPER)
        history = [self.evals[k] for k in sorted(self.evals)]
        if len(history) > 1:
            body.append("\nChance to win, from the first settlement to the end\n", style=f"bold {ACCENT}")
            body.append_text(graph(history, 90, 8))
        points = turning_points(self.evals, self.turns)
        if points:
            body.append("\nTurning points\n", style=f"bold {ACCENT}")
            for _, turn, p, before, after in points:
                who = "the first placements" if not turn else f"round {(turn - 1) // g.n + 1}, turn of {self.names[(g.first + turn - 1) % g.n]}"
                body.append(f"  {self.names[p][:12]:12}", style=f"bold {SEATS[p]}")
                body.append(f" {before:>4.0%} \u2192 {after:<4.0%}  ", style=PAPER)
                body.append(who + "\n", style=DIM)
        with Vertical(classes="dialog wide"):
            with VerticalScroll(classes="result"):
                yield Static(body)
            with Horizontal(classes="buttons"):
                yield Button("Play again", id="again", variant="primary")
                yield Button("New setup", id="setup")
                yield Button("Look at the board", id="review")
                yield Button("Save", id="save")
                yield Button("Quit", id="quit")

    def action_close(self):
        self.dismiss("review")


class Quit(Dialog):
    BINDINGS = [("y", "yes", "Quit")]

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(Text("Leave this game?", style="bold"))
            with Horizontal(classes="buttons"):
                yield Button("Keep playing", id="stay", variant="primary")
                yield Button("New setup", id="setup")
                yield Button("Quit (y)", id="quit")

    def action_yes(self):
        self.dismiss("quit")
