# A byte sequence that only looks like UTF-8 -- an overlong form, a
# surrogate -- is a character a byte, as bash reads it: it never matches the
# character it would spell, so a pattern keeping only hex digits keeps none
# of it (the app runtime's launch tokens are made that way).
x=$(printf 'a\300\261b\340\200\257c\301\277d\355\240\200e\364\220\200\200f')
printf '%s' "${x//[!0-9a-f]/}"
echo
[[ $(printf '\300\261') == 1 ]] && echo "overlong one matched" || echo "overlong one is not 1"
case $(printf '\340\200\257') in /) echo "overlong slash matched" ;; *) echo "overlong slash is not /" ;; esac
case $(printf '\360\220\200\200') in ?) echo "a real four-byte one is one" ;; *) echo "four-byte split" ;; esac
