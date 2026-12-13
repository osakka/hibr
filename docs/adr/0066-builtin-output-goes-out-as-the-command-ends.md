# 0066 — A builtin's output goes out as the command ends, and `autoflush` says so

Status: accepted (Gitea #712, the owner's decision of 2026-12-13, built for
0.99.601)

## Context

hibr's builtins print through C's stdio. When standard output is a pipe or
a file, stdio holds what they print in a buffer and writes it out when the
buffer fills, the shell forks or the shell exits. So a loop that relays
lines -- `producer | while read -r l; do echo "x $l"; done` -- held every
line until its producer ended, because nothing in the loop forked and
`read` waited with the buffer full. bash writes each builtin's output as it
is made, so the same loop is live there. Odin found it in a service that
prefixes the lines of fifty runners with their names, and had to run that
service in bash.

The owner asked for the behaviour to be configured rather than assumed, as
Perl's `$|` is: "shouldnt that be a configurable for hibr? like buffering
and no buffering in perl? so that the required behaviour is configured
rather than assumed?"

## Decision

1. **One option, `autoflush`**, in the one options table (ADR 0017):
   `set -o autoflush`, `shopt -s autoflush`, and their `+o`/`-u` forms.
2. **On by default.** Whatever a builtin printed to standard output goes out
   as that builtin ends, so a relay is live, as in bash, with nothing set.
   `set +o autoflush` lets output wait in the buffer, for a script that
   prints a great deal into a file and wants fewer writes.
3. **Asked of the buffer first.** After each builtin the shell looks at
   whether anything is waiting (glibc's write pointers) and calls `fflush`
   only when something is. Elsewhere it calls `fflush` unconditionally.

## Consequences

- Measured on 20,000 iterations with callgrind: a loop that prints nothing
  costs 0.15% more instructions (a flag test and a pointer comparison per
  builtin), and a loop that `echo`es into a pipe 1.5% more, with 20,000
  `write` calls -- the same number bash makes. Off, it makes 51.
- stderr was never buffered, and is unchanged.
- A command substitution's child writes into its pipe a command at a time
  too, which is what bash does; `set +o autoflush` inside it gives that up.
- `tests/999-autoflush.t` compares three relays with bash, including one in
  a background job; `tests/999-autoflush-opt.t` records the option.
