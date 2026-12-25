# db's has: a text anywhere in a str column, as a person searches for it.
d=$(mktemp -d)
mod load ./build/mods/db.so
h := db create "$d/m.db" id:int body:str:120 n:int
add() { db insert "$h" "$1" "$2" "$3"; }
add 1 'Meeting at NOON in the garden' 10
add 2 'nothing to see' 20
add 3 'ΟΔΥΣΣΕΥΣ came home, Привет' 30
add 4 'أَهْلًا وَسَهْلًا يا أحمد' 40
add 5 'École Élan straße' 50
add 6 '' 60
add 7 'aaab and 100% sure\ *' 70
find() { echo "[$1] $(db query "$h" where body has "$1" | cut -f1 | tr '\n' ' ')"; }
for w in noon NOON 'at noon' garden e zebra οδυσσευς ΟΔΥΣΣΕΎΣ οδυσσευσ ПРИВЕТ اهلا احمد 'أهلا وسهلا' 'أحـمد' école ÉLAN aab '100%' '\' '*' '?' 'nothing to see' 'nothing to seen'; do find "$w"; done
echo "every row for nothing: $(db count "$h" where body has '')"
echo "joined: $(db query "$h" where body has a and body has HOME and n gt 25 | cut -f1 | tr '\n' ' ')"
echo "limit: $(db query "$h" where body has e limit 2 | cut -f1 | tr '\n' ' ')"
long=$(printf 'x%.0s' {1..300})
echo "longer than the column: $(db count "$h" where body has "$long")"
db count "$h" where n has 1 2>&1
db count "$h" where body like x 2>&1
echo "sum: $(db sum "$h" n where body has o)"
db delete "$h" where body has GARDEN > /dev/null
echo "after a delete: $(db count "$h" where body has noon)"
r := db query "$h" where body has احمد
echo "bound: ${#r[@]} ${r[0]["id"]}"
db close "$h"
rm -rf "$d"
