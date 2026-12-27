# A context menu asked of an app that is busy opens when the app comes to it; once
# the person does something else instead, it does not, and that is done.
export HIBR_MODPATH=${HIBR_MODPATH:-$PWD/build/mods}
d=$(mktemp -d)
cat > "$d/busy.hibr" <<'A'
strict
app busy "Busy" 1.0
command -v dt_app > /dev/null && dt_app busy "Busy" 8 40
BU_SAID=ready
fn busy_draw(int id, int h, int w, int row, int col) { console put -p "w$id" 1 2 "it is $BU_SAID"; }
fn busy_key(int id, key) {
	case $key in
	b) sleep 1.5; BU_SAID=done ;;
	c) BU_SAID="given c" ;;
	*) return 1 ;;
	esac
}
fn busy_context(int id) { dt_menu "Busy"; dt_row "" 0 "Late Row" "" : ; }
A
# On a desktop that draws all the while, since a menu given up on is let go with a frame.
cat > "$d/session.hibr" <<A
. "$PWD/programs/desktop/desktop.hibr"
dt_regload "$d/busy.hibr"
often() {
	DT_FORCEONCE=1
	dt_want 50
	[ -n "\$DT_RVCTXT" ] && [ -n "\$GOES_ON" ] || return 0
	N=\$((N + 1))
	[ "\$N" != 8 ] || dt_input c
}
N=0
dt_ticker often
dt_open
dt_launch busy
dt_run
dt_close
A
# shift-f10 is the Context Menu key. Asked while the app is busy: late, and there all the same.
printf '%s\n' "run $d/session.hibr 14 60" 'wait it is ready' $'type b\e[21;2~' 'wait Late Row' 'key escape' 'gone Late Row' \
	'row it is' end | "$HIBR" tests/show | tr '\033' '^' | sed "s#$d#DIR#"
# The person goes on instead, 0.4 s later: their key is the app's, and no menu comes after it.
printf '%s\n' 'env GOES_ON 1' "run $d/session.hibr 14 60" 'wait it is ready' $'type b\e[21;2~' 'wait it is given c' \
	'gone Late Row' 'row it is' end | "$HIBR" tests/show | tr '\033' '^' | sed "s#$d#DIR#"
rm -rf "$d"
