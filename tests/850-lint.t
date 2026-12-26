# hibr --explain: parse a script, run nothing, and name each mistake a model
# (or a person) commonly makes in it. Every rule has a case that fires and a
# case beside it that must not.
h=$HIBR
case $h in /*) ;; *) h=$PWD/$h ;; esac
export HIBR_MODPATH=$PWD/build/mods
root=$PWD
d=$(mktemp -d)
cd "$d"

cat > bad.sh <<'EOF'
f="my file"
rm $f
rm "$f"
for x in $(ls); do echo "$x"; done
for x in *; do echo "$x"; done
cd /tmp
cd /tmp || exit
cd /
[ $x = y ] && echo yes
[ "$x" = y ] && echo yes
[ $# -eq 0 ] && [ ${#f} -gt 2 ]
n=0
[ $n -lt 3 ]
up := uname | cat
{ up := uname; echo "$up"; } | cat
up := uname
up := str upper x
unset 'm[$k]'
unset m["$k"]
g() {
	local a=$1 b=${m[$a]}
	local c=$1
	local e=${m[$c]}
	local out=$(false)
	echo "$?"
	ret "$b"
	return 1
}
h() {
	ret "$1"
	return 0
}
m[0]=x
echo "${m[row]}" "${m["row"]}"
declare -A s
echo "${s[row]}" "${other[row]}"
EOF
"$h" --explain bad.sh 2>&1 | sed 's/^hibr: [^:]*:/hibr: bad.sh:/'
echo "status $?"
"$h" --explain bad.sh > /dev/null 2>&1
echo "findings status $?"

echo "--- agent mode"
"$h" --agent --explain bad.sh 2>&1 | head -2
echo "--- clean"
printf 'x=1\necho "$x"\n' > good.sh
"$h" --explain good.sh
echo "status $?"
echo "--- nothing runs"
"$h" --explain -c 'echo ran; rm $f'
echo "status $?"
echo "--- a syntax error is status 2"
"$h" --explain -c 'if true; then' 2>&1
echo "status $?"
echo "--- standard input"
echo 'rm $f' | "$h" --explain 2>&1
echo "--- a callback that starts a process"
cat > cb.sh <<'EOF'
fn x_draw(int id, int h, int w, int row, int col) {
	t=$(date)
	u=$(date) # fork: a test of the excuse
	v=$(< /etc/hostname)
	console put -p "w$id" 1 1 "$t$u$v"
}
fn helper() {
	w=$(date)
}
tk() {
	y=`date`
}
dt_ticker tk
EOF
"$h" --explain cb.sh 2>&1 | sed 's/^hibr: [^:]*:/hibr: cb.sh:/'
echo "--- a predicate under set -e"
cat > pe.sh <<'EOF'
set -e
fn s() { [[ $x == y ]]; }
s || echo no
fn t() { [ "$x" = y ]; }
if t; then :; fi
fn u() { false; }
! u
fn v() { s; }
while v; do :; done
fn w() { grep -q x /etc/hostname; }
w && echo yes
fn br() {
	if [[ $x ]]; then
		return 0
	else
		test -n "$y"
	fi
}
br || :
fn bnd() { [[ $x ]]; }
if r := bnd; then :; fi
fn twice() { false; }
twice || :
twice || :
fn cs() {
	case $x in
	a) return 0 ;;
	*) [[ -n $y ]] ;;
	esac
}
cs || :
fn un() { let 0; }
until un; do :; done
fn cv() { command -v jq > /dev/null; }
cv || :
fn die() { echo "$1" >&2; exit 1; }
fn ok5() { [[ -f x ]] || die "no x"; }
ok5 || :
fn ok1() { [[ $x == y ]] || return 1; }
ok1 || echo no
fn ok2() { (( x > 1 )); }
ok2 || echo no
fn ok3() { echo hi; }
ok3 || echo no
fn ok4() { [[ $x == y ]]; }
ok4
EOF
"$h" --explain pe.sh 2>&1 | sed 's/^hibr: [^:]*:/hibr: pe.sh:/' | grep -v bind-no-ret
printf 'fn s() { [[ $x == y ]]; }\ns || echo no\n' > pn.sh
"$h" --explain pn.sh; echo "without set -e: $?"
printf '#!/usr/bin/hibr -e\nfn s() { [[ $x == y ]]; }\ns || echo no\n' > ps.sh
"$h" --explain ps.sh 2>&1 | sed 's/^hibr: [^:]*:/hibr: ps.sh:/'

# Both folders, since the products moved to programs/ (Gitea #252):
# `find examples` alone would lint the nine samples and silently stop
# linting the whole desktop, the catalogue and the vault client -- a
# glob list is where coverage goes to hide, which this tree has paid
# for twice.
echo "--- hibr's own examples are clean"
n=0
for f in $(find "$root/examples" "$root/programs" -name '*.hibr'); do
  n=$((n + 1))
  "$h" --explain "$f" || echo "findings in ${f#"$root"/}"
done
[ "$n" -gt 60 ] && echo "examples linted"

cd /
rm -rf "$d"
# reads: examples programs tools
