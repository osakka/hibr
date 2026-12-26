#!/usr/bin/env python3
"""Write programs/desktop/lib/emoji.tsv, the emoji panel's list, from Unicode's data.

    python3 tools/emojigen.py DIR > programs/desktop/lib/emoji.tsv

DIR holds emoji-test.txt (unicode.org/Public/emoji/16.0) and CLDR's
annotations as en.json and ar.json (npm cldr-annotations-full 46). A line is
the emoji, its group, its English name, and the words it is found by, English
and Arabic. One character each, with or without the sign that asks for its
picture: what is joined of several, a family or a flag, few terminals draw as
one, and a colour of skin is the plain hand's. None newer than Emoji 15.0,
which older fonts show as a box.
"""
import json, os, re, sys

D = sys.argv[1]
GROUPS = {"Smileys & Emotion": "smileys", "People & Body": "people", "Animals & Nature": "nature",
          "Food & Drink": "food", "Travel & Places": "travel", "Activities": "activities",
          "Objects": "objects", "Symbols": "symbols", "Flags": "symbols"}


def words(lang):
    return json.load(open(os.path.join(D, lang + ".json")))["annotations"]["annotations"]


en, ar = words("en"), words("ar")
print("# The emoji panel's list, made by tools/emojigen.py from Unicode's emoji-test.txt 16.0 and CLDR 46;")
print("# (c) Unicode, Inc., https://www.unicode.org/license.txt. Emoji, group, name, words to find it by.")
group = None
for l in open(os.path.join(D, "emoji-test.txt")):
    if l.startswith("# group:"):
        group = GROUPS.get(l.split(":", 1)[1].strip())
    m = re.match(r"([0-9A-F ]+?)\s*; fully-qualified\s+# (\S+) E([\d.]+) (.*)", l)
    if not m or not group or float(m[3]) > 15.0:
        continue
    cps = m[1].split()
    if not (len(cps) == 1 or len(cps) == 2 and cps[1] == "FE0F"):
        continue
    key = chr(int(cps[0], 16))
    found = []
    for a in (en, ar):
        e = a.get(key) or a.get(m[2]) or {}
        for w in e.get("tts", []) + e.get("default", []):
            w = w.lower()
            if w not in found and w != m[4].lower():
                found.append(w)
    print("\t".join((m[2], group, m[4], " ".join(found))))
