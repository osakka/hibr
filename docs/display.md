# Full-console programs

The line editor owns one line. The `console` module owns the terminal: an
alternate screen, a grid of cells, a redraw that sends only what changed, and
keys decoded once into names you can compare against.

It is a module, so nothing pays for it until it is loaded. The module is called
`console` because it is a *text* display; what it offers other modules is the
**display** interface in `mods/display.h`, which a framebuffer or other backend
could offer just as well. A tool written against that interface would not have
to change.

<!-- not run: it loads the module and prints nothing -->
```sh
mod load console
```

`need console` does the same, and is what a script that only needs *a*
display should say.

## The idea worth understanding first

There are two grids. `console put` writes into the **back** buffer, which is
memory; nothing reaches the terminal until `console flush` compares back against
**front** and emits the difference.

That inverts how drawing usually feels. You do not work out what changed — you
redraw the whole screen, every frame, and let the flush work it out. On an
eighty by twenty-four terminal:

| | bytes actually written |
|---|---|
| the first flush, a blank screen | 179 |
| writing four characters | 26 |
| changing one of them | 23 |
| flushing again with nothing changed | **0** |

Measured on 0.99.416 through a pseudo terminal of 24 by 80. The first
flush clears each row rather than writing every cell; the next two are
mostly the cursor move and the pen, and the last is nothing at all.

The last row is the one that matters. A monitor that samples every second and
redraws its entire layout sends nothing at all when nothing moved.

## A whole program

<!-- not run: needs a terminal: it draws on the console -->
```sh
mod load console
console open || exit 1

while true; do
  sz := console size
  set -- $sz

  console pen black cyan bold
  console fill 0 0 1 "$2" " "
  console put 0 1 "hibr — q to quit"

  console pen default
  console put 2 2 "epoch $EPOCHSECONDS"

  console flush
  k := console key 1000
  case "$k" in q) break ;; esac
done

console close
```

`examples/console-demo.hibr` is the longer version, with panes, a status line
and the flush cost shown live. Run it and press things.

## Commands

| | |
|---|---|
| `console open` | take the terminal: alternate screen, raw mode, no cursor, and a descriptor of its own for it -- so a redirection on a later `console` command cannot reach the display |
| `console close` | give it back exactly as it was found |
| `console close -k` | the same, but keep the alternate screen and every picture for the process an `exec` is about to start, whose first frame takes them away inside one synchronized update -- what Restart Desktop does, so no display is ever shown without its wallpaper (Gitea #559) |
| `console size` | rows and columns, as two words |
| `console gfx` | what this terminal does with a picture, and the pixel size of a cell: `kitty 10 20`, `sixel 8 16`, or `none 0 0`. Asked of the terminal itself -- the kitty protocol's own query and primary device attributes, re-asked after any resize, so a reattached session follows the terminal it is actually drawing on -- then read from its name, and `HIBR_GFX=kitty`, `sixel` or `off` says outright |
| `console imgdetail [auto\|full\|half]` | how many pixels a picture is sent at, since the two kinds want opposite answers. `auto`, the default, halves one drawn *under* the text -- a wallpaper, which sits behind the words, goes to every client that attaches and is never looked at closely -- and sends every other at the cell's own resolution, because a film's frame and a page *are* the thing being looked at. `full` and `half` are one rule for everything, for a link that cannot carry full frames: halving each direction is a quarter of the bytes. With no argument it says which is in force |
| `console filmdetail [full\|half]` | how many pixels a film's frame is sent at, on top of `imgdetail`: `full`, the default, is the cells' own resolution, and `half` halves each direction -- a quarter of the bytes a frame -- for a link a film at full detail is too much for. Only a frame the media module marks as a film is touched, and only on kitty; Control Panel > Pictures > Film Detail sets it. With no argument it says which is in force |
| `console glyphs [sync]` | the person's own glyph sets in the Blit this console draws straight onto, where nothing is between (Blit ADR 0245, [ADR 0064](adr/0064-glyph-sets-reach-each-displays-blit.md)). `sync` opens the frame socket if it is not open, at version 6, and brings that Blit up to date with `$XDG_DATA_HOME/hibr/glyphs`: a rescan of its system sources first, then what the folder has and its view lacks is imported and what a session imported that the folder no longer has is removed. The desktop does it at its start and on every rescan. With no argument, what that Blit was last read to hold, `id version scope via state release` a set (`-` for what a set has not; a shipped set's scope is `shipped`), and a set that could not be brought there as `id - user frame failed reason:status`. Status 1 where there is no frame socket or its Blit is older than 0.3.141; a held console's displays are `hold glyphs`'s. Linux only |
| `console imgfd [hold\|off\|auto]` | whether a window's picture goes to Blit by descriptor (Blit ADR 0202): its pixels as a sealed memfd over the Blit session's frame socket, and only the placement (`a=p`) on the terminal. `auto`, the default, does it where `BLIT_FRAME_SOCKET` and `BLIT_FRAME_TOKEN` name a session that takes the hello and nothing is between the console and Blit; inside `hold` the desktop says `hold` when `hold descriptors` says every display can take frames, and `off` otherwise. Leaving it, or a frame failing to go, places each such picture again on the terminal. The wallpaper never goes this way. Linux only |
| `console hud` | `on` while Blit's performance panel asks for this desktop's status (Blit ADR 0203), `off` otherwise: read off the frame socket where nothing is between the console and Blit, and asked of hold's server inside `hold`, which keeps what each display's Blit said. A Blit that speaks only the frame socket's wire version 1 never asks, and nothing without a frame socket ever does |
| `console status line...` | send the panel its status, each argument a line -- at most eight, each cut to 64 bytes on a character, a control character made a space -- as `STA1` on the frame socket, or through hold's server to every display whose Blit asked. Fails, sending nothing, while the panel is not asking. The desktop sends its eight lines once a second while it asks (`wm/hud.hibr`) |
| `console imgedit [on\|whole\|off\|auto]` | whether a window's picture that changed only in part is sent as that part, edited into the one already on the terminal with kitty's `a=f,r=1` (Gitea #404), rather than as a whole picture again. `auto`, the default, edits where the terminal answered the display's own probe; inside `hold` the desktop sets it from `hold edits`. A change over most of the picture, or edits adding up to more than a whole one, goes out whole: as a new picture with the old one deleted behind it, or, under `whole`, as an edit of all of it into the same picture, which is what a film's every frame then is. `auto` takes `whole` wherever the terminal can edit and nothing is between them; inside `hold` the desktop sets it from `hold frames`. One cell changing in a 640x400 picture is 2.2 kB a frame this way against 999 kB whole. Turned off, every picture that was edited goes out whole on its next placement. With no argument, which is in force, with `(auto)` after it when that is where it came from |
| `console imgcomp [zlib\|png\|off]` | how a still picture's payload is compressed: `zlib` is the kitty protocol's own `o=z`, `png` is `f=100` and smaller again, `off` sends the pixels. `zlib` by default, because a terminal that takes `f=24` and not `f=100` draws nothing and `q=2` means it cannot say so. A film's frame is never compressed, whatever this says: there the cost would be encoding rather than bytes |
| `console resized` | true once after the terminal changed size |
| `console clear` | blank the back buffer with the current pen, and forget every picture on the screen; whatever still wants one places it again |
| `console pen [fg [bg [attr…]]]` | the colours and attributes later writes use |
| `console pen -s`, `console pen -r` | keep the pen as it is, and put it back -- one slot, for drawing something lit without losing the caller's pen |
| `console pen fg under:COLOUR` | a background that keeps whatever colour each cell already has, or COLOUR where it has none (the terminal's default) -- for a glyph that draws only part of its cell, such as a frame's edge |
| `console pen fg bg framed`, `framed-thick`, `framed-slate`, `framed-rule`, `framed-raised`, `framed-pressed`, `line=COLOUR` | Blit's framing (SGR 51 and its kinds, ADR 0210): a line the terminal draws round the cell -- along its bottom edge alone for `framed-rule` -- in COLOUR (SGR 58) or the foreground; `framed-raised` and `framed-pressed` (51:6 and 51:7, Blit ADR 0237) are a key cap's bevel across the cell, its light edge in the foreground and its dark edge in COLOUR, the other way up when pressed; a terminal without it draws the text plainly |
| `console put row col text` | write into the back buffer |
| `console put -p pane row col text` | the same, inside a pane and clipped to it |
| `console put -r ...` | either of those with right-to-left text left in the order given, for text already reordered |
| `console fill [-p pane] row col h w [char]` | repeat a character over a rectangle, inside a pane with `-p` |
| `console line row col row col [char]` | a straight line of a character from one cell to another, both ends drawn, clipped to the screen |
| `console cursor row col` / `console cursor off` | where the cursor should be seen |
| `console flush` | send what changed; gives the byte count |
| `console shot [-f ansi\|html\|text] file [row col h w]` | write what is on screen -- the last flush -- or a rectangle of it: `ansi` the cells with their colours as a terminal draws them (`cat` it), `html` the same as a page, `text` the characters alone |
| `console key [ms]` | wait for a key, up to ms; gives its name. In a process that did not open the console -- one with no display, as an app's own process (ADR 0050), or a child forked while it was open -- it reads no key: it waits on the watched descriptors and the time and ends with none, `console woke` saying what is ready; with nothing watched and no time it refuses (status 2), rather than waiting for ever |
| `console key -e [ms]` | the same, and input that means nothing, as a key let go, ends the wait with no key, status 1 -- for a program that says how much it has read (`console consumed`), as the desktop does under a test |
| `console key -q [ms]` | the same, but not woken by a watched descriptor -- for a wait that is only running down the clock, with what is watched to be read afterwards |
| `console waiting` | true when more input is already there; never waits |
| `console resizing` | true while a resize is pending, without consuming it |
| `console reassert` | send the terminal's modes again and repaint everything on the next flush |
| `console mouse click\|drag\|motion\|off` | which mouse reports to ask for |
| `console mouse` | with no mode, which of them is in force -- what the console was asked for, since a terminal never says whether it obeyed |
| `console pixels on\|off` | whether a mouse report also says where the pointer is in pixels, on a terminal that can say (mode 1016) |
| `console pixels` | `on` while reports carry pixels, `cells` while they were asked for and the terminal cannot give them, `off` when nobody asked |
| `console pointer hide\|show\|shape` | the terminal's pointer: hidden, its own again, or a shape named as kitty names them (`text`, `crosshair`, `wait`...), all as OSC 22; given back when the display closes. Nothing is sent for the shape already in force |
| `console pointer can` | whether the terminal can hide its pointer, as it answered OSC 22's `?none`: `yes`, `no` (it knows shapes and cannot), or `unknown` (it does not know OSC 22, or has not answered) |
| `console pointer` | the shape asked for, `default` for none |
| `console pointer can lock` | whether the terminal can hold the pointer (Blit 0.2.42's `?7701`, Gitea #379), as it answered the mode request: `yes`, `no` or `unknown` |
| `console pointer lock on [row col]\|off` | hold the pointer, or give it back: `CSI ? 7701 h` or `l`, asked from the cell given -- the window that wants it -- so that inside `hold` the display showing that cell is the one asked. While it is held every mouse report is movement, `mouse rel ACT BTN DX DY` with the deltas signed in the terminal's raw counts -- `move none` for motion, `drag` with a button held, and a press, release or wheel with whatever movement came with it -- and the terminal giving it back, refused or on its own, arrives as the event `pointer unlocked`. Given back when the display closes, and on a fatal signal |
| `console pointer lock` | `on` or `off` |
| `console colours [auto\|24\|256\|16\|8]` | how many colours to send: as the terminal answered (XTGETTCAP `RGB` and `colors`, then `COLORTERM`, then its name -- `HIBR_COLOURS` says outright), or forced; with no argument, the depth in force. A colour is sent as the nearest the terminal takes |
| `console sent` | how many bytes the display's flushes have written to the terminal since it opened |
| `console signals on\|off` | whether ctrl-c, ctrl-backslash and ctrl-z raise signals or arrive as keys |
| `console darken [-s] [-t\|-b\|-l\|-u] row col h w [pct]` | shade what is already in the back buffer, a shadow: each colour scaled to `pct` percent, 55 by default, a palette colour resolved through the palette the terminal reported. `-s` marks each cell it darkens and leaves a marked one alone, so a shadow cast on every frame does not come out darker each time; any ordinary write clears the mark. `-t` and `-b` darken only the top or bottom half of each cell, as a half block, where the cell holds no text and no pane covers it; any other is darkened whole. `-l` and `-u` do the same with a thin edge, the left eighth (U+258F) or the top eighth (U+2594), for the Thin shadow. Under `console behind on` it skips cells a pane covers |
| `console tint [-p pane] row col h w colour pct` | blend a colour into what is already there at pct percent, its text still in its own colour and readable -- the rubber band's solid and translucent looks |
| `console outline row col h w colour tl h tr v bl br [title]` / `console outline off` | a rectangle composited over the screen at every flush and never written into the back buffer, so moving it costs only the edge cells that changed -- how the desktop drags a window by its outline |
| `console copy [auto\|on\|off]` | whether a pane moved whole is sent as a rectangle copy (DECCRA) where the terminal says it can; with no argument, `on` or `off`. `console copied pane` says whether that pane's last move was copied |
| `console behind on\|off` | while on, a write at absolute coordinates skips every cell a pane covers, so a wallpaper paints around the windows rather than over them |
| `console layer [NAME\|forget [R C H W]]` | begin a layer of a frame, for `translucent` (below): a write never blends with its own layer's earlier cells; a named layer drawn again on a later frame keeps what was beneath its cells when nothing under them was drawn since, and `forget` drops that, for every cell or for a rectangle |
| `console drawn` | how many writes have been made at absolute coordinates rather than through a pane; compared with itself a moment later, it says whether anything drew over the finished screen |
| `console bidi [on\|off]` | whether right-to-left text a script puts is drawn in display order; with no argument, status 0 when on. Follows `HIBR_BIDI` until a script says |
| `console bidi ltr\|rtl\|auto` | the direction a line holding right-to-left text is laid out in: left to right, right to left, or from its first strong letter, the default. The desktop sets its own, so a list row keeps the desktop's direction |
| `console shadow [-p pane] row col h w kind width inset [colour]` | a shadow the terminal draws itself (Blit's SGR 66, ADR 0211): each cell keeps what it holds and gains a line along its edge, kind 1 right, 2 right from a box's first row, 3 under, 4 under from its first cell, 5 the corner; width 1 or 2 pixels; inset 1 on a Blit frame glyph, 0 beyond a box-drawn frame. In `colour`, or the foreground. Any ordinary write clears it, so it can be cast on every frame |
| `console darkdefault fg bg` | the colours `darken` takes a cell drawn in the terminal's own default colours to be, so a shadow over it still darkens |
| `console fade PANE PCT COLOUR [bright]` | fade what a pane shows PCT percent of the way to COLOUR: a window without the focus. Once a cell, until something writes it again, so it is asked after every drawing of the pane, whole or in part, and never deepens. Cells a pane above covers are left alone, and so are those a picture is drawn in: over a pane's pictures below the text (kitty graphics) goes a tint of that colour instead, none with `bright`, which leaves them as they are, and 0 taking it off again; one with no background, on the pane's edge or over a picture, fades what is drawn in it and not what shows through, as a rounded corner needs |
| `console iconpen colour\|auto\|black\|white` | how Blit draws its colour icons in what is written next, SGR 68, until this says otherwise or the frame is flushed. Other terminals are never sent it through `hold` |
| `console translucent pct [colour [match]]` | how much of a picture drawn under the text shows through the writes that follow: a cell written with no background of its own -- or in `match`, a window's own face -- takes the picture's own colour there at `pct` over `colour`, a tint of it, scaled towards black with no `colour`, or `colour` itself where there is no picture. `off` ends it, and so does the next flush; with no argument, the percentage in force |
| `console termbg` | what the terminal says its own background is, and whether it said it: `#101418 answered`, or `#000000 assumed` by a terminal that answers nothing |
| `console shade colour [pct]` | the colour `darken` would make of a `#rrggbb` |
| `console clip text` | put text on the terminal's clipboard (OSC 52) |
| `console link url\|-` | make later writes a link (OSC 8), or stop |
| `console bell` | ring the terminal's bell |
| `console notify text` | ask the terminal for a notification (OSC 9) |
| `console watch fd` / `console unwatch fd` | let `console key` also wake when a descriptor is readable; a watched pipe that stays readable for two seconds with nothing reading it is no longer woken for, and the log says which, until it is read again |
| `console watch -i fd` | the same, but as input: it ends even a `console key -q` wait, as a key does -- an app process's request socket, so a request never waits out a held frame (ADR 0050); a plain `console watch` of a descriptor already watched keeps its class, and nothing is paid while none is marked |
| `console cells open fd` / `view NAME GEN H W [PANE]` / `forget NAME` / `clear NAME` / `again NAME` / `at NAME` / `touch NAME` | an app process's side of the cell record (ADR 0050, "The cell record"): with no terminal, writes through `-p NAME` land in a headless grid -- through `-p PANE` when given, the pane a Control Panel pane's code writes into -- `clear` empties it before each `_draw`, and `console flush` sends only the cells that changed, whole frames only; `again` sends the next one whole. The views are laid one under the next, so a write at screen coordinates lands in one: `at` answers the row a view starts at, and `touch` has the next flush look at a view drawn that way without clearing it first, a saver's next frame |
| `console cells bind NAME KIND WORDS...` / `fns NAME FNS` / `mark NAME\|-a\|-w MARK...` / `is NAME WHAT` / `names [-w]` / `any` / `pass TERMMS ANSWERMS INK FACE` / `pass -i` / `next` / `cur` / `back` / `draw NAME [LIVEMS]` / `drawn NAME` / `done [DREW]` | an app process's runtime frame, kept here: what each view is bound as and its frame state (new, waiting for its `_open`, shut, when given input), and a pass -- `next` hands out each view due as an array (name, height, width, callbacks, new, kind, words), `draw` holds a window drawn for output less than TERMMS ago (status 1) or clears it and sets its pen and origin, `drawn` answers its time in microseconds, and `done` sends the cells and answers `quiet MS`, `hold MS` or nothing for the wait after |
| `console cells own FD VIEW GEN PANE\|- ROW COL H W` / `drop FD [VIEW]` / `take FD` / `show VIEW [-a]` / `input VIEW` | the desktop's side: `own` binds a view to a connection (a pane's rectangle, or `-` for the screen), `take` reads what has arrived without ever waiting and answers `frames cells bytes` with lines `changed`, `uncovered` and `again` (status 1 when the far end has gone, 2 when the connection is broken), `show` writes the changed cells into the pane (`-a` all of them, from the kept grid), and `input` marks a view's channel as input until its next frame, so a key's echo is never held |
| `console watching` | the watched descriptors, a muted one marked `:muted` |
| `console woke fd...` | which of the descriptors named a wait has found readable since this was last asked about them, each cleared as it is told -- so a loop reads only what has something to say, one call for any number of descriptors; one not named is left for whoever asks about it |
| `console consumed` | how many bytes of input have become keys |
| `console keep chord...` | tell Blit the chords the desktop keeps from programs' windows, the whole set each time; status 1 where no Blit is there to tell -- see [mods/console/README.md](../mods/console/README.md) |
| `console imekeys action=chord...` | tell Blit which chords are an input method's actions (`cycle`, `back`, `teach`) in programs' windows, the whole set each time, none clearing it |
| `console keyboard [list\|current n\|gen]` | Blit's keyboards: `list` asks for them, `current n` switches, `gen` counts the lists received; with no word, the list as last received, status 1 before any has come |
| `console rate [ask\|gen]` | each display's refresh rate as Blit says it: `ask` asks, `gen` counts the answers; with no word, a line a display, `row col mhz` (`* * mhz` with one display), status 1 before any has come |
| `console keyphases [on\|off]` | with no argument, status 0 when this terminal speaks the kitty keyboard protocol and can report a key's events. `on` has `console key` report every event of a key -- a repeat and a release as well as the press, `console keyinfo` saying which; a modifier on its own, as `left-shift`, `right-ctrl` and the like; and `focus out` when the terminal takes the keyboard away -- and `off` the press alone. Status 1 where the terminal does not speak the protocol |
| `console modwatch MASK\|off` | watch the modifiers in MASK -- kitty's bits, alt 2, ctrl 4, super 8 -- for going up: the next time the last of them is let go, `console key` reports `modup`, once, and the watch ends. Answers `held` while they are down, `up` when they already were (the release was read before the watch began), and `none` where the terminal has not reported a modifier key of its own, so no release is known to come, where the caller keeps a pause in its place. `off` stops watching. The desktop's window switcher chooses on it (Gitea #391) |
| `console keyinfo` | the phase, code, base-layout key and modifier bits of the key just read |
| `console pane name row col h w` | define a region, or move one; a place or size that is not a whole number is refused |
| `console pane name` | its row, column, height and width |
| `console pane raise\|lower\|drop name` | restack a pane, or forget it |
| `console pane origin name row col` | where the pane's own coordinates start inside it, kept until changed: `origin w 0 1` makes column 1 the pane's first, so a window with no border has its content on its edge |
| `console faces` | the faces the terminal said it has, `NUMBER ID` a line (`1 hack`, `2 ibm-3270`) -- nothing when it did not say it selects faces, which is every terminal but Blit (Gitea #660) |
| `console face [n]` | the face later writes are drawn in, a number from `console faces`, `0` for the terminal's primary; with none, the face in force. See [Faces](#faces) |
| `console pane top name [on\|off]` | put a pane above everything: its cells are written only through it |
| `console pane list` | every pane, bottom to top |
| `console pane clear` | forget every pane |
| `console hit row col` | the topmost pane at a cell, or nothing |

Rows and columns count from zero. Every command that answers something --
`console flush`, `console key`, `console size`, `console gfx`, `console
shade`, `console hit` and the rest -- fills the result slot, so `n := console
flush` and `k := console key 1000` are how you read them without forking.
`console shade`, and the pane commands with `console hit` (see
[Panes](#panes)), work before `console open`, with no terminal at all:

```sh
need console
c := console shade "#ffffff"
echo "white, shaded: $c"
console shade "#ff8800" 50
```

```output
white, shaded: #8c8c8c
#804400
```

## Colour

A colour is a name, a palette number from 0 to 255, or `#rrggbb`:

<!-- not run: needs a terminal: the pen is used by what is drawn after it -->
```sh
console pen red                 # foreground only
console pen white blue          # foreground and background
console pen yellow default bold # and attributes
console pen 244                 # the 256-colour palette
console pen '#ff8800'           # true colour
console pen                     # back to the terminal's own
```

Names are `black red green yellow blue magenta cyan white` and the `bright`
forms — `brightred`, `brightwhite`. Attributes are `bold dim italic underline
blink reverse strike`, and any number of them may follow the two colours.

The pen applies to everything written after it, and the flush emits one SGR
sequence before each run that needs a different one, not one per character.

## Faces

A terminal that selects faces -- Blit, which says `Fnt` when asked by
XTGETTCAP (Blit ADR 0243) -- lists them, and a cell can be drawn in any of
them:

<!-- not run: needs a terminal that selects faces -->
```sh
console faces                   # 1 hack, 2 ibm-3270, ...
console pen white blue
console face 2                  # after the pen, which puts it back to 0
console put 3 4 'in IBM 3270'
console face 0                  # the primary again
```

The face is part of the pen: `console pen` puts it back to the primary, as
it does the line colour, so it is set after the pen. The flush binds one of
the terminal's nine slots to each face in use with FNT (`CSI slot;number SP
D`), the least recently used when all nine are taken, and selects it with
SGR 11 to 19, SGR 10 back to the primary. A cell keeps the face it was drawn
in, so binding a slot again changes nothing already on the screen. A terminal
that did not say `Fnt` is sent no FNT and no SGR 1x at all, and a face it did
not list is drawn in its primary, so a program needs no branch of its own
for either. A program in a terminal window and one inside `hold` keep their
faces too: the emulator keeps each cell's, and hold sends it to each display
that said it selects faces, and to no other.

## Keys

`console key` returns a name, never a byte:

```text
up  down  left  right  home  end  pageup  pagedown  insert  delete
f1 … f12  tab  shift-tab  enter  backspace  escape
ctrl-a … ctrl-z  ctrl-space
```

Modifiers prefix the name in a fixed order — `ctrl-`, then `alt-`, then
`shift-` — so `ctrl-right`, `shift-down`, `ctrl-alt-f5`. `super-` goes in
front of all of them, `super-c` or `super-ctrl-up`: only a terminal that
speaks the kitty keyboard protocol can send it. The console asks
(`CSI ? u`) when it opens, and a terminal that answers is asked to tell
chords apart, report every key with its release, its base key and its text
(`CSI > 31 u`: flags 1, 2, 4, 8 and 16), and given its own flags back at
`console close`. Every key such a terminal sends is named exactly as the
old form of the same key would be, so a program reading names sees no
difference but `super-`; a key that carries text with no ctrl, alt or
super held is that text, so AltGr's characters, a capital under caps lock
and a keypad digit are what the layout says rather than a guess from a US
table; caps lock and num lock never change a name, and a key's release is
not reported unless `console keyphases on` asks for it. A chord is named by its base key where the terminal gives one,
so Ctrl+C is `ctrl-c` on any layout. A Super pressed and let go with nothing between is a key of
its own, `super` (Gitea #516); with a key or another modifier between it is
that chord's. A printable character
comes back as itself, including multi-byte ones: `é` is one key, and the
space bar is `" "`, not `space`.

Two arrive with more than a name:

```text
mouse press left 3 12    the action, the button, then row and column
paste some text here     everything between the paste markers
```

A lone escape is reported as `escape`, but only after 50 ms with nothing
following it — otherwise there would be no way to tell it from the start of an
arrow key. Over a link slow enough to split a sequence across that gap, an
arrow key can arrive as `escape` and then its letters; this is the same trade
every terminal program makes. A terminal that speaks the keyboard protocol
sends escape as a sequence of its own, and that one is reported at once.

`console key 1000` waits up to a second and gives nothing back if the second
passes. `console key` with no argument waits forever. Either way a terminal
resize ends the wait early, so a loop that draws on a timer also redraws
promptly when the window changes:

<!-- not run: needs a terminal: it waits for a key -->
```sh
k := console key 1000
if console resized; then relayout; console clear; fi
```

## Keeping up with a burst of input

A frame that takes longer to draw than the gap between two reports -- a drag
across a large terminal, a held wheel -- leaves the reports queued, and a
program that draws once per report goes on replaying them after the hand has
stopped. `console waiting` answers, without waiting, whether the next report
is already there; skip the frame while it is, and draw once it is not:

<!-- not run: needs a terminal: it reads keys and draws -->
```sh
while true; do
  k := console key 1000
  handle "$k"
  console waiting && continue   # more already queued: this frame is stale
  draw
  console flush
done
```

The desktop does exactly this for drags and the wheel, with or without a
modifier held: a burst of a hundred drag reports draws a handful of frames,
not a hundred.

## Keys that would be signals

By default ctrl-c interrupts a full-screen program the way it interrupts
anything else, and the console puts the terminal back on the way out. A
program that should be left only through its own quit can have those keys
instead:

<!-- not run: needs a terminal: it changes how the terminal treats keys -->
```sh
console signals off     # ctrl-c, ctrl-\ and ctrl-z arrive as keys
console signals on
```

## The mouse

Nothing is reported until it is asked for, because reporting takes the
terminal's own text selection away from the person watching:

<!-- not run: needs a terminal: it asks the terminal for mouse reports -->
```sh
console mouse click     # presses and releases
console mouse drag      # and dragging
console mouse motion    # and every movement
console mouse off
console mouse           # which of those is in force now
```

Reports arrive through `console key` like any other key:

```text
mouse press left 3 12        the action, the button, then row and column
mouse release left 3 12
mouse drag left 9 40
mouse wheelup 4 4            the wheel has no button; wheeldown, wheelleft, wheelright
mouse ctrl-press left 6 6    modifiers prefix the action
mouse super-drag left 9 40   super too, where the terminal reports Super's own keys
```

Row and column count from zero, the same as `put`, so a click can be used as a
position directly. A program that wants the pointer more finely than a cell
asks with `console pixels on`; then every report carries one more field, the
pixel it was at, counted from zero, or `-` where the terminal cannot report
pixels -- so what a program reads has one shape either way:

```text
mouse press left 3 12 101,53     cell 3,12, pixel 101,53
mouse press left 3 12 -          the terminal reports cells only
```

The console asks the terminal whether it reports pixels (a DECRQM mode
request for 1016, fenced by the device attributes) and turns them on only
when it says so and a cell's size is known; the cell is then worked out
from the pixel, so it is the same cell a cell report would have named.
Inside `hold` pixels are always available, since hold turns a cell report
into the middle of its cell.

A program that draws a pointer of its own -- a game -- can hide the
terminal's with `console pointer hide`, and should first ask
`console pointer can`: no common terminal hides its pointer by an escape
(kitty, foot and Ghostty take OSC 22 shapes, none of them `none`), so the
answer is `no` or `unknown` almost everywhere, and hiding there does
nothing. Inside `hold` each display is sent what its own terminal can take:
`none` only where that terminal said it can hide, its own pointer elsewhere,
and `hold pointers` says which is which.

A game that turns with the mouse wants the pointer **held**: kept where it
is and reported as movement, so turning has no edge. `console pointer lock
on` asks, `console pointer can lock` says whether the terminal can -- only
Blit, from 0.2.42 -- and the reports that follow are `mouse rel ...` until
`console pointer lock off` or the event `pointer unlocked`, which is the
terminal ending it: it refuses one while the session does not have its
focus, and may take the pointer back on its own. Inside `hold` the lock goes
to the display that can hold a pointer and shows the cell `console pointer
lock on row col` named -- the window that asked -- or, with no cell, the one
used last; `hold locks` says which displays can, and
a held display's movement reaches the program with no offset added.

A held pointer's report carries signed offsets, which no ordinary key or
click does, so one arriving while the console holds no lock -- after the
lock ended, on one display while another still held it -- is dropped whole,
and the terminal is told again to let the pointer go, at most twice a second
and logged. More generally, an escape the console cannot decode is skipped
whole rather than a byte at a time, and a device control string, privacy
message or start of string that is not an answer to something it asked is
taken whole too: none of them can reach a program as typed text (0.99.416).

<!-- not run: needs a terminal: it waits for a click -->
```sh
k := console key
case "$k" in
  "mouse press"*)
    set -- $k
    console put "$4" "$5" "X"
    ;;
esac
```

## Panes

A pane is a named rectangle. Writing through one uses the pane's own
coordinates and is clipped to its edges, so a program does not have to check
whether text fits:

<!-- not run: needs a terminal: it draws on the console -->
```sh
console pane body 2 2 20 40
console put -p body 0 0 "this is clipped at forty columns, however long it is"
console put -p body 99 0 "this row is outside the pane, so nothing is drawn"
```

Panes are bookkeeping, not windows — they hold no content of their own. They
are stacked, though: `console pane raise`, `lower` and `drop` reorder them,
`console pane list` gives them bottom to top, and `console hit row col` names
the topmost one at a cell, which is how the desktop knows what was clicked.
Layout policy belongs to the program; the pane just saves it the arithmetic.

```sh
need console
console pane body 2 2 20 40
console pane side 0 0 5 10
console pane list
console hit 3 5
console pane raise body
console pane list
console hit 3 5
console pane body
```

```output
body side
side
side body
body
2 2 20 40
```

One pane can be above all of them, whatever the stack says: `console pane top
name` makes its cells writable only by drawing through it (`-p name`). Text
at absolute coordinates, another pane's drawing, a fill and a `darken` all
leave them alone, a picture that owns its cells is placed as the parts on
either side of it, and `console hit` names it even with a pane raised over
it. The desktop's menu bar is such a pane, which is what lets a window be
dragged across the bar and go under it. `console pane top name off` gives
the cells back; the screenshot chooser does that while its band is drawn.

```sh
need console
console pane bar 0 0 1 80
console pane top bar
console pane body 0 0 20 40
console pane list
console hit 0 5
console hit 3 5
```

```output
bar body
bar
body
```

## Wide and combining characters

The module uses the same width tables as the line editor. A wide glyph takes
two cells, and overwriting either half clears both, so half a character is
never left behind:

<!-- not run: needs a terminal: what matters is the bytes it sends -->
```sh
console put 1 0 "漢字ab"   # 漢 occupies columns 0 and 1
console put 1 1 "X"        # writing over its right half
```

sends `\e[2;1H X` — a space where the orphaned left half was, then the `X`.

A combining mark takes no cell of its own and stays with the character it
belongs to, so `e` followed by U+0301 is one cell holding `é`, and the text
after it is not shifted.

## Getting the terminal back

This is the part that matters more than the drawing. `SIGINT`, `SIGTERM` and
`SIGHUP`, and a crash -- `SIGSEGV`, `SIGBUS`, `SIGABRT`, `SIGFPE`, `SIGILL` --
restore the terminal — alternate screen off, cursor back, raw mode
undone — and then re-raise the signal, so the shell still dies of whatever
killed it. `mod drop console` and shell exit do the same. Only the process
that opened the console does this: a child forked from it inherits the
handler and leaves the terminal alone, since a background process setting
the terminal's modes would be stopped by `SIGTTOU`.

`console open` with no terminal to draw on fails with status 1 and a message; it
does not hang and does not half-open. So a script that might be run from cron
can simply check:

```sh
need console
console open || { echo "needs a terminal" >&2; exit 1; }
```

```output
hibr: console: no terminal to draw on
needs a terminal
```

## What it does not do

There is no terminfo — see
[0019](adr/0019-the-console-display-assumes-xterm.md) for why, and what that
costs. `TERM` is read only as a last resort, after the terminal has been
asked, for how many colours to send and which picture protocol it speaks. There is no scrolling region, no line-drawing character set beyond
whatever Unicode you write yourself, and no input line editing: that is the
line editor's job, and a full-console program that wants a prompt should draw
one itself.

---

[← documentation index](README.md)
