"""Which audio languages a title can be watched in, for people who watch dubs.

Knowledge comes from three places, strongest first:
  * stream labels Remux has already stored for a title (read with the read-only /remux/streams/{id}, only for
    titles someone has opened through SwiftRecs or watched on the server), parsed by `parse_stream`;
  * the MyDubList anime dub lists (English and Hindi), mapped from MyAnimeList ids to TMDB ids with Kometa's
    Anime-IDs list, refreshed weekly;
  * otherwise a guess, `prior`, from the title's original language, kind and popularity.

Rows live in the title_audio table. lang '' is a marker row: "Remux's streams were read at ts, conf = how many".
A language is *confirmed* when its stored confidence is at least HIGH; guesses are never shown as confirmed.
"""
import asyncio
import json
import re
import time

import httpx

from . import db, remux, settings, tmdb

HIGH = 0.75                 # stored confidence at or above this = confirmed
STALE = 14 * 86400          # re-read Remux's stream labels after this long
INDIAN = {"hi", "ta", "te", "ml", "kn", "bn", "mr", "pa"}
SOURCE_LABEL = {"remux": "seen in your server's streams", "mydublist": "anime dub list"}

# ---------------------------------------------------------------- stream label parser
# Full language words: accepted anywhere except in subtitle context or as part of the title itself.
WORDS = {"hindi": "hi", "english": "en", "tamil": "ta", "telugu": "te", "malayalam": "ml", "kannada": "kn",
         "bengali": "bn", "bangla": "bn", "marathi": "mr", "punjabi": "pa", "japanese": "ja", "korean": "ko",
         "chinese": "zh", "mandarin": "zh", "cantonese": "zh", "spanish": "es", "latino": "es", "castellano": "es",
         "french": "fr", "truefrench": "fr", "vff": "fr", "vfq": "fr", "german": "de", "deutsch": "de",
         "italian": "it", "russian": "ru",
         # three-letter forms that are not ordinary words or common release-group names
         "eng": "en", "jpn": "ja", "kor": "ko"}
# Three-letter forms that collide with words and release groups (KAN.rip, -TEL, MAL...): only in a language list.
RISKY = {"hin": "hi", "tam": "ta", "tel": "te", "mal": "ml", "kan": "kn", "chi": "zh", "esp": "es", "ger": "de", "fre": "fr"}
# Two-letter codes: only right after "Languages:", "Audio:" or the globe-with-meridians marker (Comet, MediaFusion).
ISO2 = {"hi", "en", "ta", "te", "ml", "kn", "bn", "mr", "pa", "ja", "ko", "zh", "es", "fr", "de", "it", "ru"}
FLAGS = {"GB": "en", "US": "en", "JP": "ja", "KR": "ko", "CN": "zh", "ES": "es", "MX": "es", "FR": "fr", "DE": "de",
         "IT": "it", "RU": "ru"}
LIST_KEYS = {"audio", "audios", "dual", "multi", "languages", "language", "lang", "langs", "@langs", "@multi"}
FILLER = {"org", "orig", "original", "aac", "aac2", "dd", "dd2", "dd5", "ddp", "ddp2", "ddp5", "ac3", "eac3", "dts", "atmos",
          "ch", "0", "1", "2", "5", "6", "7", "and", "&", "track", "tracks", "hq", "line", "clean", "dubbed", "dub"}
SUB_NEAR = {"sub", "subs", "subbed", "subtitle", "subtitles", "softsub", "softsubs", "hardsub", "hardsubs", "hc", "srt"}
SUB_CUT = {"subtitle", "subtitles"}            # everything after these (to the end of the line) is about subtitles
CONF_WORD, CONF_LIST, CONF_FLAG, CONF_LOW = 0.9, 0.85, 0.8, 0.4

_FLAG_RE = re.compile("[\U0001F1E6-\U0001F1FF]{2}")
_TOKEN_RE = re.compile(r"[^\s+/|,._\-\[\](){}:;]+")


def _prep(text):
    def flag(m):
        f = m.group(0)
        return " @" + "".join(chr(ord(c) - 0x1F1E6 + 65) for c in f).lower() + " "
    text = _FLAG_RE.sub(flag, (text or "").replace("️", ""))   # drop emoji variation selectors
    for g in "\U0001F30E\U0001F30D\U0001F30F":      # globes showing a continent: Comet's "several languages"
        text = text.replace(g, " @multi ")
    # Some addons mark audio with a speaking head and subtitles with a memo: "🗣️ 🇬🇧 / 🇩🇪📝 🇩🇪 / 🇨🇳"
    text = text.replace("\U0001F5E3", " audio ").replace("\U0001F4DD", " subtitles ")
    return text.replace("\U0001F310", " @langs ")   # globe with meridians: MediaFusion's language list marker


def _tokens(line):
    """[(token_lower, separator_before)]"""
    out, last = [], 0
    for m in _TOKEN_RE.finditer(line):
        out.append((m.group(0).lower(), line[last:m.start()]))
        last = m.end()
    return out


def _title_seqs(titles):
    seqs = []
    for t in titles or []:
        seq = [tok for tok, _ in _tokens(_prep(str(t or "")))]
        if seq and seq not in seqs:
            seqs.append(seq)
    return sorted(seqs, key=len, reverse=True)


def parse_stream(name, description, title_tokens=(), original_lang=""):
    """Audio languages named in one stream's label.

    name, description: the stream's Name and Description from Remux (addon text such as Torrentio, Comet or
      MediaFusion, often with the release's file name in it).
    title_tokens: the title's own names (TMDB title, original title). Each is matched as a word sequence and its
      first occurrence on a line is ignored, so "English Vinglish" or "Hindi Medium" are not read as languages.
    original_lang: the title's original language code.
    -> {"langs": {code: confidence}, "multi_unknown": bool}
    """
    seqs = _title_seqs(title_tokens)
    langs, multi_unknown, dual, dubbed, india = {}, False, False, False, False

    def add(code, conf):
        langs[code] = max(langs.get(code, 0), conf)

    for raw in (str(name or "") + "\n" + str(description or "")).splitlines():
        toks = _tokens(_prep(raw))
        # 1. subtitle tails: "Subtitles: ...", "Subs: eng, hin" - until an "Audio" keyword starts again
        keep, cut = [], False
        for i, (t, sep) in enumerate(toks):
            nxt_sep = toks[i + 1][1] if i + 1 < len(toks) else ""
            if t in SUB_CUT or (t in ("sub", "subs") and ":" in nxt_sep):
                cut = True
            elif t in ("audio", "audios"):
                cut = False
            keep.append(not cut)
        toks = [x for x, k in zip(toks, keep) if k]
        # 2. the title's own words
        words = [t for t, _ in toks]
        for seq in seqs:
            n = len(seq)
            hit = next((i for i in range(len(words) - n + 1) if words[i:i + n] == seq), None)
            if hit is not None:
                toks = toks[:hit] + [("\x00title", toks[hit][1])] + toks[hit + n:]
                words = [t for t, _ in toks]
        # 3. classify
        kinds = []
        for t, _ in toks:
            if t.startswith("@") and len(t) == 3:
                kinds.append(("flag", t[1:].upper()))
            elif t in WORDS:
                kinds.append(("word", WORDS[t]))
            elif t in RISKY:
                kinds.append(("weak", RISKY[t]))
            elif t in ISO2:
                kinds.append(("iso", t))
            else:
                kinds.append((None, None))
        is_lang = lambda i: kinds[i][0] in ("flag", "word", "weak")
        n = len(toks)

        def near_sub(i):
            return (i > 0 and toks[i - 1][0] in SUB_NEAR) or (i + 1 < n and toks[i + 1][0] in SUB_NEAR)

        def joined(i, step):
            """Is the nearest non-filler neighbour (left: -1, right: +1) a language, joined by + / or -?"""
            j, seps = i, ""
            while 0 <= j + step < n:
                seps += toks[j][1] if step < 0 else toks[j + step][1]
                j += step
                if toks[j][0] not in FILLER:
                    return (is_lang(j) or kinds[j][0] == "iso") and any(c in seps for c in "+/-")
            return False

        ctx = False
        for i, (t, sep) in enumerate(toks):
            kind, val = kinds[i]
            nxt = toks[i + 1][0] if i + 1 < n else ""
            if t in ("multi", "multiaudio", "multilang", "@multi") and not nxt.startswith("sub"):
                multi_unknown = True
            if t in ("dual", "dualaudio"):
                dual = True
            if t in ("dubbed", "dub", "dubs"):
                dubbed = True
            if t in LIST_KEYS and not nxt.startswith("sub"):
                ctx = True
                continue
            if kind is None and t not in FILLER:
                ctx = False
                continue
            if kind is None or near_sub(i):
                continue
            if kind == "flag":
                if val == "IN":
                    india = True
                elif val in FLAGS:
                    add(FLAGS[val], CONF_FLAG)
            elif kind == "word":
                add(val, CONF_WORD)
            elif kind == "weak" and (ctx or joined(i, -1) or joined(i, 1)):
                add(val, CONF_LIST)
            elif kind == "iso" and ctx:
                add(val, CONF_LIST)

    others = {c for c in langs if c != original_lang}
    if india and not (set(langs) & INDIAN) and original_lang != "hi":
        add("hi", CONF_LOW)               # "some Indian language"; Hindi is the likeliest dub, but only a hint
    if dual and not others:
        if original_lang in ("ja", "ko", "zh"):
            add("en", 0.6)                # East Asian dual-audio releases are almost always original + English
        else:
            multi_unknown = True          # Indian and other dual releases: the second language is anyone's guess
    if dubbed and not others and original_lang == "ja":
        add("en", 0.6)
    return {"langs": langs, "multi_unknown": multi_unknown}


def summarise(parsed):
    """Per language over all of a title's streams: confirmed (>= HIGH) with one high-confidence stream or two
    low-confidence ones, else the best single low confidence."""
    hi, lo = {}, {}
    for p in parsed:
        for code, c in p["langs"].items():
            (hi if c >= HIGH else lo).setdefault(code, []).append(c)
    out = {code: max(cs) for code, cs in hi.items()}
    for code, cs in lo.items():
        if code not in out:
            out[code] = HIGH if len(cs) >= 2 else max(cs)
    return out


# ---------------------------------------------------------------- guesses when nothing is known
def _anime(it):
    return it.get("lang") == "ja" and 16 in (it.get("genres") or [])


# Assumptions, not data. TMDB vote counts run low for Indian films (Salaar about 130, K.G.F: Chapter 2 about 240), so
# "has an audience" there means SOUTH_VOTES votes, not the thousands a Hollywood film collects.
# Each rule: (what it covers, test on a compact TMDB item, {audio language: probability}). The first rule that matches the title and names the language wins; otherwise DEFAULT applies. Deliberately
# conservative, so a guess alone rarely beats a title in the person's own language. Tune freely.
SOUTH_VOTES = 100
PRIOR_RULES = [
    ("anime with an audience", lambda it: _anime(it) and it["votes"] >= 200, {"en": 0.85, "hi": 0.3}),
    ("recent Telugu, Tamil and Kannada films", lambda it: it["type"] == "movie" and it["lang"] in ("te", "ta", "kn")
     and (it.get("year") or 0) >= 2015 and it["votes"] >= SOUTH_VOTES, {"hi": 0.8}),
    ("recent Malayalam films", lambda it: it["type"] == "movie" and it["lang"] == "ml"
     and (it.get("year") or 0) >= 2015 and it["votes"] >= SOUTH_VOTES, {"hi": 0.45}),
    ("popular Korean, Spanish and Japanese live-action series", lambda it: it["type"] == "tv"
     and it["lang"] in ("ko", "es", "ja") and not _anime(it) and it["votes"] >= 300, {"en": 0.6, "hi": 0.5}),
    ("Hindi films", lambda it: it["type"] == "movie" and it["lang"] == "hi", {"ta": 0.4, "te": 0.4, "en": 0.1}),
    ("big English-language films", lambda it: it["type"] == "movie" and it["lang"] == "en" and it["votes"] >= 2000, {"hi": 0.5}),
    ("big English-language series", lambda it: it["type"] == "tv" and it["lang"] == "en" and it["votes"] >= 1000, {"hi": 0.3}),
]
DEFAULT, DEFAULT_POPULAR, POPULAR_VOTES = 0.05, 0.15, 1000


def prior(it, lang):
    """Probability that a title can be watched with `lang` audio when nothing is known about it."""
    if it.get("lang") == lang:
        return 1.0
    it = {"type": it.get("type"), "lang": it.get("lang") or "", "genres": it.get("genres") or [],
          "votes": it.get("votes") or 0, "year": it.get("year")}
    for _, test, probs in PRIOR_RULES:
        if lang in probs and test(it):
            return probs[lang]
    return DEFAULT_POPULAR if it["votes"] >= POPULAR_VOTES else DEFAULT


# ---------------------------------------------------------------- lookups
def _known(keys):
    """{(type, id): {lang: best stored confidence}} for the given keys, in one query."""
    ids = sorted({k[1] for k in keys})
    out = {}
    for i in range(0, len(ids), 30000):
        part = ids[i:i + 30000]
        for r in db.q(f"SELECT media_type, tmdb_id, lang, MAX(conf) c FROM title_audio WHERE tmdb_id IN "
                      f"({','.join('?' * len(part))}) GROUP BY media_type, tmdb_id, lang", part):
            out.setdefault((r["media_type"], r["tmdb_id"]), {})[r["lang"]] = r["c"]
    return out


def availability(items, langs):
    """{key: {lang: (probability, confirmed)}} for every title and audio language.

    items: {(type, id): compact item} or a list of compact items (the guess needs language, kind and votes).
    A stored confirmation wins; a weak stored hint lifts the guess; streams read from Remux that name no such
    language halve the guess."""
    if not isinstance(items, dict):
        items = {(it["type"], it["id"]): it for it in items}
    langs = [l for l in dict.fromkeys(langs or []) if l]
    if not items or not langs:
        return {k: {} for k in items}
    known = _known(items.keys())
    out = {}
    for k, it in items.items():
        kn = known.get(k, {})
        seen_streams = kn.get("", 0) >= 3
        row = {}
        for l in langs:
            c = kn.get(l)
            if c is not None and c >= HIGH:
                row[l] = (0.95, True)
            elif c is not None:
                row[l] = (max(prior(it, l), c), False)
            else:
                p = prior(it, l)
                row[l] = ((p * 0.5 if seen_streams and it.get("lang") != l else p), False)
        out[k] = row
    return out


def note(it, avail, langs, names=None):
    """'Hindi audio available' when confirmed for one of the person's languages other than the original, else ''."""
    from . import engine
    names = names or engine.LANG_NAMES
    for l in langs:
        if l != it.get("lang") and (avail or {}).get(l, (0, False))[1]:
            return f"{names.get(l, l.upper())} audio available"
    return ""


def lang_name(code):
    """Display name of an audio language (a few, such as Russian, are not among the languages people pick)."""
    from . import engine
    return engine.LANG_NAMES.get(code) or {"ru": "Russian"}.get(code) or code.upper()


def confirmed_for(media_type, tmdb_id, details=None):
    """[{lang, sources}] of confirmed audio languages for one title.
    details: the title's TMDB details, whose external ids (TVDB, IMDb) find rows the anime dub lists stored under
    those ids. Such a match is then also stored under the TMDB id, so recommendations see it too."""
    keys = [(media_type, int(tmdb_id))]
    ext = (details or {}).get("external_ids") or {}
    imdb = ext.get("imdb_id") or (details or {}).get("imdb_id") or ""
    if media_type == "tv" and str(ext.get("tvdb_id") or "").isdigit():
        keys.append(("tvdb", int(ext["tvdb_id"])))
    if re.fullmatch(r"tt\d+", imdb):
        keys.append(("imdb", int(imdb[2:])))
    where = " OR ".join("(media_type=? AND tmdb_id=?)" for _ in keys)
    by, adopt = {}, []
    for r in db.q(f"SELECT media_type, lang, source, conf, ts FROM title_audio WHERE ({where}) AND lang<>'' AND conf>=? "
                  "ORDER BY source", [x for k in keys for x in k] + [HIGH]):
        label = SOURCE_LABEL.get(r["source"], r["source"])
        if label not in by.setdefault(r["lang"], []):
            by[r["lang"]].append(label)
        if r["media_type"] != media_type:
            adopt.append((media_type, int(tmdb_id), r["lang"], r["source"], r["conf"], r["ts"]))
    if adopt:
        db.many("INSERT OR IGNORE INTO title_audio(media_type, tmdb_id, lang, source, conf, ts) VALUES(?,?,?,?,?,?)", adopt)
    return [{"lang": l, "sources": s} for l, s in sorted(by.items())]


def dub_langs(dub_json, langs_json="{}"):
    """The languages a person is happy to watch titles dubbed into.

    Stored as users.dub = {"enabled": bool, "langs": [...]}. Older versions stored a Yes/No plus an optional list;
    a Yes with no list meant "any language", read here as "dubbed into the languages I watch"."""
    try:
        d = json.loads(dub_json or "{}") if isinstance(dub_json, str) else (dub_json or {})
    except ValueError:
        d = {}
    if not isinstance(d, dict) or not d.get("enabled"):
        return []
    langs = [l for l in d.get("langs") or [] if isinstance(l, str)]
    if langs:
        return list(dict.fromkeys(langs))
    try:
        watch = json.loads(langs_json or "{}")
    except ValueError:
        watch = {}
    return [l for l, _ in sorted(watch.items(), key=lambda x: -x[1])] if isinstance(watch, dict) else []


# ---------------------------------------------------------------- learning from Remux (read-only)
def remember_remux_id(item_id, media_type, tmdb_id, episode=False):
    """Note which Remux item a TMDB title is, from data SwiftRecs has already read. Stored in idmap as 'remux:<id>'
    (or 'remux-ep:<id>' for one of a series' episodes), next to the IMDb ids it already holds."""
    if item_id and tmdb_id:
        db.run("INSERT OR IGNORE INTO idmap(ext, media_type, tmdb_id) VALUES(?,?,?)",
               (("remux-ep:" if episode else "remux:") + str(item_id), media_type, int(tmdb_id)))


def remux_ids(media_type, tmdb_id):
    rows = db.q("SELECT ext FROM idmap WHERE media_type=? AND tmdb_id=? AND (ext LIKE 'remux:%' OR ext LIKE 'remux-ep:%') "
                "ORDER BY ext LIKE 'remux-ep:%', rowid DESC LIMIT 6", (media_type, int(tmdb_id)))
    return [r["ext"].split(":", 1)[1] for r in rows]


def last_learned(media_type, tmdb_id):
    r = db.one("SELECT MAX(ts) t FROM title_audio WHERE media_type=? AND tmdb_id=? AND source='remux'", (media_type, tmdb_id))
    return (r["t"] if r else None) or 0


async def learn_from_remux(media_type, tmdb_id, token=None, item_id=None):
    """Read the stream labels Remux already holds for a title, parse them and store what they say.
    -> {lang: confidence} or None when Remux had nothing (then nothing is stored, so it is tried again later)."""
    ids = list(dict.fromkeys(([item_id] if item_id else []) + remux_ids(media_type, tmdb_id)))
    if not ids:
        return None
    streams = []
    for iid in ids[:3]:
        try:
            streams = await remux.stored_streams(iid, token)
        except remux.RemuxError:
            return None
        if streams:
            break
    if not streams:
        return None
    d = await tmdb.details(media_type, tmdb_id)
    titles = [d.get("title") or d.get("name"), d.get("original_title") or d.get("original_name")]
    orig = d.get("original_language") or ""
    found = summarise([parse_stream(s.get("Name"), s.get("Description"), titles, orig) for s in streams])
    now = int(time.time())
    with db.transaction():
        db.run("DELETE FROM title_audio WHERE media_type=? AND tmdb_id=? AND source='remux'", (media_type, tmdb_id))
        db.many("INSERT OR REPLACE INTO title_audio(media_type, tmdb_id, lang, source, conf, ts) VALUES(?,?,?,?,?,?)",
                [(media_type, tmdb_id, "", "remux", float(len(streams)), now)] +
                [(media_type, tmdb_id, l, "remux", round(c, 3), now) for l, c in found.items()])
    return found


_busy, _tried = set(), {}


async def learn_later(media_type, tmdb_id, token=None, item_id=None, delays=(20, 60, 180)):
    """After a title is opened in Remux, its streams appear once Remux has looked them up. Wait, read, retry."""
    key = (media_type, tmdb_id)
    if key in _busy:
        return
    _busy.add(key)
    try:
        for wait in delays:
            await asyncio.sleep(wait)
            try:
                if await learn_from_remux(media_type, tmdb_id, token, item_id) is not None:
                    return
            except Exception as e:   # background work: never let it surface
                print(f"[audio] {type(e).__name__}: {e}")
                return
    finally:
        _busy.discard(key)
        _tried[key] = time.time()


def refresh_if_stale(media_type, tmdb_id, token=None):
    """Schedule a background read when the title is known in Remux and what we have is missing or old."""
    key = (media_type, tmdb_id)
    if key in _busy or time.time() - _tried.get(key, 0) < 3600 or time.time() - last_learned(*key) < STALE:
        return
    if remux_ids(media_type, tmdb_id):
        asyncio.create_task(learn_later(media_type, tmdb_id, token, delays=(0,)))


# ---------------------------------------------------------------- anime dub lists (MyDubList)
GITHUB_RAW = "https://raw.githubusercontent.com"
DUB_LISTS = {"en": f"{GITHUB_RAW}/Joelis57/MyDubList/main/dubs/confidence/normal/dubbed_english.json",
             "hi": f"{GITHUB_RAW}/Joelis57/MyDubList/main/dubs/confidence/normal/dubbed_hindi.json"}
ANIME_IDS = f"{GITHUB_RAW}/Kometa-Team/Anime-IDs/master/anime_ids.json"
WEEK = 7 * 86400


def _ids(value):
    if isinstance(value, int):
        return [value]
    return [int(x) for x in str(value or "").split(",") if x.strip().isdigit()]


async def refresh_dub_lists(force=False):
    """Weekly: MyDubList's English and Hindi anime dub lists (CC BY 4.0, keyed by MyAnimeList id), mapped with
    Kometa's Anime-IDs (MIT). That list gives TVDB and IMDb ids rather than TMDB ids, so rows are stored under
    media_type 'tvdb' (series) and 'imdb' (number part), plus TMDB keys where this server already knows the IMDb id.
    `confirmed_for` matches them through the external ids TMDB already returns with a title's details, and then
    stores the TMDB key too. Only rows are kept; the downloaded lists are dropped straight away."""
    if not settings.flag("dub_lists", True):
        return None
    if not force and (db.cache_get("audio:mydublist", WEEK) is not None or db.cache_get("audio:mydublist_try", 6 * 3600) is not None):
        return None
    db.cache_put("audio:mydublist_try", {"ts": time.time()})
    async with httpx.AsyncClient(timeout=60, follow_redirects=True, headers={"User-Agent": "SwiftRecs"}) as c:
        lists = {}
        for code, url in DUB_LISTS.items():
            r = await c.get(url)
            r.raise_for_status()
            lists[code] = {int(x) for x in r.json().get("dubbed") or [] if str(x).isdigit()}
        r = await c.get(ANIME_IDS)
        r.raise_for_status()
        mapping = r.json()
    wanted = set().union(*lists.values())
    to_tmdb = {}
    for entry in mapping.values():
        if not isinstance(entry, dict):
            continue
        mals = [m for m in _ids(entry.get("mal_id")) if m in wanted]
        if not mals:
            continue
        # TMDB ids if the list ever carries them (its documentation describes them), else TVDB series and IMDb ids.
        targets = [("tv", t) for t in _ids(entry.get("tmdb_show_id"))] + [("movie", t) for t in _ids(entry.get("tmdb_movie_id"))]
        season = entry.get("tvdb_season")
        if isinstance(season, int) and season >= 1:   # a real season of the series, not a film or special filed under it
            targets += [("tvdb", t) for t in _ids(entry.get("tvdb_id"))]
        for imdb in str(entry.get("imdb_id") or "").split(","):
            imdb = imdb.strip()
            if re.fullmatch(r"tt\d+", imdb):
                targets.append(("imdb", int(imdb[2:])))
                row = db.one("SELECT media_type, tmdb_id FROM idmap WHERE ext=?", (imdb,))
                if row:
                    targets.append((row["media_type"], row["tmdb_id"]))
        for m in mals:
            to_tmdb.setdefault(m, set()).update(targets)
    del mapping
    now = int(time.time())
    rows = {(mt, tid, code) for code, mals in lists.items() for m in mals for mt, tid in to_tmdb.get(m, ())}
    if not rows:
        return 0
    with db.transaction():
        db.run("DELETE FROM title_audio WHERE source='mydublist'")
        db.many("INSERT OR REPLACE INTO title_audio(media_type, tmdb_id, lang, source, conf, ts) VALUES(?,?,?,?,?,?)",
                [(mt, tid, code, "mydublist", 0.9, now) for mt, tid, code in rows])
    db.cache_put("audio:mydublist", {"rows": len(rows), "ts": now})
    print(f"[audio] anime dub lists refreshed: {len(rows)} title languages")
    return len(rows)


async def loop():
    await asyncio.sleep(90)
    while True:
        try:
            await refresh_dub_lists()
        except Exception as e:
            print(f"[audio] dub list refresh failed: {type(e).__name__}: {e}")
        await asyncio.sleep(6 * 3600)
