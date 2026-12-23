"""Every strategy, as an entry rule and an exit rule. Prices are dollars (0.60 = 60c).

v = one team's view of one game. v.ask[t], v.bid[t], v.mid[t] are prices at the end of minute t after the start.
v.frac(t) = how far through a normal-length game we are, so nothing peeks at when the game really ended."""


class Strat:
    def __init__(self, key, idea, enter, exit=None, n=1, gap=10):
        self.key, self.idea, self.enter, self.exit, self.n, self.gap = key, idea, enter, exit, n, gap


def move(v, t, k):
    return v.mid[t] - v.mid[t - k] if t - k >= 0 and v.ok(t - k) else 0


def mins(m):
    return lambda v, t, e, t0: t - t0 >= m


def tp_sl(up, dn, m=999):
    return lambda v, t, e, t0: v.bid[t] >= e + up or v.bid[t] <= e - dn or t - t0 >= m


def avg(v, t, k):
    xs = [v.mid[i] for i in range(max(0, t - k), t) if v.ok(i)]
    return sum(xs) / len(xs) if len(xs) >= k // 2 else None


def trail(d):
    return lambda v, t, e, t0: v.mid[t] <= max(v.mid[i] for i in range(t0, t + 1) if v.ok(i)) - d


def first_cross(v, t, lvl):
    return v.mid[t] >= lvl > v.mid[t - 1] if t and v.ok(t - 1) else False


A = lambda v, t, lo, hi: lo <= v.ask[t] <= hi
S = Strat
ALL = [
    S("coin_flip_hold", "Control: random team at a random time, hold to the end", lambda v, t: v.rnd(t) < .012),
    S("coin_flip_10min", "Control: random team, sell after 10 minutes", lambda v, t: v.rnd(t) < .012, mins(10)),
    # hold to the end
    S("start_favorite", "Buy the favorite at tip-off", lambda v, t: t == 1 and A(v, t, .55, .90)),
    S("start_underdog", "Buy the underdog at tip-off", lambda v, t: t == 1 and A(v, t, .10, .45)),
    S("rule_81", "Your Bitcoin rule: 81-95c in the last stretch", lambda v, t: v.frac(t) > .8 and A(v, t, .81, .95)),
    S("rule_81_stop70", "Same, sell if it drops to 70c", lambda v, t: v.frac(t) > .8 and A(v, t, .81, .95),
      lambda v, t, e, t0: v.bid[t] <= .70),
    S("heavy_favorite", "Buy 90-97c any time after the first quarter", lambda v, t: v.frac(t) > .25 and A(v, t, .90, .97)),
    S("halftime_leader", "Buy the 60-80c team at halftime", lambda v, t: abs(v.frac(t) - .5) < .012 and A(v, t, .60, .80)),
    S("longshot", "Buy 5-12c teams mid-game and hope", lambda v, t: .3 < v.frac(t) < .8 and A(v, t, .05, .12)),
    S("late_longshot", "Buy 3-10c teams near the end", lambda v, t: v.frac(t) > .85 and A(v, t, .03, .10)),
    S("comeback_hold", "Pregame favorite (65c+) falls under 45c: buy, hold", lambda v, t: v.pre >= .65 and v.ask[t] <= .45 and v.frac(t) < .75),
    # comebacks and overreactions
    S("comeback_scalp", "Same, sell at +10c or -10c", lambda v, t: v.pre >= .65 and v.ask[t] <= .45 and v.frac(t) < .75, tp_sl(.10, .10)),
    S("buy_dip_8", "Team drops 8c+ in 3 min: buy it, sell after 10", lambda v, t: move(v, t, 3) <= -.08 and A(v, t, .15, .85), mins(10), 3),
    S("buy_dip_15", "Team drops 15c+ in 5 min: buy it, sell at +6c/-8c", lambda v, t: move(v, t, 5) <= -.15 and A(v, t, .15, .85), tp_sl(.06, .08, 20), 3),
    S("buy_dip_hold", "Team drops 15c+ in 5 min: buy, hold to the end", lambda v, t: move(v, t, 5) <= -.15 and A(v, t, .15, .85)),
    S("back_to_average", "Price 7c under its 15-min average: buy, sell at average", lambda v, t: (avg(v, t, 15) or 0) - v.mid[t] >= .07 and A(v, t, .15, .85),
      lambda v, t, e, t0: v.mid[t] >= (avg(v, t, 15) or 1) or t - t0 >= 15, 3),
    # following the move
    S("momentum_8", "Team jumps 8c+ in 3 min: follow, sell after 10", lambda v, t: move(v, t, 3) >= .08 and A(v, t, .15, .85), mins(10), 3),
    S("momentum_hold", "Team jumps 15c+ in 5 min: follow, hold to the end", lambda v, t: move(v, t, 5) >= .15 and A(v, t, .15, .85)),
    S("slow_trend", "Up 10c+ over 20 min: follow with a 7c trailing stop", lambda v, t: move(v, t, 20) >= .10 and A(v, t, .20, .85), trail(.07), 2),
    S("underdog_takes_lead", "Pregame underdog (<40c) first crosses 55c: buy, hold", lambda v, t: v.pre <= .40 and first_cross(v, t, .55)),
    S("breakout_75", "First time a team hits 75c: buy, trailing stop 10c", lambda v, t: first_cross(v, t, .75), trail(.10)),
    S("close_game_push", "Late, 40-60c, buy whoever is rising", lambda v, t: v.frac(t) > .85 and A(v, t, .40, .60) and move(v, t, 3) >= .04),
    # Polymarket.com as the signal
    S("poly_gap_scalp", "Polymarket 3c+ higher: buy on Kalshi, sell when it closes", lambda v, t: v.gap(t) >= .03 and A(v, t, .10, .90),
      lambda v, t, e, t0: v.gap(t, "bid") <= .005 or t - t0 >= 10, 3),
    S("poly_gap_hold", "Polymarket 3c+ higher: buy on Kalshi, hold to the end", lambda v, t: v.gap(t) >= .03 and A(v, t, .10, .90)),
    S("poly_moves_first", "Polymarket jumps 4c+, Kalshi under half of that", lambda v, t: v.pmove(t) >= .04 and move(v, t, 1) <= v.pmove(t) / 2 and A(v, t, .10, .90), mins(3), 3),
]
MAKER = [("maker_favorite", "Wait at the bid for the 55-90c favorite at tip-off, hold"),
         ("maker_dip", "Rest a bid 4c under the price, sell 4c higher, give up after 15 min")]
