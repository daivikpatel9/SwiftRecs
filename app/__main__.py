"""Start the server:  python -m app

Kept as a plain module start (no shell, no quoting) so that wrappers which re-launch the container's command,
such as Unraid's Tailscale integration, cannot mangle it.
"""
import uvicorn

from . import config

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=config.PORT, proxy_headers=True, forwarded_allow_ips="*")
