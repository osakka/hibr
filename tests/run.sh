#!/bin/sh
# Run every tests/*.t. A test with a matching .expected file is compared
# against that recording (stdout, stderr and exit status), because its
# behaviour is deliberately ours. Every other test is compared against a
# reference shell, stdout and exit status only, since error wording differs.

here=$(cd "$(dirname "$0")" && pwd)
root=$(dirname "$here")
cd "$root" || exit 1

HIBR=${HIBR:-./build/hibr}
REF=${REF:-bash}
case $HIBR in
/*) SH_ABS=$HIBR ;;
*) SH_ABS=$PWD/$HIBR ;;
esac
verbose=0
filter=

for a in "$@"; do
	case $a in
	-v) verbose=1 ;;
	-h|--help)
		echo "usage: tests/run.sh [-v] [name-prefix]"
		echo "  HIBR=path   shell under test   (default ./build/hibr)"
		echo "  REF=path   reference shell    (default bash)"
		exit 0
		;;
	*) filter=$a ;;
	esac
done

# One locale for every run: bash, awk and the tests count characters, and
# under LANG=C, as a shell started by a service has, five of them count bytes.
case $(locale charmap 2>/dev/null) in
UTF-8|utf8) ;;
*) LC_ALL=C.UTF-8; export LC_ALL ;;
esac

if [ ! -x "$HIBR" ]; then
	echo "no shell at $HIBR -- run make first" >&2
	exit 1
fi

# A folder of its own to find data in. Since 0.99.191 a non-root shell
# searches `$XDG_DATA_HOME/hibr/mods` for modules, so without this every
# test would search whatever the person running it has installed -- the
# same reason tests/screen.py gives each pty session its own. It is made
# empty and left empty: a test that wants something there makes it.
HIBR_TESTDATA=${TMPDIR:-/tmp}/hibr-testdata-$$
rm -rf "$HIBR_TESTDATA"
mkdir -p "$HIBR_TESTDATA" || exit 1
XDG_DATA_HOME=$HIBR_TESTDATA
export XDG_DATA_HOME
# A desktop a test looks at is judged as tests/screen.py has it: by the
# processor it used and twice the mark. By the clock, a container whose
# share of the processor is used up stands still for what is no fault.
DT_HOLDBY=cpu DT_HOLDMS=300
export DT_HOLDBY DT_HOLDMS

# And none of the shell's own variables from whoever started this: a test
# that wants a module path, an autoload mode, a held session or a system
# scope sets its own, and one inherited makes a module that should be gone
# be found -- `HIBR_MODPATH=build/mods` in the starting shell fails
# 090-module and 450-drop exactly as one gate did (Gitea #253).
unset HIBR_MODPATH HIBR_MODULES HIBR_HOLD HIBR_SYSDIR
trap 'rm -rf "$HIBR_TESTDATA"' EXIT INT TERM

pass=0
fail=0
skip=0
failed=

for t in "$here"/*.t; do
	name=$(basename "$t" .t)
	if [ -n "$filter" ]; then
		case $name in
		$filter*) ;;
		*) continue ;;
		esac
	fi
	# RUNSKIP names tests to leave out, for a second run beside the first
	# that must not repeat what writes into the tree (asan.py's leak pass
	# and 541-ships' make install, Gitea #380/#381).
	case " ${RUNSKIP:-} " in
	*" $name "*)
		skip=$((skip + 1))
		printf 'SKIP %s (RUNSKIP)\n' "$name"
		continue
		;;
	esac
	exp="$here/$name.expected"
	if [ -f "$exp" ]; then
		got=$(SH="$SH_ABS" "$HIBR" "$t" 2>&1)
		grc=$?
		# 77 is a test saying this machine cannot run it, its reason on
		# a line of its own beginning "skip: " (Gitea #80)
		if [ "$grc" = 77 ]; then
			skip=$((skip + 1))
			printf 'SKIP %s (%s)\n' "$name" "$(printf '%s\n' "$got" | sed -n 's/^skip: //p' | head -1)"
			continue
		fi
		want=$(sed -n '2,$p' "$exp")
		wrc=$(sed -n '1p' "$exp")
		mode=recorded
	else
		if ! command -v "$REF" >/dev/null 2>&1; then
			skip=$((skip + 1))
			printf 'SKIP %s (no %s)\n' "$name" "$REF"
			continue
		fi
		got=$(SH="$SH_ABS" "$HIBR" "$t" 2>/dev/null)
		grc=$?
		want=$(SH="$REF" "$REF" "$t" 2>/dev/null)
		wrc=$?
		mode=$REF
	fi
	if [ "$got" = "$want" ] && [ "$grc" = "$wrc" ]; then
		pass=$((pass + 1))
		[ "$verbose" = 1 ] && printf 'ok   %-18s (%s)\n' "$name" "$mode"
	else
		fail=$((fail + 1))
		failed="$failed $name"
		printf 'FAIL %-18s (%s)\n' "$name" "$mode"
		printf '  exit: got %s want %s\n' "$grc" "$wrc"
		mkdir -p build/run-diff
		printf '%s\n' "$want" > "build/run-diff/want-$name"
		printf '%s\n' "$got" > "build/run-diff/got-$name"
		diff -u "build/run-diff/want-$name" "build/run-diff/got-$name" |
			sed -n '3,20p' | sed 's/^/  /'
	fi
done

printf '\n%d passed, %d failed' "$pass" "$fail"
[ "$skip" -gt 0 ] && printf ', %d skipped' "$skip"
printf '\n'
[ "$fail" -gt 0 ] && printf 'failed:%s\n' "$failed"
[ "$fail" -gt 0 ] && exit 1
exit 0
