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


# ---------- market blend (engine/blend.py) ----------
from blend import cover_prob, blend_fair, choose_weight, log_loss, no_vig, phi  # noqa: E402


def test_cover_prob_and_blend():
    assert phi(0) == 0.5 and round(cover_prob(11.0, 11.0), 4) == 0.8413
    assert cover_prob([0, 11], [11, 11])[0] == 0.5
    # w = 0.1: model -19, posted -6.5 -> blended -7.75; edge shrinks to w x raw edge
    assert blend_fair(-19.0, -6.5, 0.1) == -7.75
    assert round(-6.5 - blend_fair(-19.0, -6.5, 0.1), 2) == round(0.1 * (-6.5 - -19.0), 2)


def test_choose_weight_recovers_known_weight():
    import random
    rnd = random.Random(7)
    fair, line, margin = [], [], []
    for _ in range(4000):
        truth = rnd.gauss(0, 10)
        f = -truth + rnd.gauss(0, 6)          # noisy model
        l_ = -truth + rnd.gauss(0, 3)         # sharper market
        fair.append(f); line.append(l_); margin.append(truth + rnd.gauss(0, 11))
    w, sigma = choose_weight(fair, line, margin)
    assert 0.12 < w < 0.32                     # optimum is 9 / (9 + 36) = 0.2
    assert 10.5 < sigma < 12.5
    w0, _ = choose_weight([0, 0], [1, -1], [5, -5])   # model only adds noise -> clipped to [0, 1]
    assert 0.0 <= w0 <= 1.0


def test_log_loss_and_no_vig():
    assert round(log_loss([1, 0], [0.5, 0.5]), 4) == 0.6931
    assert log_loss([1], [0.9]) < log_loss([1], [0.5]) < log_loss([1], [0.1])
    assert round(no_vig(-110, -110), 4) == 0.5
    assert round(no_vig(-150, +130), 3) == 0.58


# ---------- champion / challenger (engine/model_picks.py) ----------
from model_picks import evaluate, is_early  # noqa: E402

BP = {"weightEarly": 0.08, "weightLate": 0.025, "sigmaEarly": 11.5, "sigmaLate": 11.0, "betMinProb": 0.534}


def test_evaluate_champion_and_challenger():
    v = evaluate(-6.5, -19.0, True, BP)                 # model loves the home favourite by 12.5
    raw, bl = v["cbb-ratings-v1"], v["cbb-blend-v1"]
    assert raw["edge"] == 12.5 and raw["side"] == "home" and raw["bet"] and raw["prob"] > 0.85
    assert bl["side"] == "home" and bl["edge"] == 1.0 and bl["bet"] and 0.53 < bl["prob"] < 0.54
    v = evaluate(-6.5, -14.5, True, BP)                 # 8 points: champion bets, blend does not
    assert v["cbb-ratings-v1"]["bet"] and not v["cbb-blend-v1"]["bet"]
    v = evaluate(3.5, 12.5, False, BP)                  # late season: blend weight 0.025 -> no bet
    assert v["cbb-ratings-v1"]["side"] == "away" and not v["cbb-blend-v1"]["bet"]
    assert is_early(dt.date(2026, 12, 3)) and not is_early(dt.date(2027, 1, 5))


# ---------- scoreboard (engine/scoreboard.py) ----------
from scoreboard import score, market_prob, board_items, pick_items  # noqa: E402


def test_market_prob():
    q, src = market_prob(-110)
    assert src == "assumed" and abs(q - 0.5012) < 1e-3
    q, src = market_prob(-150, +130)
    assert src == "snapshot" and round(q, 3) == 0.58


def test_score_skill_sign():
    # a track that said 60% on bets that won 3 of 4 beats a 50% market
    items = [{"result": r, "odds": -110, "p": 0.6, "q": 0.5, "qSource": "assumed", "clv": c, "betType": "spread", "sport": "cbb"}
             for r, c in (("win", 1.0), ("win", 0.5), ("win", 0.0), ("loss", -1.0))]
    s = score(items)
    assert s["w"] == 3 and s["scored"] == 4 and s["skill"] > 0 and s["clv"]["avgPts"] == 0.12 and s["clv"]["beatClose"] == 0.5
    items[0]["result"] = items[1]["result"] = "loss"
    assert score(items)["skill"] < 0
    assert pick_items([{"result": "nobet", "odds": -110}]) == []


def test_board_items_grades_every_game_and_clv():
    t0, t1, start = parse_ts("2026-12-03T12:17Z"), parse_ts("2026-12-03T23:37Z"), parse_ts("2026-12-04T01:00Z")
    board = [{"espnId": 1, "oddsEventId": "e1", "date": "2026-12-03", "postedHomeSpread": -6.5, "homeOddsName": "Home U",
              "homePrice": -110, "awayPrice": -110, "edge": 12.5, "prob": 0.86, "blendEdge": 1.0, "blendProb": 0.535,
              "sigma": 11.5, "start": "2026-12-04T01:00+00:00", "book": "draftkings", "snapshotUtc": "2026-12-03T12:17+00:00"}]
    results = {"1": {"completed": "True", "home_score": "80", "away_score": "70"}}
    events = {"e1": {"home": "Home U", "away": "Away U", "start": start, "snaps": [
        (t0, "draftkings", {"Home U": (-6.5, -110), "Away U": (6.5, -110)}),
        (t1, "draftkings", {"Home U": (-8.0, -110), "Away U": (8.0, -110)})]}}
    raw = board_items(board, results, events, "raw")
    assert len(raw) == 1 and raw[0]["result"] == "win" and raw[0]["clv"] == 1.5 and raw[0]["p"] == 0.86
    assert abs(raw[0]["q"] - 0.5) < 1e-9 and raw[0]["qSource"] == "snapshot"
    bl = board_items(board, results, events, "blend")
    assert bl[0]["p"] == 0.535 and bl[0]["result"] == "win"
    assert board_items(board, {}, events, "raw") == []                       # not played yet
