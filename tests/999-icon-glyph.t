# An icon written @NAME is the desktop's own glyph of that name, which every
# glyph set draws its own way, worked out as the set is chosen (dt_iconof);
# @ID:TEXT stays Blit's glyph or the text, and any other icon is itself.
# The Menu Bar and Applications Menu panes' icon is @menu.
cd "$(dirname "$0")/.." || exit 1
declare -gA GL BG
DT_BLITCAT=/nonexistent
DT_HERE=$PWD/programs/desktop
. programs/desktop/wm/glyphs.hibr
for s in unicode ascii nerd blit; do
	DT_GLYPHSET=$s
	dt_glyphs "$s"
	i := dt_iconof "@menu"
	printf '%s U+%04X width %s\n' "$s" "'$i" "$(str width "$i")"
done
DT_GLYPHSET=unicode
dt_glyphs unicode
i := dt_iconof "@wiretap-1-off:T"; echo "a Blit id outside the blit set: $i"
i := dt_iconof "@nosuchglyph"; echo "an unknown name: [$i]"
i := dt_iconof "$(printf '\342\227\217')"; echo "a plain icon: $i"
