# Changelog

## 0.9.3 - 2026-12-08

### Fixed
- **Scrolling a row sideways is no longer interrupted by previews.** While a row is moving (Shift and the wheel, a
  trackpad, the row's arrows) no hover preview opens, and an open one closes. Move the mouse again to open one.
- The slow zoom of the picture in the Home banner is steadier.

## 0.9.2 - 2026-12-08

### Changed
- **A short account menu.** Under your name there is now only Settings, History, Remote and Sign out. Links that the
  top bar already has (My taste, Group watch) are gone from it.
- **Profile is now Settings**, because that is what the page is. It lists each setting once, in groups: Your picks
  (Preferences, Imported from your server), Playing on a TV (TVs) and, for admins, This server (Admin). Old links to
  the Profile page still work.
- On phones the last tab is called More and also lists the pages the tab bar has no room for.

## 0.9.1 - 2026-12-08

### Changed
- Pills (the top bar mark, tab chips, buttons, badges) are a little rounder.

## 0.9.0 - 2026-12-08

### Changed
- **Changing page feels like one movement.** The banner or filter block at the top goes up and out, and the new one
  comes down after it. The rows lift or drop to the new page's height first, then slide across together, with empty
  space between the two pages. The rows coming in are level with the rows going out, and no poster is cut in half.
- **Titles pour out of their poster.** Opening a title unfolds the whole page out of the poster as one soft, flat
  shape, and Back pours it into the same poster again; the opening is the closing played backwards. If the title's
  details are still loading, the shape opens straight away showing the poster's own picture.
- **Softer shapes everywhere.** Posters have rounder corners, and cards, panels, buttons and pills use a curve that
  eases into the corner instead of starting suddenly. Pills are still pills.
- **Catalogs** starts as a full grid; once you pick a catalog the list stays on the left while you switch.
- **Rating a poster** (Loved it, Liked it and the rest) has the same look as the rest of the app.
- **Profile** is shorter: links that only repeated the top bar or the Home tabs are gone.
- Home tabs, Discover modes, overlays, menus, dialogs, toasts and the hover preview move with the same timings and
  never draw one thing over another while moving.
- Pressing the link of the page you are already on (Home, or For you while on For you) does nothing.

### Fixed
- A flash at the end of closing a hover preview, and stutters caused by work done while a page was moving.
- A title's big picture sitting too low after opening it from a page that was scrolled down.

### Notes
- GSAP 3 is now included (see Credits in the README); nothing uses it yet.
- The design rules and the reviewed motion mockups are in `docs/DESIGN.md` and `docs/motion-mockups.html`.

## 0.8.0 - 2026-12-08

### Added
- **Pages move.** Changing page in the main bar slides the old page off one side while the new one comes in from the
  other, as one strip, with nothing fading to black. The mark under the current page in the top bar slides from
  link to link with it. Opening a title or going Back slides the same way; a poster grows into its title page.
- **Profile pages open over the page you were on.** Profile, Preferences, History and the others rise over the page
  beneath, which settles back a little, and go back down when you leave.
- **Hover previews grow in place.** A poster widens into its preview and pushes its neighbours aside instead of
  snapping or covering them. Moving to the poster next to an open preview opens that one.
- **An Animations switch** under Preferences, kept per device. Animations are on unless you turn them off here; the
  device's own "reduce motion" setting is no longer followed, because Windows often has it off unasked.
- **Backups that work with the Picks extension.** Imported titles has Export and Import in the extension's backup
  format. Importing shows what would change first and only ever adds: nothing is removed, and nothing is written
  to your media server.
- **Cast and crew.** Title pages list the director or creator first, then the cast, then writers, the composer and
  other main crew.

### Changed
- The trailer in the Home banner plays only while you are at the very top of the page and stops when you scroll
  down. View details still opens the full trailer.
- On a phone the rows of tabs and filters swipe sideways.

## 0.7.1 - 2026-12-08

### Changed
- **Pulling a title page into its trailer is one movement that follows your scroll.** Going on up past the top, the
  words and the rest of the page slide down out of the window, the top bar slides up, and the trailer travels from
  its place to the middle and grows, all by as much as you scroll. Scrolling down takes it back the same way. Let
  go part-way and it carries on to the end it was heading for. Nothing fades on a timer any more.

### Fixed
- Leaving the trailer no longer scrolled the page underneath, which left the picture fading out in the middle of a
  half-scrolled page.
- The soft lower edge of the picture is back after leaving the trailer.
- The title and details stay in front of the picture while they leave, instead of slipping behind it.

## 0.7.0 - 2026-12-08

### Added
- **Group watch is now a party.** A party has a host and seats (4 to start, up to 8). The host fills an empty seat
  with the invite link, or adds someone on this server straight away.
- **Temporary seats.** A person the host adds is marked Temporary: the party uses their taste from the day they were
  added. Only they can bring it up to date, by signing in and joining. They see the party in their list and can leave.
- **Your say.** A second tab where anyone, the host included, can say "I'd watch it" or "Not for this party" on titles
  from the others' picks. It is optional: with no votes the picks use what SwiftRecs already knows. "Not for this
  party" removes the title from that party only, shows who removed it, and only that person can put it back.
  Votes never change anyone's own history, ratings or picks.
- **A Home page for the party.** A top pick with its reasons, then rows that combine people's tastes: top films and
  series, everyone's picks, because of things each of you liked, one person's genre meeting another's, each
  person's turn, works for most of you, genres and languages you share, new releases and hidden gems.
- **Why each title is picked.** "Works for everyone" or "Works for 3 of 4 - a stretch for Sam" under every card, and
  up to three reasons in its small card.
- **Mood for the party, two ways.** The host picks the mood for everyone, or everyone picks their own on their own
  device. Titles that fit everyone's mood come first, then those that fit most, and each says whose mood it misses.
- **Rewatches: None, Fewer or Allow.** Under the mood and filter searches in Discover and in a party. None leaves out
  what you have seen (as before), Fewer allows it ranked a little lower, Allow ranks it as normal.
- **Let my parties name titles I liked** (Imported titles page, off by default). When on, a party row may read
  "Because Sam liked Heat"; when off it only speaks of the kind of thing you go for.

### Changed
- Picks opens first for the host, Your say for everyone else. A party page refreshes itself when someone votes,
  joins or picks a mood.
- Party cards no longer carry your own watchlist, watched and "Not for me" buttons.
- A host can now seat a person without that person opening an invite. The party then sees how well each title fits
  them (never what they watched or rated) until they leave.

### Upgrading
- The database gains a table for party votes and a few columns. A backup of the old database is written first.
  Existing groups become parties with their members kept and at least 4 seats.

## 0.6.0 - 2026-12-08

### Added
- **Group watch.** Pick something everyone will enjoy. Make a group and share its invite link; each person joins by
  opening the link themselves. Every title gets a match for the group, a tag (Everyone's pick, Safe bet, Best for
  someone, A stretch for someone) and one dot per person showing how well it suits them. Rows take turns so the same
  person is not the one compromising on every pick, and there is a row of each person's favourites that the rest
  should enjoy. Choose who is watching tonight, films or series, whether to include titles some have seen, and a
  mood. People in a group see how well a title suits each other, never what anyone has watched or rated.
- **One player for every trailer.** The trailer fills the window with a few controls of our own (play, a line to move
  along, sound, full screen, close) that go away until the pointer moves. The Trailer button opens it from the start.
- **Pull past the top of a title page** and the page sinks and fades while the trailer playing there grows to fill
  the window, without restarting. Scroll down, swipe up or press Escape to go back.
- **Depth on scrolling.** The big picture moves more slowly than the page and the title a little faster.
- **A stand-in when a trailer has gone from YouTube**: the title's next trailer, then a clip from the film.

### Changed
- Trailer sound comes up over a second and a half.
- Trailers behind pages no longer switch off when a device asks for less motion. Data-saving mode still stops them.
- The top bar holds Home's pages only on windows 1600 wide and up, to make room for Group watch.

### Fixed
- Two quick taps on a button no longer zoom the page on an iPhone.

### Upgrading
- The database gains two tables for groups. A backup of the old database is written first, as always.

## 0.5.12 - 2026-12-06

### Fixed
- **Minimal on mid-size windows: no second bar over the banner.** Where the top bar has no room for Home's pages,
  they are now a row under the banner, as on a phone, instead of pills lying on the picture.

## 0.5.11 - 2026-12-06

### Added
- **Phones: trailers start by themselves.** Once the page has stopped scrolling, the first whole poster of the row
  nearest the middle of the screen widens to a film frame and plays its trailer silently; it stops when scrolled
  away. Only one at a time, sound only after its sound button is pressed, and not at all for people who asked their
  device for less motion or less data.

### Changed
- **Minimal is the default look.** Everyone who has not chosen a look gets Minimal, unless an admin saved Classic
  as the server's look. Classic is still there under Preferences and Admin.
- **One bar at the top.** On wide screens the Minimal look shows Home's pages (For you, What's new, Your stuff,
  Trailers, Stats) inside the top bar after "Home". On phones they are a row under the banner, not on the poster.
- **Search is an icon.** On every screen the search box is a round icon that opens into the box when pressed and
  folds away again when left empty.
- **Phones: title pages show the poster.** Upright and edge to edge like the Home banner, thinning out into the
  page, with the title, facts and buttons centred over its foot. Both looks.
- **The banner's title stays put.** It has a slot of one height, so it is in the same spot on every slide and does
  not jump when its logo arrives. Phones show no description in the banner.
- **Releases is one page.** This week first, then back through the last weeks, then what is coming up, with two
  links to jump between the halves. "Notable only" is the starting choice.
- **Discover shows the common moods first.** Eighteen of them; "Show more" brings the other twenty-six.

## 0.5.10 - 2026-12-06

### Added
- **A second look: Minimal.** An artwork-first look in the same black and red: a floating glass menu, pictures the
  height of the window that thin out into the page, translucent buttons, chips and boxes, larger type, no hairlines.
  On a phone the banner is the poster edge to edge and a title page is centred under its picture. Choose it under
  Preferences; an admin sets the look everyone starts with under Admin. Classic stays the default.

### Changed
- **Phones: the Home banner is a poster card.** Upright, in a rounded card, with the facts and buttons at its foot
  and the links above it as pills. It no longer repeats the title the poster already carries.

- **Long text is folded.** A title's description shows two lines, a review or a biography three; a press shows
  the rest. The banner's description folds the same way.
- **Wide title pages have no empty band.** The title and buttons sit at the foot of the picture, so the rest of the
  page starts right under them.

## 0.5.9 - 2026-12-06

### Changed
- **Trailers behind title pages on phones and tablets too.** They were for mouse devices only. Still not for people
  whose device asks for less motion or to save data. Hover previews on rows stay mouse only.

## 0.5.8 - 2026-12-06

### Fixed
- **No black bands around trailers behind pages.** A trailer made with black bands above and below the film is now
  moved up so the film starts at the top of the page, and the fade into the page ends where the film ends. The still
  picture keeps its full height until the trailer shows.

## 0.5.7 - 2026-12-06

### Added
- **A banner of several picks on Home.** The top of Home now takes turns between your best film and series picks,
  fading from one to the next, with dots to jump between them. Resting the mouse on its text holds the current pick
  and plays its trailer silently behind it.
- **Trailers behind title pages.** A title's trailer plays silently behind the top of its page, with a button for
  its sound. Only the film is shown, never the player's own buttons: a trailer stays hidden until it has played
  without a break for a few seconds, so the first one on a row takes about five seconds to appear. Mouse only, and not for people whose device
  asks for less motion. The "Trailer" button still opens the full player.
- **Posters open up on hover.** Resting the mouse on a poster in a row widens it, in place, to a film frame: the
  picture fades into the trailer, with the title (as its logo when there is one) and the year on it, the poster's
  own buttons, and a sound button in the corner. Trailers for the poster under the mouse and the two on either side
  are started out of sight, so moving along a row finds the next one already running. Opening the title carries the
  running trailer over to its page (in browsers that can; otherwise it starts again from where it had got to).
- **Trailers as plain video (optional, on by default).** The server fetches a trailer's video and sound with the
  yt-dlp library and the page plays them in its own player: nothing is drawn over the picture and it starts in a
  second or two, not five. Only the hovered poster plays; the rest of its row is only looked up. Whenever a trailer
  cannot be fetched, YouTube's own player is used as before. YouTube's terms do not allow for fetching its videos
  this way, so there is a switch under Admin > Trailers (or `DIRECT_TRAILERS=0`).
- **The Trailer button pauses the trailer behind the page** and shows the still picture until the player is closed.
- **On phones, "Play on…" opens as a sheet** over the page, not further down it.
- **Trailer sound is remembered** on the device, for hovered posters and title pages alike.
- **Posters are a tenth larger.**
- **Arrows on every row** to scroll it a screenful with a mouse.
- **Choose which ratings you see** (TMDB, Rotten Tomatoes critics and audience, IMDb, Metacritic) under Preferences.
  An admin sets what everyone sees by default under Admin.

### Changed
- **A cleaner look.** Title pages are laid out over the backdrop, with the title as its logo, round icon buttons for
  watchlist, watched, loved, liked and not for me, and the rest of the page below. Rows no longer show a scroll bar,
  and with a mouse posters no longer carry a caption (hovering names them). The big pictures keep the film's own
  shape, so nothing is cut off at the sides, and thin out into the page over a long fade that ends above a trailer's
  own black band, so there is no line where they end; the trailer behind a title page is shaded less. On Home the
  first row sits in the foot of the banner. Phones keep captions.
- The separate "Trailer" section on title pages is gone; the trailer is behind the page and under the Trailer button.

### Fixed
- **Ratings cut off on phone posters.** The badge shrinks to fit; on the narrowest posters the Rotten Tomatoes scores
  stay and the star gives way.
- Saving the favourites switches no longer discards other saved preferences.

## 0.5.6 - 2026-12-05

### Added
- **Reviews on a title's page.** Up to four viewer reviews from TMDB, shortened, each with a link to the full text,
  and two links to read more: all reviews on TMDB, and the title on Rotten Tomatoes. Rotten Tomatoes does not offer
  its reviews to other software, so its reviews are linked to, not copied.
- **Catalogs for other apps (optional).** Under Preferences, each person can switch on a private add-on link, in
  the format Stremio uses. Added in Remux or Stremio, it gives four catalogs: top film picks, top series picks, and
  the film and series watchlist. It is off by default, the link can be replaced or switched off, and SwiftRecs adds
  nothing to the other app itself.
- **Drag rows sideways with a mouse.** Hold the mouse button on any row of posters and drag. The wheel is left
  alone, so it always scrolls the page.
- **"Partly watched" for series.** A button on a series' page takes you to "Which episode are you up to?", and shows
  "Up to S2 E5" once that is set. The watchlist shows the same for series you are part way through.
- **The stretch pick is labelled.** The one pick in each top row from outside your usual taste now carries a
  "Stretch pick" badge. It was meant to since 0.5.0, but the page never showed it.

### Changed
- **Liking a title no longer takes it off your watchlist.** Only marking it watched or "not for me" does.
- On the watchlist, a title you only rated says "Rated", not "Watched".

### Fixed
Found in a review of the whole code base:
- **A Remux hiccup could wipe everyone's synced history.** If Remux answered with an error while SwiftRecs read
  watch history (for example while Remux was restarting), SwiftRecs took that as "nothing watched" and removed the
  synced history until the next good read. A failed read is now skipped.
- **Picks built while TMDB was not answering were kept for 12 hours**, which could leave an empty or thin home page.
  They are now rebuilt on the next visit.
- **The saved Remux key could be sent to a different address** by an admin changing the Remux address without
  entering the key again. The saved key is now only used for the address it was saved for.
- **Play on TV** only reports success straight away when the TV shows the title that was asked for; if something
  else started it says so. The OK press that could open the wrong title is skipped in more cases, a second play
  request for a different title no longer answers with the first one's progress, two "switch on" requests at once can
  no longer switch an Android TV on and off again, and a TV listed twice in Remux is matched to its live entry.
- **Webhook**: user ids are read in one form (plays were filed under an id nobody had), a burst of events now causes
  one history read, not one per event, and a badly formed request gets a refusal, not an error.
- **Rebuild list** could stop appearing after "Rebuild my picks", and could be pressed twice.
- **Remux watchlist titles looked removable** from the Home row and the watchlist page. They now say to remove them
  in Remux.
- Pages whose first request fails now say so (they showed a spinner for ever). "Add list" cannot be sent twice.
  Saving episode progress reports errors. A series whose seasons changed on TMDB no longer breaks its page.
- **Superheroes**: the limit of three per row now also holds in "More in <language>" and "Dubbed in" rows.
- The "feel" of your taste is now learned only from titles you have seen, not from ones saved for later.
- Opening Home, My taste and Discover together no longer builds your picks three times at once.
- Merging duplicate profiles (0.5.4) keeps the newer of two answers about the same title.
- Resetting a person as admin also clears their "Which parts?" answers.
- Remembered answers from TMDB older than two months are removed at start; they were kept for ever.

## 0.5.5 - 2026-12-05

### Fixed
- **Playing on an Apple TV could open the first title on the app's home page instead of the one you chose.** While
  waiting for the TV's app, SwiftRecs pressed OK to get past a "who is watching" screen. When the app was already on
  its home page, that press opened whatever was highlighted. OK is no longer pressed once the app is known to be
  signed in (on an Apple TV: once it is listed in Remux at all), and it waits longer before the first press. If an
  app really is waiting on a profile screen, choose the profile on the TV. Not yet confirmed on a real Apple TV.

## 0.5.4 - 2026-12-04

### Fixed
- **Everyone appeared twice under Admin, and signing in asked for the setup again.** Remux 0.43 began sending user
  ids in a second form (without dashes), so SwiftRecs took each person for someone new. Ids are now read in one
  form, and on the first start the duplicates are folded back into the original profiles: ratings, watch history,
  sign-ins and settings of both are kept. A backup of the database is written first (version 9 to 10).

## 0.5.3 - 2026-12-04

### Added
- **Marvel, DC and superheroes get rows of their own.** If superhero titles would take up a large part of your best
  picks, "Top series picks for you" and "Top movie picks for you" now keep only the three that fit you best, and the
  rest move to "Marvel, DC and superhero series for you" and "... films for you" just below. Most other rows hold at
  most three as well; rows about one title or person ("Because you liked", "Starring") are left alone. Films and
  series are judged separately, and nothing changes for someone whose picks they do not crowd.
- **Feel tags on a title's page.** Next to the genres, up to four dashed tags say how a title feels ("Slow-burn",
  "Dark", "Tense", "Funny", "Visually striking" and so on), most marked first. Only the scales where it stands out
  are shown.

### Fixed
- **Watchlist showed the wrong titles.** The page left out anything you had started or finished. It now lists
  everything on your Remux watchlist plus what you added in SwiftRecs, and says which is which and whether you have
  started or watched it. Remux is still only read, never written.

## 0.5.2 - 2026-12-04

### Added
- **Rebuild list.** A button at the right of the Home tab row appears once something that shapes your picks changes
  while the list is on screen (a rating, a "Which parts?" choice, episode progress, a watch count, languages or an
  import). Pressing it rebuilds the picks in place.

### Changed
- **My taste is back in the top bar**, after Watchlist. It stays in the profile menu too, and under "Me" on phones.

## 0.5.1 - 2026-12-04

### Fixed
- **0.5.0 did not start serving pages.** Every request, the health check included, failed with an internal error.
  The cause was not in SwiftRecs' own code: the image is built with the newest libraries, and a new
  `opentelemetry-api` release did not match FastAPI's built-in telemetry. That telemetry is now switched off
  (SwiftRecs never used it). Your data was not affected; the database upgrade to version 9 had already completed.

### Changed
- **Library versions are pinned** (`constraints.txt`), so a rebuild always gets the versions that were tested.
- **The image is tested before it is published.** The build starts the image and loads the app's pages and health
  check; if any of them fails, nothing is published.

## 0.5.0 - 2026-12-04

Better picks for series and newer films, and a way to say which parts of a title worked for you. The database moves
to version 9 (one new table; a backup is taken first, as always). Everything new reads small tables that ship in the
image; the server still never trains anything.

### Added
- **Which parts?** On the page of a title you have watched or rated, single out the story, cast, direction, genre or
  language: press once for liked, twice for not for me. A liked part counts as a like for that part even when the
  title was not for you, and a disliked part counts against it even when you liked the title.
- **How it felt.** The same panel shows where the title sits on seven scales (pacing, tone, tension, humour, emotion,
  plot, violence), for example "Pacing (slow)". Liking the pacing of a slow film asks for slower titles; disliking
  it asks for the opposite. Picks also lean a little towards the feel your liked titles share.
- **Outside your usual, familiar in feel.** A new row of titles in genres or languages you rarely pick whose pacing
  and tone match your favourites, and one such "stretch" pick, labelled as one, in each of the two top rows.
- **A series table** (`model/series-sim.sqlite`, 20 MB). For about 7,000 series, the 40 series most like each by
  keywords, creators, cast, genres and language, and the series closest to each film you liked. Series used to rely
  on TMDB's lists alone.
- **A feel table** (`model/feel.sqlite`, 1.7 MB) for about 28,000 films and series. Films up to 2019 are scored from
  the MovieLens Tag Genome; newer films and all series are estimated from their TMDB descriptions, trusted less, and
  marked "estimated from its description" on the title page.

### Changed
- **The film model now includes newer films.** It was retrained with 1,845 films from 2021 to 2026 that MovieLens
  has no ratings for (14,474 films in all, 26 MB). Films without ratings are matched by genres, keywords, cast and
  director, which is weaker evidence than ratings: their links are a hint, and popularity and review scores still
  carry most of the weight for new releases. Accuracy on older films is unchanged within 0.3%.
- The admin switch for the film model now covers all three tables.

### Known limits
- Feel values for series and newer films are estimates, typically 15 to 20 points off on a 0 to 100 scale, and some
  are plainly wrong where a description misleads (The Bear reads as a light comedy). Pacing for series follows genre
  more than real pacing. There is no "visual style" value for estimated titles.
- The series table knows what a series is about, not who liked it, so it is trusted less than the film model.
- Whether the feel nudge improves picks has not been measured; it is kept small unless you single a part out.

## 0.4.0 - 2026-12-02

Connected TVs are new in this release. **Apple TV** was tested on a real device (connecting, one-tap play with
Streamyfin, the remote, Reopen stream, Restart app). **Android TV** was tested on an NVIDIA Shield with network
debugging switched on (connecting, opening apps, one-tap play with JellyWatch and Wholphin); it has seen far less use,
and opening apps without network debugging is untested, so treat Android TV as experimental and please report what
you see. Samsung TV is not offered yet: the code is there but has never run against a real TV.

### Added
- **Connected TVs.** Connect an Android TV or Apple TV once (Me, TVs). SwiftRecs finds the TVs on
  your network; you confirm with the code or Allow prompt on the TV. After that, "Play on…" can switch the TV on,
  open the media app, wait for it and start the title, with no TV remote needed.
- **Two ways to open apps on Android TV**, because Android TVs stopped accepting "open this app by name" in August
  2026: through the app's link or Play Store page with no setup, or directly with network debugging, an optional
  switch per TV.
- **Personal and shared TVs.** Anyone can connect their own TV. An admin can connect a TV to share and choose who
  may use it; each of those people decides for themselves whether it shows up, with their own switch.
- **Now playing and a remote.** A bar shows what is playing on your devices, with pause and skip. The remote
  screen adds a seek bar, next and previous, stop and volume, and for a connected TV a power button and arrow keys.
- **Home Assistant.** Access tokens (Me, TVs) let Home Assistant read a TV's state and what it is playing, and
  send every remote command, including "play this title on that TV". Setup is in `docs/HOME-ASSISTANT.md`.
- **Reopen stream.** If you leave the app on a TV, the remote offers to put the same title (the same episode) back
  on, starting just before where it stopped.
- **Another app already open on the TV.** "Play on…" also offers a different player app open on the same TV
  ("Use Moonfin (open now)"), and says whose account a title plays under when the TV's app is someone else's.
- **Your Apple TV profile.** Each person picks their profile on an Apple TV (Me, TVs), and SwiftRecs now picks that profile on wake, so
  "Play on…" no longer stops on the who-is-watching screen.
- **A remote when a play fails.** If a title does not start on a TV, "Play on…" shows that TV's arrows, OK, Back and
  Home under the message, so you can finish by hand.
- **Faster starts.** A TV that is on with the app open skips the wake and the app launch. SwiftRecs no longer waits
  on an app that was closed while Remux still listed it, and only reports "Playing" once the title really changed.
- **Watch progress everywhere.** Posters show a thin bar for titles you are part-way through in Remux, and the title
  page says how far you got ("Watched 28:49 of 2:25:00", or the episode for a series).
- **Play from beginning.** When a title is in progress, "Play on…" says where it resumes and offers "Play from
  beginning" under each TV and device.

- **Restart stream and Restart app.** On the remote, Restart stream loads the title again from where it is, and
  Restart app closes the TV's app, opens it again and carries on where you were, for when an app stops responding.
- **Play, pause and stop that always reach the TV.** For a connected TV these also go as key presses on the TV
  itself, because apps can stop listening to the server while it still reports success.
- **JellyWatch and Wholphin on Android TV** (both need network debugging for that TV). JellyWatch is started
  fresh and its highlighted profile is picked before the title is sent, because it crashes when told to play on its
  who-is-watching screen. Wholphin does not obey the server's play command, so SwiftRecs opens it directly on the
  title, at the right position, as the person who pressed play (when they are signed in there without a PIN).
- **The app stays in front on Android TV.** If another app (a live TV player set to start with the TV, say) takes
  the screen in the first half minute after SwiftRecs opened the player, the player is put back.
- **Honest power state.** A TV is only woken when it is really off, "Switching the TV on" is only shown then, and
  a title still listed in Remux after the app was closed no longer counts as playing.

### Changed
- The database moves to version 8 (four new tables). A backup is written first, as with every upgrade.
- New libraries are included: `androidtvremote2`, `pyatv`, `adb-shell` and `aiohttp`; `srptools` is held below
  version 2, which breaks Apple TV pairing.

## 0.3.3 - 2026-12-01

### Changed
- **New look for the artwork.** SwiftRecs has a new icon (a red clapperboard with a gold star) and wordmark, used for the
  app icon, the browser tab, the header and the sign-in screens.
- Rating icons (star, tomato, splat, popcorn) are redrawn in the same glossy style.
- Every universe has a new picture in place of the old line symbol.
- The bottom bar on phones has lighter, rounder icons.

## 0.3.2 - 2026-12-01

### Added
- **Dubbed titles, per language.** "Which languages do you watch in?" now has a switch for each one: "Hindi —
  also show titles dubbed into Hindi". Switched on, titles made in other languages that have (or very likely have)
  Hindi audio count towards Hindi in your picks, and a "Dubbed in Hindi for you" row appears on Home. This replaces
  the old Yes/No question; earlier answers are kept. SwiftRecs learns which audio languages a title has from the
  stream labels your server has already stored (read-only, for titles someone opened or watched) and from the
  MyDubList anime dub lists, and guesses cautiously otherwise. "Hindi audio available" is shown on cards and
  title pages only when confirmed. People who choose no dub languages get the same picks as before.
- **A trained film model**, included in the image. It is learned from the 32 million ratings in the MovieLens dataset
  plus TMDB tags, and knows which films people tend to like together for about 12,600 films, including several
  hundred Indian-language ones. For films it knows, it now leads the "people who liked this also liked" part of
  every score; series and most films after 2023 work as before. It adds about 24 MB to the image, about 1 MB of
  memory and under a second per rebuild, and can be switched off under Admin, Trained film model.
- Discover by mood has lighter options: Chill and easy, Witty and fun, Feel-good, Sitcoms, Case of the week,
  Cops and detectives, Friends and found family, Rom-com and Small town. Moods are now split into "How it should
  feel" and "What it is about", so a tone and a subject are easy to combine.
- **Anime** is now a taste of its own. Choose it in your taste groups (first-run setup or Preferences), or just like a
  couple of anime titles, and you get "Anime series for you" and "Anime films for you" rows on Home. Anime is no
  longer marked down for being in Japanese when you have not chosen Japanese as a language.
- **Release tracker** (Releases in the menu, or the Release tracker tab on Home): every film or new series released
  in the last 45 days or coming in the next 90, in your languages, grouped by week. Small releases are included, with
  no minimum votes or rating; "Notable only" gives a shorter list. Track an upcoming title and it goes on your
  watchlist, stays on the tracker whatever the filters, and moves to "Just released" when it comes out.

### Changed
- The trained film model now adds to "people who liked this also liked" instead of replacing it: a film never
  scores lower with the model than without, the model's say depends on how many of your likes it knows (little,
  if you mostly watch series or regional films), and it reads your whole history, not just your top 40 titles.
- Picks lean less on the same few famous films: a film very close to one title you love can now beat one loosely
  tied to many, and films that are "similar to everything" count for less. Your language mix with the model on
  stays as it is with it off.
- Good reviews only lift titles that already fit your taste; a well-reviewed title no longer rises on reviews alone.
- "Because you liked" rows and "More like this" on a film's page start with the film model's closest matches.
- Discover, mood picks, releases and people pages now use the film model too, not only the Home rows.
- With nothing rated yet, the first titles to rate include the films that tell the most about your taste.
- "Liked it" now counts for more than simply having watched something.
- The release tracker also shows new seasons of series you watch, liked or track, marked "Season 2", "Season 3"...
- Discover by mood finds more series and non-English titles by lowering the vote minimum when results are thin,
  and says plainly when a mood has few titles in your languages.
- Remux libraries that hold nothing SwiftRecs can show (such as box-set libraries) are marked empty and listed last.
- Resetting someone's taste now also clears their logged viewings, as the confirmation says.

### Fixed
- A film series could show a later part (Iron Man 2, Age of Ultron) before the first one you have not seen in
  lower rows; the watch-order rule now applies to every row, and a weak first film is no longer promoted on its own.
- A title you disliked, or only put on your watchlist, could be named in "Because you liked ...".
- Remux favourites and watchlist entries never aged, so "More like what you have watched lately" never appeared.
- The X-Men universe page was empty; series-only universes (Game of Thrones, The Boys) now always show their series.
- "Short" length filters could return films slightly over the limit.
- Bad input to several actions (ratings, languages, viewings, imports, admin switches) caused server errors or was
  stored; it is now refused. Switching the film model "off" with the text "false" turned it on.
- Unknown API addresses returned the app page instead of "not found"; a missing title's extra details now say not found.
- The admin page could fail with a damaged model file, and a replaced model file needed a restart.

## 0.3.1 - 2026-12-01

### Fixed
- "Play on..." listed other people's devices to Remux administrators, so an admin could start a title on someone
  else's screen. Everyone now sees only devices signed in to their own account, and the server refuses a play
  command aimed at any other device.

- Discover by mood: choosing three or more moods returned titles matching any one of them. Every chosen mood now
  has to match, and if too few titles do, the page says so and which mood it left out.
- Discover by mood allows up to three moods, and "match all" filters up to three genres, since more leaves nothing.
- "True story" used the History genre, which is mostly period drama. It now uses TMDB's "based on true story" tag.
- Thriller, horror and romance moods returned nothing for series, which have no such genres; they use keywords there.
- History listed a title once for every way it was known (watched, favourite, rated, marked as seen), which looked
  like duplicates. Each title now has one row, with those shown as tags.
- Title pages with no trailer or cast, and Stats pages with no repeat actors or directors, showed the word "null"
  in place of the missing section.

### Added
- Twenty-four more universes with their own symbols, including Spider-Man, Batman, The Conjuring, Star Trek,
  Alien and Predator, John Wick, the YRF Spy Universe, the Maddock Horror Comedy Universe, Game of Thrones and
  Breaking Bad. Universes that are mostly series open with series shown.
- Twenty more moods in Discover, from heists and spies to time travel, courtroom, sports and anime.
- **More home rows learned from your taste**: trending titles that suit you, themes that recur in what you like
  (for example "Investigation" or "Spy"), genre blends ("Thriller meets Crime"), directors and actors you keep
  choosing, critically acclaimed picks, "More like what you have watched lately" and "Something different". Each
  appears only when there is enough evidence for it. "Because you liked" is limited to two rows to make room.
- **Import from Netflix**: upload your Netflix viewing-history file on the Imported page, review the matched titles,
  and import them as watched. Each person imports their own, and can remove the import again.
- A **Troubleshooting** switch in the admin panel that lets admins see everyone's devices under "Play on..." for
  testing remote play. It is off by default and switches itself off after an hour.

## 0.3.0 - 2026-11-30

### Added
- **Watchlist.** A bookmark on every poster and an "Add to watchlist" button on title pages, a Watchlist page, and a
  "Your watchlist" row on the home page. Titles leave the list when you watch or rate them. Titles on your Remux
  watchlist are shown too.
- **Rotten Tomatoes critics and audience scores**, shown as a tomato and a popcorn bucket (each with a "rotten"
  version below 60%) on posters, the home banner and title pages. They come from MDBList and need an MDBList API
  key, entered in the admin panel.
- **Imported from your server** page: everything read from your account, grouped as favourites, watched, in progress
  and watchlist, each rateable. It appears during first-time setup when there is something to show.
- Per-person favourite settings: import favourites (on by default) and treat favourites as watched (on by default).

### Changed
- Favourites now count as "Liked" (they previously counted as "Loved").
- OMDb is no longer used for Rotten Tomatoes, because it stopped providing those scores. An OMDb key still adds IMDb
  and Metacritic numbers when there is no MDBList key.

## 0.2.6 - 2026-11-30

### Added
- Ratings on every poster and on the home banner: a star with the TMDB score, plus a tomato with the Rotten
  Tomatoes score when an OMDb key is set. Tomato scores load as posters scroll into view and are cached for a week.
- A **Rotten Tomatoes scores** card in the admin panel, to add, test and remove the OMDb key in one place. Before
  this the key could only be entered on the connection form, where it was easy to miss.

## 0.2.5 - 2026-11-30

### Added
- The admin panel shows which version is running and whether a newer one has been released.

- An **Open in Remux** button that opens the title in Remux's own web player (off by default).
- Admins can turn the Open in Jellyfin, Open in Remux and Open in Moonfin buttons on or off for everyone.

### Changed
- The button that opens the Jellyfin web player is now labelled "Open in Jellyfin" (it was "Open in Remux").

## 0.2.4 - 2026-11-30

### Added
- **Open in Moonfin** on title pages. It uses Moonfin's `moonfin://item` link, so the title opens in the Moonfin app on
  the same phone, tablet or computer (Android, iOS, Windows, macOS, Linux), including titles that were in no library
  a moment ago.

## 0.2.3 - 2026-11-30

### Fixed
- Signing in on a second browser, phone or address signed you out everywhere else. Each sign-in now gets its own
  session, so you stay signed in on all of them. Signing out affects only the browser you do it in.

## 0.2.2 - 2026-11-30

### Fixed
- The container restarted in a loop when Unraid's Tailscale integration was enabled. The start command relied on
  shell quoting that Unraid's Tailscale wrapper does not preserve, so the server never started. It is now a plain
  `python -m app`.

## 0.2.1 - 2026-11-30

### Added
- Each version is now published as a GitHub Release, with its notes taken from this changelog.

No changes to the app itself since 0.2.0.

## 0.2.0 - 2026-11-30

### Added
- Stats page rebuilt: range switch, headline numbers with streaks, viewings per month, by day of the week and by
  time of day, a 26-week viewing calendar, ranked taste bars, top actors and directors with photos, and Most
  rewatched and Recently watched rows.
- SwiftRecs' own admin role: the first person to sign in is the admin, and admins can make or remove other admins.
  Existing installs keep any Remux administrator who has used the app.
- Admin panel redesigned, with summary numbers and a people list.
- Profile page (click your avatar, or "Me" on phones) with sign out, and a Preferences page to edit languages,
  dubbed content and moods after setup.
- Back button in the header.
- In-app confirmation dialogs for important actions; resetting someone's taste requires typing their name.
- Title pages: large banners for the universe and film series a title belongs to, and optional Rotten Tomatoes,
  IMDb and Metacritic scores (needs a free OMDb API key).
- Original symbols and colours for the ten built-in universes.
- Database versioning: an automatic backup before each upgrade, and a refusal to open a database written by a
  newer version. `scripts/test_upgrade.py` checks that every released version upgrades cleanly.

### Changed
- Buttons, dropdowns and text fields are pill-shaped throughout.
- Being a Remux administrator no longer makes someone a SwiftRecs admin.

## 0.1.1 - 2026-11-30

### Added
- Phone layout: a compact header, a bottom tab bar (Home, Discover, Catalogs, History, Me), full-width title-page
  actions and larger touch targets.
- Home-screen app support: web app manifest, icons, full-screen mode and spacing for the notch and home bar.

### Fixed
- Taste setup: answering "Yes" to dubbed content showed `[object HTMLParagraphElement]` instead of the language
  choices.
- Text fields no longer make iOS zoom in on focus.

## 0.1.0 - 2026-11-30

First release.

### Setup and sign-in

- First-run setup screen for the Remux address, Remux API key, TMDB API key and an optional external Remux
  address; both keys are checked before saving.
- Sign-in with Remux username and password; passwords are not stored.
- Remux administrators are SwiftRecs administrators.
- Connection settings stored in the database, with environment variables as fallbacks.

### Taste profile

- Three-step taste setup: languages (16, "sometimes" or "a lot"), dubbed-content preference, mood groups,
  and rating titles as Loved / Liked / Fine / Not for me.
- My taste page with language mix, genre scores and rated titles; "Rate from my history" for watched titles
  not yet rated.
- Watch history, favourites, watchlist, ratings and part-watched films read from Remux for every user every
  15 minutes, plus an optional Remux webhook for immediate updates.
- Per-play viewing log, rewatch detection, a watch counter with month and year picker, and
  "Which episode are you up to?" for series.

### Recommendations

- Candidates from TMDB recommendations for each liked title, same-language thematic neighbours via TMDB
  keywords, and discovery by language and genre.
- Scoring by audience overlap, genre fit, shrunk rating and language, with a quality floor.
- Language-calibrated, genre-diverse re-ranking of the top rows.
- Franchise watch-order logic: start of a series or the next unseen film; stand-alone franchises lead with a
  strong entry; team-up films wait for their universe.
- A short reason on every pick.

### Pages

- Home tabs: For you (Continue watching, top picks, "Seen any of these?", Because you liked, Worth a rewatch,
  Hidden gems, per-language rows), New releases, Your stuff, Trailers, Stats.
- Title pages with Play on..., Open in Remux, ratings, trailer, activity, watch counter, cast, similar titles
  and franchise links.
- People pages with filmography, sorting and filtering.
- Franchise and shared-universe pages in release order with progress tracking.
- Discover by mood options or by filters.
- Catalogs: Remux libraries, shared universes and personal MDBList lists.
- History with per-source filters and a Rewatched view.
- Admin panel: connection, manual history sync, rebuild picks, webhook address, per-user overview and taste
  reset.
- Undo for marking as watched, "Not for me" and rating changes.

### Remux integration

- Titles not in any library are found through Remux search (matched by TMDB or IMDb id) and opened once so
  Remux stores them.
- Remote play to Remux devices through the sessions API, with a check that playback started.
- Read-only otherwise: no changes to Remux catalogs, addons, collections or settings.

### Packaging

- Single Docker image `ghcr.io/daivikpatel9/swiftrecs` with a health check; all data in one SQLite file
  under `/data`.
- Unraid template in `unraid/swiftrecs.xml`.
- GitHub workflow that publishes the image for version tags.

### Not included yet

- A MovieLens-trained collaborative model (a hook exists in the engine, but no model ships).
