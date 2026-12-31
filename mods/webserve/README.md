# webserve

A small web app served by a hibr script: routes, templates, JSON, static
files, a login against an LDAP directory, sessions and CSRF. It is the
module Worca's web interface is built on, and it is deliberately small:
one request per connection, answered by one function.

`listen` stays the server. webserve is what its handler runs:

<!-- not run: it serves until stopped, against a directory; tests/webserve.py runs this shape -->
```sh
need webserve
declare -gA WS

home()   { declare -gA P=(); P["user"]=${WS["user"]}; webserve page "$T/home.html" P; }
member() { declare -gA P=(); P["handle"]=${WS["param"]["handle"]}; webserve page "$T/member.html" P; }
tasks()  { tasks_load T; webserve json T; }
add()    { task_add "${WS["form"]["title"]}"; webserve reply 303 "" -l /; }

webserve sessions "$HOME/.local/state/worca/sessions"
webserve ldap url ldaps://ldap.example.org user 'uid=%s,ou=people,dc=example,dc=org' \
              group 'ou=groups,dc=example,dc=org'
webserve login /login /
webserve logout /logout
webserve static /static "$T/static"
webserve on GET  /                  home
webserve on GET  /members/{handle}  member
webserve on GET  /api/tasks         tasks -a
webserve on POST /tasks             add -g staff

listen -f -s cert.pem key.pem 8443 'webserve serve'
```

Everything before `listen` is setup, done once; `listen -f` forks a child
per connection and the child inherits it, so `webserve serve` in the
child reads one request, finds its route and calls its function. **`-f`
is required**: without it one idle browser connection holds every other
client for the length of the request time limit.

## The request

`webserve serve` fills the map `WS` before calling a route's function.
Quote every key: these are names, and an unquoted one is arithmetic.

| key | what it holds |
|---|---|
| `WS["method"]` | `GET`, `POST`, ... |
| `WS["path"]` | the path, decoded |
| `WS["target"]` | the path and query as sent |
| `WS["param"]["name"]` | a `{name}` piece of the route, decoded |
| `WS["query"]["name"]`, `WS["form"]["name"]` | the query's fields, and an urlencoded body's |
| `WS["header"]["name"]` | a header, its name in lower case |
| `WS["body"]` | the body as sent (a NUL in it ends it) |
| `WS["user"]`, `WS["groups"][i]` | who is logged in, and their groups |
| `WS["csrf"]` | the session's token, for a form or a script to send back |
| `WS["api"]` | `1` on a route marked `-a` |

## Answering

Each request gets exactly one answer, which a function gives with one of:

| verb | answer |
|---|---|
| `webserve page TEMPLATE MAP [-s status] [-t type] [-H header]...` | the template rendered from the map, HTML by default |
| `webserve json MAP [-s status] [-H header]...` | the map as JSON, its JSON types kept (`json emit`'s rules) |
| `webserve reply STATUS BODY [-l location] [-t type] [-H header]...` | a body as it is; `-l` makes a redirect |
| `webserve error STATUS TEXT [-H header]...` | a small page, or `{"error":TEXT}` on an `-a` route |

A function that answers nothing gets a 500 sent for it and a line in the
log naming the function. A second answer is refused and logged. A
location or type holding a line break is refused rather than sent.

`-H 'Name: value'`, as many as needed, adds a header of the route's own
(Gitea #736): `webserve json M -H "Worca-Position: $p"`, `webserve error
429 "slow down" -H 'Retry-After: 30'`. The name must be an HTTP token and the
value may hold no line break or other control character; the blanks around
the value are trimmed, as HTTP trims them. A header webserve writes itself
is refused rather than sent twice -- `Content-Length`, `Content-Type` (that
is `-t`), `Location` (`-l`), `Connection`, `Transfer-Encoding`,
`Set-Cookie` (the session's), `X-Content-Type-Options`, `X-Frame-Options`
and `Referrer-Policy` -- except `Cache-Control`, which replaces the default
`no-store` in whatever case it is written. A `Content-Security-Policy` of
the route's own is sent beside webserve's `frame-ancestors 'none'`, since a
browser enforces both and a second policy can only narrow the first. A
refused header sends nothing: the verb fails with status 2, so the function
can still answer.
`webserve escape TEXT` escapes text for HTML, binding it with `:=`.

## Templates

| tag | meaning |
|---|---|
| `{{name}}` | the value, escaped for HTML (`& < > " '`) |
| `{{{name}}}` | the value as it is: only for text the script made safe |
| `{{a.b}}` | `MAP["a"]["b"]` |
| `{{#list}}...{{/list}}` | once for each entry of `MAP["list"]`, its names looked up in the entry first; or once, if `list` is a non-empty value |
| `{{^list}}...{{/list}}` | only when `list` is missing or empty |
| `{{.}}` | the entry itself, inside a list |
| `{{csrf}}` | the session's token |
| `{{! text}}` | nothing |

Lists nest two deep: a list held in a list entry -- `{{#products}}{{#repos}}{{.}}{{/repos}}{{/products}}` -- is read from that entry. A template that is not well formed -- a tag that never
closes, a `{{/x}}` with no `{{#x}}`, a name with characters a name cannot
hold -- is refused whole with a 500, never half drawn. **Escaping makes a
value safe as text and inside a quoted attribute, not as a URL**: a
`href="{{link}}"` holding `javascript:...` is still a link. Check a URL the
person supplied before putting it in one.

## Logging in

`webserve login /login /next` serves the login page at `/login` and sends
the browser to `/next` once logged in; `-t TEMPLATE` replaces the plain
page, which must carry `{{csrf}}` in a field named `csrf` and fields
named `user` and `password`, and may show `{{error}}`.

The password is checked by **binding to the directory as that user**. The
user's DN comes one of two ways:

- `user 'cn=%s,ou=users,dc=example,dc=org'`, a template, when every user's
  DN has the same shape;
- or, when it does not -- glauth puts each user under their primary group,
  `cn=mira,ou=staff,ou=users,...` -- a search first:

      webserve ldap url ldaps://ldap.example.org \
                    find 'ou=users,dc=example,dc=org' filter '(uid=%s)' \
                    as 'cn=worca,ou=svcaccts,dc=example,dc=org' passfile "$HOME/.config/worca/ldap.pw" \
                    group 'ou=groups,dc=example,dc=org'

  webserve binds as the service account `as`, searches `find` with the
  filter, the name escaped into it, and binds as the one entry found. No
  entry is the same answer as a wrong password; two or more is refused and
  logged, since the name does not say who is logging in. The password file
  must be the user's own and 0600, hold one line, and not be empty -- an
  empty password binds as nobody, as below. It is read once, at setup.

The user's groups are the entries under `group BASE` whose `memberUid`
holds the name, or whose `member` or `uniqueMember` holds the user's DN --
searched as the user, just bound. A group's name is its `cn`, or with no
`cn` its entry's own first value (`ou=staff,ou=groups,...` is `staff`).
`memberOf` on the user's own entry is not read: some directories let a
user write their own entry, and its names would come from anywhere. Three
things are refused before the directory is asked:

- **an empty password.** A bind with one is an unauthenticated bind, which
  a directory answers with success (RFC 4513), so a client that passes it
  on logs anybody in;
- a name that is empty, longer than 256 bytes or holds a control character;
- a login whose form did not carry the token its own page was given.

The name is escaped for the DN (RFC 4514) and again for the filter (RFC
4515), so `a,b` stays one name and `*` is never a wildcard. `webserve
ldap` refuses an address that would send passwords in the clear over the
network: `ldaps://`, or `ldap://` to this machine (`localhost`,
`127.0.0.1` or `[::1]`, and nothing that merely begins like them).
**The directory's certificate is always demanded**, whatever
`ldap.conf`, `~/.ldaprc` or `LDAPTLS_REQCERT` say; what it is checked
against -- `TLS_CACERT` and the rest -- is still theirs. libldap checks a
certificate for `localhost` against the machine's own host name, so name
the directory by the address its certificate holds. libldap is loaded on
first use and never linked; without it every login fails, saying so.

## Sessions

A login starts a session: a new 128-bit token from `/dev/urandom` in the
cookie `ws_sid` (HttpOnly, Secure, SameSite=Strict), and a file in the
sessions folder named by the token's SHA-256, never the token, so reading
the folder hands nobody a session. The folder must be the user's and
0700; each file is 0600 and written whole before it is put in place.

Every request that changes something -- anything but GET, HEAD and OPTIONS
-- must carry the session's token in a form field `csrf` or the header
`X-CSRF-Token`, compared in constant time. The login page has a token of
its own, kept in the cookie `ws_pre` until the login replaces it.

A route needs a login unless it is marked `-o`; without one a page sends
the browser to the login page and an `-a` route answers 401. `-g group`
lets only that group's members through, with a 403 for anyone else.
`webserve logout /path` ends a session on a POST carrying the token.
A session's last use is its file's time, touched by each request rather
than the file being written again, so a request that ran while the
session was ended cannot bring it back.

## Limits

`webserve limit NAME VALUE`, all positive whole numbers:

| name | default | |
|---|---|---|
| `head` | 16384 | bytes of request line and headers, then 431 |
| `headers` | 100 | header lines, then 431 |
| `body` | 1048576 | bytes of body, then 413 |
| `secs` | 10 | seconds to read a request, then 408; also each directory call |
| `idle` | 43200 | seconds a session lasts unused |
| `life` | 604800 | seconds a session lasts at all |
| `sessions` | 64 | sessions kept; past it the oldest ends |
| `logins` | 10 | failed logins for one name within `loginsecs`, then 429 |
| `loginaddrs` | 50 | failed logins from one address within `loginsecs`, then 429 |
| `loginsecs` | 900 | the window both counts are kept for |
| `keep` | 0 | seconds a connection waits for its next request; 0 closes after each -- see Kept connections |
| `kept` | 24 | connections kept at once; past it one closes after its answer |

**Logins are limited** (Gitea #694), on by default. Each attempt is
counted against its name and its address *before* the directory is asked,
under a lock every connection's child shares, so attempts made at once
cannot all pass together. Past either limit the answer is a 429 with
`Retry-After` and the same words whichever count it was, and the directory
is not asked -- the right password too. A success clears the name's count
and takes its own attempt off the address; a directory that could not be
reached takes the attempt back off both; a wrong password stays counted,
and so does an attempt whose connection died mid-check, which is the side
to fail on. The name is counted as the directory most likely compares it,
blanks dropped and letters lowered, so `Greta` and `greta` are one count.
The address is `$REMOTE`'s host (a Unix socket's `uid:N` whole); an IPv6
address is counted whole, not by its /64, so a client with a /64 to spend
meets the per-name count only. The counts are `f-` files in the sessions
folder named by the SHA-256 of what they count -- no name or address is
kept in the clear -- and expired ones go when sessions are swept.
Nothing is locked in the directory, so nobody is refused for longer than
`loginsecs`; the cost is that anyone who knows a name can keep that name
refused by spending `logins` wrong passwords every `loginsecs`. The
address count is larger on purpose: people behind one VPN gateway or NAT
share it, and one person's mistypes must not refuse the rest.

A body is read whole before the route runs, `Content-Length` or chunked
(trailers read and dropped), held to the `body` limit -- 413 past it --
and kept apart from the request's head, so a body that comes in many reads
reaches the route as it was sent (before 0.99.607 a body longer than the
first read moved the head out from under the route, which then answered
404 or 405). Any transfer coding but chunked is 501; every answer closes
its connection.

## Kept connections

`webserve limit keep SECONDS [COUNT]`, before `listen -f`, lets a connection
serve COUNT requests (100 unless said), one after the other, waiting up to
SECONDS for each next one. A request on a connection already open costs
neither a TLS handshake nor a process, nor what the first one opened: 0.2 ms
where a connection of its own took 4.

**One process answers them all**, the child `listen -f` forked for the
connection:

- **Cleared between two requests:** `WS`, the answer's status and headers, and
  the login, which is checked afresh each time.
- **Not cleared: whatever your functions set or open.** That is what keeps a
  database connection, and it means a global left by one request is seen by the
  next, which may be somebody else's where a proxy stands before the server.
  Declare what belongs to one request `local`, and end a transaction before
  answering.
- **Standard input and output are not the connection's.** What a function
  prints goes to standard error, and it has nothing to read, so neither can
  reach the next request or answer.

It closes after an answer all the same when the client asks for it or speaks
HTTP/1.0, when a request was refused or another was sent before the answer to
this one, after an event stream, and when a function ended the shell or
answered nothing. With `kept` connections open already, the next closes after
its answer. A browser opens up to six at once, each a process and with TLS two,
so count `kept` in browsers. When the server ends, the connections it kept end
with it, each after the answer it is writing.

## Static files

`webserve static /static DIR` serves `GET /static/...` from `DIR`. A
piece of the path that is empty, starts with a dot, or is `..` (encoded or
not) is a 404, and so is anything whose real path, links followed, is not
under `DIR`. Say it once for each folder; where one prefix is inside
another the longer one has the path, and the same prefix again takes the new
folder.

## Event streams

A page that has to change while it is open -- a queue, a board -- gets
server-sent events (Gitea #711): one answer that stays open, sending each
event the app announces from anywhere, a route or another process.

```text
webserve events /srv/app/events          # once, before listen: where events are kept
webserve streams end                     # at start: ends a previous run's streams
feed() { webserve stream; }              # a route answered with a stream
webserve on GET /feed feed               # the same login and -g rules as any route
listen -f 127.0.0.1:8080 'webserve serve'

webserve event queue "$(json emit Q)"    # from anywhere: every stream that may see it
webserve event board "moved" -g ops      # only sessions in the group ops
webserve event note "for you" -u mira    # only mira's
```

In the page, `new EventSource("/feed")` and a listener for each name.

- **An event** is a name (one word) and data (any text; each line becomes a
  `data:` line). `webserve event` appends it to `log` in the events folder,
  under the folder's lock, and binds its id. It reaches the streams that are
  open; it is not kept for a stream opened later, except as below.
- **`webserve stream [-e NAME]...`** answers the route's request with
  `text/event-stream` and goes on sending every event the session may see --
  only those NAMEs, given `-e`. A stream holds its connection's process, so
  it is the route's last command. It ends when its session logs out or
  expires -- saying so first with an `expired` event, since the reconnect
  will meet the login and `EventSource` does not follow that -- when the
  reader closes or stops reading, when the server that opened it has gone
  (noticed within a `beat`), and on `webserve streams end`; every other end
  is clean, so the browser reconnects after `retry` (3 s).
- **An open stream is not use of its session.** A board left open past
  `idle` with nothing else asked of the server ends with `expired`, as the
  session does; a page that should keep its session fetches something now
  and then.
- **Coming back.** An event's id is the log's generation and where the event ends in it. A browser
  reconnecting sends the last id it saw as `Last-Event-ID`, and the stream
  sends every event since; from an id the log no longer keeps, it sends a
  `reset` event first, which a page answers by fetching its state whole.
- **Each stream is a process.** That is `listen -f`'s shape: an idle
  stream waits in the kernel on inotify (Linux; a second's poll elsewhere,
  and on Linux too past `fs.inotify.max_user_instances`, which is 128 on
  many systems -- logged as a warning when it happens). Measured on
  0.99.602, an idle stream took no CPU at all over 30 s and holds 180 kB of
  its own memory (2 MB resident, the rest shared with the server),
  and a reader that stops reading stalls only its own process -- it is
  waited for `slow` ms, then dropped with a warning, and nobody else, no
  other stream nor whoever sent the event, waits for it.
- **The log turns over** past `eventlog` bytes, to `log.old` -- a limit of
  whatever process appends, so it is set where `webserve event` runs; a stream reads
  across the turn, and one coming back can resume from either file.

| name | default | |
|---|---|---|
| `streams` | 200 | streams open in all, then 503 |
| `sessionstreams` | 8 | streams one session may have open, then 429 |
| `slow` | 5000 | ms a stream waits for a reader that has stopped reading, then drops it |
| `beat` | 25 | seconds between signs of life (`:` comment lines), which also notice a closed reader |
| `eventlog` | 1048576 | bytes the event log holds before it turns over |

### A stream the app feeds

`webserve stream` sends what `webserve event` put in the log. An app that
keeps its own ordered record -- facts in a database, with positions of its
own -- feeds a stream itself instead (Gitea #736):

```text
facts() {
  local pos=${WS["header"]["last-event-id"]-0} id kind data n
  h := pg connect ... || return 0
  pg listen "$h" facts
  fd := pg fd "$h"
  webserve open -k "$client" -H "Worca-Position: $pos" || return 0
  while :; do
    while n := pg notice "$h" -t 0; do :; done
    # each fact after pos, in order, into id, kind and data; pos moves on
    webserve send -i "$id" -e "$kind" "$data" || return 0
    webserve wait 15 -f "$fd" || return 0
  done
}
webserve on GET /v1/events facts -a -o
```

- **`webserve open [-H header]... [-k KEY]`** answers the route's request
  with `text/event-stream` and the route's own headers, once, from its
  function. It is counted against `streams`, and against `sessionstreams`
  by the session's own key, or by KEY for a client the app logs in itself
  (letters, digits, `-` and `_`, up to 64): a bearer token's holder, say.
  A KEY is counted apart from every session and from streams opened with
  none. It needs the events folder, which is where streams are counted.
  `-H` takes the same headers as an answer, less `Cache-Control` and
  `X-Accel-Buffering`, which a stream must keep.
- **`webserve send [-i ID] [-e NAME] DATA`** writes one event. The id is the
  app's, sent exactly as given, and comes back as `Last-Event-ID`
  (`WS["header"]["last-event-id"]`) when the reader reconnects; an id with a
  line break, or a name that is not one word, is refused with status 2,
  since either could inject a field. Each line of DATA -- split at `\n`,
  `\r\n` or `\r`, as a reader splits them -- is a `data:` line. It is
  written under the `slow` bound; status 1 once the reader has gone or is
  too slow, which is when the function returns.
- **`webserve wait SECONDS [-f FD]`** waits, sending a beat whenever one is
  due: status 0 when the time is up, or as soon as FD can be read --
  `pg listen` and `pg fd` make that a PostgreSQL notice -- and 1 once the
  stream is over: the reader gone, `webserve streams end`, the server gone,
  or the session's end; 2 for a descriptor that is not open. A notice the
  wait woke for is still to be taken with `pg notice -t 0`, as the example
  does; one that came in with a query's answer is held by the connection
  and does not wake it, so take the notices before reading what they
  announce.

Nothing writes to the connection but these, so the `slow` bound, the beat
and the ends apply to every stream alike. A HEAD gets the headers, and
`send` and `wait` then answer 1. Each stream is a process of its own, so one
that holds a database connection holds it for as long as the reader stays:
keep `streams` below what the database allows.

Open streams are counted by mark files in the folder's `streams/`, each
locked by its stream for as long as it lives, so a stream killed outright
is not counted: its lock went with it.

## Not here

HTTP/2, multipart file uploads, bearer
tokens and PAM. A route marked `-o` can check a bearer token itself, from
`WS["header"]["authorization"]`: it needs no login, and the form's token is
asked for only when a session's cookie came with the request. Two things a script must know it is not given:

- **static files need no login**: they are served before any session is
  looked at, so nothing private goes in the static folder;
- **a `{param}` is decoded after the route matched**, so `%2F` puts a slash
  in it: check a parameter before using it as a file name. Under `--plan` the module is never loaded at all, since
only modules that compute may be.

## Tests

`HIBR_WSTESTMS` holds each batch a stream reads from the log that many ms
before sending it -- for the suite alone, to make the turnover window
certain: without it a stream that keeps up reads too fast to meet one.

`tests/webserve.py`, against `tests/ldapserve.py`, a stand-in directory
that logs every bind and search it is sent, which is how a refused login
is shown never to have reached it. It ends with a seeded run of mutated
requests (`SEED`, `ON`), each of which must be answered.
