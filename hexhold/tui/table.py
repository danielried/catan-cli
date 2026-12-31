"""Draws the table: the island, the eval bar and the players. No game logic lives here."""
from __future__ import annotations

from functools import lru_cache

from rich.style import Style
from rich.text import Text

from ..board import ANY, DESERT, EDGES, HEX_AT, NODE_AT, PIPS, RESOURCES
from ..engine import BANK, CARDS, COSTS, GOAL, HAND_LIMIT, PIECES, R, VICTORY
from ..evalbar import percents, shares
from ..text import CARD_NAMES, CARD_TEXT, describe, harbour

ACCENT, DIM, GOOD, BAD, INK, PAPER = "#f2b84b", "#7f8c93", "#7ed67e", "#ff7b6b", "#0f171b", "#e8ecee"
SEATS = ("#ff5d5d", "#4db4ff", "#ffc93c", "#d58bff")
SEA, SEA2 = "#123243", "#0f2a39"
LAND = {0: "#2f6b3a", 1: "#a4512f", 2: "#83b04a", 3: "#c79a2e", 4: "#6d7684", DESERT: "#b9a77c"}
TINT = {0: "#63c174", 1: "#e58455", 2: "#b6e36f", 3: "#f2c94c", 4: "#b3bfd1"}         # a resource as text
SHORT = ("wood", "brick", "sheep", "wheat", "ore")


# ------------------------------------------------------------ the island
class Shape:
    """Where everything on the island is, for one size of window. The island is painted in half
    character cells ("pixels"), which are about square."""

    def __init__(self, half, pitch):
        self.half, self.pitch = half, pitch             # half a hex width and one hex row, in pixels
        self.third = pitch / 3
        self.left, self.top = 6, 2 + 2 * self.third + 0.5
        self.width = round(10 * half) + 2 * self.left
        self.height = -(-round(4 * pitch + 4 * self.third + 5) // 2)      # in lines
        self.node = [self.at(*p) for p in NODE_AT]
        self.hex = [self.at(x, 3 * row) for x, row in HEX_AT]
        self.cell = [(round(x), int(y // 2)) for x, y in self.node]
        self.ground = self._ground()
        self.paths = [self._path(e) for e in range(72)]

    def at(self, x, y):
        return self.left + x * self.half, self.top + y * self.third

    def _ground(self):
        """Which hex each pixel shows, or None for sea."""
        out = []
        for py in range(self.height * 2):
            row = []
            for px in range(self.width):
                found = None
                for h, (cx, cy) in enumerate(self.hex):
                    dx, dy = abs(px - cx) / self.half, abs(py + 0.5 - cy) / self.third
                    if dx <= 0.99 and dy <= 2 - dx - 0.45 / self.third:
                        found = h
                        break
                row.append(found)
            out.append(row)
        return out

    def _path(self, e):
        """The pixels of an edge, without its ends."""
        (ax, ay), (bx, by) = self.node[EDGES[e][0]], self.node[EDGES[e][1]]
        out, steps = [], int(4 * max(abs(ax - bx), abs(ay - by)))
        for i in range(steps + 1):
            t = i / steps
            if 0.12 < t < 0.88:
                p = (round(ax + t * (bx - ax)), int(ay + t * (by - ay)))
                if p not in out:
                    out.append(p)
        if ax == bx:                    # an upright road is two pixels wide, or it would look thin
            out += [(x + 1, y) for x, y in out]
        return out

    def nearest(self, x, y, points, most=5):
        """Which of ``points`` {key: (x, y) in pixels} a click on cell (x, y) means."""
        best = min(points, key=lambda k: (points[k][0] - x) ** 2 + (points[k][1] - 2 * y - 1) ** 2, default=None)
        if best is None or (points[best][0] - x) ** 2 + (points[best][1] - 2 * y - 1) ** 2 > most ** 2:
            return None
        return best

    def middle(self, e):
        (ax, ay), (bx, by) = self.node[EDGES[e][0]], self.node[EDGES[e][1]]
        return (ax + bx) / 2, (ay + by) / 2


@lru_cache(maxsize=8)
def shape(width, height):
    """The biggest island that fits, in columns and lines."""
    best = None
    for pitch in range(8, 22):
        half = min(round(pitch * 0.9), (width - 12) // 10)
        if half < 5:
            half = 5
        s_height = -(-round(4 * pitch + 4 * pitch / 3 + 5) // 2)
        if best is None or s_height <= height:
            best = (half, pitch)
    return Shape(*best)


def island(view, s, marks=None, cursor=None, last=None):
    """The board as text. ``marks``: {("node"|"edge"|"hex", id): label} for places that can be chosen."""
    board, marks = view["board"], marks or {}
    paint = [[LAND[board.terrain[h]] if h is not None else (SEA if (x // 3 + y // 2) % 5 else SEA2) for x, h in enumerate(row)]
             for y, row in enumerate(s.ground)]
    over = {}                           # (column, line) -> (character, colour, background or None)

    def write(x, y, text, colour, back=None, bold=True):
        for i, c in enumerate(text):
            over[x + i, y] = (c, colour, back, bold)

    for h, (cx, cy) in enumerate(s.hex):
        x, y, number = round(cx), int(cy // 2), board.number[h]
        if ("hex", h) in marks or cursor == ("hex", h):
            for py, row in enumerate(s.ground):
                for px, g in enumerate(row):
                    if g == h:
                        paint[py][px] = _mix(paint[py][px], "#ffffff", 0.5 if cursor == ("hex", h) else 0.22)
        name = "desert" if not number else SHORT[board.terrain[h]]
        write(x - len(name) // 2, y - 1, name, "#ffffff" if board.terrain[h] not in (2, 3, DESERT) else "#1c2410", bold=False)
        if view["robber"] == h:
            write(x - 3, y, " ROBBER"[:7], "#ffffff", "#000000")
            if number:
                write(x - 1, y + 1, f"{number:^3}", "#8a8a8a", "#000000")
        elif number:
            hot = number in (6, 8)
            write(x - 1, y, f"{number:^3}", "#c0201a" if hot else "#26211a", "#f4e9cd")
            dots = "\u00b7" * PIPS[number]
            write(x - len(dots) // 2, y + 1, dots, "#ffffff" if board.terrain[h] not in (2, 3) else "#1c2410")

    for e, kind in board.harbours:
        mx, my = s.middle(e)
        ax = sum(s.hex[h][0] for h in _hexes_of(e)) / len(_hexes_of(e))
        ay = sum(s.hex[h][1] for h in _hexes_of(e)) / len(_hexes_of(e))
        dx, dy = mx - ax, my - ay
        size = max(abs(dx) / 5.0, abs(dy) / 3.4)
        px, py = round(mx + dx / size), int((my + dy / size) // 2)
        label = "3:1" if kind == ANY else SHORT[kind][:3] if kind != 4 else "ore"
        px = max(0, min(s.width - 3, px - 1))
        py = max(0, min(s.height - 1, py))
        write(px, py, label, INK if kind != ANY else PAPER, TINT[kind] if kind != ANY else "#3f6172")
        for n in EDGES[e]:
            x, y = s.cell[n]
            if view["town"][n] is None:
                over.setdefault((x, y), ("\u25aa", "#cfe6f2", None, True))

    for e, who in enumerate(view["road"]):
        if who is not None:
            for x, y in s.paths[e]:
                paint[y][x] = SEATS[who] if last != ("edge", e) else _mix(SEATS[who], "#ffffff", 0.35)
    for (what, key), label in marks.items():
        if what == "edge":
            here = cursor == ("edge", key)
            for x, y in s.paths[key]:
                paint[y][x] = "#ffffff" if here else _mix(paint[y][x], "#ffffff", 0.35)
            if label:
                mx, my = s.middle(key)
                write(round(mx), int(my // 2), label, INK, "#ffffff" if here else "#cfd8dc")
    for n, who in enumerate(view["town"]):
        x, y = s.cell[n]
        if who is not None:
            back = SEATS[who] if last != ("node", n) else _mix(SEATS[who], "#ffffff", 0.35)
            if view["level"][n] == 1:
                write(x - 1, y, " \u25b2 ", INK, back)
            else:
                write(x - 2, y, "\u25b2\u2588\u2588\u25b2 "[:5], INK, back)
            if cursor == ("node", n):
                write(x - 1, y, "\u25b2\u25b2\u25b2", INK, "#ffffff")
        elif ("node", n) in marks:
            label = marks["node", n]
            here = cursor == ("node", n)
            write(x - (len(label) == 2), y, label or "\u25cb", INK if label or here else "#ffffff", "#ffffff" if here else "#cfd8dc" if label else None)

    out = Text(no_wrap=True)
    for line in range(s.height):
        run, style = [], None
        for x in range(s.width):
            up, down = paint[2 * line][x], paint[2 * line + 1][x]
            if (x, line) in over:
                c, colour, back, bold = over[x, line]
                now = _style(colour, back or up, bold)
            else:
                c, now = ("\u2580", _style(up, down, False)) if up != down else (" ", _style(up, up, False))
            if now is not style:
                if run:
                    out.append("".join(run), style)
                run, style = [], now
            run.append(c)
        out.append("".join(run), style)
        if line < s.height - 1:
            out.append("\n")
    return out


@lru_cache(maxsize=None)
def _hexes_of(e):
    from ..board import HEX_NODES
    a, b = EDGES[e]
    return tuple(h for h, nodes in enumerate(HEX_NODES) if a in nodes and b in nodes)


@lru_cache(maxsize=4096)
def _style(colour, back, bold):
    return Style(color=colour, bgcolor=back, bold=bold)


@lru_cache(maxsize=4096)
def _mix(a, b, t):
    pair = zip(bytes.fromhex(a[1:]), bytes.fromhex(b[1:]))
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in pair)


# ------------------------------------------------------------ the eval bar
def eval_bar(values, height, seat, before=None, width=6):
    """A standing bar split between the players, half a line at a time. ``seat`` sits at the bottom, like
    your side of a chess board. A share too thin for its number is still drawn."""
    n = len(values)
    order = [(seat - i) % n for i in range(n)][::-1]            # top to bottom, the viewer last
    order = [p for p in order if p != seat] + [seat]
    parts = shares([values[p] for p in order], 2 * height)
    column = [p for p, k in zip(order, parts) for _ in range(k)]
    text, shown = Text(no_wrap=True), percents(values)
    tag = {}
    at = 0
    for p, k in zip(order, parts):
        if k >= 3:
            tag[(at + (at + k)) // 4 if p != seat else (at + k) // 2 - 1] = p
        at += k
    for y in range(height):
        up, down = column[2 * y], column[2 * y + 1]
        if y in tag and up == down == tag[y]:
            text.append(f"{shown[up]:>3}% ".center(width), _style(INK, SEATS[up], True))
        elif up == down:
            mark = "\u2500" * width if y == height // 2 and n == 2 else " " * width
            text.append(mark, _style(INK, SEATS[up], False))
        else:
            text.append("\u2580" * width, _style(SEATS[up], SEATS[down], False))
        if y < height - 1:
            text.append("\n")
    return text


def flat_bar(values, width):
    """The eval bar lying down, one line."""
    text = Text(no_wrap=True)
    shown = percents(values)
    for p, k in enumerate(shares(values, width)):
        label = f"{shown[p]}%" if k >= 4 else ""
        text.append(label.center(k), _style(INK, SEATS[p], True))
    return text


def swing(now, before):
    """The change since the last move, e.g. ``+4``, or an empty text."""
    d = round(100 * (now - before))
    return Text(f"{d:+d}", style=GOOD if d > 0 else BAD) if d else Text("")


def graph(history, width, height=8):
    """Chances over the whole game: one stacked bar per column, oldest on the left."""
    if not history:
        return Text("")
    columns = [history[min(len(history) - 1, i * len(history) // width)] for i in range(min(width, len(history)))]
    stacks = [[p for p, k in enumerate(shares(v, 2 * height)) for _ in range(k)] for v in columns]
    text = Text(no_wrap=True)
    for y in range(height):
        for s in stacks:
            text.append("\u2580", _style(SEATS[s[2 * y]], SEATS[s[2 * y + 1]], False))
        text.append("\n")
    return text


# ------------------------------------------------------------ players and panels
def chip(p):
    return Text(f" {p + 1} ", style=f"bold {INK} on {SEATS[p]}")


def player_tile(view, names, p, width, chance=None, before=None, show_total=False):
    q = view["players"][p]
    colour = SEATS[p]
    points = q["total"] if show_total and "total" in q else q["points"]
    head = Text.assemble(chip(p), (f" {names[p][:12]}", f"bold {colour}"), no_wrap=True)
    right = Text(no_wrap=True)
    if chance is not None:
        right.append_text(swing(chance, before) if before is not None else Text(""))
        right.append(f" {percents_of(chance)}  ", style=PAPER)
    right.append(f"{points}", style="bold #ffffff")
    if "total" in q and show_total and q["total"] != q["points"]:
        right.append(f"({q['points']})", style=DIM)
    right.append("\u2605", style=ACCENT)
    head.pad_right(max(1, width - head.cell_len - right.cell_len))
    head.append_text(right)
    size = q["hand_size"]
    second = Text.assemble("   cards ", (f"{size}", f"bold {BAD if size > HAND_LIMIT else PAPER}"), "  dev ", (f"{q['card_count']}", f"bold {PAPER}"),
                           " knights ", (f"{q['knights']}", f"bold {ACCENT if view['army'] == p else PAPER}"),
                           " road ", (f"{q['road_length']}", f"bold {ACCENT if view['longest'] == p else PAPER}"), style=DIM, no_wrap=True)
    awards = Text(no_wrap=True)
    if view["longest"] == p:
        awards.append(" longest road ", style=f"{INK} on {ACCENT}")
        awards.append(" ")
    if view["army"] == p:
        awards.append(" largest army ", style=f"{INK} on {ACCENT}")
    third = Text("   ", no_wrap=True)
    if awards:
        third.append_text(awards)
    else:
        third.append(f"left: {PIECES['settlement'] - len(q['settlements'])} settl. {PIECES['city'] - len(q['cities'])} cities {PIECES['road'] - len(q['roads'])} roads", style=DIM)
    return Text("\n", no_wrap=True).join([head, second, third])


def percents_of(x):
    return "<1%" if 0 < x < 0.005 else ">99%" if 0.995 < x < 1 else f"{x:.0%}"


def top_bar(view, names, note):
    text = Text.assemble((" HEXHOLD ", f"bold {INK} on {ACCENT}"), "  ", no_wrap=True)
    if view["turn"]:
        text.append(f"Round {(view['turn'] - 1) // len(names) + 1}", style="bold #ffffff")
        text.append("   ")
        text.append(names[view["current"]], style=f"bold {SEATS[view['current']]}")
        if view["dice"]:
            a, b = view["dice"]
            text.append(" rolled ", style=DIM)
            text.append(f" {a} ", style=f"bold {INK} on #ffffff")
            text.append(" ")
            text.append(f" {b} ", style=f"bold {INK} on #ffffff")
            text.append(f" = {a + b}", style="bold #ffffff")
    else:
        text.append("Placing the first settlements", style="bold #ffffff")
    text.append(f"   {note}   first to {GOAL} points", style=DIM)
    return text


def hand_panel(view, names, p, width):
    """Three lines: resources with what the bank asks, development cards, and what things cost."""
    q = view["players"][p]
    out = Text(no_wrap=True)
    out.append(" HAND  ", style=f"bold {SEATS[p]}")
    for r, n in enumerate(q["hand"]):
        out.append(f" {n} ", style=f"bold {INK} on {TINT[r]}" if n else f"{DIM} on #1d292f")
        out.append(f" {SHORT[r]} ", style=TINT[r] if n else DIM)
        out.append(f"{q['rates'][r]}:1   ", style=ACCENT if q["rates"][r] < 4 else DIM)
    out.append(f"{sum(q['hand'])} cards" + (", a 7 takes half" if sum(q["hand"]) > HAND_LIMIT else ""), style=BAD if sum(q["hand"]) > HAND_LIMIT else DIM)
    out.append("\n CARDS ", style=f"bold {SEATS[p]}")
    have = False
    for c, name in enumerate(CARDS):
        if q["cards"][c] + q["fresh"][c]:
            have = True
            out.append(f" {q['cards'][c] + q['fresh'][c]}x {CARD_NAMES[name]}", style=PAPER)
            out.append(f" ({'new, ' if q['fresh'][c] and c != VICTORY and not q['cards'][c] else ''}{CARD_TEXT[name]})  ", style=DIM)
    if not have:
        out.append(" none", style=DIM)
    out.append("\n COSTS ", style=f"bold {DIM}")
    for what, cost in COSTS.items():
        out.append(f" {what} ", style=PAPER)
        for r, n in enumerate(cost):
            out.append("\u25a0" * n, style=TINT[r])
        out.append(" ")
    out.append(" \u25a0", style=TINT[0])
    for r in range(5):
        out.append(("" if not r else "\u25a0") + SHORT[r] + " ", style=TINT[r])
    out.append(f"  bank {'/'.join(map(str, view['bank']))}  deck {view['deck_size']}", style=DIM)
    return out


def label(o, board, names):
    """An option for the action list, with colours."""
    kind = o["type"]
    text = Text(no_wrap=True, overflow="ellipsis")
    if kind in ("offer", "bank"):
        text.append("Offer " if kind == "offer" else "Bank  ", style=PAPER)
        text.append(f"{o['give_n']} {o['give']}", style=TINT[R[o["give"]]])
        text.append(" for ", style=DIM)
        text.append(f"{o['get_n']} {o['get']}", style=TINT[R[o["get"]]])
        return text
    words = describe(o, board, names)
    if kind in ("settlement", "road") or kind == "city":
        first, _, rest = words.partition(" ")
        rest = rest.removeprefix("at ").removeprefix("between ").removeprefix("on the ")
        text.append(f"{first} ", style="bold #ffffff")
        for i, part in enumerate(rest.replace(" / ", ", ").split(", ")):
            name = part.split(" ")[0]
            text.append(", " if i else "")
            text.append(part, style=TINT[R[name]] if name in R else DIM if name != "2:1" else ACCENT)
        return text
    if kind in ("discard", "name", "take"):
        for i, w in enumerate(words.split(" ")):
            text.append((" " if i else "") + w, style=TINT.get(R.get(w.lower()), PAPER))
        return text
    text.append(words, style="bold #ffffff" if kind in ("roll", "play", "buy_card") else PAPER)
    return text


PROMPTS = {
    "place_settlement": "Place a settlement", "place_road": "Place a road beside it", "roll": "Your turn", "main": "Build, trade or end your turn",
    "robber": "Move the robber", "free_road": "Place a free road", "plenty": "Take two resources", "monopoly": "Name a resource",
    "partner": "Who do you trade with?",
}


def prompt(kind, context, names):
    if kind == "discard":
        return f"Too many cards: discard {context['left']} more"
    if kind == "answer":
        o = context["offer"]
        return f"{names[context['by']]}: {o['give_n']} {o['give']} for your {o['get_n']} {o['get']}?"
    if kind == "free_road" and context.get("left") == 1:
        return "Place your second free road"
    return PROMPTS[kind]


__all__ = [x for x in dir() if not x.startswith("_")] + ["BANK", "RESOURCES", "harbour"]
