"""Group watch: the scoring maths, the party routes, privacy between members, and seen=hide/allow.

    python scripts/test_party.py

Runs the app in-process (FastAPI's TestClient) on a copy of the local database (an empty one when there is none),
with made-up people for the party routes. The group picks are checked with two real people from the copy when it
has them; those need the TMDB answers cached in the database, or TMDB. Remux is never contacted and the real
database is never changed. Plain asserts; the first failure stops the run with a non-zero exit code.
"""
import asyncio
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = Path(os.environ.get("DATA_DIR", ROOT / "data")) / "swiftrecs.db"
TMP = Path(tempfile.mkdtemp(prefix="swiftrecs-party-"))
if SRC.is_file():
    with sqlite3.connect(f"file:{SRC.as_posix()}?mode=ro", uri=True) as src, sqlite3.connect(TMP / "swiftrecs.db") as dst:
        src.backup(dst)
    dst.close()
os.environ["DATA_DIR"] = str(TMP)
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import db, engine, main, party, tmdb  # noqa: E402  (after DATA_DIR is set)


class Client(TestClient):
    def request(self, *args, **kw):
        # Outside a `with` block (which would start the Remux sync) each request runs in an event loop of its own,
        # so TMDB connections kept open by an earlier request cannot be reused.
        tmdb._client = httpx.AsyncClient(base_url=tmdb._client.base_url, timeout=20)
        tmdb._sem = asyncio.Semaphore(16)
        return super().request(*args, **kw)

PASSED = []
CARD_KEYS = set(party.CARD) | {"score", "match", "fits", "best_for", "differs", "tag", "why", "seen_by"}


def ok(name):
    PASSED.append(name)
    print("PASS", name)


def person(uid, name=None, admin=0):
    """A signed-in client; made-up people are added, real ones (name=None) only get a session."""
    if name:
        db.run("INSERT OR REPLACE INTO users(id, name, is_admin, app_admin, onboarded) VALUES(?,?,?,?,1)", (uid, name, admin, admin))
    db.run("INSERT OR REPLACE INTO sessions(sid, user_id, remux_token, created) VALUES(?,?,'tok',0)", (f"sid-{uid}", uid))
    c = Client(main.app)   # not used as a context manager, so the sync loops never start
    c.cookies.set(main.COOKIE, f"sid-{uid}")
    return c


def maths():
    assert party.percentile([1, 2, 3, 4, 5], 0.9) == 4.6 and party.percentile([], 0.9) == 0.0
    assert party.anchor_of([0.1, 0.2]) == 0.3 and party.anchor_of([]) == 0.3, "anchor floor"
    assert party.fit_of(2, 1) == 1 and party.fit_of(-1, 1) == 0 and party.fit_of(0.6, 1.2) == 0.5
    assert abs(party.group_score([1, 0.5]) - 0.65) < 1e-9
    assert [party.level(x) for x in (0.85, 0.65, 0.45, 0.2)] == ["love", "like", "ok", "no"]
    ok("fit, anchor, group score and levels")

    f = lambda *vals: [{"id": f"u{i}", "name": "ABCDE"[i], "fit": v} for i, v in enumerate(vals)]
    d = party.describe(f(0.9, 0.8))
    assert d["tag"] == "Everyone's pick" and d["match"] == 83 and d["why"] == "A strong match for all of you"
    assert d["fits"][0] == {"id": "u0", "name": "A", "fit": 0.9, "level": "love"}
    d = party.describe(f(0.6, 0.7))
    assert d["tag"] == "Safe bet" and d["best_for"] is None and d["differs"] is None
    d = party.describe(f(0.95, 0.5))
    assert d["best_for"] == "A" and d["differs"] == {"name": "B", "dir": "less"} and d["tag"] == "Best for A"
    assert d["why"] == "A will love it; a stretch for B", d["why"]
    d = party.describe(f(0.9, 0.85, 0.3))
    assert d["differs"] == {"name": "C", "dir": "less"} and d["tag"] == "A stretch for C"
    assert d["why"] == "A and B will love it; a stretch for C", d["why"]
    d = party.describe(f(0.95, 0.4, 0.45))
    assert d["best_for"] == "A" and d["differs"] == {"name": "A", "dir": "more"} and d["tag"] == "Best for A"
    d = party.describe(f(0.5, 0.45))
    assert d["best_for"] is None and d["differs"] is None and d["tag"] is None and d["why"] == "Worth a try for the group"
    d = party.describe(f(0.7, 0.6, 0.62))
    assert d["tag"] == "Safe bet"
    for d in (party.describe(f(*v)) for v in ((0.3, 0.9), (0.1, 0.2, 0.95, 0.5), (1, 1, 1, 0))):
        assert d["why"] and d["why"][0].isupper() and "liked" not in d["why"]
    ok("tags, best_for, differs and the sentence")

    # Fair turns: A-leaning titles all score a little higher, so plain sorting would hand A every pick.
    cands = [{"key": ("movie", i), "g": 0.65, "fits": {"a": 1.0, "b": 0.5}, "genre": None, "coll": None} for i in range(20)]
    cands += [{"key": ("movie", 100 + i), "g": 0.62, "fits": {"a": 0.5, "b": 0.9}, "genre": None, "coll": None} for i in range(20)]
    plain = sorted(cands, key=lambda c: -c["g"])[:10]
    fair = party.fair_pick(cands, 10)
    avg = lambda rows, u: sum(c["fits"][u] for c in rows) / len(rows)
    assert avg(plain, "b") == 0.5 and len(fair) == 10
    assert avg(fair, "b") >= 0.65 and abs(avg(fair, "a") - avg(fair, "b")) <= 0.25, (avg(fair, "a"), avg(fair, "b"))
    assert fair[1]["fits"]["b"] > 0.8, "b did not get the second pick"
    ok(f"fair turns never starve a member (b's average fit {avg(plain, 'b'):.2f} plain -> {avg(fair, 'b'):.2f})")

    same = [{"key": ("movie", i), "g": 1 - i / 100, "fits": {"a": 0.8, "b": 0.8}, "genre": 35, "coll": None} for i in range(10)]
    other = [{"key": ("movie", 50 + i), "g": 0.5, "fits": {"a": 0.8, "b": 0.8}, "genre": i, "coll": None} for i in range(10)]
    row = party.fair_pick(same + other, 10)
    assert sum(c["genre"] == 35 for c in row) == 3, "more than three of one genre in ten"
    coll = [{"key": ("movie", i), "g": 1 - i / 100, "fits": {"a": 0.8, "b": 0.8}, "genre": i, "coll": 7 if i < 3 else None} for i in range(8)]
    assert sum(c["coll"] == 7 for c in party.fair_pick(coll, 8)) == 1, "two films of one collection in a row"
    ok("variety: three of a genre per ten, one film per collection")


def routes():
    a, b, c = person("pa", "Alice", admin=1), person("pb", "Bob"), person("pc", "Cara")
    for bad in ("", "   ", "x" * 41, 5, None):
        assert a.post("/api/party", json={"name": bad}).status_code == 400, f"name {bad!r} accepted"
    r = a.post("/api/party", json={"name": "  Movie night  "})
    assert r.status_code == 200, r.text
    p = r.json()
    pid, code = p["id"], p["code"]
    assert p["name"] == "Movie night" and p["owner"] is True and len(code) >= 16
    assert p["members"] == [{"id": "pa", "name": "Alice", "me": True}]
    assert [x["id"] for x in a.get("/api/party").json()["parties"]] == [pid] and b.get("/api/party").json()["parties"] == []
    assert "code" not in a.get("/api/party").json()["parties"][0]
    ok("create a party; only the creator is in it")

    for method, path, body in (("GET", f"/api/party/{pid}", None), ("POST", f"/api/party/{pid}", {"name": "x"}),
                               ("POST", f"/api/party/{pid}/leave", None), ("DELETE", f"/api/party/{pid}", None),
                               ("GET", f"/api/party/{pid}/recs", None), ("POST", f"/api/party/{pid}/moodpick", {"moods": ["laugh"]}),
                               ("GET", "/api/party/nope/recs", None)):
        r = b.request(method, path, json=body)
        assert r.status_code == 404, f"non-member {method} {path} -> {r.status_code}"
    assert TestClient(main.app).get("/api/party").status_code == 401
    ok("a non-member gets 404 on every party route")

    inv = b.get(f"/api/party/invite/{code}").json()
    assert inv == {"id": pid, "name": "Movie night", "owner_name": "Alice", "members": ["Alice"], "member": False, "full": False}, inv
    assert b.get("/api/party/invite/not-a-real-code-at-all").status_code == 404
    assert b.post("/api/party/join", json={"code": "not-a-real-code-at-all"}).status_code == 404
    assert b.post("/api/party/join", json={"code": 5}).status_code == 404
    j = b.post("/api/party/join", json={"code": code}).json()
    assert [m["name"] for m in j["members"]] == ["Alice", "Bob"] and j["owner"] is False and "code" not in j
    assert len(b.post("/api/party/join", json={"code": code}).json()["members"]) == 2, "joining twice added twice"
    assert b.get(f"/api/party/invite/{code}").json()["member"] is True
    assert "code" not in b.get(f"/api/party/{pid}").json() and a.get(f"/api/party/{pid}").json()["code"] == code
    ok("invite preview, join (idempotent); the code is shown to the owner only")

    assert b.post(f"/api/party/{pid}", json={"name": "Mine now"}).status_code == 403
    assert b.post(f"/api/party/{pid}", json={"renew_code": True}).status_code == 403
    assert b.post(f"/api/party/{pid}", json={"remove": "pa"}).status_code == 403
    assert b.delete(f"/api/party/{pid}").status_code == 403
    assert a.post(f"/api/party/{pid}", json={"name": "Friday films"}).json()["name"] == "Friday films"
    assert a.post(f"/api/party/{pid}", json={"name": ""}).status_code == 400
    new = a.post(f"/api/party/{pid}", json={"renew_code": True}).json()["code"]
    assert new != code and len(new) >= 16
    assert c.get(f"/api/party/invite/{code}").status_code == 404 and c.post("/api/party/join", json={"code": code}).status_code == 404
    c.post("/api/party/join", json={"code": new})
    assert a.post(f"/api/party/{pid}", json={"remove": "nobody"}).status_code == 404
    assert a.post(f"/api/party/{pid}", json={"remove": "pa"}).status_code == 400
    assert [m["id"] for m in a.post(f"/api/party/{pid}", json={"remove": "pc"}).json()["members"]] == ["pa", "pb"]
    assert c.get(f"/api/party/{pid}").status_code == 404, "a removed member still sees the party"
    ok("owner-only rename, renew (old code dead) and remove")

    assert a.get(f"/api/party/{pid}/recs?present=pa").status_code == 400, "one person present"
    assert a.get(f"/api/party/{pid}/recs?present=pa,zz").status_code == 400, "an outsider counted as present"
    assert a.get(f"/api/party/{pid}/recs?type=music").status_code == 400
    assert a.get(f"/api/party/{pid}/recs?seen=maybe").status_code == 400
    ok("recs need two people present; bad type and seen refused")

    others = [person(f"p{i}", f"Member {i}") for i in range(1, 8)]
    for o in others[:6]:
        assert o.post("/api/party/join", json={"code": new}).status_code == 200
    assert others[6].get(f"/api/party/invite/{new}").json()["full"] is True
    r = others[6].post("/api/party/join", json={"code": new})
    assert r.status_code == 400 and "full" in r.json()["detail"], r.text
    assert len(a.get(f"/api/party/{pid}").json()["members"]) == party.MAX_MEMBERS
    for i in range(party.MAX_PARTIES):
        assert others[6].post("/api/party", json={"name": f"G{i}"}).status_code == 200
    assert others[6].post("/api/party", json={"name": "one more"}).status_code == 400, "13th party allowed"
    ok(f"at most {party.MAX_MEMBERS} people per party and {party.MAX_PARTIES} parties per person")

    assert a.post(f"/api/party/{pid}/leave").json() == {"ok": True}
    assert a.get(f"/api/party/{pid}").status_code == 404
    assert b.get(f"/api/party/{pid}").json()["owner"] is True, "ownership did not pass to the longest-standing member"
    for o in others[:6]:
        o.post(f"/api/party/{pid}/leave")
    b.post(f"/api/party/{pid}/leave")
    assert not db.one("SELECT 1 FROM parties WHERE id=?", (pid,)) and not db.one("SELECT 1 FROM party_members WHERE party_id=?", (pid,))
    ok("leaving passes ownership on; the last one out deletes the party")

    q = c.post("/api/party", json={"name": "Two"}).json()
    b.post("/api/party/join", json={"code": q["code"]})
    assert c.delete(f"/api/party/{q['id']}").json() == {"ok": True}
    assert b.get(f"/api/party/{q['id']}").status_code == 404 and not db.one("SELECT 1 FROM party_members WHERE party_id=?", (q["id"],))
    q = c.post("/api/party", json={"name": "Three"}).json()
    b.post("/api/party/join", json={"code": q["code"]})
    assert a.post("/api/admin/reset-user", json={"user_id": "pc"}).status_code == 200
    assert c.get("/api/party").json()["parties"] == [] and b.get(f"/api/party/{q['id']}").json()["owner"] is True
    ok("owner deletes a party; an admin reset takes the person out of their parties")

    old, new_id = "0123456789abcdef0123456789abcdef", "01234567-89ab-cdef-0123-456789abcdef"
    db.run("INSERT INTO users(id, name) VALUES(?, 'Dup')", (old,))
    db.run("INSERT INTO parties(id, name, owner_id, code, created) VALUES('dp', 'Dup party', ?, 'dup-code-dup-code-dup', 0)", (old,))
    db.run("INSERT INTO party_members(party_id, user_id, joined) VALUES('dp', ?, 0)", (old,))
    db._merge_duplicate_users()
    assert db.one("SELECT owner_id FROM parties WHERE id='dp'")["owner_id"] == new_id
    assert db.one("SELECT user_id FROM party_members WHERE party_id='dp'")["user_id"] == new_id
    assert db.q("PRAGMA user_version")[0][0] == db.SCHEMA_VERSION == 11
    ok("a person saved under two forms of their id keeps their parties; schema version 11")


def walk(x, key=""):
    """Every leaf value of a JSON answer with the name of the field holding it."""
    if isinstance(x, dict):
        for k, v in x.items():
            yield from walk(v, k)
    elif isinstance(x, list):
        for v in x:
            yield from walk(v, key)
    else:
        yield key, x


def picks():
    real = [r["user_id"] for r in db.q("SELECT user_id, COUNT(*) n FROM signals WHERE weight > 0.15 GROUP BY user_id "
                                       "HAVING n >= 3 ORDER BY n DESC")][:2]
    if len(real) < 2:
        print("SKIP group picks: fewer than two people in the database have rated anything")
        return
    u1, u2 = real
    names = {u: (db.one("SELECT name FROM users WHERE id=?", (u,))["name"] or "Someone") for u in real}
    a, b = person(u1), person(u2)
    p = a.post("/api/party", json={"name": "Real"}).json()
    b.post("/api/party/join", json={"code": p["code"]})
    url = f"/api/party/{p['id']}/recs"
    r = a.get(url)
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["present"] == [u1, u2] and {m["id"] for m in res["members"]} == {u1, u2}
    assert all(set(m) == {"id", "name", "me", "thin"} for m in res["members"])
    assert [m["me"] for m in res["members"] if m["id"] == u1] == [True]
    rows = res["rows"]
    ids = [x["id"] for x in rows]
    print("     rows:", ", ".join(f"{x['id'].split('-')[0]}({len(x['items'])})" for x in rows))
    assert rows and len(ids) == len(set(ids)) and all(len(x["items"]) >= 4 for x in rows)
    hidden = engine.hidden_keys(u1) | engine.hidden_keys(u2)
    placed = {}
    for x in rows:
        for it in x["items"]:
            k = (it["type"], it["id"])
            assert k not in hidden, f"{it['title']} was seen by someone present (seen=hide)"
            assert set(it) <= CARD_KEYS and "seen_by" not in it, set(it) - CARD_KEYS
            assert [f["id"] for f in it["fits"]] == [u1, u2] and all(set(f) == {"id", "name", "fit", "level"} for f in it["fits"])
            assert all(0 <= f["fit"] <= 1 for f in it["fits"]) and isinstance(it["match"], int) and 0 <= it["match"] <= 100
            assert it["why"] and "because" not in it["why"].lower() and "liked" not in it["why"].lower()
            if not x["id"].startswith("top-"):
                assert placed.setdefault(k, x["id"]) == x["id"], f"{it['title']} in {placed[k]} and {x['id']}"
            if x["id"] == "everyone":
                assert min(f["fit"] for f in it["fits"]) >= 0.75
    assert "rewatch" not in ids
    ok("group rows: nothing anyone present has seen, documented fields only, no title in two rows")

    # Privacy: nothing in A's answers names a title B rated or watched, other than as a recommended card's title.
    theirs = set()
    for s in db.q("SELECT DISTINCT media_type, tmdb_id FROM signals WHERE user_id=?", (u2,)):
        d = db.cache_get(f"/{s['media_type']}/{s['tmdb_id']}?append_to_response=keywords,credits,external_ids", 10 ** 9) or {}
        t = d.get("title") or d.get("name")
        if t and len(t) >= 4:
            theirs.add(t.lower())
    answers = [res, a.get(url + "?seen=allow").json(), a.get("/api/party").json(), a.get(f"/api/party/{p['id']}").json(),
               a.get(f"/api/party/invite/{p['code']}").json()]
    own = {"title", "overview", "poster", "backdrop", "date", "lang", "type", "id", "code"}   # a card's own data
    numeric = {"id", "year", "genres", "vote", "votes", "pop", "score", "match", "fit", "seen_by", "created", "built_at"}
    checked = 0
    for ans in answers:
        strings = [(k, t) for k, t in walk(ans) if isinstance(t, str)]
        strings += [("row", x[f]) for x in ans.get("rows", []) for f in ("title", "subtitle")]
        for key, text in strings:
            if key in own:
                continue
            checked += 1
            low = text.lower()
            leak = next((t for t in theirs if t in low and t not in names[u2].lower() and t not in names[u1].lower()), None)
            assert not leak, f"{key} {text!r} names {leak!r}, a title the other person rated or watched"
        for key, v in walk(ans):
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                assert key in numeric, f"undocumented number {key}={v}: could carry someone's ratings"
    for row in rows:
        for it in row["items"]:
            assert abs(it["score"] - party.group_score([f["fit"] for f in it["fits"]])) < 0.01, "score is not the group score"
    print(f"     {checked} texts checked against {len(theirs)} titles the other person rated or watched")
    ok("privacy: no answer to A carries B's titles, ratings or history beyond the documented per-title fits")

    allow = a.get(url + "?seen=allow").json()
    items = [it for x in allow["rows"] for it in x["items"]]
    assert items and all(isinstance(it["seen_by"], int) and 0 <= it["seen_by"] < 2 for it in items), "seen_by missing or seen by all"
    for it in items:
        k = (it["type"], it["id"])
        assert it["seen_by"] == (k in engine.hidden_keys(u1)) + (k in engine.hidden_keys(u2))
    for x in allow["rows"]:
        if x["id"] == "seen-some":
            assert all(it["seen_by"] == 1 for it in x["items"])
    print(f"     seen=allow: {sum(it['seen_by'] > 0 for it in items)} cards seen by one of the two; rows {[x['id'].split('-')[0] for x in allow['rows']]}")
    ok("seen=allow keeps titles one person has seen, with a count only; seen=hide drops them")

    again = a.get(url).json()
    assert again["built_at"] == res["built_at"], "second load was not served from the cache"
    db.bump(u2)
    assert a.get(url).json()["built_at"] != res["built_at"], "a member's new rating did not refresh the picks"
    assert a.get(url + "?type=tv").json()["rows"] and all(it["type"] == "tv" for x in a.get(url + "?type=tv").json()["rows"] for it in x["items"])
    assert a.get(url + f"?present={u1},{u2},someone-else").json()["present"] == [u1, u2]
    ok("cached per party and present people; any member's change rebuilds it; type filter")

    r = a.post(f"/api/party/{p['id']}/moodpick", json={"moods": ["laugh"], "present": [u1, u2]})
    assert r.status_code == 200, r.text
    mp = r.json()
    assert {"items", "all", "dropped"} <= set(mp)
    for it in mp["items"]:
        assert set(it) <= CARD_KEYS and "match" in it and len(it["fits"]) == 2 and (it["type"], it["id"]) not in hidden
    assert [it["score"] for it in mp["items"]] == sorted([it["score"] for it in mp["items"]], reverse=True)
    assert a.post(f"/api/party/{p['id']}/moodpick", json={"moods": ["laugh"], "present": [u1]}).status_code == 400
    assert a.post(f"/api/party/{p['id']}/moodpick", json={"moods": 5}).status_code == 400
    print(f"     group mood pick: {len(mp['items'])} titles")
    ok("group mood pick: same answer shape as /api/moodpick, ranked for the group")


try:
    maths()
    routes()
    picks()
    print(f"\n{len(PASSED)} checks passed")
finally:
    try:
        db._conn.close()
    except Exception:
        pass
    shutil.rmtree(TMP, ignore_errors=True)
