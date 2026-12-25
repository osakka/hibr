# Measured, and left open

Numbers with the release they were taken on, and what was weighed and not done.
Measure again before resting anything on one.

- Running real scripts **at execution level** is now done too, by
  `tests/corpus.py`: 465 invocations over 155 system scripts, run under both
  shells in a sandbox and compared on stdout and status. It went **48 differing
  to 7**, and not one of the nine fixes came from guessing -- each came from
  reading a difference: nested backquotes kept verbatim, `test` having no
  grammar beyond three argument counts, `read` neither assigning nor failing at
  end of file, `getopts` unable to bundle, `${@:2}` slicing text instead of
  selecting parameters, `$"..."` printing a dollar sign, an assignment
  discarding its substitution's status, `command -v` not existing, and a
  command substitution inheriting errexit. Keep using it; what is left is a
  short list, not a research project.
- Of the seven that remained, four were read and fixed in 0.68, each run
  on its own under both shells (`corpus.py --list`), all twelve of their
  invocations now agreeing: `uz` exited with a `set -e` pipeline's first
  failing stage rather than its own status; `tzselect` met a `select` that
  read over an empty list and wrote its end-of-input newline to stderr;
  `byobu-ulevel` used bash's old `$[ ]` arithmetic; and
  `aptitude-run-state-bundle` differed only in a `mktemp` suffix, which
  `corpus.py` now normalises. Re-run on 0.74 (2026-10-01): **312 of 312
  invocations over 104 scripts agree.** The list was every sh or bash
  script in `/usr/bin`, 177, less anything that acts on the machine with no
  arguments -- this box has passwordless sudo, and the five-second timeout
  kills the script, not what it started: browsers, qemu, byobu (it starts
  tmux servers), the printer and D-Bus services, kernel and boot tools, the
  `xdg-*` and `sensible-*` launchers, and any script that names `sudo`,
  `pkexec`, `systemctl`, `dbus-send`, `nohup` or `setsid`. Build the list
  that way again rather than running all of `/usr/bin`. `cc_aiwo_bootstrap.sh` is the owner's own script and
  **bash** is the one that fails it, with 127.
- Loop throughput is 1.1x behind dash on a `while` loop and 1.3x on `case`
  (0.99.416, instructions: 656M against 599M, and 1066M against 797M for
  `case $((i%3))` over 50,000), from 1.7x and 1.6x. What is left is genuinely diffuse. Measure this with
  instruction counts, not the clock: the wall time between two separately
  built binaries moves several percent on code layout alone, and said +5.5%
  for a change that cost 0.23% of the instructions.
- **Leak checking is a pass of the gate, and every recorded test passes it**
  (Gitea #127, #351, 0.99.309). `tests/asan.py` -- `--quick` too -- runs
  `tests/run.sh` a third time with `detect_leaks=1` and a `log_path`, and
  fails on any report, printing it; the other passes still run with leaks
  off. The five that leaked for 220 releases were not where they looked:
  `986-mkdir-rm` and `987-mv` were `cmd_ext` never freeing the environment
  it built for a program -- every external command, the builtins merely
  being where a test ran many -- and the three module ones were `most` and
  `hvi` dropping their state on the way out. **A module frame in a leak
  stack is `<unknown module>` once it is `dlclose`d**: read
  `/proc/$$/maps` at the test's end and `addr2line` the sanitizer-built
  `.so`, and set `fast_unwind_on_malloc=0` for a whole stack. A forked
  child that `_exit`s still leaks whatever it held, and is not reported.
  Measure a leak change against the previous commit rather than
  against zero -- and against the other tests: the command cache's 96 bytes
  were found by noticing that only one test file reported anything, and
  then that `hash` reported the same number, which is what said cache
  rather than new code.
  **Two things make a leak measurement lie, and both were hit finding
  this.** A leak report ends the process with `_exit(1)` *after* the leak
  check, which skips stdio flushing, so a piped run loses whatever was
  still in its block-buffered stdout -- every one of the five fails with
  its **last `echo` missing**, and `680-hvi` losing `dropped` reads exactly
  like `mod drop` having broken, which it had not. And a baseline measured
  in a **fresh worktree measures nothing**: `make asan` there builds no
  `build/mods`, a bare `mod load hvi` with a *relative* `HIBR_MODPATH`
  finds nothing, and a test that failed before reaching the module reports
  no leak -- which read as "clean then, leaking now" through two rounds of
  bisection. A failing test reporting no leak is not a clean test. Absolute
  `HIBR_MODPATH`, and check the test passed before trusting "clean".
- **The shell's maps are indexed since 0.99.74** (Gitea #73). They are still
  lists -- the order entries come back in is the order they went in, which
  the desktop depends on -- but past `HIBR_MPHASH` (16) entries a chain
  keeps an open-addressed index, and every chain keeps its tail, both in its
  own first entry, so `mp_find` and `mp_add` are the only callers that know.
  Measured on this box, before and after:

  | | before | after |
  |---|---|---|
  | 20,000 appends into one map | 2746 ms | 74 ms |
  | 20,000 rows of three fields | 12,616 ms | 136 ms |
  | one field read from each of 20,000 | 4016 ms | 109 ms |
  | 5000 appends | 157 ms | 18 ms |
  | 1000 appends | 8 ms | 6 ms |

  and a 50,000-row `csv read` is 97 ms with 2000 lookups into it costing
  9 ms, where each lookup used to walk 25,000 entries. Resident memory for a
  20,000-entry map went 2500 kB to 3092 kB (+24%): 16 bytes an entry for the
  two fields, and the index itself at three quarters load -- half load cost
  272 kB more for 12 ms, and memory is the owner's first priority.

  **The invariants, which every path that changes a chain must keep:** the
  head entry owns `tl` and `ix`; removing an entry takes it out of the index
  as a tombstone (`MP_GONE`) and, when the head itself goes, hands both to
  the new head; `mp_free` frees the index; `m_clone` gives the copy its own.
  `mp_del` is the only way to remove an entry -- `v_delp` goes through it --
  so do not splice a chain by hand again. A module that links entries itself
  (csv, db) may leave `tl` and `ix` zero: `mp_tail` finds the tail once, and
  csv asks for an index when it has finished a large result.
- hibr uses about 280 kB more than dash (0.99.416; 160 kB on 0.68), and that is the
  binary rather than the heap: 40 kB of a 1960 kB resident set is heap, so there is no allocator work
  left that would move it. Shrinking it means less code. The README says so.
  Measure memory as a median of many runs; the spread is about 180 kB.
- `set -S` stays opt-in, measured in `docs/adr/0009`. It now changes a working
  script in exactly one way -- an expansion stops splitting -- since the empty
  rule was aligned with zsh. The remaining 31% is scripts that meant to split.
- Prompt status divergences from git, all deliberate: renames are matched only
  on identical content, submodule working trees are not inspected, and `**` in
  the middle of a gitignore pattern behaves as `*`.
- The desktop's idle CPU was measured, not assumed, twice. The first time
  a 200ms `DT_TICK` cost 1.6-2.2% and the default went to 2000ms; the
  second time a live session was at **19%** of a core with nothing
  happening, because its saved settings still said `DT_TICK=200` and the
  shipped `session.hibr` set 200 itself. The tick is now gone: `dt_run`
  sleeps until input, resize, terminal output or the soonest `dt_want`,
  and everything that changes on its own asks (bar clock per minute,
  Clock/Date & Time per second, cursor blink per half-second, icons' mount
  rescan every 5s). Idle measures 0.2% with a terminal open. 0.76 measured
  where an idle frame goes (four windows: Terminal, Clock, Files, Note Pad,
  the clock asking once a second): 0.57% of a core, of which windows' own
  `_draw`s were under half. Two cheaper costs were most of the rest and are
  gone -- every console write asked the kernel for the terminal's size, so
  the wallpaper fill alone was 1920 system calls a frame (0.80 ms, now
  0.11), and the menus were rebuilt every frame though only input or a
  focus change can alter a shut bar (1.1 ms, now skipped on timer frames).
  Idle is 0.31%, a 30-report drag 32 ms of CPU against 39. Per-window
  damage -- the console keeping each window's cells so an unchanged window
  is copied back instead of redrawn -- was weighed and not built: it would
  save perhaps another 0.15-0.3% of a core, and needs a console change plus
  a "what made this window dirty" rule every app must keep, where a missed
  case is a stale window. Measure with `/proc/<pid>/schedstat` over a fixed
  scenario, not frame counts. **The oracle that paragraph asked for exists
  since 0.99.88** (`uifuzz.py oracle`, Gitea #115): one composed desktop, one
  seed, and after every random event a snapshot compared against the same
  frame with `DT_FORCEDRAW` on, glyphs and pens. It was owed from 0.99.83,
  when the skipping shipped without it, and in between every fault in that
  work was found by the owner looking at their own screen.
- The core binary is 497 KB stripped, 22,909 lines across `src/*.c`
  (measured on 0.99.416; it was 398 KB and 17,566 lines on 0.68) -- the README and this file's opening line had drifted
  stale three times (313 KB, 358 KB, 487 KB) before being re-measured, which
  is why `tools/measure.py` exists. Per-file text size on 0.99.416, compiled
  separately with `tcc -c`: `expand.c` 69.3K, `exec.c` 50.0K, `bi.c` 44.4K,
  `edit.c` 25.1K, `daily.c` 23.3K, `lex.c` 21.3K, `net.c` 20.3K, `parse.c`
  18.1K, `var.c` 16.0K, the rest under 15K each (`mod.c` and `main.c`,
  which need `-DHIBR_SYSDIR` to compile alone, are about 18K and 15K).
  Nothing
  desktop-related is in `src/*.c` at all -- console, term, pty and hold are
  already modules, loaded on demand, and all 40 `.so` files together total
  2.5 MB outside the core. What is core but arguably language-adjacent rather
  than shell-core by this file's own "grows only for what makes it a better
  shell" test -- `net.c`, `json.c`, `text.c`, `args.c`, the interactive-only
  `edit.c` -- are also exactly the features the README leads with as reasons
  to use hibr over dash; moving any of them to a module is a product
  decision about what "just works out of the binary" means, not a cleanup,
  and has not been made.
- **An interrupted read is not an end of input, and the loop that stops at
  one loses whatever was still coming.** `xcap` collected a command
  substitution's output with `while ((n = read(pf[0], ...)) > 0)`, and
  `read` answering -1 with EINTR ends that exactly like an end of file --
  so the parent closed the pipe and the child, still writing, was killed by
  SIGPIPE: `v=$(cmd)` came back **empty, with status 141**, with nothing
  anywhere saying why (Gitea #144). A script's own trap is installed with
  **no `SA_RESTART`** on purpose -- bash interrupts a blocking `read`
  builtin so the trap can run -- so a read that must not lose data cannot
  rely on the flag and goes through `io_rdall`, which retries. The line is
  whose child the other end is: a substitution, a `:=` from a program,
  `$(< file)` and the script's own text all read from something this shell
  started or opened, which ends on its own, so they retry; the `read`
  builtin and `recv` on a socket stay interruptible, because a trap has to
  be able to break a wait that may never end. Anything new that reads a
  descriptor has to pick one of the two on purpose.
- **A check that fails one run in ten is a bug report, not a flake, and the
  gate it passed was luck.** `tests/999-waitsig.t` shipped with #143
  counting a substitution's status beside the zombies, failed about one run
  in ten on the very release it was written for, and its own comment
  explained that away as "not reliably reproducible" -- the same words that
  cost two releases on the YouTube check. It was reproducible, it was a
  *second* bug (#144, above), and sixty substitutions against a signal
  every 15 ms fails **3 runs out of 3** on the build it was shipped with.
  The rule this file already carries -- run the one scenario in a loop and
  count, then add a knob that makes the window certain -- applies to a
  check *this* work wrote, not only to one inherited.
- **A module gets colour into a window by handing over the styles, never an
  escape sequence.** sysinfo's two tones became `\033[38;5;110m` only when
  `isatty(1)`, and About captured the block with `$( )` -- a pipe, so the
  tones were dropped and the block was grey. Forcing the escapes into the
  pipe would have been no better: a window draws cells through its pane,
  not bytes at the screen, so it would have needed an SGR parser of its own.
  The answer is the shape `md lines` already had: fill the **result slot**
  with the text *and* the style of every character, as runs
  (`a:23 .:10 k:2 .:19` -- a letter and how many characters it covers, the
  whole line covered), and let the caller draw each run with a pen of its
  own theme's colour. Three things follow. The runs must be built in the
  **same pass** as the text, or they drift the moment a line holds a glyph
  of a different width. They must be **runs and not one letter per
  character** (which is what `md lines` gives, because Write edits text and
  tracks its own generations): a window redraws every frame and must not
  walk sixty characters a line to do it. And the module stays free of the
  theme -- it names tones, the app picks colours -- which is also what lets
  the terminal form keep the palette entries the pictures were drawn with.
- **`console gfx`'s `kitty 0 0` is not "no pictures here", it is "a
  terminal that could and has stopped saying".** `cn_gfx` answers
  `none 0 0` for one that never gave a cell size and **keeps the
  protocol's name once it has seen one**, so that state is reached only
  by a resize or a reattach losing the pixel size -- which is what a
  second machine joining a held session does. `dt_imgpix` read the first
  word alone and called it pixels, where `img draw`'s own gate is
  `cw > 1 && chh > 1`: one question, two rules, and the desktop's was
  wrong (Gitea #211, 0.99.175). Four callers read that answer and two of
  them pick their entire drawing mode from it -- the Browser and the
  YouTube player -- so both were asking for pixels that cannot be
  placed. **A check for this has to be driven as a sequence**: a first
  pair written from a standing start passed against the bug, because
  starting with no cell size gives `none 0 0`, which was never the
  wrong case. `Term.resize(rows, cols, 0, 0)` after a size is what
  reproduces it.
- **A role is not a colour: check what a theme actually gives it.** The
  ticket for the above asked for `DT_INFO` and `DT_WELL` for the two tones,
  and `DT_WELL` is the *surface* colour a key or a cell sits in (`#2d3748`
  on midnight) -- a logo drawn in it would have been very nearly invisible
  on the window's own face. `DT_WARN` (`#f6ad55`) is the warm role. Read
  `wm/settings.hibr` before pairing a role with a use, rather than reading
  the name.
- **Gating a window's drawing takes the `dt_want` with it.** `about_dirty`
  let About be left undrawn on a frame inside its own `AB_SLOWMS` period --
  4.0 ms a frame to 0.6 -- and the `dt_want` that asks for the next reading
  is inside `about_draw`, which is exactly what was being skipped: a frame
  some other window asked for would consume the last request, nothing would
  re-arm, and the window's readings would then wait for whatever else
  happened to wake the desktop, which in a real session is the bar's clock
  a minute later. So the dirty check asks for the frame itself when it
  answers clean. This is the Cursor Blink and icon-rescan trap again, and
  the third time it has been found: **before gating any drawing, look for
  what asks for the next frame from inside it.**
- **A frame count cannot test a `dt_want`, because other things wake the
  desktop.** The first guard for the above sent one key and counted frames
  over three idle seconds: the version with **no re-arm at all** drew 1 and
  2 frames, against 1 for the version with it -- the icons' mount rescan
  and friends are enough to hide the difference entirely. The test asserts
  on `DT_WANT` directly instead (`none` against `2980`), which is the
  contract rather than a symptom of it. And when a probe is compared
  against a deliberately broken copy, **check the file after restoring it**:
  a `cp` back that silently did not take made two runs of that comparison
  identical and both of them meaningless, which is the same lesson as
  `git stash push` not stashing a committed change.
- **Only a subscript *written* as a bare `@` or `*` is the all-form; one
  that merely expands to one is a key.** `xkeys` decided on the
  subscript's expanded text until 0.99.118, so an entry named `*` or `@`
  could not be read back at all: `${M["*"]}` answered the whole map joined
  and `${#M["*"]}` answered how many entries there were rather than how
  long that one was. It asks the word now (`xallw` -- one unquoted run of
  text that is exactly `@` or `*`), which also makes `${M[$i]}` with `i=*`
  read that entry, as bash does. Gitea #148, `tests/196-star-key.t`.
  Two things worth keeping from how it was found. It arrived as `console
  pen: #cbd5e0 #4fd1c5 ...: not a colour` from `widgets/putruns.hibr`,
  whose obvious name for "any letter not named" was `*` -- which reads as
  the widget building a bad spec rather than as the shell being unable to
  read one key, and the widget's default pen is still called `else`
  because that says what it means. And the rule was in **one of the two
  splitters**: `bi_keys` honoured the quote mask, which is why the
  assignment and `unset` were right all along while every read was wrong.
  A rule that lives in two places is a rule that is kept in one of them.
- **`TB[id]["ver"]` starts again at 0 with `tb_set`, so a cache keyed on it
  misses a whole new document.** `widgets/textarea.hibr` says this in as
  many words and offers `gen`, which never repeats, for exactly this; the
  diagram editor keyed its render on `ver` anyway and a document replaced
  wholesale was never drawn again -- the window kept the previous diagram,
  which looks like the module failing to parse the new text. `ver` is for
  "has this been edited since it was saved"; `gen` is for "is what I
  computed from this text still the right answer".
- **A `show`-style flag that one loop computes and three others read has to
  be computed the same way in all four.** Write draws a ```` ```mermaid ````
  block as a diagram, which means the opening fence takes the diagram's
  rows, the body takes none, and the whole block shows as its source when
  the cursor is inside it. Four loops in `write_draw` count rows -- where
  the cursor is, which line the top of the screen holds, what each screen
  row draws, and which line was clicked -- and the first of them was left
  computing `show` the old way, as `[ "$i" = "$cr" ]`. It therefore counted
  the *diagram's* three rows for a fence line the others counted as one,
  and **the cursor was drawn two rows below where it was**, over a line it
  was not on. The symptom was three characters in the wrong place
  (`f``` where ``` ``` ``` belonged) and reading them told you nothing: the
  glyph was the cursor's own, from the right line, at the wrong row. Before
  changing what a row count depends on, grep for every reader of it.
- **And a helper answering a three-way question with two values will be
  read wrong.** `wr_mmsrc` was "should this line show its source", and it
  returned *true* for a line in no mermaid block at all -- which the caller
  reads as "show the marks", so every heading drew its own `#` and every
  fence drew its style letters as glyphs, across the whole document. The
  question it is actually asked is "is the cursor inside *this line's own
  block*", which is false when there is no block; naming it that way is
  what makes the answer obvious. A screenful of wrong output from one
  inverted guard, and the three characters anybody would have looked at
  first were a different bug.
- **An ignored signal is a trap, and storing it as "no trap" loses it.**
  `b_trap` kept `trap '' SIG` as a NULL pointer, exactly like no trap at
  all, so the listing could not see it: `trap` printed nothing for an
  ignored signal and `eval "$(trap -p)"` -- the one thing that output is
  *for* -- put every ignore back as a default, which is a signal that
  starts killing the shell. An ignore is `xs("")` now; `tr_run` already
  skipped an empty command, so nothing else had to learn the difference.
  And `trap` took neither `-p` nor `--` until 0.99.119, so the round trip
  could not have worked anyway: every line it prints begins `trap -- '…'`.
  Gitea #151, `tests/197-trap-ignore.t`.
- **A signal the parent left ignored may not be trapped or reset, and the
  shell has to remember which those were.** POSIX, and bash keeps to it:
  asked to trap one, bash says nothing, lists it as ignored still, and the
  signal goes on doing nothing. `tr_wasign` answers it, asked **lazily and
  cached** -- sixty-four `sigaction` queries at startup is 32 us against a
  1.16 ms startup, and startup is the second thing this shell is measured
  on, so a shell that never mentions a signal pays nothing. The price of
  lazy is that **anything in this shell which changes a disposition must
  ask first**, or it reads its own work as the parent's: `jc_init` ignores
  four signals for job control and `tr_init` installs the `SIGCHLD`
  handler, and those are the only two in the parent -- every other
  `signal()` call in the tree is after a fork. Add one in the parent and
  this breaks silently, in the direction of refusing to trap a signal the
  script is entitled to.
- **A test compared against bash can depend on how the harness was
  invoked.** `tests/170-trap.t` prints `trap`'s listing, and bash's
  included three lines hibr's did not whenever the *parent* ignored
  `SIGTSTP`, `SIGTTIN` or `SIGTTOU` -- which a shell doing job control
  does. It failed two release gates for 0.99.117 and passed every run by
  hand, which reads as load and never was: thirty runs under six spinners
  failed thirty times and the one-liner
  `bash -c "trap '' TSTP; <shell> -c trap"` shows it in a second. The test
  was right and the shell was wrong both times. Before believing a
  compared-against-bash test is flaky, run the comparison by hand from a
  shell set up the way the harness's was.
- **A thing built and then not handed over is worse than one not built, and
  Sheet was the proof.** Its formula language -- `=` and then hibr, every
  named cell a variable, every range an array, the whole thing sandboxed
  under `--plan` -- was documented in thirty-six lines at the top of
  `apps/Office/sheet.hibr` and nowhere else: no toolbar, no Help, no
  example, no page under `docs/`. Reported as *"I have no idea how to use
  it this way ... there are no examples either"*, which is not a missing
  feature, it is work already paid for and never delivered. Four things
  fixed it and the cheapest was the best: **the formula bar says what a
  formula looks like when the cell is empty**, so the language is taught at
  the one moment it is needed, for no layout change at all. Before building
  a feature to answer "I don't know how to use this", look for whether the
  app can simply say so where the question is asked.
- **Before building what a report asks for, check it is not already
  there.** "There is no toolbar even" was read as "add a formula bar", and
  Sheet has had one since it was written -- row one is the cell's name and
  its source, editable. What it had never done was *look* like one. The
  release that followed is an `fx` mark, a hint, a Help window, an example
  and a page; the formula bar itself needed one character.
- **An app's row numbers belong in named constants the moment a second one
  is added.** Sheet drew its formula bar at 1, its headers at 2 and its
  grid from 3, as literals in eight places including both of `ss_at`'s --
  where a missed one is a click that lands on a different cell than the
  pointer. Adding a toolbar row moved every one. They are `SS_TBAR`,
  `SS_FBAR`, `SS_HROW` and `SS_ROW0` now, and `tests/apps.py`'s own
  `shcells` takes a **sheet** row rather than a screen row for the same
  reason: fourteen checks each held a screen row of their own and all
  fourteen broke at once.
- **A test fixture that bypasses the thing being tested proves nothing.**
  Checking the new toolbar, a cell was set by writing `SC[$id][...]`
  straight into the app's own table -- and clicking Bold made the value
  *vanish*, which looked like a real bug for several minutes. It was the
  fixture: `ss_toggle` writes the format and re-renders from the db file,
  where a hand-set cell does not exist. On a real sheet the same click
  works. This is the "fixed input standing in for a real command's output"
  trap in its other form -- not a wrong value, a wrong *store*.
- **Sweep the whole family, not the one form reported: it is thirty seconds
  and it found two more bugs.** `${#@}` answered `strlen` of the joined
  parameters (Gitea #152, 0.99.121) because `V_LEN` on a part named `@` or
  `*` fell through to "length of this parameter's value" -- `$@`'s value
  being the join. The fix is four lines; what was worth more was running
  `${#X}` for **every** special parameter side by side against bash, in one
  loop. `@` and `*` were the reported pair, and `${#-}` came back 2 in bash
  and 0 here -- because `$-` is `case '-': return "";` in `xval`, which is
  also a wrong answer to `case $- in *i*)`, the interactive test
  `/etc/skel/.bashrc` on this box uses and seven scripts in `/usr/bin`
  name. Asking the next question -- can a shell even be *made*
  interactive -- found that `main.c`'s own option loop `break`s on the
  first thing it does not know and treats it as the script name, so
  **`hibr -x script`, `-e`, `-u`, `-o errexit`, `-i`, `-s` and `-f` are
  each refused as `No such file or directory`**, and a `#!/usr/bin/hibr
  -e` shebang exits 127 (Gitea #153, fixed in 0.99.122). `hibr -x` is the first thing
  anybody types to debug a script, and it had never worked. A one-line
  `for f in ...; do` comparison against bash is the cheapest tool in this
  tree; run it over the whole family whenever a single member is reported.
- **A branch that was unreachable was only unreachable because of its one
  caller, and a new flag is how it stops being.** `jc_init` opens with
  `while (tcgetpgrp(s->tty) != (s->pgid = getpgrp())) kill(-s->pgid,
  SIGTTIN)`, and `tcgetpgrp` on anything that is not a terminal answers -1
  for ever: **an infinite loop signalling its own process group**. It had
  been there for the life of the file and could not fire, because the one
  call site was inside `if (isatty(0))`. 0.99.122's `-i` -- an interactive
  shell on a pipe, which is what bash's `-i` is -- made it reachable in the
  same commit that added the flag, and nothing would have failed loudly:
  `hibr -i < /dev/null` would simply never have come back. The guard belongs
  **inside** `jc_init`, whose precondition it is, not at the new call site.
  When a flag widens how something may be entered, read the preconditions of
  everything it now reaches, not only the code being added.
- **A mode that means "run nothing more" borrows the flag the hot path
  already loads, rather than adding a check to it** (Gitea #154, 0.99.142).
  `set -n` took effect from the next *line*, not the next command, because a
  script runs as it is read one command line at a time (ADR 0026) and
  `noexec` was checked at exactly that granularity -- so `set -n; echo X`
  printed `X` where bash and dash both print nothing. The obvious fix is a
  check in `ex()`'s prologue or `ex_cmd`, which this file already prices at
  **42 instructions per loop iteration**; instead, `noexec` turning on sets
  `s->stop`, which that prologue already loads beside `quit`, `ret`, `brk`
  and `cont`. Measured over 20,000 `while` iterations: 265,715,368
  instructions against 266,395,171, **+0.26% of which every byte is
  `__strcmp_avx2`** taking a different path for the same calls -- every hibr
  function identical, which is the address-sensitivity trap above and the
  reason a total is never the answer on its own.
  Three things that are not details. The read loop **clears** that stop
  before the next line, or the parse would stop there and a syntax error
  further down would go unreported, which is what `noexec` is *for*. Only
  the **outermost** text clears it (`sh_runx` counts its own depth): a
  nested one is an `eval`, a `source` or a trap body, and
  `eval "set -n; echo A"; echo B` has to stop the caller's list too, as
  bash does -- the first version cleared it everywhere and printed `B`. And
  an **interactive** shell never arms it, because bash's documentation says
  interactive shells ignore `noexec`, which also means `pr_hook`'s own save
  and restore of `stop` can never undo this.
- **Two spellings of one setting want one reader, which is ADR 0017's
  argument a level up.** `set` mapped `-e -u -x -C -H -S` to shell fields by
  hand and `main` understood none of them, so the command line and `set`
  were two lists that could disagree -- and did: `set -o noexec` worked
  where `set -n` was an unknown option, and `hibr -x script` read `-x` as a
  filename. `sh_optch` turns a letter into an option *name* and goes through
  `sh_optset`, so both reach the one namespace and a letter added later
  reaches both; `$-` is built from the same table (`sh_dash`), which is what
  keeps it from becoming a third list. How the shell was started is two
  spare bits of `sopt` (`O_DASHC`, `O_DASHS`) rather than a field on `sh`,
  so the ABI did not move; they are set once in `main`, are not in
  `sh_optnames` so `set -o` cannot reach them, and travel with every fork --
  a subshell and a `$( )` under `-c` both still answer `c`, which is what
  bash does (`hBc` in all three places, in both shells since 0.99.428,
  when `-B` and `-h` became options hibr accepts as always on).
- **`console flush` is not idempotent for a picture drawn under the text,
  and a second flush in one frame is how that bites.** What keeps such a
  picture is the caller placing it again (ADR 0037), so `cn_imgcheck` asks
  "was it placed since the last flush" -- and a flush that follows no
  drawing at all answers that question about a frame that never happened.
  `wm/shot.hibr` ends with `dt_draw; console flush` and `dt_draw` has
  already flushed, so **every screenshot was taken with the wallpaper
  deleted from the terminal** (Gitea #118, 0.99.123). The console counts
  writes (`cn_wrote`) and a flush that follows none retires nothing. The
  general shape: a function whose job is to ask "is this still wanted" must
  know whether anything could have answered since it last asked.
- **A timer that is not reset fires again on the next frame, for ever.**
  `dt_saverstart` reset `DT_SAVERFROM` and not `DT_IDLEFROM`, and the path
  where `sv_begin` *fails* -- no savers installed -- leaves `DT_SAVING`
  empty, so the next frame is an ordinary one and `dt_saverwait` finds the
  idle time up again: clear the screen, force a full redraw, repeat. 57
  frames and 5.2% of a core in four seconds, against 8 and 0.5%. A
  measurement rather than a count is what makes that testable: the frame
  count alone was 37 against a threshold of 40, which is a check that
  passes the bug on a slow box, so the check asserts frames **and** CPU.
- **Where an app is listed is data, not a path, which is why the taxonomy
  needed no new mechanism.** `DT_APPS[n]["dir"]` is whatever
  `DT_APPDIR_CUR` said when the app was sourced, and `dt_appplan` turns a
  folder into a submenu and recurses on `prefix/child` -- so `da_apps`
  setting `DT_APPDIR_CUR="Desk Accessories"`, a folder no folder had, was
  already the whole trick. 0.99.126's split is a different answer to that
  one question: `dt_apps` says `Applications` or `Applications/<sub>`, and
  `dt_sysapps` says **nothing**, which is what lists an app on the hibr
  menu itself. Before designing a menu change here, look at what the plan
  is built from -- it was two lines, not a mechanism.
- **A submenu inside a submenu lost its grandparent.** `dt_drop` drew
  `MB_OPEN` and `MB_PAR`, and `MB_PAR` is a *single global* holding the one
  menu `dt_mdown` came from -- fine while nothing nested twice, and at
  depth two the top of the chain simply stopped being drawn and the parent
  jumped to the bar menu's own column. Each submenu records its parent now
  (`MB[i]["par"]`, set by `dt_sub`, which already had it) and `dt_drop`
  walks the chain outermost first. Navigation was never broken -- `right`
  calls `dt_mdown` first and only falls through to the next bar menu when
  the highlighted row has no submenu -- which is worth knowing before
  believing a nesting probe: **a probe that sends one key too many tests
  the wrong row**, and the first one here moved the highlight off
  Applications and onto Quit, then read "right does not open a submenu".
- **A renderer that skips an escape by advancing two bytes writes the rest
  of it on the screen.** `tools/screenshot.py` makes every picture in the
  documentation and claimed each was "provably a real render of real
  output"; its feed loop ended in `if ch == "\x1b": i += 2; continue`, so an
  **APC**'s base64 (a kitty picture, tens of thousands of characters) and an
  **OSC**'s payload were fed to the grid as text -- the harness's own
  `ESC ] 7777;idle;N;M BEL` among them, measured as a grid row reading
  `hello7777;idle;0;4` where the terminal showed `hello` (Gitea #181,
  0.99.148). The text is not the worst of it: **the cursor advances with
  it**, so every cell written after it in that run lands thirteen columns
  off, and the shipped `desktop-strip.png` is missing the word *File* from
  its menu bar because of it. `tests/screen.py` had kept DCS and APC out of
  its own model since it was written, with a comment saying why; the tool
  was a second model that never learned it -- **two parsers of the same
  stream is one too many, and the newer one will be the one that is
  wrong.**
  The other half is the shape to remember: once the payloads were skipped
  properly the tool still could not show a **picture**, because a bitmap is
  not cells and the cells one covers are deliberately blank (ADR 0037). A
  faithful render decodes the transmission, inflates it when the control
  says `o=z`, and **scales it to the cells the placement names** -- the
  wallpaper is sent at half size and the terminal scales it up, so a
  renderer that pastes at the payload's own size draws a quarter of a
  screen. A sixel is skipped rather than drawn, deliberately: it is paint
  with no placement, so there is no rectangle to be faithful to.
- **A glob list is where coverage goes to hide, and the documentation check
  was itself one.** `531-doc-examples.t` opens by saying every page is held
  to its examples and then **named its pages one by one**; `docs/sheet.md`
  arrived in 0.99.120, was never added, and had never been checked once when
  this was found in 0.99.138. It globs `docs/*.md` now. The same release
  found that `apps`, `vw` and `desktop` -- the three things installed as
  **commands** -- had no reference page between them, because
  `530-docs.t` requires one for every *builtin* and an installed command is
  not a builtin, so no rule ever asked. Before trusting a check that takes a
  list of files, read the list; and when adding a kind of thing the project
  ships, ask which existing rule would notice it missing.
- **A glob list is where coverage goes to hide.** `540-examples.t`'s
  "no window content draws at absolute screen coordinates" listed
  `apps/*.hibr` and not `apps/*/*.hibr`, so **Office, Internet and Games
  were never checked** -- and the moment they were, the check's own
  pattern turned out to read only the word after `put`, calling
  `console put -r -p "w$id"` absolute. Two bugs, one in coverage and one in
  the rule, and the coverage one hid the rule one. When a check takes a
  list of files, read the list.
- **A number that is always the same as another number is a column of
  noise.** Nineteen of thirty-six modules declared a version that was not
  their own: eight carried `HIBR_VER`, so `mod list` printed `sys 0.99.124`
  -- telling you only which shell you were running -- and eleven carried
  the release they were first written in (`0.21`, `0.22`, `0.24`), which is
  the same mistake running slower. Nothing *compares* a module's version
  (the `abi` decides whether it loads; an interface's own number decides
  whether a provider and a user agree), so the field was free to mean its
  own history all along, and `mods/README.md` now says what it means: 1.0
  once a module does what its README says, 0.x while it does not. The tell
  was in the release ritual rather than in the code -- **a recorded test
  that must be hand-edited on every release is recording the wrong
  thing**: `tests/090-module.expected` held `sys <the shell's version>` and
  was edited beside `HIBR_VER` every time, for twenty-odd releases
  (Gitea #162). And the same stale number was sitting in
  `docs/modules.md`'s own `mod avail` transcript as `0.68`.
- **A quick gate is only quick while the affected set is small, and the set
  is large exactly when the change is riskiest.** `asan.py --quick` asks
  `affected.py` what a changed module reaches, and a change to console,
  term, pty or hold pulls in every suite the desktop draws through -- so
  0.99.123, whose only C change was in `mods/console/`, got a quick set of
  **thirty-eight** suites, most of them driving a pty, running beside
  `all.py`'s own thirty-eight. About eighty ptys at once, and the gate
  failed **twice**, on four different checks in Write's file-dialog
  section, each of which passed every time alone (`apps_reach` 127/0 twice,
  `935-adopt` 5 of 5 under the sanitizer build). Run **sequentially** both
  halves were green. So the rule this file already carries for the *full*
  sanitizer run -- never beside a gate -- applies to the quick one too once
  its set is large; `asan.py` prints a line saying so past `QUICKMANY`
  suites -- which, with `QUICK` grown to 22 suites, is every quick run now,
  so read it as "always run --quick alone" -- because the operator is the
  only one who knows whether `all.py` is running. Before believing a release broke a check, ask how many ptys
  the gate was running.
- **`Term.keys` makes a key early-proof, and nothing makes what the key
  *causes* early-proof.** The marker a key waits for says the desktop drew
  a frame, not that a dialog finished opening, a folder finished listing, a
  preview finished drawing or a window finished being retitled -- those
  happen after it. So a check that pads with a fixed pause
  (`[..., b"o", 0.5]`) is a check that holds only while the box is quiet,
  which is why the file-dialog family failed under a doubled gate and
  nowhere else. `Term.until(cond)` waits for the thing: text, or a function
  given the screen. **And the trap in converting one: a condition that is
  already true waits for nothing.** 0.99.120's own Tour check cannot wait
  for `Sheet [Tour]`, which is there as soon as the window is -- it waits
  for a *worked-out value*, since every formula in the tour forks a
  sandboxed hibr of its own. Convert a pause only with evidence it fails,
  and pick a condition that can only be true afterwards.

---

[← the subjects](README.md) · [← documentation index](../README.md)
