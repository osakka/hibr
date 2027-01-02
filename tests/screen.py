#!/usr/bin/env python3
"""One pseudo terminal harness, and one model of what hibr drew on it.

Everything full-screen has to be tested through a pty, because the console,
the line editor and the cat all behave differently when their output is not a
terminal -- which is the point of them. That used to mean every suite carried
its own copy of "fork a pty, send some keys, reassemble the screen", six times
over with slightly different timings, and a fix to one of them fixed one of
them. This is the only copy.

    from screen import Term, check, report, press, wheel

    t = Term("-c", "mod load %s; most file" % MOD)
    t.send(b" ")
    t.quit()
    check("it paged", "200/200" in t.screen().text())
    report(1)

Run it directly to look at something rather than assert on it:

    python3 tests/screen.py programs/desktop/session.hibr
    python3 tests/screen.py -c 'mod load build/mods/mon.so; mon'
"""
import copy, fcntl, json, os, pty, re, select, signal, struct, sys, termios, time, traceback
import slow

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HIBR = os.environ.get("HIBR") or os.path.join(ROOT, "build/hibr")
ROWS, COLS = 24, 80


# Somewhere of each run's own for anything a program under test saves --
# the desktop's settings above all.  Without it a test that changes the
# theme changes the owner's theme, and the next test starts from it.  A
# test that wants saved settings to carry over passes the same env itself.
import atexit, shutil, tempfile, unicodedata
HOME = tempfile.mkdtemp(prefix="hibr-screen-")
def _holdsweep(d):
    """End every hold server listening under folder d, by its socket and
    never by a pid: a desktop holds itself, its server double-forks away
    from the harness, and 36 test sessions were found running for days, 1.5
    of 4 cores (Gitea #622). `hold kill` asks the session's own server, so
    nothing outside this suite's folders can be reached."""
    import subprocess
    try:
        lines = open("/proc/net/unix").read().splitlines()[1:]
    except OSError:
        return
    for ln in lines:
        f = ln.split()
        if len(f) < 8 or not f[7].startswith(d + "/"):
            continue
        sock = f[7]
        hd = os.path.dirname(sock)
        if not os.path.basename(hd).startswith("hibr-hold-"):
            continue
        try:
            subprocess.run([HIBR, "-c", load("hold") + "hold kill %s" % os.path.basename(sock)],
                           env=dict(os.environ, TMPDIR=os.path.dirname(hd)),
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=5)
        except (OSError, subprocess.SubprocessError, NameError):
            pass


def _goneall(d, pid):
    if os.getpid() == pid:
        _holdsweep(d)
        shutil.rmtree(d, True)


atexit.register(_goneall, HOME, os.getpid())

# A stand-in for hibr-ime's module, which these suites cannot depend on
# (Gitea #543): tests/imestand.c, built here into this run's own folder and
# put first on the module path of a session that adds IME_STANDIN, so
# `need ime` finds it wherever an engine runs -- the desktop's own process,
# for its windows, and every app's process, for theirs (the owner,
# 2026-11-18: the input method runs in every app's process) -- as it would
# find the real one. The session then has a second keyboard, current,
# naming the method "shout", whose engine holds letters and commits them in
# angle brackets: "sa" then a space is "<sa>" and the space. A word has
# three spellings to cycle through, <sa> [sa] {sa}, and a word taught reads
# as taught (hibr-ime #1). Everything above the module's calls is the
# desktop's own code; hibr-ime's own tests drive the real module.
def imestand():
    """The folder holding the stand-in ime.so, built once a run."""
    d = os.path.join(HOME, "imestand")
    so = os.path.join(d, "ime.so")
    if not os.path.exists(so):
        os.makedirs(d, exist_ok=True)
        import subprocess
        src = os.path.join(ROOT, "tests", "imestand.c")
        inc = os.path.join(ROOT, "include")
        for cc in ([os.path.join(ROOT, "tools", "tccld")], ["cc"]):
            try:
                if subprocess.run(cc + ["-shared", "-fPIC", "-I" + inc, "-o", so, src],
                                  capture_output=True).returncode == 0:
                    break
            except OSError:
                continue
        else:
            raise RuntimeError("screen.py: no compiler built the input-method stand-in, tests/imestand.c")
    return d


def __getattr__(name):
    """IME_STANDIN, built the first time a suite asks for it: the session
    lines that put the stand-in first on the module path and give the
    session its second keyboard."""
    if name != "IME_STANDIN":
        raise AttributeError(name)
    return ('export HIBR_MODPATH="%s:$HIBR_MODPATH"\n'
            'DT_KB[0]["layout"]=us; DT_KB[0]["variant"]=; DT_KB[0]["name"]=US\n'
            'DT_KB[1]["layout"]=xx; DT_KB[1]["variant"]=shout; DT_KB[1]["name"]=Shout\n'
            'DT_KBN=2; DT_KBCUR=1\n') % imestand()
FAIL = []
# And nothing a run makes outlives it (Gitea #359). Left in /tmp, the
# suites' folders and Chromium's profiles were 43,766 entries by 0.99.294,
# and the Open dialog's preview of /tmp was then slow enough to fail five
# checks under the sanitizers. A program under test makes its temporary
# files under TMPDIR, which is pointed into the scratch home and goes with
# it -- a test that shares a TMPDIR on purpose still sets its own. A
# folder the suite makes itself stays where it was, in /tmp, since a path
# is something the checks read and a longer one is cut in a window's
# title; it is removed when the suite exits instead.
tempfile.tempdir = tempfile.gettempdir()
TMP = os.path.join(HOME, "tmp")
os.makedirs(TMP)
os.environ["TMPDIR"] = TMP
_mkdtemp = tempfile.mkdtemp


def _gone(d, pid):
    """Remove a folder at exit, in the process that made it only: a forked
    child that fails to exec exits through atexit too, and must not take
    its parent's folders with it."""
    if os.getpid() == pid:
        _holdsweep(d)
        shutil.rmtree(d, True)


def _mkdtemp_gone(*a, **k):
    """tempfile.mkdtemp, removed when the suite exits."""
    d = _mkdtemp(*a, **k)
    atexit.register(_gone, d, os.getpid())
    return d


tempfile.mkdtemp = _mkdtemp_gone


def _sweep(pid):
    """At exit, this suite's own scratch files in /tmp: every name a suite
    writes there carries its pid (scratch() below, and the paths written
    out by hand in the suites follow it), so one that is still there is
    this process's and nobody else's."""
    if os.getpid() != pid:
        return
    tag = re.compile(r"^hibr-.*-%d(\.[A-Za-z0-9]+)?$" % pid)
    try:
        names = os.listdir("/tmp")
    except OSError:
        return
    for n in names:
        if not tag.match(n):
            continue
        p = os.path.join("/tmp", n)
        try:
            if os.lstat(p).st_uid != os.getuid():
                continue
            if os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p, True)
            else:
                os.unlink(p)
        except OSError:
            pass


atexit.register(_sweep, os.getpid())


def _endall(home, pid):
    """At exit, whatever still runs in this suite's own home: a held session a
    check left behind when it failed, with a desktop and a dozen processes in
    it, else lives until the machine is started again. Told by the folder it
    runs in, which is this suite's and nobody else's."""
    if os.getpid() != pid:
        return
    for sig in (signal.SIGTERM, signal.SIGKILL):
        some = False
        for p in os.listdir("/proc"):
            try:
                if p.isdigit() and int(p) != pid and \
                        os.readlink("/proc/%s/cwd" % p).startswith(home + "/"):
                    os.kill(int(p), sig)
                    some = True
            except OSError:
                pass
        if not some:
            return
        time.sleep(0.3)


atexit.register(_endall, HOME, os.getpid())


def _ended(sig, frame):
    """A suite ended from outside -- a gate's timeout -- exits as one that
    finished does, so its scratch homes and files go with it: Python runs
    no atexit for a signal it leaves at the default."""
    sys.exit(128 + sig)


signal.signal(signal.SIGTERM, _ended)


# Where the suites load modules from: this tree's build, or another build
# of the same sources -- tests/asan.py points it at the sanitizer build.
MODS = os.environ.get("HIBR_TESTMODS")


def children(pid):
    """The processes started by pid and still its own, as numbers. The kernel
    keeps them in one file where it was built to (CONFIG_PROC_CHILDREN); where
    not, every process says who its parent is. HIBR_TESTNOKIDS=1 asks the second
    way on any kernel."""
    if not os.environ.get("HIBR_TESTNOKIDS"):
        try:
            return [int(k) for k in open("/proc/%d/task/%d/children" % (pid, pid)).read().split()]
        except OSError:
            if os.path.exists("/proc/%d/task/%d/children" % (os.getpid(), os.getpid())):
                return []
    out = []
    for p in os.listdir("/proc"):
        try:
            if p.isdigit() and int(open("/proc/%s/stat" % p).read().rsplit(")", 1)[1].split()[1]) == pid:
                out.append(int(p))
        except (OSError, IndexError):
            pass
    return sorted(out)


def tree(p):
    """A path in the source tree, whatever directory the suite was run from.

    Not called `path`: it would be shadowed inside any function that takes a
    parameter of that name, which is most of them, and the failure reads as
    "'str' object is not callable" several calls away from the cause.
    """
    if MODS and (p == "build/mods" or p.startswith("build/mods/")):
        p = MODS + p[len("build/mods"):]
    return p if os.path.isabs(p) else os.path.join(ROOT, p)


def install(names, data, apps=None, local=None):
    """Install catalogue entries for a session, as a person installs them:
    the catalogue command itself (programs/catalogue.hibr, `catalogue
    install NAME...`), against the catalogue checkout at apps -- HIBR_APPS,
    or ~/hibr-apps -- served over HTTP from a scratch server for as long as
    the install takes, into data, which the session is then given as its
    XDG_DATA_HOME. Each entry lands where an install puts it,
    data/hibr/<kind>/..., with its parts and the libraries its `# needs:`
    names, so the desktop reads it as installed and every process it runs
    in finds what it needs the way an installed one does (ADR 0050) --
    never sourced into the desktop's own shell. A checkout that is not
    there, or an install that fails, stops the suite saying so rather than
    testing nothing. Answers data.

    local maps catalogue paths -- what follows bundles/ in the index, an
    entry's file or one of its parts, apps/Games/boxer.hibr -- to files of
    a working tree, which are placed in their stead: the catalogue is
    served as the checkout with those files put in and the index's sums
    made theirs, so the same command places them, by the same rules, and
    anything not given -- a part, a library a `# needs:` names -- still
    comes from the checkout. A path the index does not carry stops the
    suite: there is no entry to say where it goes.

        env["XDG_DATA_HOME"] = install(["browser"], scratch("web-data"))
        install(["boxer"], d, local={"apps/Games/boxer.hibr": "apps/Games/boxer.hibr"})
    """
    root = apps or os.environ.get("HIBR_APPS") or os.path.expanduser("~/hibr-apps")
    if not os.path.exists(os.path.join(root, "index.json")):
        sys.exit("%s: no catalogue checkout at %s (set HIBR_APPS)" % (sys.argv[0], root))
    os.makedirs(data, exist_ok=True)
    served = _overlay(root, local) if local else root
    srv = _sp.Popen([sys.executable, tree("tests/davserve.py"), "--root", served, "--auth", "none"],
                    stdout=_sp.PIPE, text=True)
    try:
        port = int(srv.stdout.readline().split()[1])
        home = tempfile.mkdtemp(prefix="hibr-install-")
        e = dict(os.environ, HIBR_APPS_URL="http://127.0.0.1:%d/index.json" % port,
                 HIBR_MODPATH=os.environ["HIBR_MODPATH"], HOME=home, XDG_DATA_HOME=data,
                 XDG_CONFIG_HOME=os.path.join(home, "config"),
                 XDG_CACHE_HOME=os.path.join(home, "cache"),
                 XDG_STATE_HOME=os.path.join(home, "state"), TMPDIR=home)
        e.pop("HIBR_HOLD", None)
        r = _sp.run([HIBR, tree("programs/catalogue.hibr"), "install"] + list(names),
                    capture_output=True, text=True, env=e, timeout=120)
        shutil.rmtree(home, True)
        if r.returncode != 0:
            sys.exit("%s: catalogue install %s failed (%d):\n%s%s" % (
                sys.argv[0], " ".join(names), r.returncode, r.stdout, r.stderr))
    finally:
        srv.kill()
        srv.wait()
        if served != root:
            shutil.rmtree(served, True)
    return data


def _overlay(root, local):
    """The catalogue at root with local's files in place of the ones the
    index names (install's local=): a scratch folder of links to the
    checkout's bundles, each local file copied over its own, and the
    index's sha256 for it made the copy's. Unsigned, which an install of
    scripts warns of and goes on."""
    import hashlib
    from urllib.parse import unquote
    d = tempfile.mkdtemp(prefix="hibr-catalogue-")
    for base, _dirs, files in os.walk(os.path.join(root, "bundles")):
        rel = os.path.relpath(base, root)
        os.makedirs(os.path.join(d, rel), exist_ok=True)
        for f in files:
            os.symlink(os.path.join(base, f), os.path.join(d, rel, f))
    ix = json.load(open(os.path.join(root, "index.json")))
    where = {}
    for e in ix.get("entries", {}).values():
        if e.get("bundle"):
            where.setdefault(unquote(e["bundle"]), []).append(e)
        for p in e.get("parts", []) or []:
            if p.get("path"):
                where.setdefault(unquote(p["path"]), []).append(p)
    for path, src in local.items():
        rel = "bundles/" + path.lstrip("/")
        if rel not in where:
            shutil.rmtree(d, True)
            sys.exit("%s: install: the catalogue carries no %s to put %s in place of" % (
                sys.argv[0], path, src))
        dst = os.path.join(d, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.lexists(dst):
            os.unlink(dst)
        shutil.copyfile(src, dst)
        sha = hashlib.sha256(open(dst, "rb").read()).hexdigest()
        for rec in where[rel]:
            rec["sha256"] = sha
    with open(os.path.join(d, "index.json"), "w") as f:
        json.dump(ix, f)
    return d


def scratch(nm):
    """A scratch path under /tmp that no other process shares.

    tests/all.py and tests/asan.py run side by side in the release gate, so
    two copies of the same suite are live at once: a fixed name meant one
    unlinked the file the other was about to be started on, and the second
    died with "no such file" in a check about something else entirely.
    """
    r, e = os.path.splitext(nm)
    return "/tmp/hibr-%s-%d%s" % (r, os.getpid(), e)


def putcmd(path, text):
    """Write a command for a desktop's ticker to read from a marker file,
    whole or not at all. Opened for writing, the file exists before its
    text does, and a ticker that looks in between reads an empty line,
    takes the file away and runs nothing -- the command lost, though it
    reads as taken; on a loaded box that window is wide enough to land in.
    So it is written beside and renamed into place."""
    tmp = path + ".w"
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, path)


class Screen:
    """Enough of a terminal to answer "what is at row r, column c".

    The console sends only the cells that changed, so grepping the byte
    stream finds fragments -- "78-200/200" where the display reads
    "178-200/200". Applying the moves and the text gives the real thing.

    It understands absolute cursor moves, relative moves to the right, and
    the erase that starts a full-screen program; everything else is skipped,
    because nothing hibr emits needs more than that.
    """

    # How many payload bytes of pictures to keep, in total, per screen.
    IMGKEEP = 4 << 20

    def __init__(self, rows=ROWS, cols=COLS, bce=False):
        self.rows, self.cols = rows, cols
        # A terminal whose erase paints the pen's background (bce): a
        # screen clear fills with it too and keeps the pen, as a real one
        # does -- a clear reached in the middle of a pen is what left a
        # display's whole desktop one window's face (Gitea #387). Off, a
        # clear blanks to no colour, as this model always has.
        self.bce = bce
        # Every pointer shape a display set with OSC 22, in order: "none"
        # to hide it, "" for the terminal's own (Gitea #373). A query is
        # not a shape, so it is left out; a screen clear keeps the list.
        self.ptr = []
        self.last = ""
        self.lastrc = (-1, -1)
        # Every APC control string since the start, through any clear: what
        # order they were sent in, which `apc` cannot say once a clear lands
        # between a display's wipe and its first picture.
        self.apcall = []
        # Faces (Blit ADR 0243, Gitea #660): what each of FNT's slots is
        # bound to, the face in force, and every FNT binding seen since the
        # start, as (slot, number) in order -- through any clear, since a
        # clear unbinds nothing. A cell's face is in `f`, beside its pen,
        # so a check comparing pens is untouched by one.
        self.slots = {}
        self.face = 0
        self.fnt = []
        self.clear()

    def clear(self):
        self.g = [[" "] * self.cols for _ in range(self.rows)]
        self.p = [[""] * self.cols for _ in range(self.rows)]
        self.f = [[0] * self.cols for _ in range(self.rows)]
        self.r = self.c = 0
        self.pen = ""
        self.pst = None
        self.copies = 0
        # Pictures sent as DCS (sixel) or APC (the kitty graphics protocol):
        # where each landed and how many payload bytes it was.
        self.images = []
        # And the payload itself, one entry per picture, base64 as it
        # arrived -- so a check can decode it and say what the terminal
        # would actually have drawn, rather than only how long it was. That
        # is the only honest way to test a compressed payload (Gitea #129):
        # the length of a zlib stream is not a number a test can predict,
        # and q=2 means a terminal that could not read it says nothing.
        # Capped, because a desktop suite with a picture wallpaper would
        # otherwise keep every frame's megabyte: past IMGKEEP in total the
        # payloads stop being kept and the lengths go on being counted. So a
        # check that decodes one uses a small picture -- past the cap it
        # gets an empty string, and whatever it decodes with then raises,
        # which reads as the encoder being broken rather than as the cap.
        self.imgdata = []
        self.imgkept = 0
        # Every APC control string since the last clear, in order, whole:
        # "a=T,f=24,...,m=0" or "a=d,d=I,q=2,i=1234". What a test asks about
        # a kitty picture.
        self.apc = []
        # Where each kitty placement landed, with its control string, in
        # the order imgdata keeps their payloads -- what a renderer of the
        # screen needs to put a picture back where the terminal would
        # (tools/screenshot.py).
        self.kplace = []

    def fork(self):
        """A copy that goes on by itself: what is fed to it leaves this one
        as it was."""
        new = copy.copy(self)
        for k, v in self.__dict__.items():
            if isinstance(v, list):
                setattr(new, k, [list(x) if isinstance(x, list) else x for x in v])
            elif isinstance(v, dict):
                setattr(new, k, dict(v))
        return new

    def feed(self, t):
        i, n = 0, len(t)
        while i < n:
            ch = t[i]
            if ch == "\x1b" and i + 1 < n and t[i + 1] == "[":
                j = i + 2
                while j < n and not ("@" <= t[j] <= "~"):
                    j += 1
                if j >= n:
                    break
                seq, fin = t[i + 2:j], t[j]
                # FNT, CSI slot ; number SP D: a slot bound to a face. An
                # unbound slot changes nothing when selected.
                if fin == "D" and seq.endswith(" "):
                    a = seq[:-1].split(";")
                    if len(a) == 2 and a[0].isdigit() and a[1].isdigit() \
                            and 1 <= int(a[0]) <= 9:
                        self.slots[int(a[0])] = int(a[1])
                        self.fnt.append((int(a[0]), int(a[1])))
                    i = j + 1
                    continue
                if fin == "v" and seq.endswith("$"):
                    self.deccra(seq[:-1])
                    i = j + 1
                    continue
                if fin == "H":
                    a = seq.split(";")
                    self.r = int(a[0]) - 1 if a and a[0].isdigit() else 0
                    self.c = (int(a[1]) - 1
                              if len(a) > 1 and a[1].isdigit() else 0)
                elif fin == "C":
                    self.c += int(seq) if seq.isdigit() else 1
                # The moves and erases a lean renderer sends (Gitea #353):
                # down, up, back and to a column, and erasing to the end of
                # the line or a count of cells -- in the pen in force,
                # cursor left where it was, as hibr's own emulator does it.
                elif fin in "ABD" and (seq.isdigit() or not seq):
                    k = int(seq) if seq else 1
                    if fin == "A":
                        self.r = max(0, self.r - k)
                    elif fin == "B":
                        self.r = min(self.rows - 1, self.r + k)
                    else:
                        self.c = max(0, self.c - k)
                elif fin == "G" and (seq.isdigit() or not seq):
                    self.c = (int(seq) if seq else 1) - 1
                # REP: the last character drawn, again, n times, in the pen
                # in force (Gitea #353).
                elif fin == "b" and (seq.isdigit() or not seq):
                    for _ in range(int(seq) if seq else 1):
                        if self.last and 0 <= self.r < self.rows and \
                                0 <= self.c < self.cols:
                            self.g[self.r][self.c] = self.last
                            self.p[self.r][self.c] = self.pen
                            self.f[self.r][self.c] = self.face
                        self.c += 1
                elif fin in "KX" and (seq.isdigit() or not seq):
                    if fin == "K" and seq not in ("", "0"):
                        i = j + 1
                        continue
                    k = self.cols - self.c if fin == "K" else \
                        (int(seq) if seq else 1)
                    if 0 <= self.r < self.rows:
                        for x in range(self.c, min(self.cols, self.c + k)):
                            self.g[self.r][x] = " "
                            self.p[self.r][x] = self.pen
                            self.f[self.r][x] = self.face
                elif fin == "J" and seq in ("2", "3"):
                    pen = self.pen
                    self.clear()
                    if self.bce:
                        self.pen = pen
                        m = re.search(r"48;2;\d+;\d+;\d+|48;5;\d+|4[0-7]|10[0-7]", pen)
                        self.p = [[m.group(0) if m else ""] * self.cols
                                  for _ in range(self.rows)]
                elif fin == "m":
                    a = seq.split(";") if seq else [""]
                    k = 0
                    while k < len(a):
                        x = a[k].split(":")[0]
                        if x in ("38", "48", "58") and ":" not in a[k] \
                                and k + 1 < len(a):
                            k += 5 if a[k + 1] == "2" else 3
                            continue
                        if x in ("", "0", "10"):
                            self.face = 0
                        elif x in ("11", "12", "13", "14", "15", "16", "17",
                                   "18", "19"):
                            self.face = self.slots.get(int(x) - 10, self.face)
                        k += 1
                    self.pen = self.sgr(seq)
                i = j + 1
                continue
            # A DCS payload -- a sixel image is one (ESC P ... ESC \\) -- is
            # not text: fed to the grid as characters it would scribble the
            # bitmap's own bytes across the screen and break every check on
            # a window that happens to show a picture. The images are kept
            # instead, so a test can ask what was drawn rather than grep raw
            # output: each is (row, col, bytes) at the cursor it arrived on.
            if ch == "\x1b" and i + 1 < n and t[i + 1] == "P":
                j = i + 2
                while j < n and t[j:j + 2] != "\x1b\\" and t[j] != "\x9c":
                    j += 1
                # Only a sixel is a picture -- parameters, then `q`. A
                # query the display asks, XTGETTCAP's `+q...` (Gitea #353),
                # is a DCS too and is no picture.
                if re.match(r"[\d;]*q", t[i + 2:j]):
                    self.images.append((self.r, self.c, j - (i + 2)))
                i = j + (2 if t[j:j + 2] == "\x1b\\" else 1)
                continue
            # An APC string is not text either: the kitty graphics protocol
            # sends ESC _ G <control> ; <base64> ESC \, in chunks of 4096 for
            # a large picture, and a delete with no payload at all. The
            # control part of each is kept whole, and a picture counts once
            # however many chunks carried it -- a test asking "how many
            # pictures" means placements, not escapes.
            if ch == "\x1b" and i + 1 < n and t[i + 1] == "_":
                j = i + 2
                while j < n and t[j:j + 2] != "\x1b\\" and t[j] != "\x9c":
                    j += 1
                ctrl, _, data = t[i + 2:j].partition(";")
                self.apc.append(ctrl)
                self.apcall.append(ctrl)
                if "a=T" in ctrl or "a=p" in ctrl:
                    self.kplace.append((self.r, self.c, ctrl))
                    self.images.append((self.r, self.c, len(data)))
                    self.imgdata.append(data if self.imgkept < self.IMGKEEP
                                        else "")
                    self.imgkept += len(data)
                elif data and self.images:
                    r, c, had = self.images[-1]
                    self.images[-1] = (r, c, had + len(data))
                    if self.imgdata and self.imgkept < self.IMGKEEP:
                        self.imgdata[-1] += data
                    self.imgkept += len(data)
                i = j + (2 if t[j:j + 2] == "\x1b\\" else 1)
                continue
            if ch == "\x1b" and i + 1 < n and t[i + 1] == "]":
                j = i + 2
                while j < n and t[j] != "\x07" and t[j:j + 2] != "\x1b\\":
                    j += 1
                body = t[i + 2:j]
                if body.startswith("22;") and not body.startswith("22;?"):
                    self.ptr.append(body[3:])
                i = j + (2 if t[j:j + 2] == "\x1b\\" else 1)
                continue
            if ch == "\x1b":
                i += 2
                continue
            if ch == "\r":
                self.c = 0
                i += 1
                continue
            if ch == "\n":
                i += 1
                continue
            # A zero-width character -- a mark, a joiner -- joins the cell
            # drawn before it and moves nothing, as on a real terminal
            # (Gitea #542): a model that gave a fatha a cell of its own put
            # every column after it one out, and could not show a mark
            # lost from its letter.
            if unicodedata.category(ch) in ("Mn", "Me", "Cf"):
                lr, lc = self.lastrc
                if lr == self.r and 0 <= lc < self.c and \
                        0 <= lr < self.rows and lc < self.cols:
                    self.g[lr][lc] += ch
                i += 1
                continue
            self.last = ch
            wide = unicodedata.east_asian_width(ch) in ("W", "F")
            if 0 <= self.r < self.rows and 0 <= self.c < self.cols:
                self.g[self.r][self.c] = ch
                self.p[self.r][self.c] = self.pen
                self.f[self.r][self.c] = self.face
                self.lastrc = (self.r, self.c)
                # A wide character covers the next cell too, as it does on
                # a real terminal -- whatever was there is gone, and a
                # damage-based renderer never resends it.
                if wide and self.c + 1 < self.cols:
                    self.g[self.r][self.c + 1] = " "
            self.c += 2 if wide else 1
            i += 1
        return self

    def deccra(self, seq):
        """DECCRA, CSI Pts;Pls;Pbs;Prs;Pps;Ptd;Pld;Ppd $ v: copy a
        rectangle, 1-based and inclusive, clipped, the source read whole
        first (Gitea #337). A terminal that does it -- Blit -- is told it
        by the console and by hold, so the model has to do it as well, or
        a screen read back after one is a screen that never was."""
        a = [int(x) if x.isdigit() else 0 for x in seq.split(";")] + [0] * 8
        r0 = max((a[0] or 1) - 1, 0)
        c0 = max((a[1] or 1) - 1, 0)
        r1 = min((a[2] or self.rows) - 1, self.rows - 1)
        c1 = min((a[3] or self.cols) - 1, self.cols - 1)
        dr = max((a[5] or 1) - 1, 0)
        dc = max((a[6] or 1) - 1, 0)
        h, w = r1 - r0 + 1, c1 - c0 + 1
        if h <= 0 or w <= 0 or dr >= self.rows or dc >= self.cols:
            return
        h = min(h, self.rows - dr)
        w = min(w, self.cols - dc)
        g = [self.g[r0 + i][c0:c0 + w] for i in range(h)]
        p = [self.p[r0 + i][c0:c0 + w] for i in range(h)]
        f = [self.f[r0 + i][c0:c0 + w] for i in range(h)]
        for i in range(h):
            self.g[dr + i][dc:dc + w] = g[i]
            self.p[dr + i][dc:dc + w] = p[i]
            self.f[dr + i][dc:dc + w] = f[i]
        self.copies += 1

    def sgr(self, seq):
        """The pen an SGR leaves, as a terminal resolves it -- not the text
        of the escape. Since 0.99.280 the console and hold send only the
        colour that changed when the attributes are the same, so the last
        escape seen is no longer the whole pen: kept as text, a cell drawn
        after `48;2;...` alone read as having no foreground. Written back in
        the console's own full form, `0;attrs;fg;bg`, so a check comparing
        against that form reads a pen however it was sent."""
        if self.pst is None or not seq or seq.split(";")[0] in ("", "0"):
            self.pst = {"at": [], "fg": None, "bg": None, "fr": None, "ul": None}
        st = self.pst
        a = seq.split(";") if seq else []
        i = 0
        while i < len(a):
            x = a[i]
            if x in ("", "0"):
                st["at"], st["fg"], st["bg"] = [], None, None
                st["fr"], st["ul"], st["sh"] = None, None, None
            elif x in ("10", "11", "12", "13", "14", "15", "16", "17", "18",
                       "19"):
                # A face, kept beside the pen (feed), never in it.
                pass
            elif x == "51" or x.startswith("51:"):
                # Framing, Blit's SGR 51 and its kind (ADR 0210).
                st["fr"] = "51" if x in ("51", "51:1") else x
            elif x == "54":
                st["fr"] = None
            elif x.startswith("66:"):
                st["sh"] = x
            elif x == "67":
                st["sh"] = None
            elif x.startswith("58:"):
                st["ul"] = x
            elif x == "59":
                st["ul"] = None
            elif x in ("1", "2", "3", "4", "5", "7", "9"):
                if x not in st["at"]:
                    st["at"].append(x)
            elif x in ("22", "23", "24", "25", "27", "29"):
                gone = {"22": ("1", "2"), "23": ("3",), "24": ("4",),
                        "25": ("5",), "27": ("7",), "29": ("9",)}[x]
                st["at"] = [y for y in st["at"] if y not in gone]
            elif x in ("38", "48") and i + 1 < len(a):
                n = 5 if a[i + 1] == "2" else 3
                val = ";".join(a[i:i + n])
                st["fg" if x == "38" else "bg"] = val
                i += n - 1
            elif x == "39":
                st["fg"] = None
            elif x == "49":
                st["bg"] = None
            else:
                st["fg" if x[0] in "39" else "bg"] = x
            i += 1
        out = ["0"] + [y for y in ("1", "2", "3", "4", "5", "7", "9")
                       if y in st["at"]]
        if st.get("fr"):
            out.append(st["fr"])
        if st.get("sh"):
            out.append(st["sh"])
        out.append(st["fg"] or "39")
        out.append(st["bg"] or "49")
        if st.get("ul"):
            out.append(st["ul"])
        return ";".join(out)

    def row(self, r):
        return "".join(self.g[r]).rstrip()

    def style(self, r, c):
        """The pen a cell was drawn with: fg and bg as #rrggbb (or None for
        the terminal's own), and whether it was bold. The pen is already
        resolved (sgr), however much of it the last escape changed."""
        a = self.p[r][c].split(";")
        out = {"fg": None, "bg": None, "bold": False}
        i = 0
        while i < len(a):
            if a[i] == "1":
                out["bold"] = True
            elif a[i] in ("38", "48") and i + 4 < len(a) and a[i + 1] == "2":
                out["fg" if a[i] == "38" else "bg"] = "#%02x%02x%02x" % tuple(
                    int(x) for x in a[i + 2:i + 5])
                i += 4
            i += 1
        return out

    def at(self, r, c):
        return self.g[r][c]

    def col(self, r, i):
        """The column that index i of row r's joined text is in: a cell
        holding a letter and its marks is several characters of the text
        and one column."""
        n = 0
        for c, cell in enumerate(self.g[r]):
            n += len(cell)
            if n > i:
                return c
        return self.cols

    def find(self, s):
        """Where a string starts, as (row, col), or None."""
        for r in range(self.rows):
            c = "".join(self.g[r]).find(s)
            if c >= 0:
                return r, self.col(r, c)
        return None

    def find_from(self, s, minrow):
        """Where a string starts, at or after minrow -- for a string that
        can also appear earlier, such as a display's own name in a
        dropdown's shown value as well as in the rectangle beneath it."""
        for r in range(minrow, self.rows):
            c = "".join(self.g[r]).find(s)
            if c >= 0:
                return r, self.col(r, c)
        return None

    def text(self):
        return "\n".join(self.row(r) for r in range(self.rows))

    def dump(self):
        return "\n".join("%2d|%s" % (r, self.row(r)) for r in range(self.rows))


# `need` loads a module from the module path, which ends at the installed
# copy -- so a suite could be testing yesterday's modules, or none at all
# once the ABI moves and the installed ones are refused. Everything a suite
# runs looks in this tree's own build first.
os.environ["HIBR_MODPATH"] = tree("build/mods") + (
    ":" + os.environ["HIBR_MODPATH"] if os.environ.get("HIBR_MODPATH") else "")
# The same for calendar systems (ADR 0034): this tree's, not the installed ones.
os.environ["HIBR_CALENDARS"] = tree("mods/hcal/calendars")
os.environ["HIBR_SALAT"] = tree("mods/salat/methods")

# And nothing a suite starts can reach the developer's own folders --
# not only what Term starts. Term gives each session a config, state and
# data folder of its own, inside the child; a suite that starts a desktop
# itself, with subprocess.run, inherited the real ones. tests/desktop.py's
# held fixtures did exactly that, and the owner's desktop then restored
# windows out of a test's snapshot (`restored 2 windows from
# .../restart/snap-vt.json.taken`, Gitea #263) -- after every gate that
# day. This file has recorded the read half of it twice (panefull,
# appmgr.py); this was the write half. Setting them here, once, for the
# whole process tree, means the next helper cannot repeat it by
# forgetting: Term still gives each session its own beneath these.
for _v, _d in (("XDG_CONFIG_HOME", "config"), ("XDG_STATE_HOME", "state"),
               ("XDG_DATA_HOME", "data"), ("XDG_CACHE_HOME", "cache")):
    os.environ[_v] = os.path.join(HOME, "suite", _d)
    os.makedirs(os.environ[_v], exist_ok=True)
# Nor the machine's own installed programs on the Applications menu (Gitea
# #502): every menu a suite reads would hold whatever this box has. A suite
# about them sets DT_PROGAUTO=1 and XDG_DATA_DIRS of its own.
os.environ["DT_PROGAUTO"] = "0"
# Where every hibr a suite starts runs: never the folder the suite was
# started from, which is the source tree or somebody's home -- an app's
# default folder is its process's working one, and a test that sets an
# app's folder in its session, where the app's own process never sees it,
# would otherwise act on real files (a drag to the trash once threw this
# tree's build/ away). A test that chose a folder itself, by chdir or cwd=,
# keeps it. Term and subprocess both come here.
STARTCWD = os.getcwd()


def sandbox(argv, own):
    """In a child about to run hibr: move to a working folder of its own
    under own, unless the suite chose one, with every argument that names
    an existing path relative to the old one made whole first."""
    if os.getcwd() != STARTCWD:
        return list(argv)
    argv = [os.path.abspath(a) if isinstance(a, str) and not os.path.isabs(a)
            and os.path.exists(a) else a for a in argv]
    cwd = os.path.join(own, "cwd")
    os.makedirs(cwd, exist_ok=True)
    os.chdir(cwd)
    os.environ["PWD"] = cwd
    return argv


import subprocess as _sp
_Popen_init = _sp.Popen.__init__


def _popen_init(self, args, *a, **k):
    """subprocess for a hibr, given no cwd: in a folder of its own, as Term."""
    a0 = args[0] if isinstance(args, (list, tuple)) and args else None
    if (k.get("cwd") is None and isinstance(a0, str)
            and os.path.basename(a0).startswith("hibr")
            and os.getcwd() == STARTCWD):
        own = os.path.join(HOME, "sub", "cwd")
        os.makedirs(own, exist_ok=True)
        args = [args[0]] + [os.path.abspath(x) if isinstance(x, str) and
                            not os.path.isabs(x) and not x.startswith("-")
                            and os.path.exists(x) else x for x in args[1:]]
        k["cwd"] = own
    _Popen_init(self, args, *a, **k)


_sp.Popen.__init__ = _popen_init
# Nor the machine's own locale (Gitea #526): the desktop reads the system's
# from /etc, and would give it to everything it starts and take its own
# language from it. A suite about it gives a file of its own.
os.environ["DT_LOCFILES"] = ""
# Nor the machine's own sound: a desktop's volume keys, its speaker and its
# mute act on whatever sound server or ALSA mixer it finds, and random
# input presses keys (Gitea #306). HIBR_SOUND=none turns the desktop's
# sound layer off; an unreachable PULSE_SERVER keeps the media module and
# pactl from finding the real server. tests/sound.py gives a session a
# server of its own.
os.environ["HIBR_SOUND"] = "none"
os.environ["PULSE_SERVER"] = "unix:/nonexistent/hibr-test"
# Nor its network: a click on the bar's network item could turn Wi-Fi off or
# leave the network the machine is on (Gitea #311). HIBR_NET=none turns the
# desktop's network layer off; tests/net.py gives a session a stand-in nmcli.
os.environ["HIBR_NET"] = "none"
# Nor its Bluetooth (Gitea #312); tests/bt.py gives its own a stand-in.
os.environ["HIBR_BT"] = "none"
# Nor its Blit: the desktop reads Blit's catalogue where one is installed,
# and this box's may be older or newer than the generated table, with its
# icons at other code points. Every session draws from wm/blit-glyphs.json,
# which tests/542-blit-glyphs.t holds to the newest Blit; a check about the
# catalogue gives DT_BLITCAT itself.
os.environ["DT_BLITCAT"] = "/nonexistent/hibr-test"
# Nor its session bus (Gitea #505): a test desktop is the tray's watcher on
# whatever bus it finds, and on this machine's own that is the name the
# person's real desktop holds. Empty is "no bus" to the dbus module, which
# then does not look in the runtime folder either; tests/traymod.py and
# sound.py give theirs a dbus-daemon of their own.
os.environ["DBUS_SESSION_BUS_ADDRESS"] = ""
# Nor the published catalogue (Gitea #653). A desktop whose hibr is newer
# than its catalogue-hibr stamp runs `catalogue update` at start
# (wm/restart.hibr) when the ledger has entries -- which every session given
# an install() has, with no stamp -- and against the live index that
# replaced the entry under test with the published one mid-session: Video
# 1.11 became 1.10 and read as a runtime bug for an afternoon. Writing the
# stamp in install() would cover only the sessions it knows the state folder
# of, and Term gives each its own; one address for the whole process tree
# covers every session, every catalogue command a suite runs and every
# helper not yet written. Port 0 is one nothing can listen on, so a fetch
# is refused at once and never leaves the machine; a test of the catalogue
# names its own server, as install() and tests/upgrade.py do.
NOCATALOGUE = "http://127.0.0.1:0/hibr-tests-name-their-own/index.json"
os.environ["HIBR_APPS_URL"] = NOCATALOGUE

# What the desktop prints, when HIBR_TESTIDLE is set, each time a frame is on
# screen and it is about to wait for input -- an OSC a terminal ignores,
# carrying how many bytes of input it has read by then.
IDLE = re.compile(rb"\x1b\]7777;idle;(\d+)(?:;(\d+))?\x07")
# And, once, that the program is a desktop at all (wm/session.hibr, before any
# app loads): its first frame is then waited for, up to FIRSTFRAME seconds,
# rather than settle's, and one that never comes fails the suite -- a slow
# build used to have its desktop driven as a plain program, onto a blank screen.
DESKTOP = b"\x1b]7777;desktop\x07"
FIRSTFRAME = 30
# Unless it then becomes a display's client (dt_holdgo), which draws none of
# its own: the held desktop's frames stay inside hold.
CLIENT = b"\x1b]7777;client\x07"

# An error the shell printed: "hibr: " and a message, then a newline. The
# console draws by moving the cursor and never sends one, so a line ending
# in a newline is never something drawn on screen. Every session is scanned
# as it closes, and report() fails a suite in which any printed one -- the
# too-many-arguments or command-not-found that used to scroll past unseen.
ERROR = re.compile(rb"(?<![\w./-])hibr: (?!(?:warning|info|debug|trace): )([^\r\n\x1b]*)\r?\n")
ERRS = []
TERMS = [0]
EXPECTED = []
# A callback that stalled the desktop (wm/budget.hibr) is a `held:` line in
# desktop.log, and a suite in which one was written fails the same way as
# one in which the shell printed an error: the line a person reads in their
# own log is the line the gate refuses. The mark is the desktop's own
# DT_HOLDMS, doubled here because a gate runs many desktops at once, and
# eight times that for the sanitizer build, which under a full gate's load
# drew the Control Panel past four times the mark. A `late:` line -- input
# that reached the screen past the same mark (wm/latency.hibr) -- fails the
# same way. A `slow:` line is advice and fails nothing.
# And a request refused (ADR 0050): a setting that is no kept setting or one an
# app's own files never name (dt_set), or a declaration an app makes for
# another's opener or verb ("refused:"). A refusal is a status a caller like
# cp_toggle does not test, so a pane whose toggle silently did nothing would
# otherwise pass; a test provoking one on purpose says expect().
# And the idle marker given past what an app's own process owed the screen
# ("test idle:", wm/rtview.hibr's dt_rvsettled): a window that never drew,
# an input never answered -- a slow app is seen, never waited out quietly.
# And a desktop that cannot listen for its apps' processes (two desktops of
# one suite process sharing a runtime folder, found by hibr-browser): every
# app it opens is left a placeholder, and that line was the only trace.
SLOWLINE = re.compile(rb" desktop: ((?:held|late|refused|test idle): [^\r\n]*"
                      rb"|app runtime: cannot listen [^\r\n]*"
                      rb"|dt_set: [^\r\n]*"
                      rb"|app runtime: [^\r\n]* set [A-Z][A-Z0-9_]*, which its own file never names)\r?\n")
os.environ.setdefault("DT_HOLDMS", str(int(300 * (8 if slow.ASAN else slow.cpu()))))
# How long an input taken may be in being shown before the line above counts it:
# by the clock, so by how much slower this box is by the clock.
os.environ.setdefault("DT_RVSHOWNMS", str(int(1000 * (4 if slow.ASAN else slow.wall()))))
# And judged by the processor the desktop itself used, not by the clock
# (wm/budget.hibr): a test checking the desktop's own wall-time rule -- the
# pause -- sets wall for its session.
os.environ.setdefault("DT_HOLDBY", "cpu")


def expect(pattern):
    """An error a test provokes on purpose -- a missing file, a bad option --
    which is therefore not one to fail the suite over. Named by what it says,
    not by which session printed it, so an unexpected error beside it still
    counts."""
    EXPECTED.append(re.compile(pattern))


# What a display asks its terminal about itself, as it arrives in the
# output: an OSC string (either ending), an APC string, and the bare
# primary device attributes request. One pattern so the scan stays a single
# pass over what has not been read yet.
QUERY = re.compile(rb"\x1b(?:\](?P<osc>[^\x07\x1b]*)(?:\x07|\x1b\\)"
                   rb"|_(?P<apc>[^\x1b]*)\x1b\\"
                   rb"|(?P<da>\[c)|(?P<kbd>\[\?u)|(?P<xtv>\[>0?q)"
                   rb"|(?P<mpix>\[\?1016\$p)|(?P<lock>\[\?7701\$p)"
                   rb"|P\+q(?P<tcap>[0-9a-fA-F]+)\x1b\\)")


class Term:
    """A pty with hibr running on it.

    A desktop tells the harness when it is idle (IDLE, above), and a Term
    that has seen it once waits for the next one after each key instead of
    sleeping for a fixed time: a key costs what drawing it costs. A key
    sent with an explicit settle still sleeps that long, for a test waiting
    on something outside the frame -- a terminal's child answering, a
    timer. Anything that never says it is idle keeps the fixed timings."""

    def __init__(self, *argv, rows=ROWS, cols=COLS, env=None, settle=0.4,
                 size=True, cellw=0, cellh=0, bg=None, pal=None, caps=None):
        self.rows, self.cols = rows, cols
        # What it runs, named on a held: or late: line it leaves, so a stall
        # in a gate says which session it came from.
        self.what = os.path.basename(argv[0]) if argv else "?"
        # What this terminal answers a colour query with, and how far the
        # output has been scanned for one. None answers nothing, as a
        # terminal that does not implement the queries does.
        self.bg = bg
        self.pal = pal or ["#000000"] * 16
        self.caps = caps
        self.asked = 0
        self.out = b""
        self.status = None
        self.exited = False
        self.idle = False
        self.sent = 0
        self.idleat = 0
        self.pid, self.fd = pty.fork()
        # A desktop sends its own stderr to desktop.log in its state folder
        # while it runs, so an error there never reaches the terminal:
        # close() reads that too.
        state = (env or {}).get("XDG_STATE_HOME") or os.path.join(
            HOME, str(self.pid), "state")
        self.log = os.path.join(state, "hibr", "desktop.log")
        if self.pid == 0:
            # Python ignores SIGPIPE and SIGXFSZ, and an ignored signal
            # survives exec and cannot be taken back by the shell it reaches
            # (POSIX; hibr keeps that rule) -- so every session ran with
            # SIGPIPE ignored, where a real desktop, started from a login
            # or by hold, has it at its default. A write to a peer that has
            # gone then killed a real desktop (Gitea #229) and no suite
            # could see it: the app runtime's socket answered a vanished
            # client with printf and passed (tests/rtchan.py, 0.99.553).
            signal.signal(signal.SIGPIPE, signal.SIG_DFL)
            signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
            # The same for what whoever started the suite ignores: a machine
            # that runs a command in the background of a script hands it INT
            # and QUIT ignored, nohup HUP, and a shell can then trap none of
            # them, where one on a real terminal can (Worca's box, 2026-12-27).
            for s in (signal.SIGHUP, signal.SIGINT, signal.SIGQUIT):
                signal.signal(s, signal.SIG_DFL)
            # A shell this suite happens to run from can itself be a hold
            # client -- inside a held desktop, in CI under one, anywhere --
            # and HIBR_HOLD is a real environment variable, inherited like
            # any other. A test's own dt_autohold sees it already set and
            # returns immediately, thinking it is already held, when the
            # session it names is nothing to do with this run at all: the
            # desktop still comes up looking entirely normal, and every
            # hold-dependent check fails confusingly far from this cause.
            os.environ.pop("HIBR_HOLD", None)
            os.environ.pop("HIBR_HOLDCOPY", None)
            # And the same for what a *desktop* exports. A suite is often
            # run from a terminal window inside a running desktop -- that is
            # how this was found, three supervisor checks failing on code
            # whose own gate had passed them hours earlier, because the
            # shell they ran from had DT_SUPERVISED=1 from the desktop it
            # was a window of. Every desktop the harness then started
            # believed it was already supervised, never started a
            # supervisor, and the check that kills one and waits for it to
            # come back waited for ever. DT_RESTORE is the same shape: a
            # restart's own snapshot path, which would make a fresh session
            # restore somebody else's windows.
            for v in ("DT_SUPERVISED", "DT_RESTORE", "DT_T0"):
                os.environ.pop(v, None)
            # A suite run from a terminal inside a Blit session inherits
            # that session's frame socket, and every desktop would then
            # send its pictures to the real Blit, and ask its performance
            # panel for status every few seconds -- frames the suite never
            # asked for. A suite that wants one gives its own stand-in.
            for v in ("BLIT_FRAME_SOCKET", "BLIT_FRAME_TOKEN"):
                os.environ.pop(v, None)
            # Who orders right-to-left text is decided from what the
            # terminal says it is (DT_BIDI=auto), so a suite run from kitty
            # would draw Arabic differently from one run anywhere else. The
            # harness says nothing, and a test that wants a terminal of its
            # own sets these itself.
            for v in ("KITTY_WINDOW_ID", "VTE_VERSION", "TERM_PROGRAM",
                      "TERM_PROGRAM_VERSION"):
                os.environ.pop(v, None)
            # The terminal the harness models is a true-colour one, and says
            # so as hibr's own terminal says it to its programs (tm_spawn):
            # TERM and COLORTERM both. A suite run from a session without
            # COLORTERM -- ssh drops it -- had the console step down to 256
            # colours and failed every true-colour check (Gitea #535). The
            # colour override goes too; a test that wants another depth sets
            # one itself.
            os.environ["TERM"] = "xterm-256color"
            os.environ["COLORTERM"] = "truecolor"
            os.environ.pop("HIBR_COLOURS", None)
            os.environ["HIBR_TESTIDLE"] = "1"
            own = os.path.join(HOME, str(os.getpid()))
            os.environ["XDG_CONFIG_HOME"] = os.path.join(own, "config")
            os.environ["XDG_STATE_HOME"] = os.path.join(own, "state")
            os.environ["XDG_DATA_HOME"] = os.path.join(own, "data")
            # A value of None *removes* the name, which is how a suite
            # says "this session has none of that" -- `env` could only
            # ever add, so a bug that needs a variable to be absent was
            # untestable here. Every suite inherits the shell it was
            # started from, and a developer's shell has OLDPWD, which is
            # exactly why nothing caught `cd` failing in a strict desktop
            # function without one (Gitea #251).
            for k, v in (env or {}).items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            # And never in the folder the suite was started from -- the
            # source tree, or anybody's home. An app's default folder is its
            # process's working one (Files opens $PWD), and a test that
            # gives the folder through an app's global in the session --
            # which never reaches the app's own process (ADR 0050) -- got a
            # window on this tree: a drag to the trash threw build/ away.
            # A folder of the session's own is the guard for every test
            # that forgets; one that chose a folder itself (media.py,
            # zygote.py chdir first) keeps it.
            hb = os.path.abspath(HIBR)
            argv = sandbox(argv, own)
            os.execv(hb, ["hibr"] + [str(a) for a in argv])
        if size:
            self.resize(rows, cols, cellw, cellh)
        if settle:
            if self.until_idle(settle + 0.4):
                self.idle = True
            elif DESKTOP in self.out:
                end, gone = time.time() + FIRSTFRAME, False
                while time.time() < end and not self.idled() and CLIENT not in self.out:
                    if not select.select([self.fd], [], [], 0.05)[0]:
                        continue
                    try:
                        d = os.read(self.fd, 65536)
                    except OSError:
                        d = b""
                    if not d:
                        gone = True
                        break
                    self.out += d
                    self.answer()
                if self.idled():
                    self.idle = True
                elif not gone and CLIENT not in self.out:
                    at = [f for f in traceback.extract_stack() if not f.filename.endswith("screen.py")]
                    ERRS.append("a desktop that drew no first frame in %d s (in the session %s, started at %s:%s)"
                                % (FIRSTFRAME, self.what, os.path.basename(at[-1].filename) if at else "?",
                                   at[-1].lineno if at else "?"))
            else:
                self.collect(0.05)
        # A held desktop says nothing of when it is done: on a slow box its
        # first screen is waited for until nothing more comes.
        if slow.BOX > 1 and settle >= 0.5 and not self.idle:
            self.calm(8)

    def calm(self, most=3.0, quiet=0.4):
        """Collect until nothing has come for a moment, at most so long."""
        end = time.time() + most
        while time.time() < end:
            n = len(self.out)
            self.collect(quiet)
            if len(self.out) == n and n:
                break
        return self

    def resize(self, rows, cols, cellw=0, cellh=0):
        """Set the pty's size, and with cellw/cellh the pixel size a cell
        has -- what a terminal fills in ws_xpixel/ws_ypixel and what the
        console needs before it will draw a picture as pixels rather than as
        half blocks. Zero says nothing, as an ordinary pty does."""
        self.rows, self.cols = rows, cols
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ,
                    struct.pack("HHHH", rows, cols, cols * cellw, rows * cellh))

    def answer(self):
        """Answer the queries a display asks about its terminal, if this
        Term was told what to answer -- the colours with `bg` and `pal`
        (OSC 11 and OSC 4, in the `rgb:RRRR/GGGG/BBBB` form xterm replies
        with) and what it can draw with `caps` (the kitty graphics
        protocol's own `a=q`, answered `OK`, and primary device attributes,
        whose parameters carry 4 for sixel). "kbd" among the caps answers
        the kitty keyboard protocol's query, `CSI ? u`, with no flags set
        (Gitea #326); every other Term answers it nothing, as a terminal
        without the protocol does. "deccra" adds feature 28, the rectangle
        copy, to the device attributes (Gitea #337). "mpix" answers the
        mode request for 1016, SGR-Pixels, as a terminal that knows it does
        (Gitea #370); every other Term says nothing, so the device
        attributes after it make it a no. "lock" answers the one for 7701,
        Blit's pointer lock, the same way (Gitea #379).

        A real terminal answers all of these; nothing in the model did, so
        a display could ask and never hear, which is indistinguishable
        from a terminal that does not answer (Gitea #215, #216) -- and
        `caps=[]` is how a suite says "a terminal that answers, and draws
        neither", which is a different thing again from `caps=None`,
        "a terminal that says nothing at all". Each query is answered
        once: the scan carries on from where it left off."""
        if self.bg is None and self.caps is None:
            return
        while True:
            m = QUERY.search(self.out, self.asked)
            if not m:
                return
            self.asked = m.end()
            if m.group("apc") is not None:
                a = m.group("apc").decode("latin1")
                if self.caps is not None and "kitty" in self.caps:
                    if "a=q" in a:
                        os.write(self.fd, b"\x1b_Gi=4201;OK\x1b\\")
                    # The edit probe (Gitea #404): a one-pixel picture sent,
                    # then edited in place -- "kedit" among the caps is a
                    # terminal that takes a=f,r=1, as Blit 0.3.1 does; any
                    # other kitty refuses the edit, as an older Blit did.
                    elif "a=t" in a and "i=4202" in a:
                        os.write(self.fd, b"\x1b_Gi=4202;OK\x1b\\")
                    elif "a=f" in a and "i=4202" in a:
                        os.write(self.fd, b"\x1b_Gi=4202;OK\x1b\\" if "kedit" in self.caps
                                 else b"\x1b_Gi=4202;EINVAL:unsupported\x1b\\")
                continue
            if m.group("xtv") is not None:
                # XTVERSION, as one of hibr's own emulators answers it:
                # "hterm" an old one that ignores a rectangle copy, "hcopy"
                # one that applies it (Gitea #337). A real terminal's answer
                # names itself, so the rest answer nothing.
                if self.caps is not None and "blit" in self.caps:
                    os.write(self.fd, b"\x1bP>|Blit(0.3.44)\x1b\\")
                elif self.caps is not None and "hcopy" in self.caps:
                    os.write(self.fd, b"\x1bP>|hibr-term 0.25 deccra\x1b\\")
                elif self.caps is not None and "hterm" in self.caps:
                    os.write(self.fd, b"\x1bP>|hibr-term 0.24\x1b\\")
                continue
            if m.group("mpix") is not None:
                if self.caps is not None and "mpix" in self.caps:
                    os.write(self.fd, b"\x1b[?1016;2$y")
                continue
            # Blit's pointer lock (Gitea #379): "lock" answers the mode
            # request for 7701 as Blit does with nothing held; every other
            # Term says nothing, as a terminal without it does.
            if m.group("lock") is not None:
                if self.caps is not None and "lock" in self.caps:
                    os.write(self.fd, b"\x1b[?7701;2$y")
                continue
            if m.group("kbd") is not None:
                if self.caps is not None and "kbd" in self.caps:
                    os.write(self.fd, b"\x1b[?0u")
                continue
            if m.group("da") is not None:
                if self.caps is not None:
                    # Feature 28 is the rectangle copy, DECCRA (Gitea #337).
                    f = b"62" + (b";4" if "sixel" in self.caps else b"") + \
                        b";22" + (b";28" if "deccra" in self.caps else b"")
                    os.write(self.fd, b"\x1b[?" + f + b"c")
                continue
            # XTGETTCAP (Gitea #353): "bce" a terminal whose erase paints the
            # pen's background, "rep" one that repeats a character, "rgb" one
            # that takes 24-bit colour, "colors=N" how many it has. "fnt"
            # one that selects faces (Blit ADR 0243), and "fnt=LIST" one that
            # also lists them, `1:hack,2:ibm-3270` as Blit says it. A Term
            # with caps answers the rest no; one without says nothing.
            if m.group("tcap") is not None:
                if self.caps is None:
                    continue
                nm = bytes.fromhex(m.group("tcap").decode()).decode()
                want = {"bce": "bce", "rep": "rep", "RGB": "rgb", "Tc": "rgb"}
                if nm in want and want[nm] in self.caps:
                    os.write(self.fd, b"\x1bP1+r" + m.group("tcap") + b"\x1b\\")
                elif nm == "Fnt" and any(c == "fnt" or c.startswith("fnt=")
                                         for c in self.caps):
                    os.write(self.fd, b"\x1bP1+r" + m.group("tcap") + b"\x1b\\")
                elif nm == "Fnts" and any(c.startswith("fnt=")
                                          for c in self.caps):
                    v = [c[4:] for c in self.caps if c.startswith("fnt=")][0]
                    os.write(self.fd, b"\x1bP1+r" + m.group("tcap") + b"="
                             + v.encode().hex().encode() + b"\x1b\\")
                elif nm == "colors" and any(c.startswith("colors=")
                                            for c in self.caps):
                    v = [c[7:] for c in self.caps if c.startswith("colors=")][0]
                    os.write(self.fd, b"\x1bP1+r" + m.group("tcap") + b"="
                             + v.encode().hex().encode() + b"\x1b\\")
                else:
                    os.write(self.fd, b"\x1bP0+r" + m.group("tcap") + b"\x1b\\")
                continue
            # OSC 22's query (Gitea #373): "ptr" is a terminal that can
            # hide its pointer and answers `?none` with 1, "ptrno" one that
            # knows pointer shapes and cannot; any other says nothing, as a
            # terminal without OSC 22 does.
            if m.group("osc").startswith(b"22;?"):
                if self.caps is not None and "ptr" in self.caps:
                    os.write(self.fd, b"\x1b]22;1\x1b\\")
                elif self.caps is not None and "ptrno" in self.caps:
                    os.write(self.fd, b"\x1b]22;0\x1b\\")
                continue
            if self.bg is None:
                continue
            a = m.group("osc").decode("latin1").split(";")
            if len(a) == 2 and a[0] == "11" and a[1] == "?":
                self.reply(11, None, self.bg)
            elif len(a) == 3 and a[0] == "4" and a[2] == "?" \
                    and a[1].isdigit():
                n = int(a[1])
                self.reply(4, n, self.pal[n] if n < len(self.pal)
                           else "#000000")

    def reply(self, which, idx, colour):
        """One colour answer, written back as the terminal would."""
        r, g, b = (int(colour[1 + 2 * i:3 + 2 * i], 16) for i in range(3))
        s = "\x1b]%d;" % which
        if idx is not None:
            s += "%d;" % idx
        s += "rgb:%02x%02x/%02x%02x/%02x%02x\x1b\\" % (r, r, g, g, b, b)
        os.write(self.fd, s.encode())

    def collect(self, t=0.3):
        # Waits at most what is left of t: a fixed 0.05 made every short
        # poll sleep 50 ms when nothing was ready, which read as a 52 ms
        # floor under every latency measured through this (Gitea #498).
        end = time.time() + t
        while time.time() < end:
            if not select.select([self.fd], [], [],
                                 max(0.0, min(0.05, end - time.time())))[0]:
                continue
            try:
                d = os.read(self.fd, 65536)
            except OSError:
                return self
            if not d:
                return self
            self.out += d
            self.answer()
        return self

    def idled(self):
        """Whether the desktop has said it is idle with everything sent so
        far read -- the frame after the last key is on screen."""
        m = None
        for m in IDLE.finditer(self.out, self.idleat):
            pass
        if m is None:
            return False
        self.idleat = m.start()
        return int(m.group(1)) >= self.sent

    def frames(self):
        """How many frames the desktop has drawn, by its last idle marker."""
        m = None
        for m in IDLE.finditer(self.out):
            pass
        return int(m.group(2)) if m and m.group(2) else 0

    def until(self, cond, tries=40, step=0.1):
        """Collect until the screen satisfies cond, and answer that screen.

        `keys` waits for the idle marker of the bytes it sent, so a key is
        never early -- but what a key *causes* can be: a dialog opening, a
        folder listed, a preview drawn and a window retitled all happen
        after that marker. Padding with a fixed pause instead is what made
        four of Write's file-dialog checks fail under a release gate that
        ran eighty pty sessions at once and pass every time alone (Gitea
        #163). Wait for the thing: text, or a function given the screen.
        """
        sc = self.screen()
        for _ in range(int(tries * slow.BOX)):
            if (cond(sc) if callable(cond) else sc.find(cond) is not None):
                return sc
            self.collect(step)
            sc = self.screen()
        return sc

    def until_idle(self, timeout=5.0):
        """Collect until idled(), the process exits, or timeout; whether it
        became idle."""
        end = time.time() + timeout
        while time.time() < end:
            if self.idled():
                return True
            if not select.select([self.fd], [], [], 0.02)[0]:
                continue
            try:
                d = os.read(self.fd, 65536)
            except OSError:
                return False
            if not d:
                return False
            self.out += d
            self.answer()
        return self.idled()

    def send(self, data, settle=None, collect=None):
        if isinstance(data, str):
            data = data.encode()
        os.write(self.fd, data)
        self.sent += len(data)
        if self.idle and settle is None and collect is None:
            self.until_idle()
            return self
        if settle is None:
            settle = 0.25
        if collect is None:
            collect = 0.2
        if settle:
            time.sleep(settle)
        if collect:
            self.collect(collect)
        # On a slow box the time given may not have been enough for what the
        # key did: wait for the desktop to say it is done, two seconds more.
        # Not where next to none was given: what follows is timed from the key,
        # or asks again until it has its answer.
        if slow.BOX > 1 and self.idle and settle + collect > 0.2:
            self.until_idle(2)
        elif slow.BOX > 1 and settle + collect > 0.2:
            self.calm()
        return self

    def keys(self, ks, settle=None, collect=None):
        """Send each key; a number among them is a pause of that many
        seconds, output collected meanwhile -- for a game or a clock, which
        moves on time passing rather than on keys.

        A *callable* among them is given the screen as it stands and
        answers the bytes to send, which is how a click lands on a glyph
        rather than on a column somebody worked out while writing the
        test: `lambda s: press(*s.find("widget"))`. The same lesson as
        tests/web.py's own tab close, where a title two characters short
        moved the box and the click reached nothing."""
        for k in ks:
            if isinstance(k, (int, float)):
                self.collect(k)
            elif callable(k):
                self.send(k(self.screen()), settle, collect)
            else:
                self.send(k, settle, collect)
        return self

    def signal(self, sig=signal.SIGINT):
        os.kill(self.pid, sig)
        return self

    def quit(self, key=b"q", wait=1.2):
        """Ask it to stop, then wait for it to -- no longer than it takes."""
        if key is not None:
            try:
                os.write(self.fd, key)
            except OSError:
                pass
        return self.wait(wait)

    def close(self):
        """Tear down, recording whether it had already exited on its own,
        and any error the shell printed while it ran."""
        if not getattr(self, "scanned", False):
            self.scanned = True
            TERMS[0] += 1
            text = self.out
            try:
                text += b"\n" + open(self.log, "rb").read()
            except OSError:
                pass
            for m in ERROR.finditer(text):
                e = m.group(1).decode("utf8", "replace")
                if not any(x.search(e) for x in EXPECTED):
                    ERRS.append(e)
            try:
                lt = open(self.log, "rb").read()
            except OSError:
                lt = b""
            for m in SLOWLINE.finditer(lt):
                e = m.group(1).decode("utf8", "replace")
                if not any(x.search(e) for x in EXPECTED):
                    ERRS.append("%s (in the session %s)" % (e, self.what))
        if self.status is None:
            try:
                pid, st = os.waitpid(self.pid, os.WNOHANG)
                self.exited = pid == self.pid
                if self.exited:
                    self.status = st
            except ChildProcessError:
                self.exited = True
                self.status = 0
        if not self.exited:
            try:
                os.kill(self.pid, signal.SIGKILL)
                self.status = os.waitpid(self.pid, 0)[1]
            except (ProcessLookupError, ChildProcessError):
                self.status = 0
        try:
            os.close(self.fd)
        except OSError:
            pass
        return self

    def wait(self, timeout=2.0):
        """Collect until it exits or the time is up."""
        end = time.time() + timeout
        while time.time() < end:
            self.collect(0.02)
            try:
                pid, st = os.waitpid(self.pid, os.WNOHANG)
            except ChildProcessError:
                self.exited, self.status = True, 0
                break
            if pid == self.pid:
                self.exited, self.status = True, st
                break
        return self.close()

    @property
    def raw(self):
        return self.out

    @property
    def text(self):
        return self.out.decode("utf8", "replace")

    def screen(self, rows=None, cols=None):
        """The screen as it stands. What was read up to the last frame's end
        is kept and gone on from, so looking often at a long session costs
        what is new and not all of it again."""
        rows, cols = rows or self.rows, cols or self.cols
        bce = bool(self.caps and "bce" in self.caps)
        key, at, tail, sc = getattr(self, "_kept", (None, 0, b"", None))
        if key != (rows, cols, bce) or self.out[max(0, at - 64):at] != tail:
            at, sc = 0, Screen(rows, cols, bce=bce)
        end = at
        for m in IDLE.finditer(self.out, at):
            end = m.end()
        if end > at:
            sc.feed(self.out[at:end].decode("utf8", "replace"))
        self._kept = ((rows, cols, bce), end, self.out[max(0, end - 64):end], sc)
        return sc.fork().feed(self.out[end:].decode("utf8", "replace"))


def conftext(path):
    """A saved desktop.json as one line a value, NAME=value, for a check to
    look for; empty when nothing was saved."""
    if not os.path.exists(path):
        return ""
    j = json.load(open(path))
    out = ["%s=%s" % kv for kv in j.get("settings", {}).items()]
    for key, name in (("keys", "DT_KEYS"), ("appkeys", "DT_APPKEY"),
                      ("akeys", "DT_AKEY"), ("noteapps", "DT_NOTEAPP")):
        out += ['%s["%s"]=%s' % (name, k, v) for k, v in j.get(key, {}).items()]
    out += ["dt_iconpos %s %s" % kv for kv in j.get("icons", {}).items()]
    return "\n".join(out) + "\n"


def load(*mods):
    """The `mod load` prefix for a -c command, from module names or paths --
    and `q` as the desktop's quit key, which it has none of by default
    since 0.73, so Term.quit can end a desktop session the way it always
    has. It is set before the window manager is sourced, which keeps any
    key a session has already set."""
    # And the Control Strip shown, which a desktop is not by default since
    # Gitea #393: the suites were written against a strip that showed, and
    # the checks of the default unset this themselves.
    # And F10 opens the menu bar, as it did by default until 0.99.613 and as
    # a hundred checks reach it; the checks of the default unset it.
    out = ['declare -gA DT_KEYS; DT_KEYS["quit"]=q; DT_KEYS["menu"]="super f10 escape"; CS_SHOW="${CS_SHOW-1}"']
    for m in mods:
        out.append("mod load %s"
                   % tree(m if "/" in m else "build/mods/%s.so" % m))
    return "; ".join(out) + "; "


def press(row, col, button=0):
    return b"\x1b[<%d;%d;%dM" % (button, col + 1, row + 1)


def release(row, col, button=0):
    return b"\x1b[<%d;%d;%dm" % (button, col + 1, row + 1)


def drag(row, col, button=0):
    return b"\x1b[<%d;%d;%dM" % (32 + button, col + 1, row + 1)


def wheel(row, col, up=True, side="", shift=False):
    """A wheel report. 64 is up and 65 down; 66 and 67 are a wheel that
    tilts or a trackpad's horizontal swipe, and bit 2 is shift held, which
    the desktop reads as sideways as well."""
    b = 64 if up else 65
    if side:
        b = 66 if side == "left" else 67
    if shift:
        b |= 4
    return b"\x1b[<%d;%d;%dM" % (b, col + 1, row + 1)


class Panel:
    """A Control Panel window on a Term, read and driven as a person does:
    its pane list at the left of the divider, the pane's rows at the right,
    each row a label and, two spaces or more after it, a value. r, c, h
    and w are the window's place and size on the screen, its frame
    included. Every wait is a condition, bounded by secs (four times that
    under the sanitizers), never a fixed pause.

        p = Panel(t, 2, 2, 22, 70)
        p.pane("Appearance"); p.choose("Glyphs", "ascii"); p.val("Glyphs")

    The suites' pane checks and Blit's hosted-pane gate drive panes the
    same way through it."""

    SLOW = slow.by(4)

    def __init__(self, t, r, c, h, w):
        self.t, self.r, self.c, self.h, self.w = t, r, c, h, w

    @staticmethod
    def div(line, start=0, last=False):
        """Where the divider or the frame's side is in line, from start --
        the last one with last: drawn │, or | in the ascii glyph set; -1
        where there is none."""
        f = [line.rfind(x) if last else line.find(x, start) for x in "│|"]
        f = [i for i in f if i >= start]
        return (max(f) if last else min(f)) if f else -1

    # -- reading ------------------------------------------------------------
    def sc(self):
        return self.t.screen()

    def text(self):
        return self.sc().text()

    def body(self):
        """The pane side of the window, a string a screen row, from the
        divider to the frame: [(row, text)]."""
        sc, out = self.sc(), []
        for r in range(self.r + 1, self.r + self.h - 1):
            line = sc.row(r)[self.c:self.c + self.w]
            i = self.div(line, 1)
            if i < 0:
                continue
            j = self.div(line, 1, True)
            out.append((r, line[i + 1:j] if j > i else line[i + 1:]))
        return out

    def listside(self):
        """The pane list's side, a string a screen row: [(row, text)]."""
        sc, out = self.sc(), []
        for r in range(self.r + 1, self.r + self.h - 1):
            line = sc.row(r)[self.c:self.c + self.w]
            i = self.div(line, 1)
            out.append((r, line[1:i] if i > 0 else ""))
        return out

    def rows(self):
        """Each pane row shown: (screen row, label, value), split where two
        or more spaces part the label from what follows it."""
        out = []
        for r, s in self.body():
            s = s.rstrip()
            if not s.strip():
                continue
            parts = re.split(r"\s{2,}", s.strip(), maxsplit=1)
            # A value ends where another window's frame covers the row.
            v = re.split(r"[└┘┌┐├┤]", parts[1])[0].rstrip() if len(parts) > 1 else ""
            # And where the pane's own scroll bar runs down its right edge,
            # a pane taller than its window: its track or its thumb is not
            # part of the value ('1-64 of 156 │' is '1-64 of 156').
            v = re.sub(r"\s+[│█]$", "", v)
            out.append((r, parts[0], v))
        return out

    def row(self, label, prefix=False):
        """The row labelled label, as rows() has it, or None."""
        for r, l, v in self.rows():
            if l == label or (prefix and l.startswith(label)):
                return r, l, v
        return None

    def val(self, label, prefix=False):
        """What the row labelled label shows, or None."""
        x = self.row(label, prefix)
        return x[2] if x else None

    def labelcol(self, label, r):
        """The column label starts at on screen row r, in the pane's side."""
        line = self.sc().row(r)
        div = self.div(line, self.c + 1)
        return max(line.find(label, div + 1), 0)

    def selected(self, r, label, sc=None):
        """Whether the row at r is the selected one: its label lit."""
        sc = sc or self.sc()
        line = sc.row(r)
        div = self.div(line, self.c + 1)
        c = line.find(label, div + 1)
        return c > div + 1 and sc.style(r, c)["bg"] != sc.style(r, div + 1)["bg"]

    def lit(self):
        """The label of the selected row, or None."""
        sc = self.sc()
        for r, l, v in self.rows():
            if self.selected(r, l, sc):
                return l
        return None

    # -- waiting ------------------------------------------------------------
    def wait(self, cond, secs=8):
        """Read the screen until cond() holds; whether it did."""
        end = time.time() + secs * self.SLOW
        while time.time() < end:
            self.t.collect(0.1)
            try:
                if cond():
                    return True
            except Exception:
                pass
        try:
            return bool(cond())
        except Exception:
            return False

    def shows(self, text, secs=8):
        return self.wait(lambda: text in self.text(), secs)

    # -- driving ------------------------------------------------------------
    def key(self, *ks):
        for k in ks:
            self.t.send(k if isinstance(k, bytes) else k.encode())

    def click(self, r, c):
        self.t.send(press(r, c), settle=0.05, collect=0.05)
        self.t.send(release(r, c), settle=0.05, collect=0.05)

    def pane(self, title):
        """Show the pane titled title: a click on its name in the list.
        Status: whether the list has it."""
        for r, s in self.listside():
            if s.strip().endswith(title) and title in s:
                self.click(r, self.c + 1 + s.find(title))
                return True
        return False

    def focus(self):
        """The keyboard in the pane's rows: a click on a heading of them,
        which selects nothing and works nothing, or on its first row."""
        for r, s in self.body():
            if s.startswith(" ") and not s.startswith("  ") and s.strip():
                self.click(r, self.labelcol(s.strip(), r))
                return
        rs = self.rows()
        if rs:
            self.click(rs[0][0], self.labelcol(rs[0][1], rs[0][0]))

    def find(self, label, prefix=False, limit=400):
        """The row labelled label, scrolled into view: the arrows walk the
        pane's rows (they wrap) until it is on screen; None if never."""
        if self.wait(lambda: self.row(label, prefix), 1.5):
            return self.row(label, prefix)
        self.focus()
        for _ in range(limit):
            self.key(b"\x1b[B")
            x = self.row(label, prefix)
            if x:
                return x
        return None

    def select(self, label, prefix=False):
        """The row selected with a click -- one click only where it is not
        selected already, since a click on the selected row works it.
        Answers its screen row, or None when there is no such row."""
        x = self.find(label, prefix)
        if x is None:
            return None
        r, l, v = x
        if not self.selected(r, l):
            self.click(r, self.labelcol(l, r))
            self.wait(lambda: self.selected(r, l), 2)
        return r

    def act(self, label, prefix=False):
        """A row worked as a person works it: selected, then Enter."""
        if self.select(label, prefix) is None:
            return False
        self.key(b"\r")
        return True

    def step(self, label, n, prefix=False):
        """A row stepped n times with the arrows: right up, left down."""
        if self.select(label, prefix) is None:
            return False
        k = b"\x1b[C" if n > 0 else b"\x1b[D"
        for _ in range(abs(n)):
            self.key(k)
        return True

    def slider(self, label, prefix=False):
        """Where the slider on label's row is: (row, first column, cells),
        or None."""
        x = self.find(label, prefix)
        if x is None:
            return None
        m = None
        for m in re.finditer("[━─●]{5,}", self.sc().row(x[0])):
            pass
        return (x[0], m.start(), m.end() - m.start()) if m else None

    def slide(self, label, k, prefix=False, hold=False):
        """A press on the k-th cell of the slider (released, unless hold);
        its (row, column), or None."""
        x = self.slider(label, prefix)
        if x is None:
            return None
        r, c, n = x
        self.t.send(press(r, c + k), settle=0.05, collect=0.05)
        if not hold:
            self.t.send(release(r, c + k), settle=0.05, collect=0.05)
        return r, c

    def valcol(self, r, label, value):
        """The column the value of the row labelled label starts at on
        screen row r: its first word, looked for after the label -- the
        label may hold the same word ("Caps Lock Key Is" and "Caps Lock",
        "Currency" and "C") -- or -1."""
        if not value.split():
            return -1
        line = self.sc().row(r)
        return line.find(value.split()[0], self.labelcol(label, r) + len(label))

    def listed(self, r, c0):
        """The items of a dropdown list open beside row r, whose value starts
        at column c0, the run of them nearest the row: [(row, text,
        ticked)]. Each item is a tick cell -- the value in force ticked, the
        rest blank -- a blank, and its text; where the tick is, is read from
        the list rather than assumed (listcol)."""
        return self._listrun(r, c0)[1]

    def listcol(self, r, c0):
        """The column a list open beside row r has its items' text at, as
        listed() read it, or -1 while there is none."""
        return self._listrun(r, c0)[0]

    def _listrun(self, r, c0):
        """(text column, items) of the list open beside row r. The desktop
        draws two shapes, told apart by what is on the screen: inline,
        under or over the row with no box, its ticks in the value's own
        column and the text two after it; and boxed -- a list too long for
        the space beside the row, as tall as the screen and drawn across
        it -- its text in the value's column, the ticks two before, each
        item a line of the box, blanks to its right side, the same column
        all down. The bar's row (the first) is never a list's."""
        sc = self.sc()
        rows = range(1, sc.rows)

        def nearest(runs):
            def far(run):
                return 0 if run[0][0] <= r <= run[-1][0] else min(abs(run[0][0] - r), abs(run[-1][0] - r))
            return min(runs, key=far, default=[])

        # Inline: the tick in c0, which on the row itself is the value's
        # first letter, never a tick.
        runs, cur = [], []
        for y in rows:
            m = re.match(r"([✓ ]) (\S(?:\S| (?=\S))*)", sc.row(y)[c0:]) if y != r else None
            if m:
                cur.append((y, m.group(2), m.group(1) == "✓"))
            elif cur:
                runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        run = nearest(runs)
        if run:
            return c0 + 2, run
        # Boxed: the tick two before c0, and the box's right side.
        if c0 < 2:
            return -1, []
        runs, cur, edge = [], [], None
        for y in rows:
            m = re.match(r"([✓ ]) (\S(?:\S| (?=\S))*) *([│█▐┃])", sc.row(y)[c0 - 2:])
            e = c0 - 2 + m.end(3) if m else None
            if m and (not cur or e == edge):
                cur.append((y, m.group(2), m.group(1) == "✓"))
                edge = e
                continue
            if cur:
                runs.append(cur)
                cur = []
            if m:
                cur, edge = [(y, m.group(2), m.group(1) == "✓")], e
        if cur:
            runs.append(cur)
        run = nearest(runs)
        return (c0 if run else -1), run

    def walk(self, r, c0, want=None, limit=500):
        """A list open beside row r walked with Down until want is shown
        (its row then) or the list stops moving; without want, every item
        it offers, in order. A list longer than the screen shows a part
        of itself at a time, and Down past its last row scrolls it."""
        seen, still, last = [], 0, None
        for _ in range(limit):
            items = self.listed(r, c0)
            for y, t, _ in items:
                if want is not None and t == want:
                    return y
                if t not in seen:
                    seen.append(t)
            texts = [t for _, t, _ in items]
            still = still + 1 if texts == last else 0
            if still > len(texts) + 1:
                break
            last = texts
            self.key(b"\x1b[B")
        return None if want is not None else seen

    def opened(self, label, prefix=False):
        """A dropdown row's list opened with Enter: (row, the column its
        items' text starts at -- the value's), or None."""
        x = self.find(label, prefix)
        if x is None or self.valcol(x[0], x[1], x[2]) < 0:
            return None
        r = self.select(label, prefix)
        before = self.valcol(*self.find(label, prefix))
        self.key(b"\r")

        # Two columns, because each is wrong in one case. The column read
        # with the list open follows a pane that lays its rows out again
        # once its values load (the sanitizer build's list was a column
        # left of the one read before the Enter); but a list drawn across
        # its own row covers the value, and reading the row then takes a
        # list item for it (Blit's layout list put "Bambara" there). The
        # column the list is actually found at is the answer.
        got = []

        def at():
            y = self.row(label, prefix)
            now = self.valcol(y[0], y[1], y[2]) if y else -1
            for c in (now, before):
                if c >= 0 and self.listed(r, c):
                    got[:] = [c]
                    return True
            return False
        if not self.wait(at, 3):
            self.key(b"\x1b")
            return None
        return r, got[0]

    def choose(self, label, value, prefix=False):
        """A dropdown row set as a person sets it: its list opened with
        Enter under the value, walked down to the value where the list is
        longer than the screen, and the value clicked. Status: whether
        the list offered it."""
        o = self.opened(label, prefix)
        if o is None:
            return False
        y = self.walk(o[0], o[1], value)
        if y is None:
            self.key(b"\x1b")
            return False
        self.click(y, self.listcol(o[0], o[1]))
        return True

    def offered(self, label, prefix=False):
        """What a dropdown row's list offers, all of it, walked where it
        is longer than the screen, then closed."""
        o = self.opened(label, prefix)
        if o is None:
            return []
        out = self.walk(o[0], o[1])
        self.key(b"\x1b")
        return out

    def ask(self, value, title=None, secs=5):
        """Answer the desktop's one-line question (dt_ask): its field
        emptied, value typed and accepted with Enter. With title, the
        question's window is waited for first. Status: whether it was
        there to answer."""
        if title is not None and not self.shows(title, secs):
            return False
        self.key(b"\x1b[F", b"\x15")
        if value:
            self.t.send(value.encode(), settle=0.1, collect=0.1)
        self.key(b"\r")
        return True

    def dump(self):
        """The screen and the end of the session's desktop.log, for a
        check that fails."""
        try:
            lg = open(self.t.log, errors="replace").read()[-4000:]
        except (OSError, AttributeError):
            lg = ""
        return "%s\n--- desktop.log ---\n%s" % (self.sc().dump(), lg)

    def button(self, label, secs=4):
        """Click a dialog's button by its label, drawn " Label " or
        "[Label]" (widgets/button.hibr): the lowest one on the screen,
        since a dialog's buttons are its last row. Status: whether one
        was there."""
        def where():
            sc = self.sc()
            for r in range(sc.rows - 1, -1, -1):
                line = "".join(sc.g[r])
                for f in ("[%s]" % label, " %s " % label):
                    i = line.find(f)
                    if i >= 0:
                        return r, sc.col(r, i) + 1
            return None
        if not self.wait(lambda: where() is not None, secs):
            return False
        r, c = where()
        self.click(r, c)
        return True


RAN = [0]


def check(name, ok, show=None):
    RAN[0] += 1
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        FAIL.append(name)
        if show is not None and os.environ.get("V"):
            print(show.dump() if hasattr(show, "dump") else show)
    return ok


def report(total=None):
    """Say how it went. total is how many checks the suite meant to make;
    a suite that made a different number -- one skipped by an exception
    caught somewhere, or added without the plan being raised -- fails
    rather than reporting a count it did not earn."""
    if TERMS[0]:
        check("no session printed a shell error", not ERRS,
              "\n".join(dict.fromkeys(ERRS)))
        if ERRS:
            print("\n".join("  " + e for e in dict.fromkeys(ERRS)))
    print()
    print("%d passed, %d failed" % (RAN[0] - len(FAIL), len(FAIL)))
    if total is not None and RAN[0] != total:
        print("planned %d checks, made %d" % (total, RAN[0]))
        sys.exit(1)
    sys.exit(1 if FAIL else 0)


def _prof():
    """HIBR_TESTPROF=FILE: every outermost wait a suite asks of a Term is a
    line in FILE -- what, seconds, whether it ran to its deadline, and the
    suite line that asked -- so the time a gate spends waiting can be
    ranked by call site rather than guessed (tools/testprof.py sums it)."""
    out = os.environ.get("HIBR_TESTPROF")
    if not out:
        return
    here = os.path.abspath(__file__)
    depth = [0]

    def site():
        f = sys._getframe(2)
        while f and os.path.abspath(f.f_code.co_filename) == here:
            f = f.f_back
        if not f:
            return "?"
        return "%s:%d %s" % (os.path.basename(f.f_code.co_filename),
                             f.f_lineno, f.f_code.co_name)

    def wrap(name, full):
        real = getattr(Term, name)

        def run(self, *a, **k):
            depth[0] += 1
            t = time.time()
            try:
                return real(self, *a, **k)
            finally:
                depth[0] -= 1
                if depth[0] == 0:
                    took = time.time() - t
                    lim = full(a, k)
                    ran = "full" if lim and took >= lim * 0.9 else "-"
                    fd = os.open(out, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
                    os.write(fd, ("%s\t%.3f\t%s\t%s\n" % (name, took, ran, site())).encode())
                    os.close(fd)
        setattr(Term, name, run)

    def arg(i, key, dflt):
        return lambda a, k: k.get(key, a[i] if len(a) > i else dflt)
    wrap("__init__", lambda a, k: None)
    wrap("send", lambda a, k: None)
    wrap("collect", arg(0, "t", 0.3))
    wrap("until", lambda a, k: arg(1, "tries", 40)(a, k) * arg(2, "step", 0.1)(a, k))
    wrap("until_idle", arg(0, "timeout", 5.0))
    wrap("wait", arg(0, "timeout", 2.0))
    wrap("quit", arg(1, "wait", 1.2))


_prof()


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        sys.exit(0)
    t = Term(*a, settle=0.9)
    t.collect(0.6)
    t.quit()
    print(t.screen().dump())
