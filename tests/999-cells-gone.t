# An app's own console whose desktop stops reading (ADR 0050): a desktop
# that closed down -- its socket gone from where it listened -- is the end
# of the app's session, said once at info and never as an error; a desktop
# still listening that cut the app off is a fault, and stays an error. The
# desktop here is a listener of the test's own.
mod load ./build/mods/console.so
d=$(mktemp -d)
p=$d/desk.rt
listen -b "$p" L || { echo "no listener"; exit 1; }
connect -U "$p" fd || { echo "no connect"; exit 1; }
accept -t 1000 "$L" c || { echo "no accept"; exit 1; }
console cells open "$fd" && echo opened
console cells view w1 1 3 12 && echo viewed
console put -p w1 0 0 "one"
console flush > /dev/null && echo "flushed while it reads"
exec {c}>&-
console put -p w1 0 0 "two"
console flush > /dev/null 2> "$d/err"
echo "cut off with the desktop listening: $(grep -c "end has gone: Broken pipe" "$d/err") error"
exec {fd}>&-
connect -U "$p" fd || { echo "no second connect"; exit 1; }
accept -t 1000 "$L" c || { echo "no second accept"; exit 1; }
console cells open "$fd" && echo "opened again"
console put -p w1 0 0 "three"
console flush > /dev/null && echo "flushed again"
exec {L}>&-
rm -f "$p"
exec {c}>&-
console put -p w1 0 0 "four"
HIBR_LOGLEVEL=2 console flush > /dev/null 2> "$d/err"
echo "the desktop closed down: $(grep -c "closed down" "$d/err") said at info, $(grep -c "end has gone" "$d/err") errors"
console put -p w1 0 0 "five"
HIBR_LOGLEVEL=2 console flush > /dev/null 2> "$d/err"
echo "and once: $(wc -l < "$d/err") lines after"
rm -rf "$d"
echo done
