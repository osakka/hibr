# tests

```text
tests/run.sh [-v] [prefix]                  # every tests/*.t
./build/hibr tests/self.hibr                # assertions written in hibr, planned
HIBR=./build/hibr REF=dash tests/run.sh     # compare against another shell
```

Every `tests/*.t` is a script. How it is judged depends on whether a matching
`.expected` file exists:

- **No `.expected`** — the script is run under a reference shell as well
  (bash by default) and the two are compared on standard output and exit
  status. These are the tests where hibr should agree with bash, and the
  reference shell decides what is correct.
- **With `.expected`** — the recording is the answer: exit status on the first
  line, then stdout and stderr together. These are the behaviours that are
  deliberately hibr's own, so there is nothing to compare against.

## Rules for a recorded test

A recording is only useful if it cannot drift.

- **Deterministic output.** No `$$`, no ports, no timings, no hostnames, no
  absolute paths that vary by machine. Using `$$` *in a path* is fine as long
  as the path never reaches the output.
- **Order redirections** so that error text containing paths is suppressed:
  `cmd 2>/dev/null >file`, not `cmd >file 2>/dev/null`.
- **Interleaving is a trap.** stdout is buffered and stderr is not, so a test
  that prints to both gets an order that depends on buffer state. Send stderr
  to a file and `cat` it at a known point.
- **Re-record only after reading the diff** and agreeing the new behaviour is
  correct. A re-record that was not inspected is a test that has been deleted.

## The full-screen suites

Anything that only happens on a terminal -- the console, the line editor, the
pager, the editor, the monitor, the traceroute, the cat, the window manager and
its apps -- cannot be reached from a `.t` file, because `run.sh` gives it a
pipe. Those live in the Python suites, and every one of them drives a real
pseudo terminal:

```text
python3 tests/console.py    the display: cells, panes, damage, decoded keys
python3 tests/cat.py        what cat adds when its output is a terminal
python3 tests/most.py       the pager
python3 tests/hvi.py        the editor
python3 tests/mon.py        the system monitor
python3 tests/mtr.py        the live traceroute
python3 tests/editor.py     the line editor
python3 tests/desktop.py    the window manager
python3 tests/desktop_basics.py  ... and the same checks in four parts:
                            desktop_basics, desktop_windows, desktop_pictures,
                            desktop_session
python3 tests/apps.py       the apps, desk accessories and control panel
python3 tests/apps_core.py  ... and the same checks in six parts, side by side:
                            apps_panel, apps_panes, apps_reach, apps_office, apps_write,
                            apps_core, apps_more
python3 tests/term_diff.py  the terminal emulator, cell by cell against tmux
python3 tests/uifuzz.py     random input into each app, seeded, and the
                            forced-redraw oracle: uifuzz.py oracle
python3 tests/mailapp.py    Mail, against tests/mailserve.py
python3 tests/contacts.py   Contacts, against tests/davserve.py --pim
python3 tests/contactscmd.py  the contacts command, against the same
python3 tests/calapp.py     Calendar, against the same
python3 tests/vault.py      the Vault accessory and the desktop's vault
python3 tests/web.py        the web module and the Browser, on local pages
python3 tests/media.py      the media module, its sound to a WAV file
python3 tests/sound.py      the desktop's sound, on a private PipeWire
python3 tests/bt.py         the desktop's Bluetooth, against a stand-in
python3 tests/net.py        the desktop's network, against a stand-in
python3 tests/menuedit.py   the Applications menu's programs and its editor
python3 tests/pdfapp.py     the pdf module and the PDF Reader
python3 tests/sixel.py      pictures as sixel, the console's image regions
python3 tests/kitgfx.py     pictures in the kitty graphics protocol
python3 tests/holdpix.py    pictures, pixels and pointers through hold
python3 tests/dmabuf.py     frames by dmabuf through hold's server
python3 tests/frames.py     a program's frames through the frames module's socket
python3 tests/native.py     programs' own windows through Blit's compositor, against stand-ins
python3 tests/glyphsets.py  glyph sets placed by the catalogue reaching each display's Blit
python3 tests/holdlock.py   the pointer lock going to the display showing the window
python3 tests/holdrenew.py  hold upgrade renewing two stacked displays' clients
python3 tests/holdseam.py   a picture across the seam of two stacked displays, cut for each
python3 tests/shots.py      tools/screenshot.py's grid and pictures
python3 tests/superdrag.py  Super as the drag modifier
python3 tests/hoverwant.py  a window asking for the pointer's movement for itself
python3 tests/widgetroles.py  the themed controls and the LCD roles
python3 tests/saverload.py  the screen saver started again after a rescan
python3 tests/launcher.py   what the search finds, how it matches, and its switches
python3 tests/keepawake.py  a program keeping the screen awake, by its window or the bus
python3 tests/natscale.py   Program Scale, told to Blit's compositor per display
python3 tests/archives.py   an archive in Files as a folder; Compress and Extract
python3 tests/upgrade.py    the catalogue updating what it installed after an upgrade
python3 tests/onset.py      what a setting does beyond its value (dt_onset)
python3 tests/stale.py      a window left undrawn never shows a setting's old value
python3 tests/audience.py   which shared state each app's own process is sent
python3 tests/cellwire.py   an app's window drawn from its own process, as cell records
python3 tests/hosted.py     a real app drawing and taking keys in its own process
python3 tests/hostfail.py   an app in its own process that ends or hangs
python3 tests/hostmenus.py  a hosted app's menus, context menu, lists and dialogs
python3 tests/hostkinds.py  a pane, a strip module, a saver and bar items in their own processes
python3 tests/hostparts.py  a bundle as one process: its pane, bar hook and bar pop-up
python3 tests/hostedit.py   a hosted window's Edit menu, _idle, and work with no window
python3 tests/hostfield.py  what only a hosted app's process knows: a live field, a copy
python3 tests/hostconv.py   an app registered by reading its file, never running it
python3 tests/hostpix.py    pictures from an app's own process, through hold, to every display
python3 tests/zygote.py     app processes forked from a zygote; a terminal's program kept
```

Beside them are suites that drive a module or a command, mostly with no
terminal (`dav.py` and `mermaid.py` end with a desktop window each), each
against an independent answer -- a published conformance suite, a
second implementation, or a stand-in server of the suite's own:

```text
python3 tests/md_spec.py      md, every CommonMark and GFM spec example
python3 tests/html_tree.py    html, html5lib's tree-construction cases
python3 tests/uni_bidi.py     uni, Unicode's own bidi conformance suites
python3 tests/uni_shape.py    uni's Arabic shaping, against GNU FriBidi
python3 tests/hcal_icu.py     hcal, against ICU, day by day
python3 tests/salat_adhan.py  salat, against adhan-js
python3 tests/pim_rrule.py    pim's recurrence, against RFC 5545's examples
python3 tests/pim.py          pim, and dav's CalDAV and CardDAV side
python3 tests/mail.py         email, against tests/mailserve.py
python3 tests/dav.py          dav, against tests/davserve.py
python3 tests/fetch.py        fetch, against tests/fetchserve.py
python3 tests/archive.py      archive, against real tarballs, zips and disc images
python3 tests/mermaid.py      mermaid, the properties every drawing must have
python3 tests/appmgr.py       the catalogue, against a stand-in index and a copy on disk
python3 tests/traymod.py      dbus, the tray's watcher and host, against tests/trayitem.py
```

And more with no terminal of their own: `inspect_symbols.py`,
`inspect_records.py`, `inspect_spans.py` and `inspect_vars.py` hold the
inspect module's records to the source they describe; `regread.py` holds
what the desktop reads from an installable's file without running it to
what the same file registers when sourced, for every installable in the
tree; and `contain.py` tries each way out of the contain module that a
Sheet formula would take.

The stand-ins (`mailserve.py`, `davserve.py`, `fetchserve.py`,
hibr-vault's `bwserve.py`, which `vault.py` uses) are servers, not suites, and so are
`frameserve.py`, Blit's frame socket at wire version 5, which refuses what Blit refuses (`old` for a Blit before 0.3.74, `v3` to import dmabuf frames, `nodma` for none; an `INPUT` route refused ENOENT for no such socket, EACCES for a socket the uid does not own, EBUSY for a second),
`natserve.py`, Blit's compositor for programs, and `trayitem.py`, a program's
tray item and its menu on the session bus;
`tests/net/` holds the programs that stand in for `nmcli`, `bluetoothctl`,
`pkexec` and `pkttyagent`, with the output they were captured giving (see
its [README](net/README.md)). `pdfmake.py` writes the PDF Reader's
documents, and `appslice.py` cuts `apps.py` and `desktop.py` into their
parts (`SUITES` in it says which sections each part runs and how many
checks it makes). All of these suites are in `tests/all.py`'s `SUITES` --
`desktop.py` and `apps.py` as their parts.

`term_diff.py`, in the first list, drives no pty of its own. It feeds the
same bytes to `mods/term` (`term new` and `term feed`) and to a private tmux
server, and compares the two screens -- short sequences each aimed at one
behaviour, and real programs' output recorded into `term/` from a generated
file (`--record` makes them again; never record anything that shows this
machine's own processes, host or paths). Where xterm and tmux disagree, the
case asserts xterm's result and says why. It skips when tmux is missing.

**`screen.py` is the only pty harness.** It holds the pseudo terminal, the
key and mouse helpers, the assertion tally, and the model that reassembles a
screen from the escapes the console emitted -- which is necessary, because the
display sends only the cells that changed, so grepping the byte stream finds
`78-200/200` where the display reads `178-200/200`. There used to be six
copies of that and five of the model, differing in timings, so fixing one
fixed one. Do not write a seventh; add what is missing to `screen.py`.

It also names scratch files: `screen.scratch("desktop-rsz.hibr")` puts this
process's own pid in the name. `all.py` and `asan.py` can run side by
side, so two copies of a suite are live at once, and a fixed name means
one unlinks the file the other was about to be started on -- which fails
only when two run together and reads as a check about something else.

**It waits for the program, not for the clock.** A desktop run with
`HIBR_TESTIDLE` set -- every `Term` sets it -- prints an escape a terminal
ignores each time a frame is on screen and it is about to wait, carrying how
many bytes of input the console has read by then. A `Term` that has seen one
waits after each key for the one that has caught up with everything sent, so
a key costs what drawing it costs, and a frame a timer asked for is never
taken for the key's. A key sent with an explicit `settle` still sleeps it,
for a test waiting on something outside the frame; a number among the keys
is a pause, for a game or a clock that moves on time; and `quit` returns the
moment the program has exited. Programs that never say they are idle -- the
pager, the editor -- keep the old fixed timings. A terminal window's own
program starts on its own time, so `tests/apps.py` gives it a moment before
the first key.

**It fails a suite in which any session printed a shell error.** A line
`hibr: ...` ending in a newline is never something the console drew, so
every session is scanned as it closes, and `report` adds the check. An error a
test provokes on purpose is declared beside it with `expect(pattern)`, by
what it says, so an unexpected one in the same session still counts.

**It counts its checks.** `report(N)` fails a suite whose checks made are not
N, so one that stopped being reached cannot read as a pass.

**`tests/all.py` runs everything at once** -- `tests/run.sh` and every
suite in its `SUITES`, one per core -- with one line each and full logs under
`build/test-logs/`; `make check-all` is the same. They are independent: each
pty run has its own terminal, XDG directories and hold sockets. It runs them
with `V=1` unless the environment says otherwise, so a failing check leaves
the screen it failed on in its own log; a pass prints no dump, so this costs
nothing.

More tools sit around it:

- **`tests/choose`** -- which tests a change needs, read each time from what
  every test and script loads; `--why` says by which way. No release uses it
  yet (ADR 0069), and **`tests/opened`** is what it has to pass first: it runs
  tests under strace and names each file one opened that `choose` had not
  foreseen. The cure is a rule in `choose`, or a line `# reads: PATH...` in the
  file that opens it.
- **A walk** (`tests/924-wallpaper.t` is the first) is how a part of the desktop
  is proven from now on: the steps of `tests/show`, through one desktop, with
  what each showed recorded. It replaced 16 checks that started a desktop each,
  at a twelfth of their processor time (2.5 s for 29). Before the old checks of
  a part go, its walk has to notice real faults planted one at a time in a copy
  of the tree (ADR 0069).
- **`tests/affected.py`** -- the suites a change reaches, from `git diff`,
  from `--since REF` or from paths given; `--run` runs just those with
  `all.py`, `--why` says which path chose each. Module dependencies are read
  from each module's `hibr_require` and `hibr_provide`, not listed, and an
  unrecognised path reaches everything, as do `src/`, `include/`, the
  Makefile and `tests/screen.py`. A change under `programs/desktop` reaches
  only the suites `tests/coverage.tsv` says called the changed function.
  **`python3 tests/affected.py --since <last tag> --run` is the release
  gate**; `all.py` is the daily full run, about 21 minutes on this box's
  four cores, after which the map is taken again.
- **`tests/covmap.py`** -- the map `affected.py` narrows the desktop with.
  `--take` builds the census shell (`make census`), runs every suite under
  it and writes `tests/coverage.tsv`: for each function defined under
  `programs/desktop`, the suites that called it, with the commit it was
  taken at on the first line. It refuses a tree with changes, since a map is
  taken at a commit; run it in a clean worktree and commit the map.
  `--write` writes it again from the last run's logs, and `covmap.py
  FUNCTION...` says which suites the map has calling each. The map refuses
  three questions, and each runs every desktop suite instead: a changed
  line outside a function body, a function it has no entry for, and a map
  not taken in this history. What it cannot see is a call made after it
  was taken, so `affected.py` diffs from the map's own commit whenever that
  is older than the tag.
- **`tests/census.py`** -- builds `build/hibr.census` (`make census`), which
  logs every function call, runs the desktop suites under it and lists each
  desktop function no suite called, with the count and which way it moved
  since the last run. Calls whose arguments did not bind are listed too.
  `--expansion [prefix...]` also lists every place, file and line, where an
  expansion split or a value globbed or matched as a pattern -- what
  `strict expansion` would change -- so a file can be made strict from
  evidence rather than by reading it. `--types` lists every declared
  parameter by what the suites passed it: an integer every time, an integer
  or nothing, or anything else -- the evidence for typing it.
- **`tests/strictvars.py`** -- reads every function in each desktop file that
  says `strict` and fails on any assignment that would create a global:
  what `strict vars` refuses at run time, found on every path rather than
  only the ones a suite reaches. It reads the parser's own record of every
  write (`inspect vars`). A suite in `all.py`; about six seconds.
- **`tests/deps.py`** -- reads every file of every script kind the
  catalogue installs (taken from its own `CAT_KEXT`) and fails on what would
  break once the file is installed somewhere other than this tree: a path
  built from the file's own location, a sourced library the desktop does
  not load, and a call into another installable with no `dt_has`,
  `dt_needs` or `command -v` in its function (ADR 0046). It reads
  `inspect` records, the guards' and sources' own arguments among them. A
  suite in `all.py`; fifteen to twenty seconds.
- **`tests/inspect_checks.py`** -- the rules an app is held to, each a
  mode over the files given (several modes at once share one query a file):
  `duplicates`, `combined`, `arity`, `opens`, `menus`, `strict`, `pens` and
  `glyphs`. `540-examples.t` runs them over the tree; `app` runs every one
  an app is held to, and exits 1 on any finding, which is what the
  catalogue's `addapp` is to run over a bundle before it is indexed
  (Gitea #541). `glyphs` reads text, since what a string holds is the one
  thing `inspect` does not disclose.
- **`tests/idlepass.py`** -- what one idle pass of `dt_run` costs, in
  instructions under callgrind, never by the clock (ADR 0050, Decision 8:
  inert prototype code once cost 135 us a pass and nothing noticed). The
  real loop on a pty with the tree's installables loaded; a ticker counts
  the passes and ends the desktop at the Nth, and 20 passes subtracted
  from 60 leave one pass with startup and load cancelled. Held under a
  bound that fails a 100 us slowdown put in the loop on purpose. Needs
  valgrind, and fails without it; run alone, never beside other suites
  (a loaded box adds clock-driven work to a pass: 12.53 M under four
  spinners against 11.9 M alone); under the sanitizers, whose build no
  count describes, it checks only that the passes run.
- **`tests/inputlat.py`** -- how long the person's input takes to reach
  the screen, per app (ADR 0050's sensitivity requirement,
  `wm/latency.hibr`): an app whose key and the draw after it each stay
  under a stall, together past `DT_HOLDMS`, is named `late:` in the log
  (which the suites fail on, as on `held:`), a fast app beside it is not,
  each app's inputs and times are in `desktop ctl stats`, and a window
  whose program echoes 200 ms late is never blamed for the program -- by
  the processor for the first, by the clock at a person's own mark for the
  last. Fails against the build without the measure.
- **`tests/appseam.py`** -- the seam every call into an app goes through
  (`dt_appfn`, ADR 0050): a menu command the app declared, a
  confirmation's Yes, a note's action and a dialog's answer, each handed in
  from the app's own code, run as the app's when called back -- recorded
  with their owner (`DT_CALLER`) -- and what the desktop asks for itself
  stays the desktop's; and an installable's hooks -- a bar hook, a mode
  hook, a bar item's command, a location's question, a ticker -- registered
  while its file loaded, run as that file's, and a ticker an app registers
  from its own code runs as the app's; a Control Panel pane's owner is its
  file, and a saver started by the framework runs as its file's. Fails against the desktop before the
  owners were recorded.
- **`tests/rtchan.py`** -- the app runtime's socket (ADR 0050) through a
  pty: an app process sourcing only `runtime.hibr` says hello and what it
  tells the desktop happens there, its words whole (blanks, a percent, an
  empty word); a name `interface.tsv` does not carry as a told request is
  refused by name; another protocol is refused and the person told hibr was
  updated, with Restart Desktop on the note; and nothing listens until an
  app process is started. And an app with a loop of its own: told to run
  its own function, it does and tells back; 300 tells run whole and in
  order; a fifo it watches wakes it; idle it spends nothing; a name the
  interface defines is refused; it holds none of the desktop's terminal;
  and it ends on its own when the desktop closes its socket or is killed
  outright -- each failing against the fault it was written for (an
  inherited terminal, a lost standard error, a hangup). And the desktop's
  state reaches it: its settings at the hello, a setting saved and the
  focus moving ahead of the next thing it is told (each failing with its
  door taken out), and nothing at all over three idle seconds. Fails against a
  ticker loop that drops a ticker registered during its pass.
- **`tests/appcalls.py`** -- every platform function an installable in this
  tree calls is classed for an app's own process (ADR 0050), and fails on
  one that is not: `tools/appcalls.py --check`, read by the inspect module,
  never run; and the desktop's list of saved settings can be read, which
  `tools/appstate.py` classes the platform's globals by; and every place
  the platform runs code by a name it does not write is classed for an
  app's own process and matches `programs/desktop/callsites.tsv`
  (`tools/callsites.py --check`), a call by a name in shared code the
  desktop reaches failing unless it is listed with its reason; and every
  call into an installable through the seam is of a kind decided as asked,
  pushed or told, with what no answer means, no told kind's answer read
  anywhere, matching `programs/desktop/seamcalls.tsv`
  (`tools/seamcalls.py --check`). The catalogue's half is checked by
  `./stale` in its own checkout. A suite in `all.py`; about ten seconds.
- **`tests/scopes.py`** -- starts the desktop with the platform alone, as
  the package ships it, with each installable alone in an empty data folder
  over the platform (and then launched, opened or started, so its callbacks
  run), and with every installable over the shipped desktop; any shell
  error fails it, naming the installable. Derived from the tree, so a new
  app is covered with no edit. A suite in `all.py`; about two minutes.
- **`tests/uifuzz.py`** -- random keys, clicks, drags and wheel turns inside
  one app's window, then: still running, still answering, nothing printed.
  A suite in `all.py` at the fixed `SEED=1`; `SEED=random` explores, and a
  failure prints the line that replays it. Task Manager, Files, Terminal
  and the Date & Time pane are not targets: they signal processes, move
  files, run a shell and run sudo on the machine running the tests.
- **`tests/uifuzz.py oracle`** -- the same idea turned on the drawing rather
  than the surviving: one composed desktop (a bare sticky note and an
  ordinary window that overlap nothing, so both can be left alone; another
  overlapping a terminal, so it never is; a picture wallpaper as real
  pixels) and, after every random event, the screen compared against the
  same frame with the skipping turned off -- glyphs **and** pens, since a
  shadow is a colour. `ON=100 python3 tests/uifuzz.py oracle` pushes it
  harder; 30 events is what the gate pays for, about a minute. It carries
  two guards of its own, because an oracle that cannot fail reads exactly
  like one that passes: a mark written by the key that forces the redraw, so
  an event whose comparison was vacuous fails, and one written whenever a
  window is left alone, so a run that skipped nothing fails too.

The screen model keeps the pen each cell was drawn with, as well as its
character: `sc.style(r, c)` gives its foreground and background as
`#rrggbb` and whether it was bold, so a test can check what is highlighted,
not only what is written.

It is also runnable, which is what to reach for instead of a throwaway script:

```text
python3 tests/screen.py programs/desktop/session.hibr
python3 tests/screen.py -c 'mod load build/mods/mon.so; mon'
```

## Tests that guard the documentation and the examples

- **`530-docs.t`** fails when a builtin has no entry in `docs/builtins.md`,
  when an internal link stops resolving, or when a decision record is not
  indexed.
- **`531-doc-examples.t`** reads every page with code in it -- all of
  `docs/`, the READMEs, the decision records and the desktop guides. Each
  ```` ```sh ```` block followed by an ```` ```output ```` block is run in an
  empty directory and must print exactly that; one that cannot run says why
  in a `<!-- not run: ... -->` line just before it; a `<!-- setup ... -->`
  comment supplies a file or helper an example assumes; and every other code
  block names what it is (```` ```text ````, ```` ```c ````). A bare fence, or
  an example that neither shows its output nor says why not, fails.
- **`540-examples.t`** runs every script in `examples/`, and fails on a
  function defined twice or a desktop callback that names fewer arguments
  than the window manager hands it.
- **`850-lint.t`** lints every example with `hibr --explain` and fails on
  any finding, beside a firing and a quiet case for each lint rule.

## Comparing against bash

Two tools sit outside `run.sh` because they need bash and a generator, and a
generator written in the shell under test could not be trusted to report that
shell's failure:

```text
python3 tests/diff.py --shell ./build/hibr 250     # random snippets, both shells
python3 tests/corpus.py --shell ./build/hibr --list scripts.txt
```

`diff.py` skips a snippet only when one of its `DELIBERATE` patterns -- each a
decision record -- can fire in it, and each pattern matches only the
construct it names. `corpus.py` runs real scripts with `--help`, `--version`
and no arguments under both shells, each in a sandbox of its own (its own
`HOME`, `TMPDIR` and directory, stdin closed, five seconds), and compares
standard output and status; the sandbox path and a `mktemp` suffix inside it
are normalised first. It executes the scripts it is given, so give it a list.

Each difference these find and fix gets a test of its own, compared against
bash: `855` (an exit inside a condition),
`865` (a malformed `${…}` after `=~`), `870` (return and break outside a
function or loop), `875` (a function
in a pipeline or the background), `880` (`BASH_REMATCH`), `895` (the four
`corpus.py` found in real system scripts), and the recorded `860` (a script
runs as it is read), `885` (`--plan`) and `890` (quoted keys in arithmetic)
for what is hibr's own.

## Fixtures without dependencies

`410-object.t` and `420-status.t` need git repositories, but the suite cannot
depend on `git` being installed and must produce identical output everywhere.
Both build their fixtures from `printf` with octal escapes — real zlib streams,
a real packfile with `OFS_DELTA` and `REF_DELTA` entries, real index files in
versions 2 and 4 — generated once and committed as part of the test. No `git`
binary is involved, and the bytes are the same on every machine.

A fixture may need a *compiler*, which is different from needing a program:
this tree is built with one, so `710-sysinfo-id.t` compiles
`tests/sysinfo-id.c` to check logo selection in C, and
`999-mod-initfail.t` compiles `tests/modfail.c` into a module whose init
loads another module and then fails. Both say what they skipped when there
is no compiler. `tests/fetch.py` does the same with `tests/fetchapi.c`, a
module that drives the `"fetch"` interface from C the way the web module
does -- a streamed body and a cancel -- which the `fetch` builtin cannot
reach. The module one is a fixture rather than two real modules on
purpose: a check assembled from `hold.so` and `pty.so` without a `term.so`
reproduces the crash here and passes vacuously on any machine whose
`HIBR_MODDIR` holds a `term.so`, which is the way 0.59's lint check came to
pass for the wrong reason.

## In `self.hibr`

Assert on `"${a[*]}"`, never `"${a[@]}"`. The latter splits into several
arguments, and the assertion silently never runs.

## Before calling anything done

```text
gcc -Iinclude -DHIBR_TLS -DHIBR_SYSDIR=\"/var/lib/hibr\" \
    -DHIBR_MODDIR=\"/usr/local/lib/hibr\" -g -O1 -fsanitize=address,undefined \
    -fno-sanitize-recover=undefined -w -rdynamic -o build/hibr.asan src/*.c -ldl
ASAN_OPTIONS=detect_leaks=0 HIBR=./build/hibr.asan tests/run.sh
ASAN_OPTIONS=detect_leaks=1 ./build/hibr.asan tests/<one>.t
SEED=7 python3 tests/fuzz.py ./build/hibr.asan 500
```

`python3 tests/asan.py [suite...]` does the pty suites as well: `make asan`
builds the shell and every module with the sanitizers into `build/asan`, and
every suite runs against them, with reports written to `build/asan-logs`
rather than stderr, so one from a desktop (whose stderr is its log) or a
forked child is still found. Any report fails the run.

`python3 tests/asan.py --quick [--since REF]` is the gate before a release
that changes C, a few minutes instead of twenty: run.sh, self.hibr and 300
rounds of the parser fuzzer, run.sh again with leak detection on (Gitea
#351, so a leak fails the gate rather than waiting to be looked for), every
suite of a C module outside the desktop (`QUICK` in `tests/asan.py` names
them), and whichever suites
`tests/affected.py` says a module changed since REF -- the last tag unless
given -- reaches; the desktop's own pty suites only when that module is
one they draw through (console, term, pty, hold). A change to the shell
alone adds no pty suite: those exercise the desktop's scripts, which reach
C only through the core run.sh covers. Past `QUICKMANY` suites it
prints that the run should be alone, not beside `all.py`; `QUICK` itself
is longer than that now, so every quick run says so. The
full run is not per release: once a day, at the end of a long session, or
after a risky C change, so a memory bug only a pty suite reaches, in C the
release did not change, is found after the release rather than before it.

On a kernel with high ASLR entropy the sanitizer build loops printing
`AddressSanitizer:DEADLYSIGNAL` instead of running. Wrap it in `setarch -R` and
point `HIBR` at the wrapper.

A module is compiled separately, so a sanitized shell alone does not sanitize
it. `make asan` builds every module, the prompt module included, into
`build/asan/mods`; to cover one by hand, build it with the same flags and load
that copy:

```text
gcc -Iinclude -g -O1 -fsanitize=address,undefined -w -shared -fPIC \
    -o build/prompt-asan.so mods/prompt/*.c mods/inflate.c mods/inftab.c mods/gfxask.c
```

More in [the testing documentation](../docs/testing.md).

## Looking at a change: `show`

`tests/show` takes steps on standard input, a line each, and prints what each
one showed: those of `desktop show` (an app or a Control Panel pane opened in a
desktop of its own, keys, a click on a text, the screen, a row's colours, the
log), on this tree's build, and `build` and `test NAME`. hibr alone, no Python.

```text
printf '%s\n' 'run calc' 'key 7 + 5 enter' 'wait 12' screen | hibr tests/show
```

The driver is `programs/desktop/lib/show.hibr`, which the package ships, so
other projects prove their apps with the same one.
