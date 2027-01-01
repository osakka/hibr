"""How patient the suites are, in one place.

A slow machine is of two kinds. The sanitizer build runs everything several times
slower, and by(4) is 4 under it. A small test box -- a part of a processor, shared
by the suites beside it -- says so with HIBR_TESTSLOW=4 (tests/box does), and by(4)
is 4 there too. Everywhere else it is 1.

by() is for how long a thing is WAITED FOR: it costs nothing where the thing comes.
What hibr is held to -- a frame's time, a key's -- is never made softer by it. Those
marks are multiplied by wall() or cpu(), which are how much slower this processor
is than the one they were set on, measured, by the clock and by processor time: 1
unless HIBR_TESTSLOW is set, so a release's own check asks what it always asked."""
import os
import time

ASAN = bool(os.environ.get("ASAN_OPTIONS"))
BOX = max(1.0, float(os.environ.get("HIBR_TESTSLOW") or 1))
# What work() takes on the processor the marks were set on (a Core i3-N300), in ms.
REF = 200.0
SPEED = []


def by(n=4):
    """n on a machine that is slow, 1 on one that is not."""
    return n if ASAN or BOX > 1 else 1


def work():
    x = 0
    for i in range(3000000):
        x += i & 7
    return x


def measure():
    """This processor against the reference, by the clock and by processor time."""
    if not SPEED:
        if BOX == 1:
            SPEED.extend((1.0, 1.0))
        else:
            w, c = time.time(), time.process_time()
            work()
            SPEED.extend(min(BOX, max(1.0, x * 1000 / REF))
                         for x in (time.time() - w, time.process_time() - c))
    return SPEED


def wall():
    return measure()[0]


def now():
    """By the clock again, as it is at this moment: beside a program that spins, a
    part of a processor is shared with it."""
    if BOX == 1:
        return 1.0
    w = time.time()
    work()
    return min(BOX, max(wall(), (time.time() - w) * 1000 / REF))


def cpu():
    return measure()[1]
