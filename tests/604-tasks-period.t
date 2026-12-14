# Task Manager's scan period (Gitea #667): the Control Panel's period while
# the window is focused and uncovered, five times it otherwise; and a graph's
# history is by the clock, one sample for each TK_SCANMS a scan stands for.
DT_HERE=programs/desktop
. programs/desktop/system/tasks.hibr > /dev/null
fn sy_cpupct(x) { ret 40; }
fn sy_mempct() { ret 60; }
TK_SCANMS=1000
DT_FOCUS=3
DT_COVERED=
p := tasks_period 3
echo "focused, uncovered: $p"
DT_COVERED=" 3 "
p := tasks_period 3
echo "focused, covered: $p"
DT_COVERED=
p := tasks_period 4
echo "not focused: $p"
TK_SCANMS=2000
p := tasks_period 3
echo "period follows the setting: $p"
TK_SCANMS=1000
tasks_sysstat 5
echo "one scan, one sample: ${TK[5]["cpuhn"]}"
tasks_sysstat 5 5
echo "a scan five periods on, five samples: ${TK[5]["cpuhn"]} ${TK[5]["memhn"]}"
tasks_sysstat 5 500
echo "the history stays within its maximum: ${TK[5]["cpuhn"]}"
