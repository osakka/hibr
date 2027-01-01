#!/usr/bin/env python3
"""Apps with something in them, for the site, each from the running program.

    python3 tools/appshots.py --out DIR [mail] [calendar] [sheet] [write] [hello]

As tools/siteshots.py. Everybody and everything in them is made up; Mail reads a
stand-in server of the suites', Calendar another, and Sheet shows its own tour."""
import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import screenshot  # noqa: E402
from screenshot import ColourScreen, Term, encode_key, load, tree  # noqa: E402
import mailserve as ms  # noqa: E402

CELL = (12, 24)
ROWS, COLS = 36, 120
D = tempfile.mkdtemp(prefix="visitor-")
DESK = os.path.join(ROOT, "programs", "desktop")
PROCS = []
NOW = datetime.datetime.now()


def shot(out, name, src, app, mods, until, keys=(), then="", env=None, pre=""):
    """The app's file run over the night's ink, and its picture."""
    c = json.load(open(os.path.join(DESK, "colours", "midnight.json")))
    sets = "".join('DT_%s="%s"\n' % (k.upper(), v) for k, v in c.items()
                   if k not in ("title", "about", "version", "shadow"))
    path = os.path.join(D, name + "-session.hibr")
    open(path, "w").write(
        "%s. %s\n%sDT_SHADOW_PCT=%s\nDT_DISKS=0\nDT_WALLIMG=%s\nDT_WALLMODE=fill\n%s%sdt_open\n%s\ndt_run\ndt_close\n"
        % (load("console", "img", *mods), tree("programs/desktop/desktop.hibr"), sets, c["shadow"],
           os.path.join(D, "ink.png"), "dt_regload %s\n" % tree(src) if src else "", pre, app))
    t = Term(path, rows=ROWS, cols=COLS, settle=1.5, cellw=CELL[0], cellh=CELL[1],
             env=dict({"HIBR_GFX": "kitty", "XDG_DATA_HOME": os.path.join(D, name), "HOME": D,
                       "XDG_CONFIG_HOME": os.path.join(D, name + "-conf")}, **(env or {})))

    def wait(what, secs=30):
        end = time.time() + secs
        while what not in t.screen().text():
            if time.time() > end:
                raise SystemExit("appshots: %s: %r never came:\n%s" % (name, what, t.screen().text()))
            t.collect(0.3)
        t.collect(1.0)
    wait(until)
    for k in keys:
        t.send(encode_key(k), settle=0.5)
    if then:
        wait(then)
    cs = ColourScreen(ROWS, COLS)
    cs.feed(t.raw.decode("utf-8", errors="replace"))
    t.quit(b"qy", 1.0)
    screenshot.CELL_W, screenshot.CELL_H = CELL
    screenshot.render(cs, os.path.join(out, "app-%s.png" % name))
    print("  app-%s ok" % name)


def msg(who, subj, body, days, hour=9, extra=""):
    d = NOW - datetime.timedelta(days=days)
    return ("From: %s\r\nTo: Nour <nour@example.org>\r\nSubject: %s\r\nDate: %s\r\nMessage-ID: <%s@example.org>\r\n"
            "%sContent-Type: text/plain; charset=utf-8\r\n\r\n%s"
            % (who, subj, d.replace(hour=hour, minute=12).strftime("%a, %d %b %Y %H:%M:%S +0000"),
               re.sub(r"\W", "", subj), extra, body.replace("\n", "\r\n")))


def mail(out):
    box = ms.Box()
    box.add("INBOX", msg("Tariq <tariq@example.net>", "The boat is booked",
                         "Nour,\n\ntwo cabins, the 14th to the 21st. Bring the good camera.\n\nTariq\n", 6), flags=["\\Seen"])
    box.add("INBOX", msg("Museum of Maps <news@example.com>", "New this month: charts of the Indian Ocean",
                         "Forty charts, most of them never shown before.\n", 4), flags=["\\Seen"])
    box.add("INBOX", msg("Lina <lina@example.org>", "Re: chapter three", "Much better. One question about the map.\n", 2))
    box.add("INBOX", msg("Zoë <zoe@example.org>", "Lunch on Friday?",
                         "Hi Nour,\n\nare you free for lunch on Friday? There is a new place on the corner, and it has a\n"
                         "garden.\n\nI can bring the drawings back then too. They are very good; I would not change\nthe "
                         "second one.\n\nZoë\n", 1))
    conf = os.path.join(D, "mail.conf")
    subprocess.run([os.path.join(ROOT, "build", "hibr"), "-c",
                    "need email; email account set Home -h 127.0.0.1 -p %d -S plain -u pat -w 'right horse' -e nour@example.org "
                    "-n Nour -o 127.0.0.1 -q %d -T plain" % (ms.serve("imap", box), ms.serve("smtp", box))],
                   env=dict(os.environ, HIBR_MAIL_CONF=conf, HIBR_MODPATH=tree("build/mods")), check=True)
    shot(out, "mail", "programs/desktop/apps/Internet/mail.hibr", 'dt_new "Mail" 28 104 4 8 mail',
         ["email", "db", "html"], "Lunch on Friday?", ["o"], "garden", {"HIBR_MAIL_CONF": conf})


def sheet(out):
    p = os.path.join(D, "voyage.csv")
    rows = [("Port", "Days", "A day", "Cost", "Miles"), ("Muscat", 3, 40), ("Calicut", 5, 32), ("Malacca", 4, 36),
            ("Quanzhou", 7, 51), ("Aden", 2, 44)]
    miles = (0, 1180, 1620, 2140, 4980)
    body = [",".join(rows[0])]
    for n, (r, m) in enumerate(zip(rows[1:], miles), 2):
        body.append("%s,%d,%d,=echo $((B%d * C%d)),%d" % (r + (n, n, m)))
    last = len(rows)
    body += ["", ",".join(["Total"] + ['"=sum ""${%s2_%s%d[@]}"""' % (c, c, last) if c != "C" else ""
                                          for c in "BCDE"])]
    open(p, "w").write("\n".join(body) + "\n")
    shot(out, "sheet", "programs/desktop/apps/Office/sheet.hibr", 'dt_new "Sheet" 22 74 6 22 sheet "%s"' % p, [], "9920")


def write(out):
    p = os.path.join(D, "voyage.md")
    open(p, "w").write("# The voyage\n\nWe left at first light, with a **fair wind** and more maps than bread.\n\n"
                       "## What we took\n\n- a compass that points *nearly* north\n- two barrels of ink\n"
                       "- [x] paper\n- [ ] patience\n\n> He who travels writes twice: once with his feet.\n\n"
                       "| Day | Place | Miles |\n|---|---|---|\n| 1 | The harbour | 0 |\n| 2 | Open sea | 140 |\n"
                       "| 9 | An island on no map | 1120 |\n\n```\nhibr --explain logbook.sh\n```\n")
    shot(out, "write", "programs/desktop/apps/Office/write.hibr", 'dt_new "Write" 30 100 3 10 write "%s"' % p,
         ["md"], "fair wind")


def calendar(out):
    root = os.path.join(D, "dav")
    cal = os.path.join(root, "calendars", "u", "life")
    for d in (os.path.join(root, "principals", "u"), os.path.join(root, "addressbooks", "u"), cal):
        os.makedirs(d)
    json.dump({"name": "Life", "color": "#2e8b57"}, open(os.path.join(cal, ".props"), "w"))
    mon = NOW.date().replace(day=1)
    for i, (day, h, mins, what, rule) in enumerate((
            (3, 9, 45, "Arabic class", "RRULE:FREQ=WEEKLY;COUNT=4"), (4, 13, 60, "Lunch with Zoë", ""),
            (7, 18, 90, "Choir", "RRULE:FREQ=WEEKLY;COUNT=3"), (11, 10, 30, "Dentist", ""),
            (13, 20, 120, "Film night", ""), (18, 9, 60, "Chapter four due", ""), (20, 15, 60, "Tea with Lina", ""),
            (26, 11, 60, "Museum of Maps", ""))):
        a = datetime.datetime.combine(mon + datetime.timedelta(days=day - 1), datetime.time(h))
        b = a + datetime.timedelta(minutes=mins)
        open(os.path.join(cal, "e%d.ics" % i), "w", newline="").write(
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//x//EN\r\nBEGIN:VEVENT\r\nUID:e%d\r\nDTSTAMP:20261001T000000Z\r\n"
            "SUMMARY:%s\r\nDTSTART:%sZ\r\nDTEND:%sZ\r\n%sEND:VEVENT\r\nEND:VCALENDAR\r\n"
            % (i, what, a.strftime("%Y%m%dT%H%M%S"), b.strftime("%Y%m%dT%H%M%S"), rule + "\r\n" if rule else ""))
    srv = subprocess.Popen([sys.executable, tree("tests/davserve.py"), "--root", root, "--pim", "--auth", "basic"],
                           stdout=subprocess.PIPE, text=True)
    PROCS.append(srv)
    port = int(srv.stdout.readline().split()[1])
    shot(out, "calendar", "programs/desktop/apps/calendar.hibr", 'dt_new "Calendar" 31 112 3 4 calendar',
         ["dav", "pim"], "Dentist", env={"TZ": "UTC"},
         pre="need dav\ndav server set home http://127.0.0.1:%d -u u -p p\nDT_PIMSERVERS=home\ndt_regload %s\n"
         % (port, tree("programs/desktop/control-panel/pimset.hibr")))


def hello(out):
    """The small complete app of programs/desktop/WRITING.md, its text as it stands there."""
    doc = open(tree("programs/desktop/WRITING.md")).read()
    src = next(b for b in re.findall(r"```sh\n(.*?)```", doc, re.S) if "Hello from a window." in b)
    p = os.path.join(D, "hello.hibr")
    open(p, "w").write(src)
    h, w = re.search(r'dt_app hello "Hello" (\d+) (\d+)', src).groups()
    shot(out, "hello", p, 'dt_new "Hello" %s %s 13 42 hello' % (h, w), [], "Hello from a window.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("names", nargs="*")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    try:
        subprocess.run([sys.executable, os.path.join(HERE, "inkpic.py"), "night", os.path.join(D, "ink.png"),
                        str(COLS * CELL[0]), str(ROWS * CELL[1])], check=True)
        for n in a.names or ["mail", "calendar", "sheet", "write", "hello"]:
            globals()[n](a.out)
    finally:
        for p in PROCS:
            p.kill()
        shutil.rmtree(D, ignore_errors=True)


if __name__ == "__main__":
    main()
