"""Train an EASE item-item model on MovieLens 32M and export it as a small SQLite file.

EASE ("Embarrassingly Shallow Autoencoders", Harald Steck, WWW 2019) learns one
item-item weight matrix B in closed form:

    X  = implicit user x item matrix (1 where the user rated the film >= 3.5)
    G  = X^T X + lambda * I
    P  = G^-1
    B  = P / -diag(P)   (column-wise), with diag(B) = 0

A user's score for film j is sum over liked films i of B[i, j], so B[i, j] reads as
"liking i raises the score of j".

What the script does
  1. Reads ratings.csv / links.csv / movies.csv from the MovieLens 32M folder.
  2. Keeps the top --items films (that have a TMDB id) by rating count, and users
     with >= 5 likes among them.
  3. Holds out --test-users users (never used for training) and --val-users users
     for tuning lambda (strong generalisation). For each held-out user 20 % of the
     likes are hidden and predicted from the other 80 %.
  4. Tunes lambda on the validation users, refits on train + validation users, and
     reports Recall@20, Recall@50 and NDCG@100 on the test users next to two
     baselines: global popularity and item-item cosine KNN. Also reports the
     exported (pruned) model so you know what the app would actually get.
  5. Exports table sim(src, dst, w) keyed by TMDB movie ids: per src its top
     --topk positive weights and --neg most negative weights, scaled so the
     largest weight is 1.0, plus a meta table.

Recall@k is hits / min(k, number of hidden likes), as in Liang et al. 2018.

--hybrid trains Collective EASE with side information instead (Jeunen, Van Balen &
Goethals 2020, "Closed-Form Models for Collaborative Filtering with Side-Information"):
G = X^T X + alpha * T^T T, where T holds idf-weighted TMDB tags per film (genres,
keywords, original language, director, top 4 cast). The item set gains up to
20 pages x 8 Indian languages of TMDB "discover" films that MovieLens barely covers;
they have no ratings and get weights through their tags alone. It needs the app's
TMDB client (repo root on sys.path, a TMDB key in .env or the app's settings) and
reports an extra cold-start test (500 MovieLens films with every rating removed).

Usage
    python tools/train_ease.py --data <ml-32m dir> --out model/ease-ml32m.sqlite
    python tools/train_ease.py --data <ml-32m dir> --out model/ease-hybrid.sqlite --hybrid
    (optional: --dump-split split.npz to save the test split for other evaluations)

Needs numpy, scipy and pandas. Memory is dominated by two dense float32
items x items matrices (12,000 items ~ 0.6 GB each).

Data: F. Maxwell Harper and Joseph A. Konstan. 2015. The MovieLens Datasets:
History and Context. ACM Transactions on Interactive Intelligent Systems (TiiS)
5, 4, Article 19 (December 2015). https://doi.org/10.1145/2827872
MovieLens data is provided by GroupLens Research under its own licence (no
redistribution of the raw data; cite the paper above).
"""
import argparse
import datetime
import json
import os
import re
import sqlite3
import sys
import time

import numpy as np
import pandas as pd
import scipy.sparse as sp
from scipy.linalg import blas, lapack

CITATION = ("F. Maxwell Harper and Joseph A. Konstan. 2015. The MovieLens Datasets: History and Context. "
            "ACM Transactions on Interactive Intelligent Systems (TiiS) 5, 4, Article 19. https://doi.org/10.1145/2827872")
T0 = time.time()


def log(*a):
    print(f"[{time.time() - T0:7.1f}s]", *a, flush=True)


def peak_mem_gb():
    """Peak resident memory of this process, in GB (best effort)."""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            c = PMC()
            c.cb = ctypes.sizeof(PMC)
            k32 = ctypes.WinDLL("kernel32")
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            k32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
            k32.K32GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
            return c.PeakWorkingSetSize / 1e9
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6
    except Exception:
        return float("nan")


# ---------------------------------------------------------------- data

def load(data_dir, n_items, min_likes, like_at):
    log("reading ratings.csv ...")
    r = pd.read_csv(os.path.join(data_dir, "ratings.csv"), usecols=[0, 1, 2],
                    dtype={"userId": np.int32, "movieId": np.int32, "rating": np.float32}, engine="c")
    log(f"{len(r):,} ratings, {r.userId.nunique():,} users, {r.movieId.nunique():,} films")
    links = pd.read_csv(os.path.join(data_dir, "links.csv"), dtype={"imdbId": str})
    links = links.dropna(subset=["tmdbId"])
    links["tmdbId"] = links.tmdbId.astype(np.int64)
    links = links[links.tmdbId > 0].drop_duplicates("tmdbId")
    movies = pd.read_csv(os.path.join(data_dir, "movies.csv"))

    counts = r.movieId.value_counts()
    counts = counts[counts.index.isin(links.movieId)]
    items = counts.index[:n_items].to_numpy()
    log(f"item set: top {len(items):,} films by rating count (min {counts.iloc[len(items) - 1]:,} ratings)")

    likes = r[(r.rating >= like_at) & r.movieId.isin(items)][["userId", "movieId"]]
    del r
    per_user = likes.userId.value_counts()
    users = np.sort(per_user.index[per_user >= min_likes].to_numpy())
    likes = likes[likes.userId.isin(users)]
    col = pd.Series(np.arange(len(items), dtype=np.int32), index=items)
    row = pd.Series(np.arange(len(users), dtype=np.int32), index=users)
    X = sp.csr_matrix((np.ones(len(likes), dtype=np.float32),
                       (row[likes.userId].to_numpy(), col[likes.movieId].to_numpy())),
                      shape=(len(users), len(items)))
    X.sum_duplicates()
    X.data[:] = 1.0
    log(f"like matrix: {X.shape[0]:,} users x {X.shape[1]:,} films, {X.nnz:,} likes (rating >= {like_at})")
    tmdb = links.set_index("movieId").tmdbId[items].to_numpy()
    titles = movies.set_index("movieId").title.reindex(items).fillna("").to_numpy()
    return X, items, tmdb, titles


def holdout(X, rows, frac, rng):
    """Split each user's likes into visible (1-frac) and hidden (frac)."""
    sub = X[rows].tocsr()
    vis_r, vis_c, hid = [], [], []
    for u in range(sub.shape[0]):
        cols = sub.indices[sub.indptr[u]:sub.indptr[u + 1]].copy()
        rng.shuffle(cols)
        k = max(1, int(round(frac * len(cols))))
        hid.append(np.sort(cols[:k]))
        vis_c.append(cols[k:])
        vis_r.append(np.full(len(cols) - k, u, dtype=np.int32))
    vis_c = np.concatenate(vis_c)
    V = sp.csr_matrix((np.ones(len(vis_c), dtype=np.float32), (np.concatenate(vis_r), vis_c)), shape=sub.shape)
    return V, hid


# ---------------------------------------------------------------- model

def gram(X, chunk=2000):
    n = X.shape[1]
    G = np.zeros((n, n), dtype=np.float32, order="F")
    for s in range(0, X.shape[0], chunk):
        D = X[s:s + chunk].toarray()
        G = blas.sgemm(1.0, D, D, beta=1.0, c=G, trans_a=True, overwrite_c=1)   # G += D^T D, in place
        if (s // chunk) % 25 == 0:
            log(f"  gram: {min(s + chunk, X.shape[0]):,}/{X.shape[0]:,} users")
    return G


def ease_inplace(G, lam):
    """Turn G (Fortran float32, overwritten) into the EASE matrix B, in place."""
    n = G.shape[0]
    G[np.diag_indices(n)] += lam
    c, info = lapack.spotrf(G, lower=0, overwrite_a=1, clean=0)
    assert info == 0 and np.shares_memory(c, G), f"cholesky failed ({info})"
    P, info = lapack.spotri(G, lower=0, overwrite_c=1)
    assert info == 0 and np.shares_memory(P, G), f"inverse failed ({info})"
    blk = 1000   # copy the upper triangle into the lower one, block by block
    for r0 in range(0, n, blk):
        r1 = min(n, r0 + blk)
        G[r0:r1, :r0] = G[:r0, r0:r1].T
        d = G[r0:r1, r0:r1]
        G[r0:r1, r0:r1] = np.triu(d) + np.triu(d, 1).T
    diag = np.diag(G).copy()
    G /= -diag[None, :]
    G[np.diag_indices(n)] = 0.0
    return G


def cosine_inplace(G):
    d = np.sqrt(np.maximum(np.diag(G), 1e-9)).astype(np.float32)
    G /= d[:, None]
    G /= d[None, :]
    G[np.diag_indices(G.shape[0])] = 0.0
    return G


def prune(B, topk, neg):
    """Keep per src (row) its topk largest positive and neg most negative weights."""
    n = B.shape[0]
    rows, cols, vals = [], [], []
    for r0 in range(0, n, 1000):
        blk = np.ascontiguousarray(B[r0:r0 + 1000])
        top = np.argpartition(-blk, topk, axis=1)[:, :topk]
        tv = np.take_along_axis(blk, top, axis=1)
        keep = tv > 0
        rr = np.repeat(np.arange(r0, r0 + len(blk)), topk).reshape(-1, topk)
        rows.append(rr[keep]); cols.append(top[keep]); vals.append(tv[keep])
        if neg:
            bot = np.argpartition(blk, neg, axis=1)[:, :neg]
            bv = np.take_along_axis(blk, bot, axis=1)
            keep = bv < 0
            rr = np.repeat(np.arange(r0, r0 + len(blk)), neg).reshape(-1, neg)
            rows.append(rr[keep]); cols.append(bot[keep]); vals.append(bv[keep])
    return sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=B.shape)


# ---------------------------------------------------------------- metrics

def evaluate(score_fn, V, hidden, ks=(20, 50), ndcg_k=100, batch=1000):
    rec = {k: [] for k in ks}
    ndcg = []
    disc = 1.0 / np.log2(np.arange(2, ndcg_k + 2))
    for s in range(0, V.shape[0], batch):
        Vb = V[s:s + batch]
        S = np.asarray(score_fn(Vb), dtype=np.float32)
        S[Vb.nonzero()] = -np.inf
        top = np.argpartition(-S, ndcg_k, axis=1)[:, :ndcg_k]
        order = np.argsort(-np.take_along_axis(S, top, axis=1), axis=1)
        top = np.take_along_axis(top, order, axis=1)
        for i in range(len(top)):
            h = hidden[s + i]
            hit = np.isin(top[i], h)
            for k in ks:
                rec[k].append(hit[:k].sum() / min(k, len(h)))
            idcg = disc[:min(ndcg_k, len(h))].sum()
            ndcg.append((hit * disc).sum() / idcg)
    out = {f"recall@{k}": float(np.mean(rec[k])) for k in ks}
    out[f"ndcg@{ndcg_k}"] = float(np.mean(ndcg))
    return out


def fmt(m):
    return "  ".join(f"{k}={v:.4f}" for k, v in m.items())


# ---------------------------------------------------------------- export

def export(path, B, tmdb, topk, neg, meta):
    W = prune(B, topk, neg).tocoo()
    scale = float(W.data.max())
    w = np.round(W.data / scale, 4)
    keep = w != 0
    rows = list(zip(tmdb[W.row[keep]].tolist(), tmdb[W.col[keep]].tolist(), w[keep].tolist()))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if os.path.exists(path):
        os.remove(path)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE sim(src INTEGER NOT NULL, dst INTEGER NOT NULL, w REAL NOT NULL)")
    con.executemany("INSERT INTO sim VALUES(?,?,?)", sorted(rows))
    con.execute("CREATE INDEX sim_src ON sim(src)")
    con.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
    meta = {**meta, "weight_scale": f"w = B / {scale:.6g} (global max positive weight = 1.0)",
            "rows": str(len(rows)), "topk_positive": str(topk), "topk_negative": str(neg)}
    con.executemany("INSERT INTO meta VALUES(?,?)", [(k, v if isinstance(v, str) else json.dumps(v)) for k, v in meta.items()])
    con.commit()
    con.execute("VACUUM")
    con.close()
    log(f"wrote {path}: {len(rows):,} rows, {os.path.getsize(path) / 1e6:.1f} MB")
    return W


# ---------------------------------------------------------------- hybrid (EASE with side information)
#
# Collective EASE (Jeunen, Van Balen & Goethals 2020, "Closed-Form Models for Collaborative
# Filtering with Side-Information", RecSys late-breaking results): each tag is a pseudo-user row
# over items, so G = X^T X + alpha * T^T T and the closed form is unchanged. Films with no
# ratings at all (regional films MovieLens barely covers) get weights through their tags only.

INDIAN = ("hi", "ta", "te", "ml", "kn", "bn", "mr", "pa")
INDIAN_ALL = set(INDIAN) | {"gu", "or", "as"}


def lang_group(lang):
    return "english" if lang == "en" else "indian" if lang in INDIAN_ALL else "other"


def fetch_side_info(ml_tmdb, pages):
    """Tags for every item from TMDB through the app's cached client (needs the repo's app package and a TMDB key).

    Set DATA_DIR to a copy of the app's data folder if the live database should not grow."""
    import asyncio
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from app import tmdb as tm

    async def run():
        sem = asyncio.Semaphore(8)
        done = [0]

        async def det(i):
            async with sem:
                d = await tm.details("movie", int(i))
            done[0] += 1
            if done[0] % 2000 == 0:
                log(f"  TMDB details {done[0]:,}")
            return d

        known = set(int(x) for x in ml_tmdb)
        extra = []
        for lang in INDIAN:
            async with sem:
                found = await tm.discover("movie", pages=pages, with_original_language=lang,
                                          sort_by="vote_count.desc", **{"vote_count.gte": 50})
            new = [x for x in found if x["id"] not in known]
            known.update(x["id"] for x in new)
            extra += new
            log(f"  discover {lang}: {len(found)} found, {len(new)} new")
        ids = [int(x) for x in ml_tmdb] + [x["id"] for x in extra]
        dets = await asyncio.gather(*[det(i) for i in ids])
        return extra, dets

    extra, dets = asyncio.run(run())
    tags, langs = [], []
    for d in dets:
        d = d or {}
        t = {f"g:{g['id']}" for g in d.get("genres") or []}
        t |= {f"k:{k['id']}" for k in (d.get("keywords") or {}).get("keywords") or []}
        lang = d.get("original_language") or ""
        if lang:
            t.add(f"l:{lang}")
        credits = d.get("credits") or {}
        t |= {f"d:{c['id']}" for c in credits.get("crew") or [] if c.get("job") == "Director"}
        t |= {f"c:{c['id']}" for c in sorted(credits.get("cast") or [], key=lambda c: c.get("order", 99))[:4]}
        tags.append(t)
        langs.append(lang)
    titles = [f"{x['title']} ({x['year']})" if x.get("year") else x["title"] for x in extra]
    years = [int(d["release_date"][:4]) for d in dets if d and (d.get("release_date") or "")[:4].isdigit()]
    return {"extra_tmdb": [x["id"] for x in extra], "extra_titles": titles, "tags": tags, "langs": langs,
            "newest_year": max(years) if years else None}


def tag_matrix(tags, min_items=3, max_frac=0.2):
    """Tags x items, each row weighted by idf = log(n_items / df), so rare tags count more."""
    n = len(tags)
    df = {}
    for t in tags:
        for x in t:
            df[x] = df.get(x, 0) + 1
    vocab = {x: k for k, x in enumerate(sorted(x for x, c in df.items() if min_items <= c <= max_frac * n))}
    rows, cols, vals = [], [], []
    for j, t in enumerate(tags):
        for x in t:
            k = vocab.get(x)
            if k is not None:
                rows.append(k); cols.append(j); vals.append(np.log(n / df[x]))
    T = sp.csr_matrix((np.array(vals, dtype=np.float32), (rows, cols)), shape=(len(vocab), n))
    log(f"tag matrix: {len(vocab):,} tags kept (of {len(df):,}), {T.nnz:,} item-tag pairs, "
        f"{int((np.diff(T.tocsc().indptr) == 0).sum())} items without any kept tag")
    return T


def add_tags(W, T, alpha, chunk=2000):
    for s in range(0, T.shape[0], chunk):
        D = T[s:s + chunk].toarray()
        out = blas.sgemm(alpha, D, D, beta=1.0, c=W, trans_a=True, overwrite_c=1)
        assert np.shares_memory(out, W)


def fit_hybrid(W, xtx_path, T, alpha, lam, cold=None):
    np.copyto(W, np.load(xtx_path, mmap_mode="r"))
    if cold is not None:   # the cold-start test: these films keep their tags but lose every rating
        W[cold, :] = 0.0
        W[:, cold] = 0.0
    if alpha:
        add_tags(W, T, alpha)
    return ease_inplace(W, lam)


def eval_by_group(B, V, hidden, groups, k=50, batch=1000):
    """Hit rate@k of hidden likes, split by the hidden film's language group."""
    hit, tot = {}, {}
    for s in range(0, V.shape[0], batch):
        Vb = V[s:s + batch]
        S = Vb.toarray() @ B
        S[Vb.nonzero()] = -np.inf
        top = np.argpartition(-S, k, axis=1)[:, :k]
        for i in range(len(top)):
            ts = set(top[i].tolist())
            for c in hidden[s + i]:
                g = groups[c]
                tot[g] = tot.get(g, 0) + 1
                hit[g] = hit.get(g, 0) + (c in ts)
    return {g: f"{hit[g]}/{tot[g]} = {hit[g] / tot[g]:.3f}" for g in sorted(tot)}


def eval_cold(B, V, hidden, cold, k=50):
    """Recall@k for the cold films only: rank just the cold films, for users with a hidden like among them."""
    pos = np.full(B.shape[0], -1)
    pos[cold] = np.arange(len(cold))
    rec, users = [], []
    Bc = np.ascontiguousarray(B[:, cold])
    for s in range(0, V.shape[0], 1000):
        Vb = V[s:s + 1000]
        S = Vb.toarray() @ Bc
        for i in range(S.shape[0]):
            h = [pos[c] for c in hidden[s + i] if pos[c] >= 0]
            if not h:
                continue
            vis = pos[Vb.indices[Vb.indptr[i]:Vb.indptr[i + 1]]]
            sc = S[i].copy()
            sc[vis[vis >= 0]] = -np.inf
            top = np.argpartition(-sc, k)[:k]
            rec.append(np.isin(top, h).sum() / min(k, len(h)))
            users.append(s + i)
    return float(np.mean(rec)), len(rec)


def run_hybrid(a, X, n_ml, tmdb, titles, hy, train_u, val_u, test_u, Vv, Hv, Vt, Ht, rng):
    import tempfile
    work = a.work_dir or tempfile.mkdtemp(prefix="ease_hybrid_")
    os.makedirs(work, exist_ok=True)
    n = X.shape[1]
    T = tag_matrix(hy["tags"])
    groups = np.array([lang_group(x) for x in hy["langs"]], dtype=object)
    log("item languages: " + ", ".join(f"{g}={int((groups == g).sum())}" for g in ("english", "indian", "other")))

    # cold-start films: well-liked MovieLens films of middling popularity, like most regional hits
    likes = np.asarray(X.sum(axis=0)).ravel()[:n_ml]
    order = np.argsort(-likes)
    pool = order[1000:8000]
    cold = np.sort(rng.choice(pool, a.cold_items, replace=False))
    log(f"cold-start test: {len(cold)} films, like counts {int(likes[cold].min())}..{int(likes[cold].max())}")

    def save_gram(rows, name):
        p = os.path.join(work, name)
        G = gram(X[np.sort(rows)])
        np.save(p, G)
        del G
        return p

    t = time.time()
    xtx_val = save_gram(train_u, "xtx_train.npy")
    log(f"gram (train users) {time.time() - t:.0f}s")
    W = np.empty((n, n), dtype=np.float32, order="F")
    lam0 = a.lam or 1000.0
    rows = []

    def trial(alpha, lam):
        t = time.time()
        B = fit_hybrid(W, xtx_val, T, alpha, lam)
        m = evaluate(lambda V: V.toarray() @ B, Vv, Hv)
        c, nu = float("nan"), 0
        if alpha:
            B = fit_hybrid(W, xtx_val, T, alpha, lam, cold=cold)
            c, nu = eval_cold(B, Vv, Hv, cold)
        log(f"alpha={alpha:g} lambda={lam:g}: {fmt(m)}  cold recall@50={c:.4f} ({nu} users)  ({time.time() - t:.0f}s)")
        rows.append((alpha, lam, m, c))
        return m, c

    base, _ = trial(0.0, lam0)
    for al in [float(x) for x in a.alphas.split(",")]:
        trial(al, lam0)
    ok = [r for r in rows if r[0] > 0 and r[2]["ndcg@100"] >= 0.99 * base["ndcg@100"]]
    pick = max(ok or [r for r in rows if r[0] > 0], key=lambda r: r[3])
    for lam in (lam0 / 3, lam0 * 3):
        trial(pick[0], lam)
    ok = [r for r in rows if r[0] > 0 and r[2]["ndcg@100"] >= 0.99 * base["ndcg@100"]]
    alpha, lam = max(ok or [r for r in rows if r[0] > 0], key=lambda r: r[3])[:2]
    log(f"chosen: alpha={alpha:g} lambda={lam:g} (best validation cold-start recall while keeping NDCG@100 within 1% of plain EASE)")
    os.remove(xtx_val)

    # ---- refit on train + validation users, evaluate on test users
    xtx = save_gram(np.concatenate([train_u, val_u]), "xtx_fit.npy")
    res = {}
    for name, al, lm in (("plain EASE", 0.0, lam0), ("hybrid", alpha, lam)):
        B = fit_hybrid(W, xtx, T, al, lm)
        res[name] = {**evaluate(lambda V: V.toarray() @ B, Vt, Ht), "hit@50 by language": eval_by_group(B, Vt, Ht, groups)}
    Bc = fit_hybrid(W, xtx, T, alpha, lam, cold=cold)
    cold_rec, cold_users = eval_cold(Bc, Vt, Ht, cold)
    random_rec = 50 / len(cold)
    if a.dump_split:
        np.savez_compressed(a.dump_split, tmdb=tmdb, titles=titles, langs=np.array(hy["langs"], dtype=object),
                            cold=cold, B_cold=np.ascontiguousarray(Bc[:, cold]), test_users=test_u,
                            vis_indptr=Vt.indptr, vis_indices=Vt.indices,
                            hid_len=np.array([len(h) for h in Ht]), hid=np.concatenate(Ht))
        log(f"wrote cold-start split to {a.dump_split}")
    del Bc
    B = fit_hybrid(W, xtx, T, alpha, lam)
    os.remove(xtx)
    Bp = prune(B, a.topk, a.neg)
    res["hybrid exported"] = evaluate(lambda V: (V @ Bp).toarray(), Vt, Ht)
    print("\nTest users (same hold-out as plain EASE, 20% of likes hidden):")
    for k, v in res.items():
        print(f"  {k:18s} {fmt({m: x for m, x in v.items() if not isinstance(x, dict)})}  {v.get('hit@50 by language', '')}")
    print(f"\nCold-start ({len(cold)} films with every rating removed, ranked among themselves, {cold_users} test users):")
    print(f"  hybrid recall@50 = {cold_rec:.4f}   plain EASE cannot score them (random ranking ~ {random_rec:.3f})")

    meta = {
        "source": "MovieLens 32M (ml-32m), GroupLens Research, plus TMDB metadata (genres, keywords, language, director, top cast)",
        "citation": CITATION,
        "model": ("Collective EASE with side information (Jeunen, Van Balen & Goethals 2020) on EASE (Steck 2019); "
                  "implicit likes = rating >= %g; tags weighted by idf" % a.like_at),
        "alpha": f"{alpha:g}", "lambda": f"{lam:g}", "items": str(n), "movielens_items": str(n_ml),
        "regional_items": str(n - n_ml), "tags": str(T.shape[0]), "users": str(len(train_u) + len(val_u)),
        "test_users": str(len(test_u)), "trained": datetime.date.today().isoformat(),
        "newest_year": str(hy["newest_year"] or ""),
        "metrics": {k: {m: (round(x, 4) if not isinstance(x, dict) else x) for m, x in v.items()} for k, v in res.items()},
        "cold_start_recall@50": round(cold_rec, 4),
        "meaning": "sim(src, dst, w): liking TMDB movie src adds w to the score of TMDB movie dst; negative w lowers it",
    }
    export(a.out, B, tmdb, a.topk, a.neg, meta)

    print("\nNearest neighbours (hybrid B[src -> dst]; [lang]):")
    for q in [s.strip() for s in a.show.split(";") if s.strip()]:
        hits = [i for i, t in enumerate(titles) if str(t).startswith(q)]
        if not hits:
            print(f"  {q}: not in the item set")
            continue
        i = hits[0]
        nb = np.argsort(-B[i])[:10]
        n_ind = sum(groups[j] == "indian" for j in nb)
        print(f"  {titles[i]} [{hy['langs'][i]}] ({n_ind}/10 Indian): " + "; ".join(f"{titles[j]} [{hy['langs'][j]}]" for j in nb))
    log(f"done. peak memory ~{peak_mem_gb():.2f} GB")


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", required=True, help="folder with ratings.csv, links.csv, movies.csv (MovieLens 32M)")
    ap.add_argument("--out", required=True, help="SQLite file to write")
    ap.add_argument("--items", type=int, default=12000)
    ap.add_argument("--like-at", type=float, default=3.5)
    ap.add_argument("--min-likes", type=int, default=5)
    ap.add_argument("--test-users", type=int, default=10000)
    ap.add_argument("--val-users", type=int, default=10000)
    ap.add_argument("--lambdas", default="100,300,1000,3000")
    ap.add_argument("--topk", type=int, default=45)
    ap.add_argument("--neg", type=int, default=10)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--dump-split", help="optional .npz to save the test users' visible/hidden likes")
    ap.add_argument("--hybrid", action="store_true",
                    help="train the side-information (tag) hybrid with regional films instead of plain EASE")
    ap.add_argument("--alphas", default="1,3,10,30,100", help="hybrid: tag weights to try")
    ap.add_argument("--lambda", dest="lam", type=float, default=None,
                    help="hybrid: base lambda (default 1000, the plain model's best); x1/3 and x3 are also tried at the best alpha")
    ap.add_argument("--regional-pages", type=int, default=20, help="hybrid: TMDB discover pages per Indian language")
    ap.add_argument("--cold-items", type=int, default=500, help="hybrid: items whose ratings are hidden for the cold-start test")
    ap.add_argument("--work-dir", default=None, help="hybrid: folder for the large on-disk Gram matrices (default: temp)")
    ap.add_argument("--show", default="Dark Knight, The (2008);Inception (2010);Superbad (2007);Spirited Away;"
                                       "3 Idiots;Dangal;Parasite (2019);Godfather, The (1972)")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    rng = np.random.default_rng(a.seed)

    X, items, tmdb, titles = load(a.data, a.items, a.min_likes, a.like_at)
    if a.hybrid:
        hy = fetch_side_info(tmdb, a.regional_pages)
        n_extra = len(hy["extra_tmdb"])
        X = sp.hstack([X, sp.csr_matrix((X.shape[0], n_extra), dtype=np.float32)]).tocsr()
        tmdb = np.concatenate([tmdb, np.array(hy["extra_tmdb"], dtype=np.int64)])
        titles = np.concatenate([titles, np.array(hy["extra_titles"], dtype=object)])
        log(f"hybrid item set: {len(items):,} MovieLens + {n_extra:,} regional = {len(tmdb):,} films")
    n_users = X.shape[0]
    perm = rng.permutation(n_users)
    test_u, val_u, train_u = perm[:a.test_users], perm[a.test_users:a.test_users + a.val_users], perm[a.test_users + a.val_users:]
    # held-out users need enough likes for a meaningful 80/20 split
    nl = np.diff(X.indptr)
    test_u, val_u = test_u[nl[test_u] >= 5], val_u[nl[val_u] >= 5]
    Vt, Ht = holdout(X, test_u, 0.2, rng)
    Vv, Hv = holdout(X, val_u, 0.2, rng)
    log(f"users: {len(train_u):,} train, {len(val_u):,} validation, {len(test_u):,} test")
    if a.hybrid:
        return run_hybrid(a, X, len(items), tmdb, titles, hy, train_u, val_u, test_u, Vv, Hv, Vt, Ht, rng)

    # ---- tune lambda on validation users
    t = time.time()
    G0 = gram(X[np.sort(train_u)])
    log(f"gram matrix done in {time.time() - t:.0f}s")
    W = np.empty_like(G0, order="F")
    best = None
    for lam in [float(x) for x in a.lambdas.split(",")]:
        t = time.time()
        np.copyto(W, G0)
        B = ease_inplace(W, lam)
        m = evaluate(lambda V: V.toarray() @ B, Vv, Hv)
        log(f"lambda={lam:g}: {fmt(m)}  ({time.time() - t:.0f}s)")
        if best is None or m["ndcg@100"] > best[1]["ndcg@100"]:
            best = (lam, m)
    lam = best[0]
    log(f"chosen lambda = {lam:g}")

    # ---- refit on train + validation users, evaluate on test users
    t_fit = time.time()
    del G0
    G0 = gram(X[np.sort(np.concatenate([train_u, val_u]))])
    n_fit_users = len(train_u) + len(val_u)
    pop = np.diag(G0).copy()
    np.copyto(W, G0)
    cos = cosine_inplace(W)
    results = {"popularity": evaluate(lambda V: np.tile(pop, (V.shape[0], 1)), Vt, Ht),
               "item-knn cosine": evaluate(lambda V: V.toarray() @ cos, Vt, Ht)}
    del cos
    np.copyto(W, G0)
    del G0
    t_inv = time.time()
    B = ease_inplace(W, lam)
    fit_s = time.time() - t_fit
    log(f"final EASE fit (gram + inverse) {fit_s:.0f}s, inverse alone {time.time() - t_inv:.0f}s")
    results["EASE full"] = evaluate(lambda V: V.toarray() @ B, Vt, Ht)
    Bp = prune(B, a.topk, a.neg)
    results[f"EASE exported (top{a.topk}+/{a.neg}-)"] = evaluate(lambda V: (V @ Bp).toarray(), Vt, Ht)
    print("\nTest users (strong generalisation, 20% of likes hidden):")
    for k, v in results.items():
        print(f"  {k:28s} {fmt(v)}")

    years = [int(m.group(1)) for m in (re.search(r"\((\d{4})\)\s*$", t.strip()) for t in titles) if m]
    meta = {
        "source": "MovieLens 32M (ml-32m), GroupLens Research",
        "citation": CITATION,
        "model": "EASE (Steck 2019, Embarrassingly Shallow Autoencoders), implicit likes = rating >= %g" % a.like_at,
        "lambda": f"{lam:g}", "items": str(len(items)), "users": str(n_fit_users),
        "test_users": str(len(test_u)),
        "trained": datetime.date.today().isoformat(),
        "newest_year": str(max(years)) if years else "",
        "metrics": {k: {m: round(v, 4) for m, v in r.items()} for k, r in results.items()},
        "meaning": "sim(src, dst, w): liking TMDB movie src adds w to the score of TMDB movie dst; negative w lowers it",
    }
    export(a.out, B, tmdb, a.topk, a.neg, meta)

    if a.dump_split:
        np.savez_compressed(a.dump_split, tmdb=tmdb, titles=titles, test_users=test_u,
                            vis_indptr=Vt.indptr, vis_indices=Vt.indices,
                            hid_len=np.array([len(h) for h in Ht]), hid=np.concatenate(Ht))
        log(f"wrote split to {a.dump_split}")

    print("\nNearest neighbours (B[src -> dst]):")
    for q in [s.strip() for s in a.show.split(";") if s.strip()]:
        hits = [i for i, t in enumerate(titles) if t.startswith(q)]
        if not hits:
            print(f"  {q}: not in the item set")
            continue
        i = hits[0]
        nb = np.argsort(-B[i])[:10]
        print(f"  {titles[i]}: " + "; ".join(titles[j] for j in nb))
    log(f"done. peak memory ~{peak_mem_gb():.2f} GB")


if __name__ == "__main__":
    sys.exit(main())
