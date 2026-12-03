"""Samsung TVs (Tizen, 2016 and later): find one, pair it, wake it, open an app on it and press its buttons.

Used by app/tv.py next to the Android TV and Apple TV drivers. Everything happens on the home network, straight
between this server and the TV; nothing goes through Samsung's cloud.

How a Samsung TV is talked to:
  * http://<tv>:8001/api/v2/  answers without any pairing: name, model, network card address (to wake it later),
    a fixed id for the TV, and on newer models whether it is on or in standby ("PowerState").
  * A WebSocket "remote" at wss://<tv>:8002/api/v2/channels/samsung.remote.control (ws:// on port 8001 for 2016-17
    models that do not use tokens). The first time, the TV shows an Allow / Deny popup; after Allow it sends a token
    that is kept and sent along on every later connection so the popup does not come back. The TV's certificate is
    one it made for itself, so it cannot be checked: this is only ever used with an address on the home network.
  * Buttons are sent as "ms.remote.control" messages with Samsung key names (KEY_UP, KEY_ENTER, ...). Apps are opened
    with an "ed.apps.launch" message, and the TV lists what is installed in reply to "ed.installedApp.get".
  * A TV that is fully off cannot be reached at all, so it is woken with a Wake-on-LAN packet to its network card.

Checked against the samsungtvws library (github.com/xchwarze/samsung-tv-ws-api) and Home Assistant's samsungtv
integration; done here directly with aiohttp so no extra package is needed.
"""
import asyncio
import base64
import html
import ipaddress
import json
import re
import socket

import aiohttp
from yarl import URL


class SamsungError(Exception):
    """Something went wrong talking to a Samsung TV. The text is shown to the person as is."""


# SwiftRecs commands -> Samsung key names. Samsung has no confirmed single play/pause key, so play_pause sends Play
# (app/tv.py sends play/pause through Remux whenever something is playing, which is exact). Next and previous follow
# Home Assistant, which uses channel up / down for them.
KEYS = {"up": "KEY_UP", "down": "KEY_DOWN", "left": "KEY_LEFT", "right": "KEY_RIGHT", "select": "KEY_ENTER",
        "back": "KEY_RETURN", "home": "KEY_HOME", "play_pause": "KEY_PLAY", "play": "KEY_PLAY", "pause": "KEY_PAUSE",
        "stop": "KEY_STOP", "next": "KEY_CHUP", "previous": "KEY_CHDOWN", "forward": "KEY_FF", "rewind": "KEY_REWIND",
        "volume_up": "KEY_VOLUP", "volume_down": "KEY_VOLDOWN", "mute": "KEY_MUTE"}

# Media apps that work with Remux on a Samsung TV. These ids are the ones the apps have when installed by hand from
# their own builds (the "tizen:application id" in each app's config.xml):
#   Jellyfin  AprZAARz4r.Jellyfin   github.com/jellyfin/jellyfin-tizen
#   Moonfin   MoonfinApp.moonfin    github.com/Moonfin-Client/Smart-TV
# Since February 2026 Jellyfin is also in Samsung's own app store, and store apps get a number from Samsung as their
# id instead. So the id saved for a TV is not trusted blindly: before opening an app, the TV's installed list is read,
# and if the saved id is not there but an app with the same name is (say "Jellyfin" under a store number), that one
# is opened. Choosing from the installed list when setting the TV up (see apps()) gives the exact id straight away.
APPS = [{"id": "AprZAARz4r.Jellyfin", "name": "Jellyfin"}, {"id": "MoonfinApp.moonfin", "name": "Moonfin"}]

# Where the TV listens. Tests point these at a stand-in TV; the real values never change.
REST_SCHEME, REST_PORT = "http", 8001
PORTS = {8002: ("wss", 8002), 8001: ("ws", 8001)}          # remote port we store -> (scheme, port actually used)
LEGACY_PORTS = (55000, 8080)       # 2010-2015 Samsung TVs answer here and use older protocols this file does not speak
WAKE_PORT = 9

CONNECT_SECONDS = 8      # opening the remote connection, for a TV that has already said Allow
INFO_SECONDS = 3         # the info page, before each command
STATE_SECONDS = 2        # the info page, for "is it on"
WAKE_SECONDS = 20        # how long a TV gets to come up after the wake packet
APPS_SECONDS = 6         # the installed app list can take a moment on a busy TV
LAUNCH_SECONDS = 1.5     # a TV that cannot open an app says so quickly; silence means it is opening
OFF_SECONDS = 12         # after switching a TV off, it counts as off for this long even if it still answers

APP_ID = re.compile(r"^[A-Za-z0-9_.\-]{2,120}$")
REMOTE_PATH = "/api/v2/channels/samsung.remote.control"

NOT_ANSWERING = "The TV did not answer. Check that it is switched on and on the same network as SwiftRecs."
WRONG_DEVICE = "A different device now has this TV's address. Update the TV's address in your TV settings."
NOT_ALLOWED = "This TV no longer accepts SwiftRecs. Remove it and connect it again."
ASKING = ("The TV did not let SwiftRecs in. If it is showing a request from SwiftRecs, choose Allow, then try "
          "again.")
TOO_OLD = ("This Samsung TV is too old to be controlled by SwiftRecs. Samsung TVs from 2016 onwards (Tizen) "
           "are supported.")
WAKE_HELP = ("The TV did not switch on. Two things usually cause this: the TV's setting for switching on over "
             "the network is off (on most models: Settings > General > Network > Expert Settings > Power On with "
             "Mobile, sometimes called Network Standby), or SwiftRecs runs in a container without host networking, "
             "so the wake-up message cannot reach the home network. Switch the TV on with its remote for now.")


# ---------------------------------------------------------------- the info page (no pairing needed)
async def _info(host, seconds):
    """The TV's info page as a dict, or None if nothing sensible answered in time. Never raises."""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=seconds)) as s:
            async with s.get(f"{REST_SCHEME}://{host}:{REST_PORT}/api/v2/") as r:
                if r.status != 200:
                    return None
                data = json.loads(await r.text())
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _device(info):
    return info.get("device") if isinstance(info.get("device"), dict) else {}


def _device_id(info):
    d = _device(info)
    return str(d.get("id") or info.get("id") or d.get("duid") or "")


def _mac(value):
    """'AA-BB-...' or 'aabb...' -> 'aa:bb:...', or '' when the TV did not give a usable one."""
    digits = re.sub(r"[^0-9a-fA-F]", "", str(value or ""))
    return ":".join(digits[i:i + 2] for i in range(0, 12, 2)).lower() if len(digits) == 12 else ""


def _is_on(info):
    """Newer models still answer in standby and say so in PowerState; older ones simply stop answering."""
    return info is not None and str(_device(info).get("PowerState") or "on").lower() == "on"


def _check_same(info, creds):
    want = str(creds.get("device_id") or "")
    if want and _device_id(info) != want:
        raise SamsungError(WRONG_DEVICE)


async def _port_open(host, port, seconds):
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), seconds)
    except Exception:
        return False
    writer.close()
    try:
        await asyncio.wait_for(writer.wait_closed(), 1)
    except Exception:
        pass
    return True


async def probe(host: str, timeout: float = 1.5) -> dict | None:
    """Is there a Samsung Tizen TV at this address? Cheap (a closed port costs one refused connection) and never
    raises, because discovery asks a whole network at once."""
    try:
        if not await _port_open(host, REST_PORT, timeout):
            return None
        info = await _info(host, timeout + 1)
        if not info:
            return None
        d = _device(info)
        kind = f"{d.get('type') or info.get('type') or ''} {d.get('OS') or ''}".lower()
        if "samsung" not in kind and "tizen" not in kind:
            return None
        name = html.unescape(str(d.get("name") or info.get("name") or "")).removeprefix("[TV]").strip()
        return {"kind": "samsungtv", "host": host, "name": name or "Samsung TV", "mac": _mac(d.get("wifiMac")),
                "device_id": _device_id(info), "model": str(d.get("modelName") or "")}
    except Exception:
        return None


# ---------------------------------------------------------------- the remote connection
class _Unauthorized(Exception):
    """The TV said no (Deny was chosen now or earlier, or the token is no longer valid)."""


class _NoAnswer(Exception):
    """The connection opened but the TV never let us in: nobody answered its popup in time."""


class _Remote:
    """One open remote connection. A reader in the background hands replies to whoever is waiting for them, and
    notices when the TV closes the connection so the next command opens a fresh one."""

    def __init__(self, session, ws):
        self.session, self.ws, self.waiters = session, ws, []
        self.reader = asyncio.create_task(self._read())

    async def _read(self):
        try:
            async for msg in self.ws:
                if msg.type != aiohttp.WSMsgType.TEXT:
                    continue
                try:
                    data = json.loads(msg.data)
                except ValueError:
                    continue
                for events, fut in list(self.waiters):
                    if isinstance(data, dict) and data.get("event") in events and not fut.done():
                        fut.set_result(data)
        except Exception:
            pass
        finally:
            for _, fut in self.waiters:
                if not fut.done():
                    fut.set_exception(ConnectionError("closed"))

    @property
    def alive(self):
        return not self.ws.closed and not self.reader.done()

    def expect(self, events):
        fut = asyncio.get_running_loop().create_future()
        self.waiters.append((set(events), fut))
        fut.add_done_callback(self._forget)
        return fut

    def _forget(self, fut):
        self.waiters = [w for w in self.waiters if w[1] is not fut]

    async def send(self, payload):
        if not self.alive:
            raise ConnectionError("closed")
        await self.ws.send_str(json.dumps(payload))

    async def close(self):
        self.reader.cancel()
        try:
            await asyncio.wait_for(self.ws.close(), 2)
        except Exception:
            pass
        await self.session.close()


async def _open(host, port, token, wait, name="SwiftRecs"):
    """Open the remote and wait until the TV lets us in. Returns (connection, token the TV sent or '')."""
    scheme, real_port = PORTS[port]
    query = {"name": base64.b64encode(name.encode()).decode()}
    if token and port == 8002:            # only the secure port uses tokens
        query["token"] = token
    url = URL.build(scheme=scheme, host=host, port=real_port, path=REMOTE_PATH, query=query)
    session = aiohttp.ClientSession()
    try:
        # ssl=False: the TV's certificate is self-made and cannot be checked (home network only, see the top).
        ws = await asyncio.wait_for(session.ws_connect(url, ssl=False, autoping=True), CONNECT_SECONDS)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + wait
        while True:
            left = deadline - loop.time()
            if left <= 0:
                raise _NoAnswer()
            try:
                msg = await ws.receive(timeout=left)
            except asyncio.TimeoutError:
                raise _NoAnswer()
            if msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSING, aiohttp.WSMsgType.CLOSED,
                            aiohttp.WSMsgType.ERROR):
                # Closing on us before letting us in is how some models say Deny.
                raise _Unauthorized()
            if msg.type != aiohttp.WSMsgType.TEXT:
                continue
            try:
                data = json.loads(msg.data)
            except ValueError:
                continue
            event = data.get("event") if isinstance(data, dict) else None
            if event == "ms.channel.connect":
                break
            if event == "ms.channel.unauthorized":
                raise _Unauthorized()
            if event == "ms.channel.timeOut":        # the TV gave up waiting for its popup to be answered
                raise _NoAnswer()
            if event == "ms.error":
                raise ConnectionError("refused")
            # Anything else (ed.edenTV.update, ms.remote.touchEnable, ...) is chatter the TV sends at start-up.
        new_token = (data.get("data") or {}).get("token") if isinstance(data.get("data"), dict) else None
        return _Remote(session, ws), str(new_token or "")
    except BaseException:
        await session.close()
        raise


_remotes = {}     # TV address -> open connection, kept between commands so buttons feel instant
_locks = {}


def _lock(host):
    return _locks.setdefault(host, asyncio.Lock())


async def _drop(host):
    r = _remotes.pop(host, None)
    if r is not None:
        await r.close()


async def _remote(host, creds):
    r = _remotes.get(host)
    if r is not None and r.alive:
        return r
    await _drop(host)
    port = int(creds.get("port") or 8002)
    if port not in PORTS:
        port = 8002
    try:
        r, token = await _open(host, port, creds.get("token"), CONNECT_SECONDS)
    except _Unauthorized:
        raise SamsungError(NOT_ALLOWED)
    except _NoAnswer:
        raise SamsungError(ASKING)
    except (OSError, asyncio.TimeoutError, aiohttp.ClientError):
        raise SamsungError(NOT_ANSWERING)
    if token and token != creds.get("token"):
        creds["token"] = token        # the TV handed out a new token: the caller should save creds again
    _remotes[host] = r
    return r


async def _request(host, creds, payload, events=(), seconds=0.0):
    """Send one message; if `events` are given, wait up to `seconds` for one of them and return it (None if the TV
    stayed quiet). A connection that turns out to be dead is replaced and the message sent once more, so a command
    never vanishes without an error."""
    for attempt in (0, 1):
        r = await _remote(host, creds)
        fut = r.expect(events) if events else None
        try:
            await r.send(payload)
            if fut is None:
                return None
            try:
                return await asyncio.wait_for(fut, seconds)
            except asyncio.TimeoutError:
                return None
        except (ConnectionError, aiohttp.ClientError, RuntimeError):
            await _drop(host)
            if attempt:
                raise SamsungError("The TV did not take the command. Try again.")
        finally:
            if fut is not None and not fut.done():
                fut.cancel()


def _key(key, cmd="Click"):
    return {"method": "ms.remote.control",
            "params": {"Cmd": cmd, "DataOfCmd": key, "Option": "false", "TypeOfRemote": "SendRemoteKey"}}


def _emit(event, data=None):
    params = {"event": event, "to": "host"}
    if data is not None:
        params["data"] = data
    return {"method": "ms.channel.emit", "params": params}


# ---------------------------------------------------------------- pairing
async def pair(host: str, name: str = "SwiftRecs", wait: float = 45) -> dict:
    """Connect so the TV shows its Allow popup, wait for the person to choose, and return what to store."""
    info = await _info(host, 4)
    if info is None:
        for port in LEGACY_PORTS:
            if await _port_open(host, port, 1.5):
                raise SamsungError(TOO_OLD)
        raise SamsungError("No Samsung TV answered at that address. Check that the TV is switched on and on the "
                           "same network as SwiftRecs.")
    d = _device(info)
    model = str(d.get("modelName") or "")
    if len(model) > 4 and model[4] in "HJ":       # 2014-2015 models (H, J) pair with a PIN over an older protocol
        raise SamsungError(TOO_OLD)
    if not _is_on(info):
        raise SamsungError("The TV is in standby. Switch it on with its remote, then try again.")
    # Models with tokens (2018 onwards, and some 2017) use the secure port; older ones only the plain one.
    ports = [8002, 8001] if str(d.get("TokenAuthSupport")).lower() == "true" else [8001]
    for i, port in enumerate(ports):
        try:
            r, token = await _open(host, port, None, wait, name)
        except _Unauthorized:
            raise SamsungError("The TV refused SwiftRecs. If Deny was chosen by mistake, open the TV's Settings > "
                               "General > External Device Manager > Device Connection Manager > Device List, remove "
                               "SwiftRecs there, and try again.")
        except _NoAnswer:
            raise SamsungError("Nobody chose Allow on the TV in time. Try again and choose Allow on the TV screen "
                               "when it asks about SwiftRecs.")
        except (OSError, asyncio.TimeoutError, aiohttp.ClientError):
            if i == len(ports) - 1:
                raise SamsungError("The TV answered but would not open its remote control connection. It may be "
                                   "a model SwiftRecs cannot control.")
            continue
        await r.close()
        return {"token": token, "mac": _mac(d.get("wifiMac")), "device_id": _device_id(info), "port": port}
    raise SamsungError(TOO_OLD)


# ---------------------------------------------------------------- waking
def _magic_packet(mac):
    return b"\xff" * 6 + bytes.fromhex(mac.replace(":", "")) * 16


def _send_udp(data, address):
    """One broadcast packet. Sending UDP never waits, so this is safe on the event loop."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.setblocking(False)
            s.sendto(data, address)
    except OSError:
        pass        # e.g. no route for broadcasts inside a container; the final error message covers it


async def _wake(host, creds):
    mac = _mac(creds.get("mac"))
    if not mac:
        raise SamsungError("SwiftRecs does not know this TV's network address for switching it on. Switch the TV "
                           "on with its remote, then remove it and connect it again.")
    packet = _magic_packet(mac)
    local = str(ipaddress.ip_network(f"{host}/24", strict=False).broadcast_address)
    targets = [("255.255.255.255", WAKE_PORT), (local, WAKE_PORT)]
    loop = asyncio.get_running_loop()
    deadline, next_burst, bursts = loop.time() + WAKE_SECONDS, 0.0, 0
    while loop.time() < deadline:
        if bursts < 4 and loop.time() >= next_burst:      # a few bursts: a single packet is easily lost
            for _ in range(3):
                for target in targets:
                    _send_udp(packet, target)
            bursts, next_burst = bursts + 1, loop.time() + 3
        info = await _info(host, min(1.5, max(0.2, deadline - loop.time())))
        if _is_on(info):
            _check_same(info, creds)
            return
        await asyncio.sleep(0.5)
    raise SamsungError(WAKE_HELP)


# ---------------------------------------------------------------- commands
async def _installed(host, creds):
    """What is installed, as the TV lists it, or None if it will not say."""
    reply = await _request(host, creds, _emit("ed.installedApp.get"), ("ed.installedApp.get", "ms.error"), APPS_SECONDS)
    if not reply or reply.get("event") != "ed.installedApp.get":
        return None
    items = (reply.get("data") or {}).get("data") if isinstance(reply.get("data"), dict) else None
    return [a for a in items if isinstance(a, dict) and a.get("appId")] if isinstance(items, list) else None


async def _launch(host, creds, app):
    installed = await _installed(host, creds)
    chosen = None
    if installed:
        by_id = {str(a["appId"]): a for a in installed}
        chosen = by_id.get(app)
        if chosen is None:
            # A saved id from another build of the same app (see APPS): find it by name instead.
            name = next((k["name"] for k in APPS if k["id"] == app), "").lower()
            chosen = next((a for a in installed if name and str(a.get("name") or "").lower() == name), None)
        if chosen is None:
            raise SamsungError("That app is not installed on this TV. Choose another app in your TV settings.")
    app_id = str(chosen["appId"]) if chosen else app
    # The installed list marks each app as type 2 (opened by "deep link") or 4 (opened natively).
    action = "NATIVE_LAUNCH" if chosen and str(chosen.get("app_type")) == "4" else "DEEP_LINK"
    reply = await _request(host, creds, _emit("ed.apps.launch", {"appId": app_id, "action_type": action, "metaTag": ""}),
                           ("ed.apps.launch", "ms.error"), LAUNCH_SECONDS)
    if reply and reply.get("event") == "ms.error":
        # Some models only open apps through the info page's app address.
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=INFO_SECONDS)) as s:
                async with s.post(f"{REST_SCHEME}://{host}:{REST_PORT}/api/v2/applications/{app_id}") as r:
                    ok = r.status == 200
        except Exception:
            ok = False
        if not ok:
            raise SamsungError("The TV would not open that app. Check that it is installed and up to date.")


async def _power_off(host, creds, info):
    if str(_device(info).get("FrameTVSupport")).lower() == "true":
        # A Frame TV only shows its art on a short press; holding the button (like Home Assistant does) turns it off.
        for _ in range(40):
            await _request(host, creds, _key("KEY_POWER", "Press"))
            await asyncio.sleep(0.1)
        await _request(host, creds, _key("KEY_POWER", "Release"))
    else:
        await _request(host, creds, _key("KEY_POWER"))
    await _drop(host)          # the TV is going away; the next command starts afresh
    _off_at[host] = asyncio.get_running_loop().time()


_off_at = {}      # TV address -> when SwiftRecs switched it off


def _shutting_down(host):
    """Seconds left in which a TV just switched off may still answer as if on (it takes a moment to go)."""
    since = asyncio.get_running_loop().time() - _off_at.get(host, -1e9)
    return max(0.0, OFF_SECONDS - since)


async def do(host: str, creds: dict, app: str, command: str) -> dict:
    """Send one command. Power commands return {"was_on": ...}; everything else {}.

    If the TV hands out a new token while connecting, creds["token"] is updated in place for the caller to save."""
    if command not in KEYS and command not in ("power", "power_on", "power_off", "open_app"):
        raise SamsungError("That button is not available on a Samsung TV")
    if command == "open_app" and not app:
        raise SamsungError("No app is chosen for this TV yet")
    async with _lock(host):
        try:
            if command in ("power", "power_on") and _shutting_down(host):
                # Switched off a moment ago and possibly still answering: let it finish going off first, or the
                # wake below would see it "on" and do nothing.
                await asyncio.sleep(_shutting_down(host))
            info = await _info(host, INFO_SECONDS)
            if info is not None:
                _check_same(info, creds)       # addresses get handed to other devices
            on = _is_on(info) and not _shutting_down(host)
            if command == "power":
                command = "power_off" if on else "power_on"
            if command == "power_on":
                _off_at.pop(host, None)
                if not on:
                    await _drop(host)
                    await _wake(host, creds)
                return {"was_on": on}
            if command == "power_off":
                if on:
                    await _power_off(host, creds, info)
                return {"was_on": on}
            if info is None:
                await _drop(host)
                raise SamsungError(NOT_ANSWERING)
            if not on:
                await _drop(host)
                raise SamsungError("The TV is in standby. Switch it on first.")
            if command == "open_app":
                await _launch(host, creds, app)
            else:
                await _request(host, creds, _key(KEYS[command]))
            return {}
        except SamsungError:
            raise
        except Exception as e:
            print(f"[tv] Samsung TV {command} failed: {type(e).__name__}")
            await _drop(host)
            raise SamsungError(f"The TV did not take the command ({type(e).__name__})")


async def state(host: str, creds: dict) -> dict:
    """On or off. A TV in standby, or one that does not answer quickly, counts as off."""
    info = await _info(host, STATE_SECONDS)
    if info is not None:
        _check_same(info, creds)
    return {"on": _is_on(info) and not _shutting_down(host), "app": "", "volume": None, "muted": False}


async def apps(host: str, creds: dict) -> list[dict]:
    """Installed apps, by name. [] when the TV will not list them."""
    async with _lock(host):
        try:
            info = await _info(host, INFO_SECONDS)
            if info is None or not _is_on(info):
                raise SamsungError("Switch the TV on to see the apps installed on it.")
            _check_same(info, creds)
            found = await _installed(host, creds) or []
        except SamsungError:
            raise
        except Exception as e:
            print(f"[tv] Samsung TV app list failed: {type(e).__name__}")
            await _drop(host)
            return []
    out = {str(a["appId"]): str(a.get("name") or a["appId"]) for a in found if APP_ID.match(str(a["appId"]))}
    return sorted(({"id": k, "name": v} for k, v in out.items()), key=lambda a: a["name"].lower())


async def close_all():
    """Called when the server stops."""
    for host in list(_remotes):
        await _drop(host)
