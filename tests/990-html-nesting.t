# Every block in every other, laid out within a time: a quote with a paragraph in it
# never came back until 0.99.635, since a line of the quote's bar alone was not taken
# for a blank one, and the layout went on adding the one it owed. It is a stranger's
# text that is laid out, in Mail and Messenger, while the window is drawn.
T=$(mktemp -d)
cat > "$T/pairs.hibr" <<'S'
mod load ./build/mods/html.so
declare -A l
B=("p" "h2" "blockquote" "div" "ul li" "ol li" "pre" "table tr td" "table_border=1 tr th" "dl dd" "dl dt" "section" "figure" "center" "form" "details" "b" "a_href=x")
wrap() { # WORDS TEXT
	local w o= c=
	for w in $1; do o+="<${w//_/ }>" c="</${w%%_*}>$c"; done
	ret "$o$2$c"
}
n=0 lost=0
for a in "${B[@]}"; do
	for b in "${B[@]}"; do
		i := wrap "$b" in
		j := wrap "$b" ""
		d1 := wrap "$a" "$i"
		d2 := wrap "$a" "one"$'\n'"$i"$'\n'"two$j"
		for d in "x${d1}y" "$d2"; do
			for w in 60 9; do
				echo "$a > $b at $w" > "$1"
				h := html parse -t "$d"
				l := html lines "$h" "$w"
				t=
				for k in "${!l[@]}"; do t+="${l[$k]["t"]} "; done
				[[ $t == *in* ]] || { lost=$((lost + 1)); echo "lost: $d"; }
				n=$((n + 1))
			done
		done
	done
done
echo "$n laid out, $lost without their text"
show() { h := html parse -t "$1"; l := html lines "$h" "${2:-30}" $3; for k in "${!l[@]}"; do echo "[${l[$k]["t"]}] ${l[$k]["s"]}"; done; echo; }
show '<blockquote><p>a</p></blockquote>'
show $'before\n<blockquote>\n<p>one</p>\n<p>two</p>\n<blockquote><p>deeper</p></blockquote>\n</blockquote>\n<p>after</p>'
show '<blockquote><h2>Head</h2><ul><li>a</li><li><p>b</p></li></ul></blockquote>z' 30 -a
show '<blockquote></blockquote><blockquote><p></p></blockquote>only'
rep() { local o; printf -v o "%*s" "$2" ""; ret "${o// /"$1"}"; }
q := rep "<blockquote>" 600
w := rep "word " 2000
h := html parse -t "$q$w"
l := html lines "$h" 60
echo "600 deep: ${#l[@]} lines, the last ends in ${l[$((${#l[@]} - 1))]["t"]##* }"
w := rep "<br>" 600000
h := html parse -t "x${w}y"
html lines "$h" 60 > "$1.cut" 2> "$1.err"
echo "too much: $(tail -1 "$1.cut") $(grep -c 'is cut there' "$1.err")"
S
timeout 60 "$HIBR" "$T/pairs.hibr" "$T/at"
s=$?
[ "$s" = 0 ] || echo "status $s, at: $(cat "$T/at")"
rm -rf "$T"
# reads: mods/html
