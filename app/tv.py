"""Connected TVs: Android TV and Apple TV devices that SwiftRecs can wake, open an app on and control.

A TV is paired once (a code shown on its screen). After that the server can switch it on, open the media app,
wait for that app to appear in Remux, and start a title on it, so a person never has to pick up the TV remote.

Two kinds of TV:
  * personal - a person pairs their own TV; only they can use it.
  * shared   - an admin pairs it and chooses who may use it; each of those people switches it on for themselves.

This file also holds "now playing" (what a person's devices are playing, with pause / seek / volume), and the
access tokens other software such as Home Assistant uses to call the routes here.

Towards Remux this only reads the session list and sends playback commands. It never changes anything stored there.
"""
import asyncio
import hashlib
import ipaddress
import json
import re
import secrets
import socket
import time

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from . import config, db, extras, remux, settings, tmdb, tv_samsung

router = APIRouter()

KINDS = {"androidtv": "Android TV", "appletv": "Apple TV", "samsungtv": "Samsung TV"}
# Kinds a person can connect. Samsung TV is written (app/tv_samsung.py) but has never run against a real TV, so it
# is not offered yet: not found on the network, not pairable.
OFFERED = ("androidtv", "appletv")
# Media apps known to work with Remux, offered when a TV is set up. Any other app id can be typed in.
APPS = {
    "androidtv": [{"id": "org.jellyfin.androidtv", "name": "Jellyfin"}, {"id": "org.moonfin.androidtv", "name": "Moonfin"},
                  {"id": "com.fredrikburmester.streamyfin", "name": "Streamyfin"},
                  {"id": "com.github.damontecres.wholphin", "name": "Wholphin"},
                  {"id": "com.jellywatch.tv", "name": "JellyWatch"}],
    # Apps that accept "play this" from the server. An Apple TV also lists what is really installed (see tv_apps).
    # Swiftfin is left out on purpose: in testing it did not start titles sent from the server.
    "appletv": [{"id": "org.moonfin.app", "name": "Moonfin"},
                {"id": "com.fredrikburmester.streamyfin", "name": "Streamyfin"}],
    "samsungtv": tv_samsung.APPS,
}
# Opening an app on Android TV. Since a Play Store update in August 2026, Android TVs refuse "open this app by
# name" from a remote. What still works without any setup on the TV is a link the app itself has registered, and
# failing that, opening the app's Play Store page and pressing OK on its Open button. With network debugging
# switched on for a TV (see the adb section), any installed app is opened directly instead.
APP_LINKS = {"org.moonfin.androidtv": "moonfin://", "com.fredrikburmester.streamyfin": "streamyfin://"}
APP_ID = re.compile(r"^[A-Za-z0-9_.\-]{2,120}$")     # app ids end up in a command sent to the TV: letters, digits, dots only

# One vocabulary for every TV. Each driver maps these to its own key names.
COMMANDS = ("power", "power_on", "power_off", "up", "down", "left", "right", "select", "back", "home",
            "play_pause", "play", "pause", "stop", "next", "previous", "forward", "rewind",
            "volume_up", "volume_down", "mute", "open_app", "restart_app", "seek")
ANDROID_KEYS = {"up": "DPAD_UP", "down": "DPAD_DOWN", "left": "DPAD_LEFT", "right": "DPAD_RIGHT", "select": "DPAD_CENTER",
                "back": "BACK", "home": "HOME", "play_pause": "MEDIA_PLAY_PAUSE", "play": "MEDIA_PLAY",
                "pause": "MEDIA_PAUSE", "stop": "MEDIA_STOP", "next": "MEDIA_NEXT", "previous": "MEDIA_PREVIOUS",
                "forward": "MEDIA_FAST_FORWARD", "rewind": "MEDIA_REWIND", "volume_up": "VOLUME_UP",
                "volume_down": "VOLUME_DOWN", "mute": "VOLUME_MUTE"}
APPLE_KEYS = {"up": "up", "down": "down", "left": "left", "right": "right", "select": "select", "back": "menu",
              "home": "home", "play_pause": "play_pause", "play": "play", "pause": "pause", "stop": "stop",
              "next": "next", "previous": "previous", "forward": "skip_forward", "rewind": "skip_backward",
              "volume_up": "volume_up", "volume_down": "volume_down"}
# Playback commands Remux can pass to the app itself (more exact than pressing a key on the TV).
REMUX_PLAYSTATE = {"play_pause": "PlayPause", "play": "Unpause", "pause": "Pause", "stop": "Stop",
                   "next": "NextTrack", "previous": "PreviousTrack"}
REMUX_GENERAL = {"volume_up": "VolumeUp", "volume_down": "VolumeDown", "mute": "ToggleMute"}
SKIP_SECONDS = {"forward": 30, "rewind": -10}
CONNECT_SECONDS = 8


class TVError(Exception):
    """Something went wrong talking to a TV. The text is shown to the person as is."""


# ---------------------------------------------------------------- who is calling
def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def caller(request: Request):
    """The signed-in person, or the owner of an access token sent as 'Authorization: Bearer ...'.

    Tokens exist so Home Assistant can call the TV routes. Only routes in this file accept them, and the routes
    that create or delete tokens do not, so a leaked token can never mint another one."""
    auth = request.headers.get("authorization") or ""
    if not auth.lower().startswith("bearer "):
        return dict(extras.current(request))
    row = db.one("SELECT t.id AS token_id, u.id AS user_id, u.name, u.is_admin, u.app_admin FROM api_tokens t "
                 "JOIN users u ON u.id = t.user_id WHERE t.hash = ?", (_hash(auth[7:].strip()),))
    if not row:
        raise HTTPException(401, "Unknown access token")
    db.run("UPDATE api_tokens SET last_used=? WHERE id=?", (time.time(), row["token_id"]))
    # A token has no Remux sign-in of its own: it borrows the person's newest one. If they have signed out
    # everywhere the token stops working, rather than quietly acting with the server's own key.
    s = db.one("SELECT remux_token FROM sessions WHERE user_id=? ORDER BY created DESC LIMIT 1", (row["user_id"],))
    if not s or not s["remux_token"]:
        raise HTTPException(401, "This token's owner is signed out of SwiftRecs. Sign in once and it works again.")
    return {**dict(row), "remux_token": s["remux_token"]}


def _norm(v):
    return str(v or "").replace("-", "").lower()


# ---------------------------------------------------------------- stored TVs and access
def _public(row, me=None):
    out = {"id": row["id"], "name": row["name"], "kind": row["kind"], "kind_name": KINDS.get(row["kind"], row["kind"]),
           "host": row["host"], "app": row["app"], "shared": not row["owner"], "linked": bool(row["device_id"])}
    if row["kind"] == "androidtv":
        out["adb"] = bool(json.loads(row["creds"] or "{}").get("adb"))
    if me is not None:
        out["mine"] = bool(row["owner"]) and row["owner"] == me["user_id"]
        out["enabled"] = bool(row["enabled"]) if "enabled" in row.keys() else False
        out["can_edit"] = out["mine"] or (out["shared"] and bool(me["app_admin"]))
        out["profile_choice"] = row["kind"] == "appletv"     # each person may pick their own Apple TV profile
    return out


def my_tvs(me, only_enabled=False):
    sql = ("SELECT t.*, a.enabled FROM tvs t JOIN tv_access a ON a.tv_id = t.id WHERE a.user_id = ?"
           + (" AND a.enabled = 1" if only_enabled else "") + " ORDER BY t.name COLLATE NOCASE")
    return db.q(sql, (me["user_id"],))


def _tv(me, tv_id, edit=False):
    """A TV this person may use (they have access and switched it on), or may edit."""
    row = db.one("SELECT t.*, a.enabled FROM tvs t LEFT JOIN tv_access a ON a.tv_id = t.id AND a.user_id = ? WHERE t.id = ?",
                 (me["user_id"], str(tv_id)))
    if not row:
        raise HTTPException(404, "Unknown TV")
    can_edit = (row["owner"] and row["owner"] == me["user_id"]) or (not row["owner"] and me["app_admin"])
    if edit:
        if not can_edit:
            raise HTTPException(403, "Only the person who connected this TV can change it")
    elif row["enabled"] is None:
        raise HTTPException(403, "You do not have access to this TV")
    elif not row["enabled"]:
        raise HTTPException(403, "Switch this TV on in your TV settings first")
    return row


def _host(value):
    """TVs are reached by address on the home network only; never an outside host."""
    text = str(value or "").strip()
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        raise HTTPException(400, "Enter the TV's IP address, for example 192.168.1.50")
    ip = getattr(ip, "ipv4_mapped", None) or ip
    if (not ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast
            or ip.is_reserved or str(ip).endswith(".255") or str(ip).startswith("0.")):
        raise HTTPException(400, "That is not an address on your home network")
    return str(ip)


def _app_id(value, required=True):
    text = str(value or "").strip()
    if not text and not required:
        return ""
    if not APP_ID.match(text):
        raise HTTPException(400, "That does not look like an app id (for example org.jellyfin.androidtv)")
    return text


def _text(value, what, max_len=60, required=True):
    text = " ".join(str(value or "").split())[:max_len]
    if required and not text:
        raise HTTPException(400, f"Enter a {what}")
    return text


# ---------------------------------------------------------------- Android TV driver
_live = {}        # (kind, host) -> open connection, kept between requests so commands feel instant
_locks = {}


_power_sent = {}      # host -> when the power button was last pressed from here


def _lock(key):
    return _locks.setdefault(key, asyncio.Lock())


def _cert():
    folder = config.DATA_DIR / "tv"
    folder.mkdir(parents=True, exist_ok=True)
    return str(folder / "androidtv-cert.pem"), str(folder / "androidtv-key.pem")


def _android_new(host):
    from androidtvremote2 import AndroidTVRemote
    cert, key = _cert()
    return AndroidTVRemote("SwiftRecs", cert, key, host)


_available = {}   # Android TV address -> is its connection up right now (the library reconnects in the background)


async def _android(tv):
    from androidtvremote2 import CannotConnect, ConnectionClosed, InvalidAuth
    host, key = tv["host"], ("androidtv", tv["host"])
    async with _lock(key):
        r = _live.get(key)
        if r and _available.get(host, True):
            return r
        if r:                      # connection is down: commands would vanish silently, so start afresh
            _drop(tv)
        r = _android_new(host)
        try:
            await r.async_generate_cert_if_missing()
            # Every Android TV paired with this server trusts the same certificate, so make sure the device at this
            # address is still the one this entry was paired with (addresses get handed to other devices).
            mac = json.loads(tv["creds"] or "{}").get("mac")
            if mac:
                _, now = await asyncio.wait_for(r.async_get_name_and_mac(), CONNECT_SECONDS)
                if now.lower() != mac.lower():
                    raise TVError("A different device now has this TV's address. Update the TV's address in your TV settings.")
            await asyncio.wait_for(r.async_connect(), CONNECT_SECONDS)
        except InvalidAuth:
            raise TVError("This TV no longer accepts SwiftRecs. Remove it and connect it again.")
        except (CannotConnect, ConnectionClosed, asyncio.TimeoutError, OSError):
            raise TVError("The TV did not answer. Check that it is plugged in and on the network.")
        _available[host] = True
        r.add_is_available_updated_callback(lambda up, h=host: _available.__setitem__(h, bool(up)))
        r.keep_reconnecting(lambda k=key: _live.pop(k, None))
        _live[key] = r
        return r


# Apps that open on a "who is watching" screen and crash when told to play while it is showing. They are always
# started fresh, so that screen is certainly there, and its highlighted profile (the last one used) is picked first.
PROFILE_APPS = {"com.jellywatch.tv"}


async def _app_alive(tv):
    """Whether the chosen app is still running on an Android TV (None when that cannot be asked)."""
    if tv["kind"] != "androidtv" or not json.loads(tv["creds"] or "{}").get("adb"):
        return None
    try:
        return bool((await _adb_run(tv, f"pidof {tv['app']}")).strip())
    except Exception:
        return None


# Apps that do not obey Remux's "play this" command but can be started on a title directly (Android, with network
# debugging): app id -> the action that starts playback. The title and the position travel with it.
INTENT_PLAY = {"com.github.damontecres.wholphin": "com.github.damontecres.wholphin.PLAYBACK"}


async def _intent_play(tv, item_id, start=None, user_id=None):
    """Start a title in the TV's app by opening the app on it. With `user_id` the app is asked to play as that
    person (it does so when they are signed in there and their profile is not locked). Raises TVError when the TV
    refuses."""
    if not re.fullmatch(r"[A-Za-z0-9\-]{8,64}", str(item_id)):
        raise TVError("That title cannot be opened on this TV")
    cmd = f"am start -a {INTENT_PLAY[tv['app']]} -n {tv['app']}/.MainActivity --es itemId {item_id}"
    if start:
        cmd += f" --el position {int(start) * 1000}"
    if user_id and re.fullmatch(r"[A-Fa-f0-9\-]{32,36}", str(user_id)):
        cmd += f" --es userId {user_id}"
        try:                       # with the server named too, the app can go past its "who is watching" screen
            server = await remux.server_id()
            if server and re.fullmatch(r"[A-Fa-f0-9\-]{32,36}", str(server)):
                cmd += f" --es serverId {server}"
        except Exception:
            pass
    out = await _adb_run(tv, cmd)
    if "Error" in out:
        raise TVError("The TV would not open that title in the app")
    _keep_in_front(tv)


_guards = {}      # tv id -> the task keeping its app in front for a short while after it was opened
SYSTEM_APPS = ("com.google.android.", "com.android.", "com.nvidia.", "android")


def _keep_in_front(tv, seconds=30):
    """Some apps (live TV players set to start with the TV) pull themselves back to the front a few seconds after
    another app is opened. For a short while after opening the chosen app, put it back if that happens; if the same
    app takes the screen a second time, close that app first. The home screen is left alone: going Home is a choice."""
    app = tv["app"]

    async def watch():
        pushed = {}
        end = time.time() + seconds
        while time.time() < end:
            await asyncio.sleep(2)
            try:
                focus = await _adb_run(tv, "dumpsys window | grep mCurrentFocus")
                m = re.search(r"\s([A-Za-z0-9_.]+)/", focus)
                front = m.group(1) if m else ""
                if not front or front == app or front.startswith(SYSTEM_APPS) or "launcher" in front:
                    continue
                if not re.fullmatch(r"[A-Za-z0-9_.]{2,120}", front):
                    continue
                pushed[front] = pushed.get(front, 0) + 1
                if pushed[front] >= 2:
                    await _adb_run(tv, f"am force-stop {front}")
                print(f"[tv] {front} took the screen from {app}; putting {app} back"
                      + (" and closing it" if pushed[front] >= 2 else ""), flush=True)
                for category in ("LEANBACK_LAUNCHER", "LAUNCHER"):
                    out = await _adb_run(tv, f"monkey -p {app} -c android.intent.category.{category} --pct-syskeys 0 1")
                    if "No activities found" not in out:
                        break
            except Exception:
                return

    old = _guards.pop(tv["id"], None)
    if old:
        old.cancel()
    task = asyncio.create_task(watch())
    _guards[tv["id"]] = task
    task.add_done_callback(lambda t, k=tv["id"]: _guards.get(k) is t and _guards.pop(k, None))


async def _android_do(tv, command):
    debugging = bool(json.loads(tv["creds"] or "{}").get("adb"))
    if command == "open_app" and not tv["app"]:
        raise TVError("No app is chosen for this TV yet")
    if debugging and command == "power_on":
        # Network debugging can wake a TV that ignores the remote's power key while asleep.
        try:
            awake = "Awake" in await _adb_run(tv, "dumpsys power | grep mWakefulness=")
            if not awake:
                await _adb_run(tv, "input keyevent 224")
            return {"was_on": awake}
        except TVError:
            pass                       # fall back to the remote below
    if command == "restart_app":
        if not tv["app"]:
            raise TVError("No app is chosen for this TV yet")
        if debugging:
            await _adb_run(tv, f"am force-stop {tv['app']}")
            await asyncio.sleep(1)
        command = "open_app"
    if debugging and command == "open_app":
        for category in ("LEANBACK_LAUNCHER", "LAUNCHER"):
            out = await _adb_run(tv, f"monkey -p {tv['app']} -c android.intent.category.{category} --pct-syskeys 0 1")
            if "No activities found" not in out:
                _keep_in_front(tv)
                return {}
        raise TVError("That app is not installed on this TV. Choose another app in your TV settings.")
    r = await _android(tv)
    if command in ("power", "power_on", "power_off"):
        async with _lock("power:" + tv["host"]):
            on = bool(r.is_on)
            just = time.time() - _power_sent.get(tv["host"], 0) < 8       # the TV may not report the last press yet
            if command == "power" or ((command == "power_on") != on and not just):
                r.send_key_command("POWER")
                _power_sent[tv["host"]] = time.time()
        return {"was_on": on}
    if command == "open_app":
        link = APP_LINKS.get(tv["app"])
        if link:
            r.send_launch_app_command(link)
        else:
            # No link of its own: open its Play Store page, where the highlighted button is "Open", and press OK.
            r.send_launch_app_command(f"https://play.google.com/store/apps/details?id={tv['app']}")
            await asyncio.sleep(3.5)
            r.send_key_command("DPAD_CENTER")
        return {}
    r.send_key_command(ANDROID_KEYS[command])
    return {}


# ---------------------------------------------------------------- Android TV network debugging (optional, per TV)
def _adb_signer():
    from adb_shell.auth.keygen import keygen
    from adb_shell.auth.sign_pythonrsa import PythonRSASigner
    folder = config.DATA_DIR / "tv"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "adbkey"
    if not path.exists():
        keygen(str(path))
    return PythonRSASigner(pub=(folder / "adbkey.pub").read_text(), priv=path.read_text())


async def _adb_shell(host, command, approve_seconds=8):
    """Run one command on the TV over network debugging and return what it printed."""
    from adb_shell.adb_device_async import AdbDeviceTcpAsync
    dev = AdbDeviceTcpAsync(host, 5555, default_transport_timeout_s=6)
    try:
        signer = await asyncio.to_thread(_adb_signer)
        await dev.connect(rsa_keys=[signer], auth_timeout_s=approve_seconds)
        return str(await dev.shell(command, read_timeout_s=12) or "")
    except Exception as e:
        name = type(e).__name__
        if "Auth" in name or "Timeout" in name:
            raise TVError("The TV did not allow debugging. Look for the Allow debugging prompt on the TV, tick Always allow and press OK.")
        raise TVError("Network debugging did not answer. Check that it is switched on in the TV's Developer options.")
    finally:
        try:
            await dev.close()
        except Exception:
            pass


async def _adb_run(tv, command):
    """A command for a saved TV. It only runs if the device at that address is still the one that was approved."""
    serial = json.loads(tv["creds"] or "{}").get("adb")
    if not serial or not re.fullmatch(r"[A-Za-z0-9]+", str(serial)):
        raise TVError("Network debugging is not set up for this TV")
    out = await _adb_shell(tv["host"], f'if [ "$(getprop ro.serialno)" = "{serial}" ]; then {command}; else echo SWIFTRECS-WRONG-DEVICE; fi')
    if "SWIFTRECS-WRONG-DEVICE" in out:
        raise TVError("A different device now has this TV's address. Update the TV's address in your TV settings.")
    return out


async def _android_state(tv):
    r = await _android(tv)
    vol = r.volume_info or {}
    level = round(100 * vol["level"] / vol["max"]) if vol.get("max") else None
    on = bool(r.is_on)
    if json.loads(tv["creds"] or "{}").get("adb"):
        # The remote connection's idea of on/off lags and can be wrong either way; the TV's own answer is not.
        try:
            power = await _adb_run(tv, "dumpsys power | grep mWakefulness=")
            if "mWakefulness=" in power:
                on = "Awake" in power
        except Exception:
            pass
    return {"on": on, "app": r.current_app or "", "volume": level, "muted": bool(vol.get("muted"))}


# ---------------------------------------------------------------- Apple TV driver
async def _apple_conf(host):
    import pyatv
    found = await pyatv.scan(asyncio.get_running_loop(), hosts=[host], timeout=5)
    if not found:
        raise TVError("No Apple TV answered at that address. Check that it is on and on the same network.")
    return found[0]


_listeners = {}   # pyatv keeps only a weak reference to a listener, so they are held here


class _Dropped:
    """Forgets an Apple TV connection when it closes, so the next command opens a fresh one."""

    def __init__(self, host):
        self.host, self.atv = host, None

    def _forget(self):
        if _live.get(("appletv", self.host)) is self.atv:      # not a newer connection that replaced this one
            _live.pop(("appletv", self.host), None)

    def connection_lost(self, exception):
        self._forget()

    def connection_closed(self):
        self._forget()


async def _apple(tv):
    import pyatv
    from pyatv.const import Protocol
    host = tv["host"]
    async with _lock(("appletv", host)):
        atv = _live.get(("appletv", host))
        if atv:
            return atv
        creds = json.loads(tv["creds"] or "{}")
        try:
            conf = await _apple_conf(host)
            if creds.get("companion"):
                conf.set_credentials(Protocol.Companion, creds["companion"])
            if creds.get("airplay"):
                conf.set_credentials(Protocol.AirPlay, creds["airplay"])
            atv = await asyncio.wait_for(pyatv.connect(conf, asyncio.get_running_loop()), CONNECT_SECONDS + 4)
        except TVError:
            raise
        except Exception as e:
            raise TVError(f"Could not connect to the Apple TV ({type(e).__name__}). If this keeps happening, remove it and connect it again.")
        listener = _listeners[host] = _Dropped(host)
        listener.atv = atv
        atv.listener = listener
        _live[("appletv", host)] = atv
        return atv


async def _apple_do(tv, command):
    from pyatv.const import PowerState
    atv = await _apple(tv)
    if command in ("power", "power_on", "power_off"):
        on = atv.power.power_state == PowerState.On
        if command == "power":
            command = "power_off" if on else "power_on"
        if command == "power_on" and not on:
            await atv.power.turn_on()
        if command == "power_off" and on:
            await atv.power.turn_off()
        return {"was_on": on}
    if command == "restart_app":
        if not tv["app"]:
            raise TVError("No app is chosen for this TV yet")
        from pyatv.const import InputAction
        await atv.apps.launch_app(tv["app"])                    # bring it to the front, so it is the one closed
        await asyncio.sleep(1)
        await atv.remote_control.home(InputAction.DoubleTap)    # the app switcher, with that app in the middle
        await asyncio.sleep(0.8)
        await atv.remote_control.up()                           # up twice, quickly, flicks the app away
        await asyncio.sleep(0.15)
        await atv.remote_control.up()
        await asyncio.sleep(0.7)
        await atv.remote_control.home()                         # leave the switcher
        await asyncio.sleep(0.5)
        await atv.apps.launch_app(tv["app"])
        return {}
    if command == "open_app":
        if not tv["app"]:
            raise TVError("No app is chosen for this TV yet")
        await atv.apps.launch_app(tv["app"])
        return {}
    if command == "mute":
        raise TVError("An Apple TV has no mute button")
    if command in ("volume_up", "volume_down"):
        await getattr(atv.audio, command)()
    else:
        await getattr(atv.remote_control, APPLE_KEYS[command])()
    return {}


async def _apple_state(tv):
    from pyatv.const import PowerState
    atv = await _apple(tv)
    level = None
    try:
        level = round(atv.audio.volume)
    except Exception:
        pass
    return {"on": atv.power.power_state == PowerState.On, "app": "", "volume": level, "muted": False}


# ---------------------------------------------------------------- one interface over both drivers
async def _samsung_do(tv, command):
    creds = json.loads(tv["creds"] or "{}")
    token = creds.get("token")
    try:
        return await tv_samsung.do(tv["host"], creds, tv["app"], command)
    except tv_samsung.SamsungError as e:
        raise TVError(str(e))
    finally:
        if creds.get("token") != token:        # the TV handed out a new token: keep it for next time
            db.run("UPDATE tvs SET creds=? WHERE id=?", (json.dumps(creds), tv["id"]))


async def _samsung_state(tv):
    try:
        return await tv_samsung.state(tv["host"], json.loads(tv["creds"] or "{}"))
    except tv_samsung.SamsungError as e:
        raise TVError(str(e))


DO = {"androidtv": lambda tv, c: _android_do(tv, c), "appletv": lambda tv, c: _apple_do(tv, c), "samsungtv": _samsung_do}
STATE = {"androidtv": lambda tv: _android_state(tv), "appletv": lambda tv: _apple_state(tv), "samsungtv": _samsung_state}


async def tv_do(tv, command):
    """Send one command to a TV. A dropped connection is retried once with a fresh one."""
    for attempt in (0, 1):
        try:
            return await DO[tv["kind"]](tv, command)
        except TVError:
            raise
        except Exception as e:
            _drop(tv)
            if attempt:
                raise TVError(f"The TV did not take the command ({type(e).__name__})")


async def tv_state(tv):
    try:
        return await asyncio.wait_for(STATE[tv["kind"]](tv), CONNECT_SECONDS + 16)
    except TVError:
        raise
    except Exception as e:
        _drop(tv)
        raise TVError(f"The TV did not answer ({type(e).__name__})")


def _drop(tv):
    conn = _live.pop((tv["kind"], tv["host"]), None)
    try:
        if conn is not None and tv["kind"] == "androidtv":
            conn.disconnect()
        elif conn is not None and tv["kind"] == "appletv":
            conn.close()
    except Exception:
        pass


def _wake_packet(mac):
    """Wake-on-LAN, as a second chance for a TV that is too deeply asleep to answer. Works only where the network
    lets a broadcast through (host networking); harmless otherwise."""
    try:
        data = b"\xff" * 6 + bytes.fromhex(mac.replace(":", "").replace("-", "")) * 16
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.sendto(data, ("255.255.255.255", 9))
    except (OSError, ValueError):
        pass


# ---------------------------------------------------------------- pairing
_pairing = {}     # pair id -> what is in progress; dropped after ten minutes


def _prune(store, seconds):
    for key in [k for k, v in store.items() if time.time() - v["ts"] > seconds]:
        store.pop(key, None)


async def _close_pairing(p):
    try:
        if p["kind"] == "androidtv":
            p["remote"].disconnect()
        else:
            await p["handler"].close()
    except Exception:
        pass


async def _abandon(user_id=None, host=None):
    """Close pairings that were started and never finished. A TV left waiting for its code stops answering anyone
    else (an Android TV drops off the network list until then), so these must not be left open."""
    for pid, p in list(_pairing.items()):
        if (user_id and p["user"] == user_id) or (host and p["host"] == host):
            _pairing.pop(pid, None)
            await _close_pairing(p)
            _found["ts"] = 0.0         # look again next time: that TV can answer once more


# ---------------------------------------------------------------- finding TVs on the home network
_found = {"ts": 0.0, "tvs": []}
_find_lock = asyncio.Lock()


def _home_networks():
    """The /24 networks worth searching: the one Remux is on, the ones devices have reached Remux from, and this
    machine's own. Inside a container the last is a private Docker network, which is harmless to search and empty."""
    hosts = []
    try:
        from urllib.parse import urlparse
        hosts.append(urlparse(settings.get("remux_url")).hostname or "")
    except ValueError:
        pass
    try:
        import ifaddr
        hosts += [ip.ip for a in ifaddr.get_adapters() for ip in a.ips if isinstance(ip.ip, str)]
    except Exception:
        pass
    nets = []
    for text in hosts:
        try:
            ip = ipaddress.ip_address(text)
        except ValueError:
            continue
        if ip.version == 4 and ip.is_private and not ip.is_loopback and not ip.is_link_local:
            net = ipaddress.ip_network(f"{ip}/24", strict=False)
            if net not in nets:
                nets.append(net)
    return nets[:4]


async def _probe_android(host, gate):
    """An Android TV answers on its pairing port and tells us its name without being paired."""
    async with gate:
        try:
            _, writer = await asyncio.wait_for(asyncio.open_connection(host, 6467), 1.2)
            writer.close()
        except (OSError, asyncio.TimeoutError):
            return None
    try:
        name, _ = await asyncio.wait_for(_android_new(host).async_get_name_and_mac(), 5)
    except Exception:
        return None
    return {"kind": "androidtv", "host": host, "name": name or "Android TV"}


async def _find_apple(hosts):
    import pyatv
    loop, out = asyncio.get_running_loop(), {}
    # Ask the whole network at once (works when the server shares the home network), and each address directly
    # (works from inside a container, where a network-wide question does not get out).
    for kwargs in ({}, {"hosts": hosts}):
        try:
            for conf in await pyatv.scan(loop, timeout=4, **kwargs):
                info = conf.device_info
                is_tv = "tv" in str(info.model).lower() or "tvos" in str(info.operating_system).lower()
                if is_tv:      # not HomePods, Macs or AirPlay speakers
                    out[str(conf.address)] = {"kind": "appletv", "host": str(conf.address), "name": conf.name or "Apple TV"}
        except Exception:
            pass
    return list(out.values())


@router.get("/api/tv/discover")
async def tv_discover(me=Depends(extras.current)):
    """Look for Android TVs and Apple TVs on the home network. Results are kept for half a minute."""
    await _abandon(user_id=me["user_id"])      # back on the first step: any pairing this person began is over
    async with _find_lock:
        if time.time() - _found["ts"] > 30:
            try:
                extra = {_ip_of(s) for s in await remux.sessions(settings.get("remux_api_key"))}
            except remux.RemuxError:
                extra = set()
            nets = _home_networks()
            hosts = [str(h) for net in nets for h in net.hosts()]
            hosts += [h for h in extra if h and h not in hosts and ipaddress.ip_address(h).is_private]
            await _android_new("0.0.0.0").async_generate_cert_if_missing()   # an Android TV only answers a client that has one
            gate = asyncio.Semaphore(128)
            async def samsung(h):
                if "samsungtv" not in OFFERED:
                    return None
                async with gate:
                    found = await tv_samsung.probe(h)
                return {"kind": "samsungtv", "host": h, "name": found.get("name") or "Samsung TV"} if found else None

            android, apple, sam = await asyncio.gather(
                asyncio.gather(*[_probe_android(h, gate) for h in hosts]), _find_apple(hosts),
                asyncio.gather(*[samsung(h) for h in hosts]))
            tvs = {t["host"]: t for t in [a for a in android if a] + apple + [x for x in sam if x]}
            _found.update(ts=time.time(), tvs=sorted(tvs.values(), key=lambda t: t["name"].lower()))
    mine = {r["host"] for r in my_tvs(me)}
    return {"tvs": [{**t, "connected": t["host"] in mine} for t in _found["tvs"]]}


async def _apple_pair_next(p):
    """Begin pairing the next protocol an Apple TV still needs; it then shows a code."""
    import pyatv
    handler = await pyatv.pair(p["conf"], p["todo"][0], asyncio.get_running_loop(), name="SwiftRecs")
    await asyncio.wait_for(handler.begin(), CONNECT_SECONDS)
    p["handler"] = handler


@router.post("/api/tv/pair/start")
async def pair_start(body: dict = Body(...), me=Depends(extras.current)):
    """Step 1: reach the TV and make it show a code. `shared` (admins only) pairs it for sharing."""
    kind = str(body.get("kind") or "")
    if kind not in OFFERED:
        raise HTTPException(400, "Choose Android TV or Apple TV")
    host = _host(body.get("host"))
    shared = extras.as_bool(body.get("shared", False), "shared")
    if shared and not me["app_admin"]:
        raise HTTPException(403, "Only an admin can connect a shared TV")
    if db.one("SELECT 1 FROM tvs WHERE host=? AND owner=?", (host, "" if shared else me["user_id"])):
        raise HTTPException(409, "That TV is already connected")
    for old in [v for v in _pairing.values() if time.time() - v["ts"] > 600]:
        await _close_pairing(old)
    _prune(_pairing, 600)
    await _abandon(user_id=me["user_id"])
    await _abandon(host=host)
    p = {"kind": kind, "host": host, "user": me["user_id"], "shared": shared, "ts": time.time(), "found": "", "mac": ""}
    try:
        if kind == "samsungtv":
            try:
                found = await tv_samsung.probe(host, timeout=4)
                if not found:
                    raise TVError("No Samsung TV answered at that address. Switch the TV on and check the address.")
                p["found"] = found.get("name") or ""
                p["creds"] = await tv_samsung.pair(host)       # waits while the person presses Allow on the TV
            except tv_samsung.SamsungError as e:
                raise TVError(str(e))
        elif kind == "androidtv":
            from androidtvremote2 import CannotConnect, ConnectionClosed
            r = _android_new(host)
            await r.async_generate_cert_if_missing()
            try:
                p["found"], p["mac"] = await asyncio.wait_for(r.async_get_name_and_mac(), CONNECT_SECONDS)
                await asyncio.wait_for(r.async_start_pairing(), CONNECT_SECONDS)
            except (CannotConnect, ConnectionClosed, asyncio.TimeoutError, OSError):
                raise TVError("No Android TV answered at that address. Switch the TV on and check the address.")
            p["remote"] = r
        else:
            import pyatv
            from pyatv.const import Protocol
            conf = await _apple_conf(host)
            p["found"] = conf.name or ""
            # An Apple TV is paired twice: "Companion" gives power and apps, "AirPlay" gives the remote keys.
            p["conf"] = conf
            p["identifier"] = conf.identifier or ""
            p["todo"] = [pr for pr in (Protocol.Companion, Protocol.AirPlay) if conf.get_service(pr)
                         and conf.get_service(pr).pairing.name in ("Mandatory", "Optional")]
            if Protocol.Companion not in p["todo"]:
                raise TVError("This Apple TV does not allow control. On it, open Settings, AirPlay and HomeKit, and set "
                              "Allow Access to Anyone on the Same Network.")
            await _apple_pair_next(p)
    except TVError as e:
        raise HTTPException(502, str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"Could not start pairing ({type(e).__name__}). Check that the TV is on.")
    pid = secrets.token_urlsafe(12)
    _pairing[pid] = p
    return {"pair": pid, "found": p["found"], "kind": kind, "code": kind != "samsungtv",
            "hint": {"androidtv": "Type the code now showing on the TV.",
                     "appletv": "Type the 4-digit code now showing on the Apple TV.",
                     "samsungtv": "The TV allowed SwiftRecs. Give it a name to finish."}[kind]}


@router.post("/api/tv/pair/finish")
async def pair_finish(body: dict = Body(...), me=Depends(extras.current)):
    """Step 2: the code from the TV screen. An Apple TV asks for two codes in a row: the first answer comes back with
    `more: true` and a new hint, and the same call is made again with the second code. Then the TV is saved."""
    p = _pairing.get(str(body.get("pair") or ""))
    if not p or p["user"] != me["user_id"]:
        raise HTTPException(404, "That pairing has expired. Start again.")
    code = "".join(str(body.get("code") or "").split())
    if p["kind"] != "samsungtv" and (not code or len(code) > 12):
        raise HTTPException(400, "Enter the code shown on the TV")
    creds = {"mac": p["mac"]}
    try:
        if p["kind"] == "samsungtv":
            creds = dict(p["creds"])
        elif p["kind"] == "androidtv":
            from androidtvremote2 import ConnectionClosed, InvalidAuth
            try:
                await asyncio.wait_for(p["remote"].async_finish_pairing(code), CONNECT_SECONDS)
            except InvalidAuth:
                raise HTTPException(400, "That code was not accepted. Check it and try again.")
            except (ConnectionClosed, asyncio.TimeoutError, OSError):
                _pairing.pop(str(body.get("pair")), None)
                raise HTTPException(502, "The TV closed the pairing screen. Start again.")
        else:
            if not code.isdigit():
                raise HTTPException(400, "The Apple TV code is 4 digits")
            protocol = p["todo"][0]
            p["handler"].pin(int(code))
            try:
                await asyncio.wait_for(p["handler"].finish(), CONNECT_SECONDS)
                paired = p["handler"].has_paired
            except Exception as e:
                import traceback
                print(f"[tv] Apple TV {protocol.name} pairing failed: {type(e).__name__}: {e}")
                traceback.print_exc()
                paired = False
            if not paired:
                await _close_pairing(p)
                await _apple_pair_next(p)          # the Apple TV shows a fresh code after a wrong one
                raise HTTPException(400, "That code was not accepted. A new code is showing on the Apple TV: type that one.")
            p.setdefault("creds", {})[protocol.name.lower()] = p["handler"].service.credentials
            await _close_pairing(p)
            p["todo"].pop(0)
            if p["todo"]:
                try:
                    await _apple_pair_next(p)
                    p["ts"] = time.time()
                    return {"ok": True, "more": True, "hint": "One more: a second code is now showing on the Apple TV. Type that one too."}
                except Exception:
                    p["todo"].clear()      # power and apps are paired; carry on without the second step
            creds.update(p["creds"], identifier=p.get("identifier", ""))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, f"Pairing did not finish ({type(e).__name__}). Check the code and try again.")
    _pairing.pop(str(body.get("pair")), None)
    if p["kind"] == "androidtv":
        await _close_pairing(p)
    tv_id = secrets.token_hex(6)
    name = _text(body.get("name") or p["found"] or KINDS[p["kind"]], "name")
    app = _app_id(body.get("app"), required=False) or APPS[p["kind"]][0]["id"]
    db.run("INSERT INTO tvs(id, owner, name, kind, host, creds, app, created) VALUES(?,?,?,?,?,?,?,?)",
           (tv_id, "" if p["shared"] else me["user_id"], name, p["kind"], p["host"], json.dumps(creds), app, time.time()))
    # The person who paired it can use it straight away. A shared TV is offered to others by the admin.
    db.run("INSERT OR REPLACE INTO tv_access(tv_id, user_id, enabled) VALUES(?,?,1)", (tv_id, me["user_id"]))
    return {"ok": True, "more": False, "tv": _public(_tv(me, tv_id), me)}


# ---------------------------------------------------------------- managing TVs
async def _same_device(row, host):
    creds = json.loads(row["creds"] or "{}")
    try:
        if row["kind"] == "androidtv":
            r = _android_new(host)
            await r.async_generate_cert_if_missing()
            _, mac = await asyncio.wait_for(r.async_get_name_and_mac(), CONNECT_SECONDS)
            return bool(creds.get("mac")) and mac.lower() == creds["mac"].lower()
        if row["kind"] == "samsungtv":
            found = await tv_samsung.probe(host, timeout=4)
            return bool(found and creds.get("device_id")) and found.get("device_id") == creds["device_id"]
        conf = await _apple_conf(host)
        return bool(creds.get("identifier")) and conf.identifier == creds["identifier"]
    except Exception:
        return False


@router.get("/api/tv")
async def tv_list(me=Depends(caller)):
    """Every TV this person has access to, switched on or not. Each switched-on TV also lists `others`: other player
    apps open on it right now that "Play on..." can use instead."""
    rows = my_tvs(me)
    tvs = [_public(r, me) for r in rows]
    sessions = []
    if any(t["enabled"] for t in tvs):
        try:
            sessions = await _sessions()
        except HTTPException:
            sessions = []
    for row, out in zip(rows, tvs):
        if out["enabled"]:
            out["others"] = [{"session": s["Id"], "client": s.get("Client") or "", "user": s.get("UserName") or "",
                              "mine": _norm(s.get("UserId")) == _norm(me["user_id"])} for s in _other_apps(me, row, sessions)]
            # The TV's own app as Remux lists it, so "Play on..." does not show the same TV a second time as a plain
            # device. Before the TV has been learned: the chosen app on something that looks like this kind of TV.
            known = _session_of(row, sessions)
            hint = CLIENT_HINTS.get(row["app"])
            if known:
                out["own"] = [known["Id"]]
            elif hint and not db.one("SELECT 1 FROM tvs WHERE kind=? AND id<>?", (row["kind"], row["id"])):
                allowed = _allowed_users(row)
                out["own"] = [s["Id"] for s in sessions if s.get("Id") and _norm(s.get("UserId")) in allowed
                              and hint in (s.get("Client") or "").lower() and _looks_like(row, s)]
            else:
                out["own"] = []
    return {"tvs": tvs, "kinds": {k: KINDS[k] for k in OFFERED}, "apps": {k: APPS[k] for k in OFFERED}}


@router.post("/api/tv/{tv_id}/update")
async def tv_update(tv_id: str, body: dict = Body(...), me=Depends(extras.current)):
    """`enabled` is each person's own switch. `name`, `app` and `host` belong to whoever connected the TV."""
    if "enabled" in body:
        on = extras.as_bool(body["enabled"], "enabled")
        row = db.one("SELECT 1 FROM tv_access WHERE tv_id=? AND user_id=?", (tv_id, me["user_id"]))
        if not row:
            raise HTTPException(403, "You do not have access to this TV")
        db.run("UPDATE tv_access SET enabled=? WHERE tv_id=? AND user_id=?", (int(on), tv_id, me["user_id"]))
    if any(k in body for k in ("name", "app", "host")):
        row = _tv(me, tv_id, edit=True)
        name = _text(body["name"], "name") if "name" in body else row["name"]
        app = _app_id(body["app"]) if "app" in body else row["app"]
        host = _host(body["host"]) if "host" in body else row["host"]
        if host != row["host"]:
            # The new address must be the very TV that was paired, not some other device in the house.
            if not await _same_device(row, host):
                raise HTTPException(400, "The device at that address is not this TV. To use a different TV, connect it as a new one.")
            _drop(row)
        db.run("UPDATE tvs SET name=?, app=?, host=? WHERE id=?", (name, app, host, tv_id))
        if app != row["app"]:      # a different app is a different device in Remux: learn it again on the next play
            db.run("UPDATE tvs SET device_id='' WHERE id=?", (tv_id,))
    row = db.one("SELECT t.*, a.enabled FROM tvs t LEFT JOIN tv_access a ON a.tv_id=t.id AND a.user_id=? WHERE t.id=?",
                 (me["user_id"], tv_id))
    if not row:
        raise HTTPException(404, "Unknown TV")
    return {"ok": True, "tv": _public(row, me)}


@router.post("/api/tv/{tv_id}/delete")
async def tv_delete(tv_id: str, me=Depends(extras.current)):
    row = _tv(me, tv_id, edit=True)
    _drop(row)
    db.run("DELETE FROM tv_access WHERE tv_id=?", (tv_id,))
    db.run("DELETE FROM tv_last WHERE tv_id=?", (tv_id,))
    _last_written.pop(tv_id, None)
    db.run("DELETE FROM tvs WHERE id=?", (tv_id,))
    return {"ok": True}


@router.get("/api/tv/{tv_id}/apps")
async def tv_apps(tv_id: str, me=Depends(extras.current)):
    """Apps to choose from. An Apple TV can list what is installed; an Android TV cannot, so it gets the known ones."""
    row = _tv(me, tv_id, edit=True)
    apps = list(APPS[row["kind"]])
    if row["kind"] == "androidtv" and json.loads(row["creds"] or "{}").get("adb"):
        try:      # with network debugging the TV can say what is installed (ids only; known apps get their names)
            names = {a["id"]: a["name"] for a in apps}
            found = sorted(line.split(":", 1)[1].strip() for line in (await _adb_run(row, "pm list packages -3")).splitlines()
                           if line.startswith("package:"))
            found = [f for f in found if APP_ID.match(f)]
            if found:
                apps = [{"id": f, "name": names.get(f, f)} for f in sorted(found, key=lambda f: (f not in names, f))]
        except TVError:
            pass
    if row["kind"] == "samsungtv":
        try:
            apps = await tv_samsung.apps(row["host"], json.loads(row["creds"] or "{}")) or apps
        except tv_samsung.SamsungError:
            pass
    if row["kind"] == "appletv":
        try:
            atv = await _apple(row)
            apps = sorted(({"id": a.identifier, "name": a.name or a.identifier} for a in await atv.apps.app_list()),
                          key=lambda a: a["name"].lower())
        except Exception:
            pass
    return {"apps": apps, "current": row["app"]}


@router.post("/api/tv/{tv_id}/adb")
async def tv_adb(tv_id: str, body: dict = Body(...), me=Depends(extras.current)):
    """Switch network debugging on or off for an Android TV. Switching it on waits up to 45 seconds for the person
    to approve the prompt on the TV. With it on, apps are opened directly and the TV can be woken more reliably."""
    row = _tv(me, tv_id, edit=True)
    if row["kind"] != "androidtv":
        raise HTTPException(400, "Network debugging is for Android TV only")
    creds = json.loads(row["creds"] or "{}")
    if extras.as_bool(body.get("on"), "switch"):
        try:
            serial = (await _adb_shell(row["host"], "getprop ro.serialno", approve_seconds=45)).strip()
        except TVError as e:
            raise HTTPException(502, str(e))
        if not re.fullmatch(r"[A-Za-z0-9]+", serial):
            raise HTTPException(502, "The TV answered, but did not say which device it is")
        creds["adb"] = serial
    else:
        creds.pop("adb", None)
    db.run("UPDATE tvs SET creds=? WHERE id=?", (json.dumps(creds), tv_id))
    return {"ok": True, "adb": bool(creds.get("adb"))}


async def _apple_profiles(row):
    """The people set up on an Apple TV, as {id, name}. Raises HTTPException 502 when the TV cannot say."""
    if row["kind"] != "appletv":
        raise HTTPException(400, "Only an Apple TV has profiles")
    try:
        atv = await asyncio.wait_for(_apple(row), CONNECT_SECONDS + 6)
        found = await asyncio.wait_for(atv.user_accounts.account_list(), 8)
    except TVError as e:
        raise HTTPException(502, str(e))
    except Exception:
        raise HTTPException(502, "The Apple TV did not answer")
    return [{"id": str(a.identifier), "name": a.name or str(a.identifier)} for a in found if a.identifier]


def _set_apple_user(tv_id, user_id, account):
    """Store (or clear, with None) one person's Apple TV profile. Re-reads the row and changes only that entry,
    so the pairing credentials stored next to it are never lost."""
    row = db.one("SELECT creds FROM tvs WHERE id=?", (tv_id,))
    if not row:
        return
    creds = json.loads(row["creds"] or "{}")
    users = creds.get("users") or {}
    if account:
        users[user_id] = account
    elif users.pop(user_id, None) is None:
        return          # nothing stored: leave the row alone
    creds["users"] = users
    db.run("UPDATE tvs SET creds=? WHERE id=?", (json.dumps(creds), tv_id))


@router.get("/api/tv/{tv_id}/profiles")
async def tv_profiles(tv_id: str, me=Depends(extras.current)):
    """The profiles on an Apple TV, and which one is this person's (the one chosen when SwiftRecs wakes the TV)."""
    row = _tv(me, tv_id)
    profiles = await _apple_profiles(row)
    mine = (json.loads(row["creds"] or "{}").get("users") or {}).get(me["user_id"])
    return {"profiles": profiles, "mine": mine if mine in {p["id"] for p in profiles} else None}


@router.post("/api/tv/{tv_id}/profile")
async def tv_profile(tv_id: str, body: dict = Body(...), me=Depends(extras.current)):
    """Choose this person's profile on an Apple TV, or clear it (`id` null or empty) to let the TV decide."""
    row = _tv(me, tv_id)
    if row["kind"] != "appletv":
        raise HTTPException(400, "Only an Apple TV has profiles")
    want = body.get("id")
    if want is not None and not isinstance(want, str):
        raise HTTPException(400, "That profile is not on this Apple TV")
    want = (want or "").strip() or None
    if want and want not in {p["id"] for p in await _apple_profiles(row)}:
        raise HTTPException(400, "That profile is not on this Apple TV")
    _set_apple_user(tv_id, me["user_id"], want)
    return {"ok": True, "mine": want}


@router.get("/api/admin/tvs")
async def admin_tvs(me=Depends(extras.admin)):
    """Shared TVs and who may use each, plus every person, for the admin's sharing screen."""
    tvs = []
    for r in db.q("SELECT * FROM tvs WHERE owner='' ORDER BY name COLLATE NOCASE"):
        access = {a["user_id"]: bool(a["enabled"]) for a in db.q("SELECT user_id, enabled FROM tv_access WHERE tv_id=?", (r["id"],))}
        tvs.append({**_public(r), "access": [{"user_id": u, "enabled": on} for u, on in access.items()]})
    people = [{"id": u["id"], "name": u["name"]} for u in db.q("SELECT id, name FROM users ORDER BY name COLLATE NOCASE")]
    personal = db.one("SELECT COUNT(*) AS n FROM tvs WHERE owner<>''")["n"]
    return {"tvs": tvs, "people": people, "personal": personal}


@router.post("/api/admin/tv/{tv_id}/access")
async def admin_tv_access(tv_id: str, body: dict = Body(...), me=Depends(extras.admin)):
    """Set exactly who may use a shared TV. People who are added still have to switch it on themselves."""
    row = db.one("SELECT * FROM tvs WHERE id=? AND owner=''", (tv_id,))
    if not row:
        raise HTTPException(404, "Unknown shared TV")
    wanted = set(extras.as_str_list(body.get("users"), "people", 500))
    known = {u["id"] for u in db.q("SELECT id FROM users")}
    if wanted - known:
        raise HTTPException(400, "Unknown person")
    have = {a["user_id"] for a in db.q("SELECT user_id FROM tv_access WHERE tv_id=?", (tv_id,))}
    for user_id in have - wanted:
        db.run("DELETE FROM tv_access WHERE tv_id=? AND user_id=?", (tv_id, user_id))
        _set_apple_user(tv_id, user_id, None)          # their Apple TV profile choice goes with the access
    for user_id in wanted - have:
        db.run("INSERT INTO tv_access(tv_id, user_id, enabled) VALUES(?,?,0)", (tv_id, user_id))
    return {"ok": True, "users": sorted(wanted)}


# ---------------------------------------------------------------- Remux sessions
async def _sessions():
    """Everything Remux lists as recently active. Callers must filter: this includes other people's devices."""
    try:
        return [s for s in await remux.sessions(settings.get("remux_api_key")) if (s.get("Client") or "") != "SwiftRecs"]
    except remux.RemuxError as e:
        raise HTTPException(502, str(e))


def _session_of(tv, sessions):
    """The Remux session that is this TV: the device it was learned to be the first time something was played on it.
    Never matched by address here, or pointing a TV at someone's phone would hand over control of that phone."""
    if tv["device_id"]:
        same = [s for s in sessions if _norm(s.get("DeviceId") or s.get("Id")) == _norm(tv["device_id"])]
        if same:      # a device signed in again can be listed twice for a while: take the one that is alive
            return max(same, key=lambda s: (bool(s.get("SupportsRemoteControl")), str(s.get("LastActivityDate") or "")))
    return None


def _ip_of(session):
    text = str(session.get("RemoteEndPoint") or "").strip()
    if text.startswith("["):
        text = text[1:].split("]")[0]
    elif text.count(":") == 1:
        text = text.split(":")[0]
    try:
        ip = ipaddress.ip_address(text)
        return str(getattr(ip, "ipv4_mapped", None) or ip)
    except ValueError:
        return ""


# What each supported app calls itself in Remux, and how a TV of each kind names itself there. Remux often does not
# report a device's address, so these are what tell the TV's app apart from the same person's phone.
CLIENT_HINTS = {"org.jellyfin.androidtv": "android tv", "org.moonfin.androidtv": "moonfin", "org.moonfin.app": "moonfin",
                "com.fredrikburmester.streamyfin": "streamyfin", "com.jellywatch.tv": "jellywatch",
                "com.github.damontecres.wholphin": "wholphin",
                "AprZAARz4r.Jellyfin": "jellyfin",
                "MoonfinApp.moonfin": "moonfin"}
DEVICE_HINTS = {"appletv": ("apple tv", "appletv", "tvos"), "androidtv": ("tv", "shield", "chromecast", "bravia"),
                "samsungtv": ("samsung", "tizen", "tv")}


def _allowed_users(tv):
    """Who the TV's app may be signed in as: the owner of a personal TV, or anyone a shared TV is switched on for."""
    owner = _norm(tv["owner"])
    if owner:
        return {owner}
    return {_norm(r["user_id"]) for r in db.q("SELECT user_id FROM tv_access WHERE tv_id=? AND enabled=1", (tv["id"],))}


def _looks_like(tv, session):
    """Whether a Remux device's name looks like this kind of TV."""
    return any(w in (session.get("DeviceName") or "").lower() for w in DEVICE_HINTS.get(tv["kind"], ()))


def _pick(candidates, me_id=None):
    """The single candidate, or, among several, the single one signed in as the person pressing play."""
    if len(candidates) == 1:
        return candidates[0]
    own = [s for s in candidates if me_id and _norm(s.get("UserId")) == _norm(me_id)]
    return own[0] if len(own) == 1 else None


def _learn_session(tv, live, before, patient=False, me_id=None):
    """During a play request, right after the app was opened: work out which Remux device this TV is.

    Accepted only when it is unambiguous: the single device at the TV's address; else the single device that appeared
    since the app was opened; else, once `patient` (nothing new appeared, because the app was already open), the single
    device already listed that runs the chosen app and looks like this kind of TV. Where several qualify, the one signed
    in as `me_id` (the person pressing play) is taken if it is the only such one. On a personal TV the app must be
    signed in as its owner; on a shared TV it must belong to someone who has the TV switched on. A device that is
    already another TV is never taken."""
    owner = _norm(tv["owner"])
    at_address = [s for s in live if _ip_of(s) == tv["host"]]
    if len(at_address) == 1 and (not owner or _norm(at_address[0].get("UserId")) == owner):
        return at_address[0]
    allowed = _allowed_users(tv)
    taken = {_norm(r["device_id"]) for r in db.q("SELECT device_id FROM tvs WHERE id<>? AND device_id<>''", (tv["id"],))}
    mine = [s for s in live if _norm(s.get("UserId")) in allowed and _norm(s.get("DeviceId") or s.get("Id")) not in taken]
    hint = CLIENT_HINTS.get(tv["app"])
    if hint:      # a known app: it must also be on something that looks like this kind of TV, never a phone
        mine = [s for s in mine if hint in (s.get("Client") or "").lower() and _looks_like(tv, s)]
    fresh = [s for s in mine if s.get("Id") not in before]
    if fresh:
        return _pick(fresh, me_id)
    if not (patient and hint):
        return None
    return _pick(mine, me_id)


def _other_apps(me, tv, sessions):
    """Other player apps open right now on what is plausibly this same TV, that can be told to play instead of the
    chosen one. Nothing when another connected TV of the same kind exists, since the two cannot be told apart by name.
    Those signed in as `me` come first."""
    if db.one("SELECT 1 FROM tvs WHERE kind=? AND id<>?", (tv["kind"], tv["id"])):
        return []
    allowed = _allowed_users(tv)
    taken = {_norm(r["device_id"]) for r in db.q("SELECT device_id FROM tvs WHERE device_id<>''")}
    hint = CLIENT_HINTS.get(tv["app"])
    out = [s for s in sessions if s.get("Id") and s.get("SupportsRemoteControl") and (s.get("Client") or "") != "SwiftRecs"
           and _norm(s.get("DeviceId") or s.get("Id")) not in taken and _looks_like(tv, s)
           and _norm(s.get("UserId")) in allowed and not (hint and hint in (s.get("Client") or "").lower())]
    return sorted(out, key=lambda s: _norm(s.get("UserId")) != _norm(me["user_id"]))


def _playing_msg(tv, session, me):
    """The "done" message, saying whose account it plays under when the app is signed in as someone else."""
    who = session.get("UserName")
    if who and _norm(session.get("UserId")) != _norm(me["user_id"]):
        return f"Playing on {tv['name']} as {who}"
    return f"Playing on {tv['name']}"


_seen = {}        # session id -> (position, last activity, when that pair was first seen here)
_power = {}       # tv id -> (when asked, on or not): a short memory so a list of sessions does not ask over and over
STALE_SECONDS = 25


def _moving(session):
    """Whether something listed as playing really is. Remux goes on listing a title for minutes after the app was
    closed or the TV went to sleep, frozen at one position; anything not paused that has stood still for a while
    is such a leftover."""
    ps = session.get("PlayState") or {}
    if not (session.get("NowPlayingItem") or {}).get("Id") or ps.get("IsPaused"):
        _seen.pop(session.get("Id"), None)
        return True
    mark = (ps.get("PositionTicks"), session.get("LastActivityDate"))
    was = _seen.get(session.get("Id"))
    if not was or was[:2] != mark:
        _seen[session.get("Id")] = (*mark, time.time())
        return True
    return time.time() - was[2] < STALE_SECONDS


async def _tv_on(tv):
    """Whether the TV itself says it is on (remembered for a few seconds). Unknown counts as on."""
    was = _power.get(tv["id"])
    if was and time.time() - was[0] < 4:
        return was[1]
    try:
        on = (await tv_state(tv)).get("on") is not False
    except TVError:
        on = True
    _power[tv["id"]] = (time.time(), on)
    return on


def _now_playing(s):
    it, ps = s.get("NowPlayingItem") or {}, s.get("PlayState") or {}
    if not it.get("Id"):
        return None
    out = {"title": it.get("Name") or "", "series": it.get("SeriesName") or "", "season": it.get("ParentIndexNumber"),
           "episode": it.get("IndexNumber"), "position": round((ps.get("PositionTicks") or 0) / 1e7),
           "duration": round((it.get("RunTimeTicks") or 0) / 1e7), "paused": bool(ps.get("IsPaused")),
           "muted": bool(ps.get("IsMuted")), "volume": ps.get("VolumeLevel"), "type": None, "id": None, "poster": None}
    # Which TMDB title this is, when SwiftRecs has met the item before (lets the page show its poster and link).
    for ext in (f"remux:{it['Id']}", f"remux-ep:{it['Id']}", f"remux:{it.get('SeriesId')}"):
        row = db.one("SELECT media_type, tmdb_id FROM idmap WHERE ext=?", (ext,))
        if row:
            out["type"], out["id"] = row["media_type"], row["tmdb_id"]
            break
    else:
        tmdb_id = (it.get("ProviderIds") or {}).get("Tmdb")
        if tmdb_id and str(tmdb_id).isdigit() and it.get("Type") == "Movie":
            out["type"], out["id"] = "movie", int(tmdb_id)
    return out


_last_written = {}   # TV id -> (item id, position) last stored, so polling does not write on every call


def _remember(tv, session, np=None):
    """Keep what this TV is playing, for "Reopen stream". Written when the title changes or the position has moved
    15 seconds or more since the last write; titles SwiftRecs cannot tie to TMDB are not kept."""
    np = np or _now_playing(session)
    if not np or not np.get("type") or not np.get("id"):
        return
    item_id = str((session.get("NowPlayingItem") or {}).get("Id") or "")
    was = _last_written.get(tv["id"])
    if was and was[0] == item_id and abs(np["position"] - was[1]) < 15:
        return
    if np["position"] < 15:       # apps often say 0:00 for a moment after a resume: keep the real position
        kept = db.one("SELECT item_id, position FROM tv_last WHERE tv_id=?", (tv["id"],))
        if kept and kept["item_id"] == item_id and (kept["position"] or 0) > 60:
            return
    is_episode = np["type"] == "tv" and np["season"] is not None and np["episode"] is not None
    db.run("INSERT OR REPLACE INTO tv_last(tv_id, media_type, tmdb_id, item_id, title, series, season, episode, position, "
           "duration, ts) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
           (tv["id"], np["type"], int(np["id"]), item_id, np["title"], np["series"] if is_episode else "",
            np["season"] if is_episode else None, np["episode"] if is_episode else None, np["position"], np["duration"],
            time.time()))
    _last_written[tv["id"]] = (item_id, np["position"])


def _last(tv_id):
    """The stored last stream of a TV, as shown to the page (without the Remux item id), or None."""
    row = db.one("SELECT * FROM tv_last WHERE tv_id=?", (tv_id,))
    if not row:
        return None
    return {"title": row["title"], "series": row["series"], "season": row["season"], "episode": row["episode"],
            "type": row["media_type"], "id": row["tmdb_id"], "position": round(row["position"] or 0),
            "duration": round(row["duration"] or 0), "at": row["ts"]}


def _resume_from(position, duration):
    """Where reopening starts: a little before where it stopped, or from the start when it had barely begun or
    was all but finished."""
    if position < 15 or (duration and position >= duration * 0.97):
        return None
    return max(0, position - 10)


async def _poster(np):
    if np and np.get("id"):
        try:
            np["poster"] = tmdb.compact(await tmdb.details(np["type"], np["id"]), np["type"]).get("poster")
        except Exception:
            pass
    return np


async def _session_command(session, command, value=None):
    """Pass a playback command to the app through Remux. The server key is used because on a shared TV the app may be
    signed in as someone else. Returns False when Remux cannot do this command."""
    sid, key = session.get("Id"), settings.get("remux_api_key")
    np = _now_playing(session)
    if command in SKIP_SECONDS and np:
        command, value = "seek", max(0, np["position"] + SKIP_SECONDS[command])
    if command == "seek":
        if not np:
            return False
        ticks = int(max(0, min(float(value), max(0, np["duration"] - 2) or float(value))) * 1e7)
        status, _ = await remux.call("POST", f"/Sessions/{sid}/Playing/Seek", key, params={"seekPositionTicks": ticks})
    elif command in REMUX_PLAYSTATE:
        status, _ = await remux.call("POST", f"/Sessions/{sid}/Playing/{REMUX_PLAYSTATE[command]}", key)
    elif command in REMUX_GENERAL:
        status, _ = await remux.call("POST", f"/Sessions/{sid}/Command/{REMUX_GENERAL[command]}", key)
    else:
        return False
    return status in (200, 204)


# ---------------------------------------------------------------- state and commands
TV_KEYS_FIRST = ("play_pause", "play", "pause", "stop")
_checks = set()       # background checks in flight (kept so they are not garbage collected)


async def _playback(tv, session, command, value=None):
    """A playback command for something playing on a connected TV. Returns "tv", "remux" or None (nothing took it).

    Remux says OK to every command, even when the app on the TV has stopped listening (which apps do after a
    restart), so for a TV the command also goes to the TV itself as a key press, which any player app obeys.
    Play/pause is a toggle and so goes one way only; play, pause and stop are safe to send both ways."""
    if command in TV_KEYS_FIRST:
        try:
            await tv_do(tv, command)
        except TVError:
            return "remux" if await _session_command(session, command, value) else None
        if command != "play_pause":
            await _session_command(session, command, value)
        return "tv"
    np = _now_playing(session)
    if not await _session_command(session, command, value):
        return None
    if command in SKIP_SECONDS and np:
        # A skip is exact through Remux. If the app did not move, press the TV's own skip key instead.
        async def check(start=np["position"], want=SKIP_SECONDS[command]):
            await asyncio.sleep(2.5)
            try:
                now = _now_playing(next((x for x in await _sessions() if x.get("Id") == session.get("Id")), {}) or {})
                moved = (now or {}).get("position", start) - start
                if not now or (moved < want / 2 if want > 0 else moved > want / 2):
                    await tv_do(tv, command)
            except Exception:
                pass
        task = asyncio.create_task(check())
        _checks.add(task)
        task.add_done_callback(_checks.discard)
    return "remux"


async def _state(tv, sessions=None):
    """One flat description of a TV: is it on, and what is it playing. Shaped so Home Assistant can read it directly."""
    out = {"id": tv["id"], "name": tv["name"], "kind": tv["kind"], "available": True, "on": None, "state": "unavailable",
           "app": "", "volume": None, "muted": False, "title": "", "series": "", "season": None, "episode": None,
           "position": 0, "duration": 0, "poster": None, "session": None}
    try:
        out.update(await tv_state(tv))
    except TVError as e:
        out.update(available=False, error=str(e))
    if sessions is None:
        try:
            sessions = await _sessions()
        except HTTPException:
            sessions = []
    s = _session_of(tv, sessions)
    np = await _poster(_now_playing(s)) if s and _moving(s) else None
    if np and out["on"] is not False:
        out.update({k: np[k] for k in ("title", "series", "season", "episode", "position", "duration", "poster")})
        out.update(type=np["type"], tmdb_id=np["id"], session=s.get("Id"), state="paused" if np["paused"] else "playing")
        if out["volume"] is None:
            out["volume"] = np["volume"]
        _remember(tv, s, np)
    elif out["available"]:
        out["state"] = "idle" if out["on"] else "off"
    # What was last playing here, for "Reopen stream": only while nothing is playing.
    out["last"] = None if out["state"] in ("playing", "paused") else _last(tv["id"])
    return out


@router.get("/api/tv/{tv_id}/state")
async def tv_state_route(tv_id: str, me=Depends(caller)):
    return await _state(_tv(me, tv_id))


@router.get("/api/tv/states")
async def tv_states(me=Depends(caller)):
    """State of every TV this person has switched on, in one call."""
    rows = my_tvs(me, only_enabled=True)
    try:
        sessions = await _sessions() if rows else []
    except HTTPException:
        sessions = []
    return {"tvs": list(await asyncio.gather(*[_state(r, sessions) for r in rows]))}


@router.post("/api/tv/{tv_id}/command")
async def tv_command(tv_id: str, body: dict = Body(...), me=Depends(caller)):
    """Body: `command` (one of COMMANDS) and, for `seek`, `value` in seconds."""
    tv = _tv(me, tv_id)
    command = str(body.get("command") or "")
    if command not in COMMANDS:
        raise HTTPException(400, "Unknown command. Use one of: " + ", ".join(COMMANDS))
    value = extras.as_int(body.get("value"), "position", 0, 86400 * 2) if command == "seek" else None
    # Playback commands go to the app through Remux when it is playing (exact, and seek only works this way);
    # everything else, and anything Remux cannot do, is a key press on the TV itself.
    if command in REMUX_PLAYSTATE or command in SKIP_SECONDS or command == "seek":
        s = _session_of(tv, await _sessions())
        if s and s.get("NowPlayingItem"):
            via = await _playback(tv, s, command, value)
            if via:
                return {"ok": True, "via": via}
        if command == "seek":
            raise HTTPException(409, "Nothing is playing on this TV to seek in")
    try:
        await tv_do(tv, command)
    except TVError as e:
        raise HTTPException(502, str(e))
    return {"ok": True, "via": "tv"}


# ---------------------------------------------------------------- one-tap play
_jobs = {}        # job id -> progress of a "play on this TV" request, polled by the page
STAGES = {"finding": "Finding the title", "waking": "Switching the TV on", "opening": "Opening the app",
          "waiting": "Waiting for the app", "starting": "Starting playback", "done": "Playing", "failed": "Could not play"}


async def _apple_user(tv, me_id, only_chosen=False):
    """An Apple TV with several people set up asks "who is watching" when it wakes, and nothing opens until someone
    answers. Choose for it: the profile this person picked for this TV, or the only one there is. Best effort."""
    try:
        want = (json.loads(tv["creds"] or "{}").get("users") or {}).get(me_id)
        if only_chosen and not want:      # already awake and this person never picked a profile: leave it be
            return False
        atv = await _apple(tv)
        ids = [a.identifier for a in await asyncio.wait_for(atv.user_accounts.account_list(), 6)]
        if want not in ids:
            want = ids[0] if len(ids) == 1 else None
        if want:
            await asyncio.wait_for(atv.user_accounts.switch_account(want), 6)
            return True
    except Exception:
        pass
    return False


async def _remember_after_play(tv, session_id):
    """Once a play has started, store it as this TV's last stream (best effort: Remux may not list it yet)."""
    try:
        s = next((s for s in await _sessions() if s.get("Id") == session_id), None)
        if s:
            _remember(tv, s)
    except Exception:
        pass


async def _play_job(job, me, tv, mt, tid, item=None, start=None, other=None, restart=False):
    """Play a title on a TV. `item` is a Remux item id this server stored itself (the exact episode "Reopen stream"
    puts back); without it the title is looked up from `mt`/`tid`. `start` is where to start, in seconds. `other` is
    a session from _other_apps: another app already open on the TV, played on directly (no waking, nothing learned)."""
    from . import main
    began, steps = time.time(), []
    def stage(name, message=""):
        job.update(stage=name, label=STAGES[name], message=message, ts=time.time())
        steps.append(f"{name} {time.time() - began:.1f}s")
        if name in ("done", "failed"):        # where the time went, for when a play feels slow
            print(f"[tv] play on {tv['kind']}: " + " > ".join(steps) + ("" if name == "done" else f" ({message})"), flush=True)
    def said(result, session):
        msg = _playing_msg(tv, session, me)
        if result.get("other"):
            msg += ". Remux lists a different title than the one you chose; if it is the wrong one, press play again"
        return msg

    try:
        stage("finding")
        if item or mt is None:
            play_id = item
        else:
            item_id = await main._resolve(me, mt, tid)
            play_id = await main._play_id(me, mt, tid, item_id)
        key = settings.get("remux_api_key")      # works whoever the app on the TV is signed in as

        async def resume(session):
            """Where to start when no position was asked for: where this person stopped, else where the account
            the TV's app is signed in to stopped."""
            for user_id in dict.fromkeys([me["user_id"], session.get("UserId")]):
                if user_id:
                    at = await remux.resume_seconds(key, user_id, play_id)
                    if at:
                        return at
            return None

        if other:
            start = start if start is not None or item else await resume(other)
            stage("starting")
            result = await remux.play_on(key, other["Id"], play_id, start_seconds=start)
            if result["confirmed"]:
                return stage("done", said(result, other))
            app = other.get("Client") or "That app"
            return stage("failed", f"Remux refused the play command for {app}." if not result["sent"] else
                         f"The play command was sent, but {app} did not start playing. Start it on the TV, or use "
                         f"{tv['name']} itself.")
        listed = await _sessions()
        before = {s.get("Id") for s in listed}
        seen_at = {s.get("Id"): s.get("LastActivityDate") for s in listed}
        # Already on with the app running: skip the wake and the app launch and start the title straight away.
        ready = _session_of(tv, [s for s in listed if s.get("SupportsRemoteControl")])
        async def press_ok():
            """Apps with several profiles open on a "who is watching" screen and sign in to nothing until one is
            picked. Press OK to take the highlighted profile, which is the one used last."""
            try:
                await tv_do(tv, "select")
            except TVError:
                pass

        def signed_in(live, known=None):
            """Whether the TV's app has shown a sign of life in Remux since this play began: a device that looks
            like it has appeared or reported in. It is then past any "who is watching" screen and on its own pages,
            where a blind OK would open whatever title happens to be highlighted (the first one on its home page)."""
            hint = CLIENT_HINTS.get(tv["app"])
            ids = {_norm(tv["device_id"]), _norm((known or {}).get("DeviceId") or (known or {}).get("Id"))} - {""}
            for s in live:
                # An Apple TV's app is listed under the room's name, so there the app's own name has to do.
                named = hint and hint in (s.get("Client") or "").lower() and (tv["kind"] == "appletv" or _looks_like(tv, s))
                if _norm(s.get("DeviceId") or s.get("Id")) not in ids and not named:
                    continue
                # An Apple TV picks its own profile (see _apple_user), so an app listed there at all is signed in.
                if tv["kind"] == "appletv" or s.get("Id") not in before or seen_at.get(s.get("Id")) != s.get("LastActivityDate"):
                    return True
            return False

        picker = tv["app"] in PROFILE_APPS
        direct = tv["app"] in INTENT_PLAY and play_id and await _app_alive(tv) is not None
        if ready and not restart and not direct and (not picker or (ready.get("NowPlayingItem") and _moving(ready))):
            try:
                on = (await tv_state(tv)).get("on")
            except TVError:
                on = False
            if on:
                stage("starting")
                if start is None and not item:
                    start = await resume(ready)
                result = await remux.play_on(key, ready["Id"], play_id, start_seconds=start, wait=7)
                if result["confirmed"]:
                    if not item:          # a reopen already has its record; Remux may still say 0:00 here
                        await _remember_after_play(tv, ready["Id"])
                    return stage("done", said(result, ready))
        # Only wake a TV that is off, and only say "Switching the TV on" when that is what is happening.
        try:
            was_on = bool((await tv_state(tv)).get("on"))
        except TVError:
            was_on = False
        if not was_on:
            stage("waking")
            try:
                was_on = (await tv_do(tv, "power_on")).get("was_on")
            except TVError:
                mac = json.loads(tv["creds"] or "{}").get("mac")
                if not mac:
                    raise
                _wake_packet(mac)          # too deeply asleep to answer: try a wake packet, then once more
                await asyncio.sleep(6)
                was_on = (await tv_do(tv, "power_on")).get("was_on")
        if not was_on:                 # it was already awake: nothing to wait for, and no "who is watching" screen
            await asyncio.sleep(4)
        if tv["kind"] == "appletv":    # when awake, only switch to a profile this person chose themselves
            await _apple_user(tv, me["user_id"], only_chosen=bool(was_on))
        if direct:
            stage("opening")
            if restart:
                await _adb_run(tv, f"am force-stop {tv['app']}")
                await asyncio.sleep(1)
            if start is None and not item:
                start = await remux.resume_seconds(key, me["user_id"], play_id)
            await _intent_play(tv, play_id, start, me["user_id"])
            stage("starting")
            at = None                # (title, position) at the last look: only a position that moves is playing
            for turn in range(40):
                await asyncio.sleep(1)
                live = await _sessions()
                session = _session_of(tv, live) or _learn_session(tv, live, before, patient=turn >= 6, me_id=me["user_id"])
                now = (session or {}).get("NowPlayingItem") or {}
                mark = (now.get("Id"), ((session or {}).get("PlayState") or {}).get("PositionTicks") or 0)
                fresh = at is not None and at[0] == mark[0] and mark[1] > at[1]      # a leftover never moves
                at = mark
                if now.get("Id") and fresh and (_norm(now["Id"]) == _norm(play_id) or turn >= 8):
                    device_id = session.get("DeviceId") or session.get("Id")
                    if device_id and device_id != tv["device_id"]:
                        db.run("UPDATE tvs SET device_id=? WHERE id=?", (device_id, tv["id"]))
                    if not item:
                        _remember(tv, session)
                    return stage("done", _playing_msg(tv, session, me))
                if turn == 12 and not now.get("Id"):
                    # Nothing started. Asking for a person the app does not know may be why: ask again without.
                    print(f"[tv] {tv['app']} did not start the title as this person; trying as its current user", flush=True)
                    await _intent_play(tv, play_id, start)
                if turn == 22 and not now.get("Id"):
                    await press_ok()             # some versions stop on the title's page with Play highlighted
            return stage("failed", f"The app on {tv['name']} was opened on this title, but it did not start playing. "
                                   "Check that the app is signed in, then press play on the TV.")
        stage("opening")
        await tv_do(tv, "restart_app" if (restart or picker) and tv["kind"] != "samsungtv" else "open_app")
        opened = time.time()
        if restart and mt is None:
            return stage("done", f"The app on {tv['name']} was closed and opened again")
        stage("waiting")
        session = None
        for turn in range(45):
            await asyncio.sleep(1)
            live = [s for s in await _sessions() if s.get("SupportsRemoteControl")]
            session = _session_of(tv, live) or _learn_session(tv, live, before, patient=turn >= 6, me_id=me["user_id"])
            # Remux keeps listing an app for a while after it was closed. A play command sent then is lost, so wait
            # until the app has shown a sign of life since it was opened here (but not for ever).
            stale = session and turn < 10 and seen_at.get(session.get("Id")) and seen_at[session["Id"]] == session.get("LastActivityDate")
            if session and not stale:
                break
            # Never when the app was already open and signed in before this began: it is on its own pages.
            if turn in (8, 14, 20) and not picker and not (ready and not restart) and not signed_in(live):
                await press_ok()
        if not session:
            if tv["app"] not in {a["id"] for a in APPS[tv["kind"]]}:
                return stage("done", f"{tv['name']} is on and the app is open. This app cannot be told what to play, "
                                     "so choose the title on the TV.")
            return stage("failed", "The app opened, but it did not show up in Remux. Check that the right app is chosen "
                                   "for this TV and that it is signed in to this server"
                                   + (" with your own account." if tv["owner"] else "."))
        device_id = session.get("DeviceId") or session.get("Id")
        if device_id and device_id != tv["device_id"]:
            db.run("UPDATE tvs SET device_id=? WHERE id=?", (device_id, tv["id"]))
        if start is None and not item:
            start = await resume(session)
        if picker:
            await asyncio.sleep(max(0, 5 - (time.time() - opened)))      # its profile screen needs a moment to appear
            await press_ok()
            await asyncio.sleep(4)
        stage("starting")
        for attempt in (0, 1):
            result = await remux.play_on(key, session["Id"], play_id, start_seconds=start)
            if result["confirmed"]:
                if not item:
                    await _remember_after_play(tv, session["Id"])
                return stage("done", said(result, session))
            if not result["sent"]:
                return stage("failed", "Remux refused the play command for this TV.")
            if not attempt and await _app_alive(tv) is False:
                print(f"[tv] {tv['app']} closed itself after the play command; opening it again", flush=True)
                await tv_do(tv, "open_app")      # it crashed: open it again and leave it longer this time
                await asyncio.sleep(13)
                continue
            if not attempt and not picker and not (ready and not restart) and not signed_in(await _sessions(), session):
                await press_ok()                 # it may be sitting on its "who is watching" screen
            await asyncio.sleep(3)               # the app may still be loading: give it one more go
        who = session.get("UserName")
        if who and _norm(session.get("UserId")) != _norm(me["user_id"]):
            return stage("failed", f"The app on {tv['name']} is signed in as {who} and did not start this title. That "
                                   "account may not have it; sign the app in as yourself or start it on the TV.")
        stage("failed", "The play command was sent, but the app did not start playing. Some apps do not accept "
                        "play commands; the TV is on and the app is open, so you can start it there.")
    except HTTPException as e:
        stage("failed", str(e.detail))
    except (TVError, remux.RemuxError) as e:
        stage("failed", str(e))
    except Exception as e:
        stage("failed", f"Something went wrong ({type(e).__name__})")


@router.post("/api/tv/{tv_id}/play")
async def tv_play(tv_id: str, body: dict = Body(...), me=Depends(caller)):
    """Wake the TV, open its app and start a title. Body: `type` and `id` (TMDB), or `title` to play the best match
    by name. Optional `session`: one of the TV's `others` from /api/tv, to play in that already open app instead.
    Optional `from_start`: true starts at the beginning instead of where the person stopped.
    Returns a `job` to poll at /api/tv/job/{job}; the work carries on in the background."""
    tv = _tv(me, tv_id)
    from_start = extras.as_bool(body.get("from_start", False), "from_start")
    if body.get("title") and not body.get("id"):
        found = await tmdb.search(_text(body["title"], "title", 120))
        if not found:
            raise HTTPException(404, "No title found with that name")
        mt, tid = found[0]["type"], found[0]["id"]
    else:
        mt, tid = extras.key_of(body)
    other = None
    if body.get("session"):
        wanted = str(body["session"])
        other = next((s for s in _other_apps(me, tv, await _sessions()) if s.get("Id") == wanted), None)
        if not other:
            raise HTTPException(409, "That app is no longer open on this TV")
    # start=0 skips the automatic resume; play_on then sends no start position, so it plays from the beginning.
    return _start_job(me, tv, mt, tid, start=0 if from_start else None, other=other)


def _start_job(me, tv, mt, tid, item=None, start=None, other=None, restart=False):
    """Start a play job in the background, or hand back the one already running on this TV."""
    _prune(_jobs, 900)
    for running_id, running in _jobs.items():      # one at a time per TV: two would fight over the power button
        if running["tv"] == tv["id"] and running["stage"] not in ("done", "failed"):
            if running["user"] == me["user_id"]:
                if running.get("what") != (mt, tid, item):
                    raise HTTPException(409, "This TV is still starting the last title. Try again in a moment.")
                return {"ok": True, "job": running_id, "type": mt, "id": tid, "already": True}
            raise HTTPException(409, "Someone else is starting something on this TV right now")
    job_id = secrets.token_urlsafe(9)
    _jobs[job_id] = job = {"user": me["user_id"], "tv": tv["id"], "what": (mt, tid, item), "stage": "finding", "label": STAGES["finding"],
                           "message": "", "ts": time.time()}
    job["task"] = asyncio.create_task(_play_job(job, me, tv, mt, tid, item, start, other, restart))
    return {"ok": True, "job": job_id, "type": mt, "id": tid}


async def _snapshot(tv):
    """If the TV is playing right now, store exactly where it is (not where it last happened to be saved)."""
    try:
        s = _session_of(tv, await _sessions())
        if s and s.get("NowPlayingItem"):
            _last_written.pop(tv["id"], None)
            _remember(tv, s)
    except HTTPException:
        pass


@router.post("/api/tv/{tv_id}/reopen")
async def tv_reopen(tv_id: str, me=Depends(caller)):
    """Put the last title seen playing on this TV back on it, a little before where it stopped. Works like /play:
    returns a `job` to poll at /api/tv/job/{job}."""
    tv = _tv(me, tv_id)
    await _snapshot(tv)      # also used to restart a stream that is still on screen but stuck
    row = db.one("SELECT * FROM tv_last WHERE tv_id=?", (tv["id"],))
    if not row:
        raise HTTPException(404, "Nothing has played on this TV yet")
    start = _resume_from(row["position"] or 0, row["duration"] or 0)
    # Put back the very Remux item that was playing on this TV (for a series, the series id alone would start
    # whichever episode is next). Only the server's own stored id is used; without one, the TMDB id is looked up.
    item = row["item_id"] or None
    out = _start_job(me, tv, row["media_type"], row["tmdb_id"], item, start)
    return {**out, "title": row["title"], "start": start}


@router.post("/api/tv/{tv_id}/restart")
async def tv_restart(tv_id: str, me=Depends(caller)):
    """Close the TV's app and open it again (for when it has stopped responding), then put what was playing back on,
    a little before where it was. Returns a `job` like /play. With nothing to put back, the app is only restarted."""
    tv = _tv(me, tv_id)
    await _snapshot(tv)
    row = db.one("SELECT * FROM tv_last WHERE tv_id=?", (tv["id"],))
    recent = row and time.time() - (row["ts"] or 0) < 6 * 3600
    if not recent:
        return {**_start_job(me, tv, None, None, restart=True), "title": None}
    start = _resume_from(row["position"] or 0, row["duration"] or 0)
    out = _start_job(me, tv, row["media_type"], row["tmdb_id"], row["item_id"] or None, start, restart=True)
    return {**out, "title": row["title"], "start": start}


@router.get("/api/tv/job/{job_id}")
async def tv_job(job_id: str, me=Depends(caller)):
    job = _jobs.get(job_id)
    if not job or job["user"] != me["user_id"]:
        raise HTTPException(404, "Unknown job")
    return {"stage": job["stage"], "label": job["label"], "message": job["message"],
            "finished": job["stage"] in ("done", "failed"), "ok": job["stage"] == "done"}


# ---------------------------------------------------------------- now playing, on any of the person's devices
def _may_control(me, session, tvs):
    """A person may control their own devices, and the device behind a TV they have switched on."""
    if _norm(session.get("UserId")) and _norm(session.get("UserId")) == _norm(me["user_id"]):
        return True
    return any(_session_of(t, [session]) for t in tvs)


@router.get("/api/nowplaying")
async def now_playing(me=Depends(caller)):
    """What this person's devices and switched-on TVs are playing right now."""
    tvs = my_tvs(me, only_enabled=True)
    out = []
    for s in await _sessions():
        np = _now_playing(s)
        if not np or not _may_control(me, s, tvs):
            continue
        if not _moving(s):
            continue
        tv = next((t for t in tvs if _session_of(t, [s])), None)
        if tv and not await _tv_on(tv):
            continue
        if tv:
            _remember(tv, s, np)
        out.append({**await _poster(np), "session": s.get("Id"), "device": (tv["name"] if tv else s.get("DeviceName")) or "",
                    "client": s.get("Client") or "", "tv": tv["id"] if tv else None})
    return {"playing": out}


@router.post("/api/nowplaying/command")
async def now_playing_command(body: dict = Body(...), me=Depends(caller)):
    """Body: `session`, `command` (play_pause, play, pause, stop, next, previous, forward, rewind, seek, volume_up,
    volume_down, mute) and, for `seek`, `value` in seconds."""
    command = str(body.get("command") or "")
    if command not in REMUX_PLAYSTATE and command not in REMUX_GENERAL and command not in SKIP_SECONDS and command != "seek":
        raise HTTPException(400, "Unknown command")
    value = extras.as_int(body.get("value"), "position", 0, 86400 * 2) if command == "seek" else None
    tvs = my_tvs(me, only_enabled=True)
    session = next((s for s in await _sessions() if s.get("Id") == str(body.get("session") or "")), None)
    if not session or not _may_control(me, session, tvs):
        raise HTTPException(403, "That device is not yours to control")
    tv = next((t for t in tvs if _session_of(t, [session])), None)
    # Volume on a connected TV is the TV's own volume, which the app cannot change: press the TV's key instead.
    if tv and command in REMUX_GENERAL:
        try:
            await tv_do(tv, command)
            return {"ok": True, "via": "tv"}
        except TVError:
            pass
    if tv:
        via = await _playback(tv, session, command, value)
        if not via:
            raise HTTPException(502, "The device did not take that command")
        return {"ok": True, "via": via}
    if not await _session_command(session, command, value):
        raise HTTPException(502, "The device did not take that command")
    return {"ok": True, "via": "remux"}


# ---------------------------------------------------------------- access tokens (for Home Assistant)
@router.get("/api/tokens")
async def tokens(me=Depends(extras.current)):
    rows = db.q("SELECT id, name, created, last_used FROM api_tokens WHERE user_id=? ORDER BY created DESC", (me["user_id"],))
    return {"tokens": [dict(r) for r in rows]}


@router.post("/api/tokens")
async def token_create(body: dict = Body(...), me=Depends(extras.current)):
    """Create a token. It is shown once, here, and cannot be read again."""
    if db.one("SELECT COUNT(*) AS n FROM api_tokens WHERE user_id=?", (me["user_id"],))["n"] >= 10:
        raise HTTPException(400, "You already have 10 tokens. Delete one first.")
    token = "swr_" + secrets.token_urlsafe(32)
    token_id = secrets.token_hex(6)
    db.run("INSERT INTO api_tokens(id, hash, user_id, name, created) VALUES(?,?,?,?,?)",
           (token_id, _hash(token), me["user_id"], _text(body.get("name") or "Home Assistant", "name"), time.time()))
    return {"ok": True, "id": token_id, "token": token}


@router.post("/api/tokens/delete")
async def token_delete(body: dict = Body(...), me=Depends(extras.current)):
    db.run("DELETE FROM api_tokens WHERE id=? AND user_id=?", (str(body.get("id") or ""), me["user_id"]))
    return {"ok": True}


async def close_all():
    """Called when the server stops."""
    for job in _jobs.values():
        if job.get("task") and not job["task"].done():
            job["task"].cancel()
    for p in list(_pairing.values()):
        await _close_pairing(p)
    for (kind, host), conn in list(_live.items()):
        _drop({"kind": kind, "host": host})
    await tv_samsung.close_all()
