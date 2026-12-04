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

--recent (with --hybrid) also adds the films MovieLens 32M cannot know (it ends in October 2023): per
release year from --recent-from to now the --recent-pages most-voted TMDB pages, plus the most-voted films
since --recent-from in --recent-langs (Hindi, Telugu, Tamil, Malayalam, Kannada, Korean, Japanese by
default). Like the regional films they enter with no ratings and are placed through their tags only. In this
mode TMDB is read through the on-disk cache of tools/train_series.py (--tmdb-cache; nothing in data/ is
written), and the run adds:
  * the current model file (--compare) scored on the same test users, so old and new exported models are
    compared like for like;
  * a cold-start test on rated 2021-2023 films (--recent-cold of them): their ratings are hidden, the model is
    refitted, and their neighbours are compared with the ones the full model gives them and with the films
    their raters co-like, next to a popularity, a genre-only and a tag-cosine baseline;
  * for --show titles, which films are new relative to the --compare file.

Usage
    python tools/train_ease.py --data <ml-32m dir> --out model/ease-ml32m.sqlite
    python tools/train_ease.py --data <ml-32m dir> --out model/ease-hybrid.sqlite --hybrid
    python -I tools/train_ease.py --data data/movielens-32m/ml-32m.zip --out model/ease-hybrid-new.sqlite --hybrid --recent
    (--data may be the folder or the official ml-32m.zip; optional: --dump-split split.npz to save the test split)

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


def avail_gb():
    """Free physical memory in GB (best effort; inf when unknown)."""
    try:
        if os.name == "nt":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MS()
            m.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.ullAvailPhys / 1e9
        return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 1e9
    except Exception:
        return float("inf")


def wait_for_memory(need_gb, max_wait_s=3600):
    """Wait (do not push the machine into swapping) until need_gb of physical memory is free."""
    t = time.time()
    while avail_gb() < need_gb:
        if time.time() - t > max_wait_s:
            raise SystemExit(f"only {avail_gb():.2f} GB free after waiting {max_wait_s}s, {need_gb:.2f} GB needed; "
                             "stopping (try fewer items or free memory)")
        log(f"  waiting for memory: {avail_gb():.2f} GB free, {need_gb:.2f} GB needed")
        time.sleep(30)
    log(f"memory check: {avail_gb():.2f} GB free, {need_gb:.2f} GB needed")


# ---------------------------------------------------------------- data

class _ml_open:
    """One MovieLens csv as a binary file, from the folder or straight from the official zip."""

    def __init__(self, data, name):
        self.data, self.name, self.z = data, name, None

    def __enter__(self):
        if self.data.lower().endswith(".zip"):
            import zipfile
            self.z = zipfile.ZipFile(self.data)
            member = next(n for n in self.z.namelist() if n == self.name or n.endswith("/" + self.name))
            self.fh = self.z.open(member)
        else:
            self.fh = open(os.path.join(self.data, self.name), "rb")
        return self.fh

    def __exit__(self, *exc):
        self.fh.close()
        if self.z:
            self.z.close()


def load(data_dir, n_items, min_likes, like_at):
    log("reading ratings.csv ...")
    parts = ([], [], [])
    with _ml_open(data_dir, "ratings.csv") as fh:   # in chunks into three numpy columns: no DataFrame copy at the peak
        for c in pd.read_csv(fh, usecols=[0, 1, 2], dtype={"userId": np.int32, "movieId": np.int32, "rating": np.float32},
                             engine="c", chunksize=4_000_000):
            parts[0].append(c.userId.to_numpy()); parts[1].append(c.movieId.to_numpy()); parts[2].append(c.rating.to_numpy())
    r_user, r_movie, r_rating = (np.concatenate(p) for p in parts)
    del parts
    log(f"{len(r_user):,} ratings, {len(np.unique(r_user)):,} users, {len(np.unique(r_movie)):,} films")
    with _ml_open(data_dir, "links.csv") as fh:
        links = pd.read_csv(fh, dtype={"imdbId": str})
    links = links.dropna(subset=["tmdbId"])
    links["tmdbId"] = links.tmdbId.astype(np.int64)
    links = links[links.tmdbId > 0].drop_duplicates("tmdbId")
    with _ml_open(data_dir, "movies.csv") as fh:
        movies = pd.read_csv(fh)

    counts = pd.Series(r_movie).value_counts()
    counts = counts[counts.index.isin(links.movieId)]
    items = counts.index[:n_items].to_numpy()
    log(f"item set: top {len(items):,} films by rating count (min {counts.iloc[len(items) - 1]:,} ratings)")

    keep = (r_rating >= like_at) & np.isin(r_movie, items)
    l_user, l_movie = r_user[keep], r_movie[keep]
    del r_user, r_movie, r_rating, keep
    per_user = pd.Series(l_user).value_counts()
    users = np.sort(per_user.index[per_user >= min_likes].to_numpy())
    keep = np.isin(l_user, users)
    l_user, l_movie = l_user[keep], l_movie[keep]
    col = pd.Index(items).get_indexer(l_movie).astype(np.int32)
    row = np.searchsorted(users, l_user).astype(np.int32)
    del l_user, l_movie, keep
    X = sp.csr_matrix((np.ones(len(row), dtype=np.float32), (row, col)), shape=(len(users), len(items)))
    del row, col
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

def gram(X, chunk=2000, out=None):
    n = X.shape[1]
    if out is None:
        G = np.zeros((n, n), dtype=np.float32, order="F")
    else:   # reuse a preallocated Fortran float32 buffer (no second n x n matrix)
        G = out
        G.fill(0.0)
    for s in range(0, X.shape[0], chunk):
        D = X[s:s + chunk].toarray()
        G = blas.sgemm(1.0, D, D, beta=1.0, c=G, trans_a=True, overwrite_c=1)   # G += D^T D, in place
        if (s // chunk) % 25 == 0:
            log(f"  gram: {min(s + chunk, X.shape[0]):,}/{X.shape[0]:,} users")
    assert out is None or np.shares_memory(G, out), "gram was not computed in place"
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

def export(path, B, tmdb, topk, neg, meta, pruned=None):
    W = (pruned if pruned is not None else prune(B, topk, neg)).tocoo()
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


def film_record(d):
    """The few fields of one TMDB /movie details body (with keywords, credits) the model uses, the same tags as above."""
    if not d or not d.get("id"):
        return None
    t = {f"g:{g['id']}" for g in d.get("genres") or []}
    t |= {f"k:{k['id']}" for k in (d.get("keywords") or {}).get("keywords") or []}
    lang = d.get("original_language") or ""
    if lang:
        t.add(f"l:{lang}")
    credits = d.get("credits") or {}
    t |= {f"d:{c['id']}" for c in credits.get("crew") or [] if c.get("job") == "Director"}
    t |= {f"c:{c['id']}" for c in sorted(credits.get("cast") or [], key=lambda c: c.get("order", 99))[:4]}
    rd = d.get("release_date") or ""
    return {"tags": t, "lang": lang, "year": int(rd[:4]) if rd[:4].isdigit() else None, "release_date": rd,
            "genres": frozenset(g["id"] for g in d.get("genres") or []), "title": d.get("title") or "",
            "votes": d.get("vote_count") or 0}


RECENT_LANGS = "hi,te,ta,ml,kn,ko,ja"


def fetch_side_info_cached(ml_tmdb, a):
    """--recent: the same tags as fetch_side_info, read through train_series.py's on-disk TMDB cache, for the MovieLens
    films, the Indian-language films fetch_side_info adds, and the most-voted films since --recent-from."""
    import asyncio
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import train_series as ts
    key = ts.tmdb_key()
    if not key:
        raise SystemExit("No TMDB key: set TMDB_API_KEY (environment or .env) or enter it in the app's settings")
    cache = os.path.join(a.tmdb_cache, "tmdb")
    os.makedirs(cache, exist_ok=True)
    until = a.recent_until or datetime.date.today().isoformat()
    log(f"TMDB cache: {cache}; films released up to {until}")

    async def discover(api, pages, **params):
        base = {**params, "include_adult": "false", "sort_by": "vote_count.desc"}
        first = await api.get("/discover/movie", {**base, "page": 1})
        if first is None:
            raise SystemExit("TMDB is unreachable (discover failed); stopping")
        last = min(pages, int(first.get("total_pages") or 1), 500)
        rest = await asyncio.gather(*[api.get("/discover/movie", {**base, "page": p}) for p in range(2, last + 1)])
        return [x for b in [first] + rest for x in (b or {}).get("results") or []]

    async def run():
        api = ts.TMDB(key, cache, 8)
        known = set(int(x) for x in ml_tmdb)
        extra = {}   # TMDB id -> why it was added

        def add(found, why):
            n = 0
            for x in found:
                i, rd = x.get("id"), x.get("release_date") or ""
                if i and i not in known and i not in extra and rd and rd <= until:
                    extra[i] = why
                    n += 1
            return n
        try:
            for lang in INDIAN:   # as fetch_side_info: each Indian language's most-voted films, any year
                found = await discover(api, a.regional_pages, with_original_language=lang, **{"vote_count.gte": 50})
                log(f"  discover {lang}: {len(found)} found, {add(found, 'regional')} new")
            for y in range(a.recent_from, int(until[:4]) + 1):
                found = await discover(api, a.recent_pages, primary_release_year=y, **{"vote_count.gte": a.recent_min_votes})
                log(f"  discover {y}: {len(found)} found, {add(found, f'recent {y}')} new")
            for lang in [x.strip() for x in a.recent_langs.split(",") if x.strip()]:
                found = await discover(api, a.recent_lang_pages, with_original_language=lang,
                                       **{"primary_release_date.gte": f"{a.recent_from}-01-01",
                                          "vote_count.gte": a.recent_lang_min_votes})
                log(f"  discover {lang} since {a.recent_from}: {len(found)} found, {add(found, f'recent {lang}')} new")

            async def det(i):   # slimmed at once: 15,000 raw bodies with full credits would not fit in memory
                return film_record(await api.get(f"/movie/{i}", {"append_to_response": "keywords,credits"}))
            ids = [int(x) for x in ml_tmdb] + list(extra)
            recs = await api.many("film details", [det(i) for i in ids], every=2000)
            log(f"TMDB: {api.hits:,} cache hits, {api.fetched:,} fetched, {api.failed} failed")
            return extra, recs
        finally:
            await api.client.aclose()

    extra, recs = asyncio.run(run())
    n_ml = len(ml_tmdb)
    ml_recs, ex_recs = recs[:n_ml], recs[n_ml:]
    keep = [k for k, r in enumerate(ex_recs) if r and r["release_date"] and r["release_date"] <= until]
    ex_ids = list(extra)
    ex_ids, ex_recs = [ex_ids[k] for k in keep], [ex_recs[k] for k in keep]
    why = [extra[i] for i in ex_ids]
    log(f"side-information-only films: {len(ex_ids):,} (" +
        ", ".join(f"{w}={why.count(w)}" for w in sorted(set(why))) + f"); {len(extra) - len(ex_ids)} dropped (no details)")
    allr = [r or {} for r in ml_recs] + ex_recs
    years = [r.get("year") for r in allr]
    return {"extra_tmdb": ex_ids, "extra_titles": [f"{r['title']} ({r['year']})" if r["year"] else r["title"] for r in ex_recs],
            "tags": [r.get("tags") or set() for r in allr], "langs": [r.get("lang") or "" for r in allr],
            "years": years, "genres": [r.get("genres") or frozenset() for r in allr], "why": why,
            "votes": [r.get("votes") or 0 for r in allr],
            "newest_year": max(y for y in years if y)}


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


def _npy_header(f, n):
    v = np.lib.format.read_magic(f)
    shape, fortran, dtype = (np.lib.format.read_array_header_1_0 if v == (1, 0) else np.lib.format.read_array_header_2_0)(f)
    assert shape == (n, n) and fortran and dtype == np.float32, (shape, fortran, dtype)


def read_npy_into(path, W):
    """Read an n x n Fortran float32 .npy straight into W (plain reads, no memory map growing the working set)."""
    with open(path, "rb") as f:
        _npy_header(f, W.shape[0])
        assert f.readinto(W.reshape(-1, order="F")) == W.nbytes


def add_npy(path, W, alpha, blk=1000):
    """W += alpha * (n x n Fortran float32 .npy), read block of columns by block of columns."""
    n = W.shape[0]
    buf = np.empty(n * blk, dtype=np.float32)
    with open(path, "rb") as f:
        _npy_header(f, n)
        for c0 in range(0, n, blk):
            c1 = min(n, c0 + blk)
            b = buf[:n * (c1 - c0)]
            assert f.readinto(b) == b.nbytes
            b *= alpha
            W[:, c0:c1] += b.reshape((n, c1 - c0), order="F")


def fit_hybrid(W, xtx_path, T, alpha, lam, cold=None):
    read_npy_into(xtx_path, W)
    if cold is not None:   # the cold-start test: these films keep their tags but lose every rating
        W[cold, :] = 0.0
        W[:, cold] = 0.0
    if alpha:
        if isinstance(T, str):   # T^T T precomputed on disk
            add_npy(T, W, alpha)
        else:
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


def eval_cold(B, V, hidden, cold, k=50, cols=None, prior=None):
    """Recall@k for the cold films only: rank just the cold films, for users with a hidden like among them.
    cols: B[:, cold] if already taken; prior: a fixed score per cold film added for every user (popularity)."""
    pos = np.full(V.shape[1], -1)
    pos[cold] = np.arange(len(cold))
    rec, users = [], []
    Bc = np.ascontiguousarray(B[:, cold]) if cols is None else cols
    for s in range(0, V.shape[0], 1000):
        Vb = V[s:s + 1000]
        S = Vb.toarray() @ Bc
        if prior is not None:
            S = S + prior[None, :]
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


def load_sim(path, index, n):
    """A model file's sim table as an n x n sparse matrix in this run's item order (films not in this run are dropped),
    plus the set of TMDB ids it has as sources."""
    con = sqlite3.connect(f"file:{os.path.abspath(path).replace(os.sep, '/')}?mode=ro", uri=True)
    rows = con.execute("SELECT src, dst, w FROM sim").fetchall()
    con.close()
    src = np.array([index.get(s, -1) for s, _, _ in rows])
    dst = np.array([index.get(d, -1) for _, d, _ in rows])
    w = np.array([x for _, _, x in rows], dtype=np.float32)
    ok = (src >= 0) & (dst >= 0)
    return sp.csr_matrix((w[ok], (src[ok], dst[ok])), shape=(n, n)), {s for s, _, _ in rows}


def find_title(titles, q):
    ql = q.lower()
    low = [str(t).lower() for t in titles]
    hits = [i for i, t in enumerate(low) if t.startswith(ql)]
    if not hits and ql.startswith("the "):   # MovieLens writes "Substance, The (2024)"
        hits = [i for i, t in enumerate(low) if t.startswith(ql[4:]) and ", the (" in t]
    return hits[0] if hits else None


def top_idx(s, k):
    top = np.argpartition(-s, k)[:k]
    return top[np.argsort(-s[top])]


def neighbour_agreement(truths, preds, cand, k=20):
    """Mean overlap@k (|top-k predicted & top-k true| / k) per (truth, predictor); both ranked over `cand` only.
    truths/preds: name -> (m x n array or callable p -> score vector over all items)."""
    m = next(iter(truths.values())).shape[0]
    out = {t: {p: [] for p in preds} for t in truths}
    excl = ~cand
    for p in range(m):
        tt = {}
        for t, M in truths.items():
            s = np.array(M[p], dtype=np.float64)
            s[excl] = -np.inf
            tt[t] = set(top_idx(s, k).tolist())
        for name, M in preds.items():
            s = np.array(M(p) if callable(M) else M[p], dtype=np.float64)
            s[excl] = -np.inf
            pr = set(top_idx(s, k).tolist())
            for t in truths:
                out[t][name].append(len(pr & tt[t]) / k)
    return {t: {p: float(np.mean(v)) for p, v in d.items()} for t, d in out.items()}


# ---------------------------------------------------------------- content fallback for films without ratings
#
# In Collective EASE a film with no ratings is placed through T^T T alone, and the closed form then gives it rows and
# columns that are no closer to what its ratings would say than plain tag cosine (2021-2023 cold-start test). The
# fallback replaces them: score(j, k) = cosine(tags j, tags k) * log(1 + likes k) ** beta, likes estimated from the
# TMDB vote count for films without ratings. A side-information-only film j gets its top-k films by that score as its
# row; the films that rank highest for j link to j. Weights are not invented on a new scale: rank r gets the median
# r-th weight of the rated films' exported rows (x --side-in-scale for links into j), so they mix with EASE weights.

def norm_tags(T):
    Tc = T.tocsc().astype(np.float32)
    norm = np.sqrt(np.asarray(Tc.multiply(Tc).sum(axis=0)).ravel())
    return (Tc @ sp.diags((1.0 / np.maximum(norm, 1e-9)).astype(np.float32))).tocsc()


def content_pop(likes, votes, n_ml):
    """likes per item: real for rated films, estimated from TMDB votes (log-log fit on rated films) for the rest."""
    lv, ll = np.log1p(votes[:n_ml]), np.log1p(likes[:n_ml])
    ok = votes[:n_ml] > 0
    b, c = np.polyfit(lv[ok], ll[ok], 1)
    pop = np.asarray(likes, dtype=np.float64).copy()
    pop[n_ml:] = np.expm1(np.maximum(0.0, c + b * np.log1p(votes[n_ml:])))
    return pop, (b, c)


def content_top(Tn, lp, js, cand, k, chunk=500, scores=False):
    """For each film j in js: its top k films in cand by cosine(tags) * lp (j itself excluded) -> (m x k) indices
    (and their scores if asked; 0 means no shared tag at all)."""
    out = np.empty((len(js), k), dtype=np.int64)
    sc = np.empty((len(js), k), dtype=np.float32)
    for s in range(0, len(js), chunk):
        J = js[s:s + chunk]
        D = (Tn[:, J].T @ Tn).toarray()
        D *= lp[None, :]
        D[:, ~cand] = -np.inf
        D[np.arange(len(J)), J] = -np.inf
        top = np.argpartition(-D, k, axis=1)[:, :k]
        o = np.argsort(-np.take_along_axis(D, top, axis=1), axis=1)
        out[s:s + len(J)] = np.take_along_axis(top, o, axis=1)
        sc[s:s + len(J)] = np.take_along_axis(D, out[s:s + len(J)], axis=1)
    return (out, sc) if scores else out


def weight_profile(Bp, rows, topk):
    """Median r-th largest positive weight over the given rows of the pruned matrix, r = 0..topk-1."""
    P = np.full((len(rows), topk), np.nan, dtype=np.float32)
    for x, i in enumerate(rows):
        v = Bp.data[Bp.indptr[i]:Bp.indptr[i + 1]]
        v = np.sort(v[v > 0])[::-1][:topk]
        P[x, :len(v)] = v
    prof = np.nanmedian(P, axis=0)
    return np.nan_to_num(prof, nan=float(np.nanmin(prof)))


def side_fallback(Bp, Tn, lp, n_ml, topk, m_in, in_scale):
    """Replace the rows of, and the links into, side-information-only films (index >= n_ml) with the content rule."""
    n = Bp.shape[0]
    prof = weight_profile(Bp, range(n_ml), topk)
    side = np.arange(n_ml, n)
    out_top, out_s = content_top(Tn, lp, side, np.ones(n, dtype=bool), topk, scores=True)
    rated = np.zeros(n, dtype=bool)
    rated[:n_ml] = True
    in_top, in_s = content_top(Tn, lp, side, rated, m_in, scores=True)
    ok_o, ok_i = (out_s > 0).ravel(), (in_s > 0).ravel()     # a film sharing no tag at all is no neighbour
    C = Bp.tocoo()
    keep = (C.row < n_ml) & (C.col < n_ml)          # rated -> rated links stay as EASE learnt them
    r = [C.row[keep], np.repeat(side, topk)[ok_o], in_top.ravel()[ok_i]]
    c = [C.col[keep], out_top.ravel()[ok_o], np.repeat(side, m_in)[ok_i]]
    v = [C.data[keep], np.tile(prof, len(side))[ok_o], np.tile(in_scale * prof[:m_in], len(side))[ok_i]]
    M = sp.csr_matrix((np.concatenate(v).astype(np.float32), (np.concatenate(r), np.concatenate(c))), shape=(n, n))
    M.sum_duplicates()
    # rated rows now hold EASE links plus links into new films: keep the topk largest positive and the negatives
    rows, cols, vals = [], [], []
    for i in range(n):
        s, e = M.indptr[i], M.indptr[i + 1]
        ci, vi = M.indices[s:e], M.data[s:e]
        pos = vi > 0
        o = np.argsort(-vi[pos])[:topk]
        rows.append(np.full(len(o) + int((~pos).sum()), i)); cols += [ci[pos][o], ci[~pos]]; vals += [vi[pos][o], vi[~pos]]
    return sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(n, n)), prof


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

    # one dense n x n float32 work matrix; the Gram matrices and T^T T live on disk and are read back into it
    need = n * n * 4 / 1e9
    wait_for_memory(need + 0.6)
    W = np.empty((n, n), dtype=np.float32, order="F")
    log(f"work matrix {n:,} x {n:,} float32 = {need:.2f} GB")

    def save_gram(rows, name):
        p = os.path.join(work, name)
        gram(X[np.sort(rows)], out=W)
        np.save(p, W)
        return p

    t = time.time()
    W.fill(0.0)
    add_tags(W, T, 1.0)
    tt = os.path.join(work, "tt.npy")
    np.save(tt, W)
    log(f"T^T T {time.time() - t:.0f}s")
    t = time.time()
    xtx_val = save_gram(train_u, "xtx_train.npy")
    log(f"gram (train users) {time.time() - t:.0f}s")
    lam0 = a.lam or 1000.0
    rows = []

    def trial(alpha, lam):
        t = time.time()
        B = fit_hybrid(W, xtx_val, tt, alpha, lam)
        m = evaluate(lambda V: V.toarray() @ B, Vv, Hv)
        c, nu = float("nan"), 0
        if alpha:
            B = fit_hybrid(W, xtx_val, tt, alpha, lam, cold=cold)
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
    B = fit_hybrid(W, xtx, tt, 0.0, lam0)
    res["plain EASE"] = {**evaluate(lambda V: V.toarray() @ B, Vt, Ht), "hit@50 by language": eval_by_group(B, Vt, Ht, groups)}
    Bc = fit_hybrid(W, xtx, tt, alpha, lam, cold=cold)
    cold_rec, cold_users = eval_cold(Bc, Vt, Ht, cold)
    random_rec = 50 / len(cold)
    if a.dump_split:
        np.savez_compressed(a.dump_split, tmdb=tmdb, titles=titles, langs=np.array(hy["langs"], dtype=object),
                            cold=cold, B_cold=np.ascontiguousarray(Bc[:, cold]), test_users=test_u,
                            vis_indptr=Vt.indptr, vis_indices=Vt.indices,
                            hid_len=np.array([len(h) for h in Ht]), hid=np.concatenate(Ht))
        log(f"wrote cold-start split to {a.dump_split}")
    del Bc
    B = fit_hybrid(W, xtx, tt, alpha, lam)
    res["hybrid"] = {**evaluate(lambda V: V.toarray() @ B, Vt, Ht), "hit@50 by language": eval_by_group(B, Vt, Ht, groups)}
    Bp = prune(B, a.topk, a.neg)
    res["hybrid exported"] = evaluate(lambda V: (V @ Bp).toarray(), Vt, Ht)
    fb = None
    if a.recent and a.side_fallback is not None:
        Tn = norm_tags(T)
        likes_all = np.asarray(X.sum(axis=0)).ravel()
        pop, (pb, pc) = content_pop(likes_all, np.array(hy["votes"], dtype=np.float64), n_ml)
        lp = (np.log1p(pop) ** a.side_fallback).astype(np.float32)
        log(f"content fallback: beta={a.side_fallback:g}; likes of films without ratings ~ exp({pc:.2f} + {pb:.2f} log(1 + TMDB votes))")
        base_r = res["hybrid exported"]["recall@20"]
        picked = None
        for sc in sorted(float(x) for x in a.side_in_scales.split(",")):
            M, prof = side_fallback(Bp, Tn, lp, n_ml, a.topk, a.side_in, sc)
            m = evaluate(lambda V: (V @ M).toarray(), Vt, Ht)
            log(f"  fallback, links into new films x{sc:g}: {fmt(m)}")
            if m["recall@20"] >= (1 - a.side_max_drop) * base_r:
                picked = (sc, M, m)
        if picked is None:
            raise SystemExit("every --side-in-scales value costs more than --side-max-drop of recall@20; try smaller ones")
        sc, Bp, m = picked
        res[f"hybrid + content fallback exported (in x{sc:g})"] = m
        fb = {"beta": a.side_fallback, "in_scale": sc, "prof": prof, "Tn": Tn, "lp": lp}
        log(f"content fallback: links into new films x{sc:g} (largest within {a.side_max_drop:.1%} of the exported recall@20)")
    index = {int(x): k for k, x in enumerate(tmdb)}
    old_src = set()
    if a.recent and a.compare and os.path.exists(a.compare):
        Wold, old_src = load_sim(a.compare, index, n)
        res["old file " + os.path.basename(a.compare)] = evaluate(lambda V: (V @ Wold).toarray(), Vt, Ht)
        log(f"old model {a.compare}: {len(old_src):,} source films, {Wold.nnz:,} links kept in this item order")
        del Wold
    print("\nTest users (same hold-out as plain EASE, 20% of likes hidden):")
    for k, v in res.items():
        print(f"  {k:28s} {fmt({m: x for m, x in v.items() if not isinstance(x, dict)})}  {v.get('hit@50 by language', '')}")
    print(f"\nCold-start ({len(cold)} films with every rating removed, ranked among themselves, {cold_users} test users):")
    print(f"  hybrid recall@50 = {cold_rec:.4f}   plain EASE cannot score them (random ranking ~ {random_rec:.3f})")

    def label(j):
        tag = " NEW" if old_src and int(tmdb[j]) not in old_src else ""
        return f"{titles[j]} [{hy['langs'][j]}]{tag}"

    def exported_neighbours(i):
        r = Bp.getrow(i)
        o = np.argsort(-r.data)
        return [(int(r.indices[x]), float(r.data[x])) for x in o if r.data[x] > 0]

    print("\nNearest neighbours (exported hybrid B[src -> dst], strongest first; [lang]; NEW = not in the --compare file):")
    for q in [s.strip() for s in a.show.split(";") if s.strip()]:
        i = find_title(titles, q)
        if i is None:
            print(f"  {q}: not in the item set")
            continue
        nb = [j for j, _ in exported_neighbours(i)][:10]
        n_ind = sum(groups[j] == "indian" for j in nb)
        kind = "rated" if i < n_ml else "side-information only"
        print(f"  {label(i)} ({kind}; {n_ind}/10 Indian): " + "; ".join(label(j) for j in nb))

    new_mask = np.zeros(n, dtype=bool)
    if a.recent:
        if old_src:
            new_mask = np.array([int(x) not in old_src for x in tmdb])
        for q in [s.strip() for s in a.show_new_in.split(";") if s.strip()]:
            i = find_title(titles, q)
            if i is None:
                print(f"  {q}: not in the item set")
                continue
            nb = exported_neighbours(i)
            hits = [(r + 1, j) for r, (j, _) in enumerate(nb) if new_mask[j]]
            print(f"  new films among the {len(nb)} positive exported neighbours of {titles[i]}: " +
                  ("; ".join(f"#{r} {label(j)}" for r, j in hits) if hits else "none"))
        # reachability: how often the films without ratings are linked from rated films in the exported table
        src_rated = Bp[:n_ml]
        indeg = np.asarray((src_rated > 0).sum(axis=0)).ravel()
        side = np.arange(n) >= n_ml
        for name, msk in (("rated films", ~side), ("side-information-only films", side), ("  of which NEW", side & new_mask)):
            if msk.sum():
                d = indeg[msk]
                print(f"  in-links from rated films, {name} ({int(msk.sum()):,}): median {np.median(d):.0f}, "
                      f"mean {d.mean():.1f}, share with none {np.mean(d == 0):.2f}")

    # ---- cold-start test on rated 2021-2023 films: hide their ratings, refit, compare their neighbours
    if a.recent and a.recent_cold:
        years = np.array([y or 0 for y in hy["years"][:n_ml]])
        lk = np.asarray(X.sum(axis=0)).ravel()[:n_ml]
        pool2 = np.where((years >= 2021) & (years <= 2023) & (lk >= a.recent_cold_min_likes))[0]
        cold2 = np.sort(rng.choice(pool2, min(a.recent_cold, len(pool2)), replace=False))
        log(f"2021-2023 cold-start test: {len(cold2)} of {len(pool2)} rated films from 2021-2023 "
            f"(>= {a.recent_cold_min_likes} likes; like counts {int(lk[cold2].min())}..{int(lk[cold2].max())})")
        R_full = np.array(B[cold2, :])
        C_full = np.ascontiguousarray(B[:, cold2].T)
        votes = np.array(hy["votes"], dtype=np.float32)
        u_full = eval_cold(B, Vt, Ht, cold2, k=20)
        u_pop = eval_cold(None, Vt, Ht, cold2, k=20, cols=np.zeros((n, len(cold2)), dtype=np.float32), prior=votes[cold2])
        del B
        Bpl = fit_hybrid(W, xtx, tt, 0.0, lam)    # ratings only: what the films' real ratings say, free of tags
        R_plain = np.array(Bpl[cold2, :])
        C_plain = np.ascontiguousarray(Bpl[:, cold2].T)
        del Bpl
        Bc = fit_hybrid(W, xtx, tt, alpha, lam, cold=cold2)
        R_c = np.array(Bc[cold2, :])
        C_c = np.ascontiguousarray(Bc[:, cold2].T)
        u_cold = eval_cold(Bc, Vt, Ht, cold2, k=20)
        del Bc
        G = np.load(xtx, mmap_mode="r")
        dg = np.array(np.diagonal(G), dtype=np.float64)
        colike = np.empty((len(cold2), n), dtype=np.float32)
        for p, j in enumerate(cold2):
            colike[p] = np.asarray(G[:, j], dtype=np.float64) / np.sqrt(np.maximum(dg[j] * dg, 1e-9))
        del G
        cand = np.zeros(n, dtype=bool)
        cand[:n_ml] = True
        cand[cold2] = False                     # rank only rated films that keep their ratings
        Tc = T.tocsc().astype(np.float32)
        norm = np.sqrt(np.asarray(Tc.multiply(Tc).sum(axis=0)).ravel())
        Tn = Tc @ sp.diags(1.0 / np.maximum(norm, 1e-9))
        tagcos = (Tn[:, cold2].T @ Tn).toarray()
        gen = hy["genres"]
        popn = dg / dg.max()

        def genre_only(p):
            gj = gen[cold2[p]]
            jac = np.array([len(gj & g) / max(1, len(gj | g)) for g in gen])
            return jac + 1e-3 * popn          # ties broken by popularity
        if a.dump_cold:
            np.savez_compressed(a.dump_cold, cold2=cold2, R_full=R_full, C_full=C_full, R_plain=R_plain, C_plain=C_plain,
                                R_c=R_c, C_c=C_c, colike=colike, dg=dg, n_ml=n_ml, tmdb=tmdb,
                                titles=np.array(titles, dtype=object), langs=np.array(hy["langs"], dtype=object),
                                votes=votes, years=np.array([y or 0 for y in hy["years"]]),
                                T_data=T.data, T_indices=T.indices, T_indptr=T.indptr, T_shape=np.array(T.shape),
                                genres=np.array([sorted(g) for g in hy["genres"]], dtype=object))
            log(f"wrote the 2021-2023 cold-start data to {a.dump_cold}")
        truths = {"plain EASE out-neighbours": R_plain, "plain EASE in-neighbours": C_plain,
                  "raters' co-likes (cosine)": colike, "full hybrid out-neighbours": R_full}
        preds = {"full hybrid, with ratings (out)": R_full, "full hybrid, with ratings (in)": C_full,
                 "hybrid, ratings hidden (out)": R_c, "hybrid, ratings hidden (in)": C_c,
                 "popularity": lambda p: popn, "genre-only (Jaccard)": genre_only, "tag cosine": tagcos}
        u_fb = None
        if fb is not None:
            preds["content fallback (out = in)"] = tagcos * fb["lp"][None, :]
            src = content_top(fb["Tn"], fb["lp"], cold2, cand, a.side_in)     # rated films that would link to each
            cols = np.zeros((n, len(cold2)), dtype=np.float32)
            for p in range(len(cold2)):
                cols[src[p], p] = fb["prof"][:a.side_in]
            u_fb = eval_cold(None, Vt, Ht, cold2, k=20, cols=cols)
            del cols
        agree = neighbour_agreement(truths, preds, cand, k=20)
        print(f"\nCold-start, 2021-2023 ({len(cold2)} rated films whose ratings were hidden; "
              f"overlap@20 of neighbour lists, ranked over {int(cand.sum()):,} rated films, random ~ {20 / cand.sum():.4f}):")
        print("  " + " " * 30 + "".join(f"{p[:30]:>32s}" for p in preds))
        for t_, d in agree.items():
            print(f"  {t_:30s}" + "".join(f"{d[p]:32.4f}" for p in preds))
        print(f"  users ranking these {len(cold2)} films (recall@20, {u_full[1]} test users with a hidden like among them):"
              f" full model {u_full[0]:.4f}, ratings hidden {u_cold[0]:.4f}, TMDB vote count {u_pop[0]:.4f}, "
              f"random ~ {20 / len(cold2):.4f}" + (f", content fallback links {u_fb[0]:.4f}" if u_fb else ""))
        res["cold-start 2021-2023 (overlap@20)"] = {t_: {p: round(v, 4) for p, v in d.items()} for t_, d in agree.items()}
        res["cold-start 2021-2023 users recall@20"] = {"full model": round(u_full[0], 4), "ratings hidden": round(u_cold[0], 4),
                                                       "tmdb vote count": round(u_pop[0], 4)}
        if u_fb:
            res["cold-start 2021-2023 users recall@20"]["content fallback"] = round(u_fb[0], 4)
    os.remove(xtx)
    os.remove(tt)
    del W

    meta = {
        "source": "MovieLens 32M (ml-32m), GroupLens Research, plus TMDB metadata (genres, keywords, language, director, top cast)",
        "citation": CITATION,
        "model": ("Collective EASE with side information (Jeunen, Van Balen & Goethals 2020) on EASE (Steck 2019); "
                  "implicit likes = rating >= %g; tags weighted by idf" % a.like_at) +
                 (f"; films without ratings: content fallback (tag cosine x log(1 + likes)^{fb['beta']:g}, "
                  f"{a.side_in} rated films link to each, x{fb['in_scale']:g})" if fb else ""),
        "alpha": f"{alpha:g}", "lambda": f"{lam:g}", "items": str(n), "movielens_items": str(n_ml),
        "regional_items": str(n - n_ml), "tags": str(T.shape[0]), "users": str(len(train_u) + len(val_u)),
        "test_users": str(len(test_u)), "trained": datetime.date.today().isoformat(),
        "newest_year": str(hy["newest_year"] or ""),
        "metrics": {k: {m: (round(x, 4) if isinstance(x, float) else x) for m, x in v.items()} for k, v in res.items()},
        "cold_start_recall@50": round(cold_rec, 4),
        "meaning": "sim(src, dst, w): liking TMDB movie src adds w to the score of TMDB movie dst; negative w lowers it",
    }
    export(a.out, None, tmdb, a.topk, a.neg, meta, pruned=Bp)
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
    ap.add_argument("--recent", action="store_true",
                    help="hybrid: also add the most-voted films since --recent-from (no ratings, tags only); TMDB via the disk cache")
    ap.add_argument("--recent-from", type=int, default=2021, help="recent: first release year to add")
    ap.add_argument("--recent-until", default=None, help="recent: last release date to add (YYYY-MM-DD, default today)")
    ap.add_argument("--recent-pages", type=int, default=15, help="recent: TMDB discover pages (20 films) per release year")
    ap.add_argument("--recent-min-votes", type=int, default=100, help="recent: TMDB vote count floor per year")
    ap.add_argument("--recent-langs", default=RECENT_LANGS, help="recent: extra original languages (comma separated)")
    ap.add_argument("--recent-lang-pages", type=int, default=5, help="recent: discover pages per extra language")
    ap.add_argument("--recent-lang-min-votes", type=int, default=20, help="recent: TMDB vote count floor per extra language")
    ap.add_argument("--recent-cold", type=int, default=300,
                    help="recent: rated 2021-2023 films whose ratings are hidden for the second cold-start test (0 = skip)")
    ap.add_argument("--recent-cold-min-likes", type=int, default=30, help="recent: like floor for those films")
    ap.add_argument("--tmdb-cache", default=os.path.join(__import__("tempfile").gettempdir(), "swiftrecs-series-cache"),
                    help="recent: TMDB response cache folder (shared with tools/train_series.py)")
    ap.add_argument("--compare", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                      "model", "ease-hybrid.sqlite"),
                    help="recent: existing model file to score on the same test users and to mark NEW films against")
    ap.add_argument("--side-fallback", type=float, default=None, metavar="BETA",
                    help="recent: replace the EASE rows and in-links of films without ratings by tag cosine x log(1+likes)^BETA "
                         "(0.5 chosen on half of the 2021-2023 cold-start films); off by default")
    ap.add_argument("--side-in", type=int, default=15, help="fallback: rated films that link to each film without ratings")
    ap.add_argument("--side-in-scales", default="0.25,0.5,0.75,1",
                    help="fallback: weight factors to try for those links; the largest within --side-max-drop is kept")
    ap.add_argument("--side-max-drop", type=float, default=0.005,
                    help="fallback: largest allowed relative drop of exported recall@20 on test users")
    ap.add_argument("--dump-cold", default=None, help="recent: optional .npz with the 2021-2023 cold-start test data")
    ap.add_argument("--show-new-in", default="Dark Knight, The (2008);3 Idiots",
                    help="recent: films whose exported neighbours are searched for newly added films")
    ap.add_argument("--show", default="Dark Knight, The (2008);Inception (2010);Superbad (2007);Spirited Away;"
                                       "3 Idiots;Dangal;Parasite (2019);Godfather, The (1972)")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    rng = np.random.default_rng(a.seed)
    if a.recent and not a.hybrid:
        raise SystemExit("--recent needs --hybrid")
    if a.compare and os.path.exists(a.out) and os.path.samefile(a.out, a.compare):
        raise SystemExit(f"--out {a.out} is the --compare file; write the new model elsewhere")

    X, items, tmdb, titles = load(a.data, a.items, a.min_likes, a.like_at)
    if a.hybrid:
        hy = fetch_side_info_cached(tmdb, a) if a.recent else fetch_side_info(tmdb, a.regional_pages)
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
