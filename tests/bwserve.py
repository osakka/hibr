#!/usr/bin/env python3
"""A stand-in Bitwarden / Vaultwarden server for tests/vw.py.

    python3 tests/bwserve.py [--kdf pbkdf2|argon2] [--2fa 0|1|3] [--org|--org-bad]
                             [--register new|mail|old]

Prints "port N" and serves, on 127.0.0.1, the few endpoints a client
needs to log in and sync -- /identity/accounts/prelogin,
/identity/connect/token (the password and refresh-token grants),
/api/sync and the registration, two-step as Vaultwarden 2026.6 has it or
single-step with --register old (what it accepted is at GET /registered) -- for one account, pat@example.com with the password "correct
horse battery staple". Its vault is encrypted the way Bitwarden's
clients encrypt one, with Python's cryptography package, not with hibr:
two logins (one with a TOTP secret, one behind a key of its own), a
secure note and a folder. GET /stats says how many token and sync
requests it has had, so a test can tell a sync from a cached read.

With --2fa it demands two-factor for that provider number, and every
string and status below is Vaultwarden's own rather than a plausible
one -- a stand-in written from the same memory as the client would
agree with the client and prove nothing. Read from src/api/identity.rs
and src/db/models/two_factor.rs:

  * wanted:       400, {"error":"invalid_grant",
                        "error_description":"Two factor required.",
                        "TwoFactorProviders":["0"],
                        "TwoFactorProviders2":{"0":null}}
  * a wrong code: 401, "Two-step token is invalid. Try again."
  * remembered:   the successful reply carries "TwoFactorToken",
                  capitalised, when two_factor_remember was 1
  * providers:    0 authenticator, 1 email, 2 Duo, 3 YubiKey, 4 U2f,
                  5 remember, 6 organisation Duo, 7 WebAuthn,
                  8 recovery code
  * the fields:   two_factor_token / two_factor_provider /
                  two_factor_remember, each with an uncased alias
                  without the underscores -- so the official clients'
                  twoFactorToken spelling is accepted too, and this
                  takes either rather than only the one hibr sends.
"""
import base64, hashlib, hmac, json, os, sys, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives import padding

EMAIL, PW = "pat@example.com", "correct horse battery staple"
IT = 5000
KDF = "argon2" if "--kdf" in sys.argv and sys.argv[sys.argv.index("--kdf") + 1] == "argon2" else "pbkdf2"
# "code" is the emailed code that is valid *now*: each send issues a new one
# and the one before it stops working, which is what Vaultwarden does and
# what a constant could not model. A client that mails a fresh code and then
# submits the one the person already read gets a 401 here, as it would in
# life -- and a check that read a constant passed over exactly that for as
# long as provider 1 has existed (Gitea #206).
STATS = {"token": 0, "refresh": 0, "sync": 0, "twofa": 0, "mailed": 0,
         "code": None}
# How the server registers an account (Vaultwarden's src/api/identity.rs):
# "new", what 2026.6 does without mail -- send-verification-email answers the
# token itself, as plain text unless JSON is asked for, and register/finish
# takes it; "mail", the same with mail on -- a 204, the token sent by mail
# (GET /mailbox here); "old", only the single-step /identity/accounts/register
# of releases before it.
REGMODE = sys.argv[sys.argv.index("--register") + 1] if "--register" in sys.argv else "new"
VERIFY = {}
TFA = (int(sys.argv[sys.argv.index("--2fa") + 1]) if "--2fa" in sys.argv else None)
CODE = "123456"            # what provider 0, 1 and 3 accept
RECOVERY = "0123456789abcdef0123456789abcdef"
REMEMBER = "remember-pat"  # what a client that asked to be remembered gets


def formget(f, *names):
    """A form field under any of the names the server accepts for it."""
    for n in names:
        for k in f:
            if k.lower() == n:
                return f[k][0]
    return ""


def stretch(k):
    return (hmac.new(k, b"enc\x01", hashlib.sha256).digest() +
            hmac.new(k, b"mac\x01", hashlib.sha256).digest())


def enc(data, key):
    if isinstance(data, str):
        data = data.encode()
    iv = os.urandom(16)
    p = padding.PKCS7(128).padder()
    e = Cipher(algorithms.AES(key[:32]), modes.CBC(iv)).encryptor()
    ct = e.update(p.update(data) + p.finalize()) + e.finalize()
    mac = hmac.new(key[32:], iv + ct, hashlib.sha256).digest()
    b = lambda x: base64.b64encode(x).decode()
    return "2.%s|%s|%s" % (b(iv), b(ct), b(mac))


def master():
    if KDF == "argon2":
        import ctypes, ctypes.util
        a2 = ctypes.CDLL(ctypes.util.find_library("argon2"))
        a2.argon2id_hash_raw.argtypes = [ctypes.c_uint32] * 3 + [ctypes.c_char_p, ctypes.c_size_t,
                                                                 ctypes.c_char_p, ctypes.c_size_t,
                                                                 ctypes.c_void_p, ctypes.c_size_t]
        raw = ctypes.create_string_buffer(32)
        a2.argon2id_hash_raw(3, 64 * 1024, 4, PW.encode(), len(PW), hashlib.sha256(EMAIL.encode()).digest(),
                             32, raw, 32)
        return raw.raw
    return hashlib.pbkdf2_hmac("sha256", PW.encode(), EMAIL.encode(), IT, 32)


MK = master()
HASH = base64.b64encode(hashlib.pbkdf2_hmac("sha256", MK, PW.encode(), 1, 32)).decode()
UK = os.urandom(64)
PROTECTED = enc(UK, stretch(MK))
IK = os.urandom(64)
FOLDER = "f0000000-0000-0000-0000-000000000001"
CIPHERS = [
    {"id": "c0000000-0000-0000-0000-000000000001", "type": 1, "folderId": FOLDER, "key": None,
     "name": enc("Example Mail", UK), "notes": None,
     "login": {"username": enc("pat", UK), "password": enc("s3crét-mail", UK),
               "totp": enc("JBSWY3DPEHPK3PXP", UK), "uris": [{"uri": enc("https://mail.example.com", UK)}]},
     "revisionDate": "2026-10-01T00:00:00Z"},
    {"id": "c0000000-0000-0000-0000-000000000002", "type": 1, "folderId": None, "key": enc(IK, UK),
     "name": enc("Bank", IK), "notes": enc("the one with the card", IK),
     "login": {"username": enc("pat.doe", IK), "password": enc("b4nk-p4ss", IK), "totp": None,
               "uris": [{"uri": enc("https://bank.example.com", IK), "match": 1}]},
     "revisionDate": "2026-10-02T00:00:00Z"},
    {"id": "c0000000-0000-0000-0000-000000000003", "type": 2, "folderId": FOLDER, "key": None,
     "name": enc("Wifi", UK), "notes": enc("network: home\npassword: h0me-w1fi", UK), "login": None,
     "secureNote": {"type": 0}, "revisionDate": "2026-10-03T00:00:00Z"},
]
# With --org, Pat is a member of two organisations and invited to a third,
# the way Vaultwarden's sync shows it (src/db/models/organization.rs
# to_json for a membership; src/db/models/user.rs for the profile): the
# account's RSA private key, PKCS#8 under the user key, in profile.privateKey;
# each confirmed organisation's 64-byte key wrapped with the account's public
# key in its "key" -- EncString type 4 (RSA-OAEP, SHA-1), as Bitwarden's
# clients make it, and type 3 (OAEP with SHA-256) for the second -- and an
# invited one with "key" null. Only the collections Pat may read and their
# items are sent, as the server filters them. With --org-bad a fourth
# organisation's key is wrapped to somebody else's public key.
ORGS, COLLS, ORGCIPHERS, PRIVATE = [], [], [], None
if "--org" in sys.argv or "--org-bad" in sys.argv:
    from cryptography.hazmat.primitives.asymmetric import rsa, padding as apad
    from cryptography.hazmat.primitives import hashes, serialization

    def wrap(pub, data, sha256=False):
        h = hashes.SHA256() if sha256 else hashes.SHA1()
        ct = pub.encrypt(data, apad.OAEP(mgf=apad.MGF1(algorithm=h), algorithm=h, label=None))
        return ("3." if sha256 else "4.") + base64.b64encode(ct).decode()

    RSAK = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    PRIVATE = enc(RSAK.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                     serialization.NoEncryption()), UK)
    OK1, OK2 = os.urandom(64), os.urandom(64)
    O1, O2, O3 = ("a0000000-0000-0000-0000-00000000000%d" % n for n in (1, 2, 3))
    ORGS = [{"id": O1, "name": "ITD Labs", "key": wrap(RSAK.public_key(), OK1), "status": 2, "type": 2,
             "enabled": True, "object": "profileOrganization"},
            {"id": O2, "name": "Family", "key": wrap(RSAK.public_key(), OK2, True), "status": 2, "type": 2,
             "enabled": True, "object": "profileOrganization"},
            {"id": O3, "name": "Pending", "key": None, "status": 1, "type": 2,
             "enabled": True, "object": "profileOrganization"}]
    OK4 = os.urandom(64)
    if "--org-bad" in sys.argv:
        other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        ORGS.append({"id": "a0000000-0000-0000-0000-000000000004", "name": "Elsewhere",
                     "key": wrap(other.public_key(), OK4), "status": 2, "type": 2,
                     "enabled": True, "object": "profileOrganization"})
    C1, C2 = "b0000000-0000-0000-0000-000000000001", "b0000000-0000-0000-0000-000000000002"
    COLLS = [{"id": C1, "organizationId": O1, "name": enc("release", OK1), "object": "collectionDetails"},
             {"id": C2, "organizationId": O2, "name": enc("household", OK2), "object": "collectionDetails"}]
    IK2 = os.urandom(64)
    ARMOUR = "-----BEGIN PGP PRIVATE KEY BLOCK-----\n\nlQdGBGb0throwaway\n=AbCd\n-----END PGP PRIVATE KEY BLOCK-----"
    ORGCIPHERS = [
        {"id": "d0000000-0000-0000-0000-000000000001", "type": 2, "organizationId": O1, "collectionIds": [C1],
         "folderId": None, "key": enc(IK2, OK1), "name": enc("Release signing key", IK2),
         "notes": enc(ARMOUR, IK2), "login": None, "secureNote": {"type": 0},
         "fields": [{"name": enc("fingerprint", IK2), "value": enc("A1E3 THROWAWAY", IK2), "type": 0},
                    {"name": enc("passphrase", IK2), "value": enc("not-a-real-one", IK2), "type": 1}],
         "revisionDate": "2026-12-08T00:00:00Z"},
        {"id": "d0000000-0000-0000-0000-000000000002", "type": 1, "organizationId": O1, "collectionIds": [C1],
         "folderId": None, "key": None, "name": enc("Forge agents", OK1), "notes": None,
         "login": {"username": enc("agents", OK1), "password": enc("f0rge-pw", OK1), "totp": None,
                   "uris": [{"uri": enc("https://git.example.com", OK1)}]},
         "revisionDate": "2026-12-08T00:00:00Z"},
        {"id": "d0000000-0000-0000-0000-000000000003", "type": 1, "organizationId": O2, "collectionIds": [C2],
         "folderId": None, "key": None, "name": enc("Home router", OK2), "notes": None,
         "login": {"username": enc("admin", OK2), "password": enc("r0uter", OK2), "totp": None, "uris": []},
         "revisionDate": "2026-12-08T00:00:00Z"}]
    if "--org-bad" in sys.argv:
        O4, C4 = "a0000000-0000-0000-0000-000000000004", "b0000000-0000-0000-0000-000000000004"
        COLLS.append({"id": C4, "organizationId": O4, "name": enc("theirs", OK4), "object": "collectionDetails"})
        ORGCIPHERS.append(
            {"id": "d0000000-0000-0000-0000-000000000004", "type": 1, "organizationId": O4, "collectionIds": [C4],
             "folderId": None, "key": None, "name": enc("Their login", OK4), "notes": enc("theirs", OK4),
             "login": {"username": enc("them", OK4), "password": enc("th31rs", OK4), "totp": None,
                       "uris": [{"uri": enc("https://mail.example.com", OK4)}]},
             "revisionDate": "2026-12-08T00:00:00Z"})
TOKENS = {}
# What /identity/accounts/register accepted, by email, as it was sent; GET /registered.
REGS = {}


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def reply(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n).decode() if n else ""

    def do_GET(self):
        if self.path == "/stats":
            return self.reply(200, STATS)
        if self.path == "/registered":
            return self.reply(200, REGS)
        if self.path.startswith("/api/sync"):
            auth = self.headers.get("Authorization", "")
            if not auth.startswith("Bearer ") or auth[7:] not in TOKENS:
                return self.reply(401, {"message": "Unauthorized"})
            STATS["sync"] += 1
            return self.reply(200, {
                "object": "sync",
                "profile": {"email": EMAIL, "name": "Pat Doe", "key": PROTECTED, "privateKey": PRIVATE,
                            "organizations": ORGS},
                "folders": [{"id": FOLDER, "name": enc("Personal", UK)}],
                "collections": COLLS, "ciphers": CIPHERS + ORGCIPHERS})
        self.reply(404, {"message": "not found"})

    def do_POST(self):
        b = self.body()
        if self.path == "/identity/accounts/prelogin":
            if KDF == "argon2":
                return self.reply(200, {"kdf": 1, "kdfIterations": 3, "kdfMemory": 64, "kdfParallelism": 4})
            return self.reply(200, {"kdf": 0, "kdfIterations": IT, "kdfMemory": None, "kdfParallelism": None})
        if self.path == "/identity/accounts/register/send-verification-email" and REGMODE != "old":
            try:
                d = json.loads(b)
            except ValueError:
                return self.reply(422, {"message": "unprocessable"})
            em = d.get("email") or ""
            if not em or em.lower() == EMAIL or em.lower() in REGS:
                why = "Registration not allowed or user already exists"
                return self.reply(400, {"message": why, "object": "error", "ErrorModel": {"Message": why}})
            tok = "eyJ0eXAiOiJKV1QifQ." + base64.urlsafe_b64encode(os.urandom(18)).decode().rstrip("=") + ".sig"
            VERIFY[em] = tok
            if REGMODE == "mail":
                STATS["regmail"] = "https://vault.example.com/#/finish-signup?token=%s&email=%s" % (
                    tok, urllib.parse.quote(em))
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if "application/json" in (self.headers.get("Accept") or ""):
                return self.reply(200, tok)
            out = tok.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)
            return
        if (self.path == "/identity/accounts/register" and REGMODE == "old") or \
           (self.path == "/identity/accounts/register/finish" and REGMODE != "old"):
            # Vaultwarden's identity_register (src/api/core/accounts.rs
            # RegisterData): the account is refused when the email is taken,
            # and when what a client must send is missing or malformed --
            # an empty hash, a key that is not an EncString, a public key
            # that is not base64, PBKDF2 under 100000 iterations. A reply of
            # 200 to anything would pass a client that sent none of it.
            try:
                d = json.loads(b)
            except ValueError:
                d = {}
            em = (d.get("email") or "").lower()
            keys = d.get("keys") or {}
            why = None
            try:
                base64.b64decode(keys.get("publicKey") or "", validate=True)
                pubok = bool(keys.get("publicKey"))
            except ValueError:
                pubok = False
            if not em or "@" not in em:
                why = "Invalid email address"
            elif not d.get("masterPasswordHash"):
                why = "masterPasswordHash cannot be blank"
            elif not str(d.get("key") or "").startswith("2."):
                why = "key is not an encrypted string"
            elif not pubok or not str(keys.get("encryptedPrivateKey") or "").startswith("2."):
                why = "keys are malformed"
            elif d.get("kdf") != 0 or not isinstance(d.get("kdfIterations"), int) or d["kdfIterations"] < 100000:
                why = "KDF iterations must be at least 100000"
            elif em == EMAIL or em in REGS:
                why = "Registration not allowed or user already exists"
            elif self.path.endswith("/finish") and (not d.get("emailVerificationToken")
                                                    or VERIFY.get(d.get("email") or "") != d["emailVerificationToken"]):
                why = "Registration is missing required parameters" if not d.get("emailVerificationToken") \
                    else "Email verification token does not match email"
            if why:
                return self.reply(400, {"message": why, "object": "error", "ErrorModel": {"Message": why}})
            REGS[em] = d
            VERIFY.pop(d.get("email") or "", None)
            return self.reply(200, {"object": "register"})
        if self.path == "/api/two-factor/send-email-login":
            # Vaultwarden mails the code only when it is asked to; the 400
            # does not send it. Unauthenticated, and it wants the master
            # password hash the client already has -- and it *checks* it,
            # answering the same "Username or password is incorrect" as a
            # bad login. Replying 200 to anything is what let a client send
            # a mangled hash here for releases without a check noticing
            # (Gitea #185): the comment above knew what this endpoint wants
            # and the code did not ask for it.
            try:
                d = json.loads(b)
            except ValueError:
                d = {}
            if (d.get("email", "").lower() != EMAIL
                    or d.get("masterPasswordHash") != HASH):
                return self.reply(400, {
                    "message": "Username or password is incorrect. Try again.",
                    "object": "error"})
            STATS["mailed"] += 1
            STATS["code"] = "%06d" % (100000 + STATS["mailed"])
            return self.reply(200, {})
        if self.path == "/identity/connect/token":
            f = urllib.parse.parse_qs(b)
            g = f.get("grant_type", [""])[0]
            if g == "password" and f.get("username", [""])[0].lower() == EMAIL and f.get("password", [""])[0] == HASH:
                STATS["token"] += 1
            elif g == "refresh_token" and f.get("refresh_token", [""])[0] == "refresh-pat":
                STATS["refresh"] += 1
            else:
                # A wrong password: no TwoFactorProviders, which is how a
                # client tells this from "two factor wanted" -- the status
                # is 400 either way.
                return self.reply(400, {"error": "invalid_grant",
                                        "ErrorModel": {"Message": "Username or password is incorrect. Try again"}})
            if TFA is not None and g == "password":
                prov = formget(f, "two_factor_provider", "twofactorprovider")
                tok = formget(f, "two_factor_token", "twofactortoken")
                rem = formget(f, "two_factor_remember", "twofactorremember")
                ok = False
                if prov == "5":
                    ok = tok == REMEMBER
                elif prov == "8":
                    ok = tok == RECOVERY
                elif tok and prov == str(TFA):
                    # An emailed code is the last one mailed, and nothing
                    # before it; everything else keeps the fixed one.
                    ok = tok == (STATS["code"] if TFA == 1 else CODE)
                if not ok:
                    if not tok:
                        STATS["twofa"] += 1
                        return self.reply(400, {
                            "error": "invalid_grant",
                            "error_description": "Two factor required.",
                            "TwoFactorProviders": [str(TFA)],
                            "TwoFactorProviders2": {str(TFA): None}})
                    if prov == "5":
                        # A remember token the server no longer honours is
                        # not a wrong code: it asks again, which is what
                        # makes a client fall back rather than lock out.
                        STATS["twofa"] += 1
                        return self.reply(400, {
                            "error": "invalid_grant",
                            "error_description": "Two factor required.",
                            "TwoFactorProviders": [str(TFA)],
                            "TwoFactorProviders2": {str(TFA): None}})
                    return self.reply(401, {
                        "error": "invalid_grant",
                        "error_description": "Two-step token is invalid. Try again.",
                        "ErrorModel": {"Message": "Two-step token is invalid. Try again."}})
            t = "access-%d" % (STATS["token"] + STATS["refresh"])
            TOKENS[t] = 1
            r = {"access_token": t, "expires_in": 3600, "token_type": "Bearer", "refresh_token": "refresh-pat"}
            if g == "password":
                r.update({"Key": PROTECTED, "Kdf": 1 if KDF == "argon2" else 0, "KdfIterations": 3 if KDF == "argon2" else IT})
                if TFA is not None and formget(f, "two_factor_remember", "twofactorremember") == "1":
                    r["TwoFactorToken"] = REMEMBER
            return self.reply(200, r)
        self.reply(404, {"message": "not found"})


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
print("port %d" % srv.server_address[1], flush=True)
srv.serve_forever()
