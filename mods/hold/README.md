# `hold` — sessions that outlive their terminal

Start a program on a terminal the shell keeps for it, walk away, and come
back to it later from another terminal, another login or another machine
over ssh, with everything as it was. It is what `dtach` does, and the part of
`tmux` and `screen` that matters for a desktop: the program never stops, so
nothing has to be saved and restored.

    hold new desk hibr programs/desktop/session.hibr   # start it, attached
    ...ctrl-\ ...                                       # detach
    hold attach desk                                    # later, from anywhere

| | |
|---|---|
| `hold new [-d] name cmd args...` | start `cmd` in a session called `name`, and attach unless `-d` |
| `hold attach [-m] [-C] [-n display] name [row col]` | put this terminal on it; `-m` joins alongside whoever is already there instead of taking over, at the given offset (0,0 if not given); `-n` names this client for the control panel -- `client-<fd>` if left unnamed; `-C` says the caller will renew this client when `hold upgrade` asks it to (see below); returns 0 after a detach, the program's status when it ends. `HOLD_WHY` says why it came back |
| `hold attach -R` | take over a client that came back with `HOLD_WHY=renew`, on the connection it carried (`HOLD_CARRY`), after the script has loaded the modules `HOLD_RENEW` names again |
| `hold detach [name]` | detach whoever is attached; with no name, the session this shell is running in |
| `hold list` | each session, attached or detached, the program's pid, and the union's own size (rows x cols) |
| `hold clients [name]` | one line per attached client of a session (with no name, the one this shell runs in): `name row col rows cols primary` -- what a control panel draws its rectangles from |
| `hold colours [name] auto\|24\|256\|16\|8` | send every display of the session this many colours whatever its terminal said, or `auto` for what each said (Control Panel > Pictures > Colours). Each display otherwise gets what its own terminal answered at attach, where its own `HIBR_COLOURS`, `COLORTERM` and `TERM` are |
| `hold stats [name]` | one line per attached client: `name`, the bytes hold has sent it since it attached, and in how many frames (Gitea #353). Fails, quietly, against a server older than 0.99.313 |
| `hold stats -c [name]` | `copied N`: the picture bytes the server has copied out of its emulator since it started. A picture is worked out once per change to its bytes (the emulator's serial), so dragging a window adds nothing; a picture cut across two displays' edge, or viewed, is copied for each display that needs it (Gitea #690). A server older than 0.99.581 answers the plain form instead |
| `hold pointers [name]` | one line per attached client: `name` and `yes` or `no`, whether its own terminal can hide its pointer, as it answered OSC 22's `?none` when it attached. A program's pointer shape (OSC 22) reaches every client whose terminal knows shapes, and `none` only one that said yes. Fails, quietly, against a server older than 0.99.311 |
| `hold locks [name]` | one line per attached client: `name` and `yes` or `no`, whether its own terminal can hold the pointer (Blit's `?7701`, Gitea #379), as it answered when it attached. A program's lock goes only to a display that can and shows the cell the program asked from -- the desktop puts the cursor on the window that wants the pointer (`"terminal"` version 15's `plockat`) -- the one that sent input last where two do, where none does, or where nothing says where -- and that display's reports reach the program as the movement they are, its offset not added. Fails, quietly, against a server older than 0.99.365 |
| `hold pixels [name]` | one line per attached client: `name` and `yes` or `no`, whether its own terminal reports the mouse in pixels (1016), as it said when it attached. Fails, quietly, against a server older than 0.99.304 |
| *(Blit's performance panel)* | a client whose Blit says `HUD1 on` on its frame socket (Blit ADR 0203, wire version 2) tells the server, which answers a held program's `console hud` with whether any display's Blit asks, and passes that program's `console status` lines to each such client, which sends them on as `STA1`. Requests a server older than 0.99.407 does not know it closes, which reads as off |
| `hold glyphs [sync] [name]` | the glyph sets each display's Blit holds (Blit ADR 0245, [ADR 0064](../../docs/adr/0064-glyph-sets-reach-each-displays-blit.md)): the display's name and then `id version scope via state release` a line, as its client last read them, and a set that could not be brought there as `id - user frame failed reason:status`. With `sync`, every display whose client has its Blit's frame socket brings that Blit up to date with the person's own sets in `$XDG_DATA_HOME/hibr/glyphs` -- a rescan of the system sources first -- which each client also does at every attach, a renew included; the desktop says it on every rescan. A client that is told Blit changed (`GLYPHS changed`) reads the view again. Fails, quietly, against a server older than 0.99.563 |
| `hold descriptors [name]` | one line per attached client: `name` and `yes` or `no`, whether its client has its own Blit session's frame socket open (Blit ADR 0202) -- dialled with the client's own `BLIT_FRAME_SOCKET` and `BLIT_FRAME_TOKEN` when it attached, since the held program's environment is frozen and may name another session or none. The desktop sends window pictures by descriptor (`console imgfd hold`) only when every line says yes: the program hands the server each frame as a sealed memfd, the server keeps the newest per picture and passes it to each such client, which hands it to Blit; the placement stays in the program's own output. Fails, quietly, against a server older than 0.99.397 |
| `hold apps [name]` | one line per app in a process of its own that has opened a pictures connection (ADR 0050, "Pictures, by hold"): its `pid`, the pictures it keeps (`slots`), the frames taken, the frames `refused` past its caps, the bytes taken, and the dmabuf frames given straight back because their slot had no id yet. An app hands the server its frames itself under slot numbers of its own; the desktop places each picture under an id it took fresh and grants that id to the slot on its own frames connection (`grant PID SLOT ID`, `ungrant PID SLOT`, `revoke PID`); the server writes the id into the slot's frames, the slot back into what each display's Blit says of them, and refuses any other sender on that id. Each app is held to `HD_APPFPS` frames a second, `HD_APPBYTES` a frame, `HD_APPSLOTS` pictures and `HD_APPBUFS` dmabufs not yet given back; past them a frame is refused, counted here and logged at most every five seconds, a dmabuf one given straight back -- the app is never paused. The desktop is told how many frames a picture has had (`FRAME new ID N`), at most every `HD_APPTELL` milliseconds, which is how its console knows a film from a still picture. A placement whose image has no frame yet waits for one, since Blit counts it against the eight a session may have waiting. Fails, quietly, against a server older than 0.99.558 |
| `hold frames [name]` | `yes` from a server that keeps an edit of a whole picture in place of the edits before it, so what it keeps of a film is the picture and its latest frame. The desktop sets `console imgedit whole` only when this says yes and every display can edit. Fails, quietly, against a server older than 0.99.396, which keeps every edit |
| `hold edits [name]` | one line per attached client: `name` and `yes` or `no`, whether its own terminal edits a kitty picture in place (`a=f,r=1`, which Blit takes from 0.3.1, Gitea #404), as it answered when it attached. The desktop turns `console imgedit` on only when every line says yes, since hold keeps an edited picture as the whole one and its edits after it and sends a display that cannot apply them the whole picture instead. A display carried across `hold upgrade` keeps its answer since 0.99.397; one carried from an older server reads `no` until it attaches again, which only costs it whole pictures. Fails, quietly, against a server older than 0.99.376 |
| `hold gfx [name]` | one line per attached client: `name` and what its own terminal draws -- `kitty`, `sixel`, `none`, `unknown` for one whose terminal answered nothing, or `unasked` for a client that never said -- one older than the asking, or carried across `hold upgrade` from a server that did not keep the answer (the table of all five is in `mods/gfxask.h`). Fails, quietly, against a server older than 0.99.235, which the desktop reads as every display unasked (Gitea #274) |
| `hold keys [name]` | one line per attached client: `name` and `yes` or `no`, whether its terminal speaks the kitty keyboard protocol and so can send the Super key |
| `hold blit [name]` | one line per attached client: `name` and `yes`, `no` or `unknown`, what XTVERSION said of its terminal |
| `hold subst TABLE [name]` | what a display that is not Blit gets for Blit's glyphs: `CODEPOINT REPLACEMENT` a line, in hex, in order of code point |
| `hold shift [name]` | how far the session's origin has been normalised since the server started, as `row col` -- what a program drawing on the union translates its own content by |
| `hold move name display row col` | reposition a named client, `row` and `col` counted from where the primary display is (the union's own 0,0 when there is none); they may be negative, and the whole arrangement is then shifted so its top-left corner is the union's own 0,0. Counted from the primary since 0.99.256, so the same move names the same place after any shift, and sent again changes nothing (Gitea #297) |
| `hold slot name display` | where a display of that name was when it last went -- hung up, detached, or dropped -- as `row col rows cols primary` in the union's frame now; nothing and status 1 when none is remembered, when one by that name is attached, or when another display has taken the place since. `desktop --join` and `--standby` ask it, so a display that went without being detached comes back where it was, with its windows; a returning primary takes the role back unless another was chosen meanwhile -- and only the real primary does: a display that held the role only because the primary had gone is not remembered as primary when it leaves itself (0.99.320) |
| `hold drop name display` | detach a named client, server-side -- "switch off" a display from the panel |
| `hold primary name display` | make a named client the session's primary; every other client stops being it |
| `hold kill [name]` | end the program and the session; with no name, the session this shell is running in |
| `hold upgrade name` | re-exec the server on the hibr that is on disk now and take the session back: the program, every attached display and what is on screen all survive; every display whose client was attached with `-C` and whose shell takes the new modules is then renewed onto them too (Gitea #491) |

`hold attach` sets `HOLD_WHY` as it returns: `ended` when the session ended, `lost the session`, or why it was let go, such as `switched off` or `detached`.

While attached, **ctrl-\\** detaches. Everything else, ctrl-c included, goes
to the program. A second plain `hold attach` takes the session over and
detaches the first, with a message saying so; `hold attach -m` joins
alongside it instead -- both terminals see the same bytes and either can
type, and each detaches on its own without disturbing the other. This is the
foundation a multi-monitor arrangement attaches through, one terminal per
monitor, all onto the same session.

Each attached client also has a name -- given at attach with `-n`, or
`client-<fd>` if not -- and, exactly one of them, is the session's primary,
the first to attach until something else picks another with `hold primary`.
Neither is required for anything above to work; both exist for a control
panel to draw a picture of the arrangement and let it be rearranged: `hold
clients` to list it, `hold move` to reposition one of them, `hold drop` to
switch one off (a server-side detach, indistinguishable to the program from
that client's own `ctrl-\\`), `hold primary` to change which anchors a
desktop's own bar and menu. The primary is a **rectangle**, not a column:
its `row` and `rows` are as real as its `col` and `cols`, so a client
attached at `hold attach name 10 0` is a lower pane in a stacked
arrangement and a desktop anchors its bar to row 10. The desktop read the
column and dropped the row until hibr 0.99.205, which is what made a union
horizontal-only in practice however this described it (Gitea #240). All
three also send the program's foreground
`SIGWINCH`, the same nudge a fresh attach already gets, so a program that
reads `hold clients` on a resize -- the desktop's own bar and icon grid do
-- notices the change live rather than on its own next unrelated redraw.

Each attached client has a place in the session's own virtual space: its own
row,col offset (0,0 by default) and its own rows,cols size. The program on
the pty is always sized to the union of every attached client's own
rectangle, so it sees one screen big enough for everyone at their own place
-- three clients placed side by side, each 40 columns wide, give the program
120 columns to draw on, not 40. Every client is sent only its own rectangle
of that union, translated into its own coordinates -- a client at column 80
whose neighbour's line runs into that column sees it starting at its own
column 0, not 80. The same translation runs the other way: a client's own
mouse report, in SGR form, is rewritten by its own offset before it reaches
the pty, so a click at that client's own local column 5 lands on the
program's own column 85, not 5.

`hold` keeps a terminal emulator of its own (the `term` module's
`"terminal"` interface, fed every byte the pty writes) and, once nothing
more is waiting from it right now, sends each client a diff against what
that client was last sent -- only the cells that actually changed, a
cursor move only when the next one is not already where the last glyph
left it, and the pen only when it differs from the last one actually
emitted. A client's very first frame, and the one right after a resize
(the previous frame no longer means anything at the new size), are still a
full repaint, deliberately: there is nothing sent yet to diff against.
Measured through the real desktop, not guessed: a 15-step window drag
that cost 107KB before this (a full ~6.3KB repaint resent on every
settled move) costs under 1KB after it, matching what the console module
itself would send a directly attached terminal for the same drag -- hold
is no longer paying to re-derive what console had already worked out.

Drawing from an emulator loses anything that is not drawn, and a program
sends several such things on purpose: the clipboard (OSC 52), the bell,
notifications (OSC 9 and 777), the window title (OSC 0 and 2), and links
(OSC 8). The emulator keeps each (`"terminal"` version 2 for the clipboard,
3 for the rest), and hold sends
them on: the clipboard, bells and notifications exactly as the program
wrote them, to every attached client the moment they arrive; the title as
part of each client's mode state, sent when it changes and to a client as
it attaches; and links per cell, drawn the way colours are and closed at
the end of every frame. Before 0.75 all of them were dropped, and before
0.78 all but the clipboard -- a held program could not ring, notify, set a
tab's title or print a clickable link. A request to read the clipboard is
not passed on.

A **picture** is the same lesson with a size: a sixel or a kitty
transmission is a bitmap over a rectangle of cells, and an emulator that
draws cells drops it. Since 0.99.77 the emulator keeps each one as a region
(`"terminal"` version 4) and hold re-emits them, each at its own corner,
after the cells of every frame -- only when the set has changed or a client
is being painted from scratch, so a still picture costs a settled frame
nothing. A kitty picture that crosses the edge of a client's rectangle --
a window over the seam between two displays, as one tall screen split into
two Blit sessions is -- is sent to each client as the part of itself on
that client, a source rectangle in its own pixels (`x=,y=,w=,h=`) and the
cells it fills (`c=,r=`), which Blit (ADR 0060) and kitty both honour
(Gitea #492). Its size comes from its transmission (`s=,v=`) or, for one
placed by descriptor, from its newest frame; a sixel is paint and cannot be
cut, and a picture whose size is not said cannot either, so those are still
sent only to a client that holds them whole. Frames by descriptor go to
every client a picture overlaps. A region that owns its cells goes when
something writes a cell inside it, which is how a window that closed or
moved takes its picture with it; one placed on a layer of its own -- a
wallpaper or a window's picture below the text, a tray icon above it -- is
kept until the program deletes it, as the console keeps it
([the term module's README](../term/README.md)).

**A picture that leaves a client keeps its image there.** It is sent
`a=d,d=i` -- its placements go, its image stays -- and is kept on that
client's list unplaced, so coming back is one placement and the session
deleting it later still deletes it there with `d=I`. The uppercase delete is
only for that: Blit remembers an image deleted outright and refuses its
frames for good, which is how a game window moved off a display and back
stayed black on it (2,955 refused frames on the owner's machine, Gitea
#492). `tests/holdseam.py` is both, with two stacked displays. The wipe a
client is sent before its first pictures follows the same rule: only its
first ever is `d=A`, and a client resumed across `hold upgrade` -- or asked
again what it draws -- gets `d=a`, so a game on it keeps its image and its
input route (`tests/holdrenew.py`).

## Where the origin is

A client's `row` and `col` place it in the session's own space, and a
display above or to the left of whoever is at the origin can only say so
with a **negative** one. The union used to be measured from 0,0 to the
furthest edge any client reached, so such a client contributed nothing to
it at all: the pty and the emulator were sized without it, and its whole
viewport then read rows `tm_at` answers null for. Nothing crashed and
nothing was logged -- the display was simply blank for as long as it was
there, no menu could open on it and no window could be moved onto it, and
the control panel, which shifts its *own* picture to fit, drew a correct
arrangement hold was not in. Measured on a real two-display session as
`client-6 -68 3 64 213 0` beside a union of 64x216 (Gitea #257).

So a negative minimum is **normalised away**: every client is moved by the
same amount, which keeps the arrangement exactly as it was made and puts
its top-left corner at the union's 0,0. A positive minimum is left alone,
which is a decision rather than an oversight -- attaching at an offset with
nothing above or left of it is how space is *reserved* for a display that
has not joined yet, which is how `desktop --join` and `tests/desktop.py`
both stack a union.

A display whose grid changes size -- on Blit, a font made smaller or
larger -- **keeps the arrangement** (`hd_ufollow`, Gitea #409). Where each
display was placed, and how large it was then, is kept (taken again for all
of them whenever one is attached or moved, carried across `hold upgrade`),
and every resize works every position out from it: a display that sat on
another's bottom edge goes under it, one on another's right edge goes right
of it, one level with a neighbour stays level. Then, only ever down or
right, a display now over another it was not over when placed is moved
clear of it. So the sizes alone say where everything is, whatever order the
displays changed size in, and the placed sizes give back the placed
arrangement. The rule before this moved each neighbour by how far an edge
moved, judged at each resize, which depended on that order: Blit's four
displays grown and shrunk back left one seven rows below where it began,
and some orders laid one display over another. A display apart from the
rest stays where a person put it, and a mirror (two at one place) stays on
it. Before any of this the grid that grew lay over the next display's first
rows, which then showed the other display's menu bar and windows a second
time, and a grid that shrank left rows no display shows.
A moved display is repainted whole and the program is told, as `hold move`
does (`tests/holdseam.py`).

The program is told, because it cannot work it out. `hold shift` is the
running total, and the two things a program might infer it from are each
wrong: where the **primary** is moves by a whole display when somebody
merely picks a different primary, with nothing having moved; and how far
**one** client moved cannot be told from that client having been the one
dragged, which is the case that causes a shift in the first place. The
desktop reads it in `dt_size` and translates every window, icon and the
Control Strip by the difference.

A picture that cannot be cut -- a sixel, or one whose size is not said --
still **reaches nobody when it spans the union**: at a stacked arrangement
a wallpaper drawn across both panes is held whole by neither client, so
neither is sent it (measured at 0 images on both, hibr Gitea #238), and
until 0.99.473 that was true of a kitty picture too. A sixel is paint and
would have to be re-encoded per client. So it is for the thing placing the
picture to place **one per display**, each of which is then held whole by
its own client by construction. The desktop does that from 0.99.206:
`DT_DISPLAYS` carries every client's rectangle from `hold clients`, and
`dt_wall` fits the wallpaper to each. Anything else that wants a picture on
every display of a union does the same.

The other half is that a program can only draw pixels at all if it knows
what a cell measures, and it learns that from `ws_xpixel`/`ws_ypixel` on its
own terminal -- which, for a held program, is a pty hold made and nobody
had ever told. A client reports its own with its size, hold picks the
primary client's (a bitmap is 1:1; there is no second size to draw it at)
and sets it on the pty. Before 0.99.77 `console gfx` answered `none 0 0`
inside every held program, so every picture in a desktop -- and
`dt_autohold` holds them all -- was half blocks whatever the terminal could
do. Gitea #103, ADR 0037.

And a picture goes only to a client whose own terminal draws it (Gitea
#258). Before 0.99.235 one display that could show pictures made the
session draw pixels, and every display whose rectangle held a picture was
sent it -- so a terminal that draws none got a bitmap it dropped, over
cells the program had left blank for it: black. Each attaching client now
asks **its own** terminal, before it joins, the same two questions the
console asks (kitty's `a=q` and the device attributes, from
`mods/gfxask.c`, which both modules build in), against a one-second
deadline, and sends the answer as `HD_GFX`. Asking on the client rather
than reading the replies out of what each client types keeps a parser out
of the relay, and means the answer is in hand before anything is drawn.
The same probe asks the kitty keyboard protocol's own question, and a
client whose terminal answers sends `HD_KBD` (Gitea #326): hold then puts
the flags the program asked for on that terminal, as `CSI = flags ; 1 u`
after the screen switch in each client's mode replay -- such a terminal
keeps a set of flags per screen -- and the client sets them to none on
both screens as it leaves. A client whose terminal did not answer is sent
no flags, and its keys arrive in the old form, which the console still
reads.
The picture loop sends a kitty transmission only to a client that said
kitty and a sixel only to one that said sixel, and none to one whose
terminal answered nothing (`unknown`). A client that never said -- one
older than the asking, which is silent past `HD_GFXWAITMS`, or one carried
from a server older than the asking -- is `unasked` and is sent what it was sent before,
every picture its rectangle holds (Gitea #274, #279). `hold gfx` reports
what each said, and the desktop draws its wallpaper as pixels on a display
that draws the session's protocol, or is unasked, and as half blocks on
every other. The answer travels across `hold upgrade` on a `gfx` line of
its own. A terminal that answers nothing at all costs the deadline, once,
at attach.

## One desktop, a Blit display and one that is not

A held desktop is one picture for every display, and Blit's private glyphs,
its framed titles (SGR 51) and its shadow (SGR 66) mean nothing anywhere else
(Gitea #476). So each client asks its own terminal with XTVERSION before it
joins and sends `HD_BLIT`, and the server keeps three answers: Blit, not, and
**never said**, which is an older client or a terminal that did not answer and
is sent what it always was. To a display that said not, the renderer sends the
plain form of each glyph at the last moment, after the diff, so `front` keeps
the true cell, and drops those attributes from the pen.

The table is the desktop's policy and hold only applies it: `dt_blitmap`
pairs each Blit glyph with the unicode set's, and a glyph it does not name
reaches the terminal as a hollow square. A nerd glyph is not touched, since
such a terminal may well have the font. A client's first frame waits for its
`HD_GFX`, which follows `HD_BLIT` at once, so it is already the right one.

## How it works

`hold new` forks a server that leaves the shell's session with `setsid`,
starts the program on a pty through the `pty` module, and listens on a Unix
socket at `$TMPDIR/hibr-hold-$UID/name` (`/tmp` when `TMPDIR` is unset). The
directory is created mode 0700 and refused if anyone else owns it or can
read it. A client is `hold attach`: it puts its terminal in raw mode and
passes bytes both ways, with the window size and a detach as messages of
their own.

- **Logging off detaches.** A closed terminal or a dropped ssh connection
  hangs up the client, which dies. The server was never in that session, so
  it carries on, detached. It ignores `SIGHUP` itself, but the program it
  starts gets the default back: an ignored signal survives `exec`, and a
  held program that could not be hung up would outlive its own terminal.
- **Nothing is lost while detached.** What the program writes while nobody
  is attached is still read into hold's emulator, so the pty never fills and
  stops it, and the next client is drawn from the emulator's screen.
- **Reattaching repaints.** A newly attached client is rendered at once,
  brought to the session's actual mode state and sent its own rectangle's
  current content, whether or not the program does anything at all -- a
  program that never reacts to `SIGWINCH` (`cat`, unlike a shell redrawing
  its prompt) would otherwise leave it seeing nothing. The server still
  sends `SIGWINCH` to the program's foreground on every attach, even when
  the size has not changed, for whatever a full-screen program does with it
  beyond what hold already sent.
- **Detaching gives the terminal back clean.** The alternate screen, a hidden
  cursor, every mouse mode and bracketed paste are all turned off in the
  terminal being left, because the program still thinks they are on.
- **A program knows it is held.** `HIBR_HOLD` holds the socket's path, so
  `hold detach` with no name works from inside, which is what the desktop's
  Detach item does.

The sockets are not in `$XDG_RUNTIME_DIR` on purpose: systemd removes that
at logout, which is the moment a held session exists to outlive. For the same
reason, a system with `KillUserProcesses=yes` in `logind.conf` kills
everything a user started when they log out, this included. Allow lingering
with `loginctl enable-linger` there.

## Rectangle copies

A program that moves a block of cells whole can send it as one DECCRA
(Gitea #337), and hold's emulator applies it to the session's grid. A client
whose own terminal said so (feature 28 in its device attributes, asked before
it joins and sent as `HD_COPY`) is sent the copy as well, replayed where its
own view holds both ends. Its picture of the screen is changed exactly as the
copy changes the terminal's, and the ordinary diff then runs, so a copy can
only ever save bytes. A client whose terminal does not copy is diffed as
always. So a session can have both kinds of display attached at once.

A desktop's terminal window that scrolls is sent as one of these copies too
(Gitea #353), so a display whose terminal copies is sent only the new rows.
The same 400-line scroll went from 119 kB to 36 kB on such a display, and
stayed at 119 kB on one that does not copy.

The program has to be told the server does this, and until 0.99.303
nothing inside hold answered its questions: the emulator has no pty to
answer on. So the server puts `HIBR_HOLDCOPY=1` in its program's
environment; since then the emulator's own XTVERSION answer, `deccra` in
it, reaches the program as well (below). A program under a
server older than 0.99.283 is never told, and never copies, even when the
real terminal's feature 28 is relayed to it, since that old server's
emulator would ignore the copy.

## The mouse in pixels

A program that asks for pixels (1016, Gitea #370) gets them whatever its
displays can do. Each client asks its own terminal before it joins and says
so with `HD_MPIX`; the server puts 1016 on a client only while the program
wants pixels, that terminal said it reports them and its cell size is known.
A pixel report is scaled from that display's cell size to the session's, as
two displays may draw cells of different sizes, and moved by its offset; a
cell report from a display that cannot is given the middle of the cell.
Either way the program reads pixels of the whole session.

## Questions a program asks its terminal

A held program's questions that the emulator answers itself -- where its
cursor is (`CSI 6 n`), its status, a mode request -- were never answered
until 0.99.303: the emulator has no pty of its own, and it dropped what it
had no pty to write to, so a program asking where its cursor was waited for
ever. It keeps them now, and the server writes them to the program after
each read of its output. The questions that are about the real terminal --
the device attributes, the kitty queries -- are still passed on to it.

The modes a program sets for its terminal reach each display's: focus
reports (1004, `"terminal"` version 14, Gitea #485) are turned on and off
there as the program asks, so a held program hears when the terminal it is
shown on gains or loses the focus.

## Faces

A display whose terminal says `Fnt` (Blit ADR 0243, Gitea #660) sends the
faces it listed with `HD_FNTS` when it attaches, and on a renew, since it
asks again then. Its renderer reads each cell's face from the emulator
(`faceat`) and sends it with gfxask's `gx_faceto`: a slot bound with FNT for
it in that display's own table (`hd_cli.fs`), forgotten on a clear and on a
renew, and SGR 1x. A face that display did not list, and any face to a
display that never said `Fnt`, goes as the primary, so the same session
draws on Blit in its faces and anywhere else as it always did. A held
program learns its faces because the emulator passes `Fnt` and `Fnts` on to
the displays, and a display's yes is kept over another's no.
`tests/holdpix.py` checks a display of each kind.

## Synchronized output

Every frame a client is sent is one synchronized update (mode 2026, Gitea
#338): `CSI ?2026h` before the modes, the copies, the cells, the pictures
and the cursor, and `CSI ?2026l` after them, so the client's terminal
presents it whole however the bytes are split on the way there.

And a program's own pair is honoured. The server renders from its
emulator's live grid, so a frame larger than one read of the pty -- a
desktop's full repaint is hundreds of kilobytes -- used to reach every
client half drawn. A render is now owed until the program closes its frame,
or until the emulator's one-second guard says it is not going to: `tm_api`
version 8's `syncleft` answers how many milliseconds that may still be, and
the loop sleeps exactly that long when nothing else wakes it. Since nothing
reads the emulator mid-frame, a relay keeps no frozen copy of the grid --
which for every frame a console brackets would have been a whole grid,
460 kB at 232x71, made and thrown away.

A client attaching, or resizing, mid-frame is still rendered at once: one
frame of it may be half drawn, and the next, at the frame's close, puts it
right.

## Upgrading a session without ending it

A `Restart Desktop` re-execs the desktop **inside** this server, so it can
never replace this process's own image -- and the emulator every client is
rendered from lives here. A fix in `hold`, `term` or `pty` therefore stayed
out of a session however many times the desktop restarted, and the only
remedy was to quit the session and lose the programs in its terminals,
which is the one thing a restart exists to avoid (Gitea #198).

    hold upgrade NAME

re-execs the server itself on the hibr that is on disk now and takes the
session back. The program on the pty keeps running -- its pid does not
change, and neither does the server's, since an exec keeps it -- every
attached display stays attached, and what was on screen is still on screen.

What is carried is small and all of it already existed: the listening
socket, the pty master and each client's connection are descriptors, and a
process that execs keeps the ones it has not marked to close; the program's
pid and the emulator's size go in a file beside the socket; and the
emulator itself is written out with `term`'s own save, whose fields are
appended to rather than rearranged, so the new build reads what the old one
wrote. `pty`'s own `release` lets the terminal go without ending the
program or closing the master, which is what stops the exec taking the
desktop with it.

Three details that are not details. The modules are re-loaded **by the
paths they were loaded from**, read out of `/proc/self/maps`, rather than
by name through the module path: a session started with `mod load
./build/mods/hold.so` has no module path at all, and a resumed server that
could not find `pty` would lose the session at the exec -- which is exactly
what happened the first time this was run. The ` (deleted)` the kernel
appends to a replaced mapping is dropped, so what is loaded is the new file
at the same name, which is what apt leaves behind. And no client's `front`
is carried: each is sent the whole screen again, which is what an attach
already does, where a stale front is the one thing that would leave it
wrong.

A server **older than this verb** -- anything before 0.99.159 -- has no case
for the request and closes the connection without answering, so the client
asks for a reply and says which refusal it met: `this session's server is
older than hold upgrade` against one of those, `no such session` against a
name nothing answers to. Asking for no reply, as the first version did, made
the command report success and do nothing on exactly the sessions anybody
would first try it on.

What it costs when it goes wrong, measured rather than reasoned about. A
module that is **replaced** is the safe case and the common one. A module
that is **removed** with nothing in its place -- `apt remove`, a `make
clean`, a file moved aside -- loses the session, and there is no way back
once the exec has happened: `mod load <path> || exit 1` fails, the new
image exits, the master descriptor it was keeping closes with it, and the
program on the pty dies. And an exec that **cannot happen** -- a `$HIBR`
that is there but not executable -- leaves the session exactly as it was,
but only since 0.99.165: the pty is released before the exec so the new
image can adopt it, and until then the loop carried on with an id the
module no longer knew, so `hold list` answered a pid of `-1`, no client's
size ever reached the program again and its exit would never have been
noticed, while the screen went on being drawn. It is taken back now
(`tests/936-hold-upgrade.t`, which fails against 0.99.164).

## A session in trouble is not everybody's problem

Every request to a session is bounded: the dial 1000 ms, the reply 5000 ms,
both overridden by `HIBR_CONNTIMEO`. That is a default where the shell's own
knob is opt-in, and deliberately: a `/dev/tcp` script may mean to wait, and
nothing asking a local session a question does. Until 0.99.171 (Gitea #204)
one socket that was **listening with a full accept queue and nobody
accepting** stopped everything that asked after it -- `hold list` dials each
socket in the directory in turn, and a desktop calls it from `dt_autohold`
*before* `dt_open` redirects stderr, so the desktop printed its name and
hung with no error and no `desktop.log`: measured at 0 rows drawn in eight
seconds with one wedged socket present, and 24 with the bound in (Gitea
#170, reported from a Mac and not reproducible until the mechanism was
found).

A timeout is not a refusal, and two places have to tell them apart. `hold
new` refuses a name whose socket is there and not answering, because
`hd_serve` unlinks the path before it binds and would otherwise take a
running server's only name away and leave it alive and unreachable; and
`hold list` removes a socket it got no answer from, which must stay narrowed
to a refusal, or a busy server would be deleted by anybody's listing.
`hd_dial` leaves `errno` saying which it was, `ETIMEDOUT` for the one and
`ECONNREFUSED`/`ENOENT` for the other.

The shape is **not** `net_conn`'s, and that was measured rather than
assumed: a non-blocking AF_UNIX connect against a full backlog answers
`EAGAIN` -- nothing is in progress -- and a poll for writable then returns
at once with `POLLOUT|POLLHUP` and `SO_ERROR` **0**, which by TCP's rules
reads as a successful connect and hands back a descriptor connected to
nothing. So the connect itself is retried against a wall-clock deadline,
since only a connect can learn that the queue has room. It is also kinder
to the wedged server than the blocking call was, which left another
connection on its queue every time anything retried.

## Interfaces

hold asks for `"pty"` (`PY_API_VER`, `mods/pty.h`) and `"terminal"`
(`TM_API_VER`, `mods/term.h`) with `hibr_require` when it loads, and
refuses to load without either. It
offers two of its own. `"hold"`, version 1, is the one named in its
descriptor, so a module can find hold before it is loaded. `"holdframes"`
(`HF_API_VER`, `mods/blitfr.h`) is what a program inside a session uses
to hand the server a picture's frame (`frame`) and, from version 2, the
performance panel's status lines (`status`, `hud`; Blit ADR 0203). Version
3 adds frames by dmabuf (Blit ADR 0223, Gitea #486): `open3` keeps a
connection of the program's own, `frame3` sends a 72-byte `FRM3` header with
its plane descriptors and optional fence, `answer` reads back what came of
them, and `dmabuf` says whether every display imports and which formats all
of them take. A dmabuf is the producer's buffer, so the server keeps each
frame until every display it went to has released it, and only then tells
the producer `FRAME release <id> <seq>`, once. A placement with no cells of
its own -- a program window's subsurface, drawn at its own pixels (Gitea
#496) -- is kept by the cells its source rectangle covers from its offset,
which the emulator works out from the session's cell size; across a seam
it is cut by its pixels, each display sent its slice with its own source
rectangle and offset (0.99.485). A `FRAME error` goes straight back,
`ENOTSUP` from a display that cannot import among them, and the producer
then sends memfds for the rest of that connection. Nothing in hold maps a
descriptor or reads a pixel. A picture placed by descriptor counts its
position in what a display already has: a stream's picture keeps its id and
placement when its window moves (Gitea #486), so its bytes stay the same and
only the cell differs, and without the position a moved game picture was
never placed again on a held display. Version 4 adds `input` (Blit 0.3.64):
an input route's line, `INPUT sock <id> <path>` or `INPUT on|off <id>`, on
the same connection as the frames (`HD_INPUT`); the server remembers which
producer asked about each picture and sends the line to every display that
can be sent frames, each saying it to its own Blit, and passes back only
the **primary** display's answer, since every display's Blit answers for
its own route and only the focused session's is live. A display whose Blit
is on another machine gets an error for the route -- Blit takes an EIS
socket only from its own machine's user -- and still shows the picture.
A picture's `INPUT view` (Blit #159) is kept and said again to a display
that comes afresh, after its routes. A subsurface's view is the server's to
draw, per display (Gitea #600): each client with Blit's frame socket says
which Blit it is (`HD_BVER`, `bf_blitver` in its own session, before
`HD_FDCAP`), and to one of 0.3.127 or newer (`BF_SUBVIEW`) the render pass
redraws a subsurface's placement through its view (`hd_imgview`: the part
of the buffer behind what it shows, drawn there with `W=`/`T=`), after any
cut at that display's edge, and tells it the view. The cut comes first
because it is made in what is shown: one across the seam of two displays
gives each the rows of the buffer behind its own part, the two slices
meeting where the seam does (`tests/holdseam.py`). An older one, or a
client that never said, is sent the placement as the console made it and
not the view (`hd_vto`), since its Blit would map the pointer through a
view the picture is not drawn through. Which pictures are subsurfaces the
emulator says, by how each is placed; a view that arrives before its
picture's placement waits for that (`hd_innat`).
Version 5 (ADR 0050) is for an app in a process of its own: `appopen` and
`appframe` are the app's own connection and its frames, and `appctl` is the
desktop's `grant`, `ungrant` and `revoke` on its connection from `open3` --
`hold apps`, above, and `apps.c`.
`HD_FRM3` is `'N'` since 0.99.469: it was `'K'`, which `HD_HUDQ` already
was, and `tests/999-hold-letters.t` now refuses any letter used twice. A
session started before 0.99.469 needs `hold upgrade` before dmabuf frames
reach it. Since a
module's descriptor names only one interface, `"holdframes"` cannot be
found before hold is loaded, so the console asks for `"hold"` first.

**A display's client is renewed as well** (Gitea #491). The server's exec
reaches the server only, and each display's `hold attach` runs in that
display's own Blit session with the code it started with -- the owner's three
were `(deleted)` after an upgrade, dropped `HD_INPUT` and the frame letter,
and took no input and no dmabuf frames. A client attached with `-C` says so
(`HD_CARRY`, with the ABI of the shell it runs in); after resuming, the server
sends `HD_RENEW` to each such client whose ABI is its own. The client gives the
terminal back as it found it but sends none of the resets an ending does, keeps
its connection, closes its frame socket and returns with `HOLD_WHY=renew`,
`HOLD_CARRY` (the connection, place and name) and `HOLD_RENEW` (the paths it
loaded pty, term and hold from). The caller drops those three modules, loads
them again from the same paths -- new files there by then -- and runs `hold
attach -R`, which re-asks the terminal, says `HD_CARRY` 2 (the server forgets
what the old code said it could do) and says it all again, including a fresh
hello to its Blit. The desktop's `dt_holdgo` (`wm/hold.hibr`) is that caller
for every way a display attaches. It is not an exec on purpose: a standby
display's own loop goes on after the attach. The shell stays the one the
display started with; hold's wire lives in the modules. A client from before
0.99.472 never said `-C`, so a session needs each display attached once more
before upgrades reach them. Two things a renewed display needs that the
server's exec used to lose, both fixed in the same release: the server replays
each picture's input route (the last `INPUT sock` and whether it is on) to any
display whose frame socket opens -- a display joining mid-game had none either
-- and the console, seeing hold's frame connection close, says its routes
again and places every stream's picture again, since a stream is placed once
for life and the new server's emulator carries no pictures across its exec.
`tests/holdrenew.py` is all of it, with two stacked displays.

`hold resume` is not for typing: it is what `hold upgrade`'s exec runs to
take the session back from the descriptors it kept open and the file
`HIBR_HOLD_RESUME` names, and it never returns.

## Files

| file | role |
|---|---|
| `hd.h` | the message types and every function the files share |
| `wire.c` | the socket directory, names, and framing: a type byte, a length, the bytes |
| `srv.c` | the server: the program's pty, the listening socket, any number of attached clients, their union size |
| `render.c` | one client's own rectangle of the emulator's grid, diffed against a per-client front to send only what changed |
| `mouse.c` | a client's own SGR mouse report, rewritten by its own offset, put in the session's pixels when the program asked for them (`hd_mpixel`), and re-encoded to legacy if that is what the program asked for |
| `cli.c` | the client: raw mode, the relay, ctrl-\\, and giving the terminal back |
| `frames.c` | picture frames by descriptor (Blit ADR 0202): the newest frame of each picture, handed over by the program as a sealed memfd, kept and passed to every client with Blit's frame socket open; a frame whose placement never comes is let go once `HD_FRMMAX` (32) are kept. Frames by dmabuf (`FRM3`, Blit ADR 0223) are kept as records with the displays that hold each, and released to the producer once they all have |
| `apps.c` | pictures an app in a process of its own sends (ADR 0050): each app's connection, its slots and the ids the desktop grants them, its caps, and `hold apps` |
| `hold.c` | the builtin, starting a server, and the interfaces it offers |

## Tests

`tests/790-hold.t` starts sessions under a `TMPDIR` of its own and plays
the attaching terminals with the `pty` module: detaching with ctrl-\\,
closing the terminal as a logout would, attaching again and finding the
shell's variables still set, the program's status coming back, a second
attach taking over, `-m` joining alongside instead, the pty sized to the
union of every attached client, one client's own rectangle showing content
the other's does not, the alternate screen reaching an attaching client on
entry but not again once nothing has changed, a just-attached client seeing
its own mode state and content at once even when the program never reacts
to `SIGWINCH`, a client's own mouse click at its own local column
reaching the program at that column plus its offset -- rewritten to
whichever encoding the program actually asked for, legacy included -- and
a settled frame being a small diff except on the first attach or right
after a resize, where it is a full repaint again. Named clients, the
default name, which one is primary and how it moves on a transfer or a
drop, repositioning with `hold move`, switching one off with `hold drop`
and a bad display name being an error rather than a crash are all checked
against `hold clients`'s own plain text output. `tests/desktop.py` holds
a whole desktop, detaches it, reattaches from a new terminal and checks
the full frame is drawn again. Both are clean under ASan and UBSan.

`tests/937-hold-dial.t` is the bound: a stand-in that fills its own accept
queue from inside itself and then stays alive -- a listener that has exited
is refused in a millisecond and proves nothing -- and against it `hold
list` comes back with nothing set, leaves that socket alone, `hold new`
refuses the name rather than binding over it, and a socket with no listener
at all is still removed as stale. It fails against 0.99.170 three times
over, each one a `status 124`.

`tests/holdpix.py` drives held programs through ptys as terminals of
different kinds: a client's cell size reaching the program's pty, pictures
reaching each display whole at its own corner and only the displays whose
terminal draws them, the per-client questions (`gfx`, `pixels`,
`pointers`, `locks`, the kitty keyboard flags), the mouse in pixels and a
held pointer's movement passed on without the display's offset.
`tests/936-hold-upgrade.t` is `hold upgrade`. `tests/hostpix.py` is an
app's own pictures: hold's side of the grant against stand-in apps and a
stand-in desktop on two stacked displays, and the console's from a held
desktop's cells channel to the displays.

## What it does not do

No splitting, no windows, no scrollback: that is the desktop's job, and the
terminal module's.
