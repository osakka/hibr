# autoflush is an option like any other: on by default, off with set +o, in
# shopt too; off, builtin output waits for the buffer, a fork or the exit.
shopt -p autoflush
set +o autoflush
shopt -p autoflush
{ (echo a; sleep 1; echo late >&3) | while IFS= read -r l; do echo "w $l"; done; } 3>&1 | cat
shopt -s autoflush
set -o | grep autoflush
