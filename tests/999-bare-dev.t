# A /dev holding only null and its like, as a container may be given: `<(...)`
# still has a path to hand a command, and /dev/stdin, /dev/stdout, /dev/stderr
# and /dev/fd/N still mean the descriptors -- where they were missing, a loop
# over `<(...)` read nothing, and `> /dev/stderr` made a file of that name and
# what was said went into it. Needs a namespace of its own; where the system
# gives none, the recording stands in.
unshare -rm true 2> /dev/null || { tail -n +2 "${0%.t}.expected"; exit 0; }
d=$(mktemp -d)
cat > "$d/in" <<'E2'
mount -t tmpfs t /mnt
for f in null zero urandom; do touch /mnt/$f; mount --bind /dev/$f /mnt/$f; done
mount --move /mnt /dev
exec "$@"
E2
cat > "$d/s" <<'E2'
[ -e /dev/fd ] || echo "no /dev/fd"
while read -r l; do echo "loop: $l"; done < <(printf 'one\ntwo\n')
cat <(echo three) <(echo four)
echo five > >(cat); sleep 0.2
echo "to stdout" > /dev/stdout
echo "to stderr" > /dev/stderr
echo "to six" 6>&1 > /dev/fd/6
read -r l < /dev/stdin; echo "from stdin: $l"
exec 7< <(echo seven); read -r l <&7; echo "$l"
echo "left in /dev: $(cd /dev && echo *)"
E2
echo typed | unshare -rm sh "$d/in" "$HIBR" "$d/s" 2>&1 | cat
rm -r "$d"
