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

## Traps already found — don't reintroduce them

- **Flush stdio around every fork and redirection** (`fflush(0)`), or buffered
  output is duplicated or reordered across processes.
- **`&` must wrap only the last and-or list**, not the accumulated sequence.
- **`$$` is captured at startup**, not `getpid()` at expansion time.
- **`R_DUP` with a `{name}` variable** must act on the fd in the variable.
- **Redirection failure on the exec-in-place path** must `_exit`, not exec.
- **`xm` does not zero, so every record it returns must be.** `var` and `ent`
  crash outright on an uninitialised map pointer, which is how this was first
  found; a plain struct fails quietly instead. The pty module set five of its
  eight fields and inherited `done` and `st` from the freed record malloc
  handed back, so every child reported the *previous* child's exit status and
  looked plausible doing it. `memset(p, 0, sizeof *p)` after every `xm` of a
  record.
- **Bound recursion**: parser `HIBR_DEPTH`, arithmetic `HIBR_AXDEPTH`, `[[ ]]`
  grouping. Deep input must produce an error, never a stack overflow.
- **Arithmetic overflow** is done in unsigned and cast back; `INT64_MIN / -1`
  is special-cased. Keep the evaluator clean under UBSan.
- **`printf` widths** must size the buffer (`%02000d` overflowed once).
- **tcc cannot parse glibc `regex.h`** — use `include/re.h`. And since
  `re.h` declares the C library's types by hand, it has to declare *each*
  library's: `regoff_t` is an `int` on glibc and 64 bits on macOS, and
  declaring glibc's everywhere made every regex capture on a Mac overrun its
  array -- `match` hung and `rsub` crashed, and the desktop froze on closing
  any window, since a pressed close button's colour goes through `match`.
  `src/recheck.c` asserts `re.h` against the real `<regex.h>` wherever the
  compiler can read it (not tcc), so a wrong width fails the build.
- **Builtins parsing their own flags must stop at the first non-flag**, so a
  subject like `-rw-r--r--` isn't mistaken for an option.
- **The prompt hook must save and restore shell state.** `pr_hook` runs a
  command between two user commands, so `st`, `stop`, `intry`, `bind`, `xerr`,
  `brk`, `cont` and `ret` are all saved and put back; otherwise a `fail` in a
  prompt function silently swallows the next command. It sets `bind` only for
  builtins, never for functions, matching `ex_cmd`.
- **The hook's result is final text.** It never goes back through `pr_esc` or
  `xone`, or a `$` in a branch name would be expanded.
- **`ed_pos` counts prompt rows**, so anything that can put a newline or an
  escape sequence in a prompt has to be accounted for there.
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
- **Object names are not verified.** Nothing recomputes the SHA-1 of what it
  reads, the same as git on a normal read; a damaged object is caught by
  inflate failing or by a header that does not parse.
- **Mode changes are compared separately from content.** A `chmod -x` leaves
  the blob identical, so checking the hash alone reports the file as clean.
- **The racy-index rule is git's**: an entry is suspect only when the index is
  older than the file, or the same second with `index nsec <= file nsec`. A
  looser rule rehashes the whole tree on every prompt.
- **Every expanded field leaves `expand.c` through `xout`/`xoutq`**, so the
  field vector and its parallel quote-mask vector cannot drift apart. A desync
  would hand a builtin the mask of a different argument and make `unset` delete
  the wrong key. `xargv` compares the two lengths and drops the mask rather
  than trust it; glob results are padded with unquoted entries by `xpad`.
- **One helper splits `name[sub]…`**, `bi_keys`, and everything that takes a
  subscripted name goes through it: `unset`, `read`, `[[ -v ]]` and the
  assignment path. It honours a quoted subscript and a negative one, and it
  leaves the name truncated at the bracket for the caller to restore. A builtin
  that wants the quoting of its own arguments must also have bit 1 in
  `bi_argk`, or it silently gets none -- which is what made `read h["a-b"]` write to key 0
  after the parsing was already right.
- **`al_quote` reproduces the caller's quoting rather than inventing its own.**
  An alias re-emits arguments that have already been expanded and are then
  re-lexed, so what it writes decides what the new mask says. Given the old
  argument's mask it wraps the runs that were quoted in `'…'` and escapes the
  rest per character, which reproduces the same mask — so `u h["a-b"]` still
  reaches the literal key and `u a[i]` still resolves `i`. Wrapping everything
  in quotes breaks the second; escaping everything breaks the first. With no
  mask it falls back to escaping, and an argument that is empty or holds a
  newline is quoted whole, since `\<newline>` is a line continuation.
  `xargv` builds the mask for a command whose first word names an alias, as
  well as one `bi_argk` marks with bit 1.
- **Argument masks are gated on the command name.** `xargv` builds them only
  when the first expanded word names a builtin `bi_argk` marks with bit 1,
  so an ordinary
  command pays one `strcmp` and nothing else — building them unconditionally
  cost 7% on tight loops. A builtin that grows an interest in its arguments'
  quoting has to be added to that list, and `command` must keep forwarding
  `sh.amask + 1` with its shifted `argv`.
- **An unquoted subscript is looked up as a variable first.** The rule is
  "bare name = its value if numeric, else literal", so `${TRACE[0][hops]}`
  reads the *variable* `hops` when one exists and is numeric: a script with its
  own `hops=20` silently addresses key 20 and gets nothing, and `DT[$id][row]`
  in the window manager addressed key 6 because `local row=$3` is the obvious
  name for a mouse row. Quote every literal subscript —
  `${TRACE[0]["hops"]}`, `${DT[$id]["row"]}` — which is what ADR 0006 says and
  what this has now cost an hour and then an afternoon to rediscover.
- **`rsub` replaces one match unless given `-g`.** A hostname cleaned with an
  ungreedy `rsub` keeps most of its dots, and the leftover text then reaches an
  arithmetic subscript and errors there, several steps from the cause.
- **Leading zeros are octal in arithmetic.** tzdata writes longitudes as `074`,
  which evaluates to 60 rather than 74 and puts a place fourteen degrees out.
  Strip them before the arithmetic sees them; bash does the same thing.
- **A map drawn by eye is wrong.** The world map in `examples/traceroute.hibr`
  scored 46% when hand-drawn — over half of real places fell in the sea. It is
  now written as longitude ranges per latitude band, which can be checked
  against an atlas, and scored against every coordinate in `zone1970.tab`. Do
  not adjust it by eye; re-score it.
- **A tool that writes to standard output must be plain in a pipe.** The cat
  module decides everything on `isatty(1)`: in a pipe it is byte-identical to
  `/bin/cat`, including `-n` and `-A`, which must produce GNU's bytes and not a
  nicer version of them. `tests/650-cat.t` compares against `/bin/cat` itself
  rather than against bash, because bash's `cat` *is* `/bin/cat`. The fast path
  (`ct_raw`) never looks at a byte, which is why 100 MB costs 15 ms against
  `/bin/cat`'s 14; anything that inspects content has to stay off it.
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
- **A descriptor lives inside the object, so read it before dlclose.**
  `mod drop all` logged `m->m->nm` after unmapping the module and segfaulted.
  Take a copy of anything needed from the descriptor first.
- **And the record can outlive the object the same way: a list entry is
  taken out by identity, never by position.** `m_load` adds the record,
  calls the init, and on failure did `s->mods.n--` -- which names its own
  record only while nothing was added in between, and **an init that calls
  `hibr_require` adds one**: hold's asks for `pty` and then `terminal`, so
  with pty present and term missing the list is `[... hold, pty]` by the
  time the init fails. The `n--` dropped *pty's* record, hold's stayed, and
  it was then freed with its object unmapped -- so every later walk of
  `s->mods` dereferenced it, `m_need`'s own tail walk first (Gitea #201,
  0.99.164). `mod load hold` from a directory holding `hold.so` and
  `pty.so` and no `term.so` was a SIGSEGV, three runs of three. The
  swap-with-last `m_drop` and `hibr_unprovide` already use is the shape;
  anything that undoes a `v_add` after running somebody else's code wants
  it. The module the failing init loaded stays loaded, deliberately: it
  initialised fine and is nobody else's to unload.
- **A script says what it needs; a module says what it offers.** `need <name>`
  is `hibr_require` with a status instead of a pointer, so a script can reach
  the autoloader too. It does not check the version -- present is enough, and
  asking `m_offered` for version 0 makes it complain about a mismatch nobody
  asked about. One registry resolves both directions.
- **A module declares the interface it offers, so it can be found unloaded.**
  `hibr_require` walks the module path when nothing has offered what was asked
  for, reads each descriptor's `prov` without calling its init, and loads the
  first match. That is what lets a tool ask for `"display"` and never mention
  `console`. A module that registers an interface in its init must also name it
  in `HIBR_MODULE_P`, or nothing will find it before it is loaded.
- **tcc accepts a newline inside a string literal; gcc does not.** A generated
  edit put one there and `make` was clean, because tcc is the default. Anything
  editing source mechanically wants a `gcc -fsyntax-only` pass as well, which
  is cheap and catches what tcc waves through.
- **A sanitizer run can hang and spin.** One was found at 100% of a core after
  21 hours -- a `tests/120-bg-order.t` under ASan from the previous day. It
  does not reproduce, so it is intermittent rather than fixed. After sanitizer
  work: `ps -eo pid,etime,pcpu,comm | grep hibr`.
- **A live display cannot be sampled mid-frame.** `tests/mon.py` reads the
  process table from a *paused* monitor, because a running one redraws during
  the capture and only changed cells are sent -- so the reconstruction can hold
  one row from before a re-sort and the next from after it. That reads as an
  ordering bug and is not one. It passed alone and failed once after the other
  suites, which is how a flake announces itself.
- **`/proc/[pid]/stat` field three is a letter.** A loop that skips fields by
  reading numbers never passes the process state, and every field after it
  reads zero -- which looks like an idle machine rather than a parsing bug. The
  command name is in brackets and may contain brackets, so it is found from the
  *last* `)` in the line.
- **A string index matches a prefix.** `index("### A vi")` found
  "### A visual traceroute" and an edit anchored on it silently removed three
  sections of `docs/backlog.md`. Anchor on a whole line, and check the section
  count before and after.
- **Modules reach each other through the registry, not the linker.** `m_open`
  uses `RTLD_LOCAL` on purpose, so a symbol in one module is invisible to the
  rest. `hibr_provide(s, nm, ver, table)` in a provider's init and
  `hibr_require(s, nm, ver)` in a user's is the way across; the version must
  match exactly, and the provider must `hibr_unprovide` in its finaliser or a
  dropped module leaves its users holding a table in an unloaded object.
  `most` uses the console this way, and asks for `"display"` rather than for a
  backend. Do not switch to `RTLD_GLOBAL` to avoid it —
  that makes every module's symbols collide with every other's, which is the
  `m_drop` trap generalised.
- **A round of probes must be spaced, and collected between the spaces.**
  Sending every hop limit at once is what makes a live traceroute fast enough
  to watch, but routers rate limit their ICMP and the queueing lands in the
  timings -- the same hop reads 35 ms probed singly and 520 ms in a burst. So
  the sends are spaced, *and* replies are picked up between them: timing a
  reply when the round ends rather than when it arrives charges the wait for
  later hops to the earlier ones, and a LAN gateway reads 200 ms. Either half
  alone is wrong, and each looks plausible on its own.
- **Visual mode takes in the character under the cursor.** vi's `v` is
  inclusive and a naive start-to-cursor range is one character short, which
  looks right on a long selection and wrong on a short one. `V` is whole lines
  and does not need it.
- **A damage-based renderer cannot be tested by grepping its output.** The
  display sends only the cells that changed, so the byte stream holds
  `78-200/200` where the display reads `178-200/200`. `tests/most.py`
  reassembles the screen from the escapes and asserts on that; four checks
  looked like real failures until it did.
- **Shadow a command only when the replacement is complete, or being wrong is
  harmless.** The cat shadows `cat` on purpose: it is byte-identical in a pipe,
  so nothing can tell. The editor does not shadow `vi`, because it has no
  counts, no `.`, no registers and no marks, and somebody reaching for `vi` out
  of habit would find a different editor holding their file. It is `hvi`.
- **A module's builtins become commands, so its name shadows one.** The
  display module was called `screen` and `mod load screen` made
  `/usr/bin/screen` unreachable. For the cat that shadowing is the point; here
  it was not. Check a new module's name against `command -v` before choosing
  it. The module is `console` because it is a text display, and what it
  registers is `"display"` — the interface, not the backend — so a framebuffer
  or other backend could replace it without `most` or the vi changing.
- **The `sc_` prefix is `net.c`'s.** The display module is `cn_` now and was
  `scr_` before that, because
  `src/net.c` already exports `sc_find` and `sc_fini` for schemes — and
  `sc_fini(sh *)` is exactly the signature a module finaliser has, so a screen
  module calling its own `sc_fini` would have been silently bound to the
  shell's scheme cleanup. Nothing would crash; the terminal would simply never
  be put back. This is the `m_drop` trap below, found a second time, which is
  why the check belongs in the build habit and not in memory.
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
- **A module must not name a function the shell already exports — and the
  shell must not grow a name a module already has.** The shell is linked
  `-rdynamic`, so a module's own global symbol is preempted by the shell's of
  the same name: `sys.c` defining `m_drop` silently bound to `mod.c`'s
  `m_drop(sh *, const char *)` and crashed on the first call with a signature
  mismatch. The `m_` prefix is `mod.c`'s, so modules use their own — `sy_`,
  `pr_`. **It bites the other way round just as hard, and that is the way it
  is easy to walk into:** a module's builtin handler is `m_<builtin>` by
  convention, so `mod.c` gaining `int m_ldmode` was fine and gaining
  `int m_md` -- for the autoload mode, 0.99.112 -- was not: `m_md` is the md
  module's own handler, the shell's *variable* preempted it, and calling it
  jumped to a data address. **678 sanitizer reports, every one a SEGV "in
  m_md"**, with `955-md`, `885-plan` and four of Write's own checks failing
  beside them -- which reads as the md module being broken. So a new
  non-static name in `src/` must not look like `m_<short word>`, `cn_<short
  word>` or any other module's own handler shape; `m_ldmode`, `m_ldwhen` and
  `m_ldauto` are what those three became. `tests/999-symbols.t` is the check
  rather than the habit now, in both directions, and it fails against exactly
  that collision:
  `nm -D build/mods/x.so | awk '$2=="T"{print $3}' | sort -u |
  comm -12 - <(nm -D build/hibr | awk '$2=="T"{print $3}' | sort -u)`
- **`declare` speaks the shell's own type names.** `declare -i` is bash's, and
  coerces: garbage becomes 0. `declare int x` is ours, and validates with the
  same `ty_ok` that checks typed function parameters, so a bad value fails
  loudly and stops. Do not make the typed form evaluate arithmetic first --
  that was tried, and `n=abc` quietly became 0 again, which is the behaviour
  the typed form exists to avoid.
- **An indirect expansion carries its modifier in a flag bit.** `${!ref:-d}`
  needs both the indirection and the `:-`, and `part` is public, so `V_INDF`
  (0x100) is ORed into `p->op` rather than a field being added to the struct.
  Anything comparing `p->op` for equality must therefore not expect to see a
  flagged op, and `xvar2` is given a copy with the bit stripped.
- **A forked child forgets the inherited exit trap.** `tr_fork` clears slot 0
  the moment a subshell, command substitution, background job or pipeline
  element starts, and `tr_exit` runs before each `_exit`. Without the clear the
  inherited trap fires once per child as well as in the parent; without the
  `tr_exit` a trap set inside the subshell never fires at all. Both halves are
  needed, and `tests/470-bash-gaps.t` checks each of the five paths in both
  directions. The exec-in-place path deliberately does neither, as exec
  replaces the process.
- **An assignment prefix must override, not accompany.** `v_envp` used to append
  `TZ=UTC` after the exported `TZ`, and the child took the first of the two, so
  `VAR=x cmd` silently did nothing when `VAR` was already exported. Exported
  variables also reach the process with `setenv`, or an in-process builtin --
  and any module -- cannot see `TZ` or `LC_*` at all.
- **`noclobber` only guards regular files.** bash lets `>` truncate a device,
  so `2>/dev/null` has to keep working under `set -o noclobber`; guarding
  everything made a recorded test capture the wrong behaviour for a while.
- **Do not replace a libc string or number function with C.** glibc's `strtol`,
  `strchr` and `strcmp` are hand-written assembly; the same logic compiled by
  tcc loses to them. A careful `strtol` replacement, verified against libc on
  116 inputs, made the benchmark loop **4.5% slower** and was thrown away. Cut
  the number of calls instead of trying to beat the call.
- **The expansion arena keeps a few released blocks.** `ar_rel` used to `free`
  every block past the mark, so once the base block filled, every command
  malloced a block and freed it again -- three of each per loop iteration.
  `ar_drop` now keeps up to `HIBR_ARKEEP` blocks of the standard size for the
  next command and frees anything larger, which costs about 36 kB of resident
  memory and bought 5%. `ar_free` and `ar_reset` must both drain that list.
- **Three fast paths carry the loop, and all must stay honest.** `xargv` skips
  brace expansion, `xwm`, splitting and globbing for a word that is one
  unquoted run of text with no byte in `w_meta`. `xwm` skips building the
  string and mask pair twice over: for a bare `$name` with no operator,
  subscript or quote -- whose value must have no `w_meta` byte, unless the
  caller wants a single word, where nothing splits or globs anyway -- and for
  a `HIBR_XPAT` word that is one unquoted run of text, since the escaping pass
  only ever escapes quoted bytes and there are none. All three bail out to the
  slow path on anything else, all are off under `set -u`, and together they are
  most of a 30% gain on a `while` loop and 10% on `case`. Anything added to
  expansion has to be reachable from the slow path, or a fast path has to learn
  to refuse it.
- **`IFS` is cached on `sh` and invalidated by hand.** Four of every six
  variable lookups in a tight loop were asking for it -- from `xargv`, from
  both expansion fast paths and from `xsplit`. `sh_ifs` answers from `ifsc`
  and anything that sets or removes a variable named `IFS` must clear
  `ifsok`, including `v_del`, or splitting silently uses a stale separator.
- **A command with no command word takes its substitution's status.** `V=$(cmd)`
  reports `cmd`'s status, not 0, which is what makes `V=`getopt -T`; test $? -eq
  4` work -- the idiom fakeroot and half of `/usr/bin` use to detect GNU getopt.
  `xcap` counts substitutions in `sh.ncap` and `ex_cmd` compares it across the
  whole expansion, because "the last substitution performed" has to include the
  ones in a word that expanded to nothing. A command word means the command's
  status instead, so `local x=$(cmd)` still masks it exactly as in bash.
- **An explicit `exit` is not an errexit failure.** `ex_chk` checks `s->quit`
  along with `s->stop`, or a `$(exit 1)` child under `set -e` prints a
  diagnostic for a status its own script asked for.
- **`getopts` keeps a position inside the argument**, in `sh.optpos`, reset when
  `OPTIND` is assigned from outside -- the only signal a script gives that it is
  restarting. Without it `-abc` is one option and `-c5` takes the next word.
- **`read -n` and `read -N` differ in three ways, not one, and the third is
  the one nobody expects.** `-n k` stops at k characters **or the
  delimiter, whichever comes first**; `-N k` takes exactly k, keeps a
  delimiter among them, **and splits nothing** -- `read -N 5 a b <<< "x y
  z"` puts the whole of `x y z` in `a`, blanks and all, leaves `b` empty,
  and gives an array one element. hibr read k bytes regardless and had no
  `-N` at all until 0.99.144 (Gitea #107), so `read -n 10` on a two-character
  line took the rest of the file with it and the next `read` got nothing.
  `bi_rddelim` carries an `exact` flag beside the count and **both** of its
  branches ask that rather than the count -- the block read for a seekable
  descriptor and the byte-at-a-time one for a pipe, which cannot be seeked
  back and so must not over-read in the first place.
  The sweep against bash found two more in the same family, which is the
  argument for doing it every time: **a count of `0` is not the same as no
  count** (it reads nothing, takes not a byte, and succeeds, where `want =
  0` was how "no count" was spelled inside), and **a count that is not a
  number was silently 0** rather than bash's `invalid number` and status 1.
  After the first fix the second would have read nothing and succeeded,
  which is the shape to watch for: a fix that turns a wrong answer into a
  plausible one.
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
- **`test` special-cases one to four arguments before the grammar**, because
  that is what makes `[ x = -a ]` a comparison and `[ -n -a ]` a unary test
  rather than parse errors. Do not "simplify" it into the general grammar. And
  do not ask `t_isbin` before calling `t_two` -- `t_two` already declines a
  word that is not an operator, and asking twice cost 3.6% on the loop.
- **`qsort` is not given a NULL base.** An empty directory leaves `vec.p` NULL,
  and glibc declares the argument non-null, which UBSan reports.
- **Declaration builtins take assignments, not words.** `local`, `declare`,
  `typeset`, `export` and `readonly` are ordinary builtins, so their arguments
  went through splitting and globbing like anyone else's, and `local t=$2` with
  a space in `$2` quietly produced an empty `t`. bash treats a `name=`, `name[i]=`
  or `name+=` word on those commands as an assignment: expanded, never split,
  never globbed. `w_assign` tests the *unexpanded* word's leading literal, so
  `local $x` still splits — only a literal `name=` prefix counts.
- **The command-name check in `xargv` is one call, not several.** `bi_argk`
  returns a bitmask for both questions xargv asks about a command name — does
  it read its arguments' quote mask, does it take assignments — and switches on
  the first character before any `strcmp`. Two separate functions with five
  `strcmp`s each cost 1.1% on a loop that never calls either. Anything else
  that wants to know something about the command name belongs in that bitmask,
  not in a new call.
- **`sh -c cmd name args...` names `$0` with the first operand**, not with the
  shell. hibr used to make it `$1`, so every argument was off by one and `$#`
  one too many. bash and dash agree with each other here; hibr was alone.
- **Arithmetic gets its quoted keys back, and only those.** `$(( ))` and
  `(( ))` expand their text with quote removal, which used to make
  `$(( DT[$id]["col"] ))` look up `col` *evaluated*. Since 0.67 `ax_text`
  expands such text with its quote mask and `ax_requote` puts each quoted
  run inside a `[...]` back in quotes, the form `ax_unq` already reads for
  `let`. Quotes outside a subscript are still removed, as in bash. Whether a
  part needs this is decided once, on first use, and kept in the part's
  `op` (`AX_PLAIN`, `AX_QKEY`): checking the text on every evaluation cost
  0.33% on an arithmetic loop, the cached check 0.14%, and the quoted path
  lives in its own function so the common one stays as small as it was.
- **A variable's value is itself an expression.** `x="3 * (4 + 5)"; echo $((x))`
  is 27 in bash and was 3 here, because `ax_get` took `strtol` of the first
  token. `ax_val` re-reads anything that is not a clean integer as an
  expression, bounded by `HIBR_AXDEPTH` so `a=a` errors rather than
  overflowing the stack. This is the mechanism every shell calculator is built
  on, so it was not optional.
- **A plain name must not reach the vec pool.** `ax_get` began calling
  `vb_get`/`vb_put` around the subscript split for *every* arithmetic variable
  read, subscripted or not, and that alone cost 2% on an arithmetic loop. The
  `strchr(nm, '[')` is the gate, and it belongs in the caller, before the
  pool is touched.
- **Arithmetic reaches subscripts through `bi_keys`, like everything else.**
  `ax_name` swallows the whole `name[i][j]` chain into the name, and `ax_get`
  and `ax_set` split it with the same helper `unset` and `read` use. That is
  what made `$(( a[i] + 1 ))` reach a nested map and `(( a[0] = 42 ))` work at
  all — bash has both and hibr had neither. Do not add a second splitter.
- **`:=` binds for a builtin, not for a function.** A helper that ends in
  `str repeat "$2" "$1"` and is called as `x := helper ...` prints to the
  screen, because the bind was set for `helper`, which is a function, and
  not for the builtin inside it -- and the builtin's result, left in the
  slot, is then bound anyway: so `x` gets the value **and** the screen
  gets it too. That second channel nobody declared is gone: since 0.99.370
  a function that never calls `ret` binds empty, as a program that prints
  nothing does, and one whose last command had left something is named
  once on standard error, since that is a script written for the old rule
  (0.99.368 named them and still bound the leftover). End such a function with `ret VALUE`, or `ret -k` to pass
  on what its last command left -- a map included, which `ret VALUE` cannot
  carry. `ex_retd` is set by `ret` alone, never by `return`, which shares
  `s->ret` with it, and is saved and restored around each call so a
  callee's `ret` does not count for its caller. Mail's `ml_draftfold`
  answered with `printf` and so drew its folder name under the desktop on
  every draft saved; the census found it.
- **`pkill -f` matches the command running it.** The testing rules say this
  about the harness; it is just as true of a shell command. `pkill -9 -f
  "desktop.py"` inside a command whose own line contains `desktop.py` kills
  itself, and the result is an empty output and a status of 1 that looks like
  the test failing. Kill by pid, or match something the killer does not
  contain.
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
- **Before trying anything by hand that uses `need`, point it at this
  build**: `HIBR_MODPATH=$PWD/build/mods`. The tests `mod load` the module out
  of `build/mods`, but `need` autoloads from the module path, which is the
  *installed* copy in `/usr/lib/hibr` -- so a green test suite and a broken
  run by hand mean the installed module is yesterday's. The installed one
  changes with a release and in no other way: a version tag, which the
  packager (`itdlabs/hibr-distributor`) builds, tries, signs and publishes,
  and then `sudo apt-get update && sudo apt-get install -y hibr`. Nothing is
  published by hand. `deploy.sh` would put a second copy in `/usr/local`,
  which comes first on `PATH` and shadows the package.
- **A module is built with `-fPIC`.** tcc does not need it; gcc refuses to
  link a shared object without it ("relocation against `hibr_lv` in
  read-only section"), so `make CC=gcc` built the shell and no modules, and
  every suite that loads one hung or failed.
- **There is one pty harness, `tests/screen.py`.** There used to be six
  `run()`s and five terminal models across the full-screen suites, differing
  only in timings, so a fix to one fixed one. Anything a new suite needs goes
  into `screen.py`; do not start a seventh copy, and do not write a throwaway
  renderer either — `python3 tests/screen.py <args>` runs hibr and prints the
  screen. Its `tree()` is deliberately not called `path`, which would be
  shadowed by the parameter of that name in half the suites and fail as
  "'str' object is not callable" a long way from the cause.
- **A mouse report has four fields or five.** `press`, `release` and `drag`
  carry a button — `mouse press left 6 20` — and the wheel does not:
  `mouse wheelup 6 12`. Reading the position from a fixed argument works for
  one shape and silently reads the wrong field for the other, which is why the
  wheel did nothing at all. The action may also carry a modifier
  (`ctrl-press`), stripped with `${act##*-}`. One place parses it.
- **An app is told a click in the coordinates it draws in.** Not in some
  separate body coordinate system offset by one: an app that draws its keypad
  at pane row 4 is told a click at pane row 4. Two systems is one too many,
  and both of the first two apps got the conversion wrong in opposite
  directions before this was fixed.
- **`local a=$1 b=${M[$a]...}` cannot see `a`.** `local`'s own arguments are
  all expanded before it runs, so the name being declared is not set yet --
  which bash does too, and which has now cost three separate afternoons in
  this desktop because a map lookup keyed on the id makes it silent rather
  than empty-looking. Declare the id, then read the map on the next line.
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
- **A list of shell tokens belongs in an array, not a string.** `CALC_KEYS`
  held the keypad as a string and `for k in $CALC_KEYS` globbed the `*` and
  the parentheses, so the calculator drew a directory listing where its
  operators should have been.
- **`:=` binds into a subscripted target too.** `m[$i]["k"] := f` works, and
  it has to: nested maps and result slots are both hibr's own, and a script
  that could not put a function's result in a map without a temporary
  variable was two features that did not compose. A plain name still binds
  straight from `n->s` with no expansion, because that is every `:=` in a
  tight loop; a subscripted one is kept as a word in `n->bw` and goes through
  `xone_q` and `bi_keys`, so a quoted key stays literal. That field is why
  the ABI went to 14.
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
- **Lengths and slices count characters.** `${#s}`, `${s:i:n}`, `str len`,
  `str slice` and `str index` all count characters; `str pad` and `str width`
  count *display columns*, because padding exists to line columns up and `漢`
  is one character in two of them. See `docs/adr/0021`. The byte-based version
  drew a box border nine characters long with half a character on the end.
  Anything new that measures text has to pick one of the two on purpose.
- **A pty's size goes on the master before the fork, never after it.**
  `tt_spawn` set it after, so a child that reached its own
  `ioctl(TIOCGWINSZ)` before the parent got to `tt_resize` read **0x0**,
  and `ed_cols()` answered its fallback of 80 -- the line editor's first
  prompt laid out for the wrong width, `select`'s display and `mod list`'s
  fitting with it (the console's own `cn_size` retries and heals, which is
  why only the other three showed it). It reaches every terminal window in
  the desktop and every held session, since `hold` spawns through the same
  `py_api`. Found by a **gate**, not by a person: `090-module` under
  `asan --quick`'s 32 suites read `36 columns: TOO WIDE 71`, where it
  passed 8 of 8 alone and 16 of 16 under six spinners -- the parent's path
  after a fork is a `free`, an `fcntl`, a `malloc` and a `v_add`, so it
  normally wins by milliseconds. **An 80 ms `usleep` in place of the
  scheduling is what made it certain** (71 columns, 3 of 3; 35 with the
  same delay once the order was fixed), which is this file's own rule about
  adding a knob rather than leaving a guard to luck -- and the knob was
  temporary, since the fix is an ordering and nothing is left to time
  (Gitea #203, 0.99.165).
- **A child needs a session and a controlling terminal, not just the fds.**
  Without `setsid` and `TIOCSCTTY` a shell started on a pty has no terminal,
  runs no line editor and calls itself non-interactive — which reads as the
  program being broken rather than the pty being half-made. And a master
  whose child has gone reads `EIO`, not zero; that is the one place a pty is
  not a pipe.
- **The shell must not reap children it did not start.** `waitpid(-1, …)`
  collects anything, and `jc_poll` then threw away the status of any pid it
  did not recognise — so every program the pty module ran reported exit 0,
  plausibly. Job control now waits on each job's own process group, and
  `jc_anyone` does the same for `wait` and `wait -n`. Whatever forked a child
  is the thing entitled to its status.
- **`console size` before `console open` reads the real terminal.** It used
  to answer a fabricated 24 rows beside a real `ed_cols()` width, so half the
  answer was true — which is worse than either, and hid a pty resize working
  correctly for most of an hour.
- **`unset 'm[$k]'` is bash's idiom and the wrong one here.** In hibr a quoted
  subscript is a literal key, so that removes a key named `$k`. Write
  `unset m["$k"]`: the variable is expanded and the key is still literal.
- **A function defined twice in a script silently replaces the first.** The
  desktop's drop handler was called `dt_drop`, which is also the function
  that draws the open menu, so every frame "drew the menu" by dropping
  whatever was being dragged. Nothing errors; it simply stops working.
  `tests/540-examples.t` now fails on any name defined twice in an example
  or an app.
- **An ignored signal survives `exec`.** The hold server ignores `SIGHUP`
  so a logout cannot end it, and every program it started inherited the
  ignore: a held shell behaved as if run under `nohup`, and `sleep`s outlived
  `hold kill`. The pty module's child now puts `SIGHUP`, `SIGTTIN` and
  `SIGTTOU` back to the default along with the rest.
- **A test of anything that saves must have somewhere of its own to save.**
  The desktop writes its settings on every change, so the panel tests were
  one run away from changing the owner's theme, and a test that changed it
  made the next test start from it. `tests/screen.py` gives each run its own
  `XDG_CONFIG_HOME` and `XDG_STATE_HOME`.
- **Do not write a wrapper through a path that may be a symlink.** A
  sanitizer wrapper written to a scratch `build/hibr` that was a symlink to
  the real one replaced the shell binary with a 65-byte script, and every
  suite run after that would have tested the sanitizer build. `rm` the path
  first, or give the wrapper a name of its own.
- **A terminal test must not end with `q`.** `tests/apps.py`'s `run()`
  finishes by sending `q`, which a focused terminal passes to its program
  -- and any key snaps a scrolled-back view to the live screen, so a
  scrollback test saw nothing scrolled. Pass `end=None`.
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
- **`/etc/passwd` is not the list of users, and a uid that is missing from it
  is the common case rather than the odd one** (Gitea #138, 0.99.139). Task
  Manager read that file directly to turn a uid into a name -- deliberate,
  and right for most of the answer, since it costs no fork where the rest of
  the Linux scan avoids one -- and so showed a bare number for anyone living
  in LDAP or any other NSS source. On the machine it was reported from that
  was **the owner's own account**, so every process they ran was labelled
  with a uid, and the release before had just sized the column neatly around
  it. The shape that survives: ask the cheap local source first, then the
  expensive one **once per distinct key**, and cache the failure too so an
  unresolvable key costs one fork rather than one per scan. macOS never had
  it, because `ps -axo user=` resolves through NSS already.
  And the check for it has to count the forks, not just the name: a version
  that forked per process per scan passes a name-only check perfectly. Count
  **per key** rather than in total -- something else on the machine asks
  `getent` for its own reasons, which turned up while verifying the checks
  against the old code, and a total would have flaked.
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
- **A rename overwrites the region argv lives in, so it comes after
  everything that reads argv.** `pt_rename` memsets from `av[0]` to the end
  of the environment block, which is where the script's name and every
  positional parameter still are -- so `sh_proctitle`, which wears
  `HIBR_PROCTITLE` for a shell a parent has named (Gitea #111), is called
  after `v_pos` and `s.arg0 = xs(av[i])` have copied them out, once per
  branch in `main`, and never beside `v_env` where it would read earlier
  and look tidier. It copies the value out first for the same reason, and
  deletes the variable as it uses it: left set, every program that shell
  starts would inherit the same name and four processes would again be
  called one thing.
- **A one-letter name in `tests/apps.py` can drag another section into a
  part.** `appslice` reads each statement's free names to decide which
  earlier statements a part needs, and a comprehension's own variable looks
  like a free name: a `for l in ...` in the terminal section pulled in the
  Shortcuts section's `l = ...` and with it a `len(ORDER)` that part never
  defines -- `NameError: name 'ORDER' is not defined`, in a check about
  process titles. Name a comprehension variable after its check.
- **A printable key arrives as itself.** `console key` reports space as
  `" "`, not `space`, and a letter as the letter; only keys with no glyph
  have names. Both games shipped matching `space` and did nothing on it.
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
- **`ob_hex` does not check what follows the digits**, because in `packed-refs`
  an object name is followed by a space. Callers check the length.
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
- **`?=` in a Makefile cannot override a built-in variable's default.**
  `CC`, `CFLAGS` and the rest already have a value from make's own implicit
  rules before the makefile is even read, so `CC ?= tcc` sees `CC` as
  already set (to make's own `cc`) and never fires -- silently building
  with `cc` everywhere, which happened to look like nothing was wrong until
  a platform where `cc` and `tcc` disagree. `$(origin CC)` tells the
  difference: `default` means nobody set it, and only then should a
  platform-specific fallback replace it, so an explicit `make CC=...` or
  `CC=...` in the environment still wins.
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
- **`:=` took nothing from a program on the PATH until 0.99.89, and said it
  had succeeded.** It bound a *builtin's* own result, silently -- `uname`,
  `hostname`, `top`, `sysctl`, `ps`, `grep` are none of them builtins, so
  `x := uname` left `x` empty, with status 0, while `uname` printed straight
  to the real terminal, underneath the console module's own cell-based
  drawing, wherever the cursor happened to be. That is what "the About window
  is writing outside its own box" turned out to be. Worse, the captured
  variable being silently always empty meant a platform check
  (`[ "$AB_OS" = Linux ]`) never actually matched on a real Linux machine
  either, so About and Task Manager ran their macOS branch there throughout --
  which is why the meters never updated, since `top`/`vm_stat` do not exist to
  fork. Fixed input standing in for a real command's output is not the same as
  running the real thing: that was checked carefully against fixture strings
  and still shipped broken, and was only caught once it ran inside the desktop
  through a pty and got watched draw, rather than read from a saved dump.
  Since 0.99.89 (ADR 0038, Gitea #122) `:=` **captures a program's standard
  output**, trailing newlines removed, the way `$( )` does -- one rule for all
  three kinds of command. What is unchanged, and is the remaining thing to know:
  a **function** still fills the slot only by calling `ret`, because capturing
  its output would mean forking for an in-process call, which is the cost the
  slot exists to avoid; and a `:=` in a **pipeline stage** or on a **background
  job** still binds in a child that is about to go, so the parent's variable is
  untouched. Both are recorded in `tests/996-bind-program.t`, which was written
  *before* the change so the two of them were a guard rather than a hope. The
  documentation said all this for releases and the owner hit it anyway from a
  cold start, which is the argument this file should carry: **when a trap is
  rediscovered by someone who has read the file, the behaviour is what wants
  changing, not the paragraph.**
- **A `local` statement's own later words cannot see its own earlier ones.**
  `local id=$1 b=${PZ[$id]["blank"]}` does not work -- `$id` in `b`'s value
  is expanded before `local` assigns anything, the same as real bash and
  dash, verified against both. It reads whatever `id` meant before this
  statement (usually empty, sometimes some enclosing function's `id` by
  coincidence of both being named `id`, which is worse: five instances of
  this shipped looking correct in Puzzle and Note Pad, because every call
  site happened to pass a same-named local down, until one was tested from
  a context with no enclosing `id` at all and an empty subscript surfaced
  the whole thing as `hibr: arithmetic: syntax error near ''`, several
  calls away from any of the five actual causes. `local id=$1` on its own
  line, then a second `local` statement for anything that reads `$id`,
  always works, the same as `mines_draw`'s own two-statement locals
  already do it.
- **A percentage darken is theme-dependent, not one constant.** `console
  darken`'s default (55, a 45% cut) scales a colour's own RGB value down by
  that fraction, which is a small absolute change on an already-dark face
  and reads as a soft, barely-there shadow -- but the same 45% off a
  near-white face lands on a flat medium grey, a hard block rather than a
  shadow. It shipped tuned only by eye against midnight, the default theme,
  and looked wrong the first time anything was drawn over paper, the one
  light theme: what read as a shadow elsewhere read as broken alignment
  there, since its right-and-down offset (one row, two columns) is what a
  real shadow looks like once it stops blending in and starts looking like
  a second, misplaced box. `DT_SHADOW_PCT` is now part of the colour
  scheme (`colours/*.json`, its `shadow` key), beside its other colours, chosen for paper by rendering a few
  candidates and comparing them to how subtle midnight's own shadow reads,
  not by eye against paper alone. A theme added later needs its own
  considered value here, not a copy of 55 -- check it against a light face
  before assuming it looks fine.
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
- **A bounded re-lex starts its own quote state from zero, not from what
  called it.** `${VAR:-default text}`'s own default/alternate/pattern text
  is re-lexed as its own word (`lx_sub` calling `lx_word` on just that
  substring), and that inner call has never seen the enclosing `"..."` --
  its own `q` starts at 0 regardless, which is why a bare apostrophe in it
  was read as opening a real quote and the parse ran off the end hunting
  for a close that was never coming. The fix is not "start q as 1 when the
  outer context was quoted": that seed also reaches `lx_ch`'s own
  quote-marking of every character parsed afterward, which is what tells
  later code a glob character means a glob rather than literal text --
  seeding `q` from the outer context fixed the apostrophe and silently
  broke `${x%.tar.gz}`, `${x#*.}` and `${x/a/b}` for every value written
  inside a `"..."`, each one returning its input completely unchanged.
  The parameter that survives is narrower on purpose: it only silences the
  one `'` check, `q` itself still starts at 0, and it is passed only where
  a call already knows it is re-lexing text that began inside a quoted
  string -- never to `lx_word`'s two ordinary top-level callers, which do
  not exist inside anything.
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
- **`HIBR_HOLD` is inherited by everything a held terminal spawns, not
  just the program hold itself starts.** It is an ordinary environment
  variable, so a shell already attached to session `Default`, running
  `desktop --session work` from inside it, inherits `Default`'s own
  `HIBR_HOLD` -- and `dt_autohold` checking only "is it set" mistook that
  for "I am already the held program," silently starting `work` un-held:
  Detach stayed dimmed, and `--resume work` later said it was not
  running, which reads as the desktop being broken rather than as one
  variable meaning two different things. The check is the value's own
  basename against the session actually being started
  (`${HIBR_HOLD##*/} = $base`), not merely non-empty -- the re-exec'd
  program this same function's own `hold new` starts does have one
  naming `$base` correctly, so the guard still short-circuits there.
  Cost about an hour to trace: every live verification in this arc *also*
  ran from a shell already attached to a held session, so every one of
  them was silently testing the un-held fallback path instead of hold at
  all, and looked completely normal doing it -- a fully working desktop,
  just with `hold clients` finding nothing, which reads as a `hold`
  protocol bug long before it reads as an inherited environment variable.
  A test harness that holds must strip `HIBR_HOLD` before forking
  (`tests/screen.py`'s `Term` does); a script that holds must compare
  the basename, not just test for non-empty.
- **A script that restarts itself must restart under `"$HIBR"`, not `hibr`.**
  `dt_autohold` re-ran the desktop as `hold new … hibr "$0"`, which is
  whichever `hibr` `PATH` finds first -- the installed one, not the build
  under test. For as long as both could run the same file nobody noticed;
  the day `desktop.hibr` began asking for `BASH_SOURCE`, the installed 0.42
  read it as empty, looked for every part in the current directory, and the
  held session ended the moment it began. Every suite but the hold section
  was green, because only the re-exec ever left the binary the harness
  named. `$HIBR` is the running shell's own absolute path, set at startup
  from `/proc/self/exe` (`_NSGetExecutablePath` on macOS) -- *not* from
  `argv[0]` the way bash sets `$BASH`: the first version did that, and the
  harness execs `build/hibr` under the name `hibr`, so the PATH search found
  the installed shell again and the same 13 tests failed a second time.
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
- **A process substitution's child is only reaped if the first `WNOHANG`
  wait happens to catch it already dead, and the record was discarded
  either way.** `xpsub_done` closes the descriptor and calls
  `waitpid(pid, &w, WNOHANG)` for every `<(...)` a command used, but it
  used to `free` the tracking record regardless of what `waitpid`
  answered -- 0 ("still running") was treated the same as a real reap.
  For `while read; do ...; done < <(cmd)`, the loop's first ordinary
  command (the first `read`, going through `ex_cmd`'s own tail where this
  runs) reaches that point microseconds after the fork, almost always
  before `cmd` has even exited -- so the wait reliably returns 0, the pid
  is discarded anyway, and hibr simply stops knowing that child exists.
  When it does exit, moments later, nothing is left to reap it: a zombie
  per loop, forever, for as long as the shell itself runs. Confirmed with
  a hundred-iteration `while read x; do :; done < <(command echo hi)`
  loop: 97 zombies on the old code, 0 on the fixed one. The fix keeps an
  unresolved record in `s->psub` instead of discarding it -- `waitpid`
  returning 0 means "try again", not "done" -- so the very next simple
  command's own call to `xpsub_done`, whether or not it has a process
  substitution of its own, gets another chance, for as long as `s->psub.n`
  stays nonzero. Not desktop- or macOS-specific: any `<(...)` read inside
  a fast loop hits this on any platform; it surfaced first in Task
  Manager's own macOS `ps -axo` scan because that is the one place in this
  codebase the pattern was already in real use.
- **`deploy.sh`'s own install path is not the only install path.** Its
  `starter_rc` writes a default `~/.hibrc` (including, later, the
  `command_not_found` autoloader), but a plain `brew install hibr` never
  runs `deploy.sh` at all -- the Homebrew formula's own `install` is just
  `make && make install`. A whole release shipped an autoloader on by
  default for every install *except* the one this project's own owner
  actually uses, reported directly as "no `.hibrc` after a fresh install"
  and "`sysinfo` did not autoload" (the second being a symptom of the
  first: no `.hibrc` means no `command_not_found` function exists to
  autoload anything with). Anything `deploy.sh` writes as part of "a
  fresh install" needs a Homebrew `post_install` twin, or it only ever
  reaches someone running `deploy.sh` from a git clone.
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

- **Function lookup is on every command, so it is indexed.** `ex_cmd` asks
  `fn_find` before anything else, and a miss -- every builtin, every program
  -- used to compare the name against every function defined: with the
  desktop's 201 loaded, 11,600 instructions per command. From
  `HIBR_FNHASH` (16) functions on, `fn_hfind` uses an open-addressed index
  of `s->fns` keyed on `vh`, the variable table's hash; a new definition goes
  straight in, and `unset -f`, which swaps the last function into the hole,
  marks it stale for the next lookup to rebuild. Anything else that removes
  from or reorders `s->fns` must clear `fhok` too. The threshold check costs
  0.17% on a loop with no functions at all, measured against the same build
  without it; the desktop's loop runs 2.2 times faster.
- **The desktop declares its parameters, and that closes the `local` trap
  above.** Every function in `programs/desktop/` that takes arguments is
  `fn name(a, b = "", ...rest)` now, not `name() { local a=$1 ...`, so a
  parameter is bound before the body's first `local` runs and `local
  b=${M[$id]}` can see `id`. It is also cheaper -- binding is C, where the
  `local` line was an expansion and an assignment per word: 526M instructions
  against 711M for 20,000 calls of four arguments. The other half is
  stricter: a declared function *refuses* an argument it has no name for and
  one it is missing without a default, and the body never runs. So a
  callback declares the whole of what it is called with (`fn x_draw(id, h, w,
  row, col)`, the table in `programs/desktop/ARCHITECTURE.md`) even when it
  uses only `id`, and anything taking a list ends in `...rest`. The
  conversion was made from a census of every call's argument count across
  the suites, not from reading call sites, and a parameter the suites never
  showed being passed is optional (`= ""`). Since 0.55 the parameters every
  observed call passed an integer are typed `int`, or `int?` (ADR 0024) where
  empty is allowed; functions no suite calls stay untyped, since a type taken
  from observed calls says nothing about the unobserved ones.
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

- **RANDOM and SECONDS are computed, and an assignment must not store
  them.** `hibr_set` hands `RANDOM=n` and `SECONDS=n` to `v_dyn`, which
  seeds the generator or moves the count's start, as bash does. Stored as
  plain variables they shadowed the computed ones and read the same value
  for ever -- which is what made a seeded Minesweeper test impossible. The
  gate is the name's first letter (R, S or E), so an ordinary assignment
  pays one comparison.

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
- **A shell error in any session fails the suite.** `hibr: ...` ending in a
  newline is never drawn -- the console positions the cursor and never
  sends one -- so `Term.close` collects them and `report` adds a check. A
  test that provokes one on purpose says `expect(pattern)` beside it. The
  pattern refuses a `hibr: ` preceded by a path, since `session.hibr: ...`
  is a script's own message, not the shell's.
- **A running desktop's errors go to its log, not the screen.** `dt_open`
  sends stderr to `desktop.log` in the state folder so an error cannot
  scribble over the drawing -- which also meant the suites' check for shell
  errors, reading only the terminal, was blind to every error a desktop
  made. `Term.close` reads that session's `desktop.log` as well now, and the
  first run with it found a leaked global, three reserved keys that were
  never reserved, and a stream of `/proc/NNN/stat` noise. The same goes for a
  person: what went wrong in a desktop is in
  `~/.local/state/hibr/desktop.log`, not on the screen.
- **The suites test this build's modules, not the installed ones.** `need`
  searches `HIBR_MODPATH` and then the installed module directory, so a suite
  that relied on `need` silently tested yesterday's modules -- and failed
  outright the day the ABI moved and the installed ones were refused.
  `tests/screen.py` puts `build/mods` first in `HIBR_MODPATH` for everything a
  suite starts.
- **A key with a dash in it is arithmetic when unquoted.** `DT_KEYHELD[alt-c]`
  (a map since gone) was `alt` minus `c`, key 0, so the three alt keys the
  desktop kept were all stored as one entry named 0 and never refused -- and
  `DT_KEYHELD[$knorm]` with `ctrl-\` was a syntax error. Every subscript that
  is a name, a key or anything with a dash is quoted: `DT_KEYS["$an"]`,
  `["$knorm"]`. This is
  the unquoted-subscript trap above again, in a table whose keys are all
  dashed.
- **`local x` hides a name without creating it.** So "does this variable
  exist" is the wrong question for whether a function may assign it: under
  `strict vars` every `local m n a; ... m=1` in the desktop was first refused
  as creating a global. `asg_local` asks the scope frames instead -- this
  function's and every caller's -- whether the name was declared local there.
- **A redirection that fails is reported before a later `2>` exists.**
  `read x < /proc/$pid/stat 2> /dev/null` applies left to right, so the
  failing `<` prints its error before stderr is redirected -- bash does the
  same. Put the error redirection first: `read x 2> /dev/null < file`.
  **Found a second time where the error was the whole point of the
  command** (Gitea #207, 0.99.172): `lib/mailtest.hibr` captured a
  connect's reason as `err=$(exec {fd}<>"/dev/tcp/$host/$port" 2>&1 >&-)`,
  so the failing `{fd}<>` reported itself while stderr was still the real
  one -- `err` came back **empty**, the ladder's port rung read `fail` with
  nothing after it, and the message went past the script to whatever was
  reading its stderr. `err=$(exec 2>&1 >&- {fd}<>...)` is the order, and
  `>&-` has to stay *after* `2>&1` or there is no stdout left to dup from.
  The shape to watch for: a command substitution whose only purpose is to
  catch a diagnostic, with the thing that fails written first.
- **A job's standard error shares the file its output goes to, so a parser
  that filters on field count will read a shell error as a record.** The
  Control Panel's mail Test runs the ladder with `> file 2>&1` on purpose --
  a shell error there is often the answer -- and
  `hibr: connect 127.0.0.1:9: Connection refused` has four fields, so a
  filter of "at least three fields" accepted it: it was drawn as a rung
  called `hibr: connect`, wearing the dot that means a skip, and counted as
  neither passed nor failed (Gitea #207). Filter on what a record **is** --
  here, a first field of `in` or `out` -- and show the rest as what it is
  rather than dropping it, since it is the diagnosis often enough to be
  worth a row of its own.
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
- **A pty suite's count is counted, not assumed.** `report(N)` used to print
  N minus the failures, so a check never reached still read as a pass.
  `tests/screen.py` counts checks as they are made and fails a suite whose
  count is not its plan.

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
- **Random input finds what the suites were never asked.** The fuzzer's
  first run rebound a shortcut through the Keyboard pane and then pressed
  it; the detach key was not gated the way its dimmed menu item is. Keep
  its targets to what cannot touch the machine: Task Manager, Files,
  Terminal and Date & Time stay out until a sandbox makes them harmless.

- **An instruction count can move with no code change: `strcmp` is
  address-sensitive.** glibc's AVX2 `strcmp` takes different paths near a
  page boundary, so a rebuild that shifts where string literals land
  changes its count for the same calls. Adding one store to `ex()` measured
  +0.33% on a `while` loop that never reached it; every hibr function's
  count was identical, and all 860,000 extra instructions were in
  `__strcmp_avx2`. Diff per function (`callgrind_annotate`) before
  believing a total, and report the cost with `strcmp` taken out.
- **`$LINENO` has to be set by every node that expands a word, not only
  by simple commands.** Only `ex_cmd` set it, so `for x in $LINENO` and
  `[[ $LINENO == … ]]` read the previous command's line -- and the strict
  checks and the census probe named that line for anything they found in
  a loop header. Each compound case in `ex()` sets it on entry; a check on
  every node in `ex()`'s prologue cost 42 instructions per loop
  iteration, where one store in each compound case costs 6 per compound
  node.
- **`set -S` makes a pattern from a variable literal, not only a split.**
  `case $x in $p)`, `[[ $x == $p ]]` and `${x#$p}` all stop matching
  under strict expansion, as if `$p` were quoted. The census build's probe
  (`tests/census.py --expansion`) logs both kinds, each only where it can
  happen -- never for an assignment or a `case` word, which neither split
  nor glob.

- **An operator's word keeps its own quoting.** `${x:-word}`, `${x:+word}`
  and `${x:=word}` used to flatten `word` with `xone`, so its quotes were
  lost: `${x:-"a b"}` split, `${x:-"*"}` globbed, and under `-S` the whole
  word was protected, so `${hidden:+"$d"/.*}` listed a file named `.*`.
  `xarg` expands it with `xone_q` and puts each byte in with its own mask:
  what was written splits and globs, what was quoted does not, and what
  expanded inside it follows the mode. A quoted `"${x:-~}"` must not expand
  the tilde (`HIBR_XNOTIL`), and neither must arithmetic text.
- **Never change the AST to expand a word.** `xtilde` advanced the first
  part's text in place and `xwm` put it back afterwards -- and a `$(...)`
  in the same word forks in between, so the child runs with the part still
  advanced. Harmless while only a rare `~/$(cmd)` did it; when assignment
  words began doing it on every `local x=$(f ...)`, a recursive function
  lost the `n=` of its own `local n=$1` in the child. Expand a copy of the
  part (`first = *p`) instead.
- **A tilde in an assignment follows `=` and every `:`.** `x=~`,
  `PATH=~/bin:~/x`, `local l=~/l` and `export E=~/b` expand as in bash, by
  `HIBR_XASG` on assignment words and declaration arguments. hibr expanded
  none of them before 0.53, nor `case ~ in` nor `${x:-~}`: the single-word
  fast path in `xwm` returned before `xtilde` ran. bash also expands
  `echo a=~` -- a command argument that only looks like an assignment --
  and hibr still does not.
- **A strict file's functions pass back lists and pairs through globals, and
  each must be declared at file level.** `strict vars` refused `DTP_LAT`,
  `DTP_ROW`, `DTZ_HIT` and `FB_CRUMBS` the first time they were set, and
  each refusal stopped its path before the next name was reached, so the
  suites found them one round at a time. `tests/strictvars.py` finds them
  all by reading; declare the name just above the function that fills it.

- **A parameter's type is decided when the signature is parsed.** `p_param`
  turns `int?` into bits on the parameter node (`ty_code`: `TY_INT`,
  `TY_OPT`, ...) and `fn_bind` checks the value against them with
  `ty_fast`. Checking the type's *name* on every call, as `ty_ok` did, cost
  428 instructions per typed argument -- `strlen` and six comparisons to
  learn again what the parser already knew; now it is about 100, most of it
  the digits. `ty_ok` remains for `ret` and `declare`. Bit 0 of a parameter
  node's `f` is still "rest" (`TY_REST`); anything else reading it must mask.

- **An array declared `-A` takes every subscript literally.** bash reads an
  associative array's subscript as a key and an indexed array's as
  arithmetic; hibr's one kind of array read both as arithmetic, so
  `declare -A seen; seen[$line]=1` put any line with a dash, a plus or a
  space at key `0`. `A_ASSOC` on the variable now makes `xkey` leave the key
  alone, checked only where a key would otherwise change -- a lookup on
  every subscript cost 0.7% on a map loop, this costs 0.04%. The desktop's
  maps are all `declare -gA`, so the unquoted-subscript trap above no longer
  bites there; quote literal keys anyway, since an array without `-A` still
  follows the old rule.
- **An array element's key is read to its `]`, blanks and all.** The
  parser took compound-assignment elements from the ordinary lexer, which
  cuts at every blank, so `m=([c d]=2)` became `[c` and `d]=2`; and
  `ex_arrasg` split every element's expansion, so `a=([k]=$v)` with a
  spaced `$v` became two elements. `p_arrel` re-reads an element that
  opens with `[` from its start to the matching `]`, and a `[key]=value`
  element is expanded as an assignment -- never split, never globbed --
  while a plain element still splits, both as in bash.

- **An error must follow what was printed before it.** stdout is buffered
  when it is not a terminal and stderr is not, so `echo start; echo
  "$missing"` into one pipe printed the error first -- wrong for a person
  reading a log and wronger for a program parsing one. `lg` flushes stdout
  before it writes; it runs only when there is something to report. Eight
  recorded tests had captured the old order and were re-recorded, each
  byte-for-byte the same size: only where the lines fell had moved.
- **A syntax error is status 2, and an empty body is one.** `hibr_parse`
  returned nothing on an error, which a caller could not tell from an empty
  script, so a script with a syntax error exited 0. It sets `s->st = 2` now.
  And `p_list` accepted an empty list anywhere, so `if true; then fi`
  passed and `while true; do done` looped for ever; `p_body` is used
  wherever bash requires a list and names the token that came too soon,
  as bash does. Once an error is recorded, `perr` reports nothing more --
  or reaching the end of the text after it also claimed "unexpected end of
  input" and turned the status into 1.
- **A timeout must reach what the child started.** A non-interactive
  shell's children share its process group, so ending a timed-out child
  left its own children running and holding the output pipe open.
  `jc_fork` gives each foreground child its own group while an agent-mode
  timeout is active, and `jc_ingrp` stops a child that is already in one
  from giving its children another -- the first version did, and a
  subshell's `sleep` escaped the signal meant for it.

- **A condition that stops the shell must not replace the status it
  stopped with.** `if`, `while`, `until` and `!` each computed their own
  status after the condition ran -- 0 for an `if` with no branch taken --
  so `if exit 3; then :; fi` exited 0, and a `set -e` stop inside a
  function called from an `if` printed its errexit message and then
  reported success. Each now checks `quit`, `stop` and `ret` right after
  the condition and returns the condition's status. Anything new that
  runs a condition and then decides its own status needs the same check.
- **A lint rule ships only once hibr's own scripts are clean under it.**
  Every finding in `examples/` is either a bug in the example or a false
  positive in the rule, and the second has to go before the rule does:
  the first pass found 62, of which one was real (`dt_textkey`'s `ret`
  then `return 1`). `tests/850-lint.t` fails when an example stops linting
  clean. A rule that reads another file's declarations cannot see them
  -- `declare -gA` in `wm/input.hibr` is invisible to `apps/files.hibr` --
  so a rule about arrays has to act only on arrays the file itself makes.

- **A recorded test must not depend on what the installed module
  directory lacks.** `HIBR_MODDIR` is a compile-time `-D`, not an
  environment variable, and the module search ends there after
  `HIBR_MODPATH`, so `HIBR_MODDIR=/nonexistent` in a test does nothing.
  0.59's `850-lint.t` shipped checking the "no lint module" message, which
  passed only because the installed 0.58 had no `lint.so`, and would have
  failed the first time 0.59 was installed. A module that reads
  `HIBR_MODDIR` itself must be built with `SHCFLAGS`, or the `#ifdef` is
  silently false in it.

- **A script runs as it is read, one complete command line at a time.**
  `hibr_run` parses with `p_line`, which stops at the newline without
  consuming it -- consuming it lexes the next token into the arena that is
  about to be released. Each command's parse and expansion memory is
  released after it runs unless it defined a function (`s->keep`), and the
  mark is taken *before* the `lx_next` that reads its first token. Piped
  standard input goes through `stream`, which re-parses a pending command
  on every line only up to `HIBR_STREAMN` lines, then as it grows by a
  quarter or when nothing more is waiting: every line made a 3,000-line
  function cost 3.1 seconds. A file on standard input is seeked back past
  what ran, so a `read` in the script gets the next line; a pipe cannot be,
  which is the one gap ADR 0026 records. `checkfirst` (on in agent mode)
  runs `sh_check` over the whole text first -- never inside `hibr_run`,
  or every `$(…)` child and trap would parse twice.

- **A loop's depth is counted, and a function or a `( )` starts it from
  none.** `ex_loops` goes up around every loop and is saved and zeroed in
  `fn_call` and in the `( )` child, so `break` knows whether there is a loop
  of its own to leave; `ex_srcs` counts files being `source`d, and with
  `s->dep` tells `return` and `ret` whether there is anything to return
  from. Without them a top-level `return` or a stray `break` set a flag
  that silently ended the whole script, and a function's `break` ended its
  caller's loop. `$( )`, pipeline stages and `&` inherit the depth, as in
  bash: each is a child, so its `break` only ends itself.

- **Exec-in-place belongs to one command, not to a child.** A pipeline
  stage's or a background job's fork sets `s->nofork` so its program can
  replace the child instead of forking again; `ex_cmd` takes the flag into
  a local on entry and clears it. Left on the shell, the first program
  anywhere below -- inside a function body, an `eval`, a `$( )` in an
  argument -- consumed it, and the rest of the function silently never ran.
- **A Control Panel pane draws into a window the panel has already
  cleared.** `dt_wclear` removes every clickable region in the window, and
  the pane list's rows are registered before the pane is drawn, so a pane
  calling it leaves a list only the keys can reach. A window of its own --
  a dialog, the wallpaper picker -- clears; a pane never does.

- **A drag is drawn only when it has caught up with the mouse.** dt_run
  skips the frame for a drag or wheel report while `console waiting` says
  the next one is already there. Without it each report was a full frame,
  and a frame slower than the report rate queued them: the window kept
  moving for a second after the mouse stopped, and Redraw Skip, a fixed
  count, could only thin it. The idle marker carries the frame count
  (`Term.frames()`), so a test can count frames instead of timing them.

- **A dry run is only as good as its list of what acts on the world.**
  `src/plan.c` holds it: redirections are refused in `rd_do` (the one place
  they open anything), programs in `ex_cmd`, `command` and `exec`, and the
  builtins that reach outside (`kill`, `listen`, `mod`, `need`) each check
  `O_PLAN` themselves. Anything new that writes, connects or starts a
  program has to check it too, or a plan silently does it for real. The
  record goes to a copy of stderr at descriptor 250 or above, closed on
  exec, and a redirection aimed at that descriptor is refused -- a script's
  `exec 250>&-` closed it once and the next record vanished. A refused
  program fails rather than pretending to succeed: an empty `$(mktemp -d)`
  had a plan listing writes to the wrong paths.

- **Every example in the documentation is run, or says why it cannot be.**
  `tests/531-doc-examples.t` reads every page: a ```` ```sh ```` block is
  followed by its real ```` ```output ```` (a `<!-- setup ... -->` comment
  before it supplies any file or helper it assumes) or carries `<!-- not
  run: reason -->` on the line before it, and every other code block is
  labelled (`text`, `c`, `ebnf`). A bare fence fails. Writing a page means
  running each example and pasting what it printed -- 0.69's pass over
  every page found transcripts that could not have come from the code shown
  beside them, and two pages that described `set -e` backwards.

- **`$*` and `[*]` join with IFS's first character, not a space.** hibr
  joined every one with a space until 0.87, so `local IFS=$'\t';
  s="${a[*]}"` silently gave a space-joined string, and a strict desktop
  file that keeps a word list as a tab-joined string to split later with
  `IFS=$'\t' read -ra` got one word back. `xsep` decides the separator, and
  `xstar` tells `[*]` from `[@]` by the subscript `xkeys` leaves past `nk`.
- **A bracket pattern's `[:class:]` is `gclass`'s.** `gmatch` had no POSIX
  classes at all before 0.87: `[[:space:]]` was a bracket of the letters
  `:`, `s`, `p`... and never matched a blank. Anything that trims or
  classifies text with a class in a pattern was silently wrong until then.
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
- **A drain reads with a bound, because a program on the other end of a
  pipe may print half a line and stop** (0.99.272). The Bluetooth watcher
  ran an interactive `bluetoothctl`, which reprints its prompt after every
  event with no newline, and the drain was `read -t 0` and then a plain
  `read -r`: the prompt is something waiting, the read then waits for a
  newline, and **the whole desktop froze** a few seconds after starting,
  every start. Under it was a shell bug: hibr's `read -t` bounded only the
  wait for the *first* byte, where bash bounds the whole read -- fixed,
  status 142 with the partial kept. The suites passed because the stand-in
  printed only whole lines: **a stand-in for an interactive program prints
  its prompt**, or it cannot catch the one thing an interactive program
  does that a line-oriented one does not. Pass a watcher through `grep
  --line-buffered` when only its event lines matter, and read with `-t`.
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
- **A restart callback must not share a name with anything.** The hooks were
  first `_save` and `_restore`, and the date and time dialog's prefix is
  `dtf` -- `dtf_save` sets the system clock, under passwordless sudo on the
  owner's machine. `tests/540-examples.t` caught it as an arity mismatch.
  They are `_stash` and `_resume`; check a new callback suffix against every
  existing function before adding it.
- **A session that opens windows must skip them after a restart.** The
  restored windows are already there when the session file's own `dt_new`
  runs, and it opens a second on top -- with a new shell, which looks
  exactly like the restart having lost the old one. `DT_RESTORED` is 1
  then; `tests/apps.py`'s `run` checks it.
- **An update is noticed with `[ /proc/$$/exe -ef "$HIBR" ]`.** apt replaces
  the binary, so the running image's exe no longer is `$HIBR`. A timestamp
  is wrong both ways: dpkg keeps the build's mtime, which can be older than
  a desktop started between build and install.
- **A process substitution's descriptor starts at 60.** Left at the lowest
  free one, `<(cmd)` took 3 in `exec 3< <(cmd)`, `/dev/fd/3` became the
  redirection onto itself, and the clean-up that closes a substitution's
  descriptor closed the redirection: the read got nothing. It stays
  inheritable -- the command opens `/dev/fd/N` itself -- just out of reach
  of 0-9 and of `{var}` descriptors, which start at 10.
- **An arithmetic error in an expansion ends a non-interactive script**, as
  in bash, and `s->xerr == 2` is what marks one (1 is `failglob`, which only
  skips the command). `(( ))` and `let` clear it and fail with status 1;
  `try` keeps it to the command. The desktop is one non-interactive script,
  so an app that evaluates something which may not be an expression must use
  `(( v = expr, 1 ))` or `try`, never a bare `$(( ))`: the calculator did, and
  a malformed sum ended the desktop.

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
- **The menus are rebuilt only when something says they are stale**
  (`dt_draw`): `DT_MENUIN` empty, focus changed, or a menu or context menu
  open and `dt_menustale` saying so (Gitea #109; the gate was `console
  consumed` until then). Anything new that can change what a *shut* menu
  bar shows -- a title on the bar, the focused app's name -- has to clear
  `DT_MENUIN` so the next frame rebuilds.

- **A Blit glyph is named by its id, never by its codepoint.** `dt_bg` reads
  Blit's catalogue, or `wm/blit-glyphs.json` where a machine has none, which
  `tools/blitglyphs.py` generates and `tests/542-blit-glyphs.t` holds to the
  newest Blit package: when that test says they disagree, Blit has released
  glyphs, so regenerate rather than edit. Deprecated ids are left out of the
  table, so naming one fails there.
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
- **A mode that takes the keyboard over ends on anything it has no use
  for.** Keyboard move and resize, a file drag, the Control Strip's arrows:
  each used to swallow every key until its one way out, and their notes
  time out, so a mode nobody noticed ate what was typed. Now a click ends
  them, and so does any other key, which then goes where it would have.

- **A strict file does not split.** `for p in $list` over a
  space-separated string is one word, the whole string, in every desktop
  file -- the workspaces' first switch dropped no pane at all, because
  `console pane drop "w1 w2"` names no pane, and nothing errored. Split
  with `read -ra arr <<< "$list"` and loop over `"${arr[@]}"`, as the rest
  of the desktop does.

- **A colour the desktop draws is a theme's, never a literal.** The seven
  theme colours and the seven roles (`DT_DIM`, `DT_SELINK`, `DT_GOOD`,
  `DT_WARN`, `DT_BAD`, `DT_INFO`, `DT_WELL`) cover everything an app draws;
  87 literals tuned for midnight became them in 0.85. The only `#rrggbb`
  left in drawing code is a game's own art -- Bricks' brick rows, Snake's
  board, Mines' purple 4 -- which, like an app's icon, is the thing itself.

- **Assignments in one command are made left to right.** `x=1 y=$x`
  sets `y` to 1 in bash, and `a=5:6 a=${a%:*}` gives 5; hibr expanded
  every assignment word before making any, so both came out empty --
  which a spreadsheet's mouse code found, not a test. `ex_cmd` now expands
  the command words first, then expands and applies each assignment in
  turn: for good with no command word, temporarily (`asg_push`, popped at
  `out`) with one, so `x=1 y=$x cmd` sees `y=1` and `x=1 echo $x` still
  prints nothing, both as in bash. `tests/965-assign-order.t` compares it.
- **`-nt` and `-ot` compare to the nanosecond.** bash does, and hibr
  compared whole seconds -- which hid a remote file's copy saved in the
  same second it was fetched, so the edit was never uploaded. `cx_mtcmp`
  is the one comparison; `test` reaches it through `cx_files`.
- **Strict vars never checks a special parameter.** `&` sets `$!` with
  `hibr_set`, and inside a strict function that was refused as a global
  being created -- so no strict desktop function could start a background
  job. `v_strict` passes any name that is not an identifier. A module that
  sets a status variable (`DAV_CODE`) is still checked: a strict file
  declares it at file level.
  **A module's init is not checked, since 0.99.470** (Gitea #490): the
  refusal failed the command that loaded the module, so `need sys` from a
  strict function answered 1 for a module it had just loaded -- `sys_ini`
  sets `SYS_MOD` -- and the catalogue, which checks `# modules:` with
  `need` in a strict function and silenced its stderr, called a shipped
  module missing. A script cannot declare a name it does not know a module
  will set, so `m_load` clears `SF_VAR` around the init and puts it back.
  The lesson past this one: **a check that silences the error it is about
  to translate must keep the error** -- the catalogue's own message was
  true of the case it imagined and false of the one that happened.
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
- **A player with sound holds its clock until the sound has started.**
  After a seek or a pause the wall clock used to run on until the first
  slice reached the device, and the sound's clock then took over behind it
  -- under load the position jumped back by however late the sound was.
  `mv_clocklk` returns the start time unchanged until `haveclock`; only a
  player with no sound at all runs on the wall clock.
- **YouTube's page data arrives after it says it has loaded.**
  `ytInitialData` is set by a script a moment after `web wait` returns, so
  a read on load gets nothing; and a search tab that navigates keeps the
  last page's data until the new one replaces it. The app clears it before
  `web go` and polls for it from `_draw` with `dt_want`, never blocking.
- **Chromium is shared, and the pipe watch is not the same as the
  browser.** The Browser watches the web module's pipe and drains it in
  `_idle`; the last Browser window must unwatch it even while a YouTube
  window lives on (nobody else drains it: a spin), but must not `web quit`
  until neither app has a window left.
- **A restart must come before the bytes it restarts for, never after.**
  The YouTube app took the tap's bytes and then, seeing a reset in the
  same take, restarted its player -- which drops whatever the pipe readers
  have already pulled in, sometimes including the new stream's init
  segment, and the player then waited for ever on an init YouTube never
  sends twice. `web take` stops at a reset and hands it over alone, so
  the restart happens first. It showed in about one run in four under
  load, as "Loading..." at 0:00, and never alone.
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
- **A suite's helper that runs hibr outside `Term` reads the owner's own
  config.** `Term` gives every session its own `XDG_CONFIG_HOME`, but
  `tests/apps.py`'s `panefull` ran `<pane>_rows` in a plain subprocess --
  so the day the owner set up a WebDAV server, the Network Servers pane
  had a row more there than in the isolated session it was compared with,
  and a dropdown check clicked the wrong row. Anything that runs hibr for
  a test gives it a config folder of its own.
- **A copied map keeps its JSON types.** `m_clone` and `v_copy`, which
  `:=` uses to take a map out of `$RET`, dropped every entry's `ty`, so
  `r := f` where `f` built JSON gave back numbers as strings -- found when
  `db query` results did it. A new way of copying a variable or an entry
  must copy `ty` as well as the text and the map.

- **A test PAM stack must look like a real one, or it says something
  else.** pam_exec reports a failed check as "System error", not
  "Authentication failure", and a stack whose every `auth` module ignores
  `pam_setcred` (pam_exec does) fails `auth open` with "Permission denied"
  on the *right* password. A suite's stack decides with
  `auth [success=1 default=ignore] pam_exec.so ...`, refuses with
  `pam_deny`, and ends with `pam_permit` for the credentials. Tests give
  PAM a folder of their own with `auth check -c` / `auth open -c`
  (`pam_start_confdir`, which OpenPAM lacks -- these tests are Linux only).
- **The login screen ends after every session, as root.** pam_systemd
  moves whatever calls `pam_open_session` into the new session's scope --
  the screen itself -- and logind refuses a second session to a caller
  already in one ("Not creating session"), so a screen that looped would
  run the next person inside the first person's session, with no session
  or runtime directory of their own. systemd's `Restart=always` starts a
  clean one; only a trial run (not root) loops.
- **Root never reads a person's files on the login screen.** About Me and
  its picture are read by a child that has dropped to the person
  (`lg_as`), which hands back JSON and a PPM (`img -o ppm`); root parses
  the one and draws the other through the img module's own reader. Do not
  "simplify" it to an `img draw` of the person's own path: that hands a
  file anyone can write to libpng with root's rights.

- **A headless browser that says so is treated as a robot.** The web
  module's Chromium announced itself as `HeadlessChrome` with
  `navigator.webdriver` true, and YouTube's player stopped about a minute
  into its most-guarded videos with "Something went wrong" -- five runs in
  five, at the same second; with an ordinary user agent and no automation
  flag, none. The player here kept playing what was already buffered and
  then froze, which looked like our decoder. Measure the page's own state
  (`getPlayerState`, its `.ytp-error`) beside ours before blaming the
  player; and the app now reloads and resumes when the page gives up.
- **A job is a sync only if it says so.** Contacts' `pe_running` asked
  whether any unfinished job belonged to a server, and Calendar's mail
  sends run as jobs for a server too -- so a sync asked for while an
  invitation was going out was taken as already running, marked "again",
  and never started: the "again" is only acted on when a *sync* finishes.
  The queued change sat there until the next timed sync. It checks
  the kind now (`dt_jobrunning pim:sync`, over `DTJ`); anything else that asks "is X running" of
  a shared job table has to ask about the kind as well as the owner.
- **A ticker that adds a note must ask for a frame.** `dt_tickers` runs
  after the frame is drawn, so a note queued there waits for whatever
  frame comes next -- and with nothing else happening, the note's 2.5
  seconds had passed before it was ever drawn: the reminder went off and
  only the flag in the bar said so. `cv_alarms` calls `dt_want 30` after
  each note.

- **A module that returns many rows builds the map itself.** `hibr_setp`
  walks from the root for every field it sets, and a map is a list, so
  filling `RET` row by row is quadratic: `csv read` of 50,000 rows took
  three and a half minutes that way. It declares `v_find` (as db declares
  `v_path`) and links each row's entries as it reads them, with a pointer
  kept at the end: 0.24 s. Anything returning a large map should do the
  same -- maps are indexed since 0.99.74 (Gitea #73), so `hibr_setp` is no
  longer quadratic, but building the map directly is still the cheaper way.
- **`printf` reads escapes the way bash does, and that differs by place.**
  In a format `\NNN` is up to three octal digits with a leading 0 among
  them (`\0101` is backspace then 1), `%b` takes `\NNN` and `\0NNN`, `echo
  -e` only `\0NNN`, all of them `\xHH`, and `\c` ends `%b` and `echo -e`
  but is literal in a format. hibr had none of `\NNN`, `\xHH` or the
  format's `\c` until 0.99.37 (`pf_esc`'s `PF_` flags), and two recorded
  tests had written bytes as `\0170` in a format, which only hibr read as
  one byte; they write `\170` now, which both shells do.

- **A connect has three outcomes, not two, and the third one waits for
  ever.** `desktop ctl` has bounded its *answer* with `read -t 5` since it
  was written and left the `connect` above it plain, which is fine for both
  of the cases anybody thinks of: a socket nothing is listening on fails at
  once with ECONNREFUSED, and a healthy server accepts at once. The third is
  a socket **listening with a full accept queue and nobody accepting** -- a
  server wedged mid-request -- where connect neither fails nor completes.
  That is what a desktop that has stopped drawing looks like, and it hung
  `apps remove` for two minutes per call (Gitea #180, 0.99.143). `ss -xl`
  names it in one line (`Recv-Q 17` against `Send-Q 16`, the backlog
  `net_bind` hard-codes) and `strace` confirms it (`connect(...) =
  ERESTARTSYS`); every call that hangs adds another to the queue, so the
  machine gets worse the more anything retries. `HIBR_CONNTIMEO`
  milliseconds bounds it, opt-in so no script that waits on purpose
  changes, and `net_conn` is the one place: `/dev/tcp`, `/dev/udp`,
  `/dev/unix`, `/dev/tls`, `connect` and the TLS relay. Three things in it
  are each a trap from elsewhere in this file: **`SO_ERROR` after `poll`
  says writable**, because a refused connect is writable too and taking
  that for success hands back a dead descriptor whose first write fails
  from nowhere; a **wall-clock deadline** rather than a count of rounds,
  because every blocking call here can be interrupted and restarting the
  wait per signal makes the bound meaningless; and the descriptor **put
  back to blocking on every exit**, failures included.
  And the stand-in is where the work was: **three versions of the test
  passed against the bug**, because the listener had exited between filling
  its queue and the timed connect, so the connect was refused in a
  millisecond. A listener that fills its own queue from inside itself and
  then sleeps in a loop no signal can end is what reproduces it -- and
  `time.sleep(60)` alone does *not*, since something on this box interrupts
  it and Python then exits 0, which reads as the listener having crashed.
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
- **A timeout is not a refusal, and the callers that could not tell before
  have to learn it the moment a bound is added.** Adding one to `hold`
  (#204, 0.99.171) made two existing lines wrong rather than merely
  slower. `hd_serve` **unlinks the socket path before it binds**, so
  `hold new`'s "`hd_dial` failed, that name is free" would have taken a
  live server's only socket away and left it running and unreachable; and
  `hd_list` unlinks a socket it gets no answer from, which is right for a
  server that has gone and is *deleting a live session* for one that is
  merely busy -- from any terminal's `hold list`. Both read `errno` now,
  `ETIMEDOUT` against `ECONNREFUSED`/`ENOENT`. The general form: **a
  bound turns one failure into two, and every caller that branched on the
  old one is a place to read.**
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

- **A string that carries a value cannot be a catalogue key, and the count
  of them is the check.** `dt_retitle "$id" "Mail [$acct]"` makes a key
  holding somebody's own account name, so every app whose title says what
  it holds read English in a translated desktop, with nine sentences and
  four `${VAR:-a literal}` defaults beside them (Gitea #202, 0.99.168).
  `tools/strings.py` had called them `template` and counted 37 from the
  beginning; `--check` **fails** on one now, naming the file, the line,
  the text and the fix, and the 13 that remain are a `VALUEONLY` list with
  a reason each. Two things to know before adding a string. The tool sees
  an expansion **at the sink call**, so `t="x $v"; dt_note "$t"` slips
  past it. And **punctuation is not translatable**: the first version made
  `%s [%s]` a key and `993-lang-ar` refused an Arabic translation
  identical to its English, which is the right refusal -- a frame with no
  words has nothing to translate, so `dt_wintitle` joins the brackets
  itself and only the app's own name goes through `dt_tr`. Where a value
  does belong in a sentence, `dt_note`/`dt_notep` already take format
  arguments; a **clickable** note does not, since its own trailing
  arguments are the action, so it pre-translates and passes the result.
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

- **`:=` into a subscripted target copies a map result.** `ML["$acct"] :=
  db query "$h"` used to keep only the scalar, so the Mail app synced four
  messages and listed none. `ex_bind` calls `v_copyp`, which sets the entry
  and then clones `RET`'s map under it, JSON types and all; `v_setp` frees
  whatever map was there first, so binding a map over a map does not leak
  (`tests/995-bind-map.t`, leak-checked).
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
- **Tab is IFS whitespace, so empty tab-separated fields collapse.**
  `IFS=$'\t' read -r op fold uid arg` on `sent<TAB><TAB><TAB>file` puts the
  file in `fold`. Write a queue line with no empty middle field, or split it
  some other way; a trailing empty field is harmless. The same rule is why
  `IFS=$'\n' read -d '' -ra` drops blank lines -- `mapfile -t` keeps them,
  and a message quoted without its blank lines has no paragraphs.
- **Never end a string inside a buffer you will search again.** POP's
  `po_list` wrote a NUL after the size it found in the LIST reply, and every
  later message's search stopped there: all sizes after the first read 0.
  Copy the piece out (`s_add` with `strcspn`) instead.
- **A test's stand-in server can be the slow part.** The first 1000-message
  sync took 44 s, and all of it was `tests/mailserve.py` working out the UID
  set once per message -- quadratic, 200 ms a fetch. Time the same command
  against a 10-message box before believing the client is slow.
- **A Python test named after a stdlib module shadows it.** `tests/email.py`
  hid the `email` package from everything the suite imported; the Mail
  suites are `mail.py` and `mailapp.py`.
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

- **Runaway recursion is refused before the stack runs out.** `ex_deep`
  compares how far the stack has grown (from `ex_stk0`, noted in `main`)
  with three quarters of `RLIMIT_STACK`, in `fn_call`, `eval` and `source`,
  and honours bash's `FUNCNEST`; going over ends the script as an
  arithmetic error does. `FUNCNEST` is cached (`ex_fnok`) and cleared by
  `v_named`, which every set and unset calls with the name -- reading it on
  each call cost 2.4% on a loop of function calls, the cache 0.42%. Its
  state lives in globals, not on `sh`, so the ABI did not move.
- **A C stream's end of file is sticky on macOS.** `json parse X < file`
  read stdin with `fread`, and BSD libc keeps `feof` set once a stream has
  reached the end -- so the second such read in a process got nothing,
  though fd 0 was a new file by then. glibc never showed it. The desktop's
  clipboard history is read that way just before a restart's state, so
  every Mac restart lost its windows. `j_slurp` clears the stream's error
  and end-of-file before and after (`tests/999-json-twice.t`); anything
  else that reads stdin through stdio more than once needs the same.
- **A helper the shell forks for itself must be owned by somebody, and a
  double fork is how.** The reap in `ex_cmd`'s tail is `jc_chld && s->jobs.n`
  -- the shell's **own jobs**, each waited for on its own process group --
  and that narrowness is deliberate (see the next trap: `waitpid(-1)` once
  made every program the pty module ran report exit 0). So a child that is
  not a job is nobody's unless whatever forked it waits for it. `net_tls`
  forked the TLS relay, logged its pid and threw it away: **one TLS
  connection, one zombie, for the life of the shell** -- measured as `S S Z`
  after three connections were opened and closed (Gitea #143). There is no
  one place that could have waited for it, either: the descriptor it serves
  can be dup'd, inherited, passed to a child or closed anywhere. The answer
  is the one `hold`'s own server already used -- fork, and in the child fork
  again and `_exit(0)` the middle, which the parent waits for at once -- so
  the helper belongs to init and its lifetime is its peer closing rather
  than the shell's bookkeeping. `listen -f`'s per-connection child had the
  other half of the problem: `waitpid(-1, 0, WNOHANG)`, one child and any
  child, which left the last connection's child a zombie until the next
  arrived *and* could collect a child a module started. Both are double
  forks now, and `tests/999-symbols.t`'s sibling `tests/999-relay.t` guards
  the relay. **A `fork()` added anywhere in `src/` or `mods/` wants the
  question asked out loud: who waits for this?**
- **And the second question: does that wait survive a signal?** `jc_waitt`'s
  own no-timeout path was `return waitpid(wp, w, fl)` -- one call, no retry
  -- so a signal with a handler made it answer **EINTR**, which the caller
  took for the command having finished: it read a status that was never
  written (an uninitialised `int`, usually a stale 0, so the command read as
  having succeeded) and **nothing ever waited for the child again**. One
  zombie per signal that lands inside a wait, for the life of the shell.
  `jc_poll`'s own drain loop had the same shape -- `while (waitpid(...) > 0)`
  stops on EINTR, leaving the rest of a burst unreaped. The signals that do
  this are not exotic: the console installs **SIGWINCH**, so every terminal
  resize and every attach, detach or resize of a **held** session is one, and
  a desktop is held. That is what twelve zombies under a 40-hour desktop
  were, at one per one to three hours of use (Gitea #143) -- measured as 2
  out of 12 forks under a SIGWINCH storm, and 0 after. `tests/999-waitsig.t`
  is the guard and fails against the release before it. The lesson
  generalises past `waitpid`: **a blocking call in this shell is written in a
  loop, because every one of them can be interrupted** -- `cn_wait` already
  answers EINTR deliberately, `jc_anyone` polls, and anything new that waits
  for anything wants the same treatment.
- **A background job is reaped when its child exits, not when the next job is
  started.** This took two goes. hibr first reaped only at the interactive
  prompt, `wait` and `jobs`, so a script that never waited -- the desktop,
  polling its jobs' status files -- kept every finished job as a zombie, a
  hundred in a day; `ex_bg` was then made to call `jc_tidy` on its way in,
  which is where the second version stopped. That reaps only what finished
  *before* the next job starts, so **a burst of three jobs leaves three
  zombies** until the next burst -- and a desktop forks for a sync, a
  transfer or a vault command and nothing else, so it collected about one an
  hour, found in `ps` by its owner (Gitea #123). Reproduced in two lines
  (`( : ) &` then `sleep`, state `Z`) and in three for the burst, which is
  what said there was no second bug to hunt.
  The trigger has to be the child exiting, and nothing else is cheap enough:
  the desktop runs hundreds of commands a frame, so a `waitpid` per command
  is the 1920-system-calls-a-frame trap again, and a clock or a counter is
  both arbitrary and still per command. So `on_trap` sets `jc_chld` when the
  signal is `SIGCHLD` -- a handler may only set a flag -- `tr_init` installs
  that handler for **every** shell rather than only an interactive one, and
  `ex_cmd`'s tail reaps when the flag is set *and* this script has jobs. A
  loop with neither pays one load: measured per function, `ex_cmd` goes
  25,760,967 instructions to 26,080,979 over 40,000 commands, **+8 each**,
  and every other function in the build is identical -- the 0.72% the totals
  differed by was `__strcmp_avx2` taking a different path for the same calls,
  which is the address-sensitivity trap above, found again.
  Three things that look like details and are not: the flag is cleared
  **before** the wait, or a child exiting during it waits for the next one;
  `SA_RESTART` so an ordinary `read` or `waitpid` resumes, while `select` and
  `pselect` never restart whatever is asked, which costs a module's wait one
  early return per child exit (`cn_wait` already answers EINTR with "no key,
  no resize", so the desktop simply goes round again); and **`CHLD` keeps its
  handler whatever a script asks of the trap**, because `trap - CHLD` setting
  `SIG_DFL` would quietly bring the zombies back, and `SIG_IGN` on `SIGCHLD`
  would stop `wait` working at all -- bash keeps its own handler there for
  the same reason. A script's own `CHLD` trap still runs: the flag is set
  beside `tr_pend`, never instead of it.
  `jc_poll` keeps each job's status, a non-interactive shell forgets the
  oldest finished job past `HIBR_JKEEP` (256), and `wait PID` on a job
  already reaped answers its kept status (`tests/999-bg-reap.t`,
  `tests/997-reap-bg.t`).
- **A trap that exits ends the shell with its status.** `tr_run` put the
  earlier status back after every trap, and `ex_cmd` then turned a 0 into 1
  on finding `quit` set, so `trap 'exit 143' TERM` exited 1 and a bare
  `exit` in a trap 1 as well. `tr_run` returns at once when a trap quits,
  and `ex()` stops before the next command (`tests/997-trap-exit.t`,
  compared with bash).
- **A held desktop has a supervisor** (`wm/recover.hibr`): the process
  `dt_open` starts in runs the session again as a child and starts it again
  when it dies, from the snapshot `dt_snapcheck` keeps (`dt_rswrite`, the
  restart's own writer, with nothing carried: apps with a `_stash` reopen
  fresh). It is off under the harness unless `DT_SUPERVISE=on`. Its own
  signals are handled, never ignored, because an ignored one would pass to
  the desktop across `exec`. A Restart Desktop that carries running
  programs starts no supervisor (`dt_svcarry`): a terminal's program is
  the restarting process's child, and only its parent can adopt and reap
  it -- under a new supervisor it would be the supervisor's. And the
  desktop runs in the supervisor's foreground: as a background job it is
  in a process group of its own and is stopped by SIGTTOU the moment it
  sets the terminal's modes, which looks like a desktop that never draws.

- **An account name may have a space in it, and an unquoted subscript is
  arithmetic.** `${r[$a]["email"]}` with an account named "Home Email" is
  `Home` then a stray `Email`: an arithmetic error, which ended the whole
  desktop (0.99.27). Every key that came from a person -- an account, a
  folder, a label -- is quoted, `${r["$a"]["email"]}`, and the suites name
  their accounts with spaces. The desktop now runs under `set -o
  keepgoing`, so such a slip fails one command and is logged rather than
  ending every window; `tests/desktop.py` checks an app's slip is survived.

- **A scalar counts as one element, so an empty result must be an empty
  array.** `${#r[@]}` of `r := cmd` was 1 when the command set nothing,
  as in bash for any set scalar -- so a script looping "while there are
  results" ran once on an empty sync. A module returning a list calls
  `hibr_retn(s, 0, 0)` when it has nothing (dav's `dv_ms`, pim). db's
  `query` still answers 1 for no rows.
- **A suite that runs hibr itself reads `screen.HIBR`, and modules from
  `HIBR_TESTMODS`.** `tests/pim.py` first took `build/hibr` directly, and
  under `asan.py` ran the ordinary shell with the sanitizer-built modules,
  which cannot load into it: every check failed at once, which reads as
  the code being broken.
- **Someone else may be editing this tree.** A file changed mid-run by
  another session was not this work's; `git add -A` and `commit -a` would
  have shipped it. Stage what this work changed, by name, and build the
  deb from a clean worktree at the tag, never from the working tree.

- **A window with `_mouse` never gets `_click`.** The window manager
  hands a press to `_mouse` when the app has one, for a drag or a
  selection, and calls `_click` only for apps without it. Mail's compose
  window had both, and its `_mouse` ignored anything outside the body: a
  click on To, Cc, Subject or a button did nothing from 0.99.24 on, unseen
  because the suites tabbed between fields. An app with both passes a
  press it does not want on to its own `_click`, as `panel_mouse` and
  `fpick_mouse` do; and a test clicks where a person would.
- **A list of names a person chose is kept tab-separated.**
  `DT_PIMSERVERS` holds the Network Servers chosen for calendars and
  contacts, and a server's name may have a space in it -- the account
  trap above, again.

- **`dt_app`'s arguments are positional: once, icon, fixed, hidden, bare.**
  `dt_app mailc "New Message" 22 76 many "" "" "" hidden` passes four
  after `many`, so `hidden` landed in `bare` and the compose window was on
  the hibr menu for six releases, where `c` opened it in a test meant to
  open Control Panel. Count them -- `many "" "" hidden` -- and copy a
  hidden app's line from one that is known to be hidden.
- *The next four traps are the vault client's, written when it was hibr's
  `vw`; since 0.99.600 it is `hv` in its own repository, hibr-vault, with
  `tests/hv.py`, `hv_crypto.py` and `bwserve.py` (owner, 2026-12-08).*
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
- **A key that arrives in the reply you are trying to get cannot encrypt the
  thing that gets it.** The vault's two-factor work (Gitea #156, 0.99.146)
  keeps a *remembered device* token so a later login asks nothing -- and the
  obvious place for it, `vwk enc` beside the refresh token, is the one place
  it cannot go: that uses the vault's key, which comes back in the very
  token reply the remembered device is being sent to obtain. In the clear
  was the other option, and it hands the second factor to anyone who can
  read the account file. `vwk menc`/`mdec` use the key the **master
  password** makes, which `vwk hash` leaves in memory and `vwk open`
  *spends* -- so the store has to happen **before** the open, which is a
  line order, not a comment. When something has to be read earlier than the
  key that would protect it, look for a key that exists earlier rather than
  dropping the protection.
  Two refusals look alike and must not be treated alike: a server that has
  forgotten a remembered device answers with **the provider list again**,
  where a wrong code is a **401** and a wrong password is a 400 with **no
  provider list**. Telling them apart by the status alone throws a good
  token away on a mistyped password, and in a desktop that reads as
  two-factor being broken.
  Two bugs on the way, both already in this file in other clothes.
  `${m["TwoFactorProviders"]+x}` is **empty when the entry holds only a
  map**, and a JSON array *is* a map -- so "two factor required" read as
  "wrong password" until the first element was asked about. And
  `cmd || { ok=0; st=$?; }` reads **the assignment's** status: an assignment
  is a command, and `$?` is already 0 by the time it is read. `st=$?` first.
- **A copied secret is not clipboard history.** `dt_clipset` keeps every
  copy in `DT_CH`, which is written to the state folder -- so the vault's
  passwords would have been saved in the clear by the act of copying one.
  The kind `secret` is set for them: the clipboard itself is set and sent
  to the terminal, and nothing is kept. `wm/vault.hibr`'s ticker clears it
  again after `DT_VWCLEAR` seconds, and only while the clipboard is still
  the secret it put there -- a later ordinary copy cancels the clear
  rather than being wiped by it.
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
- **The wallpaper is a picture under the text, and a background colour
  would hide it.** A region that owns its cells is dropped the moment they
  change, and the wallpaper is placed first and then drawn over by the bar,
  every window and the icons -- so until 0.99.79 it was dropped before the
  first flush ever sent it, and no desktop had ever shown a wallpaper as
  pixels, on sixel either (Gitea #104). `img draw -u` (`DP_IMG_UNDER`) is
  the path: such a picture owns no cells, goes out before the text, and is
  kept while its caller keeps placing it -- the first frame that does not
  takes it away. Two things that look optional and are not: the cells it
  covers are blanked with *no colours of their own* first, because a bitmap
  writes no cells (last frame's text would stay on top) and because a cell
  with a background colour paints over a picture the terminal composites
  below the glyphs -- the wallpaper-glyph fill that used to stand in for a
  picture would have hidden it; and the cost is the protocol's, not a
  choice (kitty: one placement, nothing again when a window is dragged over
  it; sixel: 24 kB, and 24 kB again on every drag frame). **That placement
  is bigger than this used to say.** It was written as "860 kB", which is
  about a 58x29-cell screen: the encoder sends `a=T,f=24` -- three bytes a
  pixel, uncompressed -- so it is `cols*cellw * rows*cellh * 3 * 4/3` bytes,
  and at 232x71 with an 8x16 cell that is **8.3 MB** (measured: 8,477,585).
  Free on a local terminal and 13.6 s at 5 Mbit/s, which is what "a
  `desktop -r` takes 10 to 15 seconds and then the desktop appears" turned
  out to be, since hold re-emits every picture to each new client
  (Gitea #129). Anything reasoning about what a picture costs should use the
  area, not that number.
- **A bitmap is not cells, so the console owns it.** A picture placed with
  `dp->image` becomes a region: the console encodes it once, skips the cells
  it covers in the diff, keeps it until the cells underneath stop matching
  the hash taken when it was placed, and only then paints them again (ADR
  0037). Two things fall out of that and both are deliberate -- a still
  picture costs nothing after the first flush, and nothing has to *tell* the
  console a window has closed. A caller that means to draw text over a
  picture says `DP_IMG_UNDER`, because a text cell paints its own
  background and would otherwise box out the bitmap behind every glyph;
  such a region owns no cells, goes out before the text and is forgotten
  once sent. Do not add a path that writes a bitmap straight at the screen:
  that is the Control Panel preview trap again, and this is the API it said
  was missing.
- **A payload the terminal cannot read is a payload it says nothing about,
  so the smaller encoding is not the default.** The kitty protocol takes a
  picture three ways: `f=24` raw pixels, `f=24,o=z` a zlib stream of them,
  and `f=100` a PNG. On the owner's own wallpaper at 232x71 those are
  2.11 MB, 0.65 MB and 0.47 MB of base64 -- and the smallest is **not** what
  ships, because everything here carries `q=2` (answer nothing, or the reply
  lands in the stream the key decoder owns), so a terminal that takes `f=24`
  and not `f=100` draws a blank rectangle and nothing anywhere errors. That
  is the 0.99.72 shape exactly, and konsole implements only part of the
  protocol.
  `console imgcomp zlib|png|off` chooses, `zlib` by default, Control Panel >
  Pictures > Compress Pictures (Gitea #129). The other half of the rule:
  **only the wallpaper is compressed** -- `cn_image` gates it on `im->over`
  alone. It was first gated on "a palette was chosen from this picture, or
  it is under the text", reasoning that a still is placed rarely, and the
  release gate refuted that: **the browser hands its page over on every
  frame it draws** (`mods/web/draw.c`) and the Image Viewer re-places on
  every zoom, so for two of the three callers that set that flag "a still"
  means "a different picture most frames". It surfaced as one `tests/web.py`
  check failing under the sanitizers and nowhere else, and the arithmetic
  says why: a page at 800x544 is 1.3 MB and deflating it is about 100 ms
  against a 0.7 ms frame budget. **`DP_IMG_CHOSEN` means "a palette was
  taken from this picture", which is not the same question as "will this
  picture change", and nothing in the ABI answers the second one.** The
  wallpaper is the only picture that is both placed rarely (the keep of
  0.99.96) and re-sent to every attaching client. `tests/media.py` checks a
  film's frame is still raw and `tests/kitgfx.py` that a picture owning its
  cells is too.
- **A picture under the text reached a held client not at all, and the
  emulator in the middle was throwing away the one thing that said so**
  (Gitea #165, fixed in 0.99.134). Zero APCs and zero images, for a held
  desktop with a picture wallpaper and for a bare held program alike, and
  identically with the compression off -- and `dt_autohold` holds every
  desktop, so this was every wallpaper on every terminal for the whole life
  of pixels in the desktop. What found it was a **report with a control case
  in it**: *"the previews work ... but when I apply, it's a black screen"* --
  a preview is `img draw -p` and owns its cells, a wallpaper is `-u` and is
  drawn under the text, same terminal and same held session, so the
  difference was that one flag and nothing about the encoding or the
  platform. The chain: `kitty.c` emits `z=-1`; `image.c` sends it **once**
  and then only marks it live (`if (im->over) im->live = 1`), so there is no
  second transmission to recover from; `tm_imgkeep` stored `r, c, rows,
  cols, id` and the bytes and **discarded the `z`**; and `tm_imghit` --
  "drop whatever covers this cell" -- then dropped the region on the first
  cell written inside it, which for a full-screen wallpaper is the menu bar,
  in the frame the picture arrived. `tm_img` carries `under` now and
  `tm_imghit` leaves one alone: **for a picture drawn under the text, a cell
  written inside it is not evidence it has gone.** Its lifetime is the
  console's own -- the `a=d` that `cn_imgowe` queues the first frame nobody
  places it, plus clear, scroll, resize and reset.
  Three things worth keeping. **Sixel never had it, and that is the tell**:
  `image.c`'s retire loop marks an id-less under-text region unsent when the
  cells above it change, because a sixel is *paint* and is re-painted -- so
  the flag must never reach it, and a kept sixel would be re-emitted over
  the text and the text would stop reading. **`z` is read with
  `tm_imgkeyc`, never `tm_imgkey`**, which answers `-1` both for an absent
  key and for `z=-1` -- the two cases this has to tell apart, a landmine
  sitting exactly where the fix goes. And the check has to **write a cell
  inside the picture**, or `tm_imghit` never runs and it passes against the
  broken code; the settled frame wants its own check too, since that is the
  state a desktop is in and `img keep` sends nothing to repair it with.
- **A terminal speaks one of two picture protocols, and kitty does not
  speak sixel.** It never has, and says so in its own documentation; its
  own graphics protocol is the only way to put pixels in it. `cn_gfx`
  nonetheless mapped a `$TERM` containing `kitty` to sixel from 0.99.72 to
  0.99.75, so every picture on the terminal the owner actually uses was a
  blank rectangle: the console claimed the cells, skipped them in the diff,
  and the terminal dropped the bytes. Nothing errored, and no suite could
  have caught it -- the harness is told what a cell measures and its
  terminal model happily recorded a DCS nobody would ever have rendered.
  Before writing a terminal's name in a capability list, check what that
  terminal says it does, not what the family it belongs to does.
- **A kitty picture is an object, so every one placed is deleted later.**
  Sixel is paint: writing over the cells removes it, which is the whole
  reason `cn_imgcheck`'s hash works. A kitty placement stays above the text
  until it is told to go, so `cn_img` carries an id, every path that drops
  or forgets a region queues `a=d,d=I` for it (`cn_kdel`, emitted by
  `cn_imgdels` *before* the diff so the text underneath paints in the same
  frame), and `cn_close` sends `a=d,d=A` -- leaving the alternate screen is
  not promised to take images with it. A replacement in the same rectangle
  keeps the id instead, since a transmission with an id already taken
  replaces what was there. Everything carries `q=2`, or the terminal's `OK`
  arrives in the stream the key decoder owns and its ESC lands in the
  Alt/Escape window.
- **Pictures reach a held desktop only because hold carries them, and
  every desktop is held.** `console gfx` answered `none 0 0` inside
  anything `hold` started -- hold's pty reported no cell size -- and
  `dt_autohold` holds every desktop, so from 0.99.72 to 0.99.76 no picture
  in a desktop was ever pixels, on any terminal. Measured by driving a held
  program through a pty, never assumed. 0.99.77 (Gitea #103) fixes both
  halves: a client's own `ws_xpixel`/`ws_ypixel` reach the program's pty
  (`pty resizepx`, `PY_API_VER` 3, a second `HD_SIZE` of four ints sent
  beside the old two so a client from this version can still resize a
  session running the last one), and the emulator *keeps* pictures instead
  of dropping them (`mods/term/img.c`, `TM_API_VER` 4), which hold's
  renderer re-emits per client after the cells. Three things that look
  like details and are not: a resize to the size it already is happens on
  every attach, so clearing the pictures there takes them from the client
  about to be sent them; a picture that does not fit a client's own
  rectangle was skipped rather than cut in half until 0.99.473, which is
  what made a window over the seam of a screen split into two Blit
  sessions show its picture on neither -- a kitty one is cut now (see
  below); and an APC is no longer dropped by the parser, so anything new
  that arrives as one has to decide for itself whether to be kept.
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
- **Waiting a fixed time for a client to attach is a load-dependent
  assumption.** `tests/holdpix.py`'s held program first waited 1.5 seconds
  and then asked `console gfx`, which passed every time alone and failed
  three checks inside `tests/all.py`: under a full parallel run an attach
  that takes a quarter of a second takes several. It polls `console gfx`
  until the answer stops being `none` now, bounded rather than spent --
  which works only because `cn_gfx` deliberately does not cache a `none`
  that came from having no cell size yet.
- **Sixel needs the pixel size of a cell, and a wrong one spills.** It
  paints 1:1, so the bitmap is scaled to `w * cellw` by `h * cellh` -- by
  the *backend*, which is the only thing that knows the cell, rather than by
  each of the four modules that draw pictures. A terminal that does not fill
  `ws_xpixel` is treated as having no pictures at all, which is also what
  makes every pty test deterministic: `Term(cellw=, cellh=)` is how a suite
  says otherwise, and `tests/screen.py` keeps DCS *and* APC payloads out of
  its screen model and records them instead (`Screen.images`, and every
  kitty control string in `Screen.apc`), or a picture's own bytes would be
  fed to the grid as text. A chunked kitty picture is several escapes and
  one placement, which is what `Screen.images` counts.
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
- **Two caches, not one: a picture scaled to cells and the same picture
  scaled to pixels.** `img draw`'s cell path has had an LRU cache for
  releases and its pixel path had none at all, so `-m pixels` decoded and
  resampled the whole picture on **every call** -- 330 ms for a 3840x2160
  photograph onto a 232x71 screen -- and the wallpaper calls it every frame,
  because a region under the text is kept only while its caller keeps
  placing it (ADR 0037). A desktop in Pixels therefore cost 93% of a core to
  draw 2.7 frames a second, against 8.7% in half blocks; with
  `im_pixget`/`im_pixput` it is 9.5% (Gitea #108). The console's side was
  never the problem -- it transmits a picture once and sends nothing again,
  which the flush measuring 0 ms after the first proves. The pixel cache is
  **one** entry where the cell cache has `IM_CACHEN`, because the sizes are
  not comparable: that screen's pixels are 1856x1136x3, 6.3 MB, where its
  cell grid is 130 kB. Anything else that learns to draw pixels must come
  through the same cache, not add a third.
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
- **A fill decodes its glyph once, and a shadow darkens only what shows.**
  Both were per-cell work nobody needed: `cn_fill` went through `cn_put` for
  every one of a wallpaper's 16,472 cells, paying a `strlen`, a `u8dec` and
  a `u8w` each time to learn what the cell before it had already said (626
  us a full-screen fill, now 199); and a window's shadow darkened its whole
  `h` by `w` rectangle, 4,648 cells for one terminal, when the window's own
  face is drawn over all but an L of it a few lines later (193 cells, and
  the shadow now measures as nothing). Anything else that walks a rectangle
  a cell at a time is worth the same look -- and the cheap check is the
  call, not the frame: `console fill` timed 100 times in a loop said this in
  one run where the frame could not.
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
- **`console darken` is multiplicative, so a shadow is made *idempotent*
  rather than scheduled.** Darken the same cells twice and they come out
  twice as dark. The wrong answer -- tried for three releases -- is to work
  out which frame is *allowed* to cast a shadow, because that rule has to
  stay in step with every rule about what gets repainted, and it was wrong
  three times: 0.99.82 paired only the windows' shadows and shipped, so the
  bar's and an open menu's pulsed once a second; 0.99.84 paired those and a
  live session still saw a sticky note's shadow flicker while a window
  moved, because a window redrawing near another wipes a shadow that is then
  not cast again until the wallpaper next paints. `console darken -s` marks
  each cell it shadows (`CN_SHADOWED`, a console-private bit above every
  `DP_` flag -- never emitted, since the SGR builder tests each flag it
  knows by name) and leaves an already-shadowed cell alone; any ordinary
  write clears the mark, because `cn_put` and `cn_fill` assign the pen's
  attributes. So every shadow is cast on every frame and nothing is kept in
  step. **A test of this in palette colours passes against the broken
  code**: darkening a palette colour lands on another palette entry and is
  already idempotent, so it only bites in RGB, which is what every theme
  uses -- which is why the whole family survived so long untested.
  `tests/console.py` asserts cast-three-times equals cast-once, that
  *without* `-s` it does not, and that a rewritten cell gets its shadow
  back. Something drawn on the screen rather than through a pane -- the
  Control Strip -- **draws on every frame, like the bar, because its cells
  are not its own to keep.** It was gated on the wallpaper having painted
  (`DT_WALLDREW`) and otherwise once a second, which covered the wallpaper
  and left two cases out: "it disappears every second or so" was the first,
  and the second is that the strip writes at absolute coordinates *after*
  every window, so a window with no `_dirty` -- which is redrawn every
  frame -- wipes its cells, and with one window over it the strip was on
  screen in **5 samples out of 70**, flashing back every 620 ms (Gitea
  #125, 0.99.97; `cs_y` is 80% down the screen by default, so a window over
  it is the normal case). An idle desktop barely draws, and the frames it
  does draw were the wallpaper's own, which is why no suite caught it and
  why the check for it has to drive a window that asks for frames. The flag
  that would have done it precisely -- "a window covering this row was
  drawn" -- fires on every frame anyway in the case that matters, so it
  saves nothing and is a fourth rule to keep in step; drawing every frame
  costs 186 us against 23, 17% of a frame at 232x71, all of it this body's
  own two dozen console calls. `DT_WALLDREW` had no other reader and is
  gone. And where two windows
  overlap, one's shadow falls on the other: `dt_alone` says whether anything
  overlaps, and if anything does the wallpaper is not gated at all.
  Overlapping windows cost that saving. Say so rather than hide it.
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
- **The display hashes every pixel of a picture to recognise it, so a caller
  that knows the answer must say so.** `cn_image` ends with `cn_hash` over
  `iw * ih * 3` -- 6.33 MB for a screenful at 232x71 with an 8x16 cell, which
  byte at a time under tcc is **19.6 ms**, scaling with the area (4.7 ms at a
  quarter, 1.7 at a sixteenth). The wallpaper places its picture on every
  frame that paints, so that was being paid per frame: a whole frame with two
  overlapping windows and a 3840x2160 photograph in pixels measured 23.8 ms,
  of which `dt_wall` was 24.6 -- eleven times the frame time, for hashing a
  photograph that had not changed. `dp_api` version 6's `imgkeep` is the
  answer for that caller: img keeps a record of what it last placed under the
  text (path, pixel size, rectangle -- the pixel cache's own mtime check is
  what makes a changed file a miss) and asks the display to keep what it has,
  and a keep that finds nothing falls through to a real placement, so losing
  the picture any other way still heals itself. A frame is 2.2 ms now. A film
  and the browser still pay the hash, where every frame is a different
  picture -- Gitea #113, which made the hash itself cheap in 0.99.96: over
  `CN_HASHWORD` (64) bytes it is the 64-bit form read eight bytes at a time
  from an aligned pointer, and 6.03 MB went 14.9 ms to 3.45 (a repeat
  placement at 232x71, end to end, 17.5 ms to 4.7). **Under that threshold it
  is byte for byte the code that was there, because a word at a time
  everywhere was a regression on the path that matters**: a four-byte call
  costs 13.1 ns that way against 10.2, and `cn_imgunder` makes one per field
  per cell, every frame, for every region that owns its cells -- 49,416 of
  them for a full-screen sixel wallpaper, so 0.15 ms a frame, a fifth of the
  whole frame budget, to save 11 ms on a placement the keep has made rare.
  Measure the small calls as well as the big one before touching it again.
  The same pass made that per-frame path 23% cheaper rather than merely
  unharmed, by hashing a cell's three fields in one call of twelve bytes
  instead of three of four (0.500 ms a frame to 0.383): a `cn_cell` has a
  pointer between `cp` and `fg`, so they are not a contiguous run to hash in
  place and have to be packed into a local first. The ticket's other option
  -- `dp->image` taking an identity the caller already has -- was measured
  and **not** taken: after this a film's halved frame is 1.58 MB, about
  0.9 ms against a decode of tens of milliseconds, which is too little for a
  `dp_api` bump touching three modules, each needing a key whose failure mode
  is a stale picture on screen.
- **A desktop running an old image has to say so for as long as it is: a
  notification is an announcement, and what is needed is a state.**
  `dt_updcheck` noticed a new hibr on disk, sent one `dt_notify` -- which
  times out in a couple of seconds -- and set `DT_UPNOTED` to silence itself
  for good. The owner's own desktop ran **eight hours on 0.99.83** that way:
  through the release that fixed a segfault it had already died of, and the
  one that fixed what it was drawing. Every bug reported in those hours was
  against code replaced on disk, and every diagnosis was of code that was
  not running -- including two of mine, which cost a release built to
  explain a symptom whose cause was already fixed. `DT_UPNEW` is set while
  `/proc/$$/exe -ef "$HIBR"` is false and `dt_bar` draws `GL[reload]` beside
  the bell until a restart clears it, which a restart does by construction.
  **Check which binary is live before diagnosing anything a live session
  reports**: `ls -l /proc/<pid>/exe` says `(deleted)` and
  `/var/log/dpkg.log` says when each version landed. It is one command, and
  not running it cost most of a day.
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
- **A window map's name is global across every app.** Contacts named its
  window table `PW`, which is Control Panel's own: each app overwrote the
  other's state. Before declaring a new `-gA`, grep the desktop for the
  name as a whole word.
- **The kitty protocol has two layers below the text, and a wallpaper wants
  the lower one** (Gitea #175, 0.99.136). A negative z is "drawn under the
  text"; only a z below **INT32_MIN/2 (-1073741824)** is "drawn under cells
  with non-default background colors" -- the protocol's own words. hibr
  placed an under-text picture at `z=-1`, so the desktop painted a window's
  face in a real colour and the terminal composited the wallpaper **on top
  of it**: every window, the menu bar, every dialog and the icons reduced to
  floating glyphs over the picture. `wm/wallpaper.hibr` had always assumed
  the lower layer -- it blanks exactly the cells the picture should show
  through and leaves every pane alone, saying "a cell with a background
  colour paints over a picture the terminal is compositing below the glyphs"
  -- and that assumption was simply never true. It could not have been seen
  before 0.99.134, because until then no picture wallpaper reached a held
  client at all and every desktop is held. Today `cn_imgz` decides: a
  picture under the text goes at `CN_ZWALL`, a window's picture at
  `CN_ZWALL + 1 +` its pane's place in the stack (capped at `CN_ZUNDER`),
  and anything else carries no z.
- **Restart Desktop takes the session's server with it since 0.99.166, and
  the gate that matters is not an identity but a depth.** `dt_restart`
  calls `dt_upsession`, which upgrades the session's own server when it is
  stale (Gitea #198) -- and the hard part was refusing the case that looks
  identical: a desktop opened from a terminal window **inside** another
  session inherits that session's `HIBR_HOLD`, so its name, its program
  (`hold list`'s pid) and the server above it all agree with the real
  thing, and upgrading would act on somebody else's session. What tells
  them apart is how far this process sits below the server -- one hop when
  it is the program, two when the supervisor is, three or four when it is
  a window inside another desktop -- so `dt_holdsrv` leaves both
  `DT_HOLDPROG` and `DT_HOLDHOPS` behind and the gate reads the hops.
  **Before adding a "is this mine" check, ask what the wrong case looks
  like rather than what the right one does**: three of the four gates here
  were refutable by thinking the inherited case through, and only the
  fourth was not. The other one worth keeping: the only unrecoverable
  failure is a module that is **gone** rather than replaced, because the
  exec has already happened when `mod load` fails -- a `(deleted)` mapping
  is apt and is fine, a missing path is `make clean` and is refused.
- **A session outlives the desktop inside it, and keeps the modules it
  started with.** `hold` renders every client from the emulator in its
  **server** process, so a fix in `mods/hold`, `mods/term` or `mods/pty`
  reaches a session only when that *session* is new -- not when the desktop
  restarts, and not when a client re-attaches. `dt_restart` re-execs the
  desktop **inside** that server, which is why the obvious remedy is not one.
  Until 0.99.137 the bar said the opposite by implication: `DT_UPNEW` means
  "a newer hibr is on disk" and a restart clears it, so a person restarts,
  the mark goes, and the old emulator is still there -- worse than silence.
  `DT_UPSESSION` is the separate state, asked independently because the two
  are (a restart makes the desktop current and leaves the session as old as
  it was), and it wears `GL[warn]` rather than `GL[reload]` because it asks
  for a different thing. **The measurement that settles it on any machine**
  is `readlink /proc/<pid>/exe` -- `(deleted)` means the image was
  replaced -- plus the module inodes in `/proc/<pid>/maps` against the
  installed ones, for the process whose `comm` begins `hold:`. Finding that
  process at all is only possible because 0.99.131 gave it a real name:
  `HIBR_HOLD` carries the session's *name* and `hold list` answers a
  **client's** pid, so neither finds the server.
  **The exact comparison is not available, which is worth knowing before
  anyone tries to improve on that marker.** `/proc/<pid>/map_files` is
  `Operation not permitted` without `CAP_SYS_ADMIN` even to `stat`, so the
  content of an inode a process still has mapped cannot be read or hashed
  at all -- measured as the owner's own uid against their own process. And
  an inode comparison answers "was this file replaced", never "did this
  module change": a deb gives every file it ships a new inode on every
  install, and in a build tree every module relinks on a release anyway,
  since `HIBR_VER` lives in a header they all include. So ` (deleted)` in
  the mapping is the honest signal, and its one blind spot is a file
  **rewritten in place**, which keeps its inode -- no package manager does
  that and a build might (Gitea #198, #42, 0.99.170).
- **`/proc/<pid>/environ` of a process this shell has renamed is not its
  environment.** `pt_rename` memsets from `av[0]` to the end of the
  environment block, which is where the variables still are, so every part
  of a desktop reads back as 2,360 lines of nothing -- a grep for `TERM`
  finds no match at all, which reads as the process having no environment
  rather than as the rename having overwritten it. Read the **parent's**
  instead: the shell that started it is not renamed, and that is where
  `TERM=xterm-kitty` and `SSH_CONNECTION` were found while settling #215.
- **A joined display is a display, not a passive observer, so do not attach
  to a session somebody is using.** An unplaced `hold attach -m` from a
  200x60 display turned the owner's three-display session white for as long
  as it stayed (Gitea #482, 2026-11-06): it sits at 0,0, has no wallpaper of
  its own, and the pattern for it was painted over the pictures of all three.
  That is fixed, but every display still changes what the session decides for
  all of them (`dt_size`: edits, descriptors, pixels). What a live Blit desktop
  draws comes from Blit's read-only `GET /v1/surfaces/<id>/cells`, which also
  settled the menu offset of 0.99.457 in one reading. The rest of this entry
  is how #175 was settled on a single display, with its owner's say-so.
- **Diagnose a live session by attaching a second display to it, not by
  building a reproduction -- and `hold attach` without `-m` takes the
  owner's display away.** #175 cost six refuted mechanisms before anything
  was measured on the machine that had the fault: the z, `hold` dropping
  backgrounds, the terminal lacking truecolour backgrounds, stale modules in
  a long-lived session, the screen size, and a resize invalidating the
  pane-ownership map. Every one was reasoned to, reproduced in a harness,
  and refuted -- including a resize "reproduction" that was the probe
  sampling a screen model which had not repainted yet, which looks exactly
  like the bug. What settled it in one reading was `hold attach -m -n probe
  <session>` from a pty and a histogram of the backgrounds actually
  received, with the window open: `#120428` across the Control Panel's
  cells, the owner's own `DT_FACE`, proving the bytes were right and the
  compositing was not. Two things make that cheap and safe: **`-m`**, which
  joins as an extra display where a bare `hold attach` **replaces** the
  one that is there (doing that detached the owner mid-session), and
  attaching at the session's own size from `hold list` so nothing reflows.
  And `hd_dir` keys the socket directory off **`$TMPDIR`**, so a harness
  that gives each run its own will report "no such session" for a session
  that is plainly running.
- **A hash of cell contents cannot tell "unchanged" from "changed to the
  same value", and that is the fourth bug it has cost** (Gitea #172, fixed in
  0.99.135). `cn_imgcheck` drops a region that owns its cells when
  `cn_imgunder(im) != im->under` -- "have the cells I was placed over been
  drawn through" -- which catches every covering thing that is **cells** and
  cannot catch a covering **bitmap**, since a bitmap writes no cells at all.
  The wallpaper picker clears its whole preview box to spaces every frame and
  centres a differently-shaped picture in it, so a region hashed over blank
  cells finds them blank again next frame and looks untouched for ever: two
  live kitty placements, one wide preview and one tall, measured as
  `placements=2 deletes=0` and not settling. The first hypothesis -- that
  nothing rewrote those cells -- was wrong and had to be retracted on the
  ticket; the picker does rewrite them, with the same value. Same blindness
  as #112 (an under-text picture dropped on a frame that painted nothing),
  #118 (a flush with nothing drawn answering about a frame that never
  happened) and #165 (the emulator discarding the `z`). **What makes the fix
  correct is not the hash but the model: the console holds one bitmap per
  cell, so two overlapping pictures is a state it cannot represent.** So
  `cn_image` drops any region its new one overlaps -- between two that own
  their cells **only**, because an under-text picture is below these by
  construction and the first window to show a picture would otherwise undo
  #165 -- using the **placed** rectangle, since a request can be clipped and
  what overlaps is what is on screen.
  Three alternatives died on evidence rather than taste, which is worth
  knowing before anyone reopens it: `img draw` cannot centre in a box ("its
  own resample always stretches to exactly the rows/cols it is given", which
  is why `img size` exists); `dp->image` carries **one** rectangle, so
  passing a box beside the placement is a `dp_api` bump touching every
  caller, which ADR 0037 already refused for a larger win; and a verb for a
  caller to retire its own region is a flag each caller sets, which this file
  already says is the list not to make.
  Two things about testing it. **The regression to measure first is Mail**,
  which draws an inline image per row of a laid-out message into one pane --
  whether two can share a cell was measured through `html lines` (a 5-row
  image at row 2, rows 3-7 its box, the next at row 10: they never touch),
  and had they touched this rule would have shown one picture where a message
  has two. And **a region's own delete is `d=I`**: the `d=A` that every
  console session ends with is `cn_close` taking them all, so counting `a=d`
  made one check pass for the wrong reason and two fail for a wrong one.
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
- **A scheme is honoured by `rd_do`, so anything that opens a path itself is
  blind to one.** `/dev/<name>/…` works "anywhere a filename goes" only
  because almost everything goes through a redirection; `source` opens its
  own file with `fopen`, so `. /dev/archive/b/app.hibr` was
  `No such file or directory` while `read -r l < /dev/archive/b/pic.txt`
  read the archive happily -- which is what made ADR 0041 decide an app is
  a folder of plain files rather than a mounted bundle. `b_src` asks
  `net_sch` since 0.99.140 (ADR 0043), and `BASH_SOURCE` is then the scheme
  path, which names the archive rather than a temporary file.
  **And "a module registered it" is not the boundary, which took a command
  to learn rather than a reading.** The first version of that release gated
  on `sc_find` alone, reasoning that the danger was `/dev/tcp` and its
  siblings, which `net_is` also answers for -- and the **http module
  registers a scheme**, so `. /dev/http/host/port/f.hibr` fetched and ran
  remote code in one word, which is the exact thing excluding `/dev/tcp`
  was written to prevent. The risk was misattributed too: `/dev/tcp/host/80`
  is a bare connection and fetches nothing until a request is written to it,
  where `/dev/http/…` fetches by being opened. So the question is **what a
  scheme's open does**, which only the module knows:
  `hibr_schemef(s, nm, fn, HIBR_SCH_LOCAL)` says it reads something already
  here, `hibr_scheme` claims nothing and therefore means no, and `net_sch`
  asks that flag. A scheme without it is refused **by name** rather than
  falling through to `fopen`, which would report a thing that plainly exists
  as missing. Documenting the hole instead was considered and refused:
  `eval "$(< /dev/http/…)"` was always one line, but `. "$lib"` with an
  injected path going from `No such file or directory` to *running their
  code* is a widening, not a restatement. `HIBR_ABI` did not move --
  `struct scheme` is private to `src/net.c` and the new function is
  additive -- so the only cross-version effect is the new `archive.so`
  needing a shell that exports it, and the package ships both.
  The dry-run refusal lives in `b_src` rather than in `pl_redir`, which
  calls every scheme a *connection* -- true of a socket and wrong about a
  tarball -- and is unreachable today because `mod` and `need` both refuse
  under a plan, so no scheme is ever registered there. **Anything else in
  this tree that opens a path with `fopen` or `open` instead of through a
  redirection has the same blindness**, and whether it should is a decision
  each time rather than a tidy-up.
- **And the sweep for that has one cheap form: `hibr_ret` or `->bind`
  appears in every module file and the count in `src/mod.c` was zero.**
  `mod list` and `mod avail` printed unconditionally, so `x := mod list`
  was empty with status 0 and the table went to standard output -- the
  same two-part failure, found while building a Control Panel pane that
  wanted that answer in a variable (Gitea #205, 0.99.167). `m_putln`
  writes a listing's line to the screen or into a string and `m_bound`
  hands it over without its last newline; the **plain** form is what binds
  whatever stdout is, since the fitted one is laid out for a terminal
  nobody is reading there. `mod avail` prints two calls down, so the
  string is threaded through `m_scan` and `m_probe` with NULL meaning
  "print as before". **Before adding a verb that answers something, grep
  the file it lives in for `bind`** -- a file with no mention of it has
  every verb wrong rather than one.
- **A builtin that answers something fills the result slot and goes quiet
  while one is bound; a bare `printf` is the bug, and it hides by working
  perfectly on a terminal** (Gitea #167, fixed in 0.99.141). `json get` had
  honoured `s->bind` from the start -- fill `RET`, say nothing when a slot
  is bound -- and its four siblings `emit`, `keys`, `len` and `type` printed
  unconditionally, so `j := json emit M` left `j` **empty, with status 0**,
  and wrote the document to standard output: in a full-screen program, into
  the middle of the screen, underneath the console's own cell drawing. That
  is the `:=`-took-nothing-from-a-program trap of 0.99.89 in a different
  hat, and it is the same two-part failure -- a silently empty variable and
  output somewhere nobody asked for -- which is why the guard
  (`tests/203-json-bind.t`) reads **both** halves for each verb separately:
  one verb binding correctly says nothing about the other three, and a check
  that only read the variable would pass a version that still printed.
  Two things to copy when adding a verb. The value bound is the form that
  was *asked for* -- `p := json emit M -p` binds the indented text, since a
  script binding it is usually about to write a file. And a verb with an
  optional out-variable keeps it **and** fills the slot
  (`x := json keys M .a named` sets both), because that is what `get` does
  and a second rule would be one to remember.

- **A pattern search tries ends in place, and asks first whether there is
  anything left to find.** `${s//pat/rep}` copied the rest of the string
  out once per candidate end and matched each copy -- cubic: 16 KB took
  20 s (Gitea #294). `xfind` is bash's method: `*pat*` against what is
  left (`gwrap`, which declines where a star would change the pattern's
  meaning -- a leading `(` becomes `*(`), one end for a pattern of one
  length (`glen`), `memchr` to a literal first byte (`gfirst`), and each
  end tried by writing a NUL into a single copy (`gcut`). `glen` reads a
  bracket with `gbrk`, the scan `gmatch` itself uses, because a length
  counted with a second reading of `[...]` would silently try the wrong
  end and lose matches. bash's quick check is per match, so it is skipped
  for a pattern of one length, where the scan is already linear.

- **`read -t 0` reads nothing, and that was found by a desktop file, not
  a test** (Gitea #306, 0.99.264). It read a whole line into `REPLY` --
  so the obvious "drain what is waiting" loop, `while read -t 0 -u $fd; do
  read -r -u $fd l; done`, threw every other line away -- and `-t` went
  through `atol`, so `read -t 0.5` was a timeout of 0, which the code took
  for "no timeout" and waited for ever. `$!` was never set for a process
  substitution either, so a script could not end the `<(...)` it started.
  All three are bash's and were checked against it, `tests/193-read-timeout.t`.
  The sound layer needed every one of them, which is the argument for
  building the desktop on the shell: the shell's gaps show up as the
  desktop's bugs first.
- **A private PipeWire for a test needs a session bus of its own and no
  system bus.** Started bare in a container, its realtime requests go to
  RTKit over the system bus, RTKit fails, and each request waits out
  D-Bus's 25-second timeout before the PulseAudio socket exists -- which
  reads as the server not starting. With no bus at all it starts in a
  second, but WirePlumber then exits, and `pactl set-default-sink` answers
  "Not supported" from a server that otherwise works. `tests/sound.py`
  runs a `dbus-daemon --session` in the server's own runtime folder and
  points the system bus at nothing: 1.1 s, and everything works.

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

- **An IFS character that is not whitespace ends a field on its own, so two
  in a row are an empty field** (Gitea #317, 0.99.270). hibr collapsed every
  run of IFS characters as if all were blanks, in `read` and in `xsplit`
  alike, so `IFS=: read -ra a <<< ":x:y"` lost its empty first field and
  every field after it moved one place left -- which is how a terse `nmcli`
  line, whose first field is empty for a network not in use, put a signal
  where a network's name belonged. The earlier note that empty
  tab-separated fields collapse is still right, because a tab *is* IFS
  whitespace; a colon or a comma is not. `xifs` is the one splitter for the
  non-whitespace case and `xsplit` keeps its old loop for a whitespace-only
  IFS, the default, so the hot path did not move; `read`'s last variable has
  its own rule (`bi_rdrest`), taken from bash case by case rather than from
  the standard's prose.

- **A signal handler a module installs is inherited by every fork, so its
  cleanup must ask whose terminal it is** (Gitea #320, 0.99.271). The
  console's `cn_onfatal` restored the terminal's modes and left the
  alternate screen in whichever process a fatal signal reached -- a desktop
  job, the login screen's watchdog -- and a background process setting
  terminal modes is stopped by SIGTTOU: two root processes in state T for a
  session's life under Blit, found and reproduced by the Blit side with
  strace (`SIGTERM`, then `ioctl(120, TCSETS)`, then `SIGTTOU`). `cn_pid` is
  who opened the console, and the handler and `cn_close` act only there. A
  check of this has to end a forked child with a signal while the console
  is open; one that only opens and closes the console passes against it.
  Anything else a module does in a handler or a finaliser that reaches
  shared state -- a terminal, a socket, a file a parent owns -- wants the
  same question.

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

- **A setting that forces one answer must not skip the other questions
  asked beside it** (0.99.310). `gx_probe` returned at once when
  `HIBR_GFX` was set, since that is the picture protocol said outright --
  and the same round trip is where a display says it reports the mouse in
  pixels, speaks the kitty keyboard protocol and copies rectangles. Blit
  sets `HIBR_GFX=kitty` for every session, so every Blit display attached
  to a held desktop read as having none of the three, and Hover on Auto
  never came on there. The variable decides pictures; the asking happens
  regardless. `tests/holdpix.py` drives a pixel-reporting terminal with it
  set.

- **A picture that owns its cells cannot share the screen with a window
  above it, so a window's picture goes below the cells** (Gitea #374,
  0.99.312, ADR 0037). Any cell drawn inside an owning picture reads as it
  being drawn through, so a window overlapping one made it a new region
  every frame, deleted before it was sent -- a blank window while anything
  overlapped, which is what the Browser, YouTube and Boxer showed. Cutting
  around the panes above was refused because a shadow, a menu or a note is
  not a pane. On kitty a pane's picture is placed below the cells (since
  refined to `CN_ZWALL + 1 +` its pane's stack place, `cn_imgz`) with its
  cells blanked (`cn_imgblank`), kept by the pane rule alone; the wallpaper
  is at `CN_ZWALL` beneath it, because the layer's threshold is strict and
  there is no z between the old wallpaper and it. The check that names it
  is `tests/kitgfx.py`'s six, which fail against 0.99.311.
- **A day added to an aware datetime in Python keeps the wall clock.**
  `tests/calapp.py` set a reminder due "a day and twelve seconds from now"
  as London's `now + timedelta(days=1)`, which across the October change is
  25 hours, so the reminder a day before the start fell an hour out and the
  check failed every run on that eve, in both halves of a gate (0.99.312).
  The Calendar was right; a test computing a moment does it in UTC.
- **An OSC ends at BEL or at `ESC \`, and a pattern that knows only one
  eats the stream up to the next** (0.99.311). Two bell checks removed every
  OSC with `\x1b\][^\x07]*\x07` before looking for a bell; the day the
  display began asking OSC 22 `?none` -- which ends `ESC \` -- that pattern
  ran from the question to the bell and removed the bell with it, and the
  check read as hold dropping it. Strip `\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)`.

- **A job's pid is not the pid of the command it runs, so a stop is a file,
  not a signal** (Gitea #402, 0.99.371). `dt_job` runs `( ... ) &`, and in
  hibr `$!` names a process whose *child* runs the list -- a `kill` of
  `DTJ[n]["pid"]` ended the wrapper and left `copy run` copying, with a
  `.hibr-part` behind it once the session ended. The copy module checks a
  stop file on the same clock it writes its status, which needs no pid at
  all. Since 0.99.429 (#450) `( list ) &` runs the list in the background
  child itself, so `$!` is the subshell, as in bash -- but the list's own
  commands are still its children, so a stop file is still the clean way
  to end one; and a non-interactive shell's jobs now share its process
  group, so whatever ends the group (timeout, a hangup) ends them too.
- **A press with the drag key is a click until the mouse moves**
  (`DT_ALTPRESS`, 0.99.371). Alt and a press in a window body starts a
  window drag, so before then an alt-click never reached any app; now a
  release where the press was, with no drag report between, goes to the
  app as a press and a release with `alt` in its modifiers. That also means
  an alt-click on a scrollbar or a field reaches `_mouse` rather than the
  widget's own press path -- harmless today, and the place to look if an
  alt-click ever does something odd.
- **`dt_joblast` rereads the whole of a job's output**, so a job that
  reports progress many times a second must not report it there: the copy
  module rewrites a one-line status file instead (written whole, then
  renamed), which the window reads with one `read` a frame.
- **A collision is asked about before anything moves, never in the middle**
  (owner's choice, #402): a question mid-copy would need the job to wait on
  the dialog, and a job cannot be answered. Replace sends the one there to
  the trash first, so it can be put back.

- **An assignment's name ends after its subscripts, not at the first `=`**
  (0.99.400). `ex_asg` split `m["a=b"]=1` at the `=` inside the key, took
  `m["a` as the name and **emptied the whole map** -- found because the
  Shortcuts pane's table of keys lost every entry the moment it reached
  Volume Up, whose key is `mod-=`, and the desktop keys several maps by key
  name (`DT_KEYS` among them). `asg_eq` is the one place that finds the
  name's end, for `ex_asg` and `asg_push` alike; `tests/999-asg-subscript-eq.t`
  compares it with bash. Anything new that splits an assignment word goes
  through it.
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
- **A function that shadows a builtin, to time or log it, breaks every
  `x := builtin ...` behind it** -- a function binds only through `ret`,
  so `t := web open` came back empty and the probe measured a desktop that
  never opened a page. End the wrapper with `ret -k` when the call
  succeeded. And `builtin web` does not reach a module's builtin; `command
  web` does. Both cost a probe each while attributing the Browser's stalls
  (0.99.400), which then came to one line: the sixel palette chosen per
  picture, 600 ms a page -- measured on one `img draw`, the call rather
  than the frame, after three harnesses had failed on their scaffolding.

- **A rule fixed in the console has a twin in hold's emulator, and fixing
  one end turns the other's slip from a blink into a loss.** 0.99.415 made
  the console keep a wallpaper and a full-screen window's picture as two
  regions; hold's emulator still kept one picture per top-left corner
  (`tm_imgkeep`), so it dropped the wallpaper, hold deleted it from the
  display, and the console -- no longer replacing anything itself -- kept
  "keeping" a picture nobody had: `img` read `kept`, never `placed`, and
  the owner's HDMI display stayed black behind its windows (0.99.418).
  Before 0.99.415 the two replaced each other once a second, a blink; after
  it, a loss. Anything the console decides about pictures -- what replaces
  what, what a layer is, when one is gone -- the emulator decides again for
  every display hold serves, and the two must agree; a held check
  (`tests/holdpix.py`'s two pictures at one corner) is the only kind that
  sees both.

- **A display's client is a process of its own, and an upgrade has to reach
  it by name.** Each display's `hold attach` runs in that display's own Blit
  session; until 0.99.472 `hold upgrade` re-exec'd the server alone, so the
  owner's first Steam test had three clients at `/usr/bin/hibr (deleted)`
  dropping `HD_INPUT` and the new frame letter -- no input route, and every
  frame a memfd -- while the desktop ran current code, which is why it looked
  like the window's fault. Since 0.99.472 (#491) the server renews every
  client attached with `-C` (the desktop's `dt_holdgo`): it returns from the
  builtin, the script drops and reloads pty, term and hold from disk, and
  `hold attach -R` takes the same connection over. **Not an exec**, because
  a standby display's loop goes on after the attach; **only the modules are
  new** -- the shell is still the one the display started with, so a fix in
  the core does not reach a display until it attaches again, and neither
  does anything from before 0.99.472. And the exec it does do loses
  everything the old server kept in memory: input routes and where each
  stream's picture is placed both had to be said again from the console's
  side, which never noticed the connection had been replaced -- after any
  upgrade a game kept neither its keys nor its frames. Read every client's
  `/proc/<pid>/exe` and `maps` before diagnosing a held display after one.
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

- **A picture crossing a display's edge is cut, not skipped, and one
  leaving a display loses its placement, not its image** (Gitea #492,
  0.99.473). The owner's tall screen is two Blit sessions, so a window over
  the seam is a picture neither display holds whole, and hold used to send
  it to neither. A kitty placement takes a source rectangle (`x=,y=,w=,h=`
  in the picture's own pixels, `c=,r=` the cells), so each display now gets
  its slice -- the size from the transmission's `s=,v=` or the newest
  frame's header; a sixel and a PNG with no stated size still cannot be
  cut. The other half was worse and older: a picture that left a display
  was deleted there with `d=I`, and **Blit remembers an image deleted
  outright and refuses its frames for good**, so a game moved off a
  display and back stayed black on it -- 2,955 `frame-deleted` refusals on
  the owner's machine. `d=i` removes only the placements; `d=I` is for
  the program deleting the picture, and the client's list keeps an unshown
  picture with a hash of 0 so that later delete still reaches it.
  `tests/holdseam.py`. **The same rule sank `hold upgrade`**: render's
  first-frame wipe was `d=A`, which deletes every image, and a client
  resumed across an upgrade (or re-asked what it draws) gets a first frame
  again -- so after every upgrade every game on every display was refused
  for good and lost its input route. Only a client's first wipe ever is
  `d=A` (`kwonce`, set by `hd_resume`); every later one is `d=a`,
  placements only. `tests/holdrenew.py` checks the bytes. **Anything that
  deletes a kitty image on a Blit display is a decision that it never comes
  back there**; ask whether the session still has it first.

- **A name and an interface are two questions, and `need` asked the first
  for the second** (0.99.475). hibr's `web.so` is *named* web and offers
  nothing; hibr-browser's `webkit.so` *offers* web. `m_need`'s shortcut --
  a loaded module of that name is met -- answered `need web` with Chromium,
  and the autoload index's bsearch landed anywhere in a run of equal
  builtin names, so which one a bare `web` loaded moved with whatever else
  was installed. The index sorts the interface's own provider first now and
  `m_bixprov` gates the shortcut. A module that declares a builtin another
  module also declares is the case to test, with the plain one first on the
  path (`tests/999-mod-twin.t`).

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
- **A moved window's picture is moved, never replaced** (0.99.537, Gitea
  #559). The console matched a picture to its region by rectangle, so a
  window that moved had a "new" picture: a new id, the whole image again
  (a megabyte a step for a page), the old one deleted -- forwarded by hold
  to every display. The terminal dropping the old before the new had
  arrived is the transparent flash during a drag, and the bytes were the
  drag's lag. Now every transmission carries `p=1` and `cn_pset` moves a
  pane's pictures with it (`cn_imgmove`), sent as that placement alone;
  the emulator and hold each carry the move. Three places had to learn
  it, and a check of any one of them alone passes against the others'
  old behaviour: `tests/kitgfx.py` reads the console, `tests/holdpix.py`
  the client.
- **A picture with its own transparency goes above the cells, and the
  emulator took a positive `z` for a picture that owns them** (0.99.535).
  A tray icon on a see-through bar cannot be laid over one colour, so
  `"dpover"` sends it as `f=32` at `z=1` with the cells left as drawn.
  Hold's `tm_imghit` drops whatever a cell is written inside unless the
  picture is under the text, and "under" was read as a negative `z` -- so
  the first bar frame dropped the icon on every held display. Any explicit
  nonzero `z` is kept until deleted now. A fourth kind of picture is a
  fourth answer to "does a cell written inside it mean it has gone", in
  the console **and** in the emulator; `tests/holdpix.py` is where both
  are seen.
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

- **A check that preloads a library never ran under the sanitizers.**
  ASan refuses to start when another library comes before its runtime
  ("ASan runtime does not come first in initial library list"), so
  `tests/desktop.py`'s slow-disk checks, which `LD_PRELOAD` a stand-in for
  `rename`, saw a desktop that never drew -- every wait `None` -- in every
  sanitizer run, and read as the desktop being slow there. It failed the
  same at v0.99.552 as on the day it was found (2026-11-18). A suite that
  preloads adds `verify_asan_link_order=0` to `ASAN_OPTIONS` when that is
  set, and widens its own timing bound there.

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
- **A suite that reads the machine reads whatever else the machine is
  doing.** Every desktop drew an icon per mounted filesystem from the real
  `/proc/mounts`, and a container's bind mount of its storage folder is one
  more ext4 disk -- the drag oracle compared two sessions and differed at
  every step whenever podman ran (#608). `tests/desktop.py` pins
  `DT_MOUNTS`, and `tests/screen.py` pins `DT_BLITCAT` (a missing file, so
  every session draws from the generated table, not the installed Blit's
  catalogue, which lagged 0.3.131 on this box). The product side is #619.
- **Test desktops can outlive their tests, and they cost the box.** 36 held
  `hold:desktop` servers were found running for days, each under a
  `/tmp/hibr-screen-*` scratch folder with no client, together 1.5 of 4
  cores -- enough to fail every timing check in a gate (#622). Before
  believing a gate's timing failures, `uptime` and
  `ss -xlp | grep hibr-screen`; stop only those, by pid, with the owner's
  word.
- **A prefix assignment on a program goes to the program alone**, so
  `HIBR_LOGLEVEL=bad prog` is refused once, by the program, not also by the
  shell starting it (#602 meeting #555; 221-loglevel re-recorded). A prefix
  on a builtin or function sets the shell's own level for that command and
  puts it back (225-loglevel-prefix).
- **A wait on `console key` ends empty on SIGCHLD.** A child's exit is an
  EINTR, which the console answers as "no key" -- so a single long
  `console key 4000` in a process with children returns at once and loses
  nothing but its wait. Wait in a loop of short calls (console.py's fork
  check, 0.99.556), as `console key` returning on a resize already says.
- **A subscript ends at the word's own `]`, never at one its key holds**
  (0.99.560). Every splitter searched the expanded text for the first `]`,
  so `S["$k"]=v` with k holding `] ==>` stored `=> ...]=v` under a key cut
  short, `a[b]c` read back empty, and `v_arr` took any value shaped `[k]=v`
  as a key (`read -a`, `mapfile`, `...rest`, `a=("$x")`). `xsubend` is the
  one rule and `bi_chain` the one scan; `bi_keys` reads text three ways over
  it, and `ex_asg` takes both the keys and the `=` from that same scan. Keys
  are read in place (cut at their `]`, put back by `bi_unkeys`), never
  copied. An assignment marks the `[`/`]` its expansions make
  (`HIBR_XSUB`/`X_MEXP`) only in the parts `w_subx` counted as its target,
  and only when that subscript holds an unquoted expansion. A new path that
  takes `name[sub]` goes through `bi_keys`/`bi_setk`, never a
  `strchr(']')`, and never scans a chain twice. An array literal's keys
  travel beside its values (`v_arrk`), never inside them.
- **An installable's code runs in its own process, so a session cannot reach
  it** (0.99.560, ADR 0050). Sourcing an installable's file in a desktop
  session is reading it -- registered, then run in a process of its own --
  and a registration typed into the session text, with no file the desktop
  read behind it, is refused (`refused:`). So a test that sets or reads an
  app's globals from the session, or calls its functions there, tests
  nothing: it goes through the window as a person does (keys, clicks, menu
  rows, the open argument), through the seam (`dt_instcall`), or, for a
  function's own logic, through a plain `hibr -c` with no desktop loaded,
  where sourcing is ordinary. `screen.install` places entries the way
  `catalogue install` does (`local=` for a working tree) and
  `screen.Panel` drives a pane; `TW_CMD` is gone -- a terminal's command is
  its window's open argument.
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

## Testing discipline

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

## Open items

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
