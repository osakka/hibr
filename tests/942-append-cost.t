# What an append costs does not grow with what is there already: four times the
# pieces take about four times as long, where each walked the whole list or
# copied the whole text twice and took sixteen to forty times (Gitea #735). A text's
# length is still counted, which shows in a long one, so it is given more.
# In processor time where the kernel tells it, so a busy machine changes nothing.
clock() { T=; read -r T _ 2> /dev/null < /proc/self/schedstat; [ -n "$T" ] && T=$((T / 1000)) || T=${EPOCHREALTIME/./}; }
us() { local t; clock; t=$T; "$@"; clock; U=$((T - t)); }
app() { A=(); for ((i = 0; i < $1; i++)); do A+=("line $i"); done; }
psh() { A=(); for ((i = 0; i < $1; i++)); do arr push A "line $i"; done; }
txt() { s=; for ((i = 0; i < $1; i++)); do s+="a line of some forty characters number $i"; done; }
for f in "app 9" "psh 9" "txt 20"; do
  m=${f#* }; f=${f% *}
  # The sanitizer's memory moves a text every time it grows.
  [ -z "$ASAN_OPTIONS" ] || [ "$f" != txt ] || m=80
  n=3000; a=; b=
  for k in 1 2 3; do
    us "$f" "$n"; [ -n "$a" ] && [ "$a" -le "$U" ] || a=$U
    us "$f" "$((n * 4))"; [ -n "$b" ] && [ "$b" -le "$U" ] || b=$U
  done
  [ "$b" -lt "$((a * m))" ] && echo "$f: as it should" || echo "$f: $a us for $n, $b us for four times as many"
done
