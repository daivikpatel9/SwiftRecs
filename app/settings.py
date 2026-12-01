"""Connection settings, entered in the web interface and stored in the database.

Environment variables of the same name (REMUX_URL, ...) still work as defaults,
so nothing has to be typed twice in development.
"""
import os

from . import db

ENV = {"remux_url": "REMUX_URL", "remux_external_url": "REMUX_EXTERNAL_URL",
       "remux_api_key": "REMUX_API_KEY", "tmdb_api_key": "TMDB_API_KEY", "omdb_api_key": "OMDB_API_KEY"}


def get(key):
    row = db.one("SELECT value FROM settings WHERE key=?", (key,))
    value = (row["value"] if row and row["value"] else os.environ.get(ENV[key], "")).strip()
    if key == "remux_external_url" and not value:
        return get("remux_url")
    return value.rstrip("/") if key.endswith("url") else value


def put(values):
    for key, value in values.items():
        if key in ENV:
            db.run("INSERT OR REPLACE INTO settings(key, value) VALUES(?,?)", (key, (value or "").strip()))


def configured():
    return all(get(k) for k in ("remux_url", "remux_api_key", "tmdb_api_key"))
