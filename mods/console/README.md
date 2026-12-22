# mods/console

A text display for other things to be built on. The line editor owns one line; this
owns the terminal — an alternate screen, a grid of cells, a redraw that sends
only what changed, and keys decoded once into names.

It exists because four wanted tools need the same piece: a `vi`, a `most`, a
system monitor, and anything else full-screen. Building it once is the point.

| file | role |
|---|---|
| `cn.h` | the cell, the grid, the pane, and every `cn_` entry point |
| `sixel.c` | a picture as the bytes a terminal paints: the fixed 6x6x6 palette (a film: the same palette every frame, so the terminal keeps its registers) or one chosen by median cut (a still picture). A band is collected in one pass over its own pixels rather than one pass per palette colour, which is 2.5 times faster -- 23 ms a frame at 800 by 544, against 0.5 ms for half blocks |
| `kitty.c` | the same picture as the kitty graphics protocol's own escape, which kitty, ghostty, WezTerm and konsole speak and kitty alone accepts (it has never drawn a sixel). A picture is an object with an id rather than paint: cheaper to encode, an order of magnitude more bytes, and every one placed is deleted later. A **still** picture's payload is compressed first (`console imgcomp`, Gitea #129): `o=z`, a zlib stream of the same pixels, by default, or `f=100`, a PNG, which is smaller again and is not the default because a terminal that takes `f=24` and not `f=100` draws nothing and `q=2` means it cannot say so. The owner's own wallpaper at 232x71 is 2.11 MB of base64 raw, 0.65 MB as `o=z` and 0.47 MB as a PNG, which is what a reattach over a link costs. A film's frame is never compressed: a different picture every frame, so the cost would be the encoding rather than the bytes. Ids are this process's own band -- `0x48000000`, 14 bits of the pid, then a count -- and the count goes across an exec in `HIBR_KITTYID` (`pid count`, read only by the same pid): Restart Desktop is an exec, and a count starting again handed the new desktop the ids hold and Blit had just deleted, whose frames Blit refuses, so its pictures never appeared (0.99.400) |
| `../deflate.c`, `../png.c` | the encoder behind that, and the PNG it writes with it -- deflate as RFC 1951 defines it (hash-chain LZ77, dynamic Huffman per block, a stored block when a compressed one would be no smaller) and a PNG of filtered scanlines around it, with nothing linked. `../inftab.c` holds the tables this and `../inflate.c` both read |
| `image.c` | pictures as regions of the grid the console owns -- placed, kept, dropped when their cells are drawn through, and for the kitty protocol deleted from the terminal when they are (ADR 0037) |
| `tint.c` | a faded pane's pictures faded with its cells: one pixel of the fade's colour, as opaque as the fade, stretched over each in the pane's own kitty layer, moved and deleted as its own placement; held back while they play (`CN_FILMN` new frames in `CN_FILMMS`) and put back from inside the wait. An app's frames never pass here, so hold says how many came (`FRAME new ID N`) |
| `../gfxask.c` | asking the terminal which pictures it draws (the kitty query, then primary device attributes) and reading the answers out of the key stream; shared with hold's client (Gitea #258) |
| `stream.c` | a window's picture whose frames another program sends (Gitea #486, the `"dpframes"` interface the frames module uses): the stream's newest frame kept as dup'd descriptors, passed on under the picture's own kitty id on the console's frame socket or hold's dmabuf connection, and Blit's `FRAME release` and `FRAME error` put back in the stream's terms; and the hooks, descriptors the wait services itself without returning to the script |
| `term.c` | taking and giving back the terminal, and the signals that guarantee it |
| `grid.c` | the front and back buffers, placement, and the diffing flush |
| `key.c` | bytes to key names: CSI, SS3, modifiers, mouse, bracketed paste, the kitty keyboard protocol's `CSI u` named as the old form of each key with `super-` in front (Gitea #326); the wait, with the descriptors it watches and the guard that stops waking for a watched pipe nobody reads (Gitea #323) |
| `console.c` | panes, colour parsing, and the `console` builtin |
| `ticks.c` | `console ticks start MS all\|- NAME...` and `next`: the desktop's tickers as an iterator. The script calls each name it is handed; who is running (`DT_WHO`), the stall evidence (`DT_SPENTWHY`) cleared, `slowest` armed, the time taken and whether the function is there are kept here, where they were a dozen script commands a ticker and 14% of a frame (0.99.584). A line with tabs says `own NAME OWNER` (called through the seam), `slow NAME US` (the ticker just run, over a millisecond or with the stats on, given before the next so its evidence is still its own) or `gone NAME` (no function here, for the script to ask about) |
| `shot.c` | `console shot`: the front grid written out as ANSI, HTML or plain text |
| `cells.c` | an app's window drawn from its own process (ADR 0050, "The cell record"): at the app, a console with no terminal whose views are panes of a headless screen and whose flush sends the cells that changed as records; at the desktop, each connection read without waiting into its views' kept grids, and a view drawn into the screen from them |

Every `console` subcommand, with what it takes, is in the command table of
[Full-screen programs](../../docs/display.md); this page is how the module
works underneath.

## The model

Two grids. `cn_put` writes into the **back** buffer, which is just memory;
nothing reaches the terminal until `cn_flush` compares back against **front**
and emits the difference. So a program redraws everything it wants on screen,
every frame, and pays only for what actually moved.

Measured, on an eighty by twenty-four terminal:

| | bytes written |
|---|---|
| the first flush, painting everything | 179 |
| writing four characters | 26 |
| changing one of them | 23 |
| flushing with nothing changed | **0** |

Sixteen bytes of each are synchronized output's pair, below; the diff itself
is 163, 10 and 7. The first flush paints a blank screen as one erase a row
(`CSI K`, then down a row), not a cell at a time, since 0.99.313.

Every frame that sends anything is one synchronized update (mode 2026, Gitea
#338): `CSI ?2026h` before its first byte and `CSI ?2026l` after the cursor,
with the copies, the pictures and the cells all inside. A terminal that knows
the mode presents the frame at once, however the bytes are split on the way,
so a drag cannot be seen half drawn; one that does not ignores the pair. A
flush with nothing to send still sends nothing, the pair included -- and a
visible cursor left where it was is not placed again, which had cost every
empty flush of a window with a cursor seven bytes.

A cell holds a codepoint, a width, a pen, and a pointer that is null until
combining marks arrive — so the common case costs no allocation and `e` plus
U+0301 still shares one cell with its mark. A wide glyph occupies two cells,
the second marked as a continuation, and writing over either half clears both:
half a glyph is never left on screen.

`console outline row col h w colour tl h tr v bl br [title] | off` puts a
rectangle over the screen that is composited at every flush and never
written into the back buffer: the corner glyphs, the edges, and an optional
title along the top edge, in `colour` on the terminal's own background (so
a picture under the text shows through it). Moving it costs only the cells
of its edge that changed: the cells it leaves differ from what the
terminal has and paint themselves back, so nothing erases it and nothing
is redrawn for it. A flush that only moved it has drawn nothing, so it
retires no picture. The desktop drags windows by it (Drag Windows: Outline).
A pen change sends only the colour that changed when the attributes are the
same (`cn_sgrto`), and hold's renderer does too (`hd_sgrto`). Since 0.99.280
a cell over a translucent window or a picture, which differs from the one
before it only in its background, is about half of what it cost.

`console copy [auto|on|off]` decides whether a pane moved whole is sent as a
rectangle copy (DECCRA, Gitea #337): the cells it held are copied on the
terminal and in both buffers, so the frame that draws it at its new place sends
only what the copy did not already put there. The terminal also blanks a wide
glyph cut by the copy's edge, and only those cells are sent again. `auto`,
the default, copies when whatever will apply the copy has said it can:
- one of hibr's emulators, by answering XTVERSION with `hibr-term ... deccra`;
- a hold server, by `HIBR_HOLDCOPY`;
- any other terminal, by feature 28 in its device attributes.

An emulator that names itself without `deccra` is believed over its relayed
28. With no argument, the verb says `on` or `off`. `console copied pane` says
whether that pane's last move was copied, which is how the desktop knows it may
leave the window undrawn.

A terminal window that scrolled is moved the same way (Gitea #353). The
console offers a second, small interface beside `"display"`, named
`"scroll"` (`dps_api` in `mods/display.h`, version 1, so `"display"` keeps
its version for anything outside the tree that asks for it). The term module
calls it before it draws, saying the band at a rectangle has moved up or
down by so many rows since the last draw. Under the same `auto` rule the
console copies the band on the terminal and in the **front** buffer only:
the window is drawn again at once, so its back buffer is written anyway, and
a window over it that is left alone keeps its own cells there. The diff then
sends the rows that are new. A 30x100 window scrolling 400 lines of text went
from 124 kB to 37 kB, with every cell the same.

`console darken row col h w [pct]` scales a rectangle of the **back** buffer's
existing colours toward black by `pct` percent (55 if not given) and sets the
dim attribute, in place — a shadow cast on whatever is already drawn there,
before whatever casts it draws its own opaque content over its own footprint
on top. A palette index is resolved to the terminal's own colour for it
(`cn_rgbof`, from the palette the display asked the terminal for, below,
or the standard one) and scaled as RGB -- left unscaled until 0.99.406, a
palette background showed through a shadow at full strength (Gitea #417).
A cell at the terminal's own default colour is taken to be what `console
darkdefault` names, below; with nothing named it has no colour to scale
and gets the dim attribute alone. It reads back what `cn_put` already wrote, which
`cn_fill` and `cn_put` themselves never do.

`-s` makes it a shadow that can be cast any number of times and still comes
out the same. Darkening multiplies, so a shadow cast on two frames running
would otherwise be twice as dark; `-s` marks each cell it darkens
(`CN_SHADOWED`, a private bit above every `DP_` attribute, never sent to the
terminal) and leaves a marked cell alone. Any ordinary write to the cell
clears the mark, because `cn_put` and `cn_fill` set the pen's own attributes,
so a cell drawn again gets its shadow back on the next cast. The desktop
casts every shadow with it on every frame, rather than working out which
frames may cast one.

`-t` and `-b` darken only the top or the bottom half of each cell, drawn as
an upper or lower half block (Gitea #340): the desktop's Half Block shadow.
The other half shows what the cell showed:
- a plain cell: its background;
- a half block, such as a wallpaper drawn in them: that half's own colour;
- over a picture under the text: the picture, since a default background is
  left default, and the darkened half is the picture's own colour scaled.

`-l` and `-u` darken a thin edge instead, the left eighth of the cell
(U+258F) or its top eighth (U+2594): the Thin shadow, which hugs what casts
it. A half block or a full block is not one of the cells it may replace.

The glyph is replaced, so only a cell with nothing to read takes one: a
blank, a block, or a glyph a `fill` laid down outside every pane, which is a
pattern such as the wallpaper's. A pane's cell, where even a space is part
of what is written, or a cell holding text, is darkened whole instead. A
filled cell carries a private bit, `CN_FILLED`, which is never emitted and
never makes a cell look changed.

A cell left at the terminal's own default colour is the one case where "scale
what is there" has no answer, and it means two different things. `console
darkdefault fg bg` names the colours such a cell should be taken to be -- the
desktop's own plain ink on face -- so a shadow over a terminal's uncoloured
output darkens like everything around it. But over a **picture drawn under
the text** a default cell means the opposite: the wallpaper writes exactly
such cells so the terminal composites the picture through them, and darkening
toward the theme's face painted an opaque near-black band over the photograph
and took the picture with it (Gitea #184). So a cell with no background of its
own that sits over an under-text picture is darkened from **the picture's own
colour there**, which is what a shadow on a photograph looks like; everywhere
else `darkdefault` still decides.

One colour is the display's to change rather than the caller's, and only
over a picture drawn under the text. A terminal compositing such a picture
decides *per cell* whether that cell has a background of its own, and kitty
decides it by comparing the cell's **resolved** value with the window's own
background colour -- `cell_has_default_bg = 1 - step(1, abs(bg_as_uint -
bg_colors0))` in its own shader. So a cell a program painted an explicit
black, on a terminal whose background is black, counts as having no
background and the picture is let through it: every ncurses program in a
terminal window over a picture wallpaper was see-through, while every window
drawn in a theme's own RGB stayed solid (Gitea #215). Nothing the display
computes is wrong there, so the only way to keep such a cell opaque is to
paint it a colour that is not the terminal's own -- one in the last channel,
the same colour to look at and not the one being compared against. That
needs knowing what the terminal's background is, so the display **asks**:
OSC 11 for the background and OSC 4 for each of the sixteen palette entries
an index can name, at open and again whenever a resize says the terminal may
not be the one that was asked. The replies arrive as input and are swallowed
by the key decoder (`cn_osc`), never handed on as keys. `console termbg`
answers what it learned, and whether it was answered or assumed -- black is
the assumption, since every terminal this was reported from has a dark
background and the cost of assuming wrong is a cell a shade off rather than
a cell that disappears. A **translucent** write goes through the same test,
since its colour is the picture's own scaled and can land there by
arithmetic rather than by anybody's choice.

Which of the two protocols is in force is asked of the terminal rather than
read off its name (Gitea #216). A name answers what a *family* usually
does, and inside `hold` it is the **session's own** name, frozen when the
session was started -- so a session begun in kitty went on sending kitty
escapes to whatever terminal it was later attached from, and one begun
anywhere nameless went on drawing half blocks to a terminal that can place
pixels. Both capabilities answer for themselves: the kitty protocol has a
query of its own (one pixel, `a=q`, no `q=` so the reply is not suppressed)
which kitty answers `OK` and a terminal that does not speak it answers not
at all, and sixel is in the primary device attributes reply, whose
parameters carry 4 where it is supported. The queries go out beside the
colour ones, in that order -- kitty's first, since a terminal answers in
the order it was asked, which is what makes *"answered what it is without
answering kitty's query"* a real no rather than a silence. A positive is
kept across a re-ask, so a plain resize never drops to the name list for a
frame; `HIBR_GFX` still wins over everything, being a person's own choice.
A terminal that answers neither query is read by name exactly as before.

**A name is enough to decide how to draw text and not enough to commit a
bitmap** (Gitea #249). Between a display opening and the terminal's reply
arriving, nothing has answered and the name list is all there is -- so a
held session whose frozen name says kitty placed a kitty bitmap on a plain
xterm, once, in that window. The console claims the cells a region covers
and skips them in the diff, the terminal drops the payload, and an
under-text region is kept for as long as its caller places it again, which
a wallpaper does on every frame: a black rectangle nothing repaints, for
the life of the session. `cn_gfxsure` is that distinction -- a protocol
*answered*, or forced with `HIBR_GFX`, as against one read off a name --
and `cn_image` places nothing while it is not sure, so `img draw` falls
through to the cells path every caller of `dp->image` already keeps. A
frame or two of half blocks at startup costs nothing. `console gfx` itself
is unchanged: it is asked what a terminal most likely draws, and a name is
a fair answer to that question.

A pane's own coordinates can start inside it: `console pane origin name row
col` (0.99.317) shifts every write through the pane and every rectangle
`cn_prect` hands another module, while the pane's rectangle -- what owns the
cells, what is hit, what a copy moves -- stays the window's. That is how a
window with no border keeps its content's column 1 and lands it on its edge
without any app changing. A write starting left of column 0 is refused, as it
always was; one that starts inside and runs left of the origin keeps what
falls inside.

`console translucent pct [colour [match]]` is the same substitution for a *write*
rather than a darken: while it is set, a cell written with no background of
its own takes the picture's colour at that cell scaled to `pct`, or `colour`
where no picture is under it. That is how a window the wallpaper shows
through is drawn -- a cell has no alpha, so the colour has to be computed,
and it is a different colour in every cell, which no single background could
say. `off` ends it, and so does the next `console flush`: it lasts for a
drawing, not for ever, so no caller can leak it into whatever is drawn next.
The averaged colour per cell is kept with the picture's own region, worked
out in the pass that already walks those pixels to hash them, and it costs
about 49 kB for a full screen.

Since 0.99.324 a translucent write shows what is *beneath* it, not only the
picture: another window, the bar, a menu's parent. A cell drawn this frame by
an earlier layer gives its own colour, scaled to `pct`. A cell nothing drew
this frame gives the picture's colour as above. A pane's cell left at the
terminal's own default gives `colour`. The wallpaper's own writes, made
while painting behind the panes, are not counted, since it never paints
under a window. `console layer` begins a layer -- the desktop calls it for
each window, the bar and each menu -- and a write never blends with its own
layer's earlier cells, so a window's terminal is translucent over what is
under the window, not over the window's own face. `console layer NAME`
names the layer -- the desktop names each window -- and a cell a named layer
draws again on a later frame, with nothing under it drawn in between, keeps
what was beneath it then: a window under another that its app left alone
for a frame is still what the one over it shows, not the picture (0.99.423;
before, a see-through window blinked between the two on every refresh of
the one under it). `console layer forget` drops all of that -- or a
rectangle's, `forget R C H W`, where a window moved from or to -- for a frame
that draws every window again after they have moved. Each cell remembers
the frame, the layer and its name, and what was beneath, 16 bytes a cell,
kept only from the first translucent write on.

`console consumed` answers how many bytes of input have been turned into keys
since the console was loaded -- what the desktop's idle marker reports, under
`HIBR_TESTIDLE`, so a test harness knows its keys have been read.

`console drawn` answers how many times something has been written at absolute
coordinates rather than through a pane. Its own value means nothing and it is
never reset: what it is for is being compared with itself a moment later. The
console cannot tell a caller that owns its cells from one drawing over the
whole finished screen, so this is how a script learns that *something* did --
the desktop reads it either side of the part of a frame where only notes,
menus, dialogs and a drag's ghost draw, and makes the frame after one of those
a full one, since nothing else would repaint what it covered. Counting it here
is what stops that being a list of overlays somebody has to remember to add to.

`console waiting` succeeds when more input is already there -- read and not
yet handed out, or readable on the terminal right now -- and never waits.
The desktop asks it before drawing a drag or a wheel: while the next report
is already waiting, the frame would only be overwritten, so a burst of a
hundred drag reports draws two frames, not a hundred and two, and the window
never trails behind the mouse.

`console shade colour [pct]` answers the colour `darken` would turn a
`#rrggbb` into, as another `#rrggbb` — through `:=`, or printed. It is how
something drawn inside a pane, where `darken` cannot reach, gets a shadow of
exactly the same depth: the desktop's buttons draw theirs as `▄` and `▀` in
this colour. The formula is `darken`'s own, in one place.

`console pane top name` puts one pane above everything (Gitea #293): its
cells are written only by drawing through it. The check lives in the grid's
writers -- `cn_put`, `cn_fill`, `cn_darken1`, `cn_tint` -- as `cn_gband`,
asked once a row against the rows any top pane spans (`cn_ttop`, `cn_tbot`),
never once a cell, so a row outside that band costs the writers nothing per
cell (asked per cell it measured 2 ns a cell, about 35 us a frame at 232x71);
`cn_pput` and `cn_pfill` name the pane being drawn through in `cn_wpane`,
which is how the pane's own drawing gets past. A bitmap cannot leave a hole,
so `cn_image` places a picture that owns its cells as the parts above and
below the pane, each its own region over its own rows of the bitmap (a row
of RGB at an offset into the buffer, nothing copied); one drawn under the
text is left whole, since the pane's cells are over it already. A picture
that reaches past the pane's columns is still cut by whole rows, so the part
of it level with the bar and beside it goes too, on a display beside the
primary -- one placement is a rectangle, not an L. `console hit` asks the
top panes first. The desktop's menu bar is the one user: a window dragged
across it, its shadow, a menu or a picture goes under the bar.

A picture placed through a pane (`img draw -p`, `dp->image` with a pane)
belongs to that pane's drawing (Gitea #346). On a frame something was
written through the pane, a picture of its that was not placed again has
gone, and is dropped with the delete kitty needs. A pane that has gone takes
its pictures with it, and a pane not drawn keeps its pictures at no cost.
This exists because the cell hash a picture is otherwise kept by cannot tell
"unchanged" from "changed to the same value". When a window moved by less
than its own width, or a reflow put a cover elsewhere, its blank face landed
back where the cover had been, and kitty kept the old cover on screen. So an
app that draws a pane places, every time it draws, every picture it still
shows. Files, the Image Viewer, Mail and both previews all do.

On kitty such a picture goes **below** the cells (Gitea #374, ADR 0037),
with the cells it covers blanked, so a window over part of it hides only
that part: each pane has a band of `CN_ZBAND` layers between the
wallpaper's `CN_ZWALL` and `CN_ZUNDER`, its window's picture in the middle
of the band and a program window's subsurfaces below or above it
(`cn_imgz`). The
rule that a picture placed over another supersedes it (#172) holds between
pictures that own their cells and not between two window pictures (0.99.345):
each of those takes a layer of its own in the windows' stacking order, so
the one in front is drawn over the one behind. Raising a window re-sends
the picture of every window whose place in that order moved. And `console
clear` takes every picture with it, each deleted on the terminal in the
same frame (0.99.346): a picture below the cells would otherwise show
through every cell the clear left at the terminal's own background.

## Faces

A terminal that selects faces (Blit ADR 0243, Gitea #660) says `Fnt` and
lists them as `Fnts` when asked by XTGETTCAP, with the rest of gfxask's
questions; the list is kept in `cn_tc` (`gx_tcap.fnts`, owned by the
console, replaced only by a different one). Each cell keeps the face it was
drawn in, `cn_cell.face`, a number from that list, 0 for the primary; the
pen's is `cn_pface`, which `cn_pen` puts back to 0 as it does the line
colour, and `console face` and the `"dpface"` interface set. The flush
brings the terminal's face to each cell's after its pen (`cn_pento`,
`gx_faceto`): a slot bound with FNT when none holds that face, the least
recently used of the nine when all are taken, then SGR 1x, and SGR 10 for
the primary. The reset form of the pen puts the face back to the primary on
the terminal, so it does in `cn_lface` too. A terminal that did not say
`Fnt` is sent no face at all, and a face it did not list goes as the
primary. The bindings are forgotten whenever the terminal's state is
(`cn_inval`). Through the cells channel a run's face rides in its attribute
field's top byte (`CN_CWFACE`). `tests/console.py` checks both kinds of
terminal.

## Pictures over the cells

The `"dpover"` interface (`DPO_API_VER` 2, `mods/display.h`) places an RGBA
picture **above** a pane's cells: `over(s, pane, row, col, h, w, rgba, iw,
ih)`, and says first what a cell measures for one (`cellpx`, 0 by 0 where
none can be blended). Every other picture here is under the text or owns its cells, and
both of those blank the cells or ask the caller to leave them without a
colour; this one leaves them exactly as drawn, and the terminal blends the
picture over them with its own alpha. That is what a tray icon on a
see-through menu bar needs, since the cells behind it are the wallpaper
darkened, a different colour in every one. On kitty it goes as `f=32` at
`CN_ZOVER` (`z=1`), uncompressed; it follows the pane rule a window's
picture follows -- kept while the pane places it again, taken away the
first frame it does not and with the pane -- and cells drawn under it do
not drop it. Scaling weights each colour by its alpha (`cn_imgscalea`),
or a clear pixel's colour would bleed into the edge of the shape. A sixel
is paint with no alpha, so on a sixel terminal, or outside a pane, `over`
returns 0 and places nothing, which is the caller's sign to lay the
picture over a colour of its own instead (`img flatten`). Hold's emulator
keeps such a picture until it is deleted, as it keeps one under the text.
In an app's own process (ADR 0050) the bytes go to the desktop on the cells
channel (`a`, protocol 9) and the desktop's console places them as its own,
and `cellpx` there is the desktop's display as it shares it (`DT_GFX`): an
icon's few cells only, 65,536 bytes (`CN_CWALPHA`) and 32 a view
(`CN_CWAPICS`).

## Pictures another program sends

The `"dpframes"` interface (`DPF_API_VER`, `mods/display.h`), offered beside
`"display"` and `"scroll"`, is a window's picture whose frames arrive by
descriptor from another program: a window of Blit's compositor, through
the frames module's socket (Gitea #486, Blit ADR 0223). A stream's picture
keeps **one kitty id and one placement (`p=1`) for its whole life**. A move,
a resize or a raise sends that same placement again where it now is, and Blit
moves it in place, because Blit keys a game's input route by the image: a new
id would end the route and let go of every held key. An RGB window picture
keeps its id too when its pane **moves** with its size kept (Gitea #559):
every transmission carries placement 1, and a moved pane's pictures move
with it and go out as that placement alone at the new cell, nothing
deleted and nothing sent again -- re-sent, a window's picture was a new
image of up to a megabyte on every step of a drag, to every display, and a
terminal that dropped the old one before the new one had arrived showed
the desktop through the window. A picture cut to the screen or around the
bar is not moved that way; one whose rectangle changes size is replaced by
a new id, since its pixels are cut to the rectangle. Hold's emulator moves
its kept copy on that placement, and hold sends each display the move. The
picture follows the pane rule like any window's picture: the pane drawing without
placing it takes it away, and so does `drop`.

Frames go under the picture's id with the producer's own sequence: on the
console's frame socket where nothing is between, or on a connection of their
own to hold's server (`hf_api`'s `open3`) when held. The newest frame's
descriptors are kept, so a picture that has to be placed again (its pane
came back) is sent it at once. What comes back is put back in the stream's
number, one `FRAME release` a frame. Every such line is frame channel
version 5's (Blit 0.3.74): the id is its third word, whatever its kind.

The wait services **hooks**: descriptors whose function it calls when they
are readable, carrying on with the time left unless the function asks for the
script to wake. That is what lets sixty frames a second and their releases
pass without the desktop drawing a frame for each. `tests/frames.py` checks
the program's loop does not turn over while frames flow.

A frame kept as a stream's newest and replaced, or dropped, before it ever
went to a display -- the window not placed yet, or not shown -- is released
to its producer at once (`cn_dunsent`), as if a display had let it go: a
producer has only a few buffers, and one waiting on frames nobody will ever
hold stops sending. Version 2 of `"dpframes"` (Blit 0.3.64) adds `input`: a
stream's input route, the EIS socket its producer offered and whether it is
on, told to every display's Blit once a frame has gone under the picture's
id, and told again when the picture comes back under a new one. A picture's
**view** (Blit #159, a program cropping or scaling with wp_viewporter) is
given as `input`'s `view` verb, `SX SY SW SH DW DH` or `-`, and said to Blit
as `INPUT view <id> ...` once the picture is in a route under its id --
its own, after `INPUT sock`, or its window's, after `INPUT member` -- since
Blit maps the pointer through it and refuses one for a picture in no route.
It is said again whenever a route is (a new id, or a new connection after
`hold upgrade`), and only to a Blit of 0.3.125 or newer (`bf_say`).
Version 3 (Gitea #496, Blit 0.3.74) adds `sub`, a program window's
subsurface -- a picture of its own under or over its window's, placed from
the window's drawing at its own pixels, never scaled, in a layer of the
pane's band -- and `crop`, a placement showing only part of the stream's
picture, so a window whose buffer holds a shadow round it is shown as its
window alone. A
subsurface is drawn through its view only by a Blit that takes a
placement's size in pixels (`BF_SUBVIEW`, 0.3.127, `W=`/`T=`): the shown
rectangle `cn_imgsubbox` cut to the body becomes the part of the buffer
behind it (`bf_viewrect`), drawn at the shown size; to an older Blit it is
drawn at its buffer's pixels as before and its view is not said, or Blit
would map every click on it through a view it is not drawn through
(`cn_dsubv`, one rule for both). Held, the console places it the old way
and says its view to hold, which draws it and says it per display, by each
display's own Blit.

The same channel carries things that concern no picture.
- **`console keep CHORD...`** tells Blit the chords the desktop keeps from
  programs' windows (`INPUT keep`, Gitea #530). The set is said again on a
  new connection after `hold upgrade`.
- **`console imekeys ACTION=CHORD...`** tells Blit which chords are an input
  method's actions in programs' windows (`INPUT imekeys`, hibr-ime #1):
  `cycle`, `back` and `teach`, the whole set each time, any absent and none
  clearing it. Blit hands such a key to the compositor in order with the
  letters typed, so a word is never cycled out of turn. Kept, said again on
  a new connection, and by hold to every display and to one that joins.
- **`console keyboard`** reads Blit's keyboards (Gitea #529, Blit ADR 0231).
  `list` asks for them once a connection. Blit answers with the list,
  `KEYBOARD item`s, `KEYBOARD reserved` and `KEYBOARD current` last, and
  sends it again after every change, whoever made it. `current N` switches.
  `gen` is a count that moves with each list finished. With no word, it
  answers the list as last received: `gen`, `current`, a line a keyboard
  (`n layout variant name`) and `reserved`. A finished list wakes the wait,
  so the desktop's bar follows a switch made in Blit at once. Held, hold
  passes `list` to every display, takes answers from the primary only, and
  asks a display that joins.
- **`console rate`** is each display's refresh rate (Gitea #534, Blit
  0.3.98). `ask` asks once a connection, and Blit says it again at every
  mode set; `gen` moves with every answer. With no word it answers a line a
  display, `row col mhz`: held, hold asks every display and tags each
  answer with where that display sits in the session, and alone the one
  display is `* * mhz`. An answer wakes the wait.

Blit reads a line it does not know as a malformed frame and counts it
refused, so `bf_say` sends `KEYBOARD` only to a Blit of 0.3.94 or newer and
`DISPLAY` only to 0.3.98 or newer. It goes by `BLIT_VERSION`, which Blit
sets in every session it starts, read in the process that talks to Blit,
which under hold is each display's own client.

## Cells from another process

An app in a process of its own draws its window as it always has --
`console pen`, `put -p`, `fill -p` and every widget built on them -- into
a console that has no terminal: `console cells open FD` makes it one, and
each window it draws is a view (`console cells view NAME GEN H W`), a pane
of a headless screen laid one view under the next, so a module drawing at
screen coordinates through `dp->put` and `prect` (`term draw`, `img draw`'s
cells) lands in it too. A view may be drawn through a pane of another name
(`view NAME GEN H W PANE`): a Control Panel pane's code writes into the
panel's window, `w$ID`, where its view is `p$ID`. A Control Strip module
and a saver write at screen coordinates, so `console cells at NAME` says
which row of the headless screen a view starts at, and `console cells touch
NAME` has the next flush diff a view drawn that way, which a saver's frame
never clears first. The app's runtime clears a view to *none* before
each `_draw` (`console cells clear NAME`), and `console flush` diffs each
view drawn since the last against the front grid -- which here is what the
desktop was last sent -- and writes the records ADR 0050 describes: runs of
one pen along a row, nones, and the links and translucencies they name.
Nothing is resolved at the app: what is beneath a cell is the desktop's to
know, so an `under` pen over none is sent as the record's kept bit, and a
cell written under the app's own `console translucent` carries that
translucency's ID. `console cells again NAME` has the next flush send a
view whole, and `console cells forget NAME` lets one go. A view the desktop
binds again (`view` once more, at any size or number) is sent whole too: the
binding may hold nothing this process sent -- a restarted desktop binds a
kept process's views afresh, after the whole frame the process sent as it
joined, which it skipped -- and a window whose app calls itself clean draws
the same cells again, which differ from nothing already sent (0.99.560).

The app's runtime keeps each view's binding and frame state here, the one
owner of both: `console cells bind NAME KIND WORDS...` says what a view is
(`win ID DH DW OR OC`, `pane ...`, `strip ...`, `saver ...`, `pop ...`,
`bar ...`), `fns NAME D|d|i|a...` which of a window's callbacks its app has
(said once: a script's functions do not change between passes), `mark
NAME|-a|-w new|old|wait|open|shut|input...` what happened to it, and `is
NAME bound|new|wait|shut`, `names [-w]` and `any` answer. A pass is `cells
pass TERMMS ANSWERMS INK FACE`, then `next` for each view in turn -- an
array of its name, height, width, callbacks (`?` until said), whether new,
kind and words; a window waiting for its `_open` or shut after its `_close`
passed over, one with no `_draw` cleared once as its blank face -- and for
a window the script's own `_dirty`, then `draw NAME [LIVEMS]`, which holds
one dirty only by what it watches and drawn less than TERMMS ago (status 1;
never one given input within ANSWERMS) or clears it and sets the pen and
origin its `_draw` begins with, then `drawn NAME`, its time in
microseconds. `done [DREW]` sends what was drawn and answers how the wait
after begins: `quiet MS`, the rest of a held frame, or `hold MS`, a frame
drawn for output alone, slept through before the wait listens. `pass -i`
walks the windows with an `_idle` the same way.

At the desktop, `console cells own FD VIEW GEN PANE|- ROW COL H W` binds a
view to a connection and a place, and refuses one over cells another
connection's view holds. `console cells take FD` reads at most `CN_CWPASS`
without waiting, applies each whole frame to its view's kept grid -- one
`cn_cell` a cell -- and answers frames, cells and bytes, then the views
changed, uncovered and wanted again; a frame for a view or a generation the
connection no longer has is skipped as it comes, and only what no race can
make (a line it cannot read, an ID it never named) breaks the connection.
`console cells show VIEW [-a]` writes the changed kept cells, or all of
them, into the back grid through `cn_putg`, the very write `cn_put` and
`cn_fill` lay every cell with (the `CN_PUTG` macro: as a function call it
cost an 80x24 frame 575,000 instructions more, as a macro 130,000 fewer than
before), so what is beneath, the translucency in force and the panes above
decide each cell's background as they did in-process. `console cells drop
FD [VIEW]` lets one view go, or every view of the connection and the
connection with them.

**Pictures** an app draws into a view (`img draw -m pixels`, a film's
frames through `dp->image`) never cross the cells channel as pixels. In a
held session the app's console sends each frame to hold's server itself, as
a sealed memfd on a connection of its own (`hf_api` version 5's `appopen`
and `appframe`), under a slot number of the app's own; it asks the same
connection whether pictures may go and what a cell measures (`PIC CW CH`),
which is what `dp->cellpx` answers there, so a module draws cells while
they may not. The view's frame carries only where each picture is, `p SLOT
ROW COL H W`, and `x SLOT` when the app stops drawing it. The desktop's
console places each as a stream of its own (`cn_imgdmas`: one kitty id
taken fresh for its life, moved in place, its placements deleted while its
window is not shown, the image deleted only on `x`, the view's end or the
connection's), and tells hold which id each slot is written as (`grant PID
SLOT ID` on its own frames connection, the pid read off the cells channel
with `SO_PEERCRED`); `revoke PID` when the channel ends. The same picture
in the same place sends nothing; another of the same size there is the
slot's next frame, so a film is one id. Outside hold the app's pictures
are drawn as cells, said once in its log.

A watched descriptor is output or input. A quiet wait (`console key -q`,
the one `dt_run` sits out a held frame with) ignores output -- a pty, a
cells channel -- and ends on input as it ends on a key: `console watch -i
FD` for good, an app's request socket, or `console cells input VIEW` until
the next frame end that app's cells channel brings, so the echo of a key
told to an app is drawn when it arrives. The wait asks a count of input
descriptors before it looks at the list, so with none it costs what it did.

## Naming

Everything is `cn_`, not `sc_`. `src/net.c` already uses `sc_` for schemes and
exports `sc_fini(sh *)` — which is exactly the signature a module finaliser
has. A module named `sc_fini` is silently preempted by the shell's under
`-rdynamic`, so the terminal would never have been put back and nothing would
have crashed to say so. See the trap in `CLAUDE.md`.

## Right-to-left text

Text a script puts with `console put` that holds Hebrew, Arabic or another
right-to-left script is drawn in display order: the `uni` module's
bidirectional algorithm, Arabic in its joined presentation forms, marks after
their base, brackets mirrored (ADR 0031). A pane's text is clipped first and
ordered after, so a right-to-left line keeps its start. Plain text never
reaches `uni` -- a byte scan decides, and box drawing is never mistaken for
it -- and a program's own cells (a terminal window, `most`, `hvi`) go through
the display interface untouched, since the program decides their order.

    console bidi off    # for a terminal that reorders right-to-left itself
    console bidi on
    console bidi        # status 0 when on
    console bidi ltr    # every line laid out left to right
    console bidi rtl    # every line right to left
    console bidi auto   # each line from its first strong letter (the default)

Until a script says, it follows `HIBR_BIDI`: on unless that is `off`, the
same setting the line editor reads. The direction a line is laid out in is
its first strong letter's until a script names one, which suits a script of
its own; a desktop names its own (Gitea #548), since a list row's direction
is the desktop's -- a file named in Arabic otherwise went to the right
edge, padding first, with its extension in front.

## The mouse

Off until something asks for it:

    console mouse click     # presses and releases
    console mouse drag      # and dragging
    console mouse motion    # and every movement, which is a lot
    console mouse off
    console mouse           # which of those is in force now

With no mode it answers rather than sets: `off`, `click`, `drag` or
`motion`. That is the mode the console was *asked* for, which is all
anything can know -- a terminal never says whether it obeyed.

**Off is the default on purpose.** Turning reporting on takes click-and-drag
text selection away from whoever is watching, and that is too rude to do to
every full-screen program.

A report comes back through the same `key` call as everything else, named the
same way:

    mouse press left 3 12
    mouse release left 3 12
    mouse drag left 9 40
    mouse wheelup 4 4
    mouse ctrl-press left 6 6
    mouse shift-press left 8 8

Row then column, counted from zero, matching `put` — so a press can be used as
a position without arithmetic. Modifiers prefix the action in the same order
keys use. The SGR form (`1006`) is always requested alongside, because the
older encoding cannot report a column past 223.

A report has bits for shift, alt and ctrl and none for Super, so `super-` is
the console's own: a terminal speaking the kitty keyboard protocol reports
Super's press and release as keys, and every key event carries the modifiers
held, so a report made while the last one said Super was down reads
`mouse super-press left 3 12` (Gitea #415). A release lost elsewhere is
healed by the next key, or by the terminal saying it lost the keyboard where
it was asked to (`console keyphases on`).

The same events say which modifiers are down now, and `console modwatch
MASK` watches some of them -- kitty's bits, alt 2, ctrl 4, super 8 -- for
going up: the next time the last of them is let go, `console key` reads
`modup`, once. It answers `held`, `up` when the release was read before the
watch began, or `none` before this terminal has sent a modifier key's own
event, since only then is a release known to come. The desktop's window
switcher chooses on it, and keeps its pause where the answer is `none`
(Gitea #391).

    console pixels on       # and where the pointer is in pixels

SGR-Pixels (`1016`, Gitea #370) is asked for only by a program that says so,
since it adds a field: `mouse press left 3 12 101,53`, or `... -` where the
terminal cannot report pixels. Whether it can is asked, never guessed from
`$TERM`: the mode request goes out with the picture questions and before the
device attributes, so an answer to those with none before it is a no. A
re-ask -- every resize, since that is how a reattach from another terminal
arrives -- turns 1016 off until the answer comes, so a terminal that cannot
is never read as if it could. 1016 is set after 1006, since a terminal that
keeps one encoding takes the last one set, and turned off with 1006 set again.

## Giving the terminal back

The one thing a full-screen program must never do is leave a terminal in raw
mode. `SIGINT`, `SIGTERM` and `SIGHUP` restore the terminal and then re-raise
the signal, so the shell still dies of what killed it, and so do the crashes:
`SIGSEGV`, `SIGBUS`, `SIGABRT`, `SIGFPE` and `SIGILL`. The module's finaliser
does the same on `mod drop` and at exit. `SIGWINCH` only sets a flag — the
grids are rebuilt in the next flush, never in the handler.

`console signals off` hands ctrl-c, ctrl-\\ and ctrl-z to the program as the
keys `ctrl-c`, `ctrl-\` and `ctrl-z` instead of raising signals; `on` puts
them back, and `console close` restores whatever the terminal had anyway. A
program that is left only through its own Quit wants this -- the desktop does.

`console clip text` puts text on the clipboard of the terminal the screen is
on, with OSC 52. The terminal decides whether to honour it; nothing depends
on its answer. `console bell` rings its bell, and `console notify text`
asks it for a notification (OSC 9), which a terminal that does not know the
sequence simply ignores.

`console link url` makes what is written after it a link, the way `console
pen` colours it, until `console link -`; a cell keeps its link like its
colours, the diff sends a link only where it changed, and each flush closes
an open one before it ends, so nothing written outside the console's frame
is ever caught in a link. On a terminal that knows OSC 8 the text is
clickable; elsewhere it is plain text. The display interface carries it as
`link` (version 4), which is how the `term` module keeps a link a program
printed in a terminal window a link on the real terminal.

**A resize asserts the terminal's modes again and repaints everything.** The
terminal on the other end may not be the one the screen was opened on: a
session reattached with `hold` arrives as a `SIGWINCH` on a terminal that has
never seen the alternate screen, the hidden cursor or the mouse mode. So
`console resized` sends them again and invalidates the front grid, and the
next flush draws the whole frame. It costs one full frame on an event that is
rare anyway.

**`console resizing` and `console reassert` split that in two**, for a caller
that wants to debounce a burst of them into one redraw at the settled size
rather than repainting once per pixel a drag moves through. `resizing` peeks
at the same flag `resized` consumes, with none of the side effects -- cheap
enough to poll every tick -- and `reassert` does the mode-reassertion and
invalidation unconditionally, once the caller has decided the resize is
over. The desktop uses exactly this: freeze on the first `resizing`, keep
polling without redrawing while it keeps reporting one, and only call
`reassert` and redraw once it has gone quiet for a while.

**A resize that lands before the wait begins still ends the wait.** A
`SIGWINCH` interrupts a `select` that is already blocking, but one that
arrives a moment earlier — while the caller is still handling the key
before — does not, and the wait then runs its full timeout with the resize
unseen. That was invisible while the desktop redrew on a fixed tick, and
became a 60-second stall once it stopped: choosing a new primary display
makes `hold` send the signal while the click that chose it is still being
handled. The handler counts resizes, `cn_wait` blocks `SIGWINCH` while it
compares the count with the last one it reported, and waits in `pselect`,
which unblocks it atomically. Each resize ends exactly one wait early; a
program that never asks `resized` does not spin on a flag it never clears.

## Testing

`tests/console.py` drives all of it through a pseudo terminal, because none of
it happens without one; `tests/640-console.t` covers what `run.sh` can reach,
which is the no-terminal behaviour and the argument checking.
`tests/cellwire.py` draws an app in-process and from its own process side
by side and compares them cell for cell, and drives every guard of the
record with a stream written by hand.

    python3 tests/console.py
    python3 tests/cellwire.py
