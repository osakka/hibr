# set -e and a { } group, a loop, a case or a select in a tested position:
# exempt, as in bash (Gitea #732)
set -e
{ false; } || echo "1 ok"
if { false; }; then echo t; else echo "2 f"; fi
if true && { false || false; }; then echo t; else echo "3 f"; fi
{ false; echo "4 b"; } || echo reported
{ echo a; false; echo "5 b"; } || echo reported
! { false; echo "6 b"; }
! ( false; echo "7 b" )
{ { false; echo "8 deep"; }; } || echo r
while { false; echo "9 w"; false; }; do :; done
x=$( { false; echo in; } || echo r ); echo "10 [$x]"
{ false; echo "11 b"; } && echo yes
( set -e; { echo x; false; echo y; }; echo no ); echo "12 status $?"
while true; do false; echo "13 while"; break; done || echo r
until false; do false; echo "14 until"; break; done || echo r
for i in 1; do false; echo "15 for"; done || echo r
for ((i = 0; i < 1; i++)); do false; echo "16 cfor"; done || echo r
case x in x) false; echo "17 case" ;; esac || echo r
select x in a; do false; echo "18 select"; break; done <<< 1 2> /dev/null || echo r
if for i in 1; do false; done; then echo t; else echo "19 f"; fi
echo end
