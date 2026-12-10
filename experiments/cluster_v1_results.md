# Cluster model v1: college basketball (Dec 10, 2026)

**Question (H20, pre-registered before running):** do k-means clusters of games, built from pre-game features only,
find groups that cover or go over/under often enough to beat the closing line on seasons they never saw?

- Data: `data/history/cbb.json` closing lines, 34,527 games where both teams had 5+ prior games that season.
- Features (standardized on discovery): home closing spread, closing total, neutral site, days into the season, each
  team's games played, season-to-date average point margin, average cover margin and rest days, and the gap between the
  line and the two teams' average margins.
- Model: k-means++, k=10 (random_state 0), fitted on 2015-16 to 2022-23 (25,232 games). A cluster is selected when its
  discovery home-cover or over rate differs from 50% at p<0.05; its side is the one that won more.
- Test: 2023-24 and 2024-25 (7,039 games), priced at -110. Pass = 300+ bets, 52.4%+ combined and in each season.
  2025-26 is the vault and was not opened.

| Market | Selected clusters | 2023-24 | 2024-25 | Combined | Verdict |
|---|---|---|---|---|---|
| Spreads | none (all 10 between 48.2% and 50.6% in discovery) | - | - | - | nothing to bet |
| Totals | 0, 8, 9 (overs) | 53.2% (776) | 52.3% (1,664) | 52.6% (2,440), ROI +0.5% | **fail** by 0.06 pts in 2024-25 |

The over clusters beat the overall over rate (51.3% and 50.0%) by about 2 points in both test seasons. k=6 and k=15
were run as exploration only and did worse.

**Next (H21):** the k=10 model is frozen in `cluster_v1_frozen.json` and tracked on live 2026-27 games from Dec 10 by
`cluster_v1_forward.py` (nightly; output `data/site/cluster_v1_forward.json`). Bar: 300+ graded forward bets, 52.4%+
and above the over rate of all eligible games. Learning only; never a real pick unless it passes and the owner agrees.

Reproduce: `python3 experiments/cluster_v1.py > experiments/cluster_v1_results.json` (needs scikit-learn).
