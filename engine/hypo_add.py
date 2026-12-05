"""Add story hypotheses to the lab's backlog (used by the morning picks run, or by hand).

  python engine/hypo_add.py '{"sport":"nba","market":"spread","when":["dog","rest_adv2"],
                              "title":"Rested NBA dogs","story":"why the market might miss this"}'
  python engine/hypo_add.py --list nba spread     # names of the angles you can combine

Pass one JSON object or a list. sport: nba nfl cbb cfb nhl soccer. market: spread, total (bet over/under),
ml, teaser6 (NFL). "when" is a list of angle names, all of which must hold (the bet is on that team;
to fade a team, use the opponent version such as opp_hot_ats). A story is required, and a duplicate of an
existing hypothesis is skipped. The nightly lab scores every new hypothesis on history, the vault season and
games after today.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hypolab as hl  # noqa: E402
from common import read_json, write_json, today_ct  # noqa: E402


def angle_names(sport, market):
    sd = hl.SportData(sport, hl.load_history(sport), None)
    return sorted(sd.frame_for(market)[1]) if sd.ok else []


def validate(h, names_cache):
    errs = []
    if h.get("sport") not in hl.SPORTS:
        errs.append(f"sport must be one of {hl.SPORTS}")
        return errs
    if h.get("market") not in hl.MARKETS[h["sport"]]:
        errs.append(f"market for {h['sport']} must be one of {hl.MARKETS[h['sport']]}")
        return errs
    if h["market"] == "total" and h.get("bet") not in ("over", "under"):
        errs.append('totals need "bet": "over" or "under"')
    when = h.get("when")
    if not isinstance(when, list) or not when or len(when) > 3:
        errs.append('"when" must be a list of 1-3 angle names')
    else:
        key = (h["sport"], h["market"])
        names = names_cache.setdefault(key, angle_names(*key))
        bad = [w for w in when if w not in names]
        if bad:
            errs.append(f"unknown angles {bad}; see --list {h['sport']} {h['market']}")
    if len(str(h.get("story", "")).strip()) < 15:
        errs.append('"story" (why the market might misprice this) is required')
    if not str(h.get("title", "")).strip():
        errs.append('"title" is required')
    return errs


def add(items, source="story"):
    backlog = read_json(hl.BACKLOG, []) or []
    seen = {hl.spec_key(h) for h in backlog}
    cache, added, problems = {}, [], []
    for h in items if isinstance(items, list) else [items]:
        h = dict(h)
        h.setdefault("bet", "team")
        errs = validate(h, cache)
        if errs:
            problems.append({"title": h.get("title"), "errors": errs})
            continue
        if hl.spec_key(h) in seen:
            problems.append({"title": h.get("title"), "errors": ["duplicate of an existing hypothesis"]})
            continue
        seen.add(hl.spec_key(h))
        rec = {k: h[k] for k in ("sport", "market", "bet", "when", "title", "story")}
        rec.update(id=hl.next_id(backlog), source=h.get("source", source), since=today_ct().isoformat(), status="",
                   createdBy=h.get("createdBy", "picks-run"), stage="new")
        backlog.append(rec)
        added.append(rec["id"])
    write_json(hl.BACKLOG, backlog)
    return added, problems


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "--list":
        print(" ".join(angle_names(sys.argv[2], sys.argv[3])))
        sys.exit(0)
    raw = sys.argv[1] if len(sys.argv) > 1 else sys.stdin.read()
    added, problems = add(json.loads(raw))
    print(json.dumps({"added": added, "problems": problems}))
    sys.exit(1 if problems and not added else 0)
