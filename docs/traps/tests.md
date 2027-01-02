# Tests: faults already met

Here: what makes a check worthless, slow or wrong now and then. Search for the word you are working on.

- **`&` must wrap only the last and-or list**, not the accumulated sequence.
- **`$$` is captured at startup**, not `getpid()` at expansion time.
- **`R_DUP` with a `{name}` variable** must act on the fd in the variable.
- **Redirection failure on the exec-in-place path** must `_exit`, not exec.
- **Arithmetic overflow** is done in unsigned and cast back; `INT64_MIN / -1`
  is special-cased. Keep the evaluator clean under UBSan.
- **Builtins parsing their own flags must stop at the first non-flag**, so a
  subject like `-rw-r--r--` isn't mistaken for an option.
- **A too-broad skip in `tests/diff.py` reports success.** Its `DELIBERATE`
  patterns must match only the construct they name; filtering on `{` for brace
  expansion also caught `${x}` and every function body, skipped three quarters
  of the runs, and made a silent generator look like a clean shell.
- **The line editor can only be tested through a pty**, which is what
  `tests/editor.py` is for; `tests/run.sh` cannot reach it, because the editor
  runs only when stdin is a terminal. Do not name that file `pty.py` or
  `tty.py` -- either shadows a module `pty` itself imports, and the failure
  reads as a circular import rather than as a name clash. The same goes for
  any standard-library name: the Calendar's suite was first
  `tests/calendar.py`, and `tests/davserve.py`, started from it with
  `tests/` first on its path, imported `http.server`, which imports
  `calendar` -- the suite itself, which started another server. About
  2,900 servers had forked before it was found. It is `tests/calapp.py`;
  check a new suite's name with `python3 -c 'import NAME'` from outside
  `tests/` first.
- **Object reads are bounded.** `grepo.omax` caps how large an object may
  inflate to (`PROMPT[git][max_object]`, 4 MB by default), so a crafted object
  cannot make a prompt allocate hundreds of megabytes. Pack entries are bounded
  again by the size their own header declares, and delta chains by
  `OB_MAXDELTA`. Real chains reach depth 50.
- **Mode changes are compared separately from content.** A `chmod -x` leaves
  the blob identical, so checking the hash alone reports the file as clean.
- **The racy-index rule is git's**: an entry is suspect only when the index is
  older than the file, or the same second with `index nsec <= file nsec`. A
  looser rule rehashes the whole tree on every prompt.
- **A map drawn by eye is wrong.** The world map in `examples/traceroute.hibr`
  scored 46% when hand-drawn — over half of real places fell in the sea. It is
  now written as longitude ranges per latitude band, which can be checked
  against an atlas, and scored against every coordinate in `zone1970.tab`. Do
  not adjust it by eye; re-score it.
- **A sanitizer run can hang and spin.** One was found at 100% of a core after
  21 hours -- a `tests/120-bg-order.t` under ASan from the previous day. It
  does not reproduce, so it is intermittent rather than fixed. After sanitizer
  work: `ps -eo pid,etime,pcpu,comm | grep hibr`.
- **`/proc/[pid]/stat` field three is a letter.** A loop that skips fields by
  reading numbers never passes the process state, and every field after it
  reads zero -- which looks like an idle machine rather than a parsing bug. The
  command name is in brackets and may contain brackets, so it is found from the
  *last* `)` in the line.
- **A string index matches a prefix.** `index("### A vi")` found
  "### A visual traceroute" and an edit anchored on it silently removed three
  sections of `docs/backlog.md`. Anchor on a whole line, and check the section
  count before and after.
- **A round of probes must be spaced, and collected between the spaces.**
  Sending every hop limit at once is what makes a live traceroute fast enough
  to watch, but routers rate limit their ICMP and the queueing lands in the
  timings -- the same hop reads 35 ms probed singly and 520 ms in a burst. So
  the sends are spaced, *and* replies are picked up between them: timing a
  reply when the round ends rather than when it arrives charges the wait for
  later hops to the earlier ones, and a LAN gateway reads 200 ms. Either half
  alone is wrong, and each looks plausible on its own.
- **A damage-based renderer cannot be tested by grepping its output.** The
  display sends only the cells that changed, so the byte stream holds
  `78-200/200` where the display reads `178-200/200`. `tests/most.py`
  reassembles the screen from the escapes and asserts on that; four checks
  looked like real failures until it did.
- **An indirect expansion carries its modifier in a flag bit.** `${!ref:-d}`
  needs both the indirection and the `:-`, and `part` is public, so `V_INDF`
  (0x100) is ORed into `p->op` rather than a field being added to the struct.
  Anything comparing `p->op` for equality must therefore not expect to see a
  flagged op, and `xvar2` is given a copy with the bit stripped.
- **Run the sanitizer suite under `timeout`, and check for orphans after.**
  A run has now hung twice, on different tests (`120-bg-order`, then
  `140-case`), and an orphaned `tests/run.sh` reparented to init keeps
  spawning `hibr.asan` for hours, competing for ptys and making unrelated pty
  suites hang. It has not reproduced on demand either time. `ps -eo pid,ppid,cmd
  | grep run.sh` before believing a pty suite that stalls.
- **`tests/750-pty.t` flaked, and the cause was the test.** It failed now
  and then under a full run and once in fifteen alone, showing "drew its own
  prompt: 3" for 1, and then "saw it echoed and run: 2" for 1: each check
  counted matching lines, and how many arrive within one read is timing.
  Each asks whether the thing appeared now, and the echo check reads until
  the command's output is there -- after the prompt, on the prompt's line --
  rather than a fixed number of times (0.79). Before believing any pty
  test is intermittent, read what it counts.
- **There is one pty harness, `tests/screen.py`.** There used to be six
  `run()`s and five terminal models across the full-screen suites, differing
  only in timings, so a fix to one fixed one. Anything a new suite needs goes
  into `screen.py`; do not start a seventh copy, and do not write a throwaway
  renderer either — `python3 tests/screen.py <args>` runs hibr and prints the
  screen. Its `tree()` is deliberately not called `path`, which would be
  shadowed by the parameter of that name in half the suites and fail as
  "'str' object is not callable" a long way from the cause.
- **Lengths and slices count characters.** `${#s}`, `${s:i:n}`, `str len`,
  `str slice` and `str index` all count characters; `str pad` and `str width`
  count *display columns*, because padding exists to line columns up and `漢`
  is one character in two of them. See `docs/adr/0021`. The byte-based version
  drew a box border nine characters long with half a character on the end.
  Anything new that measures text has to pick one of the two on purpose.
- **Do not write a wrapper through a path that may be a symlink.** A
  sanitizer wrapper written to a scratch `build/hibr` that was a symlink to
  the real one replaced the shell binary with a 65-byte script, and every
  suite run after that would have tested the sanitizer build. `rm` the path
  first, or give the wrapper a name of its own.
- **A check that compares glyphs across two snapshots seconds apart must pin
  the clock; one that compares pens is immune, and that asymmetry is the
  tell.** `orpath` and `dragsteps` pin the bar's clock with `DT_BARTIME` and
  say why; the note-overlay check in the same file never did, and it failed a
  release gate at **584 of 585** with the other forty suites green and nothing
  in that release able to reach it -- the session loads no apps at all. What
  named it was the pair: the glyph comparison failed and the pen comparison
  beside it passed, because a minute turning is `13:58` against `13:59`, one
  glyph and no colour. Run **before** calling it a flake, which this file's own
  rule demands: starting the run so the boundary falls between the two
  snapshots differed on **4 of 4**, every time in row 0 at columns 61-64, and
  was clean on **3 of 3** with the clock pinned. The bare-window shadow check
  two screens down compares `leftp == drew.p` and needs nothing, which is why
  only one of the two was ever exposed. So the rule is not "an oracle pins the
  clock" -- it is that anything changing on its own has to be pinned out of a
  *glyph* comparison, and the cheap way to tell whether a check is exposed is
  to ask which of the two it reads.
- **A one-letter name in `tests/apps.py` can drag another section into a
  part.** `appslice` reads each statement's free names to decide which
  earlier statements a part needs, and a comprehension's own variable looks
  like a free name: a `for l in ...` in the terminal section pulled in the
  Shortcuts section's `l = ...` and with it a `len(ORDER)` that part never
  defines -- `NameError: name 'ORDER' is not defined`, in a check about
  process titles. Name a comprehension variable after its check.
- **`ob_hex` does not check what follows the digits**, because in `packed-refs`
  an object name is followed by a space. Callers check the length.
- **`tests/desktop.py`'s own "an app with no key handler cannot swallow
  one" flakes at about 4% in complete isolation**, found while chasing a
  suspected regression from a startup self-heal in `dt_run`, initially
  reverted for it -- and wrongly suspected at first: a 0-failures-in-60
  comparison run against the code from before that change looked like a
  clean baseline, and was actually just luck (a 4% rate and zero failures
  in 60 tries are compatible about a third of the time; the tell was a
  *matched* 100-run baseline on the unmodified code turning up 4 failures
  of its own). `Term.__init__` sets the pty's size with an explicit
  `TIOCSWINSZ` right after fork, in the parent, racing the child's own
  startup before `cn_hook` has necessarily installed its SIGWINCH handler
  -- a plausible mechanism, not a confirmed one; disabling that resize to
  test it made every run fail for an unrelated reason (the desktop then
  starts at whatever degenerate size a pty defaults to) rather than
  isolating anything. Not yet root-caused. Reproduce with a tight loop
  calling `run(QUIET)` — the one at the bottom of `tests/desktop.py`'s own
  "an app with no key handler" section — 100 times outside the rest of the
  suite; expect 3-5 failures, all `sc.quit == False` with the screen itself
  drawn correctly, meaning the desktop is up and drawing fine and only the
  quit key's own delivery is what occasionally misses its 1.2s window.
  The self-heal itself went back in afterward, unconditional this time
  (always `console reassert` on the first idle tick, not only when the
  re-read size differs) -- a real Mac confirmed the black screen was
  *indefinite*, not merely past cn_size's own retry budget, so nothing
  about waiting longer was ever going to fix it, and only an unconditional
  repaint covers both "the size was wrong" and "the size was fine but the
  terminal never rendered it" without knowing which one it is.
- **Quoting is not a property of a line.** A rewrite that decides whether a
  `$1` is live by scanning one line at a time is wrong for the second line
  of a single-quoted string that opened on the first -- which is exactly
  where an `sh -c '...'` script or an awk program keeps a `$1` that belongs
  to the child. The 0.44 conversion rewrote two of them to `$id`, and Set
  Date & Time set the clock to an empty string under sudo. Anything that
  edits shell source mechanically has to carry quote state across lines,
  and to be checked against the old text with it.
- **A census of calls only knows the calls the suites make.** The 0.44
  conversion took each function's arity from what the suites showed it
  called with, and a callback the suites never reached got only the names
  its old `local` line had given -- three for a `_click` the window manager
  calls with four. Thirteen shipped refusing their own window manager, and
  worse, one that *was* reached (`tasks_wheel`) had only ever been called
  directly by a test with two arguments, so the census recorded two and the
  real wheel, with four, failed. Evidence from use is only evidence for the
  paths used; a contract has to come from the caller. `tests/540-examples.t`
  now reads which prefixes are windows, panes and strip modules from the
  desktop's own registrations and fails a callback that names fewer
  arguments than it is handed.
- **A pty suite waits for the desktop, not for the clock.** Every key used
  to cost a fixed 0.45s and every session a fixed start and a full 1.2s
  quit, so the suites were 99% asleep: `most.py` did 0.2s of work in 35s,
  and a full run took 35 minutes. The desktop now prints an idle marker
  under `HIBR_TESTIDLE`, with the count of input bytes `console consumed`
  says it has read, and `Term` waits for the marker that has caught up with
  what it sent -- the count is what stops a frame a timer asked for (the
  clock, a blinking cursor) being taken for the key's. What that exposed:
  tests that padded time with harmless keys (a snake's `z`s) now say
  `feed=[..., 3.0]`, and a terminal window's program needs a moment to start
  before a key reaches it (`apps.py`'s `run` gives it one). All of it runs
  side by side with `tests/all.py`, in about 150 seconds.
- **A pty suite's count is counted, not assumed.** `report(N)` used to print
  N minus the failures, so a check never reached still read as a pass.
  `tests/screen.py` counts checks as they are made and fails a suite whose
  count is not its plan.
- **Random input finds what the suites were never asked.** The fuzzer's
  first run rebound a shortcut through the Keyboard pane and then pressed
  it; the detach key was not gated the way its dimmed menu item is. Keep
  its targets to what cannot touch the machine: Task Manager, Files,
  Terminal and Date & Time stay out until a sandbox makes them harmless.
- **An error must follow what was printed before it.** stdout is buffered
  when it is not a terminal and stderr is not, so `echo start; echo
  "$missing"` into one pipe printed the error first -- wrong for a person
  reading a log and wronger for a program parsing one. `lg` flushes stdout
  before it writes; it runs only when there is something to report. Eight
  recorded tests had captured the old order and were re-recorded, each
  byte-for-byte the same size: only where the lines fell had moved.
- **A lint rule ships only once hibr's own scripts are clean under it.**
  Every finding in `examples/` is either a bug in the example or a false
  positive in the rule, and the second has to go before the rule does:
  the first pass found 62, of which one was real (`dt_textkey`'s `ret`
  then `return 1`). `tests/850-lint.t` fails when an example stops linting
  clean. A rule that reads another file's declarations cannot see them
  -- `declare -gA` in `wm/input.hibr` is invisible to `apps/files.hibr` --
  so a rule about arrays has to act only on arrays the file itself makes.
- **Every example in the documentation is run, or says why it cannot be.**
  `tests/531-doc-examples.t` reads every page: a ```` ```sh ```` block is
  followed by its real ```` ```output ```` (a `<!-- setup ... -->` comment
  before it supplies any file or helper it assumes) or carries `<!-- not
  run: reason -->` on the line before it, and every other code block is
  labelled (`text`, `c`, `ebnf`). A bare fence fails. Writing a page means
  running each example and pasting what it printed -- 0.69's pass over
  every page found transcripts that could not have come from the code shown
  beside them, and two pages that described `set -e` backwards.
- **A bracket pattern's `[:class:]` is `gclass`'s.** `gmatch` had no POSIX
  classes at all before 0.87: `[[:space:]]` was a bracket of the letters
  `:`, `s`, `p`... and never matched a blank. Anything that trims or
  classifies text with a class in a pattern was silently wrong until then.
- **A process substitution's descriptor starts at 60.** Left at the lowest
  free one, `<(cmd)` took 3 in `exec 3< <(cmd)`, `/dev/fd/3` became the
  redirection onto itself, and the clean-up that closes a substitution's
  descriptor closed the redirection: the read got nothing. It stays
  inheritable -- the command opens `/dev/fd/N` itself -- just out of reach
  of 0-9 and of `{var}` descriptors, which start at 10.
- **And a seek must come after them: `web tapseek` can only queue back an
  init segment it has already seen.** The other half of the same rule,
  found 90 releases later (Gitea #135). The app takes a video up where it
  was left -- from the history, or after the page's player gave up and was
  loaded again -- by seeking, which drops our player and asks the tap to
  queue each stream's init again; its gate was "the page's player answers
  and knows the duration", both true the instant a page exists, well
  before it has appended anything. Asked then, `__hibrSeek` empties the
  queue and pushes back an empty `T.init`, the page's own `seekTo` is sent
  into buffers nobody has filled, and the take that follows carries one
  stream with no init segment and the other not at all (`v 53960 a 0`
  against a healthy `v 107330 a 83075`) -- so nothing decodes again, ever:
  the picture stays on the last frame it had and the clock stops dead at
  the second it gave up. The gate is now "the tap has handed us bytes of
  this stream" (`YT[id]["fed"]`, put back to empty by a reset), which is
  exactly when there is an init to queue back. **Half** the runs of the
  suite's own check for the page giving up, in complete isolation -- which
  is what two releases' worth of "a load flake" turned out to be: a check
  called flaky twice and released past. Before believing a full-screen
  check is a flake, run the one scenario in a loop and count; and when a
  check only fails half the time, add a knob that makes the window
  certain (`ytserve.py`'s `/control?slow=VID:MS` and its `/early` count)
  rather than leaving the guard to luck.
- **A page's sound can be recorded only as the whole tab, and only from
  an unmuted browser** (Gitea #305, 0.99.263). An element's
  `captureStream()` is the obvious way and works on a test page -- and
  throws `SecurityError` the moment the media comes from another origin,
  which is every real site, since media lives on a CDN: measure with the
  file on a second server, never the page's own. Tab capture
  (`getDisplayMedia`, `--auto-accept-this-tab-capture`) reaches it, but
  under `--mute-audio` it records silence, so the mute had to go; its
  voice processing must be off or a steady note sinks; and accepting a
  tab's capture without asking hands any page the pixels of whatever it
  frames, so a page's own call is refused in every frame and only the
  module's script keeps the real one. And the autoplay half: a gesture
  given after load comes after the browser refused the page's
  `autoplay`, so what was refused is played again, never assumed.
- **A queue that drops its oldest when full keeps the future when nobody
  takes from it.** The media player's frame queue made room that way, and
  a window that is not drawn takes no frames, so on another workspace or
  under the saver the decoder dropped the present, frame by frame, until
  it held only what was seconds ahead -- and a shared "is it full" gate let
  it run faster than the clock, since the sound thread waited on the
  picture's queue too and the gate opened every time the sound dipped.
  The picture stood still on coming back (Gitea #288, 0.99.262).
  `mv_prune` drops what the clock has passed, drawn or not, and each fed
  thread waits on its own queue. A check for it needs a clip longer than
  the queue: the suite's twelve-second one ran out of input before the
  race could pass the clock, and passed against the bug.
- **A timing check waits for the thing, and widens under the
  sanitizers.** `tests/media.py` and `tests/youtube.py` wait on the
  condition with a deadline rather than a fixed sleep, and scale their
  windows by `SLOW` (4 under `ASAN_OPTIONS`): the sanitizer build decodes
  several times slower, and three suites at once slower still.
- **A suite's helper that runs hibr outside `Term` reads the owner's own
  config.** `Term` gives every session its own `XDG_CONFIG_HOME`, but
  `tests/apps.py`'s `panefull` ran `<pane>_rows` in a plain subprocess --
  so the day the owner set up a WebDAV server, the Network Servers pane
  had a row more there than in the isolated session it was compared with,
  and a dropdown check clicked the wrong row. Anything that runs hibr for
  a test gives it a config folder of its own.
- **A test PAM stack must look like a real one, or it says something
  else.** pam_exec reports a failed check as "System error", not
  "Authentication failure", and a stack whose every `auth` module ignores
  `pam_setcred` (pam_exec does) fails `auth open` with "Permission denied"
  on the *right* password. A suite's stack decides with
  `auth [success=1 default=ignore] pam_exec.so ...`, refuses with
  `pam_deny`, and ends with `pam_permit` for the credentials. Tests give
  PAM a folder of their own with `auth check -c` / `auth open -c`
  (`pam_start_confdir`, which OpenPAM lacks -- these tests are Linux only).
- **And that shape does not transfer to AF_UNIX, which is where it was
  needed next.** `hd_dial` was given `net_conn`'s pattern for #204 and
  measured against a wedged Unix listener before being believed: a
  non-blocking `connect` to a **full backlog** answers **`EAGAIN`**, not
  `EINPROGRESS` -- nothing is in progress, the queue is simply full -- and
  a `poll` for writable then returns **at once** with `POLLOUT|POLLHUP`
  and **`SO_ERROR` 0**. So by TCP's rules it reads as a successful connect
  and hands back a descriptor connected to nothing; the `SO_ERROR` check
  that saves the TCP case cannot save this one, and a path with no socket
  at all answers identically. What works is retrying **the connect
  itself** against a `CLOCK_MONOTONIC` deadline, since only a connect can
  learn that the queue has room -- and it is kinder to the wedged server
  too, because a try that fails this way enqueues nothing, where the
  blocking call left another connection on the queue every time anything
  retried. **Two address families, two shapes; measure the one you are
  about to use.**
- **Never end a string inside a buffer you will search again.** POP's
  `po_list` wrote a NUL after the size it found in the LIST reply, and every
  later message's search stopped there: all sizes after the first read 0.
  Copy the piece out (`s_add` with `strcspn`) instead.
- **A test's stand-in server can be the slow part.** The first 1000-message
  sync took 44 s, and all of it was `tests/mailserve.py` working out the UID
  set once per message -- quadratic, 200 ms a fetch. Time the same command
  against a 10-message box before believing the client is slow.
- **Adding a field to a dialog moves the tab order a suite types through.**
  The Mail account dialog grew a Login row between the address and the name
  (Gitea #157), and the four new checks for it were not the only ones that
  failed against the release before: **seven** did, because the existing
  checks walk the dialog with `\t` and everything after the new row shifted
  by one -- `Pat Doe` went into the login field and the account saved with
  the wrong everything. That is the Control Panel picker's row-arithmetic
  trap in a different shape, and the cheap guard is the same: a check that
  types its way through a form is only right for the form it was written
  against, so adding a row means reading every suite that tabs through it
  rather than only the one whose name matches the feature.
  The feature itself is worth remembering for its shape: `email account set
  -u` had taken a login since the module was written and `conf.c` defaulted
  it to the address, so **nothing underneath was broken and the fix was one
  row in `MLAD_ORDER`** -- the desktop simply could not say a thing the
  module had always understood. Before building a mechanism for a report
  like that, check whether the layer below already has it.
- **A suite that runs hibr itself reads `screen.HIBR`, and modules from
  `HIBR_TESTMODS`.** `tests/pim.py` first took `build/hibr` directly, and
  under `asan.py` ran the ordinary shell with the sanitizer-built modules,
  which cannot load into it: every check failed at once, which reads as
  the code being broken.
- **A one-shot code is killed by asking for another one, so the ask and the
  send cannot both be unconditional.** `vw`'s two-factor path mailed an
  emailed code on *every* attempt and then read the code off standard
  input -- and the desktop runs `vw login` as a fresh child per attempt,
  so the second attempt mailed a new code, killing the one the person had
  just read, submitted the dead one, got a 401, and the dialog asked
  again: a loop that ends in the server's own rate limit, reported as
  "pings the otp endpoint multiple times, then too many failures"
  (Gitea #206, 0.99.169). Where a code may already be waiting the code is
  **read first** and the send happens only when there is none to use; on a
  terminal the order has to stay send-then-prompt, since nothing is
  waiting there. **And the stand-in is what hid it**: `tests/vw.py` drove
  provider 1 with a code and passed, because the mailed code was a
  constant that never expired -- a stand-in whose one-shot code is not
  one-shot cannot catch a client that re-sends. `STATS["code"]` is now the
  code valid *now* and `/stats` carries it, so a check reads it the way a
  person reads their inbox. Same shape as #185, where the stand-in replied
  200 without reading the body: **whatever a stand-in accepts
  unconditionally is a hole exactly the size of that request.**
- **A check that can only pass during part of the day is not a check.**
  `tests/desktop.py`'s prayer note test set the "last looked" marker a
  second before today's Fajr and expected a note for every prayer since:
  true in the afternoon, false between midnight and Fajr, when none of
  today's has happened yet. It passed every evening for three releases and
  failed at 00:18 on the fourth, which reads as the ticker having broken.
  The ticker is what it tests, so it gives the times rather than computing
  them -- six moments just passed -- and what the sun does is
  `tests/salat_adhan.py`'s, to the minute, through the year. Anything
  resting on the clock, the calendar or the phase of the moon wants the
  same treatment: hand the code the moment, do not wait for it.
- **A click aimed at a column worked out from text that has not arrived
  yet lands on nothing.** `tests/web.py` clicked a tab's close box at a
  fixed column, computed from the title "Test page" -- and under a full
  parallel run Chromium had not delivered the title yet, so the tab still
  read "New Tab", two characters shorter, and the glyph had moved two
  columns. The click reached the app (instrumenting `browser_click` showed
  `r=1 c=12 tag=none`), found no region there, and was passed to the page
  as an ordinary click: nothing happened, and the check read as a lost
  click or a slow close. It failed three times in full runs and passed
  every time alone, which is what a load-dependent *coordinate* looks like
  rather than a timing one. `brun` now waits for the title, says so when it
  never comes, and clicks the glyph where `screen.find` says it is.
  Reproduce such a thing with `(while :; do :; done) &` per core rather
  than by running the whole suite again.
- **An oracle can be built four different ways that cannot fail, and each one
  looks like a passing test.** Every one of these was hit while building the
  `uifuzz.py` oracle (Gitea #115), and each reported a clean run:
  (1) **An overlay whose life ends between the two snapshots** is up in one and
  gone from the other -- a note with a 700 ms life against a 1.9 s compare
  cycle, and a workspace switch raises a note of its own, so it is not enough
  to special-case the event that asks for one. `DT_NOTEMS` is short enough in
  that session (200 ms) that a note's whole life falls inside `osettled`'s own
  quiet window.
  (2) **The force is a key, and a key only reaches the app that has focus.**
  Sent while the sticky note had it, `F` and `z` were *typed into the note as
  text*. The oracle window is clicked first, and both snapshots are taken with
  it focused so focus itself stays out of the comparison.
  (3) **That click raises the window, and a raise reorders the pane list**, so
  `dt_alone` sees a changed signature and sets `DT_FORCEONCE` -- which makes
  the frame right after any click a full one already. Comparing *that* against
  a forced frame compares a frame with itself. One more ordinary frame (`z`,
  which the oracle app draws nothing for) has to pass first.
  (4) **The control condition never held.** `git stash push <path>` stashes
  *uncommitted* changes, so once the fix under test was committed, three
  separate "with the fix reverted" runs were quietly running *with* it and
  reporting clean. `git checkout <previous tag> -- <path>` is the revert; and
  whatever the method, check the file afterwards rather than trusting the
  command.
  The defences that survived all four are in the test: a mark written by the
  force key, so an event whose comparison was vacuous fails loudly, and a mark
  written whenever a window is left alone, so a run in which nothing was ever
  skipped fails too. **An oracle needs a test of its own, and the test is that
  it fails against the bug it was built for** -- run it against the previous
  tag's copy of the file and watch it fail before trusting a pass.
- **An oracle that never makes the gate fire is testing the old code path.**
  Every oracle written for the skipping -- the settled one, the per-step drag
  one, and two written while chasing this very bug -- ran with **overlapping
  windows and a glyph wallpaper**, which are exactly the two conditions under
  which nothing was gated then: `dt_alone` found an overlap, so `DT_NOOVERLAP`
  was empty and the wallpaper painted every frame (since 0.99.410 and
  0.99.413 an overlapping window and the wallpaper are kept too), and with no picture there is
  nothing for the console to drop. Both of those oracles reported zero
  differing cells while the bug was live and reported by a person. An oracle
  for a saving has to be driven in the arrangement where the saving actually
  happens: windows that overlap nothing, a picture wallpaper in pixels
  (`Term(cellw=8, cellh=16)` and `HIBR_GFX=kitty`), real apps with a
  `_dirty`, and pauses long enough for the gate's own one-second ceiling to
  fall between two steps. Mask the bar's clock or pin `DT_BARTIME` while
  comparing, or the one cell that legitimately differs is the minute.
- **An oracle's snapshot is taken when the desktop has stopped drawing, not
  after a pause.** `Term.keys` waits for the idle marker of the bytes it
  sent, but a frame a *timer* asked for -- the wallpaper's once-a-second
  ceiling, the icons' five-second rescan -- lands after that marker, so two
  screenshots a second apart are of two different moments in the desktop's
  life. That made the settled oracle fail about one run in three inside the
  suite and **not once in eight runs on its own**, which is what a
  load-dependent *comparison* looks like rather than a load-dependent bug:
  under load the timer frame falls somewhere else. Wait for `Term.frames()`
  to stop advancing (`orsettled`), and do not scope the timers out of the
  session to dodge the question -- that reduces what the oracle covers.
- **An oracle that compares the end state cannot see a flicker.** The first
  one drove a drag and compared once it had settled, so a shadow blinking
  *while* the window moved was invisible to it by construction, and one
  shipped and was reported from a live session. The second drives the same
  drag twice, with the skipping on and off, and compares **step by step**,
  glyphs and pens. Anything whose fault shows only during motion needs the
  per-step form; a settled comparison is necessary and is not sufficient.
- **`archive ls` is a folder view of a tarball, not a flat listing, and it
  invents folders.** A line is `kind TAB size TAB mtime TAB name`, it lists
  **one folder at a time**, and it *implies* a folder the archive never
  declared from its members' names -- which is also how a hostile member
  arrives: `../escaped.hibr` is presented as a folder named `..` at the top
  level with the file inside it, and `/etc/x` with the leading slash already
  gone. So a safety check on a member's path must act on the path a
  **recursive walk** builds, never on a line of `ls` output: the first
  version of the application manager's own check tested the whole line,
  which is not a path, and let a climbing member through. The kind letter is
  also the only way to see a symbolic link (`l`), which a bundle has no
  business carrying.
- **A day added to an aware datetime in Python keeps the wall clock.**
  `tests/calapp.py` set a reminder due "a day and twelve seconds from now"
  as London's `now + timedelta(days=1)`, which across the October change is
  25 hours, so the reminder a day before the start fell an hour out and the
  check failed every run on that eve, in both halves of a gate (0.99.312).
  The Calendar was right; a test computing a moment does it in UTC.
- **A SOCK_SEQPACKET socket closed with unread data resets the peer, and
  the peer's read fails before it reaches what is still queued** (0.99.541,
  Gitea #560). Linux's datagram-style receive checks the socket's error
  before dequeuing, so the compositor lost the desktop's last message --
  the quit -- whenever the compositor had said something the desktop had
  not read yet as it exited: an orderly quit read as a crash, more often the
  busier the program. Anything that says a last thing on such a socket and
  then closes it says it, `shutdown(SHUT_WR)`, and drains until the peer
  closes, bounded (`fl_quitwait`). A stand-in that only talks now and then
  makes this a flake rather than a failure: `natserve.py`'s `LOG.chatter`
  is what makes it certain.
- **A check that preloads a library never ran under the sanitizers.**
  ASan refuses to start when another library comes before its runtime
  ("ASan runtime does not come first in initial library list"), so
  `tests/desktop.py`'s slow-disk checks, which `LD_PRELOAD` a stand-in for
  `rename`, saw a desktop that never drew -- every wait `None` -- in every
  sanitizer run, and read as the desktop being slow there. It failed the
  same at v0.99.552 as on the day it was found (2026-11-18). A suite that
  preloads adds `verify_asan_link_order=0` to `ASAN_OPTIONS` when that is
  set, and widens its own timing bound there.
- **A suite that reads the machine reads whatever else the machine is
  doing.** Every desktop drew an icon per mounted filesystem from the real
  `/proc/mounts`, and a container's bind mount of its storage folder is one
  more ext4 disk -- the drag oracle compared two sessions and differed at
  every step whenever podman ran (#608). `tests/desktop.py` pins
  `DT_MOUNTS`, and `tests/screen.py` pins `DT_BLITCAT` (a missing file, so
  every session draws from the generated table, not the installed Blit's
  catalogue, which lagged 0.3.131 on this box). The product side, #619: the
  desktop now reads `/proc/self/mountinfo` and draws only a disk mounted
  whole (root `/`), so a bind mount no longer shows as one.
- Tests with a `.expected` file are **recorded** (first line exit status, then
  stdout+stderr) because the behaviour is deliberately ours. Everything else is
  **compared against bash** on stdout and exit status.
- Recorded tests must be **deterministic**: no `$$`, ports or timings in output;
  order redirections so error text containing paths is suppressed
  (`cmd 2>/dev/null >file`, not `cmd >file 2>/dev/null`).
- In `self.hibr`, assert on `"${a[*]}"`, never `"${a[@]}"` — the latter splits
  into several arguments and the assertion silently never runs.
- Network tests pick a port from `$$`, use timeouts, and never `pkill -f` a
  pattern that can match the harness's own command line.
- Re-record an `.expected` file only after reading the diff and agreeing the
  new behaviour is correct.
- **`tests/apps.py` and `tests/desktop.py` run as parts, and a check is
  counted twice.** all.py runs `apps_panel`, `apps_panes`, `apps_reach`, `apps_office`,
  `apps_write`, `apps_core`, `apps_more` and `desktop_basics`, `desktop_windows`,
  `desktop_pictures`, `desktop_session`, each cut from its suite at run
  time by `tests/appslice.py` (its sections, plus the definitions they take
  from others) -- the suite is still the only place a check is written, and
  still runs whole. Adding a check means bumping the suite's `report(N)`
  *and* its part's number in `appslice.SUITES`; every part refuses to start
  when the sum disagrees, and reports its own count against its own plan. A
  new section belongs to the part whose `parts` entry is `None` unless one
  names it. A value that comes from a session (a `run` or a `check`) is
  never copied to another part, so a section must make what it reads; a
  shared fixture that needs setting up (a folder of modules, a fake `sudo`)
  is a function both call (`csmods()`, `fakebin()`), and appslice refuses
  to run when a taken assignment's setup cannot be copied with it rather
  than handing a part an empty folder.
- **A suite's scratch file is named after this process, not after the
  suite**, by `screen.scratch`. `tests/all.py` and `tests/asan.py` run side
  by side in the release gate, so two copies of the same suite are live at
  once: a fixed `/tmp/hibr-desktop-dblclick.hibr` meant one unlinked the
  file the other was about to be started on, and the second died with "no
  such file" in a check about double clicking. `run()` in the same file had
  used `os.getpid()` since the beginning; the newer helper beside it had
  not -- and thirteen more fixed names were still there in 0.99.79, one of
  which (the menu shadow's) failed a gate the same way, which is why the
  pid now comes from one helper rather than from each caller remembering.
  A marker file a test's own script writes needs it too: one copy unlinked
  `/tmp/hibr-dt-closed` and the other then checked for it. It failed only
  in a gate, never alone, which is what a shared path looks like.
- **A fixed count of polls in a recorded test is a bet on how few reads the
  output arrives in.** `tests/760-term.t` pumped a terminal eight times and
  then read its scrollback store, which is right while a program's thirty
  `echo`s coalesce into a handful of reads and wrong under a gate running
  twenty-one sanitizer suites, where each one tends to land in its own: 22
  polls consumed about 22 lines and the store's top read `l 18` where the
  recording wanted `l 25` -- one line per poll, which is the arithmetic that
  names the cause (Gitea #179). `pump()` waits for `term gen` to stop moving
  instead, two quiet windows and bounded. This is the `Term.until` rule above
  in a `.t` file rather than a Python suite, and the tell is the same: **a
  count is waiting for the clock, and what a check wants is the thing.** Two
  things worth keeping. A count that is *deliberate* has to say so -- the
  alternate-screen section's two counts straddle a `sleep 1`, so waiting for
  quiet would run its before-and-after readings together -- and **the
  recording being unchanged is what proves such a conversion**, since it says
  the wait reaches the same settled state the counts reached. What it does
  not prove is the fix: that failure did not reproduce on demand (0 of 10
  alone, 0 of 6 under spinners, 0 of 8 concurrent copies), so only the
  assumption is gone.
- **A recorded test run on its own always passes, because the comparison
  is not in it.** `./build/hibr tests/993-lang-ar.t` exits 0 whatever it
  prints: `run.sh` is what diffs the output against `993-lang-ar.expected`.
  So `./build/hibr tests/NNN.t > /dev/null && echo ok` is a check of
  nothing for any test with a `.expected` beside it -- it was used to
  confirm a language catalogue was current, said ok, and the release gate
  then failed on that very test minutes later. Run `tests/run.sh` (it
  takes 90 s and can be grepped for the one name), or diff the output
  against the recording by hand. The same goes for believing a recorded
  test is fixed: the fix is proven by the harness, not by the test
  exiting 0.
- **The `.expected` file is named after the test, not the test file.**
  `tests/830-img.t`'s own recorded file is `tests/830-img.expected` --
  `tests/830-img.t.expected` does not error, it just never matches
  `$here/$name.expected` in `run.sh`, so the test silently falls through to
  being compared against bash instead and fails there in a way that looks
  like a behaviour bug rather than a typo'd filename.
- **A cell's "default background" answers two different questions, and
  nothing in the model tells them apart** (Gitea #184, 0.99.150). It means
  *"the real terminal's own colour, which we cannot see"* -- which is why
  `console darkdefault` exists, so a shadow over a terminal's plain
  uncoloured output darkens like the decoration around it. And over a
  picture drawn under the text it means *"let the wallpaper through here"*:
  `wm/wallpaper.hibr` writes `console pen default default` on purpose,
  because the kitty protocol composites an under-text picture below cells
  with a **non-default** background. The two met, and `darkdefault` won: a
  window's shadow over a photograph was `DT_FACE x pct`, an opaque
  near-black band that also took the picture with it. The half-block path
  had been right the whole time -- it darkens the wallpaper's own cell
  colours, measured at `(138,116,50)` for a wallpaper yellow of
  `(250,210,90)` at 55% -- which is what said the pixel path was wrong
  rather than merely different. **When one value answers two questions, the
  day they differ is a bug, and the tell is a name that describes a state
  ("default") rather than an answer to one of them.** The same shape as
  `MLME` in #157.
  What falls out of fixing it is worth knowing before anyone designs
  anything else here. **A cell has no alpha**: the picture is composited
  below cells that have a background colour, so "translucent" is an opaque
  colour that has to be *computed* -- the picture's own colour at that cell,
  scaled -- and it is a different colour in every cell, which is why it
  cannot live in `term colors` (one background for the whole emulator) and
  has to live in the console, which is the only thing holding the picture.
  That is also what makes it free everywhere else: what comes out is
  ordinary RGB cells, so hold, the emulator and `tools/screenshot.py` need
  no change at all. The per-cell colour rides along with the pass that
  already hashes those pixels (about 49 kB a screen, kept with the region so
  an `imgkeep` keeps it), and the substitution happens **at write time**,
  never in a flush-time scan over the grid -- the cells are ones already
  being written, so a drag costs nothing extra, and a shadow falling on a
  translucent window finds a real colour there and scales it again, which is
  the case that silently looks right until the substitution is moved later.
  `console translucent` ends at the next flush as well as on `off`, so a
  caller cannot leak it into whatever is drawn next: a guard that makes
  forgetting impossible rather than a list somebody maintains.
- **A name list says what a family usually does; what is being asked is
  what *this* terminal does, and inside `hold` the name is the session's
  own** (Gitea #216, 0.99.181). `cn_gfx` decided the picture protocol once
  per process from `HIBR_GFX`, `$TERM`, `$TERM_PROGRAM` and
  `$KITTY_WINDOW_ID` -- all environment variables of the program's own
  process, which inside a held session is whatever the shell that ran
  `hold new` had, frozen for the session's life, while `grep TERM
  mods/hold/*.c` finds `SIGTERM` and nothing else. The **size** follows
  the primary client (`hd_cellpx`, pushed through the pty on every
  attach); the **protocol** followed nobody, so a session begun in kitty
  went on sending APCs to a terminal that drops them, one begun in a sixel
  terminal sent sixels to kitty (the 0.99.72 bug, reachable by
  reattaching), and one begun anywhere nameless -- a plain
  `xterm-256color`, a shell inside `screen`, a terminal window of another
  hibr desktop -- kept `CN_GFX_NONE` for ever however capable the client
  was. Both capabilities answer for themselves, so they are **asked**: the
  kitty protocol's own `a=q` query, and primary device attributes for
  sixel. Three details are the design rather than decoration. **The kitty
  query goes first**, since a terminal answers in the order it was asked,
  which is what makes "answered what it is without answering kitty's
  query" a real *no* -- and without a no, a session follows the terminal
  it was started from into one that draws nothing. **A positive is kept
  across a re-ask**, or an ordinary window resize drops to the name list
  for a frame and draws the wrong thing on the way back. And **an
  emulator knows it is a relay by whether anybody drains what it passes
  on** (`tm_api_pass` sets the flag, asked even when nothing is waiting):
  `hold` drains every frame and a window of the desktop never does, so a
  program in a window is still told what the emulator is and a display
  inside a held session is told what the real terminal can do. That was
  nearly done by overloading `hasrgb` -- "nobody told me my colours" --
  which is the one-value-two-questions trap this file already records
  twice.
- **Asking is not knowing, and the gap between them is a state the code has
  to have a name for** (Gitea #249, 0.99.207). #216 made the picture
  capabilities be *asked* and left the **latency of the answer**
  unexamined: between a display opening and the terminal's reply arriving,
  nothing has answered and `cn_gfx` falls back to the name list, which
  inside `hold` is the session's own frozen `$TERM`. So a desktop begun
  under kitty and resumed with `-r` on a plain xterm placed a kitty bitmap
  on it **once**, in that window -- and once is enough: the console claims
  the cells that region covers and skips them in the diff, the terminal
  drops the payload, and an under-text region is kept for as long as its
  caller places it again (ADR 0037), which a wallpaper does every frame.
  **A black rectangle nothing repaints, for the life of the session.**
  Measured as `gfx at once: kitty 6 13`, `gfx later: none 6 13`, and one
  `a=T` payload sent in between. `cn_gfxsure` is the missing state --
  answered, or forced with `HIBR_GFX`, as against guessed -- and
  `cn_image` commits nothing while it is false, so `img draw` falls to the
  cells path every caller of `dp->image` already keeps.
  Three things worth keeping. **The symptoms each described a different
  moment and all of them were true**: the wallpaper was black (the window),
  the shadows were coloured (ordinary cells, outside the region), half
  blocks cured it (forcing cells changes `dt_wallsig` and drops the
  region), and About said `pictures blocks only, no pixels` because About
  asks *later* -- so "there seem to be a mismatch somewhere" was a report
  about time, not about two components disagreeing. **A guess is fine for
  text and never for a payload**: `console gfx` is unchanged, because what
  it is asked is "what does this terminal most likely draw", and only what
  goes on the wire needed the stricter question. And **the check has to
  place the picture on every pass**, since the window is a fraction of a
  second: a placement that only happens after the answer cannot tell a
  fixed version from a broken one, which is this file's own rule about an
  oracle that never makes the gate fire.
- **A write to anything that can go away must not be able to kill the
  shell, and the list of what can go away is longer than it looks**
  (Gitea #229, 0.99.208). A plain `write()` to a socket or pipe whose far
  end has closed raises **SIGPIPE**, whose default ends the process -- and
  for the desktop the process is every window and every terminal's shell
  with it: two `the desktop died on signal 13` lines sat in the owner's
  own `desktop.log` while the report was chased through probes for an
  afternoon, which is this file's own rule about reading that log first.
  The handling written around such a write is then **correct and
  unreachable** -- `mods/web/cdp.c` reads `EPIPE` and says the browser has
  gone, and the signal fires before there is anything to read. Reproduced
  in six lines against a server shaped like `wm/ctl.hibr`: a client that
  gives up mid-answer, and `server exit 141`.
  `hibr_wrall` is the shape -- write everything to a descriptor the caller
  owns, `MSG_NOSIGNAL` for a socket and SIGPIPE **blocked** around the
  write otherwise, with a pending one drained before the mask goes back.
  Three things in it are each a trap from elsewhere in this file.
  **Blocked, never ignored**: an ignored signal survives `exec`, so every
  program the desktop starts would inherit it and `yes | head` would stop
  ending -- the hold SIGHUP trap again; and a block is not a disposition,
  so `tr_wasign`'s lazy cache cannot mistake it for the parent's.
  **Drain, or the second write dies**: a signal left pending lands the
  moment the mask is restored, so the check has to write *twice* -- one
  that writes once passes against a version that never drains. And **one
  already pending when we arrive is somebody else's** and is left alone.
  **What must not change is the default**, and that is half the test: an
  ordinary redirection still raises it, because `hibr script | head -3`
  has to end when `head` does. So this is for a descriptor the shell or a
  module *owns* -- `send`, the TLS relay, the web module's pipes, http's
  request, dav's sink -- and never for a script's own redirection.
  **And the attribution was wrong where it was obvious.** The ticket
  blamed the Browser and the YouTube player, and a probe that kills
  Chromium under a live page then drives six `web` verbs survives on the
  *broken* build too: every one of those verbs asks `wb_alive()` first,
  which closes the pipe before anything writes to it. The control
  socket -- which nobody had suspected -- is the path that reproduces.
  **Before naming which writer killed it, check whether that writer asks
  first.**
- **Two call sites of one callback that pass different numbers of
  arguments is a bug in whichever of them the table does not know about,
  and the twenty-two that survive it are what hide it** (Gitea #250,
  0.99.209). `<app>_paste` is called with **three** arguments by
  `dt_edit`'s Copy/Cut/Paste path and was called with **two** by
  `wm/input.hibr`, where a bracketed paste from the *host* terminal
  arrives. Twenty-two of the twenty-three implementations declare
  `op = ""` and so take either; `term_paste` declared a bare `op`, a
  declared function refuses an argument it is missing without a default,
  and **its body never ran** -- so pasting into a terminal window did
  nothing, silently, with the reason only in the desktop's log. The
  terminal is the window a person pastes into most.
  Three things worth keeping. **Fix both halves**: the caller, because
  `wm/files.hibr`'s own comment states the contract, and the callback,
  because being the only one of twenty-three that cannot take the short
  call is itself the defect. **The suffix namespace is not a contract** --
  a first attempt at a general rule ("a parameter any implementation makes
  optional must be optional in all") reported 20 of 47 `_click`s, because
  `_click` is shared by windows, panes, strip modules and private helpers
  that have nothing to do with each other; the rule that works is the one
  `540-examples.t` already had, a table of arities per registered kind,
  which simply had no row for `paste`, `copy` or `cut`. And **the shell
  error check caught it independently**: the new check and "no session
  printed a shell error" both failed against the old code, which is what
  a missing-argument refusal looks like from two directions.
- **A name the shell sets on a script's behalf is not a global the script
  created, and `v_shellvar` is the list that says so -- `PWD` and
  `OLDPWD` were missing from it** (Gitea #251, 0.99.210). `strict vars`
  already passed `RET`, `M`, `BASH_REMATCH`, `PIPESTATUS`, `REPLY` and
  seven more; `cd` and `pushd` set `PWD` and `OLDPWD`, which were not
  there. **And the refusal is not a log line, it fails the command**: so
  `out=$(cd "$d" && thing)` short-circuited and came back **empty**,
  which is how `ss_recalc` runs every formula -- **every formula in Sheet
  was empty, always**, on any desktop whose session had no `OLDPWD`. A
  desktop started from the **login screen** has none, because PAM makes a
  fresh environment and `OLDPWD` is something a shell's own `cd` creates.
  Three things worth keeping. **Sweep the family**: `source`, `read`,
  `=~`, `&`, `SECONDS`, `LINENO` and `PIPESTATUS` were all already
  exempt and `pushd` was not, so the answer was two names rather than
  one -- and `getopts a v` still refusing `v` is the check that the
  exemption corrected strict vars rather than blunting it. **The fix
  belongs in the list, not in the caller**: telling every author to
  `declare -g PWD OLDPWD` beside each `cd` is a rule nobody keeps, and
  `v_shellvar`'s own comment already said what it was for.
  And **a suite cannot see a bug that needs a variable to be absent, if
  it inherits that variable** -- every one of them inherits the shell it
  was started from, and a developer's shell has `OLDPWD`. `Term`'s `env`
  could only add a name; `None` removes one now. That is the
  `DT_SUPERVISED` leak in reverse: there a variable's *presence* leaked
  in and broke the suites, here its presence hid a bug from them.
  **And `_` was the third** (Gitea #281, 0.99.243): `read -r k v _`
  discards a field, `_` is inherited because a parent shell exports it,
  and a login-screen session has none -- so the read was refused and
  failed, Task Manager's uid came back empty, `" 0"` read as uid 0, and
  every process said root. **Before shipping anything for the login
  screen, run it under `env -i HOME=... USER=... LOGNAME=... SHELL=...
  PATH=/usr/local/bin:/usr/bin:/bin TERM=...`** -- what `auth run` gives
  a session -- since every suite inherits a developer's shell, and three
  separate names have now hidden behind it.
- **Adding a check means bumping `apps.py`'s `report(N)` and the right
  row of `appslice.PLAN`, and the sum being right is not enough.** The
  Sheet section lived inside *"what nothing reached before 0.56"* (it is
  its own part, `office`, now), not
  in `more` where a section with no named part goes -- so a check added
  to it raised `reach` and I raised `more`, and the two errors cancelled
  in `sum(PLAN)`, which is what `appslice` compares against apps.py's own
  plan. The per-part number is still checked, by each part's own
  `report(PLAN[part])` printing `planned 141 checks, made 140` and
  exiting 1 -- which a `grep` for `passed,` hides and a `for` loop's exit
  status swallows. **Read the whole tail of a part, not the line with the
  count in it.**
- **A `/proc`-wide scan cannot be narrowed by a `TMPDIR` of one's own, so
  a test that scans it needs a name of its own instead.**
  `936-hold-upgrade` named its held session `v`, found the server by
  walking `/proc/[0-9]*` for a `comm` of `hold:v`, and kept the **last**
  match -- and that glob sorts as *text*, so the last is the
  lexicographically greatest rather than the newest: pid 998000 beats pid
  1002000. Its own server also outlives a failed run for its `sleep 60`.
  Hold the wrong process and the count of replaced mappings is zero, which
  prints `nothing was replaced [0]` and reads as `hold upgrade` being
  broken rather than as the test measuring somebody else. Named after the
  process now, with the scan stopping at its own: **3 of 4 concurrent
  copies fail with the fixed name and 4 of 4 pass with the pid one**, and
  the **recording is byte-identical**, which is what says the conversion
  changed nothing but the hazard. This is `screen.scratch`'s rule --
  a suite's scratch file is named after this process, not after the
  suite -- reaching something that is not a file: a session name, and
  anything else a test looks for by name in a namespace it shares with
  every other process on the box.
- **A file the catalogue installs works wherever it lands, or it is
  broken for everyone who installs it** (ADR 0046, Gitea #262,
  0.99.224). Calendar found its library at
  `${BASH_SOURCE%/*}/../lib/pim.hibr` -- right in this tree, where
  `apps/` and `lib/` are siblings, and nothing at all in
  `~/.local/share/hibr/apps/`. The user scope is read before the
  shipped copy, so **installing Calendar replaced a working app with one
  that could not load**, and its own ticker then logged
  `pe_servers: command not found` once a frame: 1.78 million lines in
  the owner's log. The survey found eleven own-location paths (Mail's
  sync job among them, which fails *silently*: no error, only no mail)
  and 156 unguarded calls from one installable into another.
  The rule: an installable reaches **the platform** (core, `lib/`, and a
  file whose header says `# platform:` -- the Control Panel and the
  saver framework), **shipped files through `$DT_HERE`**, and **another
  installable only behind `dt_has`/`dt_needs`/`command -v` in the same
  function**. Libraries are loaded by `dt_libs` from the shipped `lib/`
  only, chosen by their own `*_LIBDONE=1` line, which is also what
  repairs old installed copies without touching them: their guarded
  source line is never reached. Two checks, and they see different
  things: `tests/deps.py` reads (it catches Mail's path, which no
  scratch desktop can reach without a mail account), `tests/scopes.py`
  runs every installable alone over the platform and all of them over
  the shipped desktop. Against the tree before: 167 and 6 failures.
  And `catalogue update` decides **by the bytes** -- a part that changed
  under an unchanged app version never reached anyone, and keeping every
  owning app's version in step is a rule this file's own author broke
  the same day. **A test that starts a desktop with `subprocess.run`
  inherits the developer's real folders**: `tests/desktop.py`'s held
  fixtures wrote snapshots into the owner's state folder and the owner's
  desktop restored windows out of them (#263). `tests/screen.py` now
  points every XDG folder at scratch for the whole suite, so the next
  helper cannot repeat it by forgetting.
- **A desktop file is sourced once per desktop, and a rescan must not
  source it again** (Gitea #267, 0.99.227). `dt_rescan` -- the control
  socket's `rescan`, which `catalogue` sends after every change, the
  Catalogue window's own call, and Refresh Desktop -- loads names that are
  new and takes off those whose file has gone from every scope. A name
  already loaded whose file **changed**, a copy in another scope now
  winning it, or one that went and came back is **marked, never
  re-sourced**: apps reset their state at top level (`PE_N=0`) and
  register hooks, and `strict` refuses a second definition of a function
  from the same file outright -- the first run of the checks printed
  thirteen such refusals for one calculator. One that came back gets its
  kept registration (`dt_reinstate`). Every loader sets `DT_LOADING`, and
  `dt_app`, `cp_pane` and `cs_module` record it as `["src"]`, which is how a
  file's registrations are found again. And the first name for that
  restore was `dt_restore`, which `wm/restart.hibr` already defines for a
  restart's windows: **check a new desktop function name against the whole
  tree before using it** -- `540-examples.t` catches it at the gate, but
  the symptom before that was a rescan silently running somebody else's
  code.
- **Anything kept once for "the display" is wrong the day there are two,
  and a capability decided for the session is not a fact about each
  display** (Gitea #258, 0.99.235). Reported as *"when a display joins in
  pixel mode the wallpaper goes black, and half blocks bring it back on the
  primary"*, and it was two bugs. `img` kept **one** record of what it had
  placed under the text and `dt_wallkeep` kept **one** rectangle, the last
  display's, so with two displays every frame that only kept the wallpaper
  let the console retire the first display's picture: ten deletes and
  retransmissions in six seconds on the primary, none on the display placed
  last. And once **any** display could show pictures, the session drew
  pixels and hold sent the bitmap to every display whose rectangle held it,
  including a terminal that draws none -- over cells left blank for it.
  Measured, not reasoned: a two-pty probe counting each client's own `a=T`
  and `a=d`, with steady frames forced by a ticker, since an idle desktop
  never reaches the keep path at all. Three design rules came out of it.
  **Ask on the client, before it joins**: each attaching client asks its
  own terminal (`mods/gfxask.c`, shared with the console rather than
  written twice) and sends `HD_GFX`, instead of hold reading replies out of
  the stream every client types into. **Unknown draws nothing**: a client
  that never said is sent no bitmap, and the desktop draws half blocks
  there. **Extend a line format with a new request, not a new last
  field**: ten desktop parsers read `hold clients` with the primary flag
  last, so a seventh field would have made a desktop running beside an
  upgraded server read the flag as `1 kitty` and lose its primary --
  `hold gfx` is its own request. And `Screen.images` in the harness never
  drops a placement on `a=d`, so count control strings, not that list.
  **Never asked is not the same as answered nothing** (#274, 0.99.236):
  the first version read an old server's silence, and a display carried
  across `hold upgrade` from one, as `unknown` and drew half blocks on the
  owner's kitty display within the hour. `unasked` is its own state, gets
  exactly what it got before, and is only ever a default -- the table of
  all five, with both sides of hold, is in `mods/gfxask.h`.
  **A display carried through a 0.99.235 restart keeps `unknown` in the
  session file until it reattaches**: that server wrote its default down
  as an answer, and every server since reads the line back faithfully.
  `hold gfx <session>` shows it; the cure is `desktop -r`, once per such
  display, and no migration was added, since a file cannot tell that
  record from a terminal that really did not answer.
  **And a new session's first questions were answered by hold's own
  emulator** (Gitea #278, 0.99.241): it relays a picture question only
  once it knows it is a relay, and it learned that at the first drain,
  after the first feed -- the feed that carries a new desktop's questions.
  It answered "no sixel", dropped kitty's query, and the console took a
  wrong no for the session's life, while `hold gfx` said kitty. `hd_relay`
  marks it at creation, both sites. A flag set by the first use of a path
  is a flag the first use of that path cannot see.
- **Being in a folder says where a file lands, not who it belongs to**
  (Gitea #271, ADR 0047, 0.99.230). The Makefile copied
  `programs/desktop/` whole and took out `apps/`, so eight panes of apps
  it no longer shipped, a strip module and every theme and colour scheme
  shipped anyway; and `mkindex` made every `.hibr` in
  `bundles/control-panel/` an entry, so each app's pane was also
  installable on its own with no app behind it. Both read "is in the
  folder" as "is an entry", one value answering two questions for the
  fourth time. What ships is `packaging/ships`, and `tools/ships.hibr` is
  the one reader -- the Makefile, `tests/scopes.py` and
  `tools/docshots.py` ask it, and `541-ships.t` holds the install to it
  file for file. **A part goes where its owner goes and is never listed
  or indexed on its own.** And when an index drops an entry, a
  `catalogue update` of everything must say so and go on: it died at the
  first one, which would have stopped updates for anybody holding one of
  the thirteen.
- **A builtin that prints its own re-input form must read it back, and
  the test is `eval` in a fresh shell** (Gitea #269, 0.99.229).
  `declare -p` printed `declare -- x="…"` and `declare` refused `--`; it
  printed `declare -xint n` for an exported int, which reads back as
  `-x -i -n -t` and makes `n` a nameref; it wrote a value inside `"…"`
  unescaped; and it printed `(...)` for every array. Every one of those
  passed a glance at the output, and every one failed `eval "$(declare -p
  x)"`. `tests/213-declare-p-maps.t` runs each shape through a new
  `"$HIBR" -c`, because a listing read back into the shell that printed it
  can lean on what that shell already holds. Two smaller things it turned
  up: **a listing of the variable table is in hash order** unless it is
  sorted, which reads as random to anyone comparing with bash; and **`sh_optlist`
  had two branches that printed the same thing**, so `set +o` -- whose whole
  point is output to restore from -- printed `set -o`'s table. A branch
  whose arms are identical is a feature that was meant and never written.
- **`${dir%/*}` of a folder just under the root is empty, not `/`.** The
  Open dialog went up a folder with `fp_go "${dir%/*}"`, so from `/tmp` or
  `/home` it was handed an empty name, said *Cannot open the folder*, and
  stayed -- and its own "fall back to `/`" line never fired, because it
  tested whether the folder was empty and a failed `fp_go` leaves the old
  one in place (Gitea #265, 0.99.228). It surfaced only when the wallpaper
  picker moved onto `fp_go` and a check walked up to the root. The fix is
  in `fp_go`, `[ -n "$d" ] || d=/`, not in each caller. Anything else that
  takes a parent with `%/*` wants the same look.
- **A ledger of what a program placed is not an inventory of what the
  machine has, and naming it `installed` makes it read as one**
  (Gitea #254, 0.99.212). The catalogue records what it placed, so
  `remove`, `update` and `purge` have something to act on; the **shipped
  package is never in that ledger**, because nobody placed it -- it is
  the floor every desktop stands on. `list`'s mark was "is this name in
  the ledger", so it rendered that invisibility as *you do not have
  this*, and four themes and twelve colours sitting in
  `/usr/share/hibr/desktop` read as missing. The Catalogue window drew
  its tick from the same field and showed them unticked. Reported as
  *"where is all that good work? was it not done?"* -- the scope work
  was done and correct, and the words on top of it were wrong, which is
  indistinguishable from outside.
  **One value, two questions, for the third time** after `MLME` (#157)
  and "default background" (#184); the tell is always a name that states
  a fact rather than answering a question.
  Three things worth keeping. **The fix called what already existed**:
  `cat_shipped`, `cat_deskdir` and the system-ledger read were all there
  and `list` had never called one of them -- before designing a scan,
  grep for whether the answer is already computed somewhere that does
  not surface it. **A fourth mechanism would have been a parallel**: the
  shipped-root glob is already a second encoding of where a kind lives,
  beside the desktop's own eight scan lists, so `~/.config/hibr/<kind>`
  is deliberately *still* unmarked and the ticket says so, rather than
  buying one scope at the price of a third encoding. And **the verb that
  owns a thing and the verb that finds it are different verbs**:
  `installed` keeps meaning ownership because that is what removal acts
  on -- but it **lists** everything present with its scope, because
  what a person types `installed` to ask is *what do I have*, and the
  ledger is the wrong answer to that question however correct it is
  about ownership.
  The first fix kept `installed` as the ledger and added a line pointing
  at `list`. The owner's verdict was *"that's not met, that's a half
  baked solution"*, and it was right: **a command that answers a
  different question from the one it is asked does not become correct by
  admitting it in a footer.** Ownership did not need absence to protect
  it -- a scope column carries it, and `remove` refusing what it did not
  place is what actually enforces it.
- **A regex rename that misses a declaration produces an app that opens
  and is empty, and nothing errors** (Gitea #255's sibling, 0.99.216).
  Renaming the Catalogue window's own map with `\bAS\[` caught every
  *use* -- `AS[$id]["sel"]` and its hundred and seventy siblings -- and
  left `declare -gA AS` untouched, because the declaration has no `[`.
  The map was then declared under one name and written under another,
  and a desktop file is `strict`: every write is refused as creating a
  global, the window draws no rows, and the command behind it runs
  correctly and answers correctly the whole time. The suite said
  `rows=[None, None, None]`, which reads as the window being broken
  rather than as two names for one map.
  **The other half of the same sweep**: `\bappstore\b` does **not**
  match `appstore_draw`, since `_` is a word character and there is no
  boundary before it -- so the nine window callbacks, which are the one
  thing that *must* match the prefix, were precisely what the pattern
  skipped. A word boundary is the right tool for a bare word and the
  wrong one for an identifier prefix.
  So after any mechanical rename, grep for the **old** name with no
  boundary at all (`grep -n oldname`) and for the new one as a
  declaration (`declare -gA NEW`), and run the suite that opens the
  thing -- a parse check passes either mistake.
- **"No APC at all" is not "no picture".** Three assertions across two
  suites read `not sc.apc` meaning "nothing was drawn as a bitmap", and
  broke the moment the display sent an APC **query** of its own. A
  placement is `a=T`; the control strings in the stream are a different
  question. The same shape as the check that read the absence of text and
  passed for the wrong reason (#210): say what should be there.
- **A control run that reverts a directory reverts its documentation too.**
  Proving #215's checks failed against the release before it meant
  `git checkout HEAD -- mods/console mods/term`, and restoring afterwards
  put back the list of files the *compiler* cares about -- so two README
  paragraphs written for that release were silently reverted before the
  commit, and `git add` added them unchanged. The code and `docs/` were
  fine, which is why nothing failed. Restore from `git status`, not from
  memory, and after a release `git log --oneline -1 -- <path>` says
  whether a file actually moved. This is the same lesson as the `git
  stash push` that stashed nothing and the `cp` back that did not take:
  **check the file after restoring it**, which this file already says and
  which still cost a release's documentation.
- **A terminal decides whether a cell has a background of its own by
  comparing the colour, not the attribute, and that makes one colour
  unusable** (Gitea #215, 0.99.180). kitty's own shader is
  `cell_has_default_bg = 1 - step(1, abs(bg_as_uint - bg_colors0))` -- the
  cell's **resolved** value against the window's own background -- so a
  cell a program painted an explicit black, on a terminal whose background
  is black, counts as having none and a picture drawn under the text is
  composited through it. That is why *ncurses* programs and nothing else
  were see-through over a pixel wallpaper: they paint indexed black, where
  every window hibr draws paints a theme's own RGB. **Nothing hibr computed
  was wrong**, which is the shape to recognise -- the `z` was the lower one
  (#175), hold carried the cells, the emulator kept them, and 414 of 630
  cells of the owner's own aptitude window arrived at a client wearing
  `48;5;0`. The only fix is to paint such a cell a colour that is *not* the
  terminal's, which means knowing what that is, which means **asking**:
  OSC 11 for the background, OSC 4 for the sixteen entries an index can
  name, and one in the last channel for any cell that resolves to the
  answer. Three things fell out of it, each a trap in its own right.
  **An OSC arriving as input was being decoded as a key** -- `alt-]` and
  then its own text typed into whatever had focus -- which is the reason
  the display had never asked anything in the first place; a decoder needs
  a third answer beside "a key" and "need more bytes": *taken, and nothing
  to report*. **A re-ask gated on the caller's own resize handling is a
  re-ask most programs never make**: the first version asked at open and in
  `cn_reassert`, and a held program opens its display before any client
  exists, so its one ask reached nobody and nothing asked again -- a bare
  program never calls `cn_reassert`, and the program that needs this most
  is exactly the one inside `hold`. It is asked from `cn_flush` **and**
  `cn_key`, gated on the size generation, so whichever a program does
  covers it. And **the harness had no answer to give**: `tests/screen.py`'s
  model has always skipped an OSC, so a display could ask and never hear,
  which is indistinguishable from a terminal that does not answer --
  `Term(bg=...)` answers now, and the held pair of checks is only possible
  because it does.
  The check for the swallowing is this file's own absence trap again: "the
  answer was never typed in as a key" **passes against a release that
  never asked**, since nothing would have answered it. It reads both
  halves -- the colour was learned *and* nothing of it is on screen.
- **One capture serving two consumers with opposite needs must be told
  which one it is for.** `mods/web`'s screenshot is taken with the page's
  text made `color: transparent`, because the **cells** path draws that
  text again over the picture as real cells and it must not be in it
  twice -- and the same call served the **pixels** path, which draws
  nothing over it, so a page handed to a terminal as a bitmap was its
  backgrounds and its images with **no words anywhere in it** (Gitea
  #210, 0.99.173). `wb_hidetext(t, !t->pixels)` is the whole fix. The
  shape: a transformation applied *before* a branch, where only one arm
  of the branch wants it. And the check that let it through is the other
  half of the lesson -- `tests/web.py` asserted the page's text was
  **not in the cells**, which is true, stays true, and is satisfied just
  as well by a picture with nothing in it: **a check on an absence
  passes for the wrong reason the moment something else goes missing.**
  Assert on the thing that should be there, which here meant decoding
  the payload the harness already keeps and counting the dark pixels --
  0 of 161,024 against 7,602.
- **A flag cleared after the work it describes loses whatever that work
  learned.** `wb_render` ended with `t->dirty = 0`, and a render's own
  `Runtime.evaluate` waits for its reply by pumping the CDP pipe --
  `wb_pump` hands every message that is not that reply straight to
  `wb_event`, so `Page.loadEventFired` (`loading = 0`, `dirty = 1`) is
  dispatched **inside** the render that then wiped it. The frame after had
  `loading` false and `dirty` clean: nothing to re-render, and nothing to
  ask for another frame with, so a **Browser window kept a blank new
  document for ever** -- and its title, its tab and its address all said the
  new page, which is why the check that caught it ("a click on a link in the
  window follows it") was wrong about what had failed: the click worked, the
  drawing never happened (Gitea #182, 0.99.149). 3 of 16 under three
  spinners, 0 of 6 without. Clear such a flag **before** the work, which is
  the rule `jc_chld` already follows -- cleared before the wait, or a child
  exiting during it waits for the next one -- and put it back on the failure
  paths, which were relying on it surviving. The shape to look for is any
  `x->flag = 0` at the end of a function that blocks or makes a round trip
  in the middle of itself.
  Two things beside it. **The module fix leaves one case to the app**: an
  event landing inside the *last* render sets the flag correctly and nobody
  asks for the frame that would act on it, since a settled page sends
  nothing more to wake the desktop with -- `browser_draw` asks for one when
  the tab is still dirty after it has drawn, which is a condition rather
  than a timer and cannot spin, because the frame it asks for renders. And
  **the check for it makes its own window certain**: the fixture page's last
  element is a 600 ms busy script, so an eval issued while it spins cannot
  run until the script ends, which is when `load` fires -- the event is
  guaranteed to land inside the render, 4 of 4 either way, where the desktop
  reproduction needed sixteen runs under load for three hits. It asserts the
  tab is `idle` beside being dirty, which is the check's own test: without
  that, a run where the event had not landed inside the render would pass
  for no reason.
- **An `opt` flag is the string `0` when it was not given, and `0` is not
  empty** (Gitea #189, 0.99.152). `lib/mailtest.hibr` gated its detect mode
  on `[ -n "${detect-}" ]`, which is true for `0` as much as for `1`, so
  **every** run took the detect path and the ladder could not be reached at
  all. Compare a flag against 1. This is the `DT_FORCEDRAW` trap above in
  another costume -- that variable's default is also the string `0`, and the
  gate written as `[ -z "$DT_FORCEDRAW" ]` never fired for any desktop --
  and the same mistake has a third form worth knowing: `${flag:+something}`
  expands for `0` too, which is how the same script's TLS probe ran with
  verification **off** while reporting that an untrusted certificate was
  good. A check may be wrong in several directions; that is not one of them.
  Empty means off, and nothing else does.
- **An IMAP flag written unquoted loses its backslash, and the server takes
  it** (Gitea #74, 0.99.157). `email store "$h" "$uid" +\Deleted` inside a
  job's script marked **nothing**: a backslash is an escape in an unquoted
  word, so what reached the server was `+Deleted` -- a perfectly good
  keyword that no `\Deleted` search will ever match, stored without
  complaint. A draft was appended and the one before it stayed, and nothing
  anywhere failed. `"+\Deleted"` is the fix, because inside double quotes a
  backslash before `D` is not an escape -- which is also why the `"\Draft"`
  on the line above it had been right all along. The shape to watch for is a
  protocol whose own words begin with a backslash (`\Seen`, `\Draft`,
  `\Deleted`, IMAP's special-use names) reaching a command as a bare word;
  and the reason it survived a passing test is that the *append* half was
  quoted and visibly worked, so the flags that mattered looked fine.
- **A stand-in that answers 200 to anything cannot fail, and a check written
  against it is a check of nothing** (Gitea #185, 0.99.151). `tests/bwserve.py`
  opens by saying a stand-in "written from the same memory as the client would
  agree with the client and prove nothing", and reads Vaultwarden's own source
  for every status and string -- and then replied `200` to
  `/api/two-factor/send-email-login` without looking at the body, while the
  comment directly above it said the endpoint "wants the master password hash
  the client already has". The comment knew; the code never asked. So `vw`
  sent a **form-encoded** hash in that JSON body for five releases -- one
  variable holding two encodings, `abc+def/ghi=` going out as
  `abc%2Bdef%2Fghi%3D` -- and every email-two-factor login failed with
  "Username or password is incorrect" from an endpoint the password had
  already satisfied. The owner reported it as *"it's not giving me the 2fa
  error anymore"*, which is what never reaching 2FA looks like from outside.
  **The principle being in the file is not the same as it being applied to
  each endpoint**: a stand-in's job is to refuse what the real server
  refuses, so anything it accepts unconditionally is a hole exactly the size
  of that request. And the second hole was coverage, either half of which
  would have hidden the bug alone: `tests/vw.py` drove providers 0 and 7, and
  **1 is the only one that makes a request of its own before a code is
  typed**, so no check had ever been near it. When a protocol has a list of
  providers, kinds or modes, the ones nobody drives are where this lives.
- **A gate runs unattended, so its failures have to keep their evidence.**
  `screen.check` prints the screen a check failed on only when `V` is set,
  and `tests/all.py` did not set it -- so 0.99.148's gate left
  `FAIL a click on a link in the window follows it` and nothing else, and the
  screen that named the cause (the navigation *had* happened; the page was
  simply never drawn, Gitea #182) had to be re-found by reproducing the
  scenario two dozen times. `all.py` defaults `V=1` now; it costs nothing on
  a pass, since the dump only prints beside a `FAIL`. **And read the screen
  before naming the mechanism**: the obvious reading of that failure was the
  trap already in this file about a click aimed at a column the text has not
  reached yet, and the measurement refuted it -- the link was at the same
  cell in every run, failures included.
- **The suites test this build's modules, not the installed ones.** `need`
  searches `HIBR_MODPATH` and then the installed module directory, so a suite
  that relied on `need` silently tested yesterday's modules -- and failed
  outright the day the ABI moved and the installed ones were refused.
  `tests/screen.py` puts `build/mods` first in `HIBR_MODPATH` for everything a
  suite starts.
- **A recorded test must not depend on what the installed module
  directory lacks.** `HIBR_MODDIR` is a compile-time `-D`, not an
  environment variable, and the module search ends there after
  `HIBR_MODPATH`, so `HIBR_MODDIR=/nonexistent` in a test does nothing.
  0.59's `850-lint.t` shipped checking the "no lint module" message, which
  passed only because the installed 0.58 had no `lint.so`, and would have
  failed the first time 0.59 was installed. A module that reads
  `HIBR_MODDIR` itself must be built with `SHCFLAGS`, or the `#ifdef` is
  silently false in it.
- **A shell error in any session fails the suite.** `hibr: ...` ending in a
  newline is never drawn -- the console positions the cursor and never
  sends one -- so `Term.close` collects them and `report` adds a check. A
  test that provokes one on purpose says `expect(pattern)` beside it. The
  pattern refuses a `hibr: ` preceded by a path, since `session.hibr: ...`
  is a script's own message, not the shell's.
- **Waiting a fixed time for a client to attach is a load-dependent
  assumption.** `tests/holdpix.py`'s held program first waited 1.5 seconds
  and then asked `console gfx`, which passed every time alone and failed
  three checks inside `tests/all.py`: under a full parallel run an attach
  that takes a quarter of a second takes several. It polls `console gfx`
  until the answer stops being `none` now, bounded rather than spent --
  which works only because `cn_gfx` deliberately does not cache a `none`
  that came from having no cell size yet.
- **An oracle compares two frames of one session, never two sessions.**
  `DT_FORCEDRAW` turns the skipping off, and with the screen settled it must
  not change a single cell -- the **pens** as well as the glyphs, because a
  shadow cast twice differs only in colour, which no glyph comparison can
  see. Drive two *overlapping* windows and move one by a drag first: a move
  is what leaves cells where a pane used to be, and a shadow on a window is
  what gets darkened twice. The first version of this compared the last
  screen of two separate runs and failed one in three with nothing wrong --
  two correct desktops settle at their own pace, so the frame before a
  quitting key is not the same frame. It also caught a bug in itself: the
  key used to force a frame must be one the test app draws nothing new for,
  or the content legitimately differs.
- **A private PipeWire for a test needs a session bus of its own and no
  system bus.** Started bare in a container, its realtime requests go to
  RTKit over the system bus, RTKit fails, and each request waits out
  D-Bus's 25-second timeout before the PulseAudio socket exists -- which
  reads as the server not starting. With no bus at all it starts in a
  second, but WirePlumber then exits, and `pactl set-default-sink` answers
  "Not supported" from a server that otherwise works. `tests/sound.py`
  runs a `dbus-daemon --session` in the server's own runtime folder and
  points the system bus at nothing: 1.1 s, and everything works.
- **Someone else may be editing this tree.** A file changed mid-run by
  another session was not this work's; `git add -A` and `commit -a` would
  have shipped it. Stage what this work changed, by name, and build the
  deb from a clean worktree at the tag, never from the working tree.
- **Trying an install changes the build.** `make install DESTDIR=... PREFIX=/usr`
  builds hibr again for that prefix, so `build/hibr` then finds the installed
  modules: three recorded tests fail, and the next `make` in a run replaces the
  binary under every suite that is going, whose desktops say a newer hibr is on
  disk. Try an install in a clone, or `touch src/*.c && make` before any run.
- **`desktop show` reads the screen before each step.** The marker answers for
  what was typed, and what an app draws by itself later was read by nobody, so
  `screen` showed the frame before it: it looked like a lost frame in one run
  of eight, though the desktop had shown it (`sh_catch`).
- **/proc/PID/task/PID/children is not on every kernel**, only on one built with
  CONFIG_PROC_CHILDREN: five checks found no child at all in Worca's box. Ask
  `screen.children`, or `tests/zombies.hibr` in a `.t`, which look at every
  process's parent where that file is missing; `HIBR_TESTNOKIDS=1` tries that
  way on a kernel that has it.

---

[← the subjects](README.md) · [← documentation index](../README.md)
- **A machine may start the suites with INT, QUIT or HUP ignored** (a command
  in a script's background, `nohup`), and a shell cannot trap what it was
  started with ignored. `tests/all.py` and `tests/screen.py` put them back.
- **A processor quota stops a container with no trace in schedstat**: time
  neither run nor waited. A stall judged by the clock is then the machine's.
  Give a test box processors of its own, not a quota.
- **Two threads of one core count as running at half the speed**, so a bound
  in processor time needs the processor's own speed beside it, as
  `tests/rtchan.py`'s idle pass has.
- **A pattern that begins with a repeat (`[^\n]*word`) is quadratic on output
  with no line end**: a full screen's is hundreds of kilobytes of it.
