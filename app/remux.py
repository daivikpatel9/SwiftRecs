"""Remux client (Jellyfin-compatible API).

Read-only apart from: logging in, opening a searched title (Remux then stores
that title's metadata, exactly as when a person opens a search result), and
sending a play command to a device. It never touches catalogs, addons,
collections or settings. Stream labels are read with /remux/streams/{id}, which
only reads what Remux has stored and never refreshes anything.
"""
import asyncio
import secrets

import httpx

from . import settings

_client = httpx.AsyncClient(timeout=60)


class RemuxError(Exception):
    pass


def _auth(token=None, device_id="swiftrecs-server"):
    # Remux ignores other token headers if an Authorization header is present,
    # so the token always travels inside this one header.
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
    return {"token": body["AccessToken"], "id": u["Id"], "name": u["Name"],
            "is_admin": bool((u.get("Policy") or {}).get("IsAdministrator"))}


async def logout(token):
    await call("POST", "/Sessions/Logout", token)


async def users():
    _, body = await call("GET", "/Users", settings.get("remux_api_key"))
    return body or []


async def items(user_id, token=None, **params):
    """Page through /Items for one user (admin key lets us read any user's state)."""
    out, start = [], 0
    base = {"userId": user_id, "Recursive": "true", "Fields": "ProviderIds", "Limit": 500, **params}
    while True:
        _, body = await call("GET", "/Items", token or settings.get("remux_api_key"), {**base, "StartIndex": start})
        batch = (body or {}).get("Items") or []
        out += batch
        start += len(batch)
        if len(batch) < 500:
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


async def play_on(token, session_id, item_id):
    """Send PlayNow, then watch the session to confirm the device really started.

    Remux answers "OK" even when the device is not listening, so the reply
    alone proves nothing.
    """
    status, _ = await call("POST", f"/Sessions/{session_id}/Playing", token,
                           params={"ItemIds": item_id, "PlayCommand": "PlayNow"})
    if status not in (200, 204):
        return {"sent": False, "confirmed": False, "status": status}
    for _ in range(8):
        await asyncio.sleep(1.5)
        for s in await sessions(token):
            if s.get("Id") == session_id and s.get("NowPlayingItem"):
                return {"sent": True, "confirmed": True}
    return {"sent": True, "confirmed": False}


async def episode_id(token, user_id, series_id, season, episode):
    """Remux id of one specific episode, or None if Remux does not have it."""
    _, body = await call("GET", f"/Shows/{series_id}/Episodes", token, {"userId": user_id, "season": season, "Limit": 200})
    for e in (body or {}).get("Items") or []:
        if e.get("ParentIndexNumber") == season and e.get("IndexNumber") == episode:
            return e["Id"]
    return None


_server_id = None


async def server_id():
    """The Remux server's own id (clients such as Moonfin use it to pick the right saved server)."""
    global _server_id
    if not _server_id:
        _, body = await call("GET", "/System/Info/Public")
        _server_id = (body or {}).get("Id")
    return _server_id
