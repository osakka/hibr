# An app that works on with its window closed: its process stays for its ticker
# and ends once that is taken off (dt_untick), its item on the bar with it
# (dt_baridrop), and no window is left; with a
# desktop it starts only when its setting says so.
"$HIBR" tests/show <<'E'
install tests/bgapp/worker.hibr
# Called as the desktop starts, its setting off: it runs, and with no work it ends
run calc 24 80
wait Calculator
start worker ./build/hibr tests/bgapp/called.hibr
ended worker

run worker 24 80
row background
apps
click File
click Work On
row background: 1
key alt-w
gone background
ticks
apps

# Another desktop, the setting on: at work with no window
run calc 24 80
wait Calculator
wait busy
ticks

# Exit: the window and the work gone, the process with them
run worker 24 80
row background: 1
ticks
click File
click Exit
gone background
ended worker
gone busy
E
