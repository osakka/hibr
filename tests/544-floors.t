# tools/floors.hibr: the oldest hibr an entry works with is the newest release among the desktop's functions it and its parts call, or a later argument it passes
d=$(mktemp -d)
mkdir -p "$d/tools" "$d/programs/desktop" "$d/b/apps/Games" "$d/b/control-panel" "$d/b/themes"
cp tools/floors.hibr "$d/tools/"
printf '# class\tfunction\n%s\n' $'told\tdt_old\tf\t1\t1\ttold\t-\tdt_old()\t-\t-' > "$d/programs/desktop/interface.tsv"
printf '%s\n' $'told\tdt_new\tf\t1\t1\ttold\t-\tdt_new()\t0.99.9\t-' $'told\tdt_arg\tf\t1\t1\ttold\t-\tdt_arg(a, b = "")\t0.99.2\t2@0.99.10' >> "$d/programs/desktop/interface.tsv"
echo 'dt_old' > "$d/b/apps/old.hibr"
echo 'dt_new' > "$d/b/apps/Games/new.hibr"
echo 'dt_arg one' > "$d/b/apps/one.hibr"
echo 'dt_arg one "two words"' > "$d/b/apps/two.hibr"
printf '# part: control-panel/pane.hibr\ndt_arg one\n' > "$d/b/apps/whole.hibr"
echo 'dt_new; dt_old' > "$d/b/control-panel/pane.hibr"
printf '# platform: the desktop own\ndt_new\n' > "$d/b/apps/own.hibr"
HIBR_MODPATH=$PWD/build/mods "$HIBR" "$d/tools/floors.hibr" "$d/b" | sort
rm -rf "$d"
