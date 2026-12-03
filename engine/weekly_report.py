"""Weekly report: last week's picks, every track's record and market skill, and the data feeds' health.

Runs in the nightly workflow on Mondays (after Sunday's games are graded), or by hand. A week is
Monday to Sunday, Central time. Writes:
  reports/weekly/<Sunday's date>.md   the report (GitHub Pages renders it)
  reports/weekly/index.md             the list of reports, newest first
  data/site/weekly_latest.json        the numbers, for the morning brief and the website
Usage: python engine/weekly_report.py [--week-ending YYYY-MM-DD]
"""
import argparse
import datetime as dt
import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import path, read_json, write_json, today_ct, units  # noqa: E402

SPORT = {"cbb": "College hoops", "nba": "NBA", "nhl": "NHL", "soccer": "Soccer", "cfb": "College football", "nfl": "NFL"}


def rec(ps):
    g = [p for p in ps if p.get("result") in ("win", "loss", "push")]
    w = sum(p["result"] == "win" for p in g)
    l = sum(p["result"] == "loss" for p in g)
    u = sum(units(p["result"], p.get("odds") or -110) for p in g)
    pts = [p["clv"] for p in g if isinstance(p.get("clv"), (int, float)) and p.get("betType") not in ("moneyline", "puckline")]
    return {"w": w, "l": l, "p": len(g) - w - l, "units": round(u, 2), "hit": round(w / (w + l), 3) if w + l else None,
            "clv": round(sum(pts) / len(pts), 2) if pts else None, "clvN": len(pts),
            "pending": sum(p.get("result") == "pending" for p in ps)}


def fmt(r):
    if not (r["w"] or r["l"] or r["p"]):
        return "no graded picks" + (f" ({r['pending']} pending)" if r["pending"] else "")
    s = f"{r['w']}-{r['l']}" + (f"-{r['p']}" if r["p"] else "") + f", {r['units']:+.2f}u"
    if r["hit"] is not None:
        s += f", {r['hit']:.0%} right"
    if r["clv"] is not None:
        s += f", CLV {r['clv']:+.2f} pts ({r['clvN']})"
    return s


def week_bounds(week_ending):
    end = week_ending
    while end.weekday() != 6:             # back up to a Sunday
        end -= dt.timedelta(days=1)
    return end - dt.timedelta(days=6), end


def build(week_ending):
    start, end = week_bounds(week_ending)
    inw = lambda p: start <= dt.date.fromisoformat(p["date"]) <= end  # noqa: E731
    real = [p for p in read_json(path("data", "picks", "real_picks.json"), []) or [] if p.get("result") != "nobet"]
    prac_all = read_json(path("data", "picks", "practice_picks.json"), []) or []
    prac = [p for p in prac_all if p.get("src") != "scout"]
    scout = [p for p in prac_all if p.get("src") == "scout"]
    model = []
    for f in sorted(glob.glob(path("data", "model_picks", "????-??.json"))):
        model += read_json(f, []) or []
    wk = {k: [p for p in v if inw(p)] for k, v in (("real", real), ("practice", prac), ("scout", scout), ("model", model))}
    models = sorted({p.get("model", "cbb-ratings-v1") for p in model})
    sb = read_json(path("data", "site", "scoreboard.json"), {}) or {}
    health = read_json(path("data", "site", "health.json"), {}) or {}
    days = [start + dt.timedelta(days=i) for i in range(7)]
    feeds = {
        "oddsSnapshotDays": sum(os.path.exists(path("odds", "lines", f"{d}.csv")) for d in days),
        "resultsDays": sum(os.path.exists(path("data", "results", f"{d}.csv")) for d in days),
        "gameLineDays": sum(os.path.exists(path("data", "game_lines", f"{d}.csv")) for d in days),
        "scoutReports": sum(os.path.exists(path("inbox", "muse", f"{d}.json")) for d in days),
    }
    out = {
        "weekStart": str(start), "weekEnd": str(end), "builtOn": str(today_ct()),
        "real": {"week": rec(wk["real"]), "top3": rec([p for p in wk["real"] if p.get("top3")]),
                 "number1": rec([p for p in wk["real"] if p.get("number1")]), "season": rec(real),
                 "bySport": {s: rec([p for p in wk["real"] if p.get("sport") == s]) for s in sorted({p.get("sport") for p in wk["real"]})}},
        "practice": {"week": rec(wk["practice"]), "season": rec(prac)},
        "scout": {"week": rec(wk["scout"]), "season": rec(scout)},
        "models": {m: {"week": rec([p for p in wk["model"] if p.get("model", "cbb-ratings-v1") == m]),
                       "season": rec([p for p in model if p.get("model", "cbb-ratings-v1") == m])} for m in models},
        "scoreboard": [{k: t.get(k) for k in ("id", "label", "scored", "logLoss", "marketLogLoss", "skill")} | {"clv": (t.get("clv") or {}).get("avgPts")}
                       for t in sb.get("tracks", [])],
        "feeds": feeds, "healthOk": health.get("ok"),
        "healthProblems": [f"{c['name']}: {c['detail']}" for c in health.get("checks", []) if not c.get("ok")],
        "realPicks": [{k: p.get(k) for k in ("date", "pick", "odds", "result", "final", "clv", "top3", "number1", "lossReason")}
                      for p in sorted(wk["real"], key=lambda p: (p["date"], not p.get("number1"), not p.get("top3")))],
    }
    return out


def markdown(r):
    L = [f"# Week of {dt.date.fromisoformat(r['weekStart']):%b %-d} to {dt.date.fromisoformat(r['weekEnd']):%b %-d, %Y}", "",
         "Estimates, not guarantees. Written automatically by `engine/weekly_report.py`.", "",
         "## Real picks", "",
         f"- This week: {fmt(r['real']['week'])}",
         f"- Top 3: {fmt(r['real']['top3'])}; #1 pick: {fmt(r['real']['number1'])}",
         f"- Season: {fmt(r['real']['season'])}"]
    for s, v in r["real"]["bySport"].items():
        L.append(f"- {SPORT.get(s, s)}: {fmt(v)}")
    L += ["", "| Date | Pick | Odds | Result | Final | CLV |", "|---|---|---|---|---|---|"]
    for p in r["realPicks"]:
        tag = " (#1)" if p.get("number1") else " (top 3)" if p.get("top3") else ""
        L.append(f"| {p['date']} | {p['pick']}{tag} | {p.get('odds') or ''} | {p.get('result') or ''}"
                 f"{' - ' + p['lossReason'] if p.get('lossReason') else ''} | {p.get('final') or ''} | {'' if p.get('clv') is None else p['clv']} |")
    L += ["", "## Learning tracks (never bet)", "",
          f"- Practice picks: {fmt(r['practice']['week'])} (season {fmt(r['practice']['season'])})",
          f"- Scout leans (Muse): {fmt(r['scout']['week'])} (season {fmt(r['scout']['season'])})", ""]
    if r["models"]:
        L += ["| Model | This week | Season |", "|---|---|---|"]
        for m, v in r["models"].items():
            L.append(f"| {m} | {fmt(v['week'])} | {fmt(v['season'])} |")
    L += ["", "## Against the market (season to date)", "",
          "Skill = market log loss minus the track's: above 0 means its probabilities beat the no-vig price.", "",
          "| Track | Scored | Log loss | Market | Skill | CLV (pts) |", "|---|---|---|---|---|---|"]
    for t in r["scoreboard"]:
        if t.get("scored"):
            L.append(f"| {t['label']} | {t['scored']} | {t['logLoss']} | {t['marketLogLoss']} | {t['skill']:+.4f} | "
                     f"{'' if t['clv'] is None else t['clv']} |")
    f = r["feeds"]
    L += ["", "## Data feeds", "",
          f"- Days with odds snapshots: {f['oddsSnapshotDays']}/7; final-score files: {f['resultsDays']}/7; "
          f"game-line files: {f['gameLineDays']}/7; scouting reports: {f['scoutReports']}/7",
          f"- Health check now: {'all critical feeds OK' if r['healthOk'] else 'a critical feed is failing'}"]
    L += [f"- {x}" for x in r["healthProblems"]]
    L += ["", "[All reports](index.md) · [Pick History](../../history.html) · [Model cards](../../docs/models/index.md)", ""]
    return "\n".join(L)


def main(week_ending):
    r = build(week_ending)
    write_json(path("data", "site", "weekly_latest.json"), r)
    os.makedirs(path("reports", "weekly"), exist_ok=True)
    with open(path("reports", "weekly", f"{r['weekEnd']}.md"), "w") as fh:
        fh.write(markdown(r))
    reports = sorted((os.path.basename(x)[:-3] for x in glob.glob(path("reports", "weekly", "????-??-??.md"))), reverse=True)
    with open(path("reports", "weekly", "index.md"), "w") as fh:
        fh.write("# Weekly reports\n\nOne per week (Monday to Sunday, Central time), written automatically on Monday mornings.\n\n")
        fh.writelines(f"- [Week ending {d}]({d}.md)\n" for d in reports)
    print(f"weekly report {r['weekStart']} to {r['weekEnd']}: real {fmt(r['real']['week'])}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--week-ending", help="any date in or after the week; the report covers the Monday-Sunday week ending on or before it")
    a = ap.parse_args()
    main(dt.date.fromisoformat(a.week_ending) if a.week_ending else today_ct() - dt.timedelta(days=1))
