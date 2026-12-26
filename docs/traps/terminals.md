
**A character of no width is not always an accent** (0.99.628). The width of a
control character is 0, and what has no width was joined to the character before
it, then sent with it: an `ESC ]52` inside a mail wrote the clipboard. What a
program is given to draw is anybody's text. `cn_ctl` in `mods/console/grid.c` is
the one place that says no; a new way of sending text on asks it, or `cn_plain`.
