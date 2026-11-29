#!/usr/bin/env python3
"""Glyph sets reaching each display's Blit (Blit ADR 0245 phase 3, Gitea #658).

    python3 tests/glyphsets.py [path-to-hibr]

The catalogue places a person's own glyph set as five files under
$XDG_DATA_HOME/hibr/glyphs/<name>/, and nothing else hands it to Blit but
the display's own connection: hold's attaching client for each display of a
held desktop, or the console where nothing is between it and Blit. Driven
here against the refusing stand-in (frameserve.py), which checks an import
as Blit does -- seals, limits, the signature over the manifest, the
manifest's grammar, every part's hash, the release -- so a client that sent
the parts in the wrong order, or unsealed, fails here rather than at a real
Blit:

  - at attach: version 6, a rescan, the view a page at a time, then every
    set of the folder the view lacks imported, and the view read again and
    reported (`hold glyphs`);
  - on the desktop's rescan relayed (`hold glyphs sync`): an update
    imported, a set the folder no longer has removed;
  - Blit busy (409): held, and taken again when Blit says it changed;
  - a change Blit announces is read; a refusal is reported and never tried
    twice on one connection; an administrator's set is never removed;
  - a new attach reads the view afresh and imports nothing it has;
  - unheld, `console glyphs sync` does the same on the console's socket;
  - a Blit older than 0.3.141 refuses version 6, and the client says its
    hello again at 5: frames still go, and no GLYPHS line is ever sent.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen as sx
from screen import Term, check, report, load

if len(sys.argv) > 1:
    sx.HIBR = os.path.abspath(sys.argv[1])
D = tempfile.mkdtemp(prefix="hibr-glyphsets-")
HERE = os.path.dirname(os.path.abspath(__file__))
FRAMESRV = os.path.join(HERE, "frameserve.py")
DATA = os.path.join(D, "data")
GLD = os.path.join(DATA, "hibr", "glyphs")
SLOW = 4 if os.environ.get("ASAN_OPTIONS") else 1
KEY = b"frameserve-glyph-key"


def mkset(name, release, badsig=False, d=None):
    """A signed set in the folder, as the catalogue places one -- or, given
    d, in a catalogue's bundles: the manifest Blit's signing tool writes,
    signed with the stand-in's key."""
    d = d or os.path.join(GLD, name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    names = json.dumps({"release": release, "glyphs": {"a": {"code": "f000"}}}).encode()
    font = b"font of " + name.encode()
    lic = b"OFL-1.1"
    man = ("blit-glyph-set-signature 1\nset %s %s\nfont %s\nnames %s\nlicence %s\n"
           % (name, release, hashlib.sha256(font).hexdigest(),
              hashlib.sha256(names).hexdigest(),
              hashlib.sha256(lic).hexdigest())).encode()
    sig = hashlib.sha512(KEY + man).digest()
    if badsig:
        sig = bytes(64)
    for f, b in (("names", names), ("font", font), ("licence", lic),
                 ("glyphs.manifest", man), ("glyphs.sig", sig)):
        open(os.path.join(d, f), "wb").write(b)


CAT = os.path.join(D, "cat")
CATP = os.path.join(os.path.dirname(HERE), "programs", "catalogue.hibr")


def publish(*sets):
    """A copy of the catalogue on this machine (`--from`), holding each
    (name, release) as a glyphs entry: the names file its bundle and the
    other four its parts, as mkindex writes one."""
    shutil.rmtree(CAT, ignore_errors=True)
    ent = {}
    for nm, rel in sets:
        b = os.path.join(CAT, "bundles", "glyphs", nm)
        mkset(nm, rel, d=b)
        h = lambda f: hashlib.sha256(open(os.path.join(b, f), "rb").read()).hexdigest()
        ent["glyphs/" + nm] = {
            "title": nm.title(), "version": rel, "kind": "glyphs", "name": nm,
            "licence": "OFL-1.1", "bundle": "bundles/glyphs/%s/names" % nm,
            "sha256": h("names"),
            "parts": [{"kind": "glyphs", "as": f, "path": "bundles/glyphs/%s/%s" % (nm, f),
                       "sha256": h(f)} for f in ("glyphs.manifest", "glyphs.sig",
                                                 "font", "licence")]}
    open(os.path.join(CAT, "index.json"), "w").write(json.dumps({"entries": ent}))


def catalogue(*args):
    env = dict(os.environ, TMPDIR=D, HOME=D, XDG_DATA_HOME=DATA,
               XDG_CONFIG_HOME=os.path.join(D, "cfg"),
               XDG_CACHE_HOME=os.path.join(D, "cache"))
    env.pop("HIBR_HOLD", None)
    r = subprocess.run([sx.HIBR, CATP] + list(args), env=env, capture_output=True,
                       text=True, timeout=60 * SLOW)
    return r.returncode, r.stdout + r.stderr


def drop(name):
    shutil.rmtree(os.path.join(GLD, name), ignore_errors=True)


SRV = [0]


def fdsrv(*mode):
    SRV[0] += 1
    nm = "hibr-glyphsets-%d-%d" % (os.getpid(), SRV[0])
    lg = os.path.join(D, "fs%d.log" % SRV[0])
    open(lg, "w").close()
    p = subprocess.Popen([sys.executable, FRAMESRV, nm, "tok", lg] + list(mode))
    for _ in range(100):
        if "listening" in open(lg).read():
            break
        time.sleep(0.05)
    return p, lg, {"BLIT_FRAME_SOCKET": "@" + nm, "BLIT_FRAME_TOKEN": "tok"}


def log(lg):
    return [json.loads(l) for l in open(lg) if l.strip()]


def gl(lg, **kw):
    return [x for x in log(lg) if x["kind"] == "glyphs" and
            all(x.get(a) == b for a, b in kw.items())]


def wait(f, secs=10):
    end = time.time() + secs * SLOW
    while time.time() < end:
        v = f()
        if v:
            return v
        time.sleep(0.1)
    return f()


def hibr(cmd):
    env = dict(os.environ, TMPDIR=D, HOME=D, XDG_DATA_HOME=DATA)
    r = subprocess.run([sx.HIBR, "-c", cmd], env=env, capture_output=True,
                       text=True, timeout=30 * SLOW)
    return r.returncode, r.stdout


def report_of(nm):
    st, out = hibr("need hold; hold glyphs %s" % nm)
    return out if st == 0 else None


NAMED = [0]


def held():
    """A session holding a program that only waits, for a display to attach
    to."""
    NAMED[0] += 1
    nm = "g%d" % NAMED[0]
    prog = os.path.join(D, "prog.hibr")
    open(prog, "w").write("while :; do sleep 1; done\n")
    hibr('need hold; hold new -d %s "$HIBR" %s' % (nm, prog))
    return nm


def kill(nm):
    hibr("need hold; hold kill %s" % nm)


def attach(nm, env, dname="one"):
    script = os.path.join(D, "at%s%s.hibr" % (nm, dname))
    open(script, "w").write(load("hold") + "hold attach -m -n %s %s 0 0\n" % (dname, nm))
    return Term(script, rows=24, cols=60, settle=0.5,
                env=dict({"TMPDIR": D, "HOME": D, "XDG_DATA_HOME": DATA}, **env))


def line(rep, sid):
    for l in (rep or "").splitlines():
        w = l.split()
        if len(w) >= 2 and w[1] == sid:
            return w
    return None


# ---- held: attach --------------------------------------------------------
publish(("icons", "1.0"), ("arrows", "2.0"))
rc, out = catalogue("install", "--from", CAT, "glyphs/icons", "glyphs/arrows")
mode = lambda f: oct(os.stat(f).st_mode & 0o777)
ic = os.path.join(GLD, "icons")
check("the catalogue places a glyph set as one folder of its five files, "
      "every folder 0755 and every file 0644, with nothing left beside it",
      rc == 0 and sorted(os.listdir(ic)) == ["font", "glyphs.manifest", "glyphs.sig",
                                             "licence", "names"]
      and mode(ic) == "0o755" and mode(GLD) == "0o755"
      and {mode(os.path.join(ic, f)) for f in os.listdir(ic)} == {"0o644"}
      and sorted(os.listdir(GLD)) == ["arrows", "icons"], (rc, out))
p, lg, env = fdsrv("pagemax=2")
open(lg + ".sys", "w").write("sysset 3.0\n")
nm = held()
t = attach(nm, env)
imp = wait(lambda: len(gl(lg, verb="import", http=201)) >= 2 and
           report_of(nm) and line(report_of(nm), "x-arrows") and report_of(nm))
L = log(lg)
hello = [x for x in L if x["kind"] == "hello"]
g = [x for x in L if x["kind"] == "glyphs"]
check("a display's client says its hello at version 6 where Blit takes it",
      hello and hello[0]["version"] == 6, hello)
check("and asks Blit to read its system sources first, then the view a page at a time",
      g and g[0]["verb"] == "rescan" and
      [x["set"] for x in g if x["verb"] == "sets"][:2] == ["limit=128", "after=nerd-fa"],
      g[:8])
check("every set of the person's folder the view lacks is imported: five sealed "
      "parts in Blit's order, its signature, manifest and hashes all taken",
      sorted(x["set"] for x in gl(lg, verb="import", http=201)) == ["x-arrows", "x-icons"]
      and not gl(lg, verb="import", http=400) and not gl(lg, verb="import", http=422),
      g)
rep = report_of(nm)
check("the display reports what its Blit holds, read again after the imports, "
      "named per display: shipped, the system's and the person's own",
      line(rep, "x-icons") and line(rep, "x-icons")[0] == "one" and
      line(rep, "x-icons")[3:] == ["user", "frame", "loaded", "1.0"] and
      line(rep, "x-sysset")[3:] == ["system", "dir", "loaded", "3.0"] and
      line(rep, "blit")[3] == "shipped", rep)

rc1, o1 = catalogue("info", "--from", CAT, "glyphs/icons")
rc2, o2 = catalogue("list", "--from", CAT)
check("the catalogue names a glyph set and the folder each part lands in",
      rc1 == 0 and "kind      glyphs" in o1 and "glyphs/icons/glyphs.manifest" in o1
      and "glyphs/icons/licence" in o1 and rc2 == 0 and
      any(l.split()[:2] == ["glyphs", "icons"] for l in o2.splitlines()), (o1, o2))

# ---- the desktop's rescan relayed: an update and a removal ---------------
publish(("icons", "1.1"), ("arrows", "2.0"))
rc1, o1 = catalogue("update", "--from", CAT, "glyphs/icons")
rc2, o2 = catalogue("remove", "glyphs/arrows")
check("the catalogue updates a set in place and removes one with its folder",
      rc1 == 0 and rc2 == 0 and sorted(os.listdir(GLD)) == ["icons"] and
      "set icons 1.1" in open(os.path.join(ic, "glyphs.manifest")).read(), (o1, o2))
n0 = len(L)
st, _ = hibr("need hold; hold glyphs sync %s" % nm)
wait(lambda: [x for x in log(lg)[n0:] if x["kind"] == "glyphs" and
              x["verb"] == "remove" and x.get("http") == 200] and
     line(report_of(nm), "x-icons") and line(report_of(nm), "x-icons")[6] == "1.1")
g = [x for x in log(lg)[n0:] if x["kind"] == "glyphs"]
check("hold glyphs sync reaches every display: a rescan, then the release the "
      "folder has now imported over the old",
      st == 0 and g and g[0]["verb"] == "rescan" and
      [x for x in g if x["verb"] == "import" and x["set"] == "x-icons" and x["http"] == 201],
      g)
rep = report_of(nm)
check("and a set the folder no longer has is taken off that Blit",
      [x for x in g if x["verb"] == "remove" and x["set"] == "x-arrows" and x["http"] == 200]
      and line(rep, "x-arrows") is None and line(rep, "x-icons")[6] == "1.1", (g, rep))

# ---- Blit busy -------------------------------------------------------------
open(lg + ".busy", "w").close()
wait(lambda: gl(lg, verb="busy", on=True), 3)
mkset("later", "1.0")
n0 = len(log(lg))
hibr("need hold; hold glyphs sync %s" % nm)
busy = wait(lambda: [x for x in log(lg)[n0:] if x.get("http") == 409])
check("Blit busy with another import answers 409, and the client holds rather "
      "than counting the set as refused",
      busy and not [x for x in log(lg)[n0:] if x.get("verb") == "import" and
                    x.get("http") == 201], log(lg)[n0:])
os.unlink(lg + ".busy")
ok = wait(lambda: [x for x in log(lg)[n0:] if x.get("verb") == "import" and
                   x.get("set") == "x-later" and x.get("http") == 201])
check("and imports it once Blit says it has changed", ok, log(lg)[n0:])

# ---- refusals: reported, and never tried twice on one connection ----------
mkset("forged", "1.0", badsig=True)
open(lg + ".http", "w").write("admin 4.0\n")
mkset("admin", "4.0-mine")
wait(lambda: gl(lg, verb="import", set="x-forged") and gl(lg, verb="import", set="x-admin"))
rep = wait(lambda: line(report_of(nm), "x-forged") and report_of(nm))
check("a change Blit announces is read: an administrator's set for this uid is "
      "seen, and the person's own of that id refused 403 and reported",
      gl(lg, verb="import", set="x-admin", http=403) and
      any(l.split()[1:2] == ["x-admin"] and "http loaded 4.0" in l
          for l in (rep or "").splitlines()) and
      any(l.split()[1:2] == ["x-admin"] and "failed glyph_scope:403" in l
          for l in (rep or "").splitlines()), rep)
check("a forged set is refused by its signature and reported, with the reason",
      gl(lg, verb="import", set="x-forged", http=422, code="glyph_signature_invalid") and
      any(l.split()[1:2] == ["x-forged"] and "glyph_signature_invalid:422" in l
          for l in (rep or "").splitlines()), rep)
n0 = len(log(lg))
hibr("need hold; hold glyphs sync %s" % nm)
wait(lambda: len([x for x in log(lg)[n0:] if x.get("verb") == "sets"]) >= 2)
time.sleep(0.5 * SLOW)
again = [x for x in log(lg)[n0:] if x.get("verb") in ("import", "remove")]
check("neither is tried again on the same connection, and the administrator's "
      "set is never removed", not again and
      not gl(lg, verb="remove", set="x-admin"), again)

# ---- Blit busy, and nothing said when it is free: the client's own clock ---
open(lg + ".qbusy", "w").close()
mkset("quiet", "1.0")
n0 = len(log(lg))
hibr("need hold; hold glyphs sync %s" % nm)
qb = wait(lambda: [x for x in log(lg)[n0:] if x.get("set") == "x-quiet" and x.get("http") == 409])
os.unlink(lg + ".qbusy")
ok = wait(lambda: [x for x in log(lg)[n0:] if x.get("set") == "x-quiet" and x.get("http") == 201], 15)
check("a 409 no change follows is tried again on the client's own clock",
      qb and ok, log(lg)[n0:])

# ---- one set in and out twice on one connection ----------------------------
publish(("cyc", "1.0"))
n0 = len(log(lg))
for i in range(2):
    catalogue("install", "--from", CAT, "glyphs/cyc")
    hibr("need hold; hold glyphs sync %s" % nm)
    wait(lambda: len([x for x in log(lg)[n0:] if x.get("verb") == "import" and
                      x.get("set") == "x-cyc" and x.get("http") == 201]) > i)
    catalogue("remove", "glyphs/cyc")
    hibr("need hold; hold glyphs sync %s" % nm)
    wait(lambda: len([x for x in log(lg)[n0:] if x.get("verb") == "remove" and
                      x.get("set") == "x-cyc" and x.get("http") == 200]) > i)
cyc = [x["verb"] for x in log(lg)[n0:] if x.get("set") == "x-cyc"]
check("a set installed, removed and installed again reaches Blit each time on "
      "one connection", cyc == ["import", "remove", "import", "remove"], cyc)

# ---- a folder that cannot be read is not a folder with nothing in it --------
os.chmod(GLD, 0)
n0 = len(log(lg))
hibr("need hold; hold glyphs sync %s" % nm)
wait(lambda: len([x for x in log(lg)[n0:] if x.get("verb") == "sets"]) >= 1)
time.sleep(1.0 * SLOW)
os.chmod(GLD, 0o755)
gone = [x for x in log(lg)[n0:] if x.get("verb") == "remove"]
check("a person's folder that cannot be read takes nothing off Blit",
      not gone and line(report_of(nm), "x-icons"), gone)

# ---- a new attach reads afresh ----------------------------------------------
t.quit(None, 0.5)
drop("forged")
drop("admin")
n0 = len(log(lg))
t = attach(nm, env, "two")
wait(lambda: [x for x in log(lg)[n0:] if x.get("verb") == "sets"])
time.sleep(1.0 * SLOW)
g = [x for x in log(lg)[n0:] if x["kind"] == "glyphs"]
check("a new attach reads the view afresh and imports nothing its Blit already has",
      [x for x in g if x["verb"] == "sets"] and
      not [x for x in g if x["verb"] in ("import", "remove")], g)
t.quit(None, 0.5)
kill(nm)
p.terminate()
p.wait()

# ---- a renewed display: hold upgrade ----------------------------------------
p, lg, env = fdsrv()
nm = held()
script = os.path.join(D, "renew.hibr")
open(script, "w").write("need hold\n. %s\ndt_holdgo -m -n one %s 0 0\nsleep 30\n"
                        % (sx.tree("programs/desktop/wm/hold.hibr"), nm))
t = Term(script, rows=24, cols=60, settle=0.5,
         env=dict({"TMPDIR": D, "HOME": D, "XDG_DATA_HOME": DATA}, **env))
wait(lambda: report_of(nm))
imp0 = len(gl(lg, verb="import"))
hibr("need hold; hold upgrade %s" % nm)
ok = wait(lambda: len([x for x in log(lg) if x["kind"] == "hello"]) >= 2 and
          len(gl(lg, verb="rescan")) >= 2 and len(gl(lg, verb="sets")) >= 2, 20)
hel = [x for x in log(lg) if x["kind"] == "hello"]
check("a display renewed by hold upgrade says its hello at 6 again and reads "
      "its Blit's sets afresh, importing nothing it has",
      ok and all(x["version"] == 6 for x in hel) and imp0 and
      len(gl(lg, verb="import")) == imp0, (hel, imp0, log(lg)))
t.quit(None, 0.5)
kill(nm)
p.terminate()
p.wait()

# ---- unheld: the console on its own socket ----------------------------------
mkset("solo", "1.0")
p, lg, env = fdsrv()
open(lg + ".qbusy", "w").close()
out = os.path.join(D, "solo.out")
script = os.path.join(D, "solo.hibr")
open(script, "w").write(
    load("console") + "console open\n"
    "console glyphs sync; echo \"sync $?\" >> %s\n" % out
    + "i=0\nwhile [ $i -lt %d ]; do r := console glyphs; " % (200 * SLOW)
    + "case $r in *x-solo*loaded*) break ;; esac; console key 100 > /dev/null; "
    "i=$((i + 1)); done\n"
    "printf '%s\\n' \"$r\" >> " + out + "\n"
    "console close\n")
t = Term(script, rows=24, cols=60, env=dict({"XDG_DATA_HOME": DATA, "HOME": D}, **env))
qb = wait(lambda: gl(lg, verb="import", set="x-solo", http=409))
os.unlink(lg + ".qbusy")
wait(lambda: os.path.exists(out) and "x-solo" in open(out).read(), 20)
t.quit(None, 0.3)
txt = open(out).read() if os.path.exists(out) else ""
check("unheld, a 409 no change follows is tried again on the console's own clock",
      qb and gl(lg, verb="import", set="x-solo", http=201), log(lg))
check("unheld, console glyphs sync brings the console's own Blit up to date",
      "sync 0" in txt and gl(lg, verb="import", set="x-solo", http=201), txt)
check("and console glyphs is what that Blit holds, a set a line",
      any(l.split()[:1] == ["x-solo"] and l.split()[2:5] == ["user", "frame", "loaded"]
          for l in txt.splitlines()), txt)
p.terminate()
p.wait()

# ---- a Blit older than 0.3.141 ----------------------------------------------
p, lg, env = fdsrv("v5")
nm = held()
t = attach(nm, env)
ok = wait(lambda: [x for x in log(lg) if x["kind"] == "hello"])
time.sleep(1.0 * SLOW)
st, fdl = hibr("need hold; hold descriptors %s" % nm)
L = log(lg)
check("a Blit that refuses version 6 is said hello to again at 5, and still "
      "takes frames", [x for x in L if x.get("why") == "hello-version" and x.get("version") == 6]
      and {"kind": "hello", "version": 5} in L and "yes" in fdl, (L, fdl))
check("and is never sent a GLYPHS line", not [x for x in L if x["kind"] == "glyphs"], L)
t.quit(None, 0.5)
kill(nm)
p.terminate()
p.wait()

p, lg, env = fdsrv("v5")
open(out, "w").close()
open(script, "w").write(load("console") + "console open\n"
                        "console glyphs sync; echo \"sync $?\" >> %s\nconsole close\n" % out)
t = Term(script, rows=24, cols=60, env=dict({"XDG_DATA_HOME": DATA, "HOME": D}, **env))
wait(lambda: "sync" in open(out).read())
t.quit(None, 0.3)
check("unheld on such a Blit, console glyphs sync says no",
      "sync 1" in open(out).read() and not gl(lg), open(out).read())
p.terminate()
p.wait()

shutil.rmtree(D, ignore_errors=True)
report(26)
