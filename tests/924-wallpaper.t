# Control Panel > Wallpaper, walked in one desktop: its rows, its own window for
# choosing a picture, what is saved, and that a second desktop finds it.
d=${TMPDIR:-/tmp}/hibr-924-$$
mkdir -p "$d/many"
for ((i = 0; i < 500; i++)); do mkdir "$d/many/d$i"; : > "$d/many/p$i.png"; done
for ((i = 0; i < 6000; i++)); do : > "$d/many/t$i.txt"; done
sed "s,{many},$d/many," <<'E' | "$HIBR" tests/show | sed "s,$d,DIR,"
put tests/img-2x2.png wall.png
put tests/img-quad.jpg zz.jpg
put tests/img-2x2.png sub/deep.png
put {many} sub/many
put README.md notes.txt
run pane wallset

# The rows and what they step through
row Mode
row Picture
row Drawn Now
key down down down right
row Mode
key down right
row Picture
gone Drawn Now

# The window for choosing: folders, then pictures, and nothing else
key up up enter
row 1 of
row sub/
row wall.png
row zz.jpg
gone notes.txt
row Select an image
row Apply
key down
wait Select an image
key down
gone Select an image
row 3 of
key down
gone Select an image
row 4 of

# One click chooses a folder, and the picture shown before goes; the second goes
# in; back goes up
click sub/
wait Select an image
click wall.png
gone Select an image
double sub/
wait deep.png
gone wall.png
# 7,000 entries, and keys pressed while they are read are kept
click many/
key enter down down
wait 3 of 1001
wheel down d1/
gone ../
wheel up d10/
wait ../
key backspace
wait deep.png
key backspace
wait wall.png

# Enter puts it on the wall, saved; Close leaves the panel
saved DT_WALLIMG
click wall.png
key enter
saved DT_WALLIMG
click Close
gone ┤ Wallpaper ├
row ┤ Control Panel ├

# Another desktop finds it as it was left
run pane wallset
row Mode
row Picture
saved DT_WALLIMG
slow
E
rm -rf "$d"
