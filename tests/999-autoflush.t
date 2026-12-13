# A builtin's output into a pipe goes out as the command ends (autoflush, on
# by default, Gitea #712), so a while-read relay is live: the relayed line
# comes before what the producer says a second later, as in bash.
{ (echo a; sleep 1; echo late >&3) | while IFS= read -r l; do echo "w $l"; done; } 3>&1 | cat
{ (echo b; sleep 1; echo late >&3) | while IFS= read -r l; do printf 'p %s\n' "$l"; done; } 3>&1 | cat
( { (echo c; sleep 1; echo late >&3) | while IFS= read -r l; do echo "bg $l"; done; } 3>&1 & wait ) | cat
