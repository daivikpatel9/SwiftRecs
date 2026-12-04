"""Build a content-based "similar series" table from TMDB metadata and export it as a small SQLite file.

Series have no ratings data to learn from, so this is plain content similarity:

    tags per title  = genres, keywords, original language, origin country, creators,
                      top 4 cast, networks, decade and a "format" tag (half-hour / hour,
                      miniseries / long-running)
    weight per tag  = idf = log(n_titles / df), so rare tags count more
    groups          = each tag group (genres, keywords, ...) is compared on its own (cosine), and the
                      score is the weighted mean of those per-group cosines, so "creators weigh 3x genres"
                      means what it says; a missing group counts as 0, not as "ignore"
    similarity      = that score, times a mild popularity prior on the
                      neighbour (log vote count ** --pop-beta), so obscure near-duplicates do not crowd
                      out the series people actually watch

What the script does
  1. Collects a series catalogue from TMDB discover: the --top most-voted series plus up to
     --lang-pages pages per language the app cares about (LANG_NAMES in app/engine.py), keeping
     series with a poster and at least --min-votes votes (--min-votes-indian for Indian languages), and fetches details + keywords + credits.
  2. Builds the tag vectors (keywords in DULL_KEYWORDS are dropped; TV's combined genres are
     folded into the film genre ids, as the app does) and keeps each series' top --topk neighbours.
  3. Fetches the same fields for every film that is a src in model/ease-hybrid.sqlite and keeps its
     top --film-topk series neighbours. Films and series share one vocabulary: people are keyed by
     TMDB person id, so a film's director or writer matches the series they created.
  4. Evaluates against TMDB's own /tv/{id}/recommendations ("people also liked") as a proxy:
     for --eval-n random catalogue series, the share of TMDB's top 10 recommendations (that are in
     the catalogue) found in the series' top 40, next to two baselines: the most-voted series with
     the same first genre, and genres-only cosine (ties broken by vote count). --tune first tries a
     small grid of group weights on a separate random sample and keeps the best.
  5. Exports table sim(src_type, src, dst, w): src_type 'tv' or 'movie', dst always a TMDB tv id,
     w scaled so the largest weight in the file is 1.0, plus a meta table.

Raw TMDB responses are cached (gzipped JSON) under --work-dir, default a folder in the system temp
directory, so reruns cost no requests. The TMDB key comes from TMDB_API_KEY in the environment or the
repo's .env (as app/config.py reads it), else read-only from the app's settings table. The app package
itself is not imported, so nothing in data/ is written.

Usage
    python tools/train_series.py --out model/series-sim.sqlite [--tune]

Needs numpy, scipy and httpx.
"""
import argparse
import ast
import asyncio
import datetime
import gzip
import hashlib
import json
import os
import random
import sqlite3
import sys
import tempfile
import time

import numpy as np
import scipy.sparse as sp

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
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


# ---------------------------------------------------------------- app constants (read, not imported)

def engine_constants():
    """LANG_NAMES, DULL_KEYWORDS and TV_FOLD from app/engine.py, parsed so importing the app (and its database) is not needed."""
    src = open(os.path.join(ROOT, "app", "engine.py"), encoding="utf-8").read()
    want = {"LANG_NAMES", "DULL_KEYWORDS", "TV_FOLD"}
    out = {}
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and getattr(node.targets[0], "id", None) in want:
            out[node.targets[0].id] = ast.literal_eval(node.value)
    return out["LANG_NAMES"], out["DULL_KEYWORDS"], out["TV_FOLD"]


INDIAN = ("hi", "ta", "te", "ml", "kn", "bn", "mr", "pa")
INDIAN_ALL = set(INDIAN) | {"gu", "or", "as"}


def lang_group(lang):
    return "english" if lang == "en" else "indian" if lang in INDIAN_ALL else "other"


def tmdb_key():
    key = os.environ.get("TMDB_API_KEY", "").strip()
    env = os.path.join(ROOT, ".env")
    if not key and os.path.exists(env):
        for line in open(env, encoding="utf-8").read().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                if k.strip() == "TMDB_API_KEY":
                    key = v.strip()
    if not key:   # the key typed into the web interface, read without opening the app's database for writing
        p = os.path.join(os.environ.get("DATA_DIR", os.path.join(ROOT, "data")), "swiftrecs.db")
        if os.path.exists(p):
            try:
                con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
                row = con.execute("SELECT value FROM settings WHERE key='tmdb_api_key'").fetchone()
                con.close()
                key = (row[0] or "").strip() if row else ""
            except sqlite3.Error:
                pass
    return key


# ---------------------------------------------------------------- TMDB with an on-disk cache

class TMDB:
    def __init__(self, key, cache_dir, concurrency):
        import httpx
        self.key, self.dir = key, cache_dir
        self.sem = asyncio.Semaphore(concurrency)
        self.client = httpx.AsyncClient(base_url="https://api.themoviedb.org/3", timeout=30,
                                        limits=httpx.Limits(max_connections=concurrency))
        self.httpx = httpx
        self.hits = self.fetched = self.failed = 0

    def _path(self, path, params):
        k = path + "?" + "&".join(f"{p}={params[p]}" for p in sorted(params))
        h = hashlib.sha1(k.encode()).hexdigest()
        return os.path.join(self.dir, h[:2], h + ".json.gz")

    async def get(self, path, params=None):
        params = {k: str(v) for k, v in (params or {}).items()}
        f = self._path(path, params)
        if os.path.exists(f):
            self.hits += 1
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                return json.load(fh)
        async with self.sem:
            for attempt in range(6):
                try:
                    r = await self.client.get(path, params={**params, "api_key": self.key})
                except self.httpx.HTTPError:
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue
                if r.status_code == 429:
                    await asyncio.sleep(float(r.headers.get("retry-after") or 0) or 2.0 * (attempt + 1))
                    continue
                if r.status_code in (401, 403):
                    raise SystemExit(f"TMDB refused the key (HTTP {r.status_code}); check TMDB_API_KEY")
                if r.status_code in (200, 404):
                    body = r.json() if r.status_code == 200 else {}
                    os.makedirs(os.path.dirname(f), exist_ok=True)
                    tmp = f + ".tmp"
                    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
                        json.dump(body, fh, separators=(",", ":"))
                    os.replace(tmp, f)
                    self.fetched += 1
                    return body
                if r.status_code >= 500:
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue
                break
        self.failed += 1
        return None   # not cached: a later run tries again

    async def many(self, label, coros, every=1000):
        done = [0]

        async def one(c):
            out = await c
            done[0] += 1
            if done[0] % every == 0:
                log(f"  {label}: {done[0]:,}/{len(coros):,} (cache hits {self.hits:,}, fetched {self.fetched:,}, failed {self.failed})")
            return out
        return await asyncio.gather(*[one(c) for c in coros])

    async def discover_tv(self, pages, **params):
        base = {**params, "include_adult": "false", "sort_by": "vote_count.desc"}
        first = await self.get("/discover/tv", {**base, "page": 1})
        if first is None:
            raise SystemExit("TMDB is unreachable (discover failed); stopping")
        last = min(pages, int(first.get("total_pages") or 1), 500)
        rest = await asyncio.gather(*[self.get("/discover/tv", {**base, "page": p}) for p in range(2, last + 1)])
        out = []
        for b in [first] + rest:
            out += (b or {}).get("results") or []
        return out


DETAIL = {"append_to_response": "keywords,credits"}
FILM_WRITERS = {"Director", "Screenplay", "Writer", "Novel", "Author", "Story"}
KEEP = ("id", "name", "title", "original_name", "genres", "original_language", "origin_country", "created_by", "networks",
        "first_air_date", "release_date", "episode_run_time", "number_of_seasons", "status", "vote_average", "vote_count",
        "poster_path")


def slim(d):
    """Only the fields the model uses, so 20,000 parsed bodies stay small in memory (the disk cache keeps the raw body)."""
    if not d or not d.get("id"):
        return None
    out = {k: d.get(k) for k in KEEP}
    kw = d.get("keywords") or {}
    out["keywords"] = [{"id": k["id"], "name": k.get("name")} for k in (kw.get("results") or kw.get("keywords") or [])]
    cr = d.get("credits") or {}
    out["cast"] = [c["id"] for c in sorted(cr.get("cast") or [], key=lambda c: c.get("order", 99))[:4]]
    out["writers"] = sorted({c["id"] for c in cr.get("crew") or [] if c.get("job") in FILM_WRITERS})
    out["runtime_last"] = (d.get("last_episode_to_air") or {}).get("runtime")
    return out


async def details(api, kind, i):
    return slim(await api.get(f"/{kind}/{i}", DETAIL))


async def collect(a, api, lang_names):
    t = time.time()
    seen = {}

    def floor(lang):
        return a.min_votes_indian if lang in INDIAN_ALL else a.min_votes

    def add(results):
        n = 0
        for x in results:
            if x.get("id") and x["id"] not in seen and x.get("poster_path") and (x.get("vote_count") or 0) >= floor(x.get("original_language")):
                seen[x["id"]] = x
                n += 1
        return n

    n = add(await api.discover_tv(a.top // 20, **{"vote_count.gte": a.min_votes}))
    log(f"discover: {n:,} series from the most-voted pages")
    langs = [l for l in lang_names if l != "en"] + [l for l in INDIAN if l not in lang_names]
    for lang in langs:
        pages = a.lang_pages * (2 if lang in INDIAN_ALL else 1)
        found = await api.discover_tv(pages, with_original_language=lang, **{"vote_count.gte": floor(lang)})
        log(f"  discover {lang}: {len(found)} found, {add(found)} new")
    ids = sorted(seen)
    log(f"fetching details for {len(ids):,} series ...")
    dets = await api.many("series details", [details(api, "tv", i) for i in ids])
    series = [d for d in dets if d and d.get("id") and d.get("poster_path")
              and (d.get("vote_count") or 0) >= floor(d.get("original_language"))]
    log(f"series catalogue: {len(series):,} ({time.time() - t:.0f}s)")
    return series


async def fetch_films(api, ids):
    dets = await api.many("film details", [details(api, "movie", i) for i in ids], every=2000)
    return [d for d in dets if d and d.get("id")]


# ---------------------------------------------------------------- tags

GROUPS = ("g", "k", "l", "o", "p", "c", "n", "y", "f")
GROUP_NAMES = {"g": "genres", "k": "keywords", "l": "original language", "o": "origin country", "p": "creators (tv) / director + writers (film)",
               "c": "top 4 cast", "n": "networks", "y": "decade", "f": "format (runtime, miniseries / long-running)"}
# Chosen with --tune (2026-12-04) on a sample of 500 series separate from the evaluation sample. Networks, decade and
# format scored no better at 0 than at any weight tried, so they are off but kept for experiments (--weights n=0.5,...).
DEFAULT_WEIGHTS = {"g": 2.0, "k": 5.0, "l": 0.5, "o": 0.5, "p": 1.5, "c": 1.0, "n": 0.0, "y": 0.0, "f": 0.0}
def title_tags(d, kind, dull, fold):
    """Set of tags for one TMDB details body (kind 'tv' or 'movie')."""
    t = set()
    for g in d.get("genres") or []:
        for gid in fold.get(g["id"], [g["id"]]):
            t.add(f"g:{gid}")
    t |= {f"k:{k['id']}" for k in d["keywords"] if (k.get("name") or "").lower() not in dull}
    if d.get("original_language"):
        t.add(f"l:{d['original_language']}")
    t |= {f"o:{c}" for c in (d.get("origin_country") or [])}
    if kind == "tv":
        t |= {f"p:{c['id']}" for c in d.get("created_by") or []}
        t |= {f"n:{n['id']}" for n in d.get("networks") or []}
    else:
        t |= {f"p:{c}" for c in d["writers"]}
    t |= {f"c:{c}" for c in d["cast"]}
    date = d.get("first_air_date") or d.get("release_date") or ""
    if date[:4].isdigit():
        t.add(f"y:{int(date[:3])}0s")
    if kind == "tv":
        rt = (d.get("episode_run_time") or [None])[0] or d.get("runtime_last")
        if rt:
            t.add("f:short" if rt <= 35 else "f:long")
        seasons = d.get("number_of_seasons") or 0
        if seasons == 1 and d.get("status") in ("Ended", "Canceled"):
            t.add("f:mini")
        elif seasons >= 5:
            t.add("f:longrun")
    return t


def build_vocab(all_tags, min_df=2):
    n = len(all_tags)
    df = {}
    for t in all_tags:
        for x in t:
            df[x] = df.get(x, 0) + 1
    vocab = sorted(x for x, c in df.items() if c >= min_df)
    idx = {x: k for k, x in enumerate(vocab)}
    idf = np.array([np.log(n / df[x]) for x in vocab], dtype=np.float32)
    grp = np.array([GROUPS.index(x.split(":", 1)[0]) for x in vocab], dtype=np.int32)
    log(f"vocabulary: {len(vocab):,} tags kept (of {len(df):,}, df >= {min_df}) over {n:,} titles; "
        + ", ".join(f"{g}={int((grp == i).sum())}" for i, g in enumerate(GROUPS)))
    return idx, idf, grp


def tag_matrix(tags, idx, idf, grp, weights):
    """Titles x tags: idf values, each tag group L2-normalised and scaled by sqrt(weight / sum of weights).

    The dot product of two rows is then sum_g W_g cos_g / sum_g W_g: a weighted mean of per-group cosines. Rows are not
    renormalised afterwards, so a title with few tags (no keywords, no cast) scores lower against everything instead of
    becoming a "hub" that matches every title sharing its one genre."""
    rows, cols = [], []
    for i, t in enumerate(tags):
        for x in t:
            k = idx.get(x)
            if k is not None:
                rows.append(i); cols.append(k)
    cols = np.array(cols, dtype=np.int64)
    rows = np.array(rows, dtype=np.int64)
    vals = idf[cols].astype(np.float64)
    g = grp[cols]
    # per (row, group) norm
    key = rows * len(GROUPS) + g
    sq = np.bincount(key, weights=vals ** 2, minlength=len(tags) * len(GROUPS))
    vals = vals / np.sqrt(np.maximum(sq[key], 1e-12))
    wv = np.array([weights[x] for x in GROUPS], dtype=np.float64)
    vals *= np.sqrt(wv / max(wv.sum(), 1e-12))[g]
    return sp.csr_matrix((vals.astype(np.float32), (rows, cols)), shape=(len(tags), len(idx)))


def neighbours(Q, S, k, prior=None, self_ids=None, chunk=1000):
    """Top-k columns of Q S^T per row, optionally times prior[col].

    Returns (idx, score) arrays of shape (rows, k), sorted by score, zeros where fewer than k positive."""
    ST = S.T.tocsc()
    out_i = np.zeros((Q.shape[0], k), dtype=np.int32)
    out_w = np.zeros((Q.shape[0], k), dtype=np.float32)
    for s in range(0, Q.shape[0], chunk):
        D = (Q[s:s + chunk] @ ST).toarray()
        if prior is not None:
            D *= prior[None, :]
        if self_ids is not None:
            r = np.arange(D.shape[0])
            D[r, self_ids[s:s + chunk]] = -1.0
        top = np.argpartition(-D, k, axis=1)[:, :k]
        tv = np.take_along_axis(D, top, axis=1)
        order = np.argsort(-tv, axis=1)
        out_i[s:s + chunk] = np.take_along_axis(top, order, axis=1)
        out_w[s:s + chunk] = np.take_along_axis(tv, order, axis=1)
    out_w[out_w < 0] = 0
    return out_i, out_w


def pop_prior(votes, beta):
    lv = np.log1p(np.asarray(votes, dtype=np.float64))
    return ((lv / lv.max()) ** beta).astype(np.float32)


# ---------------------------------------------------------------- evaluation

def proxy_truth(recs, pos, sample, top=10):
    """For each sampled series index: TMDB's top `top` recommendations that are in the catalogue (as catalogue indices)."""
    truth = {}
    for i, b in zip(sample, recs):
        ids = [pos[x] for x in b if x in pos and pos[x] != i][:top]
        if ids:
            truth[i] = ids
    return truth


def proxy_score(nb_idx, truth, langs, k=40):
    hit, tot = {"all": 0}, {"all": 0}
    for i, want in truth.items():
        got = set(nb_idx[i][:k].tolist())
        h = sum(w in got for w in want)
        g = lang_group(langs[i])
        for key in ("all", g):
            hit[key] = hit.get(key, 0) + h
            tot[key] = tot.get(key, 0) + len(want)
    return {g: (hit[g] / tot[g] if tot[g] else float("nan"), hit[g], tot[g]) for g in ("all", "english", "indian", "other") if g in tot}


def baseline_genre_pop(series, votes, k=40):
    first = [((d.get("genres") or [{}])[0]).get("id") for d in series]
    order = np.argsort(-np.asarray(votes))
    by = {}
    for j in order:
        by.setdefault(first[j], []).append(j)
    out = np.zeros((len(series), k), dtype=np.int32)
    for i in range(len(series)):
        lst = [j for j in by.get(first[i], [])[:k + 1] if j != i][:k]
        lst += [j for j in order[:k + 1] if j != i and j not in lst][:k - len(lst)]
        out[i] = lst[:k]
    return out


def fmt_eval(name, r):
    return f"  {name:34s} " + "  ".join(f"{g}={v[0]:.3f} ({v[1]}/{v[2]})" for g, v in r.items())


# ---------------------------------------------------------------- export

def export(path, tv_ids, nb_tv, w_tv, film_ids, nb_f, w_f, meta):
    scale = float(max(w_tv.max(), w_f.max() if len(w_f) else 0))
    rows = []
    for src_type, srcs, nb, w in (("tv", tv_ids, nb_tv, w_tv), ("movie", film_ids, nb_f, w_f)):
        ws = np.round(w / scale, 4)
        for r in range(len(srcs)):
            for c in range(nb.shape[1]):
                if ws[r, c] > 0:
                    rows.append((src_type, int(srcs[r]), int(tv_ids[nb[r, c]]), float(ws[r, c])))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if os.path.exists(path):
        os.remove(path)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE sim(src_type TEXT NOT NULL, src INTEGER NOT NULL, dst INTEGER NOT NULL, w REAL NOT NULL)")
    con.executemany("INSERT INTO sim VALUES(?,?,?,?)", sorted(rows))
    con.execute("CREATE INDEX sim_src ON sim(src_type, src)")
    con.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
    n_tv = sum(r[0] == "tv" for r in rows)
    meta = {**meta, "rows": str(len(rows)), "rows_tv": str(n_tv), "rows_movie": str(len(rows) - n_tv),
            "weight_scale": f"w = score / {scale:.6g} (largest weight in the file = 1.0; tv and movie sources share one scale)"}
    con.executemany("INSERT INTO meta VALUES(?,?)", [(k, v if isinstance(v, str) else json.dumps(v)) for k, v in meta.items()])
    con.commit()
    con.execute("VACUUM")
    con.close()
    log(f"wrote {path}: {len(rows):,} rows ({n_tv:,} tv, {len(rows) - n_tv:,} movie), {os.path.getsize(path) / 1e6:.1f} MB")


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=os.path.join(ROOT, "model", "series-sim.sqlite"), help="SQLite file to write")
    ap.add_argument("--film-model", default=os.path.join(ROOT, "model", "ease-hybrid.sqlite"),
                    help="film model whose src films get series neighbours")
    ap.add_argument("--work-dir", default=os.path.join(tempfile.gettempdir(), "swiftrecs-series-cache"),
                    help="cache folder for raw TMDB responses (default: in the system temp folder)")
    ap.add_argument("--top", type=int, default=6000, help="most-voted series to take from TMDB discover")
    ap.add_argument("--lang-pages", type=int, default=15, help="discover pages per extra language (x2 for Indian languages)")
    ap.add_argument("--min-votes", type=int, default=20)
    ap.add_argument("--min-votes-indian", type=int, default=5,
                    help="vote floor for Indian-language series, which TMDB users rarely vote on")
    ap.add_argument("--topk", type=int, default=40, help="neighbours kept per series")
    ap.add_argument("--film-topk", type=int, default=15, help="series neighbours kept per film")
    ap.add_argument("--concurrency", type=int, default=20)
    ap.add_argument("--weights", default="", help="group weights, e.g. 'g=1,k=2,p=2.5' (others keep their defaults)")
    ap.add_argument("--pop-beta", type=float, default=0.5, help="exponent of the neighbour's log-vote-count prior (0 = off)")
    ap.add_argument("--eval-n", type=int, default=500)
    ap.add_argument("--tune", action="store_true", help="try a grid of weights on a separate sample first")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--show", default="Breaking Bad;The Office;Dark;Squid Game;Attack on Titan;Mirzapur;The Family Man;"
                                       "Money Heist;Succession;Sacred Games;Kota Factory;Panchayat")
    ap.add_argument("--show-films", default="155,27205,496243,129,256040,238", help="TMDB film ids to print series for")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    lang_names, dull, fold = engine_constants()
    weights = dict(DEFAULT_WEIGHTS)
    for part in filter(None, a.weights.split(",")):
        g, v = part.split("=")
        weights[g.strip()] = float(v)
    key = tmdb_key()
    if not key:
        raise SystemExit("No TMDB key: set TMDB_API_KEY (environment or .env) or enter it in the app's settings")
    cache = os.path.join(a.work_dir, "tmdb")
    os.makedirs(cache, exist_ok=True)
    log(f"TMDB cache: {cache}")
    con = sqlite3.connect(f"file:{a.film_model}?mode=ro", uri=True)
    film_src = [r[0] for r in con.execute("SELECT DISTINCT src FROM sim ORDER BY src")]
    con.close()
    rng = random.Random(a.seed)

    async def fetch_all():
        api = TMDB(key, cache, a.concurrency)
        try:
            series = await collect(a, api, lang_names)
            pos = {d["id"]: i for i, d in enumerate(series)}
            ids = list(range(len(series)))
            rng.shuffle(ids)
            ev = sorted(ids[:a.eval_n])
            tu = sorted(ids[a.eval_n:2 * a.eval_n]) if a.tune else []
            log(f"fetching TMDB recommendations for {len(ev) + len(tu):,} sampled series ...")
            async def rec(i):
                b = await api.get(f"/tv/{series[i]['id']}/recommendations", {"page": 1})
                return [x["id"] for x in (b or {}).get("results") or [] if x.get("id")]
            recs = await api.many("recommendations", [rec(i) for i in ev + tu], every=250)
            log(f"fetching details for {len(film_src):,} films from {os.path.basename(a.film_model)} ...")
            films = await fetch_films(api, film_src)
            log(f"TMDB: {api.hits:,} cache hits, {api.fetched:,} fetched, {api.failed} failed")
            return series, pos, ev, tu, recs, films
        finally:
            await api.client.aclose()

    t_fetch = time.time()
    series, pos, ev, tu, recs, films = asyncio.run(fetch_all())
    t_fetch = time.time() - t_fetch
    t_model = time.time()
    tv_ids = np.array([d["id"] for d in series], dtype=np.int64)
    film_ids = np.array([d["id"] for d in films], dtype=np.int64)
    names = [d.get("name") or d.get("original_name") or "" for d in series]
    langs = [d.get("original_language") or "" for d in series]
    votes = np.array([d.get("vote_count") or 0 for d in series])
    groups = np.array([lang_group(l) for l in langs])
    log("series languages: " + ", ".join(f"{g}={int((groups == g).sum())}" for g in ("english", "indian", "other"))
        + "; top: " + ", ".join(f"{l}={c}" for l, c in sorted({l: langs.count(l) for l in set(langs)}.items(), key=lambda x: -x[1])[:12]))
    tv_tags = [title_tags(d, "tv", dull, fold) for d in series]
    film_tags = [title_tags(d, "movie", dull, fold) for d in films]
    idx, idf, grp = build_vocab(tv_tags + film_tags)
    self_ids = np.arange(len(series))

    ev_truth = proxy_truth(recs[:len(ev)], pos, ev)
    tu_truth = proxy_truth(recs[len(ev):], pos, tu)
    log(f"evaluation sample: {len(ev_truth)} of {len(ev)} series have TMDB recommendations in the catalogue "
        f"({sum(map(len, ev_truth.values()))} pairs)")

    def model(w, beta, rows=None):
        X = tag_matrix(tv_tags, idx, idf, grp, w)
        prior = pop_prior(votes, beta) if beta else None
        Q = X if rows is None else X[rows]
        s = self_ids if rows is None else self_ids[rows]
        return X, neighbours(Q, X, a.topk, prior, s)

    def score_rows(w, beta, truth):
        rows = np.array(sorted(truth))
        _, (nb, _) = model(w, beta, rows)
        full = np.zeros((len(series), a.topk), dtype=np.int32)
        full[rows] = nb
        return proxy_score(full, truth, langs)

    tune_log = []
    if a.tune and tu_truth:
        log(f"tuning on a separate sample of {len(tu_truth)} series ...")
        cands = []
        for k in (2.0, 3.0, 5.0):
            for p in (1.5, 3.0, 5.0):
                for c in (1.0, 2.0):
                    for beta in (0.5, 1.0, 2.0):
                        cands.append(({**weights, "k": k, "p": p, "c": c}, beta))
        best = None
        for w, beta in cands:
            r = score_rows(w, beta, tu_truth)
            tune_log.append((w, beta, r["all"][0]))
            if best is None or r["all"][0] > best[2]:
                best = (w, beta, r["all"][0])
        log(f"  step 1 best: {best[2]:.4f} k={best[0]['k']} p={best[0]['p']} c={best[0]['c']} beta={best[1]}")
        w0, beta = best[0], best[1]
        for g in ("g", "l", "o", "n", "y", "f"):
            for f in (0.0, 0.5, 2.0):
                w = {**w0, g: w0[g] * f}
                r = score_rows(w, beta, tu_truth)
                tune_log.append((w, beta, r["all"][0]))
                if r["all"][0] > best[2] + 0.002:
                    best = (w, beta, r["all"][0])
                    w0 = w
        weights, a.pop_beta = best[0], best[1]
        log(f"  tuned weights: {weights} pop_beta={a.pop_beta} (tuning-sample hit rate {best[2]:.4f})")

    log(f"weights: {weights}  pop_beta={a.pop_beta}")
    X, (nb_tv, w_tv) = model(weights, a.pop_beta)
    F = tag_matrix(film_tags, idx, idf, grp, weights)
    prior = pop_prior(votes, a.pop_beta) if a.pop_beta else None
    nb_f, w_f = neighbours(F, X, a.film_topk, prior)
    log(f"neighbours: {len(series):,} series x {a.topk}, {len(films):,} films x {a.film_topk} ({time.time() - t_model:.0f}s)")

    # ---- evaluation on the held-out sample
    gonly = {**{g: 0.0 for g in GROUPS}, "g": 1.0}
    Xg = tag_matrix(tv_tags, idx, idf, grp, gonly)
    tie = pop_prior(votes, 1.0) * 1e-3   # genres-only cosine has many ties: break them by vote count
    nb_g, _ = neighbours(Xg, Xg, a.topk, 1.0 + tie, self_ids)
    res = {"same first genre, most voted": proxy_score(baseline_genre_pop(series, votes, a.topk), ev_truth, langs),
           "genres-only cosine": proxy_score(nb_g, ev_truth, langs),
           "content tags, no popularity prior": score_rows(weights, 0.0, ev_truth),
           "content tags (exported)": proxy_score(nb_tv, ev_truth, langs)}
    print(f"\nProxy evaluation: share of TMDB's top-10 /recommendations (in catalogue) found in the top {a.topk}, "
          f"{len(ev_truth)} random series:")
    for k, v in res.items():
        print(fmt_eval(k, v))

    def label(i):
        d = series[i]
        y = (d.get("first_air_date") or "")[:4]
        return f"{names[i]} ({y}) [{langs[i]}]"

    shown = {}
    print("\nSeries -> top 8 series neighbours:")
    for q in [s.strip() for s in a.show.split(";") if s.strip()]:
        hits = [i for i, n in enumerate(names) if n.lower() == q.lower()]
        if not hits:
            print(f"  {q}: not in the catalogue")
            continue
        i = max(hits, key=lambda j: votes[j])
        lst = [f"{label(j)} {w:.2f}" for j, w in zip(nb_tv[i][:8], w_tv[i][:8] / w_tv.max())]
        shown[label(i)] = lst
        print(f"  {label(i)}:\n      " + "\n      ".join(lst))
    fpos = {int(x): i for i, x in enumerate(film_ids)}
    print("\nFilm -> top 8 series:")
    for fid in [int(x) for x in a.show_films.split(",") if x.strip()]:
        if fid not in fpos:
            print(f"  film {fid}: not fetched")
            continue
        i = fpos[fid]
        d = films[i]
        fl = f"{d.get('title')} ({(d.get('release_date') or '')[:4]}) [{d.get('original_language')}]"
        lst = [f"{label(j)} {w:.2f}" for j, w in zip(nb_f[i][:8], w_f[i][:8] / w_tv.max())]
        shown[fl] = lst
        print(f"  {fl}:\n      " + "\n      ".join(lst))

    # how concentrated are the neighbour lists? (does one kind of series show up everywhere)
    indeg = np.bincount(nb_tv[w_tv > 0].ravel(), minlength=len(series))
    hubs = np.argsort(-indeg)[:10]
    print("\nMost frequent neighbours (in-degree over all series lists): "
          + "; ".join(f"{label(j)} x{indeg[j]}" for j in hubs))
    anime = np.array([l == "ja" and "g:16" in t for l, t in zip(langs, tv_tags)])
    share_anime = float(anime[nb_tv[~anime][:, :10]].mean())
    print(f"anime share of top-10 neighbours of non-anime series: {share_anime:.3f} (anime = {anime.mean():.3f} of the catalogue)")

    years = [int(d["first_air_date"][:4]) for d in series if (d.get("first_air_date") or "")[:4].isdigit()]
    meta = {
        "source": "TMDB metadata (discover, details, keywords, credits); evaluation against TMDB /tv/{id}/recommendations",
        "method": ("content-based: idf-weighted tags (log(n/df), df over series + films, df >= 2); score = weighted mean over tag "
                   "groups of the per-group cosine (weights below), times the neighbour's (log1p(votes)/max) ** pop_beta"),
        "tag_weights": {GROUP_NAMES[g]: weights[g] for g in GROUPS},
        "pop_beta": f"{a.pop_beta:g}",
        "dull_keywords_dropped": "DULL_KEYWORDS from app/engine.py",
        "items": str(len(series)), "films": str(len(films)), "tags": str(len(idx)),
        "items_by_language_group": {g: int((groups == g).sum()) for g in ("english", "indian", "other")},
        "topk_tv": str(a.topk), "topk_movie": str(a.film_topk), "min_votes": str(a.min_votes), "min_votes_indian": str(a.min_votes_indian),
        "trained": datetime.date.today().isoformat(), "newest_year": str(max(years)) if years else "",
        "evaluation": {"what": f"share of TMDB's top 10 recommendations (in catalogue) found in the top {a.topk} neighbours, "
                               f"{len(ev_truth)} random catalogue series",
                       **{k: {g: round(v[0], 4) for g, v in r.items()} for k, r in res.items()}},
        "meaning": ("sim(src_type, src, dst, w): liking TMDB title src (src_type 'tv' or 'movie') adds w to the score of "
                    "TMDB tv series dst; all weights are positive"),
    }
    if tune_log:
        meta["tuning"] = f"{len(tune_log)} weight settings tried on a separate sample of {len(tu_truth)} series; best kept"
    export(a.out, tv_ids, nb_tv, w_tv, film_ids, nb_f, w_f, meta)
    log(f"done. TMDB phase {t_fetch:.0f}s, model + evaluation {time.time() - t_model:.0f}s, peak memory ~{peak_mem_gb():.2f} GB")


if __name__ == "__main__":
    sys.exit(main())
