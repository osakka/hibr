# term idle: a desktop under test says how much of what was typed it has read,
# once all of it is drawn; anything else says nothing, and is told apart.
mod load ./build/mods/pty.so
mod load ./build/mods/term.so
t := term open -r 5 -c 40 -- sh -c 'printf "\033]7777;desktop\007"; stty -echo; read a; printf "\033]7777;idle;4\007"; read b; printf "\033]7777;idle;9\007"; printf "\033]7777;client\007"; read c'
s() { local st=0; term idle "$t" || st=$?; echo "$1: $st"; }
p() { local i; for ((i = 0; i < 100; i++)); do term poll "$t" 50; "$@" && return 0; done; echo "never"; }
s "nothing said yet"
is1() { local st=0; term idle "$t" || st=$?; [ "$st" = 1 ]; }
p is1
s "a desktop, its first frame to come"
term write "$t" $'one\r'
p term idle "$t"
s "all four read"
term write "$t" $'four\r'
s "five more typed"
gone() { local st=0; term idle "$t" || st=$?; [ "$st" = 2 ]; }
p gone
s "no desktop any more"
term close "$t"
