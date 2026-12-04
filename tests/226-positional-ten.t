# ${10} and above are positional parameters, at top level and in a
# function, with every operator; ${1}0 is $1 then a 0.
set -- 1 2 3 4 5 6 7 8 9 ten eleven
echo "[${10}] [${11}] [${12-unset}] [${#10}] [${10:-x}] [${10/e/E}] [$10] [${010}]"
f() { echo "[${10:-0}] [${9}] [${10}] [$#]"; }
f a b c d e f g h i j
f a b c d e f g h i
g() { set -- "$@" k l; echo "[${12}] [${11}] [${13:-none}]"; }
g a b c d e f g h i j
set -u
echo "[${11}]"
( echo "[${12}]" ) 2>/dev/null || echo "unset twelve under -u"
x10=v; echo "[$x10] [${x10}]"
