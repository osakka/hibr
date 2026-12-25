# 0068 — hibr and hui become two things, and three more

Status: proposed. The owner chose the parts on 2026-11-18; how they are cut,
versioned and upgraded is still to be agreed with them **before any file
moves** (Gitea #506).

## Decided

| part | repository | package | holds |
|---|---|---|---|
| hibr | yes | yes | the shell, and the modules the shell and the desktop's platform need |
| hibr-extras | yes | yes, in every packaging alike | the heavier optional modules |
| hui | yes | yes | the desktop's platform and the apps the package ships |
| hui-addons | yes | never; the catalogue only | today's catalogue |
| hui-catalogue | yes | yes | the `catalogue` command and its window |

- **Names on disk stay:** paths, `HIBR_*` variables, the `desktop` command.
- This reopens the module split ADR 0045 refused. That refusal was of modules
  through the catalogue, which would have differed from one packaging to the
  next; a package built the same way everywhere does not.

## Still to be settled here

- Which module goes where, from a measured table of who needs each.
- One place for the version of the interface between hui and its add-ons
  (programs/desktop/interface.tsv), and hui's oldest hibr.
- One copy of the test harness, with hibr's tests still running hui's: a
  change across both becomes two releases, one after the other.
- The upgrade: files move between packages, and nobody's desktop may go away
  on the way. Tried on clean machines first.

---

[← decision records](README.md) · [← documentation index](../README.md)
