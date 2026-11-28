# varwatch's guard (ADR 0050): in an app's own process the desktop's state
# is read only, and a write that changes nothing is no change -- so an app's
# top-level `X="${X-default}"`, run with X already mirrored from the
# desktop, passes quietly, where a write that would change X is refused and
# leaves it as it was. Whole values and keys alike. The refusal says the
# file and line that wrote, so a maintainer can find the writer: the writes
# are in a file sourced from its own folder, so the recording names it and
# not a scratch path with this process's pid in it. Recorded: bash has no
# varwatch.

mod load ./build/mods/varwatch.so
X=5
declare -gA M=([a]=1)
varwatch add X M
varwatch guard on
X="${X-1}"
echo "default line over a set value: $? X=$X"
X=5
echo "the same value again: $? X=$X"
M["a"]=1
echo "the same key value again: $? a=${M["a"]}"

d=${TMPDIR:-/tmp}/hibr-vw-$$
mkdir -p "$d"
cat > "$d/w.hibr" <<'S'
X=6
echo "a change: $? X=$X"
M["a"]=2
echo "a key's change: $? a=${M["a"]}"
fn w_set() {
	printf -v X %s 7
}
w_set
echo "by name, in a function: $? X=$X"
S
cd "$d" && . w.hibr 2>&1
cd - > /dev/null
rm -rf "$d"
unset X 2> /dev/null
echo "an unset: $? X=${X-gone}"
