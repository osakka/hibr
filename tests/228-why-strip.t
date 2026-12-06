# why_strip (programs/desktop/lib/why.hibr) gives the words of a diagnostic
# read back from a file: under logtime a line begins with the time, then
# `hibr: `, and the `${l#hibr: }` every caller wrote took nothing off, so a
# person read the stamp and the prefix (Gitea #617). The stamped line here
# is the shell's own, written now, not a copy of one.
. programs/desktop/lib/why.hibr
shopt -s logtime
e=${TMPDIR:-/tmp}/hibr-why-$$
(exec 3<>/dev/tcp/127.0.0.1/9) 2> "$e"
read -r live < "$e"; rm -f "$e"
case $live in [0-9][0-9][0-9][0-9]-*T*" hibr: connect "*) echo "a stamped line was written" ;; *) echo "unexpected: $live" ;; esac
echo "the old cut leaves: ${live#hibr: }" | sed 's/[0-9T:+-]\{25\}/STAMP/'
r := why_strip "$live"; echo "why_strip: [$r]"
for l in "hibr: x: gone" "2026-12-06T09:05:54+00:00 hibr: warning: slow" \
	 "2026-12-06T09:05:54-05:30 hibr: email: 535 no" "plain words" "a hibr: b" "" \
	 "2026-12-06 hibr: x" "hibr: debug: d"; do
	r := why_strip "$l"; echo "[$l] -> [$r]"
done
