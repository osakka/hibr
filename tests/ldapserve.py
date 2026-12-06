#!/usr/bin/env python3
"""A stand-in LDAP directory for tests/webserve.py: LDAPv3 over TCP, BER on
the wire, as glauth answers it -- simple bind, a subtree search, unbind.

    python3 tests/ldapserve.py PORT DATA.json LOG [CERT KEY]

With CERT and KEY it speaks LDAP over TLS (ldaps), from the first byte.

DATA is {"base": "dc=t", "users": {"cn=al,ou=users,dc=t": "pw", ...},
"groups": [{"dn": ..., "cn": ..., "memberUid": [...], "member": [...],
"uniqueMember": [...]}], "people": [{"dn": ..., "uid": [...]}]}. A group
may have no "cn", as glauth's ou=staff,ou=groups has none; "people" are
the entries a search-then-bind finds a user by (Gitea #687), and a
search's size limit is honoured as a server does, with code 4 past it.
Every bind DN and every search filter, as the server read it, is appended to
LOG one a line, so a check can see what webserve sent.

It refuses what a real server refuses and takes what one takes, including
the case that matters most: a simple bind with an empty password is an
unauthenticated bind, which RFC 4513 says succeeds -- so a client that
forwards an empty password logs anybody in, and only the client can stop
it. Searches are answered for a bound user only."""
import json
import ssl
import socketserver
import sys

DATA = {}
LOG = None


def blen(n):
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def tlv(tag, content):
    return bytes([tag]) + blen(len(content)) + content


def integer(v, tag=0x02):
    b = v.to_bytes(max(1, (v.bit_length() + 8) // 8), "big", signed=True)
    return tlv(tag, b)


def octets(s, tag=0x04):
    return tlv(tag, s.encode() if isinstance(s, str) else s)


def read_tlv(buf, i):
    tag = buf[i]
    i += 1
    n = buf[i]
    i += 1
    if n & 0x80:
        k = n & 0x7f
        n = int.from_bytes(buf[i:i + k], "big")
        i += k
    return tag, buf[i:i + n], i + n


def children(content):
    out, i = [], 0
    while i < len(content):
        t, c, i = read_tlv(content, i)
        out.append((t, c))
    return out


def result(op, mid, code, msg=""):
    body = tlv(0x0a, bytes([code])) + octets("") + octets(msg)
    return tlv(0x30, integer(mid) + tlv(op, body))


def unescape(s):
    """An escaped value read back: a backslash and two hex digits is that
    byte, a backslash and anything else is that character (RFC 4514, 4515)."""
    out, i = bytearray(), 0
    b = s.encode() if isinstance(s, str) else s
    hexd = b"0123456789abcdefABCDEF"
    while i < len(b):
        if b[i] == 0x5c and i + 2 < len(b) + 1 and all(c in hexd for c in b[i + 1:i + 3]) and len(b[i + 1:i + 3]) == 2:
            out.append(int(b[i + 1:i + 3], 16))
            i += 3
        elif b[i] == 0x5c and i + 1 < len(b):
            out.append(b[i + 1])
            i += 2
        else:
            out.append(b[i])
            i += 1
    return out.decode(errors="replace")


def dn_unescape(dn):
    return unescape(dn).lower()


def match(f, group):
    t, c = f
    if t == 0xa1:
        return any(match(x, group) for x in children(c))
    if t == 0xa0:
        return all(match(x, group) for x in children(c))
    if t == 0xa3:
        attr, val = [x[1].decode() for x in children(c)]
        vals = group.get(attr, [])
        if attr in ("member", "uniqueMember"):
            return any(dn_unescape(v) == dn_unescape(unescape(val)) for v in vals)
        return val in vals
    if t == 0x87:
        return c.decode() in group or c.decode() == "objectClass"
    return False


def fstr(f):
    t, c = f
    if t in (0xa0, 0xa1):
        return "(%s%s)" % ("&" if t == 0xa0 else "|", "".join(fstr(x) for x in children(c)))
    if t == 0xa3:
        a, v = [x[1].decode(errors="replace") for x in children(c)]
        return "(%s=%s)" % (a, v)
    return "(?)"


def note(line):
    with open(LOG, "a") as f:
        f.write(line + "\n")


class H(socketserver.BaseRequestHandler):
    def handle(self):
        buf, bound = b"", None
        while True:
            try:
                d = self.request.recv(65536)
            except OSError:
                return
            if not d:
                return
            buf += d
            while len(buf) >= 2:
                try:
                    t, c, end = read_tlv(buf, 0)
                except (IndexError, ValueError):
                    break
                if end > len(buf):
                    break
                buf = buf[end:]
                parts = children(c)
                mid = int.from_bytes(parts[0][1], "big")
                op, oc = parts[1]
                if op == 0x60:
                    ver, name, auth = children(oc)
                    dn = name[1].decode(errors="replace")
                    pw = auth[1].decode(errors="replace")
                    note("bind " + dn)
                    if not pw:
                        bound = None
                        self.request.sendall(result(0x61, mid, 0))
                    elif {dn_unescape(k): v for k, v in DATA["users"].items()}.get(dn_unescape(dn)) == pw:
                        bound = dn
                        self.request.sendall(result(0x61, mid, 0))
                    else:
                        bound = None
                        self.request.sendall(result(0x61, mid, 49, "Invalid credentials"))
                elif op == 0x42:
                    return
                elif op == 0x63:
                    p = children(oc)
                    base = p[0][1].decode()
                    limit = int.from_bytes(p[3][1], "big") if p[3][1] else 0
                    filt = p[6]
                    note("search " + base + " " + fstr(filt))
                    if not bound:
                        self.request.sendall(result(0x65, mid, 50, "Insufficient access"))
                        continue
                    sent, over = 0, False
                    for g in DATA.get("groups", []) + DATA.get("people", []):
                        if not g["dn"].lower().endswith(base.lower()) or not match(filt, g):
                            continue
                        if limit and sent >= limit:
                            over = True
                            break
                        attrs = tlv(0x30, octets("cn") + tlv(0x31, octets(g["cn"]))) if "cn" in g else b""
                        ent = octets(g["dn"]) + tlv(0x30, attrs)
                        self.request.sendall(tlv(0x30, integer(mid) + tlv(0x64, ent)))
                        sent += 1
                    self.request.sendall(result(0x65, mid, 4 if over else 0,
                                                "Size limit exceeded" if over else ""))
                else:
                    self.request.sendall(result(0x65, mid, 2, "Protocol error"))


class S(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main():
    global DATA, LOG
    port, data, LOG = int(sys.argv[1]), sys.argv[2], sys.argv[3]
    DATA = json.load(open(data))
    srv = S(("127.0.0.1", port), H)
    if len(sys.argv) > 5:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(sys.argv[4], sys.argv[5])
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    print("ready", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
