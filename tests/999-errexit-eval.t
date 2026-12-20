# eval and . run other code, as a function does, so under set -e a failure
# inside them stops the script even where their own status is tested
# (ADR 0002); bash exempts them. A loop or a group is the script's own
# syntax and is exempt, as in bash (999-errexit-group.t).
run() {
	printf '%s\n' "-- $1"
	"$HIBR" -c "$2" 2>&1
	printf 'status %s\n' "$?"
}
printf 'false\necho "sourced on"\n' > "${TMPDIR:-/tmp}/hibr-errexit-eval-$$.sh"
run eval 'set -e; eval "false; echo on" || echo r; echo end'
run source "set -e; . ${TMPDIR:-/tmp}/hibr-errexit-eval-$$.sh || echo r; echo end"
run 'a function in a tested loop' 'set -e; f() { false; echo fn; }; for i in 1; do f; done || echo r; echo end'
rm -f "${TMPDIR:-/tmp}/hibr-errexit-eval-$$.sh"
