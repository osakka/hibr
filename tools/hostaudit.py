#!/usr/bin/env python3
"""Whether each installable can run hosted -- in a process of its own (ADR
0050, Decision 8) -- as it stands, and what it waits on or needs if not.

  python3 tools/hostaudit.py [--md FILE] [--tsv FILE]   # every entry: tree and catalogue
  python3 tools/hostaudit.py --root DIR [--md FILE]       # a checkout laid out by kind (huiamp)
  python3 tools/hostaudit.py --detail ENTRY...            # one entry's calls, callbacks and state
  python3 tools/hostaudit.py --check                      # the tree's half, as a gate
  python3 tools/hostaudit.py --polls                      # frame-path polls with no dt_want (Gitea #654)

An entry is what one process runs: its file and its parts (`# part:`),
a catalogue entry's bundle and the parts its index names. Each is read by
the inspect module, never run, and judged on four things:

  calls     every platform function it calls is in interface.tsv -- a
            request with its stub in requests.hibr, a local the runtime
            carries, or a declaration -- and nothing it calls by a platform
            prefix is gone from the platform (a name no file defines)
  state     every desktop global it reads is shared (dt_share, dt_keep) or
            the app's own, or a conversion named in tools/appstate.py's
            CONVERT; it writes none (in its own process the guard refuses it)
  callbacks every kind of call the desktop makes into it (seamcalls.tsv's
            kinds: a window's _menus, a pane's rows, a bar item's press, a
            handed callback, a hook) is carried for a hosted process --
            derived from this tree, not listed: a window callback through
            dt_wincall unless rtview.hibr's dt_rvhas refuses its kind, one
            through dt_winget unless dt_rvget refuses it, one through
            dt_appfn only where the desktop's calling function routes a
            hosted window (reads DT_RVC); a view of another KIND only once
            runtime.hibr's dt_rtview takes that kind
  kept      it writes no kept setting -- the desktop's DT_KEEP or a name
            any file passes to dt_keep -- except through dt_set: in its own
            process the guard refuses the write, the setting silently stays
            as it was, and the log names only the variable. A top-level
            default (`X="${X-v}"`, `: "${X=v}"`, inside `declare -g` too)
            writes the value already there and passes; so does a call that
            hands a kept name to a platform function writing it by name
            (`printf -v "$var"`, `local -n`), which is a write all the same
            and is named. --check fails on one in this tree.
  more      pictures (img, media, web, xscr, pdf, frames draw at absolute
            coordinates or by descriptor, which the cell record does not
            carry), background work with no window (a ticker in an app,
            whose process ends with its last window), and calls into a
            separate installable (behind dt_has, which is false in another
            process: ADR 0050, Review 6a)

The verdict: `hosted now`, `waits on` the tracks still to carry something
it needs (the entry unchanged), or `needs a change` to the entry itself.
Which track carries what is the one hand table here (TRACK); whether it is
carried yet is read from the tree.

Reads ~/hibr-apps (or $HIBR_APPS) and never writes it.
"""
import collections, glob, json, os, re, subprocess, sys
from urllib.parse import unquote

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DESK = os.path.join(ROOT, "programs", "desktop")
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.path.insert(0, HERE)
from inspectlib import records
import appcalls
import appstate

APPS = os.environ.get("HIBR_APPS", os.path.expanduser("~/hibr-apps"))
CODEKINDS = ("apps", "system", "control-panel", "control-strip", "menubar", "savers", "lib")
VIEWKIND = {"control-panel": "pane", "control-strip": "strip", "menubar": "bar", "savers": "saver"}
# The verbs that put a picture in a window -- by descriptor or at absolute
# coordinates -- which the cell record does not carry (pictures stay on
# `frames`, ADR 0050, Cells measured).
PICTURES = {"img": ("draw", "keep", "pic"), "media": ("draw", "frame"), "web": ("draw", "render"),
            "pdf": ("view",), "frames": ("place",), "xscr": ()}

# Which track carries a kind not carried yet (the owner's tracks after the
# spine, 2026-11-21). Organisational, so by hand; whether a kind IS carried
# is never written here.
# What the desktop reads of an installable rather than runs (dt_regread):
# its own list (dt_regnames, wm/apps.hibr), asked of it, never a second one.
def regnames():
    hibr = os.environ.get("HIBR", os.path.join(ROOT, "build", "hibr"))
    env = dict(os.environ, HIBR_MODPATH=os.path.join(ROOT, "build", "mods"))
    out = subprocess.run([hibr, "-c", '. "$1" 2> /dev/null; command -v dt_regnames > /dev/null || exit 0; '
                          'dt_regnames; printf "%s" "$DT_REGNAMES"', "x", os.path.join(DESK, "desktop.hibr")],
                         capture_output=True, text=True, env=env).stdout
    return tuple(sorted(json.loads(out))) if out.startswith("[") else ()


REGNAMES = regnames()
TRACK = {"view": "views", "pane": "views", "strip": "views", "bar": "views", "saver": "views",
         "row": "views", "menus": "menus", "context": "menus", "titlemenu": "menus",
         "handed": "menus", "list": "menus"}


# A hook whose answer its caller reads (a location's _can and _ok, its
# listing): the seam's route sends it and does not wait, so it is not
# carried by the route alone (ADR 0050: a location's functions run where
# they are loaded).
ASKHOOKS = ("hook:dt_location",)


def track(need):
    """The track a need waits on, from its kind's first word."""
    if need in ("hook:cs_module", "hook:cp_pane", "hook:dt_barhook"):
        return "views"
    k = re.split(r"[:_ ]", need.lstrip("_"), maxsplit=1)[0]
    if k == "partly":
        return track(need.split(":", 1)[1])
    return TRACK.get(k, "unassigned")


def src(rel, desk=DESK):
    return open(os.path.join(desk, rel), errors="replace").read().split("\n")


def code(text):
    """Text with its comment lines taken out: a name in a comment is no call."""
    return "\n".join(l for l in text.split("\n") if not l.lstrip().startswith("#"))


def fnspan(lines, at):
    """The text of the function holding line `at` (1-based): from its
    definition back up to its closing brace at column 0."""
    i = at - 1
    while i > 0 and not re.match(r"^(fn\s+)?[A-Za-z_][A-Za-z0-9_]*\s*\(", lines[i]):
        i -= 1
    j = at - 1
    while j < len(lines) and not lines[j].startswith("}") and not (j == i and lines[j].rstrip().endswith("}")):
        j += 1
    return "\n".join(lines[i:j + 1])


def carriage(desk=DESK):
    """What a tree carries for a hosted process, read from it: {kind: yes,
    partly or no} for every kind its seamcalls.tsv names, and the view kinds
    its runtime.hibr's dt_rtview takes."""
    rv = code("\n".join(src("wm/rtview.hibr", desk)))
    m = re.search(r"fn dt_rvhas\(.*?\n\}", rv, re.S)
    refused = set()
    if m:
        for arm in re.findall(r"^\s*([a-z| ]+)\)\s*$", m.group(0), re.M):
            refused |= set(w.strip() for w in arm.split("|"))
    m = re.search(r"fn dt_rvget\(.*?\n\}", rv, re.S)
    getnot = bool(m and "not carried" in m.group(0))
    rt = code(open(os.path.join(desk, "runtime.hibr"), errors="replace").read())
    m = re.search(r"fn dt_rtview\(.*?\n\}", rt, re.S)
    views = set(re.findall(r'"\$kind"\s*!?=\s*([a-z]+)', m.group(0))) if m else set()
    views |= set(w.split(":")[0] for arm in re.findall(r"^\s*([a-z0-9| :]+)\)", m.group(0) if m else "", re.M)
                 for w in arm.replace(" ", "").split("|") if w)
    runs = set(re.findall(r"\b(dt_[a-z]+)\b", rt))
    # A tree whose dt_appfn itself sends a hosted owner's call across routes
    # every call through the seam by owner -- a told kind, an ask, a handed
    # callback, a hook -- but never a pushed one: a frame cannot wait on a
    # call, so a kind met by a push is carried only where it is pushed.
    seam = code("\n".join(src("wm/seam.hibr", desk)))
    m = re.search(r"^dt_appfn\(\).*$", seam, re.M)
    byowner = bool(m and re.search(r"\bdt_rv|DT_RTHOST", m.group(0)))
    met = {}
    sites = collections.defaultdict(list)
    # A kind the runtime itself calls, in the app's own process (a window's
    # _idle, every pass beside its draw), is carried there whole: dt_rvhas
    # leaves that field of a hosted window empty, so none of the desktop's
    # own sites reaches one.
    own = set()
    for l in open(os.path.join(desk, "seamcalls.tsv")):
        if l.startswith("#kind"):
            c = l.rstrip("\n").split("\t")
            met[c[1]] = c[2]
        if l.startswith("#") or not l.strip():
            continue
        f, ln, fn, seam, cb, kind = l.rstrip("\n").split("\t")[:6]
        if f == "runtime.hibr":
            own.add(kind)
        if seam in ("dt_wincall", "dt_winget") and fn in runs:
            # A window's own process runs this function itself (an edit,
            # done whole there: dt_editwin), for its own window; the
            # desktop's callers send it a hosted window's call instead.
            ok = True
        elif seam == "dt_wincall":
            ok = kind.lstrip("_") not in refused
        elif seam == "dt_winget":
            ok = not getnot
        elif fn in runs:
            ok = True
        else:
            ok = bool(re.search(r"DT_RV[A-Z]*\[|\$hv\b", code(fnspan(src(f, desk), int(ln)))))
        sites[kind].append(ok or ("owner" if byowner and seam != "sv_call" else False))
    # A kind dt_rvhas refuses by name is refused however it is called; one
    # whose sites route a hosted window in some places and not others is
    # partly carried, which is a need (the unrouted sites are named).
    out = {}
    for k, v in sites.items():
        if met.get(k) == "push":
            v = [x is True for x in v]
        v = [bool(x) for x in v]
        out[k] = "yes" if all(v) and k.lstrip("_") not in refused else ("partly" if any(v) else "no")
    for k in refused:
        out["_" + k] = "no"
    for k in own:
        out[k] = "yes"
    # An app's own Edit callbacks are reached through one kind, _edit
    # (dt_editwin), as carried as it is, unless refused by name.
    if "_edit" in out:
        for k in ("copy", "cut", "paste", "undo", "redo", "selall", "find"):
            out["_" + k] = "no" if k in refused else out["_edit"]
    # Work that goes on with no window -- an app's ticker, a job -- is
    # carried once the runtime keeps its process for it (dt_rtworking).
    out["background"] = "yes" if re.search(r"^dt_rtworking\(\)", rt, re.M) else "no"
    # A callback an app handed the desktop -- a dialog's answer, a menu
    # command, a note's action -- goes back to its owner's process once the
    # seam sends a hosted owner's call across (dt_appfn by owner), and so
    # does every hook an installable registered (a bar hook, a bus handler,
    # a mode hook, a start-up or unload hook): its owner is recorded.
    out["handed"] = "yes" if byowner else "no"
    out["hook"] = "yes" if byowner else "no"
    # Pictures: an app's own console places them through the cells
    # channel (cw_image, mods/console/cells.c), and hold carries their
    # frames to every display (protocol 8, HD_APPOPEN).
    root = os.path.dirname(os.path.dirname(desk))
    try:
        cells = open(os.path.join(root, "mods", "console", "cells.c"), errors="replace").read()
        hd = open(os.path.join(root, "mods", "hold", "hd.h"), errors="replace").read()
    except OSError:
        cells = hd = ""
    out["pictures"] = "yes" if re.search(r"^int cw_image\(", cells, re.M) and "HD_APPOPEN" in hd else "no"
    # What an app's own process defines of the Control Panel's and the
    # saver framework's own (cp_pane, sv_saver), recorded before its file is
    # read: a pane or a saver calling it is met in its own process.
    out["rtdefs"] = set(re.findall(r"^(?:fn\s+)?([a-z][a-z0-9_]*)\s*\(", rt, re.M))
    return out, views


def platdefs():
    """Every function the platform defines, wm/, widgets/, lib/ and the
    `# platform:` files, by name -> file."""
    where = dict(appcalls.defs())
    for f in glob.glob(os.path.join(DESK, "**", "*.hibr"), recursive=True):
        if appcalls.platform(f) or f.endswith(("/desktop.hibr", "/interface.hibr", "/runtime.hibr")):
            for line in open(f, errors="replace"):
                m = re.match(r"\s*(?:fn\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\(", line)
                if m:
                    where.setdefault(m.group(1), os.path.relpath(f, DESK))
    # desktop.hibr's `.` and `source` read what a session sources through
    # the registry; in an installable's own process they are the shell's
    # builtins, so a `source` there -- or `web source` -- is no call into
    # the desktop.
    for n in (".", "source"):
        where.pop(n, None)
    return where


def registrars(body):
    """Which platform functions take a callback the desktop calls back later,
    and the kind each is: one that stores the caller as its owner beside a
    callback (a menu row, a note's action, a dialog's answer: `handed`), one
    that records a hook's owner (dt_hookown: a bar hook, a bus handler, a
    location, a strip module), and each function that hands its words
    straight to one of them (dt_notep to dt_noteq). One hop, never the whole
    call graph: almost everything reaches a note somewhere, and a function
    that only might is no registrar."""
    direct = {}
    for n, b in body.items():
        if re.search(r'=\$\{?DT_CALLER\b|="\$DT_CALLER"', b) and n not in ("dt_appfn", "dt_hookown"):
            direct[n] = "handed"
        if re.search(r"\bdt_hookown\b", b) and n not in ("dt_hookown",):
            direct.setdefault(n, "hook:" + n)
    out = dict(direct)
    for n, b in body.items():
        if n in out:
            continue
        for y in re.findall(r"\b([a-z][a-z0-9]*_[a-z0-9_]+)\b", b):
            if y in direct and y != n:
                out[n] = direct[y]
                break
    # A menu row's command is the menus' own (an app's _menus), and a note
    # hands a callback only when one of its words names a function.
    return out


def verof(path):
    """The version an entry says it is, as mkindex reads it."""
    try:
        for l in open(path, errors="replace"):
            m = re.match(r'^app[ \t]+[A-Za-z0-9_-]+[ \t]+"[^"]*"[ \t]+([0-9][0-9A-Za-z.+~-]*)', l)
            if m:
                return m.group(1)
    except OSError:
        pass
    return "-"


def kindof(path):
    parts = os.path.abspath(path).split(os.sep)
    for i in range(len(parts) - 1, -1, -1):
        if parts[i] in CODEKINDS:
            return parts[i]
    return "?"


def partsof(path, base):
    out = []
    for l in open(path, errors="replace"):
        m = re.match(r"^#\s*part:\s*(\S+)", l)
        if m:
            out.append(os.path.join(base, m.group(1)))
    return out


def tree_entries(base=DESK, prefix="tree"):
    """Every installable of a checkout laid out by kind folders, its parts
    folded into the entry that brings them."""
    fs = []
    for k in CODEKINDS:
        fs += glob.glob(os.path.join(base, k, "**", "*.hibr"), recursive=True)
    fs = sorted(f for f in fs if not appcalls.platform(f) and "/tests/" not in f)
    parts = set()
    for f in fs:
        parts |= set(p for p in partsof(f, base) if p.endswith(".hibr"))
    out = []
    for f in fs:
        if f in parts:
            continue
        k = kindof(f)
        name = "%s/%s" % (k, os.path.basename(f)[:-5])
        files = [f] + [p for p in partsof(f, base) if p.endswith(".hibr") and os.path.exists(p)]
        needs = []
        for l in open(f, errors="replace"):
            m = re.match(r"^#\s*needs:\s*(.+)$", l)
            if m:
                needs += [n for n in re.split(r"[,\s]+", m.group(1)) if n]
        out.append({"entry": name, "where": prefix, "version": verof(f), "kind": k, "files": files, "needs": needs})
    return out


def catalogue_entries():
    idx = json.load(open(os.path.join(APPS, "index.json")))["entries"]
    out = []
    for k, e in sorted(idx.items()):
        kind = e.get("kind")
        b = e.get("bundle")
        if kind in CODEKINDS and b and not os.path.exists(os.path.join(APPS, unquote(b))):
            sys.exit("FAIL %s: its bundle %s is not in the catalogue checkout" % (k, b))
        if kind not in CODEKINDS or not b or not b.endswith(".hibr"):
            out.append({"entry": k, "where": "catalogue", "version": e.get("version", "-"), "kind": kind,
                        "files": [], "data": True, "hibr": e.get("hibr", "-"),
                        "members": (e.get("members") or "").split() if isinstance(e.get("members"), str)
                        else list(e.get("members") or [])})
            continue
        # The index keeps paths as they go in a URL (Sound%20%26%20Video).
        files = [os.path.join(APPS, unquote(b))] + [os.path.join(APPS, unquote(p["path"])) for p in e.get("parts", [])
                                                    if p.get("path", "").endswith(".hibr")]
        out.append({"entry": k, "where": "catalogue", "version": e.get("version", "-"), "kind": kind,
                    "files": [f for f in files if os.path.exists(f)], "hibr": e.get("hibr", "-"),
                    "needs": re.split(r"[,\s]+", e.get("needs", "") or "") if isinstance(e.get("needs", ""), str)
                    else list(e.get("needs", []))})
    return out


def iscode(n):
    """A desktop installable's entry, as against a library or a command."""
    return n.split("/", 1)[0] not in ("lib", "cli")


def components(entries):
    """The union of entries `# needs:` joins, both ways and in turn, and a
    bundle names together: (find, entries), find giving each (where,
    entry) its set's root -- the one rule both joined() and groups() ask."""
    par = {}

    def find(x):
        while par.setdefault(x, x) != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    for x in entries:
        k = (x["where"], x["entry"])
        find(k)
        for n in list(x.get("needs", ())) + list(x.get("members", ())):
            if n and iscode(n) and (iscode(x["entry"]) or x["kind"] == "bundles"):
                par[find(k)] = find((x["where"], n))
    return find, entries


def groups(entries):
    """The processes of more than one installable the rule makes: each a
    sorted tuple of the code entries in it, a bundle's own entry left out,
    sorted -- what the desktop's dt_rtpartfiles must make of the same files
    (tests/regread.py) and what GROUPS holds them to."""
    find, _ = components(entries)
    out = collections.defaultdict(set)
    for x in entries:
        if iscode(x["entry"]) and x["kind"] != "bundles" and not x.get("data"):
            out[find((x["where"], x["entry"]))].add(x["entry"])
    return sorted(tuple(sorted(v)) for v in out.values() if len(v) > 1)


# Every process of more than one installable, as the rule made them when
# last reviewed (ADR 0050, a bundle's members are one process): a join
# that appears or goes fails --check until it is looked at and written
# here. In this tree, and over the live catalogue where it is checked out
# -- seven there, since control-panel/blitglyphs needs control-panel/blit.
# The Wallpaper pane and its picker are one since the pane's Image... row
# opens the picker's window with the picker's state (88555770).
GROUPS = {
    "tree": [("control-panel/bluetooth", "menubar/bluetooth"), ("control-panel/networks", "menubar/network"),
             ("control-panel/power", "menubar/power"), ("control-panel/sound", "menubar/sound"),
             ("control-panel/wallpaper", "control-panel/wallset")],
    "catalogue": [("apps/wiretap", "control-panel/wiretap", "control-strip/wiretap", "menubar/wiretap"),
                  ("control-panel/blit", "control-panel/blitglyphs"),
                  ("control-panel/bluetooth", "menubar/bluetooth"),
                  ("control-panel/longwire", "control-strip/longwire", "menubar/longwire"),
                  ("control-panel/networks", "menubar/network"), ("control-panel/power", "menubar/power"),
                  ("control-panel/sound", "menubar/sound")],
}


# A write to a kept setting that is not one, by the function it is in: run
# where the desktop is not (no guard, no dt_set), so its writes are its own.
KEEPWRITE = {
    "pe_conf": "lib/pim.hibr: read from the settings file by programs/contacts.hibr, a command with no desktop",
}


def keptnames(files, platform=True):
    """Every kept setting: the desktop's own list (DT_KEEP, asked of it) and
    every name any file passes to dt_keep, the tree's and the catalogue's --
    a list continued over lines with a backslash read whole. With platform
    false, only the files given."""
    out = set(appstate.KEPT)
    every = set(glob.glob(os.path.join(DESK, "**", "*.hibr"), recursive=True)) if platform else set()
    for f in set(files) | every:
        text = re.sub(r"\\\n\s*", " ", open(f, errors="replace").read())
        for m in re.finditer(r"\bdt_keep[ \t]+([A-Z][A-Z0-9_ \t]*)", text):
            out |= set(m.group(1).split())
    return out


def isdefault(line, n):
    """Whether a top-level line writes n only as its default -- `n="${n-v}"`,
    `n=${n:-v}`, `: "${n=v}"`, alone, in `declare -g` or beside others --
    which in an app's own process writes the value already there."""
    return re.search(r'(?:^|[\s;])%s="?\$\{%s:?[-=]' % (n, n), line) is not None or \
        re.search(r'(?:^|[\s;]):\s+"?\$\{%s:?=' % n, line) is not None


def keptwrites(files, kept):
    """Every write an installable makes to a kept setting, {file: [(line,
    name, function)]}, from the parser (`inspect vars`): assignments, reads
    into it, binds, declarations; not a name local to its function, a
    top-level default, nor a function KEEPWRITE names."""
    hibr = os.environ.get("HIBR", os.path.join(ROOT, "build", "hibr"))
    env = dict(os.environ, HIBR_MODPATH=os.path.join(ROOT, "build", "mods"))
    out = subprocess.run([hibr, "-c", 'need inspect || exit 1; for f; do inspect vars "$f" -j; printf "\\n"; done',
                          "x"] + list(files), capture_output=True, text=True, env=env)
    docs = [l for l in out.stdout.split("\n") if l.strip()]
    if out.returncode or len(docs) != len(files):
        sys.exit("FAIL inspect vars answered %d of %d installables (status %d)" % (len(docs), len(files), out.returncode))
    got = collections.defaultdict(set)
    for f, d in zip(files, docs):
        text = None
        for v in json.loads(d).get("vars", []):
            n = v.get("name")
            if n not in kept or v.get("access") != "write" or v.get("declared") in ("local", "param"):
                continue
            if v.get("owner") in KEEPWRITE:
                continue
            ln = v.get("span", {}).get("line", 0)
            if text is None:
                text = open(f, errors="replace").read().split("\n")
            if not v.get("owner") and 0 < ln <= len(text) and isdefault(text[ln - 1], n):
                continue
            got[f].add((ln, n, v.get("owner") or "top level"))
    return {f: sorted(x) for f, x in got.items()}


def byname(table):
    """The platform functions that run in an app's own process and write a
    variable the caller names (`printf -v "$p"`, `local -n x=$p` then an
    assignment), by name: a kept name handed to one is a kept write."""
    out = set()
    for f in (glob.glob(os.path.join(DESK, "widgets", "*.hibr")) + glob.glob(os.path.join(DESK, "lib", "*.hibr"))
              + glob.glob(os.path.join(DESK, "wm", "*.hibr"))):
        cur, params = None, ()
        for line in open(f, errors="replace"):
            m = re.match(r"(?:fn\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\((.*)\)\s*\{?\s*$", line)
            if m:
                cur = m.group(1)
                params = tuple(re.findall(r"([a-z_][a-z0-9_]*)\s*(?:=|,|$)", re.sub(r"\b(int\??|str)\s+", "", m.group(2))))
                continue
            if line.startswith("}"):
                cur = None
                continue
            if not cur or line.lstrip().startswith("#") or table.get(cur, ("local",))[0] != "local":
                continue
            for p in params:
                if re.search(r'printf\s+-v\s+"?\$\{?%s\b|local\s+-n\s+\w+="?\$\{?%s\b' % (p, p), line):
                    out.add(cur)
    return out


# A poll from a frame path (ADR 0050): in the desktop's own process every
# window was drawn every frame, so a _draw, _dirty or _idle that read
# whether something outside had answered -- an engine tab, a socket -- was
# called again next frame; in an app's own process it is called when the
# app asks (dt_want) or something it watches wakes it, so such a poll runs
# once and then waits for whatever unrelated wakes it next (Video 1.11.1's
# vp_hubpoll, 42 s). The verbs that ask whether an answer has come: web's
# readiness and answer reads (not fileans, which gives one), a timed read or recv on a descriptor, and
# whether input is waiting. Not a job's status: the jobs ticker runs in
# the app's own process and asks for a pass while one runs and when it
# ends (wm/jobs.hibr, dt_jobtick, dt_jobended). Not a plain file read,
# which is the app's own data far more often than an answer awaited.
POLLWEB = ("loading", "evget", "poll", "dirty", "dlstate", "dlasks", "permasks", "take")
POLLCMDS = ("web", "console", "read", "recv")


def ispoll(name, words):
    """Whether a call asks if something outside has answered (POLLWEB), and
    whether that is a read on a descriptor -- woken by the kernel when the
    entry watches one (console watch, dt_watchstart)."""
    if name == "web":
        return (words[:1] and words[0] in POLLWEB), False
    if name == "console":
        return words[:1] == ["waiting"], False
    if name == "recv":
        return True, True
    if name == "read":
        return any(re.fullmatch(r"-[a-zA-Z]*t[a-zA-Z]*", w) for w in words), True
    return False, False


def tailasks(lines, lo, hi):
    """Whether lines[lo:hi] (a function's body, its braces outside) end in
    a dt_want on every way through: a last line that asks, not on the right
    of && or ||, or an if whose every arm, an else among them, so ends.
    How Switchboard's _draw asks for its next frame, where Video's asked
    only while playing (`... && dt_want 1`)."""
    body = [(i, l) for i, l in enumerate(lines[lo:hi], lo) if l.strip() and not l.lstrip().startswith("#")]
    if not body:
        return False
    i, last = body[-1]
    t = last.strip()
    if t == "fi":
        ind = len(last) - len(last.lstrip("\t"))
        arms, k, other = [], len(body) - 2, False
        while k >= 0:
            j, l = body[k]
            if len(l) - len(l.lstrip("\t")) == ind:
                w = l.strip()
                if re.match(r"(else|elif\b)", w) or re.match(r"if\b", w):
                    arms.append((j + 1, i))
                    i = j
                    other = other or w == "else"
                    if re.match(r"if\b", w):
                        return other and all(tailasks(lines, a, b) for a, b in arms)
                else:
                    return False
            k -= 1
        return False
    m = re.search(r"\bdt_want\b", t)
    return bool(m) and not re.search(r"&&|\|\|", t[:m.start()]) and not re.match(r"(if|elif|while)\b", t)


class Audit:
    def __init__(self, entries):
        self.entries = entries
        self.where = platdefs()
        self.table = appcalls.readtable(open(appcalls.OUT).read())
        self.stubs = set(re.findall(r"^(?:fn\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\(",
                                    open(appcalls.STUBS).read(), re.M))
        self.carried, self.views = carriage()
        self.regread = "fn dt_regread(" in open(os.path.join(DESK, "wm", "apps.hibr")).read()
        self.body = appcalls.bodies()
        self.reg = registrars(self.body)
        allfiles = sorted(set(f for e in entries for f in e["files"]))
        self.files = allfiles
        names = appstate.globals_()
        self.reads, self.writes = appstate.inventory(allfiles, names) if allfiles else ({}, {})
        self.rfile = collections.defaultdict(set)
        self.wfile = collections.defaultdict(set)
        for n, fs in self.reads.items():
            for f in fs:
                self.rfile[f].add(n)
        for n, fs in self.writes.items():
            for f in fs:
                self.wfile[f].add(n)
        # Every name any installable or the platform defines, for a call by
        # a platform prefix to a function nobody defines.
        self.defined = set(self.where)
        self.owner = collections.defaultdict(set)
        for f in allfiles:
            for r in records(f).get("functions", []):
                self.defined.add(r["name"])
                self.owner[r["name"]].add(f)
        self.kept = keptnames(allfiles)
        self.kw = keptwrites(allfiles, self.kept) if allfiles else {}
        self.byname = byname(self.table)
        self.prefixes = set(n.split("_", 1)[0] + "_" for n in self.where if "_" in n
                            and sum(1 for m in self.where if m.startswith(n.split("_", 1)[0] + "_")) >= 5)

    def joined(self, e):
        """The files of the entries this one is one process with: a bundle's
        members, joined by `# needs:` or named together by a bundle (ADR
        0050, Review 6a) -- the whole connected set, never a library or a
        command-line entry."""
        if not hasattr(self, "comp"):
            self.find, keys = components(self.entries)
            self.comp = collections.defaultdict(set)
            for x in self.entries:
                if x["files"] and iscode(x["entry"]):
                    self.comp[self.find((x["where"], x["entry"]))] |= set(x["files"])
        if not iscode(e["entry"]):
            return set()
        return self.comp.get(self.find((e["where"], e["entry"])), set())

    def needed(self, e, files=None):
        """The libraries the `# needs:` lines of e's files (or of files) name,
        each by name or by a pattern (appstate.needlibs), the copy beside the
        entry winning as in libfiles -- run in its process, and their
        registrations read as its own (dt_regread's as, Gitea #652)."""
        files = e["files"] if files is None else files
        libs = appstate.libraries()
        root = os.path.commonpath(e["files"]) if e["files"] else ""
        near = [x for x in libs if (APPS in x) == (APPS in root)]
        far = [x for x in libs if x not in near]
        names = set(os.path.basename(x) for x in near)
        libs = near + [x for x in far if os.path.basename(x) not in names]
        needs = []
        for f in files:
            for l in open(f, errors="replace"):
                m = re.match(r"^#\s*needs:\s*(.+)$", l)
                if m:
                    needs += [n for n in re.split(r"[,\s]+", m.group(1)) if n]
        return set(appstate.needlibs(needs, libs))

    def libfiles(self, e):
        """The libraries an entry's code reaches -- calls a function only a
        library defines -- and theirs in turn: they run in its process, so
        what they read and call is its. The copy beside the entry (the
        tree's for the tree, the catalogue's for the catalogue) wins."""
        if not hasattr(self, "libdef"):
            self.libdef = collections.defaultdict(set)
            for x in self.entries:
                if x["kind"] == "lib":
                    for f in x["files"]:
                        for r in records(f).get("functions", []):
                            self.libdef[r["name"]].add(f)
            for f in glob.glob(os.path.join(DESK, "lib", "*.hibr")):
                for r in records(f).get("functions", []):
                    self.libdef[r["name"]].add(f)
        root = os.path.commonpath(e["files"]) if e["files"] else ""
        own = set(r["name"] for f in e["files"] for r in records(f).get("functions", []))
        seen, todo = set(), list(e["files"])
        # And every library its `# needs:` names, by name or by a pattern,
        # whether or not anything calls into it (runtime.hibr's dt_rtlibs).
        for x in self.needed(e):
            if x not in e["files"]:
                seen.add(x)
                todo.append(x)
        while todo:
            f = todo.pop()
            facts = self.calls(f) or []
            for c in facts:
                n = c.get("name")
                if n in self.libdef and n not in own:
                    cand = self.libdef[n]
                    near = [x for x in cand if (APPS in x) == (APPS in root)] or sorted(cand)
                    for x in near[:1]:
                        if x not in seen and x not in e["files"]:
                            seen.add(x)
                            todo.append(x)
        return seen

    def calls(self, f):
        try:
            facts = records(f, "calls", arguments=tuple(sorted(set(
                ("dt_app", "dt_note", "dt_notep", "dt_notify", "dt_notifyp", "dt_has", "dt_set", "command")
                + tuple(PICTURES) + REGNAMES + tuple(self.byname))))).get("calls", [])
        except Exception as e:
            return None
        try:
            facts = facts + records(f, "refs", symbols=sorted(self.where)).get("refs", [])
        except Exception:
            pass
        return facts

    def framepolls(self, e):
        """Every function a frame path reaches (a window's _draw, _dirty,
        _idle or _awake, a pane's _draw or _rows, a strip module's _draw, a bar item's
        drawing) that polls (ispoll) with no dt_want in its own body or in
        any function of its own process it calls: [(file, line, poll,
        chain)], one for each such function, at its first poll. A dt_want
        in a caller does not count -- Video 1.11.1's video_draw asked for a
        frame while playing, which said nothing about its search -- nor
        one in the platform's bodies, which almost everything reaches."""
        if e.get("data") or e["kind"] in ("lib", "cli"):
            return []
        files = list(e["files"]) + sorted(self.joined(e) - set(e["files"])) + sorted(self.libfiles(e))
        defs, graph, polls, roots = {}, collections.defaultdict(list), collections.defaultdict(list), []
        watches = False
        watchers, webfd, opens = set(), set(), []
        for f in files:
            for r in records(f).get("functions", []):
                defs.setdefault(r["name"], f)
            cs = records(f, "calls", arguments=POLLCMDS + ("cp_pane", "cs_module", "dt_app", "dt_baridraw")).get("calls", [])
            for c in cs:
                n, o = c.get("name"), c.get("owner") or ""
                w = [a.get("text") or "" for a in (c.get("arguments") or [])]
                if not n:
                    continue
                if n == "console" and w[:1] == ["watch"] or n == "dt_watchstart":
                    watches = True
                    watchers.add(o)
                if n == "web" and w[:1] == ["fd"]:
                    webfd.add(o)
                if f in e["files"] and w and n == "dt_app":
                    opens.append(w[0] + "_open")
                if f in e["files"] and w and n in ("dt_app", "cp_pane", "cs_module"):
                    sfx = {"dt_app": ("draw", "dirty", "idle", "awake"), "cp_pane": ("draw", "rows"), "cs_module": ("draw",)}[n]
                    roots += [w[0] + "_" + x for x in sfx]
                if f in e["files"] and n == "dt_baridraw" and len(w) > 1:
                    roots.append(w[1])
                if not o:
                    continue
                graph[o].append(n)
                p, fd = ispoll(n, w)
                if p:
                    polls[o].append((f, c.get("span", {}).get("line", c.get("line", 0)), " ".join([n] + w[:1]), fd))
        if watches:
            polls = {o: [x for x in v if not x[3]] for o, v in polls.items()}
        # The engine's pipe (`web fd`) carries every answer a page gives, so
        # an entry that watches it from opening a window -- not only once
        # a frame path has come to it, as Video watched it for a title
        # playing -- is woken by the answer its web poll waits for.
        seen, todo = set(), [x for x in opens if x in defs]
        while todo:
            x = todo.pop()
            if x not in seen:
                seen.add(x)
                todo += [m for m in graph.get(x, ()) if m in defs]
        if seen & webfd & watchers:
            polls = {o: [x for x in v if not x[2].startswith("web ")] for o, v in polls.items()}

        def wanted(n):
            seen, todo = set(), [n]
            while todo:
                x = todo.pop()
                if x in seen:
                    continue
                seen.add(x)
                if "dt_want" in graph.get(x, ()):
                    return True
                todo += [m for m in graph.get(x, ()) if m in defs]
            return False
        # Down from each root, never past a function that asks for a frame
        # itself: one that polls, or whose callees do, with a dt_want in its
        # own body has said when it is to be called again. The root's own
        # dt_want is not that -- it is usually its drawing's, as Video's.
        out, chain = [], {}
        # A root that asks for its next frame on every way out has said when
        # it is to be drawn again, whatever it polls on the way.
        spans = {}
        for f in files:
            for r in records(f).get("functions", []):
                spans.setdefault(r["name"], (f, r["body"]["span"]["line"], r["body"]["span"]["endline"]))
        text = {}
        for r in list(roots):
            if r in spans:
                f, a, b = spans[r]
                text.setdefault(f, open(f, errors="replace").read().split("\n"))
                if tailasks(text[f], a, b - 1):
                    roots.remove(r)
        todo = [r for r in roots if r in defs]
        for r in todo:
            chain.setdefault(r, [r])
        while todo:
            n = todo.pop(0)
            if len(chain[n]) > 1 and "dt_want" in graph.get(n, ()):
                continue
            for m in graph.get(n, ()):
                if m in defs and m not in chain:
                    chain[m] = chain[n] + [m]
                    todo.append(m)
        # A poller reached only through one already named is that one's
        # (Video's vp_ask, asked from vp_hubpoll): one dt_want there is
        # the fix for both.
        named = set()
        for n in sorted(chain, key=lambda x: (len(chain[x]), x)):
            if polls.get(n) and not wanted(n) and not named & set(chain[n]):
                f, ln, what, _ = polls[n][0]
                out.append((f, ln, what, chain[n]))
                named.add(n)
        return out

    def keptread(self):
        """Every setting the desktop keeps once it has read what is here: its
        own (appstate.KEPT), each installable's dt_keep, and each library's
        that an installable needs (dt_reglibs) -- never one a library alone
        keeps, which the desktop never reads."""
        if not hasattr(self, "kread"):
            fs = [f for x in self.entries if x["kind"] != "lib" for f in x["files"]]
            fs += [f for f in glob.glob(os.path.join(DESK, "**", "*.hibr"), recursive=True)
                   if not f.startswith(os.path.join(DESK, "lib") + os.sep)]
            for x in self.entries:
                if x["kind"] != "lib" and x["files"]:
                    fs += self.needed(x)
            self.kread = keptnames(fs, platform=False) | set(appstate.KEPT)
        return self.kread

    def judge(self, e):
        """An entry's needs: {need: [evidence...]}, each need a kind word, and
        `change:` for one the entry itself must make."""
        need = collections.defaultdict(list)
        if e.get("data"):
            return need, {}
        mine = set(e["files"]) | self.joined(e)
        libs = self.libfiles(e) if e["kind"] != "lib" else set()
        mine |= libs
        own = set()
        for f in e["files"]:
            for r in records(f).get("functions", []):
                own.add(r["name"])
        detail = {"calls": collections.Counter(), "state": set(), "callbacks": set()}
        prefixes = set()
        for f in list(e["files"]) + sorted(libs):
            k = kindof(f)
            if k in VIEWKIND and VIEWKIND[k] not in self.views:
                need["view:" + VIEWKIND[k]].append(os.path.basename(f))
            facts = self.calls(f)
            if facts is None:
                need["change:unreadable"].append(os.path.basename(f))
                continue
            # What each function asks is there before it calls it (dt_has,
            # command -v): a name it guards may live in another installable
            # this audit does not read, so it is no vanished function.
            guarded = set()
            # A registration the desktop reads, not runs (dt_regread,
            # Decision 3): one at the top level whose words are not all
            # written out cannot be read, so the entry must write it out.
            if self.regread:
                for c in facts:
                    if (not c.get("owner") and c.get("name") in REGNAMES
                            and any(a.get("quote") == "dynamic" for a in (c.get("arguments") or []))):
                        need["change:a registration not written out:" + c["name"]].append(
                            "%s:%s" % (os.path.basename(f), c.get("line", "?")))
            for c in facts:
                w = [x.get("text") for x in (c.get("arguments") or [])]
                if c.get("name") == "dt_has" and w:
                    guarded.add((c.get("owner") or "", w[0]))
                if c.get("name") == "command" and w[:1] == ["-v"] and len(w) > 1:
                    guarded.add((c.get("owner") or "", w[1]))
            for c in facts:
                n = c.get("name") or c.get("command") or c.get("word")
                if isinstance(n, dict):
                    n = n.get("text")
                if not n:
                    continue
                if n == "dt_app":
                    args = c.get("arguments") or []
                    if args and args[0].get("text"):
                        prefixes.add(args[0]["text"])
                if n in PICTURES and n not in own and self.carried.get("pictures") != "yes":
                    verb = ((c.get("arguments") or [{}])[0].get("text") or "")
                    if not PICTURES[n] or verb in PICTURES[n]:
                        need["pictures:%s %s" % (n, verb)].append("%s:%s" % (os.path.basename(f), c.get("line", "?")))
                if n in self.where and n not in own:
                    detail["calls"][n] += 1
                    row = self.table.get(n)
                    if row is None and not self.where[n].startswith(("wm/", "widgets/", "lib/")):
                        # The Control Panel's or the saver framework's own
                        # functions a pane or a saver calls: the contract its
                        # view kind brings, not the app interface's -- met
                        # where the runtime defines it (cp_pane, sv_saver).
                        if n not in self.carried.get("rtdefs", ()):
                            need["view:api:%s" % n].append(os.path.basename(f))
                    elif row is None:
                        if not self.where[n].startswith("lib/"):
                            need["change:not in interface.tsv:" + n].append(os.path.basename(f))
                    elif row[0] == "request" and n not in self.stubs:
                        need["change:no stub:" + n].append(os.path.basename(f))
                    elif row[0] == "declare" and self.where[n] == "wm/menus.hibr":
                        pass
                    elif row[0] == "declare" and self.where[n] in ("wm/bar.hibr", "wm/strip.hibr"):
                        vk = "bar" if "bar" in self.where[n] else "strip"
                        if vk not in self.views:
                            need["view:" + vk].append(n)
                    if n in self.reg and n not in ("dt_app",) and self.where[n] != "wm/menus.hibr":
                        r = self.reg[n]
                        words = [x.get("text") or "" for x in (c.get("arguments") or [])]
                        if r == "handed" and self.carried.get("handed") == "yes":
                            pass
                        elif r == "handed" and n.startswith(("dt_note", "dt_notify")):
                            if any(w in self.defined for w in words[1:]):
                                need["handed"].append(n)
                        elif r == "handed":
                            need["handed"].append(n)
                        elif r != "hook:dt_ticker" and (self.carried.get("hook") != "yes" or r in ASKHOOKS):
                            need[r].append(n)
                elif (n not in self.defined and (c.get("owner") or "", n) not in guarded
                      and "_" in n and n.split("_", 1)[0] + "_" in self.prefixes
                      and c.get("known") == "syntax" and re.fullmatch(r"[a-z][a-z0-9]*_[a-z0-9_]+", n)):
                    need["change:calls a platform function no file defines:" + n].append(
                        "%s:%s" % (os.path.basename(f), c.get("line", "?")))
                elif (e["kind"] != "lib" and n in self.owner and not (self.owner[n] & mine) and n not in self.where
                      and n not in own
                      and not all("/lib/" in x for x in self.owner[n])):
                    need["change:calls another installable:" + n].append(
                        "%s:%s -> %s" % (os.path.basename(f), c.get("line", "?"),
                                         ",".join(sorted(os.path.basename(x) for x in self.owner[n]))))
                if n in self.byname and n not in own and f in e["files"]:
                    for a in (c.get("arguments") or []):
                        if a.get("text") in self.kept and c.get("owner") not in KEEPWRITE:
                            need["change:writes a kept setting:" + a["text"]].append(
                                "%s:%s (by name, through %s)" % (os.path.basename(f), c.get("line", "?"), n))
                if n == "dt_ticker" and kindof(f) in ("apps", "system") and self.carried.get("background") != "yes":
                    need["background"].append("%s:%s" % (os.path.basename(f), c.get("line", "?")))
            # State.
            for n in self.rfile.get(f, ()):
                k = appstate.klass(n, self.writes.get(n), appstate.WHERE.get(n, "?"))
                detail["state"].add((n, k))
                if k == "?":
                    need["change:reads unshared desktop state:" + n].append(os.path.basename(f))
                elif n in appstate.CONVERT:
                    need["convert:%s:%s" % (appstate.CONVERT[n], n)].append(os.path.basename(f))
            # A kept setting is written through dt_set, or the guard refuses
            # it in the app's own process: the file's own, once (a library
            # is judged as its own entry).
            if f in e["files"]:
                for ln, n, fn in self.kw.get(f, ()):
                    need["change:writes a kept setting:" + n].append("%s:%s (%s)" % (os.path.basename(f), ln, fn))
            for n in self.wfile.get(f, ()):
                if n in self.kept:
                    continue
                k = appstate.klass(n, self.writes.get(n), appstate.WHERE.get(n, "?"))
                if k in ("request", "shared"):
                    need["change:writes desktop state:" + n].append(os.path.basename(f))
        # A setting set through dt_set from its process: the desktop takes it
        # only if it is kept -- by the desktop, by an installable's file, or
        # by a library some installable needs, whose registrations are read
        # as that one's -- and named in the process's own text: its files,
        # those it is one process with, and the libraries they need, never
        # one only a call reaches (wm/rtserve.hibr's dt_rtmay, Gitea #652).
        if e["kind"] != "lib":
            text = set(e["files"]) | self.joined(e)
            text |= self.needed(e, sorted(text))
            words = set()
            for f in text:
                words |= set(re.findall(r"[A-Za-z0-9_]+", open(f, errors="replace").read()))
            for f in list(e["files"]) + sorted(libs):
                for c in self.calls(f) or []:
                    if c.get("name") != "dt_set":
                        continue
                    args = c.get("arguments") or []
                    for a in args[0::2]:
                        n = a.get("text") or ""
                        if a.get("quote") == "dynamic" or not re.fullmatch(r"[A-Z][A-Z0-9_]*", n):
                            continue
                        if n not in self.keptread() or n not in words:
                            need["change:sets a setting dt_set refuses from its process:" + n].append(
                                "%s:%s" % (os.path.basename(f), c.get("line", "?")))
        # Callbacks: a window's, by the prefixes its dt_app lines register.
        for f in e["files"]:
            for r in records(f).get("functions", []):
                nm = r["name"]
                for p in prefixes:
                    if nm.startswith(p + "_"):
                        kind = "_" + nm[len(p) + 1:]
                        if kind in self.carried:
                            detail["callbacks"].add(kind)
                            if self.carried[kind] != "yes":
                                need[("partly:" if self.carried[kind] == "partly" else "") + kind.lstrip("_")].append(nm)
        return need, detail

    def verdict(self, need):
        if not need:
            return "hosted now"
        ch = sorted(n for n in need if n.startswith("change:"))
        rest = sorted(n for n in need if not n.startswith("change:"))
        tr = sorted(set(track(n) for n in rest))
        if ch:
            return "needs a change"
        return "waits on " + ", ".join(tr)


def row(a, e):
    need, _ = a.judge(e)
    v = "data, never runs" if e.get("data") else a.verdict(need)
    if e["kind"] == "lib":
        # A library runs in the process of each entry that sources it, and
        # is judged there; its own row says what it brings them.
        v = "library: " + v.replace("hosted now", "brings nothing")
    if e["kind"] == "cli":
        v = "a program already: never hosted"
    ch = [n[len("change:"):] for n in sorted(need) if n.startswith("change:")]
    wt = collections.defaultdict(list)
    for n in sorted(need):
        if not n.startswith("change:"):
            wt[track(n)].append(n)
    return v, ch, wt, need


def shortlist(xs, k=6):
    xs = list(xs)
    return ", ".join(xs[:k]) + (" (+%d)" % (len(xs) - k) if len(xs) > k else "")


def main():
    args = sys.argv[1:]
    if "--carriage" in args:
        # What another tree carries (a track's worktree), read-only: the
        # same derivation, so a track that lands moves the verdicts here.
        base = carriage()[0]
        for d in args[args.index("--carriage") + 1:]:
            desk = os.path.join(os.path.abspath(d), "programs", "desktop")
            c, v = carriage(desk)
            more = sorted(k for k in c if c[k] != base.get(k) and c[k] != "no")
            ow = re.search(r"^dt_appfn\(\).*(dt_rv|DT_RTHOST)", open(os.path.join(desk, "wm/seam.hibr")).read(), re.M)
            print("%s: views %s; carried beyond this tree: %s%s" % (d, " ".join(sorted(v)), " ".join(
                "%s(%s)" % (k, c[k]) for k in more) or "nothing",
                " -- its dt_appfn sends every hosted owner's call across, which is counted as carried for every "
                "kind not met by a push: a route, not proof each kind's answer is handled" if ow else ""))
        return 0
    if "--root" in args:
        base = os.path.abspath(args[args.index("--root") + 1])
        entries = tree_entries(base, os.path.basename(base))
    elif "--check" in args:
        entries = tree_entries()
    else:
        entries = tree_entries() + (catalogue_entries() if os.path.isdir(APPS) else [])
    if "--detail" in args:
        want = args[args.index("--detail") + 1:]
        entries = [e for e in entries if e["entry"] in want or any(w in e["entry"] for w in want)]
    a = Audit(entries)
    if "--polls" in args:
        return polls(a, entries)
    rows = [(e, row(a, e)) for e in entries]
    if "--check" in args:
        return check(a, rows)
    if "--detail" in args:
        for e, (v, ch, wt, need) in rows:
            _, d = a.judge(e)
            print("== %s (%s %s): %s" % (e["entry"], e["where"], e["version"], v))
            print("   files: %s" % ", ".join(os.path.relpath(f, os.path.dirname(os.path.dirname(f))) for f in e["files"]))
            for n, c in sorted(d.get("calls", {}).items()):
                # What the runtime itself defines for a pane, a saver or the
                # panel (cp_pane, sv_saver, panel_goto) has no row: it is
                # the view kind's contract, met in the app's own process.
                r = a.table.get(n, ("runtime" if n in a.carried.get("rtdefs", ()) else "?", "", "-"))
                ans = [l.split("\t")[5] for l in open(appcalls.OUT) if l.split("\t")[1:2] == [n]]
                print("   call  %-22s %4d  %-8s %-7s %s" % (n, c, r[0], ans[0] if ans else "-", a.where.get(n, "?")))
            for k in sorted(d.get("callbacks", ())):
                print("   back  %-22s %s" % (k, {"yes": "carried", "partly": "partly carried (%s)" % track(k.lstrip("_"))}.get(a.carried.get(k), "not carried yet (%s)" % track(k.lstrip("_")))))
            for n, k in sorted(d.get("state", ())):
                print("   reads %-22s %s" % (n, k))
            for n in sorted(need):
                print("   need  %s: %s" % (n, shortlist(need[n], 4)))
            for f, ln, what, ch in a.framepolls(e):
                print("   poll  %s:%s %s, from %s, with no dt_want" % (os.path.basename(f), ln, what, " > ".join(ch)))
        return 0
    head = hdr(a, rows)
    print(head)
    out = []
    for e, (v, ch, wt, need) in rows:
        waits = "; ".join("%s: %s" % (t, shortlist(sorted(set(wt[t])), 5)) for t in sorted(wt))
        out.append((e["entry"], e["where"], e["version"], v, "; ".join(shortlist(sorted(set(need["change:" + c])), 2) and
                    "%s (%s)" % (c, shortlist(sorted(set(need["change:" + c])), 2)) for c in ch) or "-", waits or "-"))
    if "--tsv" in args:
        with open(args[args.index("--tsv") + 1], "w") as o:
            o.write("# entry\twhere\tversion\tverdict\tchange it needs\twaits on\n")
            for r in out:
                o.write("\t".join(r) + "\n")
    if "--md" in args:
        with open(args[args.index("--md") + 1], "w") as o:
            o.write(head.replace("\n", "  \n") + "\n\n")
            o.write("| entry | where | version | verdict | change it needs | waits on (track: what) |\n|---|---|---|---|---|---|\n")
            for r in out:
                o.write("| " + " | ".join(x.replace("|", "/") for x in r) + " |\n")
    short = lambda v: v.split(" on ")[0] if v.startswith("waits") else v.split(":")[0] if v.startswith("library") else v
    for w in sorted(set(r[1] for r in out)):
        c = collections.Counter(short(r[3]) for r in out if r[1] == w)
        print("verdicts, %s: %s" % (w, ", ".join("%s %d" % kv for kv in sorted(c.items()))))
    byname = {}
    for r in out:
        if r[1] == "catalogue" or r[0] not in byname:
            byname[r[0]] = r
    c = collections.Counter(short(r[3]) for r in byname.values())
    print("verdicts, each entry once (the catalogue's copy where both have one): %s" % (
        ", ".join("%s %d" % kv for kv in sorted(c.items()))))
    for r in out:
        print("%-34s %-9s %-9s %-24s %s | %s" % (r[0][:34], r[1][:9], r[2][:9], r[3][:24], r[4][:70], r[5][:90]))
    return 0


def polls(a, entries):
    """Every frame-path poll with no dt_want (Audit.framepolls), by entry,
    each where it is: the tree's fail --check, the catalogue's are its
    maintainers' to fix and only reported."""
    n = 0
    for e in entries:
        got = a.framepolls(e)
        if not got:
            continue
        print("%s (%s %s):" % (e["entry"], e["where"], e["version"]))
        for f, ln, what, ch in got:
            n += 1
            print("  %s:%s  %s, reached from %s, asks for no next frame" % (
                os.path.relpath(f, APPS) if f.startswith(APPS + os.sep) else os.path.relpath(f, ROOT)
                if f.startswith(ROOT + os.sep) else f, ln, what, " > ".join(ch)))
    print("%d frame-path polls with no dt_want" % n)
    return 0


def hdr(a, rows):
    def git(d, *cmd):
        return subprocess.run(["git", "-C", d] + list(cmd), capture_output=True, text=True).stdout.strip()
    s = "hostaudit: tree %s" % git(ROOT, "rev-parse", "--short", "HEAD")
    if os.path.isdir(APPS):
        dirty = git(APPS, "status", "--porcelain")
        s += "; catalogue %s at %s%s" % (APPS, git(APPS, "rev-parse", "--short", "HEAD"),
                                         " (dirty: %d paths)" % len(dirty.splitlines()) if dirty else " (clean)")
    s += "\ncarried for a hosted process now: views %s; window callbacks %s" % (
        " ".join(sorted(a.views)) or "none",
        " ".join(sorted(k for k, v in a.carried.items() if v == "yes" and k.startswith("_"))))
    s += "\npartly (some of the desktop's calling sites route a hosted window, some do not): %s" % (
        " ".join(sorted(k for k, v in a.carried.items() if v == "partly")))
    s += "\nnot carried yet: %s" % " ".join(sorted(k for k, v in a.carried.items() if v == "no" and isinstance(v, str)))
    if a.regread:
        s += ("\nglobal, for every entry: registrations are read, not run (Decision 3: dt_regread, every "
              "top-level declaration, cp_pane and opener read by inspect with its words and a kept "
              "setting's default line); the scans take it at the flip")
    else:
        s += ("\nglobal, for every entry: registrations are still run, not read (Decision 3: dt_app, cp_pane, "
              "cs_module, dt_baritem, dt_keep read by inspect at scan): not built in this tree")
    return s


# The tree's half as a gate (tests/appcalls.py): a call by a platform prefix
# to a function no file defines fails outright -- appcalls' table cannot see
# it, since it reads only names the platform defines -- and the calls one
# installable makes into another separate one are held to this many and
# only lowered (each is converted before the flip, ADR 0050 Review 6a).
CROSS = 23


def check(a, rows):
    fails = 0
    cross = 0
    sets = [("tree", tree_entries())]
    if os.path.isdir(APPS):
        sets.append(("catalogue", catalogue_entries()))
    for where, es in sets:
        got = groups(es)
        if got != sorted(GROUPS[where]):
            print("FAIL the processes `# needs:` joins in the %s are not the ones reviewed (GROUPS): "
                  "new %s, gone %s" % (where, sorted(set(got) - set(GROUPS[where])),
                                       sorted(set(GROUPS[where]) - set(got))))
            fails += 1
    for e, (v, ch, wt, need) in rows:
        for n in sorted(need):
            if n.startswith("change:calls a platform function no file defines:"):
                print("FAIL %s calls %s, a platform-shaped name no file defines: %s" % (
                    e["entry"], n.rsplit(":", 1)[1], shortlist(need[n], 3)))
                fails += 1
            if n.startswith("change:calls another installable:"):
                cross += len(need[n])
                print("  %s: %s" % (e["entry"], shortlist(need[n], 3)))
            if n.startswith("change:writes a kept setting:"):
                print("FAIL %s writes %s, a kept setting, not through dt_set -- refused in its own process: %s" % (
                    e["entry"], n.rsplit(":", 1)[1], shortlist(sorted(set(need[n])), 4)))
                fails += 1
            if n.startswith("change:sets a setting dt_set refuses from its process:"):
                print("FAIL %s sets %s through dt_set, which its process may not: kept by none the desktop "
                      "reads, or named in none of its files or the libraries its `# needs:` names: %s" % (
                          e["entry"], n.rsplit(":", 1)[1], shortlist(sorted(set(need[n])), 4)))
                fails += 1
            if n.startswith("change:unreadable"):
                print("FAIL %s: inspect could not read %s" % (e["entry"], shortlist(need[n])))
                fails += 1
    # A poll from a frame path that asks for no next frame (Audit.framepolls).
    for e, _ in rows:
        for f, ln, what, ch in a.framepolls(e):
            print("FAIL %s polls (%s) at %s:%s from %s and asks for no next frame: in its own process it is "
                  "called again only when something unrelated wakes it -- dt_want while it waits" % (
                      e["entry"], what, os.path.relpath(f, ROOT), ln, " > ".join(ch)))
            fails += 1
    if cross > CROSS:
        print("FAIL %d calls from one installable into a separate one, more than the %d held to: "
              "in a process of its own the guard is false and the feature goes quiet (ADR 0050, Review 6a)"
              % (cross, CROSS))
        fails += 1
    elif cross < CROSS:
        print("note: %d calls into a separate installable, under the %d held to: lower CROSS in tools/hostaudit.py"
              % (cross, CROSS))
    print("\n%d passed, %d failed" % (len(rows) - fails, fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
