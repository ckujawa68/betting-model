"""Model league: every mechanical model we track, each with its own graded record, side by side.

One row per graded bet per model, from files the engine already writes:
  market scanner bets (an app above Pinnacle's fair price), split by market and app group,
  the ratings models' own picks (data/model_picks), the sharp-lean log (data/lean_model),
  the real picks by tier, and FADE mirrors (the other side at -110, or the logged opposite price).
Three walk-forward meta-models test how to choose between models, using only earlier days:
  meta-hot  follows the model with the best win rate over the previous 14 days (10+ bets): the hot-streak rule
  meta-clv  follows the model with the best average closing-line value so far (20+ bets with a close)
  meta-all  every model's bets (the baseline)
Status is set by a fixed rule (see RULE), never by a streak. Writes data/site/league.json.
Usage: python engine/model_league.py
"""
import csv
import datetime as dt
import glob
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import path, read_json, write_json, now_utc, parse_ts, match_game  # noqa: E402
import market_edges as ME  # noqa: E402

RULE = ("proven: 200+ graded bets, units above 0 and closing-line value t of 2 or more on 100+ closes. "
        "promising: 50+ graded and closing-line value t of 1.5 or more on 30+ closes. "
        "failing: 100+ graded and return below -8%, or closing-line value t of -1.5 or less on 30+ closes. Everything else: unproven. "
        "A hot streak never changes a status.")
LABELS = {
    "lag-totals": "Soft-app lag: totals (your 4 apps)", "lag-spreads": "Soft-app lag: spreads (your 4 apps)",
    "lag-ml": "Soft-app lag: moneylines (your 4 apps)", "lag-other": "Soft-app lag: other Indiana apps",
    "cbb-ratings": "CBB ratings model (3+ point gaps)", "cbb-ratings-7": "CBB ratings model (7+ point gaps)",
    "fade-cbb-ratings": "FADE the CBB ratings model", "nba-ratings": "NBA ratings model", "nhl-ratings": "NHL ratings model",
    "sharp-lean": "Sharp lean (Pinnacle vs DraftKings)", "lean-agree": "Sharp lean + our model agrees",
    "claude-early": "Claude hand picks (before Dec 6)", "claude-edge": "Claude 'edge' picks", "claude-fill": "Claude 'fill' picks",
    "fade-claude-edge": "FADE Claude's 'edge' picks",
    "meta-hot": "RULE: follow the hot model (last 14 days)", "meta-clv": "RULE: follow the best closing-line value",
    "meta-all": "RULE: every model's bets (baseline)",
}
FADE_PROFIT = 100 / 110


def true_close(close):
    """A close counts only when it was confirmed 60 minutes or less before the start (rule r20)."""
    m = ME.num((close or {}).get("minutes_before_start"))
    return m is not None and m <= 60


def pay(odds):
    return odds / 100 if odds > 0 else 100 / abs(odds)


def row(model, date, won, profit, clv=None, wt=1.0):
    return {"model": model, "date": date, "won": won, "wt": wt, "profit": round(profit, 4), "clv": clv}


def scanner_rows():
    ME.grade()
    out = []
    for g in ME.LAST_GRADED:
        m = "lag-other" if g["role"] != "primary" else {"totals": "lag-totals", "spreads": "lag-spreads"}.get(g["market"], "lag-ml")
        out.append(row(m, g["date"], g["won"], g["profit"], g["clv"] if g["market"] != "h2h" and g.get("closeMin") is not None and g["closeMin"] <= 60 else None, g["wt"]))
    return out


def model_pick_rows():
    out, cl = [], ME.closes()
    for f in sorted(glob.glob(path("data", "model_picks", "2*.json"))):
        for x in read_json(f, []) or []:
            res = x.get("result")
            if res not in ("win", "loss", "push"):
                continue
            won = None if res == "push" else 1.0 if res == "win" else 0.0
            profit = 0.0 if won is None else pay(x["odds"]) if won else -1.0
            name = x.get("model", "")
            if name.startswith("cbb"):
                clv = x.get("clv") if true_close(cl.get(("cbb", str(x.get("espnId"))))) else None
                out.append(row("cbb-ratings", x["date"], won, profit, clv))
                if abs(x.get("edge") or 0) >= 7:
                    out.append(row("cbb-ratings-7", x["date"], won, profit, clv))
                out.append(row("fade-cbb-ratings", x["date"], None if won is None else 1.0 - won,
                               0.0 if won is None else FADE_PROFIT if not won else -1.0, None if clv is None else -clv))
            elif name.startswith("nba") or name.startswith("nhl"):
                out.append(row(name[:3] + "-ratings", x["date"], won, profit))
    return out


def real_rows():
    out = []
    for x in read_json(path("data", "picks", "real_picks.json"), []) or []:
        res = x.get("result")
        if res not in ("win", "loss", "push") or x.get("odds") is None:
            continue
        won = None if res == "push" else 1.0 if res == "win" else 0.0
        profit = 0.0 if won is None else pay(x["odds"]) if won else -1.0
        true = x.get("closeMinutesBefore") is not None and x["closeMinutesBefore"] <= 60 and x.get("betType") in ("spread", "total")
        clv = x.get("clv") if true else None
        tier = x.get("edgeTier")
        out.append(row("claude-edge" if tier == "edge" else "claude-fill" if tier == "fill" else "claude-early", x["date"], won, profit, clv))
        if tier == "edge":
            opp = x.get("oppOdds")
            out.append(row("fade-claude-edge", x["date"], None if won is None else 1.0 - won,
                           0.0 if won is None else (pay(opp) if opp else FADE_PROFIT) if not won else -1.0, None if clv is None else -clv))
    return out


def lean_rows():
    fin, cl = ME.finals(), ME.closes()
    seen, out = set(), []
    for f in sorted(glob.glob(path("data", "lean_model", "2*.csv"))):
        with open(f, newline="") as fh:
            for c in csv.DictReader(fh):
                k = (c["event_id"], c["market"])
                g = fin.get(c["league"], {}).get(c.get("espn_id"))
                if k in seen or g is None or ME.num(c.get("price")) is None:
                    continue
                seen.add(k)
                swapped = match_game(c["home"], c["away"], parse_ts(c["commence_utc"]),
                                     [{"home": g["home"], "away": g["away"], "start": parse_ts(g["start_utc"])}])[1]
                won, wt = ME.grade_one(c, g, swapped)
                profit = 0.0 if won is None else wt * (pay(ME.num(c["price"])) if won else -1.0)
                close = cl.get((c["league"], g["espn_id"]))
                clv = ME.clv_of(c, close) if true_close(close) and not swapped and c["market"] != "h2h" else None
                out.append(row("sharp-lean", c["date"], won, profit, clv, wt))
                if c.get("agree") == "agree":
                    out.append(row("lean-agree", c["date"], won, profit, clv, wt))
    return out


def tstat(xs):
    n = len(xs)
    if n < 2:
        return None
    m = sum(xs) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))
    return round(m / (sd / math.sqrt(n)), 2) if sd > 0 else None


def summarize(rows, since=None):
    rows = [r for r in rows if since is None or r["date"] >= since]
    g = [r for r in rows if r["won"] is not None]
    w = sum(r["won"] * r["wt"] for r in g)
    l = sum((1 - r["won"]) * r["wt"] for r in g)
    units = sum(r["profit"] for r in rows)
    return {"n": len(g), "w": round(w, 1), "l": round(l, 1), "p": len(rows) - len(g), "units": round(units, 2),
            "roi": round(units / len(rows), 4) if rows else None, "rate": round(w / (w + l), 4) if w + l else None}


def status_of(a, clv):
    n, roi, t, cn = a["n"], a["roi"] or 0, clv["t"], clv["n"]
    if n >= 200 and a["units"] > 0 and t is not None and t >= 2 and cn >= 100:
        return "proven"
    if n >= 100 and (roi < -0.08 or (t is not None and cn >= 30 and t <= -1.5)):
        return "failing"
    if n >= 50 and cn >= 30 and t is not None and t >= 1.5:
        return "promising"
    return "unproven"


def card(model, rows, today):
    rows = sorted(rows, key=lambda r: r["date"])
    d = lambda k: (today - dt.timedelta(days=k)).isoformat()  # noqa: E731
    cl = [r["clv"] for r in rows if r["clv"] is not None]
    clv = {"n": len(cl), "avg": round(sum(cl) / len(cl), 3) if cl else None, "t": tstat(cl)}
    last = ["W" if r["won"] else "L" for r in rows if r["won"] is not None][-10:]
    streak = 0
    for x in reversed(last):
        if x != last[-1]:
            break
        streak += 1
    a = summarize(rows)
    return {"id": model, "label": LABELS.get(model, model), "kind": "rule" if model.startswith("meta-") else "fade" if model.startswith("fade-") else "model",
            "all": a, "last14": summarize(rows, d(13)), "last7": summarize(rows, d(6)), "last10": "".join(last),
            "streak": (last[-1] + str(streak)) if last else "", "clv": clv, "unitsT": tstat([r["profit"] for r in rows]),
            "status": status_of(a, clv), "first": rows[0]["date"] if rows else None, "lastBet": rows[-1]["date"] if rows else None}


def meta_rows(rows):
    """Walk forward one day at a time; each rule sees only rows from earlier days."""
    by = {}
    for r in rows:
        by.setdefault(r["model"], []).append(r)
    out, picks = [], {"meta-hot": [], "meta-clv": []}
    for day in sorted({r["date"] for r in rows}):
        lo = (dt.date.fromisoformat(day) - dt.timedelta(days=14)).isoformat()
        hot = clv = None
        for m, rs in by.items():
            recent = [r for r in rs if lo <= r["date"] < day and r["won"] is not None]
            if len(recent) >= 10:
                k = (sum(r["won"] for r in recent) / len(recent), len(recent), m)
                hot = max(hot, k) if hot else k
            c = [r["clv"] for r in rs if r["date"] < day and r["clv"] is not None]
            if len(c) >= 20:
                k = (sum(c) / len(c), len(c), m)
                clv = max(clv, k) if clv else k
        for name, pick in (("meta-hot", hot), ("meta-clv", clv)):
            if pick:
                picks[name].append({"date": day, "model": pick[2]})
                out += [dict(r, model=name) for r in by[pick[2]] if r["date"] == day]
        out += [dict(r, model="meta-all") for r in rows if r["date"] == day]
    return out, picks


def build(rows, today):
    meta, picks = meta_rows(rows)
    by = {}
    for r in rows + meta:
        by.setdefault(r["model"], []).append(r)
    cards = [card(m, rs, today) for m, rs in by.items()]
    order = {"proven": 0, "promising": 1, "unproven": 2, "failing": 3}
    cards.sort(key=lambda c: (c["kind"] == "rule", order[c["status"]], -(c["clv"]["t"] or -9), -(c["all"]["roi"] or -9)))
    base = [c for c in cards if c["kind"] != "rule"]
    hot = max((c for c in base if c["last14"]["n"] >= 10), key=lambda c: (c["last14"]["rate"], c["last14"]["n"]), default=None)
    best = max((c for c in base if c["clv"]["n"] >= 20), key=lambda c: c["clv"]["avg"], default=None)
    return {"updated": now_utc().isoformat(timespec="minutes"), "rule": RULE,
            "about": "Every mechanical model with its own graded record. Closing-line value (CLV) is points better than DraftKings' "
                     "closing line , counted only when the close was confirmed 60 minutes or less before the start. "
                     "The three RULE rows are walk-forward tests of how to choose a model each day.",
            "trueCloses": true_close_share(), "hotNow": hot and hot["id"], "bestClvNow": best and best["id"],
            "followed": {k: v[-14:] for k, v in picks.items()}, "models": cards}


def true_close_share():
    """How many saved games have a real closing line: the measurement every status depends on."""
    n = t = 0
    for r in ME.closes().values():
        n += 1
        t += true_close(r)
    return {"games": n, "withTrueClose": t, "share": round(t / n, 3) if n else None}


def run():
    rows = scanner_rows() + model_pick_rows() + lean_rows() + real_rows()
    lg = build(rows, now_utc().date())
    write_json(path("data", "site", "league.json"), lg)
    for c in lg["models"]:
        a = c["all"]
        print(f"{c['label']:44s} {a['w']:5}-{a['l']:5} units {a['units']:7} last14 {c['last14']['w']}-{c['last14']['l']} "
              f"clv {c['clv']['avg']} t {c['clv']['t']} (n {c['clv']['n']}) {c['streak']:4s} {c['status']}")
    return lg


if __name__ == "__main__":
    run()
