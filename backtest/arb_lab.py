"""Replay recorded Kalshi + Polymarket US prices through the two-app arbitrage, with and without old copies."""
import copy, glob, json, os, sys
from itertools import product
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from arbitrage import ArbEngine
CFG = json.load(open("config.json"))

runs = []
for f in sorted(glob.glob("recordings/**/ticks-*.jsonl", recursive=True)):
    rows, old = [], {}
    for line in open(f):
        try:
            s = json.loads(line)
        except ValueError:
            continue
        # Recordings before 25 Dec have no timestamp. When a copy differs from the one before, it was made after
        # we last saw the old one, so that is the oldest it can be. Later repeats of it get older and older.
        if s.get("pus") and "pus_age" not in s:
            v, (pv, seen, made) = json.dumps(s["pus"], sort_keys=True), old.get(s["game"], (None, None, None))
            if v != pv:
                made = seen
            old[s["game"]] = (v, s["t"], made)
            s["pus_age"] = None if made is None else s["t"] - made
        rows.append(s)
    n = [s["pus_age"] for s in rows if s.get("pus")]
    if n:
        runs.append(rows)
        print(os.path.basename(f), len(rows), "price checks |", len(n), "with Polymarket US, of which fresh (5s or newer):",
              sum(a is not None and a <= 5 for a in n), "|", len({s["game"] for s in rows}), "games")


def go(**kw):
    out, tot = [], dict(signals=0, missed=0, broken=0, gaps=0)
    for rows in runs:
        c = copy.deepcopy(CFG)
        delay = kw.get("delay", c["fill_delay_seconds"])
        c["fill_delay_seconds"] = delay
        c["arbitrage"].update({k: v for k, v in kw.items() if k != "delay"})
        e, last = ArbEngine(c), {}
        for s in rows:
            if "result" not in s:
                last[s["game"]] = s
            e.step(s)
        e.finish(last)
        out += e.trades
        for k in ("signals", "missed", "broken"):
            tot[k] += getattr(e, k)
        tot["gaps"] += e.gaps["after fees"]
    return out, tot


def line(name, **kw):
    tr, t = go(**kw)
    print(f"{name:<44} gaps after fees {t['gaps']:>3}  orders {t['signals']:>3}  nothing filled {t['missed']:>3}  one side {t['broken']:>3}  "
          f"trades {len(tr):>3}  profit {sum(x['pnl'] for x in tr):>+8.2f}  games {len({x['game'] for x in tr})}")


print("\nTrusting old copies (what the first version did)")
line("any age", max_quote_age=9999, min_edge=.01, size_share=1.0)
line("any age, 2c edge, half size", max_quote_age=9999)
print("\nOnly fresh prices")
for a, w, m in product([3, 5, 8], [0, 4], [.01, .02]):
    line(f"{a}s or newer, gap open {w}s+, edge {m * 100:.0f}c", max_quote_age=a, min_gap_age_seconds=w, min_edge=m)
