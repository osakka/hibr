#!/usr/bin/env python3
"""Every installable thing, in the scopes the catalogue actually puts it.

    python3 tests/scopes.py

The catalogue installs a desktop file into a person's own data folder, and
that folder is read *before* the shipped copy (ADR 0045). Nothing had ever
started a desktop that way: tests/appmgr.py installs files and checks they
landed, and every other suite runs the shipped tree, where apps/ and lib/
are siblings and a path built from a file's own location happens to be
right. So Calendar installed from the catalogue replaced a working app with
one that could not load, and the owner's desktop came up on
`source: .../apps/../lib/pim.hibr: No such file or directory` (Gitea #262).

This starts the desktop in each arrangement that can exist, and fails on
any shell error any of them prints -- naming which installable it was:

  * **platform only**: the core and the two frameworks every pane and
    every saver build on, and nothing else at all. The strictest case, and
    the answer to "what if nothing was installed?".
  * **as shipped**: what the package installs, which is every fresh
    install -- the files `tools/ships.hibr` names, copied out of the tree
    the way `make install` copies them, so this cannot drift from the
    package (Gitea #271).
  * **each installable alone**, with the parts it brings and nothing else,
    in an otherwise empty data folder over the platform: loaded, and then used -- an application launched, a pane
    opened in the Control Panel, a saver started -- because a missing
    dependency bites in a callback, not while a file is being read. This
    is what catches one installable that only works because another
    happened to be there.
  * **everything over the shipped desktop**: every installable copied into
    the data folder, shadowing the shipped copies, which is the
    arrangement the owner's own desktop was in.

What is installable is read from the tree and the catalogue's own kinds,
so a new application, pane, strip module or saver is covered with no edit
here. An application that uses the web module is loaded but not launched:
launching it starts Chromium and reaches the real network, which no suite
does unasked.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen as sx
from screen import Term, check, report, load, tree, press, release

DESK = tree("programs/desktop")
MOD = tree("build/mods/console.so")
SRC = open(tree("programs/catalogue.hibr")).read()
KINDS = sorted(k for k, e in re.findall(
    r"\[([a-z-]+)\]=(\S+)",
    re.search(r"declare -gA CAT_KEXT=\((.*?)\n\)", SRC, re.S).group(1))
    if e == ".hibr")
APP = re.compile(r"\bdt_app\s+([a-z][a-z0-9_]*)\b")
PANE = re.compile(r"\bcp_pane\s+([a-z][a-z0-9_]*)\b")
SAVER = re.compile(r"\bsv_saver\s+([a-z][a-z0-9_]*)\b")
D = tempfile.mkdtemp(prefix="hibr-scopes-")


def platform(path):
    for l in open(path, errors="replace"):
        if not l.startswith("#"):
            return False
        if l.startswith("# platform:"):
            return True
    return False


def installables():
    out = []
    for k in KINDS:
        base = os.path.join(DESK, k)
        for dp, _, fs in os.walk(base):
            for f in sorted(fs):
                if f.endswith(".hibr"):
                    p = os.path.join(dp, f)
                    out.append((k, os.path.relpath(p, base), p))
    return sorted(out)


ITEMS = installables()
# What some entry needs is still an entry of its own -- the speaker can be
# installed without its pane -- so it is run alone as well.
NEEDED = {os.path.join(DESK, m.group(1) + ".hibr")
          for _, _, p in ITEMS for l in open(p, errors="replace")
          for m in [re.match(r"#\s*needs:\s*(\S+)", l)] if m}
PLAT = [(k, r, p) for k, r, p in ITEMS if platform(p)]
INST = [(k, r, p) for k, r, p in ITEMS if not platform(p)]


def parts(p):
    """What an entry brings with it: its `# part:` lines, as (kind, rel,
    path). A part goes where its owner goes (ADR 0047), and the catalogue
    installs it with it -- so an entry "alone" is the entry and its parts.
    And what it `# needs:` (Gitea #392), which the catalogue installs
    before it, so "alone" includes that too."""
    out = []
    for l in open(p, errors="replace"):
        m = re.match(r"#\s*part:\s*(\S+)", l)
        n = re.match(r"#\s*needs:\s*(\S+)", l)
        if n:
            k, _, r = n.group(1).partition("/")
            q = os.path.join(DESK, k, r + ".hibr")
            if os.path.exists(q):
                out.append((k, r + ".hibr", q))
            continue
        if m:
            k, _, r = m.group(1).partition("/")
            q = os.path.join(DESK, k, r)
            if os.path.exists(q):
                out.append((k, r, q))
    return out


PARTOF = {q for _, _, p in INST for _, _, q in parts(p)
          if q not in NEEDED}
ENTRIES = [(k, r, p) for k, r, p in INST if p not in PARTOF]

# The platform on its own, at the places the scans look: a folder per kind
# holding only the files that say `# platform:` of themselves.
PLATDIR = os.path.join(D, "platform")
for k, r, p in PLAT:
    os.makedirs(os.path.dirname(os.path.join(PLATDIR, k, r)), exist_ok=True)
    shutil.copy(p, os.path.join(PLATDIR, k, r))


def session(dirs, after=""):
    """A session that scans exactly `dirs` -- {kind: [folder, ...]} on top
    of the person's own scopes the window manager already lists -- and
    then runs `after` once the desktop is open."""
    s = [load(MOD), ". %s" % os.path.join(DESK, "desktop.hibr")]
    for k, var, scan in (("apps", "DT_APPDIRS", "dt_apps"),
                         ("system", "DT_SYSDIRS", "dt_sysapps"),
                         ("menubar", "DT_BARDIRS", "dt_menubar"),
                         ("control-panel", "CP_PANEDIRS",
                          "command -v cp_panes > /dev/null && cp_panes"),
                         ("control-strip", "CS_MODDIRS", "cs_modules")):
        for d in dirs.get(k, []):
            s.append('%s+=("%s")' % (var, d))
        s.append(scan)
    s.append("dt_open || exit 1")
    if after:
        s.append(after)
    s.append("dt_run\ndt_close")
    return "\n".join(s) + "\n"


def start(name, text, data):
    """Run one session over a data folder of its own, and answer what it
    printed that was a shell error, and whether its bar was drawn."""
    home = os.path.join(D, "run-" + name)
    os.makedirs(home, exist_ok=True)
    path = os.path.join(home, "session.hibr")
    open(path, "w").write(text)
    before = len(sx.ERRS)
    t = Term(path, rows=40, cols=140, settle=1.5,
             env={"XDG_DATA_HOME": data,
                  "XDG_CONFIG_HOME": os.path.join(home, "config"),
                  "XDG_STATE_HOME": os.path.join(home, "state")})
    t.collect(0.8)
    sc = t.screen()
    bar = sc.row(0)
    t.close()
    return sx.ERRS[before:], "File" in bar or "Edit" in bar, sc


def place(data, k, r, p):
    """Put one installable where the catalogue would: <data>/hibr/<kind>/."""
    dst = os.path.join(data, "hibr", k, r)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy(p, dst)


def use(path, k):
    """What to do with an installable once the desktop is open, so its
    callbacks run and not only its top level: launch an application, open
    the Control Panel on a pane, start a saver. A strip module is drawn on
    every frame already."""
    text = open(path, errors="replace").read()
    if k in ("apps", "system"):
        m = APP.search(text)
        if m and not re.search(r"\bneed web\b", text):
            return "dt_launch %s" % m.group(1)
    if k == "control-panel":
        m = PANE.search(text)
        if m:
            return ("id := dt_launch panel && dt_has panel_goto && "
                    "panel_goto \"$id\" %s" % m.group(1))
    if k == "savers":
        m = SAVER.search(text)
        if m:
            return "DT_SAVER=%s\ndt_saverstart preview" % m.group(1)
    return ""


PLATDIRS = {k: [os.path.join(PLATDIR, k)] for k in set(k for k, _, _ in PLAT)}

# What the package installs, asked of the one tool that decides it.
SHIPDIR = os.path.join(D, "shipped")
for rel in subprocess.run([sx.HIBR, tree("tools/ships.hibr")], cwd=tree("."),
                          capture_output=True, text=True,
                          check=True).stdout.split():
    os.makedirs(os.path.dirname(os.path.join(SHIPDIR, rel)), exist_ok=True)
    shutil.copy(os.path.join(DESK, rel), os.path.join(SHIPDIR, rel))
SHIPPED = {k: [os.path.join(SHIPDIR, k)] for k in KINDS}

empty = os.path.join(D, "empty")
os.makedirs(empty)
errs, bar, sc = start("platform", session(PLATDIRS), empty)
check("a desktop with nothing installed but the platform starts, draws its "
      "bar and prints no error", bar and not errs, (errs[:3], sc))

errs, bar, sc = start("shipped", session(SHIPPED), empty)
check("a desktop as the package ships it starts and prints no error",
      bar and not errs, (errs[:3], sc))

broken = []
for k, r, p in ENTRIES:
    data = os.path.join(D, "alone", k, r.replace("/", "_"))
    os.makedirs(data, exist_ok=True)
    place(data, k, r, p)
    for pk, pr, pp in parts(p):
        place(data, pk, pr, pp)
    errs, bar, sc = start("alone-%s-%s" % (k, r.replace("/", "_")),
                          session(PLATDIRS, use(p, k)), data)
    # A saver that is running owns the whole screen, so there is no bar
    # to find: that it drew something at all is what says it ran.
    if k == "savers":
        bar = any(sc.row(i).strip() for i in range(sc.rows))
    ok = bar and not errs
    if not ok:
        broken.append("%s/%s" % (k, r))
    check("%s/%s installed alone over the platform loads and runs with no "
          "error" % (k, r), ok, (errs[:3], "bar drawn" if bar else sc))

everything = os.path.join(D, "everything")
for k, r, p in INST:
    place(everything, k, r, p)
errs, bar, sc = start("everything", session(SHIPPED), everything)
check("every installable over the shipped desktop, shadowing its copies, "
      "starts and prints no error", bar and not errs, (errs[:3], sc))

# --- picked up while it runs (Gitea #267) ---------------------------------
#
# One desktop, as the package ships it, over a data folder that starts
# empty, told to read its folders again the two ways it can be: over its
# control socket, which is what `catalogue` sends after a change, and by
# Refresh Desktop, which covers a file put there by hand. What it must do
# with each name -- load what is new, take off what has gone, and leave
# alone what changed, saying so -- is read from the menus and the bar,
# where a person would see it.
import threading

live = os.path.join(D, "live")
lhome = os.path.join(D, "run-live")
os.makedirs(lhome)
lpath = os.path.join(lhome, "session.hibr")
lctl = os.path.join(lhome, "ctl.sock")
open(lpath, "w").write(session(SHIPPED))
lt = Term(lpath, rows=40, cols=140, settle=1.5,
          env={"XDG_DATA_HOME": live, "DT_CTL": "1", "DT_CTLPATH": lctl,
               "XDG_CONFIG_HOME": os.path.join(lhome, "config"),
               "XDG_STATE_HOME": os.path.join(lhome, "state")})
lt.collect(0.5)


def lrescan():
    """Ask the desktop to read its folders again, as `catalogue` does, and
    answer what it said. Run beside the pty rather than before it, so a
    frame the desktop draws while answering is read and never blocks it."""
    got = {}

    def ask():
        r = subprocess.run([sx.HIBR, tree("programs/desktop/lib/ctl.hibr"),
                            "-S", lctl, "-j", '{"op":"rescan"}'],
                           capture_output=True, text=True, timeout=20)
        got["out"] = r.stdout.strip() or r.stderr.strip()

    th = threading.Thread(target=ask)
    th.start()
    while th.is_alive():
        lt.collect(0.1)
    lt.collect(0.3)
    return got.get("out", "")


def lmenu():
    """The hibr menu open, with Applications > Accessories open under it
    -- the probe below is placed as an accessory -- and every menu
    shut again after by a click on the bare desktop, which shuts however
    many are open. Escape would not do: once they are all shut it opens
    the bar again."""
    lt.keys([b"\x1b[21~", b"\x1b[B", b"\x1b[C", b"\x1b[C"])
    sc = lt.screen()
    lt.keys([press(30, 60), release(30, 60)])
    return sc


def lin(sc, title):
    """Whether the Accessories submenu shows `title`: in the rows it opens
    on, beside the Accessories row. Not anywhere on the screen, since the
    note a change raises names it too, at the right."""
    a = sc.find("Accessories")
    return a is not None and any(
        title in sc.row(r)[a[1]:a[1] + 40] for r in range(a[0], a[0] + 9))


def lsnake(sc):
    """Whether the menu shows the probe, Snake: an application the package
    does not ship, placed as an accessory so it opens beside the ones that
    do. Calculator ships, so it could not be the probe."""
    return lin(sc, "Snake")


SNAKE = os.path.join(DESK, "apps", "Games", "snake.hibr")
sc = lmenu()
check("a desktop as shipped lists its own applications and not one the "
      "catalogue has yet",
      lin(sc, "Calculator") and lin(sc, "Stickies") and not lsnake(sc), sc)
place(live, "apps", "Accessories/snake.hibr", SNAKE)
out = lrescan()
sc = lmenu()
check("an app placed while it runs is on the menu once it is told, with no "
      "restart, and the socket says one arrived",
      '"added":1' in out and lsnake(sc), (out, sc))

# Changed: a newer file at the same path. Not sourced again, so the menu
# keeps the title it was loaded with, and the bar says a restart is owed.
lsnakef = os.path.join(live, "hibr", "apps", "Accessories", "snake.hibr")
src = open(lsnakef).read().replace('"Snake"', '"Serpent"', 1)
open(lsnakef, "w").write(src)
out = lrescan()
sc = lmenu()
check("an app that changed on disk is not sourced again under the running "
      "desktop -- the menu keeps what was loaded -- and the bar asks for a "
      "restart",
      '"changed":1' in out and lsnake(sc)
      and sc.find("Serpent") is None and "↻" in sc.row(0), (out, sc))

# Gone: the file removed. Off the menu, and the socket says so.
os.unlink(lsnakef)
out = lrescan()
sc = lmenu()
check("an app removed while it runs leaves the menu once it is told, and the "
      "ones that ship stay on it",
      '"removed":1' in out and not lsnake(sc)
      and lin(sc, "Calculator"), (out, sc))

# A pane and a strip module, which their own owners read again.
os.makedirs(os.path.join(live, "hibr", "control-panel"), exist_ok=True)
open(os.path.join(live, "hibr", "control-panel", "probe.hibr"), "w").write(
    'command -v cp_pane > /dev/null && cp_pane probe "Probe Pane" "P"\n'
    'fn probe_rows(int w) { ret 0; }\n')
os.makedirs(os.path.join(live, "hibr", "control-strip"), exist_ok=True)
open(os.path.join(live, "hibr", "control-strip", "stprobe.hibr"), "w").write(
    'command -v cs_module > /dev/null && cs_module stprobe "Probe"\n'
    'fn stprobe_draw(int row, int col) { console put "$row" "$col" Probe; }\n'
    'fn stprobe_click(int row, int col) { :; }\n')
out = lrescan()
check("a Control Panel pane and a strip module placed while it runs are read "
      "too", '"added":2' in out, out)

# A menu bar item (Gitea #392), which the bar reads again: on the bar once
# told, and off it again, with whatever it ran stopped, when its file goes.
os.makedirs(os.path.join(live, "hibr", "menubar"), exist_ok=True)
mbp = os.path.join(live, "hibr", "menubar", "mbprobe.hibr")
open(mbp, "w").write(
    'dt_baritem mbprobe "MBPROBE"\n'
    'MBPT=0\n'
    'mbprobe_tick() { MBPT=$((MBPT + 1)); }\n'
    'dt_ticker mbprobe_tick\n')
out = lrescan()
lt.collect(0.3)
sc = lt.screen()
on = "MBPROBE" in sc.row(0)
os.unlink(mbp)
out2 = lrescan()
lt.collect(0.3)
sc2 = lt.screen()
check("a menu bar item placed while it runs is on the bar once it is told, "
      "and off it again once its file is gone",
      '"added":1' in out and on and '"removed":1' in out2
      and "MBPROBE" not in sc2.row(0), (out, out2, sc.row(0), sc2.row(0)))

# Refresh Desktop, for a file put there by hand: the same scan, from a key.
place(live, "apps", "Accessories/snake.hibr", SNAKE)
lt.keys([b"\x1b\x12"])
lt.collect(0.3)
sc = lmenu()
check("Refresh Desktop reads the folders again, for a file nothing "
      "announced -- and a name that went and came back is on the menu again "
      "without being sourced twice", lsnake(sc), sc)
lt.close()

print("%d installable files in %s, %d of them platform%s"
      % (len(ITEMS), " ".join(KINDS), len(PLAT),
         "; broken alone: " + " ".join(broken) if broken else ""))
shutil.rmtree(D, True)
report(len(ENTRIES) + 11)
# reads: programs mods
# reads: packaging
