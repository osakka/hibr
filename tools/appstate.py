#!/usr/bin/env python3
"""The platform's own variables installables read or write (ADR 0050): every
global the platform declares -- wm/, the widgets, the `# platform:` files --
and, for each, how many installables read it and how many write it. What a
process of its own may still see is decided from this: a mirror the desktop
pushes, the app's own copy, or refused.

  python3 tools/appstate.py [--write] [--back] [--writes] [--shared]
      # --write puts docs/adr/0050-state.tsv and programs/desktop/mirrors.hibr;
      # --back lists what an installable reads back after changing it;
      # --writes the desktop names installables write today

Read from the text, not run: a name counts as written where it is assigned
(NAME=, NAME[...]=, NAME+=, declare/read/unset of it) and as read where it is
expanded (${NAME, $NAME, ${!NAME, ${#NAME, or NAME[...] read in arithmetic);
a top-level `declare -A` counts as the platform's, `-g` or not. Approximate by design -- a word, not a parse -- and
said so in the table's header.
"""
import collections, glob, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
APPS = os.environ.get("HIBR_APPS", os.path.expanduser("~/hibr-apps"))
OUT = os.path.join(ROOT, "docs", "adr", "0050-state.tsv")
MIRRORS = os.path.join(ROOT, "programs", "desktop", "mirrors.hibr")
# The doors an app's own process is sent through today; the rest are
# declared as their slices land.
DESK = os.path.join(ROOT, "programs/desktop")


def plat(f):
    try:
        return any(l.startswith("# platform:") for l in open(f, errors="replace"))
    except OSError:
        return False


def platfiles():
    fs = glob.glob(os.path.join(DESK, "wm/*.hibr")) + glob.glob(os.path.join(DESK, "widgets/*.hibr"))
    for d in ("apps", "system", "control-panel", "control-strip", "menubar", "savers"):
        fs += [f for f in glob.glob(os.path.join(DESK, d, "**", "*.hibr"), recursive=True) if plat(f)]
    fs.append(os.path.join(DESK, "desktop.hibr"))
    return fs


def installables():
    fs = set(glob.glob(os.path.join(APPS, "bundles", "**", "*.hibr"), recursive=True))
    for d in ("apps", "system", "control-panel", "control-strip", "menubar", "savers"):
        fs |= set(glob.glob(os.path.join(DESK, d, "**", "*.hibr"), recursive=True))
    return sorted(f for f in fs if not plat(f))


DECL = re.compile(r"^\s*(?:declare\s+-g\w*\s+|export\s+)?([A-Z][A-Z0-9_]*)(?:\[[^\]]*\])?\+?=")
DECLG = re.compile(r"^(?:declare|typeset)\s+-\w+\s+(.*)")


WHERE = {}


def globals_():
    names = set()
    for f in platfiles():
        rel = os.path.relpath(f, DESK)
        for line in open(f, errors="replace"):
            if line.startswith("\t") or line.startswith("  "):
                continue
            m = DECLG.match(line)
            if m:
                for w in m.group(1).split():
                    w = w.split("=")[0]
                    if re.match(r"^[A-Z][A-Z0-9_]*$", w):
                        names.add(w)
                        WHERE.setdefault(w, rel)
                continue
            m = DECL.match(line)
            if m:
                names.add(m.group(1))
                WHERE.setdefault(m.group(1), rel)
    return names


# What a global becomes in an app's own process, by where it is declared:
# local (the app runtime keeps its own: widgets, translation, glyphs, jobs),
# setting (a desktop setting: pushed to read, changed by a request the
# desktop accepts only against a pane's declared rows), declare (built in
# the app and pushed up), mirror (desktop state, pushed, read only) or
# request (desktop state an app writes today: a request, or refused).
LOCAL = ("widgets/", "wm/lang.hibr", "wm/locale.hibr", "wm/glyphs.hibr",
         "wm/jobs.hibr", "wm/remote.hibr")
SETTING = ("wm/settings.hibr",)
DECLARE = ("system/panel.hibr",)


def kept():
    """The desktop's saved settings, as the desktop itself lists them."""
    import subprocess
    hibr = os.environ.get("HIBR", os.path.join(ROOT, "build", "hibr"))
    env = dict(os.environ, HIBR_MODPATH=os.path.join(ROOT, "build", "mods"))
    out = subprocess.run([hibr, "-c", '. "$1"; printf "%s\\n" "${DT_KEEP[@]}"', "x",
                          os.path.join(DESK, "desktop.hibr")],
                         capture_output=True, text=True, env=env).stdout
    return set(out.split())


KEPT = kept()
if not KEPT:
    sys.exit("FAIL the desktop's own list of saved settings (DT_KEEP) came back empty, "
             "so every setting would be classed as desktop state: is build/hibr built?")
# A module's own status variable, set in whichever process called it.
MODVARS = ("DAV_CODE",)


# Desktop state an app writes today, one name at a time: a value handed to
# a request through a global becomes the request's argument (arg); a hint
# to redraw goes, since a declaration or setting arriving is the redraw
# (gone); the input method's own state is the app's (local).
BYNAME = {}
for _n in """DT_OPENCMD DT_OPENSELF DT_OPENSHELL DT_CLIPKIND DT_CLIP DT_CLIPOP
        DT_NOTEFROM DT_NOTEWIN""".split():
    BYNAME[_n] = "arg"
for _n in "DT_FORCEONCE DT_MENUIN DT_BARWAS".split():
    BYNAME[_n] = "gone"
# The input method's engine runs in every app process (owner, 2026-11-18):
# what it holds is each process's; the teach box and the chords told to
# Blit (DT_IMET*, DT_IMEKSENT) stay the desktop's.
for _n in "DT_IMEPRE DT_IMEBY DT_IMEC DT_IMEP DT_IMEAT DT_IMEWIN DT_IMEH DT_IMEMOD DT_IMEBAD DT_IMEM".split():
    BYNAME[_n] = "local"
# A helper's answer handed back through a global (a watcher's descriptors
# and lines, a reason, an image's arguments), and a process's own cache or
# readings: each process keeps its own.
for _n in "DT_APPNAMEV DT_WHY DT_IMGARG DT_WLINES DT_WFD DT_WPTY DT_BUSFD DT_PW DT_PKEY".split():
    BYNAME[_n] = "local"
# The answer of a function the app interface holds (wm/winfacts.hibr,
# wm/orders.hibr), worked out in each process on its copy of what the
# desktop shares: the process's own.
for _n in "DTW_R DTW_C DTW_H DTW_W CS_MOD_ORD DT_BTNL DT_BARREAD DT_DLGR DT_DLGC DT_DLGH DT_DLGW".split():
    BYNAME[_n] = "local"


# What the desktop shares with app processes is said once, in the file
# that owns the state: `dt_share [-s] [-o FIELD] NAME...` (wm/rtwire.hibr),
# and every kept setting, which dt_keep shares. Read here from those lines,
# never listed again.
def sharedset():
    """What the desktop shares, asked of the desktop itself once it has
    loaded -- DT_SHARED and DT_SHAREOWN, which dt_share and dt_keep fill --
    so there is one list and never a second."""
    import subprocess
    hibr = os.environ.get("HIBR", os.path.join(ROOT, "build", "hibr"))
    env = dict(os.environ, HIBR_MODPATH=os.path.join(ROOT, "build", "mods"))
    # The desktop, then every `# platform:` file a session loads beside it
    # (the saver framework, the Control Panel's own), as a session would.
    more = [f for f in platfiles() if not os.path.relpath(f, DESK).startswith(("wm/", "widgets/"))
            and os.path.basename(f) != "desktop.hibr"]
    out = subprocess.run([hibr, "-c", '. "$1"; shift; for f; do . "$f" 2> /dev/null; done; '
                          'for n in "${!DT_SHARED[@]}"; do '
                          'printf "%s\\t%s\\t%s\\n" "$n" "${DT_SHARED[$n]}" "${DT_SHAREOWN[$n]-}"; done',
                          "x", os.path.join(DESK, "desktop.hibr")] + more,
                         capture_output=True, text=True, env=env).stdout
    names, secret, owner = set(), set(), {}
    for line in out.split("\n"):
        f = line.split("\t")
        if len(f) < 3 or not f[0]:
            continue
        names.add(f[0])
        if f[1]:
            secret.add(f[0])
        if f[2]:
            owner[f[0]] = f[2]
    if not names:
        sys.exit("FAIL the desktop shared nothing (DT_SHARED came back empty): is build/hibr built?")
    return names, secret, owner


SHARED, SECRET, OWNER = sharedset()

# What an installable reads of the desktop and is not shared, each named
# with what it becomes; every one is converted by the slice named, and a
# name read that is neither shared nor here fails the survey.
#   call     moves with input or a frame: travels in the call that uses it
#            (the pointer, a menu's place, a drag, a key's phase)
#   answer   comes back as the answer of the asked request that set it
#   kept     the settings file's parse: the kept-settings slice
CONVERT = {}
for _n in """DT_PX DT_PY DT_DND DT_KEYBASE DT_KEYCODE DT_KEYMODS
        DT_KEYPHASE CS_CLICKC DT_BARWCOL
        DT_POPH""".split():
    CONVERT[_n] = "call"
for _n in "DT_OWLIST DT_OVLIST DT_TRASHN".split():
    CONVERT[_n] = "answer"
KINDS = ("apps", "system", "control-panel", "control-strip", "menubar", "savers")


def needlibs(needs, libs):
    """The library files of libs a `# needs:` list names, in libs' order,
    as the desktop's dt_needlibs answers them (wm/rtwire.hibr): lib/NAME the
    one called that, lib/PATTERN every one whose name it matches, each `*`
    any run of characters (Gitea #652); a need that is no library's name
    (anything but letters, digits, `.`, `_`, `-` and `*`) names none."""
    pats = []
    for n in needs:
        if n.startswith("lib/") and re.fullmatch(r"[A-Za-z0-9_.*-]+", n[4:]):
            pats.append(re.compile("^" + re.escape(n[4:]).replace(r"\*", ".*") + "$"))
    return [f for f in libs if any(p.match(os.path.basename(f)[:-5]) for p in pats)]


def libraries():
    """Every library a needs line can name: this tree's and the catalogue's."""
    return sorted(glob.glob(os.path.join(DESK, "lib", "*.hibr"))) + \
        sorted(glob.glob(os.path.join(APPS, "bundles", "lib", "*.hibr")))


def kindrel(f):
    """A file as the kind folder it is in sees it, apps/files.hibr, wherever
    the scope that holds it is: the same in this tree, the catalogue's
    bundles and an installed copy."""
    parts = os.path.abspath(f).split(os.sep)
    for i in range(len(parts) - 1, -1, -1):
        if parts[i] in KINDS:
            return "/".join(parts[i:])
    return os.path.basename(f)


def shared():
    out = []
    for f in platfiles():
        try:
            if any(l.startswith("# interface: shared") for l in open(f, errors="replace")):
                out.append(f)
        except OSError:
            pass
    return out


WRITE = r"(^|[\s;(&|])%s(\[[^\]]*\])*\+?=|\bunset\s+[\"']?%s\b|\b(json\s+parse|mapfile|readarray)\s+(-\S+\s+)*%s\b|\bread\s+[^\n]*-\w*a\w*\s+%s\b|\b%s(\[[^\]]*\])*\s+:="


def writers():
    """Every platform function that writes a shared name: (file, function,
    name), from the parser. A write at top level is the declaration, not one;
    a name the function declares local is its own."""
    import json, subprocess
    hibr = os.environ.get("HIBR", os.path.join(ROOT, "build", "hibr"))
    env = dict(os.environ, HIBR_MODPATH=os.path.join(ROOT, "build", "mods"))
    files = platfiles()
    out = subprocess.run([hibr, "-c", 'need inspect || exit 1; for f; do inspect vars "$f" -j; printf "\\n"; done',
                          "x"] + files, capture_output=True, text=True, env=env)
    docs = [l for l in out.stdout.split("\n") if l.strip()]
    if out.returncode or len(docs) != len(files):
        sys.exit("FAIL inspect vars answered %d of %d platform files" % (len(docs), len(files)))
    found = []
    for f, d in zip(files, docs):
        for v in json.loads(d).get("vars", []):
            if (v.get("access") == "write" and v.get("owner") and v.get("name") in SHARED
                    and v.get("declared") not in ("local", "param")):
                found.append((os.path.relpath(f, DESK), v["owner"], v["name"]))
    return sorted(set(found))


def backs(files, reads):
    """What an installable reads back after changing it through the desktop:
    (installable, name, the platform function that writes it) -- a read of the
    name in the same function, after the call, by the parser's positions. In
    a process of its own the change reaches the app's copy only after the
    pass, so that call is an asked request, answered once it has (ADR 0050's
    read-your-own-writes); a read in another callback, later, already sees
    it. tools/appcalls.py reads this, one list."""
    wr = collections.defaultdict(set)
    for f, fn, n in writers():
        wr[fn].add(n)
    back = set()
    for f in files:
        if not any(f in reads.get(n, ()) for ns in wr.values() for n in ns):
            continue
        calls = co_calls(f)
        rd = co_reads(f)
        for owner, fn, at in calls:
            for n in wr.get(fn, ()):
                if any(o == owner and nm == n and pos > at for o, nm, pos in rd):
                    back.add((kindrel(f), n, fn))
    return back


def co_calls(f):
    """Each call in f: (owning function, name, source offset)."""
    out = []
    for c in inspect("calls", [f])[0].get("calls", []):
        if c.get("owner") and c.get("name"):
            out.append((c["owner"], c["name"], c.get("span", {}).get("start", 0)))
    return out


def co_reads(f):
    """Each read of a variable in f: (owning function, name, source offset)."""
    out = []
    for v in inspect("vars", [f])[0].get("vars", []):
        if v.get("access") == "read" and v.get("owner") and v.get("declared") not in ("local", "param"):
            out.append((v["owner"], v["name"], v.get("span", {}).get("start", 0)))
    return out


def readbacks():
    """backs() over every installable, for a caller outside this tool."""
    files = installables()
    reads, _ = inventory(files, globals_())
    return backs(files, reads)


def ours():
    """The files of this repository's own, as their kind folders see them: the
    only ones the table may name. An app of another repository changes without
    a release of this one, and the table, true of the copy it was made from,
    would keep from it what it has read since: Messenger's openers in 0.99.631."""
    fs = set()
    for top in (DESK, os.path.join(ROOT, "catalogue")):
        for d in KINDS:
            fs |= set(glob.glob(os.path.join(top, d, "**", "*.hibr"), recursive=True))
    return set(kindrel(f) for f in fs)


OURS = None


def oursonly(who):
    """A list of the table's, its paths with spaces and all, less those not ours."""
    global OURS
    if OURS is None:
        OURS = ours()
    if who == "*":
        return who
    paths = re.findall(r"\S.*?\.hibr(?=\s|$)", who)
    return " ".join(p for p in paths if p in OURS)


def mirrors(reads, kept=None):
    """programs/desktop/mirrors.hibr: who reads each shared name, which is
    all the desktop needs besides the names themselves (dt_share): every
    other fact -- what changed, its shape, whose a window is, what is
    secret -- the variable table and the dt_share lines carry. kept is the
    settings installables keep themselves (keptaud), which dt_keep shares
    once their files are read and the bare desktop asked here never has."""
    kept = kept or {}
    out = ["# mirrors -- who reads what the desktop shares with app processes (ADR",
           "# 0050): DT_RTAUD names, for each shared name, the files that read it as",
           "# the kind folder sees them (\"*\": the app interface or a library reads",
           "# it, so every process), and DT_RTKNOWN every file the inventory read, so",
           "# one it did not is sent every name but a secret. Generated by",
           "# tools/appstate.py --write; never edited by hand.",
           "# interface: shared",
           "",
           "declare -gA DT_RTAUD=(" + " ".join('[%s]="%s"' % (n, oursonly(kept[n] if n in kept else aud(n, reads)))
                                               for n in sorted(SHARED | set(kept))) + ")",
           "declare -gA DT_RTKNOWN=(" + " ".join("[%s]=1" % k for k in sorted(set(kindrel(f) for f in installables()) & ours())) + ")",
           ""]
    return "\n".join(out)


def owners():
    """Each part (`# part: control-panel/x.hibr`) and the files that bring
    it: a bundle's members share one process, so the file it is launched
    from is sent what any of them reads."""
    out = collections.defaultdict(set)
    for f in installables():
        for line in open(f, errors="replace"):
            m = re.match(r"^# part:\s*(\S+)", line)
            if m:
                out[m.group(1)].add(kindrel(f))
            # `# needs:` joins installables into one process too, whichever
            # of them it is launched from: each is sent what the other reads.
            m = re.match(r"^#\s*needs:\s*(.+)$", line)
            if m:
                ns = [n for n in re.split(r"[,\s]+", m.group(1)) if n]
                for n in ns:
                    if n.startswith("lib/"):
                        continue
                    n = n if n.endswith(".hibr") else n + ".hibr"
                    out[kindrel(f)].add(n)
                    out[n].add(kindrel(f))
                # A library it needs, by name or by a pattern, runs in its
                # process: what the library reads is sent to it (Gitea
                # #652) -- one way, since a library is no process's own.
                for x in needlibs(ns, libraries()):
                    out[kindrel(x)].add(kindrel(f))
    return out


OWNERS = None
REACH = None


SWITCHDECL = re.compile(r"\b(?:dt_bariswitch|cs_moduleswitch)\s+\S+\s+([A-Z][A-Z0-9_]*)")
SWITCHREAD = re.compile(r"\b(?:dt_swon|dt_barishown)\b")


SWITCHES = {}


def switches(files):
    """The settings bar items and strip modules name as their own switches
    (dt_bariswitch, cs_moduleswitch), and the files that read switches by
    name through dt_swon or dt_barishown -- the lists of what is on the bar
    and the strip, which read the switch a declaration names."""
    key = tuple(files)
    if key in SWITCHES:
        return SWITCHES[key]
    sw, rd = set(), set()
    for f in files:
        t = open(f, errors="replace").read()
        sw |= set(SWITCHDECL.findall(t))
        if SWITCHREAD.search(t):
            rd.add(kindrel(f))
    SWITCHES[key] = (sw, rd)
    return sw, rd


def keptaud(files):
    """Each setting an installable keeps itself (its own dt_keep, not the
    desktop's) and who is sent it: the files of the bundle that keeps it and
    every installable that reads it. Without it a pane's own setting -- the
    Appearance pane's CP_THEME -- reached no process once it ran in its own,
    and the pane showed the theme it started with after one was chosen."""
    global OWNERS
    if OWNERS is None:
        OWNERS = owners()
    group = keepgroups(files)
    names = set().union(*group.values()) - SHARED if group else set()
    if not names:
        return {}
    reads, _ = inventory(files, names)
    sw, swreaders = switches(files)
    out = {}
    for n in names:
        who = set(kindrel(f) for f in reads[n]) | set(kindrel(f) for f in files if n in group[f])
        # A switch a bar item or a strip module names for itself is read,
        # through dt_swon, by every list that shows whether it is on.
        if n in sw:
            who |= swreaders
        for r in list(who):
            who |= OWNERS.get(r, set())
        out[n] = " ".join(sorted(who))
    return out


def inspect(req, files):
    """`inspect REQ` of each file, as the parser sees it: one JSON document
    a file, in order."""
    import json, subprocess
    hibr = os.environ.get("HIBR", os.path.join(ROOT, "build", "hibr"))
    env = dict(os.environ, HIBR_MODPATH=os.path.join(ROOT, "build", "mods"))
    out = subprocess.run([hibr, "-c", 'need inspect || exit 1; for f; do inspect %s "$f" -j; printf "\\n"; done' % req,
                          "x"] + files, capture_output=True, text=True, env=env)
    docs = [l for l in out.stdout.split("\n") if l.strip()]
    if out.returncode or len(docs) != len(files):
        sys.exit("FAIL inspect %s answered %d of %d files" % (req, len(docs), len(files)))
    return [json.loads(d) for d in docs]


# The rows functions the app runtime runs for a pane of rows (widgets/rows.hibr).
ROWSRUN = ("cp_rowsdraw", "cp_rowskey", "cp_rowsclick", "cp_rowsmouse", "cp_rowswheel")


def reach():
    """What code every process may load reads, by who reaches it: for each
    shared name a function of the app interface or a library reads, the
    installables that call that function, directly or through other such
    functions -- since that function runs only in a process that calls it,
    what it reads goes there and nowhere else. A name read at such a file's
    top level runs in every process, so it goes to every process ("*")."""
    import collections as co
    common = shared() + glob.glob(os.path.join(DESK, "lib", "*.hibr"))
    fnreads, star = co.defaultdict(set), set()
    for d in inspect("vars", common):
        for v in d.get("vars", []):
            if v.get("access") != "read" or v.get("declared") in ("local", "param"):
                continue
            if v.get("owner"):
                fnreads[v["owner"]].add(v["name"])
            else:
                star.add(v["name"])
    callers = co.defaultdict(set)
    static = co.Counter()
    for d in inspect("calls", common):
        for c in d.get("calls", []):
            if c.get("owner") and c.get("name"):
                callers[c["name"]].add(("fn", c["owner"]))
            if c.get("name"):
                static[c["name"]] += 1
    inst = installables()
    for f, d in zip(inst, inspect("calls", inst)):
        for c in d.get("calls", []):
            if c.get("name"):
                callers[c["name"]].add(("file", kindrel(f)))
    # A function's reads are its own and those of every common function it
    # calls, to the end of the chain: a wrapper that reads nothing itself
    # still runs the reader it calls, in the same process.
    calls = co.defaultdict(set)
    for name, cs in callers.items():
        for k, who in cs:
            if k == "fn":
                calls[who].add(name)
    deep = {}

    def deepreads(fn, seen):
        if fn in deep:
            return deep[fn]
        out = set(fnreads.get(fn, ()))
        for g in calls.get(fn, ()):
            if g not in seen:
                out |= deepreads(g, seen | {g})
        if len(seen) == 1:
            deep[fn] = out
        return out

    defined = set(fnreads) | set(calls)
    fnreads = {fn: deepreads(fn, {fn}) for fn in defined}
    fnreads = {fn: r for fn, r in fnreads.items() if r}
    # A name handed over rather than called -- a ticker, a job's `then`, a
    # callback -- is no call the parser can see. An installable that names
    # such a function reaches it; shared code that names one more often
    # than it calls it (a definition line is one mention) hands it to
    # whoever runs it, which may be any process, so what it reads goes to
    # every process.
    words = co.Counter()
    for f in common:
        code = "\n".join(l for l in open(f, errors="replace").read().split("\n")
                         if not l.lstrip().startswith("#"))
        words.update(re.findall(r"\b(%s)\b" % "|".join(map(re.escape, fnreads)), code))
    for fn in fnreads:
        if words[fn] > static[fn] + 1:
            star |= fnreads[fn]
    # A Control Panel pane of rows is drawn and worked in its own process by
    # the panel's own rows, which the app runtime calls for it (runtime.hibr's
    # dt_rtrows), never its file: what they read goes to every rows pane.
    rowsfn = re.compile(r"^(?:fn\s+)?\w+_rows\s*\(", re.M)
    for f in inst:
        if rowsfn.search(open(f, errors="replace").read()):
            for fn in ROWSRUN:
                callers[fn].add(("file", kindrel(f)))
    pat = re.compile(r"\b(%s)\b" % "|".join(map(re.escape, fnreads)))
    for f in inst:
        code = "\n".join(l for l in open(f, errors="replace").read().split("\n")
                         if not l.lstrip().startswith("#"))
        for fn in set(pat.findall(code)):
            callers[fn].add(("file", kindrel(f)))
    files = {}

    def reached(fn, seen):
        if fn in files:
            return files[fn]
        out = set()
        for k, who in callers.get(fn, ()):
            if k == "file":
                out.add(who)
            elif who not in seen:
                out |= reached(who, seen | {who})
        if not seen - {fn}:
            files[fn] = out
        return out

    byname = co.defaultdict(set)
    for fn, names in fnreads.items():
        r = reached(fn, {fn})
        for n in names:
            byname[n] |= r
    # The app runtime is every app process's own loop: what it reads, in a
    # function or not -- DT_TERMMS for its hold, DT_LIVEMS for a live
    # window's -- it reads in every process, so every process is sent it.
    for d in inspect("vars", [os.path.join(DESK, "runtime.hibr")]):
        for v in d.get("vars", []):
            if v.get("access") == "read" and v.get("declared") not in ("local", "param"):
                star.add(v["name"])
    # And what the shared code it calls reads, to the end of the chain:
    # dt_langapply, run after every hello, reads DT_LOG and the language's
    # settings in every process, whoever else calls it.
    for d in inspect("calls", [os.path.join(DESK, "runtime.hibr")]):
        for c in d.get("calls", []):
            star |= fnreads.get(c.get("name"), set())
    return star, byname


def aud(n, reads):
    """Who is sent registry n: "*" when code every process loads reads it at
    its top level; else the files that read it, the files that reach a
    shared function reading it (reach), and the files whose parts do."""
    global OWNERS, REACH
    if REACH is None:
        REACH = reach()
    star, byname = REACH
    if n in star:
        return "*"
    if OWNERS is None:
        OWNERS = owners()
    who = set(kindrel(f) for f in reads[n]) | byname.get(n, set())
    # A switch a bar item or a strip module names for itself is read,
    # through dt_swon, by every list that shows whether it is on.
    sw, swreaders = switches(installables())
    if n in sw:
        who |= swreaders
    for r in list(who):
        who |= OWNERS.get(r, set())
    return " ".join(sorted(who))


def klass(name, wr, where):
    """What a platform global an installable touches is for an app's own
    process: local (each process keeps its own), arg, gone, declare,
    request (an installable writes it today), shared (the desktop sends it),
    or a conversion still to come (CONVERT); `?` fails the survey."""
    if name in BYNAME:
        return BYNAME[name]
    # A setting an installable keeps itself is shared by its own dt_keep
    # once that file is loaded, which the bare desktop asked here is not.
    if name in SHARED or name in SAMEV:
        return "shared"
    if where.startswith(LOCAL) or name in MODVARS:
        return "local"
    if where.startswith(DECLARE):
        return "declare"
    if wr:
        return "request"
    return CONVERT.get(name, "?")


# A top-level default an installable writes for a setting it keeps itself
# (`X="${X-v}"` or `: "${X=v}"`, beside dt_keep in its own file or one of
# its parts): in the desktop the line declares the setting, and in the app's
# own process, where the name has arrived, it writes the value already there,
# which the guard lets pass (varwatch, a write that changes nothing). Counted,
# never a write to convert. Filled by inventory, by name.
SAMEV = collections.defaultdict(set)


def keepgroups(files):
    """Each installable's own kept settings, its parts' and those of the
    files that bring it: one process, one set of settings it keeps."""
    keeps, parts = collections.defaultdict(set), collections.defaultdict(set)
    for f in files:
        k = kindrel(f)
        for line in open(f, errors="replace"):
            m = re.match(r"^# part:\s*(\S+)", line)
            if m:
                parts[k].add(m.group(1))
            m = re.search(r"\bdt_keep\s+([A-Z][A-Z0-9_ ]*)", line)
            if m:
                keeps[k] |= set(m.group(1).split())
    group = {}
    for f in files:
        k = kindrel(f)
        g = {k} | parts[k]
        for o, ps in parts.items():
            if k in ps:
                g |= {o} | ps
        group[f] = set().union(*(keeps[x] for x in g))
    return group


def samevalue(line, n, form):
    """Whether a top-level line is only a default for n."""
    line = line.strip()
    if form == "default-assign":
        return re.match(r'^: "?\$\{%s:?=[^}]*\}"?$' % n, line) is not None
    return re.match(r'^%s="?\$\{%s:?-[^}]*\}"?$' % (n, n), line) is not None


def inventory(files, names):
    """Which installable reads and which writes each platform global, from the
    parser (`inspect vars`, ADR 0056): every access the shell itself would
    make, arithmetic included, by name. A name local to, or a parameter of,
    the function it appears in is that function's own, never the platform's;
    a name a file declares at its top level is still the platform's, since in
    the desktop's process the two are one variable. A name only passed by name
    (`dt_keep NAME`) is a registration, not an access."""
    import json, subprocess
    hibr = os.environ.get("HIBR", os.path.join(ROOT, "build", "hibr"))
    env = dict(os.environ, HIBR_MODPATH=os.path.join(ROOT, "build", "mods"))
    out = subprocess.run([hibr, "-c", 'need inspect || exit 1; for f; do inspect vars "$f" -j; printf "\\n"; done',
                          "x"] + files, capture_output=True, text=True, env=env)
    reads, writes = collections.defaultdict(set), collections.defaultdict(set)
    docs = [l for l in out.stdout.split("\n") if l.strip()]
    if out.returncode or len(docs) != len(files):
        sys.exit("FAIL inspect vars answered %d of %d installables (status %d): %s" % (
            len(docs), len(files), out.returncode, out.stderr.strip()[-300:]))
    group = keepgroups(files)
    for f, d in zip(files, docs):
        j = json.loads(d)
        if j.get("state") != "ok":
            sys.exit("FAIL inspect vars: %s: %s" % (f, j.get("state")))
        text = None
        for v in j.get("vars", []):
            n = v.get("name")
            if n not in names or v.get("declared") in ("local", "param"):
                continue
            if v.get("access") == "read":
                reads[n].add(f)
            elif v.get("access") == "write":
                if not v.get("owner") and v.get("form") in ("assign", "default-assign") and n in group[f]:
                    if text is None:
                        text = open(f, errors="replace").read().split("\n")
                    ln = v.get("span", {}).get("line", 0)
                    if 0 < ln <= len(text) and samevalue(text[ln - 1], n, v.get("form")):
                        SAMEV[n].add(f)
                        continue
                writes[n].add(f)
    return reads, writes


def main():
    names = globals_()
    files = installables()
    reads, writes = inventory(files, names)
    rows = sorted(((n, len(reads[n]), len(writes[n]), WHERE.get(n, "?"),
                    klass(n, writes[n], WHERE.get(n, "?"))) for n in names if reads[n] or writes[n]),
                  key=lambda r: (-(r[1] + r[2]), r[0]))
    print("installables: %d (read by inspect vars); platform globals: %d; touched by installables: %d (written by %d)" % (
        len(files), len(names), len(rows), sum(1 for r in rows if r[2])))
    kinds = collections.Counter(r[4] for r in rows)
    print("  " + ", ".join("%s %d" % kv for kv in sorted(kinds.items())))
    direct = sorted((n, " ".join(sorted(set(kindrel(f) for f in writes[n])))) for n, r, w, wh, k in rows
                    if w and (k in ("request", "shared")))
    # A desktop name an installable writes is a request to convert: a
    # setting a pane changes goes by the kept-settings slice, the rest by
    # the request conversions; in an app's own process the write is refused.
    print("  written by an installable, each a request to convert: %d (--writes lists them)" % len(direct))
    print("  a top-level default for a setting its own file keeps, the same value in its process: %d" % len(SAMEV))
    if "--writes" in sys.argv:
        for n, who in direct:
            print("    %-22s %s" % (n, who[:90]))
    if "--write" in sys.argv:
        with open(OUT, "w") as o:
            o.write("# name\tread in\twritten in\tdeclared in\tclass -- tools/appstate.py --write (the parser's inventory, inspect vars)\n")
            for row in rows:
                o.write("%s\t%d\t%d\t%s\t%s\n" % row)
        print("wrote", os.path.relpath(OUT, ROOT))
    mtext = mirrors(reads, keptaud(files))
    if "--write" in sys.argv:
        open(MIRRORS, "w").write(mtext)
        print("wrote", os.path.relpath(MIRRORS, ROOT))
    elif os.path.isdir(APPS) and (not os.path.exists(MIRRORS) or open(MIRRORS).read() != mtext):
        print("FAIL programs/desktop/mirrors.hibr is not what the survey makes: tools/appstate.py --write")
        sys.exit(1)
    fail = 0
    # Every name an installable reads of the desktop is shared, the app's
    # own, or a conversion named in CONVERT.
    for n, r, w, wh, k in rows:
        if k == "?":
            print("FAIL %s is the desktop's (%s) and read by %d installable(s), and neither shared (dt_share) nor in CONVERT" % (n, wh, r))
            fail = 1
    # A shared name is a platform global; a conversion is still read, where
    # every installable was read (a run without the catalogue sees less).
    for n in sorted(SHARED):
        if n not in names:
            print("FAIL %s is shared (dt_share) and the platform declares no such global" % n)
            fail = 1
    if os.path.isdir(APPS):
        for n in sorted(CONVERT):
            if not any(row[0] == n and row[4] == CONVERT[n] for row in rows):
                print("FAIL %s is in CONVERT and no installable reads it: take it out" % n)
                fail = 1
    # Held at none (ADR 0050): an installable in the tree writing the
    # desktop's state is refused in its own process, so it fails here first.
    # A catalogue copy lags until it is published again, so only the tree.
    for n, r, w, wh, k in rows:
        if w and k in ("request", "shared"):
            mine = sorted(set(kindrel(f) for f in writes[n] if f.startswith(ROOT + os.sep)))
            if mine:
                print("FAIL %s is the desktop's and written by %s: make it a request (dt_set, or the desktop's function)" % (n, " ".join(mine)))
                fail = 1
    back = backs(files, reads)
    print("  read back after a change through the desktop: %d (an installable, a name, the call)" % len(back))
    # Shared code writes a shared name in whichever process calls it, and in
    # an app's process the guard refuses it: each is a request to convert
    # (the desktop's function, asked for) before it runs there.
    sh = set(os.path.relpath(f, DESK) for f in shared())
    inshared = sorted(set((f, fn, n) for f, fn, n in writers() if f in sh))
    print("  shared code writing a shared name, refused in an app's process: %d (--shared lists them)" % len(inshared))
    if "--shared" in sys.argv:
        for x in inshared:
            print("    %-26s %-22s %s" % x)
    if "--back" in sys.argv:
        for b in sorted(back):
            print("    %-34s %-14s %s" % b)
    sys.exit(fail)


if __name__ == "__main__":
    main()
