# A text put on the screen comes from anybody: a mail, a message, a file's name.
# A control character in it never reaches the terminal, which would act on it:
# write the clipboard, clear the screen. Nor in a link's address, nor in a
# notification. Letters, accents and wide ones around it stay as they are.
mod load ./build/mods/pty.so
d=${TMPDIR:-/tmp}/hibr-925-$$
mkdir -p "$d"
cat > "$d/s" <<'E'
mod load ./build/mods/console.so
console open
E1=$'\e' BEL=$'\a' C1=$'\u009b' RAW=$'\x9b' DEL=$'\x7f'
console put 1 0 "<one${E1}]52;c;aGk=${BEL}>"
console put 2 0 "<two${E1}[2J${C1}31m${DEL}>"
console put 3 0 "<three${RAW}1mé漢e"$'\u0301'">"
console put 4 0 "${E1}<four>"
console fill 5 0 1 4 "${E1}x"
console link "https://a.example/${E1}\\${E1}]52;c;aGk=${BEL}b"
console put 6 0 "<six>"
console link -
console flush
console notify "<seven${BEL}${E1}]52;c;aGk=${BEL}>"
sleep 0.3
E
id := pty spawn -r 10 -c 60 "$HIBR" "$d/s"
out := pty drain "$id" 1500
pty close "$id"
rm -rf "$d"
for w in one two three four; do
	x=${out#*"<$w"} x=${x%%">"*}
	[ "$w" = four ] && x=four
	printf '%s: %q\n' "$w" "$x"
done
case $out in *$'\e]52'*) echo "the clipboard was written" ;; *) echo "no clipboard" ;; esac
x=${out#*$'\e]8;;h'} x=${x%%$'\a'*}
printf 'link: %q\n' "h$x"
x=${out#*$'\e]9;'} x=${x%%$'\a'*}
printf 'note: %q\n' "$x"
