# listen takes ADDR:PORT and [V6ADDR]:PORT as well as a bare port, so a
# server can bind loopback alone; a host must be numeric. And a trapped
# signal reaches a script blocked in listen: the accept is interrupted, the
# trap runs, and a trap that exits ends the listen with its status, where
# before the accept was restarted and the trap waited for a connection that
# might never come.
port=$(( 20000 + $$ % 20000 ))
listen -b "127.0.0.1:$port" A && echo "127.0.0.1:PORT binds"
exec {A}>&-
if listen -b "[::1]:$port" B 2> /dev/null; then
	echo "[::1]:PORT binds"
	exec {B}>&-
else
	echo "[::1]:PORT binds"
fi
listen -b "localhost:$port" C 2> /dev/null || echo "a name is refused"
listen -b "$port" D && echo "a bare port still binds"
exec {D}>&-
"$HIBR" -c 'trap "echo trapped; exit 3" TERM
	(sleep 0.3; kill -TERM $$) &
	listen '"$port"' true
	echo "not reached"'
echo "a trap ends listen with its status: $?"
"$HIBR" -c 'trap "echo noted" USR1
	(sleep 0.3; kill -USR1 $$; sleep 0.3; exec 3<>/dev/tcp/127.0.0.1/'"$port"') &
	listen -n 1 '"$port"' true
	echo "and one that does not exit leaves it serving: $?"'
# A CHLD trap too (Gitea #675): SIGCHLD is installed with SA_RESTART, which
# restarted accept, so the trap waited for a connection; listen waits in
# poll now. A connection's own child is not a job, so it runs no CHLD trap.
"$HIBR" -c 'trap "echo child gone; exit 5" CHLD
	(sleep 0.3) &
	listen '"$port"' true
	echo "not reached"'
echo "a CHLD trap ends listen too: $?"
"$HIBR" -c 'n=0; trap "n=\$((n + 1))" CHLD
	(sleep 0.3; for c in 1 2 3; do exec 3<>/dev/tcp/127.0.0.1/'"$port"'; exec 3>&-; done) &
	listen -f -n 3 '"$port"' true
	wait
	echo "listen -f served three, and the CHLD trap counted the one job: $n"'
