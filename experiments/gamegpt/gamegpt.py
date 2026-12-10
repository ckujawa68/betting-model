"""GameGPT v0: a small decoder-only transformer that writes college basketball games event by event (JAX).

train:  python3 gamegpt.py train <tok dir> <ckpt dir> <seconds>     (resumes from the checkpoint; stops after <seconds>)
eval :  python3 gamegpt.py sim   <tok dir> <ckpt dir> <n games> <sims per game> <out json>
Held out from training: 2025-26 games played on or after 2026-02-15.
"""
import sys, os, json, time, math, pickle
import numpy as np, pandas as pd
import jax, jax.numpy as jnp, optax

CFG = dict(d=128, L=4, H=4, ff=512, T=768, lr=2e-3, warm=200, batch=24, wd=0.05, seed=0)
HOLDOUT = "2026-02-15"


def load(tok):
    seqs = np.load(os.path.join(tok, "tokens.npy"), allow_pickle=True)
    meta = pd.read_csv(os.path.join(tok, "games.csv"))
    voc = json.load(open(os.path.join(tok, "vocab.json")))
    return seqs, meta, voc


def init(key, V):
    d, L, ff, T = CFG["d"], CFG["L"], CFG["ff"], CFG["T"]
    ks = iter(jax.random.split(key, 4 + 6 * L))
    n = lambda shape, s=0.02: jax.random.normal(next(ks), shape) * s
    blocks = []
    for _ in range(L):
        blocks.append(dict(g1=jnp.ones(d), b1=jnp.zeros(d), wqkv=n((d, 3 * d)), wo=n((d, d), 0.02 / math.sqrt(2 * L)),
                           g2=jnp.ones(d), b2=jnp.zeros(d), w1=n((d, ff)), c1=jnp.zeros(ff), w2=n((ff, d), 0.02 / math.sqrt(2 * L)), c2=jnp.zeros(d)))
    return dict(tok=n((V, d)), pos=n((T, d), 0.01), blocks=blocks, gf=jnp.ones(d), bf=jnp.zeros(d))


def ln(x, g, b):
    m = x.mean(-1, keepdims=True); v = ((x - m) ** 2).mean(-1, keepdims=True)
    return (x - m) / jnp.sqrt(v + 1e-5) * g + b


def forward(P, x):
    B, T = x.shape; d, H = CFG["d"], CFG["H"]; hd = d // H
    h = P["tok"][x] + P["pos"][:T]
    mask = jnp.tril(jnp.ones((T, T), bool))
    for blk in P["blocks"]:
        q, k, v = jnp.split(ln(h, blk["g1"], blk["b1"]) @ blk["wqkv"], 3, -1)
        q, k, v = [t.reshape(B, T, H, hd).transpose(0, 2, 1, 3) for t in (q, k, v)]
        att = jnp.where(mask, (q @ k.transpose(0, 1, 3, 2)) / math.sqrt(hd), -1e9)
        o = (jax.nn.softmax(att, -1) @ v).transpose(0, 2, 1, 3).reshape(B, T, d)
        h = h + o @ blk["wo"]
        u = ln(h, blk["g2"], blk["b2"])
        h = h + jax.nn.gelu(u @ blk["w1"] + blk["c1"]) @ blk["w2"] + blk["c2"]
    return ln(h, P["gf"], P["bf"]) @ P["tok"].T


def loss_fn(P, x):
    logits = forward(P, x[:, :-1]); y = x[:, 1:]
    m = (y != 0).astype(jnp.float32)
    lp = jax.nn.log_softmax(logits, -1)
    nll = -jnp.take_along_axis(lp, y[..., None], -1)[..., 0]
    return (nll * m).sum() / m.sum()


def batches(seqs, idx, rng):
    idx = idx[rng.permutation(len(idx))]
    lens = np.array([len(seqs[i]) for i in idx])
    # bucket by length so padding stays small
    order = idx[np.argsort(lens + rng.uniform(0, 40, len(lens)))]
    bs = CFG["batch"]
    chunks = [order[i:i + bs] for i in range(0, len(order), bs)]
    rng.shuffle(chunks)
    for c in chunks:
        Tm = int(math.ceil(max(len(seqs[i]) for i in c) / 64) * 64)
        x = np.zeros((len(c), min(Tm, CFG["T"])), np.int32)
        for j, i in enumerate(c):
            s = seqs[i][:CFG["T"]]; x[j, :len(s)] = s
        yield x


def train(tok, ck, seconds):
    seqs, meta, voc = load(tok)
    V = len(voc["vocab"])
    tr = np.where(~((meta.season == 2026) & (meta.date >= HOLDOUT)))[0]
    va = np.where((meta.season == 2026) & (meta.date >= HOLDOUT))[0]
    os.makedirs(ck, exist_ok=True); path = os.path.join(ck, "state.pkl")
    sched = optax.warmup_cosine_decay_schedule(0, CFG["lr"], CFG["warm"], 1500, CFG["lr"] * 0.1)
    opt = optax.chain(optax.clip_by_global_norm(1.0), optax.adamw(sched, weight_decay=CFG["wd"]))
    if os.path.exists(path):
        st = pickle.load(open(path, "rb")); P, O, step, ep, log = st["P"], st["O"], st["step"], st["epoch"], st["log"]
    else:
        P = init(jax.random.PRNGKey(CFG["seed"]), V); O = opt.init(P); step, ep, log = 0, 0, []

    @jax.jit
    def upd(P, O, x):
        l, g = jax.value_and_grad(loss_fn)(P, x)
        u, O = opt.update(g, O, P)
        return optax.apply_updates(P, u), O, l

    evl = jax.jit(loss_fn)
    t0 = time.time(); rng = np.random.default_rng(1000 + ep); run = []
    def save():
        pickle.dump({"P": jax.device_get(P), "O": jax.device_get(O), "step": step, "epoch": ep, "log": log, "cfg": CFG}, open(path, "wb"))
    while time.time() - t0 < seconds:
        for x in batches(seqs, tr, rng):
            P, O, l = upd(P, O, jnp.asarray(x)); step += 1; run.append(float(l))
            if step % 50 == 0:
                log.append({"step": step, "epoch": ep, "train": float(np.mean(run[-50:])), "t": round(time.time() - t0)})
                print(log[-1], flush=True)
            if step % 200 == 0:
                vl = [float(evl(P, jnp.asarray(xv))) for xv, _ in zip(batches(seqs, va, np.random.default_rng(7)), range(12))]
                log[-1]["val"] = float(np.mean(vl)); print("val", log[-1]["val"], flush=True); save()
            if time.time() - t0 > seconds:
                break
        else:
            ep += 1; rng = np.random.default_rng(1000 + ep)
    save(); print("saved at step", step, "epoch", ep)


def sim(tok, ck, ngames, nsims, out):
    seqs, meta, voc = load(tok); vocab = voc["vocab"]; V = len(vocab)
    st = pickle.load(open(os.path.join(ck, "state.pkl"), "rb")); P = jax.tree_util.tree_map(jnp.asarray, st["P"])
    d, L, H, T = CFG["d"], CFG["L"], CFG["H"], CFG["T"]; hd = d // H
    start = int(os.environ.get("SIM_START", "0"))
    va = meta[(meta.season == 2026) & (meta.date >= HOLDOUT)].sort_values("game_id").iloc[start:start + ngames]
    pts = np.zeros(V); side = np.zeros(V)
    for i, t in enumerate(vocab):
        for k, v in voc["points"].items():
            if t.endswith("_" + k):
                pts[i] = v; side[i] = 1 if t.startswith("H_") else -1
    eos = vocab.index("<eos>")
    prefixes = np.repeat(np.stack([seqs[i][:3] for i in va.index]), nsims, axis=0).astype(np.int32)
    B = len(prefixes)

    def step_fn(P, tokn, pos, ck_, cv_, key):
        h = P["tok"][tokn] + P["pos"][pos]
        for li, blk in enumerate(P["blocks"]):
            q, k, v = jnp.split(ln(h, blk["g1"], blk["b1"]) @ blk["wqkv"], 3, -1)
            q, k, v = [t.reshape(B, H, hd) for t in (q, k, v)]
            ck_ = jax.lax.dynamic_update_slice(ck_, k[None, :, :, None, :], (li, 0, 0, pos, 0))
            cv_ = jax.lax.dynamic_update_slice(cv_, v[None, :, :, None, :], (li, 0, 0, pos, 0))
            att = jnp.einsum("bhd,bhtd->bht", q, ck_[li]) / math.sqrt(hd)
            att = jnp.where(jnp.arange(T)[None, None, :] <= pos, att, -1e9)
            o = jnp.einsum("bht,bhtd->bhd", jax.nn.softmax(att, -1), cv_[li]).reshape(B, d)
            h = h + o @ blk["wo"]; u = ln(h, blk["g2"], blk["b2"])
            h = h + jax.nn.gelu(u @ blk["w1"] + blk["c1"]) @ blk["w2"] + blk["c2"]
        logits = ln(h, P["gf"], P["bf"]) @ P["tok"].T
        nxt = jax.random.categorical(key, logits, -1)
        return nxt, ck_, cv_

    step_j = jax.jit(step_fn, donate_argnums=(3, 4))
    ckc = jnp.zeros((L, B, H, T, hd)); cvc = jnp.zeros((L, B, H, T, hd))
    key = jax.random.PRNGKey(42)
    toks = np.zeros((B, T), np.int32); toks[:, :3] = prefixes
    done = np.zeros(B, bool); hpts = np.zeros(B); apts = np.zeros(B); nev = np.zeros(B)
    t0 = time.time()
    for pos in range(T - 1):
        key, sk = jax.random.split(key)
        cur = jnp.asarray(toks[:, pos])
        nxt, ckc, cvc = step_j(P, cur, jnp.int32(pos), ckc, cvc, sk)
        if pos + 1 < 3:
            continue  # still feeding the prefix
        nxt = np.array(nxt); nxt[done] = 0; toks[:, pos + 1] = nxt
        live = ~done
        hpts[live] += np.where(side[nxt[live]] > 0, pts[nxt[live]], 0); apts[live] += np.where(side[nxt[live]] < 0, pts[nxt[live]], 0)
        nev[live] += 1
        done |= nxt == eos
        if done.all():
            break
    out_rows = []
    for gi, (ix, r) in enumerate(va.iterrows()):
        sl = slice(gi * nsims, (gi + 1) * nsims)
        m = hpts[sl] - apts[sl]; t = hpts[sl] + apts[sl]
        out_rows.append({"game_id": int(r.game_id), "date": r.date, "home": int(r.home), "away": int(r.away),
                         "actual_margin": int(r.home_score - r.away_score), "actual_total": int(r.home_score + r.away_score),
                         "sim_margin_mean": round(float(m.mean()), 2), "sim_margin_sd": round(float(m.std()), 2),
                         "sim_home_win": round(float((m > 0).mean() + 0.5 * (m == 0).mean()), 3),
                         "sim_total_mean": round(float(t.mean()), 2), "sim_total_sd": round(float(t.std()), 2),
                         "sim_margins": m.astype(int).tolist(), "finished": float(done[sl].mean())})
    json.dump({"games": out_rows, "secs": round(time.time() - t0), "step": st["step"]}, open(out, "w"))
    print("simulated", len(out_rows), "games x", nsims, "in", round(time.time() - t0), "s; finished", round(float(done.mean()), 3))


if __name__ == "__main__":
    if sys.argv[1] == "train":
        train(sys.argv[2], sys.argv[3], float(sys.argv[4]))
    else:
        sim(sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5]), sys.argv[6])
