#!/bin/sh
# Add a built package to the apt repository and publish it.
#
#   packaging/deb/publish.sh build/deb/hibr_0.71-1_amd64.deb [...]
#   packaging/deb/publish.sh --prune      # only keep the newest, and publish
#   packaging/deb/publish.sh --remove blit-gamescope steamer [package.deb...]
#                                         # every version of those taken out
#
# The repository is a checkout of itdlabs/hibr-apt (APT_REPO, default
# ~/hibr-apt), which mirrors itself to github.com/osakka/hibr-apt, where
# apt reads it. Its layout is Debian's usual one -- pool/ for the packages,
# dists/stable/ for the signed index -- so `apt` needs nothing special:
#
#   deb [signed-by=/usr/share/keyrings/hibr.gpg] <url> stable main
#
# pool/ keeps the newest APT_KEEP (3) versions of each package for each
# architecture -- the current one and two to go back to -- and the older
# ones are taken out of it on every publish: GitHub Pages serves about a
# gigabyte at most, and with every version kept (5.26 GB by 0.99.481) its
# builds stalled and apt saw nothing new for hours (owner, 2026-11-10).
# And the history is one commit, force-pushed on every publish
# (packaging/keep.sh, owner 2026-11-18): it had grown to every package ever
# published, 5.8 GB under 195 MB of files. The index is signed with the repository
# key in APT_GNUPGHOME (default ~/.local/share/hibr-apt/gnupg), both as
# Release.gpg beside Release and as InRelease, since apt reads either.
#
# --remove takes every version of the packages it names out of pool/, so
# nothing can install them from here again (owner, 2026-11-10: Blit's
# gamescope bridge, which 0.3.75 replaced); whatever follows it ending in
# .deb is added in the same publish. A package that pool/ does not have is
# said and passed over.

set -eu

[ $# -ge 1 ] || { echo "usage: publish.sh package.deb... | --prune | --remove name... [package.deb...]" >&2; exit 2; }
. "$(dirname "$0")/../keep.sh"
REMOVE=
if [ "$1" = --remove ]; then
	shift
	debs=
	for a in "$@"; do
		case $a in
		*.deb) debs="$debs $a" ;;
		*_* | */* | -* | '') echo "publish: $a is not a package name" >&2; exit 2 ;;
		*) REMOVE="$REMOVE $a" ;;
		esac
	done
	[ -n "$REMOVE" ] || { echo "usage: publish.sh --remove name... [package.deb...]" >&2; exit 2; }
	# shellcheck disable=SC2086
	set -- $debs
	what="Remove$REMOVE from pool/"
	[ $# -gt 0 ] && what="$what; publish $(for deb in "$@"; do basename "$deb" .deb; done | tr '\n' ' ')"
elif [ "$1" = --prune ]; then
	shift
	[ $# -eq 0 ] || { echo "usage: publish.sh --prune" >&2; exit 2; }
	what="Prune pool/ to the newest $KEEP of each package"
else
	what="Publish $(for deb in "$@"; do basename "$deb" .deb; done | tr '\n' ' ')"
fi
REPO=${APT_REPO:-$HOME/hibr-apt}
GNUPGHOME=${APT_GNUPGHOME:-$HOME/.local/share/hibr-apt/gnupg}
export GNUPGHOME
KEY=${APT_KEY:-A1E3CA788A8FB02052DA22B413035BE1B1674431}
SUITE=stable

[ -d "$REPO/.git" ] || { echo "publish: $REPO is not a checkout" >&2; exit 1; }
gpg --list-secret-keys "$KEY" > /dev/null 2>&1 ||
	{ echo "publish: no secret key $KEY in $GNUPGHOME" >&2; exit 1; }

keep_sync "$REPO" || exit 1
# Each package in its own pool folder, by Debian's usual layout:
# pool/main/h/hibr for hibr, pool/main/b/blit for Blit, which this
# repository has carried as well since 0.99.297.
# hibr's own packages run on Debian 12 and up, so none may need a newer glibc
# than bookworm's: a host build on a newer glibc pulls in its symbols through
# the headers (__isoc23_strtol, GLIBC_2.38) and the package then refuses to
# install there -- 0.99.557-1 did, built on this host after it moved to
# Debian 13's glibc. Build them with packaging/deb/build-bookworm.sh. Blit's
# packages say their own floor (Debian 13 and up) and are not held to this.
GLIBC_MAX=${APT_GLIBC_MAX:-2.36}
for deb in "$@"; do
	case $(dpkg-deb -f "$deb" Package) in
	hibr | hibr-*)
		need=$(dpkg-deb -f "$deb" Depends | tr ',' '\n' | sed -n 's/^ *libc6 *(>= *\([0-9.]*\)).*/\1/p' | head -1)
		if [ -n "$need" ] && [ "$(printf '%s\n%s\n' "$need" "$GLIBC_MAX" | sort -V | tail -1)" != "$GLIBC_MAX" ]; then
			echo "publish: $(basename "$deb") needs glibc $need, newer than Debian 12's $GLIBC_MAX: build it with packaging/deb/build-bookworm.sh" >&2
			exit 1
		fi ;;
	esac
done
for deb in "$@"; do
	dpkg-deb -I "$deb" > /dev/null
	pkg=$(dpkg-deb -f "$deb" Package)
	[ -n "$pkg" ] || { echo "publish: $deb names no package" >&2; exit 1; }
	pool=$REPO/pool/main/$(printf '%.1s' "$pkg")/$pkg
	mkdir -p "$pool"
	cp "$deb" "$pool/"
	echo "== added $(basename "$deb")"
done

cd "$REPO"
# Every version of each package named to --remove, wherever in pool/ it is.
for name in $REMOVE; do
	found=$(find pool -name "${name}_*.deb")
	if [ -z "$found" ]; then
		echo "== nothing of $name in pool/"
		continue
	fi
	echo "$found" | while read -r f; do
		rm -f "$f"
		echo "== removed ${f##*/}"
	done
	find pool -depth -type d -empty -delete
done
# The newest KEEP versions of each package for each architecture stay,
# counted by the package each file names -- <pkg>_<version>_<arch>.deb --
# wherever in pool/ it is, not by its folder: a folder can hold a stray of
# another package's.
find pool -name '*.deb' |
	sed -n 's|^\(.*/\)\([^/_]*\)_\([^_/]*\)_\([^_/]*\)\.deb$|\2 \4 \3 \1\2_\3_\4.deb|p' |
	keep_prune
archs=$(find pool -name '*.deb' | sed 's/.*_\([^_]*\)\.deb$/\1/' | sort -u)
for a in $archs; do
	d=dists/$SUITE/main/binary-$a
	mkdir -p "$d"
	apt-ftparchive --arch "$a" packages pool > "$d/Packages"
	gzip -9nc "$d/Packages" > "$d/Packages.gz"
done
apt-ftparchive \
	-o "APT::FTPArchive::Release::Origin=hibr" \
	-o "APT::FTPArchive::Release::Label=hibr" \
	-o "APT::FTPArchive::Release::Suite=$SUITE" \
	-o "APT::FTPArchive::Release::Codename=$SUITE" \
	-o "APT::FTPArchive::Release::Architectures=$(echo $archs)" \
	-o "APT::FTPArchive::Release::Components=main" \
	-o "APT::FTPArchive::Release::Description=hibr, a small, fast shell" \
	release "dists/$SUITE" > "dists/$SUITE/Release.new"
mv "dists/$SUITE/Release.new" "dists/$SUITE/Release"
rm -f "dists/$SUITE/Release.gpg" "dists/$SUITE/InRelease"
gpg --batch --yes --local-user "$KEY!" --armor --detach-sign \
	-o "dists/$SUITE/Release.gpg" "dists/$SUITE/Release"
gpg --batch --yes --local-user "$KEY!" --clearsign \
	-o "dists/$SUITE/InRelease" "dists/$SUITE/Release"
gpg --export "$KEY" > hibr.gpg
gpg --armor --export "$KEY" > hibr.asc

keep_publish "$what" || exit 1
echo "== published $SUITE: $(echo $archs)"
