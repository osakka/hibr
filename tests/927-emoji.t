# The emoji panel: opened by an app at a cell of its window (dt_emoji) and from
# Edit > Emoji in any window one writes in; searched, stepped, clicked, and
# what was chosen last shown first. Put away, it tells the app nothing.
"$HIBR" tests/show <<'E'
install tests/emojiapp/emojer.hibr
run emojer 32 100
row asked

# By keyboard: words are searched in any order, a wrong one finds nothing
click [top]
row Type to search
row Smileys
row grinning
type birth cak
row birthday cake
key backspace backspace backspace backspace
key x
row Nothing found
key enter
row Nothing found
key backspace
type  ca
row birthday cake
key enter
gone birthday cake
row asked

# The one chosen last is first now; arrows go over the headings
click [top]
row Last Used
row birthday cake
key down
row grinning face
key right right
row smiling eyes
key left
row big eyes
key up
row birthday cake
key tab tab tab
row Nature
row monkey face
key shift-tab shift-tab
row Smileys
key escape
gone Type to search
row asked

# By mouse, near the foot of the window, where it opens above the cell
click [low]
wait Type to search
wheel down Smileys
gone Last Used
click 🍇
row Food
click 🍊
gone Type to search
row asked

# A click outside puts it away and does nothing else
click [top]
wait Last Used
click asked
gone Last Used
row asked
saved DT_EMOJIUSED

# From the Edit menu into a text, the clipboard left alone
run stickies 30 100
type Tea 
click Edit
click Emoji
wait Last Used
type حب
wait smiling face with hearts
key escape
click Edit
click Emoji
type red hea
wait red heart
key enter
wait Tea ❤️
gone red heart
slow
E
