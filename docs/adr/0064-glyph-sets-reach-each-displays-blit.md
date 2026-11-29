# 0064 — Glyph sets reach each display's Blit through that display

Status: accepted (the owner approved Blit's ADR 0245 on 2026-11-22; this
side, its phase 3, was agreed with Blit on 2026-11-28/29 and built for
0.99.563, Gitea #658)

## Context

Blit draws installable glyph sets: an icon font signed by Blit's release
key, given codepoints from a ledger of Blit's own and named
`x-<name>/<glyph>` (Blit ADR 0245). Blit fetches nothing. Something has to
hand it each set, and the design of that is Blit's ADR 0245 section 5,
"How Hibr's catalogue fits" and "Import through each display's
connection", which this record is hibr's half of. Blit's phase 2c (Blit
0.3.141) gave it the means:

- frame channel version 6, version 5 and `GLYPHS` lines: `sets` (the
  session's view, a page at a time, with a `generation`), `import` (five
  sealed memfds: `glyphs.manifest`, `glyphs.sig`, `names`, `font`,
  `licence`), `remove`, `rescan`, each answered `GLYPHS reply <req>
  <status> <length>` and JSON, and `GLYPHS changed 0 <generation>`
  unprompted when the view changes;
- the system sources, `glyph_system_dirs`, `/var/lib/hibr/glyphs` by
  default: root-owned `<name>/` folders Blit imports as root on a rescan;
- per-uid views: a set a session imports is that uid's alone.

A held desktop has one Blit session per display, possibly on different
Blits, so a set imported once into one Blit is missing from the others.

## Decision

**The catalogue places, the display imports.** One path, with nothing
that talks to Blit in the catalogue:

1. A fourteenth catalogue kind, `glyphs`. An entry is the set's `names`
   file (its bundle) and four parts of kind `glyphs`, `glyphs.manifest`,
   `glyphs.sig`, `font` and `licence`, each with its own `sha256`. It lands
   as one folder, `glyphs/<name>/`, built beside the old one and renamed
   into place, every folder 0755 and every file 0644: at system scope
   (`$HIBR_SYSDIR/glyphs`) that is the folder Blit reads as root, which
   takes nothing writable by anyone else and must never see half a set. A
   name is the id Blit gives it after `x-`: 1 to 30 of `a-z 0-9 - _`. The
   catalogue tells running desktops `rescan`, as for any other kind.

2. **One sync, in `mods/blitfr.c`**, shared by the two things that hold a
   connection to a Blit: hold's attaching client (one per display) and the
   console where nothing is between it and Blit. The hello is said at
   version 6 and again at 5 when refused EINVAL (a Blit older than
   0.3.141), where no `GLYPHS` line is ever sent. Each message is read
   whole at its own size -- a reply may be 192 kB, and a SOCK_SEQPACKET
   message read short loses its end for good -- and a `GLYPHS` message is
   dispatched by its first word before any line is split. A sync is: a
   rescan (so a system install reaches Blit), the view a page at a time,
   then one import or removal at a time -- what the person's folder
   (`$XDG_DATA_HOME/hibr/glyphs`) has and the view lacks at user scope, or
   holds there at another release or refused, is imported; what a session
   imported (`via frame`) that the folder no longer has is removed; an
   administrator's set (`via http`) never is -- and the view read once
   more, which is the display's report. Every step is an answer the
   caller's own drain hands back; nothing waits.

3. **When.** A client syncs at every attach, a renew after `hold upgrade`
   included, since a new connection starts afresh. The desktop relays its
   rescan: `hold glyphs sync` to every display's client of a held desktop,
   `console glyphs sync` unheld, which it also says at its start. A
   `GLYPHS changed` whose generation is not the one last read reads the
   view again.

4. **Busy and refused.** A 409 `glyph_import_active` holds the sync, to
   begin again on the next `GLYPHS changed` -- as agreed -- or after five
   seconds, because a change never comes when the import that held Blit
   failed or was another uid's. Any other refusal (403, 413, 422, 507) is
   reported with its code and never tried again on that connection at
   that release, which is also what stops a release Blit reads
   differently from looping import, changed, import.

5. **What each display holds** is reported: `hold glyphs` lists, per
   display, `id version scope via state release` a set and a set that
   could not be brought there as `id - user frame failed reason:status`;
   `console glyphs` the same for the one display unheld. That is what the
   Blit Glyphs pane needs for its per-display rows (Blit ADR 0245 section
   12, phase 3).

## Alternatives

- **The catalogue imports directly.** Refused: the catalogue may run with
  no Blit session at all (from ssh, under `pkexec` with a cleared
  environment, in an image build), knows nothing of the displays a desktop
  has, and a display that attaches later would never be given the set.
  Placing on disk serves every attach for free.
- **Each client watches the folder (inotify).** Refused: Blit ADR 0245
  already decided the relay through the desktop's rescan, which every
  other kind uses to learn of an install; a second notice path would be a
  parallel.
- **Removing every user set not in the folder.** Refused: only a set a
  session imported is a session's to remove, which is Blit's own rule too.

## Consequences

- A set placed while no desktop runs reaches each Blit at its display's
  next attach (held) or the desktop's next start (unheld).
- A `--system` install run as root through `pkexec` tells only root's
  desktops; the person's own desktop rescans Blit's system sources at its
  next attach or rescan.
- A refused set stays refused on that connection until the next attach;
  installing a new release is tried at once.
- `tests/glyphsets.py` drives all of it against `tests/frameserve.py`,
  which refuses what Blit refuses.

---

[← decisions](README.md)
