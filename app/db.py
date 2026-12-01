"""SQLite storage. One file in DATA_DIR holds everything the app knows."""
import json
import sqlite3
import threading
import time

from . import config

_lock = threading.RLock()
_conn = sqlite3.connect(config.DATA_DIR / "swiftrecs.db", check_same_thread=False, isolation_level=None)
_conn.row_factory = sqlite3.Row
_conn.execute("PRAGMA journal_mode=WAL")
_conn.execute("PRAGMA synchronous=NORMAL")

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
""")


# Small migrations for databases created by earlier versions.
if "dub" not in [r["name"] for r in _conn.execute("PRAGMA table_info(users)")]:
    _conn.execute("ALTER TABLE users ADD COLUMN dub TEXT DEFAULT '{}'")
if "app_admin" not in [r["name"] for r in _conn.execute("PRAGMA table_info(users)")]:
    _conn.execute("ALTER TABLE users ADD COLUMN app_admin INT DEFAULT 0")
    # Upgrading from a version where Remux administrators were the admins: keep the ones who actually used the app.
    _conn.execute("UPDATE users SET app_admin=1 WHERE is_admin=1 AND (onboarded=1 OR id IN (SELECT user_id FROM sessions))")
_conn.execute("DELETE FROM rec_cache")  # recommendations are rebuilt after every upgrade/restart


def q(sql, args=()):
    with _lock:
        return _conn.execute(sql, args).fetchall()


def one(sql, args=()):
    rows = q(sql, args)
    return rows[0] if rows else None


def run(sql, args=()):
    with _lock:
        _conn.execute(sql, args)


def many(sql, rows):
    with _lock:
        _conn.execute("BEGIN")
        try:
            _conn.executemany(sql, rows)
            _conn.execute("COMMIT")
        except Exception:
            _conn.execute("ROLLBACK")
            raise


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
