"""Checks on the recommendation engine, run against a copy of the local database.

    python scripts/test_engine.py

Works offline as long as the TMDB answers it needs are in the database's cache (any title fetched while the app was
used is). The real database is never changed: it is copied to a temporary folder first. Skips (exit 0) when there is
no database or nobody in it has rated anything. Plain asserts; the first failure stops the run.
"""
import asyncio
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = Path(os.environ.get("DATA_DIR", ROOT / "data")) / "swiftrecs.db"
if not SRC.is_file():
    print("SKIP: no database at", SRC)
    sys.exit(0)

TMP = Path(tempfile.mkdtemp(prefix="swiftrecs-engine-"))
with sqlite3.connect(f"file:{SRC.as_posix()}?mode=ro", uri=True) as src, sqlite3.connect(TMP / "swiftrecs.db") as dst:
    src.backup(dst)
os.environ["DATA_DIR"] = str(TMP)
sys.path.insert(0, str(ROOT))

from app import db, engine, extras, tmdb  # noqa: E402  (after DATA_DIR is set)

PASSED = []


def ok(name):
    PASSED.append(name)
    print("PASS", name)


def row_keys(result, skip=("rewatch",)):
    return [((it["type"], it["id"]), r["id"], it) for r in result["rows"] if r["id"] not in skip for it in r["items"]]


async def build(uid, model=True, debug=False):
    engine.USE_MODEL = model
    engine.DEBUG = {} if debug else None
    res = await engine.build(uid, force=True)
    dbg, engine.DEBUG, engine.USE_MODEL = engine.DEBUG, None, True
    return res, dbg


def users_with_signals():
    return [r["user_id"] for r in db.q("SELECT user_id, COUNT(*) n FROM signals WHERE weight > 0.15 GROUP BY user_id HAVING n >= 3")]


def hindi_share(res):
    top = next((r["items"] for r in res["rows"] if r["id"] == "top-movies"), [])
    return 100 * sum(it["lang"] == "hi" for it in top) / max(1, len(top))


async def main():
    users = users_with_signals()
    if not users:
        print("SKIP: nobody has rated or watched anything yet")
        return
    has_model = bool(engine._load_model())

    # ---- 1. model on never lowers a film's collaborative score below model off; B. language mix holds
    for uid in users:
        off, d_off = await build(uid, model=False, debug=True)
        on, d_on = await build(uid, model=True, debug=True)
        for k, v in d_on["tmdb_collab"].items():
            assert d_on["collab"].get(k, 0) >= v - 1e-9, f"model lowered {k} for {uid[:6]}"
        for k, v in d_off["collab"].items():
            if k in d_on["collab"]:   # (decay moves with the clock, hence the small tolerance)
                assert d_on["collab"][k] >= v - 1e-6 * (1 + abs(v)), f"model-on collab below model-off for {k} ({uid[:6]})"
        u = db.one("SELECT langs FROM users WHERE id=?", (uid,))
        hi_user = any(l["code"] == "hi" and l["share"] >= 0.2 for l in on["profile"]["languages"])
        if hi_user:   # B: in-model films are capped at the best TMDB value, so Hindi picks are not pushed out
            assert hindi_share(on) >= hindi_share(off) - 7, f"Hindi share fell {hindi_share(off):.0f}% -> {hindi_share(on):.0f}%"
        # watched and dismissed titles never appear in pick rows
        hidden = engine.hidden_keys(uid)
        for k, rid, _ in row_keys(on) + row_keys(off):
            assert k not in hidden, f"seen title {k} in row {rid}"
        # A. at most one film per collection across the rows, and (unless flagged as a stand-alone high point) it is
        # the first part this person has not seen. G. a franchise card is never an outright poor film.
        today = time.strftime("%Y-%m-%d")
        for res in (on, off):
            seen_coll = {}
            for k, rid, it in row_keys(res):
                if k[0] != "movie":
                    continue
                d = db.cache_get(f"/movie/{k[1]}?append_to_response=keywords,credits,external_ids", 10 ** 9) or {}
                c = d.get("belongs_to_collection") or {}
                if not c.get("id"):
                    continue
                assert seen_coll.setdefault(c["id"], k) == k, f"two films of collection {c['id']} in rows ({uid[:6]})"
                coll = db.cache_get(f"/collection/{c['id']}?", 10 ** 9) or {}
                parts = sorted([p for p in coll.get("parts") or [] if p.get("poster_path") and p.get("release_date")
                                and p["release_date"] <= today], key=lambda p: p["release_date"])
                unseen = [tmdb.compact(p, "movie") for p in parts if ("movie", p["id"]) not in hidden]
                if len(parts) >= 2 and unseen:
                    # stand-alone series may lead with their best unseen film (the engine's own rule)
                    best = max(unseen, key=lambda x: engine.quality(x) + 0.012 * max(0, (x["year"] or 1990) - 1990))
                    assert k[1] in (unseen[0]["id"], best["id"]), \
                        f"{it['title']} shown before an earlier unseen part ({rid}, {uid[:6]})"
                if it.get("why", "").startswith(("Start of", "Next for you", "A high point")):
                    assert engine.quality(it) >= 5.6, f"poor franchise card {it['title']}"
    ok("model never lowers a film; seen titles hidden; franchise order in every row; Hindi share kept (B)")

    # ---- 2. negative seeds: never lead, never lift anything through a negative link
    if has_model:
        items = sorted(engine.model_items())
        a, b = items[0], items[len(items) // 2]
        pos = [(("movie", a), {"eff": 1.0})]
        neg = [(("movie", b), {"eff": -1.0})]
        scores, lead, _ = engine.model_scores(pos, neg)
        assert ("movie", b) not in lead.values(), "a disliked film became a reason"
        n_scores, n_lead, _ = engine.model_scores([], neg)
        assert not n_lead and all(v <= 0 for v in n_scores.values()), "a disliked film lifted another film"
        ok("negative seeds never lead and never lift")

    # ---- 12. watchlist-only titles are never named as the reason
    uid = users[0]
    mine = {(r["media_type"], r["tmdb_id"]) for r in db.q("SELECT media_type, tmdb_id FROM signals WHERE user_id=?", (uid,))}
    wants = [fid for fid in (155, 27205, 157336, 603, 680) if ("movie", fid) not in mine][:3]
    for fid in wants:
        db.set_signal(uid, "movie", fid, "want", 0.4)
    titles = [(await tmdb.details("movie", fid)).get("title") for fid in wants]
    res, _ = await build(uid)
    for _, rid, it in row_keys(res, skip=()):
        for t in filter(None, titles):
            assert it.get("why") != f"Because you liked {t}", f"watchlist title named as reason: {t}"
        assert not any(rid == f"because-movie-{fid}" for fid in wants), "row built on a watchlist title"
    for fid in wants:
        db.del_signal(uid, "movie", fid, "want")
    ok("watchlist-only titles never named in 'Because you liked'")

    # ---- 14. the "lately" row appears once recent likes differ from older ones
    for uid in users:
        rows = db.q("SELECT media_type, tmdb_id, source FROM signals WHERE user_id=? AND weight > 0.15 ORDER BY tmdb_id", (uid,))
        if len(rows) < 12:
            continue
        old = time.time() - 300 * 86400
        db.run("UPDATE signals SET ts=? WHERE user_id=?", (old, uid))
        for r in rows[:4]:   # four recent likes against an older history
            db.run("UPDATE signals SET ts=? WHERE user_id=? AND media_type=? AND tmdb_id=? AND source=?",
                   (time.time() - 3 * 86400, uid, r["media_type"], r["tmdb_id"], r["source"]))
        res, _ = await build(uid)
        ids = [r["id"] for r in res["rows"]]
        print("     rows with recent likes:", uid[:6], "recent" in ids)
        assert "recent" in ids, "no 'lately' row although recent likes differ from older ones"
        ok("'More like what you have watched lately' appears when recent likes differ")
        break

    # ---- 5/9. missing model file gives exactly the model-off rows; old cached models still score
    uid = users[0]
    ref, _ = await build(uid, model=False)
    real_path = engine.model_path
    engine.model_path = lambda: None
    try:
        got, _ = await build(uid, model=True)
    finally:
        engine.model_path = real_path
    strip = lambda r: [(x["id"], [(i["type"], i["id"], i.get("why")) for i in x["items"]]) for x in r["rows"]]
    assert strip(got) == strip(ref), "rows differ between a missing model file and the model switched off"
    m = dict(got["model"])
    m.pop("mcollab", None)
    assert isinstance(engine.personal_score(m, {"type": "movie", "id": 1, "genres": [18], "lang": "en", "vote": 7, "votes": 900}), float)
    ok("missing model file = model off; models cached before 0.3.2 still score")

    # ---- E. broken, empty and replaced model files: no crash, never held open, a replacement is picked up
    folder = TMP / "model"
    folder.mkdir(exist_ok=True)
    f = folder / "test-model.sqlite"
    engine.model_path = lambda: f
    try:
        f.write_bytes(b"")                                        # 0-byte file
        assert engine.model_info() is None and engine.model_scores([(("movie", 1), {"eff": 1})], [])[0] == {}
        await build(uid)
        f.unlink()                                                # Windows refuses this while a handle is open
        sqlite3.connect(f).close()                                # an SQLite file without tables
        assert engine.model_info() is None and engine.model_items() == frozenset()
        await build(uid)
        f.unlink()
        with sqlite3.connect(f) as con:                           # a tiny valid model
            con.executescript("CREATE TABLE sim(src INT, dst INT, w REAL); CREATE TABLE meta(key TEXT, value TEXT);"
                              "INSERT INTO sim VALUES(1, 2, 0.5); INSERT INTO meta VALUES('items', 'lots');")
        con.close()
        assert engine.model_items() == frozenset({1}) and engine.model_info()["films"] == 0   # non-numeric meta is fine
        time.sleep(0.05)
        with sqlite3.connect(f) as con:                           # replaced while running
            con.execute("INSERT INTO sim VALUES(3, 2, 0.5)")
        con.close()
        assert engine.model_items() == frozenset({1, 3}), "replaced model file not picked up"
        f.unlink()
    finally:
        engine.model_path = real_path
    ok("broken / empty / replaced model files handled without a restart")

    # ---- 9. Discover-style scoring reaches far more titles with the cached film-model scores
    if has_model:
        res, _ = await build(users[0])
        mc = res["model"].get("mcollab") or {}
        print(f"     cached film-model scores: {len(mc)}  ({len(str(mc)) // 1024} KB)")
        assert len(str(mc)) < 120_000, "cached film-model scores too large"
        ok("film-model scores cached for Discover")
    # ---- 10. "Which parts?": a part singled out on a title changes what that title says about that part only
    uid = users[0]
    sig = engine.load_signals(uid)
    liked = sorted([k for k, s in sig.items() if s["eff"] > 0.5], key=lambda k: -sig[k]["eff"])
    if liked:
        before, _ = await build(uid)
        k = liked[0]
        det = tmdb.compact(await tmdb.details(k[0], k[1]), k[0])
        gs = [str(g) for g in engine.fold(det.get("genres"))]
        db.run("INSERT OR REPLACE INTO aspects(user_id, media_type, tmdb_id, aspect, value, ts) VALUES(?,?,?,?,?,?)",
               (uid, k[0], k[1], "genre", -1, time.time()))
        db.bump(uid)
        after, _ = await build(uid)
        raw = lambda r: sum(r["model"]["genre_aff"].get(g, 0) for g in gs)
        others = [g for g in before["model"]["genre_aff"] if g not in gs]
        # genre fit is scaled so the strongest genre is 1: compare this title's genres against the rest
        rel = lambda r: raw(r) - sum(r["model"]["genre_aff"].get(g, 0) for g in others) / max(1, len(others))
        assert rel(after) < rel(before) + 1e-9, "disliking a title's genre did not lower those genres"
        assert (k[0], k[1]) not in {key for key, _, _ in row_keys(after)}, "a watched title came back"
        db.run("DELETE FROM aspects WHERE user_id=?", (uid,))
        db.bump(uid)
        again, _ = await build(uid)
        assert abs(raw(again) - raw(before)) < 1e-6, "clearing the part did not restore the picks"
        ok("a disliked part of a liked title counts against that part only, and clears cleanly")
    # ---- 11. feel: liking or disliking how a title felt leans the picks that way, and only while it is set
    if liked and engine._load_feel():
        far = [(k, n, v) for k in liked for n, v in engine.feel_of(*k)[0].items() if n in engine.FEEL_KEYS and abs(v - 0.5) > 0.3]
        if far:
            k, name, v = far[0]
            side = 1 if v > 0.5 else -1
            _, d0 = await build(uid, debug=True)
            for value in (1, -1):
                db.run("INSERT OR REPLACE INTO aspects(user_id, media_type, tmdb_id, aspect, value, ts) VALUES(?,?,?,?,?,?)",
                       (uid, k[0], k[1], name, value, time.time()))
                db.bump(uid)
                _, d1 = await build(uid, debug=True)
                moved = d1["feel"].get(name, 0) - d0["feel"].get(name, 0)
                assert moved * side * value > 0.05, f"saying {value} about {name} did not lean the picks ({moved})"
                same = [c for c in d1["scores"] if c in d0["scores"] and engine.feel_of(*c)[0].get(name) is not None]
                lean = [(engine.feel_of(*c)[0][name] - 0.5) * side * value * (d1["scores"][c] - d0["scores"][c]) for c in same]
                assert not lean or sum(lean) > 0, "scores did not follow the feel that was singled out"
                assert all(abs(d1["scores"][c] - d0["scores"][c]) <= 2 * engine.FEEL_CAP + 0.5 for c in same)
            db.run("DELETE FROM aspects WHERE user_id=?", (uid,))
            db.bump(uid)
            _, d2 = await build(uid, debug=True)
            assert abs(d2["feel"].get(name, 0) - d0["feel"].get(name, 0)) < 1e-9, "clearing it did not restore the picks"
            engine.USE_FEEL = False
            engine._feel.clear()
            res, d3 = await build(uid, debug=True)
            engine.USE_FEEL = True
            engine._feel.clear()
            assert not d3["feel"] and not any(it.get("stretch") for _, _, it in row_keys(res)), "feel used with the table off"
            ok("feel: a part singled out leans the picks, clears cleanly, and a missing table changes nothing else")

    # 12. superheroes: someone whose best picks they crowd gets them in rows of their own; nobody else sees a change
    fans = 0
    for uid in users_with_signals():
        res, d = await build(uid, debug=True)
        hero = d["hero"]
        rows = {r["id"]: [(it["type"], it["id"]) for it in r["items"]] for r in res["rows"]}
        for mt, top in (("movie", "top-movies"), ("tv", "top-tv")):
            mine = {k for k in hero if k[0] == mt}
            if not mine:
                assert f"hero-{mt}" not in rows, "superhero row shown to someone they do not crowd"
                continue
            fans += 1
            assert sum(k in mine for k in rows.get(top, [])) <= engine.HERO_PER_ROW, f"superheroes crowd {top}"
            assert all(k in mine for k in rows.get(f"hero-{mt}", [])), "another title in the superhero row"
        for rid, keys in rows.items():
            if rid.startswith(("lang-", "dub-")):
                assert sum(k in hero for k in keys) <= engine.HERO_PER_ROW, f"superheroes crowd {rid}"
    print(f"     superheroes set apart for {fans} film or series lists")
    ok("superheroes: a few in the top rows, the rest in rows of their own, and only where they would crowd")
    print(f"\n{len(PASSED)} checks passed")


try:
    asyncio.run(main())
finally:
    try:
        db._conn.close()
    except Exception:
        pass
    shutil.rmtree(TMP, ignore_errors=True)
