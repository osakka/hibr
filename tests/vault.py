#!/usr/bin/env python3
"""Drive the Vault desk accessory and the desktop's vault through a pty.

    python3 tests/vault.py [path-to-hibr]

Against hibr-vault's tests/bwserve.py, the stand-in server: log in from the Vault
window, a wrong password first; find an item; copy its password and its
username, which reach the terminal's clipboard but never the clipboard
history, and leave it again when their time is up; sync through the
desktop's own exported session; lock; and in a new desktop unlock again,
offline, from the vault kept here. Every run has config, data, state and
runtime folders of its own. Needs Python's cryptography package for the
stand-in server, and a hibr-vault checkout beside this one (HV_SRC,
default ../hibr-vault) for the hv command, its module and that server --
the client is its own package since 0.99.600; skips, saying so, without
either.
"""
import base64, os, re, shutil, subprocess, sys, tempfile, time, urllib.request, json

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen as sx
from screen import Term, check, report, load, tree, press, release

try:
    import cryptography  # noqa: F401
except ImportError:
    print("vault: no cryptography package here for the stand-in server, nothing driven")
    print("0 passed, 0 failed")
    sys.exit(0)

if len(sys.argv) > 1:
    sx.HIBR = os.path.abspath(sys.argv[1])
HERE = os.path.dirname(os.path.abspath(__file__))
HV = os.path.abspath(os.environ.get("HV_SRC") or tree("../hibr-vault"))
HVSO = os.path.join(HV, "build", "hv.so")
if os.path.isdir(HV) and not os.path.exists(HVSO):
    subprocess.run(["make", "-s", "-C", HV, "HIBR_SRC=" + tree(".")], capture_output=True)
if not (os.path.exists(HVSO) and os.path.exists(os.path.join(HV, "scripts", "hv.hibr"))):
    print("vault: no hibr-vault checkout built at %s (HV_SRC), nothing driven" % HV)
    print("0 passed, 0 failed")
    sys.exit(0)
# A module tcc links says nothing of its stack, and the C library lets only a
# program that says as little load it: not the sanitizer build, which gcc links.
_ld = subprocess.run([sx.HIBR, "-c", load(HVSO) + "echo loaded"], capture_output=True, text=True)
if "loaded" not in _ld.stdout or "executable stack" in _ld.stderr:
    print("skipped: hibr-vault's module does not load into this build: " + _ld.stderr.strip()[-200:])
    print("0 passed, 0 failed")
    sys.exit(0)
BWSERVE = os.path.join(HV, "tests", "bwserve.py")
SLOW = 4 if os.environ.get("ASAN_OPTIONS") else 1
D = tempfile.mkdtemp(prefix="hibr-vault-")


def hvenv(d):
    """A run's own folders, and the hv command and module from the checkout."""
    return {"XDG_CONFIG_HOME": os.path.join(d, "c"), "XDG_DATA_HOME": os.path.join(d, "d"),
            "XDG_RUNTIME_DIR": os.path.join(d, "r"), "XDG_STATE_HOME": os.path.join(d, "s"),
            "HV_SCRIPT": os.path.join(HV, "scripts", "hv.hibr"),
            "HIBR_MODPATH": os.path.join(HV, "build") + ":" + (os.environ.get("HIBR_TESTMODS") or tree("build/mods"))}


ENV = hvenv(D)
PW = "correct horse battery staple"
CLIPFILE = os.path.join(D, "s", "hibr", "clipboard.json")


def session(tag, pre="", post=""):
    sess = os.path.join(D, tag + ".hibr")
    open(sess, "w").write("%s%s\n. %s\ndt_regload %s\ndt_regload %s\n%s\ndt_open\ndt_new Vault 20 64 1 2 vault\ndt_run\ndt_close\n" % (
        load("console", HVSO, "dav"), pre, tree("programs/desktop/desktop.hibr"),
        tree("programs/desktop/apps/vault.hibr"),
        tree("programs/desktop/control-panel/vaultset.hibr"), post))
    return Term(sess, rows=30, cols=100, settle=1.5, env=ENV)


def look(t, secs=0.5):
    t.collect(secs * SLOW)
    return t.screen()


def waitfor(t, text, secs=8.0):
    end = time.time() + secs * SLOW
    while True:
        sc = look(t, 0.3)
        if sc.find(text) or time.time() > end:
            return sc


def clipn(t, n, secs=8.0):
    """Wait until the clipboard has been set more than n times, and give back
    the whole list. Waiting for the *note* instead ("Copied") is what made
    two of these checks fail under the sanitizers in a parallel run: the note
    from the copy before is still on screen, so the wait returns at once and
    the check reads the clipboard before the copy it is about has happened."""
    end = time.time() + secs * SLOW
    while len(clips(t)) <= n and time.time() < end:
        look(t, 0.3)
    return clips(t)


def clips(t):
    """What the desktop has put on the terminal's clipboard, in order."""
    return [base64.b64decode(m.group(1)).decode("utf8", "replace")
            for m in re.finditer(rb"\x1b\]52;c;([A-Za-z0-9+/=]*)(?:\x07|\x1b\\)", t.out)]


def stats(port):
    return json.load(urllib.request.urlopen("http://127.0.0.1:%d/stats" % port))


srv = subprocess.Popen([sys.executable, BWSERVE], stdout=subprocess.PIPE, text=True)
port = int(srv.stdout.readline().split()[1])
URL = "http://127.0.0.1:%d" % port
try:
    t = session("first", "DT_HVCLEAR=2")
    try:
        sc = look(t)
        check("with no account the Vault offers to log in", sc.find("No vault yet") and sc.find("Log In"), sc)
        t.keys([b"\r"])
        sc = waitfor(t, "Log In to a Vault")
        check("enter opens the login dialog, its server field first",
              sc.find("Server:") and sc.find("Email:") and sc.find("Password:"), sc)
        t.keys([URL.encode(), b"\t", b"pat@example.com", b"\t", b"wrong one", b"\r"])
        sc = waitfor(t, "incorrect")
        check("a wrong password is refused in the dialog, with the server's reason, and nothing typed shown",
              sc.find("incorrect") and sc.find("Log In to a Vault") and not sc.find("wrong one"), sc)
        t.keys([PW.encode(), b"\r"])
        sc = waitfor(t, "unlocked until")
        rows = [r for r in range(30) if any(n in sc.row(r) for n in ("Bank", "Example Mail", "Wifi"))]
        names = [next(n for n in ("Bank", "Example Mail", "Wifi") if n in sc.row(r)) for r in rows]
        check("the right one logs in: the items, sorted by name, with their users",
              names == ["Bank", "Example Mail", "Wifi"] and "pat.doe" in sc.row(rows[0]), (names, sc))
        check("and the password typed never reached the screen", PW not in t.text, "")
        t.keys([b"mail"])
        sc = look(t)
        check("typing finds by name", sc.find("Example Mail") and not sc.find("Bank"), sc)
        t.keys([b"\r"])
        sc = waitfor(t, "Copied")
        check("enter copies the password to the terminal's clipboard",
              "s3crét-mail" in clips(t), clips(t))
        n = len(clips(t))
        t.keys([b"\t", b"\t", b"\r"])
        c = clipn(t, n)
        check("the Username button copies the username", c[-1:] == ["pat"], c)
        # DT_HVCLEAR=2, and the ticker that clears it runs after a frame --
        # so this waits for the clipboard to be set again, with nothing in
        # it, rather than for two seconds to have passed.
        n = len(c)
        c = clipn(t, n, 12.0)
        check("a copied secret leaves the clipboard when its time is up",
              len(c) > n and c[-1] == "", c)
        hist = open(CLIPFILE).read() if os.path.exists(CLIPFILE) else ""
        check("and never reaches the clipboard history", "s3cr" not in hist and "pat" not in hist, hist)
        # F10 opens the menu bar on the hibr menu; one right arrow is File.
        before = stats(port)["sync"]
        t.keys([b"\x1b[21~", b"\x1b[C", b"s"])
        ok = False
        end = time.time() + 8 * SLOW
        while time.time() < end and not ok:
            look(t, 0.3)
            ok = stats(port)["sync"] > before
        check("File > Sync Now syncs through the session the desktop exported", ok, stats(port))
        t.keys([b"\x1b[21~", b"\x1b[C", b"l"])
        sc = waitfor(t, "The vault is locked.")
        sess = os.path.join(D, "r", "hibr-hv-%d" % os.getuid(), "session")
        check("File > Lock locks it, for every shell: the session is gone",
              sc.find("The vault is locked.") and not os.path.exists(sess), sc)
    finally:
        t.quit()
finally:
    srv.terminate()
    srv.wait()

# A new desktop, the server gone: unlock from the vault kept here.
t = session("second")
try:
    sc = look(t)
    check("a new desktop starts locked, the account remembered",
          sc.find("The vault is locked.") and sc.find("pat@example.com"), sc)
    t.keys([b"\r"])
    sc = waitfor(t, "Unlock the Vault")
    t.keys([b"nope", b"\r"])
    sc = waitfor(t, "wrong master password")
    check("offline, a wrong password is refused", sc.find("wrong master password"), sc)
    t.keys([PW.encode(), b"\r"])
    sc = waitfor(t, "unlocked until")
    check("and the right one opens the vault kept here", sc.find("Bank") and sc.find("Wifi"), sc)
finally:
    t.quit()

# --- a login picked for a site (the Browser's fill, Gitea #474) ----------
#
# dt_hvpick on a locked vault opens the unlock dialog and goes on from
# there; several logins for the site are offered in the vault's picker, the
# same host first; one is handed back without asking.
PICK = os.path.join(D, "pick")
PICKED = os.path.join(D, "picked")
SRV = os.path.join(D, "srv")
open(PICK, "w").write("bank.example.com\n")
post = """vt_picked() { echo "$1" >> %s; }
vt_picktick() {
	local h
	[ -r %s ] || return 0
	read -r h < %s
	rm -f %s
	dt_hvpick "$h" vt_picked
}
dt_ticker vt_picktick
vt_srvtick() {
	local a id
	[ -r %s ] || return 0
	read -r a < %s
	rm -f %s
	id := dt_davserver
	DSV[$id]["url"]=$a
	DSV[$id]["urlcur"]=${#a}
	DSV[$id]["focus"]=url
	dt_want 10
}
dt_ticker vt_srvtick""" % (PICKED, PICK, PICK, PICK, SRV, SRV, SRV)
t = session("pick", post=post)
try:
    sc = waitfor(t, "Unlock the Vault")
    check("a pick on a locked vault asks to unlock it first", sc.find("Unlock the Vault"), sc)
    t.keys([PW.encode(), b"\r"])
    sc = waitfor(t, "Choose a Login")
    rows = [r for r in range(30) if "Choose a Login" not in sc.row(r) and
            any(n in sc.row(r) for n in ("Bank", "Example Mail"))]
    names = [next(n for n in ("Bank", "Example Mail") if n in sc.row(r)) for r in rows]
    check("then the picker offers the site's logins, the same host first",
          sc.find("Logins for bank.example.com") and names[:2] == ["Bank", "Example Mail"], (names, sc))
    t.keys([b"\x1b[B", b"\r"])
    end = time.time() + 8 * SLOW
    while not os.path.exists(PICKED) and time.time() < end:
        look(t, 0.3)
    got = open(PICKED).read().split() if os.path.exists(PICKED) else []
    check("the one chosen is handed back by id, and the picker goes",
          got == ["c0000000-0000-0000-0000-000000000001"] and not look(t).find("Choose a Login"), (got, look(t)))
    open(PICK, "w").write("mail.example.com\n")
    t.keys([b"\x1b[B"])
    end = time.time() + 8 * SLOW
    while len(got) < 2 and time.time() < end:
        look(t, 0.3)
        got = open(PICKED).read().split() if os.path.exists(PICKED) else []
    check("a site with one login gets it without a picker",
          got[1:] == ["c0000000-0000-0000-0000-000000000001"] and not look(t).find("Choose a Login"), (got, look(t)))
    # A sign-in form of the desktop's own -- the Server dialog -- fills
    # from the vault the same way: a key mark beside its password while
    # there is a vault, and Fill Sign-In (mod-l) or a click on the mark.
    open(SRV, "w").write("https://bank.example.com/dav\n")
    t.keys([b"\x1b[B"])
    sc = waitfor(t, "Connect to Server")
    pr = sc.find("Password:")
    check("the Server dialog draws a key mark beside its password",
          pr and "\u26bf" in sc.row(pr[0]), sc)
    t.keys([b"\x1bl"])
    sc = waitfor(t, "Choose a Login")
    check("Fill Sign-In offers the address's logins in the picker", sc.find("Logins for bank.example.com"), sc)
    t.keys([b"\r"])
    sc = waitfor(t, "pat.doe")
    ur, pr = sc.find("User:"), sc.find("Password:")
    check("and the one chosen fills User and Password, the password never shown",
          ur and "pat.doe" in sc.row(ur[0]) and pr and "*" * 9 in sc.row(pr[0]) and "*" * 10 not in sc.row(pr[0])
          and not sc.find("Choose a Login") and b"b4nk-p4ss" not in t.out, sc)
    open(SRV, "w").write("mail.example.com\n")
    t.keys([b"\x1b[B"])
    end = time.time() + 8 * SLOW
    while True:
        sc = look(t, 0.3)
        ur = sc.find("User:")
        if (ur and "pat.doe" not in sc.row(ur[0])) or time.time() > end:
            break
    pr = sc.find("Password:")
    m = pr and (pr[0], sc.row(pr[0]).find("\u26bf"))
    if m and m[1] >= 0:
        t.keys([press(*m), release(*m)])
    end = time.time() + 8 * SLOW
    while True:
        sc = look(t, 0.3)
        ur, pr = sc.find("User:"), sc.find("Password:")
        if (ur and "pat" in sc.row(ur[0])) or time.time() > end:
            break
    check("a click on the mark fills a site's one login without a picker",
          m and m[1] >= 0 and ur and "pat" in sc.row(ur[0]) and pr and "*" * 11 in sc.row(pr[0])
          and not sc.find("Choose a Login"), (m, sc))
finally:
    t.quit()

leak = [os.path.join(r, f) for r, _, fs in os.walk(D) for f in fs
        if any(s in open(os.path.join(r, f), "rb").read() for s in (b"s3cr", b"b4nk-p4ss", b"h0me-w1fi", PW.encode()))]
check("nothing decrypted, nor the password, was written anywhere", not leak, leak)

# --- two-factor, from the desktop's own box (Gitea #156) ---------------------
#
# The box cannot know the account has two-factor on until it tries, so the
# Code field is not there to begin with: hv leaves with status 4, and that
# number -- not its English -- is what grows the field. The password is kept
# for the second round, since the same grant is posted again with the code
# beside it.
srv2 = subprocess.Popen([sys.executable, BWSERVE, "--2fa", "0"],
                        stdout=subprocess.PIPE, text=True)
port2 = int(srv2.stdout.readline().split()[1])
D2 = tempfile.mkdtemp(prefix="hibr-vault2-")
ENV = hvenv(D2)
D = D2
try:
    t = session("tfa")
    try:
        t.keys([b"\r"])
        sc = waitfor(t, "Log In to a Vault")
        check("the login box has no Code field until a server asks for one",
              sc.find("Password:") and not sc.find("Code:"), sc)
        t.keys([("http://127.0.0.1:%d" % port2).encode(), b"\t", b"pat@example.com",
                b"\t", PW.encode(), b"\r"])
        sc = waitfor(t, "Code:")
        check("a server that wants two-factor grows the field, and says which code",
              sc.find("Code:") and sc.find("authenticator"), sc)
        t.keys([b"000000", b"\r"])
        sc = waitfor(t, "invalid")
        check("a wrong code is refused in the box, in the server's own words",
              sc.find("invalid"), sc)
        t.keys([b"123456", b"\r"])
        sc = waitfor(t, "unlocked until")
        check("the right code logs in, with the password never asked for twice",
              sc.find("Bank") and sc.find("Wifi"), sc)
        check("and neither the password nor the code reached the screen",
              PW not in t.text and "123456" not in t.text.replace("12345678", ""), "")
    finally:
        t.quit()
finally:
    srv2.kill()
shutil.rmtree(D2, True)
report(30)
