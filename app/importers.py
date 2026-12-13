"""Import viewing history exported from other services. Currently: Netflix.

Netflix offers two files and both are understood:
  * NetflixViewingHistory.csv  (Account > Profile > Viewing activity > Download all): columns Title, Date
  * ViewingActivity.csv        (from a "Download your personal information" request): many columns, all profiles

Neither file has title ids, only names, so each name is looked up on TMDB and the person reviews the matches
before anything is saved.
"""
import asyncio
import csv
import io
import re
import time
from collections import Counter, defaultdict
from datetime import datetime

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool

from . import db, tmdb
from .extras import as_int, current, key_of

router = APIRouter()

# "Breaking Bad: Season 1: Pilot", "Money Heist: Part 2: ...", "The Queen's Gambit: Limited Series: Openings"
SERIES_MARK = re.compile(r":\s*(Season|Series|Part|Volume|Vol\.|Chapter|Book|Limited Series|Episode|Collection)\b", re.I)
MAX_TITLES = 3000


def _norm(s):
    s = re.sub(r"[^a-z0-9 ]", " ", (s or "").lower().replace("&", " and "))
    return re.sub(r"\s+", " ", re.sub(r"^(the|a|an) ", "", s.strip())).strip()


def _dates(raw):
    """Parse the file's dates. Netflix writes them in the account's own style, so work out day/month order first."""
    plain = [r for r in raw if r]
    day_first = any(int(m.group(1)) > 12 for r in plain if (m := re.match(r"\s*(\d{1,2})[/.-](\d{1,2})[/.-]\d{2,4}", r)))
    formats = (["%d/%m/%y", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y"] if day_first else ["%m/%d/%y", "%m/%d/%Y"]) + \
              ["%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%y", "%m/%d/%y"]
    out = []
    for r in raw:
        ts = None
        for f in formats:
            try:
                ts = int(datetime.strptime((r or "").strip(), f).timestamp()) + (43200 if "%H" not in f else 0)
                break
            except ValueError:
                continue
        out.append(ts if ts and ts < time.time() + 86400 else None)
    return out


def parse(text, profile=None):
    """-> (rows [(title, timestamp|None)], profile names found in the file)."""
    text = text.lstrip("﻿")
    reader = csv.DictReader(io.StringIO(text))
    cols = {(c or "").strip().lower(): c for c in (reader.fieldnames or [])}
    if "title" not in cols:
        raise ValueError("This does not look like a Netflix viewing history file (no Title column).")
    date_col = cols.get("date") or cols.get("start time")
    rows, profiles = [], Counter()
    for r in reader:
        title = (r.get(cols["title"]) or "").strip()
        if not title:
            continue
        if "profile name" in cols:
            name = (r.get(cols["profile name"]) or "").strip()
            profiles[name] += 1
            if profile and name != profile:
                continue
        if "supplemental video type" in cols and (r.get(cols["supplemental video type"]) or "").strip():
            continue   # trailers, recaps and previews
        if "duration" in cols:
            parts = [int(x) for x in re.findall(r"\d+", r.get(cols["duration"]) or "")][:3]
            if len(parts) == 3 and parts[0] * 3600 + parts[1] * 60 + parts[2] < 300:
                continue   # under five minutes: a browse, not a viewing
        rows.append((title, (r.get(date_col) or "") if date_col else ""))
    stamps = _dates([d for _, d in rows])
    return [(t, s) for (t, _), s in zip(rows, stamps)], [p for p, _ in profiles.most_common() if p]


def group(rows):
    """Collapse rows into films and series. A series is counted once, with how many episodes were played."""
    shows, loose = defaultdict(lambda: {"eps": set(), "last": 0}), []
    for title, ts in rows:
        m = SERIES_MARK.search(title)
        if m:
            s = shows[title[:m.start()].strip()]
            s["eps"].add(title)
            s["last"] = max(s["last"], ts or 0)
        else:
            loose.append((title, ts))
    # Netflix names some seasons after the show itself ("Stranger Things: Stranger Things 4: Chapter Nine"), which
    # leaves "Stranger Things: Stranger Things 4" as the show. Fold those back into the real show.
    for name in [n for n in shows if ": " in n]:
        base, rest = name.split(": ", 1)
        if base in shows or _norm(rest).startswith(_norm(base)):
            extra = shows.pop(name)
            shows[base]["eps"] |= extra["eps"]
            shows[base]["last"] = max(shows[base]["last"], extra["last"])
    # "Show: Episode name" with no season marker: treat as a series when the same prefix recurs with different endings
    prefixes = defaultdict(set)
    for title, _ in loose:
        if ": " in title:
            prefixes[title.split(": ", 1)[0]].add(title)
    known = {_norm(k) for k in shows}
    films = defaultdict(lambda: {"dates": [], "last": 0})
    for title, ts in loose:
        prefix = title.split(": ", 1)[0] if ": " in title else None
        if prefix and (len(prefixes[prefix]) >= 3 or _norm(prefix) in known):
            s = shows[prefix]
            s["eps"].add(title)
            s["last"] = max(s["last"], ts or 0)
        else:
            f = films[title]
            if ts:
                f["dates"].append(ts)
            f["last"] = max(f["last"], ts or 0)
    return ([("movie", name, max(1, len(set(v["dates"]))), v["last"], sorted(set(v["dates"]), reverse=True)[:20]) for name, v in films.items()]
            + [("tv", name, len(v["eps"]), v["last"], []) for name, v in shows.items()])


async def match(kind, name):
    """Best TMDB match for a Netflix title. `sure` is true only when the names agree exactly."""
    async def search(k):
        res = (await tmdb.get(f"/search/{k}", {"query": name, "include_adult": "false"}, ttl=30 * tmdb.DAY)).get("results") or []
        exact = [x for x in res[:8] if _norm(x.get("title") or x.get("name")) == _norm(name)
                 or _norm(x.get("original_title") or x.get("original_name")) == _norm(name)]
        pick = max(exact, key=lambda x: x.get("vote_count") or 0) if exact else (res[0] if res else None)
        return (tmdb.compact(pick, k), bool(exact)) if pick else (None, False)
    hit, sure = await search(kind)
    if not sure:   # Netflix files do not say what is a film: try the other kind before settling for a loose match
        other, other_sure = await search("tv" if kind == "movie" else "movie")
        if other_sure or (hit is None and other):
            hit, sure = other, other_sure
    return hit, sure


@router.post("/api/import/netflix/preview")
async def netflix_preview(body: dict = Body(...), me=Depends(current)):
    """Read an uploaded Netflix file and return the titles it contains, matched to TMDB, for the person to review."""
    text = str(body.get("csv") or "")
    if len(text) > 12_000_000:
        raise HTTPException(413, "That file is too large")
    try:
        rows, profiles = await run_in_threadpool(parse, text, str(body.get("profile") or "") or None)
    except (ValueError, csv.Error) as e:
        raise HTTPException(400, str(e))
    if len(profiles) > 1 and not body.get("profile"):
        return {"profiles": profiles}   # the full export covers every profile: ask which one this person is
    if not rows:
        raise HTTPException(400, "No viewings were found in that file")
    titles = sorted(await run_in_threadpool(group, rows), key=lambda x: -x[3])[:MAX_TITLES]
    found = await asyncio.gather(*[match(kind, name) for kind, name, *_ in titles])
    have = {(r["media_type"], r["tmdb_id"]) for r in db.q("SELECT media_type, tmdb_id FROM signals WHERE user_id=?", (me["user_id"],))}
    matched, unmatched, seen = [], [], set()
    for (kind, name, n, last, dates), (hit, sure) in zip(titles, found):
        if not hit or not hit.get("poster") or (hit["type"], hit["id"]) in seen:
            if not hit:
                unmatched.append({"netflix": name, "n": n})
            continue
        seen.add((hit["type"], hit["id"]))
        matched.append({**hit, "netflix": name, "n": n, "last": last, "dates": dates, "sure": sure,
                        "known": (hit["type"], hit["id"]) in have})
    return {"viewings": len(rows), "matched": matched, "unmatched": unmatched[:200],
            "first": min((t for _, t in rows if t), default=0), "latest": max((t for _, t in rows if t), default=0)}


@router.post("/api/import/netflix/save")
async def netflix_save(body: dict = Body(...), me=Depends(current)):
    """Save the reviewed titles as watched. Watching is weaker evidence than a rating, so the weights are modest."""
    uid, saved = me["user_id"], 0
    items = body.get("items") or []
    if not isinstance(items, list) or not all(isinstance(it, dict) for it in items):
        raise HTTPException(400, "Bad titles")
    now = int(time.time())
    checked = []   # every title is checked first, so a bad one stores nothing
    for it in items[:MAX_TITLES]:
        mt, tid = key_of(it)
        n = max(1, min(2000, as_int(it.get("n") or 1, "viewing count", lo=-10 ** 9, hi=10 ** 9)))
        last = as_int(it.get("last") or 0, "date", lo=0, hi=now + 86400) or now
        dates = it.get("dates") if isinstance(it.get("dates"), list) else []
        dates = [int(x) for x in dates[:20] if isinstance(x, (int, float)) and not isinstance(x, bool) and 0 < x <= now + 86400]
        checked.append((mt, tid, n, last, dates))
    for mt, tid, n, last, dates in checked:
        if mt == "tv":   # one episode is a taste; a season or more says they stuck with it
            weight, detail = min(0.85, 0.15 + 0.07 * n), f"{n} episode{'s' if n != 1 else ''}"
        else:
            weight, detail = (0.55, f"watched {n} times") if n >= 2 else (0.4, "")
        db.set_signal(uid, mt, tid, "netflix", weight, detail, ts=last)
        if mt == "movie":
            for ts in dates or [last]:
                db.run("INSERT OR IGNORE INTO plays(user_id, media_type, tmdb_id, season, episode, ts, source) VALUES(?,?,?,?,?,?,?)",
                       (uid, mt, tid, 0, 0, ts, "netflix"))
        saved += 1
    db.bump(uid)
    return {"ok": True, "saved": saved}


@router.post("/api/import/netflix/remove")
async def netflix_remove(me=Depends(current)):
    """Forget everything this person imported from Netflix. Their own ratings of those titles are kept."""
    uid = me["user_id"]
    n = db.one("SELECT COUNT(*) c FROM signals WHERE user_id=? AND source='netflix'", (uid,))["c"]
    db.run("DELETE FROM signals WHERE user_id=? AND source='netflix'", (uid,))
    db.run("DELETE FROM plays WHERE user_id=? AND source='netflix'", (uid,))
    db.bump(uid)
    return {"ok": True, "removed": n}
