# The grounds a window is laid out on (wm/grounds.hibr), for every scheme that
# comes with hibr: pane, card, one's own block, and the grey read on them.
mod load ./build/mods/math.so > /dev/null
dt_share() { :; }
dt_onset() { :; }
dt_want() { :; }
declare -A j
DT_FACE= DT_INK= DT_ACTIVE= DT_WELL='#2d3748'
. programs/desktop/wm/grounds.hibr

# WCAG's own sum in floating point, not the desktop's whole numbers.
lum() {
	local c=$1 i x v s=0
	local -a w=(0 0.2126 0 0.7152 0 0.0722)
	for i in 1 3 5; do
		x=$((16#${c:$i:2}))
		x := math -s 9 "x / 255"
		v := math -s 9 "x <= 0.03928 ? x / 12.92 : pow((x + 0.055) / 1.055, 2.4)"
		s := math -s 9 "s + ${w[$i]} * v"
	done
	ret "$s"
}
reads() {
	local a b r
	a := lum "$1"
	b := lum "$2"
	r := math "(max(a, b) + 0.05) / (min(a, b) + 0.05) >= 4.5"
	[ "${r%.*}" = 1 ]
}
for f in programs/desktop/colours/*.json catalogue/colours/*.json; do
	[ -f "$f" ] || continue
	j=()
	json parse j < "$f"
	DT_FACE=${j["face"]} DT_INK=${j["ink"]} DT_ACTIVE=${j["active"]}
	dt_grounds
	n=${f##*/}
	bad=
	for p in "$DT_INK $DT_PANE" "$DT_INK $DT_CARD" "$DT_INK $DT_MINE" "$DT_SOFT $DT_FACE" "$DT_SOFT $DT_PANE" "$DT_SOFT $DT_CARD"; do
		reads $p || bad+=" $p"
	done
	echo "${n%.json}: $DT_PANE $DT_CARD $DT_MINE $DT_SOFT${bad:+ CANNOT BE READ:$bad}"
done
DT_CARDOWN='#ffffff' DT_FACE='#101820' DT_INK='#cbd5e0' DT_ACTIVE='#63b3ed'
dt_grounds
echo "a scheme's own card: $DT_CARD, the rest worked out: $DT_PANE $DT_MINE"
DT_CARDOWN= DT_FACE=default
dt_grounds
echo "a face with no colour of its own: $DT_PANE $DT_CARD $DT_MINE"

# And an app has them in its own process, and follows the scheme at once.
d=${TMPDIR:-/tmp}/hibr-930-$$
mkdir -p "$d"
cat > "$d/grounder.hibr" <<'E'
app grounder "Grounder" 0.1
fn grounder_draw(int id, int h, int w, int row, int col) {
	console pen "$DT_INK" "$DT_CARD"
	console put -p "w$id" 1 2 "grounds $DT_PANE $DT_CARD $DT_MINE $DT_SOFT  "
}
command -v dt_app > /dev/null && dt_app grounder "Grounder" 6 60 once
E
"$HIBR" tests/show <<E | sed "s,$d,DIR,"
install $d/grounder.hibr
run grounder 50 130
row grounds
# The scheme changed in Control Panel, its window still open
click 1 4
wait Control Panel
click Control Panel
wait ◐ Appearance
click ◐ Appearance
wait Tree Style
click midnight
wait neon
click paper
wait #dfddd8
row grounds
E
rm -rf "$d"
# reads: programs/desktop/control-panel programs/desktop/colours
