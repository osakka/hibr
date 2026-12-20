# set -e and a { } group in a tested position: exempt, as in bash (Gitea #732)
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
echo end
