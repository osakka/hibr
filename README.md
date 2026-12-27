# hibr — Highly Intuitive Bash-like Runtime

**hibr** is a shell with bash's syntax and fewer of its surprises. Some of
the sharpest edges are gone, each one on purpose and [on
record](docs/adr/README.md); it is not a drop-in replacement for bash. It
comes in a binary half the size of bash's — about two-thirds of bash's
memory, and about three times its speed on a tight loop, as [measured
below](#measurements). Built with `tcc`, depending on nothing but libc and
libdl.

The name says what it is. **Highly**: two-thirds of bash's memory, tight
loops about three times faster, in half its binary — the numbers below.
**Intuitive**:
the things that make bash surprising the first time you hit them —
`test`'s word-splitting traps, `$BASH_REMATCH`'s awkward capture, a dozen more
in [the decision records](docs/adr/README.md) — fixed, so the shell does what
a reader would already guess it does. **Bash-like**: familiar syntax you
already know, not a rewrite you have to learn, and not a claim to be bash
itself. **Runtime**: the module ABI lets a module add a *protocol*, not just
a command — register a scheme and `/dev/<name>/…` works anywhere a filename
does — and results come back without forking, text and JSON are manipulated
without pipelines, and the prompt reads git's object store with no subprocess
at all.

It is also **حِبر** — Arabic for *ink*. Every shell session, every script,
every automated thing this runs is still just ink on a page in the oldest
sense: it is what you write computing with.

It is not a drop-in replacement for bash. Some behaviour differs on purpose,
where bash is error-prone; every one of those divergences is written down in
[the decision records](docs/adr/README.md). What it adds — nested maps, JSON,
regex capture, native networking and TLS, typed functions, results without
forking, declared command-line arguments, protocol-level modules, and a prompt
that reads git's object store without forking anything — is the reason to use
it.

```text
hibr script.sh args...
hibr -c 'echo $((6 * 7))'
hibr --explain script.sh    # name the mistakes in it, run nothing
hibr --plan script.sh       # follow it, change nothing, list what it would do
man hibr                    # every flag, variable and exit status
```

## Install

Every route installs `hibr`, its modules, `man hibr`, the text desktop with
a `desktop` launcher and `man desktop`, and the `catalogue` and
[`contacts`](docs/contacts.md) commands. The Bitwarden/Vaultwarden client, `hv`, is
a package of its own, hibr-vault, which the hibr package recommends. The packages, and any install on macOS, add
[`please`](docs/please.md), which runs a command as root; on Linux it and
the desktop's root helpers go through polkit's `pkexec`, so only an install
to `/usr` -- the packages' -- carries them. hibr needs only libc and libdl;
libssl, libpng and libturbojpeg are used if they are there, for TLS and
images, and
nothing fails without them until it is asked for.

**macOS** (or Linux), with Homebrew:

```text
brew tap osakka/hibr
brew install hibr
```

**Debian 12, Ubuntu 22.04, or newer** (amd64), from the signed apt
repository at [osakka.github.io/hibr-apt](https://osakka.github.io/hibr-apt):

```text
curl -fsSL https://osakka.github.io/hibr-apt/hibr.gpg \
  | sudo tee /usr/share/keyrings/hibr.gpg > /dev/null
echo "deb [signed-by=/usr/share/keyrings/hibr.gpg] https://osakka.github.io/hibr-apt stable main" \
  | sudo tee /etc/apt/sources.list.d/hibr.list
sudo apt update
sudo apt install hibr
```

`apt upgrade` keeps it current from then on.

**Fedora 36, RHEL 10, openSUSE Leap 15.6 or newer** (x86_64), from the
signed dnf repository at [osakka.github.io/hibr-rpm](https://osakka.github.io/hibr-rpm)
(`zypper addrepo` takes the same file on openSUSE):

```text
sudo curl -fsSL -o /etc/yum.repos.d/hibr.repo https://osakka.github.io/hibr-rpm/hibr.repo
sudo dnf install hibr
```

**Arch Linux** (x86_64), from the signed pacman repository at
[osakka.github.io/hibr-arch](https://osakka.github.io/hibr-arch): trust its
two keys once, add it to `/etc/pacman.conf`, and install.

```text
curl -fsSL https://osakka.github.io/hibr-arch/hibr.asc | sudo pacman-key --add -
sudo pacman-key --lsign-key A1E3CA788A8FB02052DA22B413035BE1B1674431
sudo pacman-key --lsign-key 432E7F1868E6EC7370412877F4257D64A0E93B3A
printf '[hibr]\nServer = https://osakka.github.io/hibr-arch/$arch\n' | sudo tee -a /etc/pacman.conf
sudo pacman -Syu hibr
```

The same key signs all three repositories (the second one takes over from
it), and the three packages hold the same
files, byte for byte, but for the PAM files, which use each system's own
rules; `dnf upgrade` and `pacman -Syu` keep them current.

**From source**, anywhere with a C compiler:

```text
git clone https://github.com/osakka/hibr && cd hibr
make                       # with tcc, the default
make CC=gcc OPT=-O2        # or with gcc: smaller and faster code
make check                 # the test suite, if you want it
sudo make install          # to /usr/local; PREFIX=$HOME/.local for yours alone
```

`PREFIX` is compiled into the binary as the place it looks for modules;
`make install` rebuilds by itself when it is given a different one from the
build before it. The desktop it installs is the window manager and what
manages it, with Files, Terminal and five accessories, and one theme and
two colour schemes; everything else comes from the catalogue, and
`catalogue install apps/` places every application in it (`make install
SHIP=all` places the lot from this tree instead). `make TLS=0` leaves TLS out
entirely. [`deploy.sh`](docs/deployment.md) does the same install but also
runs the core suites first (`tests/run.sh`, `tests/self.hibr` and the
terminal suites), keeps the previous version to roll back to, and can
update itself from the tree on a timer.

To take it out again: `brew uninstall hibr`, `sudo apt remove hibr`,
`sudo dnf remove hibr`, `sudo pacman -R hibr`, or `sudo make uninstall`
with the same `PREFIX` it went in with.

New to it? [From bash to hibr, in ten minutes](docs/tutorial.md) is the
place to start.

## Measurements

Measured by `tools/measure.py`, which prints this table and the line above
it saying what it ran under -- run it again rather than trusting a number
here that has aged. Every process is pinned to one core. The loop is
`while [ $i -lt 50000 ]; do i=$((i+1)); done`. Times are the best of eleven
runs. Memory is the shell's own `VmHWM`, read without forking, as the median
of twenty-five runs — a single reading is
worthless here, because run-to-run spread is about 180 kB either way.
Instructions are the loop under callgrind, which, unlike the clock, does not
move with where the code happens to land in memory.

```text
hibr 0.99.559; Intel(R) Core(TM) i3-N300; load average 1.85 when it started; 2026-11-23
```

| | hibr | dash | bash |
|---|---|---|---|
| binary, stripped | 616 KB | 126 KB | 1267 KB |
| resident memory at startup | 2192 kB | 1792 kB | 3164 kB |
| resident memory after the loop | 2320 kB | 1800 kB | 3168 kB |
| the loop | 68 ms | 69 ms | 217 ms |
| the loop, instructions | 564.1M | 622.1M | 1380.6M |
| 5000 function calls, results via `:=` | **14 ms** | -- | -- |
| the same through `$( )` | 1057 ms | 939 ms | 1723 ms |
| startup, `-c true` | 1.57 ms | 1.35 ms | 2.05 ms |

Read honestly. Against bash hibr is about two-thirds of the memory and about
three times the speed on a tight loop. Against dash it is level on that loop
-- a tenth fewer instructions, the same time -- and still behind on a loop
built around `case`; startup is within this host's noise of dash's, since two
readings the same afternoon put each of them ahead in turn; and it is about
400 kB heavier. dash is a far smaller language, so being close is the claim,
not being ahead. Compare two readings only from the same host and the same
week: dash's own row moves too, and this host's went from 0.5.12-2 to
0.5.12-12 in November 2026. On 0.68 the binary was 398 KB, the loop 87 ms and
the gap to dash 1.7x before a round of profiling; the language and the binary
have grown together since, and the loop has got faster.

Where the memory goes is worth knowing: nearly all of it is the binary and
the C library, mapped from their files (`RssFile` in `/proc/self/status`),
and the shell's own allocations (`RssAnon`) are a small part of it. So memory
here means the binary, and the binary means how much language there is.
There is no allocator trick left that would move it.

The row that is not a near-miss is the sixth. Returning a value through
`$( )` costs a fork per call in every shell; `:=` costs none, which is where
the gap between those two rows comes from. That is the argument for the
whole in-process design, in one line.

A full prompt with git branch, working-tree status and upstream distance cost
35 ms in a 2,600-file repository when it was measured — against 32 ms for
`git status --porcelain=v2 --branch` alone, with no fork on top.

## What it looks like

<!-- not run: a sampler -- it wants a JSON body, a TLS host and arguments -->
```sh
h[users][omar][role]=admin                  # maps nest, no new syntax
json parse doc "$body"; json get doc .items[0].name

fn add(int a, int b) -> int { ret $((a + b)); }
sum := add 10 32                            # a result, without forking

[[ $line =~ ^([a-z]+)=(.*)$ ]] && echo "${M[1]} is ${M[2]}"

exec 3<>/dev/tls/api.example.com/443        # sockets are descriptors
opt -o --output out path!  "Where to write" # declared arguments
args "$@"
```

## Documentation

| | |
|---|---|
| [From bash to hibr, in ten minutes](docs/tutorial.md) | **Start here**: install, then each thing hibr adds, one checked example each |
| [The language](docs/language.md) | The whole language, and every place it differs from bash |
| [Builtins](docs/builtins.md) | Every one, what each takes and what it gives back |
| [hibr, for a language model](docs/llm.md) | The whole language on one page, for a model to read; `llms.txt` points to it |
| [The desktop](docs/desktop.md) | HUI, the Hybrid User Interface: windows, menus and applications in a terminal, text and pictures alike, all of it hibr -- a first hour, in five pictures |
| [Everything else](docs/README.md) | Data, networking, the prompt, interactive use, full-screen programs, the desktop, modules, deployment, testing |
| `man hibr` | Every flag, environment variable, file and exit status |

Every example in these pages is run on every build and its output compared
with what the page prints (`tests/531-doc-examples.t`), so the documentation
cannot quietly drift from the shell.

## Deliberate differences from bash

Each has a record of its own explaining the reasoning and the cost, all
indexed in [the decisions](docs/adr/README.md). The ones met first:

- [`set -e` is scoped](docs/adr/0002-errexit-is-scoped.md): a failure inside
  a function called from a condition still stops the script, and a failing
  stage of a pipeline fails it, `pipefail` or not; `set -o pipefail` gives
  `$?` bash's rightmost failing stage.
- [A quoted subscript is a literal key](docs/adr/0006-arrays-are-sparse-maps.md),
  `h["content-type"]`; arrays are sparse maps, and maps nest.
- [Regex captures go to `M`](docs/adr/0004-regex-captures-go-to-M.md), and
  `=~` fills `BASH_REMATCH` as well.
- [`ret` does not print](docs/adr/0005-results-travel-in-a-slot.md);
  functions hand back a value through `:=` without forking.
- [Brace expansion is literal-only](docs/adr/0007-brace-expansion-is-literal.md)
  — `{$a,$b}` is left as written.

## Not implemented

bash's compound coprocess, `coproc name { …; }`: hibr's `coproc` takes a
command, `coproc name cmd args…` -- see
[0018](docs/adr/0018-a-coprocess-is-an-endpoint.md).
The line editor draws right-to-left text in display order, but its cursor
keys move in logical order: left and right step through Arabic text as it was
typed, not as it reads on the screen.

## Source layout

| | |
|---|---|
| [`include/`](include/) | Public header and module ABI, internal declarations, regex declarations |
| [`src/`](src/) | The shell itself — lexer, parser, expansion, execution, builtins, editor, networking |
| [`mods/`](mods/) | Reference modules, including the prompt and its git implementation |
| [`programs/`](programs/) | What is written in hibr and installed beside it: the desktop, `catalogue`, `contacts`, `please` and the root helpers polkit runs |
| [`packaging/`](packaging/) | The deb, rpm, Arch, AUR and Homebrew builds, the polkit policy, and `ships`, the list of what the package's desktop carries |
| [`tools/`](tools/) | What builds, measures and documents the tree: the screenshot renderer, table generators, `measure.py` |
| [`tests/`](tests/) | The harness, the scripts compared against bash or recorded, the full-screen suites, and the suite hibr runs on itself |
| [`examples/`](examples/) | Complete scripts showing the pieces working together |
| [`docs/`](docs/) | Everything above, in detail |

Conventions for working on the code — naming, memory discipline, and the traps
already found — are in [CLAUDE.md](CLAUDE.md) and, by
subject, [docs/traps](docs/traps/README.md). History is in
[CHANGELOG.md](CHANGELOG.md).

## Licence

LGPL-3.0-or-later: the GNU Lesser General Public License, version 3 or any
later version. See [LICENSE](LICENSE), and [COPYING](COPYING) for the GNU
General Public License it adds its permissions to.

The name "hibr" is a trademark of Omar Sakka. The licence covers the code,
not the name: a modified version or a fork is welcome under the LGPL with a
name of its own. See [TRADEMARKS](TRADEMARKS).
