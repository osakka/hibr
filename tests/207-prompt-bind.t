# prompt list, prompt hash and prompt index fill the result slot and print
# nothing while one is bound, as every verb that answers does (Gitea #634):
# x := prompt list was empty with status 0 and the listing went to standard
# output. Both halves are read for each verb: nothing printed while bound,
# and what is bound is what it prints otherwise, less the last newline.
# Recorded: none of it is bash's.
mod load ./build/mods/prompt.so
d=${TMPDIR:-/tmp}/hibr-prompt-bind-$$
rm -rf "$d"; mkdir -p "$d"; cd "$d"
git init -q . && printf 'x\n' > a && printf 'yy\n' > b && git add a b
for v in list "hash a b" index; do
	out=$(x := prompt $v; echo "status $?"; printf '%s\n' "$x" > "$d/.got")
	prompt $v > "$d/.want"
	cmp -s "$d/.got" "$d/.want" && same=yes || same=no
	echo "$v: while bound printed [$out], bound what it prints: $same"
done
prompt hash a b
prompt index
cd / && rm -rf "$d"
