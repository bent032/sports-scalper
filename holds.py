"""Rules that buy late in a game and hold to the end.

LOCKED. nba_81/other_81 on 2026-12-23: +2.9% on 311 past NBA games, a loss in every other league.
football_longshot on 2026-12-25: +74% on 156 college and +114% on 65 NFL bets, but only about 1 in 10 wins and it lost
badly in basketball. All of these could be luck. Only games after those dates count as proof, so don't change these
numbers. To try different ones, add a new rule."""
from engine import fee

LENGTH = dict(NBA=145, NCAAMB=125, NHL=155, NFL=190, NCAAF=205)      # normal minutes from start to finish
MAX_SPREAD = .10
#                          how late  low  high  dollars per game
RULES = dict(nba_81=(.80, .81, .95, 50), other_81=(.80, .81, .95, 50), football_longshot=(.85, .03, .10, 10))


class HoldRule:
    def __init__(self, name, cfg, on_trade=None):
        self.name, self.c, self.leagues = name, cfg, cfg["hold_rules"][name]["leagues"]
        self.late, self.low, self.high, self.stake = RULES[name]
        self.pos, self.pending, self.done = {}, {}, set()
        self.trades, self.signals, self.missed, self.halted = [], 0, 0, False
        self.on_trade = on_trade or (lambda t: None)

    def step(self, s):
        g, t = s["game"], s["t"]
        lg = g.split(":")[0]
        if s.get("result"):
            self.pending.pop(g, None)
            if g in self.pos:
                p = self.pos.pop(g)
                self.record(p, t, s["result"] == p["team"])
            return
        if lg not in self.leagues or g in self.done:
            return
        k = {x: b for x, b in (s.get("kalshi") or {}).items() if b}
        o = self.pending.get(g)
        if o:
            if t < o["due"]:
                return
            del self.pending[g]
            b = k.get(o["team"])
            if not self.good(b) or b["ask_sz"] < 1:       # price left the range during the delay: look again
                self.missed += 1
                return
            q = min(int(self.stake / b["ask"]), int(b["ask_sz"]))
            self.pos[g] = dict(variant=self.name, game=g, team=o["team"], opened=round(t, 1), qty=q, entry=b["ask"],
                               fees=fee(q, b["ask"], s.get("mult", 1.0)))
            self.done.add(g)
            return
        if s.get("live") and s.get("mins") is not None and s["mins"] / LENGTH[lg] > self.late:
            for tm, b in k.items():
                if self.good(b):
                    self.signals += 1
                    self.pending[g] = dict(team=tm, due=t + self.c["fill_delay_seconds"])
                    return

    def good(self, b):
        return bool(b) and self.low <= b["ask"] <= self.high and b["ask"] - b["bid"] <= MAX_SPREAD

    def record(self, p, t, won):
        tr = finished(p, t, won)
        self.trades.append(tr)
        self.on_trade(tr)

    def finish(self, last):
        self.pending.clear()                              # open bets stay in self.pos and are carried over


def finished(p, t, won):
    out = 1.0 if won else 0.0
    return {**{k: p[k] for k in ("variant", "game", "team", "opened", "qty", "entry", "fees")}, "closed": round(t, 1),
            "exit": out, "pnl": round(p["qty"] * (out - p["entry"]) - p["fees"], 4), "expected_edge": "", "why": "settled"}
