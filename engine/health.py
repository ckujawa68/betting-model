"""Data health check: is every feed fresh? Writes data/site/health.json and a summary for the Actions page.

  python engine/health.py           write the report (always exits 0)
  python engine/health.py --check   exit 1 if anything critical is stale, so GitHub emails the owner
"""
import csv
import datetime as dt
import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import path, read_json, write_json, now_utc, parse_ts, today_ct  # noqa: E402

ODDS_MAX_AGE_H = 14      # snapshots at 6:17 AM and 5:37 PM Central: the longest normal gap is about 13 hours
RESULTS_MAX_AGE_D = 2
MODEL_MAX_AGE_D = 2
ESPN_MAX_AGE_H = 3        # the hourly check runs at :23 and :53; three hours means several runs were skipped
CLOSE_MAX_MINUTES = 60    # a "closing" line confirmed more than an hour before tip is not a true close


def close_quality(day):
    """Median minutes between the last confirmed line and tip-off for one day's games (data/game_lines)."""
    f = path("data", "game_lines", f"{day.isoformat()}.csv")
    if not os.path.exists(f):
        return None, 0
    with open(f, newline="") as fh:
        mins = sorted(float(r["minutes_before_start"]) for r in csv.DictReader(fh) if r.get("minutes_before_start") not in (None, ""))
    if not mins:
        return None, 0
    return mins[len(mins) // 2], len(mins)


def latest_snapshot():
    files = sorted(glob.glob(path("odds", "lines", "*.csv")))
    for f in reversed(files):
        with open(f, newline="") as fh:
            rows = list(csv.DictReader(fh))
        if rows:
            t = max(r["snapshot_utc"] for r in rows)
            last = [r for r in rows if r["snapshot_utc"] == t]
            per = {}
            for r in last:
                per.setdefault(r["sport"], set()).add(r["event_id"])
            return parse_ts(t), {k: len(v) for k, v in per.items()}
    return None, {}


def main(check):
    now = now_utc()
    checks = []

    def add(name, ok, detail, critical=True):
        checks.append({"name": name, "ok": bool(ok), "critical": critical, "detail": detail})

    t, per = latest_snapshot()
    age = (now - t).total_seconds() / 3600 if t else None
    add("Odds snapshot", t is not None and age <= ODDS_MAX_AGE_H,
        f"latest {t.isoformat(timespec='minutes') if t else 'none'} ({age:.1f} h old); games per sport {per}" if t else "no snapshots")

    rr = read_json(path("data", "results", "last_run.json"), {})
    dates = sorted(os.path.basename(f)[:10] for f in glob.glob(path("data", "results", "????-??-??.csv")))
    last = dt.date.fromisoformat(dates[-1]) if dates else None
    add("Final scores", last is not None and (today_ct() - last).days <= RESULTS_MAX_AGE_D,
        f"latest results file {last}; errors last run: {len(rr.get('errors', []))}")
    if rr.get("errors"):
        add("Score feed errors", False, "; ".join(rr["errors"][:5]), critical=False)

    es = read_json(path("odds", "espn", "status.json"), None)
    if es:
        ran = parse_ts(es["ranAt"])
        eage = (now - ran).total_seconds() / 3600
        stuck = [lg for lg, v in (es.get("leagues") or {}).items() if v.get("stuck")]
        # Critical since 2026-12-04: a 9-hour gap that day left every "closing" line 3-9 hours before tip,
        # which corrupts CLV, the model's main learning signal. GitHub emails the owner when this fails.
        add("Hourly ESPN lines", eage <= ESPN_MAX_AGE_H, f"last run {ran.isoformat(timespec='minutes')} ({eage:.1f} h ago), "
            f"{es.get('games')} games with lines, {es.get('errorCount', 0)} fetch errors")
        if stuck:
            add("ESPN feed stuck", False, f"stuck now: {', '.join(stuck)}; paid fallback today: "
                f"{(es.get('fallback') or {}).get('count', 0)}", critical=False)

    yday = today_ct() - dt.timedelta(days=1)
    med, n = close_quality(yday)
    if med is not None:
        add("Closing-line quality", med <= CLOSE_MAX_MINUTES,
            f"{yday}: median close confirmed {med:.0f} min before tip over {n} games (target {CLOSE_MAX_MINUTES} or less)",
            critical=False)

    st = read_json(path("sports", "cbb", "status.json"), {})
    st = st if isinstance(st, dict) else {}
    asof = st.get("asof")
    fresh = bool(asof) and (today_ct() - dt.date.fromisoformat(asof)).days <= MODEL_MAX_AGE_D
    add("College basketball model", bool(st.get("ok")) and fresh,
        f"asof {asof}, games used {st.get('gamesUsed')}, fair lines {st.get('fairLines')}" if st else "no status yet")

    for sp in ("nba", "nhl"):
        ps = read_json(path("sports", sp, "status.json"), None)
        if ps:
            pf = bool(ps.get("asof")) and (today_ct() - dt.date.fromisoformat(ps["asof"])).days <= MODEL_MAX_AGE_D
            add(f"{sp.upper()} model", bool(ps.get("ok")) and pf, f"asof {ps.get('asof')}, season {ps.get('season')}, games used "
                f"{ps.get('gamesUsed')}, prior {ps.get('prior')}, fair lines {ps.get('fairLines')}", critical=False)

    summ = read_json(path("data", "model_picks", "summary.json"), {})
    a = summ.get("all", {})
    add("Model-only picks", True, f"record {a.get('w', 0)}-{a.get('l', 0)}-{a.get('p', 0)}, units {a.get('units', 0)}, "
        f"avg CLV {a.get('avgClv')}, pending {a.get('pending', 0)}", critical=False)

    inbox = read_json(path("inbox", "STATUS.json"), {})
    files = inbox.get("files", [])
    bad = [f for f in files if not f["ok"]]
    add("Scouting inbox", not bad, f"{len(files)} reports in the last 7 days, {len(bad)} with problems", critical=False)

    # Licensed soccer history from the private data repo (checked out by the nightly run with the DATA_REPO_TOKEN
    # secret). The token expires every few months; when it does, the lab silently loses 2018-26 soccer history.
    priv = path("private", "history", "soccer_odds.json")
    if os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("GITHUB_WORKFLOW", "") == "Nightly engine":
        add("Private soccer history", os.path.exists(priv),
            "loaded from the private data repo" if os.path.exists(priv) else
            "missing: the DATA_REPO_TOKEN secret is missing or expired (regenerate the 'betting data read' token "
            "on GitHub and paste it into the secret)", critical=False)

    report = {"checkedAt": now.isoformat(timespec="minutes"), "ok": all(c["ok"] for c in checks if c["critical"]), "checks": checks}
    write_json(path("data", "site", "health.json"), report)
    lines = ["## Data health", "", "| Check | Status | Detail |", "|---|---|---|"]
    lines += [f"| {c['name']} | {'OK' if c['ok'] else ('FAIL' if c['critical'] else 'warn')} | {c['detail']} |" for c in checks]
    text = "\n".join(lines)
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(text + "\n")
    if check and not report["ok"]:
        sys.exit("A critical feed is stale or failed; see the table above.")


if __name__ == "__main__":
    main("--check" in sys.argv)
