# 0070 — Smaller differences from bash, and what each costs

Status: accepted

## Context

Most deliberate differences from bash have a record each. Four small ones were
described in the manual and had none, which came out when a claim about hibr
was checked word by word: that every deliberate difference is written down,
with its reason and its cost (2026-12-27).

## Decision

**An apostrophe inside `"${x:-...}"` is a character.** `"${x:-the machine's
zone}"` gives `the machine's zone`. bash looks for a closing quote and does not
parse the line; dash reads it as hibr does. Outside double quotes, `${x:-'a b'}`
is quoted as usual.

**Recursion is bounded.** A function, a sourced file or an `eval` that calls
itself for ever is stopped at three quarters of the stack, with an error that
names it. bash does this only where `FUNCNEST` is set, and otherwise dies of a
signal that says nothing about the script. `FUNCNEST` works here too.

**A character is a UTF-8 character whatever the locale.** `?`, a bracket and
`${#x}` take `é` as one also under `LC_ALL=C`, where bash counts two
([0021](0021-lengths-and-slices-count-characters.md) has the lengths).

**`coproc` is a builtin, not a reserved word**
([0018](0018-a-coprocess-is-an-endpoint.md)), so nothing in the grammar knows it.

## Consequences

- The apostrophe costs no script that runs in bash anything, since none can hold
  one there. It costs the other way: a script written here with one does not
  parse in bash.
- The bound costs the last quarter of the stack: a recursion that would have
  ended just inside it is refused here. With the usual 8 MB a function that
  counts down ends at about 7,300 calls; a larger `ulimit -s` moves it.
- UTF-8 everywhere costs the script that sets `LC_ALL=C` in order to count or
  match bytes. `bytes len` counts them.
- A builtin costs `coproc` what a reserved word can do: it takes a command, and
  no compound one written straight after it.

---

[← decisions](README.md)
