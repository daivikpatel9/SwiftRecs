"""Back up and restore a person's own data, in the file format of the SwiftRecs browser extension ("picks-backup",
version 1, defined in picks-extension/src/backup.js), so a file made by either can be loaded by the other.

The file:
  { "format": "picks-backup", "version": 1, "app": "SwiftRecs", "appVersion": "0.7.0", "created": "<ISO time>",
    "includesSecrets": false,
    "tables": { "settings": {...}, "ratings": [...], "aspects": [...], "watchlist": [...], "swiftrecs": {...} } }
No secrets are ever written: no keys, tokens, sign-ins or TVs. The extension ignores tables it does not know, so the
extra "swiftrecs" table carries what the shared tables cannot (below).

SwiftRecs keeps many kinds of evidence per title (signals); the shared "ratings" table has one answer per title.
Export, one title's signals -> its rating value:
  * The person's newest own answer (onboard or thumb), or a rating read from Remux if that is newer, by weight:
      >= 0.8 love | >= 0.5 like | < 0 dislike | otherwise ok        (as "Imported titles" reads them)
  * No answer, but watched (watch, rewatch, seen, progress, manual_progress, netflix, favorite):
      like  when it was a favourite, a rewatch, a film Remux saw played more than once, or a film Netflix saw twice
      ok    otherwise: a plain watch is evidence of having seen it, not of liking it
  * Only an abandoned start ("abandon": begun, dropped early): dislike
  * Only saved for later (want, watchlist) or a favourite not watched (favorite_unseen): no rating record.
  * "unseen" is never written: SwiftRecs stores "Haven't seen" as no answer at all.
  ts is the newest of the signals that decided the value. Title, year and poster come from the TMDB cache only (nothing
  is fetched while exporting): title "" and poster null when the cache has no copy.
Watchlist: titles saved here (want) or on the Remux watchlist. Aspects: the "Which parts?" answers; both apps have the
same parts (story, cast, style, genre, language, and the feel scales pace, tone, tension, humour, emotion, complexity,
violence). Settings: langs and langLevels (SwiftRecs' "a lot" = 1 and "sometimes" = 0.5 are the same notion), and
look when the person chose one. Never country, services, groups or setupDone: SwiftRecs has no equivalent.

The "swiftrecs" table (written by SwiftRecs only, read only from files whose app is SwiftRecs):
  signals:  every raw signal [{type, id, source, weight, note, ts}], Remux-derived ones included
  plays:    viewings logged here by hand or by the Netflix import [{type, id, season, episode, ts, source}]
  inferred: the titles whose rating above is not an answer given here: worked out from viewing, or a rating given
            in Remux ("movie:603")
  langs:    the language weights exactly as stored
  truncated: how many signals and viewings were left out (oldest first) to keep the file under 8 MB; 0 normally

Import is merge only: nothing is ever deleted or replaced wholesale. Rating value -> what is stored:
  love 1.0 | like 0.75 | ok 0.1 | dislike -0.8, as the person's own answer (source "onboard", as "You rated this")
  unseen -> nothing (SwiftRecs keeps no record of "Haven't seen"); counted as skipped
  Where the title already has the person's own answer here (onboard or thumb), the newer one is kept.
  Watchlist -> "want" (SwiftRecs' own watchlist; never the Remux watchlist), only where the title is on neither list.
  Aspects -> added, or replaced where the file's answer is newer. Languages -> only when the person has none.
From a SwiftRecs file with the "swiftrecs" table, the raw signals are restored instead of the ratings and watchlist
records for the titles they cover, under their own sources, for these sources only: onboard, thumb, seen, want,
manual_progress, netflix (newer wins, as above). Signals read from Remux (watch, rewatch, progress, abandon, favorite,
favorite_unseen, rating, watchlist) are never written: they are Remux's to report, come back with the next history read,
and a copy would be counted twice. Hand-logged and Netflix viewings are restored; a title they show was watched twice or
more gets SwiftRecs' own rewatch mark, as logging them by hand does, unless it already has one. A rating that is not
the person's own answer (inferred) is never turned into one; it is only met when the extra table was truncated, since
otherwise its title's signals are in the file.
"""
import json
import math
import re
import sqlite3
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from . import config, db, engine, settings, sync
from .extras import MAX_ID, current

router = APIRouter()

FORMAT = "picks-backup"
FORMAT_VERSION = 1
MAX_BYTES = 8 * 1024 * 1024
MAX_ROWS = 100000
MAX_BODY = 2 * MAX_BYTES + 65536     # the file's text inside a JSON request, where escaping can make it longer

TYPES = ("movie", "tv")
VALUES = ("love", "like", "ok", "dislike", "unseen")
VALUE_WEIGHT = {"love": 1.0, "like": engine.LIKE, "ok": 0.1, "dislike": -0.8}
IMG_PATH = re.compile(r"/[A-Za-z0-9_-]{1,120}\.(jpg|jpeg|png|webp|svg)")
LANG = re.compile(r"[a-z]{2,3}(-[A-Za-z0-9]{2,8})?")
NAME = re.compile(r"[a-z_]{1,32}")
TITLE_KEY = re.compile(r"(movie|tv):([1-9][0-9]{0,9})")
KNOWN_ASPECTS = set(engine.ASPECTS) | set(engine.FEEL_KEYS)

EXPLICIT = ("onboard", "thumb", "rating")     # answers: the person's own, and a rating given in Remux
OWN = ("onboard", "thumb")                    # the person's own answers given here
WATCHED = ("watch", "rewatch", "seen", "progress", "manual_progress", "netflix", "favorite")
LISTED = ("want", "watchlist")
REMUX_SOURCES = frozenset(sync.SYNCED_SOURCES)
RESTORABLE = ("onboard", "thumb", "seen", "want", "manual_progress", "netflix")
OWN_PLAYS = ("manual", "netflix")
CATEGORY = {"onboard": "ratings", "thumb": "ratings", "want": "watchlist"}   # what the summary calls a restored signal

# The extension's own words, so both apps say the same thing about the same file.
NOT_BACKUP = "This is not a backup file."
TOO_LARGE = f"This file is too large to be a backup (over {MAX_BYTES // 1024 // 1024} MB)."
NOT_JSON = "This file is not a backup: it could not be read as JSON."
NOT_OURS = "This file is not a backup from this app."
NO_VERSION = "This backup file is damaged (it has no valid version)."
NEWER = "This backup was made by a newer version of the app. Update the app, then import it again."
NO_TABLES = "This backup file is damaged (it has no tables)."
EMPTY = "This backup has nothing in it to import."


# ---------------------------------------------------------------- export
def _weight(source, w):
    """Weights as the engine reads them: a "like" stored before 0.3.2 counts as today's."""
    return engine.LIKE if source in OWN and abs(w - engine.LEGACY_LIKE) < 1e-6 else w


def _value_for(w):
    return "love" if w >= 0.8 else "like" if w >= 0.5 else "dislike" if w < 0 else "ok"


def rating_of(media_type, src):
    """One title's signals ({source: (weight, ts, detail)}) -> (value, ts, inferred), or None (see the module notes).
    inferred: the value is not an answer the person gave here (it was worked out from viewing, or rated in Remux)."""
    answers = [(_weight(s, src[s][0]), src[s][1], s) for s in EXPLICIT if s in src]
    if answers:
        w, ts, source = max(answers, key=lambda x: x[1])
        return _value_for(w), ts, source not in OWN
    seen = [s for s in WATCHED if s in src]
    if seen:
        liked = ("favorite" in src or "rewatch" in src
                 or (media_type == "movie" and "watch" in src and src["watch"][0] >= 0.9)
                 or (media_type == "movie" and "netflix" in src and str(src["netflix"][2]).startswith("watched ")))
        return ("like" if liked else "ok"), max(src[s][1] for s in seen), True
    if "abandon" in src:
        return "dislike", src["abandon"][1], True
    return None


def _cached_titles(keys):
    """{(type, id): (title, year, poster, backdrop)} from the TMDB cache alone (any age). Nothing is fetched."""
    out, keys = {}, list(keys)
    for i in range(0, len(keys), 400):
        want = {f"/{mt}/{tid}?append_to_response=keywords,credits,external_ids": (mt, tid) for mt, tid in keys[i:i + 400]}
        marks = ",".join("?" * len(want))
        try:
            rows = [(r[0], r[1], r[2], r[3], r[4], r[5], r[6]) for r in db.q(
                "SELECT key, json_extract(body,'$.title'), json_extract(body,'$.name'), json_extract(body,'$.release_date'), "
                "json_extract(body,'$.first_air_date'), json_extract(body,'$.poster_path'), json_extract(body,'$.backdrop_path') "
                f"FROM tmdb_cache WHERE key IN ({marks})", tuple(want))]
        except sqlite3.Error:     # an SQLite without JSON functions: read the bodies instead
            rows = []
            for r in db.q(f"SELECT key, body FROM tmdb_cache WHERE key IN ({marks})", tuple(want)):
                try:
                    d = json.loads(r["body"])
                except ValueError:
                    continue
                if isinstance(d, dict):
                    rows.append((r["key"], d.get("title"), d.get("name"), d.get("release_date"), d.get("first_air_date"),
                                 d.get("poster_path"), d.get("backdrop_path")))
        for key, t, n, rd, fd, poster, backdrop in rows:
            name = t if isinstance(t, str) and t else n if isinstance(n, str) else ""
            date = rd if isinstance(rd, str) and rd else fd if isinstance(fd, str) else ""
            year = int(date[:4]) if date[:4].isdigit() and 1800 <= int(date[:4]) <= 2200 else None
            out[want[key]] = (name[:500], year, _img(poster), _img(backdrop))
    return out


def _img(v):
    return v if isinstance(v, str) and IMG_PATH.fullmatch(v) else None


def _clock(ts, now):
    """A whole-second time the extension accepts (0..now)."""
    try:
        return max(0, min(int(ts or 0), now))
    except (TypeError, ValueError, OverflowError):
        return now


def _encode(doc):
    return (json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def build(uid, now=None):
    """The person's backup -> (file bytes, how many signals and viewings were left out to stay under 8 MB)."""
    now = int(now or time.time())
    per = defaultdict(dict)
    sig_rows = []
    for r in db.q("SELECT media_type, tmdb_id, source, weight, ts, detail FROM signals WHERE user_id=? ORDER BY ts DESC", (uid,)):
        mt, tid, source = r["media_type"], r["tmdb_id"], r["source"]
        if mt not in TYPES or not isinstance(tid, int) or not 0 < tid <= MAX_ID or not NAME.fullmatch(source or ""):
            continue
        w = float(r["weight"] or 0)
        if not math.isfinite(w):
            continue
        per[(mt, tid)][source] = (w, r["ts"] or 0, r["detail"] or "")
        sig_rows.append({"type": mt, "id": tid, "source": source, "weight": round(max(-1.0, min(1.0, w)), 4),
                         "note": str(r["detail"] or "")[:200], "ts": _clock(r["ts"], now)})
    listed = {k: max(src[s][1] for s in LISTED if s in src) for k, src in per.items() if any(s in src for s in LISTED)}
    answers = {}
    for k, src in per.items():
        r = rating_of(k[0], src)
        if r:
            answers[k] = r
    info = _cached_titles(set(answers) | set(listed))
    blank = ("", None, None, None)

    ratings, inferred = [], []
    for (mt, tid), (value, ts, guessed) in sorted(answers.items(), key=lambda x: -(x[1][1] or 0)):
        title, year, poster, _ = info.get((mt, tid), blank)
        ratings.append({"type": mt, "id": tid, "value": value, "ts": _clock(ts, now), "title": title, "year": year, "poster": poster})
        if guessed:
            inferred.append(f"{mt}:{tid}")
    watchlist = []
    for (mt, tid), ts in sorted(listed.items(), key=lambda x: -(x[1] or 0)):
        title, year, poster, backdrop = info.get((mt, tid), blank)
        watchlist.append({"type": mt, "id": tid, "title": title, "year": year, "poster": poster, "backdrop": backdrop, "ts": _clock(ts, now)})
    aspects = [{"type": r["media_type"], "id": r["tmdb_id"], "aspect": r["aspect"], "value": 1 if r["value"] > 0 else -1, "ts": _clock(r["ts"], now)}
               for r in db.q("SELECT media_type, tmdb_id, aspect, value, ts FROM aspects WHERE user_id=? ORDER BY ts DESC", (uid,))
               if r["media_type"] in TYPES and isinstance(r["tmdb_id"], int) and 0 < r["tmdb_id"] <= MAX_ID
               and r["aspect"] in KNOWN_ASPECTS and r["value"]]
    plays = [{"type": r["media_type"], "id": r["tmdb_id"], "season": r["season"] or 0, "episode": r["episode"] or 0,
              "ts": _clock(r["ts"], now), "source": r["source"]}
             for r in db.q("SELECT media_type, tmdb_id, season, episode, ts, source FROM plays WHERE user_id=? AND source IN (?,?) "
                           "ORDER BY ts DESC", (uid, *OWN_PLAYS))
             if r["media_type"] in TYPES and isinstance(r["tmdb_id"], int) and 0 < r["tmdb_id"] <= MAX_ID]

    user = db.one("SELECT langs, prefs FROM users WHERE id=?", (uid,))
    try:
        raw_langs = json.loads((user["langs"] if user else "") or "{}")
    except ValueError:
        raw_langs = {}
    langs = {k: float(v) for k, v in (raw_langs.items() if isinstance(raw_langs, dict) else [])
             if isinstance(k, str) and LANG.fullmatch(k) and isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0}
    prefs_settings = {}
    if langs:
        order = sorted(langs, key=lambda k: -langs[k])
        prefs_settings = {"langs": order, "langLevels": {k: 1 if langs[k] >= 1 else 0.5 for k in order}}
    try:
        look = json.loads((user["prefs"] if user else "") or "{}").get("look")
    except (ValueError, AttributeError):
        look = None
    if look in settings.LOOKS:
        prefs_settings["look"] = look

    tables = {}
    if prefs_settings:
        tables["settings"] = prefs_settings
    tables.update(ratings=ratings, aspects=aspects, watchlist=watchlist)
    extra = {"version": 1, "signals": sig_rows, "plays": plays, "inferred": inferred, "langs": langs, "truncated": 0}
    tables["swiftrecs"] = extra
    doc = {"format": FORMAT, "version": FORMAT_VERSION, "app": "SwiftRecs", "appVersion": config.VERSION,
           "created": datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
           "includesSecrets": False, "tables": tables}
    data = _encode(doc)
    if len(data) <= MAX_BYTES:
        return data, 0
    # Too large: the extra table gives way first, its oldest rows first, so the shared tables stay whole.
    rows = [("signals", s) for s in sig_rows] + [("plays", p) for p in plays]
    rows.sort(key=lambda x: -x[1]["ts"])
    extra.update(signals=[], plays=[], truncated=len(rows))
    budget = MAX_BYTES - len(_encode(doc)) - 1024
    keep = {"signals": [], "plays": []}
    for name, row in rows:
        size = len(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 1
        if size > budget:
            break
        budget -= size
        keep[name].append(row)
    dropped = len(rows) - len(keep["signals"]) - len(keep["plays"])
    extra.update(signals=keep["signals"], plays=keep["plays"], truncated=dropped)
    data = _encode(doc)
    if len(data) > MAX_BYTES:
        extra["inferred"] = []
        data = _encode(doc)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "There is too much here for one backup file (over 8 MB).")
    return data, dropped


@router.get("/api/backup")
async def export(me=Depends(current)):
    """The signed-in person's own data as a picks-backup file (a download)."""
    data, _ = await run_in_threadpool(build, me["user_id"])
    name = f"swiftrecs-backup-{time.strftime('%Y-%m-%d')}.json"
    return Response(content=data, media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


# ---------------------------------------------------------------- reading a file (as strictly as the extension does)
def _int(v, lo, hi):
    if isinstance(v, bool):
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)      # JSON 5.0 is a whole number to JavaScript too
    return v if isinstance(v, int) and lo <= v <= hi else None


def _str(v, most):
    return v if isinstance(v, str) and len(v) <= most else None


def _ident(r, hi=MAX_ID):
    """(type, id) of a record, or None. Ids above what SwiftRecs stores are refused (the extension allows up to 1e10)."""
    if not isinstance(r, dict) or r.get("type") not in TYPES:
        return None
    tid = _int(r.get("id"), 1, hi)
    return None if tid is None else (r["type"], tid)


def _year(v):
    return None if v is None else _int(v, 1800, 2200)


def _bad_number(_):
    raise ValueError("not JSON")     # NaN and Infinity, which JSON.parse refuses too


def _clean(name, r, now):
    k = _ident(r)
    if not k:
        return None
    ts = _int(r.get("ts"), 0, now + 86400)
    ts = now if ts is None else ts
    if name == "ratings":
        if r.get("value") not in VALUES:
            return None
        return {"key": k, "value": r["value"], "ts": ts}
    if name == "aspects":
        a = r.get("aspect")
        if not isinstance(a, str) or not NAME.fullmatch(a) or isinstance(r.get("value"), bool) or r.get("value") not in (1, -1):
            return None
        return {"key": k, "aspect": a, "value": int(r["value"]), "ts": ts}
    return {"key": k, "ts": ts}       # watchlist


def _row_key(name, c):
    return (*c["key"], c["aspect"]) if name == "aspects" else c["key"]


def parse_doc(doc, now=None):
    """A backup document (parsed JSON) -> its clean form, or HTTPException(400) with the extension's message."""
    now = int(now or time.time())
    if not isinstance(doc, dict) or doc.get("format") != FORMAT:
        raise HTTPException(400, NOT_OURS)
    v = doc.get("version")
    if isinstance(v, bool) or not isinstance(v, (int, float)) or (isinstance(v, float) and not v.is_integer()) or v < 1:
        raise HTTPException(400, NO_VERSION)
    if v > FORMAT_VERSION:
        raise HTTPException(400, NEWER)
    raw = doc.get("tables")
    if not isinstance(raw, dict):
        raise HTTPException(400, NO_TABLES)
    tables, invalid = {}, Counter()
    for name in ("ratings", "aspects", "watchlist"):
        rows = raw.get(name)
        if rows is None and name not in raw:
            continue
        if not isinstance(rows, list):
            invalid[name] += 1
            continue
        seen, out = set(), []
        for r in rows[:MAX_ROWS]:
            c = _clean(name, r, now)
            if not c or _row_key(name, c) in seen:
                continue
            seen.add(_row_key(name, c))
            out.append(c)
        tables[name] = out
        if len(rows) - len(out):
            invalid[name] += len(rows) - len(out)
    tvs = raw.get("tvs")
    n_tvs = len([t for t in tvs[:MAX_ROWS] if isinstance(t, dict)]) if isinstance(tvs, list) else 0
    sets = raw.get("settings")
    settings_ = None
    if isinstance(sets, dict):
        settings_ = {}
        langs = sets.get("langs")
        if isinstance(langs, list) and len(langs) <= 100:
            settings_["langs"] = [l for l in langs if isinstance(l, str) and LANG.fullmatch(l)]
        levels = sets.get("langLevels")
        if isinstance(levels, dict):
            settings_["langLevels"] = {k: n for k, n in list(levels.items())[:100]
                                       if LANG.fullmatch(k) and not isinstance(n, bool) and n in (1, 0.5)}
    meta_app = _str(doc.get("app"), 60) or ""
    extra = _parse_extra(raw.get("swiftrecs"), now, invalid) if meta_app in ("SwiftRecs", config.APP_NAME) else None
    counts = {"settings": settings_ is not None, "ratings": len(tables.get("ratings", [])), "aspects": len(tables.get("aspects", [])),
              "watchlist": len(tables.get("watchlist", [])), "tvs": n_tvs,
              "signals": len(extra["signals"]) if extra else 0, "viewings": len(extra["plays"]) if extra else 0}
    if not (counts["settings"] or counts["ratings"] or counts["aspects"] or counts["watchlist"] or counts["tvs"] or counts["signals"]):
        raise HTTPException(400, EMPTY)
    created = doc.get("created")
    try:
        created = datetime.fromisoformat(created.replace("Z", "+00:00")).isoformat() if isinstance(created, str) and len(created) <= 40 else None
    except ValueError:
        created = None
    return {"meta": {"app": meta_app, "appVersion": _str(doc.get("appVersion"), 40), "created": created},
            "tables": tables, "settings": settings_, "extra": extra, "counts": counts, "invalid": dict(invalid)}


def _parse_extra(x, now, invalid):
    """The "swiftrecs" table, checked record by record like the shared ones. None when there is none."""
    if not isinstance(x, dict):
        return None
    signals, seen = [], set()
    rows = x.get("signals") if isinstance(x.get("signals"), list) else []
    for r in rows[:MAX_ROWS]:
        k = _ident(r)
        source, w = (r.get("source"), r.get("weight")) if k else (None, None)
        if (not k or not isinstance(source, str) or not NAME.fullmatch(source) or isinstance(w, bool)
                or not isinstance(w, (int, float)) or not math.isfinite(w) or not -1 <= w <= 1 or (*k, source) in seen):
            invalid["signals"] += 1
            continue
        seen.add((*k, source))
        ts = _int(r.get("ts"), 0, now + 86400)
        signals.append({"key": k, "source": source, "weight": float(w), "note": _str(r.get("note"), 200) or "",
                        "ts": now if ts is None else ts})
    plays, seen = [], set()
    rows = x.get("plays") if isinstance(x.get("plays"), list) else []
    for r in rows[:MAX_ROWS]:
        k = _ident(r)
        p = (k, _int(r.get("season"), 0, 10000), _int(r.get("episode"), 0, 100000), _int(r.get("ts"), 0, now + 86400)) if k else None
        if not p or None in p or r.get("source") not in OWN_PLAYS or p in seen:
            invalid["viewings"] += 1
            continue
        seen.add(p)
        plays.append({"key": k, "season": p[1], "episode": p[2], "ts": p[3], "source": r["source"]})
    inferred = set()
    for s in (x.get("inferred") if isinstance(x.get("inferred"), list) else [])[:MAX_ROWS]:
        m = TITLE_KEY.fullmatch(s) if isinstance(s, str) else None
        if m:
            inferred.add((m.group(1), int(m.group(2))))
    langs = {}
    if isinstance(x.get("langs"), dict):
        for k, v in list(x["langs"].items())[:100]:
            if LANG.fullmatch(k) and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 < v <= 100:
                langs[k] = float(v)
    return {"signals": signals, "plays": plays, "inferred": inferred, "langs": langs}


def parse_text(text, now=None):
    if not isinstance(text, str):
        raise HTTPException(400, NOT_BACKUP)
    if len(text) > MAX_BYTES:
        raise HTTPException(400, TOO_LARGE)
    try:
        doc = json.loads(text[1:] if text.startswith("﻿") else text, parse_constant=_bad_number)
    except (ValueError, RecursionError):
        raise HTTPException(400, NOT_JSON)
    return parse_doc(doc, now)


async def _read(request):
    """The request: {"text": "<the file>"} or {"backup": {...}}, plus confirm for an import. Capped before it is parsed."""
    n = request.headers.get("content-length") or ""
    if n.isdigit() and int(n) > MAX_BODY:
        raise HTTPException(400, TOO_LARGE)
    size, chunks = 0, []
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY:
            raise HTTPException(400, TOO_LARGE)
        chunks.append(chunk)
    try:
        body = json.loads(b"".join(chunks).decode("utf-8"), parse_constant=_bad_number)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise HTTPException(400, NOT_JSON)
    if not isinstance(body, dict):
        raise HTTPException(400, NOT_BACKUP)
    if "text" in body:
        return body, parse_text(body["text"])
    if isinstance(body.get("backup"), dict):
        if len(json.dumps(body["backup"], ensure_ascii=False)) > MAX_BYTES:
            raise HTTPException(400, TOO_LARGE)
        return body, parse_doc(body["backup"])
    raise HTTPException(400, NOT_BACKUP)


# ---------------------------------------------------------------- what an import would change
def plan(uid, parsed):
    """Works out every write for one person, changing nothing: {signals, aspects, plays, langs, added, updated, skipped}.
    Only ever adds rows or replaces one with a newer answer; never deletes, never writes a Remux source."""
    cur = defaultdict(dict)
    for r in db.q("SELECT media_type, tmdb_id, source, weight, ts, detail FROM signals WHERE user_id=?", (uid,)):
        cur[(r["media_type"], r["tmdb_id"])][r["source"]] = (r["weight"], r["ts"] or 0, r["detail"] or "")
    cur_aspects = {(r["media_type"], r["tmdb_id"], r["aspect"]): (r["value"], r["ts"] or 0)
                   for r in db.q("SELECT media_type, tmdb_id, aspect, value, ts FROM aspects WHERE user_id=?", (uid,))}
    sig, asp, plays = {}, {}, []
    added, updated, skipped = Counter(), Counter(), Counter()
    if parsed["invalid"]:
        skipped["damaged"] = sum(parsed["invalid"].values())
    if parsed["counts"]["tvs"]:
        skipped["tvs"] = parsed["counts"]["tvs"]

    def put(key, source, w, ts, note=""):
        assert source in RESTORABLE or source == "rewatch", source    # never a row Remux reports
        sig[(*key, source)] = (float(w), float(ts), note)
        cur[key][source] = (float(w), float(ts), note)

    def answer(key, source, w, ts, note=""):
        """The person's own answer: added, or kept only if newer than the one here."""
        what = CATEGORY.get(source, "ratings")
        mine = [(cur[key][s][1], s) for s in OWN if s in cur[key]]
        if not mine:
            put(key, source, w, ts, note)
            added[what] += 1
            return
        last_ts, last = max(mine)
        same = abs(_weight(last, cur[key][last][0]) - _weight(source, w)) < 1e-6
        if ts <= last_ts or same:
            skipped["same" if same else "older"] += 1
            return
        put(key, source, w, ts, note)
        updated[what] += 1

    def other(key, source, w, ts, note=""):
        what = CATEGORY.get(source, "signals")
        here = cur[key].get(source)
        if here is None:
            put(key, source, w, ts, note)
            added[what] += 1
        elif ts > here[1] and (abs(here[0] - w) > 1e-6 or here[2] != note):
            put(key, source, w, ts, note)
            updated[what] += 1
        else:
            skipped["same"] += 1

    extra = parsed["extra"]
    covered = set()
    if extra:
        for s in extra["signals"]:
            key, source = s["key"], s["source"]
            covered.add(key)
            if source in REMUX_SOURCES:
                skipped["from_remux"] += 1
            elif source not in RESTORABLE:
                skipped["unknown"] += 1
            elif source in OWN:
                answer(key, source, s["weight"], s["ts"], s["note"])
            else:
                other(key, source, s["weight"], s["ts"], s["note"])
        have = {(r["media_type"], r["tmdb_id"], r["season"], r["episode"], r["ts"]) for r in db.q(
            "SELECT media_type, tmdb_id, season, episode, ts FROM plays WHERE user_id=?", (uid,))}
        for p in extra["plays"]:
            row = (*p["key"], p["season"], p["episode"], p["ts"])
            if row in have:
                skipped["same"] += 1
                continue
            have.add(row)
            plays.append((*row, p["source"]))
            added["viewings"] += 1
        # A title watched twice or more gets SwiftRecs' own rewatch mark, as logging the viewings by hand does; one that
        # already has one (from Remux or from here) keeps it.
        for key in {(p[0], p[1]) for p in plays if p[2] == 0 and p[3] == 0}:
            whole = [r for r in have if r[0] == key[0] and r[1] == key[1] and r[2] == 0 and r[3] == 0]
            if len(whole) >= 2 and "rewatch" not in cur[key]:
                put(key, "rewatch", min(0.8, 0.4 + 0.1 * len(whole)), max(r[4] for r in whole), f"watched {len(whole)} times")

    t = parsed["tables"]
    for r in t.get("ratings", []):
        key = r["key"]
        if key in covered:
            continue                      # restored from its own signals above
        if r["value"] == "unseen":
            skipped["unseen"] += 1
        elif extra is not None and key in extra["inferred"]:
            skipped["not_answered"] += 1  # worked out from viewing (or a Remux rating) in SwiftRecs, not answered there
        else:
            answer(key, "onboard", VALUE_WEIGHT[r["value"]], r["ts"])
    for r in t.get("watchlist", []):
        key = r["key"]
        if key in covered:
            continue
        if any(s in cur[key] for s in LISTED):
            skipped["same"] += 1
        else:
            put(key, "want", 0.4, r["ts"])
            added["watchlist"] += 1
    for a in t.get("aspects", []):
        k = (*a["key"], a["aspect"])
        if a["aspect"] not in KNOWN_ASPECTS:
            skipped["unknown"] += 1
            continue
        here = cur_aspects.get(k)
        if here is None:
            added["aspects"] += 1
        elif a["ts"] > here[1] and here[0] != a["value"]:
            updated["aspects"] += 1
        else:
            skipped["same"] += 1
            continue
        asp[k] = (a["value"], a["ts"])
        cur_aspects[k] = (a["value"], a["ts"])

    langs = None
    wanted = dict(extra["langs"]) if extra and extra["langs"] else {}
    s = parsed["settings"] or {}
    if not wanted and s.get("langs"):
        levels = s.get("langLevels") or {}
        wanted = {l: float(levels.get(l, 1)) for l in s["langs"]}
    if wanted:
        row = db.one("SELECT langs FROM users WHERE id=?", (uid,))
        try:
            mine = json.loads((row["langs"] if row else "") or "{}")
        except ValueError:
            mine = {}
        known = {l: w for l, w in wanted.items() if l in engine.LANG_NAMES}
        if len(known) < len(wanted):
            skipped["unknown"] += len(wanted) - len(known)
        if mine:
            skipped["settings"] += 1      # their own languages are kept
        elif known:
            langs = known
            added["settings"] += 1
    return {"signals": sig, "aspects": asp, "plays": plays, "langs": langs,
            "added": dict(added), "updated": dict(updated), "skipped": dict(skipped)}


def apply(uid, p):
    """Writes a plan in one transaction and marks the person's picks for rebuilding."""
    with db._lock:
        c = db._conn
        c.execute("BEGIN")
        try:
            c.executemany(
                "INSERT INTO signals(user_id, media_type, tmdb_id, source, weight, ts, detail) VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(user_id, media_type, tmdb_id, source) DO UPDATE SET weight=excluded.weight, ts=excluded.ts, "
                "detail=excluded.detail", [(uid, mt, tid, src, w, ts, note) for (mt, tid, src), (w, ts, note) in p["signals"].items()])
            c.executemany(
                "INSERT INTO aspects(user_id, media_type, tmdb_id, aspect, value, ts) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(user_id, media_type, tmdb_id, aspect) DO UPDATE SET value=excluded.value, ts=excluded.ts",
                [(uid, mt, tid, a, v, ts) for (mt, tid, a), (v, ts) in p["aspects"].items()])
            c.executemany("INSERT OR IGNORE INTO plays(user_id, media_type, tmdb_id, season, episode, ts, source) VALUES(?,?,?,?,?,?,?)",
                          [(uid, *row) for row in p["plays"]])
            if p["langs"]:
                c.execute("UPDATE users SET langs=? WHERE id=? AND (langs IS NULL OR langs IN ('', '{}'))", (json.dumps(p["langs"]), uid))
            c.execute("UPDATE users SET sigver = sigver + 1 WHERE id=?", (uid,))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise


def _summary(parsed, p):
    return {"counts": parsed["counts"], "from": parsed["meta"], "new": p["added"], "updated": p["updated"], "skipped": p["skipped"]}


@router.post("/api/backup/preview")
async def preview(request: Request, me=Depends(current)):
    """What importing this file would add and update for the signed-in person. Changes nothing."""
    _, parsed = await _read(request)
    p = await run_in_threadpool(plan, me["user_id"], parsed)
    return {"ok": True, **_summary(parsed, p)}


@router.post("/api/backup/import")
async def restore(request: Request, me=Depends(current)):
    """Merges the file into the signed-in person's own data (needs confirm: true). Never removes anything."""
    body, parsed = await _read(request)
    if body.get("confirm") is not True:
        raise HTTPException(400, "Nothing was imported: confirm the import first.")
    uid = me["user_id"]

    def run():
        p = plan(uid, parsed)
        apply(uid, p)
        return p
    p = await run_in_threadpool(run)
    return {"ok": True, "added": p["added"], "updated": p["updated"], "skipped": p["skipped"], "from": parsed["meta"]}
