# Held sessions: faults already met

Here: detaching, displays, restart, the supervisor. Search for the word you are working on.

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
- **The login screen ends after every session, as root.** pam_systemd
  moves whatever calls `pam_open_session` into the new session's scope --
  the screen itself -- and logind refuses a second session to a caller
  already in one ("Not creating session"), so a screen that looped would
  run the next person inside the first person's session, with no session
  or runtime directory of their own. systemd's `Restart=always` starts a
  clean one; only a trial run (not root) loops.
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

---

[← the subjects](README.md) · [← documentation index](../README.md)
