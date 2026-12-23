"""The late-favorite rule: buy a team at 81-95c in the last stretch of a game and hold to the end.

LOCKED on 2026-12-23. In the backtest it made +2.9% on 311 NBA games and lost in every other league, which could be
luck. Only games after that date count as proof, so don't change these numbers. To try different ones, add a new rule."""
from engine import fee

LENGTH = dict(NBA=145, NCAAMB=125, NHL=155, NFL=190)      # normal minutes from start to finish
LATE, LOW, HIGH, MAX_SPREAD, STAKE = .80, .81, .95, .10, 50


class HoldRule:
    def __init__(self, name, cfg, on_trade=None):
        self.name, self.c, self.leagues = name, cfg, cfg["hold_rules"][name]["leagues"]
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
            q = min(int(STAKE / b["ask"]), int(b["ask_sz"]))
            self.pos[g] = dict(variant=self.name, game=g, team=o["team"], opened=round(t, 1), qty=q, entry=b["ask"],
                               fees=fee(q, b["ask"], s.get("mult", 1.0)))
            self.done.add(g)
            return
        if s.get("live") and s.get("mins") is not None and s["mins"] / LENGTH[lg] > LATE:
            for tm, b in k.items():
                if self.good(b):
                    self.signals += 1
                    self.pending[g] = dict(team=tm, due=t + self.c["fill_delay_seconds"])
                    return

    @staticmethod
    def good(b):
        return bool(b) and LOW <= b["ask"] <= HIGH and b["ask"] - b["bid"] <= MAX_SPREAD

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
