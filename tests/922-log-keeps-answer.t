# A line written to the desktop's log between an answer and its reading
# leaves the answer as it was: an app that took over a frame to answer had it
# replaced by the line that said so, and Files showed a full folder as empty.
mod load ./build/mods/console.so
. programs/desktop/desktop.hibr
answer() { unset RET; RET[0]["name"]=proj; RET[1]["name"]=note; ret -k; }
said() { ret "a text"; }
for f in answer said; do
	for l in 'dt_log "a line"' 'dt_spent f 60000 app' 'dt_spent f 400000 app'; do
		$f
		eval "$l" 2> /dev/null
		echo "$f after ${l%% *}: ${#RET[@]} ${RET[1]["name"]-}${RET[0]["name"]-$RET}"
	done
done
