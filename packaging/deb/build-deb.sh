#!/bin/sh
# Build hibr's Debian package from this tree, for the machine it runs on.
#
#   packaging/deb/build-deb.sh [outdir]      default: build/deb
#
# It installs the tree into a staging directory with PREFIX=/usr -- the same
# `make install` everyone else uses, so the package holds exactly what a
# source install would -- writes the control file, and packs it with
# dpkg-deb. Nothing here needs root: fakeroot gives the files root as owner.
#
# **The package carries no applications** since 0.99.194 (Gitea #220): the
# shell, the modules, the window manager, the desktop's own system apps,
# the Control Panel panes, the Control Strip modules and the savers, and
# nothing you open -- not Terminal and not Files. They come from the
# catalogue, which is the one route: `catalogue install apps/` takes the
# lot.
# A second package was built first and the owner refused it -- two places
# a thing can come from is two versions of it to keep in step, and the
# catalogue is the one that can be updated without a release.
#
# The package depends on libc, at least the newest symbol version the
# binary and its modules actually use (read from them, not guessed), and
# suggests libssl and libpng, which hibr loads only when TLS or an image is
# first wanted.

set -eu

SRC=$(cd "$(dirname "$0")/../.." && pwd)
OUT=${1:-$SRC/build/deb}
cd "$SRC"

VER=$(sed -n 's/^#define HIBR_VER "\(.*\)"/\1/p' include/hibr.h)
REV=${DEB_REVISION:-1}
ARCH=$(dpkg --print-architecture)
PKG=hibr_${VER}-${REV}_${ARCH}
STAGE=$OUT/$PKG

[ -n "$VER" ] || { echo "build-deb: no HIBR_VER in include/hibr.h" >&2; exit 1; }
echo "== building hibr $VER for $ARCH"
trap 'make -s > /dev/null' EXIT
rm -rf "$STAGE"
mkdir -p "$STAGE/DEBIAN"
make -s PREFIX=/usr > /dev/null
make -s PREFIX=/usr DESTDIR="$STAGE" install > /dev/null

glibc=$(for f in "$STAGE/usr/bin/hibr" "$STAGE"/usr/lib/hibr/*.so; do
	objdump -T "$f"
done | grep -o 'GLIBC_[0-9.]*' | sed 's/GLIBC_//' | sort -uV | tail -1)
size=$(du -sk "$STAGE/usr" | cut -f1)

install -d "$STAGE/etc/pam.d"
cat > "$STAGE/etc/pam.d/hibr" <<'PAM'
#%PAM-1.0
# hibr's screen lock (the auth module): checks the password of whoever is
# already logged in, with the system's own rules. It opens no session.
@include common-auth
@include common-account
PAM
chmod 644 "$STAGE/etc/pam.d/hibr"
cat > "$STAGE/etc/pam.d/hibr-login" <<'PAM'
#%PAM-1.0
# hibr's login screen (/usr/share/hibr/desktop/login/login.hibr, run by
# hibr-login@.service): the same rules as a console login.
auth       optional   pam_faildelay.so  delay=3000000
auth       requisite  pam_nologin.so
@include common-auth
@include common-account
session    required   pam_loginuid.so
session    optional   pam_keyinit.so force revoke
session    required   pam_env.so readenv=1
session    required   pam_env.so readenv=1 envfile=/etc/default/locale
session    required   pam_limits.so
@include common-session
@include common-password
PAM
chmod 644 "$STAGE/etc/pam.d/hibr-login"
printf '/etc/pam.d/hibr\n/etc/pam.d/hibr-login\n' > "$STAGE/DEBIAN/conffiles"
install -d "$STAGE/usr/lib/systemd/system"
cat > "$STAGE/usr/lib/systemd/system/hibr-login@.service" <<'UNIT'
# hibr's login screen on a text terminal, in place of getty. Shipped off:
#   systemctl enable --now hibr-login@tty2
# takes tty2 (and stops getty there); `systemctl disable --now
# hibr-login@tty2` gives it back. Keep one getty, so a broken login can
# never take every console away. The screen ends after each session and
# Restart= brings a fresh one; KillMode=process leaves a session's own
# processes alone where no logind has moved them out of this unit.
[Unit]
Description=hibr login on %I
Documentation=file:///usr/share/hibr/desktop/README.md
After=systemd-user-sessions.service plymouth-quit-wait.service getty-pre.target
After=rc-local.service
Before=getty.target
IgnoreOnIsolate=yes
Conflicts=getty@%i.service rescue.service
Before=rescue.service
ConditionPathExists=/dev/tty0

[Service]
ExecStart=/usr/bin/hibr /usr/share/hibr/desktop/login/login.hibr
Type=idle
Restart=always
RestartSec=1
UtmpIdentifier=%I
StandardInput=tty
StandardOutput=tty
StandardError=journal
TTYPath=/dev/%I
TTYReset=yes
TTYVHangup=yes
TTYVTDisallocate=yes
IgnoreSIGPIPE=no
SendSIGHUP=yes
KillMode=process
Environment=TERM=linux
UnsetEnvironment=LANG LANGUAGE LC_CTYPE LC_NUMERIC LC_TIME LC_COLLATE LC_MONETARY LC_MESSAGES LC_PAPER LC_NAME LC_ADDRESS LC_TELEPHONE LC_MEASUREMENT LC_IDENTIFICATION

[Install]
WantedBy=getty.target
UNIT
chmod 644 "$STAGE/usr/lib/systemd/system/hibr-login@.service"

install -d "$STAGE/usr/share/doc/hibr"
install -m 644 LICENSE "$STAGE/usr/share/doc/hibr/copyright"
install -m 644 COPYING "$STAGE/usr/share/doc/hibr/COPYING"
install -m 644 TRADEMARKS "$STAGE/usr/share/doc/hibr/TRADEMARKS"
gzip -9n < CHANGELOG.md > "$STAGE/usr/share/doc/hibr/changelog.gz"
gzip -9nf "$STAGE"/usr/share/man/man1/*.1

# Breaks: packages that ship a module, at the last version built for an
# older module ABI -- 16, before 0.99.430 -- which this shell refuses to
# load. apt then upgrades them with hibr or holds hibr back, rather than
# leaving a module installed that cannot load. Raise a version here, or
# add a package, whenever HIBR_ABI moves. And blit before 0.3.74, which
# speaks frame channel version 4 where this hibr speaks only 5 (one
# grammar, a picture's id always the third word): the two ship together,
# and blit's own package Breaks hibr (<< 0.99.482) the other way.
cat > "$STAGE/DEBIAN/control" <<EOF
Package: hibr
Version: $VER-$REV
Architecture: $ARCH
Maintainer: osakka <osakka@gmail.com>
Installed-Size: $size
Depends: libc6 (>= $glibc)
Recommends: libpng16-16t64 | libpng16-16, libturbojpeg0, pkexec, libdbus-1-3, hibr-vault
Suggests: libssl3 | libssl1.1, libargon2-1, libavformat62 | libavformat61 | libavformat60 | libavformat59, xvfb, libpoppler-glib8, libldap2 | libldap-2.5-0, libpq5, blit-compositor (>= 0.3.74)
Conflicts: pleaser
Breaks: hibr-retro (<< 0.1.8), hibr-browser (<< 0.5.29), longwire (<< 0.5.40), blit (<< 0.3.74)
Section: shells
Priority: optional
Homepage: https://github.com/osakka/hibr
Description: small, fast shell that runs the bash you already write
 hibr runs a large subset of bash -- variables, quoting, functions,
 pipelines, redirections, arrays, traps, job control -- in a small, fast
 binary, and adds nested maps, JSON that keeps its types, regex capture,
 typed function signatures, results returned without a fork, declared
 command-line arguments, native TCP, TLS and Unix sockets, and modules
 loaded on demand. It includes a lint (--explain), a dry run (--plan), an
 agent mode, and a text-mode desktop with its own apps.
 .
 The desktop here is everything that manages or reports on it and
 nothing that opens anything of yours: the applications come from the
 catalogue, and \`catalogue install apps/\` fetches all of them at once.
EOF

cat > "$STAGE/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = configure ] && command -v add-shell > /dev/null; then
	add-shell /usr/bin/hibr
fi
# The key apt checks this repository with, as its install lines saved it:
# brought up to the one shipped here, so a new signing key arrives with an
# ordinary upgrade, signed with the one before it. Written only where the
# file is there already, and never taken away: other packages of the same
# repository need it when hibr has gone. A package of its own to hold it
# would be a new dependency, which `apt-get upgrade` holds back.
k=/usr/share/keyrings/hibr.gpg
if [ "$1" = configure ] && [ -f "$k" ] && ! cmp -s /usr/share/hibr/keyring.gpg "$k"; then
	install -m 644 /usr/share/hibr/keyring.gpg "$k.new" && mv "$k.new" "$k"
fi
# An **upgrade** does not pull in a Recommends that is new -- apt only
# installs recommended packages on a fresh install -- so somebody who had
# the applications before 0.99.194 and upgrades gets the desktop without
# them and nothing anywhere saying why. This says why, once, and names
# the one command that puts them back. It is a notice rather than a
# Depends on purpose: a bare desktop is the point of the split, and a
# Depends would make it impossible.
# And the command that does it is called `catalogue` since 0.99.195,
# where 0.99.194 called it `apps` -- 194's own postinst printed
# `apps install apps/`, so anybody upgrading from it has that sentence
# on their screen or in their scrollback and would find no such command.
# Naming both, once, is the whole of what that costs.
if [ "$1" = configure ] && [ ! -d /usr/share/hibr/desktop/apps ]; then
	echo "hibr: the desktop's applications come from the catalogue now."
	echo "hibr:   catalogue install apps/"
	echo "hibr: fetches every one of them; \`catalogue list\` shows what"
	echo "hibr: there is. An upgrade from before 0.99.194 has just taken"
	echo "hibr: the shipped copies away, so this is how they come back."
	echo "hibr: The command was called \`apps\` in 0.99.194 and is"
	echo "hibr: \`catalogue\` now; there is no \`apps\` any more."
fi
# The vault client left in 0.99.600 for a package of its own, hibr-vault,
# and is called hv; an upgrade does not install a new Recommends, so say
# where it went, once, to anybody upgrading from a hibr that had vw.
if [ "$1" = configure ] && [ -n "${2-}" ] && dpkg --compare-versions "$2" lt 0.99.600 && ! command -v hv > /dev/null; then
	echo "hibr: vw, the Bitwarden/Vaultwarden client, is its own package now and"
	echo "hibr: is called hv:  apt install hibr-vault   (then hv server URL, hv login EMAIL)"
fi
EOF
cat > "$STAGE/DEBIAN/postrm" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = remove ] && command -v remove-shell > /dev/null; then
	remove-shell /usr/bin/hibr
fi
EOF
chmod 755 "$STAGE/DEBIAN/postinst" "$STAGE/DEBIAN/postrm"

fakeroot dpkg-deb --build --root-owner-group --no-uniform-compression -Zxz "$STAGE" "$OUT/$PKG.deb" > /dev/null
rm -rf "$STAGE"
echo "== $OUT/$PKG.deb"

# hibr-dev: what a module built outside this tree needs to build and test
# (Gitea #710) -- `make install-dev`, so the layout is the Makefile's one.
# Same commit, same version: it depends on exactly this hibr.
DEVPKG=hibr-dev_${VER}-${REV}_${ARCH}
DEVSTAGE=$OUT/$DEVPKG
rm -rf "$DEVSTAGE"
mkdir -p "$DEVSTAGE/DEBIAN"
make -s PREFIX=/usr DESTDIR="$DEVSTAGE" install-dev > /dev/null
devsize=$(du -sk "$DEVSTAGE/usr" | cut -f1)
install -d "$DEVSTAGE/usr/share/doc/hibr-dev"
install -m 644 LICENSE "$DEVSTAGE/usr/share/doc/hibr-dev/copyright"
cat > "$DEVSTAGE/DEBIAN/control" <<EOF
Package: hibr-dev
Version: $VER-$REV
Architecture: $ARCH
Maintainer: osakka <osakka@gmail.com>
Installed-Size: $devsize
Depends: hibr (= $VER-$REV)
Section: devel
Priority: optional
Homepage: https://github.com/osakka/hibr
Description: headers, shared sources and test harness for hibr modules
 What a module built outside the hibr tree needs, under
 /usr/share/hibr/src laid out as its HIBR_SRC expects: include/hibr.h,
 the shared module sources in mods/, tests/screen.py, and build/hibr and
 build/mods pointing at the installed shell and modules.
EOF
fakeroot dpkg-deb --build --root-owner-group --no-uniform-compression -Zxz "$DEVSTAGE" "$OUT/$DEVPKG.deb" > /dev/null
rm -rf "$DEVSTAGE"
echo "== $OUT/$DEVPKG.deb"


