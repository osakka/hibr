#!/usr/bin/env python3
"""The wallpaper of the site's pictures: ink in water, since hibr is the Arabic for ink.

    python3 tools/inkpic.py night|day OUT.png [WIDTH HEIGHT]

Drawn here and nowhere else, so nobody's photograph is in it: grains of colour let
go at a few places and carried by a flow, each leaving a little of itself on the way.
The same every time, on any machine: its chance comes from a fixed seed.
"""
import math
import random
import sys
from array import array

from PIL import Image, ImageFilter

NIGHT = {"ground": ((9, 14, 34), (24, 20, 58)), "add": True,
         "inks": [((66, 135, 245), 1.0), ((160, 70, 230), 1.0), ((240, 80, 130), .95), ((250, 170, 70), .8), ((40, 210, 190), .9)]}
DAY = {"ground": ((250, 246, 236), (228, 238, 246)), "add": False,
       "inks": [((28, 70, 160), 1.0), ((110, 60, 170), .9), ((210, 60, 100), .8), ((235, 140, 40), .7), ((20, 140, 140), .9)]}


def flow(x, y, k):
    """Which way the water goes at a place, turning on itself, never spreading."""
    a = 1.7 * math.sin(2.1 * y + 1.3 * math.sin(1.7 * x + k)) + 0.9 * math.cos(3.7 * x - 1.9 * y + 2 * k)
    b = 1.5 * math.cos(1.9 * x + 1.1 * math.cos(2.3 * y - k)) + 0.8 * math.sin(4.1 * y + 1.3 * x)
    return a, b


def grains(w, h, n, steps, seed, at):
    """How much of one ink came to rest in each place, 0 to 255, as a picture."""
    rnd = random.Random(seed)
    acc = array("f", bytes(4 * w * h))
    cx, cy, spread = at
    for _ in range(n):
        x, y = cx + rnd.gauss(0, spread), cy + rnd.gauss(0, spread)
        life = rnd.randint(steps // 4, steps)
        for s in range(life):
            u, v = flow(x * 3.2, y * 3.2, seed * .7)
            x += u * .0016 + rnd.gauss(0, .0004)
            y += v * .0016 + rnd.gauss(0, .0004)
            i, j = int(x * h), int(y * h)
            if 0 <= i < w and 0 <= j < h:
                acc[j * w + i] += 1 - s / life
    top = sorted(acc)[int(len(acc) * .995)] or 1
    im = Image.frombytes("L", (w, h), bytes(min(255, int(255 * (v / top) ** .55)) for v in acc))
    return im


def main():
    kind, out = sys.argv[1:3]
    W, H = (int(v) for v in sys.argv[3:5]) if len(sys.argv) > 4 else (1920, 1152)
    look = {"night": NIGHT, "day": DAY}[kind]
    w, h = W // 2, H // 2
    a, b = look["ground"]
    ramp = Image.linear_gradient("L").resize((W, H))
    img = Image.composite(Image.new("RGB", (W, H), b), Image.new("RGB", (W, H), a), ramp)
    aspect = w / h
    places = [(.30, .35, .05), (.75, .70, .06), (1.05, .30, .05), (1.35, .75, .05), (.55, .85, .05)]
    for i, ((colour, power), (x, y, s)) in enumerate(zip(look["inks"], places)):
        fine = grains(w, h, 2600, 900, i + 3, (x * aspect / 1.667, y, s)).resize((W, H), Image.BICUBIC)
        soft = fine.filter(ImageFilter.GaussianBlur(W // 60))
        for m, k in ((soft, .75), (fine.filter(ImageFilter.GaussianBlur(1.2)), .8)):
            mask = m.point(lambda v, k=k * power: int(v * k))
            img = Image.composite(Image.new("RGB", (W, H), colour), img, mask)
    img.save(out)


main()
