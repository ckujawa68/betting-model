# NBA and NHL ratings models v1 (Dec 3, 2026)

**Question.** Do simple team ratings, fitted only on games before each date, price NBA spreads or NHL
moneylines better than the closing line? And if a market blend gives the model only the weight it has
earned, does that blend beat the line?

**Model** (`sports/pro/ratings.py`). One number per team plus home advantage, fitted by weighted ridge
regression on final margins: recent games count more (half-life), and last season's final ratings, shrunk,
are the starting point. The spread of results around the fair margin (sigma) turns it into a probability:
NBA cover chance at the posted spread, NHL win chance (final scores have no ties).

**Data.** `data/history/nba.json` (closing spreads, 2007-08 to 2025-26) and `nhl.json` (closing moneylines,
2007-08 to 2021-22, plus part of 2022-23). Settings tuned on 2008-09 to 2010-11 by how well they predict
results, then frozen; every later season scored once, with sigma and the blend weight fitted on earlier
seasons only. Code: `experiments/pro_v1.py`; numbers: `pro_v1_results.json`.

Settings chosen: NBA half-life 120 days, ridge 12, keep 80% of last season;
NHL half-life 240 days, ridge 60, keep 100% of last season.

## Results on unseen seasons

| | NBA spreads (19,182 games, 2011-12 to 2025-26) | NHL moneylines (14,015 games, 2011-12 to 2022-23) |
|---|---|---|
| Log loss, market (closing line) | 0.6931 | 0.6689 |
| Log loss, ratings model alone | 0.7182 | 0.6735 |
| Log loss, market blend | 0.6935 | 0.669 |
| Model's bets | 3+ pts: 3173-3246 (49.4%, -5.6%); 7+ pts: 410-437 (48.4%, -7.6%) | 3+ pts over break-even: 2240-2844 (44.1%, -2.8%); 8+: 365-496 (42.4%, +2.7%) |
| Blend's bets | 53.4%+ cover: 175-184 (48.7%, -6.9%) | 1+ pt over break-even: 296-409 (42.0%, -5.6%); 3+: 23-22 (51.1%, +10.7%) |

NBA bets at -110; NHL bets at the real closing prices.

**Neither model beats the closing line, and the blends only tie it.** In the NBA the weight the market leaves
for a ratings model has shrunk year by year: from about 0.16-0.21 in 2011-12 to 0.04-0.055 in 2025-26.
The model's NBA edges are badly overconfident (its "60-70%" picks covered 49.5%). The NHL model is well
calibrated, but the closing moneyline is better calibrated and more decisive. The NHL model's 8+ point
edges (+2.7% on 861 bets) and the blend's 3+ point edges (+10.7% on 45 bets) are within what luck alone
produces at those sample sizes.

## What runs live

- Nightly (`engine/pro_models.py`): refit on this season's ESPN finals (preseason dropped), starting from
  last season (history for the NBA, backfilled results for the NHL), and write fair lines for every
  upcoming game the hourly ESPN check has a line for.
- Each morning (`engine/pro_picks.py`): champion and challenger picks per sport, graded nightly with CLV
  from `data/game_lines`, and every game on the board scored by the market scoreboard.
- Bet rules were set before looking at these results and are not tuned to them: NBA champion |edge| >= 3
  points, challenger 53.4%+ cover; NHL champion 3+ points over break-even, challenger 1+.

**Next for these models**, if they are to have a chance: information the closing line may not have at
pick time (injuries and rest from the scouting inbox, confirmed starting goalies for the NHL), and testing
against morning lines rather than closing lines once our own snapshots cover a season.
