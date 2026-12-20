# dt_alone's covered list (Gitea #667): a window wholly inside a window above
# it in the stacking order is covered; a partial overlap, the top window and
# the larger of two are not; and it is worked out again when a window moves.
declare -gA DT
fn dt_share(...names) { return 0; }
. programs/desktop/wm/draw.hibr > /dev/null
fn console(...a) { return 0; }
fn dt_win_set(id, row, col, h, w) {
	DT["$id"]["row"]=$row
	DT["$id"]["col"]=$col
	DT["$id"]["h"]=$h
	DT["$id"]["w"]=$w
}
dt_win_set 1 5 5 4 10
dt_win_set 2 3 3 12 30
dt_alone 1 2 > /dev/null
echo "small under large: [$DT_COVERED]"
dt_alone 2 1 > /dev/null
echo "small on top of large: [$DT_COVERED]"
dt_win_set 3 5 12 4 20
dt_alone 1 3 > /dev/null
echo "partial overlap: [$DT_COVERED]"
dt_alone 1 2 3 > /dev/null
echo "three windows: [$DT_COVERED]"
dt_alone 1 2 > /dev/null
dt_win_set 1 40 40 4 10
dt_alone 1 2 > /dev/null
echo "after the small one moves clear: [$DT_COVERED]"
dt_win_set 1 5 5 4 10
dt_alone 1 2 > /dev/null
echo "after it moves back: [$DT_COVERED]"
dt_alone 2 > /dev/null
echo "a window left out of the list (hidden) covers nothing: [$DT_COVERED]"
