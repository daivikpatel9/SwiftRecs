"""Connection settings, entered in the web interface and stored in the database.

Environment variables of the same name (REMUX_URL, ...) still work as defaults,
so nothing has to be typed twice in development.
"""
import os

from . import db

ENV = {"remux_url": "REMUX_URL", "remux_external_url": "REMUX_EXTERNAL_URL",
       "remux_api_key": "REMUX_API_KEY", "tmdb_api_key": "TMDB_API_KEY", "omdb_api_key": "OMDB_API_KEY", "mdblist_api_key": "MDBLIST_API_KEY",
       "film_model": "FILM_MODEL", "dub_lists": "DUB_LISTS", "show_jellyfin": "SHOW_OPEN_JELLYFIN", "show_remux": "SHOW_OPEN_REMUX", "show_moonfin": "SHOW_OPEN_MOONFIN", "ratings": "RATINGS", "direct_trailers": "DIRECT_TRAILERS", "look": "LOOK"}

# Which "Open in ..." buttons appear on title pages, and whether each is on unless an admin says otherwise.
BUTTON_DEFAULTS = {"jellyfin": True, "remux": False, "moonfin": True}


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


def flag(key, default):
    value = get(key).lower()
    return default if value == "" else value in ("1", "true", "on", "yes")


# The ratings SwiftRecs can show on posters and title pages. An admin picks the ones everyone sees unless they choose
# their own (Preferences); until an admin does, all of them show.
RATINGS = ("tmdb", "rt", "rt_audience", "imdb", "metacritic")


# How the pages look. "classic" is the look SwiftRecs has always had; "minimal" is the artwork-first one. An admin
# picks what everyone gets unless they choose their own (Preferences).
LOOKS = ("classic", "minimal")


def look():
    value = get("look")
    return value if value in LOOKS else "classic"


def ratings():
    value = get("ratings")
    if not value:
        return list(RATINGS)
    chosen = value.split(",")
    return [k for k in RATINGS if k in chosen]


def buttons():
    return {name: flag("show_" + name, default) for name, default in BUTTON_DEFAULTS.items()}
