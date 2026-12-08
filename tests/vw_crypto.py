#!/usr/bin/env python3
"""Check the vw module's crypto against Bitwarden's formats, made independently.

    python3 tests/vw_crypto.py [path-to-hibr]

An account is built here the way Bitwarden's clients build one -- the
master key by PBKDF2-SHA256 (and by Argon2id through libargon2, when it
is there) over the lowercased email, stretched by HKDF-Expand into an
encryption and a MAC key, the user key wrapped as a type-2 EncString
(AES-256-CBC, HMAC-SHA256), items encrypted with it or with a key of
their own -- using Python's cryptography package, not the module. vwk
must give the same master password hash, open the user key, read the
items, refuse a wrong password or a tampered field, wrap and open the key
with a PIN and through a session, and make RFC 6238's TOTP codes.
"""
import base64, ctypes, ctypes.util, hashlib, hmac, os, subprocess, sys, urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen as sx
from screen import check, report, tree

try:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives import padding
except ImportError:
    print("vw_crypto: no cryptography package here, nothing compared")
    print("0 passed, 0 failed")
    sys.exit(0)

if len(sys.argv) > 1:
    sx.HIBR = os.path.abspath(sys.argv[1])
MODS = os.environ.get("HIBR_TESTMODS") or tree("build/mods")
EMAIL, PW, PIN, IT = "Pat.Doe@Example.com ", "correct horse battery staple", "4321", 5000


def stretch(k):
    return (hmac.new(k, b"enc\x01", hashlib.sha256).digest() +
            hmac.new(k, b"mac\x01", hashlib.sha256).digest())


def enc(data, key):
    iv = os.urandom(16)
    p = padding.PKCS7(128).padder()
    e = Cipher(algorithms.AES(key[:32]), modes.CBC(iv)).encryptor()
    ct = e.update(p.update(data) + p.finalize()) + e.finalize()
    mac = hmac.new(key[32:], iv + ct, hashlib.sha256).digest()
    b = lambda x: base64.b64encode(x).decode()
    return "2.%s|%s|%s" % (b(iv), b(ct), b(mac))


def vwk(script, stdin=""):
    r = subprocess.run([sx.HIBR, "-c", "mod load %s/vw.so\n%s" % (MODS, script)], input=stdin,
                       capture_output=True, text=True)
    return r.stdout.strip(), r.returncode, r.stderr


salt = EMAIL.strip().lower().encode()
mk = hashlib.pbkdf2_hmac("sha256", PW.encode(), salt, IT, 32)
mph = base64.b64encode(hashlib.pbkdf2_hmac("sha256", mk, PW.encode(), 1, 32)).decode()
uk = os.urandom(64)
protected = enc(uk, stretch(mk))
item = enc(b"hunter2 \xc3\xa9", uk)
ik = os.urandom(64)
itemkey = enc(ik, uk)
item2 = enc(b"behind its own key", ik)
KDF = "-e '%s' -k pbkdf2 -i %d" % (EMAIL, IT)

out, rc, err = vwk("vwk hash %s -s" % KDF, PW + "\n")
check("the master password hash is the one Bitwarden's clients send", out == mph and rc == 0, (out, mph, err))
out, rc, err = vwk("vwk hash %s -s > /dev/null; vwk open '%s' && vwk state; vwk dec '%s'; vwk dec -k '%s' '%s'"
                   % (KDF, protected, item, itemkey, item2), PW + "\n")
check("it opens the account's key and reads an item, and one behind a key of its own",
      out.split("\n") == ["unlocked", "hunter2 é", "behind its own key"], (out, err))
out, rc, err = vwk("vwk hash %s -s > /dev/null; vwk open '%s'; echo $?; vwk state" % (KDF, protected), "wrong\n")
check("a wrong master password opens nothing", out.split("\n") == ["1", "locked"], (out, err))
bad = item[:-6] + ("AAAA" if item[-6:-2] != "AAAA" else "BBBB") + item[-2:]
out, rc, err = vwk("vwk hash %s -s > /dev/null; vwk open '%s'; vwk dec '%s'; echo $?" % (KDF, protected, bad), PW + "\n")
check("a field whose MAC does not hold is refused, not decrypted", out == "1", (out, err))
out, rc, err = vwk("vwk hash %s -s > /dev/null; vwk open '%s'; w := vwk pin wrap %s -s; vwk lock; vwk state;"
                   " vwk pin open %s -s \"$w\" <<< '%s'; vwk state; vwk dec '%s'"
                   % (KDF, protected, KDF, KDF, PIN, item), PW + "\n" + PIN + "\n")
check("a PIN wraps the key and opens it again after a lock",
      out.split("\n") == ["locked", "unlocked", "hunter2 é"], (out, err))
out, rc, err = vwk("vwk hash %s -s > /dev/null; vwk open '%s'; w := vwk pin wrap %s -s; vwk lock;"
                   " vwk pin open %s -s \"$w\" <<< 9999; echo $?; vwk state"
                   % (KDF, protected, KDF, KDF), PW + "\n" + PIN + "\n")
check("and a wrong PIN does not", out.split("\n") == ["1", "locked"], (out, err))
out, rc, err = vwk("vwk hash %s -s > /dev/null; vwk open '%s'; s := vwk session new; vwk lock;"
                   " IFS=$'\\t' read -r k w <<< \"$s\"; vwk session open \"$k\" \"$w\"; vwk dec '%s'"
                   % (KDF, protected, item), PW + "\n")
check("a session key hands the vault to the next command, as BW_SESSION does", out == "hunter2 é", (out, err))
out, rc, err = vwk("vwk hash %s -s > /dev/null; vwk open '%s'; vwk idle 1; sleep 2; vwk state" % (KDF, protected), PW + "\n")
check("an idle vault locks itself", out == "locked", (out, err))
# RFC 6238's SHA-1 vectors, the 20-byte ASCII secret in base32.
sec = base64.b32encode(b"12345678901234567890").decode()
want = {59: "94287082", 1111111109: "07081804", 1234567890: "89005924", 2000000000: "69279037"}
got = {t: vwk("vwk totp 'otpauth://totp/x?secret=%s&digits=8' %d" % (sec, t))[0] for t in want}
check("TOTP codes are RFC 6238's", got == want, got)
form = "pat+é@x.com a/b~c"
out, rc, err = vwk("vwk form '%s'" % form)
check("a form value is percent-encoded byte by byte, as urllib does it",
      out == urllib.parse.quote(form, safe="~"), (out, err))

# vwk new (Gitea #701): a new account's keys, made by the module and read back
# here with the cryptography package.
def dec(es, key):
    iv, ct, mac = [base64.b64decode(x) for x in es[2:].split("|")]
    if not hmac.compare_digest(hmac.new(key[32:], iv + ct, hashlib.sha256).digest(), mac):
        raise ValueError("the MAC does not hold")
    d = Cipher(algorithms.AES(key[:32]), modes.CBC(iv)).decryptor()
    u = padding.PKCS7(128).unpadder()
    return u.update(d.update(ct) + d.finalize()) + u.finalize()


out, rc, err = vwk("vwk new %s -s" % KDF, PW + "\n")
parts = out.split("\t")
check("vwk new gives the master password hash, the wrapped user key and the wrapped RSA pair",
      rc == 0 and len(parts) == 4 and parts[0] == mph and parts[1].startswith("2.") and parts[3].startswith("2."),
      (out[:80], err))
try:
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_der_private_key
    nuk = dec(parts[1], stretch(mk))
    rsak = load_der_private_key(dec(parts[3], nuk), None)
    ok = (len(nuk) == 64 and rsak.key_size == 2048 and
          rsak.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo) == base64.b64decode(parts[2]))
except Exception as e:
    nuk, ok = b"", repr(e)
check("the user key opens under the master key, and the private key under the user key is a 2048-bit RSA key "
      "whose public half is the one sent", ok is True, ok)
out2, rc2, err2 = vwk("vwk new %s -s" % KDF, PW + "\n")
parts2 = out2.split("\t")
out3, rc3, err3 = vwk("vwk hash %s -s > /dev/null; vwk open '%s' && vwk state; vwk new %s -s" % (KDF, parts[1], KDF),
                      PW + "\n" + PW + "\n")
check("each account gets keys of its own, and the module opens the wrapped key as a login does",
      len(parts2) == 4 and parts2[1] != parts[1] and parts2[2] != parts[2] and out3.split("\n")[0] == "unlocked",
      (out3[:60], err3))

lib = ctypes.util.find_library("argon2")
if lib:
    a2 = ctypes.CDLL(lib)
    a2.argon2id_hash_raw.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_char_p,
                                     ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_void_p,
                                     ctypes.c_size_t]
    raw = ctypes.create_string_buffer(32)
    s2 = hashlib.sha256(salt).digest()
    if a2.argon2id_hash_raw(3, 64 * 1024, 4, PW.encode(), len(PW), s2, 32, raw, 32) != 0:
        sys.exit("libargon2 would not hash here")
    amk = raw.raw
    amph = base64.b64encode(hashlib.pbkdf2_hmac("sha256", amk, PW.encode(), 1, 32)).decode()
    aprot = enc(uk, stretch(amk))
    out, rc, err = vwk("vwk hash -e '%s' -k argon2 -i 3 -m 64 -p 4 -s; vwk open '%s' && vwk dec '%s'"
                       % (EMAIL, aprot, item), PW + "\n")
    check("an Argon2id account hashes and opens the same way", out.split("\n") == [amph, "hunter2 é"], (out, err))
else:
    check("an Argon2id account hashes and opens the same way (no libargon2 here: skipped)", True)

# Organisation keys (Gitea #702): wrapped by the cryptography package with
# RSA-OAEP -- SHA-1 for type 4, SHA-256 for type 3, and a type 6 carrying
# the MAC no client checks -- and opened by vwk org with the account's
# private key, which is PKCS#8 under the user key.
from cryptography.hazmat.primitives.asymmetric import rsa as _rsa, padding as _apad
from cryptography.hazmat.primitives import hashes as _h, serialization as _ser
rk = _rsa.generate_private_key(public_exponent=65537, key_size=2048)
priv = enc(rk.private_bytes(_ser.Encoding.DER, _ser.PrivateFormat.PKCS8, _ser.NoEncryption()), uk)


def owrap(data, sha256=False, pub=None, kind=None):
    h = _h.SHA256() if sha256 else _h.SHA1()
    ct = (pub or rk.public_key()).encrypt(data, _apad.OAEP(mgf=_apad.MGF1(algorithm=h), algorithm=h, label=None))
    return "%s.%s" % (kind or ("3" if sha256 else "4"), base64.b64encode(ct).decode())


o1, o2, o3 = os.urandom(64), os.urandom(64), os.urandom(64)
oik = os.urandom(64)
OPEN = "vwk hash %s -s > /dev/null; vwk open '%s'; " % (KDF, protected)
out, rc, err = vwk(OPEN + "vwk org '%s' O1 '%s' O2 '%s' O3 '%s' && vwk dec -o O1 '%s'; vwk dec -o O2 '%s'; "
                   "vwk dec -o O3 '%s'; vwk dec -o O1 -k '%s' '%s'"
                   % (priv, owrap(o1), owrap(o2, True), owrap(o3, kind="6") + "|" + base64.b64encode(os.urandom(32)).decode(),
                      enc(b"one", o1), enc(b"two", o2), enc(b"three", o3), enc(oik, o1), enc(b"own key", oik)),
                   PW + "\n")
check("vwk org opens type 4, 3 and 6 organisation keys, and dec -o reads under each, an item key too",
      out.split("\n") == ["one", "two", "three", "own key"] and rc == 0, (out, err))
other = _rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key()
out, rc, err = vwk(OPEN + "vwk org '%s' O1 '%s' OX '%s'; echo st=$?; vwk dec -o O1 '%s'; vwk dec -o OX '%s'; echo st=$?"
                   % (priv, owrap(o1), owrap(os.urandom(64), pub=other), enc(b"one", o1), enc(b"x", o1)), PW + "\n")
check("a key wrapped to somebody else's public key is refused, named, and the others still open",
      out.split("\n") == ["st=1", "one", "st=1"] and "OX does not open" in err and "OX is not open" in err, (out, err))
out, rc, err = vwk(OPEN + "vwk org '%s' O1 '%s'; echo st=$?" % (enc(b"not a key", uk), owrap(o1)), PW + "\n")
check("a private key that is not one is refused", out == "st=1", (out, err))
out, rc, err = vwk(OPEN + "vwk org '%s' O1 '%s'; vwk lock; vwk session new > /dev/null; vwk dec -o O1 '%s'; echo st=$?"
                   % (priv, owrap(o1), enc(b"one", o1)), PW + "\n")
check("locking forgets the organisations' keys with the user key", out.endswith("st=1") and "one" not in out, (out, err))

# The path the site takes: the pair vwk new made at registration, an
# organisation key wrapped to its public half (as the server's owner does on
# confirming a member), opened by vwk org; and a tampered MAC refused.
from cryptography.hazmat.primitives.serialization import load_der_public_key as _ldpub
npub = _ldpub(base64.b64decode(parts[2]))
o5 = os.urandom(64)
good = enc(b"site item", o5)
bad = good[:-6] + ("AAAA==" if not good.endswith("AAAA==") else "BBBB==")
out, rc, err = vwk("vwk hash %s -s > /dev/null; vwk open '%s'; vwk org '%s' O5 '%s' && vwk dec -o O5 '%s'; "
                   "vwk dec -o O5 '%s'; echo st=$?" % (KDF, parts[1], parts[3], owrap(o5, pub=npub), good, bad),
                   PW + "\n")
check("an organisation key wrapped to the pair vwk new made opens, and a tampered MAC under it is refused",
      out.split("\n") == ["site item", "st=1"], (out, err))

report(19)
