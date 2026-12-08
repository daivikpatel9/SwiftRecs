"""Bad input must get a 400/404/422 answer, never a 500 and never be stored.

    python scripts/test_api_validation.py

Runs the app in-process (FastAPI's TestClient) on an empty temporary database with a made-up signed-in admin. Starts
no server and no background sync, and contacts neither Remux nor TMDB: every request here is refused before that.
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="swiftrecs-api-"))
os.environ.update(DATA_DIR=str(TMP), NO_DOTENV="1")
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app import db, main  # noqa: E402

db.run("INSERT INTO users(id, name, is_admin, app_admin, onboarded) VALUES('u1', 'Tester', 1, 1, 1)")
db.run("INSERT INTO sessions(sid, user_id, remux_token, created) VALUES('sid1', 'u1', 'tok', 0)")
client = TestClient(main.app)   # not used as a context manager, so the sync loops never start
client.cookies.set(main.COOKIE, "sid1")
failed = []


def expect(method, path, body, codes, note=""):
    r = client.request(method, path, json=body)
    good = r.status_code in codes
    print(f"{'PASS' if good else 'FAIL'} {method} {path} {body!r:.70} -> {r.status_code} {note}")
    if not good:
        failed.append((path, body, r.status_code, r.text[:200]))
    return r


BAD = (400, 422)
try:
    for body in ({"type": "movie", "id": 5, "value": ["love"]}, {"type": "movie", "id": 1e20, "value": "love"},
                 {"type": "movie", "id": 10 ** 20, "value": "love"}, {"type": "movie", "id": -3, "value": "love"},
                 {"type": "movie", "id": True, "value": "love"}, {"type": "film", "id": 5, "value": "love"},
                 {"type": "movie", "id": 5, "value": {"x": 1}}):
        expect("POST", "/api/rate", body, BAD)
    assert db.one("SELECT COUNT(*) c FROM signals")["c"] == 0, "a bad rating was stored"
    expect("POST", "/api/rate", {"type": "movie", "id": 5, "value": "like"}, (200,))
    assert db.one("SELECT weight FROM signals WHERE tmdb_id=5")["weight"] == 0.75, "like is not 0.75"
    for body in ({"langs": {"en": "x"}}, {"langs": 5}, {"langs": {"en": [1]}}):
        expect("POST", "/api/profile/languages", body, BAD)
    for body in ({"groups": 5}, {"groups": [[1]]}, {"groups": "thriller"}):
        expect("POST", "/api/profile/groups", body, BAD)
    for body in ({"langs": 5}, {"langs": [["hi"]]}):
        expect("POST", "/api/profile/dub", body, BAD)
    for body in ({"moods": 5}, {"moods": [1, 2]}, {"moods": ["laugh"], "langs": 7}):
        expect("POST", "/api/moodpick", body, BAD)
    # Seen titles: rewatch is none, less or any; anything else is refused before TMDB is asked.
    for bad in ("maybe", "NONE", "hide", 1, ["any"], True):
        r = expect("POST", "/api/moodpick", {"moods": ["laugh"], "rewatch": bad}, (400,))
        assert r.json()["detail"] == "rewatch is none, less or any", r.text
        expect("POST", "/api/filter", {"genres": [35], "rewatch": bad}, (400,))
    expect("POST", "/api/progress", {"id": 1e20, "season": 1, "episode": 1}, BAD)
    expect("POST", "/api/progress", {"id": 5, "season": "x", "episode": 1}, BAD)
    r = expect("GET", "/api/progress", None, (200,), "(no Remux: an empty map)")
    assert r.json() == {"items": {}}, "progress without Remux is not an empty map"
    expect("POST", "/api/play", {"type": "movie", "id": 5, "session_id": "s", "from_start": "maybe"}, BAD)
    expect("POST", "/api/plays", {"type": "movie", "id": 5, "date": "0001-01-01"}, BAD)
    expect("POST", "/api/plays", {"type": "movie", "id": 1e20}, BAD)
    expect("POST", "/api/plays/set", {"type": "movie", "id": 5, "count": 2, "last": "0001-01-01"}, BAD)
    expect("POST", "/api/plays/set", {"type": "movie", "id": 5, "count": "lots"}, BAD)
    expect("POST", "/api/plays/remove", {"id": "abc"}, BAD)
    expect("POST", "/api/catalogs/lists/remove", {"id": "abc"}, BAD)
    expect("POST", "/api/import/netflix/save", {"items": 5}, BAD)
    expect("POST", "/api/import/netflix/save", {"items": [{"type": "movie", "id": 7}, {"type": "movie", "id": "x"}]}, BAD)
    assert not db.one("SELECT 1 FROM signals WHERE source='netflix'"), "part of a bad Netflix import was stored"
    expect("POST", "/api/import/prefs", {"fav_import": "nope"}, BAD)
    expect("POST", "/api/import/prefs", {"party_titles": "maybe"}, BAD)
    r = expect("POST", "/api/import/prefs", {"party_titles": "false"}, (200,))
    assert r.json()["prefs"]["party_titles"] is False, '"false" switched party_titles on'
    expect("POST", "/api/scores", {"items": 5}, BAD)
    r = expect("POST", "/api/admin/film-model", {"on": "false"}, (200,))
    assert r.json()["on"] is False, '"false" switched the film model on'
    expect("POST", "/api/admin/film-model", {"on": "maybe"}, BAD)
    expect("POST", "/api/admin/film-model", {"on": True}, (200,))
    expect("POST", "/api/admin/buttons", {"remux": "yes"}, BAD)
    r = expect("POST", "/api/admin/buttons", {"remux": "false"}, (200,))
    assert r.json()["buttons"]["remux"] is False
    r = expect("POST", "/api/admin/all-devices", {"on": "false"}, (200,))
    assert r.json()["until"] == 0, '"false" turned the all-devices switch on'
    expect("POST", "/api/admin/all-devices", {"on": "soon"}, BAD)
    expect("POST", "/api/admin/set-admin", {"user_id": "u1", "admin": "no"}, BAD)
    expect("GET", "/api/title/movie/-1", None, (404,))
    expect("GET", "/api/title/movie/-1/extra", None, (404,))
    r = expect("GET", "/api/no-such-thing", None, (404,))
    assert r.headers["content-type"].startswith("application/json"), "unknown API path served the page"
    expect("GET", "/", None, (200,))
    # Ratings shown: the server's choice, a person's own, and back again. Other saved preferences survive.
    expect("POST", "/api/admin/ratings", {"ratings": ["tmdb", "stars"]}, BAD)
    assert expect("POST", "/api/admin/ratings", {"ratings": ["rt", "tmdb"]}, (200,)).json()["ratings"] == ["tmdb", "rt"]
    assert client.get("/api/config").json()["ratings"] == ["tmdb", "rt"]
    assert client.get("/api/me").json()["ratings"] is None
    expect("POST", "/api/prefs/ratings", {"ratings": "rt"}, BAD)
    assert expect("POST", "/api/prefs/ratings", {"ratings": ["rt_audience"]}, (200,)).json()["ratings"] == ["rt_audience"]
    assert client.get("/api/me").json()["ratings"] == ["rt_audience"]
    assert expect("POST", "/api/prefs/ratings", {"ratings": []}, (200,)).json()["ratings"] == []
    assert expect("POST", "/api/prefs/ratings", {"ratings": None}, (200,)).json()["ratings"] is None
    # The look: the server's, a person's own, and back again.
    expect("POST", "/api/admin/look", {"look": "neon"}, BAD)
    assert expect("POST", "/api/admin/look", {"look": "minimal"}, (200,)).json()["look"] == "minimal"
    assert client.get("/api/config").json()["look"] == "minimal" and client.get("/api/me").json()["look"] is None
    expect("POST", "/api/prefs/look", {"look": 5}, BAD)
    assert expect("POST", "/api/prefs/look", {"look": "classic"}, (200,)).json()["look"] == "classic"
    assert client.get("/api/me").json()["look"] == "classic" and client.get("/api/me").json()["ratings"] is None
    assert expect("POST", "/api/prefs/look", {"look": None}, (200,)).json()["look"] is None
    expect("POST", "/api/admin/look", {"look": "classic"}, (200,))
    expect("GET", "/api/title/movie/-1/trailer", None, (404,))
    # Plain-video trailers: bad addresses are refused before anything is looked up, and the switch really switches.
    expect("GET", "/api/trailer/not-a-key/video", None, (404,))
    expect("GET", "/api/trailer/FiL1_5DWV7Y/subtitles", None, (404,))
    expect("POST", "/api/admin/direct-trailers", {"on": "maybe"}, BAD)
    assert expect("POST", "/api/admin/direct-trailers", {"on": False}, (200,)).json()["direct_trailers"] is False
    assert client.get("/api/config").json()["direct_trailers"] is False
    expect("GET", "/api/trailer/FiL1_5DWV7Y/video", None, (404,), "switched off")
    # The catalog link: off until switched on, readable without a session, dead once renewed or switched off.
    assert expect("GET", "/api/addon", None, (200,)).json() == {"enabled": False, "url": "", "catalogs": [c[3] for c in main.addon.CATALOGS]}
    expect("POST", "/api/addon", {"enabled": "maybe"}, BAD)
    url = expect("POST", "/api/addon", {"enabled": True}, (200,)).json()["url"]
    path = url.split("testserver", 1)[1]
    assert expect("POST", "/api/addon", {"enabled": True}, (200,)).json()["url"] == url, "switching on twice changed the link"
    client.cookies.clear()
    m = expect("GET", path, None, (200,))
    assert m.headers["access-control-allow-origin"] == "*" and len(m.json()["catalogs"]) == 4
    base = path.rsplit("/", 1)[0]
    assert expect("GET", base + "/catalog/movie/swiftrecs-watchlist.json", None, (200,)).json() == {"metas": []}
    assert expect("GET", base + "/catalog/series/swiftrecs-watchlist/skip=100.json", None, (200,)).json() == {"metas": []}
    expect("GET", base + "/catalog/movie/nope.json", None, (404,))
    r = expect("GET", "/addon/not-a-real-link-at-all/manifest.json", None, (404,))
    assert r.headers["content-type"].startswith("application/json")
    expect("GET", "/api/addon", None, (401,))
    client.cookies.set(main.COOKIE, "sid1")
    new = expect("POST", "/api/addon", {"renew": True}, (200,)).json()["url"]
    assert new != url
    expect("GET", path, None, (404,), "old link after renew")
    assert expect("POST", "/api/addon", {"enabled": False}, (200,)).json()["enabled"] is False
    expect("GET", new.split("testserver", 1)[1], None, (404,), "link after switching off")
    assert expect("POST", "/api/addon", {"renew": True}, (200,)).json()["enabled"] is False, "renew switched it on"
finally:
    client.close()
    db._conn.close()
    shutil.rmtree(TMP, ignore_errors=True)

print(f"\n{'all passed' if not failed else f'{len(failed)} FAILED'}")
for f in failed:
    print("  ", f)
sys.exit(1 if failed else 0)
