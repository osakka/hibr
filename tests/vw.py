#!/usr/bin/env python3
"""Drive the vw command against tests/bwserve.py, a stand-in server.

    python3 tests/vw.py [path-to-hibr]

Log in, sync and read the vault; refuse a wrong password; unlock again
with the server gone, from the vault kept here; a PIN; lock and the
timeout; and that nothing decrypted is left on disk. Every run has a
config, data and runtime folder of its own. Needs Python's cryptography
package for the stand-in server; skips, saying so, without it.
"""
import threading
import base64, hashlib, hmac, json, os, shutil, struct, subprocess, sys, tempfile, time, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen as sx
from screen import check, report, tree

try:
    import cryptography  # noqa: F401
except ImportError:
    print("vw: no cryptography package here for the stand-in server, nothing driven")
    print("0 passed, 0 failed")
    sys.exit(0)

if len(sys.argv) > 1:
    sx.HIBR = os.path.abspath(sys.argv[1])
HERE = os.path.dirname(os.path.abspath(__file__))
D = tempfile.mkdtemp(prefix="hibr-vw-")
PW = "correct horse battery staple"
ENV = dict(os.environ, XDG_CONFIG_HOME=os.path.join(D, "c"), XDG_DATA_HOME=os.path.join(D, "d"),
           XDG_RUNTIME_DIR=os.path.join(D, "r"), VW_STDIN="1",
           HIBR_MODPATH=os.environ.get("HIBR_TESTMODS") or tree("build/mods"))
VW = tree("programs/vw.hibr")


def vw(*args, stdin="", env=None):
    r = subprocess.run([sx.HIBR, VW] + list(args), input=stdin, capture_output=True, text=True,
                       env=dict(ENV, **(env or {})), timeout=60)
    return r.stdout.strip(), r.returncode, r.stderr.strip()


def vwbare(*args, stdin="", env=None):
    """vw as a script runs it: no VW_STDIN, and no controlling terminal to fall back on."""
    e = dict(ENV, **(env or {}))
    e.pop("VW_STDIN", None)
    r = subprocess.run([sx.HIBR, VW] + list(args), input=stdin, capture_output=True, text=True,
                       env=e, timeout=60, start_new_session=True)
    return r.stdout.strip(), r.returncode, r.stderr.strip()


def server(*extra):
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "bwserve.py")] + list(extra),
                         stdout=subprocess.PIPE, text=True)
    return p, int(p.stdout.readline().split()[1])


def stats(port):
    return json.load(urllib.request.urlopen("http://127.0.0.1:%d/stats" % port))


def totp(secret, t):
    k = base64.b32decode(secret)
    m = hmac.new(k, struct.pack(">Q", int(t) // 30), hashlib.sha1).digest()
    o = m[19] & 15
    return "%06d" % ((struct.unpack(">I", m[o:o + 4])[0] & 0x7fffffff) % 1000000)


srv, port = server()
try:
    out, rc, err = vw("server", "http://127.0.0.1:%d" % port)
    check("vw server keeps where the vault is", rc == 0, err)
    out, rc, err = vw("login", "pat@example.com", stdin="wrong password\n")
    check("a wrong master password is refused, saying why",
          rc != 0 and "incorrect" in err and stats(port)["token"] == 0, (out, err))
    out, rc, err = vw("login", "pat@example.com", stdin=PW + "\n")
    sess = out.split("=", 1)[1] if out.startswith("export VW_SESSION=") else ""
    check("vw login logs in, syncs and hands back a session to export",
          rc == 0 and sess and stats(port)["token"] == 1 and stats(port)["sync"] == 1, (out, err))
    S = {"VW_SESSION": sess}
    out, rc, err = vw("list", env=S)
    rows = [(l.split("\t") + [""])[:3] for l in out.split("\n") if l]
    check("vw list gives each item's id, name and user",
          [r[1:] for r in rows] == [["Example Mail", "pat"], ["Bank", "pat.doe"], ["Wifi", ""]], (out, err))
    # Every command puts the session's expiry forward, and the desktop reads
    # the same file once a frame: a moment when it is empty reads as locked.
    sessf = [os.path.join(p, f) for p, _, fs in os.walk(ENV["XDG_RUNTIME_DIR"])
             for f in fs if f == "session"][0]
    seen = {"reads": 0, "empty": 0}
    stop = threading.Event()

    def sessreader():
        while not stop.is_set():
            seen["reads"] += 1
            if not open(sessf).read():
                seen["empty"] += 1

    th = threading.Thread(target=sessreader)
    th.start()
    for _ in range(40):
        vw("list", env=S)
    stop.set()
    th.join()
    check("the session file is never empty while a command puts its expiry forward",
          seen["empty"] == 0 and seen["reads"] > 100, seen)
    out, rc, err = vw("get", "password", "mail", env=S)
    check("vw get password reads it, accents and all", out == "s3crét-mail", (out, err))
    out, rc, err = vw("get", "notes", "Bank", env=S)
    check("and an item behind a key of its own opens too", out == "the one with the card", (out, err))
    t = time.time()
    out, rc, err = vw("get", "totp", "Example Mail", env=S)
    check("vw get totp makes the code for now", out in (totp("JBSWY3DPEHPK3PXP", t), totp("JBSWY3DPEHPK3PXP", t + 30)),
          (out, err))
    out, rc, err = vw("get", "password", "a", env=S)
    check("a name that matches several asks for more", rc != 0 and "items have a" in err, (out, err))
    out, rc, err = vw("list")
    check("without the session the vault is locked", rc == 3 and "locked" in err, (out, err))
    out, rc, err = vw("list", env={"VW_SESSION": base64.b64encode(os.urandom(64)).decode()})
    check("and with someone else's it stays locked", rc == 3, (out, err))
    out, rc, err = vw("sync", env=S)
    check("vw sync fetches the vault again with the stored login, no password",
          rc == 0 and stats(port)["refresh"] == 1 and stats(port)["sync"] == 2, (out, err, stats(port)))
finally:
    srv.terminate()
    srv.wait()

# The server is gone: everything here works from the vault kept on disk.
out, rc, err = vw("unlock", stdin=PW + "\n")
sess = out.split("=", 1)[1] if out.startswith("export VW_SESSION=") else ""
check("with the server gone, vw unlock opens the vault kept here", rc == 0 and sess, (out, err))
S = {"VW_SESSION": sess}
out, rc, err = vw("get", "username", "bank", env=S)
check("and reads it offline", out == "pat.doe", (out, err))
out, rc, err = vw("get", "login", "bank", env=S)
check("vw get login gives the username and then the password, a line each",
      rc == 0 and out.split("\n") == ["pat.doe", "b4nk-p4ss"], (out, err))
# vw match: the logins for a site, the same host first, each address by
# its own rule -- Bank's is "host", so a sibling host does not reach it.
out, rc, err = vw("match", "bank.example.com", env=S)
rows = [l.split("\t") for l in out.split("\n") if l]
check("vw match gives the same host first, then the same base domain",
      rc == 0 and [(r[0], r[2]) for r in rows] == [("Bank", "pat.doe"), ("Example Mail", "pat")]
      and rows[0][1] == "c0000000-0000-0000-0000-000000000002", (out, err))
out, rc, err = vw("match", "www.example.com", env=S)
check("an address whose rule is host does not match a sibling host",
      rc == 0 and [l.split("\t")[0] for l in out.split("\n") if l] == ["Example Mail"], (out, err))
out, rc, err = vw("match", "example.org", env=S)
check("a site with no login is status 1, and says nothing", rc == 1 and out == "", (out, err))
out, rc, err = vw("match", "bank.example.com")
check("a locked vault is status 3", rc == 3, (out, err))
out, rc, err = vw("unlock", stdin="nope\n")
check("a wrong password offline opens nothing", rc != 0, (out, err))
out, rc, err = vw("pin", "set", stdin="2468\n", env=S)
check("a PIN can be set while unlocked", rc == 0, (out, err))
vw("lock", env=S)
out, rc, err = vw("list", env=S)
check("vw lock locks it, and the old session no longer opens", rc == 3, (out, err))
out, rc, err = vw("status")
check("a PIN not kept across a restart is forgotten on lock", "PIN set" not in out, out)
out, rc, err = vw("unlock", stdin=PW + "\n")
S = {"VW_SESSION": out.split("=", 1)[1]}
vw("pin", "set", "--keep", stdin="2468\n", env=S)
vw("lock", env=S)
out, rc, err = vw("unlock", "--pin", stdin="1111\n")
check("a kept PIN survives a lock, and a wrong one is refused", rc != 0 and "wrong PIN" in err, (out, err))
out, rc, err = vw("unlock", "--pin", stdin="2468\n")
S = {"VW_SESSION": out.split("=", 1)[1] if "=" in out else ""}
out2, rc2, err2 = vw("get", "password", "wifi", env=S)
check("the right PIN unlocks it", rc == 0 and rc2 != 0 and "no password" in err2, (out, err, out2, err2))
vw("timeout", "1")
run_dir = os.path.join(D, "r", "hibr-vw-%d" % os.getuid())
f = os.path.join(run_dir, "session")
exp, w = open(f).read().rstrip("\n").split("\t")
open(f, "w").write("%d\t%s\n" % (int(time.time()) - 5, w))
out, rc, err = vw("list", env=S)
check("a session unused past the timeout locks itself", rc == 3 and "unused" in err, (out, err))
modes = {os.path.relpath(p, D): oct(os.stat(p).st_mode & 0o777)
         for p in (os.path.join(D, "c", "hibr", "vw", "account.json"), os.path.join(D, "d", "hibr", "vw", "vault.json"))}
check("the account and the vault are kept private", set(modes.values()) == {"0o600"}, modes)
leak = [p for root, _, fs in os.walk(D) for p in [os.path.join(root, x) for x in fs]
        if any(s in open(p, "rb").read() for s in (b"s3cr", b"b4nk-p4ss", b"h0me-w1fi", b"refresh-pat"))]
check("nothing decrypted, and not the login's refresh token, is anywhere on disk", not leak, leak)

# --- two-factor (Gitea #156) ------------------------------------------------
#
# The protocol here is read from Vaultwarden's source rather than remembered,
# and the stand-in answers with its exact strings and status codes: a 400
# carrying TwoFactorProviders means "ask", a 401 means "that code was wrong",
# and a 400 *without* that key is a wrong password. A client that tells those
# apart by the status alone locks somebody out the first time their password
# is mistyped.
srv2, p2 = server("--2fa", "0")
try:
    D2 = tempfile.mkdtemp(prefix="hibr-vw2-")
    E2 = {"XDG_CONFIG_HOME": os.path.join(D2, "c"), "XDG_DATA_HOME": os.path.join(D2, "d"),
          "XDG_RUNTIME_DIR": os.path.join(D2, "r")}
    vw("server", "http://127.0.0.1:%d" % p2, env=E2)

    out, rc, err = vw("login", "pat@example.com", stdin=PW + "\n", env=E2)
    check("a login with two-factor on, and no code, says which provider it wants",
          rc != 0 and "authenticator" in err.lower(), (out, err))

    out, rc, err = vw("login", "pat@example.com", stdin=PW + "\n000000\n", env=E2)
    check("a wrong code fails with the server's own words",
          rc != 0 and "Two-step token is invalid" in err, (out, err))

    out, rc, err = vw("login", "pat@example.com", stdin=PW + "\n123456\n", env=E2)
    check("the code on the second line logs in", rc == 0 and "unlocked" in err, (out, err))

    acct = json.load(open(os.path.join(D2, "c", "hibr", "vw", "account.json")))
    check("the server's remember token is kept, and not in the clear",
          acct.get("remember", "").startswith("2.") and "remember-pat" not in open(
              os.path.join(D2, "c", "hibr", "vw", "account.json")).read(), acct.get("remember", "none"))

    before = stats(p2)["twofa"]
    out, rc, err = vw("login", "pat@example.com", stdin=PW + "\n", env=E2)
    check("the next login is not asked again, because the device is remembered",
          rc == 0 and stats(p2)["twofa"] == before, (out, err, before, stats(p2)["twofa"]))

    out, rc, err = vw("login", "pat@example.com", stdin="wrong password\n", env=E2)
    kept = json.load(open(os.path.join(D2, "c", "hibr", "vw", "account.json"))).get("remember", "")
    check("a wrong password is not mistaken for a dead token, and keeps it",
          rc != 0 and "incorrect" in err and kept, (err, kept))

    # A remember token the server stops honouring: it answers with the
    # providers again rather than 401, and the client has to ask rather than
    # die -- Vaultwarden drops them on a password change, so this is the
    # path that otherwise locks somebody out a week later.
    a = json.load(open(os.path.join(D2, "c", "hibr", "vw", "account.json")))
    a["remember"] = a["refresh"]
    json.dump(a, open(os.path.join(D2, "c", "hibr", "vw", "account.json"), "w"))
    out, rc, err = vw("login", "pat@example.com", stdin=PW + "\n123456\n", env=E2)
    check("a remember token the server has forgotten falls back to asking",
          rc == 0 and "unlocked" in err, (out, err))
finally:
    srv2.kill()

# A provider this client cannot do is named rather than half-tried.
# Provider 1 is the emailed code, and it is the only one that makes a
# request of its own before the code is typed: the server mails it when
# asked, and that ask carries the master password hash. Nothing drove this
# provider until Gitea #185, which is why the client could send a
# form-encoded hash in a JSON body for releases -- the stand-in replied 200
# to anything, and no check ever reached the endpoint at all.
srv4, p4 = server("--2fa", "1")
try:
    D4 = tempfile.mkdtemp(prefix="hibr-vw4-")
    E4 = {"XDG_CONFIG_HOME": os.path.join(D4, "c"), "XDG_DATA_HOME": os.path.join(D4, "d"),
          "XDG_RUNTIME_DIR": os.path.join(D4, "r")}
    vw("server", "http://127.0.0.1:%d" % p4, env=E4)

    before = stats(p4)["mailed"]
    out, rc, err = vw("login", "pat@example.com", stdin=PW + "\n", env=E4)
    check("an emailed code is asked for by name, and the server is told to send it",
          rc != 0 and "email" in err.lower() and stats(p4)["mailed"] == before + 1,
          (err, before, stats(p4)["mailed"]))

    # The code the server actually mailed, read the way a person reads their
    # inbox -- not a constant. A constant is what let the client mail a
    # *second* code and then submit the first for as long as provider 1 has
    # existed: the real server had already replaced it, so every attempt was
    # a 401, the dialog asked again, each attempt mailed again, and
    # Vaultwarden ended it with too many failures (Gitea #206).
    code = stats(p4)["code"]
    mailed = stats(p4)["mailed"]
    out, rc, err = vw("login", "pat@example.com", stdin=PW + "\n%s\n" % code, env=E4)
    check("and the code the server mailed logs in", rc == 0 and "unlocked" in err,
          (out, err))
    check("without mailing another one, which would have killed the code in hand",
          stats(p4)["mailed"] == mailed, (mailed, stats(p4)["mailed"]))

    # The terminal path -- mail first, then prompt -- is deliberately not
    # checked here and cannot be from this harness: without VW_STDIN the
    # *password* is read from a tty too, so a run with it unset dies at
    # "the password could not be read" long before two factor. What pins
    # the behaviour that matters is the pair above: a mail when there is no
    # code to use, and no mail when there is one. The terminal branch is
    # the order that was already there.
finally:
    srv4.kill()

srv3, p3 = server("--2fa", "7")
try:
    D3 = tempfile.mkdtemp(prefix="hibr-vw3-")
    E3 = {"XDG_CONFIG_HOME": os.path.join(D3, "c"), "XDG_DATA_HOME": os.path.join(D3, "d"),
          "XDG_RUNTIME_DIR": os.path.join(D3, "r")}
    vw("server", "http://127.0.0.1:%d" % p3, env=E3)
    out, rc, err = vw("login", "pat@example.com", stdin=PW + "\n123456\n", env=E3)
    check("a WebAuthn-only account is refused by name, not half-tried",
          rc != 0 and "WebAuthn" in err, (out, err))
finally:
    srv3.kill()

# --- vw register (Gitea #701) -----------------------------------------------
#
# The stand-in refuses what Vaultwarden refuses (an empty hash, a key that is
# not an EncString, malformed keys, too few iterations, an email already
# taken), so a client that sends none of it fails here. That the keys
# themselves are right -- the wrapped user key opens under the master key, the
# RSA pair is a real 2048-bit PKCS#8 and SPKI -- is tests/vw_crypto.py's, which
# checks `vwk new` against the cryptography package.
srv5, p5 = server()
try:
    D5 = tempfile.mkdtemp(prefix="hibr-vw5-")
    E5 = {"XDG_CONFIG_HOME": os.path.join(D5, "c"), "XDG_DATA_HOME": os.path.join(D5, "d"),
          "XDG_RUNTIME_DIR": os.path.join(D5, "r")}
    vw("server", "http://127.0.0.1:%d" % p5, env=E5)
    NEW, PW2 = "New.User@Example.com", "an entirely different passphrase"

    def registered():
        return json.load(urllib.request.urlopen("http://127.0.0.1:%d/registered" % p5))

    out, rc, err = vw("register", NEW, stdin=PW2 + "\n", env=E5)
    check("vw register makes the account and says how to log in", rc == 0 and "vw login" in err and out == "",
          (out, err))
    got = registered().get(NEW.lower(), {})
    mk = hashlib.pbkdf2_hmac("sha256", PW2.encode(), NEW.lower().encode(), 600000, 32)
    want = base64.b64encode(hashlib.pbkdf2_hmac("sha256", mk, PW2.encode(), 1, 32)).decode()
    check("the server was sent the lowercased email, PBKDF2 at 600000 iterations and the master password hash",
          got.get("email") == NEW.lower() and got.get("kdf") == 0 and got.get("kdfIterations") == 600000
          and got.get("masterPasswordHash") == want, got)
    check("it went through the two-step registration: register/finish carried the token the server handed back",
          str(got.get("emailVerificationToken", "")).startswith("eyJ"), got)
    sent = json.dumps(got)
    kept = [p for root, _, fs in os.walk(D5) for p in [os.path.join(root, x) for x in fs]
            if PW2.encode() in open(p, "rb").read()]
    check("the master password itself is neither sent nor kept", PW2 not in sent and not kept, kept)
    out, rc, err = vw("register", NEW, stdin=PW2 + "\n", env=E5)
    check("an email already registered is refused with the server's own words",
          rc == 1 and "already exists" in err, (out, err))
    out, rc, err = vw("register", "not an address", stdin=PW2 + "\n", env=E5)
    check("something that is not an email address is refused before any request",
          rc == 2 and len(registered()) == 1, (out, err))
    out, rc, err = vw("register", "empty@example.com", stdin="\n", env=E5)
    check("an empty master password is refused and registers nothing",
          rc != 0 and "empty" in err and len(registered()) == 1, (out, err))
finally:
    srv5.kill()

# A server with mail on answers the first step with 204 and mails a link;
# vw says so and registers nothing, and the link saved to a file finishes it.
# One older than the two-step registration has only /identity/accounts/register.
for mode in ("mail", "old"):
    srv6, p6 = server("--register", mode)
    try:
        D6 = tempfile.mkdtemp(prefix="hibr-vw6-")
        E6 = {"XDG_CONFIG_HOME": os.path.join(D6, "c"), "XDG_DATA_HOME": os.path.join(D6, "d"),
              "XDG_RUNTIME_DIR": os.path.join(D6, "r")}
        vw("server", "http://127.0.0.1:%d" % p6, env=E6)
        regs = lambda: json.load(urllib.request.urlopen("http://127.0.0.1:%d/registered" % p6))
        out, rc, err = vw("register", "mo@example.com", stdin="pw for mo\n", env=E6)
        if mode == "old":
            check("a server older than the two-step registration is registered with the single request",
                  rc == 0 and "mo@example.com" in regs(), (out, err))
            continue
        check("a server that mails a link: vw says so, names --token, and registers nothing",
              rc == 0 and "--token" in err and not regs(), (out, err))
        link = stats(p6).get("regmail", "")
        tf = os.path.join(D6, "link")
        open(tf, "w").write("Hello,\n" + link + "\n")
        out, rc, err = vw("register", "mo@example.com", "--token", os.path.join(D6, "nope"), stdin="x\n", env=E6)
        bad = rc != 0
        open(os.path.join(D6, "wrong"), "w").write("eyJ0eXAiOiJKV1QifQ.forged.sig\n")
        out, rc, err = vw("register", "mo@example.com", "--token", os.path.join(D6, "wrong"),
                          stdin="pw for mo\n", env=E6)
        check("a missing token file or a token the server did not issue is refused, and registers nothing",
              bad and rc == 1 and "does not match" in err and not regs(), (out, err))
        out, rc, err = vw("register", "mo@example.com", "--token", tf, stdin="pw for mo\n", env=E6)
        check("the mailed link in a file finishes the registration",
              rc == 0 and regs().get("mo@example.com", {}).get("emailVerificationToken") in link, (out, err, link))
    finally:
        srv6.kill()

# --- organisation items (Gitea #702) -----------------------------------------
#
# The stand-in's organisations are made with Python's cryptography package:
# the account's private key under the user key, each organisation's key
# RSA-OAEP-wrapped to its public key (SHA-1 for one, SHA-256 for the other),
# items under the organisation key or behind a key of their own wrapped by it.
for bad in (False, True):
    srv7, p7 = server("--org-bad" if bad else "--org")
    try:
        D7 = tempfile.mkdtemp(prefix="hibr-vw7-")
        E7 = {"XDG_CONFIG_HOME": os.path.join(D7, "c"), "XDG_DATA_HOME": os.path.join(D7, "d"),
              "XDG_RUNTIME_DIR": os.path.join(D7, "r")}
        vw("server", "http://127.0.0.1:%d" % p7, env=E7)
        out, rc, err = vw("login", "pat@example.com", stdin=PW + "\n", env=E7)
        E7["VW_SESSION"] = out.split("=", 1)[1] if out.startswith("export VW_SESSION=") else ""
        out, rc, err = vw("list", env=E7)
        names = [l.split("\t")[1] for l in out.split("\n") if l]
        if bad:
            check("an organisation whose key does not open is named once, its items left out, everything else read",
                  rc == 0 and err.count("Elsewhere") == 1 and err.count("\n") == 0 and "" not in names
                  and "Their login" not in names and "Release signing key" in names and "Example Mail" in names,
                  (out, err))
            out, rc, err = vw("collections", env=E7)
            out2, rc2, err2 = vw("match", "mail.example.com", env=E7)
            out3, rc3, err3 = vw("get", "password", "Forge agents", env=E7)
            check("and collections, match and get go on past it, naming it once each",
                  rc == 0 and [l.split("\t")[2] for l in out.split("\n") if l] == ["release", "household"]
                  and rc2 == 0 and "Their login" not in out2 and "Example Mail" in out2
                  and out3 == "f0rge-pw" and all(e.count("Elsewhere") == 1 for e in (err, err2, err3)),
                  (out, err, out2, err2, out3, err3))
            continue
        check("vw list shows an organisation's items beside the account's own",
              names == ["Example Mail", "Bank", "Wifi", "Release signing key", "Forge agents", "Home router"]
              and rc == 0, (out, err))
        out, rc, err = vw("orgs", env=E7)
        check("vw orgs lists every organisation, an invited one too",
              [l.split("\t")[1] for l in out.split("\n") if l] == ["ITD Labs", "Family", "Pending"], (out, err))
        out, rc, err = vw("collections", env=E7)
        check("vw collections decrypts each collection's name under its organisation's key",
              [l.split("\t")[2] for l in out.split("\n") if l] == ["release", "household"], (out, err))
        out, rc, err = vw("collections", "ITD Labs", env=E7)
        check("and takes an organisation by name", [l.split("\t")[2] for l in out.split("\n") if l] == ["release"],
              (out, err))
        out, rc, err = vw("list", "--collection", "release", env=E7)
        check("vw list --collection lists only that collection's items",
              [l.split("\t")[1] for l in out.split("\n") if l] == ["Release signing key", "Forge agents"], (out, err))
        out, rc, err = vw("list", "--org", "Family", env=E7)
        check("vw list --org lists only that organisation's",
              [l.split("\t")[1] for l in out.split("\n") if l] == ["Home router"], (out, err))
        out, rc, err = vw("get", "notes", "Release signing key", env=E7)
        check("an organisation item behind a key of its own reads, an armoured key's lines intact",
              out.startswith("-----BEGIN PGP PRIVATE KEY BLOCK-----\n\nlQdG") and out.endswith("-----END PGP PRIVATE KEY BLOCK-----"),
              (out, err))
        out, rc, err = vw("get", "password", "Forge agents", env=E7)
        check("one under the organisation's key (OAEP with SHA-1) reads", out == "f0rge-pw", (out, err))
        out, rc, err = vw("get", "password", "Home router", env=E7)
        check("and one whose organisation's key is OAEP with SHA-256", out == "r0uter", (out, err))
        out, rc, err = vw("get", "field", "passphrase", "Release signing key", env=E7)
        out2, rc2, err2 = vw("get", "field", "nothing", "Release signing key", env=E7)
        check("vw get field reads a custom field, and says when there is none",
              out == "not-a-real-one" and rc2 != 0 and "no field" in err2, (out, err, err2))
        kept = [p for root, _, fs in os.walk(D7) for p in [os.path.join(root, x) for x in fs]
                if b"f0rge-pw" in open(p, "rb").read() or b"not-a-real-one" in open(p, "rb").read()]
        check("nothing decrypted from an organisation is written anywhere", not kept, kept)
    finally:
        srv7.kill()

# The site's first login (0.99.598): a password on a pipe, from a script with
# no terminal at all. vw read standard input only under VW_STDIN, asked
# vwk for the terminal, and vwk -- finding none -- went on with a password
# it never read and crashed (SIGSEGV).
srv8, p8 = server()
try:
    D8 = tempfile.mkdtemp(prefix="hibr-vw8-")
    E8 = {"XDG_CONFIG_HOME": os.path.join(D8, "c"), "XDG_DATA_HOME": os.path.join(D8, "d"),
          "XDG_RUNTIME_DIR": os.path.join(D8, "r")}
    vwbare("server", "http://127.0.0.1:%d" % p8, env=E8)
    out, rc, err = vwbare("login", "pat@example.com", stdin=PW + "\n", env=E8)
    check("vw login takes the password from a pipe with no VW_STDIN and no terminal",
          rc == 0 and out.startswith("export VW_SESSION=") and "no terminal" not in err, (out, rc, err))
    E8["VW_SESSION"] = out.split("=", 1)[1] if out.startswith("export VW_SESSION=") else ""
    out, rc, err = vwbare("list", env=E8)
    check("and the session it hands back reads the vault", rc == 0 and "Example Mail" in out, (out, err))
    r = subprocess.run([sx.HIBR, "-c", "mod load %s/vw.so; vwk hash -e a@b.c -k pbkdf2 -i 5000; echo st=$?"
                        % (os.environ.get("HIBR_TESTMODS") or tree("build/mods"))],
                       capture_output=True, text=True, timeout=60, start_new_session=True, stdin=subprocess.DEVNULL)
    check("vwk asked for a password with no terminal fails cleanly, saying so, rather than crashing",
          r.returncode == 0 and r.stdout.strip() == "st=1" and "no terminal" in r.stderr, (r.returncode, r.stdout, r.stderr))
finally:
    srv8.kill()

shutil.rmtree(D, True)
report(66)
