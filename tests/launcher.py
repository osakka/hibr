#!/usr/bin/env python3
"""The search the Start Menu key opens, through a pty: what it finds beside
the hibr menu's items -- the Control Panel's panes and their settings, the
open windows, a sum's answer -- how forgiving it is, what it remembers and
in what order it answers, and each switch of Control Panel > Search that
changes one of them (wm/launcher.hibr, wm/menus.hibr). Its keys, its place
and its look are tests/desktop.py's. Run it directly:
python3 tests/launcher.py [path-to-hibr]
"""
import json, os, shutil, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen
from screen import Term, check, report, press, release, load, tree, scratch

if len(sys.argv) > 1:
    screen.HIBR = os.path.abspath(sys.argv[1])
WM = tree("programs/desktop/desktop.hibr")
SYSD, CPD = tree("programs/desktop/system"), tree("programs/desktop/control-panel")
APPS = tree("programs/desktop/apps/Accessories")
ROWS, COLS = 34, 100
SLOW = 4 if os.environ.get("ASAN_OPTIONS") else 1
SSP = b"\x1b[57444;9u\x1b[27;9u\x1b[27;9:3u\x1b[57444;1:3u"
ESC, CR, DOWN = b"\x1b", b"\r", b"\x1b[B"


class Desk:
    """A desktop with the accessories, the system apps and every pane, and
    one window; its search asked by typing."""

    def __init__(self, pre="", state=None, post=""):
        self.path = scratch("launcher-%d.hibr" % Desk.n)
        Desk.n += 1
        open(self.path, "w").write(
            '%s. %s\n%s\nDT_APPDIRS=("%s")\ndt_apps\nDT_SYSDIRS=("%s")\ndt_sysapps\n'
            'CP_PANEDIRS+=("%s")\ncp_panes\ndt_open\n'
            'dt_new "Quarterly Hello" 6 30 12 6\n%s\ndt_run\ndt_close\n'
            % (load("console"), WM, pre, APPS, SYSD, CPD, post))
        self.state = state or tempfile.mkdtemp(prefix="hibr-launcher-")
        self.t = Term(self.path, rows=ROWS, cols=COLS, settle=0.6,
                      env={"XDG_STATE_HOME": self.state})
        if not self.t.idle:
            self.t.idle = self.t.until_idle(15 * SLOW)

    def ask(self, q, until=None):
        """Open the search and type q; the screen once until is on it."""
        self.t.keys([SSP] + [c.encode() for c in q] + [0.2])
        if until:
            self.t.until(until, 20 * SLOW)
        return self.t.screen()

    def shut(self):
        self.t.keys([ESC, 0.2])

    def rows(self, sc=None):
        """The results shown, as they read, from under the rule."""
        sc = sc or self.t.screen()
        top = next((r for r in range(2, ROWS - 1) if "".join(sc.g[r + 1]).count("─") > 39
                    and "/" in sc.g[r] and "─" not in sc.g[r]), None)
        left = sc.g[top].index("/") if top is not None else 0
        out = []
        for r in range((top or 0) + 2, ROWS):
            l = "".join(sc.g[r][left:left + 54]).strip()
            if top is None or not l:
                break
            out.append(l)
        return out

    def close(self):
        self.t.quit(None, 0.5)
        self.t.close()
        os.unlink(self.path)


Desk.n = 0


def used(d):
    try:
        return json.load(open(os.path.join(d.state, "hibr", "search.json")))
    except (OSError, ValueError):
        return {}


def first(rows):
    return rows[0] if rows else ""


# --- what it finds ----------------------------------------------------------
d = Desk()
sc = d.ask("")
check("with nothing typed it says what it searches",
      sc.find("Type to search applications, settings and windows") is not None, sc)
d.shut()
sc = d.ask("shortc")
check("a Control Panel pane is found by its name",
      "Shortcuts — Control Panel" in first(d.rows(sc)), sc)
d.shut()
sc = d.ask("menu width", "Menu Width")
check("and a setting inside a pane by its own, under the pane it is in",
      any("Menu Width — Menu Bar" in l or "Menu Width —" in l for l in d.rows(sc)), sc)
d.t.keys([CR, 0.5])
d.t.until(lambda s: s.find("┤ Control Panel ├") is not None and s.find("Menu Width") is not None, 20 * SLOW)
sc = d.t.screen()
check("Enter on it opens the Control Panel narrowed to that setting",
      sc.find("┤ Control Panel ├") is not None and sc.find("Menu Width") is not None
      and sc.find("Show all of") is not None, sc)
under = sc.g[12][35] != "┐"
sc = d.ask("quarterly")
check("an open window is found by its title",
      "Quarterly Hello — Window" in first(d.rows(sc)), sc)
d.t.keys([CR, 0.4])
sc = d.t.screen()
check("and Enter brings it to the front, from under the Control Panel",
      under and sc.g[12][35] == "┐", sc)

# --- sums -------------------------------------------------------------------
for q, a in (("12*8", "= 96"), ("7/2", "= 3.5"), ("3 x 4", "= 12"), ("sqrt(16)", "= 4")):
    sc = d.ask(q)
    check("%s is answered %s" % (q, a), first(d.rows(sc)).startswith(a + " —"), sc)
    d.shut()
for q in ("42", "2026-12-22", "2 +", "path+1", "1/0"):
    sc = d.ask(q)
    check("%s is not a sum" % q, not first(d.rows(sc)).startswith("="), sc)
    d.shut()
d.ask("6*7")
d.t.keys([CR, 0.4])
check("Enter on an answer copies it", b"\x1b]52;c;NDI=" in bytes(d.t.raw), d.t.screen())

# --- how it matches ---------------------------------------------------------
sc = d.ask("clok")
check("a letter left out still finds it", "Clock" in first(d.rows(sc)), sc)
d.shut()
sc = d.ask("cloxk")
check("and one too many", "Clock" in first(d.rows(sc)), sc)
d.shut()
sc = d.ask("tm")
check("and the initials of its words", "Task Manager" in first(d.rows(sc)), sc)
d.shut()
sc = d.ask("zzqq")
check("while nothing like it finds nothing", "Nothing matches." in first(d.rows(sc)), sc)
d.shut()
sc = d.ask("calc")
at = sc.find("Calculator")
lit, rest = sc.p[at[0]][at[1]], sc.p[at[0]][at[1] + 5]
check("the letters that matched are lit, and only they",
      at is not None and lit != rest and sc.p[at[0]][at[1] + 3] == lit, (lit, rest))
check("and a result has its icon before it", sc.g[at[0]][at[1] - 3] == "±", sc)

# --- what it remembers ------------------------------------------------------
d.t.keys([CR, 0.6])
check("a result chosen is counted, by what it runs",
      used(d) == {"dt_launch calc": {"n": 1}} or
      str(used(d).get("dt_launch calc", {}).get("n")) == "1", used(d))
sc = d.ask("")
check("and stands first before anything is typed", "Calculator" in first(d.rows(sc)), sc)
d.shut()
sc = d.ask("c")
check("and among names that match as well", "Calculator" in first(d.rows(sc)), sc)
d.shut()
names = " ".join(used(d))
check("a window chosen and a sum copied are not kept, nor what was typed",
      "Quarterly" not in names and "42" not in names and "calc\"" not in names, names)
state = d.state
d.close()

d = Desk("DT_SEARCHORDER=az", state)
sc = d.ask("")
got = [l.lstrip("".join(set(l) - set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"))) for l in d.rows(sc)]
check("Order at A to Z orders them by name", got == sorted(got, key=str.lower) and len(got) > 5, got)
d.close()
d = Desk("DT_SEARCHLEARN=0", state)
sc = d.ask("")
check("with Remember What I Use off, what was used is not put first",
      "Calculator" not in first(d.rows(sc)), sc)
d.shut()
d.ask("clock")
d.t.keys([CR, 0.6])
check("and nothing more is written", list(used(d)) == ["dt_launch calc"] or
      "dt_launch clock" not in used(d), used(d))
d.close()
shutil.rmtree(state, True)

# --- the switches -----------------------------------------------------------
d = Desk("DT_SEARCHSET=0; DT_SEARCHWIN=0; DT_SEARCHCALC=0; DT_SEARCHFUZZY=0; "
         "DT_SEARCHICONS=0; DT_SEARCHLIT=0; DT_SEARCHSHADOW=0; DT_SEARCHBOX=fixed; "
         "DT_SEARCHW=71; DT_SEARCHN=9")
sc = d.ask("")
check("with settings and windows off, it says applications alone",
      sc.find("Type to search applications ") is not None, sc)
d.shut()
for q, what in (("shortc", "settings"), ("quarterly", "windows"), ("12*8", "sums"),
                ("clok", "forgiving matches")):
    sc = d.ask(q)
    check("switched off, it finds no " + what, "Nothing matches." in " ".join(d.rows(sc)), sc)
    d.shut()
sc = d.ask("calc")
at = sc.find("Calculator")
check("no icons, and no lit letters", at is not None and
      sc.g[at[0]][at[1] - 1] == " " and sc.g[at[0]].count("±") == 0 and
      sc.p[at[0]][at[1]] == sc.p[at[0]][at[1] + 5], sc)
rule = next(r for r in range(3, ROWS) if sc.g[r].count("─") >= 71 and "/ calc" in sc.row(r - 1))
left = sc.g[rule].index("─")
check("Width is any number of columns", sc.g[rule][left:left + 71].count("─") == 71 and
      sc.g[rule][left + 71] != "─", sc.row(rule))
face = sc.p[rule + 2][left + 3]
box = [r for r in range(rule + 1, ROWS) if sc.g[r][left + 3] in " C" and sc.p[r][left + 40] == sc.p[rule + 3][left + 40]]
check("a fixed box keeps its height with one match, its other rows blank",
      set(range(rule + 2, rule + 11)) <= set(box), (rule, box))
check("and with its shadow off casts none", "▀" not in "".join(sc.g[rule + 11][left:left + 71]) and
      "▄" not in sc.g[rule][left + 71:left + 73], sc)
d.t.keys([press(rule + 6, left + 20), release(rule + 6, left + 20), 0.3])
check("a click on its blank rows keeps it open", d.t.screen().find("/ calc") is not None, d.t.screen())
d.close()

# --- the pane shows what is kept, not a default ------------------------------
d = Desk("DT_SEARCHSET=0; DT_SEARCHWIN=0; DT_SEARCHCALC=0; DT_SEARCHFUZZY=0; DT_SEARCHLEARN=0; "
         "DT_SEARCHICONS=0; DT_SEARCHLIT=0; DT_SEARCHSHADOW=0; DT_SEARCHBOX=fixed; "
         "DT_SEARCHW=71; DT_SEARCHN=9; DT_SEARCHTRANS=30; DT_SEARCHORDER=az; DT_SEARCHAT=main",
         post="dt_launch panel launchset")
d.t.until(lambda s: s.find("Forget What I Used") is not None, 20 * SLOW)
sc = d.t.screen()


def val(label):
    r = next((sc.row(r) for r in range(ROWS) if " %s " % label in sc.row(r)), "")
    return r.split(label, 1)[-1]


on = [l for l in ("Search Shadow", "Find Settings", "Find Open Windows", "Quick Answers",
                  "Forgiving Matching", "Icons", "Light Matched Letters",
                  "Remember What I Use") if "[ ]" not in val(l)]
check("Control Panel > Search shows every switch as it is kept", on == [], (on, sc))
check("and every other value", "(71)" in val("Width") and "(9)" in val("Results Shown") and
      "Fixed" in val("Box Size") and "(30%)" in val("See Through") and
      "A to Z" in val("Order") and "Main Display" in val("Opens On"), sc)
d.close()

# --- see-through ------------------------------------------------------------
# Over a window painted red: a pattern wallpaper has nothing to show through
# any menu, by the console's own rule.
REDF = scratch("launcher-red.hibr")
open(REDF, "w").write(
    'strict\nfn pnt_draw(int id, int h, int w, int row, int col) {\n'
    '\tconsole pen "#ffffff" "#c00000"\n'
    '\tconsole fill -p "w$id" 1 1 "$h" "$w" " "\n}\n'
    'dt_app pnt Paint 8 30\n')


def facepen(pre):
    """The pen of a blank cell of the search's face over that window, the
    screen, and the field's row."""
    d = Desk('dt_regload %s\n' % REDF + pre, post='dt_new "Red" 24 90 4 4 pnt')
    sc = d.ask("calc")
    r = next(r for r in range(3, ROWS) if sc.g[r].count("/") and sc.row(r).find("/ calc") > 0)
    c = sc.g[r].index("/")
    d.close()
    return sc.p[r][c + 30], sc, r, c


solid, sc, r, c = facepen("")
check("a blank row stands above the field", sc.g[r - 1][c] == " " and
      sc.p[r - 1][c + 30] == solid, sc)
check("the menu bar's See Through leaves the search solid",
      facepen("DT_BARTRANS=60")[0] == solid)
tint = facepen("DT_SEARCHTRANS=60")[0]
check("and its own lets the window behind it show", tint != solid, (tint, solid))
os.unlink(REDF)
# A settings search starts a process for every pane that has not said what its
# rows hold, and one of them, the savers', shares a name of its own. Which
# shared names each process is sent is worked out once a file, and that one
# name is added to the lists: worked out again for all of them, the desktop
# stood still for a fifth of a second with the search open.
WLOG = scratch("launcher-wants")
open(WLOG, "w").close()
d = Desk(post="""eval "$(declare -f dt_rtwantlist | sed '1s/dt_rtwantlist/tst_wantlist/')"
fn dt_rtwantlist(int c) {
	local f=${DT_RTCFILE["$c"]-}
	[ -n "$f" ] && [ -n "${DT_RTKNOWN["$f"]+x}" ] || f=none
	[ "$f" = none ] || [ -n "${DT_RTWANTOF["-$f"]+x}" ] || echo "$f" >> %s
	tst_wantlist "$c" > /dev/null
	ret -k
}
tst_said() { [ -z "${DT_SHARED[SV_LIST]+x}" ] || echo shared > %s.sv; }
dt_ticker tst_said""" % (WLOG, WLOG))
d.ask("dim other", "Dim Other Windows")
d.t.collect(2.0 * SLOW)
wl = open(WLOG).read().split("\n")[:-1]
check("what each app's process is sent is worked out once in a settings search, "
      "though a name is shared in the middle of it",
      len(wl) > 15 and len(set(wl)) == len(wl) and os.path.exists(WLOG + ".sv"),
      (len(wl), sorted({f for f in wl if wl.count(f) > 1})[:5], os.path.exists(WLOG + ".sv")))
d.close()
for f in (WLOG, WLOG + ".sv"):
    if os.path.exists(f):
        os.unlink(f)

report(46)
# reads: programs/desktop
