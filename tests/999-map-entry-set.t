# An entry that holds a map is set, and arr reaches a nested entry (Gitea #733's siblings).
m[a][b][c]=1; m[s]=x
echo "[${m[a]+x}] [${m[a][b]+x}] [${m[s]+x}] [${m[z]+x}] [${m[a]-dflt}] [${m[a]:-dflt}] [${m[a]}]"
json parse D '{"m":{"k":1},"e":{},"a":[],"n":null}'
echo "[${D[m]+x}] [${D[e]+x}] [${D[a]+x}] [${D[n]+x}] [${D[q]+x}]"
[[ -v m[a] ]] && echo "-v sees a map entry"
[[ -v m[q] ]] || echo "-v misses a missing one"
set -u; echo "set -u reads it empty: [${m[a]}]"; set +u
m[a][l][0]=x; arr push m[a][l] y z; echo "push ${m[a][l][*]}"
arr pop m[a][l] last; echo "pop $last, left ${m[a][l][*]}"
arr push m["k-1"] w; echo "quoted key ${m["k-1"][*]}: ${!m[@]}"
m[a][s][0]=pear; m[a][s][1]=apple; m[a][s][2]=fig
arr sort m[a][s]; echo "sort ${m[a][s][*]}"
arr sort m[a][s] -r; echo "reverse sort ${m[a][s][*]}"
n := arr len m[a][s]; echo "len $n"
arr contains m[a][s] fig && echo "contains fig"
m[a][d][0]=b; m[a][d][1]=b; arr uniq m[a][d]; echo "uniq ${m[a][d][*]}"
json parse J '{"tags":["x"]}'; arr push J[tags] "y z"; json emit J
n=0; for k in "${!m[@]}"; do n=$((n + 1)); done; echo "no stray variable: m has $n keys"
# arr keeps a nested entry where it stands and each element's JSON type
json parse J '{"tags":["b","a"],"n":[3,1,2],"u":[1,1,true,true],"name":"x"}'
arr sort J["tags"]; arr sort J["n"] -n; arr uniq J["u"]; json emit J
arr pop J["n"] last; echo "popped $last"; arr reverse J["n"]; json emit J
fn up(v) { ret "${v^^}"; }
fn keep(v) { [[ $v == k* ]] || return 1; }
json parse F '{"x":["ka","b","kc"],"y":1}'
arr filter F["x"] keep; arr map F["x"] up; json emit F
json parse A '[3,1,2]'; arr sort A -n; json emit A
# a scalar entry becomes element 0, as a+=(x) does
s[a]=one; arr push s["a"] two; echo "scalar ${s[a][*]}"
# a readonly variable is refused before anything changes
declare -A r=(); r[a][0]=1; readonly r
arr sort r["a"] 2> /dev/null; echo "readonly sort: $?, still [${r[a][*]}]"
arr push r["a"] 2 2> /dev/null; echo "readonly push: $?, still [${r[a][*]}]"
