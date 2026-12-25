# 0045 — A thing has a scope, and the scope says where it lives

Status: accepted; the system scope is built as of 0.99.197

## Context

Three releases drew pieces of one line without naming it.
[ADR 0041](0041-an-app-is-a-folder-of-files-a-bundle-is-how-it-travels.md)
made an app a folder of plain files and a bundle only how it travels.
[ADR 0044](0044-a-module-can-be-installed.md) let a `.so` travel the same
way and decided what has to be true before one may be trusted. 0.99.194
(Gitea #220) stopped the package shipping applications at all, because
shipping them *and* publishing them is two copies of one thing with
nothing saying which is real. (This ADR's scopes turned out to be that
saying, and 0.99.230 ships seven applications again: [ADR
0047](0047-what-the-package-ships.md).)

Then the owner asked two questions a week apart, and they turn out to be
the same question.

> If the catalogue is the one route, why do thirty-five modules still
> come in the package?

> Could we use the catalogue to install system-wide components, so we
> don't need to install them per user? What if the hibr desktop is the
> default system for a computer?

The first was answered badly at first — as a seam between *what hibr
builds* and what it does not. That rule, written out, says all
thirty-five modules ship, which is the opposite of the split it was
written to justify. The second question is what shows why: **the division
was never about who built a thing. It is about who it is for.**

## What a module costs where it sits

Two measurements, because the intuition is wrong in one direction and
right in the other.

**An unloaded module costs a shell nothing at startup.** Three module
directories — empty, the fifteen below, and all thirty-five — with
`hibr -c true`, median of 21 runs each:

| modules on the path | startup |
|---|---|
| none | 1161 µs |
| 15 | 873 µs |
| 35 | 836 µs |

The spread is noise and the *empty* directory is the slowest of the
three, which is the point: nothing walks the module path to start a
shell. `dlopen` on demand means what it says.

**The autoload index is the exception, and it is not small.**
`m_bixbuild` walks the whole module path and `dlopen`s every candidate to
read its descriptor — ADR 0044 measured that at thirty-five and built the
user folder's exclusion around it. Same three directories, the first
unknown command, median of 7:

| modules on the path | first unknown command |
|---|---|
| none | 905 µs |
| 15 | 2450 µs |
| 35 | 4202 µs |

So twenty fewer modules on the path would be worth about **1.75 ms** off
that, paid once per shell on its first unknown command — `m_bixok` is a
flag on the process, not a file on disk. How often that happens depends
entirely on who is typing; the table is the cost when it does, not a
claim about how often. It is also **durable**: a module fetched into
`$XDG_DATA_HOME/hibr/mods` is kept off that index on purpose (ADR 0044),
so fetching them all back would not put the cost back.

**And the disk:**

| | |
|---|---|
| all 35 modules | 2055 kB |
| the bootstrap set (15, below) | 807 kB |
| the rest (20) | 1247 kB, **37%** of a 3353 kB package |

Those two numbers — 1247 kB and 1.75 ms — are what publishing twenty of
hibr's own modules would have bought. The Decision keeps them in the
package anyway, and the Alternatives say what outweighed them.

## Decision

**Everything hibr places has a scope, and the scope decides where it
lives, who may write it, and who it serves.** There are three, and the
desktop's scan order already had two of them.

| scope | written by | lives in | serves |
|---|---|---|---|
| **shipped** | the package, or `make install` | `$PREFIX/share/hibr/desktop`, `$PREFIX/lib/hibr` | everyone, and cannot be changed |
| **system** | an administrator, through the catalogue | `/var/lib/hibr` (see below) | every user of this machine, and it wins over theirs |
| **user** | you, through the catalogue | `$XDG_DATA_HOME/hibr` | you, where the machine has no copy |

Above all three sits `~/.config/hibr`, which is **yours, by hand** — the
folder you drop a script into, which has always come first and is not a
scope the catalogue writes.

**Precedence is `~/.config`, then system, then user, then shipped**, and
the middle pair is the decision worth stating: **an administrator's
install is authoritative and a person's own catalogue install does not
override it.**

The other order was written here first -- user above system, by analogy
with the existing config-then-data chain -- and it is wrong for the
machine this scope exists for. On a managed desktop it means somebody
who installed Mail last year goes on running last year's copy after the
administrator installs a current one, silently, for ever: their folder
is read first, so the update never reaches them and nothing says why.
The scope exists so an administrator can decide what the machine runs,
and an order that lets any account quietly opt out of that decision
does not deliver it.

What a person keeps is `~/.config/hibr/apps`, which stays above
everything. That is deliberate and is not the same thing: it holds a
file somebody **wrote**, not one a catalogue placed, it is where
patching an installed app has always happened (ADR 0041), and no update
overwrites it. So the escape hatch is a file of your own, not a second
copy of the administrator's.

Two things follow and both are built. A catalogue install into a
person's own scope of something the machine already has is **refused**,
whatever the versions say -- a newer copy in a folder nothing reads is
worth less than no copy at all. And a copy that was already there when
the administrator installed is reported as **defunct** rather than
merely shadowing, with the command that frees the space, since it is
the one way into that state and nothing else would say so.

**The line between the package and the catalogue is the file's own
kind, and nothing else.**

| | arch-free? | where it lives |
|---|---|---|
| a script, a theme, a colour scheme, a language | yes — one file serves every machine | **published** |
| a module | no — it is bytes, built for one architecture | **shipped** |

Everything hibr builds as a `.so` is in the package, in **every**
packaging of it, and the catalogue never carries one of ours. Everything
hibr writes as a script or a JSON file is published, and travels under
exactly the rules anybody else's does: an index, a `sha256`, a
signature, and ADR 0044's refusal of an unverified module.

That rule is the whole of it. There is no list of which modules ship —
the answer is all of them — and so no judgement to revisit, no set to
keep in step with what the desktop happens to need this month, and no
per-architecture build for this project to own. The Alternatives record
the split that was decided here first, the fifteen-module set it would
have shipped, and why drawing that line lost to not drawing one.

The reason is uniformity, and it is the owner's: a module is bytes, and
a source install compiles its own. `brew install hibr` has no bottle and
runs `make`; the AUR `PKGBUILD` runs `make`; `make install` places every
module the build produced. So a split is uniform across packagings only
if the catalogue carries a build per architecture — which means a
machine, a cross toolchain or an emulator this project does not have,
and in practice a compile on the owner's own Mac every release. Three
outcomes exist and there is no fourth: **diverge** (a deb box fetches
`pim`, a Mac already has it, and every bug report starts with "how did
you install hibr?"), **chore**, or **do not split**. 1247 kB and 1.75 ms
do not buy a divergence.

What that costs is named rather than hidden: the 1.75 ms stays. Its
remedy is to make `m_bixbuild` cheap — an index cached on disk against
the module directory's own mtime, instead of `dlopen`ing thirty-five
objects to rebuild what did not change — which helps every
configuration, including a machine with third-party modules installed,
where shipping fewer of ours would not have helped at all. Not built
here; it answers none of the shell's four priorities urgently enough to
precede them.

**The bootstrap set is still worth recording**, because it is what a
split would have had to ship and because four of its members were
missed on a first count, each for a reason that would have shipped a
broken package:

    archive auth console dav hcal hold img lang media
    prompt pty salat sys term uni

- **`term`**, which nothing in the window manager names. `hold`'s own
  init calls `hibr_require` for `pty` and then `terminal`, and
  `dt_autohold` holds every desktop — so a session with no `term.so` is a
  desktop that cannot start, failing in `m_load`, several steps from
  anything that mentions a terminal.
- **`dav` and `archive`**, which are what the catalogue client itself
  needs. A fetcher that must be fetched is why "move everything" cannot
  be built.
- **`sys`**, which only `login/login.hibr` names — for `drop`, giving up
  root irreversibly ([ADR 0016](0016-privileges-are-dropped-never-gained.md)). A
  login screen that cannot drop privilege is not one to ship without.
- **`prompt`**, which has nothing to do with a desktop and is the whole
  point of the scope rule: hibr is a shell first, and the prompt is what
  hibr-as-a-shell *is*. Deciding it by "what the desktop needs" would
  have published it and made somebody with no desktop at all fetch their
  own prompt.

Everything else hibr builds — every application, theme, colour scheme
and language, all of them scripts or JSON — is **published**.

**The `mods` kind stays, and it is for somebody else's module.** That
is what it was for before any of hibr's own were considered for it, and
it is the one place the arch question is answerable: a third party
publishes the builds they have, for the machines they have, and a
client on any other one is refused by name rather than handed bytes it
cannot load. Nothing of ours is ever published this way, so no release
of hibr owes the catalogue a module.

**A published module is published per architecture.** Nothing is ever
compiled on the machine it runs on: hibr's dependencies are libc and
libdl, and a C compiler is not one. So an entry of kind `mods` is not
one file but a matrix — `bundles/mods/<arch>/NAME.so`, with the index
naming which `(arch, abi)` pairs exist and the client choosing its own:

    "mods/mermaid": { "builds": {
        "linux-x86_64": { "bundle": …, "sha256": …, "abi": "16" },
        "darwin-arm64": { "bundle": …, "sha256": …, "abi": "16" } } }

Until 0.99.195 an entry carried a single `bundle` with one `arch` and
one `abi` beside it, so the catalogue could hold exactly one build of a
module and `cat_needs` refused every other machine by name. Honest, and
useless to anybody not on that machine. The matrix was built while
publishing hibr's own modules was still the plan, and it is kept
although that was refused: a third party with two machines has exactly
this problem, and the schema is the only part of the split that was
worth keeping.

The cost is the publisher's, and it is **per ABI bump, not per
release** — which is worth stating carefully, because the first draft of
this record got it wrong in the expensive direction and the owner caught
it. It no longer falls on this project, since none of hibr's modules are
published; it is written down because anybody who publishes one needs to
know it, and because it is the measured answer to a question that is
easy to get wrong by reasoning.

A module is republished when its own source changed, or when
`HIBR_ABI` moved. It is **not** republished because the release number
moved: measured by bumping `HIBR_VER` from 0.99.194 to 0.99.199,
rebuilding, and comparing — `mermaid`, `csv` and `db` came out
byte-identical (`1285e640…`, `92340fdc…`, `aaf4868d…` before and after),
because nothing in any module references it. An **ABI** bump does change
every one of them, since `HIBR_MODULE_P` puts `HIBR_ABI` in the
descriptor struct itself: the same three went to `6f161616…`,
`d3c18781…`, `8dd1f3d8…`.

So for a third-party publisher the arithmetic is their modules times the
architectures they publish, **once every twenty releases or so** (13 ABI
bumps in 275), plus whichever of their own a release of theirs changed.

And the obligation that would have fallen on this project does not:
hibr's own releases republish nothing, because hibr publishes no module.
That matters more than the arithmetic, because the thing this project
lacks is not the patience to republish but the **machines** — a build
per architecture needs hardware, a cross toolchain or an emulator, and
there are none of the three here (`aarch64-linux-gnu-gcc`, `zig` and the
mingw toolchain are all absent; only native `gcc`, `tcc` and `clang`).
A decision that cannot be carried out on the machines the project has is
not a decision, which is the second reason the split was refused and the
first one anybody would have hit.

An entry says what it **needs** and the catalogue resolves it: already
loadable → satisfied; in the catalogue as `mods/NAME` → fetched; neither
→ the app is refused by name and nothing is placed. A need that is
genuinely optional is already expressible and already used — About draws
its logo behind `if need sysinfo`, and degrades to no logo rather than to
no window.

## Where the system scope lives: `/var/lib/hibr`

The obvious home is `$PREFIX/share/hibr/desktop/apps` — the third scan
level, already root's, already where a root shell loads modules from. It
is wrong twice:

- **`make install` does `rm -rf $(DESTDIR)$(DESKDIR)`.** A
  system-installed application there is deleted by the next source
  install, silently, and the person who did it has no reason to connect
  the two.
- **`HIBR_MODDIR` is the package's.** dpkg owns every file in
  `/usr/lib/hibr`; a catalogue writing there puts two package managers in
  one directory, which is the thing this whole line exists to avoid.

So the system scope gets **a root the package never touches**, and it is
**`/var/lib/hibr`** — a compile-time default in the Makefile beside
`MODDIR`, so a distributor can move it, with the same `$(B)/.moddir`
stamp forcing a rebuild when it changes:

    /var/lib/hibr/apps/mail.hibr
    /var/lib/hibr/control-panel/mailset.hibr
    /var/lib/hibr/mods/pim.so
    /var/lib/hibr/catalogue.json

The FHS calls `/var/lib` the place for state a program maintains, which
is what a catalogue's store is. Two alternatives were weighed and
refused, each for a concrete reason rather than a taste:

- **`/usr/local/share/hibr` and `/usr/local/lib/hibr`** is the FHS place
  for software an administrator installed outside the distribution's
  package manager, and it is the first place a person would look — but
  `make install PREFIX=/usr/local` is an ordinary thing to do, and it
  does `rm -rf $(DESTDIR)$(DESKDIR)`. Choosing it would reintroduce
  exactly the trap this section exists to avoid, one directory along.
- **`/opt/hibr`** collides with nothing and nothing in hibr's build ever
  writes there, but `/opt` is conventionally one self-contained vendor
  tree rather than an overlay on an installation somewhere else: a shell
  in `/usr/bin` whose applications live in `/opt` reads as two
  installations.

The price of `/var/lib` is that it is not where somebody would think to
look, so `catalogue installed` has to say which scope each entry is in
rather than leaving it to be inferred from a path.

**Built in 0.99.197, and one thing in it is worth recording because it
was nearly two knobs.** A script needs to know where the system scope
is, and the module search needs to look there; writing `/var/lib/hibr`
into both is the parallel this record exists to refuse. So there is one
variable, `$HIBR_SYSDIR`: the shell sets it at startup from the
compiled value unless the environment already did, `catalogue --system`
reads it to know where to write, and `m_sysdir` reads it to know where
to look. What makes one variable safe for both is a single rule --
**the default is checked and a path you chose is yours**. The compiled
path is used only if it is owned by root -- or, since 0.99.232, by
whoever owns the running `hibr` binary (Gitea #268: a Homebrew prefix is
its user's, and anyone who can write that folder can rewrite the binary
beside it) -- and writable by nobody else; an
overridden one is trusted exactly as `$HIBR_MODPATH` already is, since
it affects only the shell whose environment holds it; and root never
reads the environment's at all, which is what keeps ADR 0016's
widening from being a way in.

The desktop's eight scan lists ask `dt_sysdir` for the folder rather
than writing the path out eight times, for the same reason.

## Consequences

**The release ritual gains nothing.** An earlier draft of this record
decided to publish twenty modules and therefore owed a new rule: a
release that moves `HIBR_ABI` must republish them all, per architecture,
in the same pass — not optional, because `HIBR_ABI` has moved **13 times
in 275 releases** (the fourteenth `+#define` in the file's history is its
own birth at ABI 3, not a bump) and a module built against the old one is
refused by `m_load`. The index records the ABI and the architecture and
declines a mismatch by name (ADR 0044), so the failure would have said
what it was rather than crashing; to a person it still reads as *"Mail
stopped opening after I upgraded the shell"*.

Shipping every module deletes that rule before it is ever kept: an ABI
bump rebuilds the package, the package carries the modules, and the two
cannot drift apart because they are one artefact. `./stale` goes on
answering the question it was written for — are the catalogue's
**scripts** current — and nothing new has to be remembered on a release.

**A release republishes no module unless it changed one.** An earlier
draft of this record claimed the opposite — that every module relinks
every release because `HIBR_VER` is in a header they all include — and
it is false: `make` does relink them, and the bytes come out identical,
because no module references that macro. The measurement is above. It is
kept here although hibr now publishes no module, because it is the
measured answer to a question that is easy to get wrong by reasoning,
and because a third-party publisher needs it: republish a module when
its source changed or when `HIBR_ABI` moved, and nothing else.

**ADR 0016 is widened, deliberately and visibly.** It says root loads
modules only from `HIBR_MODDIR`, because a writable directory on root's
module path is a way in. A system scope means root also loads from the
system module directory — which is defensible, since only root can write
it and ADR 0044 already refuses a module whose signature does not check
against the pinned key — but it is a widening and not a detail. The
system directory must be root-owned and refused if it is not, the way
`mods/dav` already refuses a servers file that is not `0600`.

**A system install must refuse an unsigned script, not warn.** ADR 0044
refuses an unverified *module* and warns on an unverified *script*,
because a script is something you can read before you run it. That
reasoning holds for a person installing into their own home and fails for
an administrator installing into everyone's: the people who will run it
are not the person who read it.

**State and `purge` are per scope.** `CAT_ST` lives in the user's data
folder; the system scope needs its own, `catalogue installed` must say
which scope each entry is in, and a user's `purge` must never reach a
system one.

**The next cut on this same line is already broken, and this record
names it rather than leaving it to be rediscovered.** The package ships
31 Control Panel panes, and **nine of them are `part`s of applications it
no longer ships** — `filesview mailset notes pimset prayerset terminal
tube vaultset` and the strip's `nextprayer`. So after `catalogue install
mail` the Mail pane exists twice, identical bytes, in two scopes:
`/usr/share/hibr/desktop/control-panel/mailset.hibr` and
`~/.local/share/hibr/control-panel/mailset.hibr`. That is #220's "two
copies of one thing" one level down, and it is why the shipped `need` set
first came out as sixteen with `email` in it — a module the package only
appeared to need because it was carrying somebody else's pane. A pane
that is a published `part` is not shipped; `addapp` already knows which
those are, so the check is mechanical.

**The desktop itself is a catalogue entry, and this record said
otherwise.** The Decision above once listed "the window manager, the
desktop's own `system/` apps, the Control Panel panes ..." as shipped,
on the bootstrap argument refuted under Alternatives. Read correctly,
the rule puts none of those **scripts** in the package: they are
arch-free files, which is exactly what the catalogue is for, and the
`catalogue` command needs only `dav` and `archive` to fetch them.

What that buys is the thing the owner asked for: **one story.** hibr is
a shell and its modules; every script above them comes from the
catalogue, by one route, with one vocabulary. `catalogue install
desktop` as the first thing somebody types.

Three things have to be true and none is hard: the `desktop` launcher
must look where a fetched desktop lands rather than only at
`@DESKDIR@`; the login screen (`hibr-login@.service`, which runs as
root) installs at **system** scope, which is what that scope is for;
and a desktop entry that is only scripts needs nothing of the modules
it uses, because they are already there.

That last point is the kind rule paying for itself. Written while the
split was still the plan, this consequence cost "a per-architecture
matrix growing from twenty modules to about thirty" and said so as the
real price of the saving. Under the rule actually decided the matrix is
**empty**: the desktop's `console hold pty term img lang uni hcal salat
media auth` ship with hibr like every other module, so moving the
desktop's scripts to the catalogue is cheaper than the record that
proposed it believed, and the disk it saves is the scripts' alone.

It is a release of its own, after the one this record was written for.
Nothing already shipped is reversed by it: a desktop that is in the
package today simply stops being there, the way the applications did in
0.99.194.

**What does not change:** ADR 0041's sentence, that an app is a script you
can read before you run it; ADR 0044's rule that a module is refused
outright from a catalogue that cannot be verified; and the fact that a
module in `$XDG_DATA_HOME/hibr/mods` is kept off the autoload index on
purpose, so a mistyped command can never load one. The system directory
is kept off it for the same reason.

## Alternatives refused

**Publish twenty of hibr's own modules, and ship fifteen.** Decided
here first, and reversed by the owner on 2026-10-15 before any module
was published. The measurements that argued for it stand and are kept
above: 1247 kB, 37% of the package, and 1.75 ms off the first unknown
command — the second durable, since a fetched module is kept off the
autoload index.

What was never priced is what the owner asked in one sentence: *"why do
we want to support divergent paths, meaning deb installs behave
different than brew, than aur?"* A module is bytes and a source install
compiles its own — `brew` has no bottle and runs `make`, the AUR
`PKGBUILD` runs `make`, and `make install` places every module the build
produced. So the split is uniform only with a catalogue build per
architecture, which this project cannot make and which in practice means
the owner compiling on their Mac every release. Diverge, chore, or do
not split; there is no fourth.

Divergence is the one that nearly shipped, because it costs nothing
visible on the machine the work is done on. It costs it everywhere else:
the same `catalogue install contacts` does different work depending on
how hibr arrived, "is `pim` installed" has a different answer per
packaging, and every report begins by asking which. 1247 kB and 1.75 ms
do not buy that, and the 1.75 ms has a remedy of its own that costs no
uniformity at all (a cached autoload index, named in the Decision).

The fifteen-module bootstrap set is kept above rather than deleted,
because four of its members were missed on a first count and each
would have shipped a broken package — which is the smaller argument
for not drawing this line: it was hard to draw correctly, and it would
have had to be redrawn every time the desktop's needs moved.

**Everything stays in the package.** What the project did, what this
record's author first recommended, what it then talked itself out of,
and what the owner restored. The rule it becomes is sharper than the
original habit: not "we never got round to splitting" but **a module
ships because it is bytes, and a script is published because it is
not** — a line drawn by the file's kind, which needs no list and no
judgement.

**Everything moves to the catalogue.** Refused here at first, on a
bootstrap argument that does not survive reading: *"the shipped content
needs fifteen modules, so a fresh install would have to reach the
catalogue to get what it needs to reach the catalogue."* That conflates
two different things. **The catalogue client is not the desktop.**
`catalogue` is a command, it needs `dav` and `archive` and nothing else,
and it runs in a terminal on a machine with no desktop at all. Nothing
about fetching requires the thing being fetched.

So the honest reading of this record's own rule — *what must be present
before anything can be fetched* — puts the **shell and its own modules**
in the shipped scope and the **desktop in the catalogue**, which is
where the owner put it when the argument above was shown to them. See
the Consequences: it is a later release's work, not a reversal of
anything already shipped.

**One scope, and let every user install their own.** What the owner's
second question refuses, rightly. On a machine where the desktop *is* the
system, every new account would fetch twenty-one applications over the
network before it had a menu — and an administrator who wants a known
desktop for everybody would have no way to say so.

**A second package per scope** — `hibr-desktop-apps` and friends.
Refused in 0.99.194 for a reason that applies here too: **apt installs a
new `Recommends:` on a fresh install and never on an upgrade**, so
anything expressed that way reaches new machines and silently skips every
existing one. A scope is a destination, not a package.

**A module as a `part` of the app that uses it.** A `part` is a file an
entry *owns and brings* — a pane, a strip module, a theme's picture — and
it is removed with its owner, refcounted so a pane two apps both bring
survives the removal of one. A module is owned by nobody: `pim` serves
Calendar, Contacts and anybody's script, and a shipped
`/usr/lib/hibr/pim.so` is not Contacts' to delete. Modelling it as a part
would mean an app removing native code out from under something it cannot
see. It is a different relation and it gets a different word: `needs`.

## Updating without asking (the owner, 2026-11-14 and 2026-11-20)

- An entry that `replaces` older ones is installed by `catalogue update`, and
  they are removed, without a question and with a line for each. Only what
  that person's own ledger placed is removed, never the shipped copy or an
  administrator's.
- After an upgrade of hibr the catalogue updates what is installed by itself
  and names each. An old entry may not understand a new desktop, and nothing
  else would tell. When it fails, or there is no network, that is a note and
  the desktop runs on.

---

[← decision records](README.md) · [← documentation index](../README.md)
