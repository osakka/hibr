# pg

A PostgreSQL client for scripts. It speaks through libpq, PostgreSQL's own
client library, opened on the first connect and never linked, so hibr
builds and runs without it. Values travel beside the statement, never
inside it.

<!-- not run: it needs a server; tests/pgmod.py runs this against one of its own -->
```sh
need pg
h := pg connect -h db.example.org -d shop -u shop -w /etc/shop/db.pass -c /etc/ssl/certs/ca-certificates.crt || exit 1

pg query $h 'insert into notes(title, body) values($1, $2)' "$title" "$body" || exit 1
r := pg query $h 'select id, title, done from notes where title ilike $1' "%$word%"
for i in "${!r[@]}"; do
  echo "${r[$i]["id"]} ${r[$i]["title"]}"
done
json emit r
pg close $h
```

| command | what it does |
|---|---|
| `h := pg connect -h HOST [-p PORT] -d DB -u USER -w PASSFILE -c CAFILE [-n] [-t MS] [-T MS]` | open a connection; a HOST starting with `/` is a Unix socket's folder, and needs neither file |
| `[r :=] pg query [-z N,N...] [-p ARRAY] H SQL [value...]` | run one statement; `$1`, `$2` are the values |
| `pg begin\|commit\|rollback H` | a transaction |
| `pg listen H CHANNEL` | hear a channel's notices |
| `n := pg notice H [-t MS]` | the next notice: `channel`, `payload`, `pid` |
| `pg fd H` | the descriptor, for a program's own wait |
| `pg close H` | say goodbye |

Every command sets `PG_STATE` (the SQLSTATE, `00000` when it worked),
`PG_ERROR` (the message) and `PG_ROWS` (rows returned or changed). A
failure is status 1 and is said on standard error; a command written wrongly
is 2; `pg notice` with nothing to tell is 142, as `read -t` is.

## Connecting

Over the network a connection is encrypted, the server's certificate is
checked against `-c` and must carry the host's name, and the password comes
from a file: its first line, refused when anyone else could read it. `-n`
is no TLS at all, for a server on the same machine or a network that is
already private. There is nothing in between: an unproven certificate is
refused.

**The environment decides nothing.** libpq fills whatever it was not told
from `PG*` variables, `~/.pgpass`, `~/.pg_service.conf` and
`~/.postgresql/`. This module tells it everything and takes the variables
out of its sight while it connects. Text is always UTF-8.

`-t` is how long connecting may take (10000 ms), `-T` how long one statement
may (30000 ms). The server ends a statement at its limit, which leaves the
connection good (`57014`). A server that says nothing for two seconds more
is given up on: the connection is closed and the state is `08007`, meaning
**the statement may have run**. A script that must know asks again on a new
connection.

## Values and rows

A value is always a value: there is no quoting verb, because nothing is
ever quoted into a statement. Names of tables and columns are the script's
own text. Two ways to say NULL, since an empty string is not one: `-z 2,5`
makes parameters 2 and 5 NULL, and `-p ARRAY` takes every parameter from an
array in order, where an entry that is JSON's null is NULL.

Bound, the rows are a list of maps, `r[i]["column"]`; printed, each is a
line of JSON. Numbers and booleans keep their type, so `json emit r` writes
them bare, booleans as `true` and `false`; NULL is empty text whose type is
null; `NaN` and the infinities, dates, `jsonb` and everything else are text.
Two columns of one name are refused (`42701`), since a map holds one: name one
with `AS`. No rows is an empty list and
status 0. The whole result is held in memory: ask for what you need.

## Transactions

A statement that fails inside a transaction rolls it back there and then,
so its locks are gone at once, and the connection refuses everything
(`25P02`) until the script has said `pg rollback` -- or `pg commit`, which
fails. A script that checks only its commit therefore still learns that
nothing was committed. It holds for a transaction begun with `pg query $h
begin` as well, and a savepoint does not survive a failure either.

To share work between processes, let the server do it:

<!-- not run: it needs a server; tests/pgmod.py runs eight of these at once -->
```sh
pg begin $h
r := pg query $h 'select id from jobs where state = $1 order by id limit 1 for update skip locked' ready
if [ ${#r[@]} -gt 0 ]; then
  pg query $h 'update jobs set state = $1 where id = $2' running ${r[0]["id"]}
fi
pg commit $h
```

## Processes

A connection belongs to the process that opened it. Two processes talking on
one would read each other's answers, so a subshell, `$( )`, a background job
or a pipeline stage is refused (`08003`), and its end does not close the
parent's. `r := pg query ...` forks nothing and is the way to take a result;
a `listen -f` handler opens its own connection.

## Notices

`pg notice` waits for ever, or `-t` milliseconds, and gives one notice at a
time, first those that arrived with other answers. A trap's signal ends the
wait, status 142, so the trap runs. A lost connection is status 1, `08006`:
connect, `pg listen` again, and look at the tables, since notices sent
meanwhile are gone. While waiting, the module itself sends nothing; a silent
network is found by TCP keepalives, in about a minute.

Not here: pooling, COPY, and reading a huge result piece by piece.
