#!/usr/bin/env python3
"""A stand-in for Blit's frame socket (Blit ADR 0202), at wire version 5,
the only one since Blit 0.3.74: every line about a picture is
`<WORD> <verb> <id> [arguments]`, the id the third word.

    python3 tests/frameserve.py NAME TOKEN LOG [old|v3|nodma] [v5] [ver=X.Y.Z]
                                [hello=SECS] [pagemax=N]

With old it is a Blit older than 0.3.74, refusing a version 5 hello with
EINVAL as that one does. It takes a hello of version 5 or 6, as Blit 0.3.141
does; with v5 it is a Blit older than that, refusing 6 with EINVAL. v3 imports dmabufs (ADR 0223); without it, or with
nodma, the hello says dmabuf=0 and only memfd frames are taken.

The performance panel (Blit ADR 0203): while a file LOG.hud exists the
panel is shown, and each client is sent "HUD1 on\n" -- right after its OK
when it already applies -- and "HUD1 off\n" when the file goes. A STA1
message is checked as Blit's frame_status checks it and logged with its
lines, or refused with "FRAME error 0 EINVAL\n".

ver= is the Blit it stands in for, 0.3.127 by default, which decides how it
draws a placement it is handed (LOG.place, below).

hello= answers each hello SECS late, as a Blit busy elsewhere does: a
display's client then joins its session before it can say it takes frames,
which is the window a program asking `hold descriptors` too soon falls in
(Gitea #420). Under 2, or the client gives up on the hello.

Listens on the abstract Unix socket NAME (SOCK_SEQPACKET), as Blit does,
takes a hello carrying TOKEN, and then frames: a 48-byte header and one
memfd. Everything it accepts or refuses is a JSON line in LOG.

An id deleted (handed in LOG.del) sits in a ring of the last 64, as Blit's
BLIT_FRAME_DELETED, and a frame for it is refused ENOENT. LOG.drop makes it
do what Blit does when a peer's uid stops matching: "FRAME error 0 EACCES"
to every connection, and each closed, which lets go of every dmabuf frame
it held.

While a file LOG.pixels exists the picture itself is kept as well: each
frame leaves LOG.frame.<id>.raw, the whole picture as it now is, w by h, bpp
bytes a pixel (3 or 4, in the frame's JSON line beside w and h) with no
padding between rows, an edit put into the picture it changes. It is written
whole before its line is, and a line says raw=true when it is there: an edit
to a picture whose first frame came before LOG.pixels leaves none.

Glyph sets (Blit ADR 0245 phase 2c, version 6 only; a version 5 client's
GLYPHS line is `GLYPHS error <req> EINVAL`): `sets`, paged by after= and
limit= (and cut to pagemax= sets a page, a stand-in's own knob, so paging
is driven), `import` of five sealed memfds, `remove`, `rescan`, each
answered `GLYPHS reply <req> <status> <length>` and JSON, and `GLYPHS
changed 0 <generation>` to every version 6 connection when the view
changes. Two shipped sets are always there (blit, nerd-fa). An import is
checked as Blit checks it, in its order: three descriptors 403
glyph_scope, not five 400 glyph_parts_invalid, an unsealed one 400, one
over its limit 413, the signature 422 glyph_signature_invalid (the
stand-in's key: the signature is SHA-512 over b"frameserve-glyph-key" and
the manifest, 64 bytes), the manifest's grammar and its name against the
set 422 glyph_manifest_invalid, each part's hash 422 glyph_hash_mismatch,
the names' release against the manifest's 422 glyph_names_invalid, an
administrator's set of that id 403 glyph_scope. LOG.sys, "name release" a
line, is what the system sources hold, read by a rescan; LOG.http, the
same, is what an administrator imported for this uid over HTTP, taken at
once; while LOG.busy exists every import, removal and rescan is 409
glyph_import_active, and its going is another's import finishing:
`changed` to everyone. LOG.qbusy is the same with nothing said when it
goes, as when the import that held Blit failed or was another uid's. Every GLYPHS line is noted, kind "glyphs", its
answer's status as "http": never as "status", the word a suite counting
STA1 lines looks for in this log.

It refuses what Blit refuses, since a stand-in that accepts anything cannot
catch a client that sends the wrong thing: a wrong token, a frame before the
hello, a memfd not sealed against shrinking, growing and writing, one too
short for its header, a first frame for an id that is not whole, a sequence
not newer than the last for that id, and a format that is not 24 or 32.
Each refusal is also answered as Blit answers, "FRAME error <id> <code>\\n".
"""
import collections
import fcntl
import hashlib
import json
import os
import re
import select
import socket
import struct
import sys
import time

NAME, TOKEN, LOG = sys.argv[1], sys.argv[2].encode(), sys.argv[3]
OLD = len(sys.argv) > 4 and sys.argv[4] in ("old", "v1")
# v3 is a Blit that imports dmabuf frames (ADR 0223); otherwise the hello
# says dmabuf=0 and an FRM3 is refused ENOTSUP. Planes are checked as Blit
# checks them, by size, and never mapped; a frame's descriptors are held
# until a newer one of the image comes, then released. LOG.hold makes it
# hold on to everything. A fifth word, once `hold` for Blit 0.3.70, is
# taken and ignored: every version 5 Blit takes INPUT hold and member.
NODMA = not (len(sys.argv) > 4 and sys.argv[4] == "v3")
VER = next((tuple(int(x) for x in a[4:].split(".")) for a in sys.argv[4:]
            if a.startswith("ver=")), (0, 3, 127))
HELLOLATE = next((float(a[6:]) for a in sys.argv[4:] if a.startswith("hello=")), 0.0)
V5 = "v5" in sys.argv[4:]
PAGEMAX = next((int(a[8:]) for a in sys.argv[4:] if a.startswith("pagemax=")), 128)
DELETED = collections.deque(maxlen=64)
F_GET_SEALS = 1034
SEALS = 0x0002 | 0x0004 | 0x0008


KEEPNAMED = {"up", "down", "left", "right", "home", "end", "pageup", "pagedown",
             "insert", "delete", "tab", "enter", "space", "escape", "backspace",
             "print", "menu"} | {"f%d" % i for i in range(1, 25)}


def keepok(c):
    """A chord as Blit's INPUT keep spells it: ctrl-, alt-, shift-, super-
    in that order, then a key -- a letter, a digit, US unshifted punctuation
    or a named key; super alone is the tap."""
    if c == "super":
        return True
    for m in ("ctrl-", "alt-", "shift-", "super-"):
        if c.startswith(m) and len(c) > len(m):
            c = c[len(m):]
    return (len(c) == 1 and (c.isalnum() or c in "`-=[]\\;',./")) or c in KEEPNAMED


def note(**kw):
    with open(LOG, "a") as f:
        f.write(json.dumps(kw) + "\n")


def placement(ctrl):
    """A placement as Blit draws it (api.md, "Placing a picture"): the
    source rectangle x, y, w by h of the picture, X, Y pixels into the cell
    at the cursor, filling c by r cells -- or, from 0.3.127, W by T pixels:
    both or neither, 1 to 16384 each, never with c or r, or the placement
    is refused EINVAL and nothing stored. An older Blit does not know W and
    T and draws the source rectangle at its own size. The stand-in cannot
    see the terminal, so the test hands it the placements it saw, one
    control string a line, in LOG.place, and it notes what it would draw."""
    k = dict(kv.split("=", 1) for kv in ctrl.split(",") if "=" in kv)
    num = lambda n, d=0: int(k[n]) if k.get(n, "").lstrip("-").isdigit() else d
    iid = num("i")
    src = [num("x"), num("y"), num("w"), num("h")]
    if VER >= (0, 3, 127) and ("W" in k or "T" in k):
        if "W" not in k or "T" not in k or "c" in k or "r" in k or \
                not (1 <= num("W") <= 16384 and 1 <= num("T") <= 16384):
            note(kind="placed", id=iid, error="EINVAL")
            return
        size = [num("W"), num("T")]
    elif "c" in k or "r" in k:
        size = None
    else:
        size = src[2:]
    note(kind="placed", id=iid, src=src, size=size, at=[num("X"), num("Y")],
         cells=[num("c"), num("r")] if size is None else None)


def keep(iid, mfd, w, h, bpp, stride, x, y, rw, rh):
    """The picture under iid as this frame leaves it, in LOG.frame.<id>.raw.
    Whether it is there."""
    name = "%s.frame.%d.raw" % (LOG, iid)
    if not os.path.exists(LOG + ".pixels"):
        return False
    edit = bool(rw and rh)
    if not edit:
        x, y, rw, rh = 0, 0, w, h
    try:
        buf = bytearray(open(name, "rb").read()) if edit else bytearray(w * h * bpp)
    except OSError:
        return False
    if len(buf) != w * h * bpp or x + rw > w or y + rh > h:
        return False
    for r in range(rh):
        at = ((y + r) * w + x) * bpp
        buf[at:at + rw * bpp] = os.pread(mfd, rw * bpp, r * stride)
    with open(name + ".tmp", "wb") as f:
        f.write(buf)
    os.rename(name + ".tmp", name)
    return True


def frame(conn, st, data, fds):
    if len(data) != 48 or data[:4] != b"FRM1" or len(fds) != 1:
        for fd in fds:
            os.close(fd)
        note(kind="refused", why="frame-header")
        conn.send(b"FRAME error 0 EINVAL\n")
        return
    mfd = fds[0]
    iid, seq, w, h, fmt, stride, x, y, rw, rh = struct.unpack("<IQIIIIIIII", data[4:])
    why = None
    try:
        seals = fcntl.fcntl(mfd, F_GET_SEALS)
    except OSError:
        seals = 0
    rows = rh if rw and rh else h
    size = os.fstat(mfd).st_size
    if seals & SEALS != SEALS:
        why = "frame-not-sealed"
    elif fmt not in (24, 32):
        why = "frame-format"
    elif size < stride * rows:
        why = "frame-short"
    elif iid not in st and (rw or rh):
        why = "frame-edit-unknown"
    elif iid in st and seq <= st[iid]:
        why = "stale"
    elif iid in DELETED:
        why = "deleted"
    if why:
        os.close(mfd)
        note(kind="refused", why=why, id=iid, seq=seq)
        if why == "deleted":
            conn.send(("FRAME error %d ENOENT\n" % iid).encode())
        elif why != "stale":
            conn.send(("FRAME error %d EINVAL\n" % iid).encode())
        return
    st[iid] = seq
    head = os.pread(mfd, min(size, 3), 0)
    raw = keep(iid, mfd, w, h, fmt // 8, stride, x, y, rw, rh)
    os.close(mfd)
    note(kind="frame", id=iid, seq=seq, w=w, h=h, x=x, y=y, rw=rw, rh=rh,
         size=size, first=list(head), bpp=fmt // 8, raw=raw)


def frame3(conn, held, data, fds):
    if NODMA:
        for fd in fds:
            os.close(fd)
        iid = struct.unpack("<I", data[4:8])[0] if len(data) >= 8 else 0
        note(kind="refused", why="notsup")
        conn.send(b"FRAME error %d ENOTSUP\n" % iid)
        return
    ok = len(data) == 72 and data[:4] == b"FRM3"
    if ok:
        iid, seq, w, h, cc, planes, mod = struct.unpack("<IQII4sIQ", data[4:40])
        ok = iid and 1 <= planes <= 4 and len(fds) in (planes, planes + 1)
    if not ok:
        for fd in fds:
            os.close(fd)
        note(kind="refused", why="frame3", fds=len(fds))
        conn.send(b"FRAME error 0 EINVAL\n")
        return
    if iid in DELETED:
        for fd in fds:
            os.close(fd)
        note(kind="refused", why="deleted", id=iid, seq=seq)
        conn.send(b"FRAME error %d ENOENT\n" % iid)
        return
    pitch = struct.unpack("<I", data[44:48])[0]
    size = os.lseek(fds[0], 0, os.SEEK_END)
    if pitch < 4 * w or size < pitch * h:
        for fd in fds:
            os.close(fd)
        note(kind="refused", why="plane", size=size)
        conn.send(b"FRAME error %d EINVAL\n" % iid)
        return
    note(kind="frame3", id=iid, seq=seq, fds=len(fds), fourcc=cc.decode())
    q = held.setdefault(iid, [])
    q.append((seq, fds))
    while len(q) > 1 and not os.path.exists(LOG + ".hold"):
        old = q.pop(0)
        for fd in old[1]:
            os.close(fd)
        conn.send(b"FRAME release %d %d\n" % (iid, old[0]))
        note(kind="released", id=iid, seq=old[0])


def inputline(conn, held, routes, data, fds):
    """An input route's request, as Blit takes it at version 5 (docs/api.md):
    the id third, the socket must be there and the connection's own uid's,
    the picture need not have a frame yet, and an id has one route.
    Answered and logged."""
    for fd in fds:
        os.close(fd)
    w = data.decode(errors="replace").strip().split(" ")
    iid = int(w[2]) if len(w) >= 3 and w[2].isdigit() else 0
    why = None
    # `INPUT eis` went with Blit's gamescope bridge in 0.3.75: an unknown
    # line now, refused as one.
    if len(w) == 4 and w[1] == "sock":
        # As Blit's api.md has it: the image need not have a frame yet;
        # ENOENT is no such socket, EACCES one that is not the client's.
        try:
            st = os.stat(w[3])
            here = (st.st_mode & 0o170000) == 0o140000
            own = here and st.st_uid == os.getuid()
        except OSError:
            here = own = False
        if not iid:
            why = "EINVAL"
        elif not here:
            why = "ENOENT"
        elif not own:
            why = "EACCES"
        elif iid in routes.setdefault(conn, {}):
            why = "EBUSY"
        else:
            routes[conn][iid] = "off"
            if w[1] == "sock":
                SOCKS[(conn, iid)] = w[3]
    elif len(w) == 4 and w[1] == "hold" and iid and \
            w[3] in ("confine", "relative"):
        if iid not in routes.get(conn, {}):
            why = "ENOENT"
        else:
            note(kind="hold", id=iid, mode=w[3])
    elif len(w) == 6 and w[1] == "member" and all(x.lstrip("-").isdigit() for x in w[2:]):
        # As Blit's api.md has it: the popup need not have a frame; the
        # top-level must have a route on this connection.
        if int(w[3]) not in routes.get(conn, {}) or iid == int(w[3]):
            why = "EINVAL"
        else:
            MEMBERS.setdefault(conn, set()).add(iid)
            note(kind="member", id=iid, top=int(w[3]), x=int(w[4]), y=int(w[5]))
    elif len(w) >= 2 and w[1] == "warp":
        # Blit 0.3.156 (hibr #750): where a program left the pointer it held,
        # in its picture's pixels. Never answered, in order or not.
        ok = len(w) == 5 and all(re.fullmatch(r"\d+(\.\d+)?", x) for x in w[3:]) and iid in routes.get(conn, {})
        note(kind="warp", id=iid, at=w[3:], ok=ok, conn=id(conn))
        return
    elif len(w) >= 3 and w[1] == "view":
        # Blit 0.3.125 (Gitea #159): a picture's view, its rectangle and
        # shown size or "-"; refused for a picture in no route on this
        # connection, its own or as a member, or a rectangle empty,
        # negative or past 32767.
        tops = routes.get(conn, {})
        nums = w[3:]
        if iid not in tops and iid not in MEMBERS.get(conn, set()):
            why = "EINVAL"
        elif nums == ["-"]:
            note(kind="view", id=iid, view=None)
        elif len(nums) == 6 and all(x.isdigit() for x in nums) and \
                all(0 < int(x) <= 32767 for x in nums[2:]) and \
                all(int(x) <= 32767 for x in nums[:2]):
            note(kind="view", id=iid, view=[int(x) for x in nums])
        else:
            why = "EINVAL"
    elif len(w) >= 2 and w[1] == "imekeys":
        # Blit 0.3.109 (hibr-ime #1): which chords are an input method's
        # actions, action=chord, the whole set each time, not answered; a
        # word out of that shape refuses the line with EINVAL.
        acts = [x.partition("=") for x in w[2:]]
        if all(a in ("cycle", "back", "teach") and e and keepok(c) for a, e, c in acts):
            note(kind="imekeys", keys={a: c for a, e, c in acts})
            return
        why = "EINVAL"
    elif len(w) >= 2 and w[1] == "keep":
        # Blit 0.3.95 (Gitea #530): the chords the desktop keeps, the whole
        # set each time, not answered; a chord out of its one spelling
        # refuses the whole line with INPUT error 0 EINVAL.
        if all(keepok(c) for c in w[2:]):
            note(kind="keep", chords=w[2:])
            return
        why = "EINVAL"
    elif len(w) == 3 and w[1] in ("on", "off"):
        if iid not in routes.get(conn, {}):
            why = "ENOENT"
        else:
            routes[conn][iid] = w[1]
    else:
        why = "EINVAL"
    if why:
        conn.send(b"INPUT error %d %s\n" % (iid, why.encode()))
        note(kind="input", verb=w[1] if len(w) > 1 else "", id=iid, error=why)
    else:
        conn.send(b"INPUT ok %d\n" % iid)
        note(kind="input", verb=w[1], id=iid, ok=True)


SOCKS = {}
MEMBERS = {}

# The keyboards (Blit ADR 0231, api.md "Keyboards (layouts)", 0.3.94): a
# channel that sends `KEYBOARD list` is answered with an item a keyboard,
# `KEYBOARD reserved` (0.3.95) and `KEYBOARD current` last, and is sent the
# whole list again on every change, whoever made it; `KEYBOARD current N`
# switches; anything else, or an N that is not one of them, is answered
# `KEYBOARD error EINVAL`. LOG.kbd, one "layout variant name" a line,
# replaces the list as Blit's own pane would, and is sent to every channel
# that asked.
KBD = [["us", "-", "English (US)"], ["ara", "phonetic", "Arabic (phonetic)"]]
KBDCUR = [0]
KBDASK = set()
KBDRES = "ctrl-alt-f1 ctrl-alt-f2 ctrl-alt-f3 ctrl-alt-f4 ctrl-alt-f5 " \
         "ctrl-alt-f6 ctrl-alt-f7 ctrl-alt-f8 ctrl-alt-f9 ctrl-alt-f10 " \
         "ctrl-alt-f11 ctrl-alt-f12 ctrl-alt-backspace"


def kbdlist(conn):
    out = "".join("KEYBOARD item %d %s %s %s\n" % (i, k[0], k[1], k[2])
                  for i, k in enumerate(KBD))
    out += "KEYBOARD reserved %s\nKEYBOARD current %d\n" % (KBDRES, KBDCUR[0])
    for l in out.splitlines(True):
        conn.send(l.encode())


# The display's refresh rate (Blit 0.3.98, api.md): a channel that sends
# `DISPLAY rate` is answered `DISPLAY rate <mHz>` and sent it again when it
# changes; any other DISPLAY line is `DISPLAY error EINVAL`. LOG.rate, one
# number, is a mode set: the new rate goes to every channel that asked.
RATE = [60000]
RATEASK = set()


def rateline(conn, data, fds):
    for fd in fds:
        os.close(fd)
    w = data.decode(errors="replace").strip().split(" ")
    if w == ["DISPLAY", "rate"]:
        RATEASK.add(conn)
        note(kind="rate", verb="ask")
        conn.send(b"DISPLAY rate %d\n" % RATE[0])
        return
    note(kind="rate", verb=w[1] if len(w) > 1 else "", error="EINVAL")
    conn.send(b"DISPLAY error EINVAL\n")


def kbdline(conn, data, fds):
    for fd in fds:
        os.close(fd)
    w = data.decode(errors="replace").strip().split(" ")
    if w == ["KEYBOARD", "list"]:
        KBDASK.add(conn)
        note(kind="kbd", verb="list")
        kbdlist(conn)
        return
    if len(w) == 3 and w[1] == "current" and w[2].isdigit() and \
            int(w[2]) < len(KBD):
        KBDCUR[0] = int(w[2])
        note(kind="kbd", verb="current", n=KBDCUR[0])
        for c in list(KBDASK):
            kbdlist(c)
        return
    note(kind="kbd", verb=w[1] if len(w) > 1 else "", error="EINVAL")
    conn.send(b"KEYBOARD error EINVAL\n")


def sendkeys(routes, at="10.00 10.00"):
    """LOG.keys: as Blit does down a live `INPUT sock` route (docs/api.md,
    "Input straight from Blit"), connect to the compositor's socket and
    write a pointer move -- to 10,10, or to the "X Y" the file starts with,
    in the top-level's pixels -- and then, by the file's next words, a key
    pressed and let go (`key CODE`, Space by default), a button pressed
    (`press CODE`) or let go (`release CODE`, the left by default), each a
    batch ended by its frame, under Blit's own picture id."""
    w = at.split()
    xy = " ".join(w[:2]) if len(w) >= 2 else "10.00 10.00"
    act = w[2] if len(w) > 2 else "key"
    code = int(w[3]) if len(w) > 3 else (57 if act == "key" else 272)
    for (c, iid), path in list(SOCKS.items()):
        if routes.get(c, {}).get(iid) != "on":
            continue
        try:
            k = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            k.connect(path)
            us = int(time.monotonic() * 1e6)
            out = "INPUT ptr %d %s\nINPUT frame %d %d\n" % (iid, xy, iid, us)
            if act == "key":
                out += ("INPUT key %d %d press\nINPUT frame %d %d\n"
                        "INPUT key %d %d release\nINPUT frame %d %d\n"
                        % (iid, code, iid, us + 1, iid, code, iid, us + 2))
            else:
                out += ("INPUT btn %d %d %s\nINPUT frame %d %d\n"
                        % (iid, code, act, iid, us + 1))
            k.sendall(out.encode())
            KEEP.append(k)
            note(kind="sentkeys", id=iid, path=path, act=act, code=code)
        except OSError as e:
            note(kind="sentkeys", id=iid, path=path, error=str(e))


KEEP = []


def status(data, fds):
    """The lines of a STA1 message, or None where Blit refuses it."""
    if fds or len(data) < 8:
        return None
    count = struct.unpack("<I", data[4:8])[0]
    if not 1 <= count <= 8 or not data.endswith(b"\n"):
        return None
    lines = data[8:-1].split(b"\n")
    if len(lines) != count:
        return None
    out = []
    for l in lines:
        if len(l) > 64 or any(c < 0x20 or c == 0x7f for c in l):
            return None
        try:
            out.append(l.decode("utf-8"))
        except UnicodeDecodeError:
            return None
    return out


# Glyph sets (ADR 0245 phase 2c): the view this stand-in's one uid sees.
GL = {"gen": 1, "busy": False}
GLSHIPPED = ["blit", "nerd-fa"]
GLSYS = {}      # id -> release, via dir
GLUSER = {}     # id -> {"release", "via"}
GLPARTS = ["glyphs.manifest", "glyphs.sig", "names", "font", "licence"]
GLMAX = [512, 64, 4 << 20, 16 << 20, 256 << 10]
GLKEY = b"frameserve-glyph-key"


def glset(sid):
    ver = hashlib.sha256(sid.encode()).hexdigest()
    if sid in GLSHIPPED:
        return {"id": sid, "owner": sid.split("-")[0], "scope": "terminal-local",
                "version": ver, "count": 10, "faces": [sid], "source": "shipped"}
    if sid in GLUSER:
        u = GLUSER[sid]
        inst = {"scope": "user", "uid": os.getuid(), "origin": "catalogue",
                "via": u["via"], "verified": True, "state": "loaded",
                "release": u["release"], "licence": None, "glyphs": 3, "bytes": 99}
    else:
        inst = {"scope": "system", "source": "/var/lib/hibr/glyphs",
                "origin": "catalogue", "via": "dir", "verified": True,
                "state": "loaded", "release": GLSYS[sid], "licence": None,
                "glyphs": 3, "bytes": 99}
    ver = hashlib.sha256((sid + inst["release"]).encode()).hexdigest()
    return {"id": sid, "owner": "x", "scope": "terminal-local", "version": ver,
            "count": 3, "faces": [sid], "source": "installed", "install": inst}


def glproblem(status, code, detail="refused"):
    return status, {"type": "about:blank", "title": code, "status": status,
                    "code": code, "detail": detail}


def glchanged(conns, vers):
    GL["gen"] += 1
    note(kind="glyphs", verb="changed", gen=GL["gen"])
    for c, ok in list(conns.items()):
        if ok and vers.get(c) == 6:
            try:
                c.send(b"GLYPHS changed 0 %d\n" % GL["gen"])
            except OSError:
                pass


def glimport(sid, fds):
    if len(fds) == 3:
        return glproblem(403, "glyph_scope")
    if len(fds) != 5:
        return glproblem(400, "glyph_parts_invalid")
    data = []
    for i, fd in enumerate(fds):
        try:
            seals = fcntl.fcntl(fd, F_GET_SEALS)
        except OSError:
            seals = 0
        st = os.fstat(fd)
        if seals & SEALS != SEALS:
            return glproblem(400, "glyph_parts_invalid", GLPARTS[i] + " not sealed")
        if st.st_size <= 0 or st.st_size > GLMAX[i]:
            return glproblem(413, "glyph_too_large", GLPARTS[i])
        data.append(os.pread(fd, st.st_size, 0))
    man, sig, names, font, lic = data
    if hashlib.sha512(GLKEY + man).digest() != sig:
        return glproblem(422, "glyph_signature_invalid")
    lines = man.split(b"\n")
    ok = man.endswith(b"\n") and len(lines) == 6 and lines[0] == b"blit-glyph-set-signature 1"
    w = lines[1].split(b" ") if ok else []
    ok = ok and len(w) == 3 and w[0] == b"set" and w[1].decode() == sid[2:] and \
        w[2][:1].isdigit()
    want = {}
    for l, part in zip(lines[2:5] if ok else [], (b"font", b"names", b"licence")):
        k = l.split(b" ")
        if len(k) != 2 or k[0] != part or len(k[1]) != 64 or \
                k[1].decode(errors="replace") != k[1].decode(errors="replace").lower():
            ok = False
            break
        want[part] = k[1].decode()
    if not ok:
        return glproblem(422, "glyph_manifest_invalid")
    for part, b in ((b"font", font), (b"names", names), (b"licence", lic)):
        if hashlib.sha256(b).hexdigest() != want[part]:
            return glproblem(422, "glyph_hash_mismatch", part.decode())
    try:
        rel = json.loads(names)["release"]
    except (ValueError, KeyError, TypeError):
        rel = None
    if rel != w[2].decode():
        return glproblem(422, "glyph_names_invalid")
    if GLUSER.get(sid, {}).get("via") == "http":
        return glproblem(403, "glyph_scope")
    GLUSER[sid] = {"release": rel, "via": "frame"}
    return 201, {"set": sid, "scope": "user", "origin": "catalogue",
                 "verified": True, "allocated": 3}


def glsys():
    """The system sources as LOG.sys says they are: a rescan's whole run."""
    want = {}
    if os.path.exists(LOG + ".sys"):
        for l in open(LOG + ".sys").read().splitlines():
            if l.strip():
                n, r = l.split()
                want["x-" + n] = r
    changed = want != GLSYS
    GLSYS.clear()
    GLSYS.update(want)
    return changed


def glyphline(conn, conns, vers, data, fds):
    w = data.decode(errors="replace").rstrip("\n").split(" ")
    req = w[2] if len(w) > 2 and w[2].isdigit() and len(w[2]) <= 10 else "0"
    verb = w[1] if len(w) > 1 else ""
    if vers.get(conn) != 6 or req == "0":
        for fd in fds:
            os.close(fd)
        note(kind="glyphs", verb=verb, error="EINVAL", version=vers.get(conn))
        conn.send(b"GLYPHS error %s EINVAL\n" % req.encode())
        return
    args = w[3:]
    changed = False
    sid = args[0] if args else ""
    try:
        if fds and verb != "import":
            status, body = glproblem(400, "glyph_parts_invalid")
        elif GL["busy"] and verb in ("import", "remove", "rescan"):
            status, body = glproblem(409, "glyph_import_active")
        elif verb == "sets":
            after, limit, bad = None, 128, False
            for a in args:
                if a.startswith("after="):
                    after = a[6:]
                elif a.startswith("limit=") and a[6:].isdigit() and 1 <= int(a[6:]) <= 128:
                    limit = int(a[6:])
                else:
                    bad = True
            if bad:
                status, body = glproblem(400, "malformed_query")
            else:
                ids = sorted(set(GLSHIPPED) | set(GLSYS) | set(GLUSER))
                ids = [i for i in ids if after is None or i > after]
                page = ids[:min(limit, PAGEMAX)]
                status, body = 200, {"generation": GL["gen"],
                                     "sets": [glset(i) for i in page],
                                     "more": len(ids) > len(page)}
        elif verb == "import" and len(args) == 1 and sid.startswith("x-"):
            status, body = glimport(sid, fds)
            changed = status == 201
        elif verb == "remove" and len(args) == 1:
            u = GLUSER.get(sid)
            if not u:
                status, body = glproblem(404, "uninstalled")
            elif u["via"] != "frame":
                status, body = glproblem(403, "glyph_scope")
            else:
                del GLUSER[sid]
                changed = True
                status, body = 200, {"set": sid, "scope": "user",
                                     "uid": os.getuid(), "removed": True}
        elif verb == "rescan" and not args:
            changed = glsys()
            status, body = 200, {"rescanned": True, "sets": sorted(GLSYS)}
        else:
            status, body = glproblem(400, "malformed_query")
    finally:
        for fd in fds:
            os.close(fd)
    note(kind="glyphs", verb=verb, req=int(req), http=status, set=sid or None,
         code=body.get("code") if isinstance(body, dict) else None,
         ids=[x["id"] for x in body["sets"]] if verb == "sets" and status == 200 else None)
    if changed:
        glchanged(conns, vers)
    js = json.dumps(body, separators=(",", ":")).encode()
    conn.send(b"GLYPHS reply %s %d %d\n" % (req.encode(), status, len(js)) + js)


def main():
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    srv.bind("\0" + NAME.lstrip("@"))
    srv.listen(8)
    glsys()
    note(kind="listening")
    conns = {}
    vers = {}
    images = {}
    held = {}
    routes = {}
    hud = False
    while True:
        r, _, _ = select.select([srv] + list(conns), [], [], 0.1)
        # An image deleted on the terminal (a=d,d=I): Blit's
        # frame_dmabuf_free lets go of every frame it still holds of it,
        # each answered. The stand-in cannot see the terminal, so the test
        # hands it the ids it saw deleted, one a line, in LOG.del.
        if os.path.exists(LOG + ".del"):
            gone = [int(x) for x in open(LOG + ".del").read().split()]
            os.unlink(LOG + ".del")
            for iid in gone:
                DELETED.append(iid)
                for r in routes.values():
                    r.pop(iid, None)
                for seq, fds in held.pop(iid, []):
                    for fd in fds:
                        os.close(fd)
                    for c, ok in conns.items():
                        if ok:
                            c.send(b"FRAME release %d %d\n" % (iid, seq))
                    note(kind="released", id=iid, seq=seq, deleted=True)
        if os.path.exists(LOG + ".drop"):
            os.unlink(LOG + ".drop")
            for c in list(conns):
                try:
                    c.send(b"FRAME error 0 EACCES\n")
                except OSError:
                    pass
                c.close()
                del conns[c]
            for iid in list(held):
                for seq, fds in held.pop(iid):
                    for fd in fds:
                        os.close(fd)
            note(kind="dropped")
        if os.path.exists(LOG + ".place"):
            ps = open(LOG + ".place").read().split()
            os.unlink(LOG + ".place")
            for ctrl in ps:
                placement(ctrl)
        if os.path.exists(LOG + ".rate"):
            RATE[0] = int(open(LOG + ".rate").read().strip() or 60000)
            os.unlink(LOG + ".rate")
            note(kind="rate", verb="changed", mhz=RATE[0])
            for c in list(RATEASK):
                c.send(b"DISPLAY rate %d\n" % RATE[0])
        if os.path.exists(LOG + ".kbd"):
            KBD[:] = [l.split(" ", 2) for l in
                      open(LOG + ".kbd").read().splitlines() if l.strip()]
            os.unlink(LOG + ".kbd")
            KBDCUR[0] = 0
            note(kind="kbd", verb="changed", n=len(KBD))
            for c in list(KBDASK):
                kbdlist(c)
        if os.path.exists(LOG + ".keys"):
            at = open(LOG + ".keys").read().strip()
            os.unlink(LOG + ".keys")
            sendkeys(routes, at or "10.00 10.00")
        if os.path.exists(LOG + ".http"):
            for l in open(LOG + ".http").read().splitlines():
                if l.strip():
                    n, rel = l.split()
                    GLUSER["x-" + n] = {"release": rel, "via": "http"}
            os.unlink(LOG + ".http")
            glchanged(conns, vers)
        loud = os.path.exists(LOG + ".busy")
        busy = loud or os.path.exists(LOG + ".qbusy")
        if busy != GL["busy"]:
            GL["busy"] = busy
            note(kind="glyphs", verb="busy", on=busy)
            if not busy and GL.get("loud"):
                glchanged(conns, vers)
        if busy:
            GL["loud"] = loud
        now = os.path.exists(LOG + ".hud")
        if now != hud:
            hud = now
            for c, ok in conns.items():
                if ok:
                    c.send(b"HUD1 on\n" if hud else b"HUD1 off\n")
                    note(kind="hud", on=hud)
        for s in r:
            if s is srv:
                c, _ = srv.accept()
                conns[c] = False
                continue
            try:
                data, fds, _, _ = socket.recv_fds(s, 4096, 5)
            except OSError:
                data, fds = b"", []
            if not data:
                del conns[s]
                vers.pop(s, None)
                # Blit forgets a connection's routes with it.
                routes.pop(s, None)
                KBDASK.discard(s)
                RATEASK.discard(s)
                for key in [k for k in SOCKS if k[0] is s]:
                    del SOCKS[key]
                s.close()
                note(kind="closed")
                continue
            if not conns[s]:
                for fd in fds:
                    os.close(fd)
                ver = struct.unpack("<I", data[8:12])[0] if len(data) >= 12 else 0
                if data[:8] != b"BLITFRM1" or OLD or ver not in ((5,) if V5 else (5, 6)):
                    note(kind="refused", why="hello-version", version=ver)
                    s.send(b"ERROR 0 EINVAL\n")
                    del conns[s]
                    s.close()
                    continue
                ok = (len(data) >= 16 and
                      data[16:16 + struct.unpack("<I", data[12:16])[0]] == TOKEN)
                if not ok:
                    note(kind="refused", why="hello")
                    s.send(b"ERROR 0 EACCES\n")
                    del conns[s]
                    s.close()
                    continue
                conns[s] = True
                vers[s] = ver
                if HELLOLATE:
                    time.sleep(HELLOLATE)
                note(kind="hello", version=ver)
                s.send(b"OK dmabuf=0 window=0\n" if NODMA else
                       b"OK dmabuf=1 fence=0 formats=XR24/0,AR24/0 window=0\n")
                if hud:
                    s.send(b"HUD1 on\n")
                    note(kind="hud", on=True)
                continue
            if data[:4] == b"STA1":
                lines = status(data, fds)
                for fd in fds:
                    os.close(fd)
                if lines is None:
                    note(kind="refused", why="status")
                    s.send(b"FRAME error 0 EINVAL\n")
                else:
                    note(kind="status", lines=lines)
                continue
            if data[:4] == b"FRM3":
                frame3(s, held, data, fds)
                continue
            if data[:6] == b"INPUT ":
                inputline(s, held, routes, data, fds)
                continue
            if data[:9] == b"KEYBOARD ":
                kbdline(s, data, fds)
                continue
            if data[:8] == b"DISPLAY ":
                rateline(s, data, fds)
                continue
            if data[:7] == b"GLYPHS ":
                glyphline(s, conns, vers, data, fds)
                continue
            frame(s, images, data, fds)


main()
