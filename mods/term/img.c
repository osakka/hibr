/* img -- the pictures a program put on this terminal, kept rather than
 * dropped.
 *
 * The emulator draws cells, and a bitmap is not cells: every sixel and every
 * kitty escape used to be consumed and thrown away, which is exactly right
 * for a terminal *window* (nothing in the desktop can render one inside a
 * window) and exactly wrong for `hold`, which re-serialises this grid onto
 * somebody's real terminal. There, a picture the program sent and the
 * emulator dropped is a picture nobody ever sees -- the OSC 52 trap again
 * (Gitea #103): an emulator that redraws loses what it does not draw.
 *
 * So a picture is kept as a region: where it starts, how many cells it
 * covers, and the escapes exactly as they came. Whatever re-serialises this
 * grid re-emits each one after its own frame, at the region's own corner. A
 * region goes when anything writes a cell inside it, when the screen is
 * cleared, scrolled or reset, or -- for the kitty protocol, where a picture
 * is an object with an id -- when the program deletes it.
 *
 * The cell size is the one thing this cannot work out for itself: a sixel
 * says how many *pixels* it covers, and only whoever owns the real terminal
 * knows what a cell measures there. Without it a sixel is not kept at all,
 * which is honest: it could not be placed.
 */
#include "tm.h"
#include <stdlib.h>
#include <string.h>

unsigned long tm_imgser;

/* Forget one region. */
void tm_imgdrop(tm_t *t, int i)
{
	if (i < 0 || i >= t->imgn)
		return;
	s_free(&t->img[i].data);
	t->img[i] = t->img[t->imgn - 1];
	t->imgn--;
	t->imgen++;
}

/* Forget all of them: the screen was cleared, the buffer switched, the
   terminal resized or reset. */
void tm_imgclear(tm_t *t)
{
	while (t->imgn)
		tm_imgdrop(t, t->imgn - 1);
}

/* The screen was cleared, by a program drawing it afresh as much as by one
   done with it. A picture by descriptor keeps its image and loses its place,
   as d=i does it: taken for gone it was deleted on every display, and Blit
   ends the input route of a deleted image for good, a game's mouse with it
   (hibr #750). Its program deletes it when it is done; any other goes. */
void tm_imgunplace(tm_t *t)
{
	int i = 0;

	while (i < t->imgn) {
		if (!tm_imgisplace(t->img[i].data.p, t->img[i].data.n)) {
			tm_imgdrop(t, i);
			continue;
		}
		t->img[i].rows = 0;
		t->img[i].cols = 0;
		t->imgen++;
		i++;
	}
}

/* Drop whatever covers this cell, because something has just been drawn
   through it -- unless the picture asked for the text to be over it.
 *
 * A region placed with the kitty protocol's z=-1 is a wallpaper: text on top
 * of it is the whole point, so a cell written inside it says nothing about
 * whether it is still wanted (Gitea #165). Dropping one here is what made a
 * held desktop's picture wallpaper a black rectangle -- the console sends
 * such a picture *once* and then only marks it still wanted, so there was no
 * second transmission to recover from, and `hold` had nothing kept to
 * re-emit. Its lifetime is the console's own: the explicit a=d that
 * `cn_imgowe` queues when the caller stops placing it, and a clear, scroll,
 * resize or reset, all of which still drop it below.
 */
void tm_imghit(tm_t *t, int r, int c)
{
	int i = 0;

	while (i < t->imgn) {
		tm_img *m = &t->img[i];

		if (!m->under &&
		    r >= m->r && r < m->r + m->rows &&
		    c >= m->c && c < m->c + m->cols) {
			lg(HIBR_LDBG, "terminal %d: picture at %d,%d drawn "
				      "through", t->id, m->r, m->c);
			tm_imgdrop(t, i);
			continue;
		}
		i++;
	}
}

/* Drop whatever owns a cell of rows r0..r1, columns c0..c1, because they
   have been erased; a picture under the text stays, as tm_imghit leaves
   it for a write. */
void tm_imgarea(tm_t *t, int r0, int c0, int r1, int c1)
{
	int i = 0;

	while (i < t->imgn) {
		tm_img *m = &t->img[i];

		if (!m->under && m->r <= r1 && r0 < m->r + m->rows &&
		    m->c <= c1 && c0 < m->c + m->cols) {
			lg(HIBR_LDBG, "terminal %d: picture at %d,%d erased",
			   t->id, m->r, m->c);
			tm_imgdrop(t, i);
			continue;
		}
		i++;
	}
}

/* Keep a picture: rows by cols cells at r,c, the bytes as they came. id is
   the kitty protocol's own image id, or 0 for a sixel, which has none. One
   with the same id, or in the same place on the same layer, replaces what
   was there. */
void tm_imgkeep(tm_t *t, int r, int c, int rows, int cols, unsigned id, int under,
		const char *p, size_t n)
{
	tm_img *m;
	long z = tm_imgz(p, n);
	int i;

	if (rows < 1 || cols < 1 || !n || n > TM_IMGMAX)
		return;
	for (i = 0; i < t->imgn; i++)
		if ((id && t->img[i].id == id) ||
		    (t->img[i].r == r && t->img[i].c == c && t->img[i].z == z)) {
			tm_imgdrop(t, i);
			break;
		}
	if (t->imgn == t->imgcap) {
		int nc = t->imgcap ? t->imgcap * 2 : 4;
		tm_img *na = xm((size_t)nc * sizeof *na);

		memset(na, 0, (size_t)nc * sizeof *na);
		if (t->imgn)
			memcpy(na, t->img, (size_t)t->imgn * sizeof *na);
		free(t->img);
		t->img = na;
		t->imgcap = nc;
	}
	m = &t->img[t->imgn++];
	memset(m, 0, sizeof *m);
	m->r = r;
	m->c = c;
	m->rows = rows;
	m->cols = cols;
	m->id = id;
	m->under = under;
	m->z = z;
	s_init(&m->data);
	s_add(&m->data, p, n);
	m->base = n;
	m->pw = n > 3 ? tm_imgkey(p + 3, 's') : -1;
	m->ph = n > 3 ? tm_imgkey(p + 3, 'v') : -1;
	m->ser = ++tm_imgser;
	t->imgen++;
	lg(HIBR_LDBG, "terminal %d: picture of %dx%d cells at %d,%d, %zu bytes",
	   t->id, cols, rows, r, c, n);
}

/* Whether a kept picture's bytes are a placement by descriptor -- an a=p
   and no pixels -- rather than a transmission. */
int tm_imgisplace(const char *p, size_t n)
{
	return p && n > 5 && !memcmp(p, "\033_Ga=p", 6);
}

/* The layer a kept picture's bytes name: its z, or 0, the protocol's own
   default, when it names none -- tm_imgkey cannot say, since it answers -1
   both for no z and for z=-1. */
long tm_imgz(const char *p, size_t n)
{
	const char *s;

	if (!p || n < 4 || memcmp(p, "\033_G", 3))
		return 0;
	s = p + 3;
	while (*s && *s != ';' && *s != '\033') {
		if (s[0] == 'z' && s[1] == '=')
			return strtol(s + 2, 0, 10);
		while (*s && *s != ',' && *s != ';' && *s != '\033')
			s++;
		if (*s != ',')
			break;
		s++;
	}
	return 0;
}

/* One key's number out of a kitty control string: tm_imgkey("a=T,i=7", 'i')
   is 7, and -1 when the key is not there. Every key is one letter. */
long tm_imgkey(const char *s, int k)
{
	const char *p = s;

	while (*p) {
		if (p[0] == k && p[1] == '=')
			return strtol(p + 2, 0, 10);
		while (*p && *p != ',' && *p != ';')
			p++;
		if (*p != ',')
			break;
		p++;
	}
	return -1;
}

/* The same for a key whose value is a letter rather than a number (a=, d=,
   t=, o=); 0 when it is not there. */
int tm_imgkeyc(const char *s, int k)
{
	const char *p = s;

	while (*p) {
		if (p[0] == k && p[1] == '=')
			return p[2];
		while (*p && *p != ',' && *p != ';')
			p++;
		if (*p != ',')
			break;
		p++;
	}
	return 0;
}

/* This APC string, whole, as it arrived. */
void tm_apcraw(tm_t *t, str *o)
{
	s_cat(o, "\033_");
	s_add(o, t->os.p ? t->os.p : "", t->os.n);
	s_cat(o, "\033\\");
}

/* An APC string is complete. The kitty graphics protocol is the only one
   that matters here, and it opens with G: a transmission that displays
   (a=T) becomes a region at the cursor, chunk by chunk if it is chunked
   (m=1), and a delete (a=d) takes one or all of them away. An edit of one
   already kept (a=f, Gitea #404) is added to the end of its escapes, so
   whatever re-serialises this grid can send a display that already has the
   picture only what it has not had, and one that joins all of it -- and an
   edit of the whole picture replaces the edits before it, since it
   overwrites every pixel they did. Any
   other APC, and a transmission that does not display, is dropped as it
   always was. */
void tm_apcend(tm_t *t)
{
	const char *s = t->os.p ? t->os.p : "";
	long rows, cols;
	int act, d, i;

	if (t->os.n < 2 || *s != 'G')
		return;
	s++;
	act = tm_imgkeyc(s, 'a');
	if (act == 'd') {
		d = tm_imgkeyc(s, 'd');
		if (d == 'A') {
			tm_imgclear(t);
			return;
		}
		if (d == 'a') {
			tm_imgunplace(t);
			return;
		}
		for (i = 0; i < t->imgn; i++) {
			long id = tm_imgkey(s, 'i');

			if (id > 0 && t->img[i].id == (unsigned)id) {
				/* Its placements alone (d=i) of a picture by
				   descriptor -- a program window's, out of view
				   -- keep the image: kept here covering no
				   cells, so every display loses the placement
				   and keeps the image, its input route still on
				   the id it comes back under (Gitea #499). */
				if (d == 'i' && tm_imgisplace(t->img[i].data.p,
							      t->img[i].data.n)) {
					t->img[i].rows = 0;
					t->img[i].cols = 0;
					/* And said, or a held display keeps
					   showing it: hold re-sends pictures
					   only when this moves. */
					t->imgen++;
					break;
				}
				tm_imgdrop(t, i);
				break;
			}
		}
		return;
	}
	if (act == 'T') {
		rows = tm_imgkey(s, 'r');
		cols = tm_imgkey(s, 'c');
		if (rows < 1 || cols < 1)
			return;
		t->imgr = t->cr;
		t->imgc = t->cc;
		t->imgrows = (int)rows;
		t->imgcols = (int)cols;
		t->imgid = (unsigned)tm_imgkey(s, 'i');
		/* tm_imgkeyc, never tm_imgkey: that answers -1 both for a
		   key that is absent and for z=-1, which are the two cases
		   this has to tell apart. Any explicit layer is a picture the
		   console keeps until it deletes it: below the text (z < 0),
		   or a picture with its own transparency over cells that are
		   redrawn under it every frame -- a tray icon on a
		   see-through bar (z > 0). A cell written inside either is
		   not evidence it has gone. */
		{
			int zc = tm_imgkeyc(s, 'z');

			t->imgunder = zc && zc != '0';
		}
		t->imgb.n = 0;
		if (t->imgb.p)
			t->imgb.p[0] = 0;
		t->imgon = 1;
		tm_apcraw(t, &t->imgb);
	} else if (act == 'p') {
		/* A placement of a picture whose pixels went by descriptor
		   (Blit ADR 0202): kept like a transmission, the a=p as its
		   bytes, so whatever re-serialises this grid places it on each
		   display as it does any other. One naming a picture already
		   kept from its own transmission is a second placement of
		   that, which nothing here keeps, as before. */
		long id = tm_imgkey(s, 'i');
		str r;

		rows = tm_imgkey(s, 'r');
		cols = tm_imgkey(s, 'c');
		/* One drawn at its own size -- a program window's subsurface
		   (Gitea #496), no c= or r= -- covers the cells its source
		   rectangle reaches from its offset into the first: kept by
		   that box, which is what every display is sent it by. */
		if (rows < 1 && cols < 1 && t->cellw > 1 && t->cellh > 1 &&
		    tm_imgkey(s, 'w') > 0 && tm_imgkey(s, 'h') > 0) {
			long ox = tm_imgkey(s, 'X'), oy = tm_imgkey(s, 'Y');

			ox = ox > 0 ? ox : 0;
			oy = oy > 0 ? oy : 0;
			cols = (ox + tm_imgkey(s, 'w') + t->cellw - 1) / t->cellw;
			rows = (oy + tm_imgkey(s, 'h') + t->cellh - 1) / t->cellh;
		}
		if (id <= 0 || rows < 1 || cols < 1)
			return;
		/* A picture kept from its own transmission, placed again under
		   the same placement: it moved, as a window it is in does
		   (Gitea #559). Its kept copy moves, and a display is sent the
		   move rather than the picture again. Under another placement
		   it is a second placement, which nothing here keeps. */
		for (i = 0; i < t->imgn; i++)
			if (t->img[i].id == (unsigned)id &&
			    !tm_imgisplace(t->img[i].data.p, t->img[i].data.n)) {
				long kp = t->img[i].data.n > 3 ?
						  tm_imgkey(t->img[i].data.p + 3, 'p') : -1;

				if (kp > 0 && kp == tm_imgkey(s, 'p') &&
				    (t->img[i].r != t->cr || t->img[i].c != t->cc ||
				     t->img[i].rows != (int)rows ||
				     t->img[i].cols != (int)cols)) {
					t->img[i].r = t->cr;
					t->img[i].c = t->cc;
					t->img[i].rows = (int)rows;
					t->img[i].cols = (int)cols;
					t->imgen++;
					lg(HIBR_LDBG, "terminal %d: picture %ld moved to %d,%d",
					   t->id, id, t->cr, t->cc);
				}
				return;
			}
		s_init(&r);
		tm_apcraw(t, &r);
		tm_imgkeep(t, t->cr, t->cc, (int)rows, (int)cols, (unsigned)id,
			   tm_imgkeyc(s, 'z') == '-', r.p, r.n);
		s_free(&r);
		return;
	} else if (act == 'f') {
		long id = tm_imgkey(s, 'i');

		t->imgon = 0;
		for (i = 0; i < t->imgn; i++)
			if (id > 0 && t->img[i].id == (unsigned)id)
				break;
		if (i == t->imgn ||
		    tm_imgisplace(t->img[i].data.p, t->img[i].data.n))
			return;
		t->imgid = (unsigned)id;
		t->imgwhole = tm_imgkey(s, 'x') <= 0 && tm_imgkey(s, 'y') <= 0 &&
			      t->img[i].pw > 0 && t->img[i].ph > 0 &&
			      tm_imgkey(s, 's') == t->img[i].pw &&
			      tm_imgkey(s, 'v') == t->img[i].ph;
		t->imgb.n = 0;
		if (t->imgb.p)
			t->imgb.p[0] = 0;
		t->imgon = 3;
		tm_apcraw(t, &t->imgb);
	} else if (t->imgon && !act) {
		/* A chunk after the first carries no action of its own. One
		   whose picture has already gone past TM_IMGMAX is let go
		   rather than kept: the picture is not shown either way, and
		   each later chunk read as a picture of its own would be. */
		if (t->imgon == 1 || t->imgon == 3)
			tm_apcraw(t, &t->imgb);
	} else if (act == 'q' && t->relayed) {
		/* A query about the protocol itself, which only the real
		   terminal can answer -- passed on where somebody is
		   carrying for us, dropped where this emulator is the
		   terminal, since it draws no picture of a program's own
		   (Gitea #216). */
		str r;

		s_init(&r);
		s_cat(&r, "\033_");
		s_cat(&r, t->os.p ? t->os.p : "");
		s_cat(&r, "\033\\");
		tm_pass(t, r.p, r.n);
		s_free(&r);
		return;
	} else {
		return;
	}
	if (tm_imgkey(s, 'm') == 1) {
		if (t->imgon == 1 && t->imgb.n > TM_IMGMAX) {
			lg(HIBR_LDBG, "term: a picture past %u bytes is not kept",
			   TM_IMGMAX);
			t->imgon = 2;
			t->imgb.n = 0;
		}
		return;
	}
	if (t->imgon == 2) {
		t->imgon = 0;
		return;
	}
	if (t->imgon == 3) {
		for (i = 0; i < t->imgn; i++)
			if (t->img[i].id == t->imgid) {
				if (t->imgwhole)
					t->img[i].data.n = t->img[i].base;
				s_add(&t->img[i].data, t->imgb.p, t->imgb.n);
				t->img[i].ser = ++tm_imgser;
				t->imgen++;
				break;
			}
		t->imgb.n = 0;
		t->imgon = 0;
		return;
	}
	tm_imgkeep(t, t->imgr, t->imgc, t->imgrows, t->imgcols, t->imgid,
		   t->imgunder, t->imgb.p, t->imgb.n);
	t->imgb.n = 0;
	t->imgon = 0;
}

/* The DCS parameters this string arrived with, as they came, so what is sent
   on is the escape the program wrote rather than one of our own. */
void tm_imgparams(tm_t *t, str *o)
{
	int i;

	for (i = 0; i < t->pn; i++) {
		if (i)
			s_ch(o, ';');
		s_num(o, t->pv[i]);
	}
}

/* A sixel is complete: its own raster attributes say how many pixels it
   covers (`"Pan;Pad;Ph;Pv`, which is what this project's own encoder
   writes), and the cell size says how many cells that is. Without either it
   is not kept -- there would be no way to place it. */
void tm_sixelend(tm_t *t)
{
	const char *p = t->os.p ? t->os.p : "";
	char *e;
	long w, h;
	int rows, cols;
	str o;

	if (t->cellw < 2 || t->cellh < 2 || *p != '"')
		return;
	p++;
	while (*p && *p != ';')
		p++;
	if (*p != ';')
		return;
	p++;
	while (*p && *p != ';')
		p++;
	if (*p != ';')
		return;
	w = strtol(p + 1, &e, 10);
	if (*e != ';')
		return;
	h = strtol(e + 1, &e, 10);
	if (w < 1 || h < 1)
		return;
	cols = (int)((w + t->cellw - 1) / t->cellw);
	rows = (int)((h + t->cellh - 1) / t->cellh);
	s_init(&o);
	s_cat(&o, "\033P");
	tm_imgparams(t, &o);
	s_ch(&o, 'q');
	s_add(&o, t->os.p, t->os.n);
	s_cat(&o, "\033\\");
	/* A sixel is paint and carries no z: 0, so writing over its cells
	   removes it here exactly as it does on a real terminal. */
	tm_imgkeep(t, t->cr, t->cc, rows, cols, 0, 0, o.p, o.n);
	s_free(&o);
}
