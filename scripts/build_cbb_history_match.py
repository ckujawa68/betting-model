import sys, re, json, difflib
import pandas as pd
ps_csv, sched_dir, out = sys.argv[1], sys.argv[2], sys.argv[3]
def norm(s):
    s = str(s).lower().replace('&', ' and ').replace('saint ', 'st ').replace('state', 'st').replace('univ.', '').replace('university', '')
    s = re.sub(r'[^a-z0-9 ]', ' ', s)
    s = re.sub(r'\bst\b\.?', 'st', s)
    return ' '.join(s.split())
cov = pd.read_csv(ps_csv)
cov = cov[(cov.game_date >= '2022-11-01') & (cov.game_date <= '2024-04-10')].copy()
rows = []
for yr in (2023, 2024):
    s = pd.read_parquet(f'{sched_dir}/mbb_schedule_{yr}.parquet')
    s = s[s.status_type_completed == True]
    for r in s.itertuples():
        rows.append(dict(season=yr, utc=r.date, gd=str(r.game_date)[:10], neutral=bool(r.neutral_site),
            h=r.home_location, a=r.away_location, hs=int(r.home_score), as_=int(r.away_score),
            hn=[norm(r.home_location), norm(r.home_short_display_name), norm(r.home_abbreviation)],
            an=[norm(r.away_location), norm(r.away_short_display_name), norm(r.away_abbreviation)]))
by_date = {}
for e in rows:
    by_date.setdefault(e['gd'], []).append(e)
def sim(x, cands):
    x = norm(x)
    return max(difflib.SequenceMatcher(None, x, c).ratio() for c in cands)
out_rows, miss = [], 0
for r in cov.itertuples():
    d = r.game_date
    nd = (pd.Timestamp(d) + pd.Timedelta(days=1)).strftime('%Y-%m-%d')
    pd_ = (pd.Timestamp(d) - pd.Timedelta(days=1)).strftime('%Y-%m-%d')
    best, bs = None, 0
    for e in by_date.get(d, []) + by_date.get(nd, []) + by_date.get(pd_, []):
        sc = min(sim(r.home_team, e['hn']), sim(r.away_team, e['an']))
        if sc > bs: best, bs = e, sc
    if best is None or bs < 0.72 or pd.isna(r.spread):
        miss += 1; continue
    out_rows.append(dict(d=best['gd'], s=best['season'], h=best['h'], a=best['a'], sp=float(r.spread),
                         m=best['hs'] - best['as_'], n=int(best['neutral'])))
df = pd.DataFrame(out_rows).drop_duplicates(subset=['d', 'h', 'a'])
print('matched', len(df), 'missed', miss)
df.to_json(out, orient='records')
