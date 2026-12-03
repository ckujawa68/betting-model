"""Nightly: build current-season college basketball ratings and fair lines.
Usage: python3 -I run_live.py <hoopR mbb dir (containing team_box/ and schedules/)> <prev season> <season> <asof YYYY-MM-DD> <out.json>
Season numbers are ESPN's (2027 = the 2026-27 season)."""
import sys,json,datetime as dt
sys.path.insert(0,__file__.rsplit('/',1)[0])
import cbbmodel as M, pandas as pd
M.HALF_LIFE=60.0; M.LAM=0.5; M.LAM_T=0.5
base,prev,season,asof,outp=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]),dt.date.fromisoformat(sys.argv[4]),sys.argv[5]
P=M.load_season(base,prev); G=M.load_season(base,season)
prior=M.season_end_prior(P,P['date'].max()+dt.timedelta(days=1))
cnt=pd.concat([P['home'],P['away']]).value_counts(); d1={t for t in cnt.index if cnt[t]>=15}
G=G[G['home'].isin(d1)&G['away'].isin(d1)].reset_index(drop=True)
m=M.fit(G,asof,prior)
names={}
for df in (P,G): names.update(dict(zip(df['home'],df['home_name']))); names.update(dict(zip(df['away'],df['away_name'])))
R=sorted([dict(teamId=int(t),team=str(names.get(t,t)),O=round(float(m['O'][i]),1),D=round(float(m['D'][i]),1),net=round(float(m['O'][i]+m['D'][i]),1)) for t,i in m['idx'].items() if t in d1],key=lambda r:-r['net'])
sc=pd.read_parquet(f'{base}/schedules/parquet/mbb_schedule_{season}.parquet'); sc['gd']=pd.to_datetime(sc['game_date']).dt.date
F=[]
for g in sc[(sc['gd']>=asof)&(sc['gd']<=asof+dt.timedelta(days=2))].itertuples(index=False):
    if g.home_id not in d1 or g.away_id not in d1: continue
    p=M.predict(m,g.home_id,g.away_id,bool(g.neutral_site))
    if p: F.append(dict(date=str(g.gd),gameId=int(g.game_id),home=str(g.home_location),away=str(g.away_location),neutral=bool(g.neutral_site),fairHomeSpread=round(float(-p[0]),1),fairTotal=round(float(p[1]),1)))
json.dump(dict(asof=str(asof),gamesUsed=int((G['date']<asof).sum()),hca=round(float(m['hca']),2),ratings=R,fair=F),open(outp,'w'))
print('games used',int((G['date']<asof).sum()),'teams',len(R),'fair lines',len(F)); print([(r['team'],r['net']) for r in R[:12]])
