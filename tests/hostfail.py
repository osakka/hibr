#!/usr/bin/env python3
"""An app in a process of its own that ends or hangs (ADR 0050, Decision 7
and the not-responding mark): the app's alone, never the desktop's.

    python3 tests/hostfail.py

Ended -- killed, or exiting by itself -- its windows do what Control Panel >
Windows > When an App Quits says: kept showing their last picture with
Reopen offered (keep, the default), its app started again at once (reopen),
or closed (close); one note says it has gone and the log says why, its exit
status or the signal. A reopen that dies again straight away is kept rather
than started for ever.

Hung in its key handler, its window is marked not responding -- never
paused, its input still sent -- while another window answers within half a
second; the stall is a `held:` line, which fails a suite as an in-process
stall does, and the mark goes when the app answers. A key the desktop also
acts on waits for the app's answer at most DT_HOLDMS: then the desktop's
own action runs and the key is revoked, which the app's process drops if it
has not run it and says so if it had.

And a Restart Desktop finds its app processes by their pids across the
exec, and sees each end, rather than leaving it a zombie for the life of
the desktop.
"""
import os, re, sys, time, signal
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen
import slow
from screen import Term, check, report, load, tree, scratch, expect, press, release

MOD = tree("build/mods/console.so")
WM = tree("programs/desktop/desktop.hibr")
SAID = scratch("hostfail-said")
# Input is late, and a desktop key's action stops waiting for an app, only
# past the session's DT_HOLDMS: 300 ms, and eight times that for the
# sanitizer build (screen.py). LATE is what that adds to everything timed
# from it -- the busy pointer, the not-responding mark, the menu bar
# opening anyway -- and to the hanger's spins, which must outlast the hold.
LATE = max(0, int(os.environ["DT_HOLDMS"]) - 300)
VICTIM = scratch("hostfail-victim.hibr")
HANGER = scratch("hostfail-hanger.hibr")
GOOD = scratch("hostfail-good.hibr")
DECLINER = scratch("hostfail-decliner.hibr")
EARLY = scratch("hostfail-early.hibr")

# The victim draws how many keys it was given and its pid; x makes it exit
# with status 3. The hanger spins 5 s on h and 2 s on escape, LATE more
# each, then writes down each key it ran. Good, in a process of its own like
# every app, shows the last key it was given.
open(VICTIM, "w").write(r'''command -v dt_app > /dev/null && dt_app victim "Victim" 6 40
declare -gA VC
fn victim_draw(int id, int h, int w, int row, int col) {
	console put -p "w$id" 1 1 "alive ${VC[$id]:-0}"
	echo "$$" > %s.vpid
}
fn victim_key(int id, key) {
	[ "$key" = x ] && exit 3
	VC[$id]=$((${VC[$id]:-0} + 1))
	return 0
}
''' % SAID)
open(HANGER, "w").write(r'''command -v dt_app > /dev/null && dt_app hanger "Hanger" 6 40
fn hanger_draw(int id, int h, int w, int row, int col) {
	console put -p "w$id" 1 1 "hanger"
	echo "$$" > %s.hpid
}
fn hanger_key(int id, key) {
	local t=0
	case $key in
	h) t=%d ;;
	escape) t=%d ;;
	esac
	t=$((${EPOCHREALTIME/./} + t))
	while [ "${EPOCHREALTIME/./}" -lt "$t" ]; do :; done
	printf '%%s\n' "$key" >> %s.keys
	return 0
}
''' % (SAID, 5000000 + LATE * 1000, 2000000 + LATE * 1000, SAID))
# The decliner writes down each key it is given and declines escape after a
# tenth of a second, inside DT_HOLDMS, as vi declining it to Menu Bar does.
open(DECLINER, "w").write(r'''command -v dt_app > /dev/null && dt_app decliner "Decliner" 6 40
fn decliner_draw(int id, int h, int w, int row, int col) {
	console put -p "w$id" 1 1 "decliner"
	echo "$$" > %s.dpid
}
fn decliner_key(int id, key) {
	printf '%%s\n' "$key" >> %s.dkeys
	[ "$key" = escape ] || return 0
	local t=$((${EPOCHREALTIME/./} + 100000))
	while [ "${EPOCHREALTIME/./}" -lt "$t" ]; do :; done
	return 1
}
''' % (SAID, SAID))
open(GOOD, "w").write(r'''declare -gA GD
fn gd_draw(int id, int h, int w, int row, int col) {
	console put -p "w$id" 1 1 "got: ${GD[$id]:-none}"
}
fn gd_key(int id, key) {
	GD[$id]=$key
	return 0
}
dt_app gd "Good" 6 26
''')
# An app whose process ends as its file is read, before its window is
# bound: exit 3 in its own process only, never in the desktop reading it.
open(EARLY, "w").write(r'''command -v dt_app > /dev/null && dt_app early "Early" 6 40
fn early_draw(int id, int h, int w, int row, int col) {
	console put -p "w$id" 1 1 "early"
}
[ -z "${DT_RTZFILE-}" ] || exit 3
''')

SESSION = r'''%s. %s
dt_open
DT_NOTEMS=60000
dt_regload %s
dt_regload %s
dt_regload %s
dt_regload %s
dt_regload %s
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

# The hang's stalls are what this suite provokes: by the app's own process
# when its call ends, and by the desktop while it waits.
expect(r"held: input:hanger")
# And while it does not answer, a test session's marker is given without
# its answer, which the desktop logs as one: the same stall, named.
expect(r"test idle: \w+ \d+ of hanger asked of an app's process has no answer")
# As is an answer whose drawing waits behind the next hang.
expect(r"test idle: the key to window \d+ of hanger was not said shown")
expect(r"test idle: that input was said shown after all, \d+ ms after it was taken: the key to window \d+ of hanger")
# And the person's input to the hung window reaches the screen late, which
# the desktop names (wm/latency.hibr): the hanger's, and nothing else late.
expect(r"^late: hanger's window reached the screen \d+ ms after the person's input")


def session():
    p = scratch("hostfail.hibr")
    mark = scratch("hostfail-do")
    open(p, "w").write(SESSION % (load(MOD), WM, VICTIM, HANGER, DECLINER, GOOD, EARLY,
                                  mark, mark, mark))
    term = Term(p, rows=30, cols=100, settle=0.6,
                env={"DT_BARTIME": "12:00", "DT_NRMARKMS": str(3000 + LATE)})
    term.mark = mark
    return term


def do(t, cmd):
    """Run cmd in t's desktop, from its ticker, and wait until it is taken."""
    screen.putcmd(t.mark, cmd + "\n")
    deadline = time.time() + 5
    while os.path.exists(t.mark) and time.time() < deadline:
        t.send(b"\x1b[I", settle=0.05, collect=0.05)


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


def firstseen(t, cmd, secs):
    """Whether cmd came to hold in the desktop within secs, and when it was
    last asked and did not: an answer comes a round trip after the desktop
    looked, and under load that trip is most of a second, so only a time
    the desktop was asked and said no shows it late."""
    # Asked until an ask made at or past secs has answered: a deadline on
    # the answers was one on the round trip, and a single trip of 2.46 s,
    # asked at once and answered no, ended the wait with nothing asked
    # after it -- not busy, said of a pointer that was.
    no = None
    deadline = time.time() + secs
    while True:
        asked = time.time()
        if result(t, "if %s; then echo yes; else echo no; fi" % cmd) == "yes":
            return True, no
        no = asked
        if asked >= deadline:
            return False, no


def waitfor(t, cmd, secs=10):
    deadline = time.time() + secs
    while time.time() < deadline:
        if result(t, "if %s; then echo yes; else echo no; fi" % cmd) == "yes":
            return True
    return False


def log(t):
    return open(t.log, errors="replace").read() if os.path.exists(t.log) else ""


def said(t, *words):
    """The log's lines holding any of words, for a failure to show."""
    return [l for l in log(t).splitlines() if any(w in l for w in words)][-12:]


def logwait(t, text, secs=10):
    deadline = time.time() + secs
    while time.time() < deadline:
        if text in log(t):
            return True
        t.collect(0.1)
    return False


def readpid(name, secs=5, old=None):
    f = SAID + name
    deadline = time.time() + secs
    while time.time() < deadline:
        if os.path.exists(f):
            p = open(f).read().strip()
            if p and p != old:
                return p
        time.sleep(0.05)
    return ""


def kill(pid, sig):
    """Signal a process the suite read the pid of; nothing when it read none."""
    if pid:
        try:
            os.kill(int(pid), sig)
        except OSError:
            pass


def gone(pid):
    """Gone and reaped: no /proc entry at all, not even a zombie's."""
    return not os.path.exists("/proc/%s" % pid)


def zombie(pid):
    try:
        return open("/proc/%s/stat" % pid).read().rsplit(")", 1)[1].split()[0] == "Z"
    except (OSError, IndexError):
        return False


def row(t, text):
    f = t.screen().find(text)
    return f[0] if f else None


def notes(t, text):
    return result(t, 'n=0; for i in "${DT_NOTEQ_ORDER[@]}"; do [ "${DT_NOTEQ[$i]["text"]}" = "%s" ] && n=$((n + 1)); done; echo $n' % text)


def hosted(t, app, var, r, c, old=None, pidfile=".vpid", text="alive 0"):
    do(t, "dt_rthost %s" % app)
    waitfor(t, '[ -n "${DT_RTHOST[%s]-}" ]' % app)
    do(t, "%s := dt_new %s 6 40 %d %d %s" % (var, app.capitalize(), r, c, app))
    t.until(text, tries=60, step=0.1)
    return readpid(pidfile, old=old)


for f in (".vpid", ".hpid", ".dpid", ".keys", ".dkeys"):
    if os.path.exists(SAID + f):
        os.unlink(SAID + f)

t = session()

# -- keep, the default: the window stays with its last picture, says its app
# has quit, a key to it is never sent, and one note offers Reopen.
vpid = hosted(t, "victim", "V", 2, 2)
t.send(b"a", settle=0.3, collect=0.3)
t.until("alive 1", tries=40, step=0.1)
vid = result(t, 'echo "$V"')
kill(vpid, signal.SIGKILL)
check("a hosted app killed: the log says it was ended by signal KILL",
      logwait(t, "victim (process %s) was ended by signal KILL (status 137)" % vpid),
      log(t)[-800:])
check("and its window stays, kept, its app's own picture still in it",
      waitfor(t, 'dt_iswin "$V" && [ "${DT_RVC[$V]-}" = - ]', 3)
      and t.until("alive 1", tries=20, step=0.1).find("alive 1") is not None,
      (result(t, 'echo "${DT_RVC[$V]-none}"'), t.screen().text()))
check("its title says the app has quit",
      t.until("Victim (quit)", tries=30, step=0.1).find("Victim (quit)") is not None,
      t.screen().text())
check("one note says so, offering Reopen",
      notes(t, "Victim quit unexpectedly: click to reopen it") == "1",
      result(t, 'for i in "${DT_NOTEQ_ORDER[@]}"; do echo "${DT_NOTEQ[$i]["text"]}"; done'))
t.send(b"a", settle=0.3, collect=0.3)
check("a key to it is sent nowhere, and its picture stays as it was",
      "window %s's app victim has gone; its key is not sent" % vid in log(t)
      and t.screen().find("alive 1") is not None, log(t)[-400:])
# Reopen is on the kept window's own Window menu (the owner, 2026-11-22),
# chosen as a person would: the menu's title clicked, its letter typed.
ok = waitfor(t, 'dt_menus; for m in "${!MI[@]}"; do for n in "${!MI[$m][@]}"; do [ "${MI[$m][$n]["label"]-}" = Reopen ] && [ "${MI[$m][$n]["a0"]-}" = dt_rvreopen ] && exit_ok=1; done; done; [ -n "${exit_ok-}" ]', 3)
check("the kept window's Window menu offers Reopen", ok,
      result(t, 'for m in "${!MI[@]}"; do for n in "${!MI[$m][@]}"; do echo "${MI[$m][$n]["label"]-}"; done; done | tr "\\n" " "'))
f = t.screen().find("Window")
if f and f[0] == 0:
    t.send(press(0, f[1]) + release(0, f[1]), settle=0.3, collect=0.3)
    t.send(b"e", settle=0.3, collect=0.3)
v2 = readpid(".vpid", secs=8, old=vpid)
# A menu left open would take every key after it, so what follows starts
# from a closed one whatever the step above did.
do(t, "dt_mclose")
check("Reopen, from the Window menu, starts the app again in a window where the kept one was",
      v2 and waitfor(t, '! dt_iswin %s && id := dt_appwin victim && [ "${DT[$id]["row"]} ${DT[$id]["col"]}" = "2 2" ] && [ -n "${DT_RVC[$id]-}" ] && [ "${DT_RVC[$id]}" != - ]' % vid, 5)
      and t.until("alive 0", tries=40, step=0.1).find("alive 0") is not None,
      (v2, log(t)[-600:], t.screen().text()))
check("and the kept picture's channel is let go",
      result(t, 'echo "${#DT_RVGONE[@]}"') == "0" and gone(vpid),
      (result(t, 'echo "${!DT_RVGONE[@]}"'), vpid))

# -- reopen at once: the app is started again in the same place, said once;
# and one that dies again straight away is kept, not started for ever.
do(t, "DT_APPGONE=reopen")
kill(v2, signal.SIGTERM)
v3 = readpid(".vpid", secs=8, old=v2)
check("reopen: the app ended by TERM is started again at once, in the same place",
      v3 and logwait(t, "victim (process %s) was ended by signal TERM (status 143)" % v2)
      and waitfor(t, 'id := dt_appwin victim && [ "${DT[$id]["row"]} ${DT[$id]["col"]}" = "2 2" ] && [ "${DT_RVC[$id]-}" != - ]', 5),
      (v3, log(t)[-600:]))
check("with one note saying so",
      notes(t, "Victim quit unexpectedly and was opened again") == "1")
kill(v3, signal.SIGKILL)
check("and one that ends again within seconds is kept, not started again",
      logwait(t, "victim ended again within 10 s of being reopened; its windows are kept instead")
      and waitfor(t, 'id := dt_appwin victim && [ "${DT_RVC[$id]-}" = - ]', 3)
      and readpid(".vpid", secs=1.5, old=v3) == "", log(t)[-600:])
do(t, 'id := dt_appwin victim; dt_del "$id"')
check("a kept window closed goes, with its picture",
      waitfor(t, '! dt_appwin victim > /dev/null && [ "${#DT_RVGONE[@]}" = 0 ]', 3))

# -- close: an app exiting by itself, with status 3, takes its windows.
do(t, "DT_APPGONE=close")
v4 = hosted(t, "victim", "V", 2, 2, old=v3)
t.send(b"x", settle=0.3, collect=0.3)
check("close: an app that exits with status 3 is said to have, and its window goes",
      logwait(t, "victim (process %s) exited with status 3; its windows: close" % v4)
      and waitfor(t, '! dt_iswin "$V"', 3), log(t)[-600:])
check("with one note",
      notes(t, "Victim quit unexpectedly") == "1", notes(t, "Victim quit unexpectedly"))
do(t, "DT_APPGONE=keep")

# -- an app whose process ends before its window is bound -- its file failing
# as it is read, or the process giving up on its cells channel, which a
# fixed two seconds did under a gate's load -- is an app that has gone like
# any other: its window kept with Reopen offered and one note, never a
# blank face for ever with nothing said.
do(t, "E := dt_new Early 6 40 2 50 early")
check("an app whose process ends before its window is bound is said to have gone",
      logwait(t, "exited with status 3; its windows: keep")
      and waitfor(t, '[ "${DT_RVC[$E]-}" = - ]', 5), said(t, "early", "Early"))
check("with one note, as any app that quits",
      notes(t, "Early quit unexpectedly: click to reopen it") == "1",
      result(t, 'for i in "${DT_NOTEQ_ORDER[@]}"; do echo "${DT_NOTEQ[$i]["text"]}"; done'))
do(t, 'dt_del "$E"')

# -- a hang: never paused; while the window has focus the pointer is busy
# after half a second, and its title says not responding after three
# (Control Panel > Mouse); another window answers at once; the stall is
# logged at DT_HOLDMS; both marks go when the app answers.
do(t, "G := dt_new Good 6 26 12 60 gd")
hpid = hosted(t, "hanger", "H", 12, 2, pidfile=".hpid", text="hanger")
hid = result(t, 'echo "$H"')
t.send(b"h", settle=0.05, collect=0.05)
t0 = time.time()
busy, no = firstseen(t, 'p := console pointer; [ "$p" = progress ]', 2 + LATE / 1000)
early = time.time() - t0
late = no - t0 if no is not None else 0
check("while the hung window has focus the pointer is busy, by about half a second",
      busy and late < 1.6 + LATE / 1000, (busy, round(late, 2), round(early, 2)))
t1 = time.time()
g = t.screen().find("got:")
if g:
    t.send(press(g[0], g[1]) + release(g[0], g[1]) + b"x", settle=0, collect=0)
sc = t.until("got: x", tries=50, step=0.02)
took = time.time() - t1
quick = slow.now()
check("a hosted app spinning in its key handler: another window answers a key "
      "within half a second", sc.find("got: x") is not None and took < 0.5 * quick, (round(took, 2), sc.text()))
check("with the focus gone from it, the pointer is not busy",
      waitfor(t, 'p := console pointer; [ "$p" != progress ]', 2),
      result(t, 'console pointer'))
sc = t.until("Hanger (not responding)", tries=60 + LATE // 50, step=0.05)
check("its title says not responding after about three seconds",
      sc.find("Hanger (not responding)") is not None and time.time() - t0 >= 2.5 + LATE / 1000,
      (round(time.time() - t0, 2), sc.text()))
# Not before then: judged by the desktop's own record of the moment it
# marked the window, measured from the key, never by how soon this suite
# got round to looking -- a screen read once the pointer was busy came
# 3.47 s after the key under a gate's load, past the mark's own time.
logwait(t, "marked not responding", 3)
marked = re.findall(r"hanger has not answered its window %s's \S+ in (\d+) ms; "
                    r"marked not responding" % hid, log(t))
check("and its title does not say not responding before then: the desktop "
      "marked it once, no sooner than DT_NRMARKMS after the key",
      len(marked) == 1 and int(marked[0]) >= 3000 + LATE,
      (marked, said(t, "marked not responding")))
check("and the stall is a held: line naming it, as in-process",
      logwait(t, "held: input:hanger has not answered the person's key in window %s" % hid, 3),
      log(t)[-600:])
check("the mark goes when it answers",
      logwait(t, "hanger answered; window %s is no longer marked not responding" % hid, 6)
      and t.until(lambda sc: sc.find("(not responding)") is None, tries=30, step=0.1).find("(not responding)") is None,
      t.screen().text())

# -- a key the desktop also acts on: its action waits for the answer at most
# DT_HOLDMS, then runs and the key is revoked. Escape is Menu Bar's.
do(t, 'dt_raise "$H"; DT_FOCUS=$H')
if os.path.exists(SAID + ".keys"):
    os.unlink(SAID + ".keys")
t0 = time.time()
t.send(b"\x1b", settle=0, collect=0)
opened = waitfor(t, '[ "${MB_OPEN:--1}" != -1 ]', 2 + LATE / 1000)
took = time.time() - t0
early = not os.path.exists(SAID + ".keys")
check("escape to an app taking two seconds over it: the menu bar opens anyway, "
      "before the app has answered", opened and early, (round(took, 2), early))
check("and the key is revoked, which the app's process says had run",
      logwait(t, "had run (ADR 0050, a declined key)", 4)
      and os.path.exists(SAID + ".keys") and open(SAID + ".keys").read().split() == ["escape"],
      (said(t, "revoke", "runtime", "hosted:"), open(SAID + ".keys").read() if os.path.exists(SAID + ".keys") else None))
do(t, "dt_mclose")
if os.path.exists(SAID + ".keys"):
    os.unlink(SAID + ".keys")
t.send(b"h", settle=0.05, collect=0.05)
time.sleep(0.2)
t0 = time.time()
t.send(b"\x1b", settle=0, collect=0)
opened = waitfor(t, '[ "${MB_OPEN:--1}" != -1 ]', 2 + LATE / 1000)
took = time.time() - t0
early = not os.path.exists(SAID + ".keys")
check("escape behind a key the app is still spinning on: the menu opens before "
      "the app has answered either", opened and early, (round(took, 2), early))
check("and the revoked key is dropped by the app's process, never run",
      logwait(t, "before it ran; dropped", 6 + LATE / 1000)
      and os.path.exists(SAID + ".keys") and open(SAID + ".keys").read().split() == ["h"],
      (said(t, "revoke", "runtime", "hosted:"), open(SAID + ".keys").read() if os.path.exists(SAID + ".keys") else None))
do(t, "dt_mclose")

# -- Only the one call whose decline runs the desktop's action holds it: a
# desktop key reaching a window's _key from anywhere else -- typed in by a
# paste, an input method -- is plain input, never held, never declined.
if os.path.exists(SAID + ".keys"):
    os.unlink(SAID + ".keys")
got = result(t, 'dt_wincall "$H" hanger_key q; echo "${DT_RVHOLD:-none}"')
time.sleep(0.6)
t.collect(0.2)
check("a desktop key typed into a hosted window from elsewhere is sent, never held",
      got == "none" and "hosted: key q declined" not in log(t)
      and os.path.exists(SAID + ".keys") and open(SAID + ".keys").read().split() == ["q"],
      (got, said(t, "hosted:", "revoke")))

# -- What is typed behind a held key waits for its answer and goes where
# the key's action sends it: escape declined opens the menu bar, and the
# down arrow typed with it moves in the menu, never reaching the app.
hosted(t, "decliner", "D", 21, 2, pidfile=".dpid", text="decliner")
t.collect(0.3)
if os.path.exists(SAID + ".dkeys"):
    os.unlink(SAID + ".dkeys")
t.send(b"\x1b\x1b[B", settle=0.3, collect=0.3)
opened = waitfor(t, '[ "${MB_OPEN:--1}" != -1 ]', 2)
time.sleep(0.4)
t.collect(0.2)
dk = open(SAID + ".dkeys").read().split() if os.path.exists(SAID + ".dkeys") else None
check("input typed behind a held key waits for its answer and goes where the "
      "key's action sends it", opened and dk == ["escape"], (opened, dk, said(t, "hosted:")))
do(t, "dt_mclose")

# -- Restart Desktop keeps an app process whose code is what is on disk (the
# owner, 2026-11-22): it joins the restarted desktop, and its zygote -- the
# desktop's own child, the app processes' parent -- is kept with it.
before = log(t).count("quit unexpectedly")
hp = readpid(".hpid", secs=1)
zp = result(t, 'echo "$DT_RTZPID"')
n0 = len(log(t))
do(t, "dt_restart")
# Failed, it shows every line logged from the restart on -- the app
# processes' and the zygote's as well as the desktop's, which all write to
# the one log -- since what was decided is said only there: "0 of them
# kept" and why the zygote was not current (Gitea #630).
check("after Restart Desktop an app process whose code is current is kept and "
      "joins the restarted desktop, its zygote kept with it",
      logwait(t, "joined the restarted desktop", 10) and not gone(hp) and not gone(zp)
      and result(t, 'echo "$DT_RTZPID"') == zp,
      (hp, zombie(hp), zp, zombie(zp), log(t)[n0:]))
check("and a restart is no app quitting: no note, nothing reopened",
      log(t).count("quit unexpectedly") == before and "reopened" not in log(t)[log(t).find("restarting into"):],
      log(t)[-600:])

t.quit(b"q", 1.5)
t.close()
for f in (VICTIM, HANGER, DECLINER, GOOD, t.mark, scratch("hostfail.hibr")):
    if os.path.exists(f):
        os.unlink(f)

# -- Restart Desktop while a hosted window's close is held: the desktop has
# asked its app's process to close it and holds it for the answer. In its
# own process the window is already gone once _close returns, so it is
# neither stashed nor written down for the restarted desktop. The app's
# file is made newer than its process, so the process is not kept and
# nothing else is waited for: the restart writes the windows at once,
# with the close still asked. A bare window beside it is written down and
# comes back, so the closing one's absence is the restart's choice.
CLOSER = scratch("hostfail-closer.hibr")
open(CLOSER, "w").write(r'''command -v dt_app > /dev/null && dt_app closer "Closer" 6 40
fn closer_draw(int id, int h, int w, int row, int col) {
	console put -p "w$id" 1 1 "closer"
	echo "$$" > %s.cpid
}
fn closer_close(int id) {
	echo "$$ $id" >> %s.closed
	return 0
}
''' % (SAID, SAID))
for f in (".cpid", ".closed", ".rvc"):
    if os.path.exists(SAID + f):
        os.unlink(SAID + f)
# The app is registered before dt_open, as a session's apps are: the
# restarted desktop puts its windows back as it opens, and one of an app
# not registered yet would be left closed whatever the restart wrote.
p2 = scratch("hostfail-restart.hibr")
open(p2, "w").write(SESSION.replace(
    "dt_open\nDT_NOTEMS=60000\n"
    "dt_regload %s\ndt_regload %s\ndt_regload %s\ndt_regload %s\ndt_regload %s\n",
    "dt_regload %s\ndt_open\nDT_NOTEMS=60000\n")
    % (load(MOD), WM, CLOSER, t.mark, t.mark, t.mark))
t = Term(p2, rows=30, cols=100, settle=0.6, env={"DT_BARTIME": "12:00"})
t.mark = scratch("hostfail-do")
cpid = hosted(t, "closer", "C", 2, 2, pidfile=".cpid", text="closer")
do(t, "B := dt_new Bare 5 20 14 50")
t.until("Bare", tries=40, step=0.1)
ahead = time.time() + 3600
os.utime(CLOSER, (ahead, ahead))
n0 = len(log(t))
do(t, 'dt_del "$C"; echo "${DT_RVCLOSE[$C]-}" > %s.rvc; dt_restart' % SAID)
logwait(t, "restarting into", 10)
deadline = time.time() + 15
while time.time() < deadline and log(t)[n0:].count("desktop: started:") < 1:
    t.collect(0.1)
wins = result(t, '{ dt_wins; for i in "${DT_WINS[@]}"; do printf "%s:%s," "${DT[$i]["app"]-}" "${DT[$i]["title"]-}"; done; echo; }')
rvc = open(SAID + ".rvc").read().strip() if os.path.exists(SAID + ".rvc") else ""
after = log(t)[n0:]
check("a Restart Desktop while a hosted window's close is held goes on at once, "
      "and asks the closing window's process nothing of it",
      rvc != "" and "restarting into" in after and "waits for" not in after
      and "whose _close has run here" not in after and "(stash)" not in after,
      (rvc, [l for l in after.splitlines() if "restart" in l or "stash" in l or "_close" in l][-10:]))
check("and the restarted desktop brings the closing window back nowhere, the "
      "window beside it as ever",
      ":Bare," in wins and "closer:" not in wins and os.path.exists(SAID + ".closed"),
      (wins, os.path.exists(SAID + ".closed")))
deadline = time.time() + 10
while time.time() < deadline and cpid and not gone(cpid):
    t.collect(0.1)
errs = [m.group(1).decode("utf8", "replace") for m in screen.ERROR.finditer(log(t).encode())]
errs = [e for e in errs if not any(x.search(e) for x in screen.EXPECTED)]
check("and its app's process, not kept, ends with the desktop it belonged to, "
      "with no shell error in that session",
      cpid and gone(cpid) and not errs, (cpid, zombie(cpid), errs))
t.quit(b"q", 1.5)
t.close()
for f in (CLOSER, p2, t.mark):
    if os.path.exists(f):
        os.unlink(f)
for f in (".pend", ".vpid", ".hpid", ".dpid", ".keys", ".dkeys", ".cpid", ".closed", ".rvc"):
    if os.path.exists(SAID + f):
        os.unlink(SAID + f)
report(35)
