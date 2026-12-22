#!/usr/bin/env python3
"""Every platform function an installable in this tree calls is classed for
an app's own process (ADR 0050): local, a request, a declaration or gone --
tools/appcalls.py --check -- every call into one is of a decided kind
(tools/seamcalls.py --check), and the desktop's own list of saved settings,
which the state survey classes by, can be read (tools/appstate.py).

    python3 tests/appcalls.py

Reads, never runs, the tree's installables only: the catalogue checkout is
other sessions' working tree, and its half is checked by ./stale there.
"""
import glob
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
env = dict(os.environ, HIBR_APPS="/nonexistent-catalogue",
           HIBR=os.environ.get("HIBR", os.path.join(ROOT, "build", "hibr")),
           HIBR_TESTMODS=os.environ.get("HIBR_TESTMODS", os.path.join(ROOT, "build", "mods")))
calls = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "appcalls.py"), "--check"],
                       cwd=ROOT, env=env, capture_output=True, text=True)
out = calls.stdout + calls.stderr
fails = [l for l in out.splitlines() if l.startswith("FAIL")]
state = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "appstate.py")],
                       cwd=ROOT, env=env, capture_output=True, text=True)
sites = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "callsites.py"), "--check"],
                       cwd=ROOT, env=env, capture_output=True, text=True)
fails += [l for l in (sites.stdout + sites.stderr).splitlines() if l.startswith("FAIL")]
if sites.returncode and not [l for l in sites.stdout.splitlines() if l.startswith("FAIL")]:
    fails.append("FAIL tools/callsites.py --check exited %d: %s" % (sites.returncode,
                 (sites.stdout + sites.stderr).strip()[-300:]))
# Every call into an installable is of a kind that is decided -- asked,
# pushed or told -- and no told kind's answer is read (tools/seamcalls.py).
seam = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "seamcalls.py"), "--check"],
                      cwd=ROOT, env=env, capture_output=True, text=True)
if seam.returncode:
    said = [l for l in (seam.stdout + seam.stderr).splitlines() if l.startswith("seamcalls:")]
    fails += ["FAIL " + l for l in said] or ["FAIL tools/seamcalls.py --check exited %d" % seam.returncode]
if state.returncode:
    said = (state.stdout + state.stderr).strip().splitlines()
    fails += [l for l in said if l.startswith("FAIL")] or said[-1:] or \
        ["FAIL tools/appstate.py exited %d" % state.returncode]
# A pane of this tree is sent the settings its file reads: mirrors.hibr is
# written by hand's asking (tools/appstate.py --write), and one written
# before a pane read a new setting showed that setting's default for the
# value kept (0.99.611). The tree's panes alone, since the catalogue moves
# on its own.
mir = open(os.path.join(ROOT, "programs", "desktop", "mirrors.hibr")).read()
aud = dict(re.findall(r'\[([A-Z0-9_]+)\]="([^"]*)"', mir[mir.index("DT_RTAUD=("):mir.index("DT_RTKNOWN=")]))
known = mir[mir.index("DT_RTKNOWN="):]
sets = open(os.path.join(ROOT, "programs", "desktop", "wm", "settings.hibr")).read()
kept = set(re.findall(r"\bDT_[A-Z0-9]+\b", sets[sets.index("DT_KEEP=("):].split(")", 1)[0]))
for f in sorted(glob.glob(os.path.join(ROOT, "programs", "desktop", "control-panel", "*.hibr"))):
    key = "control-panel/" + os.path.basename(f)
    if key not in known:
        continue
    for n in sorted(kept & set(re.findall(r"\$\{?#?(DT_[A-Z0-9]+)\b", open(f).read()))):
        if n in aud and aud[n] != "*" and key not in aud[n] or n not in aud:
            fails.append("FAIL %s reads %s, which its process is not sent: tools/appstate.py --write" % (key, n))
# Whether each installable can run in a process of its own (ADR 0050,
# Decision 8): the tree's half -- a call by a platform prefix to a function
# no file defines, and calls into a separate installable held to a count
# that only lowers. The catalogue's half is report-only (tools/hostaudit.py
# with no flag), since it is other sessions' tree.
host = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "hostaudit.py"), "--check"],
                      cwd=ROOT, env=env, capture_output=True, text=True)
fails += [l for l in (host.stdout + host.stderr).splitlines() if l.startswith("FAIL")]
if host.returncode and not [l for l in host.stdout.splitlines() if l.startswith("FAIL")]:
    fails.append("FAIL tools/hostaudit.py --check exited %d: %s" % (host.returncode,
                 (host.stdout + host.stderr).strip()[-300:]))
# The kept-setting rule, against a fixture app of its own: a kept setting
# written anywhere but through dt_set is named with its file and line --
# the app's own, its dt_keep list continued over lines, and the desktop's
# (DT_KEEP) -- and a top-level default, dt_set, a local of the same name
# and an unkept global are not.
import tempfile
kfix = tempfile.mkdtemp(prefix="hibr-keptrule-")
os.makedirs(os.path.join(kfix, "apps"))
with open(os.path.join(kfix, "apps", "kw.hibr"), "w") as o:
    o.write('''app kw "kept-setting rule fixture" 1.0
KW_A="${KW_A-1}"
declare -g KW_B="${KW_B-2}" KW_C=${KW_C:-${KW_X:-3}}
command -v dt_keep > /dev/null && dt_keep KW_A KW_B \\
	KW_C
KW_FREE=1
fn kw_set(v) {
	KW_A=$v
}
fn kw_good(v) {
	dt_set KW_B "$v"
}
fn kw_theme(v) {
	DT_WALL=$v
}
fn kw_own(v) {
	local KW_C=$v
	KW_FREE=$v
	read -r KW_C <<< "$v"
}
fn kw_late(v) {
	read -r KW_C <<< "$v"
}
''')
kd = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "hostaudit.py"), "--root", kfix,
                     "--detail", "apps/kw"], cwd=ROOT, env=env, capture_output=True, text=True)
said = sorted(l.split("change:writes a kept setting:", 1)[1] for l in kd.stdout.splitlines()
              if "change:writes a kept setting:" in l)
want = ["DT_WALL: kw.hibr:14 (kw_theme)", "KW_A: kw.hibr:8 (kw_set)", "KW_C: kw.hibr:22 (kw_late)"]
if said != want:
    fails.append("FAIL tools/hostaudit.py's kept-setting rule named %s in its fixture, where %s was wanted: %s"
                 % (said, want, (kd.stdout + kd.stderr).strip()[-300:]))
subprocess.run(["rm", "-rf", kfix])
# The frame-path poll rule (Gitea #654), against fixture apps of its own,
# in Video 1.11.1's shape: the root asks for a frame on a condition of its
# own and calls a function that polls an engine tab and asks for none --
# named; the same with a dt_want in the poller, a helper polled from a
# poller that asks, a root that asks on every way out, and a timed read on
# a descriptor the app watches are not; nor is a web poll in an app that
# watches the engine's pipe from opening a window, where one that watches
# it only once a frame path has come to it (as Video did) is named.
pfix = tempfile.mkdtemp(prefix="hibr-pollrule-")
os.makedirs(os.path.join(pfix, "apps"))
with open(os.path.join(pfix, "apps", "pw.hibr"), "w") as o:
    o.write('''app pw "frame-path poll rule fixture" 1.0
declare -gA PW
dt_app pwa "Polls and waits"
dt_app pwb "Polls and asks"
dt_app pwc "Asks every way"
fn pwa_draw(int id, int h, int w, int row, int col) {
	if [ -n "${PW[$id]["searching"]}" ]; then
		pw_poll "$id"
	fi
	[ "${PW[$id]["view"]}" = play ] && web dirty "${PW[$id]["t"]}" && dt_want 1
}
fn pw_poll(int id) {
	web loading "${PW[$id]["t"]}" && return 0
	PW[$id]["searching"]=
}
fn pwb_draw(int id, int h, int w, int row, int col) {
	[ -n "${PW[$id]["searching"]}" ] && pw_ask "$id"
}
fn pw_ask(int id) {
	pw_get "$id"
	[ -n "${PW[$id]["searching"]}" ] && dt_want 300
}
fn pw_get(int id) {
	PW[$id]["a"] := web evget "${PW[$id]["t"]}" 1
}
fn pwc_draw(int id, int h, int w, int row, int col) {
	pw_get "$id"
	if [ -n "${PW[$id]["searching"]}" ]; then
		dt_want 300
	else
		dt_want 2000
	fi
}
''')
with open(os.path.join(pfix, "apps", "pf.hibr"), "w") as o:
    o.write('''app pf "frame-path poll rule fixture, a watched descriptor" 1.0
dt_app pf "Reads what it watches"
fn pf_open(int id, arg = "") {
	exec {PF_FD}< /dev/null
	console watch "$PF_FD"
}
fn pf_idle(int id) {
	local l
	while read -r -t 0 -u "$PF_FD"; do read -r -u "$PF_FD" l || break; done
}
''')
with open(os.path.join(pfix, "apps", "pe.hibr"), "w") as o:
    o.write('''app pe "frame-path poll rule fixture, the engine's pipe" 1.0
dt_app pe "Watches the pipe from its opening"
fn pe_open(int id, arg = "") {
	pe_watch
}
fn pe_watch() {
	local fd
	fd := web fd
	console watch "$fd"
}
fn pe_draw(int id, int h, int w, int row, int col) {
	web loading t1 && return 0
}
''')
with open(os.path.join(pfix, "apps", "pg.hibr"), "w") as o:
    o.write('''app pg "frame-path poll rule fixture, the pipe watched once drawn" 1.0
dt_app pg "Watches the pipe once drawn"
fn pg_draw(int id, int h, int w, int row, int col) {
	pg_tick
	web loading t2 && return 0
}
fn pg_tick() {
	local fd
	fd := web fd
	console watch "$fd"
}
''')
pd = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "hostaudit.py"), "--root", pfix, "--polls"],
                    cwd=ROOT, env=env, capture_output=True, text=True)
psaid = [l.strip().split("  ")[0].rsplit("/", 1)[-1] + " " + l.split("reached from ", 1)[1].split(",")[0]
         for l in pd.stdout.splitlines() if "reached from" in l]
pwant = ["pg.hibr:5 pg_draw", "pw.hibr:13 pwa_draw > pw_poll"]
if psaid != pwant:
    fails.append("FAIL tools/hostaudit.py's frame-path poll rule named %s in its fixture, where %s was wanted: %s"
                 % (psaid, pwant, (pd.stdout + pd.stderr).strip()[-300:]))
subprocess.run(["rm", "-rf", pfix])
passed = 0
for l in out.splitlines():
    if l.endswith("failed") and " passed, " in l:
        passed = int(l.split()[0])
if calls.returncode and not fails:
    fails.append("FAIL tools/appcalls.py --check exited %d: %s" % (calls.returncode, out.strip()[-300:]))
for l in fails:
    print(l if l.startswith("FAIL") else "FAIL " + l)
print("\n%d passed, %d failed" % (passed + (state.returncode == 0) + (said == want) + (psaid == pwant), len(fails)))
sys.exit(1 if fails else 0)
