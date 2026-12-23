# Networking

Sockets are file descriptors, so they work with everything else.

<!-- not run: needs a Redis server on port 6379 -->
```sh
exec 3<>/dev/tcp/127.0.0.1/6379
printf 'PING\r\n' >&3; read pong <&3
```

### Schemes

A scheme works wherever the shell itself opens a path — in any redirection,
and in `source` for a scheme that reads something already here. A program
given one as an argument sees a path that does not exist; redirect it
instead (`prog < /dev/tcp/host/port`).

| scheme | opens |
|---|---|
| `/dev/tcp/host/port` | a TCP connection |
| `/dev/udp/host/port` | a UDP socket |
| `/dev/tls/host/port` | a TLS session, certificate verified |
| `/dev/unix/path` | a Unix domain socket |
| `/dev/<name>/…` | whatever a module registered — the `http` module adds `/dev/http/host/port/path`, an HTTP/1.1 request made through the `fetch` module (below) |

A scheme that cannot open says why and fails, like any other redirection:

```sh
exec 3<>/dev/unix/nosuchsock
```

```output
hibr: connect /nosuchsock: No such file or directory
```

### The verbs

| form | does |
|---|---|
| `connect [-u\|-s] host port [var]` | connect; `-u` UDP, `-s` TLS. Sets `$var` (default `FD`) and `$RET` |
| `connect -U path [var]` | connect to a Unix domain socket |
| `send [-n\|-r] [-p] fd text…` | write; `-n` without a trailing newline, `-r` ending CRLF. `-p` never waits: what the descriptor does not take now is kept for it, `send -p fd` with no text writes more, `RET` is how much is still kept and the status is 3 while any is |
| `send -c fd` | forget what `-p` kept for fd |
| `recv [-a\|-p\|-n bytes] fd [var]` | read one line, or from a datagram socket one datagram; `-a` everything to end of stream, `-n` exactly that many bytes, `-p` only what is waiting now, as it came, newlines included, never waiting. Into `var`, `REPLY` by default |
| `accept [-t secs] listenfd [var]` | wait for one connection; sets `$var` (default `FD`) and `$REMOTE`. `-t` waits at most that long and fails if none came; `-t 0` only looks |
| `listen [-f] [-n count] [-s cert key] port handler` | serve; `-f` forks per connection, `-n` stops after that many, `-s` serves TLS; `port` may be `ADDR:PORT` or `[V6ADDR]:PORT` to bind one address |
| `listen -b [-u] port [var]` | bind only, and hand back the descriptor; `-u` binds UDP |

A port that is a path -- anything with a `/` in it -- is a Unix domain
socket: made so only its owner can open it, one left by a process that has
gone replaced, one still answering refused as in use. `$REMOTE` for a Unix
socket's connection is `uid:N`, the connecting process's user, so a server
can refuse anyone but its own: the desktop's control socket does.
`exec {fd}<>/dev/unix/path` (or `/dev/tcp/...`) puts the connection's
descriptor in `fd`, as it does a file's.

**`HIBR_CONNTIMEO` bounds a connect**, in milliseconds, and reaches every
connect this shell makes -- `/dev/tcp`, `/dev/udp`, `/dev/unix`, `/dev/tls`
and the `connect` builtin. Unset, a connect waits as long as the kernel
makes it, which is what it has always done and what a script that waits on
purpose needs; set, it gives up and says so. The case it is for is a socket
that is **listening with a full accept queue and nobody accepting** -- a
server wedged mid-request, where the connection is neither refused nor
completed -- which `desktop ctl` hit and now sets this for itself. The
value is a whole number of milliseconds: `0` or less means no bound, more
than an hour is an hour, and anything else -- `5s`, say -- is ignored, as
though it were unset. `hold` reads it the same way, with a bound of its own
when it is unset. A refused connect still says refused:

```sh
HIBR_CONNTIMEO=200 exec {fd}<>/dev/tcp/127.0.0.1/9; echo "status $?"
```

```output
hibr: connect 127.0.0.1:9: Connection refused
status 1
```

`hold` reads the same variable and is the one place where **unset does not
mean unbounded**: a request to a session is a control request to a local
socket a moment away, and no caller of it waits on purpose, where a
`/dev/tcp` script may. So the dial and the reply each have a default
(1000 ms and 5000 ms), which this variable overrides for both. Before that
(0.99.171, Gitea #204), one session that was listening and not accepting
stopped everything that asked after it -- `hold list` dials *every* socket
in the directory, and a desktop runs it from `dt_autohold` before
`desktop.log` exists, so the session hung with nothing drawn and no error
anywhere (Gitea #170).

Descriptors come back above 9, so a redirection cannot tread on one. A failure
says what went wrong and returns non-zero, and a descriptor that is not a
number is refused rather than taken as 0:

```sh
connect 127.0.0.1 1 S
send "$unset" hello; echo "status $?"
```

```output
hibr: connect 127.0.0.1:1: Connection refused
hibr: : not a descriptor
status 2
```

`$REMOTE` is the peer, as `host:port` — `127.0.0.1:39254`.

`listen` calls the handler once per connection with the socket as its standard
input and output and the peer as its first argument, inside the shell, so the
handler can use your functions and variables; `-f` forks per connection
instead. Both forms of `listen` mark the listening descriptor close-on-exec,
and so do `accept` and `connect` for theirs, so a program the handler or the
script starts does not hold a socket open after the server has gone; one
passed on with a redirection still gets it.

A `read` from a datagram socket -- `/dev/udp`, or one `listen -b -u` made --
takes a whole datagram at a time, since the kernel drops whatever part of a
datagram is not read. A line is the datagram up to its newline, `-N` counts
across as many datagrams as it needs, and what follows the newline or the
count inside one datagram is lost --
[0051](adr/0051-read-takes-a-datagram-whole.md). A `read -t` that times out
returns 142 and empties its names, as in bash:

```sh
port=$(( 20000 + $$ % 20000 ))
listen -b -u $port U
connect -u 127.0.0.1 $port C
send -n $C "one
two"
send $C three
read -r a <&$U; echo "[$a]"
read -r b <&$U; echo "[$b]"
x=old; read -t 0.2 x <&$U; echo "status $? [$x]"
```

```output
[one]
[three]
status 142 []
```

### A server and a client, whole

```sh
port=$(( 20000 + $$ % 20000 ))
listen -b $port LFD

srv() {
  accept $LFD C
  echo "server sees a client from ${REMOTE%:*}"
  recv $C line
  send $C "echo:$line"
  recv -n 4 $C four          # exactly four bytes
  send $C "got4:$four"
}
srv &
sleep 0.4

connect 127.0.0.1 $port S
send $S "hello";        recv $S r1; echo "client: $r1"
send -n $S "abcdefgh";  recv $S r2; echo "client: $r2"
wait
```

```output
server sees a client from 127.0.0.1
client: echo:hello
client: got4:abcd
```

Two processes, one shell, no external program.

`-b` binds and returns instead of serving, which is what lets a daemon stop
being root. Only opening the port needs privilege, so bind first, give it up,
and then serve — the descriptor outlives the privilege that opened it:

<!-- not run: needs root, and serves until stopped -->
```sh
mod load sys
listen -b 80 LFD
drop www-data
while accept $LFD C; do serve <&$C >&$C; exec {C}<&-; done
```

A coprocess is reached with the same two verbs, because it is the same shape of
thing — see [0018](adr/0018-a-coprocess-is-an-endpoint.md):

```sh
worker() { while recv 0 line; do send 1 "got:$line"; done; }
coproc cp worker
send ${cp[out]} hello
recv ${cp[in]} answer
echo "$answer"
send ${cp[1]} again          # ${cp[0]} and ${cp[1]} name the same ends, for bash
recv ${cp[0]} answer
echo "$answer"
```

```output
got:hello
got:again
```

`drop user[:group]` comes from the `sys` module and gives up root for good: it
replaces the supplementary groups, then sets the real, effective **and saved**
ids, then checks its own work — the ids must read back as asked and `setuid(0)`
must fail. If anything fails once a change has been made it ends the shell
rather than carry on half dropped. See
[0016](adr/0016-privileges-are-dropped-never-gained.md).

**Serving TLS.** `listen -s cert key` does for a server what `/dev/tls` does
for a client: each connection's handshake is made by a relay process, and the
handler reads and writes plain text on its standard input and output, so the
same handler serves either. `cert` is a PEM certificate chain and `key` its
key; both are loaded and matched before the first connection is accepted, so
a wrong path or a key of another certificate fails the `listen` at once, with
libssl's reason, and each connection reads them again, so a certificate
renewed on disk is served from the next connection with no restart. A client
that does not speak TLS, or does not trust the certificate, costs one relay
and is gone; one that connects and says nothing is dropped after ten
seconds.

**Only the clients you know.** `-A ca` beside `-s` serves a client only when it
shows a certificate that leads to `ca`, a PEM file of authorities, and that is
made for a client; anyone else is dropped at the handshake and the handler
never runs. Who it is is in `$REMOTE_CERT`, the certificate's subject as RFC
2253 writes one, `CN=distributor,O=itdlabs`: a comma inside a name comes with a
backslash, so one name cannot read as another. It is set only by `-A`; compare
the whole of it. With `-f` each connection is checked in its own child, so one
that says nothing holds up nobody.

<!-- not run: serves until stopped, and wants certificates -->
```sh
fn sign(peer) {
	[ "$REMOTE_CERT" = "CN=distributor,O=itdlabs" ] || return 1
	local line
	read -r line
	echo "signed: $line"
}
listen -f -s server.pem server.key -A our-ca.pem 8443 sign
```

<!-- not run: serves until stopped -->
```sh
fn hello(peer) {
	local line
	read -r line
	printf 'HTTP/1.1 200 OK\r\nContent-Length: 3\r\nConnection: close\r\n\r\nhi\n'
}
listen -f -s /etc/ssl/site/cert.pem /etc/ssl/site/key.pem 8443 hello
```

The other shape, when the parent may stay root, is `listen -f`: it forks before
running the handler, so the handler drops and each connection is served
unprivileged while the parent keeps accepting.

An HTTPS request, parsed, with no external tools:

<!-- not run: needs the public network -->
```sh
exec 3<>/dev/tls/api.example.com/443
send -r 3 "GET /v1/services HTTP/1.0"; send -r 3 "Host: api.example.com"; send -r 3 ""
recv 3 status
[[ $status =~ ^HTTP/1\.[01]\ ([0-9]{3}) ]] && echo "HTTP ${M[1]}"
while recv 3 h; do [[ -z $h ]] && break; done
recv -a 3 body
json parse api "$body"
```

**TLS** hands the shell an ordinary descriptor backed by a relay process that
does the handshake, which is why `read` and `>&3` work unchanged. Certificates
and hostnames are verified by default; `HIBR_TLS_INSECURE=1` turns that off.
Any value but empty or `0` does, so `HIBR_TLS_INSECURE=0` keeps checking.
libssl is loaded with `dlopen` on the first TLS connection, so a shell that
never uses TLS pays nothing for it — linking it would have cost 1.6 MB of
memory in every shell. No OpenSSL headers are needed to build.

**A certificate of your own.** `HIBR_TLS_CERT` names the one to show a server
that asks for a client's, and `HIBR_TLS_KEY` its key, which may be left out
when both are in the one file. Everything that speaks TLS here reads them:
`/dev/tls`, `connect -s` and `fetch`. One that cannot be used ends the
connection and says why, rather than going without.

<!-- not run: it needs a server that asks for one -->
```sh
HIBR_TLS_CERT=me.pem HIBR_TLS_KEY=me.key fetch https://signer.example/v1/log
```

**Your own certificate authority.** `HIBR_TLS_CAFILE` names a file of
certificates to trust **besides** the ones the system already trusts, which is
what a self-hosted server signed by a private CA needs:

<!-- not run: it needs a server with a certificate signed by that authority -->
```sh
HIBR_TLS_CAFILE=/etc/ssl/certs/my-ca.crt desktop
```

It is read from the environment, so it reaches a module and a child alike —
the relay is a forked child, and the mail, WebDAV and vault modules all speak
through it. An empty value counts as unset.

It is not the same thing as OpenSSL's own `SSL_CERT_FILE`, which **replaces**
the default CA file: on a machine whose public roots live only in that file,
naming a private authority that way stops every public certificate verifying.
`HIBR_TLS_CAFILE` adds a location to the same store, so a private authority
costs nothing of the public ones. The alternative is to give the authority to
the machine itself (`update-ca-certificates` and its equivalents), which is
root's decision and every program's business; this is neither, and it is not
`HIBR_TLS_INSECURE`, which trusts nothing at all.

### HTTP, with the fetch module

Speaking HTTP by hand, as above, is for when the protocol is the point.
For a request, the `fetch` module (0.99.362) is HTTP/1.1 written here:
kept connections, chunked and compressed bodies decoded, redirects,
Basic and Digest logins, proxies, cookie jars and TLS through the same
relay. `fetch [METHOD] URL` prints the body, `-o FILE` writes it, and with
`:=` the reply is a map of `status`, `type`, `headers` by lowercased name
and `body`. The `/dev/http` scheme and the `dav` module make their
requests through it (0.99.363), so a file read from `/dev/http/...` has
had its redirects followed and its body decoded, and `HTTP_STATUS` says
what the server answered. Other modules reach it as the `"fetch"`
interface, `mods/fetch.h`; [its README](../mods/fetch/README.md) has every
option.

```sh
need fetch
port=$(( 20000 + $$ % 20000 ))
listen -b $port LFD
srv() {
  local n
  for n in 1 2; do
    accept $LFD C
    while recv $C h && [ -n "${h%$'\r'}" ]; do :; done
    send -r $C "HTTP/1.1 200 OK"; send -r $C "Content-Type: text/plain"
    send -r $C "Content-Length: 6"; send -r $C "Connection: close"; send -r $C ""
    send $C "hello"
    exec {C}<&-
  done
}
srv &
sleep 0.4
r := fetch http://127.0.0.1:$port/
echo "${r["status"]} ${r["type"]} ${r["body"]%$'\n'}"
need http
read -r line < /dev/http/127.0.0.1/$port/
echo "$HTTP_STATUS $line"
wait
```

```output
200 text/plain hello
200 hello
```

## What this replaces

A shell that can open a socket, speak TLS, parse the reply as JSON and serve a
port needs no `curl`, no `nc`, no `jq` and no `socat` for most of what those get
used for. [`examples/httpd.hibr`](../examples/httpd.hibr) is a static web server
in a little over a hundred lines that forks for nothing, and
[`examples/fetch.hibr`](../examples/fetch.hibr) is an HTTP client with declared
options, written over the bare verbs rather than the `fetch` module. More end-to-end recipes are in the [cookbook](cookbook.md).

---

[← documentation index](README.md) · [← project README](../README.md)
