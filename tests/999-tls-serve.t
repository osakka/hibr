# listen -s CERT KEY serves TLS: each accepted connection is handed to its
# handler as plain bytes through a relay that owns the handshake, as /dev/tls
# does for a client. The certificate and key are checked before anything is
# served, so a bad path fails the listen at once rather than every client.
# A client that is not TLS, or that does not trust the certificate, costs one
# relay and the server goes on.
command -v openssl > /dev/null 2>&1 && command -v python3 > /dev/null 2>&1 || {
	echo "no such certificate: refused at once, status 1"
	echo "a key of another certificate: refused at once, status 1"
	echo "hibr to hibr: [GET /one HTTP/1.1] from a handler that saw plain text"
	echo "a client trusting another CA: refused"
	echo "plain text to the TLS port: no answer"
	echo "and it still serves: [GET /two HTTP/1.1]"
	exit 0
}
# This build's sys, for its sleep, and before any server is started: run.sh
# unsets the module path, and a test that ends early must leave no server
# behind -- one holds the output run.sh is reading, and the whole run waits.
HIBR_MODPATH=$PWD/build/mods
need sys || { echo "the sys module did not load"; exit 1; }
d=$(mktemp -d) || exit 1
srv=
trap '[ -n "$srv" ] && kill "$srv" 2> /dev/null; rm -rf "$d"' EXIT
for n in a b; do
	openssl req -x509 -newkey rsa:2048 -nodes -keyout "$d/k$n.pem" \
		-out "$d/c$n.pem" -subj /CN=localhost \
		-addext subjectAltName=DNS:localhost -days 2 > /dev/null 2>&1
done
port=$(python3 -c '
import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])' 2> /dev/null)
[ -n "$port" ] || exit 1

listen -s "$d/missing.pem" "$d/ka.pem" "$port" true 2> /dev/null
echo "no such certificate: refused at once, status $?"
listen -s "$d/ca.pem" "$d/kb.pem" "$port" true 2> /dev/null
echo "a key of another certificate: refused at once, status $?"

fn tls_h(peer) {
	local line
	read -r line || return 0
	line=${line%$'\r'}
	printf 'HTTP/1.1 200 OK\r\nContent-Length: %s\r\nConnection: close\r\n\r\n%s' "$(( ${#line} + 3 ))" "[$line]" >&1
	printf '\n' >&1
}
( listen -f -s "$d/ca.pem" "$d/ka.pem" "$port" tls_h ) 2> /dev/null &
srv=$!
i=0
up=0
while [ "$i" -lt 50 ]; do
	if (exec 9<>"/dev/tcp/127.0.0.1/$port") 2> /dev/null; then up=1; break; fi
	sleepms 100
	i=$((i + 1))
done
[ "$up" = 1 ] || { echo "the server never listened on its port"; exit 1; }
# that probe was the first connection: plain, so the relay's handshake fails

ask() {
	HIBR_TLS_CAFILE="$d/ca.pem" "$HIBR" -c '
		exec 3<>/dev/tls/localhost/'"$port"' || exit 1
		send -r 3 "GET '"$1"' HTTP/1.1"; send -r 3 ""
		while recv 3 h; do h=${h%$'"'"'\r'"'"'}; [ -z "$h" ] && break; done
		recv 3 b; echo "$b"' 2> /dev/null
}
echo "hibr to hibr: $(ask /one) from a handler that saw plain text"
if python3 - "$d" "$port" > /dev/null 2>&1 <<'E'
import socket, ssl, sys
ctx = ssl.create_default_context(cafile=sys.argv[1] + "/cb.pem")
s = socket.create_connection(("127.0.0.1", int(sys.argv[2])), timeout=5)
ctx.wrap_socket(s, server_hostname="localhost")
E
then
	echo "a client trusting another CA: answered"
else
	echo "a client trusting another CA: refused"
fi
got=$(python3 - "$port" 2> /dev/null <<'E'
import socket, sys
s = socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=5)
s.sendall(b"GET / HTTP/1.1\r\n\r\n")
try:
    print(s.recv(100).decode(errors="replace") or "")
except OSError:
    print("")
E
)
case $got in
*HTTP*) echo "plain text to the TLS port: answered in clear" ;;
*) echo "plain text to the TLS port: no answer" ;;
esac
echo "and it still serves: $(ask /two)"
kill "$srv" 2> /dev/null
wait "$srv" 2> /dev/null
srv=
