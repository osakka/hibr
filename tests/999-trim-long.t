# Trimming up to a text near the end of a long one, or down to one near its
# start, is one pass over it: it took seconds at 160 KB, a search of the whole
# text again for every place it might end.
cur=
for ((i = 0; i < 4000; i++)); do cur+="line number $i of the text, some words"$'\n'; done
last="line number 3997 of" first="line number 3 of"
within() {
	local a=${EPOCHREALTIME/./}
	eval "r=\"$1\""
	local us=$((${EPOCHREALTIME/./} - a))
	((us < 1000000)) && echo "$2 ${#r}" || echo "$2 took $us us"
}
within '${cur#*"$last"}' 'the shortest, its end near the end:'
within '${cur##*"$first"}' 'the longest, its end near the start:'
within '${cur/#*"$first"/}' 'the same replaced at the front:'
within '${cur/*"$first"/}' 'and replaced anywhere:'
