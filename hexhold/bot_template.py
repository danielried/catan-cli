"""My Hexhold bot. Test it with:

    hexhold tournament --bots my_bot.py,greedy,greedy,greedy --games 200
"""
from hexhold.bots import GreedyBot


class MyBot(GreedyBot):
    """Starts from the greedy bot. Change the weights, override single decisions, or
    subclass Bot instead and write choose() from scratch."""
    name = "my_bot"

    # How much you want each thing. Anything left out keeps its default.
    weights = {"ore": 1.5, "wheat": 1.4, "city": 1.3}

    def choose(self, view, decision):
        me = view["players"][view["you"]]

        # Example rule: never accept a trade from somebody with 7 points or more.
        if decision.kind == "answer" and view["players"][decision.context["by"]]["points"] >= 7:
            return "decline"

        # Example rule: play a knight before rolling while the robber sits on one of my hexes.
        if decision.kind == "roll" and "play:knight" in decision.ids():
            mine = me["settlements"] + me["cities"]
            if any(h == view["robber"] for n in mine for h, _, _ in view["board"].yields[n]):
                return "play:knight"

        return super().choose(view, decision)       # everything else: greedy scoring
