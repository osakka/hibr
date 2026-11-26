#!/usr/bin/env python3
"""A window left undrawn because its app's _dirty says nothing changed must
not show a setting's old value. Since dt_set stopped forcing a whole frame
(ADR 0050, dt_onset), only a setting the desktop registers an effect for,
or one the frame's own signatures read, redraws every window; any other
kept setting a _draw reads has to be in its app's own _dirty.

The names are not listed here: every app with a _dirty and a _draw is read
with `inspect`, its _draw and what that calls in its own file, and in the
desktop's own files one call away, for the kept settings it reads that no
whole frame covers. Each is set with dt_set on a window whose cells have
settled, and what the test sees of that window on the screen -- its glyphs
and pens, never a count the desktop keeps -- has to change, and change
back when the value is put back. A name read that changes nothing a
settled window shows is exempt, with the reason; a name with neither a
value to try nor an exemption fails, so a new read cannot slip past.

    python3 tests/stale.py
"""
import collections, glob, json, os, re, shlex, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen
from screen import Term, check, report, load, tree, scratch

HERE = tree("programs/desktop")
WM = os.path.join(HERE, "desktop.hibr")
MODS = screen.MODS or tree("build/mods")
ENV = dict(os.environ, HIBR_MODPATH=MODS)


def hibr(code, *args):
    return subprocess.run([screen.HIBR, "-c", code, "x"] + list(args),
                          capture_output=True, text=True, env=ENV).stdout


def inspect(req, path):
    return json.loads(hibr('need inspect; inspect %s "$1" -j' % req, path))


# The settings the desktop keeps: its own list, and every dt_keep.
KEPT = set(hibr('. "$1"; printf "%s\\n" "${DT_KEEP[@]}"', WM).split())
FILES = sorted(glob.glob(HERE + "/**/*.hibr", recursive=True))
for f in FILES:
    for line in open(f, errors="replace"):
        m = re.search(r"\bdt_keep\s+([A-Z][A-Z0-9_ ]*)", line)
        if m:
            KEPT |= set(m.group(1).split())

# What redraws every window already: a setting whose effect is a whole frame
# (dt_onset ... dt_setwhole), and what dt_alone's look reads.
WHOLE = set()
wmtext = "".join(open(f).read() for f in glob.glob(HERE + "/wm/*.hibr"))
for m in re.finditer(r"^dt_onset ((?:\\\n|[^\n])*)$", wmtext, re.M):
    ws = m.group(1).replace("\\\n", " ").split()
    if ws[-1] == "dt_setwhole":
        WHOLE |= set(ws[:-1])
look = re.search(r'sig="\$DT_FACE.*?look=\$sig', open(HERE + "/wm/draw.hibr").read(), re.S)
WHOLE |= set(re.findall(r"\$(DT_[A-Z0-9_]+)", look.group(0)))

# Where each function of the desktop's own is defined, for the one step a
# _draw takes out of its file (dt_imgm, dt_wallimgmode).
PLATFORM = [f for f in FILES if "/wm/" in f or "/widgets/" in f or "/lib/" in f]
DEF = {}
for f in PLATFORM:
    for line in open(f, errors="replace"):
        m = re.match(r"^(?:fn )?([a-z_][a-z0-9_]*)\s*\(", line)
        if m:
            DEF.setdefault(m.group(1), f)
INSPECTED = {}


def facts(path):
    """A file's functions, and for each the calls it makes and the
    globals it reads."""
    if path not in INSPECTED:
        fns = {d["name"] for d in inspect("functions", path)["functions"]}
        calls, reads = collections.defaultdict(set), collections.defaultdict(set)
        for c in inspect("calls", path)["calls"]:
            if c.get("owner"):
                calls[c["owner"]].add(c["name"])
        for v in inspect("vars", path)["vars"]:
            if v.get("owner") and v["access"] in ("read", "name") and not v["declared"]:
                reads[v["owner"]].add(v["name"])
        INSPECTED[path] = (fns, calls, reads)
    return INSPECTED[path]


def closure(path, start):
    fns, calls, _ = facts(path)
    seen, todo = set(), [start]
    while todo:
        fn = todo.pop()
        if fn in seen or fn not in fns:
            continue
        seen.add(fn)
        todo.extend(calls[fn])
    return seen


def drawreads(path, prefix):
    """The kept settings a window's _draw reads that no whole frame covers."""
    fns, calls, reads = facts(path)
    own = closure(path, prefix + "_draw")
    out = set()
    for fn in own:
        out |= reads[fn]
        for c in calls[fn]:
            if c not in fns and c in DEF:
                g = DEF[c]
                for x in closure(g, c):
                    out |= facts(g)[2][x]
    return sorted(n for n in out if n in KEPT and n not in WHOLE)


# Every window with a _dirty in the desktop.
APPS = {}
for f in FILES:
    if "/login/" in f:
        continue
    src = open(f, errors="replace").read()
    for m in re.finditer(r"^fn ([a-z0-9]+)_dirty\(", src, re.M):
        p = m.group(1)
        if re.search(r"^fn %s_draw\(" % p, src, re.M):
            APPS[p] = f

# How each is opened, beside a window that holds the focus: Files and the
# PDF Reader call themselves dirty while focused, as they should.
DIR = scratch("stale-dir")
os.makedirs(DIR, exist_ok=True)
for n in ("a.txt", "b.txt", "notes"):
    open(os.path.join(DIR, n), "w").write("x\n")
os.makedirs(os.path.join(DIR, "folder"), exist_ok=True)
PIC = scratch("stale-pic.ppm")
open(PIC, "wb").write(b"P6\n2 2\n255\n" + bytes([200, 40, 40] * 4))
OPEN = {
    # In the icon view, with Blit's glyphs: its file icons are what take
    # the icon size and a folder's colourway (fb_glyph), where the other
    # sets have one glyph a kind.
    "files": 'dt_set FB_DEFAULTVIEW icons DT_GLYPHSET blit\ndt_new "Files" 10 40 2 2 files "%s"' % DIR,
    # A program that prints more than the window holds and names itself, so
    # the scroll bar and the program's title are there to be shown.
    "term": r'''DT_OPENCMD=(sh -c 'seq 1 30; printf "\033]2;stale-title\007"; exec sleep 600')
dt_new "Shell" 8 40 2 46 term''',
    # Tall enough to show every line of it, the workspace count among them.
    "about": 'dt_new "About This Computer" 30 44 2 90 about',
    "tasks": 'dt_new "Task Manager" 12 56 2 138 tasks',
    "pdfr": 'dt_new "PDF Reader" 10 40 16 2 pdfr',
    # Wide enough that the split moves: at 40 columns both values meet
    # dt_split's own limit of 16 on each side.
    "diagram": 'dt_new "Diagram" 10 80 28 2 diagram',
}
# A window there is no way to open here, with the reason.
NOWIN = {
    "native": "a program's own window needs Blit's compositor; what its _draw "
              "reads of the settings (DT_NEWON, DT_FULLON, DT_NATREMEMBER) is "
              "where a new window opens, never what one shows",
}
# Two values for each name: whichever the setting does not hold is set.
VALUES = {
    "FB_ICONSIZE": ("single", "double"),
    "FB_ICONCOLOUR": ("classic", "amber"),
    "FB_BGDEF": ("Follow Theme", "Rose"),
    "FB_COVER": ("large", "small"),
    "FB_USECOVER": ("1", "0"),
    "FB_TITLE": ("name", "path"),
    "DT_WSN": ("3", "4"),
    "AB_SLOWMS": ("600000", "1"),
    "TK_BAR": ("1", "0"),
    "TK_FILTER": ("everyone", "mine"),
    "TK_SCANMS": ("600000", "1"),
    "DT_TERMBAR": ("1", "0"),
    "DT_TERMCOLOURS": ("theme", "terminal"),
    "DT_TERMTRANS": ("0", "30"),
    "DT_TERMTITLE": ("1", "0"),
    "DT_CURSOR": ("block", "bar"),
    "DT_WALLIMG": ("", PIC),
    "DT_WALLIMGMODE": ("follow", "half"),
    "DT_IMGMODE": ("auto", "half"),
    "DIA_SPLIT": ("38", "50"),
}
# A name a _draw reads that changes nothing a settled window shows.
EXEMPT = {
    ("term", "DT_TERMEND"): "read only once the program has ended, when "
                            "term_dirty already says drawn",
    ("term", "DT_TERMCLIP"): "what a program copies goes to the clipboard; no cell shows it",
    ("term", "DT_CURSOR_BLINK"): "only the focused terminal draws a cursor, and "
                                 "term_dirty draws a focused one while it blinks",
    ("*", "DT_CLIPKEEP"): "the clipboard's history (dt_clipset), which no window shows",
    ("*", "DT_CLIPMAX"): "the clipboard's history (dt_clipset), which no window shows",
    ("*", "DT_NOTECOUNT"): "a program's notification is the desktop's note (dt_notify), "
                           "not the window's cells",
    ("*", "DT_NOTELIST"): "a program's notification is the desktop's note (dt_notify), "
                          "not the window's cells",
    # What follows shows only as pixels, and this terminal reports no cell
    # size, so the desktop draws no picture at all: what each changes is a
    # picture's place or kind, never a cell the test can see.
    ("term", "DT_CURSOR"): "only the focused terminal draws a cursor, and the focus here "
                           "is held by a window of its own so every other one can settle",
    ("term", "DT_TERMTRANS"): "a translucent terminal shows the wallpaper's picture through "
                              "its cells; with no picture its cells are its opaque ones",
    ("term", "DT_WALLIMG"): "read for whether a picture is under the terminal, which needs "
                            "pixels this terminal has none of",
    ("term", "DT_WALLIMGMODE"): "read for whether a picture is under the terminal, which "
                                "needs pixels this terminal has none of",
    ("term", "DT_IMGMODE"): "how a program's own pictures are drawn, and this program draws none",
    ("pdfr", "DT_IMGMODE"): "how a page is drawn, and no document is open: a page is a "
                            "picture, and this terminal draws none",
    ("files", "FB_COVER"): "a folder's cover is a picture, drawn only where the terminal "
                           "draws pixels (fb_paint's dt_imgpix), which this one does not",
    ("files", "FB_USECOVER"): "a folder's cover is a picture, drawn only where the terminal "
                              "draws pixels (fb_paint's dt_imgpix), which this one does not",
}

CASES, LOST = [], []
for p, f in sorted(APPS.items()):
    if p in NOWIN:
        continue
    names = [n for n in drawreads(f, p) if (p, n) not in EXEMPT and ("*", n) not in EXEMPT]
    if names and p not in OPEN:
        LOST.append("%s (%s): no way to open it here" % (p, os.path.relpath(f, HERE)))
        continue
    for n in names:
        if n not in VALUES:
            LOST.append("%s: %s has no value to try and no exemption" % (p, n))
            continue
        CASES.append((p, n) + VALUES[n])
check("every window with a _dirty is tried, and every kept setting its _draw "
      "reads has a value to try or a reason it shows nothing",
      not LOST and len(CASES) > 0, "\n".join(LOST) or "no cases")

MARK = scratch("stale-do")
SAID = scratch("stale-said")
opens = "\n".join(OPEN[p] for p in sorted(OPEN))
# The window that holds the focus is an app of a file of its own, read as
# every app is (ADR 0050): a registration sourced into the desktop is refused.
FOCUSAPP = scratch("stale-focus.hibr")
open(FOCUSAPP, "w").write('dt_app st "Focus" 4 20\nfn st_draw(id, h, w, row, col) { :; }\n')
SESSION = r'''CS_SHOW=0
AB_SLOWMS=600000
TK_SCANMS=600000
%s. %s
DT_APPDIRS+=("$DT_HERE/apps")
dt_apps
DT_SYSDIRS+=("$DT_HERE/system")
dt_sysapps
dt_open
dt_regload %s
%s
dt_new "Focus" 4 20 16 46 st
tst_go() {
	[ -f %s ] || { dt_want 100; return 0; }
	local c
	read -r c < %s
	command rm -f %s
	eval "$c"
	dt_want 30
}
dt_ticker tst_go
dt_run
dt_close
''' % (load("build/mods/console.so"), WM, FOCUSAPP, opens, MARK, MARK, MARK)
p = scratch("stale.hibr")
open(p, "w").write(SESSION)
t = Term(p, rows=40, cols=200, settle=1.0, env={"DT_BARTIME": "12:00"})
t.collect(1.0)


def do(cmd):
    """Run cmd in the desktop, from its ticker, and wait until it is taken."""
    screen.putcmd(MARK, cmd + "\n")
    deadline = time.time() + 10
    while os.path.exists(MARK) and time.time() < deadline:
        t.send(b"\x1b[I", settle=0.05, collect=0.05)


def result(cmd):
    """Run cmd, which writes its answer to SAID, and read it."""
    if os.path.exists(SAID):
        os.unlink(SAID)
    do("{ %s; } > %s" % (cmd, SAID))
    deadline = time.time() + 20
    while time.time() < deadline and not os.path.exists(SAID):
        t.collect(0.05)
    t.collect(0.05)
    return open(SAID).read().strip() if os.path.exists(SAID) else ""


def rect(g):
    """A window's cells as the screen shows them, glyph and pen each."""
    r, c, h, w = g
    sc = t.screen()
    return [(sc.g[y][x], sc.p[y][x]) for y in range(r, min(r + h, sc.rows))
            for x in range(c, min(c + w, sc.cols))]


def settled(g, quiet=0.6, limit=8.0):
    """The window's cells once they have stopped changing for quiet
    seconds, and whether they did within limit."""
    end = time.time() + limit
    was = rect(g)
    still = time.time()
    while time.time() < end:
        t.collect(0.1)
        now = rect(g)
        if now != was:
            was, still = now, time.time()
        elif time.time() - still >= quiet:
            return was, True
    return was, False


def changed(g, before, secs=4.0):
    """Whether the window's cells come to differ from before within secs."""
    end = time.time() + secs
    while time.time() < end:
        t.collect(0.1)
        if rect(g) != before:
            return True
    return False


# Where each app's window is, by its prefix.
GEOM = {}
for line in result('for i in "${DT_WINS[@]}"; do echo "${DT[$i]["app"]} ${DT[$i]["row"]} '
                   '${DT[$i]["col"]} ${DT[$i]["h"]} ${DT[$i]["w"]}"; done').split("\n"):
    w = line.split()
    if len(w) == 5:
        GEOM[w[0]] = [int(x) for x in w[1:]]

# A period put back to its long default shows nothing at once: the readings
# a short one kept moving simply stop moving, and the frame drawn as the
# setting arrives shows the same readings as the one before it. The change
# there is in time, which the cells cannot show; the way there (a short
# period: the readings move) is held as every other case.
NOBACK = {("about", "AB_SLOWMS"): "a period made long again stops the readings, it draws nothing new",
          ("tasks", "TK_SCANMS"): "a period made long again stops the scans, it draws nothing new"}
unsettled, stale, back, SHOWN = [], [], [], []
for ap, name, a, b in CASES:
    g = GEOM.get(ap)
    if not g:
        unsettled.append("%s %s: no window" % (ap, name))
        continue
    was = result('echo "${%s-}"' % name)
    val = b if was == a else a
    before, ok = settled(g)
    if not ok:
        unsettled.append("%s %s" % (ap, name))
    do("dt_set %s %s" % (name, shlex.quote(val)))
    if not changed(g, before):
        stale.append("%s %s" % (ap, name))
        if len(stale) <= 3:
            sc = t.screen()
            SHOWN.append("%s %s=%s (was %s) at %s, now %s:\n%s" % (
                ap, name, val, was, g, result('echo "${%s-}"' % name),
                "\n".join("".join(sc.g[y][g[1]:g[1] + g[3]]) for y in range(g[0], g[0] + g[2]))))
    after, _ = settled(g)
    do("dt_set %s %s" % (name, shlex.quote(was)))
    if not changed(g, after) and (ap, name) not in NOBACK:
        back.append("%s %s" % (ap, name))
    settled(g)
check("each window had settled before the setting changed",
      CASES and not unsettled, "never settled: %s" % unsettled)
check("a kept setting a window's _draw reads changes what the window shows, "
      "though no whole frame is forced",
      CASES and not stale, "left showing the old value: %s\n%s\n%s" % (
          stale, "\n".join(SHOWN), t.screen().text()))
check("and put back, the window shows it again", CASES and not back,
      "left showing the new value: %s" % back)

# The title follows the setting, not the path that set it: a bare dt_set of
# the filter -- no menu, no pane -- retitles the Task Manager's window as the
# setting arrives in its process (tasks_setting), and putting it back puts
# the plain title back.
def titled(want, secs=6.0):
    """Whether the window's title is want, in its record and on its frame."""
    end = time.time() + secs
    while time.time() < end:
        t.collect(0.2)
        r, c, h, w = GEOM.get("tasks", (0, 0, 1, 1))
        if result('echo "${DT[%s]["title"]-}"' % TKID) == want and want in t.screen().row(r):
            return True
    return False


TKID = result('for i in "${DT_WINS[@]}"; do [ "${DT[$i]["app"]}" = tasks ] && echo "$i"; done')
was = result('echo "$TK_FILTER"')
do("dt_set TK_FILTER mine")
mine = titled("Task Manager [Mine]")
do("dt_set TK_FILTER %s" % shlex.quote(was or "everyone"))
plain = titled("Task Manager")
check("a filter set by a bare dt_set retitles the Task Manager's window, and "
      "set back, the plain title is back", TKID and mine and plain,
      (TKID, mine, plain, result('echo "${DT[%s]["title"]-}"' % TKID)))
t.close()
for f in (FOCUSAPP, MARK, SAID, p):
    if os.path.exists(f):
        os.unlink(f)
report(6)
