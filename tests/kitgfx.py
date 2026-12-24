#!/usr/bin/env python3
"""Pictures as pixels the terminal keeps: the kitty graphics protocol.

    python3 tests/kitgfx.py [path-to-hibr]

kitty has never drawn a sixel and says so, which is why this exists: on the
one terminal most likely to be in front of a person, the sixel path put a
bitmap nothing rendered and the console then refused to paint the cells
underneath it -- a blank rectangle. The protocol here is an object, not
paint, and that difference is the whole of what is checked:

  - a picture is one placement with an id of its own, whatever its size,
    chunked at 4096 base64 bytes and ending with m=0;
  - the text around it is text, and the cells it covers are left alone;
  - the same picture again costs nothing;
  - a different picture in the same rectangle *replaces* it, keeping the id,
    rather than deleting and placing again;
  - text drawn through it brings the text back -- and because the terminal
    would otherwise keep showing it, a delete goes out in the same frame;
  - closing the display deletes everything it was holding;
  - a picture that owns its cells is not asked to go below the glyphs, which
    is what z=-1 is for and only a page with a text layer wants;
  - a pane's own corner, and a refusal past its edge;
  - `console gfx` names the protocol, and nothing is sent to a terminal
    that does not say what a cell measures.

The harness keeps APC payloads out of its screen model (Screen.apc,
Screen.images), so a check asks what was asked for rather than grepping the
raw stream.
"""
import base64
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
D = tempfile.mkdtemp(prefix="hibr-kitgfx-")
CELL = (8, 16)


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
FLAT = png("flat.png", 16, 16, lambda x, y: (10, 200, 10))


def run(body, cell=CELL, gfx="kitty", rows=24, cols=60, settle=1.0,
        bg=None, pal=None, raw=False, caps=None, term=None, env=None):
    """Run a console script on a pty that says what a cell measures -- and,
    given bg, on one that answers a colour query the way a real terminal
    does. raw answers the bytes as well as the screen."""
    p = os.path.join(D, "s.hibr")
    open(p, "w").write("%sconsole open\n%sconsole close\n"
                       % (load("console", "img"), body))
    env = dict(env or {})
    if gfx is not None:
        env["HIBR_GFX"] = gfx
    if term:
        env["TERM"] = term
    t = Term(p, rows=rows, cols=cols, settle=settle,
             cellw=cell[0], cellh=cell[1], env=env, bg=bg, pal=pal,
             caps=caps)
    t.collect(0.8)
    sc = t.screen()
    out = t.out
    t.quit(None, 0.5)
    return (sc, out) if raw else sc


def key(ctrl, k):
    """One key's value out of an APC control string: key("Ga=T,i=7", "i")."""
    for f in ctrl.lstrip("G").split(","):
        if f.startswith(k + "="):
            return f[len(k) + 1:]
    return None


def bg(sc, r, c):
    """A cell's background as (r, g, b), or None when it has none of its own
    -- which is the whole contract a wallpaper rests on: a cell with no
    background colour is one the terminal composites the picture through."""
    m = re.search(r"48;2;(\d+);(\d+);(\d+)", sc.p[r][c] or "")
    return tuple(int(x) for x in m.groups()) if m else None


def places(sc):
    """The control strings of the placements, in order."""
    return [a for a in sc.apc if "a=T" in a]


def deletes(sc):
    """The control strings of the deletes, in order."""
    return [a for a in sc.apc if "a=d" in a]


def payload(sc, i=0):
    """The bytes of one picture's payload, base64 undone."""
    return base64.b64decode(sc.imgdata[i]) if len(sc.imgdata) > i else b""


def unpng(d):
    """The pixels of a PNG, decoded here rather than by a library: the
    chunks, one zlib stream across every IDAT, then each scanline's filter
    undone. Our own writer is on the other side of this, so a library would
    only be checking that libpng and we agree -- this checks the format."""
    assert d[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    i, idat, w, h = 8, b"", 0, 0
    while i < len(d):
        n = struct.unpack(">I", d[i:i + 4])[0]
        tag, body = d[i + 4:i + 8], d[i + 8:i + 8 + n]
        got = struct.unpack(">I", d[i + 8 + n:i + 12 + n])[0]
        assert got == zlib.crc32(tag + body), "chunk %s has a bad CRC" % tag
        if tag == b"IHDR":
            w, h, depth, kind = struct.unpack(">IIBB", body[:10])
            assert (depth, kind) == (8, 2), (depth, kind)
        elif tag == b"IDAT":
            idat += body
        i += 12 + n
    raw, out, prev, bw = zlib.decompress(idat), bytearray(), bytes(w * 3), w * 3
    assert len(raw) == (bw + 1) * h, (len(raw), bw, h)
    for y in range(h):
        f, line = raw[y * (bw + 1)], bytearray(raw[y * (bw + 1) + 1:(y + 1) * (bw + 1)])
        for x in range(bw):
            a = line[x - 3] if x >= 3 else 0
            b = prev[x]
            c = prev[x - 3] if x >= 3 else 0
            if f == 1:
                line[x] = (line[x] + a) & 0xff
            elif f == 2:
                line[x] = (line[x] + b) & 0xff
            elif f == 3:
                line[x] = (line[x] + ((a + b) >> 1)) & 0xff
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc
                                      else b if pb <= pc else c)) & 0xff
            elif f:
                raise AssertionError("filter %d" % f)
        out += line
        prev = bytes(line)
    return w, h, bytes(out)


TEXT = ("console pen '#ffffff' '#000000'\n"
        "console put 0 0 'over the picture'\n"
        "console put 11 0 'under the picture'\n")
PIC = "img draw %s 2 2 6 12 %s\n" % (GRAD, "%s")

sc = run(TEXT + PIC % "-m pixels" + "console flush\nconsole key 400\n")
p = places(sc)
check("a picture is one placement, at the corner it was put",
      len(p) == 1 and len(sc.images) == 1 and sc.images[0][:2] == (2, 2),
      (p, sc.images))
check("with the pixels it holds, the cells it fills, and an id of its own",
      len(p) == 1 and key(p[0], "s") == "96" and key(p[0], "v") == "96" and
      key(p[0], "c") == "12" and key(p[0], "r") == "6" and
      (key(p[0], "i") or "0").isdigit() and int(key(p[0], "i")) > 0, p)
check("asking for no reply and leaving the cursor where it was",
      len(p) == 1 and key(p[0], "q") == "2" and key(p[0], "C") == "1" and
      key(p[0], "f") == "24", p)
check("a large picture is chunked, and only the last chunk says m=0",
      len([a for a in sc.apc if "m=1" in a]) > 1 and
      len([a for a in sc.apc if "m=0" in a]) == 1 and sc.apc[-2].endswith("m=0"),
      sc.apc[:3] + sc.apc[-2:])
# A picture that owns its cells is sent as its pixels, whatever `imgcomp`
# says: the browser hands its page over on every frame it draws and the
# viewer re-places on every zoom, so compressing one would cost more than
# its bytes save. Only the wallpaper is compressed, and the checks at the
# foot of this file are its.
check("the payload is every byte of the rectangle, base64, and no o=z",
      sc.images[0][2] == (96 * 96 * 3 + 2) // 3 * 4 and
      "o=z" not in places(sc)[0] and "f=24" in places(sc)[0],
      (sc.images, places(sc)))
check("and the text around it is drawn as text",
      sc.row(0).startswith("over the picture") and
      sc.row(11).startswith("under the picture"), (sc.row(0), sc.row(11)))
check("the cells under it are left alone, not painted over",
      sc.row(3).strip() == "", repr(sc.row(3)))
check("nothing is deleted while it is still there",
      len(deletes(sc)) == 1 and "d=A" in deletes(sc)[0], deletes(sc))

sc = run(TEXT + PIC % "-m pixels" + "console flush\n" + PIC % "-m pixels" +
         "console flush\n" + PIC % "-m pixels" + "console flush\nconsole key 400\n")
check("the same picture again costs nothing: one placement for three flushes",
      len(places(sc)) == 1, places(sc))

sc = run(TEXT + PIC % "-m pixels" + "console flush\n"
         "img draw %s 2 2 6 12 -m pixels\nconsole flush\nconsole key 400\n" % FLAT)
p = places(sc)
# A new id, not the one it replaces. Re-using it reads as the cheap
# replacement and the protocol says otherwise in as many words: "When
# re-transmitting image data for a specific id, the existing image and
# all its placements must be deleted. The new data replaces the old
# image data but is not actually displayed until a placement for it is
# created." So the terminal is *required* to blank the rectangle first,
# which at one frame nobody sees and at a video's rate is a flicker on
# every one of them -- reported as "we blank then draw, every frame ...
# only in pixel mode" (Gitea #199). These two checks held the old
# contract and are the contract now.
check("a different picture in the same rectangle takes a new id, since "
      "re-using one makes the terminal blank the rectangle first",
      len(p) == 2 and key(p[0], "i") != key(p[1], "i"), p)
check("and the one it replaced is deleted behind it, never before it",
      [("place" if "a=T" in a else "delete")
       for a in sc.apc if "a=T" in a or ("a=d" in a and "d=I" in a)]
      == ["place", "place", "delete"],
      [a for a in sc.apc if "a=T" in a or "a=d" in a])

sc = run(TEXT + PIC % "-m pixels" + "console flush\n"
         "console put 3 3 'THROUGH'\nconsole flush\nconsole key 400\n")
d = [a for a in deletes(sc) if "d=I" in a]
check("text drawn through it brings the text back",
      "THROUGH" in sc.row(3), sc.row(3))
check("and the picture is deleted, or the terminal would still show it",
      len(d) == 1 and key(d[0], "i") == key(places(sc)[0], "i"),
      (d, places(sc)))

sc = run(TEXT + PIC % "-m pixels" + "console flush\nconsole key 400\n")
check("closing the display deletes everything it was holding",
      any("d=A" in a for a in deletes(sc)), sc.apc)

sc = run(TEXT + PIC % "-m pixels" + "console flush\nconsole key 400\n", cell=(0, 0))
# A picture, not any APC: the display asks the terminal what it draws with
# one of its own now (Gitea #216), so "nothing was sent" is about
# placements rather than about the control strings in the stream.
check("a terminal that does not say what a cell measures gets cells instead",
      not places(sc) and not sc.images and "▀" in sc.row(3),
      (sc.apc, repr(sc.row(3))))
sc = run(TEXT + PIC % "-m pixels" + "console flush\nconsole key 400\n", gfx="off")
check("and one told not to draw pictures gets cells too",
      not places(sc) and "▀" in sc.row(3), (sc.apc, repr(sc.row(3))))

# Only the delete-all on the way out is left, which every session sends.
sc = run(TEXT + PIC % "-m mono" + "console flush\nconsole key 400\n")
check("mono stays cells, whatever the terminal can do",
      not places(sc) and "▀" in sc.row(3), (sc.apc, repr(sc.row(3))))

sc = run("console pane w1 5 10 8 20\n"
         "img draw %s 1 1 4 8 -m pixels -p w1\n"
         "console flush\nconsole key 400\n" % GRAD)
check("in a pane it goes at the pane's own corner",
      len(sc.images) == 1 and sc.images[0][:2] == (6, 11), sc.images)
sc = run("console pane w1 5 10 8 20\n"
         "img draw %s 1 1 40 80 -m pixels -p w1\n"
         "console flush\nconsole key 400\n" % GRAD)
check("and past the pane's edge it is refused, not drawn outside it",
      not sc.images, sc.images)
# A window without the focus is faded (console fade): its cells, once however
# often it is asked, and over its picture, where the terminal keeps pictures,
# one tint -- a pixel of the fade's colour, stretched over it -- in the gap
# above its own layers and under the next window's (mods/console/tint.c).
def pane2(fa, fb, at="5 10"):
    """Two windows, each with a picture, faded fa and fb percent, flushed."""
    return ("console pane w1 %s 8 20\nconsole pane w2 7 24 8 20\n"
            "console pen \"#c8c8c8\" \"#646464\"\nconsole fill -p w1 0 0 8 20 \" \"\n"
            "img draw %s 1 1 4 8 -m pixels -p w1\nconsole fill -p w2 0 0 8 20 \" \"\n"
            "img draw %s 1 1 4 8 -m pixels -p w2\nconsole fade w1 %d \"#000000\"\n"
            "console fade w2 %d \"#000000\"\nconsole flush\nconsole key 100\n" % (at, GRAD, FLAT, fa, fb))


def keyof(c, k):
    m = re.search(r"[,G]%s=(-?\d+)" % k, c)
    return int(m.group(1)) if m else None


def tints(sc):
    """The tints placed, as sent: a one-pixel RGBA picture each."""
    return [c for c in sc.apc if "f=32" in c and keyof(c, "s") == 1 and keyof(c, "v") == 1]


def gone(sc, c):
    return any("a=d" in d and keyof(d, "i") == keyof(c, "i") for d in sc.apc)


HOLDON = "console key 300\n"
sc = run(pane2(40, 0) * 3 + HOLDON)
t = tints(sc)
pics = [c for c in sc.apc if "a=T" in c and "f=24" in c]
check("a faded window's picture gets one tint, placed once, over its cells",
      len(t) == 1 and (keyof(t[0], "c"), keyof(t[0], "r")) == (8, 4), sc.apc)
check("above its own picture and under the window's in front, all of them under the cells",
      len(pics) == 2 and len(t) == 1 and
      keyof(pics[0], "z") < keyof(t[0], "z") < keyof(pics[1], "z") < -1073741824, (pics, t))
check("its cells fade once, however often it is asked", bg(sc, 11, 20) == (60, 60, 60) and
      bg(sc, 13, 35) == (100, 100, 100), (bg(sc, 11, 20), bg(sc, 13, 35)))
sc = run(pane2(0, 0) + HOLDON)
check("and with no window faded there is none", tints(sc) == [], sc.apc)
sc = run(pane2(40, 0) + pane2(0, 40) + HOLDON)
t = tints(sc)
check("the focus moving takes the tint off the one and puts one on the other",
      len(t) == 2 and gone(sc, t[0]) and not gone(sc, t[1]) and
      keyof(t[1], "z") > keyof(pics[1], "z"), sc.apc)
sc = run(pane2(40, 0) + pane2(40, 0, "9 2") + HOLDON)
t = tints(sc)
mv = [c for c in sc.apc if t and "a=p" in c and keyof(c, "i") == keyof(t[0], "i")]
check("a window moved takes its tint with it, the one picture placed again",
      len(t) == 1 and len(mv) == 1 and not gone(sc, t[0]), sc.apc)
sc = run(pane2(40, 0) + "console pane drop w1\nconsole flush\n" + HOLDON)
t = tints(sc)
check("and one closed leaves none behind", len(t) == 1 and gone(sc, t[0]), sc.apc)
sc = run(pane2(40, 0) + pane2(20, 0) + HOLDON)
t = tints(sc)
check("another strength is another tint, the first gone", len(t) == 2 and gone(sc, t[0])
      and not gone(sc, t[1]), sc.apc)
# Two pictures apart in one window: a tint each and none between, where a cell
# with no background shows the wallpaper; two that overlap by a film's kind of
# layering share one (tests/native.py's subsurfaces).
APART = ("console pane w1 5 10 8 40\nconsole pen default default\nconsole fill -p w1 0 0 8 40 \" \"\n"
         "img draw %s 1 1 4 8 -m pixels -p w1\nimg draw %s 2 25 4 8 -m pixels -p w1\n"
         "console fade w1 %%d \"#000000\"\nconsole flush\nconsole key 100\n" % (GRAD, FLAT))
sc = run(APART % 40 + APART % 40 + HOLDON)
t = tints(sc)
check("two pictures apart in a faded window have a tint each, the size of each",
      len(t) == 2 and all((keyof(c, "c"), keyof(c, "r")) == (8, 4) for c in t) and
      keyof(t[0], "i") != keyof(t[1], "i") and not gone(sc, t[0]), sc.apc)
sc = run(APART % 40 + APART % 0 + HOLDON)
t = tints(sc)
check("and both go with the fade", len(t) == 2 and all(gone(sc, c) for c in t), sc.apc)
sc = run(pane2(40, 0) + HOLDON, gfx="sixel")
check("a terminal drawing sixels is sent none, its cells faded all the same",
      not [c for c in sc.apc if "a=T" in c] and bg(sc, 11, 20) == (60, 60, 60), (sc.apc, bg(sc, 11, 20)))
# However often a window's pictures change, its tint stays: one lit for a
# second each time a page of ten pictures drew itself once, and whenever
# something in it moved for half a second, since frames were counted to guess
# at a film. Whether it plays is for the desktop to say, `bright`.
FILM = pane2(40, 0) + "for ((i = 0; i < 14; i++)); do\nimg draw $([ $((i %% 2)) = 0 ] && echo %s || echo %s) 1 1 4 8 -m pixels -p w1\nconsole flush\nconsole key 30\ndone\n" % (FLAT, GRAD)
sc = run(FILM + "console key 1500\n", settle=2.0)
t = tints(sc)
check("a dimmed window's picture that changes many times a second keeps its one tint, then and after",
      len(t) == 1 and not gone(sc, t[0]), (t, sc.apc[-6:]))


def page(f):
    """A window of ten small pictures, all of them f."""
    return "".join("img draw %s %d %d 2 3 -m pixels -p w1\n" % (f, 1 + 3 * (k // 5), 1 + 4 * (k % 5))
                   for k in range(10)) + "console flush\n"


sc = run("console pane w1 2 2 10 30\nconsole pen \"#c8c8c8\" \"#646464\"\nconsole fill -p w1 0 0 10 30 \" \"\n"
         "console fade w1 40 \"#000000\"\n" + page(FLAT) + "console key 300\n" + page(GRAD) + "console key 1500\n",
         settle=2.5)
t = tints(sc)
check("and a page of ten pictures drawn again once keeps all ten",
      len(t) == 10 and not any(gone(sc, c) for c in t), (len(t), [gone(sc, c) for c in t]))
sc = run(pane2(40, 0) + "console fade w1 40 \"#000000\" bright\nconsole flush\nconsole key 300\n"
         "console fade w1 40 \"#000000\"\nconsole flush\n" + HOLDON)
t = tints(sc)
check("faded `bright` its pictures lose their tint while its cells stay faded, and have it back when it is not",
      len(t) == 2 and gone(sc, t[0]) and not gone(sc, t[1]) and bg(sc, 11, 20) == (60, 60, 60),
      (t, bg(sc, 11, 20)))

sc = run("g := console gfx\nconsole put 0 0 \"[$g]\"\nconsole flush\n"
         "console key 400\n")
check("console gfx names the protocol and what a cell measures",
      "[kitty 8 16]" in sc.row(0), sc.row(0))
sc = run("g := console gfx\nconsole put 0 0 \"[$g]\"\nconsole flush\n"
         "console key 400\n", gfx="sixel")
check("and says sixel where that is what is in force",
      "[sixel 8 16]" in sc.row(0), sc.row(0))

sc = run(TEXT + PIC % "-m pixels" + "console flush\nconsole key 400\n")
check("a picture that owns its cells is not asked to go under the text",
      len(places(sc)) == 1 and key(places(sc)[0], "z") is None, places(sc))

# A picture under the text (img draw -u, which the wallpaper uses): text in
# the *same* frame would otherwise drop it before it was ever sent, since a
# region that owns its cells is gone the moment they change. Under the text
# it owns none, goes out first, and asks to be drawn below the glyphs -- and
# because the terminal composites it there, nothing re-sends it when the text
# above it moves. That is the whole difference from sixel, which has to paint
# again (tests/sixel.py has that side).
UPIC = "img draw %s 2 2 6 12 -m pixels -u\n" % GRAD
sc = run(TEXT + UPIC + "console put 3 3 'OVER'\nconsole flush\n"
         "console key 400\n")
p = places(sc)
# The z is asserted against the protocol's own threshold rather than a
# literal: below INT32_MIN/2 is "drawn under cells with non-default
# background colors", which is the layer a wallpaper wants and the one
# z=-1 was not (Gitea #175).
check("a picture under the text survives text drawn over it in one frame",
      len(p) == 1 and key(p[0], "z") is not None
      and int(key(p[0], "z")) < -1073741824, (p, sc.row(3)))
check("and the text is there, on top of it", "OVER" in sc.row(3), sc.row(3))
sc = run(TEXT + UPIC + "console flush\n"
         + UPIC + "console put 3 3 'OVER'\nconsole flush\n"
         + UPIC + "console put 1 0 'AGAIN'\nconsole flush\nconsole key 400\n")
check("placed again each frame it is sent once, whatever moves above it",
      len(places(sc)) == 1 and "AGAIN" in sc.row(1), (places(sc), sc.row(1)))
# Not at once since 0.99.542: it waits up to a second for a replacement to
# go behind (Gitea #559), and with none it goes then.
sc = run(TEXT + UPIC + "console flush\n"
         "console put 1 0 'GONE'\nconsole flush\nconsole key 1300\n"
         "console put 1 6 '.'\nconsole flush\nconsole key 300\n", settle=2.0)
check("and with nothing placing it again it is taken away, within a second",
      len(places(sc)) == 1 and any("a=d" in a and "d=I" in a
                                   for a in sc.apc), sc.apc)
# A window dragged by its outline draws nothing until it is let go: each step
# is `console outline` and a flush. Such a flush has drawn nothing, so it is
# not a frame that stopped wanting the wallpaper, and the picture under the
# text has to come through any number of them -- sent once, never deleted --
# with the outline's cells keeping no background of their own over it, or
# they would box the picture out along the edge.
OLN = 'console outline %d 1 5 14 "#ffffff" + - + "|" + +\nconsole flush\n'
sc = run(TEXT + UPIC + "console flush\n" +
         "".join(OLN % r for r in (1, 2, 3, 2, 1)) + "console key 400\n")
check("an outline dragged across a picture under the text never retires it",
      len(places(sc)) == 1 and not [d for d in deletes(sc) if "d=I" in d],
      (places(sc), deletes(sc)))
check("and its cells over the picture let it show through",
      sc.row(1)[1] == "+" and bg(sc, 1, 1) is None, (sc.row(1), sc.p[1][1]))
# But a flush with nothing drawn since the last one is the same frame flushed
# twice, not a frame that stopped wanting the picture -- and `wm/shot.hibr`
# ends with `dt_draw; console flush`, where dt_draw has already flushed. Every
# screenshot was therefore taken with the wallpaper deleted from the terminal
# (Gitea #118). A flush that retires nothing must also keep the picture it
# already sent: no second placement either.
sc = run(TEXT + UPIC + "console flush\nconsole flush\nconsole key 400\n")
check("a second flush with nothing drawn between it keeps the picture",
      len(places(sc)) == 1 and not any("d=I" in a for a in sc.apc), sc.apc)

# A different picture in the same rectangle -- which is every frame of a
# film -- must go out under a **new** id, with the old one deleted behind
# it. Re-using the id reads as the cheap replacement, and the protocol
# says otherwise in as many words: "When re-transmitting image data for a
# specific id, the existing image and all its placements must be deleted.
# The new data replaces the old image data but is not actually displayed
# until a placement for it is created." So the terminal is *required* to
# blank the rectangle first, which at one frame is invisible and at a
# video's rate is a flicker on every one of them -- reported as "we blank
# then draw, every frame ... only in pixel mode" (Gitea #199).
#
# The order is the whole check: a delete before its replacement is the
# bug wearing a different hat.
# And over a run of frames, which is what a film is: every placement a
# new id, every delete behind the placement that superseded it, and
# never a moment with no placement in the rectangle.
sc = run(TEXT + PIC % "-m pixels" + "console flush\n"
         + "img draw %s 2 2 6 12 -m pixels\nconsole flush\n" % FLAT
         + PIC % "-m pixels" + "console flush\nconsole key 400\n")
ev = [(("place" if "a=T" in a else "delete"), key(a, "i"))
      for a in sc.apc if "a=T" in a or ("a=d" in a and "d=I" in a)]
pl = [e for e in ev if e[0] == "place"]
check("over a run of frames every one takes an id of its own",
      len(pl) == 3 and len({e[1] for e in pl}) == 3, ev)
check("and the deletes trail the placements rather than leading them",
      [e[0] for e in ev] == ["place", "place", "delete", "place", "delete"],
      ev)

# The scaled pixels are kept (Gitea #108). The cell path has had a cache for
# releases and the pixel path had none at all, so a wallpaper -- which must
# place its picture again every frame, since a region under the text is kept
# only while its caller keeps placing it -- decoded and resampled the whole
# picture every time: 330 ms a call for a 3840x2160 photograph, and a desktop
# in Pixels cost 93% of a core to draw 2.7 frames a second. A picture big
# enough for the decode to show, drawn twice: the second must be a fraction
# of the first. The margin measured is about twentyfold, so a third is a
# threshold that survives a full parallel run and the sanitizers.
BIG = png("big.png", 900, 900, lambda x, y: ((x * 7) % 256, (y * 3) % 256, 40))
TIMES = os.path.join(D, "times")
sc = run("a=${EPOCHREALTIME/./}\n"
         "img draw %s 0 0 20 40 -m pixels -u\n"
         "b=${EPOCHREALTIME/./}\n"
         "img draw %s 0 0 20 40 -m pixels -u\n"
         "c=${EPOCHREALTIME/./}\n"
         "echo \"$((b - a)) $((c - b))\" > %s\n" % (BIG, BIG, TIMES))
first, again = (int(x) for x in open(TIMES).read().split())
check("the scaled pixels are kept, so placing the same picture again is cheap",
      again * 3 < first, "%d us then %d us" % (first, again))

# A rectangle that hangs off the screen is cropped to it, not refused: a zoom
# or a center wallpaper is meant to overflow, and until 0.99.95 the display
# returned 0 for one, so img fell back to half-block cells and neither mode
# had ever been pixels (Gitea #117). Cropped, not squashed -- the placement
# must be the visible rectangle at the visible corner, and the pixels it
# carries must be that rectangle's, so the part off the left edge is gone
# rather than scaled into view.
sc = run("img draw %s 0 -4 6 12 -m pixels\nconsole flush\nconsole key 400\n"
         % GRAD)
p = places(sc)
check("a picture hanging off the left edge is cropped to the screen, not refused",
      len(p) == 1 and len(sc.images) == 1 and sc.images[0][:2] == (0, 0), (p, sc.images))
check("and carries only the cells and pixels that are on screen",
      len(p) == 1 and key(p[0], "c") == "8" and key(p[0], "r") == "6" and
      key(p[0], "s") == "64" and key(p[0], "v") == "96", p)
# Off the bottom as well, which is the shape dt_wallfit's zoom produces: the
# fitted height is raised past DT_ROWS on purpose.
sc = run("img draw %s 20 0 8 12 -m pixels\nconsole flush\nconsole key 400\n"
         % GRAD)
p = places(sc)
check("one hanging off the bottom is cropped the same way",
      len(p) == 1 and key(p[0], "r") == "4" and key(p[0], "v") == "64" and
      sc.images[0][:2] == (20, 0), (p, sc.images))
# And it is still one region from one frame to the next: the rectangle the
# caller asked for is what names it, so a cropped picture placed again is the
# one already there rather than a new id with a delete owed for the old.
sc = run("img draw %s 0 -4 6 12 -m pixels\nconsole flush\n"
         "img draw %s 0 -4 6 12 -m pixels\nconsole flush\nconsole key 400\n"
         % (GRAD, GRAD))
check("a cropped picture placed again is the same region, not a new one",
      len(places(sc)) == 1 and
      len([a for a in deletes(sc) if "d=I" in a]) == 0,
      (places(sc), deletes(sc)))

# Whether two pictures are the same is decided by hashing them, and since
# 0.99.96 that reads eight bytes at a time for anything over 64 (Gitea #113).
# A single changed pixel must still make it a different picture: these two are
# 96x96 into 6 by 12 cells of 8x16, so img scales them one to one and exactly
# three bytes of 27,648 differ.
FLATA = png("flata.png", 96, 96, lambda x, y: (10, 200, 10))
FLATB = png("flatb.png", 96, 96,
            lambda x, y: (11, 201, 11) if (x, y) == (50, 50) else (10, 200, 10))
sc = run("img draw %s 0 0 6 12 -m pixels\nconsole flush\n"
         "img draw %s 0 0 6 12 -m pixels\nconsole flush\nconsole key 400\n"
         % (FLATA, FLATB))
check("a picture differing by a single pixel is a different picture",
      len(places(sc)) == 2, places(sc))

# A picture under the text is the wallpaper, and every byte of it goes to
# every client that attaches: at 232x71 with an 8x16 cell, full resolution is
# 8.04 MB of base64, which is free locally and thirteen seconds of an ssh
# session at 5 Mbit/s (Gitea #129). Half the pixels each way is a quarter of
# that, scaled back up by the terminal, which is what a background wants.
# Asserted on the payload's own length, since that is the whole point.
# Both runs with compression off: these count payload bytes, and a zlib
# stream's length is not a number a test can predict.
sc = run("console imgcomp off\nconsole imgdetail half\n" + PIC % "-m pixels -u"
         + "console flush\nconsole key 400\n")
half = sc.images[0][2] if sc.images else 0
sc = run("console imgcomp off\nconsole imgdetail full\n" + PIC % "-m pixels -u"
         + "console flush\nconsole key 400\n")
full = sc.images[0][2] if sc.images else 0
check("a picture under the text is sent at half the pixels each way",
      half == (48 * 48 * 3 + 2) // 3 * 4, half)
check("and at every pixel when asked for full detail, four times the bytes",
      full == (96 * 96 * 3 + 2) // 3 * 4 and full == half * 4, (full, half))

# And a picture that is *looked at* -- a film's frame, a page, a photograph
# -- is the opposite case, which the one flag got wrong for the life of it:
# the condition halved anything whose caller had not set DP_IMG_CHOSEN, and
# that flag means "a palette was taken from this picture", not "this is the
# wallpaper". The media module passes no flags, so every video frame went
# out at a quarter of the area its cells cover and the terminal upscaled it
# -- measured on the owner's own session as 408x209 px into a rectangle of
# 816x418, every frame, which is what "pixels still show blocks" was
# (Gitea #228). `auto` is each kind's own answer now.
sc = run("console imgcomp off\nconsole imgdetail auto\n" + PIC % "-m pixels"
         + "console flush\nconsole key 400\n")
look = sc.images[0][2] if sc.images else 0
check("a picture that is looked at goes out at the cell's own resolution",
      look == (96 * 96 * 3 + 2) // 3 * 4, look)
sc = run("console imgcomp off\nconsole imgdetail auto\n" + PIC % "-m pixels -u"
         + "console flush\nconsole key 400\n")
under = sc.images[0][2] if sc.images else 0
check("while the wallpaper beside it is still halved, which is what auto means",
      under == (48 * 48 * 3 + 2) // 3 * 4 and under * 4 == look, (under, look))
# This one guards the invariant rather than the change and says so: half
# was what every picture got before, so it passes against 0.99.187 too.
# It is here because the knob has to keep a way back for a link that
# cannot carry full frames.
sc = run("console imgcomp off\nconsole imgdetail half\n" + PIC % "-m pixels"
         + "console flush\nconsole key 400\n")
check("and `imgdetail half` reaches it, so a slow link has a way back",
      (sc.images[0][2] if sc.images else 0) == (48 * 48 * 3 + 2) // 3 * 4,
      sc.images)

# And compressed, which is what a reattach over a link costs (Gitea #129).
# Three encodings of one picture, each asserted to describe the same pixels:
# that is the only check worth making here, since q=2 means a terminal that
# could not read a payload says nothing at all, and the lengths of two of
# the three are not numbers a test can predict.
#
# Under the text (`-u`), because that is the only picture compressed: the
# wallpaper. A still that owns its cells is not -- the browser hands its
# page over on every frame and the viewer re-places on every zoom, so
# "a still" is not the same question as "a picture that will not change",
# and the check below asserts that too. At half detail, hence 48 by 48.
PLAIN = ("console imgcomp off\nconsole imgdetail half\n" + PIC % "-m pixels -u"
         + "console flush\nconsole key 400\n")
ZL = ("console imgcomp zlib\nconsole imgdetail half\n" + PIC % "-m pixels -u"
      + "console flush\nconsole key 400\n")
PN = ("console imgcomp png\nconsole imgdetail half\n" + PIC % "-m pixels -u"
      + "console flush\nconsole key 400\n")
praw, pz, pp = run(PLAIN), run(ZL), run(PN)
pixels = payload(praw)
check("a still is deflated by default, as the protocol's own o=z",
      "o=z" in places(pz)[0] and "f=24" in places(pz)[0], places(pz))
check("and inflates back to exactly the pixels sent uncompressed",
      zlib.decompress(payload(pz)) == pixels and len(pixels) == 48 * 48 * 3,
      (len(payload(pz)), len(pixels)))
check("and is smaller than them, which is the whole point",
      0 < len(payload(pz)) < len(pixels), (len(payload(pz)), len(pixels)))
check("asked for a PNG it says f=100, and leaves out the size a PNG carries",
      "f=100" in places(pp)[0] and ",s=" not in places(pp)[0] and
      ",v=" not in places(pp)[0] and "o=z" not in places(pp)[0], places(pp))
w, h, px = unpng(payload(pp))
check("and the PNG is a real one -- its chunks, its CRCs, its filters -- "
      "holding those same pixels",
      (w, h) == (48, 48) and px == pixels, (w, h, len(px), len(pixels)))
check("and is smaller again than the deflated form",
      0 < len(payload(pp)) < len(payload(pz)),
      (len(payload(pp)), len(payload(pz))))
check("console imgcomp with no argument says which is in force",
      run("console imgcomp png\nz := console imgcomp\nconsole put 0 0 \"[$z]\"\n"
          "console flush\nconsole key 300\n").row(0).startswith("[png]"), None)

# A picture under the text goes below the cell backgrounds, not merely
# below the glyphs. The protocol has two layers down there and says so: a
# negative z is "drawn under the text", and only one below INT32_MIN/2
# (-1073741824) is "drawn under cells with non-default background colors".
# The desktop's whole wallpaper design is the second -- a window's face is
# painted in a real colour and only the cells the picture should show
# through are blanked -- so at z=-1 every window, the menu bar and every
# dialog had its fill composited away and the glyphs were left floating on
# the picture, which is what a live desktop showed (Gitea #175). The exact
# number matters, so it is asserted rather than merely "negative".
sc = run(PIC % "-m pixels -u" + "console flush\n")
ctrl = places(sc)[0] if places(sc) else ""
z = key(ctrl, "z")
check("a picture under the text is placed below the cell backgrounds, "
      "not just below the glyphs",
      z is not None and int(z) < -1073741824, (z, ctrl))

# And one that owns its cells carries no z at all: it is drawn over the
# text by rights, and a z would put it under the very cells it owns.
sc = run(PIC % "-m pixels" + "console flush\n")
check("while a picture that owns its cells carries no z",
      places(sc) and key(places(sc)[0], "z") is None, places(sc))

# Two bitmaps cannot be composited, and a picture placed over another is the
# one case the "have my cells been drawn through" hash cannot see (Gitea
# #172). The wallpaper picker clears its preview box to spaces every frame
# and then centres a picture in it, so a region placed over already-blank
# cells is hashed over blank cells and finds them blank again next frame --
# unchanged is indistinguishable from changed-to-the-same-value. Two live
# kitty placements were the result, measured at the picker as
# placements=2 deletes=0, which is one wide and one tall preview on screen
# at once.
#
# First the case that must keep working: two pictures that do **not**
# overlap are both live. That is Mail, which draws an inline image per row
# of a laid-out message into one pane -- and the layout reserves an image
# box's rows, measured through `html lines`: a 5-row image at row 2 leaves
# rows 3-7 blank and the next image starts at row 10, so two of them never
# share a cell.
APART = ("img draw %s 2 2 6 12 -m pixels\n"
         "img draw %s 12 2 6 12 -m pixels\n"
         "console flush\n" % (GRAD, GRAD))
sc = run(APART)
# A region's own delete is d=I; the d=A every one of these ends with is
# cn_close's "take them all with you", which is why it is filtered out here
# exactly as the earlier checks in this file do it.
check("two pictures that do not overlap are both placed, and neither goes",
      len(places(sc)) == 2 and
      not [a for a in deletes(sc) if "d=I" in a], (places(sc), deletes(sc)))

# And the picker's own case: a differently-shaped picture over the first.
# Two flushes, so the first is really sent before the second is placed --
# placed in one frame it would never have reached the terminal and there
# would be nothing to delete.
OVER = ("img draw %s 2 2 6 12 -m pixels\n"
        "console flush\n"
        "img draw %s 3 3 12 6 -m pixels\n"
        "console flush\n" % (GRAD, GRAD))
sc = run(OVER)
check("a picture placed over another takes it away, with a delete for it",
      len(places(sc)) == 2 and
      len([a for a in deletes(sc) if "d=I" in a]) == 1,
      (places(sc), deletes(sc)))

# And the guard that keeps 0.99.134 fixed: a picture under the text is
# *below* every one of these, so a window's picture placed over part of the
# wallpaper must not take the wallpaper with it. It is re-placed on the
# second frame because that is what keeps an under-text region at all --
# without it the retire pass would delete it for having been abandoned, and
# this check would pass for the wrong reason.
UNDERKEEP = ("img draw %s 2 2 20 40 -m pixels -u\n"
             "console flush\n"
             "img draw %s 2 2 20 40 -m pixels -u\n"
             "img draw %s 4 4 6 12 -m pixels\n"
             "console flush\n" % (GRAD, GRAD, GRAD))
sc = run(UNDERKEEP)
check("but a picture over the wallpaper leaves the wallpaper alone",
      len(places(sc)) == 2 and
      not [a for a in deletes(sc) if "d=I" in a], (places(sc), deletes(sc)))

# A shadow over a picture wallpaper darkens the *picture*, not the theme's
# own face (Gitea #184). The desktop tells the console what a cell left at
# the terminal's own default colour should darken toward -- `darkdefault`,
# added so a shadow over a terminal's plain uncoloured output darkens at
# all -- and a cell the wallpaper deliberately left default so the picture
# shows through is exactly such a cell. The two met: the shadow painted
# DT_FACE x pct, an opaque near-black, over the photograph. FLAT is one
# colour throughout, so the answer is arithmetic rather than a guess.
SHADOW = ("console darkdefault \"#cbd5e0\" \"#101820\"\n"
          "img draw %s 2 2 10 20 -m pixels -u\n"
          "console pen default default\n"
          "console fill 2 2 10 20 \" \"\n"
          "console darken -s 5 5 1 4 50\n"
          "console flush\n" % FLAT)
sc = run(SHADOW)
check("a shadow over a picture wallpaper darkens the picture's own colour",
      bg(sc, 5, 5) == (5, 100, 5), bg(sc, 5, 5))
# And the cell beside it is untouched, which is the other half: the shadow
# must take its own cells and no more, or the whole wallpaper goes opaque
# and the picture is never composited anywhere.
check("and a wallpaper cell outside it still has no background of its own",
      bg(sc, 5, 12) is None, bg(sc, 5, 12))

# A window the wallpaper shows through. A cell has no alpha, so this is the
# picture's own colour scaled -- (10,200,10) at 75% is (8,150,8), which is
# arithmetic rather than a guess -- and it happens on the write, so a cell
# nothing wrote keeps showing the picture itself.
TRANS = ("img draw %s 2 2 10 20 -m pixels -u\n"
         "console translucent 75\n"
         "console pen default default\n"
         "console put 5 5 \"hi\"\n"
         "console translucent off\n"
         "console flush\n" % FLAT)
sc = run(TRANS)
check("a translucent write takes the picture's colour, scaled",
      bg(sc, 5, 5) == (8, 150, 8), bg(sc, 5, 5))
# The same drawing with no picture under it has to come out exactly as it
# did before: that is what lets an app ask for translucency unconditionally
# and still be right on a glyph wallpaper, in half blocks, and on a terminal
# that cannot place a pixel at all.
NOPIC = ("console translucent 75\n"
         "console pen default default\n"
         "console put 5 5 \"hi\"\n"
         "console flush\n")
sc = run(NOPIC)
check("and with no picture under it the cell is left at its default",
      bg(sc, 5, 5) is None, bg(sc, 5, 5))
# And the two compose: a shadow falling on a translucent window finds a real
# colour already there and scales that. This is the case that silently looks
# wrong if the substitution is ever moved to flush time, after the darken.
BOTH = ("img draw %s 2 2 10 20 -m pixels -u\n"
        "console translucent 75\n"
        "console pen default default\n"
        "console put 5 5 \"hi\"\n"
        "console translucent off\n"
        "console darken -s 5 5 1 2 50\n"
        "console flush\n" % FLAT)
sc = run(BOTH)
check("a shadow on a translucent cell darkens what is already there",
      bg(sc, 5, 5) == (4, 75, 4), bg(sc, 5, 5))

# And where there is no picture, a fallback colour is what the cell takes --
# which is what lets an app ask for translucency unconditionally and still
# have the desktop's own face on a glyph wallpaper, rather than falling
# through to whatever the real terminal's background happens to be.
FB = ("console translucent 75 \"#101820\"\n"
      "console pen default default\n"
      "console put 5 5 \"hi\"\n"
      "console flush\n")
sc = run(FB)
check("with no picture a translucent write takes the fallback colour",
      bg(sc, 5, 5) == (16, 24, 32), bg(sc, 5, 5))

# A window's face is a real colour, so translucency reaches it only when
# told that colour counts as none (0.99.317): the face shows the picture
# through, and a cell in any other colour -- a selection, a field -- stays
# itself. And the match ends with the translucency, so a later write in
# that colour is the colour again.
MATCH = ("img draw %s 2 2 10 20 -m pixels -u\n"
         "console translucent 75 \"#202024\" \"#202024\"\n"
         "console pen \"#d0d0d0\" \"#202024\"\n"
         "console put 5 5 \"hi\"\n"
         "console pen \"#101010\" \"#f0f0f0\"\n"
         "console put 5 8 \"sel\"\n"
         "console translucent off\n"
         "console pen \"#d0d0d0\" \"#202024\"\n"
         "console put 6 5 \"no\"\n"
         "console flush\n" % FLAT)
sc = run(MATCH)
check("a write in the colour translucency was told to match is a tint of it: the "
      "picture's (10,200,10) at 75% over (32,32,36)",
      bg(sc, 5, 5) == (16, 158, 17), bg(sc, 5, 5))
sc = run(MATCH.replace("translucent 75", "translucent 10").replace("#202024", "#f0f0f0"))
check("and a pale colour stays pale, where it used to fall towards black",
      bg(sc, 5, 5) == (217, 236, 217), bg(sc, 5, 5))
sc = run(MATCH)
check("one in another colour stays itself",
      bg(sc, 5, 8) == (240, 240, 240), bg(sc, 5, 8))
check("and once translucency is off the colour is the colour again",
      bg(sc, 6, 5) == (32, 32, 36), bg(sc, 6, 5))

# What the terminal says its own background is, and the one cell that has to
# be painted a shade off it (Gitea #215). kitty decides whether a cell has a
# background of its own by comparing the cell's *resolved* value with the
# window's own background colour, so a cell a program painted an explicit
# black, on a black terminal, is a cell the picture is let through -- which
# is what made every ncurses program in a window over a picture wallpaper
# see-through while every window in a theme's own RGB stayed solid. The
# display cannot know that colour, so it asks.
ASK = ("console flush\n"
       "console key 400 > /dev/null\n")
sc, out = run(ASK, bg="#101418", raw=True)
check("the display asks the terminal what its background is",
      b"\x1b]11;?" in out)
check("and asks for the palette entries an index can name",
      b"\x1b]4;0;?" in out and b"\x1b]4;15;?" in out)
# The answer is waited for rather than given a fixed 400 ms: under a full
# gate's eighty ptys it once took longer, and the check read "assumed"
# (0 of 40 alone or under six spinners). Bounded, so a terminal that answers
# nothing still ends in four seconds.
WAITBG = ('for i in 1 2 3 4 5 6 7 8 9 10; do console key 400 > /dev/null; '
          'b := console termbg; [[ $b == *answered* ]] && break; done\n')
# And this one only means anything beside the two above: a release that
# never asked would pass it for nothing, since nothing would answer. So it
# reads both halves -- the answer arrived (the display knows the colour)
# and no part of it reached the screen as text.
sc = run(WAITBG +
         "b := console termbg\n"
         "console put 1 1 \"$b\"\n"
         "console flush\n", bg="#101418")
check("the answer is taken as an answer, never typed in as a key",
      "answered" in sc.row(1) and "rgb" not in sc.text()
      and "]11" not in sc.text(), sc.row(1))

# The answer is what it then compares a cell's background against.
TBG = (WAITBG +
       "b := console termbg\n"
       "console put 1 1 \"$b\"\n"
       "console flush\n")
sc = run(TBG, bg="#101418")
check("and it keeps what the terminal answered",
      sc.row(1).strip() == "#101418 answered", sc.row(1))
sc = run(TBG.replace(WAITBG, "console key 400 > /dev/null\n"))
check("a terminal that answers nothing leaves black assumed",
      sc.row(1).strip() == "#000000 assumed", sc.row(1))

# So over a picture drawn under the text, that one colour is written a shade
# off -- the same colour to look at, and not the one the terminal compares
# against. Everything else is left exactly as it was asked for.
SAME = ("console key 400 > /dev/null\n"
        "img draw %s 2 2 10 20 -m pixels -u\n"
        "console pen \"#ffffff\" \"#101418\"\n"
        "console put 5 5 \"hi\"\n"
        "console pen \"#ffffff\" \"#202428\"\n"
        "console put 6 5 \"hi\"\n"
        "console flush\n" % FLAT)
sc = run(SAME, bg="#101418")
check("a cell painted the terminal's own colour over a picture is a shade off",
      bg(sc, 5, 5) == (16, 20, 25), bg(sc, 5, 5))
check("and any other colour is written exactly as asked",
      bg(sc, 6, 5) == (32, 36, 40), bg(sc, 6, 5))

# Only over a picture: with nothing under it the cell is the colour it was
# given, since there is nothing for the terminal to let through.
NOPIC215 = ("console key 400 > /dev/null\n"
            "console pen \"#ffffff\" \"#101418\"\n"
            "console put 5 5 \"hi\"\n"
            "console flush\n")
sc = run(NOPIC215, bg="#101418")
check("with no picture under it the same colour is left alone",
      bg(sc, 5, 5) == (16, 20, 24), bg(sc, 5, 5))

# And a cell with no background at all is still let through, which is the
# whole reason the wallpaper is drawn with one.
THRU = ("console key 400 > /dev/null\n"
        "img draw %s 2 2 10 20 -m pixels -u\n"
        "console pen default default\n"
        "console put 5 5 \"hi\"\n"
        "console flush\n" % FLAT)
sc = run(THRU, bg="#101418")
check("a cell with no background of its own is still let through",
      bg(sc, 5, 5) is None, bg(sc, 5, 5))

# An index is the case that was reported: an ncurses program paints palette
# 0, not an RGB value, and what that resolves to is the terminal's own
# business -- so the comparison is against what *it* said the index is.
# Waited for, as WAITBG does above, rather than 400 ms: the palette is
# asked right after the background, answered in that order, so one more
# read once the background is in takes the sixteen entries with it. A fixed
# 400 ms read the index as left alone once, with nothing else running.
IDX = (WAITBG + "console key 200 > /dev/null\n"
       "img draw %s 2 2 10 20 -m pixels -u\n"
       "console pen white black\n"
       "console put 5 5 \"hi\"\n"
       "console flush\n" % FLAT)
pal = ["#101418"] + ["#800000"] * 15
sc = run(IDX, bg="#101418", pal=pal)
check("an index the terminal resolves to its own background is a shade off",
      bg(sc, 5, 5) == (16, 20, 25), bg(sc, 5, 5))
pal = ["#2b2b2b"] + ["#800000"] * 15
sc = run(IDX, bg="#101418", pal=pal)
check("and one it resolves to anything else is left an index",
      bg(sc, 5, 5) is None and "48;5;0" in (sc.p[5][5] or ""), sc.p[5][5])

# And a translucent write's own colour is the picture's, scaled, so it can
# land on the terminal's background by arithmetic rather than by anybody
# choosing it -- a black patch of a photograph under a window's shadow
# scales to black. FLAT is (10, 200, 10) and 75% of it is (8, 150, 8), so a
# terminal whose background is exactly that is the case, and the cell has to
# come out a shade off rather than let the picture through at full strength.
TRANSSAME = ("console key 400 > /dev/null\n"
             "img draw %s 2 2 10 20 -m pixels -u\n"
             "console translucent 75\n"
             "console pen default default\n"
             "console put 5 5 \"hi\"\n"
             "console translucent off\n"
             "console flush\n" % FLAT)
sc = run(TRANSSAME, bg="#089608")
check("a translucent write that lands on the terminal's colour is a shade off",
      bg(sc, 5, 5) == (8, 150, 9), bg(sc, 5, 5))

# What the terminal can *draw*, asked rather than read off its name (Gitea
# #216). A name list answers what a family usually does, where the question
# is what this terminal does -- and inside `hold` the name is the session's
# own, frozen when it was started, so a client reattaching from another
# machine could never change it.
# Ten short waits rather than one of 400ms, and the reason is the thing
# this suite is about: the terminal's answer arrives when the *harness*
# is next scheduled to scan and reply, not on this script's clock. One
# wait of 400ms asks a Python process under a full gate's load to get
# a turn inside it, and when it does not, `console gfx` falls back to
# the name list and the check reads the guess -- which failed a release
# gate at 78 of 79 and passed three concurrent runs under spinners. A
# loop rather than one longer wait because `console key` returns early
# on a resize, so a single wait can be cut short and a loop cannot.
GFX = ("i=0\n"
       "while [ $i -lt 10 ]; do console key 200 > /dev/null; i=$((i + 1)); done\n"
       "console flush\n"
       "g := console gfx\n"
       "console put 1 1 \"$g\"\n"
       "console flush\n")


def gfxof(**kw):
    """What `console gfx` answers once the terminal has had its say."""
    return run(GFX, gfx=None, **kw).row(1).strip()


sc, out = run(GFX, gfx=None, caps=["kitty"], raw=True)
check("the display asks the terminal what it draws, both ways",
      b"a=q" in out and b"\x1b[c" in out, out[:0])
check("a terminal that answers kitty's own query draws kitty pictures, "
      "whatever its name says", sc.row(1).strip().startswith("kitty"),
      sc.row(1))
# Both halves, or a release that asked nothing would pass this for nothing:
# the answer was taken as an answer (the protocol followed it) and no part
# of it reached the screen as text.
check("and nothing of the answer is typed in as a key",
      sc.row(1).strip().startswith("kitty") and "OK" not in sc.text()
      and "62;" not in sc.text(), sc.row(1))
check("one that answers device attributes with 4 draws sixels",
      gfxof(caps=["sixel"]).startswith("sixel"))
# The negative is the half a name list cannot give, and it is what stops a
# session following the terminal it was started from into a terminal that
# draws nothing: an attributes reply with no 4, and no kitty OK ahead of it,
# is a terminal that draws neither -- said by the terminal rather than
# guessed.
check("one that answers and draws neither is believed over its own name",
      gfxof(caps=[], term="xterm-kitty") == "none 8 16",
      gfxof(caps=[], term="xterm-kitty"))
check("and over a name that claims sixel",
      gfxof(caps=[], term="foot") == "none 8 16",
      gfxof(caps=[], term="foot"))
# A terminal that says nothing at all is still read by name, which is what
# the name list is for now -- and HIBR_GFX is a person's own choice and wins
# over anything a terminal says about itself.
check("a terminal that answers nothing is still read by its name",
      gfxof(caps=None, term="xterm-kitty").startswith("kitty"),
      gfxof(caps=None, term="xterm-kitty"))
check("and an explicit HIBR_GFX wins over what the terminal answered",
      run(GFX, gfx="sixel", caps=["kitty"]).row(1).strip().startswith("sixel"),
      run(GFX, gfx="sixel", caps=["kitty"]).row(1))

# A top pane -- the desktop's menu bar -- is above every picture as it is
# above every cell, and a bitmap cannot leave a hole: a window in pixels
# dragged across the bar drew over it. So a picture that owns its cells is
# placed as the parts above and below the pane's rows, two placements of
# two and three rows, and the pane's own text is still there between them.
# One drawn under the text is left whole, since the pane's own cells are
# over it already.
TOPPANE = ("console pane bar 4 0 1 60\nconsole pane top bar\n"
           "console put -p bar 0 0 BARTEXT\n")
sc = run(TOPPANE + "img draw %s 2 2 6 12 -m pixels\nconsole flush\n" % GRAD)
p = places(sc)
check("a picture across a top pane is placed as the parts either side of it",
      [(i[0], i[1]) for i in sc.images] == [(2, 2), (5, 2)] and
      [key(a, "r") for a in p] == ["2", "3"], (sc.images, p))
check("and the pane's own text is between them",
      sc.row(4).startswith("BARTEXT"), sc.row(4))
sc = run(TOPPANE + "img draw %s 2 2 6 12 -m pixels -u\nconsole flush\n" % GRAD)
check("a picture under the text crosses it whole",
      len(places(sc)) == 1 and sc.row(4).startswith("BARTEXT"),
      (places(sc), sc.row(4)))

# A picture that cannot be decoded is said once, naming what to install
# (Gitea #301): a desktop asks for a picture on every frame that shows it,
# and a missing libturbojpeg wrote the same line some 135,000 times into
# the owner's log. The library is hidden from one process with a private
# mount namespace, which needs nothing installed or changed.
import subprocess
JPG = os.path.join(D, "pic.jpg")
open(JPG, "wb").write(base64.b64decode(
    "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP////////////////////////////////////////"
    "//////////////////////////////////////////////wgALCAABAAEBAREA/8QAFBABAAAA"
    "AAAAAAAAAAAAAAAAAP/aAAgBAQABPxA="))
libs = [p for p in ("/usr/lib/x86_64-linux-gnu/libturbojpeg.so.0",
                    "/usr/lib/aarch64-linux-gnu/libturbojpeg.so.0",
                    "/usr/lib/libturbojpeg.so.0") if os.path.exists(p)]
ok_ns = libs and subprocess.run(["unshare", "-rm", "true"], capture_output=True).returncode == 0
if ok_ns:
    r = subprocess.run(["unshare", "-rm", "sh", "-c",
                        "mount --bind /dev/null %s && %s -c 'mod load %s; for i in 1 2 3 4 5; do "
                        "img -o ppm -w 8 -h 4 %s > /dev/null; done'"
                        % (libs[0], sx.HIBR, sx.tree("build/mods/img.so"), JPG)],
                       capture_output=True, text=True, timeout=60)
    said = [l for l in r.stderr.splitlines() if "libturbojpeg" in l]
    check("a picture with no decoder is said once in five, naming what to install",
          len(said) == 1 and "install libturbojpeg0" in said[0], r.stderr)
else:
    check("a picture with no decoder is said once (skipped: no user namespaces "
          "or no libturbojpeg to hide here)", True)

# A window's picture under another window (Gitea #374). Placed over the
# text, it had to go the moment anything was drawn inside it, so a window
# overlapping it made it a new region every frame, deleted before it was
# ever sent: a blank window for as long as the overlap lasted. Through a
# pane on a terminal that keeps pictures it goes below the cells instead,
# above the wallpaper, and the window over it covers it as cells do.
def frames(n, top, body=""):
    """n frames of a window w1 placing its picture and a window w2 drawn
    over it, w2 at top(i)'s corner on frame i."""
    s = ("console flush\nconsole pane w1 2 2 10 30\n"
         "console pane w2 %d %d 6 16\nconsole pane raise w2\n" % top(0))
    for i in range(n):
        s += ("console pane w2 %d %d 6 16\n" % top(i)
              + "console pen default '#203040'\n"
              + "console fill -p w1 0 0 10 30 ' '\n"
              + "img draw %s 1 1 8 28 -m pixels -p w1\n" % GRAD
              + "console pen default '#405060'\n"
              + "console fill -p w2 0 0 6 16 ' '\n"
              + "console put -p w2 1 1 TOP\n" + body
              + "console flush\nconsole key 60\n")
    return s


def mine(sc):
    """Deletes of single pictures; the display's d=A at close is not one."""
    return [a for a in deletes(sc) if "d=I" in a]


sc = run(frames(6, lambda i: (6, 20)))
p = places(sc)
check("a window's picture with a window over it is sent once and kept",
      len(p) == 1 and not mine(sc), (p, mine(sc)))
check("below the cells and above the wallpaper",
      p and key(p[0], "z") is not None
      and -1610612736 < int(key(p[0], "z")) < -1073741824, p)
check("and the window over it is drawn on top of it", "TOP" in sc.row(7),
      sc.row(7))
check("the cells it shows through have no background of their own",
      bg(sc, 4, 4) is None, sc.p[4][4])
sc = run(frames(10, lambda i: (6, 4 + 2 * i)))
check("a window dragged across it costs placements, not one more picture",
      len(places(sc)) == 1 and not mine(sc), (places(sc), mine(sc)))
sc = run(frames(6, lambda i: (14, 40), "console darken 5 5 2 4 50\n"))
check("a shadow falling on it keeps it, as a cell drawn over it does",
      len(places(sc)) == 1 and not mine(sc), (places(sc), mine(sc)))
sc = run(frames(1, lambda i: (14, 40))
         + "console fill -p w1 0 0 10 30 ' '\nconsole flush\nconsole key 200\n")
check("and its window drawing without it is still what takes it away",
      len(places(sc)) == 1 and len(mine(sc)) == 1, sc.apc)
# Two windows in pixels, one over part of the other (Gitea #382): the one
# behind was dropped whole every frame -- "a picture was placed over it" --
# so a YouTube window behind a WhatsApp one was blank and WhatsApp's was
# sent again each frame. Each now has its own layer, in the windows' order,
# since at one z the terminal orders by id and a film's new id every frame
# would put it in front of the window covering it.
TWINUP = ("console flush\nconsole pane w1 2 2 10 30\n"
          "console pane w2 6 16 10 30\nconsole pane raise w2\n")


def twin(n):
    """n frames of windows w1 and w2 each placing its picture, w2 over
    part of w1."""
    return ("console pen default '#203040'\n"
            "console fill -p w1 0 0 10 30 ' '\n"
            "img draw %s 1 1 8 28 -m pixels -p w1\n" % GRAD
            + "console pen default '#405060'\n"
            "console fill -p w2 0 0 10 30 ' '\n"
            "img draw %s 1 1 8 28 -m pixels -p w2\n" % GRAD
            + "console flush\nconsole key 60\n") * n


sc = run(TWINUP + twin(6))
p = places(sc)
zs = [int(key(a, "z")) for a in p if key(a, "z") is not None]
check("two windows' pictures overlapping are each sent once and kept",
      len(p) == 2 and not mine(sc), (p, mine(sc)))
check("each below the cells, the one in front at the higher layer",
      len(zs) == 2 and all(-1610612736 < z < -1073741824 for z in zs)
      and zs[1] > zs[0], zs)
sc = run(TWINUP + twin(2) + "console pane raise w1\n" + twin(2))
p = places(sc)
zs = [int(key(a, "z")) for a in p if key(a, "z") is not None]
check("raising the one behind puts its picture above the other's",
      len(p) == 4 and zs[0] < zs[1] and zs[2] > zs[3] and
      len(mine(sc)) == 2, (zs, mine(sc)))

# A cleared screen takes its pictures with it: the screen saver clears and
# draws its rain, and a wallpaper or a window's picture below the cells
# showed through every cell the rain left at the default background -- the
# whole of the wallpaper, and a YouTube window, through the saver.
sc = run(PIC % "-m pixels -u" + "console flush\n" + TWINUP + twin(1)
         + "console pen white black\nconsole clear\nconsole put 0 0 RAIN\n"
           "console flush\nconsole key 200\n")
check("clearing the screen deletes the wallpaper and the windows' pictures",
      len(places(sc)) == 3 and len(mine(sc)) == 3, (places(sc), mine(sc)))

# The wallpaper is never itself see-through (Gitea #387). Its "no colour"
# fill, made while translucency was on and before any picture was known --
# right after a screen saver's clear -- came out as the window face, and a
# non-primary display's whole desktop was Charcoal's face until a window
# passed over it.
sc = run("console pane w1 2 40 4 10\n"
         "console translucent 20 '#1e1e21' '#1e1e21'\nconsole behind on\n"
         "console pen default default\nconsole fill 0 0 10 30 ' '\n"
         "console behind off\nconsole translucent off\nconsole flush\n"
         "console key 200\n")
check("the wallpaper's fill stays without a colour while translucency is on",
      all(bg(sc, r, c) is None for r in range(10) for c in range(30)),
      [bg(sc, 3, 5), sc.p[3][5]])

sc = run(PIC % "-m pixels -u" + "console flush\n")
z = key(places(sc)[0], "z") if places(sc) else None
check("the wallpaper went further down to make room: %s" % z,
      z is not None and int(z) <= -1610612736, places(sc))

# A window's picture that changed only in part goes out as that part,
# edited into the one already on the terminal (Gitea #404), where the
# terminal says it can: kitty's a=f,r=1, which Blit takes from 0.3.1. On a
# terminal that cannot, the same frame is a whole picture again.
GRAD2 = png("grad2.png", 48, 48, lambda x, y: (255, 255, 255) if 20 <= x < 26 and 20 <= y < 26
            else (x * 5 % 256, y * 5 % 256, 90))
EDITS = ("console key 400\nconsole pane w1 2 2 10 30\n"
         "img draw %s 1 1 8 28 -m pixels -p w1\nconsole flush\nconsole key 60\n"
         "img draw %s 1 1 8 28 -m pixels -p w1\nconsole flush\nconsole key 60\n"
         % (GRAD, GRAD2))
sc, out = run(EDITS, caps=["kitty", "kedit"], raw=True)
ed = [a for a in sc.apc if "a=f" in a and "i=4202" not in a]
whole = len(out.split(b"a=T,f=24")[1]) if b"a=T,f=24" in out else 0
check("a picture that changed only in part is sent as that part, edited in place",
      len(places(sc)) == 1 and len(ed) == 1 and key(ed[0], "r") == "1"
      and int(key(ed[0], "s")) * 4 < int(key(places(sc)[0], "s"))
      and int(key(ed[0], "v")) * 4 < int(key(places(sc)[0], "v")), (places(sc), ed))
sc2 = run(EDITS, caps=["kitty"])
check("and on a terminal that cannot edit one, it is a whole picture again",
      len(places(sc2)) == 2 and not [a for a in sc2.apc if "a=f" in a and "i=4202" not in a],
      (places(sc2), sc2.apc))

# Edits stopping -- a display that cannot apply one has joined -- drops
# what was edited, so the same picture placed again goes out whole.
UNEDIT = EDITS + ("console imgedit off\nconsole flush\n"
                  "img draw %s 1 1 8 28 -m pixels -p w1\nconsole flush\nconsole key 60\n"
                  % GRAD2)
sc3 = run(UNEDIT, caps=["kitty", "kedit"])
check("once edits stop, a picture that was edited is sent whole again",
      len(places(sc3)) == 2 and len([a for a in sc3.apc if "a=f" in a and "i=4202" not in a]) == 1,
      (places(sc3), sc3.apc))

# A picture changed over most of itself -- a film's next frame -- goes as
# an edit of the whole of it into the same image where the terminal takes
# one (0.99.396), with no new image and no delete behind it: on Blit each
# new image was a new texture and a placement torn down, every frame. Not
# inside hold unless the desktop says so, since an older server's emulator
# would keep every frame; and with only part-edits allowed it is a new
# picture as it was.
GRAD3 = png("grad3.png", 48, 48, lambda x, y: (255 - x * 5 % 256, 255 - y * 5 % 256, 200))
WHOLE = ("console key 400\nconsole pane w1 2 2 10 30\n"
         "img draw %s 1 1 8 28 -m pixels -p w1\nconsole flush\nconsole key 60\n"
         "img draw %s 1 1 8 28 -m pixels -p w1\nconsole flush\nconsole key 60\n"
         % (GRAD, GRAD3))
sc = run(WHOLE, caps=["kitty", "kedit"])
ed = [a for a in sc.apc if "a=f" in a and "i=4202" not in a]
check("a picture changed all over goes as one edit of the whole of it, same image",
      len(places(sc)) == 1 and len(ed) == 1 and not mine(sc)
      and key(ed[0], "i") == key(places(sc)[0], "i")
      and key(ed[0], "s") == key(places(sc)[0], "s")
      and key(ed[0], "v") == key(places(sc)[0], "v"), (places(sc), ed, mine(sc)))
sc = run("console imgedit on\n" + WHOLE, caps=["kitty", "kedit"])
check("with only part-edits allowed it is a new picture, the old deleted behind it",
      len(places(sc)) == 2 and len(mine(sc)) == 1, (places(sc), mine(sc)))
sc = run("console imgedit whole\nconsole imgedit off\n" + WHOLE, caps=["kitty", "kedit"])
check("and with edits off it is a new picture too",
      len(places(sc)) == 2 and not [a for a in sc.apc if "a=f" in a and "i=4202" not in a],
      places(sc))

# A window's picture by descriptor (Blit ADR 0202): on a Blit session that
# offers a frame socket, the pixels go as a sealed memfd and the terminal is
# given only the placement, a=p, under the same id; the next frame in the
# same rectangle is a frame alone, with nothing on the terminal. The
# stand-in refuses what Blit refuses -- a wrong token, an unsealed or short
# memfd, a sequence that does not rise -- so a frame it logs is one Blit
# would have taken. Without the socket, or refused, it is a=T as before.
FS = os.path.join(D, "fs.log")


def framesrv(tok="tok-kitgfx"):
    nm = "hibr-kitgfx-%d" % os.getpid()
    open(FS, "w").close()
    p = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                       "frameserve.py"), nm, tok, FS])
    for _ in range(50):
        if "listening" in open(FS).read():
            break
        time.sleep(0.05)
    return p, {"BLIT_FRAME_SOCKET": "@" + nm, "BLIT_FRAME_TOKEN": "tok-kitgfx"}


def logged():
    return [json.loads(l) for l in open(FS) if l.strip()]


FRAMES = ("console key 400\nconsole pane w1 2 2 10 30\n"
          "img draw %s 1 1 8 28 -m pixels -p w1\nconsole flush\nconsole key 80\n"
          "img draw %s 1 1 8 28 -m pixels -p w1\nconsole flush\nconsole key 80\n"
          "console put 0 0 'FRAMES DRAWN'\nconsole flush\nconsole key 200\n"
          % (GRAD, GRAD3))
srv, fenv = framesrv()
sc = run(FRAMES, caps=["kitty"], env=fenv)
srv.terminate()
srv.wait()
got = [x for x in logged() if x["kind"] == "frame"]
pl = [a for a in sc.apc if "a=p" in a]
check("a window's picture goes to Blit by descriptor and is only placed on the terminal",
      len(got) == 2 and len(pl) == 1 and not places(sc) and not mine(sc)
      and key(pl[0], "i") == str(got[0]["id"]) and key(pl[0], "C") == "1",
      (got, pl, places(sc)))
check("and its next frame in the same place is a frame alone, the next in sequence",
      len(got) == 2 and got[1]["id"] == got[0]["id"] and got[1]["seq"] == got[0]["seq"] + 1
      and got[0]["w"] == int(key(pl[0], "c")) * CELL[0]
      and got[0]["h"] == int(key(pl[0], "r")) * CELL[1],
      got)
srv, fenv = framesrv(tok="another")
sc = run(FRAMES, caps=["kitty"], env=fenv)
srv.terminate()
srv.wait()
check("a session that refuses the hello gets the picture on the terminal as before",
      len(places(sc)) == 2 and not [a for a in sc.apc if "a=p" in a]
      and not [x for x in logged() if x["kind"] == "frame"]
      and [x for x in logged() if x.get("why") == "hello"], (places(sc), logged()))
sc = run(FRAMES, caps=["kitty"], env={"BLIT_FRAME_SOCKET": "@hibr-kitgfx-none-%d" % os.getpid(),
                                      "BLIT_FRAME_TOKEN": "t"})
check("and so does one whose frame socket is not there",
      len(places(sc)) == 2 and not [a for a in sc.apc if "a=p" in a], places(sc))

# A pane that moves takes its picture with it: the same image and
# placement, placed again where the pane now is, which the terminal moves
# in place -- nothing deleted, nothing sent again (Gitea #559). Sent again,
# a window's picture was a new image of up to a megabyte on every step of
# a drag, and a terminal that dropped the old one before the new one had
# arrived showed the desktop through the window. A full-screen game draws
# its picture and no cells, and the old one used to stay on the first
# display for good once the window moved to the other (hibr-boxer's
# report, 0.99.392): it is the one picture, moved, so it cannot.
QUAD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "img-quad.jpg")
MOVED = ("console pane w1 0 0 10 20\n"
         "img draw %s 0 0 8 16 -m pixels -p w1\nconsole flush\nconsole key 200\n"
         "console pane w1 12 30 10 20\n"
         "img draw %s 0 0 8 16 -m pixels -p w1\nconsole flush\nconsole key 200\n"
         % (QUAD, QUAD))
sc = run(MOVED, rows=30, cols=80)
pl = places(sc)
mv = [(r, c, a) for r, c, a in sc.kplace if "a=p" in a]
check("a pane that moves takes its picture with it: placed again under its own "
      "image and placement, never deleted or sent again",
      len(pl) == 1 and key(pl[0], "p") == "1" and not [a for a in deletes(sc) if "d=A" not in a]
      and len(mv) == 1 and mv[0][:2] == (12, 30)
      and key(mv[0][2], "i") == key(pl[0], "i") and key(mv[0][2], "p") == "1",
      (pl, mv, deletes(sc)))
# And a window left undrawn on the frame it moves -- the desktop leaves a
# window alone that has not changed -- keeps its picture all the same.
sc = run("console pane w1 0 0 10 20\n"
         "img draw %s 0 0 8 16 -m pixels -p w1\nconsole flush\nconsole key 200\n"
         "console pane w1 12 30 10 20\nconsole flush\nconsole key 200\n"
         "console pane w1 3 40 10 20\nconsole flush\nconsole key 200\n" % QUAD,
         rows=30, cols=80)
mv = [(r, c) for r, c, a in sc.kplace if "a=p" in a]
check("and one its window does not draw again as it moves goes with it too",
      len(places(sc)) == 1 and not [a for a in deletes(sc) if "d=A" not in a] and mv == [(12, 30), (3, 40)],
      (places(sc), mv, deletes(sc)))

# A picture under the text that nobody placed this frame -- a display's
# wallpaper while the layout changes -- stays on the terminal, and goes
# behind the first new one, after it in the frame that sends it whole: a
# display left without a wallpaper for the frames between was Blit's
# recorder's catch (Gitea #559). Kept a second at most when none comes.
ORPH = ("img draw %s 0 0 8 20 -m pixels -u\nconsole flush\nconsole key 200\n"
        "console put 20 0 x\nconsole flush\nconsole key 200\n"
        "console put 20 1 y\nconsole flush\nconsole key 200\n"
        "img draw %s 0 30 8 20 -m pixels -u\nconsole flush\nconsole key 200\n"
        % (GRAD, GRAD3))
sc, out = run(ORPH, rows=24, cols=60, raw=True)
tx = [m.start() for m in re.finditer(rb"\x1b_G[^;\x1b]*a=T", out)]
dl = [m.start() for m in re.finditer(rb"\x1b_Ga=d,d=I", out)]
fr = [m.start() for m in re.finditer(rb"\x1b\[\?2026h", out)]
same = (len(tx) == 2 and len(dl) == 1 and tx[1] < dl[0]
        and not [f for f in fr if tx[1] < f < dl[0]])
check("a wallpaper nobody placed stays until its replacement is sent, and goes behind it in the same frame",
      same, (len(tx), len(dl), out[-300:] if not same else ""))
sc, out = run("img draw %s 0 0 8 20 -m pixels -u\nconsole flush\nconsole key 200\n"
              "console put 20 0 x\nconsole flush\nconsole key 1500\n"
              "console put 20 1 y\nconsole flush\nconsole key 200\n" % GRAD,
              rows=24, cols=60, raw=True, settle=2.5)
check("and one with no replacement goes after a second",
      len(re.findall(rb"\x1b_Ga=d,d=I", out)) == 1, out[-200:])
# Restart Desktop is an exec: the same process, so the same pid and the
# same band of picture ids. Counting from the start again handed the new
# desktop the old one's ids -- which hold and Blit had just deleted, and
# whose frames Blit refuses as deleted, so the restarted desktop drew no
# pictures at all (0.99.400). The count goes across the exec in
# HIBR_KITTYID, so the picture drawn after it has an id of its own.
EX2 = os.path.join(D, "ex2.hibr")
EX1 = os.path.join(D, "ex1.hibr")
exbody = ("%sconsole open\nimg draw %s 1 1 6 12 -m pixels\nconsole flush\n"
          "console key 300 > /dev/null\nconsole close\n" % (load("console", "img"), GRAD))
open(EX2, "w").write(exbody)
open(EX1, "w").write(exbody + 'exec "$HIBR" %s\n' % EX2)
t = Term(EX1, rows=24, cols=60, settle=1.5, cellw=8, cellh=16,
         env={"HIBR_GFX": "kitty"})
# Counted in the bytes: the screen model keeps the control strings of the
# session it can see, and the console's close ends the first one.
def rawplaces(out):
    return [m.decode() for m in re.findall(rb"\x1b_(G[^;\x1b]*a=T[^;\x1b]*)", out)]
for _ in range(40):
    if len(rawplaces(t.out)) >= 2:
        break
    t.collect(0.25)
pl = rawplaces(t.out)
ids = [key(a, "i") for a in pl]
t.quit(None, 0.5)
check("a picture drawn after an exec in place has an id of its own",
      len(ids) == 2 and ids[0] != ids[1], (ids, pl))

# Restart Desktop closes with -k (Gitea #559): the screen and its pictures
# stay for the process the exec starts, which deletes them in its own first
# frame, inside the one synchronized update that sends its pictures whole.
# Closed outright, every picture went and the alternate screen was left a
# second before the new desktop drew: every display without its wallpaper.
EX1K = os.path.join(D, "ex1k.hibr")
open(EX1K, "w").write(exbody.replace("console close\n", "console close -k\n")
                      + 'exec "$HIBR" %s\n' % EX2)
t = Term(EX1K, rows=24, cols=60, settle=1.5, cellw=8, cellh=16,
         env={"HIBR_GFX": "kitty"})
for _ in range(40):
    if len(rawplaces(t.out)) >= 2:
        break
    t.collect(0.25)
out = t.out
t.quit(None, 0.5)
tx = [m.start() for m in re.finditer(rb"\x1b_G[^;\x1b]*a=T", out)]
if len(tx) >= 2:
    mid = out[tx[0]:tx[1]]
    wipe = mid.rfind(b"a=d,d=A")
    frame = mid.rfind(b"\x1b[?2026h")
    check("a restart's close keeps the screen and its pictures, and the next "
          "process deletes them inside the frame that draws its own",
          b"\x1b[?1049l" not in mid and mid.count(b"a=d") == 1 and wipe > frame >= 0
          and b"\x1b[?2026l" not in mid[frame:], mid[-400:])
else:
    check("a restart's close keeps the screen and its pictures, and the next "
          "process deletes them inside the frame that draws its own", False, out[-400:])

# A wallpaper under the text and a window's picture with the same rectangle
# are two regions (Gitea #418, 0.99.415). A full-screen window's picture has
# exactly the display's rectangle, and so does a wallpaper that fills it --
# stretched, or zoomed to a picture of the display's own shape -- and each
# took the other for its own older self: the wallpaper was placed whole
# again every repaint, and the window's picture deleted and placed again
# with it, which on the owner's laptop was 430 ms once a second.
SAMERECT = ("console pane w1 0 0 8 28\n"
            + "img draw %s 0 0 8 28 -m pixels -u\nimg draw %s 0 0 8 28 -m pixels -p w1\n"
              "console flush > /dev/null\nconsole key 60 > /dev/null\n" % (GRAD, GRAD3) * 3)
sc = run(SAMERECT, caps=["kitty"])
sd = [a for a in sc.apc if "a=d" in a and "d=I" in a]
check("a wallpaper and a window's picture at the same rectangle are each placed "
      "once, and neither deletes the other",
      len(places(sc)) == 2 and not sd, (places(sc), sd))

# A picture drawn with a crop -- a wallpaper zoomed to fill -- placed under
# the text a second time in the same place is kept, not hashed and placed
# again (Gitea #418, 0.99.414). The img module remembered nothing for a
# cropped placement, so a zoomed wallpaper was placed whole on every repaint.
# The console sends a repeated picture once either way, so the placements
# cannot tell the two paths apart; img's own debug line can.
KEPTLOG = os.path.join(D, "kept.log")
KEPT = ("set -d 3\nexec 2> %s\n"
        "img draw %s 0 0 8 28 -m pixels -u -c 0 6 48 36\nconsole flush > /dev/null\n"
        "img draw %s 0 0 8 28 -m pixels -u -c 0 6 48 36\nconsole flush > /dev/null\n"
        "console key 200 > /dev/null\n" % (KEPTLOG, GRAD, GRAD))
run(KEPT, caps=["kitty"])
kl = open(KEPTLOG).read() if os.path.exists(KEPTLOG) else ""
check("a cropped picture placed under the text again in the same place is kept",
      "kept the picture already placed" in kl, kl[-600:])

# A picture with its own transparency (dpover, 0.99.535): a tray icon over
# a see-through bar, where no one colour can stand behind it. It goes as
# RGBA (f=32) above the cells (z=1), and the cells under it keep their own
# colours -- a window's picture blanks them, this one must not. A sixel
# terminal cannot blend, so the call fails and the caller flattens instead.
ALPHA = os.path.join(D, "alpha.png")


def _chunk(tag, data):
    body = tag + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))


open(ALPHA, "wb").write(
    b"\x89PNG\r\n\x1a\n"
    + _chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 16, 8, 6, 0, 0, 0))
    + _chunk(b"IDAT", zlib.compress(b"".join(
        b"\x00" + bytes(v for x in range(16) for v in (250, 250, 250, 255 if (x + y) % 2 else 0))
        for y in range(16))))
    + _chunk(b"IEND", b""))
AST = os.path.join(D, "alpha.st")
ABAR = ('console pane bar 0 0 1 40\nconsole pen "#ffffff" "#204060"\n'
        'console put -p bar 0 0 "%s"\n' % (" " * 40))
sc = run(ABAR + 'img draw %s 0 4 1 2 -m pixels -p bar -a; echo "st=$?" > %s\n'
         'console flush\nconsole key 300\n' % (ALPHA, AST))
pl = places(sc)
check("a picture with its own transparency goes as RGBA, above the cells",
      len(pl) == 1 and key(pl[0], "f") == "32" and key(pl[0], "z") == "1"
      and len(payload(sc)) == 16 * 16 * 4 and "st=0" in open(AST).read(), (pl, open(AST).read()))
# -s draws it at a size of its own inside its cells: fitted into that part
# of the box, its shape kept, centred, the rest clear -- a tray icon sat
# edge to edge in its row, stretched to the box (the owner, 2026-11-15).
# The box here is two cells of 8 by 16 pixels, so 50 is an 8 by 8 icon at
# 4, 4 of a 16 by 16 canvas.
sc = run(ABAR + 'img draw %s 0 4 1 2 -m pixels -p bar -a -s 50\nconsole flush\nconsole key 300\n'
         % ALPHA)
pa = payload(sc)
alphas = [pa[i * 4 + 3] for i in range(len(pa) // 4)] if len(pa) == 16 * 16 * 4 else []
inside = [alphas[y * 16 + x] for y in range(4, 12) for x in range(4, 12)] if alphas else []
outside = [alphas[y * 16 + x] for y in range(16) for x in range(16)
           if not (4 <= x < 12 and 4 <= y < 12)] if alphas else []
check("-s fits a picture into that part of its cells, its shape kept and centred, the rest clear",
      len(pa) == 16 * 16 * 4 and inside and min(inside) > 0 and max(outside) == 0,
      (len(pa), inside[:8], max(outside) if outside else None))
check("and the cells under it keep their own colour, where a window's picture blanks them",
      bg(sc, 0, 4) == (32, 64, 96) and bg(sc, 0, 5) == (32, 64, 96), (bg(sc, 0, 4), bg(sc, 0, 5)))
sc = run(ABAR + 'img draw %s 0 4 1 2 -m pixels -p bar -a; echo "st=$?" > %s\n'
         'console flush\nconsole key 300\n' % (ALPHA, AST), gfx="sixel")
check("a sixel terminal cannot blend one: the call fails, and nothing is placed",
      "st=1" in open(AST).read() and not places(sc) and not sc.images, open(AST).read())
sc = run(ABAR + 'img draw %s 0 4 1 2 -m pixels -p bar -a\nconsole flush\nconsole key 200\n'
         'console put -p bar 0 4 "  "\nimg draw %s 0 4 1 2 -m pixels -p bar -a\n'
         'console flush\nconsole key 200\n'
         'console put -p bar 0 0 "%s"\nconsole flush\nconsole key 200\n'
         % (ALPHA, ALPHA, " " * 40))
# Its own delete is d=I; the d=A every console sends as it closes is not it.
dl = [x for x in deletes(sc) if "d=I" in x]
check("cells drawn under it while it is placed keep it; the pane drawn without it takes it away",
      len(places(sc)) == 1 and len(dl) == 1, (places(sc), dl))
# A tray icon is a picture of the bar's own, and the bar is a top pane: it
# moves with its bar as a placement, never deleted and sent again -- the
# bar's own top-ness counted against it, so moved along its own row -- as
# the bar does when the primary display changes -- it never moved (Gitea #559).
TRAYMV = ('console pane bar 0 0 1 40\nconsole pane top bar\n'
          'console put -p bar 0 0 "%s"\n'
          'img draw %s 0 4 1 2 -m pixels -p bar -a\nconsole flush\nconsole key 200\n'
          'console pane bar 0 6 1 40\nconsole put -p bar 0 0 "%s"\n'
          'img draw %s 0 4 1 2 -m pixels -p bar -a\nconsole flush\nconsole key 200\n'
          % (" " * 40, ALPHA, " " * 40, ALPHA))
sc = run(TRAYMV, rows=24, cols=60)
mv = [(r, c) for r, c, a in sc.kplace if "a=p" in a]
check("a picture in a top pane moves with it as a placement, never deleted or sent again",
      len(places(sc)) == 1 and mv == [(0, 10)]
      and not [a for a in deletes(sc) if "d=A" not in a], (places(sc), mv, deletes(sc)))
shutil.rmtree(D, True)

report(140)
