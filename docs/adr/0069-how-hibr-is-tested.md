# 0069 — How hibr is tested

Status: accepted in its rules (the owner's wish of 2026-12-25, for tests that
cost far less, choose themselves and are simple; read by a second pair of
eyes); being built, step by step. The plan with its numbers is on the ticket.

## Context

On 2026-12-25 the whole run took 2,770 s of processor and 21 minutes on four
processors. Python was 134 of those seconds. The cost was 1,980 desktops,
started one for every two or three checks, and waiting: for a sign that never
came, for a fixed time in place of a sign, for a session read again from its
beginning at each look. What to run was chosen by a table and a map somebody
had to renew; it had not been, so for 17 days every change ran everything.

## Decision

1. **What crosses from an app's process to the desktop is proven in a real
   desktop.** An app asks and the desktop may refuse, and only there can it.
   105 checks of the Control Panel's dropdowns nearly gave way to a direct one
   that seemed stricter. Broken in four ways, the dropdowns passed it each
   time. Direct tests are for what stays within one process.
2. **One desktop is asked many things.** A session of its own is for a check
   that needs a fresh one, and says why.
3. **A test waits for a sign, never for a time.** Where there is no sign, the
   sign is missing from the program: add it there. Taking a wait of 250 ms
   away showed four such places, and one of them had kept a person waiting for
   a menu as well.
4. **What runs is worked out from the code each time.** A test runs when
   something it loads has changed. No table, no map. One that cannot be read
   runs always; the daily run compares what each test really opened with what
   was foreseen, and fails on a difference.
5. **No check goes before its replacement has noticed real faults.** Faults
   from this project's own history are put back into the code; the new tests
   must notice each one the old ones do, and the chosen ones must have run.
   Every part has a floor of such faults, stated before its old checks go.
6. **New tests are written in hibr,** old ones moved when they are touched.
   Python stays where only it will do.

## Consequences

A claim that one test covers another is worth nothing until something has
been broken to try it.

---

[← decision records](README.md) · [← documentation index](../README.md)
