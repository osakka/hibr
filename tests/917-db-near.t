# db's near: a text in a str column but for one slip, from where a word begins.
d=$(mktemp -d)
mod load ./build/mods/db.so
h := db create "$d/m.db" id:int body:str:120
n=0
for b in 'The message arrived at noon' 'Dinner at the restaurant, garden side' 'meeting about feet' \
	'قرأت الكتاب أمس' 'والكتاب للكتابة' 'École Élan' 'программа готова' '会議は東京です' 'wat now' ''; do
	n=$((n + 1)); db insert "$h" "$n" "$b"
done
for w in message mesage messgae messagge messabe essage emssage mess mesag MESAGE restarant resturant restuarant \
	gardn noom meet feet meeet deetings كتاب كتلب كناب كتابب الكتلب ecole ecoel elna éclan програма прорамма 東京大 wat wta \
	'the mesage' 'mesage arived' xyzzy; do
	echo "[$w] $(db query "$h" where body near "$w" | cut -f1 | tr '\n' ' ')"
done
echo "every row for nothing: $(db count "$h" where body near '')"
echo "both: $(db query "$h" where body near mesage and body near arived | cut -f1)"
db count "$h" where id near 1 2>&1
miss=0; for w in message noon restaurant garden meeting; do
	a=$(db count "$h" where body has "$w"); b=$(db count "$h" where body near "$w"); [ "$b" -ge "$a" ] || miss=1
done
echo "all that has finds: $((1 - miss))"
db close "$h"; rm -rf "$d"
