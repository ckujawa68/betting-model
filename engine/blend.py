"""Market blend and probability scoring. Standard library only (used by the engine, the scoreboard,
the experiments and the tests).

The blended fair line shrinks the ratings model toward the market:
    blended fair home spread = w * model fair + (1 - w) * posted home spread
so the blended edge (posted - blended fair) is simply w * the raw edge.
The probability that the home team covers the posted spread is Phi(edge / sigma), where sigma is the
spread of final margins around the fair line (about 11 points in college basketball).
"""
import math

# Per-sport spread of final margins around a fair line (points). Used to turn point edges and
# CLV in points into probabilities. College basketball is fitted in experiments/blend_v1.py;
# the others are rough published figures and only matter for CLV-in-probability.
SIGMA = {"cbb": 11.0, "nba": 12.0, "nfl": 13.5, "cfb": 15.5, "nhl": 2.3, "soccer": 1.7}


def phi(x):
    """Standard normal CDF."""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _seq(x):
    return x if hasattr(x, "__len__") and not isinstance(x, str) else None


def cover_prob(edge, sigma):
    """P(our side covers) for a point edge (+ = in our favour). Scalars or equal-length sequences."""
    if _seq(edge) is None:
        return phi(float(edge) / float(sigma))
    sig = sigma if _seq(sigma) is not None else [sigma] * len(edge)
    return [phi(float(e) / float(s)) for e, s in zip(edge, sig)]


def blend_fair(model_fair, posted, w):
    """Blended fair home spread."""
    return round(w * model_fair + (1.0 - w) * posted, 2)


def choose_weight(fair, line, margin):
    """Least-squares weight on the model, clipped to [0, 1], and the leftover sigma.
    fair, line: home spreads (model fair, posted); margin: home score minus away score.
    Home margin predicted = -(line - w * (line - fair)), so with r = margin + line and x = line - fair,
    w = sum(r x) / sum(x x)."""
    r = [float(m) + float(l) for m, l in zip(margin, line)]
    x = [float(l) - float(f) for f, l in zip(fair, line)]
    sxx = sum(v * v for v in x)
    w = sum(a * b for a, b in zip(r, x)) / sxx if sxx > 0 else 0.0
    w = min(1.0, max(0.0, w))
    n = max(1, len(r))
    sigma = math.sqrt(sum((a - w * b) ** 2 for a, b in zip(r, x)) / n)
    return w, sigma


def grid_mse(fair, line, margin, step=0.05):
    """Mean squared error of the home margin for weights 0, step, ..., 1 (for the results write-up)."""
    r = [float(m) + float(l) for m, l in zip(margin, line)]
    x = [float(l) - float(f) for f, l in zip(fair, line)]
    n = max(1, len(r))
    out = []
    k = int(round(1 / step))
    for i in range(k + 1):
        w = i * step
        out.append({"w": round(w, 2), "mse": round(sum((a - w * b) ** 2 for a, b in zip(r, x)) / n, 2)})
    return out


def log_loss(y, p, eps=1e-6):
    """Mean log loss of probabilities p for 0/1 outcomes y (natural log; a coin flip scores 0.6931)."""
    tot, n = 0.0, 0
    for yi, pi in zip(y, p):
        pi = min(1 - eps, max(eps, float(pi)))
        tot += -(math.log(pi) if yi else math.log(1 - pi))
        n += 1
    return tot / n if n else None


def brier(y, p):
    n = 0
    tot = 0.0
    for yi, pi in zip(y, p):
        tot += (float(pi) - (1.0 if yi else 0.0)) ** 2
        n += 1
    return tot / n if n else None


def no_vig(price_a, price_b):
    """No-vig probability of side A from two American prices (proportional method)."""
    from common import implied
    a, b = implied(price_a), implied(price_b)
    return a / (a + b)
