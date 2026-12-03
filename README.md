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
  nba/ nhl/ soccer/  Planned models (see each README)
  props/           Player props tracker stats (learning only)
data/
  picks/           Every real and practice pick with results (JSON and CSV)
  props/           Logged player props by game
  history/         One file per sport (cbb, nba, nhl, nfl, cfb, soccer): closing lines, scores and rest days, used by the Pattern Lab.
                   Rebuild with scripts/build_all_history.py
odds/            Line snapshots saved automatically by GitHub Actions
  collect_odds.py  Fetches lines from The Odds API
  lines/           One CSV per day: every game, book, market and price at each snapshot
docs/HISTORY.md  How the model got here
index.html       The website (picks, record, how the model works)
patterns.html    Pattern Lab: about 100,000 historical games across six sports; pick any bet and filter it any way
history.html     Pick History: every real and practice pick, right or wrong, with filters and post-mortems
experiments/     Model experiments with code and written-up results
docs/ROADMAP.md  Where this is going: the plan, the team, and what is next
```

## How a day works

1. 6:17 AM CT: GitHub Actions saves a snapshot of current lines (odds/lines), with a 6:58 AM backup
   that only runs if the first one did not.
2. 7:22 AM CT: the daily picks run grades yesterday, updates the lessons, and makes 5 picks
   (top 3 and a #1), plus about 60 practice picks across all sports.
3. 5:37 PM CT: a second snapshot captures lines near tip-off, used as closing lines.

Picks and grades are written to the Jarvis database and the record sheet. This repo holds
the code, the model and a copy of the data.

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
