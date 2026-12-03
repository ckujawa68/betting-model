# Market blend v1: college basketball (Dec 3, 2026)

**Question.** The ratings model's 8-12 point edges against the posted line look overconfident. If the
fair line is a weighted blend of the model and the market,

    blended fair home spread = w x model fair + (1 - w) x posted home spread

how much weight has the model earned, and does the blend beat the market on games it has never seen?

**Data.** The live model (`sports/cbb/cbbmodel.py` with the `run_live.py` settings and prior), run
walk-forward over 2016-17 to 2023-24: each game predicted only from games before its date. 31,242
games joined to the Covers closing spreads in `data/history/cbb.json` (-110 assumed). Code:
`experiments/blend_v1.py`; full numbers in `blend_v1_results.json`; every prediction in
`blend_v1_preds.csv.gz`.

**Method.** For each test season, w and sigma (the spread of margins around the fair line) are fitted
by least squares on the earlier seasons only, separately for Nov-Dec and Jan on, then the test season
is scored once. Test seasons 2018-19 to 2023-24 (24,509 games).

## Results on the test seasons

| | Market (closing line) | Ratings model alone | Market blend |
|---|---|---|---|
| Log loss, "home covers" | 0.6931 | 0.7331 | 0.6930 |
| Margin squared error (2023-24) | 120.7 | 132.7 | 120.6 |

Walk-forward weight on the model: 0.00 to 0.08 in Nov-Dec, 0.00 to 0.01 after. Fitted on all eight
seasons (the live settings, `sports/cbb/blend_params.json`): **0.082 in Nov-Dec, 0.025 from January.**

**The model's edges are badly overconfident.** Its probability (edge / sigma, sigma about 11 points)
against how often its side actually covered:

| Model edge | Games | Model says | Blend says | Covered |
|---|---|---|---|---|
| 0-1.5 | 9,392 | 52.6% | 50.0% | 49.7% |
| 1.5-3 | 6,576 | 57.8% | 50.1% | 49.5% |
| 3-5 | 4,304 | 63.5% | 50.3% | 50.5% |
| 5-7 | 1,847 | 69.8% | 50.6% | 50.9% |
| 7-10 | 1,192 | 76.6% | 51.1% | 49.1% |
| 10+ | 881 | 87.4% | 52.1% | 53.9% |

An 8-12 point edge is mostly noise: the closing line already knows what the ratings know. Betting
the raw model at 3+ points went 4,175-4,049 (50.8%, -3.1% ROI); at 7+ points 1,060-1,013 (51.1%).

## The one thing worth watching

Bets where the blend's cover chance clears 53.4% (break-even at -110 plus 1 point, about a 1-point
blended edge, which needs a raw edge of about 12 points in Nov-Dec) went **94-62 (60.3%)**, winning
in 4 of the 5 seasons that had any. Caveats, plainly: 156 games over six seasons is small, they are all
early-season games, and the threshold was looked at after seeing these test seasons, so this is a
lead to confirm live, not a proven edge. From January the blend weight (0.025) is too small for it
to bet at all.

## What runs live now

- `cbb-blend-v1` runs as a challenger next to the champion `cbb-ratings-v1` in `engine/model_picks.py`:
  same games, same morning line, its own picks (id `...-b-<espnId>`) and record.
- Both are scored on every board game, not just their bets, in `data/site/scoreboard.json`
  (`engine/scoreboard.py`), by log loss against the no-vig line and by closing-line value.
- Live picks use morning lines, which should be softer than these closes, so the weight fitted here
  is a floor for what the model may deserve against a morning line. Re-fit it on our own snapshots
  once a season of them exists.

**Promotion rule (unchanged).** The challenger replaces the champion only if, on live games, it has
the better log loss against the market and the better average CLV over 200+ graded bets.
