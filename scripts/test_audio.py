"""Unit tests for the stream label parser and the audio-language guesses.  Run:  python scripts/test_audio.py

Plain asserts, no network, no Remux. Uses a throwaway data folder so the real database is never opened.
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["NO_DOTENV"] = "1"
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="swiftrecs-audio-test-")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import audio  # noqa: E402

HIGH = audio.HIGH
# (name, description, titles, original language, languages that must be confirmed (>= HIGH),
#  languages that must be present but only as a hint (< HIGH), languages that must be absent, multi_unknown or None)
CASES = [
    # ---- Torrentio: flags joined by " / ", "Multi Audio", lowercase words for languages without a flag
    ("Torrentio\n4k", "RRR.2022.2160p.NF.WEB-DL.DDP5.1.x265\n👤 120 💾 9.1 GB ⚙️ ThePirateBay\nMulti Audio / 🇬🇧 / 🇮🇳 / tamil / telugu",
     ["RRR"], "te", {"en", "ta", "te"}, set(), set(), True),
    ("Torrentio\n1080p", "Parasite.2019.1080p.BluRay.x264\n👤 45 💾 2.2 GB ⚙️ 1337x\n🇬🇧 / 🇰🇷", ["Parasite", "기생충"], "ko",
     {"en", "ko"}, set(), set(), False),
    ("Torrentio\n1080p", "Squid.Game.S01E01.1080p.NF.WEB-DL\n👤 30 💾 1.1 GB ⚙️ EZTV\nDual Audio / 🇰🇷 / 🇬🇧", ["Squid Game"], "ko",
     {"en", "ko"}, set(), set(), False),
    ("Torrentio\n720p", "Pushpa.2.The.Rule.2024.720p.WEB-DL\n👤 9 💾 1.4 GB ⚙️ TorrentGalaxy\n🇮🇳", ["Pushpa 2: The Rule"], "te",
     set(), {"hi"}, set(), False),
    ("Torrentio\n1080p", "Dangal.2016.1080p.BluRay\n👤 22 💾 2.4 GB ⚙️ YTS\n🇮🇳", ["Dangal"], "hi", set(), set(), {"hi"}, False),
    ("Torrentio\n1080p", "Demon.Slayer.S01.1080p.BluRay.Dual.Audio\n👤 50 💾 20 GB ⚙️ Nyaa", ["Demon Slayer: Kimetsu no Yaiba"], "ja",
     set(), {"en"}, set(), False),
    ("Torrentio\n1080p", "Jujutsu.Kaisen.S02E05.1080p.WEB.Dubbed\n👤 12 💾 1.4 GB ⚙️ Nyaa", ["Jujutsu Kaisen"], "ja",
     set(), {"en"}, set(), False),
    ("Torrentio\n1080p", "Money.Heist.S01.1080p.NF.WEB-DL\n👤 40 💾 14 GB ⚙️ EZTV\n🇪🇸 / 🇬🇧 / 🇫🇷 / 🇩🇪 / 🇮🇹", ["Money Heist", "La casa de papel"], "es",
     {"es", "en", "fr", "de", "it"}, set(), set(), False),
    ("Torrentio\n1080p", "Kantara.2022.1080p.WEB-DL\n👤 8 💾 2.0 GB ⚙️ 1337x\nMulti Audio / 🇮🇳 / kannada / hindi", ["Kantara"], "kn",
     {"kn", "hi"}, set(), set(), True),
    ("Torrentio\n2160p", "Oppenheimer.2023.2160p.UHD.BluRay\n👤 99 💾 60 GB ⚙️ RARBG\n🇬🇧 / 🇮🇳 / 🇯🇵", ["Oppenheimer"], "en",
     {"en", "ja"}, {"hi"}, set(), False),
    # ---- Comet: "Languages: hi/ta", the globe for several unnamed languages
    ("[RD+] Comet 1080p", "📄 Vikram.2022.1080p.WEB-DL.mkv\n💾 3.2 GB 🔎 Zilean\n🌐 Languages: ta/hi/te", ["Vikram"], "ta",
     {"ta", "hi", "te"}, set(), set(), False),
    ("[TB] Comet 2160p", "📄 Dune.Part.Two.2024.2160p.mkv\n💾 22 GB\n🌎 Multi", ["Dune: Part Two"], "en", set(), set(), {"hi"}, True),
    ("Comet 720p", "📄 Leo.2023.720p.HDRip.mkv\nLanguages: hi", ["Leo"], "ta", {"hi"}, set(), set(), False),
    # ---- MediaFusion: "🌐 Hindi + Tamil"
    ("MediaFusion | ElfHosted 1080p", "📂 Jailer 2023 1080p WEB-DL\n💾 2.9 GB\n🌐 Hindi + Tamil + Telugu", ["Jailer"], "ta",
     {"hi", "ta", "te"}, set(), set(), False),
    ("MediaFusion 1080p", "📂 Queen of Tears S01E01\n🌐 Korean + English", ["Queen of Tears", "눈물의 여왕"], "ko", {"ko", "en"}, set(), set(), False),
    ("MediaFusion 4K", "📂 Kalki 2898 AD 2024 2160p\n🌐 Tel + Hin + Tam + Mal + Kan", ["Kalki 2898 AD"], "te",
     {"te", "hi", "ta", "ml", "kn"}, set(), set(), False),
    # ---- scene and Indian release names
    ("Remux", "Movie.2022.1080p.WEB-DL.Hindi.DD5.1.x264.ESub", ["Movie"], "te", {"hi"}, set(), {"en"}, False),
    ("Remux", "Salaar (2023) [Tam + Tel + Hin + Eng] 1080p WEB-DL", ["Salaar: Part 1 - Ceasefire", "Salaar"], "te",
     {"ta", "te", "hi", "en"}, set(), set(), False),
    ("Remux", "Avatar.The.Way.of.Water.2022.1080p.Dual Audio [Hindi ORG + English] DD5.1 ESubs", ["Avatar: The Way of Water"], "en",
     {"hi", "en"}, set(), set(), False),
    ("Remux", "KGF.Chapter.2.2022.1080p.KAN.rip.x264", ["K.G.F: Chapter 2"], "kn", set(), set(), {"kn"}, False),
    ("Remux", "Some.Film.2021.1080p.WEB-DL.x264-TEL", ["Some Film"], "en", set(), set(), {"te"}, False),
    ("Remux", "Night.Shift.2019.MAL.1080p.HDRip-ESP", ["Night Shift"], "en", set(), set(), {"ml", "es"}, False),
    ("Remux", "Drishyam.2.2021.1080p.AMZN.WEB-DL.Mal-Tam.DDP5.1", ["Drishyam 2"], "ml", {"ml", "ta"}, set(), set(), False),
    ("Remux", "Audio: Hin, Eng | Subs: Tam, Tel", ["X"], "en", {"hi", "en"}, set(), {"ta", "te"}, False),
    ("Remux", "Lucy.2014.1080p.BluRay.CHI.x264-GER", ["Lucy"], "en", set(), set(), {"zh", "de"}, False),
    ("Remux", "Amelie.2001.1080p.BluRay.FRE-DTS.x264", ["Amelie"], "fr", set(), set(), {"fr"}, False),
    # ---- subtitles are not audio
    ("Remux", "Squid Game S01 1080p NF WEB-DL Korean English Subs", ["Squid Game"], "ko", {"ko"}, set(), {"en"}, False),
    ("Remux", "Shogun.2024.S01E01.1080p.WEB.Multi Subs", ["Shogun"], "en", set(), set(), {"ja"}, False),
    ("Remux", "Train to Busan 2016 1080p Subtitles: English, Hindi, Spanish", ["Train to Busan"], "ko", set(), set(), {"en", "hi", "es"}, False),
    ("Remux", "Your.Name.2016.1080p.BluRay.HC.Korean", ["Your Name."], "ja", set(), set(), {"ko"}, False),
    ("Remux", "Bad.Movie.2020.1080p.WEB.English.SRT", ["Bad Movie"], "en", set(), set(), {"en"}, False),
    ("Remux", "A.Film.2020.1080p.WEB-DL.ENG.SDH.HI", ["A Film"], "en", {"en"}, set(), {"hi"}, False),
    ("Remux", "Le.Film.2020.VOSTFR.1080p", ["Le Film"], "fr", set(), set(), {"fr"}, False),
    # ---- language words that belong to the title
    ("Remux", "English.Vinglish.2012.1080p.BluRay.x264", ["English Vinglish"], "hi", set(), set(), {"en"}, False),
    ("Remux", "English Vinglish (2012) Tamil 720p", ["English Vinglish"], "hi", {"ta"}, set(), {"en"}, False),
    ("Remux", "The.French.Dispatch.2021.1080p.WEB-DL", ["The French Dispatch"], "en", set(), set(), {"fr"}, False),
    ("Remux", "Hindi.Medium.2017.1080p.WEB-DL", ["Hindi Medium"], "hi", set(), set(), {"hi"}, False),
    ("Remux", "Hindi Medium 2017 1080p Hindi + English DD5.1", ["Hindi Medium"], "hi", {"hi", "en"}, set(), set(), False),
    ("Remux", "The.German.2006.1080p", ["The Good German", "The German"], "en", set(), set(), {"de"}, False),
    # ---- labels seen on a real server: "(auto)" names, and audio vs subtitle flags marked with emoji
    ("Hindi (auto)", "Hindi", ["Drishyam: The Conclusion"], "hi", {"hi"}, set(), set(), False),
    ("🔥4K UHD", "🎬 Drive The Pretenders (2026)\n🎥 WEB-DL 🎞️ HEVC\n🎧 Atmos | DD+ 🔊 5.1 🗣️ 🇬🇧 / 🇩🇪📝 🇩🇪 / 🇨🇳 / 🇸🇦\n📦 12.1 GB",
     ["Drive - The Pretenders"], "de", {"en", "de"}, set(), {"zh"}, False),
    ("⚡ 4K", "💿 WEB-DL • HEVC (5.1)\n🎬 Drishyam The Conclusion (2026)\n💾 Size: 14.1 GB\n🌐 Hindi\n⚙️ Meteor",
     ["Drishyam: The Conclusion"], "hi", {"hi"}, set(), set(), False),
    # ---- other spellings
    ("Torrentio\n1080p", "Coco.2017.1080p.Latino.Dual\n🇲🇽 / 🇬🇧", ["Coco"], "en", {"es", "en"}, set(), set(), False),
    ("Remux", "Intouchables.2011.TRUEFRENCH.1080p", ["Intouchables"], "fr", {"fr"}, set(), set(), False),
    ("Remux", "Crouching.Tiger.2000.Mandarin.1080p", ["Crouching Tiger, Hidden Dragon"], "zh", {"zh"}, set(), set(), False),
    ("Remux", "Baahubali 2 (2017) Telugu + Hindi Dubbed 1080p", ["Baahubali 2: The Conclusion"], "te", {"te", "hi"}, set(), set(), False),
    ("Remux", "Sita Ramam 2022 Dual Audio 1080p", ["Sita Ramam"], "te", set(), set(), {"hi", "en"}, True),
]


def main():
    failed = 0
    for n, (name, desc, titles, orig, sure, hint, absent, multi) in enumerate(CASES, 1):
        got = audio.parse_stream(name, desc, titles, orig)
        langs = got["langs"]
        problems = []
        for l in sure:
            if langs.get(l, 0) < HIGH:
                problems.append(f"{l} should be confirmed, got {langs.get(l)}")
        for l in hint:
            if not (0 < langs.get(l, 0) < HIGH):
                problems.append(f"{l} should be a hint, got {langs.get(l)}")
        for l in absent:
            if l in langs:
                problems.append(f"{l} should be absent, got {langs[l]}")
        if multi is not None and got["multi_unknown"] != multi:
            problems.append(f"multi_unknown should be {multi}")
        if problems:
            failed += 1
            print(f"FAIL {n}: {desc.splitlines()[0][:60]!r}: {'; '.join(problems)}  -> {got}")
    parser_cases = len(CASES)

    # Two low-confidence streams confirm; one does not.
    one = audio.summarise([{"langs": {"hi": 0.4}}])
    two = audio.summarise([{"langs": {"hi": 0.4}}, {"langs": {"hi": 0.4, "en": 0.9}}])
    checks = [("one low stream is a hint", one["hi"] < HIGH), ("two low streams confirm", two["hi"] >= HIGH),
              ("a high stream confirms", two["en"] >= HIGH)]
    # Guesses.
    te = {"type": "movie", "lang": "te", "genres": [28], "votes": 900, "year": 2022}
    old_te = {**te, "year": 2009}
    anime = {"type": "tv", "lang": "ja", "genres": [16, 10759], "votes": 4000, "year": 2019}
    kdrama = {"type": "tv", "lang": "ko", "genres": [18], "votes": 800, "year": 2021}
    small = {"type": "movie", "lang": "fr", "genres": [18], "votes": 50, "year": 2020}
    checks += [("recent Telugu film -> Hindi 0.8", audio.prior(te, "hi") == 0.8),
               ("older Telugu film -> default", audio.prior(old_te, "hi") <= 0.15),
               ("anime -> English 0.85", audio.prior(anime, "en") == 0.85),
               ("anime -> Hindi 0.3", audio.prior(anime, "hi") == 0.3),
               ("Korean series -> English 0.6", audio.prior(kdrama, "en") == 0.6),
               ("small French film -> 0.05", audio.prior(small, "hi") == 0.05),
               ("original language -> 1", audio.prior(te, "te") == 1.0)]
    # Stored knowledge: a confirmation wins over the guess, streams that never mention it halve the guess.
    from app import db
    db.many("INSERT INTO title_audio(media_type, tmdb_id, lang, source, conf, ts) VALUES(?,?,?,?,?,?)",
            [("movie", 1, "hi", "remux", 0.9, 0), ("movie", 2, "", "remux", 6, 0), ("movie", 2, "en", "remux", 0.9, 0),
             ("tv", 1, "en", "mydublist", 0.9, 0)])
    av = audio.availability({("movie", 1): {**small, "id": 1}, ("movie", 2): {**te, "id": 2}, ("tv", 1): {**kdrama, "id": 1}}, ["hi", "en"])
    checks += [("stored confirmation", av[("movie", 1)]["hi"] == (0.95, True)),
               ("streams without Hindi halve the guess", av[("movie", 2)]["hi"] == (0.4, False)),
               ("type is part of the key", av[("tv", 1)]["en"][1] and not av[("tv", 1)]["hi"][1]),
               ("note only when confirmed", audio.note({"lang": "fr"}, av[("movie", 1)], ["hi"], {"hi": "Hindi"}) == "Hindi audio available"),
               ("no note from a guess", audio.note({"lang": "te"}, av[("movie", 2)], ["hi"], {"hi": "Hindi"}) == "")]
    # Stored preference formats, old and new.
    checks += [("old yes without list = languages watched", audio.dub_langs('{"enabled": true, "langs": []}', '{"hi": 1, "en": 0.5}') == ["hi", "en"]),
               ("old yes with list", audio.dub_langs('{"enabled": true, "langs": ["hi"]}') == ["hi"]),
               ("off", audio.dub_langs('{"enabled": false, "langs": ["hi"]}') == []),
               ("empty", audio.dub_langs("{}") == [] and audio.dub_langs(None) == [] and audio.dub_langs("not json") == [])]
    for label, ok in checks:
        if not ok:
            failed += 1
            print(f"FAIL: {label}")
    total = parser_cases + len(checks)
    print(f"{total - failed}/{total} passed ({parser_cases} stream labels, {len(checks)} other checks)")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
