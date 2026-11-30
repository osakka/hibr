# 0065 — A cell keeps its face, and the pen's face travels beside the display

Status: accepted (Gitea #660, hibr's half of Blit #212 and Blit ADR 0243
step 4, built for 0.99.566)

## Context

Blit 0.3.143 draws a cell in one of several fonts, its faces. A terminal
that does says `Fnt` when asked by XTGETTCAP and lists them as `Fnts`,
`NUMBER:ID,...`. FNT, `CSI slot;number SP D`, binds one of nine slots to a
face's number, SGR 11 to 19 selects a bound slot, SGR 10 and SGR 0 the
primary; an unbound slot changes nothing, and a cell holds the face it was
drawn in, so a slot bound again later changes nothing already drawn. hibr
draws through three layers that each keep cells -- the console, the
terminal emulator a window or `hold` runs, and `hold`'s renderer per
display -- and a face has to cross all three, and the app runtime's cells
channel, without a display that does not select faces seeing any of it.

## Decision

1. **A cell keeps the face's number, never the slot**, in a byte of its
   own: `cn_cell.face`, `tm_cell.face`, `hd_cell.face`. Slots are a
   property of one terminal, bound on demand at the flush (`gx_faceto`,
   the least recently used of nine when all are taken), forgotten whenever
   that terminal's state is, and kept per display by hold. Rebinding is
   always safe because Blit resolves the face into the cell.
2. **The pen's face is part of the pen**: `console pen` puts it back to the
   primary, as it does the line colour, and `console face N` sets it after.
3. **The face reaches the console beside the display interface, not in
   it**: `"dpface"`, a table of one function, as `"scroll"`, `"dpover"` and
   `"dpframes"` are. Changing `"display"` would have moved its exact
   version and stranded every module outside this tree that asks for it.
   The emulator's interface, which only `hold` uses, went to 16 for
   `faceat`.
4. **Only a terminal that said `Fnt` is sent a face**, and only one it
   listed; anything else is the primary. A held program asks through the
   emulator, which passes `Fnt` and `Fnts` on to the displays as it passes
   the device attributes; every display answers, and the console keeps a
   yes over a later no, since hold sends a face to no display that did not
   say it can draw one. A terminal window of the desktop answers no.
5. Through the cells channel a run's face rides in the top byte of its
   attribute field, which no attribute uses, so the record did not change
   shape.

## Consequences

- A program in a terminal window keeps its faces in the emulator and they
  are drawn by the console when the desktop's own terminal selects faces;
  it is told no when it asks, since the window cannot know which display
  will show it.
- `console faces` in an app's own process answers nothing: that process
  has no terminal to ask, and the desktop does not share the list yet.
- A save of the emulator keeps each cell's face in the width word's second
  byte, which a reader from before masks away.
