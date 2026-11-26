# A picture over an app's cells on the cells channel (ADR 0050, protocol 9),
# as the desktop's console takes it: one as the record has it is taken, up
# to an icon's 65,536 bytes; one whose length is not its size, one past the
# cap and one whose size would wrap break the connection; past the 32 a
# view may hold, the rest are skipped, and a frame saying more than 32 --
# or a run of them with no end -- is skipped whole. The app here is the test's own raw
# lines; under the sanitizers, that nothing is read past what was sent.
mod load ./build/mods/console.so
d=$(mktemp -d)
p=$d/desk.rt
listen -b "$p" L || { echo "no listener"; exit 1; }

# A fresh connection and its view v1, 3 by 10, for each case.
c=
fn dial() {
	if [ -n "$c" ]; then
		console cells drop "$c"
		exec {fd}>&- {c}>&-
	fi
	connect -U "$p" fd || { echo "no connect"; exit 1; }
	accept -t 1000 "$L" c || { echo "no accept"; exit 1; }
	console cells own "$c" v1 1 - 0 0 3 10 || echo "not owned"
}

# What taking the connection's lines came to: taken, or broken.
fn took(what) {
	local x st=0

	x := console cells take "$c" 2> "$d/err" || st=$?
	if [ "$st" = 0 ]; then
		echo "$what: taken"
	else
		echo "$what: broken, $(grep -c "dropped" "$d/err") said"
	fi
}

dial
printf 'w v1 1\ns 3 10\na 1 0 0 1 2 4 4 64 %s\ne\n' "$(str repeat A 64)" >&$fd
took "4 by 4, 64 bytes"
dial
printf 'w v1 1\ns 3 10\na 1 0 0 1 2 4 4 60 %s\ne\n' "$(str repeat A 60)" >&$fd
took "4 by 4 said as 60 bytes"
dial
printf 'w v1 1\ns 3 10\na 1 0 0 1 2 2147483648 2147483648 0 \ne\n' >&$fd
took "a size whose bytes wrap to 0"
dial
printf 'w v1 1\ns 3 10\na 1 0 0 1 2 128 129 66048 ' >&$fd
printf %s "$(str repeat B 66048)" >&$fd
printf '\ne\n' >&$fd
took "128 by 129, past the cap"
dial
printf 'w v1 1\ns 3 10\na 1 0 0 1 2 128 128 65536 ' >&$fd
printf %s "$(str repeat C 65536)" >&$fd
printf '\ne\n' >&$fd
took "128 by 128, the cap"
# Taken, with what is said at debug kept to be read.
fn quiet() {
	local HIBR_LOGLEVEL=3 x

	x := console cells take "$c" 2> "$d/err"
	return 0
}

# n pictures over the cells, slots from s, in one frame of v1.
# Written whole: a write per line would fill the socket's buffer, which
# counts each write's own overhead, before the desktop's side reads any.
fn pics(int s, int n, end = e) {
	local i t=$'w v1 1\n'

	for ((i = s; i < s + n; i++)); do
		t+="a $i 0 0 1 2 1 1 4 abcd"$'\n'
	done
	[ -z "$end" ] || t+=$'e\n'
	printf %s "$t"
}

dial
printf 'w v1 1\ns 3 10\ne\n' >&$fd
pics 1 33 >&$fd
quiet
echo "33 in one frame: $(grep -c "in a frame than a view may hold: skipped" "$d/err") frame skipped"
pics 1 32 >&$fd
pics 33 1 >&$fd
quiet
echo "32, then one more: $(grep -c "past the 32 a view may hold" "$d/err") skipped"
printf 'w v1 1\nx 1\na 40 0 0 1 2 1 1 4 abcd\ne\n' >&$fd
quiet
echo "one gone, one more: $(grep -c "past the 32 a view may hold" "$d/err") skipped"
pics 1 400 "" >&$fd
quiet
echo "400 with no end: $(grep -c "in a frame than a view may hold: skipped" "$d/err") frame skipped, $(grep -c dropped "$d/err") dropped"
console cells drop "$c"
exec {fd}>&- {c}>&- {L}>&-
rm -rf "$d"
echo done
