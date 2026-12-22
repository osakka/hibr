#define _GNU_SOURCE

#include "cn.h"
#include "../blitfr.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <poll.h>
#include <time.h>
#include <unistd.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <stddef.h>

const hf_api *cn_hold(sh *s);
int cn_d3conn(sh *s);
void cn_dans(const char *line);

extern char **cn_lk;
extern int cn_lkn;
extern unsigned cn_fg, cn_bg, cn_penat, cn_ul, cn_kfb, cn_plink;
extern int cn_fitg;

int cn_hl;
unsigned cn_hlts;

/* An app's own console (ADR 0050, "The cell record"): each view is a pane
   of its headless screen, laid one under the next, and what the desktop
   was last sent of it is the same rectangle of the front grid. */
typedef struct cw_av {
	char *nm;
	char *pn;
	long gen;
	int row, h, w;
	int sent;
	int drawn;
	/* The bands its app moved since the last frame (cw_vscroll), six
	   numbers each: row and column in the view, height, width, whether
	   up, and how many rows. */
	int *mv;
	size_t nmv;
	/* What the app's runtime bound it as (`cells bind`): its kind -- win,
	   pane, strip, saver, pop, bar -- and that kind's words, null until
	   bound; which of its window's callbacks its app has (CW_F*, -1 until
	   said); and its frame state, here alone: new (drawn whole on the
	   next pass), waiting for its _open, shut after its _close, when it
	   was last given input, and when its drawing began (microseconds of
	   the monotonic clock). */
	char *kind;
	vec args;
	int fns;
	int fresh, wait, shut;
	long long inat, t0;
} cw_av;

#ifndef CW_FDRAW
#define CW_FDRAW 1
#endif
#ifndef CW_FDIRTY
#define CW_FDIRTY 2
#endif
#ifndef CW_FIDLE
#define CW_FIDLE 4
#endif
#ifndef CW_FAWAKE
#define CW_FAWAKE 8
#endif
/* Its app has a _signin: the window's sign-in host is worked out after a
   draw and told to the desktop (Gitea #659). */
#ifndef CW_FSIGNIN
#define CW_FSIGNIN 16
#endif

/* A translucency an app set, by the ID the record names it with. */
typedef struct cw_ts {
	int on, pct;
	unsigned fb, mat;
	int dirty;
} cw_ts;

static int cw_afd = -1;
/* Where the desktop this console's records go to listens, as the channel's
   peer named it when it was opened, and that file's identity then: once it
   is gone or another, or its process has ended (a desktop killed leaves
   the file behind, Gitea #655), the desktop has closed down, and a write it
   no longer reads is the end of its session rather than a fault -- said
   once. A desktop still running that cut this app off stays an error. */
static char *cw_peer;
static dev_t cw_peerdev;
static ino_t cw_peerino;
/* The desktop process at the far end, when the channel opened (0 unknown). */
static long cw_peerpid;
static int cw_gonesaid;
static vec cw_avs;
static unsigned *cw_lid;
static size_t cw_lidn;
/* The record fixes how many link IDs and translucencies a connection names
   at once (CN_CWLINKS, CN_CWTS): which of this app's links each ID holds,
   and whether the desktop has been told yet. */
static unsigned cw_lown[CN_CWLINKS + 1];
static size_t cw_lbytes;
static int cw_ldirty[CN_CWLINKS + 1];
static cw_ts cw_ats[CN_CWTS + 1];
static int cw_said, cw_tssaid;

/* A picture this app draws in one of its views (ADR 0050, "Pictures"):
   where, by the app's own slot, the newest frame's sequence, size and
   hash, its sealed memfd kept so a server that lost it is sent it again,
   whether it was drawn since its view was last cleared, and whether the
   desktop has been told where it is. */
typedef struct cw_pic {
	char *view;
	int r, c, h, w;
	unsigned slot;
	unsigned long long seq;
	int pw, ph;
	unsigned sum;
	int live, said, mfd, held, gone;
	unsigned sid;
	/* A picture with its own transparency, laid over the view's cells:
	   its RGBA bytes, which go to the desktop on the cells channel
	   itself (`a`), never to the session's server. */
	unsigned char *px;
} cw_pic;

static vec cw_pics;
static sh *cw_sh;
/* The app's own connection to the session's server for its pictures, what
   a cell measures there while pictures may go (0 while they may not), the
   last time it was dialled, and the slots given out. */
static const hf_api *cw_hf;
static int cw_hfd = -1, cw_pcw, cw_pch, cw_hfsaid;
static long long cw_hftry;
static unsigned cw_slotn;
static int cw_subsaid, cw_alphasaid;

/* The desktop's side: a connection, and each view it was given. */
typedef struct cw_view cw_view;
/* Its links and translucencies by ID, as many as the record lets it name. */
typedef struct cw_conn {
	int fd;
	str in;
	unsigned lk[CN_CWLINKS + 1];
	size_t lkb[CN_CWLINKS + 1];
	size_t lkbytes;
	cw_ts ts[CN_CWTS + 1];
	long frames, cells, bytes;
	int skip, broken, gone, echo, pics;
	long pid;
} cw_conn;

struct cw_view {
	char *nm;
	cw_conn *k;
	long gen;
	char *pane;
	int r, c, h, w;
	cn_grid g;
	int *lo, *hi;
	int unc, again, chg;
	/* The bands its app moved, applied to the kept grid and not yet to the
	   screen: moved there when the view is next shown (cw_show), six
	   numbers each as the app's own. */
	int *mv;
	size_t nmv;
	/* Its app's pictures, by the app's slot: where in the view, the
	   desktop's own number for each as a stream, and the image id hold
	   was last told it is written as. */
	struct cw_vp *vp;
	size_t nvp;
};

typedef struct cw_vp {
	unsigned slot, sid, gid;
	int r, c, h, w, said, seen;
	/* One with its own transparency over the view's cells (`a`): its
	   RGBA bytes, iw by ih, placed by this console as dpover places one. */
	unsigned char *px;
	int iw, ih;
} cw_vp;

/* The desktop's own numbers for the apps' pictures, apart from any stream
   the frames module numbers; and whether every grant is owed again, hold's
   server having gone. */
static unsigned cw_sidn;
static int cw_regrant;

/* One run or none of a frame, kept until its e has arrived. */
typedef struct cw_op {
	char kind;
	int row, col, n;
	unsigned fg, bg, at, ul, lk, face;
	size_t off;
	unsigned slot;
	int pw, iw, ih;
} cw_op;

static vec cw_ks, cw_vs;

void cw_picclear(const char *nm);
void cw_vpshow(cw_view *v, cn_pane *p);

/* Append v in hex. */
void cw_hex(str *o, unsigned v)
{
	int sh = 28;

	while (sh > 0 && !(v >> sh))
		sh -= 4;
	for (; sh >= 0; sh -= 4)
		s_ch(o, "0123456789abcdef"[(v >> sh) & 15]);
}

void cw_runbind(cw_av *v);
static size_t cw_ri;

/* A view of this app's own console by name, or null. */
cw_av *cw_afind(const char *nm)
{
	size_t i;

	for (i = 0; i < cw_avs.n; i++)
		if (!strcmp(((cw_av *)cw_avs.p[i])->nm, nm))
			return cw_avs.p[i];
	return 0;
}

/* The view of this app's own console a pane is: its own name, or the pane
   another of its kind is drawn through. */
cw_av *cw_apane(const char *pn)
{
	size_t i;

	for (i = 0; i < cw_avs.n; i++)
		if (!strcmp(((cw_av *)cw_avs.p[i])->pn, pn))
			return cw_avs.p[i];
	return 0;
}

/* Every cell of a grid none. */
void cw_none(cn_grid *g, int r0, int h)
{
	int i, n;
	cn_cell *k;

	n = h * g->cols;
	k = g->c + (size_t)r0 * g->cols;
	for (i = 0; i < n; i++) {
		if (k[i].ext)
			free(k[i].ext);
		memset(&k[i], 0, sizeof k[i]);
		k[i].cp = CN_NONE;
		k[i].w = 1;
	}
}

/* Copy cell b into a, its combining characters with it. */
void cw_cellcopy(cn_cell *a, const cn_cell *b)
{
	char *e = a->ext;

	if (!e && !b->ext) {
		*a = *b;
		return;
	}

	*a = *b;
	a->ext = 0;
	free(e);
	if (b->ext)
		a->ext = xs(b->ext);
}

/* Lay the views one under the next in the headless screen, keeping what
   each holds and what was sent of it: rows the sum of their heights, the
   widest of them across. */
void cw_layout(void)
{
	cn_grid nb, nf;
	size_t i;
	int rows = 0, cols = 1, r, c, at = 0;
	cw_av *v;

	for (i = 0; i < cw_avs.n; i++) {
		v = cw_avs.p[i];
		rows += v->h;
		if (v->w > cols)
			cols = v->w;
	}
	if (rows < 1)
		rows = 1;
	memset(&nb, 0, sizeof nb);
	memset(&nf, 0, sizeof nf);
	nb.rows = nf.rows = rows;
	nb.cols = nf.cols = cols;
	nb.c = xm((size_t)rows * cols * sizeof *nb.c);
	nf.c = xm((size_t)rows * cols * sizeof *nf.c);
	memset(nb.c, 0, (size_t)rows * cols * sizeof *nb.c);
	memset(nf.c, 0, (size_t)rows * cols * sizeof *nf.c);
	cw_none(&nb, 0, rows);
	cw_none(&nf, 0, rows);
	for (i = 0; i < cw_avs.n; i++) {
		v = cw_avs.p[i];
		for (r = 0; v->row >= 0 && r < v->h; r++) {
			if (v->row + r >= cn_back.rows)
				break;
			for (c = 0; c < v->w && c < cn_back.cols; c++) {
				cw_cellcopy(&nb.c[(size_t)(at + r) * cols + c],
					    &cn_back.c[(size_t)(v->row + r) *
						       cn_back.cols + c]);
				cw_cellcopy(&nf.c[(size_t)(at + r) * cols + c],
					    &cn_front.c[(size_t)(v->row + r) *
							cn_front.cols + c]);
			}
		}
		v->row = at;
		cn_pset(v->pn, at, 0, v->h, v->w);
		at += v->h;
	}
	cn_gfree(&cn_back);
	cn_gfree(&cn_front);
	cn_back = nb;
	cn_front = nf;
	cn_fitg = (int)cn_wgen;
	cn_owninval();
	lg(HIBR_LDBG, "cells: headless screen %d by %d, %d views", rows, cols,
	   (int)cw_avs.n);
}

/* The size of this app's headless screen, for cn_size. */
void cw_size(int *rows, int *cols)
{
	*rows = cn_back.rows;
	*cols = cn_back.cols;
}

/* A band of a view its app says moved n rows since it was last drawn (the
   "scroll" interface, Gitea #353: a terminal window's program scrolled):
   what was sent of it is moved the same in the front grid, so the frame
   that follows sends only the rows that are new, and the move goes ahead of
   those rows in the view's frame, for the desktop to make in its kept grid
   and on its terminal by one copy (cw_show). Only within one view already
   sent whole. 1 when taken. */
int cw_vscroll(int row, int col, int h, int w, int n)
{
	size_t i;
	cw_av *v = 0;
	int k = n < 0 ? -n : n;

	for (i = 0; i < cw_avs.n; i++) {
		v = cw_avs.p[i];
		if (row >= v->row && row + h <= v->row + v->h)
			break;
		v = 0;
	}
	if (!v || !v->sent || !n || k >= h || w < 1 || col < 0 ||
	    col + w > v->w || v->nmv >= 6 * CN_CWMOVES)
		return 0;
	if (n > 0)
		cn_gridcopy(&cn_front, row + k, col, h - k, w, row, col);
	else
		cn_gridcopy(&cn_front, row, col, h - k, w, row + k, col);
	v->mv = xr(v->mv, (v->nmv + 6) * sizeof *v->mv);
	v->mv[v->nmv++] = row - v->row;
	v->mv[v->nmv++] = col;
	v->mv[v->nmv++] = h;
	v->mv[v->nmv++] = w;
	v->mv[v->nmv++] = n > 0;
	v->mv[v->nmv++] = k;
	lg(HIBR_LTRC, "cells: %s: rows %d-%d moved %d, sent as a move", v->nm,
	   row - v->row, row - v->row + h - 1, n);
	return 1;
}

/* Clear a view to none, before its app draws it. */
int cw_clear(const char *nm)
{
	cw_av *v = cw_afind(nm);

	if (!v) {
		lg(HIBR_LERR, "console cells clear: %s: no such view", nm);
		return 0;
	}
	cw_none(&cn_back, v->row, v->h);
	v->drawn = 1;
	cn_wrote++;
	cw_picclear(nm);
	return 1;
}

/* Milliseconds on the monotonic clock. */
long long cw_ms(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return (long long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

/* A view's pictures not drawn yet in this drawing of it. */
void cw_picclear(const char *nm)
{
	size_t i;

	for (i = 0; i < cw_pics.n; i++)
		if (!strcmp(((cw_pic *)cw_pics.p[i])->view, nm))
			((cw_pic *)cw_pics.p[i])->live = 0;
}

/* Let one of this app's pictures go. */
void cw_picfree(size_t i)
{
	cw_pic *p = cw_pics.p[i];

	if (p->mfd >= 0)
		close(p->mfd);
	free(p->px);
	free(p->view);
	free(p);
	cw_pics.p[i] = cw_pics.p[--cw_pics.n];
}

/* The server's connection has gone -- `hold upgrade`, or the session's end:
   nothing it kept is there any more, so each picture goes to the next one
   again, and pictures wait until it says they may. */
void cw_hflost(void)
{
	size_t i;

	if (cw_hfd < 0)
		return;
	cn_fdunhook(cw_hfd);
	close(cw_hfd);
	cw_hfd = -1;
	cw_pcw = cw_pch = 0;
	for (i = 0; i < cw_pics.n; i++)
		((cw_pic *)cw_pics.p[i])->held = 0;
	lg(HIBR_LDBG, "cells: the session's server let go of this app's "
		      "pictures' connection");
}

/* What the session's server said on this app's connection: "PIC CW CH",
   and what the displays' Blits said of its frames, which are its own
   numbers and only logged. */
int cw_hfread(void *ctx, int fd)
{
	str o;
	int r, a, b;

	(void)ctx;
	s_init(&o);
	while (cw_hf && fd == cw_hfd && (r = cw_hf->answer(fd, &o)) != 0) {
		if (r < 0) {
			cw_hflost();
			break;
		}
		s_ch(&o, 0);
		if (sscanf(o.p, "PIC %d %d", &a, &b) == 2) {
			cw_pcw = a > 1 && b > 1 ? a : 0;
			cw_pch = a > 1 && b > 1 ? b : 0;
			lg(HIBR_LDBG, "cells: pictures %s (%d by %d a cell)",
			   cw_pcw ? "may go" : "may not go", a, b);
		} else if (!strncmp(o.p, "FRAME ", 6)) {
			/* What the displays said of a stream's frame, by the
			   slot that is its id here: the stream's producer is
			   told in its own numbers. */
			cn_dans(o.p);
		} else {
			lg(HIBR_LDBG, "cells: the displays said: %s", o.p);
		}
		o.n = 0;
	}
	s_free(&o);
	return 0;
}

/* Send one picture's newest frame on this app's connection. 1 when it went. */
int cw_picsend(cw_pic *p)
{
	/* A frame header is BF_HDR bytes, as the wire fixes it. */
	unsigned char h[BF_HDR];

	if (cw_hfd < 0 || p->mfd < 0)
		return 0;
	bf_hdr(h, p->slot, p->seq, p->pw, p->ph);
	if (!cw_hf->appframe(cw_hfd, h, p->mfd)) {
		cw_hflost();
		return 0;
	}
	p->held = 1;
	return 1;
}

/* Whether this app may send pictures now: it is in a held session, its own
   connection to the server is up (dialled again at most once a second when
   it is not), and the server says every display can take them. Outside
   hold an app's pictures stay cells, said once. */
int cw_picon(void)
{
	const char *hp = getenv("HIBR_HOLD");
	struct pollfd q;
	long long now;
	size_t i;

	if (!cn_hl || !cw_sh)
		return 0;
	if (!hp || !*hp) {
		if (!cw_hfsaid++)
			lg(HIBR_LDBG, "cells: not in a held session; this app's "
				      "pictures are drawn as cells");
		return 0;
	}
	if (!cw_hf)
		cw_hf = cn_hold(cw_sh);
	if (!cw_hf)
		return 0;
	if (cw_hfd < 0) {
		now = cw_ms();
		if (cw_hftry && now - cw_hftry < 1000)
			return 0;
		cw_hftry = now;
		cw_hfd = cw_hf->appopen(cw_sh);
		if (cw_hfd < 0)
			return 0;
		cn_fdhook(cw_hfd, cw_hfread, cw_sh);
		q.fd = cw_hfd;
		q.events = POLLIN;
		if (poll(&q, 1, 500) > 0)
			cw_hfread(0, cw_hfd);
		if (cw_hfd < 0)
			return 0;
		for (i = 0; i < cw_pics.n && cw_pcw; i++)
			if (!((cw_pic *)cw_pics.p[i])->held)
				cw_picsend(cw_pics.p[i]);
	} else {
		cw_hfread(0, cw_hfd);
	}
	return cw_pcw > 1 && cw_pch > 1;
}

/* What a cell measures for this app's pictures: 0 by 0 while they cannot
   go, so a module asking draws cells. */
void cw_cellpx(int *w, int *h)
{
	*w = 0;
	*h = 0;
	if (cw_picon()) {
		*w = cw_pcw;
		*h = cw_pch;
	}
}

/* What a cell of the desktop's display measures for a picture over the
   cells, 0 by 0 where it cannot blend one: read from what the desktop
   shares of its display (CN_CWGFX), since a picture over the cells is
   placed by the desktop's own console and never by hold, so what hold says
   of the frames it may carry is not the question. */
void cw_overpx(int *w, int *h)
{
	const char *g = cw_sh ? hibr_get(cw_sh, CN_CWGFX) : 0;
	int a = 0, b = 0;

	*w = 0;
	*h = 0;
	if (!g || strncmp(g, "kitty ", 6) || sscanf(g + 6, "%d %d", &a, &b) != 2 ||
	    a < 2 || b < 2)
		return;
	*w = a;
	*h = b;
}

/* A picture with its own transparency this app lays over one of its
   views' cells -- a tray icon over the menu bar -- which the desktop's own
   console places over those cells as it would in-process (dpover): its RGBA
   bytes go to the desktop on the cells channel at the next flush, said again
   only when they or their place change, and never to the session's server.
   0, and the caller draws cells, where the desktop's display cannot blend
   one, past CN_CWALPHA bytes (said once) or past CN_CWAPICS in one view. */
int cw_alpha(const char *pane, int row, int col, int h, int w,
	     const unsigned char *rgba, int iw, int ih)
{
	cw_av *v;
	cw_pic *p = 0;
	cn_pane *pp;
	int prow, pcol, ph, pw, r, c, cw = 0, chh = 0, held = 0;
	size_t i, n;
	unsigned sum;

	if (!pane || !(v = cw_apane(pane)) || iw < 1 || ih < 1 ||
	    iw > CN_CWALPHA || ih > CN_CWALPHA)
		return 0;
	n = (size_t)iw * ih * 4;
	if (n > CN_CWALPHA) {
		if (!cw_alphasaid++)
			lg(HIBR_LDBG, "cells: a picture over the cells of %d by %d "
				      "pixels is past what one may be (%d bytes); "
				      "drawn as cells", iw, ih, CN_CWALPHA);
		return 0;
	}
	cw_overpx(&cw, &chh);
	if (!cw)
		return 0;
	if (!cn_prect(pane, &prow, &pcol, &ph, &pw) || row < 0 || col < 0 ||
	    row + h > ph || col + w > pw || h < 1 || w < 1)
		return 0;
	r = prow + row - v->row;
	c = pcol + col;
	if (r < 0 || c < 0)
		return 0;
	sum = cn_hash(rgba, n, 2166136261u);
	for (i = 0; i < cw_pics.n; i++) {
		cw_pic *x = cw_pics.p[i];

		if (!x->px || strcmp(x->view, v->nm))
			continue;
		if (x->r == r && x->c == c && x->h == h && x->w == w) {
			p = x;
			break;
		}
		if (x->live)
			held++;
	}
	if (!p) {
		if (held >= CN_CWAPICS) {
			lg(HIBR_LDBG, "cells: %s holds %d pictures over its cells,"
				      " as many as a view may; drawn as cells",
			   v->nm, CN_CWAPICS);
			return 0;
		}
		p = xm(sizeof *p);
		memset(p, 0, sizeof *p);
		p->view = xs(v->nm);
		p->r = r;
		p->c = c;
		p->h = h;
		p->w = w;
		p->slot = ++cw_slotn;
		p->mfd = -1;
		v_add(&cw_pics, p);
	}
	if (!p->px || p->sum != sum || p->pw != iw || p->ph != ih) {
		free(p->px);
		p->px = xm(n);
		memcpy(p->px, rgba, n);
		p->pw = iw;
		p->ph = ih;
		p->sum = sum;
		p->said = 0;
	}
	p->live = 1;
	if ((pp = cn_pfind(pane)))
		pp->drawn = 1;
	return 1;
}

/* A picture this app draws into one of its views: its frame goes to the
   session's server under a slot of the app's own, and the desktop is told
   where it is at the next flush. The same picture in the same place costs
   nothing; another in that place is the slot's next frame, of the same
   size (a film is one slot) or of another (a window resized), its
   placement moved to the new rectangle: a new slot there was a new image
   id on every step of a resize, and the old one deleted in that step left
   the window empty until the new id's first frame landed (Gitea #664). 0
   where it cannot go, and the caller draws cells. */
int cw_image(const char *pane, int row, int col, int h, int w,
	     const unsigned char *rgb, int iw, int ih, unsigned flags)
{
	cw_av *v;
	cw_pic *p = 0;
	cn_pane *pp;
	int prow, pcol, ph, pw, r, c, mfd;
	unsigned sum;
	size_t i;

	/* The kind picks the road, and no picture goes by both: one with its
	   own transparency to the desktop on the cells channel, every other
	   to the session's server under a slot. */
	if (flags & CN_IMG_ALPHA)
		return (flags & DP_IMG_UNDER) ? 0 :
			cw_alpha(pane, row, col, h, w, rgb, iw, ih);
	if (!pane || (flags & DP_IMG_UNDER) ||
	    !(v = cw_apane(pane)) || !cw_picon())
		return 0;
	if (!cn_prect(pane, &prow, &pcol, &ph, &pw) || row < 0 || col < 0 ||
	    row + h > ph || col + w > pw || h < 1 || w < 1 || iw < 1 || ih < 1)
		return 0;
	r = prow + row - v->row;
	c = pcol + col;
	if (r < 0 || c < 0)
		return 0;
	sum = cn_hash(rgb, (size_t)iw * ih * 3, 2166136261u);
	for (i = 0; i < cw_pics.n; i++) {
		cw_pic *x = cw_pics.p[i];

		if (!x->sid && !x->px && !strcmp(x->view, v->nm) && x->r == r &&
		    x->c == c) {
			p = x;
			break;
		}
	}
	if (p && p->sum == sum && p->pw == iw && p->ph == ih && p->h == h &&
	    p->w == w) {
		p->live = 1;
		if ((pp = cn_pfind(pane)))
			pp->drawn = 1;
		return 1;
	}
	if (p && (p->h != h || p->w != w)) {
		p->h = h;
		p->w = w;
		p->said = 0;
	}
	if (p) {
		p->pw = iw;
		p->ph = ih;
	}
	mfd = bf_memfd(rgb, (size_t)iw * ih * 3);
	if (mfd < 0)
		return 0;
	if (!p) {
		p = xm(sizeof *p);
		memset(p, 0, sizeof *p);
		p->view = xs(v->nm);
		p->r = r;
		p->c = c;
		p->h = h;
		p->w = w;
		p->slot = ++cw_slotn;
		p->pw = iw;
		p->ph = ih;
		p->mfd = -1;
		v_add(&cw_pics, p);
	}
	if (p->mfd >= 0)
		close(p->mfd);
	p->mfd = mfd;
	p->seq++;
	p->sum = sum;
	p->live = 1;
	if (!cw_picsend(p)) {
		lg(HIBR_LDBG, "cells: a picture did not reach the session's "
			      "server; sent again when it is back");
	}
	if ((pp = cn_pfind(pane)))
		pp->drawn = 1;
	return 1;
}

/* The picture a stream another program sends is placed as in this app's
   own console (Gitea #486's frames, in an app's process): a slot of the
   app's own, kept for the stream's life and moved in place, its frames
   going to the session's server on this app's connection; the slot is
   the id the stream's frames carry here, so what comes back finds its
   stream. A subsurface or a cut is not carried yet, said once. 0 where it
   cannot go. */
int cw_imgdma(const char *pane, int row, int col, int h, int w, unsigned sid,
	      unsigned *cid, int sub)
{
	cw_av *v;
	cw_pic *p = 0;
	cn_pane *pp;
	int prow, pcol, ph, pw, r, c;
	size_t i;

	if (!pane || !sid || !(v = cw_apane(pane)) || !cw_picon())
		return 0;
	if (sub) {
		if (!cw_subsaid++)
			lg(HIBR_LDBG, "cells: a stream's subsurface or cut is not "
				      "carried from an app's own process yet");
		return 0;
	}
	if (!cn_prect(pane, &prow, &pcol, &ph, &pw) || row < 0 || col < 0 ||
	    row + h > ph || col + w > pw || h < 1 || w < 1)
		return 0;
	r = prow + row - v->row;
	c = pcol + col;
	if (r < 0 || c < 0)
		return 0;
	for (i = 0; i < cw_pics.n; i++)
		if (((cw_pic *)cw_pics.p[i])->sid == sid)
			p = cw_pics.p[i];
	if (!p) {
		p = xm(sizeof *p);
		memset(p, 0, sizeof *p);
		p->view = xs(v->nm);
		p->slot = ++cw_slotn;
		p->sid = sid;
		p->mfd = -1;
		v_add(&cw_pics, p);
	}
	if (strcmp(p->view, v->nm)) {
		free(p->view);
		p->view = xs(v->nm);
		p->said = 0;
	}
	if (p->r != r || p->c != c || p->h != h || p->w != w)
		p->said = 0;
	p->r = r;
	p->c = c;
	p->h = h;
	p->w = w;
	p->live = 1;
	if ((pp = cn_pfind(pane)))
		pp->drawn = 1;
	*cid = p->slot;
	return 1;
}

/* The slot a stream's picture has here, or 0. */
unsigned cw_dmaslot(unsigned sid)
{
	size_t i;

	for (i = 0; i < cw_pics.n; i++)
		if (((cw_pic *)cw_pics.p[i])->sid == sid)
			return ((cw_pic *)cw_pics.p[i])->slot;
	return 0;
}

/* A stream has ended: its picture goes at the next flush. */
void cw_dmadrop(unsigned sid)
{
	size_t i;

	for (i = 0; i < cw_pics.n; i++)
		if (((cw_pic *)cw_pics.p[i])->sid == sid)
			((cw_pic *)cw_pics.p[i])->gone = 1;
}

/* A stream's frame, its header already under its slot, on this app's own
   connection: a memfd as appframe, a dmabuf as frame3. 1 when it went. */
int cw_dsend(const unsigned char *h, size_t hn, const int *fds, int n)
{
	int ok;

	if (!cw_picon() || cw_hfd < 0)
		return 0;
	ok = hn == BF_HDR ? cw_hf->appframe(cw_hfd, h, fds[0]) :
			    cw_hf->frame3(cw_hfd, h, fds, n);
	if (!ok)
		cw_hflost();
	return ok;
}

/* A view's picture lines for its frame: each not drawn this time gone,
   first, so the desktop never holds more at once than the app does; then
   where each drawn picture is, said when new or moved or the view starts
   again, with its bytes for one over the cells. How many lines. */
long cw_picdiff(cw_av *v, int whole, str *o)
{
	size_t i = 0;
	long n = 0;
	cw_pic *p;

	while (i < cw_pics.n) {
		p = cw_pics.p[i];
		if (strcmp(p->view, v->nm) || !((v->drawn && !p->live) || p->gone)) {
			i++;
			continue;
		}
		if (p->said) {
			s_cat(o, "x ");
			s_num(o, (long)p->slot);
			s_ch(o, '\n');
			n++;
		}
		cw_picfree(i);
	}
	for (i = 0; i < cw_pics.n; i++) {
		p = cw_pics.p[i];
		if (strcmp(p->view, v->nm) || (p->said && !whole))
			continue;
		if (p->px) {
			s_fmt(o, "a %u %d %d %d %d %d %d %ld ", p->slot, p->r,
			      p->c, p->h, p->w, p->pw, p->ph,
			      (long)p->pw * p->ph * 4);
			s_add(o, (const char *)p->px, (size_t)p->pw * p->ph * 4);
			s_ch(o, '\n');
		} else {
			s_fmt(o, "p %u %d %d %d %d\n", p->slot, p->r, p->c,
			      p->h, p->w);
		}
		p->said = 1;
		n++;
	}
	return n;
}

/* Which link IDs and translucencies the views still hold, so one no cell
   carries can name another: inuse[id] for links, ts[id] for the rest. */
void cw_inuse(unsigned char *lk, unsigned char *ts)
{
	size_t i, n = (size_t)cn_back.rows * cn_back.cols;
	cn_cell *k;

	for (i = 0; i < n; i++) {
		k = &cn_back.c[i];
		if (k->cp == CN_NONE)
			continue;
		if (lk && k->link && k->link < cw_lidn && cw_lid[k->link])
			lk[cw_lid[k->link]] = 1;
		if (ts)
			ts[(k->attr & CN_TSMASK) >> CN_TSSHIFT] = 1;
	}
}

/* The ID a record names one of this app's links by, giving it one when it
   has none: 0 when it cannot have one, a URI too long or every ID held by
   a cell that is still drawn. */
unsigned cw_lkid(unsigned li)
{
	unsigned char *use;
	unsigned id;
	size_t ln;

	if (!li || (int)li > cn_lkn)
		return 0;
	if (li >= cw_lidn) {
		size_t n = li + 16;

		cw_lid = xr(cw_lid, n * sizeof *cw_lid);
		memset(cw_lid + cw_lidn, 0, (n - cw_lidn) * sizeof *cw_lid);
		cw_lidn = n;
	}
	if (cw_lid[li])
		return cw_lid[li];
	ln = strlen(cn_lk[li - 1]);
	if (ln > CN_CWURI)
		return 0;
	for (id = 1; id <= CN_CWLINKS; id++)
		if (!cw_lown[id])
			break;
	if (id > CN_CWLINKS || cw_lbytes + ln > CN_CWLKB) {
		use = xm(CN_CWLINKS + 1);
		memset(use, 0, CN_CWLINKS + 1);
		cw_inuse(use, 0);
		for (id = 1; id <= CN_CWLINKS; id++)
			if (cw_lown[id] && !use[id]) {
				cw_lbytes -= strlen(cn_lk[cw_lown[id] - 1]);
				cw_lid[cw_lown[id]] = 0;
				cw_lown[id] = 0;
			}
		free(use);
		for (id = 1; id <= CN_CWLINKS; id++)
			if (!cw_lown[id])
				break;
		if (id > CN_CWLINKS || cw_lbytes + ln > CN_CWLKB) {
			if (!cw_said++)
				lg(HIBR_LWRN, "cells: more links at once than the "
					      "record carries; the rest are drawn "
					      "as text");
			return 0;
		}
	}
	cw_lown[id] = li;
	cw_lid[li] = id;
	cw_lbytes += ln;
	cw_ldirty[id] = 1;
	return id;
}

/* The translucency writes carry now, after the app's own console
   translucent: its ID in the attribute's bits, given one when it has none,
   out of the CN_CWTS the record lets a connection name at once. */
void cw_tsnow(int pct, unsigned fb, unsigned mat)
{
	unsigned char use[CN_CWTS + 1];
	int i;

	if (!pct) {
		fb = DP_DEFAULT;
		mat = DP_DEFAULT;
	}
	for (i = 1; i <= CN_CWTS; i++)
		if (cw_ats[i].on && cw_ats[i].pct == pct && cw_ats[i].fb == fb &&
		    cw_ats[i].mat == mat) {
			cn_hlts = (unsigned)i << CN_TSSHIFT;
			return;
		}
	for (i = 1; i <= CN_CWTS; i++)
		if (!cw_ats[i].on)
			break;
	if (i > CN_CWTS) {
		memset(use, 0, sizeof use);
		cw_inuse(0, use);
		for (i = 1; i <= CN_CWTS; i++)
			if (!use[i])
				break;
	}
	if (i > CN_CWTS) {
		if (!cw_tssaid++)
			lg(HIBR_LWRN, "cells: more than %d translucencies at once;"
				      " the rest are drawn as the window's",
			   CN_CWTS);
		cn_hlts = 0;
		return;
	}
	cw_ats[i].on = 1;
	cw_ats[i].pct = pct;
	cw_ats[i].fb = fb;
	cw_ats[i].mat = mat;
	cw_ats[i].dirty = 1;
	cn_hlts = (unsigned)i << CN_TSSHIFT;
}

/* A run's text: each cell's glyph and as many of its combining characters
   as CN_CWCELL holds. */
void cw_glyph(str *o, const cn_cell *k)
{
	size_t at = o->n, n, l;
	unsigned cp;

	/* Plain ASCII, the most of any frame, is its own byte. */
	if (k->cp < 0x80 && !k->ext) {
		s_ch(o, k->cp ? (char)k->cp : ' ');
		return;
	}
	u8put(o, k->cp ? k->cp : ' ');
	if (!k->ext)
		return;
	n = strlen(k->ext);
	for (l = 0; l < n;) {
		int d = u8dec(k->ext + l, n - l, &cp);

		if (o->n - at + (size_t)d > CN_CWCELL)
			break;
		s_add(o, k->ext + l, (size_t)d);
		l += (size_t)d;
	}
}

/* Whether two cells of an app's own console are the same to the desktop:
   what draws, and what the desktop resolves for it. */
int cw_same(const cn_cell *a, const cn_cell *b)
{
	if (a->cp == CN_NONE || b->cp == CN_NONE)
		return a->cp == b->cp;
	return a->attr == b->attr && cn_same(a, b);
}

/* The records for one view: what differs between what the app drew and
   what was last sent, as runs of one pen along a row and nones, the sent
   copy made the same as it goes. The count of lines. */
long cw_diff(cw_av *v, str *o)
{
	int r, c, c0, n;
	long lines = 0;
	cn_cell *b, *f;
	str t;

	if (!v->sent) {
		cw_none(&cn_front, v->row, v->h);
		s_cat(o, "s ");
		s_num(o, v->h);
		s_ch(o, ' ');
		s_num(o, v->w);
		s_ch(o, '\n');
		v->sent = 1;
		lines++;
	}
	s_init(&t);
	for (r = 0; r < v->h; r++) {
		b = &cn_back.c[(size_t)(v->row + r) * cn_back.cols];
		f = &cn_front.c[(size_t)(v->row + r) * cn_front.cols];
		c = 0;
		while (c < v->w) {
			if (b[c].cont || (b[c].cp == f[c].cp &&
			    (CN_SAMEQ(&b[c], &f[c]) || cw_same(&b[c], &f[c])))) {
				if (b[c].cont)
					cw_cellcopy(&f[c], &b[c]);
				c++;
				continue;
			}
			c0 = c;
			if (b[c].cp == CN_NONE) {
				while (c < v->w && b[c].cp == CN_NONE &&
				       f[c].cp != CN_NONE) {
					cw_cellcopy(&f[c], &b[c]);
					c++;
				}
				s_cat(o, "n ");
				s_num(o, r);
				s_ch(o, ' ');
				s_num(o, c0);
				s_ch(o, ' ');
				s_num(o, c - c0);
				s_ch(o, '\n');
				lines++;
				continue;
			}
			t.n = 0;
			n = 0;
			while (c < v->w && b[c].cp != CN_NONE && !b[c].cont &&
			       (b[c].cp != f[c].cp || (!CN_SAMEQ(&b[c], &f[c]) &&
			       !cw_same(&b[c], &f[c]))) && b[c].fg == b[c0].fg &&
			       b[c].bg == b[c0].bg && b[c].attr == b[c0].attr &&
			       b[c].ul == b[c0].ul && b[c].link == b[c0].link &&
			       b[c].face == b[c0].face &&
			       c + b[c].w <= v->w && t.n < CN_CWLINE - 128) {
				cw_glyph(&t, &b[c]);
				cw_cellcopy(&f[c], &b[c]);
				if (b[c].w == 2) {
					cw_cellcopy(&f[c + 1], &b[c + 1]);
					c++;
				}
				c++;
				n++;
			}
			if (!n) {
				cw_cellcopy(&f[c], &b[c]);
				c++;
				continue;
			}
			s_cat(o, "r ");
			s_num(o, r);
			s_ch(o, ' ');
			s_num(o, c0);
			s_ch(o, ' ');
			cw_hex(o, b[c0].fg);
			s_ch(o, ' ');
			cw_hex(o, b[c0].bg);
			s_ch(o, ' ');
			cw_hex(o, (b[c0].attr & ~(CN_SHADOWED | CN_FADED)) |
				      (unsigned)b[c0].face << CN_CWFACE);
			s_ch(o, ' ');
			cw_hex(o, b[c0].ul);
			s_ch(o, ' ');
			s_num(o, cw_lkid(b[c0].link));
			s_ch(o, ' ');
			s_num(o, (long)t.n);
			s_ch(o, ' ');
			s_add(o, t.p, t.n);
			s_ch(o, '\n');
			lines++;
		}
	}
	s_free(&t);
	return lines;
}

/* Send what changed in every view drawn since the last flush: the links
   and translucencies first named, then a frame a view. Bytes sent, -1 when
   the desktop's end has gone. */
long cw_flush(void)
{
	str o, fr;
	size_t i, j;
	cw_av *v;
	long n = 0, moved;
	int id, whole;

	if (cw_afd < 0)
		return 0;
	s_init(&o);
	s_init(&fr);
	for (i = 0; i < cw_avs.n; i++) {
		cn_pane *p;

		v = cw_avs.p[i];
		p = cn_pfind(v->pn);
		if (!v->drawn && v->sent && !(p && p->drawn))
			continue;
		fr.n = 0;
		moved = 0;
		s_cat(&fr, "w ");
		s_cat(&fr, v->nm);
		s_ch(&fr, ' ');
		s_num(&fr, v->gen);
		s_ch(&fr, '\n');
		whole = !v->sent;
		if (v->sent)
			for (j = 0; j + 6 <= v->nmv; j += 6) {
				s_cat(&fr, "m");
				for (id = 0; id < 6; id++) {
					s_ch(&fr, ' ');
					s_num(&fr, v->mv[j + id]);
				}
				s_ch(&fr, '\n');
				moved++;
			}
		v->nmv = 0;
		if (cw_diff(v, &fr) + cw_picdiff(v, whole, &fr) + moved) {
			s_add(&o, fr.p, fr.n);
			s_cat(&o, "e\n");
		}
		v->drawn = 0;
		if (p)
			p->drawn = 0;
	}
	if (o.n) {
		str pre;

		s_init(&pre);
		for (id = 1; id <= CN_CWLINKS; id++) {
			if (!cw_ldirty[id] || !cw_lown[id])
				continue;
			cw_ldirty[id] = 0;
			s_cat(&pre, "l ");
			s_num(&pre, id);
			s_ch(&pre, ' ');
			s_num(&pre, (long)strlen(cn_lk[cw_lown[id] - 1]));
			s_ch(&pre, ' ');
			s_cat(&pre, cn_lk[cw_lown[id] - 1]);
			s_ch(&pre, '\n');
		}
		for (id = 1; id <= CN_CWTS; id++) {
			if (!cw_ats[id].dirty)
				continue;
			cw_ats[id].dirty = 0;
			s_cat(&pre, "t ");
			s_num(&pre, id);
			s_ch(&pre, ' ');
			s_num(&pre, cw_ats[id].pct);
			s_ch(&pre, ' ');
			cw_hex(&pre, cw_ats[id].fb);
			s_ch(&pre, ' ');
			cw_hex(&pre, cw_ats[id].mat);
			s_ch(&pre, '\n');
		}
		if (pre.n) {
			s_add(&pre, o.p, o.n);
			s_free(&o);
			o = pre;
		} else
			s_free(&pre);
		if (hibr_wrall(cw_afd, o.p, o.n) < 0) {
			int e = errno;

			if ((e == EPIPE || e == ECONNRESET) && cw_deskgoing()) {
				if (!cw_gonesaid)
					lg(HIBR_LINF, "cells: the desktop has closed down (%s); its last frame from here is not sent",
					   cw_peer ? cw_peer : "its process has ended");
				cw_gonesaid = 1;
			} else
				lg(HIBR_LERR, "cells: the desktop's end has gone: %s",
				   strerror(e));
			n = -1;
		} else
			n = (long)o.n;
	}
	cn_translucent(0, DP_DEFAULT);
	cn_hlts = 0;
	cn_iconpen(0);
	s_free(&o);
	s_free(&fr);
	return n;
}

/* Note where the desktop fd is connected to listens: its socket's path,
   and the file there now. Nothing for a peer with no path. */
void cw_peerat(int fd)
{
	struct sockaddr_un a;
	socklen_t n = sizeof a;
	struct stat st;
	size_t k;

	free(cw_peer);
	cw_peer = 0;
	cw_peerpid = 0;
	cw_gonesaid = 0;
#ifdef SO_PEERCRED
	{
		struct ucred u;
		socklen_t l = sizeof u;

		if (getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &u, &l) == 0)
			cw_peerpid = (long)u.pid;
	}
#endif
	memset(&a, 0, sizeof a);
	if (getpeername(fd, (struct sockaddr *)&a, &n) < 0 || a.sun_family != AF_UNIX ||
	    n <= offsetof(struct sockaddr_un, sun_path) || !a.sun_path[0])
		return;
	k = n - offsetof(struct sockaddr_un, sun_path);
	if (k >= sizeof a.sun_path && a.sun_path[sizeof a.sun_path - 1])
		return;
	if (stat(a.sun_path, &st) < 0)
		return;
	cw_peer = xs(a.sun_path);
	cw_peerdev = st.st_dev;
	cw_peerino = st.st_ino;
}

/* Whether the desktop this console's records go to has closed down: the
   socket it listened at when the channel opened is gone, or is another's.
   A desktop that cut this app off while it runs still listens there. */
int cw_deskgone(void)
{
	struct stat st;

	if (cw_peerpid > 0 && cw_pidgone(cw_peerpid))
		return 1;
	if (!cw_peer)
		return 0;
	if (stat(cw_peer, &st) < 0)
		return errno == ENOENT;
	return st.st_dev != cw_peerdev || st.st_ino != cw_peerino;
}

/* Whether the desktop has closed down, giving one that is ending a moment
   to finish: a killed process's sockets close before it is a zombie, so the
   end of the channel can be seen while the process still reads as running,
   which under load was an error logged for a desktop that was only dying.
   Bounded at CW_GONEMS, and only asked once the channel has failed. */
int cw_deskgoing(void)
{
	int i;

	for (i = 0; i <= CW_GONEMS / 10; i++) {
		if (cw_deskgone())
			return 1;
		if (!cw_peerpid)
			return 0;
		usleep(10000);
	}
	return 0;
}

/* Whether process pid has ended: gone, or a zombie its parent has not
   reaped yet -- a desktop killed leaves its socket file behind, so the file
   alone cannot say it has closed down (Gitea #655). */
int cw_pidgone(long pid)
{
	str p = {0}, t = {0};
	FILE *f;
	char *r;
	int c, gone = 0;

	if (kill((pid_t)pid, 0) < 0 && errno == ESRCH)
		return 1;
	s_fmt(&p, "/proc/%ld/stat", pid);
	f = fopen(p.p, "r");
	s_free(&p);
	if (!f)
		return 0;
	while ((c = fgetc(f)) != EOF && c != '\n') {
		char ch = (char)c;

		s_add(&t, &ch, 1);
	}
	fclose(f);
	/* The name is in brackets and may hold brackets: the state follows the
	   LAST ')' (CLAUDE.md's rule for /proc/PID/stat). */
	if (t.p && (r = strrchr(t.p, ')')) && r[1] == ' ')
		gone = r[2] == 'Z';
	s_free(&t);
	return gone;
}

/* Make this console an app's own, its records to fd. Opened again, it is a
   channel to another desktop -- one restarted, which kept this app's
   process (ADR 0050), however its descriptor is numbered -- that has been
   told nothing yet: every link and translucency is named to it again, every
   picture said again, and every view sent whole. */
int cw_open(int fd)
{
	size_t i;

	if (cw_afd >= 0) {
		for (i = 1; i <= CN_CWLINKS; i++)
			if (cw_lown[i])
				cw_ldirty[i] = 1;
		for (i = 1; i <= CN_CWTS; i++)
			if (cw_ats[i].on)
				cw_ats[i].dirty = 1;
		for (i = 0; i < cw_pics.n; i++)
			((cw_pic *)cw_pics.p[i])->said = 0;
		for (i = 0; i < cw_avs.n; i++) {
			((cw_av *)cw_avs.p[i])->sent = 0;
			((cw_av *)cw_avs.p[i])->drawn = 1;
		}
		cw_regrant = 1;
	}
	cw_afd = fd;
	cw_peerat(fd);
	cn_hl = 1;
	if (!cn_back.c)
		cw_layout();
	lg(HIBR_LDBG, "cells: an app's own console, records to %d", fd);
	return 1;
}

/* Define or resize a view of this app's own console, drawn through the
   pane named pn (its own name when null): a Control Panel pane's code
   writes into the panel's window, w$ID, where its view is p$ID. Each time
   the desktop binds a view it is sent whole at its next frame: a binding
   may hold nothing this process sent -- a restarted desktop binds a kept
   process's views anew, and the frame sent whole as it joined went before
   them, skipped -- and a window its app calls clean is drawn the same
   again, which differs from nothing already sent. */
int cw_aview(const char *nm, long gen, int h, int w, const char *pn)
{
	cw_av *v = cw_afind(nm), *o;
	size_t i;

	if (h < 1 || w < 1 || h > 4096 || w > 4096) {
		lg(HIBR_LERR, "console cells view: %s: %d by %d is no size", nm,
		   h, w);
		return 0;
	}
	if (!pn)
		pn = nm;
	for (i = 0; i < cw_avs.n; i++) {
		o = cw_avs.p[i];
		if (o != v && !strcmp(o->pn, pn)) {
			lg(HIBR_LERR, "console cells view: %s: pane %s is %s's",
			   nm, pn, o->nm);
			return 0;
		}
	}
	if (!v) {
		v = xm(sizeof *v);
		memset(v, 0, sizeof *v);
		v->nm = xs(nm);
		v->pn = xs(pn);
		v->row = -1;
		v_add(&cw_avs, v);
	} else if (strcmp(v->pn, pn)) {
		cn_pdrop(v->pn);
		free(v->pn);
		v->pn = xs(pn);
	}
	v->sent = 0;
	v->gen = gen;
	v->h = h;
	v->w = w;
	cw_layout();
	return 1;
}

/* Forget a view of this app's own console. */
int cw_aforget(const char *nm)
{
	size_t i, j;
	cw_av *v;

	for (i = 0; i < cw_avs.n; i++) {
		v = cw_avs.p[i];
		if (strcmp(v->nm, nm))
			continue;
		cn_pdrop(v->pn);
		free(v->pn);
		j = cw_pics.n;
		while (j--)
			if (!strcmp(((cw_pic *)cw_pics.p[j])->view, nm))
				cw_picfree(j);
		free(v->mv);
		free(v->nm);
		cw_runbind(v);
		free(v);
		cw_avs.p[i] = cw_avs.p[--cw_avs.n];
		if (cw_ri > i)
			cw_ri--;
		cw_layout();
		return 1;
	}
	return 0;
}

/* The desktop's connection on fd, made when asked for. */
cw_conn *cw_conn4(int fd, int make)
{
	size_t i;
	cw_conn *k;

	for (i = 0; i < cw_ks.n; i++)
		if (((cw_conn *)cw_ks.p[i])->fd == fd)
			return cw_ks.p[i];
	if (!make)
		return 0;
	k = xm(sizeof *k);
	memset(k, 0, sizeof *k);
	k->fd = fd;
#ifdef SO_PEERCRED
	{
		struct ucred u;
		socklen_t l = sizeof u;

		if (getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &u, &l) == 0)
			k->pid = (long)u.pid;
	}
#endif
	v_add(&cw_ks, k);
	return k;
}

/* Say one line about the apps' pictures to the session's server, on the
   desktop's own connection to it. 1 when it went. */
int cw_hold(const char *line)
{
	const hf_api *hf;
	int fd;

	if (!cw_sh || cn_imgfd != 1 || !(hf = cn_hold(cw_sh)))
		return 0;
	fd = cn_d3conn(cw_sh);
	return fd >= 0 && hf->appctl(fd, line);
}

/* Let one of a view's pictures go for good: its image deleted (it is never
   given to anything again), and its grant ended. */
void cw_vpdrop(cw_view *v, size_t i)
{
	cw_vp *p = &v->vp[i];
	str o;

	if (p->px) {
		free(p->px);
		v->vp[i] = v->vp[--v->nvp];
		return;
	}
	cn_imgdmadrop(p->sid);
	if (p->gid && v->k && v->k->pid) {
		s_init(&o);
		s_fmt(&o, "ungrant %ld %u", v->k->pid, p->slot);
		cw_hold(o.p);
		s_free(&o);
	}
	v->vp[i] = v->vp[--v->nvp];
}

/* How many pictures over its cells a view holds. */
int cw_vpalphas(cw_view *v)
{
	size_t i;
	int n = 0;

	for (i = 0; i < v->nvp; i++)
		if (v->vp[i].px)
			n++;
	return n;
}

/* Every grant said again at the next showing: the server that knew them has
   gone, which `hold upgrade` does. */
void cw_regrantall(void)
{
	cw_regrant = 1;
}

/* A view the desktop gave, by name. */
cw_view *cw_vfind(const char *nm)
{
	size_t i;

	for (i = 0; i < cw_vs.n; i++)
		if (!strcmp(((cw_view *)cw_vs.p[i])->nm, nm))
			return cw_vs.p[i];
	return 0;
}

/* Let a view go. */
void cw_vfree(cw_view *v)
{
	size_t i;

	for (i = 0; i < cw_vs.n; i++)
		if (cw_vs.p[i] == (void *)v) {
			cw_vs.p[i] = cw_vs.p[--cw_vs.n];
			break;
		}
	while (v->nvp)
		cw_vpdrop(v, v->nvp - 1);
	free(v->vp);
	free(v->mv);
	cn_gfree(&v->g);
	free(v->lo);
	free(v->hi);
	free(v->pane);
	free(v->nm);
	free(v);
}

/* Bind a view to connection fd: drawn into pane (null for the screen) at
   r, c, h by w of it, at generation gen. 0 when another connection holds
   the name or any of those cells. */
int cw_own(int fd, const char *nm, long gen, const char *pane, int r, int c,
	   int h, int w)
{
	cw_view *v = cw_vfind(nm), *o;
	cw_conn *k;
	size_t i;

	if (h < 1 || w < 1 || r < 0 || c < 0 || h > 4096 || w > 4096) {
		lg(HIBR_LERR, "console cells own: %s: no such place", nm);
		return 0;
	}
	if (v && v->k->fd != fd) {
		lg(HIBR_LERR, "console cells own: %s is another connection's",
		   nm);
		return 0;
	}
	for (i = 0; i < cw_vs.n; i++) {
		o = cw_vs.p[i];
		if (o == v || o->k->fd == fd ||
		    !(pane ? o->pane && !strcmp(o->pane, pane) : !o->pane))
			continue;
		if (r < o->r + o->h && o->r < r + h && c < o->c + o->w &&
		    o->c < c + w) {
			lg(HIBR_LERR, "console cells own: %s would cover %s",
			   nm, o->nm);
			return 0;
		}
	}
	k = cw_conn4(fd, 1);
	if (!v) {
		v = xm(sizeof *v);
		memset(v, 0, sizeof *v);
		v->nm = xs(nm);
		v_add(&cw_vs, v);
	}
	v->k = k;
	v->gen = gen;
	free(v->pane);
	v->pane = pane ? xs(pane) : 0;
	v->r = r;
	v->c = c;
	v->h = h;
	v->w = w;
	return 1;
}

/* Let a view go, or every view of fd and the connection with them. */
int cw_drop(int fd, const char *nm)
{
	cw_conn *k = cw_conn4(fd, 0);
	cw_view *v;
	size_t i;

	if (nm) {
		v = cw_vfind(nm);
		if (!v || v->k != k)
			return 0;
		cw_vfree(v);
		return 1;
	}
	if (!k)
		return 0;
	if (k->echo)
		cn_watchin(fd, 0, 1);
	for (i = cw_vs.n; i-- > 0;)
		if (((cw_view *)cw_vs.p[i])->k == k)
			cw_vfree(cw_vs.p[i]);
	if (k->pid && k->pics) {
		str o;

		s_init(&o);
		s_fmt(&o, "revoke %ld", k->pid);
		cw_hold(o.p);
		s_free(&o);
	}
	s_free(&k->in);
	for (i = 0; i < cw_ks.n; i++)
		if (cw_ks.p[i] == (void *)k) {
			cw_ks.p[i] = cw_ks.p[--cw_ks.n];
			break;
		}
	free(k);
	return 1;
}

/* A whole number in decimal, or in hex, at p and before e, ended by a space
   or a newline, which *end is left at. 0 when there is none. */
int cw_num(const char *p, const char *e, int hex, unsigned long *out,
	   const char **end)
{
	unsigned long v = 0;
	const char *q = p;
	int d;

	while (q < e && *q != ' ' && *q != '\n') {
		if (*q >= '0' && *q <= '9')
			d = *q - '0';
		else if (hex && *q >= 'a' && *q <= 'f')
			d = *q - 'a' + 10;
		else
			return 0;
		if (v > 0xFFFFFFFFul)
			return 0;
		v = v * (hex ? 16 : 10) + (unsigned long)d;
		q++;
	}
	if (q == p || q >= e)
		return 0;
	*out = v;
	*end = q;
	return 1;
}

/* Read n numbers from a line's fields, the hex ones marked in hx. 1 when
   each was there, -1 when the line is not whole yet, 0 when it is broken. */
int cw_fields(const char **p, const char *e, int n, const char *hx,
	      unsigned long *out)
{
	int i;
	const char *q = *p, *x;

	for (i = 0; i < n; i++) {
		if (q >= e)
			return -1;
		if (*q != ' ')
			return 0;
		q++;
		x = q;
		while (x < e && *x != ' ' && *x != '\n')
			x++;
		if (x >= e)
			return -1;
		if (!cw_num(q, e, hx[i] == 'x', &out[i], &q))
			return 0;
	}
	*p = q;
	return 1;
}

/* The connection is broken: say why once. */
void cw_broke(cw_conn *k, const char *why)
{
	if (!k->broken)
		lg(HIBR_LERR, "cells: connection %d dropped: %s", k->fd, why);
	k->broken = 1;
}

/* Split a kept cell that is half of a wide glyph, as cn_split does. */
void cw_ksplit(cn_grid *g, int r, int c)
{
	cn_cell *k = &g->c[(size_t)r * g->cols + c];

	if (k->cont && c > 0) {
		cn_cellset(k - 1, ' ', 0, 0);
		(k - 1)->w = 1;
	}
	if (k->w == 2 && c + 1 < g->cols) {
		cn_cellset(k + 1, ' ', 0, 0);
		(k + 1)->w = 1;
		(k + 1)->cont = 0;
	}
}

/* A row's cells from c0 to c1, inclusive, changed. */
void cw_dmg(cw_view *v, int r, int c0, int c1)
{
	if (v->lo[r] < 0 || c0 < v->lo[r])
		v->lo[r] = c0;
	if (c1 > v->hi[r])
		v->hi[r] = c1;
	v->chg = 1;
}

/* One frame's runs and nones into its view's kept grid. */
void cw_apply(cw_conn *k, cw_view *v, cw_op *ops, size_t n, const char *base)
{
	size_t i, at, ln;
	int c, w, l, whole = 0;
	unsigned cp;
	cn_cell *x, *last;
	cw_op *o;

	for (i = 0; i < n; i++) {
		o = &ops[i];
		if (o->kind == 's') {
			size_t j;

			whole = 1;
			for (j = 0; j < v->nvp; j++)
				v->vp[j].seen = 0;
		}
		if (o->kind == 'p' || o->kind == 'x' || o->kind == 'a') {
			size_t j;

			for (j = 0; j < v->nvp && v->vp[j].slot != o->slot; j++)
				;
			if (o->kind == 'x') {
				if (j < v->nvp)
					cw_vpdrop(v, j);
				v->unc = 1;
				v->chg = 1;
				continue;
			}
			/* A slot is one kind for its life: one said again as the
			   other is a new picture. */
			if (j < v->nvp && !v->vp[j].px != (o->kind == 'p'))
				cw_vpdrop(v, j), j = v->nvp;
			if (j == v->nvp && o->kind == 'a' && cw_vpalphas(v) >= CN_CWAPICS) {
				lg(HIBR_LDBG, "cells: %s said a picture over its cells "
					      "past the %d a view may hold: skipped",
				   v->nm, CN_CWAPICS);
				continue;
			}
			if (j == v->nvp) {
				v->vp = xr(v->vp, (v->nvp + 1) * sizeof *v->vp);
				memset(&v->vp[j], 0, sizeof v->vp[j]);
				v->vp[j].slot = o->slot;
				if (o->kind == 'p') {
					v->vp[j].sid = 0x80000000u | (++cw_sidn & 0x7FFFFFFFu);
					k->pics = 1;
				}
				v->nvp++;
			}
			if (o->kind == 'a') {
				size_t pn = (size_t)o->iw * o->ih * 4;

				free(v->vp[j].px);
				v->vp[j].px = xm(pn);
				memcpy(v->vp[j].px, base + o->off, pn);
				v->vp[j].iw = o->iw;
				v->vp[j].ih = o->ih;
			}
			v->vp[j].r = o->row;
			v->vp[j].c = o->col;
			v->vp[j].h = o->n;
			v->vp[j].w = o->pw;
			v->vp[j].seen = 1;
			v->chg = 1;
			continue;
		}
		if (o->kind == 's') {
			int j;

			cn_gfree(&v->g);
			v->g.rows = v->h;
			v->g.cols = v->w;
			v->g.c = xm((size_t)v->h * v->w * sizeof *v->g.c);
			memset(v->g.c, 0, (size_t)v->h * v->w * sizeof *v->g.c);
			cw_none(&v->g, 0, v->h);
			free(v->lo);
			free(v->hi);
			v->lo = xm((size_t)v->h * sizeof *v->lo);
			v->hi = xm((size_t)v->h * sizeof *v->hi);
			for (j = 0; j < v->h; j++) {
				v->lo[j] = -1;
				v->hi[j] = -1;
			}
			v->unc = 1;
			v->chg = 1;
			continue;
		}
		if (o->kind == 'm') {
			int r;

			if (!v->g.c || o->row + o->n > v->g.rows ||
			    o->col + o->pw > v->g.cols)
				continue;
			if (o->iw)
				cn_gridcopy(&v->g, o->row + o->ih, o->col,
					    o->n - o->ih, o->pw, o->row, o->col);
			else
				cn_gridcopy(&v->g, o->row, o->col, o->n - o->ih,
					    o->pw, o->row + o->ih, o->col);
			for (r = o->row; r < o->row + o->n; r++)
				cw_dmg(v, r, o->col, o->col + o->pw - 1);
			/* A view not shown for a while -- a minimised terminal
			   whose program goes on scrolling -- keeps no more than
			   CN_CWMOVES of them: past that they are let go, and the
			   rows they would have moved are drawn as any are. */
			if (v->nmv >= 6 * CN_CWMOVES) {
				v->nmv = 0;
				continue;
			}
			v->mv = xr(v->mv, (v->nmv + 6) * sizeof *v->mv);
			v->mv[v->nmv++] = o->row;
			v->mv[v->nmv++] = o->col;
			v->mv[v->nmv++] = o->n;
			v->mv[v->nmv++] = o->pw;
			v->mv[v->nmv++] = o->iw;
			v->mv[v->nmv++] = o->ih;
			continue;
		}
		if (o->kind == 'n') {
			for (c = o->col; c < o->col + o->n && c < v->g.cols; c++) {
				x = &v->g.c[(size_t)o->row * v->g.cols + c];
				free(x->ext);
				memset(x, 0, sizeof *x);
				x->cp = CN_NONE;
				x->w = 1;
			}
			if (c > o->col)
				cw_dmg(v, o->row, o->col, c - 1);
			v->unc = 1;
			k->cells += o->n;
			continue;
		}
		c = o->col;
		last = 0;
		ln = (size_t)o->n;
		for (at = 0; at < ln;) {
			unsigned char b0 = (unsigned char)base[o->off + at];

			/* Printable ASCII is itself, one column: no decoding. */
			if (b0 >= 0x20 && b0 < 0x7f) {
				cp = b0;
				l = 1;
				w = 1;
			} else {
				l = u8dec(base + o->off + at, ln - at, &cp);
				w = u8w(cp);
			}
			if (w == 0) {
				if (last)
					cn_cellext(last, base + o->off + at,
						   (size_t)l);
				at += (size_t)l;
				continue;
			}
			at += (size_t)l;
			if (c + w > v->g.cols) {
				last = 0;
				c += w;
				continue;
			}
			x = &v->g.c[(size_t)o->row * v->g.cols + c];
			/* Only a wide cell or half of one is split: asked here,
			   not by a call per cell. */
			if (x->cont || x->w == 2)
				cw_ksplit(&v->g, o->row, c);
			if (w == 2 && (x[1].cont || x[1].w == 2))
				cw_ksplit(&v->g, o->row, c + 1);
			if (x->ext) {
				free(x->ext);
				x->ext = 0;
			}
			x->cp = cp;
			x->w = (unsigned char)w;
			x->cont = 0;
			x->fg = o->fg;
			x->bg = o->bg;
			x->attr = o->at;
			x->ul = o->ul;
			x->link = o->lk;
			x->face = (unsigned char)o->face;
			if (w == 2) {
				cn_cellset(x + 1, 0, 0, 0);
				x[1] = *x;
				x[1].ext = 0;
				x[1].cp = 0;
				x[1].w = 0;
				x[1].cont = 1;
			}
			last = x;
			k->cells++;
			c += w;
		}
		if (c > o->col)
			cw_dmg(v, o->row, o->col,
			       (c > v->g.cols ? v->g.cols : c) - 1);
	}
	/* A frame that starts the view again says every picture it has: one
	   it does not say was let go in a frame the desktop never applied --
	   another generation's, skipped -- and goes now, as an x would have
	   taken it. */
	if (whole) {
		i = v->nvp;
		while (i--)
			if (!v->vp[i].seen) {
				cw_vpdrop(v, i);
				v->unc = 1;
				v->chg = 1;
			}
	}
}


/* A line that is not whole yet, which stops the reading: one already past
   CN_CWLINE never will be. */
void cw_short(cw_conn *k, const char *ln, const char *e)
{
	if ((size_t)(e - ln) > CN_CWLINE)
		cw_broke(k, "a line too long");
}

/* Read what a connection has sent, without waiting, and apply each whole
   frame of a view it holds to that view's kept grid: CN_CWPASS bytes at
   most a pass, the rest left in the socket for the next. A frame of a view
   it does not hold now, of another generation, of another size, or past
   its bound is skipped to its end, line by line as it comes, never held;
   one still arriving is read again from its w next pass. -1 once broken. */
int cw_take(cw_conn *k)
{
	char *b;
	ssize_t got;
	size_t total = 0, pos = 0, done = 0, fb = 0, on = 0, ocap = 0, na = 0;
	const char *p, *e, *ln, *q, *nl;
	unsigned long f[8];
	cw_op *ops = 0, *o;
	cw_view *cur = 0;
	int infr = k->skip, skip = k->skip;
	char kind;

	b = xm(HIBR_IOCH);
	while (total < CN_CWPASS) {
		got = recv(k->fd, b, HIBR_IOCH, MSG_DONTWAIT);
		if (got > 0) {
			s_add(&k->in, b, (size_t)got);
			total += (size_t)got;
			continue;
		}
		if (got == 0)
			k->gone = 1;
		else if (errno == EINTR)
			continue;
		break;
	}
	free(b);
	k->bytes += (long)total;
	p = k->in.p;
	e = p ? p + k->in.n : 0;
	while (p && p + pos < e && !k->broken) {
		ln = p + pos;
		kind = *ln;
		q = ln + 1;
		if (kind == 'r' || kind == 'l' || kind == 'a') {
			int rc = cw_fields(&q, e, kind == 'l' ? 2 : 8,
					   kind == 'r' ? "ddxxxxdd" :
					   kind == 'a' ? "dddddddd" : "dd", f);
			unsigned long len;

			if (rc < 0) {
				cw_short(k, ln, e);
				break;
			}
			if (!rc || *q != ' ') {
				cw_broke(k, "a field that is not a number");
				break;
			}
			len = f[kind == 'l' ? 1 : 7];
			if (kind == 'a' && (!f[0] || !f[3] || !f[4] || !f[5] ||
					    !f[6] || len > CN_CWALPHA ||
					    f[5] > CN_CWALPHA ||
					    f[6] > CN_CWALPHA ||
					    len != f[5] * f[6] * 4)) {
				cw_broke(k, "a picture over the cells not as the "
					    "record has it");
				break;
			}
			if (len > CN_CWLINE) {
				cw_broke(k, "a line too long");
				break;
			}
			q++;
			if ((size_t)(e - q) < len + 1)
				break;
			nl = q + len;
			if (*nl != '\n') {
				cw_broke(k, "text not as long as it said");
				break;
			}
		} else {
			nl = memchr(ln, '\n', (size_t)(e - ln));
			if (!nl) {
				cw_short(k, ln, e);
				break;
			}
		}
		pos = (size_t)(nl + 1 - p);
		if (kind == 'l' || kind == 't') {
			if (infr) {
				cw_broke(k, "a link or translucency inside a "
					    "frame");
				break;
			}
			if (kind == 'l') {
				unsigned keep = cn_plink;
				char *u;

				if (f[0] < 1 || f[0] > CN_CWLINKS) {
					cw_broke(k, "a link ID out of range");
					break;
				}
				k->lkbytes -= k->lkb[f[0]];
				k->lkb[f[0]] = f[1];
				k->lkbytes += f[1];
				if (k->lkbytes > CN_CWLKB) {
					cw_broke(k, "more links at once than "
						    "it may have");
					break;
				}
				u = xm(f[1] + 1);
				memcpy(u, q, f[1]);
				u[f[1]] = 0;
				cn_link(u);
				k->lk[f[0]] = cn_plink;
				cn_plink = keep;
				free(u);
			} else {
				if (cw_fields(&q, nl + 1, 4, "ddxx", f) != 1 ||
				    q != nl || f[0] < 1 || f[0] > CN_CWTS) {
					cw_broke(k, "a translucency it cannot "
						    "have");
					break;
				}
				k->ts[f[0]].on = 1;
				k->ts[f[0]].pct = f[1] > 100 ? 100 : (int)f[1];
				k->ts[f[0]].fb = (unsigned)f[2];
				k->ts[f[0]].mat = (unsigned)f[3];
			}
			done = pos;
			continue;
		}
		if (kind == 'w') {
			const char *sp = memchr(ln, ' ', (size_t)(nl - ln));
			const char *g = sp ? memchr(sp + 1, ' ',
						    (size_t)(nl - sp - 1)) : 0;
			str nm;

			if (infr || sp != ln + 1 || !g ||
			    !cw_num(g + 1, nl + 1, 0, f, &q) || q != nl) {
				cw_broke(k, "a frame not as the record has it");
				break;
			}
			s_init(&nm);
			s_add(&nm, sp + 1, (size_t)(g - sp - 1));
			cur = cw_vfind(nm.p ? nm.p : "");
			infr = 1;
			fb = 0;
			na = 0;
			on = 0;
			skip = !cur || cur->k != k || cur->gen != (long)f[0];
			if (skip)
				lg(HIBR_LDBG, "cells: a frame for %s at %lu, "
					      "which connection %d does not hold"
					      " now: skipped", nm.p ? nm.p : "",
				   f[0], k->fd);
			s_free(&nm);
			if (skip)
				done = pos;
			continue;
		}
		if (kind == 'e') {
			if (!infr || nl != ln + 1) {
				cw_broke(k, "an end outside a frame");
				break;
			}
			if (!skip && !(on && ops[0].kind == 's') &&
			    (!cur->g.c || cur->g.rows != cur->h ||
			     cur->g.cols != cur->w)) {
				cur->again = 1;
				lg(HIBR_LDBG, "cells: %s changed a grid the "
					      "desktop does not hold at its "
					      "size: skipped", cur->nm);
			} else if (!skip) {
				cw_apply(k, cur, ops, on, p);
				k->frames++;
			}
			infr = 0;
			skip = 0;
			cur = 0;
			done = pos;
			if (k->echo) {
				k->echo = 0;
				cn_watchin(k->fd, 0, 1);
			}
			continue;
		}
		if (kind != 's' && kind != 'r' && kind != 'n' && kind != 'p' &&
		    kind != 'x' && kind != 'a' && kind != 'm') {
			cw_broke(k, "a line it does not know");
			break;
		}
		if (!infr) {
			cw_broke(k, "cells outside a frame");
			break;
		}
		if (kind == 's' && cw_fields(&q, nl + 1, 2, "dd", f) != 1) {
			cw_broke(k, "a field that is not a number");
			break;
		}
		if (kind == 'n' && cw_fields(&q, nl + 1, 3, "ddd", f) != 1) {
			cw_broke(k, "a field that is not a number");
			break;
		}
		if ((kind == 'p' && (cw_fields(&q, nl + 1, 5, "ddddd", f) != 1 ||
				     q != nl || !f[0] || !f[3] || !f[4])) ||
		    (kind == 'x' && (cw_fields(&q, nl + 1, 1, "d", f) != 1 ||
				     q != nl || !f[0]))) {
			lg(HIBR_LERR, "cells: connection %d: a picture not as "
				      "the record has it, skipped: %.*s", k->fd,
			   (int)(nl - ln > 60 ? 60 : nl - ln), ln);
			done = pos;
			continue;
		}
		if (kind == 'm' && (cw_fields(&q, nl + 1, 6, "dddddd", f) != 1 ||
				    q != nl || !f[3] || f[4] > 1 || !f[5] ||
				    f[5] >= f[2])) {
			cw_broke(k, "a move not as the record has it");
			break;
		}
		if (kind == 'r' && f[6] && (f[6] > CN_CWLINKS || !k->lk[f[6]])) {
			cw_broke(k, "a link it never named");
			break;
		}
		if (kind == 'r' && (f[4] & CN_TSMASK) &&
		    !k->ts[(f[4] & CN_TSMASK) >> CN_TSSHIFT].on) {
			cw_broke(k, "a translucency it never named");
			break;
		}
		if (skip) {
			done = pos;
			continue;
		}
		/* A picture over the cells is bounded by its own caps -- its
		   size, and as many in a frame as a view may hold -- never by
		   what the view's cells may take. */
		if (kind != 'a')
			fb += pos - (size_t)(ln - p);
		else
			na++;
		if (kind == 's' && (on || f[0] != (unsigned long)cur->h ||
				    f[1] != (unsigned long)cur->w)) {
			lg(HIBR_LDBG, "cells: %s said %lu by %lu where it is %d "
				      "by %d: skipped", cur->nm, f[0], f[1],
			   cur->h, cur->w);
			skip = 1;
		} else if (na > CN_CWAPICS) {
			lg(HIBR_LDBG, "cells: %s said more pictures over its cells "
				      "in a frame than a view may hold: skipped",
			   cur->nm);
			skip = 1;
		} else if (fb > (size_t)CN_CWRUN * cur->h * cur->w) {
			lg(HIBR_LDBG, "cells: %s sent a frame larger than it "
				      "can be: skipped", cur->nm);
			skip = 1;
		}
		if (skip) {
			cur->again = 1;
			done = pos;
			continue;
		}
		if (kind == 'm' && (f[0] + f[2] > (unsigned long)cur->h ||
				    f[1] + f[3] > (unsigned long)cur->w)) {
			lg(HIBR_LDBG, "cells: %s moved a band past its edge:"
				      " skipped", cur->nm);
			continue;
		}
		if ((kind == 'p' || kind == 'a') &&
		    (f[1] + f[3] > (unsigned long)cur->h ||
		     f[2] + f[4] > (unsigned long)cur->w)) {
			lg(HIBR_LDBG, "cells: %s placed a picture past its edge:"
				      " skipped", cur->nm);
			continue;
		}
		if (kind != 's' && kind != 'p' && kind != 'x' && kind != 'a' &&
		    (f[0] >= (unsigned long)cur->h ||
		     f[1] >= (unsigned long)cur->w))
			continue;
		if (on == ocap) {
			ocap = ocap ? ocap * 2 : 64;
			ops = xr(ops, ocap * sizeof *ops);
		}
		o = &ops[on++];
		memset(o, 0, sizeof *o);
		o->kind = kind;
		if (kind == 's')
			continue;
		if (kind == 'p' || kind == 'x' || kind == 'a') {
			o->slot = (unsigned)f[0];
			if (kind != 'x') {
				o->row = (int)f[1];
				o->col = (int)f[2];
				o->n = (int)f[3];
				o->pw = (int)f[4];
			}
			if (kind == 'a') {
				o->iw = (int)f[5];
				o->ih = (int)f[6];
				o->off = (size_t)(q - p);
			}
			continue;
		}
		o->row = (int)f[0];
		o->col = (int)f[1];
		if (kind == 'm') {
			o->n = (int)f[2];
			o->pw = (int)f[3];
			o->iw = (int)f[4];
			o->ih = (int)f[5];
			continue;
		}
		if (kind == 'n') {
			o->n = f[2] > (unsigned long)cur->w ? cur->w : (int)f[2];
			continue;
		}
		o->fg = (unsigned)f[2];
		o->bg = (unsigned)f[3];
		o->at = (unsigned)f[4] & ~(CN_SHADOWED | CN_FADED) & ~(255u << CN_CWFACE);
		o->face = (unsigned)(f[4] >> CN_CWFACE) & 255u;
		o->ul = (unsigned)f[5];
		o->lk = f[6] ? k->lk[f[6]] : 0;
		o->n = (int)f[7];
		o->off = (size_t)(q - p);
	}
	free(ops);
	k->skip = infr && skip;
	if (done && p) {
		memmove(k->in.p, k->in.p + done, k->in.n - done);
		k->in.n -= done;
		k->in.p[k->in.n] = 0;
	}
	return k->broken ? -1 : 0;
}

/* Take what connection fd has sent and say what it came to: frames, cells
   and bytes since the last asking, then the views it changed, those it
   uncovered and those the desktop wants whole again, a line each. 0, 1
   once its far end has gone -- a frame it left unfinished is let go, since
   nothing will finish it -- 2 once it is broken. */
int cw_takev(sh *s, int fd)
{
	cw_conn *k;
	str o, ch, un, ag;
	size_t i;
	cw_view *v;
	int rc;

	if (fd < 0) {
		lg(HIBR_LERR, "console cells take: %d is no descriptor", fd);
		return HIBR_FAIL;
	}
	/* A channel no view was owned on yet -- a bar item's process, whose
	   pop-up has not opened -- is read all the same: its end is an end. */
	k = cw_conn4(fd, 1);
	rc = cw_take(k);
	s_init(&o);
	s_init(&ch);
	s_init(&un);
	s_init(&ag);
	s_num(&o, k->frames);
	s_ch(&o, ' ');
	s_num(&o, k->cells);
	s_ch(&o, ' ');
	s_num(&o, k->bytes);
	for (i = 0; i < cw_vs.n; i++) {
		v = cw_vs.p[i];
		if (v->k != k)
			continue;
		if (v->chg) {
			s_ch(&ch, ' ');
			s_cat(&ch, v->nm);
		}
		if (v->unc) {
			s_ch(&un, ' ');
			s_cat(&un, v->nm);
		}
		if (v->again) {
			s_ch(&ag, ' ');
			s_cat(&ag, v->nm);
		}
		v->chg = v->unc = v->again = 0;
	}
	s_cat(&o, "\nchanged");
	if (ch.n)
		s_add(&o, ch.p, ch.n);
	s_cat(&o, "\nuncovered");
	if (un.n)
		s_add(&o, un.p, un.n);
	s_cat(&o, "\nagain");
	if (ag.n)
		s_add(&o, ag.p, ag.n);
	hibr_ret(s, o.p);
	if (!s->bind)
		printf("%s\n", o.p);
	k->frames = k->cells = k->bytes = 0;
	s_free(&o);
	s_free(&ch);
	s_free(&un);
	s_free(&ag);
	if (rc < 0)
		return 2;
	if (!k->gone)
		return HIBR_OK;
	if (k->in.n)
		lg(HIBR_LDBG, "cells: connection %d ended inside a frame, which "
			      "is let go", fd);
	k->in.n = 0;
	return 1;
}

/* A key, a click or anything else the person did has been told to the app
   that draws a view: its cells channel is input until the frame that
   answers it has come, so the echo ends a wait the output cap is holding
   and is drawn the moment it arrives, as in-process it was drawn in the
   frame the key began. */
int cw_input(const char *nm)
{
	cw_view *v = cw_vfind(nm);

	if (!v) {
		lg(HIBR_LERR, "console cells input: %s: no such view", nm);
		return HIBR_FAIL;
	}
	v->k->echo = 1;
	cn_watchin(v->k->fd, 1, 1);
	return HIBR_OK;
}

/* Draw a view's kept cells into the screen at its place: those that
   changed since it was last drawn, or all of them, which is the repaint a
   move, an uncovering or a workspace asks for. Each goes through the write
   every app's own drawing goes through (cn_putg), so what is beneath, the
   translucency in force and the panes above decide its background exactly
   as they did in-process; and the pen, the translucency and what is being
   written through are put back after. */
int cw_show(const char *nm, int all)
{
	cw_view *v = cw_vfind(nm);
	cn_pane *p = 0;
	int r, c, c0, c1, br, bc, ph, pw, row, g, was, tsid = 0, tsnow;
	unsigned sfg = cn_fg, sbg = cn_bg, sat = cn_penat, sul = cn_ul,
		 sfc = cn_pface;
	unsigned slk = cn_plink, skf = cn_kfb, tfb, tmat;
	int tpct;
	const cn_pane *wp = cn_wpane;
	cn_cell *k;

	if (!v) {
		lg(HIBR_LERR, "console cells show: %s: no such view", nm);
		return HIBR_FAIL;
	}
	if (!v->g.c)
		return HIBR_OK;
	if (cn_fitq() != HIBR_OK)
		return HIBR_FAIL;
	if (v->pane) {
		p = cn_pfind(v->pane);
		if (!p) {
			v->nmv = 0;
			return HIBR_OK;
		}
		br = p->row;
		bc = p->col;
		ph = p->h;
		pw = p->w;
	} else {
		br = 0;
		bc = 0;
		ph = cn_back.rows;
		pw = cn_back.cols;
	}
	cn_wrote++;
	if (p)
		p->drawn = 1;
	/* The bands its app moved, moved on the terminal by one copy where it
	   copies (cn_vscroll): the front grid with them, so the rows drawn
	   next send only what is new. Clipped to the pane, as its cells are. */
	for (r = 0; r + 6 <= (int)v->nmv; r += 6)
		if (v->r + v->mv[r] + v->mv[r + 2] <= ph &&
		    v->c + v->mv[r + 1] + v->mv[r + 3] <= pw)
			cn_vscroll(br + v->r + v->mv[r], bc + v->c + v->mv[r + 1],
				   v->mv[r + 2], v->mv[r + 3],
				   v->mv[r + 4] ? v->mv[r + 5] : -v->mv[r + 5]);
	v->nmv = 0;
	was = cn_behind(0);
	cn_wpane = p;
	tpct = cn_translucent(-1, DP_DEFAULT);
	cn_transget(&tfb, &tmat);
	for (r = 0; r < v->g.rows && r < v->h; r++) {
		c0 = all ? 0 : v->lo[r];
		c1 = all ? v->g.cols - 1 : v->hi[r];
		if (c1 >= v->w)
			c1 = v->w - 1;
		v->lo[r] = v->hi[r] = -1;
		if (c0 < 0 || v->r + r >= ph)
			continue;
		row = br + v->r + r;
		g = cn_gband(row);
		if (c0 > 0 && v->g.c[(size_t)r * v->g.cols + c0].cont)
			c0--;
		for (c = c0; c <= c1 && v->c + c < pw; c++) {
			k = &v->g.c[(size_t)r * v->g.cols + c];
			if (k->cp == CN_NONE || k->cont)
				continue;
			if (v->c + c + k->w > pw)
				break;
			tsnow = (int)((k->attr & CN_TSMASK) >> CN_TSSHIFT);
			if (tsnow != tsid) {
				if (tsnow) {
					cn_translucent(v->k->ts[tsnow].pct,
						       v->k->ts[tsnow].fb);
					cn_transmatch(v->k->ts[tsnow].mat);
				} else {
					cn_translucent(tpct, tfb);
					cn_transmatch(tmat);
				}
				tsid = tsnow;
			}
			cn_fg = k->fg;
			cn_bg = k->attr & CN_KEPT ? CN_KEEPBG : k->bg;
			cn_kfb = k->bg;
			cn_penat = k->attr & ~(CN_KEPT | CN_TSMASK);
			cn_ul = k->ul;
			cn_plink = k->link;
			cn_pface = k->face;
			cn_putg(row, bc + v->c + c, k->cp, k->ext,
				k->ext ? strlen(k->ext) : 0, k->w, g);
		}
	}
	if (tsid) {
		cn_translucent(tpct, tfb);
		cn_transmatch(tmat);
	}
	cw_vpshow(v, p);
	cn_fg = sfg;
	cn_bg = sbg;
	cn_penat = sat;
	cn_ul = sul;
	cn_pface = sfc;
	cn_plink = slk;
	cn_kfb = skf;
	cn_wpane = wp;
	cn_behind(was);
	return HIBR_OK;
}

/* A pane moved whole, which a window manager does by copying its cells
   (cn_pset): a view drawn through it is not drawn again, so its app's
   pictures, which are streams the console's own move leaves alone
   (cn_imgmove), are placed again at the pane's new place here -- moved by
   their placement alone. Left to the next draw, they were dropped at the
   flush as no longer where their pane is, and the window showed the
   desktop through it until something drew it again. */
void cw_pmoved(const char *pane, cn_pane *p)
{
	size_t i;
	cw_view *v;

	for (i = 0; i < cw_vs.n; i++) {
		v = cw_vs.p[i];
		if (v->nvp && v->pane && !strcmp(v->pane, pane))
			cw_vpshow(v, p);
	}
}

/* Place a view's pictures where its app said, each as a stream of the
   desktop's own whose frames the app sends hold itself: one image id for
   its life, taken fresh by the desktop, moved in place, parked off screen
   (placements deleted, the image kept) and deleted for good only when the
   app or its window is done with it. Hold is told which id each of the
   app's slots is written as, once, and again after its server has gone. A
   picture that cannot be placed -- no pixels by descriptor here now -- is
   left out, said once. */
void cw_vpshow(cw_view *v, cn_pane *p)
{
	int prow, pcol, ph, pw;
	unsigned cid;
	size_t i;
	cw_vp *x;
	str o;

	if (!v->nvp || !cw_sh)
		return;
	if (!p) {
		for (i = 0; i < v->nvp; i++)
			if (!v->vp[i].said++)
				lg(HIBR_LDBG, "cells: %s is on the screen "
					      "itself, with no pane to place "
					      "picture %u through; left out",
				   v->nm, v->vp[i].slot);
		return;
	}
	if (!cn_prect(v->pane, &prow, &pcol, &ph, &pw))
		return;
	if (cw_regrant) {
		size_t j, m;

		cw_regrant = 0;
		for (j = 0; j < cw_vs.n; j++)
			for (m = 0; m < ((cw_view *)cw_vs.p[j])->nvp; m++)
				((cw_view *)cw_vs.p[j])->vp[m].gid = 0;
	}
	for (i = 0; i < v->nvp; i++) {
		x = &v->vp[i];
		cid = 0;
		/* One over the cells is this console's own, as an in-process
		   app's dpover picture is: placed with the pane's drawing, the
		   same picture in the same place costing nothing, gone once
		   neither says it again. */
		if (x->px) {
			if (!cn_image(cw_sh, v->pane, p->row + v->r + x->r - prow,
				      p->col + v->c + x->c - pcol, x->h, x->w,
				      x->px, x->iw, x->ih, CN_IMG_ALPHA) &&
			    !x->said++)
				lg(HIBR_LDBG, "cells: %s's picture %u over its "
					      "cells cannot be blended here; "
					      "left out", v->nm, x->slot);
			continue;
		}
		/* A window shrunk under its picture keeps it, cut to the pane
		   until its app's frame at the new size comes: refused for
		   passing the pane's edge, it went at the flush and the window
		   was blank, for good when that frame was skipped (Gitea #664).
		   Scaled into the smaller rectangle for those frames, never
		   left out. */
		{
			int r0 = p->row + v->r + x->r - prow;
			int c0 = p->col + v->c + x->c - pcol;
			int hh = x->h, ww = x->w;

			if (r0 + hh > ph)
				hh = ph - r0;
			if (c0 + ww > pw)
				ww = pw - c0;
			if (hh < 1 || ww < 1 ||
			    !cn_imgdmas(cw_sh, v->pane, r0, c0, hh, ww, x->sid,
					&cid, 0)) {
				if (!x->said++)
					lg(HIBR_LDBG, "cells: %s's picture %u cannot be "
						      "placed here; left out", v->nm,
					   x->slot);
				continue;
			}
		}
		if (cid == x->gid || !v->k->pid)
			continue;
		/* Said once: a server that did not take it is said it again
		   only when a new one comes (cw_regrant), never every frame,
		   since a dial to a server that is not accepting waits. */
		s_init(&o);
		s_fmt(&o, "grant %ld %u %u", v->k->pid, x->slot, cid);
		if (!cw_hold(o.p))
			lg(HIBR_LDBG, "cells: %s's picture %u is %u, which hold "
				      "could not be told", v->nm, x->slot, cid);
		x->gid = cid;
		s_free(&o);
	}
}

/* The app runtime's frame (ADR 0050): which views a pass draws or idles,
   held as the desktop holds a frame its terminals' output asks for, and
   timed -- the per-view bookkeeping of a pass, kept here so the script
   calls only each view's own callbacks. */

/* Let go of what a view was bound as. */
void cw_runbind(cw_av *v)
{
	size_t i;

	for (i = 0; i < v->args.n; i++)
		free(v->args.p[i]);
	v_free(&v->args);
	free(v->kind);
	v->kind = 0;
}

/* Microseconds on the monotonic clock. */
long long cw_us(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return (long long)t.tv_sec * 1000000 + t.tv_nsec / 1000;
}

/* A pass: whether it idles (1) or draws (0), when it began, the hold and
   answer budgets and the pen a window's draw begins with, when a window
   drawn for output was last drawn, and what the pass found: something
   held (and for how long at most), a window drawn for output alone (and
   the hold after it), one answering input, one drawn for output at all,
   anything drawn; and the view it last handed out, for `cur`. When a
   window was last drawn for output is cw_rlast. */
static int cw_rmode, cw_rterm = 70, cw_rans = 300;
static unsigned cw_rink, cw_rface;
static long long cw_rnow, cw_rlast;
static int cw_rheld, cw_rhold, cw_rnext, cw_ranswer, cw_rdirty, cw_rdrew;
static cw_av *cw_rcur;

/* Hand a view to the script as RET: name, height, width, its callbacks
   (letters D d i a, or ? while unsaid), whether new, its kind and words. */
void cw_rhand(sh *s, cw_av *v)
{
	vec o;
	str f, hb, wb;
	size_t i;

	memset(&o, 0, sizeof o);
	s_init(&f);
	s_init(&hb);
	s_init(&wb);
	if (v->fns < 0)
		s_ch(&f, '?');
	else {
		if (v->fns & CW_FDRAW)
			s_ch(&f, 'D');
		if (v->fns & CW_FDIRTY)
			s_ch(&f, 'd');
		if (v->fns & CW_FIDLE)
			s_ch(&f, 'i');
		if (v->fns & CW_FAWAKE)
			s_ch(&f, 'a');
		if (v->fns & CW_FSIGNIN)
			s_ch(&f, 's');
		if (!f.n)
			s_ch(&f, '-');
	}
	s_num(&hb, v->h);
	s_num(&wb, v->w);
	v_add(&o, v->nm);
	v_add(&o, hb.p);
	v_add(&o, wb.p);
	v_add(&o, f.p);
	v_add(&o, v->fresh ? "1" : "0");
	v_add(&o, v->kind);
	for (i = 0; i < v->args.n; i++)
		v_add(&o, v->args.p[i]);
	hibr_retn(s, (char **)o.p, o.n);
	v_free(&o);
	s_free(&f);
	s_free(&hb);
	s_free(&wb);
	cw_rcur = v;
}

/* The next view of this pass, or status 1 when there is none: a window
   waiting for its _open or shut after its _close is passed over, and in an
   idle pass so is any window with no _idle; one with no _draw is its blank
   face, cleared once when new and never handed out. A view of another kind
   is handed to the script whole, in a drawing pass only. */
int cw_rnextv(sh *s)
{
	cw_av *v;

	while (cw_ri < cw_avs.n) {
		v = cw_avs.p[cw_ri++];
		if (!v->kind)
			continue;
		if (strcmp(v->kind, "win")) {
			if (cw_rmode)
				continue;
			cw_rhand(s, v);
			return HIBR_OK;
		}
		if (v->fns < 0) {
			cw_rhand(s, v);
			return HIBR_OK;
		}
		if (!cw_rmode && !(v->fns & CW_FDRAW)) {
			if (v->fresh) {
				v->fresh = 0;
				cw_clear(v->nm);
				cw_rdrew = 1;
			}
			continue;
		}
		if (v->wait || v->shut)
			continue;
		if (cw_rmode && !(v->fns & CW_FIDLE))
			continue;
		cw_rhand(s, v);
		return HIBR_OK;
	}
	return HIBR_FAIL;
}

/* A window of this pass its app says is due (`cells draw NAME [LIVEMS]`):
   one dirty only by what it watches and drawn less than the hold ago is
   held (status 1), unless it was given input within the answer budget --
   a terminal's echo. Otherwise it is cleared, the pen set, its origin set,
   and its drawing timed from now. LIVEMS, a window playing video, holds it
   to that instead where shorter. */
int cw_rdraw(const char *nm, const char *live)
{
	cw_av *v = cw_afind(nm);
	cn_pane *p;
	int hm = cw_rterm, lv;
	long long ia;

	if (!v || !v->kind) {
		lg(HIBR_LERR, "console cells draw: %s: no such view", nm);
		return 2;
	}
	if (!v->fresh) {
		lv = live && *live ? atoi(live) : 0;
		if (lv > 0 && lv < hm)
			hm = lv;
		ia = v->inat;
		if (cw_rnow - cw_rlast < (long long)hm * 1000 &&
		    cw_rnow - ia >= (long long)cw_rans * 1000) {
			cw_rheld = 1;
			if (!cw_rhold || hm < cw_rhold)
				cw_rhold = hm;
			return HIBR_FAIL;
		}
		cw_rdirty = 1;
		if (cw_rnow - ia < (long long)cw_rans * 1000)
			cw_ranswer = 1;
		if ((v->fns & CW_FDIRTY) && (!cw_rnext || hm < cw_rnext))
			cw_rnext = hm;
	} else
		cw_ranswer = 1;
	v->fresh = 0;
	cw_clear(nm);
	cn_pen(cw_rink, cw_rface, 0);
	cn_penul(DP_DEFAULT);
	cn_keepfb(DP_DEFAULT);
	if (v->args.n >= 5 && (atoi(v->args.p[3]) || atoi(v->args.p[4]))) {
		p = cn_pfind(v->pn);
		if (p) {
			p->orow = atoi(v->args.p[3]);
			p->ocol = atoi(v->args.p[4]);
		}
	}
	v->t0 = cw_us();
	return HIBR_OK;
}

/* A window's drawing done (`cells drawn NAME`): its origin put back and
   how long it took, in microseconds, answered. */
int cw_rdrawn(sh *s, const char *nm)
{
	cw_av *v = cw_afind(nm);
	cn_pane *p;
	str o;

	if (!v) {
		lg(HIBR_LERR, "console cells drawn: %s: no such view", nm);
		return 2;
	}
	if (v->args.n >= 5 && (atoi(v->args.p[3]) || atoi(v->args.p[4]))) {
		p = cn_pfind(v->pn);
		if (p) {
			p->orow = 0;
			p->ocol = 0;
		}
	}
	cw_rdrew = 1;
	s_init(&o);
	s_fmt(&o, "%lld", cw_us() - v->t0);
	hibr_ret(s, o.p);
	if (!s->bind)
		printf("%s\n", o.p);
	s_free(&o);
	return HIBR_OK;
}

/* The pass done (`cells done [DREW]`): what was drawn sent, DREW saying
   the script drew a view of another kind; and how the wait after it
   begins answered -- `quiet MS` for a frame held, the rest of its hold
   waited out quietly; `hold MS` after a frame drawn for output alone,
   which sleeps through its hold before it listens; or nothing. */
int cw_rdone(sh *s, const char *drew)
{
	str o;
	long long t;

	if (cw_rdrew || (drew && *drew))
		cn_flush();
	if (cw_rdirty)
		cw_rlast = cw_rnow;
	s_init(&o);
	if (cw_rheld)
		s_fmt(&o, "quiet %lld", (cw_rlast + (long long)cw_rhold * 1000 - cw_rnow) / 1000 + 1);
	else if (cw_rnext && !cw_ranswer) {
		t = (cw_rlast + (long long)cw_rnext * 1000 - cw_us()) / 1000 + 1;
		if (t >= 1)
			s_fmt(&o, "hold %lld", t);
	}
	hibr_ret(s, o.p ? o.p : "");
	if (!s->bind && o.n)
		printf("%s\n", o.p);
	s_free(&o);
	return HIBR_OK;
}

/* Set what a view is bound as. */
int cw_rbind(const char *nm, int ac, char **av)
{
	cw_av *v = cw_afind(nm);
	int i;

	if (!v) {
		lg(HIBR_LERR, "console cells bind: %s: no such view", nm);
		return 0;
	}
	cw_runbind(v);
	v->kind = xs(av[0]);
	for (i = 1; i < ac; i++)
		v_add(&v->args, xs(av[i]));
	v->fns = -1;
	v->fresh = 1;
	return 1;
}

/* Mark a view -- or every bound view (-a), or every window (-w) -- new,
   old, waiting for its _open, opened, shut, or given input; several marks
   at once. A view not bound is no fault: status 1. */
int cw_rmark(const char *nm, int ac, char **av)
{
	cw_av *v;
	size_t i;
	int j, any = 0, all = !strcmp(nm, "-a"), win = !strcmp(nm, "-w");

	for (i = 0; i < cw_avs.n; i++) {
		v = cw_avs.p[i];
		if (!v->kind)
			continue;
		if (all || win) {
			if (win && strcmp(v->kind, "win"))
				continue;
		} else if (strcmp(v->nm, nm))
			continue;
		any = 1;
		for (j = 0; j < ac; j++) {
			if (!strcmp(av[j], "new"))
				v->fresh = 1;
			else if (!strcmp(av[j], "old"))
				v->fresh = 0;
			else if (!strcmp(av[j], "wait"))
				v->wait = 1;
			else if (!strcmp(av[j], "open"))
				v->wait = 0;
			else if (!strcmp(av[j], "shut"))
				v->shut = 1;
			else if (!strcmp(av[j], "input"))
				v->inat = cw_us();
			else {
				lg(HIBR_LERR, "console cells mark: %s: not a mark", av[j]);
				return 2;
			}
		}
		if (!all && !win)
			break;
	}
	return any ? HIBR_OK : HIBR_FAIL;
}

/* Say which of a view's window callbacks its app has: letters D (draw),
   d (dirty), i (idle), a (awake) and s (signin), or - for none. */
int cw_rfns(const char *nm, const char *f)
{
	cw_av *v = cw_afind(nm);

	if (!v)
		return HIBR_FAIL;
	v->fns = 0;
	for (; *f; f++)
		v->fns |= *f == 'D' ? CW_FDRAW : *f == 'd' ? CW_FDIRTY :
			  *f == 'i' ? CW_FIDLE : *f == 'a' ? CW_FAWAKE :
			  *f == 's' ? CW_FSIGNIN : 0;
	return HIBR_OK;
}

/* Whether a view is bound, new, waiting for its _open, or shut. */
int cw_ris(const char *nm, const char *what)
{
	cw_av *v = cw_afind(nm);

	if (!v || !v->kind)
		return HIBR_FAIL;
	if (!strcmp(what, "bound"))
		return HIBR_OK;
	if (!strcmp(what, "new"))
		return v->fresh ? HIBR_OK : HIBR_FAIL;
	if (!strcmp(what, "wait"))
		return v->wait ? HIBR_OK : HIBR_FAIL;
	if (!strcmp(what, "shut"))
		return v->shut ? HIBR_OK : HIBR_FAIL;
	lg(HIBR_LERR, "console cells is: %s: bound, new, wait or shut", what);
	return 2;
}

/* The names of the bound views (of windows alone with -w), as a list. */
int cw_rnames(sh *s, int win)
{
	vec o;
	size_t i;
	cw_av *v;

	memset(&o, 0, sizeof o);
	for (i = 0; i < cw_avs.n; i++) {
		v = cw_avs.p[i];
		if (v->kind && (!win || !strcmp(v->kind, "win")))
			v_add(&o, v->nm);
	}
	hibr_retn(s, (char **)o.p, o.n);
	v_free(&o);
	return HIBR_OK;
}

/* Whether any view is bound. */
int cw_rany(void)
{
	size_t i;

	for (i = 0; i < cw_avs.n; i++)
		if (((cw_av *)cw_avs.p[i])->kind)
			return HIBR_OK;
	return HIBR_FAIL;
}

/* Begin a pass (`cells pass TERMMS ANSWERMS INK FACE`, or `pass -i` for
   the idle one). */
int cw_rpass(int ac, char **av)
{
	cw_ri = 0;
	cw_rcur = 0;
	if (ac == 4 && !strcmp(av[3], "-i")) {
		cw_rmode = 1;
		return HIBR_OK;
	}
	if (ac != 7 || !cn_isint(av[3]) || !cn_isint(av[4])) {
		lg(HIBR_LERR, "usage: console cells pass TERMMS ANSWERMS INK FACE | pass -i");
		return 2;
	}
	if (cn_colour(av[5], &cw_rink) != HIBR_OK || cn_colour(av[6], &cw_rface) != HIBR_OK) {
		lg(HIBR_LERR, "console cells pass: %s %s: not colours", av[5], av[6]);
		return HIBR_FAIL;
	}
	cw_rmode = 0;
	cw_rterm = atoi(av[3]);
	cw_rans = atoi(av[4]);
	cw_rnow = cw_us();
	cw_rheld = cw_rhold = cw_rnext = cw_ranswer = cw_rdirty = cw_rdrew = 0;
	return HIBR_OK;
}

/* console cells pass|next|cur|back|draw|drawn|done|bind|mark|fns|is|names:
   any: the app runtime's frame; 3 when the verb is none of these. */
int cw_rverb(sh *s, int ac, char **av)
{
	const char *v = av[2];

	if (!strcmp(v, "pass"))
		return cw_rpass(ac, av);
	if (!strcmp(v, "next") && ac == 3)
		return cw_rnextv(s);
	if (!strcmp(v, "cur") && ac == 3) {
		if (!cw_rcur)
			return HIBR_FAIL;
		cw_rhand(s, cw_rcur);
		return HIBR_OK;
	}
	if (!strcmp(v, "back") && ac == 3) {
		if (cw_ri)
			cw_ri--;
		return HIBR_OK;
	}
	if (!strcmp(v, "draw") && (ac == 4 || ac == 5))
		return cw_rdraw(av[3], ac == 5 ? av[4] : 0);
	if (!strcmp(v, "drawn") && ac == 4)
		return cw_rdrawn(s, av[3]);
	if (!strcmp(v, "done") && (ac == 3 || ac == 4))
		return cw_rdone(s, ac == 4 ? av[3] : 0);
	if (!strcmp(v, "bind") && ac >= 5)
		return cw_rbind(av[3], ac - 4, av + 4) ? HIBR_OK : HIBR_FAIL;
	if (!strcmp(v, "mark") && ac >= 5)
		return cw_rmark(av[3], ac - 4, av + 4);
	if (!strcmp(v, "fns") && ac == 5)
		return cw_rfns(av[3], av[4]);
	if (!strcmp(v, "is") && ac == 5)
		return cw_ris(av[3], av[4]);
	if (!strcmp(v, "names") && (ac == 3 || (ac == 4 && !strcmp(av[3], "-w"))))
		return cw_rnames(s, ac == 4);
	if (!strcmp(v, "any") && ac == 3)
		return cw_rany();
	return 3;
}

/* console cells ...: an app's own side (open, view, forget, clear, again,
   and its runtime's frame) and the desktop's (own, drop, take, show). */
int cw_verb(sh *s, int ac, char **av)
{
	const char *v = ac > 2 ? av[2] : "";
	cw_av *a;
	str k;
	int r;

	cw_sh = s;
	if (ac > 2 && (r = cw_rverb(s, ac, av)) != 3)
		return r;
	if (!strcmp(v, "open") && ac == 4 && cn_isint(av[3]))
		return cw_open(atoi(av[3])) ? HIBR_OK : HIBR_FAIL;
	if (!strcmp(v, "view") && (ac == 7 || ac == 8) && cn_isint(av[4]) &&
	    cn_isint(av[5]) && cn_isint(av[6]))
		return cw_aview(av[3], atol(av[4]), atoi(av[5]), atoi(av[6]),
				ac == 8 ? av[7] : 0) ?
			       HIBR_OK :
			       HIBR_FAIL;
	if (!strcmp(v, "at") && ac == 4) {
		a = cw_afind(av[3]);
		if (!a)
			return HIBR_FAIL;
		s_init(&k);
		s_num(&k, a->row);
		hibr_ret(s, k.p);
		if (!s->bind)
			printf("%s\n", k.p);
		s_free(&k);
		return HIBR_OK;
	}
	if (!strcmp(v, "touch") && ac == 4) {
		a = cw_afind(av[3]);
		if (!a)
			return HIBR_FAIL;
		a->drawn = 1;
		return HIBR_OK;
	}
	if (!strcmp(v, "forget") && ac == 4)
		return cw_aforget(av[3]) ? HIBR_OK : HIBR_FAIL;
	if (!strcmp(v, "clear") && ac == 4)
		return cw_clear(av[3]) ? HIBR_OK : HIBR_FAIL;
	if (!strcmp(v, "again") && ac == 4) {
		a = cw_afind(av[3]);
		if (!a)
			return HIBR_FAIL;
		a->sent = 0;
		a->drawn = 1;
		return HIBR_OK;
	}
	if (!strcmp(v, "own") && ac == 11 && cn_isint(av[3]) &&
	    cn_isint(av[5]) && cn_isint(av[7]) && cn_isint(av[8]) &&
	    cn_isint(av[9]) && cn_isint(av[10]))
		return cw_own(atoi(av[3]), av[4], atol(av[5]),
			      strcmp(av[6], "-") ? av[6] : 0, atoi(av[7]),
			      atoi(av[8]), atoi(av[9]), atoi(av[10])) ?
			       HIBR_OK : HIBR_FAIL;
	if (!strcmp(v, "drop") && (ac == 4 || ac == 5) && cn_isint(av[3]))
		return cw_drop(atoi(av[3]), ac == 5 ? av[4] : 0) ? HIBR_OK :
								   HIBR_FAIL;
	if (!strcmp(v, "take") && ac == 4 && cn_isint(av[3]))
		return cw_takev(s, atoi(av[3]));
	if (!strcmp(v, "show") && (ac == 4 || (ac == 5 && !strcmp(av[4], "-a"))))
		return cw_show(av[3], ac == 5);
	if (!strcmp(v, "input") && ac == 4)
		return cw_input(av[3]);
	lg(HIBR_LERR, "usage: console cells open FD | view NAME GEN H W "
		      "[PANE] | at NAME | touch NAME | "
		      "forget NAME | clear NAME | again NAME | own FD NAME GEN "
		      "PANE|- ROW COL H W | drop FD [NAME] | take FD | show "
		      "NAME [-a] | input NAME | pass TERMMS ANSWERMS INK FACE | "
		      "pass -i | next | cur | back | draw NAME [LIVEMS] | drawn "
		      "NAME | done [DREW] | bind NAME KIND WORDS... | mark "
		      "NAME|-a|-w MARK... | fns NAME FNS | is NAME WHAT | names [-w] | any");
	return 2;
}

/* Let every view and connection go, at the module's end. */
void cw_fin(void)
{
	size_t i;

	while (cw_ks.n)
		cw_drop(((cw_conn *)cw_ks.p[0])->fd, 0);
	while (cw_vs.n)
		cw_vfree(cw_vs.p[0]);
	for (i = 0; i < cw_avs.n; i++) {
		free(((cw_av *)cw_avs.p[i])->pn);
		free(((cw_av *)cw_avs.p[i])->nm);
		free(((cw_av *)cw_avs.p[i])->mv);
		cw_runbind(cw_avs.p[i]);
		free(cw_avs.p[i]);
	}
	while (cw_pics.n)
		cw_picfree(cw_pics.n - 1);
	v_free(&cw_pics);
	if (cw_hfd >= 0)
		close(cw_hfd);
	cw_hfd = -1;
	cw_hf = 0;
	v_free(&cw_ks);
	v_free(&cw_vs);
	v_free(&cw_avs);
	free(cw_lid);
	cw_lid = 0;
	cw_lidn = 0;
	cn_hl = 0;
	cw_afd = -1;
	free(cw_peer);
	cw_peer = 0;
}

/* Whether there is a display to draw on, for another module: a terminal,
   or an app's own console with no terminal, whose cells reach the desktop
   as records. */
int cn_dpopen(void)
{
	return cn_isopen() || cn_hl;
}
