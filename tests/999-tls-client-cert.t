# Certificates both ways (Gitea #741): `listen -s CERT KEY -A CA` serves only
# a client whose own certificate leads to CA, and its handler reads who that
# is in REMOTE_CERT, written so that no name can be made to read as another;
# HIBR_TLS_CERT and HIBR_TLS_KEY are what a client of this shell shows. One
# with no certificate, another authority's, or one not made for a client is
# dropped at the handshake, its handler never run -- nor does one that says
# nothing keep the others waiting.
command -v openssl > /dev/null 2>&1 && command -v python3 > /dev/null 2>&1 || {
	tail -n +2 "${0%.t}.expected"
	exit 0
}
HIBR_MODPATH=${HIBR_TESTMODS:-$PWD/build/mods}
export HIBR_MODPATH
need sys || exit 1
d=$(mktemp -d) || exit 1
srv=
trap '[ -n "$srv" ] && kill "$srv" 2> /dev/null; rm -rf "$d"' EXIT
cd "$d" || exit 1
{
	for n in ca other; do
		openssl req -x509 -newkey rsa:2048 -nodes -keyout $n.key -out $n.pem -subj /CN=$n -days 2
	done
	mk() {	# NAME CA SUBJECT EXTENSION...
		local n=$1 c=$2 sub=$3
		shift 3
		openssl req -newkey rsa:2048 -nodes -keyout "$n.key" -out "$n.csr" -subj "$sub"
		printf '%s\n' "$@" > "$n.ext"
		openssl x509 -req -in "$n.csr" -CA "$c.pem" -CAkey "$c.key" -CAcreateserial -days 2 -extfile "$n.ext" -out "$n.pem"
	}
	mk server ca /CN=localhost subjectAltName=DNS:localhost extendedKeyUsage=serverAuth
	mk good ca "/O=itdlabs/CN=distributor" extendedKeyUsage=clientAuth
	mk sly ca "/CN=x,CN=distributor" extendedKeyUsage=clientAuth
	mk bad other /CN=distributor extendedKeyUsage=clientAuth
	cat good.pem good.key > both.pem
} > /dev/null 2>&1
port=$(python3 -c '
import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])')

listen -A ca.pem "$port" true 2> /dev/null
echo "-A without -s: $?"
listen -s server.pem server.key -A missing.pem "$port" true 2> /dev/null
echo "an authority that cannot be read: $?"

REMOTE_CERT=liar
fn who(peer) {
	local line

	echo run >> "$d/ran"
	read -r line || return 0
	printf '[%s] %s\n' "$REMOTE_CERT" "$line"
}
serve() {
	: > ran
	( listen "$@" -s server.pem server.key -A ca.pem "$port" who ) 2> /dev/null &
	srv=$!
	local i=0
	until (exec 9<>"/dev/tcp/127.0.0.1/$port") 2> /dev/null; do
		i=$((i + 1)); [ "$i" -lt 100 ] || exit 1
		sleepms 50
	done
}
ask() {	# as in: VAR=... ask WORD
	HIBR_TLS_CAFILE="$d/ca.pem" "$HIBR" -c '
		exec 3<>/dev/tls/localhost/'"$port"' || exit 1
		send -r 3 "'"$1"'"; recv 3 b && echo "$b" || echo refused' 2> /dev/null
}
for how in "" -f; do
	echo "--- listen $how"
	serve $how
	HIBR_TLS_CERT=good.pem HIBR_TLS_KEY=good.key ask one
	HIBR_TLS_CERT=both.pem ask "one file for both"
	HIBR_TLS_CERT=sly.pem HIBR_TLS_KEY=sly.key ask "a comma in a name"
	echo "no certificate: $(ask two)"
	echo "another authority's: $(HIBR_TLS_CERT=bad.pem HIBR_TLS_KEY=bad.key ask three)"
	echo "a server's, not a client's: $(HIBR_TLS_CERT=server.pem HIBR_TLS_KEY=server.key ask four)"
	echo "the handler ran: $(grep -c run ran)"
	if [ "$how" = -f ]; then
		exec 8<>"/dev/tcp/127.0.0.1/$port"
		s=${EPOCHREALTIME/./}
		HIBR_TLS_CERT=good.pem HIBR_TLS_KEY=good.key ask "with a silent client waiting"
		e=${EPOCHREALTIME/./}
		[ $((e - s)) -lt 8000000 ] && echo "not held up by it"
		exec 8>&-
		need fetch
		HIBR_TLS_CAFILE=ca.pem HIBR_TLS_CERT=good.pem HIBR_TLS_KEY=good.key fetch -o out "https://localhost:$port/f" 2> /dev/null
		grep -c run ran
	fi
	kill "$srv" 2> /dev/null
	wait "$srv" 2> /dev/null
	srv=
done
echo "--- one that cannot be used"
( listen -n 2 -s server.pem server.key "$port" who ) 2> /dev/null &
srv=$!
sleepms 500
# The refusal is met while sending or while receiving, whichever is first: the
# send's own message is left out, and what is asked is that nothing came back.
HIBR_TLS_CERT=good.pem HIBR_TLS_KEY=bad.key HIBR_TLS_CAFILE=ca.pem "$HIBR" -c '
	exec 3<>/dev/tls/localhost/'"$port"'; send -r 3 x; recv 3 b || echo refused' 2>&1 | sed '/^hibr: send: /d; s/: error:.*//; s/match.*:.*/match/'
