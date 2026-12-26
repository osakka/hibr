# Appearance > Always Show Search: one switch, and every window that can be searched
# shows its bar, on the same row, all the time; without it a bar comes with `/`.
"$HIBR" tests/show <<'E'
put README.md one.md
run files 16 84
gone / Search
key /
type READ
row 1 of
key escape
gone /READ
run pane appearance 30 90
click Always Show Search
key enter
row Always Show Search
# This window is one of them
row / Search
run files 16 84
row / Search
click / Search
type READ
row /READ
row 1 of
key escape
row / Search
# And off again
run pane appearance 30 90
row / Search
click Always Show Search
key enter
row Always Show Search
gone / Search
slow
E
# reads: programs/desktop/control-panel programs/desktop/system programs/desktop/themes programs/desktop/colours
