# dt_putstyled: a line as html lines lays it out, drawn on its ground, each run in
# its pen and in its column, also after a glyph two columns wide. The rows reach the
# desktop's icons, so this machine's disks are left out of them.
d=${TMPDIR:-/tmp}/hibr-931-$$
mkdir -p "$d"
cat > "$d/styler.hibr" <<'E'
app styler "Styler" 0.1
# modules: html
styler_open() {
	local h
	need html
	h := html parse -t '<p>Hi 🎂 <b>bold</b> <i>it</i> <code>x=1</code> <a href=y>link</a> <del>old</del></p>'
	STYL := html lines "$h" 50
	html close "$h"
}
fn styler_draw(int id, int h, int w, int row, int col) {
	local r=1 g
	for g in "$DT_FACE" "$DT_CARD" "$DT_MINE"; do
		dt_putstyled "$id" "$r" 2 "${STYL[0]["t"]}" "${STYL[0]["s"]}" "$g"
		r=$((r + 1))
	done
	dt_putstyled "$id" "$r" 2 "no letters at all" ""
	dt_putstyled "$id" $((r + 1)) 2 "short of letters" "bb"
}
declare -gA STYL
command -v dt_app > /dev/null && dt_app styler "Styler" 9 60 once
E
"$HIBR" tests/show <<E | sed "s,$d,DIR,"
env DT_DISKS 0
install $d/styler.hibr
run styler 20 70
row Hi
colours 4
colours 5
colours 6
row no letters
row short of
E
rm -rf "$d"
