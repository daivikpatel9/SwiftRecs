<p align="center"><img src="docs/banner.png" alt="SwiftRecs" width="520"></p>

# SwiftRecs

SwiftRecs is a self-hosted companion web app for a [Remux](https://github.com/lostb1t/remux) media server.
Remux is a Rust server with a Jellyfin-compatible API that streams through Stremio addons. SwiftRecs signs
people in with their existing Remux accounts, reads their watch history, and gives each of them personal
recommendations drawn from the whole TMDB catalogue, not just what is in a library. Any title it shows can
be started on one of that person's Remux devices, even when the title is in no library.

It is a single Docker container: a Python (FastAPI) server, a SQLite database and a plain JavaScript page.

What it does:

- Signs people in with their Remux username and password. There are no separate accounts.
- Builds a taste profile from a short setup (languages, moods, titles rated) plus everything Remux knows
  about what each person watched, favourited, rated or put on their watchlist.
- Recommends films and series from TMDB, explains each pick ("Because you liked ...", "Start of ...") and
  keeps the mix of languages close to what the person actually watches.
- Starts any title on an active Remux device ("Play on...") or opens it in the Remux web player.
- Tracks new episodes, franchise sequels and rewatches, and shows simple viewing statistics.

SwiftRecs never changes Remux catalogs, addons, collections or settings.

Status: early release (0.3.1). Read [Known limitations](#known-limitations-and-status) before relying on it.

## Screenshots

| | |
|---|---|
| ![Home: picks for you](docs/screenshots/home.jpg) Home, with a featured pick and personal rows | ![Title page](docs/screenshots/title.jpg) Title page, with play, rating and trailer |
| ![Discover by mood](docs/screenshots/discover.jpg) Discover by mood | ![Franchise in watch order](docs/screenshots/franchise.jpg) A universe in watch order |
| ![Your stuff](docs/screenshots/your-stuff.jpg) Your stuff: franchises you follow | ![Person page](docs/screenshots/person.jpg) Director and actor pages |

Posters and photos shown are supplied by TMDB.

## Contents

- [Features](#features)
- [How recommendations work](#how-recommendations-work)
- [Dubbed titles](#dubbed-titles)
- [Connected TVs and remote](#connected-tvs-and-remote)
- [How SwiftRecs talks to Remux](#how-swiftrecs-talks-to-remux)
- [Install](#install)
- [Updating, data and backup](#updating-data-and-backup)
- [Privacy](#privacy)
- [Known limitations and status](#known-limitations-and-status)
- [Development](#development)
- [Licence](#licence)
- [Credits](#credits)

## Features

### Sign-in and setup

- **First-run setup screen.** Until SwiftRecs is configured, opening it shows a setup form: Remux address,
  Remux API key, TMDB API key, and an optional address for reaching Remux from outside your home. "Test and
  save" checks that Remux accepts the key and that TMDB accepts its key before anything is stored.
- **Sign in with Remux credentials.** The password is passed to Remux once and never stored. SwiftRecs keeps
  the Remux access token it gets back and sets its own session cookie (HTTP-only, valid for a year).
- **SwiftRecs has its own admin role.** The first person to sign in becomes the admin. Admins can make or
  remove other admins from the admin panel; there is always at least one. Being a Remux administrator does
  not make someone a SwiftRecs admin.
- **Profile and preferences.** Clicking your avatar opens a profile page with sign out. A Preferences page
  edits everything chosen during setup: languages, dubbed content and moods.
- **Important actions ask first.** Signing out, changing admins, changing the connection and removing a list
  all need confirming; resetting someone's taste requires typing their name.

### Taste profile

A three-step setup runs the first time someone signs in (skipped if Remux already holds enough history):

1. **Languages.** Tap a language once for "sometimes" or twice for "a lot". Sixteen languages are offered:
   English, Hindi, Tamil, Telugu, Malayalam, Kannada, Bengali, Marathi, Punjabi, Korean, Japanese, Spanish,
   French, German, Italian and Chinese.
   **Dubbed titles.** For each language you chose there is a switch, "Hindi — also show titles dubbed into
   Hindi". Switch it on to also get titles made in other languages that are available with Hindi audio (see
   [Dubbed titles](#dubbed-titles)). Off by default.
2. **Mood groups.** Pick any of fourteen groups such as "Edge-of-seat thrillers", "Feel-good comedy" or
   "True stories & history", each shown with three example posters in your languages.
3. **Rate titles you have seen.** Well-known titles in your languages and moods, with **Loved it**, **Liked
   it**, **It was fine**, **Not for me** or **Haven't seen**. A search box finds anything else. After a few
   loves, "Show me more" mixes in titles similar to them.

Later, the **My taste** page shows your language mix and genre scores, lists what you loved, liked and
rejected, and lets you rate more titles, revisit languages and moods, or rebuild your picks. **Rate from my
history** lists everything you watched in Remux (or marked as watched) that you have not rated yet.

### Home tabs

**For you**

- **Continue watching**, read live from Remux: unfinished films and episodes, the next episode of series in
  progress, and series where you have told SwiftRecs which episode you are up to.
- **Top movie picks for you** and **Top series picks for you**, with a large "Top pick" banner.
- **Seen any of these?** A strip of titles to rate in place, so the profile keeps improving.
- **Because you liked ...** rows (up to four) built around individual titles you liked.
- **Worth a rewatch**: titles you clearly liked that fit your current taste and that you have not watched in
  the last four months.
- **Hidden gems**: highly rated, lesser-known titles that fit your genres.
- **Something different** and **Outside your usual, familiar in feel**: titles outside the genres or languages you
  usually pick, the first chosen by what people with your taste rate, the second by pacing and tone close to your
  favourites. One such "stretch" pick, labelled as one, also sits in each of the two top rows.
- **More in (language)** rows when two or more languages each make up a real share of your taste.
- With no taste information at all, a single "Popular right now" row.

**New releases**: new films and series from the last ten weeks in your languages, ordered by your taste, and
films coming out in the next ten weeks sorted by date. With any dub language chosen, releases in all languages are included.

**Your stuff**: new episodes (last six weeks) of series you watch, the newest unseen film in each franchise
you have started, earlier films you missed from those franchises, "Been a while" picks to revisit, upcoming
episodes and sequels, your Remux watchlist, and chips linking to your franchises with "seen X of Y".

**Trailers**: YouTube trailers for new releases, upcoming films and your top picks, played in an overlay.

**Stats**: a range switch (all time, this year, 90 days, 30 days) over hours watched, viewings, different
titles, days with a viewing and longest and current streaks; charts of viewings per month, by day of the week
and by time of day; a 26-week viewing calendar; ranked genres, languages, decades and how you rate; the actors
and directors you keep coming back to, with photos; and Most rewatched and Recently watched rows. Hours and
the time charts count viewings played in Remux or logged by hand.

Cards in most rows have quick buttons: **Mark as watched** (hides the title without calling it a favourite)
and **Not for me**.

### Title pages

- Backdrop, poster, year, runtime or season count, language, series status and network, TMDB score, genres.
- **Play on...** lists your Remux devices that accept remote control and starts the title there.
  For a series it starts on the episode after the one you said you are up to, otherwise on Remux's next-up
  episode or the first unwatched one.
- **Connected TVs.** Pair an Android TV or Apple TV once, and "Play on..." can switch it on, open the media app
  and start the title without the TV remote. See [Connected TVs and remote](#connected-tvs-and-remote).
- **Open in Jellyfin** makes sure Remux knows the title and opens its page in the Jellyfin web player that Remux
  serves. **Open in Remux** does the same in Remux's own web player, and **Open in Moonfin** opens it in the Moonfin
  app on the same device. Admins choose which of the three are shown.
- **Mark as watched**, **Loved it**, **Liked it**, **Not for me**. Loving or liking an unwatched title also
  marks it as watched.
- **Which parts?** (once you have watched or rated it): single out the story, cast, direction, genre or language,
  and how it felt (pacing, tone, tension, humour, emotion, plot, violence, each shown with where this title sits,
  such as "Pacing (slow)"). Press once for liked, twice for not for me. Picks then carry forward only the parts
  you liked.
- **Trailer**, embedded.
- **Your activity**: everything SwiftRecs knows about you and this title (watched in Remux, favourite,
  rated, rewatched, your own ratings) with dates.
- **Watch counter**: "How many times have you watched this?" with a minus/plus stepper and a month and year
  picker for the last viewing. Viewings that came from Remux cannot be removed here. For series it counts
  full watch-throughs, and episode plays logged from Remux are summarised.
- **Which episode are you up to?** (series only): choose season and episode. This sets where Play starts,
  puts the series in Continue watching, and counts as a like that grows the further in you are.
- **Cast** (linking to people pages), director or creators, links to the franchise or shared universe the
  title belongs to, and **More like this**.

### People pages

An actor's or director's photo, short biography, birth and death dates, and filmography (directing credits
for directors, acting credits otherwise). Talk shows, news and "as themselves" appearances are left out.
Sort by newest, oldest, most popular, highest rated or best for you; filter to films or series. Titles you
have seen are badged.

### Franchises and shared universes, in watch order

Every TMDB film collection has a page listing all its films in release order, numbered, with your progress
("7 of 12 watched"), a **Next up** badge and the number still to come. Tick a poster to mark it as watched.
Long franchises are split into eras.

Shared universes are defined in the code: Marvel Cinematic Universe (grouped by phase), DC Extended Universe,
DC Universe, Star Wars, Wizarding World, Middle-earth, X-Men, MonsterVerse, Cop Universe and the Lokesh
Cinematic Universe, and others. Universe pages can include TV series, and larger ones can also be viewed
grouped by film series. Universes made almost only of series (Game of Thrones, The Boys) always show them.

### Discover

- **By mood**: tap moods ("Make me laugh", "Edge of my seat", "Mind-bending" and others), then narrow by
  movie or series, length, era, kind ("Crowd favourites", "Hidden gems", "Critically loved") and language.
  Results update on each tap, skip what you have watched, and are ordered by your taste.
- **By filters**: type, sort (best for me, popular, highest rated, newest), year range, minimum rating,
  length, genres (match any or all), original language, and "Hide what I have watched".

Search in the header looks up any film or series on TMDB.

### Catalogs

- **Remux libraries** you can see in Remux (your own Remux permissions apply), shown as poster grids.
- **Universes**, linking to the universe pages above.
- **My lists**: add any public [MDBList](https://mdblist.com) list by its address. Lists are personal; only
  the person who added a list sees it.

### History

Everything SwiftRecs knows about what you watched and rated, newest first, with a filter per source
(watched in Remux, favourite, Remux watchlist, in progress, stopped early, rated in Remux, your feedback,
marked as seen, episode you are up to, and so on). The **Rewatched** filter lists titles watched more than
once with every known date, and series with episodes played more than once.

### Admin panel

For SwiftRecs admins only:

- The Remux connection, with **Change connection** (the setup form again; saved keys can be left blank to keep
  them) and **Read history now**.
- **Rebuild everyone's picks**, and the number of cached TMDB lookups.
- The webhook address for instant updates, with how many events have arrived.
- Everyone on the Remux server: role, taste setup state, titles watched and rated, viewings logged, languages,
  when their history was last read, **Make admin** / **Remove admin**, and **Reset taste** (clears their
  languages, taste groups, dub choice, every rating, watchlist and seen mark, and every logged viewing; their
  Remux history is read again on the next sync, but only the latest play date of each title comes back).

### Undo

Marking a title as watched, "Not for me", and changing a rating all show a short message with an **Undo**
button.

## How recommendations work

All of this lives in `app/engine.py`. Recommendations are rebuilt when a person's taste data changes, and
otherwise cached for up to 12 hours.

### 1. Signals

Every piece of evidence about a person and a title is stored as a signal with a weight from -1 to 1.

| Signal | Weight |
| --- | --- |
| Loved it / Liked it / It was fine / Not for me | 1.0 / 0.75 / 0.1 / -0.8 (a "Liked it" saved before 0.3.2 as 0.6 counts as 0.75) |
| Marked as watched in SwiftRecs | 0.3 |
| "Up to episode ..." (series) | 0.25 to 0.85, higher the further in |
| Film watched in Remux | 0.7, or 0.9 if Remux shows more than one play |
| Series watched in Remux | 0.2 + 0.07 per episode played, up to 0.9 |
| Favourite in Remux | 0.6 (added to what else is known about the title) |
| On the Remux watchlist, or saved to the watchlist here | 0.4 |
| Rated in Remux | the Remux rating mapped onto -1..1 |
| Film more than half watched | 0.3 |
| Film stopped before halfway and not resumed for two weeks | -0.4 |
| Rewatched (two or more logged viewings) | 0.4 + 0.1 per viewing, up to 0.8 |

The signals for one title are combined into a single weight:

- If the person rated it directly (in SwiftRecs or in Remux), the latest direct rating wins. A positive
  rating gets +0.15 if the title is also a Remux favourite and +0.15 if it was rewatched.
- Otherwise the signals are added up and capped to -1..1, then faded with age: half of the weight is kept
  for good and the other half halves every year, so old viewing still counts. Direct ratings do not fade.

Remux does not say when something was favourited or added to the watchlist, so those signals carry the date
SwiftRecs first saw them (or the last play date the first time), and fade like viewing does.

Titles with a combined weight above 0.15 become positive seeds, below -0.15 negative seeds. TMDB is asked
about the strongest 40 and 20; the film model reads all of them. Anything the person has watched, rated or
dismissed is never recommended. A title that is only on a watchlist (or a favourite marked "not watched") can
shape the picks but is never named in "Because you liked".

### 2. Taste summary

- **Genre affinity**: each seed spreads its weight over its genres, every mood group picked adds 0.8 to its
  genres, and the result is scaled so the strongest genre is 1. TV genres such as "Action & Adventure" are
  folded into film genres so one profile covers both.
- **Language share**: a blend of the languages the person chose and the languages of what they liked. While
  they have fewer than five positive seeds the stated languages dominate; after that both count equally.

### 3. Candidates

- **TMDB recommendations** ("people who liked this also liked") for every positive seed, two pages for the
  top 15 seeds. A candidate earns credit from each seed it appears under, more for higher-ranked appearances.
  Recommendations for negative seeds subtract credit.
- **A trained film model** (included in the image, switchable by an admin; see
  [The trained film model](#the-trained-film-model)). An item-to-item model (EASE with side information) trained
  offline on the 32 million ratings of the MovieLens dataset plus TMDB genres, keywords, language, director and
  cast. It records "people who liked film A also liked film B" for about 14,500 films (45 strong and 10 weak
  negative links each). It reads every film the person rated or watched. A film's model score is the sum of its
  links from the person's liked films (disliked films only push their close neighbours down), plus twice its
  single strongest link, so "very like one film you love" beats "a little like many"; it is then divided by
  1 + (links into that film / median links into a film), so the few hundred films linked from almost everything
  do not crowd out closer matches. About 2,500 of its films (2021 to 2026 releases and regional titles) have no
  MovieLens ratings and are linked by genres, keywords, cast and director instead, which is weaker evidence: in
  an offline test, ranking such films by TMDB vote count alone found more of people's hidden likes than these
  links did, so for new releases popularity and reviews still carry most of the weight. The server never trains
  anything: it reads a 26 MB table. In an offline test on held-out MovieLens users the shipped table found 48% of
  hidden liked films in its top 50. Retrain with
  `python -I tools/train_ease.py --data ml-32m.zip --hybrid --recent --side-fallback 0.5`.
- **A series table** (`model/series-sim.sqlite`, same admin switch). There is no public ratings set for series, so
  this is content only: for about 7,000 series, the 40 most alike by keywords, creators, cast, genres and language
  (each tag weighted by how rare it is), and for each film the model knows, the 15 closest series. It brings in up
  to 150 series TMDB's lists did not, and a series it backs may climb to 80% of the best TMDB-backed one. Built
  with `python tools/train_series.py`.
- **A feel table** (`model/feel.sqlite`, same admin switch): where a title sits on ten scales (pacing, tone,
  tension, humour, complexity, emotion, violence, visual style, realism, dialogue or action) and a 32-number
  "feels like" vector, for about 28,000 films and series. Films up to 2019 are scored from the MovieLens Tag
  Genome; newer films and all series are estimated from their TMDB descriptions (ridge regression on TF-IDF with
  truncated SVD plus keyword and genre indicators; held-out rank correlation 0.56 to 0.76 per scale) and count
  70% as much. A person's preference on each scale comes mildly from what their liked titles share and strongly
  from parts they single out; it moves a score by at most 0.2. Built with `python -I tools/train_feel.py`.
- **Same-language thematic neighbours** for the top 20 seeds: TMDB titles in the seed's original language
  that share its keywords and first genre, rated at least 6.2. TMDB's audience data is thin for regional
  cinema, so this keeps "Because you liked" useful for those titles.
- **Discovery** in up to four of the person's main languages and four strongest genres, for films and series:
  well-known titles rated 6.5 or more, and a separate "hidden gem" search for titles rated 7.2 or more with
  a modest number of votes.

### 4. Quality floor

A candidate must have a poster, at least 30 votes, be released already, and have a shrunk rating of at
least 6.35. The shrunk rating pulls a title's TMDB score towards 6.4 as if 300 extra votes had been cast,
so a 9.0 from a dozen voters is not trusted like an 8.0 from thousands.

### 5. Score

```
audience credit = TMDB credit                       (series, and films the model does not know)
                = max(TMDB, min(best TMDB, best TMDB x coverage x model + 0.25 x TMDB))
                                                    (films the model knows)

score = 1.0 x audience credit   (scaled per films/series by the mean of the best three, capped at 1)
      + 0.4 x genre fit
      + 0.25 x quality x fit    (shrunk rating around 6.4; for well-reviewed titles "fit" is
                                 min(1, 2 x credit + genre fit), so reviews only help titles that
                                 already suit you; poor reviews always count in full)
      + language term           (up to +0.3 for your main language;
                                 -0.25 for a language you do not watch; with dub languages chosen,
                                 the expected value over "a dub exists" - see Dubbed titles)
```

"model" is the film model's score scaled so the best three average 1. "coverage" is the share of the person's
liked evidence (films and series) that the model can read: someone whose likes are mostly series or regional
films it does not know gets mostly TMDB's picks. Mixing the model in never lowers a film below its TMDB credit
and never lifts it above the best TMDB credit, so films the model knows cannot push out the rest (including
the person's other languages).

### 6. Franchise watch order

Every film candidate is checked (details for the best 250 are fetched, the rest read from cache), so no row
shows a later part before the first one you have not seen. Entries of the same TMDB collection are collapsed
to one card:

- For a story told in order, the first film, or the next one you have not seen
  ("Start of ...", "Next for you in ...").
- For franchises whose films stand on their own (a built-in list such as Mission: Impossible and James Bond,
  or long action, thriller, crime, comedy or horror series), the strongest unseen film, leaning slightly
  towards newer ones ("A high point of ... that works on its own").
- Team-up films (Avengers, Justice League) are replaced by the first unseen film of their universe until
  you have seen at least four films from it.

If the film to start with is below the quality floor, the card is shown only when a part of the series is
good enough for your top 30 film picks and the starting film is not outright poor (shrunk rating 5.6 or more);
otherwise the series is left out. Order is release order; there is no in-story chronology.

### 7. Rows, language calibration and diversity

The top picks rows are filled greedily from the best-scoring candidates. Each pick is penalised if its
language would push that language's share of the row well past the person's own share, and if its main genre
already appeared in the last four picks. "Because you liked" rows require a shared genre and a shrunk rating
of at least 6.7 and prefer the seed's language; for a film the trained model knows, its closest films come
first and TMDB's list fills the rest. "Something different" uses TMDB's lists only. Each pick carries a short
reason.

The same scoring formula orders New releases, the release tracker and Discover results (when sorted "best for
me"), and is the "Best for me" sort on people pages. For titles outside the prepared rows, the person's film
model scores for up to 4,000 films are kept with their cached picks, so these pages get the same audience
credit.

### Anime as a taste

TMDB has no anime genre; anime here means Japanese-language animation. It is a taste of its own, not a language:
it is on when the person picks the Anime group or has liked two anime titles. Then anime is never penalised
for being in Japanese (its language term is at least +0.12), the language balance of each row allows anime at
least 15%, and two rows are added: "Anime series for you" and "Anime films for you". Liking anime does not
make other Japanese titles appear.

### Discover by mood

Each mood is a TMDB genre, a set of TMDB keywords, or both ("Chill and easy" and "Feel-good" are tone keywords;
for series, moods whose genre series lack, such as Thriller or Horror, use keywords). Moods combine with AND:
every chosen mood must hold, so the page allows three at most. Light moods leave out genres that clash ("Chill
and easy" excludes horror, thriller, war and action unless another chosen mood asks for one), and "Witty and
fun" also needs Comedy. If fewer than six titles match everything, each mood is left out in turn and the best
result is added with a note saying which mood was dropped. TMDB's 40-vote floor is lowered to 10 and then 3
for series and non-English languages when it leaves fewer than a dozen titles; when a single mood still has
fewer than six titles in the chosen languages the answer says so (languages are never widened silently).
Results skip what you have watched and are ordered by your score.

### Release tracker

Every film and series released in the last 45 days or coming in the next 90, in up to five languages (your
own by default), grouped by week, small releases included (no vote or popularity floor; "notable" keeps the
better known ones). Dates are TMDB's first release anywhere for films and first episode for series. New
seasons (season 2 onwards) of series you watch, liked or track are added with "Season N" as the reason; the 40
most relevant series are checked, 12 not yet cached fetched per visit, each cached for a day. Titles on your
watchlist always show when their date falls in the window. Sort by date or by your score. Each visit makes at
most about 40 TMDB requests, all cached for eight hours; where a language has more releases than that allows,
the answer marks it as partial.

### The trained film model

The film model (`model/ease-hybrid.sqlite`), the series table and the feel table ship in the image and are on by
default. An admin can switch all three off for everyone under Admin; picks are then exactly as without the model, and everyone's picks rebuild either
way. A replaced model file is picked up without a restart; a missing, empty or broken file counts as "no
model".

## Dubbed titles

"Dubbed into Hindi" means: you are happy to watch a title made in another language (a Telugu film, a Korean
series, an anime) with Hindi audio. You choose this per language under Preferences (and in first-run setup).
People who choose no dub languages get exactly the same picks as before.

**Where the knowledge comes from**, strongest first:

1. **Your server's streams.** When someone opens or plays a title through SwiftRecs, and for titles people have
   watched on the server, SwiftRecs later reads the stream labels Remux has already stored for it
   (`GET /remux/streams/{id}`, read-only: it never refreshes streams or calls addons) and picks out the audio
   languages they name ("Hindi + Tamil", flags, "Dual Audio"...), ignoring subtitles and words that are part of
   the title. It is read again after 14 days when the title page is opened.
2. **Anime dub lists.** English and Hindi anime dubs from [MyDubList](https://mydublist.com), refreshed weekly
   (set `DUB_LISTS=false` to switch this off). They are matched to titles through TVDB and IMDb ids, so a title
   counts once its page has been opened, and some long-running series are not matched at all.
3. **A guess** otherwise, from the original language, kind and popularity: recent Telugu, Tamil and Kannada
   films are usually dubbed into Hindi, popular anime into English, and so on. The table is `PRIOR_RULES` in
   `app/audio.py`; it is deliberately cautious.

**What you see.** A likely dub counts towards the language you would watch it in, and a "Dubbed in Hindi for
you" row appears on Home when there are enough. "Hindi audio available" appears on cards and title pages only
when it has been confirmed (1 or 2 above), never from a guess, and the title page lists every confirmed audio
language with where it was seen.

**Limits.** Knowledge is learned only for titles someone has opened or watched; everything else is a guess, and
a guess can be wrong. SwiftRecs does not choose the audio track: Remux does. Set your preferred audio language
in your Remux user settings (playback / audio language preference) so the dub you want plays.

## Connected TVs and remote

"Play on..." normally needs the app on the TV to be open already. A connected TV removes that step.

**How well tested.** Apple TV has been tested on a real device. Android TV has been tested on an NVIDIA Shield with
network debugging switched on (connecting, opening apps, one-tap play with JellyWatch and Wholphin), but far less
than Apple TV, and opening apps without network debugging is untested: Android TV is experimental for now. Samsung
TV is not offered yet.

**Connecting.** Under Me, TVs, choose Connect a TV. SwiftRecs looks for Android TVs and Apple TVs
on your network and lists them; pick one, or type its IP address. The TV shows a code to type
into SwiftRecs (an Apple TV shows two, one after the other). SwiftRecs then knows how to reach that TV and which app to open on it.

**Playing.** Choose the TV under "Play on...". SwiftRecs switches it on if needed, opens the app, waits for the
app to appear in Remux and starts the title. From a TV that is off this takes roughly 10 to 30 seconds, and the
page shows each step. The first time, it also learns which Remux device the TV is.

**Personal and shared.** A TV you connect is yours alone. An admin can instead connect a TV to share and choose
who may use it. A shared TV never appears for someone by itself: each person switches it on under Me, TVs, and
can switch it off again. Whatever plays on a shared TV counts as watched for the account the TV's app is signed
in to, exactly as if it had been started with the TV remote.

**Whose account.** Playback always uses whichever account the app on the TV is signed in to: Remux cannot switch
the user on the TV. When that is someone else, SwiftRecs says so ("Playing on Living room as Ann"). If another
player app is already open on the same TV, "Play on..." also offers it ("Use Moonfin (open now)"). On an Apple TV
with several people set up, each person chooses their own profile under Me, TVs, Apple TV profile, and SwiftRecs
picks it when it wakes the TV, so it does not stop on the who-is-watching screen.

**Now playing and remote.** While something plays on one of your devices, a bar shows it with pause and skip.
The remote screen adds a seek bar, next and previous, stop and volume. For a connected TV it also has a power
button, arrows, back and home, and works when nothing is playing.

**Home Assistant.** Create an access token under Me, TVs and Home Assistant can read each TV's state and what
it is playing, and send any remote command, including "play this title on that TV". See
[docs/HOME-ASSISTANT.md](docs/HOME-ASSISTANT.md).

What to expect:

- **Android TV and Google TV** use the same remote protocol as the Google TV phone app. Fire TV is not supported.
  Waking works when the TV keeps its network on in standby; some sets need a setting for that ("Screenless
  service" on TCL, "Remote start" on Sony; on an NVIDIA Shield turn off both options under Remotes and
  accessories, Simplified wake buttons).
- **Opening an app on Android TV.** Since a Play Store update in August 2026, Android TVs refuse "open this app by
  name" from any remote. Without extra setup SwiftRecs uses the app's own link (Moonfin, Streamyfin) or opens the
  app's Play Store page and presses OK on Open. For a direct, more reliable launch, switch on "Open apps with
  network debugging" for that TV: on the TV open Settings, Device Preferences, About, press Build seven times,
  then switch on Network debugging under Developer options, and approve the prompt. Use it only on a home
  network you trust.
- **JellyWatch and Wholphin** (Android TV) need network debugging switched on for that TV. JellyWatch is started
  fresh each time and its highlighted profile, the last one used, is picked. Wholphin is opened directly on the
  title as the person who pressed play, provided they are signed in to Wholphin on that TV and their profile has no
  PIN.
- **Apple TV** needs Settings, AirPlay and HomeKit, Allow Access set to "Anyone on the Same Network" if no code
  appears.
- **The app on the TV must accept play commands.** Jellyfin for Android TV, Moonfin and Streamyfin do.
  Swiftfin, Infuse and Rivulet do not: SwiftRecs can still switch the TV on, open the app and act as the remote.
- The container reaches TVs by IP address over the normal bridge network. Give each TV a fixed address in your
  router so it does not change.

## How SwiftRecs talks to Remux

SwiftRecs uses Remux's Jellyfin-compatible API.

**Reading.** With the Remux API key, SwiftRecs lists Remux users and reads each user's played films, played
episodes, part-watched films, favourites, watchlist and ratings. This runs for every user on start and then
every 15 minutes, so recommendations are ready the first time someone signs in. Titles are matched to TMDB
by their TMDB id, or by IMDb id through TMDB. Remux only keeps the latest play date per title, so SwiftRecs
records each new play date it sees to build a viewing history from installation onwards. Continue watching,
the Catalogs page and device lists are read live with the signed-in person's own Remux token.

**Titles that are in no library.** For "Play on..." and "Open in Jellyfin", SwiftRecs:

1. asks Remux whether it already knows the title by TMDB or IMDb id;
2. if not, searches Remux by name (and by the original title for regional films), and picks the result
   whose TMDB or IMDb id matches; an exact name and year match is used only when the result has no
   conflicting id;
3. opens that result once, which makes Remux store it, exactly as when a person opens a search result in a
   Remux client. From then on the title has a permanent Remux id.

**Remote play.** SwiftRecs lists active Remux sessions that support remote control (people see their own
devices only, whatever their role), sends a "play now" command through the sessions API, and then
watches the session for about 12 seconds to confirm that playback really started, because Remux accepts the
command even when the device is not listening.

**Playback control.** The now-playing bar and remote send pause, seek, next, stop and volume commands through
the same sessions API. People can control only their own devices and the connected TVs they have switched on.
Nothing is stored in Remux by any of this.

**Optional webhook.** For immediate updates, add a webhook in the Remux dashboard for the `PlaybackStop` and
`UserDataSaved` events, sending all properties as JSON, to:

```
http://SWIFTRECS-HOST:3233/webhook/remux?secret=SECRET
```

The full address, including the secret, is shown on the Admin page. The secret is generated on first start
and kept in the `webhook_secret` file in the data folder. Each event triggers an immediate re-read of that
user's history and is logged; a film played to the end twice or more counts as a rewatch.

**Stream labels.** To learn which audio languages a title has (see [Dubbed titles](#dubbed-titles)), SwiftRecs
reads the stream labels Remux has already stored with `GET /remux/streams/{id}`. That call only reads; SwiftRecs
never asks Remux to look up streams for this.

**What it changes.** Apart from signing users in and out, opening a searched title once (above) and sending
play commands, SwiftRecs only reads. It never changes Remux catalogs, addons, collections or settings.

## Install

You need a running Remux server, a Remux API key (create one in the Remux dashboard under API keys) and a free
TMDB API key (the v3 key from your TMDB account settings).

### Unraid

Using the template file:

1. Copy `unraid/swiftrecs.xml` to `/boot/config/plugins/dockerMan/templates-user/` on the server.
2. In the Docker tab choose **Add Container** and pick the SwiftRecs template.
3. Apply.

Or manually with **Add Container**:

| Setting | Value |
| --- | --- |
| Repository | `ghcr.io/daivikpatel9/swiftrecs:latest` |
| Port | container port `3233` (TCP), host port of your choice |
| Path | container path `/data`, host path e.g. `/mnt/user/appdata/swiftrecs` |

Then open `http://SERVER-IP:3233`.

### Docker

```
docker run -d --name swiftrecs \
  -p 3233:3233 \
  -v /path/to/swiftrecs-data:/data \
  --restart unless-stopped \
  ghcr.io/daivikpatel9/swiftrecs:latest
```

Images are published to `ghcr.io/daivikpatel9/swiftrecs` with the tag `latest` and a version tag (for
example `0.3.1`). The image has a built-in health check on `/api/health`.

### First-run setup

Open the web interface. The setup screen asks for:

| Field | Notes |
| --- | --- |
| Remux address | The address SwiftRecs uses to reach Remux, e.g. `http://REMUX-HOST:PORT`. `http://` is added if left out. |
| Remux API key | Lets SwiftRecs read watch history for every user. |
| TMDB API key | The free v3 key. Supplies posters, details, recommendations and discovery. |
| Remux address from outside your home | Optional. Used for "Open in Jellyfin" links. Defaults to the Remux address. |

"Test and save" checks both keys. After that, everyone signs in with their Remux username and password.
Until setup is complete the form is open to anyone who can reach the port; afterwards only SwiftRecs
admins can change it (Admin, Change connection).

Two optional keys add outside scores, both entered in the admin panel:

- An **MDBList API key** adds Rotten Tomatoes critics and audience scores to posters, the home banner and
  title pages (and IMDb and Metacritic on title pages).
- An **OMDb API key** adds IMDb and Metacritic numbers on title pages when there is no MDBList key. OMDb no
  longer provides Rotten Tomatoes scores.

Without either, only the TMDB star rating is shown.

### Optional environment variables

None are required. The connection settings entered on the setup screen are stored in the database and take
precedence; the matching environment variables are only used while a setting is empty.

| Variable | Default | Purpose |
| --- | --- | --- |
| `REMUX_URL` | | Remux address |
| `REMUX_EXTERNAL_URL` | `REMUX_URL` | Remux address used for "Open in Jellyfin" links |
| `REMUX_API_KEY` | | Remux API key |
| `TMDB_API_KEY` | | TMDB v3 API key |
| `SYNC_MINUTES` | `15` | How often Remux history is read for all users |
| `WEBHOOK_SECRET` | generated | Fixed webhook secret instead of the generated one |
| `APP_NAME` | `SwiftRecs` | Name shown in the interface |
| `PORT` | `3233` | Port the server listens on inside the container |
| `DATA_DIR` | `/data` in the image | Where the database and webhook secret are kept |

### Importing from Netflix

On the Imported page each person can upload their own Netflix viewing-history file (Account, profile, Viewing
activity, "Download all"). Titles are matched to TMDB by name, the person reviews the matches, and the chosen ones
are saved as watched. The import can be removed again. Nothing is sent to Netflix; the file is read by SwiftRecs.

## Updating, data and backup

**Updating.** Pull the new image and recreate the container (on Unraid, update it from the Docker tab).
Your data stays in `/data`. Cached recommendations are rebuilt after every restart, and browsers are
told to re-check the page files, so a new version shows up straight away.

**Data.** Everything lives in the `/data` folder:

- `swiftrecs.db`, a single SQLite database (with its `-wal` and `-shm` companion files while running);
- `webhook_secret`.

**Upgrades.** The database carries a version number. When a new version needs to change it, SwiftRecs first
writes a copy to `/data/swiftrecs.backup-before-vN.db` (the three most recent are kept) and then upgrades in
place. A build that finds a database from a newer version stops with a message instead of touching it.

**Backup.** Stop the container and copy the `/data` folder. Copying only `swiftrecs.db` while the container is
running may miss recent changes that are still in the `-wal` file.

## Privacy

**Stored in `/data`:**

- Connection settings, including the Remux API key and the TMDB key, in plain text in the database.
- For each Remux user: id, name, admin flag, chosen languages, dub preference and mood groups.
- Sign-in sessions, each holding the person's Remux access token. Passwords are never stored.
- Taste signals (watched, favourites, ratings, feedback) and the viewing log, keyed by TMDB id.
- Webhook events, including a copy of each event payload (up to 4,000 characters).
- Group watch parties: each party's name, invite code, seats, members, the moods they chose and their votes.
  People in a party see how well a title suits each member, never anyone's history or ratings, unless a member
  switches on "Let my parties name titles I liked". A host can seat another person on the server without an
  invite: that person is marked Temporary, sees the party in their own list and can leave. For a temporary
  member the party keeps a copy of their taste from the day they were added, removed when they join or leave.
  Party votes are kept apart from everyone's own history and ratings.
- Personal MDBList list addresses, a cache of TMDB responses, cached recommendations, an IMDb-to-TMDB id map
  (which also remembers which Remux item each title is) and the audio languages known for titles.

**What leaves the server:**

- **TMDB** (`api.themoviedb.org`): requests for title details, recommendations, discovery, search and
  keywords, sent with your TMDB key. Requests carry title ids (including IMDb ids read from Remux), search
  text typed in SwiftRecs and filter values; no user names or account details.
- **MDBList** (`mdblist.com`): only if someone adds a list; the server fetches that public list.
- **Remux**: only the server you configured.

**What each viewer's browser loads from elsewhere:**

- Poster, backdrop and profile images from `image.tmdb.org`.
- Trailers as YouTube embeds from `www.youtube-nocookie.com`, and trailer thumbnails from `i.ytimg.com`
  when a title has no backdrop.

There is no analytics or telemetry in the code.

## Known limitations and status

- **Remote play to a real device has not been verified end to end.** The play command and its confirmation
  check are implemented, but have not been confirmed on a physical TV or phone app.
- **Connected TVs are new and tested against stand-ins, not yet against real hardware.** Pairing, waking and
  app launch rely on the `androidtvremote2` and `pyatv` libraries; behaviour differs between TV models.
- **The container has been built but mainly exercised as a plain Python process** during development.
- **The phone layout is checked in a desktop browser emulating a phone, not on real devices.** It has a
  bottom tab bar and can be added to the home screen as a full-screen app; offline use and notifications are
  not included.
- **Mood search is rule-based, not AI.** The Discover mood options map to genres, length, era and rating
  filters.
- **Franchise order is release order.** There is no in-story chronology.
- **Rewatch history from before installation cannot be recovered.** Remux keeps only the latest play date, so
  rewatches are counted from the day SwiftRecs starts watching (and more reliably with the webhook). Earlier
  viewings can be added by hand with the watch counter on a title page.
- **Audience data stops in 2023 and covers films only.** Newer films are in the film model through their
  genres, keywords and cast, and series through the series table, but both are matched by what a title is about,
  not by who liked it, so those links are weaker.
- **Feel values are estimates for series and for films after 2019**, typically 15 to 20 points off on a 0 to 100
  scale, and wrong where a description misleads.
- **Setup is open until it is done.** Complete the first-run setup right after starting the container.
- Only titles that Remux can find through its metadata sources can be played; if Remux cannot find a title,
  "Play on..." and "Open in Jellyfin" report that.
- Built-in shared universes and the list of stand-alone franchises are fixed in the code.

## Development

Requirements: Python 3.12 or newer.

```
pip install -r requirements.txt
cp .env.example .env    # fill in REMUX_URL, REMUX_API_KEY and TMDB_API_KEY
python -m uvicorn app.main:app --port 3233
```

In development the `.env` file in the project root is read on start (set `NO_DOTENV=1` to skip it) and data
is kept in `./data`. The interface is at `http://127.0.0.1:3233`.

Two helper scripts in `scripts/` read their settings from `.env`. Both expect `TEST_USER` and `TEST_PASS` for
a throwaway Remux test account:

- `scripts/live_check.py` runs read-only checks against the Remux server: server info, users, history depth,
  the shape of played items, test sign-in, searching titles that are probably in no library, and active
  sessions. With `--resolve` it also opens one searched title, which makes Remux store that title's
  metadata.
- `scripts/e2e_test.py` runs against a locally running SwiftRecs (default `http://127.0.0.1:3233`, or pass a
  base address). It signs in as the test account, fills in a taste profile through the same API the web
  page uses, and prints the resulting recommendation rows. It changes that test account's taste profile.

Building the image yourself:

```
docker build -t swiftrecs .
```

The GitHub workflow in `.github/workflows/docker.yml` builds and publishes the image when a version tag
(`v*`) is pushed, or when run by hand.

### Tech stack

- Python, [FastAPI](https://fastapi.tiangolo.com/), Uvicorn, httpx
- SQLite (WAL mode), one file
- A single-page interface in plain JavaScript and CSS, with no build step
- Docker image based on `python:3.13-slim`

The app's own HTTP endpoints are listed in [docs/API.md](docs/API.md). Changes are recorded in
[CHANGELOG.md](CHANGELOG.md).

## Licence

SwiftRecs is released under the [MIT Licence](LICENSE).

## Credits

SwiftRecs stands on other people's work:

- **[Remux](https://github.com/lostb1t/remux)** by lostb1t: the media server this is a companion for. SwiftRecs
  talks to its public, Jellyfin-compatible API and contains none of its code.
- **[MovieLens](https://grouplens.org/datasets/movielens/)** by GroupLens Research, University of Minnesota: the
  bundled film model (`model/ease-hybrid.sqlite`) is trained on the MovieLens 32M ratings. The dataset itself is
  not included or redistributed. F. Maxwell Harper and Joseph A. Konstan. 2015. *The MovieLens Datasets: History
  and Context.* ACM Transactions on Interactive Intelligent Systems 5, 4, Article 19.
  https://doi.org/10.1145/2827872. MovieLens data is for non-commercial use; SwiftRecs is free and non-commercial,
  and anyone reusing the model file is bound by the same terms.
- **The Tag Genome** from MovieLens 25M, also by GroupLens: the feel table (`model/feel.sqlite`) is derived from
  its tag relevance scores. Jesse Vig, Shilad Sen and John Riedl. 2012. *The Tag Genome: Encoding Community
  Knowledge to Support Novel Interaction.* ACM Transactions on Interactive Intelligent Systems 2, 3, Article 13.
  https://doi.org/10.1145/2362394.2362395. The same non-commercial terms apply.
- **EASE** (Harald Steck, 2019, *Embarrassingly Shallow Autoencoders for Sparse Data*) and its side-information
  variant (Jeunen, Van Balen and Goethals, 2020): the method behind the film model.
- **[androidtvremote2](https://github.com/tronikos/androidtvremote2)** by tronikos (Apache-2.0),
  **[pyatv](https://pyatv.dev)** by Pierre Ståhl (MIT) and **[adb-shell](https://github.com/JeffLIrion/adb_shell)**
  by Jeff Irion (Apache-2.0): the libraries that pair with and control Android TV and Apple TV devices.
- **[MyDubList](https://mydublist.com)** ([GitHub](https://github.com/Joelis57/MyDubList)): dub data © MyDubList -
  https://mydublist.com - ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)). SwiftRecs reads the English
  and Hindi lists and changes them only by matching them to TMDB titles. Wrong dub? Report it at
  https://github.com/Joelis57/MyDubList/issues/new/choose
- **[Kometa Anime-IDs](https://github.com/Kometa-Team/Anime-IDs)** (MIT Licence): the MyAnimeList-to-TVDB/IMDb id map
  used to match those lists.
- **[GSAP](https://gsap.com)** by GreenSock (Jack Doyle), with its Flip plugin: the animation engine behind the
  interface's movements. Included unmodified in `app/static/vendor/` under GreenSock's
  [standard "no charge" licence](https://gsap.com/standard-license).
- **Artwork**: the icon, wordmark, rating icons, universe pictures and tab icons were generated with ChatGPT image
  generation from the maintainer's own prompts. They are original drawings and are not any studio's or service's logos.
- **[MDBList](https://mdblist.com/)** ratings API: optional Rotten Tomatoes critics and audience scores.
- **[OMDb](https://www.omdbapi.com/)**: optional IMDb and Metacritic scores.
- **[TMDB](https://www.themoviedb.org/)**: all titles, posters, photos, credits, keywords, collections,
  recommendations and trailer listings. This product uses the TMDB API but is not endorsed or certified by TMDB.
- **[Moonfin](https://github.com/Moonfin-Client/Moonfin-Core)**: the client the Open in Moonfin button links into, through its `moonfin://` links.
- **[MDBList](https://mdblist.com/)**: the public lists people can add under Catalogs.
- **YouTube**: trailers are embedded from YouTube and belong to their publishers.
- **[Jellyfin](https://jellyfin.org/)**: the API design Remux implements, which makes companions like this possible.
- **[FastAPI](https://fastapi.tiangolo.com/)**, **[Uvicorn](https://www.uvicorn.org/)**, **[HTTPX](https://www.python-httpx.org/)**
- **[yt-dlp](https://github.com/yt-dlp/yt-dlp)** (Unlicense): finds a trailer's video files, for the optional plain-video trailers
  and **SQLite**: the software it is built with.

Film, series and franchise names and artwork are the property of their respective owners.

SwiftRecs was built with substantial help from an AI coding assistant (Claude), directed and tested by the author.
