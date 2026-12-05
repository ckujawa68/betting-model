"""Sync real, practice and scout picks from the Jarvis database into the repo.

The 7:22 AM picks run exports every bets and practice doc it read (graded or not) to one JSON file and runs
    python3 -I engine/picks_sync.py --file <export.json>
The export is {"real": [...bets docs], "practice": [...practice and scout docs]} (a flat list with src set
works too). For each pick this script:
  1. validates it (id, required fields, allowed values, odds, probabilities, the CLV sign rule); if any
     pick fails, nothing is written and the problems are listed (exit 1), so the run fixes them in Jarvis
     and tries again,
  2. upserts it by id, dropping the owner's private fields (stake, placed bets) because the repo is public:
     Jarvis is the source of truth for every other field it sends; fields only the repo adds
     (gameKey, espnId, oddsEventId, oppOdds) are kept when the export lacks them; nothing is ever deleted,
  3. fills in what it can: gameKey and espnId from saved ESPN results, oddsEventId from the odds snapshots,
     and oppOdds (the other side's price at pick time) from the snapshot the line came from,
then rewrites data/picks/real_picks.json, practice_picks.json and both CSV copies.

    python3 -I engine/picks_sync.py --check     validate the files already in the repo (used by the tests)
    python3 -I engine/picks_sync.py --enrich    only fill in links for picks already in the repo
"""
import argparse
import csv
import datetime as dt
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import path, read_json, write_json, parse_ts, match_game, load_snapshot_rows  # noqa: E402
from common import CT  # noqa: E402

SPORTS = {"cbb", "nba", "nhl", "soccer", "cfb", "nfl", "wcbb", "wnba", "chky", "mlb", "cbase", "ufl"}  # extra leagues: practice picks only
BET_TYPES = {"spread", "total", "moneyline", "puckline", "handicap"}
RESULTS = {"pending", "win", "loss", "push", "nobet", "void"}
LOSS_REASONS = {"", "factor-failed", "opponent-hot-shooting", "our-cold-shooting", "late-news", "line-moved-against",
                "garbage-time", "officiating-or-fluke", "model-wrong-on-team", "variance-close"}
REPO_ONLY = ("gameKey", "espnId", "oddsEventId", "oppOdds")
# The repo is public: the owner's own fields never leave Jarvis, even if an export includes them.
PRIVATE = {"placed", "stake", "placedLine", "placedOdds", "placedBook", "placedAt", "notes", "ownerNote"}
ODDS_KEYS = {"cbb": "basketball_ncaab", "nba": "basketball_nba", "nhl": "icehockey_nhl"}
MARKET = {"spread": "spreads", "puckline": "spreads", "total": "totals", "moneyline": "h2h"}
CSV_COLS = ["id", "date", "sport", "game", "pick", "betType", "line", "odds", "estCover", "result", "final", "margin",
            "closeLine", "clv", "top3", "number1", "lossReason", "role", "band", "venue", "timing", "factors"]
ID_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-z0-9][a-z0-9._-]*$")


# ---------- validation ----------
def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def validate(p, kind):
    """Problems with one pick (empty list = fine). kind: 'real' or 'practice'."""
    errs = []
    pid = p.get("id")
    if not isinstance(pid, str) or not ID_RE.match(pid):
        errs.append(f"bad id {pid!r} (want YYYY-MM-DD-slug, lower case)")
    elif isinstance(p.get("date"), str) and not pid.startswith(p["date"]):
        errs.append(f"id {pid} does not start with its date {p['date']}")
    for k in ("date", "sport", "game", "pick", "betType", "result"):
        if p.get(k) in (None, ""):
            errs.append(f"missing {k}")
    try:
        dt.date.fromisoformat(str(p.get("date")))
    except ValueError:
        errs.append(f"date {p.get('date')!r} is not YYYY-MM-DD")
    if p.get("sport") not in SPORTS:
        errs.append(f"sport {p.get('sport')!r} not in {sorted(SPORTS)}")
    if p.get("betType") not in BET_TYPES:
        errs.append(f"betType {p.get('betType')!r} not in {sorted(BET_TYPES)}")
    if p.get("result") not in RESULTS:
        errs.append(f"result {p.get('result')!r} not in {sorted(RESULTS)}")
    if (p.get("lossReason") or "") not in LOSS_REASONS:
        errs.append(f"lossReason {p.get('lossReason')!r} not allowed")
    for k in ("odds", "oppOdds"):
        o = p.get(k)
        if k == "odds" and not _num(o):
            errs.append("odds missing or not a number")
        elif o is not None and (not _num(o) or -100 < o < 100):
            errs.append(f"{k} {o!r} is not American odds")
    ec = p.get("estCover")
    scout = p.get("src") == "scout"
    if ec is None and not scout:
        errs.append("estCover missing")
    elif ec is not None and (not _num(ec) or not 0 < ec < 1):
        errs.append(f"estCover {ec!r} not between 0 and 1")
    want_src = {"picks"} if kind == "real" else {"practice", "scout"}
    if p.get("src") not in want_src:
        errs.append(f"src {p.get('src')!r} should be one of {sorted(want_src)} for {kind} picks")
    if p.get("betType") == "spread":
        lp = p.get("linePick") if _num(p.get("linePick")) else p.get("line")
        if _num(lp) and _num(p.get("closeLine")) and _num(p.get("clv")) and abs(p["clv"] - (lp - p["closeLine"])) > 0.05:
            errs.append(f"clv {p['clv']} has the wrong sign or size: pick line {lp} - close {p['closeLine']} = "
                        f"{round(lp - p['closeLine'], 1)}")
    for k in ("line", "linePick", "closeLine", "openLine", "clv", "margin"):
        if p.get(k) is not None and not _num(p[k]):
            errs.append(f"{k} {p[k]!r} is not a number")
    return [f"{pid}: {e}" for e in errs]


def validate_day_rules(real):
    """Rules across picks: one #1 and at most three top-3 picks per day (from Dec 1, 2026)."""
    errs, by = [], {}
    for p in real:
        if p.get("date", "") >= "2026-12-01":
            by.setdefault(p["date"], []).append(p)
    for d, ps in sorted(by.items()):
        n1 = sum(bool(p.get("number1")) for p in ps)
        t3 = sum(bool(p.get("top3")) for p in ps)
        if n1 > 1:
            errs.append(f"{d}: {n1} picks flagged #1 (at most 1)")
        if t3 > 3:
            errs.append(f"{d}: {t3} picks flagged top 3 (at most 3)")
    ids = [p.get("id") for p in real]
    errs += [f"duplicate id {i}" for i in sorted({i for i in ids if ids.count(i) > 1})]
    return errs


# ---------- linking ----------
_SPLIT = re.compile(r"\s+(?:at|vs\.?|v\.?|@)\s+|\s+-\s+|(?<=[a-z.])-(?=[A-Z])", re.I)


def teams_from_game(game):
    """'Baylor vs. Alabama (Players Era, neutral)' -> ('Baylor', 'Alabama'): (first-named, second-named)."""
    g = re.sub(r"\(.*?\)", "", game or "").strip()
    parts = [x.strip() for x in _SPLIT.split(g) if x.strip()]
    return (parts[0], parts[1]) if len(parts) == 2 else (None, None)


def pick_start(p):
    s = p.get("start")
    if not s:
        return None
    m = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2})\[America/Chicago\]$", s)
    if m:
        return dt.datetime.fromisoformat(m.group(1)).replace(tzinfo=CT).astimezone(dt.timezone.utc)
    try:
        return parse_ts(re.sub(r"\[.*\]$", "", s))
    except ValueError:
        return None


def load_results():
    by_sport = {}
    for f in sorted(glob.glob(path("data", "results", "*.csv"))):
        with open(f, newline="") as fh:
            for r in csv.DictReader(fh):
                sport = "soccer" if r["league"] in ("epl", "laliga", "seriea", "bundesliga", "ligue1", "ucl", "uel") else r["league"]
                try:
                    start = parse_ts(r["start_utc"])
                except (ValueError, AttributeError):
                    continue
                by_sport.setdefault(sport, {})[(r["league"], r["espn_id"])] = {
                    "home": r["home"], "away": r["away"], "start": start, "league": r["league"], "espn_id": r["espn_id"]}
    return {k: list(v.values()) for k, v in by_sport.items()}


def link_game(p, results):
    """(gameKey, espnId) from saved ESPN results, or (None, None)."""
    a, b = teams_from_game(p.get("game"))
    start = pick_start(p)
    if not a or not start:
        return None, None
    g, _ = match_game(a, b, start, results.get(p.get("sport"), []), max_hours=4.0, min_score=0.6)
    if not g:   # short names ('Iowa', 'Hawks') score low against 'Iowa Hawkeyes', 'Atlanta Hawks': try word matches
        cands = [c for c in results.get(p.get("sport"), []) if abs((c["start"] - start).total_seconds()) <= 4 * 3600]
        road = bool(re.search(r"\s(at|@)\s", p.get("game") or ""))   # 'A at B': A is away, so keep the order
        hit = [c for c in cands if (_part_of(a, c["away"]) and _part_of(b, c["home"]))
               or (not road and _part_of(a, c["home"]) and _part_of(b, c["away"]))]
        g = hit[0] if len(hit) == 1 else None
    return (f"{g['league']}|{g['espn_id']}", str(g["espn_id"])) if g else (None, None)


def _words(name):
    return re.sub(r"[^a-z0-9 ]", " ", (name or "").lower().replace("&", " and ")).split()


# Words that make a different school when they follow a name: 'Iowa' is not 'Iowa State', 'Purdue' is not 'Purdue Fort Wayne'.
_QUALIFIERS = {"state", "st", "tech", "a", "and", "christian", "international", "southern", "northern", "eastern", "western",
               "central", "poly", "baptist", "fort", "upstate", "wilmington", "asheville", "greensboro", "charlotte", "chattanooga",
               "martin", "kansas", "city", "valley", "pacific", "atlantic", "gulf", "coast", "commonwealth", "mercy", "lowell",
               "indianapolis", "edwardsville", "rio", "monroe", "omaha", "green", "bay", "milwaukee", "dominguez", "irvine",
               "davis", "riverside", "san", "santa", "los", "little", "rock", "pine", "bluff", "stony", "brook"}


def _part_of(short, full):
    """'Iowa' leads 'Iowa Hawkeyes' (not 'Iowa State Cyclones'); 'Hawks' ends 'Atlanta Hawks'; 'Texas A&M' leads 'Texas A&M Aggies'."""
    s, f = _words(short), _words(full)
    if not s or len(s) > len(f):
        return False
    if f[-len(s):] == s:
        return True
    return f[:len(s)] == s and (len(f) == len(s) or f[len(s)] not in _QUALIFIERS)


def events_from_rows(rows):
    """{event_id: {home, away, start, snaps: [(snap_time, book, {outcome: (point, price)}, market)]}} across markets."""
    ev = {}
    for r in rows:
        if r["book"] not in ("draftkings", "fanduel"):
            continue
        e = ev.setdefault(r["event_id"], {"home": r["home"], "away": r["away"], "start": parse_ts(r["commence_utc"]), "snaps": {}})
        pt = float(r["point"]) if r.get("point") not in (None, "", "None") else None
        e["snaps"].setdefault((r["snapshot_utc"], r["book"], r["market"]), {})[r["outcome"]] = (pt, int(float(r["price"])))
    for e in ev.values():
        e["snaps"] = sorted(((parse_ts(k[0]), k[1], v, k[2]) for k, v in e["snaps"].items()), key=lambda x: x[0])
    return ev


def load_events():
    return {sport: events_from_rows(load_snapshot_rows(key)) for sport, key in ODDS_KEYS.items()}


def link_odds(p, events):
    """(oddsEventId, oppOdds) from the snapshots, or what the pick already has."""
    sport_ev = events.get(p.get("sport"), {})
    start = pick_start(p)
    a, b = teams_from_game(p.get("game"))
    eid = p.get("oddsEventId")
    if not eid and start and a:
        cands = [{"home": e["home"], "away": e["away"], "start": e["start"], "eid": k} for k, e in sport_ev.items()]
        g, _ = match_game(a, b, start, cands, max_hours=4.0, min_score=0.6)
        eid = g["eid"] if g else None
    opp = p.get("oppOdds")
    if eid and opp is None and eid in sport_ev and p.get("betType") in MARKET:
        opp = opposite_price(p, sport_ev[eid])
    return eid, opp


def opposite_price(p, e):
    """The other side's price in the snapshot the pick's line came from (same market, same book if named)."""
    market = MARKET[p["betType"]]
    when = None
    if p.get("linePickTime"):
        m = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2})\[America/Chicago\]$", p["linePickTime"])
        when = (dt.datetime.fromisoformat(m.group(1)).replace(tzinfo=CT).astimezone(dt.timezone.utc) if m
                else parse_ts(re.sub(r"\[.*\]$", "", p["linePickTime"])))
    line = p.get("linePick") if _num(p.get("linePick")) else p.get("line")
    snaps = [s for s in e["snaps"] if s[3] == market and (when is None or s[0] <= when + dt.timedelta(minutes=10))]
    for snap_t, book, outs, _ in sorted(snaps, key=lambda s: s[0], reverse=True):
        hits = [o for o, (pt, pr) in outs.items() if pr == p["odds"] and (market == "h2h" or pt == line)]
        if len(hits) == 1 and len(outs) == 2:
            other = [o for o in outs if o != hits[0]][0]
            return outs[other][1]
    return None


# ---------- files ----------
def to_csv_row(p):
    s = p.get("situation") or {}
    row = {k: p.get(k) for k in CSV_COLS}
    row.update({"role": s.get("role"), "band": s.get("band"), "venue": s.get("venue"), "timing": s.get("timing"),
                "factors": "|".join(p.get("factors") or [])})
    return {k: "" if v is None else v for k, v in row.items()}


def write_csv(p_out, picks):
    with open(p_out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_COLS, lineterminator="\n")
        w.writeheader()
        for p in picks:
            w.writerow(to_csv_row(p))


def merge(existing, incoming):
    """Upsert by id; Jarvis wins on every field it sends; repo-only links survive; nothing is deleted."""
    by = {p["id"]: {k: v for k, v in p.items() if k not in PRIVATE} for p in existing}
    order = [p["id"] for p in existing]
    for p in incoming:
        p = {k: v for k, v in p.items() if k not in PRIVATE}
        old = by.get(p["id"])
        if old is None:
            order.append(p["id"])
            by[p["id"]] = dict(p)
        else:
            keep = {k: old[k] for k in REPO_ONLY if k in old and p.get(k) is None}
            by[p["id"]] = {**old, **p, **keep}
    return [by[i] for i in order]


def enrich(picks, results, events):
    n = {"gameKey": 0, "oddsEventId": 0, "oppOdds": 0}
    out = []
    for p in picks:
        q = dict(p)
        if not q.get("gameKey"):
            if q.get("espnId") and q.get("sport") != "soccer":
                q["gameKey"] = f"{q['sport']}|{q['espnId']}"
            else:
                gk, eid = link_game(q, results)
                if gk:
                    q["gameKey"], q["espnId"] = gk, q.get("espnId") or eid
            n["gameKey"] += bool(q.get("gameKey"))
        if q.get("sport") in ODDS_KEYS and (not q.get("oddsEventId") or q.get("oppOdds") is None):
            eid, opp = link_odds(q, events)
            if eid and not q.get("oddsEventId"):
                q["oddsEventId"] = eid
                n["oddsEventId"] += 1
            if opp is not None and q.get("oppOdds") is None:
                q["oppOdds"] = opp
                n["oppOdds"] += 1
        out.append(q)
    return out, n


def split_export(data):
    if isinstance(data, dict):
        return list(data.get("real") or []), list(data.get("practice") or [])
    real = [p for p in data if p.get("src") == "picks"]
    return real, [p for p in data if p.get("src") in ("practice", "scout")]


def check_all(real, practice):
    errs = [e for p in real for e in validate(p, "real")] + [e for p in practice for e in validate(p, "practice")]
    errs += validate_day_rules(real)
    ids = [p.get("id") for p in practice]
    errs += [f"duplicate practice id {i}" for i in sorted({i for i in ids if ids.count(i) > 1})]
    return errs


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--file", help="export from Jarvis: {'real': [...], 'practice': [...]}")
    g.add_argument("--check", action="store_true", help="validate the repo's pick files and exit")
    g.add_argument("--enrich", action="store_true", help="only fill in links for picks already in the repo")
    a = ap.parse_args()
    rp, pp = path("data", "picks", "real_picks.json"), path("data", "picks", "practice_picks.json")
    real, practice = read_json(rp, []) or [], read_json(pp, []) or []
    if a.check:
        errs = check_all(real, practice)
        print("\n".join(errs) if errs else f"ok: {len(real)} real, {len(practice)} practice picks")
        sys.exit(1 if errs else 0)
    if a.file:
        with open(a.file) as fh:
            in_real, in_prac = split_export(json.load(fh))
        errs = check_all(merge(real, in_real), merge(practice, in_prac))
        if errs:
            print(f"REJECTED: {len(errs)} problem(s); nothing written. Fix these in Jarvis and run again:")
            print("\n".join(errs))
            sys.exit(1)
        real, practice = merge(real, in_real), merge(practice, in_prac)
    results, events = load_results(), load_events()
    real, nr = enrich(real, results, events)
    practice, np_ = enrich(practice, results, events)
    write_json(rp, real)
    write_json(pp, practice)
    write_csv(path("data", "picks", "real_picks.csv"), real)
    write_csv(path("data", "picks", "practice_picks.csv"), practice)
    print(f"wrote {len(real)} real and {len(practice)} practice picks; newly linked: real {nr}, practice {np_}")


if __name__ == "__main__":
    main()
