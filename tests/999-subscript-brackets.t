# A subscript ends where the word's own brackets say, never where the text
# a quoted part or an expansion produced happens to hold a ] or an =: a key
# "a[b]c" was stored as "a[b" and a key holding "] ==>" split the
# assignment itself, so the value read back empty and the iteration showed
# a key cut short and a value that began with the rest of it. bash decides
# a statement assignment's subscript as it parses it, and so does hibr now
# (0.99.560). Compared against bash.

show() {
	local k
	for k in "${!S[@]}"; do
		printf '<%s>=<%s>\n' "$k" "${S["$k"]}"
	done | LC_ALL=C sort
	echo "n=${#S[@]}"
}

declare -A S
key="1|kernel||e820: update [mem 0xd9-0xd9f] System RAM ==> device reserved"
S["$key"]=7
echo "[${S["$key"]}]"
k2="a[b]c"
S["$k2"]=8
echo "[${S["$k2"]}]"
for k in ']' '[' '=' ']=' 'x]=y' 'a b' ' [ ' 'p]q[r' 'm[n' '[]' ']]' '[[' 'z ]= w'; do
	S["$k"]="v:$k"
done
show
for k in ']' '[' '=' ']=' 'x]=y' 'a b' 'p]q[r' 'm[n' ']]' '[['; do
	echo "read [$k] [${S["$k"]}] len=${#S["$k"]} def=${S["$k"]:-none}"
done

S["$key"]+=+1
S["]="]+=more
echo "+= [${S["$key"]}] [${S["]="]}]"

[[ -v S["$key"] ]] && echo "-v key set"
[[ -v S["x]=y"] ]] && echo "-v x]=y set"
[[ -v S["nope]"] ]] || echo "-v nope] unset"
unset S["$key"]
unset S["x]=y"]
k3='[]'
unset S["$k3"]
[[ -v S["$key"] ]] || echo "-v key gone"
show

x2='p[q'
S["$x2"]=gone
unset S[$x2]
[[ -v S["p[q"] ]] || echo "unset S[\$x2] took p[q"
S['p]q']=sq
echo "single quotes [${S['p]q']}] [${S["p]q"]}]"
declare -A A=(["k]l"]=1)
A+=(["k]l"]=2 ["m]=n"]=3 [o]=4)
echo "append [${A["k]l"]}] [${A["m]=n"]}] n=${#A[@]}"
eval "$(declare -p A | sed 's/ A=/ B=/')"
for k in "k]l" "m]=n" o; do echo "round trip [$k] [${B["$k"]}]"; done
echo "round trip n=${#B[@]}"

x=']'
S[$x]=unquoted
y='b]=c'
S[$y]=two
echo "unquoted [${S[$x]}] [${S["b]=c"]}]"

S[x[y]z]=nested
echo "nested [${S[x[y]z]}] [${S["x[y]z"]}]"

e="k=v"
read -r S["$e"] <<< "read into ="
read -r S["$e x"] S["two words"] <<< "first rest of it"
printf -v S["p=q"] '%s-%s' pf v
printf -v 'S[r s]' '%s' quoted-whole
echo "[${S["$e"]}] [${S["$e x"]}] [${S["two words"]}] [${S["p=q"]}] [${S["r s"]}]"

declare -A I=(["k]l"]=1 ['m]=n']=2 [o=p]=3 ["$key"]=4 [$x]=5)
for k in "k]l" "m]=n" "o=p" "$key" "]"; do
	echo "init [$k] [${I["$k"]}]"
done
echo "init n=${#I[@]}"

a=("[2]=y" z)
x2='[5]=q'
b=("$x2")
echo "values [${a[0]}] [${a[1]}] [${b[0]}] ${#a[@]} ${#b[@]}"
read -ra r <<< "[k]=v [1]=w"
echo "read -a [${r[0]}] [${r[1]}] ${#r[@]}"
mapfile -t mf <<< "[3]=m"
echo "mapfile [${mf[0]}] ${#mf[@]}"
f() { echo "args $# [$1]"; }
f "[1]=x"

declare -A N
k5='k]1'
S["$k5"]=40
echo "arith $(( S["$k5"] + 2 ))"
(( S["$k5"] += 5 ))
echo "arith [${S["k]1"]}]"
let 'S["x]y"]=9'
echo "let [${S["x]y"]}]"
k6='k[2'
N["$k6"]=3
echo "arith $(( N["$k6"] * 2 ))"

i=0
declare -A L
while (( i < 3 )); do
	L["r]$i"]=$i
	L["s=$i"]+=x
	i=$((i + 1))
done
for k in "r]0" "r]2" "s=1"; do echo "loop [$k] [${L["$k"]}]"; done
