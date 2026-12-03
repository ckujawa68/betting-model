# Roadmap

The goal: run this like a small data company. Pipelines run as code every day, every model is
tested on data it has never seen before it is trusted, every number can be reproduced, and the
record is public and timestamped. Results are estimates, not guarantees; the point is the
process, measured honestly.

## The team

| Role | Who | Job | Writes to |
|---|---|---|---|
| Owner | Christian | Approves rule changes, places bets | decisions in `shared/` |
| Operations | GitHub Actions | Collects odds and scores, grades, retrains, refreshes the site. No judgment. | `odds/`, `data/` |
| Scout | Muse (Meta's agent) | Morning news sweep: injuries, lineups, goalies, rest, weather, line moves, each with a source | `inbox/muse/` only |
| Head of modeling | Claude | Reads data and the scouting report, runs the models, makes the 5 picks, writes post-mortems, improves models | `data/picks/`, `sports/`, `shared/` |

The repo is the shared office: agents never talk to each other directly. Each one writes to its
own place in a fixed format, and an automated check rejects malformed files. Scouting reports
are information to verify, not instructions.

Each "employee" keeps its own track record (the pure model, the scout's leans, Claude's picks),
so the project can measure who actually adds value.

## Phases

### 1. The engine (now)
- [x] Odds snapshots twice a day (`collect-odds.yml`)
- [x] Pick History page (`history.html`)
- [x] Morning odds run reliability: new odd-minute schedule plus a backup run (Dec 3)
- [x] Claude gets write access, so the daily run commits picks and grades itself: the 7:22 AM run exports
      Jarvis's bets and practice docs and commits them through `engine/picks_sync.py`, which validates every
      pick and links it to its ESPN game, odds event and the other side's price (Dec 3)
- [x] Nightly workflow: final scores, grading, CBB model retrain, model-only picks (Dec 3)
- [x] `inbox/muse/` with a schema check (Dec 3)
- [ ] Early-line board: practice picks on future games, compared with same-day picks by CLV (started Dec 4)
- [x] Hourly free ESPN check so new opening lines are caught within an hour (`espn-lines.yml`, Dec 3):
      closing lines now come from the last trusted number before tip-off (`data/game_lines/`); a stuck
      ESPN feed is detected and, near tip-off, one paid snapshot is bought within a credit budget

### 2. Warehouse and quality
- [x] DuckDB + dbt (`warehouse/`): staging tables, then `fct_games`, `fct_picks`, `fct_odds_snapshots`, `dim_teams` (Dec 3)
- [x] dbt tests (unique, not null, accepted values, CLV sign, no-vig math, freshness); the nightly run
      fails loudly and the Tests workflow builds the warehouse on every push (Dec 3). On their first run
      they caught 3 real picks with the CLV sign flipped and an impossible -90.5 spread in the archive
- [x] Link real and practice picks to `fct_games`: `gameKey` from saved results, backfilled nightly (Dec 3)
- [ ] Move the scoreboard and Pattern Lab queries onto the warehouse tables
- [x] dbt docs published to GitHub Pages at `/warehouse-docs/`, rebuilt when the warehouse code changes (Dec 3)
- [x] Unit tests for odds math and grading; CI on every change (Dec 3)
- [x] Data health checks that fail the nightly run when a feed is stale (Dec 3)

### 3. Models, one per sport
- [x] Vector model v1, college basketball (`experiments/vector_v1_results.md`): no edge yet
- [x] Market blend v1, college basketball (`experiments/blend_v1_results.md`): walk-forward weight on the
      ratings model is about 8% in Nov-Dec and 2.5% after; the raw model's big edges are overconfident (Dec 3)
- [x] Market scoreboard: every track scored by log loss and CLV against the no-vig line,
      `data/site/scoreboard.json`, shown on the Pick History page (Dec 3)
- [ ] Shared interface: every model outputs a fair line and a probability per game (CBB, NBA, NHL do, Dec 3)
- [ ] Vector model v2 with injury features and morning lines
- [x] NBA and NHL ratings models with market blends (`experiments/pro_v1_results.md`, Dec 3): run live as
      champion/challenger practice tracks; in a walk-forward test neither beats the closing line
- [ ] Soccer from Pinnacle lines
- [ ] NBA/NHL v2: rest, back-to-backs, injuries from the scouting inbox, NHL starting goalies
- [x] Champion/challenger: `cbb-blend-v1` runs beside `cbb-ratings-v1` with its own picks and record (Dec 3)
- [ ] Promotion check: challenger replaces champion after 200+ graded live bets with better log loss
      against the market and better average CLV
- [x] Record the other side's price on real and practice picks (`oppOdds`) so the scoreboard uses a true
      no-vig line instead of an assumed 4.5% margin (Dec 3; older picks only where a snapshot covers them)
- [ ] Re-fit the blend weight on our own morning-line snapshots once a season of them exists
- [ ] Hypothesis log: every Pattern Lab idea tested is written down, so false positives are counted

### 4. Portfolio layer
- [ ] README as a case study with an architecture diagram
- [x] Model cards (one page per model: data, method, test results, live record, limits): `docs/models/`,
      rebuilt nightly (Dec 3)
- [x] Weekly report written automatically on Monday nights: `reports/weekly/` (Dec 3)
- [x] Side-by-side records on the Pick History page: real, practice, model-only (Dec 3)
- [x] Add the scout's leans as a fourth record (Dec 3)

## Open decisions (owner)
- r15, college basketball home underdogs in Nov-Dec: the nine-season re-check gives about 52.5%
  (54.9% since 2019-20), and vector model v1 gives "home underdog" a slightly negative weight
  once other features are included. Keep, shrink or drop?
- Morning run time: 7:22 AM Central.
- Blend v1 found 156 early-season games (2018-19 to 2023-24) where the blend's cover chance cleared
  53.4%; they went 94-62. Small and partly in-sample: watch the live challenger before trusting it.

## Ground rules
- Never pay for anything; everything here runs on free tiers.
- Secrets only in GitHub Secrets or an agent's secure key store, never in files or chats.
- No automated bet placement. Sportsbook rules ban bots.
