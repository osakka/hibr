# set -u: an unbound variable under ! inside [[ ]] stops with status 1, as in bash (Gitea #734).
# Each case runs in a shell of its own, since the shell stops.
for c in '[[ ! -n $nope ]]' '[[ ! $nope ]]' '[[ ! ( -n $nope ) ]]' '[[ -n x && ! -n $nope ]]' \
	'if [[ ! -n $nope ]]; then echo t; fi' 'f(){ [[ ! -n $nope ]]; }; f || echo r'; do
	"${HIBR:-bash}" -c "set -u; $c; echo end" 2> /dev/null
	echo "status $? for $c"
done
set -u
[[ ! -n ${nope-} ]] && echo "a default is not unbound"
