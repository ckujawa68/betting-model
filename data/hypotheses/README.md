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

## Timing and weak markets (added 2026-12-05)
The market is sharpest at the close, so the lab also asks whether an angle gets a better number EARLY.
- Every angle that does not peek at the close is scored as if bet at the opening line (`forwardOpen`, `historyOpen`)
  with its closing-line value (`clv`: points for spreads and totals, percentage points of win probability for
  moneylines; true closes only). With 100+ forward picks, CLV t-stat >= 2.5 and no loss at the opener, it becomes
  "ready" with `betAt: "open"` even if it loses at the close.
- New angles: `steam_for` / `steam_against` (line moved 1+ point or 3+ win-probability points between open and
  close; bet at the close), `tot_steam_up` / `tot_steam_down`, `pub_low` / `pub_high` / `sharp_money` (NBA bet and
  money shares, MGM history 2021-22 to Feb 2026; no live feed), `low_major` / `high_major` (college basketball games
  between two weaker / two stronger teams: previous season's market rating in history, our ratings model live),
  `weekday` / `weekend`.
- Angles whose data is missing from the discovery seasons (steam everywhere except the NHL vault season) are
  forward-only: 200+ forward picks at a profit with z >= 1.5.
- Both-teams angles (low_major, high_major, neutral, weekday) are symmetric: on spreads they need a side
  (fav, dog, home...) or they cover exactly half the time.
- The model-gap status adds `closeMove`: how far the true close moved toward our ratings models' side after
  they ran (the models' own CLV).
