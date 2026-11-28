# A window's kept state crosses a restart through a file, entry by entry
# (dt_jcopy, Gitea #648): every shape an entry can hold comes back as it
# went, with its JSON type -- a plain string, an empty one, a string that
# looks like a number, a boolean or JSON, one with a quote, a backslash and
# a newline, a number, a boolean, null, an object and an array. Before,
# `json get` answered a plain entry as its own text, `json parse` refused
# it, and the entry was lost.
source "${BASH_SOURCE%/*}/../programs/desktop/wm/rtwire.hibr" 2> /dev/null
declare -gA KP R DT_RS
KP[1]=k123
KP[2]=
KP[3]=007
KP[4]=true
KP[5]='{"a":1}'
KP[6]=$'q"b\\s\nl'
json set KP .7 42
json set KP .8 true
json set KP .9 null
json parse KP["10"] '{"x":[1,"2",{"y":false}],"z":"007"}'
json parse KP["11"] '[1,2]'
json parse DT_RS '{"app":{}}'
for id in 1 2 3 4 5 6 7 8 9 10 11; do
	dt_jcopy KP ".$id" DT_RS app "$id" KP || echo "not written: $id"
done
dt_jcopy KP .12 DT_RS app 12 KP || echo "nothing at 12: status 1, nothing written"
f=$(mktemp)
json emit DT_RS > "$f"
unset DT_RS
declare -gA DT_RS
json parse DT_RS < "$f" || echo "the file does not parse"
for id in 1 2 3 4 5 6 7 8 9 10 11; do
	dt_jcopy DT_RS ".app.$id.KP" R "$id" || echo "not read back: $id"
done
for id in 1 2 3 4 5 6 7 8 9 10 11; do
	t := json type R ".$id"
	a := json get KP ".$id"
	b := json get R ".$id"
	[ "$a" = "$b" ] && s=same || s=DIFFERS
	echo "$id $t $s"
done
json emit R
# A file a 0.99.560 desktop wrote holds only what its parse took -- maps
# and arrays, and a plain value that happened to read as JSON -- so it
# restores what it has; what it never wrote is not there to restore.
json parse DT_RS '{"app":{"3":{"KP":{"a":1},"N":7}}}'
declare -gA N
dt_jcopy DT_RS .app.3.KP R 3 && dt_jcopy DT_RS .app.3.N N 3
json emit R
json emit N
rm -f "$f"
