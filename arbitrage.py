"""Pretend arbitrage: buy one team on Kalshi and the other team on Polymarket US for less than $1 in total."""
from collections import defaultdict
from engine import fee, unit_fee


def pus_fee(qty, price, rate):
    """Polymarket US taker fee, rounded to the nearest cent."""
    return round(round(rate * qty * price * (1 - price), 6), 2)


class ArbEngine:
    name = "arbitrage"

    def __init__(self, cfg, on_trade=None):
        self.c = {**cfg, **cfg["arbitrage"]}
        self.start = float(cfg["starting_balance"])
        self.cash = {"kalshi": self.start / 2, "pus": self.start / 2}   # money can't jump between apps mid-game
        self.pos, self.pending, self.cool = {}, {}, {}
        self.trades, self.signals, self.missed, self.broken = [], 0, 0, 0
        self.gaps = {"before fees": 0, "after fees": 0}
        self._in = defaultdict(dict)
        self.best = None
        self.since = {}
        self.on_trade = on_trade or (lambda t: None)

    @property
    def halted(self):
        return sum(t["pnl"] for t in self.trades) <= -self.start * self.c["daily_loss_halt_pct"]

    def edge(self, ka, pa, mult):
        return 1 - ka - pa - unit_fee(ka, mult) - self.c["polymarket_us_fee"] * pa * (1 - pa)

    def step(self, s):
        g, t = s["game"], s["t"]
        if s.get("result"):
            self.pending.pop(g, None)
            for p in self.pos.pop(g, []):
                venue = "kalshi" if p["kteam"] == s["result"] else "pus"
                self.cash[venue] += p["qty"]
                self._record(g, t, p, 1.0, "settled")
            return
        k = {x: b for x, b in (s.get("kalshi") or {}).items() if b}
        u = {x: b for x, b in (s.get("pus") or {}).items() if b}
        mult = s.get("mult", 1.0)
        if g in self.pending:
            if t >= self.pending[g]["due"]:
                self._fill(g, t, k, u, mult)
            return
        if not s.get("live") or len(k) != 2 or len(u) != 2 or set(k) != set(u):
            return
        a, b = sorted(k)
        # Two ways to cover both teams: A on Kalshi + B on Polymarket US, or the reverse.
        e, kt, ut = max((self.edge(k[x]["ask"], u[y]["ask"], mult), x, y) for x, y in ((a, b), (b, a)))
        raw = min(k[a]["ask"] + u[b]["ask"], k[b]["ask"] + u[a]["ask"]) < 1 - 1e-9
        for label, now in (("before fees", raw), ("after fees", e > 0)):
            if now and not self._in[g].get(label):
                self.gaps[label] += 1
            self._in[g][label] = now
        for x, y in ((a, b), (b, a)):              # how long has each gap been open?
            if self.edge(k[x]["ask"], u[y]["ask"], mult) >= self.c["min_edge"]:
                self.since.setdefault((g, x), t)
            else:
                self.since.pop((g, x), None)
        self.best = e if self.best is None else max(self.best, e)
        if (e < self.c["min_edge"] or self.halted or t < self.cool.get(g, 0)
                or len(self.pos.get(g, [])) >= self.c["max_per_game"]):
            return
        if t - self.since.get((g, kt), t) < self.c["min_gap_age_seconds"]:
            return                                # flash gaps vanish before both orders fill
        ka, pa = k[kt]["ask"], u[ut]["ask"]
        q = int(min(self.start * self.c["stake_pct"] / (ka + pa), k[kt]["ask_sz"], u[ut]["ask_sz"],
                    self.cash["kalshi"] * .95 / ka, self.cash["pus"] * .95 / pa))
        if q >= 1:
            self.signals += 1
            self.pending[g] = dict(kteam=kt, uteam=ut, ka=ka, pa=pa, qty=q, edge=round(e, 4), due=t + self.c["fill_delay_seconds"])

    def _fill(self, g, t, k, u, mult):
        o = self.pending.pop(g)
        self.cool[g] = t + self.c["cooldown_seconds"]
        kb, ub = k.get(o["kteam"]), u.get(o["uteam"])
        rate, q = self.c["polymarket_us_fee"], o["qty"]
        k_ok = kb and kb["ask"] <= o["ka"] + 1e-9 and kb["ask_sz"] >= q
        u_ok = ub and ub["ask"] <= o["pa"] + 1e-9 and ub["ask_sz"] >= q
        if not k_ok and not u_ok:
            self.missed += 1
            return
        p = dict(kteam=o["kteam"], uteam=o["uteam"], qty=q, t=t, edge=o["edge"])
        if k_ok and u_ok:
            return self._lock(g, p, kb["ask"], ub["ask"], mult, rate)
        # Only one side filled: the real danger. Take the cheaper way out, each made 1c worse to be careful:
        # buy the other side anyway, or sell back what we got.
        self.broken += 1
        have, other = (kb, ub) if k_ok else (ub, kb)
        f = (lambda px: fee(q, px, mult), lambda px: pus_fee(q, px, rate))
        f_have, f_other = f if k_ok else f[::-1]
        back = max(have["bid"] - .01, 0)
        dump = q * (back - have["ask"]) - f_have(have["ask"]) - f_have(back)
        if other:
            px = min(other["ask"] + .01, .99)
            finish = q * (1 - have["ask"] - px) - f_have(have["ask"]) - f_other(px)
            wallet = "pus" if k_ok else "kalshi"
            if finish >= dump and self.cash[wallet] >= q * px + f_other(px):
                return self._lock(g, p, *((have["ask"], px) if k_ok else (px, have["ask"])), mult, rate)
        self.cash["kalshi" if k_ok else "pus"] += dump
        self._record(g, t, {**p, "cost": have["ask"], "fees": f_have(have["ask"]) + f_have(back)}, back, "one side missed")

    def _lock(self, g, p, ka, pa, mult, rate):
        q = p["qty"]
        fk, fu = fee(q, ka, mult), pus_fee(q, pa, rate)
        self.cash["kalshi"] -= q * ka + fk
        self.cash["pus"] -= q * pa + fu
        self.pos.setdefault(g, []).append({**p, "cost": round(ka + pa, 4), "fees": fk + fu})

    def _record(self, g, t, p, out, why):
        tr = dict(variant=self.name, game=g, team=f"{p['kteam']} (Kalshi) + {p['uteam']} (Polymarket US)",
                  opened=round(p["t"], 1), closed=round(t, 1), qty=p["qty"], entry=p["cost"], exit=out,
                  fees=round(p["fees"], 4), pnl=round(p["qty"] * (out - p["cost"]) - p["fees"], 4),
                  expected_edge=p["edge"], why=why)
        self.trades.append(tr)
        self.on_trade(tr)

    def finish(self, last):
        """Run ended mid-game. Both teams are covered, so the $1 payout is counted now."""
        self.pending.clear()
        for g in list(self.pos):
            for p in self.pos.pop(g):
                self._record(g, last[g]["t"], p, 1.0, "both sides locked")

    def note(self):
        return (f"  arbitrage gaps seen: {self.gaps['before fees']} before fees, {self.gaps['after fees']} after fees"
                f" | best {'n/a' if self.best is None else format(self.best * 100, '+.1f') + 'c per $1 pair'}"
                f" | only one side filled: {self.broken}")
