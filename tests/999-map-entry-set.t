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
