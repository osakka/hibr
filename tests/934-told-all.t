# What an app's own process is told of the desktop's state (ADR 0050). The table of
# who reads what (mirrors.hibr) names files of this repository alone: an app from
# elsewhere is not in it and is told all names. One that was in it, as an older
# copy of itself, found no opener for any file (Messenger, 0.99.631).
n=0
while IFS= read -r f; do
	[ -n "$f" ] || continue
	n=$((n + 1))
	[ -f "programs/desktop/$f" ] || [ -f "catalogue/$f" ] || echo "in the table and not of this repository: $f"
done < <(sed -n 's/^declare -gA DT_RTKNOWN=(//p' programs/desktop/mirrors.hibr | grep -oE '\[[^]]+\]=1' | sed 's/^\[//; s/\]=1$//')
[ "$n" -gt 50 ] || echo "the table was not read: $n"
sed -n '/^declare -gA DT_RTAUD=(/p' programs/desktop/mirrors.hibr | grep -oE '[a-z-]+/[^"]*\.hibr' |
	grep -oE '(apps|system|control-panel|control-strip|menubar|savers)/([A-Z][A-Za-z &]*/)?[a-z0-9_-]+\.hibr' | sort -u |
	while IFS= read -r f; do
		[ -f "programs/desktop/$f" ] || [ -f "catalogue/$f" ] || echo "told by the table and not of this repository: $f"
	done

d=${TMPDIR:-/tmp}/hibr-934-$$
mkdir -p "$d/packaging" "$d/apps"
cat > "$d/apps/m.hibr" <<'E'
app messenger "An app that stands where another repository's does" 0.1
fn messenger_draw(int id, int h, int w, int row, int col) {
	local k=none
	[ "${#DT_OPENERORDER[@]}" -gt 0 ] && k=some
	console put -p "w$id" 1 2 "openers $k, card ${DT_CARD:-none}"
}
command -v dt_app > /dev/null && dt_app messenger "Messenger" 6 50 once
E
printf 'apps/m.hibr\tapps/Internet/messenger.hibr\n' > "$d/packaging/catalogue"
"$HIBR" tests/show <<E | sed "s,$d,DIR,"
install $d/packaging/catalogue
run messenger 16 70
row openers
E
rm -rf "$d"
# reads: programs catalogue
