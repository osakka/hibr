# POSIX character classes in patterns -- [[:alpha:]], [[:space:]] and the
# rest -- in case, ${...} patterns, [[ == ]] and globbing. hibr read the
# bracket up to its first ], so every class was a set of punctuation and
# none ever matched. Compared against bash.
x='ab 1C_-'
for c in alnum alpha blank cntrl digit graph lower print punct space upper xdigit; do
	case "$x" in *[[:$c:]]*) r=yes ;; *) r=no ;; esac
	echo "$c in case: $r"
done
echo "[${x%%[[:space:]]*}]"
echo "[${x##*[[:space:]]}]"
echo "[${x//[[:digit:]]/#}]"
echo "[${x//[![:alnum:]]/.}]"
echo "[${x//[[:upper:][:digit:]]/^}]"
echo "[${x//[a[:digit:]]/*}]"
[[ $x == ab[[:space:]]* ]] && echo "[[ space: yes"
[[ $x == *[[:punct:]] ]] && echo "[[ punct at the end: yes"
case ']' in []]) echo "] first is a member" ;; esac
case 'b' in [!]a]) echo "and after a negation" ;; esac
case 'q' in [[:bogus:]]) echo bogus ;; *) echo "an unknown class holds nothing" ;; esac
d=$(mktemp -d)
touch "$d/a1" "$d/b2" "$d/cc"
for f in "$d"/[[:alpha:]][[:digit:]]; do echo "glob: ${f##*/}"; done
rm -rf "$d"
# Control characters beyond ASCII: a terminal may take U+009B for ESC [, so a
# text cleaned with the class has to lose it.
i=0
for c in $'\x1f' $'\x7f' $'\u0080' $'\u0085' $'\u009b' $'\u009f' $'\u00a0' $'\u00e9' $'\u200b' $'\u2028' $'\u2029' $'\ufeff'; do
	x="a${c}b" y= p=
	y=${x//[[:cntrl:]]/}
	[[ $c == [[:print:]] ]] && p=print
	i=$((i + 1))
	echo "control $i: ${#y} $p"
done
