#ifndef TM_H
#define TM_H

#include "hibr.h"
#include "../display.h"
#include "../pty.h"
#include "../term.h"

typedef struct tm_cell tm_cell;
typedef struct tm_line tm_line;
typedef struct tm_save tm_save;
typedef struct tm_t tm_t;
typedef struct tm_cop tm_cop;

/* One rectangle copy as it was applied: h rows by w columns from (r, c)
   to (dr, dc), clipped to the grid, 0-based. */
struct tm_cop {
	int r, c, h, w, dr, dc;
};

/* One cell. x is 0, or 1 + an index into the terminal's own pool of
   combining sequences (tm_t.xp): the marks, joiners and variation
   selectors that followed this cell's character. A cell stays plain data,
   so a scroll or a resize can still copy it with memcpy. */
struct tm_cell {
	unsigned cp;
	unsigned fg, bg, attr;
	/* SGR 58's line colour for framing and underline, DP_DEFAULT for the
	   foreground. */
	unsigned ul;
	unsigned x;
	unsigned link;
	unsigned char w;
	/* The face it was drawn in, as the program selected it with FNT and
	   SGR 1x (Blit ADR 0243, Gitea #660): the number, never the slot, so
	   a slot bound again later changes no cell. 0 for the primary. */
	unsigned char face;
};

struct tm_line {
	int w;
	tm_cell c[];
};

/* What DECSC saves and DECRC restores: position, pen, pending wrap, origin
   mode and the character sets -- not just where the cursor was. */
struct tm_save {
	int set, r, c, wrap, om, gl;
	unsigned fg, bg, attr, ul;
	unsigned char g[2];
	unsigned char face;
};

/* Paul Williams' DEC parser states: ground, escape and its intermediates,
   the four CSI states, the five DCS states, OSC, SOS/PM, whose strings are
   consumed rather than shown, and APC, which is kept because the kitty
   graphics protocol is one. */
enum {
	T_GND, T_ESC, T_ESCI, T_CSIE, T_CSIP, T_CSII, T_CSIX,
	T_DCSE, T_DCSP, T_DCSI, T_DCSS, T_DCSX, T_OSC, T_SOS, T_APC
};

/* One picture a program put on this terminal: where it starts, the cells it
   covers, the kitty protocol's own id (0 for a sixel, which has none), and
   the escapes exactly as they came. See img.c. */
typedef struct tm_img tm_img;
struct tm_img {
	int r, c, rows, cols;
	unsigned id;
	/* Text is drawn over this one on purpose -- the kitty protocol's
	   z=-1 -- so a cell written inside it is not evidence it has gone.
	   A sixel carries no z and is paint, where writing over the cells
	   really does remove it, so this is 0 for one. */
	int under;
	/* Its layer, the kitty z it was placed at (0 when it named none):
	   two pictures at one corner on different layers are a wallpaper
	   and a window's picture, both wanted. */
	long z;
	str data;
	/* How much of data is the transmission itself, and its size in
	   pixels: an edit of the whole of it replaces every edit after that,
	   so a film edited frame by frame keeps one frame, not all of them. */
	size_t base;
	long pw, ph;
	/* Changes whenever data does, from one count for every emulator in
	   the process, so no two pictures ever share one (Gitea #690). */
	unsigned long ser;
};

/* The most a kept picture's escapes may hold. A program's picture reaches a
   held display only through what this emulator keeps (hold re-emits it), so
   one past the bound is not shown at all: at 4 MB, a Browser window wider
   than about 160 columns in pixels -- a raw frame, uncompressed -- arrived
   as an empty area (Gitea #292). 64 MB is a full 3840x2160 screen sent raw,
   about 33 MB of base64, with room; the bound is still there so a program
   cannot make the emulator hold without limit. */
#ifndef TM_KSTK
#define TM_KSTK 32
#endif

/* How many rectangle copies (DECCRA) are remembered for a relay to replay
   on a real terminal that does them too (Gitea #337): a relay further
   behind than this diffs instead, which is always correct. */
#ifndef TM_COPMAX
#define TM_COPMAX 64
#endif

#ifndef TM_IMGMAX
#define TM_IMGMAX (64u << 20)
#endif

/* Conceal (SGR 8) has no display attribute of its own: the cell is drawn
   as a blank instead, so it lives above DP_ATTRS and never reaches pen(). */
#ifndef TM_HIDE
#define TM_HIDE 0x10000u
#endif

struct tm_t {
	int id, pty, rows, cols;
	tm_cell *g, *alt;
	int cr, cc;
	int top, bot;
	unsigned fg, bg, attr, ul;
	unsigned dfg, dbg, dattr;
	/* The pen's face, and what each of FNT's slots is bound to -- ten
	   because its slots are 1 to 9, 0 unused; a number above 255 leaves
	   the slot unbound, as does one the terminal does not have. */
	unsigned char face, fnt[10];
	int vis, wrapnext, autowrap, inalt, done;
	/* Up by one every time the program has been fed anything, so a
	   window manager can ask whether there is any reason to draw this
	   terminal again rather than drawing it on the chance there is. */
	unsigned gen;
	int st;
	long *pv;
	unsigned char *ps;
	int pn, pcap, pcur, pdig;
	int pfx;
	str in, os, title, clip;
	unsigned long sent, took;
	int said;
	/* The pointer shapes the program asked for (OSC 22, Gitea #373), one to
	   a line, the last the one in force: a set replaces it, a push adds,
	   a pop takes one off, an empty set clears them. */
	str ptrs;
	unsigned link;
	char **lk;
	int lkn, lkcap;
	int bells;
	str out, nq;
	int ofin, obel;
	unsigned uacc;
	int uneed, ulen;
	unsigned last;
	unsigned char gset[2];
	int gl;
	tm_save sv[2];
	int ckm, kpam, om, irm, lnm, focus;
	unsigned char *tabs;
	char **xp;
	int xn, xcap;
	int sync;
	long synct;
	tm_cell *frz;
	int fcr, fcc;
	int hasrgb;
	/* Each half is the caller's own only when it gave one. A translucent
	   window leaves the background default on purpose, so the display
	   can put the wallpaper's own colour there (Gitea #184); a window
	   drawn in the real terminal's colours over a picture wallpaper
	   leaves the foreground default and names a background, because a
	   cell with no background is exactly what the picture is composited
	   below (Gitea #194). */
	/* Whether anybody downstream drains what this emulator passes on
	   (tm_api_pass), which is what tells a relay from the terminal: a
	   device query about the real terminal is passed to them rather
	   than answered here, since the answer is theirs to give and not
	   ours to guess (Gitea #216). Observed rather than declared -- the
	   one thing that distinguishes `hold`, which drains every frame,
	   from a window of the desktop, which never does. */
	int relayed;
	/* The kitty keyboard protocol's flags the program has asked for, and
	   the stack its pushes saved, one byte an entry (Gitea #326). Kept
	   whether or not anybody relays them; answered only for a relay. */
	int kbd;
	str kst;
	/* What this terminal answered while it had no pty to answer on --
	   inside hold, which owns the program's pty itself -- kept for the
	   relay to hand back (Gitea #370). */
	str rq;
	/* The copies DECCRA made, a ring of TM_COPMAX: copseq counts every
	   one ever made, copbase is the first still meaningful -- a resize
	   moves it, since the coordinates no longer describe this grid. */
	tm_cop *cops;
	unsigned copseq, copbase;
	int nobg;
	int nofg;
	unsigned rgbfg, rgbbg;
	tm_line **sb;
	int sbcap, sbn, sbh, sbmax, view;
	int mmode, msgr, bpaste;
	/* DEC 1016, SGR-Pixels: the program wants the pointer's position in
	   pixels of this grid, which it is given whether or not whoever feeds
	   the mouse knows them -- a cell's centre when it does not -- so the
	   mode is always answered as known (Gitea #370). */
	int mpix;
	/* DEC 7701, Blit's pointer lock (Gitea #379): 0, or the number of the
	   ask now in force -- plockn counts them -- so a relay can tell a new
	   ask from the one a display already gave back. Never answered as a
	   mode here: whether a lock can be held is the display's to say. */
	int plock, plockn, plockr, plockc, plockpos;
	tm_cell nil;
	long tot, sa, sz;
	int sel, sca, scz;
	int cshape;
	/* The pictures this terminal is holding (img.c), a generation that
	   changes whenever the set does, the cell size whoever owns the real
	   terminal has told us about -- without which a sixel cannot be
	   placed at all -- and the one being gathered chunk by chunk. */
	tm_img *img;
	int imgn, imgcap;
	unsigned imgen;
	int cellw, cellh;
	str imgb;
	int imgr, imgc, imgrows, imgcols, imgon, imgunder, imgwhole;
	unsigned imgid;
	/* The scrolls since this terminal was last drawn, for the hint its
	   draw gives the display (Gitea #353): one region and the rows it
	   moved, or bad once two different regions or directions have, and
	   what the last draw was -- where, at what size, on which screen and
	   how far back the view was -- since a hint is only true against the
	   same picture of the same rectangle. */
	int sltop, slbot, sln, slbad;
	int drok, drrow, drcol, drh, drw, drrows, drcols, dralt, drview;
};

tm_t *tm_find(int id);
int tm_savefile(tm_t *t, const char *path);
int tm_loadfile(tm_t *t, const char *path);
tm_t *tm_new(int rows, int cols);
void tm_free(tm_t *t);
int tm_size(tm_t *t, int rows, int cols);
tm_cell *tm_regrid(tm_t *t, tm_cell *old, int orows, int ocols, int rows,
		   int cols, int from, int to);

tm_cell *tm_at(tm_t *t, int r, int c);
void tm_blank(tm_t *t, tm_cell *c);
int tm_shift(tm_t *t, int dr, int dc);
void tm_unwide(tm_t *t, int r, int c);
void tm_erase(tm_t *t, int r0, int c0, int r1, int c1);
void tm_scroll(tm_t *t, int n);
void tm_ilines(tm_t *t, int n);
long tm_par(tm_t *t, int n, long def);
void tm_deccra(tm_t *t);
int tm_copyop(tm_t *t, unsigned seq, tm_cop *out);
void tm_dlines(tm_t *t, int n);
void tm_ichars(tm_t *t, int n);
void tm_dchars(tm_t *t, int n);
void tm_lf(tm_t *t);
void tm_glyph(tm_t *t, unsigned cp);
const char *tm_ext(tm_t *t, const tm_cell *k);
void tm_cellstr(tm_t *t, const tm_cell *k, str *out);
void tm_tabreset(tm_t *t);
int tm_plain(const tm_cell *k);
void tm_push(tm_t *t, const tm_cell *row, int w);
tm_line *tm_sbline(tm_t *t, int i);
tm_line *tm_pop(tm_t *t);
void tm_sbclear(tm_t *t);
tm_cell *tm_vat(tm_t *t, int r, int c);
int tm_view(tm_t *t, int n);
long tm_absrow(tm_t *t, int r);
void tm_selset(tm_t *t, int r, int c, int start);
int tm_insel(tm_t *t, long a, int c);
void tm_seltext(tm_t *t, str *out);
const tm_cell *tm_absline(tm_t *t, long a, int *w);

void tm_feed(tm_t *t, const char *b, size_t n);
void tm_reset(tm_t *t, int hard);
long tm_ms(void);
int tm_syncing(tm_t *t);
long tm_syncleft(tm_t *t);
void tm_draw(tm_t *t, const dp_api *dp, int row, int col, int h, int w,
	     int curon);
void tm_hint(tm_t *t, const dps_api *ds, int row, int col, int h, int w);
int tm_keybytes(tm_t *t, const char *name, str *out);
int tm_mouse(tm_t *t, const char *act, const char *btn, int r, int c,
	     int px, int py, str *out);
const char *tm_mname(tm_t *t);

/* The table offered under "terminal" -- defined in api.c, alongside the
   static instance it hands out, so tm_ini (in term.c) has something to pass
   to hibr_provide without that instance needing to be extern. */
void tm_pass(tm_t *t, const char *raw, size_t n);
void tm_bell(tm_t *t);
void tm_imgdrop(tm_t *t, int i);
void tm_imgclear(tm_t *t);
void tm_imgunplace(tm_t *t);
void tm_imghit(tm_t *t, int r, int c);
void tm_imgkeep(tm_t *t, int r, int c, int rows, int cols, unsigned id, int under,
		const char *p, size_t n);
long tm_imgkey(const char *s, int k);
long tm_imgz(const char *p, size_t n);
int tm_imgisplace(const char *p, size_t n);
int tm_imgkeyc(const char *s, int k);
void tm_apcraw(tm_t *t, str *o);
void tm_apcend(tm_t *t);
void tm_imgparams(tm_t *t, str *o);
void tm_sixelend(tm_t *t);
void tm_send(tm_t *t, const char *p, size_t n);
void tm_note(tm_t *t, const char *title, size_t tn, const char *body);
unsigned tm_linkid(tm_t *t, const char *uri);
int tm_api_clip(int id, str *out);
int tm_api_pass(int id, str *out);
int tm_api_title(int id, str *out);
int tm_api_pointer(int id, str *out);
int tm_api_plock(int id);
int tm_api_plockat(int id, int *r, int *c);
void tm_imgarea(tm_t *t, int r0, int c0, int r1, int c1);
void tm_ptrosc(tm_t *t, const char *p);
unsigned tm_api_linkat(int id, int r, int c);
const char *tm_api_linkuri(int id, unsigned link);
const tm_api *tm_apiget(void);

extern const dpc_api *tm_dpc;

extern unsigned long tm_imgser;

#endif
