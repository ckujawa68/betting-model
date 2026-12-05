# Hypothesis lab

`backlog.json` is every betting angle the lab is testing, written by `engine/hypolab.py` (nightly) and
`engine/hypo_add.py` (story ideas from the morning picks run). Each entry: id (L###), title, story, source
(seed, story, scan, model-gap), sport, market (spread, total, ml, teaser6), bet, when (angles that must all
hold), since (forward testing counts games after this date), status (set to "promoted" only by the picks run),
stage and stats.

How an angle earns its way into the model:
1. History: discovery seasons (all but the locked vault) with enough picks, significant (story p <= 0.10;
   scan false-discovery q <= 0.10 across everything it tried), and profitable in both the early and late half.
2. Vault: the most recent season (last two for football) was never searched; it must not lose (when it has 40+ picks).
3. Forward: 100+ live picks after `since` with a profit -> stage "ready". The picks run may then promote it,
   and a promoted angle can nudge a real pick's cover estimate by at most 1.5 points. 150+ forward picks at a
   loss -> retired (or demote, if it was promoted).

The scan adds at most 3 angles a night and 10 a week. Live team names come from ESPN and never mix with
history's names, so streak and season-to-date angles in forward testing use live games only.
Scoreboard: `data/site/hypotheses.json`. Today's and upcoming matching games: `data/site/hypotheses_today.json`.
