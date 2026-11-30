# Sessions that outlive their terminal. Recorded: none of it is bash's.
#
# Everything happens under a TMPDIR of its own, so the test cannot see or
# disturb a session anyone is really using. A terminal attaching is played by
# the pty module, which runs a hibr on a pty of its own and types into it --
# and closing that pty is exactly what a logout does to a client.

mod load ./build/mods/pty.so
mod load ./build/mods/term.so
mod load ./build/mods/hold.so
H=$PWD/build/hibr
M=$PWD/build/mods
export HIBR_RC=/dev/null
# Under /tmp whatever the caller's TMPDIR is: a session's socket path must
# fit sun_path's 108 bytes, and hold refuses a longer one, which a scratch
# TMPDIR deep in a caller's folders made it do for every session here, each
# check then waiting out its own bound (Gitea #620).
export TMPDIR=$(mktemp -d /tmp/hibr-hold.XXXXXX)
L="mod load $M/pty.so; mod load $M/term.so; mod load $M/hold.so"

# What a client printed, without the escapes and the prompt noise. A row
# change moves the cursor with a jump to column 1 rather than a newline --
# \e[<row>;1H -- so that exact escape is turned into one before anything
# else, or a whole frame would arrive as a single unmatchable line. Once
# there is a diff and not just a full repaint, a jump to any *other*
# column is real too -- an unchanged gap skipped rather than resent -- and
# has to become a space, not vanish with the rest of the escapes: dropping
# it silently glues whatever comes after straight onto whatever came
# before, with no separator at all ("30 180" arriving as two writes
# joined by a mid-row goto becomes "30180", not "30 180"). Each row is
# also padded to the full width with blanks on a full repaint (a real
# frame, not the program's own bytes), trimmed here for the same reason a
# real terminal's trailing blanks are not part of what a line says.
# uniq at the end because a settled frame can still repeat unchanged
# content the diff already sent once, across more than one poll; what
# matters here is that it showed up, not how many times.
# Since Gitea #353 a row is also reached by a move down and a carriage
# return, and a column by CHA, so those break and space the same way.
seen() {
  local o
  o := pty drain "$1" "${2:-1500}"
  sclean "$o"
}

# What a client prints as it comes back, read until it has come: a fixed
# window was a bet on how fast a loaded machine gets to it. Bounded, so one
# that never comes back still fails.
seenback() {
  local o= p i
  for i in 1 2 3 4 5 6 7 8 9 10; do
    p := pty drain "$1" 1500
    o+=$p
    [[ $o == *"back rc="* ]] && break
  done
  sclean "$o"
}

sclean() {
  printf '%s' "$1" | tr '\r' '\n' |
    sed 's/\x1b\[[0-9]*;1H/\n/g; s/\x1b\[[0-9]*;[0-9]*H/ /g;
         s/\x1b\[[0-9]*B/\n/g; s/\x1b\[[0-9]*G/ /g;
         s/\x1b\[[0-9;?]*[a-zA-Z]//g; s/\x1b>//g' |
    sed 's/[[:space:]]*$//' |
    grep -x 'v=[0-9]*\|.*\[[a-z0-9]*[: ][^]]*\]\|back rc=[0-9]*' |
    sed 's/^.*\(\[[a-z0-9]*[: ]\)/\1/' | uniq
}

# A session's line in hold list, without its pid.
state() {
  hold list | awk -v n="$1" '$1 == n { print $1, $2 }'
}

# What `stty size` printed, without prompt noise. Same row-jump-to-newline
# and trailing-padding fixes as seen(), and for the same reasons.
wsz() {
  local o
  o := pty drain "$1" "${2:-1500}"
  printf '%s' "$o" | tr '\r' '\n' |
    sed 's/\x1b\[[0-9]*;1H/\n/g; s/\x1b\[[0-9]*;[0-9]*H/ /g;
         s/\x1b\[[0-9]*B/\n/g; s/\x1b\[[0-9]*G/ /g;
         s/\x1b\[[0-9;?]*[a-zA-Z]//g; s/\x1b>//g' |
    sed 's/[[:space:]]*$//' |
    grep -x '[0-9]* [0-9]*' | uniq
}

# Wait until session $1 lists ${2:-1} attached clients -- what a fixed
# sleep after spawning a client used to guess at. A client that has not
# attached yet reads what is typed at it itself: under a loaded gate the
# held shell then never saw `v=5`, ctrl-\ never reached hold, and the
# detach line and `back rc=0` were missing, one run in six (Gitea #283).
# Bounded, so a client that never attaches fails the recording rather than
# hanging it.
attached() {
  local n=0 k
  while [ $n -lt 200 ]; do
    k=$(hold clients "$1" 2>/dev/null | grep -c .)
    [ "$k" -ge "${2:-1}" ] && return 0
    sleep 0.05
    n=$((n + 1))
  done
  return 1
}

# And until it lists none: a client let go with ctrl-\ is gone a moment
# later, and the next one's count must not include it.
unattached() {
  local n=0
  while [ $n -lt 200 ]; do
    hold clients "$1" 2>/dev/null | grep -q . || return 0
    sleep 0.05
    n=$((n + 1))
  done
  return 1
}

echo "--- a session starts detached and is listed"
hold new -d t1 /bin/sh -c 'sleep 120'
echo "new: $?"
state t1

echo "--- names and duplicates are refused"
hold new -d ../up /bin/sh 2>/dev/null; echo "a name with a slash: $?"
hold new -d t1 /bin/sh 2>/dev/null; echo "a name in use: $?"
hold attach nosuch 2>/dev/null < /dev/null; echo "attach to nothing: $?"

echo "--- attach, detach with ctrl-\\, and the shell is still there"
hold new -d t2 $H
c := pty spawn $H -c "$L; hold attach t2; echo \"back rc=\$?\""
attached t2
pty write $c 'v=5
'
sleep 0.4
pty write $c $'\x1c'
seen $c
pty close $c
state t2

echo "--- the terminal going away detaches it, as a logout does"
c := pty spawn $H -c "$L; hold attach t2; echo \"back rc=\$?\""
attached t2
pty close $c
sleep 0.3
state t2

echo "--- attached again, from a new terminal, everything is as it was"
c := pty spawn $H -c "$L; hold attach t2; echo \"back rc=\$?\""
attached t2
pty write $c 'echo "v=$v"
'
sleep 0.4
pty write $c 'exit 3
'
seen $c
pty close $c
state t2
echo "gone from the list: $(hold list | grep -c '^t2 ')"

echo "--- hold detach, from outside"
hold new -d t3 $H
c := pty spawn $H -c "$L; hold attach t3; echo \"back rc=\$?\""
attached t3
hold detach t3; echo "detach: $?"
seenback $c
pty close $c

echo "--- a second attach takes over from the first"
a := pty spawn $H -c "$L; hold attach t3; echo \"back rc=\$?\""
attached t3
b := pty spawn $H -c "$L; hold attach t3; echo \"back rc=\$?\""
sleep 0.6
seen $a
state t3
pty close $b
pty close $a

echo "--- -m joins alongside a client instead of taking over from it"
hold new -d t5 $H
a := pty spawn $H -c "$L; hold attach t5; echo \"back rc=\$?\""
attached t5
b := pty spawn $H -c "$L; hold attach -m t5; echo \"back rc=\$?\""
attached t5 2
pty write $a 'echo "v=9"
'
sleep 0.4
echo "a sees the real output:"; seen $a
echo "b sees it too, mirrored, though it typed nothing:"; seen $b
pty write $a $'\x1c'
sleep 0.3
echo "a is gone, b is not:"; state t5
pty write $b $'\x1c'
sleep 0.3
echo "now both are:"; state t5
pty close $b
pty close $a

echo "--- viewport offsets: the pty is sized to the union of all attached"
hold new -d t6 $H
a := pty spawn -r 24 -c 80 $H -c "$L; hold attach t6; echo \"back rc=\$?\""
attached t6
echo "a solo plain attach: the pty matches its own size"
pty write $a 'stty size
'
sleep 0.4
# tail -1: several settled frames can repeat the same reading before the
# session moves on (no diffing yet, see render.c's own note); the last one
# in the window is enough to know the size, without depending on how many
# times it happened to be redrawn first.
wsz $a | tail -1
pty write $a $'\x1c'
unattached t6

b := pty spawn -r 24 -c 80 $H -c "$L; hold attach -m t6; echo \"back rc=\$?\""
attached t6
c := pty spawn -r 30 -c 100 $H -c "$L; hold attach -m t6 0 80; echo \"back rc=\$?\""
attached t6 2
echo "a 24x80 client at 0,0 and a 30x100 client at 0,80: union is 30x180"
pty write $b 'stty size
'
sleep 0.4
wsz $b | tail -1
hold kill t6
pty close $b
pty close $c

echo "--- each attached client sees only its own rectangle of the union"
hold new -d t7 $H
a := pty spawn -r 10 -c 40 $H -c "$L; hold attach t7; echo \"back rc=\$?\""
attached t7
b := pty spawn -r 10 -c 40 $H -c "$L; hold attach -m t7 0 40; echo \"back rc=\$?\""
attached t7 2
# 40 spaces then a marker built from two halves, so the marker itself never
# appears in the typed line's own echo -- only in the program's real output,
# which lands at column 40: inside b's own rectangle, outside a's.
pty write $a $'x=MA; y=RK; printf "%40s%s%s\\n" "" "$x" "$y"\n'
sleep 0.8
oa := pty drain $a 1500
ob := pty drain $b 1500
echo "a (columns 0-39) sees the marker: $(printf '%s' "$oa" | grep -c MARK)"
echo "b (columns 40-79) sees the marker: $(printf '%s' "$ob" | grep -c MARK)"
hold kill t7
pty close $a
pty close $b

echo "--- a settled frame is a diff: only what changed, resent in full only"
echo "--- on the first attach or a resize, not on every frame after that"
# Thresholds throughout, never the exact byte count: it depends on the
# prompt's own length (this checkout's own path is part of it, and so is
# wherever it happens to be cloned), which varies the digit count of the
# cursor position a frame ends with. The point being proven -- a full
# repaint is hundreds of bytes and a settled diff is not -- holds
# regardless of exactly how many.
hold new -d t12 $H
a := pty spawn -r 24 -c 80 $H -c "$L; hold attach t12; echo \"back rc=\$?\""
attached t12
o1 := pty drain $a 1500
# A full repaint clears the screen first, and a diff never does. It was told
# by its size, hundreds of bytes; since Gitea #353 a nearly blank screen's
# full repaint is an erase a row, a few dozen, so the clear is the mark.
full() { case $1 in *$'\e[2J'*) echo 1 ;; *) echo 0 ;; esac; }
echo "first frame, a full repaint: $(full "$o1")"
pty write $a 'x'
sleep 0.4
o2 := pty drain $a 1500
echo "one keystroke's own echo is a small diff: $(( ${#o2} < 100 ? 1 : 0 ))"
pty resize $a 30 100
sleep 0.4
pty drain $a 1500 > /dev/null
# The resize alone proves nothing by itself: an idle shell, like real bash,
# does not redraw just because its window changed size, so there is no
# frame at all to inspect yet -- only once it next writes anything does
# whether that write was a diff or a full repaint become observable.
pty write $a 'y'
sleep 0.4
o3 := pty drain $a 1500
echo "a resize invalidates it, full repaint again: $(full "$o3")"
hold kill t12
pty close $a

echo "--- mode state (alt screen here) is sent on change, not every frame"
hold new -d t9 $H
a := pty spawn $H -c "$L; hold attach t9; echo \"back rc=\$?\""
attached t9
pty write $a $'printf "\\033[?1049h"\n'
sleep 0.6
o1 := pty drain $a 1500
echo "alt screen entered reaches the client: $(printf '%s' "$o1" | cat -v | grep -Fc '^[[?1049h')"
pty write $a 'printf "still here"
'
sleep 0.6
o2 := pty drain $a 1500
echo "not resent once nothing changed: $(printf '%s' "$o2" | cat -v | grep -Fc '^[[?1049h')"
hold kill t9
pty close $a

echo "--- a just-attached client is rendered at once, program or no program"
# cat -v is the vehicle on purpose: unlike a shell, it never reacts to its
# own SIGWINCH, so a client attaching to it gets nothing at all unless hold
# itself sends a first frame rather than waiting on the program to redraw.
hold new -d t10 /bin/sh -c 'stty raw -echo; printf "\033[?1002h\033[?1006h"; cat -v'
a := pty spawn -r 5 -c 100 $H -c "$L; hold attach t10; echo \"back rc=\$?\""
attached t10
b := pty spawn -r 5 -c 60 $H -c "$L; hold attach -m t10 0 40; echo \"back rc=\$?\""
attached t10 2
ob1 := pty drain $b 1500
echo "b got its mode escapes immediately, unprompted: $(printf '%s' "$ob1" | cat -v | grep -Fc '^[[?1006h')"

echo "--- a client's own mouse report is translated by its offset"
# The held program echoes raw bytes back (cat -v); its own cursor starts at
# column 0, so client a, at offset 0, is what shows what the program itself
# received. Client b, at column offset 40, is the one clicking, at its own
# local column 5 -- the program has to see column 45, not 5.
pty write $b $'\033[<0;5;3M'
sleep 1.0
oa := pty drain $a 2000
echo "b's local column 5 reaches the program as column 45: $(printf '%s' "$oa" | cat -v | grep -Fc '^[[<0;45;3M')"
hold kill t10
pty close $a
pty close $b

echo "--- re-encoded to legacy for a program that never asked for SGR"
# Same shape, but the program only enables 1000 (the "old encoding" case
# 760-term.t also covers) -- b's own terminal is still told to use SGR
# (that is what mtrans can parse), but the program has to receive what it
# actually asked for: legacy X10, \e[M + three raw bytes, button+32,
# column+32, row+32. 'M' is 0x4D = 77 = 45+32; '#' is 0x23 = 35 = 3+32.
hold new -d t11 /bin/sh -c 'stty raw -echo; printf "\033[?1000h"; cat -v'
a := pty spawn -r 5 -c 100 $H -c "$L; hold attach t11; echo \"back rc=\$?\""
attached t11
b := pty spawn -r 5 -c 60 $H -c "$L; hold attach -m t11 0 40; echo \"back rc=\$?\""
attached t11 2
pty write $b $'\033[<0;5;3M'
sleep 1.0
oa2 := pty drain $a 2000
# Strip hold's own escape sequences first (a real ESC byte, not the literal
# "^[" two characters the held cat -v prints for the mouse report's own
# ESC byte) -- diffing can skip an unchanged cell (here, the report's own
# button byte, a space that already matched an untouched part of the
# screen) and reach the changed ones after it through a goto instead of
# resending everything contiguously, so what actually lands on the client's
# real screen is what matters, not whether "M#" is still directly adjacent
# to the bytes before it in hold's own wire bytes.
echo "re-encoded to legacy, still at column 45: $(printf '%s' "$oa2" |
  sed 's/\x1b\[[0-9;?]*[a-zA-Z]//g; s/\x1b>//g' | grep -Fc 'M#')"
hold kill t11
pty close $a
pty close $b

echo "--- a held program's question to its terminal is answered"
# hold's emulator answers a cursor position request, a status request and a
# mode request itself, and until 0.99.303 every answer was dropped, since
# the emulator has no pty of its own -- a held program asking where its
# cursor was waited for ever.
hold new -d t12 /bin/sh -c "stty raw -echo; printf '\\033[3;5H\\033[6n'; dd bs=1 count=6 2>/dev/null > $TMPDIR/dsr; sleep 30"
a := pty spawn -r 5 -c 60 $H -c "$L; hold attach t12; echo \"back rc=\$?\""
attached t12
i=0; while [ $i -lt 30 ] && [ "$(wc -c < $TMPDIR/dsr 2>/dev/null)" != 6 ]; do sleep 0.1; i=$((i+1)); done
echo "the cursor's position came back: $(od -An -c $TMPDIR/dsr | tr -s ' ')"
hold kill t12
pty close $a

echo "--- an unnamed client gets client-<fd>; a named one keeps its own name"
hold new -d t13 /bin/sh -c 'sleep 120'
a := pty spawn -r 24 -c 80 $H -c "$L; hold attach t13; echo \"back rc=\$?\""
attached t13
echo "default name looks like client-N: $(hold clients t13 | grep -Ec '^client-[0-9]+ ')"
b := pty spawn -r 10 -c 40 $H -c "$L; hold attach -m -n second t13 0 80; echo \"back rc=\$?\""
attached t13 2
echo "named client keeps its own name: $(hold clients t13 | grep -c '^second ')"
echo "the first to attach is primary: $(hold clients t13 | awk '$1 ~ /^client-/ {print $NF}')"

echo "--- move repositions a named display"
hold move t13 second 0 100
echo "moved: $(hold clients t13 | grep second)"

echo "--- primary transfers to a named display"
hold primary t13 second
echo "primary now: $(hold clients t13 | awk '$1=="second"{print $NF}')"
echo "and the other stops being it: $(hold clients t13 | awk '$1 ~ /^client-/ {print $NF}')"

echo "--- drop detaches a named display and re-picks a primary"
hold drop t13 second
sleep 0.3
echo "gone from clients: $(hold clients t13 | grep -c second)"
echo "the remaining one is primary again: $(hold clients t13 | awk '$1 ~ /^client-/ {print $NF}')"

echo "--- a bad display name is an error, not a crash"
hold move t13 nosuch 0 0 2>/dev/null; echo "move nosuch: $?"
hold drop t13 nosuch 2>/dev/null; echo "drop nosuch: $?"
hold primary t13 nosuch 2>/dev/null; echo "primary nosuch: $?"

hold kill t13
pty close $a
pty close $b

echo "--- a program in a session knows which, and can detach itself"
hold new -d t4 /bin/sh -c 'echo "$HIBR_HOLD" > "$TMPDIR/where"; sleep 120'
sleep 0.3
case $(cat "$TMPDIR/where") in */hibr-hold-*/t4) echo "HIBR_HOLD names t4" ;; esac
( unset HIBR_HOLD; hold detach 2>/dev/null; echo "detach outside a session: $?" )

# A session's own server is the one process a Restart Desktop cannot
# replace: the restart re-execs the desktop *inside* it, so the emulator
# every client is rendered from keeps the modules it started with, however
# many times the desktop restarts (Gitea #198). `hold upgrade` re-execs the
# server itself and takes the session back -- the program on the pty keeps
# running, its pid does not change, the server's pid does not change (an
# exec keeps it), and what was on screen is still there.
#
# That the server's *modules* are the new ones is not checked here: it
# would mean replacing build/mods while the rest of the gate is loading
# from it. It is measured by hand instead, and the changelog records it.
# A display placed above or to the left of whoever is at hold's own
# origin needs a negative row or column to say so, and the control
# panel sends exactly that. The union was measured from 0,0 to the
# furthest edge any client reached, so such a client contributed
# nothing to it and its whole viewport read rows the emulator does
# not have: no wallpaper, no menus, and no window could be moved
# there. Measured live on the owner's own session as
# `client-6 -68 3 64 213 0` against a union of 64x216 (Gitea #257).
# The origin is normalised instead -- every client shifted together so
# the top-left of the arrangement is 0,0 -- which keeps what the
# person arranged and gives the program one screen big enough for it.
echo "--- a display above or left of the origin is taken into the union, not left outside it"
hold new -d t14 /bin/sh -c 'sleep 120'
a := pty spawn -r 24 -c 80 $H -c "$L; export HIBR_GFX=kitty; hold attach -n main t14; echo \"back rc=\$?\""
attached t14
b := pty spawn -r 10 -c 40 $H -c "$L; export HIBR_GFX=none; hold attach -m -n above t14; echo \"back rc=\$?\""
attached t14 2
# What each display's terminal said it draws -- here forced, so neither
# waits on a question a test pty cannot answer (Gitea #258). A client is
# listed as it joins and its answer follows on the same socket, so the
# answer is waited for rather than read at the first moment it can be.
i=0
while [ $i -lt 100 ]; do
	case "$(hold gfx t14)" in
	*unknown*) sleep 0.05 ;;
	*) break ;;
	esac
	i=$((i + 1))
done
echo "each display says what it draws: $(hold gfx t14 | sort | awk '{printf "%s %s ", $1, $2}')"
echo "nothing has moved anything yet: $(hold shift t14)"
hold move t14 above -10 -4
echo "nothing is left at a negative row or column: $(hold clients t14 | awk '$2 < 0 || $3 < 0' | wc -l)"
# A program drawing on the union has to know how far the ground moved
# under what it has already placed, and nothing else it can read says
# so: where the primary is changes by a whole display when somebody
# merely picks a different primary, and one display's own movement
# cannot be told from that display having been the one dragged.
echo "and it says how far it moved everything: $(hold shift t14)"
# And both survive the server being replaced. Normalising runs from
# hd_union, which runs when a client attaches, moves, drops or resizes
# -- an upgrade is none of those, so a session already in a negative
# arrangement kept it with the new code sitting there unreached. The
# counter is this process's, too, so without carrying it the upgraded
# server answers 0 to a program that was last told 10,4 and the
# program moves everything back by a shift that never came undone.
hold upgrade t14; echo "upgrade: $?"
sleep 1.2
echo "the arrangement came through: $(hold clients t14 | sort | awk '{printf "%s %s,%s ", $1, $2, $3}')"
echo "and so did how far it had moved: $(hold shift t14)"
echo "the arrangement is kept: $(hold clients t14 | sort | awk '{printf "%s %s,%s ", $1, $2, $3}')"
echo "and the union grew to hold it: $(hold list | awk '$1 == "t14" { print $4 }')"
# And what each display said, which decides what it is sent: dropped, a
# kitty display would come back unasked (Gitea #274).
echo "and so did what each display draws: $(hold gfx t14 | sort | awk '{printf "%s %s ", $1, $2}')"
hold kill t14
pty close $a
pty close $b

# A display that goes without being detached -- its terminal hung up, as a
# monitor's does when it sleeps under Blit -- and comes back under the same
# name lands where it was, so the windows it had are on it again; and a
# move is relative to the primary, so the same move sent again changes
# nothing. It came back beside everything, and the move sent again opened
# a strip no display showed, with those windows in it (Gitea #297).
echo "--- a display that hangs up and comes back by name lands where it was"
hold new -d t15 /bin/sh -c 'sleep 120'
a := pty spawn -r 24 -c 80 $H -c "$L; export HIBR_GFX=none; hold attach -n low t15; echo \"back rc=\$?\""
attached t15
b := pty spawn -r 10 -c 80 $H -c "$L; export HIBR_GFX=none; hold attach -m -n up t15 0 80; echo \"back rc=\$?\""
attached t15 2
hold move t15 up -10 0
sleep 0.3
echo "up above low: $(hold clients t15 | sort | awk '{printf "%s %s,%s %s ", $1, $2, $3, $NF}')shift $(hold shift t15)"
hold slot t15 up > /dev/null; echo "nothing to say while it is here: $?"
pty close $b
fewer() {
  local n=0
  while [ $n -lt 200 ]; do
    [ "$(hold clients "$1" 2>/dev/null | grep -c .)" -le "$2" ] && return 0
    sleep 0.05
    n=$((n + 1))
  done
  return 1
}
fewer t15 1
s := hold slot t15 up
echo "where up was: $s"
read -r sr sc _ <<< "$s"
b := pty spawn -r 10 -c 80 $H -c "$L; export HIBR_GFX=none; hold attach -m -n up t15 $sr $sc; echo \"back rc=\$?\""
attached t15 2
hold move t15 up -10 0
sleep 0.3
echo "back, and moved again: $(hold clients t15 | sort | awk '{printf "%s %s,%s %s ", $1, $2, $3, $NF}')shift $(hold shift t15)"
echo "--- the primary that hangs up takes it back when it returns"
pty close $a
fewer t15 1
echo "the other is primary meanwhile: $(hold clients t15 | awk '{printf "%s %s ", $1, $NF}')"
s := hold slot t15 low
read -r sr sc _ <<< "$s"
a := pty spawn -r 24 -c 80 $H -c "$L; export HIBR_GFX=none; hold attach -m -n low t15 $sr $sc; echo \"back rc=\$?\""
attached t15 2
echo "and low is again: $(hold clients t15 | sort | awk '{printf "%s %s,%s %s ", $1, $2, $3, $NF}')"
echo "--- a remembered place another display has taken is not offered"
pty close $b
fewer t15 1
c := pty spawn -r 10 -c 80 $H -c "$L; export HIBR_GFX=none; hold attach -m -n other t15 0 0; echo \"back rc=\$?\""
attached t15 2
hold slot t15 up > /dev/null; echo "up's place, now other's: $?"
hold kill t15
pty close $a
pty close $c
echo "--- a display that stood in for the primary does not take it from the real one later"
hold new -d t16 /bin/sh -c 'sleep 120'
a := pty spawn -r 24 -c 80 $H -c "$L; export HIBR_GFX=none; hold attach -n main t16; echo \"back rc=\$?\""
attached t16
b := pty spawn -r 10 -c 80 $H -c "$L; export HIBR_GFX=none; hold attach -m -n side t16 0 80; echo \"back rc=\$?\""
attached t16 2
pty close $a
fewer t16 1
echo "side stands in: $(hold clients t16 | awk '{printf "%s %s ", $1, $NF}')"
pty close $b
fewer t16 0
a := pty spawn -r 24 -c 80 $H -c "$L; export HIBR_GFX=none; hold attach -n main t16; echo \"back rc=\$?\""
attached t16
s := hold slot t16 side
read -r sr sc _ <<< "$s"
b := pty spawn -r 10 -c 80 $H -c "$L; export HIBR_GFX=none; hold attach -m -n side t16 $sr $sc; echo \"back rc=\$?\""
attached t16 2
echo "main keeps it: $(hold clients t16 | sort | awk '{printf "%s %s ", $1, $NF}')"
hold kill t16
pty close $a
pty close $b

echo "--- upgrade takes the session onto the hibr on disk now"
hold new -d t6 /bin/sh -c 'echo UPGRADE-MARKER; sleep 120'
sleep 0.5
prog=$(hold list | awk '$1 == "t6" { print $3 }')
srv=$(awk '/^PPid:/ { print $2 }' "/proc/$prog/status" 2> /dev/null)
hold upgrade t6; echo "upgrade: $?"
sleep 1.2
echo "still listed: $(hold list | grep -c '^t6 ')"
now=$(hold list | awk '$1 == "t6" { print $3 }')
[ "$now" = "$prog" ] && echo "the program is the same one"
[ "$(awk '/^PPid:/ { print $2 }' "/proc/$now/status" 2> /dev/null)" = "$srv" ] &&
	echo "and so is the server, which exec'd rather than restarted"
# What was on screen before the exec is still on screen after it: the
# emulator was written out and read back, which is the whole of what a
# client is rendered from.
# Read until the marker arrives rather than once after a pause: an
# attaching client first asks its own terminal what pictures it draws, and
# a test pty answers nothing, so the attach waits out that question's
# deadline first (Gitea #258).
c := pty spawn $H -c "$L; hold attach -m -n probe t6"
out=
for i in 1 2 3 4 5 6 7 8 9 10; do
	got := pty read $c 300
	out+=$got
	case $out in *UPGRADE-MARKER*) break ;; esac
done
case $out in *UPGRADE-MARKER*) echo "the screen came through the exec" ;;
	*) echo "the screen did not come through" ;; esac
pty close $c
hold kill t6 2> /dev/null

echo "--- kill ends it"
for n in t1 t3 t4 t5; do hold kill $n; echo "kill $n: $?"; done
sleep 0.3
echo "left: $(hold list | wc -l)"
hold kill t1 2>/dev/null; echo "kill again: $?"

echo "--- a socket path too long is refused at once, with a message"
long=$TMPDIR/$(printf 'd%.0s' $(seq 1 90))
mkdir -p "$long"
r=$(TMPDIR=$long timeout 10 "$H" -c "$L; hold new toolong sleep 30" 2>&1)
echo "status $?: $(echo "$r" | grep -o 'path too long for a socket')"
rm -rf "$TMPDIR"
