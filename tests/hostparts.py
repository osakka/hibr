#!/usr/bin/env python3
"""A bundle as one process, a rows pane, a bar hook and a bar pop-up drawn
by their own processes (ADR 0050, the view kinds): starting a bundle's bar
item starts its app's process, which reads the app's file and each part it
declares (`# part:`), so the item, its pane and its hook are that
process's; the bar hook runs there and no longer here, waking for a
setting it reads; the item's pop-up is a view of its own on the screen,
its key and its press sent there; a Control Panel pane of rows -- the
test's own, a part of the bundle, and the real Mouse pane -- is drawn and
worked by the panel's own rows (widgets/rows.hibr) in its process, cell
for cell what the panel draws in-process, a checkbox, an action, a list
and a step reaching the pane's own functions there. Another bundle's item
or pane named by a bundle's process is refused, and a pane that holds its
process past a stall is named held, as one in the desktop is.

    python3 tests/hostparts.py

Nothing of the bundle is sourced: its app, its pane and its item are each
read as the desktop reads an installable (dt_regload), and run only in their
own process. There is no in-process copy to compare with (ADR 0050:
sourcing an installable is reading it), so each view is held to what its
own code draws: the rows in their order, in the pens the panel's rows give
them, a checkbox's state, a stepped value, the count an action leaves.
"""
import os, shutil, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen
from screen import Term, check, report, load, tree, scratch, expect

SLOW = 4 if os.environ.get("ASAN_OPTIONS") else 1
MOD = tree("build/mods/console.so")
WM = tree("programs/desktop/desktop.hibr")
PANEL = tree("programs/desktop/system/panel.hibr")
MOUSE = tree("programs/desktop/control-panel/mouse.hibr")
DATETIME = tree("programs/desktop/control-panel/datetime.hibr")
SAID = scratch("hostparts-said")
# A stall made here is four thirds of the session's DT_HOLDMS on the
# processor (screen.py: 300 ms, and eight times that for the sanitizer
# build), in clock ticks -- room for the desktop to look at the process
# between the mark and the stall's end; spun for no longer than END
# microseconds by the clock.
TICKS = int(os.environ["DT_HOLDMS"]) * 4 // 30
END = 4000000 * SLOW
ROOT = scratch("hostparts-tree")
for d in ("apps", "control-panel", "menubar"):
    os.makedirs(os.path.join(ROOT, d), exist_ok=True)
APP = os.path.join(ROOT, "apps", "tbun.hibr")
BPANE = os.path.join(ROOT, "control-panel", "tbunp.hibr")
BBAR = os.path.join(ROOT, "menubar", "tbunb.hibr")
OPANE = os.path.join(ROOT, "control-panel", "opane.hibr")
OBAR = os.path.join(ROOT, "menubar", "obar.hibr")
SPANE = os.path.join(ROOT, "control-panel", "slowp.hibr")
# A bar item alone in its file, no window, whose text its ticker sets once
# the desktop is up -- as the catalogue's Network and Sound items set
# theirs -- so its file's own lines put it there empty (Gitea #699).
TTK = os.path.join(ROOT, "menubar", "ttick.hibr")
# A terminal of the test's own, in the desktop in both sessions: what a
# window of it was made to run, written down as it opens.
TERM = scratch("hostparts-term.hibr")
open(TERM, "w").write(r'''fn term_draw(int id, int h, int w, int row, int col) {
	:
}
fn term_open(int id, arg = "") {
	printf 'term %%s %%s\n' "${DT[$id]["cmd0"]-} ${DT[$id]["cmd1"]-}" "${DT[$id]["openself"]-}" >> %s
}
command -v dt_app > /dev/null && dt_app term "Terminal" 10 40
''' % SAID)

# The bundle: an app with no window, whose parts are a rows pane and a bar
# item with a hook and a pop-up; two functions it can be told to run, each
# naming what is another's.
open(APP, "w").write(r'''# A bundle of the test's own.
# part: control-panel/tbunp.hibr
# part: menubar/tbunb.hibr
# part: control-panel/shp.hibr
command -v dt_app > /dev/null && dt_app tbun "Test Bundle" 10 30
tbun_steal() {
	dt_baritem obar "STOLEN"
}
tbun_rowsof() {
	dt_rvrowsfound opane "stolen rows"
}
tbun_claim() {
	local l
	l := dt_rtline has opane draw key
	send "$DT_RTFD" "$l"
}
''')
open(BPANE, "w").write(r'''command -v cp_pane > /dev/null && cp_pane tbunp "Bundle Pane" "+"

TBP_ON=0
TBP_N=0
TBP_V=a
TBP_HOME="${TBP_HOME-start}"
command -v dt_keep > /dev/null && dt_keep TBP_HOME
fn tbunp_inplace(v) {
	printf -v TBP_HOME '%%s' "$v"
	cp_save
}
fn tbunp_rows(int w) {
	CP[$w][0]["kind"]=head; CP[$w][0]["text"]="Bundle"
	CP[$w][1]["kind"]=set; CP[$w][1]["text"]="Switch"; CP[$w][1]["key"]=sw
	CP[$w][1]["wtype"]=bool; CP[$w][1]["val"]=off
	[ "$TBP_ON" = 1 ] && CP[$w][1]["val"]=on
	CP[$w][2]["kind"]=set; CP[$w][2]["text"]="Letter"; CP[$w][2]["key"]=lt
	cp_choice "$w" 2 "$TBP_V" tbunp_setv a b c
	CP[$w][3]["kind"]=action; CP[$w][3]["text"]="Count $TBP_N"; CP[$w][3]["key"]=go
	CP[$w][3]["val"]=""
	CP[$w][4]["kind"]=key; CP[$w][4]["text"]="Zoom Key"; CP[$w][4]["key"]=zoom
	CP[$w][4]["val"]=${DT_KEYS["zoom"]-}
	ret 5
}
fn tbunp_do(int w, key, int dir) {
	case $key in
	sw) TBP_ON=$((1 - TBP_ON)) ;;
	go) TBP_N=$((TBP_N + 1)) ;;
	esac
	printf 'do %%s %%s\n' "$$" "$key" >> %s
}
fn tbunp_setv(int w, v) {
	TBP_V=$v
	printf 'set %%s %%s\n' "$$" "$v" >> %s
}
''' % (SAID, SAID))
open(TTK, "w").write(r'''command -v dt_app > /dev/null && dt_app ttk "Tick App" 6 20
dt_baritem ttick ""
dt_barilabel ttick "Tick Item"
TTK_SET=
ttick_tick() {
	[ -n "$TTK_SET" ] && return 0
	TTK_SET=1
	dt_baritem ttick "T:on"
	dt_appvia ttgone "Tick Gone" ttk
	dt_appunvia ttk
	dt_appvia ttvia "Tick Via" ttk
}
dt_ticker ttick_tick
''')
open(BBAR, "w").write(r'''dt_baritem tbunb "B:-"
dt_barilabel tbunb "Bundle Item"
dt_baripress tbunb tbunb_press
dt_barhook tbunb_hook
TBB_K=
TBB_P=0
tbunb_hook() {
	[ "$DT_NOTEMS" = "$TBB_K" ] && return 0
	TBB_K=$DT_NOTEMS
	dt_baritem tbunb "B:$TBB_K"
	printf 'hook %%s %%s\n' "$$" "$TBB_K" >> %s
	return 0
}
fn tbunb_press(btn, int r, int c) {
	dt_baripop tbunb tbunb 4 20
	return 0
}
fn tbunb_popdraw(int r, int c, int h, int w) {
	console put "$((r + 1))" "$((c + 2))" "POP $TBB_P"
}
fn tbunb_popkey(key) {
	[ "$key" = x ] || return 1
	TBB_P=$((TBB_P + 1))
	printf 'popkey %%s\n' "$$" >> %s
	return 0
}
fn tbunb_popmouse(act, int r, int c) {
	printf 'popmouse %%s %%s\n' "$$" "$act" >> %s
	[ "$act" = press ] || return 0
	# A third past DT_HOLDMS on the processor, as a stall is judged,
	# however loaded the box.
	local s t0 end=$((${EPOCHREALTIME/./} + %d))
	local -a f
	read -r s < /proc/$$/stat
	f=(${s##*) })
	t0=$((f[11] + f[12]))
	while [ "${EPOCHREALTIME/./}" -lt "$end" ]; do
		read -r s < /proc/$$/stat
		f=(${s##*) })
		[ $((f[11] + f[12] - t0)) -lt %d ] || break
	done
}
''' % (SAID, SAID, SAID, END, TICKS))
# A second bundle, which declares the first's shared pane too (as Calendar
# and Contacts both declare pimset), and that pane.
APP2 = os.path.join(ROOT, "apps", "tbun2.hibr")
SHP = os.path.join(ROOT, "control-panel", "shp.hibr")
open(APP2, "w").write("# A second bundle of the test's own.\n# part: control-panel/shp.hibr\n"
                      'command -v dt_app > /dev/null && dt_app tbun2 "Test Bundle Two" 10 30\n')
open(SHP, "w").write(r'''command -v cp_pane > /dev/null && cp_pane shp "Shared Part" "+"
command -v dt_app > /dev/null && dt_app shpd "Shared Dialog" 6 34 "" "" fixed hidden
fn shp_draw(int id, int h, int w, int bx) {
	console put -p "w$id" 1 "$bx" "shared $$"
}
declare -gA SHPD
fn shp_open() {
	local rid
	rid := dt_new "Shared Dialog" 6 34 3 40 shpd
	SHPD[$rid]="filled by $$"
}
fn shpd_draw(int id, int h, int w, int row, int col) {
	console put -p "w$id" 1 1 "${SHPD[$id]:-EMPTY}"
}
''')
# Two bundles whose pane file also registers a dialog app, each started
# by none of the above.
TB3, TB3P = os.path.join(ROOT, "apps", "tb3.hibr"), os.path.join(ROOT, "control-panel", "tb3p.hibr")
TB4, TB4P = os.path.join(ROOT, "apps", "tb4.hibr"), os.path.join(ROOT, "control-panel", "tb4p.hibr")
for app, pane, n in ((TB3, TB3P, "tb3"), (TB4, TB4P, "tb4")):
    open(app, "w").write('# part: control-panel/%sp.hibr\ncommand -v dt_app > /dev/null && dt_app %s "%s" 10 30\n'
                         % (n, n, n.upper()))
    open(pane, "w").write('command -v cp_pane > /dev/null && cp_pane %sp "%s Pane" "+"\n'
                          'command -v dt_app > /dev/null && dt_app %sd "%s Dialog" 6 30 "" "" fixed hidden\n'
                          'fn %sp_draw(int id, int h, int w, int bx) { console put -p "w$id" 1 "$bx" "%s"; }\n'
                          'fn %sd_menus() { dt_menu "File"; dt_item "Close" dt_close; }\n'
                          % (n, n.upper(), n, n.upper(), n, n, n))
# A bundle the generated table (mirrors.hibr) already knows, as a catalogue
# app is: its pane keeps a setting the table does not list -- one the app
# added after the table was made, as the Browser's BW_IMAGES (Gitea #673).
TB5, TB5P = os.path.join(ROOT, "apps", "tb5.hibr"), os.path.join(ROOT, "control-panel", "tb5p.hibr")
open(TB5, "w").write('# part: control-panel/tb5p.hibr\ncommand -v dt_app > /dev/null && dt_app tb5 "TB5" 10 30\n')
open(TB5P, "w").write(r'''command -v cp_pane > /dev/null && cp_pane tb5p "TB5 Pane" "+"
TB5_V="${TB5_V-a}"
command -v dt_keep > /dev/null && dt_keep TB5_V
fn tb5p_draw(int id, int h, int w, int bx) { console put -p "w$id" 1 "$bx" "tb5"; }
fn tb5p_say() { printf 'tb5 %%s %%s\n' "$$" "$TB5_V" >> %s; }
''' % SAID)
# Another's: a pane and an item no bundle declares, and a pane that holds
# its process a quarter of a second each time it draws, and TICKS of its
# processor time on a click -- counted on the processor, since that is how
# a stall is judged, so a loaded box cannot make it a mere slow call.
open(OPANE, "w").write(r'''command -v cp_pane > /dev/null && cp_pane opane "Other Pane" "+"
fn opane_draw(int id, int h, int w, int bx) {
	console put -p "w$id" 1 "$bx" "other"
}
''')
open(OBAR, "w").write('dt_baritem obar "O:1"\n')
open(SPANE, "w").write(r'''command -v cp_pane > /dev/null && cp_pane slowp "Slow Pane" "+"
fn slowp_draw(int id, int h, int w, int bx) {
	local t=$((${EPOCHREALTIME/./} + 250000))
	while [ "${EPOCHREALTIME/./}" -lt "$t" ]; do :; done
	console put -p "w$id" 1 "$bx" "slow"
}
fn slowp_click(int id, int r, int c) {
	local s t0 end=$((${EPOCHREALTIME/./} + %d))
	local -a f
	read -r s < /proc/$$/stat
	f=(${s##*) })
	t0=$((f[11] + f[12]))
	while [ "${EPOCHREALTIME/./}" -lt "$end" ]; do
		read -r s < /proc/$$/stat
		f=(${s##*) })
		[ $((f[11] + f[12] - t0)) -lt %d ] || break
	done
}
''' % (END, TICKS))

SESSION = r'''%s. %s
dt_open
DT_NOTEMS=60000
DT_SAVERSECS=100000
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
# The session: the panel first, the platform's, which dt_regload sources;
# then every installable read, as the desktop reads one -- each bundle's app
# before its parts, whose headers say whose they are.
HOSTED = 'DT_RTKNOWN["apps/tb5.hibr"]=1\n' + "\n".join("dt_regload %s" % f for f in (
    PANEL, MOUSE, APP, BPANE, BBAR, TTK, OPANE, OBAR, SPANE, DATETIME, TERM, APP2, SHP, TB3, TB3P, TB4, TB4P, TB5, TB5P))


def session(name, body, env=None):
    p = scratch("hostparts-%s.hibr" % name)
    mark = scratch("hostparts-do-%s" % name)
    open(p, "w").write(SESSION % (load(MOD), WM, body, mark, mark, mark))
    term = Term(p, rows=30, cols=110, settle=0.6, env=dict({"DT_BARTIME": "12:00"}, **(env or {})))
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
    deadline = time.time() + secs * SLOW
    while time.time() < deadline:
        if result(t, "if %s; then echo yes; else echo no; fi" % cmd) == "yes":
            return True
    return False


def log(t):
    return open(t.log, errors="replace").read() if os.path.exists(t.log) else ""


def said():
    return [l for l in open(SAID).read().split("\n") if l] if os.path.exists(SAID) else []


def saidwait(line, secs=5):
    deadline = time.time() + secs * SLOW
    while time.time() < deadline and line not in said():
        t.collect(0.1)
    return line in said()


def rect(sc, r, c, h, w):
    return [(sc.g[y][x], sc.p[y][x]) for y in range(r, r + h) for x in range(c, c + w)]


def geom(t, var):
    v = result(t, 'echo "${DT[$%s]["row"]} ${DT[$%s]["col"]} ${DT[$%s]["h"]} ${DT[$%s]["w"]}"'
               % (var, var, var, var))
    return [int(x) for x in v.split()] if len(v.split()) == 4 else [0, 0, 1, 1]


def body(term):
    """The pane's body in the panel's window: right of its list, inside its
    frame -- the list differs, the hosted session having more panes."""
    r, c, h, w = geom(term, "P")
    lw = result(term, 'echo "${PW[$P]["lw"]-}"')
    lw = int(lw) if lw.isdigit() else 19
    return [r + 1, c + lw + 2, h - 2, w - lw - 3]


PENS = {}


def pens(term):
    """The theme's colours as the session has them, by name."""
    if not PENS:
        v = result(term, 'echo "$DT_INK $DT_FACE $DT_DIM $DT_SELINK $DT_ACTIVE"').split()
        PENS.update(zip(("ink", "face", "dim", "selink", "active"), [x.lower() for x in v]))
    return PENS


def bodyrows(term):
    """The body's rows, each the text of the pane's side of the panel."""
    r, c, h, w = body(term)
    sc = term.screen()
    return ["".join(sc.g[y][c:c + w]).strip() for y in range(r, min(r + h, sc.rows))]


def rowsare(term, want, secs=6):
    """Read until the pane's body holds the rows want, in that order, each
    a row that starts with its text -- what the pane's _rows built, as the
    panel's rows draw them -- or secs pass. Answers (ok, what it showed)."""
    deadline = time.time() + secs * SLOW
    got = []
    while time.time() < deadline:
        term.collect(0.1)
        got = [x for x in bodyrows(term) if x]
        i = 0
        for x in got:
            if i < len(want) and x.startswith(want[i]):
                i += 1
        if i == len(want):
            return True, got
    return False, got


def rowpen(term, text):
    """The pen of a row's first letter, as Screen.style gives it."""
    rr, cc = find(term, text)
    return term.screen().style(rr, term.screen().col(rr, cc)) if rr is not None else None


def penwait(f, secs=6):
    deadline = time.time() + secs * SLOW
    while time.time() < deadline:
        t.collect(0.1)
        if f():
            return True
    return False


def rowline(term, text):
    rr, _ = find(term, text)
    return "".join(term.screen().g[rr]) if rr is not None else ""


def onscreen(term, text, secs=6):
    deadline = time.time() + secs * SLOW
    while time.time() < deadline:
        term.collect(0.1)
        if text in term.screen().text():
            return True
    return False


def find(term, text):
    sc = term.screen()
    for y in range(sc.rows):
        x = "".join(sc.g[y]).find(text)
        if x >= 0:
            return y, x
    return None, None


def click(term, r, c):
    term.send(screen.press(r, c), settle=0.1, collect=0.1)
    term.send(screen.release(r, c), settle=0.1, collect=0.1)


if os.path.exists(SAID):
    os.unlink(SAID)
t = session("hosted", HOSTED)
if result(t, "echo up") != "up":
    print("the session did not start:\n%s\n%s" % (t.screen().text(), log(t)[-3000:]))
    sys.exit(1)

# The bundle's bar item, with its hook registered as the desktop read its
# file: the bar runs the hook, which starts the item's app's process by
# itself -- never started here as well, or there would be two -- and that
# process reads the app's file and each part, so the item, its pane and its
# hook are that process's.
check("a bundle's bar item, read, starts its app's process by itself, which "
      "says hello as the app and has the bundle's pane and item both",
      waitfor(t, '[ -n "${DT_RVPC[tbunp]-}" ] && [ "${DT_RVB[tbunb]-}" = "${DT_RVPC[tbunp]}" ] && '
              '[ "${DT_RTC[${DT_RVPC[tbunp]}]-}" = tbun ]'),
      (result(t, 'echo "${DT_RVPC[tbunp]-} ${DT_RVB[tbunb]-} ${DT_RTC[${DT_RVPC[tbunp]-0}]-}"'), log(t)[-1500:]))
bpid = result(t, 'echo "${DT_RTCPID[${DT_RVPC[tbunp]}]-}"')
# A part that registers an app of its own -- the Browser's pane and its
# typing dialog -- is its bundle's, whichever is reached first while
# nothing of the bundle runs: a call on the part's file (the panel opening
# its pane), or the part's app's window. Each starts the bundle's app, as
# the bundle, never the part's app in a process that has the part and not
# the bundle (Gitea #672). One bundle for each, so neither finds the other
# already up.
def startedfor(t):
    return result(t, 'for l in "${!DT_RTLAUNCH[@]}"; do printf "%s " "${DT_RTLAUNCH[$l]}"; done; '
                     'for c in "${!DT_RTC[@]}"; do printf "%s " "${DT_RTC[$c]}"; done').split()
do(t, 'dt_rvlazy %s' % TB3P)
time.sleep(0.5)
check("a call on a bundle's part that registers an app starts the bundle's "
      "app, not the part's (Gitea #672)",
      "tb3" in startedfor(t) and "tb3d" not in startedfor(t), (startedfor(t), log(t)[-800:]))
do(t, 'dt_rthost tb4d')
time.sleep(0.5)
check("and that app's window starts its bundle's app too",
      "tb4" in startedfor(t) and "tb4d" not in startedfor(t), (startedfor(t), log(t)[-800:]))
do(t, 'dt_new "TB4 Dialog" 6 30 4 2 tb4d')
check("and the menus its process sends for that window are taken, not refused as "
      "another file's: the bundle's part registered it",
      waitfor(t, '[ -n "${DT_RVMTEXT["menus:tb4d"]+x}" ]')
      and "sent menus of tb4d, which its file does not register" not in log(t),
      (result(t, 'echo "${!DT_RVMTEXT[@]}"'), log(t)[-800:]))
# A setting a bundle's part keeps, changed in the desktop, reaches the
# bundle's process though the generated table never listed it (Gitea #673):
# kept, saved, and then read back stale was every Browser toggle after the
# first.
do(t, 'dt_rthost tb5')
waitfor(t, '[ -n "$(for c in "${!DT_RTC[@]}"; do [ "${DT_RTC[$c]}" = tb5 ] && echo y; done)" ]')
do(t, 'TB5_V=changed')
time.sleep(0.5)
do(t, 'for c in "${!DT_RTC[@]}"; do [ "${DT_RTC[$c]}" = tb5 ] && dt_rttell "${DT_RTCTOK[$c]}" tb5p_say; done; :')
check("a setting a bundle's part keeps, changed in the desktop, reaches the "
      "bundle's process though the generated table never listed it (Gitea #673)",
      penwait(lambda: any(l.startswith("tb5 ") and l.endswith(" changed") for l in said())),
      ([l for l in said() if l.startswith("tb5 ")], log(t)[-800:]))
# The second bundle, which has the shared part too: it stays the first's.
do(t, "dt_rthost tbun2")
check("a part two bundles declare stays the first process's while it runs, "
      "the second's said and kept",
      waitfor(t, '[ -n "${DT_RVPALT[shp]-}" ] && [ "${DT_RVPC[shp]-}" = "${DT_RVPC[tbunp]}" ] && '
              '[ "${DT_RTC[${DT_RVPALT[shp]%% *}]-}" = tbun2 ]'),
      (result(t, 'echo "${DT_RVPC[shp]-} / ${DT_RVPALT[shp]-} / ${DT_RVPC[tbunp]-}"'), log(t)[-1200:]))
# A dialog opened by a process that has its app is drawn there, with what
# it filled in after dt_new: one file in two processes -- a part two
# bundles declare, a pane that is a part of its app -- sent the window to
# whichever said it had the app last, and it came up empty (Gitea #665).
# Opened from each of the two processes, so the one that does not hold the
# app's name is among them.
for which, cref in (("first", '${DT_RVPC[shp]}'), ("second", '${DT_RVPALT[shp]%% *}')):
    cpid = result(t, 'echo "${DT_RTCPID[%s]-}"' % cref)
    do(t, 'dt_rttell "${DT_RTCTOK[%s]}" shp_open' % cref)
    want = "filled by %s" % cpid
    check("a dialog the %s of two processes holding its file opens shows "
          "what that process filled in after dt_new" % which,
          bool(cpid) and onscreen(t, want, 8), (want, t.screen().text()[:600], log(t)[-800:]))
    # Minimised, not closed: a process left with no window ends, and the
    # second's is wanted later, holding the shared part.
    do(t, 'for i in "${!DT[@]}"; do [ "${DT[$i]["title"]-}" = "Shared Dialog" ] && '
          '[ "${DT[$i]["min"]-}" != 1 ] && dt_min "$i"; done; :')
    time.sleep(0.5)
# A kept setting its pane assigns in place and then saves -- printf -v and
# cp_save, as panes did when they ran in the desktop -- reaches the desktop
# and is saved: left in the pane's process it was never saved (Gitea #671).
do(t, 'dt_rttell "${DT_RTCTOK[${DT_RVPC[tbunp]}]}" tbunp_inplace "https://example.test/home"')
check("a kept setting a pane assigns in place and saves reaches the desktop "
      "and its settings file",
      waitfor(t, '[ "$TBP_HOME" = "https://example.test/home" ] && grep -q \'"TBP_HOME": "https://example.test/home"\' "$DT_CONF"', 8),
      (result(t, 'echo "$TBP_HOME"; cat "$DT_CONF"'), log(t)[-800:]))
check("its hook runs in that process, from its first pass, and puts its "
      "text on the bar", onscreen(t, "B:60000") and "hook %s 60000" % bpid in said(),
      (said(), bpid, t.screen().text()[:220]))
check("and the desktop runs it no more, nor ever defined it",
      result(t, '{ case " ${DT_BARHOOKS[*]-} " in *" tbunb_hook "*) printf "on ";; *) printf "off ";; esac; '
             'echo "${DT_RVHOOKS[tbunb_hook]-} $(command -v tbunb_hook || echo none)"; }')
      == "off %s none" % BBAR,
      result(t, 'echo "${DT_BARHOOKS[*]-} / ${!DT_RVHOOKS[*]-}"'))
do(t, "DT_NOTEMS=61000")
check("a setting the hook reads, changed in the desktop, reaches its process, "
      "whose hook runs again and tells the new text",
      onscreen(t, "B:61000") and "hook %s 61000" % bpid in said(), (said(), log(t)[-800:]))

# Its pop-up: a press on the item opens it in its own process, drawn in a
# view of its own; its key and press go there, and Escape closes it.
rr, cc = find(t, "B:61000")
if rr is not None:
    click(t, rr, cc + 1)
check("a press on the item opens its pop-up, drawn by its process in a view "
      "on the screen: POP 0, where tbunb_popdraw puts it, under the item",
      onscreen(t, "POP 0") and (find(t, "POP 0")[0] or 0) >= 1
      and result(t, 'echo "${!DT_RVX[*]}"').split().count("otbunb") == 1,
      (log(t)[-1500:], t.screen().text()))
t.send(b"x", settle=0.2, collect=0.2)
check("a key in the pop-up reaches its _popkey in that process, and its "
      "redraw comes back", saidwait("popkey %s" % bpid) and onscreen(t, "POP 1"),
      (said(), t.screen().text()[:400]))
pr, pc = find(t, "POP 1")
if pr is not None:
    click(t, pr, pc)
check("a press in it reaches its _popmouse there",
      saidwait("popmouse %s press" % bpid), said())
# Held by the desktop while it waits, and by the item's own process when
# its call ends, as the slow pane's click is below.
expect(r"held: input:tbun has not answered the person's input to pop:tbunb:press")
expect(r"held: tbunb_popmouse held tbun's own process")
deadline = time.time() + 3 * SLOW
while time.time() < deadline and "input to pop:tbunb:press" not in log(t):
    t.collect(0.1)
check("a press its process holds past a stall is named held, as a window's "
      "input is", "held: input:tbun has not answered the person's input to pop:tbunb:press" in log(t),
      "\n".join(l for l in log(t).split("\n") if "pop" in l)[-1500:])
# Its view is there before Escape, or a desktop that never opened one
# would pass this as well.
open_before = result(t, 'echo "${DT_RVX[otbunb]+x}"') == "x"
t.send(b"\x1b", settle=0.3, collect=0.3)
check("Escape closes it, and its view is let go",
      open_before and
      waitfor(t, '[ -z "$DT_POP" ] && [ -z "${DT_RVX[otbunb]+x}" ]', 4) and "POP 1" not in t.screen().text(),
      (result(t, 'echo "$DT_POP / ${!DT_RVX[*]}"'), t.screen().text()[:400]))

# The bundle's pane: rows, drawn and worked in its process by the panel's
# own rows: its heading, then each row tbunp_rows builds, in order.
do(t, "P := dt_launch panel tbunp")
ok, got = rowsare(t, ["Bundle", "Switch", "Letter", "Count 0", "Zoom Key"], 8)
pn = pens(t)
check("the bundle's rows pane shows tbunp_rows' rows in order, its heading "
      "bold in DT_DIM, drawn in the bundle's process, the desktop never "
      "defining its functions",
      ok and rowpen(t, "Bundle") == {"fg": pn["dim"], "bg": pn["face"], "bold": True}
      and any(x in rowline(t, "Switch") for x in ("[ ]", "☐"))
      and result(t, 'command -v tbunp_rows tbunp_draw cp_rowsdraw | tr "\\n" " "').split() == ["cp_rowsdraw"]
      and result(t, 'echo "${DT_RVXP[p$P]-}"') == "tbunp",
      (got, rowpen(t, "Bundle"), pn, result(t, 'command -v tbunp_rows tbunp_draw cp_rowsdraw | tr "\\n" " "'),
       result(t, 'echo "P=$P ${DT_RVXP[p$P]-none} ${!DT_RVXP[*]}"'), log(t)[-800:]))
pr0, pc0, ph, pw = geom(t, "P")
sr, sc_ = find(t, "Switch")
cr = None
if sr is not None:
    line = "".join(t.screen().g[sr])
    cr = max(line.rfind("["), line.rfind("☐"), line.rfind("☑"))
rr, _ = find(t, "Switch")
if rr is not None and cr is not None and cr > 0:
    click(t, rr, cr)
check("a click on its checkbox reaches the pane's _do in the bundle's process",
      saidwait("do %s sw" % bpid), (said(), cr, t.screen().text()))
check("and its rows are drawn again, the checkbox on",
      penwait(lambda: any(x in rowline(t, "Switch") for x in ("[x]", "☑")))
      and rowsare(t, ["Switch", "Letter"])[0],
      t.screen().text())
t.send(b"\x1b[B\x1b[B", settle=0.2, collect=0.2)
t.send(b"\r", settle=0.3, collect=0.3)
check("the keys move its selection and Enter acts on an action row, there",
      saidwait("do %s go" % bpid) and onscreen(t, "Count 1"), (said(), t.screen().text()))
pn = pens(t)
check("and the count is drawn, on the selected row: bold DT_SELINK on DT_ACTIVE",
      rowpen(t, "Count 1") == {"fg": pn["selink"], "bg": pn["active"], "bold": True},
      (rowpen(t, "Count 1"), pn))
t.send(b"\x1b[A", settle=0.2, collect=0.2)
t.send(b"\x1b[C", settle=0.3, collect=0.3)
check("the right arrow steps a list row through the pane's setter, there",
      saidwait("set %s b" % bpid), said())
deadline = time.time() + 6 * SLOW
while time.time() < deadline and " b " not in rowline(t, "Letter").replace("▾", " "):
    t.collect(0.1)
check("and the stepped value is drawn, b in Letter's row",
      " b " in rowline(t, "Letter").replace("▾", " "), rowline(t, "Letter"))


# The pointer over a row lights it: told to the pane's process, whose rows
# light the one under it; leaving it puts the row's pen back.
def swpens(term):
    rr, cc = find(term, "Switch")
    return [term.screen().p[rr][cc + i] for i in range(6)] if rr is not None else None


before = swpens(t)
rr, cc = find(t, "Switch")
if rr is not None:
    do(t, "dt_hover %d %d; dt_want 0" % (rr, cc + 1))
lit = before is not None and penwait(lambda: swpens(t) not in (None, before))
check("the pointer over a row of the hosted pane lights it", lit, (before, swpens(t)))
do(t, "dt_hover 0 2; dt_want 0")
check("and leaving it puts it back", lit and penwait(lambda: swpens(t) == before),
      (before, swpens(t)))

# The Mouse pane, a real one that is no bundle's part: started by its file,
# drawn and stepped in its own process below, its setting the desktop's. First
# of all, before the search asks every pane for its rows and so starts it: shown
# in the same pass that starts its process, so the panel draws it while
# that process has said nothing yet: its face, and never its rows built
# here, whose functions the desktop no longer has. The frame is drawn in
# that same pass (dt_draw), so it comes before any hello can be read, however
# loaded the machine: a frame left to the loop came after it under a gate.
do(t, "dt_rthostk pane mouse; panel_goto $P mouse; dt_draw")
started = waitfor(t, '[ -n "${DT_RVPC[mouse]-}" ]', 20)
check("a rows pane shown while its process starts is its face until that "
      "process has it, nothing of it built in the desktop",
      started and "pane mouse was given draw before its process said what it has" in log(t)
      and "mouse_rows" not in log(t), log(t)[-1500:])
do(t, "panel_goto $P tbunp; dt_draw")
waitfor(t, '[ "${PW[$P]["pane"]-}" != "" ]', 4)
rowsare(t, ["Bundle", "Switch", "Letter", "Count 1", "Zoom Key"], 8)

# The panel's search: the hosted pane is found by its rows, which its
# process told the desktop, and shows only what holds the text.
t.send(b"/", settle=0.2, collect=0.2)
t.send(b"count", settle=0.3, collect=0.3)
narrowed = rowsare(t, ["Bundle", "Count 1", "Show all of"], 8)[0] and "Switch" not in "".join(
    "".join(t.screen().g[y]) for y in range(t.screen().rows))
check("the panel's search finds the hosted pane by its rows, and narrows "
      "them in its process to the one that holds the text", narrowed,
      (bodyrows(t), result(t, 'echo "${DT_RVROWTEXT[tbunp]-}"')))
t.send(b"\x1b", settle=0.3, collect=0.3)
check("and closed, the whole pane again",
      narrowed and rowsare(t, ["Bundle", "Switch", "Letter", "Count 1", "Zoom Key"])[0],
      bodyrows(t))

# A shortcut row's capture is the desktop's, asked for by the pane's rows.
rr, cc = find(t, "Zoom Key")
if rr is not None:
    click(t, rr, cc + 1)
t.send(b"+", settle=0.3, collect=0.3)
check("a shortcut row asks the desktop to take the next key for it, from "
      "the hosted pane's process",
      waitfor(t, '[ "${DT_KEYCAP-}" = zoom ]', 4),
      (result(t, 'echo "${DT_KEYCAP-}"'), log(t)[-800:]))
t.send(b"\x1b", settle=0.3, collect=0.3)

do(t, "panel_goto $P mouse; dt_draw")
ok, got = rowsare(t, ["Edge Resize", "Modifier Drag", "Drag Modifier", "Drag Windows",
                      "Wheel Scrolls", "Hover", "Tooltips"], 8)
check("the Mouse pane drawn by its own process shows mouse_rows' rows in "
      "order, and the desktop never defined its functions",
      ok and result(t, 'command -v mouse_rows || echo none') == "none", got)
mpid = result(t, 'echo "${DT_RTCPID[${DT_RVPC[mouse]}]-}"')
was = result(t, 'echo "$DT_SCROLLWHEEL"')
# A click on the row's label selects it, in the pane's process here.
rr, cc = find(t, "Wheel Scrolls")
if rr is not None:
    click(t, rr, cc + 2)
t.send(b"\x1b[C", settle=0.3, collect=0.3)
check("a step on its Wheel Scrolls row sets the desktop's own setting, "
      "through dt_set from the pane's process",
      waitfor(t, '[ "$DT_SCROLLWHEEL" != "%s" ]' % was, 4),
      (was, result(t, 'echo "$DT_SCROLLWHEEL"'), log(t)[-800:]))
now = result(t, 'echo "$DT_SCROLLWHEEL"')
label = "%s row%s" % (now, "" if now == "1" else "s")
deadline = time.time() + 6 * SLOW
while time.time() < deadline and label not in rowline(t, "Wheel Scrolls"):
    t.collect(0.1)
check("and the pane is drawn with it: Wheel Scrolls shows the new value",
      now != was and label in rowline(t, "Wheel Scrolls"), (was, now, rowline(t, "Wheel Scrolls")))

# Date & Time's pane in its own process: a dialog it opens is placed over
# the panel's window, which that process is sent (DT's rtpane), and a
# command it runs in a terminal is the request's own words.
do(t, "dt_rthostk pane datetime")
waitfor(t, '[ -n "${DT_RVPC[datetime]-}" ]')
do(t, "dt_move $P 2 1; panel_goto $P datetime")
waitfor(t, '[ -n "${DT_RVX[p$P]+x}" ] && [ "${DT_RVXP[p$P]-}" = datetime ]', 6)


def dialog(term):
    return result(term, 'for i in "${!DT[@]}"; do [ "${DT[$i]["title"]-}" = "Clock Format" ] && '
                  'echo "${DT[$i]["row"]} ${DT[$i]["col"]}"; done')


do(t, 'dt_rttell "${DT_RTCTOK[${DT_RVPC[datetime]}]}" dtf_dialog')
deadline = time.time() + 5 * SLOW
while time.time() < deadline and not dialog(t):
    t.collect(0.1)
# Where dt_dlgat puts a 9 by 50 dialog for the focused window: centred on
# it, by its middle row and column.
pr1, pc1, ph1, pw1 = geom(t, "P")
want = "%d %d" % (pr1 + ph1 // 2 - 9 // 2, pc1 + pw1 // 2 - 50 // 2)
check("a dialog the hosted pane opens is centred over the panel's window, "
      "its process sent the window it is drawn in",
      dialog(t) == want and result(t, 'echo "${DT[$P]["rtpane"]-}"') == DATETIME,
      (dialog(t), want, geom(t, "P"), result(t, 'echo "${DT[$P]["rtpane"]-}"')))
# And it shows what the pane filled in after dt_new handed back its id --
# the clock's own format in the text box: a pane's dialog opened by a
# double-click came up blank (Gitea #665).
bt = result(t, 'echo "$DT_BARTIME"')
dr = dialog(t).split()
seen = ""
deadline = time.time() + 5 * SLOW
while time.time() < deadline and dr:
    sc = t.screen()
    seen = "\n".join(sc.row(int(dr[0]) + i) for i in range(9))
    if bt and bt in seen:
        break
    t.collect(0.1)
check("and it shows what the pane filled in after dt_new: the clock's "
      "format in its text box", bool(bt) and bt in seen, (bt, seen, log(t)[-600:]))
do(t, 'dt_rttell "${DT_RTCTOK[${DT_RVPC[datetime]}]}" dtp_run echo hi')
check("a command the hosted pane runs in a terminal reaches the new "
      "window's own record, from the request's own words",
      saidwait("term echo hi 1"), (said(), log(t)[-800:]))
do(t, "panel_goto $P tbunp")

# What is another's is refused: an item, and a pane said to be had.
expect(r"refused: dt_baritem: .* named the bar item obar, which is not its own")
do(t, 'dt_rttell "${DT_RTCTOK[${DT_RVPC[tbunp]}]}" tbun_steal')
deadline = time.time() + 3 * SLOW
while time.time() < deadline and "named the bar item obar" not in log(t):
    t.collect(0.1)
check("the bundle's process naming another's bar item is refused, and the "
      "item stays", "named the bar item obar, which is not its own" in log(t)
      and onscreen(t, "O:1", 1) and "STOLEN" not in t.screen().text(), log(t)[-1500:])
do(t, 'dt_rttell "${DT_RTCTOK[${DT_RVPC[tbunp]}]}" tbun_claim')
deadline = time.time() + 3 * SLOW
while time.time() < deadline and "what opane has" not in log(t):
    t.collect(0.1)
check("and saying it has another's pane is refused: the pane stays the "
      "desktop's", "said what opane has, which its file does not register; refused" in log(t)
      and result(t, 'echo "${DT_RVP[opane]-none} ${DT_RVFN[opane_draw]-none}"') == "none none",
      log(t)[-1500:])

expect(r"refused: dt_rvrowsfound: tbun told the rows of pane opane, which is not its own")
do(t, 'dt_rttell "${DT_RTCTOK[${DT_RVPC[tbunp]}]}" tbun_rowsof')
deadline = time.time() + 3 * SLOW
while time.time() < deadline and "told the rows of pane opane" not in log(t):
    t.collect(0.1)
check("and telling what another's pane holds is refused: the search does not "
      "find it by that", "told the rows of pane opane, which is not its own" in log(t)
      and result(t, 'echo "${DT_RVROWTEXT[opane]-none}"') == "none", log(t)[-1200:])

# A pane that holds its process past a stall: the person's input to it is
# named held, judged from outside by a window's rule, the same budget --
# by the desktop while it waits, and by the pane's own process when its
# call ends, as hostfail's hanger is by both.
expect(r"held: input:\S*slowp\.hibr has not answered the person's input to pane:slowp:click")
expect(r"held: slowp_click held slowp's own process")
do(t, "dt_rthostk pane slowp")
waitfor(t, '[ -n "${DT_RVPC[slowp]-}" ]')
do(t, "panel_goto $P slowp")
onscreen(t, "slow", 6)
r, c = find(t, "slow")
if r is not None:
    click(t, r, c)
deadline = time.time() + 4 * SLOW
while time.time() < deadline and "has not answered the person's input to pane:slowp:click" not in log(t):
    t.collect(0.2)
check("a click on a pane whose process is held past a stall is named held in "
      "the log, its process and the input, as a window's is",
      "has not answered the person's input to pane:slowp:click" in log(t)
      and onscreen(t, "slow", 1), "\n".join(l for l in log(t).split("\n") if "slowp" in l or "held" in l)[-2500:])

# Each ends: the panel closing leaves the bundle's process, which has an
# item on the bar; killed, its item, its pop-up's prefix and its hook go.
do(t, "dt_del $P")
time.sleep(0.5 * SLOW)
check("the panel closing does not end the bundle's process, whose item is "
      "on the bar for the session", bpid and os.path.exists("/proc/%s" % bpid)
      and onscreen(t, "B:61000", 1), log(t)[-800:])
# Whose the shared part is just before the first bundle's process goes: a
# hand-on is only one if it was the first's.
shp_first = result(t, 'echo "${DT_RTC[${DT_RVPC[shp]-0}]-}"')
starts_before = log(t).count("asked the zygote to start tbun from")
os.kill(int(bpid), 15) if bpid else None
# Killed, it is not started again behind the person's back by its hook's
# next call (the owner, 2026-11-26): the hook goes with it, off the
# desktop's list too, until its file is read again.
check("its process gone, its item goes off the bar and its hook with it, "
      "nothing of it left hosted and nothing started again",
      waitfor(t, '[ -z "${DT_RVB[tbunb]+x}" ] && [ -z "${DT_RVHOOKS[tbunb_hook]+x}" ] && '
              '[[ " ${DT_BARHOOKS[*]-} " != *" tbunb_hook "* ]] && '
              '[ -z "${DT_RVPOP[tbunb]+x}" ] && [ -z "${DT_RVFN[tbunb_popdraw]+x}" ]', 4)
      and not onscreen(t, "B:61000", 1)
      and log(t).count("asked the zygote to start tbun from") == starts_before,
      (result(t, 'echo "${!DT_RVB[*]} / ${!DT_RVHOOKS[*]} / ${!DT_RVPOP[*]}"'), log(t)[-1000:]))
check("the shared part is the second bundle's process's once the first's "
      "has gone", shp_first == "tbun" and
      waitfor(t, '[ "${DT_RTC[${DT_RVPC[shp]-0}]-}" = tbun2 ] && [ -z "${DT_RVPALT[shp]+x}" ]', 4),
      (shp_first, result(t, 'echo "${DT_RVPC[shp]-} ${DT_RVPALT[shp]-}"'), log(t)[-1000:]))
expect(r"tbunb_hook: command not found|tbunb_hook: not found")

# Restart Desktop: every bar item comes back by itself, its hook run again
# in its process -- after a restart only the desktop's own items were on
# the bar, and each other needed switching off and on (Gitea #668).
# Its process kept across the restart, as one with a window is: its hook
# says nothing new, since nothing it reads has changed, so what it shows
# must be said again by the runtime itself.
do(t, "dt_new 'Test Bundle' 6 24 2 2 tbun")
onscreen(t, "B:", 10)
ttk0 = onscreen(t, "T:on", 10)
via0 = result(t, 'echo "${DT_APPS[ttvia]["title"]-none}/${DT_APPS[ttgone]["title"]-none}"')
hooks0 = len([l for l in said() if l.startswith("hook ")])
starts0 = log(t).count("asked the zygote to start")
do(t, "dt_restart")
deadline = time.time() + 20 * SLOW
while time.time() < deadline and "joined the restarted desktop" not in log(t):
    t.collect(0.2)
check("after Restart Desktop a bar item whose process was kept is back on "
      "the bar by itself",
      onscreen(t, "B:", 15) and "app process" in log(t) and " (tbun) kept" in log(t),
      (hooks0, said()[-6:], t.screen().text()[:240], log(t)[-1500:]))
# One whose text its ticker set, and set only once, is back with that text:
# a kept process rejoins saying what it said of its items since, not only
# what its file said as it was read (Gitea #699). And nothing is started
# on the way out: the restart asked no stop of an item's process after its
# connection had closed, which started one to run it, refused its hello.
check("after Restart Desktop a bar item whose ticker set its text is back "
      "with that text, and the restart started no process",
      ttk0 and onscreen(t, "T:on", 15)
      and "did not answer the hello" not in log(t)
      and log(t).count("asked the zygote to start") == starts0,
      (ttk0, t.screen().text()[:240], log(t)[-1500:]))
# And so is every menu entry it registered after its file was read, as the
# Browser's Web App made in its pane is; one it took off since stays off.
# A pop-up it opened is an action, never said again: its item's was open
# and shut before the restart, and stays shut.
via1 = result(t, 'echo "${DT_APPS[ttvia]["title"]-none}/${DT_APPS[ttgone]["title"]-none}"')
check("and an entry it put on the menu after its file was read is back, "
      "one it took off is not, and no pop-up of its opens by itself",
      via0 == "Tick Via/none" and via1 == "Tick Via/none" and not onscreen(t, "POP ", 2),
      (via0, via1, t.screen().text()[:400]))
t.close()
for f in (APP, APP2, SHP, BPANE, BBAR, TTK, OPANE, OBAR, SPANE, TERM, TB3, TB3P, TB4, TB4P, TB5, TB5P, SAID, t.mark, SAID + ".pend",
          scratch("hostparts-hosted.hibr")):
    if os.path.exists(f):
        os.unlink(f)
for d in ("apps", "control-panel", "menubar", ""):
    try:
        os.rmdir(os.path.join(ROOT, d))
    except OSError:
        pass

# An installed app as the catalogue places one (data/hibr/<kind>/...), in a
# session of its own in Arabic: its bundle carries its words as a part that
# is data (`# part: lang/NAME.ar.json`, as the Browser, Video and Audio
# do), and needs libraries that only register a value as they are read
# (as Video's sites add themselves to VIDEO_SITES) -- no function in any
# that the app calls: one by name, lib/tkeep, and an open set by a
# pattern, lib/tsite-* (Gitea #652), two of whose members are there when
# the desktop starts and a third arrives after it. Its process sources
# neither the catalogue nor anything but scripts, and loads every library
# its needs name all the same; the words are the language's, found where
# a language is read. lib/tkeep keeps a setting, which the desktop reads as
# the app's own: the app's process sets it through dt_set, and it is kept
# across a restart.
DATA = scratch("hostparts-data")
CONF = scratch("hostparts-conf")
for d in ("apps", "lang", "lib"):
    os.makedirs(os.path.join(DATA, "hibr", d), exist_ok=True)
os.makedirs(CONF, exist_ok=True)
LAPP = os.path.join(DATA, "hibr", "apps", "tlang.hibr")
LCAT = os.path.join(DATA, "hibr", "lang", "tlang.ar.json")
LLIBS = [os.path.join(DATA, "hibr", "lib", "%s.hibr" % n) for n in ("tsite-one", "tsite-two", "tsitex")]
LLATE = os.path.join(DATA, "hibr", "lib", "tsite-three.hibr")
LKEEP = os.path.join(DATA, "hibr", "lib", "tkeep.hibr")
open(LAPP, "w").write(r'''# An app of the test's own, with its words and its sites.
# part: lang/tlang.ar.json
# needs: lib/tkeep, lib/tsite-*
command -v dt_app > /dev/null && dt_app tlang "Test Lang" 8 40
fn tlang_draw(int id, int h, int w, int row, int col) {
	local t
	t := dt_tr "Hosted part words"
	console put -p "w$id" 1 1 "sites ${TSITES[*]-none}"
	printf 'tr %%s %%s\n' "$$" "$t" >> %s
	printf 'keep %%s %%s\n' "$$" "$TKEEP_V" >> %s
	[ "$TKEEP_V" != first ] || tkeep_set second
}
''' % (SAID, SAID))
open(LCAT, "w").write('{\n "language": "ar",\n "strings": {\n  "Hosted part words": "TRANSLATED part words"\n }\n}\n')


def sitelib(f, n):
    open(f, "w").write("strict\n\nTSITE_%s_LIBDONE=1\n\ndeclare -ga TSITES\nTSITES+=(%s)\n" % (n.upper(), n))


for f, n in zip(LLIBS, ("one", "two", "x")):
    sitelib(f, n)
# The setting's library: kept as it is read, and set by its own function,
# which the app calls -- the name is in no file of the app's.
open(LKEEP, "w").write(r'''strict

TKEEP_LIBDONE=1

TKEEP_V="${TKEEP_V-first}"
command -v dt_keep > /dev/null && dt_keep TKEEP_V
fn tkeep_set(v) {
	dt_set TKEEP_V "$v"
}
''')
if os.path.exists(SAID):
    os.unlink(SAID)
LENV = {"XDG_DATA_HOME": DATA, "XDG_CONFIG_HOME": CONF, "DT_LANG": "ar"}
# The app is one the inventory knows (DT_RTKNOWN), as Video is, so it is
# sent only what the audience table names -- not every name, as a file the
# inventory never read is: a setting its library keeps reaches it only
# because the desktop says so when it reads the library.
KNOWN = 'DT_RTKNOWN["apps/tlang.hibr"]=1\ndt_regload %s' % LAPP
t = session("lang", KNOWN, LENV)
if result(t, "echo up") != "up":
    print("the session did not start:\n%s\n%s" % (t.screen().text(), log(t)[-3000:]))
    sys.exit(1)
sitelib(LLATE, "three")
do(t, "L := dt_new 'Test Lang' 8 40 3 2 tlang")
lpid = None
deadline = time.time() + 10 * SLOW
while time.time() < deadline and lpid is None:
    t.collect(0.1)
    lpid = next((l.split()[1] for l in said() if l.startswith("tr ")), None)
check("an installed app whose bundle carries its words as a part starts its "
      "own process, which never reads the catalogue as a script",
      lpid is not None and lpid == result(t, 'echo "${DT_RTCPID[${DT_RVC[$L]-0}]-}"')
      and not any(x in log(t) for x in ("tlang.ar.json", "Hosted part words", "command not found")),
      (lpid, result(t, 'echo "${DT_RVC[$L]-none} ${DT_RTCPID[*]-}"'), log(t)[-2000:]))
check("and its words are found where a language is read: dt_tr in its "
      "process answers the part's Arabic",
      lpid is not None and "tr %s TRANSLATED part words" % lpid in said(), (said(), log(t)[-800:]))
check("a pattern in its needs (lib/tsite-*) loads every library it matches in "
      "its process -- the two there at the start and one installed after -- "
      "and none it does not (tsitex): their sites drawn in its window",
      onscreen(t, "sites one three two"),
      (t.screen().text(), result(t, 'echo "${TSITES[*]-none}"'), log(t)[-1200:]))
check("and never in the desktop's own",
      result(t, 'echo "${TSITES[*]-none} $(command -v tlang_draw tkeep_set || echo none)"') == "none none")
check("a setting a library it needs keeps is kept by the desktop as the "
      "app's own, read from the library, never run: its default there",
      result(t, 'echo "$TKEEP_V"') in ("first", "second")
      and "TKEEP_V" in result(t, 'echo "${DT_KEEP[*]}"').split(), result(t, 'echo "${DT_KEEP[*]}"'))
saved = waitfor(t, '[ "$TKEEP_V" = second ] && grep -q \'"TKEEP_V": "second"\' "$DT_CONF"', 10)
check("the app's process sets it through dt_set, from the library's own "
      "function: the desktop takes it and saves it, nothing refused",
      saved and "TKEEP_V" not in log(t),
      (result(t, 'echo "$TKEEP_V"; cat "$DT_CONF"'), log(t)[-1500:]))
# A library the pattern matches installed while the desktop runs, which
# keeps a setting: a rescan reads it as the app's, and its process may set
# it and is sent it.
LFOUR = os.path.join(DATA, "hibr", "lib", "tsite-four.hibr")
open(LFOUR, "w").write('strict\n\nTSITE_FOUR_LIBDONE=1\n\nTSITE_K="${TSITE_K-a}"\n'
                       'command -v dt_keep > /dev/null && dt_keep TSITE_K\n')
do(t, "dt_rescan > /dev/null")
check("a library installed while it runs that the pattern matches is read "
      "at a rescan as the app's own: its setting kept, the app's process "
      "allowed to set it and sent it",
      waitfor(t, '[[ " ${DT_KEEP[*]} " == *" TSITE_K "* ]] && [ "$TSITE_K" = a ] && dt_rtmay tlang && '
              '[ -n "${DT_RTMAY["tlang set:TSITE_K"]+x}" ] && [[ " ${DT_RTAUD["TSITE_K"]-} " == *" apps/tlang.hibr "* ]]', 6),
      result(t, 'echo "${DT_KEEP[*]} / $TSITE_K / ${DT_RTAUD["TSITE_K"]-none}"'))
t.close()
# Started again on the same settings: the saved value is the desktop's
# before any window, and the app's process has it from its hello.
if os.path.exists(SAID):
    os.unlink(SAID)
t = session("lang2", KNOWN, LENV)
if result(t, "echo up") != "up":
    print("the session did not start:\n%s\n%s" % (t.screen().text(), log(t)[-3000:]))
    sys.exit(1)
check("started again, the desktop has the value the app's process set",
      result(t, 'echo "$TKEEP_V"') == "second", (result(t, 'echo "$TKEEP_V"'), log(t)[-1200:]))
do(t, "L := dt_new 'Test Lang' 8 40 3 2 tlang")
deadline = time.time() + 10 * SLOW
kp = None
while time.time() < deadline and kp is None:
    t.collect(0.1)
    kp = next((l for l in said() if l.startswith("keep ")), None)
check("and the app's own process reads it there, kept across the restart",
      kp is not None and kp.split()[2] == "second"
      and "TKEEP_V" not in log(t),
      (said(), log(t)[-1200:]))
t.close()
for f in [LAPP, LCAT, LLATE, LKEEP, LFOUR, SAID, t.mark, SAID + ".pend", scratch("hostparts-lang.hibr"),
          scratch("hostparts-lang2.hibr")] + LLIBS:
    if os.path.exists(f):
        os.unlink(f)
for d in ("apps", "lang", "lib", ""):
    try:
        os.rmdir(os.path.join(DATA, "hibr", d))
    except OSError:
        pass
try:
    os.rmdir(DATA)
except OSError:
    pass
shutil.rmtree(CONF, ignore_errors=True)

# An app's process forks nothing on a pass where it only draws. From
# 0.99.567 to 0.99.582 each pass forked once per setting its file keeps
# (dt_rtkeptout's `$(declare -p)`), and the Terminal's process spent 10.7%
# of a core with three programs writing where it had spent 3.8%; no suite
# saw it, since a fork changes nothing on screen. The app's process is not
# this test's descendant, so it cannot be traced here; what counts its
# children instead is cminflt in /proc/PID/stat, which the kernel grows by
# each child's page faults when the process reaps it -- and a forked child
# always faults. Read across three seconds of a window redrawing twenty
# times a second, it must not move.
FK = os.path.join(ROOT, "apps", "tbfk.hibr")
os.makedirs(os.path.dirname(FK), exist_ok=True)
open(FK, "w").write(r'''FK_X="${FK_X-a}"
FK_Y="${FK_Y-b}"
command -v dt_keep > /dev/null && dt_keep FK_X FK_Y
fn tbfk_draw(int id, int h, int w, int row, int col) {
	console put -p "w$id" 1 1 "$EPOCHREALTIME"
	dt_want 50
}
command -v dt_app > /dev/null && dt_app tbfk "Forks" 6 30
''')


def cminflt(pid):
    try:
        return int(open("/proc/%s/stat" % pid).read().rsplit(")", 1)[1].split()[8])
    except (OSError, ValueError, IndexError):
        return -1


t = session("forks", "dt_regload %s" % FK)
do(t, "dt_new 'Forks' 6 30 2 2 tbfk")
fpid = ""
deadline = time.time() + 10 * SLOW
while not fpid and time.time() < deadline:
    fpid = result(t, 'for c in "${!DT_RTC[@]}"; do [ "${DT_RTC[$c]}" != tbfk ] || '
                     'echo "${DT_RTCPID[$c]-}"; done')
drew = set()
c0 = c1 = -1
if fpid.isdigit():
    t.collect(1.0)
    c0 = cminflt(fpid)
    end = time.time() + 3
    while time.time() < end:
        t.collect(0.3)
        drew.add(t.screen().row(3))
    c1 = cminflt(fpid)
check("an app's process that only redraws reaps no child on its passes, with "
      "settings its file keeps", fpid.isdigit() and c0 >= 0 and c1 == c0 and len(drew) >= 5,
      (fpid, c0, c1, len(drew), log(t)[-800:]))
t.close()
for f in (FK, t.mark, SAID + ".pend"):
    if os.path.exists(f):
        os.unlink(f)
report(57)
# reads: programs/desktop/lang/ar.json
