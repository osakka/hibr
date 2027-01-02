#!/usr/bin/env python3
"""Drive the window manager through a pty and read the screen it draws.

programs/desktop/desktop.hibr is a hibr script, so none of this can be reached from
a .t file: it needs a terminal for the console to open and a mouse to click
with.  Run it directly:  python3 tests/desktop.py [path-to-hibr]

The pty and the terminal model live in tests/screen.py, which every
full-screen suite shares.
"""
import json, os, re, shutil, signal, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen
import slow
from screen import (Term, check, report, press, release, drag, wheel, load,
                    tree, expect, scratch)


# midnight's own ink, which settings.hibr gives DT_INK when no theme has
# changed it: what a cell drawn in a colour of its own is compared against.
INK = "#cbd5e0"
# DT_INFO and DT_WARN, the roles the picture's two tones are drawn in.
INFO = "#4fd1c5"
WARN = "#f6ad55"

if len(sys.argv) > 1:
    screen.HIBR = os.path.abspath(sys.argv[1])
MOD = tree("build/mods/console.so")
WM = tree("programs/desktop/desktop.hibr")
ROWS, COLS = 24, 80
# Keep the disk icons still across sessions for the drag checks (#608).
# Use one whole root disk unless an icon check supplies its own mountinfo.
os.environ["DT_MOUNTS"] = tree("tests/mountinfo")


FIXN = [0]


def fixture(text):
    """An app a session defines for a check, made what every app is (ADR
    0050): a file of its own, registered by being read (dt_regload) and run
    in a process of its own -- never sourced into the desktop, which refuses
    the registration. The text's `dt_app` lines, the functions named for
    the apps they register (`NAME_...`, one line or many), and what those
    declare at the top level go into the file; the rest stays in the
    session, with the dt_regload where the first dt_app was. Answered: the
    session's text."""
    lines = text.split("\n")
    pfx = [re.match(r"\s*dt_app\s+\"?([A-Za-z0-9]+)", l).group(1)
           for l in lines if re.match(r"\s*dt_app\s+\"?[A-Za-z0-9]+", l)]
    # A window of a prefix the text defines callbacks for and never
    # registers was drawn in-process from them; the desktop refuses it now,
    # so the fixture registers it, as its title and size say.
    made = []
    for m in re.finditer(r"dt_new\s+(\"[^\"$]*\"|[^\s\"$]+)\s+(\d+)\s+(\d+)\s+\S+\s+\S+\s+([a-z0-9]+)\b", text):
        ap = m.group(4)
        if ap not in pfx and re.search(r"(?m)^\s*(?:fn\s+)?%s_[a-z]+\s*\(" % ap, text):
            pfx.append(ap)
            made.append('dt_app %s %s %s %s' % (ap, m.group(1), m.group(2), m.group(3)))
    if not pfx:
        return text
    # What is made goes where the desktop is up to take it: before the
    # session opens it, or before the first window, in a whole session file
    # whose window manager is loaded first -- never ahead of that load, and
    # never inside a function, whose lines are indented.
    at = next((i for i, l in enumerate(lines)
               if re.match(r"(?:[A-Za-z_]\w* := )?dt_(?:open|new)\b", l)), 0)
    lines = lines[:at] + made + lines[at:]
    fnre = re.compile(r"^\s*(?:fn\s+)?(%s)_[A-Za-z0-9_]*\s*\(" % "|".join(map(re.escape, pfx)))
    # Where the first dt_app was is held by a place of its own in what the
    # session keeps, so taking a declaration out of it after cannot move it.
    PLACE = object()
    fix, keep, i = [], [], 0
    while i < len(lines):
        l = lines[i]
        if re.match(r"\s*dt_app\s", l):
            if PLACE not in keep:
                keep.append(PLACE)
            fix.append(l)
            i += 1
            continue
        if fnre.match(l):
            depth, j = 0, i
            while j < len(lines):
                t = re.sub(r"'[^']*'", "", lines[j])
                depth += t.count("{") - t.count("}")
                fix.append(lines[j])
                j += 1
                if depth <= 0 and "{" in "".join(lines[i:j]):
                    break
            i = j
            continue
        keep.append(l)
        i += 1
    body = "\n".join(fix)
    for l in [x for x in keep if x is not PLACE]:
        m = re.match(r"\s*declare\s+-g?A\s+([A-Za-z_][A-Za-z0-9_ ]*)$", l)
        if m and any(n in body for n in m.group(1).split()):
            keep.remove(l)
            fix.insert(0, l)
    FIXN[0] += 1
    path = scratch("fixture%d.hibr" % FIXN[0])
    open(path, "w").write("\n".join(fix) + "\n")
    load = "dt_regload %s" % path
    keep = [load if x is PLACE else x for x in keep] if PLACE in keep else [load] + keep
    return "\n".join(keep)


def regfile(text):
    """What a session registers that is not an app -- a bar item, its
    pop-up -- made a file of its own and read (dt_regload), as everything
    the desktop runs is (ADR 0050): a registration made in the session is
    one sourced into the desktop, which refuses it. Answered: the line that
    reads it."""
    FIXN[0] += 1
    path = scratch("regfile%d.hibr" % FIXN[0])
    open(path, "w").write(text)
    return "dt_regload %s\n" % path


def run(session, feed=(), wait=1.2, env=None, pre="", cell=(0, 0), caps=None,
        until=None):
    """Run a session on top of the window manager and return the last screen.

    cell is the pixel size of a cell, as a terminal fills in ws_xpixel and
    ws_ypixel: (0, 0), the default, is a terminal that says nothing about
    its cells, which is what every check here wanted until one needed to
    ask what the desktop makes of a terminal that does say.
    """
    path = "/tmp/hibr-desktop-%d.hibr" % os.getpid()
    open(path, "w").write("%s. %s\n%s\ndt_open\n%s\ndt_run\ndt_close\n"
                          % (load(MOD), WM, fixture(pre), fixture(session)))
    t = Term(path, env=dict({"DT_TICK": "60"}, **(env or {})), rows=ROWS,
             cols=COLS, settle=0.5, cellw=cell[0], cellh=cell[1], caps=caps)
    # A session loading every app under a full run's load is not up in the
    # 0.9 s Term waits, and keys sent before its first frame are lost: the
    # check then reads a blank screen (twice, in two full runs). Wait for it.
    if not t.idle:
        t.idle = t.until_idle(8 * slow.by(4))
    t.keys(feed)
    if until is not None:
        t.until(until, 60)
    elif slow.BOX > 1:
        t.calm()
    t.quit(b"qy", wait)
    os.unlink(path)
    sc = t.screen()
    sc.quit = t.exited
    sc.status = t.status
    return sc, t.raw


def runlive(session, feed=(), env=None, pre="", caps=None):
    """run, but the screen as it is before the harness quits: the search
    takes every key, the quit keys too, so run's last frame has them typed
    into it."""
    path = scratch("desktop-live.hibr")
    open(path, "w").write("%s. %s\n%s\ndt_open\n%s\ndt_run\ndt_close\n"
                          % (load(MOD), WM, fixture(pre), fixture(session)))
    t = Term(path, env=dict({"DT_TICK": "60"}, **(env or {})), rows=ROWS,
             cols=COLS, settle=0.5, caps=caps)
    if not t.idle:
        t.idle = t.until_idle(8 * slow.by(4))
    t.keys(feed)
    sc = t.screen()
    t.quit(b"\x1b\x1bqy", 1.2)
    os.unlink(path)
    return sc


TWO_DEF = ('dt_new "Under" 8 30 6 10\n'
           'dt_new "Over" 8 30 9 20\n')
ONE = 'dt_new "Hello" 8 30 6 10'

# --- the window manager's basics -------------------------------------------
# Everything above is the helpers every section shares; tests/appslice.py
# runs it in each part of this suite, so no check may sit above this line.

# alt-w, not ctrl-w: a terminal never yields ctrl with a letter, so the old
# default silently did nothing whenever one had focus (0.99.90).
sc, _ = run(ONE, [b"\x1bw"])
check("alt-w closes the focused window", sc.find("Hello") is None, sc)
# Menu Width and the bar's own display (Gitea #324). A row longer than a
# menu may be is cut, with an ellipsis -- an app's own item here, as a long
# window or device name would be -- and a menu dropped from the bar stays on
# the primary display: a primary of 40 columns on an 80-column screen is
# what a display joined to its right looks like from inside the desktop,
# and the Window menu at the bar's end opened onto it.
LONG = "An item whose label goes on and on and on and on"
LAPP = ('longm_menus() { dt_menu "File"; dt_editmenu; dt_menu "Long"; '
        'dt_item "%s" l :; }\n'
        'longm_draw() { :; }\n'
        'dt_app longm "Long Menus" 8 30\n'
        'dt_new "Long Menus" 8 30 6 10 longm' % LONG)
sc0, _ = run(LAPP)
col = sc0.row(0).find("Long")
sc, _ = run(LAPP, [press(0, col + 1), release(0, col + 1)])
rows = [sc.row(r) for r in range(1, 6)]
check("a row longer than Menu Width is cut, with an ellipsis",
      any("…" in r and "An item whose" in r for r in rows) and
      not any(LONG in r for r in rows), rows)
# A ticker holds the primary at 40 columns: dt_size puts the whole screen
# back when the loop starts, so a plain assignment before it does not last.
# The Long menu is the one that crosses: uncapped it is fifty-odd columns,
# opening at its title near column 20.
NARROW = (LAPP + "\ntk_narrow() { DT_PRIMARY_W=40; }\ndt_ticker tk_narrow")
sc0, _ = run(NARROW, [0.3])
col = sc0.row(0).find("Long")
sc, _ = run(NARROW, [0.3, press(0, col + 1), release(0, col + 1)])
it = [r for r in range(1, 24) if "An item" in sc.row(r)]
# By colour, not by glyph: past the edge a menu's own padding reads as
# blank, and its background is the menu's face.
wbg = sc.style(it[0], 75)["bg"] if it else None
check("a bar menu stays on the bar's own display, ending at its edge",
      col > 0 and it and all(sc.style(it[0], c)["bg"] == wbg
                             for c in range(40, 70)),
      [sc.row(r) for r in range(0, 8)])
# And the window list at the bar's right end, which is drawn on its own and
# was a fixed 18 columns that padded a title and never cut one: a long
# title ran past the list and onto the display beside the bar's (Gitea
# #352). It is cut, with an ellipsis, inside the primary's 40 columns.
WLONG = "A window whose title goes on and on and on and on"
WLIST = ("dt_new '%s' 6 30 8 4\n"
         "tk_narrow() { DT_PRIMARY_W=40; }\ndt_ticker tk_narrow" % WLONG)
# Opened from the keyboard, F10 and then left from the first menu, which is
# the window list.
sc, _ = run(WLIST, [0.3, b"\x1b[21~", b"\x1b[D"])
it = [r for r in range(1, 6) if "A window whose" in sc.row(r)]
wbg = sc.style(it[0], 30)["bg"] if it else None
check("the window list cuts a long title and stays on the bar's display",
      bool(it) and "…" in sc.row(it[0]) and WLONG not in sc.row(it[0]) and
      all(sc.style(it[0], c)["bg"] != wbg for c in range(40, 60)),
      [sc.row(r) for r in range(0, 8)])

# dt_ask, the desktop's one-line question (wm/ask.hibr, Gitea #357): what
# is typed reaches the callback and the dialog closes; a callback that
# refuses keeps it open with what was typed; a masked one draws stars.
ASKD = tempfile.mkdtemp(prefix="hibr-ask-")
ASKS = ('fn ask_got(v, int id) { printf "%%s" "$v" > "%s/got"; [ "$v" != no ]; }\n'
        'dt_ask "Your Name" "Name:" "Ada" ask_got "Who you are" %s\n')
sc, _ = run(ASKS % (ASKD, ""), [b" L", b"\r"])
got = open(os.path.join(ASKD, "got")).read() if os.path.exists(os.path.join(ASKD, "got")) else ""
check("dt_ask hands what was typed to its callback and closes",
      got == "Ada L" and sc.find("Your Name") is None, (got, sc))
os.path.exists(os.path.join(ASKD, "got")) and os.unlink(os.path.join(ASKD, "got"))
sc, _ = run(ASKS % (ASKD, ""), [b"\x15no", b"\r"])
check("and a callback that refuses the answer keeps the question open",
      sc.find("Your Name") is not None and sc.find("no") is not None, sc)
sc, _ = run(ASKS % (ASKD, '1'), [b"x"])
check("a masked question draws its answer as stars",
      sc.find("****") is not None and sc.find("Adax") is None, sc)
# A field narrower than what is typed into it scrolls to keep the cursor in
# view (owner, longwire's Routes and Name servers): the end of what was typed
# shows and its start has gone by, and home brings the start back.
LONGT = b"abcdefghijklmnopqrstuvwxyz0123456789"
sc, _ = run(ASKS.replace('"Who you are" %s', '"Who you are" %s 24') % (ASKD, '""'),
            [b"\x15", LONGT])
check("a narrow field scrolls with what is typed: its end shows, its start has gone",
      sc.find("3456789") is not None and sc.find("abcdef") is None, sc)
sc, _ = run(ASKS.replace('"Who you are" %s', '"Who you are" %s 24') % (ASKD, '""'),
            [b"\x15", LONGT, b"\x1b[H"])
check("and home scrolls it back to its start",
      sc.find("abcdef") is not None and sc.find("3456789") is None, sc)
shutil.rmtree(ASKD, True)

# dt_job, the desktop's one runner for background work (wm/jobs.hibr): the
# callback is handed the job's number and status after a frame, its output
# is there to read, and its files are gone afterwards.
JOBD = tempfile.mkdtemp(prefix="hibr-job-")
JOBS = ('fn job_done(int n, int st) { local l f; l := dt_joblast "$n"; '
        'f := dt_jobfile "$n"; printf "%%s %%s %%s\\n" "$l" "$st" "$f" > "%s/got"; '
        'dt_jobrunning demo > /dev/null && echo still >> "%s/got"; return 0; }\n'
        'n := dt_job demo "" job_done printf "one\\ntwo\\n"\n'
        'tk_jobwake() { [ -e "%s/got" ] || dt_want 50; }\ndt_ticker tk_jobwake\n'
        % (JOBD, JOBD, JOBD))
sc, _ = run(JOBS, [1.0])
got = open(os.path.join(JOBD, "got")).read().split() if os.path.exists(os.path.join(JOBD, "got")) else []
check("dt_job hands its callback the output and the status, and the job is done",
      got[:2] == ["two", "0"] and "still" not in got, got)
check("and its files are gone once the callback has run",
      len(got) == 3 and not os.path.exists(got[2]), got)
shutil.rmtree(JOBD, True)
# A job ending wakes the desktop by itself -- its child's SIGCHLD ends the
# frame loop's wait -- so nothing polls for it, and a 25-minute mail IDLE no
# longer holds the desktop at several frames a second. No ticker here asks
# for frames: the callback must still come within moments of the job ending,
# where the runner's own net is five seconds.
JOBD = tempfile.mkdtemp(prefix="hibr-jobwake-")
JOBW = ('fn wk_done(int n, int st) { printf "%%s\\n" "$EPOCHREALTIME" > "%s/got"; return 0; }\n'
        'n := dt_job demo "" wk_done sh -c \'sleep 0.4; date +%%s.%%N > %s/ended\'\n'
        % (JOBD, JOBD))
sc, _ = run(JOBW, [2.0])
wgot = [float(open(os.path.join(JOBD, f)).read()) for f in ("ended", "got")
        if os.path.exists(os.path.join(JOBD, f))]
check("a finished job reaches its callback at once, woken by the job ending "
      "rather than found by polling",
      len(wgot) == 2 and 0 <= wgot[1] - wgot[0] < 1.0, wgot)
shutil.rmtree(JOBD, True)

# Copy, Cut and Paste go to a field only while it has the focus (#357). A
# window's field used to stay the paste target after focus moved from it
# to a button in the same window, and a paste holding a space then pressed
# that button: the window below presses its button on a space, as Contacts'
# edit dialog does.
PBD = tempfile.mkdtemp(prefix="hibr-pastebtn-")
PBX = ('declare -gA PBX\n'
       'fn pbx_open(int id, arg = "") {\n'
       '  PBX[$id]["f"]=text\n  PBX[$id]["buf"]=abc\n'
       '}\n'
       'fn pbx_draw(int id, int h, int w, int row, int col) {\n'
       '  local on=0; [ "${PBX[$id]["f"]}" = text ] && on=1\n'
       '  dt_textdraw "$id" 1 1 20 "${PBX[$id]["buf"]}" "${#PBX[$id]["buf"]}" "$on"\n'
       '  console put -p "w$id" 3 1 "[${PBX[$id]["f"]}]"\n'
       '}\n'
       'fn pbx_key(int id, k) {\n'
       '  local r\n'
       '  if [ "$k" = tab ]; then\n'
       '    if [ "${PBX[$id]["f"]}" = text ]; then PBX[$id]["f"]=btn; else PBX[$id]["f"]=text; fi\n'
       '    return 0\n'
       '  fi\n'
       '  if [ "${PBX[$id]["f"]}" = btn ]; then\n'
       '    [ "$k" = " " ] && : > "%s/pressed"\n'
       '    return 0\n'
       '  fi\n'
       '  r := dt_textkey "${PBX[$id]["buf"]}" "${#PBX[$id]["buf"]}" "$k" || return 1\n'
       '  PBX[$id]["buf"]=${r%% *}\n'
       '  return 0\n'
       '}\n'
       'dt_app pbx "Paste Box" 8 30\n'
       'dt_new "Paste Box" 8 30 4 6 pbx\n' % PBD)
sc, _ = run(PBX, [b"\x1b[200~a b\x1b[201~", 0.5])
check("a paste lands in a field that has the focus",
      sc.find("abca b") is not None, sc)
sc, _ = run(PBX, [b"\t", 0.3, b"\x1b[200~a b\x1b[201~", 0.5])
check("and once the focus has moved to a button it does not reach the field, "
      "nor press the button with its space",
      not os.path.exists(os.path.join(PBD, "pressed")) and
      sc.find("[btn]") is not None and sc.find("abca") is None, sc)
shutil.rmtree(PBD, True)

# The log turns over past DT_LOGMAX at a start, so it cannot grow for ever
# (Gitea #328): the old one becomes desktop.log.1 and a new one begins.
LOGST = tempfile.mkdtemp(prefix="hibr-logturn-")
os.makedirs(os.path.join(LOGST, "hibr"))
open(os.path.join(LOGST, "hibr", "desktop.log"), "w").write("an old line\n" * 20)
sc, _ = run(ONE, env={"XDG_STATE_HOME": LOGST}, pre="DT_LOGMAX=100")
old = os.path.join(LOGST, "hibr", "desktop.log.1")
new = os.path.join(LOGST, "hibr", "desktop.log")
check("a desktop log past its size is kept as desktop.log.1 and a new one begun",
      os.path.exists(old) and "an old line" in open(old).read() and
      (not os.path.exists(new) or "an old line" not in open(new).read()),
      os.listdir(os.path.join(LOGST, "hibr")))
open(new, "w").write("small\n")
sc, _ = run(ONE, env={"XDG_STATE_HOME": LOGST}, pre="DT_LOGMAX=100")
check("and one under it is left alone", "small" in open(new).read(),
      open(new).read()[:80])
shutil.rmtree(LOGST, True)
# Every line in the log carries when it was written (Gitea #329): the
# desktop's own, the start line among them, and the shell's errors, which
# are most of it, through `shopt -s logtime`.
LOGST = tempfile.mkdtemp(prefix="hibr-logtime-")
expect("nosuch_329")
sc, _ = run(ONE + "\nnosuch_329", env={"XDG_STATE_HOME": LOGST})
STAMP = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d "
lg = open(os.path.join(LOGST, "hibr", "desktop.log")).read()
check("the log's start line says when, and which build and process wrote it",
      re.search(r"(?m)^" + STAMP + r"desktop: started: hibr \d+\.\d+\.\d+, "
                r"pid \d+, session ", lg) is not None, lg[:400])
check("and the shell's own errors carry the time too",
      re.search(r"(?m)^" + STAMP + r"hibr: .*nosuch_329", lg) is not None,
      lg[:400])
shutil.rmtree(LOGST, True)
# A shortcut is the chords it is written as, one or several (ADR 0057).
# Super arrives only as the kitty keyboard protocol's CSI u, which the
# console decodes whatever the terminal said it speaks -- so a check can
# send it on any pty.
SUPERW = b"\x1b[119;9u"
sc, _ = run(ONE, [SUPERW])
check("by default Close Window is alt-w, and super-w closes nothing",
      sc.find("Hello"), sc)
sc, _ = run(ONE, [SUPERW], pre='DT_KEYS["close"]="alt-w super-w"')
check("a shortcut with two chords: super-w closes the focused window",
      sc.find("Hello") is None, sc)
sc, _ = run(ONE, [b"\x1bw"], pre='DT_KEYS["close"]="alt-w super-w"')
check("and alt-w still does", sc.find("Hello") is None, sc)
sc, _ = run(ONE, [b"\x1bw", b"w"], pre='DT_KEYS["close"]="mod-w"')
check("a chord saved with mod- from before 0.99.509 matches nothing, alt-w "
      "and a plain w included", sc.find("Hello") is not None, sc)
# alt-q is Quit Application: every window of the focused app, not only the one
# in front, which is what Quit means where one app may have several. Each goes
# through dt_closereq, so an app that asks before closing still asks -- once
# per window.
QA = ('qa_open() { return 0; }\nqa_draw() { console put -p "w$1" 2 2 "qa"; return 0; }\n'
      'qb_open() { return 0; }\nqb_draw() { console put -p "w$1" 2 2 "qb"; return 0; }\n'
      'dt_app qa "Qa" 7 24 "" "" "" "" ""\ndt_app qb "Qb" 7 24 "" "" "" "" ""\n'
      'dt_new "Qa One" 7 24 2 4 qa\ndt_new "Qb Only" 7 24 2 40 qb\n'
      'dt_new "Qa Two" 7 24 12 4 qa\n')
sc, _ = run(QA, [press(12, 8), release(12, 8), 0.3, b"\x1bq"])
check("alt-q closes every window of the focused app",
      sc.find("┤ Qa One ├") is None and sc.find("┤ Qa Two ├") is None, sc)
check("and leaves another app's window alone",
      sc.find("┤ Qb Only ├") is not None, sc)

sc, raw = run(ONE)
check("a window has a top-left corner where it was put",
      sc.g[6][10] == "┌", sc)
check("and a grow box at its far corner", sc.g[13][39] == "◢", sc)
check("its title is in the title bar", sc.find("┤ Hello ├") == (6, 12), sc)
check("the close button is at the right of the bar", sc.g[6][37] == "x", sc)
# Max, min, close since Gitea #384, close at the window's outer edge.
check("the zoom and minimise buttons sit beside it",
      sc.g[6][32] == "┤" and sc.g[6][33] == "□" and
      sc.g[6][35] == "_" and sc.g[6][38] == "├", sc)
check("the wallpaper is drawn behind it", sc.g[12][2] == "·", sc)
check("the menu bar shows the hibr menu, the time and the active application",
      sc.find("✎") == (0, 2) and re.search(r"\d\d:\d\d", sc.row(0)) and
      sc.find("Desktop ▾") is not None, sc)
check("the alternate screen is left on the way out", b"\x1b[?1049l" in raw)
check("and the mouse is turned off again",
      b"\x1b[?1002l" in raw or b"\x1b[?1000l" in raw)
check("the real cursor is never shown while the desktop runs, only on exit",
      raw.count(b"\x1b[?25h") == 1, raw)

# The default wallpaper (#16324a on #0d1b2a) darkened 55%, rounded rather
# than truncated: fg (22,50,74) -> (12,28,41), bg (13,27,42) -> (7,15,23)
# -- the shadow's own colour, wherever it peeks out from under the window
# it belongs to.
SHADOW_RGB = b"38;2;12;28;41;48;2;7;15;23"


def shadow_run(env=None, settle=0.6):
    path = scratch("desktop-shadow.hibr")
    open(path, "w").write(fixture("%s. %s\ndt_open\n%s\ndt_run\ndt_close\n"
                          % (load(MOD), WM, ONE)))
    t = Term(path, env=dict({"DT_TICK": "60"}, **(env or {})), rows=ROWS,
             cols=COLS, settle=settle)
    t.quit(b"qy", 1.0)
    os.unlink(path)
    return t.raw


raw_shadow = shadow_run()
check("a window casts a shadow on the wallpaper under it",
      SHADOW_RGB in raw_shadow, raw_shadow)
# DT_BARSHADOW defaults on and would otherwise darken the same wallpaper
# colours at row 1, the same exact bytes this checks for -- off here so a
# second, unrelated shadow source cannot make "none" look like "some".
raw_noshadow = shadow_run(env={"DT_SHADOW": "0", "DT_BARSHADOW": "0"})
check("DT_SHADOW=0 casts none", SHADOW_RGB not in raw_noshadow, raw_noshadow)
# Half Block, the default (Gitea #340): a lower half block beside the
# window's top row, one column down its side, and upper half blocks along
# the row under it from one column in -- half a row and one column, as
# thick each way, where Two Columns is a row and two.
sc, _ = run(ONE, [])
tr = sc.find("┐")
bl = sc.find("└")
check("a window's Half Block shadow is a half block beside its top, and half a "
      "row under it from one column in",
      tr is not None and bl is not None and sc.at(tr[0], tr[1] + 1) == "▄"
      and sc.at(bl[0] + 1, bl[1]) != "▀"
      and sc.row(bl[0] + 1)[bl[1] + 1:tr[1] + 2] == "▀" * (tr[1] - bl[1] + 1), sc)
sc, _ = run(ONE, [], env={"DT_SHADOWSHAPE": "cols"})
check("and Two Columns casts no half block at all",
      "▀" not in sc.text() and "▄" not in sc.text(), sc)
raw_long = shadow_run(settle=2.5)
check("more frames before quitting does not darken it further -- damage "
      "sends an unchanged cell once",
      raw_long.count(SHADOW_RGB) == raw_shadow.count(SHADOW_RGB), raw_long)


def mshadow_run(env=None):
    path = scratch("desktop-mshadow.hibr")
    open(path, "w").write(fixture("%s. %s\ndt_open\n\ndt_run\ndt_close\n"
                          % (load(MOD), WM)))
    t = Term(path, env=dict({"DT_TICK": "60"}, **(env or {})), rows=ROWS,
             cols=COLS, settle=0.6)
    t.send(b"\x1b[21~", settle=0.4)
    t.quit(b"qy", 1.0)
    os.unlink(path)
    return t.raw


raw_mshadow = mshadow_run()
check("an open menu casts a shadow too", SHADOW_RGB in raw_mshadow, raw_mshadow)
raw_nomshadow = mshadow_run(env={"DT_MSHADOW": "0", "DT_BARSHADOW": "0"})
check("DT_MSHADOW=0 casts none, independently of DT_SHADOW",
      SHADOW_RGB not in raw_nomshadow, raw_nomshadow)


def barshadow_run(env=None):
    path = scratch("desktop-barshadow.hibr")
    open(path, "w").write(fixture("%s. %s\ndt_open\ndt_run\ndt_close\n" % (load(MOD), WM)))
    t = Term(path, env=dict({"DT_TICK": "60"}, **(env or {})), rows=ROWS,
             cols=COLS, settle=0.6)
    # What was drawn before the quitting keys: the Quit box they open is a
    # window's look, shadow and all (#102), and no part of the bar's.
    raw = bytes(t.raw)
    t.quit(b"qy", 1.0)
    os.unlink(path)
    return raw


raw_barshadow = barshadow_run(env={"DT_SHADOWSHAPE": "cols"})
check("the menu bar casts a shadow too, with nothing else open at all",
      SHADOW_RGB in raw_barshadow, raw_barshadow)
# Half Block, the default since 0.99.286 (Gitea #340): the row under the bar
# is upper half blocks, their top the wallpaper's own colour dimmed and
# their bottom that colour as it was.
raw_barhalf = barshadow_run(env={"DT_SHADOWSHAPE": "half"})
check("and in Half Block, the default, it is half a row of upper half blocks",
      b"38;2;7;15;23;48;2;" in raw_barhalf and "\u2580".encode() in raw_barhalf,
      raw_barhalf[-400:])
# A plain terminal sends alt-shift-l as ESC L, read as alt with a capital:
# the same key, so it has to compare as the same name.
KN = scratch("keynorm")
sc, _ = run('for k in alt-L ctrl-alt-L super-alt-x alt-l L ctrl-L mod-l; do n := dt_keynorm "$k"; '
            'echo "$n" >> "%s"; done\n' % KN, [0.3])
got = open(KN).read().split() if os.path.exists(KN) else []
os.path.exists(KN) and os.unlink(KN)
check("alt with a capital is alt-shift with the small letter, modifiers come "
      "in one order, nothing else folds, and an unknown modifier is marked",
      got == ["alt-shift-l", "ctrl-alt-shift-l", "alt-super-x", "alt-l", "L",
              "ctrl-L", "?mod-l"], got)
# A chord Blit keeps for itself (KEYBOARD reserved: its console switch, its
# stop chord) reaches no desktop, so it cannot be taken; a second chord is
# added beside the first, and taking one another action holds leaves that
# action its others (ADR 0057).
KB = scratch("keyblit")
sc, _ = run('DT_KBRES="ctrl-alt-f3 ctrl-alt-backspace"\n'
            'dt_keytake close ctrl-alt-f3\necho "1 ${DT_KEYS[close]}" >> "%s"\n'
            'DT_KEYCAPADD=1; dt_keytake close super-w\necho "2 ${DT_KEYS[close]}" >> "%s"\n'
            'dt_keydrop close alt-w\necho "3 ${DT_KEYS[close]}" >> "%s"\n'
            % (KB, KB, KB), [0.3])
got = open(KB).read().splitlines() if os.path.exists(KB) else []
os.path.exists(KB) and os.unlink(KB)
check("a chord Blit keeps is refused, + adds a chord, and one can be taken "
      "away leaving the rest", got == ["1 alt-w", "2 alt-w super-w", "3 super-w"], got)
# Thin on Blit's glyphs is a line the terminal draws (SGR 66, Blit ADR 0211);
# anywhere else it stays an eighth block.
raw_barattr = barshadow_run(env={"DT_SHADOWSHAPE": "thin", "DT_GLYPHSET": "blit"})
check("on Blit's glyphs Thin is the terminal's own shadow, the bar's flush under it",
      b"66:3:1:0" in raw_barattr and "\u2594".encode() not in raw_barattr,
      raw_barattr[-400:])
raw_barthin = barshadow_run(env={"DT_SHADOWSHAPE": "thin"})
check("and anywhere else it is still an eighth block, with no SGR 66 sent",
      b"66:" not in raw_barthin and "\u2594".encode() in raw_barthin, raw_barthin[-400:])


def winshadow_run(env):
    path = scratch("desktop-winshadow.hibr")
    open(path, "w").write(fixture('%s. %s\ndt_open\ndt_new "Shade" 8 30 4 6\ndt_run\ndt_close\n'
                          % (load(MOD), WM)))
    t = Term(path, env=dict({"DT_SHADOWSHAPE": "thin", "DT_GLYPHSET": "blit"}, **env),
             rows=ROWS, cols=COLS, settle=0.6)
    raw = bytes(t.raw)
    t.quit(b"qy", 1.0)
    os.unlink(path)
    return raw


raw_box = winshadow_run({})
check("a box-drawn window's goes on the cells beyond it, flush, all five kinds",
      all(b"66:%d:1:0" % k in raw_box for k in (1, 2, 3, 4, 5)), raw_box[-400:])
raw_edge = winshadow_run({"DT_FRAME": "edge"})
check("and so does the Edge frame's, which draws its line on its own outer edge",
      all(b"66:%d:1:0" % k in raw_edge for k in (1, 2, 3, 4, 5)) and b"66:1:1:1" not in raw_edge,
      raw_edge[-400:])
raw_nobarshadow = barshadow_run(env={"DT_BARSHADOW": "0"})
check("DT_BARSHADOW=0 casts none, independently of the other two",
      SHADOW_RGB not in raw_nobarshadow, raw_nobarshadow)

# Drawing only what changed, and the proof that it changes nothing: inside
# one session, with the screen settled, turning DT_FORCEDRAW on redraws every
# window and repaints the wallpaper -- and not one cell may come out
# different, the pens as well as the glyphs, because a shadow darkened twice
# differs only in colour. Two windows that overlap, and a drag that moves one
# of them first, because a move is what leaves cells where a pane used to be
# and a shadow cast on a window is what gets darkened twice.
#
# One session, not two compared with each other: two pty sessions settle at
# their own pace, so the same correct desktop can end them on different
# frames, and an oracle that fails one run in three tells you nothing. Here
# both screens come from the same desktop, moments apart, and the only thing
# that changed between them is whether the skipping was allowed.
ORCFN = (
    'declare -gA OC OD\n'
    'orc_open() { OC[$1]=0; return 0; }\n'
    'orc_draw() { console put -p "w$1" 2 3 "n ${OC[$1]}"; return 0; }\n'
    # z is a key it draws nothing new for, so a frame can be asked for
    # without changing what is on the screen. Any key at all costs a frame,
    # which is the point of sending them.
    'orc_key()  { case $2 in z) return 0 ;;\n'
    '                       N) dt_note "a note over the screen"; return 0 ;; esac\n'
    '             OC[$1]=$(( ${OC[$1]} + 1 )); OD[$1]=1; return 0; }\n'
    'orc_dirty() { [ -n "${OD[$1]}" ] && { OD[$1]=; return 0; }; return 1; }\n')
ORACLE = ORCFN + ('dt_new "Under" 9 34 6 10 orc\n'
                  'dt_new "Over" 9 34 10 22 orc\n')


# The skipping is turned off from inside the session, so the comparison is
# between two frames of one desktop rather than between two desktops. The
# switch is the desktop's own (DT_FORCEDRAW), so it is the session's to
# throw -- never an app's key: the app runs in a process of its own (ADR
# 0050), where the desktop's variable is not, and what it forces is the
# desktop's side alone -- every window composed again from what its process
# last drew, which is where the skipping is. A file the test makes throws
# it, read by a ticker of the session's, which writes back that it took it;
# the keys after it make the frames. A force that never took would compare
# a frame with itself, so forced() answers whether it took, and the checks
# that follow require it.
def orforce(path):
    """The session's half: its text, given the file that throws it."""
    return ('orforce() { [ -e %s ] && [ "$DT_FORCEDRAW" != 1 ] && '
            '{ DT_FORCEDRAW=1; echo took > %s.took; }; return 0; }\n'
            'dt_ticker orforce\n' % (path, path))


def forced(t, path):
    """The test's half: throw it, and draw the frames that follow.
    Answers whether the session took it."""
    open(path, "w").close()
    t.keys([b"z", 0.4, b"z", 0.4, b"z", 0.5])
    took = os.path.exists(path + ".took")
    for f in (path, path + ".took"):
        if os.path.exists(f):
            os.unlink(f)
    return took
# Settled means the desktop has stopped drawing, not that a moment has
# passed: t.keys waits for the idle marker of the bytes it sent, but a frame
# a *timer* asked for -- the wallpaper's once-a-second ceiling, the icons'
# five-second rescan -- can land after that marker and before the screenshot.
# Both snapshots have to be taken with nothing in flight, or the comparison
# is between two different moments in the desktop's life. That is what made
# this check fail about one run in three inside the suite and never once in
# eight runs on its own: under load the timer frame falls in a different
# place.
# A screen taken at the limit is not a settled one, and a comparison of it
# says nothing: each such snapshot is counted in ORUNSETTLED, so a check that
# fails on one says so rather than reading as a redraw bug (Gitea #589).
ORUNSETTLED = []


def orsettled(t, quiet=0.35, limit=4.0):
    quiet, limit = quiet * slow.by(2), limit * slow.by(4)
    was, spent = t.frames(), 0.0
    while spent < limit:
        t.collect(quiet)
        spent += quiet
        now = t.frames()
        if now == was:
            return t.screen()
        was = now
    ORUNSETTLED.append(now)
    return t.screen()


orpath = scratch("desktop-oracle.hibr")
orf = scratch("desktop-oracle.force")
open(orpath, "w").write(fixture("%s. %s\ndt_open\n%s\n%s\ndt_run\ndt_close\n"
                        % (load(MOD), WM, ORACLE, orforce(orf))))
# The clock is pinned here for the same reason it is in dragsteps: these two
# snapshots are two or three seconds apart, so a minute can turn between them
# and `15:36` meets `15:37` -- one glyph, no pen. That failed a release gate,
# and it reproduces on demand by starting the run two seconds before a minute
# boundary. A format with no field in it is the same text for ever.
ort = Term(orpath, env={"DT_TICK": "60", "DT_BARTIME": "hibr"}, rows=ROWS,
           cols=COLS, settle=0.6)
ort.keys([b"x", b"x", press(10, 30), 0.2, drag(12, 34), 0.2,
          drag(14, 38), 0.2, release(14, 38), 0.4, b"x", 0.5])
before = orsettled(ort)
beforeg = [r[:] for r in before.g]
beforep = [r[:] for r in before.p]
moved = before.find("┤ Over ├")
# Everything redrawn, twice over, so a single forced frame cannot be what
# makes them agree.
ortook = forced(ort, orf)
after = orsettled(ort)
check("the drag moved the window, so there are cells where a pane used to be",
      moved is not None and moved != (10, 24), moved)
# Quit before the next desktop starts: two of one session name in one suite
# share where their app processes connect, and the second could start none
# of them -- its windows unbound, drawn by nobody, which a comparison of two
# such desktops cannot tell from drawn alike.
ort.quit(b"qy", 1.2)
os.unlink(orpath)


# And the same through every frame of a drag, not only once it has settled: a
# shadow that flickers while a window moves is invisible to a comparison of
# the end state, which is how one shipped. Each step is compared at the point
# the desktop says it has consumed that much input -- the idle marker -- so
# the two runs are at the same logical frame rather than the same instant,
# which is what made comparing whole sessions flaky.
def dragsteps(force):
    p = scratch("desktop-drag.hibr")
    open(p, "w").write(fixture("%s. %s\ndt_open\n%s\ndt_run\ndt_close\n"
                       % (load(MOD), WM, ORACLE)))
    # The one thing two sessions legitimately disagree about is the clock in
    # the bar: these two runs are about eight seconds apart, so one of them
    # crosses a minute and `12:38` meets `12:39` -- one glyph, no pen, in
    # every step at once, which is what this failed a release gate with. A
    # format with no field in it is the same text for ever. The clock is the
    # settled oracle's business (it asks for its own frames); here it is only
    # noise, and masking row 0 would hide the bar's shadow with it.
    t = Term(p, env={"DT_TICK": "60", "DT_FORCEDRAW": force,
                     "DT_BARTIME": "hibr"}, rows=ROWS, cols=COLS, settle=0.6)
    out = []
    t.keys([press(10, 30)])
    for i in range(1, 7):
        t.keys([drag(10 + i, 30 + i * 2)])
        sc = orsettled(t)
        out.append(([r[:] for r in sc.g], [r[:] for r in sc.p]))
    t.keys([release(16, 42)])
    sc = orsettled(t)
    out.append(([r[:] for r in sc.g], [r[:] for r in sc.p]))
    t.quit(b"qy", 1.0)
    os.unlink(p)
    return out


d0 = dragsteps("0")
d1 = dragsteps("1")
bad = [i for i, (a, b) in enumerate(zip(d0, d1)) if a != b]
# What differs is kept with the failure: a gate runs unattended, and "every
# step" said nothing of where.
def dragdiff(a, b):
    return [(r, c, a[0][r][c], b[0][r][c], a[1][r][c], b[1][r][c])
            for r in range(len(a[0])) for c in range(len(a[0][r]))
            if a[0][r][c] != b[0][r][c] or a[1][r][c] != b[1][r][c]][:10]


# And the windows are drawn by their app at all, in every step: two runs of
# empty windows would agree.
drawnall = all(any("n 0" in "".join(r) for r in g) for g, _ in d0 + d1)
check("every frame of a drag is what a full redraw would have drawn",
      len(d0) == len(d1) and not bad and drawnall,
      "steps differing: %s of %d; snapshots never settled: %d; drawn by "
      "their app in every step: %s; first step's cells (row, col, glyphs, pens): %s"
      % (bad, len(d0), len(ORUNSETTLED), drawnall,
         dragdiff(d0[bad[0]], d1[bad[0]]) if bad else []))
check("including the shadows, which is what flickered while a window moved",
      all(a[1] == b[1] for a, b in zip(d0, d1)),
      [i for i, (a, b) in enumerate(zip(d0, d1)) if a[1] != b[1]])
difg = [(r, c, beforeg[r][c], after.g[r][c])
        for r in range(len(beforeg)) for c in range(len(beforeg[r]))
        if beforeg[r][c] != after.g[r][c]]
check("redrawing everything changes no glyph that drawing only what changed left",
      ortook and not difg, "forced: %s; cells (row, col, left alone, redrawn): %s" % (ortook, difg[:12]))
check("and no colour, which a shadow cast twice on the same cells would",
      ortook and beforep == after.p, after)

# Everything drawn over the finished frame -- a note, an open menu, a dialog,
# a drag's ghost, the standby dim -- writes at absolute coordinates on top of
# the lot, and nothing repaints what it covered once it has gone: the
# wallpaper may be left alone and a window nothing changed draws nothing. A
# note that expired left its whole box on the screen until the next key
# (0.99.86), reported as "if something overwrites them like the notification
# panel, they are not redrawn unless I click on them". The frame after one has
# drawn is a full one now, and the console counts the writes (`console drawn`)
# rather than each overlay declaring itself, so one added later cannot forget.
#
# Two windows that overlap nothing, on purpose: where any two overlap the
# wallpaper is not gated at all, it repaints the note's cells for free, and
# the check would pass with the bug still there.
overpath = scratch("desktop-over.hibr")
overf = scratch("desktop-over.force")
open(overpath, "w").write(
    fixture("%s. %s\ndt_open\n%s\n%s\ndt_run\ndt_close\n"
    % (load(MOD), WM, ORCFN + 'dt_new "Alone" 8 24 3 50 orc\n'
                              'dt_new "Apart" 8 24 13 4 orc\n', orforce(overf))))
# DT_BARTIME pins the bar's clock, for the reason orpath and dragsteps
# already pin theirs and this one did not: the two snapshots are a second or
# three apart, so a minute can turn between them and 13:58 meets 13:59 --
# **one glyph, no pen**. It failed a release gate at 584/585 with everything
# else green, and it reproduces on demand by starting the run so the
# boundary falls between the two: 4 runs out of 4 differed, every one of
# them in row 0 at columns 61-64, and 3 of 3 were clean with the clock
# pinned. The bare-window check below needs no pin because it compares pens
# alone, which is the whole tell -- a check that compares glyphs across two
# snapshots taken seconds apart has to pin anything that changes on its own.
ovt = Term(overpath, env={"DT_TICK": "60", "DT_NOTEMS": "700",
                          "DT_BARTIME": "hibr"}, rows=ROWS,
           cols=COLS, settle=0.6)
# The note's own life is DT_NOTEMS, so this used to wait 1.6s for a 700ms
# note -- twice its life, ample on a quiet box and not ample under a gate,
# which is what failed 0.99.106's and 0.99.125's (Gitea #136, the family
# #163 names). It waits for the note to be *gone* instead, which is a
# condition that cannot already be true: it is on screen when the wait
# starts. orsettled still follows, because the check is about the frame
# after it went rather than the moment it went.
ovt.keys([b"x", b"x", 0.5, b"N"])
ovt.until(lambda s: s.find("a note over the screen") is not None)
ovt.until(lambda s: s.find("a note over the screen") is None)
gone = orsettled(ovt)
goneg = [r[:] for r in gone.g]
gonep = [r[:] for r in gone.p]
ovtook = forced(ovt, overf)
full = orsettled(ovt)
ovt.quit(b"qy", 1.0)
os.unlink(overpath)
difn = [(r, c, goneg[r][c], full.g[r][c]) for r in range(len(goneg))
        for c in range(len(goneg[r])) if goneg[r][c] != full.g[r][c]]
check("a note drawn over the screen leaves nothing of itself when it goes",
      ovtook and not difn, "forced: %s; cells (row, col, left, redrawn): %s" % (ovtook, difn[:12]))
check("and no colour of its own either", ovtook and gonep == full.p, full)

# A bare window -- a sticky note -- draws every cell of itself, and dt_win
# returned for it before the line that cast the shadow, while the path for a
# window it leaves alone cast one: so it had a shadow on the frames it was
# skipped and none on the frames it was drawn. A sticky is the only bare
# window with a dirty flag of its own, which is why it was the only thing that
# did it -- "the stickies' shadow blink when I move any window, only them",
# and shadows differing from one workspace to the next, which is the same
# thing seen in a snapshot. The two frames are this file's usual pair: settled
# with the skipping on, then the same frame with it off.
barepath = scratch("desktop-bare.hibr")
baref = scratch("desktop-bare.force")
open(barepath, "w").write(
    fixture("%s. %s\ndt_open\n%s\n%s\ndt_run\ndt_close\n"
    % (load(MOD), WM, ORCFN.replace("orc_", "orb_")
       + 'dt_app orb "Bare" 8 24 "" "" "" "" bare\n'
         'dt_new "Bare" 8 24 3 50 orb\ndt_new "Away" 8 24 14 4 orb\n', orforce(baref))))
bt = Term(barepath, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.6)
bt.keys([b"x", b"x", 0.6])
left = orsettled(bt)
leftp = [r[:] for r in left.p]
btook = forced(bt, baref)
drew = orsettled(bt)
bt.quit(b"qy", 1.0)
os.unlink(barepath)
check("a bare window's shadow is the same on a frame that drew it as on one "
      "that left it alone", btook and leftp == drew.p,
      [(r, c) for r in range(len(leftp)) for c in range(len(leftp[r]))
       if leftp[r][c] != drew.p[r][c]][:10])
check("and it is cast at all: the column beside it is dimmed",
      drew.p[4][74].startswith("0;2;") and leftp[4][74].startswith("0;2;"),
      (leftp[4][74], drew.p[4][74]))

# A key sent right after a resize must not be lost while the debounce is
# waiting to see whether more of them are coming (DT_RSTILL is 150ms).
path = scratch("desktop-rsz.hibr")
open(path, "w").write(fixture("%s. %s\ndt_open\n%s\ndt_run\ndt_close\n"
                      % (load(MOD), WM, ONE)))
t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.6)
t.resize(ROWS, COLS + 1)
t.send(b"\x1b[21~", settle=0.5)
sc = t.screen()
check("a key right after a resize is not dropped by the debounce",
      sc.find("Screen Saver") is not None, sc)
t.quit(b"qy", 1.0)
os.unlink(path)
# And every key read while it settles, not only the last: `qy` at once
# after a resize kept the y alone and the desktop never quit (Gitea #618).
open(path, "w").write(fixture("%s. %s\ndt_open\n%s\ndt_run\ndt_close\n"
                      % (load(MOD), WM, ONE)))
t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.6)
t.resize(ROWS, COLS + 1)
t.quit(b"qy", 3.0)
check("keys typed while a resize settles are all kept, in order: q then y "
      "quits", t.exited, t.screen())
t.close()
os.unlink(path)

# A burst of drag reports is drawn once it has caught up, not once per
# report: a frame slower than the reports arrive left the window crawling
# after the mouse had stopped. One write, a hundred moves.
path = scratch("desktop-burst.hibr")
open(path, "w").write(fixture("%s. %s\ndt_open\n%s\ndt_run\ndt_close\n"
                      % (load(MOD), WM, ONE)))
t = Term(path, rows=ROWS, cols=COLS, settle=0.6)
f0 = t.frames()
burst = press(6, 20)
for i in range(1, 101):
    burst += drag(6 + i % 8, 20 + i % 40)
burst += release(6, 60)
t.send(burst)
f1 = t.frames()
sc = t.screen()
check("a burst of a hundred drag reports draws a handful of frames",
      0 < f1 - f0 <= 5, "%d frames" % (f1 - f0))
check("...and leaves the window where the last report put it",
      sc.find("┤ Hello ├") is not None and
      sc.find("┤ Hello ├")[0] == 6 + 100 % 8, sc)
t.quit(b"qy", 1.0)
os.unlink(path)

# And the same with Alt held (Gitea #414): a modifier drag reports as
# `mouse alt-drag ...`, which the drag test once missed, so each report was
# a frame of its own and the window crawled after an Alt-drag where it kept
# up with a plain one. Alt and a press in a window's body drags the window;
# solid, the owner's own setting, since an outline draws no frames at all.
path = scratch("desktop-altburst.hibr")
open(path, "w").write(fixture("%s. %s\nDT_MOVEMODE=solid\ndt_open\n%s\ndt_run\ndt_close\n"
                      % (load(MOD), WM, ONE)))
t = Term(path, rows=ROWS, cols=COLS, settle=0.6)
f0 = t.frames()
burst = press(8, 24, 8)
for i in range(1, 101):
    burst += drag(8 + i % 8, 24 + i % 40, 8)
burst += release(8, 64, 8)
t.send(burst)
f1 = t.frames()
check("a burst of a hundred Alt-drag reports draws a handful of frames too",
      0 < f1 - f0 <= 5, "%d frames" % (f1 - f0))
t.quit(b"qy", 1.0)
os.unlink(path)

sc, _ = run(ONE, [press(6, 20), drag(9, 24), release(9, 24)])
check("dragging the title bar moves the window",
      sc.find("┤ Hello ├") == (9, 16), sc)
check("the window is drawn whole at its new place",
      sc.g[9][14] == "┌" and sc.g[16][43] == "◢", sc)
check("and nothing of it is left behind",
      sc.g[6][10] == "·" and sc.g[8][39] == "·" and sc.g[13][12] == "·", sc)

# Glyphs: Blit (Gitea #330) is the nerd set with Blit's own originals over
# it: the hibr menu is Blit's colour pen, and the notification icon is the
# Nerd Font's own for the style chosen, where unicode draws a text symbol.
sc, _ = run(ONE, pre="DT_GLYPHSET=blit")
check("with the Blit glyphs the bar wears Blit's pen and a Nerd notification icon",
      sc.row(0).lstrip().startswith(chr(0x101001)) and chr(0xf024) in sc.row(0)
      and "⚑" not in sc.row(0), sc.row(0))
sc, _ = run(ONE)
check("and with the unicode glyphs, the pen and the flag it always had",
      sc.row(0).lstrip().startswith("✎") and "⚑" in sc.row(0), sc.row(0))

# Drag Windows: Outline, the default. While the button is held the window
# stays where it was and its outline -- its title in the top edge -- follows
# the mouse, composited by the console and never drawn into the screen; let
# go, the window goes there and draws once. Read mid-drag, before release.
def olmid(feed, pre=""):
    path = "/tmp/hibr-desktop-ol-%d.hibr" % os.getpid()
    open(path, "w").write(fixture("%s. %s\n%s\ndt_open\n%s\ndt_run\ndt_close\n"
                          % (load(MOD), WM, pre, ONE)))
    t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.5)
    t.keys([press(6, 20)])
    n0 = len(t.raw)
    t.keys(feed)
    mid = t.screen()
    step = len(t.raw) - n0
    t.keys([release(9, 24), 0.3])
    after = t.screen()
    t.quit(b"qy", 1.0)
    os.unlink(path)
    return mid, after, step


mid, after, step = olmid([drag(9, 24)])
check("mid-drag the window stays put and its outline, titled, is where it goes",
      mid.find("┤ Hello ├") == (6, 12) and mid.g[9][14] == "┌" and
      "Hello" in mid.row(9)[14:44] and mid.g[16][43] == "┘", mid)
check("let go, the window is there, drawn whole, and the outline gone",
      after.find("┤ Hello ├") == (9, 16) and after.g[16][43] == "◢", after)
check("and a step of the drag costs the outline's edge, not a frame",
      0 < step < 1500, step)
mid, after, _ = olmid([drag(9, 24), b"\x1b", 0.2])
check("escape puts it down where it started, with no outline left",
      after.find("┤ Hello ├") == (6, 12) and after.g[16][20] == "·" and
      after.g[16][43] == "·" and after.g[12][43] == "·", after)
mid, after, _ = olmid([drag(9, 24)], pre="DT_MOVEMODE=solid")
check("Drag Windows: Solid moves it at every step, as before",
      mid.find("┤ Hello ├") == (9, 16), mid)


# Let go over a workspace's number on the bar and the window goes to that
# workspace: decided from where it was, which an outline drag never moved.
sc0, _ = run(ONE, [0.3])
bar = sc0.row(0)
ws2 = bar.find(" 2 ") + 1 if " 1 2 " in bar else -1
sc, _ = run(ONE, [press(6, 20), drag(0, ws2), release(0, ws2), 0.3])
check("dropped on a workspace's number, it goes to that workspace",
      ws2 > 0 and sc.find("Hello") is None and sc.g[6][10] == "·", (ws2, sc))


# Drag Windows: Solid on a terminal that copies rectangles (Gitea #337): each
# step is sent as a copy of the window, and a window that says nothing in it
# changed is not drawn again -- the wallpaper paints the strip it left. The
# screen is the same as without the copy; what moves on the wire is less.
CPYAPP = ('fn cpy_draw(int id, int h, int w, int row, int col) {\n'
          '\tlocal r=1 c bg\n'
          '\twhile [ $r -le "$h" ]; do c=1; while [ $c -le "$w" ]; do\n'
          '\t\tprintf -v bg "#%02x%02x40" $((r * 20)) $((c * 8))\n'
          '\t\tconsole pen "#c0c0c8" "$bg"\n'
          '\t\tconsole put -p "w$id" $r $c x; c=$((c + 1)); done; r=$((r + 1)); done\n'
          '\tCPYN=$((CPYN + 1))\n'
          '}\n'
          'fn cpy_dirty(int id) { return 1; }\n'
          'CPYN=0\n'
          'dt_app cpy "Copy" 8 30\n')


def cpyrun(caps):
    path = "/tmp/hibr-desktop-cpy-%d.hibr" % os.getpid()
    open(path, "w").write(fixture("%s. %s\nDT_MOVEMODE=solid\n%s\ndt_open\n"
                          'dt_new "Copy" 8 30 6 10 cpy\ndt_run\ndt_close\n'
                          % (load(MOD), WM, CPYAPP)))
    t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.8,
             caps=caps)
    t.keys([0.5, press(6, 20)])
    n0 = len(t.raw)
    t.keys([drag(7, 22), 0.2, drag(8, 24), 0.2, drag(9, 26), 0.2])
    n = len(t.raw) - n0
    # The drop's frame, not a pause: a slow build draws the last step of a
    # drag after the release has been read, and a screenshot taken 0.4 s
    # on was one step short under the sanitizers.
    t.keys([release(9, 26)])
    sc = t.until(lambda sc: (sc.find("┤ Copy ├") or (0, 0))[0] == 9, 60)
    t.quit(b"qy", 1.0)
    os.unlink(path)
    return sc, n, t.raw


csc, cn, craw = cpyrun(["deccra"])
psc, pn, praw = cpyrun([])
check("a solid drag on a terminal that copies sends the window as copies",
      craw.count(b"$v") >= 3 and praw.count(b"$v") == 0,
      (craw.count(b"$v"), praw.count(b"$v")))
check("and puts the same screen there, for fewer bytes",
      csc.find("┤ Copy ├") == psc.find("┤ Copy ├") and
      csc.find("┤ Copy ├") is not None and cn < pn and
      all(csc.g[r][q] == psc.g[r][q] and csc.p[r][q] == psc.p[r][q]
          for r in range(1, 23) for q in range(0, 70)),
      (cn, pn, csc.find("┤ Copy ├"), psc.find("┤ Copy ├")))


# A terminal window that scrolls, on a terminal that copies (Gitea #353): the
# window tells the display how its rows moved since it was last drawn, and the
# display moves them with one copy, so a step costs the rows that are new. The
# program prints a chunk per key -- on the screen, then with the view scrolled
# back into the history and forward again, then in a scroll region of the
# alternate screen -- and every step is compared, glyph and pen, with the same
# step on a terminal that does not copy: a final screen alone cannot see a
# step that was drawn wrong on the way.
SCRPROG = r"""stty -echo
i=0; k=0
while read -r x; do
	k=$((k + 1))
	case $x in
	n) j=0
	   while [ $j -lt 6 ]; do
		i=$((i + 1)); j=$((j + 1))
		printf 'line %03d %d %d %d\n' $i $((i * 7919)) $((i * 104729)) $((i * 1299709))
	   done
	   printf 'end-%d\n' $k ;;
	a) printf '\033[?1049h\033[2J\033[1;1Htitle\033[2;9r\033[9;1H' ;;
	r) j=0
	   while [ $j -lt 4 ]; do
		i=$((i + 1)); j=$((j + 1))
		printf '\nalt %03d %d %d' $i $((i * 7919)) $((i * 104729))
	   done
	   printf '\0337\033[11;1Hend-%d\0338' $k ;;
	esac
done
"""


def scrrun(caps):
    prog = scratch("hibr-desktop-scr.sh")
    open(prog, "w").write(SCRPROG)
    path = scratch("hibr-desktop-scr.hibr")
    open(path, "w").write(fixture("%s. %s\ndt_regload %s/term.hibr\nDT_ICONS=0\n"
                          'dt_open\nDT_OPENCMD=(/bin/sh %s)\ndt_new "Terminal" 14 60 2 5 term\ndt_run\ndt_close\n'
                          % (load(MOD, "build/mods/pty.so", "build/mods/term.so"),
                             WM, tree("programs/desktop/apps"), prog)))
    t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.8,
             caps=caps)
    t.collect(0.8)
    steps, k = [], 0
    for key in [b"n\r", b"n\r", b"n\r", wheel(8, 30), wheel(8, 30, up=False),
                b"n\r", b"a\r", b"r\r", b"r\r"]:
        if key.endswith(b"\r"):
            k += 1
            if key != b"a\r":
                t.send(key)
                sc = t.until("end-%d" % k, 60)
            else:
                t.send(key)
                sc = t.until("title", 60)
        else:
            t.keys([key])
            sc = t.until(lambda s, f=t.frames(): t.frames() > f, 20)
        t.collect(0.3)
        sc = t.screen()
        steps.append([(sc.g[r][2:66], sc.p[r][2:66]) for r in range(2, 17)])
    t.quit(b"qy", 1.0)
    os.unlink(path)
    os.unlink(prog)
    return steps, t.raw


sst, sraw = scrrun(["deccra"])
pst, praw = scrrun([])
sdiff = [i for i, (a, b) in enumerate(zip(sst, pst)) if a != b]
check("a terminal window that scrolls is moved on a terminal that copies",
      sraw.count(b"$v") >= 4 and praw.count(b"$v") == 0,
      (sraw.count(b"$v"), praw.count(b"$v")))
check("and every step -- the program's scroll, the view moved back and "
      "forth, a region of the alternate screen -- shows the same cells, "
      "for fewer bytes", not sdiff and len(sst) == 9 and
      len(sraw) < len(praw) and
      any("end-3" in "".join(g) for g, _ in sst[2]),
      (sdiff, len(sraw), len(praw)))


def rzmid(feed):
    path = "/tmp/hibr-desktop-olrz-%d.hibr" % os.getpid()
    open(path, "w").write(fixture("%s. %s\n\ndt_open\n%s\ndt_run\ndt_close\n"
                          % (load(MOD), WM, ONE)))
    t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.5)
    t.keys([press(13, 39)] + feed)
    mid = t.screen()
    t.keys([release(17, 51), 0.3])
    after = t.screen()
    t.quit(b"qy", 1.0)
    os.unlink(path)
    return mid, after


mid, after = rzmid([drag(17, 51)])
check("a corner resize is an outline too, the size changed only when let go",
      mid.g[13][39] == "◢" and mid.g[17][51] == "┘" and
      after.g[17][51] == "◢", (mid, after))

sc, _ = run(ONE, [press(6, 20), drag(0, 0), release(0, 0)])
check("a window cannot be dragged up over the bar",
      sc.find("┤ Hello ├") == (1, 2), sc)

sc, _ = run(ONE, [press(6, 20), drag(23, 79), release(23, 79)])
check("nor off the bottom right", sc.g[16][50] == "┌", sc)

sc, _ = run(ONE, [press(6, 37), release(6, 37)])
check("clicking the close button closes the window",
      sc.find("Hello") is None, sc)
check("and nothing is left where it was", sc.g[6][10] == "·", sc)

# Modifier drag -- #47 -- moves a window from a click anywhere in its
# body, not just its title bar; on by default since 0.73 with alt, and
# only for the configured modifier. ALT is bit 8 of the SGR mouse button
# byte.
ALT = 8
DRAG_BODY = [press(8, 15, ALT), drag(11, 27, ALT), release(11, 27, ALT)]

sc, _ = run(ONE, DRAG_BODY)
check("on by default: an alt-drag in the body moves the window",
      sc.find("┤ Hello ├") == (9, 24), sc)
sc, _ = run(ONE, DRAG_BODY, pre="DT_DRAGMOD=0")
check("and switched off, an alt-click in the body does not move it",
      sc.find("┤ Hello ├") == (6, 12), sc)

sc, _ = run(ONE, DRAG_BODY, pre="DT_DRAGMOD=1\nDT_DRAGKEY=alt")
check("enabled, with alt configured: it moves the same as the title bar",
      sc.find("┤ Hello ├") == (9, 24), sc)

sc, _ = run(ONE, DRAG_BODY, pre="DT_DRAGMOD=1\nDT_DRAGKEY=ctrl")
check("enabled, but configured for ctrl: alt alone still does nothing",
      sc.find("┤ Hello ├") == (6, 12), sc)

sc, _ = run(ONE, [press(8, 15), drag(11, 27), release(11, 27)],
            pre="DT_DRAGMOD=1\nDT_DRAGKEY=alt")
check("enabled, but the click itself carries no modifier: nothing moves",
      sc.find("┤ Hello ├") == (6, 12), sc)

# A title-bar button presses then releases, the same as any other
# clickable thing in a real GUI, and is only acted on if the release lands
# back on the same button. While held, only the glyph changes colour -- no
# block behind it: close's red goes lighter (checked in the raw bytes,
# since the screen model tracks characters, not colour), and a grey button
# takes the theme's accent.
CLOSE_BG_RGB = b"48;2;245;101;101"
CLOSE_PRESSED = b"38;2;249;170;170"
sc, raw = run(ONE, [press(6, 37)])
check("the close button's glyph turns lighter red while held, with no "
      "block behind it", CLOSE_PRESSED in raw and CLOSE_BG_RGB not in raw,
      raw)

sc, _ = run(ONE, [press(6, 37), drag(15, 15), release(15, 15)])
check("dragging off the close button before releasing cancels it",
      sc.find("Hello") is not None, sc)

sc, _ = run(ONE, [press(6, 35), release(6, 35)])
check("minimising takes the window off the screen",
      sc.g[6][10] == "·" and sc.g[10][20] == "·", sc)
sc, _ = run(ONE, [press(6, 35), release(6, 35), press(0, 70)])
check("and it is still listed, marked hidden, in the application menu",
      sc.find("· Hello") is not None, sc)

sc, _ = run(ONE, [press(6, 35), release(6, 35), press(0, 70), b"\r"])
check("choosing it there brings it back",
      sc.g[6][10] == "┌" and sc.find("┤ Hello ├") == (6, 12), sc)

sc, _ = run(ONE, [press(6, 33), release(6, 33)])
check("zooming fills the screen below the bar",
      sc.g[1][0] == "┌" and sc.g[23][79] == "◢", sc)
sc, _ = run(ONE, [press(6, 33), release(6, 33), press(1, 73), release(1, 73)])
check("and zooming again puts it back where it was",
      sc.g[6][10] == "┌" and sc.g[13][39] == "◢", sc)


# Two presses close enough together to count as one double click -- run()'s
# own default settle/collect between keys (0.25s + 0.2s) is longer than
# DT_DBLMS, so this needs its own tight timing rather than run()'s.
def dblclick_run(session, r, c, env=None):
    # This process's own name, the same as run()'s: a fixed path under /tmp
    # is shared with every other run of this suite, and tests/all.py and
    # tests/asan.py run side by side -- one unlinked the file the other was
    # about to be started on, which fails as "no such file" in whichever got
    # there second and reads as nothing to do with double clicking.
    path = "/tmp/hibr-desktop-dblclick-%d.hibr" % os.getpid()
    open(path, "w").write(fixture("%s. %s\ndt_open\n%s\ndt_run\ndt_close\n"
                          % (load(MOD), WM, session)))
    t = Term(path, env=dict({"DT_TICK": "60"}, **(env or {})), rows=ROWS,
             cols=COLS, settle=0.5)
    t.send(press(r, c), settle=0.1, collect=0.05)
    t.send(press(r, c), settle=0.3, collect=0.2)
    sc = t.screen()
    t.quit(b"qy", 1.0)
    os.unlink(path)
    return sc


sc = dblclick_run(ONE, 6, 20)
check("double-clicking the title bar zooms it too, by default",
      sc.g[1][0] == "┌" and sc.g[23][79] == "◢", sc)
sc = dblclick_run(ONE, 6, 20, env={"DT_DBLACTION": "none"})
check("DT_DBLACTION=none turns that off",
      sc.g[6][10] == "┌" and sc.g[1][0] != "┌", sc)

# --- window chrome: frame, button side, title alignment, icon style -------
#
# DT_FRAME, DT_BTNORDER, DT_TITLEALIGN and DT_BTNSTYLE are the Windows pane's
# pane's own four settings (programs/desktop/control-panel/window-style.hibr);
# tests/apps.py checks the pane itself, this checks what each value actually
# draws. Every button style is 5 (fixed) or 7 (movable) characters wide, the
# same as the original brackets, so a style change alone never moves where a
# button is clicked -- only what is drawn there.

sc, _ = run(ONE, env={"DT_FRAME": "double"})
check("DT_FRAME=double draws double-line corners and sides",
      sc.g[6][10] == "╔" and sc.g[6][39] == "╗" and
      sc.g[13][10] == "╚" and sc.g[9][10] == "║", sc)
check("and the grow box still overwrites its own corner, same as single",
      sc.g[13][39] == "◢", sc)
check("and the title and buttons are unaffected by the frame style",
      sc.find("┤ Hello ├") == (6, 12) and sc.g[6][37] == "x", sc)

sc, _ = run(ONE, env={"DT_FRAME": "rounded"})
check("DT_FRAME=rounded draws arcs at the corners, single lines between",
      sc.g[6][10] == "╭" and sc.g[6][39] == "╮" and sc.g[13][10] == "╰" and
      sc.g[9][10] == "│" and sc.g[13][39] == "◢", sc)

sc, raw = run(ONE, env={"DT_FRAME": "none"})
check("DT_FRAME=none draws no border -- the title bar is the only row of frame",
      sc.find("┌") is None and sc.find("└") is None and
      sc.g[13][10] != "│" and sc.g[13][39] != "◢", sc)
check("and no tick marks either -- those are box-drawing glyphs too",
      sc.find("┤") is None and sc.find("├") is None, sc)
check("but the title and its buttons are still there, same as ever",
      sc.find("Hello") is not None and sc.find("Hello")[0] == 6 and
      "x" in sc.row(6), sc)
sc, _ = run(ONE, [press(6, 20), drag(9, 24), release(9, 24)],
            env={"DT_FRAME": "none"})
check("and the (undrawn) title bar can still be dragged",
      sc.find("Hello") == (9, 18), sc)
sc, _ = run(ONE, [press(6, 37), release(6, 37)], env={"DT_FRAME": "none"})
check("and its close button still closes it",
      sc.find("Hello") is None, sc)

BTNLEFT = {"DT_BTNORDER": "close min max title shade"}
sc, _ = run(ONE, env=BTNLEFT)
check("buttons above Title in the list sit left of the title, in the list's "
      "order -- close, min, max",
      sc.g[6][12] == "x" and sc.g[6][14] == "_" and sc.g[6][16] == "□" and
      sc.find("┤ Hello ├") == (6, 18), sc)
sc, _ = run(ONE, [press(6, 12), release(6, 12)], env=BTNLEFT)
check("and the close button, now leftmost, still closes it",
      sc.find("Hello") is None, sc)
sc, _ = run(ONE, [press(6, 14), release(6, 14), press(0, 70)],
            env=BTNLEFT)
check("while the one beside it is min, not close",
      sc.find("· Hello") is not None, sc)

sc, _ = run(ONE, env={"DT_BTNORDER": "close title max min shade"})
check("and Title in the middle of the list splits them either side of it",
      sc.g[6][12] == "x" and "□ _" in sc.row(6), sc)
sc, _ = run(ONE, env={"DT_BTNON": "max close"})
check("a button switched off is not drawn, and the rest close up",
      "□ x" in sc.row(6) and "_" not in sc.row(6), sc.row(6))
sc, _ = run(ONE, env={"DT_BTNON": "close shade max min"})
check("and shade has a glyph of its own in the plain styles",
      "^ □ _ x" in sc.row(6), sc.row(6))
at = sc.find("^")
sc, _ = run(ONE, [press(*at), release(*at)], env={"DT_BTNON": "close shade max min"})
check("which rolls the window up to its title bar",
      sc.find("Hello") is not None and "│" not in sc.row(8), sc)
sc, _ = run(ONE, env={"DT_TITLEALIGN": "center"})
check("DT_TITLEALIGN=center centres the title on the bar's own full width",
      sc.find("┤ Hello ├") == (6, 20), sc)
sc, _ = run(ONE, env={"DT_TITLEALIGN": "right"})
check("and right pins it against the button cluster",
      sc.find("┤ Hello ├") == (6, 23), sc)
sc, _ = run(ONE, env=dict(BTNLEFT, DT_TITLEALIGN="center"))
check("and centring lands in the same place regardless of which side the "
      "buttons are docked on -- centring in the room they leave instead "
      "pushed the title away from them by about half their own width, in "
      "opposite directions depending on the side, which is what read as "
      "off-centre",
      sc.find("┤ Hello ├") == (6, 20), sc)

FIXEDONE = ('dt_app fx "Fixed" 6 20 once "◆" fixed\n'
            'dt_new "Fixed" 6 20 6 10 fx\n')
sc, _ = run(FIXEDONE, env={"DT_TITLEALIGN": "center"})
check("and a fixed window's own narrower cluster still centres correctly",
      sc.find("┤ Fixed ├") == (6, 15), sc)

NARROWFIXED = ('dt_app fx "Fixedish" 6 20 once "◆" fixed\n'
               'dt_new "Fixedish" 6 20 6 10 fx\n')
sc, _ = run(NARROWFIXED, env={"DT_TITLEALIGN": "center"})
check("and on a bar too narrow for true centre, it clamps short of the "
      "buttons rather than running into them",
      sc.find("┤ Fixedish ├") == (6, 12), sc)

AMBER_FG = b"38;2;246;173;85"
GREEN_FG = b"38;2;104;211;145"
RED_FG = b"38;2;245;101;101"
sc, raw = run(ONE, env={"DT_BTNSTYLE": "circles"})
check("DT_BTNSTYLE=circles colours all three buttons, traffic-light style",
      AMBER_FG in raw and GREEN_FG in raw and RED_FG in raw and
      sc.g[6][33] == "●" and sc.g[6][35] == "●" and sc.g[6][37] == "●", sc)
sc, raw = run(ONE, env={"DT_BTNSTYLE": "squares"})
check("DT_BTNSTYLE=squares does the same with a different glyph",
      AMBER_FG in raw and GREEN_FG in raw and RED_FG in raw and
      sc.g[6][37] == "■", sc)
sc, raw = run(ONE, env={"DT_BTNSTYLE": "diamonds"})
check("DT_BTNSTYLE=diamonds and dashes colour them too, each its own glyph",
      AMBER_FG in raw and GREEN_FG in raw and RED_FG in raw and
      sc.g[6][33] == "◆" and sc.g[6][37] == "◆", sc)
sc, raw = run(ONE, env={"DT_BTNSTYLE": "dashes"})
check("and dashes are three dashes, in the same three colours",
      AMBER_FG in raw and GREEN_FG in raw and RED_FG in raw and
      sc.g[6][33] == "━" and sc.g[6][35] == "━" and sc.g[6][37] == "━", sc)
sc, _ = run(ONE, [press(6, 37), release(6, 37)], env={"DT_BTNSTYLE": "circles"})
check("a style change never moves where a button is clicked, only its glyph",
      sc.find("Hello") is None, sc)

# An app declared fixed has no maximise button at all -- not dimmed, not
# there -- so a game whose board is one size does not offer to stretch it.
# These sessions open their window with dt_launch and then click where it
# lands, so they keep the old cascade rather than follow smart placement.
FIXED = ('dt_app fx "Fixed" 6 20 once "◆" fixed\n'
         'fx_draw() { console put -p "w$1" 1 1 "hi"; }\n'
         'DT_PLACE=cascade\ndt_launch fx\n')
sc, _ = run(FIXED)
check("a fixed app has no maximise button",
      sc.find("┤_ x├") is not None and sc.find("┤□ _ x├") is None, sc)
check("and no grow box is drawn at its corner", sc.g[9][27] == "┘", sc)
sc, _ = run(FIXED, [press(4, 21)])
check("clicking where it would be does not zoom",
      sc.find("┤ Fixed ├") is not None and sc.find("┤_ x├") is not None, sc)
sc, _ = run(FIXED, [press(9, 27), drag(15, 40), release(15, 40)])
check("dragging its corner does not resize it",
      sc.g[9][27] == "┘" and sc.find("┤ Fixed ├") == (4, 10), sc)
# Three rights, not two: every bar reads File, Edit, the app's own menus,
# Window since 0.99.93, and this app declares none, so Window is third
# (Gitea #120).
sc, _ = run(FIXED, [b"\x1b[21~", b"\x1b[C", b"\x1b[C", b"\x1b[C"])
check("Zoom is dimmed on the Window menu for it",
      sc.find("Zoom") is not None and sc.at(sc.find("Zoom")[0], 22) != "z", sc)
check("and so is Resize",
      sc.find("Resize") is not None and sc.at(2, 22) != "r", sc)
sc = dblclick_run(FIXED, 4, 15)
check("a fixed window's double-click does not zoom it either",
      sc.g[9][27] == "┘", sc)

# The bar's app name follows focus even for an app with no menus of its own
# to merge in -- Clock and About are exactly this shape, and used to show
# Desktop while focused, since MB_APP was only set as a side effect of
# finding a _menus function to call.
NOMENU = 'dt_app nm "NoMenu" 6 20\nnm_draw() { :; }\nDT_PLACE=cascade\ndt_launch nm\n'
sc, _ = run(NOMENU)
check("an app with no menus of its own still names itself in the bar",
      sc.find("NoMenu ▾") is not None, sc)
# And the bar it gets is the same shape as every other app's. An app that
# declares no menus had no File at all until 0.99.93 -- Clock, Control
# Panel, About, Screenshot and every dialog -- so the two menus a person
# reaches for most moved about from one window to the next (Gitea #120).
# The window manager declares File > Close for them in one place, rather
# than each of twenty-four files remembering to.
bar = sc.text().splitlines()[0]
bf, be = bar.find("File"), bar.find("Edit")
check("and the File, Edit bar every other app has",
      bf >= 0 and bf < be, sc)

# Chalk and Slate (Blit ADR 0210): Blit's own window chrome, as values of
# Frame, Title Bar, Window Buttons, Dialog Buttons and a note's Frame,
# drawn from its glyphs and checked cell by cell against the layout Blit's
# owner-approved renders have -- by glyph name, since a glyph here is a
# private-use code point. Every one of them draws its own part and nothing
# else (the owner's rule, after 0.99.438 let one reach into another), and
# the checks after the layout's are each a coupling that once existed.
GLYPHPARTS = ("stripe stripe-first stripe-last stripe-before-title "
              "stripe-after-title title stripe-to-box stripe-from-box "
              "stripe-between close shade zoom frame-left frame-right-top "
              "frame-right frame-bottom-left frame-bottom-first frame-bottom "
              "frame-bottom-right frame-top-left frame-top frame-top-right "
              "note-close dialog-top-left dialog-top dialog-top-right "
              "dialog-left dialog-right dialog-bottom-left dialog-bottom "
              "dialog-bottom-right button-left button-right default-button-left "
              "default-button-right").split()
GLYPHNAME = {}
for _i, _n in enumerate(GLYPHPARTS):
    GLYPHNAME[0x101231 + _i] = "C:" + _n
    GLYPHNAME[0x101254 + _i] = "S:" + _n
for _i, _n in enumerate(("F:frame-left F:frame-right F:frame-bottom-left F:frame-bottom "
                         "F:frame-bottom-right C:title-end-left C:title-end-right "
                         "S:title-end-left S:title-end-right C:title-end-plain-left "
                         "C:title-end-plain-right S:title-end-plain-left "
                         "S:title-end-plain-right C:close-pressed C:shade-pressed "
                         "C:zoom-pressed C:grow C:grow-pressed S:close-pressed "
                         "S:shade-pressed S:zoom-pressed S:grow S:grow-pressed").split()):
    GLYPHNAME[0x1012AE + _i] = _n


def glyphrow(sc, r, c0, n):
    """The cells of a row as Chalk and Slate glyph names, anything else as
    the text it is."""
    out = []
    for c in range(c0, c0 + n):
        g = sc.g[r][c]
        out.append(GLYPHNAME.get(ord(g[0]) if g else 32, g or " "))
    return out


def penbg(p):
    m = re.search(r"48;2;\d+;\d+;\d+|48;5;\d+|49", p)
    return m.group(0) if m else None


CHALK = ("DT_GLYPHSET=blit; DT_FRAME=edge; DT_TITLEBAR=chalk; DT_BTNSTYLE=chalk; "
         "DT_BTNORDER='close title shade max min'; DT_BTNON='close shade max'\n")
sc, _ = run('dt_new Notes 6 24 2 2\n', pre=CHALK.replace("DT_BTNON='close shade max'", "DT_BTNON='close shade max min'"))
check("and Blit's boxes have a minimise of their own",
      "\U001012CD" in sc.row(2), sc.row(2))
sc, _ = run('dt_new Notes 6 24 2 2\n', pre=CHALK)
row = glyphrow(sc, 2, 2, 24)
check("a Chalk title bar with Chalk buttons split is Blit's layout, cell for cell",
      row[:4] == ["C:title-end-left", "C:stripe-to-box", "C:close", "C:stripe-from-box"] and
      row[8:15] == ["C:stripe-before-title", "N", "o", "t", "e", "s", "C:stripe-after-title"] and
      row[-6:] == ["C:stripe-to-box", "C:shade", "C:stripe-between", "C:zoom",
                   "C:stripe-from-box", "C:title-end-right"], row)
check("and its title is framed, the bar's line in the ink",
      ";51;" in sc.p[2][11] and "58:2::" in sc.p[2][11], sc.p[2][11])
check("and its frame's cells are the window's face, out to the line on their edge",
      glyphrow(sc, 3, 2, 1) == ["F:frame-left"] and glyphrow(sc, 3, 25, 1) == ["F:frame-right"]
      and penbg(sc.p[3][2]) == penbg(sc.p[3][3]) and penbg(sc.p[3][25]) == penbg(sc.p[3][3])
      and penbg(sc.p[3][2]) != penbg(sc.p[3][0]), (sc.p[3][2], sc.p[3][3], sc.p[3][0]))
check("and the bottom row is the one frame's, corner to corner",
      glyphrow(sc, 7, 2, 2) == ["F:frame-bottom-left", "F:frame-bottom"] and
      glyphrow(sc, 7, 24, 1) == ["F:frame-bottom"], glyphrow(sc, 7, 2, 24))
sc, _ = run('dt_new Notes 6 24 2 2\n', pre=CHALK.replace("DT_GLYPHSET=blit; ", ""))
check("without Blit's glyphs, chalk is drawn as the plain styles",
      sc.g[2][2] == "┌" and sc.find("Notes") is not None, glyphrow(sc, 2, 2, 24))
SLATE = ("DT_GLYPHSET=blit; DT_FRAME=edge; DT_TITLEBAR=slate; DT_BTNSTYLE=slate; "
         "DT_BTNORDER='title close shade max min'; DT_BTNON='close shade max'; DT_TITLE='#3c3c43'\n")
sc, _ = run('dt_new Back 6 24 5 30\ndt_new Front 6 24 2 2\n', pre=SLATE)
front, back = glyphrow(sc, 2, 2, 24), glyphrow(sc, 5, 30, 24)
check("Slate is one glyph set, coloured by the scheme: the title bar's colour, the boxes on the right",
      front[:2] == ["S:title-end-left", "S:stripe"] and penbg(sc.p[2][3]) == "48;2;60;60;67" and
      front[-8:] == ["S:stripe-to-box", "S:close", "S:stripe-between", "S:shade",
                     "S:stripe-between", "S:zoom", "S:stripe-from-box", "S:title-end-right"],
      (front, sc.p[2][3]))
check("and a window without the focus is the plain bar, its title dim, no boxes",
      "S:close" not in back and back.count("S:title") > 10 and
      back[0] == "S:title-end-plain-left" and back[-1] == "S:title-end-plain-right" and
      ";51:2;" in sc.p[5][30 + back.index("B")], back)
# The menu bar's shadow falls on the desktop, never on a window touching
# the bar: an Embossed title bar went dark and its boxes black when zoomed,
# since a zoomed window's title bar is on the shadow's row (0.99.480).
sc, _ = run('dt_new Notes 6 24 1 4\n', pre=SLATE)
nosh, _ = run('dt_new Notes 6 24 1 4\n', pre=SLATE + "DT_BARSHADOW=0\n")
check("a window on the row under the menu bar keeps its own colours, and "
      "the bar's shadow still falls on the desktop beside it",
      sc.p[1][6:26] == nosh.p[1][6:26] and sc.p[1][60] != nosh.p[1][60],
      (sc.p[1][6], nosh.p[1][6], sc.p[1][60], nosh.p[1][60]))
# Programs told light or dark (wm/appmode): from the scheme's own face, or
# the Appearance setting, to GTK through GTK_THEME and to anything that
# asked through dt_modehook -- never over a GTK_THEME the person set.
r = subprocess.run([screen.HIBR, "-c", ". %s\n"
                    "seen=; hk() { seen=\"$seen $1\"; }; dt_modehook hk\n"
                    "g() { sh -c 'printf \"%%s|\" \"${GTK_THEME-unset}\"'; }\n"
                    "DT_FACE='#101820'; dt_modetick; g\n"
                    "DT_FACE='#f5f2ea'; dt_modetick; g\n"
                    "DT_APPMODE=dark; dt_modetick; g\n"
                    "echo \"hooks=$seen\"\n" % WM],
                   env=dict((k, v) for k, v in os.environ.items() if k != "GTK_THEME"),
                   capture_output=True, text=True, timeout=30)
r2 = subprocess.run([screen.HIBR, "-c", ". %s\nDT_FACE='#101820'; dt_modetick; "
                     "sh -c 'printf %%s \"$GTK_THEME\"'\n" % WM],
                    env=dict(os.environ, GTK_THEME="Mine"), capture_output=True, text=True, timeout=30)
check("programs are told the desktop is dark on a dark scheme and nothing on a "
      "light one, Light or Dark in Appearance overrides the scheme, a hook hears "
      "each change, and a GTK_THEME of the person's own is left alone",
      r.stdout.startswith("Adwaita:dark|unset|Adwaita:dark|") and
      "hooks= dark dark light dark" in r.stdout and r2.stdout == "Mine",
      (r.stdout, r.stderr, r2.stdout))
sc, _ = run('dt_new Notes 6 24 2 2\n', [press(2, 4), release(2, 4)], pre=CHALK)
check("a press on Chalk's close box closes the window",
      sc.find("Notes") is None, sc)
sc, _ = run('dt_new Notes 6 24 2 2\n', [press(2, 21), release(2, 21)], pre=CHALK)
check("and one on its shade box rolls it up to its title bar",
      sc.find("Notes") is not None and glyphrow(sc, 3, 2, 1) == ["F:frame-bottom-left"],
      glyphrow(sc, 3, 2, 3))
SHD = scratch("shadeidle")
sc, _ = run('fn tk_draw(int id, int h, int w, int row, int col) { :; }\n'
            'fn tk_idle(int id) { echo x >> "%s"; dt_want 100; }\n'
            'dt_app tk Tk 6 24\nid := dt_new Tk 6 24 2 2 tk\ndt_shade "$id"\n' % SHD, [1.0], pre=CHALK)
check("a window rolled up still has its idle call, so a program in it is read",
      os.path.exists(SHD) and os.path.getsize(SHD) > 0, sc)
os.path.exists(SHD) and os.unlink(SHD)
# And one on the screen that its _dirty leaves alone: its _draw is what
# reads what it watches while it is drawn, so left alone it has its idle
# call instead -- a Browser on a quiet page left the web module's pipe
# unread, and the console's guard fired (hibr-browser, 2026-11-14). No
# frame is held back (DT_TERMMS=0): a held frame drains every window
# anyway, which is why the hole showed only now and then.
LID = scratch("leftidle")
sc, _ = run('fn tk_draw(int id, int h, int w, int row, int col) { :; }\n'
            'fn tk_dirty(int id) { return 1; }\n'
            'fn tk_idle(int id) { echo x >> "%s"; dt_want 100; }\n'
            'dt_app tk Tk 6 24\nid := dt_new Tk 6 24 2 2 tk\n' % LID, [1.0], pre=CHALK + "DT_TERMMS=0\n")
check("a window left alone by its own _dirty still has its idle call, so what it watches is read",
      os.path.exists(LID) and os.path.getsize(LID) > 0, sc)
os.path.exists(LID) and os.unlink(LID)
# Shade keeps the full height in a field of its own: snap's "sh" is its
# saved height, and sharing it made every snapped window read as shaded,
# its app undrawn (found by X Screen's resize check, now Screens').
sc, _ = run('fn snp_draw(int id, int h, int w, int row, int col) { console put -p "w$id" 2 2 "body here"; }\n'
            'dt_app snp Snp 8 30\nid := dt_new Snp 8 30 3 3 snp\ndt_snap "$id" left\n', [0.5])
check("a snapped window is not a shaded one: its app is still drawn",
      sc.find("body here") is not None, sc)
sc, _ = run('dt_new Notes 6 24 2 2\n', pre=CHALK)
check("a resizable Edge window's corner is the title bar style's grow box",
      glyphrow(sc, 7, 25, 1) == ["C:grow"], glyphrow(sc, 7, 22, 4))
sc, _ = run('dt_new Notes 6 24 2 2\n', [press(2, 4)], pre=CHALK)
check("and a Chalk box held down is drawn pressed", glyphrow(sc, 2, 4, 1) == ["C:close-pressed"],
      glyphrow(sc, 2, 2, 4))
sc, _ = run('dt_new Notes 6 24 2 2\n', pre=CHALK + "DT_SHADOWSHAPE=thin\n")
check("the Edge frame casts the shadow Shadow Shape says -- Thin, on Blit's glyphs, is "
      "the terminal's own, flush in the cells beyond the frame, inset 0",
      "66:2:1:0" in sc.p[2][26] and all("66:1:1:0" in sc.p[r][26] for r in range(3, 8)) and
      "66:4:1:0" in sc.p[8][2] and all("66:3:1:0" in sc.p[8][c] for c in range(3, 26)) and
      "66:5:1:0" in sc.p[8][26], ([sc.p[r][26] for r in range(2, 9)], sc.p[8][2:5]))
check("and nothing of it is on the frame's own cells",
      all("66:" not in sc.p[r][25] for r in range(2, 8)) and
      all("66:" not in sc.p[7][c] for c in range(2, 26)), [sc.p[r][25] for r in range(2, 8)])
sc, _ = run('dt_new Notes 6 24 2 2\n', pre=CHALK.replace("DT_FRAME=edge", "DT_FRAME=none"))
row = glyphrow(sc, 2, 2, 24)
check("a Chalk bar on no frame has its own end cells", row[0] == "C:title-end-left" and
      row[-1] == "C:title-end-right", row)
sc, _ = run('dt_new Notes 6 24 2 2\n', pre=CHALK.replace("DT_FRAME=edge", "DT_FRAME=single"))
row = glyphrow(sc, 2, 2, 24)
check("and between a drawn border's corners, none: the stripes run to them",
      row[0] == "┌" and row[-1] == "┐" and "C:title-end-left" not in row, row)
sc, _ = run('dt_new Notes 6 24 2 2\n', pre=CHALK.replace("DT_FRAME=edge", "DT_FRAME=chalk"))
check("a Frame that is no longer one is drawn single", sc.g[2][2] == "┌" and
      sc.g[3][2] == "│", glyphrow(sc, 3, 2, 3))
# Blit's glyphs come from its own catalogue where the machine has one, by id,
# and from the table generated from it where it has not.
BCAT = scratch("blitcat.json")
json.dump({"icons": [{"id": "wifi-signal-1", "codepoint": "101003"}], "cell_geometry": [
    {"id": "frame-left", "codepoint": "1012AF"}, {"id": "chalk-stripe", "codepoint": "101231"}]},
    open(BCAT, "w"))
BOUT = scratch("blitout")
sc, _ = run('printf "%%s" "${GL[wifi1]}" > %s\ndt_new Notes 6 24 2 2\n' % BOUT,
            pre=CHALK + "DT_BLITCAT=%s\n" % BCAT)
BWIDE = scratch("blitwide")
run('printf "%%s" "${GL[phoneoffcw]}" > %s\ndt_new Notes 6 24 2 2\n' % BWIDE, pre="DT_GLYPHSET=blit\n")
check("a two-cell glyph is its two halves side by side",
      open(BWIDE, encoding="utf8").read() == "\U001012EC\U001012ED",
      repr(open(BWIDE, encoding="utf8").read()))
check("this machine's catalogue says which codepoint a glyph is",
      open(BOUT, encoding="utf8").read() == "\U00101003", repr(open(BOUT, encoding="utf8").read()))
# The corner is the grow box, which the scratch catalogue lacks too, so it is
# the set's own; nothing on the bottom row is one of Blit's.
check("and a glyph it does not have is not drawn: no bottom corner, no Edge frame's "
      "bottom, and the nerd set's where there is one",
      sc.g[7][25] == chr(0x25E2) and
      not any(g and ord(g[0]) >= 0x100000 for g in sc.g[7][2:26]), glyphrow(sc, 7, 2, 24))
open(BCAT, "w").write("{ not a catalogue")
sc, _ = run('dt_new Notes 6 24 2 2\n', pre=CHALK + "DT_BLITCAT=%s\n" % BCAT)
check("a catalogue that cannot be read falls to the generated table",
      glyphrow(sc, 3, 2, 1) == ["F:frame-left"], glyphrow(sc, 3, 2, 3))
os.unlink(BCAT)
os.unlink(BOUT)
sc, _ = run('dt_new Notes 6 24 2 2\n', pre=CHALK.replace("DT_BTNSTYLE=chalk", "DT_BTNSTYLE=circles"))
row = glyphrow(sc, 2, 2, 24)
check("Window Buttons draws the buttons on any title bar: circles on a Chalk bar",
      "C:close" not in row and row[1] == "C:stripe-to-box" and
      not row[2].startswith("C:") and row[2].strip() != "", row)


# Blit's on/off controls as Control Panel > Appearance > Checkboxes offers them,
# by their code points, drawn through the one widget every app calls.
CHKAPP = ('fn chk_draw(int id, int h, int w, int row, int col) { dt_check "$id" 1 1 1 "On"; '
          'dt_check "$id" 2 1 0 "Off"; }\ndt_app chk Chk 6 24\ndt_new Chk 6 24 2 2 chk\n')


def chkcells(style, blit=True, bar="line"):
    sc, _ = run(CHKAPP, pre=("DT_GLYPHSET=blit; " if blit else "") +
                "DT_CHECKS=%s; DT_TITLEBAR=%s\n" % (style, bar))
    return sc, [ord(sc.g[3][c][0]) if sc.g[3][c] else 32 for c in range(3, 8)]


sc, on = chkcells("box", bar="chalk")
check("a box under a Flat title bar is Blit's flat box, the label a cell on",
      on[0] == 0x10129B and sc.find("On") == (3, 5), [hex(x) for x in on])
sc, on = chkcells("box", bar="slate")
check("and under Embossed its embossed box",
      on[0] == 0x10129E and sc.find("On") == (3, 5), [hex(x) for x in on])
sc, on = chkcells("box")
check("and under any other title bar a plain box",
      sc.find("[x]") is not None, [hex(x) for x in on])
sc, on = chkcells("capsule")
check("and capsule its three-cell switch, side by side, the label after it",
      on[:3] == [0x1012AB, 0x1012AC, 0x1012AD] and sc.find("On") == (3, 7), [hex(x) for x in on])
sc, on = chkcells("capsule", blit=False)
check("and away from Blit's glyphs a switch is a knob",
      sc.find("o)") is not None or sc.find("●)") is not None, sc)


# Blit's icon pen (Blit ADR 0221): the menu bar and the desktop are told apart,
# cell by cell, and hold takes it off for a display that is not Blit.
sc, raw = run('dt_new Notes 6 24 2 2\n', pre="DT_GLYPHSET=blit; DT_BARICON=auto\n")
check("Menu Bar Icons auto sends the icon pen, on the bar's cells",
      b"\x1b[1;1H\x1b[0;68:1;" in bytes(raw), bytes(raw)[:300])
sc, raw = run('dt_new Notes 6 24 2 2\n', pre="DT_GLYPHSET=blit\n")
check("and by default nothing asks for it, so a terminal is never sent one",
      b";68:" not in bytes(raw), bytes(raw)[-200:])


def glyphconfirm(pre):
    path = scratch("glyphconfirm.hibr")
    open(path, "w").write(fixture("%s. %s\n%s\ndt_open\ndt_confirm 'Delete this?' true desktop\n"
                          "dt_run\ndt_close\n" % (load(MOD), WM, pre)))
    t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.5)
    t.keys([0.3])
    sc = t.screen()
    t.quit(b"nqy", 1.2)
    os.unlink(path)
    return sc


sc = glyphconfirm(SLATE + "DT_DLGBTN=filled\n")
m = sc.find("Delete this?")
yes = sc.find("Yes")
check("the confirm box wears the windows' chrome -- Slate's title bar -- and its buttons "
      "are Dialog Buttons', plain filled here",
      m is not None and any(x.startswith("S:stripe") for x in glyphrow(sc, m[0] - 2, 0, COLS)) and
      yes is not None and ";51" not in sc.p[yes[0]][yes[1]], sc)
sc = glyphconfirm("DT_GLYPHSET=blit; DT_DLGBTN=slate\n")
yes, no = sc.find("Yes"), sc.find("No")
check("and Dialog Buttons slate under plain windows: the default a thick ring between its caps",
      yes is not None and no is not None and ";51:3;" in sc.p[yes[0]][yes[1]] and
      glyphrow(sc, yes[0], yes[1] - 1, 1) == ["S:default-button-left"] and
      glyphrow(sc, no[0], no[1] - 1, 1) == ["S:button-left"] and
      sc.find("┌") is not None,
      (sc.p[yes[0]][yes[1]] if yes else None, sc.p[no[0]][no[1]] if no else None))


def glyphnote(pre):
    path = scratch("glyphnote.hibr")
    open(path, "w").write(fixture("%s. %s\n%sdt_open\ndt_note \"Saved the file\"\ndt_run\ndt_close\n"
                          % (load(MOD), WM, pre)))
    t = Term(path, env={"DT_TICK": "300"}, rows=ROWS, cols=COLS, settle=0.5)
    sc = t.screen()
    t.quit(None, 1.0)
    os.unlink(path)
    return sc


sc = glyphnote(CHALK)
n = sc.find("Saved the file")
check("a note Same as Windows wears the windows' chrome: a Chalk title bar, not Blit's note",
      n is not None and any(x.startswith("C:stripe") or x == "C:title"
                            for x in glyphrow(sc, n[0] - 1, n[1] - 2, 12)) and
      "C:note-close" not in glyphrow(sc, n[0] - 1, n[1] - 4, 6), sc)
sc = glyphnote(CHALK + "DT_NOTEFRAME=chalk\n")
n = sc.find("Saved the file")
check("and a Frame of chalk saved before 0.99.444 is a plain note, with no close box "
      "that nothing answers",
      n is not None and sc.find("\u2502") is not None and
      "C:note-close" not in glyphrow(sc, n[0] - 1, n[1] - 4, 6), sc)
sc = glyphnote("DT_NOTEFRAME=single; DT_NOTECOLOUR=yellow\n")
n = sc.find("Saved the file")
check("Note Colour is every note's: a single-framed note in yellow",
      n is not None and penbg(sc.p[n[0]][n[1]]) == "48;2;255;250;175", n and sc.p[n[0]][n[1]])

# --- widgets -----------------------------------------------------------

# A key a hint names is a button for that key (dt_khint, Gitea #511): the
# click reaches the window's own _key as the key.
khf = scratch("khint.txt")
KH = ('kh_draw() { dt_khint "$1" 2 2 "Press Enter now or escape" Enter enter escape escape; }\n'
      'kh_key() { case $2 in enter | escape) printf "%s\\n" "$2" >> ' + khf + '; return 0 ;; esac; return 1; }\n'
      'dt_new "Hint" 8 40 4 10 kh\n')
if os.path.exists(khf):
    os.unlink(khf)
sc, _ = run(KH, [1.0, press(6, 19), release(6, 19), press(6, 32), release(6, 32), 0.3])
got = open(khf).read().split() if os.path.exists(khf) else []
if os.path.exists(khf):
    os.unlink(khf)
check("a click on a key named in a hint is that key, handed to the window",
      got == ["enter", "escape"], (got, sc))
#
# dt_check and dt_wdrop are draw helpers plus a per-window hit registry
# (WG); an app's own _click asks dt_hit which one, if any, was clicked and
# updates its own state, the same contract as everywhere else in the
# desktop. dt_droplist opens a popup of choices anchored under a dropdown,
# reusing the same context-menu machinery a right-click uses.
WIDGETS = ('dt_app wg "Widgets" 10 30 once "▢"\n'
           'declare -A WGS\n'
           'wg_draw() {\n'
           '\tdt_wclear "$1"\n'
           '\tdt_check "$1" 1 1 "${WGS[$1]:-0}" "Beep" chk\n'
           '\tdt_wdrop "$1" 3 1 10 "pick" drp\n'
           '}\n'
           'wg_pick() { dt_note "picked $2"; }\n'
           'wg_click() {\n'
           '\tlocal id=$1 r=$2 c=$3 tag wc\n'
           '\ttag := dt_hit "$id" "$r" "$c"\n'
           '\tcase $tag in\n'
           '\tchk) WGS[$id]=$((1 - ${WGS[$id]:-0})) ;;\n'
           '\tdrp) wc := dt_wcol "$id" "$r" "$tag"\n'
           '\t     dt_droplist "$id" "$r" "$wc" wg_pick one two three ;;\n'
           '\tesac\n'
           '}\n'
           'DT_PLACE=cascade\ndt_launch wg\n')
sc, _ = run(WIDGETS)
check("dt_check draws an unchecked box and its label",
      sc.find("[ ] Beep") == (5, 9), sc)
check("dt_wdrop draws a value with a caret", sc.find("pick     ▾") == (7, 9), sc)
sc, _ = run(WIDGETS, [press(5, 9)])
check("clicking the checkbox's own cell checks it, through dt_hit",
      sc.find("[x] Beep") == (5, 9), sc)
sc, _ = run(WIDGETS, [press(5, 20)])
check("but clicking past its region does nothing",
      sc.find("[ ] Beep") == (5, 9), sc)
sc, _ = run(WIDGETS, [press(7, 9)])
check("clicking a dropdown opens a popup of its choices beneath it",
      sc.find("one") == (8, 11) and sc.find("two") == (9, 11) and
      sc.find("three") == (10, 11), sc)
sc, _ = run(WIDGETS, [press(7, 17)])
check("and it aligns to the dropdown itself, not wherever inside it "
      "was clicked",
      sc.find("one") == (8, 11), sc)

# A note lasts only until the next key, and run()'s own qy teardown is a
# key -- checked before it, the same way the about-note test is.
path = scratch("desktop-widgets.hibr")
open(path, "w").write(fixture("%s. %s\n%s\ndt_open\n%s\ndt_run\ndt_close\n"
                      % (load(MOD), WM, "", WIDGETS)))
t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.6)
t.keys([press(7, 9), press(9, 10)])
sc = t.screen()
check("choosing one runs the callback with the id and the value",
      sc.find("picked two") is not None and sc.find("three") is None, sc)
t.quit(b"qy", 1.2)
os.unlink(path)

# A note used to be three plain rows with no border at all -- applying a
# wallpaper from the Wallpaper pane, a window that fills most of the
# screen, landed its own centred note on top of that same window and
# read as the screen having come out wrong rather than as a
# notification, until the next click or key (dismissing it) was
# mistaken for whatever "fixed" it. It has a real border now, and clears
# itself on a timeout, not only on the next key -- checked with nothing
# sent at all, so only the timeout could have cleared it.
NOTET = tempfile.mkdtemp(prefix="hibr-notet-")
p = os.path.join(NOTET, "session.hibr")
open(p, "w").write(
    fixture("%s. %s\ndt_open\ndt_note \"Hi there\"\ndt_run\ndt_close\n" % (load(MOD), WM))
)
t = Term(p, env={"DT_TICK": "300"}, rows=ROWS, cols=COLS, settle=0.5)
sc = t.screen()
check("a note shows in a real bordered box, not plain floating text",
      sc.find("┌") is not None and sc.find("Hi there") is not None, sc)
t.collect(3.0)
sc = t.screen()
check("and clears itself after its own timeout, with no key or click at all",
      sc.find("Hi there") is None, sc)
t.quit(None, 1.0)
shutil.rmtree(NOTET, True)

# Growl-style stacking: several notes fired together all show at once,
# stacked, not one replacing another the way a single DT_NOTE slot used
# to.
NOTEQ = tempfile.mkdtemp(prefix="hibr-noteq-")
p = os.path.join(NOTEQ, "session.hibr")
open(p, "w").write(
    fixture("%s. %s\ndt_open\ndt_note \"First\"\ndt_note \"Second\"\ndt_run\ndt_close\n"
    % (load(MOD), WM))
)
t = Term(p, env={"DT_TICK": "300"}, rows=ROWS, cols=COLS, settle=0.5)
sc = t.screen()
f1, f2 = sc.find("First"), sc.find("Second")
check("two notes fired together both show, stacked rather than one "
      "replacing the other",
      f1 is not None and f2 is not None and f1[0] != f2[0], sc)
t.quit(None, 1.0)
shutil.rmtree(NOTEQ, True)

# dt_notify's own clickable form: an action after the message runs when
# that note, specifically, is clicked, and the note is dismissed either
# way.
NOTIFY = tempfile.mkdtemp(prefix="hibr-notify-")
mark = os.path.join(NOTIFY, "clicked")
p = os.path.join(NOTIFY, "session.hibr")
open(p, "w").write(
    fixture("%s. %s\nnf_mark() { touch %s; }\ndt_open\n"
    "dt_notify \"Click me\" nf_mark\ndt_run\ndt_close\n"
    % (load(MOD), WM, mark))
)
t = Term(p, env={"DT_TICK": "300"}, rows=ROWS, cols=COLS, settle=0.5)
sc = t.screen()
hit = sc.find("Click me")
check("a dt_notify note is on screen before it is clicked",
      hit is not None, sc)
t.keys([press(hit[0], hit[1] + 1)])
# A click waits DT_DBLMS before it acts, since a second press in that time
# opens the note in a window instead (Gitea #227).
sc = t.until(lambda s: s.find("Click me") is None)
check("clicking it runs its own action", os.path.exists(mark), sc)
check("and dismisses the note", sc.find("Click me") is None, sc)
t.quit(None, 1.0)
shutil.rmtree(NOTIFY, True)

# A plain dt_note has no action -- clicking it only dismisses it.
DISMISS = tempfile.mkdtemp(prefix="hibr-notedismiss-")
p = os.path.join(DISMISS, "session.hibr")
open(p, "w").write(
    fixture("%s. %s\ndt_open\ndt_note \"Dismiss me\"\ndt_run\ndt_close\n"
    % (load(MOD), WM))
)
t = Term(p, env={"DT_TICK": "300"}, rows=ROWS, cols=COLS, settle=0.5)
sc = t.screen()
hit = sc.find("Dismiss me")
check("a plain dt_note is on screen before it is clicked",
      hit is not None, sc)
t.keys([press(hit[0], hit[1] + 1)])
sc = t.until(lambda s: s.find("Dismiss me") is None)
check("clicking a plain note with no action just dismisses it",
      sc.find("Dismiss me") is None, sc)
t.quit(None, 1.0)
shutil.rmtree(DISMISS, True)

# A note has a largest size, and one past it is cut and says so (Gitea
# #227): it used to be as wide as its text up to the screen, so a program's
# one-line message was a note two hundred columns wide. The ▾ sits on the
# bottom edge; a click there opens the note to its full length, and a
# double click on it opens the whole of it in a window of its own, which
# scrolls. A note that was cut does not time out, or the ▾ would be gone
# before anybody could use it. Each check reads past the cut, since a
# check that the ▾ is merely there passes against a note that wrapped and
# was never cut.
NOTECUT = tempfile.mkdtemp(prefix="hibr-notecut-")
p = os.path.join(NOTECUT, "session.hibr")
LONGNOTE = "This note is longer than a note may be. " + "word " * 60 + "THE-END"
open(p, "w").write(
    fixture("%s. %s\ndt_regload %s\ndt_open\ndt_note \"%s\"\ndt_note \"Short one\"\ndt_run\n"
    "dt_close\n" % (load(MOD), WM, tree("programs/desktop/system/notifications.hibr"),
                    LONGNOTE)))
t = Term(p, env={"DT_TICK": "300", "DT_NOTEMS": "700"}, rows=ROWS, cols=COLS,
         settle=0.5)
sc = t.screen()
top = sc.find("This note is longer")
box = [r for r in range(sc.rows) if top and sc.row(r).find("└") >= 0
       and r > top[0]]
bottom = box[0] if box else None
check("a note longer than its largest size is cut there, its bottom edge "
      "marked with ▾ and what follows the cut not drawn",
      top is not None and bottom is not None and bottom - top[0] <= 7
      and "▾" in sc.row(bottom) and sc.find("THE-END") is None, sc)
short = sc.find("Short one")
check("and a note that fits has no mark",
      short is not None and "▾" not in sc.row(short[0] + 1), sc)
t.collect(1.5)
sc = t.screen()
check("a cut note stays past its timeout, waiting to be opened, where a "
      "short one goes",
      sc.find("This note is longer") is not None
      and sc.find("Short one") is None, sc)
mark = sc.row(bottom).find("▾") if bottom is not None else -1
t.keys([press(bottom, mark), release(bottom, mark)])
sc = t.screen()
check("a click on its mark opens it to its full length, marked ▴ to shut",
      sc.find("THE-END") is not None and any("▴" in sc.row(r)
                                             for r in range(sc.rows)), sc)
t.keys([press(top[0], top[1] + 2), release(top[0], top[1] + 2),
        press(top[0], top[1] + 2), release(top[0], top[1] + 2)])
sc = t.until(lambda s: s.find("┤ Notification ├") is not None)
check("a double click opens the note in a window of its own",
      sc.find("┤ Notification ├") is not None, sc)
check("which shows its start and not yet its end, with a scrollbar",
      sc.find("This note is longer") is not None
      and sc.find("THE-END") is None, sc)
t.keys([b"\x1b[6~", b"\x1b[6~", b"\x1b[6~", b"\x1b[6~"])
sc = t.screen()
check("and scrolls to the rest of it with the page keys",
      sc.find("THE-END") is not None, sc)
t.quit(None, 1.0)
shutil.rmtree(NOTECUT, True)

# DT_NOTEPOS moves which corner new notes stack from.
CORNER = tempfile.mkdtemp(prefix="hibr-notecorner-")
p = os.path.join(CORNER, "session.hibr")
open(p, "w").write(
    fixture("%s. %s\ndt_open\ndt_note \"Corner\"\ndt_run\ndt_close\n" % (load(MOD), WM))
)
t = Term(p, env={"DT_TICK": "300", "DT_NOTEPOS": "bottom-left"},
         rows=ROWS, cols=COLS, settle=0.5)
sc = t.screen()
hit = sc.find("Corner")
check("DT_NOTEPOS=bottom-left stacks from the bottom-left instead",
      hit is not None and hit[0] >= ROWS - 4 and hit[1] <= 4, sc)
t.quit(None, 1.0)
shutil.rmtree(CORNER, True)

# The menu-bar bell opens a read-only history of notes already shown,
# even ones already gone -- the "center" a notification center needs.
BELL = tempfile.mkdtemp(prefix="hibr-notebell-")
p = os.path.join(BELL, "session.hibr")
bellapps = ('DT_APPDIRS+=("%s")\ndt_apps\n' % tree("programs/desktop/apps")
            + 'DT_SYSDIRS+=("%s")\ndt_sysapps\n' % tree("programs/desktop/system"))
open(p, "w").write(
    fixture("%s. %s\n%sdt_open\ndt_note \"Remembered\"\ndt_run\ndt_close\n"
    % (load(MOD), WM, bellapps))
)
t = Term(p, env={"DT_TICK": "300"}, rows=ROWS, cols=COLS, settle=0.5)
t.keys([press(0, COLS - 23)])
sc = t.screen()
# Since 0.99.315 it is a panel under the icon rather than a window.
check("the menu bar's own bell opens the notifications as a panel, not a window",
      sc.find("┤ Notifications ├") is None and sc.find("Notifications") is not None
      and sc.find("Show All…") is not None, sc)
check("and it lists a note already shown, timestamped, with who sent it",
      re.search(r"\d\d:\d\d Desktop\s+Remembered", sc.text()) is not None, sc)
r = sc.find("Show All…")
# Waited for by the idle marker, which holds for the window's first frame
# from its app's own process: a fixed 0.6 s was passed by the sanitizer
# build, whose process drew it 0.9 s after the press.
t.keys([press(r[0], r[1] + 1)] if r else [])
sc = t.screen()
check("and Show All on it opens the whole history as a window",
      sc.find("┤ Notifications ├") is not None
      and re.search(r"\d\d:\d\d  normal  Desktop\s+Remembered", sc.text()) is not None, sc)
t.quit(None, 1.0)
shutil.rmtree(BELL, True)

# Idle means asleep. Every other run here uses a 60ms DT_TICK, which no
# longer exists, and could never have caught a desktop waking on its own:
# this one opens a real terminal window, with a blinking cursor off and
# on, and counts how often the process actually wakes with nothing
# happening. The bar clock asks once a minute and the desktop icons' own
# mount rescan every 5s, so a quiet desktop is well under one wake a
# second; a blinking cursor is two draws a second by design.
def idle_wakes(env, session, act=None):
    d = tempfile.mkdtemp(prefix="hibr-idle-")
    p = os.path.join(d, "session.hibr")
    apps = ('DT_APPDIRS+=("%s")\ndt_apps\n' % tree("programs/desktop/apps")
            + 'DT_SYSDIRS+=("%s")\ndt_sysapps\n' % tree("programs/desktop/system"))
    open(p, "w").write(fixture("%s. %s\n%sdt_open\n%s\ndt_run\ndt_close\n"
                       % (load(MOD), WM, apps, session)))
    t = Term(p, env=env, rows=ROWS, cols=COLS, settle=1.5)
    t.collect(1.5)
    if act:
        act(t)
        t.collect(1.0)

    def vol():
        for l in open("/proc/%d/status" % t.pid):
            if l.startswith("voluntary_ctxt_switches"):
                return int(l.split()[1])

    def cpu():
        f = open("/proc/%d/stat" % t.pid).read().rsplit(")", 1)[1].split()
        return (int(f[11]) + int(f[12])) / os.sysconf("SC_CLK_TCK")
    # Not across a minute: the bar's clock asks for a frame as each one
    # turns, two frames and a handful of wakes, so a window that spanned
    # one read 1.3 to 1.7 wakes a second -- one run in ten, since six
    # seconds is a tenth of a minute, on 0.99.399 as much as 0.99.400
    # (4 and 2 of 20). That frame is the clock working, not the desktop
    # waking on its own.
    left = 60 - time.time() % 60
    if left < 7.0:
        t.collect(left + 0.5)
    a, c, t0 = vol(), cpu(), time.time()
    t.collect(6.0)
    took = time.time() - t0
    rate = (vol() - a) / took
    sc = t.screen()
    sc.cpu = (cpu() - c) / took
    t.quit(None, 0.5)
    shutil.rmtree(d, True)
    return rate, sc

rate, sc = idle_wakes({"DT_CURSOR_BLINK": "0"}, "dt_launch term")
check("an idle desktop with a terminal open sleeps, not redraws on a tick "
      "(%.1f wakes/s, %.0f%% of a core)" % (rate, sc.cpu * 100),
      rate < 1.0 and sc.cpu < 0.05, sc)
rate, sc = idle_wakes({"DT_CURSOR_BLINK": "1"}, "dt_launch term")
check("a blinking cursor asks for its own two frames a second, and no more "
      "(%.1f wakes/s)" % rate, 1.0 < rate < 4.0, sc)
# A pty whose program has exited reads as ready for ever; a window left
# showing the exit status must stop watching it, or the desktop spins. A
# spin never blocks, so it makes *no* voluntary wakes and would pass the
# checks above: CPU time is what catches it.
rate, sc = idle_wakes({"DT_CURSOR_BLINK": "1"},
                      "DT_OPENCMD=(false)\ndt_launch term")
check("a terminal whose program has exited leaves the desktop idle "
      "(%.0f%% of a core)" % (sc.cpu * 100),
      sc.cpu < 0.05 and sc.find("[exited 1") is not None, sc)

# A terminal that is not drawn -- minimised, or on another workspace --
# while its program keeps writing: its output must still be read, or the
# pty stays readable and the desktop spins on it.
CHATTY = ("DT_OPENCMD=(sh -c 'while :; do echo tick; sleep 0.2; done')\n"
          "dt_launch term")


# Each waits until the window has gone before the measurement starts: a
# fixed second after the click was a bet that the desktop had acted on it,
# and under a full gate it lost -- the terminal was still drawn, five
# frames a second, for part of the six measured, and read as 11% of a
# core where it measures 0.5% alone and under a spinner per core.
def gone(t):
    for _ in range(40):
        if t.screen().find("□ _ x") is None:
            return
        t.collect(0.25)


def minimise(t):
    sc = t.screen()
    b = sc.find("□ _ x")
    if b:
        t.send(press(b[0], b[1] + 2))
        t.send(release(b[0], b[1] + 2))
    gone(t)


def away(t):
    t.send(b"\x1b2")
    gone(t)


rate, sc = idle_wakes({"DT_CURSOR_BLINK": "0"}, CHATTY, minimise)
check("a minimised terminal still writing leaves the desktop idle "
      "(%.0f%% of a core)" % (sc.cpu * 100),
      sc.cpu < 0.05 and sc.find("tick") is None, sc)
rate, sc = idle_wakes({"DT_CURSOR_BLINK": "0"}, CHATTY, away)
check("so does one on another workspace (%.0f%% of a core)" % (sc.cpu * 100),
      sc.cpu < 0.05 and sc.find("tick") is None, sc)
rate, sc = idle_wakes({"DT_CURSOR_BLINK": "0"},
                      "DT_OPENCMD=(sh -c 'sleep 0.5; exit 3')\ndt_launch term",
                      away)
check("and one whose program ends while it is away (%.0f%% of a core)"
      % (sc.cpu * 100), sc.cpu < 0.05, sc)

# An address field with suggestions (dt_omnibox, Gitea #334): what is typed
# stays the app's, a callback answers the rows for it, up and down put a
# row's address in the field, escape puts back what was typed, enter is the
# app's, a press takes a row, and the top row completes the field after the
# cursor, selected. The fixture is a window whose app routes keys and
# presses through the widget, the shape the Browser's address bar will have.
OB = ('declare -gA OB\n'
      'fn ob_rows(int id, text) {\n'
      '    local out= l\n'
      '    local rows=$\'Example Site\\thttps://www.example.com/\\thistory\\n'
      'Example Docs\\thttps://docs.example.org/guide\\tbookmark\\n'
      'Zebra\\thttps://zebra.test/\\thistory\'\n'
      '    while IFS= read -r l; do\n'
      '        [[ ${l,,} == *"${text,,}"* ]] && out+="$l"$\'\\n\'\n'
      '    done <<< "$rows"\n'
      '    out+="Search the web for $text"$\'\\t\'"$text"$\'\\tsearch\'\n'
      '    ret "$out"\n'
      '}\n'
      'fn ob_draw(int id, int h, int w, int row, int col) {\n'
      '    dt_wclear "$id"\n'
      '    console put -p "w$id" 1 1 "went:${OB[$id]["went"]-}"\n'
      '    dt_omnidraw "$id" 2 2 30 "${OB[$id]["t"]-}" "${OB[$id]["c"]:-0}" 1 url\n'
      '    dt_omnilist "$id" "$h"\n'
      '}\n'
      'fn ob_key(int id, key) {\n'
      '    local r\n'
      '    case $key in\n'
      '    q | y) return 1 ;;\n'
      '    f2) dt_new "Other" 5 20 16 50; return 0 ;;\n'
      '    enter)\n'
      '        dt_omnikey "$id" ob_rows "${OB[$id]["t"]-}" "${OB[$id]["c"]:-0}" enter || true\n'
      '        OB[$id]["went"]=${OB[$id]["t"]-}\n'
      '        return 0 ;;\n'
      '    esac\n'
      '    r := dt_omnikey "$id" ob_rows "${OB[$id]["t"]-}" "${OB[$id]["c"]:-0}" "$key" || return 1\n'
      '    OB[$id]["t"]=${r% *}; OB[$id]["c"]=${r##* }\n'
      '}\n'
      'fn ob_click(int? id = "", int? r = "", int? c = "", btn = "") {\n'
      '    local a\n'
      '    a := dt_omnihit "$id" "$r" "$c" || return 0\n'
      '    OB[$id]["t"]=$a; OB[$id]["c"]=${#a}; OB[$id]["went"]=$a\n'
      '}\n'
      'dt_new "OB" 14 44 2 4 ob')
DOWN, F2 = b"\x1b[B", b"\x1bOQ"
sc, _ = run(OB, feed=[b"e", b"x", b"a"])
check("an address field offers the rows its callback answers, a bookmark "
      "starred and the search last",
      "Example Site  https://www." in sc.row(5) and
      "Example Docs" in sc.row(6) and "\u2731" in sc.row(6) and
      "Search the web for exa" in sc.row(7) and sc.find("Zebra") is None, sc)
check("and the top row completes what was typed, the rest selected",
      sc.row(4)[6:18] == "example.com/" and
      sc.style(4, 12)["bg"] != sc.style(4, 6)["bg"], sc.row(4))
sc, _ = run(OB, feed=[b"e", b"x", b"a", b"\x7f"])
check("a backspace takes the completion away and does not put it back",
      sc.row(4)[6:10] == "exa " and "Example Site" in sc.row(5), sc.row(4))
sc, _ = run(OB, feed=[b"e", b"x", b"a", DOWN])
check("down puts the first row's address in the field and lights the row",
      "https://www.example.com/" in sc.row(4) and
      sc.style(5, 8)["bg"] != sc.style(6, 8)["bg"], sc)
sc, _ = run(OB, feed=[b"e", b"x", b"a", DOWN, DOWN, b"\x1b", 0.3])
check("escape puts back what was typed and shuts the list",
      sc.row(4)[6:10] == "exa " and sc.find("Example Site") is None, sc)
sc, _ = run(OB, feed=[b"e", b"x", b"a", DOWN, b"\r"])
check("enter is the app's, with the highlighted row's address, and the list "
      "shuts", "went:https://www.example.com/" in sc.row(3) and
      sc.find("Example Docs") is None, sc)
sc, _ = run(OB, feed=[b"e", b"x", b"a", press(6, 12), release(6, 12)])
check("a press on a row takes that row",
      "went:https://docs.example.org/guide" in sc.row(3) and
      sc.find("Example Site") is None, sc)
sc, _ = run(OB, feed=[b"e", b"x", b"a", F2])
check("and the list shuts when its window loses the focus",
      sc.find("Example Site") is None and sc.find("Other") is not None, sc)

# --- right-click context menus ---------------------------------------------
#
# ctx has both _click and _context: right-click must reach _context, not
# _click, and choosing an item there must not also count as a click. plain
# has _click alone, to prove an app without _context still gets its right
# clicks the way mines always has.

CTX = ('declare -gA CTX_N\n'
       'ctx_draw() { console put -p "w$1" 1 2 "hits=${CTX_N[$1]:-0}"; }\n'
       'ctx_click() { CTX_N[$1]=$((${CTX_N[$1]:-0} + 1)); }\n'
       'ctx_context() { dt_menu "Act"; dt_item "Bump" b ctx_bump "$1"; }\n'
       'ctx_bump() { CTX_N[$1]=$((${CTX_N[$1]:-0} + 10)); }\n'
       'dt_new "Ctx" 8 30 6 10 ctx\n')

sc, _ = run(CTX, [press(9, 15, 2)])
check("a right-click on an app with _context opens it there, not at the bar",
      sc.find("Bump") == (9, 17) and sc.row(0).find("Act") == -1, sc)
check("and does not also count as a click",
      sc.find("hits=0") is not None, sc)

sc, _ = run(CTX, [press(9, 15, 2), press(9, 17)])
check("choosing its item runs the item's own command",
      sc.find("hits=10") is not None, sc)

# A menu taller or wider than its display (Gitea #538): Blit Keyboard's Add
# Layout list ran off the screen. One rule for every menu, dropdown and
# context menu: bounded to the display, scrolled with the highlight, the
# keys and the wheel, a scroll bar in its last column, and a row wider than
# the display cut with an ellipsis. 120 values and one 300 columns wide, on
# the suite's 24-row screen.
LPICK = scratch("menu-long-pick")
LONG = ('lng_draw() { :; }\n'
        'lng_context() { local i; dt_menu "Long"; '
        'for ((i = 1; i <= 120; i++)); do dt_item "Value $i" "" lng_pick "$i"; done; '
        'dt_item "%s" "" lng_pick wide; }\n'
        'lng_pick() { echo "$1" > %s; }\n'
        'dt_new "Lng" 8 30 6 10 lng\n' % ("W" * 300, LPICK))


def lrow(sc, label):
    """The screen row a menu row of that exact label is drawn on, or None."""
    for r in range(sc.rows):
        if re.search(r"(^|\s)%s\s" % re.escape(label), sc.row(r)):
            return r
    return None


sc, _ = run(LONG, [press(9, 15, 2)])
bar = [r for r in range(1, sc.rows) if "█" in sc.row(r)]
check("a menu taller than its display stays inside it, with a scroll bar",
      lrow(sc, "Value 1") is not None and lrow(sc, "Value 60") is None and
      lrow(sc, "Value 1") >= 1 and bar, sc)
sc, _ = run(LONG, [press(9, 15, 2)] + [b"\x1b[B"] * 30)
check("Down past the last row shown scrolls the menu with the highlight",
      lrow(sc, "Value 31") is not None and lrow(sc, "Value 1") is None, sc)
sc, _ = run(LONG, [press(9, 15, 2), b"\x1b[F"])
wide = [r for r in range(sc.rows) if "WWWW" in sc.row(r)]
check("End shows the last row, and a row wider than the display is cut "
      "inside it with an ellipsis",
      lrow(sc, "Value 120") is not None and wide and
      "\u2026" in sc.row(wide[0]) and sc.row(wide[0]).count("W") < 80, sc)
WHEEL3 = [press(9, 15, 2)] + [wheel(12, 18, up=False)] * 3
sc, _ = run(LONG, WHEEL3)
r15 = lrow(sc, "Value 15")
check("the wheel over a menu scrolls it",
      lrow(sc, "Value 1") is None and r15 is not None, sc)
if os.path.exists(LPICK):
    os.unlink(LPICK)
c15 = sc.row(r15).find("Value 15") if r15 is not None else 0
sc, _ = run(LONG, WHEEL3 + [press(r15 or 0, c15 + 2)])
picked = open(LPICK).read().strip() if os.path.exists(LPICK) else ""
check("and a click on a row after scrolling picks that row's value",
      picked == "15", (picked, sc))
# The window list is a menu of its own drawing, and follows the same rule:
# thirty windows on a 24-row screen fit, with a scroll bar, and End shows
# the last.
MANY = "".join('dt_new "Win %d" 5 20 2 2\n' % i for i in range(1, 31)) + "dt_mopen app\n"
sc, _ = run(MANY, [0.5])
check("the window list with more windows than rows stays inside the display, "
      "with a scroll bar",
      lrow(sc, "Win 1") is not None and lrow(sc, "Win 23") is None and
      [r for r in range(1, sc.rows) if "█" in sc.row(r)], sc)
sc, _ = run(MANY, [0.5, b"\x1b[F"])
check("and End scrolls it to the last window",
      lrow(sc, "Win 30") is not None and lrow(sc, "Win 1") is None, sc)
if os.path.exists(LPICK):
    os.unlink(LPICK)

sc, _ = run(CTX, [press(9, 15, 2), press(0, 40)])
check("clicking away from it closes it, same as any other menu",
      sc.find("Bump") is None, sc)

PLAIN = ('plain_draw() { console put -p "w$1" 1 2 "hits=${CTX_N[$1]}"; }\n'
         'plain_click() { CTX_N[$1]=$((${CTX_N[$1]:-0} + 1)); }\n'
         'dt_new "Plain" 8 30 6 10 plain\n')
sc, _ = run(PLAIN, [press(9, 15, 2)])
check("without _context, a right-click still reaches _click as it always did",
      sc.find("Bump") is None and sc.find("hits=1") is not None, sc)

sc, _ = run(ONE, [press(15, 40, 2)])
check("a right-click on the bare desktop opens its own menu at the pointer",
      sc.find("Arrange Icons") == (15, 42) and
      sc.find("Change Wallpaper") is not None, sc)

sc, _ = run(ONE, [press(6, 20, 2)])
check("a right-click on a title bar opens the Window menu's own items there",
      sc.find("Move") == (6, 22) and sc.find("Resize") is not None and
      sc.find("Close") is not None, sc)
# The session ends with q, which now ends move mode on its way to quitting,
# so whether the note was drawn is read from everything sent, not from the
# last frame.
sc, raw = run(ONE, [press(6, 20, 2), press(6, 22)])
check("choosing Move from it starts moving, the same as from the menu bar",
      b"moving" in raw, sc)

sc, _ = run(ONE, [press(0, 40, 2)])
check("a right-click on empty menu-bar space offers the quick launchers",
      sc.find("New Terminal") is not None and
      sc.find("Task Manager") is not None, sc)
check("but not Control Panel, reachable from the hibr menu instead",
      sc.find("Control Panel") is None, sc)

# And nothing else is drawn beside it. Every check above asks whether the
# context menu's own items are at the pointer, and none of them could see a
# second menu drawn next to it -- which is what a stale MB[i]["par"] did
# (Gitea #169): dt_menu starts an entry without clearing par, dt_sub is the
# only thing that sets it, and dt_menus reuses every index from 0 each
# frame. So an index that held a submenu keeps its par, and dt_drop -- which
# walks that chain to show a submenu's whole path -- draws last frame's
# menus too.
#
# The trigger is the table *shrinking*: focus moves from an app with more
# menus to one with fewer, so the context menu dt_ctxbuild appends at MB_N
# lands where a submenu was. Hence two apps here, the first with submenus
# and the second with none -- no existing fixture has a submenu in the bar
# at all, since its apps declare none and a test session loads no apps, so
# the hibr menu has no Applications either. That is why this survived.
SHRINK = (
    'big_draw() { console put -p "w$1" 1 2 "big"; }\n'
    'big_menus() { dt_menu "File"; dt_item One o :; dt_editmenu;\n'
    '  dt_menu "Alpha"; dt_sub "FolderA"; dt_item Ai i :; dt_end;'
    ' dt_item Ao u :;\n'
    '  dt_menu "Beta"; dt_sub "FolderB"; dt_item Bi i :; dt_end;'
    ' dt_item Bo u :;\n'
    '  dt_menu "Gamma"; dt_item Go g :; }\n'
    'small_draw() { console put -p "w$1" 1 2 "small"; }\n'
    'dt_new "Big" 6 24 4 4 big\n'
    'dt_new "Small" 6 24 14 4 small\n')

sc, _ = run(SHRINK, [press(4, 10), press(14, 10), press(20, 60, 2)])
check("a right-click after the menu table shrinks opens the desktop's menu",
      sc.find("Arrange Icons") is not None, sc)
check("and draws nothing else beside it",
      sc.find("Resize") is None and sc.find("Move to Workspace") is None and
      sc.find("Sticky") is None, sc)

# px and py go stale the same way, and are the other half of #169: dt_mdown
# gives a submenu the column to sit beside its parent in, dt_mclose does not
# take it away, and dt_menu_draw prefers it over MB_CX -- so a context menu
# inheriting one draws where that submenu was instead of at the pointer.
# dt_menu cannot clear them (an open submenu needs them to survive the
# rebuild), so dt_ctxbuild clears them for its own root. Opening FolderB is
# what gives that index a px; without the clear this right-click at (20, 60)
# draws its menu at row 1, beside where FolderB's submenu had been.
sc, _ = run(SHRINK, [press(4, 10)])
bc = sc.row(0).find("Beta")
fb = run(SHRINK, [press(4, 10), press(0, bc)])[0].find("FolderB") or (0, 0)
sc, _ = run(SHRINK, [press(4, 10), press(0, bc), press(fb[0], fb[1]),
                     press(22, 5), press(14, 10), press(20, 60, 2)])
ai = sc.find("Arrange Icons")
check("and opens at the pointer, not where a submenu held that index",
      ai is not None and ai[0] > 14 and ai[1] > 50, sc)

# And a bar menu inherits one just the same: a window with fewer menus puts its
# Window menu on the index a submenu of the last window held, and it drew there
# rather than under its title -- at row 3, column 41 on the owner's desktop,
# with every app whose menus reached that index.
STALE = (
    'big_draw() { console put -p "w$1" 1 2 "big"; }\n'
    'big_menus() { dt_menu "File"; dt_item One o :; dt_editmenu;\n'
    '  dt_menu "Beta"; dt_item Pad p :; dt_item Pod d :; dt_sub "FolderB"; dt_item Bi i :; dt_end; }\n'
    'small_draw() { console put -p "w$1" 1 2 "small"; }\n'
    'small_menus() { dt_menu "File"; dt_item One o :; dt_editmenu;\n'
    '  dt_menu "Shell"; dt_item Sh s :; }\n'
    'dt_new "Big" 6 24 4 4 big\n'
    'dt_new "Small" 6 24 14 4 small\n')
sc, _ = run(STALE, [press(4, 10)])
bc = sc.row(0).find("Beta")
fb = run(STALE, [press(4, 10), press(0, bc)])[0].find("FolderB")
sc, _ = run(STALE, [press(4, 10), press(0, bc), press(fb[0], fb[1]), press(22, 5), press(14, 10)])
wc = sc.row(0).find("Window")
sc, _ = run(STALE, [press(4, 10), press(0, bc), press(fb[0], fb[1]), press(22, 5), press(14, 10),
                    press(0, wc)])
mv = sc.find("Move")
check("a bar menu opens under its title, not where a submenu held that index",
      mv is not None and mv[0] == 1 and abs(mv[1] - wc) <= 3, (wc, mv, sc))

TWO = TWO_DEF

sc, _ = run(TWO)
check("two windows overlap, the newer one on top",
      sc.find("┤ Over ├") == (9, 22) and sc.g[9][20] == "┌", sc)
check("so the one below loses its right edge where they meet",
      sc.g[8][39] == "│" and sc.g[9][39] == "─", sc)
check("but keeps the edges the top one does not cover",
      sc.g[10][10] == "│" and sc.g[10][19] == " " and
      sc.g[10][20] == "│", sc)
check("both are listed in the application menu",
      run(TWO, [press(0, 70)])[0].find("Under") is not None, sc)

sc, _ = run(TWO, [press(6, 12)])
check("clicking the lower window raises it",
      sc.g[9][39] == "│" and sc.g[13][25] == "─", sc)
check("and the one that was on top is now clipped",
      sc.g[9][20] == " " and sc.g[9][40] == "─", sc)
check("the raised window is whole again", sc.find("┤ Under ├") == (6, 12) and
      sc.g[6][10] == "┌" and sc.g[13][39] == "◢", sc)

sc, _ = run(TWO, [b"\x1b\t"])
check("alt-tab raises the window at the bottom of the stack",
      sc.g[9][39] == "│" and sc.g[13][25] == "─", sc)
sc, _ = run(TWO, [b"\x1b\t", b"\x1b\t"])
check("and alt-tab again brings the other one back",
      sc.g[9][20] == "┌" and sc.g[9][39] == "─", sc)

sc, _ = run(TWO, [press(6, 12), press(6, 37), release(6, 37)])
check("closing the raised window leaves the other",
      sc.find("Under") is None and sc.find("┤ Over ├") == (9, 22), sc)

CLOSED = scratch("dt-closed.mark")
APP = ('counter_open()  { CN=0; }\n'
       'counter_draw()  { console put -p "w$1" 2 3 "count $CN"; }\n'
       'counter_key()   { [ "$2" = + ] && CN=$((CN+1)) && return 0; return 1; }\n'
       'counter_click() { CN=$(($2 * 100 + $3)); }\n'
       'counter_close() { echo "CLOSED" > ' + CLOSED + '; }\n'
       'dt_new "App" 8 30 6 10 counter\n')

sc, _ = run(APP)
check("an app draws inside its own window", sc.find("count 0") == (8, 13), sc)

sc, _ = run(APP, [b"\x1b[15~"])
check("a key the app refuses does not reach it", sc.find("count 0"), sc)

sc, _ = run(APP, [press(9, 16)])
check("a click reaches the app in the coordinates it draws in",
      sc.find("count 306") == (8, 13), sc)

# The mouse in pixels (Gitea #370). The desktop asks for pixels, and a
# terminal that said it reports them is asked for them: a click then
# arrives as a pixel, reaches the app at the cell that pixel is in, exactly
# as a cell report would, and the pixel is there beside it in DT_PX/DT_PY.
# A terminal that does not report them is never asked and gets no pixel.
PXA = ('pxa_open()  { PXA=start; }\n'
       'pxa_draw()  { console put -p "w$1" 2 3 "at $PXA"; }\n'
       'pxa_click() { PXA="$2 $3 ${DT_PX:-none},${DT_PY:-none}"; }\n'
       'dt_new "Px" 8 30 6 10 pxa\n')
sc, raw = run(PXA, [1.5, b"\x1b[<0;132;150M", b"\x1b[<0;132;150m"],
              cell=(8, 16), caps=["mpix"])
check("a desktop asks a terminal that reports pixels for them",
      b"\x1b[?1016h" in raw, raw[-300:])
check("and a click in pixels reaches the app at its cell, the pixel beside it",
      sc.find("at 3 6 131,149") == (8, 13), sc)
sc, raw = run(PXA, [1.5, press(9, 16), release(9, 16)], cell=(8, 16),
              caps=[])
check("one that does not is never asked, and its click has no pixel",
      b"\x1b[?1016h" not in raw and sc.find("at 3 6 none,none") == (8, 13),
      sc)
# dt_cellpx says where in the clicked cell the pointer was, in the caller's
# own cell size: pixel 131,149 is 3 across and 5 down in the cell at 3 6
# of a window at 6 10, with 8 by 16 cells -- and 375 and 312 thousandths.
# With no pixel it is the middle, as a click was before (Gitea #370).
PXB = ('pxb_open()  { PXB=start; }\n'
       'pxb_draw()  { console put -p "w$1" 2 3 "in $PXB"; }\n'
       'pxb_click() { local a b; a := dt_cellpx "$1" "$2" "$3" 8 16\n'
       '  b := dt_cellpx "$1" "$2" "$3" 1000 1000; PXB="$a / $b"; }\n'
       'dt_new "Px" 8 30 6 10 pxb\n')
sc, _ = run(PXB, [1.5, b"\x1b[<0;132;150M", b"\x1b[<0;132;150m"],
            cell=(8, 16), caps=["mpix"])
check("dt_cellpx places a pixel click inside its cell, in the caller's measure",
      sc.find("in 3 5 / 375 312") == (8, 13), sc)
sc, _ = run(PXB, [1.5, press(9, 16), release(9, 16)], cell=(8, 16), caps=[])
check("and gives the middle of the cell when there is no pixel",
      sc.find("in 4 8 / 500 500") == (8, 13), sc)
# A slider set by a pixel can land between two cells' values (Gitea #370):
# an 11-column track for 0 to 100 at pane column 3, clicked an eighth of
# the way into its eighth cell (screen column 20, pixels 160 to 167), is 66.
# In cells it is 70, as it always was.
PXS = ('pxs_draw() { dt_wclear "$1"; dt_slider "$1" 2 3 11 "${PXS:-0}" 0 100 s\n'
       '  console put -p "w$1" 4 3 "set ${PXS:-none}"; }\n'
       'pxs_click() { local o; o := dt_cellpx "$1" "$2" "$3" 1000 1000\n'
       '  PXS := dt_slidepos "$3" 3 11 0 100 "${o%% *}"; }\n'
       'dt_new "Px" 8 30 6 10 pxs\n')
sc, _ = run(PXS, [1.5, b"\x1b[<0;162;137M", b"\x1b[<0;162;137m"],
            cell=(8, 16), caps=["mpix"])
check("a slider set by a pixel lands between two cells' values",
      sc.find("set 66") is not None, sc)
sc, _ = run(PXS, [1.5, press(8, 20), release(8, 20)], cell=(8, 16), caps=[])
check("and set by a cell lands on that cell's", sc.find("set 70") is not None,
      sc)

try:
    os.unlink(CLOSED)
except OSError:
    pass
sc, _ = run(APP, [press(6, 37), release(6, 37)])
check("closing an app's window closes the app",
      sc.find("count") is None and os.path.exists(CLOSED), sc)

sc, _ = run(APP, [b"+", b"+"])
check("a key the app wants reaches it", sc.find("count 2") == (8, 13), sc)

QUIET = ('quiet_draw() { console put -p "w$1" 1 2 "no keys here"; }\n'
         'dt_new "Quiet" 6 24 4 6 quiet\n')


# What the desktop said last: how many bytes of input it had read, and how
# many frames it had drawn. Kept with a failure that is about a key, so the
# next one says whether the key was read and not acted on, or never read --
# this check and the menu walk below failed now and then in gates for that
# reason and none other could be told (Gitea #82, #183). A resize that
# settles while two keys arrive keeps only the second; that is one way.
def lastidle(raw):
    m = screen.IDLE.findall(raw)
    return [(int(a), int(b or 0)) for a, b in m[-3:]]


sc, raw = run(QUIET)
check("an app with no key handler cannot swallow one",
      sc.quit and b"\x1b[?1049l" in raw and
      sc.find("no keys here") == (5, 8), ("read, frames", lastidle(raw), sc))

# --- the menu bar ---------------------------------------------------------

MENUS = ('noted_draw() { console put -p "w$1" 1 2 "count $NC"; }\n'
         'noted_open() { NC=0; }\n'
         'noted_bump() { NC=$((NC + 1)); }\n'
         'noted_menus() {\n'
         '  dt_menu "Count"\n'
         '  dt_item "Bump" b noted_bump\n'
         '  dt_sep\n'
         '  dt_item "Reset" r noted_open\n'
         '  dt_item "Close" w dt_close_focused\n'
         '  dt_menu "More"\n'
         '  dt_item "Bump Twice" t noted_twice\n'
         '  dt_sub "Set To"\n'
         '  dt_mark "One" o 0 noted_set 1\n'
         '  dt_mark "Two" x 1 noted_set 2\n'
         '  dt_end\n'
         '  dt_dim "Not Now"\n'
         '}\n'
         'noted_set() { NC=$1; }\n'
         'noted_twice() { noted_bump; noted_bump; }\n'
         'dt_app noted "Noted" 6 24\n'
         'dt_new "Noted" 8 30 6 10 noted\n')

sc, _ = run(MENUS)
check("an app's own menus are on the bar when it has focus",
      sc.find("Count") == (0, 5) and sc.find("More") is not None, sc)
check("and the application menu names it",
      sc.find("Noted ▾") is not None, sc)

sc, raw = run(MENUS, [press(0, 6)])
check("clicking a title drops the menu under it",
      sc.find("Bump") == (1, 6) and sc.find("Reset") == (3, 6), sc)
check("a separator is drawn between the groups", sc.at(2, 5) == "─", sc)
check("and a blank row closes it, not a line -- Close is the last item",
      sc.find("Close") == (4, 6) and sc.at(5, 6) == " ", sc)
# #55: an accelerator that is a real letter of the label is underlined
# in place, not repeated after it -- Bump and Reset are both picked by
# their own first letter, so column 16 (the old trailing column) is
# blank for them now, and the underline SGR (4) brackets that letter
# in the raw stream instead. Close's own accelerator, w, is not a
# letter anywhere in "Close" -- an author's own pick, not a spelled-out
# one -- so it still falls back to showing up there, same as always.
check("the old trailing column is blank for an on-label accelerator",
      sc.at(1, 16) == " " and sc.at(3, 16) == " ", sc)
check("but still shows an off-label one, Close's own w",
      sc.at(4, 16) == "w", sc)
check("and the on-label accelerator is underlined in the label itself",
      re.search(rb"\x1b\[[0-9;]*\b4\b[0-9;]*mB", raw) is not None and
      re.search(rb"\x1b\[[0-9;]*\b4\b[0-9;]*mR", raw) is not None, raw)

sc, _ = run(MENUS, [press(0, 6), press(0, 6)])
check("clicking it again puts it away", sc.find("Bump") is None, sc)

sc, _ = run(MENUS, [press(0, 6), press(5, 8), release(5, 8)])
check("a click on its blank last row leaves it open",
      sc.find("Bump") is not None, sc)
# Control Panel > Menu Bar: a blank row above the first item, and the one
# below the last taken away.
sc, _ = run(MENUS, [press(0, 6), press(1, 8), release(1, 8)], pre="DT_MENUTOP=1")
check("with Space Above Menu Items on, a blank row is above the first, and a "
      "click on it leaves the menu open", sc.find("Bump") == (2, 6) and
      sc.at(1, 6) == " " and sc.p[1][6] == sc.p[6][6], sc)
sc, _ = run(MENUS, [press(0, 6), press(2, 8), release(2, 8)], pre="DT_MENUTOP=1")
check("and its items answer where they are drawn", sc.find("Bump") is None and
      sc.find("count 1") is not None, sc)
with_, _ = run(MENUS, [press(0, 6)], pre="DT_MSHADOW=0")
sc, _ = run(MENUS, [press(0, 6)], pre="DT_MENUBOT=0\nDT_MSHADOW=0")
check("with Space Below Menu Items off, the menu ends at its last item",
      sc.find("Close") == (4, 6) and with_.p[5][6] == with_.p[4][6] and
      sc.p[5][6] != with_.p[5][6], (sc, with_.p[5][6], sc.p[5][6]))
sc, _ = run(MENUS, [press(0, 6), press(15, 60)])
check("clicking away from an open menu shuts it",
      sc.find("Bump") is None, sc)

sc, _ = run(MENUS, [press(0, 45)])
check("a click on empty bar space, nothing open, opens nothing",
      sc.find("Bump") is None and sc.find("Move") is None and
      sc.at(2, 45) == "·" and sc.row(0).startswith("  ✎  Count  More"), sc)

sc, _ = run(MENUS, [press(0, 6), b"b"])
check("a letter picks the item beside it", sc.find("count 1") is not None
      and sc.find("Bump") is None, sc)

sc, _ = run(MENUS, [press(0, 6), b"\r"])
check("enter takes the highlighted one", sc.find("count 1") is not None, sc)

sc, _ = run(MENUS, [press(0, 6), b"\x1b[B", b"\r"])
check("down steps over the separator to the next real item",
      sc.find("count 0") is not None and sc.find("Reset") is None, sc)

sc, _ = run(MENUS, [press(0, 9), b"\x1b"])
check("escape shuts the menu and does nothing else",
      sc.find("Bump") is None and sc.find("count 0") is not None, sc)

sc, _ = run(MENUS, [b"\x1b[21~"])
check("f10 opens the bar at the hibr menu",
      sc.find("Screen Saver") is not None, sc)
sc, _ = run(MENUS, [b"\x1b"])
check("and so does escape", sc.find("Screen Saver") is not None, sc)

sc, _ = run(MENUS, [b"\x1b[21~"])
check("an ordinary registered app is listed", sc.find("Noted") is not None, sc)

HIDDEN = MENUS + 'dt_app hushed "Hushed" 6 24 "" "" "" hidden\n'
sc, _ = run(HIDDEN, [b"\x1b[21~"])
check("one registered hidden is not, though it is still a real app",
      sc.find("Hushed") is None, sc)

# Rename and Get Info register themselves only so dt_win/dt_btn treat
# their windows as fixed -- they open on a specific file's own entry,
# never generically, and used to leak onto this menu regardless, since
# dt_appmenu only ever excluded "about" by a hardcoded name and nothing
# excluded them. Loading the real apps proves the hidden flag actually
# reaches them, not just a synthetic one built for the check above.
# The bundled apps, both roots: applications under Applications, and the
# desktop's own on the hibr menu itself. Most fixtures want both, which is
# what "the apps that come with hibr" means; the three checks about the
# split itself name one root on purpose.
SYSAPPSRC = 'DT_SYSDIRS+=("%s")\ndt_sysapps\n' % tree("programs/desktop/system")
REALAPPS = ('DT_APPDIRS+=("%s")\ndt_apps\n' % tree("programs/desktop/apps")
            + SYSAPPSRC)
sc, _ = run(REALAPPS, [b"\x1b[21~"])
check("Rename and Get Info do not leak onto the real hibr menu",
      sc.find("Rename") is None and sc.find("Get Info") is None, sc)
# Task Manager is a system app and so on the hibr menu itself; Applications
# is the one row that stands for every application.
check("but the apps that belong there still do",
      sc.find("Applications") is not None and
      sc.find("Task Manager") is not None, sc)

# A dropdown is a rectangle, which is a thing only the pens can say: a dimmed
# row changes the foreground and keeps the background, so the glyphs of a row
# that was padded a column short look exactly like one that was not. Measured
# on each row's run of menu-background cells -- every row must end at the same
# column. dt_dim passes an empty key and the no-underline branch interpolated
# it into a three-column field as " $k ", which is two columns when the key is
# empty, so every dimmed item in every menu was a column short (Gitea #128).
MBG = re.compile(r"48;2;\d+;\d+;\d+")


def menuedges(sc, anchor):
    """The rightmost menu-background cell of each row of the open menu."""
    def bg(p):
        m = MBG.search(p or "")
        return m.group(0) if m else ""
    a = None
    for r in range(1, ROWS):
        if anchor in sc.row(r):
            a = r
            break
    if a is None:
        return []
    face = bg(sc.p[a][sc.row(a).index(anchor)])
    out = []
    for r in range(1, ROWS):
        cells = [c for c in range(COLS) if bg(sc.p[r][c]) == face]
        if len(cells) >= 6:
            out.append((r, max(cells)))
    return out


sc, _ = run('dt_new "Win" 8 30 6 10', feed=[b"\x1b[21~"] + [b"\x1b[C"] * 3)
EDGES = menuedges(sc, "Resize")
check("an open menu is a rectangle: every row ends at the same column",
      len(EDGES) > 6 and len({e for _, e in EDGES}) == 1, EDGES)

sc, _ = run(MENUS, [b"\x1b[21~", b"\x1b[C"])
check("right walks to the next menu along",
      sc.find("Bump") is not None and sc.find("Screen Saver") is None, sc)
sc, raw = run(MENUS, [b"\x1b[21~", b"\x1b[C", b"\x1b[C"])
check("and on to the one after that", sc.find("Bump Twice") is not None,
      ("read, frames", lastidle(raw), sc))
sc, _ = run(MENUS, [b"\x1b[21~", b"\x1b[D"])
check("left from the first wraps round to the application menu",
      sc.find("Noted") is not None and sc.find("Screen Saver") is None, sc)

sc, _ = run(MENUS, [b"\x1b[21~", b"\x1b[C", b"\x1b[C", b"t"])
check("an item in the second menu runs too",
      sc.find("count 2") is not None, sc)

sc, _ = run(MENUS, [press(0, 2), b"n"])
check("the hibr menu opens a registered app",
      sc.find("┤ Noted ├") is not None and
      sc.find("count 0") is not None, sc)

sc, raw = run(MENUS, [press(0, 2), b"q"])
check("and quit from the hibr menu ends the session",
      sc.quit and b"\x1b[?1049l" in raw, sc)

# A note lasts only until the next key, and the quit sequence's own q is a
# key -- checked before it, rather than through run()'s own qy teardown.
path = scratch("desktop-about.hibr")
open(path, "w").write(fixture("%s. %s\n%s\ndt_open\n%s\ndt_run\ndt_close\n"
                      % (load(MOD), WM, "", MENUS)))
t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.6)
t.keys([press(0, 2), b"a"])
sc = t.screen()
check("about says what this is",
      sc.find("a desktop written in the shell") is not None, sc)
t.quit(b"qy", 1.2)
os.unlink(path)

sc, _ = run(MENUS, [press(6, 37), release(6, 37)])
check("with no window left the desktop's own menus show",
      sc.find("Desktop") is not None and sc.find("Count") is None, sc)

# --- resizing -------------------------------------------------------------

sc, _ = run(ONE, [press(13, 39), drag(17, 51), release(17, 51)])
check("dragging the grow box makes the window bigger",
      sc.at(6, 10) == "┌" and sc.at(17, 51) == "◢", sc)
check("and the title bar's buttons move out with the edge",
      sc.at(6, 49) == "x", sc)

sc, _ = run(ONE, [press(13, 39), drag(9, 25), release(9, 25)])
check("and smaller", sc.at(9, 25) == "◢" and sc.at(6, 10) == "┌", sc)

sc, _ = run(ONE, [press(13, 39), drag(6, 10), release(6, 10)])
check("but never smaller than the title bar's buttons need",
      sc.at(9, 25) == "◢" and sc.at(6, 23) == "x" and
      sc.at(6, 10) == "┌", sc)

sc, _ = run(ONE, [press(13, 39), drag(30, 120), release(30, 120)])
check("nor past the edge of the screen", sc.at(23, 79) == "◢", sc)

# Any of the other three corners resizes too, the opposite one anchored --
# captured once at the press, since the window's own row/col start
# changing the moment a top or left edge does.
sc, _ = run(ONE, [press(6, 10), drag(4, 8), release(4, 8)])
check("the top-left corner resizes too, growing up and to the left",
      sc.at(4, 8) == "┌" and sc.at(13, 39) == "◢", sc)

sc, _ = run(ONE, [press(6, 39), drag(4, 45), release(4, 45)])
check("so does the top-right, growing up and to the right",
      sc.at(4, 45) == "┐" and sc.at(13, 10) == "└", sc)

sc, _ = run(ONE, [press(13, 10), drag(15, 6), release(15, 6)])
check("and the bottom-left, growing down and to the left",
      sc.at(15, 6) == "└" and sc.at(6, 39) == "┐", sc)

sc, _ = run(ONE, [press(6, 10), drag(12, 30), release(12, 30)])
check("dragging the top-left past the minimum size stops there, "
      "the opposite corner still anchored",
      sc.at(13, 39) == "◢" and sc.at(10, 24) == "┌", sc)

FIXED_TL = ('dt_app fxc "Fixed" 6 20 once "◆" fixed\n'
            'dt_new "Fixed" 6 20 6 10 fxc\n')
sc, _ = run(FIXED_TL, [press(6, 10), drag(4, 8), release(4, 8)])
check("a fixed window's top-left corner moves it instead -- no drag can "
      "resize it, from any corner",
      sc.find("┤ Fixed ├") == (4, 10), sc)

# A plain side, not just a corner, resizes too -- one dimension only, the
# opposite edge anchored. There is no top edge of its own: row wr is the
# title bar over its whole width, so the two top corners stay the only
# way to resize from above a window.
sc, _ = run(ONE, [press(9, 39), drag(9, 50), release(9, 50)])
check("the right edge resizes width alone, the left edge and height "
      "anchored",
      sc.at(6, 50) == "┐" and sc.at(6, 10) == "┌" and
      sc.at(13, 10) == "└", sc)

sc, _ = run(ONE, [press(9, 10), drag(9, 2), release(9, 2)])
check("the left edge resizes width from that side instead, the right "
      "edge anchored",
      sc.at(9, 2) == "│" and sc.at(6, 39) == "┐" and
      sc.at(13, 39) == "◢", sc)

sc, _ = run(ONE, [press(13, 20), drag(18, 20), release(18, 20)])
check("the bottom edge resizes height alone, the top and width anchored",
      sc.at(18, 10) == "└" and sc.at(6, 10) == "┌" and
      sc.at(6, 39) == "┐", sc)

sc, _ = run(ONE, [press(9, 39), drag(9, 50), release(9, 50)],
            env={"DT_EDGERESIZE": "0"})
check("DT_EDGERESIZE=0 turns edge resizing off, corners still work",
      sc.at(6, 39) == "┐", sc)

sc, _ = run(FIXED_TL, [press(8, 29), drag(8, 40), release(8, 40)])
check("a fixed window's edges do not resize it either",
      sc.g[6][10] == "┌" and sc.g[6][29] == "┐", sc)

# A window that closes while it is being dragged -- a program's splash
# going as it was moved -- is let go of (Gitea #552). The drag held its
# number, every report after moved a record that had gone, writing a
# column back into it, and that record was drawn as a window with no size
# every frame, through restarts: 31,000 errors in an owner's log. The
# fixture closes the window from a ticker the moment a drag holds it, then
# goes on dragging; what is left is read from the desktop itself.
gx = scratch("desktop-ghost")
GHOST = ('GX := dt_new "Gone" 8 30 6 10\n'
         'tk_gone() { [ -n "$DT_DRAG" ] && [ -n "${DT[$GX]["h"]-}" ] && dt_del "$GX"; return 0; }\n'
         'dt_ticker tk_gone\n'
         'tk_gx() { local p; p := console pane list; printf "%%s|%%s|%%s\\n" "$GX" "${!DT[*]}" "$p" > %s; return 0; }\n'
         'dt_ticker tk_gx\n' % gx)
# Both ways of dragging: a solid drag moves the window itself, which is
# what wrote the column back; an outline drag only asked where it would go.
gls = []
for mode in ("solid", "outline"):
    sc, raw = run(GHOST, [press(6, 20), 0.3, drag(8, 24), 0.2, drag(10, 28), 0.2,
                          drag(12, 32), 0.2, release(12, 32), 0.4, b"x", 0.3],
                  env={"DT_MOVEMODE": mode})
    gl = open(gx).read().strip().split("|") if os.path.exists(gx) else ["", "", ""]
    gls.append((mode, gl, sc.find("┌")))
check("a window closed mid-drag is let go of: no record, no pane, nothing drawn",
      all(len(gl) == 3 and gl[0] != "" and gl[0] not in gl[1].split()
          and "w" + gl[0] not in gl[2].split() and at is None for _, gl, at in gls), gls)
os.unlink(gx) if os.path.exists(gx) else None
# And a record with no size that does turn up -- however it was written --
# is taken away with its pane at the next frame, said once in the log,
# rather than drawn from nothing every frame.
gx = scratch("desktop-ghost2")
path = scratch("desktop-ghost2.hibr")
open(path, "w").write(fixture("%s. %s\ndt_open\nDT[77][\"col\"]=5\nconsole pane w77 2 2 4 10\n"
                      "tk_gx() { local p; p := console pane list; printf \"%%s|%%s\\n\" \"${!DT[*]}\" \"$p\" > %s; return 0; }\n"
                      "dt_ticker tk_gx\ndt_run\ndt_close\n" % (load(MOD), WM, gx)))
t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.5)
t.keys([b"x", 0.3, b"x", 0.3])
t.quit(b"qy", 1.2)
gl = open(gx).read().strip().split("|") if os.path.exists(gx) else ["77", "w77"]
log = open(t.log).read() if os.path.exists(t.log) else ""
check("a record with no size and its pane are taken away, and the log says so once",
      "77" not in gl[0].split() and "w77" not in gl[1].split()
      and log.count("window 77:") == 1, (gl, log[-600:]))
os.unlink(gx) if os.path.exists(gx) else None
os.unlink(path)

# --- the window menu, and items that cannot be chosen ---------------------

# Where Window sits on the bar: after the app's two menus and Edit when the
# app has focus, after the Finder's four when nothing does.
#   "  ✎  Count  More  Edit  Window"      "  ✎  File  Edit  View  Special  Window"
WIN, WIN0 = 23, 32

sc, _ = run(MENUS, [press(0, WIN)])
check("a window menu is there even for an app with its own menus",
      sc.find("Move") is not None and sc.find("Cycle") is not None, sc)

sc, _ = run(MENUS, [press(6, 37), release(6, 37), press(0, WIN0)])
check("with nothing focused its items lose their letters",
      sc.find("Move") is not None and sc.at(1, 37) != "m", sc)

sc, _ = run(MENUS, [press(6, 37), release(6, 37), press(0, WIN0), b"m"])
check("and a dimmed letter does nothing", sc.find("Move") is not None, sc)

# --- submenus -------------------------------------------------------------

sc, _ = run(MENUS, [press(0, 12)])
check("an item with a submenu shows an arrow, not a letter",
      sc.find("Set To") is not None and sc.at(2, 27) == "▸", sc)

sc, _ = run(MENUS, [press(0, 12), b"\x1b[B", b"\x1b[C"])
check("right opens it beside its parent",
      sc.find("One") is not None and sc.find("Two") is not None and
      sc.find("Bump Twice") is not None, sc)
check("and the current choice carries a tick",
      sc.find("✓ Two") is not None and sc.find("✓ One") is None, sc)

sc, _ = run(MENUS, [press(0, 12), b"\x1b[B", b"\x1b[C", b"\x1b[D"])
check("left comes back out, leaving the parent open",
      sc.find("One") is None and sc.find("Bump Twice") is not None, sc)

sc, _ = run(MENUS, [press(0, 12), b"\x1b[B", b"\x1b[C", b"o"])
check("an item inside a submenu runs",
      sc.find("count 1") is not None and sc.find("One") is None, sc)

sc, _ = run(MENUS, [press(0, 12), b"\x1b[B", b"\x1b[B", b"\r"])
check("a dimmed item is stepped over, so down twice wraps past it",
      sc.find("count 2") is not None, sc)

# A click on the menu behind a submenu acts on the row it landed on, where it
# used to close everything (Gitea #481), and one on neither still closes them.
sc, _ = run(MENUS, [press(0, 12), b"\x1b[B", b"\x1b[C",
                    lambda s: press(*s.find("Bump Twice"))])
check("a click on the menu behind a submenu runs that row",
      sc.find("count 2") is not None and sc.find("One") is None, sc)
sc, _ = run(MENUS, [press(0, 12), b"\x1b[B", b"\x1b[C",
                    lambda s: b"\x1b[<35;%d;%dM" % (s.find("Bump Twice")[1] + 2, s.find("Bump Twice")[0] + 1)],
            env={"DT_HOVER": "on"})
bt = sc.find("Bump Twice")
check("and the row of that menu under the pointer lights, with the submenu still open",
      bt is not None and sc.style(bt[0], bt[1]).get("bg") == "#2d3748" and
      sc.find("One") is not None, sc)
sc, _ = run(MENUS, [press(0, 12), b"\x1b[B", b"\x1b[C", press(14, 60)])
check("and a click on neither closes them all, running nothing",
      sc.find("Bump Twice") is None and sc.find("One") is None and
      sc.find("count 2") is None, sc)

# --- moving and resizing from the keyboard --------------------------------

sc, raw = run(MENUS, [press(0, WIN), b"m"])
check("move says what it is doing", b"moving" in raw, sc)

sc, _ = run(MENUS, [press(0, WIN), b"m", b"\x1b[A", b"\x1b[A",
                    b"\x1b[D", b"\r"])
check("the arrows move the window while it is held",
      sc.find("┤ Noted ├") == (4, 11) and sc.find("moving") is None, sc)

sc, _ = run(MENUS, [press(0, WIN), b"r", b"\x1b[C", b"\x1b[C", b"\r"])
check("and resize it in the other mode",
      sc.at(6, 10) == "┌" and sc.at(13, 41) == "◢", sc)

sc, _ = run(MENUS, [press(0, WIN), b"m", b"\x1b[A", b"\x1b"])
check("escape ends the mode, keeping what it did",
      sc.find("┤ Noted ├") == (5, 12) and sc.find("moving") is None, sc)

# Any other key ends the mode and goes where it would have, so a mode nobody
# noticed does not swallow what is typed; the arrows after it are ordinary
# again and the window stays put.
sc, _ = run(MENUS, [press(0, WIN), b"m", b"\x1b[A", b"z", b"\x1b[A",
                    b"\x1b[A"])
check("a key the mode has no use for ends it, and the arrows are free again",
      sc.find("┤ Noted ├") == (5, 12), sc)
sc, _ = run(MENUS, [press(0, WIN), b"m", press(20, 70), b"\x1b[A", b"\x1b[A"])
check("and so does a click anywhere",
      sc.find("┤ Noted ├") == (6, 12), sc)

# --- where a new window goes ------------------------------------------------
#
# A launched window goes to the first spot on the display that overlaps
# nothing -- scanning from the top left, below the bar, room left for each
# window's shadow -- and where there is none, to the spot of least overlap.
ACC = tree("programs/desktop/apps/Accessories")
PLACEAPPS = ("dt_regload %s/calc.hibr\ndt_regload %s/clock.hibr\ndt_regload %s/imgview.hibr\n"
             "dt_regload %s/puzzle.hibr\nDT_ICONS=0" % (ACC, ACC, ACC, ACC))
sc, _ = run("dt_launch calc\ndt_launch clock\ndt_launch imgview", pre=PLACEAPPS)
check("two launched windows land side by side, and a third covers least",
      sc.find("┤ Calculator ├") == (2, 2) and sc.find("┤ Clock ├") == (2, 28)
      and sc.find("┤ Image Viewer ├") == (8, 42), sc)
check("and they open a row down, clear of the shadow the menu bar casts",
      sc.find("┤ Calculator ├")[0] == 2, sc)
sc, _ = run("dt_launch calc", pre=PLACEAPPS + "\nDT_BARSHADOW=0")
check("with the bar casting none, a window opens right under it",
      sc.find("┤ Calculator ├") == (1, 2), sc)
# A session that sources an app's file has it read, the one way every
# installable comes in (ADR 0050; the owner, 2026-11-26): registered by
# reading, run in a process of its own -- nothing of it defined in the
# desktop -- and worked through its window as a person works it.
SRCMARK = scratch("sourced-calc")
for how in (".", "source"):
    sc, _ = run("dt_launch calc", [b"6", b"*", b"7", b"="],
                pre='%s %s/calc.hibr\ncommand -v calc_key > /dev/null && echo ran > %s || echo read > %s'
                % (how, ACC, SRCMARK, SRCMARK))
    mark = open(SRCMARK).read().strip() if os.path.exists(SRCMARK) else None
    check("an app's file a session sources with `%s` is read, not run in the desktop, "
          "and its window works: 6*7 makes 42" % how,
          mark == "read" and sc.find("┤ Calculator ├") is not None and sc.find("42") is not None,
          (mark, sc))
sc, _ = run(ONE, [press(6, 20), drag(1, 20), release(1, 20)])
check("and a person can still put a window there",
      sc.find("┤ Hello ├")[0] == 1, sc)
sc, _ = run("dt_launch calc\ndt_launch clock\ndt_launch imgview\n"
            "dt_launch puzzle", pre=PLACEAPPS)
p4 = sc.find("┤ Puzzle ├")
check("a fourth with no free spot left still opens whole, where it covers "
      "least", p4 is not None and p4[0] + 12 <= 23, sc)
sc, _ = run("dt_launch clock", pre=PLACEAPPS + "\nDT_PLACE=center")
check("Placement center puts it in the middle of the display",
      sc.find("┤ Clock ├") == (9, 29), sc)
sc, _ = run("dt_launch clock\ndt_launch clock", pre=PLACEAPPS)
check("and a once-app launched again is brought forward, not placed twice",
      len([r for r in range(24) if "┤ Clock ├" in sc.row(r)]) == 1, sc)
TERMLOAD = ("mod load %s\nmod load %s\ndt_regload %s/term.hibr\nDT_ICONS=0"
            % (tree("build/mods/pty.so"), tree("build/mods/term.so"),
               tree("programs/desktop/apps")))


# The size a terminal wants is its own process's to say (term_size, a push:
# ADR 0050), once that process draws the window: the window is at its
# registered size until then, so what is waited for is the corner.
def termsized(pre, corner):
    path = scratch("desktop-termsize.hibr")
    open(path, "w").write(fixture("%s. %s\n%s\ndt_open\ndt_launch term\ndt_run\ndt_close\n"
                                  % (load(MOD), WM, pre)))
    t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.5)
    sc = t.until(lambda s: s.at(*corner) == "◢", 80)
    t.quit(b"qy", 1.0)
    os.unlink(path)
    return sc


sc = termsized(TERMLOAD, (23, 79))
check("a terminal opens at 24 by 80 by default, shrunk to fit a smaller "
      "screen", sc.at(2, 0) == "┌" and sc.at(23, 79) == "◢", sc)
sc = termsized(TERMLOAD + "\nDT_TERMROWS=10\nDT_TERMCOLS=40\nDT_TERMBAR=0", (13, 41))
check("and at the size the Terminal pane sets, which fits",
      sc.at(2, 0) == "┌" and sc.at(13, 41) == "◢", sc)

# --- snapping ----------------------------------------------------------------
#
# alt and an arrow puts the focused window on that half of the display, below
# the bar; the same again puts it back. ONE is 8 by 30 at row 6, column 10.
# All four directions are on alt since 0.99.90, where left and right were on
# ctrl-alt from 0.99.26 -- which left the four split across two modifiers, with
# no rule to explain which was which. ctrl-alt and an arrow is the workspaces'.
AL, AR, AU, AD = b"\x1b[1;3D", b"\x1b[1;3C", b"\x1b[1;3A", b"\x1b[1;3B"
sc, _ = run(ONE, [AL])
check("alt-left snaps the window to the left half",
      sc.at(1, 0) == "┌" and sc.at(23, 39) == "◢", sc)
sc, _ = run(ONE, [AR])
check("alt-right to the right half",
      sc.at(1, 40) == "┌" and sc.at(23, 79) == "◢", sc)
# Since 0.99.265 alt-up and alt-down are Zoom and Minimise, the owner's
# choice, and Snap Top and Bottom are on ctrl-alt-up and ctrl-alt-down.
CU, CD = b"\x1b[1;7A", b"\x1b[1;7B"
sc, _ = run(ONE, [CU])
check("ctrl-alt-up to the top half",
      sc.at(1, 0) == "┌" and sc.at(11, 79) == "◢", sc)
sc, _ = run(ONE, [CD])
check("ctrl-alt-down to the bottom half",
      sc.at(12, 0) == "┌" and sc.at(23, 79) == "◢", sc)
sc, _ = run(ONE, [AU])
check("alt-up zooms the window to fill the display below the bar",
      sc.at(1, 0) == "┌" and sc.at(23, 79) == "◢", sc)
sc, _ = run(ONE, [AU, AU])
check("and alt-up again puts it back", sc.find("┤ Hello ├") == (6, 12), sc)
sc, _ = run(ONE, [AD])
check("alt-down minimises it", sc.find("┤ Hello ├") is None, sc)
# Control Panel > Appearance > Bold Menu Titles: an app's own titles on the
# bar in bold, and nothing else on it changed -- the hibr menu is bold
# either way, the clock never.
sc, _ = run(ONE)
fp = sc.find("File")
plain = sc.style(0, fp[1])["bold"] if fp else None
sc, _ = run(ONE, pre="DT_MENUBOLD=1")
fb = sc.find("File")
cl = sc.row(0).find(":")
check("Bold Menu Titles puts the bar's menu titles in bold, and only them",
      plain is False and fb is not None and sc.style(0, fb[1])["bold"] and
      sc.style(0, sc.find("Window")[1])["bold"] and cl > 0 and
      not sc.style(0, cl - 1)["bold"], (plain, sc.row(0)))
sc, _ = run(ONE, [AL, AL])
check("and the same snap again puts it back where it was",
      sc.find("┤ Hello ├") == (6, 12) and sc.at(13, 39) == "◢", sc)
sc, _ = run(ONE, [AL, AR, AR])
check("back where it was before the first snap, not the one before",
      sc.find("┤ Hello ├") == (6, 12), sc)
sc, raw = run(FIXED, [AL])
check("a fixed window keeps its size", sc.find("┤ Fixed ├") is not None and
      b"keeps its size" in raw, sc)

# The desktop draws with the theme's colour roles, not with midnight's
# values written into the code: a close button is the theme's "bad".
sc, _ = run(ONE, pre='DT_BAD="#c53030"')
xc = sc.row(6).find("x├")
check("the close button takes the theme's colour for bad",
      xc > 0 and sc.style(6, xc)["fg"] == "#c53030", sc)

# --- workspaces --------------------------------------------------------------
#
# Three by default, for the whole desktop. Switching hides one workspace's
# windows the way minimising does and shows the other's as they were
# stacked; the bar shows the numbers, a click switches, a window dragged by
# its title onto a number goes there.
WS2 = 'dt_new "Under" 8 30 6 10\ndt_new "Over" 8 30 9 25\n'
sc, _ = run(WS2, [b"\x1b2"])
check("alt-2 switches to an empty workspace: no window is drawn",
      sc.find("Under") is None and sc.find("Over") is None, sc)
w2 = sc.row(0).find("1 2 3")
check("and the bar shows the three workspaces", w2 > 0, sc)
sc, _ = run(WS2)
w2 = sc.row(0).find("1 2 3")
sc, _ = run(WS2, [b"\x1b2", b"\x1b1"])
check("alt-1 comes back to both, stacked as they were",
      sc.find("┤ Under ├") == (6, 12) and sc.at(9, 25) == "┌", sc)
sc, _ = run(WS2, [b"\x1b[1;7C"])
check("ctrl-alt-right goes to the next workspace",
      sc.find("Under") is None and sc.find("Over") is None, sc)
sc, _ = run(WS2, [b"\x1b[1;7C", b"\x1b[1;7D"])
check("and ctrl-alt-left back to the one before",
      sc.find("┤ Under ├") == (6, 12) and sc.at(9, 25) == "┌", sc)
sc, _ = run(WS2, [press(0, w2 + 2)] if w2 > 0 else [])
check("clicking a number on the bar switches to it",
      sc.find("Under") is None, sc)
sc, raw = run(WS2 + "dt_wsmove 2 3\n", [])
check("a window sent to another workspace leaves this one",
      sc.find("Over") is None and sc.find("┤ Under ├") == (6, 12), sc)
sc, _ = run(WS2 + "dt_wsmove 2 3\n", [b"\x1b3"])
check("and is there on its own", sc.find("┤ Over ├") == (9, 27) and
      sc.find("Under") is None, sc)
sc, _ = run(WS2, [press(9, 35), drag(0, w2 + 4), release(0, w2 + 4)]
            if w2 > 0 else [])
check("a window dragged by its title onto a number goes to that workspace",
      sc.find("Over") is None and sc.find("┤ Under ├") == (6, 12), sc)
sc, _ = run(WS2, [press(9, 35), drag(0, w2 + 4), release(0, w2 + 4),
                  b"\x1b3"] if w2 > 0 else [])
check("where it is, as it was before the drag",
      sc.find("┤ Over ├") == (9, 27), sc)
sc, _ = run("dt_launch calc\ndt_wsgo 2\ndt_launch calc", pre=PLACEAPPS)
check("launching a once-app open on another workspace goes there, not a "
      "second copy", sc.find("┤ Calculator ├") is not None and
      sc.row(0).find("1 2 3") > 0, sc)
sc, _ = run("dt_launch calc\ndt_wsgo 2\ndt_launch clock", pre=PLACEAPPS)
check("a new window is placed as if the other workspaces' were not there",
      sc.find("┤ Clock ├") == (2, 2), sc)
sc, _ = run(WS2 + "dt_wsmove 2 3\ndt_wsset 2\n", [b"\x1b2"])
check("fewer workspaces: windows on one that went move to the last left",
      sc.find("┤ Over ├") == (9, 27) and "1 2 3" not in sc.row(0), sc)

# A window with no chrome: no border or title, moved by dragging its body;
# a double click and a right click are its app's.
TINY = ('tinyc_draw() { console put -p "w$1" 0 0 TINY; }\n'
        'tinyc_click() { [ "$4" = double ] && dt_notep low doubled; return 0; }\n'
        'tinyc_context() { dt_menu Tiny; dt_item Ping p dt_notep low pinged; }\n'
        'tid := dt_new Tiny 6 20 6 10 tinyc\nDT[$tid]["chrome"]=none\n')
sc, _ = run(TINY)
check("a window with no chrome is only what its app draws: no title but the bar's own",
      all("Tiny" not in sc.row(r) for r in range(1, sc.rows))
      and sc.find("TINY") == (6, 10), sc)
sc, _ = run(TINY, [press(7, 12), drag(10, 20), release(10, 20)])
check("and a drag anywhere on it moves it", sc.find("TINY") == (9, 18), sc)
sc, raw = run(TINY, [press(7, 12), release(7, 12), press(7, 12), release(7, 12)])
check("a double click is told to its app", b"doubled" in raw, sc)
sc, _ = run(TINY, [press(7, 12, 2)])
check("and a right click opens its app's own menu", sc.find("Ping") is not None, sc)

# The control socket of an unheld desktop, asked for with DT_CTL: it
# answers, it is back after Restart Desktop, and it is gone after Quit.
CTD = tempfile.mkdtemp(prefix="hibr-ctl-")
CTS = os.path.join(CTD, "d.ctl")
cpath = os.path.join(CTD, "s.hibr")
open(cpath, "w").write(fixture("%s. %s\nDT_CTL=1\nDT_CTLPATH=%s\ndt_open\n"
                       "[ \"$DT_RESTORED\" = 1 ] || dt_new One 8 30 4 10\ndt_run\ndt_close\n"
                       % (load(MOD), WM, CTS)))
tc = Term(cpath, rows=ROWS, cols=COLS, settle=1.0)


def uctl(*a):
    r = subprocess.run([screen.HIBR, tree("programs/desktop/lib/ctl.hibr"), "--socket", CTS] + list(a),
                       capture_output=True, text=True, timeout=10)
    try:
        return r.returncode, json.loads(r.stdout)
    except ValueError:
        return r.returncode, {"raw": r.stdout + r.stderr}


rc, j = uctl("windows")
check("an unheld desktop with DT_CTL answers on its control socket",
      rc == 0 and [w["title"] for w in j.get("windows", [])] == ["One"], j)
tc.keys([b"\x1b[21~", b"r"])
tc.collect(2.5)
rc, j = uctl("windows")
check("and answers again after Restart Desktop, its windows kept",
      rc == 0 and [w["title"] for w in j.get("windows", [])] == ["One"], j)
tc.quit(b"qy", 1.2)
check("and its socket is gone after Quit", not os.path.exists(CTS), os.listdir(CTD))
shutil.rmtree(CTD, True)

# What a program hands the system to open reaches the desktop (Gitea #512):
# programs it starts are told they are in hibr, and `desktop open` -- which
# xdg-open reaches through hibr-open.desktop -- opens a folder in Files, a
# file:// address decoded; a file it cannot open, or one that is a program,
# opens its folder instead and is never run, since the one asking is a
# program and not the person.
CTD = tempfile.mkdtemp(prefix="hibr-open-")
CTS = os.path.join(CTD, "d.ctl")
OPENED = os.path.join(CTD, "opened")
RAN = os.path.join(CTD, "ran")
FOLD = os.path.join(CTD, "a folder")
os.makedirs(FOLD)
prog = os.path.join(FOLD, "prog")
open(prog, "w").write("#!/bin/sh\ntouch %s\n" % RAN)
os.chmod(prog, 0o755)
cpath = os.path.join(CTD, "s.hibr")
open(cpath, "w").write(fixture("%s. %s\nDT_CTL=1\nDT_CTLPATH=%s\n"
                       "dt_app files Files 8 30\n"
                       "files_open() { printf '%%s\\n' \"$2\" >> %s; }\nfiles_draw() { :; }\n"
                       "dt_open\nsh -c 'printf %%s \"$XDG_CURRENT_DESKTOP\"' > %s.env\ndt_run\ndt_close\n"
                       % (load(MOD), WM, CTS, OPENED, OPENED)))
tc = Term(cpath, rows=ROWS, cols=COLS, settle=1.0)
check("programs the desktop starts are told it is hibr (XDG_CURRENT_DESKTOP)",
      open(OPENED + ".env").read() == "hibr" if os.path.exists(OPENED + ".env") else False,
      open(OPENED + ".env").read() if os.path.exists(OPENED + ".env") else None)


def opened():
    tc.collect(0.3)
    return open(OPENED).read().splitlines() if os.path.exists(OPENED) else []


rc, j = uctl("open", FOLD)
end = time.time() + 4
while time.time() < end and FOLD not in opened():
    time.sleep(0.1)
check("desktop open on a folder opens it in Files", rc == 0 and j.get("how") == "folder"
      and opened()[-1:] == [FOLD], (j, opened()))
rc, j = uctl("open", "file://" + FOLD.replace(" ", "%20"))
end = time.time() + 4
while time.time() < end and len(opened()) < 2:
    time.sleep(0.1)
check("and a file:// address, decoded", j.get("how") == "folder" and opened()[-1:] == [FOLD],
      (j, opened()))
rc, j = uctl("open", prog)
end = time.time() + 4
while time.time() < end and len(opened()) < 3:
    time.sleep(0.1)
time.sleep(0.5)
check("a program asked to be opened is never run: its folder opens instead",
      j.get("how") == "its folder" and opened()[-1:] == [FOLD] and not os.path.exists(RAN),
      (j, opened(), os.path.exists(RAN)))
rc, j = uctl("open", os.path.join(CTD, "nothing here"))
check("and something that is not there is said so", rc != 0 and j.get("error") == "not-found", j)
tc.quit(b"qy", 1.2)
shutil.rmtree(CTD, True)

# A sticky window is on every workspace; taken off them, it stays on the
# one it is seen on; sent to another, it is no longer on every one.
sc, _ = run(WS2 + "dt_sticky 2 1\n", [b"\x1b2"])
check("a window on every workspace is still there on another",
      sc.find("┤ Over ├") == (9, 27) and sc.find("Under") is None, sc)
sc, _ = run(WS2 + "dt_sticky 2 1\n", [b"\x1b2", b"\x1b3", b"\x1b1"])
check("and back on the first, with the rest", sc.find("┤ Over ├") == (9, 27)
      and sc.find("┤ Under ├") == (6, 12), sc)
sc, _ = run(WS2 + "dt_sticky 2 1\ndt_wsgo 2\ndt_sticky 2 0\ndt_wsgo 1\n")
check("taken off every workspace, it stays on the one it was seen on",
      sc.find("Over") is None and sc.find("┤ Under ├") == (6, 12), sc)
sc, _ = run(WS2 + "dt_sticky 2 1\ndt_wsmove 2 3\n", [b"\x1b2"])
check("and sent to one workspace, it is on that one only", sc.find("Over") is None, sc)
# Called Sticky since Gitea #304, its key k.
sc, _ = run(WS2, [b"\x1b[21~", b"\x1b[C", b"\x1b[C", b"\x1b[C", b"k", b"\x1b2"])
check("the Window menu's Sticky makes it so",
      sc.find("┤ Over ├") == (9, 27), sc)

sc, _ = run(WS2, [wheel(20, 5, up=False)])
check("the wheel over the bare desktop goes to the next workspace",
      sc.find("Under") is None and sc.find("Over") is None, sc)
sc, _ = run(WS2, [wheel(20, 5, up=False), 0.4, wheel(20, 5, up=True)])
check("and back up to the previous one",
      sc.find("┤ Under ├") == (6, 12), sc)
sc, _ = run(WS2, [wheel(20, 5, up=False)] * 3)
check("a burst of wheel reports is one step, not one per report",
      sc.find("Under") is None and sc.row(0).find("1 2 3") > 0, sc)
sc, _ = run(WS2, [wheel(20, 5, up=True)])
check("up from the first wraps round to the last", sc.find("Under") is None,
      sc)
sc, _ = run(WS2, [press(9, 35, 2)])
check("a title bar's menu can send the window to another workspace",
      sc.find("Move to Workspace") is not None, sc)
check("and offers no other display when there is only this one",
      sc.find("Move to Display") is None, sc)
sc, _ = run(WS2, [press(9, 35, 2)], pre="DT_WSN=1")
check("with one workspace there is nothing to move it to",
      sc.find("Move to Workspace") is None, sc)
sc, _ = run(WS2, [wheel(20, 5, up=False)], pre="DT_WSN=1")
check("and the bar shows no numbers, and the wheel stays put",
      not re.search(r"\b1 2\b", sc.row(0)) and
      sc.find("┤ Under ├") == (6, 12), sc)

# Cycle Windows On: this workspace by default, every one when asked.
# "Under" stays on 1, "Over" goes to 3; focus is on Under.
CYC = WS2 + "dt_wsmove 2 3\ndt_raise 1\n"
sc, _ = run(CYC, [b"\x1b\t"], pre="DT_SWITCHER=0")
check("by default alt-tab stays on this workspace",
      sc.find("┤ Under ├") == (6, 12) and sc.find("Over") is None, sc)
sc, _ = run(CYC, [b"\x1b\t"], pre="DT_CYCLE=all\nDT_SWITCHER=0")
check("set to all, it goes to the next window on another workspace",
      sc.find("┤ Over ├") == (9, 27) and sc.find("Under") is None, sc)
sc, _ = run(CYC, [b"\x1b\t", b"\x1b\t"], pre="DT_CYCLE=all\nDT_SWITCHER=0")
check("and round again to where it started",
      sc.find("┤ Under ├") == (6, 12) and sc.find("Over") is None, sc)
sc, _ = run(CYC + "dt_min 1\n", [b"\x1b\t"], pre="DT_CYCLE=all\nDT_SWITCHER=0")
check("a minimised window is passed over, as on one workspace",
      sc.find("┤ Over ├") == (9, 27) and sc.find("Under") is None, sc)

# The window switcher (Gitea #391): alt-tab opens the bar's window list
# with the next window highlighted, each alt-tab or shift-alt-tab steps
# it, and a pause -- or any other key -- goes there; escape goes nowhere.
# The cycle checks above have it off, which is Cycle as it always was.
SWS = ('dt_new "Alpha" 8 30 3 4\ndt_new "Bravo" 8 30 6 14\n'
       'dt_new "Charlie" 8 30 9 24\n')


def swopen(feed, pre="", session=SWS, caps=None):
    """The screen while the switcher is still open: read before quitting."""
    path = scratch("desktop-sw.hibr")
    open(path, "w").write(fixture("%s. %s\n%s\ndt_open\n%s\ndt_run\ndt_close\n"
                          % (load(MOD), WM, "DT_SWMS=4000\n" + pre, session)))
    t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.5, caps=caps)
    t.keys(feed)
    t.collect(0.3)
    sc = t.screen()
    t.quit(b"\x1bqy", 1.0)
    os.unlink(path)
    return sc


def swlit(sc, title):
    """Whether the window list's row for title is the highlighted one."""
    at = None
    for r in range(1, 8):
        c = sc.row(r).find(title)
        if c >= 2 and sc.row(r)[c - 2:c].strip() in ("", "\u2022", "\u00b7"):
            at = (r, c)
            break
    return at is not None and sc.style(*at)["bg"] == "#63b3ed"


sc = swopen([b"\x1b\t"])
check("alt-tab opens the window list with the next window highlighted",
      swlit(sc, "Alpha") and not swlit(sc, "Charlie"), sc)
sc = swopen([b"\x1b\t", b"\x1b\t"])
check("and a second alt-tab moves it on", swlit(sc, "Bravo"), sc)
# xterm's own alt-shift-tab, CSI 1 ; 4 Z: the decoder read it as plain
# shift-tab until this needed it.
sc = swopen([b"\x1b[1;4Z"])
check("shift-alt-tab goes the other way", swlit(sc, "Bravo"), sc)
sc, _ = run(SWS, [b"\x1b\t", 1.5], pre="DT_SWMS=400")
check("a pause goes to the highlighted window, and the list goes",
      sc.find("\u2524 Alpha \u251c") is not None and
      sc.find("\u2524 Charlie \u251c") is None and not swlit(sc, "Alpha"), sc)
sc, _ = run(SWS, [b"\x1b\t", b"\x1b", 1.0], pre="DT_SWMS=4000")
check("escape puts it away and goes nowhere",
      sc.find("\u2524 Charlie \u251c") is not None and not swlit(sc, "Alpha"), sc)
# Where the terminal reports a key going up (the kitty protocol, as Blit
# speaks it), the switcher chooses the moment the modifier goes up -- not
# after a pause -- and stays open for as long as it is held (Gitea #391).
KALT, KTAB, KTABUP, KALTUP = (b"\x1b[57443;3u", b"\x1b[9;3u", b"\x1b[9;3:3u",
                              b"\x1b[57443;1:3u")
sc = swopen([KALT, KTAB, KTABUP, KALTUP, 0.6], caps=["kbd"])
check("letting alt go chooses at once, though the pause is four seconds",
      sc.find("\u2524 Alpha \u251c") is not None and not swlit(sc, "Alpha"), sc)
# A terminal that speaks the protocol but has sent no modifier key of its
# own is not waited on for a release: the pause chooses, as before.
sc = swopen([KTAB, KTABUP, 1.5], pre="DT_SWMS=400", caps=["kbd"])
check("and a terminal that never said a modifier went down keeps the pause",
      sc.find("\u2524 Alpha \u251c") is not None and not swlit(sc, "Alpha"), sc)
sc = swopen([KALT, KTAB, KTABUP, 1.5], pre="DT_SWMS=400", caps=["kbd"])
check("and while alt is held it stays open past the pause, the window lit",
      swlit(sc, "Alpha"), sc)
SWSK = SWS.replace('dt_new "Bravo" 8 30 6 14\n', 'dt_new "Bravo" 8 30 6 14 skapp\n')
sc = swopen([b"\x1b\t", b"\x1b\t"],
            pre="skapp_draw() { :; }\ndt_app skapp Bravo 8 30\nDT_SWSKIP=skapp\n",
            session=SWSK)
check("an app on the list it skips is passed over",
      swlit(sc, "Charlie") and not swlit(sc, "Bravo"), sc)

# Screenshots: ctrl-alt-g asks Screen, Window or Area, the last one taken
# already chosen; what is written is the screen's cells, ANSI by default.
SHOTD = tempfile.mkdtemp(prefix="hibr-shots-")
SHOTPRE = "DT_SHOTDIR=%s\n" % SHOTD
SHOTK = b"\x1b\x07"


def shots():
    return sorted(os.listdir(SHOTD))


def shotclear():
    for f in os.listdir(SHOTD):
        os.unlink(os.path.join(SHOTD, f))


sc, _ = run(WS2, [SHOTK], pre=SHOTPRE)
check("the Screenshot shortcut asks what to take",
      sc.find("Screenshot") is not None and sc.find("Screen") is not None
      and sc.find("Window") is not None and sc.find("Area") is not None, sc)
sc, _ = run(WS2, [SHOTK, b"\x1b"], pre=SHOTPRE)
check("escape cancels it and writes nothing",
      sc.find("enter takes it") is None and shots() == [], sc)
sc, raw = run(WS2, [SHOTK, b"\r"], pre=SHOTPRE)
f = shots()
txt = open(os.path.join(SHOTD, f[0]), encoding="utf-8").read() if f else ""
check("enter takes the whole screen, as ANSI text with its colours",
      len(f) == 1 and f[0].endswith(".ans") and "┤ Over ├" in txt and
      "\x1b[0;" in txt and txt.count("\n") == ROWS and
      "enter takes it" not in txt, txt[:300])
check("and a note says where it went", b"Screenshot saved" in raw, sc)
shotclear()
sc, _ = run(WS2, [SHOTK, b"w"], pre=SHOTPRE)
f = shots()
txt = open(os.path.join(SHOTD, f[0]), encoding="utf-8").read() if f else ""
check("w takes the focused window, its own size",
      len(f) == 1 and txt.count("\n") == 8 and "Over" in txt and
      "Under" not in txt, txt)
shotclear()
sc, _ = run(WS2, [SHOTK, b"a", press(7, 13), drag(9, 20), release(9, 20)],
            pre=SHOTPRE + "DT_SHOTFMT=text\n")
f = shots()
txt = open(os.path.join(SHOTD, f[0]), encoding="utf-8").read() if f else ""
check("an area dragged out is taken, corners included, as plain text",
      len(f) == 1 and f[0].endswith(".txt") and txt.count("\n") == 3 and
      "\x1b" not in txt, repr(txt))
shotclear()
sc, _ = run(WS2, [SHOTK, b"\r"], pre=SHOTPRE + "DT_SHOTFMT=html\n"
            "DT_SHOTLAST=window\n")
f = shots()
txt = open(os.path.join(SHOTD, f[0]), encoding="utf-8").read() if f else ""
check("the chooser starts on the last one taken, and HTML is a page",
      len(f) == 1 and f[0].endswith(".html") and "<span style=" in txt and
      txt.count("\n") < ROWS, txt[:200])
shutil.rmtree(SHOTD, True)

# --- tiling ------------------------------------------------------------------
#
# A tiled workspace lays its windows out itself: the main one on the left,
# the rest stacked down the right, redone as windows come and go.
W3 = ('dt_new "One" 8 30 6 10\ndt_new "Two" 8 30 9 25\n'
      'dt_new "Three" 6 20 3 40\ndt_tiletoggle\n')
sc, _ = run(W3)
check("tiling puts the first window on the left and stacks the rest",
      sc.find("┤ One ├") == (1, 2) and sc.find("┤ Two ├") == (1, 42) and
      sc.find("┤ Three ├") == (12, 42) and sc.at(23, 39) == "◢", sc)
sc, _ = run(W3 + 'dt_new "Four" 5 20 2 2\n')
check("a window opened on a tiled workspace joins the stack",
      sc.find("┤ Four ├") is not None and sc.find("┤ Four ├")[1] == 42 and
      sc.find("┤ Two ├") == (1, 42), sc)
sc, _ = run(W3 + "dt_del 2\n")
check("closing one lays out the rest again",
      sc.find("┤ Two ├") is None and sc.find("┤ Three ├") == (1, 42) and
      sc.at(23, 79) == "◢", sc)
sc, _ = run(W3 + "dt_raise 3\ndt_tilemain\n")
check("Make Main puts the focused window on the left",
      sc.find("┤ Three ├") == (1, 2) and sc.find("┤ One ├") == (1, 42), sc)
sc, _ = run(W3, [press(1, 20), drag(15, 60), release(15, 60)])
check("a tiled window dragged onto another swaps places with it",
      sc.find("┤ Three ├") == (1, 2) and sc.find("┤ One ├") == (12, 42), sc)
sc, _ = run(W3, [press(1, 20), drag(5, 30), release(5, 30)])
check("and let go anywhere else goes back to its place",
      sc.find("┤ One ├") == (1, 2), sc)
sc, raw = run(W3, [press(23, 39), drag(18, 30), release(18, 30)])
check("resizing a tiled window by hand is refused, and says why",
      sc.at(23, 39) == "◢" and b"the layout sizes this window" in raw, sc)
sc, _ = run(W3 + "dt_tiletoggle\n")
check("turned off, the windows stay where the layout put them",
      sc.find("┤ One ├") == (1, 2) and sc.find("┤ Three ├") == (12, 42), sc)
sc, _ = run(W3 + 'dt_wsgo 2\ndt_new "Free" 8 30 6 10\n')
check("tiling is a workspace's own: another one's windows float",
      sc.find("┤ Free ├") == (6, 12), sc)
sc, _ = run(W3, [b"\x1b[21~", b"\x1b[C", b"\x1b[C", b"\x1b[C"])
check("the Window menu shows Tile Workspace ticked, and Make Main",
      sc.find("Tile Workspace") is not None and
      sc.find("Make Main") is not None, sc)

# --- icons on the desktop -------------------------------------------------
#
# A clean desktop: Home, the disks (faked here through DT_MOUNTS, so the
# suite does not report on whatever is really mounted where it runs), and
# the trash.  One column at column 67: Home at row 2, the first disk at 5,
# the second at 8, the trash at 11 -- or at 5, with disks off.

APPS = ('DT_APPDIRS+=("%s")\ndt_apps\n' % tree("programs/desktop/apps")
        + SYSAPPSRC)

import base64


def copied(raw):
    i = raw.rfind(b"\x1b]52;c;")
    if i < 0:
        return ""
    return base64.b64decode(raw[i + 7:raw.index(b"\x07", i)]).decode()


def desk():
    d = tempfile.mkdtemp(prefix="hibr-desk-")
    home, backup, usb, src = (os.path.join(d, n)
                              for n in ("h", "backup", "usb", "src"))
    for sub in (home, backup, usb, src, os.path.join(d, "conf"),
                os.path.join(d, "trash")):
        os.makedirs(sub)
    open(os.path.join(src, "moveme.txt"), "w").write("x\n")
    mounts = os.path.join(d, "mounts")
    # Put the bind first so keeping the first mount per device would fail.
    # Only the whole disk at backup should represent /dev/sda1 (#619).
    open(mounts, "w").write(
        "40 1 8:1 /storage %s/overlay rw,relatime - ext4 /dev/sda1 rw\n"
        "41 1 8:1 / %s rw,relatime shared:2 - ext4 /dev/sda1 rw\n"
        "42 1 8:17 / %s rw - btrfs /dev/sdb1 rw\n"
        % (d, backup, usb))
    env = {"HOME": home, "DT_MOUNTS": mounts,
           "XDG_CONFIG_HOME": os.path.join(d, "conf")}
    pre = APPS + "DT_TRASH=%s\n" % os.path.join(d, "trash")
    return d, env, pre, home, backup, usb, src


d, env, pre, home, backup, usb, src = desk()
sc, raw = run("", env=env, pre=pre)
check("home, the disks and the trash are the desktop's icons",
      sc.find("Home") == (3, 71) and sc.find("backup") == (6, 70) and
      sc.find("usb") == (9, 71) and sc.find("Trash") == (12, 70), sc)
check("a bind mount of a folder of a disk is no disk",
      sc.find("overlay") is None, sc)
# A btrfs subvolume mounted whole has its own name as root, the one in its
# subvol= super-option, and is a disk (Fedora's / is one); a folder inside
# it has a longer root and is not.
open(os.path.join(d, "btrfs"), "w").write(
    "50 1 0:40 /root %s/sysroot rw - btrfs /dev/sdc1 rw,subvolid=257,subvol=/root\n"
    "51 1 0:40 /root/storage %s/overlay2 rw - btrfs /dev/sdc1 "
    "rw,subvolid=257,subvol=/root\n" % (d, d))
sc, raw = run("", env=dict(env, DT_MOUNTS=os.path.join(d, "btrfs")), pre=pre)
check("a btrfs subvolume mounted whole is a disk",
      sc.find("sysroot") is not None, sc)
check("and a folder inside that subvolume is no disk",
      sc.find("overlay2") is None, sc)

# A Mac has no /proc/self/mountinfo; its volumes are directories in /Volumes, the
# boot disk a link to /. Faked the same way: DT_MOUNTS somewhere unreadable,
# DT_VOLUMES a directory of our own.
vols = os.path.join(d, "Volumes")
os.makedirs(os.path.join(vols, "USB"))
os.symlink("/", os.path.join(vols, "Macintosh HD"))
menv = dict(env, DT_MOUNTS=os.path.join(d, "none"), DT_VOLUMES=vols)
sc, raw = run("", env=menv, pre=pre)
check("without /proc/mounts, the disks are the volumes in /Volumes",
      sc.find("Macintosh") is not None and sc.find("USB") is not None, sc)
mac = sc.find("Macintosh")
sc, raw = run("", feed=[press(mac[0] - 1, mac[1]), press(mac[0] - 1, mac[1])],
              env=menv, pre=pre)
check("and the boot disk, a link to /, opens / itself",
      sc.find("┤ Files [/] ├") is not None, sc)

sc, raw = run("", env=env, pre=pre + "DT_DISKS=0\n")
check("and disks off leaves just home and the trash, moved up to meet it",
      sc.find("Home") == (3, 71) and sc.find("Trash") == (6, 70) and
      sc.find("backup") is None, sc)
# Each icon's glyph has a blank after it, not the wallpaper's dot: a font
# without the symbol draws it from a fallback where it is wider than a
# cell, and kitty and iTerm2 let it run on only into a blank cell -- so on
# a Mac the dot cut the right side off every icon (Gitea #345).
hr, hc = sc.find("Home") or (0, 0)
gl = [(r, c) for r in (hr - 1, 5) for c in range(sc.cols)
      if sc.at(r, c) not in (" ", "·") and c > 60]
check("each icon's glyph is followed by a blank, not the wallpaper's pattern",
      len(gl) == 2 and all(sc.at(r, c + 1) == " " for r, c in gl), (gl, sc))

# The folder a window shows is in its title since 0.99.380, which has no
# path line: home as ~, anything else by its own name (Control Panel >
# Files > Window Title, Folder Name by default).
def intitle(sc, path):
    t = sc.text()
    if path == env.get("HOME"):
        return "Files [~]" in t
    return "Files [%s]" % os.path.basename(path) in t


sc, raw = run("", feed=[press(3, 70), press(3, 70)], env=env, pre=pre)
check("a double click on home opens it in Files", intitle(sc, home), sc)
sc, raw = run("", feed=[press(6, 70), press(6, 70)], env=env, pre=pre)
check("and on a disk opens it there", intitle(sc, backup), sc)

# The folder is the window's own (its open argument), never FB_DIR in the
# session: that is Files' own global, which its process never sees, and a
# window opened on the desktop's working folder had its first row -- this
# tree's build/ -- dragged into a trash the test then deleted.
sc, raw = run('dt_new "Files" 10 34 2 2 files "%s"' % src, env=env,
              pre=pre,
              feed=[press(3, 5), drag(3, 9), drag(12, 70), release(12, 70)])
check("a file dragged from a window onto the trash icon is thrown away",
      os.path.exists(os.path.join(d, "trash", "files", "moveme.txt")), sc)
shutil.rmtree(d, True)

d, env, pre, home, backup, usb, src = desk()
sc, raw = run("", feed=[b"\x1b[3~"], env=env, pre=pre)
check("delete on home selected does nothing -- it is not a file to lose",
      os.path.isdir(home) and sc.find("Home") is not None, sc)
sc, raw = run("", feed=[press(3, 70), drag(3, 74), drag(12, 70),
                        release(12, 70)], env=env, pre=pre)
check("nor does dragging its icon onto the trash",
      os.path.isdir(home) and sc.find("Home") is not None, sc)
shutil.rmtree(d, True)

d, env, pre, home, backup, usb, src = desk()
sc, raw = run("", feed=[press(3, 70), drag(3, 74), drag(15, 20),
                        release(15, 20)], env=env, pre=pre)
conf = screen.conftext(os.path.join(d, "conf", "hibr", "desktop.json"))
# It keeps where it was held: grabbed at (3, 70) and let go at (15, 20), it
# has moved twelve rows down and fifty columns left.
check("an icon dragged somewhere empty stays where it was put",
      sc.find("Home") == (15, 21) and "dt_iconpos home" in conf, sc)
sc, raw = run("", env=env, pre=pre)
check("and is there again at the next start", sc.find("Home") == (15, 21),
      sc)
shutil.rmtree(d, True)

# Choosing more than one, over the two disks: a band from (4, 60) to
# (10, 79) touches both and neither Home nor the trash.  With no window
# focused, alt-c copies the paths of what is selected, which says exactly
# what that is.

d, env, pre, home, backup, usb, src = desk()
BAND = [press(4, 60), drag(7, 65), drag(10, 79), release(10, 79)]
sc, raw = run("", feed=BAND + [b"\x1bc"], env=env, pre=pre)
check("a band drawn across the desktop selects what it touches",
      copied(raw) == backup + "\n" + usb, sc)
sc, raw = run("", feed=[press(6, 70), press(9, 70, 16), b"\x1bc"], env=env,
              pre=pre)
check("and ctrl with a click adds an icon", copied(raw) == backup + "\n" + usb,
      sc)

sc, raw = run("", feed=BAND + [press(6, 70), drag(6, 74), drag(15, 20),
                               release(15, 20)], env=env, pre=pre)
check("a selection dragged somewhere empty keeps its arrangement",
      sc.find("backup") == (15, 20) and sc.find("usb") == (18, 21), sc)
shutil.rmtree(d, True)

# The band's look (Gitea #383): a single frame by default, its corners where
# the drag began and where it is; translucent blends the accent into what it
# covers, the wallpaper's glyphs still drawn.
d, env, pre, home, backup, usb, src = desk()
HOLD = [press(4, 60), drag(7, 65), drag(10, 79), 0.4]
sc, raw = run("", feed=HOLD, env=env, pre=pre)
check("the rubber band is a single frame by default",
      sc.at(4, 60) == "\u250c" and sc.at(10, 79) == "\u2518", (sc.at(4, 60), sc.at(10, 79)))
sc0, raw = run("", env=env, pre=pre)
sc, raw = run("", feed=HOLD, env=dict(env, DT_BAND="translucent"), pre=pre)
check("translucent tints what it covers and leaves it readable",
      sc.style(5, 62).get("bg") != sc0.style(5, 62).get("bg") and
      sc.at(5, 62) == sc0.at(5, 62), (sc0.style(5, 62), sc.style(5, 62)))
# And it follows the pointer: the band is drawn with the wallpaper, which
# was repainted only when its own signature changed or once a second, and
# the band was not in it -- so a band stretched with a real mouse, whose
# reports arrive in bursts, was not drawn at all until some later frame
# fell past the second (the owner, 2026-11-13). One burst, as a mouse sends
# it: the corner is where it ended, at once.
# Read before quitting: Quit's box is a full frame, which paints the band
# wherever it was and hid both of these from run().
BURST = press(3, 5) + b"".join(drag(3 + i // 4, 5 + i * 2) for i in range(1, 30))
STILL = ('fn still_draw(int id, int h, int w, int row, int col) {\n'
         '    console pen "$DT_INK" "$DT_FACE"; console put -p "w$id" 2 2 "left alone"\n'
         '}\n'
         'fn still_dirty(int id) { return 1; }\n'
         'dt_new "W" 8 30 6 40 still\n')
def bandat(session, band, feed):
    path = scratch("band.hibr")
    open(path, "w").write(fixture("%s. %s\ndt_open\n%s\ndt_run\ndt_close\n"
                          % (load(MOD), WM, session)))
    bt = Term(path, env={"DT_TICK": "60", "DT_BAND": band}, rows=ROWS,
              cols=COLS, settle=0.6)
    for f in feed:
        if isinstance(f, float):
            time.sleep(f)
        else:
            bt.send(f, settle=0.3)
    bsc = bt.screen()
    bt.quit(b"qy", 1.0)
    return bsc
sc = bandat("", "frame", [BURST])
check("a band stretched in one burst is drawn where it ended, at once",
      sc.at(10, 63) == "\u2518", (sc.at(10, 63), sc.row(10)))
# And it is the desktop's: a window over it is left alone. Solid and
# translucent tint with `console tint`, which painted every cell it was
# given, so a window that was itself left alone that frame -- a terminal at
# rest -- wore the band; the frame look's `console put` already kept off.
sc0 = bandat(STILL, "solid", [])
sc = bandat(STILL, "solid", [BURST, 1.2, drag(10, 64)])
check("a band over a window leaves the window as it was",
      sc.style(9, 45).get("bg") == sc0.style(9, 45).get("bg") and
      sc.style(5, 10).get("bg") != sc0.style(5, 10).get("bg"),
      (sc0.style(9, 45), sc.style(9, 45), sc.style(5, 10)))
shutil.rmtree(d, True)

# A saved position is a preference, not a promise: dt_iconlay clamps it to
# whatever screen it is laid out on, every time, not just when it is first
# dropped -- or an icon dragged out to the edge of a wide screen is off the
# side, or under the bar, once the terminal narrows.  Home is dragged to a
# row and column no other icon defaults to, at column 68, the furthest
# right an icon fits on an 80-column screen; row and column are given
# directly, since drag() encodes a fixed offset from press() rather than an
# absolute position, and this is not a click near the icon's own start.
d, env, pre, home, backup, usb, src = desk()
path = scratch("resize-icon.hibr")
open(path, "w").write(fixture("%s. %s\n%sdt_open\ndt_run\ndt_close\n"
                      % (load(MOD), WM, pre)))
t = Term(path, env=dict({"DT_TICK": "60"}, **env), rows=ROWS, cols=COLS,
         settle=0.6)
t.keys([press(3, 70), drag(10, 74), drag(14, 68), release(14, 68)])
sc = t.screen()
check("an icon dragged to the edge of a wide screen is visible there",
      sc.find("Home") == (14, 69), sc)
t.resize(ROWS, 40)
t.send(b"", settle=0.6)
sc = t.screen()
check("and stays visible once the terminal narrows under it",
      sc.find("Home") is not None and sc.find("Home")[1] < 40, sc)
check("the menu bar follows the terminal's width: its right end is at the new edge",
      0 <= sc.row(0).find("▾") < 40, sc.row(0))
t.resize(ROWS, COLS)
t.send(b"", settle=0.6)
sc = t.screen()
check("and when it widens again, out to the far edge -- a reattach is a resize too",
      sc.row(0).rfind("▾") >= COLS - 5, sc.row(0))
t.quit(b"qy", 1.0)
t.close()
os.unlink(path)
shutil.rmtree(d, True)

d, env, pre, home, backup, usb, src = desk()
sc, raw = run("", feed=[press(3, 70), drag(10, 74), drag(14, 68),
                        release(14, 68), b"\x1b[21~"] + [b"\x1b[C"] * 4 + [b"u"], env=env,
              pre=pre)
check("Clean Up Desktop on the Special menu puts them back at their defaults",
      sc.find("Home") == (3, 71), sc)
shutil.rmtree(d, True)

# With nothing focused the desktop is the Finder: File, Edit, View and
# Special, as on System 7. Special > Empty Trash asks, then deletes for good.
d, env, pre, home, backup, usb, src = desk()
os.makedirs(os.path.join(d, "trash", "files"))
os.makedirs(os.path.join(d, "trash", "info"))
open(os.path.join(d, "trash", "files", "old.txt"), "w").write("x\n")
open(os.path.join(d, "trash", "info", "old.txt.trashinfo"), "w").write("[Trash Info]\n")
sc, raw = run("", env=env, pre=pre)
check("with nothing focused the menu bar reads File, Edit, View, Special, Window",
      "\u270e  File  Edit  View  Special  Window" in sc.row(0), sc)
epath = "/tmp/hibr-desktop-et-%d.hibr" % os.getpid()
open(epath, "w").write(fixture("%s. %s\n%s\ndt_open\ndt_run\ndt_close\n" % (load(MOD), WM, pre)))
t = Term(epath, env=dict({"DT_TICK": "60"}, **env), rows=ROWS, cols=COLS, settle=0.5)
t.keys([b"\x1b[21~"] + [b"\x1b[C"] * 4 + [b"t"])
sc = t.screen()
t.quit(b"\x1bqy", 1.2)
os.unlink(epath)
check("Empty Trash asks first, saying how much goes, and no leaves it be",
      sc.find("Empty the Trash?") is not None and sc.find("one item") is not None
      and os.listdir(os.path.join(d, "trash", "files")) == ["old.txt"], sc)
sc, raw = run("", feed=[b"\x1b[21~"] + [b"\x1b[C"] * 4 + [b"t", b"y"], env=env, pre=pre)
check("and yes empties it", os.listdir(os.path.join(d, "trash", "files")) == []
      and os.listdir(os.path.join(d, "trash", "info")) == [], os.listdir(os.path.join(d, "trash", "files")))
shutil.rmtree(d, True)

# The hibr menu carries one About and it belongs to whatever is in front: the
# app's own with an app focused, the computer's with nothing. Both at once is
# what it used to show, and no other menu works that way -- on a Mac the first
# item becomes the application's (Gitea #119). With no _about of its own an app
# gets the desktop's card, made from what it declares.
sc, raw = run('dt_new Files 12 40 3 4 files', feed=[b"\x1b[21~"], pre=APPS)
check("with an app in front the hibr menu's About is that app's, and only that",
      sc.find("About Files") is not None
      and sc.find("About This Computer") is None, sc)
sc, raw = run("", feed=[b"\x1b[21~"], pre=APPS)
check("and with nothing in front it is the computer's",
      sc.find("About This Computer") is not None
      and sc.find("About Files") is None, sc)
# The About window is itself an app, and the one whose About *is* the
# computer's: a template applied to its own title read "About About This
# Computer…" until it was routed to the second branch.
sc, raw = run('dt_new "About This Computer" 14 44 8 20 about',
              feed=[b"\x1b[21~"], pre=APPS)
check("and the About window names itself once, not twice",
      sc.find("About About") is None
      and sc.find("About This Computer…") is not None, sc)

# tests/540-examples.t holds the File, Edit rule for all twenty-three apps
# that declare menus, by reading their source; this is the one check that
# the window manager really draws them in that order (Gitea #120).
sc, raw = run('dt_new "Task Manager" 14 60 4 8 tasks', pre=APPS)
bar = sc.text().splitlines()[0]
bf, be, bt = bar.find("File"), bar.find("Edit"), bar.find("Task")
check("an app's own menus come after File and Edit, not before",
      bf >= 0 and bf < be < bt, sc)
sc, raw = run('dt_new Files 12 40 3 4 files', feed=[b"\x1b[21~", b"a"], pre=APPS)
check("and it opens a card of the app's name, icon, description and the shell's version",
      sc.find("About Files") is not None and sc.find("A file browser") is not None
      and sc.find("hibr ") is not None and sc.find("files.hibr") is not None, sc)

# The first arrow press with nothing yet selected only picks Home, where the
# cursor already conceptually was; it is the second press that actually
# moves, from Home to the first disk.
d, env, pre, home, backup, usb, src = desk()
sc, raw = run("", feed=[b"\x1b[B", b"\x1b[B", b"\r"], env=env, pre=pre)
check("with no window focused the arrows go from icon to icon, enter opens",
      intitle(sc, backup), sc)

# Home and a disk are both place icons, so neither is ever a file delete can
# lose; shift extends the selection across them regardless, provable by
# copying rather than deleting.
sc, raw = run("", feed=[b"\x1b[B", b"\x1b[1;2B", b"\x1bc"], env=env, pre=pre)
check("shift with them extends the selection across kinds too",
      copied(raw) == home + "\n" + backup, sc)
sc, raw = run("", feed=[b"\x1b[B", b"\x1b[1;2B", b"\x1b[3~"], env=env,
              pre=pre)
check("and delete leaves both alone -- neither is a file to lose",
      os.path.isdir(home) and os.path.isdir(backup) and
      sc.find("Home") is not None, sc)
shutil.rmtree(d, True)

# The same for a drag: a selection of place icons dropped on the trash is
# refused whole, not just its first, unsafe icon.
d, env, pre, home, backup, usb, src = desk()
BAND = [press(4, 60), drag(7, 65), drag(10, 79), release(10, 79)]
sc, raw = run("", feed=BAND + [press(6, 70), drag(6, 74), drag(11, 68),
                               release(11, 68)], env=env, pre=pre)
check("dragging a selection of them onto the trash loses neither",
      os.path.isdir(backup) and os.path.isdir(usb) and
      sc.find("backup") is not None and sc.find("usb") is not None, sc)
shutil.rmtree(d, True)

# --- breaks, saved settings, and a session that outlives its terminal ----

# A Super (a Chromebook's Search) tapped alone opens the menu bar, and
# Super+Escape the search, as a launcher in the middle of the display: its
# field on top, what matches under a rule below it (Gitea #516; the owner's
# choice of keys, 0.99.608). Sent as the kitty protocol's report-all-keys
# says them.
TAP = b"\x1b[57444;9u\x1b[57444;1:3u"
SSP = b"\x1b[57444;9u\x1b[27;9u\x1b[27;9:3u\x1b[57444;1:3u"
sc, raw = run(ONE, feed=[TAP, 0.4])
check("a Super tap opens the hibr menu, with no search",
      sc.find("Screen Saver") is not None and sc.find("/ ") is None, sc)
sc, raw = run(ONE, feed=[TAP, 0.3, TAP, 0.4])
check("and a second tap shuts it", sc.find("Screen Saver") is None and
      sc.find("Restart Desktop") is None, sc)
sc = runlive(ONE, feed=[SSP, b"s", b"c", b"r", 0.4])
at = sc.find("/ scr")
check("Super+Escape opens the search centred on the display, its field above "
      "a rule and what matches below, and it takes what is typed",
      at is not None and at[0] > 2 and at[1] == (COLS - 60) // 2 + 1 and
      sc.g[at[0] + 1][at[1]] == "─" and sc.find("Screen Saver") is not None and
      sc.find("Screen Saver")[0] > at[0] + 1, sc)
sc = runlive(ONE, feed=[SSP, 0.4])
check("and while nothing is typed it says what it is for",
      sc.find("Type to search") is not None, sc)
sc = runlive(ONE, feed=[SSP, 0.3, SSP, 0.4])
check("a second Super+Escape shuts it", sc.find("Type to search") is None and
      sc.find("Screen Saver") is None, sc)
# Held, the chord repeats: a repeat is not a second press, or the launcher
# would open and shut on alternate repeats.
sc = runlive(ONE, feed=[b"\x1b[57444;9u\x1b[27;9u", 0.3, b"\x1b[27;9:2u", 0.2,
                         b"\x1b[27;9:2u\x1b[27;9:2u\x1b[27;9:3u\x1b[57444;1:3u", 0.4])
check("and Super+Escape held long enough to repeat leaves it open",
      sc.find("Type to search") is not None, sc)
# A click on its field keeps it; one outside shuts it.
sc = runlive(ONE, feed=[SSP, b"s", b"c", b"r", 0.3])
at = sc.find("/ scr")
sc = runlive(ONE, feed=[SSP, b"s", b"c", b"r", 0.3, press(at[0], at[1] + 8),
                         release(at[0], at[1] + 8), 0.4])
check("a click on the search's field keeps it open", sc.find("/ scr") is not None, sc)
sc = runlive(ONE, feed=[SSP, 0.3, press(ROWS - 2, 2), release(ROWS - 2, 2), 0.4])
check("and one outside it shuts it", sc.find("Type to search") is None, sc)
sc = runlive(ONE, feed=[SSP, b"s", b"c", b"r", 0.3, b"\x1b", 0.6])
check("escape shuts the launcher, and leaves no menu open behind it",
      sc.find("/ scr") is None and sc.find("Restart Desktop") is None and
      sc.find("About This Computer") is None, sc)
RANF = scratch("desktop-ran.txt")
if os.path.exists(RANF):
    os.unlink(RANF)
sc = runlive(ONE + '\ndt_quit() { echo ran > %s; DT_QUIT=1; }' % RANF,
             feed=[SSP, b"q", b"u", b"i", b"t", 0.3, b"\r", 0.6])
check("and enter runs the first match", os.path.exists(RANF), sc)
if os.path.exists(RANF):
    os.unlink(RANF)
# From the Menu Bar, the look it had before: hanging from the hibr menu.
sc = runlive(ONE, feed=[SSP, b"s", b"c", b"r", 0.4], pre="DT_SEARCHLOOK=bar")
at = sc.find("/ scr")
check("with Look at From the Menu Bar it hangs from the hibr menu, its field "
      "last", at is not None and at[1] < 4 and sc.find("Screen Saver") is not None and
      sc.find("Screen Saver")[0] < at[0], sc)

# The menu bar's key by default is a tap of Super and nothing else: neither
# Escape nor F10 (owner, 2026-12-22). And where a terminal cannot send Super
# -- it does not speak the kitty keyboard protocol, as this harness's does
# not unless it says so -- every Super shortcut answers to a stand-in, the
# one Control Panel > Shortcuts names, and to it no more where it can.
MENUDEF = subprocess.run([screen.HIBR, "-c", "need display; . %s; echo \"${DT_KEYS[menu]}|"
                          "${DT_KEYS[start]}|${DT_KEYS[kbdnext]}|$DT_SUPERAS\"" % WM],
                         capture_output=True, text=True).stdout.strip()
check("by default the menu bar is on a Super tap alone, the search on "
      "Super+Escape, and Ctrl+Alt stands in for Super",
      MENUDEF.endswith("super|super-escape|super-space|ctrl-alt"), MENUDEF)
SUPD = 'DT_KEYS["menu"]=super\n'
CAB, CAF = b"\x1b\x02", b"\x1b\x06"
sc = runlive(ONE, feed=[b"\x1b", 0.3, b"\x1b[21~", 0.4], pre=SUPD)
check("neither Escape nor F10 opens a menu", sc.find("Screen Saver") is None, sc)
sc = runlive(ONE, feed=[CAB, 0.4], pre=SUPD)
check("with no Super key, Ctrl+Alt+B opens the menu bar",
      sc.find("Screen Saver") is not None and sc.find("/ ") is None, sc)
sc = runlive(ONE, feed=[CAF, 0.4], pre=SUPD)
check("and Ctrl+Alt+F the search", sc.find("Type to search") is not None, sc)
sc = runlive(ONE, feed=[b"\x1bb", 0.3], pre=SUPD + "DT_SUPERAS=alt")
sc2 = runlive(ONE, feed=[CAB, 0.3], pre=SUPD + "DT_SUPERAS=alt")
check("set to Alt, it is Alt+B and no longer Ctrl+Alt+B",
      sc.find("Screen Saver") is not None and sc2.find("Screen Saver") is None, (sc, sc2))
sc = runlive(ONE, feed=[CAB, 0.3], pre=SUPD + "DT_SUPERAS=none")
check("and set to Nothing, there is no stand-in", sc.find("Screen Saver") is None, sc)
sc = runlive(ONE, feed=[CAF, 0.4], pre=SUPD + 'DT_KEYS["zoom"]=ctrl-alt-f')
check("a stand-in some action has as its own key is that action's",
      sc.find("Type to search") is None and sc.g[1][0] == "┌", sc)
sc = runlive(ONE, feed=[TAP, 0.3], pre=SUPD, caps={"kbd": True})
sc2 = runlive(ONE, feed=[CAB, CAF, 0.3], pre=SUPD, caps={"kbd": True})
check("where the terminal can send Super, Super it is, and its stand-ins are "
      "keys like any other", sc.find("Screen Saver") is not None and
      sc2.find("Screen Saver") is None and sc2.find("Type to search") is None, (sc, sc2))

# A context menu from the keyboard (Gitea #520): Shift+F10 opens the focused
# window's -- its window menu where its app has none, as here -- and Alt+Space
# the window menu, Move to Display among it. Escape shuts either.
sc, raw = run(ONE, feed=[b"\x1b[21;2~", 0.4])
check("Shift+F10 opens the focused window's menu", sc.find("Sticky") is not None, sc)
sc, raw = run(ONE, feed=[b"\x1b ", 0.4])
check("and Alt+Space its window menu", sc.find("Sticky") is not None, sc)
# Move and Resize straight from the keyboard (Gitea #521): Alt+F7 takes the
# arrows for moving the focused window, Alt+F8 for sizing it.
sc, raw = run(ONE, feed=[b"\x1b[18;3~", 0.4])
check("Alt+F7 moves the focused window from the keyboard",
      b"moving" in raw, sc)
sc, raw = run(ONE, feed=[b"\x1b[19;3~", 0.4])
check("and Alt+F8 sizes it", b"resizing" in raw, sc)

# No menu has two rows on one letter: dt_mkey takes the first, so the second
# is unreachable by its letter -- Quit Application shared u with Shade and
# never answered it (Gitea #522). Every menu the bar builds with a window
# focused, the Window menu among them, is read for repeats.
DUPF = scratch("desktop-mdup.txt")
if os.path.exists(DUPF):
    os.unlink(DUPF)
path = scratch("desktop-mdup.hibr")
open(path, "w").write(
    "%s. %s\ndt_open\n%s\n" % (load(MOD), WM, ONE)
    + "dt_menus\nfor ((m = 0; m < MB_N; m++)); do declare -A seen=()\n"
    + "for ((i = 0; i < ${MB[$m][\"n\"]:-0}; i++)); do k=${MI[$m][$i][\"key\"]}\n"
    + "[ -n \"$k\" ] && [ \"${MI[$m][$i][\"sep\"]}\" != 1 ] || continue\n"
    + "[ -n \"${seen[\"$k\"]+x}\" ] && echo \"${MB[$m][\"title\"]}: $k ${seen[\"$k\"]} / ${MI[$m][$i][\"label\"]}\" >> %s\n" % DUPF
    + "seen[\"$k\"]=${MI[$m][$i][\"label\"]}; done; unset seen; done\n"
    + "echo done >> %s\ndt_run\ndt_close\n" % DUPF)
t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.6)
t.collect(0.6)
t.quit(None, 0.5)
dup = open(DUPF).read().split("\n") if os.path.exists(DUPF) else []
check("no menu has two rows on one letter", dup[:1] == ["done"], dup)
os.unlink(path)

# The bar's items that open a pop-up are steps of the menu bar's keyboard
# (Gitea #519), in the order the bar draws them, between the menus and the
# window list: left of the window list the last of them opens; Shift-Tab and
# Tab go along them. An item whose press starts an app -- the
# clock -- is not one, so arriving at it never sets it off.
BARI = regfile("zz_open() { dt_baripop zz zzp 4 20; }\n"
               "zzp_popdraw() { console put \"$DT_POPR\" \"$DT_POPC\" ZZPOP; }\n"
               "dt_baritem zz ZZ zz_open\ndt_barikbd zz\n")
path = scratch("desktop-barkbd.hibr")
open(path, "w").write(fixture("%s. %s\n%sdt_open\n%s\ndt_run\ndt_close\n"
                      % (load(MOD), WM, BARI, ONE)))
t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.6)
t.keys([b"\x1b[21~", 0.3, b"\x1b[D", 0.3, b"\x1b[D", 0.4])
sc1 = t.screen()
t.keys([b"\x1b[Z", 0.4])
sc2 = t.screen()
t.quit(None, 0.5)
os.unlink(path)
check("left of the window list the keyboard reaches the bar's items, the "
      "notifications' pop-up first, and Shift-Tab goes on to the next",
      sc1.find("ZZPOP") is None and sc2.find("ZZPOP") is not None, (sc1, sc2))
sc, raw = run(ONE, feed=[b"\x03", b"\x1c", b"\x1a", b"\x1b[21~"])
check("ctrl-c, ctrl-\\ and ctrl-z are keys, not the end of the desktop",
      sc.find("Screen Saver") is not None and sc.status == 0, sc)
check("and Detach is on the hibr menu, dimmed when nothing holds it",
      sc.find("Detach") is not None, sc)

# Quit asks first: q used to end it on the spot, and one key too many
# landed there more than once.
path = scratch("desktop-quit.hibr")
open(path, "w").write(fixture("%s. %s\ndt_open\n%s\ndt_run\ndt_close\n"
                      % (load(MOD), WM, ONE)))
t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.6)
t.send(b"q", settle=0.4)
sc = t.screen()
check("q asks before quitting, rather than quitting on the spot",
      sc.find("Quit hibr?") is not None and not t.exited, sc)
t.send(b"n", settle=0.4)
sc = t.screen()
check("n cancels it, and the desktop is still there",
      sc.find("Quit hibr?") is None and
      sc.find("┤ Hello ├") is not None and not t.exited, sc)
t.quit(b"qy", 1.0)
check("and q then y still quits", t.exited, t.raw)
os.unlink(path)

# Quit has no key as the desktop ships, and a key that is itself a minus once
# normalised to no key at all, which matched it: `-` on the desktop opened
# "Quit hibr?" with Yes focused, so `-` and enter ended the session.
path = scratch("desktop-minus.hibr")
open(path, "w").write(fixture("%s. %s\nDT_KEYS[\"quit\"]=\ndt_open\n%s\ndt_run\ndt_close\n"
                      % (load(MOD), WM, ONE)))
t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.6)
t.send(b"-", settle=0.4)
sc = t.screen()
check("a minus is a key of its own, not every action left without one: no "
      "Quit box", sc.find("Quit hibr?") is None and not t.exited, sc)
t.quit(None, 0.5)
os.unlink(path)

# Yes and No on the confirm box are buttons: clickable, not just typeable.
path = scratch("desktop-confirmclick.hibr")
open(path, "w").write(fixture("%s. %s\ndt_open\n%s\ndt_run\ndt_close\n"
                      % (load(MOD), WM, ONE)))
t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.5)
t.send(b"q", settle=0.4)
sc = t.screen()
yes_pos = sc.find(" Yes ")
check("the confirm box's answers are buttons, each with a shadow under it",
      yes_pos is not None and sc.find(" No ") is not None and
      sc.at(yes_pos[0] + 1, yes_pos[1] + 2) == "▀", sc)
no_pos = sc.find(" No ")
t.send(press(no_pos[0], no_pos[1] + 1), settle=0.4)
sc = t.screen()
check("clicking No cancels the confirm box",
      sc.find("Quit hibr?") is None and not t.exited, sc)
t.send(b"q", settle=0.4)
sc = t.screen()
yes_pos = sc.find(" Yes ")
t.send(press(yes_pos[0], yes_pos[1] + 1), settle=0.4)
t.quit(None, 1.0)
check("and clicking Yes quits", t.exited, t.raw)
os.unlink(path)

# The keyboard moves between them: focus starts on Yes, so enter still
# means yes; tab or an arrow moves it to No, where enter cancels.
path = scratch("desktop-confirmkeys.hibr")
open(path, "w").write(fixture("%s. %s\ndt_open\n%s\ndt_run\ndt_close\n"
                      % (load(MOD), WM, ONE)))
t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.5)
t.send(b"q", settle=0.3)
t.send(b"\t", settle=0.3)
t.send(b"\r", settle=0.4)
sc = t.screen()
check("tab moves focus to No, and enter there cancels",
      sc.find("Quit hibr?") is None and not t.exited, sc)
t.send(b"q", settle=0.3)
t.send(b"\x1b[C", settle=0.3)
t.send(b"\x1b[D", settle=0.3)
t.quit(b"\r", 1.0)
check("right then left comes back to Yes, and enter quits", t.exited, t.raw)
os.unlink(path)

# The shadow is a setting of its own, on by default.
path = scratch("desktop-confirmflat.hibr")
open(path, "w").write(fixture("%s. %s\nDT_BTNSHADOW=0\ndt_open\n%s\ndt_run\n"
                      "dt_close\n" % (load(MOD), WM, ONE)))
t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.5)
t.send(b"q", settle=0.4)
sc = t.screen()
yes_pos = sc.find(" Yes ")
check("DT_BTNSHADOW=0 draws the buttons flat",
      yes_pos is not None and "▀" not in sc.row(yes_pos[0] + 1) and
      "▄" not in sc.row(yes_pos[0]), sc)
t.quit(b"y", 1.0)
os.unlink(path)

# Brackets draw each button as [label] on the face, the focused one in the
# accent, no fill; the width is the same, so nothing else moves.
path = scratch("desktop-confirmbrackets.hibr")
open(path, "w").write(fixture("%s. %s\nDT_DLGBTN=brackets\nDT_BTNSHADOW=0\n"
                      "dt_open\n%s\ndt_run\ndt_close\n" % (load(MOD), WM, ONE)))
t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.5)
t.send(b"q", settle=0.4)
sc = t.screen()
check("DT_DLGBTN=brackets draws [Yes] and [No]",
      sc.find("[Yes]") is not None and sc.find("[No]") is not None, sc)
t.quit(b"y", 1.0)
os.unlink(path)

import tempfile

# --- the hibr menu comes from folders of apps ---------------------------

UCONF = tempfile.mkdtemp(prefix="hibr-apps-")
os.makedirs(os.path.join(UCONF, "hibr", "apps"))
open(os.path.join(UCONF, "hibr", "apps", "hello.hibr"), "w").write(
    'dt_app hello "Hello" 6 20 once "☺"\n'
    'hello_draw() { console put -p "w$1" 1 1 "hi there"; }\n')
open(os.path.join(UCONF, "hibr", "apps", "calc.hibr"), "w").write(
    'dt_app calc "My Sums" 6 20 once "±"\n')
APPS = ('DT_APPDIRS+=("%s")\ndt_apps\n' % tree("programs/desktop/apps")
        + SYSAPPSRC)
# Calculator is in Applications > Accessories, which dt_apps finds by its
# own recursive scan -- and DT_SRC is one shared registry, so a user's own
# file, loaded first from the default DT_APPDIRS entry, still blocks the
# bundled one, the same as it always did.
SYSAPPS = SYSAPPSRC
# Applications is a submenu now, so a file of yours is listed inside it:
# F10 opens the hibr menu with Applications highlighted, and right opens
# it. The three fixed points are all inside that one menu -- Files, the
# file of yours, and Terminal -- because a system app like Task Manager is
# on the hibr menu itself and would be comparing two different lists.
MENU = [b"\x1b[21~", b"\x1b[B"]
# F10 highlights About This Computer, the hibr menu's first row; down moves
# to Applications (past the separator) and right opens it. A separate
# constant from MENU, which other checks use to press a letter on the hibr
# menu itself -- changing that one sent `c` into Applications and picked
# Calendar.
APPMENU = [b"\x1b[21~", b"\x1b[B", b"\x1b[C"]
# An older copy that wins its name over a newer one says so: a Terminal 1.0
# left in the machine's own scope ran for a month in place of the 1.8.3 the
# package shipped, and nothing said a word (the owner, 2026-11-13).
def shadowcheck():
    """One function, so a part can copy it whole (appslice)."""
    SHADOW = tempfile.mkdtemp(prefix="hibr-shadow-")
    os.makedirs(os.path.join(SHADOW, "hibr", "apps", "Accessories"))
    calc = open(tree("programs/desktop/apps/Accessories/calc.hibr")).read()
    calc = re.sub(r'^(app calc ".*") [0-9.]+$', r"\1 0.9", calc, count=1, flags=re.M)
    open(os.path.join(SHADOW, "hibr", "apps", "Accessories", "calc.hibr"), "w").write(calc)
    # Read before quitting: Quit's box clears the notes.
    shp = scratch("shadow.hibr")
    open(shp, "w").write(fixture("%s. %s\n%s\ndt_open\ndt_run\ndt_close\n" % (load(MOD), WM, APPS + SYSAPPS)))
    st = Term(shp, env={"DT_TICK": "60", "XDG_CONFIG_HOME": SHADOW, "DT_NOTEMS": "60000"},
              rows=ROWS, cols=COLS, settle=0.8)
    sc = st.until("calc 0.9")
    st.quit(b"qy", 1.0)
    # The note says where the copy is, so where it wraps moves with the
    # length of TMPDIR: "newer" may end one row and "1.0" begin the next,
    # with the window's border and the wallpaper between them.
    check("an older copy of an app running in place of a newer one is named, with where it is",
          "calc 0.9" in sc.text() and re.search(r"newer[\s\u2502\u00b7]+1\.0", sc.text()) is not None, sc)
    shutil.rmtree(SHADOW, True)


shadowcheck()
# A mouse's own extra buttons are shortcuts like any chord (Gitea #540):
# bound, back opens what it is bound to; unbound, it is never a click --
# it read as a left press before, so the back button clicked.
sc, _ = run("", feed=[press(10, 40, 128), release(10, 40, 128)],
            pre='DT_KEYS["menu"]="button8"')
check("a mouse's back button bound to a shortcut runs it",
      sc.find("About This Computer") is not None, sc)
sc, _ = run("", feed=[press(10, 40, 128 + 16 + 8 + 1), release(10, 40, 128 + 16 + 8 + 1)],
            pre='DT_KEYS["menu"]="ctrl-alt-button9"')
check("and forward with modifiers, as ctrl-alt-button9",
      sc.find("About This Computer") is not None, sc)
sc, _ = run("", feed=[press(0, 2, 128), release(0, 2, 128)])
sc2, _ = run("", feed=[press(0, 2), release(0, 2)])
check("an extra button bound to nothing is not a click: on the hibr menu's title it opens nothing",
      sc.find("About This Computer") is None and sc2.find("About This Computer") is not None,
      (sc, sc2))
# An app the catalogue installs carries its own translations as a part,
# lang/<app>.<code>.json, added to the desktop's own (0.99.523): its name is
# translated, its file cannot relabel one of the desktop's words, and it is
# never listed as a language.
def appowncheck():
    """One function, so a part can copy it whole (appslice)."""
    conf = tempfile.mkdtemp(prefix="hibr-applang-")
    os.makedirs(os.path.join(conf, "hibr", "apps"))
    os.makedirs(os.path.join(conf, "hibr", "lang"))
    open(os.path.join(conf, "hibr", "apps", "zz.hibr"), "w").write(
        'dt_app zz "Zebra Stripes" 6 20 once "Z"\n')
    open(os.path.join(conf, "hibr", "lang", "zz.xx.json"), "w").write(
        '{"language": "xx", "strings": {"Zebra Stripes": "ZEBRA-XX", "Quit": "QUIT-XX"}}\n')
    sc, _ = run("", feed=APPMENU, env={"XDG_CONFIG_HOME": conf, "DT_LANG": "xx"}, pre=APPS)
    check("an app's own translations, beside it, translate its name",
          sc.find("ZEBRA-XX") is not None, sc)
    check("and cannot relabel a word of the desktop's own",
          sc.find("QUIT-XX") is None and sc.find("\u27e6Quit") is not None, sc)
    shutil.rmtree(conf, True)


appowncheck()
# A library the catalogue installs (kind lib, 0.99.526) is read from the
# person's own folder like any other kind, before the apps that use it; and
# a file there named like one hibr ships is never read, which is what "a
# library has one home" protected (ADR 0045). Read where an app's code runs:
# in the app's own process, which loads the libraries its file calls into
# (ADR 0050) -- so the app here calls one of each, and says what it found.
def libcheck():
    """One function, so a part can copy it whole (appslice)."""
    conf = tempfile.mkdtemp(prefix="hibr-lib-")
    os.makedirs(os.path.join(conf, "hibr", "lib"))
    os.makedirs(os.path.join(conf, "hibr", "apps"))
    open(os.path.join(conf, "hibr", "lib", "zzcore.hibr"), "w").write(
        "ZZCORE_LIBDONE=1\nzzcore_said() { ret \"ZZCORE-LOADED\"; }\n")
    open(os.path.join(conf, "hibr", "lib", "pim.hibr"), "w").write(
        "PE_LIBDONE=1\nZZ_SHADOWED=1\npe_servers() { :; }\n")
    open(os.path.join(conf, "hibr", "apps", "zzlib.hibr"), "w").write(
        'dt_app zzlib "Libs" 6 40 once "Z"\n'
        'fn zzlib_draw(int id, int h, int w, int row, int col) {\n'
        '\tlocal t=no\n'
        '\tdt_has zzcore_said && t := zzcore_said\n'
        '\t[ -n "${ZZ_SHADOWED-}" ] && t="$t SHADOWED"\n'
        '\t[ -n "${PE_LIBDONE-}" ] || pe_servers\n'
        '\tconsole put -p "w$id" 1 1 "$t"\n'
        '}\n')
    sc, _ = run('dt_launch zzlib\n', env={"XDG_CONFIG_HOME": conf},
                pre=APPS)
    check("a library in the person's own folder is read, before the apps",
          sc.find("ZZCORE-LOADED") is not None, sc)
    check("and one named like a library hibr ships is not: hibr's own wins",
          sc.find("SHADOWED") is None and sc.find("ZZCORE-LOADED") is not None, sc)
    shutil.rmtree(conf, True)


libcheck()
sc, raw = run("", feed=APPMENU, env={"XDG_CONFIG_HOME": UCONF},
              pre=APPS + SYSAPPS)
menu = [sc.row(r)[:46] for r in range(2, 18)]
rows = [m for m in menu
        if "Hello" in m or "Files" in m or "Terminal" in m]
check("an app in your own folder is on the menu, in its sorted place",
      len(rows) == 3 and "Files" in rows[0] and "Hello" in rows[1] and
      "Terminal" in rows[2], sc)
check("and a file of yours replaces the bundled app of that name",
      sc.find("My Sums") is not None and sc.find("Calculator") is None, sc)
shutil.rmtree(UCONF, True)

NCONF = tempfile.mkdtemp(prefix="hibr-apps-nested-")
os.makedirs(os.path.join(NCONF, "hibr", "apps", "sub"))
open(os.path.join(NCONF, "hibr", "apps", "sub", "greet.hibr"), "w").write(
    'dt_app greet "Greetings" 6 20 once "☺"\n')
sc, _ = run("", feed=[b"\x1b[21~", b"\x1b[B", b"\x1b[C"],
            env={"XDG_CONFIG_HOME": NCONF}, pre="dt_apps\n")
check("an app in a subfolder becomes a submenu named after the folder",
      sc.find("sub") is not None and sc.find("Greetings") is None, sc)
# Applications, then sub, then the app: two levels of submenu, which is
# what the split made ordinary rather than exotic.
sc, _ = run("", feed=[b"\x1b[21~", b"\x1b[B", b"\x1b[C", b"\x1b[C"],
            env={"XDG_CONFIG_HOME": NCONF}, pre="dt_apps\n")
check("and descending into it finds the app",
      sc.find("Greetings") is not None, sc)
shutil.rmtree(NCONF, True)

# A folder sorts by its own name among the flat apps, not after all of
# them -- "games" belongs between "Files" and "Task Manager", not at the
# end. A synthetic "games" folder here, not the bundled Games one -- this
# checks the general sort, not that specific folder's own existence.
GCONF = tempfile.mkdtemp(prefix="hibr-apps-games-")
os.makedirs(os.path.join(GCONF, "hibr", "apps", "games"))
open(os.path.join(GCONF, "hibr", "apps", "games", "pong.hibr"), "w").write(
    'dt_app pong "Pong" 6 20\n')
sc, _ = run("", feed=[b"\x1b[21~", b"\x1b[B", b"\x1b[C"],
            env={"XDG_CONFIG_HOME": GCONF}, pre=APPS)
menu = [sc.row(r)[:46] for r in range(2, 18)]
rows = [m for m in menu
        if "Files" in m or "games" in m or "Terminal" in m]
check("a folder is interleaved by name, not appended after every app",
      len(rows) == 3 and "Files" in rows[0] and "games" in rows[1] and
      "Terminal" in rows[2], sc)
shutil.rmtree(GCONF, True)

# A system app is the desktop's own and says so by naming no folder at
# all: it is listed on the hibr menu itself, beside About This Computer,
# where everything else is inside Applications. That is the whole of the
# demarcation, so it is worth checking from both sides -- what is on the
# hibr menu, and what is not.
DACONF = tempfile.mkdtemp(prefix="hibr-apps-da-")
DASRC = APPS + SYSAPPS
sc, _ = run("", feed=[b"\x1b[21~"], env={"XDG_CONFIG_HOME": DACONF}, pre=DASRC)
check("a system app is on the hibr menu itself, an application is not",
      sc.find("Control Panel") is not None and
      sc.find("Task Manager") is not None and
      sc.find("Applications") is not None and
      sc.find("Terminal") is None and sc.find("Calculator") is None, sc)
sc2, _ = run("", feed=[b"\x1b[21~", b"\x1b[B", b"\x1b[C"],
             env={"XDG_CONFIG_HOME": DACONF}, pre=DASRC)
check("and Applications holds the rest, its folders among them by name",
      sc2.find("Accessories") is not None and sc2.find("Terminal") is not None
      and sc2.find("Office") is not None, sc2)
sc3, _ = run("", feed=[b"\x1b[21~", b"\x1b[B", b"\x1b[C", b"\x1b[C"],
             env={"XDG_CONFIG_HOME": DACONF}, pre=DASRC)
check("and Accessories lists Stickies and Puzzle two levels down",
      sc3.find("Stickies") is not None and sc3.find("Puzzle") is not None,
      sc3)
shutil.rmtree(DACONF, True)

# `/` in the hibr menu searches everything on it (Gitea #325): the apps in
# every folder, the desktop's own and its actions, each result with the
# folder it was found in. The screen is read before leaving, since every
# letter is text while the search has the keyboard -- the usual qy would
# be typed into it -- and escape twice then closes it for the quit.
SQCONF = tempfile.mkdtemp(prefix="hibr-menu-search-")


def sqrun(feed, click=None):
    path = "/tmp/hibr-desktop-sq-%d.hibr" % os.getpid()
    open(path, "w").write(fixture("%s. %s\n%s\ndt_open\n\ndt_run\ndt_close\n"
                          % (load(MOD), WM, DASRC)))
    t = Term(path, env={"DT_TICK": "60", "XDG_CONFIG_HOME": SQCONF},
             rows=ROWS, cols=COLS, settle=0.5)
    t.keys(feed)
    if click:
        at = t.screen().find(click)
        if at:
            t.keys([press(at[0], at[1] + 1), release(at[0], at[1] + 1)])
    sc = t.screen()
    t.keys([b"\x1b", b"\x1b", b"\x1b"])
    t.quit(b"qy", 1.2)
    os.unlink(path)
    return sc


F10 = b"\x1b[21~"
sc = sqrun([F10, b"/"])
foot = [r for r in range(ROWS) if sc.row(r)[:4] == "· / " or
        sc.row(r)[1:4] == " / "]
check("/ in the hibr menu opens a search on the menu's bottom row",
      foot != [] and sc.find("Calculator — Accessories") is not None,
      sc)
sc = sqrun([F10, b"/", b"c", b"a", b"l"])
check("what is typed narrows it, each result naming its folder",
      sc.find("Calculator — Accessories") is not None and
      sc.find("Calendar — Applications") is not None and
      sc.find("Clock") is None and sc.find("/ cal") is not None, sc)
sc = sqrun([F10, b"/", b"c", b"a", b"l", b"c", b"\r"])
check("enter opens the highlighted result",
      sc.find("┤ Calculator ├") is not None and
      sc.find("/ calc") is None, sc)
sc = sqrun([F10, b"/", b"c", b"o", b"n", b"t", b"r", b"o", b"l", b"\r"])
check("the desktop's own apps are found as well as the applications",
      sc.find("┤ Control Panel ├") is not None, sc)
sc = sqrun([F10, b"/", b"q"])
check("a letter is text in the search, not the item it would choose",
      sc.find("/ q") is not None and sc.find("Quit") is not None and
      sc.find("Lock Screen") is None, sc)
sc = sqrun([F10, b"/", b"z", b"z", b"q", b"\r"])
check("a query nothing matches says so, and enter there does nothing",
      sc.find("Nothing matches") is not None and
      sc.find("/ zzq") is not None, sc)
sc = sqrun([F10, b"/", b"c", b"a", b"l", b"c", b"\x1b"])
# And from the menu it went back to, `/` starts a new search with nothing
# left of the old query: on 0.99.276 the hibr menu is up at the end of the
# first run for the wrong reason, so the second is what tells them apart.
sc2 = sqrun([F10, b"/", b"c", b"a", b"l", b"c", b"\x1b", b"/", b"c", b"l",
             b"o"])
check("escape closes the search and goes back to the hibr menu",
      sc.find("Applications") is not None and
      sc.find("About This Computer") is not None and
      sc.find("/ calc") is None and sc2.find("/ clo") is not None and
      sc2.find("Clock — Accessories") is not None, sc2)
sc = sqrun([F10, b"/", b"c", b"a", b"l", b"x", b"\x7f"])
check("backspace edits the query",
      sc.find("Calculator — Accessories") is not None and
      sc.find("/ cal") is not None and sc.find("/ calx") is None, sc)
sc = sqrun([F10, b"/", b"c", b"a", b"l", b"e"], click="Calendar")
check("a click on a result opens it",
      sc.find("┤ Calendar ├") is not None, sc)
shutil.rmtree(SQCONF, True)

# --- the control strip ---------------------------------------------------
#
# One line of quick-toggle modules, each in its own brackets, drawn
# straight over everything else like the bar and the confirm box, not a
# DT[] window -- docked to a side and dragged up and down, hibr's own take
# rather than the bottom-only strip the real one was.

# The four modules the strip shipped with until Gitea #393, in a folder of
# their own: the strip's checks measure its geometry against exactly these,
# and the tree's own folder has gained the workspace switcher since.
def csmods():
    """The four modules in a folder of their own, made in one call so that a
    part of this suite run on its own (tests/appslice.py) makes it whole."""
    d = tempfile.mkdtemp(prefix="hibr-csmods-")
    for m in ("cursor", "shadow", "theme", "wallpaper"):
        shutil.copy(tree("programs/desktop/control-strip/%s.hibr" % m), d)
    return d


CSDIR = csmods()
CSSRC = 'CS_MODDIRS+=("%s")\ncs_modules\n' % CSDIR
# And the switcher with them, for its own checks.
CSWS = ('CS_MODDIRS+=("%s" "%s")\ncs_modules\n'
        % (CSDIR, tree("programs/desktop/control-strip")))


def csrun(feed=()):
    """Run the bare desktop with the strip loaded, its own config dir each
    time -- one check's collapse or drag must not be the next check's
    starting point, the same reason Control Panel's own tests each get one.
    """
    d = tempfile.mkdtemp(prefix="hibr-strip-")
    sc, _ = run("", feed=feed, env={"XDG_CONFIG_HOME": d}, pre=CSSRC)
    sc.conf = d
    return sc


def cssaved(sc):
    saved = os.path.join(sc.conf, "hibr", "desktop.json")
    return screen.conftext(saved)


sc = csrun()
arrow = sc.find("▸")
check("the strip docks left by default, roughly 80% down the screen",
      arrow is not None and arrow[0] > ROWS * 3 // 4, sc)
row = arrow[0]
STRIPROW = row
STRIPAT = []


def stripsc():
    """The strip drawn once, for a section that is not this one, which
    tests/appslice.py may run in a part of its own."""
    if not STRIPAT:
        STRIPAT.append(csrun())
    return STRIPAT[0]


def striprow():
    """The strip's row."""
    return stripsc().find("\u25b8")[0]


def stripcol(label):
    """The column a module's label starts at."""
    return stripsc().find(label)[1]

# A saved row is a preference, not a promise, the same as an icon's own
# saved spot -- pulled onto the primary every time it is read, never
# written back, so nothing is lost by a screen that is shorter for now.
sc2, _ = run("", env={"CS_YREL": "500"}, pre=CSSRC)
arrow2 = sc2.find("▸")
check("a saved position past the edge of the screen is pulled back onto it",
      arrow2 is not None and arrow2[0] == ROWS - 1, sc2)
# And it is the primary's own row, not the union's: at login the primary
# is alone at row 0 for a moment, then a display joins above it and it is
# at row 49 -- the strip kept as a row of the union was shifted and
# clamped through that, and a restart left it under the bar.
out = subprocess.run([screen.HIBR, "-c", '. %s\nCS_YREL=46\n'
    'DT_PRIMARY_ROW=49; DT_PRIMARY_H=49; a := cs_y\n'
    'DT_PRIMARY_ROW=0; DT_PRIMARY_H=20; b := cs_y\n'
    'DT_PRIMARY_ROW=49; DT_PRIMARY_H=49; c := cs_y\n'
    'echo "$a $b $c $CS_YREL"\n' % WM], capture_output=True, text=True).stdout
check("the strip keeps its place on the primary through a display joining above "
      "and a moment of a smaller screen", out.strip() == "95 19 95 46", out)
# cursor, shadow, theme, wallpaper: alphabetical file order, its own full
# name in each bracket rather than a single glyph nobody could read
# without already knowing what it meant -- verified as one exact string
# before any position derived from it is trusted for a click.
LABELS = "[Cursor][Shadow][Theme][Wallpaper]▸"
check("its four modules draw as one bracketed row, in file order, named",
      sc.row(row)[0:len(LABELS)] == LABELS, sc)
SHADOW_COL = sc.find("Shadow")[1]
CURSOR_COL = sc.find("Cursor")[1]
ARROW_COL = arrow[1]
shutil.rmtree(sc.conf, True)
# The order and the modules taken off, as the Control Strip pane's list
# leaves them (Gitea #396): named first, the rest in file order after.
sc2, _ = run("", env={"CS_ORDER": "wallpaper nosuch cursor",
                      "CS_HIDE": "theme"}, pre=CSSRC)
check("CS_ORDER puts the modules it names first and CS_HIDE takes one off",
      sc2.row(row).startswith("[Wallpaper][Cursor][Shadow]▸"),
      sc2.row(row))

sc = csrun([press(row, SHADOW_COL), release(row, SHADOW_COL)])
# Shadow is a plain toggle, drawn bold in the active colour when on and
# dimmed when off -- its own colour changes, not its text, and the screen
# model tracks characters, not colour, so this checks the saved setting.
check("a click toggles Shadow", "DT_SHADOW=0" in cssaved(sc), sc)
shutil.rmtree(sc.conf, True)

sc = csrun([press(row, CURSOR_COL), release(row, CURSOR_COL)])
check("clicking Cursor instead opens a dropdown of its three styles",
      sc.find("block") is not None and sc.find("underline") is not None and
      sc.find("bar") is not None, sc)
pick = sc.find("bar") or (0, 0)
shutil.rmtree(sc.conf, True)

sc = csrun([press(row, CURSOR_COL), release(row, CURSOR_COL),
            press(*pick), release(*pick)])
check("picking a value from it sets and saves the value",
      "DT_CURSOR=bar" in cssaved(sc), sc)
shutil.rmtree(sc.conf, True)

sc = csrun([press(row, ARROW_COL), release(row, ARROW_COL)])
check("a click on the arrow collapses the strip to its own tab",
      sc.row(row).startswith("▸") and "[" not in sc.row(row), sc)
shutil.rmtree(sc.conf, True)

# The kind (move vs resize) latches on the first drag event once away from
# the press, off whichever of dr/dc is bigger -- a small vertical step
# first, same as a real drag's first few pixels, keeps it "move" before
# the big horizontal jump that actually reaches the other side; jumping
# straight there reads as a sideways resize instead, since dc dwarfs dr in
# one single (row, col) jump the way it never does pixel by pixel.
sc = csrun([press(row, ARROW_COL), drag(row - 1, ARROW_COL),
            drag(15, 70), release(15, 70)])
# Right-docked, the arrow leads instead of trailing, flush against the
# screen's own right edge.
TAIL = "◂[Cursor][Shadow][Theme][Wallpaper]"
check("dragging the arrow across the screen re-docks it to the other side",
      sc.row(15)[-len(TAIL):] == TAIL, sc)
saved = os.path.join(sc.conf, "hibr", "desktop.json")
text = screen.conftext(saved)
check("the new side and position are saved",
      "CS_SIDE=right" in text and "CS_YREL=15" in text, text)
shutil.rmtree(sc.conf, True)

# Dragging the arrow sideways instead of up/down resizes it -- how many
# modules fit between the docked edge and the pointer, recomputed live
# from where the pointer actually is, not accumulated one drag event at a
# time. Shrunk to one module, the other three are still there to scroll to.
sc = csrun([press(row, ARROW_COL), drag(row, 5), release(row, 5)])
check("dragging the arrow sideways instead resizes it",
      sc.row(row)[0:9] == "[Cursor]▸", sc)
shutil.rmtree(sc.conf, True)

SHRINK = [press(row, ARROW_COL), drag(row, 5), release(row, 5)]

sc = csrun(SHRINK + [wheel(row, 1, up=False)])
check("the wheel over the strip scrolls to the next module",
      sc.row(row)[0:9] == "[Shadow]▸", sc)
shutil.rmtree(sc.conf, True)

# `[ "$act" = wheelup ] && cs_scroll -1 || cs_scroll 1` looked like an
# if/else but is not one: cs_scroll's own clamping ends in a test that is
# often false, so the `-1` call's own exit status re-triggered the `|| cs_scroll
# 1` right after it, leaving a wheel-up stuck whenever it actually had
# somewhere to go. Scroll to the far end, then back past every module.
sc = csrun(SHRINK + [wheel(row, 1, up=False)] * 4 + [wheel(row, 1, up=True)])
check("the wheel scrolls back too, not just forward",
      sc.row(row)[0:8] == "[Theme]▸", sc)
shutil.rmtree(sc.conf, True)

sc = csrun(SHRINK + [wheel(row, 1, up=False)] * 4 + [wheel(row, 1, up=True)] * 3)
check("scrolling all the way back reaches the first module again",
      sc.row(row)[0:9] == "[Cursor]▸", sc)
shutil.rmtree(sc.conf, True)

# With no mouse at all (or simply preferred), its own shortcut gives it
# attention instead --
# right still scrolls it, escape or the same shortcut again releases it.
sc = csrun(SHRINK + [b"\x1bs", b"\x1b[C"])
check("the strip's own shortcut scrolls it with no mouse involved",
      sc.row(row)[0:9] == "[Shadow]▸", sc)
shutil.rmtree(sc.conf, True)

sc = csrun(SHRINK + [b"\x1bs", b"\x1b", b"\x1b[C"])
check("escape releases it, so the same arrow goes back to being unhandled",
      sc.row(row)[0:9] == "[Cursor]▸", sc)
shutil.rmtree(sc.conf, True)

# The strip draws at absolute coordinates, after every window, so it is drawn
# over them -- and a window whose app offers no _dirty is redrawn every frame,
# which wipes the strip's cells. Gated, it put them back at most once a second:
# with one window under it the strip was there in 5 samples of 70, flashing
# back about every 620 ms, reported as "it blinks, and does not refresh
# properly" (Gitea #125). It draws every frame now.
#
# What this needs that a settled screenshot cannot give: frames happening
# continuously. An idle desktop barely draws, and the few frames it does are
# the wallpaper's own, which the old gate redrew on -- so the first probe for
# this, with the window there but nothing asking for frames, showed one state
# across every sample and looked perfectly healthy. The app asks for the next
# frame the way a focused terminal with a blinking cursor does.
CSWIN = ('spin_open() { return 0; }\n'
         'spin_draw() { console put -p "w$1" 1 1 "SPIN"; dt_want 30; return 0; }\n'
         'dt_app spin "Spin" 10 60 "" "" "" "" ""\n')
d = tempfile.mkdtemp(prefix="hibr-stripover-")
p = scratch("strip-over")
open(p, "w").write(fixture("%s. %s\n%s%s\ndt_open\ndt_new \"Spin\" 10 60 %d 2 spin\n"
                   "dt_run\ndt_close\n"
                   % (load(MOD), WM, CSSRC, CSWIN, STRIPROW - 5)))
t = Term(p, env={"DT_TICK": "60", "XDG_CONFIG_HOME": d}, rows=ROWS, cols=COLS,
         settle=1.0)
rows, pens = [], []
for _ in range(30):
    t.collect(0.04)
    s = t.screen()
    rows.append(s.row(STRIPROW)[0:len(LABELS)])
    pens.append(s.p[STRIPROW + 1][2])
t.quit(b"qy", 1.0)
os.unlink(p)
shutil.rmtree(d, True)
bad = [i for i, r in enumerate(rows) if r != LABELS]
check("a window over the strip does not take it off the screen between frames",
      not bad, "%d of %d samples missing it: %r" % (len(bad), len(rows),
                                                   rows[bad[0]] if bad else ""))
# Its shadow goes with it: console darken -s marks each cell it shades and any
# ordinary write clears that mark, so a strip that skipped a frame lost the
# shadow too. Drawn every frame, it is re-cast every frame -- and -s is what
# stops a shadow cast over a window's own face from darkening twice.
check("and its shadow is cast on every one of them, never twice over",
      len(set(pens)) == 1, set(pens))

# --- the wallpaper and the image viewer -----------------------------------
#
# img (mods/img) decodes a PNG and draws it as coloured half-blocks -- the
# desktop reads DT_WALLIMG the same way it already reads DT_GLYPH, and the
# desk accessory imgview is the only way to set one short of hand-editing
# the saved config. tests/img-2x2.png (red, green / blue, yellow, one pixel
# each) is the same fixture 830-img.t itself is recorded against.

IMGMOD = 'mod load %s\n' % tree("build/mods/img.so")
IMGFIX = tree("tests/img-2x2.png")
DASRC = ('DT_APPDIRS+=("%s")\ndt_apps\n' % tree("programs/desktop/apps")
         + 'DT_SYSDIRS+=("%s")\ndt_sysapps\n' % tree("programs/desktop/system"))

sc, raw = run("", env={"DT_WALLIMG": IMGFIX}, pre=IMGMOD)
check("a real image can be the desktop's own wallpaper",
      b"38;2;255;0;0" in raw and b"48;2;0;0;255" in raw, raw)

# The wallpaper's own Picture setting (Gitea #275): half blocks for the
# wallpaper while Pictures says pixels for everything else, on a terminal
# that could place pixels. The control is the same terminal and setting
# with the wallpaper following, which does place one.
WPIX = {"DT_WALLIMG": tree("tests/img-quad.jpg"), "DT_IMGMODE": "pixels",
        "HIBR_GFX": "kitty"}
sc, raw = run("", env=dict(WPIX, DT_WALLIMGMODE="half"), pre=IMGMOD,
              cell=(8, 16))
check("a wallpaper set to half blocks is drawn in half blocks while "
      "Pictures says pixels",
      b"a=T" not in raw and any("▀" in sc.row(r) for r in range(2, 20)),
      (raw.count(b"a=T"), sc.dump()))
sc, raw = run("", env=dict(WPIX, DT_WALLIMGMODE="follow"), pre=IMGMOD,
              cell=(8, 16))
check("and one that follows Pictures is drawn in pixels there",
      b"a=T" in raw, raw.count(b"a=T"))

# Over a picture of real pixels an icon has no background of its own by
# default, so the picture shows behind its glyph and name, their colours
# kept; Solid puts the wallpaper's colour back (Gitea #349). A selected
# icon keeps its highlight either way.
def iconcells(sc):
    h = sc.find("Home")
    if not h:
        return None, None
    g = next((c for c in range(h[1] - 2, h[1] + 8)
              if sc.at(h[0] - 1, c) not in (" ", "·")), None)
    return (h[0] - 1, g), (h[0], h[1])
sc, raw = run("", env=dict(WPIX, DT_WALLIMGMODE="follow"), pre=IMGMOD, cell=(8, 16))
gl, lb = iconcells(sc)
home = lb or (3, 72)
check("over a picture an icon's glyph and name have no background of their own",
      gl and gl[1] is not None and not sc.style(*gl)["bg"] and not sc.style(*lb)["bg"]
      and sc.style(*lb)["fg"], (gl, lb, gl and sc.style(*gl), lb and sc.style(*lb)))
sc, raw = run("", env=dict(WPIX, DT_WALLIMGMODE="follow", DT_ICONBG="solid"),
              pre=IMGMOD, cell=(8, 16))
gl, lb = iconcells(sc)
check("and with Icon Background Solid, the wallpaper's colour behind them",
      gl and gl[1] is not None and sc.style(*gl)["bg"] and sc.style(*lb)["bg"],
      (gl, lb, gl and sc.style(*gl)))
sc, raw = run("", env=dict(WPIX, DT_WALLIMGMODE="follow"), pre=IMGMOD, cell=(8, 16),
              feed=[press(home[0], home[1] + 1), release(home[0], home[1] + 1)])
gl, lb = iconcells(sc)
check("a selected icon keeps its highlight over the picture",
      lb and sc.style(*lb)["bg"], (lb, lb and sc.style(*lb), sc))
# Blit's own glyphs fit their cells, so the blank after an icon's glyph --
# for a Mac's fallback font (Gitea #345) -- is left out there, and the
# wallpaper's pattern runs on beside it.
sc, raw = run("", env={"DT_GLYPHSET": "blit", "DT_DISKS": "0"})
gl, lb = iconcells(sc)
check("with Blit's glyphs the wallpaper's pattern runs on beside an icon, no blank",
      gl and gl[1] is not None and sc.at(gl[0], gl[1] + 1) != " ", (gl, sc))

sc, raw = run("", env={"DT_WALLIMG": tree("tests/img-quad.jpg")}, pre=IMGMOD)
check("and so can a JPEG",
      sc.style(4, 10)["bg"] and sc.style(4, 10)["bg"].startswith("#f") and
      sc.style(20, 60)["bg"] and sc.style(20, 60)["bg"].startswith("#f"),
      (sc.style(4, 10), sc.style(20, 60), sc.dump()))

expect(r"^cannot open /does/not/exist\.png$")
sc, raw = run("", env={"DT_WALLIMG": "/does/not/exist.png"}, pre=IMGMOD)
check("an unusable wallpaper image falls back to the glyph instead",
      sc.row(2)[0:1] == "·", sc)

# DT_WALLMODE: stretch (the default, checked above already) ignores the
# image's own shape; scale fits it in keeping that shape, letterboxed;
# zoom fills the screen keeping it, cropped; center is its own native
# size, unscaled. img-wide.png is 40x4 -- very wide and short, so the
# three differ obviously against a 24x80 screen: scale letterboxes top
# and bottom, zoom covers every cell with no glyph left showing anywhere,
# and center sits at exactly 40 columns by 2 rows (sh/2, img draw's own
# half-block doubling), centred.
WIDEFIX = tree("tests/img-wide.png")

sc, raw = run("", env={"DT_WALLIMG": WIDEFIX, "DT_WALLMODE": "scale"},
              pre=IMGMOD)
check("scale fits the image within the screen, letterboxed",
      "·" in sc.row(2) and "·" not in sc.row(11) and
      sc.at(11, 0) != "·" and sc.at(11, 79) != "·", sc)

sc, raw = run("", env={"DT_WALLIMG": WIDEFIX, "DT_WALLMODE": "zoom"},
              pre=IMGMOD)
check("zoom fills the screen, cropped, with no glyph left showing",
      sc.text().count("·") == 0, sc)

sc, raw = run("", env={"DT_WALLIMG": WIDEFIX, "DT_WALLMODE": "center"},
              pre=IMGMOD)
check("center sits at the image's own native size, unscaled, centred",
      sc.at(11, 19) == "·" and sc.at(11, 20) != "·" and
      sc.at(11, 59) != "·" and sc.at(11, 60) == "·" and
      sc.at(10, 20) == "·" and sc.at(13, 20) == "·", sc)

sc, raw = run('dt_launch imgview "%s"' % IMGFIX, pre=IMGMOD + DASRC)
check("the image viewer opens with a picture and draws it",
      sc.find("Image Viewer") is not None and
      b"38;2;255;0;0" in raw and b"48;2;0;0;255" in raw, sc)

sc, raw = run("dt_launch imgview", pre=IMGMOD + DASRC)
check("opened with no picture, it says so instead of showing nothing",
      sc.find("Drop a picture here") is not None, sc)

# By the keyboard rather than by a column worked out from the bar: the order
# is File, Edit, the app's own, Window in every app and tests/540-examples.t
# holds it, so three rights is the app's own menu wherever its title falls
# (Gitea #120).
WCONF = tempfile.mkdtemp(prefix="hibr-imgview-")
sc, raw = run('dt_launch imgview "%s"' % IMGFIX,
              feed=[b"\x1b[21~", b"\x1b[C", b"\x1b[C", b"\x1b[C", b"w"],
              env={"XDG_CONFIG_HOME": WCONF}, pre=IMGMOD + DASRC)
saved = os.path.join(WCONF, "hibr", "desktop.json")
text = screen.conftext(saved)
check("Set as Wallpaper on its own Image menu sets and saves DT_WALLIMG",
      ("DT_WALLIMG=%s" % IMGFIX) in text, text)
shutil.rmtree(WCONF, True)

# Control Panel is a system app, so it is on the hibr menu itself and `o`
# launches it from there -- c went to Clipboard and t to Task Manager once
# the desktop's own apps were listed together. Files is an application, a
# key deeper inside Applications. Neither check was ever about which app it
# launches, only about `once` and `many`.
LAUNCH = MENU + [b"o"]
sc, raw = run("", feed=LAUNCH + LAUNCH, pre=APPS)
check("an app declared hidden is not offered on the menu -- Mail's New Message",
      sc.text().count("┤ Control Panel ├") == 1 and "┤ New Message ├" not in sc.text(), sc)
check("an app declared once opens one window, however often launched",
      sc.text().count("┤ Control Panel ├") == 1, sc)
LAUNCH = APPMENU + [b"f"]
sc, raw = run("", feed=LAUNCH + LAUNCH, pre=APPS)
check("and one that is not opens another window each time",
      sc.text().count("┤ Files [") == 2, sc)

sc, _ = run("", feed=[press(0, 2), b"a"], pre=APPS)
check("About This Computer opens a window with the machine's own numbers",
      sc.find("┤ About This Computer ├") is not None and
      sc.find("CPU") is not None and sc.find("MEM") is not None and
      sc.find("%") is not None, sc)
check("and it has no maximise button, being a fixed size",
      sc.find("┤_ x├") is not None, sc)
# The versions are under the box since 0.99.113, asked for as "can we move
# the hibr desktop version till the end, under the scrollable box": what
# the machine is reads first, and what this desktop is -- which changes
# once a release rather than once a machine -- is the footer, on one line
# with hibr's own version and the module ABI.
# Three rows, not one: one line of all of it is 48 characters and a
# 50-column About window has 47 to draw in, so "module ABI 16" was the part
# the pane clipped.
# The desktop is hui since 0.99.361 -- the hibr user interface, and a
# hybrid one -- named with both meanings, then hibr's own two lines.
dpos = sc.find("HUI v")
check("and shows hui's own version and what its name stands for, above "
      "hibr's",
      dpos is not None and
      "Hybrid User Interface" in sc.row(dpos[0] + 1) and
      "Highly Intuitive Bash-like Runtime" in sc.row(dpos[0] + 2) and
      "hibr v" in sc.row(dpos[0] + 3) and
      "module ABI" in sc.row(dpos[0] + 3), sc)
check("and says so under the box rather than over it, where what the "
      "machine is now reads first",
      dpos is not None and dpos[0] > sc.find("OS: ")[0], sc)
# Since 0.99.115 (Gitea #139) the three facts this machine answers for
# itself are *pinned* above the box, in the order they were asked for --
# "can we move it so hostname, uptime, users ... then the scroll box
# sysinfo" -- rather than being its first rows, which is where scrolling
# used to take them. Three consecutive rows, and the box below them: do
# not look for "This Computer" here, which is the window's own title and
# made this check pass whatever the list held.
hp = sc.find("Hostname: ")
check("what it opens on is the machine's own three facts, pinned in order "
      "above the box",
      hp is not None and sc.find("Uptime: ") == (hp[0] + 1, hp[1])
      and sc.find("Users: ") == (hp[0] + 2, hp[1])
      and sc.find("OS: ")[0] > hp[0] + 2, sc)
# Three headed sections (Gitea #130): the box was one undifferentiated
# column with This Terminal the only heading in it, so nothing but the
# order said whether a line was about the machine or about the desktop
# running on it. "This Computer" is the *first row of the box* here --
# the window's own title holds those words too, which is what made the
# pinned-facts check above pass whatever the list held, so this one is
# anchored on the row below the pinned three rather than on the text
# being anywhere on the screen.
check("the box opens on a This Computer heading, the machine's own facts "
      "under it",
      "This Computer" in sc.row(hp[0] + 3)
      and sc.find("OS: ")[0] > hp[0] + 3, sc)
# mods/sysinfo's own block, logo and all -- the OS, the architecture, the
# processor, the memory, the disk and the load, none of which this app knows
# how to find and all of which belong in an About box.
# A box this size shows twelve of its own lines at a time, which is why it
# has bars: the sysinfo block is read a page at a time rather than all at
# once in a window as tall as its content (0.99.109).
mid, _ = run("", feed=[press(0, 2), b"a", b"\x1b[6~"], pre=APPS)
# OS and Arch are on the first screen; the processor is not, since 0.99.127
# gave the box its This Computer heading and that cost it a row -- which is
# what the bars are for, and what the page-further-on check below reads.
check("and sysinfo's own block is in it, picture and all",
      sc.find("OS: ") is not None and sc.find("Arch: ") is not None, sc)
# The picture is the *machine's* since 0.99.115 (Gitea #139) -- Debian's
# here, something else on a Mac -- so there is no glyph to look for. What
# can be asserted anywhere is that something is drawn to the left of the
# facts and that it is in a colour of its own: sysinfo says the style of
# every character and dt_putruns draws each run with a pen, which is the
# whole of what "in colour" means here.
r, c = sc.find("OS: ")
art = [sc.style(r, x)["fg"] for x in range(2, c)
       if sc.at(r, x) not in (" ", "\u00b7")]
check("and the machine's own picture beside them, in a colour of its own",
      art and any(f not in (None, INK) for f in art), (art, sc))
# And a section for what it is drawing on, which is the other half of what
# decides what the desktop can do (Gitea #121). Each line is something the
# desktop can ask rather than guess -- the harness's terminal says nothing
# about a cell, so there are no pixels to report and it says so.
sc, _ = run("", feed=[press(0, 2), b"a", b"\x1b[F"], pre=APPS)
check("and a This Terminal section: size, pictures, colour, mouse and hold",
      sc.find("This Terminal") is not None and
      sc.find("Size: 24 x 80 cells") is not None and
      sc.find("Pictures: blocks only") is not None and
      sc.find("Colour: 24-bit sent") is not None and
      sc.find("Mouse: clicks and drags") is not None and
      sc.find("Held: no") is not None, sc)
# And This Desktop between the two, holding what only the desktop knows:
# how many windows are open, which workspace this is, how many apps it
# offers. A page and two rows in, which is where it falls in a 20-row
# window since 0.99.361 gave hui's name a row of its own under the box.
mid2, _ = run("", feed=[press(0, 2), b"a", b"\x1b[6~", b"\x1b[B", b"\x1b[B"],
              pre=APPS)
check("and a This Desktop section a page in: its windows, its workspace "
      "and its apps",
      mid2.find("This Desktop") is not None and
      mid2.find("Windows: 1 open") is not None and
      mid2.find("Workspace: 1 of 3") is not None and
      re.search(r"Apps: \d+ available", mid2.text()) is not None, mid2)
check("and invents no pixels when the terminal has not said what a cell is",
      "0 x 0" not in sc.text() and "0 by 0" not in sc.text(), sc)
check("and a page further on, the processor, the disk and the load",
      mid.find("CPU: ") is not None and mid.find("Disk: ") is not None
      and mid.find("Load: ") is not None, mid)
sc, _ = run('dt_new "About This Computer" 12 48 6 10 about', pre=APPS)
check("a short About window scrolls, with a bar to say so",
      sc.find("Hostname:") is not None and sc.find("Held:") is None
      and "█" in sc.text(), sc)
flat, _ = run('dt_new "About This Computer" 16 48 4 10 about', pre=APPS)
sc, _ = run('dt_new "About This Computer" 16 48 4 10 about',
            feed=[wheel(10, 20, up=False)] * 3, pre=APPS)
# Since 0.99.115 the hostname, the uptime and who is in are pinned above
# the box rather than being its first rows -- "can we move it so hostname,
# uptime, users ... then the scroll box sysinfo" -- so the wheel moves
# sysinfo's block under them and they stay where they are, as do the
# meters. What says the box actually moved is a line that was in it going.
check("and the wheel moves the box, the pinned facts and the meters "
      "staying where they are",
      sc.find("Hostname:") is not None and sc.find("CPU") is not None
      and flat.find("OS: ") is not None and sc.find("OS: ") is None,
      (flat, sc))

# 0.99.105 sized this window to its own content so that nothing would be
# below the fold, which is also how to guarantee a scrollbar is never seen:
# a window the size of what it holds has nothing to scroll. It is a box
# again, and what it shows is both longer and wider than the box -- so
# there is a bar down the side and another along the foot of the list, and
# the arrows use them. Reported as "make the about box smaller, I want to
# see the scroll bars both vertical and horizontal".
sc, _ = run("", feed=[press(0, 2), b"a"], pre=APPS)
# Kept under a name of its own as well: the mouse checks further down take
# a coordinate from this window, and reading it out of whichever `sc` is
# current couples them to every run added in between.
aboutbase = sc
hbar = [r for r in range(sc.rows) if "──" in sc.row(r)
        and not any(g in sc.row(r) for g in "┌┐└┘┤├")]
check("About is a box rather than a wall, with a bar along the foot of its "
      "list as well as down its side",
      len(hbar) == 1 and "█" in sc.row(hbar[0]) and
      ("█│" in sc.text() or "││" in sc.text()), (hbar, sc))
wide, _ = run("", feed=[press(0, 2), b"a"] + [b"\x1b[C"] * 5, pre=APPS)
# The pinned facts do not scroll sideways -- none of them is wider than the
# window and the offset belongs to the picture -- so what has to move is a
# row of the box, and the column the facts are in must not.
r0, c0 = aboutbase.find("OS: ")
check("and the arrows scroll the box sideways, the pinned facts and the "
      "versions staying put",
      wide.find("OS: ") is not None and wide.find("OS: ")[1] < c0
      and wide.find("Hostname: ") == aboutbase.find("Hostname: ")
      and wide.find("hibr v") is not None, (sc, wide))

# The picture's second tone, which nothing on this machine draws: only the
# cix art carries a \002 mark, so a Debian or a Mac About box has one tone
# in it and the warm one would ship untested. dt_putruns is handed a run
# list of its own instead -- which is also the whole contract between a
# module and an app, written out: a letter and how many characters it
# covers, the line covered exactly.
# The pens are About's own mapping, written out: the window here is an app
# of a fixture file, in a process of its own, where About's code is not.
tone, _ = run('fn runs_draw(id, h, w, row, col) {\n'
              '  local p="else=$DT_INK a=$DT_INFO b=$DT_WARN h=$DT_INFO:bold k=$DT_INK:bold"\n'
              '  dt_putruns "$id" 1 2 "coolwarmplain" "a:4 b:4 .:5" 0 20 '
              '"$DT_FACE" "$p"\n'
              '}\n'
              'dt_new "Runs" 6 30 2 4 runs', pre=APPS)
r, c = tone.find("coolwarmplain")
check("dt_putruns draws each run in a pen of its own: the cool tone, the "
      "warm one, and ordinary ink",
      tone.style(r, c)["fg"] == INFO and tone.style(r, c + 4)["fg"] == WARN
      and tone.style(r, c + 8)["fg"] == INK, tone)

# A window that offers a _dirty can be left undrawn, and the oracle for one
# is the same as for every other saving in this desktop: one session, two
# frames of it, the second drawn with the skipping turned off from inside,
# compared cell for cell -- pens as well as glyphs, since this window's
# whole point is that it has more than one pen in it. It compared two
# sessions, and two desktops settle at their own pace: it
# failed two gates in about twenty-five and never on demand, with a filter
# over the bar, the meters and the uptime admitting that the two runs were
# at different moments (Gitea #177).
#
# What changes on its own is pinned rather than filtered: the clock is a
# format with no field, the readings are taken once for the whole run
# (AB_SLOWMS), and the uptime and who is in are a stand-in's, since each is
# read again on any frame About is drawn and a minute turning would be a
# difference the dirty flag is entitled to. The window that takes the keys
# sits beside About, not over it, so About is left alone because it said it
# was clean. Its S scrolls About's box sideways through about_scroll, the
# callback a dragged scrollbar calls -- from outside About, with no key to
# it and nothing raised, since either would draw it whole anyway and a
# _dirty that missed the change would pass unseen (it did, the first time
# this was written with About's own arrow keys and a click to focus). And
# every time About is left alone it says so in a file, so a run in which it
# never was cannot pass.
abmark = scratch("about-left.txt")
abdo = scratch("about-do")
open(abmark, "w").write("0\n")
abp = scratch("about-oracle.hibr")
# About is the real one, in its own process (ADR 0050): the desktop's own
# session code -- a ticker -- forces a frame or scrolls About's box through
# the seam, as a dragged scrollbar does (dt_appfn about about_scroll), and
# writes how many frames About was left alone (DT_STAT, by the desktop's
# own dt_clean), so a run in which it never was cannot pass. The window
# that takes the keys is a bare one beside it, so About keeps no focus.
open(abp, "w").write(
    "%s. %s\n%s\nDT_STATON=1\ndt_open\n" % (load(MOD), WM, APPS) +
    'abo_tick() {\n'
    '\tlocal d\n'
    '\tif [ -f ' + abdo + ' ]; then\n'
    '\t\tread -r d < ' + abdo + '; command rm -f ' + abdo + '\n'
    '\t\tcase $d in F) DT_FORCEDRAW=1 ;; S) dt_appfn about about_scroll "$ABOID" side 3 ;; esac\n'
    '\tfi\n'
    '\techo "${DT_STAT["y:about:left"]:-0}" > ' + abmark + '\n'
    '}\n'
    'dt_ticker abo_tick\n'
    'ABOID := dt_new "About This Computer" 20 52 2 4 about\n'
    'dt_new "Keys" 5 16 2 62\n'
    "dt_run\ndt_close\n")
abt = Term(abp, env={"DT_TICK": "60", "DT_BARTIME": "hibr",
                     "AB_SLOWMS": "600000"}, rows=ROWS, cols=COLS, settle=0.6)
if not abt.idle:
    abt.idle = abt.until_idle(8 * slow.by(4))
abt.keys([0.3])
left0 = int(open(abmark).read().split()[0])
open(abdo, "w").write("S\n")
abt.keys([b"z", 0.3, b"z", 0.3, b"z"])
plain = orsettled(abt)
left = int(open(abmark).read().split()[0]) - left0
open(abdo, "w").write("F\n")
abt.keys([b"z", 0.4, b"z", 0.4, b"z"])
forced = orsettled(abt)
abt.quit(b"qy", 1.2)
os.unlink(abp)
os.unlink(abmark)
diff = [(r, c, plain.at(r, c), forced.at(r, c)) for r in range(plain.rows)
        for c in range(plain.cols)
        if plain.at(r, c) != forced.at(r, c)
        or plain.style(r, c) != forced.style(r, c)]
check("and About with its own _dirty draws what a forced redraw would",
      left > 0 and not diff and plain.find("Hostname: ") is not None,
      ("left alone %d times" % left, "snapshots never settled: %d"
       % len(ORUNSETTLED), diff[:12], plain, forced))
# And the other half of offering a _dirty: about_draw is where
# dt_want "$AB_SLOWMS" lives, so a frame About is skipped on has to ask for
# the next one from the dirty check instead -- otherwise nothing re-arms,
# and About's own readings wait for whatever else happens to wake the
# desktop, which in a real session is the bar's clock a minute later. The
# trap CLAUDE.md names in as many words: before gating any drawing, look
# for what asks for the next frame from inside it.
#
# Checked on DT_WANT rather than by counting frames. The harness's own
# desktop has other things that wake it -- the icons' mount rescan every
# five seconds, among them -- so a frame count cannot tell About's request
# from theirs: measured, the version with no re-arm at all drew 1 and 2
# frames in three idle seconds, against 1 for the version with it. A test
# that cannot tell the two apart is not a test.
out = scratch("about-want.txt")
# A name of its own: the mouse checks below take a coordinate from `sc`,
# and this session's window is at a place of its own -- clobbering it sent
# the wheel outside the window the next run opened, which failed the gate
# and passed every run alone.
# In its own process About's request for its next reading is its own
# (ADR 0050), so it is checked from outside, as the contract it is: with
# nothing else happening, a window About is left alone on still shows a
# fresh reading every AB_SLOWMS -- the desktop draws it for new cells from
# About's process, counted by the desktop's own dt_clean.
want, _ = run('DT_STATON=1\n'
              'id := dt_new "About This Computer" 20 52 2 4 about\n'
              'ab_count() { echo "${DT_STAT["y:about:cells"]:-0} ${DT_STAT["y:about:left"]:-0}" > ' + out + '; }\n'
              'dt_ticker ab_count\n', feed=[3.5], pre=APPS,
              env={"AB_SLOWMS": "500"})
got = open(out).read().strip() if os.path.exists(out) else "(nothing written)"
if os.path.exists(out):
    os.unlink(out)
bits = got.split()
check("a frame About is skipped on still asks for its own next one, which "
      "_draw would have done",
      len(bits) == 2 and int(bits[0]) >= 3, got)
# And the mouse, which is what was asked for: a wheel that tilts (buttons
# 66 and 67), a trackpad's horizontal swipe, or shift with an ordinary
# wheel -- reported as "the scrollable box is not scrollable using the
# mouse, only keys". The wheel did scroll it up and down; sideways there
# was no way in at all, and the console read 66 and 67 as up and down.
hpos = aboutbase.find("OS: ")
mw, _ = run("", feed=[press(0, 2), b"a"] +
            [wheel(hpos[0], hpos[1] + 2, side="right")] * 3, pre=APPS)
sw, _ = run("", feed=[press(0, 2), b"a"] +
            [wheel(hpos[0], hpos[1] + 2, up=False, shift=True)] * 3, pre=APPS)
check("and so does the mouse: a sideways wheel, and shift with an "
      "ordinary one, both reach the horizontal bar",
      mw.find("OS: ") is not None and mw.find("OS: ")[1] < hpos[1] and
      sw.find("OS: ") is not None and sw.find("OS: ")[1] < hpos[1] and
      mw.find("Hostname: ") == aboutbase.find("Hostname: ") and
      mw.find("hibr v") is not None, (mw, sw))

# Clock is a desk accessory now, not in programs/desktop/apps -- the bar's own
# click handler only asks dt_has clock_draw, so it works regardless of
# which loader found it, but the test has to load it from where it is.
sc, _ = run("", feed=[press(0, 63)],
            pre=APPS + SYSAPPS)
check("clicking the clock in the bar opens the Clock app",
      sc.find("┤ Clock ├") is not None, sc)

# The Window menu's own Zoom, Hide and Close, from a title bar's right-click:
# the same items the menu bar's Window menu holds, and letters choose them
# once it is open.
sc, _ = run(ONE, [press(6, 20, 2), b"z"])
top = sc.find("┤ Hello ├")
check("Zoom from the Window menu fills the screen with the window",
      top is not None and top[0] < 6 and sc.g[6][10] != "┌", sc)
# Zoom and the snaps act on the display the window is on (Gitea #286). Two
# displays side by side, forty columns each, the primary on the left, set
# after dt_open has read the one real terminal; the window stands on the
# right one. Zoom fills that display alone, from its top row, since only
# the primary has a bar -- or every display, under Zoom Fills: every.
TWOD = ('DT_DISPLAYS=("0 0 24 40 self" "0 40 24 40 self")\n'
        'DT_DISPNAMES=(a b)\nDT_PRIMARY_COL=0\nDT_PRIMARY_W=40\n'
        'DT_PRIMARY_ROW=0\nDT_PRIMARY_H=24\n'
        'dt_new "Hello" 8 20 6 50\n')
sc, _ = run(TWOD, [press(6, 60, 2), b"z"])
check("Zoom fills the display the window is on, not both",
      sc.g[0][40] == "┌" and sc.g[0][79] == "┐" and
      sc.find("┤ Hello ├") is not None and sc.find("┤ Hello ├")[1] > 40, sc)
sc, _ = run(TWOD, [press(6, 60, 2), b"z"], pre="DT_ZOOMFILL=every")
check("and with Zoom Fills at every display, it fills both, below the bar",
      sc.g[1][0] == "┌" and sc.g[1][79] == "┐", sc)
sc, _ = run(TWOD + 'dt_snap "$DT_FOCUS" left\n')
check("snapping to the left takes the left half of the window's own display",
      sc.g[0][40] == "┌" and sc.g[0][59] == "┐" and sc.g[0][60] != "─", sc)
# A window may stand at the top row of a display with no menu bar: every
# clamp said row 1 for every display, so beside the primary that row was
# out of reach by a move, a drag or a corner. Only the bar's own row --
# the primary's top, within the primary's columns -- keeps a window off.
# The search opens on the display the pointer was last on (Control Panel >
# Search > Opens On), or the main one.
sc = runlive(TWOD, [press(6, 60), release(6, 60), 0.3, SSP, 0.4])
at = sc.find("Type to search")
check("the search opens on the display the pointer is on",
      at is not None and at[1] > 40, sc)
sc = runlive(TWOD, [press(6, 60), release(6, 60), 0.3, SSP, 0.4], pre="DT_SEARCHAT=main")
at = sc.find("Type to search")
check("and with Opens On at Main Display, on the main one",
      at is not None and at[1] < 40, sc)
sc, _ = run(TWOD + 'dt_move "$DT_FOCUS" 0 50\n')
check("a window moves to the top row of a display with no menu bar",
      sc.g[0][50] == "┌" and sc.find("┤ Hello ├") is not None and
      sc.find("┤ Hello ├")[0] == 0, sc)
sc, _ = run(TWOD, [press(6, 58), drag(3, 58), drag(0, 58), release(0, 58)])
check("and a window dragged by its title bar goes there too",
      sc.find("┤ Hello ├") is not None and
      sc.find("┤ Hello ├")[0] == 0, sc)
sc, _ = run(TWOD + 'dt_move "$DT_FOCUS" 0 5\n')
check("while on the primary it still stops below the bar",
      sc.find("┤ Hello ├") is not None and
      sc.find("┤ Hello ├")[0] == 1 and sc.g[0][5] != "┌", sc)
# A confirm opens where it belongs (Gitea #390): over the window that
# asked, on that window's display -- the right one here -- and the
# desktop's own questions on the primary, whatever has focus.
def confirmshot(session):
    """The screen with a confirm up: taken before the harness's own `qy`,
    whose q would cancel it."""
    path = scratch("confirmat.hibr")
    open(path, "w").write(fixture("%s. %s\ndt_open\n%s\ndt_run\ndt_close\n"
                          % (load(MOD), WM, session)))
    t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.5)
    t.keys([0.3])
    sc = t.screen()
    t.quit(b"nqy", 1.2)
    return sc


def confirmat():
    sc = confirmshot(TWOD + 'dt_confirm "Delete this note?" true\n')
    at = sc.find("Delete this note?")
    check("a window's confirm opens on that window's display",
          at is not None and at[1] > 40, sc)
    sc = confirmshot(TWOD + 'dt_confirm "Quit hibr?" true desktop\n')
    at = sc.find("Quit hibr?")
    check("and the desktop's own on the primary, though a window elsewhere "
          "has focus", at is not None and at[1] < 40, sc)


confirmat()

# A long question is wrapped and the box grows to hold it (longwire's
# report): every word is on the screen, on more than one row, and the box
# casts the windows' own shadow along its bottom (#102).
LONGQ = ("Delete the profile Office and everything it remembers about the "
         "line, its routes and its name servers, for good?")
sc = confirmshot('dt_new "Hello" 8 20 2 2\ndt_confirm "%s" true desktop\n' % LONGQ)
first, last = sc.find("Delete the profile"), sc.find("for good?")
yes = sc.find(" Yes ")
check("a long question is wrapped onto more rows, every word of it shown",
      first is not None and last is not None and last[0] > first[0], sc)
check("and the confirm box casts the windows' shadow under its bottom edge",
      yes is not None and
      (sc.g[yes[0] + 3][yes[1]], sc.p[yes[0] + 3][yes[1]]) !=
      (sc.g[yes[0] + 3][0], sc.p[yes[0] + 3][0]), sc)
# One drawer for everything drawn as a window (#102): the confirm box's
# title bar is a focused window's, cell for cell -- glyph and pen -- under
# a filled title bar with no frame and under a line one with a frame.
def barmatch(pre):
    sc = confirmshot(pre + 'dt_new "Hello" 8 20 2 2\n'
                     'dt_confirm "Delete this?" true desktop\n')
    at = sc.find(" Confirm ")
    if at is None:
        return False, sc
    # The cell just left of each title is the bar's own; Hello's window is
    # focused, so both are drawn in the focused title's colour.
    hl = sc.find(" Hello ")
    if hl is None:
        return False, sc
    a, b = (at[0], at[1] - 1), (hl[0], hl[1] - 1)
    return (sc.g[a[0]][a[1]] == sc.g[b[0]][b[1]] and
            sc.p[a[0]][a[1]] == sc.p[b[0]][b[1]]), sc
ok, sc = barmatch('DT_FRAME=none\nDT_TITLEBAR=solid\n')
check("the confirm box's title bar is a window's, with no frame and a solid bar", ok, sc)
ok, sc = barmatch('DT_FRAME=double\nDT_TITLEBAR=line\n')
check("and with a double frame and a line title bar", ok, sc)

# A prompt's hint is wrapped too, and the prompt grows to hold it.
sc, _ = run('fn hint_got(v, int id) { return 0; }\n'
            'dt_ask "Routes" "Networks" "" hint_got "networks to reach through '
            'the gateway, like 192.168.150.0/24 10.20.0.0/16, separated by commas '
            'or spaces; empty for none"\n')
first, last = sc.find("networks to reach"), sc.find("empty for none")
check("a prompt's long hint is wrapped onto more rows, every word shown",
      first is not None and last is not None and last[0] > first[0], sc)


# A window deleted from inside a frame (Gitea #408): Boxer closed a finished
# game's window with dt_del from its _dirty, the frame went on drawing from
# a record that had gone, and a panel was drawn with an empty row. dt_del
# from inside dt_draw now closes it once the frame is drawn. What fails
# against the old code is the suite's own "no session printed a shell
# error": the frame went on to draw into the pane that had gone.
def delindraw():
    sc, _ = run('gone_draw() { console put -p "w$1" 1 1 "here"; dt_del "$1"; }\n'
                'dt_new "Gone" 8 30 6 10 gone\n'
                'dt_new "Stays" 6 24 15 44\n', [0.6])
    check("a window that deletes itself while being drawn is closed after the "
          "frame, and the desktop goes on",
          sc.find("Gone") is None and sc.find("Stays") is not None, sc)


delindraw()
# A right-click menu stays on the display it was opened on (Gitea #287).
# It was kept inside the primary's rows whatever display the pointer was
# on, so on a display stacked below the primary it was pushed up onto the
# primary. The primary here is eight rows on top, the other sixteen below.
STACKD = ('DT_DISPLAYS=("0 0 8 80 self" "8 0 16 80 self")\n'
          'DT_DISPNAMES=(a b)\nDT_PRIMARY_COL=0\nDT_PRIMARY_W=80\n'
          'DT_PRIMARY_ROW=0\nDT_PRIMARY_H=8\n')
sc, _ = run(STACKD, [press(9, 40, 2)])
check("a right-click on a display below the primary opens its menu there, "
      "at the pointer",
      sc.find("Arrange Icons") == (9, 42), sc)
# The bar is above everything (Gitea #293), here on a primary with a
# display stacked *above* it, so the bar is at row 8 with a display's worth
# of room over it. A window filling that display cast its shadow on the bar,
# and one dragged across it drew over it. Row 8, glyphs and pens, must be
# exactly what it is with the same window somewhere else; the clock is
# pinned, since a glyph comparison seconds apart is exposed to the minute.
#
# Two things make the check able to fail, and without either it passed
# against the old desktop. The fault is on the frames where the bar is
# left alone, unchanged, while windows are drawn again -- so a window that
# asks for a frame every 40 ms keeps them coming, which is what a moving
# window or a terminal does in life. And the screen is read before
# quitting, because Quit's confirm box is an overlay and the frame after
# one draws the bar again, over whatever was on it.
STACKUP = ('DT_DISPLAYS=("0 0 8 80 self" "8 0 16 80 self")\n'
           'DT_DISPNAMES=(a b)\nDT_PRIMARY_COL=0\nDT_PRIMARY_W=80\n'
           'DT_PRIMARY_ROW=8\nDT_PRIMARY_H=16\n')
PIN = {"DT_BARTIME": "hibr"}
TICK = ('tk_open() { return 0; }\ntk_draw() { dt_want 40; return 0; }\n'
        'dt_app tk "Tk" 4 16 "" "" "" "" ""\ndt_new "Tk" 4 16 18 60 tk\n')


def live(session):
    """The screen a second into a session that keeps drawing, read while it
    is still running."""
    path = screen.scratch("desktop-live.hibr")
    open(path, "w").write(fixture("%s. %s\ndt_open\n%s\ndt_run\ndt_close\n"
                          % (load(MOD), WM, STACKUP + session + TICK)))
    t = Term(path, env=dict({"DT_TICK": "60"}, **PIN), rows=ROWS, cols=COLS,
             settle=0.5)
    t.keys([1.0])
    sc = t.screen()
    t.quit(b"qy", 1.2)
    os.unlink(path)
    return sc


base = live('dt_new "Win" 6 40 12 10\n')
fill = live('dt_new "Win" 8 80 0 0\n')
over = live('dt_new "Win" 6 40 5 10\n')
check("a window filling the display above casts no shadow on the bar",
      fill.row(8) == base.row(8) and fill.p[8] == base.p[8],
      (base.row(8), fill.row(8), [i for i in range(80)
                                  if fill.p[8][i] != base.p[8][i]][:8]))
check("and one dragged across the bar goes under it",
      over.row(8) == base.row(8) and over.p[8] == base.p[8] and
      over.find("┤ Win ├") is not None, (base.row(8), over.row(8)))
# The window list drops from the bar, so it opens under the bar: it drew
# from row 1, on the display above. And a click on its row picks what it
# shows there -- the hidden window comes back.
WL = STACKUP + 'id := dt_new "Zed" 6 30 12 5\ndt_min "$id"\ndt_new "Yon" 6 30 12 40\n'
sc, _ = run(WL, [press(8, 72), release(8, 72)], env=PIN)
check("the window list opens under the bar on the primary",
      "Zed" in sc.row(9)[60:] and "Yon" in sc.row(10)[60:] and
      "Zed" not in sc.row(1), (sc.row(1), sc.row(9), sc.row(10)))
sc, _ = run(WL, [press(8, 72), release(8, 72), 0.2, press(9, 68),
                 release(9, 68)], env=PIN)
check("and a click on its row picks that window",
      sc.find("┤ Zed ├") is not None, sc)
# A dialog opens over the window being worked in, on that window's display,
# and in the middle of the primary when nothing has focus: centred on the
# whole screen it opened between displays or on another one.
DLG = 'dt_dlgat 4 30\ndt_new "Dlg" "$DT_DLGH" "$DT_DLGW" "$DT_DLGR" "$DT_DLGC"\n'
up, _ = run(STACKUP + 'dt_new "Work" 6 40 1 20\n' + DLG, env=PIN)
down, _ = run(STACKUP + 'dt_new "Work" 6 40 12 20\n' + DLG, env=PIN)
none, _ = run(STACKUP + DLG, env=PIN)
where = [s.find("┤ Dlg ├") for s in (up, down, none)]
check("a dialog opens over the focused window, on its own display",
      where[0] and where[0][0] == 2 and where[1] and where[1][0] == 13,
      (where, up, down))
check("and in the middle of the primary when nothing has focus",
      where[2] and where[2][0] == 14, (where, none))
sc, _ = run(STACKUP + 'dt_new "Work" 6 40 1 20\ndt_dlgat 30 100\n'
            'dt_new "Big" "$DT_DLGH" "$DT_DLGW" "$DT_DLGR" "$DT_DLGC"\n',
            env=PIN)
big = sc.find("┤ Big ├")
check("and one too large for that display is made to fit it",
      big is not None and big[0] == 1 and sc.row(7).lstrip("·").startswith("└"),
      sc)

sc, _ = run(ONE, [press(6, 20, 2), b"h"])
check("Hide from it hides the window",
      sc.find("┤ Hello ├") is None, sc)
sc, _ = run(ONE, [press(6, 20, 2), b"w"])
check("Close from it closes the window",
      sc.find("┤ Hello ├") is None, sc)

# The strip's Theme and Wallpaper modules each open a list of choices and
# apply the one taken, saved like any other setting. Theme needs the
# Appearance pane loaded, since the themes are its.
def stripdrop(col, pick):
    """Open a strip module's list and choose pick from it by name: the list
    opens on what is in force (Gitea #558), so counting rows down from its
    top would land on whatever followed that."""
    d = tempfile.mkdtemp(prefix="hibr-strip-")
    sc, _ = run("", feed=[press(striprow(), col), 0.3,
                          lambda s: (press(*s.find_from(pick, 1)) + release(*s.find_from(pick, 1))
                                     if s.find_from(pick, 1) else b"")],
                env={"XDG_CONFIG_HOME": d},
                pre=CSSRC + "\ndt_regload %s\n" % tree(
                    "programs/desktop/control-panel/appearance.hibr"))
    saved = os.path.join(d, "hibr", "desktop.json")
    text = screen.conftext(saved)
    shutil.rmtree(d, True)
    return sc, text


sc, saved = stripdrop(17, "construction")
check("the strip's Theme module applies the theme chosen from its list",
      "CP_THEME=construction" in saved, sc)
sc, saved = stripdrop(25, "░")
check("its Wallpaper module applies the glyph chosen from its list",
      re.search(r"DT_GLYPH=.?░", saved) is not None, sc)

# The same three from the menu bar's own Window menu, the last one: F10,
# then right through File and Edit. Left goes the other way round the bar,
# through the window list and then the bar's items that open a pop-up
# (Gitea #519), however many are installed.
WMENU = [b"\x1b[21~", b"\x1b[C", b"\x1b[C", b"\x1b[C"]
sc, _ = run(ONE, WMENU + [b"z"])
top = sc.find("┤ Hello ├")
check("the menu bar's Window menu zooms the focused window",
      top is not None and top[0] < 6, sc)
sc, _ = run(ONE, WMENU + [b"h"])
check("hides it", sc.find("┤ Hello ├") is None, sc)
sc, _ = run(ONE, WMENU + [b"w"])
check("and closes it", sc.find("┤ Hello ├") is None, sc)

# Next Wallpaper on the desktop's own right-click menu steps to the next
# glyph, so an empty cell of the wallpaper shows something else; Change
# Wallpaper… is the Control Panel's, dimmed without it.
before, _ = run(ONE)
sc, _ = run(ONE, [press(15, 50, 2), b"n"])
check("Next Wallpaper steps the wallpaper to its next glyph",
      sc.at(20, 70) != before.at(20, 70), sc)
sc, raw = run(ONE, [press(15, 50, 2), b"r"])
check("Refresh Desktop draws everything again, and says so, uncounted",
      b"Refreshed" in raw and sc.find("┤ Hello ├") is not None and
      sc.find("⚑1") is None, sc)

# A shift-click on a desktop icon takes the run from the last one clicked,
# which alt-c then copies as their paths.
d, env, pre, home, backup, usb, src = desk()
sc0, _ = run("", env=env, pre=pre)
hp, bp = sc0.find("Home"), sc0.find(os.path.basename(backup))
sc, raw = run("", feed=[press(hp[0] - 1, hp[1] + 1), release(hp[0] - 1, hp[1] + 1),
                        press(bp[0] - 1, bp[1] + 1, 4),
                        release(bp[0] - 1, bp[1] + 1, 4), b"\x1bc"],
              env=env, pre=pre)
check("shift-click selects the run of icons from the last one clicked",
      copied(raw) == home + "\n" + backup, sc)
shutil.rmtree(d, True)

# Control Panel is a pane picker, panes loaded from programs/desktop/control-panel:
# the desktop's own first, then one per app, each group sorted by title.
# tests/apps.py verifies this order directly against cp_panes; ORDER here
# just names it, so a real change to it breaks an assertion instead of a
# silent miscount.
PANEL = ('dt_regload %s/panel.hibr\nDT_BARDIRS+=("$DT_HERE/menubar")\ndt_menubar\nCP_PANEDIRS+=("%s")\ncp_panes'
         % (tree("programs/desktop/system"), tree("programs/desktop/control-panel")))
# Hardware, then the desktop's own, then the apps', each group sorted by its
# own title -- read out of cp_panes itself rather than hand-sorted, which is
# what 0.99.126's regrouping made necessary: About This Computer and Task
# Manager became the desktop's, Vault and Prayer Times the apps', and PIM
# became Calendar & Contacts, so it sorts first among them now.
ORDER = ["bluetooth", "datetime", "displays", "mouse", "networks", "power", "sound",
         "aboutme", "abouthibr", "adminaccess", "appearance", "menuedit", "cliphist", "control_strip",
         "desktop", "filetypes", "language", "loginmgr", "barset", "notify", "pictures",
         "screensaver", "launchset", "network", "shortcuts", "taskmgr", "trayset", "windows",
         "pimset", "filesview", "mailset", "prayerset", "notes", "terminal",
         "vaultset"]
DOWN_APP = [b"\x1b[B"] * ORDER.index("appearance")
DOWN_KB = [b"\x1b[B"] * ORDER.index("shortcuts")

# The bar's notification dot: hollow with nothing unread, filled once a
# note arrives, hollow again once the history has been opened.
def dotrun(session, env=None, pre="", keys=(), cols=COLS):
    d = tempfile.mkdtemp(prefix="hibr-dot-")
    p = os.path.join(d, "session.hibr")
    apps = ('DT_APPDIRS+=("%s")\ndt_apps\n' % tree("programs/desktop/apps")
            + 'DT_SYSDIRS+=("%s")\ndt_sysapps\n' % tree("programs/desktop/system"))
    cp = 'DT_BARDIRS+=("$DT_HERE/menubar")\ndt_menubar\nCP_PANEDIRS+=("%s")\ncp_panes\n' % tree("programs/desktop/control-panel")
    open(p, "w").write(fixture("%s. %s\n%s%s%sdt_open\n%s\ndt_run\ndt_close\n"
                       % (load(MOD), WM, apps, cp, pre, session)))
    e = {"XDG_CONFIG_HOME": os.path.join(d, "config")}
    e.update(env or {})
    t = Term(p, env=e, rows=ROWS, cols=cols, settle=0.8)
    # Each key waited for by the idle marker, not a fixed 0.4 s: a window
    # its app's process draws comes after such a pause on a slow build.
    t.keys(list(keys))
    return t, d

t, d = dotrun("")
sc = t.screen()
# The icon is ⚑ unless DT_BELLICON says otherwise: one cell, in any font.
check("with nothing unread the bar shows just the icon, left of the clock",
      sc.find("⚑") == (0, COLS - 23), sc)
check("and the bell, the clock and the application menu sit two cells apart, "
      "as the menu titles on the left do",
      re.search(r"⚑  \d\d:\d\d  Desktop ▾", sc.row(0)) is not None and
      re.search(r"✎  File  Edit  View  Special  Window", sc.row(0)) is not None, sc)
t.quit(None, 0.5); shutil.rmtree(d, True)

t, d = dotrun('dt_note "Unread"')
sc = t.screen()
check("a note puts its count beside the bell",
      sc.find("⚑") == (0, COLS - 24) and
      re.search(r"⚑1  \d\d:\d\d", sc.row(0)) is not None, sc)
t.keys([press(0, COLS - 24)], settle=0.6)
sc = t.screen()
check("and opening the panel clears the count again",
      sc.find("Show All…") is not None and
      re.search(r"⚑  \d\d:\d\d", sc.row(0)) is not None, sc)
t.quit(None, 0.5); shutil.rmtree(d, True)

# Priorities: the desktop's own chatter is low and does not count, a
# program's or an app's note is normal and does; DT_NOTECOUNT moves the line.
t, d = dotrun('dt_notep low "Workspace 9"\ndt_notep low "Copied"')
sc = t.screen()
check("low notes still pop up but leave the count alone",
      sc.find("Workspace 9") is not None and
      re.search(r"⚑  \d\d:\d\d", sc.row(0)) is not None, sc)
t.quit(None, 0.5); shutil.rmtree(d, True)
t, d = dotrun('dt_notep low "Workspace 9"', pre="DT_NOTECOUNT=low\n")
sc = t.screen()
check("counting from low counts them",
      re.search(r"⚑1  \d\d:\d\d", sc.row(0)) is not None, sc)
t.quit(None, 0.5); shutil.rmtree(d, True)
t, d = dotrun('dt_notep high "Disk full"\ndt_notep low "Workspace 2"\n'
              'dt_note "Build done"\ndt_launch notifications',
              pre="DT_NOTELIST=low\n")
sc = t.screen()
hist = sc.text()
check("the history shows each note's priority beside it, and who sent it",
      re.search(r"\d\d:\d\d  normal  Desktop\s+Build done", hist) and
      re.search(r"\d\d:\d\d  low     Desktop\s+Workspace 2", hist) and
      re.search(r"\d\d:\d\d  high    Desktop\s+Disk full", hist), sc)
t.keys([b"\x1b[B", b"\x1b[3~"], settle=0.4)
sc = t.screen()
hist = "\n".join(sc.row(r)[:54] for r in range(2, 8))
check("delete clears the selected note and leaves the rest",
      "Workspace 2" not in hist and "Build done" in hist and
      "Disk full" in hist, sc)
t.quit(None, 0.5); shutil.rmtree(d, True)
# A note says who it is from: the app whose window the desktop was
# handling when it was made, in the note's top border and in the history.
NOTER = ('noter_key() { dt_note "Made by the app"; }\n'
         'dt_app noter "Noter" 6 24\ndt_launch noter\n')
t, d = dotrun(NOTER, keys=[b"x"])
sc = t.screen()
r = sc.find("Made by the app")
check("a note made in an app's key handler is from that app, on its border",
      r is not None and "Noter" in sc.row(r[0] - 1), sc)
t.keys([press(0, COLS - 24)], settle=0.6)
check("and the panel says so too",
      re.search(r"\d\d:\d\d Noter\s+Made by the app", t.screen().text()),
      t.screen())
t.quit(None, 0.5); shutil.rmtree(d, True)
t, d = dotrun('dt_note "On its own"')
# Waited for: under a sanitizer gate's load the first frame can still be
# blank when a plain screen() is taken, and the check then read nothing.
sc = t.until("On its own")
r = sc.find("On its own")
check("one the desktop makes on its own is from the Desktop",
      r is not None and "Desktop" in sc.row(r[0] - 1), sc)
t.quit(None, 0.5); shutil.rmtree(d, True)
t, d = dotrun('dt_notep high "Disk full"\ndt_notep low "Workspace 2"\n'
              'dt_notep low "Copied"\ndt_note "Build done"\n'
              'dt_launch notifications', pre="DT_NOTELIST=low\n",
              keys=[b"\x1b[21~", b"\x1b[C", b"\x1b[C", b"\x1b[C", b"l"])
sc = t.screen()
hist = "\n".join(sc.row(r)[:54] for r in range(2, 8))
check("History > Clear Low clears every low note and nothing else",
      "Workspace 2" not in hist and "Copied" not in hist and
      "Build done" in hist and "Disk full" in hist, sc)
t.quit(None, 0.5); shutil.rmtree(d, True)

# What a note does is three questions -- does it pop up, is it kept in the
# list, is it counted on the bar -- answered by its priority unless its
# sender has a choice of its own (0.99.315). The desktop's own chatter, a
# volume step or a workspace switch, is low: it pops up and is not listed.
t, d = dotrun('dt_notep low "Workspace 9"\ndt_note "Kept"')
popped = t.screen().find("Workspace 9") is not None
t.keys([press(0, COLS - 24)], settle=0.6)
sc = t.screen()
check("a low note pops up and is left out of the list; a normal one is in it",
      popped and
      re.search(r"\d\d:\d\d Desktop\s+Kept", sc.text()) is not None and
      re.search(r"\d\d:\d\d Desktop\s+Workspace 9", sc.text()) is None, sc)
t.quit(None, 0.5); shutil.rmtree(d, True)
t, d = dotrun(NOTER, pre='DT_NOTEAPP["Noter"]="0 1 1"\n', keys=[b"x"])
sc = t.screen()
check("a sender kept quiet is counted and listed and never pops up",
      sc.find("Made by the app") is None and
      re.search(r"⚑1  \d\d:\d\d", sc.row(0)) is not None, sc)
t.keys([press(0, COLS - 24)], settle=0.6)
check("and it is there in the panel",
      re.search(r"Noter\s+Made by the app", t.screen().text()), t.screen())
t.quit(None, 0.5); shutil.rmtree(d, True)
t, d = dotrun('dt_note "Unread"')
t.until(lambda sc: "\u2691" + "1" in sc.row(0), 100)
t.keys([press(0, t.screen().row(0).find("\u2691"), 2)], settle=0.6)
sc = t.until("Show Notifications", 100)
check("a right click on the bell is its own menu: show, clear, settings",
      sc.find("Show Notifications") is not None and
      sc.find("Clear All") is not None and
      sc.find("Notification Settings…") is not None and
      sc.find("Show All…") is None, sc)
t.quit(None, 0.5); shutil.rmtree(d, True)
t, d = dotrun(NOTER, keys=[b"x", press(0, COLS - 24)])
sc = t.screen()
r = sc.find("Made by the app")
t.keys([press(r[0], r[1], 2)] if r else [], settle=0.6)
sc = t.screen()
pr = sc.find("Pop Up")
check("a right click on a note in the panel is its sender's menu, Pop Up ticked",
      pr is not None and "✓" in sc.row(pr[0]) and
      sc.find("Keep in the List") is not None and
      sc.find("Count on the Bar") is not None, sc)
t.keys([press(pr[0], pr[1])] if pr else [], settle=0.6)
t.keys([b"\x1b", b"x"], settle=0.6)
sc = t.screen()
conf = os.path.join(d, "config", "hibr", "desktop.json")
saved = screen.conftext(conf)
check("and unticking it stops that sender's notes popping up, and is kept",
      sc.find("Made by the app") is None and
      'DT_NOTEAPP["Noter"]=' in saved, (sc, saved[-400:]))
t.quit(None, 0.5); shutil.rmtree(d, True)

# The bell is a choice, not the default: it is an emoji, two cells wide,
# and a terminal without an emoji font draws it as an empty box. Chosen,
# the layout measures it and its click still lands. (A wide character's
# second cell reads as a space in the screen model, so it is "🔔 ".)
t, d = dotrun('dt_note "Unread"', env={"DT_BELLICON": "bell"})
sc = t.screen()
bell = sc.find("🔔")
check("DT_BELLICON=bell puts the bell there, two cells wide, count beside it",
      bell == (0, COLS - 25) and
      re.search(r"🔔 1  \d\d:\d\d", sc.row(0)) is not None, sc)
t.keys([press(0, bell[1] + 1 if bell else 0)], settle=0.6)
sc = t.screen()
check("and a click on either of its cells opens the panel",
      sc.find("Show All…") is not None, sc)
t.quit(None, 0.5); shutil.rmtree(d, True)

# A row in the history is thirty columns of a message that may be any length,
# and the action a note carried was thrown away on the way in -- so a note
# that came and went behind something else lost both the rest of its words
# and the one thing it was for (Gitea #195). Enter, or a second click on the
# row, opens it as it was.
LONG = ("A message far longer than one row of the history can hold, "
        "whose ending is a good way past the thirtieth column.")
t, d = dotrun('dt_notify "%s" dt_note RANIT\ndt_launch notifications' % LONG,
              keys=[b"\r"])
sc = t.screen()
check("enter on a note in the history opens it with the whole of its text",
      sc.find("┤ Notification ├") is not None
      and sc.find("thirtieth column.") is not None, sc)
check("and the action it carried is offered as a button, named after itself",
      sc.find("dt_note") is not None, sc)
t.keys([b"\r"])
sc = t.screen()
# The window is told by its action button, not its title: a note that
# follows the windows wears the same chrome, and the one the action raised
# says it is from the Notification window (#102). The note is looked for
# as its history row, which begins its text with the A the note's own
# pop-up may cover the rest of: the pop-up itself, which the check read
# before, is gone after DT_NOTEMS, which the sanitizer build had passed.
check("and running it closes the window and leaves the note in the history",
      sc.find("dt_note") is None and sc.find("RANIT") is not None
      and re.search(r"\d\d:\d\d  normal  Desktop\s+A", sc.text()) is not None, sc)
t.quit(None, 0.5); shutil.rmtree(d, True)

# DT_BARTIME: the clock's own strftime format. A wider one moves the clock
# and the dot left, and their clicks follow them.
t, d = dotrun("", env={"DT_BARTIME": "%a %H:%M:%S"})
sc = t.screen()
m = re.search(r"⚑\S*  (\w\w\w \d\d:\d\d:\d\d)  ", sc.row(0))
check("a format with seconds and a weekday is what the bar shows", m, sc)
dot = sc.row(0).find("⚑")
t.keys([press(0, dot)], settle=0.6)
sc = t.screen()
check("and the bell, moved left to make room, still opens the panel",
      sc.find("Show All…") is not None, sc)
t.quit(None, 0.5); shutil.rmtree(d, True)

# Date & Time in Control Panel: the clock format is a dropdown of examples
# plus Custom…; the zone has a finder; setting the clock is offered only
# where the machine owns it.
DTPANEL = 'dt_new "Control Panel" 22 70 1 2 panel'
DOWN_DT = [b"\x1b[B"] * ORDER.index("datetime")
t, d = dotrun(DTPANEL, keys=DOWN_DT)
# The pane's rows are drawn a frame after its keys: under the sanitizers,
# later still, so the row is waited for rather than read at once.
sc = t.until("Menu bar", tries=80, step=0.1) or t.screen()
row = next((r for r in range(ROWS) if "Menu bar" in sc.row(r)), None)
check("Date & Time has a Menu bar clock dropdown and a Time zone button",
      row is not None and "▾" in sc.row(row) and sc.find("[ Change… ]"), sc)
host = os.path.exists("/run/systemd/container") or \
    os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv")
check("setting the clock is offered only where this machine owns it",
      (sc.find("set by the host") is not None) == host and
      (sc.find("[ Set… ]") is not None) == (not host), sc)
if row is not None and "▾" in sc.row(row):
    t.keys([press(row, sc.row(row).index("▾") - 2)], settle=0.6)
sc = t.screen()
item = sc.find("2:05:09 PM")
check("its list shows examples, not strftime codes",
      item is not None and sc.find("Custom…") is not None and
      sc.find("%H") is None, sc)
if item is not None:
    t.keys([press(item[0], item[1] + 1)], settle=0.8)
sc = t.screen()
saved = screen.conftext(os.path.join(d, "config", "hibr", "desktop.json"))
check("choosing one changes the bar at once, and is saved",
      re.search(r"\d?\d:\d\d:\d\d [AP]M", sc.row(0)) and
      "DT_BARTIME=%l:%M:%S %p" in saved, saved or sc)
t.quit(None, 0.5); shutil.rmtree(d, True)

t, d = dotrun(DTPANEL, keys=DOWN_DT)
sc = t.until("Menu bar", tries=80, step=0.1) or t.screen()
row = next((r for r in range(ROWS) if "Menu bar" in sc.row(r)), None)
if row is not None and "▾" in sc.row(row):
    t.keys([press(row, sc.row(row).index("▾") - 2)], settle=0.6)
sc = t.screen()
cu = sc.find("Custom…")
t.keys([press(cu[0], cu[1] + 1)], settle=0.6)
t.keys([b"\x7f"] * 8 + [b"%H)"], settle=0.2)
sc = t.screen()
check("a custom format is checked as it is typed",
      sc.find("┤ Clock Format ├") is not None and
      sc.find("cannot contain )") is not None, sc)
t.keys([b"\x7f", b"h"], settle=0.3)
t.keys([b"\r"], settle=0.6)
sc = t.screen()
check("and a valid one is taken on enter",
      sc.find("┤ Clock Format ├") is None and
      re.search(r"⚑\S*  \d\dh  ", sc.row(0)) is not None, sc)
t.quit(None, 0.5); shutil.rmtree(d, True)

t, d = dotrun(DTPANEL, keys=DOWN_DT)
# The pane's rows are drawn by its own process a frame after its keys, as
# above: the button is waited for, not read at once.
sc = t.until("[ Change… ]", tries=80, step=0.1) or t.screen()
ch = sc.find("[ Change… ]")
t.keys([press(ch[0], ch[1] + 2)], settle=0.8)
t.keys([b"u", b"t", b"c"], settle=0.3)
sc = t.screen()
check("the zone finder narrows the list as you type",
      sc.find("┤ Time Zone ├") is not None and sc.find(" UTC") is not None
      and sc.find("Europe/") is None, sc)
t.keys([b"\x1b"], settle=0.5)
sc = t.screen()
check("and escape closes it without running anything",
      sc.find("┤ Time Zone ├") is None and sc.find("┤ Terminal") is None, sc)
t.quit(None, 0.5); shutil.rmtree(d, True)


CONF = tempfile.mkdtemp(prefix="hibr-conf-")
sc, raw = run('dt_new "Control Panel" 22 58 2 2 panel',
              feed=DOWN_APP + [b"\x1b[C", b"\x1b[C"],
              env={"XDG_CONFIG_HOME": CONF}, pre=PANEL)
saved = os.path.join(CONF, "hibr", "desktop.json")
text = screen.conftext(saved)
check("a changed setting is written at once, as data",
      "CP_THEME=construction" in text and "DT_WALL=#0d0d0d" in text and
      "DT_ICONS=" in text, text or sc)
sc, raw = run('dt_new "Control Panel" 22 58 2 2 panel', feed=DOWN_APP,
              env={"XDG_CONFIG_HOME": CONF}, pre=PANEL)
check("and the next desktop starts with it", sc.find("construction") is not None,
      sc)
shutil.rmtree(CONF, True)

# The settings are data: nothing in the file runs, and a value reaches only
# a name something kept (ADR 0054).
CONFD = tempfile.mkdtemp(prefix="hibr-confd-")
os.makedirs(os.path.join(CONFD, "hibr"))
dsaved = os.path.join(CONFD, "hibr", "desktop.json")
dmark = os.path.join(CONFD, "ran")
dout = os.path.join(CONFD, "out")
evil = "$(touch %s)" % dmark
json.dump({"settings": {"PATH": "/nowhere", "DT_WALL": "#112233",
                        "DT_NOBODY": evil},
           "keys": {"close": "`touch %s`" % dmark},
           "noteapps": {evil: "0"}}, open(dsaved, "w"))
sc, _ = run("k='%s'\nprintf '%%s|%%s|%%s\\n' \"$PATH\" \"$DT_WALL\" "
            "\"${DT_NOTEAPP[\"$k\"]-unset}\" > %s\ndt_save" % (evil, dout),
            env={"XDG_CONFIG_HOME": CONFD})
got = open(dout).read().strip().split("|") if os.path.exists(dout) else ["", "", ""]
check("a setting nothing kept never reaches its variable",
      got[0] != "/nowhere" and got[0] != "", got)
check("and one that was kept does", got[1] == "#112233", got)
check("a key that came from outside stays a key", got[2] == "0", got)
back = json.load(open(dsaved))
check("a stored setting nothing has kept yet survives a save",
      back["settings"].get("DT_NOBODY") == evil, back["settings"])
check("and none of what the file held ever ran", not os.path.exists(dmark))
sc, _ = run("dt_save", env={"XDG_CONFIG_HOME": CONFD})
check("not at the next start either, after the desktop wrote it back itself",
      not os.path.exists(dmark) and
      json.load(open(dsaved))["noteapps"].get(evil) == "0")
open(dsaved, "w").write("{ this is not json")
sc, _ = run(ONE, env={"XDG_CONFIG_HOME": CONFD})
check("a settings file that cannot be read still leaves a desktop",
      sc.find("┤ Hello ├") is not None, sc)
check("and it is set aside rather than overwritten",
      open(dsaved + ".bad").read() == "{ this is not json")
shutil.rmtree(CONFD, True)

# ORDER.index("shortcuts") downs on the picker reaches Shortcuts; entering it
# lands on its first row that is not a heading, what stands in for Super;
# the two Terminals rows (Gitea #531) come next, and the one after them,
# past the Desktop heading, is Menu Bar (ADR 0057). The rows follow
# DT_KEYORDER, read from wm/keys.hibr rather than counted here.
SCSKIP = 2
KEYORDER = re.search(r"DT_KEYORDER=\(([^)]*)\)",
                     open(tree("programs/desktop/wm/keys.hibr")).read()
                     ).group(1).split()
NKEYS = len(KEYORDER)
CONF2 = tempfile.mkdtemp(prefix="hibr-conf2-")
sc, raw = run('dt_new "Control Panel" 22 58 2 2 panel',
              feed=DOWN_KB + [b"\r"] + [b"\x1b[B"] * (KEYORDER.index("close") + 1 + SCSKIP)
              + [b"\r", b"x"],
              env={"XDG_CONFIG_HOME": CONF2}, pre=PANEL)
check("a shortcut row can be rebound to a new key",
      sc.find("alt-w") is None, sc)
saved2 = os.path.join(CONF2, "hibr", "desktop.json")
text2 = screen.conftext(saved2)
check("and the new binding is saved", 'DT_KEYS["close"]=x' in text2, text2)
shutil.rmtree(CONF2, True)

# Any registered app gets its own row in Shortcuts, under Apps, not just
# Terminal and Task Manager -- empty by default, assignable the same way the
# desktop's own are. Past the desktop's own rows -- as many as DT_KEYORDER
# names, read from wm/keys.hibr rather than counted here -- Calculator is the
# first app, since it sorts before Control Panel.

CALCSRC = 'dt_regload %s/calc.hibr' % tree("programs/desktop/apps/Accessories")
CONF3 = tempfile.mkdtemp(prefix="hibr-conf3-")
sc, _ = run('dt_new "Control Panel" 22 58 2 2 panel',
            feed=DOWN_KB + [b"\r"] + [b"\x1b[B"] * (NKEYS + 1 + SCSKIP),
            env={"XDG_CONFIG_HOME": CONF3}, pre=PANEL + "\n" + CALCSRC)
check("a registered app is listed with no shortcut by default",
      sc.find("Calculat") is not None, sc)
sc, _ = run('dt_new "Control Panel" 22 58 2 2 panel',
            feed=DOWN_KB + [b"\r"] + [b"\x1b[B"] * (NKEYS + 1 + SCSKIP) + [b"\r", b"g"],
            env={"XDG_CONFIG_HOME": CONF3}, pre=PANEL + "\n" + CALCSRC)
check("a shortcut can be assigned to any app, not only the two defaults",
      sc.find("Calculat") is not None and
      "g" in sc.row(sc.find("Calculat")[0]), sc)
saved3 = os.path.join(CONF3, "hibr", "desktop.json")
text3 = screen.conftext(saved3)
check("and it is saved as DT_APPKEY, not DT_KEYS",
      'DT_APPKEY["calc"]=g' in text3, text3)
sc, _ = run('', env={"XDG_CONFIG_HOME": CONF3}, pre=CALCSRC, feed=[b"g"])
check("and takes effect: g now opens the calculator",
      sc.find("Calculator") is not None, sc)
shutil.rmtree(CONF3, True)

# A program found on the machine is named after its .desktop file, and
# Steam names those after the game, spaces and all (Gitea #533): the pane
# listed "Age of Empires II.desktop" as four rows, a word to a row. A key
# saved for one of those word rows is in settings files now; it has no
# row and must not mark the program's own key as shared.
AOE = tempfile.mkdtemp(prefix="hibr-aoe-")
os.makedirs(os.path.join(AOE, "data", "applications"))
os.makedirs(os.path.join(AOE, "sys"))
open(os.path.join(AOE, "data", "applications", "Age of Empires II.desktop"),
     "w").write("[Desktop Entry]\nType=Application\nName=Age of Empires II\n"
                "Exec=true\nCategories=Game;\n")
AOEPRE = (PANEL + '\ndt_progload\n'
          'DT_APPKEY["prog:Age of Empires II.desktop"]=ctrl-alt-e\n'
          'DT_APPKEY["Empires"]=ctrl-alt-e\n')
sc, _ = run('dt_new "Control Panel" 22 58 2 2 panel',
            feed=DOWN_KB + [b"\r"] + [b"\x1b[B"] * (NKEYS + 1 + SCSKIP),
            env={"XDG_DATA_HOME": os.path.join(AOE, "data"), "DT_PROGAUTO": "1",
                 "XDG_DATA_DIRS": os.path.join(AOE, "sys")}, pre=AOEPRE)
aoe = sc.find("Age of")
words = [r for r in range(sc.rows)
         if re.search(r"│\s+(of|Empires|II\.desktop|prog:Age)\s", sc.row(r))]
check("a program whose name has spaces is one row in Shortcuts, not one a word",
      aoe is not None and not words, sc)
check("and a key saved for a word row it once had does not mark its own as shared",
      aoe is not None and "ctrl-alt-e" in sc.row(aoe[0]) and
      "⚠" not in sc.row(aoe[0]), sc)
shutil.rmtree(AOE, True)

# #56: ctrl-alt-t and alt-ctrl-t name the same physical chord -- which
# one a real keypress produces depends on whether the terminal encoded
# it as an ESC-prefixed alt combination (always "alt-" first) or a
# CSI-encoded one (always "ctrl-" first), not on anything the user did
# differently. dt_keynorm is the direct, deterministic proof; the pty
# check after it is the real thing end to end, term registered the
# other order round from what an actual keypress sends.
import subprocess
KEYNORM = (
    '. %s\n'
    'for pair in "alt-ctrl-t:ctrl-alt-t" "ctrl-alt-t:alt-ctrl-t" '
    '"alt-s:alt-s" "alt-f4:alt-f4"; do\n'
    '  a=${pair%%:*}; b=${pair#*:}\n'
    '  an := dt_keynorm "$a"; bn := dt_keynorm "$b"\n'
    '  [ "$an" = "$bn" ] && echo "match $a $b" || echo "nomatch $a $b"\n'
    'done\n'
    % WM
)
out = subprocess.run([screen.HIBR, "-c", KEYNORM], capture_output=True,
                     text=True, env=dict(os.environ, DT_ROWS="1")).stdout
check("dt_keynorm treats either modifier order as the same shortcut",
      out.count("match ") == 4 and "nomatch" not in out, out)

TERMKEY = tempfile.mkdtemp(prefix="hibr-termkey-")
p = os.path.join(TERMKEY, "session.hibr")
open(p, "w").write(
    fixture("%s. %s\ndt_regload %s/term.hibr\n"
    'DT_APPKEY[term]="ctrl-alt-t"\n'
    "dt_open\ndt_run\ndt_close\n"
    % (load(MOD, "build/mods/pty.so", "build/mods/term.so"), WM,
       tree("programs/desktop/apps")))
)
t = Term(p, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.6)
t.send(b"\x1b\x14", settle=0.4, collect=0.4)  # ESC ctrl-T: alt-ctrl-t
sc = t.screen()
t.quit(b"qy", 1.0)
check("registered as ctrl-alt-t, a real alt-ctrl-t keypress still opens it",
      sc.find("Terminal") is not None, sc)
shutil.rmtree(TERMKEY, True)

HOLD = tempfile.mkdtemp(prefix="hibr-hold-")
held = os.path.join(HOLD, "session.hibr")
# The desktop's own apps are loaded here so About can be opened in a held
# desktop: its Held line is the one fact about the terminal that only a
# real hold session can answer, and nothing in system/ opens a window at
# startup, so the screen these checks read is unchanged by loading them.
HFR = os.path.join(HOLD, "frames")
open(held, "w").write(fixture("%s. %s\nDT_SYSDIRS+=(\"%s\")\ndt_sysapps\n"
                      # The desktop's frames so far, and this ticker's own
                      # count, which goes on whether or not anything draws.
                      "HFN=0\nhf_tick() { HFN=$((HFN + 1)); "
                      "echo \"$$ ${DT_STAT[frames]:-0} $HFN\" > %s; "
                      "dt_want 200; return 0; }\ndt_ticker hf_tick\n"
                      "dt_open\ndt_new \"Held\" 8 30 6 10\n"
                      "dt_run\ndt_close\n"
                      % (load(MOD, "build/mods/pty.so", "build/mods/term.so",
                              "build/mods/hold.so"), WM,
                         tree("programs/desktop/system"), HFR)))
HENV = {"TMPDIR": HOLD, "DT_TICK": "60"}
HOLDC = load("build/mods/pty.so", "build/mods/term.so", "build/mods/hold.so")


def unhold():
    """Kill the held desktop whatever happened, so a failure leaves nothing
    running in the background for hours."""
    import subprocess
    subprocess.run([screen.HIBR, "-c", HOLDC + "hold kill desk"],
                   env=dict(os.environ, **HENV), capture_output=True)
    shutil.rmtree(HOLD, True)


import atexit
atexit.register(unhold)
t = Term("-c", HOLDC + "hold new desk %s %s" % (screen.HIBR, held),
         env=HENV, settle=1.5)
sc = t.screen()
check("a desktop started with hold new draws as usual",
      sc.g[6][10] == "┌" and sc.find("Held") is not None, sc)
t.send(b"\x1c", settle=0.6)
check("ctrl-\\ detaches, and says how to come back",
      b"[desk: detached -- hold attach desk]" in t.out, t.out.decode(errors="replace"))
t.close()


def hframes(secs):
    """How many frames the held desktop drew, and how many times its ticker
    ran, over secs seconds."""
    _, f0, n0 = open(HFR).read().split()
    time.sleep(secs)
    _, f1, n1 = open(HFR).read().split()
    return int(f1) - int(f0), int(n1) - int(n0)


# With no display attached nothing would see a frame: none is drawn, and
# what goes on unseen goes on -- a ticker here (#418: the owner's detached
# desktop spent 4.3% of a core drawing for nobody).
time.sleep(1.0)
hf = hframes(2.5)
check("with no display attached the desktop draws no frame, and its tickers "
      "still run", hf[0] == 0 and hf[1] >= 5, hf)

t = Term("-c", HOLDC + "hold attach desk", env=HENV, settle=1.5)
sc = t.screen()
check("attached from a new terminal, the whole desktop is drawn again",
      sc.g[6][10] == "┌" and sc.find("Held") is not None and
      sc.find("✎") == (0, 2), sc)
hf = hframes(2.0)
check("and it draws its frames again", hf[0] >= 3, hf)
# A display that goes without saying so -- its terminal killed -- is gone
# all the same: hold tells the program, and the frames stop again.
os.kill(t.pid, signal.SIGKILL)
time.sleep(1.5)
hf = hframes(2.5)
check("a display killed rather than detached stops the frames too",
      hf[0] == 0 and hf[1] >= 5, hf)
t = Term("-c", HOLDC + "hold attach desk", env=HENV, settle=1.5)

# A union can be stacked, not only side by side: a display server that
# puts the primary *below* a join gives it a non-zero row, and until
# 0.99.205 the desktop read the primary's column off `hold clients` and
# threw its row away -- so the bar went to union row 0, inside the
# join's rectangle, and the primary display showed no bar at all
# (Gitea #240). Measured against v0.99.204: `barpane=[0 80]` and no bar
# on the primary; with the row kept, `barpane=[10 0 80]` and the bar on
# the primary's own top row.
#
# The session name has to match what `hold new` called it, or
# dt_autohold sees a HIBR_HOLD whose basename is not the session it was
# asked for, re-execs into a session of its own called `desktop`, and
# the client is left watching the one it left -- which is a desktop that
# looks dead for a reason that has nothing to do with this.
VTOP = os.path.join(HOLD, "vtop")
vheld = os.path.join(VTOP, "session.hibr")
shutil.copytree(tree("programs/desktop"), VTOP, dirs_exist_ok=True)
subprocess.run([screen.HIBR, "-c", HOLDC + "hold new -d vt %s %s --session vt"
                % (screen.HIBR, vheld)],
               env=dict(os.environ, **HENV), capture_output=True)
# The primary occupies union rows 10 onward: a stacked lower pane. `hold
# new -d` returns once its session listens, so the attach can follow at
# once; what is waited for is the bar and the icons on the primary. This is
# the first start from a fresh copy, the slowest there is: on a busy machine
# its screen was blank for 11 to 22 s and then drew, six times of six, so it
# has 40 s -- four times that under the sanitizer build.
SLOW = slow.by(4)
vt = Term("-c", HOLDC + "hold attach -n lower vt 10 0", env=HENV, settle=0.1)
vsc = vt.until(lambda s: s.find("File") is not None and s.find("Home") is not None
               and s.find("Trash") is not None, tries=int(400 * SLOW))
check("a primary at a non-zero row puts the bar on the primary, not at "
      "the top of the union where a joined display is",
      vsc.find("File") is not None and vsc.find("File")[0] == 0, vsc)
# And it answers there. A press was a bar click only at the union's row 0,
# which is the display *above* a stacked primary -- so the bar drew on the
# primary and took its clicks on the other display, in the same place
# (reported by the owner, Gitea #240). The desktop's icons were laid out
# from row 2 of the union for the same reason, and drew on the display
# above too.
check("the desktop's icons are on the primary as well",
      vsc.find("Home") is not None and vsc.find("Trash") is not None, vsc)
hm = vsc.find("✎")
vt.send(press(0, hm[1] if hm else 2) + release(0, hm[1] if hm else 2),
        settle=0.5)
vsc = vt.until("About This Computer")
check("a click on the bar of a primary below a join opens its menu there",
      vsc.find("About This Computer") is not None, vsc)
vt.close()
subprocess.run([screen.HIBR, "-c", HOLDC + "hold kill vt"],
               env=dict(os.environ, **HENV), capture_output=True)

# What the desktop makes of each display's answer (Gitea #258, #274), with
# `hold` stubbed: a server that answers `hold gfx` decides per display, and
# one too old to answer -- every session until `hold upgrade` -- leaves
# every display `unasked`, drawn as it was before the asking. 0.99.235 read
# an unanswered `hold gfx` as unknown and drew half blocks on a kitty
# display whose server still sent it the picture.
GSTUB = os.path.join(HOLD, "gstub.hibr")
open(GSTUB, "w").write(
    "%s. %s\n" % (load(MOD), WM)
    + 'hold() {\n\tcase $1 in\n\tclients) ret "main 0 0 24 80 1\nside 0 80 24 80 0" ;;\n'
    '\tgfx) [ -n "$NEWSERVER" ] || return 1; ret "main kitty\nside none" ;;\n'
    '\tshift) ret "0 0" ;;\n\t*) return 1 ;;\n\tesac\n}\n'
    'need() { return 0; }\ndt_imggfx() { ret "kitty 8 16"; }\nDT_IMGMODE=auto\n'
    'dt_size\nfor d in "${DT_DISPLAYS[@]}"; do\n'
    '\tread -r a b c e g <<< "$d"\n'
    '\tdt_wallpixon "$g" && echo "$g pixels" || echo "$g blocks"\ndone\n')
old = subprocess.run([screen.HIBR, GSTUB], capture_output=True, text=True,
                     env=dict(os.environ, HIBR_HOLD="/nonexistent")).stdout
new = subprocess.run([screen.HIBR, GSTUB], capture_output=True, text=True,
                     env=dict(os.environ, HIBR_HOLD="/nonexistent",
                              NEWSERVER="1")).stdout
check("a server too old to say what each display draws leaves every display "
      "unasked, and its wallpaper is drawn as before",
      old.split("\n")[:2] == ["unasked pixels", "unasked pixels"], old)
check("and one that says is followed display by display",
      new.split("\n")[:2] == ["kitty pixels", "none blocks"], new)

# And the wallpaper reaches both panes. hold forwards a picture only to a
# client whose rectangle *contains* it, because a bitmap cannot be clipped
# -- so one wallpaper spanning a stacked union was contained by neither
# client and reached neither of them: measured at 0 images on both against
# v0.99.205, where the ticket had only claimed the join was missing it
# (Gitea #238). The desktop places one picture per display now, each
# contained by construction, which keeps that rule rather than reversing
# it. HIBR_GFX and a cell size are what make pixels happen at all here;
# without them the console answers "no pictures" and both counts are 0 for
# a reason that has nothing to do with this.
WCFG = os.path.join(HOLD, "wcfg")
os.makedirs(os.path.join(WCFG, "hibr"), exist_ok=True)
open(os.path.join(WCFG, "hibr", "desktop.json"), "w").write(
    '{"settings":{"DT_WALLIMG":"%s","DT_WALLMODE":"stretch"}}' % tree("tests/img-2x2.png"))
WENV = dict(HENV, XDG_CONFIG_HOME=WCFG, HIBR_GFX="kitty")
subprocess.run([screen.HIBR, "-c", HOLDC + "hold new -d wp %s %s --session wp"
                % (screen.HIBR, vheld)],
               env=dict(os.environ, **WENV), capture_output=True)
time.sleep(1.5)
wlo = Term("-c", HOLDC + "hold attach -n lower wp 10 0", env=WENV,
           cellw=8, cellh=16, settle=3.0)
time.sleep(1.0)
wup = Term("-c", HOLDC + "hold attach -m -n upper wp 0 0", env=WENV,
           cellw=8, cellh=16, settle=3.0)
time.sleep(2.5)
nlo, nup = (len(x.until(lambda s: s.images, tries=10).images) for x in (wlo, wup))
check("a wallpaper reaches both panes of a stacked union, one picture "
      "per display rather than one across it that neither contains",
      nlo > 0 and nup > 0, ("lower=%d upper=%d" % (nlo, nup),))
wup.close()
wlo.close()
subprocess.run([screen.HIBR, "-c", HOLDC + "hold kill wp"],
               env=dict(os.environ, **WENV), capture_output=True)
# A display with no wallpaper of its own gets the pattern, and it may overlap
# one that has a picture: a display joined for a look, unplaced, sits at 0,0.
# The pattern went on after the pictures, so its cells, with a background of
# their own, hid every picture they overlapped (Gitea #482). On the owner's
# three displays that was their wallpapers gone behind Paper's near-white.
MCFG = tempfile.mkdtemp(prefix="hibr-mirror-")
os.makedirs(os.path.join(MCFG, "hibr"), exist_ok=True)
open(os.path.join(MCFG, "hibr", "desktop.json"), "w").write(
    '{"settings":{"DT_WALLIMG":"","DT_GLYPH":"#"},"displays":{"own":{"img":"%s","mode":"stretch",'
    '"pic":"follow"}}}' % tree("tests/img-2x2.png"))
MENV = dict(HENV, XDG_CONFIG_HOME=MCFG, HIBR_GFX="kitty")
subprocess.run([screen.HIBR, "-c", HOLDC + "hold new -d mp %s %s --session mp"
                % (screen.HIBR, vheld)],
               env=dict(os.environ, **MENV), capture_output=True)
time.sleep(1.5)
mown = Term("-c", HOLDC + "hold attach -n own mp 0 0", env=MENV, cellw=8, cellh=16, settle=3.0)
mown.collect(1.5)
mbefore = mown.screen().text().count("#")
mpro = Term("-c", HOLDC + "hold attach -m -n probe mp 0 0", env=MENV, rows=30, cols=100, cellw=8, cellh=16, settle=3.0)
mown.collect(2.5)
mafter = mown.screen().text().count("#")
check("a display joined over another leaves its wallpaper uncovered",
      mbefore == 0 and mafter == 0, (mbefore, mafter))
mpro.close()
mown.collect(2.5)
check("and the menu bar is still there when that display goes and the screen shrinks",
      mown.screen().find("File") is not None, mown.screen())
mside = Term("-c", HOLDC + "hold attach -m -n side mp 0 %d" % screen.COLS, env=MENV,
             cellw=8, cellh=16, settle=3.0)
mside.collect(2.5)
check("and a display beside it with no picture of its own still has the pattern",
      mside.screen().text().count("#") > 100, mside.screen())
mside.close()
mown.close()
subprocess.run([screen.HIBR, "-c", HOLDC + "hold kill mp"],
               env=dict(os.environ, **MENV), capture_output=True)
shutil.rmtree(MCFG, True)
t.send(b"\x1b[21~", settle=0.4)
t.send(b"d", settle=0.8)
check("Detach on the hibr menu detaches too",
      b"[desk: detached -- hold attach desk]" in t.out, t.out.decode(errors="replace"))
t.close()

# A session comes up on another machine with a smaller screen: the whole
# point of hold is that the desktop outlives the terminal it was started on,
# so the one that attaches next is routinely a different size. Nothing
# covered that until 0.99.98 -- every `hold attach` in these suites used the
# same size as the `hold new` before it -- which is why a live report of the
# bar not resizing, the wallpaper not adjusting and the Control Strip being
# off the screen could not be answered from the suites either way.
RZ = tempfile.mkdtemp(prefix="hibr-rz-")
rzs = os.path.join(RZ, "session.hibr")
open(rzs, "w").write(fixture("%s. %s\n%s\nDT_WALLMODE=stretch\n"
                     "dt_open\ndt_new \"Rz\" 6 20 2 2\ndt_run\ndt_close\n"
                     % (load(MOD, "build/mods/pty.so", "build/mods/term.so",
                             "build/mods/hold.so"), WM, CSSRC)))
RZENV = {"TMPDIR": RZ, "DT_TICK": "60", "XDG_CONFIG_HOME": RZ}
RZC = load("build/mods/pty.so", "build/mods/term.so", "build/mods/hold.so")
atexit.register(lambda: shutil.rmtree(RZ, True))
atexit.register(lambda: subprocess.run(
    [screen.HIBR, "-c", RZC + "hold kill rz"],
    env=dict(os.environ, **RZENV), capture_output=True))


def rzstrip(sc, rows):
    """Which row the strip is on, or None when it is nowhere to be seen."""
    for r in range(rows - 1, 0, -1):
        if "[Cursor]" in sc.row(r) or sc.row(r).lstrip().startswith("▸"):
            return r
    return None


t = Term("-c", RZC + "hold new rz %s %s" % (screen.HIBR, rzs), env=RZENV,
         rows=30, cols=100, settle=2.0)
t.collect(1.0)
sc = t.screen(rows=30, cols=100)
check("a held desktop draws to the size of the terminal it was started on",
      len(sc.row(0).rstrip()) > 90 and rzstrip(sc, 30) is not None, sc)
t.send(b"\x1c", settle=0.8)
t.close()
t = Term("-c", RZC + "hold attach rz", env=RZENV, rows=18, cols=60,
         settle=2.0)
t.collect(2.0)
sc = t.screen(rows=18, cols=60)
check("reattached on a smaller screen, the menu bar is composed for that one",
      len(sc.row(0).rstrip()) <= 60, repr(sc.row(0)))
check("and the Control Strip is pulled back onto it",
      rzstrip(sc, 18) is not None, sc)
check("and the wallpaper is repainted out to the new bottom corner",
      sc.at(17, 59) not in ("", " "), repr(sc.at(17, 59)))
t.quit(b"qy", 1.0)

# And the same with the screen saver up while it happens, which is the
# ordinary way of it: you detach from one machine, it locks or savers while
# you are away, and you attach from another with a different screen. dt_run's
# own saver branch continued before the resize check at the foot of the loop
# ever ran, and dt_saverinput throws a `resize` key away on purpose so the
# saver is not dismissed by one -- so nothing recorded that the screen had
# changed size, and the desktop came back still drawing for the old one
# (Gitea #126). Reported twice from a live session before it was reproduced,
# because every probe for it had no saver and no lock.
t = Term("-c", RZC + "hold new rz %s %s" % (screen.HIBR, rzs), env=RZENV,
         rows=30, cols=100, settle=2.0)
t.collect(1.0)
t.send(b"\x1b[21~", settle=0.4)
t.send(b"s", settle=1.0)
sc = t.screen(rows=30, cols=100)
check("the hibr menu's Screen Saver covers the desktop",
      sc.find("┤ Rz ├") is None, sc)
t.send(b"\x1c", settle=0.8)
t.close()
t = Term("-c", RZC + "hold attach rz", env=RZENV, rows=18, cols=60,
         settle=2.0)
t.collect(1.5)
t.send(b" ", settle=1.2)
t.until(lambda s: rzstrip(s, 18) is not None, 60)
sc = t.screen(rows=18, cols=60)
check("a resize that arrived while the saver was up is acted on when it ends",
      len(sc.row(0).rstrip()) <= 60 and rzstrip(sc, 18) is not None,
      (len(sc.row(0).rstrip()), rzstrip(sc, 18)))
t.quit(b"qy", 1.0)
shutil.rmtree(RZ, True)

# About's own Held line, which only a real held session can answer: one
# client is attached, this one (Gitea #121).
t = Term("-c", HOLDC + "hold attach desk", env=HENV, settle=1.5)
t.send(b"\x1b[21~", settle=0.4)
t.send(b"a", settle=0.8)
# The Held line is at the foot of the scrolled region at this size; end
# goes there.
t.send(b"\x1b[F", settle=0.5)
sc = t.screen()
check("About in a held desktop says it is held, and by how many displays",
      sc.find("Held: yes, 1 display attached") is not None, sc)
t.send(b"\x1b[21~", settle=0.4)
t.send(b"d", settle=0.8)
t.close()

t = Term("-c", HOLDC + "hold attach desk; echo \"back $?\"", env=HENV,
         settle=1.5)
t.send(b"\x1b[21~")
t.send(b"q", settle=1.0)
t.collect(0.5)
check("quitting a held desktop ends the session",
      b"[desk ended, status 0]" in t.out and b"back 0" in t.out, t.out.decode(errors="replace"))
t.close()

# hold redraws each client from an emulator of its own, so anything a
# program sends for the terminal rather than the screen used to die there:
# a bell, a notification, the window title, a link. Each is passed on now,
# and a link is drawn as one.
EMIT = os.path.join(HOLD, "emit.sh")
open(EMIT, "w").write(
    "#!/bin/sh\nsleep 0.5\nprintf 'BEFORE\\a'\n"
    "printf '\\033]9;built\\007'\n"
    "printf '\\033]777;notify;make;all green\\007'\n"
    "printf '\\033]2;WinTitle\\007'\n"
    "printf '\\033]8;;https://example.com\\007LINK\\033]8;;\\007 after\\n'\n"
    "sleep 3\n")
os.chmod(EMIT, 0o755)
t = Term("-c", HOLDC + "hold new signals %s" % EMIT, env=HENV, settle=2.0)
t.collect(0.5)
check("a bell in a held session reaches the terminal attached to it",
      b"BEFORE" in t.out and
      b"\x07" in re.sub(rb"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)", b"", t.out),
      t.out)
check("and so do its notifications, as it sent them",
      b"\x1b]9;built\x07" in t.out and
      b"\x1b]777;notify;make;all green\x07" in t.out, t.out)
check("and the window title it sets",
      b"\x1b]2;WinTitle\x07" in t.out, t.out)
inside = b"".join(re.findall(
    rb"\x1b\]8;;https://example\.com\x07(.*?)\x1b\]8;;\x07", t.out, re.S))
inside = re.sub(rb"\x1b\[[0-9;?]*[A-Za-z]", b"", inside)
check("and a link stays a link, closed where it ends",
      b"LINK" in inside and b"after" not in inside, t.out)
t.close()
subprocess.run([screen.HIBR, "-c", HOLDC + "hold kill signals"],
               env=dict(os.environ, **HENV), capture_output=True)

# --- the shipped session holds itself, and --resume comes back to it -----
#
# programs/desktop/session.hibr calls dt_autohold on its own, so running it
# plainly makes it detachable without anyone asking hold for that by hand;
# running it again without --resume must not start a second, independent
# one under the same name, and --resume is how you get back to it.

RESUME = tempfile.mkdtemp(prefix="hibr-resume-")
RENV = {"HOME": RESUME, "TMPDIR": RESUME,
        "XDG_CONFIG_HOME": os.path.join(RESUME, "config"),
        "XDG_STATE_HOME": os.path.join(RESUME, "state"),
        "XDG_DATA_HOME": os.path.join(RESUME, "data")}
SESSION = tree("programs/desktop/session.hibr")
# The menu bar's key there, as this harness's terminal sends it: the shipped
# session is on the desktop's own keys, a Super tap, which a terminal that
# cannot send Super has Ctrl+Alt+B for.
MENUKEY = b"\x1b\x02"


def unresume():
    import subprocess
    for n in ("desktop", "work", "personal"):
        subprocess.run([screen.HIBR, "-c", HOLDC + "hold kill %s" % n],
                       env=dict(os.environ, **RENV), capture_output=True)
    shutil.rmtree(RESUME, True)


atexit.register(unresume)

# The shipped session holds itself first: hold starts it again inside a
# session of its own, and that desktop's first frame comes when it comes,
# so the check waits for its icons rather than for a fixed time.
# An entry a person installed whose kept setting writes no default (Gitea
# #656): reading it says so in the log, and at every login and Restart
# Desktop those lines were drawn over the desktop, since the scans run
# before dt_open made standard error the log. A bar item and an app, so a
# log opened later than desktop.hibr's own bar scan still fails.


def keepfix(conf):
    """One function, so a part can copy it whole (appslice)."""
    os.makedirs(os.path.join(conf, "hibr", "menubar"), exist_ok=True)
    os.makedirs(os.path.join(conf, "hibr", "apps"), exist_ok=True)
    open(os.path.join(conf, "hibr", "menubar", "zqbar.hibr"), "w").write(
        "# zqbar: a bar item that keeps a setting with no default\n"
        "command -v dt_keep > /dev/null && dt_keep ZQKA\n")
    open(os.path.join(conf, "hibr", "apps", "zqapp.hibr"), "w").write(
        'app zqapp "An app that keeps a setting with no default" 1.0\n'
        'command -v dt_app > /dev/null && dt_app zqapp "Zq" 6 30 once\n'
        "command -v dt_keep > /dev/null && dt_keep ZQKB\n")


def keeplog(path):
    try:
        return open(path, errors="replace").read()
    except OSError:
        return ""


keepfix(RENV["XDG_CONFIG_HOME"])
t = Term(SESSION, env=RENV)
sc = t.until(lambda s: s.find("Home") is not None and s.find("Trash") is not None, 300)
check("run plainly, the shipped session is already detachable",
      sc.find("Home") is not None and sc.find("Trash") is not None, sc)
lg = keeplog(os.path.join(RENV["XDG_STATE_HOME"], "hibr", "desktop.log"))
check("and what reading an installed entry logs went to desktop.log, none of it to the screen (Gitea #656)",
      b"ZQK" not in t.out and "zqbar.hibr:2: keeps ZQKA" in lg and "zqapp.hibr:3: keeps ZQKB" in lg,
      (t.out[-2000:], lg[-1500:]))
# A window open when it detaches is what proves --resume brings back more
# than a bare desktop: F10, then Applications' own letter, then the app's,
# the same way a person would from the hibr menu. A letter on a submenu row
# opens it -- dt_mkey's letter branch goes through dt_mdo, which descends
# when the row has a submenu.
t.send(MENUKEY, settle=0.3)
t.send(b"p", settle=0.4)
t.send(b"f", settle=0.6)
t.send(b"\x1c", settle=0.6)
check("and ctrl-\\ detaches it", b"[desktop: detached" in t.out,
      t.out.decode(errors="replace"))
t.close()

t = Term(SESSION, env=RENV, settle=1.5)
out = t.out.decode(errors="replace")
check("run again without --resume, it refuses rather than starting a second",
      "desktop is already running" in out and "--resume" in out, out)
t.close()

t = Term(SESSION, "--resume", env=RENV)
sc = t.until(lambda s: s.find("┤ Files [") is not None, 300)
check("--resume comes back to the same desktop, windows and all",
      sc.find("┤ Files [") is not None, sc)
t.send(MENUKEY, settle=0.6)
t.send(b"\x1b", settle=1.0)
sc = t.screen()
check("a lone escape reaches a held desktop on its own, not with the next "
      "key", sc.find("Screen Saver") is None, sc)
# hold keeps its own emulator of the session's screen, which drew nothing
# for OSC 52 and so dropped every copy made in a held desktop: Copy reached
# no machine's clipboard. It is passed on to every attached terminal now.
hm = sc.find("Home")
if hm:
    t.send(press(hm[0], hm[1] + 1) + release(hm[0], hm[1] + 1), settle=0.6)
t.send(b"\x1bc", settle=1.0)
check("Copy in a held desktop reaches the terminal attached to it",
      hm is not None and b"\x1b]52;c;" in t.out, t.screen())
t.send(MENUKEY)
t.send(b"q", settle=1.0)
t.collect(0.5)
check("and quitting it from there ends the whole session",
      b"[desktop ended, status 0]" in t.out, t.out.decode(errors="replace"))
t.close()
unresume()

# The same unheld, from its first byte, and again after Restart Desktop,
# which hands standard error back to the terminal before its exec.
KEEPD = tempfile.mkdtemp(prefix="hibr-keep-")
keepfix(os.path.join(KEEPD, "config"))
kpath = os.path.join(KEEPD, "s.hibr")
open(kpath, "w").write("%s. %s\ndt_apps\ndt_open\ndt_run\ndt_close\n" % (load(MOD), WM))
t = Term(kpath, env={"XDG_CONFIG_HOME": os.path.join(KEEPD, "config"),
                     "XDG_STATE_HOME": os.path.join(KEEPD, "state")}, settle=1.0)
klog = os.path.join(KEEPD, "state", "hibr", "desktop.log")
lg = keeplog(klog)
check("an unheld desktop writes what reading an installed entry logs to desktop.log, nothing of it on the terminal",
      t.idle and b"ZQK" not in t.out and "zqbar.hibr:2: keeps ZQKA" in lg and "zqapp.hibr:3: keeps ZQKB" in lg
      and "starts empty until it is set" in lg, (t.out[-2000:], lg[-1500:]))
n = len(t.out)
t.keys([b"\x1b[21~", b"r"])
t.collect(2.5)
lg = keeplog(klog)
check("and after Restart Desktop, the new start's lines are in the log again and still not on the terminal",
      b"ZQK" not in t.out and lg.count("keeps ZQKA") == 2 and lg.count("keeps ZQKB") == 2,
      (t.out[n:][-2000:], lg[-1500:]))
t.quit(b"qy", 1.2)
shutil.rmtree(KEEPD, True)

# --session names which one, for more than one side by side.  A directory
# of its own, not RESUME -- unresume() has already removed that one, TMPDIR
# included, and hold's own directory needs TMPDIR to still exist.

import subprocess

SESS2 = tempfile.mkdtemp(prefix="hibr-session-")
S2ENV = {"HOME": SESS2, "TMPDIR": SESS2,
         "XDG_CONFIG_HOME": os.path.join(SESS2, "config"),
         "XDG_STATE_HOME": os.path.join(SESS2, "state"),
         "XDG_DATA_HOME": os.path.join(SESS2, "data")}


def unsession():
    for n in ("work", "personal"):
        subprocess.run([screen.HIBR, "-c", HOLDC + "hold kill %s" % n],
                       env=dict(os.environ, **S2ENV), capture_output=True)
    shutil.rmtree(SESS2, True)


atexit.register(unsession)

t = Term(SESSION, "--session", "work", env=S2ENV, settle=2.0)
t.send(MENUKEY, settle=0.3)
t.send(b"p", settle=0.4)
t.send(b"f", settle=0.6)
t.send(b"\x1c", settle=0.5)
t.close()
t = Term(SESSION, "--session", "personal", env=S2ENV, settle=2.0)
t.send(b"\x1c", settle=0.5)
t.close()
r = subprocess.run([screen.HIBR, "-c", HOLDC + "hold list"],
                   env=dict(os.environ, **S2ENV), capture_output=True,
                   text=True)
running = set(l.split()[0] for l in r.stdout.splitlines())
check("--session starts an independently named desktop, more than one at once",
      running == {"work", "personal"}, r.stdout)

t = Term(SESSION, "--session", "work", "--resume", env=S2ENV, settle=2.0)
sc = t.screen()
check("--session with --resume comes back to that one specifically",
      sc.find("┤ Files [") is not None, sc)
t.send(MENUKEY)
t.send(b"q", settle=1.0)
t.close()
r = subprocess.run([screen.HIBR, "-c", HOLDC + "hold list"],
                   env=dict(os.environ, **S2ENV), capture_output=True,
                   text=True)
check("ending it leaves the other one alone",
      "personal" in r.stdout and "work" not in r.stdout, r.stdout)

# HIBR_HOLD is an ordinary environment variable, inherited by anything a
# held terminal starts -- so a shell already attached to some other
# session, starting this one from inside it, inherits that other
# session's own HIBR_HOLD. dt_autohold must not mistake "HIBR_HOLD is
# set" for "I am already the held program": only a value naming *this*
# session means that.
INHERITENV = dict(S2ENV, HIBR_HOLD="/tmp/hibr-hold-nonexistent/elsewhere")
t = Term(SESSION, "--session", "third", env=INHERITENV, settle=2.0)
t.send(b"\x1c", settle=0.5)
t.close()
r = subprocess.run([screen.HIBR, "-c", HOLDC + "hold list"],
                   env=dict(os.environ, **S2ENV), capture_output=True,
                   text=True)
check("an unrelated inherited HIBR_HOLD does not stop it holding for real",
      "third" in r.stdout, r.stdout)
subprocess.run([screen.HIBR, "-c", HOLDC + "hold kill third"],
               env=dict(os.environ, **S2ENV), capture_output=True)
unsession()

# --join is a second terminal's own request to attach beside the first
# rather than start or resume a session of its own -- one more monitor on
# the same desktop. Content-level assertions about what the joined
# terminal actually draws (the menu bar staying on the first screen, not
# spanning both) belong to the primary-viewport work that follows this;
# what belongs here is that it attaches at all, at the right combined
# width, and that detaching it leaves the first alone.

JOIN = tempfile.mkdtemp(prefix="hibr-join-")
JENV = {"HOME": JOIN, "TMPDIR": JOIN,
        "XDG_CONFIG_HOME": os.path.join(JOIN, "config"),
        "XDG_STATE_HOME": os.path.join(JOIN, "state"),
        "XDG_DATA_HOME": os.path.join(JOIN, "data"),
        # session.hibr's own `need hold`/`need term` etc. otherwise fall
        # through to whatever hold.so happens to be installed system-wide,
        # which -m and HD_INFO's own size field need not be new enough to
        # have -- this suite must not depend on that, only on this build.
        "HIBR_MODPATH": tree("build/mods")}


def unjoin():
    subprocess.run([screen.HIBR, "-c", HOLDC + "hold kill desktop"],
                   env=dict(os.environ, **JENV), capture_output=True)
    shutil.rmtree(JOIN, True)


atexit.register(unjoin)

# A display with no --name names itself for where it is (Gitea #284): the
# machine an ssh connection comes from, else its terminal program. Each of
# these says a program of its own, short and unlike the others, so the
# Displays pane's rectangles show each name whole and none is the start of
# another, as two machines' would be.
def jenv(prog):
    return dict(JENV, TERM_PROGRAM=prog, SSH_CONNECTION=None)


t1 = Term(SESSION, env=jenv("dpa"), cols=80, settle=2.0)
sc = t1.until("Home", tries=int(40 * slow.by(4)))
check("a plain desktop starts, ready to be joined",
      sc.find("Home") is not None, sc)

t2 = Term(SESSION, "--join", env=jenv("dpb"), cols=60, settle=1.5)
out2 = t2.out.decode(errors="replace")
r = subprocess.run([screen.HIBR, "-c", HOLDC + "hold list"],
                   env=dict(os.environ, **JENV), capture_output=True,
                   text=True)
check("--join attaches beside it, growing the union to the combined width",
      "x140" in r.stdout and "is not running" not in out2,
      r.stdout + "\n" + out2)

sc2 = t2.screen()
check("the bar and icons stay on the first screen, not spilling into this one",
      sc2.find("Home") is None and sc2.find("Desktop") is None, sc2)

r3 = subprocess.run([screen.HIBR, "-c", HOLDC + "hold clients desktop"],
                    env=dict(os.environ, **JENV), capture_output=True,
                    text=True)
rows = [ln.split() for ln in r3.stdout.splitlines() if ln.split()]
check("hold clients lists both attached displays", len(rows) == 2, r3.stdout)
primary = next((row[0] for row in rows if row[-1] == "1"), None)
joined = next((row[0] for row in rows if row[-1] == "0"), None)
check("exactly one is primary, the other is not",
      primary is not None and joined is not None, r3.stdout)
check("and each is named for where it is, with no --name given",
      primary == "dpa" and joined == "dpb", r3.stdout)
# A note goes to the primary display's own corner (Gitea #280). It was
# placed against both displays put together, so "top right" was the right
# edge of the joined display on the right, not the primary's.
t1.send(b"\x1b2")
t1.collect(0.6)
t2.collect(0.3)
n1, n2 = t1.screen(), t2.screen()
check("a note goes to the primary display's corner, not the corner of both "
      "displays put together",
      n1.find("Workspace 2") is not None and n2.find("Workspace 2") is None,
      str(n1) + "\n" + str(n2))
t1.send(b"\x1b1")
t1.collect(0.6)
# And let "Workspace 1" go before going on: the primary's top right is
# where the Home icon is, and the next check double-clicks it -- a note
# still showing there takes the click.
for _ in range(20):
    if t1.screen().find("Workspace 1") is None:
        break
    t1.collect(0.25)

# A window's own titlebar context menu gets a "Move to" submenu (Slice C):
# open Files from the desktop's own Home icon, right-click its titlebar,
# and hand it to the joined display by name.
sc = t1.until("Home", tries=int(40 * slow.by(4)))
hp = sc.find("Home")
if hp is not None:
    # In one go: two sent apart are two clicks where the harness is patient.
    t1.send(press(hp[0], hp[1]) + press(hp[0], hp[1]))
sc = t1.until("┤ Files [~] ├", tries=30)
tb = sc.find("┤ Files [~] ├")
check("double-clicking home opens Files, with a titlebar to right-click",
      tb is not None, sc)
t1.send(press(tb[0] if tb else 0, tb[1] if tb else 0, 2))
sc = t1.screen()
check("the titlebar's own context menu gets a Move to Display submenu",
      sc.find("Move to Display") is not None, sc)
# Seven rows down: Full Screen (0.99.403) sits just under Zoom, above it.
for _ in range(7):
    t1.send(b"\x1b[B")
t1.send(b"\x1b[C")
sc = t1.screen()
check("it lists every attached display by name",
      sc.find(primary) is not None and sc.find(joined) is not None, sc)
t1.send(b"\x1b[B")
t1.send(b"\r")
t2.collect(1.0)
sc1c = t1.screen()
sc2c = t2.screen()
check("choosing one moves the window there",
      sc1c.find("┤ Files [~] ├") is None and
      sc2c.find("┤ Files [~] ├") is not None,
      str(sc1c) + "\n" + str(sc2c))

# The control socket (#91): what Blit, the terminal server that draws a
# held desktop on its screens, uses instead of keystrokes -- the displays
# and windows as JSON, and a window moved with the same dt_movewin the
# menu uses, the joined screen drawing it.
def ctl(*a):
    r = subprocess.run([screen.HIBR, tree("programs/desktop/lib/ctl.hibr"), "--session", "desktop"] + list(a),
                       env=dict(os.environ, **JENV), capture_output=True, text=True, timeout=20)
    try:
        return r.returncode, json.loads(r.stdout)
    except ValueError:
        return r.returncode, {"raw": r.stdout + r.stderr}


rc, j = ctl("displays")
names = sorted(d["name"] for d in j.get("displays", []))
check("desktop ctl displays lists both attached displays, one primary",
      rc == 0 and names == sorted([primary, joined]) and
      [d["primary"] for d in j["displays"]].count(True) == 1, j)
# And what decides a picture on each, readable from outside: a wallpaper in
# half blocks on one machine and pixels on another had no way to say which
# of the three was the reason -- what the display said it draws, what the
# desktop does with that, or the session's own console.
ds = j.get("displays", [])
check("and says what each display draws, whether its wallpaper is pixels, "
      "and what the console itself answers",
      rc == 0 and "console" in j and len(ds) == 2 and
      all(d.get("gfx") in ("kitty", "sixel", "none", "unknown", "unasked",
                           "self") and d.get("wallpaper") in ("pixels", "cells")
          and (d["wallpaper"] == "cells" or
               d["gfx"] in ("kitty", "sixel", "unasked", "self"))
          for d in ds), j)
rc, j = ctl("windows")
fw = [w for w in j.get("windows", []) if w["title"].startswith("Files")]
check("desktop ctl windows lists the Files window with its place and size",
      rc == 0 and len(fw) == 1 and all(k in fw[0] for k in ("id", "row", "col", "h", "w", "workspace", "focused")), j)
# What the desktop waits on, read-only (Gitea #323): its pid, the saver and
# the lock, each watcher, and what the console wakes for.
rc, j = ctl("state")
check("desktop ctl state names the desktop's pid, its watchers and what the "
      "console wakes for",
      rc == 0 and isinstance(j.get("pid"), int) and j.get("saving") is False
      and isinstance(j.get("watchers"), list) and isinstance(j.get("console"), str)
      and os.path.exists("/proc/%d" % j["pid"]), j)
# What the desktop itself has done (Gitea #343), the same on every
# platform: a reset starts a window, and the moves below draw frames in it.
rc, st0 = ctl("stats", "reset")
check("desktop ctl stats reset starts a window, timing on, from nothing",
      rc == 0 and st0.get("ok") and st0.get("timing") is True
      and st0.get("frames") == 0 and "hold" in st0.get("unseen", ""), st0)
fid = str(fw[0]["id"]) if fw else "0"
rc, j = ctl("move", fid, primary)
t1.collect(1.0)
check("a move to the primary display puts it there, and its screen draws it",
      rc == 0 and j.get("ok") and t1.screen().find("┤ Files [~] ├") is not None, (j, str(t1.screen())))
rc, j = ctl("move", fid, joined)
t2.collect(1.0)
check("and to the joined display, which draws it, not the background",
      rc == 0 and j.get("ok") and t2.screen().find("┤ Files [~] ├") is not None, (j, str(t2.screen())))
rc, st = ctl("stats")
tks = st.get("tickers", {})
check("and a read counts the frames and wakes since, the CPU, and each ticker's "
      "runs and time",
      rc == 0 and st.get("frames", 0) >= 1 and st.get("wakes", 0) >= st.get("frames", 0)
      and isinstance(st.get("cpu", {}).get("pct"), (int, float))
      and st["cpu"].get("self_ms", -1) >= 0 and st.get("secs", 0) > 0
      and tks and all(v.get("runs", 0) >= 1 for v in tks.values()), st)
# And each its longest single run (0.99.400, ADR 0049): the figure that
# would have named Task Manager's once-a-second scan in one reading, where
# a total spread it over every frame. Never less than the average.
check("and each entry carries its longest single run, never less than its average",
      tks and all("max_ms" in v and v["max_ms"] + 0.1 >= v.get("ms", 0) / max(v.get("runs", 1), 1)
                  for v in tks.values()) and "paused" not in st, st)
# And why (0.99.405): what ended each wait, and why each window was drawn
# rather than left -- the Files window was moved, so it was drawn for that.
wk, dw = st.get("woke", {}), st.get("drawn_why", {})
check("and says what woke each wait and why each window was drawn",
      isinstance(wk, dict) and sum(wk.values()) >= 1 and
      all(k in ("input", "io") or k.startswith("timer:") for k in wk) and
      isinstance(dw, dict) and any(k.startswith("files:") for k in dw), st)
# An app the catalogue updated keeps running the copy it loaded until the
# desktop restarts (Gitea #267), so the desktop says so three ways: a note
# that restarts it when clicked, the bar's reload mark, and the hibr menu's
# Restart Desktop row named for it (0.99.420). The app here is a file in
# the session's own data folder, changed after the first scan; a window's
# key runs the rescan the catalogue would have asked for.
UPDATA = scratch("upd-data")
os.makedirs(os.path.join(UPDATA, "hibr", "apps"), exist_ok=True)
UPAPP = os.path.join(UPDATA, "hibr", "apps", "upprobe.hibr")
open(UPAPP, "w").write('command -v dt_app > /dev/null && dt_app upprobe "Up Probe" 8 30\n')
UPSESS = ('dt_apps\n'
          'ru_draw() { console put -p "w$1" 1 1 "rescan"; }\n'
          'ru_key() { [ "$2" = u ] || return 1; '
          'printf "%%s\\n" "command -v dt_app > /dev/null && dt_app upprobe \\"Up Probe\\" 8 30 # 2" > %s; '
          'dt_rescan > /dev/null; return 0; }\n'
          'dt_new "Rescan" 6 30 6 10 ru\n' % UPAPP)
# Read before quitting: Quit's confirm box clears every note on screen.
upath = scratch("desktop-upd.hibr")
open(upath, "w").write(fixture("%s. %s\n\ndt_open\n%s\ndt_run\ndt_close\n" % (load(MOD), WM, UPSESS)))
ut = Term(upath, env={"DT_TICK": "60", "XDG_DATA_HOME": UPDATA, "DT_NOTEMS": "60000"},
          rows=ROWS, cols=COLS, settle=0.6)
ut.keys([1.0, b"u"])
ut.until(lambda s: s.find("Up Probe was updated") is not None, 40)
sc = ut.screen()
ut.quit(b"qy", 1.0)
check("an app updated on disk is named in a note saying a restart loads it",
      sc.find("Up Probe was updated") is not None, sc)
check("and the bar wears the reload mark", "\u21bb" in sc.row(0) or "@" in sc.row(0), sc.row(0))
sc, _ = run(UPSESS, [1.0, b"u", 0.6, b"\x1b[21~", 0.4], env={"XDG_DATA_HOME": UPDATA, "DT_NOTEMS": "60000"})
check("and the hibr menu's Restart Desktop row says it would update",
      sc.find("Restart Desktop to Update") is not None, sc)
shutil.rmtree(UPDATA, True)

# And Files says when it has something new to draw (0.99.420), so it is no
# longer drawn on every frame for having no say: the Boxer measurement on
# the owner's mini PC counted files:nodirty once a frame, at 8 frames a
# second, with nothing in it changing.
check("and Files is never drawn for want of saying whether it changed",
      isinstance(dw, dict) and "files:nodirty" not in dw, dw)
rc, st = ctl("stats", "stop")
check("and stop ends the timing, the counts kept",
      rc == 0 and st.get("timing") is False and st.get("frames", 0) >= 1, st)
rc, j = ctl("move", "999", joined)
check("a window that is not there is refused, saying so", rc == 1 and j.get("error") == "no-window", j)
rc, j = ctl("move", fid, "nosuch")
check("and so is a display that is not", rc == 1 and j.get("error") == "no-display", j)

# A client that gives up before the answer lands must not take the desktop
# with it (Gitea #229). The reply went out through `printf ... >&"$c"`, an
# ordinary redirection, so a write to a socket whose peer had gone raised
# SIGPIPE -- whose default ends the process, and the process is the whole
# desktop: every window and every terminal's shell with it. The supervisor
# then restarts it, which is what "crashes multiple times when being used"
# looked like from outside, and what two `the desktop died on signal 13`
# lines in the owner's own log were.
#
# shutdown(SHUT_RD) rather than close() makes it certain rather than a
# race: the request already sent stays readable, so the desktop still gets
# as far as answering, and the answer has nowhere to land. With close()
# alone the desktop's own read and the client's exit are in a race, and a
# run where the read came first would pass against the broken code.
import socket as _sock

_p = os.path.join(JOIN, "hibr-ctl-%d" % os.getuid(), "desktop.ctl")
_gave = False
try:
    _c = _sock.socket(_sock.AF_UNIX, _sock.SOCK_STREAM)
    _c.settimeout(5)
    _c.connect(_p)
    _c.sendall(b'{"op":"windows"}\n')
    _c.shutdown(_sock.SHUT_RD)
    time.sleep(1.0)
    _c.close()
    _gave = True
except OSError as _e:
    _gave = str(_e)
t1.collect(0.5)
rc, j = ctl("windows")
check("a client that gives up before the answer lands does not kill the desktop",
      _gave is True and not t1.exited and rc == 0 and "windows" in j,
      (_gave, t1.exited, rc, j))

# The Control Panel gets a "Displays" pane (Slice D): every attached
# display drawn to scale from hold clients, dragged to reposition it
# (hold move on release); a "Primary:" dropdown to choose which one is
# primary (hold primary); right-click a rectangle for Detach (hold drop)
# or Identify (flash its own name on its own screen). There is no
# separate hibr-menu equivalent -- this pane is the one place for all
# of it.
t1.send(press(0, 1))
sc = t1.until("Control Panel")
cp = sc.find("Control Panel")
check("the hibr menu lists Control Panel", cp is not None, sc)
if cp is None:
    t1.close()
    report()
t1.send(press(*cp))
sc = t1.until("Displays")
dpy = sc.find("Displays")
if dpy is None:
    check("the Control Panel lists the Displays pane", False, sc)
    t1.close()
    report()
t1.send(press(*dpy))
# The pane is drawn by the Control Panel's own process, after the frame the
# click's marker names: wait for the thing, bounded (eight suites at once
# read the pane before it was drawn, 2026-12-05).
sc = t1.until(lambda s: s.find(primary) is not None and s.find(joined) is not None
              and s.find("New Programs Open On:") is not None, tries=150)
check("the Displays pane draws both attached displays by name",
      sc.find(primary) is not None and sc.find(joined) is not None, sc)
prim = sc.find("Primary:")
check("the Primary: dropdown sits on the same row as its label",
      prim is not None and sc.find_from("▾", prim[0]) is not None and
      sc.find_from("▾", prim[0])[0] == prim[0], sc)
newon = sc.find("New Programs Open On:")
check("and New Programs Open On has a row of its own, the display you work on by default",
      newon is not None and sc.find_from("▾", newon[0]) is not None and
      sc.find_from("▾", newon[0])[0] == newon[0] and
      "The Display I'm Work" in sc.row(newon[0]), sc)

# The pane list stays clickable while Displays is showing: the pane's own
# draw used to clear every hit region in the window, the list's included,
# so only the keys could leave it.
ap = sc.find("Appearance")
t1.send(press(ap[0], ap[1]))
t1.send(release(ap[0], ap[1]))
sc = t1.screen()
check("a click on the pane list leaves Displays for another pane",
      sc.find("Primary:") is None and sc.find("Theme") is not None, sc)
dpy = sc.find("Displays")
t1.send(press(dpy[0], dpy[1]))
t1.send(release(dpy[0], dpy[1]))
# The pane is drawn by its own process, so what is waited for is the pane,
# not the frame the click made.
sc = t1.until(lambda s: s.find("Program Scale:") is not None, 80)

# The dropdown's own displayed value also carries the primary's name, so
# every check below that cares about *where* a name is drawn (not just
# whether it appears at all) looks only below it, or it would just be
# reading the dropdown back to itself -- and so does Program Scale's
# (Blit #170), the last row of choices, whose display is the primary's
# until another is chosen.
canvas0 = (sc.find("Program Scale:") or (0, 0))[0] + 1

# The primary display always draws at this pane's own fixed anchor,
# whatever its real row/col is -- dragging a *different* display must
# never move it, only the rectangle actually being dragged.
ppos = sc.find_from(primary, canvas0)
lbl = sc.find_from(joined, canvas0)
t1.send(press(lbl[0], lbl[1]))
t1.send(drag(lbl[0] + 1, lbl[1] + 3))
t1.send(release(lbl[0] + 1, lbl[1] + 3))
r4 = subprocess.run([screen.HIBR, "-c", HOLDC + "hold clients desktop"],
                    env=dict(os.environ, **JENV), capture_output=True,
                    text=True)
row4 = next((ln.split() for ln in r4.stdout.splitlines()
             if ln.split() and ln.split()[0] == joined), None)
check("dragging a display's own rectangle repositions it",
      row4 is not None and row4[2] != "80", r4.stdout)
t1.collect(0.5)
sc = t1.screen()
check("...and leaves the primary display drawn exactly where it was",
      sc.find_from(primary, canvas0) == ppos, sc)

# The primary display's own rectangle is the picture's fixed anchor, so
# it cannot be dragged at all -- attempting to is a no-op, not a move.
r4b = subprocess.run([screen.HIBR, "-c", HOLDC + "hold clients desktop"],
                     env=dict(os.environ, **JENV), capture_output=True,
                     text=True)
rowp_before = next((ln.split() for ln in r4b.stdout.splitlines()
                    if ln.split() and ln.split()[0] == primary), None)
ppos2 = sc.find_from(primary, canvas0)
t1.send(press(ppos2[0], ppos2[1]))
t1.send(drag(ppos2[0] + 2, ppos2[1] + 5))
t1.send(release(ppos2[0] + 2, ppos2[1] + 5))
r4c = subprocess.run([screen.HIBR, "-c", HOLDC + "hold clients desktop"],
                     env=dict(os.environ, **JENV), capture_output=True,
                     text=True)
rowp_after = next((ln.split() for ln in r4c.stdout.splitlines()
                   if ln.split() and ln.split()[0] == primary), None)
check("dragging the primary display's own rectangle is a no-op",
      rowp_before == rowp_after, r4b.stdout + "\n" + r4c.stdout)

# The dropdown is the one reliable way to change which display is
# primary: open it, choose the other one. The list picker's own row for
# "Displays" must still read correctly afterward -- the display that
# used to be primary can now have a negative offset from the new one,
# which is exactly what put a rectangle on top of the category list
# before this was fixed.
t1.collect(0.5)
sc = t1.screen()
prim = sc.find("Primary:")
# Where its own mark is drawn: the dropdowns line up after the longest
# label, which is not a width to write down here.
pdrop = sc.find_from("\u25be", prim[0]) if prim else None
t1.send(press(prim[0], (pdrop or prim)[1]))
sc = t1.screen()
check("the dropdown opens with a choice for each attached display",
      sc.find_from(joined, prim[0]) is not None, sc)
item = sc.find_from(joined, prim[0] + 1)
t1.send(press(item[0], item[1]))
r5 = subprocess.run([screen.HIBR, "-c", HOLDC + "hold clients desktop"],
                    env=dict(os.environ, **JENV), capture_output=True,
                    text=True)
row5 = next((ln.split() for ln in r5.stdout.splitlines()
             if ln.split() and ln.split()[0] == joined), None)
check("choosing a display from the dropdown makes it primary",
      row5 is not None and row5[-1] == "1", r5.stdout)
t1.collect(1.0)
t2.collect(1.0)
sc = t1.screen()
check("the pane list's own row is still intact, not overlapped",
      sc.find("Displays") is not None, sc)
check("...and the bar follows the new primary onto the other terminal",
      t2.screen().find("Home") is not None, sc)

# Right-click a rectangle for Detach and Identify -- joined's, not
# primary's: Identify flashes its own name in the middle of its own
# screen, and checking it on the terminal without the Control Panel
# open (joined is t2's own display) avoids the flash landing under the
# pane list or the dropdown this same window also draws.
lbl3 = sc.find_from(joined, canvas0)
if lbl3 is None:
    check("right-clicking a rectangle offers Detach and Identify", False, sc)
    t1.close()
    report()
t1.send(press(lbl3[0], lbl3[1], 2))
sc = t1.until(lambda s: s.find("Detach") is not None and s.find("Identify") is not None)
check("right-clicking a rectangle offers Detach and Identify",
      sc.find("Detach") is not None and sc.find("Identify") is not None, sc)
ident = sc.find("Identify")
if ident is None:
    t1.close()
    report()
t1.send(press(ident[0], ident[1]))
sc2 = t2.until("│ %s │" % joined)
check("choosing Identify flashes the display's own name on its own screen",
      sc2.find("│ %s │" % joined) is not None, sc2)

# Detach, on a third display joined just for this, so the two the checks
# below still use stay attached: right-click its rectangle, choose Detach,
# and that terminal is let go, told why: it was switched off.
t3 = Term(SESSION, "--join", env=jenv("dpc"), cols=40, settle=1.5)
r6 = subprocess.run([screen.HIBR, "-c", HOLDC + "hold clients desktop"],
                    env=dict(os.environ, **JENV), capture_output=True,
                    text=True)
third = next((ln.split()[0] for ln in r6.stdout.splitlines()
              if ln.split() and ln.split()[0] not in (primary, joined)), None)
t1.collect(1.0)
sc = t1.screen()
# A display's rectangle is drawn to scale, and a narrow one shows only as
# much of its name as fits -- a 40-column terminal's may read only its
# first letters -- so it is found as the label that starts its name
# without being another's.
def thirdlabel(s):
    """Where the third display's rectangle names itself, or None."""
    jrow = s.find_from(joined, canvas0)
    if third and jrow:
        for m in re.finditer(r"│([^│┌┐└┘ ]+)", s.row(jrow[0])):
            txt = m.group(1)
            if third.startswith(txt) and txt not in (primary, joined):
                return jrow[0], m.start(1)
    return None


sc = t1.until(lambda s: thirdlabel(s) is not None)
lbl6 = thirdlabel(sc)
if lbl6:
    t1.send(press(lbl6[0], lbl6[1], 2))
    det = t1.until("Detach").find("Detach")
    if det:
        t1.send(press(det[0], det[1]))
t3.until(lambda s: b"[desktop: switched off" in t3.out)
r7 = subprocess.run([screen.HIBR, "-c", HOLDC + "hold clients desktop"],
                    env=dict(os.environ, **JENV), capture_output=True,
                    text=True)
check("Detach on a display's rectangle switches that terminal off",
      third is not None and lbl6 is not None and
      b"[desktop: switched off" in t3.out and third not in r7.stdout,
      r6.stdout + "\n" + r7.stdout + "\n" + t3.out.decode(errors="replace"))
t3.close()

t1.collect(0.5)
sc = t1.screen()
close = sc.find("x├")
t1.send(press(close[0], close[1]))

# A display put *above* the primary can only say so with a negative row,
# and the Displays pane sends exactly that. hold measured the union from
# 0,0 to the furthest edge any client reached and never looked at a
# minimum, so such a client was outside the union altogether: `tm_at`
# answers null for every row it covers, so it drew nothing at all -- no
# wallpaper, no menu could open on it, and no window could be moved onto
# it. Measured on the owner's own two-display session as
# `client-6 -68 3 64 213 0` beside a union of 64x216 (Gitea #257).
#
# hold normalises a negative origin away now, and that moves the
# **primary** -- so the other half is the desktop moving what a person
# arranged along with it, or every window would keep its union row and
# end up straddling the join. The two deltas are compared rather than
# the window's own row asserted, because what matters is that the
# window did not move *relative to the display it is on*.


def holdrun(*a):
    """A hold command against this session's own server."""
    return subprocess.run([screen.HIBR, "-c", HOLDC + " ".join(a)],
                          env=dict(os.environ, **JENV), capture_output=True,
                          text=True, timeout=20)


def holdto(name, r, c):
    """Put a display at r,c in hold's own frame: hold move counts from the
    primary display since 0.99.256 (Gitea #297), so the primary's place,
    whichever display that is now, is taken off first."""
    pr = pc = 0
    for ln in holdrun("hold clients desktop").stdout.splitlines():
        f = ln.split()
        if len(f) >= 6 and f[-1] == "1":
            pr, pc = int(f[1]), int(f[2])
    return holdrun("hold move desktop %s %d %d" % (name, int(r) - pr, int(c) - pc))


rc, j = ctl("move", fid, primary)
t1.collect(1.0)
rc, dw0 = ctl("displays")
rc, ww0 = ctl("windows")
# Where the join actually sits, so it goes back there afterwards: the
# sections below are written against a side-by-side arrangement, and
# putting it back at 0,0 would stack it on the primary instead.
jwas = next((r[1] + " " + r[2] for r in
             [ln.split() for ln in holdrun("hold clients desktop").stdout.splitlines()
              if ln.split()] if r[0] == joined), "0 0")
holdto(joined, -12, 0)
time.sleep(2.5)
t1.collect(1.0)
cl = [ln.split() for ln in holdrun("hold clients desktop").stdout.splitlines()
      if ln.split()]
check("a display moved above the primary is taken into the union rather "
      "than left outside it",
      bool(cl) and all(int(r[1]) >= 0 and int(r[2]) >= 0 for r in cl), cl)
rc, dw1 = ctl("displays")
rc, ww1 = ctl("windows")


def dpyrow(d, nm):
    return next((x["row"] for x in d.get("displays", []) if x["name"] == nm), None)


def winrow(w, i):
    return next((x["row"] for x in w.get("windows", []) if str(x["id"]) == i), None)


pd = None
if dpyrow(dw0, primary) is not None and dpyrow(dw1, primary) is not None:
    pd = dpyrow(dw1, primary) - dpyrow(dw0, primary)
wd = None
if winrow(ww0, fid) is not None and winrow(ww1, fid) is not None:
    wd = winrow(ww1, fid) - winrow(ww0, fid)
check("and the primary moved down by the room it made for it",
      pd == 12, (pd, dw0, dw1))
check("so the window on it moved with it, rather than staying at its own "
      "union row and straddling the join",
      wd is not None and wd == pd, (wd, pd, ww0, ww1))
# Both go back, and the primary first: hold only takes a *negative*
# minimum out, so moving the join alone would leave the primary at the
# row the shift put it on, and every section below is written against
# the primary being at the union's own top-left.
holdto(primary, 0, 0)
time.sleep(1.0)
holdto(joined, *jwas.split())
time.sleep(2.0)
t1.collect(1.0)
t2.collect(1.0)

# The panel can change which display is primary, live: hold primary
# nudges the program to notice (hd_poke, the same SIGWINCH a fresh attach
# already gets), and dt_size re-reads hold clients rather than a
# heuristic -- the bar and icons should move to follow whichever display
# picks it up.
subprocess.run([screen.HIBR, "-c",
                HOLDC + "hold primary desktop %s" % joined],
               env=dict(os.environ, **JENV), capture_output=True)
t1.collect(1.0)
t2.collect(1.0)
sc1b = t1.screen()
sc2b = t2.screen()
check("making the joined display primary moves the bar to follow it",
      sc2b.find("Home") is not None, sc2b)
check("...and it leaves the display that used to be primary",
      sc1b.find("Home") is None, sc1b)

t2.send(b"\x1c", settle=0.5)
check("ctrl-\\ detaches just the joined terminal",
      b"[desktop: detached" in t2.out, t2.out.decode(errors="replace"))
t2.close()
r2 = subprocess.run([screen.HIBR, "-c", HOLDC + "hold list"],
                    env=dict(os.environ, **JENV), capture_output=True,
                    text=True)
check("the first one is still there, unaffected",
      "desktop" in r2.stdout, r2.stdout)
rc, j = ctl("move", fid, joined)
check("a move to the display that detached says it is detached", rc == 1 and j.get("error") == "detached", j)

t1.send(MENUKEY)
t1.send(b"q", settle=1.0)
t1.collect(0.5)
check("quitting from the first ends the whole session",
      b"[desktop ended" in t1.out, t1.out.decode(errors="replace"))
t1.close()
check("and its control socket is gone with it",
      not os.path.exists(os.path.join(JOIN, "hibr-ctl-%d" % os.getuid(), "desktop.ctl")),
      os.listdir(JOIN))
unjoin()

# Blit's own launch (#98): the primary held as --session blit with a
# display name, the supervisor on as it is outside the harness, an
# auxiliary --join with its own name, and desktop ctl reached the way Blit
# reaches it, through session.hibr ctl. The socket is there once both are
# attached, lists both displays by name, and moves and resizes a window;
# the desktop log says where it listens. PATH holds hibr and nothing else,
# as in Blit's guest, which has busybox and no applet links: the socket's
# folder was made by /bin/mkdir, so there it never was, and neither was the
# log's (0.99.43; mkdir and rm are builtins now). Since 0.99.44 mv is too,
# and About Me is read with no head (Gitea #99): no session here may print
# a command not found.
BL = tempfile.mkdtemp(prefix="hibr-blit-")
os.makedirs(os.path.join(BL, "bin"))
os.symlink(screen.HIBR, os.path.join(BL, "bin", "hibr"))
BENV = {"HOME": BL, "TMPDIR": BL, "XDG_CONFIG_HOME": os.path.join(BL, "config"),
        "XDG_STATE_HOME": os.path.join(BL, "state"), "XDG_DATA_HOME": os.path.join(BL, "data"),
        "HIBR_MODPATH": tree("build/mods"), "DT_SUPERVISE": "on",
        "PATH": os.path.join(BL, "bin")}


def bctl(*a):
    r = subprocess.run([screen.HIBR, SESSION, "ctl", "--session", "blit"] + list(a),
                       env=dict(os.environ, **BENV), capture_output=True, text=True, timeout=20)
    try:
        return r.returncode, json.loads(r.stdout)
    except ValueError:
        return r.returncode, {"raw": r.stdout + r.stderr}


b1 = Term(SESSION, "--session", "blit", "--name", "display-1", env=BENV, cols=80, settle=2.5)
b2 = Term(SESSION, "--session", "blit", "--join", "--name", "display-2", env=BENV, cols=60, settle=2.0)
bsock = os.path.join(BL, "hibr-ctl-%d" % os.getuid(), "blit.ctl")
deadline = time.time() + 10
while not os.path.exists(bsock) and time.time() < deadline:
    time.sleep(0.2)
check("a supervised held desktop launched as Blit launches it has its control socket",
      os.path.exists(bsock), sorted(os.listdir(BL)))
rc, j = bctl("displays")
check("and session.hibr ctl displays names both displays",
      rc == 0 and sorted(d["name"] for d in j.get("displays", [])) == ["display-1", "display-2"], j)
hp = b1.until("Home").find("Home")
bw = []
# Up to three times on a slow box: two presses a desktop takes more than DT_DBLMS
# between are two clicks, and a person tries again.
for _ in range(slow.by(3)):
    if hp and not bw:
        b1.send(press(hp[0], hp[1]) + press(hp[0], hp[1]))
    deadline = time.time() + 2 * slow.by(3)
    while not bw and time.time() < deadline:
        b1.collect(0.3)
        rc, j = bctl("windows")
        bw = [w for w in j.get("windows", []) if w["title"].startswith("Files")]
check("a window opened there is listed", rc == 0 and len(bw) == 1, j)
bid = str(bw[0]["id"]) if bw else "0"
rc, j = bctl("move", bid, "display-2")
b2.collect(1.0)
check("moved to the auxiliary display, which draws it",
      rc == 0 and j.get("ok") and b2.screen().find("Files") is not None, (j, str(b2.screen())))
rc, j = bctl("resize", bid, "12", "40")
check("and resized", rc == 0 and j.get("h") == 12 and j.get("w") == 40, j)
rc, j = bctl("resize", bid, "12", "200")
rc2, j2 = bctl("windows")
bw = [w for w in j2.get("windows", []) if str(w["id"]) == bid]
check("a size the joined display cannot hold is refused, the window as it was",
      j.get("error") == "bad-geometry" and bw and bw[0]["h"] == 12 and bw[0]["w"] == 40, (j, j2))
blog = os.path.join(BL, "state", "hibr", "desktop.log")
check("the desktop log says where its control socket listens, made with no mkdir on PATH",
      os.path.exists(blog) and "control socket: listening at" in open(blog).read(),
      open(blog).read()[-800:] if os.path.exists(blog) else "no log")
b2.close()
b1.send(MENUKEY)
b1.send(b"q", settle=1.0)
b1.close()
subprocess.run([screen.HIBR, "-c", HOLDC + "hold kill blit"], env=dict(os.environ, **BENV), capture_output=True)
shutil.rmtree(BL, True)

# A ctl resize is measured against the display the window is on (#100):
# under Blit the desktop's own screen is only the primary's surface, so a
# window moved to a joined display at column 128 was clamped to nothing by
# the 128 columns and every resize there refused. Here the display list is
# given, so a horizontal pair as Blit has, a vertical one and two panes
# can each be tried without hold.
# The window manager's own idea of a window (dt_iswin, dt_wins) comes from
# windows.hibr, read first so the stubs below still stand in for the rest.
GEO = """declare -gA DT
dt_ticker() { :; }
. %s
DT_MINH=4 DT_MINW=12 DT_FOCUS= DT_WS=1 DT_WSN=1 HIBR_HOLD=
dt_ticker() { :; }; dt_want() { :; }; dt_rslog() { :; }; dt_hidden() { return 1; }
console() { :; }
dt_movewin() { DT[$1]["row"]=$2; DT[$1]["col"]=$3; }
. %s
DT[1]["title"]=Files DT[1]["app"]=files DT[1]["row"]=1 DT[1]["col"]=2 DT[1]["h"]=10 DT[1]["w"]=34
DT_ROWS=48 DT_COLS=128
dt_ctldlist() { ret "$LAYOUT"; }
LAYOUT=$'display-47 0 0 48 128 1\\ndisplay-48 0 128 48 128 0'
x := dt_ctlmove 1 display-48; echo "$x"
x := dt_ctlresize 1 20 60; echo "$x"
x := dt_ctlresize 1 20 200; echo "$x"
x := dt_ctlwindows; echo "$x"
LAYOUT=$'top 0 0 24 80 1\\nbottom 24 0 24 80 0'
DT[1]["row"]=30 DT[1]["col"]=5
x := dt_ctlresize 1 18 70; echo "$x"
x := dt_ctlresize 1 19 70; echo "$x"
LAYOUT=$'left 0 0 40 60 1\\nright 0 60 40 60 0'
DT[1]["row"]=2 DT[1]["col"]=61
x := dt_ctlresize 1 38 59; echo "$x"
x := dt_ctlresize 1 38 60; echo "$x"
""" % (tree("programs/desktop/wm/windows.hibr"), tree("programs/desktop/wm/ctl.hibr"))
geo = [json.loads(l) for l in subprocess.run([screen.HIBR, "-c", GEO], capture_output=True,
                                              text=True, timeout=20).stdout.splitlines()]
check("a window moved to a display joined beside a 128-column primary resizes there",
      len(geo) == 8 and geo[0]["col"] == 128 and geo[1].get("ok") and geo[1]["w"] == 60, geo)
check("a size that does not fit is refused whole, and windows still says the last good one",
      len(geo) == 8 and geo[2].get("error") == "bad-geometry"
      and geo[3]["windows"][0]["h"] == 20 and geo[3]["windows"][0]["w"] == 60, geo)
check("on a display below another, as far as its bottom edge and no further",
      len(geo) == 8 and geo[4].get("ok") and geo[5].get("error") == "bad-geometry", geo)
check("and in the right of two panes, as far as its right edge",
      len(geo) == 8 and geo[6].get("ok") and geo[7].get("error") == "bad-geometry", geo)

# A language (#68): every string the desktop draws through its widgets is
# looked up in the catalogue. The pseudo-language xx marks each one, so a
# menu, an item or an icon still in plain English is one that bypassed the
# lookup. English itself is every other test in this file.
sc, raw = run('dt_new Files 12 40 3 4 files', feed=[b"\x1b[21~"], pre=APPS,
              env={"DT_LANG": "xx"})
check("in a language the menu bar is translated, item by item",
      sc.find("⟦File⟧") is not None and sc.find("⟦Window⟧") is not None, sc)
# Screen Saver rather than the About item: that one follows the front app
# now, and this run has one focused, so its text comes from a template
# rather than being a literal catalogue key (Gitea #119).
check("and the menus and the desktop's icons",
      sc.find("⟦Screen Saver⟧") is not None
      and sc.find("⟦Home⟧") is not None, sc)
# A window's own title said which app and what it held by building the
# string itself -- `dt_retitle "$id" "Files [$t]"` -- so the key would have
# carried the person's own folder and no catalogue could hold it: every
# window frame in a translated desktop read English (Gitea #202). The app's
# name is the key it already has from its dt_app line, and the detail is
# left alone, being a path.
# Its own run, with no menu open: F10 above drops the hibr menu over the
# window's title bar, so the frame this reads is not on screen there.
sct, _ = run('dt_new Files 12 40 3 4 files', pre=APPS, env={"DT_LANG": "xx"})
check("a window's own title is translated, and the detail in it is not",
      sct.find("⟦Files⟧ [") is not None, sct)

# A checkmark item is a menu item like any other and goes through the same
# dt_row -- but tools/strings.py did not scrape dt_mark, so none of their
# labels was ever in the catalogue and every one stayed English in a
# translated desktop, with nothing able to notice: 992-strings.t asks
# whether every string the scraper found is listed, not whether everything
# reaching dt_tr was found (Gitea #137). View > Desktop Icons is one.
# F10 opens the bar on the hibr menu; File, Edit, then View.
sc, raw = run("", feed=[b"\x1b[21~", b"\x1b[C", b"\x1b[C", b"\x1b[C"], pre=APPS,
              env={"DT_LANG": "xx"})
check("a checkmark item's own label is translated too",
      sc.find("⟦Desktop Icons⟧") is not None, sc)

# The Edit menu built its labels by padding the shortcut into them, so what
# reached dt_tr was "Undo       alt-z" -- a string no catalogue can hold,
# since it carries the person's own key (Gitea #200). The label and the
# shortcut are two things now, and both have to be on screen: translated,
# and still saying which key.
sc, raw = run("", feed=[b"\x1b[21~", b"\x1b[C", b"\x1b[C"], pre=APPS,
              env={"DT_LANG": "xx"})
check("the Edit menu's items are translated, shortcut and all",
      sc.find("⟦Undo⟧") is not None and sc.find("⟦Paste⟧") is not None, sc)
check("and each still says which key it is",
      sc.find("alt-z") is not None and sc.find("alt-v") is not None, sc)

# The shortcut is a field of its own, so the column it ends in is worked out
# from the shortcut actually bound rather than from a padding somebody chose:
# a longer chord widens the menu and every row still lines up, which is the
# question a fixed `%-11s` could not answer.
sc, raw = run("", feed=[b"\x1b[21~", b"\x1b[C", b"\x1b[C"],
              pre=APPS + 'DT_KEYS["paste"]=ctrl-alt-shift-v\n')
rows = [sc.row(r) for r in range(1, 10)]
ends = sorted({r.rstrip().rfind(k) + len(k) for r, k in
               ((x, y) for x in rows for y in ("alt-z", "alt-y", "alt-c",
                                               "alt-x", "ctrl-alt-shift-v"))
               if k in r})
check("a longer shortcut widens the menu and every row still ends together",
      len(ends) == 1 and any("ctrl-alt-shift-v" in r for r in rows), rows)

# Text an app draws itself goes through dt_tput: in xx it is marked too.
sc, raw = run('dt_new "About This Computer" 16 56 2 2 about', pre=APPS,
              env={"DT_LANG": "xx"})
check("text an app draws itself is translated: About's own labels",
      sc.find("\u27e6Hostname:") is not None, sc)

# Mirrored layout (#68, ADR 0033): with a right-to-left language the bar
# runs from the right edge, the application menu and the clock at the left;
# a window's buttons and title swap sides. xy is a right-to-left pseudo-
# language; English unchanged unless DT_MIRROR=on.
XY = {"DT_LANG": "xy"}
sc, raw = run(ONE, env=XY)
bar = sc.row(0).rstrip()
check("mirrored, the hibr menu is at the right edge and the app menu at the left",
      bar.endswith("\u270e") and bar.lstrip().startswith("Hello") is False
      and "\u25be" in bar[:16], bar)
check("and a window's buttons are on the left, its title on the right",
      re.search(r"\u250c.?\u2524x", sc.row(6)) is not None and
      sc.row(6).find("Hello") > sc.row(6).find("x"), sc.row(6))
sc, raw = run(ONE, feed=[press(6, 12), release(6, 12)], env=XY)
check("the close button is where it is drawn: a click on it closes the window",
      sc.find("Hello") is None, sc)
sc, raw = run(ONE, feed=[press(0, COLS - 2)], env=XY)
check("a click on the rightmost title opens the hibr menu under it",
      sc.find("\u27eaAbout This Computer") is not None, sc)
sc, raw = run(ONE, env={"DT_MIRROR": "on"})
check("DT_MIRROR=on mirrors English too",
      sc.row(0).rstrip().endswith("\u270e"), sc.row(0))
sc, raw = run(ONE)
check("and English is not mirrored by default",
      sc.row(0).lstrip().startswith("\u270e"), sc.row(0))

# The desktop's own words follow the system's language (Gitea #526): with
# no DT_LANG of its own, a system in Arabic is a desktop in Arabic; and
# what the desktop starts is given the system's locale -- LANG and the
# formats it sets, and a format it does not set taken away, so an inherited
# one cannot speak over it -- while desktop.json keeps none of it.
LOCD = tempfile.mkdtemp(prefix="hibr-loc-")
LOCF = os.path.join(LOCD, "locale.conf")
open(LOCF, "w").write('LANG="ar_SA.UTF-8"\n')
sc, _ = run(ONE, env={"DT_LOCFILES": LOCF, "DT_LANG": None})
bar = sc.row(0).rstrip()
check("with no language of its own, the desktop speaks the system's",
      re.search(r"[\u0600-\u06ff\ufb50-\ufeff]", bar) is not None and
      "File" not in bar, bar)
open(LOCF, "w").write("LANG=en_GB.UTF-8\nLC_TIME=ar_SA.UTF-8\n")
LOCOUT = os.path.join(LOCD, "env")
LOCCONF = os.path.join(LOCD, "conf")
sc, _ = run('sh -c \'echo "${LANG-} ${LC_TIME-} ${LC_NUMERIC-unset}"\' > %s\n'
            'dt_save\n%s' % (LOCOUT, ONE),
            env={"DT_LOCFILES": LOCF, "LC_NUMERIC": "fr_FR.UTF-8",
                 "XDG_CONFIG_HOME": LOCCONF})
got = open(LOCOUT).read().split() if os.path.exists(LOCOUT) else []
check("what the desktop starts has the system's locale, and a format the "
      "system does not set is taken away",
      got == ["en_GB.UTF-8", "ar_SA.UTF-8", "unset"], got)
lconf = screen.conftext(os.path.join(LOCCONF, "hibr", "desktop.json"))
check("and desktop.json keeps no copy of it",
      bool(lconf) and "LANG" not in lconf and "LC_" not in lconf and
      "DT_LANG" not in lconf, lconf)
shutil.rmtree(LOCD, True)
# The one shipped translation (#68, ADR 0032): Arabic is a real catalogue,
# not a pseudo-language, and it is right to left, so choosing it both
# translates the desktop and mirrors it with no other setting.
sc, raw = run(ONE, env={"DT_LANG": "ar"})
bar = sc.row(0).rstrip()
# The cells hold the shaped forms the uni module chose (U+FExx), not the
# letters the catalogue is written in, so the check is "Arabic, and no
# English left on the bar" rather than one spelling of one word.
check("the bundled Arabic catalogue translates the desktop and mirrors it",
      re.search(r"[\u0600-\u06ff\ufb50-\ufeff]", bar) is not None and
      "File" not in bar and "Edit" not in bar and bar.endswith("\u270e"), bar)
# Who puts that text in display order depends on the terminal (ADR 0031):
# with nothing saying otherwise hibr does it, and the cells hold the shaped
# forms; where the terminal does its own -- kitty shapes with HarfBuzz,
# which orders the run with it -- hibr must not, or the two reversals cancel
# and Arabic reads left to right. The harness says nothing about the
# terminal, so this is the one place that does.
check("by default hibr orders it: the cells hold shaped forms",
      re.search(r"[\ufb50-\ufeff]", bar) is not None, bar)
sc, raw = run(ONE, env={"DT_LANG": "ar", "KITTY_WINDOW_ID": "1"})
kbar = sc.row(0).rstrip()
check("in kitty it leaves the ordering to the terminal: the letters as written",
      re.search(r"[\u0600-\u06ff]", kbar) is not None and
      re.search(r"[\ufb50-\ufeff]", kbar) is None, kbar)
sc, raw = run(ONE, env={"DT_LANG": "ar", "KITTY_WINDOW_ID": "1", "DT_BIDI": "on"})
check("and saying hibr outright still orders it there",
      re.search(r"[\ufb50-\ufeff]", sc.row(0)) is not None, sc.row(0))

# The rest of the desktop turns round as well: the icons start from the
# left edge, the Control Strip docks right, notes stack from the top-left
# corner, a tiled workspace's main window is on the right, and Control
# Panel's list of panes is on the right of its divider.
d, env, pre, home, backup, usb, src = desk()
sc, raw = run("", env=dict(env, **XY), pre=pre)
check("mirrored, the desktop's icons start from the left edge",
      sc.find("Home") is not None and sc.find("Home")[1] < 10 and
      sc.find("Trash") is not None and sc.find("Trash")[1] < 10, sc)
shutil.rmtree(d, True)
d = tempfile.mkdtemp(prefix="hibr-strip-")
sc, _ = run("", env=dict(XY, XDG_CONFIG_HOME=d), pre=CSSRC)
strip = [r for r in range(ROWS) if sc.row(r).rstrip().endswith("]")]
check("the Control Strip docks at the right", len(strip) == 1 and
      sc.row(strip[0]).find("\u25c2") > 0, sc)
shutil.rmtree(d, True)
p = "/tmp/hibr-desktop-%d.hibr" % os.getpid()
open(p, "w").write(fixture("%s. %s\ndt_open\ndt_note \"Corner\"\ndt_run\ndt_close\n"
                   % (load(MOD), WM)))
t = Term(p, env=dict(XY, DT_TICK="300"), rows=ROWS, cols=COLS, settle=0.5)
sc = t.screen()
t.quit(None, 1.0)
os.unlink(p)
hit = sc.find("Corner")
check("notes stack from the top-left corner", hit is not None and
      hit[0] <= 4 and hit[1] <= 6, sc)
sc, _ = run(W3, env=XY)
one, two = sc.find("One"), sc.find("Two")
check("a tiled workspace's main window is on the right, the stack on the left",
      one is not None and two is not None and one[0] == 1 and
      one[1] > COLS // 2 and two[1] < COLS // 2, sc)
CPAN = (APPS + 'DT_BARDIRS+=("$DT_HERE/menubar")\ndt_menubar\nCP_PANEDIRS+=("%s")\ncp_panes\n'
        % tree("programs/desktop/control-panel"))
XYPANEL = 'dt_new Panel 22 70 1 4 panel'
sc, _ = run(XYPANEL, env=XY, pre=CPAN)
# A pane's own title rather than the word Search: the Control Panel had a
# `Search…` box of its own at the top of this list until 0.99.193, and the
# search is the desktop's one search now -- drawn on the window's bottom
# row and only once `/` has asked for it (widgets/search.hibr).
srch = sc.find("Displays")
bar = [c for c in range(COLS) if sc.at(5, c) == "\u2502"][1]
check("Control Panel's list of panes is on the right, its body on the left",
      srch is not None and srch[1] > 50 and
      0 <= sc.row(2).find("Bluetooth System") < bar, sc)
disp = sc.find("Displays")
sc, _ = run(XYPANEL, feed=[press(disp[0], disp[1]), release(disp[0], disp[1])],
            env=XY, pre=CPAN)
check("and a click on a pane in it opens that pane",
      sc.find("Displays") is not None and
      re.search(r"\d\d:\d\d:\d\d", sc.row(2)) is None, sc)
def barrun(env, want, after=(), pre="", session="", then=None):
    """The screen once want is on it, and after that whatever after sends
    -- and, given then, once then holds: a key is waited for by its idle
    marker, but what it opens may come a frame later, and a fixed pause
    for it missed under a loaded gate.
    An item on the bar or the strip is its own process's (ADR 0050), which
    starts beside the desktop and says what it shows once it has read what
    it reads, so the screen is read when that has come, never at a guess."""
    path = scratch("desktop-barrun.hibr")
    open(path, "w").write("%s. %s\n%s\ndt_open\n%s\ndt_run\ndt_close\n"
                          % (load(MOD), WM, fixture(pre), fixture(session)))
    t = Term(path, env=dict({"DT_TICK": "60"}, **env), rows=ROWS, cols=COLS,
             settle=0.5)
    # Bounded well past what a loaded gate takes: it is waited for, and
    # a pass ends the wait at once.
    sc = t.until(want, 150 * slow.by(4))
    if after:
        t.keys(after)
        sc = t.until(then, 100 * slow.by(4)) \
            if then else t.screen()
        sc = sc or t.screen()
    t.quit(b"qy", 1.0)
    os.unlink(path)
    return sc


def onbar(text):
    """Whether text is on the bar."""
    return lambda s: text in s.row(0)


def atglyph(text, off, act):
    """A press or a release on the first cell text is drawn at, off cells
    into it, wherever that is on the screen as it stands."""
    def at(s):
        r, c = s.find(text) or (0, 0)
        return act(r, c + off)
    return at


# The language row shows the system's (Gitea #526): a system of its own
# here, with tests/locfake standing in for localectl and locale(1).
XYLOCD = tempfile.mkdtemp(prefix="hibr-xyloc-")
XYLOCF = os.path.join(XYLOCD, "locale.conf")
open(XYLOCF, "w").write("LANG=en_GB.UTF-8\n")
XYLOC = dict(XY, PATH=tree("tests/locfake") + ":" + os.environ["PATH"],
             DT_LOCFILES=XYLOCF, LOCFAKE_FILE=XYLOCF, LC_ALL="")
# The pane's rows come once its process has read the system's languages,
# so the screen is read when the row's dropdown is there.
DROPAT = lambda s: "\u25be" in s.row(2)
sc = barrun(XYLOC, DROPAT, pre=CPAN, session=XYPANEL + " language")
row = sc.row(2)
check("a pane's rows put the value at the left and the label at the right",
      re.match(r"\S*\u2502 .*English.* +\u25be +\S", row) is not None and
      row.rstrip().find("Language") > row.find("\u25be"), row)
drop = row.index("\u25be") if "\u25be" in row else 0
sc = barrun(XYLOC, DROPAT, [press(2, drop), release(2, drop), 0.4], pre=CPAN,
            session=XYPANEL + " language")
check("and its dropdown opens from where it is drawn",
      sc.find("Arabic (Saudi Arabia)") is not None, sc)
shutil.rmtree(XYLOCD, True)
sc, _ = run(XYPANEL, feed=[press(5, bar), drag(5, bar - 8), release(5, bar - 8)],
            env=XY, pre=CPAN)
check("dragging its divider left widens the list, as it is on the right",
      sc.find("Displays") is not None and sc.find("Displays")[1] < srch[1] - 4,
      sc)

# Files mirrored: names at the right in each view, the icon grid from the
# right, and a click on a tile or a column heading reaching what is drawn.
FBD = tempfile.mkdtemp(prefix="hibr-fbm-")
for nm in ("alpha.txt", "beta.md", "c"):
    open(os.path.join(FBD, nm), "w").write("x" * (1000 * len(nm)))
os.mkdir(os.path.join(FBD, "sub"))
# The view through Files' own setting, a folder never shown before opening
# as FB_DEFAULTVIEW: Files' state is its own process's, never the session's.
FBM = 'dt_new Files 14 60 2 4 files "%s"' % FBD
sc, _ = run(FBM, env=XY, pre=APPS + "FB_DEFAULTVIEW=list\n")
row = [sc.row(r) for r in range(ROWS) if "alpha.txt" in sc.row(r)][0]
check("mirrored, Files' list puts each name at the right",
      row.index("alpha.txt") > 40 and row.index("alpha.txt") + 9 + 1 ==
      row.index("\u2502", 10), row)
sc, _ = run(FBM, env=XY, pre=APPS + "FB_DEFAULTVIEW=icons\n")
a = sc.find("alpha.txt")
sc, _ = run(FBM, env=XY, pre=APPS + "FB_DEFAULTVIEW=icons\n",
            feed=[press(a[0] - 1, a[1]), release(a[0] - 1, a[1])])
check("and a click on an icon selects the one drawn there",
      sc.find("2 of 4") is not None, sc)
sc, _ = run(FBM, env=XY, pre=APPS + "FB_DEFAULTVIEW=details\n",
            until=lambda s: s.find("Size") is not None)
z = sc.find("Size")
check("Files in details view draws its Size heading to click", z is not None, sc)
sc, _ = run(FBM, env=XY, pre=APPS + "FB_DEFAULTVIEW=details\n",
            feed=[press(z[0], z[1]), release(z[0], z[1])] if z else [])
check("and a click on a heading sorts by the column under it",
      re.search(r"Size[\u25b2\u25bc]", sc.text()) is not None, sc)
sc, _ = run('dt_filepick save "Save As" "All files:*" "%s" new.txt : 0' % FBD,
            env=XY)
nm, ty, sub = sc.find("Name:"), sc.find("Type:"), sc.find("sub/")
check("the file dialog mirrors: its list and Name at the right, Type at the left",
      nm is not None and ty is not None and sub is not None and
      nm[1] > ty[1] and sub[1] > COLS // 2, sc)
shutil.rmtree(FBD, True)

# The file dialog's preview draws a picture as a picture, and calls a file
# with a NUL in it binary: both were read as text, and a line is cut at its
# first NUL, so About Me's picker showed a PNG as rows of random characters
# (Gitea #302). The selection starts on .., so one key down is blob.dat and
# two are pic.png.
import struct as _st302, zlib as _zl302
FPD = tempfile.mkdtemp(prefix="hibr-fpd-")
_raw = b"".join(b"\x00" + bytes(v for x in range(48)
                                for v in ((x * 5) % 256, (y * 8) % 256, 90))
                for y in range(32))


def _chunk302(tag, data):
    return (_st302.pack(">I", len(data)) + tag + data
            + _st302.pack(">I", _zl302.crc32(tag + data)))


open(os.path.join(FPD, "pic.png"), "wb").write(
    b"\x89PNG\r\n\x1a\n"
    + _chunk302(b"IHDR", _st302.pack(">IIBBBBB", 48, 32, 8, 2, 0, 0, 0))
    + _chunk302(b"IDAT", _zl302.compress(_raw)) + _chunk302(b"IEND", b""))
open(os.path.join(FPD, "blob.dat"), "wb").write(
    b"HEADER v2\x00\x00\x00\x07payload text after the nul\n" * 3)
FPS = 'dt_filepick open "Picture" "All files:*" "%s" "" : 0' % FPD
sc, _ = run(FPS, feed=[b"\x1b[B"])
check("the file dialog calls a file with a NUL in it binary, not text",
      sc.find("Not text") is not None and sc.find("HEADER") is None, sc)
sc, _ = run(FPS, feed=[b"\x1b[B", b"\x1b[B"])
pv = [sc.row(r)[43:76] for r in range(4, 16)]
check("and draws a picture in its preview as a picture",
      sum("▀" in l or "▄" in l for l in pv) >= 3 and
      sc.find("PNG") is None and sc.find("IHDR") is None, sc)
shutil.rmtree(FPD, True)

# A dialog that ends without a choice says so, once, to an oncancel the
# caller gave, and hands back its own id (Gitea #375): an app holding a
# download open for the answer was otherwise never told. The selection
# starts on .., so one key down is a.txt.
FPX = tempfile.mkdtemp(prefix="hibr-fpx-")
open(os.path.join(FPX, "a.txt"), "w").close()
FPXL = os.path.join(FPX, "log")
FPXS = ('fpx_ok() { echo "ok $1 ${2##*/}" >> "%s"; }\n'
        'fpx_no() { echo "no $1 ${#FP[@]}" >> "%s"; }\n'
        'dt_filepick open "Open" "All files:*" "%s" "" fpx_ok tag fpx_no\n'
        'echo "id $RET" >> "%s"\n' % (FPXL, FPXL, FPX, FPXL))
sc, _ = run(FPXS, feed=[b"\x1b"])
log = open(FPXL).read().split("\n") if os.path.exists(FPXL) else []
check("escape in the file dialog tells the caller's oncancel, once, with "
      "nothing of the dialog left",
      log.count("no tag 0") == 1 and not any(l.startswith("ok") for l in log),
      log)
check("and dt_filepick hands back the dialog's window id",
      any(re.fullmatch(r"id \d+", l) for l in log), log)
os.unlink(FPXL) if os.path.exists(FPXL) else None
sc, _ = run(FPXS, feed=[b"\x1b[B", b"\r"])
log = open(FPXL).read().split("\n") if os.path.exists(FPXL) else []
check("and a choice runs the callback and not oncancel",
      "ok tag a.txt" in log and not any(l.startswith("no") for l in log), log)
shutil.rmtree(FPX, True)

# The preview counts a highlighted folder once, not on every frame it draws
# (Gitea #358): 43,793 entries in /tmp cost 324 ms a frame. The selection
# starts on .., so one key down is many/. Once the key has been read, the
# session's own ticker waits a few frames and puts one more file in the
# folder, and asks for frames after: a count made per frame shows 2001.
FPC = tempfile.mkdtemp(prefix="hibr-fpc-")
os.mkdir(os.path.join(FPC, "many"))
for _i in range(2000):
    open(os.path.join(FPC, "many", "f%04d" % _i), "w").close()
FPCT = ('tk_more() { local c; c := console consumed\n'
        '  [ "$c" -ge 3 ] || return 0\n'
        '  TKN=$((${TKN:-0} + 1))\n'
        '  [ "$TKN" = 5 ] && : > "%s/many/one-more"\n'
        '  [ "$TKN" -lt 40 ] && dt_want 30\n'
        '  return 0; }\n'
        'dt_ticker tk_more\n' % FPC)
sc, _ = run(FPCT + 'dt_filepick open "Open" "All files:*" "%s" "" : 0' % FPC,
            feed=[b"\x1b[B", 2.5])
check("the file dialog's preview counts a highlighted folder's items",
      sc.find("Folder, 2000 items") is not None or
      sc.find("Folder, 2001 items") is not None, sc)
check("and counts it once, not again on every frame it draws",
      sc.find("Folder, 2000 items") is not None and
      os.path.exists(os.path.join(FPC, "many", "one-more")), sc)
shutil.rmtree(FPC, True)

# A one-line field has a selection (Gitea #295): shift with an arrow draws
# it out, Copy and Cut take it -- Copy with nothing selected copies
# nothing, the owner's choice -- typing replaces it, and a drag across the
# text selects with the mouse. The fixture is a window whose app routes
# its keys through dt_textkey and has no clipboard of its own, the shape
# twenty of the desktop's windows with fields have.
FX = ('declare -gA FX\n'
      'fn fx_draw(int id, int h, int w, int row, int col) {\n'
      '    dt_textdraw "$id" 2 2 30 "${FX[$id]["t"]-hello world}" "${FX[$id]["c"]:-0}" 1\n'
      '}\n'
      'fn fx_key(int id, key) {\n'
      '    local r\n'
      '    case $key in q | y) return 1 ;; esac\n'
      '    r := dt_textkey "${FX[$id]["t"]-hello world}" "${FX[$id]["c"]:-0}" "$key" || return 1\n'
      '    FX[$id]["t"]=${r% *}; FX[$id]["c"]=${r##* }\n'
      '}\n'
      'dt_new "FX" 8 40 2 4 fx')
SR, SL, HOME, END = b"\x1b[1;2C", b"\x1b[1;2D", b"\x1b[H", b"\x1b[F"
sc, _ = run(FX, feed=[HOME] + [SR] * 5 + [b"\x1bc", END, b"\x1bv"])
check("shift and an arrow select in a field, and Copy takes the selection",
      "hello worldhello " in sc.row(4) and "worldhello world" not in sc.row(4),
      sc.row(4))
sc, _ = run(FX, feed=[HOME] + [SR] * 5 + [b"\x1bx"])
check("Cut takes the selection out of the field",
      sc.row(4)[6:13] == " world ", sc.row(4))
sc, _ = run(FX, feed=[END] + [SL] * 5 + [b"J"])
check("and a character typed over a selection replaces it",
      "hello J " in sc.row(4), sc.row(4))
# Copy with nothing selected says so, read before Quit's box clears notes.
fxp = scratch("desktop-fx.hibr")
open(fxp, "w").write(fixture("%s. %s\ndt_open\n%s\ndt_run\ndt_close\n"
                     % (load(MOD), WM, FX)))
fxt = Term(fxp, env={"DT_TICK": "60", "DT_NOTEMS": "60000"}, rows=ROWS,
           cols=COLS, settle=0.6)
fxt.keys([b"\x1bc"])
fxt.until(lambda s: s.find("Nothing is selected") is not None)
sc = fxt.screen()
fxt.quit(b"qy", 1.0)
check("and Copy with nothing selected copies nothing, and says so",
      sc.find("Nothing is selected") is not None, sc)
sc, _ = run(FX, feed=[press(4, 12), drag(4, 14), drag(4, 17), release(4, 17),
                      b"\x1bx"])
check("a drag across a field's text selects it, for Cut to take",
      sc.row(4)[6:13] == "hello  " and "world" not in sc.row(4), sc.row(4))
# Clicks in a field as everywhere else (0.99.422, the owner's): a double
# click selects a word and a triple the whole field, a click inside a
# selection puts the cursor there, a click on a field that does not have
# the keys puts the cursor where it landed once its app gives it them, and
# Select All is one key in every window. Each is read through what Cut
# takes or what a typed character lands beside.
CLK2 = press(4, 13) + release(4, 13) + press(4, 13) + release(4, 13)
sc, _ = run(FX, feed=[CLK2, b"\x1bx"])
check("a double click in a field selects the word under it",
      sc.row(4)[6:13] == "hello  " and "world" not in sc.row(4), sc.row(4))
sc, _ = run(FX, feed=[CLK2 + press(4, 13) + release(4, 13), b"\x1bx"])
check("and a triple click the whole field",
      "hello" not in sc.row(4) and "world" not in sc.row(4), sc.row(4))
sc, _ = run(FX, feed=[HOME] + [SR] * 5 + [press(4, 9), release(4, 9), b"X"])
check("a click inside a selection puts the cursor there and lets it go",
      "helXlo world" in sc.row(4), sc.row(4))
sc, _ = run(FX, feed=[b"\x1ba", b"Z"])
check("Select All selects the whole field, wherever it is",
      sc.row(4)[6:9] == "Z  " and "hello" not in sc.row(4), sc.row(4))
# A letter and the marks after it are one cluster in a field (Gitea #542):
# the cursor steps over it whole, delete takes it whole, a click lands on
# a cluster, and the cursor drawn on one shows the letter and its marks
# together -- the cursor cell used to be drawn with the letter alone, so a
# fatha vanished whenever the cursor was on its letter. The Latin text
# keeps the columns free of right-to-left reordering; the Arabic one is
# beh, fatha, shadda, teh, laid out right to left, so beh is the second
# column.
def fxc(text, cur):
    return ('declare -gA FXC\n'
            'fn fxc_open(int id, ...rest) { FXC[$id]["t"]=' + text + '; FXC[$id]["c"]=' + cur + '; }\n'
            'fn fxc_draw(int id, int h, int w, int row, int col) {\n'
            '    dt_textdraw "$id" 2 2 30 "${FXC[$id]["t"]}" "${FXC[$id]["c"]}" 1\n'
            '}\n'
            'fn fxc_key(int id, key) {\n'
            '    local r\n'
            '    case $key in q | y) return 1 ;; esac\n'
            '    r := dt_textkey "${FXC[$id]["t"]}" "${FXC[$id]["c"]}" "$key" || return 1\n'
            '    FXC[$id]["t"]=${r% *}; FXC[$id]["c"]=${r##* }\n'
            '}\n'
            'dt_new "FXC" 8 40 2 4 fxc')
ACUTE = r"$'xe\u0301y'"
RIGHT, DEL = b"\x1b[C", b"\x1b[3~"
sc, _ = run(fxc(ACUTE, "1"), feed=[b"\x1b[A"])
check("the cursor on a letter with a mark draws the mark with it",
      sc.g[4][7] == "e\u0301" and sc.g[4][8] == "y" and
      sc.p[4][7] != sc.p[4][6], [sc.g[4][5:10]])
sc, _ = run(fxc(ACUTE, "0"), feed=[RIGHT, RIGHT, b"Z"])
check("an arrow steps over a letter and its mark at once",
      "xe\u0301Zy" in "".join(sc.g[4]), [sc.g[4][5:10]])
sc, _ = run(fxc(ACUTE, "1"), feed=[DEL])
check("delete takes a letter and its mark together",
      "".join(sc.g[4][6:9]) == "xy ", [sc.g[4][5:10]])
sc, _ = run(fxc(ACUTE, "0"), feed=[press(4, 8), release(4, 8), b"Z"])
check("a click after a letter with a mark lands after the mark",
      "xe\u0301Zy" in "".join(sc.g[4]), [sc.g[4][5:10]])
sc, _ = run(fxc(r"$'\u0628\u064e\u0651\u062a'", "0"), feed=[b"\x1b[A"])
check("the cursor on beh keeps its fatha and shadda on it, where beh is drawn",
      sc.g[4][7][1:] == "\u064e\u0651" and sc.g[4][6].strip() != "" and
      sc.p[4][7] != sc.p[4][6], [sc.g[4][5:9]])
# The textarea the same way: Stickies and the diagram editor step over a
# letter and its mark at once, and draw the cursor on the two together.
TBX = ('fn tbx_draw(int id, int h, int w, int row, int col) {\n'
       '    [ -n "${TB[$id]["n"]+x}" ] || tb_set "$id" ' + ACUTE + '\n'
       '    tb_draw "$id" 1 1 3 30 "$DT_INK" "$DT_FACE"\n'
       '}\n'
       'fn tbx_key(int id, key) {\n'
       '    case $key in q | y) return 1 ;; esac\n'
       '    tb_key "$id" "$key"\n'
       '}\n'
       'dt_new "TBX" 8 40 2 4 tbx')
sc, _ = run(TBX, feed=[RIGHT])
check("the textarea's cursor on a letter with a mark draws the mark with it",
      sc.g[3][6] == "e\u0301" and sc.p[3][6] != sc.p[3][5], [sc.g[3][4:9]])
sc, _ = run(TBX, feed=[RIGHT, RIGHT, b"Z"])
check("and its arrow steps over the letter and its mark at once",
      "xe\u0301Zy" in "".join(sc.g[3]), [sc.g[3][4:9]])
# An input method types in the desktop's own text (Gitea #543), through the
# harness's stand-in for hibr-ime: a field shows what it holds at the
# cursor, underlined, and the field's own text is untouched until it is
# committed; a key it has no use for commits it and then does its own job;
# Escape drops it; a password field never asks it; and what was held when
# the keys moved to another window is committed in the window it was typed
# in, not the one that has the keys now.
IME = screen.IME_STANDIN
FXI = ('declare -gA FXI\n'
       'fn fxi_draw(int id, int h, int w, int row, int col) {\n'
       '    dt_textdraw "$id" 2 2 30 "${FXI[$id]["t"]-}" "${FXI[$id]["c"]:-0}" '
       '"$([ "$DT_FOCUS" = "$id" ] && echo 1 || echo 0)" "" "${FXI[$id]["s"]-}"\n'
       '}\n'
       'fn fxi_key(int id, key) {\n'
       '    local r\n'
       '    case $key in q | y) return 1 ;; esac\n'
       '    r := dt_textkey "${FXI[$id]["t"]-}" "${FXI[$id]["c"]:-0}" "$key" || return 1\n'
       '    FXI[$id]["t"]=${r% *}; FXI[$id]["c"]=${r##* }\n'
       '}\n')
UP = b"\x1b[A"
sc, _ = run(FXI + 'dt_new "FXI" 8 40 2 4 fxi', feed=[b"s", b"a"], pre=IME)
check("a field shows what an input method holds at its cursor, underlined",
      sc.row(4)[6:10] == "<sa>" and sc.p[4][6] != sc.p[4][5], sc.row(4))
sc, _ = run(FXI + 'dt_new "FXI" 8 40 2 4 fxi', feed=[b"s", b"a", b" ", b"x", UP], pre=IME)
check("a key it has no use for commits what it holds and then does its own job",
      sc.row(4)[6:15] == "<sa> <x> ", sc.row(4))
sc, _ = run(FXI + 'dt_new "FXI" 8 40 2 4 fxi', feed=[b"s", b"a", b"\x1b", UP, b"b", UP],
            pre=IME)
check("and Escape drops what it holds",
      sc.row(4)[6:10] == "<b> ", sc.row(4))
sc, _ = run(FXI + 'fn fxi_open(int id, ...rest) { FXI[$id]["s"]=1; }\n'
                   'dt_new "FXI" 8 40 2 4 fxi',
            feed=[b"s", b"a", UP], pre=IME)
check("a password field never asks it",
      sc.row(4)[6:9] == "sa " and "<" not in sc.row(4), sc.row(4))
sc, _ = run(FXI + 'dt_new "FXI" 8 40 2 4 fxi\ndt_new "FXI" 8 40 12 4 fxi',
            feed=[b"s", b"a", press(5, 30), release(5, 30), UP], pre=IME)
check("what it held goes to the window it was typed in when the keys move",
      sc.row(14)[6:10] == "<sa>" and "<" not in sc.row(4), [sc.row(4), sc.row(14)])
sc, _ = run(TBX, feed=[b"s", b"a", b" ", UP], pre=IME)
check("and the textarea takes it as typing",
      "<sa> xe\u0301y" in "".join(sc.g[3]), [sc.g[3][4:14]])
# Cycle, or teach (hibr-ime #1). Next Spelling moves the word being typed
# through what else it could be and wraps round, and what shows is what
# commits; Previous Spelling goes the other way. With nothing held the key
# is the window's, so a terminal keeps ctrl-space. Teach Word asks what the
# word reads as, in a box typing through an engine of its own, and the word
# commits as taught and reads so from then on; Escape there leaves the word
# held as it was.
CSP, F8, ALTT = b"\x00", b"\x1b[19~", b"\x1bt"
sc, _ = run(FXI + 'dt_new "FXI" 8 40 2 4 fxi',
            feed=[b"s", b"a", CSP, b" ", b"s", b"a", CSP, CSP, CSP, b" ", UP], pre=IME)
check("Next Spelling moves the word to another spelling, wraps round, and what shows commits",
      sc.row(4)[6:16] == "[sa] <sa> ", sc.row(4))
sc, _ = run(FXI + 'DT_KEYS["imeback"]=f8\ndt_new "FXI" 8 40 2 4 fxi',
            feed=[b"s", b"a", F8, b" ", UP], pre=IME)
check("and Previous Spelling goes the other way", sc.row(4)[6:11] == "{sa} ", sc.row(4))
FXK = FXI.replace('case $key in q | y) return 1 ;; esac',
                  'case $key in q | y) return 1 ;; ctrl-space) FXI[$id]["t"]+=N; '
                  'FXI[$id]["c"]=$(( ${FXI[$id]["c"]:-0} + 1 )); return 0 ;; esac')
sc, _ = run(FXK + 'dt_new "FXI" 8 40 2 4 fxi', feed=[CSP, b"s", b"a", CSP, b" ", UP], pre=IME)
check("with no word held the key is the window's own",
      sc.row(4)[6:12] == "N[sa] ", sc.row(4))
sc, _ = run(FXI + 'dt_new "FXI" 8 40 2 4 fxi', feed=[b"s", b"a", ALTT], pre=IME)
check("Teach Word asks what the word reads as, starting from what it reads as now",
      sc.find("sa reads as") is not None and sc.find("<sa>") is not None, sc)
BS = b"\x7f"
sc, _ = run(FXI + 'dt_new "FXI" 8 40 2 4 fxi',
            feed=[b"s", b"a", ALTT, BS, BS, BS, BS, b"z", b"z", b"\r", b" ", b"s", b"a", b" ", UP],
            pre=IME)
check("and the word commits as taught, and reads so from then on",
      sc.row(4)[6:16] == "<zz> <zz> ", sc.row(4))
sc, _ = run(FXI + 'dt_new "FXI" 8 40 2 4 fxi',
            feed=[b"s", b"a", ALTT, b"z", b"\x1b", b" ", UP], pre=IME)
check("Escape in the box teaches nothing and leaves the word held as it was",
      sc.row(4)[6:11] == "<sa> " and sc.find("reads as") is None, sc)
# Away from Blit the desktop keeps its own list -- the terminal's keyboard
# and each installed method -- so Next Keyboard and the bar's label work the
# same as on Blit: typing is plain until it is switched, the bar then says
# the method's label, and the choice is kept for the next start.
LOCAL = (IME + 'DT_KBLOC=1; DT_KBCUR=0; DT_KB[0]["label"]=EN; DT_KB[1]["label"]=SH\n'
         'DT_KEYS["kbdnext"]=f9\nDT_BARDIRS+=("$DT_HERE/menubar")\ndt_menubar\n')
F9 = b"\x1b[20~"
sc = barrun({}, onbar(" EN "), [b"s", b"a", UP], pre=LOCAL,
            session=FXI + 'dt_new "FXI" 8 40 2 4 fxi')
check("away from Blit, typing is plain until a method is chosen, and the bar says so",
      sc.row(4)[6:9] == "sa " and " EN " in sc.row(0), [sc.row(0), sc.row(4)])
d = tempfile.mkdtemp(prefix="hibr-kbloc-")
kenv = {"XDG_CONFIG_HOME": d}
sc, _ = run(FXI + 'dt_new "FXI" 8 40 2 4 fxi', feed=[F9, b"s", b"a"], pre=LOCAL, env=kenv)
conf = screen.conftext(os.path.join(d, "hibr", "desktop.json"))
check("and Next Keyboard switches to it: the bar says its label, and it types",
      sc.row(4)[6:10] == "<sa>" and " SH " in sc.row(0) and "shout" in conf,
      [sc.row(0), sc.row(4), conf[-200:]])
shutil.rmtree(d, True)
UF = ('declare -gA UF\n'
      'fn uf_draw(int id, int h, int w, int row, int col) {\n'
      '    local f=${UF[$id]["f"]:-0}\n'
      '    dt_wclear "$id"\n'
      '    dt_textdraw "$id" 2 2 20 "${UF[$id]["a"]}" "${UF[$id]["ac"]}" $((f == 0))\n'
      '    dt_textdraw "$id" 4 2 20 "${UF[$id]["b"]}" "${UF[$id]["bc"]}" $((f == 1))\n'
      '}\n'
      'fn uf_click(int? id = "", int? r = "", int? c = "", btn = "") {\n'
      '    [ "$r" = 4 ] && UF[$id]["f"]=1\n'
      '    [ "$r" = 2 ] && UF[$id]["f"]=0\n'
      '    return 0\n'
      '}\n'
      'fn uf_key(int id, key) {\n'
      '    local r k=a c=ac\n'
      '    case $key in q | y) return 1 ;; esac\n'
      '    if [ "${UF[$id]["f"]:-0}" = 1 ]; then k=b; c=bc; fi\n'
      '    r := dt_textkey "${UF[$id]["$k"]}" "${UF[$id]["$c"]}" "$key" || return 1\n'
      '    UF[$id]["$k"]=${r% *}; UF[$id]["$c"]=${r##* }\n'
      '}\n'
      'fn uf_open(int id, ...rest) {\n'
      '    UF[$id]["a"]="alpha beta"; UF[$id]["ac"]=0\n'
      '    UF[$id]["b"]="gamma delta"; UF[$id]["bc"]=11\n'
      '}\n'
      'dt_new "UF" 10 40 2 4 uf\n')
sc, _ = run(UF, feed=[press(6, 12), release(6, 12), b"X"])
check("a click on a field without the keys puts the cursor where it landed",
      "gamma Xdelta" in sc.row(6) and "alpha beta" in sc.row(4), sc)
# A load that sets variables runs as a job and its variables come back
# (dt_jobvars, 0.99.400): a pane whose first draw had to start programs
# reads in a job now. They come back through declare -p and eval, so this
# holds a nested map and a value with a newline, a $ and quotes in it --
# the round trip leans on declare -p quoting them, and this is what says
# it does.
JVSCRIPT = (load(MOD) + '. %s\n'
            'declare -gA JM\nJM=()\nJV=\nGOT=\n'
            'jv() { JM["a"]["b"]="x y"; JV=$\'line one\\nline two $HOME "q"\'; }\n'
            'jvdone() { GOT=$2; }\n'
            'dt_jobvars test t jvdone jv JM JV > /dev/null\n'
            'for i in $(seq 50); do dt_jobtick; [ -n "$GOT" ] && break; sleep 0.1; done\n'
            'printf "%%s|%%s|%%s\\n" "$GOT" "${JM["a"]["b"]}" "$JV"\n' % WM)
jvo = subprocess.run([screen.HIBR, "-c", JVSCRIPT], capture_output=True, text=True).stdout
check("a job's variables come back to the desktop, a nested map and a value "
      "with a newline, a $ and quotes in it",
      jvo == '0|x y|line one\nline two $HOME "q"\n', repr(jvo))

# An app that keeps stalling the desktop keeps its window (0.99.401, ADR
# 0049). 0.99.400 paused one that held the desktop three times in a minute
# -- its window replaced by a notice, its keys withheld until Window >
# Resume -- and the first evening on the owner's own machine that took the
# Browser and YouTube away from the person using them, for a fault that was
# the desktop's to fix. A stall is said in the log, for whoever wrote it;
# the app goes on being drawn and handed its keys. The stall mark is
# lowered for this session, and its `held:` lines are the point of the test
# rather than a failure.
# A slow app's input reaches the screen late as well (wm/latency.hibr), and
# in a process of its own leaves the person's key unanswered past the mark.
expect(r"(held|slow): win:slw|late: slw's window|held: input:slw has not answered")
SLWMARK = scratch("desktop-slw-key")
SLW = ('fn slw_draw(int id, int h, int w, int row, int col) {\n'
       '    sleep 0.3\n'
       '    console put -p "w$id" 1 1 "DRAWN $EPOCHREALTIME"\n'
       '    dt_want 20\n'
       '}\n'
       'fn slw_key(int id, key) {\n'
       '    : > %s\n'
       '}\n'
       'dt_app slw "Slow" 8 30\n'
       'dt_new "Slow" 8 40 3 4 slw\n' % SLWMARK)
if os.path.exists(SLWMARK):
    os.unlink(SLWMARK)
slwp = scratch("desktop-slw.hibr")
slws = fixture("%s. %s\ndt_open\n%s\ndt_run\ndt_close\n" % (load(MOD), WM, SLW))
# The app's own file, which its process reads: where its calls are.
slwf = re.search(r"dt_regload (\S+)", slws).group(1)
open(slwp, "w").write(slws)
slt = Term(slwp, env={"DT_TICK": "60", "DT_HOLDMS": "100", "DT_HOLDBY": "wall"},
           rows=ROWS, cols=COLS, settle=0.6)
# Long enough for the three stalls in a minute that used to pause it, and
# then some: the window has to be drawing still, not merely once.
slt.collect(2.0)
s1 = slt.screen()
r1 = s1.find("DRAWN")
slt.collect(1.0)
s2 = slt.screen()
r2 = s2.find("DRAWN")
slt.keys([b"k", 0.5])
keyed = os.path.exists(SLWMARK)
# Named either way: under a gate's load the wall clock has some of the
# draw's time down as waiting for a processor, which is taken off before
# the stall mark and can leave it a slow: line instead (0.99.402's gate).
held = [l for l in open(slt.log, errors="replace")
        if "held: win:slw" in l or "slow: win:slw" in l]
slt.quit(b"qy", 1.0)
check("an app that keeps holding the desktop keeps its window, still drawn",
      r1 is not None and r2 is not None and s1.row(r1[0]) != s2.row(r2[0]) and
      s2.find("Paused") is None, (s1, s2))
check("and it is still handed its keys", keyed, keyed)
check("and the log names the stall, for whoever wrote it", len(held) >= 1, held)
# And names the call inside it that took the time, and where it is: the
# owner's 8-second stalls said `held: win:video` and nothing more, and
# nobody could say which engine call had waited (0.99.544).
named = [l for l in held if "slowest call sleep, " in l and (slwf + ":") in l]
check("and the line names the slowest call inside the callback, and its file and line",
      len(named) >= 1, held)
# And says how much of it was the shell's own work: the app slept, so
# almost none -- the reading that told the owner's 4.3 s `unset` was the
# disk and not code (0.99.546).
cpus = [int(m.group(1)) for l in held for m in [re.search(r"; (\d+) ms of it on the processor", l)] if m]
check("and how little of it was on the processor, for an app that slept",
      cpus and min(cpus) < 100, held)
for fn in (SLWMARK, slwp):
    if os.path.exists(fn):
        os.unlink(fn)
# And a ticker that says what its time went on has it in that line: the
# compositor's ticker held the owner's desktop 266 to 397 ms at a time, and
# the line said only that it had (0.99.540). dt_nattick names its parts
# this way.
expect(r"(held|slow): slwtk")
swp = scratch("desktop-slwtk.hibr")
open(swp, "w").write(fixture("%s. %s\ndt_open\n"
                     "slwtk() { DT_SPENTWHY=\"events 180 ms (new 7 180 ms)\"; sleep 0.2; return 0; }\n"
                     "dt_ticker slwtk\ndt_run\ndt_close\n" % (load(MOD), WM)))
swt = Term(swp, env={"DT_HOLDMS": "100", "DT_HOLDBY": "wall"}, rows=ROWS, cols=COLS, settle=0.6)
swt.collect(1.5)
why = [l for l in open(swt.log, errors="replace")
       if ("held: slwtk" in l or "slow: slwtk" in l) and "-- events 180 ms (new 7 180 ms)" in l]
swt.quit(b"q", 1.0)
check("a slow ticker's line says what its time went on, as the ticker said it", len(why) >= 1, why)
# A ticker that spins instead is on the processor for most of it.
expect(r"(held|slow): spintk")
spp = scratch("desktop-spintk.hibr")
open(spp, "w").write(fixture("%s. %s\ndt_open\n"
                     "spintk() { local i; for ((i = 0; i < 300000; i++)); do :; done; return 0; }\n"
                     "dt_ticker spintk\ndt_run\ndt_close\n" % (load(MOD), WM)))
spt = Term(spp, env={"DT_HOLDMS": "100", "DT_HOLDBY": "wall"}, rows=ROWS, cols=COLS, settle=0.6)
spl = []
deadline = time.time() + 15
while time.time() < deadline and not any("ms of it on the processor" in l for l in spl):
    spt.collect(0.2)
    spl = [l for l in open(spt.log, errors="replace") if "held: spintk" in l or "slow: spintk" in l]
spt.quit(b"q", 1.0)
spc = [int(m.group(1)) for l in spl for m in [re.search(r"; (\d+) ms of it on the processor", l)] if m]
check("and a ticker that spins was on the processor for most of its stall",
      spc and max(spc) >= 100, spl)
if os.path.exists(spp):
    os.unlink(spp)
if os.path.exists(swp):
    os.unlink(swp)
# The runner around the tickers (dt_tickers over `console ticks`, 0.99.584):
# a ticker whose function has gone is taken off with one line; one
# registered while the tickers run stays on; one that answers 127 is still
# a ticker, and stops nothing after it; and with the stats on every one is
# reported, here to a dt_spent of the session's own.
tkm = scratch("desktop-tkmark")
tkp = scratch("desktop-tk.hibr")
if os.path.exists(tkm):
    os.unlink(tkm)
open(tkp, "w").write(fixture("%s. %s\ndt_open\n"
                     "tka() { echo a >> %s; [ -n \"${TKA-}\" ] || { TKA=1; dt_ticker tkc; }; dt_want 40; return 0; }\n"
                     "tkb() { return 127; }\n"
                     "tkd() { echo d >> %s; return 0; }\n"
                     "tkc() { echo c >> %s; return 0; }\n"
                     "tkgone() { :; }\n"
                     "tkowngone() { :; }\n"
                     "dt_ticker tka; dt_ticker tkb; dt_ticker tkgone; dt_ticker tkd\n"
                     "DT_CALLER=tkapp dt_ticker tkowngone\n"
                     "unset -f tkgone tkowngone\n"
                     "DT_STATON=1\n"
                     "dt_spent() { echo \"spent $1\" >> %s; }\n"
                     "dt_run\ndt_close\n" % (load(MOD), WM, tkm, tkm, tkm, tkm)))
tkt = Term(tkp, rows=ROWS, cols=COLS, settle=0.6)
deadline = time.time() + 10
tk = []
while time.time() < deadline and tk.count("c") < 3:
    tkt.collect(0.2)
    tk = open(tkm).read().split("\n") if os.path.exists(tkm) else []
tkt.quit(b"q", 1.0)
tklog = open(tkt.log, errors="replace").read() if os.path.exists(tkt.log) else ""
check("a ticker whose function has gone is taken off the list, said once",
      tklog.count("ticker tkgone is not defined; taken off the list") == 1, tklog[-800:])
check("and so is an installable's, rather than called on every frame",
      tklog.count("ticker tkowngone is not defined; taken off the list") == 1 and
      "tkowngone: command not found" not in tklog, tklog[-800:])
check("a ticker registered while the tickers run stays on and runs after",
      tk.count("c") >= 3, tk[:40])
check("a ticker that answers 127 is still one, and stops nothing after it",
      tk.count("d") >= 3 and "ticker tkb is not defined" not in tklog, (tk[:40], tklog[-600:]))
check("with the stats on, every ticker that ran is reported",
      all(("spent " + n) in tk for n in ("tka", "tkb", "tkd", "tkc")), tk[:60])
for fn in (tkm, tkp):
    if os.path.exists(fn):
        os.unlink(fn)
# A stall in no callback at all -- a bar item's hook, the menus, the
# frame's own parts -- is named as the pass of the frame loop, with its
# slowest call: before 0.99.544 the parts were timed and never named, so a
# menu bar item from the catalogue could hold every display unseen. And an
# argument never reaches the log: a call that carries a password is named
# by its command and verb alone.
expect(r"held: pass")
psp = scratch("desktop-pass.hibr")
open(psp, "w").write(fixture("%s. %s\ndt_open\n"
                     "slowbar() { env PASS=hunter2 sleep 0.2; return 0; }\n"
                     "dt_barhook slowbar\ndt_run\ndt_close\n" % (load(MOD), WM)))
pst = Term(psp, env={"DT_HOLDMS": "100", "DT_HOLDBY": "wall"}, rows=ROWS, cols=COLS, settle=0.6)
pst.keys([b"z", 0.5, b"z", 0.5])
pls = [l for l in open(pst.log, errors="replace") if "held: pass" in l]
pst.quit(b"q", 1.0)
check("a stall in no callback, a bar item's hook, is named as the frame loop's pass "
      "with its slowest call", any("slowest call env, " in l for l in pls), pls)
check("and no argument of the call reaches the log",
      pls and not any("hunter2" in l for l in pls), pls)
if os.path.exists(psp):
    os.unlink(psp)

# A file dropped on a window goes to its app's _drop, asked at the drop: the
# owner's WhatsApp web-app window (app browser, whose browser_drop exists)
# said "WhatsApp does not take files", which a handler recorded only when
# the window opened allows -- an app updated since keeps its window's old
# answer. One app gains its _drop after its window is made; one never has
# one, and is refused with the reason in the log (0.99.545).
DRMARK = scratch("desktop-drop-got")
if os.path.exists(DRMARK):
    os.unlink(DRMARK)
drp = scratch("desktop-drop.hibr")
open(drp, "w").write(
    fixture("%s. %s\ndt_open\n"
    "fn dra_draw(int id, int h, int w, int row, int col) { console put -p \"w$id\" 1 1 A; }\n"
    "fn drb_draw(int id, int h, int w, int row, int col) { console put -p \"w$id\" 1 1 B; }\n"
    "dt_app dra \"Takes\" 6 20\ndt_app drb \"Refuses\" 6 20\n"
    "dt_new \"Takes\" 6 20 3 2 dra\ndt_new \"Refuses\" 6 20 3 40 drb\n"
    "fn dra_drop(int id, int r, int c, op, ...paths) { printf '%%s %%s\\n' \"$op\" \"${paths[*]}\" > %s; }\n"
    "DT_DNDS=(/tmp/a-file.txt); dt_ondrop 5 8 \"\"\n"
    "DT_DNDS=(/tmp/b-file.txt); dt_ondrop 5 46 \"\"\n"
    "dt_run\ndt_close\n" % (load(MOD), WM, DRMARK)))
drt = Term(drp, rows=ROWS, cols=COLS, settle=0.8)
drt.collect(0.5)
got = open(DRMARK).read().strip() if os.path.exists(DRMARK) else ""
drl = [l for l in open(drt.log, errors="replace") if "drop:" in l]
drt.quit(b"q", 1.0)
check("a file dropped on a window reaches its app's _drop even when the app "
      "gained it after the window opened", got == "move /tmp/a-file.txt", (got, drl))
check("and a window whose app has no _drop refuses it, saying why in the log",
      any("(drb) has no _drop; refused" in l for l in drl), drl)
for f in (drp, DRMARK):
    if os.path.exists(f):
        os.unlink(f)

# A drop is told where a click on the same cell is: under the bar frame an
# app counts its columns from one left of its window (dt_wapp), and a drop
# counted from the window's own column arrived one to the left of a click.
DCM = scratch("desktop-dropcol")
if os.path.exists(DCM):
    os.unlink(DCM)
dcp = scratch("desktop-dropcol.hibr")
open(dcp, "w").write(
    fixture("%s. %s\ndt_open\n"
    "fn dcl_draw(int id, int h, int w, int row, int col) { console put -p \"w$id\" 1 1 C; }\n"
    "fn dcl_click(int id, int r, int c, ...rest) { echo \"click $r $c\" >> %s; }\n"
    "fn dcl_drop(int id, int r, int c, op, ...paths) { echo \"drop $r $c\" >> %s; }\n"
    "dt_app dcl \"Columns\" 6 20\ndt_new \"Columns\" 6 20 3 4 dcl\n"
    "dt_draw\n"
    "dt_event \"mouse press left 5 9\"; dt_event \"mouse release left 5 9\"\n"
    "DT_DNDS=(/tmp/c-file.txt); dt_ondrop 5 9 \"\"\n"
    "dt_run\ndt_close\n" % (load(MOD), WM, DCM, DCM)))
dct = Term(dcp, rows=ROWS, cols=COLS, settle=0.8, env={"DT_FRAME": "none"})
dct.collect(0.5)
said = open(DCM).read().split("\n") if os.path.exists(DCM) else []
dct.quit(b"q", 1.0)
clk = [l.split()[1:] for l in said if l.startswith("click ")]
drp2 = [l.split()[1:] for l in said if l.startswith("drop ")]
check("under the bar frame a drop reaches the app at the cell a click there does",
      clk and drp2 and clk[0] == drp2[0], said)
for f in (dcp, DCM):
    if os.path.exists(f):
        os.unlink(f)

# A slow disk delays a save and never a frame (0.99.546). The owner's root
# volume spans a USB stick at 24 ms a write, and the crash snapshot's
# rename held their desktop 2.7 s from inside the frame loop. Here every
# rename under this session's own folders waits two seconds
# (tests/slowrename.c, preloaded), and a key typed just after a snapshot
# falls due, and one typed just after a settings save, must each be drawn
# within half a second.
SLD = scratch("desktop-slowdisk")
shutil.rmtree(SLD, True)
os.makedirs(SLD)
SLSO = os.path.join(SLD, "slowrename.so")
# The stand-in is a Linux preload; elsewhere the checks below say so and pass.
built = sys.platform.startswith("linux") and subprocess.run(
    ["cc", "-shared", "-fPIC", "-o", SLSO, tree("tests/slowrename.c"), "-ldl"],
    capture_output=True).returncode == 0
NOSLOW = not sys.platform.startswith("linux")
slp = os.path.join(SLD, "session.hibr")
open(slp, "w").write(
    fixture("%s. %s\ndt_open\n"
    "declare -gA SLW\n"
    "fn slw_draw(int id, int h, int w, int row, int col) { console put -p \"w$id\" 1 1 \"got: ${SLW[$id]:-none}\"; }\n"
    "fn slw_key(int id, key) { SLW[$id]=$key; [ \"$key\" = s ] && dt_save\n"
    "  if [ \"$key\" = k ]; then dt_clipset kept-text copy; dt_set DT_CLIPKEEP 0; dt_clipsave; fi; return 0; }\n"
    "dt_app slw \"Slow Disk\" 6 30\ndt_new \"Slow Disk\" 6 30 3 4 slw\n"
    "dt_run\ndt_close\n" % (load(MOD), WM)))
# Under the sanitizers the preload comes before ASan's runtime, which ASan
# refuses at startup, so this desktop never ran there and every wait read
# None (found 2026-11-18); and a key takes longer there to be drawn.
SLASAN = os.environ.get("ASAN_OPTIONS")
SLBOUND = 0.5 * (4 if SLASAN else 1)
slt = Term(slp, env={"LD_PRELOAD": SLSO if built else "", "HIBR_SLOWDIR": SLD,
                     **({"ASAN_OPTIONS": SLASAN + ":verify_asan_link_order=0"} if SLASAN else {}),
                     "XDG_CONFIG_HOME": os.path.join(SLD, "config"),
                     "XDG_STATE_HOME": os.path.join(SLD, "state"),
                     "DT_SUPERVISED": "1", "DT_SNAPMS": "200"},
           rows=ROWS, cols=COLS, settle=0.8)
slt.until("got: none", tries=60, step=0.05)
# Every key is timed, the one that saves included: a save made in the
# loop holds the very key that asked for it (2.02 s against 0.99.545),
# and a snapshot falling due holds the key after it (0.84 s).
waits = {}
for k in "abscdk":
    t0 = time.time()
    slt.send(k.encode(), settle=0, collect=0)
    sc = slt.until("got: " + k, tries=200, step=0.02)
    waits[k] = round(time.time() - t0, 2) if sc.find("got: " + k) else None
    time.sleep(0.4)
slt.quit(b"q", 4.0)
snapf = [f for f in os.listdir(os.path.join(SLD, "state", "hibr", "restart"))] \
    if os.path.isdir(os.path.join(SLD, "state", "hibr", "restart")) else []
check("with crash snapshots falling due on a disk whose renames take two "
      "seconds, every key is drawn within half a second",
      NOSLOW or built and snapf and all(waits[k] is not None and waits[k] < SLBOUND for k in "abcd"),
      (built, waits, snapf))
check("and so is the key that saves the settings",
      NOSLOW or built and waits["s"] is not None and waits["s"] < SLBOUND, (built, waits))
check("and the save still reaches the disk by the time the desktop has ended",
      os.path.exists(os.path.join(SLD, "config", "hibr", "desktop.json")), os.listdir(SLD))
# Keeping the clipboard's history turned off while its write is still
# going: the write waiting and the one in flight must not put it back.
clipf = os.path.join(SLD, "state", "hibr", "clipboard.json")
check("and a history whose keeping is turned off mid-write is not left on the disk",
      NOSLOW or built and not os.path.exists(clipf), (built, waits))
shutil.rmtree(SLD, True)

# A field the window has stopped drawing is not a field any more: a press
# where it was goes to the app. The desktop kept the last focused field's
# rectangle after the window stopped drawing it, and took every left press
# there as the field's -- the Browser's address bar, once an address was
# sent, never took a click again (0.99.399, found by the browser session).
FY = ('declare -gA FY\n'
      'fn fy_draw(int id, int h, int w, int row, int col) {\n'
      '    if [ "${FY[$id]["off"]}" = 1 ]; then\n'
      '        console put -p "w$id" 2 2 "${FY[$id]["said"]-plain text here}"\n'
      '    else\n'
      '        dt_textdraw "$id" 2 2 30 "a field" 0 1\n'
      '    fi\n'
      '}\n'
      'fn fy_key(int id, key) {\n'
      '    case $key in e) FY[$id]["off"]=1; return 0 ;; esac\n'
      '    return 1\n'
      '}\n'
      'fn fy_click(int id, int r, int? c = "", btn = "") {\n'
      '    FY[$id]["said"]="the app had the click"\n'
      '}\n'
      'dt_new "FY" 8 40 2 4 fy')
sc, _ = run(FY, feed=[b"e", 0.3, press(4, 10), release(4, 10), 0.3])
check("a press where a field used to be reaches the app once it is gone",
      "the app had the click" in sc.row(4), sc.row(4))

# And a field undoes and redoes its own typing (Gitea #372), from the
# desktop as Copy and Paste are: changes less than a second apart are one
# step, and the old text is typed back in, since the value is the app's.
UNDO, REDO = b"\x1bz", b"\x1by"
TYPED = [END, b"abc", 1.3, b"X", 0.3]
sc, _ = run(FX, feed=TYPED + [UNDO])
check("Undo in a field takes back the last change, a pause apart",
      "hello worldabc " in sc.row(4) and "X" not in sc.row(4), sc.row(4))
sc, _ = run(FX, feed=TYPED + [UNDO, 0.2, UNDO])
check("and again the one before it, the word typed in one go as one step",
      "hello world " in sc.row(4) and "abc" not in sc.row(4), sc.row(4))
sc, _ = run(FX, feed=TYPED + [UNDO, 0.2, UNDO, 0.2, REDO])
check("and Redo puts it back", "hello worldabc " in sc.row(4), sc.row(4))

# A scrollbar drawn with a key can be held and dragged (Gitea #298): a
# press on its track puts the view where it lands, and a drag carries it
# -- in a window with no _mouse of its own, which never sees a drag
# itself; the window manager holds it and tells the app with _scroll.
SBX = ('declare -gA SBX\n'
       'fn sbx_draw(int id, int h, int w, int row, int col) {\n'
       '    local i top=${SBX[$id]["top"]:-0}\n'
       '    dt_wclear "$id"\n'
       '    for ((i = 0; i < h; i++)); do console put -p "w$id" $((i + 1)) 1 "line $((top + i))  "; done\n'
       '    dt_scrollbar "$id" 1 "$w" "$h" 100 "$h" "$top" list\n'
       '}\n'
       'fn sbx_scroll(int id, key, int top) { SBX[$id]["top"]=$top; }\n'
       'dt_new "SB" 12 30 2 4 sbx')
sc, _ = run(SBX, feed=[press(12, 32), release(12, 32)])
check("a press on a scrollbar's track puts the view where it lands",
      sc.find("line 90") is not None and sc.find("line 90")[0] == 3, sc)
sc, _ = run(SBX, feed=[press(12, 32), drag(9, 32), drag(7, 32), release(7, 32)])
check("and dragging the thumb carries the view, in a window with no _mouse",
      sc.find("line 40") is not None and sc.find("line 40")[0] == 3, sc)
# And an app that never forgets its own regions -- the terminal did not --
# is not left with a frame's worth more of them on every frame: the window
# manager forgets them before it draws. Each frame here shows how many the
# window had as its draw began, which grew by the bar's height per frame.
SBN = SBX.replace('    dt_wclear "$id"\n',
                  '    console put -p "w$id" "$h" 1 "regs=${WG[$id]["n"]:-0}."\n'
                  ).replace("console put -p \"w$id\" $((i + 1))",
                            "((i < h - 1)) && console put -p \"w$id\" $((i + 1))")
sc, _ = run(SBN, feed=[b"x", 0.2, b"x", 0.2, b"x", 0.2, press(12, 32), release(12, 32)])
check("a window's widget regions are forgotten before each draw, so they "
      "do not pile up frame after frame",
      sc.find("regs=0.") is not None and sc.find("line 90") is not None, sc)

# A menu row keeps no shortcut from the frame before (Gitea #313). The menus
# are rebuilt from index 0 each frame, and a row's accel was the one field
# its builder never cleared: focus an app with more menus than the next
# window, and that window's title-bar menu, built where the bigger bar's
# Window menu had been, showed "Move to Workspacealt" -- the old row's
# shortcut, stuck to a label in a menu never widened for it.
BIGM = ('fn big_menus(id = "") { dt_menu File; dt_item Close c :; dt_editmenu; '
        'dt_menu One; dt_item Aaa a :; dt_menu Two; dt_item Bbb b :; '
        'dt_menu Three; dt_item Ccc x :; }\n'
        'fn big_draw(id, h, w, row, col) { :; }\n'
        'dt_app big Big 8 30\n'
        'dt_new Big 8 30 3 2 big\ndt_new Plain 8 30 3 40')
sc, _ = run(BIGM, feed=[press(5, 10), release(5, 10), 0.3, press(5, 50), release(5, 50),
                        0.3, press(3, 50, 2), release(3, 50, 2), 0.4])
mw = sc.find("Move to Workspace")
check("a menu row shows no shortcut left over from the menu built there the frame "
      "before, and the title bar's own menu shows the Window menu's",
      mw is not None and "alt" not in sc.row(mw[0])
      and sc.find("Zoom") is not None and "alt-up" in sc.row(sc.find("Zoom")[0]), sc)

# A wallpaper picture that will not draw is said so once and the pattern
# shown, not tried again on every frame: a theme's picture the package had
# stopped shipping filled one desktop's log with 135,170 lines of it
# (Gitea #301). The one line it does log is expected.
# Read before quitting: Quit's confirm box clears every note on screen.
expect(r"cannot open .*hibr-no-such-wallpaper\.png")
wbpath = scratch("desktop-wallbad.hibr")
open(wbpath, "w").write(fixture("%s. %s\n%sdt_open\ndt_run\ndt_close\n"
                        % (load(MOD), WM, IMGMOD)))
wbt = Term(wbpath, env={"DT_TICK": "60", "DT_NOTEMS": "60000",
                        "DT_WALLIMG": "/nonexistent/hibr-no-such-wallpaper.png"},
           rows=ROWS, cols=COLS, settle=0.6)
wbt.until(lambda s: s.find("Cannot show the wallpaper picture") is not None)
sc = wbt.screen()
wbt.quit(b"qy", 1.0)
check("a wallpaper picture that cannot be drawn says so, and the pattern "
      "shows instead",
      sc.find("Cannot show the wallpaper picture") is not None
      and sc.row(2)[0:1] == "·", sc)

# A window larger than the screen still moves when dragged: the far-edge
# clamp gave it the same place from every drag -- off the screen's top
# left -- so one zoomed on a display that had since gone could not be
# moved at all (Gitea #297).
sc, _ = run('dt_new "Big" 30 100 2 0',
            feed=[press(2, 4), drag(4, 8), drag(5, 10), release(5, 10)])
bp = sc.find("\u2524 Big \u251c")
check("a window larger than the screen can still be dragged",
      bp is not None and bp[0] == 5 and bp[1] > 4, (bp, sc))

# Dates as a region writes them (#69, ADR 0034): the Hijri date beside the
# clock when it is on, Arabic-Indic digits when chosen, nothing otherwise.
HMON = r"(Muharram|Safar|Rabi' al-Awwal|Rabi' al-Thani|Jumada al-Ula|Jumada al-Akhirah|Rajab|Sha'ban|Ramadan|Shawwal|Dhu al-Qa'dah|Dhu al-Hijjah)"
sc, _ = run(ONE, env={"DT_HCAL": "umalqura", "DT_BARTIME": "%ie %iB %iY %H:%M"})
check("a Hijri code in the bar's format puts the Hijri date beside the clock",
      re.search(r"\d+ " + HMON + r" 14\d\d +\d\d:\d\d", sc.row(0)) is not None, sc.row(0))
sc, _ = run(ONE, env={"DT_HCAL": "none", "DT_BARTIME": "%ie %iB %iY %H:%M"})
check("and with no Hijri calendar the same format leaves it out",
      re.search(HMON, sc.row(0)) is None and re.search(r"\d\d:\d\d", sc.row(0)), sc.row(0))
sc, _ = run(ONE, env={"DT_DIGITS": "arabic"})
check("and Arabic-Indic digits write the clock in them",
      re.search("[\u0660-\u0669]{2}:[\u0660-\u0669]{2}", sc.row(0)) is not None and
      re.search(r"[0-9][0-9]:[0-9][0-9]", sc.row(0)) is None, sc.row(0))
sc, _ = run(ONE)
check("neither is there unless asked for",
      re.search(HMON, sc.row(0)) is None and re.search(r"\d\d:\d\d", sc.row(0)), sc.row(0))

# Prayer times (#70, ADR 0035): the window lists the day's six in order,
# the next lit with a countdown; the bar shows the next when asked; and a
# moment passed since the last look gives a note.
DA = 'DT_APPDIRS+=("%s")\ndt_apps\n' % tree("programs/desktop/apps/Accessories")
LDN = {"DT_PLAT": "51.5074", "DT_PLON": "-0.1278"}
sc, _ = run('dt_new "Prayer Times" 15 40 2 4 prayer', env=LDN, pre=DA)
rows = [sc.row(r) for r in range(ROWS)]
order = [next((i for i, l in enumerate(rows) if re.search(r"\b%s\b +\d\d:\d\d" % n, l)), -1)
         for n in ("Fajr", "Sunrise", "Dhuhr", "Asr", "Maghrib", "Isha")]
check("Prayer Times lists the day's six times in order, the next with how long until it",
      -1 not in order and order == sorted(order) and
      re.search(r"(Fajr|Dhuhr|Asr|Maghrib|Isha) in \d", sc.text()) is not None, sc)
# An item of its own since 0.99.361 (it rode in the clock's text before), a
# part of Prayer Times; its one switch is the pane's, DT_PBAR.
PBAR = "dt_regload %s\n" % tree("programs/desktop/menubar/prayer.hibr")
PNEXT = r"(Fajr|Dhuhr|Asr|Maghrib|Isha) \d\d:\d\d"
sc = barrun(dict(LDN, DT_PBAR="on"), lambda s: re.search(PNEXT, s.row(0)), pre=PBAR,
            session=ONE)
check("Next Prayer in the Menu Bar puts the next one on the bar",
      re.search(r"(Fajr|Dhuhr|Asr|Maghrib|Isha) \d\d:\d\d .*\d\d:\d\d", sc.row(0)) is not None, sc.row(0))
sc = barrun(dict(LDN, DT_PBAR="on", DT_BARHIDE="clock"),
            lambda s: re.search(PNEXT, s.row(0)), pre=PBAR, session=ONE)
check("and it is its own item: taking the clock off leaves it there",
      re.search(r"(Fajr|Dhuhr|Asr|Maghrib|Isha) \d\d:\d\d", sc.row(0)) is not None
      and len(re.findall(r"\d\d:\d\d", sc.row(0))) == 1, sc.row(0))
# And the strip's Prayer module has one switch, the pane's DT_PSTRIP, which
# Control Strip > Modules turns too: CS_HIDE, the list's own for modules
# with none, does not reach it (0.99.361).
sc = barrun(dict(LDN, DT_PSTRIP="on", CS_HIDE="nextprayer cursor"),
            lambda s: re.search(r"\[(Fajr|Dhuhr|Asr|Maghrib|Isha|Sunrise)", s.text()),
            pre='CS_MODDIRS+=("%s")\ncs_modules\n' % os.path.dirname(
                tree("programs/desktop/control-strip/nextprayer.hibr")), session=ONE)
check("the strip's Prayer module follows its own switch, not the list's",
      re.search(r"\[(Fajr|Dhuhr|Asr|Maghrib|Isha|Sunrise)", sc.text()) is not None
      and "[Cursor]" not in sc.text(), sc)
# The notes are the ticker's own doing, so the times are given rather than
# computed: with the real ones this passed between Fajr and Isha and failed
# through the night, since no prayer of today's has happened yet at 00:18.
# What the sun does is tests/salat_adhan.py's, to the minute, all year.
PAST = ('\nfn dt_ptimes(int when = -1) { ret "$((EPOCHSECONDS - 50)) '
        '$((EPOCHSECONDS - 45)) $((EPOCHSECONDS - 40)) $((EPOCHSECONDS - 30)) '
        '$((EPOCHSECONDS - 20)) $((EPOCHSECONDS - 10)) $((EPOCHSECONDS - 5))"; }'
        '\nDT_PNOTED=$((EPOCHSECONDS - 60))')
sc, _ = run(ONE + PAST, env=dict(LDN, DT_PNOTE="on"))
check("and A Note at Each Prayer gives one for each moment since the last look",
      re.search("\u2691[1-5] ", sc.row(0)) is not None, sc.row(0))

# --standby: a terminal that waits to be joined, joins, and when it is let
# go waits again. Blank keeps a joined display joined but dark.
SB = tempfile.mkdtemp(prefix="hibr-standby-")
SBENV = {"HOME": SB, "TMPDIR": SB,
         "XDG_CONFIG_HOME": os.path.join(SB, "config"),
         "XDG_STATE_HOME": os.path.join(SB, "state"),
         "XDG_DATA_HOME": os.path.join(SB, "data"),
         "HIBR_MODPATH": tree("build/mods")}
SBDIR = os.path.join(SB, "state", "hibr", "standby")


def unstandby():
    subprocess.run([screen.HIBR, "-c", HOLDC + "hold kill desktop"],
                   env=dict(os.environ, **SBENV), capture_output=True)
    shutil.rmtree(SB, True)


def sbclients():
    r = subprocess.run([screen.HIBR, "-c", HOLDC + "hold clients desktop"],
                       env=dict(os.environ, **SBENV), capture_output=True,
                       text=True)
    return [ln.split()[0] for ln in r.stdout.splitlines() if ln.split()]


def sbstate(nm):
    try:
        return open(os.path.join(SBDIR, nm)).read().split()[1]
    except (OSError, IndexError):
        return None


atexit.register(unstandby)

ts = Term(SESSION, "--standby", "--name", "spare", env=SBENV, cols=60,
          settle=1.5)
sc = ts.screen()
check("--standby with nothing running waits, saying so with its name",
      sc.find("spare") is not None and
      sc.find("waiting for the desktop") is not None and
      sbstate("spare") == "waiting", sc)
t1 = Term(SESSION, env=SBENV, cols=80, settle=2.0)
# Waited for, as every check below is (Gitea #425): a fixed three seconds
# was a bet on how soon the desktop's first scan finds the display.
ts.until(lambda sc: "spare" in sbclients(), 150)
check("when the desktop starts, a waiting display joins it on its own",
      "spare" in sbclients(), sbclients())
# The drop's own answer is kept and the drop tried again if it failed: the
# daily run of 0.99.402, sharing the box with another session's suites,
# failed the three checks below together with the spare display still
# showing the desktop -- never let go -- and the drop's answer had been
# thrown away, so nothing said whether the drop itself had failed.
# A join asked of it while it was joining, as the desktop's start and its
# first scan both did a moment apart: the window the trio failed in, now
# and then, made certain (Gitea #551). Let go, it must not take this as
# asked again.
open(os.path.join(SBDIR, "spare.join"), "w").close()
for _ in range(3):
    dr = subprocess.run([screen.HIBR, "-c", HOLDC + "hold drop desktop spare"],
                        env=dict(os.environ, **SBENV), capture_output=True,
                        text=True)
    if dr.returncode == 0:
        break
    time.sleep(1.0)
# Each of these waits for the thing, not for the clock: a fixed two
# seconds read the state before the standby display had finished being
# let go, three checks at once, once the box was busier than usual.
sc = ts.until(lambda sc: sc.find("let go") is not None and
              sbstate("spare") == "released", 150)
check("let go from the desktop, it waits again instead of ending",
      sc.find("let go") is not None and sbstate("spare") == "released",
      (dr.returncode, dr.stdout, dr.stderr, sbstate("spare"), sc))
t1.collect(6.0)
check("and a display the desktop let go is not joined again on its own",
      "spare" not in sbclients(), sbclients())
open(os.path.join(SBDIR, "spare.join"), "w").close()
ts.until(lambda sc: "spare" in sbclients(), 150)
check("asked by the desktop (Displays > Standby), it joins again",
      "spare" in sbclients(), sbclients())
t1.send(MENUKEY)
t1.send(b"q", settle=1.0)
sc = ts.until(lambda sc: sc.find("waiting for the desktop") is not None and
              sbstate("spare") == "waiting", 150)
check("when the desktop quits, it goes back to waiting for the next",
      sc.find("waiting for the desktop") is not None and
      sbstate("spare") == "waiting", sc)
t1.close()
os.makedirs(os.path.join(SB, "state", "hibr"), exist_ok=True)
open(os.path.join(SB, "state", "hibr", "blanked"), "w").write("spare\n")
t1 = Term(SESSION, env=SBENV, cols=80, settle=2.0)
sc = ts.until(lambda sc: "spare" in sbclients() and
              sc.style(10, 30).get("bg") == "#000000", 150)
st = sc.style(10, 30)
check("a blank display stays joined and goes dark",
      "spare" in sbclients() and st.get("bg") == "#000000" and
      st.get("fg") == "#000000", (sbclients(), st, sc))
t1.send(MENUKEY)
t1.send(b"q", settle=1.0)
ts.collect(2.0)
ts.send(b"q", settle=1.0)
ts.close()
check("q on the waiting screen stops waiting, and leaves no trace",
      not os.path.exists(os.path.join(SBDIR, "spare")) and ts.exited,
      os.listdir(SBDIR) if os.path.isdir(SBDIR) else "gone")
t1.close()
unstandby()

# --- the screen saver --------------------------------------------------------

SANSLOW = slow.by(4)
#
# After the idle time a saver takes the screen; a key ends it and goes
# nowhere else -- here q, the suite's quit key, which must not quit. The
# clock saver is used for its big block digits, easy to tell from a desktop.

def saverrun(feed, env):
    path = "/tmp/hibr-saver-%d.hibr" % os.getpid()
    open(path, "w").write(fixture("%s. %s\ndt_open\n%s\ndt_run\ndt_close\n"
                          % (load(MOD), WM, ONE)))
    t = Term(path, env=dict({"DT_SAVER": "clock"}, **env), rows=ROWS, cols=COLS,
             settle=0.5)
    shots = []
    for f in feed:
        if isinstance(f, float):
            t.collect(f)
        elif callable(f):
            f(t)
        else:
            t.send(f)
            t.collect(0.8)
        shots.append(t.screen())
    t.quit(b"qy", 1.2)
    os.unlink(path)
    return shots, t.exited


s, _ = saverrun([3.5, b"q"], {"DT_SAVERSECS": "2"})
check("after the idle time the screen saver takes the whole screen",
      s[0].find("Hello") is None and "\u2588" in s[0].text(), s[0])
check("and a key ends it -- q, which goes nowhere else and does not quit",
      s[1].find("Hello") is not None and "\u2588" not in s[1].text(), s[1])
s, _ = saverrun([b"\x1b[21~", b"s"], {"DT_SAVERIDLE": "0"})
check("the hibr menu's Screen Saver starts one at once",
      s[1].find("Hello") is None and "\u2588" in s[1].text(), s[1])
s, _ = saverrun([3.0], {"DT_SAVERIDLE": "0"})
check("with Start After at never, nothing starts however long it waits",
      s[0].find("Hello") is not None, s[0])

# A saver of one's own is a file in ~/.config/hibr/savers, listed beside
# the bundled ones; saver.hibr also runs one by its path, to try it out.
MINE = tempfile.mkdtemp(prefix="hibr-mysaver-")
os.makedirs(os.path.join(MINE, "hibr", "savers"))
MYSAVER = os.path.join(MINE, "hibr", "savers", "mine.hibr")
open(MYSAVER, "w").write(
    'command -v sv_saver > /dev/null && sv_saver mine "Mine" 200\n'
    'fn mine_start(int rows, int cols) { :; }\n'
    'fn mine_frame(int rows, int cols) { console pen white black; '
    'console put 3 3 "MY OWN SAVER"; }\n')
s, _ = saverrun([3.5], {"DT_SAVERSECS": "2", "DT_SAVER": "mine",
                        "XDG_CONFIG_HOME": MINE})
check("a saver of one's own, in the config folder, runs as any other",
      s[0].find("MY OWN SAVER") is not None and s[0].find("Hello") is None, s[0])
t = Term(tree("programs/desktop/savers/saver.hibr"), MYSAVER, rows=ROWS, cols=COLS,
         settle=0.8, env={"HIBR_MODPATH": tree("build/mods")})
sc = t.screen()
t.quit(b"x", 1.0)
check("and saver.hibr runs one by its path, on its own",
      sc.find("MY OWN SAVER") is not None, sc)
shutil.rmtree(MINE, True)

# --- the screen lock ---------------------------------------------------------
#
# Where the box asking for the password goes with several displays (Gitea
# #303): in the middle of the primary, or of every display with the
# primary's drawn last, where it was in the middle of all of them, which
# is between them. Asked of dt_lockbox itself with console stood in for,
# since a locked desktop reads its displays afresh every frame.
LKS = screen.scratch("desktop-lockbox.hibr")
open(LKS, "w").write(
    ". %s\n"
    "console() { case $1 in size) ret \"24 80\" ;; put) [[ $4 == \"Locked -- \"* ]] && echo \"box $2\" ;; esac; return 0; }\n"
    "DT_DISPLAYS=(\"0 0 8 80 self\" \"8 0 16 80 self\")\n"
    "DT_PRIMARY_ROW=8; DT_PRIMARY_COL=0; DT_PRIMARY_H=16; DT_PRIMARY_W=80\n"
    "DT_LOCKUSER=me\n"
    "DT_LOCKWHERE=primary; dt_lockbox; echo --\n"
    "DT_LOCKWHERE=every; dt_lockbox\n" % WM)
lk = subprocess.run([screen.HIBR, LKS], capture_output=True, text=True,
                    env=dict(os.environ, HIBR_MODPATH=tree("build/mods")))
check("locked, the password box is in the middle of the primary display",
      lk.stdout.split("--")[0].split() == ["box", "14"], lk.stdout + lk.stderr)
check("and with every display chosen there is one on each, the primary's "
      "last", lk.stdout.split("--")[-1].split() == ["box", "3", "box", "14"],
      lk.stdout + lk.stderr)
#
# Locked, the saver runs and a key shows a box asking for the password,
# checked through PAM by the auth module. The suite gives PAM a folder of
# its own (DT_LOCKCONF, `auth check -c`): one service whose only password
# is "right horse", checked by a pam_exec script, so nothing here touches
# the account's real one.
PAMDIR = tempfile.mkdtemp(prefix="hibr-pam-")
open(os.path.join(PAMDIR, "chk.sh"), "w").write(
    '#!/bin/sh\ntr -d "\\000" | grep -qx "right horse"\n')
os.chmod(os.path.join(PAMDIR, "chk.sh"), 0o755)
open(os.path.join(PAMDIR, "pw"), "w").write(
    "auth required pam_exec.so expose_authtok quiet %s/chk.sh\n"
    "account required pam_permit.so\n" % PAMDIR)
LOCKENV = {"DT_SAVERIDLE": "0", "DT_LOCKSERVICE": "pw", "DT_LOCKCONF": PAMDIR}

s, ex = saverrun([b"\x1b[21~", b"l", b"q", b"\x15wrong\r", 2.5,
                  b"right horse\r"], LOCKENV)
check("Lock Screen on the hibr menu locks: the saver takes the screen",
      s[1].find("Hello") is None and "\u2588" in s[1].text(), s[1])
check("a key shows the box, and a letter typed at the saver is the "
      "password's first",
      s[2].find("Enter your password") is not None and
      s[2].find("Locked -- ") is not None and
      s[2].find("\u2022") is not None and s[2].find("Hello") is None, s[2])
check("a wrong password is refused, and the desktop stays locked",
      s[3].find("Not the password") is not None and s[3].find("Hello") is None,
      s[3])
check("the right one unlocks, and the desktop is back as it was",
      s[5].find("Hello") is not None and "\u2588" not in s[5].text() and ex,
      s[5])

s, ex = saverrun([b"\x1b\x0c", b"\x1c", b"q", b"\x1b", b"\x1b[21~", 1.0,
                  b"right horse\r"], LOCKENV)
check("the Lock Screen shortcut locks too",
      s[0].find("Hello") is None and "\u2588" in s[0].text(), s[0])
check("locked, neither Detach nor quit reaches the desktop",
      s[2].find("Hello") is None and s[2].find("Enter your password")
      is not None, s[2])
check("escape puts the box away, and the next key brings it back",
      s[3].find("Enter your password") is None and
      s[4].find("Enter your password") is not None, s[4])
check("and the password is still what opens it", s[6].find("Hello")
      is not None and ex, s[6])

# Signing in at the login screen resumes the desktop already held, and its
# lock would ask for the same password again: the login says so through the
# control socket (signedin, from login/start.hibr through dt_autohold), and
# the lock goes, the saver with it.
SID = tempfile.mkdtemp(prefix="hibr-signed-")
SIS = os.path.join(SID, "d.ctl")
sp = os.path.join(SID, "s.hibr")
open(sp, "w").write(fixture("%s. %s\nDT_CTL=1\nDT_CTLPATH=%s\ndt_open\n%s\ndt_run\n"
                    "dt_close\n" % (load(MOD), WM, SIS, ONE)))
ts = Term(sp, env=dict(LOCKENV), rows=ROWS, cols=COLS, settle=1.0)
ts.keys([b"\x1b\x0c", 0.5])
locked = ts.screen()
r = subprocess.run([screen.HIBR, tree("programs/desktop/lib/ctl.hibr"),
                    "--socket", SIS, "signedin"], capture_output=True,
                   text=True, timeout=10)
ts.collect(1.0)
back = ts.screen()
ts.quit(b"qy", 1.2)
check("a sign-in at the login screen unlocks the desktop it resumes, with no "
      "second password", locked.find("Hello") is None and
      '"was":"locked"' in r.stdout and back.find("Hello") is not None and
      back.find("Enter your password") is None, (r.stdout, r.stderr, back))
shutil.rmtree(SID, True)


def saverlocked(t):
    """Wait for the saver to be seen, then well past the second it may run."""
    t.until(lambda s: "\u2588" in s.text(), tries=200)
    t.collect(3.0 * slow.BOX)


s, ex = saverrun([saverlocked, b"x", b"\x15right horse\r"],
                 dict(LOCKENV, DT_SAVERSECS="2", DT_LOCKSECS="1"))
check("Lock After locks a saver that has run that long: a key asks for the "
      "password rather than ending it",
      s[1].find("Enter your password") is not None and s[1].find("Hello")
      is None, s[1])
check("and it opens as any lock does", s[2].find("Hello") is not None, s[2])
s, _ = saverrun([3.5, b"x"], dict(LOCKENV, DT_SAVERSECS="2"))
check("with Lock After at never, a key just ends the saver",
      s[1].find("Hello") is not None, s[1])

# A window may keep the screen awake -- a video playing is someone watching
# with no key pressed (Gitea #277) -- and the lock away with it, since the
# lock's own timer starts with the saver. The desktop asks `<app>_awake id`
# at the moment the saver would start, so the answer is always what the
# window is doing then, and a window that has closed is not asked at all.
HELD = ('HDAWAKE=\n'
        'hd_draw() { console put -p "w$1" 1 1 "Held"; }\n'
        'hd_awake() { [ -n "$HDAWAKE" ]; }\n'
        'hd_key() { case $2 in h) HDAWAKE=1 ;; f) HDAWAKE= ;;'
        ' c) dt_wantclose "$1" ;; *) return 1 ;; esac; return 0; }\n'
        'dt_new "Held" 6 20 4 4 hd\n')


def heldrun(feed, env):
    """saverrun's shape, over a window that says it is keeping the screen
    awake after h, not after f, and closes on c."""
    path = "/tmp/hibr-saverhold-%d.hibr" % os.getpid()
    open(path, "w").write(fixture("%s. %s\ndt_open\n%s\ndt_run\ndt_close\n"
                          % (load(MOD), WM, HELD)))
    t = Term(path, env=dict({"DT_SAVER": "clock"}, **env), rows=ROWS,
             cols=COLS, settle=0.5)
    # Up before the first key, as run waits: under a gate's load the h was
    # sent to a desktop not yet reading, lost, and the saver rightly came.
    if not t.idle:
        t.idle = t.until_idle(8 * slow.by(4))
    shots = []
    for f in feed:
        if isinstance(f, float):
            t.collect(f)
        else:
            t.send(f)
            t.collect(0.4)
        shots.append(t.screen())
    t.quit(b"qy", 1.2)
    os.unlink(path)
    return shots


# Seconds till the saver, and enough to see it: two were over before the first key
# came on a slow box, and on a busy machine too, and it was the saver that took it.
SVS = 6
SVW = SVS + 1.5 * slow.by(2)
s = heldrun([b"h", SVW, b"f", SVW], {"DT_SAVERSECS": str(SVS)})
check("a window keeping the screen awake keeps the saver away past its idle time",
      s[1].find("Held") is not None and "█" not in s[1].text(), s[1])
check("and once it stops, the saver comes after the idle time as usual",
      s[3].find("Held") is None and "█" in s[3].text(), s[3])
s = heldrun([b"h", b"c", SVW], {"DT_SAVERSECS": str(SVS)})
check("a window that closes while keeping it awake lets the saver come anyway",
      "█" in s[2].text(), s[2])
s = heldrun([b"h", SVW + 1, b"x"], dict(LOCKENV, DT_SAVERSECS=str(SVS), DT_LOCKSECS="1"))
check("and while it keeps it awake, the lock does not come either",
      s[2].find("Enter your password") is None and s[2].find("Held")
      is not None, s[2])
shutil.rmtree(PAMDIR, True)

# A terminal's program goes on writing behind the saver, and its pty,
# watched, ends every wait at once: unread, the saver redrew as fast as it
# could and took a whole core (0.99.20). CPU time is what is measured, not
# wakes -- a spin makes no voluntary switches.
path = "/tmp/hibr-saverpty-%d.hibr" % os.getpid()
open(path, "w").write(
    fixture("%s. %s\ndt_regload %s\ndt_open\n"
    "DT_OPENCMD=(/bin/sh -c 'while :; do echo x; sleep 0.02; done')"
    "\ndt_new Term 14 44 2 2 term\ndt_run\ndt_close\n"
    % (load(MOD, tree("build/mods/pty.so"), tree("build/mods/term.so")), WM,
       tree("programs/desktop/apps/term.hibr"))))
t = Term(path, env={"DT_SAVERSECS": "1", "DT_SAVER": "clock"}, rows=ROWS,
         cols=COLS, settle=0.6)
t.collect(3.0)
def ticks(pid):
    f = open("/proc/%d/stat" % pid).read().rsplit(")", 1)[1].split()
    return int(f[11]) + int(f[12])
c0 = ticks(t.pid)
t.collect(4.0)
used = (ticks(t.pid) - c0) / os.sysconf("SC_CLK_TCK") / 4.0
sc = t.screen()
t.quit(b"xqy", 1.2)
os.unlink(path)
check("the saver over a terminal that keeps writing costs little, not a "
      "core (%.0f%%)" % (used * 100), "\u2588" in sc.text() and used < 0.3, sc)

# The saver's wait read what windows' programs wrote and nothing else, so a
# watcher's pipe -- sound, the network, Bluetooth, the control socket, the
# polkit agent, every one read by a ticker -- ended each of its waits at once
# from the first event until a key: an unwatched desktop with its saver up
# went round at 82% of a core (Gitea #323). The tickers run there too now;
# the ticker here counts what it read while the saver was up, and the
# console's own guard, were the pipe left unread, would log a line the
# session's error check refuses.
mark = scratch("desktop-saverwatch.mark")
path = scratch("desktop-saverwatch.hibr")
open(path, "w").write(
    fixture("%s. %s\n%s\nTK_N=0\ntk_tick() {\n\t[ -n \"$TK_PTY\" ] || return 0\n"
    "\tdt_watchlines \"$TK_PTY\" || return 0\n"
    "\t[ -n \"$DT_SAVING\" ] && TK_N=$((TK_N + ${#DT_WLINES[@]}))\n"
    "\techo \"$TK_N\" > %s\n}\ndt_ticker tk_tick\ndt_open\n"
    "dt_watchstart \"$HIBR\" -c 'while :; do echo x; sleep 0.1; done'\n"
    "TK_PTY=$DT_WPTY\nconsole watch \"$DT_WFD\"\n"
    "dt_run\ndt_close\n" % (load(MOD), WM, ONE, mark)))
t = Term(path, env={"DT_SAVERSECS": "1", "DT_SAVER": "clock"}, rows=ROWS,
         cols=COLS, settle=0.6)
t.collect(1.6)
c0 = ticks(t.pid)
t.collect(2.0)
used = (ticks(t.pid) - c0) / os.sysconf("SC_CLK_TCK") / 2.0
sc = t.screen()
t.quit(b"xqy", 1.2)
os.unlink(path)
try:
    read = int(open(mark).read().split()[0])
    os.unlink(mark)
except (OSError, ValueError, IndexError):
    read = -1
check("a watcher's pipe is still read while the saver is up (%d lines, "
      "%.0f%% of a core)" % (read, used * 100),
      "\u2588" in sc.text() and read > 5 and used < 0.1 * SANSLOW, (read, used))

# With nothing to run, dt_saverstart clears the screen and leaves DT_SAVING
# empty -- so the next frame is an ordinary one, and dt_saverwait looks at the
# idle clock again. It reset DT_SAVERFROM and not DT_IDLEFROM, so the time was
# still up: it cleared the screen and forced a full redraw on every frame, for
# as long as the desktop ran (Gitea #118). Six savers ship, so the branch is
# reached only by a session that loads none, which is what this fixture makes:
# dt_saverload still sources the real library, so every declaration and the
# real sv_begin are there, and then empties SV_LIST -- the state a machine
# with no savers installed is in, where sv_begin returns 1 on its own. The
# runaway shows as the frame count rather than as the screen, since every one
# of those frames draws the desktop correctly.
path = scratch("desktop-nosaver.hibr")
open(path, "w").write(
    fixture("%s. %s\ndt_saverload() {\n\t[ -n \"$DT_SAVERREADY\" ] && return 0\n"
    "\t. \"$DT_HERE/savers/saver.hibr\"\n\tsv_load\n\tSV_LIST=()\n"
    "\tDT_SAVERREADY=1\n}\n"
    "%s\ndt_open\ndt_run\ndt_close\n" % (load(MOD), WM, ONE)))
t = Term(path, env={"DT_SAVERSECS": "1"}, rows=ROWS, cols=COLS, settle=0.6)
t.collect(1.5)
f0, c0 = t.frames(), ticks(t.pid)
t.collect(4.0)
drew = t.frames() - f0
hot = (ticks(t.pid) - c0) / os.sysconf("SC_CLK_TCK") / 4.0
t.quit(b"qy", 1.2)
os.unlink(path)
# Both, because either alone is thin: with the line removed this measures 57
# frames and 5.2% of a core, against 8 and 0.5% with it, twice in a row -- and
# a frame count on its own was 37 against a threshold of 40, which is a check
# that passes the bug on a slow box. The CPU bound widens under the
# sanitizers, which cost several times as much a frame: 0.99.253's quick
# gate measured the right 8 frames at 2.0%, beside 39 other suites. The
# bug is 57 frames, which the count still refuses.
check("no saver to run clears the screen once a period, not every frame "
      "(%d frames, %.1f%% of a core in 4s)" % (drew, hot * 100),
      drew < 25 and hot < 0.02 * SANSLOW, (drew, hot))

# --- the login screen --------------------------------------------------------
#
# login/login.hibr, run as the suite's own user -- a trial run, which can
# only log in as itself -- against a PAM folder of its own: "lg" takes only
# "right horse" (pam_exec decides, pam_deny refuses, as a real stack's
# "Authentication failure") and opens a session that sets one variable. The session it
# starts is a stub that writes down what it was asked for, as whom, and
# that variable; LG_ONCE ends the screen after one.
LGDIR = tempfile.mkdtemp(prefix="hibr-login-")
open(os.path.join(LGDIR, "chk.sh"), "w").write(
    '#!/bin/sh\ntr -d "\\000" | grep -qx "right horse"\n')
os.chmod(os.path.join(LGDIR, "chk.sh"), 0o755)
open(os.path.join(LGDIR, "env.conf"), "w").write("LG_SUITE DEFAULT=from-pam\n")
open(os.path.join(LGDIR, "lg"), "w").write(
    "auth [success=1 default=ignore] pam_exec.so expose_authtok quiet "
    "%s/chk.sh\nauth requisite pam_deny.so\nauth required pam_permit.so\n"
    "account required pam_permit.so\nsession required pam_permit.so\n"
    "session optional pam_env.so readenv=0 conffile=%s/env.conf\n"
    % (LGDIR, LGDIR))
LGSTUB = os.path.join(LGDIR, "stub.sh")
LGRAN = os.path.join(LGDIR, "ran")
open(LGSTUB, "w").write('#!/bin/sh\necho "$1 $(id -un) $LG_SUITE" > %s\n'
                        'echo "${XDG_SEAT:-none} ${XDG_VTNR:-none}" > %s.seat\n'
                        'echo "said-on-stderr" >&2\n'
                        % (LGRAN, LGRAN))
os.chmod(LGSTUB, 0o755)
LGCFG = os.path.join(LGDIR, "cfg")
os.makedirs(os.path.join(LGCFG, "hibr"))
shutil.copy(tree("tests/img-quad.jpg"), os.path.join(LGCFG, "me.jpg"))
open(os.path.join(LGCFG, "hibr", "me.json"), "w").write(
    '{"name": "Test Person", "line": "Out to lunch", "picture": "%s",'
    ' "session": "shell"}' % os.path.join(LGCFG, "me.jpg"))
ME = os.environ.get("USER") or subprocess.check_output(["id", "-un"]).decode().strip()


def loginrun(feed, env=None):
    """Drive the login screen; screens after each step, and what ran."""
    if os.path.exists(LGRAN):
        os.unlink(LGRAN)
    e = {"LG_PAMDIR": LGDIR, "LG_SERVICE": "lg", "LG_SAVER": "clock",
         "LG_ONCE": "1", "LG_SESSIONCMD": LGSTUB, "XDG_CONFIG_HOME": LGCFG,
         "LG_TITLE": "testbox", "LG_CONFFILE": "/nonexistent"}
    e.update(env or {})
    t = Term(tree("programs/desktop/login/login.hibr"), env=e, rows=ROWS,
             cols=COLS, settle=0.8)
    shots = []
    for f in feed:
        if isinstance(f, float):
            t.collect(f)
        else:
            t.send(f)
            t.collect(0.8)
        shots.append(t.screen())
    t.quit(b"", 1.5)
    ran = open(LGRAN).read().strip() if os.path.exists(LGRAN) else None
    return shots, ran


s, ran = loginrun([0.3, ME[:1].encode(), ME[1:].encode() + b"\r", b"wrong\r",
                   2.5, b"right horse", b"\t", b"\r"])
check("the login screen starts on the saver, with no box",
      "\u2588" in s[0].text() and s[0].find("testbox") is None, s[0])
check("a key brings the box, and a letter typed is the user name's first",
      s[1].find("testbox") is not None and s[1].find("User name") is not None
      and s[1].find(ME[:1]) is not None, s[1])
check("the user name brings that person's own About Me: name and line, read "
      "as them", s[2].find("Test Person") is not None and
      s[2].find("Out to lunch") is not None and s[2].find("Password")
      is not None, s[2])
check("and their picture, from their own file, drawn from the PPM a child "
      "decoded as them", "\u2580" in s[2].text(), s[2])
check("a wrong password is refused there, and nothing starts",
      s[3].find("Not the password") is not None, s[3])
check("the right one logs in as the person, with PAM's session around it -- "
      "and About Me's own session first, Shell, then Tab moved it to Desktop",
      ran == "desktop %s from-pam" % ME, s[-1])

s, ran = loginrun([0.3, b"\x1b[B", ME.encode() + b"\r", b"right horse\r"],
                  {"XDG_CONFIG_HOME": os.path.join(LGDIR, "none")})
check("an arrow brings the box without typing anything, and with no About "
      "Me it is the account's own name, a letter for the picture, the desktop",
      s[1].find("User name") is not None and s[2].find("Password") is not None
      and "\u2580" not in s[2].text() and ran == "desktop %s from-pam" % ME, s[2])

def loginlook():
    """How the screen looks and what it offers, from login.json (Gitea #389):
    a theme and a colour scheme read only from what hibr ships and the system
    scope, the default session, and Sleep, Restart and Shut Down through a
    stand-in logind that answers yes and writes down what it was asked."""
    d = tempfile.mkdtemp(prefix="hibr-lglook-")
    bus = os.path.join(d, "busctl")
    open(bus, "w").write('#!/bin/sh\ncase $1 in --*) shift ;; esac\n'
                         'case $1:$5 in\ncall:Can*) echo "s \\"yes\\"" ;;\n'
                         'call:*) [ -n "$LDFAIL" ] && { echo "Access denied" >&2; exit 1; }\n'
                         '        echo "$5 $6 $7" >> %s/asked ;;\nesac\n' % d)
    os.chmod(bus, 0o755)
    asked = os.path.join(d, "asked")

    def conf(**kw):
        f = os.path.join(d, "login.json")
        json.dump(kw, open(f, "w"))
        return {"LG_CONFFILE": f, "LD_BUSCTL": bus, "LG_SEAT": "seat0",
                "XDG_CONFIG_HOME": os.path.join(LGDIR, "none")}

    def face(sc):
        r, c = sc.find("User name") or (0, 0)
        return sc.style(r, c).get("bg")

    s, _ = loginrun([0.3, b"x"], conf(theme="meadow"))
    check("the login screen draws in its theme's colour scheme",
          face(s[1]) == "#ece9d8", (face(s[1]), s[1]))
    s, _ = loginrun([0.3, b"x"], conf(theme="meadow", colours="paper"))
    check("and a colour scheme of its own wins over the theme's",
          face(s[1]) == "#f5f2ea", face(s[1]))
    # One name, two copies: meadow's colours in the system scope, paper's in
    # a home. The screen must take the first and never see the second.
    home = os.path.join(d, "home")
    sysd = os.path.join(d, "sys")
    os.makedirs(os.path.join(home, "hibr", "colours"))
    os.makedirs(os.path.join(sysd, "colours"))
    open(os.path.join(home, "hibr", "colours", "mine.json"), "w").write(
        open(tree("programs/desktop/colours/paper.json")).read())
    open(os.path.join(sysd, "colours", "mine.json"), "w").write(
        open(tree("programs/desktop/colours/meadow.json")).read())
    s, _ = loginrun([0.3, b"x"], dict(conf(colours="mine"), XDG_CONFIG_HOME=home,
                                      XDG_DATA_HOME=home, HIBR_SYSDIR=sysd))
    check("a scheme an administrator installed is read, and one of the same "
          "name in somebody's home never is, since this is root",
          face(s[1]) == "#ece9d8", face(s[1]))
    s, _ = loginrun([0.3, b"x"], conf(message="Hi\x1b[2Jthere"))
    check("its message is drawn without the control characters in it",
          s[1].find("Hi[2Jthere") is not None, s[1])
    s, ran = loginrun([0.3, b"\x1b[B", ME.encode() + b"\r", b"right horse\r"],
                      conf(session="shell"))
    check("the default session is the settings' for a person who has not "
          "chosen one", ran == "shell %s from-pam" % ME, ran)

    s, _ = loginrun([0.3, b"x", b"\x1b[21~", b"\x1b[B", b"\x1b[B", b"\r",
                     b"\x1b", b"\x1b[A", b"\x1b[A", b"\r"], conf())
    a = open(asked).read().split() if os.path.exists(asked) else []
    check("Power is offered under the box where logind allows it",
          s[1].find("Power  F10") is not None, s[1])
    check("F10 lists what logind allows: Sleep, Hibernate, Restart, Shut Down",
          all(s[2].find(t) is not None for t in
              ("Sleep", "Hibernate", "Restart", "Shut Down")), s[2])
    check("Restart asks first, and Esc takes the question back",
          s[5].find("Restart? Enter: yes") is not None and
          s[6].find("Restart?") is None, (s[5], s[6]))
    check("Sleep goes to logind at once, and nothing else was asked of it",
          a == ["Suspend", "b", "false"], a)
    if os.path.exists(asked):
        os.unlink(asked)
    s, _ = loginrun([0.3, b"x", b"\x1b[21~", b"\x1b[B", b"\x1b[B", b"\x1b[B",
                     b"\r", b"\r"], conf())
    a = open(asked).read().split() if os.path.exists(asked) else []
    check("Shut Down, answered yes, asks logind to power off",
          a == ["PowerOff", "b", "false"], a)
    s, _ = loginrun([0.3, b"x", b"\x1b[21~", b"\r"], dict(conf(), LDFAIL="1"))
    check("and when logind refuses, the box says so rather than going quiet",
          s[3].find("logind refused") is not None, s[3])
    # Tab reaches Power and Enter opens it; Tab goes round the actions
    # inside, and Enter does the one it is on (Gitea #510).
    if os.path.exists(asked):
        os.unlink(asked)
    s, _ = loginrun([0.3, b"x", b"\t", b"\r"], conf())
    check("Tab from the name reaches Power, and Enter on it lists the actions",
          s[3].find("Shut Down") is not None and s[3].find("Hibernate") is not None, s[3])
    s, _ = loginrun([0.3, b"x", b"\x1b[21~", b"\t", b"\t", b"\t", b"\r", b"\r"], conf())
    a = open(asked).read().split() if os.path.exists(asked) else []
    check("and Tab goes round them: three on is Shut Down, which Enter asks "
          "about and Enter again does", a == ["PowerOff", "b", "false"], (a, s[6]))
    # A key the message line names is a button for it (Gitea #511).
    s, _ = loginrun([0.3, b"x"], conf())
    at = s[1].find("Enter to go on")
    s2 = None
    if at:
        s2, _ = loginrun([0.3, b"x", press(at[0], at[1] + 1), release(at[0], at[1] + 1)], conf())
    check("a click on Enter in the hint is Enter: on to the password",
          s2 is not None and s2[3].find("Tab: session") is not None,
          (at, s2[3] if s2 else None))
    # Its own words in a language (cut 2 of #389): Arabic, from the shipped
    # catalogue, the labels against the right of the box and Power under its
    # left. Arabic reaches the screen shaped and in display order, so the
    # check reads where Arabic letters are, not the logical string.
    s, _ = loginrun([0.3, b"x"], conf(language="ar"))
    sc = s[1]
    arab = [(r, sc.row(r)) for r in range(ROWS)
            if re.search("[\u0600-\u06ff\ufb50-\ufeff]", sc.row(r))]
    # Each line ends against the box's right side, and a line that mixes
    # in a word in Latin letters reads from the right as Arabic does: the
    # hint is "Enter" then "to go on", so Enter is the word at the right.
    # It drew left to right, from its first letter's direction, until
    # 0.99.522 (Gitea #548), and read "to go on Enter".
    right = [r for r, t in arab if "\u2502" in t and re.search("\\S  \u2502", t)]
    enter = [t for r, t in arab if "Enter" in t]
    f10 = sc.find("F10")
    box = sc.find("\u2514")
    check("in Arabic the box's words are Arabic, against its right side, and "
          "Power is under its left",
          len(right) >= 2 and sc.find("User name") is None and f10 is not None
          and all("Enter  \u2502" in t for t in enter)
          and box is not None and f10[1] < box[1] + 20, sc)
    # And its buttons are where they are drawn: a click on Shell, found where
    # the mirrored row put it, starts a shell.
    feed = [0.3, b"\x1b[B", ME.encode() + b"\r"]
    s, _ = loginrun(feed, conf(language="ar"))
    sh = s[2].find("\ufed3\ufeaa\ufebc\ufedf\ufe8d"[::-1]) or s[2].find("\ufe94\ufed3\ufeaa\ufebc\ufedf\ufe8d")
    s, ran = loginrun(feed + ([press(sh[0], sh[1] + 2), release(sh[0], sh[1] + 2),
                               b"right horse\r"] if sh else []),
                      dict(conf(language="ar"), XDG_CONFIG_HOME=os.path.join(LGDIR, "none")))
    check("in Arabic a click on Shell, where the mirrored row drew it, starts a shell",
          sh is not None and ran == "shell %s from-pam" % ME, (sh, ran, s[2]))
    s, _ = loginrun(feed, conf())
    sh = s[2].find(" Shell ")
    s, ran = loginrun(feed + ([press(sh[0], sh[1] + 2), release(sh[0], sh[1] + 2),
                               b"right horse\r"] if sh else []),
                      dict(conf(), XDG_CONFIG_HOME=os.path.join(LGDIR, "none")))
    check("and in English a click on Shell starts a shell, where the row drew it",
          sh is not None and ran == "shell %s from-pam" % ME, (sh, ran, s[2]))
    s, _ = loginrun([0.3, b"x"], conf(language="nosuch"))
    check("a language that is not installed leaves the screen in English",
          s[1].find("User name") is not None, s[1])
    s, _ = loginrun([0.3, b"x", b"\x1b[21~"], conf(power="off"))
    check("power off in the settings offers none of it",
          s[1].find("Power  F10") is None and s[2].find("Shut Down") is None, s[2])
    e = conf()
    e.pop("LG_SEAT")
    s, _ = loginrun([0.3, b"x"], e)
    check("nor does a screen that is not at the computer: no seat, no VT",
          s[1].find("Power  F10") is None, s[1])
    shutil.rmtree(d, True)


loginlook()

s, ran = loginrun([0.3, b"r", b"oot\r", b"anything\r", 2.2, b"\x1b", b"\x1b"])
check("root is refused at the box", s[3].find("root cannot log in here")
      is not None and ran is None, s[3])
check("escape goes back to the user name, and again to the saver",
      s[5].find("User name") is not None and s[6].find("testbox") is None, s[6])

# Getting out of the password box (0.99.305): a refusal says how, and
# backspace with nothing typed goes back to the name, kept to be put right;
# a click chooses the session, and the session's own errors reach the
# terminal rather than this screen's log, which is where a shell's prompt
# went, so Shell looked like a screen that never answered.
s, ran = loginrun([0.3, b"n", b"obody-here\r", b"x\r", 2.5, b"\x7f"])
check("a refusal says how to go back to the name",
      s[3].find("Esc: name") is not None, s[3])
check("and backspace with nothing typed goes back to it, the name kept",
      s[5].find("User name") is not None and s[5].find("nobody-here") is not None,
      s[5])
s0, _ = loginrun([0.3, ME.encode() + b"\r"],
                 {"XDG_CONFIG_HOME": os.path.join(LGDIR, "none")})
sr, scol = s0[1].find(" Shell ") or (0, 0)
s, ran = loginrun([0.3, ME.encode() + b"\r", press(sr, scol + 2),
                   release(sr, scol + 2), b"right horse\r", 1.0],
                  {"XDG_CONFIG_HOME": os.path.join(LGDIR, "none"),
                   "LG_SEAT": "seat0", "LG_VTNR": "7"})
check("a click on Shell chooses it", ran == "shell %s from-pam" % ME, ran)
check("and what the session says on standard error reaches the terminal",
      any(x.find("said-on-stderr") is not None for x in s), s[-1])
seat = open(LGRAN + ".seat").read().strip() if os.path.exists(LGRAN + ".seat") else None
check("LG_SEAT and LG_VTNR reach the session through PAM, as pam_systemd "
      "reads them", seat == "seat0 7", seat)

s, ran = loginrun([0.3, b"n", b"obody-here\r", b"x\r"])
check("a name with no account gets a password box like any other, and a "
      "refusal", s[2].find("nobody-here") is not None and
      s[3].find("Not the password") is not None and ran is None, s[3])
# Reading About Me as the person gets five seconds: one made a pipe that
# nobody writes to must not hang the screen for everyone else.
FIFOCFG = os.path.join(LGDIR, "fifo")
os.makedirs(os.path.join(FIFOCFG, "hibr"))
os.mkfifo(os.path.join(FIFOCFG, "hibr", "me.json"))
s, ran = loginrun([0.3, ME.encode() + b"\r", 6.0], {"XDG_CONFIG_HOME": FIFOCFG})
check("an About Me that is a pipe nobody writes to does not hang the screen",
      s[2].find("Password") is not None, s[2])

# start.hibr is what a login runs, as the person: it keeps the session
# chosen in their About Me -- keeping everything else there -- and then
# becomes it; a shell starts as a login shell, its name with a dash.
open(os.path.join(LGCFG, "hibr", "me.json"), "w").write(
    '{"name": "Test Person", "session": "desktop"}')
r = subprocess.run([tree("build/hibr"), tree("programs/desktop/login/start.hibr"),
                    "shell"], input=b'echo "name=$0"\nexit\n', capture_output=True,
                   env=dict(os.environ, XDG_CONFIG_HOME=LGCFG, SHELL="/bin/sh",
                            ENV="", HOME=LGDIR), timeout=20)
me = open(os.path.join(LGCFG, "hibr", "me.json")).read()
check("start.hibr keeps the session chosen in About Me, and keeps the rest",
      '"session": "shell"' in me and "Test Person" in me, me)
check("and Shell is the person's own shell, started as a login shell",
      b"name=-sh" in r.stdout, r.stdout + r.stderr)

# The box over a moving saver never shows the saver through it (Gitea
# #259). sv_frame flushed the saver's frame on its own, before the box was
# drawn over it and flushed again, so every frame reached the terminal
# twice and the saver was on screen inside the box between the two --
# measured as a toaster on the box's corner in 40 samples of 40, and five
# of six savers bleeding. Sampled across several seconds rather than once,
# since a single screen read after the last flush shows the box whole
# either way: what is checked is every state the terminal is shown.
t = Term(tree("programs/desktop/login/login.hibr"),
         env={"LG_SERVICE": "nosuch", "LG_SAVER": "toasters",
              "XDG_CONFIG_HOME": LGCFG, "LG_TITLE": "testbox",
              "LG_CONFFILE": "/nonexistent"},
         rows=ROWS, cols=COLS, settle=0.8)
t.collect(1.0)
t.send(b"x")
t.collect(0.8)
bw, bh = min(56, COLS - 2), 14
br, bc = (ROWS - bh) // 2, (COLS - bw) // 2
bled = []
face = None
for i in range(30):
    t.collect(0.15)
    sc = t.screen()
    if face is None:
        face = sc.style(br + 3, bc + 2)["bg"]
    edge = [sc.at(br, bc), sc.at(br + bh - 1, bc + bw - 1)] + \
        [sc.at(r, c) for r in range(br + 1, br + bh - 1) for c in (bc, bc + bw - 1)]
    if edge[:2] != ["┌", "┘"] or set(edge[2:]) != {"│"} or any(
            sc.style(r, c)["bg"] not in (face, "#2d3748")
            for r in range(br + 1, br + bh - 1) for c in range(bc + 1, bc + bw - 1)):
        bled.append(i)
t.quit(b"", 1.0)
check("the login box over a moving saver never shows the saver through it, "
      "in any frame the terminal is sent", not bled, bled)
shutil.rmtree(LGDIR, True)

# --- recovering ------------------------------------------------------------
#
# A held desktop runs under a supervisor (DT_SUPERVISE, on when held, off
# under the harness unless asked). Here it is asked, and the desktop is
# killed with SIGSEGV twelve seconds in -- old enough to be started again
# -- once only, a file saying it already happened. The new one puts the
# window back from the snapshot, says why, and quits cleanly.
RD = tempfile.mkdtemp(prefix="hibr-recover-")
mark = os.path.join(RD, "crashed")
path = os.path.join(RD, "crash.hibr")
open(path, "w").write(fixture("%s. %s\ndt_open\n[ \"$DT_RESTORED\" = 1 ] || dt_new \"Hello\" 8 30 6 10\n"
                      "[ -e %s ] || { : > %s; ( sleep 12; kill -SEGV $$ ) & }\ndt_run\ndt_close\n"
                      % (load(MOD), WM, mark, mark)))
t = Term(path, env={"DT_SUPERVISE": "on"}, rows=ROWS, cols=COLS, settle=1.5)
t.collect(2.0)
before = t.screen().find("┤ Hello ├")
t.collect(16.0)
sc = t.screen()
log = open(t.log).read() if os.path.exists(t.log) else ""
check("a desktop that dies on a signal is started again, its windows back",
      before == (6, 12) and sc.find("┤ Hello ├") == (6, 12)
      and "died on signal 11" in log and "restored 1 windows" in log, log)
t.quit(b"qy", 3)
check("and quits as usual afterwards", t.exited and t.status == 0, t.status)

# A SIGTERM is a request to stop: the windows are written down, the desktop
# exits 143, and the next start reopens them once; after a Quit, nothing.
ST = os.path.join(RD, "state")
def recsess(name, extra):
    p = os.path.join(RD, name)
    open(p, "w").write(fixture("%s. %s\ndt_open\n%s\ndt_run\ndt_close\n" % (load(MOD), WM, extra)))
    return p
t = Term(recsess("a.hibr", '[ "$DT_RESTORED" = 1 ] || dt_new "Kept" 8 30 6 10\n( sleep 2; kill -TERM $$ ) &'),
         env={"XDG_STATE_HOME": ST}, rows=ROWS, cols=COLS, settle=1.0)
t.collect(4.0)
t.wait(3)
check("SIGTERM writes the windows down and exits 143",
      t.exited and t.status == 143 * 256, t.status)
t = Term(recsess("b.hibr", ""), env={"XDG_STATE_HOME": ST}, rows=ROWS, cols=COLS, settle=1.5)
t.collect(2.0)
sc = t.screen()
check("the next start reopens them, and says so",
      sc.find("┤ Kept ├") == (6, 12) and sc.find("Reopened") is not None, sc)
t.quit(b"qy", 3)
t = Term(recsess("c.hibr", ""), env={"XDG_STATE_HOME": ST}, rows=ROWS, cols=COLS, settle=1.5)
t.collect(2.0)
sc = t.screen()
check("a Quit leaves nothing to reopen", sc.find("┤ Kept ├") is None, sc)
t.quit(b"qy", 3)
# A snapshot saved before 0.99.533 could hold a record with no size -- a
# window gone, its column written back by a drag (Gitea #552) -- and every
# restart brought it back and drew it. Such a record is left out, and the
# windows beside it come back as they were.
GS = os.path.join(RD, "gstate")
t = Term(recsess("ga.hibr", '[ "$DT_RESTORED" = 1 ] || dt_new "Kept" 8 30 6 10\n( sleep 2; kill -TERM $$ ) &'),
         env={"XDG_STATE_HOME": GS}, rows=ROWS, cols=COLS, settle=1.0)
t.collect(4.0)
t.wait(3)
snaps = [os.path.join(dp, f) for dp, _, fs in os.walk(GS) for f in fs
         if f.endswith(".json") and os.sep + "restart" + os.sep in os.path.join(dp, f)]
for sp in snaps:
    sj = json.load(open(sp))
    if "win" in sj:
        sj["win"]["392"] = {"row": "", "col": "221", "draw": "", "key": ""}
        sj["stack"] = ("w392 " + sj.get("stack", "")).strip()
        json.dump(sj, open(sp, "w"))
t = Term(recsess("gb.hibr", ""), env={"XDG_STATE_HOME": GS}, rows=ROWS, cols=COLS, settle=1.5)
t.collect(2.0)
sc = t.screen()
t.quit(b"qy", 3)
log = open(t.log).read() if os.path.exists(t.log) else ""
check("a saved record with no size is left out on restore, the windows beside it back",
      snaps != [] and sc.find("┤ Kept ├") == (6, 12) and "window 392: saved with no size" in log
      and "dt_chrome" not in log, (snaps, log[-800:], sc))

# Restart Desktop carries a terminal's program across the exec as this
# process's child, so a restart that carries one -- here from a desktop
# that had no supervisor into one that would -- stays unsupervised: the
# program is still the desktop's own child, and the window comes back.
path = os.path.join(RD, "rs.hibr")
open(path, "w").write(fixture("%s. %s\n%s\n[ -n \"$DT_RESTORE\" ] && export DT_SUPERVISE=on\ndt_open\n"
                      "[ \"$DT_RESTORED\" = 1 ] || dt_launch term\ndt_run\ndt_close\n" % (load(MOD), WM, TERMLOAD)))
t = Term(path, rows=ROWS, cols=COLS, settle=1.5)
t.collect(2.0)
t.keys([b"\x1b[21~", 0.3, b"r", 4.0])
kids = [str(k) for k in screen.children(t.pid)]
log = open(t.log).read() if os.path.exists(t.log) else ""
# The terminal's program runs on a pty the desktop owns (ADR 0050, mods/pty),
# so it is the desktop's child beside the app processes' zygote; no child is
# a desktop a supervisor started.
prog = re.findall(r"term's terminals: spawned \d+ (\d+)", log)


def kidcmd(k):
    try:
        return open("/proc/%s/cmdline" % k).read()
    except OSError:
        return ""


check("a restart carrying a terminal's program stays unsupervised, the program its child",
      "no supervisor until the next start" in log and "restored 1 windows" in log
      and prog and prog[-1] in kids and not any("[desktop]" in kidcmd(k) for k in kids),
      (kids, prog, log))
t.quit(b"qy", 3)

# An app's arithmetic slip fails the command, not the desktop: the shell's
# keepgoing option, which dt_open turns on.
expect(r"arithmetic: syntax error")
path = os.path.join(RD, "slip.hibr")
open(path, "w").write(fixture("%s. %s\ndt_open\nslip_key() { [ \"$2\" = x ] || return 1; echo $(( 1 + )); return 0; }\n"
                      "dt_app slip Slip 8 30\ndt_new Slip 8 30 6 10 slip\ndt_run\ndt_close\n" % (load(MOD), WM)))
t = Term(path, rows=ROWS, cols=COLS, settle=1.5)
t.collect(1.5)
t.keys([b"x", 0.5])
sc = t.screen()
t.quit(b"qy", 3)
log = open(t.log).read() if os.path.exists(t.log) else ""
check("an arithmetic error in an app is logged and the desktop carries on",
      sc.find("┤ Slip ├") is not None and "arithmetic" in log and t.exited and t.status == 0,
      (log, t.status))

# --- the wallpaper as pixels -------------------------------------------------
#
# The wallpaper is the one picture with text drawn over it in the same frame --
# the bar, every window, the icons -- so it is placed under the text
# (`img draw -u`) and the cells it covers are blanked with no colours of their
# own first: a bitmap writes no cells, and a cell with a background colour
# paints over a picture the terminal is compositing below the glyphs. It was
# never pixels at all before 0.99.79 (Gitea #104), on sixel either.
import struct as _struct, zlib as _zlib

WPD = tempfile.mkdtemp(prefix="hibr-wall-")


def wallpng(name, w, h):
    raw = b"".join(b"\x00" + bytes(v for x in range(w)
                                   for v in (x % 256, y * 2 % 256, 160))
                   for y in range(h))

    def chunk(tag, data):
        body = tag + data
        return (_struct.pack(">I", len(data)) + body
                + _struct.pack(">I", _zlib.crc32(body)))

    path = os.path.join(WPD, name)
    open(path, "wb").write(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", _struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", _zlib.compress(raw)) + chunk(b"IEND", b""))
    return path


WALL = wallpng("wall.png", 160, 100)


# Wider than the screen in pixels at 80 cells of 8, which is what makes
# center's own column negative.
WIDE = wallpng("wide.png", 1600, 200)


def wallrun(mode, gfx="kitty", feed=(), wmode="stretch", wall=None):
    """A desktop with a wallpaper, on a pty that says what a cell measures."""
    path = os.path.join(WPD, "s.hibr")
    open(path, "w").write(
        fixture("%s. %s\nDT_IMGMODE=%s\nDT_WALLIMG=%s\nDT_WALLMODE=%s\n"
        "dt_open\ndt_new \"Hello\" 8 30 6 10\ndt_run\ndt_close\n"
        % (load(MOD, "build/mods/img.so"), WM, mode, wall or WALL, wmode)))
    t = Term(path, env={"DT_TICK": "60", "HIBR_GFX": gfx}, rows=ROWS,
             cols=COLS, settle=1.0, cellw=8, cellh=16)
    t.collect(1.0)
    t.keys(feed)
    sc = t.screen()
    t.quit(b"qy", 1.0)
    return sc


sc = wallrun("pixels")
check("the wallpaper is one picture at the top left corner",
      len(sc.images) == 1 and sc.images[0][:2] == (0, 0), sc.images)
check("and the bar and a window are still text over it",
      sc.find("Window") is not None and sc.find("┤ Hello ├") is not None, sc)
check("placed under the text, so a terminal that keeps it is sent it once",
      len([a for a in sc.apc if "a=T" in a]) == 1 and
      any("z=-1" in a for a in sc.apc), [a[:40] for a in sc.apc][:2])
sc = wallrun("half")
check("asked for blocks it is cells, with nothing sent as a bitmap",
      not sc.images and sc.find("┤ Hello ├") is not None, (sc.images, sc))


# A terminal window over that wallpaper, with a program in it that paints a
# block in its own background colour and then puts the background back to the
# terminal's own (Gitea #194). Here rather than in tests/apps.py because the
# fault needs a picture wallpaper and a pty that says what a cell measures,
# which is this file's own harness; what it checks is the terminal app.
#
# "terminal" colours mean a cell nothing coloured is the real terminal's own,
# which the kitty protocol composites the picture *below* -- so a program's
# own untouched cells were see-through, and the window had no background at
# all where the program had not painted one. The ink stays the terminal's and
# the background becomes the window's face.
PAINT = (r"""printf '\033[48;2;0;0;200m\033[2J\033[H'; printf 'PAINTED\r\n';"""
         r"""printf '\033[49m'; printf 'PLAINBG\r\n'; sleep 30""")


def wallterm(colours):
    path = os.path.join(WPD, "t.hibr")
    open(path, "w").write(
        fixture("%s. %s\nDT_APPDIRS+=(\"%s\")\ndt_apps\n"
        "DT_IMGMODE=pixels\nDT_WALLIMG=%s\nDT_WALLMODE=stretch\n"
        "DT_TERMCOLOURS=%s\nDT_TERMTRANS=0\nDT_INK='#cbd5e0'\nDT_FACE='#101820'\n"
        "dt_open\nDT_OPENCMD=(/bin/sh -c '%s')\ndt_launch term\ndt_run\ndt_close\n"
        % (load(MOD, "build/mods/img.so"), WM, tree("programs/desktop/apps"),
           WALL, colours, PAINT.replace("'", "'\\''"))))
    t = Term(path, env={"DT_TICK": "60", "HIBR_GFX": "kitty"}, rows=ROWS,
             cols=COLS, settle=1.0, cellw=8, cellh=16)
    t.until(lambda s: s.find("PLAINBG") is not None, tries=60)
    sc = t.screen()
    t.quit(b"qy", 1.0)
    return sc


for colours, what in (("terminal", "the terminal's own colours"),
                      ("theme", "the theme's colours")):
    sc = wallterm(colours)
    at, plain = sc.find("PAINTED"), sc.find("PLAINBG")
    bg = sc.style(plain[0], plain[1] + 2)["bg"] if plain else None
    own = sc.style(at[0], at[1] + 2)["bg"] if at else None
    check("with %s over a picture wallpaper, a cell the program leaves "
          "default is the window's face" % what, bg == "#101820",
          (bg, sc))
    check("and with %s the program's own background is still its own" % what,
          own == "#0000c8", (own, sc))


# A picture under the text is kept only while its caller places it again, so
# the frame that stops placing it is the frame it goes. dt_wall is allowed to
# paint nothing when nothing it paints has changed, and from 0.99.83 that
# frame took the whole wallpaper off the screen until the next key -- reported
# as shadows blinking and tearing while a window moved, since what a shadow
# falls on is cells blanked for the picture one moment and painted the next.
# A gated frame places it too now, which costs nothing: img keeps a record of
# what it last placed and asks the display to keep what it has, where handing
# the pixels over again makes the display hash all 6.3 MB of them -- 19.6 ms
# for a screenful, on every frame that painted the wallpaper, which is what
# made a desktop in Pixels cost what it did (a frame went 23.8 ms to 2.2).
def wallsent(sc):
    """What the terminal was told about pictures: placements and deletes. A
    live *set* is the wrong assertion -- the old bug dropped the picture and
    placed a new one with a fresh id, so the set is size 1 again whenever the
    last frame happened to be one that painted, which is pure timing. One
    placement and no delete at all is the thing that must hold."""
    return ([a for a in sc.apc if "a=T" in a], [a for a in sc.apc if "a=d" in a])


put, gone = wallsent(wallrun("pixels", feed=[press(6, 12), 0.3, drag(9, 30),
                                             0.3, release(9, 30), 1.4]))
check("a wallpaper of real pixels is placed once and never deleted, though a "
      "window moved over it", len(put) == 1 and not gone,
      "%d placed, %d deleted" % (len(put), len(gone)))
put, gone = wallsent(wallrun("pixels", feed=[2.4]))
check("nor by two seconds of being left alone, which once took it away",
      len(put) == 1 and not gone,
      "%d placed, %d deleted" % (len(put), len(gone)))
# zoom and center mean the picture overflows and is cropped, so dt_wallfit
# hands over a rectangle taller or wider than the screen, with a negative row
# or column. Until 0.99.95 the display refused exactly that and img fell back
# to half blocks, so neither mode had ever been pixels on any terminal, and
# DT_IMGMODE had no effect for anyone using either (Gitea #117). Measured
# against 0.99.94's own image.c: zero placements for both, one for stretch.
sc = wallrun("pixels", feed=[2.4], wmode="zoom")
put, gone = wallsent(sc)
check("a zoom wallpaper is pixels, cropped to the screen rather than refused",
      len(put) == 1 and not gone and sc.images[0][:2] == (0, 0),
      "%d placed, %d deleted, %s" % (len(put), len(gone), sc.images))
check("and it is the whole screen's worth of cells, not the fitted rectangle",
      len(put) == 1 and "c=%d" % COLS in put[0] and "r=%d" % ROWS in put[0],
      put)
check("the window is still drawn as text over it", sc.find("┤ Hello ├") is not None, sc)
# center uses the source's own pixel width as a column count, so a picture
# wider than the screen in pixels gives a negative column -- the other half
# of the same bug.
sc = wallrun("pixels", feed=[2.4], wmode="center", wall=WIDE)
put, gone = wallsent(sc)
check("so is a center wallpaper wider than the screen",
      len(put) == 1 and not gone, "%d placed, %d deleted" % (len(put), len(gone)))
shutil.rmtree(WPD, True)

# The bar has a pane of its own since 0.99.129 (Gitea #161), so its cells
# are the bar's and a frame that changes nothing on it need not draw it.
#
# Counted on dt_barput, the one function that writes through that pane, by
# redefining it in the session -- a function defined again replaces the
# first, which is how every other saving in this desktop has been
# attributed. Not on frames: the harness's own desktop has other things
# that wake it, so a frame count cannot tell the bar's work from theirs,
# which is the lesson about_dirty's own check records.
#
# The first version of this gate tested `[ -z "$DT_FORCEDRAW" ]`, and that
# variable's default is the *string* "0" -- so the gate never fired at all
# and the bar drew on four of four identical frames. Measured, not read:
# 11 writes, then 22, then 33. Every other reader compares it against 1.
gate = scratch("bar-gate.txt")
run('dt_new One 6 20 3 4\n'
    'BP=0\n'
    'dt_barput() { BP=$((BP + 1)); '
    'console put -p bar 0 $(($1 - DT_PRIMARY_COL)) "$2"; }\n'
    'dt_draw\na=$BP\n'
    'dt_draw\nb=$BP\n'
    'DT_NOTEUNSEEN=3\ndt_draw\nc=$BP\n'
    'dt_draw\nd=$BP\n'
    'printf "%s %s %s %s\\n" "$a" "$b" "$c" "$d" > ' + gate + '\n')
got = open(gate).read().split() if os.path.exists(gate) else []
if os.path.exists(gate):
    os.unlink(gate)
check("a frame that changes nothing on the bar does not draw it, and one "
      "that changes something does",
      len(got) == 4 and int(got[0]) > 0 and got[1] == got[0]
      and int(got[2]) > int(got[1]) and got[3] == got[2], got)

# The bar's own items are files of menubar/ (Gitea #392): one of yours of the
# same name, in ~/.config/hibr/menubar, replaces the shipped one and takes its
# place on the bar; and with no order chosen the order holds the ordinary
# items only, never
# the four that pin their places.
mbconf = tempfile.mkdtemp(prefix="hibr-mbconf-")
os.makedirs(os.path.join(mbconf, "hibr", "menubar"))
open(os.path.join(mbconf, "hibr", "menubar", "clock.hibr"), "w").write(
    'dt_baritem clock "TICKTOCK"\ndt_baripin clock 2\n')
seqf = scratch("bar-seq.txt")
sc, _ = run(regfile('dt_baritem zz "ZZ" true\n') + 'dt_barseq\n'
            'printf "%s\\n" "${DT_BARSEQ[*]}" > ' + seqf + '\n',
            env={"XDG_CONFIG_HOME": mbconf, "DT_BARTIME": "12:34"})
seq = open(seqf).read().split() if os.path.exists(seqf) else None
if os.path.exists(seqf):
    os.unlink(seqf)
shutil.rmtree(mbconf, True)
bar = sc.row(0)
check("a menubar/clock.hibr of your own replaces the clock, in the clock's "
      "own place between the icon and the application menu",
      "TICKTOCK" in bar and "12:34" not in bar
      and bar.find("TICKTOCK") < bar.find("Desktop") and bar.find("⚑") < bar.find("TICKTOCK"),
      bar)
check("and with no order chosen it holds the ordinary items, not the four that pin "
      "their places", seq == ["zz"], seq)

# An app can put an item on the bar (Gitea #160): a state that changes,
# beside the clock, which is what a Control Strip module is not -- the strip
# is a glyph and a click the person positions themselves.
sc, _ = run('dt_new One 6 20 3 4\n' + regfile('dt_baritem sync "SYNC"\n'))
bell, item = sc.find("\u2691"), sc.find("SYNC")
check("an item an app puts on the bar is drawn left of the notification icon",
      item is not None and bell is not None and item[0] == 0
      and item[1] < bell[1], (item, bell, sc.row(0)))
# Clicked, it runs the words it was registered with -- words, not a string:
# a value with a space in it reached its callback as two arguments the last
# time this desktop joined them.
#
# The screen is taken before quitting, not through run()'s own teardown: a
# note lasts until the next key and `qy` is a key, so what the note proves
# would be gone by the time run() captured it.
ITEM = ('dt_new One 6 20 3 4\n'
        + regfile('dt_baritem sync "SYNC" dt_note "the bar item ran"\n'))
ipath = scratch("desktop-baritem.hibr")
open(ipath, "w").write(fixture("%s. %s\ndt_open\n%s\ndt_run\ndt_close\n"
                       % (load(MOD), WM, ITEM)))
it = Term(ipath, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.6)
ipos = it.screen().find("SYNC")
if ipos:
    it.keys([press(0, ipos[1]), release(0, ipos[1])])
isc = it.screen()
check("and a click on it runs the words it was registered with",
      ipos is not None and isc.find("the bar item ran") is not None,
      (ipos, isc))
it.quit(b"qy", 1.2)
os.unlink(ipath)
# Setting it to nothing takes it off, which is one call rather than two.
sc, _ = run('dt_new One 6 20 3 4\n'
            + regfile('dt_baritem sync "SYNC"\ndt_baritem sync ""\n'))
check("and setting it to nothing takes it off the bar",
      sc.find("SYNC") is None and sc.find("\u2691") is not None, sc.row(0))

# The bar lays its titles out in display columns, not characters. dt_layoutm
# -- the mirrored one -- always did; dt_layout, the default, counted
# characters, so a title holding a glyph wider than a cell laid every title
# after it out one column short, and dt_mhit reads these very numbers to
# answer a click. Asserted on the table rather than on the screen: that is
# where the wrongness was (ADR 0021).
wide = scratch("bar-wide.txt")
run('MB_N=0\ndt_menu "AB"\ndt_end\ndt_menu "\u6f22\u5b57"\ndt_end\n'
    'dt_menu "CD"\ndt_end\ndt_layout\n'
    'printf "%s %s %s %s %s %s\\n" "${MB[0]["x"]}" "${MB[0]["tw"]}" '
    '"${MB[1]["x"]}" "${MB[1]["tw"]}" "${MB[2]["x"]}" "${MB[2]["tw"]}" > '
    + wide + '\n')
w = open(wide).read().split() if os.path.exists(wide) else []
if os.path.exists(wide):
    os.unlink(wide)
# "AB" is 4 columns with its spaces and the two wide glyphs are 6, so the
# third title starts at 1 + 4 + 6. Counting characters would say 1 + 4 + 4.
check("a menu title holding a wide glyph is laid out in columns, so the "
      "title after it starts where it is drawn",
      len(w) == 6 and w[1] == "4" and w[3] == "6" and
      int(w[4]) == int(w[2]) + 6, w)

# Process names, which a person reads in two different places that hold
# two different numbers of bytes (Gitea #168). `ps` reads the argv region
# and gets the sentence; `top`, htop's default column, `pgrep` and
# `killall` read the kernel's own name, which is 15 usable bytes -- and
# passing the sentence to both is what left `desktop [Termin` and
# `hibr [hold: bli` cut mid-word where a person actually looks.
#
# The short name is role first with no brackets, because `ps` wraps a
# defunct process's own name in brackets and a name holding them reads as
# `[desktop [x]] <defunct>`. The window's id goes last and is never
# dropped: it is the handle `desktop ctl windows` lists it under, so it is
# what still identifies the window when the title has to be cut.
#
# Read from /proc rather than from `ps`, and the pty children are waited
# for rather than slept on: a terminal's program starts at its first draw,
# not at dt_new, so a fixed pause here is the load-dependent assumption
# this suite has been bitten by before.
def ptree(pid, depth=0, out=None):
    out = out if out is not None else []
    for c in screen.children(pid):
        try:
            comm = open("/proc/%d/comm" % c).read().strip()
            argv = open("/proc/%d/cmdline" % c).read().replace("\0", " ").strip()
            fd0 = os.readlink("/proc/%d/fd/0" % c)
        except Exception:
            continue
        out.append((c, comm, argv, fd0))
        ptree(c, depth + 1, out)
    return out


npath = scratch("desktop-names.hibr")
open(npath, "w").write(
    fixture("%s. %s\n%s\ndt_open\n"
    'DT_OPENCMD=("$HIBR"); DT_OPENSELF=1; DT_OPENSHELL=1\n'
    'dt_new Files 8 30 3 4 term\n'
    'DT_OPENCMD=("$HIBR"); DT_OPENSELF=1; DT_OPENSHELL=1\n'
    'dt_new "A-very-long-window-title" 8 30 12 4 term\n'
    "dt_run\ndt_close\n" % (load(MOD), WM, APPS)))
nt = Term(npath, rows=ROWS, cols=COLS, settle=1.0)
kids = []
for _ in range(40):
    nt.collect(0.3)
    kids = [k for k in ptree(nt.pid) if "pts" in k[3]]
    if len(kids) >= 2:
        break
own = open("/proc/%d/comm" % nt.pid).read().strip()
byargv = {k[2]: k[1] for k in kids}
nt.quit(b"qy", 1.0)
os.unlink(npath)
check("the desktop's own short name is its role, with no brackets to nest "
      "when it dies", own == "desktop", own)
# The long name leads with what the process is and then says which window
# of which session: `term [work::1:Files]` held, `term [1:Files]` not --
# and this fixture is not held, so there is no session to name and the
# form leaves it out rather than standing a placeholder in for one. It
# said `desktop [Files 1]` before, which named the role of whatever
# started it (Gitea #213). The short name is unchanged: it is the kernel's
# fifteen bytes and was already right.
check("a terminal window's shell says which window it is, in both places",
      byargv.get("term [1:Files]") == "term:Files:1", (byargv, kids))
check("and a title too long for the kernel's 15 bytes keeps the window id, "
      "which is the handle, rather than being cut after the role",
      any(c.startswith("term:A-very") and c.endswith(":2") and len(c) <= 15
          for c in byargv.values()), byargv)
check("every short name fits what the kernel keeps, so none is cut mid-word",
      all(len(c) <= 15 for c in [own] + list(byargv.values())),
      [own] + list(byargv.values()))

# --- a session older than the desktop inside it (Gitea #174) ----------------
#
# hold renders every client from the emulator in its *server* process, and
# that server keeps the modules it was started with for the life of the
# session. So a fix in mods/hold, mods/term or mods/pty does not reach a
# running session at all, and Restart Desktop -- which re-execs the desktop
# *inside* that server -- cannot change it. The existing mark says "a newer
# hibr is on disk, restart", which for those three modules is wrong in the
# direction that wastes someone's day: they restart, the mark clears, and the
# old emulator is still there. It cost exactly that, diagnosing a wallpaper
# against a session painted by code from before the fix.
#
# Both directions are made here rather than waited for. A parent that names
# itself the way a hold server does (title -s, 0.99.131) and runs the same
# binary is a current session; one running a copy at another path is what an
# apt upgrade leaves behind, since the running image is then a deleted inode
# and $HIBR is the new one.
SESSD = tempfile.mkdtemp(prefix="hibr-sessold-")
SESSOLD = os.path.join(SESSD, "oldhibr")
# The copy has to be of the *image*, not of whatever was invoked: under the
# sanitizers $HIBR is a setarch wrapper script (tests/asan.py's own, for the
# ASLR workaround), and a copy of a wrapper execs the very same binary -- so
# both sides of this comparison were one image and the session read FRESH
# where the check wanted STALE. Measured: either wrapper answers
# /home/.../build/asan/hibr for $HIBR. The real image is what the shell
# reports as $HIBR, which is /proc/self/exe; where the harness runs through
# a wrapper, the copy gets a wrapper of its own so it is still started the
# way the sanitizer build has to be.
SESSREAL = subprocess.run([screen.HIBR, "-c", "echo $HIBR"], capture_output=True,
                          text=True).stdout.strip() or screen.HIBR
SESSBIN = os.path.join(SESSD, "oldimage")
shutil.copy(SESSREAL, SESSBIN)
os.chmod(SESSBIN, 0o755)
if open(screen.HIBR, "rb").read(2) == b"#!":
    open(SESSOLD, "w").write(open(screen.HIBR).read().replace(SESSREAL, SESSBIN))
else:
    shutil.copy(SESSBIN, SESSOLD)
os.chmod(SESSOLD, 0o755)
open(os.path.join(SESSD, "inner.hibr"), "w").write(
    ". %s\ndt_sessionold && echo STALE || echo FRESH\n"
    % tree("programs/desktop/wm/restart.hibr"))
open(os.path.join(SESSD, "outer.hibr"), "w").write(
    'title -s "hold:t" "hold t"\n"%s" %s\n'
    % (screen.HIBR, os.path.join(SESSD, "inner.hibr")))


def sessold(parent, held=True):
    """dt_sessionold, run under a parent that looks like a hold server."""
    env = dict(os.environ, DT_ROWS="1")
    env["HIBR_HOLD"] = "t" if held else ""
    return subprocess.run([parent, os.path.join(SESSD, "outer.hibr")],
                          capture_output=True, text=True, env=env).stdout.strip()


r = sessold(screen.HIBR)
check("a session whose server runs the same binary is not called old",
      r == "FRESH", r)
r = sessold(SESSOLD)
check("but one whose server runs an image the desktop's own is not, is",
      r == "STALE", r)
r = sessold(SESSOLD, held=False)
check("and a desktop that is not held has no session to be old",
      r == "FRESH", r)
# And what it says when the session is old, which is the whole of this
# ticket: the note used to ask for the session to be thrown away, and since
# 0.99.159 the server can take it onto the new hibr itself (Gitea #198). The
# check reads the sentence rather than the state. Three stubs are what the
# note's path needs here -- dt_tr's own untranslated branch, which is a
# printf; the note queue; and the frame request -- and dt_sessionold is the
# real one, true because the parent is an image the desktop's own is not.
open(os.path.join(SESSD, "note.hibr"), "w").write(
    ". %s\n"
    "declare -g DT_MENUIN=\n"
    "fn dt_want(int ms) { return 0; }\n"
    "fn dt_tr(key, ...rest) {\n"
    "\tlocal t=$key\n"
    "\t[ \"${#rest[@]}\" -gt 0 ] && printf -v t \"$key\" \"${rest[@]}\"\n"
    "\tret \"$t\"\n"
    "}\n"
    "dt_noteq() { echo \"$2\"; }\n"
    "DT_UPDT=0\n"
    "dt_updcheck\n"
    % tree("programs/desktop/wm/restart.hibr"))
open(os.path.join(SESSD, "outern.hibr"), "w").write(
    'title -s "hold:t" "hold t"\n"%s" %s\n'
    % (screen.HIBR, os.path.join(SESSD, "note.hibr")))
r = subprocess.run([SESSOLD, os.path.join(SESSD, "outern.hibr")],
                   capture_output=True, text=True,
                   env=dict(os.environ, DT_ROWS="1", HIBR_HOLD="t")).stdout.strip()
check("a stale session is told the command that takes it onto the new hibr",
      "hold upgrade t" in r, r)
check("and why a restart will not do it, without asking for the session to go",
      "Restart Desktop cannot" in r and "quit and start" not in r, r)

# Restart Desktop takes the session's own server with it since 0.99.166
# (Gitea #198): the desktop re-execs *inside* that server, so without this
# the three modules every display is rendered through stay as old as the
# session however many times the desktop restarts. What is checked is the
# gates, because each is a case where upgrading would be wrong -- and stubs
# stand in for the session, so nothing here touches a real one.
UPSTUB = (
    ". %s\n"
    "declare -g DT_HOLDPROG= DT_HOLDHOPS=\n"
    "dt_rslog() { return 0; }\n"
    "need() { return 0; }\n"
    "hold() {\n"
    "\tcase $1 in\n"
    "\tlist) ret \"t detached $DT_HOLDPROG 0x0\" ;;\n"
    "\tupgrade) echo \"UPGRADE $2\" ;;\n"
    "\tesac\n"
    "\treturn 0\n"
    "}\n"
    "fn dt_upmods(maps) { return 0; }\n"
    "dt_holdsrv() { DT_HOLDPROG=$$; DT_HOLDHOPS=${HOPS:-1}; ret 1; }\n"
    % tree("programs/desktop/wm/restart.hibr"))


def upsess(stale, hops=1):
    """dt_upsession with its first gate forced either way."""
    f = os.path.join(SESSD, "ups%d%d.hibr" % (stale, hops))
    open(f, "w").write(UPSTUB
                       + "dt_sessionold() { return %d; }\n" % (0 if stale else 1)
                       + 'dt_upsession\necho "rc=$?"\n')
    return subprocess.run([screen.HIBR, f], capture_output=True, text=True,
                          env=dict(os.environ, HIBR_HOLD="/tmp/nowhere/t",
                                   HOPS=str(hops),
                                   DT_ROWS="1")).stdout.strip()


r = upsess(True)
check("a restart takes a stale session's own server onto the new hibr",
      "UPGRADE t" in r, r)
r = upsess(False)
check("and a restart with nothing stale leaves the session alone",
      "UPGRADE" not in r and "rc=1" in r, r)
# A desktop opened from a terminal window inside another session inherits
# that session's HIBR_HOLD, and its program and name both still agree --
# how far down this process sits is the only thing that tells the two
# apart, so it is the gate that keeps a restart from upgrading somebody
# else's session.
r = upsess(True, hops=3)
check("and a desktop inside somebody else's session upgrades nothing",
      "UPGRADE" not in r and "rc=1" in r, r)

# The one failure there is no way back from: the exec has happened by the
# time a module cannot be loaded, so the paths are read while they can
# still be refused. A real maps file is a dozen lines per mapping, so what
# the test hands it is the shape, not a copy.
MD = os.path.join(SESSD, "mods")
os.makedirs(MD, exist_ok=True)
for m in ("pty.so", "term.so", "hold.so"):
    open(os.path.join(MD, m), "w").write("x")


def upmods(text):
    f = os.path.join(SESSD, "maps")
    open(f, "w").write(text)
    g = os.path.join(SESSD, "upm.hibr")
    open(g, "w").write(". %s\ndt_upmods %s\necho \"rc=$?\"\n"
                       % (tree("programs/desktop/wm/restart.hibr"), f))
    return subprocess.run([screen.HIBR, g], capture_output=True,
                          text=True).stdout.strip()


MAPS = "".join("7f0000000000-7f0000001000 r-xp 00000000 fc:47 11   %s/%s\n"
               % (MD, m) for m in ("pty.so", "term.so", "hold.so"))
r = upmods(MAPS + "7f0000002000-7f0000003000 r-xp 00000000 fc:47 12   %s/term.so (deleted)\n" % MD)
check("a module replaced under a running session is still loadable",
      r == "rc=0", r)
r = upmods(MAPS.replace("%s/term.so" % MD, "%s/gone/term.so" % MD))
check("and one that is no longer on disk at all refuses the upgrade",
      r == "rc=1", r)

shutil.rmtree(SESSD, ignore_errors=True)



# The mouse mode is the window manager's, not whoever touched it last
# (Gitea #197). A component -- a dialog, an app, a saver run in this
# process -- cannot know what the mode should be when it is done, only what
# it was when it started, and one that is killed or simply forgets never
# puts anything back at all. So the desktop keeps its own answer and puts
# it back once a frame, which is the only version that survives a component
# that never reaches a restore line.
MOUT = scratch("desktop-mouse.txt")
try:
    os.unlink(MOUT)
except OSError:
    pass
# The component is the desktop's own -- a ticker of the session's, in the
# desktop's process, which is the only process whose display the mode is:
# an app drawing in its own process (ADR 0050) has no hand on it at all.
MOUSETICK = (
    'MT_N=0\n'
    'mt_tick() {\n'
    '\tlocal m\n'
    '\tMT_N=$((MT_N + 1))\n'
    # The second pass clears it behind the window manager's back, which is
    # exactly what a component that forgets does.
    '\t[ "$MT_N" = 2 ] && console mouse off\n'
    '\tm := console mouse\n'
    '\tprintf "%%s %%s\\n" "$MT_N" "$m" >> "%s"\n'
    '\t[ "$MT_N" -ge 8 ] || dt_want 40\n'
    '\treturn 0\n'
    '}\n'
    'dt_ticker mt_tick\n' % MOUT)
# Two inert keys after it, because the frame drawn inside the quit path does
# not go round the loop -- asserting on that one tests the quit, not the
# backstop, which is what the first version of this check did.
sc, _ = run(MOUSETICK, feed=[b"z", b"z"], wait=1.6)
rows = [l.split() for l in open(MOUT).read().splitlines()] if os.path.exists(MOUT) else []
seen = [b for a, b in rows if len(a)]
check("the desktop asks for drag reporting, and says so from its first frame",
      seen[:1] == ["drag"], rows)
check("a component that clears the mode has the desktop's own put back",
      "off" in seen and seen[seen.index("off") + 1:seen.index("off") + 2] == ["drag"],
      rows)

# What the desktop makes of a terminal that *names* a picture protocol and
# measures no cell. `console gfx` answers the protocol from the terminal
# whether or not a size is to be had, so it says `kitty 0 0` -- and
# dt_imgpix read the first word alone and called that "yes, pixels", where
# `img draw`'s own gate is `cw > 1 && chh > 1`. The two disagreed exactly
# there, and four things read the desktop's answer: the wallpaper, the
# Pictures pane, the Browser and the YouTube player, the last two choosing
# `pixels` from it (Gitea #211). The answer rides in a window's title
# because that is the one place a session can put a value where a check
# can read it without drawing anything of its own.
# And it has to be driven as a *sequence*, because the wrong answer is not
# reachable from a standing start: cn_gfx says `none 0 0` for a terminal
# that never gave a cell size, and keeps the protocol's name once it has
# seen one -- so `kitty 0 0` is what a terminal that **had** a cell size
# and lost it looks like, which is what a reattach from another machine
# does. The answer is drawn every frame rather than put in the title, so
# the frame after the resize carries the new one.
GFXAPP = ('fn gq_draw(int id, int h, int w, int row, int col) {\n'
          '\tlocal g p\n'
          '\tg := dt_imggfx\n'
          '\tif dt_imgpix; then p=yes; else p=no; fi\n'
          '\tconsole put -p "w$id" 1 1 "gfx $g pix=$p       "\n'
          '\tdt_want 200\n'
          '\treturn 0\n}\n')
gpath = "/tmp/hibr-desktop-gfx-%d.hibr" % os.getpid()
open(gpath, "w").write(fixture("%s. %s\n%s\ndt_open\ndt_new GFX 6 60 4 4 gq\n"
                       "dt_run\ndt_close\n" % (load(MOD), WM, GFXAPP)))
gt = Term(gpath, env={"DT_TICK": "60", "HIBR_GFX": "kitty"}, rows=ROWS,
          cols=COLS, settle=0.6, cellw=8, cellh=16)
gt.collect(0.6)
check("a terminal that measures a cell can place pixels",
      gt.screen().find("gfx kitty 8 16 pix=yes") is not None, gt.screen())
gt.resize(ROWS, COLS, 0, 0)
gt.collect(1.0)
check("and one that stops measuring one cannot, though it still names the "
      "protocol", gt.screen().find("gfx kitty 0 0 pix=no") is not None,
      gt.screen())
gt.quit(b"qy", 1.2)
os.unlink(gpath)
try:
    os.unlink(MOUT)
except OSError:
    pass

# Launching an app that is not installed. Since 0.99.194 the package
# ships none, so this is the ordinary state of a fresh desktop -- and the
# window manager names ten apps by `dt_launch`, four of them fetched:
# `term` at nine call sites, `files` at seven. Every one ignored the
# status, so a Home icon double-clicked, a New Terminal on the
# wallpaper's menu and a file opened from anywhere each did **nothing**:
# no window, no message, nothing in the log (Gitea #233).
#
# Driven through the one callback the window manager already hands keys
# to, rather than through an icon, because what is under test is
# `dt_launch`'s own contract and not where somebody clicked.
MISSING = ('declare -gA MC\n'
           'ms_open() { MC[$1]=0; return 0; }\n'
           'ms_draw() { console put -p "w$1" 2 3 "x"; return 0; }\n'
           'ms_key()  { case $2 in L) dt_launch files; return 0 ;; esac\n'
           '            return 1; }\n'
           'dt_new "Probe" 7 30 4 8 ms\n')
# Driven with a Term of its own rather than through run(), which ends
# in `t.quit(b"qy", wait)` and screenshots *after* -- and `q` opens
# Quit's own confirm box, which draws over the note. The first two
# attempts at this check read that as the note having expired and
# pinned DT_NOTEMS, which changed nothing: the screen was right all
# along and the screenshot was of a later frame. This file's own trap
# about a last screen being whatever was drawn before the quitting key,
# with the box on top instead of under.
mpath = "/tmp/hibr-missing-%d.hibr" % os.getpid()
open(mpath, "w").write(fixture("%s. %s\n%s\ndt_open\n%s\ndt_run\ndt_close\n"
                       % (load(MOD), WM, "", MISSING)))
mt = Term(mpath, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.5)
mt.keys([b"L"])
sc = mt.screen()
mt.quit(b"qy", 1.2)
os.unlink(mpath)
check("launching an app that is not installed says which one and where "
      "to find it, rather than doing nothing at all",
      sc.find("files is not installed") is not None
      and sc.find("Catalogue") is not None, sc)

# The hibr menu's letters (Gitea #341): the applications are given every
# letter the menu's own items have not taken, read from those items rather
# than from a list kept beside them. Five apps here want the fixed items'
# own letters -- s, l, r, q, a -- and one more wants d, which Detach keeps
# even dimmed, as this unheld desktop has it. And the fixture adds a fixed
# item of its own, Power Off on p, beside an app called Pinball: that is the
# case a list kept by hand got wrong, two rows on one letter, since nobody
# had added the new item's letter to it.
mark = scratch("desktop-hkeys.mark")
path = scratch("desktop-hkeys.hibr")
open(path, "w").write(
    fixture("%s. %s\n" % (load(MOD), WM)
    + "".join('dt_app %s "%s" 8 30\n' % (a.split(":")[0], a.split(":")[1])
              for a in "squash:Squash lockpick:Lockpick rally:Rally "
                       "quoits:Quoits abacus:Abacus darts:Darts "
                       "pinball:Pinball".split())
    + "f=$(declare -f dt_hibrtail)\neval \"${f%\\}} dt_item 'Power Off' p :; }\"\n"
    + "dt_open\ndt_menus\nk=\nl=\ni=0\n"
      "while [ $i -lt ${MB[0][\"n\"]} ]; do k+=\"${MI[0][$i][\"key\"]}\"; "
      "l+=\"${MI[0][$i][\"label\"]}=${MI[0][$i][\"key\"]};\"; i=$((i + 1)); done\n"
      "printf '%%s\\n%%s\\n' \"$k\" \"$l\" > %s\ndt_close\n" % mark))
t = Term(path, rows=ROWS, cols=COLS, settle=1.0)
t.close()
os.unlink(path)
try:
    keys, rows = open(mark).read().split("\n")[:2]
    os.unlink(mark)
except (OSError, ValueError):
    keys, rows = "", ""
fixed = dict(x.split("=") for x in rows.split(";") if "=" in x)
check("no two rows of the hibr menu answer to the same letter, the fixed ones "
      "keeping theirs",
      len(keys) >= 12 and len(set(keys)) == len(keys) and
      fixed.get("Screen Saver") == "s" and fixed.get("Quit") == "q" and
      fixed.get("Detach") == "d" and fixed.get("Power Off") == "p", (keys, rows))
check("and an app whose name begins with one of them is given another",
      all(fixed.get(n) and fixed.get(n) != n[0].lower()
          for n in ("Squash", "Lockpick", "Rally", "Quoits", "Abacus", "Darts",
                    "Pinball")),
      rows)

# The bar's order (Gitea #341, Menu Bar Items since #396): the items on the
# bar's right, read across it, by
# the names their owners gave them. Empty is the order they registered in;
# a set order puts the named first and the rest after, and a name with no
# item changes nothing.
def bar_order(order):
    path = scratch("desktop-barorder.hibr")
    open(path, "w").write(
        fixture("%s. %s\ndt_open\n%sDT_BARORDER='%s'\ndt_run\ndt_close\n"
        % (load(MOD), WM, regfile("dt_baritem aa AAA :\ndt_baritem bb BBB :\n"
                                  "dt_baritem cc CCC :\n"), order)))
    t = Term(path, rows=ROWS, cols=COLS, settle=1.0)
    sc = t.screen()
    t.quit(b"qy", 0.6)
    os.unlink(path)
    r = sc.row(0)
    return [n for _, n in sorted((r.find(n), n) for n in ("AAA", "BBB", "CCC")
                                 if r.find(n) >= 0)]
check("the bar's items keep the order they registered in, unset",
      bar_order("") == ["CCC", "BBB", "AAA"], bar_order(""))
check("and the order puts the named first, the rest after, skipping a name "
      "that is not there",
      bar_order("cc nosuch aa") == ["CCC", "AAA", "BBB"], bar_order("cc nosuch aa"))


# Menu Bar Items (Gitea #396): the order may name the clock, the
# notification icon and the workspace numbers too, which then leave their
# pinned places for the ones it gives them; the application menu keeps its
# corner whatever it says; an item it does not name goes after the last
# ordinary one it does; and DT_BARHIDE takes an item off.
def bar_items(order, hide=""):
    path = scratch("desktop-baritems.hibr")
    open(path, "w").write(
        fixture("%s. %s\ndt_open\nDT_WSN=3\n%sDT_BARORDER='%s'\nDT_BARHIDE='%s'\n"
        "dt_run\ndt_close\n" % (load(MOD), WM, regfile("dt_baritem aa AAA :\ndt_baritem bb BBB :\n"
                                                         "dt_baritem cc CCC :\n"), order, hide)))
    # Wider than the suite's own screen: seven items and the menus' titles
    # do not all fit in 80 columns, and one that would reach the titles
    # gives way, which is the bar working rather than the order.
    t = Term(path, rows=ROWS, cols=110, settle=1.0,
             env={"DT_BARTIME": "12:34"})
    sc = t.screen()
    t.quit(b"qy", 0.6)
    os.unlink(path)
    r = sc.row(0)
    found = [(r.find(n), n) for n in ("AAA", "BBB", "CCC", "12:34",
                                      "⚑", "1 2 3", "Desktop")]
    return [n for c, n in sorted(found) if c >= 0]


bi = bar_items("")
check("with no order the clock and the icon keep their pins, the "
      "workspaces beyond every item",
      bi == ["1 2 3", "CCC", "BBB", "AAA", "⚑", "12:34", "Desktop"], bi)
bi = bar_items("12 clock aa bb ws bell app cc")
check("an order naming the clock, the workspaces and the icon puts them "
      "where it says, and the application menu keeps its corner",
      bi == ["12:34", "AAA", "BBB", "1 2 3", "⚑", "CCC", "Desktop"], bi)
bi = bar_items("clock aa ws bell")
check("an item the order does not name goes after the last ordinary one "
      "it does",
      bi == ["12:34", "AAA", "CCC", "BBB", "1 2 3", "⚑", "Desktop"], bi)
bi = bar_items("", "bb bell")
check("and DT_BARHIDE takes an item off the bar, the icon as well",
      bi == ["1 2 3", "CCC", "AAA", "12:34", "Desktop"], bi)

# Hovering (Gitea #370). The pointer moving with no button held is a
# motion report with button 3, which the console names `drag none`.
def hov(row, col):
    return b"\x1b[<35;%d;%dM" % (col + 1, row + 1)


# Auto is on where the display reports pixels by itself, and off where it
# reports cells only; On turns it on anyway.
_, raw = run(ONE, [1.5], cell=(8, 16), caps=["mpix"])
check("hovering is on where the terminal reports pixels by itself",
      b"\x1b[?1003h" in raw, raw[-200:])
_, raw = run(ONE, [1.5], caps=[])
check("and off where it reports cells only", b"\x1b[?1003h" not in raw,
      raw[-200:])
_, raw = run(ONE, [1.5], caps=[], env={"DT_HOVER": "on"})
check("Control Panel > Mouse > Hover On turns it on there too",
      b"\x1b[?1003h" in raw, raw[-200:])

# An open menu follows the pointer, so enter takes the row hovered; moving
# onto another title on the bar opens that menu instead.
HVM = ('hvm_menus() { dt_menu "File"; dt_editmenu; dt_menu "Pick"; '
       'dt_item "First" f hvm_set one; dt_item "Second" s hvm_set two; }\n'
       'hvm_set() { HVM=$1; }\n'
       'hvm_draw() { console put -p "w$1" 2 3 "got ${HVM:-none}"; }\n'
       'dt_app hvm "Hover" 8 30\n'
       'dt_new "Hover" 8 30 6 10 hvm')
sc0, _ = run(HVM)
pc = sc0.row(0).find("Pick")
fc = sc0.row(0).find("File")
sc0, _ = run(HVM, [press(0, pc), release(0, pc), 0.3])
sr, scol = sc0.find("Second") or (3, pc + 2)
sc, _ = run(HVM, [press(0, pc), release(0, pc), 0.3, hov(sr, scol), 0.3,
                  b"\r"], env={"DT_HOVER": "on"})
check("an open menu's highlight follows the pointer, and enter takes it",
      sc.find("got two") is not None, sc)
sc, _ = run(HVM, [press(0, pc), release(0, pc), 0.3, b"\r"],
            env={"DT_HOVER": "on"})
check("and without a hover enter takes the first row, as before",
      sc.find("got one") is not None, sc)
sc, _ = run(HVM, [press(0, fc), release(0, fc), 0.3, hov(0, pc), 0.4],
            env={"DT_HOVER": "on"})
check("moving onto another title with a menu open opens that one",
      sc.find("Second") is not None, sc)

# A window whose app has _hover is told where the pointer is, in the
# coordinates it draws in, and -1 -1 when it leaves.
HVH = ('hvh_hover() { HVH="$2 $3"; }\n'
       'hvh_draw() { console put -p "w$1" 2 3 "at ${HVH:-none}"; }\n'
       'dt_app hvh "Hovered" 8 30\n'
       'dt_new "Hovered" 8 30 6 10 hvh')
sc, _ = run(HVH, [0.5, hov(9, 16), 0.3], env={"DT_HOVER": "on"})
check("an app with _hover is told the cell under the pointer",
      sc.find("at 3 6") is not None, sc)
sc, _ = run(HVH, [0.5, hov(9, 16), 0.3, hov(20, 60), 0.3],
            env={"DT_HOVER": "on"})
check("and told -1 -1 when the pointer leaves its window",
      sc.find("at -1 -1") is not None, sc)


# A hover that changes nothing under the pointer draws no frame: the
# pointer crossing the empty desktop is many reports and no frames.
#
# Counted as the frames drawn on a pass that read input, not as every frame
# in the window: anything that wakes the desktop on its own -- the icons'
# rescan, the bar's clock, a job's poll -- draws a frame there too, which
# read 4 where 2 were wanted in three gates and never alone (Gitea #403).
# The idle marker says both how much input had been read and how many
# frames drawn, so a frame on a pass that read nothing is a timer's. What
# this cannot see is a hover asking for a second frame of its own, a pass
# later; the checks of what a hover draws are below, on the screen.
# The frames on passes that read input, and, for a failure to show, the
# rest and the markers themselves.
def inframes(t, since):
    pc = pf = None
    n = other = 0
    seen = []
    for m in screen.IDLE.finditer(t.out):
        c, f = int(m.group(1)), int(m.group(2) or 0)
        if m.start() >= since and pf is not None and f > pf:
            if c > pc:
                n += f - pf
            else:
                other += f - pf
        if m.start() >= since:
            seen.append((c, f))
        pc, pf = c, f
    return n, (n, "frames on no input", other, "read, frames", seen)


def hvframes(feed):
    path = scratch("hover-frames.hibr")
    open(path, "w").write(fixture("%s. %s\n\ndt_open\n%s\ndt_run\ndt_close\n"
                          % (load(MOD), WM, ONE)))
    t = Term(path, env={"DT_TICK": "60", "DT_HOVER": "on"}, rows=ROWS,
             cols=COLS, settle=0.8)
    t.keys([0.5, hov(19, 40), 0.3])
    since = len(t.out)
    t.keys(feed)
    t.collect(0.5)
    got = inframes(t, since)
    t.quit(b"qy", 1.0)
    os.unlink(path)
    return got


n, why = hvframes([hov(18, 50 + i) for i in range(12)])
check("twelve hover reports across the empty desktop draw no frame", n == 0, why)
n, why = hvframes([hov(18, 50), hov(7, 15), hov(18, 50)])
check("while moving onto a window and off again draws a frame each time",
      n == 2, why)

# What a click would land on lights under the pointer (Gitea #370): any
# region an app registers with dt_wreg, through dt_hotpen in its own row
# loop, and every button, check, dropdown and slider by itself. A row is
# the well colour, a button filled with the hot colour -- Midnight's accent
# made brighter -- whether or not it has the focus, while a focused one away
# from the pointer keeps the accent, so the pointer always shows (Gitea
# #384). The window here says it is clean, so only the lighting can be what
# redraws it.
WELL = "#2d3748"
HVR = ('hvr_draw() { local i; dt_wclear "$1"\n'
       '  for i in 1 2 3; do dt_hotpen "$1" "row$i" "$DT_INK" "$DT_FACE"\n'
       '    console put -p "w$1" "$i" 2 "row $i      "; dt_wreg "$1" "$i" 2 10 "row$i"; done\n'
       '  dt_button "$1" 5 2 OK 0 ok; dt_button "$1" 5 12 Yes 1 yes; }\n'
       'hvr_dirty() { return 1; }\n'
       'dt_app hvr "Rows" 9 30\n'
       'dt_new "Rows" 9 30 6 10 hvr')
sc0, _ = run(HVR, [0.5], env={"DT_HOVER": "on"})
sc, _ = run(HVR, [0.5, hov(8, 14), 0.4], env={"DT_HOVER": "on"})
check("a row an app registers lights in the well colour under the pointer",
      sc.style(8, 14).get("bg") == WELL and sc.style(7, 14).get("bg") != WELL
      and sc0.style(8, 14).get("bg") != WELL, sc)
check("and a window that says it is clean is drawn again for it",
      sc.find("row 2") is not None and sc.style(8, 13).get("bg") == WELL, sc)
sc2, _ = run(HVR, [0.5, hov(8, 14), 0.4, hov(20, 60), 0.4],
             env={"DT_HOVER": "on"})
check("and goes back when the pointer leaves",
      sc2.style(8, 14).get("bg") != WELL, sc2)
bt = sc0.find(" OK ")
sc3, _ = run(HVR, [0.5, hov(bt[0], bt[1] + 1), 0.4], env={"DT_HOVER": "on"}) \
    if bt else (sc0, None)
yb = sc0.find(" Yes ")
HOT = "#99cdf3"
check("a button under the pointer is filled with the hot colour, and a "
      "focused one away from it keeps the accent",
      bt is not None and yb is not None and
      sc3.style(bt[0], bt[1] + 1).get("bg") == HOT and
      sc0.style(yb[0], yb[1] + 1).get("bg") == "#63b3ed", sc3)
sc4, _ = run(HVR, [0.5, hov(yb[0], yb[1] + 1), 0.4], env={"DT_HOVER": "on"}) \
    if yb else (sc0, None)
check("and the pointer over the focused one shows too",
      yb is not None and sc4.style(yb[0], yb[1] + 1).get("bg") == HOT, sc4)
sc3, _ = run(HVR, [0.5, hov(bt[0], bt[1] + 1), 0.4],
             env={"DT_HOVER": "on", "DT_HOT": "#ff00ff"}) if bt else (sc0, None)
check("and a scheme that names its own hot colour gets it",
      bt is not None and sc3.style(bt[0], bt[1] + 1).get("bg") == "#ff00ff", sc3)
# The title bar's buttons put close at the window's outer edge (Gitea #384):
# max, min, close on the right, and turned round on the left.
sc, _ = run(ONE)
check("the title bar's buttons read max, min, close on the right",
      "\u2524\u25a1 _ x\u251c" in sc.row(6) or "□ _ x" in sc.row(6), sc.row(6))
sc, _ = run(ONE, env=BTNLEFT)
check("and close, min, max on the left", "x _ □" in sc.row(6), sc.row(6))


def hvrframes(feed):
    """The frames drawn for feed, a list of (report, row): each report is
    sent, and when row is given, waited for until that row of the window is
    lit -- the frame its app's cells arrive in -- before the next is sent.

    On the frames themselves, never on a timed window (Gitea #650): the app
    draws in a process of its own, so its answer to a move comes a pass or
    more after the move was read, and under a full sanitizer gate later
    than the half second this collected for -- one frame of two counted.
    And one move at a time, since two answers the desktop finds waiting
    together are rightly drawn as one frame. Once the last row is lit the
    desktop is let settle, so a frame of its own after the answer -- what
    "one each" refuses -- is still counted."""
    path = scratch("hover-rows.hibr")
    open(path, "w").write(fixture("%s. %s\n\ndt_open\n%s\ndt_run\ndt_close\n"
                          % (load(MOD), WM, HVR)))
    t = Term(path, env={"DT_TICK": "60", "DT_HOVER": "on", "DT_BARTIME": "12:00"},
             rows=ROWS, cols=COLS, settle=0.8)
    lit = lambda r: lambda s: s.style(r, 14).get("bg") == WELL
    t.keys([hov(7, 14)])
    t.until(lit(7), tries=int(100 * SLOW))
    orsettled(t)
    since = len(t.out)
    for k, r in feed:
        t.keys([k])
        if r is not None:
            t.until(lit(r), tries=int(100 * SLOW))
    orsettled(t)
    got = inframes(t, since)
    t.quit(b"qy", 1.0)
    os.unlink(path)
    return got


# The window is an app's, drawn by its own process (ADR 0050): the frame
# that shows a row lit is the one its new cells arrive in, after the input
# was read, so every frame after the moves counts -- on input or not. A
# move that should draw nothing cannot be waited for, so the moves along
# the row are followed by one onto the next, which draws one frame: any
# frame they asked for comes before it, as the app answers in order.
n, why = hvrframes([(hov(7, 15 + i), None) for i in range(6)] + [(hov(8, 14), 8)])
check("moving along one row draws no frame", n + why[2] == 1, why)
n, why = hvrframes([(hov(8, 14), 8), (hov(9, 14), 9)])
check("and moving onto the next row draws one each", n + why[2] == 2, why)

# The Control Strip's module under the pointer has its brackets lit.
sc, _ = run("", [0.5, hov(striprow(), stripcol("Shadow") + 1), 0.4],
            env={"DT_HOVER": "on", "XDG_CONFIG_HOME": tempfile.mkdtemp(
                prefix="hibr-strip-")}, pre=CSSRC)
check("the Control Strip lights the brackets of the module under the pointer",
      sc.style(striprow(), stripcol("Shadow") - 1).get("bg") == WELL and
      sc.style(striprow(), stripcol("Cursor") - 1).get("bg") != WELL, sc)

# --- power (Gitea #365) ------------------------------------------------------
#
# A stand-in for the kernel's power supply folder, one uevent a supply, and
# for logind's own command, which writes down what it was asked and never
# acts: this box has passwordless sudo, and the real one would.
PWD_ = tempfile.mkdtemp(prefix="hibr-power-")


def pwsupply(pct, state, ac=0, design=54000000, power=8000000):
    """Write a battery at pct% (of 50 Wh) and a mains supply."""
    for d in ("BAT0", "AC"):
        os.makedirs(os.path.join(PWD_, "sys", d), exist_ok=True)
    open(os.path.join(PWD_, "sys", "BAT0", "uevent"), "w").write(
        "POWER_SUPPLY_TYPE=Battery\nPOWER_SUPPLY_STATUS=%s\n"
        "POWER_SUPPLY_CAPACITY=%d\nPOWER_SUPPLY_ENERGY_NOW=%d\n"
        "POWER_SUPPLY_ENERGY_FULL=50000000\nPOWER_SUPPLY_ENERGY_FULL_DESIGN=%d\n"
        "POWER_SUPPLY_POWER_NOW=%d\n" % (state, pct, pct * 500000, design, power))
    open(os.path.join(PWD_, "sys", "AC", "uevent"), "w").write(
        "POWER_SUPPLY_TYPE=Mains\nPOWER_SUPPLY_ONLINE=%d\n" % ac)


PWCTL = os.path.join(PWD_, "loginctl")
PWLOG = os.path.join(PWD_, "asked")
# Each stand-in does what the real one does on systemd's Debian: loginctl
# knows show-session and refuses reboot, poweroff and suspend, which are
# elogind's alone -- a stand-in that took them hid exactly that, and every
# Restart on the owner's machine said "logind refused". busctl answers
# logind's Can* methods -- methods, not properties, which the desktop asked
# for with get-property and so never offered Hibernate (0.99.391) -- with
# $PWCAN, no by default, and records any other method it is called with.
open(PWCTL, "w").write(
    '#!/bin/sh\ncase $1 in\nshow-session) printf "Remote=no\\nSeat=seat0\\n" ;;\n'
    '*) echo "Unknown command verb \'$1\'." >&2; exit 1 ;;\nesac\n')
os.chmod(PWCTL, 0o755)
PWBUS = os.path.join(PWD_, "busctl")
open(PWBUS, "w").write('#!/bin/sh\ncase $1 in --*) shift ;; esac\n'
                       'case $1:$5 in\ncall:Can*) echo "s \\"${PWCAN:-no}\\"" ;;\n'
                       'call:*) echo "$5 $6 $7" >> %s ;;\n'
                       '*) echo \'s "no"\' ;;\nesac\n' % PWLOG)
os.chmod(PWBUS, 0o755)
PWENV = {"DT_POWERDIR": os.path.join(PWD_, "sys"), "DT_PWCTL": PWCTL,
         "LD_BUSCTL": PWBUS}
# The battery is the Power entry's, from the catalogue (Gitea #388), so a
# session that wants it loads its watcher; Sleep, Restart and Shut Down are
# the platform's, and the checks of them below run without it.
PWPRE = "dt_regload %s\n" % tree("programs/desktop/menubar/power.hibr")

pwsupply(62, "Discharging")
sc = barrun(PWENV, onbar("62%"), pre=PWPRE)
check("a battery is on the menu bar, its level and its charge",
      "\u2584 62%" in sc.row(0), sc.row(0))
pwsupply(62, "Charging", ac=1)
sc = barrun(PWENV, onbar("62%"), pre=PWPRE)
check("and a mark while it charges", "\u21af\u2584 62%" in sc.row(0), sc.row(0))
# With the blit glyph set -- the one switch for "a Blit font is in use" --
# the battery is one picture a state rather than a bolt beside a battery,
# and Menu Bar > Menu Mark hui is the hibr menu's mark; with any other set
# neither, whatever Blit says about itself (0.99.360).
sc = barrun(dict(PWENV, DT_GLYPHSET="blit", BLIT_VERSION=None), onbar("62%"),
           pre=PWPRE)
check("with the blit glyph set a charging battery is one picture",
      "\U00101302\U00101303 62%" in sc.row(0) and "\uf0e7" not in sc.row(0), sc.row(0))
sc = barrun(dict(PWENV, DT_GLYPHSET="nerd", BLIT_VERSION="0.2.40"), onbar("62%"),
           pre=PWPRE)
check("and with nerd it is the bolt and the battery, whatever Blit says",
      "\uf0e7\uf242 62%" in sc.row(0), sc.row(0))
sc, _ = run("", env={"DT_GLYPHSET": "blit", "BLIT_VERSION": None,
                     "DT_MENUMARK": "hui"})
check("with the blit glyph set Menu Mark hui is the hibr menu's mark",
      sc.row(0).lstrip().startswith("\U00101018\U00101019"), sc.row(0))
sc, _ = run("", env={"DT_GLYPHSET": "blit", "BLIT_VERSION": None,
                     "DT_MENUMARK": "mark"})
check("and Menu Mark mark its monogram",
      sc.row(0).lstrip().startswith("\U001012C5\U001012C6"), sc.row(0))
sc, _ = run("", env={"DT_GLYPHSET": "unicode", "DT_MENUMARK": "hui"})
check("and with another set the mark stays its own",
      sc.row(0).lstrip().startswith("\u270e"), sc.row(0))
# On mains it says so whether or not it charges (Gitea #395), and Level on
# Menu Bar off leaves the glyph without the number, as the speaker's does.
pwsupply(100, "Full", ac=1)
sc = barrun(PWENV, onbar("100%"), pre=PWPRE)
check("a full battery on mains wears the plug", "\u2301\u2588 100%" in sc.row(0),
      sc.row(0))
pwsupply(62, "Discharging")
sc = barrun(dict(PWENV, DT_PWLEVEL="0"), onbar("\u2584"), pre=PWPRE)
check("and with Level on Menu Bar off the glyph is there without its number",
      "\u2584" in sc.row(0) and "62%" not in sc.row(0), sc.row(0))
# Power is not only a battery (the owner, 2026-10-27): with none, the
# computer's own desktop has the power symbol on the bar, for Sleep,
# Restart and Shut Down; a desktop that is not the computer's has nothing
# there it could do, so nothing.
PWNONE = dict(PWENV, DT_POWERDIR=os.path.join(PWD_, "none"), XDG_SESSION_ID=None)
sc, _ = run("", env=PWNONE, pre=PWPRE)
check("a remote desktop with no battery has no power item on the bar",
      "%" not in sc.row(0).replace("Desktop", "") and "\u23fb" not in sc.row(0),
      sc.row(0))
sc = barrun(dict(PWNONE, XDG_SESSION_ID="7"), onbar("\u23fb"), pre=PWPRE)
check("the computer's own desktop with no battery has the power symbol",
      "\u23fb" in sc.row(0) and "%" not in sc.row(0).replace("Desktop", ""),
      sc.row(0))
# The item is put up by the first read of the batteries, a frame or two
# after the desktop starts, so the press waits for it, and lands on it.
sc = barrun(dict(PWNONE, XDG_SESSION_ID="7"), onbar("\u23fb"),
           [atglyph("\u23fb", 0, press), atglyph("\u23fb", 0, release)], pre=PWPRE,
           then=lambda s: s.find("Shut Down") is not None)
check("and its menu is Power: Sleep, Restart and Shut Down, no battery line",
      sc.find("Shut Down") is not None and sc.find("Sleep") is not None and
      sc.find("charged") is None, sc)
# The same power as a Control Strip module, from the catalogue: one glyph,
# and a click opens the same menu.
PWSTRIP = PWPRE + 'CS_MODDIRS+=("%s")\ncs_modules\n' % os.path.dirname(
    tree("programs/desktop/control-strip/power.hibr"))
sc = barrun(dict(PWNONE, XDG_SESSION_ID="7"), "[\u23fb]", pre=PWSTRIP)
check("a Power strip module shows the power symbol", sc.find("[\u23fb]") is not None, sc)
sc = barrun(dict(PWNONE, XDG_SESSION_ID="7"), "[\u23fb]",
           [atglyph("[\u23fb]", 1, press), atglyph("[\u23fb]", 1, release), 0.4],
           pre=PWSTRIP)
check("and a click on it opens the Power menu",
      sc.find("Shut Down") is not None and sc.find("Restart") is not None, sc)
def pwlive(feed, env, want, pre=""):
    """A desktop driven by feed, its screen read once want is on it."""
    path = scratch("desktop-power.hibr")
    open(path, "w").write(fixture("%s. %s\n%s\ndt_open\ndt_run\ndt_close\n"
                          % (load(MOD), WM, pre)))
    t = Term(path, env=dict({"DT_TICK": "60"}, **env), rows=ROWS, cols=COLS,
             settle=0.5)
    t.keys(feed)
    sc = t.until(want, 30)
    t.quit(b"\x1bq", 1.0)
    os.unlink(path)
    return sc


pwsupply(9, "Discharging")
sc = pwlive([0.3], PWENV, "Battery low", PWPRE)
check("a low charge says so in a note, as the desktop starts",
      sc.find("Battery low: 9% left") is not None, sc)

# Special holds Sleep, Restart and Shut Down, through logind -- the
# platform's, so with no Power entry installed at all: acting on a
# desktop that is the computer's own -- Shut Down asking first -- and on
# nothing on one that is not, whose session logind does not know.
PWLOC = dict(PWENV, XDG_SESSION_ID="7")
sc0, _ = run("", env=PWLOC)
spc = sc0.row(0).find("Special")
sc, _ = run("", [press(0, spc), release(0, spc), 0.3], env=PWLOC)
check("Special has Sleep, Restart and Shut Down",
      sc.find("Sleep") is not None and sc.find("Shut Down") is not None, sc)
sr, scl = sc.find("Sleep") or (0, 0)
dr, dcl = sc.find("Shut Down") or (0, 0)
check("and no Hibernate where logind says it cannot",
      sc.find("Hibernate") is None, sc)
sc, _ = run("", [press(0, spc), release(0, spc), 0.3],
            env=dict(PWLOC, PWCAN="yes"))
check("Hibernate where logind says it can, asked as a method",
      sc.find("Hibernate") is not None, sc)


def pwasked(feed, env):
    if os.path.exists(PWLOG):
        os.unlink(PWLOG)
    sc, _ = run("", [press(0, spc), release(0, spc), 0.3] + feed, env=env)
    return sc, open(PWLOG).read().split() if os.path.exists(PWLOG) else []


sc, asked = pwasked([press(sr, scl + 1), release(sr, scl + 1), 0.5], PWLOC)
check("on the computer's own desktop Sleep asks logind to suspend",
      asked == ["Suspend", "b", "false"], asked)
if os.path.exists(PWLOG):
    os.unlink(PWLOG)
sc = pwlive([0.3, press(0, spc), release(0, spc), 0.3, press(dr, dcl + 1),
             release(dr, dcl + 1)], PWLOC, "Shut down the computer?")
asked = open(PWLOG).read().split() if os.path.exists(PWLOG) else []
check("and Shut Down asks first, doing nothing until it is answered",
      sc.find("Shut down the computer?") is not None and asked == [], (asked, sc))
sc, asked = pwasked([press(dr, dcl + 1), release(dr, dcl + 1), 0.5, b"y", 0.5],
                    PWLOC)
check("answered yes, it asks logind to power off",
      asked == ["PowerOff", "b", "false"], asked)
sc, asked = pwasked([press(sr, scl + 1), release(sr, scl + 1), 0.5],
                    dict(PWENV, XDG_SESSION_ID=None))
check("a desktop that is not the computer's own does nothing for Sleep",
      asked == [], asked)

# Hover highlights (Gitea #370): what is under the pointer says so before it
# is pressed -- a window's title-bar button drawn lighter, a menu title and a
# bar item on the well colour -- and stops saying so when the pointer goes.
HVL = ('dt_new "Lit" 8 30 6 10\n'
       + regfile('dt_baritem demo "DEMO"\n'))
sc0, _ = run(HVL, env={"DT_HOVER": "on"})
cr, cc = sc0.find("x\u251c") or (6, 37)
fr, fc = (0, sc0.row(0).find("File") + 1)
dr, dc = (0, sc0.row(0).find("DEMO") + 1)
sc1, _ = run(HVL, [0.5, hov(cr, cc), 0.3], env={"DT_HOVER": "on"})
# Its glyph is lit, in the hot colour, and its cell's background is left
# as it was: a filled cell read as a block (Gitea #384).
check("a window's button under the pointer has its glyph lit, not its cell",
      sc1.p[cr][cc] != sc0.p[cr][cc] and sc1.at(cr, cc) == sc0.at(cr, cc) and
      sc1.style(cr, cc).get("bg") == sc0.style(cr, cc).get("bg") and
      sc1.style(cr, cc).get("fg") == "#99cdf3",
      (sc0.style(cr, cc), sc1.style(cr, cc)))
sc2, _ = run(HVL, [0.5, hov(cr, cc), 0.3, hov(15, 50), 0.3],
             env={"DT_HOVER": "on"})
check("and goes back when the pointer leaves it", sc2.p[cr][cc] == sc0.p[cr][cc],
      (sc0.p[cr][cc], sc2.p[cr][cc]))
sc3, _ = run(HVL, [0.5, hov(fr, fc), 0.3], env={"DT_HOVER": "on"})
check("a menu title under the pointer is lit", sc3.p[fr][fc] != sc0.p[fr][fc],
      (sc0.p[fr][fc], sc3.p[fr][fc]))
sc4, _ = run(HVL, [0.5, hov(dr, dc), 0.3], env={"DT_HOVER": "on"})
check("and so is a bar item", sc4.p[dr][dc] != sc0.p[dr][dc],
      (sc0.p[dr][dc], sc4.p[dr][dc]))

# The pointer hidden over a window that asks (Gitea #373). A game drawing a
# cursor of its own asks for none with dt_pointer; the desktop hides the
# terminal's pointer while it is over that window's content, the window has
# focus and hovering is on, and gives it back on the frame, on the bar and
# anywhere else.
PTA = ('pta_open() { dt_pointer "$1" none; }\n'
       'pta_draw() { console put -p "w$1" 2 3 "game"; }\n'
       'dt_new "Game" 8 30 6 10 pta\n')
sc, _ = run(PTA, [1.5, hov(9, 20), 0.4, hov(0, 5), 0.4], caps=["ptr"],
            env={"DT_HOVER": "on"})
check("the pointer is hidden over the content of a window that asks: %r"
      % sc.ptr, sc.ptr[:1] == ["none"])
check("and given back when it leaves for the bar", sc.ptr[1:2] == [""],
      sc.ptr)
sc, _ = run(PTA, [1.5, hov(6, 20), 0.4], caps=["ptr"], env={"DT_HOVER": "on"})
check("but not over the window's frame", "none" not in sc.ptr, sc.ptr)
sc, _ = run(APP, [1.5, hov(9, 20), 0.4], caps=["ptr"], env={"DT_HOVER": "on"})
check("a window that asked nothing keeps the pointer", "none" not in sc.ptr,
      sc.ptr)
sc, _ = run(PTA, [1.5, hov(9, 20), 0.4], caps=["ptr"],
            env={"DT_HOVER": "off"})
check("and with hovering off nothing would say it left, so nothing hides it",
      "none" not in sc.ptr, sc.ptr)
# A window's frame says what a press there does (Gitea #370): a move on the
# title bar, a resize arrow on a corner, and the terminal's own pointer back
# over the content. The window is 8 by 30 at row 6, column 10, so its
# bottom right corner is row 13, column 39.
sc, _ = run(APP, [1.5, hov(6, 20), 0.3, hov(13, 39), 0.3, hov(9, 20), 0.3],
            caps=["ptr"], env={"DT_HOVER": "on"})
check("the pointer is a move over a title bar, a resize arrow on a corner, "
      "and the terminal's own over the content",
      sc.ptr[-3:] == ["move", "nwse-resize", ""], sc.ptr)
sc, _ = run(APP, [1.5, hov(6, 20), 0.3], caps=["ptr"], env={"DT_HOVER": "off"})
check("and with hovering off the frame sets no shape", sc.ptr == [], sc.ptr)

# An I-beam over text (Gitea #394), whether or not its window has focus (the
# owner's choice): over a field a window drew with dt_textdraw, and over the
# whole content of a window that asked for text -- a terminal does. The rest
# of a window with a field keeps the terminal's own pointer.
PTX = ('ptt_open() { dt_pointer "$1" text; }\n'
       'ptt_draw() { :; }\n'
       'ptf_draw() { dt_textdraw "$1" 2 3 10 "hello" 0 0; }\n'
       'dt_new "Term" 6 20 16 50 ptt\n'
       'dt_new "Field" 8 30 6 10 ptf\n')
sc, _ = run(PTX, [1.5, hov(8, 14), 0.3, hov(10, 30), 0.3, hov(18, 55), 0.3],
            caps=["ptr"], env={"DT_HOVER": "on"})
check("the pointer is an I-beam over a field, the window's own beside it, "
      "and an I-beam over a terminal that does not have focus",
      sc.ptr[:3] == ["text", "", "text"], sc.ptr)

# A window playing video lifts the hold on frames woken by output to
# Frames For Video while it is on show (Gitea #397), and only then: hidden,
# or with the setting at 0, frames are held DT_TERMMS apart as before.
livef = scratch("live-hold.txt")
run('dt_new "Vid" 8 30 6 10\n'
    'h := dt_holdms; a=$h\n'
    'dt_live 1 on\nh := dt_holdms; b=$h\n'
    'DT[1]["hidden"]=1\nh := dt_holdms; c=$h\nDT[1]["hidden"]=\n'
    'DT_LIVEMS=0\nh := dt_holdms; d=$h\nDT_LIVEMS=33\n'
    'dt_live 1\nh := dt_holdms; e=$h\n'
    'printf "%s %s %s %s %s\\n" "$a" "$b" "$c" "$d" "$e" > ' + livef + '\n')
got = open(livef).read().split() if os.path.exists(livef) else None
if os.path.exists(livef):
    os.unlink(livef)
check("a playing window on show holds output frames 33 ms apart, and hidden, "
      "set to 0 or stopped it is 70 again", got == ["70", "33", "70", "70", "70"],
      got)

# The answer to a key is not held (Gitea #501): for DT_ANSWERMS after the
# person's input, output from the focused window draws at once, and not
# when the input was long ago, or when the output is another window's. A
# window its app's own process draws reads its descriptors there and says
# nothing here about having something new, so it counts as having it, as
# an app with no _dirty always did (ADR 0050).
ansf = scratch("answer-hold.txt")
run('ans_draw() { :; }\n'
    'dt_new "Ans" 8 30 6 10 ans\ndt_new "Other" 8 30 6 50\n'
    'n := dt_ms\nr=\n'
    'DT_FOCUS=1 DT_INAT=$n\n'
    'dt_answer "$n" && r+=" yes" || r+=" no"\n'
    'DT_INAT=$((n - 1000))\ndt_answer "$n" && r+=" yes" || r+=" no"\n'
    'DT_INAT=$n DT_FOCUS=2\ndt_answer "$n" && r+=" yes" || r+=" no"\n'
    'printf "%s\\n" "$r" > ' + ansf + '\n')
got = open(ansf).read().split() if os.path.exists(ansf) else None
if os.path.exists(ansf):
    os.unlink(ansf)
check("the focused window's answer to a key draws at once; not when the key "
      "was a second ago, or the output is a window with no app",
      got == ["yes", "no", "no"], got)

# And only a key, a press, a release or the wheel is that input: a drag is
# sixty reports a second, and counted, it let every frame a dragged window's
# output woke draw at once -- the drag lagged and hold rendered each frame
# for every display (0.99.486 to 0.99.491).
ansk = scratch("answer-kinds.txt")
run('r=\nfor k in a "mouse press left 5 5" "mouse release left 5 5" "mouse wheelup 5 5" '
    '"mouse drag left 6 7" "mouse alt-drag left 6 7" "mouse drag none 6 7" '
    '"mouse rel none 1 2 rel"; do dt_answerable "$k" && r+=" y" || r+=" n"; done\n'
    'printf "%s\\n" "$r" > ' + ansk + '\n')
got = open(ansk).read().split() if os.path.exists(ansk) else None
if os.path.exists(ansk):
    os.unlink(ansk)
check("a key, a press, a release and the wheel are answered at once; a drag "
      "is not", got == ["y", "y", "y", "y", "n", "n", "n", "n"], got)


# The Control Strip is off unless chosen (Gitea #393): with its modules
# there and Show Control Strip off, there is no strip; a desktop whose
# settings predate the change had one and keeps it, and is told where the
# modules went; and the workspace switcher module goes where it is clicked.
d = tempfile.mkdtemp(prefix="hibr-csoff-")
sc, _ = run("", env={"XDG_CONFIG_HOME": d, "CS_SHOW": ""}, pre=CSSRC)
check("the Control Strip is off by default, its modules loaded or not",
      sc.find("\u25b8") is None and sc.find("Cursor") is None, sc)
shutil.rmtree(d, True)
def wsonstrip(sc):
    """Where the strip's own workspace numbers are: below the bar, which
    shows them too."""
    for r in range(1, sc.rows):
        c = sc.row(r).find("1 2 3 4")
        if c >= 0:
            return r, c
    return None


# The switcher runs in a process of its own (ADR 0050), so its new width is on
# the strip a frame before its last number is: each step waits for what it reads.
path = scratch("desktop-wsstrip.hibr")
open(path, "w").write("%s. %s\n%s\ndt_open\nDT_WSN=4\ndt_run\ndt_close\n" % (load(MOD), WM, fixture(CSWS)))
t = Term(path, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.5)
sc = t.until(wsonstrip, 60)
w = wsonstrip(sc)
check("the workspace switcher on the strip shows the numbers", w is not None, sc)
lit = None
if w:
    t.keys([press(w[0], w[1] + 4), release(w[0], w[1] + 4)])
    sc = t.until(lambda x: x.style(w[0], w[1] + 4).get("bold") is True, 60)
    lit = sc.style(w[0], w[1] + 4).get("bold")
t.quit(b"qy", 1.2)
os.unlink(path)
check("and a click on one goes to that workspace, which it lights", lit is True,
      (w, sc.row(w[0]) if w else sc))

# A note's frame (Gitea #398): the windows' own by default, so a curved
# window frame gives curved notes, or one of its own; solid is a ring of
# cells in the note's colour. Read once the note is up, before the quitting
# key puts it away.
def notelive(env):
    path = scratch("desktop-noteframe.hibr")
    open(path, "w").write(fixture("%s. %s\ndt_open\ndt_note \"framed\"\ndt_run\ndt_close\n"
                          % (load(MOD), WM)))
    t = Term(path, env=dict({"DT_TICK": "60", "DT_NOTEMS": "20000"}, **env),
             rows=ROWS, cols=COLS, settle=0.5)
    sc = t.until("framed", 20)
    t.quit(b"\x1bq", 1.0)
    os.unlink(path)
    return sc


sc = notelive({"DT_FRAME": "rounded"})
check("a note wears the windows' frame unless told otherwise",
      sc.find("\u256d") is not None, sc)
sc = notelive({"DT_FRAME": "rounded", "DT_NOTEFRAME": "double"})
check("and one of its own when one is chosen", sc.find("\u2554") is not None
      and sc.find("\u256d") is None, sc)
sc = notelive({"DT_NOTEFRAME": "solidrev"})
nr = sc.find("framed")
check("and solid reversed is a ring of cells in the note's colour round its face",
      nr is not None and sc.style(nr[0] - 1, nr[1]).get("bg") is not None
      and sc.style(nr[0] - 1, nr[1]).get("bg") != sc.style(nr[0], nr[1]).get("bg")
      and sc.find("\u250c") is None, sc)
sc = notelive({"DT_NOTEFRAME": "solid"})
nr = sc.find("framed")
check("and solid is the whole note in that colour, the text on it too",
      nr is not None and sc.style(nr[0] - 1, nr[1]).get("bg") is not None
      and sc.style(nr[0] - 1, nr[1]).get("bg") == sc.style(nr[0], nr[1]).get("bg")
      and sc.find("\u250c") is None, sc)
sc = notelive({"DT_FRAME": "solid"})
nr = sc.find("framed")
check("and a solid window frame gives notes the ring the windows wear",
      nr is not None and sc.style(nr[0] - 1, nr[1]).get("bg") is not None
      and sc.style(nr[0] - 1, nr[1]).get("bg") != sc.style(nr[0], nr[1]).get("bg"), sc)

# The pointer lock (Gitea #379): a window asks with dt_pointerlock, and while
# the display holds the pointer every report is movement, handed to that
# window's _mouse with `rel` where the modifiers go; Release Pointer, a menu
# and the display giving it back each end it, and the window hears `unlock`.
# A report after the lock has ended is dropped, and the console says so
# in the log while it tells the terminal again to let go.
expect(r"a held pointer's report with nothing held")
LOCKAPP = ('declare -gA LK\n'
           'lk_draw() { console put -p "w$1" 2 1 "[${LK[$1]:-}]"; }\n'
           'lk_key() { [ "$2" = L ] || return 1; dt_pointerlock "$1" on; '
           'LK[$1]="lock $?"; return 0; }\n'
           'lk_mouse() { LK[$1]="$2 $3 $4 $5 $6"; return 0; }\n'
           'dt_new "Lock" 8 40 6 10 lk\n')
sc, raw = run(LOCKAPP, [1.0, b"L", 0.4, b"\x1b[<35;5;-3M", 0.4], caps=["lock"])
check("a window that asks holds the pointer, and hears motion as signed deltas",
      b"\x1b[?7701h" in raw and sc.find("[rel none -3 5 rel]") is not None, sc)
sc, raw = run(LOCKAPP, [1.0, b"L", 0.4, b"\x1b[<0;0;0M", 0.3, b"\x1b[<32;-12;7M",
                        0.4], caps=["lock"])
check("a press while held reaches it as a press, and motion with a button as rel",
      sc.find("[rel left 7 -12 rel]") is not None, sc)
sc, raw = run(LOCKAPP, [1.0, b"L", 0.4, b"\x1b[21;5~", 0.4], caps=["lock"])
check("Release Pointer gives it back and tells the window",
      b"\x1b[?7701l" in raw and sc.find("[unlock none 0 0 ]") is not None, sc)
sc, raw = run(LOCKAPP, [1.0, b"L", 0.4, b"\x1b[?7701;2$y", 0.4,
                        b"\x1b[<35;5;-3M", 0.4], caps=["lock"])
check("the display giving it back is the end of it: the window hears unlock "
      "and the next report is a position again",
      sc.find("[unlock none 0 0 ]") is not None, sc)
sc, raw = run(LOCKAPP, [1.0, b"L", 0.4, b"\x1b[21~", 0.4, b"\x1b", 0.3],
              caps=["lock"])
check("opening a menu gives it back", b"\x1b[?7701l" in raw and
      sc.find("[unlock none 0 0 ]") is not None, sc)
sc, raw = run(LOCKAPP, [1.0, b"L", 0.4], caps=[])
check("a display that cannot hold it is never asked, and the window is told no",
      b"\x1b[?7701h" not in raw and sc.find("[lock 1]") is not None, sc)

# A lock is the person's choice: a window that asks with no key or click
# behind it -- one restored at login, a timer, a job -- is refused. One that
# did kept the pointer through a reboot, and the held pointer's reports were
# typed into a terminal as text.
LOCKSELF = ('declare -gA LK LKW\n'
            'lk_draw() { if [ -z "${LK[$1]:-}" ]; then '
            'if [ -z "${LKW[$1]:-}" ]; then LKW[$1]=1; dt_want 800; '
            'else dt_pointerlock "$1" on; LK[$1]="lock $?"; fi; fi; '
            'console put -p "w$1" 2 1 "[${LK[$1]:-}]"; }\n'
            'dt_new "Lock" 8 40 6 10 lk\n')
sc, raw = run(LOCKSELF, [2.0], caps=["lock"])
check("a window that asks for the pointer with no key or click behind it is refused",
      b"\x1b[?7701h" not in raw and sc.find("[lock 1]") is not None, sc)
# And a held pointer's reports that reach a desktop holding no lock are
# dropped whole: never a key, never text in the focused window.
STRAY = ('declare -gA KY\n'
         'ky_draw() { console put -p "w$1" 2 1 "[${KY[$1]:-}]"; }\n'
         'ky_key() { KY[$1]+="<$2>"; return 0; }\n'
         'dt_new "Keys" 8 40 6 10 ky\n')
sc, raw = run(STRAY, [1.0, b"\x1b[<35;-5;-5M\x1b[<32;-36;0M", 0.3,
                      b"\x1b[<35;-5;-5M", 0.3, b"x", 0.4], caps=["lock"])
check("a held pointer's report reaching a desktop that holds no lock is dropped, "
      "not typed", sc.find("[<x>") is not None, sc)

# Focus Follows Mouse (Gitea #370): with it on, resting over a window gives
# it the keyboard and leaves it where it is in the stack; off, the default,
# the pointer moves nothing. A is under B where they overlap, so a raise
# would show A's text over B's title.
FFM = ('declare -gA FFM\n'
       'ffm_draw() { console put -p "w$1" 2 3 "keys ${FFM[$1]:-}"; }\n'
       'ffm_key() { FFM[$1]+=$2; return 0; }\n'
       'dt_new "AAA" 8 40 4 4 ffm\n'
       'dt_new "BBB" 8 30 6 30 ffm\n')
sc, _ = run(FFM, [1.5, hov(8, 10), 0.3, b"x", 0.3],
            env={"DT_HOVER": "on", "DT_FOCUSHOVER": "1"})
check("with Focus Follows Mouse on, the window under the pointer takes the keys",
      sc.find("keys x") is not None and sc.find("keys x")[1] < 30, sc)
check("and is not raised", "BBB" in sc.row(6), sc)
sc, _ = run(FFM, [1.5, hov(8, 10), 0.3, b"x", 0.3], env={"DT_HOVER": "on"})
check("off, the default, the keys stay where they were",
      sc.find("keys x") is not None and sc.find("keys x")[1] > 30, sc)

# Tooltips (Gitea #370): a title bar's button says what it does once the
# pointer has rested on it, and an app's region says what dt_tip gave it.
# Neither shows before the rest is up, and Tooltips off shows none. Read
# before the quitting key, since any key puts a tooltip away.
def tipscreen(session, feed, env):
    path = scratch("tips.hibr")
    open(path, "w").write(fixture("%s. %s\n\ndt_open\n%s\ndt_run\ndt_close\n"
                          % (load(MOD), WM, session)))
    t = Term(path, env=dict({"DT_TICK": "60", "DT_HOVER": "on"}, **env),
             rows=ROWS, cols=COLS, settle=0.8)
    t.keys(feed)
    t.collect(0.3)
    sc = t.screen()
    t.quit(b"qy", 1.0)
    os.unlink(path)
    return sc


sc0, _ = run(APP, [1.0])
_tb = sc0.row(6).find("x\u2502") if "x\u2502" in sc0.row(6) else sc0.row(6).find("x├")
sc = tipscreen(APP, [1.0, hov(6, _tb), 1.0], {})
check("a title bar's close button says Close when the pointer rests on it",
      _tb > 0 and "Close" in sc.row(7), (_tb, sc))
TIP = ('tip_draw() { dt_wclear "$1"; console put -p "w$1" 2 3 "[go]"\n'
       '  dt_wreg "$1" 2 3 4 go; dt_tip "$1" go "Go somewhere"; }\n'
       'dt_new "Tip" 8 30 6 10 tip\n')
sc = tipscreen(TIP, [1.0, hov(8, 14), 1.0], {})
check("and a region an app gave a tip says it", "Go somewhere" in sc.row(9), sc)
sc = tipscreen(TIP, [1.0, hov(8, 14), 0.1], {})
check("but not before the pointer has rested", "Go somewhere" not in sc.text(),
      sc)
sc = tipscreen(TIP, [1.0, hov(8, 14), 1.0], {"DT_TIPS": "0"})
check("and with Tooltips off, never", "Go somewhere" not in sc.text(), sc)
sc = tipscreen(TIP, [1.0, hov(8, 14), 1.0], {"DT_TIPMS": "2500"})
check("and a longer Tooltip Delay holds it back past a second",
      "Go somewhere" not in sc.text(), sc)

# A window on another display, after the desktop is stopped and started
# again (the owner's report: placed right, and its title bar on the primary,
# so nothing but an alt-drag on its content would move it). The snapshot
# keeps places in hold's union frame, which hold moves as displays rejoin:
# a display to the left of the primary rejoins after it and moves the
# origin, and the window has to come back where it was, drawn where its
# record says, with a title bar that takes a drag.
import signal
SD = tempfile.mkdtemp(prefix="hibr-snapdisp-")
SDE = {"HOME": SD, "TMPDIR": SD, "XDG_CONFIG_HOME": SD + "/config",
       "XDG_STATE_HOME": SD + "/state", "XDG_DATA_HOME": SD + "/data",
       "HIBR_MODPATH": tree("build/mods")}
SDS = os.path.join(SD, "sess.hibr")
_ss = open(SESSION).read()
open(SDS, "w").write(
    _ss.split('d=${0%/*}')[0] + "d=%s\n" % tree("programs/desktop")
    + _ss[_ss.index('. "$d/desktop.hibr"'):_ss.index("dt_open || exit 1")]
    + 'dt_open || exit 1\n[ "${DT_RESTORED:-0}" = 1 ] || '
      'dt_new "Probe" 8 30 4 6\ndt_run\ndt_close\n')


def sdenv(p):
    return dict(SDE, TERM_PROGRAM=p, SSH_CONNECTION=None)


def sdrun(*a):
    e = {k: v for k, v in os.environ.items() if k != "SSH_CONNECTION"}
    return subprocess.run(list(a), env=dict(e, **SDE), capture_output=True,
                          text=True, timeout=20).stdout


def sdctl(*a):
    try:
        return json.loads(sdrun(screen.HIBR, tree("programs/desktop/lib/ctl.hibr"),
                                "--session", "desktop", *a))
    except ValueError:
        return {}


def sdleft():
    """The display named left, to the left of the primary."""
    sdrun(screen.HIBR, "-c", HOLDC + "hold move desktop left 0 -60")


def sdtitle(t):
    sc = t.screen()
    for r in range(sc.rows):
        c = sc.row(r).find("┤ Probe")
        if c >= 0:
            return r, c
    return None


try:
    p1 = Term(SDS, env=sdenv("pa"), cols=80, settle=2.5)
    p2 = Term(SDS, "--join", "--name", "left", env=sdenv("pb"), cols=60,
              settle=2.0)
    sdleft()
    time.sleep(2.0)
    sw = sdctl("windows").get("windows", [])
    if sw:
        sdctl("move", str(sw[0]["id"]), "left")
    time.sleep(1.5)
    p1.collect(0.5)
    p2.collect(0.5)
    spid = sdctl("state").get("pid")
    if spid:
        os.kill(int(spid), signal.SIGTERM)
    time.sleep(2.0)
    p1.close()
    p2.close()
    p1 = Term(SDS, env=sdenv("pa"), cols=80, settle=3.0)
    p2 = Term(SDS, "--join", "--name", "left", env=sdenv("pb"), cols=60,
              settle=2.0)
    sdleft()
    time.sleep(2.5)
    p1.collect(1.0)
    p2.collect(1.0)
    sw = sdctl("windows").get("windows", [])
    st = sdtitle(p2)
    check("a window on a display left of the primary comes back there after a "
          "stop and a start, drawn where its record says",
          sw and st is not None and sw[0]["col"] == st[1] - 2 and
          sw[0]["row"] == st[0], (sw, st))
    p2.keys([press(0, 10), drag(0, 15), drag(0, 20), release(0, 20)])
    time.sleep(1.0)
    sw = sdctl("windows").get("windows", [])
    check("and its title bar takes a drag there",
          sw and sw[0]["col"] == 10, sw)
    # Both displays go and come back, the primary first -- what a sign-in
    # does: --resume lands where the display was, as --join does, or the
    # primary came back at hold's own corner, the other display beside it
    # rather than where it had been, and every window a display's width
    # from where it was left.
    def sdlist():
        return sorted(l for l in sdrun(screen.HIBR, "-c", HOLDC +
                                       "hold clients desktop").split("\n") if l)
    was, wwas = sdlist(), sdctl("windows").get("windows", [])
    p2.send(b"\x1c")
    p2.collect(0.5)
    p2.close()
    p1.send(b"\x1c")
    p1.collect(0.5)
    p1.close()
    time.sleep(1.0)
    p1 = Term(SDS, "--resume", env=sdenv("pa"), cols=80, settle=2.5)
    p2 = Term(SDS, "--join", "--name", "left", env=sdenv("pb"), cols=60,
              settle=2.0)
    time.sleep(2.0)
    now, wnow = sdlist(), sdctl("windows").get("windows", [])
    check("displays that go and come back, the primary first, are where they "
          "were, and so is every window", was == now and len(was) == 2 and
          [(w["row"], w["col"]) for w in wwas] ==
          [(w["row"], w["col"]) for w in wnow], (was, now, wwas, wnow))
    p1.close()
    p2.close()
finally:
    sdrun(screen.HIBR, "-c", HOLDC + "hold kill desktop")
    shutil.rmtree(SD, True)

# The none frame (0.99.316's bar, 0.99.324's none): the title bar is the
# window's only row of frame, square to its ends -- curved rounds its top
# corners with Blit's own cells (blit#140) -- and its content runs to the
# edge -- the app is told one
# row less than the window and its whole width, and its column 1 is the
# window's first. The sides and the bottom are the app's own cells, so a
# press there reaches it rather than starting a resize; the title bar's two
# ends are the grips.
BARAPP = ('dt_app bx "Barred" 8 30\n'
          'BX=none\n'
          'fn bx_draw(int id, int h, int w, int row, int col) {\n'
          '\tconsole put -p "w$id" 1 1 "h=$h w=$w"\n'
          '\tconsole put -p "w$id" 2 1 "$BX"\n'
          '\tconsole put -p "w$id" "$h" "$w" "E"\n}\n'
          'fn bx_click(int id, int r, int c, btn = "") { BX="click $r $c"; }\n'
          'DT_FRAME=none\nDT_TITLEBAR=solid\n'
          'dt_new "Barred" 8 30 6 10 bx\n')
BARBG = "48;2;99;179;237"


def barend(sc, r, c):
    """Whether a cell is the focused bar's own colour, edge to edge."""
    return BARBG in (sc.p[r][c] or "")


sc, _ = run(BARAPP)
check("none's title bar is square, its colour to both ends, and "
      "no other frame is drawn",
      barend(sc, 6, 10) and barend(sc, 6, 39) and not barend(sc, 6, 40) and
      sc.g[6][10] == " " and sc.g[6][39] == " " and
      sc.g[7][10] != "\u2502" and sc.g[13][10] != "\u2514", sc)
check("its app is told one row less and the whole width, its column 1 the edge",
      sc.row(7)[10:18] == "h=7 w=30" and sc.g[13][39] == "E", sc)
sc, _ = run(BARAPP, [press(8, 10), release(8, 10)])
check("a press on the window's first column reaches the app at its column 1",
      sc.find("click 2 1") is not None, sc)
sc, _ = run(BARAPP, [press(10, 39), release(10, 39)])
check("and one on its last column too, rather than starting a resize",
      sc.find("click 4 30") is not None and barend(sc, 6, 39) and
      not barend(sc, 6, 40), sc)
sc, _ = run(BARAPP, [press(6, 39), drag(6, 42), drag(6, 45), release(6, 45)])
check("a drag on the title bar's right end resizes the window",
      barend(sc, 6, 45) and not barend(sc, 6, 46), sc)
sc, _ = run(BARAPP, pre='DT_TITLE="#123456"\nDT_TITLEINK="#fedcba"\n')
check("the focused title bar is the scheme's own title colour where it gives one",
      "48;2;18;52;86" in (sc.p[6][20] or "") and
      "38;2;254;220;186" in (sc.p[6][24] or ""), (sc.p[6][20], sc.p[6][24], sc))


def pbg(sc, r, c):
    """A cell's background as (r, g, b), or None for the terminal's own."""
    m = re.search(r"48;2;(\d+);(\d+);(\d+)", sc.p[r][c] or "")
    return tuple(int(x) for x in m.groups()) if m else None


# A window's face and the menu bar show a picture wallpaper through, each at
# its own percentage: their own colour counts as none while they draw, so
# what lands there is the picture's, scaled -- and at 0 it is the colour.
TRP = dict(WPIX, DT_WALLIMGMODE="follow")
sc, _ = run(BARAPP, env=dict(TRP, DT_WINTRANS="50", DT_BARTRANS="50"),
            pre=IMGMOD, cell=(8, 16))
clear, _ = run(BARAPP, env=TRP, pre=IMGMOD, cell=(8, 16))
check("over a picture a window's face shows it through, and at 0 it does not",
      pbg(clear, 11, 20) == (16, 24, 32) and pbg(sc, 11, 20) not in
      (None, (16, 24, 32)), (pbg(clear, 11, 20), pbg(sc, 11, 20)))
check("and so does the menu bar, at its own percentage",
      pbg(clear, 0, 34) == (27, 58, 92) and pbg(sc, 0, 34) not in
      (None, (27, 58, 92)), (pbg(clear, 0, 34), pbg(sc, 0, 34), clear.row(0)))

# A curved title bar is a solid one with its top corners rounded, by Blit's
# own two cells (blit#140); a glyph set without them draws square ends.
CURVED = BARAPP.replace("DT_TITLEBAR=solid", "DT_TITLEBAR=curved")
sc, _ = run(CURVED, env={"DT_GLYPHSET": "blit"})
check("a curved title bar rounds its top corners with Blit's own cells",
      sc.g[6][10] == "\U00101007" and sc.g[6][39] == "\U00101008", sc)
sc, _ = run(CURVED)
check("and where the glyph set has no such cell its ends are square, as a "
      "solid bar's are", sc.g[6][10] == " " and sc.g[6][39] == " " and
      barend(sc, 6, 10) and barend(sc, 6, 39), sc)
sc, _ = run(CURVED.replace("DT_FRAME=none", "DT_FRAME=single"),
            env={"DT_GLYPHSET": "blit"})
check("and over a bordered frame too: the corners are curved, the sides lined",
      sc.g[6][10] == "\U00101007" and sc.g[6][39] == "\U00101008" and
      sc.g[9][10] != " " and sc.g[13][10] != " ", sc)
# With no border and a line title, the title sits on the window's face: there
# is no line for it to be in, and nothing filled.
sc, _ = run(BARAPP.replace("DT_TITLEBAR=solid", "DT_TITLEBAR=line"))
check("none with a line title bar draws the title on the face, not a filled "
      "bar", "Barred" in sc.row(6) and not barend(sc, 6, 20), sc)
# A solid frame is a ring of whole cells in the frame's colour, its title on
# the top one.
sc, _ = run(BARAPP.replace("DT_FRAME=none\nDT_TITLEBAR=solid", "DT_FRAME=solid"))
check("a solid frame is a ring of whole cells in its colour, the title on top",
      barend(sc, 6, 20) and barend(sc, 9, 10) and barend(sc, 9, 39) and
      barend(sc, 13, 20) and not barend(sc, 9, 20) and "Barred" in sc.row(6),
      sc)


# See-through shows what is beneath (0.99.324), not only the wallpaper: a
# window over another shows that window as a tint of its own face (0.99.450),
# and over the wallpaper -- a glyph one here, with no picture to show -- its
# own face; a menu does the same with the menu bar's own setting. A cell has
# no alpha, so the colour is computed from what was drawn beneath it this
# frame, and the computing must not compound: a menu left open is the same
# colour on every frame. The window under is painted a colour of its own,
# since a face tinted with itself is that face, whatever the sum does.
def tinted(rgb, base, pct):
    return tuple((v * pct + b * (100 - pct) + 50) // 100 for v, b in zip(rgb, base))


PAINT = ('console pen "#c0c0c8" "#406080"; '
         'console fill -p "w$id" 1 1 "$h" "$w" " "; ')
PAINTED = ('fn pnt_draw(int id, int h, int w, int row, int col) { ' + PAINT + '}\n'
           'dt_app pnt Paint 8 30\n')
sc, _ = run(PAINTED + 'dt_new "Under" 8 30 6 10 pnt\ndt_new "Over" 8 30 9 20\n',
            env={"DT_WINTRANS": "50"})
over, open_, under = pbg(sc, 11, 30), pbg(sc, 15, 45), pbg(sc, 8, 15)
check("a see-through window over another shows that window as a tint of its own "
      "face, and over the wallpaper its own face", over is not None and open_ is not None and
      over == tinted(under, open_, 50) and over != open_, (over, open_, under))
# And it goes on showing it on a frame the window under it has nothing new
# for. From 0.99.410 a window under another is left alone when its app says
# nothing changed, and the one over it drawn alone -- which found nothing
# drawn beneath it that frame and showed its own face, so a see-through
# window blinked between the two on every refresh of the one under it (the
# owner's). With see-through on, windows that overlap are drawn together.
# Both windows are one app's, whose process draws them both: the one over
# closes the one under on x, as only the app that has a window may.
LAYERS = ('fn tl_draw(int id, int h, int w, int row, int col) {\n'
          '    if [ "${DT[$id]["title"]}" = Under ]; then TLN=$((${TLN:-0} + 1)); ' + PAINT +
          'console put -p "w$id" 1 1 "under $TLN"; else console put -p "w$id" 1 1 over; fi\n'
          '}\n'
          'fn tl_dirty(int id) { [ "${DT[$id]["title"]}" = Under ] || return 0; [ "${TLZ-1}" = 1 ] || return 1; TLZ=0; }\n'
          'fn tl_key(int id, key) {\n'
          '    local i\n'
          '    case $key in r) TLZ=1 ;; z) ;; x) for i in "${!DT[@]}"; do [ "${DT[$i]["title"]-}" = Under ] && dt_del "$i"; done ;; *) return 1 ;; esac\n'
          '    return 0\n'
          '}\n'
          'dt_new "Under" 8 30 6 10 tl\ndt_new "Over" 8 30 9 20 tl\n')
sc, _ = run(LAYERS, [b"r", 0.3], env={"DT_WINTRANS": "50"})
both, under, face = pbg(sc, 11, 30), pbg(sc, 8, 15), pbg(sc, 15, 45)
# Read before quitting: Quit's box is drawn over everything, so the frame
# after it is a full one and would draw both windows whatever this did.
lyp = scratch("desktop-layers.hibr")
open(lyp, "w").write(fixture("%s. %s\ndt_open\n%s\ndt_run\ndt_close\n" % (load(MOD), WM, LAYERS)))
lyt = Term(lyp, env={"DT_TICK": "60", "DT_WINTRANS": "50"}, rows=ROWS,
           cols=COLS, settle=0.5)
lyt.keys([b"r", 0.3, b"z", 0.3])
alone = pbg(lyt.screen(), 11, 30)
lyt.keys([b"x", 0.3, b"z", 0.3])
gone = lyt.screen()
lyt.quit(b"qy", 1.0)
check("a see-through window keeps showing the window under it on a frame that "
      "one has nothing new for", both == tinted(under, face, 50) and alone == both,
      (both, alone, under))
check("and once that window has gone, what it showed there goes with it",
      gone.find("under") is None and pbg(gone, 11, 30) == pbg(gone, 15, 45),
      (pbg(gone, 11, 30), pbg(gone, 15, 45)))
# And with see-through off the window under it is still left alone on such a
# frame, which is what the overlap rule of 0.99.410 saves.
lyt = Term(lyp, env={"DT_TICK": "60"}, rows=ROWS, cols=COLS, settle=0.5)
lyt.keys([b"r", 0.3])
n1 = lyt.screen().row(7)
lyt.keys([b"z", 0.3, b"z", 0.3])
n2 = lyt.screen().row(7)
lyt.quit(b"qy", 1.0)
check("and with see-through off the window under is not drawn again for it",
      "under " in n1 and n1 == n2, (n1, n2))
F10 = b"\x1b[21~"
PAINTONE = PAINTED + 'dt_new "Hello" 8 30 6 10 pnt'
sc1, _ = run(PAINTONE, [F10, 0.3], env={"DT_BARTRANS": "50"})
sc3, _ = run(PAINTONE, [F10, 0.3, b"\x1b[B", 0.2, b"\x1b[A", 0.2, b"\x1b[B", 0.2,
                   b"\x1b[A", 0.2], env={"DT_BARTRANS": "50"})


def menucells(sc):
    """A menu face cell over the window, the window's face where the menu
    does not reach (12, 30), and a menu face cell over the wallpaper."""
    return (pbg(sc, 8, 25), pbg(sc, 12, 30), pbg(sc, 4, 5))


m1 = menucells(sc1)
m3 = menucells(sc3)
# A glyph wallpaper has no picture to show through, and it never paints
# under a window, so over it a menu keeps its own face, as a window does.
check("an open menu is as see-through as the menu bar: over a window it shows "
      "the window as a tint of its face, and over a glyph wallpaper its own face",
      None not in m1 and m1[0] == tinted(m1[1], m1[2], 50) and m1[0] != m1[2],
      (m1, sc1))
check("and it is the same colour after more frames, not darker on each",
      m1 == m3 and
      [sc1.p[r][c] for r in range(1, 14) for c in range(0, 40)] ==
      [sc3.p[r][c] for r in range(1, 14) for c in range(0, 40)], (m1, m3))

# --- windows without the focus faded ----------------------------------------

# Control Panel > Windows > Dim Other Windows: every window but the focused
# one that much of the way to black, or to its own face under a light scheme.
RAW = (0x40, 0x60, 0x80)
DIMTWO = PAINTED + ('dt_new "Under" 8 30 6 10 pnt\ndt_new "Over" 8 30 9 20 pnt\n')
DIM30 = {"DT_DIMWIN": "30"}
faded = tinted((0, 0, 0), RAW, 30)


def twocells(sc):
    """The body of the lower window where it shows, of the upper one where it
    covers the lower, and of the upper one clear of it."""
    return pbg(sc, 8, 13), pbg(sc, 11, 30), pbg(sc, 15, 45)


sc, _ = run(DIMTWO, env=DIM30)
check("a window without the focus is faded, and the focused one is not, over it "
      "or clear of it", twocells(sc) == (faded, RAW, RAW), (twocells(sc), sc))
sc, _ = run(DIMTWO)
check("and with it at 0, none is", twocells(sc) == (RAW, RAW, RAW), twocells(sc))
sc2, _ = run(DIMTWO, [press(8, 13), release(8, 13), 0.3], env=DIM30)
check("a click on the faded one lights it and fades the other",
      pbg(sc2, 8, 13) == RAW and pbg(sc2, 15, 45) == faded, (twocells(sc2), sc2))
sc, _ = run(DIMTWO, [press(8, 13), release(8, 13), 0.2, press(15, 45), release(15, 45), 0.2] * 3,
            env=DIM30)
check("and back and forth it is the same fade, not deeper each time",
      twocells(sc) == (faded, RAW, RAW), (twocells(sc), sc))
sc, _ = run(DIMTWO, [press(21, 70), release(21, 70), 0.3], env=DIM30)
check("with the bare desktop clicked, no window is faded",
      twocells(sc) == (RAW, RAW, RAW), (twocells(sc), sc))
sc, _ = run(DIMTWO, [press(21, 70), release(21, 70), 0.3, press(15, 45), release(15, 45), 0.3],
            env=DIM30)
check("and they are again once one is chosen", twocells(sc) == (faded, RAW, RAW),
      (twocells(sc), sc))
sc, _ = run(DIMTWO, env=DIM30, pre='DT_FACE="#e0e0e0"\nDT_INK="#202020"')
check("under a light scheme it fades to the window's own face, not to grey",
      twocells(sc) == (tinted((0xe0, 0xe0, 0xe0), RAW, 30), RAW, RAW), twocells(sc))
# A window under another that goes on drawing: its own cells fade as they
# come, and the window over it keeps its own.
TICKER = ('fn tkr_draw(int id, int h, int w, int row, int col) { TKN=$((TKN + 1)); '
          + PAINT + 'console put -p "w$id" 2 2 "n$TKN"; dt_want 60; }\n'
          'fn tkr_open(int id, a = "") { TKN=0; }\ndt_app tkr Tick 8 30\n')
sc, _ = run(TICKER + PAINTED + 'dt_new "Under" 8 30 6 10 tkr\ndt_new "Over" 8 30 9 20 pnt\n',
            [1.5], env=DIM30)
check("a faded window that goes on drawing stays at the one fade, under a window "
      "that is not", twocells(sc) == (faded, RAW, RAW) and
      re.search(r"n([5-9]|\d\d)", sc.row(8)) is not None, (twocells(sc), sc))
# A rounded corner is a cell with no background: its curve is the window's
# and fades, and past the curve is whatever is behind, which does not. Every
# curved style has such cells, at any size, over a pattern or a picture.
def corners(pre, picture, size):
    """The two top corners' pens, and the title bar's between them."""
    body = CURVED.replace(" 8 30 6 10 bx", " %s 6 10 bx" % size) + 'dt_new "Front" 6 20 16 50\n'
    env = dict({"DT_GLYPHSET": "blit"}, **pre)
    if picture:
        env.update({"HIBR_GFX": "kitty", "DT_IMGMODE": "pixels", "DT_WALLMODE": "stretch",
                    "DT_WALLIMG": tree("tests/img-2x2.png")})
    sc, _ = run(body, env=env, cell=(8, 16) if picture else (0, 0))
    w = int(size.split()[1])
    fg = lambda c: re.search(r"38;2;(\d+);(\d+);(\d+)", sc.p[6][c] or "")
    get = lambda c: tuple(int(x) for x in fg(c).groups()) if fg(c) else None
    return get(10), get(10 + w - 1), pbg(sc, 6, 10), pbg(sc, 6, 10 + w - 1), pbg(sc, 6, 13), sc


for picture in (False, True):
    for size in ("8 30", "5 18"):
        a = corners({}, picture, size)
        b = corners(DIM30, picture, size)
        want = tuple(tinted((0, 0, 0), a[0], 30)) if a[0] else None
        check("a faded window's rounded corners fade with its title bar, %s, and what "
              "is past the curve does not (%s)" % ("over a picture" if picture else "over a pattern", size),
              a[0] is not None and b[0] == b[1] == want == b[4] and b[2:4] == a[2:4], (a[:5], b[:5], b[5]))
# Never Dim, on the Window menu while windows are faded, and only then.
sc, _ = run(DIMTWO, [press(8, 13), release(8, 13), 0.2, b"\x1b ", 0.3, b"d", 0.3,
                     press(15, 45), release(15, 45), 0.3], env=DIM30)
check("Never Dim on a window's menu leaves it as it is without the focus",
      twocells(sc) == (RAW, RAW, RAW), (twocells(sc), sc))
sc, _ = run(DIMTWO, [b"\x1b ", 0.4], env=DIM30)
sc2, _ = run(DIMTWO, [b"\x1b ", 0.4])
check("and the item is there only while windows are faded",
      sc.find("Never Dim") is not None and sc2.find("Never Dim") is None and
      sc2.find("Sticky") is not None, (sc, sc2))

# --- full screen ------------------------------------------------------------

# A window taking every cell of its display (Gitea #405): no bar, no frame,
# no shadow; its app told whenever it changes; Leave Full Screen, the
# desktop's own key, puts it back where it was; and so does the focus
# moving away. While it is full screen a note of high priority is one line
# along the bottom edge, and an ordinary one is not drawn over it.
FSTOLD = scratch("fs-told.txt")


def fsrun(body, feed, rows=20, cols=50, pre="", resize=None):
    if os.path.exists(FSTOLD):
        os.unlink(FSTOLD)
    f = scratch("fs.hibr")
    open(f, "w").write(
        fixture("%s. %s\n"
        "fsw_draw() { console pen \"$DT_INK\" \"$DT_FACE\"; "
        "console fill -p \"w$1\" 0 0 \"$2\" \"$3\" '#'; }\n"
        "fsw_fullscreen() { echo \"told $2\" >> %s; }\n%s\n"
        "dt_app fsw \"Game\" 8 20\ndt_open\nFSID := dt_new Game 8 20 5 10 fsw\n"
        "dt_fullscreen \"$FSID\" on\n%s\ndt_run\ndt_close\n"
        % (load(MOD), WM, FSTOLD, pre, body)))
    t = Term(f, rows=rows, cols=cols, settle=1.0)
    t.collect(0.8)
    a = t.screen()
    t.keys(feed)
    if resize:
        t.resize(*resize)
        t.collect(0.8)
    b = t.screen()
    t.quit(b"q", 0.5)
    told = open(FSTOLD).read().split("\n") if os.path.exists(FSTOLD) else []
    return a, b, told


LEAVE = b"\x1b[23;5~"
a, b, told = fsrun("", [LEAVE, 0.5])
check("a window full screen covers every cell of its display, the bar's row "
      "and the edges included", a.row(0) == "#" * 50 and a.row(19) == "#" * 50, a)
check("and Leave Full Screen puts it back with its frame where it was, its "
      "app told both times", b.find("┤ Game ├") is not None and
      b.find("┤ Game ├")[0] == 5 and told[:2] == ["told on", "told off"], (b, told))
a, b, told = fsrun("dt_new Other 6 20 2 30", [0.5])
check("the focus moving to another window ends it", told[:2] == ["told on", "told off"], told)
a, b, told = fsrun("dt_notep high 'Game saved'; dt_note 'just so'", [0.3])
check("a high note is one line along the bottom edge, and an ordinary one is "
      "not drawn over the window", "Game saved" in a.row(19) and
      a.find("just so") is None and a.row(0) == "#" * 50, a)
# A module draws its half-block picture at absolute coordinates -- retro,
# xscr, media and web all do, since the display's put has no pane -- so a
# full-screen window must not be a top pane, which takes cells only through
# itself: it was, and those windows drew nothing at all (hibr-boxer's
# report on 0.99.379).
a, b, told = fsrun("fsw_draw() { console pen \"$DT_INK\" \"$DT_FACE\"; "
                   "console fill -p \"w$1\" 0 0 \"$2\" \"$3\" ' '; "
                   "console put 4 2 WORLD; }", [0.3])
check("and what a module draws at absolute coordinates over it shows",
      a.find("WORLD") == (4, 2), a)
# Full Screen Ends (Gitea #484): on shortcut it outlasts the focus moving,
# and only the key, the window going, or a menu of the bar's on its own
# display ends it.
a, b, told = fsrun("DT_FULLEND=shortcut\ndt_new Other 6 20 2 30", [0.5])
check("on shortcut, the focus moving to another window leaves it full screen",
      told[:1] == ["told on"] and "told off" not in told, told)
a, b, told = fsrun("DT_FULLEND=shortcut\ndt_new Other 6 20 2 30", [0.5, LEAVE, 0.5])
check("and the Leave Full Screen key still ends it from that other window",
      told[:2] == ["told on", "told off"], told)
a, b, told = fsrun("DT_FULLEND=shortcut", [press(0, 3), release(0, 3), 0.4])
check("a click on its top row is the window's, where the bar is not drawn",
      "told off" not in told and b.row(0) == "#" * 50, (b, told))
a, b, told = fsrun("DT_FULLEND=shortcut\nfsw_context() { dt_menu Act; dt_item \"Say Hello\" h true; }",
                   [press(8, 10, 2), release(8, 10, 2), 0.4])
check("a context menu over it ends nothing", "told off" not in told and
      b.find("Say Hello") is not None, (b, told))
a, b, told = fsrun("DT_FULLEND=shortcut", [b"\x1b[21~", 0.5])
check("but opening the bar's menus does, since the bar is on its display",
      told[:2] == ["told on", "told off"], (b, told))
a, b, told = fsrun("", [0.3], resize=(20, 60))
check("a display that changes width keeps the window over the bar's row",
      b.row(0) == "#" * 60 and b.row(19) == "#" * 60, b)
a, b, told = fsrun("DT_FULLEND=shortcut\ndt_min \"$FSID\"", [0.5])
check("hiding it ends full screen on shortcut too, and the bar comes back",
      "told off" in told and b.row(0) != "#" * 50 and b.find("File") is not None, (b, told))
a, b, told = fsrun("", [press(0, 3), release(0, 3), 0.4],
                   pre="fsw_click() { echo \"click $2 $3 $4\" >> %s; }" % FSTOLD)
check("a press anywhere in it is its app's, the top row included",
      "click 0 3 left" in told and b.row(0) == "#" * 50, (b, told))
# A full-screen window that closes -- a game that ends -- gives the bar
# back: it stayed stepped down under nothing, empty until a restart
# (Gitea #669).
a, b, told = fsrun("", [b"x", 0.6],
                   pre='fsw_key() { [ "$2" = x ] && dt_del "$1"; return 0; }')
check("a full-screen window that closes gives the bar back",
      a.row(0) == "#" * 50 and b.find("File") is not None and b.find("File")[0] == 0, b)
a, b, told = fsrun('dt_fullscreen "$FSID" off\ndt_shade "$FSID"\ndt_fullscreen "$FSID" on', [0.3])
check("a shaded window opens out to go full screen", a.row(10) == "#" * 50, a)
_fsj = scratch("fs-state.json")
a, b, told = fsrun('dt_rswrite %s 0' % _fsj, [0.3])
_fsw = next(iter(json.load(open(_fsj))["win"].values())) if os.path.exists(_fsj) else {}
check("the state a crash leaves has the window as it goes back",
      str(_fsw.get("row")) == "5" and str(_fsw.get("h")) == "8" and
      _fsw.get("chrome") != "none", _fsw)

# The title bar's two buttons (Gitea #484): off until asked for, and the
# Full Screen one does what the key does.
FSBTN = CHALK.replace("DT_BTNON='close shade max'", "DT_BTNON='close full sticky'")
sc, _ = run('dt_new Notes 6 24 2 2\n', pre=FSBTN)
check("Full Screen and Sticky are Blit's own boxes on a Flat title bar",
      chr(0x10130A) in sc.row(2) and chr(0x10130E) in sc.row(2), sc)
sc, _ = run('W := dt_new Notes 6 24 2 2\ndt_sticky "$W"\n', pre=FSBTN)
check("and a sticky window's box says it is",
      chr(0x101310) in sc.row(2) and chr(0x10130E) not in sc.row(2), sc)
sc, _ = run('dt_new Notes 6 24 2 2\n', [lambda s: press(*s.find("#")),
                                       lambda s: release(*s.find("#")), 0.5],
            env={"DT_BTNON": "close full"})
check("and a press on the plain Full Screen button takes the whole display",
      sc.find("┤ Notes ├") is None and sc.find("File") is None, sc)
# The menu bar's battery is Blit's two-cell one where those glyphs are in
# force, in each of its three states, read off the bar.
_pwl = []
for _st, _ac in (("Discharging", 0), ("Charging", 1), ("Full", 1)):
    pwsupply(50, _st, ac=_ac)
    sc = barrun(dict(PWENV, DT_GLYPHSET="blit", BLIT_VERSION=None, DT_PWLEVEL="0"),
               lambda s: re.search("[\U001012F0-\U0010130F]", s.row(0)), pre=PWPRE)
    _m = re.search("[\U001012F0-\U0010130F]+", sc.row(0))
    _pwl.append(_m.group(0) if _m else sc.row(0))
check("the bar's battery is Blit's two cells, charging and on mains too",
      [ord(x[0]) for x in _pwl] == [0x1012F8, 0x101302, 0x101308] and
      all(len(x) == 2 for x in _pwl), _pwl)


# A window that asks for a key's whole life (Gitea #485): the one key event,
# arriving for press, repeat and release, and for nobody else.
KPLOG = scratch("kp-log.txt")


def kprun(feed, opt=True, caps=("kbd",), body="", app="kp"):
    if os.path.exists(KPLOG):
        os.unlink(KPLOG)
    f = scratch("kp.hibr")
    open(f, "w").write(
        fixture("%s. %s\n"
        "kp_draw() { console put -p \"w$1\" 1 1 here; }\n"
        "kp_key() { echo \"$DT_KEYPHASE $DT_KEYCODE $DT_KEYBASE $2\" >> %s; }\n"
        "dt_app kp \"Game\" 8 20\ndt_open\nKP := dt_new Game 8 20 5 10 kp\n"
        "KPF=%s\nKPT=\n%s\n%s\ndt_run\ndt_close\n"
        % (load(MOD), WM, KPLOG, KPLOG,
           'dt_keyphases "$KP" on' if opt else "", body)))
    t = Term(f, rows=20, cols=50, settle=1.0, caps=list(caps) if caps else None)
    t.collect(0.8)
    t.keys(feed)
    t.collect(0.3)
    t.quit(b"q", 0.5)
    got = open(KPLOG).read().split("\n")[:-1] if os.path.exists(KPLOG) else []
    return [x for x in got if not x.endswith(" q")]


got = kprun([b"\x1b[97;1:1u", b"\x1b[97;1:2u", b"\x1b[97;1:3u", 0.3])
check("a window that asked is told a key's press, repeat and release, by one event",
      got == ["press 97 0 a", "repeat 97 0 a", "release 97 0 a"], got)
got = kprun([b"\x1b[57441;2:1u", b"\x1b[57441;1:3u", 0.3])
check("and a modifier on its own is a key to it",
      got == ["press 57441 0 left-shift", "release 57441 0 left-shift"], got)
got = kprun([b"\x1b[1041:1041:97;1:1u", 0.3])
check("and the key's place on a US layout comes with it",
      len(got) == 1 and got[0].split()[2] == "97", got)
got = kprun([b"\x1b[97;1:3u", 0.3])
check("a release of a key it never saw go down is dropped", got == [], got)
got = kprun([b"\x1b[1;1:1A", b"\x1b[1;1:3A", b"\x1b[15;1:1~", b"\x1b[15;1:3~", 0.3])
check("and arrows and function keys report theirs in their own form",
      got == ["press 0 0 up", "release 0 0 up", "press 0 0 f5", "release 0 0 f5"], got)
got = kprun([b"\x1b[97;1:1u", 0.3], body='tk_kpwin() { [ -s "$KPF" ] && [ -z "$KPT" ] && { KPT=1; dt_new Other 6 20 2 30; }; return 0; }\ndt_ticker tk_kpwin')
check("a window that loses the keys is told what it held went up",
      got == ["press 97 0 a", "release 97 0 a"], got)
got = kprun([b"\x1b[97;1:1u", 0.3], body='dt_want 400\ntk_kpwin() { [ -s "$KPF" ] && [ -z "$KPT" ] && { KPT=1; dt_min "$KP"; }; return 0; }\ndt_ticker tk_kpwin')
check("hiding it is the same", got == ["press 97 0 a", "release 97 0 a"], got)
got = kprun([b"\x1b[97;1:1u", b"\x1b[O", 0.3])
check("and so is the terminal saying it lost the focus",
      got == ["press 97 0 a", "release 97 0 a"], got)
got = kprun([b"\x1b[97;1:1u", b"\x1b[97;1:3u", b"b", 0.3], opt=False)
check("a window that did not ask sees presses alone",
      [x.split()[-1] for x in got] == ["a", "b"] and
      all(x.startswith("press") for x in got), got)
got = kprun([b"\x1b[97;1:3u", b"a", 0.3], caps=None)
check("and a terminal with no key events goes on with presses alone",
      got == ["press 0 0 a"], got)


# Two displays side by side, the bar on the left, a window on each, the right
# one in full screen: what a person working on the left one sees. Each window
# is filled with its title's first letter, which its app reads from its own
# window's record.
def fsboth(body, feed):
    if os.path.exists(FSTOLD):
        os.unlink(FSTOLD)
    f = scratch("fs2.hibr")
    open(f, "w").write(
        fixture("%s. %s\n"
        "fsw_draw() { console pen \"$DT_INK\" \"$DT_FACE\"; "
        "console fill -p \"w$1\" 0 0 \"$2\" \"$3\" \"${DT[$1][\"title\"]:0:1}\"; }\n"
        "fsw_fullscreen() { echo \"told $1 $2\" >> %s; }\n"
        "dt_app fsw \"Game\" 8 20\ndt_open\n"
        "DT_DISPLAYS=(\"0 0 24 40 self\" \"0 40 24 40 self\")\n"
        "DT_DISPNAMES=(a b)\nDT_PRIMARY_COL=0\nDT_PRIMARY_W=40\n"
        "DT_PRIMARY_ROW=0\nDT_PRIMARY_H=24\nDT_FULLEND=shortcut\n"
        "L := dt_new Left 6 20 5 5 fsw\nR := dt_new Right 6 20 5 50 fsw\n"
        "%s\ndt_run\ndt_close\n"
        % (load(MOD), WM, FSTOLD, body)))
    t = Term(f, rows=24, cols=80, settle=1.0)
    t.collect(0.8)
    t.keys(feed)
    b = t.screen()
    t.quit(b"q", 0.5)
    told = open(FSTOLD).read().split("\n") if os.path.exists(FSTOLD) else []
    return b, told


sc, told = fsboth('dt_fullscreen "$R" on', [press(7, 10), release(7, 10), 0.4])
check("on another display a click leaves it full screen and the bar stays where "
      "it is", sc.g[0][40:80] == list("R" * 40) and sc.g[23][79] == "R" and
      "File" in sc.row(0)[:40] and "told 2 off" not in told, (sc, told))
sc, told = fsboth('dt_fullscreen "$R" on\ndt_fullscreen "$L" on', [0.4])
check("each display has a full-screen window of its own at once",
      sc.g[3][10] == "L" and sc.g[3][60] == "R" and sc.g[0][10] == "L" and
      not any("off" in x for x in told), (sc, told))
sc, told = fsboth('Q := dt_new Quill 6 20 10 50 fsw\n'
                  'dt_fullscreen "$R" on\ndt_fullscreen "$Q" on', [0.4])
check("and a second one on the same display takes the first one's place",
      sc.g[3][60] == "Q" and "told 2 off" in told, (sc, told))

# Full Screen On (Gitea #514): where a window going full screen goes -- the
# display it is on, the one under the mouse, or one named in Control Panel
# > Displays. Steam's games all went to one display.
sc, told = fsboth('DT_FULLON=b\ndt_fullscreen "$L" on', [0.4])
check("Full Screen On a named display puts the window there, whichever "
      "display it was on", sc.g[3][60] == "L" and sc.g[23][79] == "L" and
      sc.g[3][10] != "L" and "File" in sc.row(0)[:40], (sc, told))
sc, told = fsboth('DT_FULLON=gone\ndt_fullscreen "$L" on', [0.4])
check("a named display that is not attached leaves it on its own",
      sc.g[3][10] == "L" and sc.g[3][60] != "L", (sc, told))
sc, told = fsboth('DT_FULLON=pointer\nFSDONE=\nfsgo() { [ -n "$DT_MOUSEAT" ] '
                  '&& [ -z "$FSDONE" ] || return 0; FSDONE=1; '
                  'dt_fullscreen "$L" on; }\ndt_ticker fsgo',
                  [press(20, 70), release(20, 70), 0.6])
check("and the display under the mouse is the one the mouse was last on",
      sc.g[3][60] == "L" and sc.g[3][10] != "L", (sc, told))

# A new window opens on the display the mouse is on, near it (Gitea #509);
# before the mouse has been seen, on the primary from its top left, as ever.
def placed(told):
    p = [x.split()[1:] for x in told if x.startswith("place ")]
    return [int(v) for v in p[-1]] if p else None


sc, told = fsboth('DT_MOUSEAT="12 60"\nP := dt_place 6 20\n'
                  'echo "place $P" >> %s' % FSTOLD, [0.3])
pl = placed(told)
check("a new window opens on the display the mouse is on, near it, clear of "
      "the window already there", pl and pl[1] >= 40 and pl[1] + pl[3] <= 80 and
      abs(pl[0] - 9) + abs(pl[1] - 50) <= 12 and
      (pl[0] >= 11 or pl[0] + pl[2] <= 5 or pl[1] >= 70 or pl[1] + pl[3] <= 50),
      (pl, told))
sc, told = fsboth('P := dt_place 6 20\necho "place $P" >> %s' % FSTOLD, [0.3])
pl = placed(told)
check("and before the mouse has been seen, on the primary as before",
      pl and pl[1] + pl[3] <= 40, (pl, told))
sc, told = fsboth('PLDONE=\nplgo() { [ -n "$DT_MOUSEAT" ] && [ -z "$PLDONE" ] || '
                  'return 0; PLDONE=1; P := dt_place 6 20; echo "place $P" >> %s; }\n'
                  'dt_ticker plgo' % FSTOLD,
                  [press(20, 70), release(20, 70), 0.6])
pl = placed(told)
check("and a click on the other display is what moves it there",
      pl and pl[1] >= 40, (pl, told))

# Full Screen as a desktop key (0.99.403, the owner's request on #405): one
# key for every window that may be zoomed, alt-enter by default, the
# focused app's own first as every window key is; and a row beside Zoom on
# the Window menu, with the key beside it.
def fskey(apps, feed, rows=20, cols=50):
    f = scratch("fsk.hibr")
    open(f, "w").write(fixture(
        "%s. %s\n"
        "fsw_draw() { console pen \"$DT_INK\" \"$DT_FACE\"; "
        "console fill -p \"w$1\" 0 0 \"$2\" \"$3\" '#'; }\n"
        "%s\ndt_open\nFSID := dt_new Game 8 20 5 10 fsw\ndt_run\ndt_close\n"
        % (load(MOD), WM, apps)))
    t = Term(f, rows=rows, cols=cols, settle=1.0)
    t.collect(0.6)
    shots = []
    for k in feed:
        t.keys([k, 0.4])
        shots.append(t.screen())
    t.quit(b"q", 0.5)
    return shots


s1, s2 = fskey('dt_app fsw "Game" 8 20', [b"\x1b\r", b"\x1b\r"])
check("alt-enter puts any window full screen, and again puts it back",
      s1.row(0) == "#" * 50 and s1.row(19) == "#" * 50 and
      s2.find("┤ Game ├") is not None and s2.find("┤ Game ├")[0] == 5, (s1, s2))
s1, = fskey('dt_app fsw "Game" 8 20 "" "" fixed', [b"\x1b\r"])
check("but not a window of a fixed size, as Zoom does not",
      s1.find("┤ Game ├") is not None and s1.row(0) != "#" * 50, s1)
s1, = fskey('dt_app fsw "Game" 8 20\nfsw_key() { [ "$2" = alt-enter ] || return 1; '
            'console put -p "w$1" 1 1 MINE; }\n'
            'fsw_draw() { console pen "$DT_INK" "$DT_FACE"; '
            'console fill -p "w$1" 0 0 "$2" "$3" "#"; console put -p "w$1" 1 1 MINE; }',
            [b"\x1b\r"])
check("and an app that takes alt-enter itself keeps it, the key being its own first",
      s1.find("┤ Game ├") is not None and s1.row(0) != "#" * 50, s1)
f2 = scratch("fsm.hibr")
open(f2, "w").write(fixture("%s. %s\ndt_app fsw \"Game\" 8 20\ndt_open\n"
                    "dt_new Game 8 20 5 10 fsw\ndt_run\ndt_close\n" % (load(MOD), WM)))
t = Term(f2, rows=20, cols=50, settle=1.0)
t.collect(0.6)
wcol = t.screen().row(0).find("Window")
t.keys([press(0, wcol + 1), release(0, wcol + 1), 0.4])
s2 = t.screen()
t.quit(b"q", 0.5)
check("and the Window menu has Full Screen just under Zoom",
      wcol > 0 and s2.find("Full Screen") is not None and
      s2.find("Zoom") is not None and
      s2.find("Full Screen")[0] == s2.find("Zoom")[0] + 1, (wcol, s2))

# --- Blit's performance panel ---------------------------------------------
# The desktop's section of the panel Blit draws (Blit ADR 0203): while the
# frame socket says the panel asks, the desktop times itself and sends its
# eight lines once a second as STA1, which the stand-in checks as Blit
# does; when it stops asking, nothing more goes. The stand-in shows the
# panel while its LOG.hud exists.
HUDLG = scratch("hudfs.log")
open(HUDLG, "w").close()
open(HUDLG + ".hud", "w").close()
hudnm = "hibr-desktop-hud-%d" % os.getpid()
hudsrv = subprocess.Popen([sys.executable, screen.tree("tests/frameserve.py"), hudnm, "tok", HUDLG])
for _ in range(50):
    if "listening" in open(HUDLG).read():
        break
    time.sleep(0.05)
f2 = scratch("hud.hibr")
# A ticker that keeps the processor busy for 80 ms of every frame while the
# panel asks -- under DT_HOLDMS, so not a stall -- so the cpu= line has
# something to measure and slow= a name to give.
open(f2, "w").write(fixture("%s. %s\n"
                    "hudbusy() { [ -n \"$DT_HUDON\" ] || return 0; local e=$((${EPOCHREALTIME/./} + 80000)); "
                    "while [ ${EPOCHREALTIME/./} -lt $e ]; do :; done; }\n"
                    "dt_ticker hudbusy\ndt_open\ndt_new Note 8 30 4 6\ndt_run\ndt_close\n" % (load(MOD), WM)))
t = Term(f2, rows=24, cols=80, settle=1.0,
         env={"BLIT_FRAME_SOCKET": "@" + hudnm, "BLIT_FRAME_TOKEN": "tok"})


def hudsaid():
    return [json.loads(l) for l in open(HUDLG) if l.strip()]


t.until(lambda sc: len([x for x in hudsaid() if x["kind"] == "status"]) >= 2, tries=150)
os.unlink(HUDLG + ".hud")
t.until(lambda sc: [x for x in hudsaid() if x["kind"] == "hud" and not x["on"]], tries=80)
hudoff = len([x for x in hudsaid() if x["kind"] == "status"])
t.collect(2.5)
t.quit(b"q", 0.5)
hudsrv.terminate()
hudsrv.wait()
hst = [x["lines"] for x in hudsaid() if x["kind"] == "status"]
hkeys = ["fps", "cpu", "slow", "woke", "drawn", "frame", "held", "flush"]
check("while Blit's performance panel asks, the desktop sends it eight lines a second",
      len(hst) >= 2 and all([l.split("=")[0] for l in h] == hkeys for h in hst)
      and not [x for x in hudsaid() if x.get("why") == "status"], hudsaid())
check("and they say how it drew: frames a second, a frame's time, why windows were drawn",
      hst and re.match(r"fps=\d+\.\d wakes=\d+\.\d$", hst[-1][0])
      and re.match(r"frame=\d+\.\d \d+\.\dms$", hst[-1][5])
      and re.match(r"drawn=\d+/\d+ ", hst[-1][4]), hst)
# The ticker spins by the clock, so a loaded machine gives it less of the
# processor: 7% alone, 1.0 under twelve spinners, against 0.2 to 0.4 with no
# ticker at all, loaded or not.
hcpu = [float(h[1][4:-1]) for h in hst[1:] if re.match(r"cpu=\d+\.\d%$", h[1])]
check("and what it cost: the processor a busy ticker took, and that ticker named slowest",
      hcpu and max(hcpu) >= 0.7 and max(hcpu) <= 100.0
      and any(h[2].startswith("slow=hudbusy ") for h in hst[1:]), hst)
check("and when it stops asking, nothing more is sent",
      hudoff >= 2 and len(hst) == hudoff, (hudoff, hst))

report(1182)
# reads: programs/desktop/apps/Internet/mail.hibr programs/desktop/apps/Accessories/stickies.hibr programs/desktop/themes programs/desktop/lang programs/desktop/colours programs/desktop/control-panel programs/desktop/control-strip programs/desktop/savers programs/desktop/apps/Accessories/camera.hibr tests/locfake
# reads: programs/desktop/examples tools/tccld tests/imestand.c tests/frameserve.py
