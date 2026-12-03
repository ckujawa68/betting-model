# Betting model

A daily sports-betting model that picks 5 bets a day, grades itself, and learns from results.
Learning project: estimates, not guarantees.

## How it is organized

```
shared/          The decision layer used by every sport
  betmodel.json    Full model: rules, lessons, historical priors, changelog
  rules.json       Current rules (r1-r17)
  lessons.json     Patterns being watched, with evidence
  priors.json      Historical cover rates by situation (backtest vs closing lines)
  changelog.json   Every rule change and why
sports/          One prediction model per sport
  cbb/             College basketball ratings model (live, second opinion)
  nba/ nhl/        NBA and NHL ratings models (live practice tracks; shared code in sports/pro/)
  soccer/          Planned
  props/           Player props tracker stats (learning only)
data/
  picks/           Every real and practice pick with results (JSON and CSV)
  props/           Logged player props by game
  history/         One file per sport (cbb, nba, nhl, nfl, cfb, soccer): closing lines, scores and rest days, used by the Pattern Lab.
                   Rebuild with scripts/build_all_history.py
engine/          The nightly engine (runs in GitHub Actions, see below)
  results.py       Final scores from ESPN for every league -> data/results/
  cbb_model.py     Refits the college basketball ratings model -> sports/cbb/fair_lines/
  model_picks.py   Model-only picks right after the morning odds snapshot -> data/model_picks/
                   (champion cbb-ratings-v1 and the market-blended challenger cbb-blend-v1)
  pro_models.py    Nightly NBA and NHL ratings refit and fair lines -> sports/nba/, sports/nhl/
  pro_picks.py     Model-only NBA spread and NHL moneyline picks (champion and challenger) -> data/model_picks/
  blend.py         Market blend, cover probabilities, log loss, no-vig math
  grade.py         Grades model-only picks with closing-line value -> data/model_picks/summary.json
  scoreboard.py    Scores every track (real, practice, both CBB models) by log loss and CLV against
                   the market's no-vig line -> data/site/scoreboard.json
  picks_sync.py    Imports real, practice and scout picks from the morning run: validates them, never deletes,
                   links each to its ESPN game (gameKey), odds event and the other side's price
  check_inbox.py   Checks scouting reports in inbox/ against the agreed format
  espn_lines.py    Hourly free ESPN line check (DraftKings numbers) -> odds/espn/; flags a stuck feed
  game_lines.py    Opening and closing line per game from every feed -> data/game_lines/ (graders use it)
  health.py        Data freshness report -> data/site/health.json; fails the run if a feed is stale
warehouse/       DuckDB + dbt: the raw files as tested tables (fct_games, fct_picks, fct_odds_snapshots,
                 dim_teams). See warehouse/README.md
tests/           Unit tests (odds math, grading, CLV sign, team-name matching, inbox format, blend, scoreboard)
inbox/           Daily scouting reports from other agents (format in inbox/README.md)
odds/            Line snapshots saved automatically by GitHub Actions
  collect_odds.py  Fetches lines from The Odds API
  lines/           One CSV per day: every game, book, market and price at each snapshot
docs/HISTORY.md  How the model got here
docs/models/     Model cards, one per model (rebuilt nightly by engine/model_cards.py)
reports/weekly/  Weekly report, written Monday nights by engine/weekly_report.py
warehouse-docs/  The warehouse's dbt docs site (tables, tests, lineage), rebuilt when warehouse/ changes
index.html       The website (picks, record, how the model works)
patterns.html    Pattern Lab: about 100,000 historical games across six sports; pick any bet and filter it any way
history.html     Pick History: every real, practice, model-only and scout pick, with filters, post-mortems and the market scoreboard
experiments/     Model experiments with code and written-up results
docs/ROADMAP.md  Where this is going: the plan, the team, and what is next
```

## How a day works (Central time)

1. 3:47 AM: the nightly engine saves final scores, refits the college basketball model, grades the
   model-only picks, rebuilds the warehouse and runs its dbt tests, and checks every feed. If a feed is
   stale or a test fails, the run fails and GitHub emails the owner.
2. 6:17 AM: odds snapshot (6:58 AM backup if it did not run), then the model-only picks, committed before
   tip-off: the ratings model on every game where it and the posted line differ by 3+ points, and the
   market blend (sports/cbb/blend_params.json) where its cover chance is 53.4%+. Then the scoreboard.
3. 7:22 AM: the daily picks run grades yesterday, updates the lessons and makes the 5 real picks
   (top 3 and a #1), plus practice picks and early-line practice picks, then commits every pick to
   data/picks/ through engine/picks_sync.py (no more manual uploads).
4. 5:37 PM: a second paid snapshot.
5. Every hour at :23: the free ESPN check saves any new or moved line and confirms the rest, so each
   game's closing line is its last number within an hour of tip-off (data/game_lines/). If ESPN's feed is
   frozen and a game starts within 2 hours, one paid snapshot is bought for that sport (at most 3 a day,
   never below 120 credits).

Three track records come out of this: real picks, practice picks and model-only picks (champion and
challenger). All are on the Pick History page, with a market scoreboard that rates each one by log loss
and closing-line value against the no-vig line.

Picks and grades are written to the Jarvis database and the record sheet, and the morning run commits
a copy here (data/picks/). Jarvis stays the source of truth; the repo copy is public, so the owner's
own fields (stakes, placed bets) are left out.

## Website (free, GitHub Pages)

`index.html` is a page with the latest picks, the record, a units chart, and a diagram of how the
model works, step by step. It reads the JSON files in this repo, so it updates whenever they do.

To turn it on: Settings > Pages > Source: "Deploy from a branch" > Branch: `main`, folder `/ (root)` > Save.
After a minute it is live at `https://<your-username>.github.io/betting-model/`.

Opening index.html straight from your computer won't load the data (browsers block that);
use the GitHub Pages link.

## Setup (one time)

1. Get a free API key at https://the-odds-api.com.
2. In this repo: Settings > Secrets and variables > Actions > New repository secret.
   Name `ODDS_API_KEY`, value your key.
3. Actions tab > Collect odds > Run workflow, to test it. A file should appear in odds/lines.

Each run costs 6 credits (3 sports x 2 markets), so 2 runs a day is about 360 a month.
Check the free tier's monthly limit on their site before adding sports in collect_odds.py.

## Rules for trusting a model

A sport model scores every game as practice. It gets a vote on real picks only after
200+ graded games where siding with it beat the closing line by more than 0.5 points on
average and covered 53%+. A rule changes only with enough graded picks, holding in two
separate time periods.
