# `term` — a terminal emulator

The last step of
[decision 0020](../../docs/adr/0020-windows-are-drawn-not-composited.md): a
program runs on a pseudo terminal, and this module keeps a picture of its
screen as cells and paints that picture into a window. What runs inside is a
real program with a real terminal. It edits its own line, draws its own
colours and does not know it is in a window.

It stands on two interfaces and implements neither itself.
[`mods/pty/`](../pty/README.md) opens the pseudo terminal and runs the
program, offered as `mods/pty.h`, and the display (`console`, through
`mods/display.h`) is what `term draw` paints into -- found lazily, on
`draw`'s own first use, not at load time, so a caller that never draws
anywhere never drags console in. It offers `"terminal"` itself, through
`mods/term.h`: a terminal emulator addressed by id, fed bytes and queried by
cell, with nothing drawn anywhere and no pty of its own. `hold` is the first
user of this, for its own emulator over a multi-monitor session's virtual
space; the shell-level builtin below is a second, script-facing user of the
same underlying grid, not the interface itself.

| file | role |
|---|---|
| `tm.h` | the terminal record, cells, and every function the files share |
| `grid.c` | the screen model: cursor, scroll region, deferred wrap, insert and delete of lines and characters, wide characters kept whole, combining sequences, tab stops, resizing |
| `sb.c` | the scrollback: a ring of the lines that went off the top, and the view that scrolls back through it |
| `img.c` | the pictures a program put on this terminal: a sixel and the kitty graphics protocol kept as regions (where, how many cells, the escapes as they came) instead of being consumed, so `hold` can re-emit them onto a real terminal -- ADR 0037, Gitea #103. A region goes when a cell inside it is written or erased, unless it was placed on a layer of its own (an explicit kitty `z`, below the text or above it), which stays until it is deleted; and every region goes when the screen is cleared, scrolled, switched, resized or reset. Each picture carries a serial, from one count for the whole process, that changes whenever its bytes do -- not when it moves -- and `tm_api` version 17's `imgser` gives it with the picture's place and length, so a relay works a picture out once and copies its bytes only to send them (Gitea #690) |
| `vt.c` | the escape parser -- Paul Williams' DEC state machine -- and everything it dispatches: cursor movement, erasing, modes, SGR, character sets, save and restore, OSC and DCS strings, and replies to queries |
| `draw.c` | blitting the grid into a rectangle through the display interface |
| `key.c` | turning a decoded key name (`up`, `ctrl-c`, `f5`) back into the bytes a program expects, and a mouse event into the report it asked for |
| `api.c` | the `"terminal"` interface itself: an emulator addressed by id, for a module rather than a script |
| `term.c` | the builtin and the module's life cycle |
| `save.c` | `term save` and the loading half of `term adopt`: a versioned file of named fields, so an older save still loads and an unknown field is skipped |

## The builtin

    t := term open [-r rows] [-c cols] [-s lines] [--] cmd args...
    t := term new [-r rows] [-c cols]  # a terminal with no program: fed by hand
    term poll  t [ms]            # read what the program wrote, parse it
    term draw  t row col [h w [curon]] [-p pane]  # paint the screen into a rectangle
    term key   t name            # a decoded key name, as the program expects it
    term write t text            # raw bytes, to the program
    term feed  t text... | -f file  # bytes into the emulator itself, as if the program wrote them
    term size  t [rows cols [cw ch]]  # ask, or resize (the program gets SIGWINCH);
                                 # cw ch, a cell in pixels, tell it that too
    term alive t                 # status 0 while the program runs
    term status t                # its exit status once it has ended
    term idle  t                 # for a desktop under test (HIBR_TESTIDLE): status 0 once all
                                 # input sent is read and drawn, 1 until then, 2 for any other
    term title t                 # what it last called itself with OSC 0 or 2
    term clip t                  # text it last put on the clipboard (OSC 52), once
    term bell t                  # status 0 if it rang the bell since last asked
    term note t                  # its next notification (OSC 9, 777): title, tab, text
    term gen   t                 # a count that moves whenever the emulator is fed: unchanged means nothing to draw
    term images t                # the pictures it placed: "id row col rows cols" a line
    term fd    t                 # the pty descriptor, for console watch
    term pid   t                 # the program's process id
    term save  t file            # screen, scrollback, cursor, modes, title -- for a restart
    t := term adopt [-r rows] [-c cols] [-s lines] pty-id [file]
                                 # an emulator for a pty already running (pty adopt),
                                 # loaded from a save of the same size if given
    term cursor t                # row, column, shown, and its shape
    term cursor t block|underline|bar  # set the shape directly
    term row   t n               # one row of what is shown, as text
    term link  t row col         # the address under a cell, status 1 for none
    term cells t n               # the same row as cells: column, fg, bg, attributes, text
    term focus t 1|0             # tell a program that asked (mode 1004) it gained or lost focus
    term colors t #fg|- #bg|-|off # paint the default colours in these, and answer OSC 10/11 with them
    term scroll t [n|top|bottom] # move the view back n lines, or ask where it is
    term mouse t [act [button] row col [x y]]  # send a mouse event, or ask the mode
    term screen t                # main or alt
    term select t start|to r c   # begin a selection at a shown cell, or carry it on
    term select t none
    term copy t                  # the selected text; fails when nothing is
    term close t

`term draw` without `h` and `w` (or with 0) paints the whole terminal. With
`-p pane`, `row` and `col` are the pane's own and the rectangle is clipped
to the pane, the same translate-and-clip `img draw -p` does.

Each `term open` is its own terminal, its own session and its own program.
Two windows of `programs/desktop/apps/term.hibr` are two shells on two ptys, and
`tests/apps.py` checks exactly that. The program is given `TERM=xterm-256color`
and `COLORTERM=truecolor` whatever the desktop itself runs in: that is the
terminal this module implements, and a program told it is on tmux or kitty
would send sequences meant for those. It is given a UTF-8 locale for the
same reason, when the one it would inherit is not: in the C locale, screen,
ls and every ncurses program print `?` for what they think cannot be shown
and raw bytes for the rest, which come out as U+FFFD. The C library is
asked what the inherited locale really resolves to -- a UTF-8 name that is
not installed falls back to C without a word -- and only `LC_CTYPE` is set,
from the first of C.UTF-8, UTF-8 (macOS) or en_US.UTF-8 that exists; `LANG`
is replaced only when it names a locale that cannot load, which had left the
program entirely in C anyway, and `LC_ALL` only when it is itself set to a
non-UTF-8 one.

## The parser

`vt.c` is Paul Williams' state machine for DEC terminals, the design most
serious emulators share, fed characters after UTF-8 decoding (an invalid
byte becomes U+FFFD and the byte that broke a sequence is read again). What
follows from it:

- A sequence's prefix (`?`, `>`, `<`, `=`) and intermediates (` `, `$`, `!`)
  are part of what it means. `CSI > 4 ; 2 m` sets a keyboard option, and is
  not SGR underline; `CSI ? u` asks about the kitty keyboard, and is not a
  cursor restore. Reading them without the prefix is what left programs such
  as Claude Code with a stuck underline and text jumping about.
- C0 controls act inside a sequence; CAN and SUB abandon one.
- DCS, OSC, APC, PM and SOS strings are consumed whole, across any number of
  reads, and never printed. OSC 0/1/2 set the title; OSC 10/11 queries are
  answered once `term colors` has given the colours the default text and
  background are then painted in -- the answer is only ever what is on
  screen, and with `off` the question goes unanswered. A background of `-`
  gives the text a colour and leaves every cell the program never coloured
  at the terminal's own default, which is how a window the wallpaper shows
  through asks for one: the display puts the picture's own colour in each
  of those cells, which one colour here could never say (Gitea #184). A
  **foreground** of `-` is the other way round and answers the opposite
  need: the terminal's own ink is kept and a background is named, which is
  what a window drawn in the real terminal's colours needs over a picture
  wallpaper -- a cell with no background is exactly what the picture is
  composited below, so a program's own untouched cells were see-through
  (Gitea #194). OSC 11 goes unanswered where the background was left that
  way and OSC 10 where the foreground was, since there is no one colour to
  name -- and a colour query this emulator cannot answer is **passed on**
  (the interface's `pass`, version 3; there is no `term pass` builtin)
  rather than dropped, which is what carries it out of a held
  session to the real terminal, whose reply comes back the way a keystroke
  does. A display that places a picture under the text has to know what the
  terminal's own background is, because a cell painted exactly that colour
  is the one cell such a picture is let through (Gitea #215); OSC 4's
  palette queries go the same way, since the palette an index resolves to
  is the real terminal's. **Primary device attributes** (`CSI c`) and the
  kitty protocol's own `a=q` query are passed on for the same reason, but
  only where this emulator is a relay rather than the terminal -- which it
  knows by whether anybody drains what it passes on (`pass`): `hold`
  does, every frame, and a window of the desktop never does. So a program
  in a window is still told what this emulator is (`CSI ?62;22c`), and a
  display inside a held session is told what the terminal it is really
  drawing on can do, which is the only honest answer to that question
  (Gitea #216). The **kitty keyboard protocol**'s query (`CSI ? u`) is
  passed on the same way, and its push, pop and set (`CSI > u`, `CSI < u`,
  `CSI = u`) are kept as a record of the flags the program asked for --
  `kbd` in the interface, version 6, and in a save -- which `hold` puts on
  each display whose terminal speaks the protocol (Gitea #326). Nothing
  here turns a key into anything, so in a window of the desktop the query
  is not answered and a program there reads keys as it always has. DECRQSS
  (`DCS $ q`) answers for the scroll region, cursor shape and pen; XTGETTCAP
  (`DCS + q`) says it has nothing, which is still an answer.
- Parameters keep their `:` sub-parameters, so `38:2::r:g:b`, `4:3` (curly
  underline, drawn as plain) and `58;5;n` (the line colour, kept for a
  relay and not drawn in a window) all mean what they say and nothing else.

What it implements, by group:

- **Moves:** CUU/CUD stopping at the scroll margins when inside them, CUF,
  CUB, CNL, CPL, CHA, HPA, HPR, VPA, VPR, CUP/HVP honouring origin mode
  (DECOM), IND, NEL, RI, tab stops (HT, HTS, TBC, CHT, CBT).
- **Editing:** ED, EL, ECH (an erase takes the cursor's own cell even with a
  wrap pending, and ends the pending wrap, as DEC STD 070 has it), ICH, DCH,
  IL and DL (which leave the cursor at the line's start), SU, SD, REP, insert
  mode (IRM), newline mode (LNM), DECSTBM, DECALN.
- **Characters:** a combining mark, joiner or variation selector joins the
  cell before it, so `é` written as `e` and U+0301 is one cell; a wide
  character is two cells kept together, and writing over either half blanks
  the other; DEC Special Graphics through `ESC ( 0`, `ESC ) 0`, SO and SI.
- **State:** DECSC/DECRC save and restore the position, pen, character
  sets, origin mode and autowrap mode, one slot per screen; alternate screen
  47, 1047, 1048 and 1049 each with their own mix of clearing and saving;
  DECSTR soft reset and RIS hard reset.
- **Modes:** DECCKM (the arrows and Home/End become `ESC O` sequences),
  DECKPAM/DECKPNM, DECAWM, DECTCEM, focus reports (1004, which `tm_api`
  version 14's `focus` tells a relay to turn on at the real terminal), mouse (9, 1000,
  1002, 1003, 1006), bracketed paste (2004), synchronized output (2026: the
  frame as it was when the program began one is shown until it ends, or for
  a second at most; a relay keeps no such copy, and `tm_api` version 8's
  `syncleft` tells it how long to wait instead -- see hold's README).
- **Replies:** DA1, DA2, DSR 5 and 6 (CPR, relative to the margins under
  DECOM), DECXCPR, DECRQM for every mode above, XTVERSION, the window size
  (`CSI 18 t`), and the screen's and a cell's size in pixels (`CSI 14 t`,
  `CSI 16 t`) once the real terminal has said what a cell measures.
- **SGR:** bold, dim, italic, underline (and double, as underline), blink,
  reverse, conceal, strike and their resets; 16, 256 and 24-bit colour in
  both spellings. Blit's own are kept on the cell and drawn through the
  display like any attribute: framing (51 with its kind as a sub-parameter,
  54 to end it), a window's shadow (66, 67) and how its colour icons are
  drawn (68, 69). The line colour that framing and underline are drawn in
  (58, 59) is kept per cell for a relay -- `tm_api` version 13's `ulat` --
  and `hold` sends it on; a window does not draw it.

## Faces

FNT, `CSI slot;number SP D` (Blit ADR 0243, Gitea #660), binds one of nine
slots to a face's number, SGR 11 to 19 selects a bound slot and SGR 10 the
primary. A cell keeps the face, never the slot (`tm_cell.face`), so a slot
bound again later changes nothing drawn; an unbound slot changes nothing;
SGR 0 is the primary again; DECSC and DECRC keep the face with the pen; RIS
and DECSTR unbind every slot. `term draw` gives each run's face to the
display through `"dpface"`, and a relay reads it with `faceat` (interface
16). A save keeps each cell's face in the width word's second byte, which
an older reader masks away. Asked `Fnt` or `Fnts` by XTGETTCAP, a relay
passes the question on, as it does the device attributes, since only the
real terminal knows; a terminal window answers no. `term cells` shows a
face as `f` and its number. `tests/219-fnt.t`.

## Scroll hints

Since 0.99.323 (Gitea #353), each `term draw` first tells the display how
the rows moved since the last draw, through the display's `"scroll"`
interface. The emulator keeps a log of its scrolls: one region and the rows
it moved, or "inconsistent" once two regions or two directions have. A draw
compares that with what the last draw was: the same rectangle, the same
size, the same screen (main or alternate) and the same view. The hint is
the program's scroll while the view was at the bottom both times, or, with
no scroll, how far the view moved. New output pins a view that is scrolled
back, so the program's scrolls say nothing then. The log starts again at
every draw, whatever was decided. A wrong hint costs bytes and cannot make
a wrong screen, because the display compares what it draws next against the
moved rows.

## Rectangle copies

`CSI Pts;Pls;Pbs;Prs;Pps;Ptd;Pld;Ppd $ v` (DECCRA, Gitea #337) copies the
rectangle from (Pts, Pls) to (Pbs, Prs), 1-based and inclusive, to (Ptd, Pld).
It is relative to the margins in origin mode, the page numbers are ignored,
and it is clipped to the screen. The source is read whole before anything is
written, so an overlapping copy reads what was there. A wide glyph cut by an
edge of the destination is blanked on both halves, as Blit does. The cursor
and the pen do not move (`tests/218-deccra.t`).

Each copy is remembered, the last `TM_COPMAX` (64) of them, for a relay:
`tm_api` version 7's `copyseq` and `copyop` hand them to hold, which replays
them on a client whose own terminal copies. A resize forgets them, since
their coordinates no longer describe the grid.

XTVERSION (`CSI > q`) is answered `hibr-term 0.25 deccra`, and never passed on
to a real terminal. That is how a program on one of hibr's emulators, a
desktop's terminal window, learns that the emulator applies a copy itself.
Inside `hold`, where the emulator has no pty to answer on, the server writes
the answer to the program (`reply`, below) and also says the same thing in
`HIBR_HOLDCOPY`, which is all a server from 0.99.283 to 0.99.302 told it.

## Scrollback

What scrolls off the top of the main screen is kept, 1000 lines unless
`term open -s` says otherwise (`-s 0` keeps none). The alternate screen never
adds to it, since what vi and less draw there is not history, and `ESC [3J`
clears it, as `clear` asks. `term scroll t 5` moves the view back five
lines, a negative count forward; `term scroll t` answers `view stored`. A key,
a paste or a mouse event sent to the program goes back to the live screen,
and so does a resize.

A line is stored without its trailing blanks, so the cost is the text: a cell
(`tm_cell`) is 32 bytes and a line carries 4 more, so
1000 lines of 40 characters are about 1.3 MB. A short session costs next to nothing.

A window that shrinks under the cursor pushes its top lines into the
scrollback rather than losing the line being typed on, and one that grows
pulls them back, which is xterm's behaviour. Resizing also keeps the
alternate screen, so vi stays on it and redraws.

## Selection

Every line the terminal has held is numbered from the first ever pushed into
the scrollback, and a selection is two of those numbers with a column each.
So it stays on the same text while more output scrolls underneath it, and it
reaches back into the scrollback when the view is scrolled there. It is
drawn reversed; `term copy` gives it as text, each line without its trailing
blanks and joined by newlines, as a terminal's copy does. A resize clears it.

## Links

`term link t row col` gives the address under a cell of what is on view, or
status 1 when there is none (Gitea #423). It is the link the program gave
the cell with OSC 8 if there is one. Otherwise it is an address written as
text: a run of the characters RFC 3986 allows around the cell, read as one
if it starts `http://`, `https://`, `ftp://`, `file://` or `mailto:`, or
with `www.`, or is shaped like a mailbox. Trailing punctuation that belongs
to the prose is left off, including a closing bracket with no opening one in
the address. A program that wraps its own long lines breaks an address with
a newline where a row runs out, so a run that reaches within three columns
of the right edge carries on from the next row. The run on the next row has
to be that row's whole content, which is how a wrapped address looks and a
sentence that follows one does not. Clicking anywhere on a continued row
gives the whole address too, read backwards the same way.
`tests/999-term-link.t` covers each case.

## The mouse

A program asks for the mouse with the private modes every terminal has:
9 (presses), 1000 (presses, releases and the wheel), 1002 (and drags), 1003
(and all motion), and 1006 for the SGR encoding. `term mouse t` answers
`off`, `click`, `drag` or `motion`, and `term mouse t press left 2 4` sends
the report, counted from zero, if the program asked for that kind of event.
It fails if not, so the caller can use the event for something else: the
terminal app scrolls back with the wheel then. Without 1006 the old encoding
is used, which cannot name a column past 223, and a report it cannot encode
is dropped rather than sent wrong.

A program that turns on 1016, SGR-Pixels, is told the pointer in pixels of
the grid, one-based on the wire: the `x y` given, counted from zero, or the
middle of the cell when none is -- at the cell size the real terminal said
(`cellpx`), or 8 by 16 when nothing has. The mode is always answered as
known, since the emulator can always give pixels. A hover, `drag none`, goes
out as button 3 with the motion bit, 35; it was sent as 0 until 0.99.303,
which a program read as a drag with the left button held.

An answer the emulator gives the program -- a mode request, a cursor
position, its status -- goes to the program's pty, and when there is no pty
(hold, which owns the program's pty itself) it is kept, and `tm_api`
version 9's `reply` hands it over for the caller to write.

What a program asks of the *pointer* is not drawn here and is kept for a
relay to pass on: the shape it named with OSC 22 (`none` to hide it), which
`tm_api` version 10's `pointer` hands over (Gitea #373), and DEC private
mode 7701, Blit's pointer lock, which version 11's `plock` answers with a
number that is new each time the program asks (Gitea #379). Version 15's
`plockat` gives the cell the cursor was on when it asked -- the desktop
puts it on the window that wants the pointer -- and `hold` sends the lock to
a display that can hold the pointer and shows that cell -- the one used
last where two do, where none does, or where nothing says where.

Version 12's `shift` moves what the screen shows down and right, the cursor
and the kept pictures with it. A relay calls it when its union of displays
grows above or to the left: every display moves down or right in the
union, and what the program drew must move with them, or each display is
shown the part above its own until the program draws again -- which was
the black screen and the jumped windows at a login with displays stacked.

Bracketed paste (2004) wraps a `paste` key in `ESC [200~` and `ESC [201~`
when the program asks.

## The cursor

A program sets its shape with DECSCUSR (`CSI Ps SP q`): 0, 1 or 2 for a
block, 3 or 4 for an underline, 5 or 6 for a bar; blinking and steady share
one drawn shape, since redrawing on a timer costs a frame in every terminal
window whether or not anyone is looking at it. `term cursor t` reports it as
the fourth field, and `term cursor t <shape>` sets it directly, which is how
a new terminal is given `DT_CURSOR`'s shape before any program has asked for
its own.

`term draw` only shows a cursor when its caller passes `curon` -- the desktop
knows which window has focus, this module does not -- and only on the live
screen (`view` 0), never on the scrollback showing something the program did
not put there. A block or underline is drawn as an attribute on the cell
underneath, alongside a selection; a bar is drawn over the character, since
there is no sub-cell mark in a grid of cells.

## Tests

`tests/term_diff.py` feeds the same bytes to this module and to a private
tmux server and compares the screens cell by cell -- text always, colours
and attributes for the SGR cases. It covers each behaviour above with a
short sequence of its own, and the recorded output of `less`, `nano`, `vi`,
`screen` and `whiptail` (in `tests/term/`, recorded from a generated file by
`--record`). Where xterm and tmux disagree this module follows xterm, and
the case says so and asserts xterm's result instead: erasing with a wrap
pending, REP wrapping, line drawing, CHT, IL/DL's cursor, a split wide
character, an invalid byte. It also feeds sequences split across two reads,
which a whole-file comparison cannot.

`tests/760-term.t` drives the screen model through real programs: text,
cursor addressing, erasing, a scroll region, the alternate screen, deferred
wrap, UTF-8 with a wide character, the title, resizing, exit status, a hibr
inside it editing its own line, the scrollback and its limits, and the exact
bytes a program reads for mouse events and a bracketed paste. `tests/apps.py` covers `term draw` and
keys through a pty, in a window of the desktop. The module is clean under
ASan and UBSan with leak detection on that test.

## What it does not do

A sixel and the kitty graphics protocol are kept as regions rather than
drawn (`img.c`): nothing in a terminal *window* can render a bitmap -- the
window is cells inside somebody else's grid -- but `hold` re-serialises this
emulator's grid onto a real terminal, and a picture it dropped would be a
picture nobody ever saw (ADR 0037, Gitea #103). A terminal window therefore
shows a space where a program drew a picture, as it always did, and loses
nothing on the way through hold.

Motion with no button held is not reported to a program in a desktop
window, even under 1003. The emulator can send one (`term mouse t drag none
r c`, above), and where Control Panel > Mouse > Hover is on the desktop
hears the pointer move (Gitea #370), but it hands a hover to a window's own
hover callback, never to `_mouse`, and the terminal window has none.
Modifiers on a mouse event are not passed on. Nothing reflows
on a resize. Left and right margins (DECLRMM) are not implemented -- the
parser consumes their sequences so nothing leaks onto the screen, and a
program asking about them hears nothing back and falls back, as it would on
xterm. The kitty keyboard protocol's query goes unanswered only in a window
of the desktop; in a held session it is passed on, as above. Neither bitmap protocol is
*rendered* either, for the reason above; both are kept.
Underline styles are parsed and drawn as a plain underline, since the
display has only the one, and an underline colour is kept for a relay
rather than drawn.
