#!/usr/bin/env python3
"""The pictures hibr.dev shows of HUI, each from the running program.

    python3 tools/siteshots.py --out DIR [NAME ...]

As tools/docshots.py makes the documentation's: a real session on a real pty, its
screen drawn as a terminal draws it, nothing by hand and nothing scaled after. A
name ending in -pixels is a terminal that shows pictures, -cells the same session
on one that does not: nothing else differs between the two. The home in them is
nobody's, and so is the prompt; the wallpaper is tools/inkpic.py's.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import docshots  # noqa: E402

PX = "12x24"
INK = os.path.join("/tmp", "visitor", "Pictures")

# What the script in the Terminal is asked about: six lines of the kind that bites.
DEPLOY = """#!/bin/bash
cd /srv/build
for f in $(ls *.tar)
do
  tar xf $f && rm $f
done
"""

# A colour scheme as Appearance puts it on: each of its names, before the first frame.
SCHEME = ('declare -A sc\njson parse sc < "%(desk)s/colours/%(scheme)s.json"\n'
          'for k in "${!sc[@]}"; do case $k in title | about | version | shadow) ;; '
          '*) str upper "$k" > /dev/null; declare -g "DT_$RET=${sc[$k]}" ;; esac; done\n'
          'DT_SHADOW_PCT=${sc["shadow"]}\n')

# Files and Terminal over the ink.
PAIR = (docshots.BARE + SCHEME +
        'DT_DISKS=0\nDT_WALLIMG=%(ink)s/ink-%(when)s.png\nDT_WALLMODE=fill\n'
        'dt_new "Files" 18 56 5 4 files /tmp/visitor\n'
        'DT_OPENCMD=(/usr/bin/env -C /tmp/visitor "PS1=~ $ " %(hibr)s)\n'
        'dt_new "Terminal" 25 80 12 63 term\n')
TYPED = ["hibr --explain deploy.sh", "enter",
         "json parse c <<< '{\"name\":\"hibr\",\"ports\":[80,443]}'", "enter",
         "echo \"${c[name]} listens on ${c[ports][1]}\"", "enter",
         "fn area(int w, int h) { ret $((w * h)); }", "enter",
         "a := area 6 7; echo \"the answer is $a\"", "enter", "area six 7", "enter"]


def keys(ks):
    out = []
    for k in ks:
        out += ["--keys", k]
    return out


SHOTS = {}
for scheme, when in (("midnight", "night"), ("paper", "day")):
    for kind in ("pixels", "cells"):
        SHOTS["hybrid-%s-%s" % (scheme, kind)] = (
            PAIR % {"ink": INK, "when": when, "scheme": scheme, "desk": os.path.join(ROOT, "programs", "desktop"),
                    "hibr": os.path.join(ROOT, "build", "hibr"),
                    "apps": "%(apps)s", "sys": "%(sys)s", "cp": "%(cp)s", "cs": "%(cs)s"},
            ["--modules", "console,pty,term,img", "--rows", "48", "--cols", "160",
             "--until", "~ $", "--then", "got 'six'", "--env", "FB_DEFAULTVIEW=details"] + (["--cell", PX] if kind == "pixels" else []) + keys(TYPED))

# The same session again on the four kinds of terminal there are: what each says of
# itself is all that differs. ascii is the set a person picks on the Linux console,
# whose font has little else; nothing else is set by hand.
LEVELS = {
    "console": ["--vga", "--env", "TERM=linux", "--env", "COLORTERM=", "--env", "DT_GLYPHSET=ascii"],
    "256": ["--env", "TERM=xterm-256color", "--env", "COLORTERM="],
    "sixel": ["--cell", PX, "--gfx", "sixel"],
    "kitty": ["--cell", PX],
}
for level, flags in LEVELS.items():
    session, base = SHOTS["hybrid-midnight-cells"]
    SHOTS["level-" + level] = (session, base + flags)


# "The Catalogue with Mail chosen": the real one, served on this machine.
for scheme, when in (("midnight", "night"), ("paper", "day")):
    SHOTS["catalogue-mail-%s" % scheme] = (
        (docshots.BARE + SCHEME + 'DT_DISKS=0\nDT_WALLIMG=%(ink)s/ink-%(when)s.png\nDT_WALLMODE=fill\n'
         'dt_new "Catalogue" 32 112 7 20 catalogue\n')
        % {"ink": INK, "when": when, "scheme": scheme, "desk": os.path.join(ROOT, "programs", "desktop"),
           "apps": "%(apps)s", "sys": "%(sys)s", "cp": "%(cp)s", "cs": "%(cs)s"},
        ["--modules", "console,pty,term,img", "--rows", "48", "--cols", "160", "--cell", PX,
         "--env", "DT_DISKS=0", "--until", "in the catalogue"] + keys(["/", "mail", "enter"]))
    # For a phone, 800 pixels across: one window, the type larger.
    SHOTS["phone-%s" % scheme] = (
        (docshots.BARE + SCHEME + 'DT_DISKS=0\nDT_ICONS=0\nDT_WALLIMG=%(ink)s/ink-%(when)s-tall.png\nDT_WALLMODE=fill\n'
         'DT_OPENCMD=(/usr/bin/env -C /tmp/visitor "PS1=~ $ " %(hibr)s)\n'
         'dt_new "Terminal" 17 46 9 2 term\n')
        % {"ink": INK, "when": when, "scheme": scheme, "desk": os.path.join(ROOT, "programs", "desktop"),
           "hibr": os.path.join(ROOT, "build", "hibr"),
           "apps": "%(apps)s", "sys": "%(sys)s", "cp": "%(cp)s", "cs": "%(cs)s"},
        ["--modules", "console,pty,term,img", "--rows", "34", "--cols", "50", "--cell", "16x32",
         "--px", "16x32", "--until", "~ $"] +
        keys(["fn area(int w, int h) { ret $((w*h)); }", "enter", "a := area 6 7", "enter", "echo $a", "enter",
              "area six 7", "enter", "json parse c <<< '{\"ports\":[80,443]}'", "enter",
              "echo ${c[ports][1]}", "enter"]))


def held(out, scheme, when):
    """A held session in three pictures, by the real commands typed at a real
    prompt: two windows open; the shell again after ctrl-\\, HUI still running;
    and the same windows in a new terminal after `desktop -r`."""
    import json
    import tempfile
    from screenshot import ColourScreen, Term
    import screenshot
    screenshot.CELL_W, screenshot.CELL_H = (int(v) for v in PX.split("x"))
    d = tempfile.mkdtemp(prefix="hibr-siteheld-")
    desk = os.path.join(ROOT, "programs", "desktop")
    c = json.load(open(os.path.join(desk, "colours", scheme + ".json")))
    keep = {"DT_" + k.upper(): v for k, v in c.items() if k not in ("title", "about", "version", "shadow")}
    keep.update(DT_SHADOW_PCT=str(c["shadow"]), DT_WALLIMG="%s/ink-%s.png" % (INK, when), DT_WALLMODE="fill",
                DT_DISKS="0", DT_FIRSTRUN="0")
    os.makedirs(os.path.join(d, "config", "hibr"))
    json.dump({"settings": {k: str(v) for k, v in keep.items()}},
              open(os.path.join(d, "config", "hibr", "desktop.json"), "w"))
    os.makedirs(os.path.join(d, "bin"))
    hibr = os.path.join(ROOT, "build", "hibr")
    for n, body in (("desktop", '#!/bin/sh\nexec "%s" "%s" "$@"\n' % (hibr, os.path.join(d, "desktop", "session.hibr"))),
                    ("hibr", '#!/bin/sh\nexec "%s" "$@"\n' % hibr)):
        open(os.path.join(d, "bin", n), "w").write(body)
        os.chmod(os.path.join(d, "bin", n), 0o755)
    # The desktop whole, with the applications the package ships and no others.
    whole = os.path.join(d, "desktop")
    shutil.copytree(desk, whole)
    for part in os.listdir(docshots.STAGE):
        if os.path.isdir(os.path.join(docshots.STAGE, part)):
            shutil.rmtree(os.path.join(whole, part), ignore_errors=True)
            shutil.copytree(os.path.join(docshots.STAGE, part), os.path.join(whole, part))
    env = {"HOME": docshots.TOUR["home"], "TMPDIR": d, "XDG_RUNTIME_DIR": d, "XDG_CONFIG_HOME": d + "/config",
           "XDG_STATE_HOME": d + "/state", "XDG_DATA_HOME": d + "/data", "XDG_CACHE_HOME": d + "/cache",
           "PATH": d + "/bin:" + os.environ["PATH"], "PS1": "~ $ ", "FB_DEFAULTVIEW": "details", "HIBR_GFX": "kitty",
           "HIBR_MODPATH": os.path.join(ROOT, "build", "mods"), "DT_NATIVE": "0", "HIBR_HOLD": None}

    def until(t, what, secs=30):
        import time
        end = time.time() + secs
        while time.time() < end:
            t.collect(0.3)
            if what in t.screen().text():
                return
        raise SystemExit("siteshots: %r never came:\n%s" % (what, t.screen().text()))

    def shell():
        t = Term("-c", "cd; exec hibr -i", rows=48, cols=160, settle=1.0, cellw=12, cellh=24, env=env, caps=["kitty"])
        until(t, "~ $")
        return t

    def shot(t, n, name=""):
        cs = ColourScreen(48, 160)
        raw = t.raw
        # Outside the alternate screen a terminal shows what was drawn outside it,
        # before and after, and nothing of what was drawn within.
        parts = re.split(rb"\x1b\[\?1049([hl])", raw)
        if parts[-2:-1] == [b"l"]:
            alt, raw = False, parts[0]
            for way, some in zip(parts[1::2], parts[2::2]):
                alt = way == b"h"
                raw += b"" if alt else some
            # A frame's own beginning and end may be on either side of the cut.
            raw = re.sub(rb"\x1b\[\?2026[hl]", b"", raw)
            # And a shell feeds lines, which HUI never does and the model leaves out.
            raw = raw.replace(b"\n", b"\x1b[1B")
        cs.feed(raw.decode("utf-8", errors="replace"))
        name = name or "held-%s-%d" % (scheme, n)
        screenshot.render(cs, os.path.join(out, name + ".png"))
        print("  " + name)

    run = lambda *a: subprocess.run([os.path.join(d, "bin", "desktop")] + list(a),
                                    env={k: v for k, v in dict(os.environ, **env).items() if v is not None},
                                    capture_output=True, text=True, timeout=20)
    t = shell()
    t.send(b"desktop\r", settle=1.0)
    until(t, "Trash")
    run("open", docshots.TOUR["home"])
    until(t, "deploy.sh")
    t.send(b"\x1b\x14", settle=1.0)
    until(t, "~ $")
    t.send(b"hibr --explain deploy.sh\r", settle=1.5)
    t.collect(1.5)
    t.send(b"fn area(int w, int h) { ret $((w * h)); }\r", settle=0.5)
    t.send(b"a := area 6 7; echo \"the answer is $a\"\r", settle=0.5)
    t.collect(1.0)
    shot(t, 1)
    if scheme == "midnight":
        # Another terminal on the same session at the same moment, over the same
        # part of it: 256 colours and no pictures. Both are photographed.
        two = Term("-c", "need hold; hold attach -m -n second desktop 0 0", rows=48, cols=160, settle=2.0,
                   env=dict(env, HIBR_GFX=None, TERM="xterm-256color", COLORTERM=None))
        until(two, "Trash")
        for x in (two, t):
            x.collect(2.0)
        shot(t, 0, "both-pictures")
        shot(two, 0, "both-256")
        two.close()
        t.collect(1.0)
    t.send(b"\x1c", settle=1.0)
    t.collect(1.5)
    t.send(b"json parse w < <(desktop ctl windows)\r", settle=1.0)
    t.send(b"for i in 0 1; do echo \"still open: ${w[windows][$i][title]}\"; done\r", settle=1.0)
    t.collect(1.5)
    shot(t, 2)
    t.close()
    t = shell()
    t.send(b"desktop -r\r", settle=1.5)
    until(t, "Trash")
    t.collect(2.0)
    shot(t, 3)
    subprocess.run([hibr, "-c", "need hold; hold kill desktop"], capture_output=True, timeout=20,
                   env={k: v for k, v in dict(os.environ, **env).items() if v is not None})
    t.close()
    shutil.rmtree(d, ignore_errors=True)


def dress():
    """The visitor's home, with the pictures and the script in it."""
    for when in ("night", "day"):
        for tag, size in (("", ()), ("-tall", ("800", "1088"))):
            n = "ink-%s%s.png" % (when, tag)
            kept = os.path.join(ROOT, "build", n)
            if not os.path.exists(kept):
                subprocess.run([sys.executable, os.path.join(HERE, "inkpic.py"), when, kept, *size], check=True)
            shutil.copy(kept, os.path.join(INK, n))
    open("/tmp/visitor/deploy.sh", "w").write(DEPLOY)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("names", nargs="*")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    docshots.SHOTS.clear()
    docshots.SHOTS.update({n: (s, f if "--px" in f else f + ["--px", PX]) for n, (s, f) in SHOTS.items()})
    docshots.prepare()
    try:
        dress()
        bad = [n for n in (a.names or list(SHOTS)) if n in SHOTS and not docshots.make(n, a.out)]
        for scheme, when in (("midnight", "night"), ("paper", "day")):
            if not a.names or "held-" + scheme in a.names:
                held(a.out, scheme, when)
    finally:
        docshots.TOUR["srv"].kill()
        shutil.rmtree(docshots.TOUR["dir"], ignore_errors=True)
        shutil.rmtree(docshots.TOUR["home"], ignore_errors=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
