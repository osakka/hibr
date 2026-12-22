#!/usr/bin/env python3
"""Pictures through hold: a held program's bitmaps reaching a real terminal.

    python3 tests/holdpix.py [path-to-hibr]

Measured rather than assumed, which is how this was found: `console gfx`
answered `none 0 0` inside anything `hold` started -- hold's own pty reports
no cell size -- and `dt_autohold` holds every desktop, so pixels had never
once reached a desktop on any terminal (Gitea #103). Both halves are checked
here:

  - the cell size an attaching client's own terminal reports reaches the
    program's pty, so `console gfx` inside a held program names a protocol;
  - a picture the program places reaches the client, whole, at its own
    corner -- hold draws cells from its own emulator, which used to consume
    every sixel and every kitty escape and draw nothing for either, the OSC
    52 trap again;
  - a client that joins afterwards gets the pictures with its first frame;
  - a client at an offset in the session's own space gets them translated;
  - text drawn through a picture takes it away again;
  - a client whose terminal says nothing about pixels gets blocks, and no
    bitmap is sent to it at all.

The control, as with OSC 52, is the unheld run of the same script: the
sixel suite and the kitty suite are that control, and they pass.
"""
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen as sx
from screen import Term, check, report, load

if len(sys.argv) > 1:
    sx.HIBR = os.path.abspath(sys.argv[1])
D = tempfile.mkdtemp(prefix="hibr-holdpix-")
LOG = os.path.join(D, "inner.log")
CELL = (8, 16)
# Everything here is several times slower under the sanitizers -- two
# sanitizer-built hibrs and a sanitizer-built emulator between them -- so the
# held program has to stay alive several times longer, or it closes its own
# console while the checks are still watching and the screen model is reset
# by the repaint that follows.
SLOW = 4 if os.environ.get("ASAN_OPTIONS") else 1


def png(name, w, h, f):
    """A PNG of w by h, each pixel from f(x, y) -- no library either side."""
    raw = b"".join(b"\x00" + bytes(v for x in range(w) for v in f(x, y))
                   for y in range(h))

    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    path = os.path.join(D, name)
    open(path, "wb").write(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b""))
    return path


GRAD = png("grad.png", 48, 48, lambda x, y: (x * 5 % 256, y * 5 % 256, 90))


NAMED = [0]


def name():
    """A session name nobody else in this suite will use. A name reused
    across runs races its own clean-up: `hold kill` returns before the
    program has gone, and the next `hold new` is told the name is taken --
    which then reads as an attach finding no session at all."""
    NAMED[0] += 1
    return "p%d" % NAMED[0]


def kill(nm):
    """End the session, in this suite's own TMPDIR -- which is where the
    sessions live, so a kill that forgets it ends nothing."""
    os.system("TMPDIR=%s %s -c 'need hold; hold kill %s' > /dev/null 2>&1"
              % (D, sx.HIBR, nm))


def inner(body, settle=12000, nm="p"):
    """A held program: open the display, wait until a client has attached and
    said what its cells measure, then do as it is told.

    Waiting for the answer rather than for the clock: a program `hold` starts
    has no client at all for its first moment, and under a full parallel run
    an attach that takes a quarter of a second alone takes several. A fixed
    wait here passed alone and failed three checks in all.py, which is what a
    load-dependent timing assumption looks like. settle bounds the wait; it
    is not spent."""
    p = os.path.join(D, "pic%s.hibr" % nm)
    open(p, "w").write(
        load("console", "img")
        + "console open\n"
        + "i=0\n"
        + "while [ $i -lt %d ]; do\n" % max(1, settle // 100)
        + "  g := console gfx\n"
        + "  case $g in none*) ;; *) break ;; esac\n"
        + "  console key 100 > /dev/null\n"
        + "  i=$((i + 1))\n"
        + "done\n"
        + "g := console gfx\n"
        + 'echo "gfx $g" >> ' + LOG + "\n"
        + "console pen '#ffffff' '#000000'\n"
        + body
        # Waiting in a loop, not in one long call: `console key` returns on a
        # resize as well as on a key, and a second display joining resizes
        # the session -- a single wait would end here and the program would
        # exit the moment anyone else attached, which reads as hold dropping
        # the session.
        + "i=0\nwhile [ $i -lt %d ]; do console key 1000 > /dev/null; " % (12 * SLOW)
        + "i=$((i + 1)); done\n"
        + "console close\n")
    return p


def run(body, attach="hold attach %s\n", cell=CELL, settle=12000, wait=40,
        gfx="kitty", until="HELD", bg=None, caps=None, term=None, rows=24,
        cols=60, pics=0):
    """Hold that program, attach to it from a pty that says what a cell
    measures, and give back the client's own screen. HIBR_GFX stands in for
    the terminal's own name, which the harness scrubs on purpose: the held
    program inherits it through `hold new`, the same as it inherits every
    other variable."""
    nm = name()
    open(LOG, "w").close()
    outer = os.path.join(D, "s%s.hibr" % nm)
    open(outer, "w").write(
        load("hold")
        + 'hold new -d %s "$HIBR" %s\n' % (nm, inner(body, settle, nm))
        + "sleep 0.6\n"
        + (attach % nm if "%s" in attach else attach))
    env = {"TMPDIR": D}
    if gfx is not None:
        env["HIBR_GFX"] = gfx
    if term:
        env["TERM"] = term
    t = Term(outer, rows=rows, cols=cols, settle=1.0, cellw=cell[0],
             cellh=cell[1], env=env, bg=bg, caps=caps)
    for _ in range(wait):
        t.collect(0.25)
        if until in t.text:
            break
    t.collect(1.0)
    # A picture that is megabytes takes longer than the text beside it to
    # come through, so a check that wants pictures waits for them, bounded.
    # `pics` is a count, or a test given the screen: the model counts a
    # picture from its first chunk, so one that is megabytes is there long
    # before all of it is.
    want = pics if callable(pics) else (lambda s: len(s.images) >= pics)
    for _ in range(wait if pics else 0):
        if want(t.screen()):
            break
        t.collect(0.25)
    sc = t.screen()
    t.quit(None, 0.5)
    kill(nm)
    log = open(LOG).read()
    return sc, log


PIC = ("console put 0 0 'HELD PICTURE HERE'\n"
       "img draw %s 2 2 6 12 -m pixels\n"
       "console flush\n" % GRAD)

sc, log = run(PIC)
check("a held program is told what a cell measures, so it has a protocol",
      "gfx kitty 8 16" in log or "gfx sixel 8 16" in log, log)
check("and the picture reaches the attached client, at its own corner",
      len(sc.images) == 1 and sc.images[0][:2] == (2, 2), (sc.images, log))
check("whole, every chunk of it",
      len(sc.images) == 1 and sc.images[0][2] == (96 * 96 * 3 + 2) // 3 * 4,
      sc.images)
check("with the text around it still text",
      sc.row(0).startswith("HELD PICTURE HERE"), sc.row(0))

# A wallpaper and a full-screen window's picture start at the same corner,
# on two layers, and hold's emulator kept one picture per corner whatever
# its layer: the window's replaced the wallpaper, hold deleted the wallpaper
# from every display, and the console -- which since 0.99.415 keeps both --
# went on keeping a wallpaper nobody had. The owner's HDMI display went
# black behind a full-screen Boxer and stayed black (0.99.418).
GRADC = png("gradc.png", 48, 48, lambda x, y: (200, x * 5 % 256, y * 5 % 256))
CORNER = ("console put 0 0 'HELD CORNER'\nconsole pane w1 0 0 20 50\n"
          + ("img draw %s 0 0 20 50 -m pixels -u\nimg draw %s 0 0 20 50 -m pixels -p w1\n"
             "console flush\nconsole key 80 > /dev/null\n" % (GRAD, GRADC)) * 3)
sc, log = run(CORNER, pics=2)
cdel = [a for a in sc.apc if "a=d" in a and "d=I" in a]
check("a wallpaper and a window's picture at the same corner both reach a held "
      "display, and hold deletes neither",
      len(sc.images) >= 2 and not cdel, (len(sc.images), cdel, log))

# A picture reaches a held display only as hold's emulator keeps it, and it
# kept at most 4 MB of escapes: a wider one was refused and the display got
# nothing, which is a Browser window in pixels wider than about 160 columns
# arriving as an empty area (Gitea #292). This one is 70 by 260 cells, 2080
# by 1120 pixels, which the console sends as well over 4 MB of escapes, and
# it must arrive, one picture, all of it. Against the old bound nothing
# arrived at all.
BIG = ("console put 0 0 'HELD PICTURE HERE'\n"
       "img draw %s 1 0 70 260 -m pixels\n"
       "console flush\n" % GRAD)
sc, log = run(BIG, rows=72, cols=262, wait=160,
              pics=lambda s: s.images and s.images[0][2] > (4 << 20))
check("a picture past 4 MB reaches the held display whole",
      len(sc.images) == 1 and sc.images[0][2] > (4 << 20),
      ([i[:3] for i in sc.images], log))

# A picture drawn *under* the text -- which is what a wallpaper is, and the
# only user of DP_IMG_UNDER -- reaches a client not at all: measured at
# zero APCs and zero images, for a held desktop and for a bare held program
# alike, and identically with `console imgcomp off`, so it is nothing to do
# with the compression of 0.99.128. Gitea #165 has the measurements. The
# check for it was written here and taken out again rather than shipped
# failing, since what it asserts has apparently never worked; it belongs
# here the day that ticket is understood.

sc, log = run(PIC, gfx="sixel")
check("a sixel goes through the same way",
      len(sc.images) == 1 and sc.images[0][:2] == (2, 2)
      and not [a for a in sc.apc if "a=T" in a],
      (sc.images, sc.apc, log))

# A picture drawn *under* the text is the wallpaper's own path, and it is the
# one that never arrived at all (Gitea #165). The console sends it once, with
# the kitty protocol's `z=-1` -- "below the text, for a picture text is drawn
# over" -- and then keeps it: `cn_image` finds the same picture in the same
# rectangle and only marks it still wanted, so there is no second
# transmission to recover from. The emulator stored `r, c, rows, cols, id`
# and the bytes, discarded the `z`, and `tm_imghit` then dropped the region
# on the first cell written inside it -- which for an under-text picture is
# every frame, since text on top of it is the entire point. So `hold` had
# nothing kept to re-emit: zero images at the client, permanently, which is
# what a wallpaper that is a black rectangle actually is.
#
# The cell written inside it is what makes this fail pre-fix: without the
# `console put`, `tm_imghit` never runs and the picture arrives even on the
# broken code.
UNDER = ("console put 0 0 'HELD PICTURE HERE'\n"
         "img draw %s 2 2 6 12 -m pixels -u\n"
         "console put 3 3 'OVER'\n"
         "console flush\n" % GRAD)

sc, log = run(UNDER, until="OVER")
check("a picture under the text reaches the client with text drawn over it",
      len(sc.images) == 1 and sc.images[0][:2] == (2, 2), (sc.images, log))
check("and that text is still text",
      "OVER" in sc.row(3), (sc.row(3), log))

# And the frame after, which is the state a desktop is actually in. A
# settled wallpaper is not re-drawn: `dt_wallkeep` calls `img keep`, which
# reaches `cn_imgkeep` -- it matches an under-text region by its rectangle,
# marks it still wanted and sends nothing. So the picture the client holds
# has to survive another frame of text being written over it with no
# transmission to repair it, which is the case a fix that only worked on the
# placing frame would still get wrong.
KEEP = (UNDER + "img keep %s 2 2 6 12 -m pixels\n"
                "console put 4 4 'SETTLED'\n"
                "console flush\n" % GRAD)

sc, log = run(KEEP, until="SETTLED")
check("and survives a settled frame that only keeps it, text and all",
      len(sc.images) == 1 and sc.images[0][:2] == (2, 2) and
      "SETTLED" in sc.row(4), (sc.images, sc.row(4), log))

# Sixel is paint, not an object: writing over the cells is what removes it,
# and the console re-paints such a region itself when the cells above it
# change (`image.c`'s retire loop, for an id-less region only). So the flag
# above must not reach it -- a kept sixel would be re-emitted *over* the
# text by hold's renderer, and the text would stop reading. That is the
# failure a later tidy-up would introduce by "finishing" the flag for both
# protocols, and this is the check that refuses it.
sc, log = run(UNDER, gfx="sixel", until="OVER")
check("a sixel under the text is paint, so the text over it still reads",
      "OVER" in sc.row(3), (sc.row(3), [a[:40] for a in sc.apc], log))

# A picture with its own transparency over a pane's cells (0.99.535) -- a
# tray icon on a see-through bar, whose cells are written again under it on
# every frame the bar is drawn. Its layer is above the text (z=1), and the
# emulator used to keep only a picture *below* the text through a cell
# written inside it, so the icon would have been dropped the first time the
# bar was drawn again. It is kept until the console deletes it, as the
# wallpaper is.
ALPHA = os.path.join(D, "alpha.png")
open(ALPHA, "wb").write(
    b"\x89PNG\r\n\x1a\n"
    + struct.pack(">I", 13) + b"IHDR" + struct.pack(">IIBBBBB", 16, 16, 8, 6, 0, 0, 0)
    + struct.pack(">I", zlib.crc32(b"IHDR" + struct.pack(">IIBBBBB", 16, 16, 8, 6, 0, 0, 0)))
    + (lambda z: struct.pack(">I", len(z)) + b"IDAT" + z + struct.pack(">I", zlib.crc32(b"IDAT" + z)))(
        zlib.compress(b"".join(b"\x00" + bytes([250, 250, 250, 128] * 16) for _ in range(16))))
    + struct.pack(">I", 0) + b"IEND" + struct.pack(">I", zlib.crc32(b"IEND")))
OVERBAR = ("console put 0 0 'HELD PICTURE HERE'\n"
           "console pane bar 1 0 1 40\n"
           "console put -p bar 0 0 '%s'\n"
           "img draw %s 0 4 1 2 -m pixels -p bar -a\n"
           "console flush\nconsole key 200 > /dev/null\n"
           "console put -p bar 0 4 'ab'\n"
           "img draw %s 0 4 1 2 -m pixels -p bar -a\n"
           "console put 3 3 'REDRAWN'\n"
           "console flush\n" % (" " * 40, ALPHA, ALPHA))
sc, log = run(OVERBAR, until="REDRAWN")
check("a picture with its own transparency reaches the client, and survives its cells being drawn again",
      [a for a in sc.apc if "a=T" in a and "f=32" in a]
      and not [a for a in sc.apc if "a=d" in a and ("d=I" in a or "d=i" in a)],
      ([a[:60] for a in sc.apc], log))

# A window's picture moved with its window reaches every client as that
# move (Gitea #559): the picture transmitted once, then placed again where
# the pane went, and never deleted or sent again -- each step of a drag used
# to be a new image of up to a megabyte to every display, and a terminal
# that dropped the old one before the new one had arrived showed the
# desktop through the window. Hold may merge two flushes into one snapshot,
# so what is asked holds either way: one transmission, no delete, and the
# picture last placed where the pane ended. The window draws nothing after
# the first frame, as one the desktop leaves alone does not.
DRAG = ("console pane w1 1 1 8 16\n"
        "img draw %s 0 0 6 12 -m pixels -p w1\n"
        "console put 0 0 'DRAG A'\nconsole flush\nconsole key 300 > /dev/null\n"
        "console pane w1 10 30 8 16\nconsole put 0 0 'DRAG B'\n"
        "console flush\nconsole key 300 > /dev/null\n"
        "console pane w1 4 40 8 16\nconsole put 0 0 'DRAGGED'\nconsole flush\n"
        % sx.tree("tests/img-quad.jpg"))
sc, log = run(DRAG, until="DRAGGED")


def key(ctrl, k):
    """One key's value out of a kitty control string."""
    for f in ctrl.lstrip("G").split(","):
        if f.startswith(k + "="):
            return f[len(k) + 1:]
    return None


sent = [a for a in sc.apc if "a=T" in a]
gone = [a for a in sc.apc if "a=d" in a and ("d=I" in a or "d=i" in a)]
check("a window's picture moved with it reaches the client as a move: sent once, "
      "never deleted, last placed where the window went",
      len(sent) == 1 and not gone and sc.kplace and sc.kplace[-1][:2] == (4, 40)
      and key(sc.kplace[-1][2], "i") == key(sent[0], "i"),
      ([a[:70] for a in sc.apc], sc.kplace[-2:], log))

# A picture the text is then drawn through must never be left behind on a
# client's screen. Which of the two a client sees depends on timing that is
# not ours: hold renders snapshots of its emulator rather than the program's
# byte stream, so two flushes a fraction of a second apart can arrive in one
# read -- under the sanitizers they regularly do -- and the picture is then
# dropped before any client ever saw it. So the invariant is the one that
# matters and holds either way: the text is there, and nothing is holding a
# picture that has gone. kitgfx.py checks the targeted delete itself, unheld,
# where the sequence is ours to control.
sc, log = run(PIC + "console put 3 3 'THROUGH'\nconsole flush\n",
              until="THROUGH")
check("text drawn through it leaves no picture behind",
      "THROUGH" in sc.row(3) and
      (not sc.images or any("a=d" in a for a in sc.apc)),
      (sc.row(3), sc.images, [a[:40] for a in sc.apc]))

# A window that moves takes its picture with it: the console drops the region
# at the old corner and places one at the new. A kitty picture stays on a
# terminal until something deletes it, and hold's clients never saw the
# console's own delete -- which left a real desktop covered in the pictures
# of windows that had moved, reported on kitty against 0.99.77. Whether a
# client sees one placement or two is hold's own timing; what must hold
# either way is that it is never left holding the one that has gone.
sc, log = run(PIC + "console key 1200\n"
              # A window moving is the picture placed somewhere else *and*
              # the cells it used to cover drawn through, which is what makes
              # the console drop the old region. Drawing a second picture
              # without disturbing the first is two pictures, and both
              # rightly stay.
              "img draw %s 12 20 6 12 -m pixels\n" % GRAD
              + "console put 3 3 'GONE'\n"
              + "console put 1 0 'MOVED'\nconsole flush\n", until="MOVED")
check("a picture that moves leaves nothing where it was",
      "MOVED" in sc.row(1) and
      (len(sc.images) < 2 or any("a=d" in a for a in sc.apc)),
      (sc.row(1), sc.images, [a[:40] for a in sc.apc]))

sc, log = run(PIC + "console key 700\nconsole flush\n"
              "console key 700\nconsole flush\n"
              "console put 1 0 'SETTLED'\nconsole flush\n", until="SETTLED")
check("a settled frame sends it again no more than the console does",
      len(sc.images) == 1 and "SETTLED" in sc.row(1), (sc.images, sc.row(1)))

# A second display joining has missed the escape that carried the picture:
# it gets every one of them with its own first full frame, which is what the
# generation kept per client is for. Two ptys, because two clients on one
# terminal would be writing over each other.
open(LOG, "w").close()
NM = name()
one = os.path.join(D, "one.hibr")
two = os.path.join(D, "two.hibr")
open(one, "w").write(load("hold")
                     + 'hold new -d %s "$HIBR" %s\n' % (NM, inner(PIC, 12000, NM))
                     + "sleep 0.6\n"
                     + "hold attach -m -n one %s 0 0\n" % NM)
open(two, "w").write(load("hold") + "hold attach -m -n two %s 0 0\n" % NM)
t1 = Term(one, rows=24, cols=60, settle=1.0, cellw=8, cellh=16,
          env={"HIBR_GFX": "kitty", "TMPDIR": D})
for _ in range(24):
    t1.collect(0.25)
    if "HELD" in t1.text:
        break
t2 = Term(two, rows=24, cols=60, settle=1.0, cellw=8, cellh=16,
          env={"HIBR_GFX": "kitty", "TMPDIR": D})
for _ in range(16):
    t2.collect(0.25)
    if "HELD" in t2.text:
        break
t2.collect(1.0)
sc = t2.screen()
t2.quit(None, 0.5)
t1.quit(None, 0.5)
kill(NM)
check("a display that joins afterwards gets the pictures it never saw",
      len(sc.images) == 1 and sc.images[0][:2] == (2, 2) and
      sc.row(0).startswith("HELD PICTURE HERE"), (sc.images, sc.row(0)))

# No cell size will ever arrive here, so the poll above is bounded short
# rather than waiting out its whole budget for an answer that cannot come.
sc, log = run(PIC, cell=(0, 0), settle=800)
check("a client that says nothing about pixels gets blocks, not a bitmap",
      not sc.images and "gfx none 0 0" in log, (sc.images, log))
check("and the blocks are really drawn", "▀" in sc.row(3), repr(sc.row(3)))

# Mouse reporting is another thing the emulator draws nothing for, and so
# another thing hold has to carry: the program writes CSI ? 1002 h into
# hold's own pty, the emulator takes it as a mode change, and unless
# hd_modes sends it on, the client's real terminal never enables reporting
# and every click is discarded -- "the mouse moves but nothing is
# clickable", which reads as the client's bug and is not one. The whole
# chain is four components long and nothing pinned it until Gitea #164
# reported the symptom from a display of its own; measured, hibr's own side
# carries it end to end, so this is the guard for that.
inner2 = os.path.join(D, "mouse.hibr")
open(inner2, "w").write(
    load("console")
    + "console open\nconsole mouse drag\n"
    + "console put 1 1 'HELD MOUSE'\nconsole flush\n"
    + "i=0\nwhile [ $i -lt %d ]; do console key 1000 > /dev/null; "
      "i=$((i + 1)); done\n" % (12 * SLOW)
    + "console close\n")
NM2 = name()
outer2 = os.path.join(D, "mouseout.hibr")
open(outer2, "w").write(
    load("hold")
    + 'hold new -d %s "$HIBR" %s\n' % (NM2, inner2)
    + "sleep 0.8\n"
    + "hold attach %s\n" % NM2)
tm = Term(outer2, rows=24, cols=70, settle=1.0, env={"TMPDIR": D})
for _ in range(30 * SLOW):
    tm.collect(0.25)
    if b"\x1b[?1002h" in tm.out and "HELD MOUSE" in tm.text:
        break
rawm = tm.out
tm.quit(None, 0.6)
kill(NM2)
check("a held program asking for the mouse makes its client enable reporting",
      b"\x1b[?1002h" in rawm and b"\x1b[?1006h" in rawm and "HELD MOUSE" in tm.text,
      (rawm[-200:], tm.text[-120:]))

# What the terminal's own background is has to reach a held display too,
# and it is the held case that matters: every desktop is held, and a cell
# painted exactly that colour is the one cell a picture drawn under the
# text is let through (Gitea #215). The emulator in the middle cannot
# answer a colour query -- it has no colours of its own -- so it passes it
# on, hold sends it to every client, and the reply comes back the way a
# keystroke does. The query at open reaches nobody, since a held program
# has no client for its first moment; the one the attach's own resize asks
# again is what is answered here, which is the same path a session
# reattached from another machine takes.
BGQ = ("i=0\n"
       "while [ $i -lt 60 ]; do\n"
       "  console flush\n"
       "  b := console termbg\n"
       "  case $b in *answered*) break ;; esac\n"
       "  k := console key 100\n"
       '  case $k in "") ;; *) echo "key [$k]" >> ' + LOG + " ;; esac\n"
       "  i=$((i + 1))\n"
       "done\n"
       "b := console termbg\n"
       'echo "bg $b" >> ' + LOG + "\n"
       "console put 0 0 'HELD BG'\n"
       "console flush\n")
sc, log = run(BGQ, until="HELD BG", bg="#101418")
check("a held display learns its client terminal's own background",
      "bg #101418 answered" in log, log)
# And it arrives as an answer rather than as input: the program read every
# key while it waited and was handed none, where before this an OSC reply
# was decoded as `alt-]` and the rest of its own text typed in. Only worth
# anything beside the check above -- a release that asked nothing would be
# sent no reply to mistake for keys -- so it reads both halves.
check("and the reply reaches it as an answer rather than as keys",
      "answered" in log and "key [" not in log
      and sc.find("HELD BG") is not None, log)

# And what the client's terminal can *draw* has to reach the session too,
# which until 0.99.181 nothing did (Gitea #216): `cn_gfx` read the picture
# protocol off `$TERM`, and inside `hold` that is the session's own name,
# frozen when it was started -- so a session begun in kitty went on sending
# kitty escapes to whatever it was later attached from, and one begun
# anywhere nameless went on drawing half blocks to a terminal that can place
# pixels. Both directions, driven here as a reattach is: the session's own
# environment says one thing and the client answers another.
#
# `settle=100` rather than the usual wait for a non-`none` gfx: that wait is
# exactly what is in question here, so the body polls instead.
CAPQ = ("i=0\n"
        "while [ $i -lt 60 ]; do\n"
        "  console flush\n"
        "  g := console gfx\n"
        "  case $g in %s) break ;; esac\n"
        "  console key 100 > /dev/null\n"
        "  i=$((i + 1))\n"
        "done\n"
        "g := console gfx\n"
        'echo "gfx $g" >> ' + LOG + "\n"
        "console put 0 0 'HELD CAP'\n"
        "console flush\n")

sc, log = run(CAPQ % "sixel*", until="HELD CAP", gfx=None, settle=100,
              term="xterm-kitty", caps=["sixel"])
check("a held session whose own name says kitty follows a sixel client's "
      "answer", "gfx sixel" in log, log)

sc, log = run(CAPQ % "kitty*", until="HELD CAP", gfx=None, settle=100,
              caps=["kitty"])
check("and one whose name says nothing draws pixels once a client says it "
      "can", "gfx kitty" in log, log)

# The window before that answer arrives is its own bug, and it is the one a
# person actually meets (Gitea #249): `cn_gfx` falls back to the name list
# while nothing has answered, a held session's name is the frozen
# `xterm-kitty` of whatever started it, and so the first frames of a
# `desktop -r` onto a plain xterm place a *kitty bitmap* on a terminal that
# draws none. The console claims those cells and skips them in the diff, the
# terminal drops the payload, and the wallpaper -- which keeps placing the
# same picture, so the region is never retired -- leaves a black rectangle
# that nothing repaints, for the life of the session. Measured on stock
# 0.99.206 as one `a=T` payload sent to a client that answered it draws
# neither, with `console gfx` ending at `none` in the same run.
#
# So a bitmap is committed only on a protocol that was *answered* or forced
# with HIBR_GFX, never on one read off a name: `cn_gfxsure`. A frame or two
# of half blocks at startup costs nothing, and the picture is placed for
# real the moment a client that can draw it says so, which is the pair of
# checks above.
#
# The picture is placed on every pass rather than once, because the window
# is short: a placement that happens only after the answer cannot tell a
# fixed version from a broken one.
GUESS = ("i=0\n"
         "while [ $i -lt 20 ]; do\n"
         "  console put 0 0 'HELD GUESS'\n"
         "  img draw %s 2 2 6 12 -u\n"
         "  console flush\n"
         "  console key 100 > /dev/null\n"
         "  i=$((i + 1))\n"
         "done\n"
         "g := console gfx\n"
         'echo "gfx $g" >> ' + LOG + "\n"
         "console put 1 0 'HELD DONE'\n"
         "console flush\n") % GRAD

sc, log = run(GUESS, until="HELD DONE", gfx=None, settle=100,
              term="xterm-kitty", caps=[])
check("a session named kitty sends no bitmap to a client that answers it "
      "draws neither, not even before the answer arrives",
      not [a for a in sc.apc if "a=T" in a] and not sc.images
      and "gfx none" in log, (sc.apc[:4], sc.images, log))
check("and it drew blocks there instead", "▀" in sc.row(2), repr(sc.row(2)))

# Two displays that disagree about pictures (Gitea #258). A primary whose
# terminal draws none was sent a bitmap the moment one that draws kitty
# joined -- the session switched to pixels for everyone -- and its
# wallpaper went black, since the cells under a picture are left blank for
# it. And with two that both draw pictures, the first display's wallpaper
# was deleted and sent again on every frame that only kept it, because
# one record and one kept rectangle served both displays. Each attaching
# client now asks its own terminal before it joins, hold sends a picture
# only to a terminal that said it draws that kind, and the desktop draws
# each display's wallpaper as pixels or half blocks by what that display
# said. A real held desktop, a picture wallpaper, two ptys.
def payload(raw):
    """The bytes of the last kitty picture a client was sent, every chunk of
    it: two displays the same size sent the same picture are sent the same
    bytes. The last, because a display attached alone is sent its picture
    again when a second joins and the union changes."""
    segs = re.findall(rb"\x1b_G([^\x1b]*)\x1b\\", raw)
    at = [i for i, s in enumerate(segs) if b"a=T" in s.split(b";", 1)[0]]
    if not at:
        return b""
    out = []
    for s in segs[at[-1]:]:
        ctl, _, data = s.partition(b";")
        out.append(data)
        if b"m=1" not in ctl:
            break
    return b"".join(out)


def pair(cap1, cap2, fast=False, extra=""):
    """A held desktop with a picture wallpaper, one display attached and a
    second joining beside it. Each cap is kitty (answers kitty's query and
    has a cell size) or none (answers the device attributes without sixel,
    and has no cell size). What each display was sent, counted from its own
    control strings after the join and again once settled, how many rows of
    half blocks each shows, and what `hold gfx` names each one."""
    nm = name()
    sess = os.path.join(D, "desk%s.hibr" % nm)
    open(sess, "w").write(
        load("console") + ". %s\n" % sx.tree("programs/desktop/desktop.hibr")
        + "DT_WALLIMG=%s\nDT_IMGMODE=auto\nDT_WALLMODE=stretch\n"
        % sx.tree("tests/img-quad.jpg")
        + ("busyf() { dt_want 50; }\ndt_ticker busyf\n" if fast else "")
        + extra + "dt_open || exit 1\ndt_run\ndt_close\n")
    one = os.path.join(D, "one%s.hibr" % nm)
    two = os.path.join(D, "two%s.hibr" % nm)
    open(one, "w").write(load("hold") + 'hold new -d %s "$HIBR" %s\n' % (nm, sess)
                         + "sleep 0.8\nhold attach -m -n one %s 0 0\n" % nm)
    open(two, "w").write(load("hold") + "hold attach -m -n two %s 0 80\n" % nm)

    def term(path, cap):
        cw, ch = (8, 16) if cap == "kitty" else (0, 0)
        return Term(path, rows=24, cols=80, settle=1.0, cellw=cw, cellh=ch,
                    env={"TMPDIR": D}, caps=["kitty"] if cap == "kitty" else [])

    def sent(t, a=0):
        r = t.raw[a:]
        return r.count(b"a=T"), r.count(b"a=d")

    def half(sc):
        return sum(1 for r in range(2, 20) if "▀" in sc.row(r) or "▄" in sc.row(r))

    t1 = term(one, cap1)
    for _ in range(int(32 * SLOW)):
        t1.collect(0.25)
    m1 = len(t1.raw)
    t2 = term(two, cap2)
    for _ in range(int(20 * SLOW)):
        t2.collect(0.25)
        t1.collect(0.05)
    t1.collect(2.0)
    t2.collect(1.0)
    a1, a2 = len(t1.raw), len(t2.raw)
    for _ in range(20):
        t1.collect(0.2)
        t2.collect(0.05)
    r = {"one": sent(t1, m1), "two": sent(t2), "one_settled": sent(t1, a1),
         "two_settled": sent(t2, a2), "one_half": half(t1.screen()),
         "two_half": half(t2.screen()), "one_pl": payload(t1.raw),
         "two_pl": payload(t2.raw)}
    g = os.path.join(D, "g%s.hibr" % nm)
    open(g, "w").write(load("hold") + "hold gfx %s\n" % nm)
    r["gfx"] = os.popen("TMPDIR=%s %s %s 2>&1" % (D, sx.HIBR, g)).read().split("\n")
    t2.quit(None, 0.5)
    t1.quit(None, 0.5)
    kill(nm)
    return r


r = pair("none", "kitty")
check("a display whose terminal draws no pictures is sent none when one that "
      "does joins, and keeps its wallpaper in half blocks",
      r["one"][0] == 0 and r["one_half"] > 10, r)
check("while the one that joined is sent its own picture",
      r["two"][0] == 1 and r["two_half"] == 0, r)
check("and hold gfx names what each display's own terminal said",
      "one none" in r["gfx"] and "two kitty" in r["gfx"], r["gfx"])
r = pair("kitty", "none")
check("a display that draws none joining one that does is sent no picture, "
      "and draws its wallpaper in half blocks",
      r["two"][0] == 0 and r["two_half"] > 10 and r["one_half"] == 0, r)
r = pair("kitty", "kitty", fast=True)
check("two displays that both draw pictures each keep theirs on a busy "
      "desktop, rather than the first being deleted and sent again",
      r["one_settled"] == (0, 0) and r["two_settled"] == (0, 0)
      and r["two"][0] == 1, r)
# The control for the check below: two displays the same size showing the
# one wallpaper are sent the very same bytes.
check("two displays with no wallpaper of their own are sent the same picture",
      r["one_pl"] and r["one_pl"] == r["two_pl"],
      (len(r["one_pl"]), len(r["two_pl"])))

# A wallpaper of a display's own, kept by the display's name (Gitea #284):
# `two` has one, `one` follows the session's. Each is sent its own picture,
# as pixels, and the one with none is unchanged.
r = pair("kitty", "kitty", extra="dt_walldisp two %s stretch follow\n"
         % sx.tree("tests/img-wide.png"))
check("a display with a wallpaper of its own is sent that picture, and the "
      "other display the session's",
      r["one_pl"] and r["two_pl"] and r["one_pl"] != r["two_pl"]
      and r["one_half"] == 0 and r["two_half"] == 0,
      (len(r["one_pl"]), len(r["two_pl"]), r["one_half"], r["two_half"]))

# A new session, attached at once, the way `desktop` starts one: the
# desktop asks its terminal what it draws in its very first output, and
# hold's emulator used to become a relay only at its first drain, which
# comes after that output was fed -- so it answered "no sixel" itself,
# dropped kitty's query, and the console took that for a real no. Every
# new session then drew its wallpaper in half blocks while `hold gfx` said
# kitty, and a restart inside the session fixed it (Gitea #278).
nm = name()
sess = os.path.join(D, "fresh%s.hibr" % nm)
open(sess, "w").write(
    load("console") + ". %s\n" % sx.tree("programs/desktop/desktop.hibr")
    + "DT_WALLIMG=%s\nDT_IMGMODE=auto\nDT_WALLMODE=stretch\n"
    % sx.tree("tests/img-quad.jpg")
    + "dt_open || exit 1\ndt_run\ndt_close\n")
fresh = os.path.join(D, "freshc%s.hibr" % nm)
open(fresh, "w").write(load("hold") + 'hold new %s "$HIBR" %s\n' % (nm, sess))
# And with no _ in the environment, as a session the login screen starts
# has none: the desktop read hold's list of what each display draws with
# `read -r gnm gv _`, strict vars refused it there, every display was taken
# for unknown, and the wallpaper was half blocks while `hold gfx` said
# kitty and YouTube drew pixels -- Blit, every session (Gitea #281).
t = Term(fresh, rows=24, cols=80, settle=1.0, cellw=8, cellh=16,
         env={"TMPDIR": D, "_": None}, caps=["kitty"])
for _ in range(int(32 * SLOW)):
    t.collect(0.25)
    if t.raw.count(b"a=T"):
        break
t.collect(1.0)
sc = t.screen()
fh = sum(1 for r in range(2, 20) if "▀" in sc.row(r) or "▄" in sc.row(r))
check("a new session started on a terminal that draws kitty pictures shows "
      "its wallpaper as one, not half blocks",
      t.raw.count(b"a=T") >= 1 and fh == 0, (t.raw.count(b"a=T"), fh, sc))
t.quit(None, 0.5)
kill(nm)

# A display attached from a hibr older than the asking never sends HD_GFX.
# It started unknown and stayed so for its whole attach -- sent no picture,
# its wallpaper half blocks, where before 0.99.235 it was sent them. It has
# HD_GFXWAITMS to say now, and is unasked after that, the default #274
# gave a carried one (Gitea #279). Played here by a client that speaks the
# old protocol: attach and size, and nothing about pictures.
import socket
import time


def oldclient(path, name, rows, cols, row, col, secs, mid):
    """Attach as a client from before the asking, read what it is sent for
    secs, and call mid once half way, while it is still attached."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.connect(path)

    def msg(t, p):
        s.sendall(t + struct.pack("=I", len(p)) + p)
    msg(b"m", struct.pack("=4i", rows, cols, row, col) + name.encode())
    msg(b"w", struct.pack("=4i", rows, cols, cols * 8, rows * 16))
    got, t0 = b"", time.time()
    end, said = t0 + secs, None
    s.settimeout(0.2)
    while time.time() < end:
        if said is None and time.time() > t0 + secs / 2:
            said = mid()
        try:
            b = s.recv(65536)
        except socket.timeout:
            continue
        if not b:
            break
        got += b
    s.close()
    return got, said


nm = name()
sess = os.path.join(D, "old%s.hibr" % nm)
open(sess, "w").write(
    load("console") + ". %s\n" % sx.tree("programs/desktop/desktop.hibr")
    + "DT_WALLIMG=%s\nDT_IMGMODE=auto\nDT_WALLMODE=stretch\n"
    % sx.tree("tests/img-quad.jpg")
    + "dt_open || exit 1\ndt_run\ndt_close\n")
first = os.path.join(D, "oldf%s.hibr" % nm)
open(first, "w").write(load("hold") + 'hold new -d %s "$HIBR" %s\n' % (nm, sess)
                       + "sleep 0.8\nhold attach -m -n one %s 0 0\n" % nm)
t = Term(first, rows=24, cols=80, settle=1.0, cellw=8, cellh=16,
         env={"TMPDIR": D}, caps=["kitty"])
for _ in range(int(32 * SLOW)):
    t.collect(0.25)
    if t.raw.count(b"a=T"):
        break
sock = os.path.join(D, "hibr-hold-%d" % os.getuid(), nm)
g = os.path.join(D, "og%s.hibr" % nm)
open(g, "w").write(load("hold") + "hold gfx %s\n" % nm)
got, gfx = oldclient(sock, "old", 24, 80, 0, 80, 4.0 * SLOW, lambda: os.popen(
    "TMPDIR=%s %s %s 2>&1" % (D, sx.HIBR, g)).read().split("\n"))
t.collect(0.5)
check("a display from a hibr that never says what it draws is unasked, not "
      "unknown, and is sent the session's picture as before 0.99.235",
      "old unasked" in gfx and got.count(b"a=T") >= 1,
      (gfx, got.count(b"a=T"), len(got)))
t.quit(None, 0.5)
kill(nm)

# Control Panel > Notifications > Show On, Every Display (Gitea #280): the
# same note in the corner of each display, and a click on any copy acts on
# it. The default, the primary display alone, is tests/desktop.py's.
nm = name()
sess = os.path.join(D, "notes%s.hibr" % nm)
open(sess, "w").write(
    load("console") + ". %s\n" % sx.tree("programs/desktop/desktop.hibr")
    + "DT_NOTEWHERE=every\nDT_NOTEMS=60000\nNOTED=\n"
    + "nb() { [ -n \"$NOTED\" ] && return 0; [ \"${#DT_DISPLAYS[@]}\" -ge 2 ] "
    + "|| { dt_want 200; return 0; }; NOTED=1; dt_notep normal \"Seen on both\"; "
    + "dt_want 30; }\ndt_ticker nb\n"
    + "dt_open || exit 1\ndt_run\ndt_close\n")
one = os.path.join(D, "none%s.hibr" % nm)
two = os.path.join(D, "ntwo%s.hibr" % nm)
open(one, "w").write(load("hold") + 'hold new -d %s "$HIBR" %s\n' % (nm, sess)
                     + "sleep 0.8\nhold attach -m -n one %s 0 0\n" % nm)
open(two, "w").write(load("hold") + "hold attach -m -n two %s 0 80\n" % nm)
t1 = Term(one, rows=24, cols=80, settle=1.0, env={"TMPDIR": D})
for _ in range(int(16 * SLOW)):
    t1.collect(0.25)
t2 = Term(two, rows=24, cols=80, settle=1.0, env={"TMPDIR": D})
for _ in range(int(40 * SLOW)):
    t2.collect(0.25)
    t1.collect(0.05)
    if t1.screen().find("Seen on both") and t2.screen().find("Seen on both"):
        break
s1, s2 = t1.screen(), t2.screen()
check("with Show On at every display, a note is in the corner of each",
      s1.find("Seen on both") is not None and s2.find("Seen on both") is not None,
      str(s1) + "\n" + str(s2))
p2 = s2.find("Seen on both")
if p2:
    t2.send(sx.press(p2[0], p2[1]))
    t2.send(sx.release(p2[0], p2[1]))
for _ in range(int(12 * SLOW)):
    t1.collect(0.25)
    t2.collect(0.05)
    if t1.screen().find("Seen on both") is None:
        break
check("and a click on the copy on the other display acts on the note, so it "
      "goes from both", p2 is not None and t1.screen().find("Seen on both") is None
      and t2.screen().find("Seen on both") is None,
      str(t1.screen()) + "\n" + str(t2.screen()))
t2.quit(None, 0.5)
t1.quit(None, 0.5)
kill(nm)

# The kitty keyboard protocol through hold (Gitea #326). A held program's
# console asks the question, which the emulator passes on to the client's
# terminal; it pushes the disambiguate flag; hold puts that flag on each
# client whose own terminal answered the question when it attached, and on
# no other; a super chord typed at such a client reaches the program by
# name; and a client leaving takes the flags off its terminal again.
# Blit's private glyphs and SGR extensions mean nothing on any other terminal,
# and a held desktop is one picture for every display, so each display says
# what it is before it joins and hold draws the rest plainly (Gitea #476).
BLITFONT = re.compile(rb"\xf4[\x80-\x8f][\x80-\xbf][\x80-\xbf]")


def blitheld(cap2, cap1=("blit",)):
    """A held Chalk desktop with an Edge frame shown on Blit, and a second
    display of the given caps joining beside it. Everything the second was
    sent, the first's, and what `hold blit` names them."""
    nm = name()
    sess = os.path.join(D, "bdesk%s.hibr" % nm)
    answer = os.path.join(D, "blit%s" % nm)
    open(sess, "w").write(
        load("console") + ". %s\n" % sx.tree("programs/desktop/desktop.hibr")
        + "DT_GLYPHSET=blit; DT_FRAME=edge; DT_TITLEBAR=chalk; DT_BTNSTYLE=chalk\n"
        + "DT_SHADOWSHAPE=thin; DT_BLITCAT=; DT_BARICON=auto\n"
        + "dt_open || exit 1\ndt_new Notes 8 30 3 4\n"
        + 'seen() { l := hold blit; k := hold keys; printf "%s\\n%s\\nnosuper=%s\\n" "$l" "keys: ${k//$\'\\n\'/,}" "$DT_NOSUPER" > "' + answer + '"; dt_want 500; }\n'
        + "dt_ticker seen\ndt_run\ndt_close\n")
    one = os.path.join(D, "bone%s.hibr" % nm)
    two = os.path.join(D, "btwo%s.hibr" % nm)
    open(one, "w").write(load("hold") + 'hold new -d %s "$HIBR" %s\n' % (nm, sess)
                         + "sleep 0.8\nhold attach -m -n one %s 0 0\n" % nm)
    open(two, "w").write(load("hold") + "hold attach -m -n two %s 0 0\n" % nm)
    t1 = Term(one, rows=24, cols=80, settle=1.0, env={"TMPDIR": D}, caps=list(cap1))
    for _ in range(int(24 * SLOW)):
        t1.collect(0.25)
    t2 = Term(two, rows=24, cols=80, settle=1.0, env={"TMPDIR": D}, caps=cap2)
    for _ in range(int(32 * SLOW)):
        t2.collect(0.25)
        t1.collect(0.05)
    said = open(answer).read() if os.path.exists(answer) else ""
    r1, r2 = bytes(t1.raw), bytes(t2.raw)
    s2 = t2.screen()
    kill(nm)
    t2.close()
    t1.close()
    return r1, r2, said, s2


r1, r2, said, s2 = blitheld([])
check("hold says which displays are Blit: one yes, the other no",
      "one yes" in said and "two no" in said, said)
check("a Blit display is sent Blit's glyphs and its framed title", b"\xf4\x81\x8a\xae" in r1
      and b";51" in r1, r1[-300:])
check("a display that is not Blit is sent none of them", not BLITFONT.search(r2),
      BLITFONT.findall(r2)[:5])
check("nor the attributes only Blit draws", b"66:" not in r2 and b";51" not in r2 and
      b";68:" not in r2 and b";68:1" in r1, r2[-300:])
check("and it draws the window plainly, title and all",
      s2.find("Notes") is not None and any(g == "│" for row in s2.g for g in row), s2)
# Which can send Super, a display at a time (hold keys): one that cannot is
# enough for its stand-ins to answer, Super answering as well.
check("hold says which displays can send Super, and one that cannot is noticed",
      "keys: one no,two no" in said and "nosuper=1" in said, said)
r1, r2, said, s2 = blitheld(["kbd"], ["blit", "kbd"])
check("where each of them can, none is", "keys: one yes,two yes" in said and
      "nosuper=0" in said, said)
r1, r2, said, s2 = blitheld([], ["blit", "kbd"])
check("and where one of two can, the other still has its stand-ins",
      "keys: one yes,two no" in said and "nosuper=1" in said, said)
r1, r2, said, s2 = blitheld(None)
check("a display that said nothing is sent what it always was, not taken for a no",
      "two unknown" in said and BLITFONT.search(r2) is not None, said)


# Faces through hold (Blit ADR 0243, Gitea #660). The held program asks
# whether its terminal selects faces, and hold's emulator passes the question
# on to the displays, as it does the device attributes; a display whose
# terminal said Fnt is sent the FNT bindings and the SGR 1x the program's
# cells need, and one whose terminal did not is sent neither and draws the
# same text in its primary.
def faceheld(late=False):
    """A Fnt display and a plain one; late, the plain one first and the Fnt
    one joining a screen already drawn and quiet."""
    nm = name()
    prog = os.path.join(D, "face%s.hibr" % nm)
    answer = os.path.join(D, "faces%s" % nm)
    open(prog, "w").write(
        load("console") + "console open\n"
        + "i=0\nfl=\nwhile [ $i -lt %d ]; do\n" % (100 * SLOW)
        + "  fl := console faces\n  [ -n \"$fl\" ] && break\n"
        + "  console key 100 > /dev/null\n  i=$((i + 1))\ndone\n"
        + 'printf "%s\\n" "$fl" > ' + answer + "\n"
        + "console pen '#ffffff' '#000000'\nconsole put 1 1 'PLAIN'\n"
        + "console face 2\nconsole put 2 2 'FACED'\nconsole flush\n"
        + "i=0\nwhile [ $i -lt %d ]; do console flush > /dev/null; "
          "console key 1000 > /dev/null; " % (18 * SLOW)
        + "i=$((i + 1)); done\nconsole close\n")
    one = os.path.join(D, "fone%s.hibr" % nm)
    two = os.path.join(D, "ftwo%s.hibr" % nm)
    new = 'hold new -d %s "$HIBR" %s\nsleep 0.8\n' % (nm, prog)
    open(one, "w").write(load("hold") + ("" if late else new)
                         + "hold attach -m -n one %s 0 0\n" % nm)
    open(two, "w").write(load("hold") + (new if late else "")
                         + "hold attach -m -n two %s 0 0\n" % nm)
    caps1 = ["rgb", "fnt=" + FNTS]
    if late:
        t2 = Term(two, rows=24, cols=60, settle=1.0, env={"TMPDIR": D},
                  caps=["rgb"])
        for _ in range(int(60 * SLOW)):
            t2.collect(0.25)
            if os.path.exists(answer) and "FACED" in t2.screen().text():
                break
        t2.collect(1.0)
        t1 = Term(one, rows=24, cols=60, settle=1.0, env={"TMPDIR": D},
                  caps=caps1)
        for _ in range(int(32 * SLOW)):
            t1.collect(0.25)
            t2.collect(0.05)
            s1 = t1.screen()
            at = s1.find("FACED")
            if at and s1.f[at[0]][at[1]] == 2:
                break
        t1.collect(0.5)
    else:
        t1 = Term(one, rows=24, cols=60, settle=1.0, env={"TMPDIR": D},
                  caps=caps1)
        for _ in range(int(40 * SLOW)):
            t1.collect(0.25)
            if os.path.exists(answer) and "FACED" in t1.screen().text():
                break
        t2 = Term(two, rows=24, cols=60, settle=1.0, env={"TMPDIR": D},
                  caps=["rgb"])
        for _ in range(int(24 * SLOW)):
            t2.collect(0.25)
            t1.collect(0.05)
            if "FACED" in t2.screen().text():
                break
        t2.collect(0.5)
    said = open(answer).read().strip() if os.path.exists(answer) else ""
    r1, r2 = bytes(t1.raw), bytes(t2.raw)
    s1, s2 = t1.screen(), t2.screen()
    kill(nm)
    t2.close()
    t1.close()
    return said, r1, r2, s1, s2


FNTS = ",".join("%d:%s" % (n, nm) for n, nm in enumerate(
    ["hack", "ibm-3270", "terminus", "unifont", "spleen", "cozette", "tamzen",
     "gohu", "fixed-6x13", "dina", "creep"], 1))
said, r1, r2, s1, s2 = faceheld()
check("a held program learns its display's faces through hold: %r" % said,
      said.splitlines() == [x.replace(":", " ") for x in FNTS.split(",")])
fat = s1.find("FACED")
check("a display that said Fnt is sent the binding and the face: %r" % s1.fnt,
      fat is not None and 2 in [n for _, n in s1.fnt] and
      s1.f[fat[0]][fat[1]:fat[1] + 5] == [2] * 5 and
      s1.f[fat[0] - 1][fat[1] - 1:fat[1] + 4] == [0] * 5, (fat, r1[-400:]))
check("and one that did not gets neither, the same text in its primary",
      s2.find("FACED") is not None and not s2.fnt and
      not re.search(rb"\x1b\[\d;\d+ D", r2) and
      not re.search(rb"\x1b\[1[0-9]m", r2), r2[-400:])
said, r1, r2, s1, s2 = faceheld(late=True)
fat = s1.find("FACED")
check("a display that said Fnt joining a quiet screen already drawn gets the "
      "faces", fat is not None and s1.f[fat[0]][fat[1]:fat[1] + 5] == [2] * 5 and
      s2.find("FACED") is not None and not s2.fnt, (fat, said, r1[-400:]))


# `hold attach` says why it came back, so nothing has to guess from a `hold
# list` that may answer late (0.99.402 and 0.99.448's gates, under load).
def whyheld(end):
    nm = name()
    out = os.path.join(D, "why%s" % nm)
    sc = os.path.join(D, "why%s.hibr" % nm)
    open(sc, "w").write(load("hold") + 'hold new -d %s "$HIBR" -c "sleep 60"\nsleep 0.5\n'
                        'hold attach -m -n w %s 0 0\nprintf "%%s" "$HOLD_WHY" > %s\n'
                        % (nm, nm, out))
    t = Term(sc, rows=24, cols=80, settle=1.0, env={"TMPDIR": D}, caps=[])
    t.collect(2.5 * SLOW)
    os.system("TMPDIR=%s %s -c '%s hold %s' > /dev/null 2>&1"
              % (D, sx.HIBR, load("hold").replace("\n", "; "), end % nm))
    t.collect(1.5 * SLOW)
    kill(nm)
    t.close()
    return open(out).read() if os.path.exists(out) else None


why = whyheld("drop %s w")
check("a display let go is told so, in HOLD_WHY", why == "switched off", why)
why = whyheld("kill %s")
check("and one whose session ended is told that", why == "ended", why)


def kbdrun(caps):
    nm = name()
    open(LOG, "w").close()
    p = os.path.join(D, "kbd%s.hibr" % nm)
    open(p, "w").write(
        load("console") + "console open\nconsole flush\n"
        + "i=0\nwhile [ $i -lt %d ]; do\n" % (40 * SLOW)
        + "  k := console key 250\n"
        + '  [ -n "$k" ] && { echo "key $k" >> ' + LOG + "; break; }\n"
        + "  i=$((i + 1))\ndone\nconsole close\n")
    outer = os.path.join(D, "k%s.hibr" % nm)
    open(outer, "w").write(load("hold") + 'hold new -d %s "$HIBR" %s\n'
                           % (nm, p) + "sleep 0.6\nhold attach %s\n" % nm)
    t = Term(outer, rows=24, cols=60, settle=1.0, env={"TMPDIR": D},
             caps=caps)
    for _ in range(int(24 * SLOW)):
        t.collect(0.25)
        if b"\x1b[=31;1u" in t.raw:
            break
    t.collect(0.5)
    os.write(t.fd, b"\x1b[99;9u")
    for _ in range(int(16 * SLOW)):
        t.collect(0.25)
        if "key " in open(LOG).read():
            break
    t.collect(1.0)
    t.quit(None, 0.5)
    kill(nm)
    return t.raw, open(LOG).read()


raw, log = kbdrun(["kbd", "sixel"])
# The flags since #516 are 31 -- tell chords apart, report releases, give
# each key's base key, report every key, and each key's text -- and hold hands them to every display
# whole, which is how a Super tap reaches the desktop from Blit.
check("a client whose terminal speaks the keyboard protocol is given the "
      "flags the held program asked for, every key and its text included",
      b"\x1b[=31;1u" in raw, raw[-300:])
check("and a super chord typed there reaches the program by name",
      "key super-c" in log, log)
check("and leaving takes the flags off that terminal",
      raw.count(b"\x1b[=0;1u") >= 2, raw[-200:])
raw, log = kbdrun(["sixel"])
check("a client whose terminal does not speak it is given no flags at all",
      b"\x1b[=" not in raw and b"\x1b[>31u" not in raw, raw[-300:])

# A window moved whole, through hold (Gitea #337). The held program's own
# terminal is hold's emulator, which says it copies rectangles itself, so the
# program sends DECCRA; hold applies it to its grid and replays it to a
# client whose own terminal said feature 28 -- and diffs for one that did
# not. Either way the client's screen is the same; only the bytes differ.
MVBODY = ('win() { local r=0 c; while [ $r -lt 6 ]; do c=0; while [ $c -lt 20 ]; do '
          'console pen "#c0c0c8" "#$(printf %02x%02x40 $((r * 30)) $((c * 12)))"; '
          'console put -p w1 $r $c x; c=$((c + 1)); done; r=$((r + 1)); done; '
          'console pen "#ffffff" "#000000"; console put -p w1 1 1 "moved by a copy"; }\n'
          'console pen "#c0c0c8" "#203048"\nconsole fill 0 0 24 60 .\n'
          'console pane w1 2 2 6 20\nwin\nconsole flush\nconsole key 1500 > /dev/null\n'
          'console pane w1 10 30 6 20\nconsole behind on\n'
          'console pen "#c0c0c8" "#203048"\nconsole fill 0 0 24 60 .\n'
          'console behind off\nwin\nc := console copy\n'
          'console pen "#ffffff" "#000000"\nconsole put 0 0 "HELD copy $c"\nconsole flush\n')


def mvheld(caps):
    t = None
    raw = []

    def grab(tt):
        raw.append(tt.raw)
    sc, log = run(MVBODY, gfx=None, caps=caps, settle=1500, until="HELD copy")
    return sc


sc1 = mvheld(["deccra"])
sc2 = mvheld([])
check("inside hold the program copies, since hold's own emulator says it can",
      "HELD copy on" in sc1.row(0) and "HELD copy on" in sc2.row(0),
      (sc1.row(0), sc2.row(0)))
check("and a client whose terminal copies is sent the copy, one that does not "
      "only cells",
      sc1.copies >= 1 and sc2.copies == 0, (sc1.copies, sc2.copies))
check("with the same screen either way",
      sc1.row(11)[31:46] == "moved by a copy" and
      all(sc1.g[r][q] == sc2.g[r][q] and sc1.p[r][q] == sc2.p[r][q]
          for r in range(1, 24) for q in range(60)),
      (sc1.row(11), sc2.row(11)))

# Synchronized output (Gitea #338). hold renders from its emulator's live
# grid, so a program's frame larger than one read used to reach every client
# half drawn; it waits now for the frame to close -- or for the emulator's
# one-second guard, so a program that dies inside one cannot freeze the
# screen -- and brackets every frame it sends a client in the pair itself.
SYNH, SYNL = b"\x1b[?2026h", b"\x1b[?2026l"


def syncheld(body, mid, last, gap=0.4):
    """Hold a program, wait for `mid` on the client's screen, then a little
    longer, and answer that screen, the one once `last` is there, and every
    byte the client was sent."""
    nm = name()
    open(LOG, "w").close()
    outer = os.path.join(D, "s%s.hibr" % nm)
    open(outer, "w").write(
        load("hold")
        + 'hold new -d %s "$HIBR" %s\n' % (nm, inner(body, 1500, nm))
        + "sleep 0.6\nhold attach %s\n" % nm)
    t = Term(outer, rows=24, cols=60, settle=1.0, cellw=CELL[0],
             cellh=CELL[1], env={"TMPDIR": D})
    t.until(lambda s: mid in s.text(), tries=80 * SLOW)
    t.collect(gap * SLOW)
    early = t.screen()
    late = t.until(lambda s: last in s.text(), tries=60 * SLOW)
    t.quit(None, 0.5)
    kill(nm)
    return early, late, t.raw


# Framing reaches a held client (Blit ADR 0210): the program's console
# sends SGR 51 and 58, hold's emulator keeps them on the cell, and hold's
# renderer sends them on -- three places that must agree, and only a held
# check sees all of them. Blit is reached this way: the owner's desktop is
# a held session.
FRAMED = ('console pen "#000000" "#dddddd" framed-thick "line=#a8a8b0"\n'
          'console put 2 2 "OK"\n'
          'console pen "#e5e5ea" "#3c3c43" framed-slate\n'
          'console put 3 2 "Title"\n'
          'console pen "#000000" "#fff3a0" framed-rule\n'
          'console put 4 2 "Strip"\n'
          'console pen "#cbd5e0" "#2d3748" framed-raised "line=#0a0e14"\n'
          'console put 5 2 "Up"\n'
          'console pen "#cbd5e0" "#2d3748" framed-pressed "line=#0a0e14"\n'
          'console put 5 6 "Dn"\n'
          "console pen '#ffffff' '#000000'\nconsole put 6 2 HELD\nconsole flush\n")
fsc, _ = run(FRAMED)
ok = fsc.find("OK")
ti = fsc.find("Title")
check("a held program's framed cells reach the client framed, line colour and all",
      ok is not None and "51:3" in fsc.p[ok[0]][ok[1]] and
      "58:2::168:168:176" in fsc.p[ok[0]][ok[1]],
      ok and fsc.p[ok[0]][ok[1]])
ru = fsc.find("Strip")
check("and a Slate title's cells keep their own kind, a note strip's rule its own",
      ti is not None and "51:2" in fsc.p[ti[0]][ti[1]] and
      "58:" not in fsc.p[ti[0]][ti[1]] and
      ru is not None and "51:5" in fsc.p[ru[0]][ru[1]],
      (ti and fsc.p[ti[0]][ti[1]], ru and fsc.p[ru[0]][ru[1]]))
up = fsc.find("Up")
dn = fsc.find("Dn")
check("and a key cap's cells keep their bevel, raised 51:6 and pressed 51:7, "
      "with the dark edge's line colour (Blit ADR 0237)",
      up is not None and "51:6" in fsc.p[up[0]][up[1]] and
      "58:2::10:14:20" in fsc.p[up[0]][up[1]] and
      dn is not None and "51:7" in fsc.p[dn[0]][dn[1]] and
      "58:2::10:14:20" in fsc.p[dn[0]][dn[1]],
      (up and fsc.p[up[0]][up[1]], dn and fsc.p[dn[0]][dn[1]]))


def paired(raw):
    """Every opening of the pair closed before the next one opens."""
    on, seen = False, 0
    for m in re.finditer(rb"\x1b\[\?2026([hl])", raw):
        if (m.group(1) == b"h") == on:
            return False
        on = not on
        seen += 1
    return not on and seen >= 4


# What decides it is the order on the wire, not a moment to look at: the
# program writes FIRST, waits, then SECOND on a row above it, inside the
# guard's second. Held back, the two arrive in one frame, SECOND first,
# since a frame is sent row by row; not held back, FIRST went out alone,
# earlier. Under the sanitizers a fixed look was once later than the guard.
early, late, raw = syncheld(
    "printf '\\033[3;1HREADY'\nsleep 0.3\n"
    "printf '\\033[?2026h\\033[6;1HFIRST'\nsleep 0.5\n"
    "printf '\\033[4;1HSECOND\\033[?2026l'\n",
    "READY", "SECOND", gap=0)
fi, se = raw.find(b"FIRST"), raw.find(b"SECOND")
fh = raw.rfind(SYNH, 0, fi)
check("a held program's open frame is not shown half drawn",
      0 <= se < fi and fh >= 0 and se > fh
      and raw.find(SYNL, fh) > fi, (fi, se, fh))
check("and is shown whole once the program closes it",
      "FIRST" in late.text() and "SECOND" in late.text(), late.text())
check("every frame a client is sent is one synchronized update",
      paired(raw), raw.count(SYNH))

early, late, raw = syncheld(
    "printf '\\033[3;1HREADY'\nsleep 0.5\n"
    "printf '\\033[?2026h\\033[4;1HLOST'\nsleep %s\n" % (4 * SLOW),
    "READY", "LOST", gap=0)
check("a frame the program never closes is shown after the guard's second",
      "LOST" in late.text(), late.text())

# The mouse in pixels through hold (Gitea #370). The held program asks for
# pixels; hold's emulator says it can give them, whatever the client's
# terminal does. A client whose terminal said it reports pixels is asked
# for them and its pixels reach the program in the session's own; one that
# did not is never asked, and its cell report reaches the program as the
# middle of that cell. Either way the program reads the same event.
def pixheld(caps, report_bytes, env=None):
    nm = name()
    open(LOG, "w").close()
    p = os.path.join(D, "px%s.hibr" % nm)
    open(p, "w").write(
        load("console", "hold") + "console open\nconsole pixels on\n"
        + "console mouse click\nconsole flush\n"
        + "i=0\nwhile [ $i -lt %d ]; do\n" % (40 * SLOW)
        + "  k := console key 250\n"
        + "  q := console pixels\n"
        + '  [ "$q" = on ] && [ ! -e %s.ready ] && : > %s.ready\n' % (LOG, LOG)
        + '  case $k in mouse*) echo "key $k|$q" >> ' + LOG + "\n"
        + '    hp := hold pixels; echo "pixels ${hp##* }" >> ' + LOG + "; break ;; esac\n"
        + "  i=$((i + 1))\ndone\nconsole close\n")
    outer = os.path.join(D, "x%s.hibr" % nm)
    open(outer, "w").write(load("hold") + 'hold new -d %s "$HIBR" %s\n'
                           % (nm, p) + "sleep 0.6\nhold attach %s\n" % nm)
    if os.path.exists(LOG + ".ready"):
        os.unlink(LOG + ".ready")
    e = {"TMPDIR": D}
    e.update(env or {})
    t = Term(outer, rows=24, cols=60, settle=1.0, cellw=8, cellh=16,
             env=e, caps=caps)
    for _ in range(int(24 * SLOW)):
        t.collect(0.25)
        if os.path.exists(LOG + ".ready") and \
                ("mpix" not in caps or b"\x1b[?1016h" in t.raw):
            break
    t.collect(0.5)
    os.write(t.fd, report_bytes)
    for _ in range(int(16 * SLOW)):
        t.collect(0.25)
        if "key " in open(LOG).read():
            break
    t.collect(0.5)
    t.quit(None, 0.5)
    kill(nm)
    if os.path.exists(LOG + ".ready"):
        os.unlink(LOG + ".ready")
    return t.raw, open(LOG).read()


raw, log = pixheld(["mpix", "sixel"], b"\x1b[<0;37;41M")
check("a client whose terminal reports pixels is asked for them",
      b"\x1b[?1016h" in raw, raw[-300:])
check("and its pixel reaches the held program as that pixel and its cell",
      "key mouse press left 2 4 36,40|on" in log, log)
check("and hold pixels says that display reports pixels", "pixels yes" in log,
      log)
raw, log = pixheld(["sixel"], b"\x1b[<0;5;3M")
check("a client whose terminal does not is never asked for pixels",
      b"\x1b[?1016h" not in raw, raw[-300:])
check("and its cell reaches the program as the middle of that cell",
      "key mouse press left 2 4 36,40|on" in log, log)
check("and hold pixels says that one does not", "pixels no" in log, log)
# HIBR_GFX names a picture protocol and nothing else. Blit sets it for every
# session, and the attach used to take it as the whole answer and ask the
# terminal nothing -- so a Blit display, which reports pixels, was a display
# that did not, and Auto never turned hovering on.
raw, log = pixheld(["mpix", "sixel"], b"\x1b[<0;37;41M", {"HIBR_GFX": "kitty"})
check("with HIBR_GFX set, a terminal that reports pixels is still asked",
      b"\x1b[?1016h" in raw, raw[-300:])
check("and hold pixels says it reports them", "pixels yes" in log, log)

# The pointer through hold (Gitea #373). The held program asks for its
# pointer hidden; hold's emulator keeps the shape, and each display is sent
# it by what its own terminal said at attach: `none` to one that can hide,
# its own pointer to one that cannot. A display that can is given its
# pointer back as it leaves.
def ptrheld(caps):
    nm = name()
    open(LOG, "w").close()
    p = os.path.join(D, "pt%s.hibr" % nm)
    open(p, "w").write(
        load("console", "hold") + "console open\nconsole flush\n"
        + "sleep %s\nconsole pointer hide\nconsole flush\n" % (1.5 * SLOW)
        + 'hp := hold pointers; echo "pointers ${hp##* }" >> ' + LOG + "\n"
        + "i=0\nwhile [ $i -lt %d ]; do console key 250; i=$((i + 1)); done\n"
        % (12 * SLOW) + "console close\n")
    outer = os.path.join(D, "y%s.hibr" % nm)
    open(outer, "w").write(load("hold") + 'hold new -d %s "$HIBR" %s\n'
                           % (nm, p) + "sleep 0.6\nhold attach %s\n" % nm)
    t = Term(outer, rows=24, cols=60, settle=1.0, env={"TMPDIR": D},
             caps=caps)
    for _ in range(int(24 * SLOW)):
        t.collect(0.25)
        if "pointers" in open(LOG).read():
            break
    t.collect(0.5)
    os.write(t.fd, b"\x1c")
    t.collect(1.0)
    t.close()
    kill(nm)
    return t.screen().ptr, open(LOG).read()


ptr, log = ptrheld(["ptr"])
check("a display that can hide its pointer is sent none: %r" % ptr,
      "none" in ptr)
check("and given its pointer back as it leaves", ptr[-1:] == [""], ptr)
check("and hold pointers says it can", "pointers yes" in log, log)
ptr, log = ptrheld(["ptrno"])
check("one that cannot is never sent none: %r" % ptr, "none" not in ptr)
check("and hold pointers says it cannot", "pointers no" in log, log)

# The pointer lock through hold (Gitea #379). The held program asks to hold
# the pointer; hold's emulator keeps the ask, and only a display whose own
# terminal said it can hold one is asked to. Its reports are then movement,
# so this display's offset in the session must not be added to them -- the
# client here sits at row 3, column 10, where the ordinary rewrite turns
# 5;3 into 15;6, which is what a press after the lock gets -- and its giving
# the pointer back reaches the program.
def lockheld(caps, feed):
    nm = name()
    open(LOG, "w").close()
    p = os.path.join(D, "lk%s.hibr" % nm)
    open(p, "w").write(
        load("console", "hold") + "console open\nconsole mouse click\nconsole flush\n"
        + "sleep %s\n" % (1.5 * SLOW)
        + 'hl := hold locks; echo "locks ${hl##* }" >> ' + LOG + "\n"
        + "console pointer lock on\nconsole flush\n"
        + "i=0\nwhile [ $i -lt %d ]; do k := console key 250; " % (16 * SLOW)
        + '[ -n "$k" ] && echo "key $k" >> ' + LOG + "; i=$((i + 1)); done\n"
        + "console close\n")
    outer = os.path.join(D, "k%s.hibr" % nm)
    open(outer, "w").write(load("hold") + 'hold new -d %s "$HIBR" %s\n'
                           % (nm, p) + "sleep 0.6\nhold attach -m -n one %s 3 10\n" % nm)
    t = Term(outer, rows=24, cols=60, settle=1.0, env={"TMPDIR": D},
             caps=caps)
    for _ in range(int(24 * SLOW)):
        t.collect(0.25)
        if "locks" in open(LOG).read():
            break
    t.collect(0.6)
    for b in feed:
        os.write(t.fd, b)
        t.collect(0.5)
    t.collect(0.5)
    os.write(t.fd, b"\x1c")
    t.collect(1.0)
    t.close()
    kill(nm)
    return t.raw, open(LOG).read()


raw, log = lockheld(["lock"], [b"\x1b[<35;5;3M", b"\x1b[?7701;2$y", b"\x1b[<0;5;3M"])
check("a display that can hold the pointer is asked to, and hold locks says so",
      b"\x1b[?7701h" in raw and "locks yes" in log, log)
check("its movement reaches the program as it was sent, with no offset added",
      "key mouse rel move none 5 3" in log, log)
check("and its giving the pointer back ends the lock in the program, after "
      "which a report is a place again",
      "key pointer unlocked" in log and "key mouse press left 5 14" in log, log)
raw, log = lockheld([], [b"\x1b[<0;5;3M"])
check("a display that cannot is never asked, and hold locks says no",
      b"\x1b[?7701h" not in raw and "locks no" in log, log)

# The program giving the pointer back while nothing is drawn (the owner's
# mini PC, 0.99.416). The release went out only in the holding display's
# next render, and a full-screen game's display may never render again: the
# display kept the lock, and its signed reports went on arriving after the
# program had stopped expecting them -- skipped an escape at a time, they
# were typed into the focused window as `[<35;-5;-5M`, hundreds of times.
def lockrelease():
    nm = name()
    open(LOG, "w").close()
    p = os.path.join(D, "lr%s.hibr" % nm)
    open(p, "w").write(
        load("console", "hold") + "console open\nconsole mouse click\nconsole flush\n"
        + "sleep %s\n" % (1.5 * SLOW)
        + 'hl := hold locks; echo "locks ${hl##* }" >> ' + LOG + "\n"
        + "console pointer lock on\nconsole flush\n"
        + "i=0\nwhile [ $i -lt %d ]; do k := console key 250; " % (24 * SLOW)
        + '[ -n "$k" ] && echo "key [$k]" >> ' + LOG + "; "
        + '[ $i = %d ] && { console pointer lock off; echo released >> %s; }; ' % (6 * SLOW, LOG)
        + "i=$((i + 1)); done\nconsole close\n")
    outer = os.path.join(D, "r%s.hibr" % nm)
    open(outer, "w").write(load("hold") + 'hold new -d %s "$HIBR" %s\n'
                           % (nm, p) + "sleep 0.6\nhold attach -m -n one %s 0 0\n" % nm)
    t = Term(outer, rows=24, cols=60, settle=1.0, env={"TMPDIR": D}, caps=["lock"])
    for _ in range(int(24 * SLOW)):
        t.collect(0.25)
        if "locks" in open(LOG).read():
            break
    for _ in range(int(16 * SLOW)):
        t.collect(0.25)
        if "released" in open(LOG).read():
            break
    t.collect(0.6)
    mark = len(t.raw)
    for _ in range(4):
        os.write(t.fd, b"\x1b[<35;-5;-5M\x1b[<32;-36;0M")
        t.collect(0.3)
    t.collect(0.6)
    after = t.raw[mark:]
    os.write(t.fd, b"\x1c")
    t.collect(1.0)
    t.close()
    kill(nm)
    return t.raw, after, open(LOG).read()


raw, after, log = lockrelease()
typed = [l for l in log.splitlines() if l.startswith("key [") and len(l) == len("key [x]")]
check("a program giving the pointer back with nothing drawn tells the display at once",
      "released" in log and raw.count(b"\x1b[?7701l") >= 1, (log, raw[-300:]))
check("and a held pointer's reports arriving after it are neither typed nor a "
      "place, and the display is told again to let go",
      not typed and "mouse press" not in log.split("released")[-1]
      and b"\x1b[?7701l" in after, (typed, log, after[-200:]))

# Which display is asked to hold the pointer, with two that can (Gitea
# #379): the one that was clicked. Blit sends a mouse report to the session
# under the pointer, not to the focused one, so motion over a second display
# after the click must not move the lock there -- Blit refuses it to a
# session without its focus, which is what the owner's three displays did.
def lockpair():
    nm = name()
    open(LOG, "w").close()
    p = os.path.join(D, "lp%s.hibr" % nm)
    open(p, "w").write(
        load("console") + "console open\nconsole mouse click\nconsole flush\n"
        + "i=0\nwhile [ $i -lt %d ]; do k := console key 250; " % (40 * SLOW)
        + 'case $k in "mouse press"*) break ;; esac; i=$((i + 1)); done\n'
        + "sleep %s\nconsole pointer lock on\nconsole flush\n" % (1.5 * SLOW)
        + 'echo "locked" >> ' + LOG + "\n"
        + "i=0\nwhile [ $i -lt %d ]; do console key 250; i=$((i + 1)); done\n" % (8 * SLOW)
        + "console close\n")
    one = os.path.join(D, "lp1%s.hibr" % nm)
    two = os.path.join(D, "lp2%s.hibr" % nm)
    open(one, "w").write(load("hold") + 'hold new -d %s "$HIBR" %s\n' % (nm, p)
                         + "sleep 0.8\nhold attach -m -n one %s 0 0\n" % nm)
    open(two, "w").write(load("hold") + "hold attach -m -n two %s 0 80\n" % nm)
    t1 = Term(one, rows=24, cols=60, settle=1.0, env={"TMPDIR": D}, caps=["lock"])
    for _ in range(int(8 * SLOW)):
        t1.collect(0.25)
    t2 = Term(two, rows=24, cols=60, settle=1.0, env={"TMPDIR": D}, caps=["lock"])
    for _ in range(int(8 * SLOW)):
        t2.collect(0.25)
        t1.collect(0.05)
    os.write(t1.fd, b"\x1b[<0;5;3M")
    t1.collect(0.3)
    for _ in range(4):
        os.write(t2.fd, b"\x1b[<35;9;9M")
        t2.collect(0.2)
    for _ in range(int(16 * SLOW)):
        t1.collect(0.25)
        t2.collect(0.05)
        if "locked" in open(LOG).read():
            break
    t1.collect(1.0)
    t2.collect(0.5)
    r1, r2 = t1.raw, t2.raw
    t2.quit(None, 0.5)
    t1.quit(None, 0.5)
    kill(nm)
    return r1, r2, open(LOG).read()


r1, r2, log = lockpair()
check("with two displays that can hold the pointer, the clicked one is asked, "
      "though the other attached later and sent motion since",
      "locked" in log and b"\x1b[?7701h" in r1 and b"\x1b[?7701h" not in r2,
      (log, b"\x1b[?7701h" in r1, b"\x1b[?7701h" in r2))

# A window's picture with another window over it, held (Gitea #374): the
# held program places it through its pane below the cells, the emulator keeps
# it as a picture under the text, and the attached display is sent it once,
# however many frames the window above it is drawn -- where over the text it
# was a new picture deleted before it was sent, every frame.
def lowheld():
    nm = name()
    p = os.path.join(D, "lo%s.hibr" % nm)
    s = (load("console", "img") + "console open\nconsole flush\n"
         # A display has to have said what a cell measures before a picture
         # can be pixels, and under the sanitizers the frames below would
         # all be drawn before one has attached.
         "j=0\nwhile [ $j -lt %d ]; do\n  g := console gfx\n" % (80 * SLOW)
         + "  case $g in none*) console key 100 ;; *) break ;; esac\n"
         "  j=$((j + 1))\ndone\n"
         "console pane w1 2 2 10 30\nconsole pane w2 6 20 6 16\n"
         "console pane raise w2\ni=0\nwhile [ $i -lt %d ]; do\n" % (30 * SLOW)
         +
         "  console pen default '#203040'; console fill -p w1 0 0 10 30 ' '\n"
         "  img draw %s 1 1 8 28 -m pixels -p w1\n" % GRAD
         + "  console pen default '#405060'; console fill -p w2 0 0 6 16 ' '\n"
         "  console put -p w2 1 1 TOP\n  console flush\n  console key 150\n"
         "  i=$((i + 1))\ndone\nconsole key 3000\nconsole close\n")
    open(p, "w").write(s)
    outer = os.path.join(D, "lw%s.hibr" % nm)
    open(outer, "w").write(load("hold") + 'hold new -d %s "$HIBR" %s\n'
                           % (nm, p) + "sleep 0.6\nhold attach %s\n" % nm)
    t = Term(outer, rows=24, cols=60, settle=1.0, cellw=8, cellh=16,
             env={"TMPDIR": D, "HIBR_GFX": "kitty"}, caps=["kitty"])
    for _ in range(int(40 * SLOW)):
        t.collect(0.25)
        if "TOP" in t.screen().text() and \
                any("a=T" in a for a in t.screen().apc):
            break
    # From the moment it is up: whatever an attach and its resize did
    # before that is the attach's, and what is checked is that the frames
    # after it -- the window over it drawn every one -- send nothing more.
    seen = len(t.screen().apcall)
    t.collect(1.5 * SLOW)
    sc = t.screen()
    t.close()
    kill(nm)
    return sc, sc.apcall[:seen], sc.apcall[seen:]


sc, first, after = lowheld()
lp = [a for a in first if "a=T" in a]
more = [a for a in after if "a=T" in a or ("a=d" in a and "d=I" in a)]
check("held, a window's picture under another window is sent and then kept",
      lp and not more, (lp, more))
check("below the cells, and the window over it is on top",
      lp and -1610612736 < int(re.search(r"z=(-?\d+)", lp[0]).group(1))
      < -1073741824 and "TOP" in sc.text(), (lp, sc.text()))
# A display hold has no list for -- a new attach, or one carried across
# `hold upgrade`, whose list does not survive it -- is told to drop every
# picture first (Gitea #382): the list is what hold deletes against, and
# the terminal may still hold what an earlier server put there, which
# nothing would ever take away. Three wallpapers a display, after a day's
# upgrades, and a closed window's page drawn over the desktop.
wa = [k for k, a in enumerate(first) if "a=d" in a and "d=A" in a]
tt = [k for k, a in enumerate(first) if "a=T" in a]
check("a display joining is told to drop what it held before its first picture",
      wa and tt and wa[0] < tt[0], first[:4])

# Leaner frames (Gitea #353): a screen of varied text in a colour scrolled a
# row each frame, held. Each move is the cheapest one, short gaps are drawn
# over and a blank run in a colour is one erase on a terminal that says its
# erase paints the pen's background -- and none of that may change a single
# cell of what the display shows. 0.99.312 drew this in about 17,000 bytes.
SCRW = "the quick brown fox jumps over a lazy dog while seven wizards hex".split()
SCRL = [" ".join(SCRW[(i * 7 + j * 3) % len(SCRW)] for j in range(2 + i % 8))
        for i in range(40)]


def scrolled(caps):
    nm = name()
    lf = os.path.join(D, "lines%s.txt" % nm)
    open(lf, "w").write("\n".join(SCRL) + "\n")
    p = os.path.join(D, "sc%s.hibr" % nm)
    open(p, "w").write(
        load("console") + "console open\nconsole flush\n"
        "mapfile -t L < %s\nk=0\nwhile [ $k -lt 15 ]; do\n" % lf
        + "  console pen '#d0d0d0' '#102030'; console fill 0 0 20 60 ' '\n"
        "  r=0; while [ $r -lt 20 ]; do console put $r 1 \"${L[$((r + k))]}\"; "
        "r=$((r + 1)); done\n  console flush; console key 120\n"
        "  k=$((k + 1))\ndone\nconsole key 6000\nconsole close\n")
    outer = os.path.join(D, "sw%s.hibr" % nm)
    open(outer, "w").write(load("hold") + 'hold new -d %s "$HIBR" %s\n'
                           % (nm, p) + "sleep 0.6\nhold attach %s\n" % nm)
    t = Term(outer, rows=20, cols=60, settle=1.0,
             env={"TMPDIR": D, "COLORTERM": None}, caps=caps)
    want = [(" " + SCRL[r + 14])[:60].rstrip() for r in range(20)]
    for _ in range(int(30 * SLOW)):
        t.collect(0.25)
        if [t.screen().row(r) for r in range(20)] == want:
            break
    t.collect(0.3)
    sc = t.screen()
    t.close()
    kill(nm)
    return sc, t.raw, want


sc, raw, want = scrolled(["bce", "rgb"])
check("scrolled text held is drawn exactly, glyphs and pens",
      [sc.row(r) for r in range(20)] == want and
      sc.style(5, 40)["bg"] == "#102030",
      ([sc.row(r) for r in range(3)], sc.p[5][40], sc.p[5][2]))
check("in fewer bytes than one absolute move per gap took: %d" % len(raw),
      len(raw) < 13500, len(raw))
check("a terminal whose erase paints the pen's background is sent erases",
      b"\x1b[K" in raw, raw[-200:])
sc, raw, want = scrolled(["rgb"])
check("one that did not say so is never sent an erase of a coloured blank, "
      "and is drawn exactly too",
      b"\x1b[K" not in raw and not re.search(rb"\x1b\[\d*X", raw)
      and [sc.row(r) for r in range(20)] == want, [sc.row(r) for r in range(3)])

# Each display at its own colour depth (Gitea #353): one whose terminal says
# it has 16 colours and no 24-bit is sent the standard sixteen, and still
# shows every glyph where it was. From the repaint that depth's arrival
# makes: the frame an attach sends at once goes before it, at 24-bit, so a
# quiet program is not left blank, and the repaint clears it.
sc, raw, want = scrolled(["colors=16"])
tail = raw[raw.rfind(b"\x1b[2J"):]
check("a 16-colour display of a held session is sent no 24-bit colour",
      b"\x1b[2J" in raw and b"38;2;" not in tail and b"48;2;" not in tail and
      [sc.row(r) for r in range(20)] == want, raw[-200:])

# A window's picture that changed only in part (Gitea #404): the held
# program edits it in place, hold's emulator keeps the edit with the
# picture, and a display whose own terminal said it can edit one is sent
# the edit alone, where one that cannot is sent the whole picture again.
GRAD2 = png("grad2.png", 48, 48, lambda x, y: (255, 255, 255) if 20 <= x < 26 and 20 <= y < 26
            else (x * 5 % 256, y * 5 % 256, 90))
EDBODY = (load("hold") + "console imgedit on\nconsole pane w1 2 2 10 30\n"
          "console put 0 0 'HELD edits'\n"
          "img draw %s 1 1 8 28 -m pixels -p w1\nconsole flush\n"
          "console key 1500 > /dev/null\n"
          "e := hold edits\necho \"edits $e\" >> %s\n"
          "case $e in *' no'*) console imgedit off ;; esac\n"
          "img draw %s 1 1 8 28 -m pixels -p w1\nconsole flush\n" % (GRAD, LOG, GRAD2))


def edits(caps):
    sc, log = run(EDBODY, gfx=None, caps=caps, settle=3000, until="HELD edits",
                  wait=60, pics=lambda s: any("a=f" in a and "i=4202" not in a for a in s.apc)
                  or len([a for a in s.apc if "a=T" in a]) >= 2)
    return sc, log


def kplaced(sc):
    return [a for a in sc.apc if "a=T" in a]


def kedited(sc):
    return [a for a in sc.apc if "a=f" in a and "i=4202" not in a]


sc1, log1 = edits(["kitty", "kedit"])
sc2, log2 = edits(["kitty"])
check("hold edits says whether each display can edit a picture in place",
      re.search(r"edits \S+ yes", log1) and re.search(r"edits \S+ no", log2), (log1, log2))
check("a held program's picture edited in place reaches a display that can "
      "edit as the edit alone",
      len(kplaced(sc1)) == 1 and len(kedited(sc1)) == 1, (kplaced(sc1), kedited(sc1)))
check("and a display that cannot is sent the whole picture again",
      len(kplaced(sc2)) == 2 and not kedited(sc2), (kplaced(sc2), kedited(sc2)))

# A film's frames go as an edit of the whole picture into the one image
# (0.99.396): on Blit each new image was a new texture and a placement torn
# down, every frame. hold's emulator keeps such an edit in place of the
# edits before it, so what it keeps for a display that joins later is the
# picture and its latest frame -- not every frame since it was placed --
# and only a server that says so (`hold frames`) is sent them.
GRAD3 = png("grad3.png", 48, 48, lambda x, y: (255 - x * 5 % 256, 255 - y * 5 % 256, 200))


def framesrun():
    open(LOG, "w").close()
    nm = name()
    body = ("f := hold frames\necho \"frames $f\" >> %s\n"
            "[ \"$f\" = yes ] && console imgedit whole\n"
            "console pane w1 2 2 10 30\nconsole put 0 0 'HELD frames'\n" % LOG)
    for g in (GRAD, GRAD3, GRAD, GRAD3):
        body += ("img draw %s 1 1 8 28 -m pixels -p w1\nconsole flush\n"
                 "console key 80 > /dev/null\n" % g)
    body += "echo drawn >> %s\n" % LOG
    one = os.path.join(D, "fone.hibr")
    two = os.path.join(D, "ftwo.hibr")
    open(one, "w").write(load("hold")
                         + 'hold new -d %s "$HIBR" %s\n' % (nm, inner(body, 12000, nm))
                         + "sleep 0.6\n"
                         + "hold attach -m -n one %s 0 0\n" % nm)
    open(two, "w").write(load("hold") + "hold attach -m -n two %s 0 0\n" % nm)
    t1 = Term(one, rows=24, cols=60, settle=1.0, cellw=8, cellh=16,
              env={"HIBR_GFX": "kitty", "TMPDIR": D}, caps=["kitty", "kedit"])
    for _ in range(24 * SLOW):
        t1.collect(0.25)
        if "drawn" in open(LOG).read():
            break
    t2 = Term(two, rows=24, cols=60, settle=1.0, cellw=8, cellh=16,
              env={"HIBR_GFX": "kitty", "TMPDIR": D}, caps=["kitty", "kedit"])
    for _ in range(16 * SLOW):
        t2.collect(0.25)
        if "HELD frames" in t2.text and kplaced(t2.screen()):
            break
    t2.collect(1.0)
    sc1, sc2 = t1.screen(), t2.screen()
    t2.quit(None, 0.5)
    t1.quit(None, 0.5)
    kill(nm)
    return sc1, sc2, open(LOG).read()


def ckey(ctrl, k):
    for f in ctrl.lstrip("G").split(";")[0].split(","):
        if f.startswith(k + "="):
            return f[len(k) + 1:]
    return None


fs1, fs2, flog = framesrun()
check("hold frames says the server keeps a whole edit in place of the ones before",
      "frames yes" in flog, flog)
check("a held film's frames reach a display as edits into the one picture",
      len(kplaced(fs1)) == 1 and len(kedited(fs1)) == 3
      and ckey(kedited(fs1)[-1], "s") == ckey(kplaced(fs1)[0], "s"),
      (kplaced(fs1), kedited(fs1)))
check("and a display joining afterwards is sent the picture and its last frame only",
      len(kplaced(fs2)) == 1 and len(kedited(fs2)) == 1, (kplaced(fs2), kedited(fs2)))

# Window pictures by descriptor through hold (Blit ADR 0202). Each display's
# own client dials its own Blit session's frame socket -- the held program's
# environment is frozen and names none of them -- and says so; the program
# hands its server each frame, the server keeps the newest and passes it to
# every display that can take one, and the a=p goes in the program's own
# output. Every display or none: one that cannot take frames puts every
# picture back on the terminal, so hold never needs an encoder of its own.
FRAMESRV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "frameserve.py")


def fdsrv(tag, mode=None):
    nm = "hibr-holdpix-%s-%d" % (tag, os.getpid())
    lg = os.path.join(D, "fs-%s.log" % tag)
    open(lg, "w").close()
    p = subprocess.Popen([sys.executable, FRAMESRV, nm, "tok", lg] + ([mode] if mode else []))
    for _ in range(50):
        if "listening" in open(lg).read():
            break
        time.sleep(0.05)
    return p, lg, {"BLIT_FRAME_SOCKET": "@" + nm, "BLIT_FRAME_TOKEN": "tok"}


def fdframes(lg):
    return [json.loads(l) for l in open(lg) if l.strip() and '"frame"' in l]


def fdrun(one_env, two_env):
    """A held program drawing two frames of one picture, a display attached
    from the start, and a second attaching once both have been drawn."""
    open(LOG, "w").close()
    nm = name()
    body = ("d := hold descriptors\necho \"fd [$d]\" >> %s\n"
            "case \"$d\" in ''|*' no'*) console imgfd off ;; *) console imgfd hold ;; esac\n"
            "console pane w1 2 2 10 30\nconsole put 0 0 'HELD fd'\n" % LOG)
    for g in (GRAD, GRAD3):
        body += ("img draw %s 1 1 8 28 -m pixels -p w1\nconsole flush\n"
                 "console key 120 > /dev/null\n" % g)
    body += "echo drawn >> %s\n" % LOG
    one = os.path.join(D, "done.hibr")
    two = os.path.join(D, "dtwo.hibr")
    open(one, "w").write(load("hold")
                         + 'hold new -d %s "$HIBR" %s\n' % (nm, inner(body, 12000, nm))
                         + "sleep 0.6\n"
                         + "hold attach -m -n one %s 0 0\n" % nm)
    open(two, "w").write(load("hold") + "hold attach -m -n two %s 0 0\n" % nm)
    t1 = Term(one, rows=24, cols=60, settle=1.0, cellw=8, cellh=16,
              env=dict({"HIBR_GFX": "kitty", "TMPDIR": D}, **one_env), caps=["kitty"])
    for _ in range(24 * SLOW):
        t1.collect(0.25)
        if "drawn" in open(LOG).read():
            break
    t1.collect(0.5)
    t2 = Term(two, rows=24, cols=60, settle=1.0, cellw=8, cellh=16,
              env=dict({"HIBR_GFX": "kitty", "TMPDIR": D}, **two_env), caps=["kitty"])
    for _ in range(16 * SLOW):
        t2.collect(0.25)
        if "HELD fd" in t2.text and [a for a in t2.screen().apc if "a=p" in a or "a=T" in a]:
            break
    t2.collect(1.0)
    sc1, sc2 = t1.screen(), t2.screen()
    t2.quit(None, 0.5)
    t1.quit(None, 0.5)
    kill(nm)
    return sc1, sc2, open(LOG).read()


def kplace(sc):
    return [a for a in sc.apc if "a=p" in a]


p1, lg1, e1 = fdsrv("a")
p2, lg2, e2 = fdsrv("b")
fd1, fd2, fdlog = fdrun(e1, e2)
for p in (p1, p2):
    p.terminate()
    p.wait()
f1, f2 = fdframes(lg1), fdframes(lg2)
check("hold descriptors says each display can take frames by descriptor",
      "fd [one yes]" in fdlog, fdlog)
check("a held window's picture reaches a Blit display as frames, only placed on its terminal",
      len(f1) == 2 and f1[1]["id"] == f1[0]["id"] and f1[1]["seq"] == f1[0]["seq"] + 1
      and len(kplace(fd1)) == 1 and not kplaced(fd1)
      and ckey(kplace(fd1)[0], "i") == str(f1[0]["id"]), (f1, fd1.apc))
check("and a display joining later is sent the placement and the newest frame alone",
      len(f2) == 1 and f2[0]["id"] == f1[0]["id"] and f2[0]["seq"] == f1[1]["seq"]
      and len(kplace(fd2)) == 1 and not kplaced(fd2), (f2, fd2.apc))
p1, lg1, e1 = fdsrv("c")
nofd1, nofd2, nolog = fdrun({}, e1)
p1.terminate()
p1.wait()
check("a display that cannot take frames puts the picture on the terminal for all",
      "fd [one no]" in nolog and not fdframes(lg1) and kplaced(nofd1)
      and not kplace(nofd1) and kplaced(nofd2) and not kplace(nofd2),
      (nolog, nofd1.apc, nofd2.apc))

# A frame goes only to a display the picture is on (0.99.400). In 0.99.399
# every frame went to every display that could take one, so a display the
# picture was never placed on was made an image nothing would ever delete,
# and one it had been taken off refused every frame after: on the owner's
# mini PC, a frame a tick refused and a video that never came back. Two
# displays side by side, each with a Blit session of its own; the picture
# is on the first, and the second's session must hear nothing.
def sidebyside(env1, env2):
    open(LOG, "w").close()
    nm = name()
    # Both displays listed is not both displays answered: the second's
    # frame socket says hello after it has joined, so under a gate's load
    # `hold descriptors` once read "two no" -- wait for the answers, for
    # as long as a loaded gate may take to start the second display; the
    # wait ends at the answers, so the bound costs nothing.
    body = ("i=0\nwhile [ $i -lt %d ]; do d := hold descriptors 2> /dev/null; "
            "n=0; while read -r x y; do [ \"$y\" = yes ] && n=$((n + 1)); done <<< \"$d\"; "
            "[ $n -ge 2 ] && break; console key 100 > /dev/null; i=$((i + 1)); done\n"
            "d := hold descriptors\necho \"fd [$d]\" >> %s\n"
            "case \"$d\" in ''|*' no'*) console imgfd off ;; *) console imgfd hold ;; esac\n"
            "console pane w1 2 2 10 30\nconsole put 0 0 'HELD side'\n" % (200 * SLOW, LOG))
    for g in (GRAD, GRAD3):
        body += ("img draw %s 1 1 8 28 -m pixels -p w1\nconsole flush\n"
                 "console key 150 > /dev/null\n" % g)
    body += "echo drawn >> %s\n" % LOG
    one = os.path.join(D, "sone.hibr")
    two = os.path.join(D, "stwo.hibr")
    open(one, "w").write(load("hold")
                         + 'hold new -d %s "$HIBR" %s\n' % (nm, inner(body, 12000, nm))
                         + "sleep 0.6\n"
                         + "hold attach -m -n one %s 0 0\n" % nm)
    open(two, "w").write(load("hold") + "hold attach -m -n two %s 0 60\n" % nm)
    t1 = Term(one, rows=24, cols=60, settle=1.0, cellw=8, cellh=16,
              env=dict({"HIBR_GFX": "kitty", "TMPDIR": D}, **env1), caps=["kitty"])
    t1.collect(1.0)
    t2 = Term(two, rows=24, cols=60, settle=1.0, cellw=8, cellh=16,
              env=dict({"HIBR_GFX": "kitty", "TMPDIR": D}, **env2), caps=["kitty"])
    for _ in range(120 * SLOW):
        t1.collect(0.1)
        t2.collect(0.1)
        if "drawn" in open(LOG).read():
            break
    t1.collect(0.5)
    t2.collect(0.5)
    sc1, sc2 = t1.screen(), t2.screen()
    t2.quit(None, 0.5)
    t1.quit(None, 0.5)
    kill(nm)
    return sc1, sc2, open(LOG).read()


# The second display's Blit answers its hello 0.4 s late, so that the
# second display has joined before it can say it takes frames: the window
# the program's wait for both answers is there for (Gitea #420) is open on
# every run, not only under a gate's load -- and far enough inside the
# client's own 2 s for the hello that a loaded box does not push it past.
p1, lg1, e1 = fdsrv("s1")
p2, lg2, e2 = fdsrv("s2", "hello=0.4")
sd1, sd2, sdlog = sidebyside(e1, e2)
for p in (p1, p2):
    p.terminate()
    p.wait()
f1, f2 = fdframes(lg1), fdframes(lg2)
check("a picture on one of two displays sends its frames to that display",
      "fd [" in sdlog and " no" not in sdlog and len(f1) >= 2 and kplace(sd1),
      (sdlog, f1, sd1.apc))
check("and none to the display it is not on, which is sent no picture at all",
      not f2 and not kplace(sd2) and not kplaced(sd2), (f2, sd2.apc))

# `hold upgrade` -- which Restart Desktop does whenever the session's server
# is older than the desktop -- carries each display's own answers across: a
# display that can edit pictures in place still can afterwards. It used to
# read "no" until it attached again, so on the owner's mini PC every film's
# frame after a restart went out as a new picture (0.99.397).
UPBODY = ("e := hold edits\necho \"pre [$e]\" >> %s\n"
          "hold upgrade\n"
          "i=0\nwhile [ $i -lt 40 ]; do e := hold edits 2> /dev/null && break; "
          "console key 100 > /dev/null; i=$((i + 1)); done\n"
          "echo \"post [$e]\" >> %s\nconsole put 0 0 'HELD up'\nconsole flush\n"
          % (LOG, LOG))
sc, uplog = run(UPBODY, caps=["kitty", "kedit"], until="HELD up", wait=60)
check("a display's answers survive hold upgrade: it can still edit pictures in place",
      re.search(r"pre \[\S* ?yes\]", uplog) and re.search(r"post \[\S* ?yes\]", uplog), uplog)

# A display joining above (Gitea #257's negative row, how the Control Panel
# and Blit stack displays) moves every display down in the union. hold
# moved them and not what the program had drawn, so until the desktop drew
# again each display was shown the part above its own -- and the clear a
# resize asks for went out on its own ahead of the frame: the primary was
# sent a blank screen, every row of it erased, at every login with stacked
# displays. Now what was drawn moves with the displays and the clear goes
# inside the frame, so a display that was there is never blanked.
def joinabove():
    nm = name()
    sess = os.path.join(D, "above%s.hibr" % nm)
    open(sess, "w").write(load("console") + ". %s\n" % sx.tree("programs/desktop/desktop.hibr")
        + "dt_open || exit 1\ndt_new Note 8 30 4 6\ndt_run\ndt_close\n")
    one = os.path.join(D, "aone%s.hibr" % nm)
    two = os.path.join(D, "atwo%s.hibr" % nm)
    open(one, "w").write(load("hold") + 'hold new -d %s "$HIBR" %s\n' % (nm, sess)
                         + "sleep 0.8\nhold attach -m -n one %s 0 0\n" % nm)
    open(two, "w").write(load("hold") + "hold attach -m -n two %s -24 0\n" % nm)
    t1 = Term(one, rows=24, cols=80, settle=1.0, env={"TMPDIR": D})
    for _ in range(int(24 * SLOW)):
        t1.collect(0.25)
    m1 = len(t1.raw)
    t2 = Term(two, rows=24, cols=80, settle=1.0, env={"TMPDIR": D})
    for _ in range(int(40 * SLOW)):
        t1.collect(0.05)
        t2.collect(0.01)
    raw = t1.raw[m1:]
    sc = t1.screen()
    t2.quit(None, 0.5)
    t1.quit(None, 0.5)
    kill(nm)
    worst = max([f.count(b"\x1b[K") for f in raw.split(b"\x1b[?2026h")] or [0])
    return worst, sc


worst, sc = joinabove()
check("a display joining above is never a blank screen on the display already "
      "there, which keeps its windows where they were",
      worst < 12 and sc.find("┤ Note ├") == (4, 8), (worst, sc))

# Blit's performance panel (Blit ADR 0203): a held program's status reaches
# the Blit a display is on through hold, both ways -- the client reads
# `HUD1 on` off its frame socket and tells the server, the program asks the
# server with `console hud`, and its `console status` goes back the same way
# as STA1. When the panel goes, nothing more is sent. The stand-in shows the
# panel while its LOG.hud exists, and checks STA1 as Blit does.
def hudrun(mode, wait_on):
    open(LOG, "w").close()
    nm = name()
    p, lg, env = fdsrv("hud" + (mode or ""), mode)
    open(lg + ".hud", "w").close()
    body = ("i=0\nwhile [ $i -lt %d ]; do h := console hud; [ \"$h\" = on ] && break; "
            "console key 100 > /dev/null; i=$((i + 1)); done\n"
            "echo \"hud $h\" >> %s\n"
            "console status 'fps=12 wakes=3' 'held=0'; echo \"sent $?\" >> %s\n"
            "i=0\nwhile [ $i -lt %d ]; do [ -e %s.hud ] || break; console key 100 > /dev/null; "
            "i=$((i + 1)); done\n"
            "i=0\nwhile [ $i -lt %d ]; do h := console hud; [ \"$h\" = off ] && break; "
            "console key 100 > /dev/null; i=$((i + 1)); done\n"
            "console status 'fps=0'; echo \"after $h $?\" >> %s\n"
            % (wait_on * SLOW, LOG, LOG, 60 * SLOW, lg, 40 * SLOW, LOG))
    one = os.path.join(D, "hud%s.hibr" % nm)
    open(one, "w").write(load("hold")
                         + 'hold new -d %s "$HIBR" %s\n' % (nm, inner(body, 12000, nm))
                         + "sleep 0.6\n"
                         + "hold attach -m -n one %s 0 0\n" % nm)
    t = Term(one, rows=24, cols=60, settle=1.0, cellw=8, cellh=16,
             env=dict({"HIBR_GFX": "kitty", "TMPDIR": D}, **env), caps=["kitty"])
    for _ in range(int(40 * SLOW)):
        t.collect(0.25)
        if "sent" in open(LOG).read():
            break
    os.unlink(lg + ".hud")
    for _ in range(int(40 * SLOW)):
        t.collect(0.25)
        if "after" in open(LOG).read():
            break
    t.quit(None, 0.5)
    kill(nm)
    p.terminate()
    p.wait()
    return open(LOG).read(), [json.loads(l) for l in open(lg) if l.strip()]


hl, fl = hudrun(None, 60)
st = [x for x in fl if x["kind"] == "status"]
check("a held program is told Blit's performance panel asks for its status",
      "hud on" in hl and {"kind": "hello", "version": 6} in fl, (hl, fl))
check("and its status reaches that Blit through hold as STA1, line for line",
      "sent 0" in hl and len(st) == 1 and st[0]["lines"] == ["fps=12 wakes=3", "held=0"]
      and not [x for x in fl if x.get("why") == "status"], (hl, fl))
check("and when the panel goes it is told so, and a status goes nowhere",
      "after off 1" in hl and len(st) == 1, (hl, fl))
hl, fl = hudrun("old", 15)
check("a Blit older than version 5 refuses the hello, and is never sent a status",
      "hud off" in hl and "sent 1" in hl
      and [x for x in fl if x.get("why") == "hello-version" and x.get("version") == 5]
      and not [x for x in fl if x["kind"] == "status" or x.get("why") == "status"],
      (hl, fl))

# And the whole of it where the owner uses it: a desktop held, a display
# attaching from a Blit session whose panel is up. The desktop learns its
# display has a frame socket when it reads its displays (hold descriptors),
# asks hold's server, and its eight lines reach that Blit.
def hudheld():
    nm = name()
    p, lg, env = fdsrv("hudd")
    open(lg + ".hud", "w").close()
    sess = os.path.join(D, "hudd%s.hibr" % nm)
    open(sess, "w").write(load("console") + ". %s\n" % sx.tree("programs/desktop/desktop.hibr")
        + "dt_open || exit 1\ndt_new Note 8 30 4 6\ndt_run\ndt_close\n")
    one = os.path.join(D, "huddone%s.hibr" % nm)
    open(one, "w").write(load("hold") + 'hold new -d %s "$HIBR" %s\n' % (nm, sess)
                         + "sleep 0.8\nhold attach -m -n one %s 0 0\n" % nm)
    t = Term(one, rows=24, cols=80, settle=1.0, env=dict({"TMPDIR": D}, **env))
    for _ in range(int(60 * SLOW)):
        t.collect(0.25)
        if len([l for l in open(lg) if '"status"' in l]) >= 2:
            break
    t.quit(None, 0.5)
    kill(nm)
    p.terminate()
    p.wait()
    return [json.loads(l) for l in open(lg) if l.strip()]


fl = hudheld()
st = [x["lines"] for x in fl if x["kind"] == "status"]
check("a held desktop sends Blit's panel its eight lines through hold",
      len(st) >= 1 and all(len(h) == 8 and h[0].startswith("fps=") and h[7].startswith("flush=")
                           for h in st), fl)

# A font size changing under an idle desktop (Gitea #410). The frame the
# resize brings has the same rows and columns, so the wallpaper only keeps;
# the keep fails on the new cell size, and the picture was then deleted and
# not sent again until the icons' rescan drew a frame, up to five seconds on.
nm = name()
sess = os.path.join(D, "cell%s.hibr" % nm)
open(sess, "w").write(
    load("console") + ". %s\n" % sx.tree("programs/desktop/desktop.hibr")
    + "DT_WALLIMG=%s\nDT_IMGMODE=auto\nDT_WALLMODE=stretch\n"
    % sx.tree("tests/img-quad.jpg")
    + "dt_open || exit 1\ndt_run\ndt_close\n")
first = os.path.join(D, "cellf%s.hibr" % nm)
open(first, "w").write(load("hold") + 'hold new -d %s "$HIBR" %s\n' % (nm, sess)
                       + "sleep 0.8\nhold attach -m -n one %s 0 0\n" % nm)
t = Term(first, rows=24, cols=80, settle=1.0, cellw=9, cellh=18,
         env={"TMPDIR": D}, caps=["kitty"])
for _ in range(int(32 * SLOW)):
    t.collect(0.25)
    if t.raw.count(b"a=T"):
        break
# At once: a wallpaper painted over a second ago paints again whatever it is
# asked, and only one painted just now tries to keep.
mark = len(t.raw)
t.resize(24, 80, 9, 17)
for _ in range(int(12 * SLOW)):
    t.collect(0.25)
    if b"a=T" in bytes(t.raw[mark:]):
        break
got = bytes(t.raw[mark:])
t.quit(None, 0.5)
kill(nm)
check("a new cell size sends the wallpaper again at once, not at the next rescan",
      b"a=T" in got, got[-200:])

# A shadow the terminal draws (Blit's SGR 66) reaches a client through hold's
# emulator, which redraws: dropped there, a held desktop has none.
sc, log = run('console put 1 1 HELD\nconsole shadow 2 2 1 1 2 1 0 "#000000"\n'
              'console shadow 3 2 1 3 3 1 1\nconsole flush\n')
pens = " ".join(str(p) for row in sc.p for p in row)
check("a shadow attribute crosses hold with its kind, width and inset",
      "66:2:1:0" in pens and "66:3:1:1" in pens, pens[:300])

# A display whose mode changes under a running held desktop (Blit #60):
# 1920x1080 to 1280x720 and back, which reaches hibr as nothing more than
# that client's terminal resizing -- fewer rows and columns at the same
# cell size. A cell of 24 by 45 pixels makes 1920x1080 an 80 by 24 grid and
# 1280x720 a 53 by 16 one. The second display sits to the right of the
# primary and holds three windows: one that fits the smaller mode, one
# wider than it (70 columns against 53), and one below and right of where
# the smaller mode ends. After each resize the rectangles the desktop holds
# (DT_DISPLAYS, written out by a ticker whenever it changes) and the ones
# its control socket answers have to be the client's new size, the primary
# has to be left exactly as it was, and every window has to be somewhere a
# person can reach it: wholly inside one display, its title bar -- title
# and buttons -- on that display's screen.
RCELL = (24, 45)
RBIG, RSMALL = (24, 80), (16, 53)
RBTN = "┤□ _ x├"
RWINS = {"Wide": (2, 86, 8, 70), "Small": (10, 84, 5, 24), "Far": (17, 136, 6, 20)}


def rsnapread(path):
    """The desktop's own DT_DISPLAYS, and its primary, as the ticker last
    wrote them: [(row, col, rows, cols)], (row, col, rows, cols)."""
    try:
        last = open(path).read().strip().split("\n")[-1]
    except OSError:
        return None, None
    if "|" not in last:
        return None, None
    disp, pri = last.split("|")[:2]
    w = disp.split()
    rects = [tuple(int(x) for x in w[i:i + 4]) for i in range(0, len(w) - 4, 5)]
    return rects, tuple(int(x) for x in pri.split())


def rctl(nm, *a):
    """desktop ctl, against this session's own control socket."""
    r = subprocess.run([sx.HIBR, sx.tree("programs/desktop/lib/ctl.hibr"),
                        "--session", nm] + list(a), env=dict(os.environ, TMPDIR=D),
                       capture_output=True, text=True, timeout=20)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"raw": r.stdout + r.stderr}


def rrects(j):
    """name -> (row, col, rows, cols, primary), from desktop ctl displays."""
    return {d["name"]: (d["row"], d["col"], d["rows"], d["cols"], d["primary"])
            for d in j.get("displays", [])}


def rplaced(wins, rects, screens):
    """For each window from desktop ctl windows: the display (name) that
    holds it whole, and whether its title bar -- the title and the buttons
    at its end -- is on that display's screen on the window's own top row,
    inside the window's own columns; or None and where the window is."""
    out = {}
    for w in wins:
        t = w["title"]
        r, c, h, wd = w["row"], w["col"], w["h"], w["w"]
        home = None
        for nm, (dr, dc, drows, dcols, _) in rects.items():
            if dr <= r and dc <= c and r + h <= dr + drows and c + wd <= dc + dcols:
                home = nm
                break
        if home is None:
            out[t] = (None, "at %d,%d %dx%d, inside no display of %s"
                      % (r, c, h, wd, rects))
            continue
        dr, dc = rects[home][:2]
        line = screens[home].row(r - dr)
        i = line.find("┤ %s ├" % t)
        b = line.find(RBTN, max(i, 0))
        out[t] = (home, i >= 0 and b >= 0 and dc + i >= c
                  and dc + b + len(RBTN) <= c + wd)
    return out


def dispresize(steps=(RSMALL, RBIG)):
    """Display two through the sizes in steps, each a (rows, cols); a step
    ("move", title, row, col) moves that window as a person would, through
    dt_move. What look() saw before and after each size, in order."""
    nm = name()
    snap = os.path.join(D, "rsnap%s" % nm)
    rmv = os.path.join(D, "rmove%s" % nm)
    sess = os.path.join(D, "rdesk%s.hibr" % nm)
    mk = "".join("dt_new %s %d %d %d %d; " % (t, h, w, r, c)
                 for t, (r, c, h, w) in RWINS.items())
    open(sess, "w").write(
        load("console") + ". %s\n" % sx.tree("programs/desktop/desktop.hibr")
        + "DT_BARTIME=HELD\nRSNAP=\nRWINS=\n"
        + "rsnap() { local s=\"${DT_DISPLAYS[*]}|$DT_PRIMARY_ROW $DT_PRIMARY_COL "
        + "$DT_PRIMARY_H $DT_PRIMARY_W\"; [ \"$s\" = \"$RSNAP\" ] && return 0; "
        + "RSNAP=$s; echo \"$s\" >> %s; }\n" % snap
        + "rwins() { [ -n \"$RWINS\" ] && return 0; [ \"${#DT_DISPLAYS[@]}\" -ge 2 ] "
        + "|| { dt_want 200; return 0; }; RWINS=1; %sdt_want 30; }\n" % mk
        + "rmove() { dt_want 300; [ -f %s ] || return 0; local t r c id; read -r t r c < %s; " % (rmv, rmv)
        + "rm -f %s; dt_wins; for id in \"${DT_WINS[@]}\"; do " % rmv
        + "[ \"${DT[$id][\"title\"]}\" = \"$t\" ] || continue; "
        + "if [ \"$r\" = zoom ]; then dt_zoom \"$id\"; else dt_move \"$id\" \"$r\" \"$c\"; fi; done; "
        + "dt_want 30; }\n"
        + "dt_ticker rsnap\ndt_ticker rwins\ndt_ticker rmove\n"
        + "dt_open || exit 1\ndt_new Stay 8 30 4 6\ndt_run\ndt_close\n")
    one = os.path.join(D, "rone%s.hibr" % nm)
    two = os.path.join(D, "rtwo%s.hibr" % nm)
    open(one, "w").write(load("hold") + 'hold new -d %s "$HIBR" %s\n' % (nm, sess)
                         + "sleep 0.8\nhold attach -m -n one %s 0 0\n" % nm)
    open(two, "w").write(load("hold") + "hold attach -m -n two %s 0 80\n" % nm)
    t1 = Term(one, rows=24, cols=80, settle=1.0, cellw=RCELL[0], cellh=RCELL[1],
              env={"TMPDIR": D})
    for _ in range(int(16 * SLOW)):
        t1.collect(0.25)
    t2 = Term(two, rows=RBIG[0], cols=RBIG[1], settle=1.0, cellw=RCELL[0],
              cellh=RCELL[1], env={"TMPDIR": D})

    def settle(size):
        """Collect both until the desktop holds display two at size, its
        windows are drawn and nothing more is arriving; bounded."""
        for _ in range(int(60 * SLOW)):
            t1.collect(0.1)
            t2.collect(0.1)
            rects, _ = rsnapread(snap)
            if rects and (0, 80) + size in rects and len(rects) == 2 \
                    and t2.screen().find("┤ Small ├"):
                break
        # Quiet is both screens unchanged, not no bytes: rmove asks for a
        # frame every 300 ms, so bytes never stopped and this always ran
        # its whole 6 s, 192 s of a run (2026-12-05).
        n = None
        for _ in range(int(20 * SLOW)):
            now = (t1.screen().dump(), t2.screen().dump())
            if now == n:
                break
            n = now
            t1.collect(0.3)
            t2.collect(0.3)

    def look(tag, mark=0):
        """What the desktop holds and both screens show. The resized
        display's screen is built from what it was sent since the resize
        alone -- its first frame at a new size is a whole repaint -- so a
        cell left over from before cannot pass for one drawn after."""
        rects, pri = rsnapread(snap)
        j = rctl(nm, "displays")
        w = rctl(nm, "windows").get("windows", [])
        ctlr = rrects(j)
        s1 = t1.screen()
        s2 = sx.Screen(t2.rows, t2.cols).feed(t2.raw[mark:].decode("utf8", "replace"))
        return {"tag": tag, "dt": rects, "pri": pri, "ctl": ctlr, "wins": w,
                "s1": s1, "s2": s2,
                "placed": rplaced(w, ctlr, {"one": s1, "two": s2})}

    settle(RBIG)
    r = [look("before")]
    size = RBIG
    for st in steps:
        if st[0] in ("move", "zoom"):
            if st[0] == "zoom":
                open(rmv, "w").write("%s zoom 0\n" % st[1])
            else:
                open(rmv, "w").write("%s %d %d\n" % st[1:])
            for _ in range(int(40 * SLOW)):
                t1.collect(0.1)
                t2.collect(0.1)
                if not os.path.exists(rmv):
                    break
            settle(size)
            continue
        size = st
        mark = len(t2.raw)
        t2.resize(size[0], size[1], RCELL[0], RCELL[1])
        settle(size)
        r.append(look("%dx%d" % (size[1], size[0]), mark))
    if steps and steps[-1][0] in ("move", "zoom"):
        r.append(look("after " + steps[-1][0]))
    t2.quit(None, 0.5)
    t1.quit(None, 0.5)
    kill(nm)
    return r


def rshow(o):
    return "%s: DT_DISPLAYS %s primary %s; ctl %s; windows %s; placed %s\n%s\n%s" % (
        o["tag"], o["dt"], o["pri"], o["ctl"],
        [(w["title"], w["row"], w["col"], w["h"], w["w"]) for w in o["wins"]],
        o["placed"], o["s1"].dump(), o["s2"].dump())


r0, r1, r2 = dispresize()
ONE, TWO = (0, 0) + RBIG, (0, 80)
check("a display whose mode shrinks under a held desktop is held by the "
      "desktop at its new size, beside the primary",
      r0["dt"] == [ONE, TWO + RBIG] and r1["dt"] == [ONE, TWO + RSMALL]
      and r1["ctl"].get("two") == TWO + RSMALL + (False,), rshow(r1))
check("and the primary is untouched by it: the same rectangle, the same "
      "screen, its window where it was",
      r1["ctl"].get("one") == r0["ctl"].get("one") == ONE + (True,)
      and r1["pri"] == r0["pri"] == ONE and r1["s1"].text() == r0["s1"].text()
      and [w for w in r1["wins"] if w["title"] == "Stay"]
      == [w for w in r0["wins"] if w["title"] == "Stay"], rshow(r1))
check("every window is reachable before the change: each wholly inside a "
      "display, its title bar on that display's screen",
      sorted(r0["placed"]) == sorted(list(RWINS) + ["Stay"])
      and all(v[0] and v[1] is True for v in r0["placed"].values()), rshow(r0))
check("after it, a window that fits the smaller mode is still inside it, its "
      "title bar on that display's screen",
      r1["placed"].get("Small") == ("two", True), rshow(r1))
# A person at the smaller mode needs every window inside it: a title bar
# whose buttons are past the display's edge cannot be closed or zoomed from
# there, and a window wholly past it cannot be reached at all.
check("and the window wider than the smaller mode is brought inside it, "
      "its title bar and buttons on its screen",
      r1["placed"].get("Wide") == ("two", True), rshow(r1))
check("and the window past the smaller mode's edge is brought inside it, "
      "its title bar on its screen",
      r1["placed"].get("Far") == ("two", True), rshow(r1))
check("and back at the first mode, the display is its first rectangle again "
      "and the primary still untouched",
      r2["dt"] == r0["dt"] == [ONE, TWO + RBIG] and r2["ctl"] == r0["ctl"]
      and r2["pri"] == ONE and r2["s1"].text() == r0["s1"].text(), rshow(r2))
check("with every window reachable there too",
      sorted(r2["placed"]) == sorted(list(RWINS) + ["Stay"])
      and all(v[0] and v[1] is True for v in r2["placed"].values()), rshow(r2))


def rgeom(o, t):
    """A window's rectangle as row, col, rows, cols, from desktop ctl."""
    return [(w["row"], w["col"], w["h"], w["w"]) for w in o["wins"] if w["title"] == t]


def rwas(t):
    r, c, h, w = RWINS[t]
    return [(r, c, h, w)]


# A display mode tried and taken back -- Blit applies one provisionally
# and reverts it unless it is confirmed -- or one attach from a smaller
# machine: the windows the smaller size moved or made smaller go back to
# exactly where they were once their display holds them again.
check("and back at the first mode, the windows the smaller one moved and "
      "narrowed are where they were before it, exactly",
      rgeom(r2, "Wide") == rwas("Wide") and rgeom(r2, "Far") == rwas("Far")
      and rgeom(r2, "Small") == rwas("Small"), rshow(r2))
# But a window the person moved meanwhile is theirs: growing back leaves it
# where they put it.
h0, h1, h2 = dispresize((RSMALL, ("move", "Wide", 5, 80), RBIG))
check("a window moved by hand at the smaller mode stays where it was put "
      "when the display grows back, the others back where they were",
      rgeom(h1, "Wide") == [(2, 80, 8, 53)] and rgeom(h2, "Wide") == [(5, 80, 8, 53)]
      and rgeom(h2, "Far") == rwas("Far"), rshow(h2))
# Two smaller modes in a row, and back: what returns is where the windows
# were before the first, not the size between.
RMID = (20, 60)
m0, m1, m2, m3 = dispresize((RMID, RSMALL, RBIG))
check("through two smaller modes and back, every window returns to where it "
      "was before the first",
      all(rgeom(m3, t) == rwas(t) for t in RWINS)
      and rgeom(m1, "Wide") != rwas("Wide") and rgeom(m2, "Wide") != rgeom(m1, "Wide"),
      rshow(m1) + "\n" + rshow(m2) + "\n" + rshow(m3))
# And where a zoomed window goes back to: zoomed, the display smaller and
# then its first size again, Zoom taken off puts the window exactly where it
# was before it was zoomed, not where the smaller size had pulled that place.
z0, z1, z2, z3 = dispresize((("zoom", "Wide"), RSMALL, RBIG, ("zoom", "Wide")))
check("a window zoomed through a smaller mode and back, un-zoomed, is where it "
      "was before the zoom, exactly",
      rgeom(z1, "Wide") == [(0, 80, 16, 53)] and rgeom(z2, "Wide") == [(0, 80, 24, 80)]
      and rgeom(z3, "Wide") == rwas("Wide"), rshow(z1) + "\n" + rshow(z2) + "\n" + rshow(z3))

# A window dragged moves its picture, not its bytes (Gitea #690): hold
# copied every picture out of its emulator and hashed it whole, for every
# display, on every step -- a full core while a Browser window was dragged
# across three displays. The emulator says when a picture's bytes change
# and hold works them out once; so across a drag the count of picture
# bytes it copied stays where it was, and the display is still sent each
# move. A count, not a clock: what a loaded box does to time is not this.
DRAGPNG = png("drag.png", 400, 320, lambda x, y: ((x * 7 + y) % 256, (x ^ y) % 256, y % 256))
dnm = name()
dmark = os.path.join(D, "drag")
dprog = os.path.join(D, "dragp.hibr")
open(dprog, "w").write(
    load("console", "img") + "console open\n"
    + "i=0\nwhile [ $i -lt %d ]; do g := console gfx; case $g in none*) ;; *) break ;; esac; "
      "console key 100 > /dev/null; i=$((i + 1)); done\n" % (120 * SLOW)
    + "console put 0 0 'HELD DRAG'\nconsole pane w1 2 2 20 50\n"
    + "img draw %s 0 0 20 50 -m pixels -p w1\nconsole flush\n" % DRAGPNG
    + "i=0\nwhile [ ! -e %s.go ] && [ $i -lt %d ]; do console key 100 > /dev/null; i=$((i + 1)); done\n"
      % (dmark, 300 * SLOW)
    + "n=0\nwhile [ $n -lt 20 ]; do\n  console pane w1 $((2 + n %% 3)) $((2 + n %% 5)) 20 50\n"
      "  img draw %s 0 0 20 50 -m pixels -p w1\n  console flush\n  console key 30 > /dev/null\n"
      "  n=$((n + 1))\ndone\n" % DRAGPNG
    + "echo done > %s.done\n" % dmark
    + "i=0\nwhile [ $i -lt %d ]; do console key 1000 > /dev/null; i=$((i + 1)); done\nconsole close\n"
      % (20 * SLOW))
douter = os.path.join(D, "drago.hibr")
open(douter, "w").write(load("hold") + 'hold new -d %s "$HIBR" %s\nsleep 0.6\nhold attach %s\n'
                        % (dnm, dprog, dnm))
dt = Term(douter, rows=30, cols=70, settle=1.0, cellw=8, cellh=16,
          env={"TMPDIR": D, "HIBR_GFX": "kitty"})


def copied():
    r = subprocess.run([sx.HIBR, "-c", "need hold; hold stats -c %s" % dnm],
                       capture_output=True, text=True, env=dict(os.environ, TMPDIR=D))
    m = re.match(r"copied (\d+)$", r.stdout.strip())
    return int(m.group(1)) if m else None


for _ in range(80 * SLOW):
    dt.collect(0.1)
    if dt.screen().images:
        break
# Settled first: the count read twice the same, so a late full send after
# the attach is not taken for the drag's.
c0, prev = None, -1
for _ in range(50 * SLOW):
    dt.collect(0.2)
    c0 = copied()
    if c0 is not None and c0 == prev:
        break
    prev = c0
p0 = len([x for x in dt.screen().apcall if "a=p" in x])
open(dmark + ".go", "w").close()
for _ in range(200 * SLOW):
    dt.collect(0.1)
    if os.path.exists(dmark + ".done"):
        break
dt.collect(0.5)
c1, p1 = copied(), len([x for x in dt.screen().apcall if "a=p" in x])
check("a picture dragged twenty steps is sent as twenty moves, its bytes copied out of the emulator not once",
      c0 is not None and c0 > 0 and c1 == c0 and p1 - p0 >= 15, (c0, c1, p0, p1))
dt.quit(None, 0.3)
kill(dnm)

shutil.rmtree(D, True)
report(129)
