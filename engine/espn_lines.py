"""Hourly line check from ESPN's free scoreboard (DraftKings numbers), for every league the model bets.

Why: our paid snapshots (The Odds API) run twice a day, so a 9 PM game's "closing line" was really its
5:37 PM line, and a new opener could sit unseen for half a day. ESPN's scoreboard is free, so this runs
every hour and keeps, per game, every distinct line it has seen and the last time each was confirmed.

Storage: odds/espn/<UTC date of first sighting>.csv, one row per game per distinct line:
  first_seen_utc  when this line was first seen
  last_seen_utc   the latest hourly check that confirmed it (only moved while the feed is trusted)
plus odds/espn/status.json (last run, per-league feed health, agreement with the paid snapshots).

Staleness: ESPN has frozen its odds for hours before (Dec 2, 2026). A league counts as STUCK when, during
active hours, it has 6+ games starting within 24 hours and none of their lines changed in the last 4 hours
while our paid snapshot taken in that window disagrees with ESPN on at least half of the matched games, or
when nothing at all has changed for 8 hours. While stuck, last_seen is not moved forward, so a frozen
number is never treated as a close. If a stuck league has a game within 2 hours, the workflow buys one
fresh paid snapshot for that sport (see fallback_sports), within a credit budget.

Usage: python engine/espn_lines.py [--now 2026-12-04T01:23Z] [--fixture dir]  (fixture: saved scoreboards, for tests)
"""
import argparse
import csv
import datetime as dt
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import path, read_json, write_json, now_utc, parse_ts, CT, match_game  # noqa: E402
from results import LEAGUES, EXTRA_LEAGUES, URL, fetch, _d  # noqa: E402

COLS = ["first_seen_utc", "last_seen_utc", "league", "espn_id", "start_utc", "home", "away", "provider",
        "home_spread", "home_spread_price", "away_spread_price", "total", "over_price", "under_price",
        "home_ml", "away_ml", "draw_ml"]
LINE_KEYS = COLS[7:]
ODDS_API = {"cbb": "basketball_ncaab", "nba": "basketball_nba", "nhl": "icehockey_nhl"}
DAYS_BACK, DAYS_AHEAD = 1, 6
KEEP_DAYS = 10                         # how many daily files are read to find a game's history
STUCK_MIN_GAMES, STUCK_WINDOW_H, STUCK_SILENT_H = 6, 4, 8
ACTIVE_HOURS_CT = range(9, 24)         # books move lines through the day and evening


# ---------- parsing ----------
def num(x):
    """'+2.5' -> 2.5, 'o226.5' -> 226.5, 'EVEN' -> 100, '' / 'OFF' -> None."""
    if x is None or isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).strip().lower().lstrip("ou").replace("½", ".5")
    if s in ("even", "ev"):
        return 100.0
    try:
        return float(s)
    except ValueError:
        return None


def price(x):
    v = num(x)
    return int(v) if v is not None and (v <= -100 or v >= 100) else None


def _close(obj, side):
    """ESPN's 'close' block is the current number until the game starts."""
    s = _d(_d(obj).get(side))
    return _d(s.get("close")) or _d(s.get("current"))


def parse_odds(league, data):
    """Scoreboard JSON -> one dict per game with a posted line (games without odds are skipped)."""
    out = []
    for ev in _d(data).get("events") or []:
        ev = _d(ev)
        comp = _d((ev.get("competitions") or [None])[0])
        teams = {_d(c).get("homeAway"): _d(c) for c in comp.get("competitors") or []}
        h, a = teams.get("home"), teams.get("away")
        odds = _d((comp.get("odds") or [None])[0])
        if not h or not a or not odds:
            continue
        ps, ml, tot = odds.get("pointSpread"), odds.get("moneyline"), odds.get("total")
        hs = num(_close(ps, "home").get("line"))
        if hs is None and odds.get("spread") is not None:
            hs = num(odds.get("spread"))        # top-level spread is the home team's number
        t = num(_close(tot, "over").get("line"))
        if t is None:
            t = num(odds.get("overUnder"))
        row = {
            "league": league, "espn_id": str(ev.get("id")), "start_utc": ev.get("date"),
            "home": _d(h.get("team")).get("displayName", ""), "away": _d(a.get("team")).get("displayName", ""),
            "provider": _d(odds.get("provider")).get("name", ""),
            "home_spread": hs, "home_spread_price": price(_close(ps, "home").get("odds")),
            "away_spread_price": price(_close(ps, "away").get("odds")),
            "total": t, "over_price": price(_close(tot, "over").get("odds")), "under_price": price(_close(tot, "under").get("odds")),
            "home_ml": price(_close(ml, "home").get("odds")), "away_ml": price(_close(ml, "away").get("odds")),
            "draw_ml": price(_close(ml, "draw").get("odds")),
        }
        if all(row[k] is None for k in ("home_spread", "total", "home_ml")):
            continue
        out.append(row)
    return out


# ---------- storage ----------
def _fmt(v):
    return "" if v is None else (f"{v:g}" if isinstance(v, float) else str(v))


def _key(r):
    return tuple(_fmt(r.get(k)) for k in LINE_KEYS)


def load_rows(now):
    rows = []
    cutoff = (now - dt.timedelta(days=KEEP_DAYS)).date()
    for f in sorted(glob.glob(path("odds", "espn", "*.csv"))):
        try:
            if dt.date.fromisoformat(os.path.basename(f)[:10]) < cutoff:
                continue
        except ValueError:
            continue
        with open(f, newline="") as fh:
            for r in csv.DictReader(fh):
                r["_file"] = f
                rows.append(r)
    return rows


def latest_by_game(rows):
    last = {}
    for r in rows:
        k = (r["league"], r["espn_id"])
        if k not in last or r["first_seen_utc"] >= last[k]["first_seen_utc"]:
            last[k] = r
    return last


def update(rows, seen, now, stuck):
    """Merge this run's lines into the stored rows. Returns (rows, changed_games, new_games)."""
    ts = now.isoformat(timespec="minutes")
    last = latest_by_game(rows)
    today_file = path("odds", "espn", f"{now.date()}.csv")
    changed = new = 0
    for g in seen:
        if parse_ts(g["start_utc"]) <= now:      # in-play numbers are not pregame lines
            continue
        k = (g["league"], g["espn_id"])
        prev = last.get(k)
        if prev and _key(prev) == _key(g):
            if not stuck.get(g["league"]) and parse_ts(g["start_utc"]) > now:
                prev["last_seen_utc"] = ts         # confirmed again, and the feed is trusted
            continue
        rec = {c: _fmt(g.get(c)) for c in COLS if c in g}
        rec.update({"first_seen_utc": ts, "last_seen_utc": ts, "_file": today_file})
        rows.append(rec)
        changed += 1
        new += prev is None
    return rows, changed, new


def save(rows):
    by_file = {}
    for r in rows:
        by_file.setdefault(r["_file"], []).append(r)
    for f, rs in by_file.items():
        os.makedirs(os.path.dirname(f), exist_ok=True)
        rs.sort(key=lambda r: (r["league"], r["start_utc"], r["espn_id"], r["first_seen_utc"]))
        tmp = f + ".tmp"
        with open(tmp, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=COLS, extrasaction="ignore", lineterminator="\n")
            w.writeheader()
            w.writerows(rs)
        os.replace(tmp, f)


# ---------- feed health ----------
def paid_snapshot_lines(now, hours):
    """Latest DraftKings home spread per game from our paid snapshots in the last `hours`."""
    from common import load_snapshot_rows, snapshot_events, pick_book_line
    out = {}
    days = {(now - dt.timedelta(hours=hours)).date(), now.date()}
    for lg, key in ODDS_API.items():
        ev = snapshot_events(load_snapshot_rows(key, days), "spreads", ("draftkings",))
        for e in ev.values():
            s = pick_book_line(e["snaps"], ("draftkings",))
            if s and s[0] >= now - dt.timedelta(hours=hours):
                out.setdefault(lg, []).append({"home": e["home"], "away": e["away"], "start": e["start"],
                                               "home_spread": s[2].get(e["home"], (None,))[0], "at": s[0]})
    return out


def feed_health(rows, seen, now, paid):
    """Per league: games soon, how many lines moved lately, agreement with paid snapshots, stuck flag."""
    by_game = {}
    for r in rows:
        by_game.setdefault((r["league"], r["espn_id"]), []).append(r)
    active = now.astimezone(CT).hour in ACTIVE_HOURS_CT
    out = {}
    for lg in sorted({g["league"] for g in seen}):
        soon = [g for g in seen if g["league"] == lg and now < parse_ts(g["start_utc"]) <= now + dt.timedelta(hours=24)]
        recent = 0
        latest_change = None
        for g in soon:
            hist = by_game.get((lg, g["espn_id"]), [])
            ch = max((parse_ts(h["first_seen_utc"]) for h in hist), default=None)
            if ch:
                latest_change = ch if latest_change is None or ch > latest_change else latest_change
                recent += ch >= now - dt.timedelta(hours=STUCK_WINDOW_H)
        agree = disagree = 0
        cands = [{"home": g["home"], "away": g["away"], "start": parse_ts(g["start_utc"]), "g": g} for g in soon]
        for p in paid.get(lg, []):
            m, swapped = match_game(p["home"], p["away"], p["start"], cands)
            if m and p["home_spread"] is not None and m["g"]["home_spread"] is not None:
                espn_home = m["g"]["home_spread"]
                paid_home = -p["home_spread"] if swapped else p["home_spread"]
                agree += abs(espn_home - paid_home) < 0.01
                disagree += abs(espn_home - paid_home) >= 0.01
        quiet_h = (now - latest_change).total_seconds() / 3600 if latest_change else None
        stuck = bool(lg in LEAGUES and active and len(soon) >= STUCK_MIN_GAMES and (  # extra leagues: lines sit still for hours
            (recent == 0 and disagree >= max(2, agree)) or (quiet_h is not None and quiet_h >= STUCK_SILENT_H)))
        out[lg] = {"gamesNext24h": len(soon), "changedLast4h": recent, "hoursSinceAnyChange": round(quiet_h, 1) if quiet_h else None,
                   "paidAgree": agree, "paidDisagree": disagree, "stuck": stuck}
    return out


def fallback_sports(health, seen, now, credits, used_today, budget_reserve=120, max_per_day=3):
    """Sports worth one paid snapshot now: stuck on ESPN, covered by the paid feed, a game within 2 hours."""
    if credits is not None and credits < budget_reserve:
        return []
    out = []
    for lg, h in health.items():
        if not h["stuck"] or lg not in ODDS_API or used_today + len(out) >= max_per_day:
            continue
        if any(now < parse_ts(g["start_utc"]) <= now + dt.timedelta(hours=2) for g in seen if g["league"] == lg):
            out.append(ODDS_API[lg])
    return out


# ---------- main ----------
def extra_plan(now):
    """Extra leagues this run checks, and how far ahead. Every run: today and tomorrow (so closes stay true,
    within 60 minutes of the start); every 2 hours: the full week. Leagues the nightly probe found with no
    posted lines in the next week are skipped (all are checked when the probe file is missing)."""
    cov = (read_json(path("data", "site", "league_coverage.json"), {}) or {}).get("leagues") or {}
    active = {lg: v for lg, v in EXTRA_LEAGUES.items() if not cov or (cov.get(lg) or {}).get("withOdds7d", 1) > 0}
    full = now.astimezone(CT).hour % 2 == 0 and now.minute < 30
    return active, (DAYS_AHEAD if full else 1)


def fetch_all(now, fixture=None):
    seen, errors = [], []
    t = now.astimezone(CT).date()
    extra, extra_ahead = extra_plan(now)
    for d in [t + dt.timedelta(days=i) for i in range(-DAYS_BACK, DAYS_AHEAD + 1)]:
        todo = dict(LEAGUES)
        if 0 <= (d - t).days <= extra_ahead:
            todo.update(extra)
        for lg, (a, b, x) in todo.items():
            try:
                if fixture:
                    f = os.path.join(fixture, f"{lg}_{d:%Y%m%d}.json")
                    data = read_json(f, {}) if os.path.exists(f) else {}
                else:
                    data = fetch(URL.format(a=a, b=b, d=d.strftime("%Y%m%d"), x=x))
                seen += parse_odds(lg, data)
            except Exception as e:
                errors.append(f"{d} {lg}: {e}")
    uniq = {}
    for g in seen:
        uniq[(g["league"], g["espn_id"])] = g
    return list(uniq.values()), errors


def main(now, fixture=None):
    status_p = path("odds", "espn", "status.json")
    prev = read_json(status_p, {}) or {}
    seen, errors = fetch_all(now, fixture)
    rows = load_rows(now)
    paid = paid_snapshot_lines(now, STUCK_WINDOW_H)
    health = feed_health(rows, seen, now, paid)
    stuck = {lg: h["stuck"] for lg, h in health.items()}
    rows, changed, new = update(rows, seen, now, stuck)
    save(rows)
    credits = (read_json(path("odds", "credits.json"), {}) or {}).get("remaining")
    today = str(now.astimezone(CT).date())
    used = (prev.get("fallback") or {}).get("count", 0) if (prev.get("fallback") or {}).get("date") == today else 0
    fb = fallback_sports(health, seen, now, int(credits) if credits not in (None, "") else None, used)
    status = {"ranAt": now.isoformat(timespec="minutes"), "games": len(seen), "changed": changed, "newGames": new,
              "errors": errors[:20], "errorCount": len(errors), "leagues": health,
              "fallback": {"date": today, "count": used + len(fb), "sports": fb, "creditsRemaining": credits}}
    write_json(status_p, status)
    with open(path("odds", "espn", "fallback.txt"), "w") as fh:
        fh.write(",".join(fb))
    print(f"{len(seen)} games with lines; {changed} new or moved ({new} first seen); "
          f"stuck: {[k for k, v in stuck.items() if v] or 'none'}; fallback: {fb or 'none'}; errors {len(errors)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--now")
    ap.add_argument("--fixture")
    a = ap.parse_args()
    main(parse_ts(a.now) if a.now else now_utc(), a.fixture)
