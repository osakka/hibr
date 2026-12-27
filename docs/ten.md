# Ten things out of hibr's drawer

For somebody who knows bash, in the order one would show them. Each can be
pasted into a script; the output under it is what this release prints, which
its tests compare, but for the one that needs the internet.

## 1. A tarball is a folder

```sh
need archive
mkdir -p site && echo 'greeting="hello from inside a tarball"' > site/conf
archive create site.tar.gz site
archive open s site.tar.gz
. /dev/archive/s/site/conf
echo "$greeting"
```

```output
hello from inside a tarball
```

A module adds not only commands but whole protocols: from here on `/dev/archive/...` is a file name wherever hibr itself opens one, in a redirection or a `.`, and nothing is unpacked. In bash `/dev/tcp` and `/dev/udp` are built in, and there the list ends.

## 2. An answer without a subshell

```sh
next() { n=$((n + 1)); ret "ticket $n"; }
n=0
a := next
b := next
echo "$a, $b, and n is $n"
```

```output
ticket 1, ticket 2, and n is 2
```

`:=` runs the function here, in this shell, and takes what it `ret`urns. In bash `a=$(next)` runs it in a copy of the shell: with an `echo` in place of `ret`, both are ticket 1 and n is still 0.

## 3. JSON goes in, and comes out as it was

```sh
json parse c <<< '{"id":"007","price":1.50,"tags":["a","b"],"ok":true}'
c[tags][2]="new"
echo "${c[id]} has ${#c[tags][@]} tags, the last is ${c[tags][2]}"
json emit c
```

```output
007 has 3 tags, the last is new
{"id":"007","price":1.50,"tags":["a","b","new"],"ok":true}
```

Maps nest, and each value remembers what it was: "007" stays text, 1.50 keeps its nought, true is no string. No jq, no other program.

## 4. TLS is a file name

<!-- not run: it needs the internet -->
```sh
exec {s}<>/dev/tls/example.com/443
printf 'HEAD / HTTP/1.1\r\nHost: example.com\r\nConnection: close\r\n\r\n' >&$s
read -r line <&$s
echo "${line%$'\r'}"
```

```text
HTTP/1.1 200 OK
```

bash can open `/dev/tcp`, in the clear. This is the same line with the certificate checked, and no curl or openssl started. (The one example here that needs the internet.)

## 5. What would it do?

<!-- setup
hibr() { "$HIBR" "$@"; }
-->
```sh
cat > tidy.sh <<'END'
old=$(ls | grep -c '\.tmp$')
[ "$old" -gt 1 ] && rm -f *.tmp
echo "removed $old" >> tidy.log
END
touch a.tmp b.tmp
hibr --plan tidy.sh
ls *.tmp
```

```output
hibr: plan: tidy.sh:2: would run rm -f a.tmp b.tmp
hibr: plan: tidy.sh:3: would append to tidy.log
a.tmp
b.tmp
```

`--plan` follows the script's own logic, with real values, and refuses what would change anything, line by line. `bash -n` only checks the grammar, and `-x` has already done it.

## 6. A web service in four lines

```sh
need webserve
hi() { declare -gA A=(); A["hello"]=${WS["param"]["name"]}; webserve json A; }
webserve on GET /hi/{name} hi -o
listen -f 127.0.0.1:8099 'webserve serve' &
sleep 0.5
need fetch
fetch http://127.0.0.1:8099/hi/ada
echo
kill $!
```

```output
{"hello":"ada"}
```

Routes, a parameter in the path, JSON out, a child for each caller. `-o` says anybody may ask: without it a route wants a login. That is the first four lines; the rest only asks it, and `fetch` is a module too.

## 7. Options declared, not parsed

<!-- setup
hibr() { "$HIBR" "$@"; }
-->
```sh
cat > resize.sh <<'END'
opt . "Resize pictures"
opt -w --width px int=800 "How wide, in pixels"
args "$@"
echo "to $px: ${ARGS[*]}"
END
hibr resize.sh -w 640 cat.png
hibr resize.sh --help
```

```output
to 640: cat.png
usage: resize.sh [options] [args...]
  Resize pictures

  -w, --width PX  How wide, in pixels (int, default 800)
  -h, --help      show this help
```

The `--help`, the default and the check of the type (`--width wide` is refused) come from the one line that declares the option. bash has getopts: one letter, no types, no help.

## 8. A diagram, drawn in text

```sh
need mermaid
mermaid render <<'END'
sequenceDiagram
  participant S as script
  participant H as hibr
  participant W as the web
  S->>H: a := fetch page
  H->>W: TLS, in the shell itself
  W-->>H: 200 OK
  H-->>S: the answer, no subshell
END
```

```output
┌────────┐                          ┌──────┐                          ┌─────────┐
│ script │                          │ hibr │                          │ the web │
└────────┘                          └──────┘                          └─────────┘
     ╎         a := fetch page          ╎                                  ╎
     ╎──────────────────────────────────▶                                  ╎
     ╎                                  ╎    TLS, in the shell itself      ╎
     ╎                                  ╎──────────────────────────────────▶
     ╎                                  ╎             200 OK               ╎
     ╎                                  ◀╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╎
     ╎     the answer, no subshell      ╎                                  ╎
     ◀╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╎                                  ╎
```

Mermaid, the language diagrams are written in on the web, laid out and drawn as characters, by a module and with no browser.

## 9. The sun and the moon

```sh
export TZ=Europe/London
need salat; need hcal
read -r fajr rise noon asr sunset _ < <(salat times 51.5072 -0.1276 2026-12-27)
printf 'London: sunrise %(%H:%M)T, sunset %(%H:%M)T\n' "$rise" "$sunset"
read -r y m d _ < <(hcal date 2026-12-27)
month := hcal name "$m"
echo "and it is $d $month $y"
```

```output
London: sunrise 08:06, sunset 15:57
and it is 18 Rajab 1448
```

Prayer times from the sun's own place in the sky, and the Hijri calendar, computed here with no network. hibr is Arabic for ink; it would be odd if it could not tell the time.

## 10. The shell reads its own language

```sh
cat > greet.sh <<'END'
hello() { echo "hello $1"; }
hello ada
helo bob
END
need inspect
inspect calls greet.sh | grep '^  [0-9]'
```

```output
  1: echo builtin [syntax]
  2: hello function [syntax]
  3: helo unresolved [syntax]
```

Which functions a script calls, and which name nothing answers to, from the parser itself and with nothing run. A typing slip found before it is met.

---

[← documentation](README.md)
