# packaging/catalogue names each of this tree's files the packager publishes in the catalogue, and no other
python3 tools/catalogue.py --check
# and what has its only home in catalogue/ parses
bad=0
for f in catalogue/**/*.hibr; do "$HIBR" -n "$f" 2> /dev/null || { echo "$f does not parse"; bad=1; }; done
echo "parse $bad"
# reads: programs/desktop
