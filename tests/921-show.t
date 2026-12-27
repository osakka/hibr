# tests/show: an app driven by steps on standard input, and read back.
printf '%s\n' '# seven and five' 'run calc 20 70' 'key 7 + 5 enter' 'wait 12' 'click 8' 'type 1' 'wait 81' \
	'click nowhere' 'nonsense' end screen | "$HIBR" tests/show
echo "exit $?"
# What a program draws by itself, after the last step was over, is on the screen of the next.
D=$(mktemp -d "${TMPDIR:-/tmp}/show-XXXXXX")
printf '%s\n' 'echo one' 'while [ ! -e "$TMPDIR/go" ]; do sleep 0.05; done' 'echo two' \
	': > "$TMPDIR/said"' 'sleep 20' > "$D/late.hibr"
printf '%s\n' ': > "$TMPDIR/go"' 'while [ ! -e "$TMPDIR/said" ]; do sleep 0.05; done' 'sleep 0.2' 'echo done' > "$D/go.hibr"
printf '%s\n' "run $D/late.hibr 3 20" "start go $HIBR $D/go.hibr" screen | "$HIBR" tests/show |
	while IFS= read -r l; do echo "${l//"$D"/D}"; done | grep -v '^== [rs]'
rm -rf "$D"
