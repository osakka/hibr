#define _GNU_SOURCE

#include "cn.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern int cn_fd;
extern int cn_on;
void cn_wr(int fd, const char *p, size_t n);

cn_grid cn_back, cn_front;
/* Which cells a pane covers, one byte each, and whether absolute writes are
   currently skipping them. The wallpaper is painted "behind" the windows:
   it would otherwise paint over them, which is the whole reason a window
   nobody redrew could not simply be left alone (ADR 0038). The map is built
   when something asks and a pane has moved since -- about 20 us for a
   screen -- rather than per cell, which would be ten rectangle tests for
   every one of 16,472 cells. Only writes at absolute coordinates skip: a
   menu dropping over a window, or any drawing through a pane, must still
   land. */
static unsigned char *cn_own;
/* The map's own size, not the grid's: a SIGWINCH is acted on by cn_fitq in
   the middle of a frame, so the grid can grow after the map was built, and a
   bounds check against the grid then indexes the map past the end of its own
   allocation. That read killed a live desktop with a signal 11 the first time
   its terminal was resized. */
static int cn_ownr, cn_ownc, cn_ownok, cn_behindon;
size_t cn_wrote;
static size_t cn_wflush;
static int cn_skip(int row, int col);
unsigned cn_fg, cn_bg, cn_penat, cn_ul, cn_kfb;
/* While this is non-zero, a cell written with no background colour of its
   own, over a picture drawn under the text, takes that picture's colour
   scaled to this percentage instead -- a window the wallpaper shows
   through, which a cell cannot do with alpha because it has none (Gitea
   #184). It is the same question `darkdefault` answers for a *darkened*
   default cell, asked for a *written* one. A caller sets it around its own
   drawing, and cn_flush puts it back to 0 at the end of every frame, so an
   app that forgets cannot leak it into whatever is drawn next -- a guard in
   one place rather than a line each caller has to remember. */
static int cn_transpct;
/* What a translucent write lands on where there is no picture to be
   translucent over -- a glyph wallpaper, a terminal that cannot place a
   pixel, half blocks. Without it a caller would have to ask whether a
   picture is really there before deciding what to send, and be wrong
   whenever the answer changed between the asking and the drawing. */
static unsigned cn_transfb;
/* A colour that counts as no background while translucency is on: a
   window's own face, so a window drawn in a real colour shows the picture
   through where it is plain, and stays itself under a selection or a
   field. DP_DEFAULT is none, which is what the terminal's own cells need. */
static unsigned cn_transmat = DP_DEFAULT;
/* What is beneath each cell for a translucent write: see cn_tbelow. */
typedef struct { unsigned fr, ly, id, un; } cn_tcell;
static cn_tcell *cn_tl;
/* The layer being drawn by name, for a window, so a cell it draws again on
   a later frame knows it as its own: 0 for one with no name. */
static unsigned cn_tlid;
static int cn_tlr, cn_tlc;
static unsigned cn_tfr = 1, cn_tly = 1, cn_tlseq = 1;
#define CN_TNONE 0xFFFFFFFFu
int cn_crow, cn_ccol, cn_cvis;
unsigned cn_lfg, cn_lbg, cn_lat, cn_lul;
int cn_lset, cn_lvis = -1, cn_lcr = -1, cn_lcc = -1;

/* What a cell left at the terminal's own default colour should darken
   toward -- the console has no way to ask the terminal what that colour
   actually is, so a caller with an opinion (the desktop, from its own
   theme) sets one; DP_DEFAULT (0) either way means none was ever set,
   which is also the value cn_dim1 already leaves an untouched cell at. */
unsigned cn_deffg, cn_defbg;

/* Set what DP_DEFAULT should darken toward. */
void cn_setdim(unsigned fg, unsigned bg)
{
	cn_deffg = fg;
	cn_defbg = bg;
}

/* Release every cell and the grid itself. */
void cn_gfree(cn_grid *g)
{
	int i, n = g->rows * g->cols;

	for (i = 0; i < n; i++)
		free(g->c[i].ext);
	free(g->c);
	g->c = 0;
	g->rows = 0;
	g->cols = 0;
}

/* Resize a grid, discarding what it held. */
int cn_gsize(cn_grid *g, int rows, int cols)
{
	int i, n = rows * cols;

	if (rows <= 0 || cols <= 0)
		return HIBR_FAIL;
	if (g->rows == rows && g->cols == cols)
		return HIBR_OK;
	cn_gfree(g);
	g->c = xm((size_t)n * sizeof *g->c);
	memset(g->c, 0, (size_t)n * sizeof *g->c);
	for (i = 0; i < n; i++) {
		g->c[i].cp = ' ';
		g->c[i].w = 1;
	}
	g->rows = rows;
	g->cols = cols;
	return HIBR_OK;
}

/* Set a cell's character, keeping any trailing combining marks. */
void cn_cellset(cn_cell *c, unsigned cp, const char *ext, size_t en)
{
	free(c->ext);
	c->ext = 0;
	c->cp = cp;
	if (ext && en) {
		c->ext = xm(en + 1);
		memcpy(c->ext, ext, en);
		c->ext[en] = 0;
	}
}

int cn_copym, cn_da28, cn_vouch, cn_hterm;
int *cn_cops;
size_t cn_copn, cn_copcap;

/* Whether a copy may be sent now. An emulator of hibr's that answered
   XTVERSION -- a desktop's terminal window -- says so itself. Inside hold
   nothing answers the program (hold's emulator has no pty to reply on), so
   the server says it at start in HIBR_HOLDCOPY, and a program under a
   server that does not is never told and never copies: the device
   attributes reaching it there are the real terminal's, relayed, and say
   nothing about what the emulator in between will do with a copy. Only
   anywhere else does feature 28 decide. */
int cn_copyok(void)
{
	const char *h;

	if (cn_copym == 1)
		return 1;
	if (cn_copym == 2)
		return 0;
	if (cn_hterm)
		return cn_vouch;
	if ((h = getenv("HIBR_HOLD")) && *h) {
		h = getenv("HIBR_HOLDCOPY");
		return h && !strcmp(h, "1");
	}
	return cn_da28;
}

/* Forget the copies not yet sent: what they would copy is no longer what
   the terminal has. */
void cn_copyclear(void)
{
	cn_copn = 0;
}

/* Whether any cell of a grid's rectangle holds combining text of its own,
   which a copy has to duplicate rather than move. */
int cn_gridext(cn_grid *g, int r, int c, int h, int w)
{
	int i, j;
	cn_cell *x;

	for (i = 0; i < h; i++) {
		x = &g->c[(r + i) * g->cols + c];
		for (j = 0; j < w; j++)
			if (x[j].ext)
				return 1;
	}
	return 0;
}

/* Copy one grid's rectangle through a copy of its own, every field and a
   combining sequence's own bytes, so an overlap reads the source whole. */
void cn_gridcopy(cn_grid *g, int r, int c, int h, int w, int dr, int dc)
{
	cn_cell *tmp, *s, *d;
	int i, j;

	if (!cn_gridext(g, r, c, h, w) && !cn_gridext(g, dr, dc, h, w)) {
		lg(HIBR_LDBG, "console: copy %dx%d moved in place", h, w);
		for (j = 0; j < h; j++) {
			i = dr > r ? h - 1 - j : j;
			memmove(&g->c[(dr + i) * g->cols + dc],
				&g->c[(r + i) * g->cols + c],
				(size_t)w * sizeof *g->c);
		}
		return;
	}
	tmp = xm(sizeof *tmp * (size_t)h * (size_t)w);
	for (i = 0; i < h; i++)
		for (j = 0; j < w; j++) {
			s = &g->c[(r + i) * g->cols + c + j];
			d = &tmp[i * w + j];
			*d = *s;
			d->ext = s->ext ? xs(s->ext) : 0;
		}
	for (i = 0; i < h; i++)
		for (j = 0; j < w; j++) {
			s = &tmp[i * w + j];
			d = &g->c[(dr + i) * g->cols + dc + j];
			free(d->ext);
			*d = *s;
		}
	free(tmp);
}

/* A pane that moved, its content the same, while the terminal can copy
   (Gitea #337): the rectangle it held is copied to where it is now, in
   the back buffer -- so the frame that redraws it there writes what is
   already there, and one that leaves it alone still shows it -- and in the
   front buffer exactly as the terminal will, with DECCRA queued for the
   next flush. Clipped so both ends are on the screen. Not over a picture,
   which is not cells. The destination's edge columns and the one each side
   are made unknown in the front buffer, since how a terminal splits a wide
   glyph at an edge is its own: the diff after settles them, so a copy can
   only ever save bytes, never leave a wrong screen. `back` says whether
   the back buffer is copied too: a pane that moved may be left alone next
   frame, so it is; a scroll is drawn again at once, so it is not, which
   also keeps a window that overlaps it and is left alone from being moved
   in the back buffer with it -- in the front alone the diff puts it back. */
int cn_copyrect(int r, int c, int h, int w, int dr, int dc, int back)
{
	int lo, hi, i, j, k;

	if (!cn_on || cn_back.rows != cn_front.rows ||
	    cn_back.cols != cn_front.cols)
		return 0;
	lo = 0;
	if (-r > lo) lo = -r;
	if (-dr > lo) lo = -dr;
	hi = h;
	if (cn_back.rows - r < hi) hi = cn_back.rows - r;
	if (cn_back.rows - dr < hi) hi = cn_back.rows - dr;
	if (hi <= lo)
		return 0;
	r += lo;
	dr += lo;
	h = hi - lo;
	lo = 0;
	if (-c > lo) lo = -c;
	if (-dc > lo) lo = -dc;
	hi = w;
	if (cn_back.cols - c < hi) hi = cn_back.cols - c;
	if (cn_back.cols - dc < hi) hi = cn_back.cols - dc;
	if (hi <= lo)
		return 0;
	c += lo;
	dc += lo;
	w = hi - lo;
	if (cn_imgn() && (cn_imgrect(r, c, h, w) || cn_imgrect(dr, dc, h, w)))
		return 0;
	if (back)
		cn_gridcopy(&cn_back, r, c, h, w, dr, dc);
	cn_gridcopy(&cn_front, r, c, h, w, dr, dc);
	/* Where a wide glyph is cut by an edge, the terminal blanks it, as
	   hibr's emulator does: those cells, and only those, are made unknown
	   so the diff sends them again. */
	for (i = 0; i < h; i++) {
		cn_cell *row = &cn_front.c[(dr + i) * cn_front.cols];

		k = dc + w - 1;
		if (row[dc].cont)
			row[dc].cp = 0xFFFFFFFFu;
		if (dc > 0 && row[dc - 1].w == 2)
			row[dc - 1].cp = 0xFFFFFFFFu;
		if (row[k].w == 2)
			row[k].cp = 0xFFFFFFFFu;
		if (k + 1 < cn_front.cols && row[k + 1].cont)
			row[k + 1].cp = 0xFFFFFFFFu;
	}
	if (cn_copn + 6 > cn_copcap) {
		cn_copcap = cn_copcap ? cn_copcap * 2 : 24;
		cn_cops = xr(cn_cops, cn_copcap * sizeof *cn_cops);
	}
	cn_cops[cn_copn++] = r;
	cn_cops[cn_copn++] = c;
	cn_cops[cn_copn++] = h;
	cn_cops[cn_copn++] = w;
	cn_cops[cn_copn++] = dr;
	cn_cops[cn_copn++] = dc;
	lg(HIBR_LDBG, "console: copy %dx%d from %d,%d to %d,%d", h, w, r, c,
	   dr, dc);
	return 1;
}

/* A terminal window's band that scrolled n rows since it was last drawn
   (the "scroll" interface, Gitea #353): moved on the terminal by one copy
   where the terminal copies, so the drawing that follows sends only the
   rows that are new. In an app's own console (ADR 0050) the move goes to
   the desktop with the view's frame instead (cw_vscroll). */
int cn_vscroll(int row, int col, int h, int w, int n)
{
	int k = n < 0 ? -n : n;

	if (cn_hl)
		return cw_vscroll(row, col, h, w, n);
	if (!n || k >= h || w < 1 || !cn_copyok())
		return 0;
	if (n > 0)
		return cn_copyrect(row + n, col, h - n, w, row, col, 0);
	return cn_copyrect(row, col, h - k, w, row + k, col, 0);
}

/* Make the front buffer describe nothing, so the next flush paints it all. */
void cn_inval(void)
{
	int i, n = cn_front.rows * cn_front.cols;

	cn_copyclear();

	/* Everything is painted again, which paints over any picture: the
	   regions go, and whatever still wants one places it afresh. */
	cn_imgclear();
	for (i = 0; i < n; i++)
		cn_front.c[i].cp = 0xFFFFFFFFu;
	cn_lset = 0;
	cn_lvis = -1;
	gx_facereset(&cn_fs);
	cn_lface = 0;
}

/* Make both grids match the terminal, after a resize or at open. */
int cn_fit(void)
{
	int rows, cols;

	cn_size(&rows, &cols);
	if (cn_back.rows == rows && cn_back.cols == cols)
		return HIBR_OK;
	if (cn_gsize(&cn_back, rows, cols) != HIBR_OK)
		return HIBR_FAIL;
	if (cn_gsize(&cn_front, rows, cols) != HIBR_OK)
		return HIBR_FAIL;
	cn_inval();
	lg(HIBR_LDBG, "screen now %d by %d", rows, cols);
	return HIBR_OK;
}

/* cn_fit for a write: the size the last fit found, unless a resize has
   arrived since. Asking the kernel on every write made each cell of a fill
   a system call -- 1920 of them for one wallpaper. cn_flush still asks on
   every frame. */
int cn_fitg = -1;
int cn_fitq(void)
{
	if (cn_back.c && cn_fitg == (int)cn_wgen)
		return HIBR_OK;
	cn_fitg = (int)cn_wgen;
	return cn_fit();
}

/* Links later writes carry, by number: 0 is none, n is cn_lk[n - 1]. The
   pen's link is cn_plink; cn_llink is the one the terminal was last left
   inside, always none between flushes. */
char **cn_lk;
int cn_lkn, cn_lkcap;
unsigned cn_plink, cn_llink;

/* Forget every link, when the module goes. */
void cn_linkfree(void)
{
	while (cn_lkn > 0)
		free(cn_lk[--cn_lkn]);
	free(cn_lk);
	cn_lk = 0;
	cn_lkcap = 0;
	cn_plink = cn_llink = 0;
}

/* Make later writes part of a link to uri, or of none for null or "". */
void cn_link(const char *uri)
{
	char *u;
	int i;

	cn_plink = 0;
	if (!uri || !*uri)
		return;
	u = cn_plain(uri);
	for (i = 0; i < cn_lkn; i++)
		if (!strcmp(cn_lk[i], u)) {
			cn_plink = (unsigned)i + 1;
			free(u);
			return;
		}
	if (cn_lkn == cn_lkcap) {
		cn_lkcap = cn_lkcap ? cn_lkcap * 2 : 8;
		cn_lk = xr(cn_lk, (size_t)cn_lkcap * sizeof *cn_lk);
	}
	cn_lk[cn_lkn] = u;
	cn_plink = (unsigned)++cn_lkn;
}

/* How Blit's icons are drawn in what follows, whatever pens are set after
   it, until the next flush: a frame's own part says it once, and the rest
   of the frame is not told. */
static unsigned cn_iconat;

/* Set it, as the attribute's own bits. */
void cn_iconpen(unsigned bits)
{
	cn_iconat = bits;
	cn_penat = (cn_penat & ~DP_ICON) | bits;
}

/* Set the pen used by later writes. */
void cn_pen(unsigned fg, unsigned bg, unsigned attr)
{
	cn_fg = fg;
	cn_bg = bg;
	cn_penat = attr | cn_iconat;
	cn_ul = DP_DEFAULT;
	cn_kfb = DP_DEFAULT;
	cn_pface = 0;
}

unsigned cn_pface, cn_lface;
gx_faces cn_fs;

/* Set the pen's face, after cn_pen: a number the terminal listed, 0 for its
   primary. A face it does not have is drawn in the primary at the flush. */
void cn_face(unsigned f)
{
	cn_pface = f > 255 ? 0 : f;
}

/* The pen's line colour, after cn_pen, which puts it back to the default:
   a caller that never asks for one never draws in a colour left by
   another. */
void cn_penul(unsigned ul)
{
	cn_ul = ul;
}

/* What an `under` pen gives a cell nothing was painted under. */
void cn_keepfb(unsigned fb)
{
	cn_kfb = fb;
}

/* Read the pen's line colour back. */
unsigned cn_getul(void)
{
	return cn_ul;
}

/* Read the pen back. */
void cn_getpen(unsigned *fg, unsigned *bg, unsigned *attr)
{
	*fg = cn_fg;
	*bg = cn_bg;
	*attr = cn_penat;
}

/* Blank the back buffer with the current pen. */
void cn_clear(void)
{
	int i, n;

	if (cn_fitq() != HIBR_OK)
		return;
	cn_wrote++;
	n = cn_back.rows * cn_back.cols;
	for (i = 0; i < n; i++) {
		if (cn_tl)
			cn_tbelow(i / cn_back.cols, i % cn_back.cols,
				  cn_back.c[i].bg);
		cn_cellset(&cn_back.c[i], ' ', 0, 0);
		cn_back.c[i].w = 1;
		cn_back.c[i].cont = 0;
		cn_back.c[i].fg = cn_fg;
		cn_back.c[i].bg = cn_bg == CN_KEEPBG ? DP_DEFAULT : cn_bg;
		cn_back.c[i].attr = cn_penat;
		cn_back.c[i].ul = cn_ul;
		cn_back.c[i].link = 0;
		cn_back.c[i].face = (unsigned char)cn_pface;
	}
}

/* Darken one colour toward black by pct percent of its own value. RGB
   scales exactly. deflt is what a cell left at the terminal's own
   default colour (DP_DEFAULT, 0) darkens toward instead -- cn_setdim's
   own reference, so a shadow over a terminal's own plain, uncoloured
   output (a prompt, ls of regular files, most of what actually appears
   on screen, all of it DP_DEFAULT since mods/term never colours a cell
   the program itself did not ask to be coloured) darkens the same as the
   decoration around it does, rather than not at all. A palette index is
   a program's own deliberate colour choice, not a placeholder for "none
   set" the way DP_DEFAULT is -- but it is dimmed like one: resolved to
   the terminal's own colour for that index (cn_rgbof, which knows the
   palette the terminal reported, Gitea #215) and scaled as RGB. Left
   unscaled, as it was until 0.99.406, a palette background behind a
   shadow or a translucent window showed through at full strength --
   htop's green and aptitude's blue inside mtr's window (Gitea #417). */
unsigned cn_dim1(unsigned v, int pct, unsigned deflt)
{
	unsigned r, g, b;

	if (v == DP_DEFAULT)
		v = deflt;
	if (v & DP_PAL)
		v = DP_RGB | cn_rgbof(v);
	if (!(v & DP_RGB))
		return v;
	r = (v >> 16) & 0xFF;
	g = (v >> 8) & 0xFF;
	b = v & 0xFF;
	r = (r * (unsigned)pct + 50) / 100;
	g = (g * (unsigned)pct + 50) / 100;
	b = (b * (unsigned)pct + 50) / 100;
	return DP_RGB | (r << 16) | (g << 8) | b;
}

/* What shows through a translucent cell, as a tint of the window's own colour:
   v at the translucent percentage over cn_transfb, so 0 is the window's
   colour and 100 is v, and a pale theme stays pale. With no colour of its
   own to be a tint of, a terminal's own cells, v is scaled towards black. */
static unsigned cn_through(unsigned v)
{
	unsigned base = cn_transfb, p = (unsigned)cn_transpct, q = 100 - p, r, g, b;

	if (base & DP_PAL)
		base = DP_RGB | cn_rgbof(base);
	if (!(base & DP_RGB))
		return cn_dim1(v, cn_transpct, 0);
	v = cn_dim1(v, 100, 0);
	if (!(v & DP_RGB))
		return v;
	r = (((v >> 16) & 0xFF) * p + ((base >> 16) & 0xFF) * q + 50) / 100;
	g = (((v >> 8) & 0xFF) * p + ((base >> 8) & 0xFF) * q + 50) / 100;
	b = ((v & 0xFF) * p + (base & 0xFF) * q + 50) / 100;
	return DP_RGB | (r << 16) | (g << 8) | b;
}

/* What is beneath each cell, so a translucent write shows whatever was
   drawn under it -- another window, the bar, a picture -- and not only the
   wallpaper's picture: for every cell, the frame and the layer it was last
   written in and what was beneath that layer then. A layer is one window,
   the bar or one menu, begun by `console layer`, so a window's own face is
   never what its own terminal is translucent over. Kept from the first
   translucent write on, against its own size, since a resize lands
   between two statements. */
/* Begin a layer: what is drawn next is over what was drawn before it. A
   name -- a window's own -- lets a later frame find its cells again: what
   was beneath them then is still beneath them when nothing under them has
   been drawn since, because whatever had changed would have been drawn
   (the owner's, 0.99.423: a see-through window over one its app had left
   alone that frame found nothing beneath and showed the wallpaper, and
   blinked between the two on every refresh of the window under it). */
void cn_layer(const char *name)
{
	unsigned h = 5381;

	cn_tly = ++cn_tlseq;
	if (!name || !*name) {
		cn_tlid = 0;
		return;
	}
	while (*name)
		h = h * 33 + (unsigned char)*name++;
	cn_tlid = h ? h : 1;
}

/* Forget what was beneath every cell of rows r to r + h, columns c to
   c + w -- every cell at all when h is 0: a window has moved from there or
   to there, or all of them have and a full frame is about to draw every
   one again. The name's hash may in principle meet another's; a window id
   is never reused and the names are short, and a meeting would cost one
   stale frame until the next full one, so it is left as it is. */
void cn_layerforget(int r, int c, int h, int w)
{
	int i, j;

	if (!cn_tl || !cn_tlr || !cn_tlc)
		return;
	if (h <= 0) {
		memset(cn_tl, 0, sizeof *cn_tl * (size_t)cn_tlr * (size_t)cn_tlc);
		return;
	}
	for (i = r < 0 ? 0 : r; i < r + h && i < cn_tlr; i++)
		for (j = c < 0 ? 0 : c; j < c + w && j < cn_tlc; j++)
			memset(&cn_tl[i * cn_tlc + j], 0, sizeof *cn_tl);
}

/* What a write to this cell lands on, noted for the next one: what the
   same layer found there if it wrote first this frame, what an earlier
   layer drew this frame, what was beneath it when this same named layer
   last drew it and nothing under it has been drawn since, or nothing --
   CN_TNONE, under which only the picture is. */
unsigned cn_tbelow(int row, int col, unsigned now)
{
	cn_tcell *t;
	unsigned b;

	/* The wallpaper paints behind the panes, and what it paints is not
	   anything to see through to: a glyph wallpaper has no picture, and
	   it never paints under a window at all -- so a menu over it must not
	   find it there either, or a window and a menu would show different
	   things over the same wallpaper. */
	if (!cn_tl || cn_behindon)
		return CN_TNONE;
	if (cn_tlr != cn_back.rows || cn_tlc != cn_back.cols) {
		free(cn_tl);
		cn_tlr = cn_back.rows;
		cn_tlc = cn_back.cols;
		cn_tl = xm(sizeof *cn_tl * (size_t)cn_tlr * (size_t)cn_tlc);
		memset(cn_tl, 0, sizeof *cn_tl * (size_t)cn_tlr * (size_t)cn_tlc);
	}
	if (row < 0 || row >= cn_tlr || col < 0 || col >= cn_tlc)
		return CN_TNONE;
	t = &cn_tl[row * cn_tlc + col];
	if (t->fr == cn_tfr && t->ly == cn_tly)
		b = t->un;
	else if (t->fr == cn_tfr)
		b = now;
	else if (cn_tlid && t->id == cn_tlid)
		b = t->un;
	else
		b = CN_TNONE;
	t->fr = cn_tfr;
	t->ly = cn_tly;
	t->id = cn_tlid;
	t->un = b;
	return b;
}

/* The background a translucent write takes, given what is beneath it:
   that colour, scaled, where a layer below drew one this frame; the
   picture's own colour at the cell, scaled, where nothing did or only the
   wallpaper's blank cells are there; and the fallback where there is no
   picture to be translucent over, or a pane's cell is the terminal's own
   default -- so the same app draws correctly over a glyph wallpaper, on a
   terminal that cannot place pixels, and in half blocks, with no branch
   of its own. A palette colour is a program's own and is left as it is. */
unsigned cn_bgtrans(int row, int col, unsigned b)
{
	unsigned pic;

	if (b != CN_TNONE && b != DP_DEFAULT)
		return cn_through(b);
	if (b == DP_DEFAULT && cn_inpane(row, col))
		return cn_transfb;
	if (!cn_imgcellat(row, col, &pic))
		return cn_transfb;
	return cn_through(pic);
}

/* The background a write gives a cell that had `old`, noting what it lands
   on whether or not the write is translucent. Never translucent while the
   wallpaper paints behind the panes: it is the thing a translucent window
   shows, not one itself, and its "no colour" fill made translucent comes
   out as the window's own face wherever no picture is known yet -- which
   right after a screen saver has cleared the pictures is everywhere, and
   was a display's whole desktop in Charcoal's face (Gitea #387). */
unsigned cn_bgfor(int row, int col, unsigned old)
{
	unsigned b = cn_tbelow(row, col, old);

	if (cn_behindon)
		return cn_bg;
	return cn_transon(cn_bg) ? cn_bgtrans(row, col, b) : cn_bg;
}

/* The background a cell is written with, which is its own except in the
   one case the terminal cannot tell from "no background at all": kitty
   decides whether a cell has one by comparing its *resolved* value with
   the window's own background colour, so a cell painted an explicit black
   on a black terminal is a cell a picture drawn under the text is let
   through -- an ncurses program in a window over a picture wallpaper was
   see-through where every window in a theme's own RGB was not (Gitea
   #215). One in the last channel is the whole substitution: the same
   colour to look at, and not the one the terminal is comparing against.
   Asked of every cell written, and of a translucent write's own computed
   colour as well: that is the picture's colour at the cell, scaled, so a
   black patch of a photograph under a shadow can land on exactly the
   terminal's background by arithmetic rather than by anybody's choice.
   The order is the cheap questions first -- a default background is the
   wallpaper's own and must stay let through, and resolving a colour is
   arithmetic where asking which pictures cover a cell is a walk. */
unsigned cn_opaque(int row, int col, unsigned bg)
{
	unsigned v;

	if (bg == DP_DEFAULT)
		return bg;
	v = cn_rgbof(bg);
	if (v != cn_termbg() || !cn_imgunderat(row, col))
		return bg;
	return DP_RGB | (v ^ 1);
}

/* How translucent the next writes are, and what it was before: a caller
   saves and restores around its own drawing, the way cn_behind is used. A
   negative percentage reads the current one without changing it, so asking
   never has a window where it is something else. */
int cn_translucent(int pct, unsigned fb)
{
	int was = cn_transpct;

	if (pct > 0 && !cn_tl) {
		cn_tl = xm(sizeof *cn_tl);
		cn_tlr = cn_tlc = 0;
	}
	if (pct >= 0) {
		cn_transpct = pct > 100 ? 100 : pct;
		cn_transfb = fb;
		cn_transmat = DP_DEFAULT;
	}
	return was;
}

/* What a translucent write lands on, and the colour it treats as none, for
   a writer that sets its own and puts these back. */
void cn_transget(unsigned *fb, unsigned *mat)
{
	*fb = cn_transfb;
	*mat = cn_transmat;
}

/* The colour a translucent write treats as no background, until the next
   cn_translucent. */
void cn_transmatch(unsigned bg)
{
	cn_transmat = bg;
}

/* Whether a write with this background takes the picture's colour. */
int cn_transon(unsigned bg)
{
	return cn_transpct && (bg == DP_DEFAULT ||
			       (cn_transmat != DP_DEFAULT && bg == cn_transmat));
}

/* What a half of a cell shows now, top or bottom, and whether that came
   from the cell's background: a half block -- a wallpaper drawn in half
   blocks is all of them -- shows one colour in each half, a full block its
   ink in both, and anything else its background in both. */
unsigned cn_halfof(const cn_cell *k, int top, int *isbg)
{
	unsigned f = k->fg, b = k->bg, t;

	if (k->attr & DP_REV) {
		t = f;
		f = b;
		b = t;
	}
	*isbg = 0;
	if (k->cp == 0x2588 || (k->cp == 0x2580 && top) ||
	    (k->cp == 0x2584 && !top))
		return f;
	*isbg = 1;
	return b;
}

/* One cell of a half-block shadow (Gitea #340): the half it falls on is
   darkened and the other shown as it was, as one half block. Only a cell
   with nothing to read comes here -- a blank, or a block a wallpaper drawn
   in half blocks is made of -- and a picture
   under the text shows through the other half, since a default background
   is left default: the darkened half is the picture's own colour, scaled,
   the way a whole-cell shadow on it is. */
void cn_darkhalf(cn_cell *k, int r, int c, int pct, int half)
{
	unsigned on, off, pic, v;
	int isbg, offbg;

	if (half > 2) {
		on = cn_halfof(k, 1, &isbg);
		if (on == DP_DEFAULT && isbg && cn_imgcellat(r, c, &pic))
			v = cn_dim1(pic, pct, 0);
		else
			v = cn_dim1(on, pct, isbg ? cn_defbg : cn_deffg);
		cn_split(r, c);
		cn_cellset(k, half == 3 ? 0x258F : 0x2594, 0, 0);
		k->w = 1;
		k->cont = 0;
		k->link = 0;
		k->fg = v;
		k->bg = on;
		k->attr = (v & DP_RGB) ? 0 : DP_DIM;
		return;
	}
	on = cn_halfof(k, half == 1, &isbg);
	off = cn_halfof(k, half != 1, &offbg);
	if (on == DP_DEFAULT && isbg && cn_imgcellat(r, c, &pic))
		v = cn_dim1(pic, pct, 0);
	else
		v = cn_dim1(on, pct, isbg ? cn_defbg : cn_deffg);
	if (off == DP_DEFAULT && !offbg)
		off = cn_deffg;
	cn_split(r, c);
	cn_cellset(k, half == 1 ? 0x2580 : 0x2584, 0, 0);
	k->w = 1;
	k->cont = 0;
	k->link = 0;
	k->fg = v;
	k->bg = off;
	k->attr = (v & DP_RGB) ? 0 : DP_DIM;
}

/* The same, and `once` makes it a shadow: a cell it has already darkened is
   left alone, and one it darkens is marked. Casting the same shadow on every
   frame then costs the first one and changes nothing after it, so nothing has
   to work out which frame is allowed to cast it -- and any ordinary write to
   the cell clears the mark, so the wallpaper painting underneath, or a window
   moving away, gets its shadow cast afresh. */
void cn_darken1(int row, int col, int h, int w, int pct, int once, int half)
{
	int r, c, g;
	unsigned pic;
	cn_cell *k;

	if (cn_fitq() != HIBR_OK)
		return;
	cn_wrote++;
	if (pct < 0)
		pct = 0;
	if (pct > 100)
		pct = 100;
	for (r = row; r < row + h; r++) {
		if (r < 0 || r >= cn_back.rows)
			continue;
		g = cn_gband(r);
		for (c = col; c < col + w; c++) {
			if (c < 0 || c >= cn_back.cols)
				continue;
			if (cn_skip(r, c) || (g && cn_ptopat(r, c)))
				continue;
			k = &cn_back.c[r * cn_back.cols + c];
			if (once && (k->attr & CN_SHADOWED))
				continue;
			/* Only where there is nothing to read: a half block
			   replaces the glyph, so a cell of a window -- where
			   even a space is part of what is written, the two
			   either side of a title -- or one holding text is
			   dimmed whole instead, as a shadow always was. What
			   a fill laid down is the wallpaper's pattern, not
			   text, and may go. */
			if (half && (k->cp == ' ' || !k->cp || k->cp == 0x258F ||
				     k->cp == 0x2594 || (k->attr & CN_FILLED) ||
				     (half < 3 && (k->cp == 0x2580 || k->cp == 0x2584 ||
						   k->cp == 0x2588))) &&
			    !k->ext && !k->cont && k->w <= 1 && !cn_inpane(r, c)) {
				cn_darkhalf(k, r, c, pct, half);
				if (once)
					k->attr |= CN_SHADOWED;
				continue;
			}
			k->fg = cn_dim1(k->fg, pct, cn_deffg);
			/* A cell left at the default colour means two
			   different things, and only one of them is
			   cn_defbg's. Over a picture drawn under the text it
			   means "let the wallpaper through here" -- the
			   wallpaper writes exactly such cells on purpose --
			   so darkening toward the theme's own face painted an
			   opaque near-black band over the photograph and took
			   the picture with it (Gitea #184). The picture's own
			   colour is what a shadow on it looks like. Anywhere
			   else, including a glyph wallpaper and a terminal's
			   plain uncoloured output, cn_defbg is still right. */
			if (k->bg == DP_DEFAULT && cn_imgcellat(r, c, &pic))
				k->bg = cn_dim1(pic, pct, 0);
			else
				k->bg = cn_dim1(k->bg, pct, cn_defbg);
			k->attr |= DP_DIM;
			if (once)
				k->attr |= CN_SHADOWED;
		}
	}
}

/* One colour of a faded cell: v, or what it stands for with none of its own,
   pct percent of the way to `to`. */
static unsigned cn_fade1(unsigned v, unsigned deflt, unsigned to, int pct)
{
	v = cn_dim1(v, 100, deflt);
	return (v & DP_RGB) ? cn_mix(v, to, pct) : v;
}

/* Fade what pane p shows pct percent towards colour `to`: every cell of its
   that no pane above it covers and no picture is drawn in, since a picture
   is not cells and its own would only frame it wrongly. A cell with no
   background of its own shows what is behind it -- the wallpaper's picture,
   or, on the pane's edge, whatever is past a rounded corner's curve -- and
   that is not the pane's to fade: only what is drawn in it is. A cell already faded
   is left as it is (CN_FADED), so this runs after a window is drawn, whole
   or in part, and costs what that drew. How many cells it faded. */
int cn_fade(cn_pane *p, int pct, unsigned to, int bright)
{
	size_t i, at = cn_panes.n;
	int r, c, n = 0, over, thru;
	cn_cell *k;

	if (to & DP_PAL)
		to = DP_RGB | cn_rgbof(to);
	if (p->fpct != pct || p->fto != to || p->fbright != bright) {
		p->fpct = pct;
		p->fto = to;
		p->fbright = bright;
		cn_wrote++;
	}
	if (pct <= 0 || cn_fitq() != HIBR_OK)
		return 0;
	for (i = 0; i < cn_panes.n; i++)
		if (cn_panes.p[i] == (void *)p)
			at = i;
	for (r = p->row; r < p->row + p->h; r++) {
		if (r < 0 || r >= cn_back.rows)
			continue;
		for (c = p->col; c < p->col + p->w; c++) {
			if (c < 0 || c >= cn_back.cols)
				continue;
			k = &cn_back.c[r * cn_back.cols + c];
			if (k->attr & CN_FADED)
				continue;
			for (over = 0, i = at + 1; !over && i < cn_panes.n; i++) {
				const cn_pane *q = (const cn_pane *)cn_panes.p[i];

				over = r >= q->row && r < q->row + q->h &&
				       c >= q->col && c < q->col + q->w;
			}
			if (over || cn_ptopat(r, c) || (cn_imgn() && cn_imgat(r, c)))
				continue;
			thru = k->bg == DP_DEFAULT &&
			       (r == p->row || r == p->row + p->h - 1 ||
				c == p->col || c == p->col + p->w - 1 ||
				(cn_imgn() && cn_imgunderat(r, c)));
			k->fg = cn_fade1(k->fg, cn_deffg, to, pct);
			if (!thru)
				k->bg = cn_opaque(r, c, cn_fade1(k->bg, cn_defbg,
								 to, pct));
			if (k->ul != DP_DEFAULT)
				k->ul = cn_fade1(k->ul, cn_deffg, to, pct);
			k->attr |= CN_FADED;
			n++;
		}
	}
	if (n)
		cn_wrote++;
	return n;
}

/* Mark a rectangle with a shadow the terminal draws (SGR 66), in colour ul:
   the cells keep what they hold, and any ordinary write clears it, so it can
   be cast on every frame as darken -s is. r0..c1 is the pane the rectangle
   is kept to; with none it is the screen, and what the wallpaper would skip
   is skipped. */
void cn_shadow(int row, int col, int h, int w, unsigned bits, unsigned ul,
	       int r0, int c0, int r1, int c1, int inpane)
{
	int r, c;
	cn_cell *k;

	if (cn_fitq() != HIBR_OK)
		return;
	cn_wrote++;
	for (r = row; r < row + h; r++) {
		if (r < 0 || r >= cn_back.rows || r < r0 || r > r1)
			continue;
		for (c = col; c < col + w; c++) {
			if (c < 0 || c >= cn_back.cols || c < c0 || c > c1)
				continue;
			if (!inpane && cn_skip(r, c))
				continue;
			k = &cn_back.c[r * cn_back.cols + c];
			k->attr = (k->attr & ~DP_SHADOW) | bits;
			k->ul = ul;
		}
	}
}

/* b laid over a at pct percent: a colour mixed toward another, not only
   darkened. Two RGB colours mix exactly; a palette colour cannot be, so
   whichever of the two is more than half of it stands. */
unsigned cn_mix(unsigned a, unsigned b, int pct)
{
	unsigned r, g, bl;

	if (pct <= 0)
		return a;
	if (pct >= 100)
		return b;
	if (!(a & DP_RGB) || !(b & DP_RGB))
		return pct >= 50 ? b : a;
	r = (((a >> 16) & 0xFF) * (100 - pct) + ((b >> 16) & 0xFF) * pct + 50) / 100;
	g = (((a >> 8) & 0xFF) * (100 - pct) + ((b >> 8) & 0xFF) * pct + 50) / 100;
	bl = ((a & 0xFF) * (100 - pct) + (b & 0xFF) * pct + 50) / 100;
	return DP_RGB | (r << 16) | (g << 8) | bl;
}

/* Tint a rectangle of the back buffer toward colour by pct percent, in
   place, over whatever is drawn there (Gitea #383): what is beneath stays
   readable, its text keeping its own colour, while its backgrounds -- and a
   block glyph's own colour, which is the cell's other half -- take the
   tint. The rubber band is this. Cells outside r0..r1, c0..c1 (a pane's
   visible rectangle, or the screen) are left alone. */
void cn_tint(int row, int col, int h, int w, unsigned colour, int pct, int r0,
	     int c0, int r1, int c1)
{
	int r, c, g;
	unsigned pic;
	cn_cell *k;

	if (cn_fitq() != HIBR_OK)
		return;
	cn_wrote++;
	for (r = row; r < row + h; r++) {
		if (r < 0 || r >= cn_back.rows || r < r0 || r > r1)
			continue;
		g = cn_gband(r);
		for (c = col; c < col + w; c++) {
			if (c < 0 || c >= cn_back.cols || c < c0 || c > c1)
				continue;
			if (cn_skip(r, c) || (g && cn_ptopat(r, c)))
				continue;
			k = &cn_back.c[r * cn_back.cols + c];
			if (k->bg == DP_DEFAULT && cn_imgcellat(r, c, &pic))
				k->bg = cn_mix(pic, colour, pct);
			else
				k->bg = cn_mix(k->bg == DP_DEFAULT ? cn_defbg :
					       k->bg, colour, pct);
			if (k->cp == 0x2580 || k->cp == 0x2584 ||
			    k->cp == 0x2588)
				k->fg = cn_mix(k->fg == DP_DEFAULT ? cn_deffg :
					       k->fg, colour, pct);
			k->attr &= ~DP_DIM;
		}
	}
}

/* Overwrite a cell that is half of a wide glyph, and its other half. */
void cn_split(int row, int col)
{
	cn_cell *c;

	if (row < 0 || row >= cn_back.rows || col < 0 || col >= cn_back.cols)
		return;
	c = &cn_back.c[row * cn_back.cols + col];
	if (c->cont && col > 0) {
		cn_cellset(c - 1, ' ', 0, 0);
		(c - 1)->w = 1;
	}
	if (c->w == 2 && col + 1 < cn_back.cols) {
		cn_cellset(c + 1, ' ', 0, 0);
		(c + 1)->w = 1;
		(c + 1)->cont = 0;
	}
}

/* Whether a codepoint is a control character: the terminal would act on it. */
int cn_ctl(unsigned cp)
{
	return cp < 0x20 || (cp >= 0x7f && cp < 0xa0);
}

/* A text with every control character left out, for inside a sequence of ours; the caller frees it. */
char *cn_plain(const char *t)
{
	size_t n = strlen(t), i = 0;
	unsigned cp;
	str o;
	int l;

	s_init(&o);
	while (i < n) {
		l = u8dec(t + i, n - i, &cp);
		if (!cn_ctl(cp))
			s_add(&o, t + i, (size_t)l);
		i += (size_t)l;
	}
	s_ch(&o, 0);
	return o.p;
}

/* Add a combining character, n bytes, to what a cell already holds. A control
   character has no width either and is left out: whose text this is, nobody
   knows, and sent on it would be the terminal's to act on. */
void cn_cellext(cn_cell *c, const char *t, size_t n)
{
	size_t o;
	unsigned cp;
	char *e;

	u8dec(t, n, &cp);
	if (cn_ctl(cp))
		return;
	if (!c->ext) {
		cn_cellset(c, c->cp, t, n);
		return;
	}
	o = strlen(c->ext);
	e = xm(o + n + 1);
	memcpy(e, c->ext, o);
	memcpy(e + o, t, n);
	e[o + n] = 0;
	free(c->ext);
	c->ext = e;
}

/* One glyph w columns wide, with its combining characters (ext, en bytes,
   or none), into the back buffer at row, col in the pen, as every write
   lays one; ok is 0 where the cell is not the writer's to write (off the
   grid, behind a pane while the wallpaper paints, or under a top pane, g
   saying the row crosses one). An app's own console with no terminal
   (cn_hl) keeps what the app asked for and leaves the background to the
   desktop, which alone knows what is beneath: the record's kept bit and
   translucency carry it there. A macro rather than a function because
   cn_put and cn_fill lay every cell of a frame through it: as a call it
   cost an 80x24 window drawn whole 575,000 more instructions a frame, and
   as this, with the split asked only of a wide glyph's halves, 130,000
   fewer than before it was shared. */
#ifndef CN_PUTG
#define CN_PUTG(R, C, CP, EXT, EN, W, G, OK)                               \
	do {                                                                   \
		cn_cell *pg_c;                                                 \
		unsigned pg_k = 0;                                             \
		(OK) = 0;                                                      \
		if ((R) < 0 || (R) >= cn_back.rows || (C) < 0 ||         \
		    (C) + (W) > cn_back.cols || cn_skip((R), (C)) ||     \
		    ((G) && (cn_ptopat((R), (C)) ||                        \
			     ((W) == 2 && cn_ptopat((R), (C) + 1)))))      \
			break;                                                 \
		(OK) = 1;                                                      \
		pg_c = &cn_back.c[(R) * cn_back.cols + (C)];               \
		if (pg_c->cont || pg_c->w == 2)                                \
			cn_split((R), (C));                                \
		if ((W) == 2 && (pg_c[1].cont || pg_c[1].w == 2))              \
			cn_split((R), (C) + 1);                            \
		if (cn_hl) {                                                   \
			if (cn_bg != CN_KEEPBG)                                \
				pg_c->bg = cn_bg;                              \
			else if (pg_c->cp == CN_NONE) {                        \
				pg_c->bg = cn_kfb;                             \
				pg_k = CN_KEPT;                                \
			} else                                                 \
				pg_k = pg_c->attr & CN_KEPT;                   \
		} else if (cn_bg != CN_KEEPBG)                                 \
			pg_c->bg = cn_opaque((R), (C),                     \
					     cn_bgfor((R), (C), pg_c->bg)); \
		else if (pg_c->bg == DP_DEFAULT)                               \
			pg_c->bg = cn_kfb;                                     \
		if (EXT)                                                       \
			cn_cellset(pg_c, (CP), (EXT), (EN));                   \
		else {                                                         \
			if (pg_c->ext) {                                       \
				free(pg_c->ext);                               \
				pg_c->ext = 0;                                 \
			}                                                      \
			pg_c->cp = (CP);                                       \
		}                                                              \
		pg_c->w = (unsigned char)(W);                                  \
		pg_c->cont = 0;                                                \
		pg_c->fg = cn_fg;                                              \
		pg_c->attr = cn_penat | pg_k | cn_hlts;                        \
		pg_c->ul = cn_ul;                                              \
		pg_c->link = cn_plink;                                         \
		pg_c->face = (unsigned char)cn_pface;                          \
		if ((W) == 2) {                                                \
			cn_tbelow((R), (C) + 1, pg_c[1].bg);               \
			cn_cellset(pg_c + 1, 0, 0, 0);                         \
			pg_c[1].w = 0;                                         \
			pg_c[1].cont = 1;                                      \
			pg_c[1].fg = cn_fg;                                    \
			pg_c[1].bg = pg_c->bg;                                 \
			pg_c[1].attr = pg_c->attr;                             \
			pg_c[1].ul = cn_ul;                                    \
			pg_c[1].link = cn_plink;                               \
			pg_c[1].face = pg_c->face;                             \
		}                                                              \
	} while (0)
#endif

/* CN_PUTG as a function, for a writer outside this file: 1 when written. */
int cn_putg(int row, int col, unsigned cp, const char *ext, size_t en, int w,
	    int g)
{
	int ok;

	CN_PUTG(row, col, cp, ext, en, w, g, ok);
	return ok;
}

/* Write text into the back buffer, returning the columns it advanced. */
int cn_put(int row, int col, const char *t)
{
	size_t n, i = 0;
	int start = col, w, l, g, ok;
	unsigned cp;

	if (cn_fitq() != HIBR_OK || !t)
		return 0;
	cn_wrote++;
	n = strlen(t);
	g = cn_gband(row);
	while (i < n) {
		l = u8dec(t + i, n - i, &cp);
		w = u8w(cp);
		if (w == 0) {
			if (col > start && row >= 0 && row < cn_back.rows)
				cn_cellext(&cn_back.c[row * cn_back.cols + col - 1],
					   t + i, (size_t)l);
			i += (size_t)l;
			continue;
		}
		CN_PUTG(row, col, cp, 0, 0, w, g, ok);
		col += w;
		i += (size_t)l;
	}
	(void)ok;
	return col - start;
}

/* Repeat one character over a rectangle.

   The glyph is decoded once rather than once a cell. Through cn_put every
   cell paid a strlen, a u8dec and a u8w to learn again what the one before
   it had already said, and a wallpaper is 16,472 cells: that fill was 1.6 ms
   of a 6.7 ms frame, and every window's own face is another fill. The fast
   path takes only a single codepoint one column wide -- a space, or one of
   the wallpaper glyphs -- and writes exactly the cell cn_put would have,
   cn_split and the freed combining characters included. Anything else, a
   wide glyph or a string, still goes through cn_put. */
void cn_fill(int row, int col, int h, int w, const char *t)
{
	int r, c, adv, l, gw, g, ok;
	unsigned cp;

	if (!t || !*t)
		t = " ";
	if (cn_fitq() != HIBR_OK)
		return;
	cn_wrote++;
	l = u8dec(t, strlen(t), &cp);
	gw = u8w(cp);
	if (gw == 1 && t[l] == 0) {
		for (r = row; r < row + h; r++) {
			if (r < 0 || r >= cn_back.rows)
				continue;
			g = cn_gband(r);
			for (c = col; c < col + w; c++) {
				CN_PUTG(r, c, cp, 0, 0, 1, g, ok);
				if (ok)
					cn_back.c[r * cn_back.cols + c].attr |=
						CN_FILLED;
			}
		}
		return;
	}
	for (r = row; r < row + h; r++)
		for (c = col; c < col + w;) {
			adv = cn_put(r, c, t);
			c += adv > 0 ? adv : 1;
		}
}

/* Place the cursor, and say whether it should be seen. */
void cn_cursor(int row, int col, int vis)
{
	cn_crow = row;
	cn_ccol = col;
	cn_cvis = vis;
}

/* Append the escape sequence for one colour, as many colours as the
   terminal takes. */
void cn_sgrcol(str *b, unsigned v, int bgp)
{
	gx_sgrcol(b, v, bgp, cn_depth());
}

/* Append the escape sequence that sets a whole pen (gfxask's gx_sgr). */
void cn_sgr(str *b, unsigned fg, unsigned bg, unsigned at, unsigned ul)
{
	gx_sgr(b, fg, bg, at, ul, cn_depth());
}

/* The escape that moves the terminal's pen from what it is to this one,
   through gfxask's gx_sgrto: only the colour that changed when the
   attributes are the same. */
int cn_sgrto(str *b, unsigned fg, unsigned bg, unsigned at, unsigned ul)
{
	return gx_sgrto(b, fg, bg, at, ul, cn_lset, cn_lfg, cn_lbg, cn_lat, cn_lul,
		 cn_depth());
}

/* One control sequence with a count, left out when it is 1. */
void cn_csin(str *b, long n, char f)
{
	gx_csin(b, n, f);
}

/* Append the cheapest cursor move from cr,cc to row,col: gfxask's gx_mvto
   (Gitea #353). */
void cn_goto(str *b, int row, int col, int cr, int cc)
{
	gx_mvto(b, cr, cc, row, col, cn_back.cols);
}

/* Whether a cell is a blank an erase can stand for: a space alone in its
   cell, no link, and no attribute a blank shows. */
int cn_blankok(const cn_cell *k)
{
	return (k->cp == ' ' || k->cp == 0) && !k->ext && k->w <= 1 &&
	       !k->cont && !k->link &&
	       !(k->attr & (DP_REV | DP_UNDER | DP_STRIKE | DP_FRAME | DP_SHKIND));
}

/* True when two cells would draw identically. */
int cn_same(const cn_cell *a, const cn_cell *b)
{
	if (a->cp != b->cp || a->fg != b->fg || a->bg != b->bg || a->ul != b->ul ||
	    (a->attr & ~CN_MARKS) != (b->attr & ~CN_MARKS) ||
	    a->w != b->w || a->cont != b->cont || a->link != b->link ||
	    a->face != b->face)
		return 0;
	if (!a->ext && !b->ext)
		return 1;
	if (!a->ext || !b->ext)
		return 0;
	return !strcmp(a->ext, b->ext);
}

/* True when a changed cell is close enough that moving costs more than drawing. */
int cn_near(int r, int c)
{
	int k;

	for (k = c; k < c + 3 && k < cn_back.cols; k++)
		if (!cn_same(&cn_back.c[r * cn_back.cols + k],
			      &cn_front.c[r * cn_front.cols + k]))
			return 1;
	return 0;
}

/* Every byte the flushes have sent the terminal, for `console sent` (Gitea
   #353): what a leaner encoder is judged by. */
long long cn_sent;
int cn_bce;
int cn_rep = -1;
gx_tcap cn_tc = { -1, -1, -1, -1, -1, -1, 0 };
static int cn_dep;

/* What the terminal answered by XTGETTCAP, kept, and the colour depth
   worked out again from it. */
void cn_gottcap(gx_tcap *tc)
{
	/* A yes to faces is kept once heard: inside hold every display
	   answers a question passed on to them, and one that does not select
	   faces must not take them from one that does -- hold sends a face to
	   no display that did not say it. A list replaces the one before, and
	   the slots bound for it go with it. */
	if (tc->fnt == 1 || (tc->fnt == 0 && cn_tc.fnt != 1))
		cn_tc.fnt = tc->fnt;
	if (tc->fnts && (!cn_tc.fnts || strcmp(cn_tc.fnts, tc->fnts))) {
		free(cn_tc.fnts);
		cn_tc.fnts = tc->fnts;
		tc->fnts = 0;
		lg(HIBR_LDBG, "console: the terminal's faces are %s", cn_tc.fnts);
		cn_inval();
	}
	if (tc->bce >= 0)
		cn_bce = tc->bce;
	if (tc->rep >= 0)
		cn_rep = tc->rep;
	if (tc->rgb >= 0)
		cn_tc.rgb = tc->rgb;
	if (tc->colors >= 0)
		cn_tc.colors = tc->colors;
	cn_dep = 0;
	lg(HIBR_LDBG, "console: the terminal says bce %d rep %d rgb %d colors %ld",
	   cn_bce, cn_rep, cn_tc.rgb, cn_tc.colors);
}

/* How many colours to send (Gitea #353). hibr's own emulator takes 24-bit,
   whatever TERM says in a held session -- which is the session's own,
   frozen when it began -- since hold steps each display down itself. */
static int cn_fdep;

/* Send this many colours whatever the terminal said, 0 to go back to what
   it said: Control Panel's Colours row. Every cell is sent again, since a
   colour already on the screen was sent at the old depth. */
void cn_forcedep(int v)
{
	cn_fdep = v;
	cn_dep = 0;
	cn_inval();
}

int cn_depth(void)
{
	if (cn_fdep)
		return cn_fdep;
	if (cn_hterm)
		return 24;
	if (!cn_dep)
		cn_dep = gx_depth(&cn_tc);
	return cn_dep;
}

/* A pane moved, was made or dropped: the map is stale. */
void cn_owninval(void)
{
	cn_ownok = 0;
	cn_tok = 0;
}

/* Whether a row is one a top pane spans: asked once a row, never once a
   cell, so a row outside the band -- every row but the bar's -- costs the
   writers nothing per cell. Asking per cell measured 2 ns a cell, about
   35 us a frame at 232x71, against a 0.7 ms frame budget. */
int cn_gband(int row)
{
	if (!cn_tok)
		cn_tband();
	return row >= cn_ttop && row < cn_tbot;
}

/* Make the map describe the panes as they are now. */
static void cn_ownsync(void)
{
	size_t i;
	int r, c, n = cn_back.rows * cn_back.cols;
	cn_pane *p;

	if (cn_ownok && cn_ownr == cn_back.rows && cn_ownc == cn_back.cols)
		return;
	free(cn_own);
	cn_own = xm((size_t)n);
	memset(cn_own, 0, (size_t)n);
	cn_ownr = cn_back.rows;
	cn_ownc = cn_back.cols;
	for (i = 0; i < cn_panes.n; i++) {
		p = (cn_pane *)cn_panes.p[i];
		for (r = p->row; r < p->row + p->h; r++) {
			if (r < 0 || r >= cn_back.rows)
				continue;
			for (c = p->col; c < p->col + p->w; c++) {
				if (c < 0 || c >= cn_back.cols)
					continue;
				cn_own[r * cn_back.cols + c] = 1;
			}
		}
	}
	cn_ownok = 1;
}

/* Whether a pane covers this cell, whether or not anything is skipping it. */
int cn_inpane(int row, int col)
{
	cn_ownsync();
	if (row < 0 || row >= cn_ownr || col < 0 || col >= cn_ownc)
		return 0;
	return cn_own[row * cn_ownc + col];
}

/* Whether this cell belongs to a pane and is being skipped. */
static int cn_skip(int row, int col)
{
	if (!cn_behindon || !cn_own)
		return 0;
	/* Against the map's own size. A cell the map does not cover is one
	   the screen has only just grown into, which no pane owns yet, so it
	   is painted rather than skipped. */
	if (row < 0 || row >= cn_ownr || col < 0 || col >= cn_ownc)
		return 0;
	return cn_own[row * cn_ownc + col];
}

/* Paint behind the panes, or stop doing so, answering how it was before --
   so a caller that must not skip, like a write through a pane, can put it
   back exactly as it found it. */
int cn_behind(int on)
{
	int was = cn_behindon;

	if (on) {
		if (cn_fitq() != HIBR_OK)
			return was;
		cn_ownsync();
	}
	cn_behindon = on;
	return was;
}

/* A rectangle drawn over the screen at flush and never into it: the outline
   a window is moved or resized by (`console outline`). Kept out of the back
   grid, so the cells it covers keep what is really there, and the cells it
   leaves differ from the front grid and paint themselves again -- nothing
   has to erase it, and nothing has to be redrawn for it to move. */
cn_ol cn_olay;

/* The outline's title, one cell a character: a glyph wider than a cell is
   drawn as a question mark rather than shifting the edge after it. */
void cn_oltitle(const char *t)
{
	size_t n = strlen(t), i = 0;
	unsigned cp;
	int l;

	free(cn_olay.tt);
	cn_olay.tt = xm((n + 1) * sizeof(unsigned));
	cn_olay.tn = 0;
	while (i < n && (l = u8dec(t + i, n - i, &cp)) > 0) {
		cn_olay.tt[cn_olay.tn++] = u8w(cp) == 1 ? cp : '?';
		i += (size_t)l;
	}
}

/* One glyph of the outline, from its UTF-8; a plus for one that is not. */
unsigned cn_olglyph(const char *t)
{
	unsigned cp;

	if (u8dec(t, strlen(t), &cp) < 1 || !cp)
		return '+';
	return cp;
}

/* The outline's glyph at a cell, or 0 where the outline is not. */
unsigned cn_olat(int r, int c)
{
	int r1 = cn_olay.r + cn_olay.h - 1, c1 = cn_olay.c + cn_olay.w - 1;

	if (r < cn_olay.r || r > r1 || c < cn_olay.c || c > c1)
		return 0;
	if (r == cn_olay.r) {
		if (c == cn_olay.c)
			return cn_olay.tl;
		if (c == c1)
			return cn_olay.tr;
		/* The title, a space either side, where the window's own
		   title bar has it -- so what is being moved still says
		   which window it is. */
		if (cn_olay.tn && c >= cn_olay.c + 1 && c < c1 - 1 &&
		    c <= cn_olay.c + 2 + cn_olay.tn) {
			int i = c - cn_olay.c - 2;
			if (i < 0 || i == cn_olay.tn)
				return ' ';
			return cn_olay.tt[i];
		}
		return cn_olay.hz;
	}
	if (r == r1)
		return c == cn_olay.c ? cn_olay.bl : c == c1 ? cn_olay.br :
		       cn_olay.hz;
	if (c == cn_olay.c || c == c1)
		return cn_olay.vt;
	return 0;
}

/* Bring the terminal's pen to a cell's, and its face too unless only an
   erase follows, which draws in no face. The reset form of the pen puts the
   face back to the primary on the terminal, so it is put back here too. */
void cn_pento(str *b, const cn_cell *e, int face)
{
	unsigned f;

	if (!cn_lset || e->fg != cn_lfg || e->bg != cn_lbg || e->ul != cn_lul ||
	    (e->attr & ~CN_MARKS) != cn_lat) {
		if (cn_sgrto(b, e->fg, e->bg, e->attr & ~CN_MARKS, e->ul))
			cn_lface = 0;
		cn_lfg = e->fg;
		cn_lbg = e->bg;
		cn_lat = e->attr & ~CN_MARKS;
		cn_lul = e->ul;
		cn_lset = 1;
	}
	if (!face)
		return;
	f = e->face && cn_fs.on && gx_facein(cn_tc.fnts, e->face) ? e->face : 0;
	gx_faceto(b, &cn_fs, f, &cn_lface);
}

/* How many cells the diff skips at once when they are alike to the byte. */
#ifndef CN_RUN
#define CN_RUN 8
#endif

/* Send only the cells that changed, and return how many bytes that took. */
long cn_flush(void)
{
	int r, c, cr = -9, cc = -9;
	long n;
	str b;
	cn_cell *bk, *ft, *e, oc;
	unsigned g;

	if (cn_hl)
		return cw_flush();
	if (!cn_on)
		return 0;
	if (cn_fit() != HIBR_OK)
		return 0;
	cn_askmaybe();
	/* Colours already on the screen were sent at the depth in force then,
	   and an answer arriving later can change it -- a held program guesses
	   from the session's own TERM until hibr's emulator has said what it
	   is -- so a change of depth sends every cell again (Gitea #353). */
	{
		static int lastdep;
		int d = cn_depth();

		if (lastdep && d != lastdep)
			cn_inval();
		lastdep = d;
	}
	/* Translucency lasts for the drawing, not for ever: a frame ends
	   here, so an app that sets it and never says otherwise cannot leak
	   it into whatever is drawn next. Each caller still turns it off
	   after its own drawing -- this is the guard that makes forgetting
	   impossible rather than merely unlikely, which is the difference
	   between a rule and a list nobody maintains. */
	cn_translucent(0, DP_DEFAULT);
	cn_iconpen(0);
	cn_tfr++;
	cn_fs.on = cn_tc.fnt == 1;
	/* A picture whose cells have been drawn through since it was placed is
	   gone: dropping it here, before the diff, is what makes those cells
	   paint again. */
	/* The same frame flushed twice asks nothing about what is still
	   wanted, so it must retire nothing: shot.hibr's own `dt_draw;
	   console flush` was dropping the under-text wallpaper and taking the
	   screenshot without it (Gitea #118). */
	cn_imgcheck(cn_wrote == cn_wflush);
	cn_wflush = cn_wrote;
	s_init(&b);
	/* The frame is one synchronized update (mode 2026): a terminal that
	   knows it presents everything below at once, pictures and cursor
	   included, so a drag cannot tear however the bytes are split on the
	   way; one that does not ignores the pair. Taken back off below when
	   nothing follows it, so an empty flush still costs nothing (Gitea
	   #338). */
	s_cat(&b, CN_SYNCH);
	/* What a resize owes: the screen set up again, cleared, inside this
	   frame rather than on its own ahead of it. */
	if (cn_reenter) {
		cn_enterseq(&b);
		cn_reenter = 0;
	}
	/* A restart's pictures, kept for this frame: deleted inside it, ahead
	   of everything drawn again, so the terminal shows the old until the
	   new is whole (Gitea #559). */
	if (cn_wipedue())
		kt_delall(&b);
	/* Then the deletes those drops owe the terminal, for a protocol that
	   keeps a picture rather than painting it: they go before the diff, so
	   the text that was underneath is painted in the same frame. */
	cn_imgdels(&b);
	/* The copies a moved pane made, before the diff and in the order they
	   were made, since each was applied to the front buffer as it came. */
	if (cn_copn) {
		size_t q;

		for (q = 0; q + 6 <= cn_copn; q += 6) {
			s_cat(&b, "\033[");
			s_num(&b, (long)cn_cops[q] + 1);
			s_ch(&b, ';');
			s_num(&b, (long)cn_cops[q + 1] + 1);
			s_ch(&b, ';');
			s_num(&b, (long)(cn_cops[q] + cn_cops[q + 2]));
			s_ch(&b, ';');
			s_num(&b, (long)(cn_cops[q + 1] + cn_cops[q + 3]));
			s_cat(&b, ";1;");
			s_num(&b, (long)cn_cops[q + 4] + 1);
			s_ch(&b, ';');
			s_num(&b, (long)cn_cops[q + 5] + 1);
			s_cat(&b, ";1$v");
		}
		cn_copn = 0;
	}
	/* A picture text is drawn over goes out first, so the text lands on
	   top of it; the pen and the cursor are then unknown. */
	if (cn_imgn() && cn_imgsend(&b, 1)) {
		cn_lset = 0;
		cr = -9;
		cc = -9;
	}
	for (r = 0; r < cn_back.rows; r++) {
		/* A row the same to the byte draws nothing: most of a frame's
		   rows, asked once rather than a cell at a time. The two grids
		   never share combining text, so bytes alike are cells alike;
		   bytes that differ only where nothing shows are asked cell by
		   cell as before. Not under the outline, which draws over cells
		   that have not changed. */
		if (!cn_olay.on && cn_front.cols == cn_back.cols &&
		    !memcmp(&cn_back.c[r * cn_back.cols],
			    &cn_front.c[r * cn_front.cols],
			    (size_t)cn_back.cols * sizeof *cn_back.c))
			continue;
		for (c = 0; c < cn_back.cols; c++) {
			bk = &cn_back.c[r * cn_back.cols + c];
			ft = &cn_front.c[r * cn_front.cols + c];
			/* A run of cells alike to the byte draws nothing: a
			   scrolled band is unlike its copy only at its edges,
			   and was asked about a cell at a time. Not where the
			   cursor is, whose neighbours may be drawn through to
			   save a move. */
			if (!cn_olay.on && c + CN_RUN <= cn_back.cols &&
			    !(cr == r && cc == c) &&
			    !memcmp(bk, ft, CN_RUN * sizeof *bk)) {
				c += CN_RUN - 1;
				continue;
			}
			e = bk;
			/* Under the outline: its glyph in its colour, on the
			   terminal's own background -- so a picture under the
			   text shows through it, and a run of outline cells is
			   one pen and three bytes a cell, where each taking its
			   cell's own background cost a colour change apiece. A
			   wide glyph half under it gives up its other half as a
			   blank. */
			if (cn_olay.on) {
				g = cn_olat(r, c);
				if (g || (bk->w == 2 && cn_olat(r, c + 1))) {
					oc = *bk;
					oc.cp = g ? g : ' ';
					oc.ext = 0;
					oc.w = 1;
					oc.cont = 0;
					oc.link = 0;
					oc.face = 0;
					if (g) {
						oc.fg = cn_olay.fg;
						oc.bg = DP_DEFAULT;
						oc.attr = 0;
						oc.ul = DP_DEFAULT;
					}
					e = &oc;
				}
			}
			if (e->cont)
				continue;
			/* Alike but for a bit never sent -- a fill's mark --
			   the front takes it, or the row stays unlike the back
			   to the byte and is walked cell by cell every frame:
			   about 35 rows a frame of an idle desktop were. Asked
			   before the pictures, which cost a walk of every
			   region a cell, since a cell alike is skipped either
			   way. */
			if ((CN_SAMEQ(e, ft) || cn_same(e, ft)) &&
			    !(cr == r && cc == c && cn_near(r, c))) {
				if (e == bk)
					ft->attr = bk->attr;
				continue;
			}
			/* Inside a picture: the cells belong to it, and the
			   front grid is left not knowing them, so the text
			   underneath paints the moment the picture goes. */
			if (cn_imgn() && cn_imgat(r, c))
				continue;
			/* A run of blank cells in one pen as one erase (Gitea
			   #353): to the end of the row, or CN_ECHMIN or more
			   inside it, only where the erase gives the same colour
			   -- a blank with none of its own anywhere, any blank on
			   a terminal that paints the pen's background. The
			   cursor stays where the erase began. */
			if (e == bk && !cn_olay.on && cn_blankok(bk) &&
			    (bk->bg == DP_DEFAULT || cn_bce)) {
				int k = 1, end, i2;

				while (c + k < cn_back.cols &&
				       cn_blankok(bk + k) &&
				       bk[k].fg == bk->fg && bk[k].bg == bk->bg &&
				       bk[k].ul == bk->ul &&
				       (bk[k].attr & ~CN_MARKS) ==
					       (bk->attr & ~CN_MARKS) &&
				       !(cn_imgn() && cn_imgat(r, c + k)))
					k++;
				end = c + k == cn_back.cols;
				if ((end && k >= 2) || k >= CN_ECHMIN) {
					cn_goto(&b, r, c, cr, cc);
					cn_pento(&b, bk, 0);
					if (cn_llink) {
						s_cat(&b, "\033]8;;\a");
						cn_llink = 0;
					}
					if (end)
						s_cat(&b, "\033[K");
					else
						cn_csin(&b, k, 'X');
					for (i2 = 0; i2 < k; i2++) {
						cn_cellset(ft + i2, ' ', 0, 0);
						ft[i2].fg = bk[i2].fg;
						ft[i2].bg = bk[i2].bg;
						ft[i2].attr = bk[i2].attr;
						ft[i2].ul = bk[i2].ul;
						ft[i2].link = 0;
						ft[i2].w = 1;
						ft[i2].cont = 0;
						ft[i2].face = bk[i2].face;
					}
					cr = r;
					cc = c;
					c += k - 1;
					continue;
				}
			}
			cn_goto(&b, r, c, cr, cc);
			cn_pento(&b, e, 1);
			if (e->link != cn_llink) {
				s_cat(&b, "\033]8;;");
				if (e->link && (int)e->link <= cn_lkn)
					s_cat(&b, cn_lk[e->link - 1]);
				s_ch(&b, 7);
				cn_llink = e->link;
			}
			u8put(&b, e->cp ? e->cp : ' ');
			if (e->ext)
				s_cat(&b, e->ext);
			cr = r;
			cc = c + (e->w ? e->w : 1);
			cn_cellset(ft, e->cp, e->ext,
				   e->ext ? strlen(e->ext) : 0);
			ft->fg = e->fg;
			ft->bg = e->bg;
			ft->attr = e->attr;
			ft->ul = e->ul;
			ft->link = e->link;
			ft->w = e->w;
			ft->cont = e->cont;
			ft->face = e->face;
			if (e->w == 2 && c + 1 < cn_back.cols) {
				cn_cell *b2 = bk + 1, *f2 = ft + 1;
				cn_cellset(f2, b2->cp, 0, 0);
				f2->w = b2->w;
				f2->cont = b2->cont;
				f2->fg = b2->fg;
				f2->bg = b2->bg;
				f2->attr = b2->attr;
				f2->ul = b2->ul;
				f2->link = b2->link;
				f2->face = b2->face;
			}
			/* The same glyph in the same pen right after it, on a
			   terminal that repeats one (REP, Gitea #353): the count
			   instead of the glyphs, when that is shorter. */
			if (cn_rep == 1 && e == bk && !cn_olay.on && !e->ext &&
			    e->w <= 1) {
				int k = 0, i2, gl = !e->cp || e->cp < 0x80 ? 1 :
						    e->cp < 0x800 ? 2 :
						    e->cp < 0x10000 ? 3 : 4;
				str rp;

				while (c + 1 + k < cn_back.cols) {
					cn_cell *n2 = bk + 1 + k;

					if (n2->cp != e->cp || n2->ext || n2->w > 1 ||
					    n2->cont || n2->fg != e->fg ||
					    n2->bg != e->bg || n2->link != e->link ||
					    n2->ul != e->ul || n2->face != e->face ||
					    (n2->attr & ~CN_MARKS) !=
						    (e->attr & ~CN_MARKS) ||
					    (cn_imgn() && cn_imgat(r, c + 1 + k)))
						break;
					k++;
				}
				s_init(&rp);
				if (k > 0)
					cn_csin(&rp, k, 'b');
				if (k > 0 && rp.n < (size_t)(k * gl)) {
					s_add(&b, rp.p, rp.n);
					for (i2 = 1; i2 <= k; i2++) {
						cn_cellset(ft + i2, e->cp, 0, 0);
						ft[i2].fg = bk[i2].fg;
						ft[i2].bg = bk[i2].bg;
						ft[i2].attr = bk[i2].attr;
						ft[i2].ul = bk[i2].ul;
						ft[i2].link = bk[i2].link;
						ft[i2].w = bk[i2].w;
						ft[i2].cont = 0;
						ft[i2].face = bk[i2].face;
					}
					cc = c + 1 + k;
					c += k;
				}
				s_free(&rp);
			}
		}
	}
	if (cn_llink) {
		s_cat(&b, "\033]8;;\a");
		cn_llink = 0;
	}
	/* The pictures last, so nothing the diff writes lands on top of one;
	   each moves the cursor itself, so the pen and position are forgotten
	   and the cursor below is placed outright. */
	if (cn_imgn() && cn_imgsend(&b, 0)) {
		cr = -9;
		cc = -9;
		cn_lset = 0;
	}
	/* And over a faded window's pictures, its tint (tint.c). */
	if (cn_tintdo(&b)) {
		cr = -9;
		cc = -9;
		cn_lset = 0;
	}
	/* And only now the deletes owed by whatever those replaced: the new
	   placement is already on the wire, so there is no instant with
	   nothing in the rectangle. Before the diff is where an *ordinary*
	   delete belongs -- the text underneath has to paint in the same
	   frame -- and it is the wrong place for this one (Gitea #199). */
	cn_imgdlate(&b);
	/* The cursor is placed outright after any drawing, which moves the
	   terminal's own; with nothing drawn and it shown where it was left,
	   it is still there, and placing it again made every empty flush of a
	   window with a cursor seven bytes -- twenty-three in the pair. */
	if (cn_cvis) {
		if (b.n > sizeof CN_SYNCH - 1 || cn_lvis != 1 ||
		    cn_lcr != cn_crow || cn_lcc != cn_ccol) {
			cn_goto(&b, cn_crow, cn_ccol, cr, cc);
			if (cn_lvis != 1)
				s_cat(&b, "\033[?25h");
		}
		cn_lvis = 1;
		cn_lcr = cn_crow;
		cn_lcc = cn_ccol;
	} else if (cn_lvis != 0) {
		s_cat(&b, "\033[?25l");
		cn_lvis = 0;
	}
	if (b.n == sizeof CN_SYNCH - 1)
		b.n = 0;
	else
		s_cat(&b, CN_SYNCL);
	n = (long)b.n;
	cn_sent += (long long)b.n;
	if (b.n)
		cn_wr(cn_fd, b.p, b.n);
	s_free(&b);
	lg(HIBR_LDBG, "screen flush wrote %ld bytes", n);
	return n;
}
