"""Read-only public data. Nothing in this file (or project) can log in or place an order."""
import gzip, json, os, re, statistics, time
from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import requests
from teams import DRAW, GROUP, learn, team

KALSHI = "https://external-api.kalshi.com/trade-api/v2"
GAMMA = "https://gamma-api.polymarket.com"
PUS = "https://gateway.polymarket.us"   # the US app: separate prices from polymarket.com
CLOB = "https://clob.polymarket.com"
ESPN = "https://site.api.espn.com/apis/site/v2/sports/{}/scoreboard"
ODDS = "https://api.the-odds-api.com/v4/sports/{}/odds/"
ESPN_PATH = {"NBA": "basketball/nba", "NFL": "football/nfl", "NHL": "hockey/nhl",
             "NCAAMB": "basketball/mens-college-basketball", "NCAAF": "football/college-football",
             "EPL": "soccer/eng.1", "MLB": "baseball/mlb"}
ESPN_EXTRA = {"NCAAMB": dict(groups=50, limit=400), "NCAAF": dict(groups=80, limit=300)}     # all schools, not just ranked
ODDS_KEY = {"NBA": "basketball_nba", "NFL": "americanfootball_nfl", "NHL": "icehockey_nhl",
            "NCAAMB": "basketball_ncaab", "NCAAF": "americanfootball_ncaaf", "MLB": "baseball_mlb"}
POLY_TAG = {"NBA": 745, "NFL": 450, "NHL": 899, "NCAAF": 100351, "EPL": 82, "MLB": 100381}
POLY_SERIES = {"NCAAMB": 10470}          # college games are missing from /markets, so these use /events
ET = ZoneInfo("America/New_York")
S = requests.Session()
S.mount("https://", requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=16))


def get(url, **params):
    r = S.get(url, params=params, timeout=8)
    r.raise_for_status()
    return r.json()


def recording(path):
    """Every saved price check in a file, old (.jsonl) or new (.jsonl.gz). Skips a half-written end."""
    with (gzip.open(path, "rt") if path.endswith(".gz") else open(path)) as fh:
        try:
            for line in fh:
                try:
                    yield json.loads(line)
                except ValueError:
                    pass
        except EOFError:
            return


def game_id(league, date, teams):
    return f"{league}:{date}:" + "-".join(sorted(teams))


def et_date(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(ET).date().isoformat()


# ---------- Kalshi ----------
def parse_kalshi_event(league, ev):
    """KXNBAGAME-26DEC22LALBOS, optionally with a start time after the date."""
    m = re.match(r"^KX[A-Z]+GAME-(\d\d[A-Z]{3}\d\d)", ev.get("event_ticker", ""))
    if not m:
        return None
    date = datetime.strptime(m[1].title(), "%y%b%d").date().isoformat()
    tick = {}
    for mk in ev.get("markets") or []:
        end = mk["ticker"].rsplit("-", 1)[-1]
        t = DRAW if league == "EPL" and end == "TIE" else team(league, mk.get("yes_sub_title") if league in GROUP else end)
        if t:
            tick[t] = mk["ticker"]
    if len(tick) != (3 if league == "EPL" else 2):
        return None
    return game_id(league, date, [t for t in tick if t != DRAW]), tick


def kalshi_games(league):
    games, bad, twice, cursor = {}, [], set(), None
    while True:
        p = dict(series_ticker=f"KX{league}GAME", status="open", with_nested_markets="true", limit=200)
        if cursor:
            p["cursor"] = cursor
        d = get(f"{KALSHI}/events", **p)
        for ev in d.get("events", []):
            g = parse_kalshi_event(league, ev)
            if g and g[0] not in games:
                games[g[0]] = g[1]
            else:                                  # unreadable, or a doubleheader: the same teams twice in a day
                bad.append(ev.get("event_ticker"))
                if g:
                    twice.add(g[0])
        cursor = d.get("cursor")
        if not cursor:
            return {g: t for g, t in games.items() if g not in twice}, bad


def fee_multiplier(league):
    return float(get(f"{KALSHI}/series/KX{league}GAME")["series"].get("fee_multiplier", 1))


def parse_kalshi_book(b):
    """Kalshi lists bids only. YES ask = 1 - best NO bid. max() so level order never matters."""
    b = b or {}
    yes = [(float(p), float(q)) for p, q in b.get("yes_dollars") or [] if float(q) > 0]
    no = [(float(p), float(q)) for p, q in b.get("no_dollars") or [] if float(q) > 0]
    if not yes or not no:
        return None
    (bid, bs), (nb, ns) = max(yes), max(no)
    return dict(bid=round(bid, 4), bid_sz=bs, ask=round(1 - nb, 4), ask_sz=ns)


_bulk_ok = True


def kalshi_books(tickers, pool):
    global _bulk_ok
    tickers = list(tickers)
    if _bulk_ok:
        try:
            out = {}
            for i in range(0, len(tickers), 100):
                d = get(f"{KALSHI}/markets/orderbooks", tickers=tickers[i:i + 100])
                out.update({o["ticker"]: parse_kalshi_book(o.get("orderbook_fp")) for o in d["orderbooks"]})
            return out
        except requests.HTTPError as e:
            if e.response.status_code not in (401, 403, 404):
                raise
            _bulk_ok = False  # bulk endpoint wants a login: use the public one-at-a-time endpoint
    one = lambda t: (t, parse_kalshi_book(get(f"{KALSHI}/markets/{t}/orderbook").get("orderbook_fp")))
    return dict(pool.map(one, tickers))


def kalshi_result(ticker):
    return get(f"{KALSHI}/markets/{ticker}")["market"].get("result") or None


# ---------- Polymarket.com (international): used only as a price signal ----------
def _j(x):
    return json.loads(x) if isinstance(x, str) else (x or [])


def parse_poly_market(league, mk):
    """Only full-game winner markets: nba-phi-cha-2026-12-21 with outcomes ["76ers", "Hornets"]."""
    m = re.match(r"^[a-z]+-[a-z0-9]+-[a-z0-9]+-(\d{4}-\d\d-\d\d)$", mk.get("slug") or "")
    names = [team(league, o) for o in _j(mk.get("outcomes"))]
    toks = _j(mk.get("clobTokenIds"))
    if not m or len(names) != 2 or len(toks) != 2 or None in names or names[0] == names[1]:
        return None
    return game_id(league, m[1], names), dict(zip(names, toks))


def parse_poly_soccer(league, markets):
    """Soccer has three yes/no markets per game: home, away and draw. All three must be readable."""
    by = {}
    for mk in markets:
        m = re.match(r"^([a-z0-9]+-[a-z0-9]+-[a-z0-9]+-(\d{4}-\d\d-\d\d))-[a-z0-9]+$", mk.get("slug") or "")
        title, outs, toks = mk.get("groupItemTitle") or "", _j(mk.get("outcomes")), _j(mk.get("clobTokenIds"))
        if m and "Yes" in outs and len(outs) == len(toks):
            t = DRAW if title.startswith("Draw") else team(league, title)
            by.setdefault((m[1], m[2]), {})[t] = toks[outs.index("Yes")]
    return {game_id(league, d, [t for t in g if t != DRAW]): g for (_, d), g in by.items()
            if len(g) == 3 and None not in g and DRAW in g}


def poly_games(leagues):
    # /markets where possible: one event can carry 2 MB of side bets, one market about 6 KB.
    out = {}
    for lg in leagues:
        if lg in POLY_SERIES:
            for off in range(0, 400, 20):
                r = S.get(f"{GAMMA}/events", params=dict(series_id=POLY_SERIES[lg], closed="false", limit=20, offset=off), timeout=30)
                r.raise_for_status()
                evs = r.json()
                out.update(filter(None, (parse_poly_market(lg, m) for e in evs for m in e.get("markets") or [])))
                if len(evs) < 20:
                    break
            continue
        soccer = []
        for off in range(0, 2000, 100):
            page = get(f"{GAMMA}/markets", sports_market_types="moneyline", tag_id=POLY_TAG[lg],
                       closed="false", limit=100, offset=off)
            if lg == "EPL":
                soccer += page
            else:
                out.update(filter(None, (parse_poly_market(lg, m) for m in page)))
            if len(page) < 100:
                break
        if lg == "EPL":
            out.update(parse_poly_soccer(lg, soccer))
    return out


def parse_poly_book(b):
    bids = [float(x["price"]) for x in b.get("bids") or []]
    asks = [float(x["price"]) for x in b.get("asks") or []]
    if not bids or not asks:
        return None
    return dict(mid=round((max(bids) + min(asks)) / 2, 4), spread=round(min(asks) - max(bids), 4))


def poly_books(tokens):
    if not tokens:
        return {}
    r = S.post(f"{CLOB}/books", json=[{"token_id": t} for t in tokens], timeout=8)
    r.raise_for_status()
    return {b["asset_id"]: parse_poly_book(b) for b in r.json()}


# ---------- Polymarket US: the app US residents use ----------
def parse_pus_event(league, ev):
    """Moneyline slugs look like aec-nba-det-okc-2026-12-22, or ...-v2 when the market was relisted (the old one
    is expired then, so the highest version wins). Prices belong to the 'long' team."""
    found = []
    for mk in ev.get("markets") or []:
        m = re.match(rf"^aec-{league.lower()}-[a-z0-9]+-[a-z0-9]+-(\d{{4}}-\d\d-\d\d)(?:-v(\d+))?$", mk.get("slug") or "")
        sides = {bool(x.get("long")): team(league, x.get("description")) for x in mk.get("marketSides") or []}
        if m and len(sides) == 2 and None not in sides.values() and sides[True] != sides[False]:
            found.append((int(m[2] or 1), game_id(league, m[1], sides.values()),
                          dict(slug=mk["slug"], long=sides[True], short=sides[False])))
    return max(found, key=lambda x: x[0])[1:] if found else None


def pus_games(leagues):
    out = {}
    for lg in leagues:
        for off in range(0, 200, 50):
            r = S.get(f"{PUS}/v2/leagues/{lg.lower()}/events", params=dict(limit=50, offset=off), timeout=20)
            r.raise_for_status()
            evs = r.json().get("events") or []
            out.update(filter(None, (parse_pus_event(lg, e) for e in evs)))
            if len(evs) < 50:
                break
    return out


def pus_refusal():
    r = S.get(f"{PUS}/v2/leagues/nba/events", params=dict(limit=1), timeout=20)
    text = re.sub(r"\s+", " ", re.sub(r"<(script|style).*?</\1>|<[^>]+>", " ", r.text, flags=re.S)).strip()
    return f"HTTP {r.status_code}, server={r.headers.get('server')}, cf-mitigated={r.headers.get('cf-mitigated')}: {text[:500]}"


def parse_pus_book(d, m):
    d = d.get("marketData") or {}
    side = lambda key: [(float(x["px"]["value"]), float(x["qty"])) for x in d.get(key) or [] if float(x["qty"]) > 0]
    bids, asks = side("bids"), side("offers")
    if d.get("state") != "MARKET_STATE_OPEN" or not bids or not asks:
        return None
    (b, bs), (a, qs) = max(bids), min(asks)
    # Buying the short team is the same as selling the long team: its ask is 1 - long bid.
    return {m["long"]: dict(bid=b, bid_sz=bs, ask=a, ask_sz=qs),
            m["short"]: dict(bid=round(1 - a, 4), bid_sz=qs, ask=round(1 - b, 4), ask_sz=bs)}


PUS_LOG, _pus_wait = Counter(), 0


def pus_time(d):
    """When this copy of the order book was made (seconds), or None."""
    x = (d.get("marketData") or {}).get("transactTime")
    return datetime.fromisoformat(re.sub(r"(\.\d{6})\d*", r"\1", x).replace("Z", "+00:00")).timestamp() if x else None


def pus_books(markets, pool):
    """{game: market} -> {game: (prices per team, time of those prices)}. One bad game doesn't spoil the others."""
    global _pus_wait
    if time.time() < _pus_wait:                    # they asked us to slow down
        return {}

    def one(x):
        global _pus_wait
        try:
            d = get(f"{PUS}/v1/markets/{x[1]['slug']}/book")
            b = parse_pus_book(d, x[1])
            PUS_LOG["ok" if b else d.get("marketData", {}).get("state", "empty")] += 1
            return x[0], b and (b, pus_time(d))
        except requests.HTTPError as e:
            PUS_LOG[f"HTTP {e.response.status_code}"] += 1
            if e.response.status_code in (403, 429):
                _pus_wait = time.time() + 15
        except (requests.RequestException, KeyError, ValueError) as e:
            PUS_LOG[type(e).__name__] += 1
        return x[0], None
    return dict(pool.map(one, markets.items()))


# ---------- ESPN scores ----------
def parse_espn(league, d):
    out = {}
    for ev in d.get("events", []):
        c = ev["competitions"][0]
        if league in GROUP:
            for x in c["competitors"]:
                learn(league, x["team"])
        sc = {team(league, x["team"].get("displayName")): x.get("score") for x in c["competitors"]}
        if None in sc or len(sc) != 2:
            continue
        st = ev["status"]
        out[game_id(league, et_date(ev["date"]), sc)] = dict(
            state=st["type"]["state"], score=sc, period=st.get("period"), clock=st.get("displayClock"),
            start=datetime.fromisoformat(ev["date"].replace("Z", "+00:00")).timestamp())
    return out


def scores(league):
    now, out = datetime.now(ET), {}
    days = [now] + ([now - timedelta(days=1)] if now.hour < 5 else [])
    for d in days:
        out.update(parse_espn(league, get(ESPN.format(ESPN_PATH[league]), dates=d.strftime("%Y%m%d"),
                                          **ESPN_EXTRA.get(league, {}))))
    return out


def learn_names(league, days=3):
    """Read the next few days' schedule, only to learn how ESPN spells the teams."""
    for i in range(days):
        d = (datetime.now(ET) + timedelta(days=i)).strftime("%Y%m%d")
        parse_espn(league, get(ESPN.format(ESPN_PATH[league]), dates=d, **ESPN_EXTRA.get(league, {})))


# ---------- Sportsbooks (optional) ----------
def parse_odds(league, events, now):
    """Median across sportsbooks, with each book's built-in profit margin removed."""
    out = {}
    for ev in events:
        a, b = team(league, ev["home_team"]), team(league, ev["away_team"])
        if not a or not b:
            continue
        ps = []
        for bk in ev.get("bookmakers", []):
            for mk in bk["markets"]:
                if mk["key"] != "h2h":
                    continue
                stamp = mk.get("last_update") or bk.get("last_update")
                if stamp and now - datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp() > 180:
                    continue
                pr = {team(league, o["name"]): 1 / o["price"] for o in mk["outcomes"]}
                if set(pr) == {a, b}:
                    ps.append(pr[a] / (pr[a] + pr[b]))
        if ps:
            p = statistics.median(ps)
            out[game_id(league, et_date(ev["commence_time"]), (a, b))] = {a: round(p, 4), b: round(1 - p, 4), "t": now}
    return out


def sportsbook_odds(league):
    key = os.environ.get("ODDS_API_KEY")
    if not key:
        return {}
    # Key goes in a header so it can't leak into error messages or logs.
    r = S.get(ODDS.format(ODDS_KEY[league]), timeout=8, headers={"x-api-key": key},
              params=dict(regions="us", markets="h2h", oddsFormat="decimal"))
    r.raise_for_status()
    return parse_odds(league, r.json(), time.time())
