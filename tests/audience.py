#!/usr/bin/env python3
"""Who is sent what, against running apps (ADR 0050): an app in a process of
its own reads the desktop's shared state from what the desktop sent it, and
mirrors.hibr's DT_RTAUD -- derived by the parser, never chosen -- says who is
sent each name. A name an app reads and is not sent is a stale read in that
app's process, silently wrong. This holds the derivation to the apps
themselves.

Each app is read by the desktop (dt_regload) and runs in the process the
desktop starts for its window, as every installable does -- the process
DT_RTAUD governs, dt_rtwants its one reader -- driven the same way in three
desktops at once: one with DT_RTAUD as generated, one with every name sent
to every process, and one with a single name taken from the app's entry.
After each step -- the desktop's side of it, then what the person does to
the window, through the seam as the desktop sends a hosted window its input
-- the window's own cells, as each desktop shows what its app's process
drew, are compared cell by cell, glyphs and pens. The generated audience
must draw exactly what every name draws; the broken one must not, or the
comparison could never have failed.

    python3 tests/audience.py
"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen
from screen import Term, check, report, load, tree, scratch

MOD = tree("build/mods/console.so")
WM = tree("programs/desktop/desktop.hibr")
HERE = tree("programs/desktop")

# The apps driven, each with what a person does to it: the desktop's side
# of a step (a resize, a colour scheme), then what the window is given --
# its keys and clicks, sent as the desktop sends a hosted window its input
# (dt_wincall). Each names the shared name the broken desktop takes from
# its entry, and why the app needs it. A colour scheme and a theme are the
# Appearance pane's own functions, run in that pane's process as the
# desktop runs an installable's (dt_instcall), which sets them in the
# desktop: the step waits until the desktop holds the new one.
SCHEME = ("a colour scheme", "dt_instcall cp_colours paper", [], '[ "$CP_COLOURS" = paper ]')
THEME = ("a theme", "dt_instcall cp_theme chalk", [], '[ "$CP_THEME" = chalk ]')

APPS = [
    {"prefix": "calc", "file": "apps/Accessories/calc.hibr", "title": "Calculator",
     "h": 16, "w": 24, "shows": "integers only",
     # calc_draw paints its result in DT_GOOD, an error in DT_BAD and the c
     # key on DT_BAD on every frame: a calculator not sent it draws them
     # with no colour at all.
     "break": "DT_BAD",
     "steps": [
         ("opened", "", []),
         ("keys", "", [["calc_key", "$AUDID", k] for k in "7*6="]),
         ("an error", "", [["calc_key", "$AUDID", k] for k in "1/0="]),
         ("a click", "", [["calc_click", "$AUDID", "4", "3", "left"]]),
         ("a resize", 'dt_resize "$AUDID" 18 30', []),
         SCHEME,
         THEME,
     ]},
    # Never a cell opened, so its clock never starts: two processes drawing a
    # second apart would otherwise differ by what the clock said.
    {"prefix": "mines", "file": "apps/Games/mines.hibr", "title": "Mines",
     "h": 15, "w": 31, "shows": "space opens, f flags",
     # The flags left are drawn in DT_BAD, and a flag on the board too.
     "break": "DT_BAD",
     "steps": [
         ("opened", "", []),
         ("keys", "", [["mines_key", "$AUDID", k] for k in ("right", "right", "up", "f")]),
         ("a click", "", [["mines_click", "$AUDID", "4", "5", "right"]]),
         ("a resize", 'dt_resize "$AUDID" 17 35', []),
         SCHEME,
         THEME,
     ]},
    # Read through shared code rather than by the app's own file: the
    # diagram's lines are drawn in dia_pens' DT_INFO, and dia_pens is
    # lib/diagram.hibr's -- the transitive rule, which the two above never
    # reach.
    {"prefix": "diagram", "file": "apps/Office/diagram.hibr", "title": "Diagram",
     "h": 24, "w": 86, "shows": "Write Mermaid here",
     "break": "DT_INFO",
     "steps": [
         ("opened", "", []),
         ("keys", "", [["diagram_key", "$AUDID", k] for k in ("down", "down", "end")]),
         ("a click", "", [["diagram_mouse", "$AUDID", "press", "left", "2", "6"],
                          ["diagram_mouse", "$AUDID", "release", "left", "2", "6"]]),
         ("a resize", 'dt_resize "$AUDID" 26 92', []),
         SCHEME,
         THEME,
     ]},
]

MODES = ("generated", "every", "broken")


def q(w):
    """A word for the desktop's command line: a variable expanded, anything
    else as it is."""
    if w.startswith("$"):
        return '"%s"' % w
    return "'%s'" % w.replace("'", "'\\''")


class Desk:
    """One desktop, listening for app processes, with DT_RTAUD as its mode
    says, the app's file read, its window open, and a ticker that runs what
    a marker file holds."""

    def __init__(self, mode, app):
        self.mode = mode
        # Every name of its own is the app's as well as the mode's: the
        # last app's desktop of this mode may still be quitting.
        nm = "%s-%s" % (app["prefix"], mode)
        self.mark = scratch("audience-%s-do" % nm)
        self.out = scratch("audience-%s-out" % nm)
        over = ""
        if mode == "every":
            over = 'for n in "${!DT_RTAUD[@]}"; do DT_RTAUD["$n"]="*"; done\n'
        elif mode == "broken":
            over = ('aud_w=(); read -ra aud_w <<< "${DT_RTAUD["%s"]}"; aud_k=\n'
                    'for aud_x in "${aud_w[@]}"; do [ "$aud_x" = %s ] || aud_k+="${aud_k:+ }$aud_x"; done\n'
                    'DT_RTAUD["%s"]=$aud_k\n' % (app["break"], app["file"], app["break"]))
        p = scratch("audience-%s.hibr" % nm)
        open(p, "w").write(r'''%s. %s
. "$DT_HERE/system/panel.hibr"
. "$DT_HERE/control-panel/appearance.hibr"
%sdt_open
DT_NOTEMS=60000
dt_regload %s
AUDID := dt_new %s %d %d 3 3 %s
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
''' % (load(MOD), WM, over, os.path.join(HERE, app["file"]), q(app["title"]), app["h"], app["w"],
            app["prefix"], self.mark, self.mark, self.mark))
        self.session = p
        self.app = app
        # A folder of its own for its sockets: three desktops of one session
        # name would otherwise listen at one path.
        tmp = os.path.join(screen.HOME, nm)
        os.makedirs(tmp, exist_ok=True)
        self.t = Term(p, rows=30, cols=100, settle=0.6, env={"DT_BARTIME": "12:00", "TMPDIR": tmp})
        self.missed = []
        self.last = None

    def do(self, cmd):
        """Run cmd in the desktop, from its ticker; waits until it is taken.
        One not taken in time is named."""
        screen.putcmd(self.mark, cmd + "\n")
        deadline = time.time() + 30
        while os.path.exists(self.mark) and time.time() < deadline:
            self.t.send(b"\x1b[I", settle=0.1, collect=0.1)
        if os.path.exists(self.mark):
            self.missed.append("%s desktop never took: %s" % (self.mode, cmd))

    def ask(self, expr, secs=6):
        """What a shell expression prints in the desktop."""
        got = None
        deadline = time.time() + secs
        while time.time() < deadline:
            if os.path.exists(self.out):
                os.unlink(self.out)
            self.do("{ %s; } > %s 2>&1" % (expr, self.out))
            time.sleep(0.1)
            try:
                got = open(self.out).read().strip()
            except OSError:
                got = None
            if got:
                break
        return got

    def launched(self):
        """The file the window's process was started for, as the desktop
        names it, once its process has said hello."""
        deadline = time.time() + 15
        got = None
        while time.time() < deadline:
            got = self.ask('c=${DT_RTHOST["%s"]-}; [ -n "$c" ] && echo "${DT_RTCFILE["$c"]-none}" '
                           '|| echo waiting' % self.app["prefix"])
            if got and got != "waiting":
                return got
            time.sleep(0.2)
        return got

    def sent(self):
        """How many of the shared names the window's process is sent."""
        got = self.ask('c=${DT_RTHOST["%s"]-}; n=0; for k in "${!DT_SHARED[@]}"; do '
                       'dt_rtwants "$c" "$k" && n=$((n + 1)); done; echo "$n"' % self.app["prefix"])
        return int(got) if got and got.isdigit() else None

    def rect(self):
        """The window's cells as this desktop shows them, frame and all."""
        g = (self.ask('echo "${DT[$AUDID]["row"]} ${DT[$AUDID]["col"]} '
                      '${DT[$AUDID]["h"]} ${DT[$AUDID]["w"]}"') or "").split()
        if len(g) != 4:
            return None, None
        r, c, h, w = [int(x) for x in g]
        sc = self.t.screen()
        return (r, c, h, w), [[(sc.g[y][x], sc.p[y][x]) for x in range(c, min(c + w, sc.cols))]
                              for y in range(r, min(r + h, sc.rows))]

    def step(self, n, deskcmd, tells, until=None):
        """One step, then the window once it has changed from the last step
        and stopped changing: what the app's process drew for it."""
        if deskcmd:
            self.do(deskcmd)
        if until:
            deadline = time.time() + 10
            while time.time() < deadline and \
                    self.ask("if %s; then echo yes; else echo no; fi" % until) != "yes":
                time.sleep(0.2)
        cmds = ['dt_wincall "$AUDID" ' + " ".join(q(w) for w in tl[:1] + tl[2:]) for tl in tells]
        if cmds:
            self.do("; ".join(cmds))
        deadline = time.time() + 6
        geo, now = self.rect()
        while time.time() < deadline and now == self.last:
            self.t.collect(0.2)
            geo, now = self.rect()
        quiet = time.time()
        while time.time() < deadline + 4 and time.time() - quiet < 0.8:
            self.t.collect(0.2)
            g2, again = self.rect()
            if again != now:
                geo, now, quiet = g2, again, time.time()
        self.last = now
        return geo, now

    def errors(self):
        """The shell's own errors in the desktop's log, which its app
        processes write to as well: `hibr: ...` as screen.ERROR reads one,
        never a path that ends in .hibr: beside a line number -- a slow
        call's own place, which no error is."""
        try:
            text = open(self.t.log, "rb").read()
        except OSError:
            return []
        return [m.group(0).decode("utf8", "replace").strip()
                for m in screen.ERROR.finditer(text)]

    def close(self):
        self.t.quit(b"q", 1.0)
        for f in (self.session, self.mark, self.out):
            if os.path.exists(f):
                os.unlink(f)


def cells(a, b):
    """Every cell where two windows differ, glyph or pen, as (row, col,
    glyphs, pens) inside the window."""
    out = []
    if a is None or b is None:
        return [("no window", a is None, b is None)]
    for r in range(max(len(a), len(b))):
        ra = a[r] if r < len(a) else []
        rb = b[r] if r < len(b) else []
        for c in range(max(len(ra), len(rb))):
            x = ra[c] if c < len(ra) else None
            y = rb[c] if c < len(rb) else None
            if x != y:
                out.append((r, c, x and x[0], y and y[0], x and x[1], y and y[1]))
    return out


def said(diff, n=6):
    return "; ".join(repr(d) for d in diff[:n]) + (
        " (and %d more)" % (len(diff) - n) if len(diff) > n else "")


def text(win):
    return "\n".join("".join(g for g, _ in row) for row in (win or []))


for app in APPS:
    desks = {m: Desk(m, app) for m in MODES}
    files = {m: d.launched() for m, d in desks.items()}
    check("%s: each process is sent what %s is sent, not every name as a file "
          "the inventory never read would be" % (app["prefix"], app["file"]),
          all(f == app["file"] for f in files.values()),
          (files, {m: d.errors()[-5:] for m, d in desks.items()}))
    broke, idle, prev = [], [], None
    for i, (name, deskcmd, tells, *until) in enumerate(app["steps"], 1):
        got = {m: d.step(i, deskcmd, tells, *until) for m, d in desks.items()}
        win = {m: w for m, (g, w) in got.items()}
        if i == 1:
            check("%s: the app's own process draws its window, in every desktop "
                  "(else every comparison is of two empty windows)" % app["prefix"],
                  all(w and app["shows"] in text(w) for w in win.values()),
                  {m: text(w) for m, w in win.items()})
        d = cells(win["generated"], win["every"])
        check("%s, %s: the generated audience draws what every name draws" % (app["prefix"], name),
              not d and win["generated"] is not None,
              "\n".join(m for x in desks.values() for m in x.missed) + "\n" + said(d) +
              "\n" + text(win["generated"]) + "\n" + text(win["every"]))
        if prev is not None and win["generated"] == prev:
            idle.append(name)
        prev = win["generated"]
        b = cells(win["broken"], win["every"])
        if b:
            broke.append((name, b))
    check("%s: every step changed what the app draws (else its comparison "
          "was of the window before)" % app["prefix"], not idle, idle)
    rg, re_ = desks["generated"].sent(), desks["every"].sent()
    check("%s: the generated audience sends fewer names than every name "
          "(else the two runs are one)" % app["prefix"],
          rg is not None and re_ is not None and rg < re_, (rg, re_))
    check("%s: the oracle fails an audience without %s for it, at the first step"
          % (app["prefix"], app["break"]),
          broke and broke[0][0] == app["steps"][0][0],
          broke and "%s: %s" % (broke[0][0], said(broke[0][1])))
    # A stale read that errors and draws nothing different is still a
    # stale read: the generated desktop may say nothing every name's did not.
    errs = {m: desks[m].errors() for m in MODES}
    extra = [l for l in errs["generated"] if l not in errs["every"]]
    check("%s: the generated audience's process logged no error every name's did not"
          % app["prefix"], not extra, extra)
    for d in desks.values():
        d.close()
report(sum(6 + len(a["steps"]) for a in APPS) + 1)
# reads: programs/desktop/themes
