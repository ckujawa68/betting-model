"""Shared helpers for the nightly engine: paths, times, odds math, grading, team-name matching,
and reading the odds snapshots. Standard library only, so every workflow can import it."""
import csv
import datetime as dt
import glob
import json
import os
import re
from difflib import SequenceMatcher
from zoneinfo import ZoneInfo

CT = ZoneInfo("America/Chicago")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def path(*parts):
    return os.path.join(ROOT, *parts)


def now_utc():
    return dt.datetime.now(dt.timezone.utc)


def parse_ts(s):
    """ISO time from the Odds API, ESPN or hoopR ('2026-12-03T00:00Z', '...+00:00')."""
    t = dt.datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def ct_date(t):
    if isinstance(t, str):
        t = parse_ts(t)
    return t.astimezone(CT).date()


def today_ct():
    return now_utc().astimezone(CT).date()


def read_json(p, default=None):
    try:
        with open(p) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write_json(p, obj):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1, sort_keys=False)
        f.write("\n")
    os.replace(tmp, p)


# ---------- odds math ----------
def implied(odds):
    """Break-even probability of American odds (-110 -> 0.524)."""
    o = float(odds)
    return -o / (-o + 100) if o < 0 else 100 / (o + 100)


def payout(odds):
    """Profit per 1 unit risked."""
    o = float(odds)
    return 100 / -o if o < 0 else o / 100


def grade_spread(side_margin, side_line):
    """side_margin = our team's score minus the opponent's; side_line = our team's spread (+4.5, -2.5)."""
    v = side_margin + side_line
    return "win" if v > 0 else "loss" if v < 0 else "push"


def units(result, odds):
    return round(payout(odds), 3) if result == "win" else -1.0 if result == "loss" else 0.0


def spread_clv(pick_line, close_line):
    """Points gained against the close, from our side: +4.5 that closes +3.5 is +1; -2.5 that closes -3.5 is +1."""
    return round(pick_line - close_line, 1)


# ---------- team names ----------
_ABBR = [
    (r"\bst\b", "state"), (r"\bcsu\b", "cal state"), (r"\bcal baptist\b", "california baptist"),
    (r"\bn\b", "northern"), (r"\bs\b", "southern"), (r"\be\b", "eastern"), (r"\bw\b", "western"),
    (r"\bintl\b", "international"), (r"\bmiss\b", "mississippi"), (r"\bfla\b", "florida"),
    (r"\buconn\b", "connecticut"), (r"\bumass\b", "massachusetts"), (r"\bga\b", "georgia"),
    (r"\bmt\b", "mount"), (r"\bmtn\b", "mountain"), (r"\bso\b", "southern"), (r"\bcent\b", "central"),
]


def norm(name):
    s = (name or "").lower().replace("&", " and ")
    s = re.sub(r"[.'’()\-/]", " ", s)
    for pat, rep in _ABBR:
        s = re.sub(pat, rep, s)
    return re.sub(r"\s+", " ", s).strip()


def name_sim(a, b):
    a, b = norm(a), norm(b)
    if a == b:
        return 1.0
    r = SequenceMatcher(None, a, b).ratio()
    ta, tb = set(a.split()), set(b.split())
    j = len(ta & tb) / max(1, len(ta | tb))
    return max(r, 0.5 * r + 0.5 * j)


def match_game(home, away, start, candidates, max_hours=6.0, min_score=0.72):
    """Find the schedule game for an odds event. candidates: dicts with home, away, start (datetime).
    Returns (candidate, swapped) or (None, False). Both teams must match, and the start times must be close."""
    best, best_s, best_swap = None, 0.0, False
    for c in candidates:
        if abs((c["start"] - start).total_seconds()) > max_hours * 3600:
            continue
        s1 = (name_sim(home, c["home"]) + name_sim(away, c["away"])) / 2
        s2 = (name_sim(home, c["away"]) + name_sim(away, c["home"])) / 2
        s, sw = (s1, False) if s1 >= s2 else (s2, True)
        if s > best_s:
            best, best_s, best_swap = c, s, sw
    return (best, best_swap) if best_s >= min_score else (None, False)


# ---------- odds snapshots ----------
def load_snapshot_rows(sport_key, days=None):
    """All rows for one Odds API sport key from odds/lines/*.csv (optionally only the given UTC dates)."""
    rows = []
    files = sorted(glob.glob(path("odds", "lines", "*.csv")))
    if days is not None:
        want = {str(d) for d in days}
        files = [f for f in files if os.path.basename(f)[:10] in want]
    for f in files:
        with open(f, newline="") as fh:
            for r in csv.DictReader(fh):
                if r.get("sport") == sport_key:
                    rows.append(r)
    return rows


def snapshot_events(rows, market="spreads", books=("draftkings", "fanduel")):
    """Group rows into {event_id: {'home','away','start', 'snaps': [(snap_time, book, {outcome: (point, price)})]}}."""
    ev = {}
    for r in rows:
        if r["market"] != market or r["book"] not in books:
            continue
        e = ev.setdefault(r["event_id"], {"home": r["home"], "away": r["away"], "start": parse_ts(r["commence_utc"]), "snaps": {}})
        key = (r["snapshot_utc"], r["book"])
        pt = float(r["point"]) if r.get("point") not in (None, "", "None") else None
        e["snaps"].setdefault(key, {})[r["outcome"]] = (pt, int(float(r["price"])))
    for e in ev.values():
        e["snaps"] = sorted(((parse_ts(k[0]), k[1], v) for k, v in e["snaps"].items()), key=lambda x: x[0])
    return ev


def pick_book_line(snaps, books=("draftkings", "fanduel"), before=None, latest=True):
    """Choose one snapshot: latest (or earliest) before a time, preferring books in order."""
    usable = [s for s in snaps if before is None or s[0] < before]
    if not usable:
        return None
    for b in books:
        sb = [s for s in usable if s[1] == b]
        if sb:
            return sb[-1] if latest else sb[0]
    return None
