# Adding hibr's repositories to a machine

One file for each repository, holding exactly the commands a machine runs
once to add it: no install line, no words. They are the one home of those
commands. Each publishing script puts its file into its repository as
`setup.txt`, where hibr-distributor's page reads it; the README and the
tutorial show the same lines, and `tests/532-setup.t` fails when either
differs, or when a key in `packaging/hibr-apps.gpg` is missing from the Arch
one, which names them.

`NAME.repair.txt` is what a machine that has the repository runs when its
updates are refused because of a key it does not know, its `repair.txt`.
