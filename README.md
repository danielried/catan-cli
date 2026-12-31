# Hexhold

A hex-island trading and building game for your terminal, with a chess-style **eval bar** that always
shows who is winning. It plays by the familiar rules of Catan for 3 or 4 players, under its own name
and with its own look and wording. You can play it, watch bots, write your own bots and run
tournaments. It needs Python 3.9+.

![The game table](docs/screen.png)

## Set up

**Windows** (PowerShell in Windows Terminal, with [Python](https://www.python.org/downloads/) installed):

```powershell
git clone https://github.com/danielried/catan-cli.git
cd catan-cli
py -m venv .venv
.venv\Scripts\pip install -e .
.venv\Scripts\hexhold
```

**WSL, Linux or macOS:**

```bash
git clone https://github.com/danielried/catan-cli.git
cd catan-cli
python3 -m venv .venv
source .venv/bin/activate       # run this in each new terminal
pip install -e .
hexhold
```

## Use it

```bash
hexhold                                         # pick the seats, then play
hexhold play --bots lookahead,settler,general   # go straight to a table
hexhold watch                                   # watch four bots play
hexhold tournament --games 400                  # compare four strategies
hexhold match --save game.json                  # then: hexhold watch --replay game.json
```

Use a window of at least 120 by 30; a bigger one gets a bigger island. Click a corner, road or hex,
or use the number keys: the same numbers stand on the board and in the list. `?` explains the rest.

| Key | What it does |
| --- | --- |
| `r` / `e` | roll the dice / end your turn |
| `t` / `b` | offer rivals a trade / trade with the bank |
| `h` | put your chance to win on every move, best first |
| `v` | show or hide the eval bar |
| `u` | undo, as often as you like |
| `space`, arrows, `+` `-` | skip ahead, or pause, step and change the speed when watching |

## The eval bar

Chess has two sides, so its bar has two colours. Here every player has one, and your colour is at the
bottom. The size of a colour is that player's chance to win right now. Beside each player you also see
the change since the turn began, such as `+6`. When the game is over you get the whole game as a graph
and its turning points.

- **First answer, at once:** a small neural network, trained on simulated games, looks at income,
  cards, roads, open corners and points.
- **Then it settles:** the next two rounds are played out again and again with new dice. `n=` under
  the bar counts those futures.
- **It doesn't peek:** in your own games the cards you can't see are dealt again for every future.
  It does count cards, as a careful player could: resources that rivals drew openly are known to it.
- **How right is it?** Checked on 80 positions that were each finished 150 times, a settled chance was
  typically 7 points off and a first answer 10. It named the same favourite as the finished games in 80%
  of them. `python lab/accuracy.py` repeats that check.
- "Chance to win" means: if everyone plays on like the `champion` bot.

## Bots

| Bot | Idea |
| --- | --- |
| `random` | Any legal move |
| `greedy` | Follows the plan that pays off soonest |
| `settler` | Spreads out: many settlements and the longest road |
| `city_builder` | Wheat and ore: cities first |
| `general` | Buys cards for the largest army |
| `hermit` | Never trades with rivals |
| `champion` | Greedy with tuned weights, the best fast bot |
| `lookahead` | Plays its best ideas out before choosing. Slower |

Make your own by changing weights (`greedy@mine.json`), in Python (`hexhold new-bot my_bot.py`), or in
any language (`"cmd:node bot.js"`). See [docs/BOT_API.md](docs/BOT_API.md).

In a tournament every island is replayed once per seating rotation, so no bot is favoured by luck of
the seat. With four bots an even one wins 25%. If the 95% ranges overlap, run more games.

## Simplifications

- Trade offers are 1 for 1, 2 for 1 or 1 for 2 of a single resource, three per turn, without counteroffers.
- Every island is dealt at random. The 6s and 8s never touch, and the harbours keep their places.
- The first player is random.

## How it is made

| File | What it does |
| --- | --- |
| `hexhold/board.py`, `hexhold/engine.py` | the island and the rules |
| `hexhold/bots.py`, `hexhold/match.py` | bots and tournaments |
| `hexhold/predict.py`, `hexhold/evalbar.py`, `hexhold/search.py` | the predictor, the eval bar and the win chances |
| `hexhold/tui/` | the full-screen table |
| `lab/` | training, tuning and accuracy checks (`pip install -e ".[lab]"`) |

```bash
pip install pytest && pytest
python lab/predictor.py --games 24000     # train the predictor again
python lab/accuracy.py                    # compare the bar with finished games
```

This is an unofficial fan project, not affiliated with or endorsed by the makers of Catan. It contains
no artwork or rulebook text from the published game.
