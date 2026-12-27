# Pictures: faults already met

Here: kitty and sixel, the wallpaper, shadows, what a terminal can draw. Search for the word you are working on.

- **Shadow a command only when the replacement is complete, or being wrong is
  harmless.** The cat shadows `cat` on purpose: it is byte-identical in a pipe,
  so nothing can tell. The editor does not shadow `vi`, because it has no
  counts, no `.`, no registers and no marks, and somebody reaching for `vi` out
  of habit would find a different editor holding their file. It is `hvi`.
- **A module's builtins become commands, so its name shadows one.** The
  display module was called `screen` and `mod load screen` made
  `/usr/bin/screen` unreachable. For the cat that shadowing is the point; here
  it was not. Check a new module's name against `command -v` before choosing
  it. The module is `console` because it is a text display, and what it
  registers is `"display"` — the interface, not the backend — so a framebuffer
  or other backend could replace it without `most` or the vi changing.
- **A percentage darken is theme-dependent, not one constant.** `console
  darken`'s default (55, a 45% cut) scales a colour's own RGB value down by
  that fraction, which is a small absolute change on an already-dark face
  and reads as a soft, barely-there shadow -- but the same 45% off a
  near-white face lands on a flat medium grey, a hard block rather than a
  shadow. It shipped tuned only by eye against midnight, the default theme,
  and looked wrong the first time anything was drawn over paper, the one
  light theme: what read as a shadow elsewhere read as broken alignment
  there, since its right-and-down offset (one row, two columns) is what a
  real shadow looks like once it stops blending in and starts looking like
  a second, misplaced box. `DT_SHADOW_PCT` is now part of the colour
  scheme (`colours/*.json`, its `shadow` key), beside its other colours, chosen for paper by rendering a few
  candidates and comparing them to how subtle midnight's own shadow reads,
  not by eye against paper alone. A theme added later needs its own
  considered value here, not a copy of 55 -- check it against a light face
  before assuming it looks fine.
- **Root never reads a person's files on the login screen.** About Me and
  its picture are read by a child that has dropped to the person
  (`lg_as`), which hands back JSON and a PPM (`img -o ppm`); root parses
  the one and draws the other through the img module's own reader. Do not
  "simplify" it to an `img draw` of the person's own path: that hands a
  file anyone can write to libpng with root's rights.
- **A Python test named after a stdlib module shadows it.** `tests/email.py`
  hid the `email` package from everything the suite imported; the Mail
  suites are `mail.py` and `mailapp.py`.
- **The wallpaper is a picture under the text, and a background colour
  would hide it.** A region that owns its cells is dropped the moment they
  change, and the wallpaper is placed first and then drawn over by the bar,
  every window and the icons -- so until 0.99.79 it was dropped before the
  first flush ever sent it, and no desktop had ever shown a wallpaper as
  pixels, on sixel either (Gitea #104). `img draw -u` (`DP_IMG_UNDER`) is
  the path: such a picture owns no cells, goes out before the text, and is
  kept while its caller keeps placing it -- the first frame that does not
  takes it away. Two things that look optional and are not: the cells it
  covers are blanked with *no colours of their own* first, because a bitmap
  writes no cells (last frame's text would stay on top) and because a cell
  with a background colour paints over a picture the terminal composites
  below the glyphs -- the wallpaper-glyph fill that used to stand in for a
  picture would have hidden it; and the cost is the protocol's, not a
  choice (kitty: one placement, nothing again when a window is dragged over
  it; sixel: 24 kB, and 24 kB again on every drag frame). **That placement
  is bigger than this used to say.** It was written as "860 kB", which is
  about a 58x29-cell screen: the encoder sends `a=T,f=24` -- three bytes a
  pixel, uncompressed -- so it is `cols*cellw * rows*cellh * 3 * 4/3` bytes,
  and at 232x71 with an 8x16 cell that is **8.3 MB** (measured: 8,477,585).
  Free on a local terminal and 13.6 s at 5 Mbit/s, which is what "a
  `desktop -r` takes 10 to 15 seconds and then the desktop appears" turned
  out to be, since hold re-emits every picture to each new client
  (Gitea #129). Anything reasoning about what a picture costs should use the
  area, not that number.
- **A bitmap is not cells, so the console owns it.** A picture placed with
  `dp->image` becomes a region: the console encodes it once, skips the cells
  it covers in the diff, keeps it until the cells underneath stop matching
  the hash taken when it was placed, and only then paints them again (ADR
  0037). Two things fall out of that and both are deliberate -- a still
  picture costs nothing after the first flush, and nothing has to *tell* the
  console a window has closed. A caller that means to draw text over a
  picture says `DP_IMG_UNDER`, because a text cell paints its own
  background and would otherwise box out the bitmap behind every glyph;
  such a region owns no cells, goes out before the text and is forgotten
  once sent. Do not add a path that writes a bitmap straight at the screen:
  that is the Control Panel preview trap again, and this is the API it said
  was missing.
- **A payload the terminal cannot read is a payload it says nothing about,
  so the smaller encoding is not the default.** The kitty protocol takes a
  picture three ways: `f=24` raw pixels, `f=24,o=z` a zlib stream of them,
  and `f=100` a PNG. On the owner's own wallpaper at 232x71 those are
  2.11 MB, 0.65 MB and 0.47 MB of base64 -- and the smallest is **not** what
  ships, because everything here carries `q=2` (answer nothing, or the reply
  lands in the stream the key decoder owns), so a terminal that takes `f=24`
  and not `f=100` draws a blank rectangle and nothing anywhere errors. That
  is the 0.99.72 shape exactly, and konsole implements only part of the
  protocol.
  `console imgcomp zlib|png|off` chooses, `zlib` by default, Control Panel >
  Pictures > Compress Pictures (Gitea #129). The other half of the rule:
  **only the wallpaper is compressed** -- `cn_image` gates it on `im->over`
  alone. It was first gated on "a palette was chosen from this picture, or
  it is under the text", reasoning that a still is placed rarely, and the
  release gate refuted that: **the browser hands its page over on every
  frame it draws** (`mods/web/draw.c`) and the Image Viewer re-places on
  every zoom, so for two of the three callers that set that flag "a still"
  means "a different picture most frames". It surfaced as one `tests/web.py`
  check failing under the sanitizers and nowhere else, and the arithmetic
  says why: a page at 800x544 is 1.3 MB and deflating it is about 100 ms
  against a 0.7 ms frame budget. **`DP_IMG_CHOSEN` means "a palette was
  taken from this picture", which is not the same question as "will this
  picture change", and nothing in the ABI answers the second one.** The
  wallpaper is the only picture that is both placed rarely (the keep of
  0.99.96) and re-sent to every attaching client. `tests/media.py` checks a
  film's frame is still raw and `tests/kitgfx.py` that a picture owning its
  cells is too.
- **A picture under the text reached a held client not at all, and the
  emulator in the middle was throwing away the one thing that said so**
  (Gitea #165, fixed in 0.99.134). Zero APCs and zero images, for a held
  desktop with a picture wallpaper and for a bare held program alike, and
  identically with the compression off -- and `dt_autohold` holds every
  desktop, so this was every wallpaper on every terminal for the whole life
  of pixels in the desktop. What found it was a **report with a control case
  in it**: *"the previews work ... but when I apply, it's a black screen"* --
  a preview is `img draw -p` and owns its cells, a wallpaper is `-u` and is
  drawn under the text, same terminal and same held session, so the
  difference was that one flag and nothing about the encoding or the
  platform. The chain: `kitty.c` emits `z=-1`; `image.c` sends it **once**
  and then only marks it live (`if (im->over) im->live = 1`), so there is no
  second transmission to recover from; `tm_imgkeep` stored `r, c, rows,
  cols, id` and the bytes and **discarded the `z`**; and `tm_imghit` --
  "drop whatever covers this cell" -- then dropped the region on the first
  cell written inside it, which for a full-screen wallpaper is the menu bar,
  in the frame the picture arrived. `tm_img` carries `under` now and
  `tm_imghit` leaves one alone: **for a picture drawn under the text, a cell
  written inside it is not evidence it has gone.** Its lifetime is the
  console's own -- the `a=d` that `cn_imgowe` queues the first frame nobody
  places it, plus clear, scroll, resize and reset.
  Three things worth keeping. **Sixel never had it, and that is the tell**:
  `image.c`'s retire loop marks an id-less under-text region unsent when the
  cells above it change, because a sixel is *paint* and is re-painted -- so
  the flag must never reach it, and a kept sixel would be re-emitted over
  the text and the text would stop reading. **`z` is read with
  `tm_imgkeyc`, never `tm_imgkey`**, which answers `-1` both for an absent
  key and for `z=-1` -- the two cases this has to tell apart, a landmine
  sitting exactly where the fix goes. And the check has to **write a cell
  inside the picture**, or `tm_imghit` never runs and it passes against the
  broken code; the settled frame wants its own check too, since that is the
  state a desktop is in and `img keep` sends nothing to repair it with.
- **A terminal speaks one of two picture protocols, and kitty does not
  speak sixel.** It never has, and says so in its own documentation; its
  own graphics protocol is the only way to put pixels in it. `cn_gfx`
  nonetheless mapped a `$TERM` containing `kitty` to sixel from 0.99.72 to
  0.99.75, so every picture on the terminal the owner actually uses was a
  blank rectangle: the console claimed the cells, skipped them in the diff,
  and the terminal dropped the bytes. Nothing errored, and no suite could
  have caught it -- the harness is told what a cell measures and its
  terminal model happily recorded a DCS nobody would ever have rendered.
  Before writing a terminal's name in a capability list, check what that
  terminal says it does, not what the family it belongs to does.
- **A kitty picture is an object, so every one placed is deleted later.**
  Sixel is paint: writing over the cells removes it, which is the whole
  reason `cn_imgcheck`'s hash works. A kitty placement stays above the text
  until it is told to go, so `cn_img` carries an id, every path that drops
  or forgets a region queues `a=d,d=I` for it (`cn_kdel`, emitted by
  `cn_imgdels` *before* the diff so the text underneath paints in the same
  frame), and `cn_close` sends `a=d,d=A` -- leaving the alternate screen is
  not promised to take images with it. A replacement in the same rectangle
  keeps the id instead, since a transmission with an id already taken
  replaces what was there. Everything carries `q=2`, or the terminal's `OK`
  arrives in the stream the key decoder owns and its ESC lands in the
  Alt/Escape window.
- **Sixel needs the pixel size of a cell, and a wrong one spills.** It
  paints 1:1, so the bitmap is scaled to `w * cellw` by `h * cellh` -- by
  the *backend*, which is the only thing that knows the cell, rather than by
  each of the four modules that draw pictures. A terminal that does not fill
  `ws_xpixel` is treated as having no pictures at all, which is also what
  makes every pty test deterministic: `Term(cellw=, cellh=)` is how a suite
  says otherwise, and `tests/screen.py` keeps DCS *and* APC payloads out of
  its screen model and records them instead (`Screen.images`, and every
  kitty control string in `Screen.apc`), or a picture's own bytes would be
  fed to the grid as text. A chunked kitty picture is several escapes and
  one placement, which is what `Screen.images` counts.
- **Two caches, not one: a picture scaled to cells and the same picture
  scaled to pixels.** `img draw`'s cell path has had an LRU cache for
  releases and its pixel path had none at all, so `-m pixels` decoded and
  resampled the whole picture on **every call** -- 330 ms for a 3840x2160
  photograph onto a 232x71 screen -- and the wallpaper calls it every frame,
  because a region under the text is kept only while its caller keeps
  placing it (ADR 0037). A desktop in Pixels therefore cost 93% of a core to
  draw 2.7 frames a second, against 8.7% in half blocks; with
  `im_pixget`/`im_pixput` it is 9.5% (Gitea #108). The console's side was
  never the problem -- it transmits a picture once and sends nothing again,
  which the flush measuring 0 ms after the first proves. The pixel cache is
  **one** entry where the cell cache has `IM_CACHEN`, because the sizes are
  not comparable: that screen's pixels are 1856x1136x3, 6.3 MB, where its
  cell grid is 130 kB. Anything else that learns to draw pixels must come
  through the same cache, not add a third.
- **A fill decodes its glyph once, and a shadow darkens only what shows.**
  Both were per-cell work nobody needed: `cn_fill` went through `cn_put` for
  every one of a wallpaper's 16,472 cells, paying a `strlen`, a `u8dec` and
  a `u8w` each time to learn what the cell before it had already said (626
  us a full-screen fill, now 199); and a window's shadow darkened its whole
  `h` by `w` rectangle, 4,648 cells for one terminal, when the window's own
  face is drawn over all but an L of it a few lines later (193 cells, and
  the shadow now measures as nothing). Anything else that walks a rectangle
  a cell at a time is worth the same look -- and the cheap check is the
  call, not the frame: `console fill` timed 100 times in a loop said this in
  one run where the frame could not.
- **`console darken` is multiplicative, so a shadow is made *idempotent*
  rather than scheduled.** Darken the same cells twice and they come out
  twice as dark. The wrong answer -- tried for three releases -- is to work
  out which frame is *allowed* to cast a shadow, because that rule has to
  stay in step with every rule about what gets repainted, and it was wrong
  three times: 0.99.82 paired only the windows' shadows and shipped, so the
  bar's and an open menu's pulsed once a second; 0.99.84 paired those and a
  live session still saw a sticky note's shadow flicker while a window
  moved, because a window redrawing near another wipes a shadow that is then
  not cast again until the wallpaper next paints. `console darken -s` marks
  each cell it shadows (`CN_SHADOWED`, a console-private bit above every
  `DP_` flag -- never emitted, since the SGR builder tests each flag it
  knows by name) and leaves an already-shadowed cell alone; any ordinary
  write clears the mark, because `cn_put` and `cn_fill` assign the pen's
  attributes. So every shadow is cast on every frame and nothing is kept in
  step. **A test of this in palette colours passes against the broken
  code**: darkening a palette colour lands on another palette entry and is
  already idempotent, so it only bites in RGB, which is what every theme
  uses -- which is why the whole family survived so long untested.
  `tests/console.py` asserts cast-three-times equals cast-once, that
  *without* `-s` it does not, and that a rewritten cell gets its shadow
  back. Something drawn on the screen rather than through a pane -- the
  Control Strip -- **draws on every frame, like the bar, because its cells
  are not its own to keep.** It was gated on the wallpaper having painted
  (`DT_WALLDREW`) and otherwise once a second, which covered the wallpaper
  and left two cases out: "it disappears every second or so" was the first,
  and the second is that the strip writes at absolute coordinates *after*
  every window, so a window with no `_dirty` -- which is redrawn every
  frame -- wipes its cells, and with one window over it the strip was on
  screen in **5 samples out of 70**, flashing back every 620 ms (Gitea
  #125, 0.99.97; `cs_y` is 80% down the screen by default, so a window over
  it is the normal case). An idle desktop barely draws, and the frames it
  does draw were the wallpaper's own, which is why no suite caught it and
  why the check for it has to drive a window that asks for frames. The flag
  that would have done it precisely -- "a window covering this row was
  drawn" -- fires on every frame anyway in the case that matters, so it
  saves nothing and is a fourth rule to keep in step; drawing every frame
  costs 186 us against 23, 17% of a frame at 232x71, all of it this body's
  own two dozen console calls. `DT_WALLDREW` had no other reader and is
  gone. And where two windows
  overlap, one's shadow falls on the other: `dt_alone` says whether anything
  overlaps, and if anything does the wallpaper is not gated at all.
  Overlapping windows cost that saving. Say so rather than hide it.
- **The display hashes every pixel of a picture to recognise it, so a caller
  that knows the answer must say so.** `cn_image` ends with `cn_hash` over
  `iw * ih * 3` -- 6.33 MB for a screenful at 232x71 with an 8x16 cell, which
  byte at a time under tcc is **19.6 ms**, scaling with the area (4.7 ms at a
  quarter, 1.7 at a sixteenth). The wallpaper places its picture on every
  frame that paints, so that was being paid per frame: a whole frame with two
  overlapping windows and a 3840x2160 photograph in pixels measured 23.8 ms,
  of which `dt_wall` was 24.6 -- eleven times the frame time, for hashing a
  photograph that had not changed. `dp_api` version 6's `imgkeep` is the
  answer for that caller: img keeps a record of what it last placed under the
  text (path, pixel size, rectangle -- the pixel cache's own mtime check is
  what makes a changed file a miss) and asks the display to keep what it has,
  and a keep that finds nothing falls through to a real placement, so losing
  the picture any other way still heals itself. A frame is 2.2 ms now. A film
  and the browser still pay the hash, where every frame is a different
  picture -- Gitea #113, which made the hash itself cheap in 0.99.96: over
  `CN_HASHWORD` (64) bytes it is the 64-bit form read eight bytes at a time
  from an aligned pointer, and 6.03 MB went 14.9 ms to 3.45 (a repeat
  placement at 232x71, end to end, 17.5 ms to 4.7). **Under that threshold it
  is byte for byte the code that was there, because a word at a time
  everywhere was a regression on the path that matters**: a four-byte call
  costs 13.1 ns that way against 10.2, and `cn_imgunder` makes one per field
  per cell, every frame, for every region that owns its cells -- 49,416 of
  them for a full-screen sixel wallpaper, so 0.15 ms a frame, a fifth of the
  whole frame budget, to save 11 ms on a placement the keep has made rare.
  Measure the small calls as well as the big one before touching it again.
  The same pass made that per-frame path 23% cheaper rather than merely
  unharmed, by hashing a cell's three fields in one call of twelve bytes
  instead of three of four (0.500 ms a frame to 0.383): a `cn_cell` has a
  pointer between `cp` and `fg`, so they are not a contiguous run to hash in
  place and have to be packed into a local first. The ticket's other option
  -- `dp->image` taking an identity the caller already has -- was measured
  and **not** taken: after this a film's halved frame is 1.58 MB, about
  0.9 ms against a decode of tens of milliseconds, which is too little for a
  `dp_api` bump touching three modules, each needing a key whose failure mode
  is a stale picture on screen.
- **A desktop running an old image has to say so for as long as it is: a
  notification is an announcement, and what is needed is a state.**
  `dt_updcheck` noticed a new hibr on disk, sent one `dt_notify` -- which
  times out in a couple of seconds -- and set `DT_UPNOTED` to silence itself
  for good. The owner's own desktop ran **eight hours on 0.99.83** that way:
  through the release that fixed a segfault it had already died of, and the
  one that fixed what it was drawing. Every bug reported in those hours was
  against code replaced on disk, and every diagnosis was of code that was
  not running -- including two of mine, which cost a release built to
  explain a symptom whose cause was already fixed. `DT_UPNEW` is set while
  `/proc/$$/exe -ef "$HIBR"` is false and `dt_bar` draws `GL[reload]` beside
  the bell until a restart clears it, which a restart does by construction.
  **Check which binary is live before diagnosing anything a live session
  reports**: `ls -l /proc/<pid>/exe` says `(deleted)` and
  `/var/log/dpkg.log` says when each version landed. It is one command, and
  not running it cost most of a day.
- **The kitty protocol has two layers below the text, and a wallpaper wants
  the lower one** (Gitea #175, 0.99.136). A negative z is "drawn under the
  text"; only a z below **INT32_MIN/2 (-1073741824)** is "drawn under cells
  with non-default background colors" -- the protocol's own words. hibr
  placed an under-text picture at `z=-1`, so the desktop painted a window's
  face in a real colour and the terminal composited the wallpaper **on top
  of it**: every window, the menu bar, every dialog and the icons reduced to
  floating glyphs over the picture. `wm/wallpaper.hibr` had always assumed
  the lower layer -- it blanks exactly the cells the picture should show
  through and leaves every pane alone, saying "a cell with a background
  colour paints over a picture the terminal is compositing below the glyphs"
  -- and that assumption was simply never true. It could not have been seen
  before 0.99.134, because until then no picture wallpaper reached a held
  client at all and every desktop is held. Today `cn_imgz` decides: a
  picture under the text goes at `CN_ZWALL`, a window's picture at
  `CN_ZWALL + 1 +` its pane's place in the stack (capped at `CN_ZUNDER`),
  and anything else carries no z.
- **`/proc/<pid>/environ` of a process this shell has renamed is not its
  environment.** `pt_rename` memsets from `av[0]` to the end of the
  environment block, which is where the variables still are, so every part
  of a desktop reads back as 2,360 lines of nothing -- a grep for `TERM`
  finds no match at all, which reads as the process having no environment
  rather than as the rename having overwritten it. Read the **parent's**
  instead: the shell that started it is not renamed, and that is where
  `TERM=xterm-kitty` and `SSH_CONNECTION` were found while settling #215.
- **A hash of cell contents cannot tell "unchanged" from "changed to the
  same value", and that is the fourth bug it has cost** (Gitea #172, fixed in
  0.99.135). `cn_imgcheck` drops a region that owns its cells when
  `cn_imgunder(im) != im->under` -- "have the cells I was placed over been
  drawn through" -- which catches every covering thing that is **cells** and
  cannot catch a covering **bitmap**, since a bitmap writes no cells at all.
  The wallpaper picker clears its whole preview box to spaces every frame and
  centres a differently-shaped picture in it, so a region hashed over blank
  cells finds them blank again next frame and looks untouched for ever: two
  live kitty placements, one wide preview and one tall, measured as
  `placements=2 deletes=0` and not settling. The first hypothesis -- that
  nothing rewrote those cells -- was wrong and had to be retracted on the
  ticket; the picker does rewrite them, with the same value. Same blindness
  as #112 (an under-text picture dropped on a frame that painted nothing),
  #118 (a flush with nothing drawn answering about a frame that never
  happened) and #165 (the emulator discarding the `z`). **What makes the fix
  correct is not the hash but the model: the console holds one bitmap per
  cell, so two overlapping pictures is a state it cannot represent.** So
  `cn_image` drops any region its new one overlaps -- between two that own
  their cells **only**, because an under-text picture is below these by
  construction and the first window to show a picture would otherwise undo
  #165 -- using the **placed** rectangle, since a request can be clipped and
  what overlaps is what is on screen.
  Three alternatives died on evidence rather than taste, which is worth
  knowing before anyone reopens it: `img draw` cannot centre in a box ("its
  own resample always stretches to exactly the rows/cols it is given", which
  is why `img size` exists); `dp->image` carries **one** rectangle, so
  passing a box beside the placement is a `dp_api` bump touching every
  caller, which ADR 0037 already refused for a larger win; and a verb for a
  caller to retire its own region is a flag each caller sets, which this file
  already says is the list not to make.
  Two things about testing it. **The regression to measure first is Mail**,
  which draws an inline image per row of a laid-out message into one pane --
  whether two can share a cell was measured through `html lines` (a 5-row
  image at row 2, rows 3-7 its box, the next at row 10: they never touch),
  and had they touched this rule would have shown one picture where a message
  has two. And **a region's own delete is `d=I`**: the `d=A` that every
  console session ends with is `cn_close` taking them all, so counting `a=d`
  made one check pass for the wrong reason and two fail for a wrong one.
- **A setting that forces one answer must not skip the other questions
  asked beside it** (0.99.310). `gx_probe` returned at once when
  `HIBR_GFX` was set, since that is the picture protocol said outright --
  and the same round trip is where a display says it reports the mouse in
  pixels, speaks the kitty keyboard protocol and copies rectangles. Blit
  sets `HIBR_GFX=kitty` for every session, so every Blit display attached
  to a held desktop read as having none of the three, and Hover on Auto
  never came on there. The variable decides pictures; the asking happens
  regardless. `tests/holdpix.py` drives a pixel-reporting terminal with it
  set.
- **A picture that owns its cells cannot share the screen with a window
  above it, so a window's picture goes below the cells** (Gitea #374,
  0.99.312, ADR 0037). Any cell drawn inside an owning picture reads as it
  being drawn through, so a window overlapping one made it a new region
  every frame, deleted before it was sent -- a blank window while anything
  overlapped, which is what the Browser, YouTube and Boxer showed. Cutting
  around the panes above was refused because a shadow, a menu or a note is
  not a pane. On kitty a pane's picture is placed below the cells (since
  refined to `CN_ZWALL + 1 +` its pane's stack place, `cn_imgz`) with its
  cells blanked (`cn_imgblank`), kept by the pane rule alone; the wallpaper
  is at `CN_ZWALL` beneath it, because the layer's threshold is strict and
  there is no z between the old wallpaper and it. The check that names it
  is `tests/kitgfx.py`'s six, which fail against 0.99.311.
- **A picture crossing a display's edge is cut, not skipped, and one
  leaving a display loses its placement, not its image** (Gitea #492,
  0.99.473). The owner's tall screen is two Blit sessions, so a window over
  the seam is a picture neither display holds whole, and hold used to send
  it to neither. A kitty placement takes a source rectangle (`x=,y=,w=,h=`
  in the picture's own pixels, `c=,r=` the cells), so each display now gets
  its slice -- the size from the transmission's `s=,v=` or the newest
  frame's header; a sixel and a PNG with no stated size still cannot be
  cut. The other half was worse and older: a picture that left a display
  was deleted there with `d=I`, and **Blit remembers an image deleted
  outright and refuses its frames for good**, so a game moved off a
  display and back stayed black on it -- 2,955 `frame-deleted` refusals on
  the owner's machine. `d=i` removes only the placements; `d=I` is for
  the program deleting the picture, and the client's list keeps an unshown
  picture with a hash of 0 so that later delete still reaches it.
  `tests/holdseam.py`. **The same rule sank `hold upgrade`**: render's
  first-frame wipe was `d=A`, which deletes every image, and a client
  resumed across an upgrade (or re-asked what it draws) gets a first frame
  again -- so after every upgrade every game on every display was refused
  for good and lost its input route. Only a client's first wipe ever is
  `d=A` (`kwonce`, set by `hd_resume`); every later one is `d=a`,
  placements only. `tests/holdrenew.py` checks the bytes. **Anything that
  deletes a kitty image on a Blit display is a decision that it never comes
  back there**; ask whether the session still has it first.
- **A moved window's picture is moved, never replaced** (0.99.537, Gitea
  #559). The console matched a picture to its region by rectangle, so a
  window that moved had a "new" picture: a new id, the whole image again
  (a megabyte a step for a page), the old one deleted -- forwarded by hold
  to every display. The terminal dropping the old before the new had
  arrived is the transparent flash during a drag, and the bytes were the
  drag's lag. Now every transmission carries `p=1` and `cn_pset` moves a
  pane's pictures with it (`cn_imgmove`), sent as that placement alone;
  the emulator and hold each carry the move. Three places had to learn
  it, and a check of any one of them alone passes against the others'
  old behaviour: `tests/kitgfx.py` reads the console, `tests/holdpix.py`
  the client.
- **A picture with its own transparency goes above the cells, and the
  emulator took a positive `z` for a picture that owns them** (0.99.535).
  A tray icon on a see-through bar cannot be laid over one colour, so
  `"dpover"` sends it as `f=32` at `z=1` with the cells left as drawn.
  Hold's `tm_imghit` drops whatever a cell is written inside unless the
  picture is under the text, and "under" was read as a negative `z` -- so
  the first bar frame dropped the icon on every held display. Any explicit
  nonzero `z` is kept until deleted now. A fourth kind of picture is a
  fourth answer to "does a cell written inside it mean it has gone", in
  the console **and** in the emulator; `tests/holdpix.py` is where both
  are seen.
- **A cleared screen is not a finished picture.** A program drawing its screen
  afresh clears it first, and the emulator took every picture for gone: hold
  deleted them on each display (`d=I`), and Blit ends the input route of a
  deleted image for good, so a game lost its mouse at the first size signal
  (hibr #750). A picture by descriptor is kept without a place
  (`tm_imgunplace`) until its program deletes it. And `console reassert` lets
  go of every picture, so whoever calls it draws every window again, the size
  changed or not (`dt_rescreen`): one whose program paints nothing new stayed
  blank.

---

[← the subjects](README.md) · [← documentation index](../README.md)
