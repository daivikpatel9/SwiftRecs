"""Remux client (Jellyfin-compatible API).

Read-only apart from: logging in, opening a searched title (Remux then stores
that title's metadata, exactly as when a person opens a search result), and
sending playback commands (play, pause, seek, volume) to a device. It never touches catalogs, addons,
collections or settings. Stream labels are read with /remux/streams/{id}, which
only reads what Remux has stored and never refreshes anything.
"""
import asyncio
import secrets

import httpx

from . import db, settings

_client = httpx.AsyncClient(timeout=60)


class RemuxError(Exception):
    pass


def _auth(token=None, device_id="swiftrecs-server"):
    # Remux ignores other token headers if an Authorization header is present,
    # so the token always travels inside this one header.
    for v in (token, device_id):
        if v and any(ch in str(v) for ch in '"\r\n'):
            raise RemuxError("Invalid character in Remux credential")
    h = f'MediaBrowser Client="SwiftRecs", Device="SwiftRecs", DeviceId="{device_id}", Version="0.1"'
    if token:
        h += f', Token="{token}"'
    return {"Authorization": h}


async def call(method, path, token=None, params=None, json=None, timeout=60, device_id="swiftrecs-server"):
    try:
        r = await _client.request(method, settings.get("remux_url") + path, params=params, json=json,
                                  headers=_auth(token, device_id), timeout=timeout)
    except httpx.HTTPError as e:
        raise RemuxError(f"Cannot reach Remux: {type(e).__name__}") from e
    if r.status_code >= 400:
        return r.status_code, None
    try:
        return r.status_code, (r.json() if r.content else None)
    except ValueError:
        return r.status_code, None


async def login(username, password):
    """Sign in with Remux credentials. The password is used once and never stored."""
    # A fresh device id for every sign-in. Remux issues one token per device and replaces it when the same device
    # signs in again, so a shared id would sign a person out of their other browsers and phones.
    device_id = "swiftrecs-" + secrets.token_hex(8)
    status, body = await call("POST", "/Users/AuthenticateByName", json={"Username": username, "Pw": password},
                              device_id=device_id)
    if status != 200 or not body or not body.get("AccessToken"):
        return None
    u = body["User"]
    return {"token": body["AccessToken"], "id": db.canon_uid(u["Id"]), "name": u["Name"],
            "is_admin": bool((u.get("Policy") or {}).get("IsAdministrator"))}


async def logout(token):
    await call("POST", "/Sessions/Logout", token)


async def users():
    _, body = await call("GET", "/Users", settings.get("remux_api_key"))
    return [{**u, "Id": db.canon_uid(u.get("Id"))} for u in (body or []) if isinstance(u, dict)]


async def items(user_id, token=None, **params):
    """Page through /Items for one user (admin key lets us read any user's state)."""
    out, start = [], 0
    pages = 0
    base = {"userId": user_id, "Recursive": "true", "Fields": "ProviderIds", "Limit": 500, **params}
    while True:
        status, body = await call("GET", "/Items", token or settings.get("remux_api_key"), {**base, "StartIndex": start})
        if status != 200 or not isinstance(body, dict):
            raise RemuxError(f"Remux did not list the items (status {status})")
        batch = body.get("Items") or []
        out += batch
        start += len(batch)
        pages += 1
        total = body.get("TotalRecordCount")
        if len(batch) < 500 or pages >= 200 or (isinstance(total, int) and start >= total):
            return out


async def find_stored(token, kind, tmdb_id=None, imdb_id=None):
    ids = ",".join(x for x in (f"Tmdb.{tmdb_id}" if tmdb_id else "", f"Imdb.{imdb_id}" if imdb_id else "") if x)
    if not ids:
        return None
    _, body = await call("GET", "/Items", token, {"AnyProviderIdEquals": ids, "Recursive": "true",
                                                  "IncludeItemTypes": kind, "Fields": "ProviderIds", "Limit": 5})
    found = (body or {}).get("Items") or []
    return found[0]["Id"] if found else None


async def resolve(token, media_type, tmdb_id, imdb_id, title, year):
    """Turn a TMDB title into a playable Remux item id, even if it is in no library.

    1. If Remux already knows the title, use that id.
    2. Otherwise search Remux by name, pick the result whose TMDB/IMDb id matches,
       and open it once - Remux then stores it and the id becomes permanent.
    """
    kind = "Movie" if media_type == "movie" else "Series"
    stored = await find_stored(token, kind, tmdb_id, imdb_id)
    if stored:
        return stored
    _, body = await call("GET", "/Items", token, {"SearchTerm": title, "IncludeItemTypes": kind,
                                                  "Recursive": "true", "Fields": "ProviderIds", "Limit": 30})
    results = (body or {}).get("Items") or []

    def matches(it):
        p = it.get("ProviderIds") or {}
        return (str(p.get("Tmdb")) == str(tmdb_id)) or (imdb_id and p.get("Imdb") == imdb_id)

    hit = next((it for it in results if matches(it)), None)
    if not hit:  # last resort: exact name and year, only when the result carries no conflicting id
        hit = next((it for it in results if (it.get("Name") or "").lower() == title.lower()
                    and it.get("ProductionYear") == year and not (it.get("ProviderIds") or {}).get("Tmdb")
                    and not (imdb_id and (it.get("ProviderIds") or {}).get("Imdb"))), None)
    if not hit:
        return None
    status, item = await call("GET", f"/Items/{hit['Id']}", token, timeout=120)
    if status != 200 or not item:
        return None
    return item["Id"]


async def stored_streams(item_id, token=None):
    """The stream labels Remux has already stored for an item, read from its database.

    Read-only: unlike /Items/{id} or PlaybackInfo, this never refreshes streams or calls addons.
    Returns [] when Remux has none yet (404 or empty)."""
    status, body = await call("GET", f"/remux/streams/{item_id}", token or settings.get("remux_api_key"), timeout=20)
    if status != 200 or not isinstance(body, dict):
        return []
    return [s for s in body.get("Streams") or [] if isinstance(s, dict)]


async def first_episode(token, user_id, series_id):
    """Episode to start a series on: the next unwatched one, else the first."""
    _, body = await call("GET", "/Shows/NextUp", token, {"seriesId": series_id, "userId": user_id, "Limit": 1})
    nxt = (body or {}).get("Items") or []
    if nxt:
        return nxt[0]["Id"]
    _, body = await call("GET", f"/Shows/{series_id}/Episodes", token, {"userId": user_id, "Limit": 50})
    eps = [e for e in (body or {}).get("Items") or [] if (e.get("ParentIndexNumber") or 0) > 0]
    eps = eps or (body or {}).get("Items") or []
    for e in eps:
        if not (e.get("UserData") or {}).get("Played"):
            return e["Id"]
    return eps[0]["Id"] if eps else None


async def sessions(token):
    _, body = await call("GET", "/Sessions", token)
    return body or []


async def play_on(token, session_id, item_id, start_seconds=None, wait=12):
    """Send PlayNow, then watch the session to confirm the device really started.

    Remux answers "OK" even when the device is not listening, so the reply
    alone proves nothing. `start_seconds`, when given, starts that far in.
    """
    def look(listed):
        for s in listed:
            if s.get("Id") == session_id:
                return (str((s.get("NowPlayingItem") or {}).get("Id") or ""),
                        (s.get("PlayState") or {}).get("PositionTicks") or 0, s.get("LastActivityDate"))
        return ("", 0, None)

    def playing(listed):
        return look(listed)[0]

    def same(a, b):
        return a.replace("-", "").lower() == b.replace("-", "").lower()

    try:
        was, was_at, was_seen = look(await sessions(token))      # something may already be playing there
    except RemuxError:
        was, was_at, was_seen = "", 0, None
    params = {"ItemIds": item_id, "PlayCommand": "PlayNow"}
    if start_seconds:
        params["StartPositionTicks"] = int(start_seconds * 10_000_000)
    status, _ = await call("POST", f"/Sessions/{session_id}/Playing", token, params=params)
    if status not in (200, 204):
        return {"sent": False, "confirmed": False, "status": status}
    other = 0
    for _ in range(wait * 2):                     # `wait` seconds for the device to show it started
        await asyncio.sleep(0.5)
        try:
            now, at, seen = look(await sessions(token))
        except RemuxError:
            return {"sent": True, "confirmed": False}
        # Confirmed when the device shows this title and has reported since the command (the same title, untouched,
        # may be a leftover of an app that is no longer listening).
        if now and same(now, str(item_id)) and (not same(now, was) or seen != was_seen or at != was_at):
            return {"sent": True, "confirmed": True}
        # Something else started. That may be this title under another id (a series opens on an episode) or the
        # wrong title: give the right one a few seconds to take over, then report it as started, and say so.
        if now and not same(now, was):
            other += 1
            if other >= 8:
                break
    return {"sent": True, "confirmed": bool(other), "other": bool(other)}


async def resume_seconds(token, user_id, item_id):
    """Where this person stopped watching an item, in seconds, or None when there is nothing to resume (not
    started, barely started, or as good as finished). Read-only."""
    try:
        # Asked this way round on purpose: /Users/{id}/Items/{id} answers 0 when called with the server key.
        _, body = await call("GET", f"/Items/{item_id}", token, {"userId": user_id}, timeout=10)
    except RemuxError:
        return None
    data = (body or {}).get("UserData") or {}
    at = (data.get("PlaybackPositionTicks") or 0) / 1e7
    length = ((body or {}).get("RunTimeTicks") or 0) / 1e7
    if at < 15 or (length and at >= length * 0.97):
        return None
    return max(0, at - 5)


async def episode_id(token, user_id, series_id, season, episode):
    """Remux id of one specific episode, or None if Remux does not have it."""
    _, body = await call("GET", f"/Shows/{series_id}/Episodes", token, {"userId": user_id, "season": season, "Limit": 200})
    for e in (body or {}).get("Items") or []:
        if e.get("ParentIndexNumber") == season and e.get("IndexNumber") == episode:
            return e["Id"]
    return None


_server_id = None   # (remux_url, id): changing the Remux address invalidates it


async def server_id():
    """The Remux server's own id (clients such as Moonfin use it to pick the right saved server)."""
    global _server_id
    url = settings.get("remux_url")
    if not _server_id or _server_id[0] != url or not _server_id[1]:
        _, body = await call("GET", "/System/Info/Public")
        _server_id = (url, (body or {}).get("Id"))
    return _server_id[1]
