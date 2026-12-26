#define _GNU_SOURCE

#include "cn.h"
#include "../uni.h"
#include "../blitfr.h"
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern cn_grid cn_back;
extern int cn_crow, cn_ccol, cn_cvis;
extern str cn_pend;
extern int cn_pendo;
int cn_waiting(void);
void cn_woke(str *o, int n, char **fds);

vec cn_panes;

/* How many `console put`, `fill`, `darken` and `clear` calls have been made at
   absolute coordinates, rather than through a pane. Only ever compared with
   itself, so it is never reset and its own value means nothing. A caller that
   draws over the screen on top of everything else -- a note, a menu, a dialog
   -- cannot be told apart from one that owns its cells by anything the console
   sees, so this is how a script learns that *something* did it: read the count
   either side of the part of a frame where only such things draw, and a frame
   that leaves nothing of its own behind can be told from one that does.
   Cheaper and harder to forget than each of them saying so -- but it counts
   this builtin's own calls, not every write that reaches the grid: a module
   drawing through `dp->put` (img, media, term) moves it not at all, so an
   overlay built out of one of those has to say so for itself. */
static size_t cn_drawn;

int cn_ttop, cn_tbot, cn_tok;
const cn_pane *cn_wpane;

/* The rows the top panes span, worked out again whenever a pane has moved:
   cn_owninval says so, since every change to a pane already calls it. */
void cn_tband(void)
{
	size_t i;
	cn_pane *p;
	int t = 0, b = 0;

	for (i = 0; i < cn_panes.n; i++) {
		p = (cn_pane *)cn_panes.p[i];
		if (!p->top || p->h < 1 || p->w < 1)
			continue;
		if (t == b || p->row < t)
			t = p->row;
		if (p->row + p->h > b)
			b = p->row + p->h;
	}
	cn_ttop = t;
	cn_tbot = b;
	cn_tok = 1;
}

/* Is this cell inside a top pane other than the one being drawn through? */
int cn_ptopat(int row, int col)
{
	size_t i;
	cn_pane *p;

	for (i = 0; i < cn_panes.n; i++) {
		p = (cn_pane *)cn_panes.p[i];
		if (p->top && p != cn_wpane && row >= p->row &&
		    row < p->row + p->h && col >= p->col &&
		    col < p->col + p->w)
			return 1;
	}
	return 0;
}

/* The first top pane a rectangle overlaps, or null: what a picture is cut
   around, since a bitmap cannot leave a hole for one. */
cn_pane *cn_ptopin(int row, int col, int h, int w)
{
	return cn_ptopinx(row, col, h, w, 0);
}

/* The same, leaving out own: a picture of the bar's own -- a tray icon --
   is inside the bar, which is a top pane, and the bar is not in its way.
   Counted, the icon was never moved with its bar and was deleted and sent
   again whenever the bar moved (Gitea #559). */
cn_pane *cn_ptopinx(int row, int col, int h, int w, const cn_pane *own)
{
	size_t i;
	cn_pane *p;

	if (!cn_tok)
		cn_tband();
	if (row >= cn_tbot || row + h <= cn_ttop)
		return 0;
	for (i = 0; i < cn_panes.n; i++) {
		p = (cn_pane *)cn_panes.p[i];
		if (p != own && p->top && p->row < row + h && row < p->row + p->h &&
		    p->col < col + w && col < p->col + p->w)
			return p;
	}
	return 0;
}

/* Find a named pane, or null. */
cn_pane *cn_pfind(const char *nm)
{
	size_t i;
	cn_pane *p;

	for (i = 0; i < cn_panes.n; i++) {
		p = (cn_pane *)cn_panes.p[i];
		if (!strcmp(p->nm, nm))
			return p;
	}
	return 0;
}

/* A named pane's own rectangle, for another module to translate and clip
   its own drawing into -- see dp_api's own comment for why this exists. */
int cn_prect(const char *nm, int *row, int *col, int *h, int *w)
{
	cn_pane *p = cn_pfind(nm);

	if (!p)
		return 0;
	*row = p->row - p->orow;
	*col = p->col - p->ocol;
	*h = p->h + p->orow;
	*w = p->w + p->ocol;
	return 1;
}

/* Define or move a named pane. */
cn_pane *cn_pset(const char *nm, int row, int col, int h, int w)
{
	cn_pane *p = cn_pfind(nm);

	if (!p) {
		p = xm(sizeof *p);
		memset(p, 0, sizeof *p);
		p->nm = xs(nm);
		v_add(&cn_panes, p);
	} else if (p->h == h && p->w == w && (p->row != row || p->col != col)) {
		p->copied = cn_copyok() &&
			    cn_copyrect(p->row, p->col, h, w, row, col, 1);
		cn_imgmove(nm, row - p->row, col - p->col);
	} else {
		p->copied = 0;
	}
	/* A pane that moves or changes size has its pictures where it no
	   longer is: counted as drawn, so any not placed again at the new
	   place go at the next flush, whether or not anything writes a cell. */
	if (p->row != row || p->col != col || p->h != h || p->w != w)
		p->drawn = 1;
	{
		int moved = p->h == h && p->w == w &&
			    (p->row != row || p->col != col);

		p->row = row;
		p->col = col;
		p->h = h;
		p->w = w;
		if (moved)
			cw_pmoved(nm, p);
	}
	cn_owninval();
	lg(HIBR_LDBG, "pane %s at %d,%d size %dx%d", nm, row, col, h, w);
	return p;
}

/* Forget every pane. */
void cn_pclear(void)
{
	cn_pane *p;

	while (cn_panes.n) {
		p = (cn_pane *)cn_panes.p[--cn_panes.n];
		free(p->nm);
		free(p);
	}
	v_free(&cn_panes);
	cn_owninval();
}

/* Move a pane to the top of the stack, so it is drawn last and hit first. */
void cn_praise(cn_pane *p)
{
	size_t i;

	for (i = 0; i < cn_panes.n; i++)
		if (cn_panes.p[i] == (void *)p)
			break;
	if (i >= cn_panes.n || i == cn_panes.n - 1)
		return;
	memmove(cn_panes.p + i, cn_panes.p + i + 1,
		(cn_panes.n - i - 1) * sizeof *cn_panes.p);
	cn_panes.p[cn_panes.n - 1] = p;
	lg(HIBR_LDBG, "pane %s raised to %d", p->nm, (int)cn_panes.n - 1);
}

/* Move a pane to the bottom of the stack. */
void cn_plower(cn_pane *p)
{
	size_t i;

	for (i = 0; i < cn_panes.n; i++)
		if (cn_panes.p[i] == (void *)p)
			break;
	if (i >= cn_panes.n || i == 0)
		return;
	memmove(cn_panes.p + 1, cn_panes.p, i * sizeof *cn_panes.p);
	cn_panes.p[0] = p;
	lg(HIBR_LDBG, "pane %s lowered", p->nm);
}

/* Whether a word is a whole number, as a pane's place and size must be. */
int cn_isint(const char *t)
{
	if (*t == '-')
		t++;
	if (!*t)
		return 0;
	for (; *t; t++)
		if (*t < '0' || *t > '9')
			return 0;
	return 1;
}

/* Forget one pane. */
int cn_pdrop(const char *nm)
{
	size_t i;
	cn_pane *p;

	for (i = 0; i < cn_panes.n; i++) {
		p = (cn_pane *)cn_panes.p[i];
		if (strcmp(p->nm, nm))
			continue;
		memmove(cn_panes.p + i, cn_panes.p + i + 1,
			(cn_panes.n - i - 1) * sizeof *cn_panes.p);
		cn_panes.n--;
		/* Its cells belong to nobody now, so the wallpaper must paint
		   them again: without this a closed window stayed on the
		   screen, since painting behind the panes skipped a rectangle
		   no pane owned any more. */
		cn_owninval();
		lg(HIBR_LDBG, "pane %s dropped", nm);
		free(p->nm);
		free(p);
		return 1;
	}
	return 0;
}

/* The topmost pane covering a screen cell, or null. A top pane answers
   before the stack is asked, because it is drawn over everything in it. */
cn_pane *cn_phit(int row, int col)
{
	size_t i = cn_panes.n;
	cn_pane *p;

	for (i = 0; i < cn_panes.n; i++) {
		p = (cn_pane *)cn_panes.p[i];
		if (p->top && row >= p->row && row < p->row + p->h &&
		    col >= p->col && col < p->col + p->w)
			return p;
	}
	i = cn_panes.n;
	while (i--) {
		p = (cn_pane *)cn_panes.p[i];
		if (row >= p->row && row < p->row + p->h &&
		    col >= p->col && col < p->col + p->w)
			return p;
	}
	return 0;
}

int cn_bidi = -1;
/* The direction a line is laid out in when it holds right-to-left text: 2
   auto, from its first strong letter, for a script of its own; 0 or 1 as
   the desktop sets it, its own direction -- a list row's direction is the
   desktop's, or a file named in Arabic went to the right edge with its
   extension first (Gitea #548). */
int cn_bdir = 2;

/* The pen `console pen -s` keeps for `console pen -r`: one slot, so a widget
   can draw itself lit and leave the caller's pen as it found it (Gitea #370).
   Nothing reads it but those two. */
unsigned cn_svfg = DP_DEFAULT, cn_svbg = DP_DEFAULT, cn_svat, cn_svul;
int u8rtlq(const char *t, size_t n);

/* The text a script asked for, in display order when it holds right-to-left and bidi is on. */
const char *cn_vis(sh *s, const char *t, str *o)
{
	const uni_api *u;
	const char *v;

	if (!cn_bidi || !t || !u8rtlq(t, strlen(t)))
		return t;
	if (cn_bidi < 0 && (v = hibr_get(s, "HIBR_BIDI")) && !strcmp(v, "off"))
		return t;
	u = hibr_require(s, "uni", UNI_VER);
	if (!u || !u->rtl(t, strlen(t)))
		return t;
	u->vis(t, strlen(t), cn_bdir, o);
	return o->p ? o->p : "";
}

/* Write inside a pane, clipped to it, in the pane's own coordinates. */
int cn_pput(sh *s, const cn_pane *p, int row, int col, const char *t)
{
	str clip, vis;
	size_t n, i = 0;
	int w, l, room, adv;
	unsigned cp;

	if (!p || !t || col < 0)
		return 0;
	row -= p->orow;
	col -= p->ocol;
	if (row < 0 || row >= p->h)
		return 0;
	n = strlen(t);
	while (col < 0 && i < n) {
		l = u8dec(t + i, n - i, &cp);
		col += u8w(cp);
		i += (size_t)l;
	}
	room = p->w - col;
	if (col < 0 || room <= 0)
		return 0;
	s_init(&clip);
	w = 0;
	while (i < n) {
		l = u8dec(t + i, n - i, &cp);
		if (w + u8w(cp) > room)
			break;
		w += u8w(cp);
		s_add(&clip, t + i, (size_t)l);
		i += (size_t)l;
	}
	s_init(&vis);
	{
		/* Drawing through a pane is the pane's own: it must land even
		   while the wallpaper is painting behind the windows. */
		int was = cn_behind(0);
		const cn_pane *wp = cn_wpane;

		cn_wpane = p;
		adv = cn_put(p->row + row, p->col + col,
			     cn_vis(s, clip.p ? clip.p : "", &vis));
		cn_wpane = wp;
		cn_behind(was);
	}
	s_free(&vis);
	s_free(&clip);
	return adv;
}

/* Fill inside a pane, clipped to it, in the pane's own coordinates -- the
   same shape as cn_pput, and for the same reason: a pane's own drawing must
   land even while the wallpaper is painting behind the windows. */
int cn_pfill(const cn_pane *p, int row, int col, int h, int w, const char *t)
{
	int was;

	if (!p)
		return 0;
	row -= p->orow;
	col -= p->ocol;
	if (h <= 0 || w <= 0 || row >= p->h || col >= p->w)
		return 0;
	if (row < 0) {
		h += row;
		row = 0;
	}
	if (col < 0) {
		w += col;
		col = 0;
	}
	if (h <= 0 || w <= 0)
		return 0;
	if (row + h > p->h)
		h = p->h - row;
	if (col + w > p->w)
		w = p->w - col;
	if (h <= 0 || w <= 0)
		return 0;
	{
		const cn_pane *wp = cn_wpane;

		was = cn_behind(0);
		cn_wpane = p;
		cn_fill(p->row + row, p->col + col, h, w, t);
		cn_wpane = wp;
		cn_behind(was);
	}
	return 1;
}

/* Read a colour: a name, a palette number, or #rrggbb. */
int cn_colour(const char *t, unsigned *out)
{
	static const char *nm[] = { "black", "red", "green", "yellow", "blue",
				    "magenta", "cyan", "white", 0 };
	int i;
	unsigned v = 0;

	if (!t || !*t || !strcmp(t, "default") || !strcmp(t, "-")) {
		*out = DP_DEFAULT;
		return HIBR_OK;
	}
	if (!strcmp(t, "under")) {
		*out = CN_KEEPBG;
		return HIBR_OK;
	}
	for (i = 0; nm[i]; i++)
		if (!strcmp(t, nm[i])) {
			*out = DP_PAL | (unsigned)i;
			return HIBR_OK;
		}
	for (i = 0; nm[i]; i++)
		if (!strncmp(t, "bright", 6) && !strcmp(t + 6, nm[i])) {
			*out = DP_PAL | (unsigned)(i + 8);
			return HIBR_OK;
		}
	if (*t == '#') {
		for (i = 1; t[i]; i++) {
			if (!isxdigit((unsigned char)t[i]))
				return HIBR_FAIL;
			v = v * 16 + (unsigned)(isdigit((unsigned char)t[i])
						? t[i] - '0'
						: (tolower(t[i]) - 'a' + 10));
		}
		if (i != 7)
			return HIBR_FAIL;
		*out = DP_RGB | v;
		return HIBR_OK;
	}
	for (i = 0; t[i]; i++)
		if (!isdigit((unsigned char)t[i]))
			return HIBR_FAIL;
	v = (unsigned)atoi(t);
	if (v > 255)
		return HIBR_FAIL;
	*out = DP_PAL | v;
	return HIBR_OK;
}

/* Read one attribute name. */
unsigned cn_attr(const char *t)
{
	if (!strcmp(t, "bold"))
		return DP_BOLD;
	if (!strcmp(t, "dim"))
		return DP_DIM;
	if (!strcmp(t, "italic"))
		return DP_ITAL;
	if (!strcmp(t, "underline"))
		return DP_UNDER;
	if (!strcmp(t, "blink"))
		return DP_BLINK;
	if (!strcmp(t, "reverse"))
		return DP_REV;
	if (!strcmp(t, "strike"))
		return DP_STRIKE;
	if (!strcmp(t, "framed"))
		return DP_FRTHIN;
	if (!strcmp(t, "framed-thick"))
		return DP_FRTHICK;
	if (!strcmp(t, "framed-slate"))
		return DP_FRSLATE;
	if (!strcmp(t, "framed-rule"))
		return DP_FRRULE;
	if (!strcmp(t, "framed-raised"))
		return DP_FRRAISED;
	if (!strcmp(t, "framed-pressed"))
		return DP_FRPRESSED;
	return 0;
}

/* Refuse an operation that needs the screen to be held. */
int cn_need(void)
{
	if (cn_isopen() || cn_hl)
		return 1;
	lg(HIBR_LERR, "console: not open");
	return 0;
}

/* Enter or leave full-screen mode, and report what is there. */
int m_console(sh *s, int ac, char **av)
{
	const char *sub = ac > 1 ? av[1] : "";
	int rows, cols;
	unsigned fg, bg, at, ul, kfb;
	str k;

	if (ac < 2) {
		lg(HIBR_LERR, "usage: console open|close|size|clear|pen|put|"
			      "fill|line|cursor|flush|shot|key|watch|unwatch|watching|pane|hit|mouse|"
			      "pixels|pointer|sent|colours|face|faces");
		return 2;
	}
	if (!strcmp(sub, "open"))
		return cn_open(s);
	if (!strcmp(sub, "close")) {
		/* -k: an exec follows that opens the console again, and the
		   screen and its pictures stay for it (Gitea #559). */
		cn_keep = ac > 2 && !strcmp(av[2], "-k");
		cn_close(s);
		return HIBR_OK;
	}
	if (!strcmp(sub, "size")) {
		cn_size(&rows, &cols);
		s_init(&k);
		s_num(&k, (long)rows);
		s_ch(&k, ' ');
		s_num(&k, (long)cols);
		hibr_ret(s, k.p);
		if (!s->bind)
			printf("%d %d\n", rows, cols);
		s_free(&k);
		return HIBR_OK;
	}
	if (!strcmp(sub, "mouse")) {
		static const char *mm[] = { "off", "click", "drag", "motion" };
		const char *m = ac > 2 ? av[2] : "";

		if (!*m) {
			const char *now = mm[cn_mousemode & 3];

			hibr_ret(s, now);
			if (!s->bind)
				printf("%s\n", now);
			return HIBR_OK;
		}
		if (!strcmp(m, "off"))
			cn_mouseon(0);
		else if (!strcmp(m, "click"))
			cn_mouseon(1);
		else if (!strcmp(m, "drag"))
			cn_mouseon(2);
		else if (!strcmp(m, "motion"))
			cn_mouseon(3);
		else {
			lg(HIBR_LERR,
			   "usage: console mouse off|click|drag|motion");
			return 2;
		}
		return HIBR_OK;
	}
	if (!strcmp(sub, "pixels")) {
		const char *m = ac > 2 ? av[2] : "";

		if (!*m) {
			const char *now = cn_pixon ? "on" :
					  cn_pixwant ? "cells" : "off";

			hibr_ret(s, now);
			if (!s->bind)
				printf("%s\n", now);
			return HIBR_OK;
		}
		if (strcmp(m, "on") && strcmp(m, "off")) {
			lg(HIBR_LERR, "usage: console pixels [on|off]");
			return 2;
		}
		cn_pixwant = !strcmp(m, "on");
		cn_pixapply();
		return HIBR_OK;
	}
	if (!strcmp(sub, "colours")) {
		const char *m = ac > 2 ? av[2] : "";
		int v;

		if (!*m) {
			str o;

			s_init(&o);
			s_num(&o, (long)cn_depth());
			hibr_ret(s, o.p);
			if (!s->bind)
				printf("%s\n", o.p);
			s_free(&o);
			return HIBR_OK;
		}
		v = !strcmp(m, "auto") ? 0 : atoi(m);
		if (v != 0 && v != 24 && v != 256 && v != 16 && v != 8) {
			lg(HIBR_LERR, "usage: console colours [auto|24|256|16|8]");
			return 2;
		}
		cn_forcedep(v);
		return HIBR_OK;
	}
	if (!strcmp(sub, "sent")) {
		str o;

		s_init(&o);
		s_num(&o, (long)cn_sent);
		hibr_ret(s, o.p);
		if (!s->bind)
			printf("%s\n", o.p);
		s_free(&o);
		return HIBR_OK;
	}
	if (!strcmp(sub, "pointer")) {
		const char *m = ac > 2 ? av[2] : "";

		/* The lock (Gitea #379) before anything else, or `lock` would
		   be taken for a pointer shape of that name. */
		if (!strcmp(m, "can") && ac > 3 && !strcmp(av[3], "lock")) {
			const char *a = cn_lockok == 1 ? "yes" :
					cn_lockok == 0 ? "no" : "unknown";

			hibr_ret(s, a);
			if (!s->bind)
				printf("%s\n", a);
			return HIBR_OK;
		}
		if (!strcmp(m, "lock")) {
			const char *w = ac > 3 ? av[3] : "";

			if (!*w) {
				hibr_ret(s, cn_locked ? "on" : "off");
				if (!s->bind)
					printf("%s\n", cn_locked ? "on" : "off");
				return HIBR_OK;
			}
			if (strcmp(w, "on") && strcmp(w, "off")) {
				lg(HIBR_LERR, "usage: console pointer lock [on [ROW COL]|off]");
				return 2;
			}
			cn_lock(!strcmp(w, "on"), ac > 5 ? atoi(av[4]) : -1,
				ac > 5 ? atoi(av[5]) : -1);
			return HIBR_OK;
		}
		if (!*m || !strcmp(m, "can")) {
			const char *a = *m ? (cn_ptrok == 1 ? "yes" :
					      cn_ptrok == 0 ? "no" : "unknown") :
				   cn_ptrnm.n ? cn_ptrnm.p : "default";

			hibr_ret(s, a);
			if (!s->bind)
				printf("%s\n", a);
			return HIBR_OK;
		}
		if (!strcmp(m, "hide"))
			m = "none";
		else if (!strcmp(m, "show") || !strcmp(m, "default"))
			m = "";
		if (strspn(m, "abcdefghijklmnopqrstuvwxyz-") != strlen(m)) {
			lg(HIBR_LERR, "usage: console pointer [hide|show|can [lock]|lock [on|off]|shape]");
			return 2;
		}
		cn_pointer(m);
		return HIBR_OK;
	}
	if (!strcmp(sub, "link")) {
		cn_link(ac > 2 && strcmp(av[2], "-") ? av[2] : 0);
		return HIBR_OK;
	}
	if (!strcmp(sub, "bell")) {
		cn_bell();
		return HIBR_OK;
	}
	if (!strcmp(sub, "notify")) {
		if (ac < 3) {
			lg(HIBR_LERR, "usage: console notify text");
			return 2;
		}
		cn_notify(av[2]);
		return HIBR_OK;
	}
	if (!strcmp(sub, "clip")) {
		if (ac < 3) {
			lg(HIBR_LERR, "usage: console clip text");
			return 2;
		}
		cn_clip(av[2]);
		return HIBR_OK;
	}
	if (!strcmp(sub, "signals")) {
		if (ac < 3 || (strcmp(av[2], "on") && strcmp(av[2], "off"))) {
			lg(HIBR_LERR, "usage: console signals on|off");
			return 2;
		}
		cn_signals(!strcmp(av[2], "on"));
		return HIBR_OK;
	}
	if (!strcmp(sub, "resized")) {
		return cn_resized() ? HIBR_OK : HIBR_FAIL;
	}
	if (!strcmp(sub, "resizing")) {
		return cn_pending() ? HIBR_OK : HIBR_FAIL;
	}
	if (!strcmp(sub, "reassert")) {
		cn_reassert();
		return HIBR_OK;
	}
	if (!strcmp(sub, "clear")) {
		if (!cn_need())
			return HIBR_FAIL;
		/* The whole screen, pictures and all: a wallpaper or a window's
		   picture below the cells shows through every cell left at the
		   terminal's own background, which is every cell a screen
		   saver's rain does not fall on. Whatever still wants a picture
		   places it again, as after any full repaint. */
		cn_imgclear();
		cn_clear();
		cn_drawn++;
		return HIBR_OK;
	}
	if (!strcmp(sub, "pen")) {
		int i;
		if (ac == 3 && (!strcmp(av[2], "-s") || !strcmp(av[2], "-r"))) {
			if (av[2][1] == 's') {
				cn_getpen(&cn_svfg, &cn_svbg, &cn_svat);
				cn_svul = cn_getul();
			} else {
				cn_pen(cn_svfg, cn_svbg, cn_svat);
				cn_penul(cn_svul);
			}
			return HIBR_OK;
		}
		if (ac < 3) {
			cn_pen(DP_DEFAULT, DP_DEFAULT, 0);
			return HIBR_OK;
		}
		if (cn_colour(av[2], &fg) != HIBR_OK) {
			lg(HIBR_LERR, "console pen: %s: not a colour", av[2]);
			return HIBR_FAIL;
		}
		bg = DP_DEFAULT;
		kfb = DP_DEFAULT;
		if (ac > 3 && !strncmp(av[3], "under:", 6)) {
			if (cn_colour(av[3] + 6, &kfb) != HIBR_OK) {
				lg(HIBR_LERR, "console pen: %s: not a colour", av[3] + 6);
				return HIBR_FAIL;
			}
			bg = CN_KEEPBG;
		} else if (ac > 3 && cn_colour(av[3], &bg) != HIBR_OK) {
			lg(HIBR_LERR, "console pen: %s: not a colour", av[3]);
			return HIBR_FAIL;
		}
		at = 0;
		ul = DP_DEFAULT;
		for (i = 4; i < ac; i++) {
			unsigned a;

			if (!strncmp(av[i], "line=", 5)) {
				if (cn_colour(av[i] + 5, &ul) != HIBR_OK) {
					lg(HIBR_LERR, "console pen: %s: not a colour",
					   av[i] + 5);
					return HIBR_FAIL;
				}
				continue;
			}
			a = cn_attr(av[i]);
			if (!a) {
				lg(HIBR_LERR, "console pen: %s: not an attribute",
				   av[i]);
				return HIBR_FAIL;
			}
			if (a & DP_FRAME)
				at &= ~DP_FRAME;
			at |= a;
		}
		cn_pen(fg, bg, at);
		cn_penul(ul);
		cn_keepfb(kfb);
		return HIBR_OK;
	}
	if (!strcmp(sub, "put")) {
		int raw = 0, ob = cn_bidi;

		if (!cn_need())
			return HIBR_FAIL;
		if (ac > 2 && !strcmp(av[2], "-r")) {
			raw = 1;
			av++;
			ac--;
		}
		if (ac > 3 && !strcmp(av[2], "-p")) {
			cn_pane *p = cn_pfind(av[3]);
			if (!p) {
				lg(HIBR_LERR, "console put: %s: no such pane",
				   av[3]);
				return HIBR_FAIL;
			}
			if (ac < 7) {
				lg(HIBR_LERR, "usage: console put -p pane row "
					      "col text");
				return 2;
			}
			if (raw)
				cn_bidi = 0;
			p->drawn = 1;
			cn_pput(s, p, atoi(av[4]), atoi(av[5]), av[6]);
			cn_bidi = ob;
			return HIBR_OK;
		}
		if (ac < 5) {
			lg(HIBR_LERR, "usage: console put row col text");
			return 2;
		}
		{
			str vis;

			s_init(&vis);
			if (raw)
				cn_bidi = 0;
			cn_put(atoi(av[2]), atoi(av[3]), cn_vis(s, av[4], &vis));
			s_free(&vis);
			cn_drawn++;
		}
		cn_bidi = ob;
		return HIBR_OK;
	}
	/* What this terminal can do with a picture, and the pixel size of a
	   cell while we are asking: "kitty 10 20", "sixel 8 16", or
	   "none 0 0". A script chooses how to draw with this -- the desktop's
	   Images setting does -- rather than each app guessing from $TERM for
	   itself. */
	/* The face later writes are drawn in (Gitea #660): a number from
	   `console faces`, 0 for the terminal's primary; with none, the one in
	   force. `console pen` puts it back to the primary. */
	if (!strcmp(sub, "face")) {
		str o;

		if (ac > 2) {
			if (!cn_isint(av[2]) || atoi(av[2]) < 0 ||
			    atoi(av[2]) > 255) {
				lg(HIBR_LERR, "console face: %s: not a face number",
				   av[2]);
				return HIBR_FAIL;
			}
			cn_face((unsigned)atoi(av[2]));
			return HIBR_OK;
		}
		s_init(&o);
		s_num(&o, (long)cn_pface);
		hibr_ret(s, o.p);
		if (!s->bind)
			printf("%s\n", o.p);
		s_free(&o);
		return HIBR_OK;
	}
	/* The faces the terminal said it has, `NUMBER ID` a line, and nothing
	   when it said it selects none or did not say. */
	if (!strcmp(sub, "faces")) {
		str o;
		const char *q = cn_tc.fnt == 1 && cn_tc.fnts ? cn_tc.fnts : "";

		s_init(&o);
		for (; *q; q++)
			s_ch(&o, *q == ':' ? ' ' : *q == ',' ? '\n' : *q);
		hibr_ret(s, o.p ? o.p : "");
		if (!s->bind && o.n)
			printf("%s\n", o.p);
		s_free(&o);
		return HIBR_OK;
	}
	if (!strcmp(sub, "gfx")) {
		int w = 0, h = 0, k;
		str o;

		k = cn_gfx(s);
		cn_cellpx(&w, &h);
		s_init(&o);
		s_cat(&o, cn_gfxname(k));
		s_ch(&o, ' ');
		s_num(&o, w);
		s_ch(&o, ' ');
		s_num(&o, h);
		hibr_ret(s, o.p ? o.p : "none 0 0");
		if (!s->bind)
			printf("%s\n", o.p ? o.p : "none 0 0");
		s_free(&o);
		return HIBR_OK;
	}
	if (!strcmp(sub, "bidi")) {
		if (ac > 2 && (!strcmp(av[2], "on") || !strcmp(av[2], "off"))) {
			cn_bidi = !strcmp(av[2], "on");
			return HIBR_OK;
		}
		if (ac > 2 && (!strcmp(av[2], "ltr") || !strcmp(av[2], "rtl") ||
			       !strcmp(av[2], "auto"))) {
			cn_bdir = !strcmp(av[2], "ltr") ? 0 : !strcmp(av[2], "rtl") ? 1 : 2;
			lg(HIBR_LDBG, "console: lines laid out %s", av[2]);
			return HIBR_OK;
		}
		if (ac > 2) {
			lg(HIBR_LERR, "usage: console bidi [on|off|ltr|rtl|auto]");
			return 2;
		}
		if (cn_bidi < 0) {
			const char *v = hibr_get(s, "HIBR_BIDI");

			return v && !strcmp(v, "off") ? HIBR_FAIL : HIBR_OK;
		}
		return cn_bidi ? HIBR_OK : HIBR_FAIL;
	}
	if (!strcmp(sub, "fill")) {
		if (!cn_need())
			return HIBR_FAIL;
		/* -p, like put's. It was missing until 0.99.174 and the usage
		   line did not mention it either, so every `console fill -p
		   pane ...` in this tree -- three in Contacts, two in Mail --
		   read its own positions two words late: the row came from the
		   literal "-p" (atoi, so 0), the column from the pane's name
		   (0), and the *glyph* from what was meant to be the height.
		   A list divider asked for as `fill -p w2 1 34 16 1 "|"` was
		   therefore one row of 34 columns at the top left of the
		   screen filled with the text "16", which is a window writing
		   over the menu bar (Gitea #208). */
		if (ac > 3 && !strcmp(av[2], "-p")) {
			cn_pane *p = cn_pfind(av[3]);

			if (!p) {
				lg(HIBR_LERR, "console fill: %s: no such pane",
				   av[3]);
				return HIBR_FAIL;
			}
			if (ac < 8) {
				lg(HIBR_LERR, "usage: console fill -p pane row"
					      " col h w [char]");
				return 2;
			}
			p->drawn = 1;
			cn_pfill(p, atoi(av[4]), atoi(av[5]), atoi(av[6]),
				 atoi(av[7]), ac > 8 ? av[8] : " ");
			return HIBR_OK;
		}
		if (ac < 6) {
			lg(HIBR_LERR, "usage: console fill [-p pane] row col h"
				      " w [char]");
			return 2;
		}
		cn_fill(atoi(av[2]), atoi(av[3]), atoi(av[4]), atoi(av[5]),
			ac > 6 ? av[6] : " ");
		cn_drawn++;
		return HIBR_OK;
	}
	/* A straight line of one glyph from one cell to another, Bresenham's:
	   what a screen saver's bouncing shapes are drawn with. Drawn in a
	   script a cell at a time it was a call a cell -- over a thousand a
	   frame for Mystify on a large screen, 13.7% of a core for a login
	   screen nobody was at (0.99.395). */
	if (!strcmp(sub, "line")) {
		int r0, c0, r1, c1, dr, dc, sr, sc, err, e2;
		const char *g;

		if (!cn_need())
			return HIBR_FAIL;
		if (ac < 6) {
			lg(HIBR_LERR, "usage: console line row col row col [char]");
			return 2;
		}
		r0 = atoi(av[2]);
		c0 = atoi(av[3]);
		r1 = atoi(av[4]);
		c1 = atoi(av[5]);
		g = ac > 6 ? av[6] : " ";
		dr = r1 > r0 ? r1 - r0 : r0 - r1;
		dc = c1 > c0 ? c1 - c0 : c0 - c1;
		if (dr > 100000 || dc > 100000) {
			lg(HIBR_LERR, "console line: longer than any screen");
			return HIBR_FAIL;
		}
		sr = r0 < r1 ? 1 : -1;
		sc = c0 < c1 ? 1 : -1;
		err = dc - dr;
		for (;;) {
			cn_put(r0, c0, g);
			if (r0 == r1 && c0 == c1)
				break;
			e2 = 2 * err;
			if (e2 > -dr) {
				err -= dr;
				c0 += sc;
			}
			if (e2 < dc) {
				err += dc;
				r0 += sr;
			}
		}
		cn_drawn++;
		return HIBR_OK;
	}
	if (!strcmp(sub, "darken")) {
		int once = 0, half = 0;

		if (!cn_need())
			return HIBR_FAIL;
		/* -s: a shadow. Idempotent -- a cell already darkened by one
		   is left alone -- so it can be cast on every frame without
		   coming out darker each time, and nothing has to decide
		   which frame may cast it. -t and -b darken only the top or
		   the bottom half of each cell, drawn as a half block: the
		   Half Block shadow, half a row thick (Gitea #340). -l and -u
		   darken an eighth of it, down its left edge or along its
		   top: the Thin shadow, which hugs what casts it. */
		while (ac > 2 && (!strcmp(av[2], "-s") || !strcmp(av[2], "-t") ||
				  !strcmp(av[2], "-b") || !strcmp(av[2], "-l") ||
				  !strcmp(av[2], "-u"))) {
			if (av[2][1] == 's')
				once = 1;
			else
				half = av[2][1] == 't' ? 1 : av[2][1] == 'b' ? 2 :
				       av[2][1] == 'l' ? 3 : 4;
			av++;
			ac--;
		}
		if (ac < 6) {
			lg(HIBR_LERR, "usage: console darken [-s] [-t|-b|-l|-u] row col h w"
				      " [pct]");
			return 2;
		}
		cn_darken1(atoi(av[2]), atoi(av[3]), atoi(av[4]), atoi(av[5]),
			   ac > 6 ? atoi(av[6]) : 55, once, half);
		cn_drawn++;
		return HIBR_OK;
	}
	/* console fade PANE PCT COLOUR: what a pane shows, PCT percent of the
	   way to COLOUR, once a cell until it is written again -- a window
	   without the focus. Its pictures too, unless they stay BRIGHT. */
	if (!strcmp(sub, "fade")) {
		cn_pane *p;
		unsigned to = DP_DEFAULT;
		int pct;

		if (!cn_need())
			return HIBR_FAIL;
		if (ac < 5) {
			lg(HIBR_LERR, "usage: console fade pane pct colour [bright]");
			return 2;
		}
		if (!(p = cn_pfind(av[2]))) {
			lg(HIBR_LERR, "console fade: %s: no such pane", av[2]);
			return HIBR_FAIL;
		}
		if (cn_colour(av[4], &to) != HIBR_OK) {
			lg(HIBR_LERR, "console fade: %s: not a colour", av[4]);
			return HIBR_FAIL;
		}
		if (ac > 5 && strcmp(av[5], "bright")) {
			lg(HIBR_LERR, "console fade: %s: only `bright` goes there", av[5]);
			return 2;
		}
		pct = atoi(av[3]);
		cn_fade(p, pct > 100 ? 100 : pct, to, ac > 5);
		return HIBR_OK;
	}
	/* console iconpen colour|auto|black|white: how Blit draws its colour
	   icons in what is written next, SGR 68 (Blit ADR 0221), until this
	   says otherwise or the frame is flushed. */
	if (!strcmp(sub, "iconpen")) {
		const char *m = ac > 2 ? av[2] : "";
		int v = !strcmp(m, "auto") ? 1 : !strcmp(m, "black") ? 2 :
			!strcmp(m, "white") ? 3 : 0;

		if (!v && strcmp(m, "colour")) {
			lg(HIBR_LERR, "usage: console iconpen colour|auto|black|white");
			return 2;
		}
		cn_iconpen((unsigned)v << DP_ICSHIFT);
		return HIBR_OK;
	}
	/* console shadow [-p pane] row col h w kind width inset [colour]: a
	   shadow the terminal draws itself, SGR 66 (Blit ADR 0211). */
	if (!strcmp(sub, "shadow")) {
		unsigned v = DP_DEFAULT, bits;
		int r0 = 0, c0 = 0, r1 = 1 << 30, c1 = 1 << 30, orow = 0, ocol = 0;
		int a = 2, kind;

		if (!cn_need())
			return HIBR_FAIL;
		if (ac > 3 && !strcmp(av[2], "-p")) {
			cn_pane *p = cn_pfind(av[3]);

			if (!p) {
				lg(HIBR_LERR, "console shadow: %s: no such pane",
				   av[3]);
				return HIBR_FAIL;
			}
			orow = p->row - p->orow;
			ocol = p->col - p->ocol;
			r0 = p->row;
			c0 = p->col;
			r1 = p->row + p->h - 1;
			c1 = p->col + p->w - 1;
			a = 4;
		}
		if (ac < a + 7) {
			lg(HIBR_LERR, "usage: console shadow [-p pane] row col h w"
				      " kind width inset [colour]");
			return 2;
		}
		kind = atoi(av[a + 4]);
		if (kind < 1 || kind > 5) {
			lg(HIBR_LERR, "console shadow: %s: not a kind", av[a + 4]);
			return HIBR_FAIL;
		}
		if (ac > a + 7 && cn_colour(av[a + 7], &v) != HIBR_OK) {
			lg(HIBR_LERR, "console shadow: %s: not a colour", av[a + 7]);
			return HIBR_FAIL;
		}
		bits = (unsigned)kind << DP_SHSHIFT;
		if (atoi(av[a + 5]) == 1)
			bits |= DP_SHW1;
		if (atoi(av[a + 6]) == 0)
			bits |= DP_SHFLUSH;
		cn_shadow(orow + atoi(av[a]), ocol + atoi(av[a + 1]), atoi(av[a + 2]),
			  atoi(av[a + 3]), bits, v, r0, c0, r1, c1, a == 4);
		if (a == 2)
			cn_drawn++;
		return HIBR_OK;
	}
	/* console tint [-p pane] row col h w colour pct: blend colour into a
	   rectangle at pct percent, what is drawn there still readable
	   (Gitea #383). With -p, row and col are the pane's own and the
	   tint stops at its edge. */
	if (!strcmp(sub, "tint")) {
		unsigned v;
		int r0 = 0, c0 = 0, r1 = 1 << 30, c1 = 1 << 30, orow = 0, ocol = 0;
		int a = 2;

		if (!cn_need())
			return HIBR_FAIL;
		if (ac > 3 && !strcmp(av[2], "-p")) {
			cn_pane *p = cn_pfind(av[3]);

			if (!p) {
				lg(HIBR_LERR, "console tint: %s: no such pane",
				   av[3]);
				return HIBR_FAIL;
			}
			orow = p->row - p->orow;
			ocol = p->col - p->ocol;
			r0 = p->row;
			c0 = p->col;
			r1 = p->row + p->h - 1;
			c1 = p->col + p->w - 1;
			a = 4;
		}
		if (ac < a + 6) {
			lg(HIBR_LERR, "usage: console tint [-p pane] row col h w"
				      " colour pct");
			return 2;
		}
		if (cn_colour(av[a + 4], &v) != HIBR_OK) {
			lg(HIBR_LERR, "console tint: %s: not a colour", av[a + 4]);
			return HIBR_FAIL;
		}
		cn_tint(orow + atoi(av[a]), ocol + atoi(av[a + 1]), atoi(av[a + 2]),
			atoi(av[a + 3]), v, atoi(av[a + 5]), r0, c0, r1, c1);
		if (a == 2)
			cn_drawn++;
		return HIBR_OK;
	}
	if (!strcmp(sub, "imgdetail")) {
		const char *m = ac > 2 ? av[2] : "";

		if (!*m) {
			const char *now = cn_imghalf == CN_DETAIL_HALF ? "half" :
					  cn_imghalf == CN_DETAIL_FULL ? "full" :
					  "auto";

			hibr_ret(s, now);
			if (!s->bind)
				printf("%s\n", now);
			return HIBR_OK;
		}
		if (!strcmp(m, "half"))
			cn_imghalf = CN_DETAIL_HALF;
		else if (!strcmp(m, "full"))
			cn_imghalf = CN_DETAIL_FULL;
		else if (!strcmp(m, "auto"))
			cn_imghalf = CN_DETAIL_AUTO;
		else {
			lg(HIBR_LERR, "usage: console imgdetail auto|full|half");
			return 2;
		}
		return HIBR_OK;
	}
	if (!strcmp(sub, "filmdetail")) {
		const char *m = ac > 2 ? av[2] : "";

		if (!*m) {
			const char *now = cn_filmhalf ? "half" : "full";

			hibr_ret(s, now);
			if (!s->bind)
				printf("%s\n", now);
			return HIBR_OK;
		}
		if (!strcmp(m, "half"))
			cn_filmhalf = 1;
		else if (!strcmp(m, "full"))
			cn_filmhalf = 0;
		else {
			lg(HIBR_LERR, "usage: console filmdetail full|half");
			return 2;
		}
		return HIBR_OK;
	}
	if (!strcmp(sub, "imgcomp")) {
		const char *m = ac > 2 ? av[2] : "";

		if (!*m) {
			const char *now = cn_imgcomp == CN_COMP_PNG ? "png" :
					  cn_imgcomp == CN_COMP_ZLIB ? "zlib" :
					  "off";

			hibr_ret(s, now);
			if (!s->bind)
				printf("%s\n", now);
			return HIBR_OK;
		}
		if (!strcmp(m, "zlib"))
			cn_imgcomp = CN_COMP_ZLIB;
		else if (!strcmp(m, "png"))
			cn_imgcomp = CN_COMP_PNG;
		else if (!strcmp(m, "off") || !strcmp(m, "none"))
			cn_imgcomp = CN_COMP_NONE;
		else {
			lg(HIBR_LERR, "usage: console imgcomp zlib|png|off");
			return 2;
		}
		return HIBR_OK;
	}
	/* Whether a window's picture may go out as the part that changed,
	   edited in place (Gitea #404): auto is what the terminal answered,
	   which inside hold is hold's own emulator, so a held desktop says on
	   or off from `hold edits`. whole is on, and a picture changed over
	   most of itself goes as an edit of all of it into the same image,
	   which a held desktop says from `hold frames`. With no argument, what it is now: on or
	   off, and auto in brackets when that is where it came from. */
	if (!strcmp(sub, "imgedit")) {
		const char *m = ac > 2 ? av[2] : "";
		int was;

		if (!*m) {
			const char *now = cn_imgedit < 0
				? (cn_canwhole() ? "whole (auto)"
				   : cn_canedit() ? "on (auto)" : "off (auto)")
				: cn_imgedit == 2 ? "whole"
				: cn_imgedit ? "on" : "off";

			hibr_ret(s, now);
			if (!s->bind)
				printf("%s\n", now);
			return HIBR_OK;
		}
		was = cn_canedit();
		if (!strcmp(m, "on"))
			cn_imgedit = 1;
		else if (!strcmp(m, "off"))
			cn_imgedit = 0;
		else if (!strcmp(m, "whole"))
			cn_imgedit = 2;
		else if (!strcmp(m, "auto"))
			cn_imgedit = -1;
		else {
			lg(HIBR_LERR, "usage: console imgedit on|whole|off|auto");
			return 2;
		}
		if (was && !cn_canedit())
			cn_imgunedit();
		return HIBR_OK;
	}
	/* The person's own glyph sets in the Blit this console draws straight
	   onto (Blit ADR 0245), where nothing is between: `console glyphs
	   sync` opens the frame socket if it is not and brings that Blit up to
	   date, a rescan of its system sources first; `console glyphs` is what
	   it was last read to hold, "id version scope via state release" a
	   set. Status 1 where there is no such socket, or it speaks no glyph
	   sets: a held console's displays are hold's (`hold glyphs`). */
	if (!strcmp(sub, "glyphs")) {
		const char *m = ac > 2 ? av[2] : "";
		str o;

		if (!strcmp(m, "sync")) {
			if (cn_dbfon(s, "") < 0 || bf_ver < 6)
				return HIBR_FAIL;
			bf_glsync(1);
			return HIBR_OK;
		}
		if (*m) {
			lg(HIBR_LERR, "usage: console glyphs [sync]");
			return 2;
		}
		s_init(&o);
		s_cat(&o, bf_glreport());
		while (o.n && o.p[o.n - 1] == '\n')
			o.p[--o.n] = 0;
		hibr_ret(s, o.p ? o.p : "");
		if (!s->bind && o.n)
			printf("%s\n", o.p);
		s_free(&o);
		return HIBR_OK;
	}
	/* Whether a window's picture goes by descriptor (Blit ADR 0202): auto
	   straight to the Blit session this environment names, when nothing is
	   between; hold through the server of the session this program is in,
	   which a held desktop says from `hold descriptors`; off never. With no
	   argument, which of those is in force. Leaving one drops what went
	   that way, so each such picture is placed again on the terminal. */
	if (!strcmp(sub, "imgfd")) {
		const char *m = ac > 2 ? av[2] : "";
		int was = cn_imgfd;

		if (!*m) {
			const char *now = cn_imgfd < 0 ? "auto"
					  : cn_imgfd ? "hold" : "off";

			hibr_ret(s, now);
			if (!s->bind)
				printf("%s\n", now);
			return HIBR_OK;
		}
		if (!strcmp(m, "hold"))
			cn_imgfd = 1;
		else if (!strcmp(m, "off"))
			cn_imgfd = 0;
		else if (!strcmp(m, "auto"))
			cn_imgfd = -1;
		else {
			lg(HIBR_LERR, "usage: console imgfd hold|off|auto");
			return 2;
		}
		if (was != cn_imgfd)
			cn_imgfddrop();
		return HIBR_OK;
	}
	/* Blit's performance panel (Blit ADR 0203): hud answers on while it
	   asks for this desktop's status and off otherwise, and status sends
	   it -- each argument a line, at most eight of 64 bytes -- straight to
	   the Blit session this environment names, or through hold's server
	   to every display whose Blit asked. Fails when it went nowhere. */
	if (!strcmp(sub, "hud")) {
		const char *a = cn_hudon(s) ? "on" : "off";

		hibr_ret(s, a);
		if (!s->bind)
			printf("%s\n", a);
		return HIBR_OK;
	}
	if (!strcmp(sub, "status")) {
		str t;
		int i, ok;

		if (ac < 3) {
			lg(HIBR_LERR, "usage: console status LINE...");
			return 2;
		}
		s_init(&t);
		for (i = 2; i < ac; i++) {
			s_cat(&t, av[i]);
			s_ch(&t, '\n');
		}
		ok = cn_status(s, t.p, t.n);
		s_free(&t);
		return ok ? HIBR_OK : HIBR_FAIL;
	}
	if (!strcmp(sub, "behind")) {
		/* While this is on, a write at absolute coordinates skips any
		   cell a pane covers -- so the wallpaper paints around the
		   windows instead of over them, and that goes for the picture
		   too, since the img module draws through the same put. A
		   menu dropping over a window, or anything drawn through a
		   pane, is unaffected. */
		if (!cn_need())
			return HIBR_FAIL;
		cn_behind(ac > 2 && (!strcmp(av[2], "on") ||
				     !strcmp(av[2], "1")));
		return HIBR_OK;
	}
	/* A rectangle composited over the screen at every flush and never
	   written into it: the outline a window is dragged by. Moving it
	   costs its own edge, the cells it leaves paint themselves back,
	   and nothing has to be drawn for it -- which is the whole point. */
	if (!strcmp(sub, "outline")) {
		if (!cn_need())
			return HIBR_FAIL;
		if (ac == 3 && !strcmp(av[2], "off")) {
			cn_olay.on = 0;
			return HIBR_OK;
		}
		if (ac < 13) {
			lg(HIBR_LERR, "usage: console outline row col h w colour "
			   "tl h tr v bl br [title] | off");
			return HIBR_FAIL;
		}
		if (cn_colour(av[6], &fg) != HIBR_OK) {
			lg(HIBR_LERR, "console outline: %s: not a colour", av[6]);
			return HIBR_FAIL;
		}
		cn_olay.r = atoi(av[2]);
		cn_olay.c = atoi(av[3]);
		cn_olay.h = atoi(av[4]);
		cn_olay.w = atoi(av[5]);
		cn_olay.fg = fg;
		cn_olay.tl = cn_olglyph(av[7]);
		cn_olay.hz = cn_olglyph(av[8]);
		cn_olay.tr = cn_olglyph(av[9]);
		cn_olay.vt = cn_olglyph(av[10]);
		cn_olay.bl = cn_olglyph(av[11]);
		cn_olay.br = cn_olglyph(av[12]);
		cn_oltitle(ac > 13 ? av[13] : "");
		cn_olay.on = cn_olay.h >= 2 && cn_olay.w >= 2;
		return HIBR_OK;
	}
	/* Rectangle copies for a moved pane (Gitea #337): auto by default,
	   on or off to force either; asked with nothing, whether one would be
	   sent now. */
	if (!strcmp(sub, "copy")) {
		if (ac > 2) {
			if (!strcmp(av[2], "on"))
				cn_copym = 1;
			else if (!strcmp(av[2], "off"))
				cn_copym = 2;
			else if (!strcmp(av[2], "auto"))
				cn_copym = 0;
			else {
				lg(HIBR_LERR, "usage: console copy [auto|on|off]");
				return 2;
			}
			return HIBR_OK;
		}
		hibr_ret(s, cn_copyok() ? "on" : "off");
		if (!s->bind)
			printf("%s\n", cn_copyok() ? "on" : "off");
		return HIBR_OK;
	}
	/* Whether a pane's last move was sent as a copy. */
	if (!strcmp(sub, "copied")) {
		cn_pane *p;

		if (ac < 3) {
			lg(HIBR_LERR, "usage: console copied pane");
			return 2;
		}
		p = cn_pfind(av[2]);
		return p && p->copied ? HIBR_OK : HIBR_FAIL;
	}
	if (!strcmp(sub, "waiting"))
		return cn_waiting() ? HIBR_OK : HIBR_FAIL;
	/* See cn_drawn: writes made at absolute coordinates, not through a
	   pane. The desktop reads it either side of the overlays it draws over
	   everything else, so the frame after one has drawn is a full one --
	   nothing else would repaint what a note or a menu covered. */
	if (!strcmp(sub, "drawn")) {
		s_init(&k);
		s_num(&k, (long)cn_drawn);
		hibr_ret(s, k.p);
		if (!s->bind)
			printf("%s\n", k.p);
		s_free(&k);
		return HIBR_OK;
	}
	if (!strcmp(sub, "consumed")) {
		s_init(&k);
		s_num(&k, (long)cn_eaten);
		hibr_ret(s, k.p);
		if (!s->bind)
			printf("%s\n", k.p);
		s_free(&k);
		return HIBR_OK;
	}
	if (!strcmp(sub, "shade")) {
		unsigned v;
		int pct = ac > 3 ? atoi(av[3]) : 55, i;
		if (ac < 3) {
			lg(HIBR_LERR, "usage: console shade colour [pct]");
			return 2;
		}
		if (cn_colour(av[2], &v) != HIBR_OK || !(v & DP_RGB)) {
			lg(HIBR_LERR, "console shade: %s: not a #rrggbb colour",
			   av[2]);
			return HIBR_FAIL;
		}
		if (pct < 0)
			pct = 0;
		if (pct > 100)
			pct = 100;
		v = cn_dim1(v, pct, 0);
		s_init(&k);
		s_ch(&k, '#');
		for (i = 20; i >= 0; i -= 4)
			s_ch(&k, "0123456789abcdef"[(v >> i) & 0xF]);
		hibr_ret(s, k.p);
		if (!s->bind)
			printf("%s\n", k.p);
		s_free(&k);
		return HIBR_OK;
	}
	if (!strcmp(sub, "shot")) {
		const char *fm = "ansi";
		int i = 2, q[4] = { 0, 0, 0, 0 }, k = 0;

		if (i + 1 < ac && !strcmp(av[i], "-f")) {
			fm = av[i + 1];
			i += 2;
		}
		if (i >= ac) {
			lg(HIBR_LERR, "usage: console shot [-f ansi|html|text] file "
				      "[row col h w]");
			return 2;
		}
		for (k = 0; k < 4 && i + 1 + k < ac; k++)
			q[k] = atoi(av[i + 1 + k]);
		return cn_shot(av[i], fm, q[0], q[1], q[2], q[3]);
	}
	/* What is drawn next is a layer over what was drawn before it: a
	   window, the bar, a menu. A translucent write shows what an earlier
	   layer drew under it this frame, and never its own layer's cells --
	   a window's terminal is not translucent over the window's own face.
	   A named layer, a window, keeps what was beneath its cells for a
	   frame nothing under it is drawn; `forget` drops all of that, for a
	   frame that draws every window again after they have moved. */
	if (!strcmp(sub, "layer")) {
		if (ac > 2 && !strcmp(av[2], "forget"))
			cn_layerforget(ac > 6 ? atoi(av[3]) : 0,
				       ac > 6 ? atoi(av[4]) : 0,
				       ac > 6 ? atoi(av[5]) : 0,
				       ac > 6 ? atoi(av[6]) : 0);
		else
			cn_layer(ac > 2 ? av[2] : 0);
		return HIBR_OK;
	}
	/* How translucent the writes that follow are, over a picture drawn
	   under the text: a cell written with no background colour of its own
	   takes the picture's colour at this percentage over the colour given
	   here, a tint of it, or scaled towards black with none given, which
	   is what lets a window show the wallpaper through it (Gitea #184). A
	   cell has no alpha, so the colour is computed; with no picture under it
	   nothing changes, so a caller needs no branch of its own for a glyph
	   wallpaper or a terminal that cannot place pixels. */
	if (!strcmp(sub, "translucent")) {
		const char *m = ac > 2 ? av[2] : "";

		if (!*m) {
			str now;

			s_init(&now);
			s_num(&now, cn_translucent(-1, DP_DEFAULT));
			hibr_ret(s, now.p);
			if (!s->bind)
				printf("%s\n", now.p);
			s_free(&now);
			return HIBR_OK;
		}
		fg = DP_DEFAULT;
		if (ac > 3 && cn_colour(av[3], &fg) != HIBR_OK) {
			lg(HIBR_LERR, "console translucent: %s: not a colour",
			   av[3]);
			return HIBR_FAIL;
		}
		cn_translucent(!strcmp(m, "off") ? 0 : atoi(m), fg);
		if (ac > 4) {
			unsigned mt;

			if (cn_colour(av[4], &mt) != HIBR_OK) {
				lg(HIBR_LERR, "console translucent: %s: not a "
					      "colour", av[4]);
				return HIBR_FAIL;
			}
			cn_transmatch(mt);
		}
		if (cn_hl) {
			unsigned tfb, tmat;

			cn_transget(&tfb, &tmat);
			cw_tsnow(cn_translucent(-1, DP_DEFAULT), tfb, tmat);
		}
		return HIBR_OK;
	}
	/* What the terminal said its own background is, and whether it said
	   it at all -- `#rrggbb answered` or `#000000 assumed`. A colour
	   that equals this one is the one colour a cell cannot be painted
	   over a picture drawn under the text (Gitea #215), so this is what
	   a test asks to know the display learned it. */
	if (!strcmp(sub, "termbg")) {
		int i;
		str o;

		s_init(&o);
		s_ch(&o, '#');
		for (i = 16; i >= 0; i -= 8) {
			static const char hx[] = "0123456789abcdef";
			unsigned v = (cn_termbg() >> i) & 0xFF;

			s_ch(&o, hx[v >> 4]);
			s_ch(&o, hx[v & 15]);
		}
		s_cat(&o, cn_termbgok() ? " answered" : " assumed");
		hibr_ret(s, o.p);
		if (!s->bind)
			printf("%s\n", o.p);
		s_free(&o);
		return HIBR_OK;
	}
	if (!strcmp(sub, "darkdefault")) {
		if (ac < 4) {
			lg(HIBR_LERR, "usage: console darkdefault fg bg");
			return 2;
		}
		if (cn_colour(av[2], &fg) != HIBR_OK) {
			lg(HIBR_LERR, "console darkdefault: %s: not a colour",
			   av[2]);
			return HIBR_FAIL;
		}
		if (cn_colour(av[3], &bg) != HIBR_OK) {
			lg(HIBR_LERR, "console darkdefault: %s: not a colour",
			   av[3]);
			return HIBR_FAIL;
		}
		cn_setdim(fg, bg);
		return HIBR_OK;
	}
	if (!strcmp(sub, "cursor")) {
		if (ac > 2 && !strcmp(av[2], "off")) {
			cn_cursor(cn_crow, cn_ccol, 0);
			return HIBR_OK;
		}
		if (ac < 4) {
			lg(HIBR_LERR, "usage: console cursor row col | off");
			return 2;
		}
		cn_cursor(atoi(av[2]), atoi(av[3]), 1);
		return HIBR_OK;
	}
	if (!strcmp(sub, "cells"))
		return cw_verb(s, ac, av);
	if (!strcmp(sub, "ticks"))
		return ck_verb(s, ac, av);
	if (!strcmp(sub, "flush")) {
		if (!cn_need())
			return HIBR_FAIL;
		s_init(&k);
		s_num(&k, cn_flush());
		hibr_ret(s, k.p);
		s_free(&k);
		return HIBR_OK;
	}
	if (!strcmp(sub, "key")) {
		int r, q = 0, e = 0;
		/* -e: input that means nothing, a key let go, ends the wait
		   too, with no key. -q: a quiet wait, which ends on input, a resize or the time
		   running out, and not on a watched descriptor having
		   something to say -- for a caller that is deliberately not
		   reading it yet. */
		while (ac > 2 && (!strcmp(av[2], "-q") || !strcmp(av[2], "-e"))) {
			if (av[2][1] == 'q')
				q = 1;
			else
				e = 1;
			av++;
			ac--;
		}
		/* Not this process's terminal -- no display at all, as in an
		   app's own process (ADR 0050), or one inherited by a forked
		   child, whose reading would take its parent's keys -- the
		   wait is on the watched descriptors and the time, and ends
		   with no key: `console woke` says what is ready. */
		if (!cn_mine()) {
			cn_quiet = q;
			r = cn_bare(ac > 2 ? atoi(av[2]) : -1);
			cn_quiet = 0;
			if (r < 0) {
				lg(HIBR_LERR, "console: not open, and nothing watched to wait for");
				return 2;
			}
			return HIBR_FAIL;
		}
		s_init(&k);
		cn_quiet = q;
		cn_ends = e;
		r = cn_key(ac > 2 ? atoi(av[2]) : -1, &k);
		cn_quiet = cn_ends = 0;
		if (r == 1) {
			hibr_ret(s, k.p);
			if (!s->bind)
				printf("%s\n", k.p);
		}
		s_free(&k);
		return r == 1 ? HIBR_OK : HIBR_FAIL;
	}
	/* The refresh rate of each display (Gitea #534, Blit 0.3.98): `ask`
	   asks once a connection, and Blit says it again whenever it changes;
	   `gen` is a count that moves with every answer; alone, a line a
	   display, "row col mhz" in a held session or "* * mhz", or status 1
	   when none has come. */
	if (!strcmp(sub, "rate")) {
		if (ac >= 3 && !strcmp(av[2], "ask")) {
			cn_rateasked = 1;
			return cn_dsay(s, "DISPLAY rate") ? HIBR_OK : HIBR_FAIL;
		}
		s_init(&k);
		if (ac >= 3 && !strcmp(av[2], "gen")) {
			s_num(&k, cn_rategen);
		} else {
			if (!cn_rates.n) {
				s_free(&k);
				return HIBR_FAIL;
			}
			s_add(&k, cn_rates.p, cn_rates.n - 1);
		}
		hibr_ret(s, k.p);
		if (!s->bind)
			printf("%s\n", k.p);
		s_free(&k);
		return HIBR_OK;
	}
	/* Blit's keyboards (Gitea #529): `list` asks for them once a
	   connection and is answered with the list and after every change;
	   `current N` switches; alone, the list as last received -- "gen G",
	   "current N", a line a keyboard ("n layout variant name") and
	   "reserved ..." -- or status 1 when none has come. */
	if (!strcmp(sub, "keyboard")) {
		int r;

		if (ac >= 3 && !strcmp(av[2], "list")) {
			cn_kbasked = 1;
			return cn_dsay(s, "KEYBOARD list") ? HIBR_OK : HIBR_FAIL;
		}
		if (ac >= 4 && !strcmp(av[2], "current")) {
			s_init(&k);
			s_cat(&k, "KEYBOARD current ");
			s_num(&k, strtol(av[3], 0, 10));
			r = cn_dsay(s, k.p);
			s_free(&k);
			return r ? HIBR_OK : HIBR_FAIL;
		}
		if (ac >= 3 && !strcmp(av[2], "gen")) {
			s_init(&k);
			s_num(&k, cn_kbgen);
			hibr_ret(s, k.p);
			if (!s->bind)
				printf("%s\n", k.p);
			s_free(&k);
			return HIBR_OK;
		}
		if (cn_kbcur < 0)
			return HIBR_FAIL;
		s_init(&k);
		s_cat(&k, "gen ");
		s_num(&k, cn_kbgen);
		s_cat(&k, "\ncurrent ");
		s_num(&k, cn_kbcur);
		s_ch(&k, '\n');
		s_add(&k, cn_kbls.p ? cn_kbls.p : "", cn_kbls.n);
		s_cat(&k, "reserved ");
		s_add(&k, cn_kbres.p ? cn_kbres.p : "", cn_kbres.n);
		hibr_ret(s, k.p);
		if (!s->bind)
			printf("%s\n", k.p);
		s_free(&k);
		return HIBR_OK;
	}
	/* The chords the desktop keeps from programs' windows (Gitea #530):
	   `INPUT keep` to every display's Blit, the whole set each time,
	   which withholds them from every program's route. Status 1 where
	   no Blit is there to tell. */
	if (!strcmp(sub, "keep")) {
		int a, okk;

		s_init(&k);
		s_cat(&k, "INPUT keep");
		for (a = 2; a < ac; a++) {
			if (!*av[a] || strpbrk(av[a], " \t\r\n")) {
				lg(HIBR_LERR, "console keep: a chord with a blank in it");
				s_free(&k);
				return 2;
			}
			s_ch(&k, ' ');
			s_cat(&k, av[a]);
		}
		okk = cn_dsay(s, k.p);
		lg(HIBR_LDBG, "console: %s %s", k.p, okk ? "said" : "not said, no Blit");
		s_free(&k);
		return okk ? HIBR_OK : HIBR_FAIL;
	}
	/* Which chords are an input method's actions in programs' windows
	   (hibr-ime #1): `INPUT imekeys cycle=C back=C teach=C`, the whole set
	   each time, any absent and none clearing it. Blit hands such a key,
	   in order with the rest, to the compositor's input method rather
	   than to the program. Status 1 where no Blit is there to tell. */
	if (!strcmp(sub, "imekeys")) {
		int a, okk;

		s_init(&k);
		s_cat(&k, "INPUT imekeys");
		for (a = 2; a < ac; a++) {
			const char *eq = strchr(av[a], '=');

			if (!eq || eq == av[a] || !eq[1] || strpbrk(av[a], " \t\r\n")) {
				lg(HIBR_LERR, "console imekeys: %s is not action=chord", av[a]);
				s_free(&k);
				return 2;
			}
			s_ch(&k, ' ');
			s_cat(&k, av[a]);
		}
		okk = cn_dsay(s, k.p);
		lg(HIBR_LDBG, "console: %s %s", k.p, okk ? "said" : "not said, no Blit");
		s_free(&k);
		return okk ? HIBR_OK : HIBR_FAIL;
	}
	if (!strcmp(sub, "keyphases")) {
		if (!cn_need())
			return HIBR_FAIL;
		if (ac < 3)
			return cn_kbdon ? HIBR_OK : HIBR_FAIL;
		return cn_kphases(!strcmp(av[2], "on")) ? HIBR_OK : HIBR_FAIL;
	}
	/* Watch the modifiers in MASK (kitty's bits: alt 2, ctrl 4, super 8)
	   for letting go: the next time the last of them goes up, the key
	   read is `modup`, once. Answers `held` while they are down, `up`
	   when they already are, and `none` where the terminal reports no
	   releases -- the caller then keeps a pause in its place. `off`
	   stops watching. */
	if (!strcmp(sub, "modwatch")) {
		extern unsigned cn_modsnow, cn_modwatch;
		unsigned m;
		const char *a;

		if (ac < 3) {
			lg(HIBR_LERR, "usage: console modwatch MASK|off");
			return 2;
		}
		m = strcmp(av[2], "off") ? (unsigned)strtoul(av[2], 0, 10) & 63 : 0;
		if (!m || !cn_kbdon || !cn_modseen) {
			cn_modwatch = 0;
			a = m ? "none" : "off";
		} else if (cn_modsnow & m) {
			cn_modwatch = m;
			a = "held";
		} else {
			cn_modwatch = 0;
			a = "up";
		}
		lg(HIBR_LDBG, "console: modwatch %u: %s", m, a);
		hibr_ret(s, a);
		if (!s->bind)
			printf("%s\n", a);
		return HIBR_OK;
	}
	if (!strcmp(sub, "keyinfo")) {
		static const char *const ph[] = { "press", "press", "repeat", "release" };
		s_init(&k);
		s_cat(&k, ph[cn_kev >= 1 && cn_kev <= 3 ? cn_kev : 1]);
		s_ch(&k, ' ');
		s_num(&k, (long)cn_kcode);
		s_ch(&k, ' ');
		s_num(&k, (long)cn_kbase);
		s_ch(&k, ' ');
		s_num(&k, (long)cn_kmods);
		hibr_ret(s, k.p);
		if (!s->bind)
			printf("%s\n", k.p);
		s_free(&k);
		return HIBR_OK;
	}
	if (!strcmp(sub, "watching")) {
		int *fds;
		size_t n = cn_wlist(&fds), i;

		s_init(&k);
		for (i = 0; i < n; i++)
			s_fmt(&k, "%s%d%s", i ? " " : "", fds[i],
			      cn_wmuted(fds[i]) ? ":muted" : "");
		hibr_ret(s, k.p ? k.p : "");
		if (!s->bind)
			printf("%s\n", k.p ? k.p : "");
		s_free(&k);
		return HIBR_OK;
	}
	if (!strcmp(sub, "woke")) {
		s_init(&k);
		cn_woke(&k, ac - 2, av + 2);
		hibr_ret(s, k.p ? k.p : "");
		if (!s->bind && k.p)
			printf("%s\n", k.p);
		s_free(&k);
		return HIBR_OK;
	}
	if (!strcmp(sub, "watch") || !strcmp(sub, "unwatch")) {
		/* -i: watched as input, which ends even a quiet wait, as a
		   key does -- an app's request socket, which must not sit out
		   a frame the output cap is holding. A plain watch of one
		   already watched leaves its class as it was. */
		if (ac == 4 && sub[0] == 'w' && !strcmp(av[2], "-i")) {
			cn_watchin(atoi(av[3]), 1, 0);
			return HIBR_OK;
		}
		if (ac < 3) {
			lg(HIBR_LERR, "usage: console %s [-i] fd", sub);
			return 2;
		}
		if (sub[0] == 'w')
			cn_watchadd(atoi(av[2]));
		else
			cn_watchdel(atoi(av[2]));
		return HIBR_OK;
	}
	if (!strcmp(sub, "pane")) {
		const char *verb = ac > 2 ? av[2] : "";
		cn_pane *p;
		size_t i;

		if (ac == 3 && !strcmp(verb, "clear")) {
			cn_pclear();
			return HIBR_OK;
		}
		if (ac == 3 && !strcmp(verb, "list")) {
			s_init(&k);
			for (i = 0; i < cn_panes.n; i++) {
				if (i)
					s_ch(&k, ' ');
				s_cat(&k, ((cn_pane *)cn_panes.p[i])->nm);
			}
			hibr_ret(s, k.p ? k.p : "");
			if (!s->bind && k.p)
				printf("%s\n", k.p);
			s_free(&k);
			return HIBR_OK;
		}
		/* `pane top name [on|off]`: above everything, its cells
		   written only through it. */
		/* Where the pane's own coordinates start inside it, kept until
		   it is changed: a window with no border has its content's
		   first row and column on its edge. */
		if (ac == 6 && !strcmp(verb, "origin")) {
			p = cn_pfind(av[3]);
			if (!p) {
				lg(HIBR_LERR, "console pane origin: %s: no "
					      "such pane", av[3]);
				return HIBR_FAIL;
			}
			p->orow = atoi(av[4]);
			p->ocol = atoi(av[5]);
			return HIBR_OK;
		}
		if ((ac == 4 || ac == 5) && !strcmp(verb, "top")) {
			p = cn_pfind(av[3]);
			if (!p) {
				lg(HIBR_LERR, "console pane top: %s: no such "
					      "pane", av[3]);
				return HIBR_FAIL;
			}
			p->top = ac == 4 || strcmp(av[4], "off");
			cn_tok = 0;
			lg(HIBR_LDBG, "pane %s top %d", p->nm, p->top);
			return HIBR_OK;
		}
		if (ac == 4 && (!strcmp(verb, "raise") ||
				!strcmp(verb, "lower") ||
				!strcmp(verb, "drop"))) {
			if (!strcmp(verb, "drop"))
				return cn_pdrop(av[3]) ? HIBR_OK : HIBR_FAIL;
			p = cn_pfind(av[3]);
			if (!p) {
				lg(HIBR_LERR, "console pane %s: %s: no such "
					      "pane", verb, av[3]);
				return HIBR_FAIL;
			}
			if (!strcmp(verb, "raise"))
				cn_praise(p);
			else
				cn_plower(p);
			return HIBR_OK;
		}
		if (ac == 3) {
			p = cn_pfind(verb);
			if (!p)
				return HIBR_FAIL;
			s_init(&k);
			s_num(&k, (long)p->row);
			s_ch(&k, ' ');
			s_num(&k, (long)p->col);
			s_ch(&k, ' ');
			s_num(&k, (long)p->h);
			s_ch(&k, ' ');
			s_num(&k, (long)p->w);
			hibr_ret(s, k.p);
			if (!s->bind)
				printf("%s\n", k.p);
			s_free(&k);
			return HIBR_OK;
		}
		if (ac < 7) {
			lg(HIBR_LERR, "usage: console pane name row col h w, "
				      "or pane origin name row col, "
				      "or pane raise|lower|drop name, "
				      "or pane top name [on|off], "
				      "or pane list|clear");
			return 2;
		}
		/* A place or size that is not a number is refused: read as 0
		   it made a pane of nothing for a window that had gone, drawn
		   every frame (Gitea #552). */
		for (i = 3; i < 7; i++)
			if (!cn_isint(av[i])) {
				lg(HIBR_LERR, "console pane %s: %s is not a "
					      "number", av[2], av[i][0] ?
					      av[i] : "''");
				return HIBR_FAIL;
			}
		cn_pset(av[2], atoi(av[3]), atoi(av[4]), atoi(av[5]),
			atoi(av[6]));
		return HIBR_OK;
	}
	if (!strcmp(sub, "hit")) {
		cn_pane *p;

		if (ac < 4) {
			lg(HIBR_LERR, "usage: console hit row col");
			return 2;
		}
		p = cn_phit(atoi(av[2]), atoi(av[3]));
		if (!p) {
			hibr_ret(s, "");
			return HIBR_FAIL;
		}
		hibr_ret(s, p->nm);
		if (!s->bind)
			printf("%s\n", p->nm);
		return HIBR_OK;
	}
	lg(HIBR_LERR, "console: %s: unknown subcommand", sub);
	return HIBR_FAIL;
}

static const dp_api console_api = {
	cn_open, cn_close, cn_dpopen, cn_size, cn_resized, cn_pen,
	cn_clear, cn_put, cn_fill, cn_cursor, cn_flush, cn_key,
	cn_colour, cn_attr, cn_mouseon, cn_prect, cn_link, cn_image, cn_cellpx,
	cn_imgkeep
};

static const dps_api console_scroll = { cn_vscroll };
static const dpc_api console_face = { cn_face };
static const dpo_api console_over = { cn_over, cn_overpx };
static const dpf_api console_frames = { cn_dcan, cn_dplace, cn_dframe,
					cn_ddrop, cn_danswers, cn_fdhook,
					cn_fdunhook, cn_dinput, cn_dsub, cn_dcrop };

/* Offer the drawing table to whatever else wants to draw, and beside it the
   scroll hint a terminal window gives -- which nothing autoloads by name,
   since a descriptor names one interface: it is asked for only after
   "display", by which time this module has offered both. */
int cn_ini(sh *s)
{
	int r = hibr_provide(s, "display", DP_API_VER, (void *)&console_api);

	if (r == HIBR_OK) {
		hibr_provide(s, "scroll", DPS_API_VER, (void *)&console_scroll);
		hibr_provide(s, "dpface", DPC_API_VER, (void *)&console_face);
		hibr_provide(s, "dpover", DPO_API_VER, (void *)&console_over);
		hibr_provide(s, "dpframes", DPF_API_VER,
			     (void *)&console_frames);
	}
	return r;
}

/* Put the terminal back and release everything the screen held. */
void cn_fini(sh *s)
{
	cn_close(s);
	cw_fin();
	ck_clear(0);
	cn_pclear();
	cn_gfree(&cn_back);
	cn_linkfree();
	{
		extern cn_grid cn_front;
		cn_gfree(&cn_front);
	}
	s_free(&cn_pend);
	cn_pendo = 0;
	cn_watchfree();
	hibr_unprovide(s, "dpframes");
	hibr_unprovide(s, "dpover");
	hibr_unprovide(s, "dpface");
	hibr_unprovide(s, "scroll");
	hibr_unprovide(s, "display");
}

const hibr_bi console_bi[] = {
	{ "console", m_console, "draw text cells on the whole terminal" },
	HIBR_BI_END
};

HIBR_MODULE_P("console", "1.0",
	      "a text display: cells, panes and decoded keys", console_bi,
	      cn_ini, cn_fini, "display");
