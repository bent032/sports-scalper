"""Download finished games: Kalshi 1-minute prices, start times from ESPN, Polymarket.com prices where available."""
import gzip, json, os, random, sys, threading, time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import feeds
from feeds import S, KALSHI, GAMMA, ESPN, ESPN_PATH, ET

DAYS = int(os.environ.get("DAYS", 75))
LEAGUES = os.environ.get("LEAGUES", "NFL,NBA,NHL,NCAAMB,NCAAF").split(",")
OUT = "history.jsonl.gz"
BUDGET = float(os.environ.get("BUDGET", 22)) * 60       # stop downloading after this long and use what we have
seen, lock, slot = Counter(), threading.Lock(), {}


def pace(url, per_second=9):
    """Space requests out per site instead of hammering it and being told to wait."""
    host = url.split("/")[2]
    with lock:
        at = max(time.time(), slot.get(host, 0))
        slot[host] = at + 1 / per_second
    time.sleep(max(0, at - time.time()))


def get(url, tries=6, **p):
    for i in range(tries):
        pace(url)
        try:
            r = S.get(url, params=p, timeout=30)
            seen[f"{url.split('/')[2]} {r.status_code}"] += 1
            if r.status_code == 200:
                return r.json()
            if r.status_code not in (429, 500, 502, 503, 504):
                r.raise_for_status()
        except (OSError, ValueError) as e:
            if getattr(getattr(e, "response", None), "status_code", 500) in (400, 403, 404, 410):
                raise
        time.sleep(min(0.5 * 2 ** i, 6))
    raise RuntimeError(f"gave up on {url}")


def ts(iso):
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())


def espn(lg, pool):
    days = [(datetime.now(ET) - timedelta(days=d)).strftime("%Y%m%d") for d in range(DAYS + 1)]
    extra = feeds.ESPN_EXTRA.get(lg, {})
    out = {}
    pages = list(pool.map(lambda d: get(ESPN.format(ESPN_PATH[lg]), dates=d, **extra), days))
    for d in pages:
        for t in [x["team"] for ev in d.get("events", []) for x in ev["competitions"][0]["competitors"]] if lg in feeds.GROUP else []:
            feeds.learn(lg, t)
    for d in pages:
        g = feeds.parse_espn(lg, d)
        st = {}
        for ev in d.get("events", []):
            one = feeds.parse_espn(lg, {"events": [ev]})
            for k in one:
                st[k] = ts(ev["date"])
        out.update({k: st[k] for k, v in g.items() if v["state"] == "post"})
    return out


def kalshi(lg):
    since, cur, out, n = int(time.time()) - DAYS * 86400, "", {}, 0
    while True:
        d = get(f"{KALSHI}/events", series_ticker=f"KX{lg}GAME", status="settled", with_nested_markets="true",
                limit=200, min_close_ts=since, cursor=cur)
        for ev in d["events"]:
            n += 1
            g = feeds.parse_kalshi_event(lg, ev)
            if not g:
                continue
            mk = {m["ticker"]: m for m in ev["markets"]}
            a = sorted(g[1])[0]
            m = mk[g[1][a]]
            if m.get("result") in ("yes", "no"):
                out[g[0]] = dict(ticker=m["ticker"], a=a, win=int(m["result"] == "yes"), close=ts(m["close_time"]))
        cur = d.get("cursor")
        if not cur:
            return out, n


def poly(lg):
    if lg not in ("NFL", "NBA", "NHL"):
        return {}
    since, out = (datetime.now(timezone.utc) - timedelta(days=DAYS)).strftime("%Y-%m-%dT00:00:00Z"), {}
    for off in range(0, 5000, 100):
        page = get(f"{GAMMA}/markets", sports_market_types="moneyline", tag_id=feeds.POLY_TAG[lg], closed="true",
                   end_date_min=since, limit=100, offset=off)
        out.update(filter(None, (feeds.parse_poly_market(lg, m) for m in page)))
        if len(page) < 100:
            break
    return out


def f(x):
    return None if x is None else float(x)


def one(job):
    gid, lg, k, start, tok = job
    if time.time() > one.stop:
        return None
    lo, hi = start - 3600, min(k["close"], start + 5 * 3600)
    try:
        c = get(f"{KALSHI}/series/KX{lg}GAME/markets/{k['ticker']}/candlesticks", start_ts=lo, end_ts=hi, period_interval=1)["candlesticks"]
    except Exception:
        return None
    rows = []
    for x in c:
        b, a, p = x.get("yes_bid") or {}, x.get("yes_ask") or {}, x.get("price") or {}
        rows.append([(x["end_period_ts"] - start) // 60, f(b.get("close_dollars")), f(a.get("close_dollars")),
                     f(p.get("low_dollars")), f(p.get("high_dollars")), f(x.get("volume_fp")) or 0])
    ph = []
    if tok and time.time() - start < 15 * 86400:     # Polymarket only keeps 1-minute prices for a week or two
        try:
            d = get("https://data-api.polymarket.com/v2/prices-history", token_id=tok, start=lo, end=hi, bucket_seconds=60)["data"]
            # A bucket's price is only known once that minute is over. This also drops the final 0/1 payout point.
            ph = [[-((start - h["timestamp"] - 60) // 60), h["price"]] for h in d if h["resolution_seconds"] == 60]
        except Exception as x:
            seen[f"poly {type(x).__name__}"] += 1
    return dict(id=gid, lg=lg, start=start, win=k["win"], close=(k["close"] - start) // 60, rows=rows, poly=ph)


if __name__ == "__main__":
    pool, jobs = ThreadPoolExecutor(10), []
    print("oldest data on the live endpoint:", get(f"{KALSHI}/historical/cutoff"))
    for lg in LEAGUES:
        e = espn(lg, pool)
        k, n = kalshi(lg)
        try:
            p = poly(lg)
        except Exception as x:
            print("poly", lg, x); p = {}
        both = sorted(set(e) & set(k))
        print(f"{lg}: ESPN finished {len(e)}, Kalshi settled {n} (readable {len(k)}), matched {len(both)}, with Polymarket {sum(g in p for g in both)}", flush=True)
        jobs += [(g, lg, k[g], e[g], p[g][k[g]["a"]] if g in p else None) for g in both]
    # Pro leagues first, random order inside each group, so running out of time doesn't favor any dates.
    random.Random(1).shuffle(jobs)
    jobs.sort(key=lambda j: j[1] == "NCAAMB")
    one.stop, t0 = time.time() + BUDGET, time.time()
    ok = 0
    with gzip.open(OUT, "wt") as fh:
        for i, r in enumerate(pool.map(one, jobs)):
            if i % 200 == 0:
                print(f"{i}/{len(jobs)} after {time.time() - t0:.0f}s, saved {ok}", dict(seen), flush=True)
            if r and len(r["rows"]) > 30:
                ok += 1
                fh.write(json.dumps(r) + "\n")
                if ok in (1, 400):
                    print("sample", r["id"], r["close"], len(r["rows"]), r["rows"][60:64], "poly", len(r["poly"]), r["poly"][:3], flush=True)
    print("saved", ok, "of", len(jobs), "games,", os.path.getsize(OUT) // 1024, "KB")
