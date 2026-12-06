# json set writes only JSON a strict parser takes, and reaches a
# subscripted variable the way parse does (Gitea #676).
echo "-- a value that is not a JSON number is a string"
declare -A m
for v in 0 -0.5 1e3 1E+2 007 00 01.5 -01 1.2.3 1. .5 +1 - true null; do json set m .v "$v"; json emit m; done
echo "-- what parse makes of a number JSON does not have: an older hibr's 007 is text, so a file it wrote still loads and is written back valid"
for t in '{"n":007}' '[1.]' '[01]' '[1.2.3]' '[-01]'; do json parse P "$t"; echo "$t status $? $(json type P .0 2>/dev/null)$(json type P .n 2>/dev/null) $(json emit P)"; done
for t in '[.5]' '[+1]' '[x]'; do json parse P "$t" 2>/dev/null; echo "$t status $?"; done
json parse P '[-0.5e-3,0,1E9,-0]'; echo "status $?"; json emit P
echo "-- a subscripted target"
declare -A n; n["c"]["d"]=1
json set n["c"] .g v -s; echo "status $?"; json emit n
json set n["x y"] .z 2; json emit n
k="x y"; json set n["$k"] .w 007; json emit n
json set n["c"] .h 3; json type n .c.h; json emit n
json set n["c" .q 1; echo "status $?"
