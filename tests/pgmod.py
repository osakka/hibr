#!/usr/bin/env python3
"""The pg module against a real PostgreSQL of its own: a scratch server with
a CA made for the run, reached over TLS and over a Unix socket, and a relay
in front of it that can stop passing bytes or cut a connection. With no
PostgreSQL installed the suite fails rather than passing having tested
nothing.
"""
import glob, os, shutil, signal, socket, subprocess, sys, tempfile, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen as sx
from screen import check, report, tree

if len(sys.argv) > 1:
    sx.HIBR = os.path.abspath(sys.argv[1])

MODS = os.environ.get("HIBR_TESTMODS") or tree("build/mods")
SLOW = 4 if os.environ.get("ASAN_OPTIONS") else 1
D = tempfile.mkdtemp(prefix="hibr-pg-")
BINS = sorted(glob.glob("/usr/lib/postgresql/*/bin"), key=lambda p: int(p.split("/")[4].split(".")[0]))
BIN = os.environ.get("PG_BINDIR") or (BINS[-1] if BINS else os.path.dirname(shutil.which("initdb") or ""))


def sh(*a, **k):
    """Run a command that must work."""
    return subprocess.run(a, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **k)


def freeport():
    """A port nothing listens on now."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def put(name, text, mode=0o600):
    """A file of this run's own."""
    p = os.path.join(D, name)
    with open(p, "w") as f:
        f.write(text)
    os.chmod(p, mode)
    return p


class Relay:
    """Passes bytes between a client and the server until told to stop or cut."""

    def __init__(self, port):
        self.to, self.open, self.frozen, self.socks = port, True, False, []
        self.l = socket.socket()
        self.l.bind(("127.0.0.1", 0))
        self.l.listen(16)
        self.port = self.l.getsockname()[1]
        threading.Thread(target=self.take, daemon=True).start()

    def take(self):
        while True:
            try:
                a, _ = self.l.accept()
                b = socket.create_connection(("127.0.0.1", self.to))
            except OSError:
                return
            self.socks += [a, b]
            for x, y in ((a, b), (b, a)):
                threading.Thread(target=self.copy, args=(x, y), daemon=True).start()

    def copy(self, a, b):
        while True:
            try:
                d = a.recv(65536)
                while self.frozen:
                    time.sleep(0.01)
                if not d:
                    b.shutdown(socket.SHUT_WR)
                    return
                b.sendall(d)
            except OSError:
                return

    def cut(self):
        self.frozen = False
        for s in self.socks:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def cert(name, san, ca="ca"):
    """A key and a certificate for san, signed by one of the run's CAs."""
    f = lambda e: os.path.join(D, name + e)
    sh("openssl", "req", "-newkey", "rsa:2048", "-nodes", "-keyout", f(".key"), "-out", f(".csr"), "-subj", "/CN=" + name)
    put(name + ".ext", "subjectAltName=" + san)
    sh("openssl", "x509", "-req", "-in", f(".csr"), "-CA", os.path.join(D, ca + ".crt"), "-CAkey", os.path.join(D, ca + ".key"),
       "-CAcreateserial", "-days", "2", "-extfile", f(".ext"), "-out", f(".crt"))
    os.chmod(f(".key"), 0o600)


def authority(name):
    """A CA of the run's own."""
    sh("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=" + name,
       "-keyout", os.path.join(D, name + ".key"), "-out", os.path.join(D, name + ".crt"))


def env(extra=None):
    """The environment a script is run with: no PG* but what a check adds."""
    e = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    e.update(HIBR_MODPATH=MODS, HOME=D, D=D, **(extra or {}))
    return e


def start(body, extra=None, head=None):
    """Start a hibr script that has a connection in h already."""
    return subprocess.Popen([sx.HIBR, "-c", "mod load pg || exit 99\n" + (HEAD if head is None else head) + body],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env(extra))


def run(body, extra=None, head=None, t=30):
    """Run one to its end: status, output, errors."""
    p = start(body, extra, head)
    try:
        o, e = p.communicate(timeout=t * SLOW)
    except subprocess.TimeoutExpired:
        p.kill()
        o, e = p.communicate()
        return -1, o, e + "\n(the suite's own timeout)"
    return p.returncode, o, e


def said(name, r, want, rc=0):
    """Check a script's output, and that it ended as it should."""
    check(name, r[0] == rc and r[1] == want, r)


def until(f, t=10):
    """Wait for something to be true."""
    end = time.time() + t * SLOW
    while time.time() < end:
        if f():
            return True
        time.sleep(0.02)
    return False


if not BIN or not os.path.exists(os.path.join(BIN, "initdb")):
    shutil.rmtree(D, ignore_errors=True)
    print("FAIL no PostgreSQL server is installed (apt install postgresql), so nothing was tested")
    sys.exit(1)

PORT = freeport()
DATA = os.path.join(D, "data")
up = False
relays = []
try:
    authority("ca")
    authority("other")
    cert("good", "DNS:localhost,IP:127.0.0.1")
    put("pw", "s3cret pass\n")
    put("wrongpw", "nope\n")
    put("openpw", "s3cret pass\n", 0o644)
    put("emptypw", "\n")
    sh(os.path.join(BIN, "initdb"), "-D", DATA, "-U", "postgres", "-A", "trust", "--no-sync", "-E", "UTF8", "--locale=C")
    put("data/pg_hba.conf", "local all all trust\nhostssl all all 127.0.0.1/32 scram-sha-256\n"
                            "hostnossl plain all 127.0.0.1/32 scram-sha-256\n")
    with open(os.path.join(DATA, "postgresql.conf"), "a") as f:
        f.write("listen_addresses='127.0.0.1'\nport=%d\nunix_socket_directories='%s'\nfsync=off\nssl=on\n"
                "ssl_cert_file='%s/good.crt'\nssl_key_file='%s/good.key'\n" % (PORT, D, D, D))
    sh(os.path.join(BIN, "pg_ctl"), "-D", DATA, "-w", "-l", os.path.join(D, "log"), "start")
    up = True
    UNIX = 'c=(-h "$D" -p %d -d postgres -u postgres)\nh := pg connect "${c[@]}" || exit 98\n' % PORT
    NET = 'pg connect -h localhost -p %d -d postgres -u al -w "$D/pw" -c "$D/ca.crt"' % PORT
    HEAD = UNIX
    r = run("pg query $h \"create role al login password 's3cret pass'\" && pg query $h 'create database plain owner al' "
            "&& pg query $h 'grant all on schema public to al'")
    check("the scratch server is up", r[0] == 0, r)

    # Values in and out.
    evil = "x'); drop table t; -- \"$(id)\" \\ \u6f22"
    r = run('pg query $h "create table t(a text, b text)"; pg query $h \'insert into t values($1,$2)\' "$E" ""; '
            'echo "$PG_ROWS"; r := pg query $h "select a, b from t"; [ "${r[0]["a"]}" = "$E" ] && echo same; '
            'echo "${#r[@]}|${r[0]["b"]}|"; r := pg query $h \'select count(*) n from t where a = $1\' "$E"; echo "${r[0]["n"]}"',
            {"E": evil})
    said("a value full of SQL is stored and found as text", r, "1\nsame\n1||\n1\n")
    r = run("pg query $h 'select 1 a; drop table t'; echo \"$? $PG_STATE\"; pg query $h 'select count(*) n from t'")
    said("one call is one statement", r, '1 42601\n{"n":1}\n')
    r = run("pg query -z 1,3 $h 'select $1::text a, $2::text b, $3::int c' x '' 7; declare -a p=(1); json parse p '[null,\"\",\"two words\"]'; "
            "pg query -p p $h 'select $1::text a, $2::text b, $3::text c'; pg query $h 'select $1::text a' ''")
    said("NULL is not the empty string, by -z and from an array", r,
         '{"a":null,"b":"","c":null}\n{"a":null,"b":"","c":"two words"}\n{"a":""}\n')
    r = run("for z in 0 4 1,,2 x 1,; do pg query -z $z $h 'select $1::text,$2::text,$3::text' a b c; echo \"$? $PG_STATE\"; done; "
            "pg query -p nosuch $h 'select 1'; echo \"$? $PG_STATE\"; pg query $h 'select $1::text'; echo \"$? $PG_STATE\"")
    said("a parameter list that does not fit is refused", r, "1 07001\n" * 6 + "1 08P01\n")
    r = run("pg query $h \"select 7::int8 i, -1.50::numeric n, 1e30::float8 f, 'NaN'::float8 x, '-Infinity'::float8 y, true b, false c, "
            "'2026-12-20'::date d, '{\\\"k\\\":1}'::jsonb j, '007' s\"; "
            "r := pg query $h 'select true b, null::int n, 3 k'; json type r '[0].b'; json type r '[0].n'; json type r '[0].k'; json emit r")
    said("each column keeps its type", r,
         '{"i":7,"n":-1.50,"f":1e+30,"x":"NaN","y":"-Infinity","b":true,"c":false,"d":"2026-12-20","j":"{\\"k\\": 1}","s":"007"}\n'
         'boolean\nnull\nnumber\n[{"b":true,"n":null,"k":3}]\n')
    r = run("pg query $h 'select 1 id, 2 id'; echo \"$? $PG_STATE\"; pg query $h 'select 1 id, 2 id2'; pg begin $h; pg query $h 'create table gone(i int)'; "
            "pg query $h 'select 1 id, 2 id'; pg commit $h; echo \"$? $PG_STATE\"; pg query $h 'select to_regclass($1) is null n' gone")
    said("two columns of one name are refused, and undo a transaction like any failure", r, '1 42701\n{"id":1,"id2":2}\n1 25P02\n{"n":true}\n')
    r = run("r := pg query $h 'select 1 where false'; echo \"$? ${#r[@]} $PG_ROWS\"; json emit r; pg query $h 'select 1 where false'; echo \"$?\"; "
            "r := pg query $h 'update t set b = b'; echo \"$? ${#r[@]} $PG_ROWS\"")
    said("no rows is an empty list and not a failure", r, "0 0 0\n[]\n0\n0 0 1\n")
    t0 = time.time()
    r = run("r := pg query $h 'select g id, g * 2 w from generate_series(1,50000) g'; echo \"${#r[@]} ${r[49999][\"w\"]} $PG_ROWS\"")
    said("fifty thousand rows", r, "50000 100000 50000\n")
    check("and they take seconds, not minutes", time.time() - t0 < 5 * SLOW, time.time() - t0)
    r = run("b := str repeat x 3000000; r := pg query $h 'select length($1) n, $1 v' \"$b\"; echo \"${r[0][\"n\"]} ${#r[0][\"v\"]}\"")
    check("a value of three million characters goes both ways", r[0] == 0 and r[1] == "3000000 3000000\n", (r[0], r[1][:80], r[2][:200]))
    r = run("strict vars; f() { local r; r := pg query $h 'select 1 a'; echo \"${r[0][\"a\"]} $PG_STATE $PG_ROWS\"; }; f")
    said("the status variables may be set under strict vars", r, "1 00000 1\n")

    # Errors and transactions.
    r = run("pg query $h 'create table u(i int primary key)'; pg query $h 'insert into u values(1)'; "
            "pg query $h 'insert into u values(1)'; echo \"$? $PG_STATE $PG_ERROR $PG_ROWS\"; pg query $h 'select 1 ok'; echo \"$PG_STATE.$PG_ERROR.\"")
    said("an error says why, and the connection goes on", r,
         '1 23505 duplicate key value violates unique constraint "u_pkey" 0\n{"ok":1}\n00000..\n')
    r = run("pg begin $h; pg query $h 'insert into u values(2)'; pg query $h 'insert into u values(1)'; pg query $h 'insert into u values(3)'; "
            "echo \"$? $PG_STATE\"; pg commit $h; echo \"$? $PG_STATE\"; r := pg query $h 'select count(*) n from u'; echo \"$? ${r[0][\"n\"]}\"")
    said("an error in a transaction undoes it all, and commit says so", r, "1 25P02\n1 25P02\n0 1\n")
    r = run("pg begin $h; pg query $h 'select 1/0'; pg rollback $h; echo $?; pg begin $h; pg query $h 'insert into u values(4)'; pg commit $h; echo $?; "
            "pg begin $h; pg query $h 'insert into u values(5)'; pg rollback $h; pg query $h 'select i from u order by i'")
    said("rollback clears it, and commit and rollback do what they say", r, '0\n0\n{"i":1}\n{"i":4}\n')
    r = run("pg query $h 'begin'; pg query $h 'lock table u'; pg query $h 'nonsense'; "
            "h2 := pg connect \"${c[@]}\" -T 800; pg query $h2 'insert into u values(6)'; echo \"$? $PG_STATE\"; "
            "pg query $h 'insert into u values(7)'; echo \"$? $PG_STATE\"; pg query $h commit; echo \"$? $PG_STATE\"")
    said("a transaction begun as plain SQL is guarded too, and its locks go at once", r, "0 00000\n1 25P02\n1 25P02\n")
    r = run("pg commit $h; echo \"$? $PG_STATE\"; pg rollback $h; echo $?; pg begin $h; pg begin $h; echo \"$? $PG_STATE\"; pg commit $h; echo $?")
    said("commit with nothing open fails, rollback does not", r, "1 25P01\n0\n1 25001\n0\n")
    r = run("pg query $h 'copy u to stdout'; echo \"$? $PG_STATE\"; pg query $h 'select 1'; echo \"$? $PG_STATE\"")
    said("COPY is refused rather than left half done", r, "1 0A000\n1 08003\n")
    for bad in ("", "connect", "query", "begin", "nonsense 1", "listen 1", "query $h", "notice $h -t x"):
        r = run("pg %s; echo $?" % bad)
        if r[1] not in ("1\n", "2\n"):
            break
    check("a command that makes no sense is refused", r[1] in ("1\n", "2\n"), (bad, r))

    # One job to one worker.
    run("pg query $h 'create table jobs(id int primary key, who int)'; pg query $h 'insert into jobs select g, null from generate_series(1,200) g'")
    r = run('work() { local h r n=0; h := pg connect "${c[@]}" || return 1; while :; do pg begin $h || return 1; '
            "r := pg query $h 'select id from jobs where who is null order by id limit 1 for update skip locked' || return 1; "
            '[ ${#r[@]} = 0 ] && { pg commit $h; echo "$n"; return 0; }; '
            "pg query $h 'update jobs set who = $1 where id = $2' $1 ${r[0][\"id\"]} || return 1; "
            "pg query $h 'insert into done values($1)' ${r[0][\"id\"]} || return 1; pg commit $h || return 1; n=$((n+1)); done; }; "
            "pg query $h 'create table done(id int)'; for i in 1 2 3 4 5 6 7 8; do work $i & done; wait; "
            "pg query $h 'select count(*) n, count(distinct id) d from done'", t=60)
    out = r[1].split("\n")
    check("eight workers claim two hundred jobs, each exactly once",
          r[0] == 0 and '{"n":200,"d":200}' in out and sum(int(x) for x in out if x.isdigit()) == 200 and not r[2], r)

    # A child never speaks on its parent's connection.
    r = run("( pg query $h 'select 1'; echo \"$? $PG_STATE\" ); x=$(pg query $h 'select 2'; echo $?); echo \"$x\"; "
            "pg query $h 'select 3 a' | cat; ( pg close $h ); ( mod drop pg ); ( exit 0 ) & wait; : | { exit 0; }; pg query $h 'select 4 a'; echo $?")
    check("a child is refused, and neither its use nor its end harms the connection",
          r[1] == '1 08003\n1\n{"a":4}\n0\n' and r[2].count("belongs to the process") == 3, r)
    r = run("f := pg fd $h; [ \"$f\" -gt 2 ] && echo fd; pg close $h; pg query $h 'select 1'; echo \"$? $PG_STATE\"; "
            "for x in 0 99 -1 abc ''; do pg query \"$x\" 'select 1'; echo \"$PG_STATE\"; done; h2 := pg connect \"${c[@]}\"; pg query $h2 'select 9 a'")
    said("a closed or made-up handle is refused", r, "fd\n1 08003\n" + "08003\n" * 5 + '{"a":9}\n')

    # TLS, and what may not weaken it.
    tls = "pg query $h 'select ssl, current_user u from pg_stat_ssl where pid = pg_backend_pid()'"
    said("over the network: TLS, checked against the CA, with the password from a file",
         run(tls, head="h := %s || exit 98\n" % NET), '{"ssl":true,"u":"al"}\n')

    def refused(name, args, state, word, extra=None):
        r = run("h := pg connect %s; echo \"$? $PG_STATE [$h]\"" % args, extra, "")
        check(name, r[1] == "1 %s []\n" % state and word in r[2], r)

    base = '-p %d -d postgres -u al' % PORT
    refused("a server signed by another CA is refused", '-h localhost %s -w "$D/pw" -c "$D/other.crt"' % base, "08001", "certificate")
    refused("a wrong password is refused", '-h localhost %s -w "$D/wrongpw" -c "$D/ca.crt"' % base, "08001", "password authentication failed")
    refused("a CA is not optional", '-h localhost %s -w "$D/pw"' % base, "08001", "name the CA")
    refused("nor is a password file", '-h localhost %s -c "$D/ca.crt"' % base, "08001", "password file")
    refused("a password file others can read is refused", '-h localhost %s -w "$D/openpw" -c "$D/ca.crt"' % base, "08001", "chmod 600")
    refused("an empty password file is refused", '-h localhost %s -w "$D/emptypw" -c "$D/ca.crt"' % base, "08001", "is empty")
    refused("a CA file that is not there is refused", '-h localhost %s -w "$D/pw" -c "$D/nosuch"' % base, "08001", "cannot read the CA")
    refused("several hosts are refused", '-h localhost,127.0.0.1 %s -w "$D/pw" -c "$D/ca.crt"' % base, "08001", "one host")
    refused("-n is no TLS, and this server wants it", '-h localhost %s -w "$D/pw" -n' % base, "08001", "no pg_hba.conf entry")
    said("-n connects in the clear where the server allows it",
         run("pg query $h 'select ssl from pg_stat_ssl where pid = pg_backend_pid()'",
             head='h := pg connect -h localhost -p %d -d plain -u al -w "$D/pw" -n\n' % PORT), '{"ssl":false}\n')
    os.makedirs(os.path.join(D, ".postgresql"), exist_ok=True)
    put(".pgpass", "*:*:*:*:wrong\n")
    put(".postgresql/root.crt", open(os.path.join(D, "other.crt")).read())
    put(".pg_service.conf", "[evil]\nsslmode=disable\nhost=192.0.2.1\n")
    hostile = dict(PGHOST="192.0.2.1", PGHOSTADDR="192.0.2.1", PGPORT="1", PGDATABASE="nope", PGUSER="nope", PGPASSWORD="nope",
                   PGPASSFILE=D + "/.pgpass", PGSSLMODE="disable", PGSSLROOTCERT=D + "/other.crt", PGSERVICE="evil",
                   PGSERVICEFILE=D + "/.pg_service.conf", PGOPTIONS="-c statement_timeout=1 -c search_path=nope", PGCLIENTENCODING="LATIN1",
                   PGREQUIREAUTH="none", PGSSLNEGOTIATION="direct", PGTARGETSESSIONATTRS="standby", PGCONNECT_TIMEOUT="1",
                   PGSSLMINPROTOCOLVERSION="nonsense", PGCHANNELBINDING="disable", PGGSSENCMODE="require", PGDATESTYLE="German", PGTZ="Asia/Tokyo")
    r = run(tls + "; pg query $h \"select current_setting('client_encoding') e, current_setting('statement_timeout') t, "
            "current_setting('search_path') s, '2026-12-20'::date::text d\"; env | grep -c ^PG; echo \"$PGSERVICE\"",
            hostile, "h := %s || exit 98\n" % NET)
    said("nothing in the environment or the home folder changes a connection", r,
         '{"ssl":true,"u":"al"}\n{"e":"UTF8","t":"30s","s":"\\"$user\\", public","d":"2026-12-20"}\n%d\nevil\n' % len(hostile))
    refused("nor excuses a missing CA or password", "-h localhost %s" % base, "08001", "password file", hostile)
    refused("nor makes a bad server good", '-h localhost %s -w "$D/pw" -c "$D/other.crt"' % base, "08001", "certificate",
            dict(hostile, PGSSLROOTCERT=D + "/ca.crt"))
    cert("bad", "DNS:elsewhere.example")
    for x in ("crt", "key"):
        shutil.copy2(os.path.join(D, "good." + x), os.path.join(D, "keep." + x))
        shutil.copy2(os.path.join(D, "bad." + x), os.path.join(D, "good." + x))
    sh(os.path.join(BIN, "pg_ctl"), "-D", DATA, "reload")
    mism = lambda: "does not match host name" in run(":", head="h := %s\n" % NET)[2]
    check("a certificate for another name is refused", until(mism, 5), None)
    for x in ("crt", "key"):
        shutil.copy2(os.path.join(D, "keep." + x), os.path.join(D, "good." + x))
    sh(os.path.join(BIN, "pg_ctl"), "-D", DATA, "reload")
    check("and the right one is taken again", until(lambda: run(":", head="h := %s || exit 98\n" % NET)[0] == 0, 5), None)

    # Time limits, and a connection that goes away.
    r = run("t=$EPOCHREALTIME; pg query $h 'select pg_sleep(20)'; echo \"$? $PG_STATE $(( ${EPOCHREALTIME%.*} - ${t%.*} < 10 ))\"; pg query $h 'select 1 a'",
            head=UNIX.replace('"${c[@]}"', '"${c[@]}" -T 300'))
    said("a statement past its limit is ended by the server, and the connection goes on", r, '1 57014 1\n{"a":1}\n')
    dead = socket.socket()
    dead.bind(("127.0.0.1", 0))
    dead.listen(1)
    t0 = time.time()
    refused("a server that never answers is given up on", '-h localhost -p %d -d x -u al -w "$D/pw" -c "$D/ca.crt" -t 400' % dead.getsockname()[1],
            "08001", "within 400 ms")
    check("at the time it was told to", time.time() - t0 < 4 * SLOW, time.time() - t0)
    dead.close()
    refused("a port nothing listens on is refused at once", '-h localhost -p %d -d x -u al -w "$D/pw" -c "$D/ca.crt"' % freeport(), "08001", "refused")

    def via(body, opts=""):
        """Start a script whose connection goes through a relay, and wait for its 'ready'."""
        rl = Relay(PORT)
        relays.append(rl)
        p = start(body, head="h := %s %s || exit 98\n" % (NET.replace("-p %d" % PORT, "-p %d" % rl.port), opts))
        line = p.stdout.readline()
        return rl, p, line

    def end(p, t=20):
        """The rest of what it said."""
        try:
            o, e = p.communicate(timeout=t * SLOW)
        except subprocess.TimeoutExpired:
            p.kill()
            o, e = p.communicate()
            e += "\n(the suite's own timeout)"
        return p.returncode, o, e

    go = 'echo ready; while [ ! -e "$D/%s" ]; do sleep 0.02; done; '
    rl, p, line = via(go % "go1" + "pg query $h 'insert into u values(50)'; echo \"$? $PG_STATE\"; pg query $h 'select 1'; echo \"$? $PG_STATE\"", "-T 300")
    rl.frozen = True
    put("go1", "")
    t0 = time.time()
    r = end(p)
    said("a server gone quiet: the outcome is unknown, and said to be", r, "1 08007\n1 08003\n")
    check("within the limit and its grace", time.time() - t0 < 6 * SLOW, time.time() - t0)
    rl.cut()
    rl, p, line = via("echo ready; pg query $h 'select pg_sleep(10)'; echo \"$? $PG_STATE\"; pg query $h 'select 1'; echo \"$? $PG_STATE\"")
    time.sleep(0.3)
    rl.cut()
    said("a connection cut in the middle of a statement", end(p), "1 08007\n1 08003\n")
    r = run("pg begin $h; pg query $h 'insert into u values(60)'; b := pg query $h 'select pg_backend_pid() p'; h2 := pg connect \"${c[@]}\"; "
            "pg query $h2 'select pg_terminate_backend($1) k' ${b[0][\"p\"]}; pg commit $h; echo \"$?\"; pg commit $h; echo \"$? $PG_STATE\"; "
            "pg query $h2 'select count(*) n from u where i = 60'")
    said("a server that ends the connection committed nothing, and commit fails", r, '{"k":true}\n1\n1 08003\n{"n":0}\n')

    # Notices.
    r = run("pg listen $h jobs; h2 := pg connect \"${c[@]}\"; pg query $h2 \"select pg_notify('jobs','one')\" > /dev/null; "
            "pg query $h2 \"select pg_notify('jobs','two')\" > /dev/null; pg query $h 'select 1 a' > /dev/null; "
            "n := pg notice $h -t 2000; echo \"$? ${n[\"channel\"]} ${n[\"payload\"]}\"; n := pg notice $h -t 2000; echo \"${n[\"payload\"]}\"; "
            "pg notice $h -t 100; echo \"$? $PG_STATE\"; pg notice $h -t 0; echo $?")
    said("notices that came with another answer are not lost, and none is not a failure of the line", r, "0 jobs one\ntwo\n142 00000\n142\n")
    r = run("pg listen $h 'x\"; drop table u; --'; echo $?; pg query $h 'select pg_notify($1,$2)' 'x\"; drop table u; --' hi > /dev/null; "
            "pg notice $h -t 2000; pg query $h 'select count(*) > 0 k from u'; pg listen $h ''; echo \"$? $PG_STATE\"")
    check("a channel's name is quoted", r[0] == 0 and '"channel":"x\\"; drop table u; --","payload":"hi"' in r[1]
          and r[1].startswith("0\n") and r[1].endswith('{"k":true}\n1 42602\n'), r)
    p = start("pg listen $h late; echo ready; t=$EPOCHREALTIME; pg notice $h; pg close $h")
    p.stdout.readline()
    time.sleep(0.3)
    run("pg query $h \"select pg_notify('late','now')\"")
    r = end(p)
    check("a wait with no limit ends when one arrives", r[0] == 0 and '"payload":"now"' in r[1], r)
    p = start("trap 'echo trapped; exit 7' TERM; pg listen $h never; echo ready; pg notice $h; echo after")
    p.stdout.readline()
    time.sleep(0.3)
    p.send_signal(signal.SIGTERM)
    said("a signal's trap runs during a wait", end(p), "trapped\n", 7)
    rl, p, line = via("pg listen $h c; echo ready; pg notice $h; echo \"$? $PG_STATE\"")
    time.sleep(0.2)
    rl.cut()
    said("a connection lost while waiting is a failure, not a quiet time", end(p), "1 08006\n")
    rl, p, line = via("pg listen $h c; echo ready; pg notice $h -t 500; echo \"$? $PG_STATE\"; pg query $h 'select 1'; echo \"$? $PG_STATE\"", "-T 300")
    rl.frozen = True
    said("a silent line is only silent until it is asked", end(p), "142 00000\n1 08007\n")
    rl.cut()

    # What others can see.
    p = start("echo ready; sleep 5", head="h := %s || exit 98\n" % NET)
    p.stdout.readline()
    cmd = open("/proc/%d/cmdline" % p.pid, "rb").read() if os.path.exists("/proc") else b""
    p.kill()
    p.communicate()
    check("the password is on no command line", b"s3cret" not in cmd, cmd)
    r = run("pg connect -h localhost %s -w \"$D/pw\" -c \"$D/other.crt\"" % base, {"HIBR_LOGLEVEL": "4"}, "")
    check("nor in a log", "s3cret pass" not in r[1] + r[2], r)
finally:
    for rl in relays:
        rl.cut()
        rl.l.close()
    if up:
        subprocess.run([os.path.join(BIN, "pg_ctl"), "-D", DATA, "-m", "immediate", "-w", "stop"], stdout=subprocess.DEVNULL)
    shutil.rmtree(D, ignore_errors=True)

report(54)
