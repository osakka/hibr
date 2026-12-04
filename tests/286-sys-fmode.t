mod load ./build/mods/sys.so
d=${TMPDIR:-/tmp}/hibr-fmode-$$
mkdir -m 700 "$d"
fmode "$d"
: > "$d/f"
fmode -s 640 "$d/f"; fmode "$d/f"
fmode -s 0600 "$d/f"; fmode "$d/f"
fmode -s 4755 "$d/f"; fmode "$d/f"
: > "$d/g"
fmode -s 444 "$d/f" "$d/g"; echo "$(fmode "$d/f") $(fmode "$d/g")"
m := fmode "$d/f"
echo "bound [$m]"
fmode -s 9 "$d/f" || echo "not octal: $?"
fmode -s 17777 "$d/f" || echo "too big: $?"
fmode -s 640 "$d/missing" 2> /dev/null || echo "missing: $?"
fmode "$d/missing" 2> /dev/null || echo "missing to read: $?"
fmode || echo "no file: $?"
HIBR_MODPATH=$PWD/build/mods "$HIBR" --plan -c 'need sys || echo "a plan loads no sys: $?"; fmode -s 600 "$1"' x "$d/g" 2> /dev/null
echo "under a plan the mode stays $(fmode "$d/g")"
( setpgrp; sleepms 5000 & echo $! > "$d/kid"; sleepms 5000 ) &
p=$!
while [ ! -s "$d/kid" ]; do sleepms 20; done
kill -KILL -- -"$p"
wait "$p"
echo "the group's leader: $?"
k=$(< "$d/kid")
n=0
while [ -d "/proc/$k" ] && [ "$n" -lt 100 ]; do read -r st 2> /dev/null < "/proc/$k/stat" || break; st=${st##*) }; [ "${st%% *}" = Z ] && break; sleepms 20; n=$((n + 1)); done
[ "$n" -lt 100 ] && echo "and the child it hid went with it"
rm -rf "$d"
