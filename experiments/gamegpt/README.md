# GameGPT v0 (Dec 10, 2026): a transformer that writes college basketball games

Learning project, never used for picks. Each game becomes a "sentence": `<bos> <home team> <away team>`, then every event
(rim/mid/three make or miss, free throws, rebounds, turnovers, steals, blocks, fouls) tagged home or away, a clock token each
minute, period ends and `<eos>`. The final score is the sum of the made baskets, so simulating a game = letting the model write one.

- Data: hoopR-mbb-data play-by-play, 2024-25 and 2025-26 (12,289 games; 99% reproduce the real final score from their tokens).
- Model: decoder-only transformer, 4 layers, width 128, 4 heads, context 768, about 0.9M parameters, trained in JAX on CPU
  (1,897 steps, about 4 passes over the data; held-out loss 1.64 per event).
- Held out: 2025-26 games from 2026-02-15 on. 165 games simulated 16 times each (190 with ESPN pregame probabilities).

## v0 results (eval_espn.json)
| | GameGPT v0 | Comparison |
|---|---|---|
| Simulated total points (mean) | 153.6 | actual 152.9 |
| Total points correlation with actual | 0.22 | |
| Margin correlation with actual | 0.02 | season-average baseline 0.43 |
| Home-win Brier score (lower is better) | 0.267 | ESPN pregame 0.198, coin flip 0.250 |

It learned how a game unfolds (tempo, shot mix, scoring) but not which team is better: the two team tokens at the start
are 2 of about 350 tokens, and the loss is dominated by event grammar.

## v1 plan
1. Feed team identity to every position (add both team embeddings to each token) instead of only the first two tokens.
2. Train on all seasons hoopR has (2006 onward, about 10x the data) on a GPU (free Colab is enough).
3. Add a "season" token so team embeddings can drift year to year.
4. Re-run eval.py against closing lines once the repo's backfill has February-April 2026 (it fills every 3 hours).
Only after it beats a season-average baseline does it get a model-gap track in the lab like the other models.

Reproduce: `python3 tokenize_games.py <hoopR pbp parquet dir> tok`, `python3 gamegpt.py train tok ck 540` (repeat),
`SIM_START=0 python3 gamegpt.py sim tok ck 55 16 sims_a.json`, `python3 evaluate_espn.py`. params_v0.npz holds the weights
(flattened in jax tree order of gamegpt.init).
