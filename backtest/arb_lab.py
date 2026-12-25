"""Replay recorded Kalshi + Polymarket US prices through different versions of the two-app arbitrage."""
import copy, glob, json, os, sys
from itertools import product
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from arbitrage import ArbEngine
CFG = json.load(open("config.json"))

runs = []
for f in sorted(glob.glob("recordings/**/ticks-*.jsonl", recursive=True)):
    rows = []
    for line in open(f):
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    both = sum(bool(s.get("pus")) for s in rows)
    if both:
        runs.append(rows)
        print(os.path.basename(f), len(rows), "price checks,", both, "with both apps,", len({s["game"] for s in rows}), "games")


def go(**kw):
    out, tot = [], dict(signals=0, missed=0, broken=0)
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
        for k in tot:
            tot[k] += getattr(e, k)
    return out, tot


def line(name, **kw):
    tr, t = go(**kw)
    bad = [x for x in tr if x["why"] == "one side missed"]
    print(f"{name:<58} orders {t['signals']:>3}  nothing filled {t['missed']:>3}  one side {t['broken']:>3}  trades {len(tr):>3}  "
          f"profit {sum(x['pnl'] for x in tr):>+8.2f}  worst {min([x['pnl'] for x in tr], default=0):>+7.2f}  games {len({x['game'] for x in tr})}")


print("\nOne change at a time")
base = dict(min_edge=.01, min_gap_age_seconds=4, size_share=1.0, max_slip=0.0, one_at_a_time=False)
line("old version", **base)
for k, v in dict(one_at_a_time=[True], max_slip=[.01, .02], size_share=[.5, .25], min_edge=[.02, .03, .05], min_gap_age_seconds=[0, 8, 15, 30]).items():
    for x in v:
        line(f"old + {k}={x}", **{**base, k: x})
print("\nTogether")
for one, sl, sh, me, age in product([False, True], [0, .01], [.5], [.01, .02, .03], [4, 10]):
    line(f"one_at_a_time={one} slip={sl} share={sh} edge={me} age={age}", one_at_a_time=one, max_slip=sl, size_share=sh, min_edge=me, min_gap_age_seconds=age)
print("\nHow much does order delay matter? (one at a time, slip 1c, share .5, edge 2c)")
for d in (0.5, 1, 3, 5, 8):
    line(f"delay {d}s per order", delay=d, one_at_a_time=True, max_slip=.01, size_share=.5, min_edge=.02, min_gap_age_seconds=4)

print("\nWhat happened around the biggest gaps (asks in cents: Kalshi | Polymarket US; sizes)")
for rows in runs:
    by = {}
    for s in rows:
        if s.get("pus") and s.get("kalshi") and all(s["kalshi"].values()) and all(s["pus"].values()):
            by.setdefault(s["game"], []).append(s)
    e = ArbEngine(CFG)
    shown = 0
    for g, ss in by.items():
        prev = -99
        for i, s in enumerate(ss):
            k, u = s["kalshi"], s["pus"]
            a, b = sorted(k)
            x = max(e.edge(k[a]["ask"], u[b]["ask"], 1), e.edge(k[b]["ask"], u[a]["ask"], 1))
            if x >= .02 and s["t"] - prev > 60 and shown < 14:
                prev, shown = s["t"], shown + 1
                print(g, f"edge {x * 100:.1f}c", s.get("score"))
                for z in ss[max(0, i - 3):i + 9]:
                    kk, uu = z["kalshi"][a], z["pus"][a]
                    print(f"   {z['t'] - s['t']:>+6.1f}s  K {kk['bid'] * 100:>4.0f}/{kk['ask'] * 100:<4.0f} | US {uu['bid'] * 100:>4.0f}/{uu['ask'] * 100:<4.0f}  sizes {kk['bid_sz']:.0f}/{kk['ask_sz']:.0f} | {uu['bid_sz']:.0f}/{uu['ask_sz']:.0f}")
