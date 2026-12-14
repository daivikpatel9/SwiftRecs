"""Extra pages: new releases, tracked shows, trailers, discovery (mood + filters), history, stats, admin."""
import asyncio
import itertools
import json
import re
import time
from collections import Counter
from datetime import date, timedelta

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from . import audio, config, db, engine, remux, settings, sync, tmdb

router = APIRouter()
COOKIE = "swiftrecs_session"


def current(request: Request):
    sid = request.cookies.get(COOKIE)
    row = db.one("SELECT s.user_id, s.remux_token, u.name, u.is_admin, u.app_admin, u.onboarded, u.langs, u.groups, u.dub, u.prefs "
                 "FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.sid = ?", (sid,)) if sid else None
    if not row:
        raise HTTPException(401, "Not signed in")
    return row


def admin(me=Depends(current)):
    if not me["app_admin"]:
        raise HTTPException(403, "Admins only")
    return me


# ---------------------------------------------------------------- input checks shared by every route
# Bad input is answered with 400, never stored and never allowed to reach SQLite as an out-of-range number.
MAX_ID = 2 ** 31 - 1


def as_int(value, what="number", lo=1, hi=MAX_ID):
    """A whole number in lo..hi (JSON numbers like 12.0 and digit strings are accepted), else 400."""
    if isinstance(value, bool):
        raise HTTPException(400, f"Bad {what}")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, str) and re.fullmatch(r"-?\d{1,12}", value.strip()):
        value = int(value)
    if not isinstance(value, int) or not lo <= value <= hi:
        raise HTTPException(400, f"Bad {what}")
    return value


def as_str_list(value, what="list", max_n=50):
    """A list of strings (an absent value is an empty list), else 400."""
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > max_n or not all(isinstance(x, str) for x in value):
        raise HTTPException(400, f"Bad {what}")
    return value


def as_bool(value, what="switch"):
    """true/false, "true"/"false", 1/0 or "1"/"0"; anything else is 400 (so "false" can never mean on)."""
    if isinstance(value, bool):
        return value
    if value in (0, 1) and isinstance(value, int):
        return bool(value)
    if isinstance(value, str) and value.strip().lower() in ("true", "false", "1", "0"):
        return value.strip().lower() in ("true", "1")
    raise HTTPException(400, f"Bad {what}: use true or false")


# Titles already seen: none = left out, less = allowed but ranked a little lower, any = allowed as they are.
REWATCH = ("none", "less", "any")
REWATCH_LESS = 0.15   # how much lower: a person's own score x 0.85; in Group watch x (1 - 0.15 x share who have seen it)


def as_rewatch(value, fallback="none"):
    """none, less or any (absent: `fallback`, which callers take from an older client's setting), else 400."""
    if value is None or value == "":
        return fallback
    if not isinstance(value, str) or value not in REWATCH:
        raise HTTPException(400, "rewatch is none, less or any")
    return value


def rewatch_of(body):
    """rewatch from a personal Discover request; older clients send hide_seen instead (read exactly as before)."""
    return as_rewatch(body.get("rewatch"), "none" if bool(body.get("hide_seen", True)) else "any")


def key_of(body):
    """(media_type, tmdb_id) from a request body, checked."""
    if not isinstance(body, dict) or body.get("type") not in ("movie", "tv"):
        raise HTTPException(400, "Bad title")
    return body["type"], as_int(body.get("id"), "title")


def as_date(value, what="date"):
    """A YYYY-MM-DD date from 1900 to tomorrow -> unix time at noon local, else 400."""
    try:
        t = time.strptime(str(value), "%Y-%m-%d")
        if t.tm_year < 1900:
            raise ValueError
        ts = int(time.mktime(t)) + 43200
    except (ValueError, OverflowError, OSError):
        raise HTTPException(400, f"Bad {what}")
    if ts > time.time() + 86400:
        raise HTTPException(400, "That date is in the future")
    return ts


def user_langs(me):
    langs = [l for l, _ in sorted(json.loads(me["langs"] or "{}").items(), key=lambda x: -x[1])]
    return langs or ["en"]


async def ranked(me, items, hide=True, limit=60, by_score=True, rewatch=None):
    """Attach the person's own score to arbitrary TMDB titles, drop what they have seen. A rewatch setting
    (none|less|any) replaces hide and marks the seen titles it keeps with "seen": true."""
    if rewatch:
        hide = rewatch == "none"
    model = await engine.model_for(me["user_id"])
    known = engine.hidden_keys(me["user_id"]) if hide or rewatch else set()
    hidden = known if hide else set()
    seen, out = set(), []
    keep = {}
    for it in items:
        k = (it["type"], it["id"])
        if k not in hidden and it.get("poster"):
            keep.setdefault(k, it)
    langs = list(dict.fromkeys((model.get("dub_langs") or []) + user_langs(me)))
    avail = audio.availability(keep, langs)   # one query for every title on the page
    for it in items:
        k = (it["type"], it["id"])
        if k in seen or k in hidden or not it.get("poster"):
            continue
        seen.add(k)
        row = {**it, "score": round(engine.personal_score(model, it, avail.get(k)), 3)}
        if rewatch and k in known:
            row["seen"] = True
            if rewatch == "less":
                row["score"] = round(row["score"] * (1 - REWATCH_LESS), 3)
        a_note = audio.note(it, avail.get(k), langs)
        if a_note:
            row["audio_note"] = a_note
        out.append(row)
    if by_score:
        out.sort(key=lambda x: -x["score"])
    return out[:limit]


# ---------------------------------------------------------------- dubbed preference
@router.post("/api/profile/dub")
async def set_dub(body: dict = Body(...), me=Depends(current)):
    """The languages this person is happy to watch titles dubbed into. Turning dubs on means choosing at least one."""
    langs = [l for l in dict.fromkeys(as_str_list(body.get("langs"), "languages")) if l in engine.LANG_NAMES]
    dub = {"enabled": bool(langs), "langs": langs}
    db.run("UPDATE users SET dub=? WHERE id=?", (json.dumps(dub), me["user_id"]))
    db.bump(me["user_id"])
    return {"ok": True}


# ---------------------------------------------------------------- new releases
async def _new(me):
    today = date.today()
    since, soon = today - timedelta(days=75), today + timedelta(days=75)
    langs = user_langs(me)[:4]
    dub = bool(audio.dub_langs(me["dub"], me["langs"]))
    lang_sets = [{"with_original_language": l} for l in langs] + ([{}] if dub else [])
    jobs = []
    for ls in lang_sets:
        jobs.append(tmdb.discover("movie", pages=2, sort_by="popularity.desc", **ls,
                                  **{"primary_release_date.gte": since, "primary_release_date.lte": today, "vote_count.gte": 5}))
        jobs.append(tmdb.discover("tv", pages=2, sort_by="popularity.desc", **ls,
                                  **{"first_air_date.gte": since, "first_air_date.lte": today, "vote_count.gte": 3}))
        jobs.append(tmdb.discover("movie", pages=1, sort_by="popularity.desc", **ls,
                                  **{"primary_release_date.gte": today + timedelta(days=1), "primary_release_date.lte": soon}))
    res = await asyncio.gather(*jobs)
    movies = [x for i, r in enumerate(res) if i % 3 == 0 for x in r]
    shows = [x for i, r in enumerate(res) if i % 3 == 1 for x in r]
    coming = [x for i, r in enumerate(res) if i % 3 == 2 for x in r]
    return (await ranked(me, movies, limit=40), await ranked(me, shows, limit=40),
            sorted(await ranked(me, coming, limit=30), key=lambda x: x.get("date") or ""))


@router.get("/api/new")
async def new_releases(me=Depends(current)):
    movies, shows, coming = await _new(me)
    rows = [{"id": "new-movies", "title": "New movies for you", "subtitle": "Released in the last 10 weeks, ordered by your taste", "items": movies},
            {"id": "new-tv", "title": "New series for you", "subtitle": "", "items": shows},
            {"id": "coming", "title": "Coming soon", "subtitle": "Sorted by release date", "items": coming}]
    return {"rows": [r for r in rows if r["items"]]}


# ---------------------------------------------------------------- release tracker
# Every new and upcoming release in the person's languages, small ones included: no vote or rating floor.
# Dates are TMDB's primary release date (the first release anywhere) for films and the first air date for series.
# Region release dates with a release type (theatrical / digital) were checked and left out: small Indian films
# rarely carry a digital date, and "any release in the window" pulls in old films with a new streaming date.
REL_TTL = 8 * 3600
REL_BUDGET = 40          # TMDB requests per call at most (all are cached for REL_TTL)
REL_PAST, REL_AHEAD = 45, 90
TV_SKIP = "10763,10767"  # news and talk shows: daily programmes, not premieres


def _week_label(monday, today):
    this = today - timedelta(days=today.weekday())
    diff = (monday - this).days // 7
    if diff in (-1, 0, 1):
        return ("Last week", "This week", "Next week")[diff + 1]
    sunday = monday + timedelta(days=6)
    end = f"{sunday.day} {sunday:%b}" + (f" {sunday.year}" if sunday.year != today.year else "")
    return f"{monday.day}–{end}" if monday.month == sunday.month else f"{monday.day} {monday:%b} – {end}"


def _tracked_keys(uid):
    return [(r["media_type"], r["tmdb_id"]) for r in db.q(
        "SELECT media_type, tmdb_id FROM signals WHERE user_id=? AND source IN ('want','watchlist') GROUP BY media_type, tmdb_id "
        "ORDER BY MAX(ts) DESC", (uid,))]


async def _release_links(uid):
    """Why a release may matter: a new part of a film series the person liked, or the director / lead of titles they liked.
    Built from what the recommender already fetched (its seed titles' details, collections and people), once per taste change."""
    row = db.one("SELECT sigver FROM users WHERE id=?", (uid,))
    key = f"rellinks:{uid}:{row['sigver'] if row else 0}"
    hit = db.cache_get(key, 12 * 3600)
    if hit is not None:
        return hit
    sig = engine.load_signals(uid)
    pos = sorted([(k, s) for k, s in sig.items() if s["eff"] > 0.15], key=lambda x: -x[1]["eff"])[:40]   # the recommender's own seeds
    dets = await asyncio.gather(*[tmdb.details(k[0], k[1]) for k, _ in pos])
    colls, dir_w, dir_n, act_w, act_n, names = {}, Counter(), Counter(), Counter(), Counter(), {}
    for (k, s), d in zip(pos, dets):
        c = d.get("belongs_to_collection")
        if c and c.get("id"):
            colls.setdefault(c["id"], (c.get("name") or "").replace(" Collection", ""))
        cr = d.get("credits") or {}
        for p in (cr.get("cast") or [])[:3]:
            act_w[p["id"]] += s["eff"]; act_n[p["id"]] += 1; names[p["id"]] = p["name"]
        for p in [p for p in cr.get("crew") or [] if p.get("job") == "Director"] + list(d.get("created_by") or []):
            dir_w[p["id"]] += s["eff"]; dir_n[p["id"]] += 1; names[p["id"]] = p["name"]
    directors = [pid for pid, _ in dir_w.most_common(8) if dir_n[pid] >= 2][:3]
    actors = [pid for pid, _ in act_w.most_common(10) if act_n[pid] >= 2 and pid not in directors][:3]
    # Collections: read whatever is cached already, fetch at most six more.
    cids = list(colls)
    cached = {cid: db.cache_get(f"/collection/{cid}?", 7 * tmdb.DAY) for cid in cids}
    missing = [cid for cid in cids if cached[cid] is None][:6]
    for cid, body in zip(missing, await asyncio.gather(*[tmdb.get(f"/collection/{cid}", {}, ttl=7 * tmdb.DAY) for cid in missing])):
        cached[cid] = body
    people = await asyncio.gather(*[tmdb.get(f"/person/{pid}/combined_credits", {}, ttl=7 * tmdb.DAY) for pid in directors + actors])
    links = {}
    for cid in cids:
        for part in (cached.get(cid) or {}).get("parts") or []:
            links[f"movie:{part.get('id')}"] = f"New in {colls[cid]}"
    for pid, raw in zip(directors + actors, people):
        if pid in directors:
            credits, why = [x for x in raw.get("crew") or [] if x.get("job") in ("Director", "Creator")], f"From {names[pid]}"
        else:
            credits, why = [x for x in raw.get("cast") or [] if (x.get("order") if x.get("order") is not None else 99) <= 2], f"With {names[pid]}"
        for x in credits:
            if x.get("media_type") in ("movie", "tv"):
                links.setdefault(f"{x['media_type']}:{x['id']}", why)
    db.cache_put(key, links)
    return links


async def _release_pool(types, langs, lo, hi, size, newest_first, budget):
    """Fetch releases between two dates. For a language with few releases every page is read (sorted by date), so the
    smallest titles are in; where there are more than the budget allows, the rest is filled by popularity, and the
    language is reported as partial."""
    combos = [(mt, l) for mt in types for l in langs]
    if not combos:
        return [], []

    def base(mt, l):
        dk = "primary_release_date" if mt == "movie" else "first_air_date"
        p = {"with_original_language": l, f"{dk}.gte": lo.isoformat(), f"{dk}.lte": hi.isoformat()}
        if mt == "tv":
            p["without_genres"] = TV_SKIP
        return p, dk

    async def page(mt, l, sort, n):
        p, dk = base(mt, l)
        return await tmdb.get(f"/discover/{mt}", {**p, "sort_by": sort.replace("DATE", dk), "page": n, "include_adult": "false"}, ttl=REL_TTL)

    used, raw, partial = 0, {c: [] for c in combos}, []
    if size == "notable":
        firsts = await asyncio.gather(*[page(mt, l, "popularity.desc", 1) for mt, l in combos])
        used += len(combos)
        seconds_for = [c for c, b in zip(combos, firsts) if (b.get("total_pages") or 0) > 1][:max(0, budget - used)]
        seconds = await asyncio.gather(*[page(mt, l, "popularity.desc", 2) for mt, l in seconds_for])
        for c, b in zip(combos, firsts):
            raw[c] += b.get("results") or []
        for c, b in zip(seconds_for, seconds):
            raw[c] += [x for x in b.get("results") or [] if (x.get("vote_count") or 0) >= 10]
        return raw, partial
    order = "DATE.desc" if newest_first else "DATE.asc"
    firsts = await asyncio.gather(*[page(mt, l, order, 1) for mt, l in combos])
    used += len(combos)
    need = {c: min(int(b.get("total_pages") or 0), 500) - 1 for c, b in zip(combos, firsts)}
    for c, b in zip(combos, firsts):
        raw[c] += b.get("results") or []
    # Share what is left: languages that fit get all their pages, the rest split what remains.
    left, plan = budget - used, {}
    pending = sorted([c for c in combos if need[c] > 0], key=lambda c: need[c])
    while pending:
        share = left // len(pending)
        c = pending.pop(0)
        take = min(need[c], share)
        plan[c] = take
        left -= take
    jobs, keys = [], []
    for c, take in plan.items():
        if take >= need[c]:
            pages = [(order, n) for n in range(2, need[c] + 2)]
        else:   # too many to read them all: the most visited ones in the window, on top of the latest page
            partial.append({"type": c[0], "lang": c[1], "total": int(firsts[combos.index(c)].get("total_results") or 0)})
            pages = [("popularity.desc", n) for n in range(1, take + 1)]
        for sort, n in pages:
            jobs.append(page(c[0], c[1], sort, n))
            keys.append(c)
    for c, b in zip(keys, await asyncio.gather(*jobs)):
        raw[c] += b.get("results") or []
    return raw, partial


REL_SERIES = 40          # series checked for new seasons, most relevant first
REL_SERIES_FETCH = 12    # of those, how many may be fetched from TMDB per call (the rest wait for the next one)


async def _new_seasons(uid, lo, hi, langs, tracked_set, only_tracked=False):
    """-> (release cards for seasons 2+ of the person's series that start between lo and hi, TMDB requests used).
    The series' details are cached for a day and shared with the "Your stuff" page."""
    sig = engine.load_signals(uid)
    mine = sorted([(k, s) for k, s in sig.items() if k[0] == "tv" and (k in tracked_set or s["w"] > 0.15)],
                  key=lambda x: (x[0] not in tracked_set, -x[1]["eff"]))
    keys = [k for k, _ in mine if not only_tracked or k in tracked_set][:REL_SERIES]
    cached = {k: db.cache_get(f"/tv/{k[1]}?", tmdb.DAY) for k in keys}
    fetch = [k for k in keys if cached[k] is None][:REL_SERIES_FETCH]
    for k, d in zip(fetch, await asyncio.gather(*[tmdb.get(f"/tv/{k[1]}", {}, ttl=tmdb.DAY) for k in fetch])):
        cached[k] = d
    out, lo_s, hi_s = [], lo.isoformat(), hi.isoformat()
    for k in keys:
        d = cached.get(k) or {}
        if not d.get("id") or (d.get("original_language") not in langs and k not in tracked_set):
            continue
        starts = {s["season_number"]: s.get("air_date") for s in d.get("seasons") or []
                  if (s.get("season_number") or 0) > 1 and s.get("air_date")}
        for e in (d.get("next_episode_to_air"), d.get("last_episode_to_air")):
            if e and e.get("episode_number") == 1 and (e.get("season_number") or 0) > 1 and e.get("air_date"):
                starts.setdefault(e["season_number"], e["air_date"])
        for n, day in sorted(starts.items()):
            if lo_s <= day <= hi_s:
                out.append({**tmdb.compact(d, "tv"), "date": day, "new_season": n, "why": f"Season {n}"})
    return out, len(fetch)


@router.get("/api/releases")
async def releases(window: str = "released", type: str = "movie", size: str = "all", langs: str = "", sort: str = "date",
                   tracked: int = 0, me=Depends(current)):
    """New and upcoming releases, grouped by week. window: released | upcoming. type: movie | tv | both.
    size: all (no popularity or vote floor; needs a poster and a date) | notable. langs: comma list, default the
    person's own languages. sort: date | score (best for me, within each week). tracked=1: only titles on the watchlist."""
    t0 = time.time()
    uid = me["user_id"]
    today = date.today()
    upcoming = window == "upcoming"
    lo, hi = (today + timedelta(days=1), today + timedelta(days=REL_AHEAD)) if upcoming else (today - timedelta(days=REL_PAST), today)
    types = {"movie": ["movie"], "tv": ["tv"]}.get(type, ["movie", "tv"])
    lang_list = [l for l in dict.fromkeys(x.strip() for x in langs.split(",")) if l in engine.LANG_NAMES][:5] or user_langs(me)[:5]
    size = "notable" if size == "notable" else "all"

    # Tracked titles: always shown when their date falls in the window, whatever the other filters say.
    tkeys = [k for k in _tracked_keys(uid) if k[0] in types][:60]
    tdets = await asyncio.gather(*[tmdb.details(mt, tid) for mt, tid in tkeys])   # month-long cache, shared with the watchlist
    # Dates of recent or unreleased titles move, so those few are read again with a short cache.
    fresh = [k for k, d in zip(tkeys, tdets) if d.get("id") and (d.get("release_date") or d.get("first_air_date") or "9999") >= (lo - timedelta(days=60)).isoformat()][:8]
    fdets = dict(zip(fresh, await asyncio.gather(*[tmdb.get(f"/{mt}/{tid}", {}, ttl=12 * 3600) for mt, tid in fresh])))
    tracked_items = []
    for k, d in zip(tkeys, tdets):
        d = fdets.get(k) or d
        if d.get("id") and not d.get("adult"):
            tracked_items.append(tmdb.compact(d, k[0]))
    tracked_set = set(tkeys)

    # New seasons of series the person watches, liked or tracks (a series' own date is its first episode ever).
    seasons, used = [], 0
    if "tv" in types:
        seasons, used = await _new_seasons(uid, lo, hi, lang_list, tracked_set, only_tracked=bool(tracked))
    if tracked:
        pool, partial = [], []
    else:
        raw, partial = await _release_pool(types, lang_list, lo, hi, size, not upcoming, max(8, REL_BUDGET - len(fresh) - used))
        pool = [tmdb.compact(x, c[0]) for c, lst in raw.items() for x in lst if x.get("id") and not x.get("adult")]
    pool = seasons + pool + tracked_items

    def in_window(it):
        d = it.get("date") or ""
        if tracked and upcoming:
            return not d or d >= lo.isoformat()      # every tracked title still to come, dates not yet known included
        return bool(d) and lo.isoformat() <= d <= hi.isoformat()
    items = [it for it in pool if it.get("poster") and in_window(it)]
    items = await ranked(me, items, hide=False, limit=len(items) + 1, by_score=False)
    links = await _release_links(uid)
    seen = engine.hidden_keys(uid)
    today_s = today.isoformat()
    groups = {}
    for it in items:
        k = (it["type"], it["id"])
        it.update({"released": bool(it["date"]) and it["date"] <= today_s, "tracked": k in tracked_set,
                   "seen": k in seen and not it.get("new_season"),
                   "why": it.get("why") or links.get(f"{it['type']}:{it['id']}", "")})
        if it["date"]:
            d = date.fromisoformat(it["date"])
            monday = d - timedelta(days=d.weekday())
            gk, label = monday.isoformat(), _week_label(monday, today)
        else:
            gk, label = "tba", "Date not announced"
        groups.setdefault(gk, {"key": gk, "label": label, "items": []})["items"].append(it)
    for g in groups.values():
        if sort == "score":
            g["items"].sort(key=lambda x: -x["score"])
        elif upcoming:   # soonest first; on the same day the better known title first
            g["items"].sort(key=lambda x: (x["date"], -x["pop"]))
        else:            # newest first
            g["items"].sort(key=lambda x: (x["date"], x["pop"]), reverse=True)
    out = sorted(groups.values(), key=lambda g: g["key"], reverse=not upcoming)
    out.sort(key=lambda g: g["key"] == "tba")   # undated last
    return {"window": "upcoming" if upcoming else "released", "from": lo.isoformat(), "to": hi.isoformat(), "type": type,
            "size": size, "sort": "score" if sort == "score" else "date", "langs": lang_list, "count": len(items),
            "tracked_count": sum(1 for it in items if it["tracked"]), "partial": partial, "groups": out,
            "ms": int((time.time() - t0) * 1000)}


# ---------------------------------------------------------------- things you follow
@router.get("/api/tracking")
async def tracking(me=Depends(current)):
    """Your stuff: what is new, next and worth revisiting in the series and film franchises this person watches."""
    import random
    uid = me["user_id"]
    sig = engine.load_signals(uid)
    now = time.time()
    today = date.today().isoformat()
    recent_cut = (date.today() - timedelta(days=45)).isoformat()
    hidden = engine.hidden_keys(uid)

    # ---- series: new and upcoming episodes
    shows = [k for k, s in sig.items() if k[0] == "tv" and s["w"] > 0.15][:80]
    dets = await asyncio.gather(*[tmdb.get(f"/tv/{k[1]}", {}, ttl=tmdb.DAY) for k in shows])
    new_eps, upcoming = [], []

    def ep_label(e):
        return f"S{e.get('season_number')} E{e.get('episode_number')}" + (f" - {e['name']}" if e.get("name") else "")
    for d in dets:
        if not d.get("id"):
            continue
        base = tmdb.compact(d, "tv")
        nxt, last = d.get("next_episode_to_air"), d.get("last_episode_to_air")
        if nxt and nxt.get("air_date"):
            upcoming.append({**base, "note": ep_label(nxt), "date": nxt["air_date"]})
        if last and recent_cut <= (last.get("air_date") or "") <= today:
            new_eps.append({**base, "note": ep_label(last), "date": last["air_date"]})

    # ---- film franchises: every collection the person has watched (and not disliked) something from
    films = sorted([(k, s) for k, s in sig.items() if k[0] == "movie" and s["w"] > 0 and k in hidden],
                   key=lambda x: -x[1]["ts"])[:160]
    fdets = await asyncio.gather(*[tmdb.details("movie", k[1]) for k, _ in films])
    franchises = {}
    for (k, s), d in zip(films, fdets):
        c = d.get("belongs_to_collection")
        if c:
            franchises.setdefault(c["id"], {"name": c["name"], "seen": []})["seen"].append((k, s))
    ids = list(franchises)[:40]
    colls = await asyncio.gather(*[tmdb.get(f"/collection/{cid}", {}, ttl=7 * tmdb.DAY) for cid in ids])
    latest, rest, revisit = [], [], []
    rng = random.Random(f"{uid}:{today}")   # the "revisit" picks change daily, not on every refresh
    for cid, c in zip(ids, colls):
        fr = franchises[cid]
        name = fr["name"].replace(" Collection", "")
        parts = sorted([tmdb.compact(x, "movie") for x in c.get("parts") or [] if x.get("poster_path")], key=lambda x: x["date"] or "9999")
        unseen = [x for x in parts if ("movie", x["id"]) not in hidden]
        for x in unseen:
            if not x["date"] or x["date"] > today:
                if x["date"]:
                    upcoming.append({**x, "note": name})
        released = [x for x in unseen if x["date"] and x["date"] <= today]
        fr["total"] = len([x for x in parts if x["date"] and x["date"] <= today])
        fr["left"] = len(released)
        if released:
            latest.append({**released[-1], "note": name})
            rest += [{**x, "note": name} for x in released[:-1]]
        # Seen long ago (or rated without a play on record) and liked: a candidate to revisit.
        old = [(k, s) for k, s in fr["seen"] if s["w"] >= 0.5 and not ("watch" in s["sources"] and now - s["ts"] < 200 * 86400)]
        if old:
            k, s = max(old, key=lambda x: x[1]["w"] + rng.random() * 0.3)
            part = next((x for x in parts if x["id"] == k[1]), None)
            if part:
                since = "" if not ("watch" in s["sources"]) else f" - last watched {time.strftime('%b %Y', time.localtime(s['ts']))}"
                revisit.append((s["w"] + rng.random() * 0.5, {**part, "note": name + since}))
    latest.sort(key=lambda x: x["date"], reverse=True)
    rest.sort(key=lambda x: x["date"], reverse=True)
    revisit = [x for _, x in sorted(revisit, key=lambda t: -t[0])][:10]
    upcoming.sort(key=lambda x: x["date"])
    new_eps.sort(key=lambda x: x["date"], reverse=True)

    # ---- watchlist (from Remux)
    wl = [(r["media_type"], r["tmdb_id"]) for r in db.q(
        "SELECT media_type, tmdb_id FROM signals WHERE user_id=? AND source IN ('watchlist','want') GROUP BY media_type, tmdb_id "
        "ORDER BY MAX(ts) DESC LIMIT 40", (uid,))]
    wdets = await asyncio.gather(*[tmdb.details(mt, tid) for mt, tid in wl])
    watchlist = [tmdb.compact(d, mt) for (mt, tid), d in zip(wl, wdets) if d.get("id") and (mt, tid) not in hidden]

    rows = [
        {"id": "new-eps", "title": "New episodes", "subtitle": "From series you watch, aired in the last 6 weeks", "items": new_eps, "quick": False},
        {"id": "latest", "title": "Latest from franchises you watch", "subtitle": "The newest film in each that you have not seen", "items": latest, "quick": True},
        {"id": "rest", "title": "Catch up on the rest", "subtitle": "Earlier films you have missed from the same franchises", "items": rest[:40], "quick": True},
        {"id": "revisit", "title": "Been a while", "subtitle": "Films from your franchises you might want to rewatch", "items": revisit, "quick": False},
        {"id": "upcoming", "title": "Coming up", "subtitle": "Next episodes and sequels on the way", "items": upcoming, "quick": False},
        {"id": "watchlist", "title": "On your watchlist", "subtitle": "From your Remux watchlist", "items": watchlist, "quick": True},
    ]
    mine = [{"kind": "collection", "id": cid, "name": franchises[cid]["name"].replace(" Collection", ""),
             "seen": franchises[cid].get("total", 0) - franchises[cid].get("left", 0), "total": franchises[cid].get("total", 0)}
            for cid in ids if franchises[cid].get("total", 0) > 1]
    uni = {}
    for d in fdets:
        for link in franchise_links(d):
            if link["kind"] == "universe":
                uni[link["id"]] = link
    return {"rows": [r for r in rows if r["items"]], "franchises": len(ids), "series": len(shows),
            "franchise_list": list(uni.values()) + mine}


# ---------------------------------------------------------------- trailers
def pick_trailers(videos):
    """A title's trailers, the best first: the others stand in when that one has gone from YouTube."""
    vids = [v for v in (videos.get("results") or []) if v.get("site") == "YouTube" and v.get("key")]
    out = []
    for kind in ("Trailer", "Teaser"):
        out += [v["key"] for v in sorted([v for v in vids if v.get("type") == kind], key=lambda v: (not v.get("official"), v.get("published_at") or ""))]
    return list(dict.fromkeys(out))


def pick_trailer(videos):
    from . import trailers
    keys = pick_trailers(videos)
    if keys:
        # When every trailer has gone, a scene from the film is still better behind the page than nothing.
        clips = [v["key"] for v in (videos.get("results") or []) if v.get("site") == "YouTube" and v.get("key") and v.get("type") == "Clip"]
        trailers.stand_ins(keys[0], [*keys[1:], *clips])
    return keys[0] if keys else None


@router.get("/api/trailers")
async def trailers(me=Depends(current)):
    movies, shows, coming = await _new(me)
    recs = await engine.build(me["user_id"])
    picks = [it for row in recs["rows"][:2] for it in row["items"][:6]]
    pool, seen = [], set()
    for it in movies[:10] + coming[:8] + shows[:6] + picks:
        if (it["type"], it["id"]) not in seen:
            seen.add((it["type"], it["id"]))
            pool.append(it)
    vids = await asyncio.gather(*[tmdb.get(f"/{it['type']}/{it['id']}/videos", {}, ttl=3 * tmdb.DAY) for it in pool])
    out = [{**it, "youtube": key} for it, v in zip(pool, vids) if (key := pick_trailer(v))]
    return {"items": out}


def pick_logo(images):
    """The title drawn as its logo (a see-through picture), for the title page. English first, then the best rated."""
    logos = [g for g in (images or {}).get("logos") or [] if str(g.get("file_path") or "").endswith(".png")]
    logos.sort(key=lambda g: (g.get("iso_639_1") != "en", -(g.get("vote_average") or 0)))
    return logos[0]["file_path"] if logos else None


@router.get("/api/title/{media_type}/{tmdb_id}/trailer")
async def title_trailer(media_type: str, tmdb_id: int, me=Depends(current)):
    """Only the trailer's YouTube key and the title's logo: asked for when a poster is hovered and by the banner on
    Home, so it has to be light."""
    if media_type not in ("movie", "tv") or not 0 < tmdb_id <= MAX_ID:
        raise HTTPException(404)
    vids, imgs = await asyncio.gather(
        tmdb.get(f"/{media_type}/{tmdb_id}/videos", {}, ttl=3 * tmdb.DAY),
        tmdb.get(f"/{media_type}/{tmdb_id}/images", {"include_image_language": "en,null"}, ttl=30 * tmdb.DAY))
    from . import trailers
    key = pick_trailer(vids)
    trailers.prepare(key)        # by the time the page asks for the video, it has usually been found
    return {"youtube": key, "logo": pick_logo(imgs)}


def title_reviews(media_type, tmdb_id, d, body):
    """A few viewer reviews for a title page, shortened, each with a link to the whole text, plus where to read more.
    The reviews are TMDB's (Rotten Tomatoes offers no way to read its reviews, so that site is only linked to)."""
    from urllib.parse import quote
    out = []
    for r in (body or {}).get("results") or []:
        text = " ".join(str(r.get("content") or "").split())
        url = str(r.get("url") or "")
        if len(text) < 40 or not url.startswith("https://"):
            continue
        cut = len(text) > 420
        rating = (r.get("author_details") or {}).get("rating")
        out.append({"author": str(r.get("author") or "A viewer")[:60], "text": text[:420].rsplit(" ", 1)[0] + "…" if cut else text,
                    "cut": cut, "rating": rating if isinstance(rating, (int, float)) else None,
                    "date": str(r.get("created_at") or "")[:10], "url": url})
    out.sort(key=lambda r: (r["rating"] is None, -len(r["text"])))      # ones that give a mark first, fuller ones first
    title = d.get("title") or d.get("name") or ""
    return {"reviews": out[:4],
            "reviews_more": {"tmdb": f"https://www.themoviedb.org/{media_type}/{tmdb_id}/reviews" if out else "",
                             "rt": f"https://www.rottentomatoes.com/search?search={quote(title)}" if title else ""}}


@router.get("/api/title/{media_type}/{tmdb_id}/extra")
async def title_extra(media_type: str, tmdb_id: int, me=Depends(current)):
    if media_type not in ("movie", "tv") or not 0 < tmdb_id <= MAX_ID:
        raise HTTPException(404)
    d = await tmdb.details(media_type, tmdb_id)
    if not d.get("id"):
        raise HTTPException(404)
    vids, similar, imgs, revs = await asyncio.gather(tmdb.get(f"/{media_type}/{tmdb_id}/videos", {}, ttl=3 * tmdb.DAY),
                                               tmdb.recommendations(media_type, tmdb_id),
                                               tmdb.get(f"/{media_type}/{tmdb_id}/images", {"include_image_language": "en,null"}, ttl=30 * tmdb.DAY),
                                               tmdb.get(f"/{media_type}/{tmdb_id}/reviews", {}, ttl=3 * tmdb.DAY))
    if media_type == "movie":
        # A film the trained model knows: its closest films first (details cached for a month), then TMDB's list.
        near = engine.model_neighbours(tmdb_id, 10)
        if near:
            ndets = await asyncio.gather(*[tmdb.details("movie", fid) for fid in near])
            first = [tmdb.compact(x, "movie") for x in ndets if x.get("id")]
            have = {x["id"] for x in first}
            similar = first + [x for x in similar if not (x["type"] == "movie" and x["id"] in have)]
    cast = cast_and_crew(d)
    mine = [{"source": r["source"], "weight": r["weight"], "detail": r["detail"], "ts": r["ts"]} for r in db.q(
        "SELECT source, weight, detail, ts FROM signals WHERE user_id=? AND media_type=? AND tmdb_id=? ORDER BY ts DESC",
        (me["user_id"], media_type, tmdb_id))]
    plays = [{"id": r["id"], "ts": r["ts"], "source": r["source"], "season": r["season"], "episode": r["episode"]} for r in db.q(
        "SELECT id, ts, source, season, episode FROM plays WHERE user_id=? AND media_type=? AND tmdb_id=? ORDER BY ts DESC LIMIT 300",
        (me["user_id"], media_type, tmdb_id))]
    # Audio languages: what is confirmed now. If Remux already knows this title and what we have is missing or old,
    # its stored stream labels are read in the background for next time (read-only; never delays this page).
    audio.refresh_if_stale(media_type, tmdb_id, me["remux_token"])
    orig = d.get("original_language") or ""
    known = audio.confirmed_for(media_type, tmdb_id, d)
    mine_langs = list(dict.fromkeys(audio.dub_langs(me["dub"], me["langs"]) + user_langs(me)))
    audio_note = next((f"{engine.LANG_NAMES.get(a['lang'], a['lang'].upper())} audio available" for l in mine_langs
                       for a in known if a["lang"] == l and l != orig), "")
    from . import trailers
    trailers.prepare(pick_trailer(vids))
    return {"trailer": pick_trailer(vids), "logo": pick_logo(imgs), "cast": cast, "activity": mine, "plays": plays, **title_reviews(media_type, tmdb_id, d, revs),
            "audio": [{**a, "name": audio.lang_name(a["lang"]), "original": a["lang"] == orig} for a in known],
            "audio_note": audio_note,
            "similar": await ranked(me, similar, hide=False, limit=14, by_score=False),
            "collection": (d.get("belongs_to_collection") or {}).get("name"), "franchises": franchise_links(d), "scores": await title_scores(media_type, tmdb_id, d),
            "season_list": [{"n": s["season_number"], "episodes": s.get("episode_count") or 0} for s in d.get("seasons") or []
                            if s.get("season_number") and s.get("episode_count")] if media_type == "tv" else [],
            "progress": saved_progress(me["user_id"], tmdb_id) if media_type == "tv" else None,
            "makers": [{"id": p["id"], "name": p["name"]} for p in (d.get("credits") or {}).get("crew") or [] if p.get("job") == "Director"][:3]
            or [{"id": p["id"], "name": p["name"]} for p in d.get("created_by") or []][:3],
            "status": d.get("status"), "networks": [n["name"] for n in d.get("networks") or []][:2]}


# ---------------------------------------------------------------- discovery
def disc_params(mt, f):
    p = {}
    genres = [int(g) for g in f.get("genres") or [] if int(g) in engine.GENRES]
    if genres:
        ids = [str(engine.TV_UNFOLD.get(g, g) if mt == "tv" else g) for g in genres]
        p["with_genres"] = ("," if f.get("match") == "all" else "|").join(dict.fromkeys(ids))
    dk = "primary_release_date" if mt == "movie" else "first_air_date"
    if f.get("year_from"):
        p[f"{dk}.gte"] = f"{int(f['year_from'])}-01-01"
    if f.get("year_to"):
        p[f"{dk}.lte"] = f"{int(f['year_to'])}-12-31"
    if f.get("min_rating"):
        p["vote_average.gte"] = float(f["min_rating"])
    p["vote_count.gte"] = int(f.get("min_votes") or 40)
    if f.get("max_votes"):
        p["vote_count.lte"] = int(f["max_votes"])
    if f.get("runtime_max"):
        p["with_runtime.lte"] = int(f["runtime_max"])
    if f.get("runtime_min"):
        p["with_runtime.gte"] = int(f["runtime_min"])
    if f.get("keywords"):
        p["with_keywords"] = "|".join(str(k) for k in f["keywords"])
    return p


async def run_filter(me, f):
    rewatch = rewatch_of(f)
    types = [f["type"]] if f.get("type") in ("movie", "tv") else ["movie", "tv"]
    langs = [l for l in f.get("langs") or [] if l in engine.LANG_NAMES] or [None]
    sort = f.get("sort") or "for_you"
    sorts = {"popular": ["popularity.desc"], "rating": ["vote_average.desc"], "newest": ["DATE.desc"],
             "for_you": ["vote_count.desc", "popularity.desc"]}[sort if sort in ("popular", "rating", "newest") else "for_you"]
    jobs = []
    for mt in types:
        for l in langs[:5]:
            for s in sorts:
                s = s.replace("DATE", "primary_release_date" if mt == "movie" else "first_air_date")
                extra = {"with_original_language": l} if l else {}
                if sort == "newest":
                    extra[("primary_release_date" if mt == "movie" else "first_air_date") + ".lte"] = date.today()
                jobs.append(tmdb.discover(mt, pages=2, sort_by=s, **extra, **disc_params(mt, f)))
    lists = await asyncio.gather(*jobs)
    items = fit_runtime([x for l in lists for x in l], f)
    return await ranked(me, items, limit=72, by_score=(sort not in ("popular", "rating", "newest")), rewatch=rewatch)


def fit_runtime(items, f):
    """TMDB's runtime filter is loose (a 95-minute cap can return a 103-minute film). Where a film's details are
    already cached, its real runtime is checked against the asked limits; others are kept as TMDB returned them."""
    lo, hi = f.get("runtime_min"), f.get("runtime_max")
    if not lo and not hi:
        return items
    out = []
    for it in items:
        d = db.cache_get(f"/movie/{it['id']}?append_to_response=keywords,credits,external_ids", 30 * tmdb.DAY)             if it.get("type") == "movie" else None
        rt = (d or {}).get("runtime") or 0
        if rt and ((hi and rt > int(hi)) or (lo and rt < int(lo))):
            continue
        out.append(it)
    return out


@router.post("/api/filter")
async def filter_titles(body: dict = Body(...), me=Depends(current)):
    try:
        return {"items": await run_filter(me, body)}
    except (ValueError, TypeError):
        raise HTTPException(400, "Bad filter")


# ---------------------------------------------------------------- history + stats
CREW_FIRST = ("Director", "Creator")
CREW_REST = ("Screenplay", "Writer", "Story", "Novel", "Director of Photography", "Original Music Composer", "Editor", "Producer")


def cast_and_crew(d, actors=14):
    """The people on a title page, in one strip: who directed (or created) it, then the cast, then the other people
    who shaped it (writing, camera, music, editing, producing). A person with several jobs appears once, all named."""
    cr = d.get("credits") or {}
    jobs, people = {}, {}
    for p in [{**c, "job": "Creator"} for c in d.get("created_by") or []] + list(cr.get("crew") or []):
        if p.get("id") and p.get("job") in CREW_FIRST + CREW_REST:
            people.setdefault(p["id"], p)
            if p["job"] not in jobs.setdefault(p["id"], []):
                jobs[p["id"]].append(p["job"])
    def one(pid, role):
        p = people[pid]
        return {"id": pid, "name": p.get("name") or "", "role": role, "photo": p.get("profile_path"), "crew": True}
    order = lambda js: min((CREW_FIRST + CREW_REST).index(j) for j in js)
    for js in jobs.values():
        js.sort(key=(CREW_FIRST + CREW_REST).index)
    lead = [pid for pid in sorted(jobs, key=lambda i: order(jobs[i])) if set(jobs[pid]) & set(CREW_FIRST)]
    cast = [{"id": p["id"], "name": p["name"], "role": p.get("character") or "", "photo": p.get("profile_path")}
            for p in (cr.get("cast") or [])[:actors] if p.get("id")]
    acting = {p["id"] for p in cast}
    # Someone who directs and acts in it (or writes and directs) is shown once, at the front, with every job.
    out = [one(pid, ", ".join(jobs[pid])) for pid in lead[:3]]
    lead_ids = {p["id"] for p in out}
    out += [p for p in cast if p["id"] not in lead_ids]
    rest, per_job = [], {}
    for pid in sorted((i for i in jobs if i not in lead_ids and i not in acting), key=lambda i: order(jobs[i])):
        j = jobs[pid][0]
        if per_job.get(j, 0) < 2 and len(rest) < 8:
            per_job[j] = per_job.get(j, 0) + 1
            rest.append(one(pid, ", ".join(jobs[pid])))
    return [p for p in out + rest if p["name"]]


SOURCE_LABEL = {"watch": "Watched in Remux", "favorite": "Favourite in Remux", "favorite_unseen": "Favourite in Remux",
                "watchlist": "Remux watchlist", "want": "Your watchlist", "netflix": "Watched on Netflix",
                "progress": "In progress", "abandon": "Stopped early", "rating": "Rated in Remux", "rewatch": "Rewatched",
                "onboard": "You told us", "thumb": "Your feedback", "seen": "Marked as seen",
                "manual_progress": "Episode you are up to"}


@router.get("/api/history")
async def history(me=Depends(current)):
    rows = db.q("SELECT media_type, tmdb_id, source, weight, detail, ts FROM signals WHERE user_id=? ORDER BY ts DESC LIMIT 1500",
                (me["user_id"],))
    dets = await asyncio.gather(*[tmdb.details(r["media_type"], r["tmdb_id"]) for r in rows])
    items = [{**tmdb.compact(d, r["media_type"]), "source": r["source"], "label": SOURCE_LABEL.get(r["source"], r["source"]),
              "weight": r["weight"], "detail": r["detail"], "ts": r["ts"]} for r, d in zip(rows, dets) if d.get("id")]
    u = db.one("SELECT synced_at FROM users WHERE id=?", (me["user_id"],))
    counts = Counter(i["source"] for i in items)
    return {"items": items, "synced_at": u["synced_at"] if u else 0,
            "counts": [{"source": s, "label": SOURCE_LABEL.get(s, s), "n": n} for s, n in counts.most_common()],
            "unmatched": len(rows) - len(items)}


@router.get("/api/stats")
async def stats(me=Depends(current)):
    """Everything the Stats page draws. Time-based charts are computed in the browser from `plays`, so they use
    the viewer's own time zone and can be re-cut by date range without another request."""
    uid = me["user_id"]
    rows = db.q("SELECT media_type, tmdb_id, source, weight, detail, ts FROM signals WHERE user_id=? AND source IN "
                "('watch','rewatch','seen','favorite','onboard','thumb','progress','manual_progress','netflix')", (uid,))
    keys = {}
    for r in rows:
        keys.setdefault((r["media_type"], r["tmdb_id"]), []).append(r)
    play_rows = db.q("SELECT media_type, tmdb_id, season, episode, ts FROM plays WHERE user_id=? ORDER BY ts DESC LIMIT 20000", (uid,))
    for r in play_rows:
        keys.setdefault((r["media_type"], r["tmdb_id"]), [])
    order = list(keys)
    dets = dict(zip(order, await asyncio.gather(*[tmdb.details(k[0], k[1]) for k in order])))

    genres, langs, decades = Counter(), Counter(), Counter()
    actors, directors, people = Counter(), Counter(), {}
    ratings = Counter()
    for k, rs in keys.items():
        d = dets[k]
        if not d.get("id"):
            continue
        explicit = [r for r in rs if r["source"] in ("onboard", "thumb")]
        if explicit:
            w = max(explicit, key=lambda r: r["ts"])["weight"]
            ratings["love" if w >= 0.8 else "like" if w >= 0.5 else "no" if w < 0 else "ok"] += 1
        if not any(r["source"] != "thumb" or r["weight"] > 0 for r in rs) and rs:
            continue   # only a "not for me": it says nothing about what they watch
        c = tmdb.compact(d, k[0])
        for g in engine.fold(c["genres"]):
            genres[engine.GENRES[g]] += 1
        if c["lang"]:
            langs[engine.LANG_NAMES.get(c["lang"], c["lang"].upper())] += 1
        if c["year"]:
            decades[f"{c['year'] // 10 * 10}s"] += 1
        for person in ((d.get("credits") or {}).get("cast") or [])[:5]:
            actors[person["id"]] += 1
            people[person["id"]] = person
        for person in (d.get("credits") or {}).get("crew") or []:
            if person.get("job") == "Director":
                directors[person["id"]] += 1
                people[person["id"]] = person

    def runtime(k, episode):
        d = dets.get(k) or {}
        if k[0] == "movie":
            return d.get("runtime") or 0
        per = (d.get("episode_run_time") or [0])[0] or 40
        return per if episode else per * (d.get("number_of_episodes") or 1)
    plays = [[r["ts"], "m" if r["media_type"] == "movie" else ("s" if r["season"] == 0 and r["episode"] == 0 else "e"),
              f"{r['media_type']}:{r['tmdb_id']}", runtime((r["media_type"], r["tmdb_id"]), not (r["season"] == 0 and r["episode"] == 0))]
             for r in play_rows if r["ts"] > 100000]
    undated = len([1 for r in play_rows if r["ts"] <= 100000])

    recent, seen_recent = [], set()
    for r in play_rows:
        k = (r["media_type"], r["tmdb_id"])
        if r["ts"] > 100000 and k not in seen_recent and dets[k].get("id"):
            seen_recent.add(k)
            recent.append({**tmdb.compact(dets[k], k[0]), "ts": r["ts"]})
        if len(recent) >= 16:
            break
    again = Counter((r["media_type"], r["tmdb_id"]) for r in play_rows if r["season"] == 0 and r["episode"] == 0)
    rewatched = [{**tmdb.compact(dets[k], k[0]), "count": n} for k, n in again.most_common(10) if n >= 2 and dets[k].get("id")]

    top = lambda c, n: [{"name": a, "n": b} for a, b in c.most_common(n)]
    who = lambda c, n: [{"id": pid, "name": people[pid]["name"], "photo": people[pid].get("profile_path"), "n": k}
                        for pid, k in c.most_common(n) if k > 1]
    return {"plays": plays, "undated": undated, "titles": len([k for k in keys if dets[k].get("id")]),
            "ratings": {k: ratings.get(k, 0) for k in ("love", "like", "ok", "no")},
            "genres": top(genres, 10), "languages": top(langs, 8), "decades": sorted(top(decades, 14), key=lambda x: x["name"]),
            "actors": who(actors, 12), "directors": who(directors, 8), "recent": recent, "rewatched": rewatched}


# ---------------------------------------------------------------- admin
@router.get("/api/admin/overview")
async def admin_overview(request: Request, me=Depends(admin)):
    users = []
    for u in db.q("SELECT id, name, is_admin, app_admin, onboarded, synced_at, langs FROM users ORDER BY app_admin DESC, name COLLATE NOCASE"):
        by = {r["source"]: r["n"] for r in db.q("SELECT source, COUNT(*) n FROM signals WHERE user_id=? GROUP BY source", (u["id"],))}
        users.append({"id": u["id"], "name": u["name"], "is_admin": bool(u["app_admin"]), "remux_admin": bool(u["is_admin"]),
                      "onboarded": bool(u["onboarded"]), "synced_at": u["synced_at"], "languages": list(json.loads(u["langs"] or "{}")),
                      "watched": by.get("watch", 0), "favorites": by.get("favorite", 0),
                      "rated": by.get("onboard", 0) + by.get("thumb", 0),
                      "viewings": db.one("SELECT COUNT(*) c FROM plays WHERE user_id=?", (u["id"],))["c"],
                      "signed_in": bool(db.one("SELECT 1 FROM sessions WHERE user_id=?", (u["id"],))), "me": u["id"] == me["user_id"]})
    events = db.one("SELECT COUNT(*) c, MAX(ts) last FROM events")
    base = str(request.base_url).rstrip("/")
    return {"users": users, "sync_minutes": config.SYNC_MINUTES, "remux_url": settings.get("remux_url"),
            "version": config.VERSION, "latest": await latest_release(), "buttons": settings.buttons(),
            "has_omdb_key": bool(settings.get("omdb_api_key")), "has_mdblist_key": bool(settings.get("mdblist_api_key")),
            "all_devices_until": all_devices_until(),
            "film_model": {"on": settings.flag("film_model", True), "info": engine.model_info()},
            "viewings": db.one("SELECT COUNT(*) c FROM plays")["c"],
            "last_sync": db.one("SELECT MAX(synced_at) m FROM users")["m"] or 0,
            "webhook": {"url": f"{base}/webhook/remux?secret={config.WEBHOOK_SECRET}", "events": events["c"], "last": events["last"]},
            "cache_entries": db.one("SELECT COUNT(*) c FROM tmdb_cache")["c"]}


@router.post("/api/admin/set-admin")
async def admin_set(body: dict = Body(...), me=Depends(admin)):
    """Give or remove SwiftRecs admin rights. There must always be at least one admin."""
    uid, make = str(body.get("user_id") or ""), as_bool(body.get("admin"), "admin")
    if not db.one("SELECT 1 FROM users WHERE id=?", (uid,)):
        raise HTTPException(404, "No such person")
    if not make and db.one("SELECT COUNT(*) c FROM users WHERE app_admin=1 AND id<>?", (uid,))["c"] == 0:
        raise HTTPException(400, "There has to be at least one admin")
    db.run("UPDATE users SET app_admin=? WHERE id=?", (int(make), uid))
    return {"ok": True}


@router.post("/api/admin/sync")
async def admin_sync(me=Depends(admin)):
    try:
        await sync.sync_all()
    except remux.RemuxError as e:
        raise HTTPException(502, str(e))
    return {"ok": True}


@router.post("/api/admin/rebuild")
async def admin_rebuild(me=Depends(admin)):
    db.run("DELETE FROM rec_cache")
    return {"ok": True}


@router.post("/api/admin/film-model")
async def admin_film_model(body: dict = Body(...), me=Depends(admin)):
    """Switch the bundled trained film model on or off for everyone. Picks are rebuilt either way."""
    settings.put({"film_model": "1" if as_bool(body.get("on")) else "0"})
    db.run("DELETE FROM rec_cache")
    return {"ok": True, "on": settings.flag("film_model", True)}


@router.post("/api/admin/reset-user")
async def admin_reset(body: dict = Body(...), me=Depends(admin)):
    """Forget everything SwiftRecs holds about a person's taste: languages, taste groups, dub choice, every signal
    (ratings, feedback, watchlist, seen marks, episode progress, Netflix import, history read from Remux) and every
    logged viewing (hand-logged, Netflix and Remux plays) with the playback events behind them, and their places in
    Group watch parties. Kept: the account,
    admin rights, sign-ins, import settings and added lists. Remux history is read again on the next sync, but
    Remux keeps only the latest play date, so earlier dates of repeat viewings do not come back."""
    uid = str(body.get("user_id") or "")
    if not db.one("SELECT 1 FROM users WHERE id=?", (uid,)):
        raise HTTPException(404, "No such person")
    with db.transaction():
        db.run("DELETE FROM signals WHERE user_id=?", (uid,))
        db.run("DELETE FROM plays WHERE user_id=?", (uid,))
        db.run("DELETE FROM events WHERE user_id=?", (uid,))
        db.run("DELETE FROM aspects WHERE user_id=?", (uid,))
        db.run("UPDATE users SET onboarded=0, langs='{}', groups='[]', dub='{}', synced_at=0 WHERE id=?", (uid,))
        db.run("DELETE FROM rec_cache WHERE user_id=?", (uid,))
        from . import party   # imported here: party imports this module
        party.leave_all(uid)
        db.run("DELETE FROM party_votes WHERE user_id=?", (uid,))
        db.bump(uid)
    return {"ok": True}


# ---------------------------------------------------------------- catalogs (Remux libraries + personal MDBList lists)
PAGE = 48


async def _cards(pairs):
    """(media_type, tmdb_id) pairs -> display cards, keeping the catalog's own order."""
    dets = await asyncio.gather(*[tmdb.details(mt, tid) for mt, tid in pairs])
    return [tmdb.compact(d, mt) for (mt, tid), d in zip(pairs, dets) if d.get("id") and d.get("poster_path")]


@router.get("/api/catalogs")
async def catalogs(me=Depends(current)):
    """The libraries this person sees in Remux (their own permissions apply), plus lists they added."""
    try:
        _, body = await remux.call("GET", "/UserViews", me["remux_token"], {"userId": me["user_id"]})
    except remux.RemuxError as e:
        raise HTTPException(502, str(e))
    views = [{"id": v["Id"], "name": v.get("Name") or "Library", "kind": v.get("CollectionType") or ""}
             for v in (body or {}).get("Items") or [] if (v.get("CollectionType") or "") not in ("music", "livetv", "playlists")]
    # Some libraries hold only things that are not films or series SwiftRecs can show (box sets, for example).
    # Each library's first page is checked (remembered for six hours); those with nothing to show are flagged
    # "empty" and listed last, so the first library is always one with titles.
    probes = await asyncio.gather(*[_view_has_titles(me, v["id"]) for v in views])
    for v, ok in zip(views, probes):
        v["empty"] = not ok
    views.sort(key=lambda v: v["empty"])
    lists = [{"id": r["id"], "name": r["name"], "url": r["url"]} for r in db.q(
        "SELECT id, name, url FROM user_lists WHERE user_id=? ORDER BY name COLLATE NOCASE", (me["user_id"],))]
    return {"remux": views, "lists": lists}


async def _view_has_titles(me, view_id):
    key = f"remuxview:{me['user_id']}:{view_id}"
    hit = db.cache_get(key, 6 * 3600)
    if hit is not None:
        return bool(hit.get("ok"))
    try:
        res = await _remux_page(me, view_id, 0, limit=24)
    except HTTPException:
        return True   # cannot tell now: do not hide it
    db.cache_put(key, {"ok": bool(res["items"])})
    return bool(res["items"])


async def _remux_page(me, view_id, page, limit=PAGE):
    try:
        _, body = await remux.call("GET", "/Items", me["remux_token"], {
            "ParentId": view_id, "Recursive": "true", "IncludeItemTypes": "Movie,Series", "Fields": "ProviderIds",
            "StartIndex": max(0, page) * limit, "Limit": limit, "EnableTotalRecordCount": "true"})
    except remux.RemuxError as e:
        raise HTTPException(502, str(e))
    raw = (body or {}).get("Items") or []
    pairs = []
    for it in raw:
        if it.get("Type") not in ("Movie", "Series"):
            continue
        mt, tid = await sync._tmdb_key(it, "movie" if it.get("Type") == "Movie" else "tv")
        if tid:
            pairs.append((mt, tid))
    cards = await _cards(pairs)
    reported = (body or {}).get("TotalRecordCount") or len(raw)
    # Only titles that can be shown are counted: whatever on this page could not be matched or has no poster is
    # taken off Remux's total (exact for a one-page library, an estimate for larger ones).
    total = max(max(0, page) * limit + len(cards), reported - (len(raw) - len(cards))) if cards else \
        (max(0, page) * limit if len(raw) < limit else max(0, reported - len(raw)))
    return {"items": cards, "total": total, "more": (max(0, page) + 1) * limit < reported}


@router.get("/api/catalogs/remux/{view_id}")
async def catalog_remux(view_id: str, page: int = 0, me=Depends(current)):
    if not re.fullmatch(r"[0-9a-fA-F-]{32,36}", view_id) or not 0 <= page <= 10000:
        raise HTTPException(404)
    return await _remux_page(me, view_id, page)


def _mdblist_url(url):
    m = re.fullmatch(r"https?://(?:www\.)?mdblist\.com/lists/([\w.-]+)/([\w.-]+)/?(?:json/?)?", url.strip())
    return f"https://mdblist.com/lists/{m.group(1)}/{m.group(2)}" if m else None


async def _mdblist(url):
    hit = db.cache_get("mdblist:" + url, 6 * 3600)
    if hit is not None:
        return hit
    import httpx
    async with httpx.AsyncClient(timeout=20, follow_redirects=True) as c:
        try:
            r = await c.get(url + "/json")
        except httpx.HTTPError:
            raise HTTPException(502, "Could not reach MDBList")
    if r.status_code != 200:
        raise HTTPException(400, "MDBList did not return that list. Check that it is public.")
    try:
        data = r.json()
    except ValueError:
        raise HTTPException(400, "That address did not return a list")
    rows = data if isinstance(data, list) else (data.get("movies") or []) + (data.get("shows") or [])
    pairs = [["tv" if x.get("mediatype") == "show" else "movie", x["id"]] for x in rows
             if isinstance(x, dict) and isinstance(x.get("id"), int)]
    db.cache_put("mdblist:" + url, pairs)
    return pairs


@router.post("/api/catalogs/lists")
async def add_list(body: dict = Body(...), me=Depends(current)):
    url = _mdblist_url(str(body.get("url") or ""))
    if not url:
        raise HTTPException(400, "Paste a list address like https://mdblist.com/lists/username/list-name")
    pairs = await _mdblist(url)
    if not pairs:
        raise HTTPException(400, "That list is empty or private")
    name = str(body.get("name") or "").strip()[:60] or url.rsplit("/", 1)[1].replace("-", " ").capitalize()
    db.run("INSERT INTO user_lists(user_id, name, url, created) VALUES(?,?,?,?)", (me["user_id"], name, url, time.time()))
    return {"ok": True, "count": len(pairs)}


@router.post("/api/catalogs/lists/remove")
async def remove_list(body: dict = Body(...), me=Depends(current)):
    db.run("DELETE FROM user_lists WHERE id=? AND user_id=?", (as_int(body.get("id"), "list"), me["user_id"]))
    return {"ok": True}


@router.get("/api/catalogs/list/{list_id}")
async def catalog_list(list_id: int, page: int = 0, me=Depends(current)):
    row = db.one("SELECT url FROM user_lists WHERE id=? AND user_id=?", (list_id, me["user_id"]))
    if not row:
        raise HTTPException(404)
    pairs = await _mdblist(row["url"])
    start = max(0, page) * PAGE
    return {"items": await _cards([tuple(x) for x in pairs[start:start + PAGE]]), "total": len(pairs),
            "more": start + PAGE < len(pairs)}


# ---------------------------------------------------------------- continue watching
def _resumable(tok, uid, limit):
    """Films and episodes this person started and has not finished, most recently played first. One read."""
    return remux.call("GET", "/Items", tok, {"userId": uid, "Filters": "IsResumable", "Recursive": "true",
                                             "IncludeItemTypes": "Movie,Episode", "Fields": "ProviderIds",
                                             "SortBy": "DatePlayed", "SortOrder": "Descending", "Limit": limit})


@router.get("/api/continue")
async def continue_watching(me=Depends(current)):
    """Unfinished films and episodes, plus the next episode of series in progress. Read live from Remux."""
    tok, uid = me["remux_token"], me["user_id"]
    try:
        (_, res), (_, nxt) = await asyncio.gather(
            _resumable(tok, uid, 24),
            remux.call("GET", "/Shows/NextUp", tok, {"userId": uid, "Limit": 24, "Fields": "ProviderIds"}))
    except remux.RemuxError:
        return {"items": []}
    entries, seen_series = [], set()   # (remux item carrying provider ids | series id, media_type, note, progress)

    def ep(it):
        s, e = it.get("ParentIndexNumber"), it.get("IndexNumber")
        return f"S{s} E{e}" if s is not None and e is not None else (it.get("Name") or "Episode")
    for it in (res or {}).get("Items") or []:
        run = it.get("RunTimeTicks") or 0
        pct = min(1.0, ((it.get("UserData") or {}).get("PlaybackPositionTicks") or 0) / run) if run else 0
        if it.get("Type") == "Movie":
            entries.append((it, "movie", f"{round(pct * 100)}% watched", pct))
        elif it.get("SeriesId") and it["SeriesId"] not in seen_series:
            seen_series.add(it["SeriesId"])
            entries.append((it["SeriesId"], "tv", f"{ep(it)} - {round(pct * 100)}% watched", pct))
    for it in (nxt or {}).get("Items") or []:
        if it.get("SeriesId") and it["SeriesId"] not in seen_series:
            seen_series.add(it["SeriesId"])
            entries.append((it["SeriesId"], "tv", f"Next: {ep(it)}", 0))
    series = {}
    ids = list(seen_series)
    for i in range(0, len(ids), 50):
        try:
            _, body = await remux.call("GET", "/Items", tok, {"userId": uid, "Ids": ",".join(ids[i:i + 50]), "Fields": "ProviderIds"})
        except remux.RemuxError:
            body = None
        for s in (body or {}).get("Items") or []:
            series[s["Id"]] = s
    out = []
    for src, mt, note, pct in entries:
        item = series.get(src) if isinstance(src, str) else src
        if not item:
            continue
        kind, tid = await sync._tmdb_key(item, mt)
        if not tid:
            continue
        d = await tmdb.details(kind, tid)
        if d.get("id"):
            out.append({**tmdb.compact(d, kind), "note": note, "progress": round(pct, 3)})
    # Series the person said they are part-way through, if Remux is not already tracking them.
    have = {(i["type"], i["id"]) for i in out}
    for r in db.q("SELECT tmdb_id FROM signals WHERE user_id=? AND source='manual_progress' ORDER BY ts DESC LIMIT 20", (uid,)):
        if ("tv", r["tmdb_id"]) in have:
            continue
        nxt = await next_for(uid, r["tmdb_id"])
        d = await tmdb.details("tv", r["tmdb_id"])
        if nxt and d.get("id"):
            out.append({**tmdb.compact(d, "tv"), "note": f"Next: S{nxt[0]} E{nxt[1]}", "progress": 0})
    return {"items": out[:24]}


_progress_cache = {}   # user id -> (time read, {"movie:603": {...}})


@router.get("/api/progress")
async def watch_progress(me=Depends(current)):
    """How far this person is into each film and series they started in Remux (for a series: the episode in
    progress), keyed "movie:603" / "tv:1396". One read of their resume list, kept for a minute. Read-only; when Remux
    cannot be read the map is simply empty."""
    tok, uid = me["remux_token"], me["user_id"]
    hit = _progress_cache.get(uid)
    if hit and time.time() - hit[0] < 60:
        return {"items": hit[1]}
    out = {}
    try:
        _, res = await _resumable(tok, uid, 100)
        items = [it for it in (res or {}).get("Items") or [] if isinstance(it, dict)]

        def known(remux_id):
            row = db.one("SELECT media_type, tmdb_id FROM idmap WHERE ext=?", (f"remux:{remux_id}",)) if remux_id else None
            return (row["media_type"], row["tmdb_id"]) if row else (None, None)
        # Series SwiftRecs has not met yet are read in one go, for their TMDB ids.
        series = {}
        unknown = list(dict.fromkeys(it["SeriesId"] for it in items if it.get("Type") == "Episode" and it.get("SeriesId")
                                     and not known(it["SeriesId"])[1]))
        for i in range(0, len(unknown), 50):
            _, body = await remux.call("GET", "/Items", tok, {"userId": uid, "Ids": ",".join(unknown[i:i + 50]), "Fields": "ProviderIds"})
            for s in (body or {}).get("Items") or []:
                series[s.get("Id")] = s
        for it in items:          # most recent first: for a series, the episode played last wins
            data = it.get("UserData") or {}
            at = (data.get("PlaybackPositionTicks") or 0) / 1e7
            length = (it.get("RunTimeTicks") or 0) / 1e7
            if at <= 0:
                continue
            if it.get("Type") == "Movie":
                mt, tid = known(it.get("Id"))
                if not tid:
                    mt, tid = await sync._tmdb_key(it, "movie")
            elif it.get("Type") == "Episode" and it.get("SeriesId"):
                mt, tid = known(it["SeriesId"])
                if not tid and it["SeriesId"] in series:
                    mt, tid = await sync._tmdb_key(series[it["SeriesId"]], "tv")
            else:
                continue
            if not tid or f"{mt}:{tid}" in out:
                continue
            pct = data.get("PlayedPercentage")
            pct = pct if isinstance(pct, (int, float)) else (at / length * 100 if length else 0)
            entry = {"percent": round(min(100.0, pct), 1), "position": round(at), "duration": round(length)}
            if mt == "tv":
                entry.update(season=it.get("ParentIndexNumber"), episode=it.get("IndexNumber"))
            out[f"{mt}:{tid}"] = entry
    except Exception:          # an unreachable or odd Remux must never break the pages that ask for this
        return {"items": {}}
    _progress_cache[uid] = (time.time(), out)
    if len(_progress_cache) > 500:
        _progress_cache.clear()
    return {"items": out}


# ---------------------------------------------------------------- franchises and universes, in watch order
# Shared universes are not single TMDB collections, so they are defined by TMDB keyword or by several collections.
UNIVERSES = {
    "mcu": {"name": "Marvel Cinematic Universe", "kw": [180547], "phases": [
        ("Phase One", "2013-01-01"), ("Phase Two", "2016-01-01"), ("Phase Three", "2020-01-01"),
        ("Phase Four", "2023-01-01"), ("Phase Five", "2025-07-01"), ("Phase Six", "9999")]},
    "dceu": {"name": "DC Extended Universe", "kw": [229266]},
    "dcu": {"name": "DC Universe", "kw": [312528]},
    # TMDB has no single Star Wars grouping beyond the nine saga films, so the rest are named and looked up by title.
    "star-wars": {"name": "Star Wars", "collections": [10],
                  "extra_movies": ["Rogue One: A Star Wars Story", "Solo: A Star Wars Story", "Star Wars: The Clone Wars"],
                  "extra_tv": ["The Mandalorian", "Andor", "Obi-Wan Kenobi", "Ahsoka", "The Book of Boba Fett", "Star Wars: The Clone Wars",
                               "Star Wars Rebels", "Star Wars: The Bad Batch", "The Acolyte", "Star Wars: Skeleton Crew",
                               "Star Wars: Tales of the Jedi"]},
    "wizarding-world": {"name": "Wizarding World", "collections": [1241, 435259]},
    "middle-earth": {"name": "Middle-earth", "collections": [119, 121938]},
    # TMDB's X-Men keyword is on almost nothing; its collections are complete: the main series with the prequels
    # (748), Wolverine (453993) and Deadpool (448150).
    "x-men": {"name": "X-Men", "collections": [748, 453993, 448150], "extra_movies": ["The New Mutants|2020"],
              "extra_tv": ["X-Men '97|2024", "Legion|2017", "The Gifted|2017"]},
    "monsterverse": {"name": "MonsterVerse", "kw": [380322]},
    "cop-universe": {"name": "Cop Universe", "kw": [287118]},
    "lcu": {"name": "Lokesh Cinematic Universe", "kw": [352123]},
    # A named extra may carry its year ("War|2019") when the title alone is ambiguous.
    "yrf-spy": {"name": "YRF Spy Universe", "collections": [485645],
                "extra_movies": ["War|2019", "Pathaan|2023", "War 2|2025", "Alpha|2025"]},
    "mhcu": {"name": "Maddock Horror Comedy Universe", "kw": [359782], "extra_movies": ["Munjya|2024"]},
    "spider-man": {"name": "Spider-Man", "collections": [556, 125574, 531241, 573436, 558216],
                   "extra_movies": ["Morbius|2022", "Madame Web|2024", "Kraven the Hunter|2024"]},
    "batman": {"name": "Batman", "collections": [120794, 263, 948485],
               "extra_movies": ["Joker|2019", "Joker: Folie à Deux|2024"], "extra_tv": ["The Penguin|2024", "Gotham|2014"]},
    "conjuring": {"name": "The Conjuring Universe", "collections": [313086, 402074, 968052],
                  "extra_movies": ["The Curse of La Llorona|2019"]},
    "alien-predator": {"name": "Alien and Predator", "collections": [8091, 399, 115762],
                       "extra_movies": ["Prometheus|2012", "Alien: Covenant|2017", "Alien: Romulus|2024", "Prey|2022",
                                        "Predator: Badlands|2025", "Predator: Killer of Killers|2025"],
                       "extra_tv": ["Alien: Earth|2025"]},
    "star-trek": {"name": "Star Trek", "collections": [151, 115570, 115575], "tv_default": True,
                  "extra_tv": ["Star Trek|1966", "Star Trek: The Next Generation", "Star Trek: Deep Space Nine", "Star Trek: Voyager",
                               "Star Trek: Enterprise", "Star Trek: Discovery", "Star Trek: Picard", "Star Trek: Strange New Worlds",
                               "Star Trek: Lower Decks", "Star Trek: Prodigy"]},
    "planet-of-the-apes": {"name": "Planet of the Apes", "collections": [1709, 173710], "extra_movies": ["Planet of the Apes|2001"]},
    "john-wick": {"name": "John Wick", "collections": [404609], "extra_movies": ["Ballerina|2025"],
                  "extra_tv": ["The Continental: From the World of John Wick"]},
    "rocky": {"name": "Rocky and Creed", "collections": [1575, 553717]},
    "karate-kid": {"name": "Karate Kid and Cobra Kai", "collections": [8580], "extra_movies": ["Karate Kid: Legends|2025"],
                   "extra_tv": ["Cobra Kai"], "tv_default": True},
    "hunger-games": {"name": "The Hunger Games", "collections": [131635, 1701563]},
    "fast": {"name": "Fast & Furious", "collections": [9485], "extra_movies": ["Fast & Furious Presents: Hobbs & Shaw"]},
    "transformers": {"name": "Transformers", "collections": [8650], "extra_movies": ["Bumblebee|2018", "Transformers One|2024"]},
    "bond": {"name": "James Bond", "collections": [645]},
    "jurassic": {"name": "Jurassic Park", "collections": [328]},
    "mission-impossible": {"name": "Mission: Impossible", "collections": [87359]},
    "despicable-me": {"name": "Despicable Me and Minions", "collections": [86066, 544669]},
    "shrek": {"name": "Shrek", "collections": [2150, 94602]},
    "westeros": {"name": "Game of Thrones", "tv_default": True,
                 "extra_tv": ["Game of Thrones", "House of the Dragon", "A Knight of the Seven Kingdoms"]},
    "breaking-bad": {"name": "Breaking Bad", "tv_default": True, "extra_movies": ["El Camino: A Breaking Bad Movie"],
                     "extra_tv": ["Breaking Bad", "Better Call Saul"]},
    "the-boys": {"name": "The Boys", "tv_default": True, "extra_tv": ["The Boys|2019", "Gen V", "The Boys Presents: Diabolical"]},
    "walking-dead": {"name": "The Walking Dead", "tv_default": True,
                     "extra_tv": ["The Walking Dead|2010", "Fear the Walking Dead", "The Walking Dead: World Beyond",
                                  "Tales of the Walking Dead", "The Walking Dead: Dead City", "The Walking Dead: Daryl Dixon",
                                  "The Walking Dead: The Ones Who Live"]},
    "arrowverse": {"name": "Arrowverse", "tv_default": True,
                   "extra_tv": ["Arrow|2012", "The Flash|2014", "Supergirl|2015", "DC's Legends of Tomorrow", "Batwoman|2019",
                                "Black Lightning|2018", "Superman & Lois"]},
}


def _plain(title):
    return title.split("|")[0].strip().lower()


# title -> universes, for members that are listed by name rather than found by keyword or collection
NAMED = {}
for _key, _u in UNIVERSES.items():
    for _mt in ("movie", "tv"):
        for _t in _u.get("extra_" + ("movies" if _mt == "movie" else "tv"), []):
            NAMED.setdefault((_mt, _plain(_t)), []).append((_key, _t.split("|")[1] if "|" in _t else ""))
SEEN_SOURCES = {"watch", "seen", "rewatch", "favorite", "onboard", "rating", "progress", "manual_progress", "netflix"}


def franchise_links(d):
    """Franchise pages a title belongs to: its own film series and any shared universe."""
    out = []
    kw = d.get("keywords") or {}
    kw_ids = {k["id"] for k in (kw.get("keywords") or kw.get("results") or [])}
    coll = d.get("belongs_to_collection") or {}
    mt = "tv" if d.get("name") and not d.get("title") else "movie"
    year = (d.get("release_date") or d.get("first_air_date") or "")[:4]
    named = {k for k, y in NAMED.get((mt, (d.get("title") or d.get("name") or "").lower()), []) if not y or y == year}
    whole = False   # the universe is exactly this one film series: one link is enough
    for key, u in UNIVERSES.items():
        if kw_ids & set(u.get("kw", [])) or coll.get("id") in u.get("collections", []) or key in named:
            out.append({"kind": "universe", "id": key, "name": u["name"]})
            whole = whole or (u.get("collections") == [coll.get("id")] and not u.get("extra_movies") and not u.get("extra_tv"))
    if coll.get("id") and not whole:
        out.append({"kind": "collection", "id": coll["id"], "name": coll["name"].replace(" Collection", "")})
    return out


@router.get("/api/universes")
async def universes(me=Depends(current)):
    return {"items": [{"id": k, "name": u["name"]} for k, u in UNIVERSES.items()]}


@router.get("/api/franchise/{kind}/{fid}")
async def franchise(kind: str, fid: str, tv: int = -1, me=Depends(current)):
    """Every title in a franchise in release order, with what this person has watched."""
    today = date.today().isoformat()
    phases = None
    if kind == "collection" and fid.isdigit():
        c = await tmdb.get(f"/collection/{fid}", {}, ttl=7 * tmdb.DAY)
        if not c.get("id"):
            raise HTTPException(404, "Franchise not found")
        name, has_tv, tv_only = c["name"].replace(" Collection", ""), False, False
        items = [tmdb.compact(x, "movie") for x in c.get("parts") or []]
    elif kind == "universe" and fid in UNIVERSES:
        u = UNIVERSES[fid]
        # A universe that is (nearly) all series (Game of Thrones; Breaking Bad has one film) always shows its series:
        # without them the page would be empty or a single film.
        tv_only = not (u.get("kw") or u.get("collections")) and len(u.get("extra_movies", [])) < 2
        if tv < 0:   # not chosen yet: universes that are mostly series start with series shown
            tv = 1 if u.get("tv_default") else 0
        if tv_only:
            tv = 1
        name, phases, has_tv = u["name"], u.get("phases"), bool(u.get("kw") or u.get("extra_tv"))
        jobs = []
        if u.get("kw"):
            kws = "|".join(map(str, u["kw"]))
            jobs.append(tmdb.discover("movie", pages=6, with_keywords=kws, sort_by="primary_release_date.asc", without_genres="99",
                                      **{"vote_count.gte": 60, "with_runtime.gte": 60}))   # feature films only, no shorts
            jobs.append(tmdb.discover("movie", pages=1, with_keywords=kws, sort_by="primary_release_date.asc", without_genres="99",
                                      **{"primary_release_date.gte": today}))   # announced films have no votes yet
            if tv:
                jobs.append(tmdb.discover("tv", pages=3, with_keywords=kws, sort_by="first_air_date.asc",
                                          without_genres="99|10764|10767|10763", **{"vote_count.gte": 60}))
        lists = await asyncio.gather(*jobs)
        colls = await asyncio.gather(*[tmdb.get(f"/collection/{cid}", {}, ttl=7 * tmdb.DAY) for cid in u.get("collections", [])])
        items = [x for l in lists for x in l] + [tmdb.compact(x, "movie") for c in colls for x in c.get("parts") or []]

        async def by_title(mt, title):
            title, _, year = title.partition("|")
            res = (await tmdb.get(f"/search/{mt}", {"query": title}, ttl=30 * tmdb.DAY)).get("results") or []
            exact = [x for x in res if (x.get("title") or x.get("name") or "").lower() == title.lower()
                     and (not year or (x.get("release_date") or x.get("first_air_date") or "").startswith(year))]
            return tmdb.compact(max(exact, key=lambda x: x.get("vote_count") or 0), mt) if exact else None
        named = [("movie", t) for t in u.get("extra_movies", [])] + ([("tv", t) for t in u.get("extra_tv", [])] if tv else [])
        items += [x for x in await asyncio.gather(*[by_title(mt, t) for mt, t in named]) if x]
    else:
        raise HTTPException(404, "Franchise not found")

    seen_keys, uniq = set(), []
    for it in sorted([i for i in items if i["poster"] and i["date"]], key=lambda i: i["date"]):
        if (it["type"], it["id"]) not in seen_keys:
            seen_keys.add((it["type"], it["id"]))
            uniq.append(it)
    sig = engine.load_signals(me["user_id"])
    nxt = None
    for n, it in enumerate(uniq, 1):
        st = sig.get((it["type"], it["id"]))
        it["n"] = n
        it["seen"] = bool(st and st["sources"] & SEEN_SOURCES)
        it["mine"] = None if not st else ("love" if st["w"] >= 0.8 else "like" if st["w"] >= 0.5 else "no" if st["w"] < 0 else None)
        it["released"] = it["date"] <= today
        if nxt is None and it["released"] and not it["seen"]:
            nxt = it["n"]
    released = [i for i in uniq if i["released"]]

    def by_release():
        if phases:
            groups, rest = [], list(uniq)
            for label, end in phases:
                part = [i for i in rest if i["date"] < end]
                rest = [i for i in rest if i["date"] >= end]
                if part:
                    groups.append({"label": f"{label} ({part[0]['date'][:4]}-{part[-1]['date'][:4]})", "items": part})
            return groups
        if len(uniq) > 12:
            # Split long franchises into eras: by decade, merging thin decades so no group is a lone title.
            buckets = {}
            for i in uniq:
                buckets.setdefault(i["date"][:3], []).append(i)
            groups, cur = [], []
            for _, part in sorted(buckets.items()):
                cur += part
                if len(cur) >= 4:
                    groups.append(cur)
                    cur = []
            if cur:
                if groups and len(cur) < 3:
                    groups[-1] += cur
                else:
                    groups.append(cur)
            return [{"label": f"{g[0]['date'][:4]}-{g[-1]['date'][:4]}" if g[0]["date"][:4] != g[-1]["date"][:4] else g[0]["date"][:4],
                     "items": g} for g in groups]
        return [{"label": "", "items": uniq}]

    async def by_series():
        if kind != "universe" or len(uniq) < 7:
            return []
        films = [i for i in uniq if i["type"] == "movie"]
        dets = await asyncio.gather(*[tmdb.details("movie", i["id"]) for i in films])
        groups, solo = {}, []
        for i, d in zip(films, dets):
            c = d.get("belongs_to_collection")
            (groups.setdefault(c["name"].replace(" Collection", ""), []) if c else solo).append(i)
        for label in [k for k, v in groups.items() if len(v) == 1]:
            solo += groups.pop(label)
        out = [{"label": k, "items": v} for k, v in sorted(groups.items(), key=lambda kv: kv[1][0]["date"])]
        if solo:
            out.append({"label": "Standalone films", "items": sorted(solo, key=lambda i: i["date"])})
        shows = [i for i in uniq if i["type"] == "tv"]
        if shows:
            out.append({"label": "Series", "items": shows})
        return out

    # tv_only: the universe has no films, so its series are always shown and the series switch can be hidden.
    return {"name": name, "kind": kind, "id": fid, "has_tv": has_tv, "tv": tv > 0, "tv_only": tv_only,
            "total": len(released), "seen": len([i for i in released if i["seen"]]), "next": nxt,
            "upcoming": len(uniq) - len(released), "release": by_release(), "series": await by_series()}


# ---------------------------------------------------------------- people
@router.get("/api/person/{pid}")
async def person(pid: int, me=Depends(current)):
    """An actor or director: short biography and everything they have made."""
    d = await tmdb.get(f"/person/{pid}", {"append_to_response": "combined_credits"}, ttl=7 * tmdb.DAY)
    if not d.get("id"):
        raise HTTPException(404, "Person not found")
    cc = d.get("combined_credits") or {}
    directing = d.get("known_for_department") == "Directing"
    raw = [x for x in cc.get("crew") or [] if x.get("job") == "Director"] if directing else (cc.get("cast") or [])
    model = await engine.model_for(me["user_id"])
    hidden = engine.hidden_keys(me["user_id"])
    seen, items = set(), []
    for x in raw:
        mt = x.get("media_type")
        role = x.get("job") if directing else (x.get("character") or "")
        if mt not in ("movie", "tv") or (mt, x["id"]) in seen or not x.get("poster_path"):
            continue
        # Skip talk shows, news and "as themselves" appearances: they are not part of a filmography.
        if set(x.get("genre_ids") or []) & {10767, 10763, 10764} or "self" in role.lower():
            continue
        seen.add((mt, x["id"]))
        it = tmdb.compact(x, mt)
        items.append({**it, "role": role, "seen": (mt, x["id"]) in hidden, "score": round(engine.personal_score(model, it), 3)})
    return {"id": d["id"], "name": d.get("name"), "bio": d.get("biography") or "", "photo": d.get("profile_path"),
            "born": d.get("birthday"), "died": d.get("deathday"), "place": d.get("place_of_birth"),
            "known_for": "Director" if directing else (d.get("known_for_department") or "Acting"), "items": items}


# ---------------------------------------------------------------- "which episode are you up to?"
def saved_progress(user_id, tmdb_id):
    r = db.one("SELECT detail FROM signals WHERE user_id=? AND media_type='tv' AND tmdb_id=? AND source='manual_progress'",
               (user_id, tmdb_id))
    m = re.fullmatch(r"S(\d+) E(\d+)", (r["detail"] if r else "") or "")
    return {"season": int(m.group(1)), "episode": int(m.group(2))} if m else None


async def next_for(user_id, tmdb_id):
    """(season, episode) to watch next, given the last episode the person said they watched. None when finished or unset."""
    p = saved_progress(user_id, tmdb_id)
    if not p:
        return None
    d = await tmdb.details("tv", tmdb_id)
    seasons = sorted([(s["season_number"], s.get("episode_count") or 0) for s in d.get("seasons") or [] if s.get("season_number")])
    for n, count in seasons:
        if n == p["season"] and p["episode"] < count:
            return n, p["episode"] + 1
        if n > p["season"] and count:
            return n, 1
    return None


@router.post("/api/progress")
async def set_progress(body: dict = Body(...), me=Depends(current)):
    """Record the last episode watched of a series (episode 0 clears it)."""
    tid = as_int(body.get("id"), "series")
    season = as_int(body.get("season") or 0, "season", lo=0, hi=10000)
    episode = as_int(body.get("episode") or 0, "episode", lo=0, hi=100000)
    if season < 1 or episode < 1:
        db.del_signal(me["user_id"], "tv", tid, "manual_progress")
        db.bump(me["user_id"])
        return {"ok": True, "next": None}
    d = await tmdb.details("tv", tid)
    total = sum(s.get("episode_count") or 0 for s in d.get("seasons") or [] if s.get("season_number"))
    done = sum(s.get("episode_count") or 0 for s in d.get("seasons") or [] if 0 < s.get("season_number", 0) < season) + episode
    # The further in they are, the stronger the sign they like it: one episode is a taste, a season is a commitment.
    weight = min(0.85, 0.25 + 0.6 * (done / total if total else 0.3))
    db.set_signal(me["user_id"], "tv", tid, "manual_progress", weight, f"S{season} E{episode}")
    db.bump(me["user_id"])
    nxt = await next_for(me["user_id"], tid)
    return {"ok": True, "next": {"season": nxt[0], "episode": nxt[1]} if nxt else None}


# ---------------------------------------------------------------- watch counts and rewatches
@router.post("/api/plays")
async def log_play(body: dict = Body(...), me=Depends(current)):
    """Log a viewing by hand ("I watched this again on ..."). Also counts the title as watched."""
    mt, tid = key_of(body)
    ts = as_date(body.get("date")) if body.get("date") else int(time.time())
    # Dates are entered by month, so two viewings in one month share a timestamp: nudge until it is free.
    while db.one("SELECT 1 FROM plays WHERE user_id=? AND media_type=? AND tmdb_id=? AND season=0 AND episode=0 AND ts=?",
                 (me["user_id"], mt, tid, ts)):
        ts += 60
    db.run("INSERT OR IGNORE INTO plays(user_id, media_type, tmdb_id, season, episode, ts, source) VALUES(?,?,?,?,?,?,?)",
           (me["user_id"], mt, tid, 0, 0, ts, "manual"))
    db.set_signal(me["user_id"], mt, tid, "seen", 0.3)
    n = db.one("SELECT COUNT(*) c FROM plays WHERE user_id=? AND media_type=? AND tmdb_id=? AND season=0 AND episode=0", (me["user_id"], mt, tid))["c"]
    if n >= 2:
        db.set_signal(me["user_id"], mt, tid, "rewatch", min(0.8, 0.4 + 0.1 * n), f"watched {n} times", ts=ts)
    db.bump(me["user_id"])
    return {"ok": True, "count": n}


@router.post("/api/plays/remove")
async def remove_play(body: dict = Body(...), me=Depends(current)):
    pid = as_int(body.get("id"), "viewing")
    row = db.one("SELECT media_type, tmdb_id FROM plays WHERE id=? AND user_id=?", (pid, me["user_id"]))
    if row:
        db.run("DELETE FROM plays WHERE id=? AND user_id=?", (pid, me["user_id"]))
        n = db.one("SELECT COUNT(*) c FROM plays WHERE user_id=? AND media_type=? AND tmdb_id=? AND season=0 AND episode=0",
                   (me["user_id"], row["media_type"], row["tmdb_id"]))["c"]
        if n < 2:
            db.del_signal(me["user_id"], row["media_type"], row["tmdb_id"], "rewatch")
        db.bump(me["user_id"])
    return {"ok": True}


@router.get("/api/rewatches")
async def rewatches(me=Depends(current)):
    """Everything watched more than once, with every date. For series: episodes played more than once."""
    out = []
    for r in db.q("SELECT media_type, tmdb_id, COUNT(*) n, MAX(ts) last, GROUP_CONCAT(ts) dates FROM plays WHERE user_id=? AND season=0 AND episode=0 "
                  "GROUP BY media_type, tmdb_id HAVING n >= 2", (me["user_id"],)):
        out.append((r["media_type"], r["tmdb_id"], r["n"], r["last"], sorted(map(int, r["dates"].split(",")), reverse=True), ""))
    for r in db.q("SELECT tmdb_id, COUNT(*) eps, SUM(n) plays, MAX(last) last FROM (SELECT tmdb_id, COUNT(*) n, MAX(ts) last FROM plays "
                  "WHERE user_id=? AND media_type='tv' AND NOT (season=0 AND episode=0) GROUP BY tmdb_id, season, episode HAVING n >= 2) GROUP BY tmdb_id",
                  (me["user_id"],)):
        out.append(("tv", r["tmdb_id"], None, r["last"], [], f"{r['eps']} episode{'s' if r['eps'] != 1 else ''} rewatched"))
    out.sort(key=lambda x: -x[3])
    dets = await asyncio.gather(*[tmdb.details(mt, tid) for mt, tid, *_ in out])
    return {"items": [{**tmdb.compact(d, mt), "count": n, "last": last, "dates": dates, "note": note}
                      for (mt, tid, n, last, dates, note), d in zip(out, dets) if d.get("id")]}


@router.post("/api/plays/set")
async def set_play_count(body: dict = Body(...), me=Depends(current)):
    """Set the total number of times something was watched and when it was last watched.

    Plays logged from Remux are kept; hand-entered ones are replaced so the total matches. Earlier viewings whose
    dates are not known are stored without a date.
    """
    mt, tid = key_of(body)
    count = max(0, min(500, as_int(body.get("count"), "number", lo=-10 ** 9, hi=10 ** 9)))
    last = as_date(body.get("last")) if body.get("last") else int(time.time())
    uid = me["user_id"]
    with db.transaction():
        db.run("DELETE FROM plays WHERE user_id=? AND media_type=? AND tmdb_id=? AND season=0 AND episode=0 AND source='manual'", (uid, mt, tid))
        auto = db.one("SELECT COUNT(*) c, MAX(ts) last FROM plays WHERE user_id=? AND media_type=? AND tmdb_id=? AND season=0 AND episode=0", (uid, mt, tid))
        need = max(0, count - auto["c"])
        rows = []
        if need and last > (auto["last"] or 0):
            rows.append((uid, mt, tid, 0, 0, last, "manual"))
        rows += [(uid, mt, tid, 0, 0, i + 1, "manual") for i in range(need - len(rows))]   # tiny timestamps = "date not recorded"
        db.many("INSERT OR IGNORE INTO plays(user_id, media_type, tmdb_id, season, episode, ts, source) VALUES(?,?,?,?,?,?,?)", rows)
    total = auto["c"] + need
    if total >= 1:
        db.set_signal(uid, mt, tid, "seen", 0.3)
    if total >= 2:
        db.set_signal(uid, mt, tid, "rewatch", min(0.8, 0.4 + 0.1 * total), f"watched {total} times", ts=max(last, auto["last"] or 0))
    else:
        db.del_signal(uid, mt, tid, "rewatch")
    db.bump(uid)
    return {"ok": True, "count": total, "from_remux": auto["c"]}


# ---------------------------------------------------------------- Rotten Tomatoes, IMDb and Metacritic scores (optional)
async def outside_scores(d, budget=950):
    """Critic and audience scores from OMDb, when an OMDb key has been entered in the settings. Cached for a week."""
    imdb = (d.get("external_ids") or {}).get("imdb_id") or d.get("imdb_id")
    if not settings.get("omdb_api_key") or not imdb:
        return None
    return await _omdb(imdb, budget)


OMDB_SEM = asyncio.Semaphore(6)
_omdb_paused_until = 0.0


def _omdb_used(add=0):
    """OMDb's free tier allows 1,000 lookups a day. Count today's so poster overlays can never use them all up."""
    today = date.today().isoformat()
    row = db.one("SELECT value FROM settings WHERE key='omdb_day'")
    day, _, n = ((row["value"] if row else "") or ":0").partition(":")
    n = int(n or 0) if day == today else 0
    if add:
        db.run("INSERT OR REPLACE INTO settings(key, value) VALUES('omdb_day', ?)", (f"{today}:{n + add}",))
    return n + add


async def _omdb(imdb, budget):
    global _omdb_paused_until
    hit = db.cache_get("omdb:" + imdb, 7 * 86400)
    if hit is None:
        if _omdb_used() >= budget or time.time() < _omdb_paused_until:
            return None   # out of lookups for today, or the key was just refused; cached titles keep working
        import httpx
        try:
            async with OMDB_SEM, httpx.AsyncClient(timeout=10) as c:
                r = await c.get("https://www.omdbapi.com/", params={"i": imdb, "apikey": settings.get("omdb_api_key")})
            hit = r.json()
        except (httpx.HTTPError, ValueError):
            return None   # try again next time rather than caching a failure
        problem = (hit.get("Error") or "").lower()
        if r.status_code != 200 or "api key" in problem or "limit" in problem:
            # A rejected key or an exhausted daily allowance is not an answer about this title: remember nothing,
            # and stop asking for ten minutes so a bad key is not hammered once per poster.
            _omdb_paused_until = time.time() + 600
            return None
        _omdb_used(1)
        db.cache_put("omdb:" + imdb, hit)
    if hit.get("Response") != "True":
        return None
    by = {x.get("Source"): x.get("Value") for x in hit.get("Ratings") or []}
    ok = lambda v: v if v and v != "N/A" else None
    return {"rt": ok(by.get("Rotten Tomatoes")), "imdb": ok(hit.get("imdbRating")), "metacritic": ok(hit.get("Metascore"))}


@router.post("/api/scores")
async def poster_scores(body: dict = Body(...), me=Depends(current)):
    """Rotten Tomatoes scores for a batch of posters. Poster lookups stop at 800 a day, leaving room for title pages."""
    items = body.get("items") or []
    if not isinstance(items, list):
        raise HTTPException(400, "Bad titles")
    if not settings.get("mdblist_api_key"):
        return {"scores": {}}   # Rotten Tomatoes scores come from MDBList; without its key posters show the star only
    keys = []
    for item in items[:40]:
        mt, _, tid = str(item).partition(":")
        if mt in ("movie", "tv") and tid.isascii() and tid.isdigit() and len(tid) <= 10 and 0 < int(tid) <= MAX_ID:
            keys.append((mt, int(tid)))
    found = await asyncio.gather(*[_mdblist_ratings(mt, tid, budget=800) for mt, tid in keys])
    return {"scores": {f"{mt}:{tid}": sc for (mt, tid), sc in zip(keys, found) if sc and (sc.get("rt") or sc.get("rt_audience"))}}


# ---------------------------------------------------------------- version check
async def latest_release():
    """The newest version published on GitHub, or None if it cannot be checked. Asked at most every six hours.

    Sends nothing about this install: it is a plain read of the project's public releases.
    """
    hit = db.cache_get("github:latest", 6 * 3600)
    if hit is None:
        import httpx
        try:
            async with httpx.AsyncClient(timeout=6) as c:
                r = await c.get("https://api.github.com/repos/daivikpatel9/SwiftRecs/releases/latest",
                                headers={"Accept": "application/vnd.github+json", "User-Agent": "SwiftRecs"})
            hit = {"tag": r.json().get("tag_name", "")} if r.status_code == 200 else {"tag": ""}
        except (httpx.HTTPError, ValueError):
            return None
        db.cache_put("github:latest", hit)
    return hit["tag"].lstrip("v") or None


@router.post("/api/admin/buttons")
async def admin_buttons(body: dict = Body(...), me=Depends(admin)):
    """Choose which "Open in ..." buttons everyone sees on title pages."""
    settings.put({"show_" + name: "1" if as_bool(body[name], name) else "0" for name in settings.BUTTON_DEFAULTS if name in body})
    return {"ok": True, "buttons": settings.buttons()}


def _rating_list(value):
    chosen = as_str_list(value, "ratings", max_n=len(settings.RATINGS))
    if any(k not in settings.RATINGS for k in chosen):
        raise HTTPException(400, "Bad ratings: use " + ", ".join(settings.RATINGS))
    return [k for k in settings.RATINGS if k in chosen]


def own_ratings(user_id):
    """The ratings this person chose to see, or None when they follow the server's choice."""
    row = db.one("SELECT prefs FROM users WHERE id=?", (user_id,))
    mine = json.loads((row["prefs"] if row else "") or "{}").get("ratings")
    return [k for k in settings.RATINGS if k in mine] if isinstance(mine, list) else None


@router.post("/api/admin/direct-trailers")
async def admin_direct_trailers(body: dict = Body(...), me=Depends(admin)):
    """Play trailers as plain video fetched by this server (see trailers.py), or leave them to YouTube's player."""
    from . import trailers
    settings.put({"direct_trailers": "1" if as_bool(body.get("on"), "on") else "0"})
    return {"ok": True, "direct_trailers": trailers.available()}


def _look(value):
    if value not in settings.LOOKS:
        raise HTTPException(400, "Bad look: use " + ", ".join(settings.LOOKS))
    return value


def own_look(user_id):
    """The look this person chose, or None when they follow the server's choice."""
    row = db.one("SELECT prefs FROM users WHERE id=?", (user_id,))
    mine = json.loads((row["prefs"] if row else "") or "{}").get("look")
    return mine if mine in settings.LOOKS else None


@router.post("/api/admin/look")
async def admin_look(body: dict = Body(...), me=Depends(admin)):
    """Choose the look everyone gets unless they picked their own."""
    settings.put({"look": _look(body.get("look"))})
    return {"ok": True, "look": settings.look()}


@router.post("/api/prefs/look")
async def set_look(body: dict = Body(...), me=Depends(current)):
    """Per-person: the look of the pages. `look: null` goes back to the server's choice."""
    row = db.one("SELECT prefs FROM users WHERE id=?", (me["user_id"],))
    p = json.loads((row["prefs"] if row else "") or "{}")
    if body.get("look") is None:
        p.pop("look", None)
    else:
        p["look"] = _look(body["look"])
    db.run("UPDATE users SET prefs=? WHERE id=?", (json.dumps(p), me["user_id"]))
    return {"ok": True, "look": p.get("look"), "default": settings.look()}


@router.post("/api/admin/ratings")
async def admin_ratings(body: dict = Body(...), me=Depends(admin)):
    """Choose which ratings everyone sees unless they picked their own."""
    chosen = _rating_list(body.get("ratings"))
    settings.put({"ratings": ",".join(chosen) or "none"})
    return {"ok": True, "ratings": settings.ratings()}


@router.post("/api/prefs/ratings")
async def set_ratings(body: dict = Body(...), me=Depends(current)):
    """Per-person: which ratings to show. `ratings: null` goes back to the server's choice."""
    row = db.one("SELECT prefs FROM users WHERE id=?", (me["user_id"],))
    p = json.loads((row["prefs"] if row else "") or "{}")
    if body.get("ratings") is None:
        p.pop("ratings", None)
    else:
        p["ratings"] = _rating_list(body["ratings"])
    db.run("UPDATE users SET prefs=? WHERE id=?", (json.dumps(p), me["user_id"]))
    return {"ok": True, "ratings": p.get("ratings"), "default": settings.ratings()}


@router.post("/api/admin/omdb")
async def admin_omdb(body: dict = Body(...), me=Depends(admin)):
    """Save (after testing) or remove the OMDb key that supplies Rotten Tomatoes, IMDb and Metacritic scores."""
    key = str(body.get("key") or "").strip()
    if not key:
        settings.put({"omdb_api_key": ""})
        return {"ok": True, "has_key": False}
    import httpx
    try:
        async with httpx.AsyncClient(timeout=12) as c:
            r = await c.get("https://www.omdbapi.com/", params={"i": "tt0111161", "apikey": key})
        data = r.json() if r.status_code in (200, 401) else {}
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "Could not reach OMDb to check the key. Try again in a moment.")
    if data.get("Response") != "True":
        raise HTTPException(400, "OMDb did not accept that key" + (f": {data['Error']}" if data.get("Error") else ". Check it and try again."))
    global _omdb_paused_until
    _omdb_paused_until = 0.0
    settings.put({"omdb_api_key": key})
    db.run("DELETE FROM tmdb_cache WHERE key LIKE 'omdb:%'")   # forget earlier misses so scores appear straight away
    rt = next((x.get("Value") for x in data.get("Ratings") or [] if x.get("Source") == "Rotten Tomatoes"), None)
    return {"ok": True, "has_key": True, "sample": rt}


# ---------------------------------------------------------------- Rotten Tomatoes critics + audience (MDBList)
_mdb_paused_until = 0.0


def _mdb_used(add=0):
    today = date.today().isoformat()
    row = db.one("SELECT value FROM settings WHERE key='mdb_day'")
    day, _, n = ((row["value"] if row else "") or ":0").partition(":")
    n = int(n or 0) if day == today else 0
    if add:
        db.run("INSERT OR REPLACE INTO settings(key, value) VALUES('mdb_day', ?)", (f"{today}:{n + add}",))
    return n + add


def _parse_mdblist(data):
    """Pick the Rotten Tomatoes critics (Tomatometer) and audience (Popcornmeter) scores, plus IMDb and Metacritic."""
    out = {}
    for r in data.get("ratings") or []:
        src, val = str(r.get("source") or "").lower(), r.get("value")
        if val in (None, "", 0) and src not in ("tomatoes", "popcorn"):
            continue
        if val is None:
            continue
        if src == "tomatoes":
            out["rt"] = f"{round(float(val))}%"
        elif src in ("popcorn", "tomatoesaudience", "audience"):
            out["rt_audience"] = f"{round(float(val))}%"
        elif src == "imdb":
            out["imdb"] = f"{float(val):.1f}"
        elif src == "metacritic":
            out["metacritic"] = str(round(float(val)))
    return out


async def _mdblist_ratings(mt, tmdb_id, budget=950):
    global _mdb_paused_until
    key = settings.get("mdblist_api_key")
    if not key:
        return None
    ck = f"mdbr:{mt}:{tmdb_id}"
    hit = db.cache_get(ck, 7 * 86400)
    if hit is None:
        if _mdb_used() >= budget or time.time() < _mdb_paused_until:
            return None
        import httpx
        try:
            async with OMDB_SEM, httpx.AsyncClient(timeout=12) as c:
                r = await c.get(f"https://api.mdblist.com/tmdb/{'movie' if mt == 'movie' else 'show'}/{tmdb_id}", params={"apikey": key})
            hit = r.json() if r.status_code in (200, 404) else None
        except (httpx.HTTPError, ValueError):
            return None
        if r.status_code in (401, 403, 429) or hit is None:
            _mdb_paused_until = time.time() + 600   # refused key or daily allowance used up: remember nothing, wait
            return None
        _mdb_used(1)
        db.cache_put(ck, hit if r.status_code == 200 else {})
    return _parse_mdblist(hit) or None


async def title_scores(mt, tmdb_id, d):
    """Scores for a title page: MDBList when its key is set (it has both Rotten Tomatoes numbers), topped up from OMDb."""
    out = dict(await _mdblist_ratings(mt, tmdb_id) or {})
    if not (out.get("imdb") and out.get("metacritic")):
        for k, v in (await outside_scores(d) or {}).items():
            if v and k != "rt":
                out.setdefault(k, v)
    return out or None


@router.post("/api/admin/mdblist")
async def admin_mdblist(body: dict = Body(...), me=Depends(admin)):
    """Save (after testing) or remove the MDBList API key that supplies Rotten Tomatoes critics and audience scores."""
    global _mdb_paused_until
    key = str(body.get("key") or "").strip()
    if not key:
        settings.put({"mdblist_api_key": ""})
        return {"ok": True, "has_key": False}
    import httpx
    try:
        async with httpx.AsyncClient(timeout=12) as c:
            r = await c.get("https://api.mdblist.com/tmdb/movie/155", params={"apikey": key})
        data = r.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "Could not reach MDBList to check the key. Try again in a moment.")
    if r.status_code != 200:
        raise HTTPException(400, "MDBList did not accept that key" + (f": {data.get('error')}" if isinstance(data, dict) and data.get("error") else "."))
    sample = _parse_mdblist(data)
    _mdb_paused_until = 0.0
    settings.put({"mdblist_api_key": key})
    db.run("DELETE FROM tmdb_cache WHERE key LIKE 'mdbr:%'")
    return {"ok": True, "has_key": True, "sample": sample, "sources": sorted({str(x.get("source")) for x in data.get("ratings") or []})}


# ---------------------------------------------------------------- watchlist
@router.get("/api/watchlist")
async def watchlist(me=Depends(current)):
    """Titles saved for later: added here, or on the Remux watchlist. Everything on either list is returned, also what
    has since been started or watched (`state`), so this list always agrees with "On watchlist" on a title page.
    `from` is Remux when Remux lists it (it can only be removed there); `own` says it was also added here."""
    uid = me["user_id"]
    rows = db.q("SELECT media_type, tmdb_id, source, ts FROM signals WHERE user_id=? AND source IN ('want','watchlist') ORDER BY ts DESC", (uid,))
    order, info = [], {}
    for r in rows:
        k = (r["media_type"], r["tmdb_id"])
        if k not in info:
            order.append(k)
            info[k] = {"ts": r["ts"], "sources": set()}
        info[k]["sources"].add(r["source"])
    started = ("progress", "manual_progress", "abandon")
    state = {}
    for r in db.q("SELECT media_type, tmdb_id, source, detail FROM signals WHERE user_id=? AND source NOT IN ('want','watchlist')", (uid,)):
        k = (r["media_type"], r["tmdb_id"])
        if k not in info or r["source"] not in engine.HIDE_SOURCES:
            continue
        if r["source"] in ("watch", "rewatch", "seen", "netflix", "onboard"):
            state[k] = "Watched"
        elif r["source"] == "manual_progress" and re.fullmatch(r"S\d+ E\d+", r["detail"] or ""):
            state[k] = state[k] if state.get(k) == "Watched" else "Up to " + r["detail"]      # a series part way through
        elif r["source"] in started:
            state[k] = state[k] if state.get(k, "").startswith(("Watched", "Up to")) else "Started"
        else:                       # a rating or a "not for me": it says nothing about having watched it
            state.setdefault(k, "Rated")
    dets = await asyncio.gather(*[tmdb.details(k[0], k[1]) for k in order])
    return {"items": [{**tmdb.compact(d, k[0]), "from": "Remux" if "watchlist" in info[k]["sources"] else "SwiftRecs",
                       "own": "want" in info[k]["sources"], "added": info[k]["ts"], "state": state.get(k, "")}
                      for k, d in zip(order, dets) if d.get("id")]}


# ---------------------------------------------------------------- what was imported from the server, and each person's settings
IMPORT_GROUPS = [("favorites", "Favourites", ("favorite", "favorite_unseen")), ("watched", "Watched", ("watch", "rewatch")),
                 ("netflix", "Netflix", ("netflix",)),
                 ("progress", "In progress", ("progress", "abandon")), ("watchlist", "Watchlist", ("watchlist",))]


def user_prefs(me):
    p = json.loads(me["prefs"] or "{}")
    # party_titles: in Group watch, a "Because ..." row may name the title this person liked (off: only its kind).
    return {"fav_import": p.get("fav_import", True), "fav_watched": p.get("fav_watched", True),
            "party_titles": p.get("party_titles", False) is True}


@router.get("/api/import")
async def imported(me=Depends(current)):
    """Everything read from the person's Remux account, grouped by where it came from, with their own rating if any."""
    uid = me["user_id"]
    rows = db.q("SELECT media_type, tmdb_id, source, weight, detail, ts FROM signals WHERE user_id=? ORDER BY ts DESC", (uid,))
    mine = {}
    for r in rows:
        if r["source"] in ("onboard", "thumb"):
            k = (r["media_type"], r["tmdb_id"])
            if k not in mine:
                w = r["weight"]
                mine[k] = "love" if w >= 0.8 else "like" if w >= 0.5 else "no" if w < 0 else "ok"
    groups = []
    for gid, label, sources in IMPORT_GROUPS:
        keys = list(dict.fromkeys((r["media_type"], r["tmdb_id"]) for r in rows if r["source"] in sources))
        detail = {(r["media_type"], r["tmdb_id"]): r["detail"] for r in rows if r["source"] in sources}
        dets = await asyncio.gather(*[tmdb.details(k[0], k[1]) for k in keys[:400]])
        items = [{**tmdb.compact(d, k[0]), "mine": mine.get(k), "detail": detail.get(k) or ""}
                 for k, d in zip(keys, dets) if d.get("id")]
        groups.append({"id": gid, "label": label, "items": items, "rated": len([i for i in items if i["mine"]])})
    u = db.one("SELECT synced_at FROM users WHERE id=?", (uid,))
    return {"prefs": user_prefs(me), "groups": groups, "synced_at": u["synced_at"] if u else 0}


@router.post("/api/import/prefs")
async def set_import_prefs(body: dict = Body(...), me=Depends(current)):
    """Per-person: import favourites at all, whether a favourite also counts as watched (both applied straight away),
    and whether Group watch may name the titles behind their "Because ..." rows (party_titles)."""
    p = user_prefs(me)
    for k in ("fav_import", "fav_watched", "party_titles"):
        if k in body:
            p[k] = as_bool(body[k], k)
    db.run("UPDATE users SET prefs=? WHERE id=?", (json.dumps({**json.loads(me["prefs"] or "{}"), **p}), me["user_id"]))
    if not {"fav_import", "fav_watched"} & set(body):
        return {"ok": True, "prefs": p}   # nothing to read again from the server
    try:
        for u in await remux.users():
            if u["Id"].replace("-", "") == me["user_id"].replace("-", ""):
                await sync.sync_user(u)
    except Exception as e:   # the setting is saved; it takes effect at the next history read
        print(f"[sync] history read after a settings change failed: {type(e).__name__}: {e}", flush=True)
    db.bump(me["user_id"])
    return {"ok": True, "prefs": p}


# ---------------------------------------------------------------- troubleshooting: let admins see everyone's devices, briefly
ALL_DEVICES_MINUTES = 60


def all_devices_until():
    """When the "show everyone's devices" troubleshooting switch runs out (0 when it is off). It always expires."""
    row = db.one("SELECT value FROM settings WHERE key='all_devices_until'")
    try:
        until = float(row["value"]) if row else 0.0
    except (TypeError, ValueError):
        until = 0.0
    return until if until > time.time() else 0


def may_see_all_devices(me):
    return bool(me["app_admin"]) and all_devices_until() > 0


@router.post("/api/admin/all-devices")
async def admin_all_devices(body: dict = Body(...), me=Depends(admin)):
    """Turn the troubleshooting switch on (for an hour) or off."""
    until = time.time() + ALL_DEVICES_MINUTES * 60 if as_bool(body.get("on")) else 0
    db.run("INSERT OR REPLACE INTO settings(key, value) VALUES('all_devices_until', ?)", (str(until),))
    return {"ok": True, "until": until}


# ---------------------------------------------------------------- Discover by mood: every chosen mood must hold
# Each mood is a film genre, a set of TMDB keywords, or both. Series have no Thriller, Horror, Romance or History
# genre, so for series those moods use keywords instead. "True story" is always the "based on true story" keyword:
# the History genre is mostly period drama, not true stories.
TV_GENRES = {16, 35, 80, 99, 18, 10751, 9648, 37}
MOOD_DEFS = {
    "laugh": ("Make me laugh", 35, []),
    "edge": ("Edge of my seat", 53, [316362, 288394]),
    "scare": ("Scare me", 27, [315058]),
    "moving": ("Something moving", 18, []),
    "mind": ("Mind-bending", None, [275311, 326438, 12565, 157171, 10854]),
    "romantic": ("Romantic", 10749, [9840, 9673]),
    "action": ("Big action", 28, []),
    "crime": ("Crime and gangsters", 80, []),
    "scifi": ("Sci-fi", 878, []),
    "fantasy": ("Fantasy", 14, []),
    "mystery": ("A good mystery", 9648, []),
    "adventure": ("Adventure", 12, []),
    "true": ("True story", None, [9672, 5565]),
    "family": ("Family night", 10751, []),
    "animated": ("Animated", 16, []),
    "docs": ("Documentary", 99, []),
    # Tone. TMDB tags titles with how they feel (comforting, cheerful, amused...), which is what "chill" means here;
    # dramedies, sitcoms and workplace comedies count as easy watching too.
    "chill": ("Chill and easy", None, [325784, 288816, 325782, 305015, 203322, 193171, 210605]),
    "fun": ("Witty and fun", None, [320420, 319397, 324713, 259376, 325765]),
    "feelgood": ("Feel-good", None, [281585, 240, 319357, 325832, 325782]),
    "sitcom": ("Sitcoms", None, [193171, 210605, 11800]),
    "procedural": ("Case of the week", None, [268067, 207694, 262371, 208788, 222517]),
    "cops": ("Cops and detectives", None, [6149, 15090, 703, 167316, 15167]),
    "friends": ("Friends and found family", None, [6054, 248927, 9713, 3230]),
    "romcom": ("Rom-com", None, [9799]),
    "smalltown": ("Small town", None, [1415]),
    "darkcomedy": ("Dark comedy", None, [10123, 8201]),
    "heist": ("Heists", None, [10051]),
    "spy": ("Spies", None, [470, 5265]),
    "revenge": ("Revenge", None, [9748]),
    "killer": ("Serial killers", None, [10714]),
    "court": ("Courtroom", None, [33519, 222517]),
    "hero": ("Superheroes", None, [9715]),
    "space": ("Out in space", None, [9882, 9951]),
    "time": ("Time travel", None, [4379, 10854]),
    "dystopia": ("End of the world", None, [4565, 4458, 10617]),
    "survival": ("Survival", None, [10349]),
    "supernatural": ("Supernatural", None, [6152, 3133, 12377, 1299]),
    "war": ("War", 10752, [273967, 1956]),
    "western": ("Western", 37, []),
    "martial": ("Martial arts", None, [779, 1462]),
    "sports": ("Sports", None, [6075]),
    "musical": ("Musical", None, [4344]),
    "comingofage": ("Coming of age", None, [10683, 6270]),
    "anime": ("Anime", None, [210024]),
}

# Genres a light mood should not return, unless another chosen mood asks for that genre ("chill" + "big action").
MOOD_AVOID = {"chill": [27, 53, 10752, 28], "fun": [27], "feelgood": [27, 53, 28, 80, 10752, 878]}
# TMDB's tone tags are loose on their own ("amused" is on Die Hard), so these moods also need the genre.
MOOD_ALSO = {"fun": 35}


def _mood_terms(key, mt):
    """-> (genre id or None, keyword ids) that express this mood for films or for series."""
    _, genre, kws = MOOD_DEFS[key]
    if genre is None:
        return None, kws
    if mt == "movie":
        return genre, []
    if genre in TV_GENRES:
        return genre, []
    if genre in engine.TV_UNFOLD:
        return engine.TV_UNFOLD[genre], []
    return None, kws   # no such genre for series: fall back to keywords


async def _mood_search(me, moods, f, types, rank=None, rewatch="none"):
    """Titles satisfying every mood in `moods`. Genres and the first keyword group go to TMDB; any further keyword
    groups are checked against each title's own keywords. rank(items) orders them (Group watch ranks for several
    people); by default they are ranked for `me`, with titles they have seen handled as `rewatch` says."""
    langs = [l for l in f.get("langs") or [] if l in engine.LANG_NAMES] or [None]
    jobs, checks = [], {}
    for mt in types:
        genres, groups = [], []
        for key in moods:
            g, kws = _mood_terms(key, mt)
            if key in MOOD_ALSO:
                genres.append(MOOD_ALSO[key])
            if g:
                genres.append(g)
            elif kws:
                groups.append(kws)
            else:
                break   # this mood cannot be expressed for this type
        else:
            params = disc_params(mt, {**f, "genres": []})
            if genres:
                params["with_genres"] = ",".join(str(g) for g in dict.fromkeys(genres))   # comma = all of them
            wanted = {MOOD_DEFS[k][1] for k in moods}
            avoid = []
            for g in dict.fromkeys(g for k in moods for g in MOOD_AVOID.get(k, []) if g not in wanted):
                if mt == "movie":
                    avoid.append(g)
                elif g in TV_GENRES or g in engine.TV_UNFOLD:
                    avoid.append(engine.TV_UNFOLD.get(g, g))
            avoid = [g for g in dict.fromkeys(avoid) if g not in genres]
            if avoid:
                params["without_genres"] = ",".join(str(g) for g in avoid)
            combos = [c for c in itertools.product(*groups)] if len(groups) > 1 else []
            if combos and len(combos) <= 48:
                # Several keyword moods: TMDB cannot mix "any of" and "all of", so ask once per pairing of one
                # keyword from each mood (comma = all of them). Exact, and needs no checking afterwards.
                if langs[0]:
                    params["with_original_language"] = "|".join(langs[:4])
                # A keyword shared by two moods satisfies both, so it is asked for once, not skipped.
                for kws in dict.fromkeys(",".join(str(k) for k in dict.fromkeys(c)) for c in combos):
                    jobs.append(tmdb.discover(mt, pages=1, sort_by="vote_count.desc", **{**params, "with_keywords": kws}))
                continue
            if groups:
                params["with_keywords"] = "|".join(str(k) for k in groups[0])            # pipe = any of this group
            checks[mt] = groups[1:]
            for l in langs[:4]:
                extra = {"with_original_language": l} if l else {}
                for sort in ("vote_count.desc", "popularity.desc"):
                    jobs.append(tmdb.discover(mt, pages=2, sort_by=sort, **extra, **params))
    found = fit_runtime([x for lst in await asyncio.gather(*jobs) for x in lst], f)
    items = await rank(found) if rank else await ranked(me, found, limit=120, rewatch=rewatch)
    need = [it for it in items if checks.get(it["type"])]
    if need:   # verify the remaining keyword moods on the title's own keyword list
        dets = await asyncio.gather(*[tmdb.details(it["type"], it["id"]) for it in need])
        ok = set()
        for it, d in zip(need, dets):
            kw = d.get("keywords") or {}
            have = {k["id"] for k in (kw.get("keywords") or kw.get("results") or [])}
            if all(have & set(group) for group in checks[it["type"]]):
                ok.add((it["type"], it["id"]))
        items = [it for it in items if not checks.get(it["type"]) or (it["type"], it["id"]) in ok]
    return items[:72]


@router.post("/api/moodpick")
async def moodpick(body: dict = Body(...), me=Depends(current)):
    """Discover by mood. Every chosen mood has to match. If nothing does, the closest combinations are offered and
    the response says which mood was left out, so results are never silently off-target."""
    rewatch = rewatch_of(body)
    return await moodpick_with(body, lambda moods, f, types: _mood_search(me, moods, f, types, rewatch=rewatch))


async def moodpick_with(body, search):
    """The mood pick itself; search(moods, filters, types) finds and ranks the titles."""
    moods = [m for m in dict.fromkeys(as_str_list(body.get("moods"), "moods")) if m in MOOD_DEFS][:3]   # the page allows three
    types = [body["type"]] if body.get("type") in ("movie", "tv") else ["movie", "tv"]
    langs = [l for l in as_str_list(body.get("langs"), "languages") if l in engine.LANG_NAMES]
    try:
        # Few titles in a language other than English, or series, reach 40 votes on TMDB: when the default floor
        # leaves fewer than a dozen, it is lowered step by step (40 -> 10 -> 3). The person's languages are kept.
        f = dict(body)
        floors = [40]
        if not body.get("min_votes") and ("tv" in types or any(l != "en" for l in langs)):
            floors += [10, 3]
        for floor in floors:
            f["min_votes"] = body.get("min_votes") or floor
            items = await search(moods, f, types)
            if len(items) >= 12:
                break
        body = f
        if len(items) >= 6 or len(moods) < 2:
            out = {"items": items, "all": True, "dropped": []}
            if len(items) < 6 and moods:
                names = ", ".join(MOOD_DEFS[m][0] for m in moods)
                where = ", ".join(engine.LANG_NAMES.get(l, l) for l in langs) or "any language"
                n = len(items)
                found = "Nothing" if not n else f"Only {n} title{'' if n == 1 else 's'}"
                out.update(all=False, exact=n, thin=True,
                           message=f"{found} in {where} {'is' if n <= 1 else 'are'} {names}. "
                                   "Try another language or a different kind of title.")
            return out
        # Too few titles are all of these things at once: try leaving out one mood at a time, keep the best fit.
        options = []
        for i in range(len(moods)):
            alt = await search(moods[:i] + moods[i + 1:], body, types)
            options.append((len(alt), -i, moods[i], alt))
        n, _, left_out, alt = max(options)
        seen = {(it["type"], it["id"]) for it in items}
        return {"items": items + [it for it in alt if (it["type"], it["id"]) not in seen], "all": False,
                "exact": len(items), "dropped": [MOOD_DEFS[left_out][0]] if n else []}
    except (ValueError, TypeError):
        raise HTTPException(400, "Bad mood filter")
