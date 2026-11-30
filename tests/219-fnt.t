# Faces (Blit ADR 0243, Gitea #660): FNT, CSI slot;number SP D, binds one of
# nine slots to a face's number, and SGR 11-19 selects a bound slot, 10 the
# primary. A cell keeps the face it was drawn in, never the slot, so binding
# the slot again later changes no cell; an unbound slot changes nothing; SGR 0
# goes back to the primary; DECSC and DECRC keep the face with the pen; RIS
# and DECSTR unbind every slot. Recorded, since the module makes its own
# terminal and no other shell has one. `term cells` shows a face as f and
# its number among the attributes.

mod load ./build/mods/pty.so
mod load ./build/mods/term.so
E=$'\e'
fresh() { t := term new -r 4 -c 12; }
show() { local c; c := term cells "$t" 0; printf '%s\n' "$c" | cut -f1,4,5 | head -6; }

echo "-- bound, selected, back to the primary, and reset by SGR 0"
fresh
term feed "$t" "${E}[1;3 D${E}[2;4 D${E}[11mA${E}[12mB${E}[10mC${E}[11mD${E}[0mE"
show
echo "-- binding a slot again changes no cell already drawn"
fresh
term feed "$t" "${E}[1;3 D${E}[11mA${E}[1;5 D${E}[11mB"
show
echo "-- an unbound slot changes nothing; a binding short of a number or out of range binds nothing"
fresh
term feed "$t" "${E}[1;3 D${E}[11mA${E}[15mB${E}[4 D${E}[14mC${E}[0;3 D${E}[10mD${E}[10;3 D${E}[11mE"
show
echo "-- DECSC and DECRC keep the face with the pen"
fresh
term feed "$t" "${E}[1;3 D${E}[11m${E}7${E}[10mA${E}8${E}[1;3HB"
show
echo "-- RIS unbinds every slot"
fresh
term feed "$t" "${E}[1;3 D${E}c${E}[11mA"
show
echo "-- and so does DECSTR"
fresh
term feed "$t" "${E}[1;3 D${E}[!p${E}[11mA"
show
echo "-- a save keeps each cell's face, the pen's, and the slots bound"
fresh
term feed "$t" "${E}[1;3 D${E}[2;4 D${E}[12mA"
f=${TMPDIR:-/tmp}/hibr-219-$$.term
term save "$t" "$f"
p := pty spawn -r 4 -c 12 /bin/sleep 5
t := term adopt -r 4 -c 12 "$p" "$f"
rm -f "$f"
term feed "$t" "B${E}[11mC"
show
pty close "$p"
