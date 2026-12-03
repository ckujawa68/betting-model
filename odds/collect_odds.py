"""Save a snapshot of current betting lines from The Odds API.

Runs on a schedule in GitHub Actions (see .github/workflows/collect-odds.yml):
6:17 AM and 5:37 PM Central, plus a 6:58 AM backup that skips itself if the morning run worked.
Needs the repository secret ODDS_API_KEY. Uses only the Python standard library.

Each run writes:
  odds/snapshots/<YYYY-MM-DD>/<sport>_<HHMM>Z.json   raw API response
  odds/lines/<YYYY-MM-DD>.csv                        one flat row per game/book/market/outcome
Credit cost per call = number of markets x number of regions (1 region here).
"""
import csv, json, os, sys, urllib.request, urllib.parse
from datetime import datetime, timezone

# sport key -> markets. Edit to add or drop sports; each market costs 1 credit per run.
SPORTS = {
    "basketball_ncaab": "spreads,totals",
    "basketball_nba": "spreads,h2h",
    "icehockey_nhl": "h2h,totals",
    # Uncomment when credits allow (each adds 2 credits per run):
    # "soccer_epl": "h2h,totals",
    # "americanfootball_nfl": "spreads,totals",
    # "americanfootball_ncaaf": "spreads,totals",
}
BOOKMAKERS = os.environ.get("ODDS_BOOKMAKERS", "draftkings,fanduel")
# ONLY_SPORTS=basketball_nba,... limits a run to those sports (the hourly ESPN check uses it to buy one
# fresh snapshot when ESPN's feed is stuck near tip-off).
ONLY = [s for s in os.environ.get("ONLY_SPORTS", "").split(",") if s]
BASE = "https://api.the-odds-api.com/v4/sports/{sport}/odds"


def fetch(sport, markets, key):
    q = urllib.parse.urlencode({
        "apiKey": key, "regions": "us", "markets": markets,
        "oddsFormat": "american", "bookmakers": BOOKMAKERS,
    })
    req = urllib.request.Request(BASE.format(sport=sport) + "?" + q,
                                 headers={"User-Agent": "betting-model-odds-collector"})
    with urllib.request.urlopen(req, timeout=30) as r:
        remaining = r.headers.get("x-requests-remaining")
        return json.load(r), remaining


def main():
    key = os.environ.get("ODDS_API_KEY")
    if not key:
        sys.exit("ODDS_API_KEY is not set (add it under Settings > Secrets and variables > Actions).")
    now = datetime.now(timezone.utc)
    day, hhmm = now.strftime("%Y-%m-%d"), now.strftime("%H%M")
    snap_dir = os.path.join("odds", "snapshots", day)
    os.makedirs(snap_dir, exist_ok=True)
    os.makedirs(os.path.join("odds", "lines"), exist_ok=True)
    csv_path = os.path.join("odds", "lines", f"{day}.csv")
    # Backup runs set SKIP_IF_FRESH_HOURS: skip (and save credits) when the main run already worked.
    skip_h = os.environ.get("SKIP_IF_FRESH_HOURS")
    if skip_h and not ONLY and os.path.exists(csv_path):
        with open(csv_path, newline="") as f:
            stamps = [r["snapshot_utc"] for r in csv.DictReader(f) if r.get("snapshot_utc")]
        if stamps:
            latest = max(datetime.fromisoformat(t) for t in stamps)
            age_h = (now - latest).total_seconds() / 3600
            if age_h < float(skip_h):
                print(f"Fresh snapshot already saved {age_h:.1f} hours ago; skipping this backup run.")
                return
    new_file = not os.path.exists(csv_path)
    remaining = None
    with open(csv_path, "a", newline="") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["snapshot_utc", "sport", "event_id", "commence_utc", "home", "away",
                        "book", "market", "outcome", "point", "price", "book_last_update"])
        for sport, markets in SPORTS.items():
            if ONLY and sport not in ONLY:
                continue
            try:
                events, remaining = fetch(sport, markets, key)
            except Exception as e:  # keep going if one sport fails
                print(f"{sport}: failed ({e})")
                continue
            with open(os.path.join(snap_dir, f"{sport}_{hhmm}Z.json"), "w") as out:
                json.dump(events, out)
            rows = 0
            for ev in events:
                for bk in ev.get("bookmakers", []):
                    for mk in bk.get("markets", []):
                        for oc in mk.get("outcomes", []):
                            w.writerow([now.isoformat(timespec="minutes"), sport, ev.get("id"),
                                        ev.get("commence_time"), ev.get("home_team"), ev.get("away_team"),
                                        bk.get("key"), mk.get("key"), oc.get("name"), oc.get("point"),
                                        oc.get("price"), bk.get("last_update")])
                            rows += 1
            print(f"{sport}: {len(events)} events, {rows} rows")
    print(f"credits remaining: {remaining}")
    if remaining is not None:   # read by the hourly ESPN check before it spends credits on a fallback
        with open(os.path.join("odds", "credits.json"), "w") as out:
            json.dump({"remaining": int(float(remaining)), "at": now.isoformat(timespec="minutes"),
                       "sports": ONLY or list(SPORTS)}, out)
            out.write("\n")


if __name__ == "__main__":
    main()
