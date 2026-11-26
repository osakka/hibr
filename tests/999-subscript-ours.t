# What hibr has beyond bash, held to the same rule as 999-subscript-brackets:
# a subscript ends at the word's own ], so a key's own ] or = is the key's.
# A := into such a key, nested maps, and read and printf -v into a key
# that holds a bracket -- bash calls those not a valid identifier, since it
# reads the target's text again; hibr keeps the quotes they were written
# with, and a target given whole as text is read as each subscript to its
# matching ], then each to the next ], then one key to the last ]. A target
# with no ] at its end is refused, status 1 for read and 2 for printf, as
# bash's are. printf -v and read reach a quoted key literally on an array
# that is not -A too (0.99.560). Recorded.

declare -A S M
v() { ret "val:$1"; }
k='a]b=c'
S["$k"] := v one
S["x[y"] := v two
echo "[${S["$k"]}] [${S["x[y"]}] n=${#S[@]}"

M["a]b"]["c=d"]=1
M["a]b"]["e]"]=2
k1='a]b'
k2='e]'
echo "[${M["a]b"]["c=d"]}] [${M["$k1"]["$k2"]}] ${#M["a]b"][@]}"
M["$k1"]["f"] := v three
echo "[${M["a]b"]["f"]}]"

read -r S["r]s"] <<< "read in"
read -r S["$k"] <<< "read again"
echo "[${S["r]s"]}] [${S["a]b=c"]}]"
printf -v S["$k"] '%s' printed
echo "status $? [${S["a]b=c"]}]"

read -r 'S[t]u]' <<< x
echo "status $?"
printf -v 'S[w]z]' %s y
echo "status $?"
x=']'
read -r S[$x] <<< z
echo "status $? n=${#S[@]}"

read -r 'S[open' <<< x
echo "status $?"
printf -v 'S[open' %s y
echo "status $?"
h=()
printf -v h["a-b"] %s x
read -r h["c-d"] <<< y
echo "plain array keys: ${!h[@]}"
a='p[q'
M["$a"]["x"]=1
M["$a"]["y"]=2
unset M[$a][x]
echo "left: ${!M["p[q"][@]}"

S['$k']=literal
unset 'S[$k]'
echo "n=${#S[@]} [${S["$k"]}]"
