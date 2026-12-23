# Sports scalper and arbitrage bot (paper only)

Watches live NFL, NBA and NHL games. When Polymarket's price jumps and Kalshi hasn't caught up yet, it
"buys" on Kalshi with fake money and "sells" once the gap closes. It has no login and no code that can place
a real order.

A second strategy, `arbitrage`, uses **both apps**: it buys one team on Kalshi and the other team on
Polymarket US when the pair costs less than $1 after fees. One of the two has to win and pay $1.

Every strategy gets its own pretend $1,000.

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
| `python bot.py replay` | Re-runs your current settings on recorded prices in `data/` |
| `python bot.py report --data results` | Adds up all runs |

## Rules (all in config.json)
- **Buy** only if the profit left after both fees and the spread is at least 1c per contract, Polymarket moved
  3c+ within 45 seconds, and Kalshi has followed less than half of that move.
- **Delay:** every order waits 3 seconds, then fills only if the price is still there, up to the size on offer.
- **Sell** when the gap closes, Polymarket falls 5c below the buy price, or after 3 minutes.
- **Size** 2% of the balance. New buys stop after a 15% loss in a run.

**Arbitrage:** $500 on each app, $100 per trade (about $50 a side), up to 3 per game. It needs at least 1c profit per
pair after both fees, and a gap that has lasted 4 seconds. If only one side fills, it buys the other side at the
worse price or sells back, whichever loses less. That loss is counted. Pairs still open when a run ends are counted at $1.

A pair can fail to pay exactly $1 if the apps settle a postponed or tied game differently. Paper results ignore that.

**GitHub limit:** Polymarket US blocks GitHub's servers, so on GitHub only the scalper trades. The arbitrage
strategy sits out until the bot runs somewhere Polymarket US accepts.

**Two Polymarkets:** polymarket.com (international) is only a price signal here, because US residents can't
trade there. The arbitrage strategy uses the US app's own prices from gateway.polymarket.us.

Three scalper versions run side by side: `standard`, `picky` (needs bigger gaps) and `gap_only` (buys any gap, no
"who moved first" check; it is there for comparison).

## Reading the result
Ignore profit until a version has 100+ trades over 30+ games. `PROMISING` means the whole 95% range is above
zero. With four strategies, one can look good by luck, and settings tuned by `replay` must be tested again on
new games. Real trading would do worse than paper: other bots compete for the same prices.
