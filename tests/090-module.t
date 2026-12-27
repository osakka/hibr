mod load ./build/mods/sys.so
ml=$(mod list); rsub "$ml" "abi [0-9]+" "abi N"
upper module builtins work
echo "SYS_MOD=$SYS_MOD"
type upper
# mod list has two forms, decided on isatty(1): the one above, which is a
# pipe under this harness and is byte for byte what it has always printed,
# and a fitted one on a terminal. Six of the modules a desktop loads ran
# past eighty columns unfitted and wrapped (Gitea #132). Checked as a
# property rather than recorded line by line, so a module's description
# changing does not re-record this file.
mod load ./build/mods/pty.so
export HIBR_RC=/dev/null
# The longest line of a text in characters, m, and how many start with a blank, cont:
# counted here, since an awk may count bytes.
widest() {
	local l
	m=0 cont=0
	while IFS= read -r l; do
		l=${l//$'\r'/}
		[ "${#l}" -le "$m" ] || m=${#l}
		case $l in " "*) cont=$((cont + 1)) ;; esac
	done <<< "$1"
}
for c in 80 50 36; do
	i := pty spawn -r 24 -c "$c" "$PWD/build/hibr" -c \
		'mod load ./build/mods/console.so > /dev/null
		 mod load ./build/mods/pty.so > /dev/null
		 mod load ./build/mods/img.so > /dev/null
		 mod list'
	o := pty drain $i 2000
	pty close $i
	widest "$o"
	[ "$m" -gt 0 ] && [ "$m" -lt "$c" ] && echo "$c columns: fits" || echo "$c columns: TOO WIDE $m"
done
# mod avail the same, on a terminal (Gitea #545): it printed two lines a
# module -- the second its builtins, its own name again nine times in ten --
# with the ABI and the full path on every row. Each module is one line now,
# none starting with blanks, and each fits.
for c in 80 50 36; do
	i := pty spawn -r 24 -c "$c" /usr/bin/env HIBR_MODPATH="$PWD/build/mods" \
		"$PWD/build/hibr" -c 'mod avail'
	o := pty drain $i 3000
	pty close $i
	widest "$o"
	[ "$m" -gt 0 ] && [ "$m" -lt "$c" ] && l=fits || l="TOO WIDE $m"
	[ "$cont" = 0 ] && l+=", one line a module" || l+=", $cont continued lines"
	echo "mod avail at $c columns: $l"
done

mod drop sys
upper should now fail
