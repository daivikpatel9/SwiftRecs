"""Trailers as plain video, played by the page's own player.

TMDB only knows trailers as YouTube videos, and YouTube's embedded player shows its own buttons and takes seconds to
start. Here the server asks YouTube (with the yt-dlp library) where the video and sound files of a trailer are, and
passes them on to the browser as they are, so the page can play them in a plain <video>: nothing drawn over the
picture, and it starts at once.

This is optional. An admin can switch it off, it switches itself off when yt-dlp is not installed, and the page falls
back to YouTube's own player whenever a trailer cannot be had this way. YouTube's terms do not allow for it, which is
why the switch is there.
"""
import asyncio
import re
import time
from urllib.parse import parse_qs, urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from . import extras, settings

router = APIRouter()

KEY = re.compile(r"^[A-Za-z0-9_-]{11}$")
MAX_HEIGHT = 1080                # sharp across a full-width page; 720 looked soft there. Still a fraction of 4K's bytes
_found = {}                      # key -> (good until, {"video": {...}, "audio": {...}}); an empty dict: not to be had
_looking = {}                    # key -> the task looking it up, so two requests for one trailer share the work
_slots = asyncio.Semaphore(3)    # lookups at once: a row of posters asks for eight trailers together
_others = {}                     # key -> the title's other trailers, tried in turn when that one cannot be had
_client = None


def available():
    if not settings.flag("direct_trailers", True):
        return False
    try:
        import yt_dlp  # noqa: F401
        return True
    except ImportError:
        return False


def _extract(key):
    """Where a trailer's files are. Runs in a thread: yt-dlp is not asynchronous."""
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True, "socket_timeout": 15, "retries": 1}
    with yt_dlp.YoutubeDL(opts) as y:
        info = y.extract_info("https://www.youtube.com/watch?v=" + key, download=False)
    files = [f for f in info.get("formats") or [] if f.get("protocol") == "https" and f.get("url")]
    silent = lambda f: f.get("acodec") in (None, "none")                                        # noqa: E731
    # H.264 in MP4: the one kind every browser plays. The best up to MAX_HEIGHT, else the smallest there is.
    vids = sorted((f for f in files if f.get("ext") == "mp4" and str(f.get("vcodec") or "").startswith("avc1") and silent(f) and f.get("height")),
                  key=lambda f: f["height"])
    auds = sorted((f for f in files if f.get("ext") == "m4a" and f.get("vcodec") in (None, "none") and "drc" not in str(f.get("format_id"))),
                  key=lambda f: f.get("abr") or 0)
    if not vids:
        return {}
    video = ([f for f in vids if f["height"] <= MAX_HEIGHT] or vids[:1])[-1]
    pick = lambda f, mime: {"url": f["url"], "headers": dict(f.get("http_headers") or {}), "mime": mime}   # noqa: E731
    out = {"video": pick(video, "video/mp4")}
    if auds:
        out["audio"] = pick(auds[-1], "audio/mp4")
    return out


async def _look(key):
    async with _slots:
        try:
            found = await asyncio.wait_for(asyncio.to_thread(_extract, key), 40)
        except Exception as e:      # yt-dlp raises many kinds; whatever went wrong, the page uses YouTube's player
            print(f"[trailers] {key}: {type(e).__name__}: {str(e)[:160]}", flush=True)
            found = {}
    until = time.time() + 600       # a failure is asked about again after ten minutes
    if found:
        # The addresses say when they stop working (about six hours); stop using them a little before.
        expire = (parse_qs(urlparse(found["video"]["url"]).query).get("expire") or ["0"])[0]
        until = (int(expire) if expire.isdigit() else time.time() + 3 * 3600) - 600
    _found[key] = (until, found)
    if len(_found) > 400:
        for k in sorted(_found, key=lambda k: _found[k][0])[:100]:
            _found.pop(k, None)
    return found


async def resolve(key):
    hit = _found.get(key)
    if hit and hit[0] > time.time():
        return hit[1]
    task = _looking.get(key)
    if not task:
        task = _looking[key] = asyncio.ensure_future(_look(key))
        task.add_done_callback(lambda _t: _looking.pop(key, None))
    return await asyncio.shield(task)


def stand_ins(key, others):
    if len(_others) > 3000:
        _others.clear()
    _others[key] = [k for k in others if KEY.match(k)][:4]


async def resolve_any(key):
    """The trailer's files, or those of the title's next trailer when this one has gone from YouTube."""
    found = await resolve(key)
    for other in ([] if found else _others.get(key, [])):
        found = await resolve(other)
        if found:
            break
    return found


def prepare(key):
    """Start looking a trailer up without waiting: called when a page that will show it is being built."""
    if key and KEY.match(key) and available() and not (_found.get(key) and _found[key][0] > time.time()) and key not in _looking:
        task = _looking[key] = asyncio.ensure_future(_look(key))
        task.add_done_callback(lambda _t: _looking.pop(key, None))


@router.get("/api/trailer/{key}/{kind}")
async def stream(key: str, kind: str, request: Request, me=Depends(extras.current)):
    """A trailer's video or sound, passed on from YouTube. Honours Range, so the browser can seek and loop."""
    global _client
    if not KEY.match(key) or kind not in ("video", "audio") or not available():
        raise HTTPException(404)
    if _client is None:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(20, read=40), follow_redirects=True)
    for attempt in (0, 1):
        src = (await resolve_any(key)).get(kind)
        if not src:
            raise HTTPException(404, "This trailer is not available as a plain video")
        headers = dict(src["headers"])
        if request.headers.get("range"):
            headers["Range"] = request.headers["range"]
        try:
            r = await _client.send(_client.build_request("GET", src["url"], headers=headers), stream=True)
        except httpx.HTTPError:
            raise HTTPException(502, "Could not reach the trailer")
        if r.status_code in (403, 410) and attempt == 0:      # the address went stale: look it up again, once
            await r.aclose()
            for k in [key, *_others.get(key, [])]:
                _found.pop(k, None)
            continue
        break
    if r.status_code >= 400:
        await r.aclose()
        raise HTTPException(502, "The trailer could not be read")

    async def body():
        try:
            async for chunk in r.aiter_raw():
                yield chunk
        finally:
            await r.aclose()

    out = {k: r.headers[k] for k in ("content-range", "content-length", "accept-ranges") if k in r.headers}
    out["Cache-Control"] = "private, max-age=3600"
    return StreamingResponse(body(), status_code=r.status_code, media_type=src["mime"], headers=out)
