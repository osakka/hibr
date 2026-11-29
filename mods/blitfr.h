#ifndef HIBR_BLITFR_H
#define HIBR_BLITFR_H

#include "hibr.h"

/* Picture frames handed to Blit by descriptor rather than written through
   the terminal (Blit ADR 0202; the channel's version 5 since Blit 0.3.74,
   one grammar for its lines). One copy of the protocol,
   for the two places that speak it: the console, when it draws straight
   onto a Blit session, and hold's attaching client, which forwards the
   frames a held desktop gives its server.

   The pixels go as a memfd sealed against shrinking, growing and writing,
   over an abstract-namespace SOCK_SEQPACKET socket named by the session's
   BLIT_FRAME_SOCKET and opened with its BLIT_FRAME_TOKEN. Placement,
   layering and deletion stay ordinary kitty escapes under the same image
   id, so the terminal stream still says where a picture is and Blit only
   learns its pixels this way. No name is ever opened by Blit.

   A frame's header is 48 bytes, little-endian:

     0 "FRM1"   4 id   8 sequence (u64, rising per id)
     16 width  20 height  24 format (24 RGB)  28 stride
     32 x  36 y  40 w  44 h   (w = h = 0: the whole image)

   Linux only: memfd and SCM_RIGHTS over this socket are what it is, and
   elsewhere every call says no and everything stays on the terminal. */

#ifndef BF_HDR
#define BF_HDR 48
#endif

/* What hold offers a program inside it, as "holdframes": hand the session's
   server one frame, which it keeps and passes to each display's client.
   1 when it went. */
#ifndef HF_API_VER
#define HF_API_VER 5
#endif
/* The header of a frame by dmabuf (Blit ADR 0223, version 3), and how many
   descriptors one may carry: four planes and an acquire fence. */
#ifndef BF_HDR3
#define BF_HDR3 72
#endif
#ifndef BF_MAXFD
#define BF_MAXFD 5
#endif
typedef struct hf_api {
	int (*frame)(sh *s, const unsigned char *h, int mfd);
	/* Version 2 (Blit ADR 0203): hand the server the panel's status, the
	   n bytes at p, a line each, for every display whose Blit asked; and
	   whether any display's Blit is asking, 1 or 0. */
	int (*status)(sh *s, const char *p, size_t n);
	int (*hud)(sh *s);
	/* Version 3 (Blit ADR 0223): a connection of its own to the session's
	   server for frames by dmabuf, or -1, read for what comes back, each
	   "FRAME release <id> <seq>" or "FRAME error <id> <code>" by answer; one frame on
	   it, its header and n descriptors, which stay the caller's; the next
	   line that came back into o, 1 with one, 0 with none yet, -1 when the
	   connection has gone; and whether every display can import, 1 with
	   the formats they all take in o. */
	int (*open3)(sh *s);
	int (*frame3)(int fd, const unsigned char *h, const int *fds, int n);
	int (*answer)(int fd, str *o);
	int (*dmabuf)(sh *s, str *o);
	/* Version 4 (Blit 0.3.64, Gitea #486): an input route's line on the
	   same connection, to every display's Blit; its answer comes back by
	   answer, the primary display's alone. */
	int (*input)(int fd, const char *line);
	/* Version 5 (ADR 0050): an app in a process of its own sends its
	   pictures to the session's server itself, never through the
	   desktop. appopen is its connection, or -1, read with answer for
	   "PIC CW CH" -- whether it may send pictures now, and what a cell
	   measures -- and for what the displays' Blits say of its frames;
	   appframe one memfd frame on it, under the app's own slot number in
	   the header's id; and appctl, on the desktop's own connection from
	   open3, the desktop's "grant PID SLOT ID", "ungrant PID SLOT" or
	   "revoke PID": which session image id each app's slot is written as. */
	int (*appopen)(sh *s);
	int (*appframe)(int fd, const unsigned char *h, int mfd);
	int (*appctl)(int fd, const char *line);
} hf_api;

/* The performance panel's status (Blit ADR 0203): at most this many lines
   of at most this many bytes each. */
#ifndef BF_STLINES
#define BF_STLINES 8
#endif
#ifndef BF_STBYTES
#define BF_STBYTES 64
#endif

/* A connection to the frame socket of the session this environment names,
   after its hello was taken: a descriptor, close-on-exec, or -1 when there
   is no such session, it refused the token, or this is not Linux. */
int bf_open(void);

/* The same, for a socket and token given rather than read from the
   environment. */
int bf_dial(const char *sock, const char *tok);

/* Where a picture's line names its picture: its third word, or null. */
const char *bf_idat(const char *l);

/* What the last hello was answered about dmabufs: 1 when the far side
   imports them, with its list of formats in bf_formats, and whether it
   waits on a fence. */
extern int bf_dmabuf, bf_fence;
extern char bf_formats[];

/* What a FRAME release or error said is handed here when it is set, and
   otherwise logged. */
extern void (*bf_answer)(const char *line);

/* One frame by dmabuf: a header of BF_HDR3 and its descriptors. 1 when it
   went, or was dropped on a full socket. */
int bf_send3(int fd, const unsigned char *h, const int *fds, int n);

/* One line of the wire's text, an INPUT request (Blit 0.3.64), as a
   message of its own. 1 when it went. */
int bf_say(int fd, const char *line);

/* Blit's version from BLIT_VERSION, 3098 for 0.3.98; LONG_MAX where Blit
   did not say. */
long bf_blitver(void);

/* The first Blit that places a picture at a size in pixels of its own
   (W=, T=, 0.3.127): a subsurface is drawn through its view, and the view
   said to it, only from this one on (Blit #159). */
#ifndef BF_SUBVIEW
#define BF_SUBVIEW 3127
#endif

/* The rectangle x, y, w by h of a picture as it is shown, in the pixels of
   its buffer through its view v -- SX SY SW SH DW DH, the buffer's SW by SH
   at SX, SY shown at DW by DH -- into o[0..3] as x, y, w, h. */
void bf_viewrect(const int *v, int x, int y, int w, int h, int *o);

/* A 32-bit number into four bytes, little-endian, as every field of the
   wire is. */
void bf_put32(unsigned char *p, unsigned long v);

/* A sealed memfd holding n bytes, or -1. */
int bf_memfd(const unsigned char *p, size_t n);

/* A whole frame's header: id's sequence-th picture, w by h pixels of RGB. */
void bf_hdr(unsigned char *h, unsigned id, unsigned long long seq, int w,
	    int ht);

/* Send one frame, a header and its memfd. 1 when it went. */
int bf_send(int fd, const unsigned char *h, int mfd);

/* Read whatever the far side has said since, a line each, without
   waiting: errors into the log, and on wire version 2 Blit's "HUD1 on" or
   "HUD1 off" -- whether its performance panel wants status -- into *hud
   as 1 or 0 when hud is not null. -1 when the connection has gone, or Blit
   said EACCES: the person it was opened for has signed out. */
int bf_drain(int fd, int *hud);

/* Send the panel its status, the lines of the n bytes at p (see
   bf_status in blitfr.c for what is cut). 1 when it went. */
int bf_status(int fd, const char *p, size_t n);

/* Glyph sets over the frame channel (Blit ADR 0245 phase 2c, version 6):
   the person's own sets, placed by the catalogue in
   $XDG_DATA_HOME/hibr/glyphs/<name>/, brought into the display's Blit on
   the one connection this process has to it. bf_ver is the version the
   last hello was taken at (6, or 5 from a Blit older than 0.3.141, which
   has no glyph sets). */
extern int bf_ver;

/* A new connection, or -1 for none: what was asked on the last is gone.
   bf_dial calls it. */
void bf_glreset(int fd);

/* Bring the display's Blit up to date: rescan 1 asks it to read its system
   sources first. Asked again while one runs, it runs once more after. */
void bf_glsync(int rescan);

/* One GLYPHS message (a reply, a change, a refusal), n bytes at m, as
   bf_drain hands it over. */
void bf_glmsg(const char *m, size_t n);

/* How many ms until a sync held by Blit being busy (409) is tried again,
   or -1 when none is; and try it, once due. */
long bf_glwait(void);
void bf_gltick(void);

/* What the display's Blit was last read to hold, a set a line:
   "id version scope via state release", "-" for what a set has not
   (a shipped set's scope is "shipped"), and a set that could not be
   brought there as "id - user frame failed reason". Handed to bf_glrep,
   when it is set, after each read. */
const char *bf_glreport(void);
extern void (*bf_glrep)(const char *rep);

#endif
