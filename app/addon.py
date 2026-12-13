"""A person's picks and watchlist as catalogs, in the add-on format Stremio started and Remux and others read.

Each person can switch on one private link. Whoever has the link can read that person's three lists and nothing else,
so the link is the key: it can be replaced (the old one stops working) or switched off. SwiftRecs only answers
requests here; it never adds itself to Remux or any other app. The person pastes the link there themself.
"""
import asyncio
import re
import secrets
import time

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from . import config, db, engine, extras, tmdb

router = APIRouter()

TYPES = {"movie": "movie", "series": "tv"}          # the add-on format's name for a type -> ours
CATALOGS = [("movie", "swiftrecs-top", "top-movies", "SwiftRecs: top film picks"),
            ("series", "swiftrecs-top", "top-tv", "SwiftRecs: top series picks"),
            ("movie", "swiftrecs-watchlist", None, "SwiftRecs: film watchlist"),
            ("series", "swiftrecs-watchlist", None, "SwiftRecs: series watchlist")]
OPEN = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "*"}     # the format requires any app to be able to read it


def _feed(user_id):
    return db.one("SELECT token FROM addon_feeds WHERE user_id=?", (user_id,))


def _state(request, user_id):
    row = _feed(user_id)
    base = str(request.base_url).rstrip("/")
    return {"enabled": bool(row), "url": f"{base}/addon/{row['token']}/manifest.json" if row else "",
            "catalogs": [c[3] for c in CATALOGS]}


@router.get("/api/addon")
async def addon_state(request: Request, me=Depends(extras.current)):
    return _state(request, me["user_id"])


@router.post("/api/addon")
async def addon_set(request: Request, body: dict = Body(...), me=Depends(extras.current)):
    """`enabled` switches the link on or off. `renew` replaces it with a new one, so the old one stops working."""
    uid = me["user_id"]
    renew = extras.as_bool(body.get("renew", False), "renew")
    on = extras.as_bool(body["enabled"], "enabled") if "enabled" in body else bool(_feed(uid))
    if not on:
        db.run("DELETE FROM addon_feeds WHERE user_id=?", (uid,))
    elif renew or not _feed(uid):
        db.run("INSERT OR REPLACE INTO addon_feeds(user_id, token, created) VALUES(?,?,?)",
               (uid, secrets.token_urlsafe(24), time.time()))
    return {"ok": True, **_state(request, uid)}


def _owner(token):
    row = db.one("SELECT f.user_id FROM addon_feeds f JOIN users u ON u.id = f.user_id WHERE f.token=?", (token,)) \
        if 16 <= len(token) <= 64 else None
    if not row:
        raise HTTPException(404, "Unknown catalog link", headers=OPEN)
    return row["user_id"]


@router.options("/addon/{path:path}")
async def addon_preflight(path: str):
    return Response(status_code=204, headers={**OPEN, "Access-Control-Allow-Methods": "GET, OPTIONS"})


@router.get("/addon/{token}/manifest.json")
async def manifest(token: str):
    _owner(token)
    return JSONResponse({
        "id": "org.swiftrecs.catalogs", "version": config.VERSION, "name": "SwiftRecs",
        "description": "Your SwiftRecs picks and watchlist as catalogs.",
        "resources": ["catalog"], "types": list(TYPES), "idPrefixes": ["tt"],
        "catalogs": [{"type": t, "id": cid, "name": name} for t, cid, _, name in CATALOGS],
        "behaviorHints": {"configurable": False, "configurationRequired": False}}, headers=OPEN)


async def _metas(kind, items):
    """Cards in the add-on format. Apps look titles up by IMDb id, so a title without one is left out."""
    items = items[:100]
    ids = await asyncio.gather(*(tmdb.imdb_id(it["type"], it["id"]) for it in items))
    out, seen = [], set()
    for it, imdb in zip(items, ids):
        if not imdb or not str(imdb).startswith("tt") or imdb in seen:
            continue
        seen.add(imdb)
        m = {"id": imdb, "type": kind, "name": it.get("title") or "", "description": it.get("overview") or ""}
        if it.get("poster"):
            m["poster"] = tmdb.IMG + "w500" + it["poster"]
        if it.get("backdrop"):
            m["background"] = tmdb.IMG + "w1280" + it["backdrop"]
        if it.get("year"):
            m["releaseInfo"] = str(it["year"])
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(it.get("date") or "")[:10]):
            m["released"] = f"{str(it['date'])[:10]}T00:00:00.000Z"
        if it.get("vote"):
            m["imdbRating"] = f"{it['vote']:.1f}"
        out.append(m)
    return out


@router.get("/addon/{token}/catalog/{kind}/{name}.json")
@router.get("/addon/{token}/catalog/{kind}/{name}/{more}.json")
async def catalog(token: str, kind: str, name: str, more: str = ""):
    uid = _owner(token)
    found = next((c for c in CATALOGS if c[0] == kind and c[1] == name), None)
    if not found:
        raise HTTPException(404, "Unknown catalog", headers=OPEN)
    if more and not more.startswith("skip=0"):
        return JSONResponse({"metas": []}, headers=OPEN)       # one page holds the whole list; a search has no answer
    if found[2]:
        rows = (await engine.build(uid)).get("rows") or []
        items = next((r["items"] for r in rows if r["id"] == found[2]), [])
    else:
        items = [it for it in (await extras.watchlist({"user_id": uid}))["items"]
                 if it["type"] == TYPES[kind] and it.get("state") != "Watched"]
    return JSONResponse({"metas": await _metas(kind, items)}, headers=OPEN)
