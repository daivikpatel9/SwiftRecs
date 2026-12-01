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
- **Errors** come back as `{"detail": "message"}` with a 4xx or 5xx status. `502` means Remux (or MDBList)
  could not be reached or refused the request.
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
| POST | `/api/rate` | User | Body: `type`, `id`, `value`, optional `source` (`onboard` or `thumb`). `value` is `love`, `like`, `ok`, `no`, `clear` (remove rating), `seen` or `unseen` (mark or unmark as watched). |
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
| POST | `/api/filter` | User | Discover by filters. Body fields, all optional: `type`, `genres`, `match` (`any`/`all`), `langs`, `year_from`, `year_to`, `min_rating`, `min_votes`, `max_votes`, `runtime_min`, `runtime_max`, `keywords`, `sort` (`for_you`, `popular`, `rating`, `newest`), `hide_seen`. Up to 72 results. |
| POST | `/api/mood` | User | Body: `text`. Turns a plain sentence into a filter with fixed rules and TMDB keyword lookups, and returns what it understood plus results. Not used by the current page, which builds mood searches with `/api/filter`. |

## Titles, people and franchises

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| GET | `/api/title/{type}/{id}` | User | Title details plus the person's own ratings for it. |
| GET | `/api/title/{type}/{id}/extra` | User | Trailer, cast, the person's activity and play log, similar titles, franchise links, season list and saved episode progress (series), status and networks, confirmed audio languages (`audio`) and `audio_note`. |
| GET | `/api/person/{id}` | User | A person's biography and filmography, with seen flags and personal scores. |
| GET | `/api/universes` | User | The built-in shared universes. |
| GET | `/api/franchise/{kind}/{id}` | User | Every title of a franchise in release order with seen flags and the next one to watch. `kind` is `collection` (TMDB collection id) or `universe` (a key from `/api/universes`). `?tv=1` includes series for universes. |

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
| GET | `/api/catalogs` | User | Remux libraries the person can see (music, live TV and playlists excluded) and their MDBList lists. |
| GET | `/api/catalogs/remux/{view_id}?page=` | User | One Remux library as title cards, 48 per page. |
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
| POST | `/api/admin/reset-user` | Admin | Body: `user_id`. Clears that person's taste answers, feedback and signals; Remux history is read again on the next sync. |

## Webhook

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| POST | `/webhook/remux?secret=` | Webhook secret | Receives Remux webhook events (JSON). Wrong secret: `403`. Each event is logged; `PlaybackStop` and `UserDataSaved` trigger an immediate history read for that user. |

## Page files

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| GET | `/static/...` | Public | Script and stylesheet for the page. |
| GET | any other path | Public | The single-page interface (`index.html`). |
