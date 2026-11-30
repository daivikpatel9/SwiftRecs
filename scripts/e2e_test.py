"""End-to-end test against a locally running app (python -m uvicorn app.main:app --port 3233).

Signs in with the throwaway test account from .env, fills in a taste profile
through the same API the web page uses, and prints the resulting rows.
"""
import sys
import time
from pathlib import Path

import httpx

ENV = dict(l.split("=", 1) for l in (Path(__file__).resolve().parent.parent / ".env").read_text().splitlines()
           if "=" in l and not l.startswith("#"))
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:3233"
c = httpx.Client(base_url=BASE, timeout=180)

r = c.post("/api/login", json={"username": ENV["TEST_USER"], "password": "wrong-password"})
print("bad password rejected:", r.status_code == 401)
r = c.post("/api/login", json={"username": ENV["TEST_USER"], "password": ENV["TEST_PASS"]})
print("login:", r.status_code)
me = c.get("/api/me").json()
print("me: onboarded", me["onboarded"], "| signals", me["signals"])

c.post("/api/profile/languages", json={"langs": {"hi": 1, "en": 0.5}})
groups = c.get("/api/onboarding/groups").json()["groups"]
print("taste groups:", len(groups), "| every group has posters:", all(len(g["examples"]) == 3 for g in groups))
c.post("/api/profile/groups", json={"groups": ["thriller", "crime", "mystery"]})

titles = c.get("/api/onboarding/titles").json()["items"]
print("onboarding titles:", len(titles), "| languages:", sorted({t["lang"] for t in titles}))
print("  first few:", [f'{t["title"]} [{t["lang"]}]' for t in titles[:8]])

# A person who loves Hindi and English crime thrillers and dislikes broad comedy/romance.
taste = {"love": ["Drishyam", "Andhadhun", "Kahaani", "Gangs of Wasseypur - Part 1", "Se7en", "Prisoners", "Gone Girl",
                  "Sacred Games", "Mindhunter", "Talvar"],
         "ok": ["Inception", "3 Idiots"],
         "no": ["Housefull", "The Kissing Booth", "Grown Ups"]}
for value, names in taste.items():
    for name in names:
        hits = c.get("/api/search", params={"q": name}).json()["items"]
        if hits:
            c.post("/api/rate", json={"type": hits[0]["type"], "id": hits[0]["id"], "value": value, "source": "onboard"})
        else:
            print("  not found on TMDB:", name)
adaptive = c.get("/api/onboarding/titles").json()["items"]
print("after rating, 'show me more' leads with:", [t["title"] for t in adaptive[:6]])
c.post("/api/onboarding/done", json={})

t = time.time()
recs = c.get("/api/recs", params={"refresh": 1}).json()
print(f"\nrecommendations built in {time.time() - t:.1f}s")
t = time.time(); c.get("/api/recs"); print(f"second request (cached) {time.time() - t:.2f}s")
rated = {n.lower() for names in taste.values() for n in names}
for row in recs["rows"]:
    langs = {}
    for it in row["items"]:
        langs[it["lang"]] = langs.get(it["lang"], 0) + 1
    print(f'\n== {row["title"]}  ({len(row["items"])} titles, languages {langs})')
    for it in row["items"][:10]:
        print(f'   {it["title"]} ({it["year"]}) [{it["lang"]}] {it["vote"]:.1f}  - {it["why"]}')
    leak = [it["title"] for it in row["items"] if it["title"].lower() in rated]
    if leak:
        print("   !! already-rated titles leaked into the row:", leak)
print("\nprofile:", recs["profile"])
