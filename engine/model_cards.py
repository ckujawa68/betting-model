"""Model cards: one page per model (what it is, data, method, test results, live record, limits).

Static parts are written here; numbers come from the experiment results and the live record files, so
the cards stay current. Rebuilt with the weekly report (nightly, Mondays) or by hand.
Writes docs/models/<model id>.md and docs/models/index.md.  Usage: python engine/model_cards.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import path, read_json, today_ct  # noqa: E402

PROMOTION = ("A challenger replaces its champion only after 200+ graded live bets with better log loss against the "
             "market and better average CLV. A model gets a vote on real picks only after 200+ graded games where siding "
             "with it beat the closing line by more than 0.5 points on average and covered 53%+.")

CARDS = {
    "cbb-ratings-v1": {
        "title": "College basketball ratings model", "sport": "cbb", "role": "champion",
        "what": "Adjusted offensive and defensive efficiency and tempo for every Division I team (KenPom-style), turned into a fair spread and total for each game.",
        "data": "Box scores from sportsdataverse hoopR-mbb-data (this season and last), refit nightly at 3:47 AM Central.",
        "method": "Weighted ridge regression on points per 100 possessions with home-court advantage, recency weights (half-life 60 days) and last season's ratings, regressed toward average, as the starting point (`sports/cbb/cbbmodel.py`).",
        "bet": "Model-only pick when the posted spread and the fair spread differ by 3+ points.",
        "backtest": "cbb", "files": ["sports/cbb/", "engine/cbb_model.py", "engine/model_picks.py"],
        "limits": "No injuries, lineups or travel. Its edges are badly overconfident: in the walk-forward test a 10+ point edge claimed 87% and covered 54%.",
    },
    "cbb-blend-v1": {
        "title": "College basketball market blend", "sport": "cbb", "role": "challenger",
        "what": "The ratings model shrunk toward the posted line: fair spread = w x model + (1 - w) x posted spread.",
        "data": "The ratings model's fair lines and the morning DraftKings/FanDuel line.",
        "method": "w fitted by least squares on walk-forward predictions against closing lines, 2016-17 to 2023-24: about 0.08 in Nov-Dec and 0.025 from January (`sports/cbb/blend_params.json`).",
        "bet": "Model-only pick when the blend's cover probability is 53.4%+ (break-even at -110 plus 1 point).",
        "backtest": "cbb", "files": ["experiments/blend_v1.py", "experiments/blend_v1_results.md", "engine/model_picks.py"],
        "limits": "Fitted on closing lines; morning lines may deserve a larger weight. From January it almost never bets.",
    },
    "nba-ratings-v1": {
        "title": "NBA ratings model", "sport": "nba", "role": "champion",
        "what": "One margin rating per team plus home advantage, turned into a fair spread and a cover probability.",
        "data": "This season's ESPN finals (preseason dropped), starting from last season's ratings (history file).",
        "method": "Recency-weighted ridge regression on final margins (`sports/pro/ratings.py`); settings tuned on 2008-09 to 2010-11 (`sports/pro/params.json`).",
        "bet": "Model-only spread pick when posted and fair spreads differ by 3+ points.",
        "backtest": "nba", "files": ["sports/pro/", "sports/nba/", "engine/pro_models.py", "engine/pro_picks.py"],
        "limits": "No rest, back-to-backs, travel or injuries, which is most of what moves NBA lines. Overconfident: its '60-70%' sides covered 49.5%.",
    },
    "nba-blend-v1": {
        "title": "NBA market blend", "sport": "nba", "role": "challenger",
        "what": "The NBA ratings model shrunk toward the posted spread.",
        "data": "The ratings model's fair spread and the morning DraftKings/FanDuel spread.",
        "method": "Weight fitted walk-forward against closing spreads: about 0.07 in Oct-Dec, 0.03 after; it has fallen every season since 2011.",
        "bet": "Model-only spread pick at 53.4%+ cover probability.",
        "backtest": "nba", "files": ["experiments/pro_v1.py", "experiments/pro_v1_results.md", "engine/pro_picks.py"],
        "limits": "In the backtest its bets lost (48.7% at 53.4%+); it runs to measure, not because it is expected to win.",
    },
    "nhl-ratings-v1": {
        "title": "NHL ratings model", "sport": "nhl", "role": "champion",
        "what": "One goal-margin rating per team plus home advantage, turned into a home-win probability for the moneyline.",
        "data": "This season's ESPN finals (preseason dropped), starting from last season's ratings (backfilled ESPN results).",
        "method": "Recency-weighted ridge regression on final goal margins; P(home win) = Phi(margin / sigma), sigma about 2.3 goals.",
        "bet": "Model-only moneyline pick when its probability beats the price's break-even by 3+ points.",
        "backtest": "nhl", "files": ["sports/pro/", "sports/nhl/", "engine/pro_models.py", "engine/pro_picks.py"],
        "limits": "No starting goalies, which the market prices heavily; no back-to-backs.",
    },
    "nhl-blend-v1": {
        "title": "NHL market blend", "sport": "nhl", "role": "challenger",
        "what": "The NHL model's probability blended with the market's no-vig probability in log-odds.",
        "data": "The ratings model's home-win probability and the morning moneylines.",
        "method": "Weight chosen by log loss on earlier seasons: about 0.23 in Oct-Dec, 0.03 after.",
        "bet": "Model-only moneyline pick when it beats the break-even by 1+ point.",
        "backtest": "nhl", "files": ["experiments/pro_v1.py", "experiments/pro_v1_results.md", "engine/pro_picks.py"],
        "limits": "Ties the closing line in the backtest; the small positive results at bigger edges are within luck.",
    },
}


def backtest_lines(kind, blend):
    if kind == "cbb":
        r = read_json(path("experiments", "blend_v1_results.json"), {}) or {}
        p = r.get("pooled", {})
        if not p:
            return ["Backtest results not found."]
        ll = p["logLoss"]
        bets = p["blendBets"]["1.0"] if blend else p["rawModelBets"]["3"]
        return [f"Walk-forward, {p['games']:,} games ({p['testSeasons'][0] - 1}-{str(p['testSeasons'][0])[2:]} to "
                f"{p['testSeasons'][-1] - 1}-{str(p['testSeasons'][-1])[2:]}), against closing spreads.",
                f"- Log loss: market {ll['market']}, model alone {ll['modelRaw']}, blend {ll['blend']} (lower is better; a coin flip is 0.6931)",
                f"- {'Blend edges of 1+ point' if blend else 'Model edges of 3+ points'}: {bets['w']}-{bets['l']} ({bets['pct']:.1%}, ROI {bets['roi']:+.1%} at -110)"]
    r = (read_json(path("experiments", "pro_v1_results.json"), {}) or {}).get(kind)
    if not r:
        return ["Backtest results not found."]
    p = r["pooled"]
    ll = p["logLoss"]
    if kind == "nba":
        b = p["blendBets"]["0.534"] if blend else p["rawModelBets"]["3"]
        lab = "Blend at 53.4%+ cover" if blend else "Model edges of 3+ points"
    else:
        b = p["blendBets"]["0.01"] if blend else p["rawModelBets"]["0.03"]
        lab = "Blend 1+ point over break-even" if blend else "Model 3+ points over break-even"
    return [f"Walk-forward, {p['games']:,} games ({p['testSeasons'][0]} to {p['testSeasons'][-1]}), against closing "
            f"{'spreads' if kind == 'nba' else 'moneylines'}.",
            f"- Log loss: market {ll['market']}, model alone {ll['model']}, blend {ll['blend']}",
            f"- {lab}: {b['w']}-{b['l']} ({b['pct']:.1%}, ROI {b['roi']:+.1%})"]


def live_lines(mid, sport, blend):
    s = ((read_json(path("data", "model_picks", "summary.json"), {}) or {}).get("models") or {}).get(mid)
    sb = {t["id"]: t for t in (read_json(path("data", "site", "scoreboard.json"), {}) or {}).get("tracks", [])}
    out = []
    if s:
        a = s["all"]
        out.append(f"- Its bets: {a['w']}-{a['l']}" + (f"-{a['p']}" if a["p"] else "") + f", {a['units']:+.2f} units"
                   + (f", average CLV {a['avgClv']:+.2f} ({a['clvN']})" if a.get("avgClv") is not None else "") + f", {a['pending']} pending")
    board_id = {"cbb": "model-board-" + ("blend" if blend else "raw")}.get(sport, f"{sport}-board-{'blend' if blend else 'raw'}")
    t = sb.get(board_id)
    if t and t.get("scored"):
        out.append(f"- Every game on the board: {t['scored']} scored, log loss {t['logLoss']} vs market {t['marketLogLoss']} "
                   f"(skill {t['skill']:+.4f})")
    return out or ["- No graded live games yet."]


def card(mid, c):
    blend = "blend" in mid
    L = [f"# {c['title']} (`{mid}`)", "", f"*{c['role'].capitalize()}, {c['sport'].upper()}. Card rebuilt {today_ct()}.*", "",
         "## What it does", c["what"], "", "## Data", c["data"], "", "## Method", c["method"], "",
         "## Bet rule (model-only track, never bet with money)", c["bet"], "",
         "## Test on unseen seasons", *backtest_lines(c["backtest"], blend), "",
         "## Live record", *live_lines(mid, c["sport"], blend), "",
         "## Limits", c["limits"], "", "## Promotion", PROMOTION, "",
         "## Files", *[f"- `{f}`" for f in c["files"]], "", "[All model cards](index.md)", ""]
    return "\n".join(L)


def main():
    os.makedirs(path("docs", "models"), exist_ok=True)
    for mid, c in CARDS.items():
        with open(path("docs", "models", f"{mid}.md"), "w") as fh:
            fh.write(card(mid, c))
    with open(path("docs", "models", "index.md"), "w") as fh:
        fh.write("# Model cards\n\nOne page per model: what it does, its data, how it was tested, its live record and its limits.\n\n"
                 "| Model | Sport | Role | Card |\n|---|---|---|---|\n")
        fh.writelines(f"| {c['title']} | {c['sport'].upper()} | {c['role']} | [{mid}]({mid}.md) |\n" for mid, c in CARDS.items())
        fh.write("\nRetired experiment: [vector model v1](../../experiments/vector_v1_results.md) (college basketball, no edge).\n")
    print(f"wrote {len(CARDS)} model cards")


if __name__ == "__main__":
    main()
