import csv, glob, os, sys
from datetime import datetime, timezone
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot, feeds
from arbitrage import ArbEngine, KalshiArb, pus_fee
from engine import Engine, fee
from teams import team

# Fixed 2% bets and a "buy any gap" version keep these older tests simple. Real sizing has its own tests below.
CFG = {**bot.CFG, "bet_min": .02, "bet_max": .02}
CFG["variants"] = {**CFG["variants"], "gap_only": {**CFG["variants"]["standard"], "min_ref_move": 0}}
CFG["arbitrage"] = {**CFG["arbitrage"], "bet_min": .1, "bet_max": .1}
REAL = bot.CFG


def snap(t, bid, ref, sz=500, **kw):
    ask = round(bid + 0.01, 2)
    return dict(t=t, game="G", live=True, mult=1.0, kalshi={
        "A": dict(bid=bid, ask=ask, bid_sz=sz, ask_sz=sz),
        "B": dict(bid=round(1 - ask, 2), ask=round(1 - bid, 2), bid_sz=sz, ask_sz=sz)},
        ref={"A": dict(mid=ref, spread=.01), "B": dict(mid=round(1 - ref, 4), spread=.01)}, **kw)


def test_fee_matches_kalshi_schedule():
    assert fee(100, .50) == 1.75
    assert fee(100, .99) == 0.07
    assert fee(1, .50) == 0.02


def test_team_names_line_up():
    assert team("NBA", "BOS") == team("NBA", "Boston Celtics") == team("NBA", "Celtics") == "Celtics"
    assert team("NBA", "Portland Trail Blazers") == "Trail Blazers"
    assert team("NFL", "LV") == "Raiders" and team("NHL", "LA") == "Kings" and team("NBA", "SAC") == "Kings"
    assert team("NBA", "Harvard") is None
    from teams import NAMES
    assert [len(NAMES[x]) for x in ("NBA", "NFL", "NHL")] == [30, 32, 32]


def test_all_platforms_give_same_game_id():
    want = "NBA:2026-12-22:Celtics-Lakers"
    k = feeds.parse_kalshi_event("NBA", {"event_ticker": "KXNBAGAME-26DEC22LALBOS", "markets": [
        {"ticker": "KXNBAGAME-26DEC22LALBOS-BOS"}, {"ticker": "KXNBAGAME-26DEC22LALBOS-LAL"}]})
    p = feeds.parse_poly_market("NBA", {"slug": "nba-lal-bos-2026-12-22", "outcomes": '["Lakers","Celtics"]', "clobTokenIds": '["1","2"]'})
    assert feeds.parse_poly_market("NBA", {"slug": "nba-lal-bos-2026-12-22-1h-moneyline", "outcomes": '["Lakers","Celtics"]',
                                           "clobTokenIds": '["8","9"]'}) is None      # first half only, not the game
    assert feeds.parse_poly_market("NFL", {"slug": "will-the-rams-win", "outcomes": '["Yes","No"]', "clobTokenIds": '["8","9"]'}) is None
    assert feeds.parse_poly_market("NHL", {"slug": "nhl-utah-min-2026-11-25", "outcomes": '["Utah","Wild"]',
                                           "clobTokenIds": '["8","9"]'})[0] == "NHL:2026-11-25:Mammoth-Wild"
    e = feeds.parse_espn("NBA", ESPN)
    o = feeds.parse_odds("NBA", [{"home_team": "Boston Celtics", "away_team": "Los Angeles Lakers",
        "commence_time": "2026-12-23T00:30:00Z", "bookmakers": [{"key": "x", "markets": [{"key": "h2h", "outcomes": [
            {"name": "Boston Celtics", "price": 1.5}, {"name": "Los Angeles Lakers", "price": 2.5}]}]}]}], 0)
    assert k[0] == p[0] == want and list(e) == [want] and list(o) == [want]
    assert p[1] == {"Lakers": "1", "Celtics": "2"}
    assert o[want]["Celtics"] == pytest.approx(.625)       # bookmaker margin removed


def test_kalshi_book_any_level_order():
    b = {"yes_dollars": [["0.4000", "10"], ["0.5500", "20"]], "no_dollars": [["0.4300", "30"], ["0.1000", "5"]]}
    assert feeds.parse_kalshi_book(b) == dict(bid=.55, bid_sz=20, ask=.57, ask_sz=30)
    assert feeds.parse_kalshi_book({"yes_dollars": [], "no_dollars": []}) is None


def play(snaps, name="standard"):
    e = Engine(name, CFG)
    for s in snaps:
        e.step(s)
    return e


JUMP = [snap(0, .50, .505), snap(2, .50, .505), snap(4, .50, .62)]


def test_buys_only_after_delay_then_sells_when_gap_closes():
    e = play(JUMP + [snap(6, .50, .62)])
    assert not e.pos                                       # 2s later: order still delayed
    e = play(JUMP + [snap(7, .50, .62), snap(9, .62, .62), snap(12, .62, .62)])
    t = e.trades[0]
    q = t["qty"]
    assert (t["entry"], t["exit"], t["why"]) == (.51, .62, "gap closed")
    assert t["pnl"] == pytest.approx(q * .11 - fee(q, .51) - fee(q, .62))
    assert e.cash == pytest.approx(1000 + t["pnl"])


def test_missed_when_price_moves_during_delay():
    e = play(JUMP + [snap(7, .60, .62)])
    assert e.missed == 1 and not e.pos and e.cash == 1000


def test_no_trade_when_kalshi_moved_first():
    # Kalshi drops, Polymarket hasn't noticed: looks like a bargain, is a trap
    snaps = [snap(0, .60, .605), snap(2, .60, .605), snap(4, .45, .605)]
    assert play(snaps).signals == 0
    assert play(snaps, "gap_only").signals == 1


def test_no_trade_when_fees_eat_the_gap_or_not_live():
    assert play([snap(0, .50, .505), snap(2, .50, .54)]).signals == 0
    assert play([{**s, "live": False} for s in JUMP]).signals == 0


def test_stop_time_limit_settlement_and_partial_fill():
    held = JUMP + [snap(7, .50, .62)]
    assert play(held + [snap(9, .40, .42), snap(12, .40, .42)]).trades[0]["why"] == "stop"
    assert play(held + [snap(190, .50, .62), snap(193, .50, .62)]).trades[0]["why"] == "time limit"
    for win, px in (("A", 1.0), ("B", 0.0)):
        e = play(held + [dict(t=99, game="G", result=win)])
        assert e.trades[0]["exit"] == px and e.cash == pytest.approx(1000 + e.trades[0]["pnl"])
    e = play(held + [snap(9, .62, .62, sz=10), snap(12, .62, .62, sz=10)])
    assert e.trades[0]["qty"] == 10 and e.pos["G"]["qty"] == int(20 / .51) - 10


def test_daily_loss_halt():
    e = Engine("standard", CFG)
    e.trades = [dict(pnl=-151)]
    for s in JUMP:
        e.step(s)
    assert e.halted and e.signals == 0


def pus_raw(bid, ask, state="MARKET_STATE_OPEN", qty="500.0000"):
    lv = lambda p: [{"px": {"value": str(p), "currency": "USD"}, "qty": qty}]
    return {"marketData": {"state": state, "bids": lv(bid), "offers": lv(ask)}}


# Same shape as the real nba-det-okc-2026-12-22 listing
PUS_EVENT = {"slug": "nba-lal-bos-2026-12-22", "markets": [
    {"slug": "asc-nba-lal-bos-2026-12-22-pos-3pt5", "marketSides": []},
    {"slug": "aec-nba-lal-bos-2026-12-22", "marketSides": [
        {"description": "Celtics", "long": True}, {"description": "Lakers", "long": False}]}]}


def test_polymarket_us_prices_go_to_the_right_team():
    gid, m = feeds.parse_pus_event("NBA", PUS_EVENT)
    assert gid == "NBA:2026-12-22:Celtics-Lakers"
    b = feeds.parse_pus_book(pus_raw("0.4600", "0.4700"), m)
    assert (b["Celtics"]["bid"], b["Celtics"]["ask"]) == (.46, .47)
    assert (b["Lakers"]["bid"], b["Lakers"]["ask"]) == (.53, .54)      # real listing quoted Thunder at 0.54
    assert feeds.parse_pus_book(pus_raw(".46", ".47", "MARKET_STATE_SUSPENDED"), m) is None


def both(t, kbid, ubid, age=0, **kw):
    """Kalshi and Polymarket US prices for team A; team B is the mirror image."""
    s = snap(t, kbid, .5, **kw)
    return {**s, "pus": snap(t, ubid, .5)["kalshi"], "pus_age": age}


# Kalshi: A costs 51c. Polymarket US: A bid 62c, so B costs 38c. Pair costs 89c.
GAP = [both(0, .50, .62), both(2, .50, .62), both(4, .50, .62)]


def arb(snaps):
    e = ArbEngine(CFG)
    for s in snaps:
        e.step(s)
    return e


@pytest.mark.parametrize("winner", ["A", "B"])
def test_arbitrage_makes_the_same_money_whoever_wins(winner):
    e = arb(GAP + [both(7, .50, .62), dict(t=999, game="G", result=winner)])
    tr, q = e.trades[0], int(100 / .89)
    want = q * .11 - fee(q, .51) - pus_fee(q, .38, .0695)
    assert tr["qty"] == q and tr["pnl"] == pytest.approx(want) and want > 0
    assert sum(e.cash.values()) == pytest.approx(1000 + want)


def test_arbitrage_ignores_flash_gaps_and_gaps_eaten_by_fees():
    assert arb(GAP[:2] + [both(4, .62, .62)]).signals == 0
    e = arb([both(t, .50, .52) for t in range(0, 20, 2)])               # pair costs 99c: fees are about 3.5c
    assert e.signals == 0 and e.gaps == {"before fees": 1, "after fees": 0}


def test_arbitrage_one_side_missed_costs_money_and_books_balance():
    e = arb(GAP + [both(7, .61, .62)])                                    # Kalshi jumped away during the delay
    assert e.broken == 1
    e.finish({"G": dict(t=9)})
    assert e.trades[0]["pnl"] < 0
    e = arb(GAP + [both(7, .61, .62), dict(t=9, game="G", result="A")])
    assert sum(e.cash.values()) == pytest.approx(1000 + e.trades[0]["pnl"])
    assert arb(GAP + [both(7, .61, .50)]).missed == 1                     # both prices gone: no harm


ESPN = {"events": [{"date": "2026-12-23T00:30Z", "status": {"type": {"state": "in"}}, "competitions": [{"competitors": [
    {"team": {"displayName": "Boston Celtics"}, "score": "50"}, {"team": {"displayName": "Los Angeles Lakers"}, "score": "48"}]}]}]}


@pytest.mark.parametrize("bulk", [True, False])
def test_full_run_on_fake_internet_then_replay_matches(tmp_path, monkeypatch, bulk):
    """Runs the real loop against fake feeds: Polymarket jumps, Kalshi follows later. Replay must agree."""
    import requests
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(bot, "PUS_LEAGUES", ["NBA"])
    clock = {"t": 1_797_986_000.0}
    monkeypatch.setattr(bot.time, "time", lambda: clock["t"])
    monkeypatch.setattr(bot.time, "sleep", lambda s: clock.__setitem__("t", clock["t"] + max(s, .1)))
    monkeypatch.setattr(feeds, "_bulk_ok", True)

    class Now:                                                       # background jobs finish at once
        def __init__(self, fn, *a):
            self.value = fn(*a)
        done = staticmethod(lambda: True)
        result = lambda self: self.value
    monkeypatch.setattr(bot, "background", Now)
    since = lambda: clock["t"] - 1_797_986_000

    def book(tk):
        p = .50 if since() < 40 else .62
        p = p if tk.endswith("BOS") else round(.99 - p, 2)
        return {"yes_dollars": [[str(p), "500"]], "no_dollars": [[str(round(.99 - p, 2)), "500"]]}

    def get(url, **q):
        if "gamma" in url:
            return [{"slug": "nba-lal-bos-2026-12-22", "outcomes": '["Lakers","Celtics"]', "clobTokenIds": '["1","2"]'}]
        if "gateway.polymarket.us" in url:
            b = .50 if since() < 20 else .62
            raw = pus_raw(b, round(b + .01, 2))
            raw["marketData"]["transactTime"] = datetime.fromtimestamp(clock["t"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.123456789Z")
            return raw
        if "espn" in url:
            return ESPN if "nba" in url else {"events": []}
        if "/series/" in url:
            return {"series": {"fee_multiplier": 1}}
        if url.endswith("/events"):
            ev = "KXNBAGAME-26DEC22LALBOS"
            return {"events": [{"event_ticker": ev, "markets": [{"ticker": ev + "-BOS"}, {"ticker": ev + "-LAL"}]}]
                    if q["series_ticker"] == "KXNBAGAME" else [], "cursor": ""}
        if url.endswith("/orderbooks"):
            if not bulk:
                r = requests.Response()
                r.status_code = 401
                raise requests.HTTPError(response=r)
            return {"orderbooks": [{"ticker": t, "orderbook_fp": book(t)} for t in q["tickers"]]}
        return {"orderbook_fp": book(url.split("/")[-2])}

    class Post:
        raise_for_status = staticmethod(lambda: None)

        @staticmethod
        def json():
            p = .505 if since() < 20 else .625
            mk = lambda i, m: {"asset_id": i, "bids": [{"price": str(m - .005), "size": "9"}], "asks": [{"price": str(m + .005), "size": "9"}]}
            return [mk("2", p), mk("1", 1 - p)]
    monkeypatch.setattr(feeds, "get", get)
    class Events:
        raise_for_status = staticmethod(lambda: None)
        json = staticmethod(lambda: {"events": [PUS_EVENT]})

    class Nothing(Events):
        json = staticmethod(lambda: [])
    monkeypatch.setattr(feeds.S, "get", lambda url, **k: Events if "polymarket.us" in url else Nothing)
    monkeypatch.setattr(feeds.S, "post", lambda *a, **k: Post)
    bot.run(2)
    assert open("data/status").read() == "more"                     # the game is still on
    live = list(csv.DictReader(open(glob.glob("data/trades-*.csv")[0])))
    assert {t["variant"] for t in live} == {*REAL["variants"], "two_app_arb"}
    assert all(float(t["pnl"]) > 0 and t["why"] in ("gap closed", "both sides locked") for t in live)
    seen = []
    monkeypatch.setattr(bot, "print_cards", lambda tr, n: seen.extend(tr))
    bot.replay("data")
    assert sorted((t["variant"], round(t["pnl"], 4)) for t in seen) == sorted((t["variant"], float(t["pnl"])) for t in live)


def test_no_code_can_place_an_order():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = "".join(open(os.path.join(root, f)).read() for f in ("bot.py", "feeds.py", "engine.py", "arbitrage.py", "holds.py"))
    assert "/portfolio" not in src and "KALSHI-ACCESS" not in src


def test_college_names_match_across_sites():
    import teams
    teams.LEARNED["college"].clear()
    mk = lambda loc, name, short: {"team": dict(location=loc, name=name, displayName=f"{loc} {name}", shortDisplayName=short), "score": "1"}
    d = lambda a, b: {"date": "2026-12-23T03:00Z", "status": {"type": {"state": "in"}}, "competitions": [{"competitors": [a, b]}]}
    e = feeds.parse_espn("NCAAMB", {"events": [
        d(mk("Washington State", "Cougars", "Washington St"), mk("Eastern Washington", "Eagles", "E Washington")),
        d(mk("Seattle U", "Redhawks", "Seattle U"), mk("Hawai'i", "Rainbow Warriors", "Hawai'i"))]})
    k = feeds.parse_kalshi_event("NCAAMB", {"event_ticker": "KXNCAAMBGAME-26DEC22EWUWSU", "markets": [
        {"ticker": "KXNCAAMBGAME-26DEC22EWUWSU-WSU", "yes_sub_title": "Washington St."},
        {"ticker": "KXNCAAMBGAME-26DEC22EWUWSU-EWU", "yes_sub_title": "Eastern Washington"}]})
    p = feeds.parse_poly_market("NCAAMB", {"slug": "cbb-ewash-wash-2026-12-22", "clobTokenIds": '["1","2"]',
                                           "outcomes": '["Eastern Washington Eagles", "Washington State Cougars"]'})
    assert k[0] == p[0] == list(e)[0]
    assert team("NCAAMB", "Seattle") == team("NCAAMB", "Seattle Redhawks") == "Seattle U"
    assert team("NCAAMB", "Nowhere Tech") is None
    teams.learn("NCAAMB", dict(location="Seattle", name="Others", displayName="Seattle Others"))
    assert team("NCAAMB", "Seattle") is None                               # two schools, one name: don't guess


def own(t, abid, bbid):
    s = snap(t, .5, .5)
    s["kalshi"] = {x: dict(bid=b, ask=round(b + .01, 2), bid_sz=500, ask_sz=500) for x, b in (("A", abid), ("B", bbid))}
    return s


@pytest.mark.parametrize("abid,bbid", [(.44, .44), (.55, .55)])            # YES+YES is cheap, then NO+NO is cheap
@pytest.mark.parametrize("winner", ["A", "B"])
def test_kalshi_only_arbitrage(abid, bbid, winner):
    e = KalshiArb(CFG)
    for t in (0, 2, 4, 7):
        e.step(own(t, abid, bbid))
    e.step(dict(t=99, game="G", result=winner))
    tr = e.trades[0]
    assert tr["entry"] == .90 and tr["qty"] == 111
    assert tr["pnl"] == pytest.approx(111 * .10 - 2 * fee(111, .45))
    assert e.cash["kalshi"] == pytest.approx(1000 + tr["pnl"])


def test_kalshi_only_arbitrage_ignores_normal_prices():
    e = KalshiArb(CFG)
    for t in range(0, 20, 2):
        e.step(own(t, .50, .49))
    assert e.signals == 0 and e.gaps["before fees"] == 0


def late(t, bid, mins, game="NBA:d:A-B", **kw):
    return {**snap(t, bid, .5, **kw), "game": game, "mins": mins}


def test_late_favorite_rule_waits_buys_once_and_holds():
    from holds import HoldRule
    h = HoldRule("nba_81", REAL)
    h.step(late(0, .85, 100))                                    # too early in the game
    assert not h.pending
    h.step(late(10, .85, 117)); h.step(late(12, .85, 117))
    assert not h.pos                                             # order still delayed
    h.step(late(14, .85, 117)); h.step(late(30, .30, 118)); h.step(late(40, .85, 119))
    assert h.signals == 1 and h.pos["NBA:d:A-B"]["qty"] == int(50 / .86)      # held through the drop
    h.step(dict(t=99, game="NBA:d:A-B", result="B"))
    assert h.trades[0]["pnl"] == pytest.approx(-58 * .86 - fee(58, .86))
    n = HoldRule("nba_81", CFG)
    n.step(late(0, .85, 170, game="NHL:d:A-B"))
    n.step(late(0, .96, 130)); n.step(late(2, .70, 130))
    assert n.signals == 0                                        # wrong league, too expensive, too cheap


def test_open_bets_are_carried_over_and_settled_once(tmp_path, monkeypatch, capsys):
    import json
    mk = lambda tk: dict(variant="nba_81", game="NBA:d:" + tk, team="A", opened=1, qty=58, entry=.86, fees=.49, bet_pct=.05, ticker=tk)
    (tmp_path / "open-1.json").write_text(json.dumps([mk("W"), mk("L"), mk("X")]))
    res = {"W": "yes", "L": "no", "X": None}
    monkeypatch.setattr(feeds, "kalshi_result", lambda tk: res[tk])
    bot.settle(str(tmp_path))
    assert [p["ticker"] for p in json.loads((tmp_path / "open-1.json").read_text())] == ["X"]
    res["X"] = "yes"
    bot.settle(str(tmp_path)); bot.settle(str(tmp_path))
    rows = list(csv.DictReader(open(tmp_path / "trades-carried-1.csv")))
    assert [float(r["exit"]) for r in rows] == [1, 0, 1] and not (tmp_path / "open-1.json").exists()
    assert float(rows[0]["pnl"]) == pytest.approx(58 * .14 - .49)


def test_sports_day_runs_from_5am_to_5am():
    from zoneinfo import ZoneInfo
    from window import day_ends, sports_day
    at = lambda *a: datetime(2026, 12, *a, tzinfo=ZoneInfo("America/New_York"))
    assert sports_day(at(25, 12, 0)) == sports_day(at(26, 1, 30)) == sports_day(at(26, 4, 59)) == "2026-12-25"
    assert sports_day(at(26, 5, 0)) == "2026-12-26" and day_ends(at(26, 1, 30)) == at(26, 5, 0)


def test_old_polymarket_us_copies_are_never_used():
    stale = [both(t, .50, .62, age=18) for t in range(0, 40, 2)]                      # a 12c "gap" against an old copy
    e = arb(stale)
    assert e.signals == 0 and e.gaps["before fees"] == 0 and e.quotes == {"fresh": 0, "old": 20}
    # Order sent on a fresh price, then only old copies: wait for a fresh one before deciding what filled
    e = arb(GAP + [both(7, .50, .62, age=9), both(9, .50, .62, age=11)])
    assert e.pending and not e.pos
    e.step(both(12, .50, .50, age=1))                                                  # it had already moved
    assert e.broken == 1
    e = arb(GAP + [both(t, .50, .62, age=20) for t in range(7, 40, 2)])                # never fresh again: assume the worst
    assert e.broken == 1 and e.trades[0]["pnl"] < 0


def test_polymarket_us_timestamp():
    raw = pus_raw(".4", ".5")
    assert feeds.pus_time(raw) is None
    raw["marketData"]["transactTime"] = "2026-12-23T11:52:35.166826008Z"
    assert feeds.pus_time(raw) == pytest.approx(datetime(2026, 12, 23, 11, 52, 35, 166826, tzinfo=timezone.utc).timestamp())
    assert bot.pus_age(({}, 100.0), 107.2) == 7.2 and bot.pus_age(None, 5) is None


def test_relisted_polymarket_us_market_uses_newest_version():
    mk = lambda slug: {"slug": slug, "marketSides": [{"description": "76ers", "long": True}, {"description": "Lakers", "long": False}]}
    ev = {"markets": [mk("aec-nba-phi-lal-2026-12-25-v2"), mk("aec-nba-phi-lal-2026-12-25"), mk("aec-nba-phi-lal-2026-12-25-1h")]}
    gid, m = feeds.parse_pus_event("NBA", ev)
    assert gid == "NBA:2026-12-25:76ers-Lakers" and m == dict(slug="aec-nba-phi-lal-2026-12-25-v2", long="76ers", short="Lakers")


def test_polymarket_us_games_take_turns():
    asked = {}
    a = bot.pus_turn(["g1", "g2", "g3", "g4"], set(), asked)
    b = bot.pus_turn(["g1", "g2", "g3", "g4"], set(), asked)
    assert set(a) | set(b) == {"g1", "g2", "g3", "g4"}
    assert bot.pus_turn(["g1", "g2", "g3", "g4"], {"g4"}, asked)[0] == "g4"


def test_speed_slows_down_when_told_and_recovers(monkeypatch):
    import requests
    sp, r = bot.Speed(), requests.Response()
    r.status_code = 429

    def no(*a):
        raise requests.HTTPError(response=r)
    monkeypatch.setattr(feeds, "poly_books", lambda t: {})
    monkeypatch.setattr(feeds, "kalshi_books", no)
    assert sp.gap == CFG["poll_seconds"] and sp.fetch([], [])[0] is None
    assert sp.gap >= .45 and sp.errors["Kalshi 429"] == 1
    monkeypatch.setattr(feeds, "kalshi_books", lambda t, p: {})
    for _ in range(60):
        sp.fetch([], [])
    assert sp.gap == CFG["poll_seconds"]


def test_order_is_not_confirmed_by_a_copy_from_before_it():
    e = arb(GAP + [both(7, .50, .62, age=2)])                    # made at 5, but the order arrived at 7
    assert e.pending and not e.pos
    e.step(both(8, .50, .62, age=0.5))
    assert e.pos


def test_recordings_survive_a_cut_off_file(tmp_path):
    import gzip
    p = tmp_path / "ticks-1.jsonl.gz"
    with gzip.open(p, "wt") as f:
        f.write('{"t": 1}\n' * 5000)
    p.write_bytes(p.read_bytes()[:-20])
    assert 0 < len(list(feeds.recording(str(p)))) <= 5000


def test_soccer_has_three_outcomes():
    import teams
    teams.LEARNED["EPL"].clear()
    mk = lambda loc, short: {"team": dict(location=loc, name=loc, displayName=loc, shortDisplayName=short), "score": "0"}
    e = feeds.parse_espn("EPL", {"events": [
        {"date": "2026-12-26T15:00Z", "status": {"type": {"state": "in"}}, "competitions": [{"competitors": [mk(*a), mk(*b)]}]}
        for a, b in [(("Aston Villa", "Aston Villa"), ("Leeds United", "Leeds")),
                     (("Tottenham Hotspur", "Spurs"), ("AFC Bournemouth", "Bournemouth"))]]})
    k = feeds.parse_kalshi_event("EPL", {"event_ticker": "KXEPLGAME-26DEC26AVLLEE", "markets": [
        {"ticker": "KXEPLGAME-26DEC26AVLLEE-" + a, "yes_sub_title": b} for a, b in (("AVL", "Aston Villa"), ("LEE", "Leeds United"), ("TIE", "Tie"))]})
    pm = lambda s, title, i: {"slug": s, "groupItemTitle": title, "outcomes": '["Yes", "No"]', "clobTokenIds": f'["y{i}","n{i}"]'}
    p = feeds.parse_poly_soccer("EPL", [
        pm("epl-ast-lee-2026-12-26-ast", "Aston Villa FC", 1), pm("epl-ast-lee-2026-12-26-draw", "Draw (Aston Villa FC vs. Leeds United FC)", 2),
        pm("epl-ast-lee-2026-12-26-lee", "Leeds United FC", 3), pm("epl-tot-bou-2026-12-26-tot", "Tottenham Hotspur FC", 4)])
    gid = "EPL:2026-12-26:Aston Villa-Leeds United"
    assert k == (gid, {"Aston Villa": "KXEPLGAME-26DEC26AVLLEE-AVL", "Leeds United": "KXEPLGAME-26DEC26AVLLEE-LEE", "Draw": "KXEPLGAME-26DEC26AVLLEE-TIE"})
    assert p == {gid: {"Aston Villa": "y1", "Draw": "y2", "Leeds United": "y3"}} and gid in e       # Spurs game incomplete: skipped
    assert team("EPL", "Tottenham") == "Tottenham Hotspur" and team("EPL", "Bournemouth") == "AFC Bournemouth"


def three(t, h, ref_h):
    b = lambda x: dict(bid=x, ask=round(x + .01, 2), bid_sz=500, ask_sz=500)
    m = lambda x: dict(mid=x, spread=.01)
    return dict(t=t, game="EPL:d:H-A", live=True, mult=1.0, kalshi={"H": b(h), "A": b(.24), "Draw": b(.25)},
                ref={"H": m(ref_h), "A": m(.2), "Draw": m(.2)})


def test_scalper_trades_soccer_and_two_team_arbitrage_stays_out():
    snaps = [three(0, .50, .505), three(2, .50, .505), three(4, .50, .62), three(7, .50, .62)]
    e = play(snaps)
    assert e.pos["EPL:d:H-A"]["team"] == "H"
    e.step(dict(t=99, game="EPL:d:H-A", result="Draw"))
    assert e.trades[0]["exit"] == 0                                        # a draw loses a bet on the home team
    k = KalshiArb(CFG)
    for s in snaps:
        k.step(s)
    assert k.signals == 0 and k.gaps["before fees"] == 0


def test_baseball_names_and_doubleheaders(monkeypatch):
    from teams import NAMES
    assert len(NAMES["MLB"]) == 30 and team("MLB", "Boston Red Sox") == "Red Sox" and team("MLB", "CWS") == "White Sox"
    ev = lambda n, a, b: {"event_ticker": f"KXMLBGAME-27APR10{n}{a}{b}", "markets": [{"ticker": f"KXMLBGAME-27APR10{n}{a}{b}-{x}"} for x in (a, b)]}
    monkeypatch.setattr(feeds, "get", lambda *a, **k: {"events": [ev("1310", "BOS", "NYY"), ev("1905", "BOS", "NYY"), ev("1905", "SF", "LAD")]})
    games, bad = feeds.kalshi_games("MLB")
    assert list(games) == ["MLB:2027-04-10:Dodgers-Giants"]                 # same teams twice in a day: can't tell them apart


def test_chain_decisions():
    H, now = 3600, 1000.0
    d = lambda kind, starts, ran=(), ok=True: bot.decide(kind, ["g"] * len(starts), starts, now, ran, ok)
    assert d("knock", [now + 2 * H]) == "go" and d("knock", [now + 5 * H]) == "wait"
    assert d("knock", [now - H, now + 5 * H]) == "go"                        # one is live
    assert d("chain", [now + 5 * H]) == "go"                                 # keep waiting for the evening games
    assert d("knock", []) == "wait" and d("knock", [], ran=[1]) == "report"  # no games today / finished but not reported
    assert d("chain", [], ok=False) == "go" and d("knock", [], ran=[1], ok=False) == "wait"


def test_games_left():
    v = lambda state, start: dict(state=state, start=start)
    now = 100_000.0
    sc = {"NBA:2026-12-25:A-B": v("post", now - 9000), "NBA:2026-12-25:C-D": v("pre", now + 9000), "NBA:2026-12-26:E-F": v("pre", now + 90000),
          "NBA:2026-12-25:G-H": v("in", now - 500), "NBA:2026-12-25:I-J": v("in", now - 30000), "NBA:2026-12-25:K-L": v("pre", now + 10)}
    kal = {g: {} for g in sc if "K-L" not in g}
    assert bot.games_left(sc, kal, "2026-12-25", now) == ["NBA:2026-12-25:C-D", "NBA:2026-12-25:G-H"]


@pytest.mark.parametrize("espn_dies", [False, True])
def test_run_ends_when_the_days_games_are_over(tmp_path, monkeypatch, espn_dies):
    import json
    from holds import HoldRule
    monkeypatch.chdir(tmp_path)
    base = 1_797_986_000.0
    clock = {"t": base}
    monkeypatch.setattr(bot.time, "time", lambda: clock["t"])
    monkeypatch.setattr(bot.time, "sleep", lambda s: clock.__setitem__("t", clock["t"] + max(s, 1)))

    class Now:
        def __init__(self, fn, *a):
            self.value = fn(*a)
        done = staticmethod(lambda: True)
        result = lambda self: self.value
    monkeypatch.setattr(bot, "background", Now)
    monkeypatch.setattr(bot, "PUS_LEAGUES", [])
    gid, el = "NBA:2026-12-22:Celtics-Lakers", lambda: clock["t"] - base

    def scores(lg):
        if espn_dies and el() > 400:
            raise OSError("score page down")
        if lg != "NBA":
            return {}
        return {gid: dict(state="in" if el() < 600 else "post", score={}, start=base - 120 * 60)}
    monkeypatch.setattr(feeds, "scores", scores)
    monkeypatch.setattr(feeds, "learn_names", lambda lg: None)
    monkeypatch.setattr(feeds, "fee_multiplier", lambda lg: 1.0)
    monkeypatch.setattr(feeds, "kalshi_games", lambda lg: ({gid: {"Celtics": "C", "Lakers": "L"}} if lg == "NBA" else {}, []))
    monkeypatch.setattr(feeds, "poly_games", lambda l: {})
    monkeypatch.setattr(feeds, "poly_books", lambda t: {})
    bk = lambda b: dict(bid=b, ask=round(b + .01, 2), bid_sz=900, ask_sz=900)
    monkeypatch.setattr(feeds, "kalshi_books", lambda t, p: {"C": bk(.88), "L": bk(.11)} if el() < 600 else {"C": None, "L": None})
    monkeypatch.setattr(feeds, "kalshi_result", lambda tk: ("yes" if tk == "C" else "no") if el() > 1500 else None)
    bot.run(60)
    r = json.load(open(glob.glob("data/run-*.json")[0]))
    if espn_dies:                                                     # can't see the scores: never call the day over
        assert open("data/status").read() == "more" and el() >= 3600
        return
    assert open("data/status").read() == "done" and 1500 < el() < 1800
    assert r["day"] == "2026-12-22" and r["watched"] == [gid]
    t = list(csv.DictReader(open(glob.glob("data/trades-*.csv")[0])))
    assert [(x["variant"], x["team"], x["exit"]) for x in t] == [("nba_81", "Celtics", "1.0")]
    text = bot.daily("data", "2026-12-22")
    assert "Tuesday, December 22" in text and "**Games watched:** 1 (1 NBA)" in text and "| Celtics-Lakers | Celtics | NBA 81-95c, hold | $50 | 89c | 100c | +$" in text
    assert "**Today: +$" in text and "Too early (1/300 trades" in text


def test_football_longshot_uses_its_own_numbers():
    from holds import HoldRule
    h = HoldRule("football_longshot", REAL)
    g = "NCAAF:d:A-B"
    h.step(late(0, .04, 160, game=g))                                  # 78% through: too early
    assert not h.pending
    h.step(late(10, .04, 180, game=g)); h.step(late(14, .04, 180, game=g))
    assert h.pos[g]["qty"] == 500 and h.pos[g]["team"] == "A"          # all 500 on offer
    n = HoldRule("football_longshot", CFG)
    n.step(late(0, .04, 180, game="NBA:d:A-B")); n.step(late(0, .85, 180, game="NFL:d:A-B"))
    assert n.signals == 0 or n.pending["NFL:d:A-B"]["team"] == "B"


def test_bets_are_5_to_10_percent():
    from engine import bet_share
    from holds import HoldRule
    assert [bet_share(REAL, x) for x in (-1, 0, .5, 1, 9)] == [.05, .05, .075, .10, .10]

    def size(mid):
        h = HoldRule("nba_81", REAL)
        for t in (0, 4):
            s = late(t, .84, 120, sz=9999)
            s["ref"]["A"]["mid"] = mid
            h.step(s)
        p = h.pos["NBA:d:A-B"]
        return p["qty"] * p["entry"]
    assert size(.80) == pytest.approx(50, abs=1) and size(.85) == pytest.approx(75, abs=1) and size(.90) == pytest.approx(100, abs=1)
    big = Engine("standard", REAL)
    for s in JUMP + [snap(7, .50, .62)]:                         # edge about 7c: a strong signal
        big.step(s)
    assert big.pos["G"]["qty"] == int(100 / .51)


def test_balance_carries_over_and_open_bets_are_set_aside(tmp_path):
    import json
    (tmp_path / "trades-1.csv").write_text("variant,game,pnl,fees\nnba_81,g,-300,1\nnba_81,g2,50,1\nstandard,g,-10,1\nold_thing,g,99,1\n")
    (tmp_path / "open-1.json").write_text(json.dumps([dict(variant="nba_81", qty=700, entry=1.0, fees=0)]))
    (tmp_path / "archive").mkdir()
    (tmp_path / "archive" / "trades-0.csv").write_text("variant,game,pnl,fees\nnba_81,g,-500,1\n")
    es = {e.name: e for e in bot.engines(folder=str(tmp_path))}
    h = es["nba_81"]
    assert (h.balance, h.reserved, es["standard"].cash, es["picky"].cash) == (750, 700, 990, 1000)
    h.step(late(0, .84, 120, sz=9999)); h.step(late(4, .84, 120, sz=9999))
    assert h.pos["NBA:d:A-B"]["qty"] == int(750 * .05 / .85)
    h.pos.clear(); h.done.clear(); h.reserved = 740              # only $10 free: can't bet more than that
    h.step(late(10, .84, 120, sz=9999)); h.step(late(14, .84, 120, sz=9999))
    assert h.pos["NBA:d:A-B"]["qty"] == int(9.5 / .85)


def test_nothing_runs_before_the_start_date(tmp_path, monkeypatch):
    from window import closed
    monkeypatch.chdir(tmp_path)
    assert not closed("2026-12-26")
    (tmp_path / "start.txt").write_text("2026-12-27\n")
    assert closed("2026-12-26") and not closed("2026-12-27") and not closed("2027-01-03")
    (tmp_path / "end.txt").write_text("2027-01-26\n")
    assert not closed("2027-01-26") and closed("2027-01-27")
    (tmp_path / "results" / "reports").mkdir(parents=True)
    (tmp_path / "results" / "reports" / "2026-12-27.md").write_text("done")
    assert closed("2026-12-27")


def test_81_rule_covers_every_sport_once():
    from holds import LENGTH, HoldRule
    rules = {n: r["leagues"] for n, r in REAL["hold_rules"].items() if n.endswith("_81")}
    assert sorted(l for ls in rules.values() for l in ls) == sorted(REAL["leagues"])
    for n, (lg,) in rules.items():
        assert n in bot.LABEL
        h, g = HoldRule(n, REAL), f"{lg}:d:A-B"
        early, late_ = LENGTH[lg] * .78, LENGTH[lg] * .82
        h.step(late(0, .85, early, game=g))
        assert not h.pending
        h.step(late(5, .85, late_, game=g)); h.step(late(9, .85, late_, game=g))
        assert h.pos[g]["team"] == "A" and h.pos[g]["qty"] == int(50 / .86)
        h.step(dict(t=99, game=g, result="A"))
        assert h.balance > 1000
    # Soccer: a late draw can be the favorite, and a win by either team loses that bet
    h, g = HoldRule("epl_81", REAL), "EPL:d:H-A"
    b = lambda x: dict(bid=x, ask=round(x + .01, 2), bid_sz=900, ask_sz=900)
    for t in (0, 4):
        h.step(dict(t=t, game=g, live=True, mins=100, kalshi={"H": b(.07), "A": b(.05), "Draw": b(.86)}))
    assert h.pos[g]["team"] == "Draw"
    h.step(dict(t=99, game=g, result="H"))
    assert h.trades[0]["exit"] == 0
