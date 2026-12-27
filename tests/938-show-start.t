# A helper that desktop show starts: waited for by the clock, and one that says
# nothing is named for what it did -- ended, with its status, or still running
# (asked for by Hudhud's tests, whose machine was slow and the reason empty).
d=${TMPDIR:-/tmp}/hibr-start.$$
mkdir -p "$d"
trap 'rm -rf "$d"' EXIT
echo 'sleep 0.5; echo "here on 1234"; sleep 30' > "$d/late.hibr"
echo 'echo "no port left" >&2; exit 3' > "$d/dead.hibr"
echo 'exit 0' > "$d/mute.hibr"
echo 'printf "no line end"' > "$d/half.hibr"
echo 'echo "loading" >&2; sleep 30' > "$d/stuck.hibr"
show() { "$HIBR" tests/show 2>&1 | sed "s|$d|D|g; s|$HIBR|HIBR|g"; echo "status ${PIPESTATUS[0]}"; }
echo "start late $HIBR $d/late.hibr" | show
echo "start half $HIBR $d/half.hibr" | show
echo "start dead $HIBR $d/dead.hibr" | show
echo "start mute $HIBR $d/mute.hibr" | show
echo "start stuck $HIBR $d/stuck.hibr" | SW_STARTSECS=1 show
