#!/usr/bin/env python3
"""tools/catalogue.py -- which files of this tree are entries or parts of hibr's catalogue, and where each goes there.

    python3 tools/catalogue.py --check      packaging/catalogue names every file it should, and no other
    python3 tools/catalogue.py --write      write it

packaging/catalogue is what the packager (hibr-distributor) publishes from at a
version tag: a file and its place in the catalogue on each line, a tab between
them. Everything a desktop scans for under programs/desktop is one, and all of
catalogue/, which holds what this tree does not ship: apps whose only home is
here. What is not published says so below, with the reason.
"""
import os, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIST = os.path.join(HERE, "packaging", "catalogue")
KINDS = ("apps", "system", "control-panel", "control-strip", "menubar", "savers", "themes", "colours", "lang", "lib", "bundles", "glyphs", "cli")
KEEP = {
    "control-panel/adminaccess.hibr": "the package's own: it needs the helper the package installs",
    "control-panel/wallpaper.hibr": "the wallpaper picker, a part of the desktop that the package brings",
    "lang/xx.json": "a pseudo-language, for testing translations",
    "lang/xy.json": "the same, read right to left",
}


def platform(path):
    """Whether a script says it is the desktop's own, which the package alone brings."""
    if not path.endswith(".hibr"):
        return False
    with open(path, encoding="utf-8") as f:
        for l in f:
            if not l.startswith("#"):
                return False
            if l.startswith("# platform:"):
                return True
    return False


def wanted():
    """Each catalogue place and the file that goes there."""
    out = {}
    for top in ("programs/desktop", "catalogue"):
        base = os.path.join(HERE, top)
        for d, ds, fs in os.walk(base):
            ds.sort()
            for f in sorted(fs):
                full = os.path.join(d, f)
                rel = os.path.relpath(full, base)
                if "/" not in rel or rel.split("/")[0] not in KINDS or not f.endswith((".hibr", ".json")):
                    continue
                # The desktop's own libraries are the package's; one several
                # apps share is an entry, and has its home in catalogue/.
                if top == "programs/desktop" and rel.startswith("lib/"):
                    continue
                if rel in KEEP or platform(full):
                    continue
                if rel in out:
                    sys.exit("catalogue: %s is in %s and in %s" % (rel, out[rel], os.path.relpath(full, HERE)))
                out[rel] = os.path.relpath(full, HERE)
    return out


def text():
    """packaging/catalogue as it should be."""
    head = ("# What of this tree the packager publishes in hibr's catalogue at a version tag:\n"
            "# the file, a tab, its place. Written by tools/catalogue.py --write; a test holds it.\n")
    return head + "".join("%s\t%s\n" % (p, rel) for rel, p in sorted(wanted().items()))


def main():
    if sys.argv[1:] == ["--write"]:
        open(LIST, "w").write(text())
        return
    if sys.argv[1:] != ["--check"]:
        sys.exit(__doc__)
    have = open(LIST).read() if os.path.exists(LIST) else ""
    a, b = set(have.splitlines()), set(text().splitlines())
    for l in sorted(b - a):
        print("missing: " + l)
    for l in sorted(a - b):
        print("not to be there: " + l)
    print("%d files" % (len(b) - 2) if have == text() else "packaging/catalogue is out of date: python3 tools/catalogue.py --write")
    sys.exit(have != text())


if __name__ == "__main__":
    main()
