# Decisions

hibr is bash-flavoured, not bash-compatible. Where it diverges it does so on
purpose, and this is where those purposes are written down — one record per
decision, in the order they were taken.

A record states what the situation was, what was decided, and what that
decision costs. The cost matters as much as the benefit; a decision with no
downside is usually a decision nobody had to make.

| | | |
|---|---|---|
| [0001](0001-build-with-tcc-and-no-dependencies.md) | Build with tcc, depend on libc and libdl only | accepted |
| [0002](0002-errexit-is-scoped.md) | `set -e` is scoped to the tested pipeline | accepted |
| [0003](0003-arithmetic-status-is-a-value.md) | `((expr))` yields a value, not a failure | accepted |
| [0004](0004-regex-captures-go-to-M.md) | Regex captures land in `M` (and, since 0.65, `BASH_REMATCH`) | accepted, amended |
| [0005](0005-results-travel-in-a-slot.md) | `ret` does not print; results travel in a slot | accepted |
| [0006](0006-arrays-are-sparse-maps.md) | Arrays are sparse maps | accepted |
| [0007](0007-brace-expansion-is-literal.md) | Brace expansion is literal-only | accepted |
| [0008](0008-globstar-is-always-on.md) | `**` is always on and never follows symlinks | accepted |
| [0009](0009-strict-expansion-is-opt-in.md) | Strict expansion is opt-in | accepted |
| [0010](0010-tls-verifies-and-is-dlopened.md) | TLS verifies by default, and libssl is loaded on demand | accepted |
| [0011](0011-args-exits-only-at-top-level.md) | `args` ends the script only at the top level | accepted |
| [0012](0012-prompt-is-an-in-process-hook.md) | The prompt comes from an in-process hook | accepted |
| [0013](0013-prompt-config-uses-the-map-model.md) | Prompt configuration uses the shell's own map model | accepted |
| [0014](0014-read-git-objects-natively.md) | Read git's object store natively rather than forking git | accepted |
| [0015](0015-the-name-is-hibr.md) | The name is hibr | superseded |
| [0016](0016-privileges-are-dropped-never-gained.md) | Privileges are given up, never taken | accepted |
| [0017](0017-one-namespace-for-options.md) | One namespace for options, and extglob is always on | accepted |
| [0018](0018-a-coprocess-is-an-endpoint.md) | A coprocess is an endpoint like any other | accepted |
| [0019](0019-the-console-display-assumes-xterm.md) | The console display assumes an xterm and skips terminfo | accepted |
| [0020](0020-windows-are-drawn-not-composited.md) | Windows are painted back to front; an app is a hibr file | accepted |
| [0021](0021-lengths-and-slices-count-characters.md) | `${#s}` and `${s:i:n}` count characters, not bytes | accepted |
| [0022](0022-the-reading-is-now-highly-intuitive-bash-like-runtime.md) | The reading is now Highly Intuitive Bash-like Runtime | accepted |
| [0023](0023-strict-is-per-file.md) | Strict checks are asked for per file | accepted |
| [0024](0024-a-type-can-allow-empty.md) | A type ending in `?` also accepts empty | accepted |
| [0025](0025-agent-mode.md) | Agent mode: JSON errors, `set -u`, strict expansion, no terminal, timeouts | accepted |
| [0026](0026-a-script-runs-as-it-is-read.md) | A script runs as it is read; `checkfirst` parses it whole first | accepted |
| [0027](0027-a-dry-run-refuses-what-it-cannot-show-is-harmless.md) | A dry run refuses what it cannot show is harmless | accepted |
| [0028](0028-a-theme-is-data.md) | A theme is data, kept as JSON | accepted |
| [0029](0029-mkdir-and-rm-are-builtins.md) | mkdir, rm and mv are builtins | accepted |
| [0030](0030-text-direction-and-shaping-come-from-one-unicode-version.md) | Text direction and shaping come from one Unicode version, in a module | accepted |
| [0031](0031-the-console-draws-right-to-left-text-in-display-order.md) | The console draws right-to-left text in display order | accepted |
| [0032](0032-the-desktop-is-translated-at-its-widgets.md) | The desktop is translated at its widgets, English as the key | accepted |
| [0033](0033-the-layout-mirrors-as-a-layer-over-the-settings.md) | The layout mirrors as a layer over the settings | accepted |
| [0034](0034-calendar-systems-are-data.md) | Calendar systems are data, in a folder | accepted |
| [0035](0035-prayer-methods-are-data.md) | Prayer methods are data, in a folder | accepted |
| [0036](0036-vault-keys-stay-in-the-module.md) | A vault's keys stay in the module; the client is a script | accepted |
| [0037](0037-a-picture-is-a-region-the-display-owns.md) | A picture is a region the display owns | accepted |
| [0038](0038-the-slot-takes-a-programs-output-too.md) | `:=` takes a command's result, whatever kind of command it is | accepted |
| [0039](0039-an-interactive-login-shell-reads-both.md) | An interactive login shell reads the profile *and* the rc file | accepted |
| [0040](0040-a-module-may-answer-a-command.md) | A module may answer a command, and a setting says from which end | accepted |
| [0041](0041-an-app-is-a-folder-of-files-a-bundle-is-how-it-travels.md) | An app is a folder of files; a bundle is how it travels | accepted |
| [0042](0042-the-smaller-picture-encoding-is-not-the-default.md) | The smaller picture encoding is not the default | accepted |
| [0043](0043-source-honours-a-local-scheme.md) | `source` honours a scheme that says it is local | accepted |
| [0044](0044-a-module-can-be-installed.md) | A module can be installed, and the index is where the line is drawn | accepted |
| [0045](0045-a-thing-has-a-scope.md) | A thing has a scope, and the scope says where it lives | accepted |
| [0046](0046-an-installable-reaches-only-what-every-scope-has.md) | An installable reaches only what every scope has | accepted |
| [0047](0047-what-the-package-ships.md) | What the package ships is one list, and a part goes where its owner goes | accepted |
| [0048](0048-a-menu-bar-item-is-a-file-and-a-bundle-is-a-list.md) | A menu bar item is a file, and a bundle is a list of entries | accepted |
| [0049](0049-every-callback-has-a-budget.md) | Every callback has a budget | accepted |
| [0050](0050-apps-in-processes-of-their-own.md) | Apps in processes of their own | step 1 accepted |
| [0051](0051-read-takes-a-datagram-whole.md) | read takes a datagram whole | accepted |
| [0052](0052-a-sheets-formulas-are-contained.md) | A sheet's formulas are contained, and full access is per sheet | accepted |
| [0053](0053-files-reaches-anywhere-through-locations.md) | Files reaches anywhere through locations | accepted |
| [0054](0054-what-the-desktop-writes-is-data.md) | What the desktop writes for itself is data | accepted |
| [0055](0055-tcc-compiles-the-system-linker-links.md) | tcc compiles, the system linker links | accepted |
| [0056](0056-the-language-explains-itself.md) | The language explains itself -- an `inspect` module | accepted |
| [0057](0057-a-shortcut-is-the-chords-it-is-written-as.md) | A shortcut is the chords it is written as | accepted |
| [0058](0058-the-catalogue-has-sources.md) | The catalogue has sources | proposed |
| [0059](0059-an-entry-has-versions.md) | An entry has versions, and going back is a verb | proposed |
| [0060](0060-a-native-build-says-what-it-needs.md) | A native build says what it needs to load | proposed |
| [0061](0061-an-entry-says-what-it-needs.md) | An entry says what it needs, and one resolver answers | proposed |
| [0062](0062-the-catalogue-has-a-native-half.md) | The catalogue has a native half, the `pkg` module | proposed |
| [0063](0063-a-declared-variable-is-set.md) | A declared variable is set | accepted |
| [0064](0064-glyph-sets-reach-each-displays-blit.md) | Glyph sets reach each display's Blit through that display | accepted |
| [0065](0065-a-cell-keeps-its-face.md) | A cell keeps its face, and the pen's face travels beside the display | accepted |
| [0066](0066-builtin-output-goes-out-as-the-command-ends.md) | A builtin's output goes out as the command ends, and `autoflush` says so | accepted |
| [0067](0067-what-the-desktop-owes-whoever-uses-it.md) | What the desktop owes whoever uses it, and whoever writes for it | accepted |
| [0068](0068-hibr-and-hui-become-two-things.md) | hibr and hui become two things, and three more | proposed |
| [0069](0069-how-hibr-is-tested.md) | How hibr is tested | accepted, being built |
| [0070](0070-smaller-differences-from-bash.md) | Smaller differences from bash, and what each costs | accepted |

---

[← documentation index](../README.md) · [← project README](../../README.md)
