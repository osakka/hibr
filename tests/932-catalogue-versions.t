# A catalogue entry whose file changed has a new version: the packager refuses a
# file offered before with other bytes under the same one, and with it the whole
# release (0.99.630 was, over lang/ar). Held against what the last release had,
# which packaging/last says, so a tree with no history is checked as well.
export HIBR_MODPATH=${HIBR_MODPATH:-$PWD/build/mods}
"$HIBR" tools/lastrelease.hibr --check && echo "every changed entry has a version of its own"
# reads: packaging/catalogue packaging/last CHANGELOG.md programs catalogue
