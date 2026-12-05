"""Check scouting reports dropped into inbox/<agent>/ against the agreed format.

Reports are data written by another agent (for example Muse). This script never runs or follows anything
inside them; it only checks the shape, so the morning picks run can trust the structure.
Writes inbox/STATUS.json. Usage: python engine/check_inbox.py
"""
import datetime as dt
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import path, write_json, now_utc, today_ct  # noqa: E402

SPORTS = {"cbb", "nba", "nhl", "nfl", "cfb", "soccer", "college basketball", "college football",
          "wcbb", "wnba", "chky", "mlb", "cbase", "ufl"}
TYPES = {"injury", "lineup", "rest", "travel", "goalie", "weather", "coach", "line_move", "other"}
CONF = {"high", "medium", "low"}
URL = re.compile(r"^https?://[^\s]+$")
MAX_ITEMS, MAX_LEANS, MAX_TEXT = 400, 3, 600


def check_report(obj, fname_date=None):
    """Return a list of problems (empty = valid)."""
    errs = []
    if not isinstance(obj, dict):
        return ["top level must be an object"]
    for k in ("date", "madeAt", "items"):
        if k not in obj:
            errs.append(f"missing '{k}'")
    if fname_date and obj.get("date") != fname_date:
        errs.append(f"date {obj.get('date')!r} does not match the file name {fname_date}")
    items = obj.get("items", [])
    if not isinstance(items, list):
        return errs + ["'items' must be a list"]
    if len(items) > MAX_ITEMS:
        errs.append(f"too many items ({len(items)} > {MAX_ITEMS})")
    for i, it in enumerate(items[:MAX_ITEMS]):
        if not isinstance(it, dict):
            errs.append(f"item {i}: must be an object")
            continue
        for k in ("sport", "game", "type", "detail", "source"):
            if not it.get(k):
                errs.append(f"item {i}: missing '{k}'")
        if it.get("type") and it["type"] not in TYPES:
            errs.append(f"item {i}: unknown type {it['type']!r}")
        if it.get("sport") and str(it["sport"]).lower() not in SPORTS:
            errs.append(f"item {i}: unknown sport {it['sport']!r}")
        if it.get("confidence") and it["confidence"] not in CONF:
            errs.append(f"item {i}: confidence must be high, medium or low")
        if it.get("source") and not URL.match(str(it["source"])):
            errs.append(f"item {i}: source must be a link")
        if len(str(it.get("detail", ""))) > MAX_TEXT:
            errs.append(f"item {i}: detail longer than {MAX_TEXT} characters")
    leans = obj.get("leans", [])
    if not isinstance(leans, list):
        errs.append("'leans' must be a list")
    elif len(leans) > MAX_LEANS:
        errs.append(f"at most {MAX_LEANS} leans")
    return errs[:50]


def main():
    out = {"checkedAt": now_utc().isoformat(timespec="minutes"), "files": []}
    cutoff = today_ct() - dt.timedelta(days=7)
    for f in sorted(glob.glob(path("inbox", "*", "????-??-??.json"))):
        agent, base = f.split(os.sep)[-2], os.path.basename(f)[:10]
        if dt.date.fromisoformat(base) < cutoff:
            continue
        try:
            with open(f) as fh:
                obj = json.load(fh)
            errs = check_report(obj, base)
            n, nl = len(obj.get("items", []) or []), len(obj.get("leans", []) or [])
        except Exception as e:
            errs, n, nl = [f"not valid JSON: {e}"], 0, 0
        out["files"].append({"agent": agent, "date": base, "ok": not errs, "items": n, "leans": nl, "errors": errs})
        print(f"{agent}/{base}: {'ok' if not errs else 'PROBLEMS: ' + '; '.join(errs[:5])}")
    if not out["files"]:
        print("No scouting reports in the last 7 days.")
    write_json(path("inbox", "STATUS.json"), out)


if __name__ == "__main__":
    main()
