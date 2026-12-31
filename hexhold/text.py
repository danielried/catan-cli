"""Plain words for options, events and the table."""
from __future__ import annotations

from .board import ANY, DESERT, EDGES, NODE_HEXES, RESOURCES

LAND = {0: "wood", 1: "brick", 2: "sheep", 3: "wheat", 4: "ore", DESERT: "desert"}
CARD_NAMES = {"knight": "Knight", "victory": "Victory point", "roads": "Two roads", "plenty": "Plenty", "monopoly": "Monopoly"}
CARD_TEXT = {
    "knight": "move the robber and steal a card", "victory": "1 point, kept secret", "roads": "build 2 roads for free",
    "plenty": "take any 2 resources from the bank", "monopoly": "name a resource; everyone hands you all of theirs",
}


def corner(board, n):
    """A corner by the hexes around it, e.g. ``wheat 8, ore 5, 3:1 harbour``."""
    parts = [f"{LAND[board.terrain[h]]} {board.number[h]}" if board.number[h] else "desert" for h in NODE_HEXES[n]]
    kind = board.harbour_at.get(n)
    if kind is not None:
        parts.append(harbour(kind))
    return ", ".join(parts)


def harbour(kind):
    return "3:1 harbour" if kind == ANY else f"2:1 {RESOURCES[kind]} harbour"


def hex_name(board, h):
    return f"{LAND[board.terrain[h]]} {board.number[h]}" if board.number[h] else "desert"


def edge_name(board, e):
    a, b = EDGES[e]
    shared = [h for h in NODE_HEXES[a] if h in NODE_HEXES[b]]
    where = " / ".join(hex_name(board, h) for h in shared)
    return where if len(shared) == 2 else f"{where} coast"


def describe(o, board, names=None):
    """One option in words."""
    kind = o["type"]

    def who(p):
        return names[p] if names else f"player {p + 1}"
    if kind in ("settlement", "city"):
        return f"{kind.capitalize()} at {corner(board, o['node'])}"
    if kind == "road":
        return f"Road between {edge_name(board, o['edge'])}" if "coast" not in edge_name(board, o["edge"]) else f"Road on the {edge_name(board, o['edge'])}"
    if kind == "robber":
        return f"Robber to {hex_name(board, o['hex'])}" + (f", steal from {who(o['victim'])}" if o["victim"] is not None else "")
    if kind == "bank":
        return f"Bank: {o['give_n']} {o['give']} for 1 {o['get']}"
    if kind == "offer":
        return f"Offer {o['give_n']} {o['give']} for {o['get_n']} {o['get']}"
    if kind == "play":
        return f"Play {CARD_NAMES[o['card']]}"
    if kind == "take":
        return f"Take {o['first']} and {o['second']}"
    if kind == "name":
        return o["resource"].capitalize()
    if kind == "discard":
        return f"Discard {o['resource']}"
    if kind == "partner":
        return f"Trade with {who(o['player'])}"
    return {"roll": "Roll the dice", "end": "End turn", "buy_card": "Buy a development card", "accept": "Accept", "decline": "Decline",
            "cancel": "Trade with no one"}[kind]


def cards(counts):
    return ", ".join(f"{n} {r}" for r, n in zip(RESOURCES, counts) if n) or "nothing"


def log_line(e, names, board, seat=None):
    """One event in words, or None. ``seat``: only show what this player may see (None sees everything)."""
    kind, p = e["event"], e["player"]
    who = names[p] if p is not None else ""

    def secret(*insiders):
        return seat is not None and seat not in insiders
    if kind == "turn":
        return f"Turn {e['turn']}: {who}"
    if kind == "roll":
        return f"{who} rolled {sum(e['dice'])} ({e['dice'][0]}+{e['dice'][1]})"
    if kind == "gain":
        return f"  {who}: +{cards(e['cards'])}"
    if kind in ("settlement", "city"):
        return f"{who}: {kind} at {corner(board, e['node'])}"
    if kind == "road":
        return f"{who}: road, {edge_name(board, e['edge'])}"
    if kind == "buy_card":
        return f"{who} bought a card" + ("" if secret(p) else f" ({CARD_NAMES[e['card']]})")
    if kind == "play":
        return f"{who} played {CARD_NAMES[e['card']]}"
    if kind == "robber":
        return f"{who}: robber to {hex_name(board, e['hex'])}"
    if kind == "steal":
        return f"  {who} stole " + ("a card" if secret(p, e["victim"]) else f"1 {e['resource']}") + f" from {names[e['victim']]}"
    if kind == "monopoly":
        return f"  {who} took {e['n']} {e['resource']}"
    if kind == "discard":
        return f"  {who} discarded 1 {e['resource']}"
    if kind == "bank":
        return f"{who}: {e['give_n']} {e['give']} to the bank for 1 {e['get']}"
    if kind == "offer":
        return f"{who} offers {e['give_n']} {e['give']} for {e['get_n']} {e['get']}"
    if kind == "accept":
        return f"  {who} would accept"
    if kind == "trade":
        return f"  {who} traded with {names[e['partner']]}"
    if kind == "longest_road":
        return f"* {who} has the longest road ({e['length']})" if p is not None else "* Nobody has the longest road now"
    if kind == "largest_army":
        return f"* {who} has the largest army ({e['knights']})"
    if kind == "game_over":
        return f"{who} wins with {e['points'][p]} points"
    return None
