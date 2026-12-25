# tests/show: an app driven by steps on standard input, and read back.
printf '%s\n' '# seven and five' 'run calc 20 70' 'key 7 + 5 enter' 'wait 12' 'click 8' 'type 1' 'wait 81' \
	'click nowhere' 'nonsense' end screen | "$HIBR" tests/show
echo "exit $?"
