#!/usr/bin/env python3
"""Nothing an app does can stop the desktop: ADR 0050's definition of done.

The owner, 2026-11-17: "nothing should be able to ever affect the stability
of the desktop". Every installable runs inside the desktop's one process
today, so an app that waits stops every window -- the Video Player held the
owner's desktop 8 s on an engine call, the Browser 22 s. This suite was the
target isolation was built against, and failed by design until the release
that runs every installable in a process of its own (ADR 0050, Decision 8):
both apps here are installed in a folder the desktop scans, so each is read
by the desktop and run in a process of its own, with no switch.

Each case opens a good app beside a bad one. The good one shows the last key
it was given; the case focuses it and types, and the key must be on screen
within half a second -- a frame or two, never the bad app's time -- and the
desktop's log must still name the bad app. Three ways to be bad, each a
real one:

  sleep    its _draw sleeps 3 s, every time it is drawn
  spin     its _key burns the processor for 3 s
  block    its _draw waits 3 s in a builtin, as an engine call that is
           never answered does (`read -t` on a pipe nobody writes)
"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from screen import Term, check, report, load, tree, scratch, expect, press, release
import slow

MOD = tree("build/mods/console.so")
WM = tree("programs/desktop/desktop.hibr")

GOOD = ('declare -gA GD\n'
        'fn gd_draw(int id, int h, int w, int row, int col) {\n'
        '    console put -p "w$id" 1 1 "got: ${GD[$id]["k"]:-none}"\n'
        '}\n'
        'fn gd_key(int id, key) {\n'
        '    GD[$id]["k"]=$key\n'
        '    return 0\n'
        '}\n'
        'dt_app gd "Good" 6 30\n')

BAD = {
    "sleep": ('fn bd_draw(int id, int h, int w, int row, int col) {\n'
              '    console put -p "w$id" 1 1 "bad"\n'
              '    sleep 3\n'
              '}\n'),
    "spin": ('fn bd_draw(int id, int h, int w, int row, int col) {\n'
             '    console put -p "w$id" 1 1 "bad"\n'
             '}\n'
             'fn bd_key(int id, key) {\n'
             '    local t=$((${EPOCHREALTIME/./} + 3000000))\n'
             '    while [ "${EPOCHREALTIME/./}" -lt "$t" ]; do :; done\n'
             '    return 0\n'
             '}\n'),
    "block": ('declare -g BD_FIFO=%s\n'
              'fn bd_draw(int id, int h, int w, int row, int col) {\n'
              '    console put -p "w$id" 1 1 "bad"\n'
              '    local l\n'
              '    read -t 3 l <> "$BD_FIFO"\n'
              '}\n'),
}


def case(name):
    fifo = scratch("isolation-fifo")
    if name == "block":
        if os.path.exists(fifo):
            os.unlink(fifo)
        os.mkfifo(fifo)
    body = BAD[name] % fifo if name == "block" else BAD[name]
    p = scratch("isolation-%s.hibr" % name)
    # Both apps are installed, in a folder the desktop scans, so each runs
    # in a process of its own as every installable does (ADR 0050,
    # Decision 8): read by the desktop, never run in it.
    d = scratch("isolation-apps-%s" % name)
    os.makedirs(d, exist_ok=True)
    bf = os.path.join(d, "bad.hibr")
    gf = os.path.join(d, "good.hibr")
    open(bf, "w").write("%sdt_app bd \"Bad\" 6 30\n" % body)
    open(gf, "w").write(GOOD)
    open(p, "w").write("%s. %s\nDT_APPDIRS+=(%s)\ndt_apps\ndt_open\n"
                       "dt_new \"Bad\" 6 30 2 2 bd\ndt_new \"Good\" 6 30 2 40 gd\n"
                       "dt_run\ndt_close\n" % (load(MOD), WM, d))
    expect(r"(held|slow): (win|input):bd")
    # And a test session's marker given without the frame the bad app owes,
    # which the desktop logs: the same stall, named.
    expect(r"test idle: (no frame of w\d+ of bd |\w+ \d+ of bd asked)")
    t = Term(p, env={"DT_HOLDMS": str(int(150 * slow.wall())), "DT_HOLDBY": "wall"}, rows=24, cols=80, settle=1.0)
    if name == "spin":
        # Its key is the input it spins on, so its own window reaches the
        # screen three seconds after that key: late, by design, as
        # hostfail's hanger is -- and named in the log as late.
        expect(r"^late: bd's window reached the screen \d+ ms after the person's input")
        # The bad app has the focus first and is handed a key, which is
        # what starts its spin; the good one is clicked straight after.
        # Waited for, not looked for once: an app in a process of its own
        # takes a moment to start, and a key sent before its window is
        # there goes to whatever has the focus instead -- the good app.
        bad = t.until("bad", tries=60, step=0.1).find("bad")
        if bad:
            t.send(press(bad[0], bad[1]) + release(bad[0], bad[1]), settle=0, collect=0)
        t.send(b"s", settle=0, collect=0)
    # Waited for, as the bad one is: each app's own process takes a moment
    # to start and draw.
    good = t.until("got:", tries=60, step=0.1).find("got:")
    sent = time.time()
    if good:
        t.send(press(good[0], good[1]) + release(good[0], good[1]) + b"x",
               settle=0, collect=0)
    sc = t.until("got: x", tries=50, step=0.05)
    took = time.time() - sent
    shown = sc.find("got: x") is not None
    asked = 0.5 * slow.now()
    time.sleep(3.5)
    t.collect(0.3)
    # The bad app has to have run at all, or every check above passes for
    # nothing: a window with no app behind it is an empty box that stops
    # nobody (the ADR 0050 prototype's first run was exactly that).
    drew = t.screen().find("bad") is not None
    if os.environ.get("DUMPLOG"):
        print("".join(l for l in open(t.log, errors="replace") if os.environ["DUMPLOG"] == "all" or "bd" in l or "held" in l or "slow" in l))
    named = [l for l in open(t.log, errors="replace")
             if ":bd" in l and ("held:" in l or "slow:" in l)]
    t.quit(b"q", 1.0)
    for f in (p, fifo, bf, gf):
        if os.path.exists(f):
            os.unlink(f)
    os.rmdir(d)
    check("%s: beside an app that %s, another window answers a key within "
          "half a second" % (name, {"sleep": "sleeps in its draw",
                                    "spin": "spins in its key handler",
                                    "block": "blocks in a builtin"}[name]),
          shown and took < asked, (round(took, 2), round(asked, 2), sc))
    check("%s: and the log still names the bad app" % name, len(named) >= 1, named)
    check("%s: and the bad app ran -- its window drew" % name, drew, t.screen())


for n in os.environ.get("CASES", "sleep spin block").split():
    case(n)
report(10)
