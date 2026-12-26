# Packages and the catalogue: faults already met

Here: what is installed, where it lands, how it is updated. Search for the word you are working on.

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
- **An update is noticed with `[ /proc/$$/exe -ef "$HIBR" ]`.** apt replaces
  the binary, so the running image's exe no longer is `$HIBR`. A timestamp
  is wrong both ways: dpkg keeps the build's mtime, which can be older than
  a desktop started between build and install.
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
- **A table made from the tree must not take in what lies beside it** (0.99.632).
  `tools/appstate.py` read `~/hibr-apps` as well, and a run with an old Messenger
  there wrote it into `mirrors.hibr`: "known", and told only what the old copy
  read. Nothing here failed; its own tests did, a day later. What another
  repository releases is never written down in this one: `tests/934`.

---

[← the subjects](README.md) · [← documentation index](../README.md)
