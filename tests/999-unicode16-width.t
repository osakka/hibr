# A character Unicode 16.0 made wide -- the trigrams U+2630-2637, the
# monograms and digrams U+268A-268F, the hexagrams U+4DC0-4DFF -- is one
# cell in hibr's width table (Unicode 15.1, src/wtab.c) and two in a
# terminal that follows 16.0 (kitty 0.49), so a row drawing one goes a
# column off from that cell on. Two Control Panel icons were ☰, and on the
# owner's Mac their rows and the list's divider were shifted. None may be
# drawn by the desktop until hibr and every terminal agree.
cd "$(dirname "$0")/.." || exit 1
LC_ALL=C.UTF-8 grep -rnP '[\x{2630}-\x{2637}\x{268A}-\x{268F}\x{4DC0}-\x{4DFF}]' \
	--include='*.hibr' --include='*.json' programs/desktop | grep -v '/lang/'
echo "drawn by the desktop and widened by Unicode 16: $(LC_ALL=C.UTF-8 grep -rlP '[\x{2630}-\x{2637}\x{268A}-\x{268F}\x{4DC0}-\x{4DFF}]' --include='*.hibr' --include='*.json' programs/desktop | grep -vc '/lang/')"
# reads: programs/desktop
