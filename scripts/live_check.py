"""Read-only live checks against the Remux server.

Makes no configuration changes. The only write Remux performs as a side effect
is saving ONE searched title's metadata when --resolve is passed (the same thing
that happens when any user opens a search result).

Secrets come from .env; nothing secret is printed.
"""
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ENV = {}
for line in (Path(__file__).resolve().parent.parent / ".env").read_text().splitlines():
    if "=" in line and not line.strip().startswith("#"):
        k, v = line.split("=", 1)
        ENV[k.strip()] = v.strip()

BASE = ENV["REMUX_URL"].rstrip("/")
CLIENT = 'MediaBrowser Client="PicksCheck", Device="DevPC", DeviceId="picks-dev-check", Version="0.1"'


def call(method, path, token=None, params=None, body=None, timeout=60):
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    auth = CLIENT + (f', Token="{token}"' if token else "")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", auth)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        return e.code, None


def main():
    key = ENV["REMUX_API_KEY"]
    resolve = "--resolve" in sys.argv

    s, info = call("GET", "/System/Info", key)
    print("system info:", s, "| version:", (info or {}).get("Version"), "| product:", (info or {}).get("ProductName"))

    s, users = call("GET", "/Users", key)
    users = users or []
    print("users:", s, "| count:", len(users), "| test user present:",
          any(u.get("Name") == ENV["TEST_USER"] for u in users))

    # History depth per user (anonymised: index only).
    for i, u in enumerate(users):
        row = []
        for kinds in ("Movie", "Episode"):
            s, r = call("GET", "/Items", key, {
                "userId": u["Id"], "Filters": "IsPlayed", "Recursive": "true",
                "IncludeItemTypes": kinds, "Limit": 1, "EnableTotalRecordCount": "true",
                "Fields": "ProviderIds"})
            row.append(f"{kinds}={(r or {}).get('TotalRecordCount')}")
        s, r = call("GET", "/Items", key, {
            "userId": u["Id"], "IsFavorite": "true", "Recursive": "true",
            "IncludeItemTypes": "Movie,Series", "Limit": 1, "EnableTotalRecordCount": "true"})
        row.append(f"favorites={(r or {}).get('TotalRecordCount')}")
        tag = "test" if u.get("Name", "").startswith("claude") else "real"
        print(f"  user#{i} ({tag}, admin={u.get('Policy', {}).get('IsAdministrator')}): played " + ", ".join(row))

    # Sample one played item's shape (first user with history).
    for u in users:
        s, r = call("GET", "/Items", key, {
            "userId": u["Id"], "Filters": "IsPlayed", "Recursive": "true",
            "IncludeItemTypes": "Movie", "Limit": 1, "SortBy": "DatePlayed", "SortOrder": "Descending",
            "Fields": "ProviderIds"})
        items = (r or {}).get("Items") or []
        if items:
            it = items[0]
            print("sample played item keys:", sorted(k for k in it.keys()))
            print("  ProviderIds keys:", sorted((it.get("ProviderIds") or {}).keys()),
                  "| UserData keys:", sorted((it.get("UserData") or {}).keys()))
            break

    # Login with the throwaway test user.
    s, auth = call("POST", "/Users/AuthenticateByName", None, body={"Username": ENV["TEST_USER"], "Pw": ENV["TEST_PASS"]})
    tok = (auth or {}).get("AccessToken")
    uid = ((auth or {}).get("User") or {}).get("Id")
    pol = ((auth or {}).get("User") or {}).get("Policy") or {}
    print("test login:", s, "| got token:", bool(tok), "| admin:", pol.get("IsAdministrator"),
          "| remote search:", pol.get("EnableRemoteSearch", (pol.get("remux") or {}).get("enable_remote_search")))
    if not tok:
        return

    # Search for titles that are probably not in a library, match by TMDB id.
    targets = [("Tumbbad", "Movie", "2018"), ("Columbus", "Movie", "2017")]
    for title, kind, tmdb in targets:
        s, pre = call("GET", "/Items", tok, {"AnyProviderIdEquals": f"Tmdb.{tmdb}", "Recursive": "true",
                                               "IncludeItemTypes": kind, "Fields": "ProviderIds"})
        already = len((pre or {}).get("Items") or [])
        s, r = call("GET", "/Items", tok, {"SearchTerm": title, "IncludeItemTypes": kind, "Recursive": "true",
                                             "Fields": "ProviderIds", "Limit": 20})
        items = (r or {}).get("Items") or []
        match = [it for it in items if str((it.get("ProviderIds") or {}).get("Tmdb")) == tmdb] or                 [it for it in items if (it.get("Name") or "").lower() == title.lower() and str(it.get("ProductionYear")) == tmdb]
        print("   top:", [(it.get("Name"), it.get("ProductionYear"), it.get("ProviderIds")) for it in items[:3]])
        print(f"search '{title}' ({kind}): status {s}, results {len(items)}, already stored {already}, "
              f"tmdb match {len(match)}, provider keys seen {sorted({k for it in items for k in (it.get('ProviderIds') or {})})}")
        if match and resolve and title == "Tumbbad":
            iid = match[0]["Id"]
            s, item = call("GET", f"/Items/{iid}", tok, {"userId": uid})
            print("  resolve GET item:", s, "| name:", (item or {}).get("Name"), "| same id:", (item or {}).get("Id") == iid,
                  "| provider ids:", sorted(((item or {}).get("ProviderIds") or {}).keys()))
            rid = (item or {}).get("Id") or iid
            s, post = call("GET", "/Items", tok, {"AnyProviderIdEquals": ",".join(f"{k}.{v}" for k, v in ((item or {}).get("ProviderIds") or {}).items()), "Recursive": "true",
                                                    "IncludeItemTypes": kind})
            print("  now found by provider id:", len((post or {}).get("Items") or []))
            s, pb = call("POST", f"/Items/{rid}/PlaybackInfo", tok, {"userId": uid}, body={"UserId": uid}, timeout=120)
            srcs = (pb or {}).get("MediaSources") or []
            print("  playback info:", s, "| stream options:", len(srcs))

    s, sess = call("GET", "/Sessions", key)
    sess = sess or []
    print("sessions:", s, "| active:", len(sess), "| clients:",
          sorted({f"{x.get('Client')} (remote={x.get('SupportsRemoteControl')})" for x in sess}))

    call("POST", "/Sessions/Logout", tok)


if __name__ == "__main__":
    main()
