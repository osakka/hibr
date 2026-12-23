# An ar archive, which is what a .deb is, in the archive module (Gitea #739):
# told by its bytes, its three ways of naming a member read, a library's
# symbol tables left out, and a member that is an archive itself opened where
# it lies. What is damaged is refused with nothing left open, and a hostile
# name is refused by extract as it is from a tar.
mod load "${HIBR_TESTMODS:-./build/mods}/archive.so"
export TZ=UTC
t=$(mktemp -d)
cd "$t" || exit 1
mkdir c
printf 'Package: demo\nVersion: 1.2-3\nArchitecture: amd64\n' > c/control
tar --owner=0 --group=0 --mtime=@1700000000 -C c -czf control.tar.gz ./control
python3 -I - <<'E2'
def m(name, data, size=None, end=b"`\n"):
    h = b"%-16s%-12d%-6d%-6d%-8s%-10d" % (name, 1700000000, 0, 0, b"100644", len(data) if size is None else size)
    return h + end + data + b"\n" * (len(data) & 1)
A = b"!<arch>\n"
ctl = open("control.tar.gz", "rb").read()
w = lambda n, b: open(n, "wb").write(b)
w("demo.deb", A + m(b"debian-binary", b"2.0\n") + m(b"control.tar.gz", ctl) + m(b"data.tar.xz", b"odd"))
long = b"a-name-longer-than-sixteen.o/\nanother-quite-long-name.o/\n"
w("gnu.a", A + m(b"/", b"\0\0\0\0") + m(b"//", long) + m(b"/0", b"one") + m(b"/30", b"two\n") + m(b"short.o/", b"3"))
w("bsd.a", A + m(b"#1/12", b"__.SYMDEF\0\0\0" + b"xx") + m(b"#1/20", b"a bsd name.o\0\0\0\0\0\0\0\0" + b"bytes"))
w("up.a", A + m(b"ok", b"fine") + m(b"../up", b"out"))
w("empty.a", A)
w("short.a", A + m(b"x", b"abc", size=5000))
w("cut.a", (A + m(b"x", b"abcd"))[:40])
w("end.a", A + m(b"x", b"abcd", end=b"??"))
w("off.a", A + m(b"/99", b"abcd"))
w("noname.a", A + m(b"", b"abcd"))
w("neg.a", A + m(b"x", b"abcd").replace(b"4         `", b"-4        `"))
w("bsdlong.a", A + m(b"#1/900", b"abcd"))
E2
for f in demo.deb gnu.a bsd.a empty.a; do
	echo "--- $f"
	archive open a "$f"
	echo "open $?"
	archive ls a | cut -f1,3,4
	archive close a
done
echo "--- a member's bytes"
archive open a gnu.a
archive cat a a-name-longer-than-sixteen.o; echo
archive cat a another-quite-long-name.o
archive close a
archive open a bsd.a
archive cat a "a bsd name.o"; echo
archive close a
echo "--- an archive in an archive"
archive open d demo.deb
archive open c /dev/archive/d/control.tar.gz
echo "open $?"
archive close d
while IFS=': ' read -r k v; do echo "$k is $v"; done < /dev/archive/c/control
archive close c
archive open c /dev/archive/d/control.tar.gz 2> /dev/null
echo "its outer one closed: $?"
echo "--- extract"
archive open a demo.deb
mkdir out
archive extract a out
echo "extract $?"
cmp out/control.tar.gz control.tar.gz && echo same
archive close a
archive open a up.a
archive extract a out 2> /dev/null
echo "a name that climbs: $?"
ls out up 2> /dev/null
archive close a
echo "--- damaged"
for f in short.a cut.a end.a off.a noname.a neg.a bsdlong.a; do
	archive open a "$f"
	echo "$f $?"
done 2>&1
archive list
cd /
rm -r "$t"
