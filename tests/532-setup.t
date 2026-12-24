# the commands that add a repository have one home, packaging/setup: the README and the tutorial show the same lines
bad=0
for f in packaging/setup/*.txt; do
	[[ $f == *.repair.txt ]] && continue
	want=$(< "$f")
	for p in README.md docs/tutorial.md; do
		[[ $(< "$p") == *$'\n'"$want"$'\n'* ]] || { echo "$p does not show ${f##*/} as it is"; bad=1; }
	done
done
# Arch names each key the packages are signed by, so a key that joins is one more line
if command -v gpg > /dev/null; then
	h=$(mktemp -d)
	last=""
	while IFS=: read -r kind _ _ _ _ _ _ _ _ fp _; do
		[[ $kind == fpr && $last == pub ]] && ! grep -q "lsign-key $fp\$" packaging/setup/arch.txt && { echo "arch.txt lacks the key $fp"; bad=1; }
		last=$kind
	done < <(GNUPGHOME=$h gpg --batch --show-keys --with-colons packaging/hibr-apps.gpg 2> /dev/null)
	rm -rf "$h"
fi
[ "$bad" = 0 ] && echo "one home"
