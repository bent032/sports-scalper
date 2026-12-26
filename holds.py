"""Rules that buy late in a game and hold to the end.

LOCKED. nba_81 on 2026-12-23: +2.9% on 311 past NBA games. The same numbers lost in every other league tested
(college football: -5.3%), and soccer and baseball are untested. The other sports were split up on 2026-12-26.
football_longshot on 2026-12-25: +74% on 156 college and +114% on 65 NFL bets, but only about 1 in 10 wins and it lost
badly in basketball. All of these could be luck. Only games after those dates count as proof, so don't change these
numbers. To try different ones, add a new rule. Only the bet size changed since (26 Dec): 5-10% of the balance."""
from engine import bet_share, fee

LENGTH = dict(NBA=145, NCAAMB=125, NHL=155, NFL=190, NCAAF=205, EPL=113, MLB=160)      # normal minutes from start to finish
MAX_SPREAD = .10
#                          how late  low  high
RULES = dict(**{f"{x}_81": (.80, .81, .95) for x in ("nba", "nfl", "nhl", "cbb", "cfb", "epl", "mlb")},
             football_longshot=(.85, .03, .10))


class HoldRule:
    def __init__(self, name, cfg, on_trade=None):
        self.name, self.c, self.leagues = name, cfg, cfg["hold_rules"][name]["leagues"]
        self.late, self.low, self.high = RULES[name]
        self.balance, self.reserved = float(cfg["starting_balance"]), 0.0     # reserved = tied up in bets from earlier runs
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
            free = self.balance - self.reserved - sum(p["qty"] * p["entry"] + p["fees"] for p in self.pos.values())
            q = min(int(min(self.balance * o["pct"], free * .95) / b["ask"]), int(b["ask_sz"]))
            if q < 1:
                self.missed += 1
                return
            self.pos[g] = dict(variant=self.name, bet_pct=o["pct"], game=g, team=o["team"], opened=round(t, 1), qty=q, entry=b["ask"],
                               fees=fee(q, b["ask"], s.get("mult", 1.0)))
            self.done.add(g)
            return
        if s.get("live") and s.get("mins") is not None and s["mins"] / LENGTH[lg] > self.late:
            for tm, b in k.items():
                if self.good(b):
                    self.signals += 1
                    # Surer when Polymarket.com rates the team higher than Kalshi's price: 1c under = 5%, 1c over = 10%.
                    r = (s.get("ref") or {}).get(tm)
                    sure = (r["mid"] - b["ask"] + .01) / .02 if r and r["spread"] <= self.c["max_ref_spread"] else 0
                    self.pending[g] = dict(team=tm, pct=bet_share(self.c, sure), due=t + self.c["fill_delay_seconds"])
                    return

    def good(self, b):
        return bool(b) and self.low <= b["ask"] <= self.high and b["ask"] - b["bid"] <= MAX_SPREAD

    def record(self, p, t, won):
        tr = finished(p, t, won)
        self.trades.append(tr)
        self.balance += tr["pnl"]
        self.on_trade(tr)

    def finish(self, last):
        self.pending.clear()                              # open bets stay in self.pos and are carried over


def finished(p, t, won):
    out = 1.0 if won else 0.0
    return {**{k: p[k] for k in ("variant", "game", "team", "opened", "qty", "entry", "fees", "bet_pct")}, "closed": round(t, 1),
            "exit": out, "pnl": round(p["qty"] * (out - p["entry"]) - p["fees"], 4), "expected_edge": "", "why": "settled"}
