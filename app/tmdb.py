"""TMDB client with an on-disk cache, so repeat requests cost nothing."""
import asyncio
import contextvars

import httpx

from . import db, settings

_client = httpx.AsyncClient(base_url="https://api.themoviedb.org/3", timeout=20)
_sem = asyncio.Semaphore(16)
DAY = 86400
IMG = "https://image.tmdb.org/t/p/"


failures = 0     # requests that got no usable answer (all builds together)
# Failures seen by the build running in this context (tasks it spawns share the counter), so a TMDB failure in
# another coroutine cannot make this build's picks look thin. engine.build uses it (see there).
_build_failures = contextvars.ContextVar("tmdb_build_failures", default=None)


def count_failures():
    """Start counting failures for the current build; returns the counter, a one-item list."""
    counter = [0]
    _build_failures.set(counter)
    return counter


async def get(path, params=None, ttl=7 * DAY):
    global failures
    params = {k: str(v) for k, v in (params or {}).items()}
    key = path + "?" + "&".join(f"{k}={params[k]}" for k in sorted(params))
    hit = db.cache_get(key, ttl)
    if hit is not None:
        return hit
    async with _sem:
        for attempt in range(3):
            try:
                r = await _client.get(path, params={**params, "api_key": settings.get("tmdb_api_key")})
            except httpx.HTTPError:
                await asyncio.sleep(0.5 * (attempt + 1))
                continue
            if r.status_code == 429:
                await asyncio.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code == 404:
                db.cache_put(key, {})
                return {}
            if r.status_code == 200:
                try:
                    body = r.json()
                except ValueError:       # a proxy's error page sent as "200 OK"
                    break
                db.cache_put(key, body)
                return body
            break
    failures += 1
    counter = _build_failures.get()
    if counter is not None:
        counter[0] += 1
    return {}


def compact(item, media_type=None):
    """Reduce any TMDB movie/tv object to the small shape the app uses everywhere."""
    mt = media_type or item.get("media_type") or ("tv" if "first_air_date" in item or "name" in item and "title" not in item else "movie")
    date = item.get("release_date") or item.get("first_air_date") or ""
    genres = item.get("genre_ids") or [g["id"] for g in item.get("genres") or []]
    return {
        "id": item.get("id"), "type": mt,
        "title": item.get("title") or item.get("name") or "",
        "year": int(date[:4]) if date[:4].isdigit() else None,
        "poster": item.get("poster_path"), "backdrop": item.get("backdrop_path"),
        "overview": item.get("overview") or "",
        "lang": item.get("original_language") or "",
        "genres": genres,
        "vote": item.get("vote_average") or 0.0, "votes": item.get("vote_count") or 0,
        "pop": item.get("popularity") or 0.0, "date": date,
    }


async def details(media_type, tmdb_id):
    return await get(f"/{media_type}/{tmdb_id}",
                     {"append_to_response": "keywords,credits,external_ids"}, ttl=30 * DAY)


async def recommendations(media_type, tmdb_id, pages=1):
    """TMDB's own "people who liked this also liked" list for one title."""
    out = []
    bodies = await asyncio.gather(*[
        get(f"/{media_type}/{tmdb_id}/recommendations", {"page": p}) for p in range(1, pages + 1)])
    for b in bodies:
        out += [compact(x, media_type) for x in b.get("results") or [] if x.get("id")]
    return out


async def discover(media_type, pages=1, **params):
    out = []
    bodies = await asyncio.gather(*[
        get(f"/discover/{media_type}", {**params, "page": p, "include_adult": "false"}, ttl=2 * DAY)
        for p in range(1, pages + 1)])
    for b in bodies:
        out += [compact(x, media_type) for x in b.get("results") or [] if x.get("id")]
    return out


async def search(query):
    b = await get("/search/multi", {"query": query, "include_adult": "false"}, ttl=DAY)
    return [compact(x) for x in b.get("results") or [] if x.get("media_type") in ("movie", "tv") and x.get("id")]


async def find_by_imdb(imdb_id):
    """Map an IMDb id to (media_type, tmdb_id); remembered permanently."""
    row = db.one("SELECT media_type, tmdb_id FROM idmap WHERE ext = ?", (imdb_id,))
    if row:
        return row["media_type"], row["tmdb_id"]
    b = await get(f"/find/{imdb_id}", {"external_source": "imdb_id"}, ttl=30 * DAY)
    for key, mt in (("movie_results", "movie"), ("tv_results", "tv")):
        if b.get(key):
            tid = b[key][0]["id"]
            db.run("INSERT OR REPLACE INTO idmap(ext, media_type, tmdb_id) VALUES(?,?,?)", (imdb_id, mt, tid))
            return mt, tid
    return None, None


async def imdb_id(media_type, tmdb_id):
    d = await details(media_type, tmdb_id)
    return (d.get("external_ids") or {}).get("imdb_id") or d.get("imdb_id")
