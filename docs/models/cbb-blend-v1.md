# College basketball market blend (`cbb-blend-v1`)

*Challenger, CBB. Card rebuilt 2027-01-01.*

## What it does
The ratings model shrunk toward the posted line: fair spread = w x model + (1 - w) x posted spread.

## Data
The ratings model's fair lines and the morning DraftKings/FanDuel line.

## Method
w fitted by least squares on walk-forward predictions against closing lines, 2016-17 to 2023-24: about 0.08 in Nov-Dec and 0.025 from January (`sports/cbb/blend_params.json`).

## Bet rule (model-only track, never bet with money)
Model-only pick when the blend's cover probability is 53.4%+ (break-even at -110 plus 1 point).

## Test on unseen seasons
Walk-forward, 24,509 games (2018-19 to 2023-24), against closing spreads.
- Log loss: market 0.6931, model alone 0.7331, blend 0.693 (lower is better; a coin flip is 0.6931)
- Blend edges of 1+ point: 78-49 (61.4%, ROI +17.3% at -110)

## Live record
- Its bets: 0-1, -1.00 units, average CLV +1.00 (1), 0 pending
- Every game on the board: 638 scored, log loss 0.694 vs market 0.6928 (skill -0.0012)

## Limits
Fitted on closing lines; morning lines may deserve a larger weight. From January it almost never bets.

## Promotion
A challenger replaces its champion only after 200+ graded live bets with better log loss against the market and better average CLV. A model gets a vote on real picks only after 200+ graded games where siding with it beat the closing line by more than 0.5 points on average and covered 53%+.

## Files
- `experiments/blend_v1.py`
- `experiments/blend_v1_results.md`
- `engine/model_picks.py`

[All model cards](index.md)
