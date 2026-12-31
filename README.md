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
- **Then it settles:** the rest of the round is played out again and again with new dice. `n=` under
  the bar counts those futures.
- **It doesn't peek:** in your own games the cards you can't see are dealt again for every future.
  It does count cards, as a careful player could: resources that rivals drew openly are known to it.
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
any language (`"cmd:node bot.js"`).
