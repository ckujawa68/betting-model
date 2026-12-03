# How the model got here

## Stage 1: Judgment picks (Nov 24-25, versions 1-4)
Built from research with the owner: a list of factors (rebounding, rest, goalie edges,
injuries, line moves). Format: 2 picks per sport, a combined top 3 (rule r11), NFL on game
days (r12), and a daily #1 pick (r13). Picks were educated guesses with no way to separate
a real edge from a good story.

## Stage 2: Historical priors (Nov 28, versions 5-7)
- Backtest of about 45,000 games across NFL, college football, NBA, NHL, soccer and college
  basketball against closing lines. Almost every situation covers about 50%.
- r14: every pick starts from the historical rate for its situation.
- Season-split holdout: removed edges that did not hold in a second season (NFL wind
  Unders, college neutral-site underdogs). One survived both seasons: college basketball
  home underdogs in Nov-Dec, about 57% (r15).
- r17: blend history with our own graded results (K = 500, picked by a walk-forward test
  of 27 weighting options).

## Stage 3: Learning tools (Nov 28-30)
- Post-mortems with a loss reason and a check of whether each factor held.
- Lessons: patterns watched with evidence; a rule changes only after enough picks.
- Practice picks (about 60 a day) to grow the sample.
- College basketball ratings model as a second opinion (needs 200 picks to earn a vote).
- Player props tracker (learning only).

## Stage 4: Format fixes (Dec 1-2, version 8)
- Exactly 5 real picks a day across all sports, no per-sport quota.
- No passes or conditional picks; every pick is graded.
- Picks moved from the night before to 11 AM (Dec 1), then 7:30 AM (Dec 2) to beat line moves.

## Results so far (graded through Dec 2)
- Before Dec 1: 9-14-2. Dec 1-2: 8-2 (top 3: 6-0).
- Practice picks: about 45%. Most are coin flips; only estimated edges of 3-5% have been profitable.
- Biggest gap: closing lines were rarely captured. The odds snapshots in this repo fix that.

## Next
1. Odds snapshots (this repo) for real closing lines and closing-line value on every pick.
2. NHL and NBA models scoring every game as practice, ready before January, when the
   college home-underdog edge fades.
3. Soccer model; then NFL and college football next season.
