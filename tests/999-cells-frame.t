# The app runtime's frame in the console (console cells pass, next, draw,
# drawn, done; bind, mark, fns, is, names, any -- ADR 0050): which views a
# pass hands out and in what shape, a window held while its output came
# less than the hold ago, the answer to input never held, the blank face of
# a window with no _draw cleared once, and what the wait after the pass is
# told. Records go to nothing; under the sanitizers, that the console's own
# memory is sound.
mod load ./build/mods/console.so
exec {fd}> /dev/null
console cells open "$fd" && echo opened
console cells any || echo "nothing bound"
console cells view w1 1 6 20 && console cells bind w1 win 1 4 18 1 1 && echo "w1 bound"
console cells view w2 1 6 20 && console cells bind w2 win 2 4 18 0 0 && echo "w2 bound"
console cells view s3 1 1 8 && console cells bind s3 strip cursor 0 && echo "s3 bound"
console cells view w4 1 3 10 && console cells bind w4 win 4 3 10 0 0 && echo "w4 bound"
console cells any && echo "something bound"
n := console cells names
echo "names: ${n[*]}"
n := console cells names -w
echo "windows: ${n[*]}"
console cells is w1 new && echo "w1 new"
console cells bind nobody win 9 1 1 0 0 2> /dev/null || echo "bind: no such view"
console cells mark nobody new || echo "mark: nothing bound by that name"
console cells mark w1 sideways 2> /dev/null; echo "a mark that is none: $?"
# Pass one: callbacks unsaid are handed out as ?, a strip whole.
console cells pass 70 300 '#cbd5e0' '#101820'
while w := console cells next; do
	echo "next: ${w[*]}"
	[ "${w[3]}" != "?" ] || { console cells fns "${w[0]}" "$( [ "${w[0]}" = w4 ] && echo d || echo Ddi )"; console cells back; }
done
t := console cells done
echo "done: [$t]"
# Pass two: w1 and w2 new, drawn; w4 has no _draw and is cleared once.
console cells pass 70 300 '#cbd5e0' '#101820'
while w := console cells next; do
	[ "${w[5]}" = win ] || continue
	echo "next: ${w[0]} fns ${w[3]} new ${w[4]}"
	console cells draw "${w[0]}" && echo "draw ${w[0]}"
	console put -p "${w[0]}" 1 1 "hi"
	t := console cells drawn "${w[0]}"
	[ "$t" -ge 0 ] && echo "drawn ${w[0]}"
done
console cells is w1 new || echo "w1 drawn, no longer new"
t := console cells done
echo "done: [$t]"
# Pass three: neither new, so each is drawn for output, which starts the
# hold, and the wait after sleeps through it first.
console cells pass 500 300 '#cbd5e0' '#101820'
while w := console cells next; do
	[ "${w[5]}" = win ] || continue
	console cells draw "${w[0]}" && console cells drawn "${w[0]}" > /dev/null && echo "${w[0]} drawn for output"
done
t := console cells done
echo "done: ${t%% *}"
# Pass four, at once: w1's output came less than the hold ago, so it is
# held and the wait after is quiet for the rest of the hold; w2, given
# input just now, is drawn -- the answer to input is never held.
console cells mark w2 input
console cells pass 500 300 '#cbd5e0' '#101820'
while w := console cells next; do
	[ "${w[5]}" = win ] || continue
	if console cells draw "${w[0]}"; then
		echo "${w[0]} drawn: given input"
		console cells drawn "${w[0]}" > /dev/null
	else
		echo "${w[0]} held"
	fi
done
t := console cells done
echo "done: ${t%% *}"
# Pass five, after the hold: drawn again.
sleep 0.6
console cells pass 500 0 '#cbd5e0' '#101820'
w := console cells next
console cells draw "${w[0]}" && console cells drawn "${w[0]}" > /dev/null && echo "${w[0]} drawn after the hold"
t := console cells done
echo "done: ${t%% *}"
# An idle pass hands out only windows with an _idle, and passes over one
# waiting for its _open or shut after its _close.
console cells mark w2 wait
console cells pass -i
while w := console cells next; do echo "idle: ${w[0]}"; done
console cells mark w2 open
console cells mark w1 shut
console cells pass -i
while w := console cells next; do echo "idle: ${w[0]}"; done
console cells is w1 shut && echo "w1 shut"
console cells mark s3 old
console cells mark -w new
console cells is w2 new && console cells is w4 new && echo "every window new"
console cells is s3 new || echo "the strip not"
console cells pass 1 2 nocolour '#101820' 2> /dev/null || echo "a pen that is no colour refused"
console cells forget w1
console cells forget w2
console cells forget s3
console cells forget w4
console cells any || echo "nothing bound again"
echo done
