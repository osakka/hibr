#!/usr/bin/env python3
"""The webserve module: a small web app served from a listen -f handler --
routes, templates, JSON, static files, LDAP login against
tests/ldapserve.py, sessions kept as files, CSRF and the request limits.
Requests go over raw sockets, so a malformed one is what a client really
sent; the stand-in's log says what reached the directory, which is how a
refused login is shown never to have been tried.
"""
import hashlib, json, os, re, socket, stat, subprocess, sys, tempfile, time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen as sx
from screen import check, report, tree

if len(sys.argv) > 1:
    sx.HIBR = os.path.abspath(sys.argv[1])

D = tempfile.mkdtemp(prefix="hibr-webserve-")
MODS = os.environ.get("HIBR_TESTMODS") or tree("build/mods")
PROCS = []
LOG = os.path.join(D, "ldap.log")

DIR = {
    "base": "dc=t",
    "users": {"cn=al,ou=users,dc=t": "pw1", "cn=a\\,b,ou=users,dc=t": "pw2",
              "cn=bo,ou=users,dc=t": "pw3", "cn=st*r,ou=users,dc=t": "pw4"},
    "groups": [
        {"dn": "cn=staff,ou=groups,dc=t", "cn": "staff", "memberUid": ["al", "bo", "st*r"]},
        {"dn": "cn=ops,ou=groups,dc=t", "cn": "ops", "member": ["cn=a\\2cb,ou=users,dc=t"]},
    ],
}

# A directory shaped as glauth is (Gitea #687): a user's DN names their
# primary group, so no one template reaches everybody; anonymous search is
# refused; groups are groupOfUniqueNames, and staff's entry has no cn.
GDIR = {
    "base": "dc=g",
    "users": {"cn=svc,ou=svcaccts,dc=g": "svcpw",
              "cn=mira,ou=staff,ou=users,dc=g": "m1",
              "cn=ned,ou=admins,ou=users,dc=g": "n1",
              "cn=twin,ou=staff,ou=users,dc=g": "t1",
              "cn=twin,ou=admins,ou=users,dc=g": "t1"},
    "people": [
        {"dn": "cn=mira,ou=staff,ou=users,dc=g", "uid": ["mira"]},
        {"dn": "cn=ned,ou=admins,ou=users,dc=g", "uid": ["ned"]},
        {"dn": "cn=twin,ou=staff,ou=users,dc=g", "uid": ["twin"]},
        {"dn": "cn=twin,ou=admins,ou=users,dc=g", "uid": ["twin"]},
    ],
    "groups": [
        {"dn": "ou=staff,ou=groups,dc=g",
         "uniqueMember": ["cn=mira,ou=staff,ou=users,dc=g", "cn=twin,ou=staff,ou=users,dc=g"]},
        {"dn": "cn=worca,ou=groups,dc=g", "cn": "worca",
         "uniqueMember": ["cn=mira,ou=staff,ou=users,dc=g"]},
        {"dn": "cn=admins,ou=groups,dc=g", "cn": "admins",
         "uniqueMember": ["cn=ned,ou=admins,ou=users,dc=g"]},
    ],
}

APP = r'''
mod load "$MODS/webserve.so"
declare -gA WS
member() {
  declare -gA M=()
  M["title"]="<b>${WS["param"]["handle"]}</b>"
  M["items"]["0"]["name"]=a; M["items"]["0"]["n"]=1
  M["items"]["1"]["name"]='x&y'; M["items"]["1"]["n"]=2
  M["raw"]="<i>ok</i>"
  webserve page "$D/t/m.html" M
}
api() { json parse J '{"n":3,"ok":true,"l":[1,2],"q":"x"}'; J["q"]=${WS["query"]["q"]}; webserve json J; }
me() { declare -gA M=(); M["user"]=${WS["user"]}; M["groups"]="${WS["groups"][*]}"; webserve json M; }
post() { declare -gA M=(); M["got"]=${WS["form"]["x"]}; webserve json M -s 201; }
quiet() { :; }
gone() { webserve error 404 "no <such> thing"; }
bad() { webserve reply 303 "" -l $'/x\r\nSet-Cookie: evil=1' || webserve reply 200 refused; }
esc() { e := webserve escape "${WS["query"]["v"]}"; webserve reply 200 "[$e]"; }
webserve sessions "$D/sess$TIGHT"
if [ -n "$RATE" ]; then
  eval "$RATE"
else
  webserve limit logins 1000; webserve limit loginaddrs 1000
fi
if [ -n "$LFIND" ]; then
  webserve ldap url "$LURL" find "$LFIND" filter '(uid=%s)' as "$LAS" passfile "$LPASS" group "$LGROUP"
else
  webserve ldap url "${LURL:-ldap://127.0.0.1:$LP}" user 'cn=%s,ou=users,dc=t' group 'ou=groups,dc=t'
fi
webserve login /login /me
webserve logout /logout
webserve on GET /members/{handle} member -o
webserve on GET /api/x api -a -o
webserve on GET /quiet quiet -o
webserve on GET /gone gone -a -o
webserve on GET /bad bad -o
webserve on GET /esc esc -o
webserve on GET /me me
webserve on GET /api/me me -a
webserve on GET /staff me -g staff
webserve on GET /ops me -g ops
webserve on POST /post post
webserve static /static "$D/static"
webserve static /docs "$D/elsewhere"
webserve static /docs/ "$D/docs"
webserve static /docs/api "$D/api"
feed() { webserve stream; }
webserve on GET /feed feed
mmap() {
  declare -gA M=()
  M["title"]=t; M["raw"]=r
  M["items"]["0"]["name"]=a; M["items"]["0"]["n"]=1
}
hdrs() { declare -gA M=(); M["n"]=1; webserve json M -s 200 -H 'Worca-Position: 42' -H 'Retry-After:   5  '; }
hbad() {
  local r=""
  declare -gA M=()
  webserve json M -H $'X-A: 1\r\nSet-Cookie: e=1' 2> /dev/null && r+=a
  webserve json M -H 'Content-Length: 5' 2> /dev/null && r+=b
  webserve json M -H 'Bad Name: x' 2> /dev/null && r+=c
  webserve json M -H 'set-cookie: e=2' 2> /dev/null && r+=d
  webserve json M -H 'X-Frame-Options: SAMEORIGIN' 2> /dev/null && r+=e
  webserve reply 200 "sent:[$r]"
}
herr() { webserve error 429 "slow down" -H 'Retry-After: 7'; }
hcc() { webserve reply 200 x -H 'cache-control: max-age=5'; }
hpage() { mmap; webserve page "$D/t/m.html" M -H 'X-Page: 1'; }
fed() {
  local k=${WS["query"]["k"]-a} n=${WS["header"]["last-event-id"]-0} i f
  webserve open -H "Worca-Position: 7" -k "$k" || return 0
  webserve send -i $'9\nevent: x' bad 2> /dev/null
  echo "injected $?" >> "$D/fedlog"
  for ((i = n + 1; i <= n + 3; i++)); do
    webserve send -i "$i" -e fact $'a\nb\rc' || return 0
  done
  if [ -n "${WS["query"]["fifo"]-}" ]; then
    exec {f}<> "$D/fifo"
    webserve wait 30 -f "$f"
    echo "woke $?" >> "$D/fedlog"
    webserve send -e woke x || return 0
  fi
  while webserve wait 30; do :; done
  echo "ended $k" >> "$D/fedlog"
}
webserve on GET /h/hdrs hdrs -a -o
blen() { local b=${WS["body"]-}; webserve reply 200 "len=${#b} ${WS["path"]} ${b:0:3}${b: -3}"; }
webserve on POST /h/blen blen -o
webserve on GET /h/bad hbad -o
webserve on GET /h/err herr -a -o
webserve on GET /h/cc hcc -o
webserve on GET /h/page hpage -o
webserve on GET /fed fed -a -o
fedbad() {
  local r=""
  webserve open -k a.b 2> /dev/null; r+=$?
  webserve open -H 'Cache-Control: max-age=9' 2> /dev/null; r+=$?
  webserve open -k ok || return 0
  webserve wait 1 -f 99 2> /dev/null; r+=$?
  webserve send -e r "$r"
}
fedbig() {
  local big
  webserve open -k big || return 0
  printf -v big '%*s' 100000 ''
  big=${big// /x}
  while webserve send -e bulk "$big"; do :; done
  echo "slow ended" >> "$D/fedlog"
}
webserve on GET /fed/bad fedbad -a -o
webserve on GET /fed/big fedbig -a -o
webserve on GET /feed/staff feed -g staff
webserve events "$D/ev$TIGHT"
if [ "$TIGHT" = c ]; then
  webserve limit sessions 2
elif [ "$TIGHT" = s ]; then
  webserve limit sessionstreams 2; webserve limit streams 4; webserve limit slow 500
  webserve limit beat 1; webserve limit eventlog 4096
elif [ "$TIGHT" = f ]; then
  webserve limit sessionstreams 2; webserve limit beat 1; webserve limit slow 500
elif [ "$TIGHT" = t ]; then
  webserve limit head 512; webserve limit body 64; webserve limit secs 1
  webserve limit idle 2; webserve limit sessions 2
fi
listen -f "$PORT" 'webserve serve'
'''


def freeport():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def start(port, tight="", **more):
    env = dict(os.environ, D=D, MODS=MODS, LP=str(LP), PORT=str(port), TIGHT=tight, **more)
    err = open(os.path.join(D, "err%s" % tight), "w")
    p = subprocess.Popen([sx.HIBR, os.path.join(D, "app.hibr")], env=env,
                         stdout=subprocess.DEVNULL, stderr=err, cwd=D)
    p.tight = tight
    PROCS.append(p)
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), 0.2).close()
            return
        except OSError:
            time.sleep(0.05)


def raw(port, data, wait=10):
    """Send bytes and read until the server closes: (status, headers, body)."""
    s = socket.create_connection(("127.0.0.1", port), wait)
    s.settimeout(wait)
    if data:
        s.sendall(data)
    out = b""
    try:
        while True:
            d = s.recv(65536)
            if not d:
                break
            out += d
    except socket.timeout:
        pass
    s.close()
    head, _, body = out.partition(b"\r\n\r\n")
    lines = head.decode(errors="replace").split("\r\n")
    m = re.match(r"HTTP/1\.1 (\d+)", lines[0] if lines else "")
    hdrs = [tuple(x.split(": ", 1)) for x in lines[1:] if ": " in x]
    return (int(m.group(1)) if m else 0), hdrs, body.decode(errors="replace")


class Client:
    def __init__(self, port):
        self.port = port
        self.jar = {}

    def req(self, meth, path, form=None, headers=None, body=None):
        h = dict(headers or {})
        if form is not None:
            body = urllib.parse.urlencode(form)
            h["Content-Type"] = "application/x-www-form-urlencoded"
        if self.jar:
            h["Cookie"] = "; ".join("%s=%s" % kv for kv in self.jar.items())
        b = (body or "").encode()
        if body is not None:
            h["Content-Length"] = str(len(b))
        msg = "%s %s HTTP/1.1\r\nHost: t\r\n" % (meth, path)
        msg += "".join("%s: %s\r\n" % kv for kv in h.items()) + "\r\n"
        st, hd, bd = raw(self.port, msg.encode() + b)
        for k, v in hd:
            if k.lower() == "set-cookie":
                nm, val = v.split(";")[0].split("=", 1)
                if "Max-Age=0" in v:
                    self.jar.pop(nm, None)
                else:
                    self.jar[nm] = val
        return st, hd, bd

    def login(self, user, pw):
        st, hd, bd = self.req("GET", "/login")
        tok = re.search(r'name="csrf" value="([0-9a-f]{32})"', bd)
        return self.req("POST", "/login", form={"csrf": tok.group(1) if tok else "",
                                                "user": user, "password": pw})


def hdr(hd, name):
    return [v for k, v in hd if k.lower() == name.lower()]


def ldaplog():
    try:
        return open(LOG).read().splitlines()
    except OSError:
        return []


def sessfiles(tight=""):
    d = os.path.join(D, "sess" + tight)
    return sorted(x for x in os.listdir(d) if x.startswith("s-")) if os.path.isdir(d) else []


def hb(script):
    r = subprocess.run([sx.HIBR, "-c", 'mod load "%s/webserve.so"\n%s' % (MODS, script)],
                       capture_output=True, text=True, timeout=30, cwd=D)
    return r.returncode, r.stdout, r.stderr


try:
    os.makedirs(os.path.join(D, "static"))
    for fd, fn, tx in (("docs", "one.txt", "one\n"), ("api", "two.txt", "two\n"), ("elsewhere", "one.txt", "wrong\n")):
        os.makedirs(os.path.join(D, fd))
        open(os.path.join(D, fd, fn), "w").write(tx)
    os.makedirs(os.path.join(D, "t"))
    open(os.path.join(D, "static", "a.css"), "w").write("body{}\n")
    open(os.path.join(D, "static", ".hidden"), "w").write("no\n")
    open(os.path.join(D, "secret.txt"), "w").write("secret\n")
    os.symlink(os.path.join(D, "secret.txt"), os.path.join(D, "static", "link.txt"))
    open(os.path.join(D, "t", "m.html"), "w").write(
        "<h1>{{title}}</h1><ul>{{# items }}<li>{{name}} {{n}}</li>{{/ items }}</ul>"
        "{{^none}}empty{{/none}} raw={{{raw}}}")
    open(os.path.join(D, "app.hibr"), "w").write(APP)
    json.dump(DIR, open(os.path.join(D, "dir.json"), "w"))

    LP = freeport()
    lp = subprocess.Popen([sys.executable, tree("tests/ldapserve.py"), str(LP),
                           os.path.join(D, "dir.json"), LOG],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    PROCS.append(lp)
    lp.stdout.readline()
    P = freeport()
    T = freeport()
    start(P)
    start(T, "t")
    C = freeport()
    start(C, "c")

    # -- routes, templates, JSON
    st, hd, bd = raw(P, b"GET /members/al%20ice HTTP/1.1\r\nHost: t\r\n\r\n")
    check("a route's parameter is decoded, and a template escapes what it is given",
          st == 200 and bd == "<h1>&lt;b&gt;al ice&lt;/b&gt;</h1><ul><li>a 1</li>"
          "<li>x&amp;y 2</li></ul>empty raw=<i>ok</i>", (st, bd))
    check("every answer closes its connection and carries the safety headers",
          hdr(hd, "Connection") == ["close"] and hdr(hd, "X-Content-Type-Options") == ["nosniff"]
          and hdr(hd, "X-Frame-Options") == ["DENY"], hd)
    st, hd, bd = raw(P, b"GET /api/x?q=a%26b HTTP/1.1\r\n\r\n")
    check("webserve json keeps the map's JSON types, and a query field is decoded",
          st == 200 and json.loads(bd) == {"n": 3, "ok": True, "l": [1, 2], "q": "a&b"}
          and hdr(hd, "Content-Type") == ["application/json"], (st, bd))
    st, hd, bd = raw(P, b"HEAD /api/x HTTP/1.1\r\n\r\n")
    check("HEAD reaches a GET route, and is sent the length with no body",
          st == 200 and bd == "" and hdr(hd, "Content-Length") != ["0"], (st, hd, bd))
    st, hd, bd = raw(P, b"GET /quiet HTTP/1.1\r\n\r\n")
    check("a route function that answers nothing is a 500, and the log says which",
          st == 500 and "quiet answered nothing" in open(os.path.join(D, "err")).read(), st)
    st, hd, bd = raw(P, b"GET /gone HTTP/1.1\r\n\r\n")
    check("webserve error on an API route answers JSON, the text kept as text",
          st == 404 and json.loads(bd) == {"error": "no <such> thing"}, (st, bd))
    st, _, bd = raw(P, b"GET /nope HTTP/1.1\r\n\r\n")
    check("a path no route has is a 404", st == 404, st)
    st, _, _ = raw(P, b"PUT /api/x HTTP/1.1\r\nContent-Length: 0\r\n\r\n")
    check("a path that has a route under another method is a 405", st == 405, st)
    st, hd, bd = raw(P, b"GET /bad HTTP/1.1\r\n\r\n")
    check("a location holding a line break is refused, not sent",
          st == 200 and bd == "refused" and not hdr(hd, "Set-Cookie"), (st, hd, bd))
    st, _, bd = raw(P, b"GET /esc?v=%3Ca%20href%3D'x'%3E HTTP/1.1\r\n\r\n")
    check("x := webserve escape binds the escaped text and prints nothing",
          bd == "[&lt;a href=&#39;x&#39;&gt;]", bd)

    # A list inside a list entry is found in that entry, though the entry
    # holds no value of its own (Gitea #688): strings with {{.}}, maps by
    # their keys, and a name only the top has still found at the top.
    open(os.path.join(D, "t", "n.html"), "w").write(
        "{{#p}}[{{name}}:{{#r}}<{{.}}>{{/r}}{{#g}}({{t}}){{/g}}{{top}}]{{/p}}")
    _, out, err = hb('declare -gA M=(); M["top"]=T; M["p"]["0"]["name"]=a; '
                     'M["p"]["0"]["r"]["0"]=r1; M["p"]["0"]["r"]["1"]=r2; '
                     'M["p"]["0"]["g"]["0"]["t"]=g1; M["p"]["1"]["name"]=b; '
                     'M["p"]["1"]["r"]["0"]=r3; webserve page "%s/t/n.html" M' % D)
    check("a list nested in a list entry renders, strings and maps, and the top is still reached",
          out.rstrip().endswith("[a:<r1><r2>(g1)T][b:<r3>T]"), out[-200:] + err)

    # -- static files
    st, hd, bd = raw(P, b"GET /static/a.css HTTP/1.1\r\n\r\n")
    check("a static file is served with its type, and may be kept a while",
          st == 200 and bd == "body{}\n" and hdr(hd, "Content-Type") == ["text/css; charset=utf-8"]
          and hdr(hd, "Cache-Control") == ["max-age=300"], (st, hd, bd))
    sts = [raw(P, ("GET /static/%s HTTP/1.1\r\n\r\n" % p).encode())[0] for p in
           ("../secret.txt", "%2e%2e/secret.txt", "%2E%2E%2Fsecret.txt", "link.txt",
            ".hidden", "a.css%00.txt", "")]
    check("nothing outside the static folder is reached: dots, encoded dots, a link out, a dotfile, a NUL",
          sts == [404] * 7, sts)

    got = [raw(P, ("GET %s HTTP/1.1\r\n\r\n" % p).encode())[::2] for p in
           ("/static/a.css", "/docs/one.txt", "/docs/api/two.txt", "/docsx/one.txt", "/docs/api")]
    check("each static folder is served under its own prefix, the longest that fits, and the last said for a prefix has it",
          [g[0] for g in got] == [200, 200, 200, 404, 404] and [g[1] for g in got[:3]] == ["body{}\n", "one\n", "two\n"], got)

    # -- login and sessions
    c = Client(P)
    st, hd, _ = c.req("GET", "/me")
    check("a page that needs a login sends the browser to the login page",
          st == 303 and hdr(hd, "Location") == ["/login"], (st, hd))
    st, hd, _ = c.req("GET", "/api/me")
    check("an API route that needs a login answers 401 instead", st == 401, st)
    st, hd, bd = c.req("GET", "/login")
    pre = [v for v in hdr(hd, "Set-Cookie") if v.startswith("ws_pre=")]
    check("the login page carries a token, and its cookie is HttpOnly, Secure and SameSite=Strict",
          st == 200 and re.search(r'name="csrf" value="[0-9a-f]{32}"', bd) and pre
          and all(x in pre[0] for x in ("HttpOnly", "Secure", "SameSite=Strict")), (st, hd))
    n0 = len(ldaplog())
    st, _, _ = c.req("POST", "/login", form={"user": "al", "password": "pw1"})
    check("a login without the form's token is refused before the directory is asked",
          st == 401 and len(ldaplog()) == n0, (st, ldaplog()[n0:]))
    st, _, _ = c.login("al", "")
    check("an empty password is refused before any bind, where a directory would take it",
          st == 401 and len(ldaplog()) == n0, (st, ldaplog()[n0:]))
    st, _, bd = c.login("al", "nope")
    check("a wrong password is a 401 and says so", st == 401 and "wrong" in bd, st)
    st, hd, _ = c.login("al", "pw1")
    sid = c.jar.get("ws_sid", "")
    check("the right password logs in and goes to the page named",
          st == 303 and hdr(hd, "Location") == ["/me"] and len(sid) == 32, (st, hd))
    check("the pre-login token is dropped at login", "ws_pre" not in c.jar, c.jar)
    files = sessfiles()
    fst = os.stat(os.path.join(D, "sess", files[0])) if files else None
    dst = os.stat(os.path.join(D, "sess"))
    check("a session is a 0600 file in a 0700 folder, named by the token's hash, never the token",
          files == ["s-" + hashlib.sha256(sid.encode()).hexdigest()]
          and stat.S_IMODE(fst.st_mode) == 0o600 and stat.S_IMODE(dst.st_mode) == 0o700
          and sid not in open(os.path.join(D, "sess", files[0])).read(), files)
    st, _, bd = c.req("GET", "/me")
    check("the route sees the user and their groups", json.loads(bd) == {"user": "al", "groups": "staff"}, bd)
    check("a group the user is in lets them through, one they are not refuses them",
          c.req("GET", "/staff")[0] == 200 and c.req("GET", "/ops")[0] == 403)
    csrf = [l.split("\t")[1] for l in open(os.path.join(D, "sess", files[0])).read().splitlines()
            if l.startswith("csrf\t")][0]
    st, _, _ = c.req("POST", "/post", form={"x": "1"})
    check("a POST without the session's token is refused", st == 403, st)
    st, _, _ = c.req("POST", "/post", form={"x": "1", "csrf": "0" * 32})
    check("a POST with somebody else's token is refused", st == 403, st)
    st, _, bd = c.req("POST", "/post", form={"x": "7", "csrf": csrf})
    check("a POST carrying the token in its form goes through", st == 201 and json.loads(bd) == {"got": "7"}, (st, bd))
    st, _, bd = c.req("POST", "/post", form={"x": "8"}, headers={"X-CSRF-Token": csrf})
    check("so does one carrying it in X-CSRF-Token", st == 201 and json.loads(bd) == {"got": "8"}, (st, bd))
    f = Client(P)
    f.jar["ws_sid"] = "0123456789abcdef" * 2
    check("a session token nobody was given is no session", f.req("GET", "/me")[0] == 303)
    st, _, _ = c.req("POST", "/logout")
    check("logging out needs the token too", st == 403 and len(sessfiles()) == 1, st)
    st, hd, _ = c.req("POST", "/logout", form={"csrf": csrf})
    check("logging out ends the session: the file goes and the cookie is cleared",
          st == 303 and sessfiles() == [] and "ws_sid" not in c.jar, (st, sessfiles()))
    old = Client(P)
    old.jar["ws_sid"] = sid
    check("the old token is no use afterwards, and brings no session back",
          old.req("GET", "/me")[0] == 303 and sessfiles() == [])

    n0 = len(ldaplog())
    c2 = Client(P)
    st, _, _ = c2.login("a,b", "pw2")
    bd = c2.req("GET", "/me")[2]
    check("a user name with a comma is escaped in the DN, and a group naming the DN is found",
          st == 303 and json.loads(bd) == {"user": "a,b", "groups": "ops"}
          and "bind cn=a\\2cb,ou=users,dc=t" in ldaplog()[n0:], (st, bd, ldaplog()[n0:]))
    n0 = len(ldaplog())
    st, _, _ = Client(P).login("x=y)(cn=*", "pw")
    lines = ldaplog()[n0:]
    check("a user name cannot reach into the DN: its = is escaped, and a failed bind searches nothing",
          st == 401 and lines == ["bind cn=x\\3dy)(cn\\3d*,ou=users,dc=t"], lines)
    n0 = len(ldaplog())
    c3 = Client(P)
    c3.login("st*r", "pw4")
    bd = c3.req("GET", "/me")[2]
    lines = ldaplog()[n0:]
    check("nor into the filter: a * in a name is a character, not a wildcard",
          json.loads(bd or "{}") == {"user": "st*r", "groups": "staff"}
          and any("(memberUid=st*r)" in l for l in lines), (bd, lines))

    # -- limits, on the tight server
    st, _, _ = raw(T, b"GET /api/x HTTP/1.1\r\nX: " + b"a" * 600 + b"\r\n\r\n")
    check("a request head past the limit is a 431", st == 431, st)
    st, _, _ = raw(T, b"POST /post HTTP/1.1\r\nContent-Length: 65\r\n\r\n" + b"x" * 65)
    check("a body past the limit is a 413", st == 413, st)
    st, _, _ = raw(T, b"POST /post HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n41\r\n" + b"x" * 65 + b"\r\n0\r\n\r\n")
    check("and a chunked one past it is a 413 too", st == 413, st)
    st, _, _ = raw(T, b"GARBAGE\r\n\r\n")
    check("a request line that is not one is a 400", st == 400, st)
    t0 = time.time()
    st, _, _ = raw(T, b"GET /api/x HTTP/1.1\r\n", wait=10)
    check("a request that never finishes is ended at the time limit with a 408",
          st == 408 and time.time() - t0 < 5, (st, time.time() - t0))
    cs = []
    for who, pw in (("al", "pw1"), ("bo", "pw3"), ("a,b", "pw2")):
        cs.append(Client(C))
        cs[-1].login(who, pw)
        time.sleep(1.1)
    sts = [x.req("GET", "/me")[0] for x in cs]
    check("past the cap the session least recently used ends, and only it",
          sts == [303, 200, 200] and len(sessfiles("c")) == 2, (sts, sessfiles("c")))
    ct = Client(T)
    ct.login("al", "pw1")
    ok1 = ct.req("GET", "/me")[0] == 200
    time.sleep(3)
    st = ct.req("GET", "/me")[0]
    check("an idle session expires and its file is removed",
          ok1 and st == 303 and not any(open(os.path.join(D, "sesst", f)).read().startswith("user\tal")
                                        for f in sessfiles("t")), (ok1, st))

    # -- random requests: every one is answered, and nothing the sanitizers see
    import random
    seed = os.environ.get("SEED", "7")
    seed = random.randrange(1 << 30) if seed == "random" else int(seed)
    print("fuzz seed", seed)
    rng = random.Random(seed)
    seeds = [b"GET /members/x?a=1&b=%zz HTTP/1.1\r\nCookie: ws_sid=abc; ws_pre=x\r\n",
             b"POST /post HTTP/1.1\r\nContent-Type: application/x-www-form-urlencoded\r\n"
             b"Content-Length: 9\r\n\r\nx=%41&b=+",
             b"GET /static/a.css HTTP/1.1\r\nX-CSRF-Token: 00\r\n",
             b"GET /login HTTP/1.1\r\nHost: t\r\n"]
    alpha = b"%%=&;?/{}[]\x00\x7f\xff\r\n :.,abcAZ09+#*"
    silent = []
    for i in range(int(os.environ.get("ON", "300"))):
        m = bytearray(rng.choice(seeds))
        for _ in range(rng.randint(1, 8)):
            op, k = rng.randint(0, 2), rng.randrange(len(m) + 1)
            if op == 0:
                m[k:k] = bytes(rng.choice(alpha) for _ in range(rng.randint(1, 4)))
            elif op == 1 and k < len(m):
                del m[k:k + rng.randint(1, 3)]
            elif k < len(m):
                m[k] = rng.choice(alpha)
        head, sep, body = bytes(m).partition(b"\r\n\r\n")
        msg = head + b"\r\n\r\n" + body if sep else bytes(m) + b"\r\n\r\n"
        if b"Content-Length" in msg:
            msg = re.sub(rb"Content-Length:[^\r]*", b"Content-Length: %d" % len(body), msg)
        st, _, _ = raw(P, msg)
        if not st:
            silent.append(msg)
    errs = open(os.path.join(D, "err")).read()
    check("random requests are each answered, never a child dying silently",
          not silent, silent[:3])
    check("and nothing in them reaches the sanitizers",
          "AddressSanitizer" not in errs and "runtime error" not in errs,
          errs[-2000:])

    # -- a directory over TLS: its certificate is checked, whatever the environment says.
    # The address is 127.0.0.1, not localhost: libldap checks a certificate
    # for "localhost" against the machine's own host name instead.
    cert, key = os.path.join(D, "c.pem"), os.path.join(D, "k.pem")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key,
                    "-out", cert, "-days", "1", "-subj", "/CN=localhost",
                    "-addext", "subjectAltName=IP:127.0.0.1"], capture_output=True, check=True)
    SP = freeport()
    sl = subprocess.Popen([sys.executable, tree("tests/ldapserve.py"), str(SP),
                           os.path.join(D, "dir.json"), LOG, cert, key],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    PROCS.append(sl)
    sl.stdout.readline()
    U1, U2 = freeport(), freeport()
    start(U1, "u1", LURL="ldaps://127.0.0.1:%d" % SP, LDAPTLS_REQCERT="never")
    start(U2, "u2", LURL="ldaps://127.0.0.1:%d" % SP, LDAPTLS_CACERT=cert)
    n0 = len(ldaplog())
    st, _, _ = Client(U1).login("al", "pw1")
    check("a directory whose certificate nothing vouches for is not sent the password, LDAPTLS_REQCERT=never or not",
          st == 401 and len(ldaplog()) == n0, (st, ldaplog()[n0:]))
    st, _, _ = Client(U2).login("al", "pw1")
    check("and one whose certificate is trusted is", st == 303 and len(ldaplog()) > n0, st)

    # -- search-then-bind, against a directory shaped as glauth (Gitea #687)
    GLOG = os.path.join(D, "gldap.log")
    json.dump(GDIR, open(os.path.join(D, "gdir.json"), "w"))
    GP = freeport()
    gl = subprocess.Popen([sys.executable, tree("tests/ldapserve.py"), str(GP),
                           os.path.join(D, "gdir.json"), GLOG],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    PROCS.append(gl)
    gl.stdout.readline()
    pf = os.path.join(D, "svc.pw")
    open(pf, "w").write("svcpw\n")
    os.chmod(pf, 0o600)

    def glog():
        try:
            return open(GLOG).read().splitlines()
        except OSError:
            return []

    gcfg = dict(LURL="ldap://127.0.0.1:%d" % GP, LFIND="ou=users,dc=g",
                LAS="cn=svc,ou=svcaccts,dc=g", LPASS=pf, LGROUP="ou=groups,dc=g")
    G1 = freeport()
    start(G1, "g1", **gcfg)
    n0 = len(glog())
    c = Client(G1)
    st, _, _ = c.login("mira", "m1")
    _, _, bd = c.req("GET", "/api/me")
    me = json.loads(bd) if bd.startswith("{") else {}
    check("a user is found by a search as the service account and logged in as the DN found",
          st == 303 and me.get("user") == "mira" and glog()[n0:n0 + 3] ==
          ["bind cn=svc,ou=svcaccts,dc=g", "search ou=users,dc=g (uid=mira)",
           "bind cn=mira,ou=staff,ou=users,dc=g"], (st, me, glog()[n0:]))
    check("and their groups are the groupOfUniqueNames they are in, one with no cn named by its RDN",
          sorted(me.get("groups", "").split()) == ["staff", "worca"], (me, glog()[n0:]))
    st, _, _ = Client(G1).login("ned", "n1")
    c2 = Client(G1)
    c2.login("ned", "n1")
    _, _, bd = c2.req("GET", "/api/me")
    check("a user whose primary group is another is found as well, with their own groups",
          st == 303 and json.loads(bd).get("groups") == "admins", (st, bd))
    for who, pw, why in (("mira", "no", "a wrong password"), ("nobody", "x", "nobody"),
                         ("twin", "t1", "a name two entries share"), ("*", "x", "a star"),
                         ("a)(uid=*", "x", "a filter in the name")):
        n0 = len(glog())
        st, _, _ = Client(G1).login(who, pw)
        binds = [l for l in glog()[n0:] if l.startswith("bind ") and "svc" not in l]
        want = ["bind cn=mira,ou=staff,ou=users,dc=g"] if who == "mira" else []
        check("%s logs nobody in, and binds as no user it did not find once" % why,
              st != 303 and binds == want, (st, glog()[n0:]))
    n0 = len(glog())
    Client(G1).login("a)(uid=*", "x")
    # libldap sends an equality's value unescaped, so the stand-in logs the
    # text as typed; what shows it stayed one value is that the search was
    # one equality (a presence or an OR would log differently) and found
    # nobody, as the check above saw.
    check("the name is escaped in the search, so it is never a filter of its own",
          "search ou=users,dc=g (uid=a)(uid=*)" in glog()[n0:] and
          not [l for l in glog()[n0:] if "(?)" in l or "(|" in l], glog()[n0:])
    bp = os.path.join(D, "bad.pw")
    open(bp, "w").write("nope\n")
    os.chmod(bp, 0o600)
    G2 = freeport()
    start(G2, "g2", **dict(gcfg, LPASS=bp))
    n0 = len(glog())
    st, _, _ = Client(G2).login("mira", "m1")
    check("a service account the directory refuses logs nobody in, and no user is bound",
          st != 303 and [l for l in glog()[n0:] if l.startswith("bind ")] ==
          ["bind cn=svc,ou=svcaccts,dc=g"], (st, glog()[n0:]))
    open(bp, "w").write("svcpw\n")
    os.chmod(bp, 0o644)
    rc, _, err = hb("webserve ldap url ldaps://d find ou=u filter '(uid=%%s)' as cn=svc passfile %s" % bp)
    check("a password file others may read is refused at setup", rc != 0 and "0600" in err, err)
    open(bp, "w").write("\n")
    os.chmod(bp, 0o600)
    rc, _, err = hb("webserve ldap url ldaps://d find ou=u filter '(uid=%%s)' as cn=svc passfile %s" % bp)
    check("and so is an empty one, which would bind as nobody", rc != 0 and "empty" in err, err)
    rc, _, err = hb("webserve ldap url ldaps://d find ou=u filter '(uid=%%s)' as '' passfile %s" % pf)
    rc2, _, err2 = hb("webserve ldap url ldaps://d find ou=u filter '(uid=%%s)' passfile %s" % pf)
    rc3, _, err3 = hb("webserve ldap url ldaps://d user 'cn=%%s' find ou=u filter '(uid=%%s)' as cn=svc passfile %s" % pf)
    check("an empty account, a missing one, and a template beside a search are refused",
          rc == 2 and rc2 == 2 and rc3 == 2, (err, err2, err3))

    # -- a login rate limit (Gitea #694): failures counted per name and per
    # address before the directory is asked, refused with a 429 and
    # Retry-After past the limit, the directory never asked then.
    import hashlib
    import threading

    def binds(n0, dn):
        return [l for l in ldaplog()[n0:] if l == "bind " + dn]

    R1 = freeport()
    start(R1, "r1", RATE=":")
    for _ in range(10):
        Client(R1).login("al", "nope")
    n0 = len(ldaplog())
    st, hd, bd = Client(R1).login("al", "pw1")
    check("by default the eleventh login for a name in fifteen minutes is refused with a 429 and "
          "Retry-After, the right password too, and the directory is not asked",
          st == 429 and hdr(hd, "Retry-After") and 0 < int(hdr(hd, "Retry-After")[0]) <= 900
          and "Too many failed logins" in bd and not binds(n0, "cn=al,ou=users,dc=t"),
          (st, hd, ldaplog()[n0:]))
    names = [x for x in os.listdir(os.path.join(D, "sessr1")) if x.startswith("f-")]
    check("the counts are kept as files named by a hash, no name or address in the clear",
          len(names) == 2 and all(re.fullmatch(r"f-[0-9a-f]{64}", x) for x in names) and
          not any("al" in open(os.path.join(D, "sessr1", x)).read() for x in names), names)

    R2 = freeport()
    start(R2, "r2", RATE="webserve limit logins 3")
    for who in ("Bo", "BO", " bo "):
        Client(R2).login(who, "nope")
    st, _, _ = Client(R2).login("bo", "pw3")
    check("a name's case and blanks are one count: Bo, BO and bo trip a limit of three",
          st == 429, st)
    for _ in range(2):
        Client(R2).login("st*r", "nope")
    st1, _, _ = Client(R2).login("st*r", "pw4")
    for _ in range(2):
        Client(R2).login("st*r", "nope")
    st2, _, _ = Client(R2).login("st*r", "pw4")
    check("a success clears the name's count", st1 == 303 and st2 == 303, (st1, st2))

    R3 = freeport()
    start(R3, "r3", RATE="webserve limit loginaddrs 5")
    for who in ("n1", "n2", "n3", "n4", "n5"):
        Client(R3).login(who, "nope")
    n0 = len(ldaplog())
    st, hd, bd = Client(R3).login("al", "pw1")
    check("an address has its own count: five failures under five names refuse a sixth, "
          "with the same words", st == 429 and "Too many failed logins" in bd
          and not binds(n0, "cn=al,ou=users,dc=t"), (st, ldaplog()[n0:]))

    R4 = freeport()
    start(R4, "r4", RATE="webserve limit logins 3")
    cs = [Client(R4) for _ in range(8)]
    toks = []
    for c in cs:
        _, _, b = c.req("GET", "/login")
        toks.append(re.search(r'name="csrf" value="([0-9a-f]{32})"', b).group(1))
    n0 = len(ldaplog())
    out = []
    ths = [threading.Thread(target=lambda c=c, k=k: out.append(
        c.req("POST", "/login", form={"csrf": k, "user": "bo", "password": "nope"})[0]))
        for c, k in zip(cs, toks)]
    for th in ths:
        th.start()
    for th in ths:
        th.join()
    nb = len(binds(n0, "cn=bo,ou=users,dc=t"))
    check("eight wrong passwords sent at once reach the directory at most three times",
          nb <= 3 and sorted(out).count(429) >= 5, (nb, sorted(out)))

    R5 = freeport()
    start(R5, "r5", RATE="webserve limit logins 2")
    Client(R5).login("al", "nope")
    Client(R5).login("al", "nope")
    st1, _, _ = Client(R5).login("al", "pw1")
    f = os.path.join(D, "sessr5", "f-" + hashlib.sha256(b"n:al").hexdigest())
    ok = os.path.exists(f)
    if ok:
        open(f, "w").write("%d 2\n" % (time.time() - 901))
    st2, _, _ = Client(R5).login("al", "pw1")
    check("a count ends with its window: refused, and taken once fifteen minutes have passed",
          ok and st1 == 429 and st2 == 303, (ok, st1, st2))
    rc, _, err = hb("webserve limit logins 0")
    check("a limit must be a positive number", rc == 2, err)

    # -- what setup refuses
    rc, _, err = hb("webserve ldap url ldap://dir.example user 'cn=%s'")
    check("a directory reached in the clear over the network is refused", rc == 2 and "clear" in err, err)
    sts = [hb("webserve ldap url %s user 'cn=%%s'" % u)[0] for u in
           ("ldap://localhost.example.org", "ldap://127.0.0.1.example.org", "ldap://[::1]x")]
    check("a name that merely begins like this machine's is not this machine", sts == [2, 2, 2], sts)
    rc, _, err = hb("webserve ldap url ldaps://d user 'cn=%s,uid=%s'")
    check("a user pattern must hold %s exactly once", rc == 2, err)
    os.makedirs(os.path.join(D, "open"), mode=0o755)
    os.chmod(os.path.join(D, "open"), 0o755)
    rc, _, err = hb("webserve sessions %s/open" % D)
    check("a sessions folder others may read is refused", rc != 0 and "0700" in err, err)
    rc, _, err = hb("webserve on GET nope f")
    check("a route pattern must start with a slash", rc == 2, err)
    rc, out, err = hb("webserve page /nonexistent M")
    check("webserve page outside a request still answers, with a 500, and fails",
          rc != 0 and out.startswith("HTTP/1.1 500"), (rc, out[:40], err))

    # Event streams (Gitea #711): an answer that stays open, with the events
    # another process appends, to whoever may see them, until the session ends,
    # the reader goes or is too slow, or the app says every stream is to end.
    class Stream:
        """An open event stream, read as it comes: its status, then each event."""

        def __init__(self, port, path, jar=None, last=None, rcvbuf=0):
            self.s = socket.socket()
            if rcvbuf:
                self.s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, rcvbuf)
            self.s.settimeout(10)
            self.s.connect(("127.0.0.1", port))
            h = "GET %s HTTP/1.1\r\nHost: t\r\nAccept: text/event-stream\r\n" % path
            if jar:
                h += "Cookie: %s\r\n" % "; ".join("%s=%s" % kv for kv in jar.items())
            if last:
                h += "Last-Event-ID: %s\r\n" % last
            self.s.sendall((h + "\r\n").encode())
            self.buf = b""
            self.closed = False
            self.status = 0
            head = self.until(lambda: b"\r\n\r\n" in self.buf, 10)
            if head:
                first = self.buf.split(b"\r\n", 1)[0].decode(errors="replace")
                m = re.match(r"HTTP/1\.1 (\d+)", first)
                self.status = int(m.group(1)) if m else 0
                self.head, _, self.buf = self.buf.partition(b"\r\n\r\n")

        def until(self, cond, secs):
            end = time.time() + secs
            while not cond():
                left = end - time.time()
                if left <= 0 or self.closed:
                    return cond()
                self.s.settimeout(min(left, 0.2))
                try:
                    d = self.s.recv(65536)
                    if not d:
                        self.closed = True
                    self.buf += d
                except socket.timeout:
                    pass
                except OSError:
                    self.closed = True
            return True

        def events(self):
            out = []
            for blk in self.buf.decode(errors="replace").split("\n\n"):
                ev = {"data": []}
                for ln in blk.split("\n"):
                    if ln.startswith(":") or not ln:
                        continue
                    k, _, v = ln.partition(": ")
                    if k == "data":
                        ev["data"].append(v)
                    else:
                        ev[k] = v
                if "event" in ev:
                    ev["data"] = "\n".join(ev["data"])
                    out.append(ev)
            return out

        def wait(self, name, secs=10, n=1):
            self.until(lambda: len([e for e in self.events() if e["event"] == name]) >= n, secs)
            return [e for e in self.events() if e["event"] == name]

        def gone(self, secs=10):
            self.until(lambda: self.closed, secs)
            return self.closed

        def close(self):
            self.s.close()


    def emit(evdir, name, data, *opt):
        r = subprocess.run([sx.HIBR, "-c", 'mod load "$1/webserve.so"; webserve events "$2"; webserve limit eventlog 4096; id := webserve event "$3" "$4" "${@:5}"; echo "$id"',
                            "x", MODS, evdir, name, data] + list(opt), capture_output=True, text=True, timeout=20)
        return r.stdout.strip(), r.returncode, r.stderr


    def marks(evdir):
        try:
            return sorted(os.listdir(os.path.join(evdir, "streams")))
        except OSError:
            return []


    SP = freeport()
    start(SP, "s", HIBR_WSTESTMS="40")
    EV = os.path.join(D, "evs")
    a1, a2, b1 = Client(SP), Client(SP), Client(SP)
    a1.login("al", "pw1"), a2.login("al", "pw1"), b1.login("a,b", "pw2")
    s1 = Stream(SP, "/feed", a1.jar)
    s2 = Stream(SP, "/feed", b1.jar)
    check("a logged-in GET of a stream route answers 200 with an event stream that stays open",
          s1.status == 200 and b"text/event-stream" in s1.head and not s1.closed and s2.status == 200, s1.head)
    eid, rc, err = emit(EV, "queue", "first line\nsecond line")
    e1, e2 = s1.wait("queue"), s2.wait("queue")
    check("an event from another process reaches two open streams, with its id and every line of its data",
          rc == 0 and e1 and e2 and e1[0]["data"] == "first line\nsecond line" and e1[0].get("id") == eid
          and e2[0]["id"] == eid, (eid, err, e1, e2))
    emit(EV, "board", "ops only", "-g", "ops")
    emit(EV, "board", "for al", "-u", "al")
    emit(EV, "board", "everyone")
    b_al, b_ab = s1.wait("board", n=2), s2.wait("board", n=2)
    check("an event for a group or a user reaches only the streams whose session may see it",
          [e["data"] for e in b_al] == ["for al", "everyone"] and [e["data"] for e in b_ab] == ["ops only", "everyone"],
          (b_al, b_ab))
    st, hd, bd = raw(SP, b"GET /feed HTTP/1.1\r\nHost: t\r\n\r\n")
    st2, hd2, bd2 = Client(SP).req("GET", "/me")
    s3 = Stream(SP, "/feed/staff", b1.jar)
    check("a stream without access gets the refusal a page gets: a login first, then the group",
          st == st2 and st in (303, 401) and s3.status == 403, (st, st2, s3.status))
    s3.close()


    def sid_of(c):
        return "s-" + hashlib.sha256(c.jar["ws_sid"].encode()).hexdigest()


    def csrf_of(c, tight):
        f = os.path.join(D, "sess" + tight, "s-" + hashlib.sha256(c.jar["ws_sid"].encode()).hexdigest())
        return [l.split("\t")[1] for l in open(f).read().splitlines() if l.startswith("csrf\t")][0]


    s4 = Stream(SP, "/feed", a2.jar)
    st, _, _ = a2.req("POST", "/logout", form={"csrf": csrf_of(a2, "s")})
    check("a stream whose session logs out ends, and the others stay open",
          st == 303 and s4.gone(5) and not s1.closed and not s2.closed, (st, s4.closed))
    check("and it says so first, with an expired event a page answers by going to the login",
          [e["event"] for e in s4.events()][-1:] == ["expired"], s4.buf[-120:])

    # A reader that stops reading: its socket fills, it is dropped once the
    # slow-reader bound (500 ms here) has passed, and the others, read as they
    # go, still get everything.
    def waitmarks(c, n, secs=10):
        end = time.time() + secs
        while time.time() < end:
            if len([x for x in marks(EV) if x.startswith(sid_of(c) + ".")]) <= n:
                return True
            time.sleep(0.05)
        return False


    slow = Stream(SP, "/feed", b1.jar)
    slow.s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
    big = "x" * 100000
    mine0 = len([x for x in marks(EV) if x.startswith(sid_of(b1) + ".")])
    for n in range(100):
        emit(EV, "bulk", big)
        s1.until(lambda: False, 0.05)
        s2.until(lambda: False, 0.05)
        if waitmarks(b1, mine0 - 1, 0.01):
            break
    emit(EV, "after", "still here")
    dropped = waitmarks(b1, mine0 - 1, 5)
    errs = open(os.path.join(D, "errs")).read()
    check("a reader that stops reading is dropped, and the streams being read still get every event",
          dropped and "took more than 500 ms" in errs and s1.wait("after", 20) and s2.wait("after", 20)
          and not s1.closed and not s2.closed, (dropped, marks(EV), errs[-300:]))
    slow.close()

    # The limits: two streams a session, four in all; a beat every second.
    x1 = Stream(SP, "/feed", a1.jar)
    x2 = Stream(SP, "/feed", a1.jar)
    check("past the streams a session may have open, the next is refused with 429",
          x1.status == 200 and x2.status == 429, (x1.status, x2.status))
    x2.close()
    c3 = Client(SP)
    c3.login("bo", "pw3")
    y1, y2 = Stream(SP, "/feed", c3.jar), Stream(SP, "/feed", c3.jar)
    check("past the streams open in all, the next is refused with 503", y1.status == 200 and y2.status == 503,
          (y1.status, y2.status, marks(EV)))
    y1.close(), y2.close(), x1.close()
    waitmarks(a1, 1), waitmarks(c3, 0)
    beat0 = s1.buf.count(b": \n\n")
    s1.until(lambda: s1.buf.count(b": \n\n") >= beat0 + 2, 5)
    check("an open stream gets a sign of life at the beat (a second here)", s1.buf.count(b": \n\n") >= beat0 + 2,
          s1.buf[-200:])

    # Coming back: from the id last seen, exactly the events after it; from one
    # the log no longer keeps, a reset to start again from.
    mid = s1.wait("after")[0]["id"]
    emit(EV, "queue", "missed one")
    emit(EV, "queue", "and another")
    s1.wait("queue", 10, 3)
    r1 = Stream(SP, "/feed", a1.jar, last=mid)
    r1.wait("queue", 5, 2)
    check("a stream opened with the Last-Event-ID it saw last gets exactly the events since, in order",
          r1.status == 200 and [e["data"] for e in r1.events()] == ["missed one", "and another"],
          (mid, r1.status, r1.buf[:300], sorted(os.listdir(EV)), [open(os.path.join(EV, f), "rb").read(40) for f in ("log", "log.old") if os.path.exists(os.path.join(EV, f))]))
    r1.close()
    waitmarks(a1, 1)
    r2 = Stream(SP, "/feed", a1.jar, last="1.5")
    check("one from an event the log no longer keeps is told to start again (a reset event)",
          r2.wait("reset", 5) and not [e for e in r2.events() if e["event"] != "reset"], r2.buf[:200])
    r2.close()
    waitmarks(a1, 1)
    # The log turns over past its bound (4096 bytes here); a reader goes on into
    # the new log, and one coming back reads across both.
    for n in range(5):
        emit(EV, "turn", "t%d %s" % (n, "y" * 1500))
    tn = s1.wait("turn", 10, 5)
    r3 = Stream(SP, "/feed", a1.jar, last=tn[0]["id"])
    r3.wait("turn", 5, 4)
    check("past its bound the log turns over: a reader goes on into the new log, and one coming back reads across both",
          [e["data"][:2] for e in tn] == ["t0", "t1", "t2", "t3", "t4"] and tn[0]["id"].split(".")[0] != tn[4]["id"].split(".")[0]
          and [e["data"][:2] for e in r3.events()] == ["t1", "t2", "t3", "t4"], ([e["id"] for e in tn], [e["data"][:2] for e in r3.events()]))
    r3.close()
    waitmarks(a1, 1)
    st = raw(SP, b"HEAD /feed HTTP/1.1\r\nHost: t\r\nCookie: ws_sid=%s\r\n\r\n" % a1.jar["ws_sid"].encode(), 5)
    check("a HEAD of a stream route answers the headers and ends", st[0] == 200 and not st[2], st)

    # A burst from one process across many turnovers: a stream sends every
    # event in order, and wherever it could not -- more than a log behind --
    # it says reset first; nothing goes missing silently.
    sb = Stream(SP, "/feed", a1.jar, rcvbuf=2048)
    burst = subprocess.Popen([sx.HIBR, "-c", 'mod load "$1/webserve.so"; webserve events "$2"; webserve limit eventlog 4096; '
                              'for ((i = 0; i < 300; i++)); do webserve event seq "$i $3" > /dev/null; sleep 0.02; done', "x", MODS, EV,
                              "z" * 300], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.time() + 60
    while time.time() < end and not any(e["event"] == "seq" and e["data"].startswith("299 ") for e in sb.events()):
        sb.s.settimeout(0.2)
        try:
            d = sb.s.recv(1024)
            if not d:
                break
            sb.buf += d
        except socket.timeout:
            pass
        time.sleep(0.02)
    burst.wait(90)
    seen, silent, last = [], [], -1
    pending_reset = False
    for e in sb.events():
        if e["event"] == "reset":
            pending_reset = True
        elif e["event"] == "seq":
            n = int(e["data"].split()[0])
            if n != last + 1 and not pending_reset:
                silent.append((last, n))
            seen.append(n)
            last, pending_reset = n, False
    check("a burst across many turnovers arrives in order, and any gap in it comes after a reset, never silently",
          seen and seen[-1] == 299 and seen == sorted(seen) and not silent, (len(seen), silent[:5]))
    sb.close()
    waitmarks(a1, 1)

    # A restart: what the app runs before listen ends every open stream, and the
    # pages reconnect to the new one.
    rc = subprocess.run([sx.HIBR, "-c", 'mod load "$1/webserve.so"; webserve events "$2"; webserve streams end', "x", MODS, EV],
                        capture_output=True, text=True, timeout=20).returncode
    check("webserve streams end ends every open stream, which is what a restarted app runs",
          rc == 0 and s1.gone(5) and s2.gone(5), (rc, s1.closed, s2.closed))
    end = time.time() + 5
    while marks(EV) and time.time() < end:
        time.sleep(0.05)
    check("and no stream leaves its mark behind", marks(EV) == [], marks(EV))
    s5 = Stream(SP, "/feed", a1.jar)
    srv = [p for p in PROCS if getattr(p, "tight", None) == "s"][0]
    srv.kill()
    srv.wait()
    check("a stream ends once the server that opened it has gone (within a beat)", s5.status == 200 and s5.gone(5),
          (s5.status, s5.closed))
    rc, out, err = hb("webserve events %s/evn; webserve event 'two words' x" % D)
    rc2, out2, err2 = hb("webserve stream")
    check("an event's name is one word, and a stream is only a route's answer", rc == 2 and rc2 != 0, (err, err2))

    # Headers a route adds (-H), and a stream the app feeds itself (webserve
    # open, send and wait: Gitea #736, for worcad), on a server of their own.
    FP = freeport()
    start(FP, "f")
    EVF = os.path.join(D, "evf")
    st, hd, bd = raw(FP, b"GET /h/hdrs HTTP/1.1\r\nHost: t\r\n\r\n")
    check("-H adds a route's own headers to its answer, the value trimmed as HTTP trims it",
          st == 200 and hdr(hd, "worca-position") == ["42"] and hdr(hd, "retry-after") == ["5"] and '"n":"1"' in bd,
          (st, hd, bd))
    st, hd, bd = raw(FP, b"GET /h/bad HTTP/1.1\r\nHost: t\r\n\r\n")
    check("a header with a line break, one webserve writes itself, or a name that is not a token is refused, and nothing is sent",
          st == 200 and bd == "sent:[]" and not hdr(hd, "set-cookie") and hdr(hd, "content-length") != ["5"],
          (st, hd, bd))
    st, hd, bd = raw(FP, b"GET /h/err HTTP/1.1\r\nHost: t\r\n\r\n")
    s0 = socket.create_connection(("127.0.0.1", FP), 5)
    s0.sendall(b"GET /h/err HTTP/1.1\r\nHost: t\r\n\r\n")
    line = s0.recv(200).split(b"\r\n")[0]
    s0.close()
    check("webserve error takes -H too, and 429 says Too Many Requests",
          st == 429 and hdr(hd, "retry-after") == ["7"] and json.loads(bd) == {"error": "slow down"}
          and line == b"HTTP/1.1 429 Too Many Requests", (st, hd, bd, line))
    st, hd, bd = raw(FP, b"GET /h/cc HTTP/1.1\r\nHost: t\r\n\r\n")
    check("a Cache-Control given in any case replaces the default rather than being sent beside it",
          hdr(hd, "cache-control") == ["max-age=5"], hd)
    st, hd, bd = raw(FP, b"GET /h/page HTTP/1.1\r\nHost: t\r\n\r\n")
    check("webserve page takes -H", st == 200 and hdr(hd, "x-page") == ["1"], (st, hd))

    FLOG = os.path.join(D, "fedlog")
    f1 = Stream(FP, "/fed?k=t1")
    facts = f1.wait("fact", 5, 3)
    check("webserve open answers a stream with the route's headers, and send writes each event with the app's own id",
          f1.status == 200 and b"text/event-stream" in f1.head and b"Worca-Position: 7" in f1.head
          and [e.get("id") for e in facts] == ["1", "2", "3"] and all(e["data"] == "a\nb\nc" for e in facts),
          (f1.status, f1.head, facts))
    check("an id with a line break is refused rather than sent, so no field can be injected",
          b"event: x" not in f1.buf and "injected 2" in open(FLOG).read(), (f1.buf[:300], open(FLOG).read()))
    f2 = Stream(FP, "/fed?k=t2", last="5")
    got = f2.wait("fact", 5, 3)
    check("Last-Event-ID reaches the route as sent, so it resumes from the app's own position",
          [e.get("id") for e in got] == ["6", "7", "8"], got)
    b0 = f1.buf.count(b": \n\n")
    f1.until(lambda: f1.buf.count(b": \n\n") >= b0 + 2, 5)
    check("webserve wait sends a beat when one is due (a second here)", f1.buf.count(b": \n\n") >= b0 + 2,
          f1.buf[-100:])
    f3 = Stream(FP, "/fed?k=t1")
    f3b = Stream(FP, "/fed?k=t1")
    check("streams are counted by the app's key: past two for one key the next is refused with 429",
          f3.status == 200 and f3b.status == 429 and f2.status == 200, (f3.status, f3b.status, f2.status))
    f3b.close()
    f3.close()
    f2.close()
    end = time.time() + 5
    while "ended t2" not in open(FLOG).read() and time.time() < end:
        time.sleep(0.05)
    check("when the reader goes, webserve wait fails, so the app's loop ends",
          "ended t2" in open(FLOG).read(), open(FLOG).read())
    os.mkfifo(os.path.join(D, "fifo"))
    f4 = Stream(FP, "/fed?k=t3&fifo=1")
    f4.wait("fact", 5, 3)
    early = f4.wait("woke", 1.5)
    t0 = time.time()
    fw = os.open(os.path.join(D, "fifo"), os.O_WRONLY | os.O_NONBLOCK)
    os.write(fw, b"x")
    woke = f4.wait("woke", 5)
    took = time.time() - t0
    os.close(fw)
    check("webserve wait -f returns as soon as its descriptor can be read, not before",
          not early and woke and took < 10 and "woke 0" in open(FLOG).read(), (early, woke, took))
    fb = Stream(FP, "/fed/bad")
    r = fb.wait("r", 5)
    check("a key with a dot, a stream's own Cache-Control and a descriptor that is not open are each refused with 2",
          r and r[0]["data"] == "222" and b"max-age" not in fb.head, (r, fb.head))
    fb.close()
    slow = Stream(FP, "/fed/big", rcvbuf=4096)
    end = time.time() + 20
    while "slow ended" not in open(FLOG).read() and time.time() < end:
        time.sleep(0.1)
    errf = open(os.path.join(D, "errf")).read()
    check("a reader that stops reading a fed stream makes send fail once the slow bound passes",
          "slow ended" in open(FLOG).read() and "took more than 500 ms" in errf, (open(FLOG).read(), errf[-300:]))
    slow.close()
    st = raw(FP, b"HEAD /fed?k=t4 HTTP/1.1\r\nHost: t\r\n\r\n", 5)
    check("a HEAD of a fed stream answers the headers and ends", st[0] == 200 and not st[2], st)
    rc = subprocess.run([sx.HIBR, "-c", 'mod load "$1/webserve.so"; webserve events "$2"; webserve streams end', "x", MODS, EVF],
                        capture_output=True, text=True, timeout=20).returncode
    check("webserve streams end ends a fed stream too", rc == 0 and f1.gone(5) and f4.gone(5),
          (rc, f1.closed, f4.closed))
    end = time.time() + 5
    while marks(EVF) and time.time() < end:
        time.sleep(0.05)
    check("and a fed stream leaves no mark behind", marks(EVF) == [], marks(EVF))
    rc, out, err = hb("webserve send x")
    rc2, out2, err2 = hb("webserve open")
    check("send needs an open stream, and open is only a route's answer", rc == 2 and rc2 != 0, (err, err2))

    # A body that comes in many reads: the head's fields are not moved from
    # under the route when the buffer grows (lab, 0.99.607).
    s = socket.create_connection(("127.0.0.1", FP), 10)
    big = b"a" + b"x" * 299998 + b"z"
    s.sendall(b"POST /h/blen HTTP/1.1\r\nHost: t\r\nContent-Length: %d\r\n\r\n" % len(big))
    for i in range(0, len(big), 3000):
        s.sendall(big[i:i + 3000])
        if i % 30000 == 0:
            time.sleep(0.01)
    out = b""
    s.settimeout(10)
    try:
        while True:
            d = s.recv(65536)
            if not d:
                break
            out += d
    except socket.timeout:
        pass
    s.close()
    check("a body of 300 KB sent in pieces reaches its route whole",
          b"len=300000 /h/blen axxxxz" in out, out[:200])
    ch = b"".join(b"%x\r\n%s\r\n" % (len(c), c) for c in (b"ab", b"y" * 5000, b"cd")) + b"0\r\nX-T: 1\r\n\r\n"
    st = raw(FP, b"POST /h/blen HTTP/1.1\r\nHost: t\r\nTransfer-Encoding: chunked\r\n\r\n" + ch)
    check("a chunked body is decoded, its trailers dropped",
          st[0] == 200 and "len=5004 /h/blen abyycd" in st[2], st)
    huge = b"100000\r\n" + b"q" * 0x100000 + b"\r\n" + b"1\r\nq\r\n0\r\n\r\n"
    st = raw(FP, b"POST /h/blen HTTP/1.1\r\nHost: t\r\nTransfer-Encoding: chunked\r\n\r\n" + huge)
    st2 = raw(FP, b"POST /h/blen HTTP/1.1\r\nHost: t\r\nTransfer-Encoding: gzip\r\n\r\n")
    check("past the body limit a chunked body is 413, and another coding 501",
          st[0] == 413 and st2[0] == 501, (st[0], st2[0]))

    # A connection kept for the requests after the first (webserve limit keep):
    # what the function set stays, WS and the login do not, and nothing a
    # function prints or reads touches the next request.
    class Kept:
        def __init__(self, port):
            self.s = socket.create_connection(("127.0.0.1", port), 5)
            self.s.settimeout(5)
            self.b = b""

        def req(self, line, *hs, body=b""):
            self.send(line, *hs, body=body)
            return self.answer(line.startswith("HEAD"))

        def send(self, line, *hs, body=b""):
            self.s.sendall("\r\n".join((line + " HTTP/1.1", "Host: t") + hs + ("", "")).encode() + body)

        def answer(self, head=False):
            """The next answer by its own length: (status, Connection, body), or None at the end."""
            try:
                while b"\r\n\r\n" not in self.b:
                    d = self.s.recv(65536)
                    if not d:
                        return None
                    self.b += d
                h, _, self.b = self.b.partition(b"\r\n\r\n")
                h = h.decode()
                n = 0 if head else int(re.search(r"Content-Length: (\d+)", h).group(1))
                while len(self.b) < n:
                    self.b += self.s.recv(65536)
            except (OSError, AttributeError) as e:
                return ("broken: %r" % e, "", "")
            bd, self.b = self.b[:n], self.b[n:]
            return int(h.split()[1]), re.search(r"Connection: (\S+)", h).group(1), bd.decode()

    KEPT = r'''
webserve limit keep 2 6
webserve limit kept 2
N=0
kn() { N=$((N + 1)); webserve reply 200 "$N ${WS["query"]["q"]-none} ${WS["form"]["f"]-none}"; }
kstray() { echo "HTTP/1.1 200 OK"; cat; /bin/echo stray; webserve reply 200 clean; }
kquit() { exit 3; }
webserve on GET /n kn -o
webserve on POST /n kn -o
webserve on GET /stray kstray -o
webserve on GET /quit kquit -o
'''
    KP = freeport()
    start(KP, "kept", RATE=KEPT)
    k = Kept(KP)
    got = [k.req("GET /n?q=a"), k.req("POST /n", "Content-Type: application/x-www-form-urlencoded",
                                      "Content-Length: 3", body=b"f=b"), k.req("GET /n")]
    check("a kept connection answers one request after another in one process, each with its own words",
          got == [(200, "keep-alive", "1 a none"), (200, "keep-alive", "2 none b"),
                  (200, "keep-alive", "3 none none")], got)
    got = [k.req("GET /stray"), k.req("HEAD /n", ), k.req("GET /n"), k.answer()]
    check("what a function prints or reads touches no answer after it, and past its count it closes",
          got == [(200, "keep-alive", "clean"), (200, "keep-alive", ""), (200, "close", "5 none none"), None], got)
    kc = Client(KP)
    kc.login("al", "pw1")
    ck = "Cookie: ws_sid=" + kc.jar.get("ws_sid", "")
    k = Kept(KP)
    got = [k.req("GET /api/me", ck), k.req("GET /api/me")]
    check("the login is asked for each time, not kept from the request before",
          got[0][0] == 200 and '"al"' in got[0][2] and got[1][0] == 401, got)
    k.s.close()
    time.sleep(0.2)
    ends = {}
    for nm, line, hs, bd in (("asked to close", "GET /n", ("connection: Keep-Alive, Close",), b""),
                             ("a second request at once", "GET /n", (), b"GET /n HTTP/1.1\r\nHost: t\r\n\r\n"),
                             ("two lengths", "POST /n", ("Content-Length: 0", "Content-Length: 30"), b""),
                             ("a request refused", "GET /n", ("bad header",), b""),
                             ("a function that ends the shell", "GET /quit", (), b"")):
        k = Kept(KP)
        a = k.req(line, *hs, body=bd)
        ends[nm] = (a and a[:2], k.answer())
        k.s.close()
    check("and it closes after a close, a request sent too soon, a doubtful length, a refusal, an exit",
          [ends[x] for x in ends] == [((200, "close"), None)] * 2 + [((400, "close"), None)] * 2 +
          [((500, "close"), None)], ends)
    s10 = raw(KP, b"GET /n HTTP/1.0\r\n\r\n")
    check("HTTP/1.0 is answered and closed", hdr(s10[1], "connection") == ["close"], s10)
    ks = [Kept(KP) for _ in range(3)]
    got = [x.req("GET /n")[1] for x in ks]
    t0 = time.time()
    ks[0].s.settimeout(8)
    last = ks[0].answer()
    took = time.time() - t0
    check("no more are kept than kept says, and one nobody uses ends after keep seconds",
          got == ["keep-alive", "keep-alive", "close"] and last is None and 1.0 < took < 6, (got, last, took))
    k = Kept(KP)
    first = k.req("GET /n")
    srv = [p for p in PROCS if getattr(p, "tight", "") == "kept"][-1]
    srv.kill()
    srv.wait()
    t0 = time.time()
    last = k.answer()
    check("a kept connection ends with its server, not when its time is up",
          first[1] == "keep-alive" and last is None and time.time() - t0 < 1.5, (first, last, time.time() - t0))
    kv = hb("webserve limit keep 0; echo $?; webserve limit keep x 2> /dev/null; echo $?; webserve limit keep 5 0 2> /dev/null; echo $?; webserve limit kept 0 2> /dev/null; echo $?")
    check("keep takes seconds and a count, 0 keeps none", kv[1].split() == ["0", "2", "2", "2"], kv)

finally:
    for p in PROCS:
        p.kill()
        p.wait()

report(122)
