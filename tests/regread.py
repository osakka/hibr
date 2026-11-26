#!/usr/bin/env python3
"""What an installable declares, read and never run (ADR 0050, Decision 3:
dt_regread in programs/desktop/wm/apps.hibr), against what the same file
declares when it runs in a process of its own, for every installable in
this tree.

    python3 tests/regread.py

Each file is run once as its own process runs it -- the app runtime
sourced, its libraries loaded, the file read with DT_LOADING set -- with
every registration it makes written down as it makes it; and each is
loaded twice in a desktop of its own, with the platform's files as a
session loads them: once with those registrations made as written down,
and once read. What each adds to the registries -- the apps, the Control
Panel's panes, the strip's modules, the bar's items, the openers, the kept
settings and each one's value -- must be the same, and reading must run
nothing of the file: no function of its own defined, no line of its own
run. A registration whose words are not written out cannot be read; each
one is named (they are the entries' changes to make: tools/hostaudit.py)
and must be exactly the ones the parser says.
"""
import glob, json, os, re, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
from screen import check, report, tree
import appstate

HIBR = os.environ.get("HIBR", tree("build/hibr"))
MODS = os.environ.get("HIBR_TESTMODS", tree("build/mods"))
DESK = tree("programs/desktop")
PLAT = [f for f in appstate.platfiles() if not os.path.relpath(f, DESK).startswith(("wm/", "widgets/"))
        and os.path.basename(f) != "desktop.hibr"]
FILES = [f for f in appstate.installables() if f.startswith(DESK + os.sep)] + sorted(
    f for f in glob.glob(os.path.join(DESK, "lib", "*.hibr"))
    if any(re.match(r"^[A-Z]\w*_LIBDONE=1", l) for l in open(f, errors="replace")))
# Every installable in the tree writes its registrations out, so the suite
# brings one of its own that does not: a strip module whose width is worked
# out, which reading must name and not make.
FIXTURE = os.path.join(tempfile.mkdtemp(prefix="regread-fix-"), "fixture.hibr")
open(FIXTURE, "w").write('app fixture "A strip module whose width is worked out" 1.0\n'
                         'command -v cs_module > /dev/null && cs_module fixture Fixture $((1 + 2))\n'
                         'fn fixture_draw(int row, int col) {\n\tconsole put "$row" "$col" fix\n}\n')
FILES.append(FIXTURE)
# And one that registers from a function of its own, which only running can
# make: reading must leave it to its own process.
BYFN = os.path.join(os.path.dirname(FIXTURE), "byfn.hibr")
open(BYFN, "w").write('app byfn "Registers from a function of its own" 1.0\n'
                      'byfn_declare() {\n\tdt_opener byfn "By Function" "byfn" app byfn\n}\n'
                      'command -v dt_opener > /dev/null && byfn_declare\n')
FILES.append(BYFN)
# And an app and a pane whose icon names a glyph of Blit's by its id, with
# the text drawn where that glyph is not (dt_iconof).
ICONFIX = os.path.join(os.path.dirname(FIXTURE), "icx.hibr")
open(ICONFIX, "w").write('app icxapp "An icon named by its Blit id" 1.0\n'
                         'command -v dt_app > /dev/null && dt_app icxapp "Icon" 6 30 once "@wiretap-1-off:T"\n'
                         'command -v cp_pane > /dev/null && cp_pane icxpane "Icon" "@wiretap-1-off:T" app\n')
FILES.append(ICONFIX)
# The registries a registration writes, and whether each is a map.
REGS = "DT_APPS CP_PANES CS_MODS DT_BARI DT_BARIN DT_OPENERS DT_OVN DT_KEEPSTATE DT_APPACT DT_ATSTART DT_BARHOOKS".split()

# The registrations the desktop reads, asked of it (dt_regnames).
_o = subprocess.run([HIBR, "-c", '. "$1" 2> /dev/null; dt_regnames; printf "%s" "$DT_REGNAMES"', "x",
                     os.path.join(DESK, "desktop.hibr")], capture_output=True, text=True,
                    env=dict(os.environ, HIBR_MODPATH=MODS)).stdout
NAMES = json.loads(_o) if _o.startswith("[") else []

# One desktop, loaded as a session loads it, one file loaded the given way,
# and what the registries gained, as JSON; and whether the file ran.
# The file run as its own process runs it (runtime.hibr's zygote branch):
# the runtime sourced, which runs nothing of its own when sourced, the
# libraries the file calls loaded, then the file. Every registration the
# desktop reads is written down as the file makes it, with the value of
# each setting it keeps as it keeps it -- the process's own functions for
# them replaced, by this suite's script alone, by one that writes. A
# record not written is a file that ended its process as it was read.
PROC = r'''
DT_HERE=%(desk)s
. %(desk)s/runtime.hibr
declare -gA RR=()
RN=0
rr() {
	local i=1 a
	RR[$RN][0]=$1
	shift
	for a in "$@"; do RR[$RN][$i]=$a; i=$((i + 1)); done
	if [ "${RR[$RN][0]}" = dt_keep ]; then
		for a in "$@"; do [ -z "${!a+x}" ] || RR["v"]["$a"]=${!a}; done
	fi
	RN=$((RN + 1))
	return 0
}
for n in %(names)s; do eval "$n() { rr $n \"\$@\"; }"; done
unset n
RRF=$1 RRTO=$2
# Read with no arguments of this script's, as the runtime reads it.
set --
case $RRF in */lib/*) ;; *) DT_LOADING=lib dt_rtlibs "$RRF" > /dev/null 2>&1 ;; esac
DT_LOADING=$RRF . "$RRF" > /dev/null 2>&1
DT_LOADING=
json emit RR > "$RRTO"
'''

# One desktop, loaded as a session loads it, one file's registrations made
# the given way, and what the registries gained, as JSON; and whether the
# file ran.
BODY = r'''
DT_HERE=%(desk)s
. %(desk)s/desktop.hibr
for f in %(plat)s; do dt_platsrc "$f" > /dev/null 2>&1; done
# The libraries an app may source are the desktop's to load first, as a
# session's scan does; a library itself is loaded the way being compared.
case $1 in */lib/*) ;; *) dt_libs > /dev/null 2>&1 ;; esac
before=$(for v in %(regs)s; do [ -n "${!v@a}" ] && json emit "$v" 2> /dev/null; echo; done; printf '%%s\n' "${DT_KEEP[@]}")
fns0=$(declare -F | wc -l)
if [ "$2" = read ]; then
	dt_regread "$1" 2> regread.said > /dev/null
else
	declare -gA RR
	json parse RR < "$3"
	for ((i = 0; ${#RR[$i][@]} > 0; i++)); do
		w=()
		for ((j = 1; j < ${#RR[$i][@]}; j++)); do w+=("${RR[$i][$j]}"); done
		if [ "${RR[$i][0]}" = dt_keep ]; then
			for k in "${w[@]}"; do
				[ -n "${!k+x}" ] || [ -z "${RR["v"]["$k"]+x}" ] || declare -g "$k=${RR["v"]["$k"]}"
			done
		fi
		# Made the one way a registration is made from a file (ADR 0050):
		# as dt_regread makes each, the file being read -- here with the
		# words its own process made rather than the parser's.
		DT_REGREADING=$1 DT_LOADING=$1 "${RR[$i][0]}" "${w[@]}" > /dev/null 2>&1
	done
fi
for v in %(regs)s; do
	if [ -n "${!v@a}" ]; then json emit "$v" 2> /dev/null; else echo null; fi
	echo
done
echo "@KEEP"
for k in "${DT_KEEP[@]}"; do printf '%%s=%%s\n' "$k" "${!k-}"; done
echo "@FNS $(( $(declare -F | wc -l) - fns0 ))"
[ "$2" != read ] || grep -c "is not written out, so it cannot be read" regread.said
'''


def load(f, how, d):
    script = BODY % {"desk": DESK, "plat": " ".join("'%s'" % p for p in PLAT), "regs": " ".join(REGS)}
    # A file run may write where it keeps its things: in a folder of this
    # file's own, the same for every load, never the tree or the person's.
    env = dict(os.environ, HIBR_MODPATH=MODS, HOME=d, TMPDIR=d, XDG_CONFIG_HOME=d + "/config",
               XDG_STATE_HOME=d + "/state", XDG_DATA_HOME=d + "/data", XDG_CACHE_HOME=d + "/cache")
    args = [f, how]
    if how == "process":
        rec = os.path.join(d, "made.json")
        p = subprocess.run([HIBR, "-c", PROC % {"desk": DESK, "names": " ".join(NAMES)}, "x", f, rec],
                           capture_output=True, text=True, env=env, timeout=120, cwd=d)
        if not os.path.exists(rec):
            return ("no record: " + p.stderr[-300:], [], -1, 0)
        args.append(rec)
    p = subprocess.run([HIBR, "-c", script, "x"] + args, capture_output=True, text=True, env=env,
                       timeout=120, cwd=d)
    out = p.stdout
    regs, _, rest = out.partition("@KEEP\n")
    keep, _, fns = rest.partition("@FNS ")
    fl = fns.split()
    return regs, sorted(keep.splitlines()), int(fl[0]) if fl else -1, int(fl[1]) if len(fl) > 1 else 0


def running(f):
    """Whether the file makes a registration from inside a function of its
    own (Archives declares the kinds its tools read, which only running can
    tell): what the desktop cannot read, and leaves to the file's process."""
    names = NAMES
    env = dict(os.environ, HIBR_MODPATH=MODS)
    p = subprocess.run([HIBR, "-c", 'need inspect; inspect calls "$1" -j', "x", f], capture_output=True, text=True, env=env)
    return any(c.get("owner") and c["name"] in names for c in json.loads(p.stdout).get("calls", []))


def dynamic(f):
    """The file's top-level registrations whose words are not written out,
    as the parser reports them: (name, line)."""
    names = NAMES
    env = dict(os.environ, HIBR_MODPATH=MODS)
    p = subprocess.run([HIBR, "-c", 'need inspect; inspect calls "$1" --arguments "$2" -j', "x", f, json.dumps(names)],
                       capture_output=True, text=True, env=env)
    out = []
    for c in json.loads(p.stdout).get("calls", []):
        if not c.get("owner") and c["name"] in names and any(a["quote"] == "dynamic" for a in c.get("arguments", [])):
            out.append((c["name"], c["line"]))
    return out


def one(f):
    d = tempfile.mkdtemp(prefix="regread-")
    try:
        a, b = load(f, "process", d), load(f, "read", d)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    return f, a, b, dynamic(f), running(f)


with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as ex:
    res = list(ex.map(one, FILES))

same, differ, ran, unread, byrun = [], [], [], [], []
for f, a, b, dyn, run in res:
    rel = os.path.relpath(f, DESK)
    if b[2] != 0:
        ran.append((rel, b[2]))
    if dyn:
        unread.append((rel, dyn))
        continue
    if (a[0], a[1]) == (b[0], b[1]):
        same.append(rel)
    elif run:
        byrun.append(rel)
    else:
        differ.append((rel, [x for x in a[1] if x not in b[1]][:3], [x for x in b[1] if x not in a[1]][:3]))

print("%d installables: %d read the same as their process makes them, %d not written out" % (len(FILES), len(same), len(unread)))
for rel in byrun:
    print("  registers from a function of its own, left to its own process: %s" % rel)
for rel, dyn in unread:
    print("  not written out: %s %s" % (rel, ", ".join("%s line %d" % d for d in dyn)))
check("every installable in the tree registers the same read as its own process makes, registries and kept values alike",
      len(same) > 50 and not differ, differ[:6])
check("and reading runs nothing of the file -- no function of its own is defined -- while it makes "
      "every registration", not ran and len(same) > 50, (ran[:6], len(same)))
said = sorted(os.path.relpath(f, DESK) for f, a, b, dyn, run in res if b[3])
check("what reading says it cannot read is exactly what the parser says is not written out",
      said == sorted(r for r, _ in unread) == [os.path.relpath(FIXTURE, DESK)], (said, unread))
check("and what differs registers from a function of its own, which only its own process can run",
      byrun == [os.path.relpath(BYFN, DESK)], byrun)

# Archives' kinds, read and never run: each offered while a program that
# reads it is on the PATH (dt_openerneeds), worked out again on a rescan.
ARCPROBE = r'''
. %(desk)s/desktop.hibr
dt_regread %(desk)s/apps/archives.hibr 2> /dev/null
z=$PWD/x.zip
: > "$z"
said() {
	local v l=
	dt_openers "$z"
	dt_openverbs "$z"
	for v in "${DT_OVLIST[@]}"; do l+="${DT_OPENVERBS[$v]["label"]},"; done
	echo "${DT_OPENERS[archives]["types"]-}|${DT_OWLIST[*]}|$l"
}
said
/bin/ln -s "$2" "$1/unzip"
DT_OPENHAVE=()
dt_openneedset
said
dt_unload %(desk)s/apps/archives.hibr
said
dt_reinstate %(desk)s/apps/archives.hibr
said
'''
d = tempfile.mkdtemp(prefix="regread-arc-")
os.makedirs(d + "/bin")
for n in ("sh", "cat"):
    os.symlink(shutil.which(n), os.path.join(d, "bin", n))
p = subprocess.run([HIBR, "-c", ARCPROBE % {"desk": DESK}, "x", d + "/bin", shutil.which("unzip") or "/bin/true"],
                   capture_output=True, text=True, cwd=d, timeout=60,
                   env=dict(os.environ, HIBR_MODPATH=MODS, HOME=d, PATH=d + "/bin"))
arc = p.stdout.split("\n")
shutil.rmtree(d, ignore_errors=True)
check("Archives' openers are read: with no program on the PATH it offers the kinds the module reads, "
      "and for a zip only Compress",
      len(arc) > 1 and arc[0] == " tar tgz tar.gz |hvi|Compress,", (arc, p.stderr[-400:]))
check("and once unzip is on the PATH, a rescan offers Show Contents and Extract for a zip",
      len(arc) > 1 and arc[1] == " tar tgz tar.gz zip |archives hvi|Extract Here,Extract To...,Compress,",
      (arc, p.stderr[-400:]))
check("and a rescan that finds Archives gone takes every opener and verb of it away, and one that finds it "
      "back puts them back as they were",
      len(arc) > 3 and arc[2] == "|hvi|" and arc[3] == arc[1] and "|archives hvi|" in arc[3], (arc, p.stderr[-400:]))

# An icon written @ID:TEXT, read: the text under every glyph set but blit,
# Blit's glyph of that id under it, again whenever the set moves -- through
# the setting, and through the settings a desktop starts with, which load
# after the files have registered.
ICONPROBE = r'''
. %(desk)s/desktop.hibr
. %(desk)s/system/panel.hibr
dt_regread %(icx)s 2> /dev/null
said() { printf '%%s|%%s\n' "${DT_APPS[icxapp]["icon"]-}" "${CP_PANES[icxpane]["icon"]-}"; }
if [ "$1" = start ]; then
	said
	dt_load
	said
else
	said
	dt_set DT_GLYPHSET blit
	said
	dt_set DT_GLYPHSET unicode
	said
	dt_set DT_GLYPHSET blit
fi
'''
d = tempfile.mkdtemp(prefix="regread-icon-")
env = dict(os.environ, HIBR_MODPATH=MODS, HOME=d, XDG_CONFIG_HOME=d + "/config", XDG_STATE_HOME=d + "/state",
           DT_BLITCAT=d + "/no-catalogue.json")
icon = []
for how in ("set", "start"):
    p = subprocess.run([HIBR, "-c", ICONPROBE % {"desk": DESK, "icx": ICONFIX}, "x", how],
                       capture_output=True, text=True, cwd=d, timeout=60, env=env)
    icon += p.stdout.split("\n")[:-1]
shutil.rmtree(d, ignore_errors=True)
G = chr(0x1012CC)
check("an icon written @ID:TEXT is its text under the unicode set, for an app and a pane alike, "
      "Blit's glyph once the set is blit, and its text again after",
      icon[:3] == ["T|T", G + "|" + G, "T|T"], (icon, p.stderr[-400:]))
check("and a desktop whose settings say blit draws the glyph, though its files registered before they loaded",
      icon[3:] == ["T|T", G + "|" + G], (icon, p.stderr[-400:]))
# A bundle's members are one process (ADR 0050): the desktop's own rule
# (dt_rtpartfiles over the files its scans read) makes of this tree's
# installables exactly the processes tools/hostaudit.py's does, as GROUPS
# holds them -- and every member of one is started as the same process
# (dt_rvpartof), whichever of them is asked for first.
import hostaudit
JOINPROBE = r'''
. %(desk)s/desktop.hibr
DT_APPDIRS+=("$DT_HERE/apps"); dt_apps
DT_SYSDIRS+=("$DT_HERE/system"); dt_sysapps
DT_BARDIRS+=("$DT_HERE/menubar"); dt_menubar
CP_PANEDIRS+=("$DT_HERE/control-panel"); cp_panes
CS_MODDIRS+=("$DT_HERE/control-strip"); cs_modules
for f in "${!DT_RTREAD[@]}"; do
	e := dt_rtentof "$f" || continue
	m := dt_rtpartfiles "$f" || m=
	o := dt_rvpartof "$f" || o := dt_rvsrcapp "$f" || o=$f
	ms=
	while IFS= read -r g; do
		[ -n "$g" ] && [ -n "${DT_RTREAD["$g"]+x}" ] || continue
		g := dt_rtentof "$g" && ms+=" $g"
	done <<< "$m"
	printf '%%s|%%s|%%s\n' "$e" "$o" "$ms"
	while IFS= read -r g; do
		[ -z "$g" ] || { g := dt_rtentof "$g" && printf 'part|%%s\n' "$g"; }
	done <<< "${DT_RTPARTC["$f"]#-}"
done
'''
d = tempfile.mkdtemp(prefix="regread-join-")
p = subprocess.run([HIBR, "-c", JOINPROBE % {"desk": DESK}, "x"], capture_output=True, text=True, cwd=d, timeout=120,
                   env=dict(os.environ, HIBR_MODPATH=MODS, HOME=d, XDG_CONFIG_HOME=d + "/config",
                            XDG_STATE_HOME=d + "/state", XDG_CACHE_HOME=d + "/cache", XDG_DATA_HOME=d + "/data"))
shutil.rmtree(d, ignore_errors=True)
proc, mem, parts = {}, {}, set()
for l in p.stdout.splitlines():
    e, o, ms = (l.split("|", 2) + ["", ""])[:3]
    if e == "part":
        parts.add(o)
        continue
    proc[e] = o
    mem[e] = set(ms.split())
# A part is its declaring file's, folded into it as hostaudit folds it:
# what is left is who `# needs:` joins.
joined = sorted(set(tuple(sorted(({e} | m) - parts)) for e, m in mem.items() if e not in parts and m - parts))
bad = [g for g in joined if len(set(proc.get(e) for e in g)) != 1]
check("the desktop joins this tree's installables by `# needs:` into exactly the processes hostaudit does "
      "and GROUPS holds, every member of one started as the same process",
      proc and joined == hostaudit.groups(hostaudit.tree_entries()) == sorted(hostaudit.GROUPS["tree"]) and not bad,
      (joined, bad, p.stderr[-600:]))
shutil.rmtree(os.path.dirname(FIXTURE), ignore_errors=True)
report(10)
