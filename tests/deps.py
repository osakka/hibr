#!/usr/bin/env python3
"""What an installable file may reach outside itself, checked by reading.

    python3 tests/deps.py

The catalogue installs a desktop file into any of four scopes (ADR 0045),
and the user scope is read before the shipped copy -- so a file that only
works where the shipped tree put it breaks the moment somebody installs it.
That is how Calendar from the catalogue replaced a working app with one
that could not load, and the owner's desktop came up on
`source: .../apps/../lib/pim.hibr: No such file or directory` (Gitea #262).

So everything an installable file reaches outside itself has to be
something that is there in every scope. Three rules, each a check here:

1. **No path from its own location.** `${BASH_SOURCE%/*}/..` is right in
   the shipped tree, where apps/ and lib/ are siblings, and wrong in every
   other scope. What the desktop ships is reached through `$DT_HERE`;
   a file's own resources through `${DT_SRC%.hibr}/`.

2. **A library it sources is one the desktop loads.** A library marks
   itself with a `*_LIBDONE=1` line and `dt_libs` loads every such file
   from the shipped lib/ before any app, so an app's own guarded source is
   never reached. A sourced file without the mark would be loaded by
   nobody but the app.

3. **Another installable only behind a guard in the same function** --
   `dt_has`, `dt_needs` or `command -v`, or asked of the desktop by name
   (`dt_offers`, and `dt_instcall`, which runs only what is offered: ADR
   0050, where a guard in a process of its own sees only its file) -- unless the callee is part of the
   platform, which a file says of itself with a `# platform:` line in its
   header, or of the same entry -- an owner and its `# part:`s, which are
   installed together (the Control Panel, every pane's framework; the saver
   framework). That is what keeps a link between two apps an optional
   integration rather than a dependency nothing resolves: a person can
   install or remove either, and the other does less rather than breaking.

Which kinds are installable is read from the catalogue's own CAT_KEXT --
every kind whose files end in .hibr -- so a kind added later is covered
without an edit here. Every fact comes from inspect: functions, calls (with
the arguments of the guard and source commands), refs, and vars for a path
built from BASH_SOURCE. `${0%/*}` is still found in the text, since vars
leaves positional parameters out. A guard that names any function of a
file covers calls to every function of that file, since it has asked
whether that file is loaded.
"""
import glob
from inspectlib import functions, records
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DESK = os.path.join(ROOT, "programs", "desktop")

ARGS = ("command", "dt_has", "dt_needs", "dt_offers", "dt_instcall", ".", "source")
OWNZERO = re.compile(r"\$\{0%/\*\}")
LIBSRC = re.compile(r'"?\$DT_HERE/lib/([a-z][a-z0-9]*)\.hibr"?')
MARK = re.compile(r"^[A-Z][A-Z0-9]*_LIBDONE=1$")


def kinds():
    """The script kinds, from the catalogue's own table of extensions."""
    src = open(os.path.join(ROOT, "programs", "catalogue.hibr")).read()
    m = re.search(r"declare -gA CAT_KEXT=\((.*?)\n\)", src, re.S)
    return sorted(k for k, e in re.findall(r"\[([a-z-]+)\]=(\S+)", m.group(1))
                  if e == ".hibr")


def code(line):
    """A line with its comment taken off, or empty for a comment line."""
    if line.lstrip().startswith("#"):
        return ""
    return line.split(" #", 1)[0]


def defs(path):
    return {f['name'] for f in functions(path)
            if re.fullmatch(r"[a-z][a-z0-9]*_[a-z0-9_]+", f['name'])}


def guarded(call):
    """The name a guard call asks about, when it is written out literally."""
    words = [a["text"] if a["quote"] != "dynamic" else None for a in call["arguments"]]
    if call["name"] == "command":
        return words[1] if words[:1] == ["-v"] and len(words) > 1 else None
    if call["name"] in ("dt_has", "dt_offers", "dt_instcall"):
        return words[0] if words else None
    if call["name"] == "dt_needs":
        return words[1] if len(words) > 1 else None
    return None


def sourced(call):
    """The library a source call reads from the shipped lib/, if it is one."""
    if call["name"] not in (".", "source") or not call["arguments"]:
        return None
    m = LIBSRC.fullmatch(call["arguments"][0]["text"] or "")
    return m.group(1) if m else None


def ownpath(path):
    """The lines that build a path from this file's own location."""
    src = open(path, "rb").read()
    return {v["span"]["line"] for v in records(path, "vars")["vars"]
            if v["name"] == "BASH_SOURCE" and v["exact"]
            and src[v["span"]["start"]:v["span"]["end"]] == b"${BASH_SOURCE%/*}"
            and src[v["span"]["end"]:v["span"]["end"] + 3] == b"/.."}


def platform(path):
    """Whether a file says in its header that it is part of the desktop."""
    for l in open(path, errors="replace"):
        if not l.startswith("#"):
            return False
        if l.startswith("# platform:"):
            return True
    return False


def main():
    K = kinds()
    inst = sorted(f for k in K
                  for f in glob.glob(os.path.join(DESK, k, "**", "*.hibr"),
                                     recursive=True))
    core = [f for f in glob.glob(os.path.join(DESK, "wm", "*.hibr")) +
            glob.glob(os.path.join(DESK, "widgets", "*.hibr")) +
            glob.glob(os.path.join(DESK, "lib", "*.hibr")) +
            [os.path.join(DESK, "desktop.hibr"),
             os.path.join(DESK, "session.hibr")]]
    plat = [f for f in inst if platform(f)]
    given = set().union(*[defs(f) for f in core + plat])
    owner = {}
    for f in inst:
        if f in plat:
            continue
        for d in defs(f) - given:
            owner.setdefault(d, set()).add(f)
    # An entry and its parts are one unit: a part goes where its owner goes
    # (ADR 0047), so a call between them can never be left with nothing to
    # call -- the Sound pane calling its own watcher needs no guard (Gitea
    # #388). Read from each owner's `# part:` lines.
    unit = {f: {f} for f in inst}
    for f in inst:
        for l in open(f, errors="replace"):
            m = re.match(r"#\s*part:\s*(\S+)", l)
            if m:
                q = os.path.join(DESK, m.group(1))
                if q in unit:
                    u = unit[f] | unit[q]
                    for x in u:
                        unit[x] = u
    libs = {os.path.basename(f)[:-5] for f in glob.glob(os.path.join(DESK, "lib", "*.hibr"))
            if any(MARK.match(l.rstrip("\n")) for l in open(f, errors="replace"))}
    rel = lambda p: os.path.relpath(p, DESK)
    fails = []
    checked = asked = 0
    for g in inst:
        calls = records(g, 'calls', arguments=ARGS)['calls']
        evidence = calls + records(g, 'refs', symbols=owner)['refs']
        byline, guardsat, libsat = {}, {}, {}
        for fact in evidence:
            if fact['known'] == 'syntax' and fact.get('name') in owner:
                byline.setdefault(fact['span']['line'], []).append(fact)
        for call in calls:
            if call['known'] != 'syntax' or call['name'] not in ARGS:
                continue
            if 'arguments' not in call:
                sys.exit("%s: the producer gave no call arguments; it is older than this check" % rel(g))
            asked += 1
            n = call['span']['line']
            if guarded(call):
                guardsat.setdefault(n, []).append((call.get('owner') or '', guarded(call)))
            if sourced(call):
                libsat.setdefault(n, []).append(sourced(call))
        own = ownpath(g)
        guards = {}
        for n, line in enumerate(open(g, errors="replace"), 1):
            s = code(line)
            if not s.strip():
                continue
            checked += 1
            if n in own or OWNZERO.search(s):
                fails.append("%s:%d: builds a path from its own location, which "
                             "is only right in the shipped tree -- use $DT_HERE"
                             % (rel(g), n))
            for lib in libsat.get(n, []):
                if lib not in libs:
                    fails.append("%s:%d: sources lib/%s.hibr, which has no "
                                 "*_LIBDONE=1 line, so the desktop does not load it"
                                 % (rel(g), n, lib))
            inline = set()
            for scope, name in guardsat.get(n, []):
                guards.setdefault(scope, set()).add(name)
                inline.add(scope)
            seen = set()
            for fact in sorted(byline.get(n, []), key=lambda f: f['span']['start']):
                tok = fact['name']
                scope = fact.get('owner') or ''
                if (scope, tok) in seen:
                    continue
                seen.add((scope, tok))
                fs = owner[tok]
                covered = set().union(*(owner.get(x, set()) for x in guards.get(scope, set())))
                if fs & unit[g] or scope in inline or fs & covered:
                    continue
                fails.append("%s:%d: calls %s, from %s, with no guard in this "
                             "function -- dt_has, dt_needs or command -v"
                             % (rel(g), n, tok, ", ".join(sorted(rel(x) for x in fs))))
    if not asked:
        sys.exit("no guard or source call was read: the check found nothing to check")
    for f in fails:
        print("FAIL " + f)
    print("%d installable files in %s, %d of them platform; %d lines read"
          % (len(inst), " ".join(K), len(plat), checked))
    print("\n%d passed, %d failed" % (checked - len(fails), len(fails)))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
