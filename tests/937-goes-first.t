# An app's process is the one the kernel ends first where memory runs out (hibr #752):
# the app says how it is put forward, and how the desktop and a Terminal's program are.
export HIBR_MODPATH=${HIBR_MODPATH:-$PWD/build/mods}
[ -r /proc/self/oom_score_adj ] || { echo "skipped: no oom_score_adj here"; exit 0; }
d=$(mktemp -d)
read -r base < /proc/self/oom_score_adj
cat > "$d/first.hibr" <<'A'
strict
app first "First" 1.0
command -v dt_app > /dev/null && dt_app first "First" 8 50
fn first_draw(int id, int h, int w, int row, int col) {
	local n
	read -r n < "/proc/$$/oom_score_adj"
	console put -p "w$id" 1 2 "this app: $n"
}
A
cat > "$d/session.hibr" <<A
. "$PWD/programs/desktop/desktop.hibr"
dt_regload "$d/first.hibr"
dt_open
dt_launch first
read -r n < /proc/\$\$/oom_score_adj
echo "\$n" > "\$HOME/desk"
dt_run
dt_close
A
echo 'until [ -s "$HOME/desk" ]; do sleep 0.05; done; echo "the desktop: $(( $(cat "$HOME/desk") - BASE ))"' > "$d/desk.hibr"
printf '%s\n' "env BASE $base" "run $d/session.hibr 14 60" 'row this app' "start desk $HIBR $d/desk.hibr" \
	'run term 20 90' 'type echo "in Terminal: $(( $(cat /proc/$$/oom_score_adj) - BASE ))"' 'key enter' 'wait in Terminal: 0' end |
	"$HIBR" tests/show | sed "s#$d#DIR#g; s#$HIBR#hibr#g; s/^== env BASE .*/== env BASE/"
rm -rf "$d"
