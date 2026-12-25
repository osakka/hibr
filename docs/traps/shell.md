# The shell in C: faults already met

Here: the core: expansion, signals and children, arithmetic, builtins, and what a script meets of them. Search for the word you are working on.

- **Flush stdio around every fork and redirection** (`fflush(0)`), or buffered
  output is duplicated or reordered across processes.
- **Bound recursion**: parser `HIBR_DEPTH`, arithmetic `HIBR_AXDEPTH`, `[[ ]]`
  grouping. Deep input must produce an error, never a stack overflow.
- **`printf` widths** must size the buffer (`%02000d` overflowed once).
- **tcc cannot parse glibc `regex.h`** — use `include/re.h`. And since
  `re.h` declares the C library's types by hand, it has to declare *each*
  library's: `regoff_t` is an `int` on glibc and 64 bits on macOS, and
  declaring glibc's everywhere made every regex capture on a Mac overrun its
  array -- `match` hung and `rsub` crashed, and the desktop froze on closing
  any window, since a pressed close button's colour goes through `match`.
  `src/recheck.c` asserts `re.h` against the real `<regex.h>` wherever the
  compiler can read it (not tcc), so a wrong width fails the build.
- **The prompt hook must save and restore shell state.** `pr_hook` runs a
  command between two user commands, so `st`, `stop`, `intry`, `bind`, `xerr`,
  `brk`, `cont` and `ret` are all saved and put back; otherwise a `fail` in a
  prompt function silently swallows the next command. It sets `bind` only for
  builtins, never for functions, matching `ex_cmd`.
- **The hook's result is final text.** It never goes back through `pr_esc` or
  `xone`, or a `$` in a branch name would be expanded.
- **Object names are not verified.** Nothing recomputes the SHA-1 of what it
  reads, the same as git on a normal read; a damaged object is caught by
  inflate failing or by a header that does not parse.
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
- **A tool that writes to standard output must be plain in a pipe.** The cat
  module decides everything on `isatty(1)`: in a pipe it is byte-identical to
  `/bin/cat`, including `-n` and `-A`, which must produce GNU's bytes and not a
  nicer version of them. `tests/650-cat.t` compares against `/bin/cat` itself
  rather than against bash, because bash's `cat` *is* `/bin/cat`. The fast path
  (`ct_raw`) never looks at a byte, which is why 100 MB costs 15 ms against
  `/bin/cat`'s 14; anything that inspects content has to stay off it.
- **tcc accepts a newline inside a string literal; gcc does not.** A generated
  edit put one there and `make` was clean, because tcc is the default. Anything
  editing source mechanically wants a `gcc -fsyntax-only` pass as well, which
  is cheap and catches what tcc waves through.
- **`declare` speaks the shell's own type names.** `declare -i` is bash's, and
  coerces: garbage becomes 0. `declare int x` is ours, and validates with the
  same `ty_ok` that checks typed function parameters, so a bad value fails
  loudly and stops. Do not make the typed form evaluate arithmetic first --
  that was tried, and `n=abc` quietly became 0 again, which is the behaviour
  the typed form exists to avoid.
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
- **`local a=$1 b=${M[$a]...}` cannot see `a`.** `local`'s own arguments are
  all expanded before it runs, so the name being declared is not set yet --
  which bash does too, and which has now cost three separate afternoons in
  this desktop because a map lookup keyed on the id makes it silent rather
  than empty-looking. Declare the id, then read the map on the next line.
- **`:=` binds into a subscripted target too.** `m[$i]["k"] := f` works, and
  it has to: nested maps and result slots are both hibr's own, and a script
  that could not put a function's result in a map without a temporary
  variable was two features that did not compose. A plain name still binds
  straight from `n->s` with no expansion, because that is every `:=` in a
  tight loop; a subscripted one is kept as a word in `n->bw` and goes through
  `xone_q` and `bi_keys`, so a quoted key stays literal. That field is why
  the ABI went to 14.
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
- **The shell must not reap children it did not start.** `waitpid(-1, …)`
  collects anything, and `jc_poll` then threw away the status of any pid it
  did not recognise — so every program the pty module ran reported exit 0,
  plausibly. Job control now waits on each job's own process group, and
  `jc_anyone` does the same for `wait` and `wait -n`. Whatever forked a child
  is the thing entitled to its status.
- **`unset 'm[$k]'` is bash's idiom and the wrong one here.** In hibr a quoted
  subscript is a literal key, so that removes a key named `$k`. Write
  `unset m["$k"]`: the variable is expanded and the key is still literal.
- **An ignored signal survives `exec`.** The hold server ignores `SIGHUP`
  so a logout cannot end it, and every program it started inherited the
  ignore: a held shell behaved as if run under `nohup`, and `sleep`s outlived
  `hold kill`. The pty module's child now puts `SIGHUP`, `SIGTTIN` and
  `SIGTTOU` back to the default along with the rest.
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
- **`?=` in a Makefile cannot override a built-in variable's default.**
  `CC`, `CFLAGS` and the rest already have a value from make's own implicit
  rules before the makefile is even read, so `CC ?= tcc` sees `CC` as
  already set (to make's own `cc`) and never fires -- silently building
  with `cc` everywhere, which happened to look like nothing was wrong until
  a platform where `cc` and `tcc` disagree. `$(origin CC)` tells the
  difference: `default` means nobody set it, and only then should a
  platform-specific fallback replace it, so an explicit `make CC=...` or
  `CC=...` in the environment still wins.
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
- **RANDOM and SECONDS are computed, and an assignment must not store
  them.** `hibr_set` hands `RANDOM=n` and `SECONDS=n` to `v_dyn`, which
  seeds the generator or moves the count's start, as bash does. Stored as
  plain variables they shadowed the computed ones and read the same value
  for ever -- which is what made a seeded Minesweeper test impossible. The
  gate is the name's first letter (R, S or E), so an ordinary assignment
  pays one comparison.
- **A key with a dash in it is arithmetic when unquoted.** `DT_KEYHELD[alt-c]`
  (a map since gone) was `alt` minus `c`, key 0, so the three alt keys the
  desktop kept were all stored as one entry named 0 and never refused -- and
  `DT_KEYHELD[$knorm]` with `ctrl-\` was a syntax error. Every subscript that
  is a name, a key or anything with a dash is quoted: `DT_KEYS["$an"]`,
  `["$knorm"]`. This is
  the unquoted-subscript trap above again, in a table whose keys are all
  dashed.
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
- **`$*` and `[*]` join with IFS's first character, not a space.** hibr
  joined every one with a space until 0.87, so `local IFS=$'\t';
  s="${a[*]}"` silently gave a space-joined string, and a strict desktop
  file that keeps a word list as a tab-joined string to split later with
  `IFS=$'\t' read -ra` got one word back. `xsep` decides the separator, and
  `xstar` tells `[*]` from `[@]` by the subscript `xkeys` leaves past `nk`.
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
- **An arithmetic error in an expansion ends a non-interactive script**, as
  in bash, and `s->xerr == 2` is what marks one (1 is `failglob`, which only
  skips the command). `(( ))` and `let` clear it and fail with status 1;
  `try` keeps it to the command. The desktop is one non-interactive script,
  so an app that evaluates something which may not be an expression must use
  `(( v = expr, 1 ))` or `try`, never a bare `$(( ))`: the calculator did, and
  a malformed sum ended the desktop.
- **A strict file does not split.** `for p in $list` over a
  space-separated string is one word, the whole string, in every desktop
  file -- the workspaces' first switch dropped no pane at all, because
  `console pane drop "w1 w2"` names no pane, and nothing errored. Split
  with `read -ra arr <<< "$list"` and loop over `"${arr[@]}"`, as the rest
  of the desktop does.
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
- **A player with sound holds its clock until the sound has started.**
  After a seek or a pause the wall clock used to run on until the first
  slice reached the device, and the sound's clock then took over behind it
  -- under load the position jumped back by however late the sound was.
  `mv_clocklk` returns the start time unchanged until `haveclock`; only a
  player with no sound at all runs on the wall clock.
- **A copied map keeps its JSON types.** `m_clone` and `v_copy`, which
  `:=` uses to take a map out of `$RET`, dropped every entry's `ty`, so
  `r := f` where `f` built JSON gave back numbers as strings -- found when
  `db query` results did it. A new way of copying a variable or an entry
  must copy `ty` as well as the text and the map.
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
- **`:=` into a subscripted target copies a map result.** `ML["$acct"] :=
  db query "$h"` used to keep only the scalar, so the Mail app synced four
  messages and listed none. `ex_bind` calls `v_copyp`, which sets the entry
  and then clones `RET`'s map under it, JSON types and all; `v_setp` frees
  whatever map was there first, so binding a map over a map does not leak
  (`tests/995-bind-map.t`, leak-checked).
- **Tab is IFS whitespace, so empty tab-separated fields collapse.**
  `IFS=$'\t' read -r op fold uid arg` on `sent<TAB><TAB><TAB>file` puts the
  file in `fold`. Write a queue line with no empty middle field, or split it
  some other way; a trailing empty field is harmless. The same rule is why
  `IFS=$'\n' read -d '' -ra` drops blank lines -- `mapfile -t` keeps them,
  and a message quoted without its blank lines has no paragraphs.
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
- **A list of names a person chose is kept tab-separated.**
  `DT_PIMSERVERS` holds the Network Servers chosen for calendars and
  contacts, and a server's name may have a space in it -- the account
  trap above, again.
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
- **An assignment's name ends after its subscripts, not at the first `=`**
  (0.99.400). `ex_asg` split `m["a=b"]=1` at the `=` inside the key, took
  `m["a` as the name and **emptied the whole map** -- found because the
  Shortcuts pane's table of keys lost every entry the moment it reached
  Volume Up, whose key is `mod-=`, and the desktop keys several maps by key
  name (`DT_KEYS` among them). `asg_eq` is the one place that finds the
  name's end, for `ex_asg` and `asg_push` alike; `tests/999-asg-subscript-eq.t`
  compares it with bash. Anything new that splits an assignment word goes
  through it.
- **A function that shadows a builtin, to time or log it, breaks every
  `x := builtin ...` behind it** -- a function binds only through `ret`,
  so `t := web open` came back empty and the probe measured a desktop that
  never opened a page. End the wrapper with `ret -k` when the call
  succeeded. And `builtin web` does not reach a module's builtin; `command
  web` does. Both cost a probe each while attributing the Browser's stalls
  (0.99.400), which then came to one line: the sixel palette chosen per
  picture, 600 ms a page -- measured on one `img draw`, the call rather
  than the frame, after three harnesses had failed on their scaffolding.
- **A prefix assignment on a program goes to the program alone**, so
  `HIBR_LOGLEVEL=bad prog` is refused once, by the program, not also by the
  shell starting it (#602 meeting #555; 221-loglevel re-recorded). A prefix
  on a builtin or function sets the shell's own level for that command and
  puts it back (225-loglevel-prefix).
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
- **`xm` does not zero, so every record it returns must be.** `var` and `ent`
  crash outright on an uninitialised map pointer, which is how this was first
  found; a plain struct fails quietly instead. The pty module set five of its
  eight fields and inherited `done` and `st` from the freed record malloc
  handed back, so every child reported the *previous* child's exit status and
  looked plausible doing it. `memset(p, 0, sizeof *p)` after every `xm` of a
  record.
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
- **A list of shell tokens belongs in an array, not a string.** `CALC_KEYS`
  held the keypad as a string and `for k in $CALC_KEYS` globbed the `*` and
  the parentheses, so the calculator drew a directory listing where its
  operators should have been.
- **The expansion arena keeps a few released blocks.** `ar_rel` used to `free`
  every block past the mark, so once the base block filled, every command
  malloced a block and freed it again -- three of each per loop iteration.
  `ar_drop` now keeps up to `HIBR_ARKEEP` blocks of the standard size for the
  next command and frees anything larger, which costs about 36 kB of resident
  memory and bought 5%. `ar_free` and `ar_reset` must both drain that list.

---

[← the subjects](README.md) · [← documentation index](../README.md)
