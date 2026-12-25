"""Paper-only sports scalper and arbitrage bot.  python bot.py check | run --minutes 60 | replay | report | settle | simulate | speed"""
import argparse, csv, glob, gzip, json, os, random, time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import feeds
from arbitrage import ArbEngine, KalshiArb
from engine import Engine, print_cards
from holds import HoldRule, finished

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(HERE, "config.json")))
PUS_LEAGUES = [x for x in CFG["leagues"] if x in ("NFL", "NBA", "NHL")] if CFG["use_polymarket_us"] else []
NAMES = [*CFG["hold_rules"], *CFG["variants"], "kalshi_arb"] + (["two_app_arb"] if PUS_LEAGUES else [])
FIELDS = "variant game team opened closed qty entry exit fees pnl expected_edge why".split()


def attempt(label, fn, *a):
    try:
        return fn(*a)
    except Exception as e:
        print(f"  ! {label}: {type(e).__name__}: {str(e)[:160]}", flush=True)
        return None


def check():
    """Phase 1: can we reach every feed, and do the games line up?"""
    ok, total = True, 0
    for lg in filter(feeds.GROUP.get, CFG["leagues"]):
        attempt(f"ESPN {lg} teams", feeds.learn_names, lg)
    pm = {}
    for lg in CFG["leagues"]:
        r = attempt(f"Polymarket {lg}", feeds.poly_games, [lg])
        ok &= r is not None
        pm.update(r or {})
    us = attempt("Polymarket US", feeds.pus_games, PUS_LEAGUES)
    if us is None:
        print("  ! The two-app arbitrage will sit out. Everything else still runs.")
        print("    reason given:", attempt("asking why", feeds.pus_refusal))
    us = us or {}
    with ThreadPoolExecutor(8) as pool:
        for lg in CFG["leagues"]:
            k = attempt(f"Kalshi {lg}", feeds.kalshi_games, lg)
            sc = attempt(f"ESPN {lg}", feeds.scores, lg)
            mult = attempt(f"Kalshi {lg} fees", feeds.fee_multiplier, lg)
            ok &= None not in (k, sc, mult)
            games, bad = k or ({}, [])
            sc = sc or {}
            both = [g for g in games if g in pm]
            total += len(both)
            print(f"\n{lg}: Kalshi {len(games)} games | Polymarket {sum(g.startswith(lg) for g in pm)} | "
                  f"matched: {len(both)}{f' (also on Polymarket US: {sum(g in us for g in both)})' if PUS_LEAGUES else ''} | ESPN today {len(sc)} ({sum(x['state'] == 'in' for x in sc.values())} live) | fee x{mult}")
            if us and lg in PUS_LEAGUES and both and not any(g in us for g in both):
                print(f"  ! Polymarket US answered, but none of its {lg} games were recognized. Its listings may have changed.")
            if bad and lg in feeds.GROUP:
                print(f"  {len(bad)} other Kalshi games skipped (more than 3 days away, or a name that didn't match): {bad[:8]}")
            elif bad:
                print("  could not read these Kalshi events:", bad[:5])
            for g in [g for g in both if g in sc][:4] or both[:2]:
                kb = attempt("order book", feeds.kalshi_books, games[g].values(), pool) or {}
                pb = attempt("Polymarket book", feeds.poly_books, list(pm[g].values())) or {}
                ub = (feeds.pus_books({g: us[g]}, pool).get(g) if g in us else None) or ({}, None)
                print(" ", g, sc.get(g, {}).get("state", ""))
                for tm, tk in games[g].items():
                    print(f"    {tm:<15} Kalshi {kb.get(tk)}   Polymarket.com {pb.get(pm[g][tm])}" + (f"   Polymarket US {ub[0].get(tm)}" if PUS_LEAGUES else ""))
    if feeds.PUS_LOG:
        print("\nPolymarket US answers:", dict(feeds.PUS_LOG))
    print("\nSportsbook key:", "set" if os.environ.get("ODDS_API_KEY") else "not set (optional)")
    if ok and not total:
        ok = False
        print("  ! Every feed answered, but no game matched between Kalshi and Polymarket.com")
    print("CHECK", "PASSED" if ok else "FAILED: see the ! lines above")
    return 0 if ok else 1


def pus_age(book, now):
    return round(max(now - book[1], 0), 1) if book and book[1] else None


def pus_turn(games, ordering, asked, most=2):
    """Polymarket US cuts us off when asked too often, so ask about two games per check: games with an order
    in progress first, then whichever has waited longest."""
    turn = sorted(games, key=lambda g: (g not in ordering, asked.get(g, 0)))[:most]
    asked.update({g: time.time() for g in turn})
    return turn


def engines(on_trade=None):
    return [HoldRule(n, CFG, on_trade) for n in CFG["hold_rules"]] + [Engine(n, CFG, on_trade) for n in CFG["variants"]] + [KalshiArb(CFG, on_trade)] \
        + ([ArbEngine(CFG, on_trade)] if PUS_LEAGUES else [])


def discover(kal, pm, us):
    """Refresh the list of games. Runs in the background, so price checks don't pause for it."""
    for lg in filter(feeds.GROUP.get, CFG["leagues"]):
        attempt(f"ESPN {lg} teams", feeds.learn_names, lg)
    for lg in CFG["leagues"]:
        r = attempt(f"Kalshi {lg}", feeds.kalshi_games, lg)
        if r:
            kal.update(r[0])
        pm.update(attempt(f"Polymarket {lg}", feeds.poly_games, [lg]) or {})
    if PUS_LEAGUES:
        us.update(attempt("Polymarket US", feeds.pus_games, PUS_LEAGUES) or {})


class Speed:
    """Checks prices several times a second. If a site says "too many requests", it slows down, then speeds up again."""
    def __init__(self):
        self.gap = self.base = CFG["poll_seconds"]
        self.took, self.errors, self.ticks, self.busy, self.said = [], Counter(), 0, 0.0, 0

    def one(self, site, fn, *a):
        try:
            return fn(*a)
        except Exception as e:
            code = getattr(getattr(e, "response", None), "status_code", type(e).__name__)
            self.errors[f"{site} {code}"] += 1
            if code == 429:
                self.gap = min(max(self.gap * 2, .5), 4)
            if time.time() - self.said > 60:       # one line a minute at most
                self.said = time.time()
                print(f"  ! {site}: {code}", flush=True)
            return None

    def fetch(self, tickers, tokens):
        """Ask both sites at the same moment, so a gap is real and not just a timing difference."""
        t0 = time.time()
        f = POOL.submit(self.one, "Polymarket", feeds.poly_books, tokens)
        kb = self.one("Kalshi", feeds.kalshi_books, tickers, POOL2)
        pb, now = f.result() or {}, time.time()
        self.took.append(now - t0)
        self.gap = max(self.base, self.gap * .98)
        if kb is None or now - t0 > 2:             # a slow answer is an old answer
            return None, pb, now
        self.ticks += 1
        return kb, pb, now

    def rest(self, t0):
        time.sleep(max(0, self.gap - (time.time() - t0)))
        self.busy += time.time() - t0

    def line(self):
        q = sorted(self.took) or [0]
        return (f"  scanning speed: {self.ticks / self.busy if self.busy else 0:.1f} checks a second | an answer takes "
                f"{q[len(q) // 2] * 1000:.0f} ms (slowest 5%: {q[int(len(q) * .95)] * 1000:.0f}+ ms) | errors: {dict(self.errors) or 'none'}")


def background(fn, *a):
    """Slow jobs (scores, game lists, Polymarket US) run beside the price checks instead of holding them up."""
    return POOL.submit(fn, *a)


def winner(tickers):
    return next((tm for tm, tk in tickers.items() if attempt("result", feeds.kalshi_result, tk) == "yes"), None)


def prices(s):
    """What has to change for a check to be worth saving. Sizes flicker constantly, prices don't."""
    two = lambda d: [(b["bid"], b["ask"]) if b else None for b in (d or {}).values()]
    return two(s["kalshi"]), [b and b["mid"] for b in s["ref"].values()], two(s["pus"]), s["live"]


def run(minutes):
    os.makedirs("data", exist_ok=True)
    tag = time.strftime("%Y%m%d-%H%M%S")
    rec = gzip.open(f"data/ticks-{tag}.jsonl.gz", "wt")
    tf = open(f"data/trades-{tag}.csv", "w", newline="")
    w = csv.DictWriter(tf, FIELDS)
    w.writeheader()

    def on_trade(t):
        w.writerow(t)
        tf.flush()
        print(f"  [{t['variant']}] {t['team']} {t['entry']:.2f} -> {t['exit']:.2f} x{t['qty']}  {t['pnl']:+.2f}  ({t['why']})", flush=True)

    es, last, done = engines(on_trade), {}, set()
    kal, pm, us, sc, bk, usb = {}, {}, {}, {}, {}, {}
    for f in glob.glob("results/trades-*.csv") + glob.glob("results/open-*.json"):    # never bet the same game twice
        for p in (csv.DictReader(open(f)) if f.endswith("csv") else json.load(open(f))):
            for e in es:
                if isinstance(e, HoldRule) and e.name == p["variant"]:
                    e.done.add(p["game"])
    mult = {lg: attempt(f"{lg} fees", feeds.fee_multiplier, lg) for lg in CFG["leagues"]}
    mult = {lg: m if m is not None else 1.0 for lg, m in mult.items()}
    speed, jobs, due, asked, saved = Speed(), {}, {}, {}, {}
    end, next_beat = time.time() + minutes * 60, 0

    def every(name, seconds, fn, *a):
        """Start a background job when it's due and the last one is finished. Returns a finished job's answer once."""
        out, t = None, time.time()
        if name in jobs and jobs[name].done():
            out = (jobs.pop(name).result(),)
        if name not in jobs and t >= due.get(name, 0):
            due[name] = t + seconds
            jobs[name] = background(fn, *a)
        return out

    discover(kal, pm, us)
    due["games"] = time.time() + 1800
    try:
        while time.time() < end:
            t0 = time.time()
            every("games", 1800, discover, kal, pm, us)
            for lg in CFG["leagues"]:              # who is playing right now (the college pages are big: every 30 s)
                a = every(f"scores {lg}", 30 if lg in feeds.ESPN_EXTRA else 10, attempt, f"ESPN {lg}", feeds.scores, lg)
                if a:                              # no answer from the score feed: treat the league as not live
                    sc = {g: v for g, v in sc.items() if not g.startswith(lg + ":")} | (a[0] or {})
            live = [g for g, v in sc.items() if v["state"] == "in" and g in kal]
            held = {g for e in es for g in (*e.pos, *e.pending)}
            for g in held - done:                  # game over with a position still open: use Kalshi's result
                if sc.get(g, {}).get("state") == "post":
                    a = every(f"result {g}", 20, winner, dict(kal[g]))
                    if a and a[0]:
                        done.add(g)
                        s = dict(t=t0, game=g, result=a[0])
                        rec.write(json.dumps(s) + "\n")
                        for e in es:
                            e.step(s)
            if live and os.environ.get("ODDS_API_KEY"):
                for lg in {g.split(":")[0] for g in live} & set(feeds.ODDS_KEY):
                    a = every(f"sportsbooks {lg}", CFG["sportsbook_poll_seconds"], attempt, "sportsbooks", feeds.sportsbook_odds, lg)
                    bk.update((a and a[0]) or {})
            mine = [g for g in live if g in us]
            if mine:
                if t0 >= due.get("us", 0) and ("us" not in jobs or jobs["us"].done()):
                    turn = pus_turn(mine, {g for e in es if isinstance(e, ArbEngine) for g in e.pending}, asked)
                a = every("us", 2, feeds.pus_books, {g: us[g] for g in turn}, POOL3)
                usb.update({g: b for g, b in ((a and a[0]) or {}).items() if b})
            watch = [g for g in set(live) | (held - done) if g in kal]
            if watch:
                kb, pb, now = speed.fetch([x for g in watch for x in kal[g].values()],
                                          [x for g in watch if g in pm for x in pm[g].values()])
                for g in watch if kb is not None else []:
                    b, u = bk.get(g), usb.get(g)
                    s = dict(t=round(now, 2), game=g, live=g in live, mult=mult[g.split(":")[0]],
                             kalshi={tm: kb.get(tk) for tm, tk in kal[g].items()},
                             ref={tm: pb.get(tok) for tm, tok in pm.get(g, {}).items()},
                             pus=u and u[0], pus_age=pus_age(u, now),
                             books={x: p for x, p in b.items() if x != "t"} if b and now - b["t"] < 300 else None,
                             score=sc.get(g, {}).get("score"),
                             mins=round((now - sc[g]["start"]) / 60, 1) if g in sc else None)
                    last[g] = s
                    busy = any(g in e.pending for e in es)
                    for e in es:
                        e.step(s)
                    # Save a check when a price moved, an order is involved, or 2 seconds went by.
                    p, (op, ot) = prices(s), saved.get(g, (None, 0))
                    if p != op or busy or any(g in e.pending for e in es) or now - ot >= 2:
                        saved[g] = (p, now)
                        rec.write(json.dumps(s) + "\n")
            if t0 >= next_beat:
                next_beat = t0 + 60
                rec.flush()
                print(time.strftime("%H:%M"), f"live games: {len(live)} ({sum(g in pm for g in live)} also on Polymarket) | "
                      + " | ".join(f"{e.name} {len(e.trades)} trades {sum(t['pnl'] for t in e.trades):+.2f}" for e in es), flush=True)
            if watch:
                speed.rest(t0)
            else:
                time.sleep(1)
    except KeyboardInterrupt:
        print("stopping")
    finally:
        for e in es:
            e.finish(last)
        carry = [{**p, "ticker": kal[p["game"]][p["team"]]} for e in es if isinstance(e, HoldRule) for p in e.pos.values()]
        if carry:
            json.dump(carry, open(f"data/open-{tag}.json", "w"), indent=1)
            print(f"{len(carry)} bet(s) still open. They are settled at the next run.")
        rec.close()
        tf.close()
    summary(es, speed.ticks)
    print(speed.line())


def speed_test(seconds=45):
    """How fast can we really check prices? Uses upcoming games, at a few different speeds."""
    k, p = {}, feeds.poly_games(["NBA", "NFL"])
    for lg in ("NBA", "NFL"):
        k.update(feeds.kalshi_games(lg)[0])
    games = [g for g in sorted(k, key=lambda g: g.split(":")[1]) if g in p][:12]
    print(f"{len(games)} games at once, {seconds} seconds per speed")
    for gap in (1, .5, .25, .2, .1):
        sp = Speed()
        sp.gap = sp.base = gap
        end = time.time() + seconds
        while time.time() < end:
            t0 = time.time()
            sp.fetch([x for g in games for x in k[g].values()], [x for g in games for x in p[g].values()])
            sp.rest(t0)
        print(f"aiming for {1 / gap:.0f} a second:{sp.line().split(':', 1)[1]}", flush=True)
        time.sleep(5)


# Separate groups of workers, so jobs can't end up waiting on each other.
POOL, POOL2, POOL3 = ThreadPoolExecutor(16), ThreadPoolExecutor(12), ThreadPoolExecutor(4)


def summary(es, ticks=None):
    if ticks is not None:
        print(f"\nprice checks: {ticks}")
    print_cards([t for e in es for t in e.trades], [e.name for e in es])
    for e in es:
        print(f"  {e.name}: {e.signals} signals, {e.missed} missed (price gone after the {e.c['fill_delay_seconds']}s delay)"
              + ("  HALTED by the daily loss limit" if e.halted else "")
              + (f"  exits: {dict(Counter(t['why'] for t in e.trades))}" if e.trades else ""))
        if isinstance(e, ArbEngine):
            print(e.note())
    if ticks is not None and feeds.PUS_LOG:
        print("  Polymarket US answers:", dict(feeds.PUS_LOG))


def replay(folder):
    """Re-run the current config.json on recorded prices. Change settings, replay, compare."""
    files = sorted(glob.glob(os.path.join(folder, "**", "ticks-*.jsonl*"), recursive=True))
    if not files:
        return print("No recordings found in", folder)
    trades = []
    names = NAMES
    for f in files:
        es, last = engines(), {}
        for s in feeds.recording(f):
            if "result" not in s:
                last[s["game"]] = s
            for e in es:
                e.step(s)
        for e in es:
            e.finish(last)
            trades += e.trades
    print(f"Replayed {len(files)} recording(s)")
    print_cards(trades, names)


def settle(folder):
    """Finish bets that were still open when an earlier run stopped, using Kalshi's official result."""
    for f in glob.glob(os.path.join(folder, "**", "open-*.json"), recursive=True):
        left, new = [], []
        for p in json.load(open(f)):
            r = attempt(f"result {p['ticker']}", feeds.kalshi_result, p["ticker"])
            if r in ("yes", "no"):
                new.append(finished(p, time.time(), r == "yes"))
            else:
                left.append(p)
        if new:
            out = f.replace("open-", "trades-carried-").replace(".json", ".csv")
            fresh = not os.path.exists(out)
            with open(out, "a", newline="") as fh:
                w = csv.DictWriter(fh, FIELDS)
                if fresh:
                    w.writeheader()
                w.writerows(new)
        if left:
            json.dump(left, open(f, "w"), indent=1)
        else:
            os.remove(f)
        print(f"{os.path.basename(f)}: settled {len(new)}, still open {len(left)}")


def report(folder):
    trades = []
    for f in glob.glob(os.path.join(folder, "**", "trades-*.csv"), recursive=True):
        for t in csv.DictReader(open(f)):
            trades.append({**t, "pnl": float(t["pnl"]), "fees": float(t["fees"])})
    print_cards(trades, NAMES)


def fake_game(seed, k_lag, r_lag, secs=7200, step=2):
    """Invented game: a true win chance with random plays. Each platform sees it k_lag / r_lag seconds late.
    Polymarket US is given the same delay as Polymarket.com."""
    rnd = random.Random(seed)
    n, x, path = secs // step, 0.0, []
    for _ in range(n + 30):
        x += rnd.gauss(0, 0.004) + (rnd.choice((-1, 1)) * rnd.uniform(0.15, 0.5) if rnd.random() < 0.008 else 0)
        path.append(1 / (1 + 2.718281828 ** -x))
    for i in range(30, n + 30):
        kp = min(max(path[i - k_lag // step] + rnd.gauss(0, 0.003), 0.03), 0.97)
        rp = min(max(path[i - r_lag // step] + rnd.gauss(0, 0.003), 0.03), 0.97)
        bid = round(kp - 0.005, 2)
        a = dict(bid=bid, ask=round(bid + 0.01, 2), bid_sz=500, ask_sz=500)
        b = dict(bid=round(1 - a["ask"], 2), ask=round(1 - a["bid"], 2), bid_sz=500, ask_sz=500)
        yield dict(t=i * step, game=f"SIM:{seed}", live=True, mult=1.0, kalshi={"A": a, "B": b},
                   pus_age=0, pus=feeds.parse_pus_book({"marketData": {"state": "MARKET_STATE_OPEN",
                       "bids": [{"px": {"value": round(rp - 0.005, 2)}, "qty": "500"}],
                       "offers": [{"px": {"value": round(rp - 0.005, 2) + 0.01}, "qty": "500"}]}}, dict(long="A", short="B")),
                   ref={"A": dict(mid=round(rp, 4), spread=0.01), "B": dict(mid=round(1 - rp, 4), spread=0.01)})


def simulate(games=60):
    worlds = [("Kalshi is 16s SLOWER than Polymarket (the dream case)", 16, 0),
              ("Kalshi is 4s slower (barely beats the 3s order delay)", 4, 0),
              ("Both move at the SAME time", 0, 0),
              ("Kalshi is 16s FASTER (the trap: every gap is stale)", 0, 16)]
    print("SIMULATED prices, invented by the computer. This tests the bot's logic, not whether it makes money.")
    for title, kl, rl in worlds:
        trades = []
        for s in range(games):
            es, last = engines(), {}
            for snap in fake_game(s, kl, rl):
                last[snap["game"]] = snap
                for e in es:
                    e.step(snap)
            for e in es:
                e.finish(last)
                trades += e.trades
        print("\n==", title)
        print_cards(trades, NAMES)


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("cmd", choices=["check", "run", "replay", "report", "settle", "simulate", "speed"])
    a.add_argument("--minutes", type=float, default=60)
    a.add_argument("--data", default="data")
    o = a.parse_args()
    code = {"check": check, "run": lambda: run(o.minutes), "replay": lambda: replay(o.data),
            "report": lambda: report(o.data), "settle": lambda: settle(o.data), "simulate": simulate, "speed": speed_test}[o.cmd]()
    raise SystemExit(code or 0)
