#!/usr/bin/env python3
"""The suites a change reaches, and optionally run just those.

    python3 tests/affected.py                 # what the working tree changed
    python3 tests/affected.py --since v0.49   # what changed since a ref
    python3 tests/affected.py PATH...         # what these paths reach
    python3 tests/affected.py --run [...]     # and run them with tests/all.py
    python3 tests/affected.py --why [...]     # say which path chose each

This is the release gate: `--since <last tag> --run`, with the desktop's
suites narrowed by tests/coverage.tsv (which functions each suite was seen
calling). The full run, tests/all.py, is the daily one, because this reads
dependencies from the tree, and a dependency it cannot see -- a script
reaching a module through a string it builds -- it does not know about.

What a suite reaches is worked out, not listed. Each suite names the modules
it loads directly (SUITE_MODS below; the desktop suites also take every
`need`/`mod load` in programs/desktop). Each module's own `hibr_require`
calls are read from its source and resolved through the `hibr_provide`
calls of the others, so a change to mods/console reaches hvi.py because hvi
requires "display" and console provides it. The shell itself, include/,
the Makefile and tests/screen.py reach everything. A path this does not
recognise reaches everything too: guessing small is how a skipped suite
reports success.
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from all import SUITES  # noqa: E402
import covmap  # noqa: E402

SUITE_MODS = {
    "console": ["console"],
    "cat": ["cat"],
    "contain": ["contain"],
    "most": ["console", "most"],
    "hvi": ["console", "hvi"],
    "mon": ["console", "mon"],
    "mtr": ["console", "trace"],
    "editor": [],
    "term_diff": ["term"],
    "desktop_basics": [],
    "desktop_windows": [],
    "desktop_pictures": [],
    "desktop_session": [],
    "apps_panel": [],
    "apps_panes": [],
    "apps_reach": [],
    "apps_office": [],
    "apps_write": [],
    "apps_core": [],
    "apps_more": [],
    "uifuzz": [],
    "strictvars": [],
    "html_tree": ["html"],
    "mail": ["email"],
    "mailapp": ["email", "html", "db"],
    "md_spec": ["md"],
    "dav": ["dav"],
    "archives": ["archive", "inflate"],
    "fetch": ["fetch", "inflate"],
    "webserve": ["webserve", "sha256"],
    "web": ["web"],
    "media": ["media"],
    "sound": ["media"],
    "pim": ["pim", "dav"],
    "contacts": ["pim", "dav", "email", "db"],
    "contactscmd": ["pim", "dav", "db"],
    "calapp": ["pim", "dav", "email", "db"],
    "pim_rrule": ["pim"],
    "uni_bidi": ["uni"],
    "uni_shape": ["uni"],
    "hcal_icu": ["hcal"],
    "salat_adhan": ["salat"],
    "vw_crypto": ["vw"],
    "vw": ["vw", "dav"],
    "vault": ["vw", "dav"],
    "sixel": ["console", "img", "media"],
    "kitgfx": ["console", "img"],
    "pdfapp": ["pdf", "img", "console"],
    # blitfr.c is shared source too, compiled into the console and hold:
    # the frame socket's one copy of the wire.
    "holdpix": ["console", "img", "hold", "term", "pty", "blitfr"],
    "dmabuf": ["hold", "term", "pty", "blitfr"],
    "frames": ["frames", "console", "hold", "term", "pty", "blitfr"],
    "holdrenew": ["frames", "console", "hold", "pty", "term", "blitfr"],
    "native": ["frames", "console", "hold", "pty", "blitfr"],
    "holdlock": ["console", "hold", "pty", "term"],
    "holdseam": ["frames", "console", "img", "hold", "pty", "term", "blitfr"],
    "hostpix": ["frames", "console", "img", "hold", "pty", "term", "blitfr", "zygote", "fdmsg"],
    # inflate.c is not a module of its own: it is shared source, the prompt
    # module's own, which the archive module compiles in as well. Naming it
    # here is what makes a change to it reach this suite.
    "archive": ["archive", "inflate"],
    "appmgr": ["dav", "archive", "inflate"],
    "upgrade": ["dav"],
    "superdrag": ["console"],
    "hoverwant": ["console"],
    "traymod": ["dbus", "console"],
    "keepawake": ["frames", "dbus", "console", "hold", "pty", "blitfr"],
    "natscale": ["frames", "console", "hold", "pty", "term", "blitfr"],
    "glyphsets": ["console", "hold", "pty", "term", "blitfr"],
    "widgetroles": ["console"],
    "hostkinds": ["zygote", "pty", "fdmsg", "console"],
    "hostparts": ["zygote", "pty", "fdmsg", "console"],
    # Every app process is forked from the zygote and asks the desktop for
    # its terminals' programs (ADR 0050); fdmsg.c is shared source, compiled
    # into pty and zygote.
    "zygote": ["zygote", "pty", "fdmsg", "term", "console"],
    "hosted": ["zygote", "pty", "fdmsg", "console"],
    "hostfail": ["zygote", "pty", "fdmsg", "console"],
    "rtchan": ["zygote", "pty", "fdmsg", "console"],
    "onset": ["zygote", "pty", "fdmsg", "console"],
    "hostmenus": ["zygote", "pty", "fdmsg", "console"],
    "hostedit": ["zygote", "pty", "fdmsg", "term", "console"],
    "hostconv": ["zygote", "pty", "fdmsg", "console"],
    "hostfield": ["zygote", "pty", "fdmsg", "console"],
    "isolation": ["zygote", "pty", "fdmsg", "console"],
}
APPS = ("apps_panel", "apps_panes", "apps_reach", "apps_office", "apps_write", "apps_core", "apps_more")
DESK = ("desktop_basics", "desktop_windows", "desktop_pictures", "desktop_session")
DESKTOP = DESK + ("vault",) + APPS + ("uifuzz", "strictvars", "mailapp", "contacts", "calapp",
                                         "sound", "net", "bt", "archives", "holdrenew", "native",
                                         "traymod", "rtchan", "onset", "stale", "audience", "appseam", "inputlat", "saverload", "superdrag", "hoverwant", "hosted", "hostfail", "hostmenus", "hostkinds", "hostparts", "hostedit", "hostconv", "hostfield", "regread", "zygote",
                                         "isolation", "keepawake", "natscale", "widgetroles", "hostpix")
EVERYTHING = ("src/", "include/", "Makefile", "tests/screen.py",
              "tests/all.py", "deploy.sh")


def module_of(path):
    """The module a path under mods/ belongs to, or None for a shared header."""
    rest = path[len("mods/"):]
    if "/" in rest:
        return rest.split("/")[0]
    if rest.endswith(".c"):
        return rest[:-2]
    return None


def sources(mod):
    """The C sources and headers of one module."""
    d = os.path.join(ROOT, "mods", mod)
    if os.path.isdir(d):
        return [os.path.join(d, f) for f in sorted(os.listdir(d))
                if f.endswith((".c", ".h"))]
    f = d + ".c"
    return [f] if os.path.exists(f) else []


def graph():
    """Each module's required interfaces, and the module providing each."""
    req, prov = {}, {}
    names = set()
    for e in os.listdir(os.path.join(ROOT, "mods")):
        if os.path.isdir(os.path.join(ROOT, "mods", e)):
            names.add(e)
        elif e.endswith(".c"):
            names.add(e[:-2])
    for m in names:
        req[m] = set()
        for f in sources(m):
            t = open(f, errors="replace").read()
            req[m] |= set(re.findall(r'hibr_require\(s, "([a-z]+)"', t))
            for i in re.findall(r'hibr_provide\(s, "([a-z]+)"', t):
                prov[i] = m
    return req, prov


def resolve(name, prov):
    """A `need` name is an interface or a module; the module either way."""
    return prov.get(name, name)


def desktop_mods(req, prov):
    """Every module the desktop's scripts ask for by name, anywhere on a line."""
    out = set()
    for d, _, fs in os.walk(os.path.join(ROOT, "programs", "desktop")):
        for f in fs:
            if f.endswith(".hibr"):
                t = open(os.path.join(d, f), errors="replace").read()
                for n in re.findall(r"\b(?:need|mod load) ([a-z]+)\b", t):
                    if resolve(n, prov) in req:
                        out.add(resolve(n, prov))
    return out


def reach(req, prov):
    """suite -> every module it reaches, following requires to providers."""
    out = {}
    extra = desktop_mods(req, prov)
    for s in SUITES:
        if s == "run.sh":
            continue
        todo = list(SUITE_MODS.get(s, []))
        if s in DESKTOP:
            todo += sorted(extra)
        seen = set()
        while todo:
            m = todo.pop()
            if m in seen:
                continue
            seen.add(m)
            todo += [resolve(i, prov) for i in req.get(m, ())]
        out[s] = seen
    return out


def header_mods(path, req, prov):
    """The modules a shared header under mods/ reaches: its users, its provider."""
    base = os.path.basename(path)
    hit = set()
    for m in req:
        for f in sources(m):
            if re.search(r'#include\s+"(\.\./)?%s"' % re.escape(base),
                         open(f, errors="replace").read()):
                hit.add(m)
    return hit


def veronly(path, base):
    """Whether a change to include/hibr.h is the release's own version line
    and nothing else: every release makes it, and it changes no behaviour."""
    if path != "include/hibr.h":
        return False
    d = subprocess.run(["git", "diff", "-U0", base or "HEAD", "--", path],
                       cwd=ROOT, capture_output=True, text=True).stdout
    lines = [l for l in d.splitlines() if l[:1] in "+-"
             and not l.startswith(("+++", "---"))]
    return bool(lines) and all(re.match(r'^[+-]#define HIBR_VER "[0-9.]+"$', l)
                               for l in lines)


# The desktop's libraries a command outside it sources too: the coverage
# map sees only the desktop's suites calling them.
LIBCMD = {"programs/desktop/lib/pim.hibr": "contactscmd",
          "programs/desktop/lib/pimsync.hibr": "contactscmd"}


def suites_for(path, req, prov, where, desk=None, since=None):
    """The suites one changed path reaches, and a word on why."""
    hit, because = path_suites(path, req, prov, where, desk, since)
    if path in LIBCMD:
        return hit | {LIBCMD[path]}, because + "; and the command that sources it"
    return hit, because


def path_suites(path, req, prov, where, desk=None, since=None):
    """suites_for, before LIBCMD."""
    if veronly(path, since):
        return set(), "the release's version line"
    if path.startswith(EVERYTHING) or path == "include":
        return set(SUITES), "the shell or the harness"
    if path.endswith(".md"):
        return {"run.sh"}, "documentation (530-docs)"
    if path.startswith("mods/"):
        m = module_of(path)
        mods = {m} if m else header_mods(path, req, prov)
        if not mods:
            return set(SUITES), "a mods/ file nothing includes by name"
        hit = {s for s, r in where.items() if r & mods}
        return hit | {"run.sh"}, "module " + ", ".join(sorted(mods))
    if path.startswith("programs/desktop/"):
        if desk:
            hit, because = covmap.reach(path, desk, SUITES)
            if hit is not None:
                return hit, because
            return (set(DESKTOP) | covmap.callers() | set(covmap.READERS),
                    "the desktop: " + because)
        return set(DESKTOP) | covmap.callers() | set(covmap.READERS), "the desktop"
    if path.startswith("tests/"):
        n = os.path.basename(path)
        s = n[:-3] if n.endswith(".py") else None
        if s in SUITES:
            return {s}, "the suite itself"
        if n == "apps.py":
            return set(APPS), "the apps suite, run as its parts"
        if n == "desktop.py":
            return set(DESK), "the desktop suite, run as its parts"
        if n == "appslice.py":
            return set(APPS) | set(DESK), "the cutter both suites run their parts through"
        if n.endswith((".t", ".expected", ".hibr")) or n == "run.sh":
            return {"run.sh"}, "the C-side harness"
        if n == "coverage.tsv":
            return set(), "the coverage map, which only narrows"
        if n in ("affected.py", "census.py", "asan.py", "diff.py",
                 "corpus.py", "fuzz.py", "covmap.py"):
            return set(), "a tool, not a suite"
        if n == "ldapserve.py":
            return {"webserve"}, "the directory webserve's suite logs in against"
        if n == "idlepass.py":
            return set(), "a check run alone, after the gate"
    if path == "programs/vw.hibr":
        return {"vw", "vault", "run.sh"}, "the vw command"
    if path == "programs/contacts.hibr":
        return {"contactscmd", "run.sh"}, "the contacts command"
    if path == "programs/catalogue.hibr":
        return {"appmgr", "upgrade", "glyphsets", "run.sh"}, "the application manager"
    if path.startswith(("docs/", "examples/", "programs/")):
        return {"run.sh"}, "documentation, an example or a program (530/540)"
    # The surveys tests/appcalls.py runs: a change to one is a change to
    # what that suite checks, not something outside the suites.
    if path in ("tools/appcalls.py", "tools/appstate.py", "tools/callsites.py",
                "tools/seamcalls.py", "tools/hostaudit.py"):
        return {"appcalls"}, "a survey tests/appcalls.py runs"
    if path.startswith(("packaging/", "tools/", ".git")) or path in (
            "LICENSE", "COPYING", "TRADEMARKS", ".gitignore"):
        return set(), "outside what the suites run"
    return set(SUITES), "a path this does not recognise"


def changed(since):
    """Paths changed in the working tree, or since a ref, plus untracked ones."""
    cmd = ["git", "diff", "--name-only"] + ([since] if since else ["HEAD"])
    out = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                         check=True).stdout.split()
    out += subprocess.run(["git", "ls-files", "--others", "--exclude-standard"],
                          cwd=ROOT, capture_output=True, text=True,
                          check=True).stdout.split()
    return sorted(set(out))


def ancestor(a, b):
    """Whether commit a is b or one of b's ancestors."""
    return subprocess.run(["git", "merge-base", "--is-ancestor", a, b],
                          cwd=ROOT, capture_output=True).returncode == 0


def deskbase(since):
    """What a desktop change is measured from, and the paths that adds.

    The coverage map knows the calls as they were when it was taken, so a
    desktop file or a suite changed since then is part of the change even
    when it is older than the ref asked about: from the map's commit, never
    from anything later. A map not taken in this history is none."""
    commit, _ = covmap.load()
    if not commit or not ancestor(commit, "HEAD"):
        return None, []
    base = since or "HEAD"
    if ancestor(base, commit):
        return base, []
    more = subprocess.run(["git", "diff", "--name-only", commit, base, "--",
                           "programs/desktop", "tests"], cwd=ROOT,
                          capture_output=True, text=True,
                          check=True).stdout.split()
    return commit, more


def main():
    args = sys.argv[1:]
    run = "--run" in args
    why = "--why" in args
    since = None
    if "--since" in args:
        i = args.index("--since")
        since = args[i + 1]
        del args[i:i + 2]
    given = [a for a in args if not a.startswith("--")]
    paths = given or changed(since)
    desk, wider = deskbase(since)
    if not given:
        paths = sorted(set(paths) | set(wider))
    req, prov = graph()
    where = reach(req, prov)
    pick = set()
    for p in paths:
        hit, because = suites_for(os.path.normpath(p), req, prov, where, desk,
                                  since)
        pick |= hit
        if why:
            print("%-50s %-28s %s" % (p, because, " ".join(
                s for s in SUITES if s in hit) or "-"))
    order = [s for s in SUITES if s in pick]
    if not run:
        print(" ".join(order) if order else "nothing to run")
        return
    if not order:
        print("nothing to run")
        return
    sys.exit(subprocess.run([sys.executable, os.path.join(HERE, "all.py")]
                            + order, cwd=ROOT).returncode)


if __name__ == "__main__":
    main()
