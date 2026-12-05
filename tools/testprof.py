#!/usr/bin/env python3
"""Rank where a suite run spends its waiting, from HIBR_TESTPROF's file.

    HIBR_TESTPROF=/tmp/p python3 tests/all.py holdpix desktop_session
    python3 tools/testprof.py /tmp/p [N]

Each line of the file is one outermost wait a suite asked of a Term
(tests/screen.py's _prof): what, seconds, whether it ran to its deadline,
and the suite line that asked. Printed: the total, the total per kind, and
the N call sites that cost most, with how often each ran out its deadline
-- a wait that always runs out is a pause, whatever it is called. A
`collect` always runs its whole time, by design, so every collect is
counted full: it is always a pause, and the column says nothing more."""
import collections, sys


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 30
    kind = collections.Counter()
    site = collections.defaultdict(lambda: [0.0, 0, 0])
    total = 0.0
    for l in open(sys.argv[1], errors="replace"):
        f = l.rstrip("\n").split("\t")
        if len(f) != 4:
            continue
        what, secs, ran, where = f[0], float(f[1]), f[2], f[3]
        total += secs
        kind[what] += secs
        s = site[(what, where)]
        s[0] += secs
        s[1] += 1
        s[2] += ran == "full"
    print("waited %.0f s in all" % total)
    for k, v in kind.most_common():
        print("  %-10s %7.0f s" % (k, v))
    print()
    print("%7s %6s %6s  %s" % ("seconds", "calls", "full", "where"))
    for (what, where), (secs, calls, full) in sorted(
            site.items(), key=lambda x: -x[1][0])[:n]:
        print("%7.0f %6d %6d  %s %s" % (secs, calls, full, what, where))


if __name__ == "__main__":
    main()
