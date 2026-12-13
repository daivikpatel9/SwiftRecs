"""SQLite storage. One file in DATA_DIR holds everything the app knows."""
import json
import sqlite3
import threading
import time
from contextlib import contextmanager

from . import config

_lock = threading.RLock()
# Bump this whenever the tables below change. On start-up an older database is backed up first, then upgraded.
SCHEMA_VERSION = 12
_path = config.DATA_DIR / "swiftrecs.db"
_existing = _path.exists() and _path.stat().st_size > 0
_conn = sqlite3.connect(_path, check_same_thread=False, isolation_level=None)
_found = _conn.execute("PRAGMA user_version").fetchone()[0]
if _found > SCHEMA_VERSION:
    # A newer SwiftRecs wrote this database. Refuse to touch it rather than risk damaging it.
    raise SystemExit(f"This data folder was written by a newer SwiftRecs (database version {_found}, this build understands "
                     f"{SCHEMA_VERSION}). Update the container, or restore an older backup from the data folder.")
if _existing and _found < SCHEMA_VERSION:
    _backup = config.DATA_DIR / f"swiftrecs.backup-before-v{SCHEMA_VERSION}.db"
    _dest = sqlite3.connect(_backup)
    _conn.backup(_dest)   # a consistent copy, safe even while the file is in WAL mode
    _dest.close()
    for _old in sorted(config.DATA_DIR.glob("swiftrecs.backup-before-v*.db"), key=lambda f: f.stat().st_mtime)[:-3]:
        _old.unlink()     # keep the three most recent
    print(f"[db] upgrading database from version {_found} to {SCHEMA_VERSION}; backup written to {_backup.name}")
_conn.row_factory = sqlite3.Row
_conn.execute("PRAGMA journal_mode=WAL")
_conn.execute("PRAGMA synchronous=NORMAL")
_conn.execute("PRAGMA busy_timeout=5000")

_conn.executescript("""
CREATE TABLE IF NOT EXISTS users(
  id TEXT PRIMARY KEY, name TEXT, is_admin INT DEFAULT 0,
  onboarded INT DEFAULT 0, langs TEXT DEFAULT '{}', groups TEXT DEFAULT '[]',
  sigver INT DEFAULT 0, synced_at REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS sessions(
  sid TEXT PRIMARY KEY, user_id TEXT, remux_token TEXT, created REAL);
-- One row per (user, title, kind of evidence). weight is -1..1.
CREATE TABLE IF NOT EXISTS signals(
  user_id TEXT, media_type TEXT, tmdb_id INT, source TEXT,
  weight REAL, ts REAL, detail TEXT DEFAULT '',
  PRIMARY KEY(user_id, media_type, tmdb_id, source));
CREATE INDEX IF NOT EXISTS signals_user ON signals(user_id);
-- Append-only playback log: the per-play history Remux itself does not keep.
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, kind TEXT,
  media_type TEXT, tmdb_id INT, position REAL, runtime REAL, completed INT,
  device TEXT, ts REAL, raw TEXT);
CREATE INDEX IF NOT EXISTS events_user ON events(user_id, ts);
CREATE TABLE IF NOT EXISTS tmdb_cache(key TEXT PRIMARY KEY, body TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS rec_cache(user_id TEXT PRIMARY KEY, sigver INT, body TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS user_lists(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, name TEXT, url TEXT, created REAL);
-- One row per time something was watched: the play history Remux itself does not keep.
CREATE TABLE IF NOT EXISTS plays(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, media_type TEXT, tmdb_id INT,
  season INT DEFAULT 0, episode INT DEFAULT 0, ts INT, source TEXT,
  UNIQUE(user_id, media_type, tmdb_id, season, episode, ts));
CREATE INDEX IF NOT EXISTS plays_user ON plays(user_id, media_type, tmdb_id);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS idmap(ext TEXT PRIMARY KEY, media_type TEXT, tmdb_id INT);
-- Audio languages a title is known to have (see app/audio.py). lang '' is a marker: "streams were read, conf = how many".
CREATE TABLE IF NOT EXISTS title_audio(
  media_type TEXT, tmdb_id INTEGER, lang TEXT, source TEXT, conf REAL, ts INTEGER,
  PRIMARY KEY(media_type, tmdb_id, lang, source));
-- Connected TVs (see app/tv.py). owner is a user id for a TV someone paired for themselves, or '' for one an admin
-- paired to share. creds holds what the TV handed back when it was paired; device_id is the Remux device it turned
-- out to be, learned the first time something is played on it.
CREATE TABLE IF NOT EXISTS tvs(
  id TEXT PRIMARY KEY, owner TEXT DEFAULT '', name TEXT, kind TEXT, host TEXT, creds TEXT DEFAULT '{}',
  app TEXT DEFAULT '', device_id TEXT DEFAULT '', created REAL);
-- Who may use which TV. A row means the person has access; enabled is their own switch for showing it.
CREATE TABLE IF NOT EXISTS tv_access(tv_id TEXT, user_id TEXT, enabled INT DEFAULT 0, PRIMARY KEY(tv_id, user_id));
-- The last title seen playing on each TV, so the remote can put it back after the app was left. item_id is the
-- Remux item that was playing (the exact episode); it is only ever replayed on this same TV.
CREATE TABLE IF NOT EXISTS tv_last(
  tv_id TEXT PRIMARY KEY, media_type TEXT, tmdb_id INT, item_id TEXT, title TEXT, series TEXT DEFAULT '',
  season INT, episode INT, position REAL DEFAULT 0, duration REAL DEFAULT 0, ts REAL);
-- Access tokens for other software (Home Assistant). Only a hash of each token is kept.
CREATE TABLE IF NOT EXISTS aspects(
  user_id TEXT, media_type TEXT, tmdb_id INT, aspect TEXT, value INT, ts REAL,
  PRIMARY KEY(user_id, media_type, tmdb_id, aspect));
CREATE TABLE IF NOT EXISTS api_tokens(
  id TEXT PRIMARY KEY, hash TEXT UNIQUE, user_id TEXT, name TEXT, created REAL, last_used REAL DEFAULT 0);
-- A person's private catalog link (see addon.py). No row: the link is switched off.
CREATE TABLE IF NOT EXISTS addon_feeds(user_id TEXT PRIMARY KEY, token TEXT UNIQUE, created REAL);
-- Group watch (see app/party.py). Nobody can add someone else: people join by creating a group or opening its code.
CREATE TABLE IF NOT EXISTS parties(id TEXT PRIMARY KEY, name TEXT, owner_id TEXT, code TEXT UNIQUE, created REAL);
CREATE TABLE IF NOT EXISTS party_members(party_id TEXT, user_id TEXT, joined REAL, PRIMARY KEY(party_id, user_id));
CREATE INDEX IF NOT EXISTS party_members_user ON party_members(user_id);
-- A member's say on a title inside one party: 'want' or 'pass'. Seen by that party by name, nowhere else.
CREATE TABLE IF NOT EXISTS party_votes(
  party_id TEXT, user_id TEXT, media_type TEXT, tmdb_id INT, vote TEXT, ts REAL,
  PRIMARY KEY(party_id, user_id, media_type, tmdb_id));
CREATE INDEX IF NOT EXISTS party_votes_user ON party_votes(user_id);
""")


# Small migrations for databases created by earlier versions.
if "dub" not in [r["name"] for r in _conn.execute("PRAGMA table_info(users)")]:
    _conn.execute("ALTER TABLE users ADD COLUMN dub TEXT DEFAULT '{}'")
if "app_admin" not in [r["name"] for r in _conn.execute("PRAGMA table_info(users)")]:
    _conn.execute("ALTER TABLE users ADD COLUMN app_admin INT DEFAULT 0")
    # Upgrading from a version where Remux administrators were the admins: keep the ones who actually used the app.
    _conn.execute("UPDATE users SET app_admin=1 WHERE is_admin=1 AND (onboarded=1 OR id IN (SELECT user_id FROM sessions))")
if "prefs" not in [r["name"] for r in _conn.execute("PRAGMA table_info(users)")]:
    _conn.execute("ALTER TABLE users ADD COLUMN prefs TEXT DEFAULT '{}'")
if "seats" not in [r["name"] for r in _conn.execute("PRAGMA table_info(parties)")]:
    _conn.execute("ALTER TABLE parties ADD COLUMN seats INTEGER NOT NULL DEFAULT 4")
    # Groups made before seats existed keep room for everyone already in them.
    _conn.execute("UPDATE parties SET seats = MAX(4, (SELECT COUNT(*) FROM party_members m WHERE m.party_id = parties.id))")
if "temp" not in [r["name"] for r in _conn.execute("PRAGMA table_info(party_members)")]:
    # Someone the host added without an invite: their taste as it was then (snapshot, JSON) until they join themselves.
    _conn.execute("ALTER TABLE party_members ADD COLUMN temp INTEGER NOT NULL DEFAULT 0")
    _conn.execute("ALTER TABLE party_members ADD COLUMN snapshot TEXT")
if "mood_mode" not in [r["name"] for r in _conn.execute("PRAGMA table_info(parties)")]:
    # Shared mood: 'host' (the host's moods apply to everyone) or 'each' (every member's own, JSON list in moods).
    _conn.execute("ALTER TABLE parties ADD COLUMN mood_mode TEXT NOT NULL DEFAULT 'host'")
if "moods" not in [r["name"] for r in _conn.execute("PRAGMA table_info(party_members)")]:
    _conn.execute("ALTER TABLE party_members ADD COLUMN moods TEXT")


def canon_uid(value):
    """A Remux user id in one fixed form (lower case, with dashes). Remux 0.43 began sending ids without dashes;
    it accepts both, and without this every person would appear twice."""
    s = str(value or "").replace("-", "").lower()
    if len(s) == 32 and all(ch in "0123456789abcdef" for ch in s):
        return f"{s[:8]}-{s[8:12]}-{s[12:16]}-{s[16:20]}-{s[20:]}"
    return str(value or "")


def _merge_duplicate_users():
    """Fold people saved under an id without dashes into the same person's dashed id, keeping everything of both."""
    odd = [r["id"] for r in _conn.execute("SELECT id FROM users") if canon_uid(r["id"]) != r["id"]]
    refs = [(t, c) for t, c in (("sessions", "user_id"), ("signals", "user_id"), ("events", "user_id"), ("user_lists", "user_id"),
                                ("plays", "user_id"), ("tv_access", "user_id"), ("aspects", "user_id"),
                                ("api_tokens", "user_id"), ("tvs", "owner"), ("party_members", "user_id"),
                                ("parties", "owner_id"), ("party_votes", "user_id"))]
    stray = {r[0] for t, c in refs for r in _conn.execute(f"SELECT DISTINCT {c} FROM {t}") if r[0] and canon_uid(r[0]) != r[0]}
    if not odd and not stray:
        return
    _conn.execute("BEGIN")
    try:
        for old in sorted(set(odd) | stray):
            new = canon_uid(old)
            # Where both ids hold an answer about the same thing, the later one is what the person last said.
            for t, part in (("signals", "source"), ("aspects", "aspect")):
                _conn.execute(f"DELETE FROM {t} WHERE user_id=? AND EXISTS (SELECT 1 FROM {t} o WHERE o.user_id=? AND "
                              f"o.media_type={t}.media_type AND o.tmdb_id={t}.tmdb_id AND o.{part}={t}.{part} AND o.ts>{t}.ts)",
                              (new, old))
            _conn.execute("UPDATE tv_access SET enabled=1 WHERE user_id=? AND tv_id IN "
                          "(SELECT tv_id FROM tv_access WHERE user_id=? AND enabled=1)", (new, old))
            for t, c in refs:
                _conn.execute(f"UPDATE OR IGNORE {t} SET {c}=? WHERE {c}=?", (new, old))
                _conn.execute(f"DELETE FROM {t} WHERE {c}=?", (old,))   # the same row already existed under the dashed id
            dup = _conn.execute("SELECT * FROM users WHERE id=?", (old,)).fetchone()
            if not dup:
                continue
            keep = _conn.execute("SELECT * FROM users WHERE id=?", (new,)).fetchone()
            if not keep:
                _conn.execute("UPDATE users SET id=? WHERE id=?", (new, old))
                continue
            if dup["onboarded"] and not keep["onboarded"]:   # the setup was done under the newer id
                _conn.execute("UPDATE users SET onboarded=1, langs=?, groups=?, dub=?, prefs=? WHERE id=?",
                              (dup["langs"], dup["groups"], dup["dub"], dup["prefs"], new))
            _conn.execute("UPDATE users SET app_admin=MAX(app_admin, ?), sigver=sigver+?+1, synced_at=0 WHERE id=?",
                          (dup["app_admin"], dup["sigver"], new))
            _conn.execute("DELETE FROM users WHERE id=?", (old,))
        _conn.execute("COMMIT")
        print(f"[db] merged {len(odd)} duplicate profile(s) saved under a second form of the same Remux id")
    except Exception:
        _conn.execute("ROLLBACK")
        raise


_merge_duplicate_users()
# Answers remembered from TMDB and the other sources are only ever read while fresh (a month at most), yet were kept
# for ever: on a busy server that grew to gigabytes. Anything two months old goes.
_conn.execute("DELETE FROM tmdb_cache WHERE ts < ?", (time.time() - 60 * 86400,))
_conn.execute("DELETE FROM rec_cache")  # recommendations are rebuilt after every upgrade/restart
_conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def q(sql, args=()):
    with _lock:
        return _conn.execute(sql, args).fetchall()


def one(sql, args=()):
    rows = q(sql, args)
    return rows[0] if rows else None


def run(sql, args=()):
    with _lock:
        _conn.execute(sql, args)


_depth = 0   # how many transaction() blocks the lock-holding thread is inside


@contextmanager
def transaction():
    """Run several statements atomically: all are kept, or (on an error) none. Re-entrant: an inner block joins the outer one."""
    global _depth
    with _lock:
        if _depth:
            yield
            return
        _conn.execute("BEGIN")
        _depth = 1
        try:
            yield
            _conn.execute("COMMIT")
        except BaseException:
            _conn.execute("ROLLBACK")
            raise
        finally:
            _depth = 0


def many(sql, rows):
    with transaction():
        _conn.executemany(sql, rows)


def bump(user_id):
    """Mark a user's taste data as changed so cached recommendations are rebuilt."""
    run("UPDATE users SET sigver = sigver + 1 WHERE id = ?", (user_id,))


def set_signal(user_id, media_type, tmdb_id, source, weight, detail="", ts=None):
    run("INSERT INTO signals(user_id, media_type, tmdb_id, source, weight, ts, detail) VALUES(?,?,?,?,?,?,?) "
        "ON CONFLICT(user_id, media_type, tmdb_id, source) DO UPDATE SET weight=excluded.weight, "
        "ts=excluded.ts, detail=excluded.detail",
        (user_id, media_type, int(tmdb_id), source, float(weight), ts or time.time(), detail))


def del_signal(user_id, media_type, tmdb_id, source):
    run("DELETE FROM signals WHERE user_id=? AND media_type=? AND tmdb_id=? AND source=?",
        (user_id, media_type, int(tmdb_id), source))


def cache_get(key, max_age):
    row = one("SELECT body, ts FROM tmdb_cache WHERE key = ?", (key,))
    if row and time.time() - row["ts"] < max_age:
        return json.loads(row["body"])
    return None


def cache_put(key, body):
    run("INSERT OR REPLACE INTO tmdb_cache(key, body, ts) VALUES(?,?,?)", (key, json.dumps(body), time.time()))
