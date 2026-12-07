"""Save a snapshot of current betting lines from The Odds API.

Runs on a schedule in GitHub Actions (see .github/workflows/collect-odds.yml):
6:17 AM and 6:37 PM Eastern, plus a 6:58 AM backup that skips itself if the morning run worked. GitHub often
starts scheduled runs hours late, so the 7:22 AM picks run starts this workflow by hand when the morning
snapshot is missing, and late scheduled morning runs then skip (odds/morning_state.json). The half-hourly
lines workflow also runs it once a day for the pre-game check (ONLY_SPORTS, engine/pregame.py), and the 6:37 PM
run then skips those sports (SKIP_PREGAME_HOURS).
Needs the repository secret ODDS_API_KEY. Uses only the Python standard library.

Each run writes:
  odds/snapshots/<YYYY-MM-DD>/<sport>_<HHMM>Z.json   raw API response (DraftKings and FanDuel only)
  odds/lines/<YYYY-MM-DD>.csv                        one flat row per game/book/market/outcome (DraftKings, FanDuel)
  odds/multibook/<YYYY-MM-DD>.csv                    one row per game/book/market for all 10 books in odds/books.json
Credit cost per call = number of markets x number of regions; up to 10 books count as 1 region, so the
extra books are free. Sports with no game in the next 36 hours are skipped (the events check is free).
"""
import csv, json, os, sys, urllib.request, urllib.parse
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

# sport key -> markets. Edit to add or drop sports; each market costs 1 credit per run.
SPORTS = {
    "basketball_ncaab": "spreads,totals",
    "basketball_nba": "spreads,h2h",
    "icehockey_nhl": "h2h,totals",
}
# Morning-only extras, bought only when the sport has games in the next 36 hours (checked with the free
# events endpoint) and the month's credits allow (free plan: 500 a month).
OPTIONAL_MORNING = {
    "americanfootball_nfl": "spreads,totals",
    "soccer_epl": "h2h",
}
OPTIONAL_MIN_CREDITS = 150
# Up to 10 books cost the same as 2 (one "region"): the owner's four apps, four other Indiana apps, and Pinnacle
# and BetOnline as references (odds/books.json). odds/lines/ keeps only DraftKings and FanDuel, as before (the warehouse,
# the closing lines and the picks read it); every book goes to odds/multibook/<UTC date>.csv for the market scanner.
_BOOKS = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "books.json")))
BOOK_KEYS = list(_BOOKS["primary"]) + list(_BOOKS["other"]) + list(_BOOKS["reference"])
assert len(BOOK_KEYS) <= 10, "more than 10 books doubles the credit cost"
BOOKMAKERS = os.environ.get("ODDS_BOOKMAKERS", ",".join(BOOK_KEYS))
LINES_BOOKS = ("draftkings", "fanduel")
MULTI_COLS = ["snapshot_utc", "sport", "event_id", "commence_utc", "home", "away", "book", "market",
              "point", "price_home", "price_away", "price_draw", "book_last_update"]
# ONLY_SPORTS=basketball_nba,... limits a run to those sports (the hourly ESPN check uses it to buy one
# fresh snapshot when ESPN's feed is stuck near tip-off).
ONLY = [s for s in os.environ.get("ONLY_SPORTS", "").split(",") if s]
BASE = "https://api.the-odds-api.com/v4/sports/{sport}/odds"


def has_games_soon(sport, key, now, hours=36):
    """The events endpoint is free: skip buying odds for a sport with no game in the next `hours`."""
    q = urllib.parse.urlencode({"apiKey": key, "commenceTimeFrom": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                "commenceTimeTo": (now + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")})
    req = urllib.request.Request(f"https://api.the-odds-api.com/v4/sports/{sport}/events?{q}",
                                 headers={"User-Agent": "betting-model-odds-collector"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return len(json.load(r)) > 0
    except Exception:
        return True   # when unsure, buy the snapshot as before


def is_morning(et_now):
    """The morning snapshot's window in Eastern time (on time at 6:17 AM; the picks run may start it by hand)."""
    return 4 <= et_now.hour < 13


def morning_done(state_path, et_now):
    """When today's (Eastern) morning snapshot was taken, or '' if it has not been."""
    try:
        st = json.load(open(state_path))
    except Exception:
        return ""
    return st.get("at", "") if st.get("date") == et_now.strftime("%Y-%m-%d") else ""


def compact_rows(events, sport, snap_iso):
    """One row per event x book x market: point (home spread or the total), home/over price, away/under price,
    draw price. Half the rows of the long format, for every book."""
    out = []
    for ev in events:
        home, away = ev.get("home_team"), ev.get("away_team")
        for bk in ev.get("bookmakers", []):
            for mk in bk.get("markets", []):
                oc = {o.get("name"): o for o in mk.get("outcomes", [])}
                m = mk.get("key")
                if m == "totals":
                    a, b, pt = oc.get("Over", {}), oc.get("Under", {}), (oc.get("Over") or {}).get("point")
                else:
                    a, b, pt = oc.get(home, {}), oc.get(away, {}), (oc.get(home) or {}).get("point")
                out.append([snap_iso, sport, ev.get("id"), ev.get("commence_time"), home, away, bk.get("key"), m,
                            pt, a.get("price"), b.get("price"), (oc.get("Draw") or {}).get("price"), bk.get("last_update")])
    return out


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
    # GitHub often starts scheduled runs hours late, so the picks run starts the morning snapshot by hand when it
    # is missing. The scheduled morning runs set SKIP_IF_MORNING_DONE: once today's morning snapshot exists
    # (odds/morning_state.json, Eastern date), a late scheduled run skips instead of buying a second one.
    et_now = now.astimezone(ZoneInfo("America/New_York"))
    state_path = os.path.join("odds", "morning_state.json")
    if morning_done(state_path, et_now) and os.environ.get("SKIP_IF_MORNING_DONE") and not ONLY:
        print(f"Today's morning snapshot was already taken ({morning_done(state_path, et_now)}); "
              "skipping this late scheduled run (no credits used).")
        return
    # The evening run sets SKIP_PREGAME_HOURS: a sport the pre-game check re-priced that recently is skipped.
    skip_pg = float(os.environ["SKIP_PREGAME_HOURS"]) if os.environ.get("SKIP_PREGAME_HOURS") else None
    try:
        pg = json.load(open(os.path.join("odds", "pregame_state.json")))
        pregame_done = pg.get("pulled", {}) if pg.get("date") == datetime.now(ZoneInfo("America/Chicago")).strftime("%Y-%m-%d") else {}
    except Exception:
        pregame_done = {}
    new_file = not os.path.exists(csv_path)
    remaining = None
    try:
        known = int((json.load(open(os.path.join("odds", "credits.json"))) or {}).get("remaining"))
    except Exception:
        known = None
    todo = dict(SPORTS)
    morning = is_morning(et_now) and not ONLY  # 4 AM - 1 PM Eastern: the morning snapshot can add the optional sports
    if morning:
        for sp, mk in OPTIONAL_MORNING.items():
            if known is None or known >= OPTIONAL_MIN_CREDITS:
                todo[sp] = mk
    fetched = 0
    os.makedirs(os.path.join("odds", "multibook"), exist_ok=True)
    multi_path = os.path.join("odds", "multibook", f"{day}.csv")
    multi_new = not os.path.exists(multi_path)
    mf = open(multi_path, "a", newline="")
    mw = csv.writer(mf)
    if multi_new:
        mw.writerow(MULTI_COLS)
    with open(csv_path, "a", newline="") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["snapshot_utc", "sport", "event_id", "commence_utc", "home", "away",
                        "book", "market", "outcome", "point", "price", "book_last_update"])
        for sport, markets in todo.items():
            if ONLY and sport not in ONLY:
                continue
            if skip_pg is not None and sport in pregame_done:
                age = (now - datetime.fromisoformat(pregame_done[sport])).total_seconds() / 3600
                if age < skip_pg:
                    print(f"{sport}: re-priced by the pre-game check {age:.1f} hours ago; skipped (no credits used)")
                    continue
            if not ONLY and not has_games_soon(sport, key, now):
                print(f"{sport}: no games in the next 36 hours; skipped (no credits used)")
                continue
            try:
                events, remaining = fetch(sport, markets, key)
                fetched += 1
            except Exception as e:  # keep going if one sport fails
                print(f"{sport}: failed ({e})")
                continue
            snap_iso = now.isoformat(timespec="minutes")
            mrows = compact_rows(events, sport, snap_iso)
            mw.writerows(mrows)
            lines_only = [dict(ev, bookmakers=[b for b in ev.get("bookmakers", []) if b.get("key") in LINES_BOOKS]) for ev in events]
            with open(os.path.join(snap_dir, f"{sport}_{hhmm}Z.json"), "w") as out:
                json.dump(lines_only, out)      # raw JSON stays DraftKings + FanDuel only (repo size)
            rows = 0
            for ev in lines_only:
                for bk in ev.get("bookmakers", []):
                    for mk in bk.get("markets", []):
                        for oc in mk.get("outcomes", []):
                            w.writerow([now.isoformat(timespec="minutes"), sport, ev.get("id"),
                                        ev.get("commence_time"), ev.get("home_team"), ev.get("away_team"),
                                        bk.get("key"), mk.get("key"), oc.get("name"), oc.get("point"),
                                        oc.get("price"), bk.get("last_update")])
                            rows += 1
            print(f"{sport}: {len(events)} events, {rows} DraftKings/FanDuel rows, {len(mrows)} rows across {len({r[6] for r in mrows})} books")
    mf.close()
    if morning and fetched:
        with open(state_path, "w") as out:
            json.dump({"date": et_now.strftime("%Y-%m-%d"), "at": now.isoformat(timespec="minutes")}, out)
            out.write("\n")
    print(f"credits remaining: {remaining}")
    if remaining is not None:   # read by the hourly ESPN check before it spends credits on a fallback
        with open(os.path.join("odds", "credits.json"), "w") as out:
            json.dump({"remaining": int(float(remaining)), "at": now.isoformat(timespec="minutes"),
                       "sports": ONLY or list(SPORTS)}, out)
            out.write("\n")


if __name__ == "__main__":
    main()
