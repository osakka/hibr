#!/usr/bin/env python3
"""A Control Panel pane, a Control Strip module, a screen saver and menu bar
items drawn by their own processes (ADR 0050, the view kinds): the desktop
starts each by its file (dt_rthostk, dt_rthostb), binds a view of its kind
-- `pane` in the panel's window, `strip` in its slot of the strip, `saver`
on the screen, `bar` in the bar's pane for an item that draws itself; a
text item needs none, its text and command told as requests -- the
process draws through its headless console, and the desktop shows the cells
where the in-process code would have drawn, and never draws them itself.
Input goes as a call by name: a click on the strip module, a press, a key
and the wheel in the pane's body, a press the pane declines becoming the
panel's own click, a click on a bar item running its command in its
process and a press on a drawn one reaching its handler. Each ends: the
strip turned off, the panel showing another pane or closing, the saver
stopped, and the process with no view left goes by itself; a bar item whose
process ends goes off the bar. An item's process naming another's item is
refused. A strip module shaped as wiretap's has its context menu built and
its _shown told by its own process, and a helper of its own (_g) is not
taken for a callback the desktop lacks (Gitea #657).

    python3 tests/hostkinds.py

The bar items are the test's own: the tree's text items need a bar hook
(prayer) or two keyboards (keyboard), and its one drawn installable, the
tray, needs a session bus (its pictures from its own process are
tests/hostpix.py's and tests/traymod.py's). The real ones are the Shadow
strip module and the Date & Time pane, each held to what its own _draw
draws, glyphs and pens -- there is no in-process copy to compare with (ADR
0050: sourcing an installable is reading it); Classic Mac, whose frames
move with time, is found on the screen; the pane that records its input is
the test's own. Every one of them is read as the desktop reads an
installable and never run here: the desktop defines none of their
functions.
"""
import os, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen
from screen import Term, check, report, load, tree, scratch, expect

# Every wait is longer under the sanitizers, whose build is several times slower.
SLOW = 4 if os.environ.get("ASAN_OPTIONS") else 1

MOD = tree("build/mods/console.so")
WM = tree("programs/desktop/desktop.hibr")
PANEL = tree("programs/desktop/system/panel.hibr")
SHADOW = tree("programs/desktop/control-strip/shadow.hibr")
DATETIME = tree("programs/desktop/control-panel/datetime.hibr")
SAID = scratch("hostkinds-said")
TPANE = scratch("hostkinds-tpane.hibr")

# The test's own pane: a body that says how many clicks it has had, and
# every input it is given written down with the process it ran in. Its
# _mouse declines a press, which the panel then makes its click.
open(TPANE, "w").write(r'''command -v cp_pane > /dev/null && cp_pane tpane "Test Pane" "+"
TP_N=0
fn tpane_draw(int id, int h, int w, int bx) {
	console pen "$DT_INK" "$DT_FACE"
	console put -p "w$id" 1 "$bx" "clicks $TP_N"
	console put -p "w$id" 2 "$bx" "h=$h w=$w"
}
fn tpane_click(int id, int r, int c) {
	TP_N=$((TP_N + 1))
	printf 'click %%s %%s %%s\n' "$$" "$r" "$c" >> %s
}
fn tpane_key(int id, key) {
	printf 'key %%s %%s\n' "$$" "$key" >> %s
	[ "$key" != escape ]
}
fn tpane_wheel(int id, dir) {
	printf 'wheel %%s %%s\n' "$$" "$dir" >> %s
}
fn tpane_mouse(int id, act, button, int r, int c) {
	printf 'mouse %%s %%s\n' "$$" "$act" >> %s
	[ "$act" != press ]
}
command -v cp_pane > /dev/null && cp_pane tpane2 "Test Pane Two" "+"
fn tpane2_draw(int id, int h, int w, int bx) {
	console pen "$DT_INK" "$DT_FACE"
	console put -p "w$id" 1 "$bx" "pane two, $TP_N staged"
}
''' % ((SAID + ".tp",) * 4))

# Two menu bar items of the test's own: one that is its text and a command,
# one that draws itself and takes a press; and a function the first can be
# told to run, naming the second's item, which is not its own.
TBAR = scratch("hostkinds-tbar.hibr")
DBAR = scratch("hostkinds-dbar.hibr")
open(TBAR, "w").write(r'''TB_N=0
dt_baritem tbar "T:0" tbar_do
dt_barilabel tbar "Test Text"
tbar_do() {
	TB_N=$((TB_N + 1))
	dt_baritem tbar "T:$TB_N" tbar_do
	printf 'do %%s\n' "$$" >> %s
}
tbar_steal() {
	dt_baritem dbar "STOLEN"
}
''' % (SAID + ".bar"))
open(DBAR, "w").write(r'''DB_N=0
dt_baritem dbar "D:0   "
dt_baridraw dbar dbar_draw
dt_baripress dbar dbar_press
fn dbar_draw(int c, int hover) {
	console pen "$DT_ACTIVE" "$DT_BAR" bold
	dt_barput "$c" "D:$DB_N"
}
fn dbar_press(btn, int r, int c) {
	DB_N=$((DB_N + 1))
	dt_baritem dbar "D:$DB_N   "
	printf 'press %%s %%s\n' "$$" "$btn" >> %s
	return 0
}
''' % (SAID + ".bar"))

SESSION = r'''%s. %s
dt_open
DT_NOTEMS=60000
DT_SAVERSECS=100000
%s
CS_SHOW=1
cs_relist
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

# The session: the panel first, the platform's, which dt_regload sources;
# then the strip module, the two panes -- Date & Time's dialogs with its
# file -- and the bar items, each read as every installable is; the savers
# read as the desktop reads them.
HOSTED = "\n".join(["dt_regload %s" % f for f in (PANEL, SHADOW, DATETIME, TPANE, TBAR, DBAR)]
                   + ["DT_SAVER=classicmac", "dt_saverload"])


def session(name, body):
    p = scratch("hostkinds-%s.hibr" % name)
    mark = scratch("hostkinds-do-%s" % name)
    open(p, "w").write(SESSION % (load(MOD), WM, body, mark, mark, mark))
    term = Term(p, rows=30, cols=110, settle=0.6, env={"DT_BARTIME": "12:00"})
    term.mark = mark
    return term


def do(t, cmd):
    """Run cmd in t's desktop, from its ticker, and wait until it is taken."""
    screen.putcmd(t.mark, cmd + "\n")
    deadline = time.time() + 5 * SLOW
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


def waitfor(t, cmd, secs=10):
    """Wait until cmd, a test in the desktop, holds."""
    deadline = time.time() + secs * SLOW
    while time.time() < deadline:
        if result(t, "if %s; then echo yes; else echo no; fi" % cmd) == "yes":
            return True
    return False


def ended(pid):
    """Whether a process has ended, or ended and is not yet reaped."""
    try:
        return open("/proc/%s/stat" % pid).read().rsplit(")", 1)[1].split()[0] == "Z"
    except (OSError, IndexError):
        return True


def waitend(t, pid, secs=4):
    deadline = time.time() + secs * SLOW
    while time.time() < deadline and pid and not ended(pid):
        t.collect(0.1)
    return bool(pid) and ended(pid)


def log(t):
    return open(t.log, errors="replace").read() if os.path.exists(t.log) else ""


def rect(sc, r, c, h, w):
    return [(sc.g[y][x], sc.p[y][x]) for y in range(r, r + h) for x in range(c, c + w)]


def geom(t, var):
    v = result(t, 'echo "${DT[$%s]["row"]} ${DT[$%s]["col"]} ${DT[$%s]["h"]} ${DT[$%s]["w"]}"'
               % (var, var, var, var))
    return [int(x) for x in v.split()] if len(v.split()) == 4 else [0, 0, 1, 1]


def striprow(t):
    """The row the strip is on, by where its one module draws."""
    sc = t.screen()
    for y in range(sc.rows):
        if "]" in "".join(sc.g[y]) and "[" in "".join(sc.g[y]) and "Shadow" in "".join(sc.g[y]):
            return y
    return None


PENS = {}


def pens(t):
    """The theme's colours as the session has them, by name."""
    if not PENS:
        v = result(t, 'echo "$DT_INK $DT_FACE $DT_GOOD $DT_ACTIVE $DT_IDLE $DT_BAR"').split()
        PENS.update(zip(("ink", "face", "good", "active", "idle", "bar"), [x.lower() for x in v]))
    return PENS


def shows(t, r, c, text, fg, bg, bold=False):
    """Whether text is at r, c, every cell of it in the pen fg on bg."""
    sc = t.screen()
    if r is None or r >= sc.rows or "".join(sc.g[r][c:c + len(text)]) != text:
        return False
    return all(sc.style(r, x) == {"fg": fg, "bg": bg, "bold": bold}
               for x in range(c, c + len(text)))


def held(f, secs=6):
    """Read the screen until f() holds or secs pass."""
    deadline = time.time() + secs * SLOW
    while time.time() < deadline:
        t.collect(0.1)
        if f():
            return True
    return False


def shadowshows():
    """Whether the strip shows what shadow_draw draws for DT_SHADOW as the
    desktop has it: Shadow, bold in DT_ACTIVE when on, in DT_IDLE when off,
    on DT_FACE."""
    pn, on = pens(t), result(t, 'echo "$DT_SHADOW"') == "1"
    r = striprow(t)
    if r is None:
        return False
    c = t.screen().col(r, "".join(t.screen().g[r]).find("Shadow"))
    return shows(t, r, c, "Shadow", pn["active" if on else "idle"], pn["face"], on)


def paneshows(var):
    """Whether the panel's window var shows what datetime_draw draws: the
    time, bold in DT_GOOD, on the body's first row from the pane's column,
    and its rows' labels below it in DT_INK, each on DT_FACE."""
    pn = pens(t)
    pr, pc, ph, pw = geom(t, var)
    bx = (result(t, 'echo "${DT_RVXARGS[p$%s]-}"' % var).split() + ["", "", "0"])[2]
    if not bx.isdigit():
        return False
    c = pc + int(bx)
    now = time.time()
    times = [time.strftime("%H:%M:%S", time.localtime(now + d)) for d in (-1, 0)]
    return any(shows(t, pr + 1, c, x, pn["good"], pn["face"], True) for x in times) and \
        all(shows(t, pr + r, c, x, pn["ink"], pn["face"])
            for r, x in ((5, "Menu bar"), (6, "Time zone"), (7, "Date/time"),
                         (8, "Hijri"), (9, "Adjust"), (10, "Week")))


def taken(path):
    return open(path).read().split("\n") if os.path.exists(path) else []


for f in (SAID + ".tp", SAID + ".bar"):
    if os.path.exists(f):
        os.unlink(f)
t = session("hosted", HOSTED)
if result(t, "echo up") != "up":
    st = "gone"
    try:
        st = open("/proc/%d/stat" % t.pid).read().split()[2] + " " + \
            open("/proc/%d/wchan" % t.pid).read()
    except OSError:
        pass
    print("the session did not start (%s), its file %s:\n%s\n%s\n%s" % (
        st, scratch("hostkinds-hosted.hibr"), t.screen().text(), log(t)[-3000:], t.text[-2000:]))
    sys.exit(1)

# The strip module: its own process draws its slot.
do(t, "dt_rthostk strip shadow")
check("the Shadow module's own process says hello and what it has",
      waitfor(t, '[ -n "${DT_RVPC[shadow]-}" ]'), log(t)[-800:])
check("the hosted strip module's slot is what shadow_draw draws, glyphs and "
      "pens, and the desktop never defined its functions",
      held(shadowshows) and result(t, 'command -v shadow_draw shadow_click || echo none') == "none",
      (pens(t), t.screen().text()))
spid = result(t, 'echo "${DT_RTCPID[${DT_RVPC[shadow]}]-}"')
r = striprow(t)
col = "".join(t.screen().g[r]).find("Shadow") if r is not None else -1
was = result(t, 'echo "$DT_SHADOW"')
if r is not None:
    t.send(screen.press(r, col + 1), settle=0.1, collect=0.1)
    t.send(screen.release(r, col + 1), settle=0.1, collect=0.1)
check("a click reaches its own _click, whose setting the desktop takes",
      waitfor(t, '[ "$DT_SHADOW" != "%s" ]' % was, 5),
      (was, result(t, 'echo "$DT_SHADOW"'), log(t)[-600:]))
check("and it redraws in its own process, in the pen of the new value",
      held(shadowshows), (was, t.screen().text()))

# The menu bar items: a text one, all of it told by its own process, and a
# drawn one, whose cells come from its own process into the bar's pane.
do(t, "dt_rthostb tbar; dt_rthostb dbar")


def onbar(term, text, secs=6):
    deadline = time.time() + secs * SLOW
    while time.time() < deadline:
        term.collect(0.1)
        if text in "".join(term.screen().g[0]):
            return True
    return False


def drawn(n):
    """Whether the drawn item shows D:n where dbar_draw draws it: bold in
    DT_ACTIVE on DT_BAR."""
    row = "".join(t.screen().g[0])
    c = row.find("D:%d" % n)
    pn = pens(t)
    return c >= 0 and shows(t, 0, t.screen().col(0, c), "D:%d" % n, pn["active"], pn["bar"], True)


check("a text item's own process puts it on the bar, and a drawn one's draws "
      "its slot in its own pen, and the desktop never defined their functions",
      onbar(t, "T:0") and held(lambda: drawn(0))
      and result(t, 'command -v tbar_do dbar_draw || echo none') == "none", t.screen().text())
row = "".join(t.screen().g[0])
tc, dc = row.find("T:0"), row.find("D:0")
t.send(screen.press(0, tc), settle=0.1, collect=0.1)
t.send(screen.release(0, tc), settle=0.1, collect=0.1)
ok = onbar(t, "T:1")
said = [l for l in taken(SAID + ".bar") if l]
bpid = result(t, 'echo "${DT_RTCPID[${DT_RVB[tbar]}]-}"')
check("a click on the text item runs its command in its own process, whose new "
      "text it tells the desktop",
      ok and "do %s" % bpid in said, (said, bpid, t.screen().text()))
t.send(screen.press(0, dc), settle=0.1, collect=0.1)
t.send(screen.release(0, dc), settle=0.1, collect=0.1)
ok = held(lambda: drawn(1))
dpid = result(t, 'echo "${DT_RTCPID[${DT_RVB[dbar]}]-}"')
check("a press on the drawn item reaches its own handler, and its redraw "
      "comes back drawn",
      ok and "press %s left" % dpid in taken(SAID + ".bar"), (taken(SAID + ".bar"), t.screen().text()))
expect(r"refused: dt_baritem: .* named the bar item dbar, which is not its own")
do(t, 'dt_rttell "${DT_RTCTOK[${DT_RVB[tbar]}]}" tbar_steal')
deadline = time.time() + 3 * SLOW
while time.time() < deadline and "named the bar item dbar" not in log(t):
    t.collect(0.1)
check("an item's process naming another's item is refused, and the item stays",
      "named the bar item dbar, which is not its own" in log(t) and onbar(t, "D:1", 1)
      and "STOLEN" not in t.screen().text(), (taken(SAID + ".bar"), log(t)[-2500:]))
for pid in (bpid, dpid):
    if pid:
        os.kill(int(pid), 15)
check("an item whose process ends goes off the bar, and its view with it",
      waitend(t, bpid) and waitend(t, dpid) and
      waitfor(t, '[ -z "${DT_RVB[*]-}${DT_RVX[bdbar]-}" ]', 3) and
      not onbar(t, "T:1", 1) and not onbar(t, "D:1", 0.5),
      (result(t, 'echo "${!DT_RVB[@]} / ${!DT_RVX[@]}"'), t.screen().text()[:300]))

# Date & Time's pane: its own process draws the body of the panel's window.
do(t, "dt_rthostk pane datetime")
check("the Date & Time pane's own process says what it has",
      waitfor(t, '[ -n "${DT_RVPC[datetime]-}" ]'), log(t)[-800:])
do(t, "P := dt_launch panel datetime")
check("the hosted pane's body is what datetime_draw draws, the time and its "
      "rows, and the desktop never defined its functions",
      held(lambda: paneshows("P"), 8)
      and result(t, 'command -v datetime_draw dtz_draw || echo none') == "none",
      (geom(t, "P"), t.screen().text()))
check("its view is bound in the panel's window, at generation 1",
      result(t, 'echo "${DT_RVXP[p$P]-} ${DT_RVXGEN[p$P]-} ${DT_RVXARGS[p$P]%% *}"')
      .split() == ["datetime", "1", "w" + result(t, 'echo "$P"')],
      result(t, 'echo "${DT_RVXP[p$P]-} ${DT_RVXGEN[p$P]-} ${DT_RVXARGS[p$P]-}"'))
dpid = result(t, 'echo "${DT_RTCPID[${DT_RVPC[datetime]}]-}"')
do(t, "dt_resize $P 28 90")
check("resized, its view is bound again and drawn whole at the new size",
      held(lambda: geom(t, "P")[2] == 28 and paneshows("P"), 8),
      (geom(t, "P"), t.screen().text()))
check("at a generation of its own",
      result(t, 'echo "${DT_RVXGEN[p$P]-}"') == "2", log(t)[-600:])

# The test's own pane: shown in the same window, Date & Time's view goes
# and its process with it.
do(t, "dt_rthostk pane tpane")
waitfor(t, '[ -n "${DT_RVPC[tpane]-}" ]')
do(t, "panel_goto $P tpane")
check("the panel showing another pane lets the first pane's process go",
      waitend(t, dpid) and "process %s had no window" % dpid not in log(t),
      (dpid, log(t)[-600:]))
tpid = result(t, 'echo "${DT_RTCPID[${DT_RVPC[tpane]}]-}"')
pr, pc, ph, pw = geom(t, "P")


def body(text, secs=5):
    deadline = time.time() + secs * SLOW
    while time.time() < deadline:
        t.collect(0.1)
        if text in t.screen().text():
            return True
    return False


check("the test's pane is drawn by its own process", body("clicks 0"), t.screen().text())
bx = (result(t, 'echo "${DT_RVXARGS[p$P]-}"').split() + ["", "", "0"])[2]
bx = int(bx) if bx.isdigit() else 0
br, bc = pr + 2, pc + bx + 2
t.send(screen.press(br, bc), settle=0.1, collect=0.1)
t.send(screen.release(br, bc), settle=0.1, collect=0.1)
check("a press it declines becomes the panel's click, which reaches its "
      "_click in its own process, and its redraw comes back drawn",
      body("clicks 1"), (taken(SAID + ".tp"), t.screen().text()))
said = [l for l in taken(SAID + ".tp") if l]
check("the press first, then the click, each in the pane's own process",
      said[:1] == ["mouse %s press" % tpid] and
      any(l.startswith("click %s " % tpid) for l in said[1:]), (said, tpid))
t.send(b"x", settle=0.2, collect=0.2)
t.send(screen.wheel(br, bc, up=False), settle=0.2, collect=0.2)
deadline = time.time() + 3 * SLOW
while time.time() < deadline and not any(l.startswith("wheel") for l in taken(SAID + ".tp")):
    t.collect(0.1)
said = taken(SAID + ".tp")
check("a key and the wheel reach its _key and _wheel",
      "key %s x" % tpid in said and "wheel %s down" % tpid in said, said)
t.send(b"\x1b", settle=0.3, collect=0.3)
t.send(b"\x1b", settle=0.3, collect=0.3)
check("and a key the desktop also acts on is held for its answer: given to "
      "its _key, declined there, and the desktop's own action runs",
      "hosted: key escape declined; the desktop's own action runs" in log(t)
      and "key %s escape" % tpid in taken(SAID + ".tp"),
      (taken(SAID + ".tp"), log(t)[-1500:]))

# The saver, while the strip module is drawn: it takes the screen, the
# module's slot giving it up, and its frames come from its own process.
do(t, "dt_rthostk saver classicmac")
check("Classic Mac's own process says what it has",
      waitfor(t, '[ -n "${DT_RVPC[classicmac]-}" ]'), log(t)[-800:])
vpid = result(t, 'echo "${DT_RTCPID[${DT_RVPC[classicmac]}]-}"')
g0 = int(result(t, 'echo "${DT_RVXGEN[sshadow]-0}"') or 0)
do(t, "dt_saverstart")


def mac(secs=5):
    deadline = time.time() + secs * SLOW
    while time.time() < deadline:
        t.collect(0.1)
        s = t.screen().text()
        if "[====]" in s and "______________________" in s:
            return s
    return None


NOMAC = 'command -v classicmac_start classicmac_frame || echo none'
first = mac()
calls = result(t, NOMAC)
check("the saver's Mac is on the screen, drawn by its own process: the "
      "desktop never defined the saver's own functions, which it has read",
      first is not None and calls == "none", (calls, t.screen().text()))
moved = False
deadline = time.time() + 4 * SLOW
while time.time() < deadline and first:
    t.collect(0.2)
    s = t.screen().text()
    if "[====]" in s and s != first:
        moved = True
        break
calls = result(t, NOMAC)
check("and its frames keep coming, each shown as it changes, still none of "
      "them drawn here", moved and calls == "none", (calls, t.screen().text()))
t.send(b"z", settle=0.3, collect=0.3)
check("a key ends it, and its process, with no view left, goes by itself",
      waitend(t, vpid) and "[====]" not in t.screen().text(),
      (vpid, log(t)[-600:]))
check("the strip module's slot, given up to the saver, is bound again and "
      "drawn as shadow_draw draws it",
      held(shadowshows) and int(result(t, 'echo "${DT_RVXGEN[sshadow]-0}"') or 0) > g0,
      (result(t, 'echo "${DT_RVXGEN[sshadow]-}"'), t.screen().text()))

# Its file's other pane, shown in the same window, is drawn by the same
# process, which stays: what the first pane staged -- its click count,
# kept nowhere but in that process -- is there when it is shown again.
# Showing the other pane used to let the view go, which left the process
# with none, so it ended, and a draft staged in one pane was lost. One
# cycle can pass by timing, so the cycle -- stage, switch, back -- runs
# ten times: once with the switch made the moment the click is sent, with
# no settle between, and three times with a spinner on every core.
def spinners():
    return [subprocess.Popen(["sh", "-c", "while :; do :; done"])
            for _ in range(os.cpu_count() or 2)]


def staged(n):
    """The count the first pane has staged, shown in each pane in turn."""
    return body("pane two, %d staged" % n), body("clicks %d" % n)


lost, spin, n = [], [], 1
for i in range(10):
    if i == 6:
        spin = spinners()
    if i == 9:
        for sp in spin:
            sp.kill()
            sp.wait()
        spin = []
    t.send(screen.press(br, bc) + screen.release(br, bc), settle=0, collect=0)
    n += 1
    if i != 2:
        body("clicks %d" % n)
    do(t, "panel_goto $P tpane2")
    two = body("pane two, %d staged" % n)
    do(t, "panel_goto $P tpane")
    back = body("clicks %d" % n)
    pid = result(t, 'echo "${DT_RTCPID[${DT_RVPC[tpane]}]-}"')
    if not (two and back and pid == tpid):
        lost.append((i, two, back, pid))
for sp in spin:
    sp.kill()
    sp.wait()
check("another pane of the same file keeps its process, and what the first "
      "staged is there when it is shown again: ten times, one switched at "
      "once and three under load",
      not lost, (lost, tpid, t.screen().text(), log(t)[-800:]))

# Each ends: the panel closing, the strip turned off.
do(t, "dt_del $P")
check("the panel closing lets its pane's process go",
      waitend(t, tpid) and "process %s had no window" % tpid not in log(t),
      (tpid, log(t)[-600:]))
do(t, "CS_SHOW=0; cs_relist")
gone = waitend(t, spid)
check("the strip turned off lets its module's process go, and the desktop "
      "holds none of their views or prefixes",
      gone and waitfor(t, '[ "${#DT_RVX[@]} ${#DT_RVP[@]} ${#DT_RVFN[@]}" = "0 0 0" ]', 3),
      (spid, result(t, 'echo "${!DT_RVX[@]} / ${!DT_RVP[@]} / ${!DT_RVFN[@]}"'), log(t)[-600:]))

t.close()

# A strip module shaped as wiretap's (Gitea #657): its glyph from a helper
# of its own (_g, which only its own process calls), a click opening its
# context menu, which its process builds when the menu opens, and a _shown
# it works out there and tells. The desktop says of none of the three that
# it is not carried: wiretap's three said so in every desktop's log.
TSTRIP = scratch("hostkinds-tstrip.hibr")
HIDE = scratch("hostkinds-tstrip-hide")
open(TSTRIP, "w").write(r"""strict
app tstrip "A strip module of the test's own" 1.0
command -v cs_module > /dev/null && cs_module tstrip Tstrip 4
fn tstrip_shown() {
	[ ! -e %s ]
}
fn tstrip_g() {
	ret "QG"
}
fn tstrip_draw(int row, int col) {
	local g
	g := tstrip_g
	console pen "$DT_INK" "$DT_FACE"
	console put "$row" "$col" "<$g>"
	dt_want 200
}
fn tstrip_click(int row, int col) {
	dt_context_open tstrip "" "$row" "$col"
	return 0
}
fn tstrip_context(id = "") {
	dt_menu "Tstrip"
	dt_item "Tstrip Item One" o :
	dt_item "Tstrip Item Two" t :
	return 0
}
""" % HIDE)
if os.path.exists(HIDE):
    os.unlink(HIDE)
# Named apart from the module's own file, which scratch would otherwise
# give the session's name too.
t = session("wiremod", "dt_regload %s\ndt_regload %s" % (PANEL, TSTRIP))
if result(t, "echo up") != "up":
    print("the wiretap-shaped module's session did not start:\n%s" % log(t)[-2000:])
    sys.exit(1)
do(t, "dt_rthostk strip tstrip")


def tslot():
    sc = t.screen()
    for y in range(sc.rows):
        x = "".join(sc.g[y]).find("<QG>")
        if x >= 0:
            return y, x
    return None


def uncarried(f):
    return [l for l in log(t).split("\n") if "tstrip_%s" % f in l and "carried" in l]


check("its slot shows what its draw put there, the glyph its own _g answered "
      "in its process, and the desktop does not take that helper for a "
      "callback it lacks",
      held(lambda: tslot() is not None) and waitfor(t, '[ -n "${DT_RVPC[tstrip]-}" ]')
      and not uncarried("g"), (uncarried("g"), t.screen().text(), log(t)[-800:]))
ts = tslot()
if ts:
    t.send(screen.press(ts[0], ts[1] + 1), settle=0.1, collect=0.1)
    t.send(screen.release(ts[0], ts[1] + 1), settle=0.1, collect=0.1)
check("a click opens its context menu, built by its own process, with its "
      "items, and nothing says its _context is not carried",
      held(lambda: "Tstrip Item One" in t.screen().text() and "Tstrip Item Two" in t.screen().text())
      and not uncarried("context"), (uncarried("context"), t.screen().text(), log(t)[-800:]))
t.send(b"\x1b", settle=0.2, collect=0.2)
open(HIDE, "w").close()
check("its _shown, worked out in its own process, is told: saying no takes "
      "the module off the strip, and nothing says its _shown is not carried",
      waitfor(t, '[ "${CS_MODS[tstrip]["shown"]-}" = 0 ] && [[ " ${CS_MOD_LIST[*]} " != *" tstrip "* ]]', 6)
      and held(lambda: tslot() is None) and not uncarried("shown"),
      (uncarried("shown"), result(t, 'echo "${CS_MODS[tstrip]["shown"]-unset} / ${CS_MOD_LIST[*]}"'),
       log(t)[-800:]))
t.close()
for f in (TPANE, TBAR, DBAR, SAID + ".bar", t.mark, SAID + ".pend", SAID + ".tp", TSTRIP, HIDE,
          scratch("hostkinds-hosted.hibr"), scratch("hostkinds-wiremod.hibr")):
    if os.path.exists(f):
        os.unlink(f)
report(32)
