"""Unit tests for the engine's math, grading, name matching and inbox checks. Run: python -m pytest -q"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "engine"))
from common import implied, payout, grade_spread, units, spread_clv, name_sim, match_game, parse_ts  # noqa: E402
from grade import grade_pick, record  # noqa: E402
from check_inbox import check_report  # noqa: E402


def test_odds_math():
    assert round(implied(-110), 4) == 0.5238
    assert round(implied(+150), 4) == 0.4
    assert round(payout(-110), 4) == 0.9091
    assert payout(+250) == 2.5


def test_grade_spread():
    assert grade_spread(-3, 4.5) == "win"      # lost by 3, had +4.5
    assert grade_spread(-5, 4.5) == "loss"
    assert grade_spread(3, -3) == "push"
    assert grade_spread(10, -7.5) == "win"


def test_units():
    assert units("win", -110) == 0.909
    assert units("loss", +200) == -1.0
    assert units("push", -110) == 0.0


def test_clv_sign():
    # Dec 2 New Hampshire: took +4.5, closed +3.5 -> we beat the close by a point
    assert spread_clv(4.5, 3.5) == 1.0
    assert spread_clv(-2.5, -3.5) == 1.0
    assert spread_clv(-2.5, -1.5) == -1.0


def test_name_matching():
    assert name_sim("Sacramento St Hornets", "Sacramento State Hornets") == 1.0
    assert name_sim("N Colorado Bears", "Northern Colorado Bears") == 1.0
    assert name_sim("CSU Bakersfield Roadrunners", "Cal State Bakersfield Roadrunners") == 1.0
    t = parse_ts("2026-12-04T01:00Z")
    cands = [
        {"home": "Long Beach State Beach", "away": "UC Irvine Anteaters", "start": t},
        {"home": "Long Island University Sharks", "away": "Wagner Seahawks", "start": t},
    ]
    g, swapped = match_game("Long Beach St 49ers", "UC Irvine Anteaters", t, cands)
    assert g is cands[0] and not swapped
    g, swapped = match_game("UC Irvine Anteaters", "Long Beach St 49ers", t, cands)
    assert g is cands[0] and swapped
    assert match_game("Duke Blue Devils", "UNC Tar Heels", t, cands)[0] is None
    assert match_game("Long Beach St 49ers", "UC Irvine Anteaters", t + dt.timedelta(days=1), cands)[0] is None


def _pick(**kw):
    p = {"id": "x", "side": "away", "line": 4.5, "odds": -110, "result": "pending", "units": None}
    p.update(kw)
    return p


def test_grade_pick():
    r = {"status": "STATUS_FINAL", "completed": "True", "home": "Home U", "away": "Away U", "home_score": "70", "away_score": "67"}
    g = grade_pick(_pick(), r, 3.5)
    assert g["result"] == "win" and g["margin"] == -3 and g["clv"] == 1.0 and g["units"] == 0.909
    g = grade_pick(_pick(side="home", line=-5.5), r, -4.5)
    assert g["result"] == "loss" and g["clv"] == -1.0
    assert grade_pick(_pick(), {**r, "completed": "False"}, None)["result"] == "pending"
    assert grade_pick(_pick(), {**r, "status": "STATUS_POSTPONED"}, None)["result"] == "void"


def test_record():
    ps = [{"result": "win", "units": 0.909, "clv": 1.0}, {"result": "loss", "units": -1.0, "clv": -0.5},
          {"result": "pending", "units": None}]
    r = record(ps)
    assert (r["w"], r["l"], r["pending"]) == (1, 1, 1) and r["avgClv"] == 0.25


def test_inbox_check():
    good = {"date": "2026-12-04", "madeAt": "2026-12-04T11:50Z", "items": [
        {"sport": "nba", "game": "Bucks @ Heat", "type": "injury", "detail": "Herro out (ankle)",
         "source": "https://example.com/report", "confidence": "high"}], "leans": []}
    assert check_report(good, "2026-12-04") == []
    bad = {"date": "2026-12-05", "items": [{"sport": "nba", "type": "rumor", "source": "trust me"}]}
    errs = check_report(bad, "2026-12-04")
    assert any("madeAt" in e for e in errs) and any("unknown type" in e for e in errs)
    assert any("source must be a link" in e for e in errs) and any("does not match" in e for e in errs)


def test_results_parse_handles_nulls():
    from results import parse
    data = {"events": [
        {"id": "1", "date": "2026-12-02T20:00Z", "status": {"type": {"name": "STATUS_FULL_TIME", "state": "post", "completed": True}},
         "competitions": [{"odds": [None], "status": None, "competitors": [
             {"homeAway": "home", "score": "2", "team": {"displayName": "Arsenal"}},
             {"homeAway": "away", "score": "1", "team": {"displayName": "Brentford"}}]}]},
        {"id": "2", "competitions": None},
        None,
    ]}
    rows = parse("epl", data)
    assert len(rows) == 1 and rows[0]["completed"] and rows[0]["home_score"] == "2" and rows[0]["status"] == "STATUS_FULL_TIME"
