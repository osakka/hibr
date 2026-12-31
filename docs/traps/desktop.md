# The desktop: faults already met

Here: windows, menus, panes, widgets, settings, drawing only what changed. Search for the word you are working on.

- **A live display cannot be sampled mid-frame.** `tests/mon.py` reads the
  process table from a *paused* monitor, because a running one redraws during
  the capture and only changed cells are sent -- so the reconstruction can hold
  one row from before a re-sort and the next from after it. That reads as an
  ordering bug and is not one. It passed alone and failed once after the other
  suites, which is how a flake announces itself.
- **`read` assigns at end of file and still fails.** Both halves: the variable
  becomes empty *and* the status is 1, including for a last line with no
  newline. Return 0 there and `while read` never terminates; skip the
  assignment and a loop that clears a variable by reading into it spins.
  The corollary bit the Task Manager: a file with **no trailing newline** fails
  the same way with the content already in hand, so `read -r x < f || continue`
  is wrong for one -- `/proc/<pid>/task/<pid>/children` ends without one, and
  reading it that way found every process's children to be none at all, so
  "this desktop" showed the desktop alone and nothing else. Test the variable,
  not the status.
- **`pkill -f` matches the command running it.** The testing rules say this
  about the harness; it is just as true of a shell command. `pkill -9 -f
  "desktop.py"` inside a command whose own line contains `desktop.py` kills
  itself, and the result is an empty output and a status of 1 that looks like
  the test failing. Kill by pid, or match something the killer does not
  contain.
- **An app is told a click in the coordinates it draws in.** Not in some
  separate body coordinate system offset by one: an app that draws its keypad
  at pane row 4 is told a click at pane row 4. Two systems is one too many,
  and both of the first two apps got the conversion wrong in opposite
  directions before this was fixed.
- **An app's state belongs under the window id, never in a global.** Two
  windows of the same app share every global it has: two terminals become one
  shell mirroring itself keystroke for keystroke, two browsers cannot be in
  different directories, two calculators hold one sum. The terminal's version
  was worse than it looked -- both windows resized the one grid to their own
  size on every frame, so the garbled characters were the same bug wearing a
  different hat. Every callback is handed the id; everything remembered goes
  under it.
- **An app keeps what it needs, rather than reading the window manager's
  table.** The browser stashes the visible row count in `_draw`, which is the
  only thing told it, instead of computing it from `DT[$id]["h"]` — which also
  walked straight into the `local id=$1 vis=$((DT[$id]...))` trap, since `id`
  is not set while `local`'s own arguments are being expanded.
- **An app that manages other windows calls the window manager, not its
  table.** `dt_ids`, `dt_title`, `dt_hidden`, `dt_raise`, `dt_new`, `dt_min`,
  `dt_del`. Reading `DT` depends on how the window manager happens to be
  written today, and the first app that tried it landed in the
  `local id=$1 vis=$((DT[$id]...))` trap for its trouble.
- **A window list is in creation order, not stacking order.** Stacking order
  reshuffles the list every time something is raised, and raising things is
  what a window list is for — so the row you meant to click moves out from
  under you. `"${!DT[@]}"` gives creation order because the maps are ordered.
- **The bar has a pane of its own since 0.99.129, and seven places read
  `console pane list` meaning "the windows".** Giving the bar a pane is
  what makes its cells its own -- the wallpaper paints behind it, and a
  frame on which nothing it shows has changed need not draw it, worth about
  380 us of a settled two-window frame (1027 us against 645, medians of
  four runs; the run-to-run spread is 300 us, so take medians). What that
  exposed was an assumption spread across the window manager: `dt_draw`'s
  own draw loop, a workspace switch, the restart's saved stacking order and
  four "the topmost pane becomes the focus" idioms all read that list and
  every one of them meant windows. One of them set `DT_FOCUS=bar`, which
  `dt_intile` then refused as not an int, once per frame, in the log, with
  the tiling and the menus' dimming wrong behind it. `dt_wpanes` is the one
  reader now; a second non-window pane needs no eighth change. **Before
  adding a pane that is not a window, grep for who reads the list.**
  Two things stay outside the bar's own gate, and both are traps this file
  already records in other clothes: the **shadow**, because it falls on the
  row *below* the bar and those cells are not the bar's to keep -- any
  ordinary write clears what `darken -s` marked, so a gated frame stopped
  re-casting it and the shadow vanished during a drag, which the drag
  oracle caught rather than a person; and the clock's **`dt_want`**, moved
  out of the drawing -- it is `dt_clockhook` in `menubar/clock.hibr` now,
  registered with `dt_barhook` and run every frame before the bar's gate --
  because gating a drawing takes with
  it whatever asks for the next frame from inside it -- Cursor Blink, the
  icon rescan, `about_dirty`, and now this, the fourth time.
  And the gate's own first version read `[ -z "$DT_FORCEDRAW" ]`: that
  variable's **default is the string `0`**, so the test was false for every
  desktop and the gate never fired at all -- measured as the bar drawing on
  four of four identical frames. Every other reader compares it against 1.
- **The menu bar belongs to the window manager, not to a window.** Menus
  follow focus, which is System 7's model and the reason it maps onto a
  window manager at all. An app declares them with `<app>_menus` calling
  `dt_menu`/`dt_item`/`dt_sep`, the same prefix contract as `_draw`, so an
  app without menus shows the desktop's. **Every bar reads File, Edit, the
  app's own menus, Window** (0.99.93, Gitea #120): an app opens its menus
  with `dt_menu "File"` and calls `dt_editmenu` before its second menu --
  once per bar, so never twice -- and `tests/540-examples.t` fails an app
  that does not, because this is a rule nobody notices breaking one app at
  a time. Ten of the twenty-three apps opened with their own menu and had
  Edit shuffled to the end for five releases. A window whose app declares no
  `_menus`, **or which has no app at all** -- a bare `dt_new`, which most of
  `tests/desktop.py`'s own fixtures are, and is why Window is the third menu
  there -- gets `File > Close` and Edit from `dt_menus` itself, in
  one branch rather than a File in each of twenty-four files -- which also
  gives every dialog one, deliberately: Close is a real action on each of
  them, and a bar that changes shape between one window and the next is
  one nobody can learn.
- **Nothing is reserved while the menu bar is shut, and no key is fixed.**
  F10 or escape opens it -- the Menu Bar and Menu Bar Also actions, set in
  `DT_KEYS` like Copy (alt-c), Cut, Paste and every other, since 0.77 --
  and only then do letters mean anything. A key the desktop acts on goes
  in `DT_KEYS` with a name in `DT_KEYNAME` and a place in `DT_KEYORDER`,
  and is tested with `dt_keyis`; never a literal key in a `case`. Direct
  modifier shortcuts were first considered and rejected, and then arrived
  through the Shortcut Key (`DT_MOD`, Gitea #326), a `mod-` placeholder
  that ADR 0057 removed in 0.99.509: a shortcut is the chords it is
  written as, one or several space-separated (`alt-c`, `f10 escape`),
  compared through `dt_keyin`, and a terminal keeps
  ctrl with one letter (`DT_TERMCTRL`, on by
  default) -- ctrl collides with everything a terminal window will need. A desktop that
  eats ctrl-c is a desktop nothing can run in. The one exception
  (`DT_TERMKEEP`, now the Shortcuts in Terminals row, 0.71, on by default
  since 0.72):
  a terminal declines, in `term_key`, a key `dt_keyassigned` says the
  desktop or an app launcher holds -- and only a chord or a function key,
  never a plain one, never ctrl with one letter -- so the desktop's own shortcuts
  run. A window's Pass Every Key (`TW[$id]["passall"]`) undoes it for that
  window, which a desktop running inside a terminal needs.
- **`dt_sub` hangs off the menu being declared, not the last one created.**
  After one `dt_end` the most recently created menu is the submenu that just
  closed, so a second `dt_sub` attached itself to the first submenu — and it
  looks almost right until you notice an item has gone missing from the
  parent. `MB_CUR` is the answer, and everything that adds a row uses it.
- **A window menu is always last, and always there.** An app with its own
  menus must not be able to hide the only way to move or close its window.
  With nothing focused its items are dimmed rather than removed: a menu that
  changes shape between one moment and the next is one nobody can learn.
- **Two menu items cannot share a letter.** Calculator and Clock both start
  with a C, so `dt_akey` walks the label for the first letter nothing has
  taken. An item that cannot be reached is worse than one with no shortcut.
- **An app is a prefix, not a command.** The window manager calls
  `<app>_draw`, `<app>_key`, `<app>_click`, `<app>_open` and `<app>_close`,
  asking `command -v` once which exist. One function answering a verb was
  tried first and every app swallowed every key, because a `case` that matches
  nothing succeeds and a successful `key` means "handled" — so `q` stopped
  quitting whenever a clock had focus. A prefix makes that impossible rather
  than merely documented.
- **The bar measured its own titles two different ways, and the default one
  was wrong.** `dt_layoutm` -- the *mirrored* layout -- has always used
  `str width`; `dt_layout`, which is what almost everyone runs, counted
  `${#t}`. So a menu title holding a glyph wider than a cell laid every
  title after it out one column short, and `dt_mhit` reads those very
  numbers to answer a click. `dt_bar` then measured the same thing a third
  time, in characters again, to work out `DT_MENUEND`; it reads
  `MB[i]["tw"]` now, which already holds it. And the application name was
  `${t:0:11}` into a fourteen-**column** slot, so a wide glyph drew over
  the clock -- `dt_cut` measures. A rule that lives in three places is a
  rule kept in one of them.
- **A function defined twice in a script silently replaces the first.** The
  desktop's drop handler was called `dt_drop`, which is also the function
  that draws the open menu, so every frame "drew the menu" by dropping
  whatever was being dragged. Nothing errors; it simply stops working.
  `tests/540-examples.t` now fails on any name defined twice in an example
  or an app.
- **A test of anything that saves must have somewhere of its own to save.**
  The desktop writes its settings on every change, so the panel tests were
  one run away from changing the owner's theme, and a test that changed it
  made the next test start from it. `tests/screen.py` gives each run its own
  `XDG_CONFIG_HOME` and `XDG_STATE_HOME`.
- **And it must not end before the program has answered.** The desktop
  answers a key before its idle marker, so `t.keys` is enough for anything
  the desktop itself draws -- but a *program* in a terminal window answers
  on its own time, and the teardown keys go to it. Under a full gate's load
  the `qy` arrived first and the row read `qyhi` where the test wanted
  `hi`, which reads as the terminal losing what it was typed rather than as
  the test being early: it failed a release gate and passed every run
  alone. `run(..., until=...)` waits for text, or for a function given the
  screen, before quitting. Anything that reads what a program printed wants
  it.
- **A column that cannot show its content may be a column with cut content,
  not a narrow column.** Task Manager's Name column had always sized itself
  to whatever the window left over, and every long name still read cut --
  because on Linux the scan reads `/proc/<pid>/stat`, whose `comm` the kernel
  keeps in `TASK_COMM_LEN`, so `systemd-journald` is *stored* as
  `systemd-journal` (Gitea #171). Reported as "the name field does not
  expand", which is the shape worth remembering: **when a width complaint
  survives widening the window, measure the data before touching the
  layout.** `argv[0]` has the rest, asked for in the **scan** and not in the
  drawing, or sorting by a column disagrees with what the column shows --
  and asked for only when `argv[0]`'s basename *extends* what comm gave,
  because a process may rename its own argv (this shell does, for every part
  of the desktop): a window's comm is `term:Terminal:1` against an argv of
  `desktop [Terminal 104]`, and without that guard the row reads
  `desktop [Terminal 104]`, a name from one string under a heading built from
  another. macOS never had it, since `ps -axo comm=` answers a full path.
  Two things fell out of fixing it. **Sizing a second column to its content
  takes the room from the first**: Owner growing to fit `systemd-network`
  took seven of Name's fifteen columns and made the default window worse than
  before the fix, so the column that has something to say needs a floor
  (`TK_NAMEMIN`, comm's own 15 -- never show less than the kernel would have)
  and the other gives its content width back below it. And **the default
  window was the one place the fix could not be seen**: at `16 50`, `namew`
  worked out to exactly 15, the width comm had already cut the names to. A
  release whose point is longer names has to open a window that can show one.
- **A process has two names, and they are different lengths on purpose.**
  `pt_rename(short, long)`: the **argv region** is what `ps` reads and is as
  long as the command line it overwrites, so the readable sentence goes
  there; the **kernel's own name** (`/proc/pid/comm`, `prctl(PR_SET_NAME)`)
  is `HIBR_COMM` -- `TASK_COMM_LEN`, 16 bytes, 15 usable -- and it is what
  `top`, htop's default column, `pgrep` and `killall` read. Passing the same
  string to both is what made every part of a desktop unreadable where a
  person actually looks: `hibr [hold: bli`, `desktop [deskto`,
  `desktop [Termin`, each cut mid-word (Gitea #168, asked for twice).
  Three rules for the short one, each with a reason rather than a taste:
  **role first**, because what a person scanning `top` wants is which of
  these is the desktop and which is watching it; **no brackets**, because
  `ps` wraps a defunct process's own name in brackets and a name holding
  them reads `[hibr [desktop]] <defunct>`; and **the handle last and never
  dropped** -- a window's id is what `desktop ctl windows` lists it under,
  so it is what still identifies the thing once the title has been cut.
  `dt_shortname role [inst] [handle]` is the only place that counts bytes,
  `title -s` and `hibr_title2` pass both, and `HIBR_PROCNAME` carries the
  short one to a child beside `HIBR_PROCTITLE`. An instance that *is* the
  role is left off: the session is called `desktop` by default, so
  `desktop [$sess]` showed the owner `desktop [desktop]` every day.
- **`str pad` has no `-l`.** It pads on the right only, and given `-l` pads
  the literal text `-l`. To right-align in a window, put the text at
  `w - ${#t}`: the face is cleared before every draw, so nothing needs
  padding over.
- **A game steps on the clock, never on frames.** Frames also arrive with
  every key, so a snake moved once per frame sprints while an arrow is
  held, and one moved only on idle frames freezes while it is. Step while
  `$EPOCHREALTIME` says a period has passed, and ask for the next frame with
  `dt_want`; its request lasts one frame, so a paused or hidden game costs
  nothing.
- **`ret` ends the function on the spot, the same as `return`.** They share
  one flag, so `ret ""; return 1` never reaches the `return` -- `ret` has
  already stopped the function, with status 0, which is what `x := f`
  then sees no matter what follows it. `dt_mhit` signalled a miss this way
  and a click on empty menu-bar space opened whatever the bar had last
  looked up, because `x := dt_mhit ... || dt_mclose` never took the `||`
  branch. A miss needs a bare `return 1` and nothing else -- `:=` has
  already cleared the slot before the call, so there is no `ret ""` to
  write. `return 0` right after a successful `ret` is the same dead code,
  just harmless, since `ret` already leaves status 0.
- **A pty test's last screen is whatever was drawn before the quitting key
  was read, not after.** `dt_run` never redraws once `DT_QUIT` is set, so
  the frame a test's `t.screen()` reconstructs is one iteration behind the
  key that ended it -- which is why an open menu, or a note that a later
  key would clear, still showed up in a final screenshot: nothing ever drew
  the frame where it was gone. Adding Quit's confirm box broke this the
  other way -- an extra key (`y`) meant an extra frame, and the box itself
  became the thing frozen in the last screenshot instead. Draw once more
  only from inside the path that clears the box, right before the confirmed
  command runs, not unconditionally after the loop -- an unconditional
  redraw there also closes a menu that a different, one-key quit (Quit on
  the hibr menu, still `dt_quit` directly, deliberately not this box) had
  left open for exactly that same one-iteration-behind reason.
- **`dt_want`'s own contract is "one frame", and nothing enforces that
  besides the caller actually stopping.** `dt_want` has no memory of who
  asked or why; a caller that checks the wrong condition just keeps
  re-arming it forever. `term_draw`'s own `[ "$DT_FOCUS" = "$id" ] &&
  dt_want 30` shipped checking "is this terminal focused" instead of "was
  a key just sent to it" -- true for as long as a terminal has focus at
  all, not for one frame after its echo. A permanently focused, completely
  idle terminal held the whole desktop at a ~30ms wake cadence instead of
  `DT_TICK`'s 2000ms, forever: measured directly (an instrumented `dt_draw`
  timed with `$EPOCHREALTIME`) at a continuous ~30 full redraws a second
  with nothing happening at all, dropping to one every two seconds once
  `term_key` records its own last-key time and `term_draw` checks that
  instead. Idle is the state a real desktop spends most of its time in, so
  a `dt_want` that never actually goes back to sleep costs far more than
  its own frame-time overhead suggests -- it costs whatever the *desktop's
  own idle baseline was supposed to be*, continuously. Anything calling
  `dt_want` needs to ask "did the specific thing I'm waiting for just
  happen", never "am I the kind of thing that sometimes needs this".
- **A flag a verb does not implement is a flag nothing refuses.**
  `console put` has taken `-p pane` since panes existed; `console fill`
  never did, and its usage line did not mention one either -- so five
  callers passing `-p` read their own positions **two words late**: the
  row from the literal `-p` (`atoi`, so 0), the column from the pane's
  *name* (0), the height from the column, and the **glyph from the
  height**. Contacts' list divider, `fill -p w2 1 34 16 1 "│"`, was
  therefore one row of 34 columns at the top left of the screen filled
  with the text `16`, which is a window drawing over the menu bar -- and
  staying there, since the bar repaints only when its own key changes
  (Gitea #208, 0.99.174). Two things to copy. **The sweep is one
  command**: `grep -rho "console [a-z]* -p"` against the verbs that
  actually handle `-p` in `console.c` says in one line whether any other
  verb is being passed a flag it ignores. And the symptom named
  everything except the cause: the menu table was dumped and was
  perfect, the bar's own writes were logged and were correct, the
  wallpaper, the icons and the Control Strip were each turned off and it
  survived, and the script's stdout was redirected to a file and caught
  nothing -- what found it was the **pens** (`DT_DIM` on `DT_FACE`, a
  *window's* colours in the bar's row) and then five lines of console
  calls with no desktop at all. **When a draw lands where no code could
  have put it, read the pen: it names the caller.**
- **A window's own content is drawn through its pane, never straight at
  screen coordinates.** Every window's `_draw` writes through
  `console put -p "w$id" ...`, a named offscreen buffer the console module
  tracks damage against on its own; `dt_wall()`'s raw, un-paned `img draw`
  at the root screen is the one narrow exception, because the wallpaper
  *is* the background everything else composites onto, not a window's own
  content. A Control Panel pane's own image preview was drawn the raw way
  once, reasoned to be safe "by analogy to dt_wall()" -- it was not: img
  draw has no pane-targeted form at all (it only ever reaches the display
  through the abstract `dp_api`, which panes are not part of), so the
  preview wrote straight at the window's absolute position instead, and it
  corrupted the real screen the moment a new wallpaper was applied while
  that same pane's own preview was open -- most likely the two racing over
  the same region with no pane of its own for either to track damage
  against. Reverted to a plain-text render into the pane (an ASCII density
  ramp, ordinary `console put -p`), the same as everything else on that
  pane already was. **Do not draw a window's own content straight at
  screen coordinates, ever, reasoning by resemblance to `dt_wall()` or
  anything else that already does -- if a pane cannot render something
  today (colour cells, in this case), that is a real gap in the console
  module's own API, to fix there, deliberately, not a reason to reach
  around the pane system for one call.**
- **A submenu created mid-build occupies a real index in the same array
  the top-level bar menus live in**, so "the next index" is not "the next
  bar menu": `dt_appmenu`'s own `dt_sub` (a folder of apps --
  Accessories is the common one) allocates a new `MB[]` entry the moment
  it runs, interleaved between whichever bar menus were declared before
  and after it. With a submenu sitting between the hibr menu and
  Edit, right arrow on an item with no submenu of its own (About hibr,
  say) used `MB_OPEN + 1` and landed on that submenu by plain index
  arithmetic, opening it regardless of what was actually highlighted.
  `dt_mbar` searches by each menu's own `bar` flag instead of assuming
  position.
- **A window's centred title was centred in the wrong space.**
  `DT_TITLEALIGN=center` centred the title within the room left over
  *after* excluding the button cluster, not across the bar's true full
  width -- pushing it off-centre by about half the cluster's own width, in
  opposite directions depending on `DT_BTNSIDE`. Both sides were wrong;
  only `left` was reported, because `right` is the default and the offset
  reads as a design choice until you see the other side. `tc` is computed
  against the bar's own width now, then clamped into the same safe range
  the button cluster already keeps clear.
- **A "skip" setting's own number must mean the count it names.**
  `DT_DRAWSKIP`'s loop compared `skipn` against `DT_DRAWSKIP - 1`, so the
  shipped default of 1 ("Redraw Skip (1)" in the Control Panel) actually
  skipped zero frames -- the number never meant what the label said, an
  off-by-one found only because a real user asked "shouldn't this start
  from zero?" and was right. Renumbered 0-9, default 0, so the mechanism
  and the label finally agree.
  **And a number with no unit is what let that live.** `Redraw Skip (1)`
  can be read as a count of frames or as a mode, so it looked right while
  the loop skipped nothing -- where the row below it has always read
  `Frames For Output (70ms)` and could not be misread. It says `(none)`,
  `(1 frame)` and `(4 frames)` now (Gitea #212, 0.99.179). The same
  ambiguity later made a *saved* 1 unreadable: with the default at 0 for
  155 releases, nothing in a settings file can tell a stale default from a
  deliberate choice, and the only honest way to find out was to **ask the
  person whose file it was** rather than migrate on a guess.
- **A watched pty's own readiness must never cut the Alt/Escape
  disambiguation window short.** `cn_key`'s decoder cannot tell "the user
  pressed plain Escape" from "the user pressed Alt-something and only the
  ESC byte has arrived so far" until either the next byte shows up or a
  short window passes -- the same ambiguity every terminal program has.
  The window was a single 50ms `cn_wait`, and `cn_wait` returns the same
  code (2) whether that call timed out or a *different*, watched pty
  (any open terminal window's own program) merely had something to say --
  the original code treated the two identically, so a terminal running
  anything at all (even an idle shell that occasionally writes something)
  could collapse the real 50ms budget down to whatever that unrelated
  pty's own event timing happened to be, deciding "Escape" before the
  combination's second byte was ever read. Reported live as "I cannot
  change shortcuts in the Control Panel -- the popup appears, but
  pressing a key does nothing" for `alt-ctrl-x` specifically, a
  combination that needs both bytes read together. `cn_key` now tracks a
  real `CLOCK_MONOTONIC` deadline for the disambiguation and only commits
  to "Escape" once wall-clock time, not merely the appearance of *some*
  event, has actually run out.
- **A cancelled key-capture must say so.** `dt_event`'s "press a key to
  rebind this shortcut" capture treated a lone Escape as silent cancel --
  no `dt_note`, nothing -- which reads as "my keypress did nothing" both
  for a genuine Escape and for the disambiguation race above, since
  either way the "Press a key for X…" box simply vanishes with no
  explanation. `escape)` clears `DT_KEYCAP` and `dt_notep low "Cancelled"`
  now says why.
- **`dt_win` reduces `h`/`w` by 2 before calling an app's own `_draw`**,
  to exclude both border rows/columns -- an app's own layout math must
  not subtract border space a second time. Task Manager's own gap under
  its graphs was exactly this: `vis=$((h - 3 - graphh))` assumed three
  rows needed subtracting (top border, bottom border, header) when only
  the header (1) does, since the borders are already excluded by the
  time `_draw` sees `h`. Fixed to `h - 1 - graphh`.
- **A window title that now carries variable content must be matched by
  a prefix in tests, not the exact string.** Files' own title changed
  from a fixed `"Files"` to `"Files [$dir]"` (`fb_retitle`, collapsing
  `$HOME` to `~`); every existing test asserting the literal border
  `"┤ Files ├"` broke, and two of them (a `--resume`/`--session` pair
  running with `$HOME` overridden to an unrelated tempdir, so no `~`
  collapse applies) kept failing even after the obvious fix, because
  `dt_win`'s own title truncation (`[ ${#t} -gt room ] && t=...`) cut the
  long absolute path off mid-string before the exact match could ever
  land. `sc.find("┤ Files [")` -- a prefix guaranteed to survive
  truncation -- is the right assertion once a title's content depends on
  something a test does not fully control.
- **A menu item's command is kept as words, not a string.** `dt_row` used
  to join its arguments into `MI[..]["cmd"]` and `dt_mdo` ran `$cmd`, split
  again -- so a dropdown value with a space in it ("2:05 PM", from the
  clock format list) reached its callback as two arguments and silently
  matched nothing. The words are stored as `a0..aN-1` with `argc` now,
  the same shape `DT_OPENCMD` and notification actions use -- but an
  empty word is still dropped, because the Control Strip's dropdowns pass
  an empty window id that splitting always made vanish, and passing it
  through set the cursor style to nothing. Anything else that stores a
  command to run later should keep words the same way.
- **A saved setting outlives the default that wrote it.** `dt_save`
  writes every variable in `DT_KEEP`, not only the ones the user changed,
  so the first save freezes every *current default* into the settings
  file, and a later change to that default in code never reaches anyone
  who has ever saved anything. That is how a 2000ms default tick went on
  running at 200ms for its own author. Changing a default is not enough to
  change behaviour: either the setting stops mattering (what the tick got)
  or the person changes it, since nothing migrates a saved value (ADR 0054).
  A settings file is data, `desktop.json`, and nothing the desktop writes for
  itself is ever sourced. Never change `dt_load` to re-apply a default
  unconditionally. A key
  default is set only when a session has not set it already (`${..+x}`),
  which is how `tests/screen.py`'s `load()` gives every suite `q` to quit
  with now that the desktop has none.
- **A theme and a colour scheme are JSON files, not scripts**
  (`programs/desktop/themes/`, `programs/desktop/colours/`, ADR 0028). They
  are the one thing a person configures that is not hibr, because they are
  what people hand each other: a script would run as whoever applied it.
  `cp_colourread` and `cp_themeread` refuse a file whole on any bad value,
  so a broken one is missing from the list, never half applied -- and the
  reader builds the entry in a local map and stores it only once every
  value has passed: the first version stored as it went, so a theme that
  failed on its frame was still applied, blanking the settings after it.
  A list that is read again starts from an empty map, or every name read
  the first time is skipped as already seen and the list comes back empty.
- **The Control Panel picker is one row per pane plus one per heading, and
  until 0.94 it did not scroll.** Fifteen panes in three groups need 18 rows, and the
  window's default height of 20 left 18 -- the bottom row drew over the
  border. The default is 26 now and `panel_draw` stops at the window's
  edge. Since 0.94 the list scrolls on its own (`PW[..]["ltop"]`), with
  its own scrollbar, brought to the selection only when the selection moves
  (`lseen`) -- so a sixteenth pane is fine, and a wheel-scrolled list does
  not snap back on the next frame. A test that clicks a pane by a row worked
  out from the pane order is therefore only right while that pane is on
  screen: adding one to the middle of the list pushed Shortcuts off the
  bottom and the click landed on nothing, which reads as the picker being
  broken. Click a pane that is still visible, or scroll first.
- **A list that scrolls asks three questions, and all three answers live in
  `widgets/scrollbar.hibr`.** `dt_scrollfit` keeps a top in range and
  brings it to a selection, `dt_scrollsel` clamps a selection to its list
  (0 to n-1, where a top clamps to n-vis -- two different bounds, which is
  why it is its own call), and `dt_scrollmove` turns a key or a wheel
  direction into a new top, with status 1 for a key it does not own so the
  caller can go on to its own. All three are pure: the offset itself
  belongs under the window id in the app's own map, so two windows of one
  app cannot fight over it. Four files had each written their own answers
  out, which is how **one wheel notch came to mean a different distance in
  each of them** -- 2 rows in About and a Control Panel pane, 2 in the
  wallpaper picker, 3 in Task Manager and the notification history, not a
  choice anybody made. `DT_SCROLLWHEEL` is that number now (3), and the
  reason it has a name is so it can only be one number. A new scrolling
  list calls these rather than writing the comparisons again, and a pane
  or an app sourced **on its own** in a fixture has to source the widget
  too -- the Control Panel picker's own wheel fixture did not, and read as
  the wheel doing nothing.
- **A setting an app keeps is a setting the Control Panel shows.** Every
  `dt_keep`, and the desktop's own `DT_KEEP`, has to appear in a file that
  registers a pane, or `tests/540-examples.t` fails; the few kept values
  that are state rather than choice (where the Control Strip sits, the
  wallpaper picker's last folder) are named there with their reason. An
  app's pane is one of the files the app brings (`# part:`), so it is
  installed and removed with the app and the picker lists what exists;
  `cp_absent` is for an app that is installed and not loaded this session.
  That rule used to read "an app's pane is always listed ... so the
  picker's order is the same whatever is installed", which was written
  when every app shipped, and after 0.99.194 it meant eight rows saying
  *"YouTube is not loaded"* on every fresh desktop (Gitea #271). A pane's name must
  not be an app's prefix: `panel_draw` asks `dt_has "${pane}_draw"` to
  choose a pane's shape, and a pane named `about` would find the About
  app's own window callback. That is why they are `abouthibr`, `filesview`,
  `taskmgr` and `terminal`.
- **A running desktop's errors go to its log, not the screen.** `dt_open`
  sends stderr to `desktop.log` in the state folder so an error cannot
  scribble over the drawing -- which also meant the suites' check for shell
  errors, reading only the terminal, was blind to every error a desktop
  made. `Term.close` reads that session's `desktop.log` as well now, and the
  first run with it found a leaked global, three reserved keys that were
  never reserved, and a stream of `/proc/NNN/stat` noise. The same goes for a
  person: what went wrong in a desktop is in
  `~/.local/state/hibr/desktop.log`, not on the screen.
- **`local x` hides a name without creating it.** So "does this variable
  exist" is the wrong question for whether a function may assign it: under
  `strict vars` every `local m n a; ... m=1` in the desktop was first refused
  as creating a global. `asg_local` asks the scope frames instead -- this
  function's and every caller's -- whether the name was declared local there.
- **A window's pane has the frame at row 0 and column 0, so content starts
  at row 1, column 1** -- and `h`/`w` already exclude both borders (the
  `dt_win` trap above). A new window drawn from `0 0` comes out one row up
  and two columns left with each row's own first columns clipped away, and
  the symptom is not "the window is offset": it is that **every row lost
  whatever it began with**, so a ladder lost the mark on each rung, each
  detail line lost its indent, and the footer lost the number it opens
  with -- three unrelated-looking bugs in composing text, none of them real
  (Gitea #207). The tell is that a *count* at the start of a line goes
  missing as well as a glyph; before chasing the composition, print what is
  handed to `console put` and compare it with the row on screen.
- **A spin makes no voluntary context switches.** The idle checks
  measured wakes by `voluntary_ctxt_switches`, and a loop that never
  blocks never switches voluntarily, so a desktop pinning a core read
  as 0 wakes a second -- quieter than a healthy one. An exited terminal
  window did exactly that and passed. Anything checking "idle" must
  read CPU time (`/proc/<pid>/stat` fields 14 and 15) as well.
- **A pty master whose program has exited is ready for ever.** Watched
  with `console watch`, it wakes the desktop on every pass. A window
  that outlives its program -- to show the exit status -- must
  `console unwatch` the descriptor when it first sees the program gone,
  not only in its `_close`.
- **A Control Panel pane draws into a window the panel has already
  cleared.** `dt_wclear` removes every clickable region in the window, and
  the pane list's rows are registered before the pane is drawn, so a pane
  calling it leaves a list only the keys can reach. A window of its own --
  a dialog, the wallpaper picker -- clears; a pane never does.
- **A new key encoding is decoded by rebuilding the old one, never by a
  second table of names** (Gitea #326, 0.99.273). The kitty keyboard
  protocol sends `CSI code ; mods u` for escape, alt and ctrl chords once a
  program pushes its disambiguate flag, and every binding, every app's
  `_key` and every program in a terminal window knows those keys only by
  the names the old bytes gave them. `cn_csiu` rebuilds the bytes a legacy
  terminal would have sent -- an ESC in front for alt, a control byte for
  ctrl, the shifted character for shift -- and hands them to `cn_dec`, so a
  name cannot drift; only `super-`, which has no legacy form, is added in
  front. Two things in it are traps waiting: the modifier field carries
  **caps lock (64) and num lock (128)**, which must be masked or nothing
  matches the day caps lock is on; and a shifted punctuation key arrives as
  its *unshifted* code (the shifted one needs flag 4, which Blit does not
  offer), so `cn_ushift` guesses a US layout and says so. And the shortcut
  side has one rule: **a chord is put in one order by `dt_keynorm` and a
  shortcut's chords are matched by `dt_keyin` only**, which every
  comparison goes through -- `dt_keyis`, `dt_keyassigned` (the terminal's
  Desktop Shortcuts Win), `dt_keyowner`, `dt_appkeyed`. The `mod-`
  placeholder was translated in three places before ADR 0057 removed it,
  which is the one-rule-in-two-places trap; a `mod-` chord still saved
  somewhere matches nothing (`dt_keynorm` answers `?mod-...`), never a
  plain key. **A plain key in a shortcut's list is looked at only after
  the focused window declines it** (`dt_keyplain`): Menu Bar is `f10
  escape`, F10 before any window and Escape after, so vi keeps Escape --
  the reason Menu Bar Also existed, and why folding it needed the rule.
- **A program the desktop keeps running is that program and nothing else**
  (Gitea #339, 0.99.285). The watchers were `setsid sh -c` with a second
  `sh` looping `cut`/`sleep` over `/proc` to die with the desktop, a
  `sleep |` to hold bluetoothctl's input open, and `grep --line-buffered`
  to pass whole lines. Three `sh`, two `grep` and three `sleep` under every
  desktop, each a workaround for something hibr already does. `pty spawn
  -x` puts the program on a pty whose master is close-on-exec, so the
  desktop is the only holder and the kernel hangs the program up however
  the desktop ends. The pty is its input, which never ends, and a terminal
  is its output, which is line-buffered. `dt_watchlines` does the
  splitting and the filtering. `-x` matters: a master another child
  inherits is still open after the desktop dies, and the hangup never
  comes. And a terminal window's pty must **not** have it, since Restart
  Desktop keeps those across the exec. On a pty a program colours its
  output, and bluetoothctl's `[CHG]` arrives with escapes inside the
  brackets, so the escapes come off before anything matches. The check is
  the process tree, not the behaviour: bt.py and sound.py fail on any
  `sh`, `grep`, `sleep` or `cut` under the desktop.
- **A watched descriptor must be read whether or not its window is drawn.**
  `term_draw` was the only reader of a terminal's pty, and a minimised or
  away window is not drawn, so a program still writing kept the fd readable
  and `dt_run` spun at 100% with no voluntary sleeps. `dt_idle` calls
  `<app>_idle` for every undrawn window each frame; anything else an app
  watches with `console watch` needs the same, or must unwatch while unseen.
- **The menus are rebuilt only when something says they are stale**
  (`dt_draw`): `DT_MENUIN` empty, focus changed, or a menu or context menu
  open and `dt_menustale` saying so (Gitea #109; the gate was `console
  consumed` until then). Anything new that can change what a *shut* menu
  bar shows -- a title on the bar, the focused app's name -- has to clear
  `DT_MENUIN` so the next frame rebuilds.
- **A glyph the desktop draws is named, never written.** `wm/glyphs.hibr`
  fills `GL` -- `GL[vline]`, `GL[tl]`, `GL[spark3]` -- from one of four
  sets (`DT_GLYPHSETS`: unicode, `$'\u2502'` with the Unicode name beside
  it, ascii, nerd and blit), chosen by `DT_GLYPHSET`; drawing code reads `${GL[name]}`, and a loop that draws
  many cells takes it into a local first. Three things stay literal, on
  purpose: the icon an app or pane picks on its `dt_app`/`cp_pane` line, a
  list that is itself a choice of characters (wallpaper glyphs, the
  notification icons), and punctuation in prose. `$'\u'` and `$'\U'` did
  not work in hibr until this needed them -- the backslash was dropped --
  and are bash's, tested against it in `910-dollar-unicode.t`.
  `tests/540-examples.t` fails on a non-ASCII character in a desktop code
  line outside those places -- 0.95 to 0.99 had let •, ☐, ☑, ★, ⏎ and …
  back into Write, Stickies, the Clipboard and the file dialog, one
  convenient literal at a time.
- **A key capture must not take the key that moves on.** The Shortcuts
  pane takes the very next key after a row is activated, and from 0.77,
  when no key was reserved any more, that included the arrow pressed to go
  to the next row: the owner's Menu Bar ended up on the right arrow, which
  is looked at before any window, so right opened the menu bar everywhere
  and the open menu then took up, down and left -- every arrow gone from
  every app, with nothing on screen to say why. `dt_keynav` names the keys
  that move around the panel and answer a dialog (unmodified arrows, enter,
  tab, space, backspace, delete, home, end, page keys, escape); during a
  capture one of them ends it unchanged and then does its usual job, and
  `dt_keyfix` puts a saved binding on one back to its default at load.
  With a modifier any of them is a fine shortcut.
- **A colour the desktop draws is a theme's, never a literal.** The seven
  theme colours and the seven roles (`DT_DIM`, `DT_SELINK`, `DT_GOOD`,
  `DT_WARN`, `DT_BAD`, `DT_INFO`, `DT_WELL`) cover everything an app draws;
  87 literals tuned for midnight became them in 0.85. The only `#rrggbb`
  left in drawing code is a game's own art -- Bricks' brick rows, Snake's
  board, Mines' purple 4 -- which, like an app's icon, is the thing itself.
- **A remote transfer is a job, never a wait in the loop.** `wm/remote.hibr`
  runs each `dav` transfer through `dt_job "dav:..."` (it was a `( ... ) &`
  subshell polled by `dt_remotepoll`, which now only watches open remote
  copies), and the job runner hands its result to the callback. A job's body
  prints its summary on standard output, so anything else it runs that
  prints -- `dav put` gives the new ETag -- must go to `/dev/null`, or the
  first line read as the count is an ETag.
- **A test of anything asynchronous waits for the note, not the effect.**
  The file appearing on the server came a frame before the desktop had
  polled the job and drawn "Saved", so a screenshot taken on the effect
  showed the earlier note; wait for the text the user is meant to see.
- **A suite's helper that runs hibr outside `Term` can also *wait on*
  whatever desktop the machine is running.** `tests/appmgr.py` runs `apps` as
  a plain subprocess, so it inherited `HIBR_HOLD` from the shell it was
  started from -- and `apps remove` asks a running desktop whether any of its
  windows belong to the app (`cat_windows` -> `desktop ctl windows`), which
  looks for its socket at `$TMPDIR/hibr-ctl-$UID/<session>.ctl`. With a held
  session whose control socket was still **listening but no longer
  accepting**, the connect blocked -- `desktop ctl` bounds the answer with
  `read -t 5` and leaves the connect unbounded (Gitea #180) -- and the suite
  died on its own 120-second limit, in a check about removing an app, which
  reads as the manager being broken. A *stale* socket file is harmless, since
  `connect` then fails at once with ECONNREFUSED; listening-and-not-accepting
  is the case that hangs. The suite has its own `TMPDIR` now as well as
  `HIBR_HOLD` stripped, and both are needed: the session name **defaults to
  `desktop`**, so stripping the variable alone reaches a differently wrong
  desktop rather than none.
- **A ticker that adds a note must ask for a frame.** `dt_tickers` runs
  after the frame is drawn, so a note queued there waits for whatever
  frame comes next -- and with nothing else happening, the note's 2.5
  seconds had passed before it was ever drawn: the reminder went off and
  only the flag in the bar said so. `cv_alarms` calls `dt_want 30` after
  each note.
- **A socket redirection honours `{var}` like a file's.** The `/dev/unix`,
  `/dev/tcp` branch of `rd_do` went straight to `dup2` onto the
  redirection's own descriptor and never looked at `r->var`, so `exec
  {fd}<>/dev/unix/path` silently put the connection on stdin and left `fd`
  empty -- found writing `desktop ctl`. Any new kind of redirection target
  has to handle `{var}` the way the file branch does.
- **`exec` with only redirections makes them permanent.** `exec 2>
  /dev/null {fd}<>...` to quiet a failing connect silenced the rest of the
  script; save stderr first (`exec {e}>&2 2> /dev/null`), then restore it.
  Walked into again in 2026-11 by the app runtime's own connect, which
  threw away every app process's standard error -- found only because a
  test looked for a line the app had logged and the log had nothing.
- **A redirection's saved copy belongs to the shell, never to a child**
  (2026-11-19). `rd_save` took a plain `dup`, inheritable at the lowest
  free number, so every program run inside a function or a `{ }` with a
  redirection -- and every `exec prog <file` -- held the shell's copy of
  what the redirection replaced: `f < /dev/null` running `ls` showed the
  script's own standard input at fd 4, and an app process started from the
  desktop held its terminal. bash keeps the copy at 10 or above, closed on
  exec, and so does hibr now (`tests/999-redir-saved.t`, against bash). A
  plain external command never showed it, since its redirection is made in
  the child -- which is why it survived so long: the shape that leaks is the
  one a desktop uses everywhere.
- **A capability the desktop reaches through a per-app callback is a
  capability most apps will not have, and the count is the measurement.**
  `wm/input.hibr` takes Copy, Cut and Paste before any app's `_key` is
  called and `dt_edit` acts only through the focused window's own
  `_copy`/`_cut`/`_paste`, so whether a text box had a clipboard depended
  on which window hosted it: twenty files draw a one-line field with
  `dt_textdraw`, **eleven** had ever called `dt_textpaste`, **none** could
  copy or cut, and the Control Panel -- which holds more fields than
  anything else -- offered none of the three (Gitea #214, 0.99.178).
  **Before adding a twenty-first app to such a contract, count how many of
  the twenty kept it.**
  What fixed it is worth copying: **the write path was typing.** A field's
  value belongs to its app and the desktop cannot write into one, but all
  twenty route keys through `dt_textkey`, so a paste is the clipboard's
  characters handed to the window's own `_key` and a cut is ctrl-u then
  ctrl-k, which that function already means as "to the start" and "to the
  end" -- no new contract, no `eval`, no signature change. **When a
  mechanism is missing, look for one the same twenty callers already
  share.** And the asymmetry that makes it work: the remembered field's
  **text is cleared every frame and its window is not**, because several
  apps draw a *placeholder* instead of the field while it is empty (the
  picker says `Search…`), so a field just cut calls `dt_textdraw` not at
  all -- clearing the window with the text made pasting into an empty
  field impossible, which is the commonest paste there is.
  The check for it was wrong first, in this file's own recorded way: "the
  box is back to `mail`" **passed against the previous release**, since
  the cut had done nothing and so nothing needed putting back. A typed
  `x` between the cut and the paste makes `xmail` the only reading that
  means both happened.
- **A pen names a theme colour or role.** `$DT_SELECT` existed nowhere and
  drew the YouTube list's selection dark on black; `tests/540-examples.t`
  now fails on any `console pen` naming a `DT_` colour settings.hibr does
  not give a default. Text on the accent is `$DT_SELINK` on `$DT_ACTIVE`.
- **An entry that holds a map is set, and empty as a value** (since
  0.99.604). Before it, `${M[k]+x}` and `[[ -v M[k] ]]` were empty for one,
  so a window that should close on a job's callback never did. `xgetset` is
  the one answer for both, and an empty JSON `{}` or `[]` counts too.
- **A job's callback used to run inside a frame**, from `_draw` or `_idle`,
  where closing a window had to go through `dt_wantclose`: the frame still
  had the window in its list and drew into a pane that was gone ("console
  put: w2: no such pane"). Callbacks run from `dt_jobtick`, a ticker between
  frames, since the one job runner (0.99.299), and `dt_del` defers itself
  whenever it is asked from inside a frame (`DT_INDRAW`, Gitea #408).
- **A job is done before its callback runs.** Mail's old poller unset a job
  only after calling `then`, so a callback that starts the next sync asked
  whether one was running, saw itself, set "again" and started nothing; the
  archive queued meanwhile sat until the timer. `dt_jobtick` marks it
  (`DTJ[$n]["done"]=1`) first and `dt_jobrunning` skips a done job.
- **A helper script a desktop app runs goes in `programs/desktop/lib/`.**
  Everything under `apps/` is sourced as an app at startup, so a script
  put there would run inside the desktop, with no arguments, every time it
  starts. Code several apps share goes there too, as a library each
  sources behind a guard (`[ -n "${PE_LIBDONE-}" ] || . .../lib/pim.hibr`),
  never in one of the apps: Calendar and Mail used to reach into
  `contacts.hibr` for the sync jobs, and kept Contacts' window table
  holding their sync state.
- **An app's pane declares the settings it changes.** The panel tests load
  the pane without the app, and under `strict vars` a setter assigning
  `DT_MAILMAX` there is refused as creating a global -- every dropdown
  "chose" and nothing changed. The pane repeats the app's declarations and
  `dt_keep` (which now skips a name it already has).
- **A helper must not be named like its own app's callback.** `dt_new`
  calls the new window's `<prefix>_open`, so the account dialog's opener,
  named `mlad_open`, opened a `mlad` window, which called `mlad_open`, which
  opened another -- until the stack ran out and the whole desktop died with
  a segfault and nothing in its log, the moment Add Account was chosen. It
  passed every check: its two parameters matched `_open`'s arity, and no
  suite had opened the dialog. `tests/540-examples.t` now fails on a
  window's `_open` that opens its own kind; name an opener `_show`. A
  segfault with an empty log is the shape of runaway recursion in a script
  -- a `gcc -g` build under `gdb -batch` shows the alternating `fn_call`s.
- **`dt_app`'s arguments are positional: once, icon, fixed, hidden, bare.**
  `dt_app mailc "New Message" 22 76 many "" "" "" hidden` passes four
  after `many`, so `hidden` landed in `bare` and the compose window was on
  the hibr menu for six releases, where `c` opened it in a test meant to
  open Control Panel. Count them -- `many "" "" hidden` -- and copy a
  hidden app's line from one that is known to be hidden.
- **A desktop that shells out to a command must say what went wrong, not
  where.** `vw`'s own messages name the endpoint first
  ("https://host/identity/connect/token: 400: ... incorrect ..."), which
  is wider than a dialog and none of what a person needs: the login box
  showed a truncated URL and no reason at all. `dt_vwwhy` drops a leading
  address, and the test asserts on the server's own words.
- **A suite run from inside a desktop inherits its exported variables.**
  `tests/screen.py` strips `HIBR_HOLD` for exactly this reason and did not
  strip `DT_SUPERVISED`, which `dt_supervise` exports -- so a suite run
  from a terminal window *inside* a running desktop started every test
  desktop with it already set, each one believed it was already
  supervised, none started a supervisor, and the three checks that kill a
  desktop and wait for it to come back failed. They failed on the released
  tag too, hours after that same tag's own gate had passed them, which is
  what an environment leak looks like: same code, same box, different
  shell. `DT_RESTORE` and `DT_T0` are stripped with it. Four checks across
  three suites (desktop, vault, calapp) were this one variable.
- **The bar is recomposed on every frame, and the clock in it was computed
  there too.** A warm frame at 220x62 was 8.76 ms, of which `dt_bar` was
  5.30 and `dt_clocktext` 2.38 -- the Hijri codes in a bar format (ADR
  0034) answer through `need hcal`, `hcal info` and `hcal format`, three
  module calls, for something that changes once a day. `dt_clocktext` keeps
  its last answer against everything it depends on, so it runs at most once
  a second (0.02 ms), and the frame is 6.21 ms. What remains is the bar
  itself: 2.9 ms to compose and draw one row, against the Control Strip's
  0.01 ms, because the strip draws into a pane the console tracks damage
  for and is rebuilt only when it changes. A bar in a pane is the next
  saving, and the reason it has not been done is that the bar's own click
  columns and the drop-down menus drawn over it are absolute, so it is a
  real change rather than a move.
- **A shell `read` must not consume a byte the next command wants, which
  is why it read one byte a syscall -- and a seekable descriptor can be put
  back.** `while read -r l; do :; done < file` over a 950 kB file made
  **948,892** read calls, 0.30 s of it in the kernel; `mapfile` the same.
  `src/main.c`'s own `in_line` had always done it properly for scripts --
  read a block, find the newline, `lseek` back to just past it -- and
  `bi_rddelim` is that for `read` (and `mapfile` has its own block read):
  20,002 calls and
  0.066 s for the same loop, 234 calls for the same `mapfile`. A pipe, a
  socket and a terminal still go a byte at a time, because nothing can be
  put back on them. The desktop felt this on every frame: its own mount
  scan read `/proc/mounts` a byte at a time, which on a machine with a long
  mount table was thousands of syscalls a scan -- an idle desktop went from
  515 reads a second to 22. Anything else in this tree that reads a byte at
  a time from a descriptor that might be a file is worth the same look
  (`src/net.c`'s line reader is a socket, so it cannot be).
- **A desktop's CPU is frames a second times the cost of a frame, and
  terminal output drives the first.** A live session sat at 33-48% of a
  core with nothing happening, and the cause was neither a leak nor a
  spin: a burst of a program's output redrew the whole desktop, and
  before 0.99.79 nothing held that back -- three programs each writing
  every 10 ms produced **105 frames a second**, 76.5% of a core at
  71x232. `DT_TERMMS` is the cap (70 ms since 0.99.80, about fifteen a
  second, 21.1%); keys and mouse reports are never held. Two things the
  measurement settled: with every window minimised, so the same output
  is still drained but nothing is drawn, the desktop costs **0.1%** --
  draining is free and drawing is all of it; and a frame gets *dearer*
  as the cap lengthens (11 ms at thirty a second, 27 at five) because
  damage accumulates between them, so the saving flattens and what is
  left is making a frame cheaper. Diagnose this by sampling
  `/proc/<pid>/stat`'s run state and `/proc/<pid>/wchan`: *running* in
  half the samples with the rest in `poll_schedule_timeout` is a timed
  redraw loop, not blocked I/O. Everything that looked like the cause
  and was not, each refuted by a measurement rather than by reading:
  the children's output volume (they wrote 0.003 MB/s against 2.4 MB/s
  read), hold writing to its stdin (0.005 MB/s), a 2.28 MB wallpaper
  decoded per frame (`img draw` warm is 0 kB and 1.2 ms, on the old
  version too), the Hijri calendar asked per frame (47 B a call),
  `/proc` polling (there is none per frame), the control socket
  (listening cost 9.0% against 9.5% without) and an error loop
  (`desktop.log` was not growing). `/proc/<pid>/syscall` and `strace`
  are both refused for another session's process under
  `yama/ptrace_scope=1`, so the attribution has to come from a desktop
  of one's own.
- **Instrument `dt_run`'s own passes before optimising any of them; dividing
  a frame's cost by a guessed number of passes is not a measurement.** Each
  section of the loop timed into an accumulator and written out *as it goes*
  -- a harness kills a session rather than quitting it, since `q` reaches
  the focused terminal's own program, so a report written after the loop
  never appears -- said this, against three programs each writing every
  10 ms: `dt_draw` 2090 ms over 251 frames (**8296 us each**), `dt_drain`
  34 ms over 249 held passes (138 us), and the five periodic calls, the idle
  marker, the resize check and `dt_event` about 250 us a pass between them.
  The loop is **6%** and the frame is 96%. Two pieces of planned work died
  on that number -- a `term pollall` to collapse the drain's module calls,
  and a hunt through the loop body -- both of which had been reasoned into
  existence by subtracting `dt_draw`'s tight-loop cost from a whole-session
  figure. The same probe counts what is skipped (**1005 windows drawn
  against 250 left alone**), which is the other half of the answer: programs
  writing constantly make every terminal genuinely dirty, so there is
  nothing to skip and the cost is a near-full redraw by rights.
- **Time `dt_draw` itself, in a loop; sampling a desktop's CPU cannot see a
  millisecond.** A whole-session measurement has about a millisecond of
  run-to-run noise, which is the size of the savings worth having: the
  `cn_fill` and shadow changes of 0.99.81 both measured as *nothing* that
  way (5.9% against 6.0%) and as a 17% cut when the frame was timed
  directly -- a session that opens the windows, draws two frames to pay for
  anything one-off, then reads the clock either side of fifty `dt_draw`
  calls. Two runs of that agreed within 150 us. Attribute inside it by
  stubbing one phase in the same session file, since a function defined
  again replaces the first.
- **A desktop's frame is mostly fixed work, so measure it by taking phases
  away rather than by reading.** A keystroke frame at 232x71 is 11 ms, and an
  80x24 desktop with a window costs the same 7.0 ms as a bare 232x71 one: it
  is per-frame *script* work, not per-cell drawing. Attribute it by stubbing
  one phase in a session file -- a function defined again replaces the first,
  so `dt_menus() { return 0; }` after the window manager is sourced costs
  nothing in the tree and names its own price. Doing that found `dt_menus` at
  4.8 ms of the 11 (`dt_ctxbuild` is free), windows' own `_draw`s at 3.1,
  `dt_wall` at 1.6 and `dt_bar` at 0.6 -- the bar being cheap now only
  because 0.99.79 stopped recomputing the clock. `dt_draw` rebuilds every
  menu whenever *anything is typed* (the gate is `console consumed`), which
  is why typing cost what it did; the app list part of that is worked out
  once since 0.99.80 (`dt_appplan`, cleared by `dt_app`), and the rest waits
  on Gitea #109, because an app's own `_key` may change what its menus say
  and the input gate covered that by accident (#109 is done: the gate is
  `dt_menustale` now, see the menus trap above).
- **A session file that does not load the apps gives a window with no app
  behind it, and says so only as "apps 0" in the log.** `desktop.hibr`
  loads the window manager and the widgets; `DT_APPDIRS`/`dt_apps`,
  `DT_SYSDIRS`/`dt_sysapps` and `CS_MODDIRS`/`cs_modules` are the
  *session*'s,
  which is why `programs/desktop/session.hibr` has them. A test session
  without them opens a window titled "Terminal" that is an empty box: no
  program, no output, no frames, and nothing anywhere saying why. Three
  separate attempts to reproduce a CPU problem measured an idle desktop
  this way. And a terminal's program is started at its first *draw*
  (`tw_fit`), not by `dt_new`, so `TW_CMD` must hold the wanted command
  by the time `dt_run` draws: setting it twice before two `dt_new`s gives
  both windows the second value. `DT_OPENCMD` is consumed by `term_open`
  and is the path a handler uses; `TW_CMD` is what the suites set.
- **A watched descriptor wakes the desktop whether or not it means to draw,
  so a wait that is only running down the clock should not listen to one.**
  `cn_wait` puts every `console watch`ed descriptor in its `pselect`, so a
  program writing a hundred times a second woke the desktop a hundred times
  -- each wake draining a pty and going back to sleep -- for frames
  `DT_TERMMS` had already decided to hold. `console key -q` leaves them out
  (`cn_quiet`, set for one call so no mode can be left on), and `dt_run` uses
  it for the remainder of a held frame, having drained first: the bytes keep
  in the pty's own buffer, which is what a buffer is for, and the terminal's
  own descriptor stays in the set so a key, a click or a resize still ends
  the wait at once. Three programs writing every 10 ms cost the desktop 16.6%
  of a core before and 9.9% after. What it does **not** buy is a higher frame
  rate: about 6 ms a frame whatever the rate, of which `dt_draw` is 1.57 --
  the rest is `dt_run`'s own loop at about 2.2 ms a pass, twice a frame, and
  every periodic thing it calls accounts for only 0.6 of that. The loop is
  the ceiling now, not the drawing.
- **Do not empty `DT_TESTIDLE` to measure a desktop without the harness's
  marker: it starts a supervisor.** `dt_supervise`'s `auto` branch returns
  early only while that variable is set, so clearing it makes the pid the
  harness forked the *supervisor* and the desktop its child -- and a
  measurement of that pid reads **0.0% of a core**, which is what measuring
  the wrong process looks like rather than a triumph. Sum the tree
  (`/proc/<pid>/task/<pid>/children`, recursively) and the marker turns out
  to cost nothing anyway: 14.0% against 13.9%. A tree figure also counts the
  programs themselves, so say which of the two a number is -- a synthetic
  load that forks a `sleep` a hundred times a second is most of the
  difference, and no real terminal program does that.
- **The screen already remembers, so the desktop need not redraw it.** A
  pane is a name and a rectangle with no cells of its own, and `cn_flush`
  copies each changed cell into the front grid and *leaves the back grid
  alone* -- so a cell nobody rewrites keeps last frame's value and flushes
  as nothing. The only thing that stopped a window being left alone was
  `dt_wall` painting over it, which is why the console now keeps one byte a
  cell saying whether a pane covers it and `console behind on` makes writes
  at absolute coordinates skip those cells. The img module draws through the
  same `dp->put`, so a picture wallpaper skips the windows too with no
  change to img. What falls out for free: a note or menu that has gone had
  its cells outside the windows, so the wallpaper paints them back with
  nothing tracking it, and a window that moved leaves cells outside every
  pane, likewise -- no damage list to keep. What does not: **the map must be
  thrown away when a pane is dropped** (`cn_pdrop`), or a closed window
  stays on the screen because the wallpaper goes on skipping a rectangle
  nobody owns. That was the first version's bug and it looked exactly like
  the close button not working.
- **A dirty flag is opt-in, or a missed case is merely unlikely instead of
  impossible.** `<app>_dirty` is asked only of an app that offers one; every
  other app is drawn every frame exactly as before. `term_dirty` reads what
  the emulator has been fed (`term gen`), the size, the focus, the scroll
  position and whether the program is still alive; `stickies_dirty` a count
  its own keys and mouse bump. An app that answers "clean" wrongly shows a
  stale window, which is worse than a slow one -- hence the opt-in, and
  hence the oracle below.
- **A function with a `return` per shape must do the common work before the
  first of them.** `dt_win` casts a window's shadow, and it did so in two of
  its four shapes: the path for a window it leaves alone, and the path for an
  ordinary window. The two that `return` in between -- a **bare** window,
  which is a sticky note, and a `chrome = none` one, which is a mini player --
  never reached the line. So a bare window had a shadow on every frame it was
  *skipped* and none on every frame it was *drawn*, and a sticky note was the
  only thing anybody saw do it, being the only bare window with a `_dirty` of
  its own: move any window and every sticky is dirty and loses its shadow, let
  the screen settle and they are skipped again and it comes back. Reported as
  "the stickies shadow blink when I move any window, only them", and as
  shadows differing from one workspace to the next, which is the same thing in
  a snapshot. Before the skipping of 0.99.83 a bare window simply never had a
  shadow, consistently, and nobody reported that at all -- which is the shape
  of this class: **an optimisation does not have to be wrong to be blamed; it
  only has to make an existing wrongness intermittent.** Gitea #116.
- **An oracle must be driven with the kinds of window a fault needs, not only
  the arrangement.** Three oracles reported zero differing cells while that
  shadow bug was live and being reported, because every one of them used
  *ordinary* windows, which reach `dt_shadow` whichever path they take. What
  found it was a desktop run with **the owner's own settings file, their own
  wallpaper, their window geometry and their screen size**, comparing every
  step of a drag against the same drag with the skipping off: 101 differing
  *pens* and no glyphs, pens because a shadow is a colour. Then an
  instrumented `dt_shadow` -- redefined in the session file to log its
  arguments, which replaces the real one -- showed it called nineteen times in
  one run and ten in the other, never once for either sticky in the second.
  Copying a live configuration into a scratch `XDG_CONFIG_HOME` costs nothing
  and is the difference between testing the product and testing the defaults:
  the owner's `DT_WALLMODE=zoom` also turned out to mean their wallpaper had
  never been pixels (Gitea #117), so two measurements taken on `stretch` did
  not describe their desktop at all.
- **A cell may be left undrawn only if the thing that owns it is the only
  thing that ever writes it, and three things broke that.** This is the
  invariant behind every saving in 0.99.83 onward, and each way of breaking
  it was reported by a person rather than caught by a suite. (1) Anything
  drawn over the *finished* frame at absolute coordinates -- a note, an open
  menu, a dialog, a drag's ghost, the standby dim, the screenshot chooser --
  stops being drawn and nothing repaints what it covered: a note's whole box
  survived its own expiry until the next key, 74 glyphs and 78 pens (Gitea
  #114). (2) A picture placed under the text is kept by the console only
  while its caller places it again, so the frame that paints nothing is the
  frame the wallpaper is deleted from the terminal -- it came back on the
  next ungated frame, which is what "shadows blinking while I move a window"
  and "tearing" actually were (Gitea #112). (3) `console clear` from outside
  the frame loop, which `dt_saverstop` does, blanks every cell where the next
  frame would put back only what happened to be dirty. The fixes are, in
  order: the console counts writes made at absolute coordinates (`console
  drawn`) and `dt_draw` reads it either side of the one part of a frame where
  only such things draw, so the frame after any of them is a full one and a
  ninth overlay added later cannot forget to say so; `dt_wallkeep` places the
  picture on a gated frame too; and `dt_saverstop` sets `DT_FORCEONCE`
  itself. Prefer a count the console takes to a flag each caller sets:
  the list of overlays is the thing nobody can be relied on to maintain.
- **A setting whose own `dt_want` lives inside the drawing is a setting that
  stops working the moment that drawing is skipped.** Three of them, each
  found by asking rather than by a test: Cursor Blink asks for its next
  frame from inside `term_draw`, the desktop icons' rescan sat inside
  `dt_wall`, and the bar's clock asks for its next tick from inside
  `dt_bar`. The first keeps a focused terminal dirty while it is on; the
  second moved outside the gate; the third kept the bar drawing every frame
  until the clock's request moved into `dt_clockhook` and the bar got a
  pane of its own and a gate. Before gating any drawing, look for what asks for the next
  frame from inside it.
- **A window map's name is global across every app.** Contacts named its
  window table `PW`, which is Control Panel's own: each app overwrote the
  other's state. Before declaring a new `-gA`, grep the desktop for the
  name as a whole word.
- **`dt_menu` starts an `MB` entry by setting five of its fields, and the
  index has very likely been used before** -- which is the `xm`-does-not-zero
  trap in script clothes, and it cost two bugs at once (Gitea #169).
  `dt_menus` begins again from `MB_N=0` every frame, so an index that held a
  submenu keeps that submenu's **`par`**, and `dt_drop` walks that chain to
  draw a submenu's whole path: a right-click drew the entire Window menu
  beside the desktop's own, reported as *"I always get the context menu and a
  windows menu together"*. The trigger is the table **shrinking** -- focus
  moving from an app with more menus to one with fewer, so the context menu
  `dt_ctxbuild` appends at `MB_N` lands where a submenu was -- and it reaches
  the **bar** as well, since app B's third menu can land on app A's submenu
  index and then walk a chain when its title is clicked. So `par` is cleared
  in `dt_menu`, where both forms are fixed; `dt_sub` sets it again
  immediately after, so a real submenu is unaffected.
  **`px` and `py` are stale by the same mechanism and are deliberately not
  cleared there**, which is the half a later tidy-up will want to "finish":
  `dt_mdown` sets them while input is read and the rebuild runs afterwards,
  so clearing them in `dt_menu` makes every open submenu snap back to its bar
  title's column. `dt_ctxbuild` clears them for its own root, the one entry
  that must always draw at the pointer -- without which a right-click at row
  20, column 60 drew its menu at row 1, column 39, beside where a submenu had
  been. Neither was caught by a suite, for one reason worth remembering past
  this bug: **every context check asked whether the menu's own items were at
  the pointer, and none could see a second menu drawn next to it** -- and no
  fixture had a submenu in the bar at all, since its apps declare none and a
  test session loads no apps, so the hibr menu has no Applications either. A
  check on "the right thing is here" is not a check on "and nothing else is".
- **A field a builder does not reset is a field the last frame fills in,
  and #169 was not the last of them** (Gitea #313, 0.99.269). `MI[m][n]
  ["accel"]`, added for shortcut labels in 0.99.264, was set by
  `dt_rowaccel` and cleared by none of `dt_row`, `dt_sub` or `dt_sep`, so
  a row built on an index a bigger bar used the frame before showed that
  row's shortcut -- and it read as drawing corruption. When a row or record
  grows a field, the builder that starts one sets it, every time. The
  sweep is one command: every `MI[...]["x"]=` outside the builders.
- **A window's frame is drawn over its contents, so an off-by-one onto the
  border hides itself** (Gitea #314). The pane list's scrollbar ended on the
  bottom border for releases, and a check that looked at the border row
  passed against the bug -- the frame had painted over the bar's last cell.
  What differs is the other end: scrolled to the bottom, the thumb is under
  the frame and gone. Check a bar where its thumb is, not where its track
  ends.
- **`dt_joblast` rereads the whole of a job's output**, so a job that
  reports progress many times a second must not report it there: the copy
  module rewrites a one-line status file instead (written whole, then
  renamed), which the window reads with one `read` a frame.
- **A desktop callback has a budget, and the log says when one breaks it**
  (ADR 0049, 0.99.400). Every callback is timed through `dt_spent`; past
  `DT_SLOWMS` (50) it is a `slow:` note, past `DT_HOLDMS` (150) a `held:`
  stall that fails the suites. **Nothing is ever done to the app for it**:
  0.99.400 paused an app after three stalls in a minute, and its first
  evening on the owner's machine replaced the Browser and YouTube they were
  watching with a notice and withheld their keys -- reported as "one of the
  worst user experiences I've seen crafted", and withdrawn in 0.99.401. A
  diagnostic must never be charged to the person at the screen; when a
  mechanism would punish the user for the desktop's own fault, it is the
  wrong mechanism, however tidy it looks in the design.
  When a suite fails on a `held:` line, measure the callback **alone**
  before believing it: the first sweep named the Control Panel at 54 to 133
  ms under a loaded gate, which unloaded was 2.8 ms for most panes and 39
  to 73 ms for four -- those four were real (programs started in a draw,
  and the Shortcuts pane comparing every key with every other), and the
  rest was load. Slow work in a pane is `dt_jobvars`, which runs a load
  function as a job and brings its variables back.
- **A full-screen window's body is the whole pane from 0, 0.** Full screen
  sets the window's chrome to `none`, and a frameless body has no border to
  start inside, so the app is handed the pane's own height and width and
  draws from row 0, column 0. A picture placed at 1, 1 with that size runs
  one cell past the pane and the console refuses it -- the Steam window
  went to "Waiting for Steam's first picture" in full screen (0.99.471).
  Anything that places at a fixed 1, 1 asks `${DT[$id]["chrome"]}` first.
- **A window that takes every key claims every key its handler is given,
  so a key the desktop keeps is done inside the intercept.** Keys to the
  Game hands a game's `_key` everything, and that handler answers 0 to all
  of it -- so letting Full Screen past the intercept was not enough: the
  ordinary path offers a key to the focused window before the shortcuts,
  and the game took it again. Release Pointer, Leave Full Screen and Full
  Screen are each acted on where the intercept is (0.99.471).
- **A window is a record with a size, and a closed window's number is a
  loaded gun** (Gitea #552, 0.99.533). A program's window closed while it
  was dragged; the drag still held its id, a solid drag's `dt_move`
  wrote `row=""` and a column back into the record that had gone,
  `console pane` read the empty rest as 0, and the desktop drew a window
  with no size every frame -- 31,000 log lines, carried through a
  restart. "Is this a window" had four answers (a title, `app` set, `row`
  set, or nobody asking) and the copy dialog has no title. `dt_iswin` is
  the one answer, `dt_wins` the one list of windows (and where a ghost is
  taken away), `dt_winforget` lets go of every reference on close, and
  every writer asks `dt_winok` first. **A new loop over windows walks
  `DT_WINS`, never `${!DT[@]}`, and a new global that holds a window id
  is cleared in `dt_winforget`.** A check of it drags solid as well as
  outlined: the outline path never wrote, so a check driving only the
  default passed against the bug.
- **A dropdown row declares its list once, and a pane writes no list of its
  own** (Gitea #558, 0.99.534). Every Control Panel dropdown was two lists,
  a `_drop` for the click and a `cp_next` one for the arrows, and Tray Icons
  shipped with the second alone -- unseen, because the suite's end-to-end
  check found its rows by reading `_drop` source. `cp_choice w n current
  setter values...` is the row's one list (with `vname`, `dims`, `sarg`,
  `ons`, `menu`); the panel opens it, steps it and names the value from it.
  Keep the stored value as the value and the words in the namer: a list of
  words a setter translates back is how rows said "1000 ms" over a list of
  "1000", and how two apps called "Program" became one. Every list opens on
  the value in force and ticks it (`DT_POPCURNEXT`), and every list opens
  through `dt_dropat`. **Never draw a caret by hand**: a field that cycles
  on a click under a `▾` promises a list it never opens -- `dt_wdrop`.
- **The display that hears the click is not the display that shows the
  window** (0.99.479). `hold` gave the pointer lock to the display it had
  heard from last -- right for one display, and for stacked Blit sessions it
  was whichever joined last, the primary, which held a lock over a picture
  it did not show, so Blit's confined hold fell back to a hidden pointer.
  The ask now carries a place: the desktop asks from the window's middle,
  the emulator keeps that cell (`plockat`, terminal interface 15), and
  `hd_locktgt` picks the display whose rectangle holds it. Anything else a
  relay hands to *one* display wants the same question: which display
  shows the thing it is for, not which spoke last.
- **A ticker registered while the tickers run was dropped** (0.99.553).
  `dt_tickers` kept the names it ran and, when the list's length had
  changed, put back only those -- meant for taking off a ticker no longer
  defined, it equally took off one appended during the pass, so anything
  started on demand from a ticker, a timer or a control request silently
  never ticked. Found because the app runtime's socket listened and never
  served a connection (`tests/rtchan.py`). Only what is not defined comes
  off now. **A list rebuilt after a loop over it must keep what the loop
  added**, which a length comparison cannot tell from what it removed.
- **A function copied with `declare -f name | sed 1d` has no body when it
  is one line.** hibr prints `f() { ...; }` on a single line, so cutting
  the first line cuts all of it, and `eval "copy() $(...)"` defines an
  empty function that succeeds and answers nothing. A probe built that way
  reported every Control Panel pane's rows empty (2026-11-18) and sent an
  hour after a fault that was elsewhere (`panel_pane` asked about a scratch
  id); a count made the same way said 8 seam calls a frame where there were
  16. Copy a function by renaming it: `eval "$(declare -f f | sed
  's/^f()/copy()/')"`, and print the copy before trusting what it reports.
- **Shared code is local only while no code of the desktop's own runs
  it** (ADR 0050, 2026-11-19). The census took "runs in whichever process
  called it" to mean every call shared code makes by a name stays in the
  caller's process -- true, and the caller was the desktop: its mouse path
  drags a scrollbar, which called the window's `_scroll`; a text field it
  types into called the window's `_key` through `dt_appcall`; building a
  list's menu called the namer an app had set. Three calls into apps,
  around the seam, all classed local. `tools/callsites.py` now follows
  each shared function's callers to the first file of the desktop's own,
  and the seam is itself shared code, so every such call goes through it.
  The question for any helper both sides load: **who calls it, and whose
  is the name it calls?**
- **A read job returns only its own fields, never a map the desktop also
  writes** (Gitea #371, 0.99.556). Bluetooth's read went through
  `dt_jobvars` and brought back the whole `DT_BT`, the desktop's own `busy`
  and `err` with it -- so a read that started during a connect and ended
  after it put `busy` back, and the bar stuck at its busy mark. It returns
  `DT_BTRD`, which the landing merges and empties. Network has the same
  shape (#623). A stand-in that answers late (`late=` in
  `tests/net/bluetoothctl`) is what makes the race certain.
- **Test desktops can outlive their tests, and they cost the box.** 36 held
  `hold:desktop` servers were found running for days, each under a
  `/tmp/hibr-screen-*` scratch folder with no client, together 1.5 of 4
  cores -- enough to fail every timing check in a gate (#622). Before
  believing a gate's timing failures, `uptime` and
  `ss -xlp | grep hibr-screen`; stop only those, by pid, with the owner's
  word.
- **A file and what it brings are one process, and a closing window is never
  drawn again.** Two apps one file registers (a pane and its dialog, a bar
  item and its window) share a process, or state one wrote is missing where
  the other draws -- what "dt_textdraw: cur expects int" turned out to be,
  across a dozen dialogs. And a hosted close is an ask: between the app's
  `_close` and the desktop's `forget`, its process must not draw the window
  from the state `_close` just freed (`DT_RTSHUT`).
- **An app in its own process is drawn when it asks, not every frame**
  (Gitea #654, 0.99.562). In the desktop's process every window was drawn
  on every frame something else asked for, so a `_draw`, `_dirty` or
  `_idle` could poll -- an engine tab's answer, a timed read on a socket --
  and be called again soon whatever it did. In its own process a window
  is drawn when the app says when (`dt_want`), when something it watches
  wakes it, or when input arrives, so such a poll runs once and then waits
  for whatever unrelated thing wakes it next. Video 1.11.1's home search
  polled every site's tab from `video_draw` (`vp_hubpoll`) and asked for
  nothing, and the titles came in 42 s late; 1.11.2 asks with `dt_want
  300` while `searching`. The `dt_want` belongs with the poll: Video's
  draw already asked for a frame, but only while a title played (`... &&
  dt_want 1`), which said nothing about the search -- the trap above about
  gating a drawing taking its `dt_want` with it, from the other side.
  `tools/hostaudit.py --polls` names every such poll (`--check` fails one
  in this tree), and what it does not count, with its reasons: a job's
  status (the jobs ticker asks for a pass while one runs), a descriptor
  the entry watches, and the engine's pipe watched from a window's opening.
- **Pane buffers and a compositor were tried first, and the ABI is not ready
  for them.** Giving each pane its own cells and compositing them bottom to
  top at flush is the better architecture and it worked -- until the image
  viewer and the screen saver failed, because **`img draw` writes cells at
  absolute coordinates** and has no pane form (the gap this file already
  records). A window holding both paned chrome and an absolute picture
  cannot be composed in either order: compose after the app and the picture
  is covered, compose before and every ordinary app's content is a frame
  late. Doing it properly means `dp_api` gaining a paned put and img, media,
  web and most all changing. The ownership map above reaches the same place
  without any of that, which is why it is what shipped.
- **A collision is asked about before anything moves, never in the middle**
  (owner's choice, #402): a question mid-copy would need the job to wait on
  the dialog, and a job cannot be answered. Replace sends the one there to
  the trash first, so it can be put back.
- **A Blit glyph is named by its id, never by its codepoint.** `dt_bg` reads
  Blit's catalogue, or `wm/blit-glyphs.json` where a machine has none, which
  `tools/blitglyphs.py` generates and `tests/542-blit-glyphs.t` holds to the
  newest Blit package: when that test says they disagree, Blit has released
  glyphs, so regenerate rather than edit. Deprecated ids are left out of the
  table, so naming one fails there.
- **Two questions that happen to have one answer today want two variables.**
  The Mail app kept `MLME["$acct"]`, one address per account, and used it
  for both "who am I writing as" and "is this message mine" -- which is the
  same string right up until an account has a second address, and then the
  second question is wrong and the first is right (Gitea #157, 0.99.147).
  Mail arriving at an alias read as somebody else's, and your own alias
  turned up in the senders Compose suggests from. `MLME` still means the
  one you write as; `MLMINE`, a set keyed by the lowercased address, answers
  the other. **A variable serving two questions is a bug waiting for the
  day they differ**, and the tell is a name that reads as a fact ("my
  address") rather than as an answer to one of them.
  The file format half is worth copying: the account file grew a
  **fourteenth** tab-separated field, *appended* rather than inserted, and
  the parser (`ml_conf`, in `mods/email/conf.c`) counts nothing -- so a new build reads an old line and an
  old build reads a new one. Both directions were **run**, the second
  against the installed previous release rather than reasoned about, which
  is the only way that claim is worth anything.
- **What is said in passing must leave `RET` alone.** `printf` puts its text in
  the result slot, so a `dt_log` between a call and the reading of its answer
  replaced the answer with the log line. `dt_spent` logs only a call that took
  over a frame, so it happened only on a busy machine, looked like a flake for
  weeks (#715) and showed a full folder as empty. `dt_log` and `dt_spent` have a
  `RET` of their own now; a new function meant to be called in passing needs
  one too.
- **The saver's branch of dt_run is a loop of its own.** What the ordinary pass
  learnt to leave out -- drawing with no display attached (#418) -- the saver went
  on doing, from ten minutes after a detach until somebody came back. A saving in
  the pass is asked of that branch too (`dt_saverdraw`, `tests/saverload.py`).

---

[← the subjects](README.md) · [← documentation index](../README.md)
- **The mark a stall is measured from must be set before the first drawing**
  (`dt_run`, wm/session.hibr), or that one is charged with the whole start;
  and `DT_PASS0` must not be, or the start itself is judged (0.99.637).
- **What is asked after every answer must not walk every question.** A busy
  app's queue was read whole for each answer to find the oldest: 8 ms an
  answer with 400 waiting (`dt_rvrelate`, 0.99.637).
