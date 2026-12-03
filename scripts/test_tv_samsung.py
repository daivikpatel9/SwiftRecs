"""Samsung TV driver (app/tv_samsung.py) against a stand-in Samsung TV running in this process.

Run: python scripts/test_tv_samsung.py
No real TV or network is touched: the stand-in answers on 127.0.0.1 (info page and remote connection, the "secure"
port as plain ws so no certificate is needed), and wake-up packets are captured instead of sent.
"""
import asyncio
import base64
import json
import os
import socket
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from aiohttp import web  # noqa: E402

from app import tv_samsung as ts  # noqa: E402

failed = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        failed.append(name)


# ---- the stand-in TV -------------------------------------------------------------------------------------------
HOST = "127.0.0.1"
TV = {}


def reset(**kw):
    TV.clear()
    TV.update(device_id="uuid:tv-1", power="on", report_power=True, frame=False, token_auth=True, model="QE55Q80TAT",
              popup="allow", token="tok-secret-123", popups=0, sent=[], queries=[], sockets=[], rest_launches=[],
              launch_error=False, list_apps=True, not_samsung=False,
              apps=[{"appId": "3201907018807", "name": "Netflix", "app_type": 2},
                    {"appId": "AprZAARz4r.Jellyfin", "name": "Jellyfin", "app_type": 4},
                    {"appId": "111299001912", "name": "YouTube", "app_type": 2},
                    {"appId": "bad id!", "name": "Broken", "app_type": 2}])
    TV.update(kw)


async def info(request):
    if TV["not_samsung"]:
        return web.json_response({"hello": "router"})
    device = {"type": "Samsung SmartTV", "OS": "Tizen", "name": "[TV] Living Room &quot;55&quot;", "id": TV["device_id"],
              "duid": TV["device_id"], "modelName": TV["model"], "wifiMac": "A0-B1-C2-D3-E4-F5",
              "TokenAuthSupport": "true" if TV["token_auth"] else "false",
              "FrameTVSupport": "true" if TV["frame"] else "false"}
    if TV["report_power"]:
        device["PowerState"] = TV["power"]
    return web.json_response({"device": device, "id": TV["device_id"], "name": "[TV] Living Room", "type": "Samsung SmartTV"})


async def rest_launch(request):
    TV["rest_launches"].append(request.match_info["app"])
    return web.json_response({"ok": True})


def remote(secure):
    async def handler(request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        TV["sockets"].append(ws)
        q = dict(request.query)
        q["secure"] = secure
        TV["queries"].append(q)
        await ws.send_json({"event": "ed.edenTV.update", "data": {}})       # start-up chatter, to be ignored
        if secure and q.get("token") == TV["token"]:
            await ws.send_json({"event": "ms.channel.connect", "data": {"token": TV["token"]}})
        elif not secure and not TV["token_auth"]:
            await ws.send_json({"event": "ms.channel.connect", "data": {}})
        else:
            TV["popups"] += 1
            if TV["popup"] == "allow":
                await asyncio.sleep(0.1)
                await ws.send_json({"event": "ms.channel.connect", "data": {"token": TV["token"]}})
            elif TV["popup"] == "deny":
                await ws.send_json({"event": "ms.channel.unauthorized"})
            elif TV["popup"] == "timeout":
                await ws.send_json({"event": "ms.channel.timeOut"})
            # "silent": nobody answers the popup
        async for msg in ws:
            data = json.loads(msg.data)
            TV["sent"].append(data)
            params = data.get("params", {})
            if params.get("event") == "ed.installedApp.get":
                if TV["list_apps"]:
                    await ws.send_json({"event": "ed.installedApp.get", "from": "host", "data": {"data": TV["apps"]}})
                else:
                    await ws.send_json({"event": "ms.error", "data": {"message": "unrecognized method value"}})
            elif params.get("event") == "ed.apps.launch":
                if TV["launch_error"]:
                    await ws.send_json({"event": "ms.error", "data": {"message": "fail to launch"}})
                else:
                    await ws.send_json({"event": "ed.apps.launch", "from": "host", "data": 200})
            elif params.get("DataOfCmd") == "KEY_POWER" and params.get("Cmd") in ("Click", "Release"):
                TV["power"] = "standby"
        return ws
    return handler


async def do(*args):
    """ts.do, then a moment for the stand-in TV to read what was sent."""
    result = await ts.do(*args)
    await asyncio.sleep(0.05)
    return result


def free_socket():
    s = socket.socket()
    s.bind((HOST, 0))
    return s


def dead_port():
    s = free_socket()
    port = s.getsockname()[1]
    s.close()
    return port


async def run():
    plain_sock, secure_sock = free_socket(), free_socket()
    plain = web.Application()
    plain.router.add_get("/api/v2/", info)
    plain.router.add_post("/api/v2/applications/{app}", rest_launch)
    plain.router.add_get(ts.REMOTE_PATH, remote(False))
    secure = web.Application()
    secure.router.add_get(ts.REMOTE_PATH, remote(True))
    runners = []
    for app, sock in ((plain, plain_sock), (secure, secure_sock)):
        runner = web.AppRunner(app)
        await runner.setup()
        await web.SockSite(runner, sock).start()
        runners.append(runner)
    p_plain, p_secure = plain_sock.getsockname()[1], secure_sock.getsockname()[1]

    # Point the driver at the stand-in. The real defaults are checked first.
    check("real defaults: info page on http 8001, remote on wss 8002 / ws 8001",
          (ts.REST_SCHEME, ts.REST_PORT) == ("http", 8001) and ts.PORTS == {8002: ("wss", 8002), 8001: ("ws", 8001)})
    ts.REST_PORT = p_plain
    ts.PORTS = {8002: ("ws", p_secure), 8001: ("ws", p_plain)}
    ts.WAKE_SECONDS, ts.OFF_SECONDS, ts.CONNECT_SECONDS = 2, 0.5, 2
    packets = []
    ts._send_udp = lambda data, address: packets.append((data, address))

    try:
        # ---- discovery
        reset()
        found = await ts.probe(HOST)
        check("probe finds the TV", found is not None and found["kind"] == "samsungtv", str(found))
        check("probe gives name, mac, id and model", found and found["name"] == 'Living Room "55"' and found["mac"] == "a0:b1:c2:d3:e4:f5"
              and found["device_id"] == "uuid:tv-1" and found["model"] == "QE55Q80TAT", str(found))
        reset(not_samsung=True)
        check("probe ignores a web server that is not a Samsung TV", await ts.probe(HOST) is None)
        ts.REST_PORT = dead_port()
        check("probe misses an address with nothing on it, without raising", await ts.probe(HOST) is None)
        ts.REST_PORT = p_plain

        # ---- pairing
        reset()
        creds = await ts.pair(HOST, wait=3)
        check("pairing (Allow) returns token, mac, id and port 8002",
              creds == {"token": "tok-secret-123", "mac": "a0:b1:c2:d3:e4:f5", "device_id": "uuid:tv-1", "port": 8002}, str(creds))
        check("pairing showed the popup once", TV["popups"] == 1)
        check("pairing sends the name base64-encoded", base64.b64decode(TV["queries"][0]["name"]) == b"SwiftRecs")
        reset(popup="deny")
        try:
            await ts.pair(HOST, wait=3)
            check("pairing (Deny) is refused", False)
        except ts.SamsungError as e:
            check("pairing (Deny) is refused with a way out", "refused" in str(e) and "Device List" in str(e), str(e))
        reset(popup="silent")
        try:
            await ts.pair(HOST, wait=0.8)
            check("pairing that nobody answers times out", False)
        except ts.SamsungError as e:
            check("pairing that nobody answers times out", "in time" in str(e), str(e))
        reset(popup="timeout")
        try:
            await ts.pair(HOST, wait=3)
            check("pairing ended by the TV's own popup timeout", False)
        except ts.SamsungError as e:
            check("pairing ended by the TV's own popup timeout", "in time" in str(e), str(e))
        reset(token_auth=False)
        old = await ts.pair(HOST, wait=3)
        check("a model without tokens pairs on port 8001 with no token", old["port"] == 8001 and old["token"] == "", str(old))
        reset(model="UE40J6200")
        try:
            await ts.pair(HOST, wait=3)
            check("a 2015 (J) model is called too old", False)
        except ts.SamsungError as e:
            check("a 2015 (J) model is called too old", "too old" in str(e), str(e))
        legacy = free_socket()
        legacy.listen()
        ts.REST_PORT, ts.LEGACY_PORTS = dead_port(), (legacy.getsockname()[1],)
        try:
            await ts.pair(HOST, wait=3)
            check("a pre-2016 TV (old ports only) is called too old", False)
        except ts.SamsungError as e:
            check("a pre-2016 TV (old ports only) is called too old", "too old" in str(e), str(e))
        legacy.close()
        try:
            await ts.pair(HOST, wait=3)
            check("pairing with nothing at the address says so", False)
        except ts.SamsungError as e:
            check("pairing with nothing at the address says so", "No Samsung TV answered" in str(e), str(e))
        ts.REST_PORT = p_plain
        reset(power="standby")
        try:
            await ts.pair(HOST, wait=3)
            check("pairing a TV in standby asks to switch it on", False)
        except ts.SamsungError as e:
            check("pairing a TV in standby asks to switch it on", "standby" in str(e), str(e))

        # ---- commands, with the stored token
        reset()
        creds = {"token": "tok-secret-123", "mac": "a0:b1:c2:d3:e4:f5", "device_id": "uuid:tv-1", "port": 8002}
        r = await do(HOST, creds, "", "up")
        check("a key press returns {}", r == {})
        check("the token is reused: no popup on the next connection", TV["popups"] == 0 and TV["queries"][-1].get("token") == "tok-secret-123")
        check("the key press reaches the TV as KEY_UP", TV["sent"][-1] == {"method": "ms.remote.control", "params": {
            "Cmd": "Click", "DataOfCmd": "KEY_UP", "Option": "false", "TypeOfRemote": "SendRemoteKey"}}, str(TV["sent"][-1:]))
        for command, key in (("select", "KEY_ENTER"), ("back", "KEY_RETURN"), ("volume_down", "KEY_VOLDOWN"), ("mute", "KEY_MUTE")):
            await do(HOST, creds, "", command)
            check(f"{command} sends {key}", TV["sent"][-1]["params"]["DataOfCmd"] == key)
        check("the connection is kept between key presses", len(TV["queries"]) == 1, str(len(TV["queries"])))
        check("every command in KEYS is a KEY_ name", all(k in ts.KEYS for k in ("up", "down", "left", "right", "select", "back", "home",
              "play_pause", "play", "pause", "stop", "next", "previous", "forward", "rewind", "volume_up", "volume_down", "mute"))
              and all(v.startswith("KEY_") for v in ts.KEYS.values()))

        await TV["sockets"][-1].close()          # the TV drops the connection
        await asyncio.sleep(0.1)
        n = len(TV["sent"])
        await do(HOST, creds, "", "down")
        check("after a dropped connection the command still arrives", len(TV["sent"]) == n + 1 and TV["sent"][-1]["params"]["DataOfCmd"] == "KEY_DOWN")
        check("and a fresh connection was opened", len(TV["queries"]) == 2)

        # A connection the driver still thinks is fine but the TV has silently closed: the send fails, one retry.
        async def reset_by_peer(payload):
            raise ConnectionResetError("reset")
        ts._remotes[HOST].send = reset_by_peer
        n = len(TV["sent"])
        await do(HOST, creds, "", "left")
        check("a send on a dead connection is retried once on a new one", len(TV["sent"]) == n + 1 and TV["sent"][-1]["params"]["DataOfCmd"] == "KEY_LEFT")

        # ---- apps
        listed = await ts.apps(HOST, creds)
        check("installed apps are listed by name, unusable ids left out",
              listed == [{"id": "AprZAARz4r.Jellyfin", "name": "Jellyfin"}, {"id": "3201907018807", "name": "Netflix"},
                         {"id": "111299001912", "name": "YouTube"}], str(listed))
        reset(list_apps=False)
        check("a TV that cannot list apps gives []", await ts.apps(HOST, creds) == [])
        await ts.close_all()

        reset()
        await do(HOST, creds, "AprZAARz4r.Jellyfin", "open_app")
        launch = TV["sent"][-1]
        check("app launch message has the right shape", launch == {"method": "ms.channel.emit", "params": {
            "event": "ed.apps.launch", "to": "host", "data": {"appId": "AprZAARz4r.Jellyfin", "action_type": "NATIVE_LAUNCH", "metaTag": ""}}}, str(launch))
        await do(HOST, creds, "3201907018807", "open_app")
        check("a type-2 app opens as DEEP_LINK", TV["sent"][-1]["params"]["data"]["action_type"] == "DEEP_LINK")
        TV["apps"] = [{"appId": "3202602000000", "name": "Jellyfin", "app_type": 2}]          # the store build
        await do(HOST, creds, "AprZAARz4r.Jellyfin", "open_app")
        check("a saved Jellyfin id finds the store build by name", TV["sent"][-1]["params"]["data"]["appId"] == "3202602000000")
        try:
            await do(HOST, creds, "MoonfinApp.moonfin", "open_app")
            check("an app that is not installed is refused", False)
        except ts.SamsungError as e:
            check("an app that is not installed is refused", "not installed" in str(e), str(e))
        TV["launch_error"] = True
        TV["apps"] = [{"appId": "AprZAARz4r.Jellyfin", "name": "Jellyfin", "app_type": 2}]
        await do(HOST, creds, "AprZAARz4r.Jellyfin", "open_app")
        check("when the remote cannot open an app, the info page's app address is used", TV["rest_launches"] == ["AprZAARz4r.Jellyfin"])
        try:
            await do(HOST, creds, "", "open_app")
            check("open_app with no app chosen is refused", False)
        except ts.SamsungError:
            check("open_app with no app chosen is refused", True)
        try:
            await do(HOST, creds, "", "explode")
            check("an unknown command is refused", False)
        except ts.SamsungError:
            check("an unknown command is refused", True)

        # ---- power
        reset(power="standby")
        n = len(TV["sent"])
        r = await do(HOST, creds, "", "power_off")
        check("power_off on a TV in standby sends nothing", r == {"was_on": False} and len(TV["sent"]) == n)
        reset()
        r = await do(HOST, creds, "", "power_off")
        check("power_off on a TV that is on sends KEY_POWER", r == {"was_on": True} and TV["sent"][-1]["params"]["DataOfCmd"] == "KEY_POWER"
              and TV["power"] == "standby")
        TV["power"] = "on"                       # an older TV still answering as on while it shuts down
        check("right after switching off, state says off", (await ts.state(HOST, creds))["on"] is False)
        await asyncio.sleep(ts.OFF_SECONDS)
        reset(frame=True)
        await do(HOST, creds, "", "power_off")
        holds = [m["params"]["Cmd"] for m in TV["sent"] if m["params"].get("DataOfCmd") == "KEY_POWER"]
        check("a Frame TV gets the power button held, then released", holds.count("Press") >= 10 and holds[-1] == "Release")
        await asyncio.sleep(ts.OFF_SECONDS)

        reset(power="standby")
        packets.clear()

        def wake_on(data, address):
            packets.append((data, address))
            TV["power"] = "on"
        ts._send_udp = wake_on
        r = await do(HOST, creds, "", "power_on")
        check("power_on wakes a TV in standby", r == {"was_on": False} and TV["power"] == "on")
        data = packets[0][0] if packets else b""
        check("the magic packet is 6 x FF then the MAC 16 times", len(data) == 102 and data[:6] == b"\xff" * 6
              and data[6:] == bytes.fromhex("a0b1c2d3e4f5") * 16)
        check("it goes to 255.255.255.255 and the /24 broadcast on port 9, several times",
              {a for _, a in packets} == {("255.255.255.255", 9), ("127.0.0.255", 9)} and len(packets) >= 6, str({a for _, a in packets}))
        packets.clear()
        r = await do(HOST, creds, "", "power_on")
        check("power_on on a TV that is on does nothing", r == {"was_on": True} and packets == [])

        ts._send_udp = lambda data, address: packets.append((data, address))
        reset(power="standby")
        try:
            await do(HOST, creds, "", "power_on")
            check("a TV that never wakes gives the explanation", False)
        except ts.SamsungError as e:
            check("a TV that never wakes gives the explanation", "Power On with Mobile" in str(e) and "host networking" in str(e), str(e))
        ts.REST_PORT = dead_port()
        packets.clear()
        try:
            await do(HOST, creds, "", "power_on")
            check("a TV that is fully off and never answers gives the explanation", False)
        except ts.SamsungError as e:
            check("a TV that is fully off and never answers gives the explanation", "did not switch on" in str(e) and packets, str(e))
        ts.REST_PORT = p_plain
        try:
            await do(HOST, {**creds, "mac": ""}, "", "power_on")
            check("power_on without a known MAC says so", False)
        except ts.SamsungError as e:
            check("power_on without a known MAC says so", "network address" in str(e), str(e))

        # ---- safety
        reset(device_id="uuid:someone-elses-tv")
        n = len(TV["sent"])
        try:
            await do(HOST, creds, "", "up")
            check("a different device at the address is refused", False)
        except ts.SamsungError as e:
            check("a different device at the address is refused", "different device" in str(e) and len(TV["sent"]) == n, str(e))
        try:
            await do(HOST, creds, "", "power_off")
            check("power is refused too for a different device", False)
        except ts.SamsungError:
            check("power is refused too for a different device", True)

        reset(token="tok-new-456", popup="deny")
        await ts.close_all()
        try:
            await do(HOST, creds, "", "up")
            check("a TV that no longer accepts the token says so", False)
        except ts.SamsungError as e:
            check("a TV that no longer accepts the token says so", "no longer accepts" in str(e) and "tok-" not in str(e), str(e))
        reset(token="tok-new-456", popup="silent")
        try:
            await do(HOST, creds, "", "up")
            check("a TV asking for permission again says to choose Allow", False)
        except ts.SamsungError as e:
            check("a TV asking for permission again says to choose Allow", "Allow" in str(e) and "tok-" not in str(e), str(e))
        reset(token="tok-new-456", popup="allow")
        await do(HOST, creds, "", "up")
        check("a new token from the TV is written back into creds", creds["token"] == "tok-new-456")
        creds["token"] = "tok-secret-123"

        # ---- state
        reset()
        check("state: on", await ts.state(HOST, creds) == {"on": True, "app": "", "volume": None, "muted": False})
        reset(power="standby")
        check("state: standby is off", (await ts.state(HOST, creds))["on"] is False)
        reset(report_power=False)
        check("state: an older model that answers is on", (await ts.state(HOST, creds))["on"] is True)
        ts.REST_PORT = dead_port()
        check("state: an unreachable TV is off, not an error", (await ts.state(HOST, creds))["on"] is False)
        try:
            await do(HOST, creds, "", "up")
            check("a key press on an unreachable TV is an error", False)
        except ts.SamsungError as e:
            check("a key press on an unreachable TV is an error", "did not answer" in str(e), str(e))
        ts.REST_PORT = p_plain
        reset(power="standby")
        try:
            await do(HOST, creds, "", "up")
            check("a key press on a TV in standby is an error", False)
        except ts.SamsungError as e:
            check("a key press on a TV in standby is an error", "standby" in str(e), str(e))
    finally:
        await ts.close_all()
        for runner in runners:
            await runner.cleanup()


asyncio.run(run())
print(f"\n{'FAILED: ' + ', '.join(failed) if failed else 'all passed'}")
sys.exit(1 if failed else 0)
