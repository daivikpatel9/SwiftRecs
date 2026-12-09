# SwiftRecs design philosophy

This is the standard every screen, control and movement in SwiftRecs is held to. It applies to the whole app, not
only to the parts that have been asked about one by one. When a new request adds a rule, it is added here, and the
rest of the app is brought in line with it.

The aim in one line: **the app should feel alive, fluid and effortless, the way Apple's own apps do, and nothing in
it should feel harsh.**

## 1. It is about what happens, not only how it moves

Smoothness is mostly decided before any animation plays.

- **Nothing loads in front of you.** What a page is drawn from is fetched ahead of time (the main pages after the
  app opens, a title when the pointer rests on its poster or a finger lands on it) and kept for a few minutes, so a
  page arrives already filled. A movement carries the real page, never a placeholder that fills in afterwards.
- **Nothing changes under a movement.** An answer from the server that arrives while a page is still moving waits
  until it has landed.
- **Back returns you to where you were.** The same scroll position, the same place along each row.
- **Nothing teleports.** Anything that appears, disappears or changes place travels there. If it cannot travel, it
  dissolves; it never pops.
- **Every movement starts clean.** It is held on its first frame until the page behind it is painted, so it never
  skips its beginning.

## 2. Movement

- **Everything that can ease, eases.** No linear or instant changes of position, size, colour or opacity anywhere:
  pages, menus, dialogs, tabs, rows, buttons, switches, toasts, players.
- **Springs, not timers.** Whole pages and anything that follows the hand settle like a spring without a bounce.
  Small things use one shared soft ease-out. Durations are short for small things, longer for whole pages.
- **The pieces move, never the page.** On a change of page nothing with an edge crosses the window. Posters leave
  and arrive one by one, like a wave along each row. Headings, filters and panels fade with a small rise. Whatever
  is on both pages (the top bar, a shared row of tabs, the same banner) does not move at all. A banner that changes
  cross-fades in place; one that has to go slides up and what is below rises into its place; one that arrives comes
  down from above.
- **Element by element, everywhere.** The same holds for content that arrives late, for parts of a page that
  switch, and for things that open and close.
- **A poster opens into its page** from its own place, like an app, and the page closes back into the poster.
- **The top bar moves with the page.** Its mark slides from link to link.
- **Things react.** What you touch responds at once: a press gives a little, a poster under the pointer grows and
  makes room for itself by moving its neighbours, a pull follows the finger or the wheel by exactly as much as you
  move it and can be reversed at any point.
- **Interruptible.** A second action never waits for the first movement to finish.
- **No fade to black, ever.** Two pages changing places are both visible the whole time.
- Only transforms, opacity and clipping are animated on whole pages, so the movement stays smooth.
- People can switch animations off under Preferences. The device's own "reduce motion" setting is not followed.

## 3. No harsh lines

- **No borders you can feel.** No outlines, dividers or underlines doing the work of separating things. Surfaces
  are told apart by a soft change of tone, by space, and by very soft shadows.
- **No hard page edges.** Where a picture or a page ends, it fades out. Two pages are never butted edge to edge;
  during a movement the trailing edge dissolves or carries a wide soft shadow.
- **Eased corners everywhere.** One scale of corner sizes for the whole app, corners inside corners share a centre,
  and the curve is the smooth "squircle" kind wherever the browser allows it. Buttons stay pills. Posters never
  have hard corners.
- Pictures that end inside the page (banners, title art, trailers) melt into the background.

## 4. Look

- Neutral black ground, red accent, dark only.
- Calm and deliberate: nothing decorative for its own sake, nothing that looks generated.
- The same control looks and behaves the same on every page, on a phone and on a wide window.
- Text over pictures always stays in front of them and readable.

## 5. Players and trailers

- The trailer in the Home banner plays only at the very top of the page and stops when you scroll down.
- On a title page, pulling up past the top takes the page out and brings the trailer to the centre as one movement
  that follows the scroll, and scrolling down takes it back the same way.

## 6. How this is used

- A change is not finished until it has been checked against this page, including the parts of the app the change
  did not set out to touch.
- When something here cannot be met (a browser limit, a cost in speed), it is said plainly rather than
  approximated silently.

## Log of what was asked

- 2026-12-08: one coherent, scroll-controlled trailer movement; nothing teleporting; text stays on top.
- 2026-12-08: hover previews move instead of snapping, and push neighbours aside instead of covering them.
- 2026-12-08: pages move when switching; no harsh switches anywhere, including opening Profile.
- 2026-12-08: Apple-style design, eased corners for everything, smooth and effortless.
- 2026-12-08: ignore the device's motion setting; a switch in Preferences instead.
- 2026-12-08: no going to black between pages; the top bar shows the movement too.
- 2026-12-08: no borders or harsh lines; no choppy movement; everything preloaded; no harsh page edges.
- 2026-12-08: movement should feel alive and react; every animation that can be eased should be.
- 2026-12-08: opening a title should be seamless, at the level of Apple's own open animation; smoothness is about
  what the app does, not only the animation.
- 2026-12-08: corners should be the eased "squircle" kind everywhere.
- 2026-12-08: this philosophy applies app-wide, not only to what is named explicitly; this page is kept up to date.
- 2026-12-08: when switching pages no line may be visible at all; pages sit next to each other; posters are never
  cut at a page edge (let them run past it, or zoom out); banner and trailer fades extend and leave later if needed.
- 2026-12-08: whatever stays the same between two pages (the top bar, anything shared) does not move; only what
  changes slides.
- 2026-12-08: page changes move the pieces, not the page, poster by poster; the banner has no hard edge, and nothing
  else does either.
- 2026-12-08: animate element by element, on every page of the app.
- 2026-12-08: a poster going back from its hover preview must not flash.
- 2026-12-08: correction on page changes: everything slides the full way, row by row, each poster its own object
  with a small lag (a loose train, not a block); pieces need not end together. Anything that appears gets a
  movement. Nothing may be even slightly choppy: smoothness is a hard requirement, measured, not assumed.
- 2026-12-08: no flash at the end of a movement (seen at the right edge on page changes); find and remove every one.
- 2026-12-08: Catalogs: a full grid when nothing is chosen; with a catalog chosen the sidebar stays put and only the
  content beside it changes.
- 2026-12-08: nothing is drawn on top of something else during a movement: the old leaves before the new takes its
  place (or follows it out in the same direction); no two texts or posters share a spot. Web only for now; a native
  app is a maybe for later.
- 2026-12-08: "just make the animations like Apple": use Apple's own vocabulary, restrained and consistent, and
  stop inventing movements. Top-level page change = highlight glides, content dissolves quickly with a very small
  shift. Going deeper = zoom from the poster (or a push when there is no source). Dialogs rise or scale in, menus
  grow from their control, posters lift on hover and dip on press. This replaces the long row-by-row slide.
- 2026-12-08: top-level page change = iPhone home screen paging. The background is one fixed layer that never
  moves; the top bar is the dock; everything on top slides sideways, old and new side by side, same direction and
  speed. The moving layers are transparent (no box, no edge); the banner's picture is feathered on every side.
  The look stays as it is. (Replaces the quick dissolve noted above.)
- 2026-12-08: no stagger on page changes: every row starts together and moves as one sheet, like the home screen.
  Rows differ only naturally (how far each was scrolled, how many posters it holds).
- 2026-12-08: the top banner during a page change either slides up or gets a wide soft fade on its sides for the
  length of the move only. At rest it looks as it does today: no side fade or blur.
- 2026-12-08: it must read as elements moving, never a page. The things at the top (big banner, filters, page
  heading) are pushed out and pulled in with everything else; nothing appears, vanishes or jumps ("teleporting").
- 2026-12-08: the page change is one continuous motion (new elements one window-width behind the old, same clock).
- 2026-12-08: not everything slides. Only the pages in the top bar slide. Profile, Preferences and other pages
  reached from the profile menu or a button open as an overlay over the current page, which recedes and dims;
  closing reveals it as it was.
- 2026-12-08: on a top-bar page change the top section of a page (movie banner, or the heading with its filter
  block) moves vertically: the old one is pushed up and out, the new one pushes down from the top. Only what is
  below it (rows, grids) slides sideways. Same clock, one motion. (Corrects the note that the banner slides
  sideways.)
- 2026-12-08: no more changes to movements in the app until the owner has approved a mockup of them. The mockups,
  with every piece's start, length and easing, are in docs/motion-mockups.html; build exactly what is approved there.
- 2026-12-08 (on the mockups): normal speed is three quarters of the first draft. Nothing overlaps anything.
  Pages leave empty space between them. No poster is cut in half by a page edge while moving: at any spot there is
  a whole poster or empty space. Rows only line up where the user has not scrolled them.
- 2026-12-08 (on the mockups): opening a title is flat, never 3D. The whole title page (not only its picture) opens
  out of the poster as a soft rounded shape, rounder than the poster at the start, corners easing to none as it
  fills the window; Back closes the whole page into the same poster.
- 2026-12-08: Profile page: decluttered, nothing that is already in the top bar or the Home tabs.
- 2026-12-08 (on the mockups): opening a title is exactly the closing played backwards. Both are a flat Mac
  genie: the page pours out of / into the poster with a 2D warped outline (pinched to the poster, sides bending),
  no 3D. Pace like a Mac app opening from the Dock (about 0.8 s). (Replaces the plain rounded shape.)
- 2026-12-08 (on the mockups): the title warp is liked, but it must be spread over the whole shape (all sides), not
  mostly the top, and play 50% faster (about 530 ms).
- 2026-12-08 (on the mockups): title warp inverted: thinner across the middle and fatter toward the corners as it
  starts out of the poster. Approved to build.
- 2026-12-08: no intense curves anywhere: bends are gentle and corners are eased squircles, in movements too.
- 2026-12-08 (on the mockups): the title warp has no dip at the top; the top stays rounded so the shape never
  reads as an X mid-movement.
- 2026-12-08 (correction): the title warp was fine as approved and stays strong. "No intense curves, eased
  squircles" was about the elements themselves: every rounded thing in the app, at rest, is an eased rounded
  squircle (cards, posters, buttons, inputs, panels, menus, dialogs). It was never a request to weaken a movement.
- 2026-12-08 (on the mockups): the title warp is a little less squeezed across its middle (sides draw in about a
  third less). Everything else about it is unchanged.
- 2026-12-08: the rating panel over a poster (Loved it / Liked it / It was fine / Not for me / Haven't seen) is
  redone in the current look, like every other leftover of the old style.
- 2026-12-08 (with a picture): pills too. Nav highlight, tab chips, pill buttons, badges and fields are true
  squircles, not rounded rectangles or circular-arc capsules: sides run straight, the bend builds up gradually
  into the corner and eases out again (eased as in animation easing, on the curve). Just as round as before,
  never less. Straight-looking sides are fine; a sudden start of the rounding is not.
- 2026-12-08: page change: rows never travel on a slant. The lift (or drop) to the new page's row line goes first
  and the sideways slide starts a moment after, overlapping, as one movement. The rows coming in are on the same
  line as the rows leaving (they come in where the last rows were); the top part shifts up or down. (Replaces the
  diagonal glide.)
- 2026-12-08: pills stay pills. Their overall shape is still a pill with fully rounded ends; only the curve is a
  squircle curve (gradual onset out of the straight sides). They must never turn into squares or boxy rectangles.
- 2026-12-08: posters in the rows get more squircle rounding at rest (rounder corners, squircle curve), with
  everything that sits on or matches a poster kept in step.
- 2026-12-08: Catalogs, confirmed: full grid while nothing is picked; once a catalog is picked the sidebar is
  always visible and never leaves. The extension's catalogs page follows the same rule.
- 2026-12-08: pills a little rounder (pill curve 1.3 to 1.18), still a squircle curve.
- 2026-12-08: the menu under the name holds only the important things (Settings, History, Remote, Sign out) and
  nothing the top bar already has. The page that holds the settings is called Settings, never Profile; it is the
  second menu for everything else, each thing listed once.
- 2026-12-08: pressing the link of the page you are already on does nothing (no redraw).
- 2026-12-08: hover previews never interrupt scrolling a row sideways; the mouse has to move again to open one.
- 2026-12-08: the banner picture's slow zoom must not shake.
