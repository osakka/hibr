#!/usr/bin/env python3
"""Drive the Mail app through a pseudo terminal, against tests/mailserve.py.

The server is in this process, so a check can look at what the app did to
the mailbox -- a star, an archive, a sent message -- as well as at the
screen. Nothing here reaches the network or the owner's own accounts: the
account file and the store are in a folder of the run's own.
Run it directly:  python3 tests/mailapp.py [path-to-hibr]
"""
import base64, os, re, sys, subprocess, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screen as sx
import slow
from screen import Term, check, report, load, tree, press, release
import mailserve as ms

# The messages are of October 2026; Mail writes a day of another year with its year.
OCT = "Oct " if time.strftime("%Y") == "2026" else "/10/26"
OCT2 = "Oct 2" if OCT == "Oct " else "2/10/26"

if len(sys.argv) > 1:
    sx.HIBR = os.path.abspath(sys.argv[1])
SLOW = slow.by(4)
D = tempfile.mkdtemp(prefix="hibr-mailapp-")
if os.environ.get("V"):
    print("in", D)
A = "[Gmail]/All Mail"


def msg(frm, subj, body, date, ctype="text/plain", mid=None, extra=""):
    return ("From: %s\r\nTo: Pat <pat@example.com>\r\nSubject: %s\r\nDate: %s\r\n"
            "Message-ID: <%s@x>\r\n%sContent-Type: %s; charset=utf-8\r\n\r\n%s"
            % (frm, subj, date, mid or abs(hash(subj)), extra, ctype, body))


def until(cond, secs=6.0):
    end = time.time() + secs * SLOW
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return cond()


def account(conf, name, port, smtp, extra=""):
    env = dict(os.environ, HIBR_MAIL_CONF=conf, HIBR_MODPATH=tree("build/mods"))
    subprocess.run([sx.HIBR, "-c", "need email; email account set %s -h 127.0.0.1 -p %d -S plain "
                    "-u pat -w 'right horse' -e pat@example.com -n 'Pat Doe' "
                    "-o 127.0.0.1 -q %d -T plain %s" % (name, port, smtp, extra)],
                   env=env, check=True)


def session(conf, tag, extra=None):
    data = os.path.join(D, tag)
    sess = os.path.join(D, tag + ".hibr")
    open(sess, "w").write("%s. %s\ndt_regload %s\ndt_open\ndt_new Mail 26 100 1 2 mail\ndt_run\ndt_close\n" % (
        load("console", "email", "db", "html", "img"), tree("programs/desktop/desktop.hibr"),
        tree("programs/desktop/apps/Internet/mail.hibr")))
    return Term(sess, rows=30, cols=104, settle=1.5,
                env=dict({"HIBR_MAIL_CONF": conf, "XDG_DATA_HOME": data}, **(extra or {})))


def look(t, secs=0.6):
    t.collect(secs * SLOW)
    return t.screen()


def waitfor(t, text, secs=8.0):
    """The screen once it shows text, or as it is when the time is up."""
    end = time.time() + secs * SLOW
    while True:
        sc = look(t, 0.3)
        if sc.find(text) or time.time() > end:
            return sc


def click(t, sc, text, minrow=0):
    pos = sc.find_from(text, minrow)
    if not pos:
        return False
    r, c = pos
    t.send(press(r, c + 1), 0.1)
    t.send(release(r, c + 1), 0.4)
    return True


# --- a Gmail account ---------------------------------------------------------

box = ms.Box(gmail=True)
zoe = box.add(A, msg("Zoë Ünal <zoe@example.org>", "Lunch on Friday?",
                     "Hi Pat,\r\n\r\nAre you free for lunch on Friday? There is a new place on the corner.\r\n\r\nZoë",
                     "Fri, 2 Oct 2026 12:15:00 +0000"), labels=["\\Inbox", "\\Important"], thrid=7)
box.add(A, msg("Pat <pat@example.com>", "Re: Lunch on Friday?", "Yes! 12:30?\r\n\r\n> Are you free for lunch on Friday?",
               "Fri, 2 Oct 2026 13:00:00 +0000"), flags=["\\Seen"], labels=["\\Sent"], thrid=7)
gh = box.add(A, msg("GitHub <noreply@github.com>", "[hibr] Build passed",
                    "All checks have passed.\r\nhttps://github.com/osakka/hibr/actions",
                    "Sat, 3 Oct 2026 08:00:00 +0000"), labels=["\\Inbox", "Work"], thrid=8)
box.add(A, "From: Shop <deals@shop.example>\r\nTo: pat@example.com\r\nSubject: =?utf-8?q?50=25_off_everything?=\r\n"
        "Date: Wed, 30 Sep 2026 10:00:00 +0000\r\nContent-Type: text/html; charset=utf-8\r\n\r\n"
        "<html><body><h1>Big sale</h1><p>Everything is <b>50% off</b> until Sunday. "
        "<a href=\"https://shop.example/sale\">Shop now</a></p></body></html>\r\n",
        flags=["\\Seen"], labels=["Promotions"], thrid=9)
port = ms.serve("imap", box)
smtp = ms.serve("smtp", box)
conf = os.path.join(D, "gmail.conf")
account(conf, "'Home Mail'", port, smtp)
t = session(conf, "gmail")
sc = waitfor(t, "Zoë Ünal, me (2)")
check("the first sync lists the inbox's conversations, newest first",
      sc.find("[hibr] Build passed") and sc.find("Zoë Ünal, me (2)")
      and sc.find("[hibr] Build passed")[0] < sc.find("Zoë Ünal, me (2)")[0], sc)
check("a conversation is named by its first message, not by a reply's Re:",
      sc.find("Lunch on Friday? - Yes! 12:30?"), sc)
check("the sidebar has the standard views and the account's labels",
      all(sc.find(x) for x in ("Inbox", "Starred", "Important", "All Mail", "Work", "Promotions")), sc)
check("the inbox counts its two unread conversations", sc.find("Inbox           2"), sc)

t.keys([b"o"])
sc = waitfor(t, "Back")
check("o opens a conversation: its subject, its sender, its text, a link",
      sc.find("[hibr] Build passed") and sc.find("GitHub <noreply@github.com>")
      and sc.find("All checks have passed.") and sc.find("https://github.com/osakka/hibr/actions"), sc)
check("reading a conversation marks it read on the server",
      until(lambda: "\\Seen" in gh.flags), gh.flags)
check("and the inbox's count goes down", look(t).find("Inbox           1"))

t.keys([b"u", b"j", b"o"])
sc = waitfor(t, "Pat <pat@example.com>")
check("a conversation holds the reply that lives only in Sent",
      sc.find("Zoë Ünal <zoe@example.org>") and sc.find("Pat <pat@example.com>"), sc)
check("blank lines in a plain message keep its paragraphs apart",
      sc.find("Hi Pat,") and sc.row(sc.find("Hi Pat,")[0] + 1)[sc.find("Hi Pat,")[1]:].strip("·│ ") == ""
      and sc.find("Are you free for lunch on Friday? There is")[0] == sc.find("Hi Pat,")[0] + 2, sc)
check("a reply's quoted line is drawn as a quote", sc.find("│ Are you free for lunch"), sc)

t.keys([b"u", b"k", b"s"])
check("s stars a conversation on the server", until(lambda: "\\Flagged" in gh.flags), gh.flags)
t.keys([b"e"])
check("e archives: the inbox label comes off on the server",
      until(lambda: "\\Inbox" not in gh.labels), gh.labels)
sc = look(t)
check("and the conversation leaves the inbox", not sc.find("[hibr] Build passed"), sc)
t.keys([b"g", b"s"])
sc = look(t)
check("g s shows the starred conversation, archived or not", sc.find("[hibr] Build passed"), sc)

click(t, sc, "Promotions", 4)
sc = look(t)
check("a label in the sidebar shows its conversations, subject decoded",
      sc.find("50% off everything"), sc)
t.keys([b"o"])
sc = waitfor(t, "Big sale")
check("an HTML message is laid out: its heading and its text, the markup gone",
      sc.find("Big sale") and sc.find("Everything is 50% off until Sunday. Shop now")
      and not sc.find("<b>"), sc)
# Copy takes the open conversation as it reads (#372).
t.keys([b"\x1bc"])
m = re.findall(rb"\x1b\]52;c;([A-Za-z0-9+/=]*)\x07", t.out)
c = base64.b64decode(m[-1]).decode("utf8", "replace") if m else ""
check("Copy in the reader takes the conversation: its subject, sender and text",
      c.startswith("50% off everything") and "Big sale" in c
      and "Everything is 50% off until Sunday" in c and "<b>" not in c, c)

t.keys([b"u", b"g", b"i", b"l"])
sc = look(t)
check("l offers the account's labels", sc.find("Work") and sc.find("Promotions"), sc)
t.keys([b"\r"])
check("and the one chosen is put on the conversation on the server",
      until(lambda: "Work" in zoe.labels), zoe.labels)
# The list ticks what is already so, as every list does (Gitea #558): the
# label just given is ticked the next time it opens.
t.keys([b"l"])
sc = look(t)
check("l's list ticks the labels the conversation already has",
      sc.find("✓ Work") or sc.find("✔ Work"), sc)
t.keys([b"\x1b"])
t.keys([b"r"])
sc = waitfor(t, "Re: Lunch on Friday?")
check("r answers the newest message someone else sent, not the account's own reply",
      sc.find("To:      Zoë Ünal <zoe@example.org>") and sc.find("Subject: Re: Lunch on Friday?"), sc)
check("its text quoted below, blank lines and all",
      sc.find("On %s, Zoë Ünal wrote:" % OCT2) and sc.find("> Hi Pat,")
      and sc.row(sc.find("> Hi Pat,")[0] + 1)[sc.find("> Hi Pat,")[1]:].strip("│ ·") == ">"
      and sc.find("> Are you free for lunch")[0] == sc.find("> Hi Pat,")[0] + 2, sc)
t.keys([b"Lovely.", b"\x1b", b"\r"])
check("a reply is sent in its thread: In-Reply-To names the message answered",
      until(lambda: len(box.sent) == 1, 10)
      and "In-Reply-To: <" in box.sent[0]["raw"] and "References: <" in box.sent[0]["raw"],
      box.sent and box.sent[0]["raw"])
look(t, 1.0)
t.keys([b"c"])
sc = waitfor(t, "New Message")
check("c opens a new message", sc.find("To:") and sc.find("Subject:"), sc)
t.keys([b"zoe@example.org", b"\t", b"\t", b"\t", b"See you there", b"\r", b"Friday it is.", b"\t", b"\t", b"\r"])
check("Send hands the message to the SMTP server", until(lambda: len(box.sent) == 2, 10), box.sent)
raw = box.sent[1]["raw"] if len(box.sent) > 1 else ""
check("to the recipient, with its subject, its text and the account's name",
      len(box.sent) > 1 and box.sent[1]["to"] == ["zoe@example.org"] and "Subject: See you there" in raw
      and "Friday it is." in raw and "Pat Doe <pat@example.com>" in raw, raw)
sc = look(t, 1.0)
check("the compose window closes once it is sent", not sc.find("┤ See you there ├"), sc)
t.keys([b"g", b"a", b"/", b"lunch friday", b"\r"])
sc = look(t)
check("/ searches every word, in the senders, subjects and text",
      sc.find("Lunch on Friday?") and not sc.find("[hibr] Build passed") and not sc.find("50% off"), sc)
t.keys([b"/", b"\x1b"])
sc = look(t)
check("escape puts every conversation back", sc.find("Lunch on Friday?") and sc.find("50% off"), sc)
t.keys([b"g", b"i"])
box.add(A, msg("Ana <ana@example.net>", "Pushed to you", "Arrived while the app was watching.",
               "Sun, 4 Oct 2026 07:00:00 +0000"), labels=["\\Inbox"], thrid=10)
sc = waitfor(t, "Pushed to you", 15)
check("new mail is pushed: IDLE wakes a sync, and the list shows it unasked", sc.find("Pushed to you"), sc)
t.quit(b"qy", 1.5)

# --- a plain IMAP server ------------------------------------------------------

box2 = ms.Box()
box2.add("INBOX", msg("Ana <ana@example.net>", "Minutes", "The minutes are attached.",
                      "Thu, 1 Oct 2026 09:30:00 +0000", mid="minutes"))
box2.add("Sent", msg("Pat <pat@example.com>", "Re: Minutes", "Thanks!",
                     "Thu, 1 Oct 2026 10:00:00 +0000", extra="In-Reply-To: <minutes@x>\r\nReferences: <minutes@x>\r\n"),
         flags=["\\Seen"])
box2.add("Archive", msg("Bo <bo@example.net>", "Old thing", "From the archive.",
                        "Tue, 29 Sep 2026 09:30:00 +0000"), flags=["\\Seen"])
conf2 = os.path.join(D, "plain.conf")
account(conf2, "work", ms.serve("imap", box2), ms.serve("smtp", box2))
t = session(conf2, "plain")
sc = waitfor(t, "Minutes")
check("an ordinary IMAP server lists its inbox", sc.find("Ana") and sc.find("Minutes"), sc)
check("and its folders stand in for labels", sc.find("Archive"), sc)
check("a reply in Sent joins its conversation", sc.find("Ana, me (2)"), sc)
box2.drop_stores = 1
t.keys([b"s"])
sc = waitfor(t, "connection was lost")
check("a connection lost while pushing a change says so", sc.find("connection was lost"), sc)
check("and the change is kept: still starred here, still queued for the server",
      sc.find("✱ Ana, me (2)") and not [m for m in box2.folders["INBOX"] if "\\Flagged" in m.flags], sc)
t.keys([b"R"])
check("the next sync delivers it", until(lambda: [m for m in box2.folders["INBOX"] if "\\Flagged" in m.flags]),
      [m.flags for m in box2.folders["INBOX"]])
look(t, 1.0)
t.keys([b"#"])
check("# moves a conversation to the server's Trash",
      until(lambda: len(box2.folders["Trash"]) == 1 and not [m for m in box2.folders["INBOX"] if "\\Deleted" not in m.flags]),
      {f: len(v) for f, v in box2.folders.items()})
check("but leaves the reply in Sent where it was", len(box2.folders["Sent"]) == 1,
      {f: len(v) for f, v in box2.folders.items()})
t.quit(b"qy", 1.5)

# --- a POP mailbox --------------------------------------------------------------

box3 = ms.Box()
box3.pop = [{"uid": "p-1", "raw": msg("Cy <cy@example.net>", "Popped", "Down the pipe.",
                                      "Thu, 1 Oct 2026 08:00:00 +0000").encode()},
            {"uid": "p-2", "raw": msg("Di <di@example.net>", "Also popped", "Second.",
                                      "Fri, 2 Oct 2026 08:00:00 +0000").encode()}]
conf3 = os.path.join(D, "pop.conf")
account(conf3, "home", ms.serve("pop", box3), ms.serve("smtp", box3), "-k pop")
t = session(conf3, "pop")
sc = waitfor(t, "Also popped")
check("a POP mailbox is downloaded into the inbox", sc.find("Popped") and sc.find("Also popped"), sc)
t.keys([b"o"])
sc = waitfor(t, "Second.")
check("and read offline, whole", sc.find("Di <di@example.net>") and sc.find("Second."), sc)
t.keys([b"u", b"#"])
check("# deletes it from the POP server", until(lambda: [m["uid"] for m in box3.pop] == ["p-1"]),
      [m["uid"] for m in box3.pop])
t.keys([b"g", b"i"])
sc = look(t, 1.0)
check("and the inbox keeps the other", sc.find("Popped") and not sc.find("Also popped"), sc)
click(t, sc, "Trash", 4)
sc = look(t)
check("while the copy here waits in Trash", sc.find("Also popped"), sc)
t.keys([b"c"])
waitfor(t, "New Message")
t.keys([b"cy@example.net", b"\t", b"\t", b"\t", b"From home", b"\r", b"Hi.", b"\t", b"\t", b"\r"])
check("a POP account sends through its SMTP server", until(lambda: len(box3.sent) == 1, 10), box3.sent)
sc = look(t, 1.0)
click(t, sc, "Sent", 4)
sc = waitfor(t, "From home")
check("and keeps what it sent in a Sent folder of its own", sc.find("From home - Hi."), sc)
t.quit(b"qy", 1.5)

# --- the account dialog -----------------------------------------------------------

conf4 = os.path.join(D, "dialog.conf")
sess = os.path.join(D, "dialog.hibr")
open(sess, "w").write("%s. %s\ndt_regload %s\nCP_PANEDIRS+=(\"%s\")\ncp_panes\ndt_open\ndt_instfn mlad_show\ndt_run\ndt_close\n" % (
    load("console", "email", "db"), tree("programs/desktop/desktop.hibr"),
    tree("programs/desktop/system/panel.hibr"), tree("programs/desktop/control-panel")))
t = Term(sess, rows=30, cols=100, settle=1.5, env={"HIBR_MAIL_CONF": conf4, "XDG_DATA_HOME": D})
# The dialog is drawn by the pane's own process: wait for its fields, not
# its frame, which the desktop draws first.
sc = waitfor(t, "Password:")
check("Add Account opens its dialog, and the desktop lives", sc.find("Account name:") and sc.find("Password:"), sc)
# The login is its own field (Gitea #157): `email account set -u` has always
# taken one, and the dialog never offered it, so every account the desktop
# made logged in as its address and a server wanting a bare username could
# not be used at all. Empty means "the same as the address", which is what
# the module does with one it is not given -- so the row says so rather than
# sitting blank.
lg = sc.find("Login:")
check("the dialog asks for a login, and says an empty one follows the address",
      lg is not None and "(from the address)" in sc.row(lg[0]), sc)
# name, address, *other addresses*, login, your name, password -- the tab
# order is the dialog's own and shifts whenever a row is added, which is
# what this walk has to follow.
t.keys([b"Home Email", b"\t", b"pat@example.com", b"\t", b"", b"\t", b"pat.doe", b"\t",
        b"Pat Doe", b"\t", b"secret"] + [b"\t"] * 8 + [b"\r"])
sc = look(t)
check("a server it cannot work out from the address is asked for, not guessed",
      sc.find("no server given") and not os.path.exists(conf4), sc)
em = sc.find("Email address:")
if em:
    t.send(press(em[0], em[1] + 40), 0.1); t.send(release(em[0], em[1] + 40), 0.3)
t.keys([b"\x1b[F"] + [b"\x7f"] * len("example.com") + [b"gmail.com"])
click(t, look(t), "Save ", 4)
check("an address at Gmail saves, Gmail's servers filled in",
      until(lambda: os.path.exists(conf4) and "imap.gmail.com" in open(conf4).read()),
      open(conf4).read() if os.path.exists(conf4) else "no file")
saved = open(conf4).read() if os.path.exists(conf4) else ""
check("and the login it was given is what was stored, not the address",
      "pat.doe" in saved and "pat@gmail.com" in saved, saved)
t.quit(b"qy", 1.5)

# Opening that account again shows the login back, where an account that
# never had one shows the hint instead -- the module resolves an empty login
# to the address when it writes the account, so reading it back without that
# rule would put the address in the field and make it look typed.
sess5 = os.path.join(D, "dialog2.hibr")
open(sess5, "w").write("%s. %s\ndt_regload %s\nCP_PANEDIRS+=(\"%s\")\ncp_panes\ndt_open\n"
                       "dt_instfn mlad_show 'Home Email'\ndt_run\ndt_close\n" % (
    load("console", "email", "db"), tree("programs/desktop/desktop.hibr"),
    tree("programs/desktop/system/panel.hibr"), tree("programs/desktop/control-panel")))
t = Term(sess5, rows=30, cols=100, settle=1.5,
         env={"HIBR_MAIL_CONF": conf4, "XDG_DATA_HOME": D})
sc = waitfor(t, "Login:")
lg = sc.find("Login:")
check("re-opening the account shows the login it was saved with",
      lg is not None and "pat.doe" in sc.row(lg[0]), sc)
t.quit(b"qy", 1.5)

conf5 = os.path.join(D, "nologin.conf")
subprocess.run([sx.HIBR, "-c", "need email; email account set plain -h h.example.com "
                "-e sam@example.com -w x"], capture_output=True, text=True,
               env=dict(os.environ, HIBR_MAIL_CONF=conf5,
                        HIBR_MODPATH=tree("build/mods")))
sess6 = os.path.join(D, "dialog3.hibr")
open(sess6, "w").write("%s. %s\ndt_regload %s\nCP_PANEDIRS+=(\"%s\")\ncp_panes\ndt_open\n"
                       "dt_instfn mlad_show plain\ndt_run\ndt_close\n" % (
    load("console", "email", "db"), tree("programs/desktop/desktop.hibr"),
    tree("programs/desktop/system/panel.hibr"), tree("programs/desktop/control-panel")))
t = Term(sess6, rows=30, cols=100, settle=1.5,
         env={"HIBR_MAIL_CONF": conf5, "XDG_DATA_HOME": D})
sc = waitfor(t, "Login:")
lg = sc.find("Login:")
check("an account that never had one still reads as following the address",
      lg is not None and "(from the address)" in sc.row(lg[0])
      and "sam@example.com" not in sc.row(lg[0]), sc)
t.quit(b"qy", 1.5)
out = subprocess.run([sx.HIBR, "-c", "%s. %s\ndt_regload %s\nCP_PANEDIRS+=(\"%s\")\ncp_panes\nown_=%s/mailset.hibr; dt_regload $own_; unset DT_RTHOST[\"$own_\"]; DT_LOADING=$own_ builtin . $own_\n"
                      "n := mailset_rows 1; i=0; while [ $i -lt $n ]; do echo \"${CP[1][$i][\"text\"]}|${CP[1][$i][\"val\"]}\"; i=$((i + 1)); done"
                      % (load("email"), tree("programs/desktop/desktop.hibr"), tree("programs/desktop/system/panel.hibr"),
                         tree("programs/desktop/control-panel"), tree("programs/desktop/control-panel"))],
                     capture_output=True, text=True,
                     env=dict(os.environ, HIBR_MAIL_CONF=conf4, XDG_CONFIG_HOME=os.path.join(D, "cfg"),
                              HIBR_MODPATH=tree("build/mods")))
check("the pane lists an account whose name has a space in it",
      "Home Email|pat@gmail.com" in out.stdout and "arithmetic" not in out.stderr, out.stdout + out.stderr)

# Mirrored (#68, ADR 0033): with a right-to-left language the sidebar is at
# the right, a row's date at its left, and an open conversation's sender
# right-aligned with the date at the left; Back is where it is drawn.
t = session(conf, "gmail", {"DT_LANG": "xy"})
sc = waitfor(t, "Lunch on Friday?")
inbox = sc.find("Inbox")
row = [sc.row(r) for r in range(30) if "Lunch on Friday?" in sc.row(r)]
check("mirrored, the sidebar is at the right and a row's date at its left",
      inbox is not None and inbox[1] > 80 and row and
      row[0].index(OCT) < row[0].index("Lunch") < row[0].index("Zo"), sc)
click(t, sc, "Lunch on Friday?")
sc = waitfor(t, "Back")
frm = sc.find("<zoe@example.org> Zo")
check("an open conversation puts its sender at the right, the date at the left",
      frm is not None and frm[1] > 50 and sc.row(frm[0]).index(OCT) < frm[1], sc)
click(t, sc, "Back")
sc = look(t)
check("and Back is where it is drawn", sc.find("Back") is None and
      sc.find("Lunch on Friday?") is not None, sc)
t.quit(b"qy", 1.5)

# --- several addresses on one account (Gitea #157) --------------------------
#
# Mail that arrived at, or was sent from, an alias is still mine: the thread
# reads "me" rather than naming me as a correspondent. Without it the same
# fixture reads "Zoë Ünal, Pat (2)", which is what this check is for.
box3 = ms.Box()
box3.add("INBOX", msg("Zoë Ünal <zoe@example.org>", "Tuesday?",
                      "Are you about on Tuesday?\r\n", "Mon, 5 Oct 2026 09:00:00 +0000"),
         thrid=21)
box3.add("INBOX", msg("Pat <pat@alias.org>", "Re: Tuesday?", "I am.\r\n",
                      "Mon, 5 Oct 2026 10:00:00 +0000"), flags=["\\Seen"], thrid=21)
p3 = ms.serve("imap", box3)
s3 = ms.serve("smtp", box3)
conf6 = os.path.join(D, "alias.conf")
account(conf6, "Aliased", p3, s3, extra="-a 'pat@alias.org, p.doe@example.com'")
t = session(conf6, "alias")
sc = waitfor(t, "Re: Tuesday?")
row = [sc.row(r) for r in range(30) if "Re: Tuesday?" in sc.row(r)]
check("a message from one of my other addresses still reads as me",
      row and " me " in row[0] and "Pat" not in row[0], (row, sc))
t.quit(b"qy", 1.5)

out = subprocess.run([sx.HIBR, "-c",
                      "%s. %s\nown_=%s; dt_regload $own_; unset DT_RTHOST[\"$own_\"]; DT_LOADING=$own_ builtin . $own_\nml_accounts\n"
                      "echo \"many=[${MLADDR[Aliased]}]\"\n"
                      "echo \"mine=${#MLMINE[@]}\"\n"
                      % (load("email", "db"), tree("programs/desktop/desktop.hibr"),
                         tree("programs/desktop/apps/Internet/mail.hibr"))],
                     capture_output=True, text=True,
                     env=dict(os.environ, HIBR_MAIL_CONF=conf6,
                              HIBR_MODPATH=tree("build/mods")))
check("the app knows every address of the account, and keeps the set to match on",
      "pat@example.com" in out.stdout and "pat@alias.org" in out.stdout
      and "mine=3" in out.stdout, out.stdout + out.stderr)



# --- drafts (Gitea #74) -------------------------------------------------------
#
# A message being written was lost when its window closed. It is saved to the
# account's own Drafts folder now -- by hand from the File menu, by itself
# after DT_MAILDRAFT seconds, and on the way out -- and reopened from there
# to be finished rather than read.

box7 = ms.Box()
box7.add("INBOX", msg("Ana <ana@example.net>", "Minutes", "The minutes are attached.",
                      "Thu, 1 Oct 2026 09:30:00 +0000", mid="minutes7"))
conf7 = os.path.join(D, "drafts.conf")
account(conf7, "work", ms.serve("imap", box7), ms.serve("smtp", box7))
t = session(conf7, "drafts", {"DT_MAILDRAFT": "0"})
waitfor(t, "Minutes")
t.keys([b"c"], settle=1.0)
sc = look(t, 0.8)
check("c opens a window to write in", sc.find("┤ New Message ├") is not None, sc)
t.keys([b"ana@example.net", b"\t", b"\t", b"\t", b"A subject", b"\t",
        b"Half a thought"], settle=0.6)
# F10 opens the bar on the hibr menu, which is the first one; File is the
# next along, and v is Save as Draft's own letter.
t.keys([b"\x1b[21~", b"\x1b[C", b"v"], settle=1.5)
check("Save as Draft files it in the account's Drafts folder",
      until(lambda: len(box7.folders["Drafts"]) == 1),
      {f: len(v) for f, v in box7.folders.items()})
saved = box7.folders["Drafts"][0] if box7.folders["Drafts"] else None
check("with the words that were in it, and marked as a draft",
      saved is not None and b"Half a thought" in saved.raw
      and "\\Draft" in saved.flags, saved.flags if saved else None)
# Saved again, the first one goes: a draft is the message as it stands, not
# every moment it has passed through. The uid comes back from APPENDUID,
# which is the only thing that can name what was just made.
t.keys([b" and another"], settle=0.6)
t.keys([b"\x1b[21~", b"\x1b[C", b"v"], settle=1.5)
check("saving again replaces the one before rather than piling another up",
      until(lambda: len(box7.folders["Drafts"]) == 1
            and b"and another" in box7.folders["Drafts"][0].raw),
      [len(box7.folders["Drafts"])] + [m.raw[-60:] for m in box7.folders["Drafts"]])
# Closing the window saves what is still unsaved -- which is the whole
# point, since a window that closed used to take the message with it.
t.keys([b" and a third part"], settle=0.6)
t.keys([b"\x1bw"], settle=2.0)
check("and closing the window files what was still unsaved",
      until(lambda: len(box7.folders["Drafts"]) == 1
            and b"a third part" in box7.folders["Drafts"][0].raw),
      [m.raw[-70:] for m in box7.folders["Drafts"]])
# Opened from Drafts it is taken up where it was left, in a window to write
# in rather than one to read from.
sc = look(t, 1.0)
t.keys([b"R"], settle=2.0)
sc = waitfor(t, "Drafts")
click(t, sc, "Drafts")
sc = look(t, 1.5)
t.keys([b"\r"], settle=1.5)
sc = look(t, 1.0)
check("opening one from Drafts takes it up to be written, not read",
      sc.find("┤ A subject ├") is not None and sc.find("a third part") is not None, sc)
t.quit(b"qy", 1.5)

# Autosave: nobody asked, and the words are filed anyway.
t = session(conf7, "drafts2", {"DT_MAILDRAFT": "1"})
waitfor(t, "Minutes")
t.keys([b"c"], settle=1.0)
t.keys([b"bo@example.net", b"\t", b"\t", b"\t", b"Later", b"\t",
        b"written and left alone"], settle=0.6)
check("a message left alone saves itself after DT_MAILDRAFT seconds",
      until(lambda: any(b"written and left alone" in m.raw
                        for m in box7.folders["Drafts"]), 8.0),
      [m.raw[-60:] for m in box7.folders["Drafts"]])
t.quit(b"qy", 1.5)

# --- the Control Panel's Test, in a window of its own (Gitea #207) --------
#
# The pane drew the ladder as its own rows with each rung's detail in the
# value column, which is a word wide -- and what a failing rung has to say
# is a sentence from the server. Driven here rather than in apps.py because
# it needs servers to say something: a wrong password is the case the
# window exists for, since its message is the one nobody could read.
box8 = ms.Box()
box8.add("INBOX", msg("Bo <bo@example.net>", "Hi", "x", "Sat, 3 Oct 2026 08:00:00 +0000"))
p8 = ms.serve("imap", box8)
s8 = ms.serve("smtp", box8)
conf8 = os.path.join(D, "test8.conf")
subprocess.run([sx.HIBR, "-c", "need email; email account set 'Home Email' -h 127.0.0.1 "
                "-p %d -S plain -u pat -w WRONG -e pat@example.com -o 127.0.0.1 -q %d -T plain"
                % (p8, s8)],
               env=dict(os.environ, HIBR_MAIL_CONF=conf8,
                        HIBR_MODPATH=tree("build/mods")), check=True)
sess8 = os.path.join(D, "mstest.hibr")
open(sess8, "w").write(
    "%s. %s\ndt_regload %s\nCP_PANEDIRS+=(\"%s\")\ncp_panes\ndt_open\n"
    "dt_instfn ms_testshow \"Home Email\"\ndt_run\ndt_close\n"
    % (load("console", "email", "db", "html", "img"),
       tree("programs/desktop/desktop.hibr"),
       tree("programs/desktop/system/panel.hibr"),
       tree("programs/desktop/control-panel")))
t = Term(sess8, rows=30, cols=100, settle=1.5,
         env={"HIBR_MAIL_CONF": conf8, "HIBR_MAIL_TIMEOUT": "5"})
# A title prefix, not the whole border: the account's name is in it, and a
# long one is truncated by dt_win before any exact match could land.
sc = waitfor(t, "┤ Mail Test [")
check("the Test opens a window of its own, named for the account",
      sc.find("┤ Mail Test [") is not None, sc)
sc = waitfor(t, "step failed")
rows = [sc.row(i).rstrip() for i in range(sc.rows)]
rung = [r for r in rows if "incoming auth" in r]
check("a rung carries its mark, and the failing one is marked as failed",
      any("✓" in r for r in rows if "incoming name" in r)
      and any("✕" in r for r in rung), rows)
# The server's own sentence is longer than the window, so it has to be on
# more than one row -- and every row of it has to stay inside the frame,
# which is the whole reason it wraps on `str width` and not on a character
# count. Both halves are asserted: the tail is on a *later* row (so it
# really wrapped rather than being cut) and the window's own right border
# is still there on each of them (so nothing was drawn over the frame).
det = [i for i, r in enumerate(rows) if "refused the login" in r]
edge = [r for r in rows if "┤ Mail Test [" in r][0].index("┐")
check("and its sentence is wrapped under it rather than cut",
      bool(det) and "Invalid credentials" in "".join(rows[det[0]:det[0] + 3])
      and "Invalid credentials" not in rows[det[0]]
      and all(len(r) > edge and r[edge] == "│"
              for r in rows[det[0]:det[0] + 2]), rows)
check("the footer counts what failed and says how to run it again",
      any("step" in r and "failed" in r and "r tests again" in r for r in rows), rows)
t.quit(b"qy", 1.5)

# And the Detect's answer is a notification rather than a line written over
# the dialog's own buttons. mlad_draw drew MLAD[$id]["dnote"] at row h-1,
# which is the row dt_dlgbtns had just put Save, Cancel and Detect on, and
# after them -- so a note of any length covered the only way out of the
# dialog. The no-host case needs no typing at all, which also keeps this
# clear of the tab-order trap that cost #157 seven checks.
sessd = os.path.join(D, "mdet.hibr")
open(sessd, "w").write(
    "%s. %s\ndt_regload %s\nCP_PANEDIRS+=(\"%s\")\ncp_panes\ndt_open\ndt_instfn mlad_show\ndt_run\ndt_close\n"
    % (load("console", "email", "db", "html", "img"),
       tree("programs/desktop/desktop.hibr"),
       tree("programs/desktop/system/panel.hibr"),
       tree("programs/desktop/control-panel")))
t = Term(sessd, rows=30, cols=100, settle=1.5,
         env={"HIBR_MAIL_CONF": os.path.join(D, "det.conf")})
sc = waitfor(t, "Detect")
click(t, sc, "Detect")
sc = waitfor(t, "type a server or an address first")
btn = [i for i, r in enumerate(sc.row(j).rstrip() for j in range(sc.rows))
       if "Save" in r and "Cancel" in r and "Detect" in r]
note = sc.find("type a server or an address first")
check("the Detect answers with a notification, not a line over the buttons",
      note is not None and bool(btn) and note[0] < btn[0], sc)
t.quit(b"qy", 1.5)

report(71)
