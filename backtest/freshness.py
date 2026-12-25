"""Are the prices we read live, or old copies? Checks recordings first, then the live feeds."""
import glob, json, os, statistics as st, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import feeds

print("RECORDINGS: seconds a price-and-size snapshot stays identical while the game is live")
for f in sorted(glob.glob("recordings/**/ticks-*.jsonl", recursive=True)):
    by = {}
    for l in open(f):
        try:
            s = json.loads(l)
        except ValueError:
            continue
        if s.get("live"):
            by.setdefault(s["game"], []).append(s)
    n = sum(map(len, by.values()))
    if n < 300:
        continue
    print(os.path.basename(f), n, "checks")
    for key in ("kalshi", "ref", "pus"):
        runs, miss = [], 0
        for ss in by.values():
            cur = t0 = prev = None
            for s in ss:
                v = s.get(key)
                if not v or not any(v.values()):
                    miss += 1
                    continue
                v = json.dumps(v, sort_keys=True)
                if v != cur:
                    if cur is not None:
                        runs.append(prev - t0)
                    cur, t0 = v, s["t"]
                prev = s["t"]
        if runs:
            q = sorted(runs)
            print(f"  {key:<7} missing {miss / n:>4.0%} | unchanged for: median {st.median(q):.0f}s, 90% under {q[int(.9 * len(q))]:.0f}s, max {q[-1]:.0f}s")

print("\nLIVE FEEDS: same market asked every 3 seconds")


def ask(name, fn, n=12):
    print(name)
    for _ in range(n):
        r = fn()
        h = r.headers
        try:
            d = r.json()
        except ValueError:
            d = {}
        m = d.get("marketData", {}) if isinstance(d, dict) else {}
        print("  ", time.strftime("%H:%M:%S", time.gmtime()), r.status_code, {k: h.get(k) for k in ("cache-control", "age", "cf-cache-status", "x-cache", "retry-after") if h.get(k)},
              "book time", m.get("transactTime"), "hash", hash(r.text) % 9999)
        time.sleep(3)


us = {}
try:
    us = feeds.pus_games(["NBA", "NFL"])
except Exception as e:
    print("Polymarket US:", type(e).__name__, str(e)[:100])
if us:
    g = sorted(us)[0]
    ask(f"Polymarket US {g}", lambda: feeds.S.get(f"{feeds.PUS}/v1/markets/{us[g]['slug']}/book", timeout=8))
k, _ = feeds.kalshi_games("NBA")
g = sorted(k)[0]
ask(f"Kalshi {g}", lambda: feeds.S.get(f"{feeds.KALSHI}/markets/orderbooks", params={"tickers": list(k[g].values())}, timeout=8), 6)
p = feeds.poly_games(["NBA"])
g = next(x for x in sorted(p) if x in k)
ask(f"Polymarket.com {g}", lambda: feeds.S.post(f"{feeds.CLOB}/books", json=[{"token_id": t} for t in p[g].values()], timeout=8), 6)
