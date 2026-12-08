"""Group watch: picks for several people watching together. Called "party" in code, since "groups" already means
the taste groups chosen during setup.

Membership is opt-in only: a person is in a party because they created it or opened its invite code themselves.
Nobody sees another member's history, ratings or devices: per title only each member's fit (0..1) is shared, and
every sentence is built from those fits, never from what anyone watched or liked."""
import asyncio
import secrets
import time

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from . import audio, db, engine, extras, tmdb

router = APIRouter()
MAX_MEMBERS, MAX_PARTIES = 8, 12
CACHE_TTL = 600
ANCHOR_PCT, ANCHOR_FLOOR = 0.9, 0.3
MEAN_W, MIN_W = 0.6, 0.4
FAIR_BONUS = 0.15
CARD = ("id", "type", "title", "year", "poster", "backdrop", "overview", "lang", "genres", "vote", "votes", "pop", "date")
_cache = {}


# ---------------------------------------------------------------- the maths (plain data in, plain data out)
def percentile(values, p):
    vals = sorted(values)
    if not vals:
        return 0.0
    i = p * (len(vals) - 1)
    lo = int(i)
    hi = min(lo + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (i - lo)


def anchor_of(own_scores):
    """What "a great pick for this person" scores: the 90th percentile of their own picks' scores. Scores are not
    normalised per person, so a fit is measured against each member's own best."""
    return max(ANCHOR_FLOOR, percentile(own_scores, ANCHOR_PCT))


def fit_of(raw, anchor):
    return max(0.0, min(1.0, raw / anchor))


def group_score(fits):
    """Mostly the average, but the least happy person pulls it down: a title one person dislikes rarely wins."""
    return MEAN_W * sum(fits) / len(fits) + MIN_W * min(fits)


def level(fit):
    return "love" if fit >= 0.8 else "like" if fit >= 0.6 else "ok" if fit >= 0.4 else "no"


def describe(fits):
    """fits: [{"id", "name", "fit"}] for the people present -> the per-title fields the page shows."""
    vals = [f["fit"] for f in fits]
    n, lo, hi = len(vals), min(vals), max(vals)
    g = group_score(vals)
    others = lambda i: (sum(vals) - vals[i]) / (n - 1)
    top = max(range(n), key=lambda i: vals[i])
    best_for = fits[top]["name"] if vals[top] - others(top) >= 0.12 else None
    # Furthest from the rest; on a tie (always, with two people) the one it suits less, which is the more useful news.
    far = max(range(n), key=lambda i: (round(abs(vals[i] - others(i)), 9), vals[i] < others(i)))
    gap = vals[far] - others(far)
    differs = {"name": fits[far]["name"], "dir": "more" if gap > 0 else "less"} if abs(gap) >= 0.2 else None
    stretch = differs["name"] if differs and differs["dir"] == "less" else None
    lovers = [f["name"] for f in fits if f["fit"] >= 0.8]
    if lo >= 0.75:
        tag, why = "Everyone's pick", "A strong match for all of you"
    elif lo >= 0.55 and hi - lo < 0.2:
        tag, why = "Safe bet", "A safe bet: all of you should enjoy it"
    else:
        # "Best for" one person reads wrongly when several will love it; then the stretch is the news.
        tag = (f"A stretch for {stretch}" if stretch and len(lovers) >= 2 else f"Best for {best_for}" if best_for
               else f"A stretch for {stretch}" if stretch else None)
        if len(lovers) >= 2:
            who = " and ".join(lovers) if len(lovers) == 2 else "Most of you" if len(lovers) >= n - 1 else f"{len(lovers)} of you"
            first = f"{who} will love it"
        else:
            first = f"{lovers[0]} will love it" if lovers else f"Best for {best_for}" if best_for else ""
        if first and stretch:
            why = f"{first}; a stretch for {stretch}"
        elif stretch:
            why = f"A stretch for {stretch}"
        else:
            why = first or ("A good match for all of you" if g >= 0.6 else "Worth a try for the group")
    return {"match": round(100 * g), "fits": [{**f, "fit": round(f["fit"], 2), "level": level(f["fit"])} for f in fits],
            "best_for": best_for, "differs": differs, "tag": tag, "why": why}


def fair_pick(cands, n, bonus=FAIR_BONUS, same_genre=3, window=10):
    """Greedy row of up to n candidates ({"key", "g", "fits": {member: fit}, "genre", "coll"}). Each step favours
    the member whose picks so far suit them least, so nobody is the one who compromises on every pick. At most
    `same_genre` of one primary genre in any `window` in a row, and one film per collection."""
    pool = sorted(cands, key=lambda c: -c["g"])[: n * 6]
    ids = list(pool[0]["fits"]) if pool else []
    total, picked, colls = dict.fromkeys(ids, 0.0), [], set()
    while pool and len(picked) < n:
        low = min(ids, key=lambda u: total[u]) if picked else None   # same count for all: lowest total = lowest average
        recent = [c.get("genre") for c in picked[-(window - 1):]]
        free = [c for c in pool if c.get("coll") is None or c["coll"] not in colls]
        ok = [c for c in free if c.get("genre") is None or recent.count(c["genre"]) < same_genre] or free
        if not ok:
            break
        c = max(ok, key=lambda c: c["g"] + (bonus * c["fits"][low] if low else 0.0))
        pool.remove(c)
        picked.append(c)
        if c.get("coll") is not None:
            colls.add(c["coll"])
        for u in ids:
            total[u] += c["fits"][u]
    return picked


def differ_clearly(recs, top=40):
    """The group's tastes clearly part ways when its best titles still split them (median spread of fits >= 0.2)."""
    spreads = sorted(max(r["fits"].values()) - min(r["fits"].values()) for r in recs[:top])
    return bool(spreads) and percentile(spreads, 0.5) >= 0.2


# ---------------------------------------------------------------- scoring titles for the people present
async def context(present):
    """Each present member's model, hidden titles, anchor and languages. Builds are cached per person (rec_cache)."""
    users = {r["id"]: r for r in db.q(f"SELECT id, name, langs FROM users WHERE id IN ({','.join('?' * len(present))})", present)}
    builds = await asyncio.gather(*[engine.build(u) for u in present])
    ctx = []
    for u, b in zip(present, builds):
        model = b.get("model") or {"genre_aff": {}, "lang_share": {}, "collab": {}, "dub": False, "dub_langs": []}
        rows = [r for r in b.get("rows") or [] if r["id"] != "rewatch"]
        own = [it.get("score", 0) for r in rows for it in r["items"]]
        langs = list(dict.fromkeys((model.get("dub_langs") or []) + extras.user_langs(users[u])))
        ctx.append({"id": u, "name": users[u]["name"] or "Someone", "model": model, "rows": rows, "langs": langs,
                    "hidden": engine.hidden_keys(u), "anchor": anchor_of(own)})
    return ctx


def score(ctx, items, seen="hide"):
    """Every title with a poster, scored for the group, best first. With seen=hide a title anyone present has seen
    is dropped; with seen=allow only one all of them have seen."""
    keep = {}
    for it in items:
        if it.get("poster") and it.get("id"):
            keep.setdefault((it["type"], it["id"]), it)
    avails = [audio.availability(keep, m["langs"]) for m in ctx]
    out = []
    for k, it in keep.items():
        seen_by = sum(k in m["hidden"] for m in ctx)
        if seen_by and (seen == "hide" or seen_by == len(ctx)):
            continue
        fits = {m["id"]: fit_of(engine.personal_score(m["model"], it, av.get(k)), m["anchor"]) for m, av in zip(ctx, avails)}
        out.append({"key": k, "it": it, "fits": fits, "g": group_score(list(fits.values())), "seen_by": seen_by,
                    "genre": (engine.fold(it.get("genres")) or [None])[0], "coll": None})
    out.sort(key=lambda r: -r["g"])
    return out


def card(r, ctx, seen):
    fits = [{"id": m["id"], "name": m["name"], "fit": r["fits"][m["id"]]} for m in ctx]
    out = {**{f: r["it"].get(f) for f in CARD}, "score": round(r["g"], 3), **describe(fits)}
    if seen == "allow":
        out["seen_by"] = r["seen_by"]
    return out


def _collections(recs):
    """Collection of each film, from TMDB answers already cached (the members' builds fetched their best films)."""
    for r in recs:
        if r["key"][0] == "movie":
            d = db.cache_get(f"/movie/{r['key'][1]}?append_to_response=keywords,credits,external_ids", 30 * tmdb.DAY) or {}
            c = d.get("belongs_to_collection")
            r["coll"] = c.get("id") if isinstance(c, dict) else None


async def _trending(kind):
    kinds = [kind] if kind in ("movie", "tv") else ["movie", "tv"]
    res = await asyncio.gather(*[tmdb.get(f"/trending/{mt}/week", {}, ttl=tmdb.DAY) for mt in kinds])
    return [it for mt, b in zip(kinds, res) for it in (tmdb.compact(x, mt) for x in b.get("results") or [] if x.get("id"))
            if engine.passes_floor(it)]


async def group_rows(ctx, kind, seen):
    pool = [it for m in ctx for r in m["rows"] for it in r["items"] if kind == "all" or it["type"] == kind]
    recs = score(ctx, pool, seen)
    rows, used = [], set()

    def add(rid, title, picked, subtitle="", n=20):
        picked = picked[:n]
        if len(picked) >= 4:
            rows.append({"id": rid, "title": title, "subtitle": subtitle, "items": [card(r, ctx, seen) for r in picked]})
            return {r["key"] for r in picked}
        return set()

    fresh = lambda r: r["key"] not in used
    for mt, rid, title in (("movie", "top-movies", "Top films for all of you"), ("tv", "top-tv", "Top series for all of you")):
        if kind in ("all", mt):
            cands = [r for r in recs if r["key"][0] == mt][:120]
            _collections(cands)
            add(rid, title, fair_pick(cands, 20), "Taking turns, so nobody compromises on every pick")
    used |= add("everyone", "Everyone's picks", [r for r in recs if min(r["fits"].values()) >= 0.75], "A strong match for every one of you")
    if differ_clearly(recs):
        for m in ctx:
            mine = [r for r in recs if fresh(r) and r["fits"][m["id"]] >= 0.85
                    and all(v >= 0.45 for u, v in r["fits"].items() if u != m["id"])]
            used |= add(f"turn-{m['id']}", f"{m['name']}'s turn", mine, "Their favourites that the rest of you should enjoy")
    shared = [g for g in engine.GENRES if all(m["model"].get("genre_aff", {}).get(str(g), 0) > 0.2 for m in ctx)]
    shared.sort(key=lambda g: -min(m["model"]["genre_aff"][str(g)] for m in ctx))
    for g in shared[:3]:
        used |= add(f"common-{g}", f"{engine.GENRES[g]} you all like",
                    [r for r in recs if fresh(r) and g in engine.fold(r["it"].get("genres")) and r["g"] >= 0.4])
    if seen == "allow":
        def rest(r):   # how well it suits the people who have not seen it
            fits = [r["fits"][m["id"]] for m in ctx if r["key"] not in m["hidden"]]
            return sum(fits) / len(fits)
        some = sorted([r for r in recs if fresh(r) and 0 < r["seen_by"] < len(ctx) and rest(r) >= 0.6], key=lambda r: -rest(r))
        used |= add("seen-some", "Seen by some of you, great for the rest", some)
    try:
        trend = [r for r in score(ctx, await _trending(kind), seen) if fresh(r) and r["g"] >= 0.45]
        used |= add("trending", "Trending this week, for all of you", trend, "Popular right now, ordered for your group")
    except Exception as e:   # TMDB not answering: the row is simply left out
        print(f"[party] trending row skipped: {e}", flush=True)
    return rows


# ---------------------------------------------------------------- parties and members
def _members(pid):
    return db.q("SELECT m.user_id, u.name FROM party_members m LEFT JOIN users u ON u.id = m.user_id "
                "WHERE m.party_id=? ORDER BY m.joined, m.rowid", (pid,))


def _out(p, me, code=False):
    out = {"id": p["id"], "name": p["name"], "owner": p["owner_id"] == me["user_id"],
           "members": [{"id": m["user_id"], "name": m["name"] or "Someone", "me": m["user_id"] == me["user_id"]}
                       for m in _members(p["id"])], "created": p["created"]}
    if code and p["owner_id"] == me["user_id"]:
        out["code"] = p["code"]
    return out


def _mine(pid, me):
    """The party, if the caller is in it. Anyone else gets the same 404 as for a party that does not exist."""
    p = db.one("SELECT p.* FROM parties p JOIN party_members m ON m.party_id = p.id WHERE p.id=? AND m.user_id=?",
               (str(pid), me["user_id"]))
    if not p:
        raise HTTPException(404, "No such group")
    return p


def _owned(pid, me):
    p = _mine(pid, me)
    if p["owner_id"] != me["user_id"]:
        raise HTTPException(403, "Only the person who runs this group can do that")
    return p


def _name(value):
    name = value.strip() if isinstance(value, str) else ""
    if not 1 <= len(name) <= 40:
        raise HTTPException(400, "Give the group a name of 1 to 40 characters")
    return name


def _room_for_me(me):
    if db.one("SELECT COUNT(*) c FROM party_members WHERE user_id=?", (me["user_id"],))["c"] >= MAX_PARTIES:
        raise HTTPException(400, f"You are in {MAX_PARTIES} groups already. Leave one first.")


def _forget(pid):
    for k in [k for k in _cache if k[0] == pid]:
        _cache.pop(k, None)


def leave(pid, uid):
    """Take a person out of a party. The longest-standing member takes over from an owner; an empty party goes."""
    db.run("DELETE FROM party_members WHERE party_id=? AND user_id=?", (pid, uid))
    left = _members(pid)
    if not left:
        db.run("DELETE FROM parties WHERE id=?", (pid,))
    elif db.one("SELECT 1 FROM parties WHERE id=? AND owner_id=?", (pid, uid)):
        db.run("UPDATE parties SET owner_id=? WHERE id=?", (left[0]["user_id"], pid))
    _forget(pid)


def leave_all(uid):
    for r in db.q("SELECT party_id FROM party_members WHERE user_id=?", (uid,)):
        leave(r["party_id"], uid)


@router.get("/api/party")
async def list_parties(me=Depends(extras.current)):
    ps = db.q("SELECT p.* FROM parties p JOIN party_members m ON m.party_id = p.id WHERE m.user_id=? ORDER BY p.created",
              (me["user_id"],))
    return {"parties": [_out(p, me) for p in ps]}


@router.post("/api/party")
async def create_party(body: dict = Body(...), me=Depends(extras.current)):
    name = _name(body.get("name"))
    _room_for_me(me)
    pid, now = secrets.token_urlsafe(9), time.time()
    db.run("INSERT INTO parties(id, name, owner_id, code, created) VALUES(?,?,?,?,?)",
           (pid, name, me["user_id"], secrets.token_urlsafe(16), now))
    db.run("INSERT INTO party_members(party_id, user_id, joined) VALUES(?,?,?)", (pid, me["user_id"], now))
    return _out(_mine(pid, me), me, code=True)


def _by_code(code):
    p = db.one("SELECT * FROM parties WHERE code=?", (code,)) if isinstance(code, str) and 16 <= len(code) <= 64 else None
    if not p:
        raise HTTPException(404, "That invite is not valid any more")
    return p


@router.get("/api/party/invite/{code}")
async def invite(code: str, me=Depends(extras.current)):
    """What a person would join, so they can decide before joining."""
    p = _by_code(code)
    ms = _members(p["id"])
    owner = db.one("SELECT name FROM users WHERE id=?", (p["owner_id"],))
    return {"id": p["id"], "name": p["name"], "owner_name": (owner and owner["name"]) or "Someone",
            "members": [m["name"] or "Someone" for m in ms], "member": any(m["user_id"] == me["user_id"] for m in ms),
            "full": len(ms) >= MAX_MEMBERS}


@router.post("/api/party/join")
async def join(body: dict = Body(...), me=Depends(extras.current)):
    p = _by_code(body.get("code"))
    ms = _members(p["id"])
    if not any(m["user_id"] == me["user_id"] for m in ms):
        if len(ms) >= MAX_MEMBERS:
            raise HTTPException(400, f"This group is full ({MAX_MEMBERS} people)")
        _room_for_me(me)
        db.run("INSERT OR IGNORE INTO party_members(party_id, user_id, joined) VALUES(?,?,?)", (p["id"], me["user_id"], time.time()))
        _forget(p["id"])
    return _out(p, me, code=True)


@router.get("/api/party/{pid}")
async def get_party(pid: str, me=Depends(extras.current)):
    return _out(_mine(pid, me), me, code=True)


@router.post("/api/party/{pid}")
async def edit_party(pid: str, body: dict = Body(...), me=Depends(extras.current)):
    p = _owned(pid, me)
    if "name" in body:
        db.run("UPDATE parties SET name=? WHERE id=?", (_name(body.get("name")), p["id"]))
    if "renew_code" in body and extras.as_bool(body.get("renew_code"), "renew_code"):
        db.run("UPDATE parties SET code=? WHERE id=?", (secrets.token_urlsafe(16), p["id"]))
    if body.get("remove") is not None:
        uid = str(body.get("remove"))
        if uid == me["user_id"]:
            raise HTTPException(400, "To leave your own group, use Leave")
        if not db.one("SELECT 1 FROM party_members WHERE party_id=? AND user_id=?", (p["id"], uid)):
            raise HTTPException(404, "That person is not in this group")
        leave(p["id"], uid)
    return _out(_mine(pid, me), me, code=True)


@router.post("/api/party/{pid}/leave")
async def leave_party(pid: str, me=Depends(extras.current)):
    leave(_mine(pid, me)["id"], me["user_id"])
    return {"ok": True}


@router.delete("/api/party/{pid}")
async def delete_party(pid: str, me=Depends(extras.current)):
    p = _owned(pid, me)
    db.run("DELETE FROM party_members WHERE party_id=?", (p["id"],))
    db.run("DELETE FROM parties WHERE id=?", (p["id"],))
    _forget(p["id"])
    return {"ok": True}


# ---------------------------------------------------------------- picks
def _present(p, wanted):
    ids = [m["user_id"] for m in _members(p["id"])]
    present = [u for u in ids if u in set(wanted)] if wanted else ids
    if len(present) < 2:
        raise HTTPException(400, "Choose at least two people who are watching")
    return present


def _seen(value):
    value = value or "hide"
    if value not in ("hide", "allow"):
        raise HTTPException(400, "seen is hide or allow")
    return value


def _thin(uid, model=None):
    """Too little taste data to say much: no film-model evidence and few likes. Such a member still counts."""
    liked = db.one("SELECT COUNT(DISTINCT media_type || tmdb_id) c FROM signals WHERE user_id=? AND weight > 0.15", (uid,))["c"]
    return liked < 4 or (liked < 10 and not (model or {}).get("trained"))


@router.get("/api/party/{pid}/recs")
async def party_recs(pid: str, present: str = "", kind: str = Query("all", alias="type"), seen: str = "hide",
                     me=Depends(extras.current)):
    p = _mine(pid, me)
    if kind not in ("all", "movie", "tv"):
        raise HTTPException(400, "type is all, movie or tv")
    seen = _seen(seen)
    ids = _present(p, [x for x in present.split(",") if x])
    sig = {r["id"]: r["sigver"] for r in db.q(f"SELECT id, sigver FROM users WHERE id IN ({','.join('?' * len(ids))})", ids)}
    key = (p["id"], tuple(sorted(ids)), kind, seen, tuple(sig.get(u) for u in sorted(ids)))
    now = time.time()
    for k in [k for k, v in _cache.items() if now - v["at"] > CACHE_TTL]:
        _cache.pop(k, None)
    hit = _cache.get(key)
    if not hit:
        ctx = await context(ids)
        hit = {"rows": await group_rows(ctx, kind, seen), "at": now,
               "thin": {m["id"]: _thin(m["id"], m["model"]) for m in ctx}}
        _cache[key] = hit
    members = [{"id": m["user_id"], "name": m["name"] or "Someone", "me": m["user_id"] == me["user_id"],
                "thin": hit["thin"].get(m["user_id"], _thin(m["user_id"]))} for m in _members(p["id"])]
    return {"rows": hit["rows"], "members": members, "present": ids, "built_at": hit["at"]}


@router.post("/api/party/{pid}/moodpick")
async def party_moodpick(pid: str, body: dict = Body(...), me=Depends(extras.current)):
    """Discover by mood for the people present: the same search as /api/moodpick, ranked for the group."""
    p = _mine(pid, me)
    ids = _present(p, extras.as_str_list(body.get("present"), "present", MAX_MEMBERS * 4))
    seen = _seen(body.get("seen"))
    ctx = await context(ids)

    async def rank(items):
        return [card(r, ctx, seen) for r in score(ctx, items, seen)[:120]]
    return await extras.moodpick_with(body, lambda moods, f, types: extras._mood_search(me, moods, f, types, rank=rank))
