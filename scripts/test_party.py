"""Group watch: the scoring maths, the party routes, privacy between members, and seen=hide/allow.

    python scripts/test_party.py

Runs the app in-process (FastAPI's TestClient) on a copy of the local database (an empty one when there is none),
with made-up people for the party routes. The group picks are checked with two real people from the copy when it
has them; those need the TMDB answers cached in the database, or TMDB. Remux is never contacted and the real
database is never changed. Plain asserts; the first failure stops the run with a non-zero exit code.
"""
import asyncio
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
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

from app import db, engine, extras, main, party, tmdb  # noqa: E402  (after DATA_DIR is set)


class Client(TestClient):
    def request(self, *args, **kw):
        # Outside a `with` block (which would start the Remux sync) each request runs in an event loop of its own,
        # so TMDB connections kept open by an earlier request cannot be reused.
        tmdb._client = httpx.AsyncClient(base_url=tmdb._client.base_url, timeout=20)
        tmdb._sem = asyncio.Semaphore(16)
        return super().request(*args, **kw)

PASSED = []
# Everything that is a person's own: what they rated, watched, saved or set. A party must never write to any of it.
PERSONAL = (("signals", "user_id"), ("plays", "user_id"), ("events", "user_id"), ("aspects", "user_id"),
            ("users", "id"), ("user_lists", "user_id"))
CARD_KEYS = set(party.CARD) | {"score", "match", "fits", "best_for", "differs", "tag", "why", "seen_by", "party_votes",
                               "works", "works_line", "reasons"}
ROW_KEYS = {"id", "kind", "title", "subtitle", "why", "items"}
KINDS = {"wanted", "top", "everyone", "because", "blend", "turn", "most", "genre", "lang", "new", "gems", "seen-some", "trending"}


def ok(name):
    PASSED.append(name)
    print("PASS", name)


def person(uid, name=None, admin=0):
    """A signed-in client; made-up people are added, real ones (name=None) only get a session."""
    if name:
        db.run("INSERT OR REPLACE INTO users(id, name, is_admin, app_admin, onboarded) VALUES(?,?,?,?,1)", (uid, name, admin, admin))
    db.run("INSERT OR REPLACE INTO sessions(sid, user_id, remux_token, created) VALUES(?,?,'tok',?)", (f"sid-{uid}", uid, int(time.time())))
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
    assert p["name"] == "Movie night" and p["owner"] is True and len(code) >= 16 and p["seats"] == party.SEATS == 4
    assert p["members"] == [{"id": "pa", "name": "Alice", "me": True, "host": True, "votes": 0, "temp": False, "added": p["created"]}]
    assert p["temp"] is False
    assert [x["id"] for x in a.get("/api/party").json()["parties"]] == [pid] and b.get("/api/party").json()["parties"] == []
    assert "code" not in a.get("/api/party").json()["parties"][0]
    ok("create a party with four seats; only the creator is in it, as host")

    for method, path, body in (("GET", f"/api/party/{pid}", None), ("POST", f"/api/party/{pid}", {"name": "x"}),
                               ("POST", f"/api/party/{pid}/leave", None), ("DELETE", f"/api/party/{pid}", None),
                               ("GET", f"/api/party/{pid}/recs", None), ("POST", f"/api/party/{pid}/moodpick", {"moods": ["laugh"]}),
                               ("POST", f"/api/party/{pid}/vote", {"type": "movie", "id": 603, "vote": "want"}),
                               ("GET", f"/api/party/{pid}/ballot", None), ("GET", f"/api/party/{pid}/votes", None),
                               ("GET", "/api/party/nope/recs", None)):
        r = b.request(method, path, json=body)
        assert r.status_code == 404, f"non-member {method} {path} -> {r.status_code}"
    assert TestClient(main.app).get("/api/party").status_code == 401
    assert not db.one("SELECT 1 FROM party_votes"), "a non-member's vote was stored"
    ok("a non-member gets 404 on every party route")

    inv = b.get(f"/api/party/invite/{code}").json()
    assert inv == {"id": pid, "name": "Movie night", "owner_name": "Alice", "members": ["Alice"], "member": False,
                   "seats": 4, "full": False}, inv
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
    for q in ("rewatch=maybe", "rewatch=NONE", "rewatch=hide"):
        assert a.get(f"/api/party/{pid}/recs?{q}").status_code == 400, q
        assert a.get(f"/api/party/{pid}/ballot?{q}").status_code == 400, q
    assert a.get(f"/api/party/{pid}/ballot?type=music").status_code == 400
    for body in ({"moods": ["laugh"], "rewatch": "maybe"}, {"moods": ["laugh"], "rewatch": 1}, {"moods": ["laugh"], "seen": "maybe"}):
        assert a.post(f"/api/party/{pid}/moodpick", json=body).status_code == 400, body
    assert party._rewatch("", "") == "none" and party._rewatch(None, "hide") == "none" and party._rewatch("", "allow") == "any"
    assert party._rewatch("less", "maybe") == "less", "seen is read only when rewatch is absent"
    ok("recs need two people present; bad type, seen and rewatch refused; seen=hide|allow still read")

    # Seats: 2..8 and never fewer than the people already in; only the host changes them; a full party refuses joins.
    for bad in (1, 9, 0, -2, "x", None, True, 2.5):
        assert a.post(f"/api/party/{pid}", json={"seats": bad}).status_code == 400, f"seats {bad!r} accepted"
    assert b.post(f"/api/party/{pid}", json={"seats": 6}).status_code == 403
    assert a.post(f"/api/party/{pid}", json={"seats": 2, "name": ""}).status_code == 400
    assert a.get(f"/api/party/{pid}").json()["seats"] == 4, "a refused edit changed the seats"
    assert a.post(f"/api/party/{pid}", json={"seats": 2}).json()["seats"] == 2
    assert c.get(f"/api/party/invite/{new}").json()["full"] is True and c.get(f"/api/party/invite/{new}").json()["seats"] == 2
    r = c.post("/api/party/join", json={"code": new})
    assert r.status_code == 400 and r.json()["detail"] == "All seats are taken. Ask the host to add a seat.", r.text
    assert a.post(f"/api/party/{pid}", json={"seats": "3"}).json()["seats"] == 3
    assert c.post("/api/party/join", json={"code": new}).status_code == 200
    r = a.post(f"/api/party/{pid}", json={"seats": 2})
    assert r.status_code == 400 and "at least 3" in r.json()["detail"], r.text
    m = {x["id"]: x for x in b.get(f"/api/party/{pid}").json()["members"]}
    assert m["pa"]["host"] is True and m["pb"]["host"] is False and m["pb"]["me"] is True
    a.post(f"/api/party/{pid}", json={"remove": "pc"})
    ok("seats: four by default, 2 to 8 and at least the people in it, host only; a full party refuses to join")

    # Votes: set, change, clear; validated; counted per member; nothing stored for bad input.
    vote = lambda cl, body: cl.post(f"/api/party/{pid}/vote", json=body)
    for body in ({"type": "film", "id": 5, "vote": "want"}, {"type": "movie", "id": -1, "vote": "want"},
                 {"type": "movie", "id": 1e20, "vote": "want"}, {"type": "movie", "id": True, "vote": "want"},
                 {"type": "movie", "id": 5, "vote": "love"}, {"type": "movie", "id": 5, "vote": ["want"]},
                 {"type": "movie", "id": 5, "vote": 1}, {"type": "movie", "id": 5}):
        assert vote(a, body).status_code == 400 if "vote" in body else vote(a, body).json()["votes"] == 0, body
    assert not db.one("SELECT 1 FROM party_votes"), "a bad vote was stored"
    assert vote(a, {"type": "movie", "id": 5, "vote": "want"}).json() == {"ok": True, "votes": 1}
    assert vote(a, {"type": "movie", "id": 5, "vote": "pass"}).json() == {"ok": True, "votes": 1}, "changing a vote counted twice"
    assert vote(a, {"type": "tv", "id": 5, "vote": "want"}).json()["votes"] == 2
    assert vote(b, {"type": "movie", "id": 5, "vote": "want"}).json()["votes"] == 1
    assert db.one("SELECT vote FROM party_votes WHERE user_id='pa' AND media_type='movie' AND tmdb_id=5")["vote"] == "pass"
    assert {x["id"]: x["votes"] for x in b.get(f"/api/party/{pid}").json()["members"]} == {"pa": 2, "pb": 1}
    assert vote(a, {"type": "tv", "id": 5, "vote": None}).json() == {"ok": True, "votes": 1}
    assert vote(a, {"type": "tv", "id": 5, "vote": None}).json()["votes"] == 1, "clearing twice"
    db.many("INSERT INTO party_votes(party_id, user_id, media_type, tmdb_id, vote, ts) VALUES(?,?,?,?,?,?)",
            [(pid, "pb", "movie", 1000 + i, "pass", i) for i in range(party.MAX_VOTES - 1)])
    r = vote(b, {"type": "movie", "id": 9, "vote": "want"})
    assert r.status_code == 400 and "300" in r.json()["detail"], r.text
    assert vote(b, {"type": "movie", "id": 5, "vote": "pass"}).json()["votes"] == party.MAX_VOTES, "re-voting refused at the cap"
    assert vote(b, {"type": "movie", "id": 1000, "vote": None}).json()["votes"] == party.MAX_VOTES - 1
    db.run("DELETE FROM party_votes WHERE user_id='pb' AND tmdb_id >= 1000")
    ok(f"votes: want, pass, change, clear (null), validated, counted per member, at most {party.MAX_VOTES} each")

    # Someone the host adds without an invite: seated as temporary, taste frozen, can leave or accept themself.
    t, z = person("pt", "Tess"), person("pz", "Zed")
    assert b.get(f"/api/party/{pid}/people").status_code == 403 and b.post(f"/api/party/{pid}", json={"add": "pt"}).status_code == 403
    assert c.get(f"/api/party/{pid}/people").status_code == 404
    ppl = a.get(f"/api/party/{pid}/people").json()["people"]
    assert all(set(x) == {"id", "name"} for x in ppl) and {"pt", "pz", "pc"} <= {x["id"] for x in ppl}
    assert not {"pa", "pb"} & {x["id"] for x in ppl}, "members offered to add"
    assert [x["name"].lower() for x in ppl] == sorted(x["name"].lower() for x in ppl)
    assert a.post(f"/api/party/{pid}", json={"add": "nobody"}).status_code == 404
    assert a.post(f"/api/party/{pid}", json={"add": "pb"}).status_code == 400
    db.many("INSERT INTO party_members(party_id, user_id, joined) VALUES(?, 'pz', 0)", [(f"fake{i}",) for i in range(party.MAX_PARTIES)])
    r = a.post(f"/api/party/{pid}", json={"add": "pz"})
    assert r.status_code == 400 and r.json()["detail"] == "Zed is in too many parties already", r.text
    db.run("DELETE FROM party_members WHERE user_id='pz'")
    r = a.post(f"/api/party/{pid}", json={"add": "pt"})
    assert r.status_code == 200, r.text
    m = {x["id"]: x for x in r.json()["members"]}
    assert m["pt"]["temp"] is True and m["pa"]["temp"] is False and isinstance(m["pt"]["added"], float) and r.json()["temp"] is False
    snap = json.loads(db.one("SELECT snapshot FROM party_members WHERE party_id=? AND user_id='pt'", (pid,))["snapshot"])
    assert {"model", "rows", "langs", "hidden", "anchor"} <= set(snap)
    assert all(set(it) <= set(party.CARD) | {"score"} for r_ in snap["rows"] for it in r_["items"])
    mine_t = [x for x in t.get("/api/party").json()["parties"] if x["id"] == pid]
    assert mine_t and mine_t[0]["temp"] is True and t.get(f"/api/party/{pid}").json()["temp"] is True
    r = t.post(f"/api/party/{pid}/vote", json={"type": "movie", "id": 5, "vote": "want"})
    assert r.status_code == 400 and r.json()["detail"] == "Join the party first so your votes count", r.text
    r = a.post(f"/api/party/{pid}", json={"add": "pz"})
    assert r.status_code == 400 and r.json()["detail"] == "All seats are taken. Ask the host to add a seat.", r.text
    a.post(f"/api/party/{pid}/accept")   # the host cannot accept for them
    assert db.one("SELECT temp FROM party_members WHERE party_id=? AND user_id='pt'", (pid,))["temp"] == 1
    j = t.post(f"/api/party/{pid}/accept").json()
    assert j["temp"] is False and {x["id"]: x["temp"] for x in j["members"]}["pt"] is False
    assert db.one("SELECT snapshot FROM party_members WHERE party_id=? AND user_id='pt'", (pid,))["snapshot"] is None
    assert vote(t, {"type": "movie", "id": 5, "vote": "want"}).json()["votes"] == 1
    assert t.post(f"/api/party/{pid}/leave").json() == {"ok": True}
    a.post(f"/api/party/{pid}", json={"add": "pt"})
    assert t.post("/api/party/join", json={"code": new}).json()["temp"] is False, "joining by invite did not accept"
    assert t.post(f"/api/party/{pid}/leave").json() == {"ok": True}
    ok("host adds a person: temporary, frozen taste, seat and party limits, no votes until they accept or join; they can leave")

    others = [person(f"p{i}", f"Member {i}") for i in range(1, 8)]
    assert a.post(f"/api/party/{pid}", json={"seats": party.MAX_MEMBERS}).json()["seats"] == 8
    for o in others[:6]:
        assert o.post("/api/party/join", json={"code": new}).status_code == 200
    assert others[6].get(f"/api/party/invite/{new}").json()["full"] is True
    r = others[6].post("/api/party/join", json={"code": new})
    assert r.status_code == 400 and "seats are taken" in r.json()["detail"], r.text
    assert len(a.get(f"/api/party/{pid}").json()["members"]) == party.MAX_MEMBERS
    assert a.post(f"/api/party/{pid}", json={"seats": 7}).status_code == 400
    for i in range(party.MAX_PARTIES):
        assert others[6].post("/api/party", json={"name": f"G{i}"}).status_code == 200
    assert others[6].post("/api/party", json={"name": "one more"}).status_code == 400, "13th party allowed"
    ok(f"at most {party.MAX_MEMBERS} people per party and {party.MAX_PARTIES} parties per person")

    assert vote(others[0], {"type": "tv", "id": 7, "vote": "want"}).status_code == 200
    a.post(f"/api/party/{pid}", json={"remove": "p1"})
    assert not db.one("SELECT 1 FROM party_votes WHERE user_id='p1'"), "a removed member's votes were kept"
    assert vote(b, {"type": "tv", "id": 7, "vote": "want"}).status_code == 200 and vote(others[1], {"type": "tv", "id": 7, "vote": "pass"}).status_code == 200
    assert a.post(f"/api/party/{pid}/leave").json() == {"ok": True}
    assert a.get(f"/api/party/{pid}").status_code == 404
    assert not db.one("SELECT 1 FROM party_votes WHERE user_id='pa'"), "a member's votes outlived their leaving"
    assert b.get(f"/api/party/{pid}").json()["owner"] is True, "ownership did not pass to the longest-standing member"
    assert [x["host"] for x in b.get(f"/api/party/{pid}").json()["members"]][0] is True
    for o in others[1:6]:
        o.post(f"/api/party/{pid}/leave")
    assert not db.one("SELECT 1 FROM party_votes WHERE user_id='p2'"), "a member's votes outlived their leaving"
    b.post(f"/api/party/{pid}/leave")
    assert not db.one("SELECT 1 FROM parties WHERE id=?", (pid,)) and not db.one("SELECT 1 FROM party_members WHERE party_id=?", (pid,))
    assert not db.one("SELECT 1 FROM party_votes WHERE party_id=?", (pid,))
    ok("leaving passes ownership on and takes the person's votes; the last one out deletes the party")

    q = c.post("/api/party", json={"name": "Two"}).json()
    b.post("/api/party/join", json={"code": q["code"]})
    vote(b, {"type": "movie", "id": 5, "vote": "want"})
    assert c.delete(f"/api/party/{q['id']}").json() == {"ok": True}
    assert b.get(f"/api/party/{q['id']}").status_code == 404 and not db.one("SELECT 1 FROM party_members WHERE party_id=?", (q["id"],))
    assert not db.one("SELECT 1 FROM party_votes WHERE party_id=?", (q["id"],)), "votes outlived their party"
    q = c.post("/api/party", json={"name": "Three"}).json()
    b.post("/api/party/join", json={"code": q["code"]})
    c.post(f"/api/party/{q['id']}/vote", json={"type": "movie", "id": 5, "vote": "want"})
    db.run("INSERT INTO party_votes VALUES('gone', 'pc', 'movie', 6, 'pass', 0)")   # a stray row from a party now gone
    assert a.post("/api/admin/reset-user", json={"user_id": "pc"}).status_code == 200
    assert c.get("/api/party").json()["parties"] == [] and b.get(f"/api/party/{q['id']}").json()["owner"] is True
    assert not db.one("SELECT 1 FROM party_votes WHERE user_id='pc'"), "an admin reset kept votes"
    ok("owner deletes a party (and its votes); an admin reset takes the person and their votes out of their parties")

    old, new_id = "0123456789abcdef0123456789abcdef", "01234567-89ab-cdef-0123-456789abcdef"
    db.run("INSERT INTO users(id, name) VALUES(?, 'Dup')", (old,))
    db.run("INSERT INTO parties(id, name, owner_id, code, created) VALUES('dp', 'Dup party', ?, 'dup-code-dup-code-dup', 0)", (old,))
    db.run("INSERT INTO party_members(party_id, user_id, joined) VALUES('dp', ?, 0)", (old,))
    db.run("INSERT INTO party_votes VALUES('dp', ?, 'movie', 5, 'want', 0)", (old,))
    db._merge_duplicate_users()
    assert db.one("SELECT owner_id FROM parties WHERE id='dp'")["owner_id"] == new_id
    assert db.one("SELECT user_id FROM party_members WHERE party_id='dp'")["user_id"] == new_id
    assert db.one("SELECT user_id FROM party_votes WHERE party_id='dp'")["user_id"] == new_id
    assert db.one("SELECT seats FROM parties WHERE id='dp'")["seats"] == 4, "seats default"
    assert db.q("PRAGMA user_version")[0][0] == db.SCHEMA_VERSION == 12
    ok("a person saved under two forms of their id keeps their parties and votes; schema version 12")


def migration():
    """A version 11 database (no seats, no votes) gains both; a party of five keeps room for all five."""
    tmp = Path(tempfile.mkdtemp(prefix="swiftrecs-party-v11-"))
    try:
        with sqlite3.connect(tmp / "swiftrecs.db") as con:
            con.executescript("""
                CREATE TABLE parties(id TEXT PRIMARY KEY, name TEXT, owner_id TEXT, code TEXT UNIQUE, created REAL);
                CREATE TABLE party_members(party_id TEXT, user_id TEXT, joined REAL, PRIMARY KEY(party_id, user_id));
                INSERT INTO parties VALUES('big', 'Big', 'u0', 'big-code-big-code-big', 0), ('small', 'Small', 'u0', 'small-code-small-code', 0);
                INSERT INTO party_members VALUES('big','u0',0), ('big','u1',0), ('big','u2',0), ('big','u3',0), ('big','u4',0), ('small','u0',0);
                PRAGMA user_version = 11;""")
        con.close()
        code = ("from app import db; print(dict((r['id'], r['seats']) for r in db.q('SELECT id, seats FROM parties')), "
                "db.q('PRAGMA user_version')[0][0], bool(db.q(\"SELECT 1 FROM sqlite_master WHERE name='party_votes'\")), "
                "db.q(\"SELECT SUM(temp) s, COUNT(snapshot) n FROM party_members\")[0][:], "
                "sorted({r[0] for r in db.q('SELECT mood_mode FROM parties')}), db.q('SELECT COUNT(moods) FROM party_members')[0][0])")
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, "DATA_DIR": str(tmp), "NO_DOTENV": "1"},
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[-600:]
        assert r.stdout.strip().splitlines()[-1] == "{'big': 5, 'small': 4} 12 True (0, 0) ['host'] 0", r.stdout
        ok("upgrade to schema 12: seats = max(4, people in it), votes table, members not temporary, host chooses the mood")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def moods_and_rev():
    """Mood mode and moods: who may set what, validation, what the party object shows; rev moves with every change
    and stays put on a plain read."""
    h, g, k = person("mh", "Hana"), person("mg", "Gus"), person("mk", "Kit")
    p = h.post("/api/party", json={"name": "Moods"}).json()
    pid, url = p["id"], f"/api/party/{p['id']}"
    assert p["mood"] == {"mode": "host", "moods": [{"id": "mh", "name": "Hana", "moods": []}]} and isinstance(p["rev"], str)
    revs = [p["rev"]]

    def changed(resp, what):
        rev = (resp if isinstance(resp, dict) else resp.json())["rev"]
        assert rev != revs[-1], f"rev did not change on {what}"
        assert h.get(url).json()["rev"] == rev == h.get(url).json()["rev"], f"rev moved on a plain read after {what}"
        revs.append(rev)
    assert h.get(url).json()["rev"] == h.get(url).json()["rev"] == revs[-1], "rev changed on a plain GET"
    changed(g.post("/api/party/join", json={"code": p["code"]}), "a member joining")
    mood = lambda cl, body: cl.post(f"{url}/mood", json=body)
    r = mood(g, {"moods": ["laugh"]})
    assert r.status_code == 400 and r.json()["detail"] == "The host is choosing the mood", r.text
    for bad in ({}, {"moods": "laugh"}, {"moods": ["laugh", 5]}, {"moods": ["nope"]}, {"moods": ["laugh", "edge", "scare", "mind"]}):
        assert mood(h, bad).status_code == 400, bad
    assert mood(h, {"moods": ["laugh", "laugh", "edge"]}).json()["mood"]["moods"][0]["moods"] == ["laugh", "edge"]
    changed(h.get(url), "the host choosing moods")
    assert g.post(url, json={"mood_mode": "each"}).status_code == 403
    for bad in ("both", "", None, 1, ["each"]):
        assert h.post(url, json={"mood_mode": bad}).status_code == 400, bad
    assert h.get(url).json()["mood"]["mode"] == "host"
    changed(h.post(url, json={"mood_mode": "each"}), "the mood mode")
    j = mood(g, {"moods": ["scare"]}).json()
    assert {m["id"]: m["moods"] for m in j["mood"]["moods"]} == {"mh": ["laugh", "edge"], "mg": ["scare"]}, j["mood"]
    assert g.get(url).json()["mood"] == h.get(url).json()["mood"], "members see different moods"
    changed(j, "a member choosing moods")
    changed(mood(g, {"moods": []}), "a member clearing moods")
    assert db.one("SELECT moods FROM party_members WHERE party_id=? AND user_id='mg'", (pid,))["moods"] is None
    g.post(f"{url}/vote", json={"type": "movie", "id": 77, "vote": "want"})
    changed(h.get(url), "a vote")
    g.post(f"{url}/vote", json={"type": "movie", "id": 77, "vote": "pass"})
    changed(h.get(url), "a vote turned into a veto")
    g.post(f"{url}/vote", json={"type": "movie", "id": 77, "vote": None})
    changed(h.get(url), "a veto lifted")
    changed(h.post(url, json={"seats": 5}), "seats")
    changed(h.post(url, json={"add": "mk"}), "the host adding someone")
    r = mood(k, {"moods": ["laugh"]})
    assert r.status_code == 400 and r.json()["detail"] == "Join the party first so your choice counts", r.text
    changed(k.post(f"{url}/accept"), "a temporary member accepting")
    assert mood(k, {"moods": ["romantic"]}).status_code == 200
    changed(h.get(url), "the new member's moods")
    changed(h.post(url, json={"mood_mode": "host"}), "back to host mode")
    assert mood(k, {"moods": ["laugh"]}).status_code == 400, "a member chose in host mode"
    k.post(f"{url}/leave")
    changed(h.get(url), "a member leaving")
    # Stored moods: 400 when nobody chose any (checked before any search runs).
    mood(h, {"moods": []})
    r = h.post(f"{url}/moodpick", json={})
    assert r.status_code == 400 and r.json()["detail"] == "Nobody has chosen a mood yet", r.text
    h.post(url, json={"mood_mode": "each"})
    r = h.post(f"{url}/moodpick", json={})
    assert r.status_code == 400 and r.json()["detail"] == "Nobody has chosen a mood yet", r.text
    assert person("mo", "Out").post(f"{url}/mood", json={"moods": ["laugh"]}).status_code == 404
    h.delete(url)
    ok("mood mode: host or each, host-only switch; my moods only, validated, hidden from nobody; rev moves on every change, never on a read")

    # The combination, on made-up cards: everyone's mood first, then most, then the group score.
    ctx = [{"id": u, "name": n} for u, n in (("a", "Ann"), ("b", "Ben"), ("c", "Cy"), ("d", "Di"))]
    mk = lambda i, s, lvl="all", n=4: {"type": "movie", "id": i, "score": s, "works": {"n": n, "of": 4, "level": lvl}}
    per = {"a": ["laugh"], "b": ["laugh"], "c": ["scare"], "d": []}
    found = {("laugh",): [mk(1, 0.5), mk(2, 0.9), mk(3, 0.7)], ("scare",): [mk(1, 0.5), mk(4, 0.95)]}
    res = party.combine_moods(ctx, per, "each", found)
    assert [it["id"] for it in res["items"]] == [1, 2, 3, 4] and res["level"] == "all", res
    assert res["summary"] == "1 title fits everyone's mood"
    assert res["items"][0]["mood_fit"] == {"n": 4, "of": 4, "names": ["Ann", "Ben", "Cy", "Di"], "missing": []}
    assert res["items"][0]["mood_line"] == "Fits the mood for everyone"
    assert res["items"][1]["mood_fit"]["missing"] == ["Cy"] and res["items"][1]["mood_line"] == "Fits the mood for 3 of 4 (not Cy's)"
    assert res["items"][3]["mood_line"] == "Fits the mood for 2 of 4 (not Ann's or Ben's)"
    res = party.combine_moods(ctx, per, "each", {("laugh",): [mk(2, 0.9), mk(3, 0.7)], ("scare",): [mk(4, 0.95)]})
    assert res["level"] == "most" and res["summary"] == "Nothing fits all four moods. These fit most of you." and res["items"][0]["id"] == 2
    two = ctx[:2]
    res = party.combine_moods(two, {"a": ["laugh"], "b": ["scare"]}, "each", {("laugh",): [mk(2, 0.9)], ("scare",): [mk(4, 0.5)]})
    assert res["level"] == "some" and res["summary"] == "Nothing fits both moods. Each of these fits at least one of you."
    host = party.combine_moods(ctx, {u: ["laugh"] for u in "abcd"}, "host",
                               {("laugh",): [mk(1, 0.5, "most", 3), mk(2, 0.9, "most", 3), mk(3, 0.7)]})
    assert [it["id"] for it in host["items"]] == [2, 3, 1] and host["level"] == "all"
    assert all(it["mood_fit"]["n"] == 4 for it in host["items"]) and host["summary"] == "1 title fits the mood and works for everyone"
    assert host["items"][0]["mood_line"] == "Fits the mood. Works for 3 of 4" and host["items"][1]["mood_line"] == "Fits the mood. Works for everyone"
    host = party.combine_moods(ctx, {u: ["laugh"] for u in "abcd"}, "host", {("laugh",): [mk(2, 0.9, "most", 3)]})
    assert host["level"] == "most" and host["summary"] == "Nothing fits the mood and works for everyone. These work for most of you."
    ok("mood combination: everyone's mood first, else most of you, else some, said in the summary and on each card")


def synthetic_rows():
    """The group home page from made-up tastes (fits set per title), so every row kind is checked for its condition,
    vetoes and rewatch, without TMDB."""
    today = time.strftime("%Y-%m-%d")
    T = {}

    def title(i, genres, fits, mt="movie", lang="en", vote=6.5, votes=900, day=None):
        T[(mt, i)] = (dict(zip("xyz", fits)), {"id": i, "type": mt, "title": f"Title {i}", "year": 2020, "poster": "/p.jpg",
                                               "backdrop": "/b.jpg", "overview": "", "lang": lang, "genres": genres, "vote": vote,
                                               "votes": votes, "pop": 1.0, "date": day or "2020-01-01"})
        return T[(mt, i)][1]
    for i in range(8):
        title(9_100_000 + i, [35, 18], (0.82, 0.8, 0.85))              # everyone + hero
    for i in range(8):
        title(9_200_000 + i, [53, 35], (0.6, 0.62, 0.55))              # x's thrillers meet y's comedies
    for i in range(6):
        title(9_300_000 + i, [99], (0.8, 0.78, 0.2))                   # works for most: a stretch for z
    for i in range(6):
        title(9_400_000 + i, [10402], (0.7, 0.68, 0.66), day=today)    # new
    for i in range(6):
        title(9_500_000 + i, [37], (0.6, 0.6, 0.6), vote=7.6, votes=600)   # hidden gems
    for i in range(6):
        title(9_600_000 + i, [36], (0.6, 0.6, 0.62), lang="ko")        # a shared language
    for mt in ("movie", "tv"):
        for i in range(6):
            title(9_700_000 + i, [18], (0.6, 0.58, 0.6), mt=mt)        # drama, films and series
    near = [title(9_800_000 + i, [14], (0.6, 0.6, 0.6)) for i in range(8)]   # close to the seeds
    trend = [title(9_900_000 + i, [10752], (0.6, 0.6, 0.6)) for i in range(5)]
    veto, seen = ("movie", 9_200_000), ("movie", 9_200_001)
    aff = {"x": {"53": 0.9, "18": 0.5, "99": 0.5}, "y": {"35": 0.9, "18": 0.5, "99": 0.5}, "z": {"18": 0.6, "36": 0.4, "35": 0.3}}
    pool = [it for k, (_, it) in T.items() if k[1] // 100_000 not in (98, 99)]
    ctx = [{"id": u, "name": n, "anchor": 1.0, "langs": ["en"], "hidden": {seen} if u == "z" else set(),
            "model": {"who": u, "genre_aff": aff[u], "lang_share": {"en": 0.6, "ko": 0.4}, "collab": {}},
            "rows": [{"id": "top-movies", "items": pool}] if u == "x" else []} for u, n in (("x", "Xan"), ("y", "Yas"), ("z", "Zed"))]
    seeds = {"x": [{"uid": "x", "name": "Xan", "key": ("movie", 1), "title": "Secret Seed X", "phrase": "fantasy", "near": near}],
             "y": [{"uid": "y", "name": "Yas", "key": ("movie", 2), "title": "Seed Of Yas", "phrase": "fantasy", "near": near}], "z": []}

    async def fetch_more(ctx_, kind, pairs):
        return trend, [], []

    async def no_seasons(cands):
        return set()
    saved = engine.personal_score, party._fetch_more, party._new_seasons, party.seeds_of
    engine.personal_score = lambda model, it, av=None: T[(it["type"], it["id"])][0][model["who"]]
    party._fetch_more, party._new_seasons, party.seeds_of = fetch_more, no_seasons, lambda c, k: seeds
    try:
        out = asyncio.run(party.group_rows(ctx, "all", "none", {veto: {"x": "pass"}}))
        anyw = asyncio.run(party.group_rows(ctx, "all", "any", {}))
    finally:
        engine.personal_score, party._fetch_more, party._new_seasons, party.seeds_of = saved
    rows = {r["id"]: r for r in out["rows"]}
    keys = lambda rid: {(it["type"], it["id"]) for it in rows[rid]["items"]}
    print("     made-up party:", ", ".join(rows))
    hero = out["hero"]
    assert hero and hero["id"] // 100_000 == 91 and hero["works"]["level"] == "all" and hero["works_line"] == "Works for everyone"
    assert any("which all of you like" in r for r in hero["reasons"]) and "A top pick for every one of you" in hero["reasons"], hero["reasons"]
    assert [r["kind"] for r in out["rows"]] == ["top", "top", "everyone", "because", "blend", "most", "genre", "genre", "lang", "new", "gems", "trending"], \
        [r["kind"] for r in out["rows"]]
    assert all(k[1] // 100_000 == 91 for k in keys("everyone")) and (hero["type"], hero["id"]) not in keys("everyone")
    b = rows["blend-35-53"]
    assert b["kind"] == "blend" and "_say" in b and not ({veto, seen} & keys("blend-35-53")), "a veto or a seen title in the blend row"
    assert party.render([b], "x", set())[0]["title"] == "Your thrillers meet Yas's comedies"
    assert party.render([b], "z", set())[0]["title"] == "Xan's thrillers meet Yas's comedies" and "_say" not in party.render([b], "z", set())[0]
    m = rows["most"]
    assert m["subtitle"] == "Great for the rest of you, a stretch for Zed" and all(k[1] // 100_000 == 93 for k in keys("most"))
    assert all(it["works_line"] == "Works for 2 of 3 · a stretch for Zed" and it["works"]["level"] == "most" for it in m["items"])
    assert rows["common-18-movie"]["title"] == "Drama films you all like" and rows["common-18-tv"]["title"] == "Drama series you all like"
    assert rows["lang-ko"]["title"] == "In Korean, for all of you" and all(k[1] // 100_000 == 96 for k in keys("lang-ko"))
    assert all(k[1] // 100_000 == 94 for k in keys("new")) and all("New this month" in it["reasons"] for it in rows["new"]["items"])
    assert all(k[1] // 100_000 == 95 for k in keys("gems"))
    assert {k[1] // 100_000 for k in keys("trending")} == {99}
    cb = rows["because-1"]
    assert {k[1] // 100_000 for k in keys("because-1")} == {98}
    for viewer, opened, want in (("z", set(), "Because of the fantasy Xan and Yas go for"),
                                 ("x", set(), "Because you liked Secret Seed X, plus the fantasy Yas goes for"),
                                 ("y", set(), "Because you liked Seed Of Yas, plus the fantasy Xan goes for"),
                                 ("z", {"x"}, "Because Xan liked Secret Seed X, plus the fantasy Yas goes for"),
                                 ("z", {"x", "y"}, "Because Xan liked Secret Seed X and Yas liked Seed Of Yas")):
        seen_row = party.render([cb], viewer, opened)[0]
        assert seen_row["title"] == want, (viewer, opened, seen_row["title"])
        if "x" not in opened and viewer != "x":
            assert "Secret Seed X" not in json.dumps(seen_row), "a seed title of someone who did not opt in"
    for r in out["rows"]:
        for it in r["items"]:
            check_card(it)
            assert (it["type"], it["id"]) not in (veto, seen) and (it["type"], it["id"]) not in (("movie", 1), ("movie", 2))
    placed = {}
    for r in out["rows"]:
        if r["kind"] != "top":
            for it in r["items"]:
                assert placed.setdefault((it["type"], it["id"]), r["id"]) == r["id"], f"{it['title']} in two rows"
    assert veto in {(it["type"], it["id"]) for r in anyw["rows"] for it in r["items"]}, "a lifted veto still hides the title"
    assert seen in {(it["type"], it["id"]) for r in anyw["rows"] for it in r["items"]}, "rewatch any dropped a seen title"
    ok("every row kind from made-up tastes: hero, because, blend, most (3+ people), genre split, language, new, gems, trending")


def check_card(it):
    """works, works_line and reasons say what the fits say."""
    fits = [f["fit"] for f in it["fits"]]
    n, of = sum(f >= 0.6 for f in fits), len(fits)
    assert it["works"] == {"n": n, "of": of, "level": party.works_level(n, of)}, (it["works"], fits)
    low = [f["name"] for f in it["fits"] if f["fit"] < 0.4]
    line = "Works for everyone" if n == of else ("Not a strong match for anyone" if low else "A fair match for everyone") if n == 0 else f"Works for {n} of {of}"
    assert it["works_line"] == line + (f" · a stretch for {low[0]}" if len(low) == 1 and n else ""), (it["works_line"], fits)
    assert isinstance(it["reasons"], list) and len(it["reasons"]) <= 3 and all(r and r[0].isupper() for r in it["reasons"])
    for r in it["reasons"]:
        if r.startswith("A top pick for ") and "every one" not in r:
            assert all(next(f["fit"] for f in it["fits"] if f["name"] == nm) >= 0.8
                       for nm in r[len("A top pick for "):].replace(" and ", ", ").split(", ")), (r, it["fits"])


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
    asyncio.run(fresh_ctx([u1, u2]))   # the members' own builds, so the timing below is the party's part only
    t0 = time.perf_counter()
    r = a.get(url)
    cold = time.perf_counter() - t0
    t0 = time.perf_counter()
    a.get(url)
    warm = time.perf_counter() - t0
    print(f"     /recs cold {cold * 1000:.0f} ms (members' builds cached), warm {warm * 1000:.0f} ms")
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

    for x in rows:
        assert set(x) == ROW_KEYS and x["kind"] in KINDS and x["why"] and x["title"], (x["id"], set(x))
        for it in x["items"]:
            check_card(it)
    order = [x["kind"] for x in rows]
    want_order = ["wanted", "top", "everyone", "because", "blend", "turn", "most", "genre", "lang", "new", "gems", "seen-some", "trending"]
    assert [want_order.index(k) for k in order] == sorted(want_order.index(k) for k in order), order
    for x in rows:
        print(f"     {x['kind']:9} {x['title']!r} / {x['subtitle']!r} ({len(x['items'])})")
    hero = res["hero"]
    if hero:
        check_card(hero)
        assert hero["backdrop"] and hero["works"]["level"] in ("all", "most") and hero["reasons"] is not None
        best = max((it for x in rows if x["kind"] in ("top", "everyone") for it in x["items"] if it["backdrop"]), key=lambda it: (it["works"]["level"] == "all", it["score"]))
        assert hero["works"]["level"] == "all" or best["works"]["level"] != "all", "a hero for most while one works for all"
        print(f"     hero: {hero['title']!r} {hero['works_line']!r} {hero['reasons']}")
    ok("cards say why: works, works_line and reasons agree with the fits; rows have kind and why, in home-page order; hero")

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
    numeric = {"id", "year", "genres", "vote", "votes", "pop", "score", "match", "fit", "seen_by", "created", "built_at", "seats", "added",
               "n", "of"}
    # Titles A rated too are A's own to see ("Because you liked ..."); only B's alone must never reach A.
    for s in db.q("SELECT DISTINCT media_type, tmdb_id FROM signals WHERE user_id=?", (u1,)):
        d = db.cache_get(f"/{s['media_type']}/{s['tmdb_id']}?append_to_response=keywords,credits,external_ids", 10 ** 9) or {}
        theirs.discard((d.get("title") or d.get("name") or "").lower())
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

    # "Because ..." rows: B's favourites are named to A only once B switches party_titles on; B always sees their own.
    ctx2 = asyncio.run(fresh_ctx([u1, u2]))
    seeds = party.seeds_of(ctx2, "all")
    bkeys = {s["key"] for s in seeds[u2]}
    mine1 = {(s["media_type"], s["tmdb_id"]) for s in db.q("SELECT DISTINCT media_type, tmdb_id FROM signals WHERE user_id=?", (u1,))}
    btitles = {s["title"].lower() for s in seeds[u2] if s["key"] not in mine1 and len(s["title"]) >= 4}
    assert b.get("/api/import").json()["prefs"]["party_titles"] is False, "party_titles is not off by default"

    def leaks(ans):
        """Texts in A's answer (other than a card's own title and overview) naming B's favourites, and their keys."""
        texts = [t for k, t in walk(ans) if isinstance(t, str) and k not in ("title", "overview")]
        texts += [x[f] for x in ans.get("rows", []) for f in ("title", "subtitle", "why", "id")]
        found = [t for t in texts if any(bt in t.lower() for bt in btitles)]
        keys = {(it["type"], it["id"]) for x in ans.get("rows", []) if x["kind"] == "because" for it in x["items"]} & bkeys
        return found, keys
    for q in ("", "?rewatch=any", "?rewatch=less", "?type=movie", "?type=tv"):
        found, keys = leaks(a.get(url + q).json())
        assert not found and not keys, f"{q}: B's favourites reached A: {found[:3]} {keys}"
    becs = lambda cl: [x for x in cl.get(url).json()["rows"] if x["kind"] == "because"]
    closed = [x["title"] for x in becs(a)]
    print(f"     because rows for A: {closed}")
    with_b = [t for t in closed if names[u2] in t]
    assert all(f"{names[u2]} liked" not in t for t in closed), closed
    for x in becs(b):   # B's own favourite is always named to B, as "you liked"
        assert f"{names[u2]} liked" not in x["title"] and f"{names[u2]} goes for" not in x["title"], x["title"]
    r = b.post("/api/import/prefs", json={"party_titles": True})
    assert r.status_code == 200 and r.json()["prefs"]["party_titles"] is True, r.text
    assert b.get("/api/import").json()["prefs"]["party_titles"] is True
    assert b.post("/api/import/prefs", json={"party_titles": "maybe"}).status_code == 400
    opened = [x["title"] for x in becs(a)]
    assert len(opened) == len(closed) and all(f"{names[u2]} liked" in t for t in opened if t not in closed), (closed, opened)
    assert sum(f"{names[u2]} liked" in t for t in opened) == len(with_b), (with_b, opened)
    b.post("/api/import/prefs", json={"party_titles": False})
    assert [x["title"] for x in becs(a)] == closed, "switching party_titles off did not hide B's titles again"
    print(f"     {len(with_b)} of {len(closed)} rows built on B's favourites; named only while B allowed it")
    ok("because rows: a member's favourites are named to others only with party_titles on (off by default); never in ids or items")

    seen_of = lambda it: ((it["type"], it["id"]) in engine.hidden_keys(u1)) + ((it["type"], it["id"]) in engine.hidden_keys(u2))
    allow = a.get(url + "?seen=allow").json()
    assert allow == a.get(url + "?rewatch=any").json(), "seen=allow is not rewatch=any"
    assert res["rows"] == a.get(url + "?rewatch=none").json()["rows"] == a.get(url + "?seen=hide").json()["rows"]
    items = [it for x in allow["rows"] for it in x["items"]]
    assert items and all(isinstance(it["seen_by"], int) and 0 <= it["seen_by"] <= 2 for it in items), "seen_by missing"
    for it in items:
        assert it["seen_by"] == seen_of(it)
    for x in allow["rows"]:
        if x["id"] == "seen-some":
            assert all(it["seen_by"] == 1 for it in x["items"])
    print(f"     rewatch=any: {sum(it['seen_by'] == 1 for it in items)} cards seen by one, {sum(it['seen_by'] == 2 for it in items)} by both; "
          f"rows {[x['id'].split('-')[0] for x in allow['rows']]}")
    less = a.get(url + "?rewatch=less").json()
    litems = [it for x in less["rows"] for it in x["items"]]
    assert litems and all(it["seen_by"] == seen_of(it) for it in litems)
    for it in litems:
        g = party.group_score([f["fit"] for f in it["fits"]]) * (1 - 0.15 * it["seen_by"] / 2)
        assert abs(it["score"] - g) < 0.01, (it["title"], it["score"], g)
    assert not any(x["id"] == "seen-some" for x in res["rows"]), "seen-some without rewatch"
    for x in less["rows"]:
        if x["id"] == "seen-some":
            assert all(it["seen_by"] == 1 for it in x["items"])
    # The same titles score lower under less than under any, by the share of the people present who have seen them.
    anyscore = {(it["type"], it["id"]): it["score"] for it in items}
    both = [it for it in litems if it["seen_by"] and (it["type"], it["id"]) in anyscore]
    assert all(abs(it["score"] - anyscore[(it["type"], it["id"])] * (1 - 0.15 * it["seen_by"] / 2)) < 0.002 for it in both)
    print(f"     rewatch=less: {len(both)} seen titles checked against rewatch=any")
    ok("rewatch: none drops what anyone present has seen (seen=hide), any keeps it all (seen=allow), less ranks it lower")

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
    mpa = a.post(f"/api/party/{p['id']}/moodpick", json={"moods": ["laugh"], "present": [u1, u2], "rewatch": "any"}).json()
    assert all(it["seen_by"] == seen_of(it) for it in mpa["items"])
    assert mpa == a.post(f"/api/party/{p['id']}/moodpick", json={"moods": ["laugh"], "present": [u1, u2], "seen": "allow"}).json()
    ok("group mood pick takes rewatch, and seen=allow as before")

    # The party's own moods: the host's for everyone, or each person's own.
    mood_url = f"/api/party/{p['id']}/moodpick"
    a.post(f"/api/party/{p['id']}/mood", json={"moods": ["laugh"]})
    hm = a.post(mood_url, json={"present": [u1, u2]}).json()
    assert {"items", "level", "summary", "moods_used"} <= set(hm) and hm["moods_used"] == [{"id": u1, "name": names[u1], "moods": ["laugh"]}]
    assert hm["items"] and all(it["mood_fit"]["n"] == 2 and it["mood_line"].startswith("Fits the mood. ") for it in hm["items"])
    assert [it["score"] for it in hm["items"]] == sorted([it["score"] for it in hm["items"]], reverse=True)
    assert {(it["type"], it["id"]) for it in hm["items"]} <= {(it["type"], it["id"]) for it in mp["items"]}, "host mode is not the host's mood"
    levels = {it["works"]["level"] for it in hm["items"]}
    assert hm["level"] == ("all" if "all" in levels else "most" if "most" in levels else "some")
    for it in hm["items"]:
        check_card(it)
    print(f"     host mood: {len(hm['items'])} titles, {hm['summary']!r}")
    a.post(f"/api/party/{p['id']}", json={"mood_mode": "each"})
    r = b.post(mood_url, json={"present": [u1, u2]})   # B has no mood: matches everything, so A's mood decides
    assert r.status_code == 200 and all(it["mood_fit"]["n"] == 2 for it in r.json()["items"]) and r.json()["level"] == "all"
    b.post(f"/api/party/{p['id']}/mood", json={"moods": ["scare"]})
    ea = a.post(mood_url, json={"present": [u1, u2]}).json()
    assert [m["moods"] for m in ea["moods_used"]] == [["laugh"], ["scare"]]
    ns = [it["mood_fit"]["n"] for it in ea["items"]]
    assert ns == sorted(ns, reverse=True) and ea["level"] == ("all" if 2 in ns else "some")
    for it in ea["items"]:
        assert it["mood_fit"]["of"] == 2 and len(it["mood_fit"]["names"]) + len(it["mood_fit"]["missing"]) == 2
        assert it["mood_line"] == ("Fits the mood for everyone" if it["mood_fit"]["n"] == 2 else
                                   f"Fits the mood for 1 of 2 (not {it['mood_fit']['missing'][0]}'s)")
    print(f"     each their own: {len(ea['items'])} titles, {ea['summary']!r}")
    assert "all" in a.post(mood_url, json={"moods": ["laugh"], "present": [u1, u2]}).json(), "explicit moods changed shape"
    a.post(f"/api/party/{p['id']}", json={"mood_mode": "host"})
    ok("the party's moods: host mode uses the host's for everyone; each mode combines everyone's own, fitting all first")

    # ---- votes
    pid, vote = p["id"], lambda cl, k, v: cl.post(f"/api/party/{pid}/vote", json={"type": k[0], "id": k[1], "vote": v}).json()
    ballot = a.get(f"/api/party/{pid}/ballot").json()
    assert set(ballot) == {"items", "votes"} and ballot["votes"] == 0 and 0 < len(ballot["items"]) <= party.BALLOT
    for it in ballot["items"]:
        assert set(it) <= CARD_KEYS and len(it["fits"]) == 2 and (it["type"], it["id"]) not in hidden
    own = {(it["type"], it["id"]) for r in asyncio.run(fresh_ctx([u1, u2]))[0]["rows"] for it in r["items"]}
    flags = [(it["type"], it["id"]) in own for it in ballot["items"]]
    assert flags == sorted(flags), "the ballot did not put the other member's picks first"
    theirs = [it for it in ballot["items"] if (it["type"], it["id"]) not in own]
    fb = lambda it: next(f["fit"] for f in it["fits"] if f["id"] == u2)
    assert [fb(it) for it in theirs] == sorted([fb(it) for it in theirs], reverse=True), "not sorted by the other's fit"
    print(f"     ballot: {len(ballot['items'])} titles, {len(theirs)} from the other person's picks first")

    cards = {(it["type"], it["id"]): it for x in res["rows"] for it in x["items"]}
    fit = lambda it, u: next(f["fit"] for f in it["fits"] if f["id"] == u)
    low = sorted(cards.values(), key=lambda it: fit(it, u1))
    t_want, t_want2, t_pass = (low[0]["type"], low[0]["id"]), (low[1]["type"], low[1]["id"]), (low[-1]["type"], low[-1]["id"])
    t_both = next(k for k in cards if k not in (t_want, t_want2, t_pass))
    # A title outside everyone's picks (a mood pick nobody present has seen): still scored once someone wants it.
    pool = {(it["type"], it["id"]) for m in asyncio.run(fresh_ctx([u1, u2])) for r in m["rows"] for it in r["items"]}
    t_out = next(((it["type"], it["id"]) for it in mp["items"] if (it["type"], it["id"]) not in pool), None)
    before = a.get(url).json()
    taste = lambda: [db.q(f"SELECT * FROM {t} WHERE {c} IN (?, ?) ORDER BY 1, 2, 3, 4", (u1, u2)) for t, c in PERSONAL]
    taste_before = [[tuple(r) for r in t] for t in taste()]
    own_before = [(cl.get("/api/recs").json().get("rows"), cl.get("/api/history").json()) for cl in (a, b)]
    assert vote(a, t_want, "want") == {"ok": True, "votes": 1}
    assert vote(a, t_pass, "pass")["votes"] == 2
    assert vote(a, t_both, "pass")["votes"] == 3
    assert vote(b, t_want2, "want")["votes"] == 1 and vote(b, t_both, "pass")["votes"] == 2
    if t_out:
        assert vote(b, t_out, "want")["votes"] == 3
    built = a.get(url).json()
    assert built["built_at"] != before["built_at"], "a vote did not refresh the picks"
    got = {(it["type"], it["id"]): it for x in built["rows"] for it in x["items"]}
    rows = {x["id"]: x for x in built["rows"]}
    assert built["rows"][0]["id"] == "wanted", [x["id"] for x in built["rows"]]
    wanted = [(it["type"], it["id"]) for it in rows["wanted"]["items"]]
    assert set(wanted) == {t_want, t_want2} | ({t_out} if t_out else set()), (wanted, t_want, t_want2, t_out)
    assert [it["score"] for it in rows["wanted"]["items"]] == sorted([it["score"] for it in rows["wanted"]["items"]], reverse=True)
    w = next(it for it in rows["wanted"]["items"] if (it["type"], it["id"]) == t_want)
    assert fit(w, u1) >= 0.9 and w["party_votes"] == {"want": [names[u1]], "pass": []}, w
    w2 = next(it for it in rows["wanted"]["items"] if (it["type"], it["id"]) == t_want2)
    assert fit(w2, u2) >= 0.9 and w2["party_votes"] == {"want": [names[u2]], "pass": []}, w2
    assert rows["wanted"]["title"] == "Asked for by the party" and rows["wanted"]["subtitle"] == "Titles someone here said they want to watch"
    assert t_pass not in got and t_both not in got, "a vetoed title is still offered"
    assert all("party_votes" not in it for k, it in got.items() if k not in (t_want, t_want2, t_pass, t_out)), "party_votes on a title nobody voted on"
    print(f"     votes: wanted row {len(wanted)} titles{' incl. one from outside the pool' if t_out else ''}")

    ballot2 = a.get(f"/api/party/{pid}/ballot").json()
    assert ballot2["votes"] == 3 and not {t_want, t_pass, t_both} & {(it["type"], it["id"]) for it in ballot2["items"]}
    mine = a.get(f"/api/party/{pid}/votes").json()["items"]
    assert [((it["type"], it["id"]), it["my_vote"]) for it in mine] == [(t_both, "pass"), (t_pass, "pass"), (t_want, "want")], mine
    assert all(set(it) <= CARD_KEYS | {"my_vote"} and len(it["fits"]) == 2 for it in mine)
    theirs = b.get(f"/api/party/{pid}/votes").json()["items"]
    assert [((it["type"], it["id"]), it["my_vote"]) for it in theirs] == ([(t_out, "want")] if t_out else []) + [(t_both, "pass"), (t_want2, "want")]
    assert b.get(f"/api/party/{pid}/votes?user={u1}").json()["items"] == theirs, "a member read another member's votes"
    assert {m["id"]: m["votes"] for m in a.get(f"/api/party/{pid}").json()["members"]} == {u1: 3, u2: 3 if t_out else 2}
    outsider = person("p-out", "Outsider")
    assert outsider.get(f"/api/party/{pid}/votes").status_code == 404 and outsider.get(f"/api/party/{pid}/ballot").status_code == 404
    vote(a, t_want, None)
    assert a.get(f"/api/party/{pid}/votes").json()["items"][-1]["my_vote"] == "pass"
    after = a.get(url).json()
    assert t_want not in {(it["type"], it["id"]) for x in after["rows"] if x["id"] == "wanted" for it in x["items"]}
    mpv = a.post(f"/api/party/{pid}/moodpick", json={"moods": ["laugh"], "present": [u1, u2]}).json()
    hit = next((it for it in mpv["items"] if (it["type"], it["id"]) == t_out), None)
    assert hit is None or hit["party_votes"] == {"want": [names[u2]], "pass": []}, hit
    ok("votes: want lifts a fit, 'Asked for by the party' first, a pass is a veto, ballot skips voted titles, own list only")

    # ---- vetoes: listed for every member with who cast them; only the person who cast one can lift it
    va, vb = a.get(f"/api/party/{pid}/vetoes").json()["items"], b.get(f"/api/party/{pid}/vetoes").json()["items"]
    assert [(x["type"], x["id"]) for x in va] == [t_both, t_pass], va
    assert all(set(x) == {"id", "type", "title", "year", "poster", "by", "mine"} for x in va)
    assert va[0]["by"] == [names[u1], names[u2]] and va[1]["by"] == [names[u1]] and va[0]["mine"] and va[1]["mine"]
    assert [x["mine"] for x in vb] == [True, False]
    assert outsider.get(f"/api/party/{pid}/vetoes").status_code == 404
    vote(b, t_pass, None)   # b clears their own (absent) vote on it: a's veto stands
    assert t_pass not in {(it["type"], it["id"]) for x in a.get(url).json()["rows"] for it in x["items"]}
    assert [(x["type"], x["id"]) for x in b.get(f"/api/party/{pid}/vetoes").json()["items"]] == [t_both, t_pass]
    vote(b, t_both, None)
    assert b.get(f"/api/party/{pid}/vetoes").json()["items"][0]["by"] == [names[u1]], "lifting a veto touched someone else's"
    vote(a, t_pass, None)
    assert [(x["type"], x["id"]) for x in a.get(f"/api/party/{pid}/vetoes").json()["items"]] == [t_both]
    assert t_pass in {(it["type"], it["id"]) for x in a.get(url).json()["rows"] for it in x["items"]}, "a lifted veto still hides the title"
    ok("vetoes: listed for the party with who cast them; lifted only by the person who cast it")

    # ---- a party never touches anyone's own taste data, picks or history
    assert [[tuple(r) for r in t] for t in taste()] == taste_before, "voting changed someone's own taste data"
    assert [(cl.get("/api/recs").json().get("rows"), cl.get("/api/history").json()) for cl in (a, b)] == own_before, \
        "voting changed someone's own picks or history"
    src = (ROOT / "app" / "party.py").read_text(encoding="utf-8")
    for m in re.finditer(r"(INSERT(?: OR \w+)? INTO|(?<!DO )UPDATE|DELETE FROM)\s+(\w+)", src):
        assert m.group(2) in ("parties", "party_members", "party_votes"), f"party.py writes to {m.group(2)}"
    assert not re.search(r"db\.(set_signal|del_signal|bump|cache_put)\b|engine\.(rate|forget)|extras\.(rate|set_)", src)
    ok("separation: votes and vetoes change only party_votes; nobody's signals, sigver, picks or history move")

    # ---- someone the host adds counts with their taste as it was then, until they join themselves
    third = next((r["user_id"] for r in db.q("SELECT user_id, COUNT(*) n FROM signals WHERE weight > 0.15 GROUP BY user_id "
                                              "HAVING n >= 3 ORDER BY n DESC") if r["user_id"] not in (u1, u2)), None)
    tid = third or "p-temp"
    tc = person(tid) if third else person(tid, "Temp")
    assert a.post(f"/api/party/{pid}", json={"add": tid}).status_code == 200
    turl = url + f"?present={u1},{tid}"
    tfit = lambda resp: {(it["type"], it["id"]): next(f["fit"] for f in it["fits"] if f["id"] == tid)
                         for x in resp["rows"] for it in x["items"]}
    first = a.get(turl).json()
    assert first["rows"] and tid in first["present"]
    # Someone the host added is never named in a "Because ..." row, even with party_titles on.
    tname = db.one("SELECT name FROM users WHERE id=?", (tid,))["name"] or "Someone"
    old_prefs = db.one("SELECT prefs FROM users WHERE id=?", (tid,))["prefs"]
    db.run("UPDATE users SET prefs=? WHERE id=?", (json.dumps({**json.loads(old_prefs or "{}"), "party_titles": True}), tid))
    tctx = [m for m in asyncio.run(fresh_ctx([u1, tid], party._frozen(pid, [u1, tid]))) if m["id"] == tid]
    tseeds = {s["title"].lower() for s in party.seeds_of(tctx, "all")[tid]}
    tseeds -= {(db.cache_get(f"/{s['media_type']}/{s['tmdb_id']}?append_to_response=keywords,credits,external_ids", 10 ** 9) or {}).get("title", "").lower()
               for s in db.q("SELECT media_type, tmdb_id FROM signals WHERE user_id=?", (u1,))}
    for x in a.get(turl).json()["rows"]:
        assert f"{tname} liked" not in x["title"] and not any(t and t in x["title"].lower() for t in tseeds), x["title"]
    db.run("UPDATE users SET prefs=? WHERE id=?", (old_prefs, tid))
    print(f"     temporary member: {len(tseeds)} favourites from the snapshot, none named")
    liked = next(k for k in tfit(first) if k not in engine.hidden_keys(tid))
    db.set_signal(tid, liked[0], liked[1], "thumb", 1.0)   # the added person's own later activity
    db.bump(tid)
    assert a.get(turl).json()["built_at"] == first["built_at"], "a temporary member's own change rebuilt the picks"
    party._cache.clear()
    rebuilt = a.get(turl).json()
    assert tfit(rebuilt) == tfit(first), "a temporary member's later history reached the party"
    assert tc.post(f"/api/party/{pid}/accept").json()["temp"] is False
    live = a.get(turl).json()
    assert live["built_at"] != rebuilt["built_at"], "accepting did not rebuild with live taste"
    assert liked not in {(it["type"], it["id"]) for x in live["rows"] for it in x["items"]}, "their newly rated title is still offered"
    db.del_signal(tid, liked[0], liked[1], "thumb")
    db.bump(tid)
    tc.post(f"/api/party/{pid}/leave")
    ok(f"a temporary member's taste is frozen ({'a real person' if third else 'a made-up person'}); accepting makes it live")

    # ---- personal rewatch (outside Group watch): /api/moodpick and /api/filter
    seen1 = engine.hidden_keys(u1)
    none = a.post("/api/moodpick", json={"moods": ["laugh"]}).json()["items"]
    assert none == a.post("/api/moodpick", json={"moods": ["laugh"], "rewatch": "none"}).json()["items"]
    assert all((it["type"], it["id"]) not in seen1 and "seen" not in it for it in none)
    anyp = a.post("/api/moodpick", json={"moods": ["laugh"], "rewatch": "any"}).json()["items"]
    assert anyp == a.post("/api/moodpick", json={"moods": ["laugh"], "hide_seen": False}).json()["items"], "hide_seen false is not any"
    assert all(it.get("seen") is (True if (it["type"], it["id"]) in seen1 else None) for it in anyp)
    lessp = a.post("/api/moodpick", json={"moods": ["laugh"], "rewatch": "less"}).json()["items"]
    sa = {(it["type"], it["id"]): it["score"] for it in anyp}
    checked = [it for it in lessp if it.get("seen") and (it["type"], it["id"]) in sa]
    assert all(abs(it["score"] - sa[(it["type"], it["id"])] * 0.85) < 0.0015 for it in checked)
    assert [it["score"] for it in lessp] == sorted([it["score"] for it in lessp], reverse=True)
    f_any = a.post("/api/filter", json={"genres": [35], "rewatch": "any"}).json()["items"]
    assert all(it.get("seen") is (True if (it["type"], it["id"]) in seen1 else None) for it in f_any)
    assert all("seen" not in it for it in a.post("/api/filter", json={"genres": [35]}).json()["items"])
    # Straight through ranked(): seen titles from the person's own picks, kept and marked, at 0.85 of their score.
    me1 = {"user_id": u1, "langs": db.one("SELECT langs FROM users WHERE id=?", (u1,))["langs"]}
    seen_items = [{**tmdb.compact(d, k[0])} for k in list(seen1)[:8]
                  for d in [db.cache_get(f"/{k[0]}/{k[1]}?append_to_response=keywords,credits,external_ids", 10 ** 9) or {}]
                  if d.get("id") and d.get("poster_path")]
    if seen_items:
        r_any, r_less, r_none = (asyncio.run(extras.ranked(me1, seen_items, rewatch=w)) for w in ("any", "less", "none"))
        assert not r_none and all(it["seen"] is True for it in r_any + r_less)
        sa2 = {(it["type"], it["id"]): it["score"] for it in r_any}
        assert all(abs(it["score"] - sa2[(it["type"], it["id"])] * 0.85) < 0.0015 for it in r_less)
        checked += r_less
    print(f"     personal: {sum(1 for it in anyp if it.get('seen'))} seen titles with rewatch=any, {len(checked)} checked at x0.85")
    ok("personal rewatch: none (default, hide_seen true), less (x0.85), any (hide_seen false); seen titles marked")


async def fresh_ctx(ids, frozen=None):
    tmdb._client = httpx.AsyncClient(base_url=tmdb._client.base_url, timeout=20)
    tmdb._sem = asyncio.Semaphore(16)
    return await party.context(ids, frozen)


try:
    maths()
    routes()
    migration()
    moods_and_rev()
    synthetic_rows()
    picks()
    print(f"\n{len(PASSED)} checks passed")
finally:
    try:
        db._conn.close()
    except Exception:
        pass
    shutil.rmtree(TMP, ignore_errors=True)
