# Appending, compared with bash: where the next element of an array goes after
# holes, elements taken from the end, the middle and the front, and keys set out
# of order, in lists short and long -- a long one keeps the next index rather than
# looking for it (Gitea #735) -- and a text that grows where it stands. Sorted by
# key, since an array is read in the order it was written here (ADR 0006).
r=7
rnd() { r=$(((r * 1103515245 + 12345) % 2147483648)); R=$(((r / 65536) % $1)); }
run() {
  local -a A=()
  local i k
  for ((i = 0; i < $1; i++)); do
    rnd 20
    case $R in
    0|1) if [ "${#A[@]}" -gt 0 ]; then unset 'A[-1]'; fi ;;
    2) rnd "$(($2 * 2 + 1))"; unset "A[$R]" ;;
    3) rnd "$(($2 * 2 + 1))"; k=$R; A[k]="set $i" ;;
    4) k=$(printf '%s\n' "${!A[@]}" | sort -n | head -n 1); [ -z "$k" ] || unset "A[$k]" ;;
    5) A+=("two $i" "more") ;;
    *) A+=("app $i") ;;
    esac
    [ "${#A[@]}" -lt "$2" ] || A=()
  done
  echo "$1 $2: ${#A[@]}"
  for k in "${!A[@]}"; do echo "$k ${A[$k]}"; done | sort -n
}
run 400 12
run 1500 60
run 2500 600
# A copy counts for itself, and a scalar becomes element 0.
B=(); for i in {1..100}; do B+=("$i"); done
unset 'B[99]' 'B[98]'
B+=(x); echo "${#B[@]} ${B[98]}"
S=text; S+=(more); echo "${!S[*]} ${S[*]}"
# Text: joined to itself, typed, read only, exported, by reference, a name of capitals.
s=ab; s+=$s; s+="$s"; s+=; echo "$s"
declare -i n=5; n+=3; echo "$n"
declare -u up=a; up+=bc; echo "$up"
export E1=x; E1+=y; bash -c 'echo "$E1"'
declare -n ref=s; ref+=Z; echo "$s"
RESULT=a; RESULT+=b; FUNNY=a; FUNNY+=b; HOMEY=a; HOMEY+=b; echo "$RESULT $FUNNY $HOMEY"
unset none; none+=x; echo "$none"
f() { local s=in; s+=side; echo "$s"; }; f; echo "$s"
A=(one two); A+=x; echo "${A[*]}"
IFS=:; IFS+=,; v=a,b:c; printf '<%s>' $v; echo
(readonly ro=1; ro+=2) 2> /dev/null; echo "read only: $?"
