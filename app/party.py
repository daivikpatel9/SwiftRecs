"""Group watch: picks for several people watching together. Called "party" in code, since "groups" already means
the taste groups chosen during setup.

Membership is opt-in only: a person is in a party because they created it or opened its invite code themselves.
Nobody sees another member's history, ratings or devices: per title only each member's fit (0..1) is shared, and
every sentence is built from those fits and from genre-level taste, never from what anyone watched or liked. Two
exceptions are said on purpose: a member's want/pass on a title and their chosen moods are shown to that party by
name, and a "Because ..." row may name a title a member liked only if that member switched on `party_titles`
(their own setting, off by default; never for someone the host added). Each viewer always sees their own."""
import asyncio
import hashlib
import itertools
import json
import secrets
import time
from datetime import date, timedelta

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from . import audio, db, engine, extras, tmdb

router = APIRouter()
MAX_MEMBERS, MAX_PARTIES = 8, 12
SEATS, MIN_SEATS = 4, 2
VOTES, MAX_VOTES, BALLOT = ("want", "pass"), 300, 24
WANT_FIT = 0.9
CACHE_TTL = 600
ANCHOR_PCT, ANCHOR_FLOOR = 0.9, 0.3
MEAN_W, MIN_W = 0.6, 0.4
FAIR_BONUS = 0.15
CARD = ("id", "type", "title", "year", "poster", "backdrop", "overview", "lang", "genres", "vote", "votes", "pop", "date")
WORKS, STRETCH = 0.6, 0.4          # a fit from which a title "works" for a person, and below which it is a stretch
MOOD_MODES, MAX_MOODS = ("host", "each"), 3
NEW_DAYS = 90
NUM = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight"}
# Genres as a plural noun ("thrillers") and as a describing word ("crime" in "crime dramas"), for row titles.
NOUN = {28: "action films", 12: "adventures", 16: "animated films", 35: "comedies", 80: "crime stories", 99: "documentaries",
        18: "dramas", 10751: "family films", 14: "fantasy", 36: "history titles", 27: "horror", 10402: "music films",
        9648: "mysteries", 10749: "romances", 878: "sci-fi", 53: "thrillers", 10752: "war stories", 37: "westerns"}
ADJ = {28: "action", 80: "crime", 878: "sci-fi", 14: "fantasy", 27: "horror", 10749: "romantic", 36: "historical",
       10752: "war", 9648: "mystery", 16: "animated", 10751: "family", 12: "adventure"}
HEAD = (18, 53, 35, 9648, 10749, 27)
_cache = {}


# ---------------------------------------------------------------- the maths (plain data in, plain data out)
def percentile(values, p):
    vals = sorted(values)
    if not vals:
        return 0.0
    i = p * (len(vals) - 1)
    lo = int(i)
    hi = min(lo + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (i - lo)


def anchor_of(own_scores):
    """What "a great pick for this person" scores: the 90th percentile of their own picks' scores. Scores are not
    normalised per person, so a fit is measured against each member's own best."""
    return max(ANCHOR_FLOOR, percentile(own_scores, ANCHOR_PCT))


def fit_of(raw, anchor):
    return max(0.0, min(1.0, raw / anchor))


def group_score(fits):
    """Mostly the average, but the least happy person pulls it down: a title one person dislikes rarely wins."""
    return MEAN_W * sum(fits) / len(fits) + MIN_W * min(fits)


def level(fit):
    return "love" if fit >= 0.8 else "like" if fit >= 0.6 else "ok" if fit >= 0.4 else "no"


def describe(fits):
    """fits: [{"id", "name", "fit"}] for the people present -> the per-title fields the page shows."""
    vals = [f["fit"] for f in fits]
    n, lo, hi = len(vals), min(vals), max(vals)
    g = group_score(vals)
    others = lambda i: (sum(vals) - vals[i]) / (n - 1)
    top = max(range(n), key=lambda i: vals[i])
    best_for = fits[top]["name"] if vals[top] - others(top) >= 0.12 else None
    # Furthest from the rest; on a tie (always, with two people) the one it suits less, which is the more useful news.
    far = max(range(n), key=lambda i: (round(abs(vals[i] - others(i)), 9), vals[i] < others(i)))
    gap = vals[far] - others(far)
    differs = {"name": fits[far]["name"], "dir": "more" if gap > 0 else "less"} if abs(gap) >= 0.2 else None
    stretch = differs["name"] if differs and differs["dir"] == "less" else None
    lovers = [f["name"] for f in fits if f["fit"] >= 0.8]
    if lo >= 0.75:
        tag, why = "Everyone's pick", "A strong match for all of you"
    elif lo >= 0.55 and hi - lo < 0.2:
        tag, why = "Safe bet", "A safe bet: all of you should enjoy it"
    else:
        # "Best for" one person reads wrongly when several will love it; then the stretch is the news.
        tag = (f"A stretch for {stretch}" if stretch and len(lovers) >= 2 else f"Best for {best_for}" if best_for
               else f"A stretch for {stretch}" if stretch else None)
        if len(lovers) >= 2:
            who = " and ".join(lovers) if len(lovers) == 2 else "Most of you" if len(lovers) >= n - 1 else f"{len(lovers)} of you"
            first = f"{who} will love it"
        else:
            first = f"{lovers[0]} will love it" if lovers else f"Best for {best_for}" if best_for else ""
        if first and stretch:
            why = f"{first}; a stretch for {stretch}"
        elif stretch:
            why = f"A stretch for {stretch}"
        else:
            why = first or ("A good match for all of you" if g >= 0.6 else "Worth a try for the group")
    return {"match": round(100 * g), "fits": [{**f, "fit": round(f["fit"], 2), "level": level(f["fit"])} for f in fits],
            "best_for": best_for, "differs": differs, "tag": tag, "why": why}


def works_level(n, of):
    return "all" if n == of else "most" if (n >= of - 1 and of >= 3) or n * 2 > of else "some"


def works(fits):
    """fits: [(name, fit)] for the people present -> ({n, of, level}, the line the card shows)."""
    of, n = len(fits), sum(f >= WORKS for _, f in fits)
    low = [name for name, f in fits if f < STRETCH]
    line = "Works for everyone" if n == of else ("A fair match for everyone" if not low else "Not a strong match for anyone") if n == 0 else f"Works for {n} of {of}"
    if len(low) == 1 and n:
        line += f" · a stretch for {low[0]}"
    return {"n": n, "of": of, "level": works_level(n, of)}, line


def and_list(words, last="and"):
    words = list(words)
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} {last} {words[-1]}"


def how_many(k, n):
    return "all of you" if k == n and n > 2 else "both of you" if k == n else f"{NUM.get(k, k)} of you"


def genre_words(gs):
    """[28, 53] -> "Action films and thrillers"."""
    return and_list([NOUN.get(g, engine.GENRES[g].lower()) for g in gs]).capitalize()


def phrase(gs):
    """What kind of title a set of genres is, as "the ... Sam goes for" reads it: "crime dramas", "comedies"."""
    head = next((g for g in gs if g in HEAD), None)
    adj = next((g for g in gs if g != head and g in ADJ), None)
    if head and adj:
        return f"{ADJ[adj]} {NOUN[head]}"
    g = head or next(iter(gs), None)
    return NOUN.get(g, "kind of titles")


def _days_old(d):
    try:
        return (date.today() - date.fromisoformat(d)).days
    except (TypeError, ValueError):
        return None


def reasons(r, ctx):
    """Up to three short sentences on why a title is picked, from votes, fits, genre-level taste, closeness to the
    members' favourites (counted, never named) and the title's own data."""
    n, it, out = len(ctx), r["it"], []
    wants = [m["name"] for m in ctx if r["votes"].get(m["id"]) == "want"]
    if wants:
        out.append(f"{and_list(wants)} asked for it")
    gs = engine.fold(it.get("genres"))
    likes = {g: sum((m["model"].get("genre_aff") or {}).get(str(g), 0) > 0.2 for m in ctx) for g in gs}
    shared = [g for g in gs if likes[g] == n]
    most = [g for g in gs if n >= 3 and likes[g] == n - 1]
    if shared:
        out.append(f"{genre_words(shared[:2])}, which {'you both' if n == 2 else 'all of you'} like")
    elif most:
        out.append(f"{genre_words(most[:1])}, which {how_many(n - 1, n)} like")
    top = [m["name"] for m in ctx if r["fits"][m["id"]] >= 0.8 and r["votes"].get(m["id"]) != "want"]
    if top:
        out.append("A top pick for every one of you" if len(top) == n else f"A top pick for {and_list(top)}")
    key = f"{r['key'][0]}:{r['key'][1]}"
    close = sum((m["model"].get("collab") or {}).get(key, 0) >= 0.3 for m in ctx)
    if close >= 2:
        out.append(f"Close to favourites of {how_many(close, n)}")
    age = _days_old(it.get("date"))
    if r.get("new_season"):
        out.append("A new season is out")
    elif age is not None and 0 <= age <= 31:
        out.append("New this month")
    elif age is not None and 0 <= age <= NEW_DAYS:
        out.append("New in the last three months")
    if (it.get("vote") or 0) >= 7.8 and (it.get("votes") or 0) >= 500:
        out.append(f"Rated {it['vote']:.1f} by viewers on TMDB")
    return out[:3]


def fair_pick(cands, n, bonus=FAIR_BONUS, same_genre=3, window=10):
    """Greedy row of up to n candidates ({"key", "g", "fits": {member: fit}, "genre", "coll"}). Each step favours
    the member whose picks so far suit them least, so nobody is the one who compromises on every pick. At most
    `same_genre` of one primary genre in any `window` in a row, and one film per collection."""
    pool = sorted(cands, key=lambda c: -c["g"])[: n * 6]
    ids = list(pool[0]["fits"]) if pool else []
    total, picked, colls = dict.fromkeys(ids, 0.0), [], set()
    while pool and len(picked) < n:
        low = min(ids, key=lambda u: total[u]) if picked else None   # same count for all: lowest total = lowest average
        recent = [c.get("genre") for c in picked[-(window - 1):]]
        free = [c for c in pool if c.get("coll") is None or c["coll"] not in colls]
        ok = [c for c in free if c.get("genre") is None or recent.count(c["genre"]) < same_genre] or free
        if not ok:
            break
        c = max(ok, key=lambda c: c["g"] + (bonus * c["fits"][low] if low else 0.0))
        pool.remove(c)
        picked.append(c)
        if c.get("coll") is not None:
            colls.add(c["coll"])
        for u in ids:
            total[u] += c["fits"][u]
    return picked


def differ_clearly(recs, top=40):
    """The group's tastes clearly part ways when its best titles still split them (median spread of fits >= 0.2)."""
    spreads = sorted(max(r["fits"].values()) - min(r["fits"].values()) for r in recs[:top])
    return bool(spreads) and percentile(spreads, 0.5) >= 0.2


# ---------------------------------------------------------------- scoring titles for the people present
async def context(present, frozen=None):
    """Each present member's model, hidden titles, anchor and languages. Builds are cached per person (rec_cache).
    frozen: {member: snapshot} for people the host added, whose taste is kept as it was when they were added."""
    frozen = frozen or {}
    users = {r["id"]: r for r in db.q(f"SELECT id, name, langs FROM users WHERE id IN ({','.join('?' * len(present))})", present)}
    live = [u for u in present if u not in frozen]
    builds = dict(zip(live, await asyncio.gather(*[engine.build(u) for u in live])))
    ctx = []
    for u in present:
        name = (users.get(u) or {"name": None})["name"] or "Someone"
        if u in frozen:
            s = frozen[u]
            ctx.append({"id": u, "name": name, "model": s["model"], "rows": s["rows"], "langs": s["langs"], "frozen": True,
                        "hidden": {tuple(k) for k in s["hidden"]}, "anchor": s["anchor"], "thin": s.get("thin", False)})
            continue
        b = builds[u]
        model = b.get("model") or {"genre_aff": {}, "lang_share": {}, "collab": {}, "dub": False, "dub_langs": []}
        rows = [r for r in b.get("rows") or [] if r["id"] != "rewatch"]
        own = [it.get("score", 0) for r in rows for it in r["items"]]
        langs = list(dict.fromkeys((model.get("dub_langs") or []) + extras.user_langs(users.get(u) or {"langs": "{}"})))
        ctx.append({"id": u, "name": name, "model": model, "rows": rows, "langs": langs,
                    "hidden": engine.hidden_keys(u), "anchor": anchor_of(own)})
    return ctx


async def snapshot(uid):
    """What context() needs for one person, as it is now, as JSON: rows cut to the card fields and score."""
    m = (await context([uid]))[0]
    rows = [{"id": r["id"], "items": [{**{f: it.get(f) for f in CARD}, "score": it.get("score", 0)} for it in r["items"]]}
            for r in m["rows"]]
    return json.dumps({"model": m["model"], "rows": rows, "langs": m["langs"], "hidden": sorted(m["hidden"]),
                       "anchor": m["anchor"], "thin": _thin(uid, m["model"]), "at": time.time()}, separators=(",", ":"))


def voted_fit(fit, vote):
    """A member's own say outweighs the model: want lifts their fit to at least WANT_FIT."""
    return max(fit, WANT_FIT) if vote == "want" else fit


def score(ctx, items, rewatch="none", votes=None, drop_passed=True):
    """Every title with a poster, scored for the group, best first. rewatch: none drops a title anyone present has
    seen; less lowers it by the share of them who have; any leaves it be. votes: {key: {member: want|pass}} for the
    people present; pass is a veto for this party: a title any of them passed on is dropped (unless drop_passed is
    False). Nothing here touches anyone's own taste data."""
    votes = votes or {}
    keep = {}
    for it in items:
        if it.get("poster") and it.get("id"):
            keep.setdefault((it["type"], it["id"]), it)
    avails = [audio.availability(keep, m["langs"]) for m in ctx]
    out = []
    for k, it in keep.items():
        seen_by = sum(k in m["hidden"] for m in ctx)
        if seen_by and rewatch == "none":
            continue
        vs = votes.get(k) or {}
        if drop_passed and any(vs.get(m["id"]) == "pass" for m in ctx):
            continue
        fits = {m["id"]: voted_fit(fit_of(engine.personal_score(m["model"], it, av.get(k)), m["anchor"]), vs.get(m["id"]))
                for m, av in zip(ctx, avails)}
        g = group_score(list(fits.values()))
        if rewatch == "less" and seen_by:
            g *= 1 - extras.REWATCH_LESS * seen_by / len(ctx)
        out.append({"key": k, "it": it, "fits": fits, "g": g, "seen_by": seen_by, "votes": vs,
                    "genre": (engine.fold(it.get("genres")) or [None])[0], "coll": None})
    out.sort(key=lambda r: -r["g"])
    return out


def card(r, ctx, rewatch):
    fits = [{"id": m["id"], "name": m["name"], "fit": r["fits"][m["id"]]} for m in ctx]
    out = {**{f: r["it"].get(f) for f in CARD}, "score": round(r["g"], 3), **describe(fits)}
    out["works"], out["works_line"] = works([(f["name"], f["fit"]) for f in out["fits"]])   # the fits as shown
    out["reasons"] = reasons(r, ctx)
    if rewatch != "none":
        out["seen_by"] = r["seen_by"]
    # "party_votes", not "votes": a card's "vote" and "votes" are already TMDB's rating and its number of votes.
    said = {v: [m["name"] for m in ctx if r["votes"].get(m["id"]) == v] for v in VOTES}
    if any(said.values()):
        out["party_votes"] = said
    return out


def _collections(recs):
    """Collection of each film, from TMDB answers already cached (the members' builds fetched their best films)."""
    for r in recs:
        if r["key"][0] == "movie":
            d = db.cache_get(f"/movie/{r['key'][1]}?append_to_response=keywords,credits,external_ids", 30 * tmdb.DAY) or {}
            c = d.get("belongs_to_collection")
            r["coll"] = c.get("id") if isinstance(c, dict) else None


async def _trending(kind):
    kinds = [kind] if kind in ("movie", "tv") else ["movie", "tv"]
    res = await asyncio.gather(*[tmdb.get(f"/trending/{mt}/week", {}, ttl=tmdb.DAY) for mt in kinds])
    return [it for mt, b in zip(kinds, res) for it in (tmdb.compact(x, mt) for x in b.get("results") or [] if x.get("id"))
            if engine.passes_floor(it)]


def pool_of(ctx, kind):
    return [it for m in ctx for r in m["rows"] for it in r["items"] if kind == "all" or it["type"] == kind]


async def with_voted(items, votes, kind):
    """The pool plus every voted title missing from it (details from the cached TMDB answers), so a title someone
    asked for is still scored after it drops out of everyone's picks."""
    have = {(it["type"], it["id"]) for it in items}
    need = [k for k in votes if k not in have and kind in ("all", k[0])]
    dets = await asyncio.gather(*[tmdb.details(mt, i) for mt, i in need])
    return items + [tmdb.compact(d, mt) for (mt, _), d in zip(need, dets) if d.get("id")]


DETAILS = "?append_to_response=keywords,credits,external_ids"   # how tmdb.details() is cached


def _cached(mt, i):
    """A title's card data from the cached TMDB details, or None. Never asks TMDB."""
    d = db.cache_get(f"/{mt}/{i}{DETAILS}", 30 * tmdb.DAY) or {}
    return tmdb.compact(d, mt) if d.get("id") else None


def seeds_of(ctx, kind):
    """Per member, up to four titles they liked and watched, each with the titles closest to it. Seeds are the
    member's own "Because you liked" rows and, for someone who joined themself, their strongest likes; someone the
    host added counts with their snapshot only. Near titles: those rows, the film model or series table, and TMDB's
    recommendations already cached. Nothing is fetched. The seed titles stay on the server (see render())."""
    out = {}
    for m in ctx:
        near_rows, keys = {}, []
        for r in m["rows"]:
            mt, _, i = r["id"][len("because-"):].partition("-") if r["id"].startswith("because-") else ("", "", "")
            if mt in ("movie", "tv") and i.isdigit():
                keys.append((mt, int(i)))
                near_rows[keys[-1]] = r["items"]
        if not m.get("frozen"):
            sig = engine.load_signals(m["id"])
            keys += [k for k, s in sorted(sig.items(), key=lambda x: -x[1]["eff"])[:40]
                     if s["eff"] > 0.5 and engine.has_seen(s) and k not in keys]
        seeds = []
        for k in keys:
            info = len(seeds) < 4 and _cached(*k)
            if not info:
                continue
            near = list(near_rows.get(k, []))
            for page in (1, 2):
                b = db.cache_get(f"/{k[0]}/{k[1]}/recommendations?page={page}", 7 * tmdb.DAY) or {}
                near += [tmdb.compact(x, k[0]) for x in b.get("results") or [] if x.get("id")]
            nb = engine.model_neighbours(k[1], 30) if k[0] == "movie" else engine.series_neighbours(k[1], 30)
            near += [x for x in (_cached(k[0], i) for i in nb) if x]
            near = [x for x in near if kind in ("all", x["type"])]
            if near:
                seeds.append({"uid": m["id"], "name": m["name"], "key": k, "title": info["title"],
                              "phrase": phrase(engine.fold(info["genres"])), "near": near})
        out[m["id"]] = seeds
    return out


def because_options(ctx, seeds, near):
    """Pairs of favourites of two different members, most promising first: (quality, seed, seed, title keys). Titles
    close to both seeds lead, then those close to either that suit the group; no seed is ever offered itself."""
    every = {s["key"] for ss in seeds.values() for s in ss}
    for ss in seeds.values():
        for s in ss:
            s["keys"] = [k for k in dict.fromkeys((x["type"], x["id"]) for x in s["near"]) if k in near and k not in every]
    options = []
    for a, b in itertools.combinations(ctx, 2):
        for sa, sb in itertools.product(seeds[a["id"]], seeds[b["id"]]):
            if sa["key"] == sb["key"]:
                continue
            A, B = set(sa["keys"]), set(sb["keys"])
            both = A & B
            val = {k: near[k]["g"] + (0.12 if k in both else 0.0) for k in A | B}
            picks = sorted((k for k in val if near[k]["g"] >= (0.35 if k in both else 0.45)), key=lambda k: -val[k])
            if len(picks) >= 6:
                top = [val[k] for k in picks[:8]]
                options.append((sum(top) / len(top) + 0.01 * len(both), sa, sb, picks))
    return sorted(options, key=lambda o: -o[0])


def blend_pairs(ctx):
    """Different favourite genres of two different members, the strongest pairs first: (value, a, genre, b, genre)."""
    aff = lambda m, g: (m["model"].get("genre_aff") or {}).get(str(g), 0)
    tops = {m["id"]: [int(g) for g, v in sorted((m["model"].get("genre_aff") or {}).items(), key=lambda x: -x[1])
                      if v > 0.3 and str(g).isdigit() and int(g) in engine.GENRES][:3] for m in ctx}
    best = {}
    for a, b in itertools.permutations(ctx, 2):
        for ga, gb in itertools.product(tops[a["id"]], tops[b["id"]]):
            if ga == gb or aff(a, gb) < -0.1 or aff(b, ga) < -0.1:
                continue
            v = aff(a, ga) + aff(b, gb) + 0.3 * (ga not in tops[b["id"]] and gb not in tops[a["id"]])   # truly different
            if v > best.get(frozenset((ga, gb)), (0,))[0]:
                best[frozenset((ga, gb))] = (v, a, ga, b, gb)
    return sorted(best.values(), key=lambda x: -x[0])[:4]


def _tv_genre(g):
    g = engine.TV_UNFOLD.get(g, g)
    return g if g in extras.TV_GENRES or g in engine.TV_FOLD else None


async def _fetch_more(ctx, kind, pairs):
    """Trending, recent releases in the members' languages, and titles of each blend pair: TMDB answers, cached."""
    today = date.today()
    since = (today - timedelta(days=NEW_DAYS)).isoformat()
    langs = "|".join(list(dict.fromkeys(l for m in ctx for l in m["langs"][:2]))[:4]) or "en"
    kinds = [kind] if kind in ("movie", "tv") else ["movie", "tv"]
    new = [tmdb.discover(mt, pages=2, sort_by="popularity.desc", with_original_language=langs,
                         **{f"{'primary_release_date' if mt == 'movie' else 'air_date'}.gte": since,
                            f"{'primary_release_date' if mt == 'movie' else 'air_date'}.lte": today.isoformat(),
                            "vote_count.gte": 20}) for mt in kinds]
    blends = []
    for i, (_, _, ga, _, gb) in enumerate(pairs):
        for mt in kinds:
            x, y = (ga, gb) if mt == "movie" else (_tv_genre(ga), _tv_genre(gb))
            if x and y:
                blends.append((i, tmdb.discover(mt, pages=1, sort_by="vote_count.desc", with_genres=f"{x},{y}",
                                                with_original_language=langs, **{"vote_average.gte": 6.3, "vote_count.gte": 50})))
    res = await asyncio.gather(_trending(kind), *new, *[j for _, j in blends])
    return res[0], [x for lst in res[1:1 + len(new)] for x in lst if engine.passes_floor(x) or x.get("votes", 0) >= 20], \
        [x for lst in res[1 + len(new):] for x in lst if engine.passes_floor(x)]


async def _new_seasons(cands):
    """Series among cands with a season (not the first) that started within NEW_DAYS. Details are cached a month."""
    dets = await asyncio.gather(*[tmdb.details("tv", r["key"][1]) for r in cands])
    out = set()
    for r, d in zip(cands, dets):
        if any((s.get("season_number") or 0) >= 2 and 0 <= (_days_old(s.get("air_date")) if s.get("air_date") else -1) <= NEW_DAYS
               for s in d.get("seasons") or []):
            out.add(r["key"])
    return out


def _works_rank(r):
    fits = [round(v, 2) for v in r["fits"].values()]
    return {"all": 2, "most": 1, "some": 0}[works_level(sum(f >= WORKS for f in fits), len(fits))]


async def group_rows(ctx, kind, rewatch, votes=None):
    """The group's home page: {"hero": card or None, "rows": [...]}. Rows built from members' own favourites carry
    a server-side "_say" that render() turns into words for each viewer."""
    votes = votes or {}
    recs = score(ctx, await with_voted(pool_of(ctx, kind), votes, kind), rewatch, votes)
    rows, used = [], set()

    def add(rid, rkind, title, picked, subtitle="", why=None, n=20, least=4, say=None):
        picked = picked[:n]
        if len(picked) >= least:
            row = {"id": rid, "kind": rkind, "title": title, "subtitle": subtitle, "why": why or subtitle or title,
                   "items": [card(r, ctx, rewatch) for r in picked]}
            if say:
                row["_say"] = say
            rows.append(row)
            return {r["key"] for r in picked}
        return set()

    fresh = lambda r: r["key"] not in used
    pairs = blend_pairs(ctx)
    try:
        trend_raw, new_raw, blend_raw = await _fetch_more(ctx, kind, pairs)
    except Exception as e:   # TMDB not answering: those rows are simply left out
        print(f"[party] trending, new and blend titles skipped: {e}", flush=True)
        trend_raw, new_raw, blend_raw = [], [], []
    trend = score(ctx, trend_raw, rewatch, votes)
    every = {}
    for r in recs + trend + score(ctx, new_raw + blend_raw, rewatch, votes):
        every.setdefault(r["key"], r)
    seeds = seeds_of(ctx, kind)
    near = {r["key"]: r for r in score(ctx, [x for ss in seeds.values() for s in ss for x in s["near"]], rewatch, votes)}

    # The one pick for the top of the page: works for everyone (else most of you), with a picture to show.
    pics = [r for r in recs if r["it"].get("backdrop")]
    top = max(pics, key=lambda r: (_works_rank(r), r["g"]), default=None)
    hero = card(top, ctx, rewatch) if top and _works_rank(top) else None
    used |= {top["key"]} if hero else set()   # it may still lead a top row

    wanted = [r for r in recs if "want" in r["votes"].values() and "pass" not in r["votes"].values()]
    used |= add("wanted", "wanted", "Asked for by the party", wanted, "Titles someone here said they want to watch", least=2)
    for mt, rid, title in (("movie", "top-movies", "Top films for all of you"), ("tv", "top-tv", "Top series for all of you")):
        if kind in ("all", mt):
            cands = [r for r in recs if r["key"][0] == mt][:120]
            _collections(cands)
            add(rid, "top", title, fair_pick(cands, 20), "Taking turns, so nobody compromises on every pick",
                "Ranked for the group, each pick favouring whoever the picks so far suit least")
    used |= add("everyone", "everyone", "Everyone's picks", [r for r in recs if fresh(r) and min(r["fits"].values()) >= 0.75],
                "A strong match for every one of you")

    # Because two of you liked ...: one favourite each of two members, each favourite used once.
    taken, nb = set(), 0
    for _, sa, sb, picks in because_options(ctx, seeds, near):
        if nb >= 3:
            break
        if sa["key"] in taken or sb["key"] in taken:
            continue
        got = add(f"because-{nb + 1}", "because", "", [near[k] for k in picks if k not in used], "Close to a favourite of each, titles near both first",
                  "Built from one favourite each of two of you: titles close to both come first, then the closest that suit the group",
                  least=6, say={"kind": "because", "seeds": [{f: s[f] for f in ("uid", "name", "title", "phrase")} for s in (sa, sb)]})
        if got:
            used |= got
            taken |= {sa["key"], sb["key"]}
            nb += 1

    # Two different favourite genres of two members, in one title.
    nb = 0
    for _, a, ga, b, gb in pairs:
        if nb >= 3:
            break
        both = [r for r in every.values() if fresh(r) and {ga, gb} <= set(engine.fold(r["it"].get("genres"))) and r["g"] >= 0.45]
        both.sort(key=lambda r: -r["g"])
        got = add(f"blend-{min(ga, gb)}-{max(ga, gb)}", "blend", "", both, "Titles that are both, ordered for the group",
                  "Two different favourite genres from two of you, in one title",
                  say={"kind": "blend", "a": [a["id"], a["name"], ga], "b": [b["id"], b["name"], gb]})
        used |= got
        nb += bool(got)

    if differ_clearly(recs):
        for m in ctx:
            mine = [r for r in recs if fresh(r) and r["fits"][m["id"]] >= 0.85
                    and all(v >= 0.45 for u, v in r["fits"].items() if u != m["id"])]
            used |= add(f"turn-{m['id']}", "turn", f"{m['name']}'s turn", mine, "Their favourites that the rest of you should enjoy")

    if len(ctx) >= 3:   # strong for all but one person
        alts = []
        for m in ctx:
            lst = [r for r in recs if fresh(r) and r["fits"][m["id"]] < 0.5 and all(v >= 0.65 for u, v in r["fits"].items() if u != m["id"])]
            alts.append((len(lst), m, lst))
        n_, m, lst = max(alts, key=lambda x: x[0])
        used |= add("most", "most", "Works for most of you", lst, f"Great for the rest of you, a stretch for {m['name']}",
                    f"Strong for everyone else; {m['name']} might find these a stretch")

    shared = [g for g in engine.GENRES if all(m["model"].get("genre_aff", {}).get(str(g), 0) > 0.2 for m in ctx)]
    shared.sort(key=lambda g: -min(m["model"]["genre_aff"][str(g)] for m in ctx))
    for g in shared[:3]:
        lst = [r for r in recs if fresh(r) and g in engine.fold(r["it"].get("genres")) and r["g"] >= 0.4]
        split = [(mt, [r for r in lst if r["key"][0] == mt]) for mt in ("movie", "tv")]
        why = f"{engine.GENRES[g]} is a genre every one of you likes"
        if kind == "all" and all(len(x) >= 6 for _, x in split):
            for mt, x in split:
                used |= add(f"common-{g}-{mt}", "genre", f"{engine.GENRES[g]} {'films' if mt == 'movie' else 'series'} you all like", x,
                            "A genre all of you like", why)
        else:
            used |= add(f"common-{g}", "genre", f"{engine.GENRES[g]} you all like", lst, "A genre all of you like", why)

    # A language other than English that every one of you watches in.
    for l in [l for l in engine.LANG_NAMES if l != "en" and all((m["model"].get("lang_share") or {}).get(l, 0) >= 0.12 for m in ctx)][:2]:
        name = engine.LANG_NAMES[l]
        used |= add(f"lang-{l}", "lang", f"In {name}, for all of you", [r for r in recs if fresh(r) and r["it"].get("lang") == l and r["g"] >= 0.45],
                    "A language all of you watch in", f"Every one of you watches titles in {name}")

    # New: films out in the last three months; series that started then or are back with a new season. New titles
    # have little viewing data behind them yet, so they score lower: the bar is lower, and nobody may be far off.
    good = sorted([r for r in every.values() if fresh(r) and r["g"] >= 0.33 and min(r["fits"].values()) >= 0.3], key=lambda r: -r["g"])
    recent = lambda r: 0 <= (_days_old(r["it"].get("date")) if r["it"].get("date") else -1) <= NEW_DAYS
    try:
        seasons = await _new_seasons([r for r in good if r["key"][0] == "tv" and not recent(r)][:15])
    except Exception as e:
        print(f"[party] new seasons skipped: {e}", flush=True)
        seasons = set()
    for r in good:
        r["new_season"] = r["key"] in seasons
    used |= add("new", "new", "New and right for all of you", [r for r in good if recent(r) or r["new_season"]],
                "Out in the last three months, or back with a new season")

    gems = [r for r in recs if fresh(r) and (r["it"].get("vote") or 0) >= 7.3 and 150 <= (r["it"].get("votes") or 0) <= 3000
            and r["g"] >= 0.5]
    used |= add("gems", "gems", "Hidden gems for the group", gems, "Highly rated, lesser known, and right for all of you")

    if rewatch != "none":
        def rest(r):   # how well it suits the people who have not seen it
            fits = [r["fits"][m["id"]] for m in ctx if r["key"] not in m["hidden"]]
            return sum(fits) / len(fits)
        some = sorted([r for r in recs if fresh(r) and 0 < r["seen_by"] < len(ctx) and rest(r) >= 0.6], key=lambda r: -rest(r))
        used |= add("seen-some", "seen-some", "Seen by some of you, great for the rest", some,
                    why="Some of you have seen these; they suit the rest of you well")
    used |= add("trending", "trending", "Trending this week, for all of you", [r for r in trend if fresh(r) and r["g"] >= 0.45],
                "Popular right now, ordered for your group")
    return {"hero": hero, "rows": rows}


def _opted(ids):
    """Members among ids who let the party see the titles behind their "Because ..." rows (their own setting)."""
    return {r["id"] for r in db.q(f"SELECT id, prefs FROM users WHERE id IN ({','.join('?' * len(ids))})", list(ids))
            if json.loads(r["prefs"] or "{}").get("party_titles") is True}


def render(rows, viewer, open_ids):
    """Rows as one viewer sees them. A seed title is named only to the member it belongs to, or to everyone when that
    member switched on party_titles (open_ids); otherwise the row speaks of the kind of title they go for."""
    out = []
    for row in rows:
        say = row.get("_say")
        if not say:
            out.append(row)
            continue
        row = {k: v for k, v in row.items() if k != "_say"}
        if say["kind"] == "blend":
            (ua, na, ga), (ub, nb, gb) = say["a"], say["b"]
            whose = lambda u, n: "your" if u == viewer else f"{n}'s"
            row["title"] = f"{whose(ua, na)} {NOUN[ga]} meet {whose(ub, nb)} {NOUN[gb]}"
            row["title"] = row["title"][0].upper() + row["title"][1:]
        else:
            seeds = sorted(say["seeds"], key=lambda s: s["uid"] != viewer)
            shown = [s for s in seeds if s["uid"] == viewer or s["uid"] in open_ids]
            hidden = [s for s in seeds if s not in shown]
            said = " and ".join(f"{'you' if s['uid'] == viewer else s['name']} liked {s['title']}" for s in shown)
            if len(hidden) == 2 and hidden[0]["phrase"] == hidden[1]["phrase"]:
                kind = f"the {hidden[0]['phrase']} {hidden[0]['name']} and {hidden[1]['name']} go for"
            else:
                kind = " and ".join(f"the {s['phrase']} {s['name']} goes for" for s in hidden)
            row["title"] = (f"Because {said}, plus {kind}" if said and kind else f"Because {said}" if said else f"Because of {kind}")
        out.append(row)
    return out


# ---------------------------------------------------------------- parties and members
def _members(pid):
    return db.q("SELECT m.user_id, u.name, m.temp, m.joined, m.moods FROM party_members m LEFT JOIN users u ON u.id = m.user_id "
                "WHERE m.party_id=? ORDER BY m.joined, m.rowid", (pid,))


def _moods_of(m):
    try:
        v = json.loads(m["moods"] or "[]")
    except ValueError:
        return []
    return [k for k in v if k in extras.MOOD_DEFS][:MAX_MOODS] if isinstance(v, list) else []


def _rev(p, ms):
    """Changes whenever anything a member's page shows about the party changes: name, host, seats, mood mode, who is
    in it (and whether temporary), anyone's moods, any vote or veto. The same party state always gives the same rev."""
    vs = db.q("SELECT user_id, media_type, tmdb_id, vote FROM party_votes WHERE party_id=? ORDER BY 1, 2, 3", (p["id"],))
    raw = json.dumps([p["name"], p["owner_id"], p["seats"], p["mood_mode"], [[m["user_id"], m["name"], m["temp"], _moods_of(m)] for m in ms],
                      [list(v) for v in vs]])
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def _out(p, me, code=False):
    cast = {r["user_id"]: r["n"] for r in db.q("SELECT user_id, COUNT(*) n FROM party_votes WHERE party_id=? GROUP BY user_id", (p["id"],))}
    p = db.one("SELECT * FROM parties WHERE id=?", (p["id"],)) or p   # as it is now
    ms = _members(p["id"])
    out = {"id": p["id"], "name": p["name"], "owner": p["owner_id"] == me["user_id"], "seats": p["seats"],
           "temp": any(m["temp"] for m in ms if m["user_id"] == me["user_id"]),
           "members": [{"id": m["user_id"], "name": m["name"] or "Someone", "me": m["user_id"] == me["user_id"],
                        "host": m["user_id"] == p["owner_id"], "votes": cast.get(m["user_id"], 0),
                        "temp": bool(m["temp"]), "added": m["joined"]} for m in ms], "created": p["created"],
           "mood": {"mode": p["mood_mode"] or "host",
                    "moods": [{"id": m["user_id"], "name": m["name"] or "Someone", "moods": _moods_of(m)} for m in ms]},
           "rev": _rev(p, ms)}
    if code and p["owner_id"] == me["user_id"]:
        out["code"] = p["code"]
    return out


def _frozen(pid, ids):
    """{member: snapshot} for the people among ids the host added who have not joined themselves yet."""
    return {r["user_id"]: json.loads(r["snapshot"]) for r in db.q(
        f"SELECT user_id, snapshot FROM party_members WHERE party_id=? AND temp=1 AND snapshot IS NOT NULL AND user_id IN "
        f"({','.join('?' * len(ids))})", (pid, *ids))}


def _accept(p, me):
    """The person themself takes their place: their live taste counts from now on."""
    if db.one("SELECT 1 FROM party_members WHERE party_id=? AND user_id=? AND temp=1", (p["id"], me["user_id"])):
        db.run("UPDATE party_members SET temp=0, snapshot=NULL WHERE party_id=? AND user_id=?", (p["id"], me["user_id"]))
        _forget(p["id"])


def _mine(pid, me):
    """The party, if the caller is in it. Anyone else gets the same 404 as for a party that does not exist."""
    p = db.one("SELECT p.* FROM parties p JOIN party_members m ON m.party_id = p.id WHERE p.id=? AND m.user_id=?",
               (str(pid), me["user_id"]))
    if not p:
        raise HTTPException(404, "No such group")
    return p


def _owned(pid, me):
    p = _mine(pid, me)
    if p["owner_id"] != me["user_id"]:
        raise HTTPException(403, "Only the person who runs this group can do that")
    return p


def _name(value):
    name = value.strip() if isinstance(value, str) else ""
    if not 1 <= len(name) <= 40:
        raise HTTPException(400, "Give the group a name of 1 to 40 characters")
    return name


def _room_for_me(me):
    if db.one("SELECT COUNT(*) c FROM party_members WHERE user_id=?", (me["user_id"],))["c"] >= MAX_PARTIES:
        raise HTTPException(400, f"You are in {MAX_PARTIES} groups already. Leave one first.")


def _forget(pid):
    for k in [k for k in _cache if k[0] == pid]:
        _cache.pop(k, None)


def leave(pid, uid):
    """Take a person out of a party. The longest-standing member takes over from an owner; an empty party goes."""
    db.run("DELETE FROM party_members WHERE party_id=? AND user_id=?", (pid, uid))
    db.run("DELETE FROM party_votes WHERE party_id=? AND user_id=?", (pid, uid))
    left = _members(pid)
    if not left:
        db.run("DELETE FROM party_votes WHERE party_id=?", (pid,))
        db.run("DELETE FROM parties WHERE id=?", (pid,))
    elif db.one("SELECT 1 FROM parties WHERE id=? AND owner_id=?", (pid, uid)):
        # Someone who joined themselves before anyone the host merely added.
        db.run("UPDATE parties SET owner_id=? WHERE id=?", (next((m for m in left if not m["temp"]), left[0])["user_id"], pid))
    _forget(pid)


def leave_all(uid):
    for r in db.q("SELECT party_id FROM party_members WHERE user_id=?", (uid,)):
        leave(r["party_id"], uid)


@router.get("/api/party")
async def list_parties(me=Depends(extras.current)):
    ps = db.q("SELECT p.* FROM parties p JOIN party_members m ON m.party_id = p.id WHERE m.user_id=? ORDER BY p.created",
              (me["user_id"],))
    return {"parties": [_out(p, me) for p in ps]}


@router.post("/api/party")
async def create_party(body: dict = Body(...), me=Depends(extras.current)):
    name = _name(body.get("name"))
    _room_for_me(me)
    pid, now = secrets.token_urlsafe(9), time.time()
    db.run("INSERT INTO parties(id, name, owner_id, code, created, seats) VALUES(?,?,?,?,?,?)",
           (pid, name, me["user_id"], secrets.token_urlsafe(16), now, SEATS))
    db.run("INSERT INTO party_members(party_id, user_id, joined) VALUES(?,?,?)", (pid, me["user_id"], now))
    return _out(_mine(pid, me), me, code=True)


def _by_code(code):
    p = db.one("SELECT * FROM parties WHERE code=?", (code,)) if isinstance(code, str) and 16 <= len(code) <= 64 else None
    if not p:
        raise HTTPException(404, "That invite is not valid any more")
    return p


@router.get("/api/party/invite/{code}")
async def invite(code: str, me=Depends(extras.current)):
    """What a person would join, so they can decide before joining."""
    p = _by_code(code)
    ms = _members(p["id"])
    owner = db.one("SELECT name FROM users WHERE id=?", (p["owner_id"],))
    return {"id": p["id"], "name": p["name"], "owner_name": (owner and owner["name"]) or "Someone",
            "members": [m["name"] or "Someone" for m in ms], "member": any(m["user_id"] == me["user_id"] for m in ms),
            "seats": p["seats"], "full": len(ms) >= p["seats"]}


@router.post("/api/party/join")
async def join(body: dict = Body(...), me=Depends(extras.current)):
    p = _by_code(body.get("code"))
    ms = _members(p["id"])
    if not any(m["user_id"] == me["user_id"] for m in ms):
        if len(ms) >= p["seats"]:
            raise HTTPException(400, "All seats are taken. Ask the host to add a seat.")
        _room_for_me(me)
        db.run("INSERT OR IGNORE INTO party_members(party_id, user_id, joined) VALUES(?,?,?)", (p["id"], me["user_id"], time.time()))
        _forget(p["id"])
    else:
        _accept(p, me)   # added by the host: opening the invite is the same as accepting
    return _out(p, me, code=True)


@router.get("/api/party/{pid}")
async def get_party(pid: str, me=Depends(extras.current)):
    return _out(_mine(pid, me), me, code=True)


@router.post("/api/party/{pid}")
async def edit_party(pid: str, body: dict = Body(...), me=Depends(extras.current)):
    p = _owned(pid, me)
    name = _name(body.get("name")) if "name" in body else None
    mood_mode = seats = renew = remove = None
    if "mood_mode" in body:
        if body.get("mood_mode") not in MOOD_MODES:
            raise HTTPException(400, "mood_mode is host or each")
        mood_mode = body["mood_mode"]
    if "seats" in body:
        seats, n = extras.as_int(body.get("seats"), "number of seats", MIN_SEATS, MAX_MEMBERS), len(_members(p["id"]))
        if seats < n:
            raise HTTPException(400, f"There are {n} people in this group, so it needs at least {n} seats")
    renew = "renew_code" in body and extras.as_bool(body.get("renew_code"), "renew_code")
    if body.get("remove") is not None:
        remove = str(body.get("remove"))
        if remove == me["user_id"]:
            raise HTTPException(400, "To leave your own group, use Leave")
        if not db.one("SELECT 1 FROM party_members WHERE party_id=? AND user_id=?", (p["id"], remove)):
            raise HTTPException(404, "That person is not in this group")
    # Everything is checked BEFORE anything is written; add snapshot is also built before opening the transaction.
    add_uid = str(body.get("add")) if body.get("add") is not None else None
    add_snap = None
    if add_uid is not None:
        effective_seats = seats if seats is not None else p["seats"]
        u = _check_add(p["id"], add_uid, effective_seats, removing=remove)
        add_snap = await snapshot(u["id"])
    with _tx():
        if mood_mode is not None:
            db.run("UPDATE parties SET mood_mode=? WHERE id=?", (mood_mode, p["id"]))
        if seats is not None:
            db.run("UPDATE parties SET seats=? WHERE id=?", (seats, p["id"]))
        if name:
            db.run("UPDATE parties SET name=? WHERE id=?", (name, p["id"]))
        if renew:
            db.run("UPDATE parties SET code=? WHERE id=?", (secrets.token_urlsafe(16), p["id"]))
        if remove is not None:
            leave(p["id"], remove)
        if add_uid is not None:
            _commit_add(p["id"], add_uid, add_snap)
    if add_uid is not None:
        _forget(p["id"])
    return _out(_mine(pid, me), me, code=True)


from contextlib import contextmanager


@contextmanager
def _tx():
    if hasattr(db, "transaction"):
        with db.transaction():
            yield
        return
    with db._lock:
        if db._conn.in_transaction:
            yield
            return
        db._conn.execute("BEGIN")
        try:
            yield
            db._conn.execute("COMMIT")
        except BaseException:
            db._conn.execute("ROLLBACK")
            raise


def _check_add(pid, uid, seats_limit, removing=None):
    u = db.one("SELECT id, name FROM users WHERE id=? AND COALESCE(name, '') <> ''", (uid,))
    if not u:
        raise HTTPException(404, "No such person")
    ms = [m for m in _members(pid) if m["user_id"] != removing]
    if any(m["user_id"] == uid for m in ms):
        raise HTTPException(400, f"{u['name']} is in this group already")
    if len(ms) >= seats_limit:
        raise HTTPException(400, "All seats are taken. Ask the host to add a seat.")
    if db.one("SELECT COUNT(*) c FROM party_members WHERE user_id=?", (uid,))["c"] >= MAX_PARTIES:
        raise HTTPException(400, f"{u['name']} is in too many parties already")
    return u


def _commit_add(pid, uid, snap):
    if not db.one("SELECT 1 FROM parties WHERE id=?", (pid,)):
        raise HTTPException(404, "That group no longer exists")
    seats = db.one("SELECT seats FROM parties WHERE id=?", (pid,))["seats"]
    _check_add(pid, uid, seats)
    db.run("INSERT OR IGNORE INTO party_members(party_id, user_id, joined, temp, snapshot) VALUES(?,?,?,1,?)",
           (pid, uid, time.time(), snap))


async def _add(p, uid):
    """The host seats someone without an invite. Their taste is frozen as it is now; only they can bring it up to
    date, by accepting or opening the invite. They see the party in their list and can leave it."""
    _check_add(p["id"], uid, p["seats"])
    snap = await snapshot(uid)
    with _tx():   # the group or the seats may have changed while the snapshot was built
        _commit_add(p["id"], uid, snap)
    _forget(p["id"])


@router.get("/api/party/{pid}/people")
async def party_people(pid: str, me=Depends(extras.current)):
    """People on this server the host could add: id and name only."""
    p = _owned(pid, me)
    return {"people": [{"id": r["id"], "name": r["name"]} for r in db.q(
        "SELECT id, name FROM users WHERE COALESCE(name, '') <> '' AND id NOT IN (SELECT user_id FROM party_members "
        "WHERE party_id=?) ORDER BY name COLLATE NOCASE, id", (p["id"],))]}


@router.post("/api/party/{pid}/accept")
async def accept(pid: str, me=Depends(extras.current)):
    """Someone the host added takes their place themself (for `me` only); a no-op for anyone else in the party."""
    p = _mine(pid, me)
    _accept(p, me)
    return _out(p, me, code=True)


@router.post("/api/party/{pid}/leave")
async def leave_party(pid: str, me=Depends(extras.current)):
    leave(_mine(pid, me)["id"], me["user_id"])
    return {"ok": True}


@router.delete("/api/party/{pid}")
async def delete_party(pid: str, me=Depends(extras.current)):
    p = _owned(pid, me)
    db.run("DELETE FROM party_members WHERE party_id=?", (p["id"],))
    db.run("DELETE FROM party_votes WHERE party_id=?", (p["id"],))
    db.run("DELETE FROM parties WHERE id=?", (p["id"],))
    _forget(p["id"])
    return {"ok": True}


# ---------------------------------------------------------------- picks
def _present(p, wanted):
    ids = [m["user_id"] for m in _members(p["id"])]
    present = [u for u in ids if u in set(wanted)] if wanted else ids
    if len(present) < 2:
        raise HTTPException(400, "Choose at least two people who are watching")
    return present


def _rewatch(rewatch, seen=None):
    """none, less or any. Older clients send seen=hide|allow instead, read as none|any."""
    if rewatch is None or rewatch == "":
        seen = seen or "hide"
        if seen not in ("hide", "allow"):
            raise HTTPException(400, "seen is hide or allow")
        return "none" if seen == "hide" else "any"
    return extras.as_rewatch(rewatch)


def _kind(kind):
    if kind not in ("all", "movie", "tv"):
        raise HTTPException(400, "type is all, movie or tv")
    return kind


def _votes(pid, ids):
    """{title key: {member: want|pass}} for the given members of a party."""
    out = {}
    for r in db.q(f"SELECT user_id, media_type, tmdb_id, vote FROM party_votes WHERE party_id=? AND user_id IN "
                  f"({','.join('?' * len(ids))})", (pid, *ids)):
        out.setdefault((r["media_type"], r["tmdb_id"]), {})[r["user_id"]] = r["vote"]
    return out


def _cast(pid, uid):
    return db.one("SELECT COUNT(*) c FROM party_votes WHERE party_id=? AND user_id=?", (pid, uid))["c"]


def _thin(uid, model=None):
    """Too little taste data to say much: no film-model evidence and few likes. Such a member still counts."""
    liked = db.one("SELECT COUNT(DISTINCT media_type || tmdb_id) c FROM signals WHERE user_id=? AND weight > 0.15", (uid,))["c"]
    return liked < 4 or (liked < 10 and not (model or {}).get("trained"))


@router.get("/api/party/{pid}/recs")
async def party_recs(pid: str, present: str = "", kind: str = Query("all", alias="type"), rewatch: str = "",
                     seen: str = "", me=Depends(extras.current)):
    p = _mine(pid, me)
    kind, rewatch = _kind(kind), _rewatch(rewatch, seen)
    ids = _present(p, [x for x in present.split(",") if x])
    frozen = _frozen(p["id"], ids)
    sig = {r["id"]: r["sigver"] for r in db.q(f"SELECT id, sigver FROM users WHERE id IN ({','.join('?' * len(ids))})", ids)}
    said = db.one("SELECT COUNT(*) n, MAX(ts) t FROM party_votes WHERE party_id=?", (p["id"],))
    # A member the host added counts with their taste as it was then, so their own changes do not rebuild this.
    key = (p["id"], tuple(sorted(ids)), kind, rewatch, tuple("frozen" if u in frozen else sig.get(u) for u in sorted(ids)),
           said["n"], said["t"])
    now = time.time()
    for k in [k for k, v in _cache.items() if now - v["at"] > CACHE_TTL]:
        _cache.pop(k, None)
    hit = _cache.get(key)
    if not hit:
        ctx = await context(ids, frozen)
        hit = {**await group_rows(ctx, kind, rewatch, _votes(p["id"], ids)), "at": now,
               "thin": {m["id"]: m["thin"] if "thin" in m else _thin(m["id"], m["model"]) for m in ctx}}
        _cache[key] = hit
        while len(_cache) > 64:
            _cache.pop(next(iter(_cache)))   # the oldest goes first
    ms = _members(p["id"])
    members = [{"id": m["user_id"], "name": m["name"] or "Someone", "me": m["user_id"] == me["user_id"],
                "thin": hit["thin"].get(m["user_id"], _thin(m["user_id"]))} for m in ms]
    # Who may be named is read now, not cached: switching party_titles off takes effect on the next load.
    open_ids = _opted([u for u in ids if u not in frozen])
    row = db.one("SELECT * FROM parties WHERE id=?", (p["id"],))
    if not row:
        raise HTTPException(404, "That group no longer exists")
    return {"hero": hit["hero"], "rows": render(hit["rows"], me["user_id"], open_ids), "members": members, "present": ids,
            "built_at": hit["at"], "rev": _rev(row, ms)}


@router.post("/api/party/{pid}/moodpick")
async def party_moodpick(pid: str, body: dict = Body(...), me=Depends(extras.current)):
    """Discover by mood for the people present: the same search as /api/moodpick, ranked for the group. Without
    `moods` in the body the party's own choice is used: the host's moods for everyone, or each person's own."""
    p = _mine(pid, me)
    ids = _present(p, extras.as_str_list(body.get("present"), "present", MAX_MEMBERS * 4))
    rewatch = _rewatch(body.get("rewatch"), body.get("seen"))
    per = None
    if body.get("moods") is None:
        per, used = _stored_moods(p, ids)
    votes = _votes(p["id"], ids)
    ctx = await context(ids, _frozen(p["id"], ids))

    async def rank(items):
        return [card(r, ctx, rewatch) for r in score(ctx, items, rewatch, votes)[:120]]
    search = lambda moods, f, types: extras._mood_search(me, moods, f, types, rank=rank)
    if per is None:
        return await extras.moodpick_with(body, search)
    return {**combine_moods(ctx, per, p["mood_mode"] or "host", await mood_results(body, per, search)), "moods_used": used}


def _stored_moods(p, ids):
    """({member: [mood keys]} for the people present, moods_used) from what the party chose; 400 when nothing is."""
    ms = {m["user_id"]: m for m in _members(p["id"])}
    entry = lambda u: {"id": u, "name": ms[u]["name"] or "Someone", "moods": _moods_of(ms[u])}
    if (p["mood_mode"] or "host") == "host":
        host = _moods_of(ms[p["owner_id"]]) if p["owner_id"] in ms else []
        per, used = {u: host for u in ids}, [entry(p["owner_id"])] if host else []
    else:
        per, used = {u: _moods_of(ms[u]) for u in ids}, [entry(u) for u in ids]
    if not any(per.values()):
        raise HTTPException(400, "Nobody has chosen a mood yet")
    return per, used


async def mood_results(body, per, search):
    """The mood search once per different set of moods, all at once: {tuple of moods: [cards that match them all]}."""
    sets = list(dict.fromkeys(tuple(v) for v in per.values() if v))
    res = await asyncio.gather(*[extras.moodpick_with({**body, "moods": list(s)}, search) for s in sets])
    # When too few titles match every mood of a set, the search adds near misses: only the exact matches count.
    return {s: r["items"] if r.get("all") or "exact" not in r else r["items"][:r["exact"]] for s, r in zip(sets, res)}


def combine_moods(ctx, per, mode, found):
    """Titles that fit everyone's mood first, then most people's, then the group score. A member with no mood chosen
    matches everything. In host mode everyone shares one mood, so the level says how many the titles work for."""
    of, names = len(ctx), {m["id"]: m["name"] for m in ctx}
    cards = {}
    for items in found.values():
        for it in items:
            cards.setdefault((it["type"], it["id"]), it)
    sets = {s: {(it["type"], it["id"]) for it in items} for s, items in found.items()}
    items = []
    for k, it in cards.items():
        fit = [u for u in names if not per[u] or k in sets[tuple(per[u])]]
        n, missing = len(fit), [names[u] for u in names if u not in fit]
        it = {**it, "mood_fit": {"n": n, "of": of, "names": [names[u] for u in fit], "missing": missing}}
        if mode == "host":
            it["mood_line"] = "Fits the mood. " + ("Works for everyone" if it["works"]["level"] == "all" else it["works_line"] if not it["works"]["n"] and "works_line" in it else "Not a strong match for anyone" if not it["works"]["n"] else f"Works for {it['works']['n']} of {of}")
        elif n == of:
            it["mood_line"] = "Fits the mood for everyone"
        else:
            nots = and_list([x + "'s" for x in missing], "or")
            it["mood_line"] = f"Fits the mood for {n} of {of} (not {nots})"
        items.append(it)
    if mode == "host":
        items.sort(key=lambda it: -it["score"])
        levels = {it["works"]["level"] for it in items}
        lvl = "all" if "all" in levels else "most" if "most" in levels else "some"
        k = sum(it["works"]["level"] == "all" for it in items)
        summary = (f"{k} title{' fits' if k == 1 else 's fit'} the mood and work{'s' if k == 1 else ''} for everyone" if lvl == "all" else
                   "Nothing fits the mood and works for everyone. These work for most of you." if lvl == "most" else
                   "Nothing fits the mood and works for everyone. These are the closest." if items else
                   "Nothing fits that mood right now. Try another.")
    else:
        items.sort(key=lambda it: (-it["mood_fit"]["n"], -it["score"]))
        k = sum(it["mood_fit"]["n"] == of for it in items)
        lvl = "all" if k else "most" if any(works_level(it["mood_fit"]["n"], of) == "most" for it in items) else "some"
        every = "both" if of == 2 else f"all {NUM.get(of, of)}"
        summary = (f"{k} title{' fits' if k == 1 else 's fit'} everyone's mood" if lvl == "all" else
                   f"Nothing fits {every} moods. These fit most of you." if lvl == "most" else
                   f"Nothing fits {every} moods. Each of these fits at least one of you." if items else
                   "Nothing fits those moods right now. Try others.")
    return {"items": items[:72], "level": lvl, "summary": summary}


@router.post("/api/party/{pid}/mood")
async def party_mood(pid: str, body: dict = Body(...), me=Depends(extras.current)):
    """The caller's own moods (up to three; an empty list clears them). In host mode only the host chooses."""
    p = _mine(pid, me)
    if "moods" not in body:
        raise HTTPException(400, "Bad moods")
    moods = list(dict.fromkeys(extras.as_str_list(body.get("moods"), "moods", 10)))
    if any(m not in extras.MOOD_DEFS for m in moods):
        raise HTTPException(400, "Unknown mood")
    if len(moods) > MAX_MOODS:
        raise HTTPException(400, f"Choose up to {NUM[MAX_MOODS]} moods")
    if (p["mood_mode"] or "host") == "host" and p["owner_id"] != me["user_id"]:
        raise HTTPException(400, "The host is choosing the mood")
    if db.one("SELECT 1 FROM party_members WHERE party_id=? AND user_id=? AND temp=1", (p["id"], me["user_id"])):
        raise HTTPException(400, "Join the party first so your choice counts")
    db.run("UPDATE party_members SET moods=? WHERE party_id=? AND user_id=?",
           (json.dumps(moods) if moods else None, p["id"], me["user_id"]))
    return _out(p, me, code=True)


# ---------------------------------------------------------------- having a say
@router.post("/api/party/{pid}/vote")
async def party_vote(pid: str, body: dict = Body(...), me=Depends(extras.current)):
    """The caller's own want or pass (a veto: the title leaves this party's picks) on one title; null takes it back.
    Optional: picks work without any. Only ever party_votes for `me`: nobody's ratings, history or picks change."""
    p = _mine(pid, me)
    mt, tid = extras.key_of(body)
    vote = body.get("vote")
    if vote is not None and (not isinstance(vote, str) or vote not in VOTES):
        raise HTTPException(400, "vote is want, pass or null")
    if db.one("SELECT 1 FROM party_members WHERE party_id=? AND user_id=? AND temp=1", (p["id"], me["user_id"])):
        raise HTTPException(400, "Join the party first so your votes count")
    args = (p["id"], me["user_id"], mt, tid)
    if vote is None:
        db.run("DELETE FROM party_votes WHERE party_id=? AND user_id=? AND media_type=? AND tmdb_id=?", args)
    else:
        had = db.one("SELECT 1 FROM party_votes WHERE party_id=? AND user_id=? AND media_type=? AND tmdb_id=?", args)
        if not had and _cast(p["id"], me["user_id"]) >= MAX_VOTES:
            raise HTTPException(400, f"You have had your say on {MAX_VOTES} titles in this group. Clear some to add more.")
        db.run("INSERT INTO party_votes(party_id, user_id, media_type, tmdb_id, vote, ts) VALUES(?,?,?,?,?,?) "
               "ON CONFLICT(party_id, user_id, media_type, tmdb_id) DO UPDATE SET vote=excluded.vote, ts=excluded.ts",
               (*args, vote, time.time()))
    _forget(p["id"])
    return {"ok": True, "votes": _cast(p["id"], me["user_id"])}


@router.get("/api/party/{pid}/ballot")
async def party_ballot(pid: str, present: str = "", kind: str = Query("all", alias="type"), rewatch: str = "",
                       seen: str = "", me=Depends(extras.current)):
    """Titles to have a say on: from the group's picks, ones the caller has not voted on yet, the other members'
    picks that suit them best first."""
    p = _mine(pid, me)
    kind, rewatch = _kind(kind), _rewatch(rewatch, seen)
    uid = me["user_id"]
    wanted = [x for x in present.split(",") if x]
    ids = [m["user_id"] for m in _members(p["id"]) if not wanted or m["user_id"] in wanted or m["user_id"] == uid]
    if len(ids) < 2:
        return {"items": [], "votes": _cast(p["id"], uid)}
    votes = _votes(p["id"], ids)
    ctx = await context(ids, _frozen(p["id"], ids))
    mine = {(it["type"], it["id"]) for m in ctx if m["id"] == uid for r in m["rows"] for it in r["items"]}
    others = lambda r: sum(v for u, v in r["fits"].items() if u != uid) / (len(ids) - 1)
    recs = [r for r in score(ctx, pool_of(ctx, kind), rewatch, votes) if uid not in r["votes"]]
    recs.sort(key=lambda r: (r["key"] in mine, -others(r)))
    return {"items": [card(r, ctx, rewatch) for r in recs[:BALLOT]], "votes": _cast(p["id"], uid)}


@router.get("/api/party/{pid}/votes")
async def party_my_votes(pid: str, me=Depends(extras.current)):
    """The caller's own say in this party, newest first; nobody can list another member's."""
    p = _mine(pid, me)
    uid = me["user_id"]
    mine = db.q("SELECT media_type, tmdb_id, vote FROM party_votes WHERE party_id=? AND user_id=? ORDER BY ts DESC, rowid DESC",
                (p["id"], uid))
    dets = await asyncio.gather(*[tmdb.details(r["media_type"], r["tmdb_id"]) for r in mine])
    items = [tmdb.compact(d, r["media_type"]) for r, d in zip(mine, dets) if d.get("id")]
    said = {(r["media_type"], r["tmdb_id"]): r["vote"] for r in mine}
    ids = [m["user_id"] for m in _members(p["id"])]
    if len(ids) < 2:
        return {"items": [{**{f: it.get(f) for f in CARD}, "my_vote": said[(it["type"], it["id"])]} for it in items]}
    ctx = await context(ids, _frozen(p["id"], ids))
    by = {r["key"]: r for r in score(ctx, items, "any", _votes(p["id"], ids), drop_passed=False)}
    out = []
    for it in items:
        k = (it["type"], it["id"])
        base = card(by[k], ctx, "none") if k in by else {f: it.get(f) for f in CARD}
        out.append({**base, "my_vote": said[k]})
    return {"items": out}


@router.get("/api/party/{pid}/vetoes")
async def party_vetoes(pid: str, me=Depends(extras.current)):
    """Titles taken out of this party's picks and who took them out, newest first. Only the person who passed on
    a title can bring it back (their own vote, set to null)."""
    p = _mine(pid, me)
    rows = db.q("SELECT v.media_type, v.tmdb_id, v.user_id, u.name, v.ts FROM party_votes v LEFT JOIN users u ON u.id = v.user_id "
                "WHERE v.party_id=? AND v.vote='pass' ORDER BY v.ts DESC, v.rowid DESC", (p["id"],))
    by = {}
    for r in rows:
        by.setdefault((r["media_type"], r["tmdb_id"]), []).append(r)
    dets = await asyncio.gather(*[tmdb.details(mt, i) for mt, i in by])
    out = []
    for (mt, i), d in zip(by, dets):
        it = tmdb.compact(d, mt) if d.get("id") else {"id": i, "type": mt, "title": "", "year": None, "poster": None}
        out.append({**{f: it.get(f) for f in ("id", "type", "title", "year", "poster")},
                    "by": [r["name"] or "Someone" for r in reversed(by[(mt, i)])], "mine": any(r["user_id"] == me["user_id"] for r in by[(mt, i)])})
    return {"items": out}
