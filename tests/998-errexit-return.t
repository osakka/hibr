# A function's `return N` is its answer, not a failing command: the call is
# judged where it is made, tested or not. A command that fails inside the
# body still stops the script when the caller tests it (ADR 0002).
H=${SH:-hibr}
"$H" -c 'set -e; f() { return 2; }; if f; then echo yes; else echo "if: $?"; fi; echo after-if'
"$H" -c 'set -e; f() { return 2; }; f || echo "or: $?"; f && echo no; echo after-and'
"$H" -c 'set -e; f() { return 1; }; ! f; echo "not: fine"'
"$H" -c 'set -e; g() { return 3; }; f() { g || return; echo no; }; f || echo "nested: $?"'
"$H" -c 'set -e; f() { ret value; }; v := f; echo "ret: $v"'
"$H" -c 'set -e; f() { return 2; }; f; echo "untested: not reached"'; echo "untested status $?"
"$H" -c 'set -e; f() { false; echo "body: not reached"; }; f || echo "body: not reached either"'; echo "body status $?"
"$H" -c 'set -e; g() { return 4; }; f() { g; echo "inner: not reached"; }; f || echo no'; echo "inner status $?"
"$H" -c 'trap "echo ERR" ERR; f() { return 2; }; f || :; echo "err-tested: no trap"'
"$H" -c 'trap "echo ERR" ERR; f() { return 2; }; f; echo "err-untested: trap once"'
"$H" -c 'trap "echo ERR" ERR; f() { return 2; }; if f; then :; fi; echo "err-if: no trap"'
"$H" -c 'trap "echo ERR" ERR; f() { false; }; f || :; echo "err-body: trap for the body"'
