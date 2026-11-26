#!/usr/bin/env python3
"""What a setting does beyond its value, on the desktop's side (ADR 0050,
dt_onset): dt_set runs each effect registered for a name it sets, once a
call and on every set; a setting with none redraws only what is drawn every
frame, so a window that says it is clean is left alone, where a colour is a
whole frame; and Partial Updates set from an app's own process reaches the
console through the desktop's own effect, not the pane's.

And sourcing (ADR 0050, the owner, 2026-11-26): any file can be read, so a
file a session sources from outside every kind folder that registers an app
is read, not run -- its window drawn by its own process, none of its
functions defined in the desktop -- and a registration written in the
session's own text, with no file behind it, is refused.

    python3 tests/onset.py
"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen
from screen import Term, check, report, load, tree, scratch, expect

MOD = tree("build/mods/console.so")
WM = tree("programs/desktop/desktop.hibr")
HERE = tree("programs/desktop")
SAID = scratch("onset-said")
MARK = scratch("onset-do")
APP = scratch("onset-app.hibr")
TST = scratch("onset-tst.hibr")

# An app's own process: the runtime, a hello, and one function the desktop
# tells it to run, which sets Partial Updates the one way an app may. Its
# registration is its file's first line, which the desktop reads; run here,
# before the runtime is sourced, it makes none.
open(APP, "w").write(r'''command -v dt_app > /dev/null && dt_app onapp "On App" 6 24
DT_HERE=%s
. "$DT_HERE/runtime.hibr"
dt_rtopen onapp || exit 1
echo "$$" > %s.pid
fn onapp_off() { dt_set DT_IMGEDITS off; }
dt_rtrun
''' % (HERE, SAID))

# A window whose app says it is clean once drawn, each draw of it written
# down by its own process: a file of the test's own, outside every kind
# folder, which the session sources.
open(TST, "w").write(r'''command -v dt_app > /dev/null && dt_app tst "Clean" 6 24
TST_DRAWN=0
fn tst_draw(id, h, w, row, col) {
	TST_DRAWN=$((TST_DRAWN + 1))
	echo "$$" >> %s.drawn
	local r t
	for ((r = 1; r <= h; r++)); do
		t=""
		[ "$r" = 1 ] && t=clean
		t := str pad "$t" "$w"
		console put -p "w$id" "$r" 1 "$t"
	done
}
fn tst_dirty(id) { [ "$TST_DRAWN" = 0 ]; }
''' % SAID)

# The desktop: that file sourced; an effect of the session's own on two
# settings, counting its runs; and a registration written in its own text,
# which has no file behind it.
SESSION = r'''%s. %s
dt_open
TST_FX=0
tst_fx() { TST_FX=$((TST_FX + 1)); }
dt_onset DT_TIPMS DT_TIPS tst_fx
. %s
dt_regload %s
fn inl_draw(id, h, w, row, col) { :; }
dt_app inl "Inline" 6 24
DT_LOADING=%s.unread dt_app forged "Forged" 6 24
TW1 := dt_new "Clean" 6 24 4 10 tst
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
''' % (load(MOD), WM, TST, APP, SAID, MARK, MARK, MARK)
p = scratch("onset.hibr")
open(p, "w").write(SESSION)
t = Term(p, rows=30, cols=100, settle=0.6, env={"DT_BARTIME": "12:00"})


def do(cmd):
    """Run cmd in the desktop, from its ticker, and wait until it is taken."""
    open(MARK, "w").write(cmd + "\n")
    deadline = time.time() + 5
    while os.path.exists(MARK) and time.time() < deadline:
        t.send(b"\x1b[I", settle=0.1, collect=0.1)


def result(cmd):
    """Run cmd, which writes its answer to SAID.pend, and read it."""
    if os.path.exists(SAID + ".pend"):
        os.unlink(SAID + ".pend")
    do(cmd)
    deadline = time.time() + 20
    while time.time() < deadline and not os.path.exists(SAID + ".pend"):
        t.collect(0.05)
    return open(SAID + ".pend").read().strip() if os.path.exists(SAID + ".pend") else "?"


def log():
    return open(t.log, errors="replace").read() if os.path.exists(t.log) else ""


def draws():
    """How often the clean window's own process has drawn it, and in which
    processes."""
    try:
        return open(SAID + ".drawn").read().split()
    except OSError:
        return []


def settled(secs=1.0):
    """Frames go on until the clean window's process has drawn nothing new
    for secs: what it was owed is drawn."""
    n, quiet = len(draws()), time.time()
    deadline = time.time() + 10
    while time.time() < deadline and time.time() - quiet < secs:
        t.send(b"\x1b[I", settle=0.1, collect=0.1)
        if len(draws()) != n:
            n, quiet = len(draws()), time.time()
    return n


def drawn(setting):
    """How often the clean window is drawn by its own process after `dt_set
    setting`, settled first and given the frames after it."""
    n = settled()
    do("dt_set %s" % setting)
    return settled() - n


deadline = time.time() + 10
while time.time() < deadline and not draws():
    t.collect(0.1)
first = draws()
check("a file sourced from outside every kind folder that registers an app is "
      "read: its window drawn by its own process, none of its functions here",
      first and first[0] != str(t.pid) and t.screen().find("clean") is not None
      and result('command -v tst_draw tst_dirty > /dev/null && echo here > %s.pend '
                 '|| echo none > %s.pend' % (SAID, SAID)) == "none",
      (first, t.pid, t.screen().text()))
expect(r"refused: dt_app (inl|forged), made with no file the desktop read behind it")
check("a registration written in the session's own text, with no file behind it, "
      "is refused, and said -- one that names a file by DT_LOADING it never read as well",
      "refused: dt_app inl, made with no file the desktop read" in log()
      and "refused: dt_app forged, made with no file the desktop read" in log()
      and result('echo "${DT_APPS[inl]["title"]-none}${DT_APPS[forged]["title"]-none}" > %s.pend'
                 % SAID) == "nonenone",
      log()[-600:])
# A setting with no effect, on a window that says it is clean: whether it is
# left alone is a question about what its process is sent, and a file the
# inventory never read -- this one, in /tmp -- is sent every shared name, and
# redraws its windows on every one that arrives (runtime.hibr's
# dt_rtmirrored). So here it is said, not judged; tests/audience.py and
# tests/stale.py hold what a tree app is sent and what it must redraw.
left = drawn("DT_TIPMS 700")
print("draws after a setting with no effect, sent to a file of no inventory: %d" % left)
whole = drawn("DT_FACE '#112233'")
deadline = time.time() + 5
face = None
while time.time() < deadline:
    t.collect(0.1)
    p0 = t.screen().find("clean")
    face = t.screen().style(*p0).get("bg") if p0 else None
    if face == "#112233":
        break
check("a colour draws the window that says it is clean, in its own process, in the new face",
      whole > 0 and face == "#112233", "%s %s" % (whole, face))

fx = result('TST_FX=0; dt_set DT_TIPMS 650 DT_TIPS 0; echo "$TST_FX" > %s.pend' % SAID)
check("an effect runs once for a dt_set that sets two of its names", fx == "1", fx)
fx = result('dt_set DT_TIPMS 650; echo "$TST_FX" > %s.pend' % SAID)
check("and again when the same value is set again: on set, not on change", fx == "2", fx)

menus = result('dt_draw; dt_set DT_TIPMS 600; a=${DT_MENUIN:-built}; dt_set DT_MENUMAX 50; '
               'echo "$a ${DT_MENUIN:-rebuild}" > %s.pend' % SAID)
check("a menu's width rebuilds the menus and a tooltip delay does not", menus == "1 rebuild", menus)

ed = result('dt_set DT_IMGEDITS off; a=$DT_IMGEDIT; dt_set DT_IMGEDITS auto; '
            'echo "$a ${DT_IMGEDIT:-auto}" > %s.pend' % SAID)
check("Partial Updates through dt_set reaches the console, off and back (dt_imgapply)",
      ed == "off auto", ed)

do('dt_rtlisten; OT := dt_rtspawn onapp %s %s' % (APP, APP))
deadline = time.time() + 10
while time.time() < deadline and not os.path.exists(SAID + ".pid"):
    t.collect(0.05)
time.sleep(0.3)
do('dt_rttell "$OT" onapp_off')
hosted = "?"
deadline = time.time() + 10
while time.time() < deadline:
    hosted = result('echo "${DT_IMGEDITS} ${DT_IMGEDIT:-auto}" > %s.pend' % SAID)
    if hosted == "off off":
        break
    time.sleep(0.2)
check("set from an app's own process, the desktop's effect turns the console's editing off",
      hosted == "off off", hosted)

apid = int(open(SAID + ".pid").read()) if os.path.exists(SAID + ".pid") else 0
t.close()
if apid:
    try:
        os.kill(apid, 15)
    except OSError:
        pass
report(9)
