"""Pretend arbitrage: cover both teams for less than $1 in total, because one of them has to pay $1.

KalshiArb uses only Kalshi. ArbEngine uses Kalshi + Polymarket US (needs use_polymarket_us in config.json)."""
from collections import defaultdict
from engine import bet_share, fee, unit_fee


def pus_fee(qty, price, rate):
    """Polymarket US taker fee, rounded to the nearest cent."""
    return round(round(rate * qty * price * (1 - price), 6), 2)


class ArbEngine:
    name = "two_app_arb"
    wallets = ("kalshi", "pus")                   # money can't jump between apps mid-game
    places = ("Kalshi", "Polymarket US")

    def __init__(self, cfg, on_trade=None):
        self.c = {**cfg, **cfg["arbitrage"]}
        self.start = float(cfg["starting_balance"])
        self.cash = {w: self.start / len(set(self.wallets)) for w in self.wallets}
        self.pos, self.pending, self.cool = {}, {}, {}
        self.trades, self.signals, self.missed, self.broken = [], 0, 0, 0
        self.gaps = {"before fees": 0, "after fees": 0}
        self._in = defaultdict(dict)
        self.best = None
        self.since = {}
        self.quotes = {"fresh": 0, "old": 0}
        self.on_trade = on_trade or (lambda t: None)

    @property
    def halted(self):
        return sum(t["pnl"] for t in self.trades) <= -self.start * self.c["daily_loss_halt_pct"]

    def views(self, s):
        """Prices of both teams at the first place and at the second place."""
        # Polymarket US hands out copies that can be 10-30 seconds old. Comparing one with a live Kalshi price
        # shows gaps that don't exist, so only a copy known to be fresh counts.
        age = s.get("pus_age")
        fresh = age is not None and age <= self.c["max_quote_age"]
        if s.get("pus"):
            self.quotes["fresh" if fresh else "old"] += 1
        return s.get("kalshi") or {}, (s.get("pus") or {}) if fresh else {}

    def made(self, s):
        """When the second place's prices were true."""
        return s["t"] - (s.get("pus_age") or 0)

    def fee2(self, q, px, mult):
        return pus_fee(q, px, self.c["polymarket_us_fee"])

    def unit2(self, px, mult):
        return self.c["polymarket_us_fee"] * px * (1 - px)

    def edge(self, ka, pa, mult):
        return 1 - ka - pa - unit_fee(ka, mult) - self.unit2(pa, mult)

    def step(self, s):
        g, t = s["game"], s["t"]
        if s.get("result"):
            self.pending.pop(g, None)
            for p in self.pos.pop(g, []):
                venue = self.wallets[p["kteam"] != s["result"]]
                self.cash[venue] += p["qty"]
                self._record(g, t, p, 1.0, "settled")
            return
        k, u = ({x: b for x, b in v.items() if b} for v in self.views(s))
        mult = s.get("mult", 1.0)
        if g in self.pending:
            if t >= self.pending[g]["due"]:
                self._fill(g, t, k, u, mult, self.made(s))
            return
        if not s.get("live") or len(k) != 2 or len(u) != 2 or set(k) != set(u):
            return
        a, b = sorted(k)
        # Two ways to cover both teams: A at the first place + B at the second, or the reverse.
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
        share = self.c["size_share"]              # leave some contracts for others: the full size is rarely still there
        pct = bet_share(self.c, (e - self.c["min_edge"]) / .03)      # 3c more profit than needed = full size
        q = int(min(self.start * pct / (ka + pa), k[kt]["ask_sz"] * share, u[ut]["ask_sz"] * share,
                    *((self.cash["kalshi"] * .95 / (ka + pa),) if len(self.cash) == 1 else
                      (self.cash["kalshi"] * .95 / ka, self.cash["pus"] * .95 / pa))))
        if q >= 1:
            self.signals += 1
            self.pending[g] = dict(kteam=kt, uteam=ut, ka=ka, pa=pa, qty=q, edge=round(e, 4), pct=pct, due=t + self.c["fill_delay_seconds"])

    def _fill(self, g, t, k, u, mult, made):
        o = self.pending[g]
        q = o["qty"]
        ok = lambda b, limit: bool(b) and b["ask"] <= limit + 1e-9 and b["ask_sz"] >= q
        if "kb" not in o:
            o["kb"] = k.get(o["kteam"])           # the first place is judged the moment the order arrives
        kb, ub = o["kb"], u.get(o["uteam"]) if made >= o["due"] else None     # a copy from before the order proves nothing
        if ub is None and t < o["due"] + 30:
            return                                # no fresh price yet: wait for one, don't trust an old copy
        del self.pending[g]
        self.cool[g] = t + self.c["cooldown_seconds"]
        k_ok, u_ok = ok(kb, o["ka"]), ok(ub, o["pa"])
        if not k_ok and not u_ok:
            self.missed += 1
            return
        p = dict(kteam=o["kteam"], uteam=o["uteam"], qty=q, t=t, edge=o["edge"], pct=o["pct"])
        if k_ok and u_ok:
            return self._lock(g, p, kb["ask"], ub["ask"], mult)
        # Only one side filled: the real danger. Take the cheaper way out at today's prices, each made 1c worse
        # to be careful: buy the other side anyway, or sell back what we got.
        self.broken += 1
        now_k = k.get(o["kteam"])
        paid, bid, other = (kb["ask"], (now_k or kb)["bid"], ub) if k_ok else (ub["ask"], ub["bid"], now_k)
        f = (lambda px: fee(q, px, mult), lambda px: self.fee2(q, px, mult))
        f_have, f_other = f if k_ok else f[::-1]
        back = max(bid - .01, 0)
        dump = q * (back - paid) - f_have(paid) - f_have(back)
        if other:
            px = min(other["ask"] + .01, .99)
            finish = q * (1 - paid - px) - f_have(paid) - f_other(px)
            wallet = self.wallets[1 if k_ok else 0]
            if finish >= dump and self.cash[wallet] >= q * px + f_other(px):
                return self._lock(g, p, *((paid, px) if k_ok else (px, paid)), mult)
        self.cash[self.wallets[0 if k_ok else 1]] += dump
        self._record(g, t, {**p, "cost": paid, "fees": f_have(paid) + f_have(back)}, back, "one side missed")

    def _lock(self, g, p, ka, pa, mult):
        q = p["qty"]
        fk, fu = fee(q, ka, mult), self.fee2(q, pa, mult)
        self.cash[self.wallets[0]] -= q * ka + fk
        self.cash[self.wallets[1]] -= q * pa + fu
        self.pos.setdefault(g, []).append({**p, "cost": round(ka + pa, 4), "fees": fk + fu})

    def _record(self, g, t, p, out, why):
        tr = dict(variant=self.name, bet_pct=p["pct"], game=g, team=f"{p['kteam']} ({self.places[0]}) + {p['uteam']} ({self.places[1]})",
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
        return (f"  {self.name} gaps seen: {self.gaps['before fees']} before fees, {self.gaps['after fees']} after fees"
                f" | best {'n/a' if self.best is None else format(self.best * 100, '+.1f') + 'c per $1 pair'}"
                f" | only one side filled: {self.broken}"
                + (f" | Polymarket US prices: {self.quotes['fresh']} fresh, {self.quotes['old']} too old" if any(self.quotes.values()) else ""))


class KalshiArb(ArbEngine):
    """Each game has two Kalshi markets, one per team. They should agree. When they don't, cover both teams:
    YES on both, or NO on both (NO on one team pays when the other wins)."""
    name = "kalshi_arb"
    wallets = ("kalshi", "kalshi")
    places = ("market 1", "market 2")

    def made(self, s):
        return s["t"]

    def views(self, s):
        k = s.get("kalshi") or {}
        if len(k) != 2 or not all(k.values()):
            return {}, {}
        a, b = sorted(k)
        no = lambda m: dict(bid=round(1 - m["ask"], 4), bid_sz=m["ask_sz"], ask=round(1 - m["bid"], 4), ask_sz=m["bid_sz"])
        return {a: k[a], b: no(k[a])}, {b: k[b], a: no(k[b])}

    def fee2(self, q, px, mult):
        return fee(q, px, mult)

    def unit2(self, px, mult):
        return unit_fee(px, mult)
