# `make install-dev` places what a module built outside this tree needs
# under DEVDIR, laid out as its HIBR_SRC expects (Gitea #710): the header,
# the shared module sources, the test harness, and build/hibr and build/mods
# pointing at the installed shell and modules.
d=${TMPDIR:-/tmp}/hibr-dev-$$
rm -rf "$d"
make -s DESTDIR="$d" install-dev > /dev/null 2>&1
echo "make: $?"
s=$d/usr/local/share/hibr/src
for f in include/hibr.h mods/b64.c mods/b64.h mods/fetch.h mods/inspect.h tests/screen.py; do
	[ -f "$s/$f" ] && echo "$f: placed" || echo "$f: MISSING"
done
echo "build/hibr -> $(readlink "$s/build/hibr")"
echo "build/mods -> $(readlink "$s/build/mods")"
rm -rf "$d"
