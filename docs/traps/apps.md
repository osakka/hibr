# Applications: faults already met

Here: the browser, mail, calendars, the vault, film. Search for the word you are working on.

- **YouTube's page data arrives after it says it has loaded.**
  `ytInitialData` is set by a script a moment after `web wait` returns, so
  a read on load gets nothing; and a search tab that navigates keeps the
  last page's data until the new one replaces it. The app clears it before
  `web go` and polls for it from `_draw` with `dt_want`, never blocking.
- **Chromium is shared, and the pipe watch is not the same as the
  browser.** The Browser watches the web module's pipe and drains it in
  `_idle`; the last Browser window must unwatch it even while a YouTube
  window lives on (nobody else drains it: a spin), but must not `web quit`
  until neither app has a window left.
- **A headless browser that says so is treated as a robot.** The web
  module's Chromium announced itself as `HeadlessChrome` with
  `navigator.webdriver` true, and YouTube's player stopped about a minute
  into its most-guarded videos with "Something went wrong" -- five runs in
  five, at the same second; with an ordinary user agent and no automation
  flag, none. The player here kept playing what was already buffered and
  then froze, which looked like our decoder. Measure the page's own state
  (`getPlayerState`, its `.ytp-error`) beside ours before blaming the
  player; and the app now reloads and resumes when the page gives up.
- **A job is a sync only if it says so.** Contacts' `pe_running` asked
  whether any unfinished job belonged to a server, and Calendar's mail
  sends run as jobs for a server too -- so a sync asked for while an
  invitation was going out was taken as already running, marked "again",
  and never started: the "again" is only acted on when a *sync* finishes.
  The queued change sat there until the next timed sync. It checks
  the kind now (`dt_jobrunning pim:sync`, over `DTJ`); anything else that asks "is X running" of
  a shared job table has to ask about the kind as well as the owner.
- *The next four traps are the vault client's, written when it was hibr's
  `vw`; since 0.99.600 it is `hv` in its own repository, hibr-vault, with
  `tests/hv.py`, `hv_crypto.py` and `bwserve.py` (owner, 2026-12-08).*
- **A key that arrives in the reply you are trying to get cannot encrypt the
  thing that gets it.** The vault's two-factor work (Gitea #156, 0.99.146)
  keeps a *remembered device* token so a later login asks nothing -- and the
  obvious place for it, `vwk enc` beside the refresh token, is the one place
  it cannot go: that uses the vault's key, which comes back in the very
  token reply the remembered device is being sent to obtain. In the clear
  was the other option, and it hands the second factor to anyone who can
  read the account file. `vwk menc`/`mdec` use the key the **master
  password** makes, which `vwk hash` leaves in memory and `vwk open`
  *spends* -- so the store has to happen **before** the open, which is a
  line order, not a comment. When something has to be read earlier than the
  key that would protect it, look for a key that exists earlier rather than
  dropping the protection.
  Two refusals look alike and must not be treated alike: a server that has
  forgotten a remembered device answers with **the provider list again**,
  where a wrong code is a **401** and a wrong password is a 400 with **no
  provider list**. Telling them apart by the status alone throws a good
  token away on a mistyped password, and in a desktop that reads as
  two-factor being broken.
  Two bugs on the way, both already in this file in other clothes.
  `${m["TwoFactorProviders"]+x}` is **empty when the entry holds only a
  map**, and a JSON array *is* a map -- so "two factor required" read as
  "wrong password" until the first element was asked about. And
  `cmd || { ok=0; st=$?; }` reads **the assignment's** status: an assignment
  is a command, and `$?` is already 0 by the time it is read. `st=$?` first.
- **A copied secret is not clipboard history.** `dt_clipset` keeps every
  copy in `DT_CH`, which is written to the state folder -- so the vault's
  passwords would have been saved in the clear by the act of copying one.
  The kind `secret` is set for them: the clipboard itself is set and sent
  to the terminal, and nothing is kept. `wm/vault.hibr`'s ticker clears it
  again after `DT_VWCLEAR` seconds, and only while the clipboard is still
  the secret it put there -- a later ordinary copy cancels the clear
  rather than being wiped by it.
- **A restart must come before the bytes it restarts for, never after.**
  The YouTube app took the tap's bytes and then, seeing a reset in the
  same take, restarted its player -- which drops whatever the pipe readers
  have already pulled in, sometimes including the new stream's init
  segment, and the player then waited for ever on an init YouTube never
  sends twice. `web take` stops at a reset and hands it over alone, so
  the restart happens first. It showed in about one run in four under
  load, as "Loading..." at 0:00, and never alone.
- **A step starts from what was last set, not from what was last drawn**
  (0.99.629). A Control Panel row held its value as the last drawing left
  it, so five quick arrows moved one step. No check saw it: each pressed one
  key and waited. Press keys faster than a frame (`key right right right` in
  a walk) wherever a key changes a value.

---

[← the subjects](README.md) · [← documentation index](../README.md)
