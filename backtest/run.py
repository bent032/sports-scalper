"""Test every strategy on finished games. Fees and the bid/ask spread are always paid."""
import gzip, json, math, os, random, sys
from collections import defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from strategies import ALL, MAKER

LENGTH = dict(NBA=145, NCAAMB=125, NHL=155, NFL=190, NCAAF=205)


class View:
    """One team's side of a game. Team B's prices come from the same Kalshi market: buying B = buying NO on A."""
    def __init__(self, g, side):
        n = max(1, max(r[0] for r in g["rows"]) + 1)
        self.bid, self.ask, self.lo = [None] * n, [None] * n, [None] * n
        pre = []
        for m, b, a, lo, hi, vol in g["rows"]:
            if b is None or a is None:
                continue
            if side:
                b, a, lo, hi = 1 - a, 1 - b, (None if hi is None else 1 - hi), None
            if m < 0:
                pre.append((a + b) / 2)
            elif 0 < b < a < 1 and a - b <= .10:
                self.bid[m], self.ask[m] = round(b, 4), round(a, 4)
            if m >= 0:
                self.lo[m] = lo
        self.mid = [None if b is None else (a + b) / 2 for a, b in zip(self.ask, self.bid)]
        self.pre = pre[-1] if pre else .5
        self.n, self.g, self.side = n, g, side
        self.win = g["win"] if side == 0 else 1 - g["win"]
        self.p = {m: (1 - p if side else p) for m, p in g["poly"]}

    def ok(self, t):
        return 0 <= t < self.n and self.mid[t] is not None

    def frac(self, t):
        return t / LENGTH[self.g["lg"]]

    def rnd(self, t):
        return random.Random(f"{self.g['id']}{self.side}{t}").random()

    def gap(self, t, side="ask"):
        return self.p[t] - getattr(self, side)[t] if t in self.p else (-9 if side == "ask" else 0)

    def pmove(self, t):
        return self.p[t] - self.p[t - 1] if t in self.p and t - 1 in self.p else 0


def fee(p, rate=.07):
    return rate * p * (1 - p)


def play(st, views, late):
    """late = extra minutes before an order fills. 0 = the quote we saw; 1 = a full minute later."""
    out, t, busy = [], 1, -1
    while t < views[0].n and len(out) < st.n:
        for v in views:
            if t <= busy or not v.ok(t) or not st.enter(v, t):
                continue
            f = t + late
            if not v.ok(f):
                continue
            e = v.ask[f]
            cost, end = e + fee(e), None
            if st.exit:
                for x in range(f + 1, v.n):
                    if v.ok(x) and st.exit(v, x, e, f):
                        y = x + late
                        if v.ok(y):
                            end = (y, v.bid[y] - fee(v.bid[y]))
                            break
            busy, back = end or (v.n, v.win)
            busy += st.gap
            out.append((cost, back))
            break
        t += 1
    return out


def play_maker(key, views):
    """A resting bid fills only if someone trades BELOW it, so we never assume we were first in line."""
    for v in views:
        if key == "maker_favorite":
            if v.ok(1) and .55 <= v.ask[1] <= .90:
                b = v.bid[1]
                if any(v.lo[t] is not None and v.lo[t] < b - 1e-9 for t in range(2, min(17, v.n))):
                    return [(b + fee(b, .0175), v.win)]
        else:
            for t in range(5, v.n - 1, 5):
                if not v.ok(t) or not .25 <= v.mid[t] <= .75:
                    continue
                b = round(v.bid[t] - .04, 2)
                f = next((x for x in range(t + 1, min(t + 6, v.n)) if v.lo[x] is not None and v.lo[x] < b - 1e-9), None)
                if f is None:
                    continue
                for x in range(f + 1, v.n):
                    if v.ok(x) and v.bid[x] > b + .04 + 1e-9:
                        return [(b + fee(b, .0175), b + .04 - fee(b + .04, .0175))]
                    if v.ok(x) and x - f >= 15:
                        return [(b + fee(b, .0175), v.bid[x] - fee(v.bid[x]))]
                return [(b + fee(b, .0175), v.win)]
    return []


def stats(by_game):
    """Profit per $100 staked, equal dollars per trade. Error bars treat each game as one observation."""
    g = [[(b - c) / c for c, b in ts] for ts in by_game if ts]
    n = sum(map(len, g))
    if n < 2 or len(g) < 2:
        return None
    m = sum(map(sum, g)) / n
    se = math.sqrt(sum((sum(x) - m * len(x)) ** 2 for x in g) * len(g) / (len(g) - 1)) / n
    return dict(n=n, games=len(g), roi=100 * m, se=100 * se, win=sum(r > 0 for x in g for r in x) / n)


def main(path):
    games = [json.loads(x) for x in gzip.open(path, "rt")]
    games.sort(key=lambda g: g["start"])
    vs = [(View(g, 0), View(g, 1)) for g in games]
    cut = len(games) * 6 // 10
    import datetime as dt
    day = lambda g: dt.datetime.fromtimestamp(g["start"], dt.timezone.utc).date()
    print(f"{len(games)} games, {day(games[0])} to {day(games[-1])}. Older 60% / newer 40% split at {day(games[cut])}.")
    print("by league:", {l: sum(g['lg'] == l for g in games) for l in LENGTH}, "| with Polymarket prices:", sum(len(g["poly"]) > 60 for g in games))
    names = [(s.key, s.idea, lambda v, late, s=s: play(s, v, late)) for s in ALL] + \
            [(k, i, lambda v, late, k=k: play_maker(k, v)) for k, i in MAKER]
    rows = []
    for key, idea, fn in names:
        r = [fn(v, 0) for v in vs]
        a = stats(r)
        if not a:
            rows.append((key, idea, None)); continue
        lateroi = stats([fn(v, 1) for v in vs])
        lg = {l: stats([x for x, g in zip(r, games) if g["lg"] == l]) for l in LENGTH}
        rows.append((key, idea, a, stats(r[:cut]), stats(r[cut:]), lateroi, lg))
    z = 3.1                                          # about 1 false alarm in 1000, because we try so many strategies
    fm = lambda s: f"{s['roi']:+7.1f}" if s else "    n/a"
    print(f"\nProfit per $100 bet, after fees\n{'strategy':<20}{'trades':>7}{'wins':>6}{'ALL':>8}  {'95% range':<17}{'older':>7}{'newer':>8}{'1min late':>10}   verdict")
    for r in sorted(rows, key=lambda r: -(r[2]["roi"] if r[2] else -999)):
        if not r[2]:
            print(f"{r[0]:<20}  no trades"); continue
        key, idea, a, o, n, l, lg = r
        lo, hi = a["roi"] - 1.96 * a["se"], a["roi"] + 1.96 * a["se"]
        good = a["roi"] > z * a["se"] and all(s and s["roi"] > 0 for s in (o, n, l))
        verdict = "PASSES" if good else "LOSES" if hi < 0 else "maybe" if lo > 0 else "too few" if a["n"] < 60 else "not proven"
        print(f"{key:<20}{a['n']:>7}{a['win']:>6.0%}{a['roi']:>+8.1f}  {lo:>+6.1f} to {hi:<+7.1f}{fm(o)} {fm(n)}  {fm(l)}   {verdict}")
    print("\nBy league (profit per $100 | trades)")
    for r in rows:
        if r[2]:
            print(f"{r[0]:<20}" + "  ".join(f"{k}: {fm(s)} |{s['n']:>5}" if s else f"{k}:     n/a |    0" for k, s in r[6].items()))
    print("\nDo prices tell the truth? Middle price vs how often that team really won")
    for name, lo, hi in (("tip-off", 1, 2), ("halftime", None, .5), ("late", None, .85)):
        b = defaultdict(list)
        for v in vs:
            t = 1 if lo else round(hi * LENGTH[v[0].g["lg"]])
            for x in v:
                if x.ok(t) and x.mid[t] >= .5:
                    b[min(int(x.mid[t] * 10), 9)].append((x.mid[t], x.win))
        print(f"  {name:<9}" + "  ".join(f"{sum(p for p, _ in q) / len(q):.0%}->{sum(w for _, w in q) / len(q):.0%} (n={len(q)})" for _, q in sorted(b.items())))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "history.jsonl.gz")
