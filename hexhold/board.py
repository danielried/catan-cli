"""The island: 19 hexes, the 54 corners and 72 edges between them, and nine harbours.

Everything that never changes is worked out once, when this module loads. A ``Board`` only
holds what the deal decides: terrain, number tokens and which harbour sits where.

Positions use a small lattice: x counts half hex widths and y counts thirds of a row, so a hex
centre is (x, 3 * row) and its six corners are whole steps away.
"""
from __future__ import annotations

RESOURCES = ("wood", "brick", "sheep", "wheat", "ore")
INDEX = {r: i for i, r in enumerate(RESOURCES)}
DESERT = -1
TERRAIN = [0] * 4 + [1] * 3 + [2] * 4 + [3] * 4 + [4] * 3 + [DESERT]
NUMBERS = [2, 3, 3, 4, 4, 5, 5, 6, 6, 8, 8, 9, 9, 10, 10, 11, 11, 12]
ANY = 5                                                 # a harbour that takes everything at 3:1
HARBOURS = [0, 1, 2, 3, 4, ANY, ANY, ANY, ANY]
PIPS = {n: 6 - abs(7 - n) for n in range(2, 13) if n != 7}      # ways out of 36 to roll a number

HEX_AT = [(x, row) for row, (first, count) in enumerate([(2, 3), (1, 4), (0, 5), (1, 4), (2, 3)])
          for x in range(first, first + 2 * count, 2)]
CORNERS = [(0, -2), (1, -1), (1, 1), (0, 2), (-1, 1), (-1, -1)]     # clockwise from the top

NODE_AT = sorted({(x + dx, 3 * row + dy) for x, row in HEX_AT for dx, dy in CORNERS}, key=lambda p: (p[1], p[0]))
_node = {p: i for i, p in enumerate(NODE_AT)}
HEX_NODES = [tuple(_node[x + dx, 3 * row + dy] for dx, dy in CORNERS) for x, row in HEX_AT]
EDGES = sorted({tuple(sorted((h[i], h[(i + 1) % 6]))) for h in HEX_NODES for i in range(6)})
EDGE_ID = {e: i for i, e in enumerate(EDGES)}
NODE_HEXES = [tuple(h for h, nodes in enumerate(HEX_NODES) if n in nodes) for n in range(54)]
NODE_EDGES = [tuple(i for i, e in enumerate(EDGES) if n in e) for n in range(54)]
NEIGHBOURS = [tuple(EDGES[e][0] + EDGES[e][1] - n for e in NODE_EDGES[n]) for n in range(54)]
STEPS = [tuple((e, EDGES[e][0] + EDGES[e][1] - n) for e in NODE_EDGES[n]) for n in range(54)]      # (edge, corner it leads to)
HEX_NEIGHBOURS = [tuple(h for h in range(19) if h != g and len(set(HEX_NODES[g]) & set(HEX_NODES[h])) == 2) for g in range(19)]


def _coast():
    """The 30 outer edges in order around the island."""
    outer = [e for e in EDGES if sum(e[0] in h and e[1] in h for h in HEX_NODES) == 1]
    path = [outer[0]]
    at = outer[0][1]
    while len(path) < len(outer):
        step = next(e for e in outer if at in e and e not in path)
        path.append(step)
        at = step[0] + step[1] - at
    return [EDGE_ID[e] for e in path]


COAST = _coast()
HARBOUR_EDGES = [COAST[i] for i in (0, 3, 6, 10, 13, 16, 20, 23, 26)]


class Board:
    __slots__ = ("terrain", "number", "harbours", "harbour_at", "yields", "rolls", "pips")

    def __init__(self, rng):
        self.terrain = list(TERRAIN)
        rng.shuffle(self.terrain)
        while True:             # the 6s and 8s never touch
            tokens = list(NUMBERS)
            rng.shuffle(tokens)
            self.number = [0 if t == DESERT else tokens.pop() for t in self.terrain]
            hot = [h for h in range(19) if self.number[h] in (6, 8)]
            if not any(b in HEX_NEIGHBOURS[a] for a in hot for b in hot):
                break
        kinds = list(HARBOURS)
        rng.shuffle(kinds)
        self.harbours = list(zip(HARBOUR_EDGES, kinds))
        self.harbour_at = {n: kind for e, kind in self.harbours for n in EDGES[e]}
        self.yields = [tuple((h, self.terrain[h], PIPS[self.number[h]]) for h in NODE_HEXES[n] if self.number[h]) for n in range(54)]
        self.pips = [sum(p for _, _, p in y) for y in self.yields]
        self.rolls = {n: tuple(h for h in range(19) if self.number[h] == n) for n in PIPS}

    def as_dict(self):
        """For bots in other languages."""
        return {
            "hexes": [{"terrain": "desert" if t == DESERT else RESOURCES[t], "number": n, "nodes": HEX_NODES[h]}
                      for h, (t, n) in enumerate(zip(self.terrain, self.number))],
            "edges": EDGES,
            "harbours": [{"edge": e, "nodes": EDGES[e], "takes": "any" if k == ANY else RESOURCES[k]} for e, k in self.harbours],
        }
