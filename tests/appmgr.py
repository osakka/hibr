#!/usr/bin/env python3
"""The catalogue: programs/catalogue.hibr, against a stand-in index.

    python3 tests/appmgr.py [path-to-hibr]

ADR 0041 is the manager's specification, and this suite is the half of it
that can be checked without a desktop: fetching an index, verifying a
bundle, placing an app where a scan already looks, and refusing what must
be refused.

The server is `tests/davserve.py --auth none`, which already serves a
folder of files over plain HTTP with its port on stdout -- a fifth stand-in
server was not needed. Everything the index describes is built here with
Python's own `tarfile` and `hashlib`, so our writer is never on both sides
of a check.

What is refused, each with a bundle made to do it:

  - a `sha256` that does not match what arrived;
  - a member whose path is absolute, or climbs out with `..`;
  - a bundle carrying a `.so`, refused with that word;
  - an index entry naming a kind that is not one of the ten.

And what must keep working: a single `.hibr` file is its own bundle, which
is most apps; a multi-file bundle puts the app at `<kind>/NAME.hibr` and its
resources under `<kind>/NAME/`, because `dt_apps` would otherwise give it a
submenu of its own; and a file of the person's own in the *config* folder
still shadows a fetched app of the same name.
"""
import hashlib
import json
import re
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen as sx
from screen import check, report, tree

if len(sys.argv) > 1:
    sx.HIBR = os.path.abspath(sys.argv[1])

D = tempfile.mkdtemp(prefix="hibr-appmgr-")
WWW = os.path.join(D, "www")
HOME = os.path.join(D, "home")
os.makedirs(WWW)
os.makedirs(HOME)
APPS = tree("programs/catalogue.hibr")

# This machine as the catalogue spells it, and the shell's own module ABI
# -- both read from the shell under test rather than written down, since
# a number here would go stale the first time either moved.
ARCH = subprocess.run([sx.HIBR, "-c",
                       'u := uname -sm; u=${u,,}; echo "${u% *}-${u#* }"'],
                      capture_output=True, text=True).stdout.strip()
ABI = subprocess.run([sx.HIBR, "-c", 'echo "$HIBR_ABI"'],
                     capture_output=True, text=True).stdout.strip()


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def put(name, data):
    """A file in the served folder; its sha256 back."""
    p = os.path.join(WWW, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())
    return sha(p)


def tar(name, members):
    """A .tar.gz in the served folder from {path: bytes}; its sha256 back.

    Paths are written exactly as given, so a hostile one -- absolute, or
    climbing with `..` -- is really in the tarball rather than described."""
    p = os.path.join(WWW, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with tarfile.open(p, "w:gz") as t:
        for path, body in members.items():
            info = tarfile.TarInfo(path)
            info.size = len(body)
            t.addfile(info, __import__("io").BytesIO(body))
    return sha(p)


APP = (b"# demo -- a one-file app, for the manager's own suite.\n"
       b"command -v dt_app > /dev/null && dt_app demo \"Demo\" 8 30 once \"D\"\n"
       b"fn demo_draw(id, h, w, row, col) { console put -p \"w$id\" 1 2 hello; }\n")
APP2 = APP.replace(b"hello", b"hello again")

h_one = put("bundles/demo.hibr", APP)
h_one2 = put("bundles/demo-2.hibr", APP2)
h_multi = tar("bundles/multi.tar.gz", {
    "app.json": json.dumps({"app": "multi.hibr", "kind": "apps"}).encode(),
    "multi.hibr": APP.replace(b"demo", b"multi"),
    "art/logo.txt": b"a resource\n",
})
# An app that brings a Control Panel pane of its own, which is what eight of
# the twenty-one real ones do (Gitea #217): the pane is a file in another of
# the desktop's scan roots, so it cannot be a resource under the app's own.
PANE = (b"#!/usr/bin/env hibr\n#\n# paneof -- the Control Panel pane for it.\n"
        b"command -v cp_pane > /dev/null && cp_pane paneof \"Pane\" \"P\" app\n")
h_parts = tar("bundles/parts.tar.gz", {
    "app.json": json.dumps({"app": "parts.hibr", "kind": "apps", "parts": [
        {"file": "paneof.hibr", "kind": "control-panel", "name": "paneof"}]}).encode(),
    "parts.hibr": APP.replace(b"demo", b"parts"),
    "paneof.hibr": PANE,
})
# A second app bringing the *same* pane -- one pane serves Calendar and
# Contacts both, so removing one of the two must leave the other's alone.
h_parts2 = tar("bundles/parts2.tar.gz", {
    "app.json": json.dumps({"app": "parts2.hibr", "kind": "apps", "parts": [
        {"file": "paneof.hibr", "kind": "control-panel", "name": "paneof"}]}).encode(),
    "parts2.hibr": APP.replace(b"demo", b"parts2"),
    "paneof.hibr": PANE,
})
h_badpart = tar("bundles/badpart.tar.gz", {
    "app.json": json.dumps({"app": "badpart.hibr", "kind": "apps", "parts": [
        {"file": "paneof.hibr", "kind": "etc", "name": "paneof"}]}).encode(),
    "badpart.hibr": APP.replace(b"demo", b"badpart"),
    "paneof.hibr": PANE,
})
h_climbpart = tar("bundles/climbpart.tar.gz", {
    "app.json": json.dumps({"app": "climbpart.hibr", "kind": "apps", "parts": [
        {"file": "paneof.hibr", "kind": "control-panel", "name": "../../escaped"}]}).encode(),
    "climbpart.hibr": APP.replace(b"demo", b"climbpart"),
    "paneof.hibr": PANE,
})
h_nopart = tar("bundles/nopart.tar.gz", {
    "app.json": json.dumps({"app": "nopart.hibr", "kind": "apps", "parts": [
        {"file": "missing.hibr", "kind": "control-panel", "name": "paneof"}]}).encode(),
    "nopart.hibr": APP.replace(b"demo", b"nopart"),
})
# The three kinds that are data rather than scripts (Gitea #224). A theme
# is JSON, and one with a picture is **two files that land beside each
# other** -- `cp_themeread`'s own `image` reads it from the themes folder --
# which is why a part names a filename now rather than a name with .hibr
# appended.
THEME = json.dumps({"title": "Under Test", "about": "a theme the suite made",
                    "colours": "midnight"}).encode()
SCHEME = json.dumps({"title": "Under Test", "about": "a scheme the suite made",
                     "wall": "#101010", "dot": "#202020", "bar": "#151515",
                     "active": "#63b3ed", "idle": "#4a5568", "face": "#101820",
                     "ink": "#cbd5e0"}).encode()
h_theme = put("bundles/plain.json", THEME)
h_scheme = put("bundles/scheme.json", SCHEME)
h_picture = tar("bundles/picture.tar.gz", {
    "app.json": json.dumps({"app": "picture.json", "kind": "themes", "parts": [
        {"file": "shot.png", "kind": "themes", "as": "picture.png"}]}).encode(),
    "picture.json": json.dumps({"title": "With A Picture", "about": "and its own image",
                                "colours": "midnight", "image": "picture.png"}).encode(),
    "shot.png": b"\x89PNG\r\n\x1a\nnot really a png, and nothing here decodes it\n",
})
h_climb = tar("bundles/climb.tar.gz", {"../escaped.hibr": APP})
h_abs = tar("bundles/abs.tar.gz", {"/etc/hibr-escaped.hibr": APP})
h_so = tar("bundles/mod.tar.gz", {"mod.hibr": APP, "evil.so": b"\x7fELF fake\n"})

INDEX = {"apps": {
    "demo": {"title": "Demo", "version": "1.0", "about": "a one-file app",
             "author": "the suite", "licence": "MIT", "kind": "apps",
             "bundle": "bundles/demo.hibr", "sha256": h_one},
    "multi": {"title": "Multi", "version": "1.0", "about": "an app with a resource",
              "kind": "apps", "bundle": "bundles/multi.tar.gz", "sha256": h_multi},
    "bad": {"title": "Bad Hash", "version": "1.0", "kind": "apps",
            "bundle": "bundles/demo.hibr", "sha256": "0" * 64},
    "climb": {"title": "Climber", "version": "1.0", "kind": "apps",
              "bundle": "bundles/climb.tar.gz", "sha256": h_climb},
    "abs": {"title": "Absolute", "version": "1.0", "kind": "apps",
            "bundle": "bundles/abs.tar.gz", "sha256": h_abs},
    "mod": {"title": "Module", "version": "1.0", "kind": "apps",
            "bundle": "bundles/mod.tar.gz", "sha256": h_so},
    "wrongkind": {"title": "Wrong Kind", "version": "1.0", "kind": "etc",
                  "bundle": "bundles/demo.hibr", "sha256": h_one},
    "parts": {"title": "Parts", "version": "1.0", "kind": "apps",
              "about": "an app with a pane of its own",
              "bundle": "bundles/parts.tar.gz", "sha256": h_parts},
    "parts2": {"title": "Parts Two", "version": "1.0", "kind": "apps",
               "bundle": "bundles/parts2.tar.gz", "sha256": h_parts2},
    "badpart": {"title": "Bad Part", "version": "1.0", "kind": "apps",
                "bundle": "bundles/badpart.tar.gz", "sha256": h_badpart},
    "climbpart": {"title": "Climbing Part", "version": "1.0", "kind": "apps",
                  "bundle": "bundles/climbpart.tar.gz", "sha256": h_climbpart},
    "nopart": {"title": "Missing Part", "version": "1.0", "kind": "apps",
               "bundle": "bundles/nopart.tar.gz", "sha256": h_nopart},
    # What an entry says it needs, which nothing read until 0.99.183.
    "needsmod": {"title": "Needs A Module", "version": "1.0", "kind": "apps",
                 "modules": "nosuchmodule", "bundle": "bundles/demo.hibr",
                 "sha256": h_one},
    "needsabi": {"title": "Needs An ABI", "version": "1.0", "kind": "apps",
                 "abi": "999", "bundle": "bundles/demo.hibr", "sha256": h_one},
    "needshibr": {"title": "Needs A Newer hibr", "version": "1.0", "kind": "apps",
                  "hibr": "99.0", "bundle": "bundles/demo.hibr", "sha256": h_one},
    "plain": {"title": "Plain Theme", "version": "1.0", "kind": "themes",
              "about": "a theme, which is JSON and not a script",
              "bundle": "bundles/plain.json", "sha256": h_theme},
    # A command: a script with no window, filed where the desktop does not look.
    "mycmd": {"title": "A Command", "version": "1.0", "kind": "cli",
              "about": "run from a prompt or a service, never from a menu",
              "bundle": "bundles/demo.hibr", "sha256": h_one},
    "scheme": {"title": "A Scheme", "version": "1.0", "kind": "colours",
               "bundle": "bundles/scheme.json", "sha256": h_scheme},
    "picture": {"title": "With A Picture", "version": "1.0", "kind": "themes",
                "bundle": "bundles/picture.tar.gz", "sha256": h_picture},
    # A .json offered as an application: the extension is the kind's, so
    # this would land where nothing looks.
    "crossed": {"title": "Crossed", "version": "1.0", "kind": "apps",
                "bundle": "bundles/plain.json", "sha256": h_theme},
    "needsok": {"title": "Needs What Is Here", "version": "1.0", "kind": "apps",
                "modules": "db, archive", "abi": None, "bundle": "bundles/demo.hibr",
                "sha256": h_one},
}}
del INDEX["apps"]["needsok"]["abi"]
put("index.json", json.dumps(INDEX, indent=1))

srv = subprocess.Popen(
    [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "davserve.py"), "--root", WWW, "--auth", "none"],
    stdout=subprocess.PIPE, text=True)
PORT = int(srv.stdout.readline().split()[1])
URL = "http://127.0.0.1:%d/index.json" % PORT

CONF = os.path.join(HOME, "config")
DATA = os.path.join(HOME, "data")
CACHE = os.path.join(HOME, "cache")
TMP = os.path.join(HOME, "tmp")


def apps(*args, env=None):
    """Run the manager with a config, data and cache folder of its own."""
    # And a TMPDIR of its own, which is not tidiness: `apps remove` asks a
    # running desktop whether any of its windows belong to the app
    # (cat_windows -> `desktop ctl windows`), and that client finds its
    # socket at $TMPDIR/hibr-ctl-$UID/<session>.ctl -- defaulting to the
    # session named in HIBR_HOLD, or to one called `desktop`. So a suite run
    # from a shell inside a held desktop, which is how this machine is used,
    # reached *that* desktop; and when its control socket was listening but
    # no longer accepting, the connect blocked with nothing to time it out
    # and the suite died on its own 120-second limit, in a check about
    # removing an app. Same shape as screen.py stripping HIBR_HOLD, for the
    # same reason: a suite must not depend on, or wait for, whatever desktop
    # the machine happens to be running. Gitea #180 is the other half -- a
    # control client that can block for ever.
    os.makedirs(TMP, exist_ok=True)
    e = dict(os.environ, XDG_CONFIG_HOME=CONF, XDG_DATA_HOME=DATA,
             XDG_CACHE_HOME=CACHE, HIBR_APPS_URL=URL,
             HIBR_MODPATH=tree("build/mods"), TMPDIR=TMP)
    e.pop("HIBR_HOLD", None)
    e.update(env or {})
    r = subprocess.run([sx.HIBR, APPS] + list(args), capture_output=True,
                       text=True, env=e, timeout=120)
    return r.returncode, r.stdout, r.stderr


def pkfake(home, name, helper):
    """A folder holding a pkaction that names `helper` as org.hibr.catalogue's
    program (or nothing), a pkexec that only prints what it was asked to run,
    and the helper itself as an empty executable."""
    d = os.path.join(home, name)
    os.makedirs(d, exist_ok=True)
    say = ""
    if helper:
        say = "echo '  annotation:   org.freedesktop.policykit.exec.path -> %s'" % helper
        open(helper, "w").write("#!/bin/sh\nexit 1\n")
        os.chmod(helper, 0o755)
    for prog, body in (("pkaction", say or "exit 1"),
                       ("pkexec", 'echo "pkexec $*"')):
        f = os.path.join(d, prog)
        open(f, "w").write("#!/bin/sh\n%s\n" % body)
        os.chmod(f, 0o755)
    return d


def lsrows(out, id):
    """Every row of a `list` or `installed` listing that is this id.

    The kind and the name have been columns of their own since
    0.99.219: `colours/dracula` in one cell is two facts jammed
    together, the same mistake the version and the scope were making
    in the cell beside it. So a listing no longer holds an id as a
    string anywhere, and eight checks here were matching one. Every
    *message* the manager prints still names the id -- `removed
    apps/demo`, `a part of apps/parts` -- which is why only the
    listings wanted this.
    """
    kind, _, name = id.partition("/")
    return [l for l in out.splitlines() if l.split()[:2] == [kind, name]]


def appsx(*runs, env=None):
    """Several managers at once, into one scope. Two that overlap used to
    lose one of them: each read the whole state at its start and wrote the
    whole state back at its end, so whichever finished last erased the
    other's entry while leaving its files on disk (Gitea #242)."""
    os.makedirs(TMP, exist_ok=True)
    e = dict(os.environ, XDG_CONFIG_HOME=CONF, XDG_DATA_HOME=DATA,
             XDG_CACHE_HOME=CACHE, HIBR_APPS_URL=URL,
             HIBR_MODPATH=tree("build/mods"), TMPDIR=TMP)
    e.pop("HIBR_HOLD", None)
    e.update(env or {})
    ps = [subprocess.Popen([sx.HIBR, APPS] + list(a), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True, env=e)
          for a in runs]
    return [(p.wait(timeout=120), ) + p.communicate() for p in ps]


try:
    rc, out, err = apps("list")
    check("list says what the index offers, with each one's version",
          rc == 0 and "demo" in out and "Demo" in out and "1.0" in out
          and "multi" in out, out + err)
    rc, out, err = apps("list", "resource")
    check("and a word narrows it to what matches",
          rc == 0 and "multi" in out and "demo " not in out, out + err)
    rc, out, err = apps("info", "demo")
    check("info says the version, the licence and where the index came from",
          rc == 0 and "1.0" in out and "MIT" in out and URL in out, out + err)
    # Since 0.99.191 that paragraph says which of the two it is, and the
    # `signed` line above it says why: this catalogue has no signature
    # beside it, so nothing says who wrote the app (ADR 0044).
    check("and says outright that nothing identifies the author",
          "signed    no" in out and "not signed" in out
          and "reading the file, which you can" in out, out)
    rc, out, err = apps("info", "nosuch")
    check("info on something the index has never heard of says so",
          rc != 0 and "no such app" in err, (rc, err))

    rc, out, err = apps("installed")
    check("nothing is installed to begin with",
          rc == 0 and "nothing installed" in out, out + err)

    # A single .hibr file is its own bundle, which is most apps.
    rc, out, err = apps("install", "demo")
    one = os.path.join(DATA, "hibr", "apps", "demo.hibr")
    check("installing a one-file app puts it where dt_apps will find it",
          rc == 0 and os.path.exists(one)
          and open(one, "rb").read() == APP, (rc, out, err))
    # The scope rather than the kind: the kind column was dropped once
    # the scope arrived, because the id already begins with it and a row
    # read `savers/pipes 1.0 savers shipped came with hibr` -- the kind
    # twice and the scope twice. `"apps" in out` passed off the id all
    # along, so it was checking the thing it names by accident.
    rc, out, err = apps("installed")
    row = lsrows(out, "apps/demo")
    check("and installed says so, with its version and scope",
          rc == 0 and len(row) == 1 and "1.0" in row[0]
          and row[0].rstrip().endswith("user"), out + err)
    # `user`, not `installed`: one word for one state across both verbs.
    # They said `installed` here and `user` there, which is half of what
    # made two views of one state read as two different programs.
    rc, out, err = apps("list")
    row = lsrows(out, "apps/demo")
    check("and list marks it as yours rather than offering it again",
          rc == 0 and len(row) == 1 and row[0].rstrip().endswith("user"),
          out)

    # A bundle of several files: the app at <kind>/NAME.hibr and the rest
    # under <kind>/NAME/, so dt_apps does not give it a submenu of its own.
    rc, out, err = apps("install", "multi")
    mapp = os.path.join(DATA, "hibr", "apps", "multi.hibr")
    mres = os.path.join(DATA, "hibr", "apps", "multi", "art", "logo.txt")
    check("a bundle of several files puts the app beside the others and its "
          "resources in a folder of its own",
          rc == 0 and os.path.exists(mapp) and os.path.exists(mres)
          and open(mres).read() == "a resource\n", (rc, out, err))
    check("and app.json is not left behind as a file of the app's",
          not os.path.exists(os.path.join(DATA, "hibr", "apps", "multi", "app.json")),
          os.listdir(os.path.join(DATA, "hibr", "apps", "multi")))

    # What must be refused. Each of these is a bundle built to do it.
    rc, out, err = apps("install", "bad")
    check("a bundle whose sha256 is not what the index says is refused, both "
          "hashes named",
          rc != 0 and "not what the index describes" in err
          and h_one in err and "0" * 64 in err, (rc, err))
    check("and nothing of it is left installed",
          not os.path.exists(os.path.join(DATA, "hibr", "apps", "bad.hibr")),
          os.listdir(os.path.join(DATA, "hibr", "apps")))
    rc, out, err = apps("install", "climb")
    check("a member climbing out with .. is refused, naming the path",
          rc != 0 and "outside its own folder" in err and ".." in err,
          (rc, err))
    check("and it wrote nothing outside the apps folder",
          not os.path.exists(os.path.join(DATA, "hibr", "escaped.hibr")),
          os.listdir(os.path.join(DATA, "hibr")))
    # An absolute member is *neutralised* rather than refused, and it is the
    # archive module that does it: `/etc/hibr-escaped.hibr` is presented as
    # a folder `etc` holding the file, the leading slash gone, so the path
    # the manager ever sees is an ordinary relative one. This bundle holds
    # that one file and nothing else, so it is also the only `.hibr` in it
    # and becomes the app -- landing as `apps/abs.hibr`, which is where an
    # app goes. Checked as what actually happens rather than as what was
    # expected: the property that matters is that nothing was written
    # outside the apps folder, and that is the check below.
    rc, out, err = apps("install", "abs")
    check("an absolute member path lands inside the apps folder, not at the "
          "path it asked for",
          rc == 0 and os.path.exists(
              os.path.join(DATA, "hibr", "apps", "abs.hibr")), (rc, out, err))
    check("and /etc is untouched, which is the property that matters",
          not os.path.exists("/etc/hibr-escaped.hibr"), "/etc/hibr-escaped.hibr")
    rc, out, err = apps("install", "mod")
    check("a bundle carrying a .so is refused with that word",
          rc != 0 and "module" in err and "evil.so" in err
          and "sandbox" in err, (rc, err))
    rc, out, err = apps("install", "wrongkind")
    check("an index entry naming a kind the desktop does not scan is refused",
          rc != 0 and "not one an app installs into" in err, (rc, err))

    # An update is the index saying a newer version, and nothing else.
    rc, out, err = apps("update")
    check("update with nothing newer says so rather than fetching again",
          rc == 0 and "up to date" in out, out + err)
    INDEX["apps"]["demo"]["version"] = "1.1"
    INDEX["apps"]["demo"]["bundle"] = "bundles/demo-2.hibr"
    INDEX["apps"]["demo"]["sha256"] = h_one2
    put("index.json", json.dumps(INDEX, indent=1))
    rc, out, err = apps("update")
    check("and with a newer one it says which version it moved to, and does",
          rc == 0 and "1.0 -> 1.1" in out
          and open(one, "rb").read() == APP2, (rc, out, err))

    # A person's own file wins, which is how patching an installed app works
    # and why an update cannot overwrite it (ADR 0041, decision 2).
    mine = os.path.join(CONF, "hibr", "apps", "demo.hibr")
    os.makedirs(os.path.dirname(mine), exist_ok=True)
    open(mine, "wb").write(APP.replace(b"hello", b"mine"))
    out = subprocess.run(
        [sx.HIBR, "-c",
         ". %s\nDT_APPDIRS=(\"%s/hibr/apps\" \"%s/hibr/apps\")\ndt_apps\n"
         'printf "%%s\\n" "${DT_SRC["demo"]}"'
         % (tree("programs/desktop/desktop.hibr"), CONF, DATA)],
        capture_output=True, text=True,
        env=dict(os.environ, HIBR_MODPATH=tree("build/mods"))).stdout.strip()
    check("a file of your own in the config folder shadows the fetched app",
          out == mine, (out, mine))

    # Removing. The window check needs a desktop, so what is checked here is
    # the half that does not: it goes, and the state forgets it.
    rc, out, err = apps("remove", "demo")
    # The id, not the bare name: a catalogue with five namespaces calls this
    # apps/demo, and `apps list` shows the same thing (Gitea #222).
    check("remove takes the app away and says so",
          rc == 0 and "removed apps/demo" in out and not os.path.exists(one),
          (rc, out, err))
    rc, out, err = apps("remove", "demo")
    check("and removing it twice says it is not installed rather than lying",
          rc != 0 and "not installed" in err, (rc, err))
    rc, out, err = apps("remove", "multi")
    check("removing a multi-file app takes its resource folder with it",
          rc == 0 and not os.path.exists(mapp)
          and not os.path.exists(os.path.join(DATA, "hibr", "apps", "multi")),
          (rc, out, err))

    # An entry another replaces (the owner, 2026-11-15: the single Video app
    # for YouTube, Tubi and Bilibili): `update` installs the replacement and
    # removes the old one, saying each, asking nothing; the next update has
    # nothing left to do; and a replacement this hibr cannot run yet leaves
    # the old one where it is, saying why.
    h_old = put("bundles/oldapp.hibr", APP.replace(b"demo", b"oldapp"))
    h_new = put("bundles/newapp.hibr", APP.replace(b"demo", b"newapp"))
    INDEX["apps"]["oldapp"] = {"title": "Old", "version": "1.0", "kind": "apps",
                               "bundle": "bundles/oldapp.hibr", "sha256": h_old}
    put("index.json", json.dumps(INDEX, indent=1))
    rc, out, err = apps("install", "oldapp")
    oldf = os.path.join(DATA, "hibr", "apps", "oldapp.hibr")
    newf = os.path.join(DATA, "hibr", "apps", "newapp.hibr")
    INDEX["apps"]["newapp"] = {"title": "New", "version": "1.0", "kind": "apps",
                               "bundle": "bundles/newapp.hibr", "sha256": h_new,
                               "replaces": "apps/oldapp", "hibr": "99.0"}
    put("index.json", json.dumps(INDEX, indent=1))
    rc, out, err = apps("update")
    check("a replacement this hibr cannot run yet leaves the old one, and says why",
          rc == 0 and "cannot install yet" in out and os.path.exists(oldf)
          and not os.path.exists(newf), (rc, out, err))
    del INDEX["apps"]["newapp"]["hibr"]
    put("index.json", json.dumps(INDEX, indent=1))
    rc, out, err = apps("update")
    rc2, inst, err2 = apps("installed")
    check("update installs what replaces an installed entry and removes the old one, saying each",
          rc == 0 and "apps/oldapp is replaced by apps/newapp; installing it" in out
          and "apps/oldapp: replaced by apps/newapp" in out
          and os.path.exists(newf) and not os.path.exists(oldf)
          and " newapp " in inst and "oldapp" not in inst, (rc, out, err, inst))
    rc, out, err = apps("update")
    check("and the next update has nothing left to replace",
          rc == 0 and "replaced" not in out and "up to date" in out, (rc, out, err))
    rc, out, err = apps("info", "newapp")
    check("info says what an entry replaces", "replaces  apps/oldapp" in out, out + err)
    apps("remove", "newapp")

    # The index's own address, and what it refuses to be.
    rc, out, err = apps("index")
    check("index with no argument says which one is in force", rc == 0
          and URL in out, out + err)
    rc, out, err = apps("index", "ftp://example.com/i.json", env={"HIBR_APPS_URL": ""})
    check("and refuses an address that is not http or https",
          rc != 0 and "address" in err, (rc, err))
    rc, out, err = apps("index", "http://example.com/i.json", env={"HIBR_APPS_URL": ""})
    check("an http index is taken but says nothing identifies the server",
          rc == 0 and "not https" in err, (rc, out, err))

    # An index that cannot be fetched says that, rather than a stack of
    # whatever the http client thought.
    rc, out, err = apps("list", env={"HIBR_APPS_URL":
                                     "http://127.0.0.1:%d/nope.json" % PORT,
                                     "XDG_CACHE_HOME": os.path.join(HOME, "c2")})
    check("an index that is not there says so in one line, naming it",
          rc != 0 and "could not be fetched" in err and "nope.json" in err,
          (rc, err))

    # An app is more than one file: eight of the real twenty-one bring a
    # Control Panel pane, which lives in another of the desktop's five scan
    # roots and so cannot travel as a resource under the app's own
    # (Gitea #217). app.json names the parts; the state records every path
    # placed, because a folder on disk cannot say what it came with.
    pane = os.path.join(DATA, "hibr", "control-panel", "paneof.hibr")
    rc, out, err = apps("install", "parts")
    check("a bundle's part is placed in the scan root it names",
          rc == 0 and os.path.exists(os.path.join(DATA, "hibr", "apps", "parts.hibr"))
          and os.path.exists(pane), (rc, out, err))
    check("and the install says so, rather than placing it silently",
          "control-panel/paneof.hibr" in out, out)
    rc, out, err = apps("remove", "parts")
    check("removing the app takes its part away too",
          rc == 0 and not os.path.exists(pane)
          and not os.path.exists(os.path.join(DATA, "hibr", "apps", "parts.hibr")),
          (rc, out, err, os.path.exists(pane)))

    # One pane serves two apps -- pimset is Calendar's and Contacts' both --
    # so removing one of the two must leave the other's where it is. The
    # state is what makes that answerable rather than a guess.
    apps("install", "parts")
    apps("install", "parts2")
    rc, out, err = apps("remove", "parts")
    check("a part another installed app brings too is kept, and says so",
          rc == 0 and os.path.exists(pane) and "kept" in out, (rc, out, err))
    rc, out, err = apps("remove", "parts2")
    check("and goes once the last app that brings it is gone",
          rc == 0 and not os.path.exists(pane), (rc, out, err))

    # Twenty-one entries put thirty files in the owner's own scope and
    # nothing said where the other nine came from, which read as "themes,
    # control panels and apps are all installed" (Gitea #237). The state
    # always knew; only the listing did not say. Three reasons a file is
    # in a scope -- you asked, an app brought it, something needed it --
    # and until this release the listing showed the first alone.
    apps("install", "parts")
    apps("install", "demo")
    rc, out, err = apps("installed")
    partsrow = lsrows(out, "apps/parts")
    demorow = lsrows(out, "apps/demo")
    check("installed says what an entry brought with it",
          len(partsrow) == 1 and "+1 part" in partsrow[0], (out,))
    check("and says nothing of the kind for one that brought nothing",
          len(demorow) == 1 and "part" not in demorow[0], (out,))
    # The two numbers are the whole point: apart they do not reconcile,
    # and a person counting files in the folder is owed the second one.
    # Checked against the JSON the desktop window reads rather than
    # against literals -- the suite has other entries installed by now,
    # so a hard-coded total is a check of what ran before it.
    m = re.search(r"^(\d+) entries, (\d+) files$", out, re.M)
    rc2, js, err2 = apps("-j", "installed")
    st = json.loads(js)["installed"]
    files = set()
    for e in st.values():
        ps = e["paths"]
        ps = ps if isinstance(ps, list) else [ps[k] for k in sorted(ps)]
        res = ps[0].rsplit(".", 1)[0]
        files.add(ps[0])
        files.update(x for x in ps[1:] if x != res)
    check("and the totals reconcile entries against files",
          m is not None and int(m.group(1)) == len(st)
          and int(m.group(2)) == len(files), (out, js))
    # A pane two apps both bring is one file, so installing the second
    # adds an entry and only its own file -- which is the property, where
    # a literal total would only have been this run's arithmetic.
    e1, f1 = int(m.group(1)), int(m.group(2))
    apps("install", "parts2")
    rc, out, err = apps("installed")
    m = re.search(r"^(\d+) entries, (\d+) files$", out, re.M)
    check("a part two entries share is one file in the total, not two",
          m is not None and int(m.group(1)) == e1 + 1
          and int(m.group(2)) == f1 + 1, (e1, f1, out))

    # The reverse question, which is the one actually asked of a folder
    # somebody did not fill, and which nothing could answer before.
    rc, out, err = apps("owns", "control-panel/paneof.hibr")
    check("owns names every entry a shared part belongs to",
          rc == 0 and "apps/parts" in out and "apps/parts2" in out,
          (rc, out, err))
    check("and says a shared one outlives the removal of any one of them",
          "kept until" in out, out)
    rc, out, err = apps("remove", "parts2")
    rc, out, err = apps("owns", "control-panel/paneof.hibr")
    check("with one owner left it says what removing that one would do",
          rc == 0 and "a part of apps/parts" in out
          and "removed when apps/parts is" in out, (rc, out, err))
    rc, out, err = apps("owns", "apps/parts.hibr")
    check("owns tells an entry's own file from a part it brought",
          rc == 0 and "itself" in out and "a part of" not in out,
          (rc, out, err))
    rc, out, err = apps("owns", "control-panel/nosuch.hibr")
    check("and a path nothing claims fails rather than inventing an owner",
          rc != 0 and "nothing here knows about it" in out + err,
          (rc, out, err))
    rc, out, err = apps("info", "parts")
    check("info says what an entry brings, read from the index",
          rc == 0 and "brings" in out and "control-panel/paneof.hibr" in out,
          (rc, out, err))
    apps("remove", "parts")
    apps("remove", "demo")

    # The state is one file two managers can want at once. Each used to
    # read the whole of it at its start and write the whole of it back at
    # its end, so two that overlapped lost one: both placed their files and
    # whichever finished last erased the other's entry, leaving a file on
    # disk that `installed` could not see and `remove` could not take away.
    # Measured at 10 of 10 rounds against the release before this one
    # (Gitea #242).
    STATE = os.path.join(DATA, "hibr", "apps.json")
    lost = 0
    for _ in range(4):
        for n in ("demo", "parts"):
            apps("remove", n)
        appsx(("install", "demo"), ("install", "parts"))
        rc, out, err = apps("installed")
        if not (lsrows(out, "apps/demo") and lsrows(out, "apps/parts")):
            lost += 1
    check("two managers installing at once keep both, rather than one "
          "erasing the other's entry and orphaning its files",
          lost == 0, (lost, out))
    for n in ("demo", "parts"):
        apps("remove", n)

    # A state that will not parse is damaged, which is a different answer
    # from "nothing is installed" and was given as one: `printf > file`
    # truncates in place, so a crash mid-write left a partial file that the
    # next run read as an empty scope -- with every installed file still on
    # disk and no longer claimed (Gitea #241).
    apps("install", "demo")
    good = open(STATE).read()
    open(STATE, "w").write('{"installed":{"apps/demo":{"ver')
    rc, out, err = apps("installed")
    check("a damaged state is refused rather than read as nothing "
          "installed",
          rc != 0 and "will not read as JSON" in err, (rc, out, err))
    rc, out, err = apps("install", "parts")
    check("and a write refuses too, rather than starting a fresh record "
          "over the top of files that are still there",
          rc != 0 and not os.path.exists(os.path.join(DATA, "hibr", "apps",
                                                      "parts.hibr")),
          (rc, out, err))
    open(STATE, "w").write(good)
    # An empty file is a scope nothing has been installed into, which is
    # not damage -- the check has to tell those apart or a fresh account
    # cannot install anything.
    open(STATE, "w").write("")
    rc, out, err = apps("installed")
    check("an empty state is an empty scope, not a damaged one",
          rc == 0 and "nothing installed" in out + err, (rc, out, err))
    open(STATE, "w").write(good)

    # A lock nothing can break is a catalogue nothing can write again, and
    # a lock broken too eagerly is the race coming back.
    LOCK = os.path.join(DATA, "hibr", ".lock")
    os.makedirs(LOCK, exist_ok=True)
    open(os.path.join(LOCK, "pid"), "w").write("999999\n")
    rc, out, err = apps("install", "parts")
    check("a lock left behind by a process that is gone is taken over, "
          "and says so",
          rc == 0 and "taking over a lock" in out + err, (rc, out, err))
    os.makedirs(LOCK, exist_ok=True)
    open(os.path.join(LOCK, "pid"), "w").write("%d\n" % os.getpid())
    rc, out, err = apps("install", "demo", env={"CAT_LOCKWAIT": "3"})
    check("and one held by a process that is alive is waited for and then "
          "named, rather than written over",
          rc != 0 and "another catalogue is writing" in err, (rc, err))
    shutil.rmtree(LOCK, True)
    apps("remove", "parts")

    # The record and the files can disagree in two directions and nothing
    # asked the disk until now: `installed` reads the record and believes
    # it. Both directions are what #241 and #242 produced -- a damaged
    # record, and one install erasing another's entry (Gitea #243).
    APPDIR = os.path.join(DATA, "hibr", "apps")
    apps("install", "parts")
    rc, out, err = apps("check")
    check("check says so when the record and the files agree",
          rc == 0 and "agree" in out + err, (rc, out, err))

    # A claim whose file has gone.
    os.remove(os.path.join(APPDIR, "parts.hibr"))
    rc, out, err = apps("check")
    check("a claim on a file that is not there is named, and check fails",
          rc != 0 and "missing" in out and "apps/parts" in out,
          (rc, out, err))

    # A file the record has lost -- which is what a lost update leaves.
    apps("install", "demo")
    st = os.path.join(DATA, "hibr", "apps.json")
    d = json.load(open(st))
    d["installed"].pop("apps/demo")
    json.dump(d, open(st, "w"))
    rc, out, err = apps("check")
    check("a file nothing claims is named as the entry it is, read from "
          "the index rather than guessed",
          rc != 0 and "orphan" in out and "apps/demo" in out
          and "record has lost" in out, (rc, out, err))

    # Something nobody published: recognised as unknown, and never
    # removed -- deleting a file nothing claims is how you lose a file
    # somebody put there by hand.
    mine = os.path.join(APPDIR, "mine.hibr")
    open(mine, "w").write('app mine "mine" 1.0\n')
    rc, out, err = apps("check")
    check("and one the index does not know is named as unknown rather "
          "than guessed at",
          "mine.hibr" in out and "nothing in the index matches it" in out,
          (rc, out, err))

    rc, out, err = apps("check", "--repair")
    check("--repair drops the dead claim and takes back the lost entry",
          rc == 0 and "dropped apps/parts" in out
          and "took back apps/demo" in out, (rc, out, err))
    check("and removes nothing: a file it could not recognise is still "
          "there",
          os.path.exists(mine), mine)
    os.remove(mine)
    # Dropping apps/parts leaves its pane behind, and check says so
    # rather than quietly keeping an entry alive on the strength of a
    # part: an entry's own file is what says it is installed, and a pane
    # on its own is not an app.
    PANE = os.path.join(DATA, "hibr", "control-panel", "paneof.hibr")
    rc, out, err = apps("check")
    check("the part of a dropped entry becomes an orphan, rather than "
          "keeping the entry alive without its own file",
          rc != 0 and "paneof.hibr" in out and os.path.exists(PANE),
          (rc, out, err))
    os.remove(PANE)
    rc, out, err = apps("check")
    check("after a repair the record and the files agree",
          rc == 0 and "agree" in out + err, (rc, out, err))
    # The entry it took back is a real one again, not a row in a list.
    rc, out, err = apps("remove", "demo")
    check("and an entry taken back can be removed like any other",
          rc == 0 and not os.path.exists(os.path.join(APPDIR, "demo.hibr")),
          (rc, out, err))

    # `show` is how somebody reads a script before running it, which is
    # the whole of ADR 0041's promise -- fetch it, verify it, print it,
    # place nothing. It had no check at all: install was driven 46 times
    # and show not once, so nothing would have caught it breaking
    # (Gitea #248).
    before = sorted(os.listdir(APPDIR))
    rc, out, err = apps("show", "demo")
    check("show prints the bundle's own bytes",
          rc == 0 and "demo" in out, (rc, out, err))
    check("and places nothing, which is the point of reading it first",
          sorted(os.listdir(APPDIR)) == before,
          (before, sorted(os.listdir(APPDIR))))
    rc, out, err = apps("show", "nosuchthing")
    check("show of a name the index does not have fails rather than "
          "printing nothing and succeeding",
          rc != 0 and "no such app" in err, (rc, out, err))

    # A bundle whose bytes are not what the index promised must not be
    # printed either: `show` verifies before it prints, or reading a
    # script first is worth nothing.
    # Tamper with whatever bundle the index names for it *now*: an
    # earlier section repoints demo at demo-2.hibr to drive `update`, so
    # a hard-coded filename here tampers with a file show no longer
    # fetches and the check passes for the wrong reason.
    served = json.load(open(os.path.join(WWW, "index.json")))
    sec = served.get("entries") or served.get("apps")
    bun = (sec.get("apps/demo") or sec.get("demo"))["bundle"]
    bp = os.path.join(WWW, bun)
    good = open(bp, "rb").read()
    open(bp, "wb").write(good + b'\necho tampered\n')
    rc, out, err = apps("show", "demo")
    check("and one whose bytes are not what the index promised is "
          "refused rather than printed",
          rc != 0 and "tampered" not in out, (rc, out, err, bun))
    open(bp, "wb").write(good)

    rc, out, err = apps("refresh")
    check("refresh fetches the index again and says so",
          rc == 0 and "up to date" in out + err, (rc, out, err))
    rc, out, err = apps("help")
    check("help lists the verbs, including the ones added since",
          rc == 0 and "check" in out + err and "owns" in out + err,
          (rc, out, err))

    # An index may send a fetch to any host, and over plaintext, and
    # nothing said so -- where the index's *own* address is checked
    # and warned about. The two halves of one question were treated
    # differently (Gitea #247). It warns rather than refuses: a
    # mirror legitimately gives absolute addresses, and what arrives
    # is checked against the index's sha256 wherever it came from.
    rc, out, err = apps("install", "demo")
    check("a bundle fetched from the index's own host says nothing "
          "about hosts, since there is nothing to say",
          "fetches its bundles" not in out + err, (out, err))
    apps("remove", "demo")
    # Against the ordinary index, deliberately: rewriting the signed
    # index221.json breaks its signature and takes five unrelated checks
    # with it, which is what the first version of this did.
    IXP = os.path.join(WWW, "index.json")
    ix = json.load(open(IXP))
    sec = ix.get("entries") or ix["apps"]
    key = "apps/demo" if "apps/demo" in sec else "demo"
    was = sec[key]["bundle"]
    sec[key]["bundle"] = URL.rsplit("/", 1)[0] + "/" + was
    json.dump(ix, open(IXP, "w"))
    # The index is cached and cat_fetch returns early when it is, so
    # without this the install reads the old relative address and the
    # check passes for having changed nothing.
    apps("refresh")
    rc, out, err = apps("install", "demo")
    check("and one named as an absolute http address is warned about, "
          "naming the host and saying the sha256 still holds",
          rc == 0 and "fetches its bundles" in out + err
          and "sha256" in out + err, (rc, out, err))
    check("said once for the run, not once for every bundle",
          (out + err).count("fetches its bundles") == 1, (out, err))
    sec[key]["bundle"] = was
    json.dump(ix, open(IXP, "w"))
    apps("refresh")
    apps("remove", "demo")
    # A part decides a destination, so the rules the member paths already
    # follow have to hold for where it lands as well.
    for name, why in (("badpart", "a kind that is not one"),
                      ("climbpart", "a name that climbs")):
        rc, out, err = apps("install", name)
        check("a part with %s is refused, and nothing is placed" % why,
              rc != 0 and "Refused" in err
              and not os.path.exists(os.path.join(DATA, "hibr", "apps",
                                                  name + ".hibr")),
              (rc, err))
    rc, out, err = apps("install", "nopart")
    check("a part naming a member the bundle does not have is refused",
          rc != 0 and "nopart" in err, (rc, err))

    # And what an entry says it needs, which `apps info` printed from the
    # beginning and nothing ever read: an app needing a module installed
    # happily without it and failed at its first call, in a window.
    for name, want in (("needsmod", "nosuchmodule"), ("needsabi", "ABI"),
                       ("needshibr", "newer")):
        rc, out, err = apps("install", name)
        check("an app needing %s this hibr lacks is refused before fetching"
              % want.lower(),
              rc != 0 and want in err
              and not os.path.exists(os.path.join(DATA, "hibr", "apps",
                                                  name + ".hibr")),
              (rc, err))
    rc, out, err = apps("install", "needsok")
    check("and one whose needs are met installs",
          rc == 0 and os.path.exists(os.path.join(DATA, "hibr", "apps",
                                                  "needsok.hibr")),
          (rc, out, err))

    # An app installed before any of this was recorded still removes: the
    # state has no paths for it, and the kind and the name are all there is.
    st = os.path.join(DATA, "hibr", "apps.json")
    d = json.load(open(st))
    # The state is keyed by the id since 0.99.184 (Gitea #222), and by the
    # bare name before it. Written to survive either, so this suite can be
    # run against an older apps as the control for those checks -- the first
    # version died here and took the eight checks below it with it, which is
    # a control that proves nothing.
    k = "apps/needsok" if "apps/needsok" in d["installed"] else "needsok"
    del d["installed"][k]["paths"]
    json.dump(d, open(st, "w"))
    rc, out, err = apps("remove", "needsok")
    check("an app installed before the paths were recorded still removes",
          rc == 0 and not os.path.exists(os.path.join(DATA, "hibr", "apps",
                                                      "needsok.hibr")),
          (rc, out, err))
    # A catalogue with five namespaces (Gitea #222). The desktop's scan
    # roots are five, a name is only unique inside one of them -- `clock` is
    # an application and a screen saver -- and an index keyed by name alone
    # silently kept one of any pair: 54 bundles went in and 53 entries came
    # out. So an index carries `entries`, keyed by kind/name, and keeps
    # `apps` for an older client. Everything above this point runs against
    # the name-keyed index, which is that compatibility proved rather than
    # asserted.
    E = {"apps": dict(INDEX["apps"]),
         "entries": {
             "apps/demo": dict(INDEX["apps"]["demo"], name="demo"),
             "apps/clock": {"title": "Clock", "version": "1.0", "kind": "apps",
                            "name": "clock", "about": "the desk clock",
                            "bundle": "bundles/demo.hibr", "sha256": h_one},
             "savers/clock": {"title": "Clock", "version": "1.0",
                              "kind": "savers", "name": "clock",
                              "about": "the clock saver",
                              "bundle": "bundles/demo.hibr", "sha256": h_one},
             # The kinds that are data rather than scripts (Gitea #224).
             "themes/plain": dict(INDEX["apps"]["plain"], name="plain"),
             "colours/scheme": dict(INDEX["apps"]["scheme"], name="scheme"),
             "themes/picture": dict(INDEX["apps"]["picture"], name="picture"),
             "apps/crossed": dict(INDEX["apps"]["crossed"], name="crossed"),
             "cli/mycmd": dict(INDEX["apps"]["mycmd"], name="mycmd"),
         }}
    put("index2.json", json.dumps(E, indent=1))
    E2 = {"HIBR_APPS_URL": "http://127.0.0.1:%d/index2.json" % PORT,
          "XDG_CACHE_HOME": os.path.join(HOME, "c3"),
          "XDG_DATA_HOME": os.path.join(HOME, "d3")}
    rc, out, err = apps("list", env=E2)
    check("an index keyed by kind/name is read, and the list shows the id",
          rc == 0 and lsrows(out, "apps/clock") and lsrows(out, "savers/clock"),
          out + err)
    rc, out, err = apps("install", "demo", env=E2)
    check("a bare name that means one thing still installs it",
          rc == 0 and os.path.exists(os.path.join(HOME, "d3", "hibr", "apps",
                                                  "demo.hibr")),
          (rc, out, err))
    rc, out, err = apps("install", "clock", env=E2)
    check("a bare name that means two is refused, naming both",
          rc != 0 and "apps/clock" in err and "savers/clock" in err,
          (rc, err))
    rc, out, err = apps("install", "savers/clock", env=E2)
    check("and the id installs the one it names, in its own scan root",
          rc == 0 and os.path.exists(os.path.join(HOME, "d3", "hibr", "savers",
                                                  "clock.hibr"))
          and not os.path.exists(os.path.join(HOME, "d3", "hibr", "apps",
                                              "clock.hibr")),
          (rc, out, err))
    rc, out, err = apps("install", "apps/clock", env=E2)
    check("both can be installed at once, which is the whole point",
          rc == 0 and os.path.exists(os.path.join(HOME, "d3", "hibr", "apps",
                                                  "clock.hibr"))
          and os.path.exists(os.path.join(HOME, "d3", "hibr", "savers",
                                          "clock.hibr")),
          (rc, out, err))
    rc, out, err = apps("installed", env=E2)
    check("and the state tells them apart",
          rc == 0 and lsrows(out, "apps/clock") and lsrows(out, "savers/clock"),
          (rc, out, err))
    rc, out, err = apps("remove", "savers/clock", env=E2)
    check("removing one leaves the other",
          rc == 0 and not os.path.exists(os.path.join(HOME, "d3", "hibr",
                                                      "savers", "clock.hibr"))
          and os.path.exists(os.path.join(HOME, "d3", "hibr", "apps",
                                          "clock.hibr")),
          (rc, out, err))

    # The three kinds that are data (Gitea #224): a theme, a colour scheme
    # and a translation catalogue are JSON, read from the same
    # $XDG_CONFIG_HOME/hibr/<kind> a script is, so installing one is placing
    # a file where the desktop already looks. `cat_dest` appended `.hibr` to
    # everything, so a theme had nowhere to land at all.
    rc, out, err = apps("install", "themes/plain", env=E2)
    th = os.path.join(HOME, "d3", "hibr", "themes", "plain.json")
    check("a theme lands as JSON in the themes folder",
          rc == 0 and os.path.exists(th)
          and json.load(open(th))["colours"] == "midnight", (rc, out, err))
    rc, out, err = apps("install", "colours/scheme", env=E2)
    check("and a colour scheme in its own",
          rc == 0 and os.path.exists(os.path.join(HOME, "d3", "hibr",
                                                  "colours", "scheme.json")),
          (rc, out, err))
    # A command (the tenth kind) is a script that is not an application: it
    # lands in a folder the desktop never scans, so it is never on a menu.
    rc, out, err = apps("install", "cli/mycmd", env=E2)
    cmd = os.path.join(HOME, "d3", "hibr", "cli", "mycmd.hibr")
    check("a command lands in the cli folder, as a script",
          rc == 0 and os.path.exists(cmd), (rc, out, err))
    check("and not in any folder the desktop scans",
          not any(os.path.exists(os.path.join(HOME, "d3", "hibr", k, "mycmd.hibr"))
                  for k in ("apps", "system", "control-panel", "control-strip", "savers")),
          sorted(os.listdir(os.path.join(HOME, "d3", "hibr"))))
    rc, out, err = apps("remove", "cli/mycmd", env=E2)
    check("and removing it takes it away",
          rc == 0 and not os.path.exists(cmd), (rc, out, err))
    # A theme with a picture is two files beside each other, which is what a
    # part naming a filename buys: `name` would have appended .hibr to it.
    rc, out, err = apps("install", "themes/picture", env=E2)
    tdir = os.path.join(HOME, "d3", "hibr", "themes")
    check("a theme brings its own picture, beside it rather than under it",
          rc == 0 and os.path.exists(os.path.join(tdir, "picture.json"))
          and os.path.exists(os.path.join(tdir, "picture.png")),
          (rc, out, err, sorted(os.listdir(tdir))
           if os.path.isdir(tdir) else "no themes folder"))
    rc, out, err = apps("remove", "themes/picture", env=E2)
    check("and removing it takes the picture too",
          rc == 0 and not os.path.exists(os.path.join(tdir, "picture.png")),
          (rc, out, err, sorted(os.listdir(tdir))
           if os.path.isdir(tdir) else "no themes folder"))
    # The extension belongs to the kind, so it cannot be crossed: a .json
    # offered as an application is a file nothing would ever read. This one
    # guards the invariant rather than the change -- it passes against
    # 0.99.185 too, where a .json bundle was opened as a tarball and failed
    # that way instead. The four above it fail there.
    rc, out, err = apps("install", "apps/crossed", env=E2)
    check("a bundle whose extension is not the kind's is not placed as itself",
          not os.path.exists(os.path.join(HOME, "d3", "hibr", "apps",
                                          "crossed.hibr")),
          (rc, out, err))

    # `-j` is the answer anything that is not a person reads: the
    # desktop's Applications window reads this rather than parsing the
    # columns, so the two read one answer instead of one parsing the
    # other's layout (Gitea #219). Not the result slot the ticket asked
    # for -- `apps` is a separate program the desktop runs as a child, so
    # `:=` captures its standard output and a child cannot fill its
    # parent's slot. A builtin can; a command can only print.
    rc, out, err = apps("list", "-j")
    j = json.loads(out)
    check("`apps list -j` answers JSON, every fact in a field of its own",
          rc == 0 and j["entries"]["apps/demo"]["id"] == "apps/demo"
          and j["entries"]["apps/demo"]["title"]
          and "update" in j["entries"]["apps/demo"], out[:200])
    rc, out, err = apps("install", "demo")
    rc, out, err = apps("list", "-j")
    j = json.loads(out)["entries"]["apps/demo"]
    # Strings, as every other field in the index is: a reader in hibr
    # compares strings whatever the type, and one document with two
    # conventions is worse than either.
    check("and it says what is installed and whether that is behind, "
          "rather than a sentence to read twice",
          j["installed"] == j["version"] and j["update"] == "0", j)
    rc, out, err = apps("installed", "-j")
    j = json.loads(out)["installed"]
    check("`apps installed -j` answers every path an install placed, which "
          "is what says the cost of removing it",
          rc == 0 and "apps/demo" in j
          and "apps/demo.hibr" in j["apps/demo"]["paths"], out[:200])
    rc, out, err = apps("info", "demo", "-j")
    j = json.loads(out)
    check("`apps info NAME -j` answers one entry, with where the index "
          "itself came from",
          rc == 0 and j["id"] == "apps/demo" and j["index"].startswith("http"),
          out[:200])
    rc, out, err = apps("list", "-j", "nosuchthingatall")
    j = json.loads(out)
    check("and an empty answer is still JSON, so a reader never has to ask "
          "whether it got any",
          rc == 0 and j["entries"] == {}, out[:120])
    # The kinds travel with the answer and are a fact about this program
    # rather than about the index, so they are there when nothing matched
    # too -- and the two paths emit them separately (the empty one writes
    # its JSON out by hand, since an element cannot be assigned an empty
    # map), which is exactly the pair that drifts. The Catalogue window
    # groups by this list instead of keeping one of its own, after three
    # releases in which `mods` was in one copy and not the other
    # (Gitea #220).
    rc2, out2, err2 = apps("list", "-j")
    k2 = list(json.loads(out2)["kinds"])
    check("`list -j` carries the kinds it installs into, in its declared "
          "order, whether or not anything matched",
          list(j["kinds"]) == k2 and k2[0] == "apps" and "mods" in k2,
          (list(j["kinds"]), k2))
    rc, out, err = apps("remove", "demo")

    # Parts named by the **index** rather than carried in a tarball
    # (Gitea #231). A .tar.gz held an app.json saying where each member
    # went, which is a manifest of files -- what the index already is --
    # and a binary blob in a git repository that nothing can diff. Every
    # file is plain now and the index says what belongs with what.
    PANEBYTES = PANE
    hp_app = put("bundles/ixparts.hibr", APP.replace(b"demo", b"ixparts"))
    hp_pane = put("bundles/ixpane.hibr", PANEBYTES)
    hp_lapp = put("bundles/ixlang.hibr", APP.replace(b"demo", b"ixlang"))
    hp_core = put("bundles/ixcore.hibr", b"IXCORE_LIBDONE=1\nixcore_hi() { echo hi; }\n")
    hp_lang = put("bundles/ixlang.ar.json",
                  '{"language": "ar", "strings": {"Index Lang": "\u0644\u063a\u0629"}}\n'.encode())
    E5 = {"entries": {
        "apps/ixparts": {
            "title": "Index Parts", "version": "2.1", "kind": "apps",
            "name": "ixparts", "about": "an app whose parts the index names",
            "bundle": "bundles/ixparts.hibr", "sha256": hp_app,
            "parts": [{"kind": "control-panel", "as": "ixpane.hibr",
                       "path": "bundles/ixpane.hibr", "sha256": hp_pane}]},
        # The same pane, with a sha256 that is not what is served: the
        # whole entry must be refused, and the *app* file -- already
        # fetched and verified by then -- must not be placed either.
        "apps/ixbad": {
            "title": "Index Parts Bad", "version": "1.0", "kind": "apps",
            "name": "ixbad", "about": "a part the index describes wrongly",
            "bundle": "bundles/ixparts.hibr", "sha256": hp_app,
            "parts": [{"kind": "control-panel", "as": "ixpane.hibr",
                       "path": "bundles/ixpane.hibr", "sha256": "0" * 64}]},
        # An app's own translations are a part of kind lang named
        # <app>.<code>.json, which the desktop adds to its language and
        # never lists as one (0.99.523).
        # A library several apps share, in a kind of its own (0.99.526).
        "lib/ixcore": {
            "title": "Index Core", "version": "1.0", "kind": "lib",
            "name": "ixcore", "about": "code apps share",
            "bundle": "bundles/ixcore.hibr", "sha256": hp_core},
        "apps/ixlang": {
            "title": "Index Lang", "version": "1.0", "kind": "apps",
            "name": "ixlang", "about": "an app that carries its own words",
            "bundle": "bundles/ixlang.hibr", "sha256": hp_lapp,
            "parts": [{"kind": "lang", "as": "ixlang.ar.json",
                       "path": "bundles/ixlang.ar.json", "sha256": hp_lang}]},
    }}
    put("index5.json", json.dumps(E5, indent=1))
    E5ENV = {"HIBR_APPS_URL": "http://127.0.0.1:%d/index5.json" % PORT,
             "XDG_CACHE_HOME": os.path.join(HOME, "c5"),
             "XDG_DATA_HOME": os.path.join(HOME, "d5")}
    d5 = os.path.join(HOME, "d5", "hibr")
    rc, out, err = apps("install", "apps/ixparts", env=E5ENV)
    check("an entry whose parts the index names installs them, each in its "
          "own scan root",
          rc == 0 and os.path.exists(os.path.join(d5, "apps", "ixparts.hibr"))
          and os.path.exists(os.path.join(d5, "control-panel", "ixpane.hibr")),
          (rc, out, err))
    rc, out, err = apps("install", "apps/ixbad", env=E5ENV)
    check("a part whose sha256 is not what arrived refuses the whole entry, "
          "and the app's own file is not placed either",
          rc != 0 and "control-panel/ixpane.hibr" in err
          and not os.path.exists(os.path.join(d5, "apps", "ixbad.hibr")),
          (rc, err, sorted(os.listdir(os.path.join(d5, "apps")))
           if os.path.isdir(os.path.join(d5, "apps")) else "no apps folder"))
    rc, out, err = apps("install", "lib/ixcore", env=E5ENV)
    check("a library lands in lib/, where the desktop reads the ones it does not ship",
          rc == 0 and os.path.exists(os.path.join(d5, "lib", "ixcore.hibr")), (rc, out, err))
    rc, out, err = apps("remove", "ixcore", env=E5ENV)
    check("and goes when it is removed",
          rc == 0 and not os.path.exists(os.path.join(d5, "lib", "ixcore.hibr")), (rc, out, err))
    rc, out, err = apps("install", "apps/ixlang", env=E5ENV)
    check("an app's own translations, a part of kind lang, land beside the languages",
          rc == 0 and os.path.exists(os.path.join(d5, "lang", "ixlang.ar.json")), (rc, out, err))
    rc, out, err = apps("remove", "ixlang", env=E5ENV)
    check("and go when the app goes",
          rc == 0 and not os.path.exists(os.path.join(d5, "lang", "ixlang.ar.json")), (rc, out, err))
    # A part that changes while its app's version does not still reaches
    # whoever installed the app. `update` asked only whether the version
    # had moved, so the Notes pane changing under Stickies 1.0 reached
    # nobody who had installed Stickies -- keeping every owning app's
    # version in step by hand is a rule a person forgets, and this
    # release's author forgot one the same day (Gitea #262). It decides by
    # the bytes now: every file an entry placed must match the sha256 the
    # index gives it. Same version, new pane, and update fetches it.
    NEWPANE = (PANEBYTES if isinstance(PANEBYTES, bytes) else PANEBYTES.encode()) + b"# a later revision of the pane\n"
    hp_pane2 = put("bundles/ixpane2.hibr", NEWPANE)
    E5B = json.loads(json.dumps(E5))
    E5B["entries"]["apps/ixparts"]["parts"][0].update(
        path="bundles/ixpane2.hibr", sha256=hp_pane2)
    put("index5b.json", json.dumps(E5B, indent=1))
    rc, out, err = apps("update", env=dict(
        E5ENV, HIBR_APPS_URL="http://127.0.0.1:%d/index5b.json" % PORT))
    got = open(os.path.join(d5, "control-panel", "ixpane.hibr"), "rb").read() \
        if os.path.exists(os.path.join(d5, "control-panel", "ixpane.hibr")) else b""
    check("a part that changed while its app's version did not is fetched "
          "by update, because it decides by the bytes and not the version",
          rc == 0 and got == NEWPANE and "changed in the catalogue" in out,
          (rc, out, err, got[-40:]))
    rc, out, err = apps("update", env=dict(
        E5ENV, HIBR_APPS_URL="http://127.0.0.1:%d/index5b.json" % PORT))
    check("and once it matches, update leaves it alone",
          rc == 0 and "up to date" in out, (rc, out, err))

    # A pane somebody installed on its own while the index still offered
    # it alone, and then an index where it is only an app's part -- which
    # is what 0.99.230 did to thirteen panes and a strip module (Gitea
    # #271). `update` died on the first entry the index no longer had, so
    # it updated nothing for anyone who had installed one. It says so and
    # goes on now, and leaves the file where it is.
    E5C = json.loads(json.dumps(E5))
    E5C["entries"]["control-panel/ixpane"] = {
        "title": "Index Pane", "version": "1.0", "kind": "control-panel",
        "name": "ixpane", "about": "the pane, offered on its own",
        "bundle": "bundles/ixpane.hibr", "sha256": hp_pane}
    put("index5c.json", json.dumps(E5C, indent=1))
    E6ENV = dict(E5ENV, XDG_DATA_HOME=os.path.join(HOME, "d6"),
                 HIBR_APPS_URL="http://127.0.0.1:%d/index5c.json" % PORT)
    rc6, out6, err6 = apps("install", "control-panel/ixpane", env=E6ENV)
    E6ENV["HIBR_APPS_URL"] = "http://127.0.0.1:%d/index5.json" % PORT
    rc, out, err = apps("update", env=E6ENV)
    check("update goes on past a pane the index offers only as an app's part "
          "now, names the app, and leaves the pane in place",
          rc6 == 0 and rc == 0 and "comes with ixparts" in out
          and os.path.exists(os.path.join(HOME, "d6", "hibr", "control-panel",
                                          "ixpane.hibr")),
          (rc6, err6, rc, out, err))
    rc, out, err = apps("update", "control-panel/ixpane", env=E6ENV)
    check("and a name somebody types that the index does not have is still "
          "refused, by name",
          rc != 0 and "control-panel/ixpane" in err, (rc, out, err))

    # This one passes against 0.99.188 as well, and says so: there the
    # install placed no part, so removing it had nothing to leave behind.
    # It is here because the claim counting is what must keep working now
    # that the manifest moved, not to prove the change.
    rc, out, err = apps("remove", "apps/ixparts", env=E5ENV)
    check("and removing it takes the part the index named with it",
          rc == 0 and not os.path.exists(os.path.join(d5, "apps", "ixparts.hibr"))
          and not os.path.exists(os.path.join(d5, "control-panel", "ixpane.hibr")),
          (rc, out, err))

    # The entry's own **name** decides a filename, and nothing checked it
    # until 0.99.186: `"name": "../../../climbed"` with kind `apps` wrote
    # `$CAT_DATA/apps/../../../climbed.hibr` -- three folders above the data
    # directory, with the sha256 matching, since that says the bytes were
    # not changed on the way and nothing about where they land. Measured
    # before the fix as a real file; `../../.hibrc` is the same hole with
    # the shell's own startup file on the end of it. A part's path has been
    # checked since bundles could carry one, and the entry's name is the
    # other half of the same question (Gitea #225).
    E3 = {"entries": {
        "apps/demo": dict(INDEX["apps"]["demo"], name="demo"),
        "apps/climber": dict(INDEX["apps"]["demo"], name="../../../climbed"),
    }}
    put("index3.json", json.dumps(E3, indent=1))
    E4 = {"HIBR_APPS_URL": "http://127.0.0.1:%d/index3.json" % PORT,
          "XDG_CACHE_HOME": os.path.join(HOME, "c4"),
          "XDG_DATA_HOME": os.path.join(HOME, "d4")}
    climbed = os.path.join(HOME, "climbed.hibr")
    rc, out, err = apps("install", "apps/climber", env=E4)
    check("an entry whose name climbs out of the data folder is refused",
          rc != 0 and not os.path.exists(climbed),
          (rc, out, err, sorted(os.listdir(HOME))))
    # Refused rather than fatal: one bad entry is missing from the list, the
    # way a theme with a bad value is missing from Appearance's, instead of
    # taking the whole catalogue with it.
    rc, out, err = apps("list", env=E4)
    check("and the list leaves it out rather than ending there",
          rc == 0 and lsrows(out, "apps/demo") and "climbed" not in out,
          (rc, out, err))

    # A state written before this was keyed by name, and everything in it was
    # an application, since the catalogue published nothing else: a bare key
    # means apps/<key> exactly.
    st3 = os.path.join(HOME, "d3", "hibr", "apps.json")
    d = json.load(open(st3))
    d["installed"]["demo"] = d["installed"].pop("apps/demo")
    json.dump(d, open(st3, "w"))
    rc, out, err = apps("list", env=E2)
    dr = lsrows(out, "apps/demo")
    check("a state keyed by name is read as the apps it can only have been",
          rc == 0 and len(dr) == 1 and "user" in dr[0], (rc, out))

    # --- a module from the catalogue (Gitea #221, ADR 0044) -------------
    #
    # The one kind that is native code, and the three things that differ
    # for it: it lands in the module directory a non-root shell searches
    # by name, it is refused unless the index is signed, and its `arch`
    # and `abi` are checked before the fetch rather than discovered after
    # it. The key here is the suite's own -- HIBR_APPS_KEYFP is how a
    # mirror pins its own, which is what makes this testable at all
    # without the project's secret key.
    GPG = shutil.which("gpg")
    GH = os.path.join(D, "gnupg")
    SOBYTES = open(tree("build/mods/csv.so"), "rb").read()
    h_mod = put("bundles/greet.so", SOBYTES)
    MIX = {"entries": {
        "mods/greet": {"title": "greet", "version": "1.3", "kind": "mods",
                       "name": "greet", "about": "a module, for the suite",
                       "arch": ARCH, "abi": ABI,
                       "bundle": "bundles/greet.so", "sha256": h_mod},
        "mods/elsewhere": {"title": "elsewhere", "version": "1.0",
                           "kind": "mods", "name": "elsewhere",
                           "arch": "darwin-arm64", "abi": ABI,
                           "bundle": "bundles/greet.so", "sha256": h_mod},
        "mods/oldabi": {"title": "oldabi", "version": "1.0", "kind": "mods",
                        "name": "oldabi", "arch": ARCH, "abi": "1",
                        "bundle": "bundles/greet.so", "sha256": h_mod},
        # The shape the real `mkindex` writes: a module's bundle, hash,
        # machine and ABI under one build per machine, none at the top.
        # Nothing read it until Gitea #563, so every module mkindex ever
        # indexed was refused for want of a sha256.
        "mods/built": {"title": "built", "version": "1.0", "kind": "mods",
                       "name": "built", "builds": {
                           ARCH: {"bundle": "bundles/greet.so",
                                  "sha256": h_mod, "arch": ARCH, "abi": ABI},
                           "darwin-arm64": {"bundle": "bundles/nope.so",
                                            "sha256": "0" * 64,
                                            "arch": "darwin-arm64",
                                            "abi": ABI}}},
        "mods/builtaway": {"title": "builtaway", "version": "1.0",
                           "kind": "mods", "name": "builtaway", "builds": {
                               "darwin-arm64": {"bundle": "bundles/greet.so",
                                                "sha256": h_mod,
                                                "arch": "darwin-arm64",
                                                "abi": ABI}}},
        "apps/demo": {"title": "Demo", "version": "1.0", "kind": "apps",
                      "name": "demo", "bundle": "bundles/demo.hibr",
                      "sha256": h_one},
        # An app that needs a module the catalogue has. `greet` is not
        # loadable here -- it is `csv.so` under another name, and `need
        # greet` finds nothing -- so this exercises the fetch rather
        # than the already-satisfied path (Gitea #234).
        "apps/wantsmod": {"title": "Wants A Module", "version": "1.0",
                          "kind": "apps", "name": "wantsmod",
                          "modules": "greet", "bundle": "bundles/demo.hibr",
                          "sha256": h_one},
        # Where inside its kind it lands, so a fetched desktop has the
        # submenus a shipped one has (Gitea #233).
        "apps/inner": {"title": "Inner", "version": "1.0", "kind": "apps",
                       "name": "inner", "dir": "Games",
                       "bundle": "bundles/demo.hibr", "sha256": h_one},
        # A dir decides a destination, so it is checked and not trusted.
        # The entry is still a perfectly good app, so the folder is
        # dropped rather than the install refused -- the worst that
        # happens is the flat placement everybody had before it existed.
        "apps/climber": {"title": "Climber", "version": "1.0", "kind": "apps",
                         "name": "climber", "dir": "../../../etc",
                         "bundle": "bundles/demo.hibr", "sha256": h_one},
    }}
    put("index221.json", json.dumps(MIX, indent=1))
    D221 = os.path.join(HOME, "d221")
    E221 = {"HIBR_APPS_URL": "http://127.0.0.1:%d/index221.json" % PORT,
            "XDG_DATA_HOME": D221,
            "XDG_CACHE_HOME": os.path.join(HOME, "c221")}

    # Unsigned first, which is the state every catalogue was in until now.
    rc, out, err = apps("install", "mods/greet", env=E221)
    check("a module is refused from a catalogue with no signature on it",
          rc != 0 and "cannot verify" in err and "no signature" in err
          and not os.path.exists(os.path.join(D221, "hibr", "mods")),
          (rc, err))
    rc, out, err = apps("install", "apps/demo", env=E221)
    check("and a script from the same catalogue installs, saying so once",
          rc == 0 and "not verified" in out
          and os.path.exists(os.path.join(D221, "hibr", "apps", "demo.hibr")),
          (rc, out, err))

    if GPG:
        os.makedirs(GH, mode=0o700, exist_ok=True)
        subprocess.run([GPG, "--batch", "--pinentry-mode", "loopback",
                        "--passphrase", "", "--quick-generate-key",
                        "hibr suite <suite@example.invalid>", "ed25519",
                        "sign", "never"],
                       env=dict(os.environ, GNUPGHOME=GH),
                       capture_output=True, timeout=120)
        fp = subprocess.run([GPG, "--batch", "--with-colons", "--list-keys"],
                            env=dict(os.environ, GNUPGHOME=GH),
                            capture_output=True, text=True).stdout
        FP = [l.split(":")[9] for l in fp.split("\n") if l.startswith("fpr:")][0]
        KR = os.path.join(D, "suite.gpg")
        with open(KR, "wb") as f:
            f.write(subprocess.run([GPG, "--batch", "--export", FP],
                                   env=dict(os.environ, GNUPGHOME=GH),
                                   capture_output=True).stdout)
        subprocess.run([GPG, "--batch", "--yes", "--pinentry-mode", "loopback",
                        "--passphrase", "", "--local-user", FP, "--armor",
                        "--detach-sign", "-o",
                        os.path.join(WWW, "index221.json.asc"),
                        os.path.join(WWW, "index221.json")],
                       env=dict(os.environ, GNUPGHOME=GH), capture_output=True)
        E221S = dict(E221, HIBR_APPS_KEYRING=KR, HIBR_APPS_KEYFP=FP)
        rc, out, err = apps("install", "mods/greet", env=E221S)
        check("and installs from a signed one, into the module directory",
              rc == 0 and os.path.exists(
                  os.path.join(D221, "hibr", "mods", "greet.so")),
              (rc, out, err))
        # The two the index declares and nothing read before: a module is
        # built for one machine and one ABI, and neither is a thing to
        # find out after fetching it.
        rc, out, err = apps("install", "mods/elsewhere", env=E221S)
        check("a module built for another machine is named and declined",
              rc != 0 and "darwin-arm64" in err and ARCH in err, (rc, err))
        rc, out, err = apps("install", "mods/oldabi", env=E221S)
        check("and one built for another module ABI as well",
              rc != 0 and "ABI 1 " in err.replace("\n", " "), (rc, err))
        rc, out, err = apps("install", "mods/built", env=E221S)
        check("a module indexed as mkindex writes it, a build per machine, "
              "installs this machine's build (Gitea #563)",
              rc == 0 and open(os.path.join(D221, "hibr", "mods", "built.so"),
                               "rb").read() == SOBYTES, (rc, out, err))
        rc, out, err = apps("install", "mods/builtaway", env=E221S)
        check("and one with no build for this machine is declined before "
              "the fetch, naming the machine it was built for",
              rc != 0 and "darwin-arm64" in err and ARCH in err
              and not os.path.exists(
                  os.path.join(D221, "hibr", "mods", "builtaway.so")),
              (rc, err))
        # A signature made by somebody else's key is not this key's.
        rc, out, err = apps("install", "mods/greet",
                            env=dict(E221S, HIBR_APPS_KEYFP="0" * 40))
        check("a signature by a key this does not pin is not a signature",
              rc != 0 and "cannot verify" in err, (rc, err))

        # The keyring is the one place a key is named: any key in it signs.
        rc, out, err = apps("install", "mods/greet",
                            env=dict(E221, HIBR_APPS_KEYRING=KR,
                                     XDG_DATA_HOME=os.path.join(HOME, "dkr")))
        check("a key in the shipped keyring signs without being named",
              rc == 0, (rc, out, err))
        # A gpg home made since 2.4.1 keeps its keys in keyboxd, and gpg
        # then ignores the keyring it is given.
        KBX = os.path.join(D, "kbx")
        os.makedirs(KBX, mode=0o700, exist_ok=True)
        with open(os.path.join(KBX, "common.conf"), "w") as f:
            f.write("use-keyboxd\n")
        rc, out, err = apps("install", "mods/greet",
                            env=dict(E221S, GNUPGHOME=KBX,
                                     XDG_DATA_HOME=os.path.join(HOME, "dkbx")))
        check("a person's own gpg settings play no part in the check",
              rc == 0, (rc, out, err))
        # The key withdrawn: its signatures are none, though gpg goes on
        # saying VALIDSIG of them.
        REV = os.path.join(GH, "openpgp-revocs.d", FP + ".rev")
        GR = os.path.join(D, "rev")
        os.makedirs(GR, mode=0o700, exist_ok=True)
        KRR = os.path.join(D, "revoked.gpg")
        for d in (open(KR, "rb").read(),
                  open(REV, "rb").read().replace(b":-----", b"-----")):
            subprocess.run([GPG, "--batch", "--import"], input=d,
                           env=dict(os.environ, GNUPGHOME=GR),
                           capture_output=True)
        with open(KRR, "wb") as f:
            f.write(subprocess.run([GPG, "--batch", "--export", FP],
                                   env=dict(os.environ, GNUPGHOME=GR),
                                   capture_output=True).stdout)
        rc, out, err = apps("install", "mods/greet",
                            env=dict(E221S, HIBR_APPS_KEYRING=KRR,
                                     XDG_DATA_HOME=os.path.join(HOME, "drev")))
        check("a signature by a key that was revoked is not a signature",
              rc != 0 and "revoked" in " ".join(err.split()), (rc, err))

        # What an app declares it needs is fetched before the app, so the
        # app is never on disk in a state where its first `need` fails.
        # The index field has been read since `apps` was written and
        # nothing had ever written it; mkindex fills it from a bundle's
        # own `# modules:` line now (Gitea #234).
        DW = os.path.join(HOME, "dwant")
        EW = dict(E221S, XDG_DATA_HOME=DW,
                  XDG_CACHE_HOME=os.path.join(HOME, "cwant"))
        rc, out, err = apps("install", "apps/wantsmod", env=EW)
        check("a module an app needs is fetched first, and the app says "
              "which app wanted it",
              rc == 0
              and os.path.exists(os.path.join(DW, "hibr", "mods", "greet.so"))
              and os.path.exists(os.path.join(DW, "hibr", "apps",
                                              "wantsmod.hibr"))
              and "which apps/wantsmod needs" in out,
              (rc, out, err))
        # Why it is here, which is the whole of what a later purge reads:
        # nobody asked for greet by name.
        st = json.load(open(os.path.join(DW, "hibr", "apps.json")))["installed"]
        check("and the state remembers which app it was fetched for",
              st.get("mods/greet", {}).get("auto") == "apps/wantsmod"
              and not st.get("apps/wantsmod", {}).get("auto"),
              {k: v.get("auto", "") for k, v in st.items()})
        # And the listing says it was automatic **without naming who
        # wanted it**: `auto` is set once and never updated, so with two
        # apps needing one module -- the second finds it loadable and
        # fetches nothing -- removing the first would leave the line
        # naming an app that is no longer installed. Keeping a list of
        # needers in step is what this project has already decided
        # nobody can be relied on to do; `purge` answers it properly,
        # from each installed entry's own `modules` (Gitea #246).
        rc, out, err = apps("installed", env=EW)
        mrow = lsrows(out, "mods/greet")
        check("installed says a module was automatic without naming a "
              "needer that may since have gone",
              len(mrow) == 1 and "automatic" in mrow[0]
              and "wantsmod" not in mrow[0], (out,))
        apps("remove", "wantsmod", env=EW)
        rc, out, err = apps("installed", env=EW)
        mrow = lsrows(out, "mods/greet")
        check("and still says so once the app that wanted it is gone, "
              "rather than naming it",
              len(mrow) == 1 and "automatic" in mrow[0]
              and "wantsmod" not in mrow[0], (out,))
        # purge is the one that names it, and may: it lists only what
        # nothing needs **now**, so "was needed by" is past tense about
        # an app that really did.
        rc, out, err = apps("purge", "--dry-run", env=EW)
        check("purge names the app it was fetched for, which it can "
              "because it lists only what nothing needs now",
              "apps/wantsmod" in out, (rc, out, err))
        apps("install", "wantsmod", env=EW)
        # A module for another machine is not a choice to offer: the shell
        # knows what it is running on. Hidden from the list and from -j,
        # which is what the Catalogue window reads -- but `info` still
        # answers, because asking by name is a different question.
        rc, out, err = apps("list", env=EW)
        rc2, out2, err2 = apps("info", "mods/elsewhere", env=EW)
        check("a module built for another machine is not listed, and "
              "`info` still says why",
              rc == 0 and lsrows(out, "mods/greet") and "elsewhere" not in out
              and rc2 == 0 and "darwin-arm64" in out2,
              (out, out2))

        # The folder an entry declares, and the folder it may not.
        rc, out, err = apps("install", "apps/inner", env=EW)
        rc2, out2, err2 = apps("install", "apps/climber", env=EW)
        esc = os.path.realpath(os.path.join(DW, "..", "..", "..", "etc",
                                            "climber.hibr"))
        check("an entry lands in the folder the index names, and a folder "
              "that climbs is dropped rather than followed",
              rc == 0 and os.path.exists(
                  os.path.join(DW, "hibr", "apps", "Games", "inner.hibr"))
              and rc2 == 0 and os.path.exists(
                  os.path.join(DW, "hibr", "apps", "climber.hibr"))
              and not os.path.exists(esc),
              (rc, out, rc2, out2))
        # Reinstalling has always written the new paths over the old
        # record and left the old files; `dir` made that reachable, since
        # an app that used to land flat now lands in a folder and both
        # would be on the scan path at once.
        st = json.load(open(os.path.join(DW, "hibr", "apps.json")))
        st["installed"]["apps/inner"]["paths"] = {"0": "apps/inner.hibr"}
        st["installed"]["apps/inner"]["version"] = "0.9"
        json.dump(st, open(os.path.join(DW, "hibr", "apps.json"), "w"))
        os.rename(os.path.join(DW, "hibr", "apps", "Games", "inner.hibr"),
                  os.path.join(DW, "hibr", "apps", "inner.hibr"))
        # purge: a module fetched *for* something, once nothing needs it.
        # Four cases and they must each behave differently, which is the
        # whole of the design -- native code is never removed as a side
        # effect of removing something else (Gitea #234).
        gso = os.path.join(DW, "hibr", "mods", "greet.so")
        rc, out, err = apps("purge", "--dry-run", env=EW)
        check("purge lists nothing while the app that needed the module "
              "is still installed",
              rc == 0 and "greet" not in out and os.path.exists(gso),
              (rc, out))
        apps("remove", "-f", "apps/wantsmod", env=EW)
        rc, out, err = apps("purge", "--dry-run", env=EW)
        check("and lists it once that app is gone, saying which app it "
              "was fetched for",
              rc == 0 and "mods/greet" in out and "apps/wantsmod" in out
              and os.path.exists(gso), (rc, out))
        rc, out, err = apps("purge", env=EW)
        check("asked with no terminal to ask on it refuses and names the "
              "flag, rather than hanging on a read that cannot return",
              rc != 0 and "no terminal" in err and os.path.exists(gso),
              (rc, out, err))
        rc, out, err = apps("purge", "-y", env=EW)
        check("and -y takes it away", rc == 0 and not os.path.exists(gso),
              (rc, out, err))
        # Asked for by name, it is yours: `auto` is set only when
        # something else pulled it in, so purge leaves this one for ever.
        apps("install", "mods/greet", env=EW)
        rc, out, err = apps("purge", "--dry-run", env=EW)
        check("a module installed by name is never purged, however little "
              "needs it",
              rc == 0 and "greet" not in out and os.path.exists(gso),
              (rc, out))

        rc, out, err = apps("update", "apps/inner", env=EW)
        check("and an app that moves into a folder leaves no copy behind "
              "at the path it used to have",
              rc == 0
              and os.path.exists(os.path.join(DW, "hibr", "apps", "Games",
                                              "inner.hibr"))
              and not os.path.exists(os.path.join(DW, "hibr", "apps",
                                                  "inner.hibr"))
              and "took away apps/inner.hibr" in out,
              (rc, out, err))

        # The system scope: an administrator's install, for every user of
        # the machine (ADR 0045). $HIBR_SYSDIR is a path chosen by the
        # person running this, so the root-owned test that guards the
        # compiled-in default does not apply to it -- which is what makes
        # it reachable from a suite at all.
        SYS = os.path.join(HOME, "sysroot")
        ES = dict(EW, HIBR_SYSDIR=SYS)
        rc, out, err = apps("--system", "install", "apps/demo", env=ES)
        check("--system installs into the machine's own scope and leaves "
              "the person's alone",
              rc == 0
              and os.path.exists(os.path.join(SYS, "apps", "demo.hibr"))
              and not os.path.exists(os.path.join(DW, "hibr", "apps",
                                                  "demo.hibr")),
              (rc, out, err))
        rc, out, err = apps("--system", "installed", env=ES)
        rc2, out2, err2 = apps("installed", env=ES)
        # Each scope lists its own as its own -- and since 0.99.212 the
        # person's listing **also shows the machine's**, marked `system`
        # rather than hidden. Hiding it was the old behaviour and the
        # complaint: somebody asking what they have, on a desktop whose
        # things were installed for everybody, was told nothing at all
        # (Gitea #254). The mark is what keeps ownership honest -- their
        # own `remove` still cannot touch it.
        o2 = lsrows(out2, "apps/demo")
        check("and each scope lists its own and says which it is, since "
              "/var/lib is not where anybody would look",
              rc == 0 and lsrows(out, "apps/demo") and "system" in out
              and len(o2) == 1 and "system" in o2[0],
              (out, out2))
        # A script is installed from an unverified catalogue with a
        # warning because you can read it first (ADR 0041). That holds
        # for your own home and fails for everybody's: the people who
        # run it are not the person who read it.
        rc, out, err = apps("--system", "install", "apps/demo",
                            env=dict(ES, HIBR_APPS_KEYFP="0" * 40))
        check("an unsigned catalogue is refused at system scope, where "
              "the same script is only warned about at user scope",
              rc != 0 and "every user of this machine" in err, (rc, err))

        # An ordinary account asking for --system is the expected way to
        # find out it needs root, since ADR 0045 makes that root
        # root-owned on purpose. Until 0.99.199 it met mkdir's own
        # `Permission denied` from the middle of the work, after the
        # index had been fetched and a bundle verified (Gitea #239).
        RO = os.path.join(HOME, "roroot")
        os.makedirs(RO, exist_ok=True)
        os.chmod(RO, 0o555)
        # A polkit of stand-ins, first on PATH: pkaction names the helper
        # or nothing, pkexec only says what it was asked to run. The real
        # one is on this machine, and with hibr's policy installed it would
        # otherwise be asked for real (Gitea #407).
        PKNO = pkfake(HOME, "pkno", None)
        PKYES = pkfake(HOME, "pkyes", os.path.join(HOME, "pkyes", "hibr-catalogue"))
        ERO = dict(EW, HIBR_SYSDIR=RO, PATH=PKNO + ":" + os.environ["PATH"])
        try:
            rc, out, err = apps("--system", "install", "apps/demo", env=ERO)
            check("a --system install this account cannot write, with no "
                  "helper polkit names, refuses with the command to use",
                  rc != 0 and "please catalogue install --system" in err
                  and "sudo" not in err
                  and "Permission denied" not in err
                  and not os.path.exists(os.path.join(RO, "apps")),
                  (rc, out, err))
            rc, out, err = apps("--system", "install", "-j", "apps/demo",
                                env=dict(ERO, PATH=PKYES + ":" + os.environ["PATH"]))
            check("and where polkit names hibr's helper, the same command "
                  "goes on as root through pkexec",
                  rc == 0 and "pkexec %s install --json apps/demo"
                  % os.path.join(PKYES, "hibr-catalogue") in out
                  and not os.path.exists(os.path.join(RO, "apps")),
                  (rc, out, err))
            # Reading is what somebody does before asking for an
            # administrator, and
            # the directory is world-readable by design, so gating it in
            # cat_scope rather than on the write verbs would have been
            # wrong in the direction nobody would have noticed.
            rc, out, err = apps("--system", "installed", env=ERO)
            check("and reading that same scope is not gated at all",
                  rc == 0, (rc, out, err))
        finally:
            os.chmod(RO, 0o755)

        # An administrator's install is authoritative: it is read before
        # a person's own, so a copy there could never run. Refused
        # whatever the versions say, and a copy that was already there
        # when the administrator installed is reported as defunct with
        # the command that frees the space (ADR 0045).
        rc, out, err = apps("install", "apps/demo", env=ES)
        check("a copy of your own is refused once the machine has one, "
              "since the machine's is read first and yours could not run",
              rc != 0 and "the machine already has this" in err
              and not os.path.exists(os.path.join(DW, "hibr", "apps",
                                                  "demo.hibr")),
              (rc, err))
        # The one way into a defunct copy: yours first, the
        # administrator's after. Asked of the paths the install
        # recorded, not of a path rebuilt from kind and name -- an app
        # lives in a folder of its own now, and the first version of
        # this looked for apps/inner.hibr while the file sat at
        # apps/Games/inner.hibr, so the column was blank for exactly
        # the entries it exists to mark.
        apps("--system", "remove", "-f", "apps/demo", env=ES)
        apps("install", "apps/demo", env=ES)
        apps("--system", "install", "apps/demo", env=ES)
        rc, out, err = apps("installed", env=ES)
        rc2, out2, err2 = apps("installed", "-j", env=ES)
        j2 = json.loads(out2)["installed"]
        check("and one that was yours before the administrator installed "
              "is named defunct, with what to do about it",
              rc == 0 and "defunct" in out and "catalogue remove" in out
              and j2["apps/demo"]["defunct"] == "1",
              (out, j2.get("apps/demo")))

        # And `update` has to *notice* a move on its own. An entry can
        # change folder without changing version -- `dir` arrived in
        # 0.99.195 and put every application in one, same bytes, new
        # path -- so an update that compares versions alone leaves it
        # where it was for ever. It shipped that way: twenty-one
        # applications stayed flat on the owner's own machine while the
        # index said they belonged in four folders. Here the state's
        # version is left matching the index, so only the path can
        # trigger it.
        inner_g = os.path.join(DW, "hibr", "apps", "Games", "inner.hibr")
        inner_f = os.path.join(DW, "hibr", "apps", "inner.hibr")
        st = json.load(open(os.path.join(DW, "hibr", "apps.json")))
        st["installed"]["apps/inner"]["paths"] = {"0": "apps/inner.hibr"}
        json.dump(st, open(os.path.join(DW, "hibr", "apps.json"), "w"))
        os.rename(inner_g, inner_f)
        rc, out, err = apps("update", env=EW)
        check("`update` moves an entry whose folder changed even though "
              "its version did not",
              rc == 0 and "moves to" in out
              and os.path.exists(inner_g) and not os.path.exists(inner_f),
              (rc, out, err))
    else:
        for name in ("and installs from a signed one, into the module directory",
                     "a module built for another machine is named and declined",
                     "and one built for another module ABI as well",
                     "a signature by a key this does not pin is not a signature",
                     "a module an app needs is fetched first, and the app says "
                     "which app wanted it",
                     "and the state remembers which app it was fetched for",
                     "a module built for another machine is not listed, and "
                     "`info` still says why",
                     "an entry lands in the folder the index names, and a "
                     "folder that climbs is dropped rather than followed",
                     "and an app that moves into a folder leaves no copy "
                     "behind at the path it used to have",
                     "purge lists nothing while the app that needed the "
                     "module is still installed",
                     "and lists it once that app is gone, saying which app "
                     "it was fetched for",
                     "asked with no terminal to ask on it refuses and names "
                     "the flag, rather than hanging on a read that cannot "
                     "return",
                     "and -y takes it away",
                     "a module installed by name is never purged, however "
                     "little needs it",
                     "`update` moves an entry whose folder changed even "
                     "though its version did not",
                     "--system installs into the machine's own scope and "
                     "leaves the person's alone",
                     "and each scope lists its own and says which it is, "
                     "since /var/lib is not where anybody would look",
                     "an unsigned catalogue is refused at system scope, "
                     "where the same script is only warned about at user "
                     "scope",
                     "a copy of your own is refused once the machine has "
                     "one, since the machine's is read first and yours "
                     "could not run",
                     "and one that was yours before the administrator "
                     "installed is named defunct, with what to do about "
                     "it"):
            rc, out, err = apps("install", "mods/greet", env=E221)
            check(name + " [no gpg here: the refusal says so]",
                  rc != 0 and "no gpg" in err, (rc, err))

    # --- a copy of the catalogue on this machine (Gitea #649) ----------
    #
    # `--from DIR` reads a folder laid out as the catalogue is served --
    # index.json, index.json.asc, bundles/ -- for an image built with no
    # network. Only the read differs from a fetch, so every refusal a
    # fetched catalogue gets is checked again here against the folder:
    # the signature, the sha256, the module rule, the paths. The run that
    # proves nothing is fetched is in a network namespace of its own,
    # mapped to this same user (as root the shell would load modules only
    # from the compiled-in folder, and --system would not be the
    # scratch-root case it is here).
    UNSHARE = shutil.which("unshare")
    if UNSHARE and subprocess.run([UNSHARE, "-n", "--map-current-user", "true"],
                                  capture_output=True).returncode != 0:
        UNSHARE = None
    FROM_NAMES = [
        "--from installs from a signed copy with no network at all, and "
        "records the version in the ledger",
        "and the same install with no --from cannot reach anything there",
        "a second install of the same version changes nothing: the ledger "
        "and the file are byte for byte what they were",
        "and update from the same copy has nothing to do",
        "update from a newer copy installs the newer version",
        "a bundle changed after the index was signed is refused, and "
        "nothing is written",
        "a copy with no signature: a script installs with a warning",
        "and is refused under --verified, for a script as for a module",
        "a signature that does not check out is refused under --verified",
        "and so is one by a key this does not pin",
        "a module from an unsigned copy is refused without --verified",
        "an address on the network in a copy's index is refused, not fetched",
        "and a path that climbs out of the copy is refused, not read",
        "--system --from --verified installs into the machine's scope and "
        "records it there",
        "a non-root --system --from refuses rather than dropping --from on "
        "the way through the root helper",
        "--from leaves the fetched index's cache alone and nothing of its "
        "own behind",
    ]
    if GPG:
        FROMS = os.path.join(D, "from")

        def fcopy(tag, entries, sign=True, files=None):
            """A copy of a catalogue in FROMS/tag: its index from entries,
            each file in files under bundles/, signed by the suite's key."""
            root = os.path.join(FROMS, tag)
            for rel, data in (files or {}).items():
                p = os.path.join(root, rel)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                open(p, "wb").write(data)
            os.makedirs(root, exist_ok=True)
            ix = os.path.join(root, "index.json")
            open(ix, "w").write(json.dumps({"entries": entries}, indent=1))
            if sign:
                subprocess.run([GPG, "--batch", "--yes", "--pinentry-mode",
                                "loopback", "--passphrase", "", "--local-user",
                                FP, "--armor", "--detach-sign", "-o",
                                ix + ".asc", ix],
                               env=dict(os.environ, GNUPGHOME=GH),
                               capture_output=True)
            return root

        def fent(name, ver, rel, data, kind="apps"):
            return {"title": name.title(), "version": ver, "kind": kind,
                    "name": name, "bundle": rel,
                    "sha256": hashlib.sha256(data).hexdigest()}

        FAPP = APP.replace(b"demo", b"fromapp")
        FAPP2 = FAPP.replace(b"hello", b"hello, newer")
        FENT = {"apps/fromapp": fent("fromapp", "1.0", "bundles/fromapp.hibr", FAPP)}
        F1 = fcopy("one", FENT, files={"bundles/fromapp.hibr": FAPP})
        FD = os.path.join(HOME, "dfrom")
        FC = os.path.join(HOME, "cfrom")
        # No URL a fetch could use, and the suite's own key.
        EF = dict(E221S, XDG_DATA_HOME=FD, XDG_CACHE_HOME=FC,
                  HIBR_APPS_URL="http://127.0.0.1:%d/index221.json" % PORT)

        def appsoff(*args, env=None):
            """apps(), with no network where unshare can give it none."""
            if not UNSHARE:
                return apps(*args, env=env)
            os.makedirs(TMP, exist_ok=True)
            e = dict(os.environ, XDG_CONFIG_HOME=CONF, XDG_DATA_HOME=DATA,
                     XDG_CACHE_HOME=CACHE, HIBR_APPS_URL=URL,
                     HIBR_MODPATH=tree("build/mods"), TMPDIR=TMP)
            e.pop("HIBR_HOLD", None)
            e.update(env or {})
            r = subprocess.run([UNSHARE, "-n", "--map-current-user", sx.HIBR,
                                APPS] + list(args), capture_output=True,
                               text=True, env=e, timeout=120)
            return r.returncode, r.stdout, r.stderr

        FPLACED = os.path.join(FD, "hibr", "apps", "fromapp.hibr")
        FLEDGER = os.path.join(FD, "hibr", "apps.json")
        rc, out, err = appsoff("install", "--from", F1, "--verified",
                               "apps/fromapp", env=EF)
        st = json.load(open(FLEDGER)) if os.path.exists(FLEDGER) else {}
        check(FROM_NAMES[0] + ("" if UNSHARE else
                               " [no unshare here: run with the network]"),
              rc == 0 and os.path.exists(FPLACED)
              and open(FPLACED, "rb").read() == FAPP
              and st.get("installed", {}).get("apps/fromapp", {})
                    .get("version") == "1.0"
              and "not verified" not in out + err, (rc, out, err))
        if UNSHARE:
            # The control: the namespace really has no route, so the
            # pass above is the folder's and not the server's.
            rc, out, err = appsoff("install", "apps/demo", env=dict(
                EF, XDG_DATA_HOME=os.path.join(HOME, "dfromctl"),
                XDG_CACHE_HOME=os.path.join(HOME, "cfromctl")))
            check(FROM_NAMES[1], rc != 0 and "could not be fetched" in err,
                  (rc, out, err))
        else:
            check(FROM_NAMES[1] + " [no unshare here: not checked]", True)
        before = (open(FLEDGER, "rb").read(), open(FPLACED, "rb").read(),
                  os.stat(FPLACED).st_ino)
        rc, out, err = appsoff("install", "--from", F1, "--verified",
                               "apps/fromapp", env=EF)
        after = (open(FLEDGER, "rb").read(), open(FPLACED, "rb").read(),
                 os.stat(FPLACED).st_ino)
        check(FROM_NAMES[2], rc == 0 and before[:2] == after[:2],
              (rc, out, err, before[0], after[0]))
        rc, out, err = appsoff("update", "--from", F1, "--verified", env=EF)
        check(FROM_NAMES[3], rc == 0 and "everything is up to date" in out
              and open(FPLACED, "rb").read() == FAPP, (rc, out, err))
        F2 = fcopy("two", {"apps/fromapp": fent("fromapp", "1.1",
                                                "bundles/fromapp.hibr", FAPP2)},
                   files={"bundles/fromapp.hibr": FAPP2})
        rc, out, err = appsoff("update", "--verified", "--from=" + F2, env=EF)
        st = json.load(open(FLEDGER))
        check(FROM_NAMES[4], rc == 0 and "1.0 -> 1.1" in out
              and open(FPLACED, "rb").read() == FAPP2
              and st["installed"]["apps/fromapp"]["version"] == "1.1",
              (rc, out, err))

        # Refusals, each into a data folder of its own so nothing earlier
        # can make an absence pass.
        def fresh(tag):
            return dict(EF, XDG_DATA_HOME=os.path.join(HOME, "dfr-" + tag),
                        XDG_CACHE_HOME=os.path.join(HOME, "cfr-" + tag))

        def placed(tag, *p):
            return os.path.exists(os.path.join(HOME, "dfr-" + tag, "hibr", *p))

        FT = fcopy("tamper", FENT, files={"bundles/fromapp.hibr": FAPP})
        open(os.path.join(FT, "bundles", "fromapp.hibr"), "ab").write(b"# x\n")
        rc, out, err = appsoff("install", "--from", FT, "--verified",
                               "apps/fromapp", env=fresh("t"))
        check(FROM_NAMES[5], rc != 0 and "is not what its index describes" in err
              and not placed("t", "apps", "fromapp.hibr"), (rc, out, err))

        FU = fcopy("unsigned", dict(FENT, **{"mods/greet": dict(
            fent("greet", "1.3", "bundles/greet.so", SOBYTES, "mods"),
            arch=ARCH, abi=ABI)}), sign=False,
            files={"bundles/fromapp.hibr": FAPP, "bundles/greet.so": SOBYTES})
        rc, out, err = appsoff("install", "--from", FU, "apps/fromapp",
                               env=fresh("u"))
        check(FROM_NAMES[6], rc == 0 and "not verified" in out
              and placed("u", "apps", "fromapp.hibr"), (rc, out, err))
        rc, out, err = appsoff("install", "--from", FU, "--verified",
                               "apps/fromapp", env=fresh("uv"))
        check(FROM_NAMES[7], rc != 0 and "--verified" in err
              and "no signature" in err
              and not placed("uv", "apps", "fromapp.hibr"), (rc, out, err))
        FB = fcopy("badsig", FENT, files={"bundles/fromapp.hibr": FAPP})
        with open(os.path.join(FB, "index.json"), "a") as f:
            f.write("\n")
        rc, out, err = appsoff("install", "--from", FB, "--verified",
                               "apps/fromapp", env=fresh("b"))
        check(FROM_NAMES[8], rc != 0 and "--verified" in err
              and "does not check out" in err
              and not placed("b", "apps", "fromapp.hibr"), (rc, out, err))
        rc, out, err = appsoff("install", "--from", F1, "--verified",
                               "apps/fromapp",
                               env=dict(fresh("k"), HIBR_APPS_KEYFP="0" * 40))
        check(FROM_NAMES[9], rc != 0 and "--verified" in err
              and not placed("k", "apps", "fromapp.hibr"), (rc, out, err))
        rc, out, err = appsoff("install", "--from", FU, "mods/greet",
                               env=fresh("m"))
        check(FROM_NAMES[10], rc != 0 and "cannot verify" in err
              and not placed("m", "mods", "greet.so"), (rc, out, err))

        FN = fcopy("net", {"apps/fromapp": dict(FENT["apps/fromapp"], bundle=
            "http://127.0.0.1:%d/bundles/demo.hibr" % PORT)},
            files={"bundles/fromapp.hibr": FAPP})
        rc, out, err = appsoff("install", "--from", FN, "apps/fromapp",
                               env=fresh("n"))
        check(FROM_NAMES[11], rc != 0 and "from the network" in err
              and "--from" in err and not placed("n", "apps", "fromapp.hibr"),
              (rc, out, err))
        # A file outside the copy with the right hash: refused because of
        # where it is, not because of what it holds.
        open(os.path.join(FROMS, "outside.hibr"), "wb").write(FAPP)
        FX = fcopy("climb", {"apps/fromapp": dict(FENT["apps/fromapp"],
                                                  bundle="../outside.hibr")})
        rc, out, err = appsoff("install", "--from", FX, "apps/fromapp",
                               env=fresh("x"))
        check(FROM_NAMES[12], rc != 0 and "leaves" in err
              and not placed("x", "apps", "fromapp.hibr"), (rc, out, err))

        FSYS = os.path.join(HOME, "fromsys")
        rc, out, err = appsoff("--system", "install", "--from", F1,
                               "--verified", "apps/fromapp",
                               env=dict(fresh("s"), HIBR_SYSDIR=FSYS))
        sst = os.path.join(FSYS, "apps.json")
        sst = json.load(open(sst)) if os.path.exists(sst) else {}
        check(FROM_NAMES[13], rc == 0
              and open(os.path.join(FSYS, "apps", "fromapp.hibr"),
                       "rb").read() == FAPP
              and sst.get("installed", {}).get("apps/fromapp", {})
                     .get("version") == "1.0"
              and not placed("s", "apps", "fromapp.hibr"), (rc, out, err))

        RO2 = os.path.join(HOME, "rofrom")
        os.makedirs(RO2, exist_ok=True)
        os.chmod(RO2, 0o555)
        PKF = pkfake(HOME, "pkfrom", os.path.join(HOME, "pkfrom", "hibr-catalogue"))
        try:
            rc, out, err = apps("--system", "install", "--from", F1,
                                "--verified", "apps/fromapp",
                                env=dict(fresh("r"), HIBR_SYSDIR=RO2,
                                         PATH=PKF + ":" + os.environ["PATH"]))
            check(FROM_NAMES[14], rc != 0 and "pkexec" not in out
                  and "root helper" in err
                  and not os.path.exists(os.path.join(RO2, "apps")),
                  (rc, out, err))
        finally:
            os.chmod(RO2, 0o755)

        # The fetched index's cache is the URL's; a run from a copy reads
        # into a folder of its own and takes it away at the end.
        CC = os.path.join(HOME, "cfr-cache")
        os.makedirs(os.path.join(CC, "hibr"), exist_ok=True)
        open(os.path.join(CC, "hibr", "index.json"), "w").write("{}")
        rc, out, err = appsoff("list", "--from", F1, env=dict(
            fresh("c"), XDG_CACHE_HOME=CC))
        check(FROM_NAMES[15], rc == 0 and "fromapp" in out
              and open(os.path.join(CC, "hibr", "index.json")).read() == "{}"
              and sorted(os.listdir(os.path.join(CC, "hibr"))) == ["index.json"],
              (rc, out, err, os.listdir(os.path.join(CC, "hibr"))))
    else:
        for name in FROM_NAMES:
            rc, out, err = apps("install", "--from", WWW, "--verified",
                                "apps/demo", env=E221)
            check(name + " [no gpg here: --verified refuses]",
                  rc != 0 and "--verified" in err
                  and ("no gpg" in err or "no signature" in err), (rc, err))
    # Without --from a path is not a catalogue: an index address set to a
    # folder would read it past every refusal --from makes.
    rc, out, err = apps("install", "apps/demo",
                        env=dict(E221, HIBR_APPS_URL=os.path.join(WWW, "index.json")))
    check("an index address that is a path is refused without --from",
          rc != 0 and "--from" in err, (rc, out, err))

    # The package is the floor every desktop stands on, and neither verb
    # could see it: the catalogue is a ledger of what it *placed*, the
    # package is nobody's install, so `list` marked a theme sitting in
    # /usr/share/hibr/desktop as one you did not have. Reported from a
    # real desktop whose four shipped themes and twelve shipped colours
    # all read as missing, with `installed` showing only apps -- which
    # read as the scope work never having been done (Gitea #254).
    #
    # `cat_deskdir` honours $HIBR_DESKTOP, so a scratch tree is the whole
    # fixture -- holding the kind's **own** extension, since `cat_shipped`
    # globs `themes/<name>.json`.
    #
    # In a scope of its own, deliberately: by this point in the suite the
    # shared ledger has entries, and a check that happened to name one of
    # them would be asserting about `installed` rather than about
    # `shipped`.
    SHIP = os.path.join(D, "shipped")
    FRESH = os.path.join(D, "freshscope")
    os.makedirs(os.path.join(SHIP, "themes"), exist_ok=True)
    open(os.path.join(SHIP, "themes", "plain.json"), "w").write("{}\n")
    ES = {"HIBR_DESKTOP": SHIP, "XDG_DATA_HOME": FRESH,
          "XDG_CONFIG_HOME": FRESH}
    rc, out, err = apps("list", env=ES)
    rows = lsrows(out, "themes/plain")
    check("a theme the package ships reads `shipped` in list, rather than "
          "as one you do not have",
          rc == 0 and len(rows) == 1 and rows[0].rstrip().endswith("shipped"),
          (rc, rows, err))
    rows = lsrows(out, "themes/picture")
    check("and one the package does not ship still shows its version alone",
          len(rows) == 1 and rows[0].rstrip().endswith("1.0"), rows)
    # And `installed` shows it, which is the half that matters: the
    # question a person types this to ask is "what do I have", and
    # answering it with the ledger alone -- twenty-one apps, on a desktop
    # carrying thirty panes, twelve colours, four themes and six savers
    # that the package shipped -- is not half an answer but a misleading
    # one. The scope column is what keeps ownership honest: `remove`
    # still refuses what the catalogue did not place.
    rc, out, err = apps("installed", env=ES)
    rows = lsrows(out, "themes/plain")
    check("`installed` shows a shipped thing too, marked shipped, because "
          "what you have is what the question means",
          rc == 0 and len(rows) == 1 and "shipped" in rows[0], (rc, out))
    # The footer says what cannot be removed and no longer explains what
    # `shipped` means: the word already says it, and spelling it out on
    # every row read as the kind being printed twice ("savers/pipes 1.0
    # savers shipped came with hibr").
    check("and counts what it did not place and cannot remove",
          "1 more is shipped or system-wide" in out, out)
    rc, out, err = apps("remove", "themes/plain", env=ES)
    check("removing one it did not place is still refused, so showing it "
          "costs no ownership",
          rc != 0, (rc, out, err))

    # A running desktop is told when something changed, so what was placed
    # is on its menus at once (Gitea #267): after any verb that wrote the
    # state, `rescan` goes to every control socket in the account's own
    # folder, and a verb that only reads sends nothing. A stand-in socket
    # records what arrives; `desktop` on PATH is this tree's client, since
    # the installed one may be older.
    import socket
    import threading
    tbin = os.path.join(D, "tellbin")
    os.makedirs(tbin, exist_ok=True)
    open(os.path.join(tbin, "desktop"), "w").write(
        '#!/bin/sh\n[ "$1" = ctl ] && shift\nexec %s %s "$@"\n'
        % (sx.HIBR, tree("programs/desktop/lib/ctl.hibr")))
    os.chmod(os.path.join(tbin, "desktop"), 0o755)
    cdir = os.path.join(TMP, "hibr-ctl-%d" % os.getuid())
    os.makedirs(cdir, mode=0o700, exist_ok=True)
    cpath = os.path.join(cdir, "other.ctl")
    told = []
    ls = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    ls.bind(cpath)
    ls.listen(4)

    def tellserve():
        while True:
            try:
                c, _ = ls.accept()
            except OSError:
                return
            with c:
                told.append(c.makefile().readline().strip())
                c.sendall(b'{"ok":true,"added":0,"removed":0,"changed":0}\n')

    threading.Thread(target=tellserve, daemon=True).start()
    TELL = {"PATH": tbin + ":" + os.environ["PATH"]}
    apps("remove", "apps/demo", env=TELL)
    del told[:]
    rc, out, err = apps("install", "apps/demo", env=TELL)
    check("an install tells every running desktop to read its folders again",
          rc == 0 and told == ['{"op":"rescan"}'], (rc, told, out, err))
    rc, out, err = apps("list", env=TELL)
    check("and a verb that only reads tells nobody anything",
          rc == 0 and told == ['{"op":"rescan"}'], (rc, told))
    rc, out, err = apps("remove", "apps/demo", env=TELL)
    check("and a removal tells them too",
          rc == 0 and told == ['{"op":"rescan"}'] * 2, (rc, told, out, err))
    ls.close()
    os.unlink(cpath)


    # Bundles and `# needs:` (Gitea #392). A bundle is an entry with no file
    # of its own -- a list of members installed together -- and an entry's
    # `needs` are installed before it. The shapes are the real ones: a menu
    # bar item, the pane that acts through it, and the bundle of the two.
    MBAR = (b"#!/usr/bin/env hibr\n# spk -- a bar item, for the suite.\n"
            b"app spk \"A bar item\" 1.0\n")
    SPANE = (b"#!/usr/bin/env hibr\n# spkpane -- its pane.\n#\n"
             b"# needs: menubar/spk\n"
             b"app spkpane \"Its pane\" 3.0\n")
    OLDPANE = SPANE.replace(b"# needs: menubar/spk\n",
                            b"# part: control-panel/spk-watch.hibr\n").replace(
                                b"3.0", b"2.0")
    SSTRIP = b"#!/usr/bin/env hibr\n# spkstrip -- a strip module.\n"
    h_mbar = put("bundles/spk.hibr", MBAR)
    h_spane = put("bundles/spkpane.hibr", SPANE)
    h_opane = put("bundles/spkpane-2.hibr", OLDPANE)
    h_watch = put("bundles/spk-watch.hibr", MBAR)
    h_strip = put("bundles/spkstrip.hibr", SSTRIP)
    # An app that needs an open set of libraries by a pattern beside an
    # entry by name (Gitea #652): the entry is installed, and the pattern
    # installs nothing and is missing nothing.
    GAPP = (b"#!/usr/bin/env hibr\n# gapp -- sites of any number.\n"
            b"# needs: menubar/spk, lib/tsite-*\n"
            b"app gapp \"Sites\" 1.0\n")
    h_gapp = put("bundles/gapp.hibr", GAPP)
    E7 = {"entries": {
        "apps/gapp": {"title": "Sites", "version": "1.0", "kind": "apps",
                      "name": "gapp", "about": "sites of any number",
                      "needs": "menubar/spk, lib/tsite-*",
                      "bundle": "bundles/gapp.hibr", "sha256": h_gapp},
        "menubar/spk": {"title": "Speaker", "version": "1.0", "kind": "menubar",
                        "name": "spk", "about": "a bar item",
                        "bundle": "bundles/spk.hibr", "sha256": h_mbar},
        "control-panel/spkpane": {"title": "Sound", "version": "3.0",
                                  "kind": "control-panel", "name": "spkpane",
                                  "about": "its pane", "needs": "menubar/spk",
                                  "bundle": "bundles/spkpane.hibr",
                                  "sha256": h_spane},
        "control-strip/spkstrip": {"title": "Strip", "version": "1.0",
                                   "kind": "control-strip", "name": "spkstrip",
                                   "about": "a strip module",
                                   "bundle": "bundles/spkstrip.hibr",
                                   "sha256": h_strip},
        "bundles/spk": {"title": "Sound", "kind": "bundles", "name": "spk",
                        "about": "the speaker and its pane",
                        "members": "menubar/spk control-panel/spkpane"},
        "bundles/nested": {"title": "Nested", "kind": "bundles",
                           "name": "nested", "about": "a bundle of a bundle",
                           "members": "bundles/spk"},
    }}
    E7B = json.loads(json.dumps(E7))
    E7B["entries"]["bundles/spk"]["members"] += " control-strip/spkstrip"
    E7OLD = {"entries": {"control-panel/spkpane": {
        "title": "Sound", "version": "2.0", "kind": "control-panel",
        "name": "spkpane", "about": "its pane, with its watcher a part",
        "bundle": "bundles/spkpane-2.hibr", "sha256": h_opane,
        "parts": [{"kind": "control-panel", "as": "spk-watch.hibr",
                   "path": "bundles/spk-watch.hibr", "sha256": h_watch}]}}}
    put("index7.json", json.dumps(E7, indent=1))
    put("index7b.json", json.dumps(E7B, indent=1))
    put("index7old.json", json.dumps(E7OLD, indent=1))

    def e7(tag, ix="index7.json"):
        return {"HIBR_APPS_URL": "http://127.0.0.1:%d/%s" % (PORT, ix),
                "XDG_CACHE_HOME": os.path.join(HOME, "c7" + tag),
                "XDG_DATA_HOME": os.path.join(HOME, "d7" + tag)}

    def d7(tag, *p):
        return os.path.join(HOME, "d7" + tag, "hibr", *p)

    def st7(tag):
        f = d7(tag, "apps.json")
        if not os.path.exists(f):
            f = os.path.join(HOME, "d7" + tag, "hibr", "catalogue.json")
        try:
            return json.load(open(f)).get("installed", {})
        except (OSError, ValueError):
            return {}

    rc, out, err = apps("install", "gapp", env=e7("g"))
    check("an app whose needs hold a pattern installs, with the entry it "
          "names, and nothing for the pattern",
          rc == 0 and os.path.exists(d7("g", "apps", "gapp.hibr"))
          and os.path.exists(d7("g", "menubar", "spk.hibr"))
          and not os.path.exists(d7("g", "lib")) and "Nothing was installed" not in out + err,
          (rc, out, err))
    rc, out, err = apps("install", "spk", env=e7("a"))
    check("installing a bundle by its bare name installs each of its members "
          "as itself, the bar item before the pane that needs it",
          rc == 0 and os.path.exists(d7("a", "menubar", "spk.hibr"))
          and os.path.exists(d7("a", "control-panel", "spkpane.hibr")),
          (rc, out, err))
    rc, out, err = apps("list", "-j", env=e7("a"))
    try:
        ent = json.loads(out)["entries"]["bundles/spk"]
    except (ValueError, KeyError):
        ent = {}
    check("and list says the bundle is there, from its members, with the "
          "members named for the window",
          ent.get("where") == "installed"
          and ent.get("members") == "menubar/spk control-panel/spkpane",
          (out[:400], err))

    rc, out, err = apps("info", "bundles/spk", env=e7("a"))
    check("info names a bundle's members by title and what each is, with its id",
          rc == 0 and "Speaker, a menu bar item (menubar/spk)" in out
          and "Sound, a Control Panel pane (control-panel/spkpane)" in out,
          (rc, out, err))
    rc, out, err = apps("install", "control-panel/spkpane", env=e7("b"))
    check("an entry installed on its own brings what it needs first",
          rc == 0 and os.path.exists(d7("b", "menubar", "spk.hibr"))
          and os.path.exists(d7("b", "control-panel", "spkpane.hibr")),
          (rc, out, err))

    rc, out, err = apps("remove", "spk", env=e7("a"))
    check("removing a bundle with no terminal to ask on refuses, names what "
          "it would take, and takes nothing",
          rc != 0 and "-y" in err and "menubar/spk" in err
          and os.path.exists(d7("a", "menubar", "spk.hibr")), (rc, out, err))
    rc, out, err = apps("remove", "-y", "spk", env=e7("a"))
    check("and with -y it takes its members with it",
          rc == 0 and not os.path.exists(d7("a", "menubar", "spk.hibr"))
          and not os.path.exists(d7("a", "control-panel", "spkpane.hibr"))
          and "bundles/spk" not in st7("a"), (rc, out, err, st7("a")))

    apps("install", "bundles/spk", env=e7("c"))
    rc, out, err = apps("remove", "-k", "spk", env=e7("c"))
    check("with -k the bundle goes and its members stay",
          rc == 0 and os.path.exists(d7("c", "menubar", "spk.hibr"))
          and "bundles/spk" not in st7("c"), (rc, out, err))

    apps("install", "bundles/spk", env=e7("d"))
    rc, out, err = apps("update", env=e7("d", "index7b.json"))
    check("update installs a member the catalogue has added to a bundle "
          "since it was installed",
          rc == 0 and os.path.exists(d7("d", "control-strip", "spkstrip.hibr")),
          (rc, out, err))
    apps("install", "bundles/spk", env=e7("e"))
    apps("remove", "control-panel/spkpane", env=e7("e"))
    rc, out, err = apps("update", env=e7("e"))
    check("and does not put back a member somebody took away by hand",
          rc == 0 and not os.path.exists(d7("e", "control-panel", "spkpane.hibr")),
          (rc, out, err))

    # The upgrade from 0.99.349, where each hardware pane carried its
    # watcher as a part: update must bring the bar item the pane now needs
    # and take the old part away, so the desktop has one speaker, not two.
    rc0, out0, err0 = apps("install", "control-panel/spkpane",
                           env=e7("f", "index7old.json"))
    had = os.path.exists(d7("f", "control-panel", "spk-watch.hibr"))
    rc, out, err = apps("update", env=e7("f"))
    rcl, outl, errl = apps("list", "-j", env=e7("f"))
    try:
        wf = json.loads(outl)["entries"]["bundles/spk"].get("where")
    except (ValueError, KeyError):
        wf = None
    check("a pane installed with its watcher as a part updates to the bar "
          "item it needs, the old part taken away, and reads as the bundle",
          rc0 == 0 and had and rc == 0
          and os.path.exists(d7("f", "menubar", "spk.hibr"))
          and not os.path.exists(d7("f", "control-panel", "spk-watch.hibr"))
          and wf == "installed", (rc0, err0, rc, out, err, wf))

    rc, out, err = apps("install", "bundles/nested", env=e7("g"))
    check("a bundle that lists another bundle is refused",
          rc != 0 and "not other bundles" in err, (rc, out, err))

finally:
    srv.terminate()
    srv.wait()
    shutil.rmtree(D, True)

report(185)
