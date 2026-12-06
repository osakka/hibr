# Prefix assignments meeting declare, local and name references, as bash
# has them (Gitea #616).
echo "-- declare -gx keeps the export, the old value comes back"
E=keep; E=tmp declare -gx E; declare -p E; env | grep '^E='
f() { F=tmp declare -gx F; }; F=keep; f; declare -p F
f2() { declare -gx F2; }; F2=keep; F2=tmp f2; declare -p F2
G=keep; G=tmp eval 'declare -gx G'; declare -p G
X=1; X=2 export X; declare -p X
echo "-- a local with no value starts as its prefix's"
g1() { local R; declare -p R; }; R=tmp g1
g2() { local -r R2; declare -p R2; }; R2=tmp g2
g3() { local -x Q=1; declare -p Q; }; Q=tmp g3
g4() { local R4; declare -p R4; }; R4=out; R4=tmp g4; declare -p R4
g6() { local -i N; declare -p N; }; N=5 g6
g7() { h() { local R7; declare -p R7; }; h; }; R7=tmp g7
g8() { local R8=new; declare -p R8; }; R8=tmp g8
echo "-- a prefix is a plain variable, whatever the name's attributes"
declare -i I=4; declare -u U=x
h() { echo "$I $U"; declare -p I U; }; I=1+1 U=abc h; declare -p I U
I=1+1 U=abc env | grep '^[IU]=' | sort
I=x+ eval 'echo $I'; echo $I
I=1+1 export I; declare -p I
declare -i J=4; J=1+1 declare -gx J; declare -p J
declare -u V=x; V=abc export V; declare -p V
declare -i K=4; k() { K=9; }; K=1+1 k; declare -p K
echo "-- a reference to an element reads and sets it"
a2=(x y); declare -n re='a2[1]'; echo "$re"; re=X; echo "${a2[*]}" "$re"
declare -A m=([k]=v); declare -n mr='m[k]'; echo "$mr"; mr=w; echo "${m[k]}"
a=(1 2); declare -n r5='a[5]'; r5=z; echo "${!a[*]} ${a[*]}"
fr() { local -n r=$1; echo "$r"; r=hi; }; b=(p q); fr 'b[0]'; echo "${b[*]}"
declare -n no='a2[9]'; echo "${no-unset}"
echo "-- refused, as bash refuses them"
{ b[1]=tmp env; } 2>/dev/null | grep -c 'b\[1\]'
declare -n bad=1x 2>/dev/null; echo "status $?"
