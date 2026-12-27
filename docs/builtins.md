# Builtins

Every builtin the shell carries, and the ones its modules add, listed under
[Modules](#modules). `help` lists the shell's own set at runtime, `mod avail`
names each module's, and `type name` says what a name resolves to.

Builtins marked **[hibr]** have no bash equivalent, or differ from it on
purpose. Everything else behaves as bash does unless the entry says otherwise.

- [Running things](#running-things) · [Variables](#variables) ·
  [Text and data](#text-and-data) · [Conditions and flow](#conditions-and-flow)
- [Jobs and processes](#jobs-and-processes) · [Files and directories](#files-and-directories)
- [Networking](#networking) · [Command-line arguments](#command-line-arguments)
- [Modules](#modules) · [Interactive](#interactive)

## Running things

| builtin | synopsis |
|---|---|
| `:` | succeed, doing nothing |
| `true` / `false` | succeed / fail |
| `exit [n]` | leave the shell with status `n`, or the last status |
| `eval word…` | join the words and run the result as a command |
| `exec [-cl] [-a name] [cmd]` | replace the shell with `cmd`; with none, apply the redirections permanently. `-a` gives the program `name` as its `$0`, `-l` puts a dash before it (a login shell), `-c` gives it no environment -- as in bash. A program that cannot be run ends a non-interactive shell, 127 when missing and 126 when not executable, unless `shopt -s execfail` |
| `source f [args…]` / `. f [args…]` | run `f` in this shell; extra arguments become its positional parameters |
| `command [-p] name args…` | run `name` ignoring functions and aliases |
| `command -v name` | print how `name` would resolve; status 1 if it would not |
| `command -V name` | the same, in a sentence |
| `builtin name args…` | run the builtin `name`, ignoring a function of that name |
| `type name…` | say whether each name is a shell keyword, a function, a module builtin, a shell builtin or a program, and where; it takes no options, and an alias is not one of its answers -- `command -v` names an alias |
| `help` | list every builtin with a one-line description |
| `time [-p] pipeline` | not a builtin: a reserved word, as in bash, so it times the whole pipeline after it -- `time { a; b; }` and `time a \| b` included -- and writes `real`, `user` and `sys` to standard error in bash's format, or as `TIMEFORMAT` says, or POSIX's with `-p`; `command time` and `\time` reach a program of that name. See [the grammar](grammar.md#reserved-words) |
| `times` | the shell's own user and system time, then its children's, as bash prints them (`0m0.004s 0m0.001s`, two lines); children are those already waited for. Bound with `:=`, the same two lines fill the slot and nothing is printed |
| `slowest start [ms]` / `slowest on [ms]` / `slowest off` / `slowest [all]` | **[hibr]** a watch on every command's own time, for naming the call that held a script: `start` arms it and forgets both records, `on` forgets only the inner one, `off` disarms it. `slowest` answers the slowest command since `on`, `slowest all` the slowest since `start`, as `ms count cpu where what`, tab-separated: `count` is the commands that took `ms` (default 50) or more, `cpu` the milliseconds the shell's own thread was on the processor since then (a module's threads, such as a decoder's, are not counted) (`-` read from a forked child such as `$( )`, whose clock starts again; read it with `:=`), `where` is `file:line`, and `what` is the command and its verb, never an argument. While armed and with no command slow, the answer is `0 0 cpu` and two empty fields. A command's own time leaves out what ran inside it, so `eval` and a function name what they ran. What is not timed: a function call itself, a pipeline's or a `( )`'s wait as a whole (the commands inside each child are their own), and the expansions of a loop's or a `case`'s header. Unarmed it costs 11 instructions a command, armed about 135. The desktop names the slowest call this way in every `held:` and `slow:` line |
| `let expr…` | evaluate arithmetic; the status is 0 when the last value is non-zero |
| `title [-s short] name…` | **[hibr]** rename the running process. `name…` is the sentence `ps` shows; `-s` is the name the *kernel* keeps (`/proc/pid/comm`), which is 15 usable bytes and what `top`, htop's default column, `pgrep` and `killall` read -- so it is role-first, short, and holds no brackets, since `ps` wraps a defunct process's own name in brackets. Without `-s` the long name is truncated to fit there, which is what every caller got before 0.99.131. A shell also wears `HIBR_PROCTITLE` and `HIBR_PROCNAME` from its environment at startup, and removes both as it does, so a parent can name the shell it starts without those names reaching anything the shell itself goes on to run -- which is how the desktop names each terminal window's own shell |

`source` restores the caller's positional parameters afterwards. With no extra
arguments the sourced file inherits them, and a `shift` inside leaks, as in bash.
A name with no slash in it is looked up on `PATH` first -- any readable file
there, executable or not -- and then in the current directory, as bash does
with `sourcepath` on (always, here). So a folder of files that only define
functions, put on `PATH`, is a library: `. mylib`. `$BASH_SOURCE` inside it is
the path it was found at.

**[hibr]** It also reads a **scheme whose module says it reads something
already on this machine**, so a library can live inside a tarball rather
than beside it -- see
[0043](adr/0043-source-honours-a-local-scheme.md):

<!-- setup
mkdir -p lib && printf 'greet() { echo "hello, from $BASH_SOURCE"; }\n' > lib/greet.hibr
tar cf lib.tar lib
-->
```sh
need archive
archive open b lib.tar
. /dev/archive/b/lib/greet.hibr
greet
archive close b
```

```output
hello, from /dev/archive/b/lib/greet.hibr
```

`$BASH_SOURCE` is the scheme path, which names the archive the code came
from.

Every other scheme is refused, and that is the whole of the rule: `source`
runs what it reads, so a scheme that fetches by being opened -- the `http`
module's -- would make it a one-word way to run code off the network. A
module declares itself with `hibr_schemef(s, nm, fn, HIBR_SCH_LOCAL)`;
`hibr_scheme` claims nothing, so the default is refusal, and the refusal
says why rather than reporting a thing that exists as missing:

```sh
need http
. /dev/http/127.0.0.1/9/x.hibr
```

```output
hibr: source: /dev/http/127.0.0.1/9/x.hibr: the http scheme may connect, and source runs what it reads
```

`/dev/tcp`, `/dev/udp`, `/dev/tls` and `/dev/unix` are not schemes a module
registered at all, so they are left to `fopen`, which says what it always
said.

```sh
. /dev/tcp/example.com/80
```

```output
hibr: source: /dev/tcp/example.com/80: No such file or directory
```

## Variables

| builtin | synopsis |
|---|---|
| `declare [-aAgilnprux] [+ilnux] [type] [name[=v]…]` | declare variables and attributes; `+` takes one off; a type name (`int`, `str`, `arr`, `map`, …) counts only when a name follows it |
| `declare -f [name…]` / `declare -F [name…]` | print functions as written, or list their names |
| `typeset …` | the same builtin under its other name |
| `readonly [-aAfp] [--] [name[=v]…]` | make variables readonly, or list the ones that are; `-f` makes functions readonly, so they can be neither defined again nor unset |
| `local name[=v]…` | declare function-local variables; given a flag first (`local -a x`, `local -A m`, `local -i n`) it takes `declare`'s flags, and is still local |
| `export [-p] [-n] [name[=v]…]` | mark variables for export; `-p` lists them; `-n` takes them out of the environment and keeps their values |
| `unset [-f\|-v] [-n] [--] name…` | remove variables, array elements or functions: `-v` only a variable, `-f` only a function, and with neither the variable, or the function when no variable has that name -- never both; a nameref is followed to what it names, and `-n` removes the nameref itself (and nothing, for a name that is not one); a readonly variable is refused with status 1, and so is a name that is not an identifier under `-v`, as in bash |
| | `unset a[1]`, `a[-1]` and `h["a-b"]` all reach what they name |
| `set [-/+flags] [--] [args…]` | set options, or replace the positional parameters; letters bundle (`set -ex`) and `hibr` takes the same ones on its command line: `-e` errexit, `-f` noglob (a word with pattern characters stays the word), `-u` nounset, `-x` xtrace, `-C` noclobber, `-H` histexpand, `-S` strict, `-n` noexec, `-a` allexport (every variable assigned is exported), and `-B`, `-h` accepted as always on; **[hibr]** `-d level` sets the log level, the same setting as `HIBR_LOGLEVEL` (see [the language guide](language.md#everything-you-expect-from-a-shell)); an `o` in a bundle takes the next word (`set -eo nounset`), and `set -` alone ends the options and turns xtrace off |
| `set` | list every variable, then every function, in a form that reads back in |
| `set -o` / `set +o` | every option as a table, or as the `set -o`/`set +o` lines that put it back |
| `shopt [-s\|-u\|-q\|-p] [name…]` | read or set shell options; `-p` prints the `shopt -s`/`-u` lines that put them back |
| `strict [off] [functions\|vars\|expansion…]` / `strict -p` | **[hibr]** refuse, in the file that runs it, what is usually a mistake: a function defined twice in it, a function creating a global without `local`, an expansion that splits -- see [0023](adr/0023-strict-is-per-file.md) |
| `shift [n]` | drop the first `n` positional parameters |
| `read [-rs] [-p s] [-n k] [-N k] [-d c] [-t s] [-u fd] [-a arr] [name…]` | read one line; without `-r` a backslash quotes the next character -- the backslash goes and the character is never a field separator -- a backslash before a newline joins the next line on, and one at the very end of input is dropped, as in bash; `-r` takes every byte as it is; `-n` stops at `k` characters *or* the delimiter, whichever comes first, and `-N` takes exactly `k` and splits nothing, both counting what is left once backslashes are taken out; `-t` bounds the whole read at that many seconds, fractions too, as bash's does -- 142 when it runs out, with whatever had arrived kept in the variable, or the names emptied when nothing had -- and `-t 0` reads nothing at all, only saying whether input is waiting, as in bash; the bound holds on a descriptor that never ends, such as `/dev/zero`; a NUL byte in the input is dropped, as bash drops it; from a datagram socket (`/dev/udp`) it takes a datagram at a time and the rest of one past the delimiter or count is lost ([ADR 0051](adr/0051-read-takes-a-datagram-whole.md)); a name may be subscripted, as in `read h[k]` |
| `mapfile` / `readarray [-t] [-n k] [-s k] [-O k] [-d c] [-u fd] [arr]` | read lines into an array |
| `getopts optstring name [args…]` | parse option letters, one call at a time |

`declare` takes bash's flags — `-i` integer, `-l` and `-u` lower and upper
cased on assignment, `-r` readonly, `-x` export, `-a` and `-A` map (the same map
either way, but a `-A` array takes every subscript as a literal key, as
bash's associative arrays do), `-n` nameref, `-p` print, `-g` global — and **[hibr]** accepts one of the shell's own type names in their place:

```sh
declare -i n;   n=abc; echo "n=$n"   # bash's: coerces
declare num f=1.5;     echo "f=$f"   # also path, str, arr, map, any
declare int m;  m=abc                # ours: refuses, and stops the script
echo never
```

```output
n=0
f=1.5
hibr: m: declared int, got 'abc'
```

A flagged `-i` coerces; a declared type *validates*, with the same check that
guards typed function parameters. Inside a function `declare` is local unless
`-g` is given.

`set` with no arguments, `declare -p`, `export -p` and `readonly -p` list
variables **sorted by name**, each in a form that reads back in, as bash's
do. That form is bash's own quoting: `declare -p` writes `"…"` with `\"`,
`\$`, `` \` `` and `\\` escaped, `set` writes a value bare when it is safe
and `'…'` when it is not, and either writes `$'…'` for a control character.
An array or a map shows its contents. **[hibr]** A map holding maps has no
bash syntax, so it is the declaration and then one assignment a line, which
hibr reads back:

```sh
a=(1 "two words")
declare -A m=([k]=v)
declare -A n=(); n["a"]["b"]="deep"
x='q"$z'
declare -p a m n x
set | grep -E '^(a|x)='
```

```output
declare -a a=([0]="1" [1]="two words")
declare -A m=([k]="v" )
declare -A n=()
n["a"]["b"]="deep"
declare -- x="q\"\$z"
a=([0]="1" [1]="two words")
x='q"$z'
```

So `eval "$(declare -p m)"` puts a variable back, attributes and all, in
this shell or a new one. Two things do not come back: an **empty** map
inside a map, which has no assignment to be written as and is left out,
and the JSON types of values `json parse` made, which `declare -p` writes
as text -- `json emit` is the form that keeps them. `set` does not list
aliases, as bash's does not; `alias` does. Each listing fills a bound slot
instead of printing, so `s := declare -p m` holds it.

**[hibr]** `shopt` and `set -o` are **one namespace**: `set -o nullglob` and
`shopt -s errexit` both work, where bash rejects each. `shopt` alone lists
everything. Since 0.99.122 the **command line** is in that namespace too:
every short option `set` takes, `hibr` takes at startup, bundled or not and
in the `+` form -- `hibr -x script`, `hibr -ex script`, `hibr -o errexit -c
'…'` -- read by the same code, so the two spellings cannot drift apart. With
them, `-i` makes a shell interactive whether or not standard input is a
terminal, and `-s` reads commands from standard input with whatever follows
as the positional parameters, so a name there is `$1` and never a file to
open. `$-` is the letters of the options now on, then `i`, then `c` or `s`
for how the shell was started: `case $- in *i*) …` is the question
`/etc/skel/.bashrc` asks, and it is answered here now. Options that cannot move — `extglob`, `globstar`,
`expand_aliases`, `sourcepath` always on — say so rather than appearing to
succeed. `pipefail` is bash's: a pipeline's status is its rightmost stage
that failed, or 0 when none did. See [0017](adr/0017-one-namespace-for-options.md).
**[hibr]** `set -o checkfirst`, or `hibr --checkfirst`, parses a whole
script, `-c` text, standard input or sourced file before running any of it,
so one that does not parse runs nothing; without it each command runs as it
is read, as in bash. `eval`, traps and `$(…)` always run as read -- see
[0026](adr/0026-a-script-runs-as-it-is-read.md).
**[hibr]** `set -o keepgoing` makes an arithmetic error, or nesting too
deep, fail only the command it happened in -- as it does inside `try` --
where by default, as in bash, it ends a non-interactive script. A long-lived
script that runs other people's code, such as the desktop, turns it on.
**[hibr]** `set -o logtime` puts the local time in front of each of the
shell's own diagnostics, as RFC 3339 (`2026-10-21T09:19:34+01:00 hibr: x:
command not found`), for an error log read later. Subshells and `$(…)`
keep it; agent mode's JSON is never stamped. The desktop turns it on for
`desktop.log`.
**[hibr]** `set -o agent`, or `hibr --agent`, is agent mode: errors as JSON
lines, `nounset`, `strict` and `checkfirst` on, no terminal on standard input, and
`HIBR_TIMEOUT` bounding each foreground process -- see
[0025](adr/0025-agent-mode.md). `hibr --explain script` parses without
running and names common mistakes, one per line -- see
[the language guide](language.md#explaining-a-script). `hibr --plan script`
follows the script but refuses and lists every write, connection and
program not known to only read -- see [a dry run](language.md#a-dry-run).

## Text and data

All of them work in the shell's own process. No pipeline, no fork.

| builtin | synopsis |
|---|---|
| `str op args…` | **[hibr]** `len width upper lower trim slice index replace split join pad starts ends contains repeat` |
| `arr op var args…` | **[hibr]** `len push pop sort uniq reverse contains map filter` |
| `json op var args…` | **[hibr]** `parse get set emit keys len type` |
| `match [-i] [-a] subject pattern [var]` | **[hibr]** match a regex, groups land in `M` |
| `rsub [-i] [-g] subject pattern replacement [var]` | **[hibr]** substitute regex matches |
| `printf [-v var] fmt [args…]` | formatted output, including `%b`, `%q`, `%(fmt)T` and a `*` width or precision taken from the next argument; `-v` puts the result in `var` instead of printing it; an argument that is not a number says so and fails, as in bash |
| `echo [-n] [-e] [-E] args…` | write arguments |

<!-- setup
body='{"items":[{"name":"hibr"}]}'
line=port=8080
-->
```sh
str upper hello                      # prints, and fills $RET
json parse cfg "$body"               # a document becomes a nested map
echo "${cfg[items][0][name]}"        # read it with ordinary subscripts
match "$line" '^([a-z]+)=([0-9]+)$'
echo "${M[1]} ${M[2]}"
```

```output
HELLO
hibr
port 8080
```

Every operation of each, with examples, is in
[Text, regex and JSON](data.md); whole tasks built out of them are in the
[cookbook](cookbook.md).

## Conditions and flow

| builtin | synopsis |
|---|---|
| `test expr` / `[ expr ]` | evaluate a conditional expression; `-eq` and its kin take integers as bash does -- blanks and a sign, decimal digits -- and anything else is "integer expression expected" with status 2; `==` is `=`, and `-v name` (with a subscript too) asks whether it is set |
| `break [n]` | leave `n` enclosing loops of this function; outside a loop, an error with status 0 and nothing left |
| `continue [n]` | restart the `n`th enclosing loop; outside a loop, the same as `break` |
| `return [n]` | return from a function or sourced file with status `n`; anywhere else, an error with status 2 |
| `ret [value…]`, `ret -k` | **[hibr]** produce a value and return; `ret -k` returns what the slot holds now -- what the last command left, a map or list and its types included -- as this function's own, which is how a wrapper passes on a builtin's or another function's result; outside a function or sourced file, an error with status 2 |
| `try cmd args…` | **[hibr]** run `cmd`, catching failure instead of propagating it |
| `fail msg…` | **[hibr]** report a failure with a message |

**[hibr]** `ret` does not print. It fills the result slot, which `:=` binds --
and for a program, which has no slot, `:=` takes its standard output instead.
A function that never calls `ret` binds nothing, as a program that prints
nothing does (since 0.99.370; before, it bound whatever its last command
left in the slot). When that last command did leave something, the function
is named once on standard error, since a script written for the old rule
reads empty now: end it with `ret VALUE`, or with `ret -k` to pass on what
it has. `hibr --explain` names it too (`bind-no-ret`).

```sh
fn add(int a, int b) -> int { ret $((a + b)); }
sum := add 2 3          # no subshell, no fork
echo "$sum"
```

```output
5
```

`try` catches a failure and leaves the details in `$ERR`, `$ERRMSG` and
`$ERRSTATUS`. See [0005](adr/0005-results-travel-in-a-slot.md) and
[The language](language.md).

## Jobs and processes

| builtin | synopsis |
|---|---|
| `jobs` | list active jobs |
| `fg [%job]` / `bg [%job]` | resume a job in the foreground or background |
| `wait [%job\|pid ...]` | wait for jobs to finish: with none, for all of them, answering 0; with several, for each, answering the last one's status; 127 for a pid that is not a child; a trapped signal ends the wait with 128 plus its number |
| `wait -n [-p var]` | wait for the next one, and name which it was |
| `wait -p var pid…` | wait for every one, answering the last one's status, and name the last in `var`, as bash does |
| `kill [-sig\|-s sig\|-n num] %job\|pid` | signal a job or process; `kill -l` lists the signals (the real-time ones bash also lists are left out), `kill -l 9` and `kill -l TERM` translate, and an exit status above 128 names its signal |
| `disown [%job]` | forget a job without signalling it |
| `coproc [name] cmd args…` | **[hibr]** run a command as a coprocess, a background job the shell reaps; the first word is a name only when the word after it is a command, so `coproc ls -l` is `ls` |
| `trap [cmd] sig…` | run `cmd` on a signal, on `EXIT`, `ERR`, `DEBUG` or `RETURN`; `trap` or `trap -p [sig…]` lists what is set -- `ERR`, `DEBUG` and `RETURN` among the names `-p` takes -- as lines that read back in, `trap - sig…` clears it, `trap '' sig…` ignores it |
| `ulimit [-HSa] [-cdflnstuv] [limit]` | read or set a resource limit |
| `umask [-p] [-S] [mask]` | show or set the file creation mask: octal (`022`) or symbolic (`u=rwx,g=rx,o=`, `g+w`, `a-x`), as bash; `-S` shows it as what each class may do, `-p` in a form that sets it again |
| `hash [-r] [-d name] [name…]` | show or forget where commands were found |

**[hibr]** A coprocess is an endpoint, spoken to with the same verbs as a
socket:

```sh
worker() { while recv 0 line; do send 1 "got:$line"; done; }
coproc cp worker
send ${cp[out]} hello
recv ${cp[in]} answer
echo "$answer"
send ${cp[1]} again            # ${cp[0]} and ${cp[1]} name the same ends
recv ${cp[0]} answer
echo "$answer"
```

```output
got:hello
got:again
```

As many as you like, at once. See
[0018](adr/0018-a-coprocess-is-an-endpoint.md).

`trap … ERR` runs after a command fails where `set -e` would stop the shell:
not in an `if`, `while` or `until` test, not left of `&&` or `||`, not after
`!`, and not inside `try`. A child -- a pipeline stage, a `( )`, a `$( )`, a
background job -- does not run the ERR trap it inherited, as in bash without
`set -E`: the shell that started it sees its status and runs the trap once,
so `true | false` runs it once and `(false; echo x)` not at all. The child
still lists it, so `saved=$(trap -p)` keeps it, and one the child sets for
itself runs there. Two places differ from bash, both because errexit does:
a command failing inside a function body runs it (bash needs `set -E`), and
so does a pipeline any of whose stages failed (design decision 1).

`trap … DEBUG` runs before each command, with the command text in `$CMD`.
`trap … RETURN` runs when the function that set it returns, and is forgotten
afterwards, so it does not leak into the next call — set it inside the function
you mean, as in bash.

The listing is written as bash writes it, so `eval` reads it back: signals
first, then `DEBUG`, `ERR` and `RETURN`, and each `'` in a command as `'\''`
-- `trap "echo 'hi'" USR1` lists as `trap -- 'echo '\''hi'\''' SIGUSR1`.

An **ignored** signal is a trap like any other: `trap '' TERM` ignores it and
`trap` lists it as `trap -- '' SIGTERM`, so the listing can be read back —

<!-- not run: the output depends on which signals the parent left ignored -->
```sh
trap '' PIPE
trap 'echo bye' TERM
saved=$(trap -p)        # trap -- '' SIGPIPE / trap -- 'echo bye' SIGTERM
trap - PIPE TERM        # cleared
eval "$saved"           # and put back, ignores included
```

A signal the shell's **parent** left ignored is listed the same way and can be
neither trapped nor reset: POSIX says a shell may not undo that decision, and
bash keeps to it. So `trap 'x' TSTP` in a script started from something that
ignored `SIGTSTP` says nothing, changes nothing, and the signal goes on doing
nothing — which is why a `trap` listing may show signals the script never
mentioned.
`hash` is a real cache: `findx` consults it before walking `PATH`, it is
forgotten when `PATH` changes, and a remembered path that stops working is
looked up again.

## Files and directories

| builtin | synopsis |
|---|---|
| `cd [-L\|-P] [--] [dir]` | change directory; `cd -` returns to the previous one. `-L`, `-P`, `-e` and `-@` are accepted; hibr's `cd` always follows the physical path, which is `-P`. A relative name not starting with `.` is looked for along `CDPATH` first, and the directory found there is printed, as in bash |
| `pwd` | print the working directory |
| `pushd dir` / `popd` | push a directory and change to it / pop the stack |
| `dirs` | show the directory stack |
| `mkdir [-p] [-m octal] [-v] [--] dir...` | make directories, answering as GNU's does; any other option, or a symbolic mode, runs the program itself |
| `rm [-f] [-r\|-R] [-d] [-v] [--] file...` | remove files and directories, as GNU's does: `.`, `..` and `/` refused, a link never followed; where GNU would ask, and for any other option, the program itself runs |
| `mv [-f] [-n] [-v] [-t dir] [-T] [--] src... dst` | move or rename, as GNU's does; a move across filesystems, a prompt GNU would show, and any other option run the program itself |

`mkdir`, `rm` and `mv` are builtins so that a system with no coreutils -- a
minimal guest with only busybox -- can still make, clear and rename; see
[ADR 0029](adr/0029-mkdir-and-rm-are-builtins.md).

The stack is reachable from a word as well: `~0` is the working directory, `~1`
the next entry, `~-1` the one before last, and `~+` and `~-` are `$PWD` and
`$OLDPWD`.

## Networking

| builtin | synopsis |
|---|---|
| `connect [-u\|-s] host port [var]` / `connect -U path [var]` | **[hibr]** open a client connection; `-u` UDP, `-s` TLS, `-U` a Unix socket at path; the descriptor goes in `var`, `FD` by default, and is the script's: a program it starts does not inherit it, except through a redirection (`prog <&$FD`), so no program left running keeps the connection open after the script has gone (ADR 0050) |
| `listen [-f] [-n count] [-s cert key [-A ca]] port handler` | **[hibr]** serve connections with a handler, which is given the peer as `$1` and in `$REMOTE`; `port` binds every IPv4 address, `ADDR:PORT` or `[V6ADDR]:PORT` that address alone (numeric only), and a path a Unix socket; a trapped signal runs its trap while `listen` waits, and a trap that exits ends `listen` with its status; `-s` serves TLS with that certificate chain and key, each connection reaching the handler as plain text through a relay (the files are checked before anything is served, and read again for each connection, so a renewed certificate is used without a restart), and `-A` only clients whose own certificate leads to that authority, who each is in `$REMOTE_CERT` |
| `listen [-u] -b port [var]` | **[hibr]** bind only, and hand back the descriptor in `var`, `FD` by default; a port with a `/` is a Unix socket, owner-only; `-u` binds a UDP port, which `recv` then reads a datagram at a time |
| `accept [-t secs] listenfd [var]` | **[hibr]** wait for one connection, at most secs with `-t`, its descriptor in `var`, `FD` by default; `$REMOTE` is `uid:N` for a Unix socket. Like the listening socket and `connect`'s, the descriptor is not inherited by a program the script starts, except through a redirection: a program left running after an accept held the connection open for its peer however the script went |
| `send [-n\|-r] [-p] fd text…` / `send -c fd` | **[hibr]** write to a descriptor; `-r` ends CRLF; a peer that has gone is a failing status, never a signal. `-p` writes what the descriptor takes now and never waits: the rest is kept for it (`send -p fd` with no text writes more of it), `RET` is how much is still kept, and the status is 3 while any is -- for a loop that must not be held up by a peer that has stopped reading (the desktop's end of an app's socket, ADR 0050). `send -c fd` forgets what is kept for fd |
| `recv [-a\|-p\|-n bytes] fd [var]` | **[hibr]** read one line, all of it, or `n` bytes (a count, and `0` reads nothing), into `var`, `REPLY` by default; from a datagram socket, one datagram. `-p` takes only what is waiting now and never waits -- nothing, if nothing is, and a failing status at end of file -- for a loop that must not be held up by a peer (the desktop's end of an app's socket, ADR 0050) |

Descriptors come back above 9, so a redirection cannot tread on one. `send`
and `recv` take a descriptor as a number and refuse anything else, with
status 2, rather than reading an empty one as descriptor 0.

**`send` answers a peer that has gone; a redirection still raises
SIGPIPE.** Writing to a socket or pipe whose far end has closed raises that
signal, whose default ends the process -- which is right for a pipeline,
since `hibr script | head -3` has to end when `head` does, and that is left
exactly as it was. It is wrong for a server answering one client among
many: the desktop's control socket replied through a redirection, so one
client that gave up mid-answer killed every window
([#229](https://github.com/osakka/hibr/issues/229)). `send` holds the
signal off for its own write and reports `Broken pipe` with status 1
instead, so the script decides. A `PIPE` trap does not fire for a `send`,
deliberately: the write answered for itself.

`listen -b` is what lets a daemon bind a privileged port as root and then
stop being root:

<!-- not run: needs root, and serves until stopped -->
```sh
mod load sys
listen -b 80 LFD
drop www-data
while accept $LFD C; do serve <&$C >&$C; exec {C}<&-; done
```

See [Networking](networking.md) and
[0016](adr/0016-privileges-are-dropped-never-gained.md).

## Command-line arguments

| builtin | synopsis |
|---|---|
| `opt -s --long name [type[!+][=default]] [help…]` | **[hibr]** declare one option; declaring the same name again replaces it |
| `opt . [text]` | **[hibr]** the line `--help` prints under its usage line, saying what the script does |
| `opt -clear` | **[hibr]** forget every declared option, to start another set |
| `args "$@"` | **[hibr]** parse the arguments against what was declared, then forget the declarations, so the next `args` starts from its own |

Options are declared, not hand-parsed. `!` marks one required, `+` repeatable,
`=v` gives a default, and the type is checked. Run with `-n 5 --dir /tmp`:

<!-- setup
set -- -n 5 --dir /tmp
-->
```sh
opt .  "Summarise a source tree"
opt -d --dir  dir  path=.  "Directory to inspect"
opt -n --top  top  int=3   "How many to show"
args "$@"
echo "dir=$dir top=$top"
```

```output
dir=/tmp top=5
```

`--help` is generated. **[hibr]** `args` ends the script only at the top level;
inside a function or a `try` it returns 2 —
[0011](adr/0011-args-exits-only-at-top-level.md).

## Modules

| builtin | synopsis |
|---|---|
| `mod load path\|name` | load a module |
| `mod drop name`, `mod drop all` | unload one, or every module loaded |
| `mod list` | list what is loaded, with its ABI and builtins; under `:=` both listings fill the slot in their plain form and print nothing |
| `mod avail`, `mod list -a` | list every module that could be loaded, and its state: columns on a terminal, and in a pipe one line of eight tab-separated fields per module -- name, version, ABI, state, path, the interface it offers, its builtins, its description -- with no header, so a script reads it with no line to skip |
| `mod find builtin` | load whichever module on the module path registers this builtin |
| `need name…` | make an interface or module available, or fail saying which |
| `app name [text] [version]` | name this script as an app, for whatever is running it: `APP_NAME`, `APP_DESC` and `APP_VER`. The version is the app's **own**, not the hibr release it last changed in -- the desktop's About box shows it beside the name, and the application catalogue reads it from this line rather than from a git log. An app that declares none gets an empty `APP_VER`, which is honest where a 1.0 nobody chose is not |
| `cat [-benstuvAETfp] [file…]` | **[module]** `cat` in a pipe; gutter and colour on a terminal |
| `math [-s decimals] expr` | **[module]** floating point: `+ - * / % ^`, comparisons, `c ? a : b`, functions (`round(x, n)`, `sqrt`, `abs`, `pow`, `ln`, `log`, `sin`...), `pi` and `e`, shell variables by name, and `sum avg min max count` over arrays; prints, or fills the slot under `:=`. Whole numbers whole, others to at most 15 significant digits |
| `auth check [-s service] [-c dir] [-q] user password`, `auth service\|ready\|whoami` | **[module]** whether PAM takes a password: 0 yes, 1 no with PAM's reason in `$RET`, 2 when PAM cannot be asked; libpam opened on first use, no privilege needed to check one's own password. The service is `hibr` when `/etc/pam.d/hibr` exists (the Debian package installs it), else `screensaver` on macOS, else `login`; `-c` gives PAM a folder of its own, for tests (Linux-PAM only: OpenPAM has none). The password reaches PAM both as the answer to its prompt and as its token, so a stack of `use_first_pass` modules -- macOS's `screensaver` -- takes it too. `whoami` is the login name, a tab, and the account's real name. `auth open` checks the password and opens a PAM session on this terminal (root refused), `-e NAME=VALUE` putting a variable in PAM's environment first -- `XDG_SEAT` and `XDG_VTNR` for a display that is not a VT of its own, as a login screen under Blit is; `auth run cmd...` runs a command in it as that user -- dropped for good when root, with PAM's environment, recorded in utmp -- and waits; `auth close` ends it. That is the login screen's whole use of privilege |
| `dav ls\|stat\|get\|put\|mkdir\|rm\|mv\|cp\|servers\|server\|request ...` | **[module]** a WebDAV client: list, fetch and change files on any WebDAV server, Basic or Digest, over TLS, with servers kept in a private list; `dav request` is any HTTP request, for an API -- see [mods/dav](../mods/dav/README.md) |
| `fetch [get\|head\|post\|put\|patch\|delete\|options] URL [-H 'Name: value']... [-d body \| -f file] [-o file] [-j jar] [-u user:pass] [-t s] [-k] [-n] [-i]`, `fetch jar clear NAME` | **[module]** an HTTP client: the body printed, written to a file, or with `:=` the reply as a map of status, headers and body; kept connections, gzip and deflate, redirects (the caller's login and cookies not carried to another origin), Basic and Digest, Basic sent with the first request over checked https, proxies, cookies in named JSON jars; `FETCH_STATUS` is the status. Also the `"fetch"` interface other modules make requests through -- see [mods/fetch](../mods/fetch/README.md) |
| `webserve on METHOD /path/{param} FN [-g group] [-a] [-o]`, `webserve static\|login\|logout\|sessions\|ldap\|limit ...`, `webserve serve`, `webserve page\|json\|reply\|error\|escape ... [-H header]...`, `webserve events DIR`, `webserve event NAME DATA [-g group] [-u user]`, `webserve stream [-e NAME]...`, `webserve open [-H header]... [-k KEY]`, `webserve send [-i ID] [-e NAME] DATA`, `webserve wait SECONDS [-f FD]`, `webserve streams end` | **[module]** a small web app served from `listen -f ... 'webserve serve'`: routes whose functions read the request in `WS` and answer with a template (`{{x}}` escaped, `{{{x}}}` as is, `{{#list}}`), JSON or a reply; static files kept under their folder; logins checked by binding to an LDAP directory as the user, found by a name template or by a search as a service account (an empty password refused before the bind), with group gates; sessions as 0600 files named by the token's SHA-256; a CSRF token on everything that changes something; server-sent events, appended from anywhere and streamed to the sessions that may see them, resumable from `Last-Event-ID`, or a stream the app feeds itself with its own ids, waking on a descriptor such as `pg fd`; headers of a route's own; limits on every request and stream -- see [mods/webserve](../mods/webserve/README.md) |
| `pg connect -h HOST -d DB -u USER -w PASSFILE -c CAFILE [-p PORT] [-n] [-t MS] [-T MS]`, `pg query [-z N,N...] [-p ARRAY] H SQL [value...]`, `pg begin\|commit\|rollback H`, `pg listen H CHANNEL`, `pg notice H [-t MS]`, `pg fd\|close H` | **[module]** a PostgreSQL client through libpq, opened on first use: `h := pg connect` gives a handle, `r := pg query` the rows as `r[i]["column"]` with their types (printed, a line of JSON each), values always beside the statement as `$1`, NULL by `-z` or a null in `-p`'s array; a failure in a transaction rolls it back at once and refuses more until `rollback`; notices waited for with a limit (142 when none came); TLS checked against a named CA and host, the password from a private file, and no `PG*` variable or file in the home folder heeded; `PG_STATE`, `PG_ERROR` and `PG_ROWS` after each -- see [mods/pg](../mods/pg/README.md) |
| `web open\|go\|back\|text\|links\|eval\|evask\|click\|type\|render\|draw ...` | **[module]** a web browser: headless Chromium driven over a pipe, pages as cells and as text a script can read -- see [mods/web](../mods/web/README.md) |
| `dbus open\|pump\|role\|items\|item\|menu\|click\|activate\|secondary\|context\|scroll\|pixmap\|notes\|note\|noteact\|noteclose\|close ...` | **[module]** the session bus for the desktop's tray and programs' notifications: the StatusNotifierWatcher when nobody else is and a host always, each program's tray item read (title, icon, picture, tooltip, its com.canonical.dbusmenu menu) and clicks sent back, never waiting on the bus -- see [mods/README.md](../mods/README.md) |
| `media open\|play\|pause\|seek\|volume\|eq\|spectrum\|wave\|size\|frame\|draw\|info ...` | **[module]** video and sound from a file or address, decoded by FFmpeg's libraries loaded at run time, the picture drawn as half blocks or ASCII, the sound through a ten-band equaliser with its spectrum and levels to read -- see [mods/media](../mods/media/README.md) |
| `md html [-c] [-s] [-t text \| file]`, `md lines [-c] [-t text \| file]` | **[module]** markdown, CommonMark with GitHub's extensions: HTML, or a style letter per character of each line — see [mods/md](../mods/md/README.md) |
| `html parse\|dump\|query\|text\|attr\|tag\|kids\|parent\|title\|lines\|close ...` | **[module]** HTML parsed as browsers do (WHATWG), queried with CSS selectors, and laid out as lines of cells with styles, links and picture boxes — see [mods/html](../mods/html/README.md) |
| `pim ics events\|expand\|build\|reply\|vtimezone ...`, `pim vcf cards\|build ...` | **[module]** calendars and contacts: iCalendar and vCard read and written, recurring events expanded into their occurrences, invitations answered — see [mods/pim](../mods/pim/README.md) |
| `hcal list\|date\|greg\|month\|name\|info [-c cal] [-a days] ...` | **[module]** calendar systems as data: the Hijri date of a day in Umm al-Qura or a tabular calendar, and back, adjusted by whole days for local sighting; calendars are JSON files in a folder, so another can be added -- see [mods/hcal](../mods/hcal/README.md) |
| `salat list\|times\|info [-m method] [-a shafi\|hanafi] [-r middle\|seventh\|angle] [-j minutes] lat lon [date]` | **[module]** prayer times for a place and day: the sun's place computed, the method's angles and offsets read from a JSON file in a folder, so another method can be added -- see [mods/salat](../mods/salat/README.md) |
| `archive open\|close\|list\|ls\|stat\|cat\|extract\|create ...` | **[module]** an archive as a folder: a `.tar` or `.tar.gz`, a zip (stored or deflated) or an ISO 9660 disc image (Rock Ridge and Joliet names, a CUE sheet's data track) read, the index taken at open, and `/dev/archive/NAME/path` a filename anywhere one goes; `extract` unpacks one, refusing the whole of it when any name would land outside the folder, and `create` writes a tar, or with `-z` a `.tar.gz` -- see [mods/archive](../mods/archive/README.md) |
| `email account set\|mv\|rm ...`, `email accounts\|open\|close\|folders\|select\|headers\|fetch\|store\|label\|move\|idle\|list\|delete\|send\|parse\|part\|build ...` | **[module]** mail: IMAP with IDLE and Gmail's labels, POP3, SMTP, accounts in a private file, and MIME decoding and building — see [mods/email](../mods/email/README.md) |
| `ls [-laAhtSrd1FGq] [path…]` | **[module]** `ls` in this process, with columns, `-l`, sorting and colour; the names also land in `$RET` |
| `most [file…]` | **[module]** a pager on the display interface, for files or a pipe, with colour and search — see [mods/most](../mods/most/README.md) |
| `hvi file` | **[module]** hibr's vi: a modal editor on the display interface — see [mods/hvi](../mods/hvi/README.md) |
| `mon [-d seconds] [-m]` | **[module]** a system monitor: processors, memory, disks, processes — see [mods/mon](../mods/mon/README.md) |
| `sysinfo [-p] [-l picture]` | **[module]** what this machine is, with a picture — see [mods/sysinfo](../mods/sysinfo/README.md) |
| `trace [-l] [-m hops] [-w ms] [-v var] [-q] [-n] host` | **[module]** an unprivileged traceroute over UDP, its hops in a map (`TRACE` unless `-v` names another); `-l` keeps going, as mtr does — see [mods/trace](../mods/trace/README.md) |
| `prompt [render [right]\|list\|object]` | **[module]** the segment-based prompt — see [Prompt](prompt.md) |
| `console open\|close\|size\|clear\|pen\|put\|fill\|cursor\|flush\|shot\|key\|watch\|pane\|hit\|mouse\|hud\|status\|…` | **[module]** the text display: the alternate screen, a cell grid redrawn by damage, panes and decoded keys — see [mods/console](../mods/console/README.md) and [Display](display.md) |
| `img file`, `img draw file row col h w [-m mode] [-p pane]`, `img size\|keep\|save\|stats ...` | **[module]** decode a PNG or JPEG and print it as ANSI, or draw it into the open display as half blocks, characters or pixels, or with `-a` as pixels with their own transparency over a pane's cells; `img size file` is its width and height in pixels, `img save in out.png` writes any picture it reads as a PNG, `img keep` keeps a picture already under the text, and `img stats` counts how often that worked — see [mods/img](../mods/img/README.md) |
| `pty spawn\|read\|drain\|write\|resize\|size\|alive\|wait\|signal\|fd\|pid\|close\|adopt\|release\|list ...` | **[module]** run a program on a pseudo terminal of its own and drive it — see [mods/pty](../mods/pty/README.md) |
| `term open\|new\|poll\|draw\|key\|write\|feed\|size\|...` | **[module]** a terminal emulator: a program's screen kept as cells and drawn into a window — see [mods/term](../mods/term/README.md) |
| `hold new\|attach\|detach\|list\|kill\|clients\|...` | **[module]** sessions that outlive their terminal: detach, log off, attach again — see [mods/hold](../mods/hold/README.md) |
| `mermaid parse\|render [-a] [-w n] [-t text \| file]` | **[module]** Mermaid diagrams as cells: flowcharts, sequences, pies — see [mods/mermaid](../mods/mermaid/README.md) |
| `pdf open\|close\|pages\|size\|title\|view\|zoom\|text\|find\|link\|outline ...` | **[module]** PDF documents through Poppler, loaded at run time: pages as a picture, their text, links and outline — see [mods/pdf](../mods/pdf/README.md) |
| `csv read\|split\|line\|open\|row\|close ...` | **[module]** CSV as RFC 4180 says, read whole into a map or a row at a time |
| `bytes len\|hex\|b64\|sha256 TEXT`, `bytes len\|hex\|b64\|sha256 -f FILE`, `bytes unhex\|unb64 [-o FILE] TEXT`, `bytes rand N` | **[module]** text as bytes rather than characters: a length in bytes (`${#x}` counts characters), hex, base64 both ways, the SHA-256 digest as lower-case hex (FIPS 180-4; the bytes as they are, a file's included, no newline added), and N random bytes as hex. `-f -` reads standard input. A decoder binds its bytes with `:=`, refuses bytes holding a NUL (which a variable cannot), writes them raw when not bound, and writes them to a file with `-o` (refused under `--plan`). Every answer fills the result slot |
| `db create\|open\|insert\|import\|query\|count\|sum\|min\|max\|avg\|set\|update\|delete\|compact ...` | **[module]** a small column store: typed columns in one file, filters and aggregates over zone maps — see [mods/db](../mods/db/README.md) |
| `lines show\|grep\|count\|edit ...` | **[module]** files by line: slices, tree search and exact multi-line edits |
| `inspect functions\|calls\|refs\|vars\|check [-j] FILE ...` | **[module]** what a script defines, calls, names and reads, as records with their exact place in the source, from the parser's own view and without running anything -- see [Source inspection](inspect.md) |
| `dirwatch add PATH\|drop N\|fd\|read\|list` | **[module]** folders and files watched by the kernel (inotify, Linux only): one descriptor to wait on, and `read` names each watch something happened under, once |
| `varwatch add\|drop NAME...`, `varwatch seq\|moved\|list\|guard on\|off\|apply on\|off` | **[module]** which watched variables changed, told by the variable table itself, for sharing state between processes; `guard on` makes them read only -- see [mods/README.md](../mods/README.md) |
| `zygote pair\|send\|recv\|close\|fork\|reaped\|kids\|end ...` | **[module]** a prepared process's fork, and messages carrying descriptors: what the desktop's host for app processes needs and a script cannot do -- see [mods/README.md](../mods/README.md) |
| `copy run [-m] [-i ms] [-s statusfile] [-k stopfile] dst src...`, `copy rename dst src...` | **[module]** copy, or with `-m` move, trees into the folder `dst`, each item written under a hidden `.hibr-part` name and renamed when whole; progress goes to a one-line status file and a stop file appearing ends it cleanly. `copy rename` does only the moves that are a rename and answers the rest. Files' copy window runs it as a job — see [mods/README.md](../mods/README.md) |
| `proctab` | **[module]** every process under `/proc` in one call, `pid utime stime uid rss name` a line; fails where there is no `/proc` |
| `frames serve\|place\|input\|info\|stop\|list\|events\|window\|quit ...` | **[module]** a socket that speaks Blit's frame wire to a program drawing into buffers: `serve` answers `N SOCKET TOKEN` for its `BLIT_FRAME_SOCKET` and `BLIT_FRAME_TOKEN`, `place N PANE ROW COL H W`, from a window's drawing, keeps its picture there, and `input N on\|off`, from its `_focus`, turns the program's input route at Blit on and off (a route is a socket Blit writes to, `INPUT sock`; the gamescope bridge's EIS route went with it in 0.99.483); frames by dmabuf pass to every display without a pixel being read (Gitea #486). `serve -w [-n NAME -t TOKEN]` is a socket for a compositor's windows (blit-compositor, Blit ADR 0228, Gitea #494): each window it opens is a number of its own that `place`, `input` and `info` take like a single picture's; `events N` hands over what it has said since last asked, a line each (`display`, `new`, `popup`, `title`, `appid`, `limits`, `decor`, `fullscreen`, `maximize`, `minimize`, `hide`, `parent`, `cursor`, `gone`), `window W size PW PH [states]\|close\|output PW PH MHZ` tells it, `input W member P X Y` joins a popup's or a subsurface's picture to its window's input route, `clip N offer\|clear\|get clipboard\|primary [-s] [TEXT]` is the desktop's side of the clipboard with the programs, `clip N drag\|drop WIN X Y PATH...` and `clip N leave` offer files dragged over or let go on a program's window (Blit 0.3.114, 0.3.118) as a uri-list it may read as often as it asks, its answers coming as `clip hover SEQ copy\|none` and `clip drop SEQ taken\|refused`, and `clip N odrag\|odrop\|oleave\|oread\|oend` carry a program's own drag out (Blit 0.3.120; news `clip dragout`, `clip odata`, `clip dragclear`), and `quit N` ends it. The news also has `sub` (a subsurface, placed by `place` with its window's body), `geometry` (the window within its buffer, which its picture is cut to), `move`, `resize` and `menu` (its own title bar asking), and `clip` (a program's selection) |
| `contain probe`, `contain exec DIR [--] CMD [ARG...]` | **[module]** run a program contained: it writes only under `DIR`, opens no socket, changes no file's mode, owner or times and signals nothing else, and so does all it starts — Landlock and seccomp on Linux, the system sandbox on macOS; it never runs the program uncontained. `probe` says what the system offers. Sheet's formulas run in it (ADR 0052) |
| `darwin cpu\|mem` | **[module]** macOS only: processor and memory figures from the system itself, with no program started |
| `lang load\|add\|get\|plural\|has\|info\|keys\|off ...` | **[module]** translation catalogues, with CLDR plural rules; `add` puts an app's own beside the one loaded |
| `uni vis\|shape\|width\|class\|levels\|version ...` | **[module]** Unicode for a cell grid: bidirectional text, Arabic shaping and widths, from one UCD version |
| `drop user[:group]`, `epoch`, `fmode file`, `fmode -s mode file…`, `setpgrp`, `sleepms ms`, `state`, `upper word…` | **[module]** the `sys` module: give up root for good, seconds since the epoch, a file's permission bits in octal (read as `stat -c %a` gives them, following a link, or set from an octal mode -- no symbolic modes), make the calling process lead a process group of its own (first thing in a `( … ) &` job, so `kill -- -$!` ends the job and everything it started; its parent still `wait`s for it), a sleep in milliseconds, the shell's own state, and the reference module's example builtin |
| `msum mapvar`, `oops [message]` | **[module]** the `http` module's examples beside its `/dev/http/` scheme: sum a map's values, fail with a message |

A module adds builtins, and it can add a *protocol*: register a scheme and
`/dev/<name>/…` works in any redirection. When the effective uid is 0 the
search skips `.`, `HIBR_MODPATH` and the user's own folder, and consults only
the system scope at its compiled path (`/var/lib/hibr/mods` in the packages,
and only while it is owned by root or the shell's owner and nobody else can
write it) and the module directory. See [Modules](modules.md).

**`HIBR_MODULES` says whether a module may answer a command nothing else
did, and from which end of the search** — `off`, `after` (the default) or
`before`, also settable for one invocation with `--modules=`
([0040](adr/0040-a-module-may-answer-a-command.md)):

| value | the command search |
|---|---|
| `off` | alias, function, builtin, PATH. A module needs `need` or `mod load`. |
| `after` | …then a module that declares that builtin, if nothing else answered. So `sysinfo` works out of a fresh install with no startup file at all, and a module can never shadow a real program. |
| `before` | alias, function, builtin, **module**, PATH — hibr's own `ls`, `cat` and `most` in front of the system ones. |

A module already loaded is already a builtin and shadows PATH whatever this
says: that is what `mod load` means, and the setting governs *autoloading*.
`before` keeps an index of every builtin the module path declares, built once
on first use, because finding one otherwise means opening every candidate
module, and `before` is asked on every command that is not a builtin or a
function. A `--plan` run never autoloads; `mod find` is
still there to do it by hand.

## Interactive

| builtin | synopsis |
|---|---|
| `history [-c] [-s text] [-p text]` | print the command history, clear it, add to it, or print `text` with history expansion |
| `alias [name[=value]…]` | define or list aliases |
| `unalias [-a] name…` | remove aliases |

Aliases expand in scripts as well as interactively, with no option to set —
bash needs `shopt -s expand_aliases`. `alias` re-quotes an argument by escaping
it rather than wrapping it, so a subscript passed through an alias is still
evaluated.

---

[← documentation index](README.md)
