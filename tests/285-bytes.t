mod load ./build/mods/bytes.so
d=${TMPDIR:-/tmp}/hibr-bytes-$$
mkdir -m 700 "$d"
bytes b64 'x:éü'
bytes len 'x:éü'
x='é漢'
echo "${#x} characters, $(bytes len "$x") bytes"
bytes hex 'é'
bytes b64 ''
bytes hex ''
bytes len ''
bytes hex -- -f
printf 'a\0b\377\n' > "$d/nul"
bytes len -f "$d/nul"
bytes hex -f "$d/nul"
bytes b64 -f "$d/nul"
printf hi | bytes hex -f -
bytes unb64 -o "$d/b" "$(bytes b64 -f "$d/nul")"
bytes unhex -o "$d/h" "$(bytes hex -f "$d/nul")"
[ "$(bytes hex -f "$d/b")" = "$(bytes hex -f "$d/nul")" ] && echo base64 round-trips a NUL
[ "$(bytes hex -f "$d/h")" = "$(bytes hex -f "$d/nul")" ] && echo hex round-trips a NUL
bytes unb64 'eDrDqcO8'; echo
bytes unb64 $'eDrD\nqcO8\n'; echo
bytes unhex 6869; echo
y := bytes b64 hi
echo "bound [$y]"
y := bytes unhex 00
echo "a NUL refused: $? [$y]"
bytes unb64 'a*b=' || echo "not base64: $?"
bytes unhex abc || echo "odd: $?"
bytes unhex zz || echo "not hex: $?"
bytes rand 0 || echo "rand 0: $?"
bytes rand 65537 || echo "rand too many: $?"
bytes rand x || echo "rand x: $?"
r := bytes rand 16
[[ $r =~ ^[0-9a-f]{32}$ ]] && echo rand 16 is 32 hex digits
s := bytes rand 16
[ "$r" != "$s" ] && echo two draws differ
# SHA-256 against FIPS 180-4's vectors: empty, "abc", and 448 bits, whose
# padding needs a second block; a file read as bytes, a NUL and no newline.
bytes sha256 -- ""
h := bytes sha256 abc
echo "$h"
bytes sha256 abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq
bytes unhex -o "$d/bin" 00ff0a61
bytes sha256 -f "$d/bin"
printf 'abc' | bytes sha256 -f -
bytes nope || echo "unknown verb: $?"
bytes len || echo "no input: $?"
bytes len -f "$d/missing" 2> /dev/null || echo "missing file: $?"
rm -r "$d"
