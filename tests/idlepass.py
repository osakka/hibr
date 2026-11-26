#!/usr/bin/env python3
"""What one idle pass of dt_run costs, counted in instructions, never timed
(ADR 0050, Decision 8: inert prototype code once cost 135 us a pass and
nothing noticed for two releases) -- and what each resident app process
costs at rest beside it.

    python3 tests/idlepass.py            # the check
    IP_RUNS=3 python3 tests/idlepass.py  # and say each run's figures
    IP_SLOW=37 python3 tests/idlepass.py # the check's own test: must fail

The real dt_run, on a pty, with this tree's installables loaded as a
session loads them (so a ticker an installable registers runs where it
runs: in the desktop for the platform's, in a resident process of its own
for everything else), under callgrind with instrumentation off. A ticker of
the test's own asks for the next pass a millisecond on (dt_want 1) and
waits for the session to settle -- nothing launching, no resident still
to start, no view still owed its first frame, no input unanswered -- and
then for the test, which turns callgrind's counting on; it counts N passes
from there and ends the desktop. What was counted, divided by N, is one
idle pass: a wake with nothing to read, a frame with nothing changed
(DT_TERMMS 0, so every wake draws and none is held back by the clock), the
periodic calls and the tickers. The first version counted from the start
and subtracted two runs, which cancelled startup only while startup was
quick: since the flip (ADR 0050) the residents start one at a time, each
as the last says hello, and under callgrind that spilled into the counted
passes -- 24 M a pass, where a settled session counts 16.4 M.

The bound is per resident, as the owner chose (2026-11-26): BASE, today's
bound -- the pass before the flip -- plus PER for each resident
process the desktop has (one an installable's file makes resident with a
ticker at its top level, DT_RTRESIDENT, started by dt_rvresidents) -- R is
read from the desktop at the end of the run. BASE and PER were measured
the same way, settled, and are written below with what they were measured
on. A resident's own
work is its own process's, which callgrind does not see (the zygote runs
the plain shell): each resident's processor time over the counted window
is read from /proc and said beside the count, and the processes the
desktop has at the end are checked against those it had when counting
began, so a window that was not at rest fails rather than passes.

Run it alone, never beside other suites: a slower pass meets more of what
the clock sets off. So it is not in tests/all.py's parallel run; a gate
runs it after the others, as the sanitizer gate runs alone.
"""
import glob, os, re, shutil, statistics, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen
from screen import Term, check, report, load, tree, scratch

N = 40
# Instructions per idle pass, settled and counted from rest (2026-11-26).
# BASE is today's bound: 0.99.559, the release before the flip, every
# installable in the desktop's own process, counts 12,316,941 and 12,339,548
# a pass with this tree's installables; with half the 100 us slowdown in
# MUTATE (37 turns, 0.5 M to 0.8 M), 12.6 M. PER is what each resident process
# adds to the desktop's own pass since the flip: this tree at the flip
# (3fc14a40 and fam-perf's fixes) counts 16,325,437, 16,093,961 and
# 16,099,282 with 8 resident processes, a median 3.8 M over 0.99.559; the
# 100 us slowdown (IP_SLOW=37) counts 16,600,376. PER puts the bound half
# that slowdown over the median, as BASE is: 0.47 M a resident, 16.36 M
# here, which the slowdown fails
# by 0.24 M. Scratch residents whose only work is a once-a-second timer add
# less -- 7.41 M with none, 7.98 M with one, 7.98 M with two, 8.20 M with
# three: most of a resident's share is the view it draws in (a strip
# module's: 4.6 M of the tree's pass is the strip, against 3.05 M
# in-process at 0.99.559), not its timer. Each resident's own processor
# time over the window read under 0.2% of a core (one clock tick). A
# deliberate rise raises them in the commit that adds the cost, said there.
BASE = int(os.environ.get("IP_BASE") or 12600000)
PER = int(os.environ.get("IP_PER") or 470000)
TICK = os.sysconf("SC_CLK_TCK")
MUTATE = 'local ip_mut=0; while [ "$ip_mut" -lt "${IP_SLOW:-0}" ]; do ip_mut=$((ip_mut + 1)); done'

MOD = tree("build/mods/console.so")
WM = tree("programs/desktop/desktop.hibr")
D = tree("programs/desktop")


def residents(k):
    """k scratch residents, each a file with a ticker at its top level that
    asks for the next tick a second on: the resident with a timer the bound
    is per."""
    fs = []
    for i in range(k):
        f = scratch("idlepass-res%d.hibr" % i)
        open(f, "w").write(
            'command -v dt_app > /dev/null && dt_app ipr%d "Resident %d" 6 30\n'
            'ipr%d_tick() { dt_want 1000; return 0; }\n'
            'command -v dt_ticker > /dev/null && dt_ticker ipr%d_tick\n' % (i, i, i, i))
        fs.append(f)
    return fs


def session(what, mark):
    """The session: the tree's installables (what is None) or what scratch
    residents, then the ticker that waits for rest and the test's go."""
    p = scratch("idlepass.hibr")
    if what is None:
        body = ('d=%s\nDT_APPDIRS=("$d/apps"); dt_apps\nDT_SYSDIRS=("$d/system"); dt_sysapps\n'
                'DT_BARDIRS=("$d/menubar"); dt_menubar\nCP_PANEDIRS=("$d/control-panel"); cp_panes\n'
                'CS_MODDIRS=("$d/control-strip"); cs_modules\n' % D)
    else:
        body = "".join("dt_regload %s\n" % f for f in what)
    open(p, "w").write(r'''%s. %s
dt_open
%sDT_TERMMS=0
# Under callgrind /proc/$$/exe is valgrind's own tool, so the update check
# would find a new hibr and put up a note whose life, by the clock, spans a
# load-dependent number of passes. Its once-a-minute look is put an hour off;
# what it costs a pass -- a comparison and a want -- stays in.
DT_UPDT=$EPOCHSECONDS
DT_UPMS=3600000
# Under callgrind everything is fifty times slower: no callback is a stall.
DT_SLOWMS=3600000
DT_HOLDMS=3600000
IP_N=-1
IP_REST=0
# The processes the desktop has, "pid ticks who" a line: the processor
# time each has had, in clock ticks, read here while every one is alive.
ip_procs() {
	local c l p
	local -a f

	for c in "${!DT_RTCPID[@]}"; do
		p=${DT_RTCPID[$c]}
		l=
		read -r l 2> /dev/null < "/proc/$p/stat"
		l=${l##*) }
		read -ra f <<< "$l"
		echo "$p $((${f[11]:-0} + ${f[12]:-0})) ${DT_RTC[$c]-?}"
	done
}
ip_tick() {
	%s
	dt_want 1
	if [ "$IP_N" -ge 0 ]; then
		IP_N=$((IP_N + 1))
		[ "$IP_N" -lt %d ] && return 0
		ip_procs > %s.after
		echo "${#DT_RTRESIDENT[@]}" > %s.res
		DT_QUIT=1
		return 0
	fi
	# At rest: nothing launching, no resident still to start, no view
	# owed its first frame, nothing asked and unanswered -- five passes
	# running -- then the test is told, and counting starts at its go.
	if [ -f %s.go ]; then
		ip_procs > %s.before
		IP_N=0
		return 0
	fi
	if [ "${#DT_RTLAUNCH[@]}${#DT_RVRESQ[@]}${#DT_RVOWE[@]}${#DT_RVASK[@]}" = 0000 ]; then
		IP_REST=$((IP_REST + 1))
	else
		IP_REST=0
	fi
	[ "$IP_REST" = 5 ] && echo "$$" > %s.rest
	return 0
}
dt_ticker ip_tick
dt_run
dt_close
''' % (load(MOD), WM, body, MUTATE, N, mark, mark, mark, mark, mark))
    return p


def measure(what):
    """One settled window of N passes: the desktop's instructions a pass,
    the residents it has, and each process's own processor time over the
    window (percent of a core), or the reason there is none."""
    mark = scratch("idlepass-mark")
    out = scratch("idlepass.cg")
    logf = scratch("idlepass.vg")
    wrap = scratch("idlepass-wrap")
    for f in glob.glob(out + ".*") + glob.glob(mark + ".*") + [logf]:
        if os.path.exists(f):
            os.unlink(f)
    open(wrap, "w").write('#!/bin/sh\nexec valgrind --tool=callgrind --instr-atstart=no --log-file=%s '
                          '--callgrind-out-file=%s.%%p %s "$@"\n' % (logf, out, screen.HIBR))
    os.chmod(wrap, 0o755)
    real, screen.HIBR = screen.HIBR, wrap
    p = session(what, mark)
    try:
        t = Term(p, rows=40, cols=120, settle=1.0, env={"DT_BARTIME": "12:00"})
    finally:
        screen.HIBR = real
    res = {"why": None}
    deadline = time.time() + 600
    while time.time() < deadline and not os.path.exists(mark + ".rest"):
        t.collect(0.5)
    if not os.path.exists(mark + ".rest"):
        res["why"] = "the session never came to rest in 600 s"
    else:
        pid = open(mark + ".rest").read().strip()
        r = subprocess.run(["callgrind_control", "-i", "on", pid], capture_output=True, text=True)
        if r.returncode != 0:
            res["why"] = "callgrind_control: " + (r.stdout + r.stderr)[-200:]
        open(mark + ".go", "w").close()
        while time.time() < deadline and not os.path.exists(mark + ".before"):
            t.collect(0.1)
        t0 = time.time()
        t.wait(900)
        secs = time.time() - t0

        def procs(f):
            out = {}
            for l in (open(f).read().splitlines() if os.path.exists(f) else []):
                pid_, tk, who = l.split(None, 2)
                out[pid_] = (who, int(tk))
            return out
        before, after = procs(mark + ".before"), procs(mark + ".after")
        res["procs"] = {os.path.basename(who): round(100.0 * (after[p_][1] - a) / TICK / secs, 2)
                        for p_, (who, a) in before.items() if p_ in after}
        res["window_s"] = round(secs, 1)
        res["same"] = sorted(before) == sorted(after)
        res["residents"] = int(open(mark + ".res").read()) if os.path.exists(mark + ".res") else None
    t.close()
    mine = "%s.%d" % (out, t.pid)
    m = re.search(r"^summary:\s*(\d+)", open(mine).read(), re.M) if os.path.exists(mine) else None
    res["per"] = int(m.group(1)) // N if m else None
    for f in glob.glob(out + ".*") + glob.glob(mark + ".*") + [p, wrap, logf]:
        if os.path.exists(f):
            os.unlink(f)
    return res


if os.environ.get("ASAN_OPTIONS"):
    # A sanitizer build's instructions describe nothing a desktop runs, and
    # valgrind cannot run it: what is checked is that the passes run.
    p = session(None, scratch("idlepass-mark"))
    t = Term(p, rows=40, cols=120, settle=1.0, env={"DT_BARTIME": "12:00"})
    open(scratch("idlepass-mark") + ".go", "w").close()
    t.wait(600)
    t.close()
    for f in glob.glob(scratch("idlepass-mark") + ".*") + [p]:
        os.unlink(f)
    check("under the sanitizers the desktop starts with the tree loaded and runs its idle passes "
          "to its own end", t.exited and t.status == 0, t.status)
    report(2)
    sys.exit(0)
have = shutil.which("valgrind") and shutil.which("callgrind_control")
check("valgrind and callgrind_control are here to count the instructions (the check never skips)",
      have, "no valgrind on PATH")
# Every installable's registrations are read from its file once and kept by
# path (dt_regread's cache): a desktop with the plain shell reads them first.
if have:
    mk = scratch("idlepass-warm")
    p = session(None, mk)
    t = Term(p, rows=40, cols=120, settle=1.0, env={"DT_BARTIME": "12:00"})
    open(mk + ".go", "w").close()
    t.wait(300)
    t.close()
    for f in glob.glob(mk + ".*") + [p]:
        os.unlink(f)
# IP_RES=K measures K scratch residents instead of the tree: how a timer's
# own share of PER was found.
k = os.environ.get("IP_RES")
fs = residents(int(k)) if k is not None else None
runs = [measure(fs) for _ in range(int(os.environ.get("IP_RUNS", "1")) if have else 0)]
for f in fs or []:
    os.unlink(f)
for r in runs:
    print("idle pass: %s instructions, %s resident processes, a %s s window, its processes the same "
          "at its end: %s; %s" % (r.get("per"), r.get("residents"), r.get("window_s"), r.get("same"),
                                  r["why"] or "each process's own processor time, %% of a core: %s" % (
                                      ", ".join("%s %s" % kv for kv in sorted(r.get("procs", {}).items())) or "none")))
good = [r for r in runs if r["why"] is None and r.get("per") and r.get("same")]
got = int(statistics.median(r["per"] for r in good)) if good else None
res = good[0]["residents"] if good else None
bound = BASE + PER * (res or 0)
check("every run came to rest and kept the same processes while it was counted",
      runs and len(good) == len(runs), [(r["why"], r.get("same")) for r in runs])
check("an idle pass of dt_run costs at most %s + %s for each of its resident processes"
      % (BASE, PER), got is not None and BASE > 0 and got <= bound,
      (got, bound, res, [r.get("per") for r in runs]))
report(4)
