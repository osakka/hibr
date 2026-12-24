# output that cannot be written is a failure, as in bash and dash
exec 2> /dev/null
printf hello > /dev/full; echo "printf $?"
echo hello > /dev/full; echo "echo $?"
echo hello >> /dev/full || echo "the || side runs"
{ echo a; } > /dev/full; echo "group $?"
for i in 1 2; do echo $i; done > /dev/full; echo "loop $?"
f() { printf x; }
f > /dev/full; echo "function $?"
(echo a) > /dev/full; echo "subshell $?"
x=$(echo y > /dev/full); echo "substitution $?"
echo x > /dev/full & wait $!; echo "background $?"
printf '%09000d' 1 > /dev/full; echo "more than a buffer $?"
pwd > /dev/full; echo "pwd $?"
declare -p HOME > /dev/full; echo "declare $?"
command echo x > /dev/full; echo "command $?"
echo a >&-; echo "closed $?"
exec 3> /dev/full; echo x >&3; echo "descriptor $?"; exec 3>&-
# and only that: what fails to print does not reach the next command
echo fine; echo "after $?"
: > /dev/full; echo "nothing written $?"
(set -e; echo x > /dev/full; echo "not reached"); echo "errexit $?"
