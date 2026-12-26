# The Control Panel's switches that change how things look and answer, walked in
# one desktop: Appearance, Desktop, Mouse, Menu Bar, Screen Saver and Terminal;
# its own search; and that another desktop finds what was chosen.
"$HIBR" tests/show <<'E'
run pane appearance
# The shadows are each a setting of their own
row Windows
row Menus
row Button Shadow
row Dialog Buttons
click Menus
key enter
row Menus
row Windows
click Button Shadow
key enter
row Button Shadow
click Dialog Buttons
key right
row Dialog Buttons
click Slider Style
key right
row Slider Style
key right
row Slider Style

# Desktop, whose slider is drawn as just chosen
click ▣ Desktop
row Redraw Skip
row Disk Icons
click Icons
key enter
row Icons

click ◎ Mouse
click Titlebar Click
row Titlebar Click
key right
row Titlebar Click

# The menu bar: its items further apart, and another picture for the notices
click ≣ Menu Bar
row Bar Shadow
click Bar Shadow
key enter
row Bar Shadow
row Bold Menu Titles
row Spacing
click Spacing
key right
row Spacing
row Notification Icon
click Notification Icon
key right
row Notification Icon
row 🔔

click ◌ Screen Saver
row Start After
row Preview

# How on and off are drawn follows the colours until it is chosen
click ◐ Appearance
row Checkboxes
click Checkboxes
key right
row Checkboxes
click Colours
key enter
wait neon
click neon
gone paper
row Colours
click Checkboxes
key left
row Checkboxes
row Windows
# Pressed faster than it is drawn, each press counts
key right right right right
row Checkboxes
row Windows
key left
row Checkboxes
row Windows
key left left
row Checkboxes

# The search: panes by a row inside them, one row and what is around it, all
key /
type glyph
wait Appearance
gone ◎ Mouse
key escape
wait ◎ Mouse
gone /glyph
key /
type zzzx
wait Nothing found
key escape
wait ◎ Mouse
key /
type tree s
key enter
wait Tree Style
wait Show all of Appearance
gone Tree Rules
click Tree Style
key right
row Tree Style
click Show all of Appearance
key enter
wait Tree Rules
gone Show all of
slow

# Another desktop finds it all as it was left
run pane appearance
row Menus
row Button Shadow
row Dialog Buttons
row Slider Style
row Colours
saved DT_ICONS
saved DT_DBLACTION
E
# reads: programs/desktop/control-panel programs/desktop/system programs/desktop/themes programs/desktop/colours
