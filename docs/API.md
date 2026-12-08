# SwiftRecs HTTP API

These are the endpoints the SwiftRecs web page uses. They are defined in `app/main.py`, `app/extras.py` and the
other modules under `app/` (Group watch in `app/party.py`).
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
| POST | `/api/rate` | User | Body: `type`, `id`, `value`, optional `source` (`onboard` or `thumb`). `value` is `love`, `like`, `ok`, `no`, `clear` (remove rating), `seen` or `unseen` (mark or unmark as watched), `want` or `unwant` (add to or remove from the watchlist). `seen` and `no` also take the title off the SwiftRecs watchlist (`seen` not when `keep_want` is true); a like leaves it there. |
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
| POST | `/api/filter` | User | Discover by filters. Body fields, all optional: `type`, `genres`, `match` (`any`/`all`), `langs`, `year_from`, `year_to`, `min_rating`, `min_votes`, `max_votes`, `runtime_min`, `runtime_max`, `keywords`, `sort` (`for_you`, `popular`, `rating`, `newest`), `rewatch`. Up to 72 results. Runtime limits are re-checked against each film's real runtime when its details are cached. `rewatch` says what happens to titles the person has already watched, rated or dismissed: `none` (the default: left out), `less` (kept, their score × 0.85) or `any` (kept as they are); with `less` and `any` such a title carries `seen: true`. Anything else is `400` ("rewatch is none, less or any"). Without `rewatch` the older `hide_seen` is read as before (true or absent: `none`; false: `any`). |
| POST | `/api/moodpick` | User | Discover by mood (what the page uses). Body: `moods` (up to three keys, every one must match), plus the `/api/filter` fields `type`, `langs`, `year_from`, `year_to`, `min_rating`, `min_votes`, `max_votes`, `runtime_min`, `runtime_max`, `sort`, `rewatch` (as for `/api/filter`; `hide_seen` is still read when it is absent). Returns `items` (up to 72), `all` (everything asked for holds), `dropped` (the mood left out when too few titles match all of them) and `exact` (how many match all). Without `min_votes`, the vote floor is lowered from 40 to 10 and 3 for series and non-English languages when it leaves fewer than 12 titles. When a single mood still gives fewer than six titles: `all: false`, `thin: true` and a `message` to show. Languages are never widened. |
| GET | `/api/releases` | User | Release tracker. Query: `window` (`released`: last 45 days, `upcoming`: next 90), `type` (`movie`, `tv`, `both`), `size` (`all`, `notable`), `langs` (comma list, default the person's own, up to five), `sort` (`date`, `score`), `tracked=1` (watchlist only). Returns `groups` (one per week, `tba` last) of cards with `released`, `tracked`, `seen`, `why`, and for a new season of a series the person follows `new_season` (its number; `why` is "Season N"); also `count`, `tracked_count`, `partial` (languages with more releases than one request budget reads) and `ms`. |
| GET | `/api/watchlist` | User | Titles saved for later, in SwiftRecs (`from: "SwiftRecs"`) or on the Remux watchlist (`from: "Remux"`), newest first. Everything on either list is returned; `state` is `Started` or `Watched` for a title already begun or seen, `own` is true when it was added in SwiftRecs. |
| POST | `/api/scores` | User | Body: `items`, a list of `"movie:603"`-style keys (40 at most). Rotten Tomatoes scores (`rt`, `rt_audience`) from MDBList for those posters; empty without an MDBList key. |

## Group watch

Picks for several people watching together, defined in `app/party.py` (a group is a "party" in code and in these
paths). A person is in a party because they created it, opened its invite code, or the host added them (see
"Temporary members" below; they are told and can leave). Every route on a party answers `404` to anyone who is not in
it, as for a party that does not exist. A member never sees another member's history, ratings or devices: per title
only each present member's `fit` is shared, and every sentence is built from those fits, genre-level taste and counts
("close to favourites of both of you"). What is shared by name is what a member says inside the party on purpose:
their want/pass votes and their chosen moods. A "Because ..." row names the title a member liked only to that member,
or to everyone once that member has switched on `party_titles` (their own setting, off by default, see
`/api/import/prefs`); it is never named for a temporary member. Otherwise the row speaks of the kind of title they go
for ("the crime dramas Sam goes for"), and seed titles never appear in row ids or items. A party has 2 to 8 seats (4 when created)
and a person can be in 12 parties (`400` beyond that).

**A party never changes anyone's own data.** Votes and vetoes live only in the party (`party_votes`): they change that
party's picks and nothing else. No party route writes ratings, watchlist entries, seen marks, history or any other
taste data, bumps anyone's picks, or changes their personal recommendations or history pages. Votes go when their
author leaves or is removed, when the party is deleted, and on an admin reset. Nobody, the host included, can vote,
veto, lift a veto, accept or bring taste up to date for someone else: those routes act on the caller only.

A party object is `id`, `name`, `owner` (the caller runs it), `seats`, `temp` (the caller was added by the host and has
not accepted yet), `members`, `created`, `mood` and `rev`, plus `code` where noted. Each member is `id`, `name`, `me`,
`host`, `votes` (how many votes they have cast in this party), `temp` and `added` (when they joined or were added).
`mood` is `{mode, moods: [{id, name, moods: [keys]}]}` for every member: `mode` `host` (the default: the host's moods
apply to everyone) or `each` (every person's own). `rev` is a short string that changes whenever the name, host,
seats, mood mode, members (or their temporary flag), anyone's moods or any vote or veto changes, and never on a plain
read: a client polls `GET /api/party/{id}` and reloads picks when it moves (`/recs` also returns it).

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| GET | `/api/party` | User | `parties`: the caller's own parties (no `code`), each with its top-level `temp`. |
| POST | `/api/party` | User | Body: `name` (trimmed, 1 to 40 characters). Creates a party with 4 seats, the caller its only member and host. Returns the party object with `code`. |
| GET | `/api/party/invite/{code}` | User | What the code would join, before joining: `id`, `name`, `owner_name`, `members` (names only), `member` (the caller is in it), `seats` and `full` (every seat taken). `404` for an unknown or renewed code. |
| POST | `/api/party/join` | User | Body: `code`. Joins (doing it twice changes nothing) and returns the party object. For a temporary member it is the same as `/accept`. `404` for an unknown code, `400` "All seats are taken. Ask the host to add a seat." when full. |
| GET | `/api/party/{id}` | User (member) | The party object; `code` only for the host. |
| POST | `/api/party/{id}` | User (host) | Body: any of `name`, `seats` (2 to 8, and at least the people already in it; else `400`), `renew_code` (true: a new code, the old one stops working), `remove` (a member's id; the host leaves with `/leave` instead), `add` (a person's id, from `/people`: see below), `mood_mode` (`host` or `each`, else `400` "mood_mode is host or each"). Returns the party object with `code`. `403` for other members. |
| GET | `/api/party/{id}/people` | User (host) | `people`: `id` and `name` of everyone on this server with a name who is not in the party, by name. Nothing else about them. |
| POST | `/api/party/{id}/accept` | User (member) | A temporary member takes their place themself: live taste from now on. Returns the party object. Changes nothing for anyone else. |
| POST | `/api/party/{id}/leave` | User (member) | Leaves (temporary members too). When the host leaves, the longest-standing member who joined themselves takes over; the party is deleted when its last member leaves. |
| DELETE | `/api/party/{id}` | User (host) | Deletes the party, and every vote in it, for everyone. |
| GET | `/api/party/{id}/recs` | User (member) | Rows for the people watching. Query: `present` (comma list of member ids; default everyone, others are ignored; fewer than two is `400`), `type` (`all`, `movie`, `tv`), `rewatch` (below). Returns `hero`, `rows`, `members` (`id`, `name`, `me`, `thin`: little taste data yet, still counted), `present`, `built_at` and `rev`. `hero`: the single best pick (with a backdrop) that works for everyone, else for most of you, as a card; `null` when none does. It may also appear in the top rows. Each row is `id`, `kind`, `title`, `subtitle`, `why` (one sentence on how the row was built) and `items`. In this order, each with 4 or more unless noted: `wanted` (kind `wanted`, "Asked for by the party": titles someone present wants and nobody present vetoed, 2 or more), `top-movies`, `top-tv` (kind `top`: fair turns, so nobody compromises on every pick), `everyone`, `because-1..3` (kind `because`, 6 or more: a favourite each of two members, titles close to both first; see the privacy note above), `blend-<genre>-<genre>` (kind `blend`, up to 3: "Sam's thrillers meet your comedies", two members' different favourite genres in one title), `turn-<member id>` (one per person, only when tastes clearly differ), `most` (3 or more present: strong for all but one person, the subtitle says who it is a stretch for), `common-<genre id>` or `common-<genre id>-movie` / `-tv` when there are enough of both (kind `genre`: genres all of them like), `lang-<code>` (kind `lang`: a language other than English all of them watch in), `new` (films out in the last 90 days, series that started then or have a new season), `gems` (highly rated, lesser known), `seen-some` (with `rewatch` `less` or `any`) and `trending`. A title appears in one of these rows at most (the top rows aside). Kept for 10 minutes per party, people present, `type` and `rewatch`; any member's new rating (other than a temporary member's) and any vote rebuilds it. Row titles are worded for the caller ("Your ...", "Because you liked ..."), and whether a member's favourite may be named is read on every request. |
| POST | `/api/party/{id}/mood` | User (member) | Body: `moods`, a list of up to three mood keys from `/api/moodpick` (an empty list clears them). Sets the caller's own moods only. `400` for unknown keys, more than three, in host mode for anyone but the host ("The host is choosing the mood") and for a temporary member ("Join the party first so your choice counts"). Returns the party object. |
| POST | `/api/party/{id}/moodpick` | User (member) | As `/api/moodpick`, ranked for the group. Extra body fields: `present` (list of member ids) and `rewatch`. With `moods` in the body: the same answer shape as `/api/moodpick`. Without it, the party's own moods: in host mode the host's apply to everyone; in each mode every present member's own (someone with none chosen matches everything); `400` "Nobody has chosen a mood yet" when there is nothing to search. The search runs once per different set of moods and the results are combined: a title fits a person's mood when it matches all of their moods. Returns `items` (up to 72 cards, each with `mood_fit: {n, of, names, missing}` and `mood_line`, e.g. "Fits the mood for 3 of 4 (not Sam's)"), `level`, `summary` and `moods_used` (`[{id, name, moods}]`). Each mode: titles that fit everyone's mood first, then most people's, then the group score; `level` `all` (some fit everyone: "14 titles fit everyone's mood"), `most` ("Nothing fits all four moods. These fit most of you.") or `some`. Host mode: every title fits the mood, so they are ranked by group score and `level` says how many they work for (`mood_line` "Fits the mood. Works for everyone" or "Fits the mood. Works for 3 of 4"). Vetoes, `rewatch` and `type` apply as for `/recs`. |
| POST | `/api/party/{id}/vote` | User (member) | The caller's own say on one title in this party. Body: `type` (`movie`, `tv`), `id`, `vote`: `want`, `pass` or `null` (takes the caller's vote back). Returns `{ok: true, votes}` (the caller's count here). At most 300 per member per party. `400` for bad input, and for a temporary member: "Join the party first so your votes count". |
| GET | `/api/party/{id}/ballot` | User (member) | Titles to vote on: `{items, votes}`, up to 24 cards from the group's picks that the caller has not voted on, the other members' picks first, best for them first. Query: `present`, `type`, `rewatch` as for `/recs` (the caller is always counted). |
| GET | `/api/party/{id}/votes` | User (member) | The caller's own votes in this party, newest first: `items`, cards with `my_vote` (`want` or `pass`). Only ever the caller's own. |
| GET | `/api/party/{id}/vetoes` | User (member) | Titles taken out of this party's picks, newest first: `items` of `id`, `type`, `title`, `year`, `poster`, `by` (names of who passed on it) and `mine` (the caller is one of them). |

`rewatch` (on `/recs`, `/moodpick` and `/ballot`): `none` (the default) drops a title anyone present has watched, rated
or dismissed; `less` keeps it with the group score × (1 − 0.15 × the share of those present who have seen it); `any`
keeps it as it is. With `less` and `any` even a title all of them have seen can be offered. Anything else is `400`.
Older clients may send `seen` instead when `rewatch` is absent: `hide` is `none`, `allow` is `any`.

Votes: any member (not a temporary one) may say `want` or `pass` on any title; picks work the same with none. `want`
raises that member's fit to at least 0.9. `pass` is a veto for this party: while the person who cast it is present, the
title is left out of the party's picks, mood picks and ballot. Only they can lift it (their vote set to `null`); the
host cannot. A voted title is scored even after it has left everyone's own picks.

Temporary members: the host can seat someone without an invite (`add`). It needs a free seat ("All seats are taken.
Ask the host to add a seat.") and room in that person's own parties ("<name> is in too many parties already"); `404`
for an unknown person. Their taste is kept as it was at that moment (a snapshot) and their later ratings and viewing
do not reach the party. They see the party in their own list with `temp: true`, can open it, see its picks and leave;
they vote only after accepting (`/accept`, or opening the invite), which makes their taste live. Only they can do that.

Cards in these answers add to the usual fields: `score` (the group score, 0..1), `match` (0..100), `fits` (one per
person present: `id`, `name`, `fit` 0..1, `level` `love`, `like`, `ok` or `no`), `best_for` (a name or `null`),
`differs` (`{name, dir: "less"|"more"}` for the person it suits clearly less or more than the rest, or `null`), `tag`
(`Everyone's pick`, `Safe bet`, `Best for <name>`, `A stretch for <name>` or `null`), `why` (one sentence built from
those), with `rewatch` `less` or `any` `seen_by` (how many of those present have seen it; a number, never names), and
`party_votes` (`{want: [names], pass: [names]}` of those present; left out when none of them voted on it), `works`
(`{n, of, level}`: `n` of the `of` people present have a fit of 0.6 or more; `level` `all`, `most` (all but one with
3 or more people, or more than half) or `some`), `works_line` ("Works for everyone" or "Works for 3 of 4", plus
" · a stretch for Sam" when exactly one person's fit is under 0.4) and `reasons` (up to three short sentences, such as
"Jo asked for it", "Action films and thrillers, which all of you like", "A top pick for Sam and Alex", "Close to
favourites of both of you", "New this month", "A new season is out", "Rated 8.1 by viewers on TMDB"; never a title
anyone watched or liked). A card's `vote` and `votes` stay TMDB's rating and number of votes.

## Titles, people and franchises

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| GET | `/api/title/{type}/{id}` | User | Title details plus the person's own ratings for it, the parts they singled out (`aspects`: aspect to `1` or `-1`), and how the title feels (`feel`: list of `key`, `label`, `word`; empty when unknown; `feel_estimated` is true when it was estimated from the description; `feel_tags`: up to four short tags such as "Fast-paced" for the scales where the title sits near one end). |
| POST | `/api/aspects` | User | Body: `type`, `id`, `aspect` (`story`, `cast`, `style`, `genre`, `language`, or a feel scale: `pace`, `tone`, `tension`, `humour`, `emotion`, `complexity`, `violence`) and `value` (`1` liked, `-1` not for me, `0` clears it). `400` for anything else. The person's picks rebuild. |
| GET | `/api/title/{type}/{id}/extra` | User | Trailer, cast, the person's activity and play log, similar titles (`similar`: for a film the trained model knows, its closest films first, then TMDB's list), franchise links, season list and saved episode progress (series), status and networks, confirmed audio languages (`audio`), `audio_note`, `scores`, up to four shortened viewer reviews from TMDB (`reviews`: `author`, `text`, `cut`, `rating`, `date`, `url`) and `reviews_more` (links to all reviews on TMDB and to the title's Rotten Tomatoes search). `404` for an unknown title. |
| GET | `/api/person/{id}` | User | A person's biography and filmography, with seen flags and personal scores. |
| GET | `/api/universes` | User | The built-in shared universes (`id`, `name`). |
| GET | `/api/franchise/{kind}/{id}` | User | Every title of a franchise in release order with seen flags and the next one to watch. `kind` is `collection` (TMDB collection id) or `universe` (a key from `/api/universes`). `?tv=1` includes series for universes, `?tv=0` leaves them out; without it, series-first universes include them. Returns `name`, `has_tv`, `tv` (whether series are included), `tv_only` (the universe is (nearly) all series: series are always included and a series switch should be hidden), `total`, `seen`, `next`, `upcoming`, `release` (groups in release order, by phase or era) and `series` (groups by film series, larger universes only). |

## Viewing log and progress

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| POST | `/api/progress` | User | Body: `id` (TMDB series id), `season`, `episode`. Saves the last episode watched; `0` clears it. Returns the next episode. |
| GET | `/api/progress` | User | How far you are into titles you started in Remux: `{items: {"movie:603": {percent, position, duration}, "tv:1396": {percent, position, duration, season, episode}}}` (seconds; for a series, the episode in progress). One read of your Remux resume list, kept for 60 seconds. An empty `items` when Remux cannot be read. |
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
| POST | `/api/play` | User | Body: `type`, `id`, `session_id`, optional `from_start` (boolean). Resolves the title and starts it on that device; for series, on the next episode. It carries on from where you stopped, unless `from_start` is true. Returns `sent` and `confirmed` (whether playback was seen to start). |

## Connected TVs, now playing and access tokens

Routes marked **User or token** also accept `Authorization: Bearer <token>`, where the token was created under
Me, TVs. They are meant for other software (see [HOME-ASSISTANT.md](HOME-ASSISTANT.md)) and are kept stable:
fields may be added, but existing ones will not be renamed or removed without a note in the changelog. A token
acts as the person who made it, on these routes only.

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| GET | `/api/tv` | User or token | Every TV the person has access to: `id`, `name`, `kind` (`androidtv`, `appletv`), `app`, `shared`, `enabled` (their own switch), `can_edit`. Each switched-on TV also has `others`: other player apps open on that TV right now, as `session`, `client`, `user` (who it is signed in as) and `mine` (signed in as the caller), the caller's own first; empty when Remux cannot be reached or when another connected TV of the same kind exists. Also the known `apps` per kind. |
| POST | `/api/tv/pair/start` | User | Body: `kind`, `host` (the TV's address on the home network), `shared` (admins only). Makes the TV show a code. Returns `pair`, `found` (the TV's name) and a `hint`. |
| POST | `/api/tv/pair/finish` | User | Body: `pair`, `code`, optional `name` and `app`. Saves the TV. An Apple TV needs two codes: the first answer has `more: true`. |
| GET | `/api/tv/discover` | User | Android TVs and Apple TVs found on the home network: `kind`, `host`, `name`, `connected`. |
| POST | `/api/tv/{id}/adb` | User | Body: `on`. Android TV only: switch network debugging on (waits for approval on the TV) or off. |
| POST | `/api/tv/{id}/update` | User | `enabled` is each person's own switch. `name`, `app` and `host` can be changed by whoever connected the TV (an admin, for a shared one). |
| POST | `/api/tv/{id}/delete` | User | Removes a TV. Same people as above. |
| GET | `/api/tv/{id}/apps` | User | Apps to choose from: installed apps on an Apple TV, the known ones on an Android TV. |
| GET | `/api/tv/{id}/profiles` | User | Apple TV only (`400` otherwise; `/api/tv` marks these TVs `profile_choice: true`). Anyone who has the TV switched on. The profiles set up on the TV as `profiles` (`id`, `name`), and `mine`: the caller's chosen profile, or `null`. `502` when the TV cannot be reached. |
| POST | `/api/tv/{id}/profile` | User | Body: `id`, one of the TV's profiles right now (`400` otherwise), or `null`/empty to let the TV decide. Stores the caller's own choice; SwiftRecs switches to it when it wakes the TV for that person. Removing someone's access to a shared TV forgets their choice. |
| GET | `/api/tv/{id}/state` | User or token | `state` (`playing`, `paused`, `idle`, `off`, `unavailable`), `on`, `app`, `volume`, `muted`, and when playing `title`, `series`, `season`, `episode`, `position`, `duration` (seconds), `poster`. When nothing is playing, `last` is the title last seen playing on that TV (`title`, `series`, `season`, `episode`, `type`, `id`, `position`, `duration`, `at`), or `null`. |
| GET | `/api/tv/states` | User or token | The same for every TV the person has switched on. |
| POST | `/api/tv/{id}/command` | User or token | Body: `command`, and `value` (seconds) for `seek`. Commands: `power`, `power_on`, `power_off`, `up`, `down`, `left`, `right`, `select`, `back`, `home`, `play_pause`, `play`, `pause`, `stop`, `next`, `previous`, `forward`, `rewind`, `volume_up`, `volume_down`, `mute`, `open_app`, `seek`. |
| POST | `/api/tv/{id}/play` | User or token | Body: `type` and `id`, or `title` to play the best match by name, and optional `session` (one of the TV's `others`) and `from_start` (boolean: start at the beginning instead of where you stopped). Switches the TV on, opens its app, waits for it and starts the title; with `session`, plays straight away in that already open app instead (the TV's chosen app is not changed), and 409 if it is no longer an option. Returns a `job` at once; its `message` says "as {name}" when the app is signed in to someone else's account. |
| POST | `/api/tv/{id}/reopen` | User or token | No body. Puts the TV's `last` title back on it (the same episode for a series), 10 seconds before where it stopped; from the start if it was under 15 seconds in or nearly finished. Works like `/play` and returns a `job`, plus `title` and `start` (seconds, or `null`). 404 when nothing has played on the TV yet. |
| POST | `/api/tv/{id}/restart` | User or token | No body. Closes the TV's app and opens it again, then puts back what was playing, a little before where it was (with nothing to put back, the app is only restarted). Returns a `job` to poll like `/play`. The command `restart_app` on `/api/tv/{id}/command` only closes and reopens the app. |
| GET | `/api/tv/job/{job}` | User or token | Progress of a play request: `stage`, `label`, `message`, `finished`, `ok`. |
| GET | `/api/nowplaying` | User or token | What the person's own devices and switched-on TVs are playing: `session`, `device`, `tv`, `title`, `series`, `position`, `duration`, `paused`, `volume`. |
| POST | `/api/nowplaying/command` | User or token | Body: `session`, `command` (`play_pause`, `play`, `pause`, `stop`, `next`, `previous`, `forward`, `rewind`, `seek`, `volume_up`, `volume_down`, `mute`), `value` for `seek`. Refuses devices that are not the person's. |
| GET | `/api/tokens` | User | The person's access tokens (never the token text itself). |
| POST | `/api/tokens` | User | Body: `name`. Creates a token and returns it once. |
| POST | `/api/tokens/delete` | User | Body: `id`. |
| GET | `/api/admin/tvs` | Admin | Shared TVs with who may use each, and the list of people. |
| POST | `/api/admin/tv/{id}/access` | Admin | Body: `users`. Sets exactly who may use a shared TV. People added still switch it on for themselves. |

## Admin

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| GET | `/api/admin/overview` | Admin | Every user with counts and sync state, sync interval, Remux address, webhook address and event count, TMDB cache size. |
| POST | `/api/admin/set-admin` | Admin | Body: `user_id`, `admin` (true/false). Gives or removes SwiftRecs admin rights. Refuses to remove the last admin. |
| POST | `/api/admin/sync` | Admin | Reads history from Remux for all users now. |
| POST | `/api/admin/rebuild` | Admin | Clears cached recommendations for everyone. |
| POST | `/api/admin/reset-user` | Admin | Body: `user_id`. Clears that person's languages, taste groups, dub choice, every signal (ratings, feedback, watchlist, seen marks, episode progress, Netflix import, history read from Remux), every logged viewing (hand-logged, Netflix and Remux) and their playback events, and takes them out of their Group watch parties. Kept: the account, admin rights, sign-ins, import settings and added lists. Remux history is read again on the next sync, but only each title's latest play date comes back. `404` for an unknown person. |
| POST | `/api/admin/film-model` | Admin | Body: `on`. Switches the bundled trained film model, series table and feel table on or off for everyone and clears everyone's cached picks. Returns `on`. The overview's `film_model` gives `on` and `info` (file, films, size in MB, source, citation; `null` without a usable model file). |
| POST | `/api/admin/buttons` | Admin | Body: any of `jellyfin`, `remux`, `moonfin` (true/false). Which "Open in ..." buttons title pages show. Returns `buttons`. |
| POST | `/api/admin/omdb` | Admin | Body: `key`. Tests and saves the OMDb key (IMDb and Metacritic scores); an empty key removes it. Returns `has_key` and a sample score. |
| POST | `/api/admin/mdblist` | Admin | Body: `key`. Tests and saves the MDBList key (Rotten Tomatoes critics and audience scores); an empty key removes it. Returns `has_key`, a sample and the rating sources it offers. |
| POST | `/api/admin/all-devices` | Admin | Body: `on`. Troubleshooting: for one hour, admins also see (and can play to) everyone's devices. Switches itself off. Returns `until` (unix time, `0` when off). |

## Imported history

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| GET | `/api/import` | User | Everything read from the person's Remux account and Netflix import, grouped (favourites, watched, Netflix, in progress, watchlist), with the person's own rating of each, plus their import settings (`prefs`). |
| POST | `/api/import/prefs` | User | Body: any of `fav_import`, `fav_watched`, `party_titles` (true/false). Whether Remux favourites are imported, whether a favourite counts as watched (either re-reads the person's Remux history straight away), and whether Group watch may name the titles behind this person's "Because ..." rows to the rest of the party (`party_titles`, off by default; changing only this reads nothing from Remux). Returns `{ok, prefs}`; `GET /api/import` returns the same `prefs`. |
| POST | `/api/import/netflix/preview` | User | Body: `csv` (the text of a Netflix viewing-history file, up to 12 MB), optional `profile`. Returns `profiles` when the file covers several and none was chosen; otherwise `matched` (TMDB matches with `netflix` name, `n` viewings, `last`, `dates`, `sure`, `known`), `unmatched`, `viewings`, `first`, `latest`. Stores nothing. |
| POST | `/api/import/netflix/save` | User | Body: `items` (the reviewed matches: `type`, `id`, `n`, `last`, `dates`). Saves them as watched on Netflix. Every item is checked first; one bad item saves nothing (`400`). Returns `saved`. |
| POST | `/api/import/netflix/remove` | User | Forgets everything imported from Netflix (the person's own ratings are kept). Returns `removed`. |

## Catalog link (add-on format)

A person's picks and watchlist as catalogs, in the add-on format used by Stremio and read by Remux and other apps.
Off until the person switches it on. The link is the key: anyone holding it can read these lists and nothing else.

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/api/addon` | User | `enabled`, `url` (the manifest link, empty when off) and the `catalogs` names. |
| POST | `/api/addon` | User | Body: `enabled` (switch) and/or `renew` (switch; replaces the link, the old one stops working). |
| GET | `/addon/<key>/manifest.json` | Link | The add-on manifest: four catalogs. |
| GET | `/addon/<key>/catalog/<movie\|series>/<id>.json` | Link | `id` is `swiftrecs-top` or `swiftrecs-watchlist`. Returns `metas` with IMDb ids; titles without one are left out, watched titles are left off the watchlist. |

## Ratings shown and trailers

| Method | Path | Access | Purpose |
|---|---|---|---|
| POST | `/api/prefs/ratings` | User | Body: `ratings`, a list of `tmdb`, `rt`, `rt_audience`, `imdb`, `metacritic`, or `null` to follow the server. `/api/me` returns the choice as `ratings`. |
| POST | `/api/prefs/look` | User | Body: `look`, `classic` or `minimal`, or `null` to follow the server. `/api/me` returns the person's own choice as `look` (`null` when following). |
| POST | `/api/admin/look` | Admin | Body: `look`, `classic` or `minimal`: the look everyone gets unless they chose their own. `/api/config` returns it as `look`. |
| POST | `/api/admin/ratings` | Admin | Body: `ratings` (same list). What everyone sees unless they chose their own; `/api/config` returns it as `ratings`. |
| GET | `/api/title/<type>/<id>/trailer` | User | `youtube` (the trailer's key or null) and `logo` (a TMDB image path or null). The title `extra` answer also carries `logo`. |

## Plain-video trailers

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/api/trailer/<youtube key>/<video\|audio>` | User | The trailer's H.264 video (up to 1080p, no sound) or its AAC sound, passed on from YouTube. Honours `Range`. 404 when switched off, when yt-dlp is missing, or when the trailer cannot be had. |
| POST | `/api/admin/direct-trailers` | Admin | Body: `on` (switch). `/api/config` returns the result as `direct_trailers`. |

## Webhook

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| POST | `/webhook/remux?secret=` | Webhook secret | Receives Remux webhook events (JSON). Wrong secret: `403`. Each event is logged; `PlaybackStop` and `UserDataSaved` trigger an immediate history read for that user. |

## Page files

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| GET | `/static/...` | Public | Script and stylesheet for the page. |
| GET | any other path (not under `/api/`) | Public | The single-page interface (`index.html`). |
