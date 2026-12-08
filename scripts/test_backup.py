"""Back up and restore (app/backup.py): the file, the extension's own parser on it, imports, merging and refusals.

    python scripts/test_backup.py

Runs the app in-process (FastAPI's TestClient) on an empty temporary database with made-up people. Starts no server
and no sync, and contacts neither Remux nor TMDB. The files SwiftRecs writes are also read by the browser extension's
own parser (picks-extension/src/backup.js, through scripts/backup_ext_runner.mjs), and a file made by the extension's
makeBackup is imported here. That needs the extension's folder and Node, or an Electron app run as Node (NODE=path);
without them those checks are skipped with a message. Plain asserts; the first failure stops the run.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="swiftrecs-backup-"))
os.environ.update(DATA_DIR=str(TMP), NO_DOTENV="1")
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app import backup, config, db, engine, main  # noqa: E402

EXT_LIB = ROOT / "picks-extension" / "src" / "backup.js"
RUNNER = ROOT / "scripts" / "backup_ext_runner.mjs"
CODE = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "Code.exe"
NODE = os.environ.get("NODE") or shutil.which("node") or (str(CODE) if CODE.is_file() else None)
EXT = EXT_LIB.is_file() and NODE
PASSED = []
NOW = int(time.time())
DAY = 86400


def ok(cond, what):
    assert cond, what
    PASSED.append(what)
    print("PASS", what)


def client_for(uid, name):
    db.run("INSERT INTO users(id, name, onboarded) VALUES(?,?,1)", (uid, name))
    db.run("INSERT INTO sessions(sid, user_id, remux_token, created) VALUES(?,?,?,0)", ("sid-" + uid, uid, "remux-token-" + uid))
    c = TestClient(main.app)    # not used as a context manager, so the sync loops never start
    c.cookies.set(main.COOKIE, "sid-" + uid)
    return c


def ext(*args):
    """Runs the extension's backup code; -> parsed JSON it printed."""
    env = {**os.environ, "ELECTRON_RUN_AS_NODE": "1"}
    r = subprocess.run([NODE, str(RUNNER), args[0], str(EXT_LIB), *map(str, args[1:])], capture_output=True, text=True,
                       encoding="utf-8", env=env, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def ext_parse(data, label):
    if not EXT:
        print(f"SKIP the extension's parser on {label}: picks-extension/ or Node is not here")
        return None
    f = TMP / "check.json"
    f.write_bytes(data)
    r = ext("parse", f)
    ok(r.get("ok") and r["skipped"] == {}, f"the extension's own parser reads {label} with nothing skipped ({r.get('counts')})")
    return r


def snapshot(uid):
    return {"signals": sorted(tuple(r) for r in db.q("SELECT media_type, tmdb_id, source, weight, ts, detail FROM signals WHERE user_id=?", (uid,))),
            "aspects": sorted(tuple(r) for r in db.q("SELECT media_type, tmdb_id, aspect, value, ts FROM aspects WHERE user_id=?", (uid,))),
            "plays": sorted(tuple(r) for r in db.q("SELECT media_type, tmdb_id, season, episode, ts, source FROM plays WHERE user_id=?", (uid,))),
            "user": tuple(db.one("SELECT langs, prefs, groups, dub FROM users WHERE id=?", (uid,)))}


def sig(uid, mt, tid, source):
    r = db.one("SELECT weight, ts, detail FROM signals WHERE user_id=? AND media_type=? AND tmdb_id=? AND source=?", (uid, mt, tid, source))
    return tuple(r) if r else None


def seed_u1(c):
    rows = [  # (type, id, source, weight, ts, detail)
        ("movie", 603, "onboard", 1.0, NOW - 10 * DAY, ""),                  # love
        ("movie", 680, "thumb", 0.6, NOW - 11 * DAY, ""),                    # a like from before 0.3.2
        ("movie", 550, "onboard", 0.1, NOW - 12 * DAY, ""),                  # ok
        ("tv", 1396, "onboard", -0.8, NOW - 13 * DAY, ""),                   # not for me
        ("movie", 13, "watch", 0.7, NOW - 400 * DAY, ""),                    # watched once in Remux
        ("movie", 155, "watch", 0.9, NOW - 20 * DAY, ""),                    # played more than once in Remux
        ("movie", 27205, "favorite", 0.6, NOW - 30 * DAY, ""),               # a Remux favourite
        ("movie", 121, "abandon", -0.4, NOW - 40 * DAY, "12%"),              # started, dropped early
        ("movie", 122, "rating", 1.0, NOW - 41 * DAY, ""),                   # rated 10 in Remux
        ("movie", 122, "watch", 0.7, NOW - 41 * DAY, ""),
        ("tv", 1399, "manual_progress", 0.5, NOW - 5 * DAY, "S2 E3"),        # up to an episode
        ("movie", 600, "netflix", 0.55, NOW - 300 * DAY, "watched 2 times"),
        ("tv", 66732, "netflix", 0.43, NOW - 200 * DAY, "4 episodes"),
        ("movie", 500, "want", 0.4, NOW - 2 * DAY, ""),                      # on SwiftRecs' own watchlist
        ("movie", 501, "watchlist", 0.4, NOW - 3 * DAY, ""),                 # on the Remux watchlist
        ("movie", 502, "favorite_unseen", 0.6, NOW - 4 * DAY, ""),           # a favourite not watched: no rating
        ("movie", 603, "want", 0.4, NOW - 50 * DAY, ""),
    ]
    for mt, tid, src, w, ts, d in rows:
        db.set_signal("u1", mt, tid, src, w, d, ts=ts)
    db.run("INSERT INTO plays(user_id, media_type, tmdb_id, season, episode, ts, source) VALUES('u1','movie',600,0,0,?,'netflix')", (NOW - 300 * DAY,))
    db.run("INSERT INTO plays(user_id, media_type, tmdb_id, season, episode, ts, source) VALUES('u1','movie',13,0,0,?,'remux')", (NOW - 400 * DAY,))
    for date in ("2024-01-15", "2025-03-02"):      # two viewings logged by hand: seen, and SwiftRecs' own rewatch mark
        assert c.post("/api/plays", json={"type": "movie", "id": 120, "date": date}).status_code == 200
    for a, v in (("story", 1), ("pace", -1), ("cast", 1)):
        assert c.post("/api/aspects", json={"type": "movie", "id": 603, "aspect": a, "value": v}).status_code == 200
    assert c.post("/api/profile/languages", json={"langs": {"en": 1, "hi": 0.5}}).status_code == 200
    assert c.post("/api/prefs/look", json={"look": "classic"}).status_code == 200
    # Cached TMDB answers: one good, one with a poster path the extension would not accept.
    db.cache_put("/movie/603?append_to_response=keywords,credits,external_ids",
                 {"id": 603, "title": "The Matrix", "release_date": "1999-03-30", "poster_path": "/f89U3ADr1oiB1s9GkdPOEpXUk5H.jpg",
                  "backdrop_path": "/bg.jpg", "credits": {"cast": [{"name": "x" * 50}] * 20}})
    db.cache_put("/tv/1396?append_to_response=keywords,credits,external_ids",
                 {"id": 1396, "name": "Breaking <b>Bad</b>", "first_air_date": "2008-01-20", "poster_path": "../etc/passwd.jpg"})


def export_checks(c1):
    r = c1.get("/api/backup")
    ok(r.status_code == 200, "GET /api/backup answers 200")
    cd = r.headers.get("content-disposition", "")
    ok(re.fullmatch(r'attachment; filename="swiftrecs-backup-\d{4}-\d{2}-\d{2}\.json"', cd) is not None, f"it is a download named swiftrecs-backup-YYYY-MM-DD.json ({cd})")
    data = r.content
    doc = json.loads(data)
    ok((doc["format"], doc["version"], doc["app"], doc["appVersion"], doc["includesSecrets"]) == ("picks-backup", 1, "SwiftRecs", config.VERSION, False),
       "the file says what it is: picks-backup 1, SwiftRecs, this version, no secrets")
    ok(re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.000Z", doc["created"]) is not None, "created is an ISO time")
    ok(set(doc["tables"]) == {"settings", "ratings", "aspects", "watchlist", "swiftrecs"} and "tvs" not in doc["tables"], "tables: settings, ratings, aspects, watchlist and swiftrecs; no TVs")
    text = data.decode()
    ok(not any(s in text for s in ("remux-token-u1", "sid-u1", "apiKey", "token")), "no session, Remux token or key is in the file")
    val = {(x["type"], x["id"]): x["value"] for x in doc["tables"]["ratings"]}
    expect = {("movie", 603): "love", ("movie", 680): "like", ("movie", 550): "ok", ("tv", 1396): "dislike",
              ("movie", 13): "ok", ("movie", 155): "like", ("movie", 27205): "like", ("movie", 121): "dislike",
              ("movie", 122): "love", ("tv", 1399): "ok", ("movie", 600): "like", ("tv", 66732): "ok", ("movie", 120): "like"}
    ok(val == expect, f"one rating per title, mapped as documented ({val})")
    ok(not ({("movie", 500), ("movie", 501), ("movie", 502)} & set(val)), "watchlist-only titles and unwatched favourites have no rating")
    ok(not any(x["value"] == "unseen" for x in doc["tables"]["ratings"]), "no 'unseen' is written")
    m = next(x for x in doc["tables"]["ratings"] if x["id"] == 603)
    ok((m["title"], m["year"], m["poster"], m["ts"]) == ("The Matrix", 1999, "/f89U3ADr1oiB1s9GkdPOEpXUk5H.jpg", NOW - 10 * DAY),
       "title, year and poster come from the TMDB cache; ts is the deciding signal's")
    bb = next(x for x in doc["tables"]["ratings"] if x["id"] == 1396)
    ok(bb["poster"] is None and bb["title"] == "Breaking <b>Bad</b>", "a poster path the extension would refuse is left out (null)")
    other = next(x for x in doc["tables"]["ratings"] if x["id"] == 13)
    ok(other["title"] == "" and other["poster"] is None and other["year"] is None, "a title not in the cache: title '' and poster null")
    ok({(x["type"], x["id"]) for x in doc["tables"]["watchlist"]} == {("movie", 500), ("movie", 501), ("movie", 603)}, "watchlist: own and Remux entries")
    ok(sorted((x["aspect"], x["value"]) for x in doc["tables"]["aspects"]) == [("cast", 1), ("pace", -1), ("story", 1)], "aspects as answered")
    ok(doc["tables"]["settings"] == {"langs": ["en", "hi"], "langLevels": {"en": 1, "hi": 0.5}, "look": "classic"},
       "settings: languages with levels, and the chosen look; nothing else")
    x = doc["tables"]["swiftrecs"]
    ok(len(x["signals"]) == db.one("SELECT COUNT(*) c FROM signals WHERE user_id='u1'")["c"] and x["truncated"] == 0,
       "the swiftrecs table holds every raw signal, untruncated")
    ok(sorted((p["id"], p["source"]) for p in x["plays"]) == [(120, "manual"), (120, "manual"), (600, "netflix")],
       "viewings logged here (by hand, Netflix) are kept; Remux's are not")
    ok("movie:13" in x["inferred"] and "movie:122" in x["inferred"] and "movie:603" not in x["inferred"], "inferred marks the ratings that were not answered here")
    ext_parse(data, "SwiftRecs' backup")
    return data, doc


def ext_file_checks(c2):
    """A file made by the extension's makeBackup imports with the expected signals."""
    sample = {
        "settings": {"apiKey": "ab" * 16, "country": "GB", "services": [{"key": "netflix", "name": "Netflix", "logo": "/n.jpg"}],
                     "langs": ["en", "fr", "zz"], "langLevels": {"fr": 0.5}, "groups": ["thrillers"], "setupDone": True, "look": "minimal", "ratings": None},
        "ratings": [
            {"type": "movie", "id": 603, "value": "love", "ts": NOW - 100, "title": "The Matrix", "year": 1999, "poster": "/p.jpg"},
            {"type": "movie", "id": 680, "value": "like", "ts": NOW - 200, "title": "Pulp Fiction", "year": 1994, "poster": None},
            {"type": "movie", "id": 550, "value": "ok", "ts": NOW - 300, "title": "", "year": None, "poster": None},
            {"type": "tv", "id": 1396, "value": "dislike", "ts": NOW - 400, "title": "", "year": None, "poster": None},
            {"type": "movie", "id": 13, "value": "unseen", "ts": NOW - 500, "title": "", "year": None, "poster": None},
            {"type": "movie", "id": 777, "value": "love", "ts": NOW - 50 * DAY, "title": "", "year": None, "poster": None},   # older than u2's own answer
            {"type": "movie", "id": 778, "value": "dislike", "ts": NOW - 60, "title": "", "year": None, "poster": None},     # newer than u2's own answer
        ],
        "aspects": [{"type": "movie", "id": 603, "aspect": "story", "value": 1, "ts": NOW - 99},
                    {"type": "movie", "id": 603, "aspect": "humour", "value": -1, "ts": NOW - 98}],
        "watchlist": [{"type": "movie", "id": 27205, "title": "Inception", "year": 2010, "poster": "/i.jpg", "backdrop": "/b.jpg", "ts": NOW - 700},
                      {"type": "movie", "id": 900, "title": "", "year": None, "poster": None, "backdrop": None, "ts": NOW - 800}],
        "tvs": [{"id": "abc123", "kind": "homeassistant", "name": "Living room", "address": "http://192.168.1.5:8123", "token": "tok-" + "x" * 20}],
    }
    # u2's own answers: one newer than the file's (kept), one older (replaced by the file's), and a Remux watch.
    db.set_signal("u2", "movie", 777, "onboard", -0.8, ts=NOW - 10 * DAY)
    db.set_signal("u2", "movie", 778, "thumb", 1.0, ts=NOW - 90 * DAY)
    db.set_signal("u2", "movie", 900, "watchlist", 0.4, ts=NOW - 5 * DAY)
    db.set_signal("u2", "movie", 603, "watch", 0.7, ts=NOW - 30 * DAY)
    if EXT:
        (TMP / "sample.json").write_text(json.dumps(sample), encoding="utf-8")
        ext("make", TMP / "sample.json", TMP / "from-ext.json")
        text = (TMP / "from-ext.json").read_text(encoding="utf-8")
        ok('"app": "Picks"' in text and "tok-" not in text and "abab" not in text, "the extension's makeBackup wrote a Picks file without secrets")
    else:
        print("SKIP making the sample with the extension's makeBackup: picks-extension/ or Node is not here; using the same document written here")
        doc = {"format": "picks-backup", "version": 1, "app": "Picks", "appVersion": "0.1.0", "created": "2026-12-08T10:00:00.000Z",
               "includesSecrets": False, "tables": {**sample, "settings": {k: v for k, v in sample["settings"].items() if k != "apiKey"},
                                                     "tvs": [{k: v for k, v in sample["tvs"][0].items() if k != "token"}]}}
        text = json.dumps(doc)
    before = snapshot("u2")
    sigver = db.one("SELECT sigver FROM users WHERE id='u2'")["sigver"]
    r = c2.post("/api/backup/preview", json={"text": text})
    ok(r.status_code == 200, f"preview of the extension's file answers 200 ({r.text[:200]})")
    p = r.json()
    ok(p["from"]["app"] == "Picks" and p["from"]["appVersion"] == "0.1.0" and p["from"]["created"].startswith("2026-12-08"), "preview says where the file is from")
    ok(p["counts"]["ratings"] == 7 and p["counts"]["watchlist"] == 2 and p["counts"]["aspects"] == 2 and p["counts"]["settings"] is True,
       f"preview counts ({p['counts']})")
    ok(p["new"] == {"ratings": 4, "watchlist": 1, "aspects": 2, "settings": 1} and p["updated"] == {"ratings": 1},
       f"preview: what would be added and updated ({p['new']}, {p['updated']})")
    ok(p["skipped"] == {"tvs": 1, "unseen": 1, "older": 1, "same": 1, "unknown": 1}, f"preview: what would be skipped ({p['skipped']})")
    ok(snapshot("u2") == before, "a preview changes nothing")
    r = c2.post("/api/backup/import", json={"text": text})
    ok(r.status_code == 400 and "confirm" in r.json()["detail"] and snapshot("u2") == before, "an import without confirm is refused and stores nothing")
    r = c2.post("/api/backup/import", json={"text": text, "confirm": True, "user_id": "u1"})
    ok(r.status_code == 200, "the import answers 200")
    res = r.json()
    ok(res["added"] == p["new"] and res["updated"] == p["updated"] and res["skipped"] == p["skipped"], "the import did what the preview said")
    ok(sig("u2", "movie", 603, "onboard")[:2] == (1.0, NOW - 100), "love -> own answer 1.0 with the file's time")
    ok(sig("u2", "movie", 680, "onboard")[0] == engine.LIKE, "like -> 0.75")
    ok(sig("u2", "movie", 550, "onboard")[0] == 0.1, "ok -> 0.1")
    ok(sig("u2", "tv", 1396, "onboard")[0] == -0.8, "dislike -> -0.8")
    ok(not db.one("SELECT 1 FROM signals WHERE user_id='u2' AND tmdb_id=13"), "unseen stores nothing")
    ok(sig("u2", "movie", 777, "onboard")[0] == -0.8, "an own answer newer than the file's is kept")
    ok(sig("u2", "movie", 778, "onboard")[:2] == (-0.8, NOW - 60) and sig("u2", "movie", 778, "thumb")[0] == 1.0,
       "the file's newer answer is added beside the older one (which is not deleted, and no longer counts)")
    ok(engine.load_signals("u2")[("movie", 778)]["w"] == -0.8, "the engine reads the newer answer")
    ok(sig("u2", "movie", 27205, "want")[:2] == (0.4, NOW - 700) and not sig("u2", "movie", 900, "want"),
       "watchlist: missing titles go on SwiftRecs' own list; one already on the Remux list is left alone")
    ok(sig("u2", "movie", 603, "watch") == before_watch(before), "the Remux watch row is untouched")
    ok({r["aspect"]: r["value"] for r in db.q("SELECT aspect, value FROM aspects WHERE user_id='u2'")} == {"story": 1, "humour": -1}, "aspects imported")
    ok(json.loads(db.one("SELECT langs FROM users WHERE id='u2'")["langs"]) == {"en": 1.0, "fr": 0.5}, "languages filled (none before); an unknown code is dropped")
    ok(db.one("SELECT sigver FROM users WHERE id='u2'")["sigver"] > sigver, "sigver is bumped, so picks rebuild")
    after = snapshot("u2")
    gone = {r[:3] for r in before["signals"]} - {r[:3] for r in after["signals"]}
    ok(not gone and set(before["aspects"]) <= set(after["aspects"]) and set(before["plays"]) <= set(after["plays"]), "nothing was deleted")
    remux_rows = lambda s: [r for r in s["signals"] if r[2] in backup.REMUX_SOURCES]
    ok(remux_rows(after) == remux_rows(before), "no Remux-sourced row was written or changed")
    # Importing the same file again changes nothing but the time stamps of nothing: all is already here.
    r = c2.post("/api/backup/import", json={"text": text, "confirm": True})
    ok(r.json()["added"] == {} and r.json()["updated"] == {} and snapshot("u2")["signals"] == after["signals"], "a second import of the same file adds nothing")
    r = c2.post("/api/backup/preview", json={"text": text})
    ok(r.json()["skipped"].get("settings") == 1, "languages already set are kept")
    return text


def before_watch(snap):
    return next((r[3:] for r in snap["signals"] if r[:3] == ("movie", 603, "watch")), None)


def round_trip(data, c3):
    """SwiftRecs -> file -> a fresh person: the same signals the picks are built from."""
    r = c3.post("/api/backup/import", json={"text": data.decode(), "confirm": True})
    ok(r.status_code == 200, f"a SwiftRecs file imports into a fresh person ({r.json()})")
    res = r.json()
    ok(res["skipped"].get("from_remux") == 9 and "not_answered" not in res["skipped"],
       f"Remux-derived signals are not written; inferred ratings are not turned into answers ({res['skipped']})")
    own = lambda uid: sorted((r[0], r[1], r[2], round(r[3], 4), int(r[4]), r[5]) for r in db.q(
        "SELECT media_type, tmdb_id, source, weight, ts, detail FROM signals WHERE user_id=? AND source IN (%s)" % ",".join("?" * len(backup.RESTORABLE)),
        (uid, *backup.RESTORABLE)))
    ok(own("u3") == own("u1"), "every one of the person's own signals comes back exactly (source, weight, note, time)")
    ok(sig("u3", "movie", 120, "rewatch")[:1] == sig("u1", "movie", 120, "rewatch")[:1] and int(sig("u3", "movie", 120, "rewatch")[1]) == int(sig("u1", "movie", 120, "rewatch")[1]),
       "viewings logged by hand come back, with SwiftRecs' own rewatch mark")
    ok(snapshot("u3")["plays"] == [p for p in snapshot("u1")["plays"] if p[5] != "remux"], "hand-logged and Netflix viewings come back; Remux's do not")
    ok(snapshot("u3")["aspects"] == [(a[0], a[1], a[2], a[3], int(a[4])) for a in snapshot("u1")["aspects"]], "aspects come back")
    ok(json.loads(db.one("SELECT langs FROM users WHERE id='u3'")["langs"]) == {"en": 1.0, "hi": 0.5}, "language weights come back exactly")
    ok(not db.one("SELECT 1 FROM signals WHERE user_id='u3' AND source IN ('watch','abandon','progress','favorite','favorite_unseen','rating','watchlist')"),
       "no Remux row was made up")
    # The next Remux history read brings back what Remux holds; then the picks see the same evidence as before.
    for r in db.q("SELECT media_type, tmdb_id, source, weight, ts, detail FROM signals WHERE user_id='u1' AND source IN ('watch','abandon','progress','favorite','favorite_unseen','rating','watchlist')"):
        db.set_signal("u3", r[0], r[1], r[2], r[3], r[5], ts=r[4])
    a, b = engine.load_signals("u1"), engine.load_signals("u3")
    ok(set(a) == set(b) and all(abs(a[k]["w"] - b[k]["w"]) < 1e-9 and a[k]["sources"] == b[k]["sources"] and abs(a[k]["eff"] - b[k]["eff"]) < 1e-6 for k in a),
       "after Remux is read again, the engine's evidence for every title is the same as the original person's")
    ok(engine.load_aspects("u1") == engine.load_aspects("u3"), "and the parts singled out are the same")
    r = c3.get("/api/backup")
    ext_parse(r.content, "a backup of the restored person")
    # Restoring the same file again adds nothing.
    r = c3.post("/api/backup/preview", json={"text": data.decode()})
    ok(r.json()["new"] == {} and r.json()["updated"] == {}, "restoring the same SwiftRecs file again would add nothing")


def merge_checks(c4):
    """A SwiftRecs file onto someone with answers of their own: the newer answer wins, nothing is removed."""
    db.set_signal("u4", "movie", 603, "thumb", -0.8, ts=NOW - DAY)          # newer than u1's love
    db.set_signal("u4", "movie", 550, "onboard", 1.0, ts=NOW - 100 * DAY)  # older than u1's ok
    db.run("INSERT INTO aspects(user_id, media_type, tmdb_id, aspect, value, ts) VALUES('u4','movie',603,'story',-1,?)", (NOW + DAY,))   # clearly newer than the file, however long the run takes
    before = snapshot("u4")
    r = c4.post("/api/backup/import", json={"text": U1_TEXT, "confirm": True})
    ok(r.status_code == 200, "merge import answers 200")
    ok(engine.load_signals("u4")[("movie", 603)]["w"] == -0.8 and not sig("u4", "movie", 603, "onboard"), "a newer local answer is kept over the file's")
    ok(sig("u4", "movie", 550, "onboard")[:2] == (0.1, NOW - 12 * DAY), "an older local answer is replaced by the file's newer one")
    ok(db.one("SELECT value FROM aspects WHERE user_id='u4' AND tmdb_id=603 AND aspect='story'")["value"] == -1, "a newer local part answer is kept")
    after = snapshot("u4")
    ok({r[:3] for r in before["signals"]} <= {r[:3] for r in after["signals"]} and {r[:3] for r in before["aspects"]} <= {r[:3] for r in after["aspects"]},
       "nothing was deleted")


def refusals(c2):
    before = snapshot("u2")
    good = json.loads(U1_TEXT)
    cases = [
        ({"text": "not json {"}, "could not be read as JSON"),
        ({"text": json.dumps({"format": "other", "version": 1, "tables": {}})}, "not a backup from this app"),
        ({"text": json.dumps({**good, "version": 2})}, "newer version"),
        ({"text": json.dumps({**good, "version": "1"})}, "no valid version"),
        ({"text": json.dumps({**good, "version": 1.5})}, "no valid version"),
        ({"text": json.dumps({k: v for k, v in good.items() if k != "tables"})}, "no tables"),
        ({"text": json.dumps({**good, "tables": {"ratings": [], "watchlist": [{"type": "film", "id": 1}]}})}, "nothing in it"),
        ({"text": '{"format":"picks-backup","version":NaN,"tables":{}}'}, "could not be read as JSON"),
        ({"text": " " * (backup.MAX_BYTES + 1)}, "too large"),
        ({"text": 5}, "not a backup file"),
        ({"nothing": True}, "not a backup file"),
    ]
    for body, words in cases:
        for path in ("/api/backup/preview", "/api/backup/import"):
            r = c2.post(path, json={**body, "confirm": True})
            ok(r.status_code == 400 and words in r.json().get("detail", ""), f"{path} refuses ({words}): {r.json().get('detail')}")
    r = c2.post("/api/backup/import", content=b"[1,2]", headers={"Content-Type": "application/json"})
    ok(r.status_code == 400, "a body that is not an object is refused")
    r = c2.post("/api/backup/import", content=b"x" * (backup.MAX_BODY + 10), headers={"Content-Type": "application/json"})
    ok(r.status_code == 400 and "too large" in r.json()["detail"], "an oversized request is refused before it is read as JSON")
    bad = {**good, "tables": {**good["tables"], "ratings": good["tables"]["ratings"] + [{"type": "movie", "id": 5, "value": "meh"}, {"type": "movie", "id": 2 ** 40, "value": "love"}, "x"]}}
    r = c2.post("/api/backup/preview", json={"backup": bad})
    ok(r.status_code == 200 and r.json()["skipped"]["damaged"] == 3, "bad records are dropped and counted, the rest still read (parsed JSON accepted too)")
    ok(snapshot("u2") == before, "refused files stored nothing")
    r = TestClient(main.app).post("/api/backup/import", json={"text": U1_TEXT, "confirm": True})
    ok(r.status_code == 401, "signed out: refused")
    ok(TestClient(main.app).get("/api/backup").status_code == 401, "signed out: no backup")


def isolation(c1_before):
    ok(snapshot("u1") == c1_before, "importing into other people never touched the first person's data")


def truncation():
    full, _ = backup.build("u1")
    keep = backup.MAX_BYTES
    try:
        backup.MAX_BYTES = len(full) - 400
        data, dropped = backup.build("u1")
    finally:
        backup.MAX_BYTES = keep
    doc = json.loads(data)
    ok(dropped > 0 and doc["tables"]["swiftrecs"]["truncated"] == dropped and len(data) <= len(full) - 400,
       f"over the limit, the extra table gives way first and says so (truncated: {dropped})")
    kept = doc["tables"]["swiftrecs"]["signals"] + doc["tables"]["swiftrecs"]["plays"]
    gone_newest = max((s["ts"] for s in json.loads(full)["tables"]["swiftrecs"]["signals"] if s not in kept), default=0)
    ok(all(s["ts"] >= gone_newest for s in kept), "the oldest rows were the ones left out")
    ok(doc["tables"]["ratings"] == json.loads(full)["tables"]["ratings"], "the shared tables stay whole")
    ext_parse(data, "a truncated backup")


try:
    c1, c2, c3, c4 = (client_for(f"u{i}", f"Person {i}") for i in range(1, 5))
    seed_u1(c1)
    data, doc = export_checks(c1)
    U1_TEXT = data.decode()
    u1_before = snapshot("u1")
    ext_file_checks(c2)
    round_trip(data, c3)
    merge_checks(c4)
    refusals(c2)
    isolation(u1_before)
    truncation()
    print(f"\n{len(PASSED)} checks passed" + ("" if EXT else " (the extension's parser was not run: picks-extension/ or Node is missing)"))
finally:
    try:
        db._conn.close()
    except Exception:
        pass
    shutil.rmtree(TMP, ignore_errors=True)
