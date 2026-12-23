# hibr, for a language model

hibr is a shell that runs the bash you already write. It also has, built
in, most of what a bash script reaches for an outside program to do: JSON,
HTTP, regular expressions, text and arrays, sockets, hashes and base64, CSV
and PostgreSQL. A script that knows this is shorter and faster, and it is
safer, because a value never has to survive being pasted into another
language's text.

Read this page before writing hibr. It says where hibr differs from bash,
what to reach for in place of a program, and how to check what you wrote.
Every example on it was run by hibr and its output pasted under it, and
`tests/531-doc-examples.t` runs them all again on every build.

## How to work

1. Write the script as bash, then go through **Reach for this, not that**
   below and replace each outside program that has a hibr answer.
2. `hibr -n script` parses it without running anything.
3. `hibr --explain script` names the common mistakes without running
   anything, and exits 1 if it found one. Fix everything it reports.
4. `hibr --plan script` runs the script's own logic but refuses every
   write, connection and program it is not sure only reads, and lists each
   one. Use it before the first real run of anything that changes things.
5. Run it. A script that a program, not a person, will read should run
   with `hibr --agent`, which reports errors as one line of JSON each.

When you are unsure what something does, run it: `hibr -c '...'` takes a
second. Inside the shell, `help` lists every builtin with one line each,
but `help NAME` does not describe one command. For a builtin's full
reference, read `docs/builtins.md`; for a module, its
`mods/NAME/README.md`. Both are in the source tree at
https://github.com/osakka/hibr; the installed package does not include
them. This page describes hibr 0.99.604 and later: `hibr --version` says
which one you have, and an older one lacks some of what is here.

## A script, start to finish

The shape most tools want: `strict` for the file, `set -euo checkfirst`,
the modules it needs said up front, a one-line comment above each
function, typed parameters, results through `:=`, and its own arguments
declared with `opt` and `args`, which give `-h` and a refusal with status 2
for nothing more:

```sh
cat > tool.hibr <<'E'
#!/usr/bin/env hibr
# tool -- what this script does, in one line.
strict
set -euo checkfirst
need fetch

declare -g ITEMS_URL="http://127.0.0.1:1/items"

# Whether a name is one this tool accepts.
fn valid(str name) {
	[[ $name =~ ^[a-z][a-z0-9-]*$ ]] || return 1
}

# The request body for one item, as JSON.
fn body(str name, int count) {
	local req text
	json parse req '{"tags":[]}'
	json set req .name "$name"
	json set req .count "$count"
	text := json emit req
	ret "$text"
}

opt . "Make an item"
opt -n --count count int=1 "How many"
opt -d --dry dry "Print the request, send nothing"
args "$@"
[ "${#ARGS[@]}" = 1 ] || { echo "tool: name one item" >&2; exit 2; }
name=${ARGS[0]}
valid "$name" || { echo "tool: not a name: $name" >&2; exit 2; }
b := body "$name" "$count"
if [ "$dry" = 1 ]; then echo "$b"; exit 0; fi
r := fetch post "$ITEMS_URL" -H 'Content-Type: application/json' -d "$b" || exit 1
[ "${r["status"]}" = 201 ] || { echo "tool: the server said ${r["status"]}" >&2; exit 1; }
echo "made $name"
E
"$HIBR" --explain tool.hibr; echo "explain: $?"
"$HIBR" tool.hibr --dry --count 3 shelf-1
"$HIBR" tool.hibr --dry 'Bad Name'; echo "status $?"
"$HIBR" tool.hibr -h
```

```output
explain: 0
{"tags":[],"name":"shelf-1","count":3}
tool: not a name: Bad Name
status 2
usage: tool.hibr [options] [args...]
  Make an item

  -n, --count COUNT  How many (int, default 1)
  -d, --dry          Print the request, send nothing
  -h, --help         show this help
```

`$0` and `${BASH_SOURCE[0]}` are the script's path as it was run, which
has no `/` at all when it was run as `hibr tool.hibr`, so its own folder is
`here=${BASH_SOURCE[0]%/*}; [[ $here == "${BASH_SOURCE[0]}" ]] && here=.`,
and a library beside it is `. "$here/lib.hibr"`. A word given to `args` that starts
with `-` is read as an option, so whoever runs the script types `--`
before values that may (`tool -- -dash`); the script passes `"$@"` as it is.

## The habits that make hibr scripts bad

These five turned up when about 28,000 lines of hibr that language models
wrote were searched for them, most of each in one or two repositories. The
counts come from a rough search and are a size, not a measurement. Each
section later on this page shows the right way in full.

- **Building JSON by pasting strings**, as in
  `"{\"name\":\"$name\"}"`: about 330 times. A quote, a backslash or a
  newline in the value makes invalid JSON or a different document. Build a
  map, or use `json set`, and let `json emit` write it.
- **`$( )` around a builtin or one of the script's own functions**: about
  290 times. Each one starts a child process, and anything the function
  changes is lost when it ends. `x := cmd` takes a builtin's answer or a
  program's output with no child; a function answers with `ret`.
- **Running a second `hibr -c` to read JSON** that another command printed.
  Parse it where you are: `out := cmd; json parse R "$out"`.
- **Outside programs for what is built in**: `sed`, `grep`, `cut`, `wc`,
  `head`, `base64`, `curl` and `jq`, each a process per call.
- **`cmd | while read`** where `while read ...; done < <(cmd)` keeps the
  loop's variables in this shell.

## Write bash, and mind these differences

Ordinary bash -- variables, quoting, `if`/`case`/`for`/`while`, functions,
pipelines, redirections, here-documents, `$(…)`, `$((…))`, `[[ … ]]`,
arrays, parameter expansion, `trap`, job control -- behaves as in bash.
Where hibr is deliberately different:

| bash | hibr |
|---|---|
| `set -e` is switched off inside a function called from a condition (`if f`, `f \|\| …`) | only the tested pipeline is exempt; a failure inside a function it calls still stops the script |
| a failing `((expr))` trips `set -e` | `((expr))` never trips `set -e`; its status is a value |
| `set -e` stops only when a pipeline's last stage fails, unless `pipefail` is on | any failing stage stops it, with or without `pipefail`; `set -o pipefail` makes `$?` and `if` see the rightmost failing stage, as in bash, so `set -euo pipefail` works as written |
| `=~` captures into `BASH_REMATCH` | the same, and into `M` too: `${M[1]}` is shorter; `match` fills only `M` |
| functions return data by printing it | `ret value` sets the result slot; `x := f args` binds it without a fork |
| an indexed array is a list | arrays are sparse ordered maps; subscripts chain: `${m[a][b]}` |
| an indexed array's subscript is arithmetic, an associative one's a key | the same for `declare -A`; an array made without it reads `h[content-type]` as `content - type`, so quote a literal key: `h["content-type"]` |
| `{$a,$b}` brace-expands | brace expansion is literal-only |
| `**` needs `shopt -s globstar` | `**` is always on, and never follows symlinked directories |
| `extglob` is an option | extended patterns always work, in `case`, `[[ ]]` and filename globs alike |
| `${#s}` counts bytes in some locales | `${#s}` and `${s:i:n}` count characters; `bytes len` counts bytes |
| unquoted expansions split and glob | the same by default; `set -S` or `strict expansion` stops it |
| `"${x:-the machine's zone}"` does not parse | an apostrophe inside `${…}`'s own text is just a character |
| `echo a=~` expands the tilde | only a real assignment does: `x=~`, `PATH=~/bin:~/x` |
| `declare d` leaves `d` unset until assigned | a declared name is set at once, to the empty string, so `${d-x}` is empty and `[[ -v d ]]` true; `local x` alone still leaves it unset |

A script runs a command at a time, as it is read, as in bash: a syntax
error late in a file stops it there, after the lines before it have run.
`hibr --checkfirst` (or `set -o checkfirst`, and agent mode) parses the
whole script first, so a script that does not parse runs none of it:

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

Other things that are the same as bash but catch people out: a quoted
`"$x"` never splits; leading zeros are octal in arithmetic (`$((08))` is an
error); `local a=$1 b=${m[$a]}` cannot see the `a` it is declaring; and
the last stage of a pipeline runs in a child, so `cmd | json parse R`
leaves `R` empty here, as `cmd | read x` leaves `x` empty in bash.

## `set -e` reaches into your functions

In bash, a function called from a condition -- `if f`, `f || …` -- runs
with `set -e` off. In hibr it does not
([ADR 0002](adr/0002-errexit-is-scoped.md)): a command that fails inside
the function stops the script, however the call was tested, and so does
one inside code run by `eval` or `.`. The script's own syntax in a tested
position -- a `{ }` group, a `( )`, a loop, a `case` -- is exempt, as in
bash, but a function called inside it is not.

So **a predicate ends with `|| return 1`.** A function whose answer is its
status must not end on a bare test, or a "no" stops the script:

```sh
set -e
fn big(int n) { [[ $n -gt 5 ]] || return 1; }
if big 3; then echo big; else echo small; fi
fn bad(int n) { [[ $n -gt 5 ]]; }
if bad 3; then echo big; else echo small; fi
echo "not reached"
```

```output
small
hibr: errexit: command failed with status 1
```

## Reach for this, not that

Each line replaces a program, and with it a fork, with something already
in the shell. A module loads itself the first time its command is used;
`need NAME` at the top of a script says so up front and fails cleanly
where it is missing.

| instead of | write |
|---|---|
| `jq -r .a.b`, `python3 -c 'import json…'` | `json parse R "$text"` then `${R["a"]["b"]}`, or `json get R .a.b` |
| `"{\"k\":\"$v\"}"` | `json parse R '{}'; json set R .k "$v"; body := json emit R` |
| `curl`, `wget` | `need fetch`; `r := fetch post URL -H … -d "$body"`, then `${r["status"]}` and `${r["body"]}` |
| `nc`, `socat` | `exec {fd}<>/dev/tcp/host/port`, `/dev/tls/…`, `/dev/unix/path`; `listen port handler` to serve |
| `psql`, `sqlite3` | `need pg` ([mods/pg](../mods/pg/README.md)), or `need db` for a local column store |
| `sed 's/a/b/g'` | `y := rsub -g "$x" a b`, or `${x//a/b}` for a plain pattern |
| `grep -q PAT` | `match "$line" 'PAT'` or `[[ $line =~ PAT ]]` |
| `grep PAT file` | `while IFS= read -r l; do match "$l" 'PAT' && …; done < file`, or `lines grep PAT file` |
| `cut -d: -f1`, `awk '{print $2}'` | `IFS=: read -r a _ <<< "$l"`, `read -r _ b _ <<< "$l"`, `str split "$l" : parts` |
| `wc -l < file`, `head -n 5` | `mapfile -t L < file` then `${#L[@]}`; `mapfile -t -n 5 L < file` |
| `wc -c` | `n := bytes len "$x"` (`${#x}` counts characters) |
| `tr a-z A-Z` | `${x^^}`, `${x,,}`, `u := str upper "$x"` |
| `cat file` into a variable | `x=$(< file)`: read in the shell, no `cat` and no child process |
| `basename`, `dirname` | `${f##*/}`, `${f%/*}` |
| `base64`, `base64 -d` | `need bytes`; `e := bytes b64 "$x"`, `d := bytes unb64 "$e"` |
| `sha256sum file` | `h := bytes sha256 -f file` |
| `date +%s`, `date +%F` | `$EPOCHSECONDS`, `$EPOCHREALTIME`, `printf '%(%F)T' -1` |
| `sleep 0.1` in a loop | `need sys` once, then `sleepms 100`; to wait for something, wait for it (`read -t`, `pg notice`) |
| `bc`, `awk` for decimals | `need math`; `r := math "1.5 * 4 / 3"` gives `2`, and `52 / 3` gives `17.3333333333333`: a whole result has no point |
| `seq 1 10` | `for ((i = 1; i <= 10; i++))` |
| `tar`, `unzip` | `need archive` ([mods/archive](../mods/archive/README.md)) |
| a CSV parser | `need csv`; `r := csv read -H file.csv`, then `${r[0]["name"]}` |
| `getopt`, a hand-written option loop | `opt` and `args` (below) |

## The result slot: `ret` and `:=`

`x := cmd` runs a command and binds its answer, with no subshell. A
builtin answers what it would have printed; a program on the PATH binds its
standard output, trailing newlines removed, as `$(…)` does
([ADR 0038](adr/0038-the-slot-takes-a-programs-output-too.md)). A function
answers with `ret`, which ends it, like `return`, and puts a value in the
slot. What a function prints still goes to the screen, and `x := f` does
not capture it: hand the value back with `ret`, or `ret -k` to pass on what
the function's last command left, a map included.

```sh
fn half(int n) { ret $((n / 2)); }
h := half 42
echo "$h"
up := str upper "shout"
echo "$up"
m["k"] := half 10
echo "${m["k"]}"
p := expr 6 \* 7
echo "$p"
fn shout(str s) { str upper "$s" u; ret -k; }
s := shout hi
echo "$s"
```

```output
21
SHOUT
5
42
HI
```

`$( )` around a function is the wrong tool twice over: it starts a child
process, and whatever the function changed dies with the child. And a
function that answers with `ret` prints nothing, so `$( )` gets nothing:

```sh
n=0
fn next() { n=$((n + 1)); ret "$n"; }
a := next
b := next
c=$(next)
echo "a=$a b=$b c=[$c] n=$n"
fn loud(s) { echo "${s^^}"; }
v := loud hi
echo "v=[$v]"
```

```output
a=1 b=2 c=[] n=2
HI
v=[]
```

`loud` printed `HI` while `v := loud hi` ran, and `v` stayed empty. Use `$( )` only where you want a child process.

A bare `ret` binds one empty element, not an empty list, and `ret` always
succeeds. A function that hands back a list that may be empty, or a value
and a failure together, fills a global the file declares
(`declare -ga FOUND`) and returns its status. `x := prog` binds a
program's output even when it fails, and `$?` is still its status.

## Functions with real signatures

```sh
fn greet(str name, greeting = "hello") { echo "$greeting, $name"; }
greet world
greet world hi
fn add(int a, int b) -> int { ret $((a + b)); }
sum := add 2 3
echo "sum=$sum"
add 2 x 2> /dev/null || echo "add refused a word: status $?"
```

```output
hello, world
hi, world
sum=5
add refused a word: status 2
```

`fn` always takes a parenthesised list, empty when there are no
parameters: `fn f() { ...; }`. Parameters become locals, in order. A
missing argument without a default, a surplus one, or one of the wrong type
fails the call with status 2 and the body never runs; `...rest` collects
the remainder into an array. Types: `int num str path arr map any`; a type
ending in `?` also accepts empty. A typed variable is `declare int n`,
which refuses a value that does not fit; `local int n` is not one -- it
makes two locals, `int` and `n`, and checks nothing.

```sh
fn at(int? col = "", int row = 1) { echo "col=[$col] row=$row"; }
at
at 7 2
at "" 3
fn tally(label, ...rest) { echo "$label: ${#rest[@]} -> ${rest[*]}"; }
tally fruit apple pear fig
```

```output
col=[] row=1
col=[7] row=2
col=[] row=3
fruit: 3 -> apple pear fig
```

## Maps, nested

```sh
h["users"]["omar"]["role"]=admin
h["users"]["omar"]["shell"]=hibr
h["users"]["ana"]["role"]=dev
echo "${h["users"]["omar"]["role"]}"
echo "${!h[users][@]}"
echo "${#h[users][omar][@]}"
cfg=([host]=localhost [port]=8080)
echo "${cfg["host"]}:${cfg["port"]}"
h["content-type"]=text/plain
echo "${h["content-type"]}"
```

```output
admin
omar ana
2
localhost:8080
text/plain
```

```sh
declare -A seen
for w in a-1 b+2 a-1 "c 3"; do
  [ -n "${seen[$w]}" ] && echo "again: $w"
  seen[$w]=1
done
echo "${#seen[@]} distinct: ${!seen[*]}"
```

```output
again: a-1
3 distinct: a-1 b+2 c 3
```

An array made with `declare -A` takes every subscript as a literal key, as
in bash. Without `-A`, quote every literal key. An unquoted subscript that is a bare name reads
that variable's value when it is a number, so `${m[row]}` inside a function
with a numeric `row` reaches the wrong entry without an error.
`unset m["$k"]` removes the key held in `$k`; bash's `unset 'm[$k]'`
removes a key literally named `$k` here.

## JSON, read and written

A parsed document is an ordinary nested map, with each value's JSON type
kept beside it: read it with subscripts, or with `json get` and a path.

```sh
json parse doc '{"name":"hibr","tags":["shell","c"],"meta":{"stars":42,"ok":true}}'
echo "${doc["meta"]["stars"]} ${doc["tags"][1]}"
json get doc .meta.stars n
echo "$n"
json type doc .meta.ok
json keys doc . top
echo "$top"
json set doc .meta.stars 43
json set doc .meta.note 007 -s
json emit doc
```

```output
42 c
42
boolean
name tags meta
{"name":"hibr","tags":["shell","c"],"meta":{"stars":43,"ok":true,"note":"007"}}
```

**To make JSON, never paste a value into JSON text.** Start from `{}` and
set each field: `json set` escapes the value, keeps a number a number and
`true` a boolean, and makes the objects and arrays a path names. **A value
that came from a person or a program -- a name, an image, an environment
value -- takes `-s`**, or `007` becomes the number 7 and `true` a boolean.
`x := json emit` takes the text without a fork. `json parse doc < file`
reads a file and `json emit doc > file` writes one, with a newline.

```sh
name='lab "x"'
json parse req '{}'
json set req .name "$name"
json set req .port 8080
json set req .debug false
json set req .tags[0] web
json set req .env.HOME /root
body := json emit req
echo "$body"
```

```output
{"name":"lab \"x\"","port":8080,"debug":false,"tags":["web"],"env":{"HOME":"/root"}}
```

A map the script filled itself emits too, but every value it holds is a
string there, since an assignment does not say what type it meant:

```sh
declare -A c=([image]=debian [cpus]=2)
c[env][LANG]=C.UTF-8
json emit c
```

```output
{"image":"debian","cpus":"2","env":{"LANG":"C.UTF-8"}}
```

To read what a command prints, bind it or redirect it. Piping into
`json parse` parses in the pipeline's last stage, a child, and the
variable is gone with it:

```sh
out := printf '{"id":7}'
json parse a "$out"
json parse b < <(printf '{"id":8}')
printf '{"id":9}' | json parse c
echo "a=${a["id"]} b=${b["id"]} c=[${c["id"]}]"
```

```output
a=7 b=8 c=[]
```

`json set` stores text: `json set r .env '{}'` makes the string `"{}"`,
not an object. An empty object or array goes in the document you parse to
start (`json parse r '{"env":{},"tags":[]}'`). A key of digits after a dot
is an object key; only `[n]` makes an array. To ask whether a key is
there, bind its type, `t := json type doc["models"]["$k"] .` -- `.` is the
entry itself: missing is empty with status 1 and says nothing, and a JSON
`null` is `null`. `arr push doc["tags"] "$tag"` appends to an array in a
document and keeps the other values' types; under `set -u`, read an
optional field as `${reply["error"]-}`.

```sh
json parse r '{"env":{},"error":null}'
json set r .codes.200 ok
json set r .list[0] x
t := json type r .missing; echo "missing: [$t] status $?"
t := json type r .error; echo "error: $t"
json emit r
```

```output
missing: [] status 1
error: null
{"env":{},"error":null,"codes":{"200":"ok"},"list":["x"]}
```

`json get` on an array or an object gives back its JSON text, not a list;
to walk one, use the map. A key holding a dot is quoted in a path, as in
jq: `json type doc '.models["gpt-4.1"]'`. A key held in a variable is
never pasted into a path -- a `"` in it would end the quote early, the same
mistake as pasting a value into JSON. Name it as a subscript of the
target instead, where the shell's quoting keeps it whole; every verb that
takes a path takes a target this way:

```sh
json parse doc '{"models":{"gpt-4.1":{"ctx":1048576}}}'
k=gpt-4.1
t := json type doc["models"]["$k"] .ctx
echo "$t"
json set doc["models"]["$k"] .ctx 2000000
json emit doc
```

```output
number
{"models":{"gpt-4.1":{"ctx":2000000}}}
```

```sh
json parse doc '{"user":{"name":"ana","roles":["admin","dev"]}}'
json get doc .user.roles r
echo "$r"
for role in "${doc["user"]["roles"][@]}"; do echo "role: $role"; done
n := json len doc .user.roles
echo "$n roles"
```

```output
["admin","dev"]
role: admin
role: dev
2 roles
```

## HTTP, as client and server

`fetch` is an HTTP client in the shell: kept connections, redirects,
logins, cookies, gzip, and TLS checked against the system's certificates.
Bound with `:=` it hands back a map of `status`, `type`, `headers` and
`body`. Here it talks to a server the script starts itself with `listen`,
which calls a handler for each connection with the connection as its
standard input and output:

```sh
port=$(( 20000 + $$ % 12000 ))
fn answer(peer) {
  local line out='{"id":7,"ok":true}'
  while IFS= read -r line && [ -n "${line%$'\r'}" ]; do :; done
  printf 'HTTP/1.1 201 Created\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s' "${#out}" "$out"
}
listen -f "$port" answer & server=$!
need fetch
json parse req '{}'
json set req .name 'lab "x"'
body := json emit req
until r := fetch post "http://127.0.0.1:$port/items" -H 'Content-Type: application/json' -d "$body" 2> /dev/null; do sleep 0.1; done
echo "status ${r["status"]}"
json parse made "${r["body"]}"
echo "id ${made["id"]}, ok ${made["ok"]}"
kill "$server"
```

```output
status 201
id 7, ok true
```

`fetch URL` alone prints the body; `-o file` writes it to a file. For a
real web application, `need webserve` gives routes, templates, JSON
replies, static files, logins against LDAP, sessions and server-sent
events on top of `listen` -- see
[mods/webserve](../mods/webserve/README.md) and
[Networking](networking.md).

## Text and arrays, in-process

```sh
s := str replace "a-b-c" "-" "+"
echo "$s"
str split "x,y,z" "," parts
echo "${#parts[@]} ${parts[1]}"
p := str pad "ab" 5
echo "[$p]"
n := str len "naïve"
echo "$n"
a=(pear apple fig apple)
arr sort a
arr uniq a
echo "${a[*]}"
```

```output
a+b+c
3 y
[ab   ]
5
apple fig pear
```

`str`: `len width upper lower trim slice index replace split join pad
starts ends contains repeat`. `arr`: `len push pop sort uniq reverse contains map
filter`. `arr sort` compares as text unless given `-n` (numbers) and
reverses with `-r`: `arr sort a -n`. `str pad` and `str width` count
display columns; lengths and slices count characters.

Reading a file is a redirection, not a program:

```sh
printf 'alpha 1\nbeta 22\ngamma 333\n' > data.txt
mapfile -t L < data.txt
echo "${#L[@]} lines, first: ${L[0]}"
total=0
while read -r name n; do
  total=$((total + n))
done < data.txt
echo "total $total"
whole=$(< data.txt)
echo "${#whole} characters, the last newline dropped"
```

```output
3 lines, first: alpha 1
total 356
25 characters, the last newline dropped
```

## Regular expressions

```sh
if match "2026-09-30 London" '^([0-9]+)-([0-9]+)-([0-9]+) (.*)$'; then
  echo "year=${M[1]} place=${M[4]}"
fi
[[ "v12" =~ ^v([0-9]+)$ ]] && echo "major=${M[1]}"
match -a "a1 b22 c333" "[0-9]+" nums
echo "${nums[*]}"
t := rsub -g "hello world" "o" "0"
echo "$t"
```

```output
year=2026 place=London
major=12
1 22 333
hell0 w0rld
```

`rsub` replaces the first match unless given `-g`. After `=~` a blank
ends the regex, as in bash, so a pattern with a space in it goes in a
variable (or to `match`, which takes it quoted):

```sh
line="2026-09-30 ERROR disk full"
re='^[^ ]+ ([A-Z]+) (.*)$'
[[ $line =~ $re ]] && echo "${M[1]}|${M[2]}"
```

```output
ERROR|disk full
```

## Errors: `try` and `fail`

```sh
fn reach(str what) { fail "cannot reach $what"; }
try reach example.com
echo "ERR=$ERR ERRMSG=$ERRMSG"
try true
echo "ERR=$ERR"
```

```output
ERR=1 ERRMSG=cannot reach example.com
ERR=0
```

`fail` sets `$ERRMSG` and leaves the function with status 1 (`-s n` for
another). `try` runs a command with failure caught and always succeeds
itself; inside it neither `set -e` nor an `ERR` trap fires.

## Declared command-line arguments

```sh
fn prog(...argv) {
  opt .  "Frobnicate widgets"
  opt -v --verbose verbose "Chatty"
  opt -n --count count int=1 "How many"
  opt -t --tag tags str+ "A tag, repeatable"
  args "${argv[@]}" || return
  echo "verbose=$verbose count=$count tags=[${tags[*]}] rest=[${ARGS[*]}]"
}
prog -vn3 --tag a --tag b x y
prog --count=5
prog --count=many 2> /dev/null || echo "refused: status $?"
```

```output
verbose=1 count=3 tags=[a b] rest=[x y]
verbose=0 count=5 tags=[] rest=[]
refused: status 2
```

`-h`/`--help` prints a usage table built from the declarations. At the top
level of a script a bad argument ends it with status 2; inside a function
or `try`, `args` returns 2 instead. `args` uses its declarations up, so a
function declares its options and parses them on every call.

## Sockets without nc

```sh
port=$(( 20000 + $$ % 12000 ))
listen -b "$port" LFD
{ exec 3<>/dev/tcp/127.0.0.1/$port; echo ping >&3; read -r r <&3; echo "client got: $r"; } &
accept "$LFD" C
read -r line <&$C
echo "server got: $line"
echo pong >&$C
wait
```

```output
server got: ping
client got: pong
```

`/dev/tcp/host/port`, `/dev/udp/…`, `/dev/tls/…` and `/dev/unix/path` all
open with ordinary redirections. `listen port handler` serves, calling the
handler per connection with the socket as its standard input and output
and the peer as `$1`; `-f` forks a child per connection, `-s CERT KEY`
serves TLS, and `ADDR:PORT` binds one address. TLS as a client verifies
certificates unless `HIBR_TLS_INSECURE=1`.

## Modules for scripts

A module is a builtin that lives in a file of its own and loads the first
time it is named. These are the ones a script is most likely to want; each
README has the whole of it.

| module | for |
|---|---|
| [`fetch`](../mods/fetch/README.md) | HTTP and HTTPS requests |
| [`webserve`](../mods/webserve/README.md) | a web application served by `listen` |
| [`pg`](../mods/pg/README.md) | PostgreSQL: parameters beside the statement, typed rows, transactions, notifications |
| [`db`](../mods/db/README.md) | a small column store in one file |
| `csv` | CSV as RFC 4180 has it, whole or a row at a time |
| `bytes` | lengths in bytes, hex, base64, SHA-256, random bytes |
| `math` | floating point |
| [`archive`](../mods/archive/README.md) | tar, tar.gz, zip and ISO images: list, read, extract, create |
| `sys` | `sleepms`, file modes, process groups |
| [`dav`](../mods/dav/README.md), [`email`](../mods/email/README.md) | WebDAV; IMAP, POP3 and SMTP |
| `lines` | slices, searches and exact edits of files by line |

`mod avail` lists every module installed, and `mod list` the loaded ones.
A program on the PATH with the same name as a module's builtin is shadowed
only once that module is loaded.

## Strict checks, per file

```sh
strict
f() { made=1; }
f 2> /dev/null || echo "creating a global in a function: refused, status $?"
g() { local kept=1; echo "local is fine: $kept"; }
g
list="a b"
for w in $list; do echo "[$w]"; done
```

```output
creating a global in a function: refused, status 1
local is fine: 1
[a b]
```

`strict` turns on three checks for the file that says it: a function
defined twice in it is refused, a function creating a global without
`local` is refused, and expansions stop splitting and globbing. Name some
to take only those (`strict functions vars`). To split on purpose, say so:
`read -ra words <<< "$list"`. A global a function is meant to set is
declared at the top of the file: `declare -g RESULT`.

## Agent mode

Run a script with `hibr --agent` when a program, not a person, will read
what it says:

```sh
printf 'echo start\necho "$missing"\n' > run.sh
"$HIBR" --agent run.sh 2>&1
echo "status $?"
HIBR_TIMEOUT=1 "$HIBR" --agent -c 'sleep 30; echo "status $?"' 2>&1
```

```output
start
{"error":"missing: unbound variable","file":"run.sh","line":2,"source":"echo \"$missing\""}
status 1
{"error":"timed out after 1 seconds (HIBR_TIMEOUT)","file":"command line","line":1}
status 124
```

Each error is one line of JSON on stderr: the message keyed by its level,
the file, the line, the source line, and a column for a syntax error. The
mode also turns on `set -u`, strict expansion and `checkfirst`, and swaps
a terminal on standard input for `/dev/null`. `HIBR_TIMEOUT` bounds each foreground
process -- TERM, KILL two seconds later, status 124 -- but not the shell's
own work: a builtin, a function or a loop is not a process to end.

## Checking a script before running it

```sh
printf 'cd build\nrm $out\nres := uname | cat\n' > go.sh
"$HIBR" --explain go.sh 2>&1
echo "status $?"
"$HIBR" --agent --explain go.sh 2>&1 | head -1
```

```output
hibr: go.sh:1: cd-unchecked: cd can fail, and then everything after it runs in the wrong directory; write cd ... || exit
hibr: go.sh:2: unquoted-path: rm is handed $out unquoted: a blank or a * in its value makes more paths than meant; write "$out"
hibr: go.sh:3: bind-in-a-stage: := in a pipeline stage binds in a child of its own, so the variable is still unset afterwards; bind it on a line of its own, or read the value inside a { ... } stage
status 1
{"warning":"cd-unchecked: cd can fail, and then everything after it runs in the wrong directory; write cd ... || exit","file":"go.sh","line":1,"source":"cd build"}
```

Nothing runs. Status is 0 when clean, 1 when something was found, 2 for a
syntax error. It also catches `for f in $(ls)`, `[ $x = y ]`, `unset
'm[$k]'`, `local a=$1 b=${m[$a]}`, `$?` after `local x=$(cmd)`, a failing
`return` after `ret`, `${m[row]}` with `row` never assigned, `x := f` where
`f` never calls `ret` (`bind-no-ret`), and, in a desktop app, a `$( )`, a
backquote or a `<( )` inside a callback the desktop runs between frames
(`callback-forks`; a `# fork: reason` comment on the line says why it is
cheap there), and, since 0.99.606, under `set -e` a function called as a
condition that can end on a bare test or call (`predicate-errexit`), as
long as it is defined in the same file. It does not yet catch JSON built from strings or
`$( )` around a builtin: those are yours to look for.

## A dry run

`hibr --plan script` follows the script's own logic but refuses every write
outside a scratch `$TMPDIR` of its own, every connection, and every program
not known to only read, and lists each one:

```sh
printf 'echo built > out.txt\ncurl -sO https://example.com/app.tgz\nn=$(grep -c . job.sh)\necho "job.sh has $n lines"\nrm -rf build\n' > job.sh
"$HIBR" --plan job.sh 2>&1
echo "status $?"
ls
```

```output
hibr: plan: job.sh:1: would write out.txt
hibr: plan: job.sh:2: would run curl -sO https://example.com/app.tgz
job.sh has 5 lines
hibr: plan: job.sh:5: would run rm -rf build
status 1
job.sh
```

A refused program fails with status 1 and no output, so a plan stops where
the script needed a result it could not have. With `--agent` each record is
a line of JSON keyed `plan`. `--explain` reads the text; `--plan` follows
what it would do.

## Mistakes to avoid

- JSON made by pasting a value into text. Use `json set` and `json emit`.
- `x=$(f)` for a function of your own: a child process, the function's
  changes lost, and nothing at all when `f` answers with `ret`. Write
  `x := f`.
- `x := f` for a function that prints: the output goes to the screen and
  `x` is empty. End `f` with `ret`, or `ret -k` after a builtin.
- `ret "$v"; return 1` never reaches the `return`: `ret` has already ended
  the function with status 0. For a failure, `return 1` alone, or `fail`.
- `cmd | json parse R` and `cmd | while read …; done` that sets variables:
  the last stage is a child. Bind first, or use `< <(cmd)`.
- An unquoted literal key is looked up as a variable first: write
  `${m["row"]}`, not `${m[row]}`, unless the array was made with
  `declare -A`.
- `local id=$1 b=${m[$id]}` cannot see `id`; put `local id=$1` on its own
  line, or declare the parameter in an `fn` signature.
- A string of tokens is not a list: `for k in $keys` splits and globs;
  hold the list in an array and write `"${keys[@]}"`.
- A `Content-Length`, or any length, written by hand. Measure it:
  `${#out}` for characters, `bytes len` for bytes.
