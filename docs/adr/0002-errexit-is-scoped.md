# 0002 — `set -e` is scoped to the tested pipeline

Status: accepted

## Context

In bash, `set -e` is suspended for any command whose status is being tested —
and that suspension extends into the bodies of functions those commands call.
The result is that a script can pass `set -e` at the top and then quietly stop
checking anything several frames down, which is the opposite of what the author
asked for. This is the most common way `set -e` scripts fail silently.

## Decision

Exemption applies only to the pipeline being tested, not to the bodies of
functions it calls. Any failing stage of a pipeline fails the pipeline, so
`pipefail` is not needed for `set -e`. Since 0.99.604 it is an option all
the same, bash's own, deciding what `$?` and a condition read: refusing it
stopped every script that opened with `set -euo pipefail` on its first
line, which is how most bash scripts open. An interactive shell
abandons the current line rather than exiting.

**Forked children keep it** (0.99.231, Gitea #270). A pipeline stage, a
`( )` subshell and a background job run with errexit as the shell that
forked them has it, and a stage or a subshell is exempt exactly when its
status is tested; only a command substitution drops it, unless
`inherit_errexit` is on, as in bash. A stage used to run with errexit off,
so `{ false; echo X; } | cat` printed `X` -- the one place `set -e` quietly
meant nothing, which is the failure this decision exists to prevent. A
child that stops says nothing, and the shell that forked it reports its
status once; each child used to print the errexit line again. And **`!`
never trips errexit**, as POSIX says: an inverted status is a test the
script wrote on purpose.

**A function's `return N` is its answer, not a failure** (0.99.572). A
statement that ends a scope with a status -- `exit`, `return`, `ret` --
hands the status to whoever started that scope, and only there is it
judged: `f() { return 1; }; if f; then` tests `f`, and an untested `f`
still stops the script. Until 0.99.572 the `return` itself was judged,
untested, inside the body, so no function could answer no under `set -e`
-- `if f`, `f || x` and `f && x` all ended the script, where bash and dash
go on. A command that fails inside the body is still caught, which is
this decision; the `ERR` trap follows the same rule
(`tests/998-errexit-return.t`).

**The script's own syntax follows bash; other code does not** (0.99.604,
Gitea #732). A `{ }` group, a loop, a `case` or a `select` in a tested
position is exempt, as `if` and `( )` already were: `{ a && b; } || report`
reports rather than stops. Code that `eval` or `.` runs is code from
elsewhere, as a function body is, and keeps errexit wherever the call is
tested -- the several-frames-down case this decision exists for. A sequence
used to lose its tested state for its first command only, which is how the
group came to differ (`tests/999-errexit-group.t` against bash,
`tests/999-errexit-eval.t` for the two that do not).

**Why the right side of `||` does not run.** `set -e; f() { false; echo on; };
f || echo "f failed"` stops at `false` and prints neither: `||` asks what `f`
answers, and `f` never got to answer, since a command in it failed that nobody
tested. An answer it gives itself arrives: with `false || return 3` in its body
the right side runs, and the script goes on.

## Consequences

`set -e` means what it appears to mean, and a function called from inside `if`
still has its own failures caught.

The cost is that some bash scripts that "work" under `set -e` will stop earlier
under hibr — which is usually the bug being surfaced, but it is a behavioural
difference and not always a welcome one. Scripts that rely on the bash
behaviour need `try` around the call, or an explicit test.

---

[← decisions](README.md)
