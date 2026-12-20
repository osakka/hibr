# hibr_closerest closes every descriptor but two and the standard three, and
# it relied on /dev/fd alone: on a box without one it returned having closed
# nothing, so every helper a module forked kept every connection open
# (Gitea #726). It tries close_range(2), then /proc/self/fd, then /dev/fd,
# then every number up to the limit; the fixture module reports what the
# helper still holds, and tests/nofd.c, preloaded, takes each way away.
# A sanitizer build refuses to start with anything preloaded before its own
# runtime unless told otherwise.
[ -z "${ASAN_OPTIONS-}" ] || export ASAN_OPTIONS=$ASAN_OPTIONS:verify_asan_link_order=0
d=/tmp/hibr-closerest-$$
mkdir -p "$d"
if (tools/tccld -shared -fPIC -Iinclude -o "$d/closerest.so" tests/closerest.c ||
	gcc -shared -fPIC -Iinclude -o "$d/closerest.so" tests/closerest.c) 2> /dev/null &&
	gcc -shared -fPIC -o "$d/nofd.so" tests/nofd.c -ldl 2> /dev/null
then
	for gone in "" range proc,dev range,proc range,dev range,proc,dev; do
		got=$(HIBR_NOFD=$gone LD_PRELOAD="$d/nofd.so" HIBR_MODPATH="$d:${HIBR_MODPATH:-./build/mods}" \
			"$HIBR" -c 'need closerest; exec 7>/dev/null 8>/dev/null 20>/dev/null; closerest 7 20; closerest 20 7; closerest 1 20; closerest 7 7')
		echo "without [${gone:-nothing}]:"
		echo "$got"
	done
else
	echo "no compiler, skipped"
fi
rm -rf "$d"
