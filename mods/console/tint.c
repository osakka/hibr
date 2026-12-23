/* tint -- the pictures of a faded window, faded.
 *
 * `console fade` changes cells, and a picture is not cells: a film, a page
 * or a program's window stood at full colour in a faded frame. So over each
 * of a faded pane's pictures goes one of ours: a single pixel of the fade's
 * colour, as opaque as the fade is strong, stretched by the terminal over
 * it -- one for pictures that overlap, and none over what lies between two,
 * where the wallpaper may show (agreed with Blit, 2026-12-22). It is placed
 * above the last of the pane's own layers and below the next pane's, all of
 * them under the cells (cn_imgz), so a window, a menu or a note in front
 * covers it as it covers the picture, and nothing has to be cut as windows
 * move; and a cell of the pane's own with a background hides it, so it shows
 * on the pictures alone.
 *
 * A picture getting frames fast is a film being watched: it is left bright,
 * since every frame under a tint is blended again, which where the terminal
 * draws with no graphics card costs more than the frame (Blit measured 33 ms
 * become 58 at 1080p). Its tint goes on the frame that makes it one, and
 * comes back a second after the last, from inside the wait, waking nobody.
 * Unless the fade was asked for `playing` too.
 *
 * Kitty graphics only: a sixel is paint in the cells.
 */
#include "cn.h"
#include <stdlib.h>
#include <string.h>
#include <time.h>

extern int cn_fd;
void cn_wr(int fd, const char *p, size_t n);
void cn_imgowe(unsigned id);

/* Frames within a second that make a picture a film, and how long with none
   make it still again, in milliseconds. */
#ifndef CN_FILMN
#define CN_FILMN 8
#endif
#ifndef CN_FILMMS
#define CN_FILMMS 1000
#endif

typedef struct cn_veil {
	char *pane;
	size_t nth;
	unsigned id;
	int row, col, h, w, pct, seen;
	unsigned to;
	long z;
} cn_veil;

static cn_veil *cn_veils;
static size_t cn_tn, cn_tcap;

/* Milliseconds, from a clock nothing sets. */
static long long cn_tms(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return (long long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

/* Whether a pane's picture is playing: enough frames within the second, and
   the last of them within the last one. */
static int cn_tplays(const cn_pane *p, long long now)
{
	return p->film && now - p->flast < CN_FILMMS;
}

/* The cursor to a cell, for what is placed there. */
static void cn_tgo(str *b, int r, int c)
{
	s_cat(b, "\033[");
	s_num(b, r + 1);
	s_ch(b, ';');
	s_num(b, c + 1);
	s_ch(b, 'H');
}

/* Drop tint i, owing its delete to b. */
static void cn_tdrop(size_t i, str *b)
{
	kt_del(b, cn_veils[i].id);
	free(cn_veils[i].pane);
	cn_veils[i] = cn_veils[--cn_tn];
}

/* A picture of pane's has new pixels, n times over. The frame that makes it a film takes
   its tint off at once, whoever sent it: a stream's frames pass with no
   flush of the desktop's to do it in. */
void cn_tintframe(const char *pane, int n)
{
	cn_pane *p = pane ? cn_pfind(pane) : 0;
	long long now;
	size_t i;
	str b;

	if (!p)
		return;
	now = cn_tms();
	if (now - p->flast >= CN_FILMMS) {
		p->film = 0;
		p->fn = 0;
	}
	if (!p->fn || now - p->fsince >= CN_FILMMS) {
		p->film = p->film && p->fn >= CN_FILMN / 2;
		p->fsince = now;
		p->fn = 0;
	}
	p->flast = now;
	p->fn += n;
	if (p->fn < CN_FILMN || p->film)
		return;
	p->film = 1;
	if (!p->fpct || p->fplay)
		return;
	s_init(&b);
	for (i = 0; i < cn_tn;) {
		if (strcmp(cn_veils[i].pane, pane))
			i++;
		else
			cn_tdrop(i, &b);
	}
	if (b.n)
		cn_wr(cn_fd, b.p, b.n);
	s_free(&b);
	p->held = 1;
	lg(HIBR_LDBG, "console: %s plays, its tint held back", pane);
}

/* One tint of a pane's as it should be, into b: its nth, over the h by w
   cells at r, c, in layer z. Sent when it is new or of another colour, placed
   again when only its place is another. */
static void cn_tput(str *b, const cn_pane *p, size_t nth, const int *q, long z)
{
	unsigned char px[4];
	cn_veil *t;
	size_t k;

	for (k = 0; k < cn_tn; k++)
		if (cn_veils[k].nth == nth && !strcmp(cn_veils[k].pane, p->nm))
			break;
	if (k == cn_tn) {
		if (cn_tn == cn_tcap) {
			cn_tcap = cn_tcap ? cn_tcap * 2 : 4;
			cn_veils = xr(cn_veils, cn_tcap * sizeof *cn_veils);
		}
		memset(&cn_veils[cn_tn++], 0, sizeof *cn_veils);
		cn_veils[k].pane = xs(p->nm);
		cn_veils[k].nth = nth;
	}
	t = &cn_veils[k];
	t->seen = 1;
	if (t->id && t->pct == p->fpct && t->to == p->fto) {
		if (t->row == q[0] && t->col == q[1] && t->h == q[2] &&
		    t->w == q[3] && t->z == z)
			return;
		cn_tgo(b, q[0], q[1]);
		kt_placep(q[3], q[2], t->id, CN_KPLACE, z, b);
	} else {
		if (t->id)
			kt_del(b, t->id);
		t->id = kt_id();
		t->pct = p->fpct;
		t->to = p->fto;
		px[0] = (unsigned char)(p->fto >> 16);
		px[1] = (unsigned char)(p->fto >> 8);
		px[2] = (unsigned char)p->fto;
		px[3] = (unsigned char)((p->fpct * 255 + 50) / 100);
		cn_tgo(b, q[0], q[1]);
		kt_encode(px, 1, 1, q[3], q[2], t->id, z, CN_COMP_NONE, 1, b);
	}
	t->row = q[0];
	t->col = q[1];
	t->h = q[2];
	t->w = q[3];
	t->z = z;
}

/* The tints as they should be, into b: one over each of a faded pane's
   pictures, and those gone whose pane, fade or picture is. Answers how many
   bytes, the cursor being anywhere after any. */
size_t cn_tintdo(str *b)
{
	size_t i, k, n, was = b->n;
	long long now = 0;
	cn_pane *p;
	int *box;

	for (i = 0; i < cn_tn; i++)
		cn_veils[i].seen = 0;
	for (i = 0; i < cn_panes.n; i++) {
		p = (cn_pane *)cn_panes.p[i];
		p->held = 0;
		if (p->fpct <= 0)
			continue;
		n = cn_imgboxes(p->nm, &box);
		if (n && p->film && !p->fplay && !now)
			now = cn_tms();
		if (n && p->film && !p->fplay && cn_tplays(p, now))
			p->held = 1;
		for (k = 0; k < n && !p->held; k++)
			cn_tput(b, p, k, box + k * 4,
				cn_imgz(p->nm, 1, 0) + CN_ZBAND / 2);
		free(box);
	}
	for (i = 0; i < cn_tn;) {
		if (cn_veils[i].seen)
			i++;
		else
			cn_tdrop(i, b);
	}
	return b->n - was;
}

/* How long until a tint held back may be due, in milliseconds; -1 when none
   is. At once for a film whose frames have slowed rather than stopped. */
long cn_tintwait(void)
{
	long long now = 0, d, best = -1;
	size_t i;
	cn_pane *p;

	for (i = 0; i < cn_panes.n; i++) {
		p = (cn_pane *)cn_panes.p[i];
		if (!p->held)
			continue;
		if (!now)
			now = cn_tms();
		d = p->film ? p->flast + CN_FILMMS - now : 1;
		if (d < 1)
			d = 1;
		if (best < 0 || d < best)
			best = d;
	}
	return (long)best;
}

/* That time has passed: what is still again gets its tint back, the cursor
   put back where the last flush left it. */
void cn_tintdue(void)
{
	str b;

	s_init(&b);
	s_cat(&b, "\0337");
	if (cn_tintdo(&b)) {
		s_cat(&b, "\0338");
		cn_wr(cn_fd, b.p, b.n);
	}
	s_free(&b);
}

/* Every tint forgotten, its delete owed with the pictures': they are all
   being cleared, and drawn again. */
void cn_tintclear(void)
{
	size_t i;

	for (i = 0; i < cn_panes.n; i++)
		((cn_pane *)cn_panes.p[i])->held = 0;
	while (cn_tn) {
		cn_imgowe(cn_veils[cn_tn - 1].id);
		free(cn_veils[--cn_tn].pane);
	}
	free(cn_veils);
	cn_veils = 0;
	cn_tcap = 0;
}
