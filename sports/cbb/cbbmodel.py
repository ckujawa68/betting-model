"""Christian's college basketball ratings model (adjusted efficiency, KenPom-style).
Inputs: sportsdataverse/hoopR-mbb-data team_box_<season>.parquet and mbb_schedule_<season>.parquet.
For each team: adjusted offense (O) and defense (D) in points per 100 possessions vs an average D1 team,
and tempo (T, possessions above average). Fitted by weighted ridge regression with:
 - home-court advantage (efficiency points per 100 for the home team at non-neutral sites),
 - recency weights (half-life HALF_LIFE days),
 - a preseason prior: last season's ratings regressed toward average (PRIOR_KEEP), with strength LAM.
Prediction for home team h vs away team a: ppp_h = mu + O_h - D_a + hca, ppp_a = mu + O_a - D_h - hca (hca=0 at neutral),
poss = tau + T_h + T_a, margin = (ppp_h - ppp_a) * poss/100, total = (ppp_h + ppp_a) * poss/100.
"""
import numpy as np, pandas as pd
from scipy.sparse import csr_matrix, vstack, identity
from scipy.sparse.linalg import lsqr
HALF_LIFE=45.0; LAM=8.0; PRIOR_KEEP=0.6; LAM_T=8.0

def load_season(base, season):
    tb=pd.read_parquet(f'{base}/team_box/parquet/team_box_{season}.parquet')
    sc=pd.read_parquet(f'{base}/schedules/parquet/mbb_schedule_{season}.parquet')[['game_id','neutral_site','status_type_completed']]
    tb=tb[tb['team_score'].notna()]
    tb['poss']=tb['field_goals_attempted']-tb['offensive_rebounds']+tb['turnovers'].fillna(tb['total_turnovers'])+0.475*tb['free_throws_attempted']
    h=tb[tb['team_home_away']=='home']; a=tb[tb['team_home_away']=='away']
    g=h.merge(a,on='game_id',suffixes=('_h','_a'))
    g=g.merge(sc,on='game_id',how='left')
    g=g[(g['status_type_completed']!=False)]
    out=pd.DataFrame({'game_id':g['game_id'],'date':pd.to_datetime(g['game_date_h']).dt.date,'home':g['team_id_h'],'away':g['team_id_a'],
        'home_name':g['team_location_h'],'away_name':g['team_location_a'],
        'neutral':g['neutral_site'].fillna(False).astype(bool),'hp':g['team_score_h'].astype(float),'ap':g['team_score_a'].astype(float),
        'poss':((g['poss_h']+g['poss_a'])/2).astype(float)})
    out=out[(out['poss']>40)&(out['poss']<110)]
    return out.sort_values('date').reset_index(drop=True)

def fit(games, asof, prior=None):
    """games: rows with date < asof. prior: dict team->(O,D,T) means. Returns ratings dict and globals."""
    g=games[games['date']<asof]
    teams=sorted(set(g['home'])|set(g['away'])|(set(prior) if prior else set()))
    idx={t:i for i,t in enumerate(teams)}; n=len(teams)
    if len(g)==0:
        return dict(idx=idx,O=np.array([prior[t][0] for t in teams]) if prior else np.zeros(n),D=np.array([prior[t][1] for t in teams]) if prior else np.zeros(n),T=np.array([prior[t][2] for t in teams]) if prior else np.zeros(n),mu=103.0,hca=3.0,tau=68.0)
    days=np.array([(asof-d).days for d in g['date']],float); w=0.5**(days/HALF_LIFE)
    # efficiency rows: two per game. columns: O(0..n-1), D(n..2n-1), mu(2n), hca(2n+1)
    rows=[];cols=[];vals=[];y=[];ww=[];r=0
    for (hh,aa,neu,hp,ap,ps),wi in zip(g[['home','away','neutral','hp','ap','poss']].itertuples(index=False),w):
        s=0 if neu else 1
        for off,de,pts,sg in ((hh,aa,hp,s),(aa,hh,ap,-s)):
            rows+= [r,r,r]; cols+= [idx[off], n+idx[de], 2*n]; vals+= [1.0,-1.0,1.0]
            if sg: rows.append(r); cols.append(2*n+1); vals.append(float(sg))
            y.append(pts/ps*100); ww.append(wi); r+=1
    X=csr_matrix((vals,(rows,cols)),shape=(r,2*n+2)); sw=np.sqrt(np.array(ww))
    Xw=X.multiply(sw[:,None]).tocsr(); yw=np.array(y)*sw
    b0=np.zeros(2*n+2); b0[2*n]=103.0; b0[2*n+1]=3.0
    if prior:
        for t,i in idx.items():
            if t in prior: b0[i]=prior[t][0]*PRIOR_KEEP; b0[n+i]=prior[t][1]*PRIOR_KEEP
    P=identity(2*n+2,format='csr')*np.sqrt(LAM); P=P.tolil(); P[2*n,2*n]=0.001; P[2*n+1,2*n+1]=0.3; P=P.tocsr()
    A=vstack([Xw,P]); bb=np.concatenate([yw,P.dot(b0)])
    sol=lsqr(A,bb,atol=1e-8,btol=1e-8,iter_lim=3000)[0]
    O=sol[:n];D=sol[n:2*n];mu=sol[2*n];hca=sol[2*n+1]
    # tempo: poss = tau + T_h + T_a
    rows=[];cols=[];vals=[];y=[]
    for k,(hh,aa,ps) in enumerate(g[['home','away','poss']].itertuples(index=False)):
        rows+=[k,k,k];cols+=[idx[hh],idx[aa],n];vals+=[1,1,1];y.append(ps)
    swg=np.sqrt(w); X=csr_matrix((vals,(rows,cols)),shape=(len(g),n+1)); Xw=X.multiply(swg[:,None]).tocsr(); yw=np.array(y)*swg
    t0=np.zeros(n+1); t0[n]=68.0
    if prior:
        for t,i in idx.items():
            if t in prior: t0[i]=prior[t][2]*PRIOR_KEEP
    P=identity(n+1,format='csr')*np.sqrt(LAM_T); P=P.tolil(); P[n,n]=0.001; P=P.tocsr()
    solt=lsqr(vstack([Xw,P]),np.concatenate([yw,P.dot(t0)]),atol=1e-8,btol=1e-8,iter_lim=3000)[0]
    return dict(idx=idx,O=O,D=D,T=solt[:n],mu=mu,hca=hca,tau=solt[n])

def predict(m, home, away, neutral):
    i=m['idx'].get(home); j=m['idx'].get(away)
    if i is None or j is None: return None
    h=0 if neutral else m['hca']
    ph=m['mu']+m['O'][i]-m['D'][j]+h; pa=m['mu']+m['O'][j]-m['D'][i]-h
    ps=m['tau']+m['T'][i]+m['T'][j]
    return (ph-pa)*ps/100, (ph+pa)*ps/100

def season_end_prior(games, end_date):
    m=fit(games, end_date)
    return {t:(m['O'][i],m['D'][i],m['T'][i]) for t,i in m['idx'].items()}
