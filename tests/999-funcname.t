# FUNCNAME is the call stack, compared against bash (Gitea #700): innermost
# first, main at the bottom of a script file, source for a file sourced in
# between, empty outside any function, an assignment ignored.
a() { echo "a: ${FUNCNAME[*]} n=${#FUNCNAME[@]} 0=${FUNCNAME[0]} plain=$FUNCNAME"; }
b() { a; echo "b: ${FUNCNAME[*]}"; }
b
echo "top: [${FUNCNAME[*]}] ${#FUNCNAME[@]}"
r() { if [ "$1" -gt 0 ]; then r $(($1 - 1)); else echo "deep: ${FUNCNAME[*]}"; fi; }
r 3
t=${TMPDIR:-/tmp}/hibr-funcname-$$.sh
printf 'echo "in source: [${FUNCNAME[*]}]"\nc() { echo "c: ${FUNCNAME[*]}"; }\nc\n' > "$t"
. "$t"
d() { . "$t"; }
d
rm -f "$t"
e() { FUNCNAME=x; echo "assigned: ${FUNCNAME[0]}"; }
e
x=$(a)
echo "sub: $x"
( a )
eval a
for k in "${!FUNCNAME[@]}"; do echo "key $k"; done
f() { for k in "${!FUNCNAME[@]}"; do echo "f key $k ${FUNCNAME[$k]}"; done; }
f
