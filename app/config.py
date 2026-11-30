"""Settings, read from environment variables (or a local .env file in development)."""
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

_env_file = ROOT / ".env"
if _env_file.exists():
    for _line in _env_file.read_text().splitlines():
        if "=" in _line and not _line.strip().startswith("#"):
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())

REMUX_URL = os.environ.get("REMUX_URL", "").rstrip("/")
# Address browsers/phones use to reach Remux (for "open in Remux" links).
REMUX_EXTERNAL_URL = os.environ.get("REMUX_EXTERNAL_URL", REMUX_URL).rstrip("/")
REMUX_API_KEY = os.environ.get("REMUX_API_KEY", "")
TMDB_API_KEY = os.environ.get("TMDB_API_KEY", "")
DATA_DIR = Path(os.environ.get("DATA_DIR", ROOT / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
PORT = int(os.environ.get("PORT", "3233"))
SYNC_MINUTES = int(os.environ.get("SYNC_MINUTES", "15"))
APP_NAME = os.environ.get("APP_NAME", "SwiftRecs")

# Shared secret for the optional Remux webhook; generated once and kept on disk.
_secret_file = DATA_DIR / "webhook_secret"
if os.environ.get("WEBHOOK_SECRET"):
    WEBHOOK_SECRET = os.environ["WEBHOOK_SECRET"]
elif _secret_file.exists():
    WEBHOOK_SECRET = _secret_file.read_text().strip()
else:
    WEBHOOK_SECRET = secrets.token_urlsafe(24)
    _secret_file.write_text(WEBHOOK_SECRET)
