# vw — Bitwarden and Vaultwarden, from the shell

A client for a Bitwarden-compatible server -- Vaultwarden, self-hosted,
first -- in two halves (Gitea #71, ADR 0036): the `vw` module keeps the
vault's keys and does its crypto, and `vw`, a hibr script
(`programs/vw.hibr`, installed as the `vw` command), logs in, syncs and
reads the vault, with the requests going through `dav request`, which
since 0.99.363 is the fetch module's HTTP client underneath.

```text
vw server URL [-k]          the server: https://vault.example.com (-k: its
                            certificate is not checked)
vw register EMAIL [--token FILE]
                            make an account on the server; the master password
                            is one line of standard input (asked for twice at
                            a terminal), never an argument
vw login EMAIL [--recovery] log in, sync, and unlock
vw unlock [--pin]           unlock -- offline, from the vault kept here
vw lock                     forget the key
vw sync                     fetch the vault again
vw list [--org ORG] [--collection C] [TEXT]
                            id, name and user of every item -- your own and
                            your organisations' -- or those with TEXT
vw orgs                     the organisations you belong to: id and name
vw collections [ORG]        the collections you may read: id, organisation, name
vw get password|username|login|totp|notes|uri|item NAME-OR-ID
vw get field FIELD NAME-OR-ID   a custom field's value
vw match HOST               the logins for a site: name, id and user, the same
                            host first
vw pin set [--keep]|clear   a PIN to unlock with; --keep survives a restart
vw timeout MINUTES          lock after this long unused (0: never; 15 by default)
vw status
```

`vw unlock` and `vw login` print `export VW_SESSION=...`, the way
Bitwarden's own CLI hands out `BW_SESSION`: `eval "$(vw unlock)"` keeps
the shell unlocked. A command that finds the vault locked exits 3, a
usage error 2, anything else that fails 1.

`vw match` follows each address's own match rule, as Bitwarden does: base
domain unless the item says otherwise (`mail.example.com` matches a page on
`www.example.com`), host, starts with and exact (all three compare the host
here, since that is all a caller gives), a regular expression, or never.
The base domain is the last two labels, or three under a two-part suffix
such as `co.uk`, from a short list rather than the whole Public Suffix
List. An empty host matches `file:` addresses. It exits 1 when nothing
matches and 2 when there is no account or vault yet; a locked vault is 3,
as everywhere.

## Online and offline

The vault is kept here as the server sends it -- encrypted -- in
`~/.local/share/hibr/vw/vault.json`, so `vw unlock`, `list` and `get`
need no network. `vw sync` fetches it again with the stored login (the
refresh token, itself encrypted under the vault's key); `vw login` is
needed only once, or when the server has forgotten the login. The account
-- server, email, the KDF and its settings, the encrypted account key --
is `~/.config/hibr/vw/account.json`. Both are 0600, in 0700 folders.

## What is kept, and where

Nothing decrypted is written to disk. The key opened by the master
password lives in the module's memory for one command; between commands
it is kept only wrapped, under a random session key, in
`$XDG_RUNTIME_DIR/hibr-vw-UID/session`, with the time it stops being
accepted. The session key itself is the `VW_SESSION` the shell holds, so
the file alone opens nothing, and `vw lock` removes it. Every use moves
the expiry on by the timeout.

A PIN wraps the same key under a key derived from the PIN with the
account's own KDF. Without `--keep` the wrapped copy is forgotten on
`vw lock`, as Bitwarden's "lock with master password on restart" does;
with it, the PIN alone unlocks until it is cleared.

## The module

`vwk` is the one builtin, and it never prints a key:

| command | does |
|---|---|
| `vwk hash -e EMAIL -k pbkdf2\|argon2 -i N [-m MiB -p P] [-s]` | read the master password (from the terminal, or one line of standard input with `-s`), derive the master key and keep it; the result is the master password hash the server is sent |
| `vwk new -e EMAIL -k pbkdf2\|argon2 -i N [-m MiB -p P] [-s]` | a new account's keys, for `vw register`: read the master password (twice on a terminal, once with `-s`), make the user key and wrap it under the master key, make an RSA-2048 pair, wrap its private half (PKCS#8) under the user key. Prints `HASH TAB WRAPPED-USER-KEY TAB PUBLIC-KEY TAB WRAPPED-PRIVATE-KEY` -- the four things a registration sends, none of them a key in the clear -- and keeps nothing. The RSA pair needs OpenSSL 3 (`EVP_PKEY_Q_keygen`) |
| `vwk open ENCKEY` | open the account's key with the master key just derived, and forget the master key |
| `vwk org PRIVATEKEY ORGID ORGKEY [ORGID ORGKEY ...]` | open organisations' keys: the account's private key (PKCS#8, an EncString under the vault's key) opens each organisation's 64-byte key, an RSA EncString -- type 4 or 6 (OAEP with SHA-1), 3 or 5 (OAEP with SHA-256), the trailing MAC of 5 and 6 ignored as every client does. Kept in memory by id until `vwk lock`, never printed. One that does not open is named and the rest are kept; the status is then 1. Bound through symbols OpenSSL 1.1 and 3 both export (`d2i_AutoPrivateKey`, `EVP_PKEY_decrypt` and `EVP_PKEY_CTX_ctrl_str` for the padding) |
| `vwk dec [-o ORGID] [-k ITEMKEY] TEXT`, `vwk enc [-o ORGID] [-k ITEMKEY] TEXT` | decrypt or encrypt one EncString, with the vault's key, an organisation's (`-o`), or an item's own, which is wrapped under whichever of those two it belongs to |
| `vwk mdec TEXT`, `vwk menc TEXT` | the same under the key the **master password** makes, which exists only between `vwk hash` and `vwk open` -- for the one thing that has to be read before the vault's own key has arrived from the server: a remembered two-factor device |
| `vwk session new`, `vwk session open KEY WRAPPED` | wrap the open key under a new random key (`KEY TAB WRAPPED`), or open it again |
| `vwk pin wrap\|open ... [WRAPPED]` | the same, under a key derived from a PIN |
| `vwk totp SECRET [TIME]` | the code now, or at TIME: a base32 secret or an `otpauth://` address with its `digits` (6 to 8) and `period`; SHA-1 only, which is what authenticator apps use -- SHA-256 and SHA-512 are refused, saying so |
| `vwk form TEXT` | TEXT percent-encoded byte by byte for a form body |
| `vwk lock`, `vwk state`, `vwk idle SECONDS` | forget every key; `locked` or `unlocked`; lock by itself after this long unused |

The crypto is Bitwarden's: the master key by PBKDF2-SHA256 or Argon2id
over the lowercased email, stretched by HKDF-Expand into an encryption
key and a MAC key, and EncStrings of type 2 -- AES-256-CBC with an
HMAC-SHA256 checked before anything is decrypted. libcrypto is opened on
first use, never linked (on macOS Homebrew's `openssl@3` first, then
`libcrypto.so.3`, `libcrypto.so.1.1` and `libcrypto.so`), and libargon2 only for an Argon2id account. Keys are wiped from
memory when they are done with, and on `vwk lock` and when the module is
unloaded.

`tests/vw_crypto.py` builds an account with Python's cryptography package
-- independently of the module -- and checks every command against it,
TOTP against RFC 6238's vectors. `tests/vw.py` drives the `vw` command
against `tests/bwserve.py`, a stand-in server.

## On the desktop

The **Vault** application and **Control Panel > Vault** are built on
this command, not on the module: `programs/desktop/wm/vault.hibr` runs `vw`
as a child, so the keys stay where they are. The desktop is unlocked once
for all of it -- the session key is exported, so a Terminal window opened
afterwards can use `vw` too -- and what is copied from the vault leaves the
clipboard after a while and never reaches the clipboard history. See the
desktop's own README under Passwords.

An application can fill a sign-in from it (the Browser does): `m :=
dt_vwmatch HOST` gives `vw match`'s lines with status 0, 1 for none and 2
for a vault that is locked or absent -- it runs `vw`, so call it from a job
(`dt_jobvars`), never from a frame; `dt_vwpick HOST callback` lets the
person choose among several, unlocking first through the Vault's own
dialog when it must, and calls `callback ID` with the one chosen (directly,
when there is only one); and `dt_vwget username|password ID` reads the
value into `DT_VWOUT`, through a pipe and never a file -- `login` gives
the username and then the password, a line each, for one `vw` where a fill
needs both.

A window of the desktop's own with a sign-in form fills the same way
(Gitea #474): its app answers `<app>_signin ID` with the host the form is
for, and takes the chosen login in `<app>_signfill ID USER PASS`. The
desktop does the rest -- Fill Sign-In (alt-l, and a row on the Edit menu of
such a window), and `dt_signmark ID ROW COL`, a key mark the form draws
beside its password field, which a click on fills it. The Server dialog and
Mail's account dialog are the two so far.

## Two-step login

An account with two-factor on answers the password grant with a **400**
naming its providers, and `vw login` reads that rather than dying on it: it
picks one it can answer with a typed code -- the authenticator (0), an
emailed code (1), or a YubiKey OTP (3) -- asks for the code, and posts the
same grant again with `twoFactorToken`, `twoFactorProvider` and
`twoFactorRemember` beside it. `--recovery` sends a recovery code (8),
which no server ever lists but every server takes. **Duo (2 and 6), U2f (4)
and WebAuthn (7) each need a browser, and are named and refused rather than
half-tried.**

The code comes from the second line of standard input when the caller said
the password would come that way (`VW_STDIN=1`), and from the terminal
otherwise -- the desktop runs `vw` as a child with no terminal to ask on,
which is why there is a second line at all. Echo is left on: a code is not a
secret worth hiding, and a YubiKey types forty-four characters a person
needs to see go in.

A server told to remember the device hands back a `TwoFactorToken`, kept
with `vwk menc` beside the refresh token in the account file, so the next
login sends it as provider 5 and asks nothing. Three things follow, each one
a way of locking somebody out that this avoids:

- it is kept under the **master password's** key rather than the vault's,
  because the vault's key arrives in the very reply the token is trying to
  obtain -- and in the clear it would hand the second factor to anyone who
  can read the file;
- a token the server has stopped honouring (it drops them on a password
  change) comes back as the providers again, not as a wrong code, so the
  client asks and forgets what it had;
- a **wrong password** carries no provider list, which is how it is told
  from a dead token -- otherwise a mistyped password throws away a good
  remembered device.

`vw login` leaves with status **4** when a code is wanted and none was
given, which is what the desktop's own login box grows a Code field on: a
number rather than a sentence to match.

## Registering

`vw register EMAIL` registers in two steps, as Vaultwarden has since its
2025 releases (`src/api/identity.rs`; the single-step
`/identity/accounts/register` is gone from them, a 404):

1. `POST /identity/accounts/register/send-verification-email` with the
   address. A server that sends no mail answers with the verification
   token itself, and `vw` goes straight on. A server with mail on answers
   204 and mails a link: `vw` says so and stops, and `vw register EMAIL
   --token FILE` finishes it, FILE holding the link or the token alone.
2. `POST /identity/accounts/register/finish` with the token and the
   account's keys.

A server that answers 404 to the first step is older than this, and is
sent the single `/identity/accounts/register` instead. Either refuses when
sign-ups are off, saying so. The master key is PBKDF2-SHA256 at 600,000
iterations, Vaultwarden's own default, and `vw login` reads the account's
KDF back from the server as it always does. It does not log in: run `vw
login EMAIL` after. The password is read by the module, from standard input
or the terminal, and the request carries only what `vwk new` printed.

## Organisations

An item an organisation owns carries its `organizationId`, and is encrypted
under that organisation's key -- or behind a key of its own wrapped by it --
rather than under yours. Each organisation's key reaches you in the sync,
in `profile.organizations[].key`, wrapped with your RSA public key; the
private key that opens it is `profile.privateKey`, under your vault's key.
`vw` opens them all once a command (`vwk org`), so `list`, `get` and `match`
read an organisation's items as they read your own. The server sends only
the collections you may read and their items, so `vw` keeps no access rules
of its own. An organisation you are invited to and not yet confirmed in has
no key, and is listed by `vw orgs` with nothing to read. One whose key does
not open is named once, on standard error, and its items are left out.

## What it does not do yet

- Change anything in the vault: it reads.
- Change anything in an organisation, or administer one: members,
  collections, access (#703, #706).
- Log in with an API key (#705); attachments (#704); Sends, Steam's TOTP,
  or SSO.
- Two-step login through Duo, U2f or WebAuthn, each of which needs a
  browser; the three typed kinds and a recovery code are done.

