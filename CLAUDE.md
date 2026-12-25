# CLAUDE.md

Context for working on **hibr** — a small, fast, bash-flavoured shell in C,
built with tcc. Read this first; it records the conventions, the design
decisions and the traps already found, so they don't get rediscovered.

## What hibr is

A shell that runs a useful subset of bash syntax in ~22,900 lines and a 497 KB
binary, with resident memory under two-thirds of bash's and about 280 kB more
than dash's, and 2.7 times bash's speed on a tight loop, 10% behind dash's
(all measured on 0.99.416 by `tools/measure.py`, which prints the README's
Measurements table -- run it rather than trusting a number written here). It is *not* a drop-in bash replacement
and must not be described as one: some divergences are deliberate (see Design
decisions).

Its reasons to exist beyond size: nested maps, JSON with type fidelity, regex
capture, in-process text/array operations, native TCP/TLS/Unix sockets and
servers, typed function signatures, result slots (`x := f` without forking),
declared CLI arguments, and a module ABI that lets modules add *protocols*
(`/dev/<name>/…`), not just commands.

Version and ABI: `HIBR_VER` and `HIBR_ABI` in `include/hibr.h` -- read them
there; a number written here goes stale (it said 0.21 for twenty-eight
releases).

## Build and test

    make                 # tcc; builds ./build/hibr and build/mods/*.so
    make TLS=0           # compile TLS out entirely
    make CC=gcc OPT=-O2  # optimised: ~20% smaller text, ~45% faster, not the default
    make check           # = tests/run.sh
    make check-all       # = tests/all.py: every suite, side by side, ~22 min on 4 cores, two suites a core
    make install         # PREFIX=/usr/local, modules to $(PREFIX)/lib/hibr,
                         # the desktop to $(PREFIX)/share/hibr/desktop,
                         # `desktop`, `catalogue` and `contacts` launchers to
                         # $(PREFIX)/bin, and `please` with the polkit
                         # helpers where POLKITDIR is set (docs/deployment.md)
    ./build/hibr -n script      # parse only

    tests/run.sh [-v] [prefix]           # C-side harness, every tests/*.t
    ./build/hibr tests/self.hibr                 # suite in hibr, 92 assertions, planned
    python3 tests/{console,cat,most,hvi,mon,mtr,editor,desktop,apps}.py
                                 # the full-screen suites, each through a pty
    python3 tests/apps_{panel,reach,office,write,core,more}.py
    python3 tests/desktop_{basics,windows,pictures,session}.py
                                 # apps.py's and desktop.py's checks in parts, as all.py runs them
    python3 tests/term_diff.py   # mods/term against tmux, cell by cell
    python3 tests/uifuzz.py      # random input into each app, seeded; SEED=random
    python3 tests/uifuzz.py oracle   # every frame against a full redraw (ON=100)
    python3 tests/affected.py --run      # only the suites a change reaches (the release gate)
    python3 tests/covmap.py --take       # the map it narrows the desktop with (daily)
    python3 tests/census.py      # desktop functions no suite calls, and the count
    python3 tests/asan.py        # every suite, pty ones too, under ASan and UBSan
    python3 tests/asan.py --quick    # the release gate: core, C modules, what changed
    python3 tests/strictvars.py  # every global a strict desktop function would create
    python3 tests/deps.py        # what an installable reaches outside itself (ADR 0046)
    python3 tests/scopes.py      # every installable alone and over the shipped desktop
    python3 tests/screen.py programs/desktop/session.hibr
                                 # the same harness, to look rather than assert
    python3 tests/diff.py --shell ./build/hibr 250   # snippets, diffed against bash
    python3 tests/corpus.py --list <file>        # real scripts, run under both shells
    HIBR=./build/hibr REF=dash tests/run.sh      # compare against another shell

The release gate is targeted, the daily run is not. A release runs
`python3 tests/affected.py --since <last tag> --run` and then, when C
changed, `tests/asan.py --quick`, one after the other. After a full gate,
a change only to test code reruns just the suites it affects (owner,
2026-11-05); the next full run covers a harness change reaching one not
rerun. A change to `src/`,
`include/`, the Makefile or `tests/screen.py` still reaches every suite. A
change under `programs/desktop` reaches the suites that **called the
changed function**, as measured by `tests/coverage.tsv`. Once a day, and
after a core change, run the full `tests/all.py`, then
`python3 tests/covmap.py --take` in a clean worktree at a commit, and
commit the map it writes. The map refuses three questions, and each of
them runs every desktop suite instead:

- a changed line outside a function body;
- a function no suite was seen calling;
- a map not taken in this history.

Its one blind spot is a call path made *after* it was taken, so
`affected.py` diffs from the map's own commit whenever that is older than
the tag. That blind spot is as wide as what changed since the map, and
the daily run keeps it to a day. The map also widened the old rule: it
found eight suites (web, youtube, holdpix, mermaid, pdfapp, xscreen,
shots, dav) that draw through the desktop, which the hand-written
`DESKTOP` list had never named.

Sanitizers come in two tiers. `tests/asan.py --quick` is the gate a release
that changes C waits for (minutes): run.sh, self.hibr, the parser fuzzer,
the quick C module suites (`QUICK` in `tests/asan.py`, 39 of them with
run.sh: inspect_symbols, inspect_spans, inspect_records, inspect_vars, cat,
console, cellwire, term_diff, md_spec, html_tree, mail, pim, pim_rrule, dav,
fetch, webserve, pgmod, uni_bidi, uni_shape, hcal_icu, salat_adhan, sixel,
kitgfx, holdpix, dmabuf, frames, holdrenew, holdseam, hostpix, holdlock,
native, archive, mermaid, pdfapp, traymod, glyphsets),
and the suites a
module changed since the last tag reaches -- the desktop's pty suites only
when that module is one they draw through (console, term, pty, hold): a
module the desktop merely loads is checked by its own suites, and the
nightly run covers the rest. A release that changes no C skips it. The full `tests/asan.py` is not run per release: once a day, at
the end of a long session, or after a risky C change -- one at a time, never
beside a gate, whose time it doubles. Any report it makes is a ticket at
once. By hand, the core alone:

    make asan            # the same build the gate uses, modules included
    gcc -Iinclude -DHIBR_TLS -DHIBR_SYSDIR=\"/var/lib/hibr\" \
        -DHIBR_MODDIR=\"/usr/local/lib/hibr\" -g -O1 -fsanitize=address,undefined \
        -fno-sanitize-recover=undefined -w -rdynamic -o build/hibr.asan src/*.c -ldl
    ASAN_OPTIONS=detect_leaks=0 HIBR=./build/hibr.asan tests/run.sh
    ASAN_OPTIONS=detect_leaks=1 ./build/hibr.asan tests/<one>.t    # leak check
    SEED=7 python3 tests/fuzz.py ./build/hibr.asan 500             # parser fuzzing

On a kernel with high ASLR entropy the sanitizer build loops printing
`AddressSanitizer:DEADLYSIGNAL` instead of running a single command. Disable
randomisation for it — wrap the binary in `setarch -R` and point `HIBR` at the
wrapper script.

Dependencies: libc and libdl only. libssl is `dlopen`ed on first TLS use, never
linked, and no OpenSSL headers are needed to build.

## Editing this tree

Use hibr's own `lines` module rather than sed, grep or a python replace
(Gitea #67). From any shell:

    hibr -c 'need lines; lines show src/expand.c 1300 1320'
    hibr -c 'need lines; lines grep -C 3 dt_want src mods examples'
    hibr -c 'need lines; lines edit tests/apps.py' <<'E'
    <<<<
    old text, any number of lines
    ====
    new text
    >>>>
    E

`edit` applies its blocks in order and writes nothing unless every old
text occurs exactly once at its turn; end an old text with an empty line to
take the line ending with it. `-n` checks without writing. `need` loads
the installed module; for one not yet released, `HIBR_MODPATH=build/mods`.

An agent's own tooling can rewrite a `\uXXXX` in the text it sends before
`lines` ever sees it: an anchor holding one then matches nothing ("found 0
times") although the line is plainly in the file, and a *new* text holding
one can land as the character or as a doubled backslash. Anchor on a line
without such an escape, and read the bytes back (`grep -n ... | od -c`)
whenever a replacement writes one.

## Coding conventions (non-negotiable)

- **C, built with tcc.** Everything must compile under `tcc` with no warnings
  that matter. gcc is used only for sanitizers and profiling.
- **No comments in code**, except a single-line description above every
  function. Prefer log messages (`lg(HIBR_LDBG, ...)`) over comments to explain
  behaviour; they are visible with `hibr -d 3`.
- **No static buffer sizes.** Everything is dynamically allocated: `str` for
  strings, `vec` for lists, arenas for AST and expansion temporaries. A
  fixed-size local array for data is a bug; a number or a request is
  formatted into a `str` with `s_fmt`, never `snprintf` into a local.
  (Constant chunk sizes used for dynamic allocation, like `HIBR_IOCH`, are
  fine, and so is an array whose size a file format fixes -- a tar header,
  an MD5 block -- which says so on the line above it.)
- **No nested/local functions.** Top-level functions only; they are non-static
  so modules can reach them with `-rdynamic`.
- **Short, memorable names** — `ex`, `xw`, `lx_next`, `v_setp`, `rd_do`.
- **Public macros are guarded** with `#ifndef` so they never need redefining.
- **Unified types**: `str`, `vec`, `arena`, `word`, `part`, `node`, `var`,
  `ent`, `sh` are shared across the whole codebase and the module ABI.
- Full runnable code, never placeholders.

## Source layout

| file | role |
|---|---|
| `include/hibr.h` | public types, macros and the module ABI (`HIBR_ABI`) |
| `include/pri.h` | internal declarations, tokens, the `lex` struct |
| `include/re.h` | our own regex declarations (tcc cannot parse glibc's) |
| `src/mem.c` | arenas with mark/release, `str`, `vec`, pools, `lg` logging |
| `src/var.c` | variable table; ordered nested maps (`ent`); arrays are maps |
| `src/lex.c` | tokens, quoting, `$…` parts, heredocs, `((…))`, `$'…'` |
| `src/parse.c` | recursive descent parser to an arena AST |
| `src/expand.c` | word expansion, splitting, globbing, braces, arithmetic |
| `src/exec.c` | execution, redirections, pipelines, functions, `[[ ]]`, loops |
| `src/bi.c` | the sorted builtin table and most builtins |
| `src/job.c` | job control, process groups, terminal handover |
| `src/trap.c` | traps, `fail`/`try`, `printf` |
| `src/edit.c` | line editor (UTF-8, wrapping), history, completion, `!!` |
| `src/daily.c` | aliases, dirstack, prompt, `.hibrc`, `command`, `time`… |
| `src/net.c` | sockets, `/dev/tcp|udp|tls|unix`, schemes, `listen` |
| `src/json.c` | JSON parse/emit/query over the map model |
| `src/text.c` | `str` and `arr` builtins |
| `src/regex.c` | `match` and `rsub` over POSIX ERE |
| `src/args.c` | `opt`/`args` declared CLI parsing, `title` |
| `src/fs.c` | `mkdir`, `rm` and `mv` as builtins, GNU-compatible, anything else to the program (ADR 0029) |
| `src/mod.c` | module loading |
| `src/plan.c` | `--plan`, the dry run: what acts on the world is refused and recorded (ADR 0027) |
| `src/wtab.c` | the display width of every codepoint, for `str width` and the line editor |
| `src/recheck.c` | asserts `include/re.h` against the real `<regex.h>` wherever the compiler can read it, so a wrong width fails the build |
| `mods/*.c` | reference modules: `sys`, `http` (scheme), `ls`, `math` (floating point; one of the two modules `--plan` may load, see `pl_pure`), `darwin` (macOS-only: `cpu`, `mem`, native `host_statistics`, no fork) |
| `programs/desktop/` | the window manager (`desktop.hibr`, a table of contents sourcing `wm/`, one concern to a file, and `widgets/`, the widget library apps draw with) and everything built on it — `apps/`, every **application**, listed under one Applications submenu with a folder inside it becoming a submenu of its own (file browser, terminal, Vault, Calendar, Contacts; `Accessories/` for the calculator, clock, image viewer, prayer times, sliding puzzle and stickies, and `Office/`, `Internet/` and `Games/`; the programs installed on the machine, and the person's own shortcuts, are listed there by `wm/programs.hibr`, edited in Control Panel > Applications Menu), `system/`, the desktop's **own** apps, listed on the hibr menu itself because they manage or report on the desktop rather than opening anything of yours (About This Computer, Control Panel, Task Manager, Modules, Notifications, Clipboard, Screenshot, Catalogue), `control-panel/` panes, `control-strip/` modules — see `programs/desktop/README.md` for how to use it and `programs/desktop/ARCHITECTURE.md` for how it is built |
| `tests/screen.py` | **the** pty harness and terminal model, shared by every full-screen suite |
| `mods/prompt/` | the prompt module, including a native reader for git's object store — see `mods/README.md` for the file-by-file breakdown |
| `mods/console/` | the text display: alternate screen, cell grid with damage-based redraw, panes, decoded keys; beside `"display"` it offers `"scroll"`, `"dpover"` (an RGBA picture blended over a pane's cells, kitty only) and `"dpframes"` -- a window's picture whose frames another program sends (`stream.c`, Gitea #486), kept under one kitty id and placement for life, with hooks the wait services without waking the script — see `mods/console/README.md` |
| `mods/frames.c` | `frames`: the socket a window's picture is sent to, speaking Blit's frame wire from the far side (Gitea #486, Blit ADR 0223): a program drawing into buffers is given its name and token in place of Blit's, and its dmabuf or memfd frames go through `"dpframes"` to every display under the picture's id, `FRAME release`s back in its own ids (frame channel version 5, Blit 0.3.74: every picture line's id is its third word); `serve -w` is Blit's compositor's, each program window a number of its own (`wm/native.hibr`, Gitea #494); its input route (`INPUT sock`) goes up the same way, `frames input N on\|off` from the window's `_focus` says when it is live, `frames input N hold confine\|relative` how a held pointer behaves; `frames place` from a window's drawing; a program's view (`WINDOW view`, wp_viewporter, Blit #159, Gitea #600) cuts and scales its picture and goes to Blit as `INPUT view` after its route, said again by hold to a display that comes afresh; a sub's view is drawn through it at Blit 0.3.127's pixel placement size (`W=`/`T=`), decided per display by that display's Blit (`bf_blitver`, `BF_SUBVIEW`; hold's `HD_BVER`), and an older Blit is sent the sub as before; `tests/frames.py` and `tests/native.py` drive it with stand-ins. The gamescope bridge, Screens' Wayland Screen and Steam with them went in 0.99.483 (owner, 2026-11-10), and `INPUT eis` is refused |
| `mods/gfxask.c`, `mods/gfxask.h` | what a terminal says it can do, asked once and shared by the console and hold's client: the picture protocols, the kitty keyboard, pixel mouse (1016), pointer shapes (OSC 22), pointer lock (7701), XTGETTCAP |
| `mods/blitfr.c`, `mods/blitfr.h` | picture frames handed to Blit by descriptor (Blit ADR 0202): the one copy of the protocol -- hello with the session's token, a 48-byte header and a sealed memfd over an abstract SOCK_SEQPACKET socket -- shared by the console, which sends straight to Blit when nothing is between, and hold's attaching client, which forwards what the held program's server passes it; `holdframes` is the interface hold offers the console for the held case, and `tests/frameserve.py` is the suites' refusing stand-in. Linux only |
| `mods/display.h` | the interface a display backend offers; `console` is the only one so far |
| `mods/cat/` | `cat` that is byte-identical in a pipe and useful on a terminal — see `mods/cat/README.md` |
| `mods/trace/` | unprivileged traceroute over UDP with `IP_RECVERR`, one-shot and live — see `mods/trace/README.md` |
| `mods/most/` | a pager on the display interface, the first module to use another — see `mods/most/README.md` |
| `mods/hvi/` | hibr's vi: gap buffer, lazy line index, linear undo — see `mods/hvi/README.md` |
| `mods/mon/` | a system monitor over `/proc` — see `mods/mon/README.md` |
| `mods/sysinfo/` | what the machine is, with a picture — see `mods/sysinfo/README.md` |
| `mods/pty/` | pseudo terminals: run a program on one and drive it — see `mods/pty/README.md` |
| `mods/term/` | a terminal emulator: a program's screen as cells, drawn into a window; `img.c` keeps the pictures a program sent (a sixel's own raster size in cells, a kitty transmission with its id) rather than dropping them, for `hold` to pass on — see `mods/term/README.md` |
| `mods/hold/` | sessions that outlive their terminal: detach, log off, attach again; it carries what the emulator draws nothing for -- the clipboard, the bell, a notification, a title, a link, and since 0.99.77 the pictures (Gitea #103) -- and tells the program what a cell measures on the client's own terminal, without which nothing in a held desktop can be pixels. See `mods/hold/README.md` |
| `mods/img/` | decode an image and draw it as terminal cells, jp2a-alike: PNG through libpng and JPEG through libturbojpeg, both dlopen'd on first use, chosen by the file's first bytes, EXIF orientation honoured — see `mods/img/README.md` |
| `mods/db/` | a small column store: typed columns in one mmap'd file, appended rows changed with `set`/`update` and deleted by a per-group mark (`compact` renumbers), filters and aggregates, zone maps per 1024-row group -- see `mods/db/README.md` |
| `mods/web/` | a browser: headless Chromium over `--remote-debugging-pipe` (CDP, no WebSocket), each page as cells -- its text placed where laid out, over a half-block screenshot taken with the text made transparent; the Browser app is built on it -- it lives in the catalogue alone (hibr-apps, maintained beside `hibr-browser`) since 0.99.523, so `tests/web.py` drives the catalogue's copy through `screen.bundle()`, and its Arabic is its own `lang/browser.ar.json`. The YouTube app that was built on the tap and `media` is gone from the catalogue since 0.99.536, replaced by Video, which plays through WebKit; `web tap`, `take` and `tapseek` have no suite since `tests/youtube.py` went with it. The Browser also runs on the WPE WebKit module of the `hibr-browser` package, which offers the same `web` verbs, and asks `web caps` for what the engine does -- see `mods/web/README.md` |
| `mods/dav/` | a WebDAV client: RFC 4918 multistatus, transfers and conditional uploads, its HTTP the fetch module's since 0.99.363 (asked for per request with `hibr_require`, so a dropped fetch is never reached through a stale table); servers in `~/.config/hibr/dav` (0600, refused otherwise); `tests/davserve.py` is the suite's own server -- see `mods/dav/README.md` |
| `mods/fetch/` | an HTTP client for scripts and modules (Gitea #399): HTTP/1.1 from dav's, a pool of kept connections per process, chunked/closed bodies, gzip and deflate through `mods/inflate.c`, redirects resolved as RFC 3986 says with the caller's `Authorization`/`Cookie` dropped across origins, Basic and Digest, proxies with `CONNECT`, RFC 6265 cookies in named JSON jars merged on save; the `fetch` builtin, and the `"fetch"` interface (`mods/fetch.h`) the browser's downloads are built on -- call it from a child, never a thread, since TLS forks the relay; `tests/fetchserve.py` is the refusing stand-in -- see `mods/fetch/README.md` |
| `mods/media/` | video and sound: libavformat/libavcodec dlopen'd (59-62, FFmpeg 5.1-8), the few struct fields it reads located per release by `tools/mvoffsets.sh`; decode and sound threads, ALSA/AudioQueue/none/wav out, frames as half blocks or ASCII -- see `mods/media/README.md` |
| `mods/md/` | markdown: CommonMark and GFM, every spec example passing byte for byte (`tests/md_spec.py`); `md html` and `md lines`, the per-character styles Write draws from -- see `mods/md/README.md` |
| `mods/auth.c` | password checks through PAM, libpam `dlopen`ed: `auth check [-s svc] [-c confdir] user pw`, run as the user with no privilege (PAM's own `unix_chkpwd` is setgid, hibr never is); the desktop's lock (`wm/lock.hibr`) is built on it; `auth open`/`run`/`close` are a PAM session and a command run in it as the user, for the login screen (`programs/desktop/login/`, root under systemd, `hibr-login@.service` shipped off); the Debian package installs `/etc/pam.d/hibr` and `hibr-login` |
| `mods/inspect/` | `inspect functions\|calls\|refs\|check`: what a script defines, calls and names, as records with the exact source span, the parser's own view through a private observer, never running anything (ADR 0056, Gitea #532/#535, built by hui-assistant); `docs/inspect.md` is the contract, `programs/desktop/conventions.json` the desktop's registration rules |
| `mods/lint/` | the rules behind `hibr --explain`: walks the parsed tree and names mistakes, runs nothing; offers `"lint"` (`mods/lint.h`) and adds no builtin |
| `mods/html/` | HTML as the WHATWG standard parses it, our own tokenizer and tree builder, all 1792 html5lib tree-construction cases passing (`tests/html_tree.py`); CSS selectors, and `html lines`, the layout Mail reads messages through -- see `mods/html/README.md` |
| `mods/pim/` | calendars and contacts: iCalendar and vCard parse and build, RRULE expansion checked rule by rule against python-dateutil on RFC 5545's examples (`tests/pim_rrule.py`, its answers kept in `tests/pim/rrule.txt`), zones through zoneinfo with TZ put back, iTIP replies -- see `mods/pim/README.md`; the dav module carries them (`propfind`, `report`, `sync`) |
| `programs/desktop/wm/native.hibr` | programs' own windows through Blit's compositor (Gitea #494, Blit ADR 0228): started once a desktop on a `frames serve -w` socket when installed and Control Panel > Windows > Programs in Windows is on, its Wayland display given to everything the desktop starts; each window it opens is one of the desktop's (`native`), told its size in pixels from its cells with `activated` on the focused one, a close asks the program (`_canclose`) and the window goes on `gone`, popups are panes of their own (`pop<n>`) over their window, a program's own frame (`decor client`) gives a frameless window whose presses are the program's, a program's own drag picture (`WINDOW dragicon`, Blit 0.3.123) is drawn in a pane of its own above everything in place of the drag's glyph, and the display's size and rate go down as `WINDOW output`; `tests/native.py` against a stand-in compositor |
| `programs/desktop/wm/ctl.hibr` | the desktop's control socket, for Blit and tests: displays, windows, move/resize/focus as JSON, one request per connection, served between frames; `desktop ctl` (`lib/ctl.hibr`) is the client, and `rescan` is how the catalogue tells a desktop what it installed -- see Controlling a running desktop in `programs/desktop/WRITING.md` |
| `mods/dbus.c` | `dbus`: the session bus for the desktop's tray (Gitea #505) -- the StatusNotifierWatcher when nobody else is and a host always, items read and clicked, their com.canonical.dbusmenu menus read (one reader, for #500's global menu too); libdbus-1 dlopen'd, a private connection, and **never a call that waits**: every exchange is a message whose reply `dbus pump` takes up when the watched descriptor wakes the desktop. `wm/bus.hibr` is the one reader, handing each event to whoever registered for its first word; The package holds only this plumbing (`dbus open` takes no name): the tray (`menubar/tray.hibr`, with its pane `control-panel/trayset.hibr` as its part, `dbus tray on|off`) and programs' notifications (`control-panel/pnotes.hibr`, `dbus notes on|off`) are catalogue entries (the owner, 2026-11-15), and the package's bar items are the four `# platform:` ones, which `tests/541-ships.t` holds it to. `tests/traymod.py` against its own dbus-daemon; the harness sets `DBUS_SESSION_BUS_ADDRESS` empty, which is "no bus", so no other suite reaches the machine's own |
| `mods/dirwatch.c` | `dirwatch add\|drop\|fd\|read\|list`: folders and files watched by the kernel (inotify), one descriptor for `console watch`, so a change wakes the desktop at once and nothing polls; `read` answers the watches something happened under, each once, an overflow counting as all of them, and never the end of a dropped one. Files watches the folder it shows (0.99.520, Gitea #545); macOS has no inotify, so there it says so and Files compares the folder with a stamp once a second until kqueue is in. Linux only |
| `mods/varwatch.c` | `varwatch`: which watched variables changed, told by the variable table (one attribute bit, `A_WATCH`, and one hook asked before each write -- ADR 0050); the desktop shares its state with app processes through it (`dt_share` in `wm/rtwire.hibr`, the pass in `wm/rtserve.hibr`), and an app's process holds that state read only (`varwatch guard`) -- see `mods/README.md` |
| `mods/proctab.c` | `proctab`: every process under `/proc` in one call, `pid utime stime uid rss name` a line -- Task Manager's scan, which read the same in the shell and stopped a busy desktop for a quarter of a second once a second (0.99.399); its `/proc` reader is `mods/procs.c`, compiled into both proctab and mon |
| `mods/bytes.c` | `bytes len\|hex\|unhex\|b64\|unb64\|rand\|sha256`: text as bytes, so a script needs no `base64`, `od`, `wc -c` or `sha256sum` beside it (Gitea #641); a decoder refuses to bind bytes holding a NUL and writes them with `-o FILE` instead |
| `mods/webserve/` | `webserve`: a small web app served from a `listen -f` handler -- routes set before `listen` and inherited by each connection's child, the request in `WS`, templates (`{{x}}` escaped, `{{{x}}}` raw, `{{#list}}`), JSON through the core's `json emit`, static files held under their folder; logins by binding to LDAP as the user (libldap dlopen'd; an empty password is refused before the bind, since a directory takes it as an unauthenticated success), groups from `memberUid`/`member`; sessions as 0600 files named by the token's SHA-256 (`mods/sha256.c`, shared with bytes); CSRF on everything but GET/HEAD/OPTIONS; server-sent events since 0.99.602 (Gitea #711): `webserve event` appends to a log in the events folder from any process, each `webserve stream` is its own `listen -f` child waiting on inotify, ids are the log's generation and end offset so `Last-Event-ID` resumes across a turnover, and a new log goes into place by rename with its generation line already in it (a reader that met a half-made one replayed the log); since 0.99.605 (Gitea #736, for worcad) `webserve open`/`send`/`wait` are a stream the app feeds with its own ids -- counted, beaten, ended and bounded by the same code as `stream`, `wait -f` waking on a descriptor such as `pg fd` -- and `-H` adds a route's own headers, those webserve writes itself refused; `tests/webserve.py` against `tests/ldapserve.py`, which logs what reached the directory -- see `mods/webserve/README.md` |
| `mods/pg/` | `pg`: a PostgreSQL client over libpq, dlopened on first connect with its shapes declared here (Gitea #730, for Worca); `PQsendQueryParams` only, every wait bounded and monotonic, a transaction rolled back by the module the moment a statement in it fails; **every keyword libpq would otherwise read from `PG*` or the home folder is told or pinned, and the variables are out of the environment while it connects** -- a new libpq keyword is a thing to check; a handle belongs to the process that opened it; `tests/pgmod.py` runs a real PostgreSQL of its own (`apt install postgresql`) and fails, not skips, without one -- see `mods/pg/README.md` |
| `mods/csv.c` | CSV as RFC 4180 says: `csv read` (a map, built in one pass -- `hibr_setp` per field was quadratic, 50,000 rows took 3.5 minutes, now 0.24 s), `open`/`row`/`close` streaming, `line`, `split`; Sheet's CSV goes through it |
| `programs/catalogue.hibr` | `catalogue`, which installs what the desktop runs -- applications, themes, colour schemes, languages and modules -- installed as a command the way `contacts` is (ADR 0041, ADR 0045, Gitea #159) -- fourteen kinds now (`CAT_KINDS`), the thirteenth `lib`, code several apps share and none owns (0.99.526), the fourteenth `glyphs`, a Blit glyph set placed as the folder `glyphs/<name>/` that each display's hold client or the unheld console hands its Blit (ADR 0064, Gitea #658); called `apps` until 0.99.195, and it moves to `programs/catalogue.hibr` with the desktop (Gitea #236): an index over HTTPS with `dav get` (binary-safe to a file, where `dav request` NUL-terminates its answer), a bundle's `sha256` verified, `archive` to look inside before anything is unpacked, and `mkdir`/`rm`/`mv` to place it. No C, so no module. Each of the desktop's **nine** scan lists (menubar the ninth, since 0.99.351) reads `~/.config/hibr`, then the **system** scope (`$HIBR_SYSDIR`, `/var/lib/hibr`), then the user's `$XDG_DATA_HOME`, then the shipped copy -- so an administrator's install wins over anybody's own, and a file you wrote by hand still wins over both (ADR 0045). The `mods` kind is for **somebody else's** module only: hibr ships every module it builds, in every packaging, because a module is bytes and a source install compiles its own -- see ADR 0045's Alternatives for the split that was decided and then refused. What the package ships of the desktop is `packaging/ships`, one path a line, with every part those bring; `tools/ships.hibr` is the only thing that reads it, and the Makefile, `tests/scopes.py` and `tools/docshots.py` ask it (ADR 0047) |
| `mods/lines.c` | `lines show|grep|count|edit`: slicing, tree search and exact multi-line edits, so work on this tree needs no sed, grep or python -- see Editing this tree |
| `mods/copy.c` | `copy run|rename`: copying and moving trees in a job, with a status file the desktop reads and a stop file it drops, each item written under a hidden `.hibr-part` name and renamed when whole; Files' copy window (`programs/desktop/wm/copying.hibr`, Gitea #402) is built on it -- see `mods/README.md` |
| `mods/uni/` | bidi (UAX #9, both Unicode conformance suites passing), Arabic shaping (checked against FriBidi), mirroring and widths, tables generated by `tools/unigen.py` from one UCD version -- ADR 0030, Gitea #68 |
| `mods/hcal/` | calendar systems as data: Umm al-Qura (ICU's table, `tools/hcalgen.py`), the tabular Hijri calendars, any added as a JSON file in a folder; `hcal date|greg|month|name|list`, checked against ICU day by day (`tests/hcal_icu.py`) -- ADR 0034, Gitea #69 |
| `mods/salat/` | prayer times: the sun's place computed (Meeus), methods as JSON files in a folder, checked against adhan-js to the minute through the year and into the polar circle (`tests/salat_adhan.py`) -- ADR 0035, Gitea #70 |
| `mods/lang.c` | translation catalogues with CLDR plurals; the desktop translates at its widgets (`dt_tr`, `wm/lang.hibr`, `lang/`), `tools/strings.py` keeps the list -- ADR 0032 |
| `mods/email/` | IMAP (IDLE, Gmail's labels), POP3, SMTP and MIME; accounts in a 0600 file; `tests/mailserve.py` is the suites' stand-in server; the Mail app (`apps/Internet/mail.hibr`) keeps accounts offline through `programs/desktop/lib/mailsync.hibr` -- see `mods/email/README.md` |
| `mods/console/sixel.c`, `mods/console/kitty.c`, `mods/console/image.c` | pictures as pixels, in either of the two protocols a terminal might speak -- sixel (fixed 6x6x6 palette, or median cut per picture) and the kitty graphics protocol, which kitty alone accepts since it has never drawn a sixel -- and the regions the console owns: placed through `dp_api`'s `image`, kept until their cells are drawn through, emitted once, and for kitty deleted from the terminal when they go (ADR 0037); `console gfx` names the one in force |
| `mods/archive/` | a tarball as a folder (Gitea #102): `.tar` and `.tar.gz` indexed at open, `archive ls|stat|cat`, and a `/dev/archive/NAME/path` scheme so a member is a filename anywhere one goes; folders the archive never declared are implied from the names; since 0.99.439 `archive extract` (every name checked before anything is written, the whole refused on one that would land outside, overwrite or link out) and `archive create` (ustar with long names, gzip through `mods/deflate.c`'s `def_gzip`, whose CRC-32 png.c now shares) (Gitea #475). Not called `tar`, which would shadow the program -- see `mods/archive/README.md` |
| `mods/mermaid/` | Mermaid diagrams as cells (Gitea #140): flowcharts laid out the way dagre does it -- cycles broken, ranks by longest path, bend points on long edges, the median heuristic for ordering, and a track per edge in each gutter so two never merge into one line -- plus sequence diagrams (columns and rows, no layout) and pies as proportional bars; `mermaid render` answers rows **and the style of every character** as runs, the shape `md lines` and `sysinfo` use, which is the only way a module's colours reach a window, since a window draws cells through its pane and not bytes at the screen; everything it does not understand is named rather than half-drawn -- see `mods/mermaid/README.md` |
| `mods/pdf/` | PDF documents through Poppler (Gitea #348): libpoppler-glib, libcairo, libgobject and libglib all `dlopen`ed, the few struct layouts read across written from Poppler's own headers; `pdf view` renders the viewport of the laid-out document -- pages one under the next at a zoom -- to a PPM that `img draw` places, which is what makes a page pixels, half blocks or characters as the terminal allows; every position is points from a page's top left or pixels of the laid-out document, never a third system. The PDF Reader (`apps/Office/pdfr.hibr`, catalogue) is built on it -- see `mods/pdf/README.md` |
| `mods/inflate.c`, `mods/deflate.c`, `mods/inftab.c`, `mods/png.c` | deflate and its wrappers (zlib, gzip), both directions, written here rather than linked against libz, and shared: the prompt module reads git's objects and packs with it, the archive module a `.tar.gz`, and the console *writes* one to compress a still picture's payload before sending it -- `o=z` or a PNG, `console imgcomp` (Gitea #129). `inftab.c` is the tables both directions read, its own file so a module that only compresses does not carry the decoder; `png.c` is chunks, CRC-32 and per-scanline filter selection around `def_zlib` |

Each directory carries its own `README.md` with the detail: `src/`, `include/`,
`mods/`, `tests/`, `examples/`. User-facing documentation is under `docs/`, and
every deliberate divergence from bash has a record in `docs/adr/`. Keep those
current — this table is a summary, not the source of truth.

Every guide page is now written to the same standard: each claim run before it
was written down, and the output pasted back. `docs/interactive.md` was the
last thin one and its key table, completion behaviour and prompt escapes were
each checked through `tests/editor.py`'s pty before being described.

`docs/grammar.md` states the language: lexical structure, an EBNF grammar,
precedence tables and expansion order, all taken from `lex.c` and `parse.c`
rather than from memory. `docs/builtins.md` covers every builtin.
`tests/530-docs.t` fails when a builtin is added without a reference entry,
when an internal link stops resolving, or when a decision record is not
indexed, and `tests/540-examples.t` runs every example in `examples/`, so
none of it can rot quietly. Examples in `docs/data.md` and `docs/cookbook.md`
were each run and their real output pasted back; keep it that way.

## Core model, in brief

- **Memory.** `sh.ar` holds the AST; `sh.xa` holds expansion results and is
  marked/released per command, so loops don't grow. Function bodies keep their
  arena by moving it to `sh.held`. Scratch `str`/`vec` come from pools.
- **Words.** A `word` is a list of `part`s (`P_TXT` with a quote flag, `P_VAR`,
  `P_CMD`, `P_ARI`, `P_PSUB`). Expansion builds the text plus a per-byte quote
  *mask*; splitting and globbing only act on unquoted bytes.
- **Variables.** `var` holds a scalar and optionally an ordered map of `ent`,
  each `ent` a scalar or another map. `ty` carries JSON types. `am` marks a
  (possibly empty) map. Subscripts: all digits = literal key; containing an
  operator = arithmetic; bare name = its value if numeric, else literal.
- **Result slot.** `ret` sets `$RET`; `x := cmd` clears the slot, sets
  `sh.bind` so builtins fill it silently, runs the command, binds `x`.
- **Builtin table is sorted** and searched with `bsearch`. After adding a
  builtin, keep it sorted — `tests/260-builtins.t` fails if a name stops
  resolving.

## What belongs in the shell, and what does not

hibr is a bash replacement first. That is the thing it must not lose, and it is
easy to lose by accident, one convenient addition at a time.

**The core grows only for things that make it a better shell** — bash
compatibility, expansion, job control, the module mechanism itself. Everything
else is a module, and every module is `dlopen`ed on demand: a shell that only
runs your scripts loads none of them and pays for none of them.

**Tools are modules. Applications are scripts. What a person writes on purpose
is a script of their own; what the desktop writes for itself is data, never
sourced** (ADR 0054). The desktop follows
X's shape: the display is a module you load and unload, the window manager is a
script you run and exit, and the session file is the user's. Nothing stays
resident after it returns.

Something user-facing wanting to be in the core is the signal that it should be
a module. Measure before believing an addition is needed there: the whole of
one working day's tools — a pager, an editor, a monitor, a cat, a traceroute, a
display layer — cost the binary 5.7% and the loop nothing, because none of it
went in the shell.

## Design decisions (deliberate divergences from bash)

1. **errexit is scoped.** Exemption applies only to the tested pipeline, not to
   bodies of functions it calls. Any failing pipeline stage fails the pipeline
   for errexit, with or without `pipefail`, which since 0.99.604 is bash's
   option for `$?` and `if` (it was refused before, and every `set -euo
   pipefail` script died on its first line). Interactive shells abandon the line.
   A pipeline stage, a `( )` and a background job keep errexit, and a
   stage or subshell is exempt exactly when its status is tested; a child
   that stops is quiet (`errx` 2) and its parent reports once. `!` never
   trips it. A stage ran with errexit off from 0.21 to 0.99.230 (Gitea
   #270), which no test noticed because the outcome looked like success.
2. **`((expr))` never trips `set -e`** — its status is a value, not a failure.
3. **`=~` and `match` capture into `M`**; `=~` fills `BASH_REMATCH` as well
   (since 0.65, ADR 0004), because every model that wrote hibr without the
   reference read it and got nothing.
4. **Strict expansion is opt-in** with `set -S`: expansions never split or glob.
   Default stays bash-like until real scripts have been run under both.
5. **`**` globstar is always on**; symlinked directories are not followed.
6. **Brace expansion is literal-only**: `{$a,$b}` is not expanded.
7. **`ret` does not print**; functions return through `$RET` / `:=`.
8. **Arrays are sparse maps**, matching bash's counts and keys. A **quoted
   subscript is a literal key** (`h["content-type"]`); an unquoted one is still
   evaluated arithmetically.
9. **A command substitution does not inherit errexit**, matching bash's
   default; `shopt -s inherit_errexit` restores the POSIX behaviour dash has.
   **TLS verifies certificates by default**; `HIBR_TLS_INSECURE=1` to disable.
   **Options live in one namespace**: `set -o` and `shopt` reach the same
   table, extended patterns need no switch, and an option that cannot move
   says so rather than appearing to succeed — see `docs/adr/0017`.
   **Privilege only ever goes one way**: `drop` gives up root irreversibly,
   hibr is never setuid, and root loads modules only from `HIBR_MODDIR` — see
   `docs/adr/0016`.
10. **`args` exits the script only at top level**; inside functions or `try` it
    returns 2.
11. **A bare apostrophe in a `${...}` default/alternate/pattern's own text is
    just a character, not a quote**, even inside an enclosing `"..."` where
    that is already true for everything else. Real bash fails to parse
    `echo "${FOO:-the machine's zone}"` too (confirmed against bash itself,
    not assumed) — only dash gets it right — so accepting it costs nothing:
    no script that runs in bash could have relied on the broken form. See
    `tests/195-brace-apostrophe.t`.
12. **A script runs as it is read, and `checkfirst` is the opt-in to parse it
    whole first** (on in agent mode); bash has no such option -- see
    `docs/adr/0026`.
13. **`--plan` is a dry run bash does not have**: the script's own logic
    runs, every write, connection and program not known to only read is
    refused and recorded, and a refused program fails -- see
    `docs/adr/0027`.

## Faults already met

`docs/traps/` holds about 400 of them by subject: the shell, modules,
terminals, pictures, held sessions, the desktop, applications, packages and
tests, and what was measured. **Search it for the word you are working on
before you change anything**, and read what you find:

    hibr -c 'need lines; lines grep -C 4 dt_want docs/traps'

The ones met most often:

- **Quote every literal subscript**: `${DT[$id]["row"]}`. Unquoted it is
  arithmetic, and a variable of that name answers instead.
- **`local a=$1 b=${M[$a]}` can't see `a`.** Two lines, or named parameters.
- **A strict file does not split**: `for x in $list` is one round.
- **`need` loads the installed module**, not this build's, unless
  `HIBR_MODPATH=$PWD/build/mods`.
- **`xm` does not clear** what it returns.
- **Every blocking call is written in a loop**: a signal ends it early.
- **Before gating a drawing, look for what asks for the next frame inside
  it.**
- **A window's content goes through its own pane**, never at absolute screen
  positions.
- **A check that fails one time in ten is a fault, not bad luck**: run it in
  a loop and count.
- **Wait for the thing, never for a time.**

A new one goes into its subject's file, not here.

## Testing discipline

- A test with a `.expected` file is recorded: its first line is the exit
  status, then what was printed, because the behaviour is ours. Every other
  is compared with bash. Record again only after reading the difference.
- A test must fail without its change. See it fail against the release before.
- Every FAIL of a run is accounted for by name, and rerun alone before it is
  called the machine's fault.
- The tree and `build/` are left alone while a run goes on: it reads both.
- The rest is in `docs/traps/tests.md` and `tests/README.md`.

## Owner's preferences for the work

- Ask before implementing when requirements are ambiguous, and offer choices.
- Show complete code, not fragments.
- Be honest about limitations and bugs; state costs of design choices plainly.
- For **the shell**, prioritise in order: resident memory, startup time, loop
  throughput, fork/exec overhead.
- For **the desktop**, the order is the other way about: speed first, then
  CPU, then resident memory -- and the bar for CPU is about **1% of a core
  with terminals and programs actually running**, not three to five. A frame
  budget follows from it: 1% at fourteen frames a second is 0.7 ms a frame,
  which is what decides whether a design is good enough before it is built.
  Spending a few hundred kB of pane buffers to take milliseconds off a frame
  is the right trade here; the cost still gets named in the same sentence as
  the saving. These two lists are different products and neither replaces
  the other.
