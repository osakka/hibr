#ifndef HD_H
#define HD_H

#include "hibr.h"
#include "../display.h"
#include "../pty.h"
#include "../term.h"
#include "../gfxask.h"
#include "../blitfr.h"

/* Synchronized output's pair, which brackets every frame sent a client. */
#ifndef HD_SYNCH
#define HD_SYNCH "\033[?2026h"
#endif
#ifndef HD_SYNCL
#define HD_SYNCL "\033[?2026l"
#endif

enum {
	HD_ATTACH = 'a',
	HD_DATA = 'd',
	HD_SIZE = 'w',
	HD_DETACH = 'q',
	HD_EXIT = 'x',
	HD_KILL = 'k',
	HD_INFO = 'i',
	/* Join as an additional client rather than taking over: everyone
	   already attached stays attached. */
	HD_MATTACH = 'm',
	/* One line per attached client: name row col rows cols primary. */
	HD_CLIENTS = 'c',
	/* One line per attached client: name, then what its own terminal
	   draws -- kitty, sixel, none or unknown (Gitea #258). Its own request
	   rather than a seventh field of HD_CLIENTS, which ten readers take
	   with the primary flag last: a desktop still running beside an
	   upgraded server would have read the flag as "1 kitty" and lost its
	   primary. A server without it closes the request unanswered, at once,
	   which the reader takes as unknown. */
	HD_GFXLIST = 'l',
	/* Whether each display's own terminal reports the mouse in pixels
	   (1016), name and yes or no a line, as HD_MPIX said at attach --
	   what the desktop asks to decide where hovering is on by default
	   (Gitea #370). Its own request for the reason HD_GFXLIST is. */
	HD_PIXLIST = 'P',
	/* Reposition a named client: name row col, relative to where the
	   primary display is -- which every normalisation moves with the
	   rest, so the same request means the same place whenever it is
	   sent (Gitea #297). With no primary it is the union's own frame. */
	HD_MOVE = 'v',
	/* Where a named display was when it last went, as "row col rows cols
	   primary" in the union's frame now, or an empty reply when none is
	   remembered or one by that name is attached (Gitea #297). A server
	   that does not know it closes the request unanswered. */
	HD_SLOT = 'S',
	/* Detach a named client, server-side, by name rather than by fd. */
	HD_DROP = 'o',
	/* Make a named client the primary; every other client stops being it. */
	HD_PRIMARY = 'p',
	/* How far the origin has been normalised since this server started,
	   as "row col". A display put above or to the left of the others
	   needs a negative corner to say so, and hold answers by moving
	   every client together so the arrangement's own top-left is 0,0
	   (Gitea #257) -- which moves the program's idea of where each
	   display is, under content the program has already placed. Asking
	   the primary where it is cannot tell that apart from the primary
	   simply *changing*, and asking one client how far it moved cannot
	   tell a shift from that client having been dragged: both were
	   tried. This is the one unambiguous answer, so hold keeps it
	   rather than leaving the program to infer it. */
	HD_SHIFT = 'n',
	/* Re-exec the server on the hibr that is on disk now, taking the
	   session with it: the one thing a Restart Desktop cannot do, since
	   that re-execs the desktop *inside* this process (Gitea #198). */
	HD_UPGRADE = 'u',
	/* What this client's own terminal draws, as one int (GX_KITTY,
	   GX_SIXEL, GX_NONE or GX_UNKNOWN), asked by the client itself before
	   it joins (Gitea #258). A server that does not know the message
	   ignores it, and a client that never sends it is GX_UNKNOWN, which
	   is sent no pictures. */
	HD_GFX = 'g',
	/* From a client: its own terminal answered the kitty keyboard
	   protocol's query, asked with the picture questions before it
	   joined (Gitea #326). One int, 1. A server that does not know it
	   ignores it, and a client that never sends it is sent no flags. */
	HD_KBD = 'b',
	/* From a client: its own terminal said it copies a rectangle of cells
	   (DA1 feature 28, DECCRA), asked with the rest before it joined
	   (Gitea #337). One int, 1. Such a client is sent the copies the
	   program made, replayed where its view holds both ends of one,
	   rather than every cell of the destination again. A server that does
	   not know it ignores it, and a client that never sends it is diffed,
	   as every client was. */
	HD_COPY = 'y',
	/* From a client: its own terminal answered the mode request for
	   1016, SGR-Pixels, asked with the rest before it joined (Gitea
	   #370). One int, 1. Such a client is asked for pixels when the
	   program wants them; any other is turned into pixels at the middle
	   of a cell. A server that does not know it ignores it. */
	HD_MPIX = 'z',
	/* From a client: its own terminal answered the pointer-shape query,
	   OSC 22 `?none`, asked with the rest before it joined (Gitea #373).
	   One int, 1 when it can hide its pointer and 0 when it cannot; never
	   sent by a client whose terminal did not answer. Such a client is
	   sent the shape the program asks for, and `none` only when it said
	   1. A server that does not know it ignores it. */
	HD_PTR = 'h',
	/* From a client: what XTVERSION said of its terminal, asked with the
	   rest before it joined (Gitea #476). One int, 1 for Blit and 0 for
	   anything else; never sent by a client whose terminal did not
	   answer, or by one older than this, and those are sent what they
	   always were. A server that does not know it ignores it. */
	HD_BLIT = 'B',
	/* From a client with Blit's frame socket: the Blit it speaks to, as
	   one int, 3127 for 0.3.127 (bf_blitver, from BLIT_VERSION, which is
	   the display's own Blit since the client runs in its session). A
	   server that does not know it ignores it, and a client that never
	   sends it is drawn for a Blit older than any this asks of: a
	   subsurface is drawn through its view only to a display whose Blit
	   takes a placement's size in pixels (Blit #159). */
	HD_BVER = 'A',
	/* Each display's answer, name and yes, no or unknown a line. Its own
	   request for the reason HD_GFXLIST is. */
	HD_BLITLIST = 'E',
	/* Whether each display's terminal speaks the kitty keyboard protocol,
	   and so can say the Super key: name and yes or no a line. */
	HD_KEYLIST = '7',
	/* From the desktop: what a display that is not Blit gets for each of
	   Blit's glyphs, `CODEPOINT REPLACEMENT` a line, both in hex, the
	   policy being the desktop's and the mechanism hold's. */
	HD_SUBST = 'G',
	/* Whether each display's own terminal can hide its pointer, name and
	   yes or no a line, as HD_PTR said -- what the desktop asks before
	   offering a window a hidden pointer. Its own request for the reason
	   HD_GFXLIST is. */
	HD_PTRLIST = 'H',
	/* Whether this client's terminal can hold the pointer (Gitea #379,
	   Blit's ?7701), asked with the rest before it joined: one int, 1,
	   sent only when it can. A server that does not know it ignores it,
	   and the display is then never asked to hold one. */
	HD_LOCK = 'j',
	/* Whether each display's terminal can hold the pointer, name and yes
	   or no a line, as HD_LOCK said -- its own request rather than a field
	   on HD_PTRLIST's lines, which the desktop's parsers read as they are.
	   A server too old to answer fails quietly, which a caller reads as no
	   display that can. */
	HD_LOCKLIST = 'L',
	/* Whether this client's terminal edits a picture in place, kitty's
	   a=f,r=1 (Gitea #404, Blit 0.3.1), asked with the rest before it
	   joined: one int, 1, sent only when it can. A server that does not
	   know it ignores it, and the session then never sends edits. */
	HD_EDIT = 'f',
	/* Whether each display's terminal edits pictures in place, name and
	   yes or no a line, as HD_EDIT said -- what the desktop asks before
	   letting the console send only what changed in a picture. Its own
	   request for the reason HD_LOCKLIST is. */
	HD_EDITLIST = 'F',
	/* Whether this server keeps an edit of a whole picture in place of
	   the edits before it, "yes" -- what lets a desktop send a film's
	   every frame as an edit into one image rather than a new image each
	   frame. A server too old to answer keeps every edit, and is then
	   sent no such edit. */
	HD_FRAMES = 'W',
	/* A picture frame by descriptor (Blit ADR 0202): a 48-byte header and
	   a sealed memfd riding on the message's type byte. From a program to
	   its own server, one connection a frame, from the server's own uid
	   only; the server keeps the newest per image and passes it to each
	   display that can take one, whose client hands it to Blit. */
	HD_FRAME = 'I',
	/* A frame by dmabuf (Blit ADR 0223, version 3): a 72-byte header and
	   its plane descriptors and optional fence on the type byte. From a
	   producer on a connection opened with HD_FRMOPEN, and on from the
	   server to each display that shows it. 'N': it was 'K' in 0.99.467,
	   which HD_HUDQ already was -- never met, since one is a request of
	   its own connection, but one letter for two messages is a trap. */
	HD_FRM3 = 'N',
	/* An input route's line (Blit 0.3.64, Gitea #486), "INPUT sock <id>
	   <path>" or "INPUT on|off <id>": from a producer on its frames
	   connection to the server, and on to every display that can be sent
	   frames, whose client says it to its own Blit. What comes back, "INPUT
	   ok <id>" or "INPUT error <id> <code>", rides HD_FRMANS, and the
	   producer is told the primary display's alone. Version 5: the id is
	   always the third word (hd_inid). */
	HD_INPUT = 'X',
	/* A connection a program keeps for frames by dmabuf, so what comes
	   back has somewhere to go. Its own uid only. */
	HD_FRMOPEN = 'O',
	/* A line a display's Blit said about a frame, "FRAME release <id>
	   <seq>" or "FRAME error <id> <code>": from a client to the server, and on to the
	   producer, once per frame, after the last display has let it go. */
	HD_FRMANS = 'Q',
	/* From a client: its Blit imports dmabufs, and the formats it takes.
	   Text, the hello's list; nothing is sent where it does not. */
	HD_DMABUF = 'M',
	/* From a client: its terminal selects faces (XTGETTCAP Fnt, Blit ADR
	   0243, Gitea #660), and the faces it listed, `NUMBER:ID,...` as text,
	   empty when it listed none. Sent only where it said Fnt; a display
	   that never sends it is sent no face, and a server that does not know
	   it ignores it. */
	HD_FNTS = 'Z',
	/* Whether every display that can show a picture imports dmabufs, "1
	   <formats>" or "0": what a producer asks before saying dmabuf=1. */
	HD_DMAQ = 'V',
	/* From a client: its own Blit session took its hello on the frame
	   socket, so it can be sent frames (one int, 1), or that connection
	   has gone (0). A server that does not know it ignores it, and such
	   a display is never sent a frame. */
	HD_FDCAP = 't',
	/* Whether each display can be sent frames by descriptor, name and yes
	   or no a line -- what the desktop asks before letting the console
	   send a window's picture that way. Its own request for the reason
	   HD_LOCKLIST is. */
	HD_FDLIST = 'T',
	/* What each display has been sent since it attached, name, bytes and
	   frames a line (Gitea #353). Its own request for the reason
	   HD_GFXLIST is. */
	HD_STATS = 's',
	/* From a client: its own terminal said, by XTGETTCAP, that an erase
	   paints the pen's background (bce), asked with the rest before it
	   joined (Gitea #353). One int, 1. Such a client is sent a run of
	   blank cells in a colour as one erase; any other only a run with no
	   colour of its own. A server that does not know it ignores it. */
	HD_BCE = 'e',
	/* From a client: its terminal said it repeats a character (REP), so a
	   run of one glyph in one pen can go as the glyph and a count. One int,
	   1 (Gitea #353). */
	HD_REP = 'r',
	/* From a client: how many colours its terminal takes -- 24 for 24-bit,
	   256, 16 or 8 -- as gx_depth worked out, where the person's own
	   HIBR_COLOURS, COLORTERM and TERM are (Gitea #353). One int. A client
	   that never sends it is sent 24-bit, as every client was. */
	HD_DEPTH = 'D',
	/* A request: send every display this many colours whatever it said,
	   or 0 to go back to what each said -- Control Panel's Colours row. One
	   int, answered with nothing. */
	HD_COLOURS = 'C',
	/* The performance panel's status (Blit ADR 0203), its lines as text:
	   from a program to its own server, one connection each, from the
	   server's own uid only, answered with nothing; the server passes it
	   to each display whose Blit asked (HD_HUD), and that client sends it
	   on its frame socket. A server too old to know it closes. */
	HD_STATUS = 'U',
	/* From a client: its Blit's performance panel asks for status (one
	   int, 1), or has stopped (0). A server that does not know it ignores
	   it. */
	HD_HUD = 'J',
	/* A request: whether any display's Blit asks for status, "on" or
	   "off". An older server closes, which reads as off. */
	HD_HUDQ = 'K',
	/* From a client that can renew itself (two ints): 1 at attach, with
	   the ABI its shell was built for after it, saying it may be told to
	   put itself on new code; 2 from one that has just done so, on the
	   connection it carried, before it says again what it can do -- the
	   server forgets what the old code said first (Gitea #491). An older
	   server ignores it. */
	HD_CARRY = 'Y',
	/* To such a client, after `hold upgrade`: give the terminal back as it
	   is, keep the connection, and come back on the modules now on disk.
	   An older client ignores it. */
	HD_RENEW = 'R',
	/* Pictures from an app in a process of its own (ADR 0050). Every
	   letter is taken, so these are digits. HD_APPOPEN opens an app's own
	   connection for its frames, its own uid only: who it is comes from
	   the connection's pid, and on it go HD_FRAME and HD_FRM3 under the
	   app's own slot numbers, and back "PIC CW CH" -- whether every
	   display can take frames, and what a cell measures -- and what the
	   displays' Blits say of its frames, by slot. */
	HD_APPOPEN = '1',
	/* From the desktop on its frames connection: "grant PID SLOT ID",
	   "ungrant PID SLOT" or "revoke PID" -- the session's image id the
	   desktop took for an app's slot, which the server writes into that
	   slot's frames; no other sender may write that id. */
	HD_APPCTL = '2',
	/* Every app's pictures, `pid slots frames refused bytes early` a
	   line, for `hold apps`. Its own request for the reason HD_GFXLIST
	   is. */
	HD_APPLIST = '3',
	/* Glyph sets (Blit ADR 0245): a request from the desktop, after the
	   catalogue placed or took away a set, answered with nothing: the
	   server passes it on to every display whose client has its Blit's
	   frame socket, and each brings its Blit up to date with the
	   person's own sets (bf_glsync, a rescan first). An older server
	   closes the request, an older client ignores it. */
	HD_GLSYNC = '4',
	/* From a client: what its display's Blit was last read to hold, as
	   bf_glreport says it, a set a line; sent after each read. */
	HD_GLREP = '5',
	/* Each display's glyph sets, its name before each of its lines, for
	   `hold glyphs`. Its own request for the reason HD_GFXLIST is. */
	HD_GLLIST = '6'
};

/* What one pass reads of the program's output: a pty hands over about 4 kB
   a read, so a pass that took one read spent a loop -- a poll, every client
   asked -- on each 4 kB of a film's 6.4 MB frame. It reads what is queued,
   HD_RDCH at a time, up to HD_DRAIN before the clients are seen to again. */
/* How long a picture missing from the session is kept on a display before it
   is deleted there for good. */
#ifndef HD_MISSMS
#define HD_MISSMS 10000
#endif
#ifndef HD_RDCH
#define HD_RDCH 65536
#endif
#ifndef HD_DRAIN
#define HD_DRAIN (1 << 20)
#endif

/* How long an attaching client waits for its terminal to say what it
   draws. Nearly every terminal answers the device attributes at once; one
   that answers nothing costs this, once, at attach. */
#ifndef HD_GFXWAITMS
#define HD_GFXWAITMS 500
#endif
#ifndef HD_GFXMS
#define HD_GFXMS 1000
#endif

/* How long a request to a session may wait. A control request to a local
   socket that does not answer promptly is a session in trouble, never a
   caller waiting on purpose -- which is why these are defaults rather than
   opt-in, where net_conn's own bound is the other way about (a /dev/tcp
   script may mean to wait). HIBR_CONNTIMEO overrides both. The dial is the
   short one: an AF_UNIX connect completes at once unless the backlog is
   full, which means nobody is accepting. The reply is the generous one: the
   server answers between frames, and a frame under load is tens of
   milliseconds. */
#ifndef HD_DIALMS
#define HD_DIALMS 1000
#endif
#ifndef HD_REPLYMS
#define HD_REPLYMS 5000
#endif

extern const py_api *hd_pty;
extern const tm_api *hd_tm;

/* The running total of what hd_unorm has moved every client by. */
extern int hd_shiftr, hd_shiftc;
/* The colours every display is sent whatever it said, 0 for none (Gitea
   #353): what Control Panel's Colours row asks for. */
extern int hd_fdepth;

/* What a cell of the session measures, as the program was last told:
   the space a pointer in pixels is given in, whichever display it came
   from (Gitea #370). 0 when no display has said. */
extern int hd_scw, hd_sch;
extern unsigned long hd_inseq;
extern int hd_lockfd;
extern vec *hd_rencls;
int hd_locktgt(vec *cls, int tid);
int hd_focusin(const char *p, size_t n);

/* One cell as this client was last sent it -- hold's own copy, not term's:
   hold must not include tm.h just to name tm_cell, and the two have no
   reason to stay the same shape. cp is a code point (0 is never a real one
   tm_api hands back, ~0u a cell this client has not been sent yet at all,
   so a fresh or just-resized front is invalid everywhere without a second
   fill pass). */
/* A cell as a client was last sent it. w is its width, 0 for the second
   half of a wide glyph, which is what lets a replayed rectangle copy send
   again only the cells it cut a wide glyph at (Gitea #337). */
struct hd_cell { unsigned cp, fg, bg, attr, link, ul; unsigned char w, face; };

/* A run of blank cells inside a row this long or longer goes out as one
   erase of characters (ECH) rather than a space each; and a gap of
   unchanged cells this short or shorter is drawn over rather than moved
   past, when that is the cheaper (Gitea #353). */
#ifndef HD_ECHMIN
#define HD_ECHMIN 8
#endif
#ifndef HD_GAPMAX
#define HD_GAPMAX 6
#endif

/* One attached terminal: its connection, where it sits in the session's own
   virtual space -- row,col its top-left corner, rows,cols its own size --
   the mode state last sent to it, so a real terminal is only ever told to
   switch buffers, mice or paste mode on a genuine change, not every frame,
   and front: what it was last sent, cell by cell, so a settled frame sends
   only what actually changed. A lone attacher sits at 0,0 and the space is
   exactly its own size, which is today's behaviour exactly; several placed
   side by side is what a multi-monitor arrangement attaches through.
   mbuf/mst are a small state machine of their own: a client's own mouse
   report, in SGR form, has to be rewritten by this client's own offset
   before it reaches the pty, and a report can arrive split across more
   than one read. Shared between srv.c, which owns the list, render.c,
   which owns front and only ever reads one entry at a time, and mouse.c,
   which owns mbuf/mst. */
struct hd_cli {
	int fd, row, col, rows, cols;
	/* Where and how large this display was when last placed -- attached,
	   moved, or any other display placed -- which every resize works the
	   arrangement out from again (hd_ufollow, Gitea #409). placed is 0
	   until then. */
	int prow, pcol, prows, pcols, placed;
	/* This client's own terminal in pixels, as its ws_xpixel/ws_ypixel
	   say: 0 when it does not know, and what hd_cellpx turns into the
	   cell size the program is told about (ADR 0037, Gitea #103). imgen
	   is the generation of the emulator's own picture set this client has
	   been sent, so a settled frame sends no picture twice and a repaint
	   sends them all. */
	int xpix, ypix;
	unsigned imgen;
	/* The kitty pictures this client's terminal is holding for us: each
	   one's id and a hash of the bytes last sent for it, so a frame that
	   changes one picture sends that one and not every other -- a
	   wallpaper is 860 kB, and re-placing it because a viewer's own
	   picture moved is what made pixels unusable over a slow link. An id
	   that is no longer in the session is deleted from the terminal,
	   since a kitty picture stays until it is told to go. A sixel is
	   paint and is simply painted again. */
	unsigned *pid, *phash;
	/* And how many of its bytes this display has: a picture edited in
	   place (Gitea #404) is the bytes it had and its edits after them, so
	   one whose bytes begin with exactly those is sent only the rest. */
	size_t *plen;
	/* And a hash of the transmission those bytes began with: an edit of
	   the whole picture replaces the edits before it in what the session
	   keeps, so a display that has the transmission is sent only what
	   follows it, never the picture again. */
	unsigned *pbase;
	/* And where it was placed on the session's grid, row * 65536 + col,
	   or -1: a transmission whose bytes this display has, placed at
	   another cell, is sent its placement alone (Gitea #559). */
	long *ppos;
	size_t pn;
	/* Whether this client's terminal has been told to drop every picture
	   it held before the list above began. The list starts empty for a
	   new attach and for a client carried across `hold upgrade`, while
	   the terminal may still hold what an earlier server or desktop put
	   there -- nothing would ever take those away (Gitea #382). */
	int kwiped;
	int primed, alt, mmode, msgr, bpaste, cshape;
	struct hd_cell *front;
	str mbuf;
	int mst;
	/* A display's own name, for the control panel: what a client asked to
	   be called at attach, or "client-<fd>" when it asked for nothing.
	   primary marks the one the desktop's own bar and menu anchor to --
	   the first client to attach, until the panel picks another. */
	str name;
	int primary;
	/* Primary only because the real one went: a stand-in, which gives the
	   role back when that one returns, and which is not remembered as
	   primary when it leaves itself -- or the display that stood in at the
	   end of one day takes the primary from the real one the next. */
	int autop;
	/* What this client's own terminal said it draws, which decides
	   whether a picture is sent to it at all: a bitmap sent to a terminal
	   that cannot draw one is a black rectangle nothing repaints, and once
	   any one display could show pictures the session sent them to every
	   display (Gitea #258). gfxwait is when a client that has not said
	   becomes unasked, 0 once it has (Gitea #279). */
	int gfx;
	long gfxwait;
	/* Whether this client's terminal speaks the kitty keyboard protocol,
	   and the flags last put on it, which hd_modes keeps in step with
	   what the program asked for. */
	int kbd, kset, fset;
	/* What its terminal is: 0 it never said, and it gets what it always
	   did; 1 Blit; 2 not, so Blit's glyphs and SGR extensions stop here
	   (hd_subst). Never a default read as an answer (Gitea #274). */
	int blit;
	/* Its Blit's version as HD_BVER said, 0 when it did not. */
	int bver;
	/* Whether this client's terminal copies rectangles, and the last of
	   the program's copies it has been sent or no longer needs. */
	int copy;
	unsigned cseq;
	/* Whether this client's terminal reports the mouse in pixels (1016),
	   whether it has been asked to, and whether the program wants pixels
	   -- read again before each of the client's reads is passed on, so a
	   report is turned into what the program asked for at that moment. */
	int mpix, pixon, wantpix;
	/* What this client's terminal said about pointer shapes (Gitea #373):
	   0 nothing, 1 it knows them and cannot hide, 2 it can hide -- and the
	   shape last sent to it, so a change is sent once. */
	int ptrask;
	str ptrsh;
	/* The pointer lock (Gitea #379): whether this display's terminal said
	   it can hold the pointer, whether it holds it now, and the number of
	   the program's ask it was given -- so one it gave back is not given
	   again until the program asks again. inseq says how recently it sent
	   input: the lock goes to the display somebody is using. */
	int lockok, plock, lockgen;
	/* Whether this display's terminal selects faces (HD_FNTS), the faces
	   it listed -- malloc'd, 0 for none -- and the slots bound on it: a
	   face it did not list, or any face to one that did not say, goes as
	   the primary. */
	int fnt;
	char *fnts;
	gx_faces fs;
	/* Whether this display's terminal edits a picture in place (HD_EDIT). */
	int editok;
	/* Whether this display's client has Blit's frame socket open, and
	   the frames by descriptor it has been sent: an image id and the
	   sequence it was sent last, a pair each. */
	int fdok;
	/* This display's Blit imports dmabufs, and which formats. */
	int dma;
	str dmafmt;
	/* Whether its Blit's performance panel asks for status (HD_HUD). */
	int hud;
	/* The glyph sets its Blit was last read to hold (HD_GLREP). */
	str glrep;
	unsigned *fsid;
	unsigned long long *fsseq;
	size_t fsn;
	/* Pictures missing from the session, and since when (hd_missed). */
	unsigned *mid;
	long *mat;
	size_t mn;
	unsigned long inseq;
	/* What this client has been sent since it attached: bytes and frames,
	   for `hold stats` -- the number a leaner renderer is judged by, per
	   display, since each is drawn on its own (Gitea #353). */
	long long sent;
	long frames;
	/* Whether its terminal said an erase paints the pen's background,
	   whether it repeats a character, and how many colours it takes (0 for
	   not said: 24-bit). */
	int bce, rep, depth;
	/* The ABI of the shell this client runs in, when it said it can renew
	   itself (HD_CARRY), and 0 when it cannot: it is renewed after an
	   upgrade only onto modules that shell can load. */
	int cabi;
	/* Whether this display has had its one wipe that deletes images:
	   every later one keeps them (render.c). A display resumed across
	   `hold upgrade` has, from the server before. */
	int kwonce;
	/* Input-route lines replayed to this display, whose answers are its
	   own business and not the producer's. */
	int inrep;
	/* Its Blit refused mouse buttons in a keep set (Gitea #540): it is
	   told the set without them from then on. */
	int nobtn;
	/* The title last sent to this client's terminal (OSC 2), so it is
	   sent again only when the program changes it. */
	str title;
};

/* The newest frame by descriptor the program handed over for one image
   (Blit ADR 0202): its header, its sealed memfd, and whether the emulator
   has been seen holding its placement. */
struct hd_frm {
	unsigned id;
	unsigned long long seq;
	int fd, seen;
	unsigned char h[BF_HDR];
};
extern unsigned hd_fgen;
void hd_frmput(const unsigned char *h, int fd);
struct hd_frm *hd_frmget(unsigned id);
void hd_frmsweep(int tid);
void hd_frmclear(void);
int hd_frmpeer(int c);
void hd_frmsend(struct hd_cli *cn, unsigned id);
int hd_frmplaced(int tid, unsigned id, int *g);
int hd_onclient(const struct hd_cli *cn, const int *g);
void hd_frmpush(vec *cls, int tid, const unsigned char *h);
unsigned long long hd_frmnum(const unsigned char *p, int n);
void hd_f3put(vec *cls, int tid, int prod, const unsigned char *h,
	      const int *fds, int n);
void hd_f3send(struct hd_cli *cn, unsigned id);
int hd_f3has(unsigned id);
void hd_f3ans(int cfd, const char *line);
void hd_f3client(int cfd);
void hd_f3away(int cfd, unsigned id);
void hd_f3prod(int fd);
void hd_ratemoved(struct hd_cli *cn, int orow, int ocol);
unsigned long hd_inid(const char *line, size_t n);
const char *hd_inpath(const char *line, size_t n, size_t *len);
void hd_insame(size_t k);
int hd_inputput(vec *cls, int prod, const char *line, size_t n);
void hd_innat(unsigned id, int nat);
int hd_inview(unsigned id, int *v);
int hd_inputans(vec *cls, int cfd, const char *line);
void hd_f3sweep(int tid);
void hd_f3gone(unsigned id);
int hd_f3count(int prod);
int hd_appis(int fd);
int hd_appowned(unsigned id);
struct hd_frm *hd_appfrm(unsigned id);
int hd_appwait(unsigned id);
void hd_apppic(vec *cls);
int hd_appopen(int c, vec *cls);
void hd_appsay(int prod, const char *line, size_t n);
int hd_appmsg(vec *cls, int tid, int fd, int t, const char *p, size_t n,
	      int *fds, int nf);
int hd_appctl(vec *cls, int tid, int fd, const char *p, size_t n);
void hd_appgone(int fd);
void hd_applist(int c);
void hd_appclear(void);
unsigned hd_hash(const char *p, size_t n);
unsigned hd_imgid(const char *p, size_t n);
size_t hd_imgbase(const char *p, size_t n);
int hd_imgkey(const char *p, size_t n, char key, long *v);
void hd_unshow(struct hd_cli *cn, unsigned id, str *out, unsigned *nid,
	       unsigned *nhash, size_t *nlen, unsigned *nbase, size_t *nn,
	       int n);
int hd_imgpx(const char *p, size_t n, unsigned id, int *pw, int *ph);
int hd_imgnat(const char *p, size_t n);
int hd_imgnatcut(struct hd_cli *cn, str *pic, str *cut, int *r, int *c);
void hd_imgcutnat(str *o, const char *p, size_t n, int x, int y, int w,
		  int h, int ox, int oy, int dw, int dh);
void hd_imgview(str *pic, str *cut, const int *v);
void hd_imgcrop(str *o, const char *p, size_t n, int x, int y, int w, int h,
		int c, int r);
int hd_frmpx(unsigned id, int *pw, int *ph);
int hd_canshow(const struct hd_cli *cn, const char *p, size_t n);
void hd_relay(int tid);
int hd_gfxdue(vec *cls, int m, int tid);
unsigned hd_subst(unsigned cp);
void hd_substset(const char *p, size_t n);
void hd_cstale(struct hd_cli *cn);
/* Where a named display was when it last went (Gitea #297): in the frame
   from before any normalisation, a position less hd_shiftr/hd_shiftc,
   which no later shift moves; by the name before any #. */
struct hd_slot {
	str name;
	int row, col, rows, cols, primary;
};

void hd_cdrop(vec *cls, int fd);
void hd_slotkeep(struct hd_cli *cn);
struct hd_slot *hd_slotfind(const char *nm, size_t n);
int hd_slotprim(const char *nm, size_t n);
struct hd_cli *hd_cprimary(vec *cls);
struct hd_cli *hd_cfind(vec *cls, int fd);
struct hd_cli *hd_cfindname(vec *cls, const char *name);
int hd_chas(vec *cls, int fd);
int hd_anyprimary(vec *cls);
int hd_unorm(vec *cls);
void hd_ubox(vec *cls, int *rows, int *cols);
void hd_cellpx(vec *cls, int *w, int *h);
int hd_ufollow(vec *cls, struct hd_cli *cn, int orows, int ocols);
void hd_place(vec *cls);
int hd_union(vec *cls, int id, int tid);
void hd_cclear(vec *cls, const char *why, size_t n);
void hd_rensend1(vec *cls, struct hd_cli *cn, int tid);
void hd_passsend(vec *cls, int tid);
void hd_rensend(vec *cls, int tid);
int hd_mpixel(struct hd_cli *cn, long *x, long *y);
void hd_mtrans(struct hd_cli *cn, const char *p, size_t n, str *out);

int hd_dir(str *out);
int hd_path(const char *name, str *out);
int hd_nameok(const char *name);
int hd_wall(int fd, const char *p, size_t n);
int hd_rall(int fd, char *p, size_t n);
int hd_send(int fd, int type, const char *p, size_t n);
int hd_recv(int fd, int *type, str *out);
int hd_takefd(void);
int hd_rtype(int fd, char *t);
int hd_sendfd(int fd, int type, const char *p, size_t n, int xfd);
int hd_sendfds(int fd, int type, const char *p, size_t n, const int *fds, int nf);
int hd_takefds(int *fds);
long hd_timeo(long dflt);
int hd_dial(const char *path);
int hd_askfd(int fd, int type, const char *p, size_t n, str *reply);
int hd_ask(const char *path, int type, str *reply);
int hd_askp(const char *path, int type, const char *p, size_t n, str *reply);
int hd_glyphs(sh *s, int ac, char **av);
void hd_size(int *sz);
void hd_sizepx(int *sz);
void hd_selftitle(const char *what, const char *path);
void hd_cloexec(int fd);

void hd_serve(sh *s, const char *path, int rows, int cols, char **av,
	      int ready);
void hd_loop(sh *s, const char *path, int l, int m, int id, int tid,
	     vec *clsp);
void hd_keepexec(int fd);
int hd_selfmod(const char *name, str *out);
int hd_resume(sh *s);
int hd_upgrade(sh *s, const char *path, vec *cls, int id, int tid, int m,
	       int l);
extern str hd_endwhy;
/* hd_attach's last argument: the caller can renew this client (it loops
   on HOLD_WHY=renew), and this one carries a connection already made. */
#ifndef HD_AT_CARRY
#define HD_AT_CARRY 1
#endif
#ifndef HD_AT_RESUME
#define HD_AT_RESUME 2
#endif
int hd_attach(const char *name, const char *path, int multi, int row,
	      int col, const char *dname, int fl, int cfd);
extern str hd_carry;
extern str hd_carrymods;
void hd_inreplay(struct hd_cli *cn);
int hd_memstr(const char *s, size_t n, const char *w);
void hd_keepto(struct hd_cli *cn);
void hd_crenew(struct hd_cli *cn);
void hd_renewall(vec *cls);

void hd_lockgone(vec *cls, int tid);
void hd_lockstray(struct hd_cli *cn, const char *p, size_t n);
extern unsigned long hd_piccopied;

#endif
