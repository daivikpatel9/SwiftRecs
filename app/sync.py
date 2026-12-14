"""Pull each user's watch state from Remux and turn it into taste signals.

Runs on a timer for every Remux user, so recommendations are ready the first
time someone signs in. An optional Remux webhook makes updates immediate and
feeds the per-play log (rewatches), which Remux itself does not keep.
"""
import asyncio
import json
import time
from datetime import datetime

from . import config, db, remux, settings, tmdb

SYNCED_SOURCES = ("watch", "abandon", "progress", "favorite", "favorite_unseen", "rating", "watchlist", "rewatch")
_locks = {}


def _ts_or_none(value):
    if value is None or value == "":
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError):
        return None


def _ts(value):
    parsed = _ts_or_none(value)
    return parsed if parsed is not None else time.time()


def _remux_movie_play_recorded(uid, mt, tid, ts_int):
    return bool(db.one(
        "SELECT 1 FROM plays WHERE user_id=? AND media_type=? AND tmdb_id=? AND season=0 AND episode=0 "
        "AND source='remux' AND ABS(ts - ?) <= 300",
        (uid, mt, tid, int(ts_int)),
    ))


async def _tmdb_key(item, media_type):
    p = item.get("ProviderIds") or {}
    if p.get("Tmdb"):
        try:
            return media_type, int(p["Tmdb"])
        except ValueError:
            pass
    if p.get("Imdb"):
        mt, tid = await tmdb.find_by_imdb(p["Imdb"])
        if tid:
            return mt, tid
    return None, None


async def sync_user(user):
    uid = user["Id"]
    lock = _locks.setdefault(uid, asyncio.Lock())
    async with lock:
        db.run("INSERT INTO users(id, name, is_admin) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name, "
               "is_admin=excluded.is_admin", (uid, user.get("Name"), int(bool((user.get("Policy") or {}).get("IsAdministrator")))))
        played, resumable, episodes, favorites, watchlist = await asyncio.gather(
            remux.items(uid, IncludeItemTypes="Movie", Filters="IsPlayed"),
            remux.items(uid, IncludeItemTypes="Movie", Filters="IsResumable"),
            remux.items(uid, IncludeItemTypes="Episode", Filters="IsPlayed"),
            remux.items(uid, IncludeItemTypes="Movie,Series", IsFavorite="true"),
            remux.items(uid, IncludeItemTypes="Movie,Series", IsWatchlist="true"),
        )
        rows = {}  # (media_type, tmdb_id, source) -> (weight, ts, detail)
        # Each finished viewing becomes one row in the play log. Remux only keeps the latest play date, so a rewatch
        # shows up as that date moving forward; logging every date we see builds the history from here on.
        play_rows, ep_plays = [], {}
        # Which Remux item each title is, so its stored stream labels can be read later (audio languages, see audio.py).
        remux_ids = []

        now = time.time()
        existing_ts = {(r["media_type"], r["tmdb_id"], r["source"]): r["ts"] for r in db.q(
            "SELECT media_type, tmdb_id, source, ts FROM signals WHERE user_id=?", (uid,))}

        def stable_ts(value, mt, tid, source):
            parsed = _ts_or_none(value)
            if parsed is not None:
                return parsed
            prev = existing_ts.get((mt, tid, source))
            return prev if prev is not None else now

        for it in played:
            mt, tid = await _tmdb_key(it, "movie")
            if not tid:
                continue
            remux_ids.append(("remux:" + str(it["Id"]), mt, tid))
            ud = it.get("UserData") or {}
            rows[(mt, tid, "watch")] = (0.9 if (ud.get("PlayCount") or 0) > 1 else 0.7,
                                       stable_ts(ud.get("LastPlayedDate"), mt, tid, "watch"),
                                       f"{ud['PlayCount']} plays" if (ud.get("PlayCount") or 0) > 1 else "")
            if ud.get("LastPlayedDate") and not (ud.get("PlaybackPositionTicks") or 0):   # finished, not part-way through again
                played_ts = _ts_or_none(ud.get("LastPlayedDate"))
                if played_ts is not None and not _remux_movie_play_recorded(uid, mt, tid, int(played_ts)):
                    play_rows.append((uid, mt, tid, 0, 0, int(played_ts), "remux"))
            if ud.get("Rating") is not None:
                rows[(mt, tid, "rating")] = (max(-1, min(1, (ud["Rating"] - 5.5) / 4.5)),
                                            stable_ts(ud.get("LastPlayedDate"), mt, tid, "rating"), "")

        played_ids = {it["Id"] for it in played}
        for it in resumable:
            if it["Id"] in played_ids:
                continue
            mt, tid = await _tmdb_key(it, "movie")
            ud = it.get("UserData") or {}
            run = it.get("RunTimeTicks") or 0
            if not tid or not run:
                continue
            pct = (ud.get("PlaybackPositionTicks") or 0) / run
            parsed_last = _ts_or_none(ud.get("LastPlayedDate"))
            if pct >= 0.5:
                rows[(mt, tid, "progress")] = (0.3, parsed_last if parsed_last is not None else (existing_ts.get((mt, tid, "progress")) or now), f"{pct:.0%}")
            elif parsed_last is not None and now - parsed_last > 14 * 86400:  # started, dropped early, never came back
                rows[(mt, tid, "abandon")] = (-0.4, parsed_last, f"{pct:.0%}")

        by_series, ep_ids = {}, {}
        for ep in episodes:
            sid = ep.get("SeriesId")
            if sid:
                n, last = by_series.get(sid, (0, 0.0))
                parsed_ep = _ts_or_none((ep.get("UserData") or {}).get("LastPlayedDate"))
                by_series[sid] = (n + 1, max(last, parsed_ep or 0.0))
                if parsed_ep is not None:
                    ep_ids.setdefault(sid, ep.get("Id"))
                    ep_plays.setdefault(sid, []).append((ep.get("ParentIndexNumber") or 0, ep.get("IndexNumber") or -1,   # never (0, 0): that marks a whole-title play
                                                         int(parsed_ep)))
        ids = list(by_series)
        for i in range(0, len(ids), 50):
            status, body = await remux.call("GET", "/Items", settings.get("remux_api_key"),
                                            {"userId": uid, "Ids": ",".join(ids[i:i + 50]), "Fields": "ProviderIds"})
            if status != 200 or not isinstance(body, dict):   # stop here: half a history must not replace a whole one
                raise remux.RemuxError(f"Remux did not list the series (status {status})")
            for s in body.get("Items") or []:
                mt, tid = await _tmdb_key(s, "tv")
                if tid:
                    remux_ids.append(("remux:" + str(s["Id"]), mt, tid))
                    if ep_ids.get(s["Id"]):
                        remux_ids.append(("remux-ep:" + str(ep_ids[s["Id"]]), mt, tid))
                    n, last = by_series[s["Id"]]
                    watch_last = last if last > 0 else (existing_ts.get((mt, tid, "watch")) or now)
                    # One episode is a taste test; a season's worth is a real endorsement.
                    rows[(mt, tid, "watch")] = (min(0.9, 0.2 + 0.07 * n), watch_last, f"{n} episodes")
                    play_rows += [(uid, mt, tid, se, e, t, "remux") for se, e, t in ep_plays.get(s["Id"], [])]

        # Favourites count as "liked". Each person chooses whether they are imported at all, and whether a
        # favourite also counts as watched (and so is left out of their picks).
        # Remux does not say when something was favourited or added to the watchlist, so each keeps the time it was
        # first seen here (or its last play date, the first time): re-stamping them on every sync made every
        # favourite look new, so they never aged and "what you watched lately" could never differ from "always".
        first_seen = {k: ts for k, ts in existing_ts.items() if k[2] in ("favorite", "favorite_unseen", "watchlist")}

        def since(mt, tid, source, it):
            ud = it.get("UserData") or {}
            other = {"favorite": "favorite_unseen", "favorite_unseen": "favorite"}.get(source, source)
            return first_seen.get((mt, tid, source)) or first_seen.get((mt, tid, other)) or \
                (_ts_or_none(ud.get("LastPlayedDate")) or now)
        row = db.one("SELECT prefs FROM users WHERE id=?", (uid,))
        prefs = json.loads((row["prefs"] if row else "") or "{}")
        fav_source = "favorite" if prefs.get("fav_watched", True) else "favorite_unseen"
        for it in (favorites if prefs.get("fav_import", True) else []):
            mt, tid = await _tmdb_key(it, "movie" if it.get("Type") == "Movie" else "tv")
            if tid:
                rows[(mt, tid, fav_source)] = (0.6, since(mt, tid, fav_source, it), "")
        for it in watchlist:
            mt, tid = await _tmdb_key(it, "movie" if it.get("Type") == "Movie" else "tv")
            if tid:
                rows[(mt, tid, "watchlist")] = (0.4, since(mt, tid, "watchlist", it), "")

        db.many("INSERT OR IGNORE INTO idmap(ext, media_type, tmdb_id) VALUES(?,?,?)", [r for r in remux_ids if r[0].split(":", 1)[1] != "None"])
        db.many("INSERT OR IGNORE INTO plays(user_id, media_type, tmdb_id, season, episode, ts, source) VALUES(?,?,?,?,?,?,?)", play_rows)
        for r in db.q("SELECT media_type, tmdb_id, COUNT(*) n, MAX(ts) last FROM plays WHERE user_id=? AND season=0 AND episode=0 "
                      "GROUP BY media_type, tmdb_id HAVING n >= 2", (uid,)):   # films and whole-series watches alike
            rows[(r["media_type"], r["tmdb_id"], "rewatch")] = (min(0.8, 0.4 + 0.1 * r["n"]), r["last"], f"watched {r['n']} times")   # came back to it: a strong like

        old = {(r["media_type"], r["tmdb_id"], r["source"]): (round(r["weight"], 3), int(r["ts"] or 0), r["detail"] or "") for r in db.q(
            "SELECT media_type, tmdb_id, source, weight, ts, detail FROM signals WHERE user_id=? AND source IN (%s)"
            % ",".join("?" * len(SYNCED_SOURCES)), (uid, *SYNCED_SOURCES))}
        new = {k: (round(v[0], 3), int(v[1]), v[2] or "") for k, v in rows.items()}
        if old != new:
            db.run("DELETE FROM signals WHERE user_id=? AND source IN (%s)" % ",".join("?" * len(SYNCED_SOURCES)),
                   (uid, *SYNCED_SOURCES))
            db.many("INSERT OR REPLACE INTO signals(user_id, media_type, tmdb_id, source, weight, ts, detail) VALUES(?,?,?,?,?,?,?)",
                    [(uid, k[0], k[1], k[2], v[0], v[1], v[2]) for k, v in rows.items()])
            db.bump(uid)
        db.run("UPDATE users SET synced_at=? WHERE id=?", (time.time(), uid))
        return len(rows)


async def sync_all():
    for u in await remux.users():
        try:
            await sync_user(u)
        except Exception as e:  # one user's failure must not stop the others
            print(f"[sync] user sync failed: {type(e).__name__}: {e}")


async def loop():
    while True:
        try:
            if settings.configured():
                await sync_all()
        except Exception as e:
            print(f"[sync] {type(e).__name__}: {e}")
        await asyncio.sleep(config.SYNC_MINUTES * 60)


_tasks = set()      # background work in flight: kept here so it is not dropped half way, and its errors are logged
_queued = set()     # people whose history is about to be read again because of a webhook


def spawn(coro):
    task = asyncio.create_task(coro)
    _tasks.add(task)

    def done(t):
        _tasks.discard(t)
        if not t.cancelled() and t.exception():
            print(f"[sync] background task failed: {type(t.exception()).__name__}: {t.exception()}", flush=True)
    task.add_done_callback(done)
    return task


async def on_webhook(payload):
    """Record a Remux webhook event and refresh that user straight away."""
    uid = db.canon_uid(payload.get("UserId"))
    if not uid:
        return
    kind = payload.get("NotificationType") or ""
    mt, tid = None, None
    is_ep = (payload.get("ItemType") or "").lower() == "episode"
    prov = payload.get("SeriesProviderIds") if is_ep else payload.get("ProviderIds")
    mt, tid = await _tmdb_key({"ProviderIds": {k.capitalize(): v for k, v in (prov or {}).items()}}, "tv" if is_ep else "movie")
    run = (payload.get("RunTimeTicks") or 0) / 1e7
    pos = (payload.get("PlaybackPositionTicks") or 0) / 1e7
    db.run("INSERT INTO events(user_id, kind, media_type, tmdb_id, position, runtime, completed, device, ts, raw) "
           "VALUES(?,?,?,?,?,?,?,?,?,?)",
           (uid, kind, mt, tid, pos, run, int(bool(payload.get("PlayedToCompletion"))),
            payload.get("DeviceName") or "", time.time(), json.dumps(payload)[:4000]))
    if kind == "PlaybackStop" and tid and not is_ep and payload.get("PlayedToCompletion"):
        # Log the viewing too, so the next history read keeps the rewatch signal instead of wiping it.
        ts_now = int(time.time())
        if not _remux_movie_play_recorded(uid, mt, tid, ts_now):
            db.run("INSERT OR IGNORE INTO plays(user_id, media_type, tmdb_id, season, episode, ts, source) VALUES(?,?,?,0,0,?,'remux')",
                   (uid, mt, tid, ts_now))
        n = db.one("SELECT COUNT(*) c FROM events WHERE user_id=? AND media_type=? AND tmdb_id=? AND kind='PlaybackStop' "
                   "AND completed=1", (uid, mt, tid))["c"]
        if n >= 2:  # watched to the end more than once: a strong positive
            db.set_signal(uid, mt, tid, "rewatch", 0.5, f"{n} plays")
            db.bump(uid)
    if kind in ("PlaybackStop", "UserDataSaved"):
        if uid in _queued:          # a burst (a whole series marked as played) becomes one read, not a hundred
            return
        _queued.add(uid)
        try:
            await asyncio.sleep(3)
        finally:
            _queued.discard(uid)
        for u in await remux.users():
            if u["Id"] == uid:
                await sync_user(u)
