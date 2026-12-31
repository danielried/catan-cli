# Bot API

```python
from hexhold.bots import Bot

class MyBot(Bot):
    name = "my_bot"

    def choose(self, view, decision):
        return 0        # index of an option, or its id string
```

Optional methods: `start(seat, info)`, `end(result)`, `close()`. `self.rng` is a seeded random
generator; use it instead of `random` to keep games repeatable. An illegal answer or an exception
stops the run and reports the seat, seed and decision.

## `decision`

| Field | Meaning |
| --- | --- |
| `kind` | What is being asked (below) |
| `options` | List of dicts: `type` plus details. Shared between games, so don't change them |
| `context` | Extra facts, e.g. `left` when discarding |
| `ids()` / `labels()` | Stable ids / readable text, in option order |
| `sample(rng=None)` | A copy of the game with hidden cards dealt again |

| Kind | When | Option types |
| --- | --- | --- |
| `place_settlement`, `place_road` | The first placements | `settlement` (node), `road` (edge) |
| `roll` | Your turn starts | `roll`, `play` (card) |
| `main` | After the roll | `road`, `settlement`, `city`, `buy_card`, `play`, `bank`, `offer`, `end` |
| `answer` | A rival offers a trade: `context["offer"]`, `context["by"]` | `accept`, `decline` |
| `partner` | Somebody accepted yours | `partner` (player), `cancel` |
| `discard` | A 7, and you hold more than 7 cards. Asked once per card | `discard` (resource) |
| `robber` | A 7 or a knight | `robber` (hex, victim) |
| `free_road`, `plenty`, `monopoly` | After playing that card | `road`, `take` (first, second), `name` (resource) |

`offer` and `bank` have `give`, `give_n`, `get` and `get_n`, seen from the player who makes the trade.

## `view`

Top level: `you`, `turn` (0 during the first placements), `current`, `first`, `dice`, `rolled`,
`robber` (hex), `town` (who lives at each corner, or None), `level` (1 settlement, 2 city), `road`
(who owns each edge), `bank`, `deck_size`, `longest`, `army`, `played`, `offers_left`, `board`, `players`.

Each entry in `players` (index = seat): `points` (visible ones), `hand_size`, `card_count`, `knights`,
`road_length`, `roads`, `settlements`, `cities`, `rates` (what the bank asks per resource).
Only your own entry has `hand`, `cards`, `fresh` (bought this turn) and `total` points.

Resources are always in the order wood, brick, sheep, wheat, ore, and cards in the order knight,
victory, roads, plenty, monopoly.

`view["board"]` has `terrain`, `number`, `harbour_at` (corner: kind), `yields` (per corner: hex, resource,
pips) and `pips` (per corner). The fixed geometry is in `hexhold.board`: `NEIGHBOURS`, `EDGES`,
`NODE_EDGES`, `HEX_NODES`.

## Looking ahead

```python
sim = decision.sample(self.rng)     # a hexhold.Game
sim.apply(3)                        # take option 3
```

`sim.player` is whose choice it is, `sim.options` the legal moves, and `sim.clone()` copies it.
Compare options on clones of the same sample, so that luck is equal for all of them.

The eval bar and the win chances are open to bots too:

```python
from hexhold.evalbar import quick
from hexhold.search import Finder

quick(decision.sample(self.rng), view["you"])       # everyone's chance to win, at once

finder = Finder()
finder.look(decision.sample(self.rng), seconds=1)
return finder.lines()[0].index                      # sorted, best chance first
```

## Bots in other languages

`cmd:<program>` starts your program and exchanges one JSON object per line:

```
-> {"type": "start", "seat": 0, "seed": 123, "players": 4}
-> {"type": "choose", "view": {...}, "decision": {"kind": "main", "context": {}, "options": [{"index": 0, "id": "road:12", "label": "...", "type": "road", ...}]}}
<- {"choice": 0}
-> {"type": "end", "winner": 2, "points": [7, 8, 10, 5], ...}
```

Each answer has a 10-second limit. Send debugging output to stderr. The program can't call `sample()`.
