# Vector model v1: college basketball (Dec 3, 2026)

**Question.** If every game becomes a vector of numbers known before tip-off, can a model learn
weights that beat the closing spread?

**Data.** 28,638 games from `data/history/cbb.json` where both teams had played at least 4 games
that season. Target: did the home team cover the closing spread (pushes dropped).
Trained on 2015-16 to 2020-21 (18,270 games), tested on 2021-22 to 2023-24 (10,368 games the
model never saw). Break-even at -110 is 52.4%.

**Features (11).** Spread, home underdog, neutral court, Nov-Dec, rest edge, total line,
a crude rating gap (season-to-date average margins vs the spread), each team's cover margin over
its last 10 games and season to date.

## Results on the test seasons

| Method | Overall right | Most confident picks |
|---|---|---|
| Weighted vector (logistic regression) | 50.7% | 1,688 picks at 53.1%; 288 at 54.2% |
| Boosted trees (finds combinations) | 50.3% | 1,333 picks at 52.7% |
| Similar games (300 nearest past games) | 50.1% | 827 picks at 52.7% |

Log loss was 0.6932 against 0.6931 for a coin flip. The confident slices sit inside the noise
for their sample sizes. **No usable edge yet.**

## What the weights say

- Biggest weight (negative): teams that have covered a lot this season tend to stop covering.
  The line catches up and overshoots.
- Second (positive): when the crude rating disagrees with the spread, the rating is slightly
  more often right.
- Related features partly cancel each other, so individual weights should be read loosely.

## Why it is close to 50%, and what v2 needs

The closing line already prices in almost everything these features know. The method is
sound; the information is not new. v2 should add what the line may not have absorbed yet:

1. Injury and lineup news (from the scouting inbox), converted into numbers.
2. Morning lines instead of closing lines (our own snapshots, from Dec 2026 on).
3. Richer team stats: efficiency, pace, player value, travel distance.

Rule for promotion: a model only gets a vote in real picks after it beats the current approach
on unseen seasons **and** on closing-line value in live practice picks.
