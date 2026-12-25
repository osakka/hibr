# Faults already met

Each of these cost somebody an afternoon or more. They are kept so that nobody
makes one a second time: what happened, why, and what to do instead. They
aren't for reading through. Before a change, search the folder for the word
you are working on:

```text
hibr -c 'need lines; lines grep -C 4 WORD docs/traps'
```

| subject | about |
|---|---|
| [The shell in C](shell.md) | the core: expansion, signals and children, arithmetic, builtins, and what a script meets of them |
| [Modules](modules.md) | loading, interfaces, names, what a module must not do |
| [Terminals, keys and the mouse](terminal.md) | escape sequences, decoding keys, sizes, the emulator |
| [Pictures](pictures.md) | kitty and sixel, the wallpaper, shadows, what a terminal can draw |
| [Held sessions](hold.md) | detaching, displays, restart, the supervisor |
| [The desktop](desktop.md) | windows, menus, panes, widgets, settings, drawing only what changed |
| [Applications](apps.md) | the browser, mail, calendars, the vault, film |
| [Packages and the catalogue](catalogue.md) | what is installed, where it lands, how it is updated |
| [Tests](tests.md) | what makes a check worthless, slow or wrong now and then |
| [Measured, and left open](measured.md) | speeds and sizes, and what was weighed and not done |

**Adding one.** A bullet under its subject, beginning with the rule in bold,
then what was seen and how it was found. Only what somebody competent would
still get wrong; what a test now makes impossible needs no entry. A rule that
has stopped being true is taken out in the same change that ends it.

---

[← documentation index](../README.md)
