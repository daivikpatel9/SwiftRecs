"""Connected TVs, now playing and access tokens (app/tv.py), with the TV and Remux replaced by fakes.

Run: python scripts/test_tv.py
No TV, Remux or network is touched: the two TV drivers and the Remux calls are swapped for in-memory stand-ins.
"""
import asyncio
import json
import os
import shutil
import sys
import tempfile
import time

TMP = tempfile.mkdtemp(prefix="swiftrecs-tv-")
os.environ["DATA_DIR"] = TMP
os.environ["NO_DOTENV"] = "1"
os.environ["REMUX_API_KEY"] = "serverkey"
os.environ["REMUX_URL"] = "http://remux.invalid"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient  # noqa: E402

from app import db, extras, main, remux, tv  # noqa: E402

failed = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failed.append(name)


# ---- fakes -----------------------------------------------------------------------------------------------------
TV = {"on": False, "sent": [], "fail": False}
REMUX = {"sessions": [], "calls": [], "app_signed_in": True, "starts": [], "resolved": 0}


async def fake_do(row, command):
    if TV["fail"]:
        raise tv.TVError("The TV did not answer.")
    TV["sent"].append(command)
    was = TV["on"]
    if command == "power_on":
        TV["on"] = True
    elif command == "power_off":
        TV["on"] = False
    elif command == "power":
        TV["on"] = not was
    elif command == "open_app" and REMUX.get("open_adds") is not None:
        REMUX["sessions"].extend(dict(s) for s in REMUX["open_adds"])      # what appears when the app opens, as given
    elif command == "open_app" and REMUX["app_signed_in"]:
        # the app starts and reports in to Remux from the TV's address, signed in as Ann
        REMUX["sessions"].append({"Id": "dev-tv", "DeviceId": "dev-tv", "UserId": "u1", "DeviceName": "Shield",
                                  "Client": "Jellyfin Android TV", "RemoteEndPoint": row["host"],
                                  "SupportsRemoteControl": True, "NowPlayingItem": None, "PlayState": {}})
    return {"was_on": was}


async def fake_state(row):
    if TV["fail"]:
        raise tv.TVError("The TV did not answer.")
    return {"on": TV["on"], "app": "org.jellyfin.androidtv", "volume": 40, "muted": False}


async def fake_sessions(token):
    return [dict(s) for s in REMUX["sessions"]]


async def fake_call(method, path, token=None, params=None, json=None, **kw):
    REMUX["calls"].append((path, token, params))
    if method == "GET" and path == "/Items" and REMUX.get("resume_list") is not None:
        if REMUX["resume_list"] == "down":
            raise remux.RemuxError("Cannot reach Remux: ConnectError")
        if (params or {}).get("Filters") == "IsResumable":
            return 200, {"Items": REMUX["resume_list"]}
        if (params or {}).get("Ids"):
            return 200, {"Items": [{"Id": "ser-bb", "Type": "Series", "ProviderIds": {"Tmdb": "1396"}}]}
    if method == "GET" and path.startswith("/Items/") and (params or {}).get("userId") and REMUX.get("resume"):
        return 200, {"RunTimeTicks": 8160 * 10**7, "UserData": {"PlaybackPositionTicks": REMUX["resume"] * 10**7}}
    return 204, None


async def fake_play_on(token, session_id, item_id, start_seconds=None, wait=12):
    REMUX["calls"].append(("play", token, session_id, item_id))
    REMUX["starts"].append((session_id, item_id, start_seconds))
    for s in REMUX["sessions"]:
        if s["Id"] == session_id:
            s["NowPlayingItem"] = {"Id": item_id, "Name": "The Matrix", "Type": "Movie", "RunTimeTicks": 8160 * 10**7,
                                   "ProviderIds": {"Tmdb": "603"}}
            s["PlayState"] = {"PositionTicks": 600 * 10**7, "IsPaused": False}
            return {"sent": True, "confirmed": True}
    return {"sent": False, "confirmed": False, "status": 404}


async def fake_resolve(me, mt, tid):
    REMUX["resolved"] += 1
    return "item-603"


async def fake_play_id(me, mt, tid, item_id):
    return item_id


async def no_poster(np):
    return np


async def no_sleep(_):
    return None

tv.tv_do, tv.tv_state, tv._poster = fake_do, fake_state, no_poster
real_play_on = remux.play_on
remux.sessions, remux.call, remux.play_on = fake_sessions, fake_call, fake_play_on
main._resolve, main._play_id = fake_resolve, fake_play_id
real_sleep = asyncio.sleep
tv.asyncio.sleep = no_sleep       # tv.asyncio is the shared module; restored at the end


# ---- people, sessions, TVs -------------------------------------------------------------------------------------
db.run("INSERT INTO users(id,name,is_admin,app_admin,onboarded) VALUES('u1','Ann',1,1,1)")
db.run("INSERT INTO users(id,name,onboarded) VALUES('u2','Bob',1)")
db.run("INSERT INTO users(id,name,onboarded) VALUES('u3','Cy',1)")
for sid, uid in (("s1", "u1"), ("s2", "u2"), ("s3", "u3")):
    db.run("INSERT INTO sessions VALUES(?,?,?,?)", (sid, uid, "tok-" + uid, time.time()))


def client(sid=None, bearer=None):
    c = TestClient(main.app)
    if sid:
        c.cookies.set(main.COOKIE, sid)
    if bearer:
        c.headers["Authorization"] = "Bearer " + bearer
    return c

ann, bob, cy, nobody = client("s1"), client("s2"), client("s3"), client()
db.run("INSERT INTO tvs(id,owner,name,kind,host,app,created) VALUES('shared1','','Living room','androidtv','192.168.250.250','org.jellyfin.androidtv',1)")
db.run("INSERT INTO tv_access VALUES('shared1','u1',1)")
db.run("INSERT INTO tvs(id,owner,name,kind,host,app,created) VALUES('bobs','u2','Bedroom','appletv','192.168.250.251','org.jellyfin.swiftfin',1)")
db.run("INSERT INTO tv_access VALUES('bobs','u2',1)")

try:
    # ---- access rules
    check("signed-out caller is refused", nobody.get("/api/tv").status_code == 401)
    check("Bob sees only his own TV", [t["id"] for t in bob.get("/api/tv").json()["tvs"]] == ["bobs"])
    check("Bob cannot command a TV he has no access to", bob.post("/api/tv/shared1/command", json={"command": "pause"}).status_code == 403)
    check("Ann (admin) cannot use Bob's personal TV", ann.post("/api/tv/bobs/command", json={"command": "pause"}).status_code == 403)
    check("Ann (admin) cannot edit Bob's personal TV", ann.post("/api/tv/bobs/update", json={"name": "x"}).status_code == 403)
    check("non-admin cannot open the sharing screen", bob.get("/api/admin/tvs").status_code == 403)
    check("non-admin cannot pair a shared TV", bob.post("/api/tv/pair/start", json={"kind": "androidtv", "host": "192.168.1.9", "shared": True}).status_code == 403)
    check("pairing refuses an outside address", ann.post("/api/tv/pair/start", json={"kind": "androidtv", "host": "8.8.8.8"}).status_code == 400)
    check("pairing refuses a host name", ann.post("/api/tv/pair/start", json={"kind": "androidtv", "host": "evil.example"}).status_code == 400)
    check("pairing refuses loopback", ann.post("/api/tv/pair/start", json={"kind": "appletv", "host": "127.0.0.1"}).status_code == 400)
    check("pairing refuses an unknown kind", ann.post("/api/tv/pair/start", json={"kind": "roku", "host": "192.168.1.9"}).status_code == 400)
    check("finishing an unknown pairing is refused", ann.post("/api/tv/pair/finish", json={"pair": "nope", "code": "1234"}).status_code == 404)

    check("admin shares the TV with Bob", ann.post("/api/admin/tv/shared1/access", json={"users": ["u1", "u2"]}).status_code == 200)
    check("sharing with an unknown person is refused", ann.post("/api/admin/tv/shared1/access", json={"users": ["zz"]}).status_code == 400)
    shared = next(t for t in bob.get("/api/tv").json()["tvs"] if t["id"] == "shared1")
    check("a newly shared TV starts switched off for Bob", shared["enabled"] is False and shared["can_edit"] is False)
    check("Bob cannot use it until he switches it on", bob.post("/api/tv/shared1/command", json={"command": "pause"}).status_code == 403)
    check("Bob switches it on", bob.post("/api/tv/shared1/update", json={"enabled": True}).json()["tv"]["enabled"] is True)
    check("Bob still cannot rename a shared TV", bob.post("/api/tv/shared1/update", json={"name": "Mine"}).status_code == 403)
    check("Cy cannot switch on a TV he was not given", cy.post("/api/tv/shared1/update", json={"enabled": True}).status_code == 403)
    check("a bad switch value is refused", bob.post("/api/tv/shared1/update", json={"enabled": "maybe"}).status_code == 400)

    # ---- commands
    TV["sent"].clear()
    check("a key press reaches the TV", bob.post("/api/tv/shared1/command", json={"command": "up"}).json() == {"ok": True, "via": "tv"} and TV["sent"] == ["up"])
    check("an unknown command is refused", bob.post("/api/tv/shared1/command", json={"command": "explode"}).status_code == 400)
    check("seek with nothing playing says so", bob.post("/api/tv/shared1/command", json={"command": "seek", "value": 10}).status_code == 409)
    TV["fail"] = True
    check("an unreachable TV gives a clear error", bob.post("/api/tv/shared1/command", json={"command": "up"}).status_code == 502)
    st = bob.get("/api/tv/shared1/state").json()
    check("an unreachable TV reports unavailable", st["state"] == "unavailable" and st["available"] is False)
    TV["fail"] = False
    check("a TV that is off reports off", bob.get("/api/tv/shared1/state").json()["state"] == "off")

    # ---- one-tap play: off -> on -> app -> session appears -> playing
    def play_and_wait(c, tv_id, body):
        r = c.post(f"/api/tv/{tv_id}/play", json=body)
        if r.status_code != 200:
            return r, None
        for _ in range(200):
            j = c.get("/api/tv/job/" + r.json()["job"]).json()
            if j["finished"]:
                return r, j
            time.sleep(0.02)
        return r, j

    TV["sent"].clear()
    r, job = play_and_wait(bob, "shared1", {"type": "movie", "id": 603})
    check("play job finishes as playing", job and job["ok"], str(job))
    check("the TV was switched on, then the app opened", TV["sent"] == ["power_on", "open_app"], str(TV["sent"]))
    check("the play command used the server key (app is signed in as someone else)",
          ("play", "serverkey", "dev-tv", "item-603") in REMUX["calls"])
    check("the TV learned which Remux device it is", db.one("SELECT device_id FROM tvs WHERE id='shared1'")["device_id"] == "dev-tv")
    check("another person cannot read Bob's job", ann.get("/api/tv/job/" + r.json()["job"]).status_code == 404)
    st = bob.get("/api/tv/shared1/state").json()
    check("state shows what is playing", st["state"] == "playing" and st["title"] == "The Matrix" and st["position"] == 600 and st["duration"] == 8160, str(st))
    check("states lists Bob's switched-on TVs", {t["id"] for t in bob.get("/api/tv/states").json()["tvs"]} == {"shared1", "bobs"})

    # ---- the last stream on each TV is remembered while it plays
    last = db.one("SELECT * FROM tv_last WHERE tv_id='shared1'")
    check("the last stream is recorded while the TV plays", last is not None and last["media_type"] == "movie"
          and last["tmdb_id"] == 603 and last["item_id"] == "item-603" and last["position"] == 600, str(dict(last) if last else None))
    check("last is not shown while the TV is playing", st.get("last", "missing") is None, str(st.get("last", "missing")))
    tv_session = next(s for s in REMUX["sessions"] if s["Id"] == "dev-tv")
    db.run("UPDATE tv_last SET ts=1 WHERE tv_id='shared1'")
    tv_session["PlayState"] = {"PositionTicks": 610 * 10**7}
    bob.get("/api/tv/shared1/state")
    check("a small move is not written on every poll", db.one("SELECT ts FROM tv_last WHERE tv_id='shared1'")["ts"] == 1)
    tv_session["PlayState"] = {"PositionTicks": 700 * 10**7}
    bob.get("/api/nowplaying")
    check("a move of 15 seconds or more is written (from now playing too)", db.one("SELECT position FROM tv_last WHERE tv_id='shared1'")["position"] == 700)
    tv_session["PlayState"] = {"PositionTicks": 600 * 10**7}

    # ---- a new play carries on from where the person stopped
    REMUX["resume"] = 1200
    REMUX["starts"].clear()
    r, job = play_and_wait(bob, "shared1", {"type": "movie", "id": 603})
    check("a new play resumes from the saved position", job and job["ok"] and REMUX["starts"] and REMUX["starts"][-1][2] == 1195, str(REMUX["starts"]))
    REMUX["resume"] = 8100
    REMUX["starts"].clear()
    r, job = play_and_wait(bob, "shared1", {"type": "movie", "id": 603})
    check("a title that was as good as finished starts from the beginning", job and job["ok"] and REMUX["starts"][-1][2] is None, str(REMUX["starts"]))
    REMUX["resume"] = 1200
    REMUX["starts"].clear()
    r, job = play_and_wait(bob, "shared1", {"type": "movie", "id": 603, "from_start": True})
    check("play from beginning ignores the saved position", job and job["ok"] and REMUX["starts"] and not REMUX["starts"][-1][2], str(REMUX["starts"]))
    check("a bad from_start is refused", bob.post("/api/tv/shared1/play", json={"type": "movie", "id": 603, "from_start": "maybe"}).status_code == 400)
    REMUX["starts"].clear()
    r, job = play_and_wait(bob, "shared1", {"type": "movie", "id": 603, "from_start": False})
    check("from_start false still resumes", job and job["ok"] and REMUX["starts"] and REMUX["starts"][-1][2] == 1195, str(REMUX["starts"]))
    REMUX["resume"] = 0
    tv_session["PlayState"] = {"PositionTicks": 600 * 10**7}

    # ---- pause, play and stop press the TV's own key (the app may have stopped listening to Remux) and tell Remux too
    REMUX["calls"].clear()
    check("pause presses the TV's key and is also sent through Remux", bob.post("/api/tv/shared1/command", json={"command": "pause"}).json()["via"] == "tv"
          and REMUX["calls"][-1][0] == "/Sessions/dev-tv/Playing/Pause")
    REMUX["calls"].clear()
    check("play/pause is a toggle, so it goes to the TV only", bob.post("/api/tv/shared1/command", json={"command": "play_pause"}).json()["via"] == "tv"
          and not [c for c in REMUX["calls"] if "/Playing/" in c[0]])
    bob.post("/api/tv/shared1/command", json={"command": "forward"})
    check("forward seeks 30 seconds ahead", REMUX["calls"][-1][0].endswith("/Playing/Seek") and REMUX["calls"][-1][2] == {"seekPositionTicks": 630 * 10**7}, str(REMUX["calls"][-1]))
    n = len(REMUX["calls"])
    r = bob.post("/api/tv/shared1/command", json={"command": "seek", "value": 9000})
    check("seek is kept inside the title", r.status_code == 200 and len(REMUX["calls"]) == n + 1
          and REMUX["calls"][-1][2]["seekPositionTicks"] == 8158 * 10**7, str(REMUX["calls"][-1]))
    check("an absurd seek is refused", bob.post("/api/tv/shared1/command", json={"command": "seek", "value": 999999}).status_code == 400)
    check("a negative seek is refused", bob.post("/api/tv/shared1/command", json={"command": "seek", "value": -5}).status_code == 400)

    # ---- now playing: own devices and switched-on TVs only
    REMUX["sessions"].append({"Id": "dev-cy", "DeviceId": "dev-cy", "UserId": "u3", "DeviceName": "Cy phone", "Client": "Findroid",
                              "RemoteEndPoint": "192.168.250.9", "SupportsRemoteControl": True,
                              "NowPlayingItem": {"Id": "x", "Name": "Private film", "RunTimeTicks": 10**10}, "PlayState": {}})
    names = [p["title"] for p in bob.get("/api/nowplaying").json()["playing"]]
    check("Bob sees the shared TV but not Cy's phone", names == ["The Matrix"], str(names))
    check("Cy sees only his own phone", [p["title"] for p in cy.get("/api/nowplaying").json()["playing"]] == ["Private film"])
    check("Bob cannot control Cy's phone", bob.post("/api/nowplaying/command", json={"session": "dev-cy", "command": "pause"}).status_code == 403)
    check("Cy cannot control the shared TV", cy.post("/api/nowplaying/command", json={"session": "dev-tv", "command": "pause"}).status_code == 403)
    TV["sent"].clear()
    check("volume on a connected TV presses the TV's own key", bob.post("/api/nowplaying/command", json={"session": "dev-tv", "command": "volume_up"}).json()["via"] == "tv" and TV["sent"] == ["volume_up"])
    check("Cy can pause his own phone", cy.post("/api/nowplaying/command", json={"session": "dev-cy", "command": "pause"}).json()["via"] == "remux")
    bob.post("/api/tv/shared1/update", json={"enabled": False})
    check("switching the TV off hides it from now playing", bob.get("/api/nowplaying").json()["playing"] == [])
    check("and blocks its controls", bob.post("/api/nowplaying/command", json={"session": "dev-tv", "command": "pause"}).status_code == 403)
    bob.post("/api/tv/shared1/update", json={"enabled": True})

    # ---- nobody can aim a TV at someone else's device
    async def not_same(row, host):
        return False
    tv._same_device = not_same
    check("moving a TV to another device's address is refused", bob.post("/api/tv/bobs/update", json={"host": "192.168.250.9"}).status_code == 400
          and db.one("SELECT host FROM tvs WHERE id='bobs'")["host"] == "192.168.250.251")
    db.run("UPDATE tvs SET host='192.168.250.9' WHERE id='bobs'")      # even if the address did match Cy's phone...
    check("a TV at a phone's address does not expose the phone", bob.get("/api/tv/bobs/state").json()["title"] == ""
          and [p["title"] for p in bob.get("/api/nowplaying").json()["playing"]] == ["The Matrix"])
    check("and gives no control over it", bob.post("/api/nowplaying/command", json={"session": "dev-cy", "command": "stop"}).status_code == 403)
    row = db.one("SELECT * FROM tvs WHERE id='bobs'")
    live = [dict(s) for s in REMUX["sessions"]]
    check("a personal TV never learns a device signed in as someone else", tv._learn_session(row, live, set()) is None)
    db.run("UPDATE tvs SET host='192.168.250.251' WHERE id='bobs'")

    # ---- play failures are explained, not hung
    REMUX["sessions"].clear()
    REMUX["app_signed_in"] = False
    db.run("UPDATE tvs SET device_id='' WHERE id='shared1'")
    _, job = play_and_wait(bob, "shared1", {"type": "movie", "id": 603})
    check("an app that never signs in ends with an explanation", job and not job["ok"] and "did not show up" in job["message"], str(job))
    TV["fail"] = True
    _, job = play_and_wait(bob, "shared1", {"type": "movie", "id": 603})
    check("an unreachable TV ends the job with its error", job and not job["ok"] and "did not answer" in job["message"], str(job))
    TV["fail"], REMUX["app_signed_in"] = False, True
    check("play needs a title", bob.post("/api/tv/shared1/play", json={}).status_code == 400)

    # ---- reopen stream: puts the last title back on the TV, a little before where it stopped
    def reopen_and_wait(c, tv_id):
        r = c.post(f"/api/tv/{tv_id}/reopen")
        if r.status_code != 200:
            return r, None
        for _ in range(200):
            j = c.get("/api/tv/job/" + r.json()["job"]).json()
            if j["finished"]:
                return r, j
            time.sleep(0.02)
        return r, j

    db.run("UPDATE tv_last SET position=2472, duration=8160 WHERE tv_id='shared1'")
    st = bob.get("/api/tv/shared1/state").json()
    check("last is shown while nothing plays", st["state"] in ("idle", "off") and st["last"] and st["last"]["title"] == "The Matrix"
          and st["last"]["type"] == "movie" and st["last"]["id"] == 603 and st["last"]["position"] == 2472
          and "item_id" not in st["last"], str(st.get("last")))
    check("states carries last too", next(t for t in bob.get("/api/tv/states").json()["tvs"] if t["id"] == "shared1")["last"]["id"] == 603)
    REMUX["starts"].clear()
    TV["sent"].clear()
    db.run("UPDATE tvs SET device_id='' WHERE id='shared1'")
    r, job = reopen_and_wait(bob, "shared1")
    check("reopen starts a job that ends playing", job and job["ok"] and r.json()["title"] == "The Matrix", str(job))
    check("reopen resumes 10 seconds before where it stopped", REMUX["starts"] == [("dev-tv", "item-603", 2462)], str(REMUX["starts"]))
    check("a TV that is already on is not woken again: the app is just opened", TV["sent"] == ["open_app"], str(TV["sent"]))
    check("reopen does not overwrite the stored position as it starts", db.one("SELECT position FROM tv_last WHERE tv_id='shared1'")["position"] == 2472)

    # An episode: the exact Remux item is replayed, not whatever episode of the series comes next.
    db.run("INSERT OR REPLACE INTO idmap(ext, media_type, tmdb_id) VALUES('remux:series-sev','tv',95396)")
    tv_session = next(s for s in REMUX["sessions"] if s["Id"] == "dev-tv")
    tv_session["NowPlayingItem"] = {"Id": "ep-s2e4", "Name": "Woe's Hollow", "SeriesName": "Severance", "SeriesId": "series-sev",
                                    "ParentIndexNumber": 2, "IndexNumber": 4, "Type": "Episode", "RunTimeTicks": 3000 * 10**7}
    tv_session["PlayState"] = {"PositionTicks": 1200 * 10**7}
    bob.get("/api/tv/shared1/state")
    tv_session["NowPlayingItem"], tv_session["PlayState"] = None, {}
    st = bob.get("/api/tv/shared1/state").json()
    check("an episode is remembered with its series, season and episode", st["last"] and st["last"]["series"] == "Severance"
          and st["last"]["season"] == 2 and st["last"]["episode"] == 4 and st["last"]["type"] == "tv" and st["last"]["id"] == 95396, str(st.get("last")))
    REMUX["starts"].clear()
    resolved = REMUX["resolved"]
    _, job = reopen_and_wait(bob, "shared1")
    check("reopening an episode plays that same episode", job and job["ok"] and REMUX["starts"] == [("dev-tv", "ep-s2e4", 1190)]
          and REMUX["resolved"] == resolved, str(REMUX["starts"]))
    db.run("UPDATE tv_last SET position=2950 WHERE tv_id='shared1'")
    tv_session["NowPlayingItem"], tv_session["PlayState"] = None, {}
    REMUX["starts"].clear()
    reopen_and_wait(bob, "shared1")
    check("a title that had all but finished starts from the beginning", REMUX["starts"] and REMUX["starts"][0][2] is None, str(REMUX["starts"]))
    db.run("UPDATE tv_last SET position=10 WHERE tv_id='shared1'")
    tv_session["NowPlayingItem"], tv_session["PlayState"] = None, {}
    REMUX["starts"].clear()
    reopen_and_wait(bob, "shared1")
    check("a title barely begun starts from the beginning", REMUX["starts"] and REMUX["starts"][0][2] is None, str(REMUX["starts"]))
    tv_session["NowPlayingItem"], tv_session["PlayState"] = None, {}

    r = bob.post("/api/tv/bobs/reopen")
    check("reopen with nothing stored is 404", r.status_code == 404 and r.json()["detail"] == "Nothing has played on this TV yet", r.text)
    rp, ro = cy.post("/api/tv/shared1/play", json={"type": "movie", "id": 603}), cy.post("/api/tv/shared1/reopen")
    check("someone without access gets the same refusal as for play", ro.status_code == rp.status_code == 403
          and ro.json()["detail"] == rp.json()["detail"], ro.text)
    check("a signed-out caller cannot reopen", nobody.post("/api/tv/shared1/reopen").status_code == 401)

    # The real play_on sends a start position only when given one.
    REMUX["calls"].clear()
    asyncio.run(real_play_on("serverkey", "nobody-here", "item-603", start_seconds=690))
    asyncio.run(real_play_on("serverkey", "nobody-here", "item-603"))
    sent = [c[2] for c in REMUX["calls"] if c[0] == "/Sessions/nobody-here/Playing"]
    check("play_on sends StartPositionTicks only when asked", len(sent) == 2 and sent[0].get("StartPositionTicks") == 690 * 10**7
          and "StartPositionTicks" not in sent[1] and sent[1] == {"ItemIds": "item-603", "PlayCommand": "PlayNow"}, str(sent))
    REMUX["calls"].clear()
    asyncio.run(real_play_on("serverkey", "nobody-here", "item-603", start_seconds=0))
    sent = [c[2] for c in REMUX["calls"] if c[0] == "/Sessions/nobody-here/Playing"]
    check("play_on with start 0 (play from beginning) sends no start position", sent == [{"ItemIds": "item-603", "PlayCommand": "PlayNow"}], str(sent))

    # ---- /api/play on a plain device: resumes, unless from_start
    REMUX["resume"] = 1200
    REMUX["starts"].clear()
    r = ann.post("/api/play", json={"type": "movie", "id": 603, "session_id": "dev-tv"})
    check("/api/play resumes from the saved position", r.status_code == 200 and REMUX["starts"][-1][2] == 1195, r.text + str(REMUX["starts"]))
    r = ann.post("/api/play", json={"type": "movie", "id": 603, "session_id": "dev-tv", "from_start": True})
    check("/api/play with from_start starts at the beginning", r.status_code == 200 and not REMUX["starts"][-1][2], r.text + str(REMUX["starts"]))
    check("/api/play refuses a bad from_start", ann.post("/api/play", json={"type": "movie", "id": 603, "session_id": "dev-tv", "from_start": "x"}).status_code == 400)
    REMUX["resume"] = 0

    # ---- watch progress: one read of the resume list, mapped to TMDB ids
    REMUX["resume_list"] = [
        {"Id": "m-603", "Type": "Movie", "RunTimeTicks": 8700 * 10**7, "ProviderIds": {"Tmdb": "603"},
         "UserData": {"PlaybackPositionTicks": 1729 * 10**7, "PlayedPercentage": 19.87}},
        {"Id": "ep-1", "Type": "Episode", "SeriesId": "ser-bb", "ParentIndexNumber": 2, "IndexNumber": 4,
         "RunTimeTicks": 2820 * 10**7, "UserData": {"PlaybackPositionTicks": 730 * 10**7}},
        {"Id": "ep-0", "Type": "Episode", "SeriesId": "ser-bb", "ParentIndexNumber": 2, "IndexNumber": 3,
         "RunTimeTicks": 2820 * 10**7, "UserData": {"PlaybackPositionTicks": 100 * 10**7}}]
    extras._progress_cache.clear()
    r = cy.get("/api/progress")
    items = r.json().get("items") if r.status_code == 200 else None
    check("progress maps films and series to TMDB ids", items == {
        "movie:603": {"percent": 19.9, "position": 1729, "duration": 8700},
        "tv:1396": {"percent": 25.9, "position": 730, "duration": 2820, "season": 2, "episode": 4}}, r.text)
    n = len(REMUX["calls"])
    check("progress is kept for a minute", cy.get("/api/progress").json()["items"] == items and len(REMUX["calls"]) == n)
    REMUX["resume_list"] = "down"
    extras._progress_cache.clear()
    r = cy.get("/api/progress")
    check("progress with Remux down is an empty map, not an error", r.status_code == 200 and r.json() == {"items": {}}, r.text)
    REMUX["resume_list"] = None
    check("progress needs a signed-in person", nobody.get("/api/progress").status_code == 401)

    # ---- learning never picks up a phone, or someone the TV is not switched on for
    saved_sessions = [dict(s) for s in REMUX["sessions"]]
    db.run("INSERT INTO tv_access VALUES('shared1','u3',0)")       # Cy was given the TV but has not switched it on
    row = dict(db.one("SELECT * FROM tvs WHERE id='shared1'"))
    row["device_id"] = ""

    def sess(sid, uid, name, client, user=""):
        return {"Id": sid, "DeviceId": sid, "UserId": uid, "UserName": user, "DeviceName": name, "Client": client,
                "RemoteEndPoint": None, "SupportsRemoteControl": True, "NowPlayingItem": None, "PlayState": {}}
    check("a shared TV does not learn a device of someone who has not switched it on",
          tv._learn_session(row, [sess("d-cy", "u3", "SHIELD", "Jellyfin Android TV")], set()) is None)
    check("but does learn one of someone who has", (tv._learn_session(row, [sess("d-bob", "u2", "SHIELD", "Jellyfin Android TV")], set())
                                                    or {}).get("Id") == "d-bob")
    check("a phone running the TV's app is not learned as the TV",
          tv._learn_session(row, [sess("d-phone", "u2", "Pixel 8", "Jellyfin Android TV")], set()) is None)
    check("an app without a hint keeps learning the one new device",
          (tv._learn_session({**row, "app": "com.example.player"}, [sess("d-phone", "u2", "Pixel 8", "Example")], set()) or {}).get("Id") == "d-phone")
    two = [sess("d-ann", "u1", "SHIELD", "Jellyfin Android TV"), sess("d-bob", "u2", "SHIELD", "Jellyfin Android TV")]
    check("of two new TV apps, the one signed in as the person pressing play is learned",
          (tv._learn_session(row, two, set(), me_id="u2") or {}).get("Id") == "d-bob" and tv._learn_session(row, two, set()) is None)

    # ---- the play says whose account it plays under, and prefers the caller's own app
    REMUX["sessions"] = [sess("dev-tv", "u1", "Shield", "Jellyfin Android TV", "Ann")]
    db.run("UPDATE tvs SET device_id='dev-tv' WHERE id='shared1'")
    TV["on"] = True
    _, job = play_and_wait(bob, "shared1", {"type": "movie", "id": 603})
    check("playing in an app signed in as someone else says so", job and job["ok"] and job["message"] == "Playing on Living room as Ann", str(job))
    REMUX["sessions"][0]["NowPlayingItem"] = None
    _, job = play_and_wait(ann, "shared1", {"type": "movie", "id": 603})
    check("playing in one's own app says nothing more", job and job["ok"] and job["message"] == "Playing on Living room", str(job))
    REMUX["sessions"], REMUX["starts"], TV["sent"] = [], [], []
    REMUX["open_adds"] = [sess("d-ann", "u1", "SHIELD", "Jellyfin Android TV", "Ann"), sess("d-bob", "u2", "SHIELD", "Jellyfin Android TV", "Bob")]
    db.run("UPDATE tvs SET device_id='' WHERE id='shared1'")
    _, job = play_and_wait(bob, "shared1", {"type": "movie", "id": 603})
    check("with two apps signed in, the caller's own is used and learned", job and job["ok"] and REMUX["starts"] == [("d-bob", "item-603", None)]
          and db.one("SELECT device_id FROM tvs WHERE id='shared1'")["device_id"] == "d-bob" and job["message"] == "Playing on Living room",
          str((job, REMUX["starts"])))
    REMUX["open_adds"] = None

    # ---- other apps already open on the same TV
    db.run("UPDATE tvs SET device_id='dev-tv' WHERE id='shared1'")
    db.run("UPDATE tvs SET device_id='moon-taken' WHERE id='bobs'")
    REMUX["sessions"] = [sess("dev-tv", "u1", "SHIELD", "Jellyfin Android TV", "Ann"),
                         sess("moon-a", "u1", "Living Room TV", "Moonfin", "Ann"),
                         sess("moon-b", "u2", "SHIELD", "Moonfin", "Bob"),
                         sess("moon-c", "u3", "SHIELD", "Moonfin", "Cy"),              # Cy has not switched the TV on
                         sess("moon-taken", "u2", "SHIELD", "Moonfin", "Bob"),         # already Bob's other TV
                         sess("jf-other", "u2", "SHIELD 2", "Jellyfin Android TV", "Bob"),  # the chosen app itself
                         sess("moon-phone", "u2", "Pixel 8", "Moonfin", "Bob")]        # not a TV
    tvs_seen = {t["id"]: t for t in bob.get("/api/tv").json()["tvs"]}
    others = tvs_seen["shared1"]["others"]
    check("other open apps are listed, the caller's own first", [o["session"] for o in others] == ["moon-b", "moon-a"]
          and others[0] == {"session": "moon-b", "client": "Moonfin", "user": "Bob", "mine": True}
          and others[1]["mine"] is False and others[1]["user"] == "Ann", str(others))
    check("a TV of another kind lists none of them", tvs_seen["bobs"]["others"] == [], str(tvs_seen["bobs"]["others"]))
    db.run("INSERT INTO tvs(id,owner,name,kind,host,app,created) VALUES('shared2','','Den','androidtv','192.168.250.252','org.jellyfin.androidtv',1)")
    db.run("INSERT INTO tv_access VALUES('shared2','u2',1)")
    check("with two TVs of one kind, none are listed", next(t for t in bob.get("/api/tv").json()["tvs"] if t["id"] == "shared1")["others"] == [])
    r = bob.post("/api/tv/shared1/play", json={"type": "movie", "id": 603, "session": "moon-b"})
    check("and none can be played on", r.status_code == 409, r.text)
    db.run("DELETE FROM tv_access WHERE tv_id='shared2'")
    db.run("DELETE FROM tvs WHERE id='shared2'")
    REMUX["starts"], TV["sent"] = [], []
    _, job = play_and_wait(bob, "shared1", {"type": "movie", "id": 603, "session": "moon-b"})
    check("playing in another open app goes straight to it", job and job["ok"] and REMUX["starts"] == [("moon-b", "item-603", None)]
          and TV["sent"] == [] and job["message"] == "Playing on Living room", str((job, REMUX["starts"], TV["sent"])))
    row = db.one("SELECT device_id, app FROM tvs WHERE id='shared1'")
    check("and does not change which app the TV is", row["device_id"] == "dev-tv" and row["app"] == "org.jellyfin.androidtv", str(dict(row)))
    _, job = play_and_wait(bob, "shared1", {"type": "movie", "id": 603, "session": "moon-a"})
    check("another open app signed in as someone else says so", job and job["ok"] and job["message"] == "Playing on Living room as Ann", str(job))
    for bad in ("moon-c", "moon-taken", "jf-other", "moon-phone", "nope"):
        r = bob.post("/api/tv/shared1/play", json={"type": "movie", "id": 603, "session": bad})
        check(f"an app that is not an option is refused ({bad})", r.status_code == 409 and r.json()["detail"] == "That app is no longer open on this TV", r.text)
    db.run("UPDATE tvs SET device_id='' WHERE id='bobs'")

    # ---- a resume that briefly reports 0:00 does not lose the stored position
    db.run("UPDATE tv_last SET item_id='item-603', media_type='movie', tmdb_id=603, position=2472 WHERE tv_id='shared1'")
    tv._last_written.pop("shared1", None)
    shared_row = db.one("SELECT * FROM tvs WHERE id='shared1'")

    def at(item, seconds):
        return {"Id": "dev-tv", "NowPlayingItem": {"Id": item, "Name": "The Matrix", "Type": "Movie", "RunTimeTicks": 8160 * 10**7,
                                                   "ProviderIds": {"Tmdb": "603"}}, "PlayState": {"PositionTicks": seconds * 10**7}}
    tv._remember(shared_row, at("item-603", 0))
    check("0:00 right after a resume keeps the stored position", db.one("SELECT position FROM tv_last WHERE tv_id='shared1'")["position"] == 2472)
    tv._remember(shared_row, at("item-603", 20))
    check("a restart past 15 seconds is recorded", db.one("SELECT position FROM tv_last WHERE tv_id='shared1'")["position"] == 20)
    tv._remember(shared_row, at("item-other", 3))
    check("a different title at 0:03 is recorded", db.one("SELECT item_id, position FROM tv_last WHERE tv_id='shared1'")["item_id"] == "item-other")
    db.run("DELETE FROM tv_access WHERE tv_id='shared1' AND user_id='u3'")
    REMUX["sessions"] = saved_sessions

    # ---- Apple TV profiles: each person picks theirs, chosen when the TV wakes
    class Account:
        def __init__(self, identifier, name):
            self.identifier, self.name = identifier, name

    class FakeAccounts:
        def __init__(self):
            self.list = [Account("acc-bob", "Bob"), Account("acc-kid", "Kid")]
            self.switched = []

        async def account_list(self):
            return list(self.list)

        async def switch_account(self, identifier):
            self.switched.append(identifier)

    class FakeAppleTV:
        def __init__(self):
            self.user_accounts = FakeAccounts()

    fake_atv = FakeAppleTV()

    async def fake_apple(row):
        return fake_atv
    tv._apple = fake_apple
    db.run("UPDATE tvs SET creds=? WHERE id='bobs'", ('{"companion": "comp-secret", "airplay": "air-secret"}',))
    check("an Apple TV row offers the profile choice", next(t for t in bob.get("/api/tv").json()["tvs"] if t["id"] == "bobs")["profile_choice"] is True)
    r = bob.get("/api/tv/bobs/profiles")
    check("profiles are listed, none chosen yet", r.status_code == 200 and r.json() == {"profiles": [{"id": "acc-bob", "name": "Bob"},
                                                                                                      {"id": "acc-kid", "name": "Kid"}], "mine": None}, r.text)
    r = bob.post("/api/tv/bobs/profile", json={"id": "acc-bob"})
    check("a profile on the TV is saved", r.status_code == 200 and bob.get("/api/tv/bobs/profiles").json()["mine"] == "acc-bob", r.text)
    check("saving never returns the credentials", "secret" not in r.text)
    creds = json.loads(db.one("SELECT creds FROM tvs WHERE id='bobs'")["creds"])
    check("pairing credentials are intact after saving", creds.get("companion") == "comp-secret" and creds.get("airplay") == "air-secret"
          and creds.get("users") == {"u2": "acc-bob"}, str(creds.keys()))
    fake_atv.user_accounts.switched.clear()
    play_and_wait(bob, "bobs", {"type": "movie", "id": 603})
    check("a later play switches to the chosen profile", fake_atv.user_accounts.switched == ["acc-bob"], str(fake_atv.user_accounts.switched))
    r = bob.post("/api/tv/bobs/profile", json={"id": "acc-stranger"})
    check("a profile not on the TV is refused", r.status_code == 400 and r.json()["detail"] == "That profile is not on this Apple TV", r.text)
    check("and the old choice is kept", bob.get("/api/tv/bobs/profiles").json()["mine"] == "acc-bob")
    check("a profile id that is not text is refused", bob.post("/api/tv/bobs/profile", json={"id": 5}).status_code == 400)
    r = bob.post("/api/tv/bobs/profile", json={"id": None})
    check("clearing the choice works", r.status_code == 200 and bob.get("/api/tv/bobs/profiles").json()["mine"] is None
          and json.loads(db.one("SELECT creds FROM tvs WHERE id='bobs'")["creds"]).get("companion") == "comp-secret", r.text)
    check("clearing with an empty id works too", bob.post("/api/tv/bobs/profile", json={"id": ""}).status_code == 200)
    fake_atv.user_accounts.switched.clear()
    play_and_wait(bob, "bobs", {"type": "movie", "id": 603})
    check("with two profiles and no choice no profile is switched", fake_atv.user_accounts.switched == [], str(fake_atv.user_accounts.switched))
    r = bob.get("/api/tv/shared1/profiles")
    check("a TV that is not an Apple TV has no profiles", r.status_code == 400 and r.json()["detail"] == "Only an Apple TV has profiles", r.text)
    check("nor can one be saved on it", bob.post("/api/tv/shared1/profile", json={"id": "acc-bob"}).status_code == 400)
    check("an Android TV row does not offer the choice", next(t for t in bob.get("/api/tv").json()["tvs"] if t["id"] == "shared1")["profile_choice"] is False)
    rp, rl, rs = (cy.post("/api/tv/bobs/play", json={"type": "movie", "id": 603}), cy.get("/api/tv/bobs/profiles"),
                  cy.post("/api/tv/bobs/profile", json={"id": "acc-bob"}))
    check("someone without access gets the same refusal as for play", rl.status_code == rs.status_code == rp.status_code == 403
          and rl.json()["detail"] == rs.json()["detail"] == rp.json()["detail"], rl.text + rs.text)
    check("a signed-out caller cannot list profiles", nobody.get("/api/tv/bobs/profiles").status_code == 401)

    async def apple_down(row):
        raise tv.TVError("Could not connect to the Apple TV (OSError).")
    tv._apple = apple_down
    r = bob.get("/api/tv/bobs/profiles")
    check("an unreachable Apple TV gives its error", r.status_code == 502 and "Could not connect" in r.json()["detail"], r.text)

    async def apple_odd(row):
        raise RuntimeError("boom")
    tv._apple = apple_odd
    r = bob.get("/api/tv/bobs/profiles")
    check("any other failure says the Apple TV did not answer", r.status_code == 502 and r.json()["detail"] == "The Apple TV did not answer", r.text)
    tv._apple = fake_apple

    # A shared Apple TV: removing someone's access drops their choice, and only theirs.
    db.run("INSERT INTO tvs(id,owner,name,kind,host,app,created,creds) VALUES('shared3','','Lounge','appletv','192.168.250.253','org.moonfin.app',1,?)",
           ('{"companion": "comp-secret"}',))
    db.run("INSERT INTO tv_access VALUES('shared3','u1',1)")
    db.run("INSERT INTO tv_access VALUES('shared3','u2',1)")
    check("on a shared TV a person who cannot edit still picks their profile",
          bob.post("/api/tv/shared3/profile", json={"id": "acc-bob"}).status_code == 200
          and ann.post("/api/tv/shared3/profile", json={"id": "acc-kid"}).status_code == 200)
    check("each person sees only their own choice", bob.get("/api/tv/shared3/profiles").json()["mine"] == "acc-bob"
          and ann.get("/api/tv/shared3/profiles").json()["mine"] == "acc-kid")
    ann.post("/api/admin/tv/shared3/access", json={"users": ["u1"]})
    creds = json.loads(db.one("SELECT creds FROM tvs WHERE id='shared3'")["creds"])
    check("removing a person's access drops their choice", creds.get("users") == {"u1": "acc-kid"} and creds.get("companion") == "comp-secret",
          str(creds.get("users")))
    db.run("DELETE FROM tv_access WHERE tv_id='shared3'")
    db.run("DELETE FROM tvs WHERE id='shared3'")

    # ---- access tokens
    r = bob.post("/api/tokens", json={"name": "Home Assistant"})
    token = r.json()["token"]
    check("a token is created and starts with swr_", r.status_code == 200 and token.startswith("swr_"))
    check("the token text is not stored", db.one("SELECT COUNT(*) AS n FROM api_tokens WHERE hash=?", (token,))["n"] == 0)
    check("the token list never includes the token text", token not in bob.get("/api/tokens").text)
    ha = client(bearer=token)
    check("a token can list TVs", {t["id"] for t in ha.get("/api/tv").json()["tvs"]} == {"shared1", "bobs"})
    check("a token can send a command", ha.post("/api/tv/shared1/command", json={"command": "home"}).status_code == 200)
    check("a token can read now playing", ha.get("/api/nowplaying").status_code == 200)
    check("a token cannot use the rest of the app", ha.get("/api/me").status_code == 401 and ha.get("/api/history").status_code in (401, 404))
    check("a token cannot list or create tokens", ha.get("/api/tokens").status_code == 401 and ha.post("/api/tokens", json={}).status_code == 401)
    check("a token cannot pair, edit or delete TVs", ha.post("/api/tv/pair/start", json={"kind": "androidtv", "host": "192.168.1.9"}).status_code == 401
          and ha.post("/api/tv/bobs/update", json={"name": "x"}).status_code == 401 and ha.post("/api/tv/bobs/delete").status_code == 401)
    check("a wrong token is refused", client(bearer="swr_wrong").get("/api/tv").status_code == 401)
    db.run("UPDATE sessions SET user_id='gone' WHERE user_id='u2'")
    check("a token stops working when its owner is signed out everywhere", ha.get("/api/tv").status_code == 401)
    db.run("UPDATE sessions SET user_id='u2' WHERE user_id='gone'")
    check("Ann cannot delete Bob's token", ann.post("/api/tokens/delete", json={"id": r.json()["id"]}).status_code == 200 and ha.get("/api/tv").status_code == 200)
    bob.post("/api/tokens/delete", json={"id": r.json()["id"]})
    check("a deleted token stops working at once", ha.get("/api/tv").status_code == 401)

    # ---- removing
    check("admin removes access; Bob loses the TV", ann.post("/api/admin/tv/shared1/access", json={"users": ["u1"]}).status_code == 200
          and [t["id"] for t in bob.get("/api/tv").json()["tvs"]] == ["bobs"])
    check("Bob cannot delete the shared TV", bob.post("/api/tv/shared1/delete").status_code == 403)
    check("Bob deletes his own TV", bob.post("/api/tv/bobs/delete").status_code == 200 and bob.get("/api/tv").json()["tvs"] == [])
    check("the shared TV still has its last stream before it is deleted", db.one("SELECT 1 FROM tv_last WHERE tv_id='shared1'") is not None)
    check("admin deletes the shared TV and its access rows", ann.post("/api/tv/shared1/delete").status_code == 200
          and db.one("SELECT COUNT(*) AS n FROM tv_access")["n"] == 0)
    check("deleting a TV removes its last stream", db.one("SELECT COUNT(*) AS n FROM tv_last")["n"] == 0)
finally:
    tv.asyncio.sleep = real_sleep
    db._conn.close()
    shutil.rmtree(TMP, ignore_errors=True)

print(f"\n{'FAILED: ' + ', '.join(failed) if failed else 'all passed'}")
sys.exit(1 if failed else 0)
