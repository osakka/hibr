# A name reference's target is a name, or a name and its subscripts, and a
# prefix assignment on a command takes a plain name only -- each refused as
# bash refuses it, the command still run (Gitea #616). Compared with bash.
declare -n bad=1x 2> /dev/null; echo "1x refused: $?"
declare -n ok="a[1]"; echo "a[1] taken: $?"
declare -n ok2=name; echo "name taken: $?"
b[1]=tmp env 2> /dev/null | grep -c 'b\[1\]'
b[1]=tmp echo "the command still runs"
echo "status $?"
c[2]=set; echo "a plain one still assigns: ${c[2]}"
