# The language

A guided tour. For the formal definition — lexical structure, an EBNF grammar,
precedence tables and the order expansions happen in — see
[the grammar](grammar.md); for what each builtin takes, see
[builtins](builtins.md).

## Everything you expect from a shell

Pipelines, `&&`, `||`, `!`, `time` -- a reserved word, as in bash, timing a
whole pipeline or compound command, with `TIMEFORMAT` and `time -p` (see
[the grammar](grammar.md#reserved-words)) --, `;`, background `&`, subshells `( )`, groups `{ }`,
`if`/`elif`/`else`, `while`, `until`, `for`, `select`, `case` (with `|`, a
leading `(`, and the `;&` / `;;&` fallthroughs), functions with recursion --
written `name() { … }`, bash's `function name { … }`, or hibr's `fn` -- and
`local`. An empty `then`, `do` or `{ }` is a syntax error, as in bash, and a
syntax error is status 2.

**Expansion.** Single, double and `$'…'` quoting (`\n \t \e \E \xHH \NNN \uHHHH \UHHHHHHHH \cX`: `\NNN` is one to three octal digits, as in bash, so `\101` is `A` and `\0101` is a backspace and then `1`; `\uHHHH` and `\UHHHHHHHH` are a character by its Unicode code point; `\cX` is a control character, `X & 0x1f`, so `\cA` is 1 and `\c[` is escape, with `\c?` for DEL; an escape bash does not know keeps its backslash, so `$'\q'` is `\q`).
`${x:-d} ${x:=d} ${x:?msg} ${x:+alt}`, `${#x}`, `${x#p} ${x##p} ${x%p} ${x%%p}`,
`${x/p/r} ${x//p/r}`, anchored `${x/#p/r}` and `${x/%p/r}`, `${x:off:len}` with
negative offsets and negative lengths, over a scalar's characters or a list's
elements — `${*:2}`, `${@:2:1}` and `${a[*]:1}` all select, they do not slice
the joined text, `${x^^} ${x,,} ${x^} ${x,}`, the transforms `${x@Q} ${x@E}
${x@U} ${x@L} ${x@u} ${x@A} ${x@a} ${x@P} ${x@K} ${a[@]@k}`, each of them
over each element of `${a[@]}`, indirection `${!ref}` (which keeps any modifier after
it, so `${!ref:-d}` works), the names starting with a prefix `${!pre*}` and
`${!pre@}`, and negative subscripts `${a[-1]}`, counted back from the highest
key so a sparse array answers the same as bash. Command substitution `$( )` and
backquotes, arithmetic `$(( ))` (and bash's older `$[ ]`), tilde,
field splitting on `IFS` (whitespace collapses, but any other `IFS`
character ends a field on its own, so `a::b` split on `:` is three fields,
the middle one empty, as in bash), globbing with `*`, `?`, `[…]` and `**` across
directories -- in a file name, `case`, `[[ == ]]` and every trim and
substitution alike, `?` and a bracket take one whole UTF-8 character, never
one byte of it -- and brace expansion — `{a,b}`, `{1..9}`, `{01..12}`, `{a..e}`,
`{1..9..2}`, nested and multiplied.

**Declarations.** `declare` / `typeset` take bash's flags — `-i -l -u -r -x -a
-A -n -p -g`, and `-f`/`-F` for functions — and, instead of them, one of the
shell's own type names: `declare int n`, `declare num f`, `declare path p`.
A flagged `-i` coerces the way bash does,
turning anything unreadable into `0`; a declared type *validates*, with the same
check that guards typed function parameters, and a bad value fails loudly and
stops. `readonly` and `export -p` round out the set. **[hibr]** A declared
variable is set from the moment it is declared, holding the empty string:
`declare d` then `${d-unset}` is empty and `[[ -v d ]]` is true, where bash
calls it unset until something is assigned. `local x` alone is the exception,
in both shells -- it hides the outer name and leaves this one unset -- see
[0063](adr/0063-a-declared-variable-is-set.md).

**Options.** One namespace, reached either way: `set -o nullglob` and
`shopt -s errexit` both work, and `shopt` alone lists everything. Extended
patterns `?(…) *(…) +(…) @(…) !(…)` work in `case`, `[[ ]]` and globbing with
nothing to switch on, which is what bash's parse-time `extglob` cannot manage —
see [0017](adr/0017-one-namespace-for-options.md). In a filename glob a
leading dot is matched only where the pattern spells one out, as in bash:
`!(x)` lists no dotfiles, and `@(.env|*.sh)` lists `.env`.
`patsub_replacement` is on, as in bash 5.2: an unquoted `&` in the
replacement of `${x/p/r}` is the text that matched. **[hibr]** `autoflush`
is on too: what a builtin prints goes out as it ends, even into a pipe, so
a `while read` loop relaying lines is live, as in bash; `set +o autoflush`
lets output wait in the buffer instead -- see
[0066](adr/0066-builtin-output-goes-out-as-the-command-ends.md).

`set -n` (`set -o noexec`) stops execution **from the next command**, not the
next line, so nothing after it on the same line runs — and the `set +n` that
would turn it off does not run either, because it is after it:

```sh
set -n; echo 'not printed'; set +n; echo 'also not printed'
```

```output
```

Reading goes on, which is the point of the option: a syntax error further
down is still reported, and that is what `hibr -n script` is for. Given a
file whose first line is `set -n` and whose last is a bare `if`:

```text
$ hibr s.hibr
hibr: unexpected end of input
$ echo $?
2
```

An eval, a source and a trap are nested texts rather than new shells, so a
`set -n` inside one stops the caller as well; a subshell is a shell of its
own and keeps it to itself. An interactive shell ignores `noexec`, as bash
does.

**Coprocesses and limits.** `coproc [name] cmd` starts a coprocess whose ends
are `${name[in]}` and `${name[out]}` — and `${name[0]}`/`${name[1]}` for bash —
spoken to with the same `send` and `recv` as a socket. `mapfile` / `readarray`,
`wait -n [-p var]`, `trap … DEBUG` (the command is in `$CMD`), `hash`, `ulimit`,
`times`, `|&`, `printf '%(fmt)T'` and `printf '%*s'` are all there too.

**Recursion is bounded.** A function that calls itself for ever, a file
that sources itself, an `eval` that evals itself: each is stopped before the
stack runs out, with an error naming it, and the script ends as it does for
an arithmetic error (`try` keeps it to the command). bash crashes on the
first unless `FUNCNEST` is set; hibr honours `FUNCNEST` as bash does, and
stops at three quarters of the stack whether it is set or not. Under `set -o
keepgoing` it, and an arithmetic error, fail only the command.

**Diagnostics.** What the shell and its modules write to standard error is
governed by one setting, the log level: `error`, `warning` (the default),
`info`, `debug` or `trace`, or 0 to 4. `hibr -d level`, `set -d level` and
`HIBR_LOGLEVEL` are three ways to say it, and a prefix
(`HIBR_LOGLEVEL=debug cmd`) raises it for one command. A value that is not a
level is refused and the level stays:

```sh
echo "$HIBR_LOGLEVEL"
set -d info
echo "$HIBR_LOGLEVEL"
HIBR_LOGLEVEL=loud
echo "still $HIBR_LOGLEVEL"
```

```output
warning
hibr: log level info
info
hibr: HIBR_LOGLEVEL: loud is not a level: error, warning, info, debug, trace, or 0 to 4
still info
```

Under `set -o logtime` a line below `error` carries its level after `hibr:`,
so a warning in a log is never read as an error, and a line that repeats
from one place is written once and then counted. `HIBR_DEBUG`, which the
level replaced in 0.99.557, is no longer read.

**Special variables.** `$@ $* $# $? $$ $! $- $0–$9 $RANDOM $SECONDS $EPOCHSECONDS
$EPOCHREALTIME $LINENO $PPID $UID $EUID $HOSTNAME $OSTYPE $HOSTTYPE $MACHTYPE
$HIBR_VERSION $HIBR_ABI $HIBR $HIBR_SYSDIR`, plus `$RET`, `$ERRMSG`, `$ERR`, `$ERRSTATUS`,
`$REMOTE` and `$M`, and `$BASH_SOURCE`: the file the running code came from --
the script, a file being sourced, or, inside a function, the file the
function was defined in, which is how a sourced file finds its own directory
(`${BASH_SOURCE%/*}`). As in bash, `RANDOM=5` seeds the generator, `SECONDS=5`
restarts the count from 5, and an assignment to `$EPOCHSECONDS` or
`$EPOCHREALTIME` is ignored; `${RANDOM[0]}` and the like read the value, as
`[0]` of any scalar does. `${PIPESTATUS[@]}` holds the status of each
stage of the last pipeline, as in bash: a command, a function call, an
assignment, a subshell, `[[ ]]` or `(( ))` is a pipeline of one, and a
compound command leaves it to the pipelines inside it (until 0.99.404 it was
never set at all). `${FUNCNAME[@]}` is the call stack, as in bash: the
function running first, then the one that called it, and so on, with
`source` for each file being sourced in between and `main` at the bottom
when the shell runs a script file (not under `-c`, from standard input or
interactively). Outside any function it is empty. An assignment to it is
ignored (until 0.99.594 it was never set; Gitea #700). `BASH_LINENO` is
not kept. `$OSTYPE`, `$HOSTTYPE` and `$MACHTYPE` are set at
startup from `uname()` and are bash's, not names of ours — every script
already knows them, and `HIBR_ARCH` was taken (it is the arena's chunk
size). On Linux all three are what bash reports exactly:

<!-- not run: the values are this machine's -->
```sh
echo "$OSTYPE $HOSTTYPE $MACHTYPE"
```

prints `linux-gnu x86_64 x86_64-pc-linux-gnu`. Elsewhere `$HOSTTYPE` is
`uname -m` and the other two are built from the system's name — on macOS
`darwin` and the running kernel's major version, where bash reports
whichever triple its own build machine had, so the two agree on a
`darwin*` test and not on an exact comparison. They are ordinary
variables once set: a script may assign one and nothing recomputes it.
`$HIBR_SYSDIR` is where an administrator's catalogue installs for every
user of the machine, `/var/lib/hibr` unless the build said otherwise
(`make SYSDIR=...`). The shell sets it from that compiled value unless
the environment already did, so a script reads one name either way --
and because the module search reads the same variable, the place a
thing is installed to and the place it is looked for in cannot drift
apart. What keeps one variable safe for both jobs is that **the default
is checked and a path you chose is yours**: the compiled path is used
only if it is root-owned and writable by nobody else, an overridden one
is trusted the way `$HIBR_MODPATH` is, and root never reads the
environment's at all. See
[ADR 0045](adr/0045-a-thing-has-a-scope.md).
`tests/198-machine.t` is compared against bash rather than recorded, for
the obvious reason. Only `${BASH_SOURCE[0]}` is kept, not the stack of
callers' files beneath it. `$$` is fixed at startup, so it is the same inside every
subshell. `$-` is the letters of the short options this shell has on, then
`i` when it is interactive and `c` or `s` for how it was started -- which is
what makes the usual test work:

```sh
case $- in
	*i*) echo "someone is typing at me" ;;
	*) echo "running a script" ;;
esac
```

```output
running a script
```

`h` and `B` are always among them, as bash reports them by default: hibr
always remembers commands and always expands braces, and takes `-h` and `-B`
as options that are already on. `$HIBR_VERSION` holds the version and nothing else does, so it is
the way to ask which shell is running. It is set at startup over anything
inherited, so a planted `HIBR_VERSION` in the environment cannot claim a shell
is hibr when it is not, and it is not exported, so a child shell does not
inherit a stale answer either. `$SHELL` cannot answer that question at all —
it is the login shell out of `/etc/passwd`, and no shell sets it.
`$HIBR_ABI` is the module ABI the shell was built with, so a script can tell
whether a module it carries will be accepted before it tries to load it; both
are set the same way and carry the same guarantees. `$HIBR` is this shell's
own absolute path, asked of the system (`/proc/self/exe`, or
`_NSGetExecutablePath` on macOS) rather than guessed from the name it was
started under, which is what bash's `$BASH` does and which a caller can set
to anything; only where the system cannot say is the name looked up on
`PATH`. So a script that starts
another copy of itself runs `"$HIBR" "$0"` and gets the shell it is running
under, not whichever `hibr` comes first on `PATH`. It is not called `$BASH`
because `[ -n "$BASH" ]` is how scripts ask whether they are in bash.

**Redirection.** `<  >  >>  <>  n>&m  n<&m  &>  &>>  >|` (with `set -C`
noclobber), here-documents `<<` and `<<-`, here-strings `<<<`, named
descriptors `{fd}>file` and `{fd}>&-`, and process substitution `<( )` and
`>( )`, whose child `$!` names afterwards, as in bash, so a script can end
the one it started. Redirections work on commands, groups, conditionals and loops alike.

## Control flow

Everything POSIX has, plus what bash added, plus extended patterns with nothing
to switch on.

```sh
for f in a b c; do printf '[%s]' "$f"; done; echo
for ((i = 0; i < 3; i++)); do printf '[%s]' "$i"; done; echo

i=0; while [ $i -lt 3 ]; do printf '[%s]' "$i"; i=$((i+1)); done; echo
i=0; until [ $i -ge 3 ]; do printf '[%s]' "$i"; i=$((i+1)); done; echo

m=([a]=1 [b]=2)
for k in "${!m[@]}"; do printf '[%s=%s]' "$k" "${m[$k]}"; done; echo
```

```output
[a][b][c]
[0][1][2]
[0][1][2]
[0][1][2]
[a=1][b=2]
```

`break n` and `continue n` reach outward through `n` loops:

```sh
for x in 1 2 3 4; do
  [ $x = 2 ] && continue
  [ $x = 4 ] && break
  printf '[%s]' "$x"
done; echo
```

```output
[1][3]
```

The loop a `break` leaves is one in the same function: a function cannot
break its caller's loop, as in bash. `break` or `continue` with no loop
around it, and `return` or `ret` outside a function or a sourced file, are
reported and do nothing -- the script carries on, with status 0 for `break`
and 2 for `return`. And an `exit` or `return` inside an `if`, `while` or `!`
condition keeps its own status:

```sh
f() { break; }
for i in 1 2; do f 2>/dev/null; echo "loop $i"; done
return 3 2>/dev/null; echo "return outside a function: status $?"
(if exit 3; then :; fi); echo "an exit inside a condition keeps its status: $?"
```

```output
loop 1
loop 2
return outside a function: status 2
an exit inside a condition keeps its status: 3
```

`case` matches patterns, `|` separates alternatives, `;&` falls through to the
next body and `;;&` re-tests from the next arm. The last arm may omit its `;;`.

```sh
case foo.log in
  !(*.txt))  echo "not a text file" ;;      # extended groups need no shopt
  *.log|*.txt) echo "a log or a text file" ;;
  *)         echo "something else"
esac
```

```output
not a text file
```

## Arithmetic

```sh
n=5; ((n++)); ((n > 3)) && echo "big: $n"
a=2 b=3; let "total = a * b"; echo "total=$total"
for ((i = 0; i < 10; i += 2)); do printf '[%s]' "$i"; done; echo
x=-7
echo $(( x > 0 ? x : -x )) $(( 2 ** 10 )) $(( a = 3, b = 4, a * b ))
```

```output
big: 6
total=6
[0][2][4][6][8]
7 1024 12
```

The full C operator set: `= += -= *= /= %= <<= >>= &= |= ^= **=`, prefix and
postfix `++`/`--`, `?:`, the comma operator, and `**`. `&&`, `||` and `?:`
short-circuit for real, so `(( 0 && (x=9) ))` leaves `x` alone and
`0 && 1/0` is not an error. Overflow wraps as two's complement exactly as in
bash, `INT64_MIN / -1` is defined rather than trapping, and the evaluator is
clean under UndefinedBehaviorSanitizer. An arithmetic error in `(( ))` or
`let` fails that command with status 1; one in an expansion -- `$(( ))`, an
array subscript -- ends a non-interactive script with status 1, as in bash,
and abandons the line at the prompt. Inside `try` it fails only the command,
so `(( v = expr, 1 ))` or `try` is how a script evaluates something that may
not be an expression.

`+=` appends: `s+=tail`, `list+=(more items)`, `map[key]+=tail`. A
`[key]=value` element in `+=( )` sets that key, as it does in `=( )`, and a
plain element after it goes to the next index: `a=(1); a+=(2 [5]=x y)` gives
keys 0, 1, 5 and 6; on a map declared `-A` the key is used as written. A
scalar appended to with `+=( )` becomes element 0.

A quoted subscript is a literal key inside arithmetic as everywhere else,
and `$[ ]` is bash's older spelling of `$(( ))`:

```sh
m["x-y"]=4
echo $(( m["x-y"] * 2 )) $[ 1 + 1 ]
```

```output
8 2
```

## Conditionals

`[[ … ]]` never splits or globs its operands. It has `&& || ! ( )`, pattern
`==`/`!=` (quoted text is literal), string `< >`, numeric `-eq -ne -lt -le -gt
-ge`, file tests including `-nt -ot -ef`, `-v name` for "is set", `-R name`
for "is a nameref", `-o opt` for "is this option on", and `=~`.
The right side of `&&` or `||` is not even expanded when the left side decides
the answer.

```sh
name=prefix-1 other=y
[[ $name == prefix* && -n $other ]] && echo "both hold"
line="port=8080"
[[ $line =~ ^([a-z]+)=(.*)$ ]] && echo "${M[1]} is ${M[2]}, and ${BASH_REMATCH[1]} in bash's name"
```

```output
both hold
port is 8080, and port in bash's name
```

**[hibr]** `=~` puts its captures in `M`, and fills bash's `BASH_REMATCH`
with the same values; the `match` builtin fills `M` only --
[0004](adr/0004-regex-captures-go-to-M.md).

`test` and `[` are there as well.

## Maps, arrays and nesting

One value model: a variable is a scalar or an ordered map, and an array is just
a map with numeric keys. Subscripts chain, so nesting needs no new syntax.

```sh
h[users][omar][role]=admin          # intermediate levels are created as needed
h[users][ana][role]=dev
echo ${h[users][omar][role]}
echo ${!h[users][@]}                # keys at that level
echo ${h[users][omar][@]}           # values at that level
echo ${#h[users][@]}                # entry count
cfg=([host]=localhost [port]=8080)
echo "${cfg[host]}:${cfg[port]}"
a=(one two three); a[7]=eight       # sparse
echo "keys ${!a[*]}, count ${#a[@]}"
unset a[1]
echo "${a[@]:1:2}"                  # slices
```

```output
admin
omar ana
admin
2
localhost:8080
keys 0 1 2 7, count 4
three eight
```

### What a subscript means

One syntax serves two purposes, so there is a rule:

| subscript | read as |
|---|---|
| all digits — `a[2]` | the literal key `2`, leading zeros and all: `a[010]` is the key `010`, where bash reads 8 ([0006](adr/0006-arrays-are-sparse-maps.md#amendment--a-leading-zero-is-part-of-the-key)) |
| contains an operator — `a[i+1]` | arithmetic |
| a bare name — `cfg[host]` | its value when that is a number, the literal key otherwise |
| **quoted** — `h["content-type"]` | **always the literal key** |
| negative — `a[-1]` | counted back from the highest key; on a scalar, bash's `bad array subscript` |
| any subscript of an array made with `declare -A` | the literal key, after expansion, as in bash |

The quoted form is the escape hatch, and it is the one quoting already implies
everywhere else. Without it a hyphen is an operator, so an unquoted
`head[content-type]` reads as `content - type` and lands on the key `0`,
silently and in both directions:

```sh
h["content-type"]=applicaton/json
echo "${h["content-type"]}"
echo "${!h[@]}"

h[content-type]=elsewhere     # unquoted: still arithmetic
echo "${!h[@]}"
```

```output
applicaton/json
content-type
content-type 0
```

A quoted key may hold anything, an `=` included: `m["k=v"]=2` sets the key
`k=v`, where until 0.99.400 the assignment was cut at that `=` and emptied
the map. That is why `json parse` can hand back a document with any field
name at all and every field stays reachable. See
[decision 0006](adr/0006-arrays-are-sparse-maps.md).

`"${a[@]}"` gives one field per entry; `"${a[*]}"` joins them with the first
character of `IFS`. Unquoted, both split.

### Reaching a name held in a variable

```sh
coproc w1 cat
w=w1
to="$w[out]"
from="$w[in]"
send "${!to}" hello           # ${!ref} follows subscripts, and nests
recv "${!from}" reply
echo "$reply"
```

```output
hello
```

## Functions with real signatures

```sh
fn greet(name, greeting = "hello") { echo "$greeting, $name"; }
fn add(int a, int b) -> int { ret $((a + b)); }
fn tally(label, ...rest) { echo "$label: ${#rest[@]} items"; }
fn conf(map m, str key) { echo "${m[$key]}"; }
fn at(int? col = "", int row = 1) { echo "col=[$col] row=$row"; }
greet world; greet world hi
tally fruit apple pear fig
c=([host]=localhost); conf c host
at; at "" 3
add 2 x 2> /dev/null || echo "add refused a word: status $?"
```

```output
hello, world
hi, world
fruit: 3 items
localhost
col=[] row=1
col=[] row=3
add refused a word: status 2
```

Parameters become locals, in order; `$1` and `$@` still work. Types are `int
num str path arr map any`, checked on every call. A type ending in `?` also
accepts the empty string, so `int? col = ""` is an optional integer, and
`at "" 3` passes an empty one on purpose -- see
[0024](adr/0024-a-type-can-allow-empty.md). A missing argument without a
default, a surplus argument without `...rest`, or a wrong type fails the call
with status 2 and the body does not run. `arr` and `map` parameters take a
variable's name and bind a copy. The old `name() { … }` form still works,
unchecked.

**Results without a subshell.** `ret` puts a value in the result slot; `:=` runs
a command and binds that slot to a variable. For a builtin, a module's command
or a function, nothing forks. A **program** has no slot to fill, so `:=` takes
its standard output instead, with trailing newlines removed, the way `$( )`
does -- one fork, the same fork `$( )` costs
([0038](adr/0038-the-slot-takes-a-programs-output-too.md)). A function that
prints rather than calling `ret` still binds nothing.

<!-- setup
fn add(int a, int b) -> int { ret $((a + b)); }
mkdir src; touch src/a.c src/b.h
-->
```sh
add 2 3; echo "RET=$RET"
sum := add 10 32; echo "sum=$sum"
fn pair() { ret left right; }
p := pair            # several values become an array
echo "${#p[@]}: ${p[*]}"
need ls              # a module's builtins bind too
files := ls -q src
echo "${#files[@]}: ${files[*]}"
```

```output
RET=5
sum=42
2: left right
2: a.c b.h
```

`:=` clears the slot first, so a command that never sets it binds an empty
value, and it tells builtins they are being bound so they fill the slot without
printing. A function that should print uses `echo`; `$( )` still works and still
forks.

The binding is the function's, never the builtin's inside it. Since 0.99.370
a function that does not call `ret` binds empty, even when its last command
left something in the slot -- and is named once on standard error when it
did, since a script written for the old rule, which bound that leftover,
reads empty now. `ret -k` hands on what the last command left, a map or a
list included, as the function's own. The builtin inside still prints in
both cases, because it is the function that is being bound:

```sh
fn shout(w) { str upper "$w"; }
x := shout hi; echo "x=[$x]"
fn loud(w) { str upper "$w"; ret -k; }
y := loud hi; echo "y=[$y]"
```

```output
HI
hibr: shout: bound with := and gave nothing with ret, so it bound empty; its last command left a value -- end shout with `ret -k` to pass that on, or `ret VALUE`
x=[]
HI
y=[HI]
```

`local` gives dynamic scoping as in bash: a called function sees its caller's
locals, and every binding is restored on return, including its export flag.

## Declared command-line arguments

No `getopts` loop, no `shift`, no `case`:

```sh
prog() {
  opt .  "Frobnicate the widgets"
  opt -v --verbose  verbose         "Chatty output"
  opt -n --count    count  int=1    "How many times"
  opt -o --output   out    path!    "Where to write"     # ! = required
  opt -t --tag      tags   str+     "A tag, repeatable"  # + = collects an array
  args "$@" || return
  echo "verbose=$verbose count=$count out=$out tags=[${tags[*]}] rest=[${ARGS[*]}] \$1=$1"
}
prog -vn3 -o log.txt --tag a --tag b x y
prog --count=5 --output=log.txt
prog -o log.txt -t one -t two -- -notanopt
prog -v 2> /dev/null || echo "no --output: status $?"
```

```output
verbose=1 count=3 out=log.txt tags=[a b] rest=[x y] $1=x
verbose=0 count=5 out=log.txt tags=[] rest=[] $1=
verbose=0 count=1 out=log.txt tags=[one two] rest=[-notanopt] $1=-notanopt
no --output: status 2
```

After `args`, `$verbose` is 1 or 0, `$count` has been type-checked, `${tags[@]}`
holds every `--tag`, and positional arguments are in `${ARGS[@]}` and in `$1
$2 …`. It accepts `--count=3`, `--count 3`, `-n3`, bundled `-vn3`,
`--no-verbose`, and `--`. `-h`/`--help` prints a usage table generated from the
declarations. On an error it prints the reason and the usage and returns 2; at
the top level of a script that also ends it, and inside a function or `try` it
just returns. `args` uses its declarations up: the next `args` starts from the
`opt` lines before it, so a function can declare and parse on every call, and
two functions never see each other's options.

## Errors

<!-- setup
something() { [ "$1" = up ] && ret "fetched $1" || fail "no route to $1"; }
-->
```sh
fn fetch(str url) {
  try something "$url"
  [ "$ERR" -eq 0 ] || fail "fetch failed: $ERRMSG"
  ret "$RET"
}
r := fetch up; echo "$r"
try fetch down; echo "$ERRMSG"
```

```output
fetched up
fetch failed: no route to down
```

`fail [-s status] message` sets `$ERRMSG` and returns from the function, as the
error-shaped twin of `ret`. `try command…` runs a command with failure caught:
it sets `$ERR` (0 or 1), `$ERRSTATUS` and `$ERRMSG` and always succeeds itself;
inside it neither `set -e` nor the `ERR` trap fires.

```sh
fn risky(str what) { fail "cannot reach $what"; }
try risky example.com
echo "ERR=$ERR ERRSTATUS=$ERRSTATUS ERRMSG=$ERRMSG"
try true
echo "after success: ERR=$ERR"
```

```output
ERR=1 ERRSTATUS=1 ERRMSG=cannot reach example.com
after success: ERR=0
```

`trap 'handler' ERR` runs on any failure outside a tested context, and
`trap 'handler' EXIT` runs on the way out — including out of a subshell, a
command substitution, a background job or a pipeline element, while an
*inherited* trap still fires only once, in the parent.

Three more things that stop a script rather than letting it limp on: an unset
variable under `set -u`, a `${x:?message}` guard, and an assignment to a
readonly or to a declared type that refuses the value. Each prints the reason
and, in a non-interactive shell, leaves; an interactive one abandons the line.
An assignment in front of a command, `r=2 cmd`, only warns, as in bash:

```sh
( readonly r=1; r=2; echo never ) 2>&1; echo "status $?"
```

```output
hibr: r: readonly variable
status 1
```

**[hibr]** `set -e` is scoped to the tested pipeline: its exemption does not
reach into the bodies of functions that pipeline calls, and any failing
stage fails the pipeline for it, whether `pipefail` is on or not —
[0002](adr/0002-errexit-is-scoped.md). `set -o pipefail` is bash's, and
changes what `$?` and a condition see: the rightmost failing stage's status. A pipeline stage, a `( )` and a
background job each keep errexit, as bash's do, so `{ false; echo X; } |
cat` stops at `false`; only `$( )` drops it, unless `inherit_errexit` is on.
A function's own `return N` is its answer rather than a failure, so
`if f`, `f || x` and `f && x` test it as in bash, and an untested `f`
that returns non-zero stops the script.
`!` never trips it, as POSIX says.

## Strict expansion

`set -S` changes one rule: the result of an expansion is never split and never
globbed. What you write splits; what expands does not.

```sh
count() { echo "$#"; }
f="my file.txt"; empty=""
echo "default: $(count $f) $(count $empty)"
set -S
echo "strict:  $(count $f) $(count $empty)"
```

```output
default: 2 0
strict:  1 0
```

An empty expansion still disappears under `-S`, the same as it does by default
and the same as in zsh; only a quoted `"$empty"` gives an empty argument.

A glob behaves the same way: `count $g` with `g="*.c"` counts every `.c` file by
default and exactly one argument — the literal `*.c` — under `set -S`.

A pattern is a glob too. Under `-S` a pattern that comes from a variable --
in `case`, on the right of `[[ == ]]`, in `${x#$p}` and its kin -- matches
only itself, exactly as if it had been quoted:

```sh
p="a*"
case abc in $p) echo "default: $p matches abc" ;; esac
set -S
case abc in $p) echo "strict: matches" ;; *) echo "strict: $p is only itself" ;; esac
case "a*" in $p) echo "strict: $p matches a*" ;; esac
```

```output
default: a* matches abc
strict: a* is only itself
strict: a* matches a*
```

Text written inside `${x:+…}`, `${x:-…}` or `${x:=…}` is written, not
expanded, so under `-S` it still splits and globs; an expansion inside it
still does neither:

<!-- setup
mkdir .h
-->
```sh
# in a directory whose one hidden directory is .h
c() { echo "$# [$*]"; }
g="./.*/"
on=1
c ${on:+a b} ${on:+./.*/} ${on:+$g}
set -S
c ${on:+a b} ${on:+./.*/} ${on:+$g}
```

```output
4 [a b ./.h/ ./.h/]
4 [a b ./.h/ ./.*/]
```

It guards the value that arrives in a word, not the word you wrote: `$dir/*`
still globs under `-S`, because that `*` is not the result of an expansion.
Whether it should become the default is settled, with the measurements, in
[0009](adr/0009-strict-expansion-is-opt-in.md).

The last line is the deliberate cost, and the point: `rm -rf $dir/*` can no
longer become `rm -rf /*` because `$dir` was empty. It is off by default.

## Strict checks

`strict` refuses, in the file that says it, the two things a shell script most
often gets wrong without anything failing: a function defined twice, and a
function creating a global because a `local` was forgotten.

```sh
cat > demo.hibr <<'EOF'
strict
greet() { echo hello; }
greet() { echo hi; }
tally() { total=1; }
tally
echo "total=${total-unset}"
keep() { local n; n=1; declare -g seen=yes; }
keep
echo "seen=$seen"
EOF
"$HIBR" demo.hibr 2>&1
```

```output
hibr: demo.hibr:3: greet is already defined at line 2 (strict functions)
hibr: demo.hibr:4: total is not declared -- local total, or declare -g total (strict vars)
total=unset
seen=yes
```

The first definition stays, the undeclared assignment is not made, and each
refused command fails -- status 2 for the definition, 1 for the assignment --
so `set -e` stops there. A function may still assign anything that already
exists, a `local` of its own or of a function that called it, and anything it
creates with `local`, `declare` or `declare -g`; and a name the shell sets
on the script's behalf is never taken for a new global -- `REPLY`, `M`,
`BASH_REMATCH`, `PIPESTATUS`, `MAPFILE`, `OPTARG`, `OPTIND`, `RET`,
`RET_RIGHT`, `ERR`, `ERRMSG`, `ERRSTATUS`, `CMD`, `REMOTE`, the `PWD` and
`OLDPWD` that `cd` keeps, the `HIBR_KITTYID` the console keeps for its
pictures, and `_`, so a `cd`, and the `_` that
`read -r k v _` throws a field into, are never refused whatever the
environment held. Name the checks to take only
some -- `strict functions vars` -- and `strict off vars` to put one back;
`strict expansion` is `set -S` for this file alone, and `strict -p` lists what
is on. "This file" is `$BASH_SOURCE`, so a function is checked by the file it
was defined in, wherever it is called from. The desktop's own window manager
and widgets, and every app, pane, desk accessory and strip module, run under
all three -- plain `strict` -- with every list they split held in an array,
`read -ra list <<< "$words"`. Why it is per file, and what
it deliberately does not catch, is [0023](adr/0023-strict-is-per-file.md).

`$LINENO` is the line of the command running, counted in its own file -- for a
function, the file it was defined in -- as bash counts it.

## Reading a script, and checking it first

A script runs a command at a time, as it is read, the way bash runs one: a
syntax error late in a file stops it there, after the lines before it have
run, with status 2. Piped in, each command runs as soon as its last line has
arrived, and a `read` in the script takes the script's own next line, as it
does in bash.

`hibr --checkfirst` (or `set -o checkfirst`, or `shopt -s checkfirst`)
parses the whole text first instead -- a script file, `-c` text, standard
input, or a file `source`d while it is on -- and runs none of it when it
does not parse:

```sh
printf 'echo ran\nif\n' > late.sh
"$HIBR" late.sh 2>&1; echo "status $?"
"$HIBR" --checkfirst late.sh 2>&1; echo "status $?"
```

```output
ran
hibr: unexpected end of input
status 2
hibr: unexpected end of input
status 2
```

Standard input is read whole under `checkfirst`, so nothing streams. `eval`,
traps and `$(…)` run as read either way. Why both, and the one case piped
input cannot match bash, is [0026](adr/0026-a-script-runs-as-it-is-read.md).

## A dry run

`hibr --plan script` runs the script's own logic -- variables, functions,
loops, reading files and standard input -- but refuses everything that would
change the machine, and says so, one line each:

```sh
printf 'echo built > out.txt\ncurl -sO https://example.com/app.tgz\nn=$(grep -c . job.sh)\necho "job.sh has $n lines"\nrm -rf build\n' > job.sh
"$HIBR" --plan job.sh 2>&1; echo "status $?"; ls
```

```output
hibr: plan: job.sh:1: would write out.txt
hibr: plan: job.sh:2: would run curl -sO https://example.com/app.tgz
job.sh has 5 lines
hibr: plan: job.sh:5: would run rm -rf build
status 1
job.sh
```

What it refuses, and what it lets through:

| | in a plan |
|---|---|
| `>`, `>>`, `&>`, `<>`, `>\|`, `{fd}>` | open `/dev/null` instead, recorded -- unless inside the plan's own `$TMPDIR` |
| `/dev/tcp`, `/dev/udp`, `/dev/tls`, `/dev/unix` | open `/dev/null`, recorded as a connection |
| a program known only to read | runs: `cat grep head tail wc ls stat find` (no `-delete`, `-exec`) `sed` (no `-i`) `sort` (no `-o`) `jq diff date` and the like, and `git status log diff show` and other reading subcommands |
| `mktemp`, and `rm mkdir touch cp mv ln chmod rmdir` | run when every path they are given is inside the plan's own `$TMPDIR` |
| any other program | refused and recorded, status 1, no output |
| `exec`, `kill` (but `kill -0`), `listen` | refused and recorded |
| `mod load`, `need` | refused and recorded -- except a module that only computes, `math` or `md`, named by name; it is found on the module path and never in the current folder |

A plan gets a scratch `$TMPDIR` of its own, removed when it ends, so a
script that makes a temporary file and reads it back follows its own logic.
A terminal on standard input is replaced by `/dev/null`. The records go to a
copy of standard error taken at the start, so a script's own `2>/dev/null`
cannot hide them; with `--agent` each is a line of JSON keyed `plan`.

What a plan cannot do, stated plainly: a refused program fails, so a script
that needed its result -- under `set -e`, at once -- stops there, and the
plan is partial; a branch that depends on a write having happened takes the
other way. `awk` is refused, because whether an awk program writes cannot
be told from its text, and a `sed` script's own `w` command is not caught
for the same reason; every program that runs another is refused --
`env` with arguments, `timeout`, `xargs`, `nice`, `sudo`, `sh -c` -- since
letting one through would let anything through. A plan reads whatever the
script reads. Why each choice is [0027](adr/0027-a-dry-run-refuses-what-it-cannot-show-is-harmless.md).

## Agent mode

For a script a program runs rather than a person -- a language model's, a
build's -- `hibr --agent` (or `set -o agent`) makes errors one line of JSON
each, turns on `set -u`, strict expansion and `checkfirst`, and swaps a terminal on
standard input for `/dev/null` so nothing waits on a person who is not
there. `HIBR_TIMEOUT=seconds` bounds each foreground process: TERM, KILL two
seconds later, status 124.

```sh
printf 'echo start\necho "$missing"\n' > run.sh
"$HIBR" --agent run.sh 2>&1; echo "status $?"
HIBR_TIMEOUT=1 "$HIBR" --agent -c 'sleep 30; echo "status $?"' 2>&1
```

```output
start
{"error":"missing: unbound variable","file":"run.sh","line":2,"source":"echo \"$missing\""}
status 1
{"error":"timed out after 1 seconds (HIBR_TIMEOUT)","file":"command line","line":1}
status 124
```

A syntax error adds its column. The timeout bounds processes, not the shell's
own work: a builtin, a function or a loop is not a process to end. Why each
choice, and what it leaves out, is [0025](adr/0025-agent-mode.md).

## Explaining a script

`hibr --explain script` parses a script, runs none of it, and names each
common mistake it finds, with the line and what to write instead:

```sh
printf 'cd build\nrm $out\nres := uname | cat\n' > go.sh
"$HIBR" --explain go.sh 2>&1; echo "status $?"
```

```output
hibr: go.sh:1: cd-unchecked: cd can fail, and then everything after it runs in the wrong directory; write cd ... || exit
hibr: go.sh:2: unquoted-path: rm is handed $out unquoted: a blank or a * in its value makes more paths than meant; write "$out"
hibr: go.sh:3: bind-in-a-stage: := in a pipeline stage binds in a child of its own, so the variable is still unset afterwards; bind it on a line of its own, or read the value inside a { ... } stage
status 1
```

Status is 0 for a clean script, 1 when anything was found and 2 for a
syntax error. `-c 'text'` and standard input work as they do for running;
with `--agent` each finding is a line of JSON keyed `warning`. The rules:

| rule | what it catches |
|---|---|
| `unquoted-path` | an unquoted expansion handed to `rm`, `mv`, `cp`, `rmdir`, `ln`, `chmod`, `chown`, `chgrp`, `touch` or `mkdir` |
| `cd-unchecked` | a `cd` outside a condition, in a script that never says `set -e` (`cd /` is let through) |
| `for-ls` | `for f in $(ls)` |
| `test-unquoted` | `[ $x = y ]`, where an empty `$x` leaves the test a word short; not `$#`, `$?`, `${#x}`, nor a variable the script only ever gives a number |
| `bind-in-a-stage` | `x := cmd \| other`, where the binding happens in the stage's own child and nothing can read it |
| `unset-quoted-key` | `unset 'm[$k]'`, which here removes a key literally named `$k` |
| `local-self-ref` | `local a=$1 b=${m[$a]}`, where `b` reads `a` before it is assigned |
| `local-masks-status` | `$?` read right after `local x=$(cmd)`, which is `local`'s status |
| `dead-return` | a failing `return` straight after `ret`, which has already ended the function |
| `bind-no-ret` | `x := f`, where `f` is defined in the file and never calls `ret`: that binds nothing, as a program that prints nothing does; end `f` with `ret VALUE`, or `ret -k` to pass on what its last command left |
| `bare-key` | `${m[row]}` with `row` never assigned, on an array this file makes without `-A` |
| `callback-forks` | a `$( )`, a backquote or a `<( )` inside a function the desktop calls between frames -- one ending `_draw`, `_dirty`, `_idle`, `_key`, `_click`, `_mouse`, `_wheel`, `_paste`, `_copy`, `_cut` or `_scroll`, a ticker the file registers with `dt_ticker`, or anything in the file those call. `$(< file)` starts nothing and is let through, and so is a line carrying a `# fork: reason` comment saying why the fork is cheap there |
| `predicate-errexit` | under `set -e` (or `-e` on the `#!` line), a function of this file called as a condition -- `if f`, `while f`, `f \|\| …`, `f && …`, `! f`, `if v := f` -- whose body can end on a command that fails: a `[[ ]]`, a builtin whose status is an answer (`[`, `test`, `false`, `command`, `type`, `hash`, `match`, `rsub`, `read`, `let`, `getopts`, `wait`, `kill`, `cd`, `pushd`, `popd`, `json`, `need`, `mod`, `source`, `.`, `shift`), a call to a function or a program. hibr's errexit reaches into the function however the call is tested ([0002](adr/0002-errexit-is-scoped.md)), so a "no" there stops the script; end it with `\|\| return 1`. `(( ))`, `return`, the builtins that only say or set something, and a function of the file that ends on `exit` or `fail` (a `die`) are let through; each function is named once, at its first such call |

The rules live in a module, `lint`, loaded only by `--explain`, so running a
script never pays for them. bash's own `set -e`-inside-a-condition trap --
a failure there being ignored -- is not a rule, because hibr's errexit
already reaches into those functions; `predicate-errexit` is the other side
of that choice, the function that meant to answer no.
A predicate defined in another file, read with `.`, is out of its reach.

## Where to go next

| | |
|---|---|
| [The grammar](grammar.md) | The formal definition: EBNF, precedence, expansion order |
| [Builtins](builtins.md) | Every builtin, what it takes and what it gives back |
| [Text, regex and JSON](data.md) | `str`, `arr`, `json`, `match`, `rsub`, operation by operation |
| [Cookbook](cookbook.md) | Whole tasks solved end to end |
| [Decisions](adr/README.md) | Why any of this differs from bash |

---

[← documentation index](README.md) · [← project README](../README.md)
