#ifndef DP_H
#define DP_H

#include "../display.h"
#include "../gfxask.h"
#include <termios.h>
#include <sys/select.h>
#include <signal.h>



/* Synchronized output's pair, which brackets every frame cn_flush sends. */
#ifndef CN_SYNCH
#define CN_SYNCH "\033[?2026h"
#endif
#ifndef CN_SYNCL
#define CN_SYNCL "\033[?2026l"
#endif

/* Where the console's own copy of the terminal's descriptor starts: clear of
   0-9, of a {var} redirection's own 10 upward, and of a process
   substitution's 60. */
#ifndef CN_FDBASE
#define CN_FDBASE 120
#endif

/* The kitty z-index a picture drawn under the text is placed at. The
   protocol has two layers below the glyphs: a negative z is under the text
   but *over* each cell's own background colour, and only a z below
   INT32_MIN/2 (-1073741824) is "drawn under cells with non-default
   background colors". A wallpaper wants the second -- the desktop paints a
   window's face in a real colour and blanks only the cells the picture is
   meant to show through -- so z=-1 composited every window's fill away and
   left the glyphs floating on the picture (Gitea #175). One below the
   threshold rather than INT32_MIN, so anything that ever wants to go under
   this still can. */
#ifndef CN_ZUNDER
#define CN_ZUNDER (-1073741825)
#endif
/* And the wallpaper further down still, since a window's own picture is in
   that layer too (Gitea #374): placed below the cells, a window over part of
   it covers that part with its own cells and its shadow, as the terminal
   composites them, where a picture over the text had to be dropped whole.
   The threshold is strict -- kitty and Blit both test z < -2^30 -- so a
   window picture cannot sit above the wallpaper at the wallpaper's own z +
   1; the wallpaper moves instead. */
#ifndef CN_ZWALL
#define CN_ZWALL (-1610612736)
#endif

/* Each pane's pictures have a band of layers this wide above the
   wallpaper, its window's own picture in the middle of it, so a program
   window's subsurfaces (Gitea #496) can go under its picture and over it,
   each at a layer of its own -- Blit orders equal layers by image id, which
   is not the stacking meant. */
#ifndef CN_ZBAND
#define CN_ZBAND 64
#endif

/* A picture with its own transparency goes above the cells (z > 0), where
   the terminal blends it onto whatever each cell shows: a tray icon over a
   see-through bar. CN_IMG_ALPHA marks it through cn_image, a bit above
   every DP_IMG_ flag; its pixels are RGBA. */
/* The placement id every picture the console transmits carries, so placing
   it again at another cell moves it rather than adding a second
   (Gitea #559). */
#ifndef CN_KPLACE
#define CN_KPLACE 1u
#endif
#ifndef CN_ZOVER
#define CN_ZOVER 1
#endif
#ifndef CN_IMG_ALPHA
#define CN_IMG_ALPHA 0x100u
#endif

#ifndef CN_GFX_NONE
#define CN_GFX_NONE 0
#define CN_GFX_SIXEL 1
#define CN_GFX_KITTY 2
#endif

typedef struct cn_cell cn_cell;
typedef struct cn_grid cn_grid;
typedef struct cn_pane cn_pane;

struct cn_cell {
	unsigned cp;
	char *ext;
	unsigned fg, bg, attr;
	/* The line colour framing and underline are drawn in (SGR 58), a DP_
	   colour; DP_DEFAULT draws them in the foreground. */
	unsigned ul;
	unsigned link;
	unsigned char w, cont;
	/* The face it is drawn in, a number the terminal listed (Blit ADR
	   0243, Gitea #660), 0 for its primary. */
	unsigned char face;
};

struct cn_grid {
	int rows, cols;
	cn_cell *c;
};

struct cn_pane {
	char *nm;
	int row, col, h, w;
	/* Where the pane's own coordinates start, inside its rectangle: a
	   window drawn with no border keeps the row and column its content
	   has always begun at, and they land on its edge. The rectangle is
	   still the window's, for ownership, hits and copies. */
	int orow, ocol;
	int top;
	/* Whether its last move was sent as a rectangle copy (Gitea #337),
	   which `console copied` answers, so the desktop can leave a window
	   the copy already drew undrawn. */
	int copied;
	/* Whether anything was written through it since the last flush, so
	   a picture of its it did not place again is known to have gone
	   (Gitea #346). */
	int drawn;
	/* How far it is faded, percent, and to what (`console fade`): its
	   pictures are tinted as much (tint.c). And the frames they are
	   getting: since when they are counted, how many, the last, and
	   whether that makes a film of them, whose tint is held back. */
	int fpct;
	unsigned fto;
	long long fsince, flast;
	int fn, film, held;
	/* Its film is tinted too (`console fade ... playing`). */
	int fplay;
};

/* A pane marked `top` is above everything, whatever the stack says: a cell
   inside it is written only by drawing through that pane, so no window, no
   shadow, no menu and no picture can cover it (the desktop's menu bar).
   cn_ttop and cn_tbot are the rows any top pane spans, a band a write
   outside it is refused by in two comparisons; cn_wpane is the pane a write
   is being made through, set by cn_pput and cn_pfill for its length. */
extern int cn_ttop, cn_tbot, cn_tok;
extern const cn_pane *cn_wpane;
void cn_tband(void);
int cn_ptopat(int row, int col);
cn_pane *cn_ptopin(int row, int col, int h, int w);
cn_pane *cn_ptopinx(int row, int col, int h, int w, const cn_pane *own);
long long cn_wms(void);
/* How long a picture under the text nobody placed is kept, waiting for its
   replacement to be sent whole before it goes (Gitea #559). */
#ifndef CN_ORPHMS
#define CN_ORPHMS 1000
#endif
void cn_imgmove(const char *pane, int dr, int dc);

int cn_open(sh *s);
void cn_close(sh *s);
int cn_isopen(void);
void cn_size(int *rows, int *cols);
int cn_resized(void);
int cn_pending(void);
void cn_reassert(void);
void cn_mouseon(int mode);
void cn_signals(int on);
void cn_clip(const char *t);
void cn_pen(unsigned fg, unsigned bg, unsigned attr);
void cn_iconpen(unsigned bits);
void cn_getpen(unsigned *fg, unsigned *bg, unsigned *attr);
void cn_penul(unsigned ul);
void cn_keepfb(unsigned fb);
unsigned cn_getul(void);
void cn_clear(void);
int cn_put(int row, int col, const char *t);
void cn_fill(int row, int col, int h, int w, const char *t);
void cn_bell(void);
void cn_notify(const char *t);
void cn_link(const char *uri);
int cn_fitq(void);
/* The pixel size of a cell, from the terminal's own ws_xpixel/ws_ypixel: 0
   when it says nothing, which is what a plain pty does and what a backend
   that cannot place pixels must take as "no pictures here". */
void cn_cellpx(int *w, int *h);
int cn_prect(const char *nm, int *row, int *col, int *h, int *w);
extern cn_grid cn_back, cn_front;
/* sixel.c: a picture as the bytes a terminal paints, in the fixed 6x6x6
   palette or one chosen from the picture itself. */
void six_encode(const unsigned char *rgb, int w, int h, int chosen, str *o);
/* kitty.c: a picture as the kitty graphics protocol's own escape, which is an
   object with an id rather than paint, so every one placed is deleted later. */
unsigned kt_id(void);
void kt_idload(sh *s);
void kt_idsave(sh *s);
void kt_encode(const unsigned char *rgb, int iw, int ih, int cols, int rows,
	       unsigned id, long z, int comp, int alpha, str *o);
void kt_del(str *o, unsigned id);
void kt_delp(str *o, unsigned id);
void kt_place(int cols, int rows, unsigned id, long z, str *o);
void kt_placep(int cols, int rows, unsigned id, unsigned pid, long z, str *o);
void kt_placesub(unsigned id, unsigned pid, int sx, int sy, int sw, int sh,
		 int ox, int oy, int dw, int dh, long z, str *o);
void kt_placepc(int cols, int rows, unsigned id, unsigned pid, long z, int sx,
		int sy, int sw, int sh, str *o);
void kt_edit(const unsigned char *rgb, int iw, int ih, int x, int y,
	     unsigned id, str *o);
void kt_delall(str *o);
/* How many times anything has written to the grid or placed a picture. A
   flush compares it with its own last reading to tell a new frame from the
   same one flushed twice (Gitea #118). */
extern size_t cn_wrote;
/* image.c: a picture the console keeps as a region of the grid. */
int cn_image(sh *s, const char *pane, int row, int col, int h, int w,
	     const unsigned char *rgb, int iw, int ih, unsigned flags);
int cn_over(sh *s, const char *pane, int row, int col, int h, int w,
	    const unsigned char *rgba, int iw, int ih);
void cn_overpx(sh *s, int *w, int *h);
void cn_imgscalesrc(const unsigned char *in, int iw, int ih,
		    int rx, int ry, int rw, int rh,
		    unsigned char *out, int w, int h);
void cn_imgscalea(const unsigned char *in, int iw, int rx, int ry, int rw,
		  int rh, unsigned char *out, int w, int h);
void cn_imgcheck(int again);
int cn_imgkeep(sh *s, int row, int col, int h, int w);
size_t cn_imgsend(str *b, int over);
/* The deletes owed to the terminal for pictures that have gone, emitted
   before the diff so the text underneath is painted in the same frame. */
size_t cn_imgdels(str *b);
size_t cn_imgdlate(str *b);
void cn_imgowelate(unsigned id);
void cn_imgclear(void);
void cn_imgunedit(void);
extern int cn_reenter;
extern int cn_keep;
int cn_wipedue(void);
void cn_enterseq(str *b);
int cn_imgat(int row, int col);
int cn_imgrect(int row, int col, int h, int w);
int cn_imgcellat(int row, int col, unsigned *out);
/* Whether a picture drawn under the text covers this cell at all, asked
   without wanting its colour there -- what decides whether a cell's
   background has to be kept distinguishable from the terminal's own. */
int cn_imgunderat(int row, int col);
unsigned cn_bgtrans(int row, int col, unsigned b);
unsigned cn_tbelow(int row, int col, unsigned now);
unsigned cn_bgfor(int row, int col, unsigned old);
void cn_layer(const char *name);
void cn_layerforget(int r, int c, int h, int w);
int cn_translucent(int pct, unsigned fb);
void cn_transmatch(unsigned bg);
int cn_transon(unsigned bg);
size_t cn_imgn(void);
/* A stream's picture, whose frames another program sends (Gitea #486):
   placed and kept by image.c, its frames and answers by stream.c. */
int cn_imgdma(sh *s, const char *pane, int row, int col, int h, int w,
	      unsigned sid, unsigned *cid);
/* A subsurface's place (Gitea #496): px, py, pw by ph in its window body's
   own pixels, and its slot in the window's layers (dpf_api's sub). */
typedef struct cn_dsubr {
	int px, py, pw, ph, slot;
	int crop;		/* the whole box, showing only px, py, pw by ph */
} cn_dsubr;
int cn_imgdmas(sh *s, const char *pane, int row, int col, int h, int w,
	       unsigned sid, unsigned *cid, const cn_dsubr *sr);
int cn_imgsubbox(const cn_dsubr *sr, int *row, int *col, int *h, int *w,
		 int *sx, int *sy, int *sw, int *sh, int *ox, int *oy, long *z);
void cn_imgdmadrop(unsigned sid);
unsigned cn_imgdmaid(unsigned sid);
long cn_imgz(const char *pane, int lo, unsigned flags);
void cn_imgblank(int row, int col, int h, int w);
int cn_bfdrain(void);
int cn_bfconn(void);
int cn_fdon(sh *s);
int cn_fdhookset(fd_set *r, int mx);
int cn_fdhookrun(fd_set *r);
int cn_fdhookprune(void);
size_t cn_fdhookn(void);
int cn_fdhook(int fd, int (*fn)(void *ctx, int fd), void *ctx);
void cn_imgdmaresend(void);
void cn_fdunhook(int fd);
int cn_dcan(sh *s, str *fmts, int *fence);
int cn_dplace(sh *s, const char *pane, int row, int col, int h, int w,
	      unsigned sid);
int cn_dsub(sh *s, const char *pane, int row, int col, int h, int w,
	    unsigned sid, int px, int py, int pw, int ph, int slot);
int cn_dcrop(sh *s, const char *pane, int row, int col, int h, int w,
	     unsigned sid, int sx, int sy, int sw, int sh);
int cn_dframe(sh *s, unsigned sid, const unsigned char *h, size_t hn,
	      const int *fds, int n);
void cn_ddrop(sh *s, unsigned sid);
void cn_danswers(void (*fn)(void *ctx, const char *line), void *ctx);
int cn_dinput(sh *s, unsigned sid, const char *verb, const char *path);
int cn_dsay(sh *s, const char *line);
int cn_dbfon(sh *s, const char *line);
int cn_dbfread(void *ctx, int fd);
extern char *cn_keepl;
extern str cn_kbls, cn_kbres;
extern long cn_kbcur, cn_kbgen;
extern int cn_kbasked;
extern str cn_rates;
extern long cn_rategen;
extern int cn_rateasked;
int cn_kbwoke(void);
/* Whether pictures can be drawn as pixels, and how: CN_GFX_NONE, CN_GFX_SIXEL
   or CN_GFX_KITTY. From HIBR_GFX, then from what the terminal itself
   answered (cn_gotcap), and only then from its name -- a name says what a
   family usually does, and inside `hold` it is the session's own name,
   frozen when it was started, so a client reattaching from another machine
   could never change it (Gitea #216).
   The name of the one in force, for `console gfx`. */
int cn_gfx(sh *s);
int cn_gfxsure(sh *s);
const char *cn_gfxname(int k);
extern volatile sig_atomic_t cn_wgen;
unsigned cn_dim1(unsigned v, int pct, unsigned deflt);
/* What the terminal says its own colours are, and what a colour resolves
   to on it -- see the comment on cn_tbgv in term.c for why a display that
   places a picture under the text has to know. The longest reply worth
   waiting for the end of. */
#ifndef CN_STRMAX
#define CN_STRMAX 4096
#endif
#ifndef CN_OSCMAX
#define CN_OSCMAX 64
#endif
void cn_askcolours(void);
void cn_askmaybe(void);
/* What the terminal answered about drawing pictures: kind is CN_GFX_KITTY
   or CN_GFX_SIXEL, yes 1 or 0. */
void cn_gotcap(int kind, int yes);
extern int cn_editoks, cn_imgedit;
int cn_canedit(void);
int cn_canwhole(void);
extern int cn_imgfd;
void cn_imgfddrop(void);
void cn_fdfail(void);
void cn_lockstray(void);
size_t cn_seqlen(const char *p, size_t n);
size_t cn_strend(const char *p, size_t n);
int cn_hudon(sh *s);
int cn_status(sh *s, const char *p, size_t n);
unsigned char *cn_imgbuild(const unsigned char *rgb, int iw, int ih, int sx,
			   int sy, int sw, int sh, int tw, int th);
void cn_gotcolour(int which, int idx, unsigned rgb);
unsigned cn_termbg(void);
int cn_termbgok(void);
unsigned cn_rgbof(unsigned v);
/* The background a cell is actually written with: its own, unless that is
   exactly the terminal's and a picture drawn under the text would be let
   through it. */
unsigned cn_opaque(int row, int col, unsigned bg);
void cn_darken1(int row, int col, int h, int w, int pct, int once, int half);
unsigned cn_mix(unsigned a, unsigned b, int pct);
int cn_fade(cn_pane *p, int pct, unsigned to, int play);
void cn_imgframes(unsigned id, int n);
size_t cn_imgboxes(const char *pane, int **box);
void cn_tintframe(const char *pane, int n);
size_t cn_tintdo(str *b);
long cn_tintwait(void);
void cn_tintdue(void);
void cn_tintclear(void);
void cn_shadow(int row, int col, int h, int w, unsigned bits, unsigned ul,
	       int r0, int c0, int r1, int c1, int inpane);
void cn_tint(int row, int col, int h, int w, unsigned colour, int pct, int r0,
	     int c0, int r1, int c1);
unsigned cn_halfof(const cn_cell *k, int top, int *isbg);
void cn_darkhalf(cn_cell *k, int r, int c, int pct, int half);
void cn_split(int row, int col);
int cn_inpane(int row, int col);
void cn_setdim(unsigned fg, unsigned bg);
void cn_cursor(int row, int col, int vis);
long cn_flush(void);
int cn_key(int ms, str *out);
extern size_t cn_eaten;
void cn_watchadd(int fd);
void cn_watchdel(int fd);
void cn_watchin(int fd, int on, int tmp);
int cn_wis(size_t i);
size_t cn_wlist(int **fds);
void cn_gotkbd(void);
/* SGR-Pixels, 1016 (Gitea #370): whether a program asked for the pointer
   in pixels, whether the terminal said it can report them (-1 not said, 0
   no, 1 yes), and whether it has been asked to. A report decoded while
   pixels are in force carries `x,y` after its cell, and `-` when they were
   asked for and are not. */
extern int cn_pixwant, cn_pixok, cn_pixon;
/* The pointer's shape (Gitea #373): what the terminal said about hiding it
   (-1 nothing, 0 cannot, 1 can) and the shape asked for. */
extern int cn_ptrok, cn_ptrset;
/* The pointer lock (Gitea #379): what the terminal said it can do (-1, 0,
   1) and whether one is held. A report decoded while it is reads as
   `mouse rel ACT BTN DX DY`, the deltas signed. */
extern int cn_lockok, cn_locked;
extern long long cn_sent;
/* Whether an erase paints the pen's background (bce), as the terminal
   answered XTGETTCAP or as hibr's own emulator does (Gitea #353). */
extern int cn_bce;
/* Whether the terminal repeats a character (REP), and how many colours it
   takes, from what it answered (Gitea #353): cn_rep -1 not said; cn_tc the
   answers so far, which cn_depth reads through gx_depth. */
extern int cn_rep;
extern gx_tcap cn_tc;
int cn_depth(void);
void cn_forcedep(int v);
void cn_gottcap(gx_tcap *tc);
/* Faces (Gitea #660): the pen's, which every write lays and cn_pen puts
   back to the primary as it does the line colour; the slots bound on the
   terminal, and the face it has in force -- each forgotten whenever the
   terminal's state is. A face is only ever sent to a terminal that said
   Fnt, and only one it listed. */
extern unsigned cn_pface, cn_lface;
extern int cn_lset;
extern gx_faces cn_fs;
void cn_face(unsigned f);
#ifndef CN_ECHMIN
#define CN_ECHMIN 8
#endif
void cn_csin(str *b, long n, char f);
int cn_blankok(const cn_cell *k);
extern str cn_ptrnm;
void cn_gotptr(int yes);
void cn_pointer(const char *nm);
int cn_gotlock(int state);
void cn_lock(int on, int r, int c);
void cn_gotmpix(int yes);
void cn_pixapply(void);
extern int cn_kbdon, cn_phases, cn_kev, cn_modseen;
extern unsigned cn_kcode, cn_kbase, cn_kmods;
int cn_kphases(int on);
int cn_wmuted(int fd);
int cn_colour(const char *t, unsigned *out);
unsigned cn_attr(const char *t);

void cn_inval(void);
void cn_gfree(cn_grid *g);
int cn_gsize(cn_grid *g, int rows, int cols);
void cn_cellset(cn_cell *c, unsigned cp, const char *ext, size_t en);

int cn_shot(const char *path, const char *fmt, int r0, int c0, int h, int w);

/* Marks a cell a shadow has already darkened, so casting the same shadow
   again does nothing. Darkening is multiplicative: without this, a shadow
   cast on two frames running comes out twice as dark, and every scheme for
   casting it exactly once per repaint has to be kept in step with every
   scheme for deciding what to repaint -- which went wrong three times
   running. A private bit above every DP_ attribute, never emitted: the SGR
   builder tests each flag it knows by name. Any ordinary write to the cell
   clears it, because cn_put and cn_fill assign the pen's own attributes. */
#ifndef CN_SHADOWED
#define CN_SHADOWED (1u << 16)
#endif
/* A cell a fill laid down, glyph and all: a pattern, such as a wallpaper's,
   rather than text, which a half-block shadow may replace (Gitea #340).
   Private like CN_SHADOWED, and never emitted. */
#ifndef CN_FILLED
#define CN_FILLED (1u << 17)
#endif
/* A cell already faded, a window's that has not the focus (console fade), so
   the same fade every frame changes it once; any ordinary write clears it,
   as it does CN_SHADOWED. Private, and never emitted. */
#ifndef CN_FADED
#define CN_FADED (1u << 15)
#endif
/* The marks that say nothing about how a cell looks, left out wherever two
   cells are compared or one is sent. */
#ifndef CN_MARKS
#define CN_MARKS (CN_FILLED | CN_FADED)
#endif

/* A cell an app's own console holds that the app did not draw this frame:
   whatever the desktop draws there shows (ADR 0050, the cell record's n).
   A code point no glyph has, and not cn_inval's 0xFFFFFFFF, which says a
   front cell is unknown. */
#ifndef CN_NONE
#define CN_NONE 0xFFFFFFFEu
#endif
/* A cell an `under` pen wrote over none, in an app's own console: its
   background is only the pen's fallback, and the desktop keeps the one
   beneath it, as cn_put does with CN_KEEPBG -- the record's kept bit. And
   the translucency it was written under, 0 for the window's own, in three
   bits above it. Private, and stripped before a cell reaches the screen. */
#ifndef CN_KEPT
#define CN_KEPT (1u << 20)
#define CN_TSSHIFT 21
#define CN_TSMASK (7u << CN_TSSHIFT)
#endif
/* Whether this console is an app's own, with no terminal: writes go to a
   headless screen whose views cells.c sends to the desktop as records, and
   the translucency bits every write carries there. */
extern int cn_hl;
extern unsigned cn_hlts;
int cn_putg(int row, int col, unsigned cp, const char *ext, size_t en, int w,
	    int g);
void cn_cellext(cn_cell *c, const char *t, size_t n);
int cn_gband(int row);
int cn_same(const cn_cell *a, const cn_cell *b);
/* The common case of cn_same, asked in line before it is called: every
   field equal and no combining characters on either. tcc inlines nothing,
   and the flush and an app's diff ask this of every cell of a frame. A
   false answer means only "ask cn_same". */
#ifndef CN_SAMEQ
#define CN_SAMEQ(a, b) ((a)->cp == (b)->cp && (a)->fg == (b)->fg && \
	(a)->bg == (b)->bg && (a)->attr == (b)->attr && (a)->ul == (b)->ul && \
	(a)->link == (b)->link && (a)->w == (b)->w && (a)->cont == (b)->cont && \
	(a)->face == (b)->face && !(a)->ext && !(b)->ext)
#endif
void cn_transget(unsigned *fb, unsigned *mat);
/* How long an app waits, after its channel fails, for the desktop's process
   to finish ending before it calls the failure an error (cw_deskgoing). */
#ifndef CW_GONEMS
#define CW_GONEMS 250
#endif
/* The cell record's bounds (ADR 0050, "The cell record"): bytes read from a
   connection a pass, the longest line, the most a run of one cell takes,
   one cell's text, a URI, the URIs live on a connection together, the link
   IDs and the translucencies one may name at once. */
#ifndef CN_CWPASS
#define CN_CWPASS 262144
#define CN_CWLINE 65536
#define CN_CWRUN 96
#define CN_CWCELL 32
#define CN_CWURI 2048
#define CN_CWLKB 65536
#define CN_CWLINKS 1024
#define CN_CWTS 7
/* Where a run's face rides in its attribute field: above every bit an
   attribute uses, so a record from before faces reads as the primary. */
#define CN_CWFACE 24
/* The most bytes of RGBA a picture over an app's cells (`a`) may carry: an
   icon's few cells -- 128 by 128 pixels -- and nothing bigger ever takes
   the cells channel. */
#define CN_CWALPHA 65536
/* And how many of them one view may hold at once: a tray's icons, never a
   film's frames. */
#define CN_CWAPICS 32
/* The shared name an app's process reads the desktop's display from (wm/
   picmode.hibr): "kitty 10 20", "sixel 8 16" or "none 0 0", taken by the
   desktop once a frame and sent to every app (ADR 0050). */
#define CN_CWGFX "DT_GFX"
#endif
int cw_verb(sh *s, int ac, char **av);
int ck_verb(sh *s, int ac, char **av);
void cw_pmoved(const char *pane, cn_pane *p);
int cw_alpha(const char *pane, int row, int col, int h, int w,
	     const unsigned char *rgba, int iw, int ih);
void cw_overpx(int *w, int *h);
int cw_image(const char *pane, int row, int col, int h, int w,
	     const unsigned char *rgb, int iw, int ih, unsigned flags);
void cw_cellpx(int *w, int *h);
int cw_picon(void);
int cw_imgdma(const char *pane, int row, int col, int h, int w, unsigned sid,
	      unsigned *cid, int sub);
unsigned cw_dmaslot(unsigned sid);
void cw_dmadrop(unsigned sid);
int cw_dsend(const unsigned char *h, size_t hn, const int *fds, int n);
void cw_regrantall(void);
unsigned cn_hash(const void *p, size_t n, unsigned h);
long cw_flush(void);
void cw_peerat(int fd);
int cw_deskgone(void);
int cw_deskgoing(void);
int cw_pidgone(long pid);
void cw_size(int *rows, int *cols);
void cw_tsnow(int pct, unsigned fb, unsigned mat);
void cw_fin(void);
int cn_dpopen(void);

/* A pen's background that is the cell's own: a write keeps the background
   already there -- the wallpaper's colour, the window beneath, or none over
   a picture, so the picture shows through -- for what draws only part of
   its cell and must let the rest be whatever it covers, the window chrome
   Blit draws with Chalk and Slate glyphs (ADR 0210). `under` in a pen, or
   `under:COLOUR`, where COLOUR is what a cell nothing was ever painted
   under takes: the wallpaper never paints beneath a window, so a cell of
   one is empty until the window is drawn, and the caller knows what the
   wallpaper there would have been. Private to the console and never stored
   in a cell: it is resolved as the cell is written. */
#ifndef CN_KEEPBG
#define CN_KEEPBG 0x4000000u
#endif

/* What a still picture's payload is compressed as before it goes out
   (Gitea #129). Zlib by default: it is the protocol's own o=z, which a
   terminal that draws kitty pictures at all understands, where f=100 is a
   PNG that one taking f=24 may simply draw nothing for -- and q=2 means it
   cannot say so. `console imgcomp` chooses. */
#ifndef CN_COMP_NONE
#define CN_COMP_NONE 0
#define CN_COMP_ZLIB 1
#define CN_COMP_PNG 2
#endif

extern vec cn_panes;
extern int cn_quiet;
extern int cn_nofd;
extern pid_t cn_pid;
int cn_mine(void);
int cn_bare(int ms);
void cn_watchfree(void);
extern int cn_mousemode;
#ifndef CN_DETAIL_AUTO
#define CN_DETAIL_AUTO 0
#define CN_DETAIL_FULL 1
#define CN_DETAIL_HALF 2
#endif
extern int cn_imghalf;
extern int cn_filmhalf;
extern int cn_imgcomp;

typedef struct cn_ol cn_ol;
struct cn_ol {
	int on, r, c, h, w;
	unsigned fg, tl, hz, tr, vt, bl, br;
	unsigned *tt;
	int tn;
};
extern cn_ol cn_olay;

/* Rectangle copies (DECCRA, Gitea #337): cn_copym is `console copy`, 0
   auto, 1 on, 2 off. In auto a copy is sent when the thing that will apply
   it has said it can: hibr's own emulator by answering XTVERSION with
   `hibr-term ... deccra` (cn_vouch, cn_hterm), a hold server by
   HIBR_HOLDCOPY in the program's environment, and any other terminal by
   feature 28 in its device attributes (cn_da28) -- see cn_copyok. */
extern int cn_copym, cn_da28, cn_vouch, cn_hterm;
int cn_copyok(void);
int cn_copyrect(int r, int c, int h, int w, int dr, int dc, int back);
int cn_vscroll(int row, int col, int h, int w, int n);
/* How many moves of its bands a view keeps between two frames (cw_vscroll)
   or between two showings (cw_show): past it they are let go, and the rows
   are drawn as any are. */
#ifndef CN_CWMOVES
#define CN_CWMOVES 64
#endif
int cw_vscroll(int row, int col, int h, int w, int n);
void cn_gridcopy(cn_grid *g, int r, int c, int h, int w, int dr, int dc);
int cn_gridext(cn_grid *g, int r, int c, int h, int w);
void cn_copyclear(void);
unsigned cn_olat(int r, int c);
unsigned cn_olglyph(const char *t);
void cn_oltitle(const char *t);
int cn_behind(int on);
void cn_owninval(void);
cn_pane *cn_pfind(const char *nm);
cn_pane *cn_pset(const char *nm, int row, int col, int h, int w);
int cn_prect(const char *nm, int *row, int *col, int *h, int *w);
void cn_pclear(void);
int cn_pput(sh *s, const cn_pane *p, int row, int col, const char *t);
int cn_pfill(const cn_pane *p, int row, int col, int h, int w, const char *t);
void cn_praise(cn_pane *p);
void cn_plower(cn_pane *p);
int cn_pdrop(const char *nm);
int cn_isint(const char *t);
cn_pane *cn_phit(int row, int col);

#endif
