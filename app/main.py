"""Web server: sign-in with Remux credentials, taste profile, recommendations, remote play."""
import asyncio
import json
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

import httpx

from . import addon, audio, backup, config, db, engine, extras, importers, party, remux, settings, sync, tmdb, trailers, tv

STATIC = Path(__file__).parent / "static"
COOKIE = "swiftrecs_session"


@asynccontextmanager
async def lifespan(app):
    tasks = [asyncio.create_task(sync.loop()), asyncio.create_task(audio.loop())]
    yield
    for task in tasks:
        task.cancel()
    await tv.close_all()


def _make_app():
    """FastAPI's built-in OpenTelemetry reporting is switched off: nothing here uses it, and when the installed
    opentelemetry-api did not match (0.5.0's image), it failed every request, pages and health check included."""
    kw = dict(title=config.APP_NAME, lifespan=lifespan, docs_url=None, redoc_url=None)
    try:
        return FastAPI(**kw, telemetry={"tracing": False, "metrics": False, "logs": False})
    except TypeError:   # a FastAPI from before it had telemetry
        return FastAPI(**kw)


app = _make_app()


@app.middleware("http")
async def fresh_pages(request: Request, call_next):
    """Make browsers re-check the page files, so an updated container never shows a stale interface."""
    response = await call_next(request)
    if not request.url.path.startswith(("/api", "/webhook")):
        response.headers["Cache-Control"] = "no-cache"
    return response


def current(request: Request):
    sid = request.cookies.get(COOKIE)
    row = db.one("SELECT s.sid, s.user_id, s.remux_token, u.name, u.is_admin, u.app_admin, u.onboarded, u.langs, u.groups, u.dub, u.prefs "
                 "FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.sid = ?", (sid,)) if sid else None
    if not row:
        raise HTTPException(401, "Not signed in")
    return row


key_of = extras.key_of   # checked (media_type, tmdb_id) from a request body


# ---------------------------------------------------------------- session
@app.get("/api/config")
async def app_config():
    return {"name": config.APP_NAME, "languages": engine.LANG_NAMES, "configured": settings.configured(), "buttons": settings.buttons(), "ratings": settings.ratings(), "look": settings.look(), "direct_trailers": trailers.available(),
            "rt": bool(settings.get("mdblist_api_key")), "scores": bool(settings.get("mdblist_api_key") or settings.get("omdb_api_key"))}


def _optional_user(request: Request):
    try:
        return current(request)
    except HTTPException:
        return None


@app.get("/api/settings")
async def get_settings(me=Depends(current)):
    if not me["app_admin"]:
        raise HTTPException(403, "Only a SwiftRecs admin can view settings")
    return {"remux_url": settings.get("remux_url"), "remux_external_url": settings.get("remux_external_url"),
            "has_remux_api_key": bool(settings.get("remux_api_key")), "has_tmdb_api_key": bool(settings.get("tmdb_api_key")),
            "has_omdb_api_key": bool(settings.get("omdb_api_key"))}


@app.post("/api/setup")
async def setup(request: Request, body: dict = Body(...)):
    """First-run connection setup. Open until configured; afterwards only for Remux administrators."""
    me = _optional_user(request)
    if settings.configured() and not (me and me["app_admin"]):
        raise HTTPException(403, "Only a SwiftRecs admin can change settings")
    url = str(body.get("remux_url") or "").strip().rstrip("/")
    if url and not url.startswith(("http://", "https://")):
        url = "http://" + url
    key = str(body.get("remux_api_key") or "").strip()
    if not key and url == settings.get("remux_url"):
        key = settings.get("remux_api_key")      # the saved key is only ever sent to the address it was saved for
    tm = str(body.get("tmdb_api_key") or "").strip() or settings.get("tmdb_api_key")
    if not (url and key and tm):
        raise HTTPException(400, "Remux address, Remux API key and TMDB key are all needed")
    auth = f'MediaBrowser Client="SwiftRecs", Device="SwiftRecs", DeviceId="swiftrecs-setup", Version="0.1", Token="{key}"'
    async with httpx.AsyncClient(timeout=15) as c:
        try:
            r = await c.get(url + "/Users", headers={"Authorization": auth})
        except httpx.HTTPError:
            raise HTTPException(400, "Could not reach Remux at that address")
        if r.status_code != 200:
            raise HTTPException(400, "Remux rejected the API key. Create one in the Remux dashboard under API keys.")
        try:
            t = await c.get("https://api.themoviedb.org/3/configuration", params={"api_key": tm})
        except httpx.HTTPError:
            raise HTTPException(400, "Could not reach TMDB to check the key")
        if t.status_code != 200:
            raise HTTPException(400, "TMDB rejected the key. Use the v3 API key from your TMDB account settings.")
        omdb = str(body.get("omdb_api_key") or "").strip()
        if omdb:   # optional: only checked when one is entered
            try:
                o = await c.get("https://www.omdbapi.com/", params={"i": "tt0111161", "apikey": omdb})
            except httpx.HTTPError:
                raise HTTPException(400, "Could not reach OMDb to check the key")
            if o.status_code != 200 or o.json().get("Response") != "True":
                raise HTTPException(400, "OMDb rejected the key. Check it, or leave the field blank.")
    if omdb:
        settings.put({"omdb_api_key": omdb})
    settings.put({"remux_url": url, "remux_api_key": key, "tmdb_api_key": tm,
                  "remux_external_url": str(body.get("remux_external_url") or "").strip()})
    asyncio.create_task(sync.sync_all())
    return {"ok": True, "users": len(r.json())}


@app.post("/api/login")
async def login(response: Response, body: dict = Body(...)):
    try:
        u = await remux.login(str(body.get("username") or ""), str(body.get("password") or ""))
    except remux.RemuxError as e:
        raise HTTPException(502, str(e))
    if not u:
        raise HTTPException(401, "Wrong username or password")
    db.run("INSERT INTO users(id, name, is_admin) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name, "
           "is_admin=excluded.is_admin", (u["id"], u["name"], int(u["is_admin"])))
    # The first person to sign in becomes the SwiftRecs admin. Others are added from the admin panel.
    if not db.one("SELECT 1 FROM users WHERE app_admin=1"):
        db.run("UPDATE users SET app_admin=1 WHERE id=?", (u["id"],))
    # Other browsers and devices this person is signed in on stay signed in; only very old sessions are tidied up.
    db.run("DELETE FROM sessions WHERE created < ?", (time.time() - 400 * 86400,))
    sid = secrets.token_urlsafe(32)
    db.run("INSERT INTO sessions(sid, user_id, remux_token, created) VALUES(?,?,?,?)", (sid, u["id"], u["token"], time.time()))
    response.set_cookie(COOKIE, sid, httponly=True, samesite="lax", max_age=365 * 86400)
    return {"ok": True}


@app.post("/api/logout")
async def logout(response: Response, me=Depends(current)):
    db.run("DELETE FROM sessions WHERE sid=?", (me["sid"],))   # this browser only
    try:
        await remux.logout(me["remux_token"])
    except remux.RemuxError:
        pass
    response.delete_cookie(COOKIE)
    return {"ok": True}


@app.get("/api/me")
async def me_(me=Depends(current)):
    n = db.one("SELECT COUNT(*) c FROM signals WHERE user_id=?", (me["user_id"],))["c"]
    return {"id": me["user_id"], "name": me["name"], "is_admin": bool(me["app_admin"]), "onboarded": bool(me["onboarded"]),
            "langs": json.loads(me["langs"] or "{}"), "groups": json.loads(me["groups"] or "[]"), "dub": (lambda d: {"enabled": bool(d), "langs": d})(audio.dub_langs(me["dub"], me["langs"])), "signals": n,
            "ratings": extras.own_ratings(me["user_id"]), "look": extras.own_look(me["user_id"])}


# ---------------------------------------------------------------- taste profile
@app.post("/api/profile/languages")
async def set_languages(body: dict = Body(...), me=Depends(current)):
    raw = body.get("langs") or {}
    if not isinstance(raw, dict) or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 100
                                            for v in raw.values()):
        raise HTTPException(400, "Bad languages")
    langs = {k: float(v) for k, v in raw.items() if k in engine.LANG_NAMES and float(v) > 0}
    db.run("UPDATE users SET langs=? WHERE id=?", (json.dumps(langs), me["user_id"]))
    db.bump(me["user_id"])
    return {"ok": True}


@app.get("/api/onboarding/groups")
async def onboarding_groups(me=Depends(current)):
    langs = list(json.loads(me["langs"] or "{}"))
    return {"groups": await engine.group_previews(langs)}


@app.post("/api/profile/groups")
async def set_groups(body: dict = Body(...), me=Depends(current)):
    groups = [g for g in dict.fromkeys(extras.as_str_list(body.get("groups"), "taste groups")) if g in engine.GROUP_BY_KEY]
    db.run("UPDATE users SET groups=? WHERE id=?", (json.dumps(groups), me["user_id"]))
    db.bump(me["user_id"])
    return {"ok": True}


@app.get("/api/onboarding/titles")
async def onboarding_titles(me=Depends(current)):
    rated = db.q("SELECT media_type, tmdb_id, weight, ts FROM signals WHERE user_id=? ORDER BY ts", (me["user_id"],))
    liked = [(r["media_type"], r["tmdb_id"]) for r in rated if r["weight"] >= 0.55]
    exclude = [(r["media_type"], r["tmdb_id"]) for r in rated]
    langs = sorted(json.loads(me["langs"] or "{}").items(), key=lambda x: -x[1])
    items = await engine.onboarding_titles([l for l, _ in langs], json.loads(me["groups"] or "[]"), liked, exclude)
    return {"items": items, "rated": len([r for r in rated])}


@app.post("/api/rate")
async def rate(body: dict = Body(...), me=Depends(current)):
    """value: love | like | ok | no | clear.  source: onboard (taste setup) or thumb (feedback on a recommendation)."""
    mt, tid = key_of(body)
    source = "thumb" if body.get("source") == "thumb" else "onboard"
    value = body.get("value")
    if not isinstance(value, str):
        raise HTTPException(400, "Bad value")
    # "ok" = seen it, no strong feeling either way. A "like" (0.75) outranks a plain watch (0.7, fading with age).
    weights = {"love": 1.0, "like": engine.LIKE, "ok": 0.1, "no": -0.8}
    if value in ("want", "unwant"):  # watchlist: something to get round to
        if value == "want":
            db.set_signal(me["user_id"], mt, tid, "want", 0.4)
        else:
            db.del_signal(me["user_id"], mt, tid, "want")
        db.bump(me["user_id"])
        return {"ok": True}
    if value == "no" or (value == "seen" and not extras.as_bool(body.get("keep_want", False), "keep_want")):
        # Watched, or not wanted after all: it has left the watchlist. A like does not take it off (a series half
        # watched and liked so far is still one to get back to).
        db.del_signal(me["user_id"], mt, tid, "want")
    if value in ("seen", "unseen"):  # "I have already watched this": hide it without calling it a favourite
        if value == "seen":
            db.set_signal(me["user_id"], mt, tid, "seen", 0.3)
        else:
            db.del_signal(me["user_id"], mt, tid, "seen")
        db.bump(me["user_id"])
        return {"ok": True}
    if value == "clear":
        db.del_signal(me["user_id"], mt, tid, "thumb")
        db.del_signal(me["user_id"], mt, tid, "onboard")
    elif value in weights:
        db.set_signal(me["user_id"], mt, tid, source, weights[value])
    else:
        raise HTTPException(400, "Bad value")
    db.bump(me["user_id"])
    return {"ok": True}


@app.post("/api/aspects")
async def aspects(body: dict = Body(...), me=Depends(current)):
    """Which parts of a title the person liked or did not: `type`, `id`, `aspect` (story, cast, style, genre or
    language, or how it felt: pace, tone, tension, humour, emotion, complexity or violence) and `value` (1 liked,
    -1 did not, 0 clears it). Picks then carry forward only the parts they liked."""
    mt, tid = key_of(body)
    aspect, value = body.get("aspect"), body.get("value")
    if (aspect not in engine.ASPECTS and aspect not in engine.FEEL_KEYS) or isinstance(value, bool) or value not in (1, -1, 0):
        raise HTTPException(400, "Bad aspect or value")
    if value:
        db.run("INSERT OR REPLACE INTO aspects(user_id, media_type, tmdb_id, aspect, value, ts) VALUES(?,?,?,?,?,?)",
               (me["user_id"], mt, tid, aspect, value, time.time()))
    else:
        db.run("DELETE FROM aspects WHERE user_id=? AND media_type=? AND tmdb_id=? AND aspect=?", (me["user_id"], mt, tid, aspect))
    db.bump(me["user_id"])
    return {"ok": True}


@app.post("/api/onboarding/done")
async def onboarding_done(me=Depends(current)):
    db.run("UPDATE users SET onboarded=1 WHERE id=?", (me["user_id"],))
    return {"ok": True}


@app.get("/api/profile")
async def profile(me=Depends(current)):
    rec = await engine.build(me["user_id"])
    rows = db.q("SELECT media_type, tmdb_id, source, weight, detail FROM signals WHERE user_id=? ORDER BY ts DESC LIMIT 300",
                (me["user_id"],))
    dets = await asyncio.gather(*[tmdb.details(r["media_type"], r["tmdb_id"]) for r in rows])
    titles = [{**tmdb.compact(d, r["media_type"]), "source": r["source"], "weight": r["weight"], "detail": r["detail"]}
              for r, d in zip(rows, dets) if d.get("id")]
    return {"profile": rec["profile"], "titles": titles, "langs": json.loads(me["langs"] or "{}"),
            "groups": json.loads(me["groups"] or "[]"), "all_groups": [{"key": g["key"], "label": g["label"]} for g in engine.GROUPS]}


# ---------------------------------------------------------------- recommendations
@app.get("/api/recs")
async def recs(refresh: int = 0, me=Depends(current)):
    result = await engine.build(me["user_id"], force=bool(refresh))
    return {k: v for k, v in result.items() if k != "model"}


@app.get("/api/search")
async def search(q: str, me=Depends(current)):
    return {"items": [i for i in await tmdb.search(q.strip()) if i["poster"]][:24] if q.strip() else []}


@app.get("/api/title/{media_type}/{tmdb_id}")
async def title(media_type: str, tmdb_id: int, me=Depends(current)):
    if media_type not in ("movie", "tv") or not 0 < tmdb_id <= extras.MAX_ID:
        raise HTTPException(404)
    d = await tmdb.details(media_type, tmdb_id)
    if not d.get("id"):
        raise HTTPException(404)
    c = tmdb.compact(d, media_type)
    crew = (d.get("credits") or {}).get("crew") or []
    mine = db.q("SELECT source, weight FROM signals WHERE user_id=? AND media_type=? AND tmdb_id=?",
                (me["user_id"], media_type, tmdb_id))
    feel, feel_est = engine.feel_of(media_type, tmdb_id)
    c.update({
        # How the title feels, for the "Which parts?" panel: the word for where it sits on each scale.
        "feel": [{"key": key, "label": label, "word": words[min(2, int(feel[key] * 3))]}
                 for key, label, words in engine.FEEL_PARTS if key in feel],
        "feel_estimated": feel_est,
        "feel_tags": engine.feel_tags(media_type, tmdb_id),
        "genre_names": [g["name"] for g in d.get("genres") or []],
        "runtime": d.get("runtime") or (d.get("episode_run_time") or [None])[0],
        "seasons": d.get("number_of_seasons"),
        "cast": [p["name"] for p in ((d.get("credits") or {}).get("cast") or [])[:6]],
        "directors": [p["name"] for p in crew if p.get("job") == "Director"][:2] or [p["name"] for p in d.get("created_by") or []][:2],
        "tagline": d.get("tagline") or "",
        "mine": {r["source"]: r["weight"] for r in mine},
        "aspects": {r["aspect"]: r["value"] for r in db.q(
            "SELECT aspect, value FROM aspects WHERE user_id=? AND media_type=? AND tmdb_id=?", (me["user_id"], media_type, tmdb_id))},
    })
    return c


# ---------------------------------------------------------------- playback
async def _resolve(me, media_type, tmdb_id):
    d = await tmdb.details(media_type, tmdb_id)
    if not d.get("id"):
        raise HTTPException(404, "Unknown title")
    c = tmdb.compact(d, media_type)
    imdb = (d.get("external_ids") or {}).get("imdb_id") or d.get("imdb_id")
    try:
        item_id = await remux.resolve(me["remux_token"], media_type, tmdb_id, imdb, c["title"], c["year"])
        if not item_id:  # regional titles are often listed under their original name
            alt = d.get("original_title") or d.get("original_name")
            if alt and alt != c["title"]:
                item_id = await remux.resolve(me["remux_token"], media_type, tmdb_id, imdb, alt, c["year"])
    except remux.RemuxError as e:
        raise HTTPException(502, str(e))
    if not item_id:
        raise HTTPException(404, "Remux could not find this title through its metadata sources")
    # Remember which Remux item this is, and once Remux has looked up its streams, read their labels (read-only) to
    # learn which audio languages it has. In the background: this never delays opening or playing the title.
    audio.remember_remux_id(item_id, media_type, tmdb_id)
    asyncio.create_task(audio.learn_later(media_type, tmdb_id, me["remux_token"], item_id))
    return item_id


async def _play_id(me, mt, tid, item_id):
    """What to actually start: the film itself, or for a series the episode this person is up to."""
    if mt != "tv":
        return item_id
    # If they told us which episode they are up to, start on the one after it; otherwise Remux decides.
    nxt = await extras.next_for(me["user_id"], tid)
    return (await remux.episode_id(me["remux_token"], me["user_id"], item_id, *nxt) if nxt else None) \
        or await remux.first_episode(me["remux_token"], me["user_id"], item_id) or item_id


def _same_user(session, me):
    """True when a Remux session belongs to the signed-in person (ids compared without dashes or case)."""
    norm = lambda v: str(v or "").replace("-", "").lower()
    return bool(norm(session.get("UserId"))) and norm(session.get("UserId")) == norm(me["user_id"])


@app.get("/api/devices")
async def devices(me=Depends(current)):
    try:
        sess = await remux.sessions(me["remux_token"])
    except remux.RemuxError as e:
        raise HTTPException(502, str(e))
    out = []
    for s in sess:
        if not s.get("SupportsRemoteControl") or (s.get("Client") or "") == "SwiftRecs":
            continue
        own = _same_user(s, me)
        # Everyone sees only their own devices. The one exception is the admin troubleshooting switch, which is off
        # unless an admin turns it on and switches itself off again after an hour.
        if not own and not extras.may_see_all_devices(me):
            continue
        out.append({"id": s["Id"], "device": s.get("DeviceName"), "client": s.get("Client"), "other": not own,
                    "user": s.get("UserName"), "playing": (s.get("NowPlayingItem") or {}).get("Name")})
    return {"devices": out}


@app.post("/api/resolve")
async def resolve(body: dict = Body(...), me=Depends(current)):
    """Make the title exist in Remux and return a link that opens it there."""
    mt, tid = key_of(body)
    item_id = await _resolve(me, mt, tid)
    # Moonfin (Android, iOS, desktop) registers moonfin:// links: "item" opens the title's page, "play" starts it.
    sid = await remux.server_id()
    q = f"id={item_id}" + (f"&serverId={sid}" if sid else "") + f"&userId={me['user_id']}"
    web = settings.get("remux_external_url")
    # Remux serves two web players: Jellyfin Web under /web and its own client under /remux.
    return {"item_id": item_id, "url": f"{web}/web/#/details?id={item_id}",
            "remux_url": f"{web}/remux/#/media/title/{mt}/{item_id}",
            "moonfin": f"moonfin://item?{q}", "moonfin_play": f"moonfin://play?{q}"}


@app.post("/api/play")
async def play(body: dict = Body(...), me=Depends(current)):
    mt, tid = key_of(body)
    from_start = extras.as_bool(body.get("from_start", False), "from_start")
    session_id = str(body.get("session_id") or "")
    if not session_id:
        raise HTTPException(400, "Choose a device")
    # Never trust the device id sent by the browser: it must be one of this person's own sessions.
    try:
        mine = [x for x in await remux.sessions(me["remux_token"]) if _same_user(x, me) or extras.may_see_all_devices(me)]
    except remux.RemuxError as e:
        raise HTTPException(502, str(e))
    if not any(x.get("Id") == session_id for x in mine):
        raise HTTPException(403, "That device is not signed in to your account")
    item_id = await _resolve(me, mt, tid)
    try:
        play_id = await _play_id(me, mt, tid, item_id)
        # Carry on from where this person stopped, as the player apps do themselves, unless they asked for the beginning.
        start = None if from_start else await remux.resume_seconds(me["remux_token"], me["user_id"], play_id)
        result = await remux.play_on(me["remux_token"], session_id, play_id, start_seconds=start)
    except remux.RemuxError as e:
        raise HTTPException(502, str(e))
    if not result["sent"]:
        raise HTTPException(403 if result.get("status") == 403 else 502, "Remux refused the play command")
    return {**result, "item_id": item_id}


# ---------------------------------------------------------------- webhook + pages
@app.post("/webhook/remux")
async def webhook(request: Request, secret: str = ""):
    if not secrets.compare_digest(secret.encode(), config.WEBHOOK_SECRET.encode()):
        raise HTTPException(403)
    try:
        payload = json.loads(await request.body())
    except ValueError:
        raise HTTPException(400)
    if not isinstance(payload, dict):
        raise HTTPException(400)
    sync.spawn(sync.on_webhook(payload))
    return {"ok": True}


@app.get("/api/health")
async def health():
    return {"ok": True}


app.include_router(extras.router)
app.include_router(importers.router)
app.include_router(backup.router)
app.include_router(tv.router)
app.include_router(addon.router)
app.include_router(trailers.router)
app.include_router(party.router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/{path:path}")
async def index(path: str):
    if path == "api" or path.startswith(("api/", "webhook/", "addon/")):
        raise HTTPException(404, "Not found")   # an unknown API address is a JSON 404, not the page
    return FileResponse(STATIC / "index.html")
