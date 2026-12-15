"""Backfill college basketball lines from ESPN, 2022-23 to Dec 2, 2026.

The history file (data/history/cbb.json) ends with 2023-24 and has no opening lines or moneylines, and its 2023-24
is only about half the season; our own feed starts on 2026-12-03. (Extended back to 2022-23 on 2026-12-15.) ESPN's odds feed
keeps the opening and closing spread, total and moneyline (with prices) for past games, so this job fills the gap,
gently, over several runs:

  1. dates:  ESPN's scoreboard for each day of both seasons (Division I) lists the finished games and their scores
  2. odds:   one request per game to ESPN's odds feed: the opening and closing line of its main sportsbook

Each run does a limited number of requests (BUDGET) with a pause between them, saves its progress, and stops; the
workflow (.github/workflows/backfill-cbb-odds.yml) runs it every few hours until everything is fetched, then it
does nothing. Files (data/history/backfill/):
  cbb_games.csv      one row per finished game: ESPN id, teams, scores, neutral site, opening and closing lines
  cbb_state.json     progress: days fetched, games still to price, counts
  cbb.json           the games with a closing line, in the history format (Pattern Lab and the hypothesis lab)
  cbb_coverage.json  games and games with lines by month, so gaps are visible

"Close" is the sportsbook's last line before tip-off as ESPN recorded it (usually, not always, the true close); the
book is ESPN BET (2024-26) or DraftKings, whichever ESPN lists first. Usage:
  python engine/backfill_cbb_odds.py [--budget 1500]
"""
import csv
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import path, read_json, write_json, now_utc  # noqa: E402

START, END = dt.date(2022, 11, 7), dt.date(2026, 12, 2)      # 2022-23 opening night to the day before our feed began
PROBE = 200                                                  # games priced in a season before giving up on it
SEASON_MONTHS = {11, 12, 1, 2, 3, 4}
BUDGET = 1500                                                # requests per run
PAUSE = 0.35                                                 # seconds between requests
DIR = ("data", "history", "backfill")
SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/scoreboard?dates={d}&groups=50&limit=500"
ODDS = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/mens-college-basketball/events/{e}/competitions/{e}/odds"
COLS = ["espn_id", "start_utc", "date", "season", "home", "away", "home_score", "away_score", "neutral", "season_type",
        "provider", "open_home_spread", "open_total", "open_home_ml", "open_away_ml", "close_home_spread", "close_home_spread_price",
        "close_away_spread_price", "close_total", "close_over_price", "close_under_price", "close_home_ml", "close_away_ml", "status"]
BOOK_ORDER = ("draftkings", "espn bet", "caesars", "fanduel", "betmgm")


def get_json(url, tries=2):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "betting-model-backfill (personal research)"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if i == tries - 1:
                raise
        except Exception:
            if i == tries - 1:
                raise
        time.sleep(3)


def season_dates():
    d, out = START, []
    while d <= END:
        if d.month in SEASON_MONTHS and not (d.month == 4 and d.day > 10):
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def season_of(d):
    y = d.year if d.month >= 7 else d.year - 1
    return f"{y}-{str(y + 1)[2:]}"


def games_from_scoreboard(sb):
    out = []
    for ev in (sb or {}).get("events", []):
        comp = (ev.get("competitions") or [{}])[0]
        if not ((comp.get("status") or ev.get("status") or {}).get("type") or {}).get("completed"):
            continue
        teams = {c.get("homeAway"): c for c in comp.get("competitors", [])}
        h, a = teams.get("home"), teams.get("away")
        if not h or not a:
            continue
        start = ev.get("date") or comp.get("date")
        t = dt.datetime.fromisoformat(start.replace("Z", "+00:00"))
        day = (t - dt.timedelta(hours=6)).date()
        out.append({"espn_id": str(ev.get("id")), "start_utc": start, "date": str(day), "season": season_of(day),
                    "home": (h.get("team") or {}).get("displayName"), "away": (a.get("team") or {}).get("displayName"),
                    "home_score": h.get("score"), "away_score": a.get("score"),
                    "neutral": "True" if comp.get("neutralSite") else "False",
                    "season_type": str((ev.get("season") or {}).get("type", "")), "status": "pending"})
    return out


_NUM = re.compile(r"[-+]?\d+(?:\.\d+)?")


def val(x):
    """A number from ESPN's odds objects: {"american": "-115"}, {"alternateDisplayValue": "o172.5"}, "EVEN", 1.5."""
    if x is None:
        return None
    if isinstance(x, (int, float)):
        return float(x)
    if isinstance(x, dict):
        for k in ("american", "alternateDisplayValue", "displayValue", "value"):
            v = val(x.get(k)) if k in x else None
            if v is not None:
                return v
        return None
    s = str(x).strip().upper()
    if s in ("EVEN", "EV"):
        return 100.0
    if s in ("PK", "PICK", "PICK'EM"):
        return 0.0
    m = _NUM.search(s)
    return float(m.group()) if m else None


def price(x):
    """American price: ESPN sometimes gives decimal odds in 'value'; only accept American-looking numbers."""
    if isinstance(x, dict) and "american" in x:
        return val(x["american"])
    v = val(x)
    return v if v is not None and (v >= 100 or v <= -100) else None


def parse_odds(doc):
    """The main sportsbook's opening and closing line from ESPN's odds feed (live in-game items are skipped)."""
    items = [i for i in (doc or {}).get("items", []) if "live" not in str((i.get("provider") or {}).get("name", "")).lower()]
    if not items:
        return None
    rank = lambda i: next((k for k, b in enumerate(BOOK_ORDER) if b in str((i.get("provider") or {}).get("name", "")).lower()), 99)  # noqa: E731
    it = sorted(items, key=rank)[0]
    ho, ao = it.get("homeTeamOdds") or {}, it.get("awayTeamOdds") or {}
    hc, ac, ic = ho.get("close") or {}, ao.get("close") or {}, it.get("close") or {}
    hop, aop, io = ho.get("open") or {}, ao.get("open") or {}, it.get("open") or {}
    close_spread = val(hc.get("pointSpread"))
    if close_spread is None:
        close_spread = val(it.get("spread"))                  # item-level spread = home team's line at the end
    close_total = val(ic.get("total"))
    if close_total is None:
        close_total = val(it.get("overUnder"))
    out = {"provider": (it.get("provider") or {}).get("name", ""),
           "open_home_spread": val(hop.get("pointSpread")), "open_total": val(io.get("total")),
           "open_home_ml": price(hop.get("moneyLine")), "open_away_ml": price(aop.get("moneyLine")),
           "close_home_spread": close_spread,
           "close_home_spread_price": price(hc.get("spread")) or price(ho.get("spreadOdds")),
           "close_away_spread_price": price(ac.get("spread")) or price(ao.get("spreadOdds")),
           "close_total": close_total,
           "close_over_price": price(ic.get("over")) or price(it.get("overOdds")),
           "close_under_price": price(ic.get("under")) or price(it.get("underOdds")),
           "close_home_ml": price(hc.get("moneyLine")) or price(ho.get("moneyLine")),
           "close_away_ml": price(ac.get("moneyLine")) or price(ao.get("moneyLine"))}
    return sane(out)


def sane(o):
    """Drop impossible numbers. Some 2022-23 entries (games against non-Division I schools) carry placeholder lines
    such as -110 in the spread and total fields; a spread beyond 60 points, a total outside 90-250, or only one side
    of a moneyline is not a real line."""
    def ok(v, lo, hi):
        v = num(v)
        return v if v is not None and lo <= v <= hi else None
    for k in ("open_home_spread", "close_home_spread"):
        o[k] = ok(o.get(k), -60, 60)
    for k in ("open_total", "close_total"):
        o[k] = ok(o.get(k), 90, 250)
    for a, b in (("open_home_ml", "open_away_ml"), ("close_home_ml", "close_away_ml")):
        if num(o.get(a)) is None or num(o.get(b)) is None:
            o[a] = o[b] = None
    if o.get("close_home_spread") is None:
        o["close_home_spread_price"] = o["close_away_spread_price"] = None
    if o.get("close_total") is None:
        o["close_over_price"] = o["close_under_price"] = None
    return o


def load_games():
    f = path(*DIR, "cbb_games.csv")
    if not os.path.exists(f):
        return {}
    with open(f, newline="") as fh:
        return {r["espn_id"]: r for r in csv.DictReader(fh)}


def save_games(games):
    f = path(*DIR, "cbb_games.csv")
    os.makedirs(os.path.dirname(f), exist_ok=True)
    rows = sorted(games.values(), key=lambda r: (r["start_utc"], r["espn_id"]))
    with open(f + ".tmp", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    os.replace(f + ".tmp", f)


def run(budget=BUDGET, fetch=get_json, pause=PAUSE):
    st = read_json(path(*DIR, "cbb_state.json"), {}) or {}
    done_dates = set(st.get("datesDone", []))
    games = load_games()
    used, errors = 0, 0
    for d in season_dates():                            # 1. finished games per day
        if used >= budget:
            break
        k = d.strftime("%Y%m%d")
        if k in done_dates:
            continue
        try:
            sb = fetch(SCOREBOARD.format(d=k))
        except Exception as e:
            errors += 1
            print(f"scoreboard {k}: {e}")
            used += 1
            continue
        used += 1
        for g in games_from_scoreboard(sb):
            if g["espn_id"] not in games:
                games[g["espn_id"]] = g
        done_dates.add(k)
        time.sleep(pause)
    # ESPN may not keep odds for older seasons: once PROBE games of a season are priced and none had a line, the rest
    # of that season is marked 'skipped' instead of spending thousands of requests on empty answers
    tried, found = {}, {}
    for g in games.values():
        if g.get("status") in ("ok", "nolines"):
            tried[g["season"]] = tried.get(g["season"], 0) + 1
            found[g["season"]] = found.get(g["season"], 0) + (g["status"] == "ok")
    for eid, g in sorted(games.items(), key=lambda kv: kv[1]["start_utc"]):   # 2. lines per game
        if used >= budget:
            break
        if g.get("status") != "pending":
            continue
        if tried.get(g["season"], 0) >= PROBE and found.get(g["season"], 0) == 0:
            g["status"] = "skipped"
            continue
        try:
            o = parse_odds(fetch(ODDS.format(e=eid)))
        except Exception as e:
            errors += 1
            print(f"odds {eid}: {e}")
            used += 1
            if errors > 50:
                print("too many errors; stopping this run")
                break
            continue
        used += 1
        if o and (o["close_home_spread"] is not None or o["close_total"] is not None or o["close_home_ml"] is not None):
            g.update({k: ("" if v is None else v) for k, v in o.items()})
            g["status"] = "ok" if o["close_home_spread"] is not None or o["close_total"] is not None or o["close_home_ml"] is not None else "nolines"
        else:
            g["status"] = "nolines"
        tried[g["season"]] = tried.get(g["season"], 0) + 1
        found[g["season"]] = found.get(g["season"], 0) + (g["status"] == "ok")
        time.sleep(pause)
    save_games(games)
    pending = sum(1 for g in games.values() if g.get("status") == "pending")
    all_dates = {d.strftime("%Y%m%d") for d in season_dates()}
    st = {"updated": now_utc().isoformat(timespec="minutes"), "range": [str(START), str(END)],
          "datesDone": sorted(done_dates), "datesLeft": len(all_dates - done_dates), "games": len(games),
          "withLines": sum(1 for g in games.values() if g.get("status") == "ok"),
          "noLines": sum(1 for g in games.values() if g.get("status") == "nolines"), "pending": pending,
          "skipped": sum(1 for g in games.values() if g.get("status") == "skipped"),
          "complete": not (all_dates - done_dates) and pending == 0, "lastRun": {"requests": used, "errors": errors}}
    write_json(path(*DIR, "cbb_state.json"), st)
    build(games)
    print(f"backfill: {used} requests, {errors} errors; {st['games']} games, {st['withLines']} with lines, "
          f"{st['pending']} still to price, {st['datesLeft']} days left")
    return st


def num(x):
    try:
        v = float(x)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def build(games=None):
    """History-format file (same columns as data/history/live/*.json) from the priced games, plus coverage by month."""
    games = games if games is not None else load_games()
    rows, cov = [], {}
    for g in games.values():
        m = g["date"][:7]
        c = cov.setdefault(m, {"games": 0, "withLines": 0, "withOpen": 0})
        c["games"] += 1
        hs, as_ = num(g.get("home_score")), num(g.get("away_score"))
        if g.get("status") == "ok":
            fixed = sane({k: g.get(k) for k in ("open_home_spread", "open_total", "open_home_ml", "open_away_ml", "close_home_spread",
                                                "close_home_spread_price", "close_away_spread_price", "close_total", "close_over_price",
                                                "close_under_price", "close_home_ml", "close_away_ml")})
            g.update({k: ("" if v is None else v) for k, v in fixed.items()})
            if fixed["close_home_spread"] is None and fixed["close_total"] is None and fixed["close_home_ml"] is None:
                g["status"] = "nolines"
        if g.get("status") != "ok" or hs is None or as_ is None:
            continue
        c["withLines"] += 1
        if num(g.get("open_home_spread")) is not None or num(g.get("open_total")) is not None:
            c["withOpen"] += 1
        rows.append(dict(d=dt.date.fromisoformat(g["date"]), season=g["season"], h=g["home"], a=g["away"], hs=hs, as_=as_,
                         neu=1 if g.get("neutral") == "True" else 0, po=1 if g.get("season_type") == "3" else 0,
                         spr=num(g.get("close_home_spread")), sph=num(g.get("close_home_spread_price")), spa=num(g.get("close_away_spread_price")),
                         tot=num(g.get("close_total")), op=num(g.get("close_over_price")), up=num(g.get("close_under_price")),
                         mlh=num(g.get("close_home_ml")), mla=num(g.get("close_away_ml")),
                         ospr=num(g.get("open_home_spread")), otot=num(g.get("open_total")),
                         omlh=num(g.get("open_home_ml")), omla=num(g.get("open_away_ml"))))
    write_json(path(*DIR, "cbb_coverage.json"), {"builtAt": now_utc().isoformat(timespec="minutes"),
                                                  "byMonth": dict(sorted(cov.items()))})
    if not rows:
        return None
    rows.sort(key=lambda x: (x["d"], x["h"]))
    t0 = rows[0]["d"]
    teams = sorted({x["h"] for x in rows} | {x["a"] for x in rows})
    seasons = sorted({x["season"] for x in rows})
    ti, si = {v: i for i, v in enumerate(teams)}, {v: i for i, v in enumerate(seasons)}
    last, rh, ra = {}, [], []
    for x in rows:                                        # days since each team's previous game in the file
        for team, out in ((x["h"], rh), (x["a"], ra)):
            p = last.get(team)
            out.append(min((x["d"] - p).days, 10) if p else None)
            last[team] = x["d"]
    col = lambda k: [x[k] for x in rows]  # noqa: E731
    data = {"sport": "cbb", "label": "College basketball 2022-26 (ESPN lines)", "source": "backfill",
            "about": f"Division I men's college basketball from {t0} to {rows[-1]['d']}: ESPN finals with the opening and closing "
                     "line of ESPN's main sportsbook (ESPN BET, or DraftKings), as recorded by ESPN's odds feed. 'Close' is the last "
                     "line before tip-off ESPN kept, usually the true close. Fills the gap between the Covers history (to 2023-24) "
                     "and our own feed (from 2026-12-03); for seasons in both, the lab uses whichever has more games with lines.",
            "t0": str(t0), "n": len(rows), "teams": teams, "leagues": ["College basketball"], "seasons": seasons,
            "cols": {"day": [(x["d"] - t0).days for x in rows], "se": [si[x["season"]] for x in rows], "lg": [0] * len(rows),
                     "h": [ti[x["h"]] for x in rows], "a": [ti[x["a"]] for x in rows], "hs": col("hs"), "as": col("as_"),
                     "neu": col("neu"), "po": col("po"), "spr": col("spr"), "sph": col("sph"), "spa": col("spa"), "tot": col("tot"),
                     "op": col("op"), "up": col("up"), "mlh": col("mlh"), "mla": col("mla"), "mld": [None] * len(rows),
                     "rh": rh, "ra": ra, "ospr": col("ospr"), "otot": col("otot"), "omlh": col("omlh"), "omla": col("omla"),
                     "cmin": [None] * len(rows)}}
    write_json(path(*DIR, "cbb.json"), data)
    return data


if __name__ == "__main__":
    b = int(sys.argv[sys.argv.index("--budget") + 1]) if "--budget" in sys.argv else BUDGET
    run(b)
