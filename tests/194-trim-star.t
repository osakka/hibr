# A star and then something of one length, trimmed from or replaced in a text
# long enough for the one-pass way (HIBR_TRIMN), every form against bash.
LC_ALL=C.UTF-8
shopt -s extglob
pad=$(printf 'x%.0s' {1..70})
for v in "${pad}ab-ab-${pad}" "ab${pad}" "${pad}ab" "$pad" "é漢${pad}é漢${pad}" "${pad}"$'\xa9'"ab${pad}" "a*b${pad}a*b"; do
	for p in '*ab' '*a?' '**-' '*[!x]' '*é' '*?漢' '*' '**' '*\*b' '*@(a)b' '*é*' '*zz' '*b-*b' '*[[:punct:]]'; do
		echo "$p [${v#$p}] [${v##$p}] [${v%$p}] [${v%%$p}] [${v/$p/X}] [${v//$p/X}] [${v/#$p/X}] [${v/%$p/X}]"
	done
	q='a*b'
	echo "quoted [${v#*"$q"}] [${v##*"$q"}] [${v/*"$q"/X}]"
done
