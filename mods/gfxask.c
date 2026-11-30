#define _GNU_SOURCE
#include <errno.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <time.h>
#include <unistd.h>

#include "gfxask.h"
#include "display.h"

/* gfxask -- what a terminal says it draws. See gfxask.h. */

const char gx_ask[] = "\033_Gi=4201,s=1,v=1,a=q,t=d,f=24;AAAA\033\\"
		       "\033_Gi=4202,s=1,v=1,a=t,t=d,f=24;AAAA\033\\"
		       "\033_Ga=f,r=1,i=4202,x=0,y=0,s=1,v=1,f=24;AAAA\033\\\033[?u"
		       "\033[?1016$p\033[?7701$p\033]22;?none\033\\\033P+q626365\033\\"
		       "\033P+q726570\033\\\033P+q524742\033\\"
		       "\033P+q636f6c6f7273\033\\\033P+q466e74\033\\"
		       "\033P+q466e7473\033\\\033[>q\033[c";

/* An APC at the front of p, and what kitty's own `OK` in it answers: 1 for
   the picture query (i=4201), 2 for the edit probe's picture (i=4202, which
   answers OK once for being sent and once more for being edited in place,
   a=f -- Gitea #404), 0 for anything else. */
int gx_apc(const char *p, size_t n, size_t max, size_t *used, int *kit)
{
	size_t i, end = 0;

	*kit = 0;
	for (i = 2; i < n; i++) {
		if ((unsigned char)p[i] != 27)
			continue;
		if (i + 1 >= n)
			return 0;
		if (p[i + 1] != '\\')
			return -1;
		end = i;
		break;
	}
	if (!end)
		return n < max ? 0 : -1;
	*used = end + 2;
	if (end > 2 && p[2] == 'G' && memmem(p + 2, end - 2, ";OK", 3))
		*kit = memmem(p + 2, end - 2, "i=4202", 6) ? 2 : 1;
	return 2;
}

/* A private report at the front of p, and whether it is the device
   attributes, and whether those say sixel and the rectangle copy (feature
   28, DECCRA: Gitea #337), or the keyboard protocol's own answer. */
int gx_report(const char *p, size_t n, size_t max, size_t *used, int *da,
	      int *sixel, int *kbd, int *copy, int *mpix, int *lock)
{
	size_t i;
	int six = 0, cp = 0, v = -1, first = -1, dollar = 0;

	*da = 0;
	*sixel = 0;
	*kbd = 0;
	*copy = 0;
	*mpix = -1;
	*lock = -1;
	for (i = 3; i < n; i++) {
		if (p[i] >= '0' && p[i] <= '9') {
			v = (v < 0 ? 0 : v * 10) + (p[i] - '0');
			continue;
		}
		if (p[i] == ';') {
			if (first < 0)
				first = v;
			if (v == 4)
				six = 1;
			if (v == 28)
				cp = 1;
			v = -1;
			continue;
		}
		if (p[i] == '$')
			dollar = 1;
		if (p[i] >= '@' && p[i] <= '~')
			break;
		if (p[i] == ':' || p[i] == '$' || p[i] == ' ')
			continue;
		return -1;
	}
	if (i >= n)
		return n < max ? 0 : -1;
	*used = i + 1;
	if (p[i] == 'c') {
		*da = 1;
		*sixel = six || v == 4;
		*copy = cp || v == 28;
	}
	if (p[i] == 'u')
		*kbd = 1;
	/* DECRPM, CSI ? mode ; state $ y: 1 set, 2 reset, 3 and 4 the same
	   permanently, 0 a mode the terminal does not know. */
	if (p[i] == 'y' && dollar && first == 1016)
		*mpix = v >= 1 && v <= 4;
	/* And for 7701, Blit's pointer lock (hibr Gitea #379): the state
	   itself, since an unasked `2` while a lock is held is Blit saying it
	   has taken the pointer back. */
	if (p[i] == 'y' && dollar && first == 7701 && v >= 0)
		*lock = v;
	return 2;
}

/* An OSC at the front of p, and when it is the pointer-shape query's answer
   (OSC 22, `1` or `0` for the one name asked), that answer in *ptr. Every
   other OSC is taken and ignored: an answer is never a key. */
int gx_osc(const char *p, size_t n, size_t max, size_t *used, int *ptr)
{
	size_t i, end = 0, skip = 0;

	for (i = 2; i < n; i++) {
		if ((unsigned char)p[i] == 7) {
			end = i;
			skip = 1;
			break;
		}
		if ((unsigned char)p[i] == 27) {
			if (i + 1 >= n)
				return 0;
			if (p[i + 1] != '\\')
				return -1;
			end = i;
			skip = 2;
			break;
		}
	}
	if (!skip)
		return n < max ? 0 : -1;
	*used = end + skip;
	if (end >= 6 && !memcmp(p + 2, "22;", 3))
		*ptr = p[5] == '1';
	return 2;
}

/* A hex digit's value, -1 for none. */
int gx_hexv(int c)
{
	if (c >= '0' && c <= '9')
		return c - '0';
	if (c >= 'a' && c <= 'f')
		return c - 'a' + 10;
	if (c >= 'A' && c <= 'F')
		return c - 'A' + 10;
	return -1;
}

/* A gx_tcap that has heard nothing. */
void gx_tcinit(gx_tcap *tc)
{
	tc->bce = tc->rep = tc->rgb = -1;
	tc->colors = -1;
	tc->blit = -1;
	tc->fnt = -1;
	tc->fnts = 0;
}

/* Let go of what a gx_tcap holds. */
void gx_tcfree(gx_tcap *tc)
{
	free(tc->fnts);
	tc->fnts = 0;
}

/* A DCS at the front of p, and when it is XTGETTCAP's answer, what it says
   about the capability asked: `1+r<name>[=<value>]` yes, `0+r<name>` no,
   each in hex. bce, rep, RGB, Tc and Fnt are flags; colors is a count, its
   value a number written in hex digits; Fnts a list, kept as the text it
   is. Every other DCS is taken and ignored. */
int gx_dcs(const char *p, size_t n, size_t max, size_t *used, gx_tcap *tc)
{
	size_t i, e, k;
	long v = 0;
	int yes;

	for (i = 2; i + 1 < n; i++) {
		if ((unsigned char)p[i] != 27 || p[i + 1] != '\\')
			continue;
		*used = i + 2;
		if (i >= 9 && p[2] == '>' && p[3] == '|' && !strncmp(p + 4, "Blit(", 5))
			tc->blit = 1;
		if (i < 6 || (p[2] != '0' && p[2] != '1') || p[3] != '+' ||
		    p[4] != 'r')
			return 2;
		yes = p[2] == '1';
		for (e = 5; e < i && p[e] != '=' && p[e] != ';'; e++)
			;
		if (yes && e < i && p[e] == '=')
			for (k = e + 1; k + 1 < i; k += 2) {
				int hi = gx_hexv(p[k]), lo = gx_hexv(p[k + 1]);

				if (hi < 0 || lo < 0 || hi * 16 + lo < '0' ||
				    hi * 16 + lo > '9')
					break;
				v = v * 10 + (hi * 16 + lo - '0');
			}
		k = e - 5;
		if (k == 6 && !strncasecmp(p + 5, "626365", 6))
			tc->bce = yes;
		else if (k == 6 && !strncasecmp(p + 5, "726570", 6))
			tc->rep = yes;
		else if ((k == 6 && !strncasecmp(p + 5, "524742", 6)) ||
			 (k == 4 && !strncasecmp(p + 5, "5463", 4)))
			tc->rgb = yes;
		else if (k == 12 && !strncasecmp(p + 5, "636f6c6f7273", 12))
			tc->colors = yes ? v : 0;
		else if (k == 6 && !strncasecmp(p + 5, "466e74", 6))
			tc->fnt = yes;
		else if (k == 8 && !strncasecmp(p + 5, "466e7473", 8)) {
			str l;

			s_init(&l);
			if (yes && e < i && p[e] == '=')
				for (k = e + 1; k + 1 < i; k += 2) {
					int hi = gx_hexv(p[k]), lo = gx_hexv(p[k + 1]);

					if (hi < 0 || lo < 0 || !(hi * 16 + lo))
						break;
					s_ch(&l, (char)(hi * 16 + lo));
				}
			free(tc->fnts);
			tc->fnts = l.n ? l.p : 0;
			if (!l.n)
				s_free(&l);
		}
		return 2;
	}
	return n < max ? 0 : -1;
}

/* How many colours to send a terminal (Gitea #353). The name is the last
   resort and reads only what it says plainly: `256color` is 256, the Linux
   console and screen's own names without it are 16, and anything else is
   24-bit -- a terminal that answers nothing and names itself `xterm` may
   well be a truecolour one reached over ssh, where COLORTERM is dropped, and
   stepping it down would be a loss nobody asked for. */
int gx_depth(const gx_tcap *tc)
{
	const char *f = getenv("HIBR_COLOURS"), *ct = getenv("COLORTERM"),
		   *t = getenv("TERM");
	int n;

	if (f && *f) {
		n = atoi(f);
		if (n == 24 || n == 256 || n == 16 || n == 8)
			return n;
	}
	if (tc && tc->rgb == 1)
		return 24;
	if (ct && (!strcmp(ct, "truecolor") || !strcmp(ct, "24bit")))
		return 24;
	if (tc && tc->colors > 0)
		return tc->colors >= 256 ? 256 : tc->colors >= 16 ? 16 : 8;
	if (t && strstr(t, "256color"))
		return 256;
	if (t && (!strcmp(t, "linux") || !strncmp(t, "screen", 6) ||
		  !strncmp(t, "vt", 2)))
		return 16;
	return 24;
}

/* xterm's own sixteen, which is what an index below 16 means to a terminal
   that has not been told otherwise, and what the step-down aims at. */
static const unsigned gx_pal16[16] = {
	0x000000, 0xcd0000, 0x00cd00, 0xcdcd00, 0x0000ee, 0xcd00cd, 0x00cdcd,
	0xe5e5e5, 0x7f7f7f, 0xff0000, 0x00ff00, 0xffff00, 0x5c5cff, 0xff00ff,
	0x00ffff, 0xffffff
};

/* How far apart two colours look, near enough: squared distance with green
   weighted most and blue least, as the eye does. */
long gx_cdist(unsigned a, unsigned b)
{
	long dr = (long)((a >> 16) & 255) - (long)((b >> 16) & 255);
	long dg = (long)((a >> 8) & 255) - (long)((b >> 8) & 255);
	long db = (long)(a & 255) - (long)(b & 255);

	return 3 * dr * dr + 4 * dg * dg + 2 * db * db;
}

/* What an index of the 256 looks like, for stepping one down to 16. */
unsigned gx_idxrgb(int i)
{
	static const int lv[6] = { 0, 95, 135, 175, 215, 255 };

	if (i < 16)
		return gx_pal16[i];
	if (i < 232) {
		i -= 16;
		return ((unsigned)lv[i / 36] << 16) | ((unsigned)lv[i / 6 % 6] << 8) |
		       (unsigned)lv[i % 6];
	}
	i = 8 + (i - 232) * 10;
	return ((unsigned)i << 16) | ((unsigned)i << 8) | (unsigned)i;
}

/* The nearest of the 256 to a colour: the nearer of its cube point and its
   grey. */
int gx_near256(unsigned c)
{
	int r = (int)((c >> 16) & 255), g = (int)((c >> 8) & 255),
	    b = (int)(c & 255), ri, gi, bi, k, gy;

	ri = r < 48 ? 0 : r < 115 ? 1 : (r - 35) / 40;
	gi = g < 48 ? 0 : g < 115 ? 1 : (g - 35) / 40;
	bi = b < 48 ? 0 : b < 115 ? 1 : (b - 35) / 40;
	k = 16 + 36 * ri + 6 * gi + bi;
	gy = (r + g + b) / 3;
	gy = gy < 8 ? 0 : gy > 238 ? 23 : (gy - 8 + 5) / 10;
	if (gy > 23)
		gy = 23;
	return gx_cdist(c, gx_idxrgb(232 + gy)) < gx_cdist(c, gx_idxrgb(k)) ?
		       232 + gy : k;
}

/* The nearest of the first n of the standard sixteen. */
int gx_nearpal(unsigned c, int n)
{
	int i, best = 0;
	long d, bd = -1;

	for (i = 0; i < n; i++) {
		d = gx_cdist(c, gx_pal16[i]);
		if (bd < 0 || d < bd) {
			bd = d;
			best = i;
		}
	}
	return best;
}

void gx_sgrcol(str *b, unsigned v, int bgp, int depth)
{
	int i;

	if (v == DP_DEFAULT) {
		s_cat(b, bgp ? ";49" : ";39");
		return;
	}
	if ((v & DP_RGB) && (depth == 24 || depth == 0)) {
		s_cat(b, bgp ? ";48;2;" : ";38;2;");
		s_num(b, (long)((v >> 16) & 0xFF));
		s_ch(b, ';');
		s_num(b, (long)((v >> 8) & 0xFF));
		s_ch(b, ';');
		s_num(b, (long)(v & 0xFF));
		return;
	}
	i = (v & DP_RGB) ? -1 : (int)(v & 0xFF);
	if (depth == 256 || depth == 24 || depth == 0) {
		if (i < 0)
			i = gx_near256(v & 0xFFFFFF);
		s_cat(b, bgp ? ";48;5;" : ";38;5;");
		s_num(b, (long)i);
		return;
	}
	if (i < 0 || i >= depth)
		i = gx_nearpal(i < 0 ? v & 0xFFFFFF : gx_idxrgb(i), depth);
	s_ch(b, ';');
	s_num(b, (long)((i < 8 ? (bgp ? 40 : 30) : (bgp ? 100 : 90)) + i % 8));
}

/* Append the escape sequence that sets a whole pen, from a reset: the
   console's and hold's renderer's, written once (Gitea #356). */
void gx_sgr(str *b, unsigned fg, unsigned bg, unsigned at, unsigned ul,
	    int depth)
{
	unsigned fr = (at & DP_FRAME) >> DP_FRSHIFT;

	s_cat(b, "\033[0");
	if (at & DP_BOLD)
		s_cat(b, ";1");
	if (at & DP_DIM)
		s_cat(b, ";2");
	if (at & DP_ITAL)
		s_cat(b, ";3");
	if (at & DP_UNDER)
		s_cat(b, ";4");
	if (at & DP_BLINK)
		s_cat(b, ";5");
	if (at & DP_REV)
		s_cat(b, ";7");
	if (at & DP_STRIKE)
		s_cat(b, ";9");
	if (fr) {
		s_cat(b, ";51");
		if (fr != 1) {
			s_ch(b, ':');
			s_num(b, fr);
		}
	}
	if (at & DP_SHKIND) {
		s_cat(b, ";66:");
		s_num(b, (at & DP_SHKIND) >> DP_SHSHIFT);
		s_cat(b, at & DP_SHW1 ? ":1" : ":2");
		s_cat(b, at & DP_SHFLUSH ? ":0" : ":1");
	}
	if (at & DP_ICON) {
		s_cat(b, ";68:");
		s_num(b, (at & DP_ICON) >> DP_ICSHIFT);
	}
	gx_sgrcol(b, fg, 0, depth);
	gx_sgrcol(b, bg, 1, depth);
	gx_sgrul(b, ul);
	s_ch(b, 'm');
}

/* The line colour framing and underline are drawn in, SGR 58 in its colon
   form, which is the one terminals that know it agree on: nothing for the
   default, which the reset before it already put back. */
void gx_sgrul(str *b, unsigned v)
{
	if (v & DP_RGB) {
		s_cat(b, ";58:2::");
		s_num(b, (v >> 16) & 255);
		s_ch(b, ':');
		s_num(b, (v >> 8) & 255);
		s_ch(b, ':');
		s_num(b, v & 255);
	} else if (v & DP_PAL) {
		s_cat(b, ";58:5:");
		s_num(b, v & 255);
	}
}

/* From the pen the terminal has (have says whether that is known at all)
   to this one: only the colour that changed when the attributes are the
   same, the full reset form otherwise. A cell over a translucent window or
   a picture differs from the one before it in its background alone, and
   sending the reset, the attributes and the foreground again for each one
   was half of what such a cell cost. */
int gx_sgrto(str *b, unsigned fg, unsigned bg, unsigned at, unsigned ul,
	     int have, unsigned lfg, unsigned lbg, unsigned lat, unsigned lul,
	     int depth)
{
	size_t p;

	if (!have || at != lat || ul != lul) {
		gx_sgr(b, fg, bg, at, ul, depth);
		return 1;
	}
	s_cat(b, "\033[");
	p = b->n;
	if (fg != lfg)
		gx_sgrcol(b, fg, 0, depth);
	if (bg != lbg)
		gx_sgrcol(b, bg, 1, depth);
	if (b->n > p && b->p[p] == ';') {
		memmove(b->p + p, b->p + p + 1, b->n - p - 1);
		b->n--;
		b->p[b->n] = 0;
	}
	s_ch(b, 'm');
	return 0;
}

/* Forget every slot's face. */
void gx_facereset(gx_faces *fs)
{
	memset(fs->f, 0, sizeof fs->f);
	memset(fs->u, 0, sizeof fs->u);
	fs->t = 0;
}

/* Whether face is a number the list `N:ID,N:ID` names; any is, with no
   list. */
int gx_facein(const char *fnts, unsigned face)
{
	const char *q = fnts;
	char *e;
	unsigned long v;

	if (!fnts)
		return 1;
	while (*q) {
		v = strtoul(q, &e, 10);
		if (e != q && *e == ':' && v == face)
			return 1;
		q = strchr(q, ',');
		if (!q)
			break;
		q++;
	}
	return 0;
}

/* The slot face is bound to, binding the least recently used with FNT,
   `CSI slot ; number SP D`, when none is. */
int gx_faceslot(str *b, gx_faces *fs, unsigned face)
{
	int i, best = 1;

	for (i = 1; i <= 9; i++)
		if (fs->f[i] == face)
			break;
	if (i > 9) {
		for (i = 1; i <= 9; i++) {
			if (!fs->f[i]) {
				best = i;
				break;
			}
			if (fs->u[i] < fs->u[best])
				best = i;
		}
		i = best;
		fs->f[i] = (unsigned char)face;
		s_cat(b, "\033[");
		s_num(b, i);
		s_ch(b, ';');
		s_num(b, (long)face);
		s_cat(b, " D");
	}
	fs->u[i] = ++fs->t;
	return i;
}

void gx_faceto(str *b, gx_faces *fs, unsigned face, unsigned *last)
{
	if (!fs || !fs->on)
		face = 0;
	if (face == *last)
		return;
	if (!face) {
		s_cat(b, "\033[10m");
	} else {
		int sl = gx_faceslot(b, fs, face);

		s_cat(b, "\033[1");
		s_num(b, sl);
		s_ch(b, 'm');
	}
	*last = face;
}

/* One control sequence with a count, the count left out when it is 1:
   `CSI n f`. */
void gx_csin(str *b, long n, char f)
{
	s_cat(b, "\033[");
	if (n != 1)
		s_num(b, n);
	s_ch(b, f);
}

/* The cheapest way from where the cursor is (lr, lc; lr < 0, or lc past
   the last of cols columns, when it is not known) to row, col (Gitea
   #353): an absolute move, or a vertical one and a horizontal one -- a
   carriage return, a column, or a count forward or back. A scrolled screen
   of text has its changed cells scattered over every row, and one
   absolute move before each was 37% of what a scrolling terminal window
   cost a held display. A cursor past the last column is in the
   pending-wrap state, from which a relative move is not the same on every
   terminal, so only an absolute one goes. */
void gx_mvto(str *b, int lr, int lc, int row, int col, int cols)
{
	str v, h, a;

	if (lr == row && lc == col)
		return;
	s_init(&a);
	s_cat(&a, "\033[");
	s_num(&a, (long)(row + 1));
	s_ch(&a, ';');
	s_num(&a, (long)(col + 1));
	s_ch(&a, 'H');
	if (lr < 0 || lc < 0 || lc >= cols) {
		s_add(b, a.p, a.n);
		s_free(&a);
		return;
	}
	s_init(&v);
	s_init(&h);
	if (row > lr)
		gx_csin(&v, row - lr, 'B');
	else if (row < lr)
		gx_csin(&v, lr - row, 'A');
	if (col == 0 && lc != 0) {
		s_ch(&h, '\r');
	} else if (col != lc) {
		str g;

		gx_csin(&h, col > lc ? col - lc : lc - col, col > lc ? 'C' : 'D');
		s_init(&g);
		gx_csin(&g, col + 1, 'G');
		if (g.n < h.n) {
			h.n = 0;
			s_add(&h, g.p, g.n);
		}
		s_free(&g);
	}
	if (a.n <= v.n + h.n) {
		s_add(b, a.p, a.n);
	} else {
		if (v.n)
			s_add(b, v.p, v.n);
		if (h.n)
			s_add(b, h.p, h.n);
	}
	s_free(&a);
	s_free(&v);
	s_free(&h);
}

/* Milliseconds on a clock no one sets. */
long gx_now(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return (long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

/* Ask, read until the device attributes answer or the time is up, and keep
   whatever was not an answer. The wait is against a deadline rather than a
   count of reads: every read here can be interrupted, and restarting the
   wait per signal would make the bound meaningless. */
int gx_probe(int in, int out, long ms, str *rest, int *kbd, int *copy,
	     int *mpix, int *ptr, int *lock, int *edit, gx_tcap *tc)
{
	const char *f = getenv("HIBR_GFX");
	str b;
	size_t i, used, off = 0;
	long end, left;
	int kit = 0, da = 0, six = 0, k, s, d, r, kb, cy, mp, lk, force = -1;
	int eok = 0;
	ssize_t w;
	struct pollfd q;

	*kbd = 0;
	*copy = 0;
	*mpix = 0;
	*ptr = -1;
	*lock = 0;
	*edit = 0;
	gx_tcinit(tc);
	if (f && *f)
		force = !strcmp(f, "kitty") ? GX_KITTY
			: !strcmp(f, "sixel") ? GX_SIXEL : GX_NONE;
	for (i = 0; i < sizeof gx_ask - 1;) {
		w = write(out, gx_ask + i, sizeof gx_ask - 1 - i);
		if (w < 0 && errno == EINTR)
			continue;
		if (w <= 0)
			return force >= 0 ? force : GX_UNKNOWN;
		i += (size_t)w;
	}
	s_init(&b);
	s_grow(&b, 256);
	end = gx_now() + ms;
	while (!da && (left = end - gx_now()) > 0) {
		q.fd = in;
		q.events = POLLIN;
		r = poll(&q, 1, (int)left);
		if (r < 0 && errno == EINTR)
			continue;
		if (r <= 0)
			break;
		if (b.cap - b.n < 256)
			s_grow(&b, b.n + 256);
		w = read(in, b.p + b.n, b.cap - b.n - 1);
		if (w < 0 && errno == EINTR)
			continue;
		if (w <= 0)
			break;
		b.n += (size_t)w;
		while (off < b.n && !da) {
			if ((unsigned char)b.p[off] != 27) {
				s_ch(rest, b.p[off++]);
				continue;
			}
			if (off + 2 >= b.n)
				break;
			r = -1;
			if (b.p[off + 1] == '_') {
				r = gx_apc(b.p + off, b.n - off, 64, &used, &k);
				if (r == 2 && k == 1)
					kit = 1;
				if (r == 2 && k == 2)
					eok++;
			} else if (b.p[off + 1] == ']') {
				r = gx_osc(b.p + off, b.n - off, 64, &used, ptr);
			} else if (b.p[off + 1] == 'P') {
				r = gx_dcs(b.p + off, b.n - off, GX_STRMAX, &used, tc);
			} else if (b.p[off + 1] == '[' && b.p[off + 2] == '?') {
				r = gx_report(b.p + off, b.n - off, 64, &used, &d, &s,
					      &kb, &cy, &mp, &lk);
				if (r == 2 && mp > 0)
					*mpix = 1;
				if (r == 2 && lk >= 1 && lk <= 4)
					*lock = 1;
				if (r == 2 && d) {
					da = 1;
					six = s;
					*copy = cy;
				}
				if (r == 2 && kb)
					*kbd = 1;
			}
			if (r == 0)
				break;
			if (r == 2) {
				off += used;
				continue;
			}
			s_ch(rest, b.p[off++]);
		}
	}
	if (off < b.n)
		s_add(rest, b.p + off, b.n - off);
	s_free(&b);
	*edit = eok >= 2;
	if (da && tc->blit < 0)
		tc->blit = 0;
	if (force >= 0) {
		lg(HIBR_LDBG, "gfx: %s, as HIBR_GFX asks; asked the rest anyway",
		   gx_name(force));
		return force;
	}
	if (kit)
		return GX_KITTY;
	if (da)
		return six ? GX_SIXEL : GX_NONE;
	return GX_UNKNOWN;
}

/* A capability as the word `hold clients` prints. */
const char *gx_name(int g)
{
	switch (g) {
	case GX_KITTY: return "kitty";
	case GX_SIXEL: return "sixel";
	case GX_NONE: return "none";
	case GX_UNASKED: return "unasked";
	}
	return "unknown";
}

