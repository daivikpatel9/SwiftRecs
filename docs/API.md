# SwiftRecs HTTP API

These are the endpoints the SwiftRecs web page uses. They are defined in `app/main.py` and `app/extras.py`.
They are an internal interface for the bundled page, not a stable public API, and may change between
versions. The automatic FastAPI docs pages are switched off.

## Conventions

- **Authentication.** `POST /api/login` sets an HTTP-only cookie, `swiftrecs_session`. Every endpoint marked
  "User" needs that cookie and answers `401` without it. "Admin" endpoints also need the signed-in person to
  be a SwiftRecs admin (the first person to sign in, or anyone they promoted) and answer `403` otherwise. "Public" endpoints need nothing.
- **Bodies.** `POST` endpoints take and return JSON. Simple actions return `{"ok": true}`.
- **Titles** are identified by TMDB media type and id: `type` is `movie` or `tv`, `id` is the TMDB id (an
  integer).
- **Errors** come back as `{"detail": "message"}` with a 4xx or 5xx status. Malformed input (a wrong type, an
  id outside 1..2147483647, a date before 1900, a switch that is not `true`/`false`) is answered `400` (or
  `422` for a body that is not a JSON object) and nothing is stored. `502` means Remux (or MDBList) could not
  be reached or refused the request. An unknown `/api/...` address answers a JSON `404`.
- **Switches** (`on`, `admin`, button names, `fav_import`, `fav_watched`) accept `true`/`false`, `"true"`/`"false"`,
  `1`/`0` and `"1"`/`"0"`; anything else is `400`.
- **Title cards** in lists share one shape: `id`, `type`, `title`, `year`, `poster`, `backdrop`, `overview`,
  `lang`, `genres` (TMDB genre ids), `vote`, `votes`, `pop`, `date`, and often `score`, `why` or `note`.

## Setup, session and settings

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| GET | `/api/config` | Public | App name, supported languages, and whether setup is complete. |
| POST | `/api/setup` | Public until configured, then Admin | Save the connection. Body: `remux_url`, `remux_api_key`, `tmdb_api_key`, `remux_external_url`, optional `omdb_api_key`. Keys are tested first; blank keys keep the saved ones. Returns the number of Remux users found and starts a history sync. |
| GET | `/api/settings` | Admin | Current Remux addresses and whether each key is set (keys are never returned). |
| POST | `/api/login` | Public | Body: `username`, `password`. Signs in through Remux and sets the session cookie. Ends the person's other SwiftRecs sessions. |
| POST | `/api/logout` | User | Ends all of the person's SwiftRecs sessions and signs the SwiftRecs device out of Remux. |
| GET | `/api/me` | User | Id, name, admin flag, setup state, languages, mood groups, dub preference and number of signals. |
| GET | `/api/health` | Public | Health check used by the Docker image. Returns `ok`. |

## Taste profile

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| POST | `/api/profile/languages` | User | Body: `langs`, a map of language code to weight (`0.5` sometimes, `1` a lot). |
| POST | `/api/profile/dub` | User | Body: `langs` (codes of the languages the person is happy to watch titles dubbed into; empty = none). Stored as `{enabled, langs}`. |
| GET | `/api/onboarding/groups` | User | The mood groups, each with three example posters in the person's languages. |
| POST | `/api/profile/groups` | User | Body: `groups`, a list of mood group keys. |
| GET | `/api/onboarding/titles` | User | Up to 60 titles to rate, adapted to what the person has already liked; also the number already rated. |
| POST | `/api/rate` | User | Body: `type`, `id`, `value`, optional `source` (`onboard` or `thumb`). `value` is `love`, `like`, `ok`, `no`, `clear` (remove rating), `seen` or `unseen` (mark or unmark as watched), `want` or `unwant` (add to or remove from the watchlist). |
| POST | `/api/onboarding/done` | User | Marks the taste setup as finished. |
| GET | `/api/profile` | User | Language mix, genre scores, counts, the person's rated titles and the list of mood groups. |

## Recommendations and browsing

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| GET | `/api/recs` | User | The For you rows. `?refresh=1` rebuilds instead of using the cache. |
| GET | `/api/continue` | User | Continue watching: resumable films and episodes and next-up episodes from Remux, plus series with a saved "up to" episode. |
| GET | `/api/new` | User | New releases rows: new movies, new series, coming soon. |
| GET | `/api/tracking` | User | Your stuff rows (new episodes, franchise films, revisit, coming up, watchlist) and the person's franchises. |
| GET | `/api/trailers` | User | Titles with a YouTube trailer key (`youtube`). |
| GET | `/api/stats` | User | Everything the Stats page draws: dated viewings (for charts computed in the browser), rating split, top genres, languages, decades, actors and directors with photos, most rewatched and recently watched. |
| GET | `/api/search?q=` | User | TMDB search over films and series (up to 24 results with posters). |
| POST | `/api/filter` | User | Discover by filters. Body fields, all optional: `type`, `genres`, `match` (`any`/`all`), `langs`, `year_from`, `year_to`, `min_rating`, `min_votes`, `max_votes`, `runtime_min`, `runtime_max`, `keywords`, `sort` (`for_you`, `popular`, `rating`, `newest`), `hide_seen`. Up to 72 results. Runtime limits are re-checked against each film's real runtime when its details are cached. |
| POST | `/api/moodpick` | User | Discover by mood (what the page uses). Body: `moods` (up to three keys, every one must match), plus the `/api/filter` fields `type`, `langs`, `year_from`, `year_to`, `min_rating`, `min_votes`, `max_votes`, `runtime_min`, `runtime_max`, `sort`, `hide_seen`. Returns `items` (up to 72), `all` (everything asked for holds), `dropped` (the mood left out when too few titles match all of them) and `exact` (how many match all). Without `min_votes`, the vote floor is lowered from 40 to 10 and 3 for series and non-English languages when it leaves fewer than 12 titles. When a single mood still gives fewer than six titles: `all: false`, `thin: true` and a `message` to show. Languages are never widened. |
| GET | `/api/releases` | User | Release tracker. Query: `window` (`released`: last 45 days, `upcoming`: next 90), `type` (`movie`, `tv`, `both`), `size` (`all`, `notable`), `langs` (comma list, default the person's own, up to five), `sort` (`date`, `score`), `tracked=1` (watchlist only). Returns `groups` (one per week, `tba` last) of cards with `released`, `tracked`, `seen`, `why`, and for a new season of a series the person follows `new_season` (its number; `why` is "Season N"); also `count`, `tracked_count`, `partial` (languages with more releases than one request budget reads) and `ms`. |
| GET | `/api/watchlist` | User | Titles saved for later, in SwiftRecs (`from: "SwiftRecs"`) or on the Remux watchlist (`from: "Remux"`), newest first, without anything already watched. |
| POST | `/api/scores` | User | Body: `items`, a list of `"movie:603"`-style keys (40 at most). Rotten Tomatoes scores (`rt`, `rt_audience`) from MDBList for those posters; empty without an MDBList key. |

## Titles, people and franchises

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| GET | `/api/title/{type}/{id}` | User | Title details plus the person's own ratings for it. |
| GET | `/api/title/{type}/{id}/extra` | User | Trailer, cast, the person's activity and play log, similar titles (`similar`: for a film the trained model knows, its closest films first, then TMDB's list), franchise links, season list and saved episode progress (series), status and networks, confirmed audio languages (`audio`), `audio_note` and `scores`. `404` for an unknown title. |
| GET | `/api/person/{id}` | User | A person's biography and filmography, with seen flags and personal scores. |
| GET | `/api/universes` | User | The built-in shared universes (`id`, `name`). |
| GET | `/api/franchise/{kind}/{id}` | User | Every title of a franchise in release order with seen flags and the next one to watch. `kind` is `collection` (TMDB collection id) or `universe` (a key from `/api/universes`). `?tv=1` includes series for universes, `?tv=0` leaves them out; without it, series-first universes include them. Returns `name`, `has_tv`, `tv` (whether series are included), `tv_only` (the universe is (nearly) all series: series are always included and a series switch should be hidden), `total`, `seen`, `next`, `upcoming`, `release` (groups in release order, by phase or era) and `series` (groups by film series, larger universes only). |

## Viewing log and progress

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| POST | `/api/progress` | User | Body: `id` (TMDB series id), `season`, `episode`. Saves the last episode watched; `0` clears it. Returns the next episode. |
| POST | `/api/plays` | User | Body: `type`, `id`, optional `date` (`YYYY-MM-DD`). Logs one viewing by hand. |
| POST | `/api/plays/set` | User | Body: `type`, `id`, `count`, optional `last` (`YYYY-MM-DD`). Sets the total number of viewings and the last viewing date. Viewings logged from Remux are kept. |
| POST | `/api/plays/remove` | User | Body: `id` (play log entry id). Removes one logged viewing. |
| GET | `/api/rewatches` | User | Titles watched more than once with their dates, and series with episodes played more than once. |
| GET | `/api/history` | User | All of the person's signals, newest first (up to 1,500), with counts per source and the last sync time. |

## Catalogs

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| GET | `/api/catalogs` | User | Remux libraries the person can see (music, live TV and playlists excluded) and their MDBList lists. Each library has `empty: true` when none of its first titles can be shown (for example a library of box sets); empty libraries are listed last, so the first one has titles. |
| GET | `/api/catalogs/remux/{view_id}?page=` | User | One Remux library as title cards, 48 per page. `total` counts only titles that can be shown (exact for a one-page library, an estimate for larger ones); `more` says whether another page exists. |
| POST | `/api/catalogs/lists` | User | Body: `url` (a public `https://mdblist.com/lists/user/list` address), optional `name`. Adds a personal list. |
| POST | `/api/catalogs/lists/remove` | User | Body: `id`. Removes one of the person's lists. |
| GET | `/api/catalogs/list/{id}?page=` | User | One personal list as title cards, 48 per page. |

## Playback

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| GET | `/api/devices` | User | Remux sessions that accept remote control. Everyone, admins included, sees only devices signed in to their own account; `/api/play` refuses any other device. |
| POST | `/api/resolve` | User | Body: `type`, `id`. Finds the title in Remux (opening it once if needed so Remux stores it) and returns its Remux item id and a link to it in the Remux web player. |
| POST | `/api/play` | User | Body: `type`, `id`, `session_id`. Resolves the title and starts it on that device; for series, on the next episode. Returns `sent` and `confirmed` (whether playback was seen to start). |

## Admin

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| GET | `/api/admin/overview` | Admin | Every user with counts and sync state, sync interval, Remux address, webhook address and event count, TMDB cache size. |
| POST | `/api/admin/set-admin` | Admin | Body: `user_id`, `admin` (true/false). Gives or removes SwiftRecs admin rights. Refuses to remove the last admin. |
| POST | `/api/admin/sync` | Admin | Reads history from Remux for all users now. |
| POST | `/api/admin/rebuild` | Admin | Clears cached recommendations for everyone. |
| POST | `/api/admin/reset-user` | Admin | Body: `user_id`. Clears that person's languages, taste groups, dub choice, every signal (ratings, feedback, watchlist, seen marks, episode progress, Netflix import, history read from Remux), every logged viewing (hand-logged, Netflix and Remux) and their playback events. Kept: the account, admin rights, sign-ins, import settings and added lists. Remux history is read again on the next sync, but only each title's latest play date comes back. `404` for an unknown person. |
| POST | `/api/admin/film-model` | Admin | Body: `on`. Switches the bundled trained film model on or off for everyone and clears everyone's cached picks. Returns `on`. The overview's `film_model` gives `on` and `info` (file, films, size in MB, source, citation; `null` without a usable model file). |
| POST | `/api/admin/buttons` | Admin | Body: any of `jellyfin`, `remux`, `moonfin` (true/false). Which "Open in ..." buttons title pages show. Returns `buttons`. |
| POST | `/api/admin/omdb` | Admin | Body: `key`. Tests and saves the OMDb key (IMDb and Metacritic scores); an empty key removes it. Returns `has_key` and a sample score. |
| POST | `/api/admin/mdblist` | Admin | Body: `key`. Tests and saves the MDBList key (Rotten Tomatoes critics and audience scores); an empty key removes it. Returns `has_key`, a sample and the rating sources it offers. |
| POST | `/api/admin/all-devices` | Admin | Body: `on`. Troubleshooting: for one hour, admins also see (and can play to) everyone's devices. Switches itself off. Returns `until` (unix time, `0` when off). |

## Imported history

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| GET | `/api/import` | User | Everything read from the person's Remux account and Netflix import, grouped (favourites, watched, Netflix, in progress, watchlist), with the person's own rating of each, plus their import settings (`prefs`). |
| POST | `/api/import/prefs` | User | Body: `fav_import` and/or `fav_watched` (true/false). Whether Remux favourites are imported, and whether a favourite counts as watched. Re-reads the person's Remux history straight away. |
| POST | `/api/import/netflix/preview` | User | Body: `csv` (the text of a Netflix viewing-history file, up to 12 MB), optional `profile`. Returns `profiles` when the file covers several and none was chosen; otherwise `matched` (TMDB matches with `netflix` name, `n` viewings, `last`, `dates`, `sure`, `known`), `unmatched`, `viewings`, `first`, `latest`. Stores nothing. |
| POST | `/api/import/netflix/save` | User | Body: `items` (the reviewed matches: `type`, `id`, `n`, `last`, `dates`). Saves them as watched on Netflix. Every item is checked first; one bad item saves nothing (`400`). Returns `saved`. |
| POST | `/api/import/netflix/remove` | User | Forgets everything imported from Netflix (the person's own ratings are kept). Returns `removed`. |

## Webhook

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| POST | `/webhook/remux?secret=` | Webhook secret | Receives Remux webhook events (JSON). Wrong secret: `403`. Each event is logged; `PlaybackStop` and `UserDataSaved` trigger an immediate history read for that user. |

## Page files

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| GET | `/static/...` | Public | Script and stylesheet for the page. |
| GET | any other path (not under `/api/`) | Public | The single-page interface (`index.html`). |
