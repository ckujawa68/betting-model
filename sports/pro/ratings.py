"""Margin ratings for pro leagues (NBA, NHL): one number per team plus home advantage, fitted by weighted
ridge regression on final margins, with recent games weighted more and last season's ratings (shrunk)
as the starting point.

  home margin = hca * (not neutral) + r_home - r_away + noise

Turned into prices with a normal spread of outcomes around the fair margin (sigma, fitted on past games):
  NBA: fair home spread = -predicted margin; P(home covers spread s) = Phi((margin + s) / sigma)
  NHL: P(home wins) = Phi(margin / sigma); ties do not exist in final scores (overtime and shootouts decide)
numpy is loaded only when a fit runs, so the pricing helpers work with the standard library alone.
"""
import math

DEFAULTS = {
    "nba": {"half_life": 60.0, "lam": 6.0, "prior_keep": 0.6, "hca0": 2.5, "lam_hca": 50.0},
    "nhl": {"half_life": 90.0, "lam": 60.0, "prior_keep": 0.5, "hca0": 0.2, "lam_hca": 500.0},
}


def fit(games, asof, prior=None, half_life=60.0, lam=6.0, prior_keep=0.6, hca0=2.5, lam_hca=50.0, teams=None):
    """games: iterable of (date, home, away, home_margin, neutral) with date < asof used.
    prior: {team: rating} from last season. Returns {'r': {team: rating}, 'hca': float, 'n': games used}."""
    import numpy as np
    g = [x for x in games if x[0] < asof]
    tset = set(teams or []) | {x[1] for x in g} | {x[2] for x in g} | set(prior or {})
    idx = {t: i for i, t in enumerate(sorted(tset))}
    n = len(idx)
    if n == 0:
        return {"r": {}, "hca": hca0, "n": 0}
    rows = len(g)
    X = np.zeros((rows, n + 1))
    y = np.zeros(rows)
    w = np.zeros(rows)
    for k, (d, h, a, m, neu) in enumerate(g):
        X[k, idx[h]] = 1.0
        X[k, idx[a]] = -1.0
        X[k, n] = 0.0 if neu else 1.0
        y[k] = m
        w[k] = 0.5 ** ((asof - d).days / half_life)
    b0 = np.zeros(n + 1)
    b0[n] = hca0
    if prior:
        for t, i in idx.items():
            b0[i] = prior.get(t, 0.0) * prior_keep
    P = np.full(n + 1, lam)
    P[n] = lam_hca
    A = (X * w[:, None]).T @ X + np.diag(P)
    b = (X * w[:, None]).T @ y + P * b0
    # ratings are only identified up to a constant: pin their mean to the prior's mean (0 by construction)
    A += np.outer(np.r_[np.ones(n), 0.0], np.r_[np.ones(n), 0.0]) * 1e-3
    sol = np.linalg.solve(A, b)
    r = {t: float(sol[i]) for t, i in idx.items()}
    mean = sum(r.values()) / n
    return {"r": {t: v - mean for t, v in r.items()}, "hca": float(sol[n]), "n": rows}


def margin(m, home, away, neutral=False):
    """Predicted home margin, or None when a team has no rating."""
    if home not in m["r"] or away not in m["r"]:
        return None
    return (0.0 if neutral else m["hca"]) + m["r"][home] - m["r"][away]


def phi(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def p_home_cover(pred_margin, home_spread, sigma):
    return phi((pred_margin + home_spread) / sigma)


def p_home_win(pred_margin, sigma):
    return phi(pred_margin / sigma)


def logit(p):
    p = min(1 - 1e-6, max(1e-6, p))
    return math.log(p / (1 - p))


def sigmoid(x):
    return 1.0 / (1.0 + math.exp(-x))


def blend_prob(p_model, q_market, w):
    """Market blend in log-odds: w on the model, 1 - w on the market's no-vig probability."""
    return sigmoid(w * logit(p_model) + (1 - w) * logit(q_market))
