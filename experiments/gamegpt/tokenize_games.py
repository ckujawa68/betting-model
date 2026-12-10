"""GameGPT v0 tokenizer: college basketball play-by-play -> event sentences.
Usage: python3 tokenize_games.py <pbp parquet dir> <out dir>
"""
import sys, os, json, glob
import numpy as np, pandas as pd

SRC, OUT = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)
SPECIAL = ["<pad>", "<bos>", "<eos>", "<end_period>"]
CLOCK = [f"<min{m}>" for m in range(50)]
EV = ["RIM_MAKE", "RIM_MISS", "MID_MAKE", "MID_MISS", "THREE_MAKE", "THREE_MISS", "FT_MAKE", "FT_MISS",
      "OREB", "DREB", "TOV", "STL", "BLK", "FOUL", "TECH"]
EVENTS = [f"{s}_{e}" for s in ("H", "A") for e in EV]
POINTS = {"RIM_MAKE": 2, "MID_MAKE": 2, "THREE_MAKE": 3, "FT_MAKE": 1}
cols = ["game_id", "game_play_number", "sequence_number", "type_text", "scoring_play", "points_attempted", "text", "team_id",
        "home_team_id", "away_team_id", "home_team_name", "away_team_name", "period_number", "start_period_seconds_remaining",
        "home_score", "away_score", "game_date", "season"]
frames = [pd.read_parquet(f, columns=cols) for f in sorted(glob.glob(os.path.join(SRC, "play_by_play_*.parquet")))]
p = pd.concat(frames, ignore_index=True)
p["sequence_number"] = pd.to_numeric(p["sequence_number"], errors="coerce")
p = p.sort_values(["game_id", "game_play_number"], kind="stable")

# team vocabulary: teams with 10+ games; the rest share <team_other>
gc = pd.concat([p.groupby("game_id").home_team_id.first(), p.groupby("game_id").away_team_id.first()]).value_counts()
teams = sorted(int(t) for t, n in gc.items() if n >= 10)
TEAMS = [f"<team_{t}>" for t in teams] + ["<team_other>"]
vocab = SPECIAL + CLOCK + EVENTS + TEAMS
idx = {t: i for i, t in enumerate(vocab)}
tname = {}

def team_tok(t):
    return idx.get(f"<team_{int(t)}>", idx["<team_other>"])

def shot_kind(r):
    pa = r.points_attempted
    if r.type_text in ("LayUpShot", "DunkShot", "TipShot"):
        return "RIM"
    if pa == 3 or (pa == 0 and "three point" in str(r.text)):
        return "THREE"
    return "MID"

seqs, meta = [], []
for gid, g in p.groupby("game_id", sort=False):
    r0 = g.iloc[0]
    h, a = r0.home_team_id, r0.away_team_id
    tname[int(h)] = r0.home_team_name; tname[int(a)] = r0.away_team_name
    toks = [idx["<bos>"], team_tok(h), team_tok(a)]
    minute = -1; hs = as_ = 0; ended = False
    for r in g.itertuples(index=False):
        per = int(r.period_number or 1); rem = r.start_period_seconds_remaining
        if pd.notna(rem):
            el = (per - 1) * 1200 + (1200 - rem) if per <= 2 else 2400 + (per - 3) * 300 + (300 - rem)
            m = int(min(49, max(0, el // 60)))
            while minute < m:
                minute += 1; toks.append(idx[f"<min{minute}>"])
        tt = r.type_text
        if tt == "End Period":
            toks.append(idx["<end_period>"]); continue
        if tt == "End Game":
            ended = True; break
        if pd.isna(r.team_id):
            continue
        side = "H" if r.team_id == h else ("A" if r.team_id == a else None)
        if side is None:
            continue
        ev = None
        if tt in ("JumpShot", "LayUpShot", "DunkShot", "TipShot", "Shot"):
            ev = shot_kind(r) + ("_MAKE" if r.scoring_play else "_MISS")
        elif tt == "MadeFreeThrow":
            ev = "FT_MAKE" if r.scoring_play else "FT_MISS"
        elif tt == "Offensive Rebound": ev = "OREB"
        elif tt == "Defensive Rebound": ev = "DREB"
        elif "Turnover" in tt: ev = "TOV"
        elif tt == "Steal": ev = "STL"
        elif tt == "Block Shot": ev = "BLK"
        elif tt == "PersonalFoul": ev = "FOUL"
        elif tt == "Technical Foul": ev = "TECH"
        if ev:
            toks.append(idx[f"{side}_{ev}"])
            if ev in POINTS:
                if side == "H": hs += POINTS[ev]
                else: as_ += POINTS[ev]
    toks.append(idx["<eos>"])
    last = g.iloc[-1]
    ok = abs(hs - last.home_score) <= 2 and abs(as_ - last.away_score) <= 2  # tokens must reproduce the real score
    if ok and len(toks) <= 768:
        seqs.append(np.array(toks, np.int16))
        meta.append({"game_id": int(gid), "date": str(last.game_date)[:10], "season": int(last.season), "home": int(h), "away": int(a),
                     "home_score": int(last.home_score), "away_score": int(last.away_score), "len": len(toks)})
np.save(os.path.join(OUT, "tokens.npy"), np.array(seqs, dtype=object), allow_pickle=True)
json.dump({"vocab": vocab, "points": POINTS, "teamNames": {str(k): v for k, v in tname.items()}}, open(os.path.join(OUT, "vocab.json"), "w"))
pd.DataFrame(meta).to_csv(os.path.join(OUT, "games.csv"), index=False)
print("games kept", len(seqs), "of", p.game_id.nunique(), "| vocab", len(vocab), "| teams", len(TEAMS), "| mean len", round(np.mean([len(s) for s in seqs]), 1))
