#!/usr/bin/env python3
"""Drive the console display through a pseudo terminal and read what it emits.

The .t files cannot reach any of this, for the same reason tests/editor.py
exists: full-screen drawing only happens when there is a terminal to draw on.
Run it directly:  python3 tests/console.py [path-to-hibr]

Unlike the other suites this one mostly asserts on the *bytes* rather than on
the reassembled screen, because what is being checked is that the damage model
sends the right escapes and not merely that the right picture comes out.
"""
import os, re, signal, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen as sx
from screen import Term, Screen, check, report, tree, expect

if len(sys.argv) > 1:
    sx.HIBR = os.path.abspath(sys.argv[1])
MOD = tree("build/mods/console.so")


def run(script, feed=(), after=None, wait=2.5, rows=24, cols=80, caps=None, until=None):
    """Run a script under a pty, optionally feeding keys, and return its output:
    what came within wait seconds, or, given until (a pattern of bytes), once
    that has come -- thirty seconds at most -- since a fixed wait is a bet on
    how loaded the box is."""
    path = "/tmp/hibr-console-%d.hibr" % os.getpid()
    open(path, "w").write("mod load %s\n%s" % (MOD, script))
    t = Term(path, rows=rows, cols=cols, settle=0.4, caps=caps)
    t.keys(feed, settle=0.12, collect=0)
    if after:
        after(t)
    if until is None:
        t.collect(wait)
    else:
        deadline = time.time() + 30
        while not re.search(until, t.raw) and time.time() < deadline:
            t.collect(0.1)
    t.close()
    os.unlink(path)
    return t.raw, t.status


def counts(out):
    """The numbers the R line reports, one per flush the script measured."""
    m = re.search(rb"R ([-0-9 ]+)", out)
    return [int(x) for x in m.group(1).split()] if m else []


def drawn(out):
    """Everything emitted after the opening full paint: what follows the
    first frame's closing synchronized-update escape. It was found by the
    paint's absolute move to the last row, which since Gitea #353 is reached
    by a relative move and need not appear at all."""
    i = out.find(b"\x1b[?2026l")
    return out[i + len(b"\x1b[?2026l"):] if i >= 0 else out


o, _ = run('console open\nconsole flush\n'
           'console put 2 4 "hello screen"\nconsole flush\nconsole close\n')
check("the alternate screen is entered and left",
      b"\x1b[?1049h" in o and b"\x1b[?1049l" in o)
check("the cursor is hidden and given back",
      b"\x1b[?25l" in o and b"\x1b[?25h" in o)
check("text reaches the terminal in one piece", b"hello screen" in o)
check("it lands where it was put", b"\x1b[3;5Hhello screen" in drawn(o))

o, _ = run('console open\na := console flush\n'
           'console put 5 10 "0000"\nb := console flush\n'
           'console put 5 10 "0001"\nc := console flush\n'
           'd := console flush\nconsole close\necho "R $a $b $c $d"\n')
n = counts(o)
# Every frame is bracketed in synchronized output's pair (Gitea #338), so
# what the diff itself cost is the count less the pair.
SYNC = len(b"\x1b[?2026h\x1b[?2026l")
# Since Gitea #353 a blank screen is painted a row at a time with an erase
# to the end of the line, where it was every cell, about 1960 bytes.
check("the first flush paints the whole screen, an erase a row: %r" % n[:1],
      n and 24 * 3 <= n[0] < 400 and o.count(b"\x1b[K") >= 24)
check("only the changed run is sent afterwards",
      len(n) > 1 and n[1] - SYNC < 20)
check("one changed cell costs about one escape",
      len(n) > 2 and n[2] - SYNC < 12)
check("an unchanged screen sends nothing at all", len(n) > 3 and n[3] == 0)

o, _ = run('console open\nconsole flush\n'
           'console put 1 0 "漢字ab"\nb := console flush\n'
           'console put 1 1 "X"\nc := console flush\nconsole close\necho "R $b $c"\n')
d = drawn(o)
check("a wide glyph is written whole", "漢字ab".encode() in d)
check("overwriting half of one clears the other half",
      re.search(rb"\x1b\[2;1H X", d) is not None)

o, _ = run('console open\nconsole flush\nconsole put 3 0 "éf"\n'
           'console flush\nconsole close\n')
d = drawn(o)
check("a combining mark rides with its base rather than taking a cell",
      "éf".encode() in d and b"\x1b[4;1H" in d)

o, _ = run('console open\nconsole flush\nconsole pane box 5 10 3 6\n'
           'console put -p box 0 0 "abcdefghij"\n'
           'console put -p box 1 4 "zzzz"\n'
           'console put -p box 9 0 "offpane"\n'
           'console flush\nconsole close\n')
d = drawn(o)
check("a pane clips what is too wide for it", b"\x1b[6;11Habcdef" in d)
check("it clips from the pane's own origin", b"\x1b[7;15Hzz" in d)
check("a row outside the pane draws nothing", b"offpane" not in d)

# `console fill` took no -p until 0.99.174, and its usage line did not
# mention one either -- so every caller that passed one read its positions
# two words late: the row came from the literal "-p" (atoi, 0), the column
# from the pane's name (0), and the glyph from what was meant to be the
# height. Contacts' list divider, `fill -p w2 1 34 16 1 "|"`, was therefore
# one row of 34 columns at the **top left of the screen** filled with the
# text "16" -- a window writing over the menu bar, and staying there,
# since the bar only repaints when its own key changes (Gitea #208).
o, _ = run('console open\nconsole flush\nconsole pane box 5 10 3 6\n'
           'console fill -p box 1 2 1 3 "x"\n'
           'console fill -p nosuch 0 0 1 1 "q" 2> /dev/null\n'
           'echo "ST[$?]"\n'
           'console flush\nconsole close\n')
d = drawn(o)
check("a pane's own fill lands inside it, in the pane's coordinates",
      b"\x1b[7;13Hxxx" in d)
# A rectangle larger than the pane is clipped to it rather than refused:
# the pane is 3 rows of 6 at 5,10, so o's reach rows 6-8 and columns
# 11-16 of the screen and not a cell more.
o2, _ = run('console open\nconsole flush\nconsole pane box 5 10 3 6\n'
            'console fill -p box 0 0 9 99 "o"\n'
            'console flush\nconsole close\n')
d2 = drawn(o2)
check("and a fill wider and taller than the pane is clipped to it",
      b"oooooo" in d2 and b"ooooooo" not in d2
      and b"\x1b[6;11H" in d2 and b"\x1b[9;" not in d2 and b"\x1b[5;" not in d2)
# The text "16" is looked for in what was drawn, not in the escapes around
# it: the display's own mode request for 1016 carries those digits too.
check("nothing a paned fill does reaches the top left of the screen",
      b"\x1b[1;1H" not in d and
      b"16" not in re.sub(rb"\x1b\[[?>=]?[0-9;$]*[a-zA-Z]", b"", d))
check("a fill naming a pane that is not there says so and fails",
      b"ST[1]" in o)

# `console line` is the Mystify saver's whole drawing, one call a line
# where it was a `console put` a cell: 13.7% of a core at 49x174, 1.3%
# after. It is Bresenham's, end to end, both ends drawn, and anything
# off the screen is clipped by the put it is made of.
def linerun(cmd):
    o, _ = run('console open\n' + cmd + 'console flush\nconsole close\n')
    sc = Screen()
    sc.feed(o.decode("utf-8", "replace"))
    return sc


sc = linerun('console line 2 2 6 20 x\nconsole line 0 5 0 5 z\n')
check("a line runs from one cell to the other, both ends drawn",
      sc.row(2).startswith("  xxx") and sc.row(6).rstrip().endswith("xxx")
      and len(sc.row(6).rstrip()) == 21 and sc.row(7).strip() == "", sc.row(6))
check("a line from a cell to itself is that cell", sc.row(0).rstrip() == "     z",
      sc.row(0))
sc = linerun('console line 30 -10 -4 200 y\nconsole line 3 70 3 120 q\n'
             'console put 10 0 alive\n')
check("a line running off the screen is clipped, and the console goes on",
      sc.row(3).rstrip().endswith("q" * 10) and sc.row(10).startswith("alive"),
      sc.row(3))

o, _ = run('console open\nconsole flush\n'
           'console pane a 5 10 3 20\nconsole pane b 6 15 3 20\n'
           'l := console pane list\necho "L[$l]"\n'
           'console pane raise a\nl := console pane list\necho "L[$l]"\n'
           'console pane lower a\nl := console pane list\necho "L[$l]"\n'
           'g := console pane b\necho "G[$g]"\nconsole close\n')
L = [m.decode() for m in re.findall(rb"L\[([^\]]*)\]", o)]
check("panes list bottom to top in the order they were made",
      L and L[0] == "a b")
check("raise moves a pane to the top", len(L) > 1 and L[1] == "b a")
check("lower moves it back to the bottom", len(L) > 2 and L[2] == "a b")
check("a pane reports its own geometry",
      re.search(rb"G\[6 15 3 20\]", o) is not None)

o, _ = run('console open\nconsole flush\n'
           'console pane a 5 10 3 20\nconsole pane b 6 15 3 20\n'
           'for r in 4 6 6 6 20; do\n'
           '  for c in 5 12 17 40 10; do\n'
           '    h := console hit $r $c\n    echo "H[$r,$c=$h]"\n'
           '  done\ndone\nconsole close\n')
H = dict((m.decode().split("=") + [""])[:2]
         for m in re.findall(rb"H\[([^\]]*)\]", o))
check("a cell outside every pane hits nothing", H.get("4,5") == "")
check("a cell in one pane only hits it", H.get("6,12") == "a")
check("a cell in two hits the topmost", H.get("6,17") == "b")
check("a cell past the right edge hits nothing", H.get("6,40") == "")
check("a cell past the bottom edge hits nothing", H.get("20,10") == "")

o, _ = run('console open\nconsole flush\n'
           'console pane a 5 10 3 20\nconsole pane b 6 15 3 20\n'
           'console pane raise a\nh := console hit 6 17\necho "H[$h]"\n'
           'console pane drop a\nl := console pane list\necho "L[$l]"\n'
           'h := console hit 6 17\necho "H[$h]"\n'
           'if console pane drop a; then echo "TWICE"; fi\nconsole close\n')
check("raising changes what a click finds",
      re.search(rb"H\[a\]", o) is not None)
check("dropping a pane removes it from the stack",
      re.search(rb"L\[b\]", o) is not None)
check("and a click then falls through to what was below",
      o.count(b"H[b]") == 1)
check("dropping a pane that is gone fails", b"TWICE" not in o)

o, _ = run('console open\nconsole flush\n'
           'console pane a 5 10 1 20\nconsole pane b 5 15 1 20\n'
           'console put -p a 0 0 "aaaaaaaaaa"\n'
           'console put -p b 0 0 "bbbbb"\n'
           'console flush\nconsole close\n')
check("the pane drawn last wins the cells they share",
      re.search(rb"\x1b\[6;11Haaaaabbbbb", drawn(o)) is not None)

o, _ = run('console open\nconsole flush\nconsole pen red blue bold\n'
           'console put 1 1 "styled"\nconsole flush\nconsole close\n')
check("the pen becomes one SGR before the run",
      b"\x1b[0;1;38;5;1;48;5;4mstyled" in drawn(o))

o, _ = run('console open\nconsole flush\nconsole pen "#ff8800"\n'
           'console put 1 1 "rgb"\nconsole flush\nconsole close\n')
check("a hex colour becomes a true-colour SGR",
      b"38;2;255;136;0" in drawn(o))

# -s keeps the pen and -r puts it back, so a widget can draw itself lit and
# leave its caller's pen alone (Gitea #370).
o, _ = run('console open\nconsole flush\nconsole pen red blue bold\n'
           'console pen -s\nconsole pen "#ff8800"\nconsole put 1 1 "lit"\n'
           'console pen -r\nconsole put 1 5 "back"\nconsole flush\nconsole close\n')
check("console pen -r puts back the pen -s kept",
      b"38;2;255;136;0mlit" in drawn(o) and
      b"\x1b[0;1;38;5;1;48;5;4m" in drawn(o) and drawn(o).rstrip().find(b"back") >
      drawn(o).find(b"\x1b[0;1;38;5;1;48;5;4m"), drawn(o)[-200:])

# Framing, Blit's SGR 51 (ADR 0210): a pen names its kind and the colour its
# lines are drawn in, and the console sends exactly that and nothing for a
# pen that names neither -- a terminal that has never heard of 51 must
# never be sent one.
o, _ = run('console open\nconsole flush\n'
           'console pen "#000000" "#dddddd" framed\nconsole put 1 1 "a"\n'
           'console pen "#000000" "#dddddd" framed-thick\nconsole put 1 3 "b"\n'
           'console pen "#000000" "#d6d6d6" framed-slate\nconsole put 1 5 "c"\n'
           'console pen "#ffffff" "#4e4e56" framed "line=#a8a8b0"\nconsole put 1 9 "e"\n'
           'console pen "#000000" "#fff3a0" framed-rule\nconsole put 1 11 "f"\n'
           'console flush\nconsole close\n')
d = drawn(o)
check("each framing kind is SGR 51 with its own sub-parameter, and line= is SGR 58",
      re.search(rb"\x1b\[0;51;[0-9;]*ma", d) is not None and
      re.search(rb"\x1b\[0;51:3;[0-9;]*mb", d) is not None and
      re.search(rb"\x1b\[0;51:2;[0-9;]*mc", d) is not None and
      re.search(rb"\x1b\[0;51:5;[0-9;]*mf", d) is not None and
      re.search(rb"\x1b\[0;51;[0-9;]*;58:2::168:168:176me", d) is not None, d[-400:])
# A key cap's bevel (Blit ADR 0237, Gitea #604): 51:6 raised and 51:7
# pressed, the light edge the foreground and the dark edge the line colour.
o, _ = run('console open\nconsole flush\n'
           'console pen "#cbd5e0" "#2d3748" framed-raised "line=#0a0e14"\nconsole put 1 1 "g"\n'
           'console pen "#cbd5e0" "#2d3748" framed-pressed "line=#0a0e14"\nconsole put 1 3 "h"\n'
           'console flush\nconsole close\n')
d = drawn(o)
check("a key cap's cells are SGR 51:6 raised and 51:7 pressed, the dark edge SGR 58",
      re.search(rb"\x1b\[0;51:6;[0-9;]*;58:2::10:14:20mg", d) is not None and
      re.search(rb"\x1b\[0;51:7;[0-9;]*;58:2::10:14:20mh", d) is not None, d[-400:])
# A shadow the terminal draws, Blit's SGR 66 (ADR 0211): the cells keep what
# they hold, and an ordinary write takes it off again.
o, _ = run('console open\nconsole flush\nconsole pen white blue\nconsole put 1 1 "ab"\n'
           'console shadow 1 1 1 1 2 1 0 "#000000"\n'
           'console shadow 1 2 1 1 5 2 1\nconsole flush\nconsole close\n')
d = drawn(o)
check("console shadow marks each cell with SGR 66, kind, width and inset, and the "
      "cell keeps its glyph",
      re.search(rb"\x1b\[0;66:2:1:0;[0-9;:]*;58:2::0:0:0ma", d) is not None and
      re.search(rb"\x1b\[0;66:5:2:1;[0-9;]*mb", d) is not None, d[-300:])
o, _ = run('console open\nconsole flush\nconsole pen white blue\nconsole put 1 1 "a"\n'
           'console shadow 1 1 1 1 1 1 1\nconsole put 1 1 "a"\nconsole flush\nconsole close\n')
check("an ordinary write clears it", b"66:" not in drawn(o), drawn(o)[-200:])
o, _ = run('console open\nconsole flush\nconsole pen default default\n'
           'console shadow 1 1 1 3 3 1 0\nconsole flush\nconsole close\n')
check("and a blank that carries one is drawn, not erased",
      re.search(rb"66:3:1:0[0-9;]*m {3}", drawn(o)) is not None, drawn(o)[-200:])
o, _ = run('console open\nconsole flush\nconsole pen red blue bold\n'
           'console put 1 1 "plain"\nconsole fill 2 1 1 20 " "\n'
           'console flush\nconsole close\n')
check("and a pen that asks for neither never sends 51 or 58",
      b";51" not in o and b"[51" not in o and b"58:" not in o, drawn(o)[-200:])
o, _ = run('console open\nconsole flush\nconsole pen "#000000" "#dddddd" framed\n'
           'console put 1 1 "          "\nconsole put 1 30 "x"\nconsole flush\nconsole close\n')
check("a framed run of blanks is drawn, not erased: its lines still show",
      re.search(rb"51;[0-9;]*m {10}", drawn(o)) is not None, drawn(o)[-200:])
o, _ = run('console open\nconsole flush\nconsole pen "#000000" "#dddddd" framed-thick "line=#a8a8b0"\n'
           'console pen -s\nconsole pen red blue\nconsole put 1 1 "x"\n'
           'console pen -r\nconsole put 1 5 "kept"\nconsole flush\nconsole close\n')
check("console pen -s and -r keep the framing and the line colour",
      re.search(rb"51:3;[0-9;]*;58:2::168:168:176mkept", drawn(o)) is not None, drawn(o)[-300:])

SEQ = [b"\x1b[A", b"\x1b[1;5C", b"\x1b[1;2B", b"\x01", b"\x1b[15~", b"\x1b[H",
       b"\x1b[5~", b"\x1b[Z", b"\x1b[<0;13;4M", b"\x1bx", b"\xc3\xa9", b"\r",
       b"\x1b[200~pasted\x1b[201~", b"\x1b[1;4Z", b"\x1b"]
WANT = ["up", "ctrl-right", "shift-down", "ctrl-a", "f5", "home", "pageup",
        "shift-tab", "mouse press left 3 12", "alt-x", "é", "enter",
        "paste pasted", "alt-shift-tab", "escape"]
o, _ = run('console open\ni=0\nwhile [ $i -lt %d ]; do\n'
           '  k := console key 2000\n  if [ -z "$k" ]; then break; fi\n'
           '  echo "KEY[$k]"\n  i=$((i+1))\ndone\nconsole close\n' % len(SEQ),
           feed=SEQ, wait=3)
got = [m.decode("utf8", "replace") for m in re.findall(rb"KEY\[([^\]]*)\]", o)]
for i, w in enumerate(WANT):
    check("key %-16s decodes" % repr(w), i < len(got) and got[i] == w)

MOUSE = [b"\x1b[<0;13;4M", b"\x1b[<0;13;4m", b"\x1b[<2;40;10M",
         b"\x1b[<32;41;10M", b"\x1b[<64;5;5M", b"\x1b[<65;5;5M",
         b"\x1b[<66;5;5M", b"\x1b[<67;5;5M",
         b"\x1b[<16;7;7M", b"\x1b[<4;9;9M", b"\x1b\x1b[<0;20;6M"]
# The last is GNU screen's: with mouse reporting on it holds a lone escape
# until the next input, then sends both at once -- an escape, then a click,
# not alt-escape and stray text.
# 66 and 67 are a sideways wheel, or a trackpad's horizontal swipe. Testing
# only bit 0 of the button made them read as wheelup and wheeldown, so a
# sideways scroll moved a list up and down instead.
MWANT = ["mouse press left 3 12", "mouse release left 3 12",
         "mouse press right 9 39", "mouse drag left 9 40",
         "mouse wheelup 4 4", "mouse wheeldown 4 4",
         "mouse wheelleft 4 4", "mouse wheelright 4 4",
         "mouse ctrl-press left 6 6", "mouse shift-press left 8 8",
         "escape", "mouse press left 5 19"]
o, _ = run('console open\nconsole mouse drag\ni=0\nwhile [ $i -lt %d ]; do\n'
           '  k := console key 2000\n  if [ -z "$k" ]; then break; fi\n'
           '  echo "KEY[$k]"\n  i=$((i+1))\ndone\nconsole close\n' % len(MWANT),
           feed=MOUSE, wait=3)
check("mouse reporting is asked for when wanted",
      b"\x1b[?1002h" in o and b"\x1b[?1006h" in o)
check("and turned off again on the way out",
      b"\x1b[?1002l" in o or b"\x1b[?1000l" in o)
mgot = [m.decode("utf8", "replace") for m in re.findall(rb"KEY\[([^\]]*)\]", o)]
for mi, w in enumerate(MWANT):
    check("%-28s decodes" % w, mi < len(mgot) and mgot[mi] == w)

# A run of hovers already read is one: only where the pointer ends up is
# news, and a terminal reporting in pixels sends one for every pixel moved,
# each a wake of whatever waits (0.99.394). A click behind them is its own.
HOVERS = b"".join(b"\x1b[<35;%d;5M" % c for c in (10, 11, 12, 13)) + b"\x1b[<0;20;6M"
o, _ = run('console open\nconsole mouse motion\nfor i in 1 2 3; do\n'
           '  k := console key 1500\n  echo "KEY[$k]"\ndone\nconsole close\n',
           feed=[HOVERS], wait=4)
hgot = [m.decode("utf8", "replace") for m in re.findall(rb"KEY\[([^\]]*)\]", o)]
check("a run of hovers read together reaches the program as its last, then the click",
      hgot[:3] == ["mouse drag none 4 12", "mouse press left 5 19", ""], hgot)

# A mouse report has no bit for Super, so a click or a drag made with it
# held read as plain and Super could not be the drag modifier (Gitea #415).
# The console keeps what the last key event's modifiers said -- its own
# press and release among them -- and puts super- in front of a report
# made while it is down: a click with it is no tap, a tap after still is,
# num lock beside it changes nothing, the next key with no modifiers lets go
# of one whose release was lost, so does the terminal losing the keyboard,
# and a hover with it held is still a hover, coalesced as any is.
SUPM = [b"\x1b[57444;9u", b"\x1b[<0;13;4M", b"\x1b[<32;14;4M", b"\x1b[<0;14;4m",
        b"\x1b[57444;1:3u", b"\x1b[<0;13;4M",
        b"\x1b[57444;9u", b"\x1b[57444;1:3u",
        b"\x1b[57444;137u", b"\x1b[<0;2;2M", b"\x1b[97;1u", b"\x1b[<0;2;2M",
        b"\x1b[57444;9u", b"\x1b[O", b"\x1b[<0;2;2M",
        b"\x1b[57444;9u", b"\x1b[<35;5;5M\x1b[<35;6;5M", b"x"]
o, _ = run('console open\nconsole mouse motion\nconsole flush\no=\n'
           'for i in 1 2 3 4 5 6 7 8 9 10 11; do k := console key 3000; o+="[$k]"; done\n'
           'console close\necho "S $o"\n',
           after=lambda t: [(t.collect(0.3), os.write(t.fd, k), t.collect(0.06))
                            for k in SUPM], wait=3.0)
m = re.search(rb"S (\[.*\])", o)
sgot = re.findall(r"\[([^\]]*)\]", m.group(1).decode()) if m else []
check("a click, a drag and a release made with Super held carry super-, and "
      "Super let go after them is no tap",
      sgot[:4] == ["mouse super-press left 3 12", "mouse super-drag left 3 13",
                   "mouse super-release left 3 13", "mouse press left 3 12"], sgot)
check("a Super tapped alone after them is still a tap", sgot[4:5] == ["super"], sgot)
check("Super held with num lock on is Super, and a key with no modifiers lets "
      "go of it when its release was lost",
      sgot[5:8] == ["mouse super-press left 1 1", "a", "mouse press left 1 1"], sgot)
check("the terminal giving the keyboard away lets go of Super",
      sgot[8:9] == ["mouse press left 1 1"], sgot)
check("a hover with Super held is a hover, coalesced to its last",
      sgot[9:11] == ["mouse super-drag none 4 5", "x"], sgot)

# What a terminal sends that no person typed is never typed into anything
# (Gitea #379): a held pointer's report with signed offsets when nothing is
# held, a device control string, a privacy message, a start of string, an
# OSC, an APC, and a CSI nothing knows -- each taken whole, so only the
# keys between them arrive. One of these skipped a byte at a time typed
# `[<35;-5;-5M` into a terminal hundreds of times a second.
STRAYS = [b"\x1b[<35;-5;-5M", b"a", b"\x1bPsome dcs payload\x1b\\", b"b",
          b"\x1b^privacy message\x1b\\", b"c", b"\x1bXstart of string\x07", b"d",
          b"\x1b]999;garbage text\x07", b"e", b"\x1b_Gi=31;OK\x1b\\", b"f",
          b"\x1b[5;7;9}", b"g"]
expect(r"a held pointer's report with nothing held")
o, _ = run('console open\nconsole mouse click\nfor i in 1 2 3 4 5 6 7 8; do\n'
           '  k := console key 1500\n  echo "KEY[$k]"\ndone\nconsole close\n',
           feed=STRAYS, wait=5)
sgot = [m.decode("utf8", "replace") for m in re.findall(rb"KEY\[([^\]]*)\]", o)]
check("what a terminal sends unasked is taken whole and never typed",
      sgot[:8] == ["a", "b", "c", "d", "e", "f", "g", ""], sgot)

o, _ = run('console open\nconsole flush\nconsole close\n')
check("mouse reporting is off unless asked for",
      b"\x1b[?1002h" not in o and b"\x1b[?1000h" not in o
      and b"\x1b[?1003h" not in o)

expect(r"^usage: console mouse")
o, _ = run('console mouse nonsense\n')
check("a bad mouse mode is refused", b"usage" in o)

# A forked child that is ended by a signal leaves the terminal to the process
# that took it (Gitea #320): the console's fatal-signal cleanup, which every
# fork inherits, restored the terminal's modes and left the alternate screen
# from whichever process was signalled -- a background one was stopped by
# SIGTTOU for touching the terminal (the login screen's watchdog, left as two
# root processes in state T), and any other would have taken the display out
# of the alternate screen under the process still drawing on it.
o, st = run('console open\nconsole flush\nm1=$(stty -g)\n'
            '( sleep 30 ) &\nc=$!\nsleep 0.3\nkill -TERM "$c"\nsleep 0.6\n'
            'cs=$(ps -o stat= -p "$c" 2> /dev/null)\nm2=$(stty -g)\n'
            'console close\necho "child [${cs// /}] modes $([ "$m1" = "$m2" ] && echo same || echo changed)"\n',
            wait=1.0)
tail = o.decode("utf-8", "replace")
check("a forked child ended by a signal is not stopped, and leaves the terminal alone",
      "modes same" in tail and "child [T" not in tail and o.count(b"\x1b[?1049l") == 1,
      (tail[-120:], o.count(b"\x1b[?1049l")))

# A watched pipe nobody reads stops waking the wait (Gitea #323): a desktop
# whose watcher's pipe was no longer drained went round its loop 1,200 times
# a second. Muted after two seconds of that, said so, woken for again once it
# is read; a pipe that is read is never muted. The wait after the read is a
# second, not two: the writer adds a line every half second, so two seconds
# unread is the mute threshold itself, and the check then read a pipe muted
# again, correctly, about one run in three.
WLOOP = ('fn spin(secs) {\n local n=0 e\n e=$(( ${EPOCHREALTIME/./} + secs * 1000000 ))\n'
         ' while [ "${EPOCHREALTIME/./}" -lt "$e" ]; do console key 200 > /dev/null; n=$((n + 1)); done\n ret "$n"\n}\n')
expect(r"watched descriptor \d+ has been ready for \d+ ms with nothing reading it")
expect(r"watched descriptor \d+ is being read again")
o, _ = run('console open\nconsole flush\n' + WLOOP +
           'exec {f}< <(while :; do echo x; sleep 0.5; done)\nconsole watch "$f"\n'
           'a := spin 3\nb := spin 1\nw1 := console watching\n'
           'while read -t 0 -u "$f"; do read -r -u "$f" l; done\n'
           'spin 1 > /dev/null\nw2 := console watching\n'
           'console close\necho "W a=$a b=$b w1=[$w1] w2=[$w2] f=$f"\n', wait=8)
m = re.search(rb"W a=(\d+) b=(\d+) w1=\[([^]]*)\] w2=\[([^]]*)\] f=(\d+)", o)
check("a watched pipe nobody reads stops waking the wait after two seconds",
      m and int(m.group(1)) > 50 and int(m.group(2)) <= 8 and m.group(3) == m.group(5) + b":muted",
      m and m.groups() or o[-300:])
check("and it is woken for again once something reads it",
      m and m.group(4) == m.group(5), m and m.groups())
check("and the log names the descriptor", re.search(rb"watched descriptor \d+ has been ready", o) is not None)
o, _ = run('console open\nconsole flush\n'
           'exec {f}< <(while :; do echo x; sleep 0.05; done)\nconsole watch "$f"\nn=0\n'
           'e=$(( ${EPOCHREALTIME/./} + 3000000 ))\n'
           'while [ "${EPOCHREALTIME/./}" -lt "$e" ]; do console key 500 > /dev/null; '
           'while read -t 0 -u "$f"; do read -r -u "$f" l; done; n=$((n + 1)); done\n'
           'w := console watching\nconsole close\necho "W n=$n w=[$w] f=$f"\n', wait=6)
m = re.search(rb"W n=(\d+) w=\[([^]]*)\] f=(\d+)", o)
check("a busy pipe that is read is never muted",
      m and m.group(2) == m.group(3) and int(m.group(1)) > 20, m and m.groups() or o[-300:])

# The kitty keyboard protocol (Gitea #326). A terminal that answers its
# query is asked to tell chords apart (flag 1), once, and given its old
# flags back at close; one that does not answer is never sent the push.
# Every key such a terminal sends is named exactly as the bytes a terminal
# without the protocol would have sent are, and super -- which only this
# protocol can carry -- goes in front: super-c, super on an arrow, and caps
# lock never changing a name. A release and a lone modifier report nothing.
KEYS = [b"\x1b[99;9u", b"\x1b[99;5u", b"\x1b[99;69u", b"\x1b[27u",
        b"\x1b[99;3u", b"\x1b[97;4u", b"\x1b[1;9A", b"\x1b[99;9:3u",
        b"\x1b[57441;9u", b"\x1b[9;2u", b"\x1b[13;3u", b"x"]
KSCRIPT = ('console open\nconsole flush\no=\nfor i in 1 2 3 4 5 6 7 8 9 10; do '
           'k := console key 3000; o+="[$k]"; done\nconsole close\necho "K $o"\n')
def keyrun(caps):
    o, _ = run(KSCRIPT, after=lambda t: [(t.collect(0.4), os.write(t.fd, k),
                                          t.collect(0.08)) for k in KEYS],
               wait=3.0, caps=caps)
    m = re.search(rb"K (\S*)", o)
    return o, (m.group(1).decode() if m else "")
o, keys = keyrun(["kbd"])
check("kitty keyboard keys are named as before, super in front, caps lock "
      "and releases and a lone modifier left out",
      keys == "[super-c][ctrl-c][ctrl-c][escape][alt-c][alt-A][super-up]"
              "[shift-tab][alt-enter][x]", keys)
check("a terminal that answers the keyboard query is asked to tell chords "
      "apart and report every key with its base key and text (flags 1, 2, 4, 8 and 16), "
      "once, and given its flags back at close",
      o.count(b"\x1b[>31u") == 1 and o.count(b"\x1b[<u") == 1
      and o.index(b"\x1b[>31u") < o.index(b"\x1b[<u"), o[-200:])
o, keys = keyrun([])
check("one that does not answer is never sent the push, and still reads "
      "such keys if they come", b"\x1b[>31u" not in o and b"\x1b[<u" not in o
      and keys.startswith("[super-c][ctrl-c]"), (keys, o[-120:]))
# With report-all-keys (flag 8) and associated text (flag 16), which the
# console asks for since #516 (Blit 0.3.89 speaks both): a Super pressed and
# let go with nothing between is a key of its own, `super`; with a key or
# another modifier between it is that chord's, and its release says nothing.
# A key's text is what it types -- AltGr's backslash, Shift+1's `!` on this
# layout, a keypad digit -- and a chord carries none, so it is named as ever.
KEYS2 = [b"\x1b[57444;9u", b"\x1b[57444;1:3u",
         b"\x1b[57444;9u", b"\x1b[97;9u", b"\x1b[57444;1:3u",
         b"\x1b[57444;9u", b"\x1b[57441;10u", b"\x1b[57441;9:3u", b"\x1b[57444;1:3u",
         b"\x1b[223;1;92u", b"\x1b[49;2;33u", b"\x1b[97;1;97u", b"\x1b[97;1:3u",
         b"\x1b[57400;1;49u", b"\x1b[97;5u",
         b"\x1b[57444;137u", b"\x1b[57444;129:3u", b"\x1b[99;133u",
         b"\x1b[1572::99;5u", b"\x1b[1572;1;1572u",
         b"\x1b[57414;1u", b"\x1b[57417;5u", b"x"]
K2SCRIPT = ('console open\nconsole flush\no=\nfor i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14; do '
            'k := console key 3000; o+="[$k]"; done\nconsole close\necho "K $o"\n')
o, _ = run(K2SCRIPT, after=lambda t: [(t.collect(0.3), os.write(t.fd, k),
                                       t.collect(0.06)) for k in KEYS2],
           wait=3.0, caps=["kbd"])
m = re.search(rb"K (\S*)", o)
keys2 = m.group(1).decode() if m else ""
check("a Super tapped alone is a key of its own, and pressed with a key or "
      "another modifier it is that chord's", keys2.startswith("[super][super-a][\\]"),
      keys2)
check("a key's own text is what it types: AltGr's backslash, Shift+1's !, a "
      "letter, a keypad digit; a chord, with none, is named as ever",
      keys2.startswith("[super][super-a][\\][!][a][1][ctrl-a]"), keys2)
# Num lock (128) and caps lock (64) ride in the modifiers under flag 8:
# with num lock on a tap is still a tap and ctrl+c still ctrl-c.
check("num lock in the modifiers changes nothing: a Super tap, ctrl-c",
      "[super][ctrl-c][ctrl-c]" in keys2, keys2)
# On an Arabic layout Ctrl+C arrives as the layout's own letter (U+0624),
# and only the base key (flag 4) says it is the C key: a chord is named by
# its base key, and the letter typed alone is the letter.
check("a chord is named by its base key on any layout, and the key alone "
      "types its own letter", "[ctrl-c][\u0624]" in keys2, keys2)
# Keypad Enter and the keypad's arrows carry no text under report-all-keys,
# and were dropped with the private-use codes (0.99.504): they are the keys
# they stand for, modifiers and all.
check("keypad Enter is enter and a keypad arrow an arrow",
      keys2.endswith("[enter][ctrl-left][x]"), keys2)

# An escape in the protocol's own form is an escape at once: the 50 ms the
# decoder waits to tell a lone ESC from an alt chord is for the old form.
o, _ = run('console open\nconsole flush\na=${EPOCHREALTIME/./}\n'
           'k := console key 3000\nb=${EPOCHREALTIME/./}\nconsole close\n'
           'echo "E [$k] $(( (b - a) / 1000 ))"\n',
           after=lambda t: (t.collect(0.4), os.write(t.fd, b"\x1b[27u")), wait=2.0)
m = re.search(rb"E \[(\S*)\] (\d+)", o)
check("an escape sent as CSI 27 u is an escape without the alt wait",
      m and m.group(1) == b"escape", m and m.groups())

o, st = run('console open\nconsole flush\nconsole key 5000\n',
            after=lambda t: t.signal(signal.SIGINT), wait=1.5)
check("an interrupt still leaves the alternate screen", b"\x1b[?1049l" in o)
check("an interrupt still gives the cursor back", b"\x1b[?25h" in o)
check("and the signal is not swallowed",
      os.WIFSIGNALED(st) and os.WTERMSIG(st) == signal.SIGINT)


o, _ = run('console open\nconsole flush\nconsole link https://example.com\n'
           'console put 2 2 LINKED\nconsole link -\nconsole put 2 9 plain\n'
           'console flush\nn := console flush\necho "SECOND $n"\n'
           'console close\n')
check("a link is drawn as one, and closed where it ends",
      b"\x1b]8;;https://example.com\x07LINKED\x1b]8;;\x07" in o and
      b"\x1b]8;;https://example.com\x07LINKED plain" not in o)
check("and a flush with nothing new still sends nothing", b"SECOND 0" in o)

o, _ = run('console open\nconsole flush\nconsole bell\n'
           'console notify "done: all green"\nconsole close\n')
# The bell is a bare 0x07, which is also how an OSC string ends, so every
# OSC has to come out of the stream before a bare one means anything --
# both endings of one, since the display's own colour queries end with ST
# (Gitea #215) and a pattern that knew only BEL swallowed the bell itself
# along with everything between.
check("console bell rings, and console notify asks for a notification",
      b"\x07" in re.sub(rb"\x1b\][^\x07\x1b]*(\x07|\x1b\\\\)", b"", o) and
      b"\x1b]9;done: all green\x07" in o)


def bigger(t):
    t.resize(40, 100)


o, _ = run('console open\nconsole flush\nconsole key 3000\nconsole close\n'
           'if console resized; then s := console size; echo "R $s"; fi\n',
           after=bigger, wait=3)
check("a resize interrupts the wait and is reported", counts(o) == [40, 100])

# Writes take the size the last check found rather than asking the kernel
# for every cell, so a resize must still reach them: a write past the old
# edge, straight after the terminal grew, lands.
o, _ = run('console open\nconsole flush\nconsole key 3000\n'
           'console put 35 90 FARCELL\nconsole flush\nconsole close\n',
           after=bigger, wait=3)
check("a write after a resize reaches the new size", b"FARCELL" in o)

# Right-to-left text a script puts is drawn in display order, shaped, for a
# terminal that does no bidi of its own (#68); console bidi off leaves it as
# written, for one that does. Borders and plain text are never touched.
o, _ = run('console open\nconsole put 1 0 "abc سلام 123"\n'
           'console pane win 3 0 4 20\nconsole put -p win 0 0 "مرحبا (ok)"\n'
           'console bidi off\nconsole put 2 0 "x سلام"\n'
           'console bidi on\nconsole put 8 0 "┌─┐ été"\n'
           'console flush\nconsole close\n')
sc = Screen()
sc.feed(o.decode("utf-8", "replace"))
check("right-to-left text is drawn in display order, Arabic in its joined forms",
      sc.row(1).startswith("abc 123 ﻡﻼﺳ"), sc.row(1))
check("in a pane too, clipped before it is ordered, brackets mirrored back",
      sc.row(3).startswith("(ok) ﺎﺒﺣﺮﻣ"), sc.row(3))
check("console bidi off leaves it as written; borders and accents untouched",
      sc.row(2).startswith("x سلام") and
      sc.row(8).startswith("┌─┐ été"), (sc.row(2), sc.row(8)))

# A window is dragged by an outline the console composites over the screen
# at every flush and never writes into it: the cells under it keep what is
# really there, the cells it leaves differ from what is on the terminal and
# paint themselves back, and nothing is redrawn for it to move.
OL = 'console outline %s "#ffffff" ┌ ─ ┐ │ └ ┘\n'
FILL = ('console open\nconsole pen "#c0c0c8" "#203048"\n'
        'console fill 0 0 12 30 x\nconsole flush\n')


def olrun(cmd):
    o, _ = run(FILL + cmd + 'console close\n')
    sc = Screen()
    sc.feed(o.decode("utf-8", "replace"))
    return sc


sc = olrun(OL % "2 2 4 10" + 'console flush\n')
check("an outline draws its corners and edges, the inside left as it was",
      sc.row(2)[2:12] == "┌────────┐" and sc.row(3)[2] == "│" and
      sc.row(3)[11] == "│" and sc.row(5)[2:12] == "└────────┘" and
      sc.row(3)[3:11] == "xxxxxxxx", [sc.row(r)[:14] for r in range(1, 7)])
check("in the outline's colour, on the terminal's own background",
      "48;2" not in (sc.p[2][5] or "") and
      "38;2;255;255;255" in (sc.p[2][5] or ""), sc.p[2][5])
sc = olrun(OL % "2 2 4 10" + 'console flush\n' + OL % "6 6 4 10" +
           'console flush\n')
check("moved, the cells it left paint back what is under them",
      sc.row(2)[2:12] == "xxxxxxxxxx" and sc.row(6)[6:16] == "┌────────┐",
      [sc.row(r)[:18] for r in range(1, 10)])
# A step one column over changes the four corners' worth of cells on each
# edge, sixteen here: what it costs is those, against the forty cells of the
# rectangle's whole edge, and nothing for the eighty inside it.
o, _ = run(FILL + OL % "2 2 4 10" + 'a := console flush\n' + OL % "2 3 4 10" +
           'b := console flush\nc := console flush\nconsole close\n'
           'echo "R $a $b $c"\n')
n = counts(o)
check("and a step costs the edge it changed, not the rectangle",
      len(n) == 3 and 0 < n[1] < 600 and n[2] == 0, n)
sc = olrun(OL % "2 2 4 10" + 'console flush\nconsole outline off\n'
           'console flush\n')
check("off, everything it covered is back",
      all(sc.row(r)[:30] == "x" * 30 for r in range(12)),
      [sc.row(r)[:30] for r in range(1, 7)])
sc = olrun('console fill 8 0 1 20 漢\nconsole flush\n' + OL % "7 3 3 6" +
           'console flush\nconsole outline off\nconsole flush\n')
check("an outline across a wide glyph leaves it whole once it goes",
      sc.row(8)[:20] == "漢 " * 10, sc.row(8)[:22])

# A pane's own coordinates can start inside it (0.99.317): a window drawn
# with no border keeps the row and column its content has always begun at,
# and they land on its edge. Column 1 is the pane's first, a write at 0 loses
# only what falls left of it, the right edge still clips -- and a pane with
# no origin is exactly what it was, a write starting left of it refused.
PO = ('console open\nconsole pane w 2 5 4 10\n@O@'
      'console put -p w 1 1 "abc"\nconsole put -p w 2 0 "XYZ"\n'
      'console put -p w 3 9 "0123"\nconsole fill -p w 0 1 1 3 "#"\n'
      'console put -p w 1 -1 "neg"\nconsole flush\nconsole key 300\n'
      'console close\n')


def porun(o):
    out, _ = run(PO.replace("@O@", o), rows=10, cols=30)
    sc = Screen()
    sc.feed(out.decode("utf-8", "replace"))
    return sc


sc = porun("console pane origin w 0 1\n")
check("a pane's origin puts its column 1 on its first column",
      sc.row(3)[5:8] == "abc" and sc.row(2)[5:8] == "###",
      [sc.row(r)[:16] for r in range(2, 6)])
check("a write at column 0 keeps what falls inside, and the right edge clips",
      sc.row(4)[5:7] == "YZ" and sc.row(4)[4] == " " and
      sc.row(5)[13:15] == "01" and "2" not in sc.row(5),
      [sc.row(r)[:16] for r in range(2, 6)])
sc = porun("")
check("with no origin a pane draws as it always has, a write left of it refused",
      sc.row(3)[6:9] == "abc" and sc.row(4)[5:8] == "XYZ" and
      "neg" not in sc.text(), [sc.row(r)[:16] for r in range(2, 6)])

# A pane moved whole is sent as a rectangle copy, DECCRA, where the terminal
# applies one (Gitea #337): the cells it held are copied on the terminal and
# in both of the console's grids, so the frame that draws it again at its
# new place sends only what the copy did not already put there. Whether the
# terminal copies is what it said: feature 28 in its device attributes --
# unless it is one of hibr's own emulators, which names itself to XTVERSION
# and is believed only when it says deccra, since an old one inside hold
# passes on the real terminal's 28 and then ignores the copy itself.
# The window's cells each in a colour of their own, as a translucent one's
# are: what a diff of it costs, and what a copy saves.
MVWIN = ('win() { local r=0 c; while [ $r -lt 6 ]; do c=0; while [ $c -lt 20 ]; do '
         'console pen "#c0c0c8" "#$(printf %02x%02x40 $((r * 30)) $((c * 12)))"; '
         'console put -p w1 $r $c x; c=$((c + 1)); done; r=$((r + 1)); done; '
         'console pen "#ffffff" "#000000"; console put -p w1 1 1 "moved by a copy"; }\n')
MV = (MVWIN + 'console open\nconsole pen "#c0c0c8" "#203048"\n'
      'console fill 0 0 24 80 .\nconsole flush\nconsole key 400\n'
      'console pane w1 2 2 6 20\nwin\nconsole flush\n'
      '@PRE@console pane w1 10 40 6 20\nconsole behind on\n'
      'console pen "#c0c0c8" "#203048"\nconsole fill 0 0 24 80 .\n'
      'console behind off\nwin\n'
      'n := console flush\nc := console copy\nconsole close\necho "R $n $c"\n')


def mvrun(caps, pre=""):
    # Waits for the R line: under the sanitizers and a full gate's load the
    # script took past run()'s 2.5 s, and an empty answer read as the copy
    # refused ('', 0) for two checks (0.99.558's asan --quick).
    o, _ = run(MV.replace("@PRE@", pre), caps=caps, until=rb"R \d+ \w+")
    sc = Screen()
    sc.feed(o.decode("utf-8", "replace"))
    m = re.search(rb"R (\d+) (\w+)", o)
    return o, sc, (int(m.group(1)), m.group(2).decode()) if m else (0, "")


o, sc, (n, c) = mvrun(["deccra"])
o2, sc2, (n2, c2) = mvrun([])
check("a pane moved whole is a copy on a terminal that says it copies",
      o.count(b"$v") == 1 and c == "on" and sc.row(11)[41:56] == "moved by a copy",
      (c, o.count(b"$v"), sc.row(11)))
check("and the frame after it sends less than one with no copy",
      0 < n < n2 and o2.count(b"$v") == 0 and sc2.row(11)[41:56] == "moved by a copy",
      (n, n2))
check("where the old place was, what is behind it is painted back, and the "
      "copy's screen is the diff's, cell for cell",
      sc.row(3)[2:22] == "." * 20 and
      all(sc.g[r][q] == sc2.g[r][q] and sc.p[r][q] == sc2.p[r][q]
          for r, q in [(r, q) for r in range(2, 8) for q in range(2, 22)] +
          [(r, q) for r in range(10, 16) for q in range(40, 60)]),
      sc.row(3))
o, sc, (n, c) = mvrun(["deccra", "hterm"])
check("an old hibr emulator's relayed feature 28 is not believed",
      o.count(b"$v") == 0 and c == "off", (c, o.count(b"$v")))
o, sc, (n, c) = mvrun(["hcopy"])
check("and one that says it copies is, whatever the real terminal said",
      o.count(b"$v") == 1 and c == "on", (c, o.count(b"$v")))
o, sc, (n, c) = mvrun(["deccra"], pre="console copy off\n")
check("console copy off sends none",
      o.count(b"$v") == 0 and c == "off" and sc.row(11)[41:56] == "moved by a copy",
      (c, o.count(b"$v")))

# A shadow is cast on every frame, so it has to be idempotent: darkening is
# multiplicative, and `console darken -s` leaves a cell it has already
# shadowed alone. Three releases tried instead to work out which frame was
# allowed to cast one, and got it wrong three times -- shadows pulsing under
# the bar and the menus, the Control Strip blinking, a note's shadow
# flickering while a window moved. Cast once against cast three times must
# be the same bytes; plain darken, three times, must not be.
# In RGB, which is what a theme's colours are: darkening a palette colour
# lands on another palette entry and is idempotent by accident, so a test in
# white-on-blue would have shown nothing wrong with the old behaviour at all.
def shade(cmd):
    o, _ = run('console open\nconsole pen "#c0c0c8" "#203048"\n'
               'console fill 0 0 3 8 " "\n' + cmd +
               'console flush\nconsole close\n')
    sc = Screen()
    sc.feed(o.decode("utf-8", "replace"))
    return sc.p[1][2]


one = shade('console darken -s 1 1 1 4 55\n')
three = shade('console darken -s 1 1 1 4 55\n' * 3)
plain = shade('console darken 1 1 1 4 55\n' * 3)
check("a shadow cast three times is the shadow cast once", one == three,
      (one, three))
check("and without -s it is not, which is what makes that worth saying",
      one != plain and plain != "", (one, plain))
check("a cell written again loses the mark, so its shadow is cast afresh",
      shade('console darken -s 1 1 1 4 55\nconsole pen "#c0c0c8" "#203048"\n'
            'console fill 0 0 3 8 " "\nconsole darken -s 1 1 1 4 55\n')
      == one, one)

# And a palette background darkens like an RGB one (Gitea #417): it is
# resolved to the terminal's own colour for that index and then scaled. Left
# as an index it came through a shadow or a translucent window at full
# strength -- htop's green inside mtr's window. Index 2 is green: this
# terminal reports no palette, so it is the console's standard one, #008000.
def palshade(bg):
    o, _ = run('console open\nconsole pen "#c0c0c8" %s\n'
               'console fill 0 0 3 8 " "\nconsole darken 1 1 1 4 55\n'
               'console flush\nconsole close\n' % bg)
    sc = Screen()
    sc.feed(o.decode("utf-8", "replace"))
    return sc.p[1][2]


pal, rgb = palshade("2"), palshade('"#008000"')
check("a palette background is darkened as its own colour is, not left at full strength",
      pal == rgb and "48;5;2" not in pal, (pal, rgb))

# A named layer drawn again on a later frame with nothing under it drawn in
# between still shows what was under it (0.99.423): a see-through window over
# one its app left alone that frame showed the wallpaper instead, and blinked.
# `forget` drops that, for where a window moved from or to.
LAYA = ('console layer wA\nconsole pen "#c0c0c8" "#406080"\nconsole fill 0 0 3 10 " "\n')
LAYB = ('console layer wB\nconsole translucent 50 "#101010" "#101010"\n'
        'console pen "#c0c0c8" "#101010"\nconsole fill 1 2 1 4 " "\n'
        'console translucent off\nconsole flush\n')


def laybg(frames):
    o, _ = run('console open\n' + frames + 'console close\n')
    sc = Screen()
    sc.feed(o.decode("utf-8", "replace"))
    return sc.style(1, 3)["bg"]


# The first frame primes it: what is beneath is kept from the first
# translucent write on, as the desktop's first frame does.
PRIME = LAYA + LAYB
under = laybg(PRIME + LAYA + LAYB)
check("a translucent layer over another shows it, as a tint of its own colour",
      under == "#283848", under)
again = laybg(PRIME + LAYA + LAYB + LAYB)
check("and still does on a frame only it is drawn again", again == under, (again, under))
moved = laybg(PRIME + LAYA + LAYB + "console layer forget 0 0 3 10\n" + LAYB)
check("and not once that place is forgotten, where its own colour stands",
      moved == "#101010", moved)

# A pane marked `top` is above everything: its cells are written only by
# drawing through it, whatever else is drawn over it and in whatever order.
# That is the desktop's menu bar, which a window dragged over it, a window's
# shadow, a menu or an overlay drew over before -- a window filling the
# display above the primary cast its shadow on the bar. Text written at
# absolute coordinates, through another pane, a fill and a shadow all go
# under it; the bar's own drawing still lands; and `console hit` answers the
# top pane even with a window raised over it.
def top(cmd, row=0):
    o, _ = run('console open\nconsole pane bar 0 2 1 10\n'
               'console pane top bar\nconsole pane w1 0 0 3 20\n'
               'console pane raise w1\n' + cmd +
               'h := console hit 0 4\nconsole put 2 0 "hit=$h"\n'
               'console flush\nconsole close\n')
    sc = Screen()
    sc.feed(o.decode("utf-8", "replace"))
    return sc


sc = top('console put -p bar 0 0 BARBARBAR!\n'
         'console put 0 0 xxxxxxxxxxxxxxxx\n'
         'console put -p w1 0 0 wwwwwwwwwwwwwwww\n'
         'console fill 0 0 1 16 "#"\n')
check("nothing written over a top pane covers it: absolute, another pane, "
      "a fill", sc.row(0).startswith("##BARBARBAR!####"), sc.row(0))
check("and a top pane answers a hit even with a window raised over it",
      sc.row(2).startswith("hit=bar"), sc.row(2))
sc = top('console pen "#c0c0c8" "#203048"\nconsole fill 0 0 2 16 " "\n'
         'console put -p bar 0 0 "          "\n'
         'console darken -s 0 0 1 16 55\nconsole darken 0 0 1 16 55\n')
check("a shadow cast over it darkens the cells beside it and not its own",
      sc.p[0][2] == sc.p[1][2] and sc.p[0][0] != sc.p[1][0],
      (sc.p[0][0], sc.p[0][2], sc.p[1][0]))
sc = top('console put -p bar 0 0 BARBARBAR!\nconsole pane top bar off\n'
         'console put 0 0 xxxxxxxxxxxxxxxx\n')
check("and `pane top name off` gives its cells back",
      sc.row(0).startswith("xxxxxxxxxxxx"), sc.row(0))

# Synchronized output (Gitea #338): a frame that sends anything is one
# update, opened before its first byte and closed after the cursor, so a
# terminal that knows mode 2026 presents it whole however the bytes are
# split on the way; a flush with nothing to send still sends nothing.
o, _ = run('console open\na := console flush\nconsole put 2 4 "SYNCED"\n'
           'console cursor 7 9\n'
           'b := console flush\nc := console flush\nconsole close\n'
           'echo "R $a $b $c"\n')
n = counts(o)
fr = re.findall(rb"\x1b\[\?2026h(.*?)\x1b\[\?2026l", o, re.S)
check("each frame that draws is opened and closed with the pair",
      len(fr) == 2 and o.count(b"\x1b[?2026h") == 2
      and o.count(b"\x1b[?2026l") == 2 and b"SYNCED" in fr[1],
      (len(fr), o.count(b"\x1b[?2026h")))
check("with the cursor placed inside it, last",
      len(fr) == 2 and re.search(rb"\x1b\[8;10H\x1b\[\?25h$", fr[1]) is not None,
      fr[1][-12:] if len(fr) == 2 else fr)
check("and an empty flush costs nothing, the pair included",
      len(n) == 3 and n[2] == 0 and n[1] == len(fr[1]) + SYNC if len(fr) == 2
      else False, n)

# A program's own pair still freezes a window's emulator: what is drawn
# while its frame is open is the frame before it, so a flush then has
# nothing new to send, and the frame lands when the program closes it.
o, _ = run('mod load %s\nmod load %s\n' % (tree("build/mods/pty.so"),
                                            tree("build/mods/term.so"))
           + 'console open\nt := term new -r 3 -c 12\n'
           'term feed "$t" "before"\nterm draw "$t" 1 1 3 12\nconsole flush\n'
           "term feed \"$t\" $'\\e[?2026h\\e[1;1Hduring'\n"
           'term draw "$t" 1 1 3 12\na := console flush\n'
           "term feed \"$t\" $'\\e[?2026l'\n"
           'term draw "$t" 1 1 3 12\nb := console flush\n'
           'console close\necho "R $a $b"\n')
n = counts(o)
check("a window's emulator still shows the frame before a program's open one",
      len(n) == 2 and n[0] == 0 and n[1] > 0 and b"during" in drawn(o), n)

# Half Block shadows (Gitea #340): -t and -b darken one half of each cell
# as a half block, the half it falls on dimmed and the other shown as it
# was. A plain cell shows its background in both halves; a cell that is
# already a half block -- a wallpaper drawn in them -- has a colour of its
# own in each, and only the shadowed one changes. Idempotent under -s.
o, _ = run('console open\nconsole pen "#c0c0c0" "#806040"\nconsole fill 0 0 5 10 " "\n'
           'console put 4 0 "ab"\nconsole put 1 2 "x"\nconsole put 2 1 "x"\n'
           'console pen "#ff0000" "#0000ff"\nconsole put 3 0 "▀"\n'
           'console darken -s -t 1 0 1 2 50\nconsole darken -s -t 1 0 1 2 50\n'
           'console darken -s -t 1 0 1 2 50\nconsole darken -s -b 2 0 1 1 50\n'
           'console darken -s -t 3 0 1 1 50\nconsole darken -s -t 4 0 1 2 50\n'
           'console flush\nconsole close\n')
sc = Screen()
sc.feed(o.decode("utf-8", "replace"))
DIMBG = "38;2;64;48;32;48;2;128;96;64"
check("-t makes an upper half block, its top the background dimmed",
      sc.row(1)[:3] == "▀▀x" and sc.p[1][0].endswith(DIMBG), (sc.row(1), sc.p[1][0]))
check("cast three times it is the same as once",
      sc.p[1][1] == sc.p[1][0], (sc.p[1][0], sc.p[1][1]))
check("-b makes a lower half block the same way",
      sc.row(2)[:2] == "▄x" and sc.p[2][0].endswith(DIMBG), (sc.row(2), sc.p[2][0]))
check("over a half block, only the half the shadow falls on changes",
      sc.row(3)[0] == "▀" and sc.p[3][0].endswith("38;2;128;0;0;48;2;0;0;255"), sc.p[3][0])
check("and text under it keeps its glyphs, dimmed whole, as a shadow always was",
      sc.row(4)[:2] == "ab" and "48;2;64;48;32" in sc.p[4][0], (sc.row(4), sc.p[4][0]))

# A picture placed through a pane belongs to that pane's drawing (Gitea
# #346): on a frame the pane was drawn, one of its pictures not placed
# again has gone, and a dropped pane takes its pictures with it. The cell
# hash could not say so when the window's own blank face landed back where
# a cover had been -- a reflow, or a move of less than the window's width
# -- and kitty keeps a picture until it is told: the owner's Files left
# covers behind as debris.
def panepic(second, third=""):
    pic = tree("tests/img-wide.png")
    path = "/tmp/hibr-console-pic-%d.hibr" % os.getpid()
    open(path, "w").write(
        "mod load %s\nmod load %s\nconsole open\n"
        "console pen '#c0c0c0' '#203048'\nconsole fill 0 0 24 80 .\n"
        "console pane w1 2 2 12 40\nconsole pen '#000000' '#e0e0e0'\n"
        "console fill -p w1 0 0 12 40 ' '\n"
        "img draw %s 2 2 4 8 -m pixels -p w1\nconsole flush\nconsole key 200\n"
        "%s\nconsole flush\nconsole key 200\n%s\nconsole flush\n"
        "console key 200\nconsole close\n"
        % (MOD, tree("build/mods/img.so"), pic, second.replace("@P", pic),
           third.replace("@P", pic)))
    t = Term(path, rows=24, cols=80, settle=0.5, cellw=8, cellh=16,
             env={"HIBR_GFX": "kitty"})
    t.collect(1.5)
    t.close()
    os.unlink(path)
    sc = Screen()
    sc.feed(t.raw.decode("utf-8", "replace"))
    return (len([a for a in sc.apc if "a=T" in a]),
            len([a for a in sc.apc if "a=d,d=I" in a]))
REDRAW = "console fill -p w1 0 0 12 40 ' '\nimg draw @P 2 %d 4 8 -m pixels -p w1"
n = panepic(REDRAW % 20)
check("a pane's picture drawn somewhere else in it is deleted where it was",
      n == (2, 1), n)
n = panepic("", "")
check("a pane not drawn keeps its picture, sent once", n == (1, 0), n)
n = panepic(REDRAW % 2, REDRAW % 2)
check("a pane drawn with its picture in place keeps it, not sent again",
      n == (1, 0), n)
n = panepic("console pane drop w1\nconsole put 0 0 x")
check("and a pane that has gone takes its picture with it", n == (1, 1), n)



# SGR-Pixels, 1016 (Gitea #370). A program asks with `console pixels on`;
# the console asks the terminal whether it reports pixels and turns them on
# only when it says yes and a cell's size is known. A report then carries its
# cell, worked out from the pixel, and the pixel after it; where pixels were
# asked for and cannot be had, `-` stands in its place, so what a program
# reads has one shape either way.
PIX = """console open
console pixels on
console mouse click
i=0
while [ $i -lt 60 ]; do
	k := console key 100
	case $k in
	mouse*)
		p := console pixels
		printf '%s|%s\\n' "$k" "$p" > @OUT@
		break
		;;
	esac
	i=$((i + 1))
done
console close
"""


def pixrun(report_bytes, cellw, cellh, caps):
    """One pass: the mouse report the terminal sends, and what was read."""
    out = "/tmp/hibr-console-pix-%d.out" % os.getpid()
    path = "/tmp/hibr-console-pix-%d.hibr" % os.getpid()
    if os.path.exists(out):
        os.unlink(out)
    open(path, "w").write("mod load %s\n%s" % (MOD, PIX.replace("@OUT@", out)))
    t = Term(path, cellw=cellw, cellh=cellh, caps=caps, settle=0.4)
    t.collect(1.0)
    os.write(t.fd, report_bytes)
    t.collect(1.5)
    t.close()
    os.unlink(path)
    got = open(out).read().strip() if os.path.exists(out) else ""
    if os.path.exists(out):
        os.unlink(out)
    return got, t.raw


got, raw = pixrun(b"\x1b[<0;37;41M", 8, 16, ["mpix"])
check("a terminal that reports pixels is asked to (1016 after 1006)",
      b"\x1b[?1016h" in raw and
      raw.rfind(b"\x1b[?1006h") < raw.rfind(b"\x1b[?1016h"))
check("a pixel report reads as its cell and then the pixel: " + got,
      got == "mouse press left 2 4 36,40|on")
got, raw = pixrun(b"\x1b[<0;5;3M", 8, 16, [])
check("a terminal that does not say so is never asked for pixels",
      b"\x1b[?1016h" not in raw)
check("and its report reads as a cell with - for the pixel: " + got,
      got == "mouse press left 2 4 -|cells")
got, raw = pixrun(b"\x1b[<0;5;3M", 0, 0, ["mpix"])
check("with no cell size pixels are not asked for either: " + got,
      b"\x1b[?1016h" not in raw and got == "mouse press left 2 4 -|cells")
check("the mode request's answer is never read as a key", "1016" not in got)

# The pointer (Gitea #373). The display asks OSC 22 `?none` with the rest;
# a terminal that can hide its pointer says 1, one that knows shapes and
# cannot says 0, one that does not know OSC 22 says nothing. `console
# pointer hide` asks for `none`, and closing gives the pointer back -- only
# when a shape was set, so a session that never asks changes nothing.
PTR = """console open
console flush
i=0
while [ $i -lt 8 ]; do console key 100 > /dev/null; i=$((i + 1)); done
c := console pointer can
echo "can $c" > @OUT@
console pointer hide
h := console pointer
echo "now $h" >> @OUT@
console key 200 > /dev/null
console close
"""


def ptrrun(caps):
    """One pass: what the display learned, what it set, and the bytes sent."""
    out = sx.scratch("console-ptr.out")
    path = sx.scratch("console-ptr.hibr")
    if os.path.exists(out):
        os.unlink(out)
    open(path, "w").write("mod load %s\n%s" % (MOD, PTR.replace("@OUT@", out)))
    t = Term(path, caps=caps, settle=0.4)
    t.collect(2.5)
    t.close()
    os.unlink(path)
    got = open(out).read() if os.path.exists(out) else ""
    if os.path.exists(out):
        os.unlink(out)
    return got, t.screen().ptr, t.screen().text()


got, ptr, txt = ptrrun(["ptr"])
check("a terminal that can hide its pointer says so: " + got,
      "can yes" in got and "now none" in got)
check("hide sends none, and closing gives the pointer back: %r" % ptr,
      ptr == ["none", ""])
check("the query's answer is never typed in as text", "22;" not in txt)
got, ptr, txt = ptrrun(["ptrno"])
check("one that cannot says no: " + got, "can no" in got)
got, ptr, txt = ptrrun([])
check("one that does not know OSC 22 is unknown: " + got, "can unknown" in got)

# Colours stepped down, and a run repeated (Gitea #353). A terminal that
# says it has 256 colours and no 24-bit is sent the nearest of the 256, one
# that has 16 the nearest of the standard sixteen as the classic codes, and
# one that repeats a character is sent a run of one glyph as a count -- each
# drawn exactly where it was, the run as long as it was.
DEP = ("console open\nconsole flush\n"
       "i=0\nwhile [ $i -lt 6 ]; do console key 100 > /dev/null; i=$((i + 1)); done\n"
       "console pen '#ff0000' '#102030'\nconsole put 3 2 'HUE'\n"
       "console pen '#d0d0d0' default\nconsole put 5 2 '────────────────'\n"
       "console flush\nconsole key 300 > /dev/null\nconsole close\n")


def deprun(caps):
    path = sx.scratch("console-dep.hibr")
    open(path, "w").write("mod load %s\n%s" % (MOD, DEP))
    t = Term(path, caps=caps, settle=0.4, env={"COLORTERM": None,
                                                "TERM": "xterm"})
    t.collect(2.0)
    t.close()
    os.unlink(path)
    return t.raw, t.screen()


raw, sc = deprun(["colors=256"])
check("a terminal with 256 colours and no 24-bit is sent the nearest of them",
      b"38;5;196" in raw and b"48;5;" in raw and b"38;2;255;0;0" not in raw,
      raw[-300:])
raw, sc = deprun(["colors=16"])
check("one with 16 is sent the classic codes",
      re.search(rb"\x1b\[(?:[0-9;]*;)?91[;m]", raw) is not None and
      b"38;5;" not in raw and b"38;2;" not in raw, raw[-300:])
raw, sc = deprun(["rgb", "rep"])
check("one that repeats a character is sent a run as a count",
      re.search(rb"\x1b\[1[0-5]b", raw) is not None, raw[-300:])
check("and the run is drawn whole, where it was",
      sc.row(5) == "  " + "─" * 16 and sc.row(3) == "  HUE", (sc.row(3), sc.row(5)))

# Faces (Blit ADR 0243, Gitea #660). A terminal that says Fnt and lists its
# faces has a cell drawn in one of them bound to a slot with FNT and selected
# with SGR 1x; `console pen` puts the face back to the primary, a face the
# terminal did not list is drawn in its primary, and an idle flush after it
# sends nothing. A terminal that did not say Fnt is sent no FNT and no SGR
# 1x at all.
FACE = ("console open\nconsole flush\n"
        "i=0\nwhile [ $i -lt 6 ]; do console key 100 > /dev/null; i=$((i + 1)); done\n"
        "fl := console faces\nf0 := console face\n"
        "console pen '#ff0000' default\nconsole face 2\nf1 := console face\n"
        "console put 3 2 'ABC'\n"
        "console pen '#ff0000' default\nconsole put 4 2 'DEF'\n"
        "console face 40\nconsole put 5 2 'GHI'\n"
        "console face 1\nconsole put 6 2 'JK'\nconsole face 2\nconsole put 6 4 'LM'\n"
        "for n in 1 2 3 4 5 6 7 8 9 10 11; do console pen; console face $n; "
        "console put 8 $((n * 2)) X; done\n"
        "console pen '#ff0000' default\nconsole face 3\nconsole put 9 2 R\n"
        "console pen '#0000ff' default\nconsole face 3\nconsole put 9 3 B\n"
        "console flush\nn := console flush\n"
        "printf '%s|%s|%s|%s\\n' \"${fl//$'\\n'/;}\" \"$f0\" \"$f1\" \"$n\" > OUT\n"
        "console close\n")


def facerun(caps):
    path = sx.scratch("console-face.hibr")
    out = path + ".out"
    open(path, "w").write("mod load %s\n%s" % (MOD, FACE.replace("OUT", out)))
    t = Term(path, caps=caps, settle=0.4)
    t.collect(2.0)
    t.close()
    os.unlink(path)
    got = open(out).read().strip() if os.path.exists(out) else ""
    if os.path.exists(out):
        os.unlink(out)
    return got, t.raw, t.screen()


FNTS = ",".join("%d:%s" % (n, nm) for n, nm in enumerate(
    ["hack", "ibm-3270", "terminus", "unifont", "spleen", "cozette", "tamzen",
     "gohu", "fixed-6x13", "dina", "creep"], 1))
got, raw, sc = facerun(["rgb", "fnt=" + FNTS])
check("a terminal's faces are listed as it said them, a list longer than any "
      "other answer: " + got,
      got.split("|")[0] == FNTS.replace(":", " ").replace(",", ";") and
      len(FNTS) * 2 > 64)
check("the pen's face is the primary until set, then the one set: " + got,
      got.split("|")[1:3] == ["0", "2"])
check("a cell drawn in a face is bound with FNT and selected: %r" % sc.fnt,
      (2 in [n for _, n in sc.fnt]) and sc.f[3][2:5] == [2, 2, 2] and
      sc.row(3) == "  ABC", (sc.f[3][:6], raw[-400:]))
check("the pen puts the face back, and one not listed is the primary",
      sc.f[4][2:5] == [0, 0, 0] and sc.f[5][2:5] == [0, 0, 0] and
      sc.row(5) == "  GHI" and (40 not in [n for _, n in sc.fnt]),
      (sc.f[4][:6], sc.f[5][:6]))
check("two faces side by side each take their own slot",
      sc.f[6][2:6] == [1, 1, 2, 2] and sc.row(6) == "  JKLM", sc.f[6][:7])
check("eleven faces in one frame each keep their own, nine slots rebound",
      [sc.f[8][n * 2] for n in range(1, 12)] == list(range(1, 12)) and
      len(sc.fnt) >= 11, (sc.f[8][:24], sc.fnt))
check("two colours in one face keep the face between them",
      sc.f[9][2:4] == [3, 3] and sc.row(9) == "  RB", (sc.f[9][:5], raw[-200:]))
check("and a flush with nothing new sends nothing: " + got,
      got.split("|")[3:] == ["0"])
got, raw, sc = facerun(["rgb"])
check("a terminal that did not say Fnt lists no faces: " + got,
      got.split("|")[0] == "")
check("and is sent no FNT and no SGR 1x, the text drawn as ever",
      not re.search(rb"\x1b\[\d;\d+ D", raw) and
      not re.search(rb"\x1b\[1[0-9]m", raw) and
      sc.row(3) == "  ABC" and not sc.fnt, raw[-300:])

# A child forked while the console is open inherits the terminal's
# descriptor, and must not read from it: `console key` there waits on what it
# watches and the time, and the key typed meanwhile is the parent's. Before
# 0.99.553 the child read it -- whatever forked from a desktop could take
# the person's keys from it.
FK = "/tmp/hibr-console-fork-%d" % os.getpid()
FKS = (FK + ".r", FK + ".go", FK + ".c", FK + ".p")
for x in FKS:
    if os.path.exists(x):
        os.unlink(x)


# The child waits in a loop, since any signal ends a wait early.
def fkread(sfx):
    return open(FK + sfx).read().split() if os.path.exists(FK + sfx) else []


def fkkey(t):
    """The key is typed once the child is waiting and the parent is about
    to: a fixed pause before it was a bet on how soon the script got there,
    and under a gate's load it lost -- the child's wait had ended, its exit
    ended the parent's (a child exiting interrupts a wait), and the parent
    read nothing. Then both are waited for, not the clock -- each for
    as long as the sanitizer build may take, since nothing here is spent
    unless something has gone wrong."""
    slow = 4 if os.environ.get("ASAN_OPTIONS") else 1
    deadline = time.time() + 10 * slow
    while time.time() < deadline and not os.path.exists(FK + ".go"):
        t.collect(0.05)
    t.send(b"x", settle=0.1, collect=0.1)
    deadline = time.time() + 10 * slow
    while time.time() < deadline and not (fkread(".c") and fkread(".p")):
        t.collect(0.05)


run(r"""console open
( echo "$EPOCHREALTIME" > %s.r; e=$((${EPOCHREALTIME/./} + 3000000)) s=1; while [ $s = 1 ] && [ ${EPOCHREALTIME/./} -lt $e ]; do console key 500; s=$?; done; echo "child $s $EPOCHREALTIME" > %s.c ) &
n=0
while [ ! -s %s.r ] && [ $n -lt 500 ]; do sleep 0.01; n=$((n + 1)); done
: > %s.go
k=
n=0
while [ -z "$k" ] && [ $n -lt 40 ]; do k := console key 200; n=$((n + 1)); done
echo "parent [$k] $EPOCHREALTIME" > %s.p
wait
console close
""" % (FK, FK, FK, FK, FK), after=fkkey, wait=0.2)
child, parent, began = fkread(".c"), fkread(".p"), fkread(".r")
check("a child forked while the console is open takes no key from the terminal",
      child[:2] == ["child", "1"], child)
check("and the key typed meanwhile is the parent's",
      parent[:2] == ["parent", "[x]"] and began and child[2:] and
      float(began[0]) < float(parent[2]) < float(child[2]), (began, parent, child))
for x in FKS:
    if os.path.exists(x):
        os.unlink(x)

# A terminal that changes its size while text is on its way to it and it is slow
# to read: each change cut the write under way short, "Interrupted system
# call", and what it held was gone.
path = "/tmp/hibr-console-%d.hibr" % os.getpid()
open(path, "w").write("""mod load %s
console open
i=0
while [ $i -lt 4000 ]; do i=$((i + 1)); printf '<%%06d %%080d>' "$i" 0; done
console close
printf 'all %%s written\n' "$i"
""" % MOD)
t = Term(path, rows=24, cols=80, settle=0)
deadline = time.time() + 20
while b"<000001 " not in t.raw and time.time() < deadline:
    t.collect(0.01)
for _ in range(40):
    os.kill(t.pid, signal.SIGWINCH)
    time.sleep(0.01)
deadline = time.time() + 30
while b"all 4000 written" not in t.raw and time.time() < deadline:
    t.collect(0.05)
got = re.findall(rb"<(\d{6}) 0{80}>", t.raw)
check("a change of size while the terminal is slow to read loses no text",
      [int(x) for x in got] == list(range(1, 4001)) and b"write error" not in t.raw,
      (len(got), t.raw.count(b"write error")))
t.close()
os.unlink(path)

report(len(WANT) + len(MWANT) + 150)
