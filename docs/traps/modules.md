# Modules: faults already met

Here: loading, interfaces, names, what a module must not do. Search for the word you are working on.

- **A descriptor lives inside the object, so read it before dlclose.**
  `mod drop all` logged `m->m->nm` after unmapping the module and segfaulted.
  Take a copy of anything needed from the descriptor first.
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
- **The `sc_` prefix is `net.c`'s.** The display module is `cn_` now and was
  `scr_` before that, because
  `src/net.c` already exports `sc_find` and `sc_fini` for schemes — and
  `sc_fini(sh *)` is exactly the signature a module finaliser has, so a screen
  module calling its own `sc_fini` would have been silently bound to the
  shell's scheme cleanup. Nothing would crash; the terminal would simply never
  be put back. This is the `m_drop` trap below, found a second time, which is
  why the check belongs in the build habit and not in memory.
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
- **A module that returns many rows builds the map itself.** `hibr_setp`
  walks from the root for every field it sets, and a map is a list, so
  filling `RET` row by row is quadratic: `csv read` of 50,000 rows took
  three and a half minutes that way. It declares `v_find` (as db declares
  `v_path`) and links each row's entries as it reads them, with a pointer
  kept at the end: 0.24 s. Anything returning a large map should do the
  same -- maps are indexed since 0.99.74 (Gitea #73), so `hibr_setp` is no
  longer quadratic, but building the map directly is still the cheaper way.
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

---

[← the subjects](README.md) · [← documentation index](../README.md)
- **A connection used again must not be a function's standard input or
  output** (webserve's `keep.c`): one stray `echo` or `cat` would write into
  the next answer or read the next request.
