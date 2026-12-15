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


# ---------- picks sync (engine/picks_sync.py) ----------
import picks_sync as PS  # noqa: E402


def _rp(**kw):
    p = {"id": "2026-12-04-iowa-purdue", "date": "2026-12-04", "sport": "cbb", "game": "Iowa at Purdue", "pick": "Iowa +7.5",
         "betType": "spread", "line": 7.5, "odds": -110, "estCover": 0.55, "result": "pending", "src": "picks"}
    p.update(kw)
    return p


def test_validate_pick():
    assert PS.validate(_rp(), "real") == []
    errs = PS.validate(_rp(id="Bad Id", sport="golf", odds=-50, estCover=1.2, result="lost", src="practice"), "real")
    text = " ".join(errs)
    for want in ("bad id", "sport", "American odds", "estCover", "result", "src"):
        assert want in text, want
    # CLV sign rule: took +4.5, closed +3.5 -> +1; a stored -1 is rejected
    assert PS.validate(_rp(line=4.5, closeLine=3.5, clv=1.0), "real") == []
    assert any("wrong sign" in e for e in PS.validate(_rp(line=4.5, closeLine=3.5, clv=-1.0), "real"))
    # scout leans may have no estCover
    assert PS.validate(_rp(id="2026-12-04-s-iowa", src="scout", estCover=None), "practice") == []


def test_day_rules():
    day = [_rp(id=f"2026-12-04-p{i}", top3=i < 4, number1=i < 2) for i in range(5)]
    errs = PS.validate_day_rules(day)
    assert any("#1" in e for e in errs) and any("top 3" in e for e in errs)


def test_merge_keeps_repo_links_and_never_deletes():
    old = [_rp(gameKey="cbb|1", oppOdds=-110), _rp(id="2026-12-04-other")]
    new = PS.merge(old, [_rp(result="win", gameKey=None), _rp(id="2026-12-04-new")])
    by = {p["id"]: p for p in new}
    assert len(new) == 3 and by["2026-12-04-iowa-purdue"]["result"] == "win"
    assert by["2026-12-04-iowa-purdue"]["gameKey"] == "cbb|1" and by["2026-12-04-iowa-purdue"]["oppOdds"] == -110
    assert "stake" not in PS.merge([], [_rp(stake=50, placed=True)])[0]          # private fields never reach the repo


def test_team_parsing_and_matching():
    assert PS.teams_from_game("Duke at Florida (ACC/SEC Challenge)") == ("Duke", "Florida")
    assert PS.teams_from_game("Baylor vs. Alabama (Players Era, neutral)") == ("Baylor", "Alabama")
    assert PS.teams_from_game("Bears-Lions") == ("Bears", "Lions")
    assert PS._part_of("Hawks", "Atlanta Hawks") and PS._part_of("Iowa", "Iowa Hawkeyes")
    assert PS._part_of("Texas A&M", "Texas A&M Aggies") and not PS._part_of("Iowa", "Iowa State Cyclones")
    assert not PS._part_of("Purdue", "Purdue Fort Wayne Mastodons") and PS._part_of("Purdue", "Purdue Boilermakers")
    t = parse_ts("2026-12-02T00:30Z")
    res = {"nba": [{"home": "Miami Heat", "away": "Atlanta Hawks", "start": t, "league": "nba", "espn_id": "401910070"},
                   {"home": "Miami Heat Reserves", "away": "Atlanta Hawks", "start": t + dt.timedelta(days=2), "league": "nba", "espn_id": "9"}]}
    p = {"sport": "nba", "game": "Hawks at Heat", "start": "2026-12-01T18:30[America/Chicago]"}
    assert PS.link_game(p, res) == ("nba|401910070", "401910070")
    assert PS.link_game({**p, "start": "2026-12-05T18:30[America/Chicago]"}, res) == (None, None)
    assert PS.link_game({**p, "game": "Heat at Hawks"}, res) == (None, None)     # 'at' means the order matters


def test_opposite_price():
    t = parse_ts("2026-12-04T12:17Z")
    e = {"snaps": [(t, "draftkings", {"Iowa Hawkeyes": (7.5, -105), "Purdue Boilermakers": (-7.5, -115)}, "spreads"),
                   (t, "draftkings", {"Over": (150.5, -110), "Under": (150.5, -110)}, "totals")]}
    p = _rp(odds=-105, linePickTime="2026-12-04T06:20[America/Chicago]")
    assert PS.opposite_price(p, e) == -115
    assert PS.opposite_price(_rp(odds=-120), e) is None          # price not in the snapshot -> no guess


def test_repo_pick_files_are_valid():
    real = PS.read_json(PS.path("data", "picks", "real_picks.json"), [])
    prac = PS.read_json(PS.path("data", "picks", "practice_picks.json"), [])
    assert PS.check_all(real, prac) == []


# ---------- hourly ESPN line check (engine/espn_lines.py) and game lines (engine/game_lines.py) ----------
import espn_lines as EL  # noqa: E402
import game_lines as GL  # noqa: E402


def _sb(gid="401909450", start="2026-12-05T00:00Z", home_line="+2.5", hp="-115", ap="-105", ou="o226.5"):
    """A scoreboard event shaped like ESPN's (Dec 2026): strings for lines and prices, 'close' = current."""
    return {"events": [{"id": gid, "date": start, "competitions": [{
        "competitors": [{"homeAway": "home", "team": {"displayName": "Atlanta Hawks"}},
                        {"homeAway": "away", "team": {"displayName": "Philadelphia 76ers"}}],
        "odds": [{"provider": {"name": "DraftKings"}, "spread": 2.5, "overUnder": 226.5,
                  "pointSpread": {"home": {"open": {"line": "+3.5", "odds": "-106"}, "close": {"line": home_line, "odds": hp}},
                                  "away": {"open": {"line": "-3.5", "odds": "-114"}, "close": {"line": "-2.5", "odds": ap}}},
                  "total": {"over": {"close": {"line": ou, "odds": "-115"}}, "under": {"close": {"line": "u226.5", "odds": "-105"}}},
                  "moneyline": {"home": {"close": {"odds": "+105"}}, "away": {"close": {"odds": "-125"}}}}]}]}]}


def test_espn_parse():
    assert EL.num("+2.5") == 2.5 and EL.num("o226.5") == 226.5 and EL.num("u7") == 7 and EL.num("EVEN") == 100
    assert EL.num("OFF") is None and EL.price("-50") is None and EL.price("+105") == 105
    g = EL.parse_odds("nba", _sb())[0]
    assert (g["home_spread"], g["home_spread_price"], g["away_spread_price"]) == (2.5, -115, -105)
    assert (g["total"], g["over_price"], g["under_price"], g["home_ml"], g["away_ml"]) == (226.5, -115, -105, 105, -125)
    assert g["provider"] == "DraftKings" and g["home"] == "Atlanta Hawks"
    assert EL.parse_odds("nba", {"events": [{"id": "1", "competitions": [{"competitors": [], "odds": []}]}]}) == []


def test_espn_update_confirms_moves_and_freezes():
    t = parse_ts("2026-12-04T15:00Z")
    g = EL.parse_odds("nba", _sb())[0]
    rows, ch, new = EL.update([], [g], t, {})
    assert (ch, new, len(rows)) == (1, 1, 1)
    rows, ch, _ = EL.update(rows, [g], t + dt.timedelta(hours=1), {})
    assert ch == 0 and rows[0]["last_seen_utc"] == "2026-12-04T16:00+00:00"        # confirmed again
    rows, ch, _ = EL.update(rows, [g], t + dt.timedelta(hours=2), {"nba": True})
    assert rows[0]["last_seen_utc"] == "2026-12-04T16:00+00:00"                     # feed stuck: not confirmed
    moved = EL.parse_odds("nba", _sb(home_line="+1.5"))[0]
    rows, ch, new = EL.update(rows, [moved], t + dt.timedelta(hours=3), {})
    assert (ch, new, len(rows)) == (1, 0, 2) and rows[1]["home_spread"] == "1.5"
    rows, ch, _ = EL.update(rows, [moved], parse_ts("2026-12-05T00:30Z"), {})       # after tip-off: ignored
    assert ch == 0 and rows[1]["last_seen_utc"] == "2026-12-04T18:00+00:00"


def _games(n, now, line=-3.5):
    return [{"league": "nba", "espn_id": str(k), "start_utc": (now + dt.timedelta(hours=5)).isoformat(),
             "home": f"Home{k} Hawks", "away": f"Away{k} Bulls", "home_spread": line} for k in range(n)]


def test_espn_stuck_detection_and_fallback():
    now = parse_ts("2026-12-04T22:00Z")                      # 4 PM Central: active hours
    seen = _games(6, now)
    old = [{"league": "nba", "espn_id": str(k), "first_seen_utc": (now - dt.timedelta(hours=5)).isoformat(),
            "last_seen_utc": (now - dt.timedelta(hours=1)).isoformat()} for k in range(6)]
    paid = {"nba": [{"home": f"Home{k} Hawks", "away": f"Away{k} Bulls", "start": parse_ts(seen[k]["start_utc"]),
                     "home_spread": -5.5} for k in range(6)]}
    h = EL.feed_health(old, seen, now, paid)["nba"]
    assert h["stuck"] and h["paidDisagree"] == 6 and h["changedLast4h"] == 0
    agree = {"nba": [{**p, "home_spread": -3.5} for p in paid["nba"]]}
    assert not EL.feed_health(old, seen, now, agree)["nba"]["stuck"]             # quiet, but the paid feed agrees
    silent = [{**r, "first_seen_utc": (now - dt.timedelta(hours=9)).isoformat()} for r in old]
    assert EL.feed_health(silent, seen, now, agree)["nba"]["stuck"]              # nothing moved for 9 hours
    night = parse_ts("2026-12-05T09:00Z")                    # 3 AM Central: lines legitimately sit still
    assert not EL.feed_health(silent, _games(6, night), night, paid)["nba"]["stuck"]
    soon = [{**g, "start_utc": (now + dt.timedelta(minutes=90)).isoformat()} for g in seen]
    assert EL.fallback_sports({"nba": h}, soon, now, credits=300, used_today=0) == ["basketball_nba"]
    assert EL.fallback_sports({"nba": h}, seen, now, credits=300, used_today=0) == []          # no game within 2 h
    assert EL.fallback_sports({"nba": h}, soon, now, credits=100, used_today=0) == []          # keep a credit reserve
    assert EL.fallback_sports({"nba": h}, soon, now, credits=300, used_today=3) == []          # daily cap


def test_game_lines_open_and_close():
    s = parse_ts("2026-12-05T01:00Z")
    o = lambda src, first, at, hs: {"source": src, "first": parse_ts(first), "at": parse_ts(at), "home_spread": hs,  # noqa: E731
                                    "home_spread_price": -110, "away_spread_price": -110, "total": 150.5, "over_price": -110,
                                    "under_price": -110, "home_ml": None, "away_ml": None, "draw_ml": None, "rank": 0}
    g = {"game_key": "cbb|1", "league": "cbb", "espn_id": "1", "start": s, "home": "H", "away": "A", "obs": [
        o("paid:draftkings", "2026-12-04T12:17Z", "2026-12-04T12:17Z", -4.5),
        o("paid:draftkings", "2026-12-04T23:37Z", "2026-12-04T23:37Z", -5.5),
        o("espn", "2026-12-04T02:23Z", "2026-12-04T11:23Z", -3.5),
        o("espn", "2026-12-04T22:23Z", "2026-12-05T00:23Z", -6.0),
        o("espn", "2026-12-05T01:23Z", "2026-12-05T01:23Z", -9.0)]}          # after tip-off: never a close
    r = GL.build_row(g)
    assert r["open_home_spread"] == -3.5 and r["first_seen_source"] == "espn"
    assert r["close_home_spread"] == -6.0 and r["spread_close_source"] == "espn" and r["minutes_before_start"] == 37
    g["obs"][3]["at"] = parse_ts("2026-12-04T22:23Z")                    # ESPN stuck after 22:23: paid 23:37 is later
    r = GL.build_row(g)
    assert r["close_home_spread"] == -5.5 and r["spread_close_source"] == "paid:draftkings"
    lines = {"cbb|1": {k: ("" if v is None else str(v)) for k, v in r.items()}}
    assert GL.close_for(lines, "cbb|1", "home") == -5.5 and GL.close_for(lines, "cbb|1", "away") == 5.5
    assert GL.close_for(lines, "cbb|2", "home") is None


# ---------- NBA and NHL models (sports/pro, engine/pro_picks.py) ----------
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sports", "pro"))
import ratings as PR  # noqa: E402
from teams import team_id  # noqa: E402
import pro_picks as PP  # noqa: E402
from grade import ml_clv, cents  # noqa: E402


def test_pro_ratings_recover_strengths():
    import pytest
    pytest.importorskip("numpy")
    d = dt.date(2026, 11, 1)
    g = [(d, "A", "B", 10, False), (d, "B", "C", 10, False), (d, "C", "A", -20, False)] * 5
    m = PR.fit(g, dt.date(2026, 12, 1), lam=0.1, lam_hca=0.1, hca0=0)
    assert round(m["r"]["A"]) == 10 and round(m["r"]["C"]) == -10 and abs(m["hca"]) < 0.5
    assert PR.margin(m, "A", "C") > 19 and PR.margin(m, "A", "Z") is None
    assert round(PR.blend_prob(0.7, 0.5, 0.0), 6) == 0.5 and round(PR.blend_prob(0.7, 0.5, 1.0), 6) == 0.7


def test_team_ids():
    assert team_id("nba", "LA Clippers") == "LAC" and team_id("nhl", "Montréal Canadiens") == "MTL"
    assert team_id("nhl", "ARI") == "UTA" and team_id("nhl", "Arizona Coyotes") == "UTA"
    assert team_id("nba", "Team Giannis") is None


def test_nba_and_nhl_views():
    v = PP.nba_views(-6.5, -110, -110, -10.5, 12.9, 0.07)       # model 4 points stronger on the home side
    assert v["nba-ratings-v1"]["side"] == "home" and v["nba-ratings-v1"]["bet"] and v["nba-ratings-v1"]["edge"] == 4.0
    assert not v["nba-blend-v1"]["bet"]                            # 0.07 x 4 = 0.28 points: far from 53.4%
    v = PP.nhl_views(0.60, +120, -142, 0.2)                        # model likes the home underdog
    raw, bl = v["nhl-ratings-v1"], v["nhl-blend-v1"]
    assert raw["side"] == "home" and raw["bet"] and round(raw["edge"], 3) == round(0.60 - implied(120), 3)
    assert bl["pHome"] < raw["pHome"] and bl["pHome"] > v["market"]["qHome"]   # pulled toward the market


def test_moneyline_grading_and_clv():
    assert cents(-120) == -20 and cents(130) == 30 and cents(-100) == 0 and cents(100) == 0
    assert ml_clv(-120, -130) == 10 and ml_clv(150, 130) == 20 and ml_clv(170, 190) == -20 and ml_clv(110, -110) == 20
    r = {"status": "STATUS_FINAL", "completed": "True", "home": "Detroit Red Wings", "away": "Colorado Avalanche",
         "home_score": "2", "away_score": "4"}
    p = {"id": "x", "side": "away", "betType": "moneyline", "line": None, "odds": -142, "result": "pending", "units": None}
    g = grade_pick(p, r, -150)
    assert g["result"] == "win" and g["units"] == round(100 / 142, 3) and g["clv"] == 8.0
    assert grade_pick({**p, "side": "home", "odds": 120}, r, None)["result"] == "loss"


# ---------- weekly report (engine/weekly_report.py) ----------
import weekly_report as WR  # noqa: E402


def test_weekly_report_bounds_and_records():
    assert WR.week_bounds(dt.date(2026, 11, 30)) == (dt.date(2026, 11, 23), dt.date(2026, 11, 29))   # a Monday
    assert WR.week_bounds(dt.date(2026, 11, 29)) == (dt.date(2026, 11, 23), dt.date(2026, 11, 29))   # the Sunday itself
    r = WR.rec([{"result": "win", "odds": -110, "clv": 1.0, "betType": "spread"},
                {"result": "loss", "odds": 150, "clv": 10, "betType": "moneyline"}, {"result": "pending"}])
    assert (r["w"], r["l"], r["pending"], r["clv"], r["clvN"]) == (1, 1, 1, 1.0, 1)        # cents never mixed into points
    assert WR.fmt(WR.rec([])) == "no graded picks"


def test_boxscore_parse_nba_and_nhl():
    import boxscores
    nba = {"boxscore": {"players": [{"team": {"displayName": "Chicago Bulls"}, "statistics": [{
        "labels": ["MIN", "PTS", "FG", "3PT", "REB", "AST", "STL", "BLK"],
        "athletes": [{"athlete": {"id": "1", "displayName": "A One"}, "stats": ["34", "27", "10-18", "3-7", "6", "5", "1", "0"]},
                     {"athlete": {"id": "2", "displayName": "B Two"}, "didNotPlay": True, "stats": []}]}]}]}}
    rows = {r["athlete_id"]: r for r in boxscores.parse_summary("nba", "9", nba)}
    assert rows["1"]["points"] == 27 and rows["1"]["threes"] == 3 and rows["1"]["rebounds"] == 6 and not rows["1"]["dnp"]
    assert rows["2"]["dnp"]
    nhl = {"boxscore": {"players": [{"team": {"displayName": "Buffalo Sabres"}, "statistics": [
        {"labels": ["G", "A", "S", "TOI"], "athletes": [{"athlete": {"id": "7", "displayName": "C Three"}, "stats": ["1", "2", "4", "18:02"]}]},
        {"labels": ["SA", "SV", "TOI"], "athletes": [{"athlete": {"id": "8", "displayName": "D Four"}, "stats": ["30", "28", "60:00"]}]}]}]}}
    rows = {r["athlete_id"]: r for r in boxscores.parse_summary("nhl", "10", nhl)}
    assert rows["7"]["points"] == 3 and rows["7"]["shots"] == 4
    assert rows["8"]["saves"] == 28


# ---------- hypothesis lab (engine/hypolab.py) ----------
def test_hypolab_scoring_bh_and_streaks():
    import numpy as np
    import pandas as pd
    import hypolab as HL
    assert HL.streak_before([0, 0, 1, float("nan"), 1, 0], 1.0) == [0, 0, 0, 1, 1, 2]
    s = HL.score(pd.Series([1.0, 1.0, 0.0, np.nan]), pd.Series([0.5238] * 4))
    assert s["n"] == 3 and s["wins"] == 2 and s["roi"] > 0 and s["z"] > 0
    q = HL.bh([0.01, 0.04, 0.03, 0.5])
    assert abs(q[0] - 0.04) < 1e-9 and q[3] == 0.5 and q[1] == q[2]
    assert abs(HL.TEASER_P0 - 0.7385) < 1e-3


def test_hypolab_angles_use_only_earlier_games():
    import pandas as pd
    import hypolab as HL
    d = pd.date_range("2024-01-01", periods=6, freq="3D")
    g = pd.DataFrame({"date": d, "season": "2023-24", "home": ["A", "B"] * 3, "away": ["B", "A"] * 3,
                      "hs": [100, 90, 100, 90, 100, 90], "as": [90, 100, 90, 100, 90, 100], "neu": 0, "po": 0,
                      "spr": -3.0, "sph": -110, "spa": -110, "tot": 200.0, "op": -110, "up": -110,
                      "mlh": -150, "mla": 130, "mld": None, "source": "history", "espn_id": None, "start": None})
    L = HL.team_rows(g, "nba")
    a = L[L.team == "A"].sort_values("date")
    assert a.win_streak.tolist() == [0, 1, 2, 3, 4, 5]     # A won every game; the count excludes the game itself
    assert a.stc_cm.isna().iloc[0] and a.stc_cm.iloc[1] == 7.0 and a.stc_cm.iloc[2] == 10.0  # covers of 7, then 13
    st = HL.stage_for({"market": "spread", "source": "story"},
                      {k: HL.score(pd.Series([1.0] * 400), pd.Series([0.5238] * 400)) for k in ("discovery", "early", "late", "vault")}
                      | {"forward": HL.score(pd.Series(dtype=float), pd.Series(dtype=float))}, None)
    assert st == "forward-testing"


def test_hypo_add_rejects_bad_specs(tmp_path, monkeypatch):
    import hypolab as HL
    import hypo_add as HA
    monkeypatch.setattr(HL, "BACKLOG", str(tmp_path / "b.json"))
    monkeypatch.setattr(HA, "angle_names", lambda s, m: ["dog", "rested"])
    ok = {"sport": "nba", "market": "spread", "when": ["dog", "rested"], "title": "t", "story": "a long enough reason"}
    added, probs = HA.add([ok, dict(ok), dict(ok, when=["nope"]), dict(ok, story=""), dict(ok, market="total", when=["dog"])])
    assert added == ["L001"] and len(probs) == 4


def test_hypolab_open_clv_steam_and_tier_names():
    import numpy as np
    import pandas as pd
    import hypolab as HL
    # took +4.5 at the open, closed +3.5: CLV +1; took -2.5, closed -3.5: CLV +1; the close must be a true close
    F = pd.DataFrame({"margin": [-2.0, 5.0, 1.0], "oline": [4.5, -2.5, 3.0], "line": [3.5, -3.5, 2.0],
                      "true_close": [True, True, False], "oml": np.nan, "cprob": np.nan, "oprob": np.nan,
                      "pts": np.nan, "otot": np.nan, "tot": np.nan})
    won, p0, clv, _ = HL.open_columns(F, "spread", "team")
    assert won.tolist() == [1.0, 1.0, 1.0] and clv.tolist()[:2] == [1.0, 1.0] and np.isnan(clv.iloc[2])
    s = HL.clv_stats(pd.Series([1.0, 0.5, 1.5, np.nan]))
    assert s["n"] == 3 and s["mean"] == 1.0 and s["t"] > 2
    tiers = {"Iowa": 0.6, "Iowa State": 0.9}
    assert HL.tier_for_live_name("Iowa State Cyclones", tiers, {}) == 0.9
    assert HL.tier_for_live_name("Iowa Hawkeyes", tiers, {}) == 0.6
    assert np.isnan(HL.tier_for_live_name("Iowan Nobody", tiers, {}))
    st = {"forward": HL.score(pd.Series(dtype=float), pd.Series(dtype=float)),
          "forwardOpen": HL.score(pd.Series([1.0, 0.0] * 60), pd.Series([0.5] * 120)),
          "clv": HL.clv_stats(pd.Series([0.5, 1.0, 0.0, 1.5] * 30)),
          **{k: HL.score(pd.Series([0.0] * 400), pd.Series([0.5238] * 400)) for k in ("discovery", "early", "late", "vault")}}
    h = {"market": "spread", "source": "story"}
    assert HL.stage_for(h, st, None) == "ready" and h["betAt"] == "open"   # loses at the close, but beats it early


# ---------- extra leagues (engine/results.py, league_probe.py, league_models.py) ----------
def test_extra_leagues_seed_matches_and_sports_known():
    import csv as _csv
    import results
    import picks_sync
    import hypolab as HL
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "warehouse", "seeds", "league_sports.csv"), newline="") as fh:
        seed = {r["league"]: r["sport"] for r in _csv.DictReader(fh)}
    assert seed == results.SPORT_OF                      # warehouse mapping stays in step with the collector
    assert set(results.SPORT_OF.values()) <= set(HL.SPORTS) and set(HL.SPORTS) <= picks_sync.SPORTS
    assert not set(results.LEAGUES) & set(results.EXTRA_LEAGUES)


def test_league_models_pricing():
    import league_models as LM
    m = {"r": {"A": 2.0, "B": -2.0}, "hca": 1.0, "n": 30}
    bk = LM.KIND["basketball"]
    g = LM.price_game(bk, m, {"espn_id": "1", "start_utc": "2026-12-06T01:00+00:00", "home": "A", "away": "B", "home_spread": "-3"})
    assert g["fairHomeSpread"] == -5.0 and g["edge"] == 2.0          # posted -3 vs fair -5: model likes the home side by 2
    sc = LM.price_game(LM.KIND["soccer"], m, {"espn_id": "2", "start_utc": "x", "home": "A", "away": "B",
                                              "home_ml": "-150", "away_ml": "400", "draw_ml": "280"})
    assert sc["market"] == "ml3" and 0 < sc["noVigHomeProb"] < 1 and sc["homeProb"] > 0.5
    assert LM.price_game(LM.KIND["hockey"], m, {"espn_id": "3", "start_utc": "x", "home": "A", "away": "C", "home_ml": "-120", "away_ml": "100"}) is None
    assert LM.season_of(dt.date(2026, 12, 5), "wcbb") == "2026-27" and LM.season_of(dt.date(2026, 5, 1), "mlb") == "2026"


def test_league_probe_counts_lines(tmp_path, monkeypatch):
    import league_probe as LP
    import results
    monkeypatch.setattr(LP, "ALL_LEAGUES", {"mls": results.EXTRA_LEAGUES["mls"], "bad": ("soccer", "nope", "")})
    monkeypatch.setattr(LP, "SPORT_OF", {"mls": "soccer", "bad": "soccer"})
    monkeypatch.setattr(LP, "path", lambda *a: str(tmp_path.joinpath(*a)))
    monkeypatch.setattr(LP.time, "sleep", lambda s: None)
    ev = {"id": "9", "date": "2026-12-06T20:00Z", "competitions": [{"competitors": [
        {"homeAway": "home", "team": {"displayName": "H"}}, {"homeAway": "away", "team": {"displayName": "A"}}],
        "odds": [{"provider": {"name": "DraftKings"}, "spread": -0.5, "overUnder": 2.5}]}]}

    def fake(url):
        if "nope" in url:
            raise ValueError("HTTP 400")
        return {"events": [ev]}
    out = LP.run(days=2, fetcher=fake)
    assert out["mls"]["games7d"] == 1 and out["mls"]["withOdds7d"] == 1 and out["bad"]["error"]


def test_hypolab_quarter_lines():
    import numpy as np
    import pandas as pd
    import hypolab as HL
    # under 2.25: 2 goals = half win, 3 = loss, 1 = win; over 2.75: 3 goals = half win; under 2.0 with 2 goals = push
    won, w = HL.asian(np.array([0.25, -0.75, 1.25, 0.0]), np.array([2.25, 2.25, 2.25, 2.0]))
    assert won[:3].tolist() == [1.0, 0.0, 1.0] and w[:3].tolist() == [0.5, 1.0, 1.0] and np.isnan(won[3])
    won, w = HL.asian(np.array([0.25, -0.25]), np.array([2.75, 2.75]))
    assert won.tolist() == [1.0, 0.0] and w.tolist() == [0.5, 0.5]
    s = HL.score(pd.Series([1.0, 0.0]), pd.Series([0.5, 0.5]), pd.Series([0.5, 1.0]))
    assert s["roi"] == round((0.5 * 1.0 - 1.0) / 2, 4)    # half win at even money (+0.5), full loss (-1)


def test_live_history_builds_pattern_lab_files(tmp_path, monkeypatch):
    import json as _json
    import live_history as LH
    root = tmp_path
    (root / "data" / "results").mkdir(parents=True)
    (root / "data" / "game_lines").mkdir(parents=True)
    (root / "data" / "results" / "2026-12-04.csv").write_text(
        "league,espn_id,start_utc,state,status,completed,neutral,home,away,home_score,away_score,espn_spread,espn_total,season_type\n"
        "mls,1,2026-03-01T20:00+00:00,post,final,True,False,Austin FC,LA Galaxy,2,1,,,2\n"
        "nba,2,2026-12-04T01:00+00:00,post,final,True,False,Chicago Bulls,Boston Celtics,100,110,,,2\n"
        "nba,3,2026-12-06T01:00+00:00,post,final,True,False,Chicago Bulls,New York Knicks,90,80,,,2\n")
    (root / "data" / "game_lines" / "2026-12-04.csv").write_text(
        "game_key,league,espn_id,open_home_spread,open_total,open_home_ml,open_away_ml,close_home_spread,close_home_spread_price,close_away_spread_price,close_total,close_over_price,close_under_price,close_home_ml,close_away_ml,close_draw_ml,minutes_before_start\n"
        "mls|1,mls,1,,2.5,120,210,,,,2.75,-105,-115,115,230,240,30\n"
        "nba|2,nba,2,3.5,220,140,-160,4.5,-110,-110,221.5,-110,-110,150,-170,,20\n"
        "nba|3,nba,3,-1,210,-115,-105,-2,-110,-110,209,-110,-110,-125,105,,15\n")
    monkeypatch.setattr(LH, "path", lambda *a: str(root.joinpath(*a)))
    idx = LH.build()
    assert idx["nba"]["games"] == 2 and idx["soccer"]["games"] == 1
    nba = _json.loads((root / "data" / "history" / "live" / "nba.json").read_text())
    assert nba["cols"]["ospr"] == [3.5, -1] and nba["cols"]["spr"] == [4.5, -2]
    bulls = nba["teams"].index("Chicago Bulls")
    assert nba["cols"]["h"] == [bulls, bulls] and nba["cols"]["rh"] == [None, 2]   # 2 days since the Bulls' last game
    soc = _json.loads((root / "data" / "history" / "live" / "soccer.json").read_text())
    assert soc["leagues"] == ["MLS"] and soc["seasons"] == ["2026"]


# ---------- multi-book snapshots and the market scanner (odds/collect_odds.py, engine/market_edges.py) ----------
def _load_collector():
    import importlib.util
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec = importlib.util.spec_from_file_location("collect_odds", os.path.join(root, "odds", "collect_odds.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_books_list_is_one_credit_and_compact_rows():
    co = _load_collector()
    assert len(co.BOOK_KEYS) <= 10 and len(set(co.BOOK_KEYS)) == len(co.BOOK_KEYS)
    assert "pinnacle" in co.BOOK_KEYS and "draftkings" in co.BOOK_KEYS
    ev = [{"id": "e1", "commence_time": "2026-12-06T01:00:00Z", "home_team": "Chicago Bulls", "away_team": "Boston Celtics",
           "bookmakers": [{"key": "pinnacle", "last_update": "2026-12-05T12:10:00Z", "markets": [
               {"key": "spreads", "outcomes": [{"name": "Chicago Bulls", "price": -105, "point": 4.5}, {"name": "Boston Celtics", "price": -115, "point": -4.5}]},
               {"key": "totals", "outcomes": [{"name": "Over", "price": -110, "point": 221.5}, {"name": "Under", "price": -110, "point": 221.5}]}]}]}]
    rows = co.compact_rows(ev, "basketball_nba", "2026-12-05T12:17+00:00")
    assert rows[0][6:12] == ["pinnacle", "spreads", 4.5, -105, -115, None]
    assert rows[1][7:11] == ["totals", 221.5, -110, -110]


def test_morning_snapshot_state(tmp_path):
    import json as _json
    from datetime import datetime
    from zoneinfo import ZoneInfo
    co = _load_collector()
    et = ZoneInfo("America/New_York")
    st = tmp_path / "morning_state.json"
    assert co.morning_done(str(st), datetime(2026, 12, 7, 7, 25, tzinfo=et)) == ""          # no file yet
    st.write_text(_json.dumps({"date": "2026-12-07", "at": "2026-12-07T12:25+00:00"}))
    assert co.morning_done(str(st), datetime(2026, 12, 7, 14, 16, tzinfo=et)) == "2026-12-07T12:25+00:00"  # late run skips
    assert co.morning_done(str(st), datetime(2026, 12, 8, 6, 17, tzinfo=et)) == ""          # next morning buys
    assert co.is_morning(datetime(2026, 12, 7, 6, 17, tzinfo=et)) and co.is_morning(datetime(2026, 12, 7, 12, 59, tzinfo=et))
    assert not co.is_morning(datetime(2026, 12, 6, 23, 33, tzinfo=et))                     # a late evening run is not a morning one


def test_market_edges_scan_and_grade(tmp_path, monkeypatch):
    import json as _json
    import market_edges as ME
    root = tmp_path
    for d in ("odds/multibook", "odds/espn", "data/results", "data/game_lines", "data/site"):
        (root / d).mkdir(parents=True)
    (root / "odds" / "books.json").write_text(_json.dumps({"primary": {"draftkings": "DK", "betmgm": "MGM", "kalshi": "K"}, "other": {"hardrockbet": "HR"},
                                                          "reference": {"pinnacle": "P", "lowvig": "L"}, "fees": {"kalshi": {"rate": 0.07}}}))
    head = "snapshot_utc,sport,event_id,commence_utc,home,away,book,market,point,price_home,price_away,price_draw,book_last_update\n"
    s, c = "2026-12-05T12:17+00:00", "2026-12-06T01:00:00Z"
    (root / "odds" / "multibook" / "2026-12-05.csv").write_text(head +
        f"{s},basketball_nba,e1,{c},Chicago Bulls,Boston Celtics,pinnacle,h2h,,150,-170,,2026-12-05T12:10:00Z\n"
        f"{s},basketball_nba,e1,{c},Chicago Bulls,Boston Celtics,draftkings,h2h,,165,-200,,2026-12-05T12:12:00Z\n"
        f"{s},basketball_nba,e1,{c},Chicago Bulls,Boston Celtics,pinnacle,spreads,4.5,-110,-110,,2026-12-05T12:10:00Z\n"
        f"{s},basketball_nba,e1,{c},Chicago Bulls,Boston Celtics,betmgm,spreads,4.5,100,-120,,2026-12-05T12:12:00Z\n"
        f"{s},basketball_nba,e1,{c},Chicago Bulls,Boston Celtics,draftkings,spreads,5.0,-110,-110,,2026-12-05T12:12:00Z\n"
        f"{s},basketball_nba,e1,{c},Chicago Bulls,Boston Celtics,kalshi,h2h,,160,-190,,2026-12-05T12:12:00Z\n"
        f"{s},basketball_nba,e1,{c},Chicago Bulls,Boston Celtics,hardrockbet,h2h,,-150,190,,2026-12-05T12:12:00Z\n"
        f"{s},basketball_nba,e2,{c},Utah Jazz,Denver Nuggets,pinnacle,h2h,,200,-240,,2026-12-05T09:00:00Z\n"
        f"{s},basketball_nba,e2,{c},Utah Jazz,Denver Nuggets,draftkings,h2h,,260,-330,,2026-12-05T12:12:00Z\n")
    (root / "odds" / "espn" / "2026-12-05.csv").write_text("first_seen_utc,last_seen_utc,league,espn_id,start_utc,home,away\n"
        f"{s},{s},nba,401,{c},Chicago Bulls,Boston Celtics\n")
    monkeypatch.setattr(ME, "path", lambda *a: str(root.joinpath(*a)))
    top = ME.scan(now=ME.parse_ts("2026-12-05T12:20+00:00"))
    got = {(t["market"], t["side"], t["book"]): t for t in top}
    assert ("h2h", "home", "draftkings") in got and got[("h2h", "home", "draftkings")]["ev"] > 0.025   # +165 vs Pinnacle +150 (fair 38.9%): +2.95%
    assert ("spreads", "home", "betmgm") in got                                    # +100 at the same +4.5 line
    assert not any(k[2] == "draftkings" and k[0] == "spreads" for k in got)          # +5.0 at -110 vs fair +4.5: converted, still below fair
    assert not any(t["event_id"] == "e2" for t in top)                              # Pinnacle 3 hours stale: skipped
    assert got[("h2h", "home", "draftkings")]["espn_id"] == "401"
    site = _json.loads((root / "data" / "site" / "market_edges.json").read_text())
    assert all(c["role"] == "primary" for c in site["candidates"])                  # real picks: the owner's apps only
    big = site["otherBigEdges"]
    assert len(big) == 1 and big[0]["book"] == "hardrockbet" and big[0]["side"] == "away" and big[0]["ev"] > 0.08
    assert ME.eff_dec(100, {"rate": 0.07}) < 2.0 and abs(1 / ME.eff_dec(100, {"rate": 0.07}) - 0.5175) < 1e-9   # 50c + 1.75c fee
    (root / "data" / "results" / "2026-12-05.csv").write_text(
        "league,espn_id,start_utc,state,status,completed,neutral,home,away,home_score,away_score,espn_spread,espn_total,season_type\n"
        f"nba,401,{c},post,final,True,False,Chicago Bulls,Boston Celtics,108,104,,,2\n")
    (root / "data" / "game_lines" / "2026-12-05.csv").write_text(
        "game_key,league,espn_id,close_home_spread,close_total,close_home_ml,close_away_ml,close_draw_ml\nnba|401,nba,401,3.5,,140,-160,\n")
    rec = ME.grade(now=ME.parse_ts("2026-12-06T10:00+00:00"))
    assert rec["all"]["bets"] == 2 and rec["all"]["won"] == 2                       # Bulls won outright: both main-app bets win
    assert rec["otherApps"]["bets"] == 1 and rec["otherApps"]["lost"] == 1           # Hard Rock's Celtics price lost
    sp = [g for g in rec["recent"] if g["market"] == "spreads"][0]
    assert sp["clv"] == 1.0                                                         # took +4.5, closed +3.5


def test_lines_math():
    from lines_math import shift, side_shift, fair_line
    assert abs(shift("cbb", "spreads", 4.5, 5.5) - 0.034) < 1e-9              # crosses a 5-point loss
    assert abs(shift("nfl", "spreads", -3.5, -2.5) - 0.09) < 1e-9             # the key number 3
    assert shift("nfl", "spreads", -2.5, -3.5) < 0
    assert abs(side_shift("cbb", "totals", "over", 145.5, 144.5) - 0.022) < 1e-9
    assert side_shift("cbb", "totals", "under", 145.5, 144.5) < 0
    assert abs(shift("nba", "spreads", 4.5, 5.0) - 0.0165) < 1e-9             # landing on 5 is a push: half
    assert fair_line("nba", "spreads", "home", -4.5, 0.55) < -4.5             # a 55% favorite is fair at a bigger number
    assert abs(fair_line("nba", "spreads", "home", -4.5, 0.5) + 4.5) < 1e-9


def _board_fixture(root):
    import json as _json
    for d in ("odds/multibook", "odds/espn", "data/results", "data/game_lines", "data/site", "data/picks", "sports/nba"):
        (root / d).mkdir(parents=True, exist_ok=True)
    (root / "odds" / "books.json").write_text(_json.dumps({"primary": {"draftkings": "DK", "fanduel": "FD", "betmgm": "MGM", "kalshi": "K"},
                                                          "other": {"hardrockbet": "HR"}, "reference": {"pinnacle": "P"},
                                                          "fees": {"kalshi": {"rate": 0.07}}}))
    head = "snapshot_utc,sport,event_id,commence_utc,home,away,book,market,point,price_home,price_away,price_draw,book_last_update\n"
    m, pg, c = "2026-12-05T12:17+00:00", "2026-12-05T23:40+00:00", "2026-12-06T01:00:00Z"
    rows = [(m, "pinnacle", "spreads", -5.5, -110, -110), (m, "draftkings", "spreads", -4.5, -110, -110),
            (m, "fanduel", "spreads", -4.5, -112, -108), (m, "betmgm", "spreads", -5.0, -105, -115),
            (pg, "pinnacle", "spreads", -6.5, -110, -110), (pg, "draftkings", "spreads", -6.5, -110, -110),
            (pg, "betmgm", "spreads", -5.5, -108, -112), (m, "pinnacle", "h2h", "", -250, 210), (m, "draftkings", "h2h", "", -230, 190)]
    body = "".join(f"{t},basketball_nba,e1,{c},Chicago Bulls,Boston Celtics,{b},{mk},{pt},{h},{a},,{t[:16]}Z\n" for t, b, mk, pt, h, a in rows)
    (root / "odds" / "multibook" / "2026-12-05.csv").write_text(head + body)
    (root / "odds" / "espn" / "2026-12-05.csv").write_text(
        "first_seen_utc,last_seen_utc,league,espn_id,start_utc,home,away,provider,home_spread,home_spread_price,away_spread_price,total,over_price,under_price,home_ml,away_ml,draw_ml\n"
        f"{m},2026-12-05T20:00+00:00,nba,401,{c},Chicago Bulls,Boston Celtics,DraftKings,-5.5,-110,-110,,,,,,\n")
    (root / "sports" / "nba" / "fair_lines_latest.json").write_text(_json.dumps([{"gameId": "401", "startUtc": c, "homeName": "Chicago Bulls",
                                                                                 "awayName": "Boston Celtics", "fairHomeSpread": -7.0}]))
    (root / "data" / "results" / "2026-12-05.csv").write_text(
        "league,espn_id,start_utc,state,status,completed,neutral,home,away,home_score,away_score,espn_spread,espn_total,season_type\n"
        f"nba,401,{c},post,final,True,False,Chicago Bulls,Boston Celtics,110,102,,,2\n")
    (root / "data" / "game_lines" / "2026-12-05.csv").write_text(
        "game_key,league,espn_id,close_home_spread,close_total,close_home_ml,close_away_ml,close_draw_ml\nnba|401,nba,401,-6.5,,,,\n")
    return c


def test_off_number_and_odds_board_lean_model(tmp_path, monkeypatch):
    import json as _json
    import market_edges as ME
    import odds_board as OB
    root = tmp_path
    _board_fixture(root)
    fake = lambda *a: str(root.joinpath(*a))  # noqa: E731
    monkeypatch.setattr(ME, "path", fake)
    monkeypatch.setattr(OB, "path", fake)
    # morning only: drop the pre-game rows
    f = root / "odds" / "multibook" / "2026-12-05.csv"
    f.write_text("".join(line for line in f.read_text().splitlines(True) if "23:40" not in line))
    top = ME.scan(now=ME.parse_ts("2026-12-05T12:20+00:00"))
    got = {(t["side"], t["book"]): t for t in top if t["market"] == "spreads"}
    assert ("home", "draftkings") in got and got[("home", "draftkings")]["ref_point"] == -5.5   # -4.5 compared with Pinnacle's -5.5
    assert 0.015 < got[("home", "draftkings")]["ev"] < 0.02                                   # one point better (lands on 5: 3.3%) at -110
    board = OB.build(now=ME.parse_ts("2026-12-05T12:20+00:00"))
    sp = board[0]["markets"]["spreads"]
    assert sp["lean"]["side"] == "home" and abs(sp["lean"]["size"] - 1.0) < 0.05
    assert sp["best"]["home"]["book"] in ("draftkings", "fanduel")
    ml = board[0]["markets"]["h2h"]["lean"]
    assert ml["units"] == "prob" and ml["side"] == "home" and ml["size"] > 0.01               # Pinnacle -250 vs DraftKings -230
    log = list(__import__("csv").DictReader(open(root / "data" / "lean_model" / "2026-12-05.csv")))
    assert {r["market"]: r["agree"] for r in log} == {"spreads": "agree", "h2h": "no-model"}
    log = [r for r in log if r["market"] == "spreads"]
    assert len(log) == 1 and log[0]["agree"] == "agree" and log[0]["side"] == "home" and float(log[0]["model_edge"]) == 2.5
    OB.build(now=ME.parse_ts("2026-12-05T12:25+00:00"))                                     # idempotent per game and day
    assert len(list(__import__("csv").DictReader(open(root / "data" / "lean_model" / "2026-12-05.csv")))) == 2
    rec = OB.grade(now=ME.parse_ts("2026-12-06T10:00+00:00"))
    a = rec["byAgreement"]["agree"]
    assert a["bets"] == 1 and a["won"] == 1
    assert [g["clv"] for g in rec["recent"] if g["market"] == "spreads"] == [2.0]             # took -4.5, closed -6.5
    assert _json.loads((root / "data" / "site" / "odds_board.json").read_text())["games"][0]["home"] == "Chicago Bulls"


def test_pregame_plan_report_grade(tmp_path, monkeypatch):
    import json as _json
    import market_edges as ME
    import pregame as PG
    root = tmp_path
    c = _board_fixture(root)
    fake = lambda *a: str(root.joinpath(*a))  # noqa: E731
    monkeypatch.setattr(ME, "path", fake)
    monkeypatch.setattr(PG, "path", fake)
    monkeypatch.setattr(PG, "STATE", fake("odds", "pregame_state.json"))
    picks = [{"id": "2026-12-05-bulls", "date": "2026-12-05", "sport": "nba", "betType": "spread", "side": "Chicago Bulls",
              "pick": "Bulls -4.5", "line": -4.5, "odds": -110, "oppOdds": -110, "espnId": "401", "estCover": 0.56,
              "pinnacleFairProb": 0.533, "edge": 0.036, "edgeTier": "edge", "game": "Celtics at Bulls", "start": "2026-12-05T19:00[America/Chicago]",
              "bestBook": "draftkings", "bestLine": -4.5, "bestOdds": -110},
             {"id": "2026-12-05-celtics", "date": "2026-12-05", "sport": "nba", "betType": "spread", "side": "Boston Celtics",
              "pick": "Celtics +4.5", "line": 4.5, "odds": -110, "oppOdds": -110, "espnId": "401", "estCover": 0.47,
              "pinnacleFairProb": 0.467, "edge": -0.054, "edgeTier": "fill", "game": "Celtics at Bulls", "start": "2026-12-05T19:00[America/Chicago]"}]
    (root / "data" / "picks" / "real_picks.json").write_text(_json.dumps(picks))
    todo, st = PG.plan(now=ME.parse_ts("2026-12-05T23:50+00:00"))                 # 70 minutes before the first pick
    assert todo == ["basketball_nba"]
    assert PG.plan(now=ME.parse_ts("2026-12-05T23:55+00:00"))[0] == []            # once a day
    assert PG.plan(now=ME.parse_ts("2026-12-05T21:00+00:00"))[0] == []            # too early (state already marked anyway)
    res = PG.report(now=ME.parse_ts("2026-12-05T23:45+00:00"))
    by = {p["id"]: p for p in res["picks"]}
    b = by["2026-12-05-bulls"]
    assert b["side"] == "home" and b["pinnacleMove"] > 0.03                       # Pinnacle went -5.5 -> -6.5: toward the Bulls
    assert b["now"]["book"] == "betmgm" and b["now"]["line"] == -5.5              # best current number on the four apps
    assert b["verdict"] == "BET NOW"
    assert by["2026-12-05-celtics"]["verdict"] == "SKIP"                          # fill pick, market moved further away
    assert (root / "data" / "pregame" / "2026-12-05.csv").exists()
    rec = PG.grade(now=ME.parse_ts("2026-12-06T10:00+00:00"))
    assert rec["picks"] == 2 and rec["betAllAtMorning"]["n"] == 2 and rec["followVerdicts"]["n"] == 1


def _espn_odds_doc():
    return {"count": 2, "items": [
        {"provider": {"id": "59", "name": "ESPN Bet - Live Odds"}, "spread": 6.5, "overUnder": 172.5},
        {"provider": {"id": "58", "name": "ESPN BET"}, "details": "ALA -1.5", "spread": -1.5, "overUnder": 174.5,
         "overOdds": -110, "underOdds": -110,
         "homeTeamOdds": {"favorite": True, "moneyLine": -140, "spreadOdds": -120,
                          "open": {"pointSpread": {"alternateDisplayValue": "-1.5", "american": "-1.5"}, "spread": {"value": 1.91, "american": "-110"},
                                   "moneyLine": {"value": 1.87, "american": "-115"}},
                          "close": {"pointSpread": {"american": "-1.5"}, "spread": {"american": "-120"}, "moneyLine": {"american": "-140"}}},
         "awayTeamOdds": {"favorite": False, "moneyLine": 120, "spreadOdds": 100,
                          "open": {"pointSpread": {"american": "+1.5"}, "moneyLine": {"american": "-105"}},
                          "close": {"pointSpread": {"american": "+1.5"}, "spread": {"american": "EVEN"}, "moneyLine": {"american": "+120"}}},
         "open": {"over": {"american": "-105"}, "under": {"american": "-115"}, "total": {"alternateDisplayValue": "172.5", "american": "172.5"}},
         "close": {"over": {"american": "-110"}, "under": {"american": "-110"}, "total": {"american": "o174.5"}}}]}


def test_backfill_parse_and_run(tmp_path, monkeypatch):
    import json as _json
    import backfill_cbb_odds as BF
    o = BF.parse_odds(_espn_odds_doc())
    assert o["provider"] == "ESPN BET"                                            # live in-game item skipped
    assert o["open_home_spread"] == -1.5 and o["open_total"] == 172.5 and o["open_home_ml"] == -115 and o["open_away_ml"] == -105
    assert o["close_home_spread"] == -1.5 and o["close_total"] == 174.5 and o["close_home_ml"] == -140 and o["close_away_ml"] == 120
    assert o["close_home_spread_price"] == -120 and o["close_away_spread_price"] == 100 and o["close_over_price"] == -110
    # fallbacks when the open/close objects are missing
    bare = {"items": [{"provider": {"name": "DraftKings"}, "spread": 3.5, "overUnder": 141, "overOdds": -108, "underOdds": -112,
                       "homeTeamOdds": {"moneyLine": 140, "spreadOdds": -110}, "awayTeamOdds": {"moneyLine": -165, "spreadOdds": -110}}]}
    b = BF.parse_odds(bare)
    assert b["close_home_spread"] == 3.5 and b["close_total"] == 141 and b["close_home_ml"] == 140 and b["open_home_spread"] is None
    assert BF.parse_odds({"items": []}) is None
    sb = {"events": [{"id": "401708390", "date": "2025-02-15T17:00Z", "season": {"type": 2},
                      "competitions": [{"neutralSite": False, "status": {"type": {"completed": True}}, "competitors": [
                          {"homeAway": "home", "score": "85", "team": {"displayName": "Alabama Crimson Tide"}},
                          {"homeAway": "away", "score": "94", "team": {"displayName": "Auburn Tigers"}}]}]},
                     {"id": "999", "date": "2025-02-15T23:00Z", "competitions": [{"status": {"type": {"completed": False}}, "competitors": []}]}]}
    root = tmp_path
    monkeypatch.setattr(BF, "path", lambda *a: str(root.joinpath(*a)))
    monkeypatch.setattr(BF, "season_dates", lambda: [BF.dt.date(2025, 2, 15), BF.dt.date(2025, 2, 16)])
    calls = []

    def fake(url):
        calls.append(url)
        if "scoreboard" in url:
            return sb if "20250215" in url else {"events": []}
        return _espn_odds_doc()
    st = BF.run(budget=2, fetch=fake, pause=0)                                    # budget: two scoreboards, no odds yet
    assert st["games"] == 1 and st["pending"] == 1 and st["datesLeft"] == 0 and not st["complete"]
    st = BF.run(budget=5, fetch=fake, pause=0)
    assert st["withLines"] == 1 and st["pending"] == 0 and st["complete"]
    assert len(calls) == 3                                                        # nothing fetched twice
    h = _json.loads((root / "data" / "history" / "backfill" / "cbb.json").read_text())
    assert h["n"] == 1 and h["seasons"] == ["2024-25"] and h["cols"]["spr"] == [-1.5] and h["cols"]["ospr"] == [-1.5]
    assert h["teams"] == ["Alabama Crimson Tide", "Auburn Tigers"] and h["cols"]["hs"] == [85.0]
    cov = _json.loads((root / "data" / "history" / "backfill" / "cbb_coverage.json").read_text())
    assert cov["byMonth"]["2025-02"] == {"games": 1, "withLines": 1, "withOpen": 1}


def test_model_league_cards_and_walk_forward():
    import model_league as ML
    day = lambda i: (dt.date(2026, 12, 1) + dt.timedelta(days=i)).isoformat()  # noqa: E731
    rows = []
    for i in range(20):                                   # model a wins every bet, model b loses every bet
        rows.append(ML.row("a", day(i), 1.0, 0.9, 0.5))
        rows.append(ML.row("b", day(i), 0.0, -1.0, -0.5))
    c = ML.card("a", [r for r in rows if r["model"] == "a"], dt.date(2026, 12, 20))
    assert (c["all"]["w"], c["all"]["l"], c["streak"], c["last10"]) == (20.0, 0.0, "W10", "W" * 10)
    assert c["last7"]["n"] == 7 and c["clv"]["n"] == 20 and c["status"] == "unproven"   # 20 bets never earn a status
    meta, picks = ML.meta_rows(rows)
    hot = [r for r in meta if r["model"] == "meta-hot"]
    assert picks["meta-hot"][0]["date"] == day(10)       # needs 10 earlier bets: no look-ahead
    assert all(r["won"] == 1.0 for r in hot) and len(hot) == 10
    assert ML.status_of({"n": 250, "units": 5.0, "roi": 0.02}, {"n": 120, "t": 2.4}) == "proven"
    assert ML.status_of({"n": 150, "units": -20.0, "roi": -0.13}, {"n": 5, "t": None}) == "failing"


def test_backfill_gives_up_on_a_season_without_odds(tmp_path, monkeypatch):
    import backfill_cbb_odds as BF
    monkeypatch.setattr(BF, "path", lambda *a: str(tmp_path.joinpath(*a)))
    monkeypatch.setattr(BF, "PROBE", 3)
    monkeypatch.setattr(BF, "season_dates", lambda: [BF.dt.date(2023, 1, 15)])
    events = [{"id": str(i), "date": f"2023-01-15T{10 + i}:00Z", "season": {"type": 2},
               "competitions": [{"neutralSite": False, "status": {"type": {"completed": True}}, "competitors": [
                   {"homeAway": "home", "score": "70", "team": {"displayName": f"Home {i}"}},
                   {"homeAway": "away", "score": "60", "team": {"displayName": f"Away {i}"}}]}]} for i in range(8)]
    calls = []

    def fake(url):
        calls.append(url)
        return {"events": events} if "scoreboard" in url else {"items": []}
    st = BF.run(budget=100, fetch=fake, pause=0)
    assert len(calls) == 1 + 3                       # one scoreboard, then three empty odds answers, then it stops
    assert st["skipped"] == 5 and st["noLines"] == 3 and st["pending"] == 0 and st["complete"]


def test_history_prefers_the_fuller_season(tmp_path, monkeypatch):
    import hypolab as HL

    def hist(seasons, n_by_season, opener):
        rows = [(se, k) for se in seasons for k in range(n_by_season[se])]
        cols = {c: [] for c in ("day", "se", "h", "a", "hs", "as", "neu", "po", "spr", "sph", "spa", "tot", "op", "up", "mlh", "mla", "mld")}
        for i, (se, k) in enumerate(rows):
            for c, v in (("day", i), ("se", seasons.index(se)), ("h", 0), ("a", 1), ("hs", 70), ("as", 60), ("neu", 0), ("po", 0),
                         ("spr", -3.0), ("sph", -110), ("spa", -110), ("tot", 140), ("op", -110), ("up", -110),
                         ("mlh", None), ("mla", None), ("mld", None)):
                cols[c].append(v)
        if opener:
            cols["ospr"] = [-2.5] * len(rows)
        return {"t0": "2022-11-07", "teams": ["A", "B"], "seasons": seasons, "n": len(rows), "cols": cols}
    main = hist(["2022-23", "2023-24"], {"2022-23": 10, "2023-24": 5}, False)
    back = hist(["2022-23", "2023-24", "2024-25"], {"2022-23": 8, "2023-24": 9, "2024-25": 4}, True)
    files = {"cbb.json": main, "backfill": back}
    monkeypatch.setattr(HL, "read_json", lambda p, *a: files["backfill"] if "backfill" in p else files["cbb.json"])
    g = HL.load_history("cbb")
    n = g.season.value_counts().to_dict()
    assert n == {"2022-23": 10, "2023-24": 9, "2024-25": 4}            # fuller main 2022-23; fuller backfill 2023-24
    assert g[g.season == "2023-24"].ospr.notna().all() and g[g.season == "2022-23"].ospr.isna().all()


def test_backfill_drops_placeholder_lines():
    import backfill_cbb_odds as BF
    junk = {"items": [{"provider": {"name": "ESPN BET"}, "spread": -110, "overUnder": -110,
                       "homeTeamOdds": {"spreadOdds": -110}, "awayTeamOdds": {"moneyLine": 2200, "spreadOdds": -110}}]}
    o = BF.parse_odds(junk)
    assert o["close_home_spread"] is None and o["close_total"] is None and o["close_home_ml"] is None and o["close_away_ml"] is None
    good = BF.sane({"close_home_spread": -44.5, "close_total": 145, "close_home_ml": -10000, "close_away_ml": 2500,
                    "open_home_spread": None, "open_total": None, "open_home_ml": None, "open_away_ml": None,
                    "close_home_spread_price": -110, "close_away_spread_price": -110, "close_over_price": -110, "close_under_price": -110})
    assert good["close_home_spread"] == -44.5 and good["close_total"] == 145 and good["close_home_ml"] == -10000
