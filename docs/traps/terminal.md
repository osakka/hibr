# Terminals, keys and the mouse: faults already met

Here: escape sequences, decoding keys, sizes, the emulator. Search for the word you are working on.

- **`ed_pos` counts prompt rows**, so anything that can put a newline or an
  escape sequence in a prompt has to be accounted for there.
- **Mouse reporting is off until asked for, and the enable is easy to forget.**
  The console shipped with the mouse *decoder* written and the *disable* in its
  leave sequence, but nothing ever sent the enable -- so clicks produced
  whatever the terminal does by default and the decoder never saw a report.
  `console mouse click|drag|motion` turns it on; off stays the default because
  reporting takes click-and-drag text selection away from whoever is watching.
- **Never write a string's length by hand.** `sizeof x - 1` on a named
  constant, or `strlen`. Counting escape sequences by eye has now cost two
  bugs: a truncated `\e[2J` in the console's enter sequence, which left the
  alternate screen unclear; and a four byte read past the end of the mouse
  disable string, which ASan caught only because the mouse decoder was being
  fed malformed reports at the time.
- **Visual mode takes in the character under the cursor.** vi's `v` is
  inclusive and a naive start-to-cursor range is one character short, which
  looks right on a long selection and wrong on a short one. `V` is whole lines
  and does not need it.
- **A full-screen redraw must cost what changed, not what is on screen.** The
  console module keeps a front and a back grid and emits the difference: a
  blank first paint an erase a row since 0.99.313 (it was 2095 bytes, every
  cell), 8 for one changed character, and **zero** for a flush with nothing
  new. Each move is the cheapest of an absolute one and a relative one, in
  the console and in hold's renderer alike, and a blank run is an erase
  where the terminal gives it the same colour (Gitea #353): one absolute
  move per gap was 37% of what a scrolling terminal window cost a held
  display. Two things that look like optimisations are not —
  re-sending the pen every flush, and moving the cursor over a one-cell gap.
  A cursor move is three bytes and the character it skips is one, so `cn_near`
  redraws gaps of up to two cells rather than jumping them.
- **The cursor advances on its own after a character is drawn.** Track the
  column *after* the glyph, not the one it started at, or every cell gets a
  spurious `\e[C` and the text spreads out one column at a time.
- **`cn_key` must not consume the resize flag.** `select` returns `EINTR` on
  `SIGWINCH`; treating that as an error, or swallowing the flag to report it,
  leaves the application unable to learn that the terminal changed size. The
  wait ends early and `console resized` still answers.
- **A mouse report has four fields or five.** `press`, `release` and `drag`
  carry a button — `mouse press left 6 20` — and the wheel does not:
  `mouse wheelup 6 12`. Reading the position from a fixed argument works for
  one shape and silently reads the wrong field for the other, which is why the
  wheel did nothing at all. The action may also carry a modifier
  (`ctrl-press`), stripped with `${act##*-}`. One place parses it.
- **A child needs a session and a controlling terminal, not just the fds.**
  Without `setsid` and `TIOCSCTTY` a shell started on a pty has no terminal,
  runs no line editor and calls itself non-interactive — which reads as the
  program being broken rather than the pty being half-made. And a master
  whose child has gone reads `EIO`, not zero; that is the one place a pty is
  not a pipe.
- **`console size` before `console open` reads the real terminal.** It used
  to answer a fabricated 24 rows beside a real `ed_cols()` width, so half the
  answer was true — which is worse than either, and hid a pty resize working
  correctly for most of an hour.
- **A terminal test must not end with `q`.** `tests/apps.py`'s `run()`
  finishes by sending `q`, which a focused terminal passes to its program
  -- and any key snaps a scrolled-back view to the live screen, so a
  scrollback test saw nothing scrolled. Pass `end=None`.
- **A CSI parameter's own sub-parameter is separated by `:`, not `;`.** A
  modern program sends `4:0` to turn underline off and `4:1` upward to pick
  a style, in place of the plain `4`/`24` pair an older one uses -- and
  `strtol` on `"4:0"` reads `4` and stops at the colon, silently turning
  underline on instead of off. Once that happened, everything typed after
  stayed underlined until a full `SGR 0` reset arrived, which is what
  running a program built with a modern terminal-styling library inside a
  hibr terminal window looked like: everything underlined. `tm_ppush`
  marks a colon sub-parameter (`t->ps`) and `tm_sgr` reads it; nothing else
  sent here uses one.
- **`ioctl(fd, TIOCGWINSZ, …)` can answer 0x0 for a real terminal's first
  moment.** Seen on some terminals right after a new window opens, before
  it has settled on a size -- asked that early, the console read "no
  terminal at all" and fell back to a fixed 80x24 that only an actual
  resize ever corrected afterwards. `cn_size` retries a handful of times,
  milliseconds apart, before giving up; a terminal that already knows its
  size answers on the first try and never sees the wait.
- **`console mouse motion` is not a cheap upgrade from `drag`.** Drag
  (XTerm mode 1002) reports movement only while a button is held; motion
  (mode 1003) reports *every* movement, button or not -- a continuous
  stream of escape sequences for as long as the mouse moves anywhere on
  screen, whether or not anything in hibr cares. Switched on for the
  Control Strip's own hover highlight, it broke a real terminal's
  shift-drag copy convention (built to bypass only clicks and drags, not a
  flood of plain movement) and made the desktop's own rubber-band
  selection lag well behind the pointer, processing stale hover reports
  queued ahead of the actual drag. Reverted; the strip lost hovering with
  no click, kept the wheel (which carries its own position) and the
  keyboard (`alt-s` then the arrow keys). A feature that needs to know
  where the pointer is without a click is not free just because the
  desktop's own script-side gating (redraw only when something changes)
  is cheap -- the cost that mattered here was between the terminal and
  hibr's own input decoding, before any of hibr's own code ever ran.
- **`console flush` already re-fits the grid to the terminal's real size
  on every call (`cn_fit`, called from inside `cn_flush` itself), so a
  black screen surviving an indefinite wait is not a stale-size problem
  -- something already re-checks the size continuously.** A `dt_run`
  self-heal that re-reads the size and calls `console reassert` once at
  startup was shipped reasoning from a stale-size theory, then confirmed
  live on a real Mac to not fix a black screen that only a real resize
  ever revealed -- which is consistent with `cn_fit` already trying, and
  failing the same way, on every one of the many flushes between open
  and the eventual manual resize. The size is very likely already
  correct; what a real resize does that hibr's own `console reassert`
  apparently does not is make the *terminal* repaint what it was already
  correctly told, which points at an alternate-screen-entry rendering
  quirk in the terminal application itself, not at anything hibr computes
  wrong. Not yet root-caused; isolating the console module from the
  whole desktop (`hibr -c 'need console; console open; console put 5 5
  hello; console flush; console key 8000; console close'`) and knowing
  the exact terminal application are the next two things to check before
  touching `dt_run` a third time.
- **A drag is drawn only when it has caught up with the mouse.** dt_run
  skips the frame for a drag or wheel report while `console waiting` says
  the next one is already there. Without it each report was a full frame,
  and a frame slower than the report rate queued them: the window kept
  moving for a second after the mouse stopped, and Redraw Skip, a fixed
  count, could only thin it. The idle marker carries the frame count
  (`Term.frames()`), so a test can count frames instead of timing them.
- **Restart Desktop never closes a terminal on the way out.** A pty master
  survives `exec` only because nothing closed it: `term close`, `pty close`
  and `tt_drop` all kill the program. `dt_restart` writes the state, closes
  the console and execs; it must never pass through `dt_close`, `exit` or
  any `_close`. A pty is opened without `O_CLOEXEC` on purpose -- adding it
  would make every restart hang up every shell. After the exec the input
  count `console consumed` restarts at zero, so `DT_INBASE` carries the old
  one into the test idle marker, or every pty suite would wait for ever.
- **Every loop that waits on `console key` must drain everything watched,
  not only what its own author thought of** (Gitea #323, 0.99.271). The
  saver's and the lock's wait (`dt_saverkey`) called each window's `_idle`
  for the ptys, and not `dt_tickers` -- which is where the sound, network
  and Bluetooth watchers, the control socket and the polkit agent are read.
  So the first event on any of them ended every wait at once until a key:
  a desktop nobody was looking at, which is a desktop whose saver is up,
  spun at 82% of a core for weeks. It looked like a mystery because only
  the unwatched desktops did it, and they were unwatched because they were
  duplicates nobody knew about. The console now stops waking for a
  watched **pipe** that stays readable with nothing reading it, and logs
  the descriptor, so the next such mistake costs a log line rather than a
  core -- but a guard bounds the cost and does not fix the loop. A new wait
  loop runs the tickers. **And the guard looks as every wait begins, quiet
  ones too** (2026-11-27): it looked only before a listening wait, and an app
  process drawing for output alone waits quietly through its hold first, so
  each look came after a hold the writer had spent filling the pipe again --
  Boxer's core, a byte a frame, showed the same 5 bytes every look from a
  pipe read empty every pass, was muted at 2 s, and its window kept a stale
  frame until something else woke the process. A guard that judges "nobody
  reads" has to look on both sides of where the reading happens.
- **Nothing between a terminal and a program may hold a lone escape for
  the next read.** `hold`'s mouse rewriter buffered ESC until the next byte
  said whether it began a report, so the escape key did nothing until
  another input came, and then `ESC` and a click's `ESC[<...M` arrived as
  one read the console decoded as alt-escape plus text: the click was lost.
  `hd_mtrans` now passes on a read that ends in ESC or `ESC[`; only a
  report already past `ESC[<` is worth waiting for. GNU screen 4.09 does
  the same whenever its program has mouse mode 1000/1002 on, with no
  timeout at all, which cannot be fixed from inside -- so `cn_dec` reads
  `ESC ESC` followed by more as an escape and then the rest, not as
  alt-escape. Found by driving a held desktop inside screen through a pty
  and clicking, not by reading the code: every click registered, and only
  a click after escape went missing.
- **An emulator that redraws loses what it does not draw.** `hold` sends
  each client cells from its own `"terminal"` emulator, never the program's
  bytes, so an escape that draws nothing -- OSC 52, setting the clipboard
  -- died there, and no copy made in a held desktop (which is every
  desktop) reached any clipboard. Measured with an unheld run of the same
  copy as the control, the only thing that told a broken path from a
  broken probe. The emulator keeps OSC 52 (`clip`, interface version 2) and
  hold forwards it to every client. Anything else a program sends for the
  terminal rather than the screen needs the same treatment -- and it did:
  the bell, notifications (OSC 9, 777), the title and links (OSC 8) all
  died in hold until 0.78, found the same way, against an unheld control.
  Interface version 3 adds `pass`, `title`, `linkat` and `linkuri`; a link
  is a number per cell (`tm_cell.link`, `cn_cell.link`), its address kept
  once per terminal, and every renderer closes an open link at the end of
  its frame.
- **A console write must not ask the kernel anything.** `cn_put`, `cn_fill`,
  `cn_clear` and `cn_darken` each began with `cn_fit`, which reads the
  terminal's size with `ioctl` -- and `cn_fill` calls `cn_put` per cell,
  so one wallpaper was 1920 system calls a frame. Writes use `cn_fitq`,
  the size the last fit found unless `cn_wgen` (bumped by SIGWINCH) has
  moved; `cn_flush` still does a full `cn_fit` every frame, which is what
  the trap about `console flush` re-fitting relies on.
- **A mode that takes the keyboard over ends on anything it has no use
  for.** Keyboard move and resize, a file drag, the Control Strip's arrows:
  each used to swallow every key until its one way out, and their notes
  time out, so a mode nobody noticed ate what was typed. Now a click ends
  them, and so does any other key, which then goes where it would have.
- **A window with `_mouse` never gets `_click`.** The window manager
  hands a press to `_mouse` when the app has one, for a drag or a
  selection, and calls `_click` only for apps without it. Mail's compose
  window had both, and its `_mouse` ignored anything outside the body: a
  click on To, Cc, Subject or a button did nothing from 0.99.24 on, unseen
  because the suites tabbed between fields. An app with both passes a
  press it does not want on to its own `_click`, as `panel_mouse` and
  `fpick_mouse` do; and a test clicks where a person would.
- **A redirection on a `console` command used to reach the display.** The
  console drew on, and selected on, whatever number stdout had -- so
  `console flush > /dev/null` sent a whole frame to the void, and
  `console key 1000 > /dev/null` returned *at once*, because a regular
  file is always ready to read. Both read as the console being broken and
  were a shell redirection doing exactly what it says. Since 0.99.77 the
  console dups the terminal to a descriptor of its own at `console open`
  (`CN_FDBASE`, 120, close-on-exec, clear of 0-9, of a `{var}`
  redirection's 10 upward and of a process substitution's 60) and closes
  it at `console close`. Measurement scripts written before that are worth
  re-reading: one of them timed a film at 0.05 ms a frame because every
  flush went to /dev/null.
- **`console key` returns on a resize as well as on a key**, so a program
  that waits in one long call ends the moment anything resizes it -- which
  is what a second display joining a held session does. Wait in a loop.
  A test whose held program exited "with status 0" the instant a second
  client attached was this, not hold dropping the session.
- **A map indexed by one grid's width must carry its own, because a SIGWINCH
  lands between two statements.** `cn_ownsync` allocates the pane-ownership
  map for the grid as it stands, and `cn_skip` bounds-checked the *current*
  grid before indexing it -- but `cn_fitq`, called from inside `cn_put`,
  acts on a resize in the middle of a frame. A terminal resized larger
  therefore left the map smaller than the grid and the index ran past the
  end of its own allocation: **a live desktop died on signal 11 the first
  time its terminal was resized**, the supervisor restarted it, and because
  a terminal's program is a child of the process that died, every window
  came back with its shell gone. The map keeps `cn_ownr`/`cn_ownc` and
  checks against those; a cell outside it is one the screen has just grown
  into, which no pane owns, so it is painted. No suite can be made to hit
  that window on purpose, so this class of bug is found by reading the
  lifetime of every cached size against what can change it mid-frame -- and
  anything else that caches a grid's dimensions wants the same look.
- **An emulator with no pty of its own answered into nothing** (Gitea #370,
  0.99.303). `tm_reply` wrote to `t->pty`, and hold's emulator has none --
  hold owns the program's pty itself -- so every question hold's emulator
  answers locally (a cursor position, a status, a mode request) was dropped,
  for the whole life of hold: a held program's `CSI 6 n` waited for ever.
  Nothing showed it because the questions about the *real* terminal (device
  attributes, the kitty queries) are passed on to a client and answered from
  there. Found only because the console's new 1016 question is answered by
  the emulator itself. It keeps the answers now (`t->rq`, `tm_api` 9's
  `reply`) and the server writes them after each read. Anything new the
  emulator answers reaches a held program through that, and nothing else.
- **An OSC ends at BEL or at `ESC \`, and a pattern that knows only one
  eats the stream up to the next** (0.99.311). Two bell checks removed every
  OSC with `\x1b\][^\x07]*\x07` before looking for a bell; the day the
  display began asking OSC 22 `?none` -- which ends `ESC \` -- that pattern
  ran from the question to the bell and removed the bell with it, and the
  check read as hold dropping it. Strip `\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)`.
- **A press with the drag key is a click until the mouse moves**
  (`DT_ALTPRESS`, 0.99.371). Alt and a press in a window body starts a
  window drag, so before then an alt-click never reached any app; now a
  release where the press was, with no drag report between, goes to the
  app as a press and a release with `alt` in its modifiers. That also means
  an alt-click on a scrollbar or a field reaches `_mouse` rather than the
  widget's own press path -- harmless today, and the place to look if an
  alt-click ever does something odd.
- **A wait on `console key` ends empty on SIGCHLD.** A child's exit is an
  EINTR, which the console answers as "no key" -- so a single long
  `console key 4000` in a process with children returns at once and loses
  nothing but its wait. Wait in a loop of short calls (console.py's fork
  check, 0.99.556), as `console key` returning on a resize already says.
- **A terminal that reports releases makes a pause a stand-in, and a key
  that is held repeats** (0.99.607). The switcher chose after a 700 ms
  pause because no terminal used to say a modifier went up; Blit says it,
  so `console modwatch` reports `modup` and the pause stays only where no
  modifier key of the terminal's own has ever been seen (`cn_modseen`) --
  armed on the protocol alone, a terminal that sends chords without
  modifier events would have held the switcher 8 s. And the other half:
  a held chord's `:2` repeats arrive as presses, and a capture's "give it
  to ...?" answers no to any key but y, so the repeat of the very chord
  being given cancelled it -- the capture drops the taken key's repeats
  (`DT_KEYCAPLAST`). A capture lives as long as its held note
  (`dt_noteheld`): a low note gone in 2.5 s, or filtered away, left a
  capture armed for ever that took some later key. A pane's row-working
  key holds what follows for the pane's answer, order only (`DT_RVHOLDO`),
  since the capture is told back by the pane's own process.
- **A printable key arrives as itself.** `console key` reports space as
  `" "`, not `space`, and a letter as the letter; only keys with no glyph
  have names. Both games shipped matching `space` and did nothing on it.
- **An escape sequence's prefix and intermediates are part of it.** The old
  parser stripped `?`, `>` and `!` and dispatched on the final byte alone,
  so Claude Code's `CSI > 4 ; 2 m` (a keyboard option) became SGR underline
  and stayed on, and its kitty-keyboard `CSI ? u` / `CSI > 1 u` became a
  cursor restore that threw text across the screen. `vt.c` is now Paul
  Williams' DEC state machine and dispatches on prefix, intermediates and
  final together; anything new belongs in the right one of `tm_csi`,
  `tm_csiq`, `tm_csigt` or `tm_csiin`, never matched on the final alone.
  `tests/term_diff.py` compares against tmux, and follows xterm where the
  two disagree -- tmux is a reference, not the specification.

**A character of no width is not always an accent** (0.99.628). The width of a
control character is 0, and what has no width was joined to the character before
it, then sent with it: an `ESC ]52` inside a mail wrote the clipboard. What a
program is given to draw is anybody's text. `cn_ctl` in `mods/console/grid.c` is
the one place that says no; a new way of sending text on asks it, or `cn_plain`.

---

[← the subjects](README.md) · [← documentation index](../README.md)
- **A signal handler installed without `SA_RESTART` loses text on its way
  out.** A change of size cut short whatever `write` it met, stdio threw the
  buffer away and said "Interrupted system call" (0.99.637). `select` and
  `poll` end on a signal whatever the flag says, so a wait for keys still
  wakes with it set.
