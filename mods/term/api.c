#define _GNU_SOURCE

#include "tm.h"

/* A terminal with nothing on it yet, addressed by id from here on -- the
   same handle style as pty's own spawn, and never this module's own tm_t
   pointer, which stays private to it. */
int tm_api_new(int rows, int cols)
{
	return tm_new(rows, cols)->id;
}

void tm_api_free(int id)
{
	tm_t *t = tm_find(id);

	if (t)
		tm_free(t);
}

int tm_api_resize(int id, int rows, int cols)
{
	tm_t *t = tm_find(id);

	return t ? tm_size(t, rows, cols) : 0;
}

int tm_api_rows(int id)
{
	tm_t *t = tm_find(id);

	return t ? t->rows : 0;
}

int tm_api_cols(int id)
{
	tm_t *t = tm_find(id);

	return t ? t->cols : 0;
}

void tm_api_feed(int id, const char *b, size_t n)
{
	tm_t *t = tm_find(id);

	if (t)
		tm_feed(t, b, n);
}

int tm_api_at(int id, int r, int c, unsigned *cp, unsigned *fg, unsigned *bg,
	      unsigned *attr, unsigned *w)
{
	tm_t *t = tm_find(id);
	tm_cell *k = t ? tm_at(t, r, c) : 0;

	if (!k)
		return 0;
	*cp = k->cp;
	*fg = k->fg;
	*bg = k->bg;
	*attr = k->attr;
	*w = k->w;
	return 1;
}

int tm_api_mouse(int id, int *sgr)
{
	tm_t *t = tm_find(id);

	if (!t)
		return 0;
	if (sgr)
		*sgr = t->msgr;
	return t->mmode;
}

int tm_api_cursor(int id, int *r, int *c, int *vis)
{
	tm_t *t = tm_find(id);

	if (!t)
		return 0;
	*r = t->cr;
	*c = t->cc;
	*vis = t->vis && !t->view;
	return 1;
}

int tm_api_modes(int id, int *alt, int *bpaste, int *cshape)
{
	tm_t *t = tm_find(id);

	if (!t)
		return 0;
	*alt = t->inalt;
	*bpaste = t->bpaste;
	*cshape = t->cshape;
	return 1;
}

/* The clipboard the program last set, as OSC 52's own "selection;base64",
   handed over once: 1 and appended to out, or 0 when nothing is waiting. */
int tm_api_clip(int id, str *out)
{
	tm_t *t = tm_find(id);

	if (!t || !t->clip.n)
		return 0;
	s_add(out, t->clip.p, t->clip.n);
	t->clip.n = 0;
	t->clip.p[0] = 0;
	return 1;
}

/* What the program sent for the terminal rather than the screen since the
   last ask -- bells, notifications -- exactly as it sent it, handed over
   once: 1 with it appended to out, 0 when nothing is waiting. Asking takes
   the desktop's queue of the same events too, since one terminal has one
   owner that wants them. */
int tm_api_pass(int id, str *out)
{
	tm_t *t = tm_find(id);

	if (!t)
		return 0;
	/* Asked even when nothing is waiting: an ask is still somebody
	   downstream who carries what this emulator cannot answer itself. */
	t->relayed = 1;
	if (!t->out.n)
		return 0;
	s_add(out, t->out.p, t->out.n);
	t->out.n = 0;
	t->out.p[0] = 0;
	t->bells = 0;
	t->nq.n = 0;
	if (t->nq.p)
		t->nq.p[0] = 0;
	return 1;
}

/* The title the program last set, appended to out; 0 for none. */
int tm_api_title(int id, str *out)
{
	tm_t *t = tm_find(id);

	if (!t || !t->title.n)
		return 0;
	s_add(out, t->title.p, t->title.n);
	return 1;
}

/* The link a cell is part of, 0 for none or no such cell. */
unsigned tm_api_linkat(int id, int r, int c)
{
	tm_t *t = tm_find(id);
	tm_cell *k = t ? tm_at(t, r, c) : 0;

	return k ? k->link : 0;
}

/* The line colour a cell's framing and underline are drawn in (SGR 58),
   DP_DEFAULT for the foreground or no such cell. */
unsigned tm_api_ulat(int id, int r, int c)
{
	tm_t *t = tm_find(id);
	tm_cell *k = t ? tm_at(t, r, c) : 0;

	return k ? k->ul : DP_DEFAULT;
}

/* The face a cell was drawn in, 0 for the primary or no such cell. */
unsigned tm_api_faceat(int id, int r, int c)
{
	tm_t *t = tm_find(id);
	tm_cell *k = t ? tm_at(t, r, c) : 0;

	return k ? k->face : 0;
}

/* The address a link number stands for, or null. */
const char *tm_api_linkuri(int id, unsigned link)
{
	tm_t *t = tm_find(id);

	if (!t || !link || (int)link > t->lkn)
		return 0;
	return t->lk[link - 1];
}

/* What a cell measures on the real terminal this grid will be drawn on:
   the one thing the emulator cannot work out, and what decides whether a
   sixel can be placed at all (img.c). */
void tm_api_cellpx(int id, int w, int h)
{
	tm_t *t = tm_find(id);

	if (!t)
		return;
	t->cellw = w;
	t->cellh = h;
}

/* A number that changes whenever the set of pictures does, so a caller can
   tell "nothing new" from "send them again" without comparing anything. */
unsigned tm_api_imgen(int id)
{
	tm_t *t = tm_find(id);

	return t ? t->imgen : 0;
}

/* How many pictures this terminal is holding. */
int tm_api_images(int id)
{
	tm_t *t = tm_find(id);

	return t ? t->imgn : 0;
}

/* Picture i: where it starts, the cells it covers, and its own escapes
   appended to out. 0 for no such picture. */
int tm_api_image(int id, int i, int *r, int *c, int *rows, int *cols,
		 str *out)
{
	tm_t *t = tm_find(id);

	if (!t || i < 0 || i >= t->imgn)
		return 0;
	*r = t->img[i].r;
	*c = t->img[i].c;
	*rows = t->img[i].rows;
	*cols = t->img[i].cols;
	s_add(out, t->img[i].data.p, t->img[i].data.n);
	return 1;
}

/* Picture i's corner, cells, serial and length, its bytes left where they are. 0 for no such picture. */
int tm_api_imgser(int id, int i, int *r, int *c, int *rows, int *cols,
		  unsigned long *ser, size_t *len)
{
	tm_t *t = tm_find(id);

	if (!t || i < 0 || i >= t->imgn)
		return 0;
	*r = t->img[i].r;
	*c = t->img[i].c;
	*rows = t->img[i].rows;
	*cols = t->img[i].cols;
	*ser = t->img[i].ser;
	*len = t->img[i].data.n;
	return 1;
}

/* Write the whole emulator out, for a process about to exec. */
int tm_api_save(int id, const char *path)
{
	tm_t *t = tm_find(id);

	return t ? tm_savefile(t, path) : 0;
}

/* Read one back into an emulator of the same size. */
int tm_api_load(int id, const char *path)
{
	tm_t *t = tm_find(id);

	return t ? tm_loadfile(t, path) : 0;
}

/* The keyboard protocol flags the program asked for. */
int tm_api_kbd(int id)
{
	tm_t *t = tm_find(id);

	return t ? t->kbd : 0;
}

/* How many rectangle copies the program has made. */
unsigned tm_api_copyseq(int id)
{
	tm_t *t = tm_find(id);

	return t ? t->copseq : 0;
}

/* One of them, by its number. */
int tm_api_copyop(int id, unsigned seq, int *r, int *c, int *h, int *w,
		  int *dr, int *dc)
{
	tm_t *t = tm_find(id);
	tm_cop op;

	if (!t || !tm_copyop(t, seq, &op))
		return 0;
	*r = op.r;
	*c = op.c;
	*h = op.h;
	*w = op.w;
	*dr = op.dr;
	*dc = op.dc;
	return 1;
}

/* How long an open synchronized frame may still hold a render back. */
long tm_api_syncleft(int id)
{
	tm_t *t = tm_find(id);

	return t ? tm_syncleft(t) : 0;
}

/* The pointer shape in force, appended to out; 0 for the terminal's own. */
int tm_api_pointer(int id, str *out)
{
	tm_t *t = tm_find(id);
	size_t k;

	if (!t || !t->ptrs.n)
		return 0;
	for (k = t->ptrs.n; k && t->ptrs.p[k - 1] != '\n'; k--)
		;
	s_add(out, t->ptrs.p + k, t->ptrs.n - k);
	return 1;
}

/* The pointer lock the program asked for: 0, or the number of its ask. */
int tm_api_focus(int id)
{
	tm_t *t = tm_find(id);

	return t ? t->focus : 0;
}

int tm_api_plock(int id)
{
	tm_t *t = tm_find(id);

	return t ? t->plock : 0;
}

int tm_api_mpix(int id)
{
	tm_t *t = tm_find(id);

	return t ? t->mpix : 0;
}

int tm_api_reply(int id, str *out)
{
	tm_t *t = tm_find(id);

	if (!t || !t->rq.n)
		return 0;
	s_add(out, t->rq.p, t->rq.n);
	t->rq.n = 0;
	return 1;
}

/* Where the cursor was when the pointer lock was last asked for; see tm_api in term.h. */
int tm_api_plockat(int id, int *r, int *c)
{
	tm_t *t = tm_find(id);

	if (!t || !t->plock || !t->plockpos)
		return 0;
	*r = t->plockr;
	*c = t->plockc;
	return 1;
}

/* Move the screen's content down and right; see tm_api in term.h. */
int tm_api_shift(int id, int dr, int dc)
{
	tm_t *t = tm_find(id);

	return t ? tm_shift(t, dr, dc) : 0;
}

static const tm_api term_api = {
	tm_api_new, tm_api_free, tm_api_resize, tm_api_rows, tm_api_cols,
	tm_api_feed, tm_api_at, tm_api_mouse, tm_api_cursor, tm_api_modes,
	tm_api_clip, tm_api_pass, tm_api_title, tm_api_linkat, tm_api_linkuri,
	tm_api_cellpx, tm_api_imgen, tm_api_images, tm_api_image,
	tm_api_save, tm_api_load, tm_api_kbd, tm_api_copyseq, tm_api_copyop,
	tm_api_syncleft, tm_api_mpix, tm_api_reply, tm_api_pointer,
	tm_api_plock, tm_api_shift, tm_api_ulat, tm_api_focus, tm_api_plockat,
	tm_api_faceat, tm_api_imgser
};

const tm_api *tm_apiget(void)
{
	return &term_api;
}
