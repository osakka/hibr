# A trapped signal that arrives while read waits on a pipe runs its trap
# there, as bash does, and read goes on reading unless the trap ended the
# shell. hibr restarted the read and ran the trap only when the read had
# returned -- and not at all when the read was the script's last command, so
# a server waiting on its input could not be stopped (the mcp cli's stdio).
( sleep 2 ) | "$SH" -c 'trap "echo trapped; exit 3" TERM
	(sleep 0.3; kill -TERM $$) &
	IFS= read -r x
	echo "not reached"'
echo "a trap that exits ends the read and the shell: $?"
( sleep 2 ) | "$SH" -c 's() { echo stopping; exit 0; }
	m() { trap s TERM; (sleep 0.3; kill -TERM $$) & IFS= read -r l; }
	m'
echo "even as the last command, in a function: $?"
( printf 'one\n'; sleep 1; printf 'two\n' ) | "$SH" -c 'trap "echo noted" USR1
	(sleep 0.3; kill -USR1 $$) &
	IFS= read -r x; IFS= read -r y
	echo "a trap that returns leaves read reading: [$x] [$y] $?"'
