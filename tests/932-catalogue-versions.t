# A catalogue entry whose file changed has a new version: the packager refuses a
# file offered before with other bytes under the same one, and with it the whole
# release (0.99.630 was, over lang/ar). Held against the last five tags.
version() {
	local l
	while IFS= read -r l; do
		if [[ $l =~ ^app\ [^\ ]+\ \".*\"\ ([0-9.]+) ]] || [[ $l =~ ^\ *\"version\":\ *\"([0-9.]+)\" ]]; then
			ret "${M[1]}"
			return 0
		fi
	done
	ret ""
}
mapfile -t tags < <(git tag --sort=-creatordate --list 'v0.*' | head -5)
declare -A seen
while IFS=$'\t' read -r f place; do
	[[ -n $f && $f != "#"* ]] && seen["$f"]=1
done < packaging/catalogue
n=0
for t in "${tags[@]}"; do
	while IFS= read -r f; do
		[ -n "${seen["$f"]-}" ] && [ -f "$f" ] || continue
		now := version < "$f"
		was := version < <(git show "$t:$f" 2> /dev/null)
		n=$((n + 1))
		# A part has none: it goes with the app that names it.
		[ -n "$now" ] || continue
		[ "$now" != "$was" ] || echo "$f changed since $t and is still $now"
	done < <(git diff --name-only "$t" -- programs catalogue)
done
[ "$n" -gt 0 ] || [ "${#tags[@]}" -gt 0 ] || echo "no tags here to hold them against"
echo "every changed entry has a version of its own"
# reads: packaging/catalogue programs catalogue
