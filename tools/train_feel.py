"""Build "feel" scales for films (how a film feels to watch) from the MovieLens Tag Genome and export them as a small SQLite file.

The Tag Genome (Vig, Sen & Riedl 2012) gives every film a relevance in 0..1 for each of 1,128 tags,
learned from user tags, ratings and reviews. A feel scale is a contrast between two poles of tags:

    raw(film, scale) = weighted mean relevance of the positive-pole tags
                     - weighted mean relevance of the negative-pole tags
    (each tag is first z-scored across films, so rare and common tags count equally; for scales marked
     dehalo the film's overall tag level, its "halo", is regressed out, see score_scales)
    value            = percentile rank of raw across all exported films, 0..1
                       (0.5 = a typical film; scales are comparable with one another)

So "I liked the pacing of X" becomes "films whose 'pace' value is close to X's".

Besides the named scales, every film gets a compact vector of the whole genome: the 1,128 relevance
columns are standardised (z-scores) and reduced to --dims dimensions with a truncated SVD. Compare
vectors with cosine similarity for a general "feels like" neighbour, or use them as the regression
target when the scales are extended to newer titles from text.

What the script does
  1. Reads genome-scores.csv, genome-tags.csv, links.csv, movies.csv and the movieId column of
     ratings.csv straight from the MovieLens 25M zip (nothing is extracted or executed).
  2. Keeps genome films with a TMDB id (one MovieLens film per TMDB id, the most-rated one).
  3. Scores each film on each scale in SCALES and converts to percentiles.
  4. Checks each scale is not a stand-in for genre or popularity: Pearson correlation of the
     percentile with each main genre (0/1) and with log rating count / mean rating, plus the
     scale x scale correlation matrix (pairs with |r| > 0.85 are flagged as near-duplicates).
  5. Truncated SVD of the standardised genome matrix (--dims components).
  6. Extension to titles outside the genome (newer films, every series), unless --genome-only:
     a. Fetches TMDB details + keywords for every genome film, every film in model/ease-hybrid.sqlite,
        the most-voted films per year from --new-from on (plus Indian-language pages), every series in
        model/series-sim.sqlite, and optionally user reviews (--reviews). The TMDB client and its
        on-disk cache are those of tools/train_series.py, so reruns cost no requests.
     b. Text per title = genres (TV genres folded into film genres), tagline, overview, keywords.
        Features: a sentence embedding of that text (an ONNX model run with onnxruntime, embeddings
        cached in --feat-dir), or TF-IDF + truncated SVD (LSA) of it (--text lsa), and idf-weighted
        keyword / genre / language indicators.
     c. Ridge regression (alpha per target by generalised cross-validation) onto the raw (pre-
        percentile) scale scores and the genome vector, trained on the genome films. Predictions are
        mapped to percentiles through the distribution of 5-fold held-out predictions.
     d. Held-out evaluation on genome films: 5-fold and a time split (train <= --time-cut, test up to
        2019); --experiments compares feature sets and runs the review experiment on a sample.
        Scales whose held-out Spearman is below --min-spearman are stored as "not estimated".
  7. Exports one row per title: feel(media_type, tmdb_id, s, v, est) with s = one uint8 per scale
     (percentile * 254, 255 = not estimated), v = int8 unit vector * 127, est = 0 genome / 1 estimated;
     scale order, quantisation and held-out correlations are in meta.
  8. Prints sanity lists: genome extremes and reference films, and for estimated titles the scales of
     a list of series and recent films with their nearest genome films, plus per-scale extremes among
     well-known series.

Usage
    python -I tools/train_feel.py --zip data/movielens-25m/ml-25m.zip --out model/feel.sqlite [--experiments]

Reading a row back: percentiles = np.frombuffer(s, np.uint8) / 254 (255 = not estimated);
vector = np.frombuffer(v, np.int8) / 127 (unit length up to rounding; compare with cosine).

Needs numpy, pandas, scipy and httpx; onnxruntime and tokenizers for the sentence embedding
(model files in data/models/<name>/: model.onnx, tokenizer.json, config.json).

Data: F. Maxwell Harper and Joseph A. Konstan. 2015. The MovieLens Datasets:
History and Context. ACM Transactions on Interactive Intelligent Systems (TiiS)
5, 4, Article 19 (December 2015). https://doi.org/10.1145/2827872
Tag Genome: Jesse Vig, Shilad Sen and John Riedl. 2012. The Tag Genome: Encoding
Community Knowledge to Support Novel Interaction. ACM TiiS 2, 3, Article 13.
https://doi.org/10.1145/2362394.2362395
MovieLens data is provided by GroupLens Research under its own licence (no
redistribution of the raw data; cite the papers above).
"""
import argparse
import asyncio
import datetime
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
import zipfile

import numpy as np
import pandas as pd

CITATION = ("F. Maxwell Harper and Joseph A. Konstan. 2015. The MovieLens Datasets: History and Context. "
            "ACM Transactions on Interactive Intelligent Systems (TiiS) 5, 4, Article 19. https://doi.org/10.1145/2827872")
GENOME_CITATION = ("Jesse Vig, Shilad Sen and John Riedl. 2012. The Tag Genome: Encoding Community Knowledge to Support "
                   "Novel Interaction. ACM TiiS 2, 3, Article 13. https://doi.org/10.1145/2362394.2362395")
T0 = time.time()

# Each scale: name, labels for its two poles, and the genome tags (exact names) with weights.
# The value is high when the film sits at the "pos" pole.
SCALES = [
    {"name": "pace", "pos_label": "fast-paced", "neg_label": "slow, unhurried",
     "pos": {"fast paced": 2, "action packed": 1, "exciting": 1},
     "neg": {"slow": 1, "slow paced": 2, "meditative": 1, "reflective": 1}},
    {"name": "tone", "dehalo": True, "pos_label": "dark, bleak", "neg_label": "light, feel-good",
     "pos": {"dark": 2, "bleak": 1, "depressing": 1, "disturbing": 1, "grim": 1},
     "neg": {"light": 1, "feel-good": 1, "feel good movie": 1, "fun": 1, "heartwarming": 1, "happy ending": 1,
             "sweet": 1}},
    {"name": "tension", "dehalo": True, "pos_label": "tense, suspenseful", "neg_label": "relaxed, easy-going",
     "pos": {"suspense": 1, "suspenseful": 1, "tense": 2, "intense": 1, "claustrophobic": 1, "paranoid": 1},
     "neg": {"light": 1, "whimsical": 1, "sweet": 1, "reflective": 1}},
    {"name": "humour", "pos_label": "funny", "neg_label": "serious",
     "pos": {"funny": 1, "hilarious": 1, "very funny": 1, "humorous": 1, "witty": 1, "funny as hell": 1},
     "neg": {"tragedy": 1, "earnest": 1}},
    {"name": "complexity", "dehalo": True, "pos_label": "intricate, puzzling", "neg_label": "simple, predictable",
     "pos": {"complicated plot": 1, "twist ending": 1, "plot twist": 1, "mindfuck": 1,
             "non-linear": 1, "nonlinear": 1, "confusing": 1, "tricky": 1},
     "neg": {"predictable": 2, "simple": 1}},
    {"name": "emotion", "pos_label": "emotional, moving", "neg_label": "cool, detached",
     "pos": {"emotional": 1, "touching": 1, "sentimental": 1, "tear jerker": 1, "moving": 1, "poignant": 1,
             "heartbreaking": 1},
     "neg": {"deadpan": 1, "cynical": 1, "silly": 1}},
    {"name": "violence", "dehalo": True, "pos_label": "violent, brutal", "neg_label": "gentle",
     "pos": {"violent": 2, "violence": 1, "bloody": 1, "gore": 1, "gory": 1, "brutality": 1},
     "neg": {"cute": 1, "sweet": 1, "kids and family": 1}},
    {"name": "visual", "dehalo": True, "pos_label": "visually striking, stylised", "neg_label": "plain-looking",
     "pos": {"visually stunning": 1, "stylized": 1, "stylish": 1, "visuals": 1, "amazing cinematography": 1},
     "neg": {"low budget": 1, "handycam": 1, "made for tv": 1}},
    {"name": "realism", "dehalo": True, "pos_label": "grounded, realistic", "neg_label": "surreal, fantastical, over the top",
     "pos": {"realistic": 2, "based on a true story": 1, "true story": 1, "honest": 1},
     "neg": {"surreal": 1, "fantasy": 1, "over the top": 1, "dreamlike": 1, "bizarre": 1, "unrealistic": 1}},
    {"name": "dialogue", "dehalo": True, "pos_label": "dialogue-driven", "neg_label": "action-driven",
     "pos": {"dialogue driven": 2, "dialogue": 1, "talky": 1, "great dialogue": 1, "entirely dialogue": 1},
     "neg": {"action": 1, "action packed": 1, "fight scenes": 1, "explosions": 1, "good action": 1}},
]

GENRES = ["Action", "Adventure", "Animation", "Children", "Comedy", "Crime", "Documentary", "Drama",
          "Fantasy", "Horror", "Musical", "Mystery", "Romance", "Sci-Fi", "Thriller", "War", "Western"]

# TMDB ids of the reference films printed in the sanity output (title is only a label).
REFERENCE = [(76341, "Mad Max: Fury Road"), (245891, "John Wick"), (155, "The Dark Knight"), (27205, "Inception"),
             (62, "2001: A Space Odyssey"), (153, "Lost in Translation"), (370755, "Paterson"),
             (76, "Before Sunrise"), (8363, "Superbad"), (120467, "The Grand Budapest Hotel"), (807, "Se7en"),
             (641, "Requiem for a Dream"), (194, "Amélie"), (244786, "Whiplash"), (64690, "Drive"),
             (335984, "Blade Runner 2049"), (20453, "3 Idiots"), (19666, "Lagaan"),
             (117691, "Gangs of Wasseypur"), (360814, "Dangal")]
NEIGHBOUR_DEMO = [76341, 62, 153, 120467, 20453]


def log(*a):
    print(f"[{time.time() - T0:7.1f}s]", *a, flush=True)


# ---------------------------------------------------------------- data

def load(zip_path):
    z = zipfile.ZipFile(zip_path)
    root = next(n for n in z.namelist() if n.endswith("genome-scores.csv")).rsplit("/", 1)[0]

    def rd(name, **kw):
        with z.open(f"{root}/{name}") as f:
            return pd.read_csv(f, **kw)

    tags = rd("genome-tags.csv")
    log("reading genome-scores.csv ...")
    gs = rd("genome-scores.csv", dtype={"movieId": np.int32, "tagId": np.int32, "relevance": np.float32})
    log("reading ratings.csv (movieId, rating) ...")
    r = rd("ratings.csv", usecols=[1, 2], dtype={"movieId": np.int32, "rating": np.float32})
    stats = r.groupby("movieId").rating.agg(["size", "mean"])
    del r
    links = rd("links.csv", dtype={"imdbId": str}).dropna(subset=["tmdbId"])
    links["tmdbId"] = links.tmdbId.astype(np.int64)
    movies = rd("movies.csv")

    mids = np.sort(gs.movieId.unique())
    tag_ids = tags.tagId.to_numpy()
    row = pd.Series(np.arange(len(mids)), index=mids)
    col = pd.Series(np.arange(len(tag_ids)), index=tag_ids)
    G = np.full((len(mids), len(tag_ids)), np.nan, dtype=np.float32)
    G[row[gs.movieId].to_numpy(), col[gs.tagId].to_numpy()] = gs.relevance.to_numpy()
    del gs
    if np.isnan(G).any():
        raise SystemExit("genome matrix has gaps (expected every film x every tag)")
    log(f"genome: {G.shape[0]:,} films x {G.shape[1]:,} tags")

    df = pd.DataFrame({"movieId": mids})
    df = df.merge(links[["movieId", "tmdbId"]], on="movieId", how="left")
    df = df.merge(movies, on="movieId", how="left")
    df["n_ratings"] = stats["size"].reindex(df.movieId).fillna(0).to_numpy().astype(np.int64)
    df["mean_rating"] = stats["mean"].reindex(df.movieId).to_numpy()
    keep = df.tmdbId.notna() & (df.tmdbId > 0)
    # one MovieLens film per TMDB id: the most-rated one
    order = df[keep].sort_values("n_ratings", ascending=False)
    first = order.drop_duplicates("tmdbId").index.to_numpy()
    dropped_no_tmdb = int((~keep).sum())
    dropped_dupe = int(keep.sum() - len(first))
    first = np.sort(first)
    df = df.loc[first].reset_index(drop=True)
    G = G[first]
    df["tmdbId"] = df.tmdbId.astype(np.int64)
    df["year"] = df.title.str.extract(r"\((\d{4})\)\s*$")[0].astype(float)
    log(f"kept {len(df):,} films with a TMDB id ({dropped_no_tmdb} without, {dropped_dupe} duplicate TMDB ids dropped)")
    return G, tags.tag.tolist(), df


# ---------------------------------------------------------------- scales

def percentile(x):
    """Rank-based percentile in 0..1 (ties share their mean rank)."""
    ranks = pd.Series(x).rank(method="average").to_numpy()
    return (ranks - 1) / (len(x) - 1)


def score_scales(G, tag_names):
    idx = {t: i for i, t in enumerate(tag_names)}
    missing = [t for s in SCALES for t in list(s["pos"]) + list(s["neg"]) if t not in idx]
    if missing:
        raise SystemExit(f"unknown genome tags: {missing}")
    # "halo": a film's mean z-score over all 1,128 tags. Well-known, acclaimed films get high relevance
    # on many tags at once (r = 0.44 with mean rating), which leaks into scales whose poles differ in
    # how "acclaimed" their tags sound (e.g. 'twist ending' vs 'predictable'). For scales marked
    # dehalo the linear effect of the halo is removed before ranking.
    Gm = G.astype(np.float64)
    halo = ((Gm - Gm.mean(0)) / np.maximum(Gm.std(0), 1e-9)).mean(1)
    del Gm
    raw, val = {}, {}
    for s in SCALES:
        def pole(d):
            d = {t: w for t, w in d.items() if w > 0}
            if not d:
                return np.zeros(G.shape[0], dtype=np.float64)
            w = np.array(list(d.values()), dtype=np.float64)
            X = G[:, [idx[t] for t in d]].astype(np.float64)
            X = (X - X.mean(0)) / np.maximum(X.std(0), 1e-9)   # each tag on the same footing
            return X @ w / w.sum()
        r = pole(s["pos"]) - pole(s["neg"])
        if s.get("dehalo"):
            r = r - np.polyfit(halo, r, 1)[0] * halo
        raw[s["name"]] = r
        val[s["name"]] = percentile(r)
    return raw, val


def checks(val, df):
    names = list(val)
    V = np.column_stack([val[n] for n in names])
    genre_r = {}
    for g in GENRES:
        y = df.genres.fillna("").str.split("|").apply(lambda gs: g in gs).to_numpy().astype(float)
        if y.std() == 0:
            continue
        genre_r[g] = {n: float(np.corrcoef(V[:, i], y)[0, 1]) for i, n in enumerate(names)}
    lc = np.log1p(df.n_ratings.to_numpy().astype(float))
    mr = df.mean_rating.fillna(df.mean_rating.mean()).to_numpy()
    pop_r = {n: float(np.corrcoef(V[:, i], lc)[0, 1]) for i, n in enumerate(names)}
    qual_r = {n: float(np.corrcoef(V[:, i], mr)[0, 1]) for i, n in enumerate(names)}
    S = np.corrcoef(V.T)
    scale_r = {a: {b: float(S[i, j]) for j, b in enumerate(names)} for i, a in enumerate(names)}
    dupes = [(a, b, scale_r[a][b]) for i, a in enumerate(names) for b in names[i + 1:] if abs(scale_r[a][b]) > 0.85]
    return genre_r, pop_r, qual_r, scale_r, dupes


def print_checks(genre_r, pop_r, qual_r, scale_r, dupes):
    names = list(pop_r)
    w = 11
    print("\nCorrelation of each scale (percentile) with genre (0/1), log rating count and mean rating:")
    print(" " * 13 + "".join(f"{n[:w - 1]:>{w}}" for n in names))
    for g, d in genre_r.items():
        print(f"  {g:11s}" + "".join(f"{d[n]:>{w}.2f}" for n in names))
    print(f"  {'log #rating':11s}" + "".join(f"{pop_r[n]:>{w}.2f}" for n in names))
    print(f"  {'mean rating':11s}" + "".join(f"{qual_r[n]:>{w}.2f}" for n in names))
    print("\nScale x scale correlation:")
    print(" " * 13 + "".join(f"{n[:w - 1]:>{w}}" for n in names))
    for a in names:
        print(f"  {a:11s}" + "".join(f"{scale_r[a][b]:>{w}.2f}" for b in names))
    print("  near-duplicates (|r| > 0.85): " + (", ".join(f"{a}~{b} {r:.2f}" for a, b, r in dupes) or "none"))


# ---------------------------------------------------------------- vectors

def genome_svd(G, dims):
    X = G.astype(np.float64)
    mu, sd = X.mean(0), X.std(0)
    sd[sd < 1e-9] = 1.0
    X = (X - mu) / sd
    U, s, Vt = np.linalg.svd(X, full_matrices=False)
    ev = s ** 2 / (s ** 2).sum()
    Z = (U[:, :dims] * s[:dims]).astype("<f4")
    return Z, ev[:dims], float(ev[:dims].sum())


def neighbours(Z, i, k):
    Zn = Z / np.maximum(np.linalg.norm(Z, axis=1, keepdims=True), 1e-9)
    sim = Zn @ Zn[i]
    sim[i] = -np.inf
    nb = np.argsort(-sim)[:k]
    return nb, sim[nb]


# ---------------------------------------------------------------- extension: TMDB titles outside the genome

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# TMDB film genre names; TV genres are folded into these with TV_FOLD from app/engine.py (as train_series does)
GENRE_NAMES = {28: "Action", 12: "Adventure", 16: "Animation", 35: "Comedy", 80: "Crime", 99: "Documentary", 18: "Drama",
               10751: "Family", 14: "Fantasy", 36: "History", 27: "Horror", 10402: "Music", 9648: "Mystery",
               10749: "Romance", 878: "Science Fiction", 10770: "TV Movie", 53: "Thriller", 10752: "War", 37: "Western"}
INDIAN_LANGS = ("hi", "ta", "te", "ml", "kn", "bn", "mr", "pa")
NOISE_KEYWORDS = {"aftercreditsstinger", "duringcreditsstinger", "woman director", "imax", "3d"}

SANITY_SERIES = [("Breaking Bad", None), ("The Office", "US"), ("Succession", None), ("Mindhunter", None),
                 ("Ted Lasso", None), ("Dark", "DE"), ("Fleabag", None), ("Better Call Saul", None), ("The Bear", None),
                 ("Planet Earth II", None), ("Mirzapur", None), ("Panchayat", None), ("The Family Man", "IN"),
                 ("Sacred Games", None), ("Scam 1992", None)]
SANITY_FILMS = [("Dhurandhar", 2025), ("Oppenheimer", 2023), ("Dune: Part Two", 2024),
                ("Everything Everywhere All at Once", 2022), ("RRR", 2022), ("Animal", 2023), ("Jawan", 2023),
                ("Top Gun: Maverick", 2022), ("Barbie", 2023), ("Sinners", 2025)]


def series_helpers():
    """tools/train_series.py as a module (TMDB client with its on-disk cache, key lookup, app constants)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("train_series", os.path.join(ROOT, "tools", "train_series.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def clean_text(s):
    s = re.sub(r"https?://\S+", " ", s or "")
    s = re.sub(r"[*_#>`~|\[\]]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def title_record(d, kind, fold):
    """The fields the feel model uses from one TMDB details body (append_to_response=keywords,credits)."""
    if not d or not d.get("id"):
        return None
    gids, gnames = [], []
    for g in d.get("genres") or []:
        for gid in (fold.get(g["id"], [g["id"]]) if kind == "tv" else [g["id"]]):
            if gid not in gids:
                gids.append(gid)
                gnames.append(GENRE_NAMES.get(gid) or g.get("name") or "")
    kw = d.get("keywords") or {}
    kws = [k for k in (kw.get("results") or kw.get("keywords") or []) if (k.get("name") or "").lower() not in NOISE_KEYWORDS]
    date = d.get("release_date") or d.get("first_air_date") or ""
    parts = []
    if gnames:
        parts.append(", ".join(gnames) + ".")
    if d.get("tagline"):
        parts.append(clean_text(d["tagline"]))
    if d.get("overview"):
        parts.append(clean_text(d["overview"]))
    if kws:
        parts.append("Keywords: " + ", ".join(k["name"] for k in kws if k.get("name")) + ".")
    return {"mt": kind, "id": int(d["id"]), "title": d.get("title") or d.get("name") or d.get("original_title") or "",
            "year": int(date[:4]) if date[:4].isdigit() else None, "lang": d.get("original_language") or "",
            "origin": d.get("origin_country") or [c.get("iso_3166_1") for c in d.get("production_countries") or []],
            "votes": int(d.get("vote_count") or 0), "genres": gids, "kw": [int(k["id"]) for k in kws],
            "text": " ".join(parts), "has_overview": bool(d.get("overview"))}


def review_texts(body, max_reviews):
    out = []
    for r in (body or {}).get("results") or []:
        t = clean_text(r.get("content"))
        if len(t) >= 80:
            out.append(t)
    return out[:max_reviews]


async def discover_movies(api, pages, **params):
    base = {**params, "include_adult": "false", "sort_by": "vote_count.desc"}
    first = await api.get("/discover/movie", {**base, "page": 1})
    if first is None:
        raise SystemExit("TMDB is unreachable (discover failed); stopping")
    last = min(pages, int(first.get("total_pages") or 1), 500)
    rest = await asyncio.gather(*[api.get("/discover/movie", {**base, "page": p}) for p in range(2, last + 1)])
    out = []
    for b in [first] + rest:
        out += (b or {}).get("results") or []
    return out


def gather_titles(a, ts, genome_ids, review_ids_fn):
    """Fetch (or read from the cache) TMDB details for every title the file should cover, plus reviews where asked.

    Returns (records keyed by (media_type, tmdb_id), reviews keyed the same way, a dict of which ids came from where,
    sanity title -> key)."""
    _, _, fold = ts.engine_constants()
    key = ts.tmdb_key()
    if not key:
        raise SystemExit("No TMDB key: set TMDB_API_KEY (environment or .env)")
    cache = os.path.join(a.work_dir, "tmdb")
    os.makedirs(cache, exist_ok=True)
    con = sqlite3.connect(f"file:{a.model}?mode=ro", uri=True)
    ease = {r[0] for r in con.execute("SELECT src FROM sim UNION SELECT dst FROM sim")}
    con.close()
    con = sqlite3.connect(f"file:{a.series_model}?mode=ro", uri=True)
    series_ids = sorted({r[0] for r in con.execute("SELECT src FROM sim WHERE src_type='tv' UNION SELECT dst FROM sim")})
    con.close()
    src = {"genome": set(genome_ids), "ease": ease, "series": set(series_ids)}

    class SafeTMDB(ts.TMDB):
        """Windows: the cache's rename can fail while another process (or a virus scanner) holds the file; retry."""

        async def get(self, path, params=None):
            for attempt in range(5):
                try:
                    return await super().get(path, params)
                except (PermissionError, OSError, EOFError) as e:
                    if isinstance(e, SystemExit):
                        raise
                    await asyncio.sleep(0.5 * (attempt + 1))
            return None

    async def run():
        api = SafeTMDB(key, cache, a.concurrency)
        try:
            new = {}
            if a.new_pages:
                this_year = datetime.date.today().year
                for y in range(a.new_from, this_year + 1):
                    found = await discover_movies(api, a.new_pages, primary_release_year=y,
                                                  **{"vote_count.gte": a.new_min_votes})
                    for lang in INDIAN_LANGS:
                        found += await discover_movies(api, a.new_pages_indian, primary_release_year=y,
                                                       with_original_language=lang,
                                                       **{"vote_count.gte": a.new_min_votes_indian})
                    k = 0
                    for x in found:
                        if x.get("id") and x.get("poster_path") and x["id"] not in new:
                            new[x["id"]] = x
                            k += 1
                    log(f"  discover {y}: {k:,} films")
            src["new"] = set(new)
            sanity = {}
            for t, y in SANITY_FILMS:
                b = await api.get("/search/movie", {"query": t, "primary_release_year": y})
                res = [r for r in (b or {}).get("results") or [] if r.get("id")]
                exact = [r for r in res if (r.get("title") or "").lower() == t.lower()]
                pick = max(exact, key=lambda r: r.get("vote_count") or 0) if exact else (res[0] if res else None)
                if pick:
                    sanity[f"{t} ({y})"] = ("movie", int(pick["id"]))
            src["sanity"] = {v[1] for v in sanity.values()}
            film_ids = sorted(src["genome"] | src["ease"] | src["new"] | src["sanity"])
            log(f"fetching details for {len(film_ids):,} films and {len(series_ids):,} series ...")

            async def det(kind, i):
                return title_record(await api.get(f"/{kind}/{i}", {"append_to_response": "keywords,credits"}), kind, fold)
            films = await api.many("film details", [det("movie", i) for i in film_ids], every=5000)
            series = await api.many("series details", [det("tv", i) for i in series_ids], every=5000)
            recs = {}
            for r in films + series:
                if r:
                    recs[(r["mt"], r["id"])] = r
            want = review_ids_fn(recs)
            reviews = {}
            if want:
                log(f"fetching reviews for {len(want):,} titles ...")

                async def rv(k):
                    return k, review_texts(await api.get(f"/{k[0]}/{k[1]}/reviews", {"page": 1}), a.max_reviews)
                for k, t in await api.many("reviews", [rv(k) for k in want], every=5000):
                    reviews[k] = t
            log(f"TMDB: {api.hits:,} cache hits, {api.fetched:,} fetched, {api.failed} failed")
            return recs, reviews, sanity
        finally:
            await api.client.aclose()

    recs, reviews, sanity = asyncio.run(run())
    return recs, reviews, src, sanity


# ---------------------------------------------------------------- sentence embeddings (onnxruntime, cached on disk)

class Embedder:
    """A sentence-embedding model exported to ONNX (Hugging Face layout: model.onnx + tokenizer.json), run on CPU."""

    def __init__(self, model_dir, max_len, threads):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self.name = os.path.basename(os.path.normpath(model_dir))
        cfg = json.load(open(os.path.join(model_dir, "config.json"), encoding="utf-8"))
        # bge models use the [CLS] token; sentence-transformers MiniLM models use mean pooling
        self.pool = "cls" if "bge" in self.name.lower() else "mean"
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        self.sess = ort.InferenceSession(os.path.join(model_dir, "model.onnx"), so, providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.sess.get_inputs()}
        self.tok = Tokenizer.from_file(os.path.join(model_dir, "tokenizer.json"))
        self.tok.enable_truncation(min(max_len, int(cfg.get("max_position_embeddings", 512))))
        self.tok.enable_padding()
        self.dim = int(cfg.get("hidden_size", 384))

    def embed(self, texts, batch=32):
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        order = np.argsort([len(t) for t in texts])   # similar lengths together: less padding
        for s in range(0, len(texts), batch):
            idx = order[s:s + batch]
            enc = self.tok.encode_batch([texts[i] for i in idx])
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            m = np.array([e.attention_mask for e in enc], dtype=np.int64)
            feed = {"input_ids": ids, "attention_mask": m}
            if "token_type_ids" in self.inputs:
                feed["token_type_ids"] = np.zeros_like(ids)
            h = self.sess.run(None, feed)[0]
            if self.pool == "cls":
                v = h[:, 0]
            else:
                mm = m[:, :, None].astype(np.float32)
                v = (h * mm).sum(1) / np.maximum(mm.sum(1), 1e-9)
            out[idx] = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)
        return out


class EmbCache:
    """emb(model, kind, media_type, tmdb_id, h, v): float16 embeddings keyed by a hash of the embedded text."""

    def __init__(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.con = sqlite3.connect(path)
        self.con.execute("CREATE TABLE IF NOT EXISTS emb(model TEXT, kind TEXT, media_type TEXT, tmdb_id INTEGER, h TEXT, "
                         "v BLOB, PRIMARY KEY(model, kind, media_type, tmdb_id))")

    def get(self, emb, kind, items, label):
        """items: list of (key, text or list of texts). Returns an N x dim float32 matrix (zeros where text is empty)."""
        import hashlib
        out = np.zeros((len(items), emb.dim), dtype=np.float32)
        have = {(mt, i): (h, v) for mt, i, h, v in self.con.execute(
            "SELECT media_type, tmdb_id, h, v FROM emb WHERE model=? AND kind=?", (emb.name, kind))}
        todo = []
        for n, (k, t) in enumerate(items):
            if not t:
                continue
            h = hashlib.sha1(json.dumps(t).encode()).hexdigest()[:16]
            c = have.get(k)
            if c and c[0] == h:
                out[n] = np.frombuffer(c[1], dtype="<f2").astype(np.float32)
            else:
                todo.append((n, k, t, h))
        if todo:
            log(f"embedding {len(todo):,} {label} with {emb.name} ({len(items) - len(todo):,} cached) ...")
        step = 256
        for s in range(0, len(todo), step):
            chunk = todo[s:s + step]
            flat, owner = [], []
            for j, (_, _, t, _) in enumerate(chunk):
                for x in ([t] if isinstance(t, str) else t):
                    flat.append(x)
                    owner.append(j)
            V = emb.embed(flat)
            owner = np.array(owner)
            rows = []
            for j, (n, k, t, h) in enumerate(chunk):
                v = V[owner == j].mean(0)
                v /= max(np.linalg.norm(v), 1e-9)
                out[n] = v
                rows.append((emb.name, kind, k[0], k[1], h, v.astype("<f2").tobytes()))
            self.con.executemany("INSERT OR REPLACE INTO emb VALUES(?,?,?,?,?,?)", rows)
            self.con.commit()
            if (s // step) % 20 == 19:
                log(f"  {label}: {s + len(chunk):,}/{len(todo):,}")
        return out


# ---------------------------------------------------------------- TF-IDF + truncated SVD (LSA), numpy/scipy only

STOP = set("""a an and are as at be been but by for from has have he her his i in into is it its of on or she so that the
their them they this to was were which while who will with you your after all also about against out up when where
what over than then there these those one two can not no only own off just more most other some such too very s t""".split())


class LSA:
    """Word TF-IDF (sublinear tf, unigrams, df >= min_df) of the title text, reduced with a truncated SVD fitted on the
    training texts only. Rows of the output are L2-normalised, so the block is used like a sentence embedding."""

    def __init__(self, dims, min_df=3):
        self.dims, self.min_df = dims, min_df

    @staticmethod
    def tokens(t):
        return [w for w in re.findall(r"[a-z0-9']+", t.lower()) if len(w) > 1 and w not in STOP]

    def _tfidf(self, texts):
        import scipy.sparse as sp
        rows, cols, vals = [], [], []
        for i, t in enumerate(texts):
            c = {}
            for w in self.tokens(t):
                k = self.vocab.get(w)
                if k is not None:
                    c[k] = c.get(k, 0) + 1
            if c:
                ks = np.fromiter(c.keys(), dtype=np.int64)
                v = (1 + np.log(np.fromiter(c.values(), dtype=np.float64))) * self.idf[ks]
                v /= np.linalg.norm(v)
                rows += [i] * len(ks)
                cols += ks.tolist()
                vals += v.tolist()
        return sp.csr_matrix((vals, (rows, cols)), shape=(len(texts), len(self.vocab)))

    def fit(self, texts):
        from scipy.sparse.linalg import svds
        df = {}
        for t in texts:
            for w in set(self.tokens(t)):
                df[w] = df.get(w, 0) + 1
        keep = sorted(w for w, c in df.items() if c >= self.min_df)
        self.vocab = {w: k for k, w in enumerate(keep)}
        self.idf = np.array([np.log(len(texts) / df[w]) for w in keep])
        X = self._tfidf(texts)
        _, s, Vt = svds(X, k=self.dims, random_state=0)
        self.Vt = Vt[np.argsort(-s)]
        log(f"LSA: {len(self.vocab):,} words, {self.dims} dims")
        return self

    def transform(self, texts):
        return unit(np.asarray(self._tfidf(texts) @ self.Vt.T)).astype(np.float32)


# ---------------------------------------------------------------- features and ridge regression

class Feat:
    """A feature matrix as a dense block D (n x pd) beside a sparse block S (n x ps); either may be None."""

    def __init__(self, D=None, S=None):
        self.D, self.S = D, S
        self.n = (D if D is not None else S).shape[0]
        self.p = (0 if D is None else D.shape[1]) + (0 if S is None else S.shape[1])

    def take(self, idx):
        return Feat(None if self.D is None else self.D[idx], None if self.S is None else self.S[idx])

    def mean(self):
        parts = []
        if self.D is not None:
            parts.append(self.D.mean(0))
        if self.S is not None:
            parts.append(np.asarray(self.S.mean(0)).ravel())
        return np.concatenate(parts)

    def gram(self):
        D, S = self.D, self.S
        if S is None:
            return D.T @ D
        SS = (S.T @ S).toarray()
        if D is None:
            return SS
        SD = np.asarray(S.T @ D)
        return np.block([[D.T @ D, SD.T], [SD, SS]])

    def tdot(self, Y):
        parts = []
        if self.D is not None:
            parts.append(self.D.T @ Y)
        if self.S is not None:
            parts.append(np.asarray(self.S.T @ Y))
        return np.vstack(parts)

    def dot(self, B):
        out = 0
        pd_ = 0
        if self.D is not None:
            pd_ = self.D.shape[1]
            out = self.D @ B[:pd_]
        if self.S is not None:
            out = out + np.asarray(self.S @ B[pd_:])
        return out


def ridge(F, Y, n_alpha=13):
    """Ridge regression of every column of Y on F, centred, alpha per target chosen by generalised cross-validation."""
    n = F.n
    mu, ym = F.mean(), Y.mean(0)
    G = F.gram()
    for s in range(0, len(mu), 1024):   # centre in place, in row blocks (no second p x p temporary)
        G[s:s + 1024] -= n * np.outer(mu[s:s + 1024], mu)
    B = F.tdot(Y) - n * np.outer(mu, ym)
    w, V = np.linalg.eigh(G)
    del G
    w = np.maximum(w, 0)
    Q = V.T @ B
    base = max(w.mean(), 1e-9)
    best = np.full(Y.shape[1], np.inf)
    coef = np.zeros((F.p, Y.shape[1]))
    alpha = np.zeros(Y.shape[1])
    for al in base * np.logspace(-3, 3, n_alpha):
        C = V @ (Q / (w + al)[:, None])
        P = F.dot(C) - mu @ C + ym
        rss = ((Y - P) ** 2).sum(0)
        dof = (w / (w + al)).sum()
        if dof >= n - 1:
            continue
        gcv = n * rss / (n - dof) ** 2
        better = gcv < best
        best[better] = gcv[better]
        coef[:, better] = C[:, better]
        alpha[better] = al / base
    return {"mu": mu, "ym": ym, "coef": coef, "alpha": alpha}


def ridge_predict(m, F):
    return F.dot(m["coef"]) - m["mu"] @ m["coef"] + m["ym"]


def unit(X):
    return X / np.maximum(np.linalg.norm(X, axis=1, keepdims=True), 1e-9)


def sparse_block(lists, vocab, n_titles, weight):
    """Indicator rows (idf-weighted, each row L2-normalised, times weight) over a fixed vocabulary {token: (col, idf)}."""
    import scipy.sparse as sp
    rows, cols, vals = [], [], []
    for i, toks in enumerate(lists):
        cs = [vocab[t] for t in set(toks) if t in vocab]
        if not cs:
            continue
        v = np.array([c[1] for c in cs])
        v = v / np.linalg.norm(v) * weight
        rows += [i] * len(cs)
        cols += [c[0] for c in cs]
        vals += v.tolist()
    return sp.csr_matrix((vals, (rows, cols)), shape=(n_titles, len(vocab)))


def make_vocab(lists, min_df):
    df = {}
    for toks in lists:
        for t in set(toks):
            df[t] = df.get(t, 0) + 1
    n = len(lists)
    keep = sorted(t for t, c in df.items() if c >= min_df)
    return {t: (k, float(np.log(n / df[t]))) for k, t in enumerate(keep)}


class Features:
    """Builds the feature sets compared in the evaluation for any list of title records."""

    def __init__(self, train_recs, min_df, w_kw, w_genre, w_lang):
        self.v_genre = make_vocab([[f"g{g}" for g in r["genres"]] for r in train_recs], 1)
        self.v_kw = make_vocab([[f"k{k}" for k in r["kw"]] for r in train_recs], min_df)
        self.v_lang = make_vocab([[f"l{r['lang']}"] for r in train_recs], 5)
        self.w = (w_kw, w_genre, w_lang)

    def sparse(self, recs, which):
        import scipy.sparse as sp
        n = len(recs)
        blocks = [sparse_block([[f"g{g}" for g in r["genres"]] for r in recs], self.v_genre, n, self.w[1])]
        if which == "genres":
            return blocks[0]
        blocks.append(sparse_block([[f"k{k}" for k in r["kw"]] for r in recs], self.v_kw, n, self.w[0]))
        blocks.append(sparse_block([[f"l{r['lang']}"] for r in recs], self.v_lang, n, self.w[2]))
        return sp.hstack(blocks).tocsr()

    def build(self, recs, kind, E=None, R=None, w_rev=1.0):
        """kind: genres | sparse | emb | emb+sparse; E: meta-text embeddings, R: review embeddings (zeros = none)."""
        D = None
        if "emb" in kind:
            D = E.astype(np.float64)
            if R is not None:
                has = (np.abs(R).sum(1) > 0).astype(np.float64)[:, None]
                D = np.hstack([D, w_rev * R.astype(np.float64), has])
        S = None
        if kind in ("genres", "sparse", "emb+sparse"):
            S = self.sparse(recs, "genres" if kind == "genres" else "all")
        return Feat(D, S)


def spearman(x, y):
    return float(np.corrcoef(pd.Series(x).rank().to_numpy(), pd.Series(y).rank().to_numpy())[0, 1])


def evaluate(F, Y, nsc, folds):
    """Fit on each fold's train rows, predict its test rows. Y = [raw scales | genome vector]. Returns metrics and the
    pooled held-out predictions (NaN for rows never tested)."""
    P = np.full(Y.shape, np.nan)
    nb_hits, nb_tot = 0, 0
    for tr, te in folds:
        m = ridge(F.take(tr), Y[tr])
        P[te] = ridge_predict(m, F.take(te))
        # neighbours: predicted vector of each test film against the true vectors of the training films
        Zt = unit(Y[tr, nsc:]).astype(np.float32)
        for s in range(0, len(te), 1000):
            t = te[s:s + 1000]
            St = unit(Y[t, nsc:]).astype(np.float32) @ Zt.T
            Sp = unit(P[t, nsc:]).astype(np.float32) @ Zt.T
            a = np.argpartition(-St, 10, axis=1)[:, :10]
            b = np.argpartition(-Sp, 10, axis=1)[:, :10]
            nb_hits += sum(len(set(x) & set(y)) for x, y in zip(a.tolist(), b.tolist()))
            nb_tot += 10 * len(t)
    te = np.concatenate([f[1] for f in folds])
    out = {"pearson": [float(np.corrcoef(P[te, j], Y[te, j])[0, 1]) for j in range(nsc)],
           "spearman": [spearman(P[te, j], Y[te, j]) for j in range(nsc)],
           "vec_cos": float((unit(P[te, nsc:]) * unit(Y[te, nsc:])).sum(1).mean()),
           "nb10": nb_hits / max(nb_tot, 1), "n_test": int(len(te))}
    return out, P


def kfold(n, k, seed):
    p = np.random.default_rng(seed).permutation(n)
    return [(np.sort(np.concatenate([p[j::k] for j in range(k) if j != i])), np.sort(p[i::k])) for i in range(k)]


def time_split(years, cut, last):
    y = np.asarray(years, dtype=float)
    return [(np.where(y <= cut)[0], np.where((y > cut) & (y <= last))[0])]


def fmt_row(name, r, names):
    return (f"  {name:34s}" + "".join(f"{v:>7.2f}" for v in r["spearman"]) + f"{np.mean(r['spearman']):>7.2f} |"
            + "".join(f"{v:>6.2f}" for v in r["pearson"][:0]) + f" P{np.mean(r['pearson']):>5.2f}"
            + f"  cos {r['vec_cos']:.3f}  nb@10 {r['nb10']:.3f}  (n={r['n_test']})")


def print_table(title, rows, names):
    print(f"\n{title}")
    print("  Spearman per scale" + " " * 16 + "".join(f"{n[:6]:>7}" for n in names) + "   mean | mean Pearson, vector")
    for k, r in rows.items():
        print(fmt_row(k, r, names))


# ---------------------------------------------------------------- export

def quantise_scales(P):
    """Percentiles 0..1 -> uint8 0..254; 255 = not estimated (NaN)."""
    q = np.where(np.isnan(P), 255, np.clip(np.round(np.nan_to_num(P) * 254), 0, 254))
    return q.astype(np.uint8)


def quantise_vec(V):
    return np.clip(np.round(unit(V) * 127), -127, 127).astype(np.int8)


def export(path, keys, S8, V8, est, meta):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    con = sqlite3.connect(tmp)
    con.execute("CREATE TABLE feel(media_type TEXT NOT NULL, tmdb_id INTEGER NOT NULL, s BLOB NOT NULL, v BLOB NOT NULL, "
                "est INTEGER NOT NULL, PRIMARY KEY(media_type, tmdb_id)) WITHOUT ROWID")
    rows = sorted((k[0], int(k[1]), S8[i].tobytes(), V8[i].tobytes(), int(est[i])) for i, k in enumerate(keys))
    con.executemany("INSERT INTO feel VALUES(?,?,?,?,?)", rows)
    con.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
    con.executemany("INSERT INTO meta VALUES(?,?)", [(k, v if isinstance(v, str) else json.dumps(v)) for k, v in meta.items()])
    con.commit()
    con.execute("VACUUM")
    con.close()
    os.replace(tmp, path)
    log(f"wrote {path}: {len(rows):,} titles, {os.path.getsize(path) / 1e6:.2f} MB")


# ---------------------------------------------------------------- sanity output (genome)

def sanity(df, val, Z, min_ratings, n_ext):
    names = list(val)
    known = (df.n_ratings >= min_ratings).to_numpy()
    print(f"\nExtremes per scale (films with >= {min_ratings:,} ratings: {known.sum():,}):")
    for s in SCALES:
        v = val[s["name"]]
        idx = np.where(known)[0]
        o = idx[np.argsort(v[idx])]
        print(f"\n  {s['name']}  high = {s['pos_label']}")
        print("    " + "; ".join(f"{df.title[i]} {v[i]:.2f}" for i in o[::-1][:n_ext]))
        print(f"  {s['name']}  low = {s['neg_label']}")
        print("    " + "; ".join(f"{df.title[i]} {v[i]:.2f}" for i in o[:n_ext]))

    pos = pd.Series(np.arange(len(df)), index=df.tmdbId)
    print("\nReference films (percentiles):")
    print(f"  {'':44s}" + "".join(f"{n[:9]:>10}" for n in names))
    missing = []
    for tm, label in REFERENCE:
        if tm not in pos.index:
            missing.append(label)
            continue
        i = pos[tm]
        print(f"  {df.title[i][:44]:44s}" + "".join(f"{val[n][i]:>10.2f}" for n in names))
    print("  not in the genome: " + (", ".join(missing) or "none"))

    print("\nNearest films by the genome vector (cosine):")
    for tm in NEIGHBOUR_DEMO:
        if tm not in pos.index:
            continue
        i = pos[tm]
        nb, sim = neighbours(Z, i, 8)
        print(f"  {df.title[i]}: " + "; ".join(f"{df.title[j]} ({s:.2f})" for j, s in zip(nb, sim)))
    return missing


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--zip", required=True, help="the MovieLens 25M zip (ml-25m.zip); read in place, nothing is extracted")
    ap.add_argument("--out", required=True, help="SQLite file to write")
    ap.add_argument("--dims", type=int, default=32, help="SVD dimensions of the genome vector")
    ap.add_argument("--min-ratings", type=int, default=5000, help="sanity lists: only films with at least this many ratings")
    ap.add_argument("--extremes", type=int, default=12)
    ap.add_argument("--model", default=os.path.join(ROOT, "model", "ease-hybrid.sqlite"), help="app film model (sim(src,dst,w))")
    ap.add_argument("--series-model", default=os.path.join(ROOT, "model", "series-sim.sqlite"), help="series table")
    ap.add_argument("--genome-only", action="store_true", help="only the genome films (no TMDB, no estimation)")
    # TMDB
    ap.add_argument("--work-dir", default=os.path.join(tempfile.gettempdir(), "swiftrecs-series-cache"),
                    help="TMDB cache folder (shared with train_series.py)")
    ap.add_argument("--concurrency", type=int, default=20)
    ap.add_argument("--new-from", type=int, default=2019, help="discover popular films released from this year on")
    ap.add_argument("--new-pages", type=int, default=40, help="discover pages (20 films each) per year, most-voted first")
    ap.add_argument("--new-min-votes", type=int, default=50)
    ap.add_argument("--new-pages-indian", type=int, default=3, help="extra discover pages per year per Indian language")
    ap.add_argument("--new-min-votes-indian", type=int, default=10)
    ap.add_argument("--reviews", choices=["off", "sample", "all"], default="off",
                    help="TMDB user reviews: off; sample = only for the --review-sample experiment (needs --experiments); "
                         "all = every title, used as features in the exported model. Off by default: on a 2,000-film "
                         "sample (2026-12-04) they did not raise mean held-out Spearman and only 54%% of films had any")
    ap.add_argument("--review-sample", type=int, default=2000)
    ap.add_argument("--max-reviews", type=int, default=8)
    # model
    ap.add_argument("--feat-dir", default=os.path.join(ROOT, "data", "feel-cache"), help="embedding cache folder")
    ap.add_argument("--embed-model", default=os.path.join(ROOT, "data", "models", "all-MiniLM-L6-v2"))
    ap.add_argument("--alt-embed-model", default="", help="second embedding model compared in --experiments")
    ap.add_argument("--max-len", type=int, default=256)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--features", default="emb+sparse", choices=["genres", "sparse", "emb", "emb+sparse"],
                    help="final feature set; 'emb' is the dense text block chosen with --text")
    ap.add_argument("--text", default="lsa", choices=["emb", "lsa"],
                    help="dense text block of the final model: TF-IDF + truncated SVD (default; held-out within 0.01 "
                         "Spearman of the sentence embeddings when combined with the indicators, and needs no model "
                         "download) or the sentence embedding of --embed-model")
    ap.add_argument("--lsa-dims", type=int, default=256)
    ap.add_argument("--min-df", type=int, default=5, help="keywords seen in fewer genome films are dropped")
    ap.add_argument("--w-kw", type=float, default=1.0)
    ap.add_argument("--w-genre", type=float, default=1.0)
    ap.add_argument("--w-lang", type=float, default=0.5)
    ap.add_argument("--w-rev", type=float, default=1.0)
    ap.add_argument("--experiments", action="store_true", help="compare feature sets (5-fold and time split) first")
    ap.add_argument("--time-cut", type=int, default=2014)
    ap.add_argument("--min-spearman", type=float, default=0.4,
                    help="scales whose held-out Spearman (the lower of 5-fold and time split) is below this are not estimated")
    ap.add_argument("--withhold", default="visual",
                    help="comma-separated scales never estimated whatever their held-out score. Default 'visual': it "
                         "clears 0.4 held-out (0.49 time split, the lowest) but on titles outside the genome it tracks "
                         "'animated / fantasy' rather than how a film looks (anime top, Chernobyl and Oppenheimer low)")
    ap.add_argument("--known-votes", type=int, default=1500, help="sanity lists: series with at least this many TMDB votes")
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    G, tag_names, df = load(a.zip)
    raw, val = score_scales(G, tag_names)
    genre_r, pop_r, qual_r, scale_r, dupes = checks(val, df)
    print_checks(genre_r, pop_r, qual_r, scale_r, dupes)

    log(f"SVD of the standardised genome ({G.shape[0]:,} x {G.shape[1]:,}) ...")
    Z, ev, ev_total = genome_svd(G, a.dims)
    del G
    log(f"{a.dims} dimensions explain {ev_total:.1%} of the variance (first five: "
        + ", ".join(f"{e:.1%}" for e in ev[:5]) + ")")
    names = [s["name"] for s in SCALES]
    nsc = len(names)

    years = df.year.dropna()
    r2 = lambda d: {k: round(v, 3) for k, v in d.items()}
    meta = {
        "source": "MovieLens 25M (ml-25m) Tag Genome, GroupLens Research; TMDB metadata and reviews for estimated titles",
        "citation": CITATION,
        "genome_citation": GENOME_CITATION,
        "scales": [{"name": s["name"], "high": s["pos_label"], "low": s["neg_label"],
                    "pos_tags": {t: w for t, w in s["pos"].items() if w > 0},
                    "neg_tags": {t: w for t, w in s["neg"].items() if w > 0},
                    "dehalo": bool(s.get("dehalo"))} for s in SCALES],
        "scale_order": names,
        "genome_items": str(len(df)),
        "trained": datetime.date.today().isoformat(),
        "genome_newest_year": str(int(years.max())) if len(years) else "",
        "vec_dims": str(a.dims),
        "svd_explained_variance": [round(float(e), 5) for e in ev],
        "svd_explained_variance_total": round(ev_total, 4),
        "check_genre_r": {g: r2(d) for g, d in genre_r.items()},
        "check_log_rating_count_r": r2(pop_r),
        "check_mean_rating_r": r2(qual_r),
        "check_scale_r": {k: r2(d) for k, d in scale_r.items()},
        "check_near_duplicates": [[x, y, round(r, 3)] for x, y, r in dupes],
        "s_format": ("s: one uint8 per scale in scale_order; value = round(percentile * 254), so percentile = s / 254; "
                     "255 = not estimated for this title"),
        "v_format": ("v: vec_dims int8 = round(unit vector * 127) of the genome SVD vector (est = 0) or its text "
                     "estimate (est = 1); compare with cosine similarity"),
        "est_format": "est: 0 = MovieLens Tag Genome values (truth), 1 = estimated from TMDB text",
        "meaning": ("feel(media_type, tmdb_id, s, v, est): one row per title; percentile 1 = most like the scale's 'high' "
                    "pole, relative to the genome films"),
    }
    gkeys = [("movie", int(t)) for t in df.tmdbId]
    Zf = Z.astype(np.float64)

    if a.genome_only:
        P = np.column_stack([val[n] for n in names])
        export(a.out, gkeys, quantise_scales(P), quantise_vec(Zf), np.zeros(len(gkeys), dtype=int), meta)
        sanity(df, val, Z, a.min_ratings, a.extremes)
        return

    ts = series_helpers()
    gset = set(df.tmdbId.tolist())
    rng = np.random.default_rng(a.seed)

    def review_ids(recs):
        if a.reviews == "off":
            return []
        gk = sorted(k for k in recs if k[0] == "movie" and k[1] in gset and recs[k]["text"])
        sample = [gk[i] for i in np.sort(rng.choice(len(gk), min(a.review_sample, len(gk)), replace=False))]
        return sample if a.reviews == "sample" else sorted(set(sample) | set(recs))

    recs, reviews, src, sanity_keys = gather_titles(a, ts, df.tmdbId.tolist(), review_ids)
    log(f"titles with TMDB details: {sum(k[0] == 'movie' for k in recs):,} films, {sum(k[0] == 'tv' for k in recs):,} series; "
        f"genome films found on TMDB: {sum(('movie', t) in recs for t in gset):,} of {len(gset):,}")

    # genome training rows: films with TMDB details and some text
    gpos = {t: i for i, t in enumerate(df.tmdbId.tolist())}
    train_keys = [k for k in gkeys if k in recs and recs[k]["text"]]
    tr_recs = [recs[k] for k in train_keys]
    tr_rows = np.array([gpos[k[1]] for k in train_keys])
    Y = np.hstack([np.column_stack([raw[n] for n in names])[tr_rows], Zf[tr_rows]])
    tr_years = [df.year[i] if not np.isnan(df.year[i]) else (recs[k]["year"] or np.nan) for i, k in zip(tr_rows, train_keys)]
    log(f"training films (genome, with TMDB text): {len(train_keys):,}")

    fb = Features(tr_recs, a.min_df, a.w_kw, a.w_genre, a.w_lang)
    log(f"sparse vocabulary: {len(fb.v_genre)} genres, {len(fb.v_kw):,} keywords (df >= {a.min_df}), {len(fb.v_lang)} languages")
    all_keys = sorted(recs)
    kpos = {k: i for i, k in enumerate(all_keys)}
    need_emb = a.text == "emb" or a.experiments or bool(reviews)
    emb = E_all = E_tr = None
    if need_emb:   # the sentence-embedding model is only loaded when something uses it
        cache = EmbCache(os.path.join(a.feat_dir, "emb.sqlite"))
        emb = Embedder(a.embed_model, a.max_len, a.threads)
        E_all = cache.get(emb, "meta", [(k, recs[k]["text"]) for k in all_keys], "title texts")
        E_tr = E_all[[kpos[k] for k in train_keys]]
    lsa = LSA(a.lsa_dims).fit([r["text"] for r in tr_recs])   # unsupervised, fitted on the genome films' text only
    L_all = lsa.transform([recs[k]["text"] for k in all_keys])
    L_tr = L_all[[kpos[k] for k in train_keys]]
    R_all = None
    if reviews:
        R_all = cache.get(emb, "reviews", [(k, reviews.get(k) or "") for k in all_keys], "review sets")

    folds5 = kfold(len(train_keys), 5, a.seed)
    foldt = time_split(tr_years, a.time_cut, 2019)
    results = {}
    if a.experiments:
        log(f"experiments: 5-fold on {len(train_keys):,} genome films; time split: train <= {a.time_cut} "
            f"({len(foldt[0][0]):,}), test {a.time_cut + 1}-2019 ({len(foldt[0][1]):,})")
        configs = [("genres only (baseline)", "genres", E_tr), ("keywords+genres+language", "sparse", E_tr),
                   (f"LSA tf-idf+svd ({a.lsa_dims}d)", "emb", L_tr), (f"LSA + sparse", "emb+sparse", L_tr),
                   (f"embedding ({emb.name})", "emb", E_tr), (f"embedding + sparse ({emb.name})", "emb+sparse", E_tr)]
        if a.alt_embed_model:
            alt = Embedder(a.alt_embed_model, a.max_len, a.threads)
            E_alt = cache.get(alt, "meta", [(k, recs[k]["text"]) for k in train_keys], "genome title texts")
            configs += [(f"embedding ({alt.name})", "emb", E_alt), (f"embedding + sparse ({alt.name})", "emb+sparse", E_alt)]
        for split, folds in (("5-fold", folds5), ("time split", foldt)):
            rows = {}
            for label, kind, E in configs:
                r, _ = evaluate(fb.build(tr_recs, kind, E), Y, nsc, folds)
                rows[label] = r
                log(f"  {split} {label}: mean Spearman {np.mean(r['spearman']):.3f}")
            results[split] = rows
            print_table(f"Held-out ({split}), genome films:", rows, names)

        if reviews:
            sk = [k for k in train_keys if k in reviews]
            si = np.array([train_keys.index(k) for k in sk])
            has = np.array([bool(reviews[k]) for k in sk])
            R_s = R_all[[kpos[k] for k in sk]]
            s_recs = [tr_recs[i] for i in si]
            log(f"review sample: {len(sk):,} genome films, {has.sum():,} with at least one review "
                f"(mean {np.mean([len(reviews[k]) for k in sk]):.1f} reviews)")
            sy = [tr_years[i] for i in si]
            rv = {}
            for split, folds in (("5-fold", kfold(len(sk), 5, a.seed)), ("time split", time_split(sy, a.time_cut, 2019))):
                for label, kind, R in (("genres only", "genres", None), ("emb+sparse, no reviews", "emb+sparse", None),
                                       ("emb+sparse + reviews", "emb+sparse", R_s)):
                    F = fb.build(s_recs, kind, E_tr[si], R, a.w_rev)
                    r, P = evaluate(F, Y[si], nsc, folds)
                    rv[f"{split}: {label}"] = r
                    if split == "5-fold":   # the same predictions scored on the films that have reviews
                        h = np.where(has)[0]
                        rv[f"{split}: {label} [films with reviews]"] = {
                            "spearman": [spearman(P[h, j], Y[si][h, j]) for j in range(nsc)],
                            "pearson": [float(np.corrcoef(P[h, j], Y[si][h, j])[0, 1]) for j in range(nsc)],
                            "vec_cos": float((unit(P[h, nsc:]) * unit(Y[si][h, nsc:])).sum(1).mean()), "nb10": float("nan"),
                            "n_test": int(len(h))}
            results["reviews"] = rv
            print_table(f"Review experiment ({len(sk):,} sampled genome films; trained within the sample):", rv, names)

    # ---- final model
    use_rev = a.reviews == "all"
    R_tr = R_all[[kpos[k] for k in train_keys]] if use_rev else None
    T_all = L_all if a.text == "lsa" else E_all
    T_tr = T_all[[kpos[k] for k in train_keys]]
    F_tr = fb.build(tr_recs, a.features, T_tr, R_tr, a.w_rev)
    log(f"final model: {a.features}{' + reviews' if use_rev else ''}, {F_tr.p:,} features; held-out evaluation ...")
    r5, P5 = evaluate(F_tr, Y, nsc, folds5)
    rt, _ = evaluate(F_tr, Y, nsc, foldt)
    shown_rows = {"5-fold": r5, "time split": rt}
    if a.text == "lsa" and not use_rev:
        # stricter time split: LSA and the keyword/genre/language vocabulary fitted on the training years only, so
        # nothing about the 2015-2019 films (not even their unlabelled text) is seen before testing
        tr0 = foldt[0][0]
        lsa0 = LSA(a.lsa_dims).fit([tr_recs[i]["text"] for i in tr0])
        fb0 = Features([tr_recs[i] for i in tr0], a.min_df, a.w_kw, a.w_genre, a.w_lang)
        F0 = fb0.build(tr_recs, a.features, lsa0.transform([r["text"] for r in tr_recs]))
        rt, _ = evaluate(F0, Y, nsc, foldt)
        shown_rows["time split (text model fit on train years only)"] = rt
    print_table("Final model, held-out:", shown_rows, names)
    worst = np.minimum(r5["spearman"], rt["spearman"])
    forced = {x.strip() for x in a.withhold.split(",") if x.strip()}
    estimated = [n for n, s in zip(names, worst) if s >= a.min_spearman and n not in forced]
    withheld = [n for n in names if n not in estimated]
    log(f"estimated scales (held-out Spearman >= {a.min_spearman}): {estimated}; withheld: {withheld}")
    # typical error in percentile points, with predictions mapped through the held-out prediction distribution
    oof_sorted = [np.sort(P5[:, j]) for j in range(nsc)]
    qgrid = np.linspace(0, 1, len(train_keys))
    true_pct = np.column_stack([val[n] for n in names])[tr_rows]
    mae = [float(np.abs(np.interp(P5[:, j], oof_sorted[j], qgrid) - true_pct[:, j]).mean()) for j in range(nsc)]

    m = ridge(F_tr, Y)
    est_keys = [k for k in all_keys if not (k[0] == "movie" and k[1] in gset) and recs[k]["text"]]
    no_text = [k for k in all_keys if not (k[0] == "movie" and k[1] in gset) and not recs[k]["text"]]
    E_est = T_all[[kpos[k] for k in est_keys]]
    R_est = R_all[[kpos[k] for k in est_keys]] if use_rev else None
    est_recs = [recs[k] for k in est_keys]
    Pe = np.zeros((len(est_keys), Y.shape[1]))
    for s in range(0, len(est_keys), 5000):
        sl = slice(s, s + 5000)
        Pe[sl] = ridge_predict(m, fb.build(est_recs[sl], a.features, E_est[sl], None if R_est is None else R_est[sl], a.w_rev))
    pct = np.column_stack([np.interp(Pe[:, j], oof_sorted[j], qgrid) for j in range(nsc)])
    pct_shown = pct.copy()
    for j, n in enumerate(names):
        if n in withheld:
            pct[:, j] = np.nan

    # ---- export
    keys = gkeys + est_keys
    Sg = np.column_stack([val[n] for n in names])
    S8 = np.vstack([quantise_scales(Sg), quantise_scales(pct)])
    V8 = np.vstack([quantise_vec(Zf), quantise_vec(Pe[:, nsc:])])
    est = np.r_[np.zeros(len(gkeys), dtype=int), np.ones(len(est_keys), dtype=int)]
    n_film_est = sum(k[0] == "movie" for k in est_keys)
    n_tv = sum(k[0] == "tv" for k in est_keys)
    ease_cov = sum((("movie", t) in set(keys)) for t in src["ease"])

    def pack(r):
        return {"spearman": dict(zip(names, [round(x, 3) for x in r["spearman"]])),
                "pearson": dict(zip(names, [round(x, 3) for x in r["pearson"]])),
                "vec_cos": round(r["vec_cos"], 3), "vec_nb10_overlap": round(r["nb10"], 3), "n_test": r["n_test"]}
    meta.update({
        "items": str(len(keys)), "items_genome": str(len(gkeys)), "items_estimated_movie": str(n_film_est),
        "items_estimated_tv": str(n_tv),
        "estimated_scales": estimated, "withheld_scales": withheld,
        "estimation": (f"ridge regression (alpha per target by GCV) from TMDB text features ({a.features}"
                       f"{' + reviews' if use_rev else ''}; text block "
                       f"{'TF-IDF + truncated SVD (LSA, %d dims)' % a.lsa_dims if a.text == 'lsa' else 'sentence embedding ' + emb.name}"
                       f" of genres, tagline, overview and "
                       f"keywords; idf-weighted keyword/genre/language indicators) onto the raw genome scale scores and the "
                       f"genome vector, trained on {len(train_keys):,} genome films; scale predictions mapped to percentiles "
                       f"through the distribution of 5-fold held-out predictions. Series use the film-trained model as is."),
        "heldout_5fold": pack(r5), f"heldout_time_split_train_le_{a.time_cut}": pack(rt),
        "heldout_percentile_mae": dict(zip(names, [round(x, 3) for x in mae])),
        "min_spearman": a.min_spearman,
        "coverage_ease_hybrid": {"films": len(src["ease"]), "covered": ease_cov},
        "coverage_series_sim": {"series": len(src["series"]), "covered": n_tv},
    })
    if results:
        meta["experiments"] = {s: {k: {"mean_spearman": round(float(np.mean(r["spearman"])), 3),
                                       "spearman": [round(x, 3) for x in r["spearman"]],
                                       "vec_cos": round(r["vec_cos"], 3)} for k, r in rows.items()}
                               for s, rows in results.items()}
    export(a.out, keys, S8, V8, est, meta)
    log(f"covered: {len(gkeys):,} genome films + {n_film_est:,} estimated films + {n_tv:,} series; "
        f"ease-hybrid films covered {ease_cov:,}/{len(src['ease']):,}; series {n_tv:,}/{len(src['series']):,}; "
        f"no TMDB text (skipped): {len(no_text):,}")
    print("\nTypical held-out error in percentile points (5-fold, mapped): "
          + ", ".join(f"{n} {e * 100:.0f}" for n, e in zip(names, mae)))

    # ---- sanity output for estimated titles
    epos = {k: i for i, k in enumerate(est_keys)}
    Zg = unit(Zf).astype(np.float32)
    gtitle = df.title.tolist()
    known_g = (df.n_ratings >= a.min_ratings).to_numpy()

    def row(label, i):
        cells = "".join(f"{pct_shown[i, j]:>9.2f}" + ("*" if names[j] in withheld else " ") for j in range(nsc))
        sims = Zg[known_g] @ unit(Pe[i:i + 1, nsc:]).astype(np.float32)[0]
        top = np.argsort(-sims)[:5]
        kidx = np.where(known_g)[0][top]
        print(f"  {label[:40]:40s}{cells}")
        print(f"  {'':40s}  feels like: " + "; ".join(gtitle[x] for x in kidx))

    hdr = f"  {'':40s}" + "".join(f"{n[:9]:>10}" for n in names)
    print("\nSanity: series (film-trained model; * = withheld scale, shown only for inspection):\n" + hdr)
    for name, country in SANITY_SERIES:
        c = [k for k in est_keys if k[0] == "tv" and (recs[k]["title"].lower() == name.lower()
                                                     or recs[k]["title"].lower().startswith(name.lower() + ":"))
             and (country is None or country in (recs[k]["origin"] or []))]
        if not c:
            print(f"  {name}: not in the series catalogue")
            continue
        k = max(c, key=lambda k: recs[k]["votes"])
        row(f"{recs[k]['title']} ({recs[k]['year']})", epos[k])
    print("\nSanity: films outside the genome:\n" + hdr)
    for label, k in sanity_keys.items():
        if k in epos:
            row(f"{recs[k]['title']} ({recs[k]['year']}) [{recs[k]['lang']}]", epos[k])
        else:
            print(f"  {label}: {'in the genome' if k[1] in gset else 'no TMDB text'}")
    tvi = np.array([epos[k] for k in est_keys if k[0] == "tv" and recs[k]["votes"] >= a.known_votes])
    print(f"\nWell-known series (>= {a.known_votes} TMDB votes: {len(tvi)}), top and bottom 10 per scale:")
    for j, s in enumerate(SCALES):
        o = tvi[np.argsort(pct_shown[tvi, j])]
        flag = " (withheld)" if s["name"] in withheld else ""
        print(f"\n  {s['name']}{flag}  high = {s['pos_label']}")
        print("    " + "; ".join(f"{recs[est_keys[i]]['title']} {pct_shown[i, j]:.2f}" for i in o[::-1][:10]))
        print(f"  {s['name']}  low = {s['neg_label']}")
        print("    " + "; ".join(f"{recs[est_keys[i]]['title']} {pct_shown[i, j]:.2f}" for i in o[:10]))
    log(f"done. peak memory ~{ts.peak_mem_gb():.2f} GB")


if __name__ == "__main__":
    sys.exit(main())
