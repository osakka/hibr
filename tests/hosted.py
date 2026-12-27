#!/usr/bin/env python3
"""A real app drawing and taking keys in its own process (ADR 0050, the
spine): the desktop starts it (dt_rthost), binds its window's view, the app
draws through its headless console into cell records on a channel of its
own, the desktop shows them where the app's _draw would have run, and a key
or a click on the window reaches the app's own _key or _click, its redraw
coming back drawn, never held. Close asks the app and holds the window, and
the process goes when it has no window left.

    python3 tests/hosted.py

There is no in-process app to compare with (ADR 0050: sourcing an
installable is reading it), so each window is held to what its app draws,
glyphs and pens: the Clock's time and date where clock_draw puts them, in
its pens; the Calculator's expression and answer after the same keys and
click a person would make; the pen the runtime leaves before a window's
draw. The desktop never defines any of their functions.
"""
import os, re, sys, time, statistics
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen
from screen import Term, check, report, load, tree, scratch, expect

MOD = tree("build/mods/console.so")
# The sanitizer build runs several times slower, so a wait for a process to
# end widens with it, as the other suites' do.
SLOW = 4 if "ASAN_OPTIONS" in os.environ else 1
RTENDSECS = 5
WM = tree("programs/desktop/desktop.hibr")
CLOCK = tree("programs/desktop/apps/Accessories/clock.hibr")
CALC = tree("programs/desktop/apps/Accessories/calc.hibr")
SAID = scratch("hosted-said")
CLOSER = scratch("hosted-closer.hibr")
HANGER = scratch("hosted-hanger.hibr")

# Two apps of the test's own, in files a process of their own reads: one
# whose _draw sets no pen of its own -- so it shows the pen the desktop
# leaves before a window's draw -- and whose _close writes what it reads of
# its window and which process it ran in; one whose _close never returns.
open(CLOSER, "w").write(r'''command -v dt_app > /dev/null && dt_app closer "Closer" 6 22
fn closer_draw(int id, int h, int w, int row, int col) {
	console put -p "w$id" 1 1 "plain pen"
	console put -p "w$id" 2 1 "h=$h w=$w"
}
fn closer_close(int id) {
	printf '%%s\t%%s\t%%s\n' "$$" "${DT[$id]["title"]-none}" "${DT[$id]["w"]-}" > %s.closed
}
''' % SAID)
open(HANGER, "w").write(r'''command -v dt_app > /dev/null && dt_app hanger "Hanger" 6 22
fn hanger_draw(int id, int h, int w, int row, int col) {
	console put -p "w$id" 1 1 "hangs on close"
}
fn hanger_close(int id) {
	local e=$((SECONDS + 30))
	while [ "$SECONDS" -lt "$e" ]; do :; done
}
''')

SESSION = r'''%s. %s
dt_open
DT_NOTEMS=60000
%s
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
'''

# The session: each app read, as every installable is, and never run here.
HOSTED = "\n".join("dt_regload %s" % f for f in (CLOCK, CLOSER, CALC, HANGER))


def session(name, body):
    p = scratch("hosted-%s.hibr" % name)
    mark = scratch("hosted-do-%s" % name)
    open(p, "w").write(SESSION % (load(MOD), WM, body, mark, mark, mark))
    term = Term(p, rows=30, cols=120, settle=0.6, env={"DT_BARTIME": "12:00"})
    # Each session its own: a command meant for one must never be taken by
    # the other's ticker. Not term.mark, which is Term's own place in its
    # output for the idle marker: a path there broke the first key sent
    # waiting for idle.
    term.cmdmark = mark
    return term


def do(t, cmd):
    """Run cmd in t's desktop, from its ticker, and wait until it is taken."""
    screen.putcmd(t.cmdmark, cmd + "\n")
    # Until it is gone, not for five seconds: a mark still there when the
    # next command is written is overwritten, and that command lost. The
    # bound is only so a desktop that has died cannot hang the suite.
    deadline = time.time() + 60
    while os.path.exists(t.cmdmark) and time.time() < deadline:
        t.send(b"\x1b[I", settle=0.05, collect=0.05)
    if os.path.exists(t.cmdmark):
        print("hosted: the desktop never took %r" % cmd, flush=True)


def result(t, cmd):
    """Run cmd, which writes SAID.pend, and answer what it wrote."""
    if os.path.exists(SAID + ".pend"):
        os.unlink(SAID + ".pend")
    do(t, cmd + " > %s.pend" % SAID)
    deadline = time.time() + 20
    while time.time() < deadline and not os.path.exists(SAID + ".pend"):
        t.collect(0.05)
    t.collect(0.05)
    return open(SAID + ".pend").read().strip() if os.path.exists(SAID + ".pend") else ""


def waitfor(t, cmd, secs=10):
    """Wait until cmd, a test in the desktop, holds."""
    deadline = time.time() + secs
    while time.time() < deadline:
        if result(t, "if %s; then echo yes; else echo no; fi" % cmd) == "yes":
            return True
    return False


def ended(pid):
    """Whether a process has ended: no longer there, or ended and not yet
    reaped by the desktop that started it (a zombie still has /proc)."""
    try:
        return open("/proc/%s/stat" % pid).read().rsplit(")", 1)[1].split()[0] == "Z"
    except (OSError, IndexError):
        return True


def log(t):
    return open(t.log, errors="replace").read() if os.path.exists(t.log) else ""


def rect(sc, r, c, h, w):
    """A window's cells, glyph and pen each, with its frame."""
    return [(sc.g[y][x], sc.p[y][x]) for y in range(r, r + h) for x in range(c, c + w)]


def geom(t, var):
    v = result(t, 'echo "${DT[$%s]["row"]} ${DT[$%s]["col"]} ${DT[$%s]["h"]} ${DT[$%s]["w"]}"'
               % (var, var, var, var))
    return [int(x) for x in v.split()] if len(v.split()) == 4 else [0, 0, 1, 1]


def pens(t):
    """The theme's colours as the session has them, by name."""
    v = result(t, 'echo "$DT_INK $DT_FACE $DT_GOOD $DT_DIM $DT_WELL $DT_WARN"').split()
    return dict(zip(("ink", "face", "good", "dim", "well", "warn"), [x.lower() for x in v]))


def shows(t, r, c, text, fg, bg, bold=False):
    """Whether text is at r, c, every cell of it in the pen fg on bg (bold
    or not): what the app drew there, as a person sees it."""
    sc = t.screen()
    if "".join(sc.g[r][c:c + len(text)]) != text:
        return False
    return all(sc.style(r, x) == {"fg": fg, "bg": bg, "bold": bold}
               for x in range(c, c + len(text)))


def clockshows(t, var, secs=6):
    """Whether window var shows what clock_draw draws: the time at body row
    2, column 4, bold in DT_GOOD, and the date at row 4, column 2 in DT_INK,
    each on DT_FACE -- read until it does (a second can turn between the
    look and the draw) or secs pass."""
    pn = pens(t)
    deadline = time.time() + secs
    while time.time() < deadline:
        t.collect(0.1)
        r, c, h, w = geom(t, var)
        now = time.time()
        times = [time.strftime("%H:%M:%S", time.localtime(now + d)) for d in (-1, 0)]
        day = time.strftime("%A %d %B", time.localtime(now))
        if any(shows(t, r + 2, c + 4, x, pn["good"], pn["face"], True) for x in times) and \
                shows(t, r + 4, c + 2, day, pn["ink"], pn["face"]):
            return True, ""
    return False, "%s %s\n%s" % (geom(t, var), pn, t.screen().text())


t = session("hosted", HOSTED)

# The Clock: its window starts its process, which draws the time.
do(t, "A := dt_new Clock 7 26 3 2 clock; O := dt_new Other 5 20 20 2")
check("the Clock's own process says hello and opens its cells channel",
      waitfor(t, '[ -n "${DT_RTHOST[clock]-}" ]'), log(t)[-800:])
ok, why = clockshows(t, "A")
check("the hosted Clock's window shows the time and the date where clock_draw "
      "puts them, in its pens, and the desktop never defined its functions",
      ok and result(t, 'command -v clock_draw clock_copy || echo none') == "none", why)
check("the hosted window is bound, at generation 1",
      result(t, 'echo "${DT_RVC[$A]-none} ${DT_RVGEN[$A]-}"').split()[-1:] == ["1"],
      result(t, 'echo "${DT_RVC[$A]-none} ${DT_RVGEN[$A]-}"'))

# A resize: the view bound again at a new generation, and the app's next
# frame drawn whole at the new size.
do(t, "dt_resize $A 9 30")
ok, why = clockshows(t, "A")
check("resized, its view is bound again and drawn whole at the new size",
      ok and geom(t, "A")[2:] == [9, 30], why)
check("at a generation of its own",
      result(t, 'echo "${DT_RVGEN[$A]-}"') == "2", log(t)[-600:])

# The closer: its _draw sets no pen, so what it shows is the pen the runtime
# leaves before a window's draw -- the window's own ink on its face, as
# dt_win leaves it -- and the size its body is given.
do(t, "K := dt_new Closer 6 22 13 36 closer; dt_raise $O")
waitfor(t, '[ -n "${DT_RTHOST[closer]-}" ]')
pn = pens(t)
deadline = time.time() + 6
ok = False
while time.time() < deadline and not ok:
    t.collect(0.1)
    kr, kc, kh, kw = geom(t, "K")
    ok = shows(t, kr + 1, kc + 1, "plain pen", pn["ink"], pn["face"]) and \
        shows(t, kr + 2, kc + 1, "h=4 w=20", pn["ink"], pn["face"])
check("a window whose _draw sets no pen is drawn in its ink on its face, its "
      "body the window less its frame", ok, (pn, t.screen().text()))
check("and the desktop never defined the closer's functions",
      result(t, 'command -v closer_draw closer_close || echo none') == "none")

# Close: asked of the app, which reads its window's record as it stands --
# retitled the moment before -- in its own process, and the window goes on
# its answer; the process, with no window left, ends by itself.
for f in (SAID + ".closed",):
    if os.path.exists(f):
        os.unlink(f)
kpid = result(t, 'echo "${DT_RTCPID[${DT_RVC[$K]}]-}"')
dpid = str(t.pid)
do(t, 'dt_retitle $K "Renamed Closer"; dt_del $K')
deadline = time.time() + 5
while time.time() < deadline and not os.path.exists(SAID + ".closed"):
    t.collect(0.05)
closed = open(SAID + ".closed").read().strip().split("\t") if os.path.exists(SAID + ".closed") else []
check("close is asked of the app's own process, which reads its window as it stands",
      len(closed) == 3 and closed[0] == kpid and closed[1] == "Renamed Closer" and closed[2] == "22",
      (closed, kpid, dpid))
check("and the window goes on its answer",
      waitfor(t, '! dt_iswin "$K"', 3), log(t)[-600:])
deadline = time.time() + 3
while time.time() < deadline and kpid and not ended(kpid):
    t.collect(0.1)
check("the process, with no window left, ends by itself",
      kpid and ended(kpid) and "process %s had no window" % kpid not in log(t),
      log(t)[-600:])

# One whose _close never returns: the window goes after DT_HOLDMS all the
# same, and the process is ended DT_RTENDSECS later.
do(t, "dt_rthost hanger")
waitfor(t, '[ -n "${DT_RTHOST[hanger]-}" ]')
do(t, "H := dt_new Hanger 6 22 21 36 hanger")
# Its process is the one bound to the window, read as the closer's is, once
# the window is drawn -- never a file its _draw writes, waited for on the
# clock, which under the sanitizers could miss (Gitea #651).
waitfor(t, '[ -n "${DT_RVC[$H]-}" ] && [ -n "${DT_RTCPID[${DT_RVC[$H]}]-}" ]', 10 * SLOW)
t.until("hangs on close", tries=int(100 * SLOW))
hpid = result(t, 'echo "${DT_RTCPID[${DT_RVC[$H]}]-}"')
t0 = time.time()
do(t, "dt_del $H")
gone = waitfor(t, '! dt_iswin "$H"', 3 * SLOW)
check("a close the app never answers lets the window go after DT_HOLDMS",
      gone and "did not answer the close" in log(t), log(t)[-600:])
# Worst case, in DT_RTENDSECS (rtview.hibr's default, 5 s): the window goes
# after DT_HOLDMS, the process DT_RTENDSECS after that, the busy grace
# (DT_RTENDBUSY) gives it DT_RTENDSECS again, and the sweep that ends it runs
# once every DT_RTENDSECS -- three periods, three more for the first two,
# and the hold. Scaled by SLOW for a loaded sanitizer gate (#632).
deadline = time.time() + (6 * RTENDSECS + 3) * SLOW
while time.time() < deadline and hpid and not ended(hpid):
    t.collect(0.2)
check("and the process is ended DT_RTENDSECS later",
      hpid and ended(hpid) and "process %s had no window left" % hpid in log(t)
      and time.time() - t0 >= 4.5, (hpid, round(time.time() - t0, 1), log(t)[-400:]))

# The Calculator, hosted, never sourced here.
do(t, "C := dt_new Calculator 16 24 3 92 calc")
waitfor(t, '[ -n "${DT_RTHOST[calc]-}" ]')
check("the desktop never defined the Calculator's functions",
      result(t, 'command -v calc_draw calc_key || echo none') == "none")


def calcshows(steps, expr, out, pen="good"):
    """Send steps, then whether the window shows what calc_draw draws for
    them: the expression on body row 1 in DT_DIM, the answer on row 2 --
    bold in DT_GOOD -- each padded to the body, and its keypad, 7 first."""
    for s in steps:
        t.send(s, settle=0.1, collect=0.1)
    pn = pens(t)
    deadline = time.time() + 5
    while time.time() < deadline:
        t.collect(0.05)
        r, c, h, w = geom(t, "C")
        if shows(t, r + 1, c + 2, expr.ljust(w - 6), pn["dim"], pn["face"]) and \
                shows(t, r + 2, c + 2, out.ljust(w - 6), pn[pen], pn["face"], pen == "good") and \
                shows(t, r + 4, c + 2, " 7  ", pn["ink"], pn["well"]) and \
                shows(t, r + 4, c + 17, " /  ", pn["warn"], pn["well"]):
            return True, ""
    return False, "%s %s %s\n%s" % (geom(t, "C"), expr, out, t.screen().text())


ok, why = calcshows([], "expression", "0")
check("the hosted Calculator's window is what calc_draw draws for a new one", ok, why)
ok, why = calcshows([b"1", b"2", b"+", b"3"], "12+3", "0")
check("keys reach its own _key and its redraw comes back drawn", ok, why)
gr, gc, gh, gw = geom(t, "C")
seven = (gr + 4, gc + 4)
ok, why = calcshows([screen.press(*seven), screen.release(*seven)], "12+37", "0")
check("a click reaches its own _click", ok, why)
ok, why = calcshows([b"\r"], "expression", "49")
check("and enter works it out: 12+37 is 49", ok, why)


def latency(term, n=12):
    """Key to screen, ms, median of n: a digit sent, read until the window
    has changed."""
    g = geom(term, "C")
    out = []
    for i in range(n):
        term.collect(0.15)
        before = rect(term.screen(), *g)
        t0 = time.time()
        os.write(term.fd, str(i % 10).encode())
        term.sent += 1
        while time.time() - t0 < 3:
            term.collect(0.002)
            if rect(term.screen(), *g) != before:
                break
        out.append((time.time() - t0) * 1000)
    return statistics.median(out), max(out)


# The product's own mark for input reaching the screen late
# (wm/latency.hibr's DT_HOLDMS, as this session has it): no echo past it.
lh = latency(t)
hold = int(result(t, 'echo "$DT_HOLDMS"') or 0)
print("key to screen, ms (median, worst): hosted %.1f %.1f; DT_HOLDMS %d" % (lh[0], lh[1], hold))
check("a key's echo is on screen within the desktop's own mark for late input",
      hold > 0 and lh[1] < hold, (lh, hold))
# What one input report costs the desktop, hosted (the pass forced and the
# line said) -- a click on no key.
PER = 'C0=${EPOCHREALTIME/./}; for i in {1..200}; do dt_wincall "$C" calc_click 0 0 left; done; echo $(( (${EPOCHREALTIME/./} - C0) / 200 ))'
print("one input report, us: hosted %s" % result(t, PER))

# The keys the desktop also acts on -- every chord of a shortcut or an app
# launcher's key, plain ones included, and the harness's q -- are each
# declined by the Calculator's own _key, in its own process: each asked
# there through the seam, what waits on the answer told its status
# (DT_RVTOOKST), and one it takes (a digit) counted, so the count can be
# told from no answer at all.
if os.path.exists(SAID + ".took"):
    os.unlink(SAID + ".took")
n = result(t, r'''hk_took() { [ "$DT_RVTOOKST" != 0 ] || echo "$1" >> %s.took; }; ks=($(printf '%%s\n' "${DT_KEYS[@]}" "${DT_APPKEY[@]}") q 1); for k in "${ks[@]}"; do DT_RVTHEN="hk_took $k"; dt_appfn calc calc_key "$C" "$k"; done; echo "${#ks[@]}"''' % SAID)
deadline = time.time() + 5
took = []
while time.time() < deadline:
    t.collect(0.1)
    took = open(SAID + ".took").read().split() if os.path.exists(SAID + ".took") else []
    if took:
        t.collect(0.5)
        took = open(SAID + ".took").read().split()
        break
print("asked of calc_key: %s keys; taken: %s" % (n, took))
check("every key the desktop also acts on is declined by the app's own _key, "
      "and a digit is taken", n.isdigit() and int(n) >= 30 and took == ["1"], (n, took))
t.send(b"\x1b", settle=0.3, collect=0.3)
t.send(b"\x1b", settle=0.3, collect=0.3)
check("and one sent to a hosted window is declined by its own process, said "
      "in the log, and the desktop's own action runs",
      "hosted: key escape declined" in log(t), log(t)[-400:])

t.close()
for f in (CLOSER, HANGER, t.cmdmark, SAID + ".pend", SAID + ".closed", SAID + ".hpid",
          SAID + ".took", scratch("hosted-hosted.hibr")):
    if os.path.exists(f):
        os.unlink(f)

# In an app's own process the desktop's state is read only, and what the
# app changes goes through the desktop (ADR 0050, Gitea #653's guard for
# fam-apply's fix): a kept setting set with dt_set, a window moved with
# dt_move and resized with dt_resize, each read back in the same callback
# as it now stands, with no refusal; a bare write to a setting the app's
# own file keeps is the app's to make and is kept (Gitea #671); and a bare
# write to DT refused, the log naming the file and line that wrote it.
SETR = scratch("hosted-setrapp.hibr")
SETRSRC = r"""command -v dt_app > /dev/null && dt_app setr "Setr" 6 30
ST_VAL="${ST_VAL-one}"
command -v dt_keep > /dev/null && dt_keep ST_VAL
fn setr_draw(int id, int h, int w, int row, int col) {
	console put -p "w$id" 1 1 "val $ST_VAL row ${DT[$id]["row"]}"
}
fn setr_key(int id, key) {
	case $key in
	m)
		if [ "$ST_VAL" = one ]; then dt_set ST_VAL two; else dt_set ST_VAL one; fi
		echo "set $? $ST_VAL" >> %(s)s.setr
		;;
	v)
		dt_move "$id" 9 40
		echo "move $? ${DT[$id]["row"]} ${DT[$id]["col"]}" >> %(s)s.setr
		;;
	z)
		dt_resize "$id" 8 33
		echo "resize $? ${DT[$id]["h"]} ${DT[$id]["w"]}" >> %(s)s.setr
		;;
	x)
		ST_VAL=bare
		echo "bare $? $ST_VAL" >> %(s)s.setr
		;;
	y)
		DT[$id]["row"]=5
		echo "barerow $? ${DT[$id]["row"]}" >> %(s)s.setr
		;;
	*) return 1 ;;
	esac
	return 0
}
""" % {"s": SAID}
open(SETR, "w").write(SETRSRC)
SL = SETRSRC.split("\n")
BARELN = SL.index("\t\tST_VAL=bare") + 1
ROWLN = SL.index('\t\tDT[$id]["row"]=5') + 1
expect(r"%s:%d: DT: the desktop's, read only in an app's own process" % (re.escape(SETR), ROWLN))
if os.path.exists(SAID + ".setr"):
    os.unlink(SAID + ".setr")
t = session("setr", "dt_regload %s" % SETR)
do(t, "S := dt_new Setr 6 30 3 4 setr")
waitfor(t, '[ -n "${DT_RVC[$S]-}" ]', 10 * SLOW)
t.until("val one", tries=int(100 * SLOW))
said = []
for i, k in enumerate((b"m", b"m", b"v", b"z", b"x", b"y")):
    t.send(k)
    deadline = time.time() + 20 * SLOW
    while time.time() < deadline and len(said) <= i:
        t.collect(0.05)
        said = open(SAID + ".setr").read().splitlines() if os.path.exists(SAID + ".setr") else []
check("an app's dt_set of a kept setting is read back at once in its own process, unrefused",
      said[:2] == ["set 0 two", "set 0 one"], (said, log(t)[-600:]))
check("and its dt_move and dt_resize of its window likewise",
      said[2:4] == ["move 0 9 40", "resize 0 8 33"], (said, log(t)[-600:]))
check("a bare write to a setting its own file keeps is kept, unrefused",
      said[4:5] == ["bare 0 bare"] and "%s:%d: ST_VAL:" % (SETR, BARELN) not in log(t),
      (said, log(t)[-600:]))
check("and so is a bare write to DT, the window left where dt_move put it",
      said[5:6] == ["barerow 1 9"] and "%s:%d: DT: the desktop's, read only" % (SETR, ROWLN) in log(t),
      (said, log(t)[-600:]))
t.close()
for f in (SETR, t.cmdmark, SAID + ".setr", SAID + ".pend", scratch("hosted-setr.hibr")):
    if os.path.exists(f):
        os.unlink(f)

# A key held for an app's answer, while the desktop itself is busy: the app
# answers at once, and the desktop then spends twice DT_HOLDMS on its own
# (a ticker, standing in for a long flush of a playing film). The answer is
# in its socket when the next pass begins, and that pass must read it before
# judging the key late: Video's escape was declined, revoked and the
# desktop's own escape run, the app's answer counted against the desktop's
# busy time.
TAKER = scratch("hosted-taker.hibr")
BUSYF = scratch("hosted-busy.flag")
open(TAKER, "w").write(r"""command -v dt_app > /dev/null && dt_app taker "Taker" 6 30
fn taker_draw(int id, int h, int w, int row, int col) {
	console put -p "w$id" 1 1 "takes escape"
}
fn taker_key(int id, key) {
	[ "$key" = escape ] || return 1
	echo "took $key" >> %(s)s.took2
	return 0
}
""" % {"s": SAID})
for f in (SAID + ".took2", BUSYF):
    if os.path.exists(f):
        os.unlink(f)
t = session("takesess", r"""dt_regload %s
tk_busy() {
	[ -n "$DT_RVHOLD" ] && [ -f %s ] || return 0
	command rm -f %s
	local e=$(( ${EPOCHREALTIME/./} / 1000 + 2 * DT_HOLDMS ))
	while (( ${EPOCHREALTIME/./} / 1000 < e )); do :; done
}
dt_ticker tk_busy""" % (TAKER, BUSYF, BUSYF))
do(t, "K := dt_new Taker 6 30 3 4 taker")
waitfor(t, '[ -n "${DT_RVC[$K]-}" ]', 10 * SLOW)
t.until("takes escape", tries=int(100 * SLOW))
# The busy ticker is the stall this check makes on purpose.
expect(r"held: tk_busy held the desktop")
expect(r"late: taker answered")
open(BUSYF, "w").close()
t.send(b"\x1b", settle=0.3, collect=0.3)
deadline = time.time() + 20 * SLOW
while time.time() < deadline and not os.path.exists(SAID + ".took2"):
    t.collect(0.1)
t.collect(1.0)
lg = log(t)
check("a held key the app answers in time is taken though the desktop was busy past "
      "DT_HOLDMS: its answer is read before the key is judged late",
      os.path.exists(SAID + ".took2") and "did not answer key escape" not in lg
      and "key escape declined" not in lg and not os.path.exists(BUSYF),
      (os.path.exists(BUSYF), lg[-600:]))
# A busy app that answers a long queue of input at once has the oldest one
# still waiting asked for after each answer. Every waiting one was read each
# time, so the work grew with the square of the queue: 335 ms in one pass on
# a slow machine (Worca's, 2026-12-27). Few and many now cost about the same.
do(t, "rq() { local n=$1 i a; local -A DT_RVASK=(); for ((i = 1; i <= n; i++)); do "
      'DT_RVASK[$i]="key 77 0 0 0 0 xh"; done; a=${EPOCHREALTIME/./}; '
      "for ((i = 0; i < 50; i++)); do dt_rvrelate 77; done; RQT=$((${EPOCHREALTIME/./} - a)); "
      "RQL=${DT_RVLATE[77]-}; unset DT_RVLATE[77]; }")
rq = []
for n in (2, 400):
    v = []
    for _ in range(3):
        do(t, "rq %d" % n)
        v.append(int(result(t, 'echo "$RQT"') or 0))
    rq.append(min(v))
    old = result(t, 'echo "$RQL"')
print("the oldest waiting input, 50 times, us: %d of 2, %d of 400" % tuple(rq))
check("the oldest input still waiting is found as fast among 400 as among 2",
      0 < rq[0] and rq[1] < 12 * rq[0] and old == "1", (rq, old))
t.close()
for f in (TAKER, BUSYF, t.cmdmark, SAID + ".took2", SAID + ".pend", scratch("hosted-takesess.hibr")):
    if os.path.exists(f):
        os.unlink(f)

# Outside hold an app's pictures reach no display (ADR 0050, "Pictures, by
# hold"), so its own process must not believe it can place pixels, though
# the terminal can and the desktop draws its own pictures there: Video drew
# a picture nowhere on an unheld kitty terminal (Gitea #662). The app asks
# dt_imgreach in its own process and the desktop its own; both are told what
# the terminal and its cells are (dt_imggfx), which a pointer's pixel and a
# picture over the cells need.
GFXA = scratch("hosted-gfxapp.hibr")
open(GFXA, "w").write(r"""command -v dt_app > /dev/null && dt_app gfxa "Gfxa" 6 30
fn gfxa_draw(int id, int h, int w, int row, int col) {
	local g p=no
	g := dt_imggfx
	dt_imgreach && p=yes
	console put -p "w$id" 1 1 "app gfx: $g $p"
	echo "$g $p" > %(s)s.gfxa
}
""" % {"s": SAID})
if os.path.exists(SAID + ".gfxa"):
    os.unlink(SAID + ".gfxa")
p2 = scratch("hosted-gfxsess.hibr")
open(p2, "w").write(SESSION % (load(MOD), WM, "dt_regload %s" % GFXA,
                               scratch("hosted-do-gfx"), scratch("hosted-do-gfx"), scratch("hosted-do-gfx")))
t = Term(p2, rows=30, cols=120, settle=0.6, cellw=8, cellh=16,
         env={"DT_BARTIME": "12:00", "HIBR_GFX": "kitty"})
t.cmdmark = scratch("hosted-do-gfx")
do(t, "G := dt_new Gfxa 6 30 3 4 gfxa")
deadline = time.time() + 20 * SLOW
while time.time() < deadline and not os.path.exists(SAID + ".gfxa"):
    t.collect(0.1)
appg = open(SAID + ".gfxa").read().split() if os.path.exists(SAID + ".gfxa") else []
deskg = result(t, 'p=no; dt_imgreach && p=yes; g := dt_imggfx; echo "$g $p"').split()
check("outside hold an app's own process is told it cannot place pixels, "
      "while the desktop's own answer is yes, and both are told the terminal "
      "and its cells",
      appg == ["kitty", "8", "16", "no"] and deskg == ["kitty", "8", "16", "yes"],
      (appg, deskg, log(t)[-400:]))
t.close()
for f in (GFXA, p2, t.cmdmark, SAID + ".gfxa", SAID + ".pend"):
    if os.path.exists(f):
        os.unlink(f)

# A window's sign-in host, which the menu's Fill Sign-In and its key want at
# once, is worked out in the app's own process after a draw and told to the
# desktop when it changes; the desktop never asks it across (Gitea #659).
# Its _signin was "not carried yet" until 0.99.563: Mail's account dialog
# could not be filled from the Vault in its own process.
SIGN = scratch("hosted-signapp.hibr")
open(SIGN, "w").write(r"""command -v dt_app > /dev/null && dt_app signa "Signa" 6 30
declare -gA SA
fn signa_draw(int id, int h, int w, int row, int col) {
	console put -p "w$id" 1 1 "host ${SA[$id]:-none}"
}
fn signa_key(int id, key) {
	[ "$key" = h ] || return 1
	SA[$id]=mail.example.org
	return 0
}
fn signa_signin(int id) {
	[ -n "${SA[$id]-}" ] || return 1
	ret "${SA[$id]}"
}
""")
p3 = scratch("hosted-signsess.hibr")
open(p3, "w").write(SESSION % (load(MOD), WM, "dt_regload %s" % SIGN,
                               scratch("hosted-do-sign"), scratch("hosted-do-sign"), scratch("hosted-do-sign")))
t = Term(p3, rows=30, cols=120, settle=0.6, env={"DT_BARTIME": "12:00"})
t.cmdmark = scratch("hosted-do-sign")
do(t, "N := dt_new Signa 6 30 3 4 signa")
waitfor(t, '[ -n "${DT_RVC[$N]-}" ]', 10 * SLOW)
t.until("host none", tries=int(100 * SLOW))
before = result(t, 'if h := dt_signhost "$N"; then echo "yes $h"; else echo no; fi')
t.send(b"h")
t.until("host mail.example.org", tries=int(100 * SLOW))
waitfor(t, '[ -n "${DT_RVSIGNH[$N]-}" ]', 10 * SLOW)
after = result(t, 'if h := dt_signhost "$N"; then echo "yes $h"; else echo no; fi')
check("a window's sign-in host is told by its app's own process and answered by the desktop "
      "without asking across: none before the form has one, its host after",
      before == "no" and after == "yes mail.example.org" and "not carried yet" not in log(t),
      (before, after, log(t)[-500:]))
t.close()
for f in (SIGN, p3, t.cmdmark, SAID + ".pend"):
    if os.path.exists(f):
        os.unlink(f)

# A window made larger before its app has drawn at the new size: its new
# rows and columns are its own background meanwhile, never the wallpaper or
# a window behind showing through (Gitea #664). The app here redraws a
# second late at any size but its first, so those frames are the desktop's.
GROW = scratch("hosted-growapp.hibr")
GSLOW = scratch("hosted-grow-slow")
open(GROW, "w").write(r"""command -v dt_app > /dev/null && dt_app growa "Growa" 8 20
fn growa_draw(int id, int h, int w, int row, int col) {
	[ ! -e %s ] || [ "$h" = 6 ] || sleep 1
	console fill -p "w$id" 0 0 "$h" "$w" "#"
}
""" % GSLOW)
p4 = scratch("hosted-growsess.hibr")
open(p4, "w").write(SESSION % (load(MOD), WM, "dt_regload %s" % GROW,
                               scratch("hosted-do-grow"), scratch("hosted-do-grow"), scratch("hosted-do-grow")))
t = Term(p4, rows=30, cols=120, settle=0.6, env={"DT_BARTIME": "12:00"})
t.cmdmark = scratch("hosted-do-grow")
do(t, "G := dt_new Growa 8 20 4 10 growa")
waitfor(t, '[ -n "${DT_RVC[$G]-}" ]', 10 * SLOW)
t.until("#" * 18, tries=int(100 * SLOW))
open(GSLOW, "w").close()
do(t, "dt_resize $G 16 50")
t.collect(0.4)
sc = t.screen()
grown = "".join(sc.row(r)[11:59] for r in range(5, 19))
check("a window grown before its app draws at the new size shows its own "
      "background in the new area, never the wallpaper through it",
      "·" not in grown and "#" in grown, sc)
os.unlink(GSLOW)
t.close()
for f in (GROW, p4, t.cmdmark, SAID + ".pend"):
    if os.path.exists(f):
        os.unlink(f)

# A window woken by a pipe its own app watches, written to steadily and read
# empty every pass -- Boxer's frames, one byte each from the core's thread --
# with nothing else happening: no key, no click, no desktop asking. It is
# drawn for output alone, so each frame is followed by a quiet hold and then
# a listening wait; the writer here tops the pipe up 30 ms after it was read
# empty, so every listening wait begins with the same five bytes the hold
# let in. The console's guard took that for a pipe nobody reads and stopped
# waking for it at 2 s, and the window then kept its last frame until
# something else woke its process. Beside it, the app watches a second pipe
# it never reads, which the guard must still go quiet on: the same
# alternation of quiet holds and listening waits, and nothing reading.
import threading, fcntl, termios, array
PIPE, STUCK = scratch("hosted-pace.fifo"), scratch("hosted-stuck.fifo")
PACER = scratch("hosted-pacer.hibr")
for f in (PIPE, STUCK, SAID + ".fds"):
    if os.path.exists(f):
        os.unlink(f)
os.mkfifo(PIPE)
os.mkfifo(STUCK)
open(PACER, "w").write(r'''command -v dt_app > /dev/null && dt_app pacer "Pacer" 6 30
declare -gA PC
fn pacer_open(int id, ...rest) {
	local fd sfd
	exec {fd}<> %(pipe)s {sfd}<> %(stuck)s
	PC[$id]["fd"]=$fd
	PC[$id]["n"]=0
	PC[$id]["shown"]=-1
	console watch "$fd"
	console watch "$sfd"
	echo "$fd $sfd" > %(said)s.fds
	return 0
}
fn pc_drain(int id) {
	local fd=${PC[$id]["fd"]} c n=${PC[$id]["n"]}
	while read -t 0 -u "$fd"; do
		read -r -n 1 -u "$fd" c || break
		n=$((n + 1))
	done
	PC[$id]["n"]=$n
	return 0
}
fn pacer_idle(int id) {
	pc_drain "$id"
}
fn pacer_dirty(int id) {
	pc_drain "$id"
	[ "${PC[$id]["n"]}" != "${PC[$id]["shown"]}" ]
}
fn pacer_draw(int id, int h, int w, int row, int col) {
	PC[$id]["shown"]=${PC[$id]["n"]}
	console put -p "w$id" 1 1 "read ${PC[$id]["n"]} "
}
''' % {"pipe": PIPE, "stuck": STUCK, "said": SAID})
paced = scratch("hosted-paced.hibr")
open(paced, "w").write("%s. %s\ndt_open\ndt_regload %s\nP := dt_new Pacer 6 30 3 4 pacer\ndt_run\ndt_close\n"
                       % (load(MOD), WM, PACER))
wfd = os.open(PIPE, os.O_RDWR | os.O_NONBLOCK)
sfd = os.open(STUCK, os.O_RDWR | os.O_NONBLOCK)
os.write(sfd, b"stuck")
stop = threading.Event()


def writer():
    """Five bytes 30 ms after the pipe is seen read empty, and never more."""
    empty = None
    while not stop.is_set():
        b = array.array("i", [0])
        fcntl.ioctl(wfd, termios.FIONREAD, b)
        if b[0]:
            empty = None
        elif empty is None:
            empty = time.time()
        elif time.time() - empty >= 0.03:
            os.write(wfd, b"xxxxx")
            empty = None
        time.sleep(0.002)


wt = threading.Thread(target=writer, daemon=True)
wt.start()
p = Term(paced, rows=24, cols=80, settle=0.6, env={"DT_BARTIME": "12:00"})
seen = []
t0 = time.time()
while time.time() - t0 < 4 + 6 * SLOW:
    p.collect(0.05)
    m = re.search(r"read (\d+) ", p.screen().text())
    seen.append((time.time() - t0, int(m.group(1)) if m else None))
stop.set()
wt.join()
fds = open(SAID + ".fds").read().split() if os.path.exists(SAID + ".fds") else ["?", "?"]
plog = log(p)
# The one pipe nobody reads is said in the log on purpose; the other is not
# expected, so a line about it fails the suite's error check as well.
expect(r"console: watched descriptor %s has been ready for \d+ ms with nothing reading it" % fds[1])
p.close()
# The longest the window stood still once its process was up (past the
# first four seconds: the stuck pipe's own two, and the pacer's).
gap, last, since = 0, None, None
for ts, v in seen:
    if v is None:
        continue
    if v != last:
        last, since = v, ts
    elif ts >= 4:
        gap = max(gap, ts - max(since, 4))
check("a hosted window woken by a pipe its app reads every pass, with no input "
      "at all, is drawn on and on: never still for half a second",
      last is not None and last > 100 and gap < 0.5 * SLOW,
      (round(gap, 2), seen[-1:], plog[-600:]))
check("and the console never stops waking for that pipe",
      "watched descriptor %s has been ready" % fds[0] not in plog, plog[-600:])
check("while a pipe the same app watches and never reads is still gone quiet on",
      "watched descriptor %s has been ready" % fds[1] in plog, (fds, plog[-600:]))
os.close(wfd)
os.close(sfd)
for f in (PIPE, STUCK, PACER, paced, SAID + ".fds"):
    if os.path.exists(f):
        os.unlink(f)
# A hosted app drawing while its desktop goes (Gitea #655): the desktop's
# end of the cells channel closed under a frame the app is sending is never
# the app's fault -- the desktop quitting, dying, or letting it go -- so it
# is said as information, once, and never as an error, which the suites'
# check for shell errors read in every session closing on such an app (the
# Browser's). The app's draw takes a fifth of a second (under a stall), so the desktop's
# end is certain to go while a frame is under way; it is drawn again and
# again for a fifo the suite keeps writing to. A desktop killed outright
# leaves its socket where it was, the case the error came from; one that
# quits takes it first. Held and unheld.
import signal, subprocess, shutil, tempfile
BFIFO = scratch("hosted-busy.fifo")
BUSY = scratch("hosted-busy.hibr")
if os.path.exists(BFIFO):
    os.unlink(BFIFO)
os.mkfifo(BFIFO)
open(BUSY, "w").write(r'''command -v dt_app > /dev/null && dt_app busy "Busy" 6 30
declare -gA BZ
fn busy_open(int id, ...rest) {
	local fd
	exec {fd}<> %s
	BZ[$id]=$fd
	console watch "$fd"
	return 0
}
fn busy_idle(int id) {
	local c
	while read -t 0 -u "${BZ[$id]}"; do
		read -r -n 1 -u "${BZ[$id]}" c || break
	done
	return 0
}
fn busy_dirty(int id) {
	busy_idle "$id"
	return 0
}
fn busy_draw(int id, int h, int w, int row, int col) {
	local e=$((${EPOCHREALTIME/./} + 200000))
	while [ "${EPOCHREALTIME/./}" -lt "$e" ]; do :; done
	console put -p "w$id" 1 1 "tick $EPOCHREALTIME"
}
''' % BFIFO)
bfd = os.open(BFIFO, os.O_RDWR | os.O_NONBLOCK)
bstop = threading.Event()


def bwriter():
    while not bstop.is_set():
        try:
            os.write(bfd, b"x")
        except OSError:
            pass
        time.sleep(0.005)


threading.Thread(target=bwriter, daemon=True).start()
bsess = scratch("hosted-busy-s.hibr")
open(bsess, "w").write("%s. %s\ndt_open\ndt_regload %s\nB := dt_new Busy 6 30 3 4 busy\ndt_run\ndt_close\n"
                       % (load(MOD, "build/mods/pty.so", "build/mods/term.so", "build/mods/hold.so"), WM, BUSY))
HOLDC = load("build/mods/pty.so", "build/mods/term.so", "build/mods/hold.so")


def busyend(how, held):
    """A desktop with the busy app drawing, ended by how; what its log says
    of the cells channel, and whether the app had drawn twice first."""
    st = tempfile.mkdtemp(prefix="hosted-busy-")
    env = {"XDG_STATE_HOME": os.path.join(st, "state"), "TMPDIR": st, "DT_BARTIME": "12:00"}
    if held:
        t = Term("-c", HOLDC + "hold new busy %s %s" % (screen.HIBR, bsess), rows=24, cols=80, env=env, settle=1.5)
    else:
        t = Term(bsess, rows=24, cols=80, env=env, settle=0.6)
    t.until(lambda s: s.find("tick") is not None, 100 * SLOW)
    a = re.search(r"tick (\S+)", t.screen().text())
    t.collect(0.8)
    b = re.search(r"tick (\S+)", t.screen().text())
    drew = bool(a and b and a.group(1) != b.group(1))
    lg = log(t)
    m = re.findall(r"desktop: started: hibr \S+, pid (\d+)", lg)
    if how == "kill" and m:
        # The desktop this session started, by the pid it logged; its
        # parent is this suite's own pty child or, held, hold's server.
        os.kill(int(m[-1]), signal.SIGKILL)
    else:
        t.send(b"qy", settle=0.2)
    time.sleep(1.5 * SLOW)
    lg = log(t)
    if held:
        subprocess.run([screen.HIBR, "-c", HOLDC + "hold kill busy"], env=dict(os.environ, **env),
                       capture_output=True)
    t.close()
    shutil.rmtree(st, True)
    return drew, [l for l in lg.splitlines() if "cells:" in l], bool(m)


for held in (False, True):
    for how in ("kill", "quit"):
        drew, said, pid = busyend(how, held)
        check("a hosted app drawing while its %s desktop %s logs no error for the closed cells channel"
              % ("held" if held else "unheld", "is killed" if how == "kill" else "quits"),
              drew and pid and not any("hibr: cells" in l for l in said), (drew, pid, said))
bstop.set()
os.close(bfd)
for f in (BFIFO, BUSY, bsess):
    if os.path.exists(f):
        os.unlink(f)
# --- an app's own key, changed while its window is open ---------------------
# Control Panel > Shortcuts changes DT_AKEY in the desktop (dt_keyset); the app
# matches its keys in its own process (dt_akeyis), so the change has to reach
# it there at once, not when its window is next opened.
AKF = scratch("akt.hibr")
open(AKF, "w").write("""strict
app akt "keys" 1.0
dt_app akt "Akt" 8 40
dt_appaction akt ping "Ping" "alt-p"
declare -g AKN=0
fn akt_draw(int id, int h, int w, int row, int col) {
	local k

	k := dt_akeyof akt ping
	console put -p "w$id" 1 1 "pings=$AKN key=$k   "
}
fn akt_key(int id, k) {
	dt_akeyis akt ping "$k" && AKN=$((AKN + 1))
	return 0
}
""")
akt = session("akt", "dt_regload %s" % AKF)
do(akt, "dt_new Akt 8 40 6 10 akt")
akt.until("pings=0", 100)
akt.send(b"\x1bp", settle=0.3)
ak1 = akt.until("pings=1 key=alt-p", 60)
do(akt, "dt_keyset act:akt:ping alt-j")
ak2 = akt.until("key=alt-j", 60)
akt.send(b"\x1bp", settle=0.3)
akt.send(b"\x1bj", settle=0.3)
akt.until("pings=2", 60)
akt.collect(0.5)
ak3 = akt.screen()
check("an app's own key changed in Shortcuts while its window is open is the new "
      "one there at once, and the old one no more",
      ak1.find("pings=1 key=alt-p") is not None and ak2.find("pings=1 key=alt-j")
      is not None and ak3.find("pings=2 key=alt-j") is not None, (ak1, ak2, ak3))
akt.close()
os.unlink(AKF)
report(38)
