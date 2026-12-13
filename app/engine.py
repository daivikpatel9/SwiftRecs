"""Taste profile and recommendation engine.

Pipeline: signals -> seeds -> candidates -> score -> calibrated re-rank -> rows.

Candidate sources:
  * TMDB "recommendations" for every title the person liked (audience
    co-watching data, covers films, TV, new releases and regional cinema);
  * the bundled trained film model (item-to-item links learned from MovieLens,
    model/ease-hybrid.sqlite), for films only, when the admin switch is on;
  * discovery by the person's languages, favourite genres, themes and people.
"""
import asyncio
import json
import struct
import time
from collections import Counter, defaultdict
from contextlib import closing

import sqlite3

from . import audio, config, db, settings, tmdb

LANG_NAMES = {"en": "English", "hi": "Hindi", "ta": "Tamil", "te": "Telugu", "ml": "Malayalam", "kn": "Kannada",
              "bn": "Bengali", "mr": "Marathi", "pa": "Punjabi", "ko": "Korean", "ja": "Japanese", "es": "Spanish",
              "fr": "French", "de": "German", "it": "Italian", "zh": "Chinese"}
GENRES = {28: "Action", 12: "Adventure", 16: "Animation", 35: "Comedy", 80: "Crime", 99: "Documentary", 18: "Drama",
          10751: "Family", 14: "Fantasy", 36: "History", 27: "Horror", 10402: "Music", 9648: "Mystery",
          10749: "Romance", 878: "Sci-Fi", 53: "Thriller", 10752: "War", 37: "Western"}
# TV uses a few combined genre ids; fold them into the film ones so one profile covers both.
TV_FOLD = {10759: [28, 12], 10765: [878, 14], 10768: [10752], 10762: [10751]}
TV_UNFOLD = {28: 10759, 12: 10759, 878: 10765, 14: 10765, 10752: 10768}

# Onboarding "taste groups": quick to tap, each one a bundle of genres.
GROUPS = [
    {"key": "thriller", "label": "Edge-of-seat thrillers", "genres": [53]},
    {"key": "crime", "label": "Crime & gangsters", "genres": [80]},
    {"key": "scifi", "label": "Mind-bending sci-fi", "genres": [878]},
    {"key": "action", "label": "Big action spectacles", "genres": [28]},
    {"key": "comedy", "label": "Feel-good comedy", "genres": [35]},
    {"key": "romance", "label": "Romance", "genres": [10749]},
    {"key": "drama", "label": "Serious drama", "genres": [18]},
    {"key": "horror", "label": "Horror", "genres": [27]},
    {"key": "mystery", "label": "Mysteries & whodunits", "genres": [9648]},
    {"key": "fantasy", "label": "Fantasy & adventure", "genres": [14, 12]},
    {"key": "animation", "label": "Animation", "genres": [16]},
    {"key": "anime", "label": "Anime", "genres": [16], "anime": True},
    {"key": "family", "label": "Family night", "genres": [10751]},
    {"key": "history", "label": "True stories & history", "genres": [36, 10752]},
    {"key": "docs", "label": "Documentaries", "genres": [99]},
]
GROUP_BY_KEY = {g["key"]: g for g in GROUPS}
ANIME_KW = 210024   # TMDB's "anime" keyword


def is_anime(it):
    """Japanese animation. TMDB has no anime genre, so this is the working definition everywhere."""
    return it.get("lang") == "ja" and 16 in (it.get("genres") or [])


# Where titles dubbed into a language usually come from: (original language, media type, extra discover filters).
# Used only for people who watch dubs, to give the ranking something to choose from. Kept short: each is one request.
DUB_SOURCES = {
    "hi": [("te", "movie", {}), ("ta", "movie", {}), ("kn", "movie", {}), ("ml", "movie", {}), ("ko", "tv", {}),
           ("ja", "tv", {"with_keywords": str(210024)}), ("en", "movie", {})],
    "en": [("ko", "tv", {}), ("ja", "tv", {"with_keywords": str(210024)}), ("es", "tv", {}), ("hi", "movie", {}),
           ("ko", "movie", {}), ("te", "movie", {})],
    "ta": [("te", "movie", {}), ("ml", "movie", {}), ("kn", "movie", {}), ("en", "movie", {})],
    "te": [("ta", "movie", {}), ("ml", "movie", {}), ("kn", "movie", {}), ("en", "movie", {})],
    "ml": [("ta", "movie", {}), ("te", "movie", {}), ("en", "movie", {})],
    "kn": [("te", "movie", {}), ("ta", "movie", {}), ("en", "movie", {})],
}
DUB_DISCOVER_MAX = 12
INDIAN_SOUTH = ("te", "ta", "kn", "ml")


def lang_term(it, shares, dub_langs=(), avail=None):
    """How a title's language suits the person -> (score term, language they would watch it in).

    Without dub languages this is exactly the old rule: up to +0.3 for their own languages, -0.25 for any other.
    With them, each dub language L offers the chance that the title has L audio: share of L x P(L audio) x 0.9 is
    its language fit, and the term is the expected value (that fit if the dub exists, the foreign-language penalty
    if not), so an unlikely dub barely moves a title while a likely one counts almost like an original."""
    if not shares:
        return 0, it.get("lang")
    top = max(shares.values()) or 1.0
    ls = shares.get(it.get("lang"), 0) / top
    term, watch = (0.3 * ls if ls > 0 else -0.25), it.get("lang")
    for l in dub_langs:
        if l == it.get("lang") or not shares.get(l):
            continue
        p = (avail or {}).get(l, (None,))[0]
        if p is None:
            p = audio.prior(it, l)
        t = p * 0.3 * (shares[l] / top) * 0.9 + (1 - p) * -0.25
        if t > term:
            term = t
            if p >= 0.5:
                watch = l
    return term, watch

# Franchises whose films mostly stand on their own, so a later, better entry is a fair first pick.
EPISODIC = ("mission: impossible", "james bond", "dhoom", "golmaal", "housefull", "fast and the furious", "jurassic",
            "indiana jones", "die hard", "mad max", "predator", "final destination", "conjuring", "pink panther",
            "singham", "hera pheri", "dabangg", "tiger", "jack reacher", "jack ryan")

# TMDB keywords that describe how a title was made or sold rather than what it is about.
DULL_KEYWORDS = {"based on novel or book", "duringcreditsstinger", "aftercreditsstinger", "woman director", "sequel", "remake",
                 "based on comic", "based on true story", "anime", "based on manga", "based on video game", "based on play or musical",
                 "based on short story", "reboot", "spin off", "based on young adult novel", "miniseries", "based on tv series",
                 "live action remake", "black and white", "independent film", "3d", "imax", "female protagonist", "male protagonist"}

FRANCHISE_FETCH = 250     # film candidates whose details may be fetched to apply the watch-order rule
COLLECTION_FETCH = 100    # collections fetched per rebuild for that rule (the rest only from cache)
MODEL_CACHE_FILMS = 4000  # film-model scores kept with the cached picks for scoring titles outside the rows

EXPLICIT = ("thumb", "onboard", "rating")          # what the person told us directly
LEGACY_LIKE, LIKE = 0.6, 0.75   # "like" was stored as 0.6 before 0.3.2: read it as today's 0.75
# Superhero titles (TMDB keywords: superhero, superhero team, Marvel Cinematic Universe, DC Extended Universe,
# Arrowverse). There are so many, so alike, that a fan's rows fill up with them: they get rows of their own, and every
# other row carries only a few.
HERO_KEYWORDS = "9715|155030|180547|229266|375211"
HERO_PER_ROW = 3          # superhero titles a general row may hold once they have their own row
HERO_CROWD = (40, 6)      # they are set apart once this many of a person's best N films (or series) are superhero titles
HIDE_SOURCES = ("watch", "thumb", "onboard", "favorite", "rating", "abandon", "rewatch", "progress", "seen", "manual_progress", "netflix")
YEAR = 365 * 86400


def fold(genres):
    out = []
    for g in genres or []:
        out += TV_FOLD.get(g, [g])
    return [g for g in out if g in GENRES]


def load_signals(user_id):
    """Combine every piece of evidence about each title into one weight in -1..1."""
    per = defaultdict(dict)
    for r in db.q("SELECT media_type, tmdb_id, source, weight, ts FROM signals WHERE user_id=?", (user_id,)):
        w = r["weight"]
        if r["source"] in ("thumb", "onboard") and abs(w - LEGACY_LIKE) < 1e-6:
            w = LIKE   # an explicit "like" must outrank a plain watch (0.7, decaying with age)
        per[(r["media_type"], r["tmdb_id"])][r["source"]] = (w, r["ts"])
    now, out = time.time(), {}
    for key, src in per.items():
        explicit = [src[s] for s in EXPLICIT if s in src]
        if explicit:  # a direct statement beats anything inferred from viewing
            w, ts = max(explicit, key=lambda x: x[1])
            if w > 0:
                w = min(1.0, w + sum(0.15 for s in ("favorite", "rewatch") if s in src))
            decay = 1.0
        else:
            w = max(-1.0, min(1.0, sum(v[0] for v in src.values())))
            ts = max(v[1] for v in src.values())
            # Old viewing counts for less, but never below half: long-term taste still matters.
            decay = 0.5 + 0.5 * 0.5 ** ((now - ts) / YEAR)
        out[key] = {"w": w, "eff": w * decay, "ts": ts, "sources": set(src)}
    return out


# Parts of a title a person can single out (title page, "Which parts?"). A liked part counts as a like for that part
# even when the title as a whole was not for them; a disliked part counts against it even when they liked the title.
ASPECTS = ("story", "cast", "style", "genre", "language")
PART_LIKE, PART_DISLIKE = 0.7, -0.5
# What-liked-this-also-liked evidence (TMDB's lists, the film model, the series table) cannot be split into parts, so
# a title speaks a little more quietly there for each part that goes against the overall verdict.
PART_QUIETER_LIKED, PART_QUIETER_DISLIKED = 0.8, 0.6


def load_aspects(user_id):
    out = defaultdict(dict)
    try:
        for r in db.q("SELECT media_type, tmdb_id, aspect, value FROM aspects WHERE user_id=?", (user_id,)):
            if (r["aspect"] in ASPECTS or r["aspect"] in FEEL_KEYS) and r["value"]:
                out[(r["media_type"], r["tmdb_id"])][r["aspect"]] = 1 if r["value"] > 0 else -1
    except sqlite3.Error:
        return {}
    return dict(out)


def quality(item):
    """Bayesian-shrunk rating: a 9.0 from 12 voters is not trusted like a 8.0 from 5,000."""
    v, r = item["votes"], item["vote"]
    return (v * r + 300 * 6.4) / (v + 300)


def passes_floor(it):
    """The quality floor every pick row uses: a poster, some votes and a fair shrunk rating."""
    return bool(it.get("poster")) and (it.get("votes") or 0) >= 30 and quality(it) >= 6.35


def taste_score(c, content, it, lt):
    """The one scoring formula (rows, Discover, releases, people pages).
    c: collaborative fit -1..1, content: genre fit -1..1, lt: language term (lang_term).
    Good reviews count only as far as the title already fits the person (by audience overlap or genres), so a
    well-reviewed title cannot rise on reviews alone; poor reviews always count against it."""
    q = max(-1.0, min(1.0, (quality(it) - 6.4) / 1.6))
    fit = min(1.0, 2 * max(0.0, c) + max(0.0, content))
    return c + 0.4 * content + 0.25 * q * (fit if q > 0 else 1.0) + lt


# ---------------------------------------------------------------- trained film model (optional)
# An item-to-item table trained offline on MovieLens ratings (EASE; see tools/train_ease.py): "liking film A raises
# film B by w". It is read-only and tiny at run time: one indexed lookup per rebuild, no training on the server.
# It knows films only (no series) and little after 2023, so TMDB's lists stay in use for everything it lacks.
MODEL_FILES = ("ease-hybrid.sqlite", "ease-ml32m.sqlite")
USE_MODEL = True          # tests switch this off to compare picks with and without the model
DEBUG = None              # tests set a dict here to receive build()'s intermediate scores
# Popularity control, tuned on real profiles (see scripts/test_engine.py):
#  * a film's summed score is divided by (1 + in-links / median in-links) ** HUB_DAMP, so the few hundred films linked
#    from almost everything do not crowd out titles tied closely to what this person likes;
#  * BEST_SINGLE x the strongest single-title link is added, so "very like one film you love" can beat "a bit like many".
HUB_DAMP = 1.0
BEST_SINGLE = 2.0
# Sources that do not mean the person has seen a title: such a seed may shape picks, but is never named as the reason.
UNSEEN_SOURCES = {"want", "watchlist", "favorite_unseen"}
_model = {}


def has_seen(s):
    """True when a signal says the person watched or judged the title (not only saved it for later)."""
    return bool(s["sources"] - UNSEEN_SOURCES)


def model_path():
    for folder in (config.DATA_DIR / "model", config.ROOT / "model"):
        for name in MODEL_FILES:
            if (folder / name).is_file():
                return folder / name
    return None


def _connect(path):
    return closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True))


def _load_model():
    """The model file's id list and link counts, read once per file version. A file replaced while the app runs
    (new mtime or size) is picked up on the next call; a broken one counts as no model and is never held open."""
    path = model_path() if USE_MODEL and settings.flag("film_model", True) else None
    if not path:
        return None
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    if _model.get("key") == key:
        return _model if _model.get("ok") else None
    _model.clear()
    _model["key"] = key
    try:
        with _connect(path) as con:
            items = frozenset(r[0] for r in con.execute("SELECT DISTINCT src FROM sim"))
            indeg = dict(con.execute("SELECT dst, COUNT(*) FROM sim WHERE w > 0 GROUP BY dst").fetchall())
    except sqlite3.Error:
        return None
    if not items:
        return None
    counts = sorted(indeg.values())
    _model.update(ok=True, path=path, items=items, indeg=indeg, median=counts[len(counts) // 2] if counts else 1,
                  hubs=[fid for fid, _ in sorted(indeg.items(), key=lambda x: -x[1])[:300]])
    return _model


def model_info():
    """What the admin page shows: which model is loaded, or None."""
    path = model_path()
    if not path:
        return None
    try:
        with _connect(path) as con:
            meta = dict(con.execute("SELECT key, value FROM meta").fetchall())
        size = path.stat().st_size
    except (sqlite3.Error, OSError):
        return None

    def num(v):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return 0
    return {"file": path.name, "films": num(meta.get("items")), "trained": str(meta.get("trained") or ""),
            "mb": round(size / 1e6), "source": str(meta.get("source") or ""), "citation": str(meta.get("citation") or "")}


def model_items():
    m = _load_model()
    return m["items"] if m else frozenset()


def model_hubs():
    """The films the model links most often: the most informative ones to ask a newcomer about."""
    m = _load_model()
    return list(m["hubs"]) if m else []


def model_neighbours(film_id, n=30):
    """The films the model ties most closely to one film, strongest first. [] when it does not know the film."""
    m = _load_model()
    if not m or film_id not in m["items"]:
        return []
    try:
        with _connect(m["path"]) as con:
            return [r[0] for r in con.execute("SELECT dst FROM sim WHERE src=? AND w > 0 ORDER BY w DESC LIMIT ?",
                                              (film_id, n))]
    except sqlite3.Error:
        return []


def model_scores(pos, neg, can_lead=None):
    """-> ({tmdb film id: score}, {film id: seed key that leads it}, films the model knows) from the person's liked
    and disliked films (lists of (key, signal)). Empty when there is no model file or none of their films are in it.

    A liked film raises its neighbours (and lowers its negative links); a disliked film only pushes down the films
    it is positively linked to. Only liked seeds in `can_lead` (default: all liked) may become the named reason.
    Scores are the summed links plus the strongest single link, damped for films the model links from everywhere."""
    m = _load_model()
    if not m:
        return {}, {}, frozenset()
    items = m["items"]
    seeds = {k[1]: s["eff"] for k, s in list(pos) + list(neg) if k[0] == "movie" and k[1] in items and s["eff"]}
    if not seeds:
        return {}, {}, items
    leaders = {k[1] for k in can_lead} if can_lead is not None else {k[1] for k, s in pos}
    scores, best, lead = defaultdict(float), {}, {}
    ids = list(seeds)
    try:
        with _connect(m["path"]) as con:
            for i in range(0, len(ids), 400):
                part = ids[i:i + 400]
                for src, dst, w in con.execute(f"SELECT src, dst, w FROM sim WHERE src IN ({','.join('?' * len(part))})", part):
                    eff = seeds[src]
                    if eff < 0 and w < 0:
                        continue       # "unlike something I dislike" says nothing good about a film
                    gain = eff * w
                    scores[dst] += gain
                    if gain > best.get(dst, 0) and eff > 0:
                        best[dst] = gain
                        if src in leaders:
                            lead[dst] = ("movie", src)
    except sqlite3.Error:
        return {}, {}, frozenset()
    indeg, med = m["indeg"], max(1, m["median"])
    out = {dst: (v + BEST_SINGLE * best.get(dst, 0)) / (1 + indeg.get(dst, 0) / med) ** HUB_DAMP for dst, v in scores.items()}
    return out, lead, items


# ---- series table -----------------------------------------------------------------------------------------------
# model/series-sim.sqlite (tools/train_series.py): for every series, the series most like it by what they are
# (keywords, creators, cast, genres, language), and for every film the model knows, the series most like that film.
# There is no audience data for series, so this is weaker evidence than the film model and is trusted less. Like the
# film model it is only read: a few indexed lookups per rebuild.
SERIES_FILE = "series-sim.sqlite"
USE_SERIES = True         # tests switch this off to compare picks with and without the table
SERIES_TRUST = 0.8        # how far a table-only series may climb, as a share of the best TMDB-backed series
SERIES_FETCH = 150        # series the table points to that are fetched when TMDB's lists did not bring them
SERIES_DAMP = 0.0         # no extra damping: the table already allows for how well known a series is
SERIES_SINGLE = 1.0       # weight of the single closest liked title, as BEST_SINGLE for films
_series = {}


def series_path():
    for folder in (config.DATA_DIR / "model", config.ROOT / "model"):
        if (folder / SERIES_FILE).is_file():
            return folder / SERIES_FILE
    return None


def _load_series():
    """Link counts of the series table, read once per file version; a missing or broken file counts as no table."""
    path = series_path() if USE_SERIES and settings.flag("film_model", True) else None
    if not path:
        return None
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    if _series.get("key") == key:
        return _series if _series.get("ok") else None
    _series.clear()
    _series["key"] = key
    try:
        with _connect(path) as con:
            indeg = dict(con.execute("SELECT dst, COUNT(*) FROM sim GROUP BY dst").fetchall())
            srcs = {t: frozenset(r[0] for r in con.execute("SELECT DISTINCT src FROM sim WHERE src_type=?", (t,)))
                    for t in ("tv", "movie")}
    except sqlite3.Error:
        return None
    if not indeg:
        return None
    counts = sorted(indeg.values())
    _series.update(ok=True, path=path, indeg=indeg, srcs=srcs, median=counts[len(counts) // 2])
    return _series


def series_neighbours(series_id, n=30):
    """The series most like one series, closest first. [] when the table does not know it."""
    m = _load_series()
    if not m or series_id not in m["srcs"]["tv"]:
        return []
    try:
        with _connect(m["path"]) as con:
            return [r[0] for r in con.execute("SELECT dst FROM sim WHERE src_type='tv' AND src=? ORDER BY w DESC LIMIT ?",
                                              (series_id, n))]
    except sqlite3.Error:
        return []


def series_scores(pos, neg, can_lead=None):
    """-> ({tmdb series id: score}, {series id: seed key that leads it}, share of the liked evidence the table knows)
    from everything the person liked and disliked, films included. Same shape as model_scores: summed links plus the
    strongest single one, damped for series that are linked from everywhere."""
    m = _load_series()
    if not m:
        return {}, {}, 0.0
    seeds = {k: s["eff"] for k, s in list(pos) + list(neg) if s["eff"] and k[1] in m["srcs"].get(k[0], ())}
    tot = sum(s["eff"] for _, s in pos)
    cover = sum(v for v in seeds.values() if v > 0) / tot if tot else 0.0
    if not seeds:
        return {}, {}, 0.0
    leaders = set(can_lead) if can_lead is not None else {k for k, _ in pos}
    scores, best, lead = defaultdict(float), {}, {}
    try:
        with _connect(m["path"]) as con:
            for mt in ("tv", "movie"):
                ids = [k[1] for k in seeds if k[0] == mt]
                for i in range(0, len(ids), 400):
                    part = ids[i:i + 400]
                    for src, dst, w in con.execute(
                            f"SELECT src, dst, w FROM sim WHERE src_type=? AND src IN ({','.join('?' * len(part))})", [mt] + part):
                        gain = seeds[(mt, src)] * w * (1.0 if mt == "tv" else 0.6)   # a film says less about a series
                        scores[dst] += gain
                        if gain > best.get(dst, 0):
                            best[dst] = gain
                            if (mt, src) in leaders:
                                lead[dst] = (mt, src)
    except sqlite3.Error:
        return {}, {}, 0.0
    indeg, med = m["indeg"], max(1, m["median"])
    out = {dst: (v + SERIES_SINGLE * best.get(dst, 0)) / (1 + indeg.get(dst, 0) / med) ** SERIES_DAMP for dst, v in scores.items()}
    return out, lead, min(1.0, cover)


# ---- feel table ---------------------------------------------------------------------------------------------------
# model/feel.sqlite (tools/train_feel.py): how a title feels rather than what it is about. For every film and series it
# knows: where the title sits on a few scales (pacing, tone, tension...), 0 = one end, 1 = the other, and a short
# vector for "feels like". Films up to 2019 are scored from the MovieLens Tag Genome; newer films and all series are
# estimated from their descriptions and are trusted less. Read once into memory (under 2 MB on disk), then only looked up.
FEEL_FILE = "feel.sqlite"
USE_FEEL = True           # tests switch this off to compare picks with and without the table
# The scales a person can single out on a title page: (key, label, words for the low, middle and high third).
FEEL_PARTS = (("pace", "Pacing", ("slow", "steady", "fast")), ("tone", "Tone", ("light", "in between", "dark")),
              ("tension", "Tension", ("relaxed", "moderate", "tense")), ("humour", "Humour", ("serious", "some", "funny")),
              ("emotion", "Emotion", ("detached", "moderate", "moving")), ("complexity", "Plot", ("simple", "moderate", "intricate")),
              ("violence", "Violence", ("gentle", "moderate", "violent")))
FEEL_KEYS = tuple(p[0] for p in FEEL_PARTS)
# Short tags for a title that sits near one end of a scale: scale -> (tag at the low end, tag at the high end).
FEEL_TAGS = {"pace": ("Slow-burn", "Fast-paced"), "tone": ("Light-hearted", "Dark"), "tension": ("Relaxed", "Tense"),
             "humour": ("Serious", "Funny"), "complexity": ("Easy to follow", "Intricate plot"), "emotion": (None, "Moving"),
             "violence": ("Gentle", "Violent"), "visual": (None, "Visually striking"), "realism": ("Fantastical", "Grounded"),
             "dialogue": ("Action-driven", "Dialogue-driven")}
FEEL_TAG_EDGE = 0.2       # a tag is shown for a scale within this distance of either end
FEEL_TAG_MAX = 4
FEEL_W = 0.25             # how far feel can move a score: FEEL_W x (preference x where the title sits), summed over scales
FEEL_CAP = 0.2            # ... and never by more than this either way
FEEL_IMPLICIT = 0.3       # what the liked titles have in common counts this much; a part singled out counts in full
FEEL_SHRINK = 6.0         # a handful of liked titles is weak evidence of a preferred feel
FEEL_EST_TRUST = 0.7      # scales estimated from a description, against scales from the tag genome
FEEL_NEAR = 0.45          # cosine to the person's own feel vector from which a title "feels like their favourites"
FEEL_NEAR_EST = 0.55      # ... and for a title whose vector is only an estimate
FEEL_MIN_LIKED = 8        # liked titles the table must know before the person has a feel vector at all
_feel = {}


def feel_path():
    for folder in (config.DATA_DIR / "model", config.ROOT / "model"):
        if (folder / FEEL_FILE).is_file():
            return folder / FEEL_FILE
    return None


def _load_feel():
    """The whole feel table, read once per file version; a missing or broken file counts as no table."""
    path = feel_path() if USE_FEEL and settings.flag("film_model", True) else None
    if not path:
        return None
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    if _feel.get("key") == key:
        return _feel if _feel.get("ok") else None
    _feel.clear()
    _feel["key"] = key
    try:
        with _connect(path) as con:
            order = json.loads(dict(con.execute("SELECT key, value FROM meta").fetchall()).get("scale_order") or "[]")
            rows = {(mt, tid): (bytes(s), bytes(v), est) for mt, tid, s, v, est in
                    con.execute("SELECT media_type, tmdb_id, s, v, est FROM feel") if len(s) == len(order) and len(v) == 32}
    except (sqlite3.Error, ValueError, TypeError):
        return None
    if not rows or not order:
        return None
    _feel.update(ok=True, order=order, rows=rows)
    return _feel


def feel_of(media_type, tmdb_id):
    """{scale: 0..1} for the scales known for one title, and whether they are estimates. ({}, False) when unknown."""
    m = _load_feel()
    row = m and m["rows"].get((media_type, tmdb_id))
    if not row:
        return {}, False
    return {n: row[0][i] / 254 for i, n in enumerate(m["order"]) if row[0][i] != 255}, bool(row[2])


def feel_tags(media_type, tmdb_id):
    """Up to four short tags for what stands out about how a title feels ("Fast-paced", "Dark"), most marked first."""
    vals, _ = feel_of(media_type, tmdb_id)
    marked = sorted(((abs(v - 0.5), FEEL_TAGS[n][v > 0.5]) for n, v in vals.items()
                     if n in FEEL_TAGS and min(v, 1 - v) <= FEEL_TAG_EDGE and FEEL_TAGS[n][v > 0.5]), reverse=True)
    return [tag for _, tag in marked[:FEEL_TAG_MAX]]


def _feel_vec(row):
    return struct.unpack("32b", row[1])


def feel_profile(sig, asp):
    """-> ({scale: preference -1..1}, the person's own feel vector or None).
    A preference is positive for the high end of a scale (fast, dark, tense...). It comes from what the titles they
    liked have in common, and far more strongly from parts they singled out: liking the pacing of a slow title asks
    for slow, disliking it asks for the opposite."""
    m = _load_feel()
    if not m:
        return {}, None
    num, den, told, told_n, vec, liked = defaultdict(float), defaultdict(float), defaultdict(float), Counter(), [0.0] * 32, 0
    for k, s in sig.items():
        row = m["rows"].get(k)
        if not row:
            continue
        w = s.get("base", s["eff"]) if has_seen(s) else 0.0      # saved for later says nothing about how it felt
        trust = FEEL_EST_TRUST if row[2] else 1.0
        a = asp.get(k, {})
        for i, name in enumerate(m["order"]):
            if row[0][i] == 255:
                continue
            x = row[0][i] / 127.0 - 1.0
            if a.get(name):
                told[name] += a[name] * x * trust
                told_n[name] += 1
            elif abs(w) > 0.15:
                num[name] += w * x * trust
                den[name] += abs(w)
        if w > 0.15:
            liked += 1
            for i, x in enumerate(_feel_vec(row)):
                vec[i] += w * trust * x
    pref = {}
    for name in m["order"]:
        p = FEEL_IMPLICIT * num[name] / (den[name] + FEEL_SHRINK) + (told[name] / (told_n[name] + 1) if told_n[name] else 0.0)
        if abs(p) >= 0.02:
            pref[name] = max(-1.0, min(1.0, p))
    norm = sum(x * x for x in vec) ** 0.5
    return pref, ([x / norm for x in vec] if norm > 0 and liked >= FEEL_MIN_LIKED else None)


def feel_term(pref, media_type, tmdb_id):
    """What a title's feel adds to or takes from its score for one person; 0 when either side is unknown."""
    m = _load_feel() if pref else None
    row = m and m["rows"].get((media_type, tmdb_id))
    if not row:
        return 0.0
    t = sum(pref.get(n, 0.0) * (row[0][i] / 127.0 - 1.0) for i, n in enumerate(m["order"]) if row[0][i] != 255)
    return max(-FEEL_CAP, min(FEEL_CAP, FEEL_W * t * (FEEL_EST_TRUST if row[2] else 1.0)))


def feel_near(vec, media_type, tmdb_id):
    """How far a title is past the bar for "feels like their favourites": the cosine between the person's feel vector
    and the title's, less the bar (higher for estimated vectors). Above 0 = it does; -1 when either is unknown."""
    m = _load_feel() if vec else None
    row = m and m["rows"].get((media_type, tmdb_id))
    if not row:
        return -1.0
    v = _feel_vec(row)
    norm = sum(x * x for x in v) ** 0.5
    return (sum(a * b for a, b in zip(vec, v)) / norm - (FEEL_NEAR_EST if row[2] else FEEL_NEAR)) if norm else -1.0


_building = {}


async def build(user_id, force=False):
    """A person's picks. Only one build per person runs at a time: Home, My taste and Discover opened together would
    otherwise each run the whole thing and ask TMDB for the same pages at once."""
    lock = _building.setdefault(user_id, asyncio.Lock())
    waited = lock.locked()
    async with lock:
        return await _build(user_id, force and not waited)      # after a wait the list is seconds old


async def _build(user_id, force=False):
    tmdb_failed = tmdb.count_failures()
    user = db.one("SELECT * FROM users WHERE id=?", (user_id,))
    if not user:
        return {"rows": [], "profile": {}}
    cached = db.one("SELECT sigver, body, ts FROM rec_cache WHERE user_id=?", (user_id,))
    if cached and not force and cached["sigver"] == user["sigver"] and time.time() - cached["ts"] < 12 * 3600:
        return json.loads(cached["body"])

    sig = load_signals(user_id)
    asp = {k: a for k, a in load_aspects(user_id).items() if k in sig}
    for k, a in asp.items():
        s = sig[k]
        against = sum(1 for v in a.values() if (v < 0) == (s["eff"] > 0))
        s["base"] = s["eff"]
        s["eff"] *= (PART_QUIETER_LIKED if s["eff"] > 0 else PART_QUIETER_DISLIKED) ** against

    def part(k, s, name):
        """How much a title counts for one of its parts: its usual weight unless the person singled that part out."""
        v = asp.get(k, {}).get(name)
        base = s.get("base", s["eff"])
        return base if v is None else (max(base, PART_LIKE) if v > 0 else min(base, PART_DISLIKE))
    feel_pref, feel_vec = feel_profile(sig, asp)
    prior_langs = json.loads(user["langs"] or "{}")
    # Languages this person is happy to watch titles dubbed into (see audio.py for what is known about dubs).
    dub_chosen = audio.dub_langs(user["dub"], user["langs"])
    groups = [GROUP_BY_KEY[k] for k in json.loads(user["groups"] or "[]") if k in GROUP_BY_KEY]
    pos_all = sorted([(k, s) for k, s in sig.items() if s["eff"] > 0.15], key=lambda x: -x[1]["eff"])
    neg_all = sorted([(k, s) for k, s in sig.items() if s["eff"] < -0.15], key=lambda x: x[1]["eff"])
    pos, neg = pos_all[:40], neg_all[:20]   # TMDB is asked about these; the film model reads every signal
    hidden = {k for k, s in sig.items() if s["sources"] & set(HIDE_SOURCES)}

    # --- seed details -----------------------------------------------------
    pos_keys = {k for k, _ in pos}
    seed_keys = pos_keys | {k for k, _ in neg}
    asp_only = [(k, sig[k]) for k in asp if k not in seed_keys][:40]   # judged in parts, but no strong verdict overall
    asp_only_keys = {k for k, _ in asp_only}
    seeds = pos + neg + asp_only
    dets = await asyncio.gather(*[tmdb.details(k[0], k[1]) for k, _ in seeds])
    info = {k: tmdb.compact(d, k[0]) for (k, _), d in zip(seeds, dets) if d.get("id")}

    # --- taste vectors ------------------------------------------------------
    genre_raw = Counter()
    for k, s in seeds:
        if k in asp_only_keys and "genre" not in asp[k]:
            continue
        gs = fold(info.get(k, {}).get("genres"))
        for g in gs:
            genre_raw[g] += part(k, s, "genre") / len(gs)
    for g in groups:
        for gid in g["genres"]:
            genre_raw[gid] += 0.8
    gmax = max((abs(v) for v in genre_raw.values()), default=0) or 1.0
    genre_aff = {g: v / gmax for g, v in genre_raw.items()}

    observed = Counter()
    for k, s in seeds:
        lang = info.get(k, {}).get("lang")
        v = part(k, s, "language") if k in pos_keys or "language" in asp.get(k, {}) else 0
        if lang and v > 0:
            observed[lang] += v
    tot_o, tot_p = sum(observed.values()), sum(prior_langs.values())
    langs = Counter()
    if tot_p:
        for l, v in prior_langs.items():
            langs[l] += (0.5 if len(pos) >= 5 else 0.85) * v / tot_p
    if tot_o:
        share = (0.5 if tot_p and len(pos) >= 5 else (0.15 if tot_p else 1.0))
        for l, v in observed.items():
            langs[l] += share * v / tot_o
    tot = sum(langs.values())
    lang_share = {l: v / tot for l, v in langs.items()} if tot else {}
    # A dub language only matters if they actually watch in it.
    dub_langs = [l for l in dub_chosen if lang_share.get(l)]

    # --- candidates ---------------------------------------------------------
    cand, collab, reason = {}, defaultdict(float), {}
    rec_lists = await asyncio.gather(*[tmdb.recommendations(k[0], k[1], pages=2 if i < 15 else 1)
                                       for i, (k, _) in enumerate(pos)])
    neg_lists = await asyncio.gather(*[tmdb.recommendations(k[0], k[1]) for k, _ in neg])
    best = {}
    for (k, s), recs in zip(pos, rec_lists):
        for rank, it in enumerate(recs):
            ck = (it["type"], it["id"])
            cand.setdefault(ck, it)
            gain = s["eff"] / (1 + rank / 10)
            collab[ck] += gain
            if gain > best.get(ck, 0) and k in info and has_seen(s):   # never "because you liked" a title not yet seen
                best[ck], reason[ck] = gain, info[k]["title"]
    for (k, s), recs in zip(neg, neg_lists):  # things like what they disliked get pushed down
        for rank, it in enumerate(recs):
            collab[(it["type"], it["id"])] += 0.7 * s["eff"] / (1 + rank / 10)
    # Thematic neighbours in the seed's own language (shared keywords + genre). TMDB's audience
    # data is thin for regional cinema, so this keeps "because you liked" strong for those titles.
    async def themed(k, det):
        kw = (det.get("keywords") or {})
        kw_ids = [str(x["id"]) for x in (kw.get("keywords") or kw.get("results") or [])[:8]]
        c = info.get(k)
        if not c or not kw_ids:
            return []
        g = [str(x) for x in c["genres"][:1]]
        return await tmdb.discover(k[0], with_original_language=c["lang"], with_keywords="|".join(kw_ids),
                                   sort_by="vote_count.desc", **{"vote_average.gte": 6.2},
                                   **({"with_genres": g[0]} if g else {}))
    det_by_key = {k: d for (k, _), d in zip(seeds, dets)}
    # Whose story to follow: liked titles unless their story was singled out as the weak part, plus any title whose
    # story was singled out as the good part.
    story_seeds = sorted([(k, s) for k, s in seeds if part(k, s, "story") > 0.15
                          and (k in pos_keys or asp.get(k, {}).get("story", 0) > 0)], key=lambda x: -part(x[0], x[1], "story"))[:20]
    theme_lists = await asyncio.gather(*[themed(k, det_by_key[k]) for k, _ in story_seeds])
    for (k, s), recs in zip(story_seeds, theme_lists):
        for rank, it in enumerate(recs):
            ck = (it["type"], it["id"])
            cand.setdefault(ck, it)
            gain = 0.7 * part(k, s, "story") / (1 + rank / 10)
            collab[ck] += gain
            if gain > best.get(ck, 0) and k in info and has_seen(s):
                best[ck], reason[ck] = gain, info[k]["title"]
    theme_by_seed = {k: recs for (k, _), recs in zip(story_seeds, theme_lists)}
    tmdb_collab = dict(collab)   # TMDB's part alone, before the film model is mixed in
    # Trained film model. It reads every film the person rated or watched (not only the 40 TMDB is asked about).
    # Its say is scaled by how much of their liked evidence it can read: someone whose likes are mostly series or
    # regional films it does not know gets mostly TMDB's picks. Mixing never lowers a film below its TMDB value and
    # never lifts it above the best TMDB value, so in-model films cannot crowd out the rest.
    film_pos = [(k, s) for k, s in pos_all if k[0] == "movie"]
    film_neg = [(k, s) for k, s in neg_all if k[0] == "movie"]
    m_scores, m_lead, m_items = model_scores(film_pos, film_neg, can_lead=[k for k, s in film_pos if has_seen(s)])
    tot_w = sum(s["eff"] for _, s in pos_all)
    cover = sum(s["eff"] for k, s in film_pos if k[1] in m_items) / tot_w if tot_w else 0.0
    model_used, m_norm, model_near = 0, {}, {}
    if m_scores and max(m_scores.values()) > 0 and cover > 0:
        top3 = sorted((v for v in m_scores.values() if v > 0), reverse=True)[:3]
        m_ref = sum(top3) / len(top3)
        m_norm = {fid: min(1.0, v / m_ref) * cover for fid, v in m_scores.items() if v > 0}
        missing = [fid for fid, _ in sorted(m_norm.items(), key=lambda x: -x[1])[:220] if ("movie", fid) not in cand]
        # The model's closest films to the person's own favourites, for their "Because you liked" rows.
        near_seeds = [k for k, s in pos if k[0] == "movie" and k[1] in m_items and has_seen(s) and k in info][:4]
        for k in near_seeds:
            model_near[k] = [("movie", fid) for fid in model_neighbours(k[1], 30)]
        missing += [k[1] for ks in model_near.values() for k in ks if k not in cand and k[1] not in missing]
        for d in await asyncio.gather(*[tmdb.details("movie", fid) for fid in missing]):
            if d.get("id"):
                cand.setdefault(("movie", d["id"]), tmdb.compact(d, "movie"))
        t_max = max((v for k, v in tmdb_collab.items() if k[0] == "movie"), default=0) or 1.0
        leads = {}
        for ck in [k for k in cand if k[0] == "movie" and k[1] in m_items]:
            t, m = tmdb_collab.get(ck, 0.0), m_norm.get(ck[1], 0.0)
            collab[ck] = max(t, min(t_max, t_max * m + 0.25 * t))
            if m >= 0.25 and t_max * m > t and m_lead.get(ck[1]):
                leads[ck] = m_lead[ck[1]]
            model_used += m > 0
        # Name the film behind a model pick; seeds beyond the 40 above need their title looked up (cached).
        need = list({k for k in leads.values() if k not in info})
        for k, d in zip(need, await asyncio.gather(*[tmdb.details(k[0], k[1]) for k in need])):
            if d.get("id"):
                info.setdefault(k, tmdb.compact(d, k[0]))
        for ck, lk in leads.items():
            if lk in info:
                reason[ck] = info[lk]["title"]

    # Series table: the same idea for series, from what the series are (there is no audience data to learn from).
    # It reads every liked and disliked title, films too. As with films, mixing never lowers a series below its TMDB
    # value, and a series only the table vouches for stays under the best TMDB-backed one.
    s_scores, s_lead, s_cover = series_scores(pos_all, neg_all, can_lead=[k for k, s in pos_all if has_seen(s)])
    s_norm, series_used = {}, 0
    if s_scores and max(s_scores.values()) > 0 and s_cover > 0:
        top3 = sorted((v for v in s_scores.values() if v > 0), reverse=True)[:3]
        s_ref = sum(top3) / len(top3)
        s_norm = {sid: min(1.0, v / s_ref) * s_cover for sid, v in s_scores.items() if v > 0}
        missing = [sid for sid, _ in sorted(s_norm.items(), key=lambda x: -x[1])[:SERIES_FETCH] if ("tv", sid) not in cand]
        near_tv = [k for k, s in pos if k[0] == "tv" and has_seen(s) and k in info][:4]
        for k in near_tv:
            model_near[k] = [("tv", sid) for sid in series_neighbours(k[1], 30)]
        missing += [k[1] for k2 in near_tv for k in model_near[k2] if k not in cand and k[1] not in missing]
        for d in await asyncio.gather(*[tmdb.details("tv", sid) for sid in missing]):
            if d.get("id"):
                cand.setdefault(("tv", d["id"]), tmdb.compact(d, "tv"))
        st_max = max((v for k, v in tmdb_collab.items() if k[0] == "tv"), default=0) or 1.0
        s_leads = {}
        for ck in [k for k in cand if k[0] == "tv" and k[1] in s_norm]:
            t, m = tmdb_collab.get(ck, 0.0), s_norm[ck[1]]
            collab[ck] = max(collab[ck], min(st_max, SERIES_TRUST * st_max * m + (0.25 + 0.75 * m) * t))
            if m >= 0.25 and SERIES_TRUST * st_max * m > t and s_lead.get(ck[1]):
                s_leads[ck] = s_lead[ck[1]]
            series_used += 1
        need = list({k for k in s_leads.values() if k not in info})
        for k, d in zip(need, await asyncio.gather(*[tmdb.details(k[0], k[1]) for k in need])):
            if d.get("id"):
                info.setdefault(k, tmdb.compact(d, k[0]))
        for ck, lk in s_leads.items():
            if lk in info:
                reason[ck] = info[lk]["title"]

    # Anime is a taste of its own, not a language: people who like it mostly do not watch other Japanese titles,
    # so it must not be judged by how much Japanese they watch. It is on when they chose it or liked a couple.
    anime_liked = [k for k, _ in pos if is_anime(info.get(k, {}))]
    anime_on = any(g.get("anime") for g in groups) or len(anime_liked) >= 2
    if anime_on:
        alists = await asyncio.gather(*[tmdb.discover(mt, pages=3, with_keywords=str(ANIME_KW), sort_by=srt,
                                                      **{"vote_average.gte": 7.0, "vote_count.gte": 80})
                                        for mt in ("tv", "movie") for srt in ("vote_count.desc", "popularity.desc")])
        for lst in alists:
            for it in lst:
                if is_anime(it):
                    cand.setdefault((it["type"], it["id"]), it)

    top_genres = [g for g, v in sorted(genre_aff.items(), key=lambda x: -x[1]) if v > 0.2][:4]
    disc_langs = [l for l, v in sorted(lang_share.items(), key=lambda x: -x[1]) if v >= 0.1][:4] or ["en"]
    jobs, gem_jobs = [], []
    for l in disc_langs:
        for mt in ("movie", "tv"):
            gparam = "|".join(str(TV_UNFOLD.get(g, g) if mt == "tv" else g) for g in top_genres)
            base = {"with_original_language": l, **({"with_genres": gparam} if gparam else {})}
            jobs.append(tmdb.discover(mt, pages=2, sort_by="vote_count.desc", **{"vote_average.gte": 6.5}, **base))
            gem_jobs.append(tmdb.discover(mt, pages=2, sort_by="vote_average.desc",
                                          **{"vote_average.gte": 7.2, "vote_count.gte": 120 if l != "en" else 400,
                                             "vote_count.lte": 1200 if l != "en" else 2500}, **base))
    disc = await asyncio.gather(*jobs)
    gems_raw = await asyncio.gather(*gem_jobs)
    gem_keys = set()
    for lst in disc:
        for it in lst:
            cand.setdefault((it["type"], it["id"]), it)
    for lst in gems_raw:
        for it in lst:
            cand.setdefault((it["type"], it["id"]), it)
            gem_keys.add((it["type"], it["id"]))
    # People who watch dubs: well-known titles from the languages most often dubbed into theirs, so the ranking has
    # something to weigh. At most DUB_DISCOVER_MAX requests, cached like every other discovery.
    dub_jobs = []
    for l in dub_langs:
        for src, mt, extra in DUB_SOURCES.get(l, [("en", "movie", {}), ("en", "tv", {})]):
            if src == l or (src in disc_langs and not extra) or len(dub_jobs) >= DUB_DISCOVER_MAX:
                continue
            if any(j[:3] == (src, mt, str(extra)) for j in dub_jobs):
                continue
            gparam = "|".join(str(TV_UNFOLD.get(g, g) if mt == "tv" else g) for g in top_genres)
            params = {"with_original_language": src, **({"with_genres": gparam} if gparam and not extra else {}), **extra,
                      "vote_average.gte": 6.5, "vote_count.gte": 100}
            if mt == "movie" and src in INDIAN_SOUTH:
                params["primary_release_date.gte"] = "2015-01-01"
            dub_jobs.append((src, mt, str(extra), tmdb.discover(mt, pages=1, sort_by="vote_count.desc", **params)))
    for lst in await asyncio.gather(*[j[3] for j in dub_jobs]):
        for it in lst:
            cand.setdefault((it["type"], it["id"]), it)

    # --- more ways in, all learned from the person's own likes ---------------------
    # Themes (recurring TMDB keywords), people (directors and actors who keep turning up), genre blends, what the
    # wider audience is watching this week, and what they have been into lately.
    kw_w, kw_n, kw_name = Counter(), Counter(), {}
    dir_w, dir_n, act_w, act_n, person_name = Counter(), Counter(), Counter(), Counter(), {}
    pair_w, pair_n = Counter(), Counter()
    def said(k, sg, name):
        """(weight, how many titles it counts as) for one part of a seed; (0, 0) when that part says nothing. A part
        the person singled out as good counts double, so one clear statement is enough to act on."""
        told = asp.get(k, {}).get(name)
        if k not in pos_keys and told is None:
            return 0.0, 0
        v = part(k, sg, name)
        return v, (2 if told and told > 0 else 1) if v > 0 else 0

    for k, sg in seeds:
        d = det_by_key.get(k) or {}
        kws = d.get("keywords") or {}
        w, n = said(k, sg, "story")
        for kw in (kws.get("keywords") or kws.get("results") or []) if w else []:
            if kw["name"].lower() not in DULL_KEYWORDS:
                kw_w[kw["id"]] += w
                kw_n[kw["id"]] += n
                kw_name[kw["id"]] = kw["name"]
        credits = d.get("credits") or {}
        w, n = said(k, sg, "cast")
        for person in (credits.get("cast") or [])[:4] if w else []:
            act_w[person["id"]] += w
            act_n[person["id"]] += n
            person_name[person["id"]] = person["name"]
        w, n = said(k, sg, "style")
        for person in (credits.get("crew") or []) if w else []:
            if person.get("job") == "Director":
                dir_w[person["id"]] += w
                dir_n[person["id"]] += n
                person_name[person["id"]] = person["name"]
        w, n = said(k, sg, "genre")
        gs = sorted(set(fold(info.get(k, {}).get("genres")))) if w > 0 else []
        for i in range(len(gs)):
            for j in range(i + 1, len(gs)):
                pair_w[(gs[i], gs[j])] += w
                pair_n[(gs[i], gs[j])] += 1
    need = 3 if len(pos) >= 12 else 2
    themes = [kid for kid, _ in kw_w.most_common(15) if kw_n[kid] >= need][:2]
    directors = [pid for pid, _ in dir_w.most_common(6) if dir_n[pid] >= 2][:2]
    actors = [pid for pid, _ in act_w.most_common(10) if act_n[pid] >= need and pid not in directors][:2]
    blends = [pr for pr, _ in pair_w.most_common(6) if pair_n[pr] >= need][:2]

    kw_lists = await asyncio.gather(*[tmdb.discover(mt, pages=1, with_keywords=str(kid), sort_by="vote_count.desc",
                                                    **{"vote_average.gte": 6.3}) for kid in themes for mt in ("movie", "tv")])
    people_raw = await asyncio.gather(*[tmdb.get(f"/person/{pid}/combined_credits", {}, ttl=7 * tmdb.DAY)
                                        for pid in directors + actors])
    trend_raw = await asyncio.gather(tmdb.get("/trending/movie/week", {}, ttl=6 * 3600), tmdb.get("/trending/tv/week", {}, ttl=6 * 3600))

    def take(items):
        keys = []
        for it in items:
            if it.get("id") and it.get("poster"):
                cand.setdefault((it["type"], it["id"]), it)
                keys.append((it["type"], it["id"]))
        return keys
    theme_rows = [(kid, take(kw_lists[2 * i] + kw_lists[2 * i + 1])) for i, kid in enumerate(themes)]
    people_rows = []
    for pid, raw in zip(directors + actors, people_raw):
        directing = pid in directors
        credits = [x for x in raw.get("crew") or [] if x.get("job") == "Director"] if directing else [
            x for x in raw.get("cast") or [] if not set(x.get("genre_ids") or []) & {10767, 10763, 10764}
            and "self" not in (x.get("character") or "").lower()]
        people_rows.append((pid, directing, take([tmdb.compact(x, x.get("media_type")) for x in credits
                                                  if x.get("media_type") in ("movie", "tv")])))
    trend_keys = take([tmdb.compact(x, mt) for mt, body in zip(("movie", "tv"), trend_raw) for x in body.get("results") or []])
    # What the last few weeks point to, kept separate from long-term taste.
    recent_cut = time.time() - 45 * 86400
    seen_pos = [(k, sg) for k, sg in pos if has_seen(sg)]
    recent_seeds = [(k, sg) for k, sg in seen_pos if sg["ts"] >= recent_cut]
    recent_collab = defaultdict(float)
    if 2 <= len(recent_seeds) <= 0.6 * len(seen_pos):   # only meaningful when "lately" differs from "always"
        for (k, sg), recs in zip(pos, rec_lists):
            if sg["ts"] >= recent_cut and has_seen(sg):
                for rank, it in enumerate(recs):
                    recent_collab[(it["type"], it["id"])] += sg["eff"] / (1 + rank / 10)

    for k in hidden:
        cand.pop(k, None)
    # Quality floor: weakly rated or barely voted titles never reach a row.
    # Unreleased titles cannot be watched yet: they live under "Coming soon", not in the pick rows.
    today = time.strftime("%Y-%m-%d")
    cand = {k: it for k, it in cand.items() if passes_floor(it) and (it.get("date") or "9999") <= today}

    # --- scoring ------------------------------------------------------------
    # Collaborative scores are scaled by the mean of the three best of each kind, so one outlier (or a film that a
    # franchise rule later removes) does not set the scale for everything else. Values are clipped to 1.
    def ref(values):
        top3 = sorted((v for v in values if v > 0), reverse=True)[:3]
        return sum(top3) / len(top3) if top3 else 1.0
    cmax = {mt: ref(collab[k] for k in cand if k[0] == mt) for mt in ("movie", "tv")}
    tmax = {mt: ref(tmdb_collab.get(k, 0) for k in cand if k[0] == mt) for mt in ("movie", "tv")}

    def cnorm(k):
        return max(-1.0, min(1.0, collab[k] / cmax[k[0]]))
    # Audio languages: what is known or guessed for every candidate, in the person's dub languages and (for the
    # "Hindi audio available" note) the languages they watch. One query for all of them.
    note_langs = list(dict.fromkeys(dub_langs + [l for l, _ in sorted(prior_langs.items(), key=lambda x: -x[1])]))
    avail = audio.availability(cand, note_langs)

    def av(k):
        if k not in avail:
            avail.update(audio.availability({k: cand[k]}, note_langs))
        return avail[k]
    watch_lang, scores = {}, {}
    for k, it in cand.items():
        gs = fold(it["genres"])
        content = sum(genre_aff.get(g, 0) for g in gs) / len(gs) if gs else 0
        lt, watch_lang[k] = lang_term(it, lang_share, dub_langs, avail.get(k))
        if anime_on and is_anime(it):
            lt = max(lt, 0.12)
        scores[k] = taste_score(cnorm(k), content, it, lt) + feel_term(feel_pref, k[0], k[1])

    # --- franchise order -------------------------------------------------------
    # Recommend the film this person should watch next in a series, not whichever part happens to score highest:
    # the first one for a story told in order (Harry Potter, The Lord of the Rings), their next unseen one if they
    # have started. For series whose films stand alone (Mission: Impossible), a clearly better later entry may lead.
    # Every film candidate is checked (any of them can reach some row): the best-scored ones by asking TMDB (cached
    # for a month), the rest only from what is cached already.
    franchise_note = {}
    movie_keys = sorted([k for k in cand if k[0] == "movie"], key=lambda k: -scores[k])
    top30 = scores[movie_keys[29]] if len(movie_keys) >= 30 else -9.0
    fetched = movie_keys[:FRANCHISE_FETCH]
    mdet = dict(zip(fetched, await asyncio.gather(*[tmdb.details("movie", k[1]) for k in fetched])))
    for k in movie_keys[FRANCHISE_FETCH:]:
        d = db.cache_get(f"/movie/{k[1]}?append_to_response=keywords,credits,external_ids", 30 * tmdb.DAY)
        if d:
            mdet[k] = d
    coll_of = {k: d["belongs_to_collection"]["id"] for k, d in mdet.items()
               if isinstance(d.get("belongs_to_collection"), dict) and d["belongs_to_collection"].get("id")}
    cids = list(dict.fromkeys(coll_of[k] for k in movie_keys if k in coll_of))
    cdata = await asyncio.gather(*[tmdb.get(f"/collection/{cid}", {}, ttl=7 * tmdb.DAY) for cid in cids[:COLLECTION_FETCH]])
    cdata += [db.cache_get(f"/collection/{cid}?", 7 * tmdb.DAY) or {} for cid in cids[COLLECTION_FETCH:]]
    for cid, c in zip(cids, cdata):
        members = [k for k in movie_keys if coll_of.get(k) == cid and k in cand]
        parts = sorted([tmdb.compact(x, "movie") for x in c.get("parts") or [] if x.get("poster_path")
                        and x.get("release_date") and x["release_date"] <= today], key=lambda x: x["date"])
        entry = next((x for x in parts if ("movie", x["id"]) not in hidden), None)
        if len(parts) < 2 or not entry or not members:
            continue
        name = (c.get("name") or "").replace(" Collection", "")
        lead_k = max(members, key=lambda k: scores[k])
        gset = set(fold(entry["genres"]))
        episodic = any(w in name.lower() for w in EPISODIC) or (
            len(parts) >= 8 and not gset & {14, 878} and bool(gset & {28, 53, 80, 35, 27}))
        # Stand-alone series: lead with the strongest unseen film, leaning modern, rather than a decades-old opener.
        pick = max([x for x in parts if ("movie", x["id"]) not in hidden],
                   key=lambda x: quality(x) + 0.012 * max(0, (x["year"] or 1990) - 1990)) if episodic else entry
        keep = ("movie", pick["id"])
        # The card is the film to watch first. If that film is below the quality floor it is shown only when a part
        # of the series fits this person well enough to make their top 30 film picks, and is not outright poor;
        # otherwise the whole series is left out rather than promoting a weak film.
        if not passes_floor(pick) and (scores[lead_k] < top30 or quality(pick) < 5.6 or not pick.get("poster")):
            for k in members:
                cand.pop(k, None)
            continue
        cand.setdefault(keep, pick)
        scores[keep] = max(scores.get(keep, -9.0), scores[lead_k])
        if keep not in watch_lang:
            watch_lang[keep] = pick["lang"]
        if pick["id"] != entry["id"]:
            franchise_note[keep] = f"A high point of {name} that works on its own"
        else:
            franchise_note[keep] = f"Start of {name}" if parts[0]["id"] == entry["id"] else f"Next for you in {name}"
        for k in members:
            if k != keep:
                cand.pop(k, None)   # later parts wait their turn

    # Team-up films (The Avengers, Justice League) assume the earlier films of their universe. Until the person has
    # seen a few of those, offer the universe's first unseen film in their place.
    for kw, uname in ((180547, "the Marvel Cinematic Universe"), (229266, "the DC Extended Universe")):
        def in_universe(d, kw=kw):
            k = d.get("keywords") or {}
            return any(x["id"] == kw for x in (k.get("keywords") or k.get("results") or []))
        teamups = [k for k, d in mdet.items() if k in cand and in_universe(d)
                   and any(w in (d.get("belongs_to_collection") or {}).get("name", "") for w in ("Avengers", "Justice League"))]
        if not teamups:
            continue
        films = await tmdb.discover("movie", pages=6, with_keywords=str(kw), sort_by="primary_release_date.asc",
                                    without_genres="99", **{"vote_count.gte": 60, "with_runtime.gte": 60})
        films = [f for f in films if f["poster"] and f["date"] and f["date"] <= today]
        if len([f for f in films if ("movie", f["id"]) in hidden]) >= 4:
            continue   # they know this universe well enough
        first = next((f for f in films if ("movie", f["id"]) not in hidden), None)
        if not first:
            continue
        fk = ("movie", first["id"])
        cand.setdefault(fk, first)
        scores[fk] = max(scores.get(fk, -9.0), max(scores[k] for k in teamups))
        franchise_note[fk] = f"Where {uname} begins" if films[0]["id"] == first["id"] else f"Next for you in {uname}"
        for k in teamups:
            if k != fk:
                cand.pop(k, None)

    def out(k, why=None):
        it = dict(cand[k])
        it["score"] = round(scores[k], 3)
        if why:
            it["why"] = why
        elif k in franchise_note:
            it["why"] = franchise_note[k]
        elif k in reason and cnorm(k) > 0.25:
            it["why"] = f"Because you liked {reason[k]}"
        else:
            gs = [GENRES[g] for g in fold(it["genres"]) if genre_aff.get(g, 0) > 0.3][:2]
            it["why"] = ("Matches your taste for " + " & ".join(gs).lower()) if gs else "Highly rated in your languages"
        a_note = audio.note(it, av(k), note_langs, LANG_NAMES)
        if a_note:
            it["audio_note"] = a_note
        return it

    def wl(k):   # the language this person would watch it in: a likely dub counts towards that language
        return watch_lang.get(k) or cand[k]["lang"]

    def rerank(keys, n):
        """Greedy pick that keeps the language mix close to the person's own and avoids genre runs."""
        pool = sorted(keys, key=lambda k: -scores[k])[: n * 6]
        picked, lang_n, recent, hero_n = [], Counter(), [], 0
        while pool and len(picked) < n:
            def adj(k, hero_n=hero_n):
                it = cand[k]
                pen = 0.0
                if lang_share:
                    target = lang_share.get(wl(k), 0.03)
                    if anime_on and is_anime(it):
                        target = max(target, 0.15)
                    over = (lang_n[wl(k)] + 1) / (len(picked) + 1) - target - 0.12
                    pen += 1.5 * max(0.0, over) if len(picked) >= 3 else 0
                g = (fold(it["genres"]) or [0])[0]
                pen += 0.07 * recent[-4:].count(g)
                if k in hero and hero_n >= HERO_PER_ROW:
                    pen += 9.0   # superhero titles beyond a few wait for their own row
                return scores[k] - pen
            k = max(pool, key=adj)
            if k in hero and hero_n >= HERO_PER_ROW:
                break            # only superhero titles are left in the pool
            pool.remove(k)
            picked.append(k)
            hero_n += k in hero
            lang_n[wl(k)] += 1
            recent.append((fold(cand[k]["genres"]) or [0])[0])
        return picked

    hero_lists = await asyncio.gather(
        tmdb.discover("tv", pages=8, with_keywords=HERO_KEYWORDS, sort_by="vote_count.desc"),
        tmdb.discover("movie", pages=10, with_keywords=HERO_KEYWORDS, sort_by="vote_count.desc"))
    hero_all = {(x["type"], x["id"]) for lst in hero_lists for x in lst} & set(cand)
    # Set apart only for someone whose best picks they would otherwise crowd (films and series judged separately).
    hero = set()
    for mt in ("movie", "tv"):
        best = sorted((k for k in cand if k[0] == mt), key=lambda k: -scores[k])[:HERO_CROWD[0]]
        if sum(k in hero_all for k in best) >= HERO_CROWD[1]:
            hero |= {k for k in hero_all if k[0] == mt}
    rows, used = [], set()

    def few_heroes(keys):
        """An ordered list with only its first few superhero titles left in."""
        few = [k for k in keys if k in hero][:HERO_PER_ROW]
        return [k for k in keys if k not in hero or k in few]

    def add(row_id, title, keys, subtitle="", why=None, mark=True):
        keys = [k for k in keys if k in cand]
        if len(keys) >= 4:
            rows.append({"id": row_id, "title": title, "subtitle": subtitle, "items": [out(k, why) for k in keys]})
            if mark:
                used.update(keys[:12])

    has_taste = bool(pos or groups)
    movies = [k for k in cand if k[0] == "movie"]
    shows = [k for k in cand if k[0] == "tv"]
    if has_taste:
        def fit_of(k):   # how well a title's genres match the person's taste, -1..1
            gs = fold(cand[k]["genres"])
            return sum(genre_aff.get(g, 0) for g in gs) / len(gs) if gs else 0

        # Titles from genres or languages they rarely pick that feel like their favourites (pacing, tone, tension...).
        near = {k: feel_near(feel_vec, k[0], k[1]) for k in cand} if feel_vec else {}
        familiar = sorted([k for k in cand if near.get(k, -1) >= 0 and scores[k] > -0.4 and passes_floor(cand[k])
                           and ((lang_share and cand[k]["lang"] not in lang_share) or fit_of(k) < 0.05)], key=lambda k: -near[k])
        for mt, row_id, label, keys in (("movie", "top-movies", "Top movie picks for you", movies),
                                        ("tv", "top-tv", "Top series picks for you", shows)):
            top = rerank(keys, 30)
            # One stretch pick in each top row, said to be one: well reviewed, outside their usual, familiar in feel.
            stretch = next((k for k in familiar if k[0] == mt and k not in top and k not in hero and quality(cand[k]) >= 7.0), None)
            add(row_id, label, top)
            if stretch and len(top) >= 12 and rows and rows[-1]["id"] == row_id:
                rows[-1]["items"].insert(7, {**out(stretch, "A stretch: outside your usual, but it feels like your favourites"), "stretch": True})
                used.add(stretch)

        def extra(row_id, title, keys, subtitle, why, floor=0.0, n=24, order=None):
            """A row built from its own candidate source, still ordered by the person's score and never repeating
            what the rows above already show."""
            keys = sorted({k for k in keys if k in cand and k not in used and scores[k] > floor},
                          key=order or (lambda k: -scores[k]))
            if not row_id.startswith(("hero-", "because-", "person-")):   # those rows are about the title or person
                keys = few_heroes(keys)
            keys = keys[:n]
            if len(keys) >= 6:
                add(row_id, title, keys, subtitle, why=why)

        # Superheroes get their own rows, straight after the top picks.
        for mt, label in (("tv", "Marvel, DC and superhero series for you"), ("movie", "Marvel, DC and superhero films for you")):
            extra(f"hero-{mt}", label, [k for k in hero if k[0] == mt],
                  "Kept in a row of their own, so they do not crowd your other picks", None, n=30)

        # "Dubbed in Hindi for you": titles from other languages that have (or very likely have) audio in a language
        # they chose for dubs. "More in <language>" rows below stay about the original language.
        for l in dub_langs:
            name = LANG_NAMES.get(l, l.upper())
            dkeys = sorted({k for k in cand if cand[k]["lang"] != l and k not in used and scores[k] > 0.0
                            and (av(k).get(l, (0, False))[1] or av(k).get(l, (0, False))[0] >= 0.7)}, key=lambda k: -scores[k])
            dkeys = few_heroes(dkeys)[:24]
            if len(dkeys) >= 6:
                add(f"dub-{l}", f"Dubbed in {name} for you", dkeys,
                    f"From other languages, with {name} audio where it is known and usually dubbed into {name} otherwise")
                for it in rows[-1]["items"]:
                    k = (it["type"], it["id"])
                    it["why"] = f"{name} audio available" if av(k)[l][1] else f"Usually dubbed into {name}"

        if anime_on:
            akeys = [k for k in cand if is_anime(cand[k])]
            for mt, label in (("tv", "Anime series for you"), ("movie", "Anime films for you")):
                extra(f"anime-{mt}", label, [k for k in akeys if k[0] == mt],
                      "Picked from what you like, in anime", "Anime that fits your taste", floor=-0.3, n=30)
        if recent_collab:
            extra("recent", "More like what you have watched lately", list(recent_collab), "Based on the last few weeks",
                  "Fits what you have been watching lately", order=lambda k: -(recent_collab[k] + 0.3 * scores[k]))
        extra("trending", "Trending and right for you", trend_keys, "Popular this week, kept only if it suits your taste",
              "Trending this week", floor=0.2)
        for kid, keys in theme_rows:
            extra(f"theme-{kid}", kw_name[kid].title(), keys, "A theme that keeps turning up in what you like",
                  f"You like stories about {kw_name[kid]}", floor=0.05)
        for a, b in blends:
            keys = [k for k in cand if {a, b} <= set(fold(cand[k]["genres"]))]
            extra(f"blend-{a}-{b}", f"{GENRES[a]} meets {GENRES[b]}", keys, "A mix you keep coming back to",
                  f"Your kind of {GENRES[a].lower()} and {GENRES[b].lower()}", floor=0.25)
        shown_seed = 0
        for (k, s), recs in zip(pos, rec_lists):
            if shown_seed >= 2 or k not in info or not has_seen(s):
                continue
            sg, sl = set(fold(info[k]["genres"])), info[k]["lang"]

            def fit(x, sg=sg, sl=sl):  # must share a genre with the seed; same language and overlap rank first
                overlap = len(sg & set(fold(cand[x]["genres"])))
                return (scores[x] + 0.35 * (cand[x]["lang"] == sl) + 0.15 * overlap) if overlap else None

            def usable(x):
                return x in cand and x not in used and quality(cand[x]) >= 6.7 and fit(x) is not None
            # A film the trained model knows: its closest films lead, TMDB's and same-theme titles fill the rest.
            first = sorted({x for x in model_near.get(k, []) if usable(x)}, key=lambda x: -fit(x))
            rest = sorted({(it["type"], it["id"]) for it in list(recs) + list(theme_by_seed.get(k, []))
                           if usable((it["type"], it["id"]))} - set(first), key=lambda x: -fit(x))
            keys = (first + rest)[:20]
            if len(keys) >= 6:
                add(f"because-{k[0]}-{k[1]}", f"Because you liked {info[k]['title']}", keys,
                    why=f"Similar audiences to {info[k]['title']}")
                shown_seed += 1
        for pid, directing, keys in people_rows:
            n = (dir_n if directing else act_n)[pid]
            extra(f"person-{pid}", f"{'Directed by' if directing else 'Starring'} {person_name[pid]}", keys,
                  f"You liked {n} of their titles", f"You liked {n} titles {'by' if directing else 'with'} {person_name[pid]}",
                  floor=-0.2, n=20)
        extra("acclaimed", "Critically acclaimed, picked for you",
              [k for k in cand if quality(cand[k]) >= 7.7 and cand[k]["votes"] >= 800], "The best-reviewed titles that fit your taste",
              "Among the best reviewed", floor=0.2)
        # Something different: people with similar taste rate it, but it sits outside the genres or languages they
        # usually choose. Kept short so it reads as a suggestion, not a mistake.
        # Judged on TMDB's audience lists only: the film model's long tail of weak links would flood this row.
        tnorm = lambda k: tmdb_collab.get(k, 0.0) / tmax[k[0]]
        outside = [k for k in cand if tnorm(k) >= 0.15 and
                   ((lang_share and cand[k]["lang"] not in lang_share) or fit_of(k) < 0.05)]
        extra("different", "Something different", outside, "Outside your usual, but liked by people with your taste",
              "A step outside your usual picks", floor=-0.4, n=16, order=lambda k: -tnorm(k))
        extra("different-feel", "Outside your usual, familiar in feel", familiar,
              "Outside your usual genres and languages, with the pacing and tone of your favourites",
              "Feels like your favourites", floor=-0.4, n=16, order=lambda k: -near[k])
        # Worth a rewatch: things they rated highly, not watched lately, that fit what they are into now.
        now = time.time()
        again = []
        for k, s in pos:
            it = info.get(k)
            if not it or s["w"] < 0.55 or not it["poster"] or not has_seen(s):
                continue
            if s["sources"] & {"watch", "rewatch"} and now - s["ts"] < 120 * 86400:
                continue  # watched in the last four months: too soon
            gs = fold(it["genres"])
            aff = sum(genre_aff.get(g, 0) for g in gs) / len(gs) if gs else 0
            rest = 1.0 if s["sources"] & set(EXPLICIT) else min(3.0, (now - s["ts"]) / YEAR) / 3
            loved = "rewatch" in s["sources"] or "favorite" in s["sources"] or s["w"] >= 0.95
            why = ("You have come back to this before" if "rewatch" in s["sources"] else
                   "A favourite of yours" if "favorite" in s["sources"] else
                   "You loved this" if s["w"] >= 0.95 else "You liked this")
            again.append((0.6 * s["w"] + 0.3 * aff + 0.2 * rest + 0.15 * (quality(it) - 6.4) + 0.1 * loved,
                          {**it, "score": round(s["w"], 3), "why": why}))
        again.sort(key=lambda x: -x[0])
        if len(again) >= 4:
            rows.append({"id": "rewatch", "title": "Worth a rewatch", "subtitle": "Favourites that fit what you are into now",
                         "items": [it for _, it in again[:20]]})

        def taste_fit(k):
            gs = fold(cand[k]["genres"])
            return sum(genre_aff.get(g, 0) for g in gs) / len(gs) if gs else 0
        gems = sorted([k for k in gem_keys if k in cand and k not in used and taste_fit(k) >= 0.35],
                      key=lambda k: -(scores[k] + 0.3 * (quality(cand[k]) - 6.4)))
        add("gems", "Hidden gems", rerank(gems, 24), "Highly rated, lesser known", why="Hidden gem for your taste")
        if len([l for l, v in lang_share.items() if v >= 0.12]) >= 2:
            for l, v in sorted(lang_share.items(), key=lambda x: -x[1]):
                if v >= 0.12:
                    keys = few_heroes(sorted([k for k in cand if cand[k]["lang"] == l and k not in used], key=lambda k: -scores[k]))[:24]
                    add(f"lang-{l}", f"More in {LANG_NAMES.get(l, l.upper())}", keys, mark=False)
    else:
        pop = sorted(cand, key=lambda k: -cand[k]["votes"])
        add("popular", "Popular right now", pop[:30], "Tell us what you like to make this personal", why="Popular")

    profile = {
        "languages": [{"code": l, "name": LANG_NAMES.get(l, l.upper()), "share": round(v, 2)}
                      for l, v in sorted(lang_share.items(), key=lambda x: -x[1]) if v >= 0.03],
        "genres": [{"name": GENRES[g], "score": round(v, 2)} for g, v in sorted(genre_aff.items(), key=lambda x: -x[1])
                   if g in GENRES and abs(v) >= 0.1],
        "liked": len([1 for s in sig.values() if s["w"] > 0.15]),
        "disliked": len([1 for s in sig.values() if s["w"] < -0.15]),
        "sources": dict(Counter(src for s in sig.values() for src in s["sources"])),
    }
    top_c = sorted(((k, cnorm(k)) for k in cand), key=lambda x: -x[1])[:900]
    # The film model's view of every film it links to this person (not only today's candidates), on the same scale
    # as "collab", so Discover, moods, filters, releases and people pages get it too. Kept to the strongest 4000.
    m_scale = (t_max / cmax["movie"]) if m_norm else 0.0
    mcollab = sorted(((fid, min(1.0, v * m_scale)) for fid, v in m_norm.items() if ("movie", fid) not in hidden),
                     key=lambda x: -x[1])[:MODEL_CACHE_FILMS]
    s_scale = (SERIES_TRUST * (max((v for k, v in tmdb_collab.items() if k[0] == "tv"), default=0) or 1.0) / cmax["tv"]) if s_norm else 0.0
    scollab = sorted(((sid, min(1.0, v * s_scale)) for sid, v in s_norm.items() if ("tv", sid) not in hidden),
                     key=lambda x: -x[1])[:MODEL_CACHE_FILMS]
    model = {"genre_aff": {str(g): round(v, 3) for g, v in genre_aff.items()}, "lang_share": lang_share, "dub": bool(dub_langs), "dub_langs": dub_langs,
             "note_langs": note_langs, "anime": anime_on, "trained": model_used,
             "collab": {f"{k[0]}:{k[1]}": round(c, 3) for k, c in top_c if c > 0.02},
             "mcollab": {str(fid): round(c, 3) for fid, c in mcollab if c >= 0.005},
             "scollab": {str(sid): round(c, 3) for sid, c in scollab if c >= 0.005}, "series": series_used,
             "feel": {n: round(v, 3) for n, v in feel_pref.items()}}
    result = {"rows": rows, "profile": profile, "built_at": time.time(), "model": model}
    if DEBUG is not None:   # scripts/test_engine.py looks inside
        DEBUG.update(collab=dict(collab), tmdb_collab=tmdb_collab, hidden=hidden, cover=cover, m_norm=m_norm,
                     s_norm=s_norm, cand=set(cand), cmax=cmax, feel=feel_pref, near=near if has_taste else {}, scores=dict(scores), hero=hero)
    if tmdb_failed[0] > 5 or (not rows and sig):
        # TMDB was not answering: these picks are thin or empty. Hand them back, but build again next time.
        print(f"[engine] picks not kept: {tmdb_failed[0]} TMDB requests failed during the build", flush=True)
        return result
    db.run("INSERT OR REPLACE INTO rec_cache(user_id, sigver, body, ts) VALUES(?,?,?,?)",
           (user_id, user["sigver"], json.dumps(result), time.time()))
    return result


async def onboarding_titles(langs, group_keys, liked, exclude):
    """Well-known titles to react to. Adapts: once a few are loved, their neighbours are mixed in."""
    langs = langs or ["en"]
    genres = [g for k in group_keys if k in GROUP_BY_KEY for g in GROUP_BY_KEY[k]["genres"]]
    jobs = []
    for l in langs[:5]:
        for mt in ("movie", "tv"):
            base = {"with_original_language": l, "sort_by": "vote_count.desc"}
            jobs.append(tmdb.discover(mt, pages=1, **base))
            if genres:
                gp = "|".join(str(TV_UNFOLD.get(g, g) if mt == "tv" else g) for g in genres)
                jobs.append(tmdb.discover(mt, pages=2, with_genres=gp, **base))
    allowed = set(langs)
    if "anime" in group_keys:
        allowed.add("ja")
        for mt in ("tv", "movie"):
            jobs.insert(0, tmdb.discover(mt, pages=2, with_keywords=str(ANIME_KW), with_original_language="ja",
                                         sort_by="vote_count.desc"))
    lists = await asyncio.gather(*jobs)
    near = await asyncio.gather(*[tmdb.recommendations(mt, tid) for mt, tid in liked[-6:]])
    # With the trained film model, ask next about the films it thinks this person is most likely to know and like,
    # judged from everything they have liked so far. Each answer then sharpens the picks far more than a random
    # popular title would.
    m_scores, _, _ = model_scores([(k, {"eff": 1.0}) for k in liked], [])
    guess = [fid for fid, v in sorted(m_scores.items(), key=lambda x: -x[1]) if v > 0 and ("movie", fid) not in set(exclude)][:36]
    gdets = await asyncio.gather(*[tmdb.details("movie", fid) for fid in guess])
    guessed = [tmdb.compact(d, "movie") for d in gdets if d.get("id")]
    if len(guessed) >= 6:
        # The model's guesses lead (three slots a round); TMDB's weaker lists are kept only for liked series.
        near = [guessed[i::3] for i in range(3)] + [lst for (mt, _), lst in zip(liked[-6:], near) if mt == "tv"]
    elif not liked:
        # Nothing rated yet: the films the model links most often are the most telling first answers. Two slots a
        # round, next to the per-language and taste-group titles; only those in the person's languages are shown.
        hubs = [fid for fid in model_hubs() if ("movie", fid) not in set(exclude)][:60]
        hdets = await asyncio.gather(*[tmdb.details("movie", fid) for fid in hubs])
        known = [tmdb.compact(d, "movie") for d in hdets if d.get("id")]
        known = [x for x in known if x["lang"] in langs]
        if known:
            near = [known[0::2], known[1::2]]
    seen, out = set(exclude), []
    # Interleave so every language and the "more like your picks" titles all appear early.
    buckets = [list(l) for l in near] + [list(l) for l in lists]
    while any(buckets) and len(out) < 60:
        for b in buckets:
            while b:
                it = b.pop(0)
                k = (it["type"], it["id"])
                if k not in seen and it["poster"] and (it["lang"] in allowed):
                    seen.add(k)
                    out.append(it)
                    break
    return out


async def group_previews(langs):
    """Three example posters per taste group, in the person's own languages."""
    langs = langs or ["en"]
    async def one(g):
        if g.get("anime"):
            lst = await tmdb.discover("tv", with_keywords=str(ANIME_KW), with_original_language="ja", sort_by="vote_count.desc")
            return {"key": g["key"], "label": g["label"],
                    "examples": [{"poster": x["poster"], "title": x["title"]} for x in lst if x["poster"]][:3]}
        lists = await asyncio.gather(*[tmdb.discover("movie", with_original_language=l, sort_by="vote_count.desc",
                                                     with_genres=",".join(map(str, g["genres"][:1])))
                                       for l in langs[:3]])
        posters, i = [], 0
        while len(posters) < 3 and any(i < len(l) for l in lists):
            for l in lists:
                if i < len(l) and l[i]["poster"] and len(posters) < 3:
                    posters.append({"poster": l[i]["poster"], "title": l[i]["title"]})
            i += 1
        return {"key": g["key"], "label": g["label"], "examples": posters}
    return await asyncio.gather(*[one(g) for g in GROUPS])


async def model_for(user_id):
    """The person's taste in a compact form, for scoring titles outside the prepared rows."""
    return (await build(user_id)).get("model") or {"genre_aff": {}, "lang_share": {}, "collab": {}, "dub": False, "dub_langs": []}


def personal_score(model, it, avail=None):
    """Same formula the rows use, for any TMDB title (new releases, search and filter results).
    avail: this title's {lang: (probability, confirmed)} from audio.availability; guessed when left out.
    Models cached by older versions have no dub languages and score as before."""
    gs = fold(it.get("genres"))
    aff = model.get("genre_aff") or {}
    content = sum(aff.get(str(g), 0) for g in gs) / len(gs) if gs else 0
    lt, _ = lang_term(it, model.get("lang_share") or {}, model.get("dub_langs") or [], avail)
    if model.get("anime") and is_anime(it):
        lt = max(lt, 0.12)
    # Collaborative fit: the rows' own value when the title was a candidate there, else the film model's (models
    # cached before 0.3.2 have no "mcollab" and simply score without it).
    c = (model.get("collab") or {}).get(f"{it['type']}:{it['id']}")
    if c is None:
        c = (model.get("mcollab" if it.get("type") == "movie" else "scollab") or {}).get(str(it["id"]), 0.0)
    return taste_score(c, content, it, lt) + feel_term(model.get("feel") or {}, it.get("type"), it["id"])


def hidden_keys(user_id):
    """Titles the person has already watched, rated or dismissed."""
    marks = ",".join("?" * len(HIDE_SOURCES))
    return {(r["media_type"], r["tmdb_id"]) for r in db.q(
        f"SELECT DISTINCT media_type, tmdb_id FROM signals WHERE user_id=? AND source IN ({marks})", (user_id, *HIDE_SOURCES))}
