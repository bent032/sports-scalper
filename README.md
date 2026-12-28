# Sports scalper and arbitrage bot (paper only)

Watches live NFL, NBA, NHL, men's college basketball, college football and English Premier League games.
Baseball is set up too and starts when its season does. When Polymarket's price jumps and Kalshi hasn't caught up yet, it
"buys" on Kalshi with fake money and "sells" once the gap closes. It has no login and no code that can place
a real order.

A second strategy, `kalshi_arb`, uses only Kalshi. Each game has two markets, one per team. When covering both
teams costs less than $1 after fees, it buys both, because one of them has to pay $1.

`nba_81` buys an NBA team at 81-95c in the last stretch of a game and holds to the end. It was the best
result out of 27 strategies in `backtest/`, which may be luck, so its settings are locked and only new games count.
`nfl_81`, `nhl_81`, `cbb_81`, `cfb_81`, `epl_81` and `mlb_81` are the same rule in the other sports, each with its own
balance. In soccer it can also buy the draw. Bets still open when a run stops are settled later.

It runs by itself every day. A check every half hour starts it when a game is less than 3 hours away. When a run
ends and games are left, it starts the next one. When the day's games are over it saves a report in
`results/reports/`. A day ends at 5 AM New York time at the latest. GitHub's half-hour checks can
be late, so the first games may be missed. `football_longshot` buys NFL and college teams at 3-10c near the end. To stop it, open the
Actions tab, pick this workflow and choose **Disable workflow**.

Every strategy has its own pretend $1,000 balance that carries over from run to run. Bets are 5% of it when a trade only
just qualifies and up to 10% when it looks strong. Counting starts on the date in `start.txt`
and the bot stops by itself after the date in `end.txt`. Earlier results are kept in `results/archive/` and don't count.

## Set up on GitHub
1. Make a new repo and upload everything in this folder, including the hidden `.github` folder.
2. While games are on: **Actions > Sports scalper (paper only) > Run workflow**.
3. Read the `check` step first. Each league should show matched games, and the Kalshi and Polymarket prices
   for a team should be close. If it fails, stop there: nothing after it can be trusted.
4. The running total shows on the run's summary page. Trades are saved in `results/`.

Optional: add a secret named `ODDS_API_KEY` (the-odds-api.com). It is only a sanity check: a buy is blocked
if sportsbooks strongly disagree. Free keys run out quickly; live odds there refresh about every 40 seconds.

## Commands
| Command | What it does |
|---|---|
| `python bot.py simulate` | Tests the logic on invented games, no internet |
| `python bot.py check` | Tests every feed and shows matched games |
| `python bot.py run --minutes 180` | Paper trades and records every price |
| `python bot.py speed` | Measures how many times a second prices can be checked |
| `python bot.py replay` | Re-runs your current settings on recorded prices in `data/` |
| `python bot.py settle --data results` | Finishes bets left open by an earlier run |
| `python bot.py report --data results` | Adds up all runs |

## Rules (all in config.json)
- **Buy** only if the profit left after both fees and the spread is at least 1c per contract, Polymarket moved
  3c+ within 45 seconds, and Kalshi has followed less than half of that move.
- **Scanning:** Kalshi and Polymarket.com are checked 4 to 5 times a second, slower if they ask for it. Polymarket US
  allows far fewer requests, so its games take turns.
- **Delay:** every order waits 3 seconds (1 second in `standard_1s`), then fills only if the price is still there, up to the size on offer.
- **Sell** when the gap closes, Polymarket falls 5c below the buy price, or after 3 minutes.
- **Size** 5-10% of the balance. New buys stop after a 15% loss in a run.

**Kalshi arbitrage:** up to 3 trades per game. It needs at least 1c profit per pair after both fees, and
a gap that has lasted 4 seconds. If only one side fills, it buys the other side at the worse price or sells back,
whichever loses less. That loss is counted. Pairs still open when a run ends are counted at $1.

**Two-app arbitrage:** `two_app_arb` buys one team on Kalshi and the other on Polymarket US, with half its balance on each app. It
needs 2c profit after fees and takes at most half of what is on offer. Polymarket US's free feed hands out copies that
can be 10-30 seconds old, which shows gaps that don't exist, so the bot only uses prices 5 seconds old or newer. It
sometimes refuses GitHub's servers; then this strategy sits out. A pair can pay less than $1 if the apps settle a
postponed game differently.

**Two Polymarkets:** polymarket.com (international) is only a price signal here, because US residents can't trade there.

**College and soccer games:** names differ between sites, so the bot learns them from ESPN and skips any it can't match
for sure. Soccer has three outcomes (home, away, draw), so the arbitrage strategies skip it.

Three scalper versions run side by side: `standard`, `standard_1s` (faster orders) and `picky` (needs bigger gaps).

## Reading the result
Ignore profit until a version has 100+ trades over 30+ games. `PROMISING` means the whole 95% range is above
zero. With four strategies, one can look good by luck, and settings tuned by `replay` must be tested again on
new games. Real trading would do worse than paper: other bots compete for the same prices.
