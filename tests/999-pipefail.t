# set -o pipefail is bash's (0.99.604): a pipeline's status is its rightmost
# failing stage. It was refused, which ended every `set -euo pipefail` script
# on its first line. Compared against bash.
set -uo pipefail
echo "on $?"
false | true; echo "one $? ${PIPESTATUS[*]}"
(exit 3) | (exit 4) | true; echo "rightmost $?"
true | false | true; echo "middle $?"
if false | true; then echo t; else echo "if f"; fi
! false | true; echo "negated $?"
f() { false | true; }; f; echo "function $?"
x=$(false | true; echo $?); echo "inherited $x"
false | true & wait $!; echo "background $?"
[[ -o pipefail ]] && echo "is on"
set +o pipefail
false | true; echo "off $?"
[[ -o pipefail ]] || echo "is off"
