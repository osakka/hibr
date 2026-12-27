#!/usr/bin/env python3
"""Run every suite at once, one per core, and say how each went.

    python3 tests/all.py [suite...]      # default: all of them

tests/run.sh and every pty suite are independent -- each pty run has its own
terminal, its own XDG directories and its own hold sockets -- and each spends
nearly all its time waiting on the program it drives, so they run side by
side. A suite's full output goes to build/test-logs/<suite>.log -- with V=1
unless the environment says otherwise, so a check that fails leaves the
screen it failed on in its log rather than only its name. What is printed
here is one line each, and the failures.

A suite that failed is run once more when the rest are done, with nothing beside
it: most of what fails on a busy machine is a check that waited too short a time,
and by hand that is what one would do. What fails again is a failure. What does
not is named under "alone", which is no failure and no secret either: a check seen
there twice waits for a time where it should wait for the thing. More than
HIBR_AGAIN suites failing, 12 by default, is no matter of time, and none is run
again; 0 never does. The first log is kept as <suite>.first.log.

Exits non-zero if a suite failed twice, or was not run again.
"""
import os
import re
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LOGS = (os.environ.get("HIBR_TESTLOGS")
        or os.path.join(ROOT, "build", "test-logs"))
# A failing check prints the screen it failed on only when V is set, and a
# gate runs unattended -- so a one-off failure in 0.99.148's own gate left
# nothing but its name in the log, and the screen that named the cause had
# to be re-found by reproducing it (Gitea #182). The dump is printed only
# beside a FAIL, so this costs nothing on a pass; V= in the environment
# still turns it off.
ENV = dict(os.environ)
ENV.setdefault("V", "1")
# One locale for every suite, as run.sh sets for itself: a gate started from
# a service or an agent has LANG=C, where bash and awk count bytes.
# The character type alone: the desktop shows an LC_ALL as overriding the rest.
if subprocess.run(["locale", "charmap"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                  text=True).stdout.strip() != "UTF-8":
    ENV.pop("LC_ALL", None)
    ENV["LC_CTYPE"] = "C.UTF-8"
# The shell's own variables from whoever started the gate are not the
# suites': each sets what it needs, and one inherited is a module found
# that should be gone, or a suite talking to the owner's held desktop
# (Gitea #253, #180).
for _v in ("HIBR_MODPATH", "HIBR_MODULES", "HIBR_HOLD", "HIBR_HOLDCOPY",
           "HIBR_SYSDIR"):
    ENV.pop(_v, None)
SUITES = ["inspect_symbols", "inspect_records", "inspect_spans", "inspect_vars", "run.sh", "desktop_basics", "desktop_windows", "desktop_pictures", "desktop_session", "apps_panel", "apps_panes", "apps_reach", "apps_office", "apps_write", "apps_core", "apps_more", "most", "hvi", "console", "cat",
          "mon", "mtr", "editor", "term_diff", "uifuzz", "strictvars", "deps", "appcalls", "scopes",
          "md_spec", "html_tree", "mail", "mailapp", "contacts", "contactscmd", "calapp", "pim", "pim_rrule", "web", "dav", "fetch", "webserve", "pgmod", "media", "sound", "net", "bt",
          "uni_bidi", "uni_shape", "hcal_icu", "salat_adhan", "vault", "sixel", "kitgfx", "holdpix", "dmabuf", "frames", "holdrenew", "holdseam", "hostpix", "holdlock", "native", "rtchan", "onset", "stale", "audience", "cellwire", "appseam", "inputlat", "archive", "mermaid", "pdfapp",
          "appmgr", "menuedit", "shots", "contain", "archives", "traymod", "upgrade", "saverload", "superdrag", "hoverwant", "hosted", "hostfail", "hostmenus", "hostkinds", "hostparts", "hostedit", "hostconv", "hostfield", "regread", "zygote", "isolation", "widgetroles",
          "keepawake", "natscale", "glyphsets", "launcher"]


def one(name):
    """Run one suite; its name, whether it passed, its summary, and time."""
    cmd = ([os.path.join(HERE, "run.sh")] if name == "run.sh"
           else [sys.executable, "-u", os.path.join(HERE, name + ".py")])
    env = ENV
    if ENV.get("HIBR_CENSUSDIR"):
        env = dict(ENV, HIBR_CENSUS=os.path.join(ENV["HIBR_CENSUSDIR"],
                                                 name + ".log"))
    t = time.time()
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, env=env)
    out = p.stdout + p.stderr
    open(os.path.join(LOGS, name + ".log"), "w").write(out)
    # Its exit status beside it: a suite that exits 0 ran to the end
    # whatever its last line says, which is what covmap asks (the inspect
    # suites end "9 symbol limit cases passed" and "OK", not a count).
    open(os.path.join(LOGS, name + ".exit"), "w").write("%d\n" % p.returncode)
    lines = out.splitlines()
    summary = next((l for l in reversed(lines) if "passed" in l), "no summary")
    bad = [l for l in lines if l.startswith("FAIL") or l.startswith("failed:")
           or l.startswith("planned") or l.startswith("  ")
           and "passed" not in l and p.returncode]
    return name, p.returncode == 0, summary, bad, time.time() - t


# How a suite says that it, or a check of it, had not what it needs and proved
# nothing: green, and easily taken for a pass on a machine that lost a package.
SKIPPED = re.compile(r"every check skipped|^skip(?:ped)?\b[: ]|\(skipped: ", re.M)
# The suites that may, whatever HIBR_NOSKIP says: their programs are other
# projects', or the kernel's to give.
MAYSKIP = {"web", "vault", "contain"}


def mayskip(name, k):
    """Whether a suite's k skips are allowed: HIBR_NOSKIP may name how many a
    machine cannot help, "net=1 sound=1", as well as saying 1 for none."""
    said = dict(w.split("=", 1) for w in os.environ["HIBR_NOSKIP"].split() if "=" in w)
    return name in MAYSKIP or k <= int(said.get(name, 0))


def skipped(name):
    """How many lines of a suite's log say something was skipped."""
    try:
        return len(SKIPPED.findall(open(os.path.join(LOGS, name + ".log")).read()))
    except OSError:
        return 0


def leftovers():
    """This user's hibr-* entries in /tmp, less the per-user socket folders
    and the suites' own scratch homes, which go when their suite exits."""
    keep = ("hibr-hold-", "hibr-ctl-", "hibr-screen-")
    try:
        names = os.listdir("/tmp")
    except OSError:
        return set()
    out = set()
    for n in names:
        if not n.startswith("hibr-") or n.startswith(keep):
            continue
        # A name carrying the pid of a process still running is that
        # process's, which sweeps it when it exits (screen._sweep): another
        # gate's suite, beside this one -- this run's own have all ended.
        m = re.match(r"^hibr-.*-(\d+)(\.[A-Za-z0-9]+)?$", n)
        if m and os.path.exists("/proc/" + m.group(1)):
            continue
        try:
            if os.lstat(os.path.join("/tmp", n)).st_uid == os.getuid():
                out.add(n)
        except OSError:
            pass
    return out


def main():
    # Ignored by whoever started this, they are ignored in every test below,
    # and a shell cannot trap what it was started with ignored.
    for s in (signal.SIGINT, signal.SIGQUIT):
        if signal.getsignal(s) == signal.SIG_IGN:
            signal.signal(s, signal.SIG_DFL)
    want = sys.argv[1:] or SUITES
    os.makedirs(LOGS, exist_ok=True)
    t = time.time()
    ok = True
    # A run leaves nothing in /tmp (Gitea #359): every suite's temporary
    # files live in its own scratch home, removed when it exits, and one
    # that appears here anyway is a leak to name rather than to let pile up.
    before = leftovers()
    # HIBR_TESTJOBS: how many suites at once, two a core by default. The
    # suites mostly wait (a pty suite alone used 2-64% of a core), so twice
    # the cores finished every suite in 1342 s where one a core took over
    # 2000 (2026-12-05); the checks that failed under it waited a fixed time.
    jobs = (int(os.environ.get("HIBR_TESTJOBS") or 0) or
            2 * (os.cpu_count() or 2))
    failed = {}
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for name, good, summary, bad, took in pool.map(one, want):
            if not good:
                failed[name] = bad
            print("%-10s %-4s %-28s %5.0fs" % (name, "ok" if good else "FAIL",
                                             summary, took))
            for l in bad:
                print("    " + l)
    if failed and len(failed) > int(os.environ.get("HIBR_AGAIN") or 12):
        ok = False
    for name in failed if ok else ():
        os.replace(os.path.join(LOGS, name + ".log"),
                   os.path.join(LOGS, name + ".first.log"))
        _, good, summary, bad, took = one(name)
        print("%-10s %-4s %-28s %5.0fs" % (name, "alone" if good else "FAIL",
                                         summary + ", alone", took), flush=True)
        if good:
            print("    passed alone, not beside the others:")
        ok = ok and good
        for l in failed[name] if good else bad:
            print("    " + (l.replace("FAIL", "alone:", 1) if good else l))
    left = sorted(leftovers() - before)
    if left:
        ok = False
        print("leftover   FAIL %d new in /tmp: %s" % (len(left), " ".join(left[:8])
                                                   + (" ..." if len(left) > 8 else "")))
    short = [(n, k) for n, k in ((n, skipped(n)) for n in want) if k]
    if short:
        print("skipped    " + ", ".join("%s (%d)" % s for s in short))
    # HIBR_NOSKIP=1, for a machine that is to have everything: a skip fails.
    if os.environ.get("HIBR_NOSKIP") and [n for n, k in short if not mayskip(n, k)]:
        ok = False
        print("skipped    FAIL: something this machine should have is missing")
    print("all: %s in %.0fs; logs in %s" % ("ok" if ok else "FAILED",
                                            time.time() - t, LOGS))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
