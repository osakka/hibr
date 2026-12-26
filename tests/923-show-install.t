# desktop show drives an app of another project as an install would have it:
# its files placed by the project's own packaging/catalogue, a stand-in server
# started before it, and that server's address told to it.
export HIBR_MODPATH=${HIBR_MODPATH:-$PWD/build/mods}
d=$(mktemp -d)
mkdir -p "$d/packaging" "$d/src"
cat > "$d/src/greet.hibr" <<'A'
strict
# Says what the server it was told answers.
app greet "Greets" 1.0
# part: control-panel/greetset.hibr
command -v dt_app > /dev/null && dt_app greet "Greet" 6 40
GR_SAID=
fn greet_open(int id, arg = "") {
	local fd
	exec {fd}<>"/dev/tcp/${GREET_SERVER%:*}/${GREET_SERVER#*:}" || return 0
	IFS= read -r -t 5 GR_SAID <&"$fd"
	exec {fd}>&-
}
fn greet_draw(int id, int h, int w, int row, int col) { console put -p "w$id" 1 2 "it said: $GR_SAID"; }
fn greet_key(int id, key) { [ "$key" = x ] || return 1; GR_SAID="you pressed x"; }
A
cat > "$d/src/greetset.hibr" <<'A'
strict
app greetset "Greet's pane" 1.0
declare -g GREET_LOUD="${GREET_LOUD-off}"
command -v cp_pane > /dev/null && cp_pane greetset "Greeting" app "g"
fn greetset_rows(int w) { CP[$w][0]["kind"]=set; CP[$w][0]["text"]="Loud Greeting"; CP[$w][0]["val"]=$GREET_LOUD; ret 1; }
A
cat > "$d/server" <<'A'
answer() { echo "hello from the stand-in"; }
p=$((20000 + $$ % 20000))
case $HOME:$XDG_DATA_HOME in */hibr-show-*:"${HOME%/home}"/data) ;; *) echo "the server has somebody's home: $HOME"; exit 1 ;; esac
( sleep 0.3; echo "127.0.0.1:$p" ) &
listen -n 3 "127.0.0.1:$p" answer
A
printf '%s\n' '# file, a tab, its place' $'src/greet.hibr\tapps/Internet/greet.hibr' \
	$'src/greetset.hibr\tcontrol-panel/greetset.hibr' > "$d/packaging/catalogue"
printf '%s\n' "install $d/packaging/catalogue" "start chat $HIBR $d/server" 'env GREET_SERVER {chat}' 'env XDG_DATA_HOME /nowhere' \
	'run greet 12 60' 'wait it said: hello from the stand-in' 'key x' 'wait you pressed x' 'gone stand-in' \
	'run pane greetset 24 80' 'wait Loud Greeting' 'run nobody' end |
	"$HIBR" programs/desktop/session.hibr show | sed "s#$d#DIR#g; s#$HIBR#hibr#g; s/127.0.0.1:[0-9]*/ADDRESS/"
echo "exit ${PIPESTATUS[1]}"
rm -rf "$d"
