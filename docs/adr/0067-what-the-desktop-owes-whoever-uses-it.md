# 0067 — What the desktop owes whoever uses it, and whoever writes for it

Status: accepted (the owner, October and November 2026; written down in one
place on 2026-12-25)

## Context

These rules were each decided when something broke them, and each lived in a
ticket or in one session's notes. They decide what a change to the desktop
may do, so they belong where everybody finds them.

## Decision

1. **A safeguard never costs the person at the screen anything.** Budgets,
   stall detection and checks speak to developers: a log line, a statistic, a
   failing test. They never pause, hide or disable an app, and never withhold
   its keys. 0.99.400 paused an app that had been slow; its first evening it
   took away the two windows the owner was watching, and it was withdrawn the
   next day.
2. **A setting draws only its own thing.** A title style does not touch the
   shadows, the dialogs or the colours. A new look is a new value of the
   setting it belongs to. 0.99.438 broke this and was undone.
3. **One thing has one switch.** Whatever list offers it reads and turns the
   same variable. A thing that can be placed is an item of its own.
4. **Every setting is a row in the Control Panel,** a key in Shortcuts. Never
   an environment variable or a line in a file as the only way.
5. **What an app's author would have to know, the desktop guarantees.** The
   natural code works. When it only works for somebody who knows how windows
   and processes are arranged, the desktop is at fault, not the app
   (Gitea #665).
6. **An app in a process of its own is still judged.** It can no longer stop
   the desktop, so nobody would notice that it is slow: a stall is still
   logged as one and still fails the tests, and the budgets stay the same.
7. **Speed first, then processor, then memory;** about 1% of a core with
   programs running. The shell keeps its own order, memory first.

## Consequences

Before an automatic action that changes what somebody sees or can do, the
question is whether they asked for it. A diagnosis is never a reason.

---

[← decision records](README.md) · [← documentation index](../README.md)
