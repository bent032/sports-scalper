"""Strategy and pretend broker. Live runs, replays and simulations all go through Engine.step()."""
import math
from collections import defaultdict, deque


def fee(qty, price, mult=1.0):
    """Kalshi taker fee, rounded up to the next cent."""
    return math.ceil(round(mult * 0.07 * qty * price * (1 - price) * 100, 6)) / 100


def unit_fee(price, mult=1.0):
    return mult * 0.07 * price * (1 - price)


def bet_share(cfg, sure):
    """How much of the balance to bet: bet_min when a trade only just qualifies (sure=0), bet_max when it looks
    strong (sure=1), and in between for the rest."""
    return round(cfg["bet_min"] + (cfg["bet_max"] - cfg["bet_min"]) * min(max(sure, 0), 1), 4)


class Engine:
    def __init__(self, name, cfg, on_trade=None):
        self.name, self.c = name, {**cfg, **cfg["variants"][name]}
        self.cash = self.start = float(cfg["starting_balance"])
        self.hist = defaultdict(deque)
        self.pos, self.pending, self.cool = {}, {}, {}
        self.trades, self.missed, self.signals = [], 0, 0
        self.on_trade = on_trade or (lambda t: None)

    @property
    def halted(self):
        return sum(t["pnl"] for t in self.trades) <= -self.start * self.c["daily_loss_halt_pct"]

    # A snapshot: {t, game, live, mult, kalshi:{team:{bid,ask,bid_sz,ask_sz}}, ref:{team:{mid,spread}}, books:{team:p}}
    def step(self, s):
        g, t = s["game"], s["t"]
        k = {x: b for x, b in (s.get("kalshi") or {}).items() if b}
        ref = {x: r["mid"] for x, r in (s.get("ref") or {}).items() if r and r["spread"] <= self.c["max_ref_spread"]}
        if s.get("result"):                       # game settled: winner pays $1, loser $0
            self.pending.pop(g, None)
            if g in self.pos:
                self._sell(g, t, 1.0 if s["result"] == self.pos[g]["team"] else 0.0, None, "settled", 0)
            return
        self._fill(g, t, k, s.get("mult", 1.0))
        if g in self.pos:
            self._manage(g, t, k, ref)
        elif g not in self.pending and s.get("live") and not self.halted and t >= self.cool.get(g, 0):
            self._look(g, t, k, ref, s)
        h = self.hist[g]
        h.append((t, ref, {x: (b["bid"] + b["ask"]) / 2 for x, b in k.items()}))
        while h and t - h[0][0] > self.c["lookback_seconds"]:
            h.popleft()

    def edge(self, ask, fair, spread, mult):
        """Expected profit per contract after crossing the spread twice and paying two fees."""
        out = fair - spread / 2
        return out - ask - unit_fee(ask, mult) - unit_fee(min(max(out, 0), 1), mult)

    def _look(self, g, t, k, ref, s):
        c, best = self.c, None
        h = self.hist[g]
        for tm, b in k.items():
            spread = b["ask"] - b["bid"]
            if tm not in ref or not c["price_min"] <= b["ask"] <= c["price_max"] or not 0 <= spread <= c["max_kalshi_spread"]:
                continue
            e = self.edge(b["ask"], ref[tm], spread, s.get("mult", 1.0))
            if e < c["min_edge"]:
                continue
            bk = (s.get("books") or {}).get(tm)
            if bk is not None and ref[tm] - bk > c["max_book_disagreement"]:
                continue
            if c["min_ref_move"] > 0:             # the other platform must have moved FIRST
                old = next((x for x in h if tm in x[1] and tm in x[2]), None)
                if not old:
                    continue
                moved, followed = ref[tm] - old[1][tm], (b["bid"] + b["ask"]) / 2 - old[2][tm]
                if moved < c["min_ref_move"] - 1e-9 or not -0.01 <= followed <= moved / 2:
                    continue
            if best is None or e > best[0]:
                best = (e, tm, b["ask"], ref[tm])
        if best:
            e, tm, ask, fair = best
            pct = bet_share(c, (e - c["min_edge"]) / .03)      # 3c more profit than needed = full size
            qty = int(self.cash * pct / ask)
            if qty >= 1:
                self.signals += 1
                self.pending[g] = dict(kind="buy", team=tm, limit=ask, qty=qty, due=t + c["fill_delay_seconds"],
                                       edge=round(e, 4), fair=fair, pct=pct)

    def _fill(self, g, t, k, mult):
        o = self.pending.get(g)
        if not o or t < o["due"]:
            return
        b = k.get(o["team"])
        if o["kind"] == "buy":
            del self.pending[g]
            # The price must STILL be there after the delay, with enough contracts on offer.
            q = min(o["qty"], int(b["ask_sz"])) if b and b["ask"] <= o["limit"] + 1e-9 else 0
            if q < 1:
                self.missed += 1
                self.cool[g] = t + 5
                return
            f = fee(q, b["ask"], mult)
            self.cash -= q * b["ask"] + f
            self.pos[g] = dict(team=o["team"], qty=q, entry=b["ask"], t=t, fees=f, edge=o["edge"], fair=o["fair"], mult=mult, pct=o["pct"])
        elif b and b["bid_sz"] >= 1:
            del self.pending[g]
            self._sell(g, t, b["bid"], b["bid_sz"], o["why"], mult)

    def _manage(self, g, t, k, ref):
        if g in self.pending:
            return
        p, c = self.pos[g], self.c
        b, fair = k.get(p["team"]), ref.get(p["team"])
        why = None
        if fair is not None and fair <= p["entry"] - c["stop"]:
            why = "stop"
        elif b and fair is not None and b["bid"] >= fair - 0.01:
            why = "gap closed"
        elif t - p["t"] >= c["max_hold_seconds"]:
            why = "time limit"
        if why:
            self.pending[g] = dict(kind="sell", team=p["team"], why=why, due=t + c["fill_delay_seconds"])

    def _sell(self, g, t, price, size, why, mult):
        p = self.pos[g]
        q = p["qty"] if size is None else min(p["qty"], int(size))
        part = p["fees"] * q / p["qty"]           # share of the entry fee
        f = fee(q, price, mult)
        self.cash += q * price - f
        tr = dict(variant=self.name, bet_pct=p["pct"], game=g, team=p["team"], opened=round(p["t"], 1), closed=round(t, 1), qty=q,
                  entry=p["entry"], exit=price, fees=round(part + f, 4),
                  pnl=round(q * (price - p["entry"]) - part - f, 4), expected_edge=p["edge"], why=why)
        self.trades.append(tr)
        self.on_trade(tr)
        if q == p["qty"]:
            del self.pos[g]
            self.cool[g] = t + self.c["cooldown_seconds"]
        else:
            p["qty"] -= q
            p["fees"] -= part

    def finish(self, last):
        """End of a run: close what's still open at the last seen bid (or 0 if there was none)."""
        self.pending.clear()
        for g in list(self.pos):
            s = last[g]
            b = (s.get("kalshi") or {}).get(self.pos[g]["team"])
            self._sell(g, s["t"], b["bid"] if b else 0.0, None, "run ended", s.get("mult", 1.0))


def score_card(trades, name):
    """Totals plus a 95% range for profit per game. Games are the unit: trades inside one game are related."""
    import random
    ts = [t for t in trades if t["variant"] == name]
    if not ts:
        return dict(variant=name, trades=0)
    by = defaultdict(float)
    for t in ts:
        by[t["game"]] += t["pnl"]
    v, rnd = list(by.values()), random.Random(1)
    boots = sorted(sum(rnd.choices(v, k=len(v))) / len(v) for _ in range(2000))
    lo, hi = boots[50], boots[1949]
    need = 300 if name.endswith(("_81", "longshot")) else 100      # hold-to-the-end results swing a lot more
    if len(ts) < need or len(v) < 30:
        verdict = f"TOO EARLY ({len(ts)}/{need} trades, {len(v)}/30 games)"
    else:
        verdict = "PROMISING" if lo > 0 else "LOSING" if hi < 0 else "NO CLEAR EDGE"
    return dict(variant=name, trades=len(ts), games=len(v), win_rate=sum(t["pnl"] > 0 for t in ts) / len(ts),
                pnl=sum(t["pnl"] for t in ts), fees=sum(t["fees"] for t in ts), lo=lo, hi=hi, verdict=verdict)


def print_cards(trades, names):
    print(f"\n{'version':<12}{'trades':>7}{'games':>7}{'wins':>7}{'profit':>10}{'fees':>9}   95% range per game    verdict")
    for n in names:
        r = score_card(trades, n)
        if not r["trades"]:
            print(f"{n:<12}{0:>7}   no trades")
            continue
        print(f"{n:<12}{r['trades']:>7}{r['games']:>7}{r['win_rate']:>7.0%}{r['pnl']:>+10.2f}{r['fees']:>9.2f}"
              f"   {r['lo']:>+7.2f} to {r['hi']:>+7.2f}    {r['verdict']}")
