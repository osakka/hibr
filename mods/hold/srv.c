#define _GNU_SOURCE

#include "hd.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>
#include <time.h>

volatile sig_atomic_t hd_term;

void hd_onterm(int n)
{
	(void)n;
	hd_term = 1;
}

/* Ask the program to draw itself again.  A resize to the same size sends no
   SIGWINCH, and a terminal that has just attached has nothing on it, so the
   foreground of the held terminal is told directly. */
void hd_poke(int m)
{
	pid_t g;

	if (ioctl(m, TIOCGPGRP, &g) == 0 && g > 0)
		kill(-g, SIGWINCH);
}

/* Make the emulator a relay before it is fed anything: a question about
   the terminal -- kitty's `a=q`, the device attributes -- is passed on to
   whoever is attached rather than answered by the emulator as itself. It
   used to become one only at the first drain, which comes after the first
   feed, and a new desktop asks in its first output: the emulator answered
   "no sixel" and dropped kitty's query, the console took that for a real
   no, and a new session drew every picture as cells for its whole life
   (Gitea #278). Asked with nobody attached, the question reaches nobody,
   which leaves the console unsure rather than wrong, and an attach's own
   SIGWINCH asks again. */
void hd_relay(int tid)
{
	str o;

	s_init(&o);
	hd_tm->pass(tid, &o);
	s_free(&o);
}

/* A client that has said nothing about what it draws in HD_GFXWAITMS is
   from before the asking: unasked, sent what it was sent before (Gitea
   #279), and the program nudged to read the displays again. How long the
   loop may wait before the next such deadline, -1 when there is none. */
int hd_gfxdue(vec *cls, int m, int tid)
{
	size_t i;
	long now = gx_now(), left, best = -1;
	struct hd_cli *cn;

	for (i = 0; i < cls->n; i++) {
		cn = cls->p[i];
		if (!cn->gfxwait)
			continue;
		left = cn->gfxwait - now;
		if (left <= 0) {
			cn->gfxwait = 0;
			cn->gfx = GX_UNASKED;
			cn->imgen = 0;
			lg(HIBR_LDBG, "hold: %s said nothing of pictures: unasked",
			   cn->name.p ? cn->name.p : "a client");
			hd_poke(m);
			hd_rensend1(cls, cn, tid);
			i = (size_t)-1;
			continue;
		}
		if (best < 0 || left < best)
			best = left;
	}
	return (int)best;
}

/* Set by hd_cdrop, so the loop puts the arrangement right once a pass is
   over however a display went -- a hangup, its own detach, a send that
   failed while drawing -- where only Displays > Detach used to (Gitea
   #297): the program was left drawing for a display no longer there. */
int hd_gone;

/* Remove a client by fd, closing it, and remember where it was.  A no-op
   if it is not (or no longer) in the list: a poll() snapshot taken at the
   top of the loop can still name a client that an earlier part of the
   same pass already dropped. */
void hd_cdrop(vec *cls, int fd)
{
	size_t i;
	struct hd_cli *cn;

	for (i = 0; i < cls->n; i++) {
		cn = cls->p[i];
		if (cn->fd == fd) {
			hd_slotkeep(cn);
			hd_gone = 1;
			hd_f3client(fd);
			hd_ratemoved(0, cn->row, cn->col);
			close(fd);
			free(cn->front);
			free(cn->pid);
			free(cn->phash);
			free(cn->plen);
			free(cn->pbase);
			free(cn->ppos);
			free(cn->fsid);
			free(cn->mid);
			free(cn->mat);
			free(cn->fsseq);
			s_free(&cn->mbuf);
			s_free(&cn->name);
			s_free(&cn->title);
			s_free(&cn->ptrsh);
			s_free(&cn->dmafmt);
			s_free(&cn->glrep);
			free(cn->fnts);
			free(cn);
			cls->p[i] = cls->p[--cls->n];
			return;
		}
	}
}

/* The client with this fd, or NULL if it is not (or no longer) attached. */
struct hd_cli *hd_cfind(vec *cls, int fd)
{
	size_t i;
	struct hd_cli *cn;

	for (i = 0; i < cls->n; i++) {
		cn = cls->p[i];
		if (cn->fd == fd)
			return cn;
	}
	return 0;
}

/* Whether a client with this fd is still in the list. */
int hd_chas(vec *cls, int fd)
{
	return hd_cfind(cls, fd) != 0;
}

/* The client named this, or NULL if none is. */
struct hd_cli *hd_cfindname(vec *cls, const char *name)
{
	size_t i;
	struct hd_cli *cn;

	for (i = 0; i < cls->n; i++) {
		cn = cls->p[i];
		if (cn->name.p && !strcmp(cn->name.p, name))
			return cn;
	}
	return 0;
}

/* Whether any attached client is already marked primary. */
int hd_anyprimary(vec *cls)
{
	return hd_cprimary(cls) != 0;
}

/* The attached client marked primary, or NULL. */
struct hd_cli *hd_cprimary(vec *cls)
{
	size_t i;

	for (i = 0; i < cls->n; i++)
		if (((struct hd_cli *)cls->p[i])->primary)
			return cls->p[i];
	return 0;
}

/* Every display that has gone, by name: a display that joins again under
   the same name asks where it was (HD_SLOT) and lands there, rather than
   beside everything, where the windows it had are on no screen at all
   (Gitea #297). A display remembered as primary takes the role back when it
   returns from whichever display is only standing in for it (autop), unless
   a person chose another in between; a stand-in is never remembered as
   primary itself. */
vec hd_slots;

/* The remembered place of the display a name belongs to: the part of it
   before any #, since a second display from one machine is n#2. */
struct hd_slot *hd_slotfind(const char *nm, size_t n)
{
	const char *h = memchr(nm, '#', n);
	size_t i;
	struct hd_slot *sl;

	if (h)
		n = (size_t)(h - nm);
	for (i = 0; i < hd_slots.n; i++) {
		sl = hd_slots.p[i];
		if (sl->name.n == n && !memcmp(sl->name.p, nm, n))
			return sl;
	}
	return 0;
}

/* Remember where a display is as it goes. A name hold made up from the
   descriptor (client-N) names nothing that can come back. */
void hd_slotkeep(struct hd_cli *cn)
{
	struct hd_slot *sl;
	const char *h;
	size_t n;

	if (!cn->name.n || !strncmp(cn->name.p, "client-", 7))
		return;
	sl = hd_slotfind(cn->name.p, cn->name.n);
	if (!sl) {
		h = memchr(cn->name.p, '#', cn->name.n);
		n = h ? (size_t)(h - cn->name.p) : cn->name.n;
		sl = xm(sizeof *sl);
		memset(sl, 0, sizeof *sl);
		s_init(&sl->name);
		s_add(&sl->name, cn->name.p, n);
		v_add(&hd_slots, sl);
	}
	sl->row = cn->row - hd_shiftr;
	sl->col = cn->col - hd_shiftc;
	sl->rows = cn->rows;
	sl->cols = cn->cols;
	sl->primary = cn->primary && !cn->autop;
}

/* Whether a display other than the one called nm is remembered as the real
   primary, so one that takes the role now is only standing in for it. */
int hd_slotprim(const char *nm, size_t n)
{
	struct hd_slot *mine = hd_slotfind(nm, n);
	size_t i;

	for (i = 0; i < hd_slots.n; i++)
		if (hd_slots.p[i] != mine &&
		    ((struct hd_slot *)hd_slots.p[i])->primary)
			return 1;
	return 0;
}

/* The furthest row and column any attached client's viewport reaches --
   the union's own size, queried without resizing anything. 0,0 with
   nobody attached. */
void hd_ubox(vec *cls, int *rows, int *cols)
{
	size_t i;
	struct hd_cli *cn;

	*rows = 0;
	*cols = 0;
	for (i = 0; i < cls->n; i++) {
		cn = cls->p[i];
		if (cn->row + cn->rows > *rows)
			*rows = cn->row + cn->rows;
		if (cn->col + cn->cols > *cols)
			*cols = cn->col + cn->cols;
	}
}

/* What a cell measures on the clients' own terminals, which is what decides
   whether the program can put pixels on screen at all (ADR 0037): the
   primary client's, or the first one that knows. A bitmap is drawn 1:1, so
   there is no second size to draw it at -- clients that disagree all get
   the primary's, and one whose cells are a different size sees a picture
   the wrong size rather than nothing, which is the honest trade. A client
   whose terminal draws no pictures at all is the case that trade did not
   price -- it saw a black rectangle -- and it is no longer sent one: each
   client says what its own terminal draws (HD_GFX), the picture loop sends
   only what that terminal draws, and the desktop draws half blocks there.
   So borrowing a capable client's size is safe, and keeps the pixels on
   the display that can show them (Gitea #258). */
void hd_cellpx(vec *cls, int *w, int *h)
{
	size_t i;
	struct hd_cli *cn;

	*w = 0;
	*h = 0;
	for (i = 0; i < cls->n; i++) {
		cn = cls->p[i];
		if (cn->xpix < cn->cols || cn->ypix < cn->rows)
			continue;
		if (*w && !cn->primary)
			continue;
		*w = cn->xpix / cn->cols;
		*h = cn->ypix / cn->rows;
		if (cn->primary)
			return;
	}
}

/* Shift every client together so the top-left corner of the arrangement
   is the union's own 0,0, and say whether anything moved.

   A display placed above or to the left of whoever happens to sit at
   hold's origin can only say so with a negative row or column, and the
   control panel sends exactly that -- deliberately, since clamping it
   to zero was its own bug. What was never done is the other half: the
   union was measured from 0,0 to the furthest edge any client reached,
   so a client at a negative row contributed *nothing* to it and its
   whole viewport then read rows `tm_at` answers null for. Nothing
   crashes and nothing is logged; the display simply shows an empty
   screen, no window can be moved onto it, and the control panel's
   picture -- which shifts its own drawing to fit, and so looks right --
   disagrees with where hold actually put things. Measured live on the
   owner's own two-display session as `client-6 -68 3 64 213 0` beside
   a union of 64x216 (Gitea #257).

   Normalising keeps the arrangement a person made -- every client moves
   by the same amount, so none of them moves relative to another -- and
   gives the program one screen big enough for all of it. A shifted
   client's front buffer is dropped, because what it is looking at has
   changed under it; the program's own content does not move with the
   shift, which is the half the desktop has to handle (dt_size).

   Only a **negative** minimum is taken out, never a positive one, and
   that is a decision rather than a shortcut. Attaching at a positive
   offset with nothing to the left of or above it is how space is
   *reserved* for a display that has not joined yet -- `hold attach -n
   lower vt 10 0` is how tests/desktop.py stacks a union, and
   `desktop --join` does the same -- so pulling the arrangement up to
   the corner would land the next client straight on top of the first.
   Leading space a person asked for is theirs; a negative is not space
   at all, it is a corner the union has no room for. */
int hd_shiftr;
int hd_shiftc;
int hd_fdepth;

int hd_unorm(vec *cls)
{
	size_t i;
	struct hd_cli *cn;
	int mr = 0, mc = 0;

	if (!cls->n)
		return 0;
	for (i = 0; i < cls->n; i++) {
		cn = cls->p[i];
		if (cn->row < mr)
			mr = cn->row;
		if (cn->col < mc)
			mc = cn->col;
	}
	if (!mr && !mc)
		return 0;
	for (i = 0; i < cls->n; i++) {
		cn = cls->p[i];
		cn->row -= mr;
		cn->col -= mc;
		cn->prow -= mr;
		cn->pcol -= mc;
		free(cn->front);
		cn->front = 0;
		cn->imgen = 0;
	}
	hd_shiftr -= mr;
	hd_shiftc -= mc;
	lg(HIBR_LDBG, "hold: origin normalised, every display moved %d,%d"
	   " (%d,%d in all)", -mr, -mc, hd_shiftr, hd_shiftc);
	return 1;
}

/* The pty's own size, and the emulator's: sized to the union, so the
   program always sees one screen big enough for everyone at their own
   place, not just the largest single client. The pixel size goes with it,
   or a program on this pty cannot learn what a cell measures and draws
   every picture as blocks -- which is what every held desktop did until
   0.99.77 (Gitea #103). Left alone with nobody attached -- there is
   nothing to size it from. */
int hd_scw, hd_sch;

/* The pointer lock (Gitea #379): a count of input reads, and the display
   that can hold the pointer and sent the latest -- the one somebody is
   using, which is the one asked to hold it. -1 for none yet. */
unsigned long hd_inseq;
int hd_lockfd = -1;

/* Whether a client's read says its terminal has the person's focus: a
   button pressed in it, or a focus-in report (1004). Not any input: Blit
   sends a mouse report to the session under the pointer, so motion over
   another display is not where the person is, and a lock asked of it is
   refused (Gitea #379). */
int hd_focusin(const char *p, size_t n)
{
	size_t i, j;
	long b;

	for (i = 0; i + 2 < n; i++) {
		if (p[i] != 27 || p[i + 1] != '[')
			continue;
		if (p[i + 2] == 'I')
			return 1;
		if (p[i + 2] != '<')
			continue;
		for (b = 0, j = i + 3; j < n && p[j] >= '0' && p[j] <= '9'; j++)
			b = b * 10 + (p[j] - '0');
		if (j == i + 3 || j >= n || p[j] != ';')
			continue;
		while (j < n && p[j] != 'M' && p[j] != 'm')
			j++;
		if (j < n && p[j] == 'M' && !(b & 96) && (b & 3) != 3)
			return 1;
	}
	return 0;
}

/* Every display's arrangement as it is now is the one a person made: taken
   whenever a display is attached or moved, never when one is resized. */
void hd_place(vec *cls)
{
	size_t i;
	struct hd_cli *c;

	for (i = 0; i < cls->n; i++) {
		c = cls->p[i];
		c->prow = c->row;
		c->pcol = c->col;
		c->prows = c->rows;
		c->pcols = c->cols;
		c->placed = 1;
	}
}

/* Whether two rectangles, row col rows cols each, share a cell. */
int hd_rmeet(const int *a, const int *b)
{
	return a[0] < b[0] + b[2] && b[0] < a[0] + a[2] &&
	       a[1] < b[1] + b[3] && b[1] < a[1] + a[3];
}

/* Where display k goes by what it touched when placed, from where the
   others are now (cur) at their sizes now (sz): under every display whose
   bottom edge it sat on, right of every one whose right edge it sat on,
   else level with the one beside or above it as it was. 1 when it moved.
   With least, only ever down or right of where it is. */
int hd_uanchor(size_t n, const int *P, int *cur, const int *sz, size_t k,
	       int least)
{
	size_t x;
	int r = cur[2 * k], c = cur[2 * k + 1], below = 0, right = 0;
	int br = 0, rc = 0;
	long ra = -1, ba = -1;

	for (x = 0; x < n; x++) {
		const int *p = P + 4 * x, *q = P + 4 * k;

		if (x == k)
			continue;
		if (q[0] == p[0] + p[2] && q[1] < p[1] + p[3] &&
		    p[1] < q[1] + q[3]) {
			if (!below || cur[2 * x] + sz[2 * x] > br)
				br = cur[2 * x] + sz[2 * x];
			below = 1;
			if (ba < 0 || (p[1] <= q[1] && q[1] < p[1] + p[3]))
				if (ba < 0 || !(P[4 * ba + 1] <= q[1] &&
						q[1] < P[4 * ba + 1] + P[4 * ba + 3]))
					ba = (long)x;
		}
		if (q[1] == p[1] + p[3] && q[0] < p[0] + p[2] &&
		    p[0] < q[0] + q[2]) {
			if (!right || cur[2 * x + 1] + sz[2 * x + 1] > rc)
				rc = cur[2 * x + 1] + sz[2 * x + 1];
			right = 1;
			if (ra < 0 || (p[0] <= q[0] && q[0] < p[0] + p[2]))
				if (ra < 0 || !(P[4 * ra] <= q[0] &&
						q[0] < P[4 * ra] + P[4 * ra + 2]))
					ra = (long)x;
		}
	}
	if (least) {
		if (below && br > r)
			r = br;
		if (right && rc > c)
			c = rc;
	} else {
		if (below)
			r = br;
		else if (ra >= 0)
			r = cur[2 * ra] + P[4 * k] - P[4 * ra];
		if (right)
			c = rc;
		else if (ba >= 0)
			c = cur[2 * ba + 1] + P[4 * k + 1] - P[4 * ba + 1];
	}
	if (r == cur[2 * k] && c == cur[2 * k + 1])
		return 0;
	cur[2 * k] = r;
	cur[2 * k + 1] = c;
	return 1;
}

/* One display's grid changed size -- its font did, on Blit -- and the
   arrangement a person made is kept (Gitea #409). Every position is worked
   out again from where each display was placed and what it touched then:
   one that sat on another's bottom edge goes under it, one on another's
   right edge goes right of it, one level with a neighbour stays level.
   Then, only ever down or right, whatever now lies over another display it
   did not lie over when placed is moved clear of it -- the later one by
   where they were placed, along the shorter way. A display apart from
   everything stays where it was put, and one placed at another's place, a
   mirror, stays on it.

   The arrangement this replaced moved each neighbour by how far an edge
   moved, judged anew at each resize, so the result depended on the order
   the displays changed size in: Blit's four displays grown and shrunk
   again left one seven rows below where it started, over nothing, and
   some orders laid one over another. From placement, the sizes alone say
   where everything is: every order of every size, and every mixture of
   old and new sizes, was swept in a model of this before it was written
   -- no overlap that was not placed, and the placed sizes give back the
   placed arrangement. How many moved, each one's own picture dropped as a
   move drops it. */
int hd_ufollow(vec *cls, struct hd_cli *cn, int orows, int ocols)
{
	size_t n = cls->n, i, x, y, pass;
	int *P, *cur, *sz, moved = 0, ch = 1;

	if (orows <= 0 || ocols <= 0 || (orows == cn->rows && ocols == cn->cols))
		return 0;
	P = xm(n * 4 * sizeof *P);
	cur = xm(n * 2 * sizeof *cur);
	sz = xm(n * 2 * sizeof *sz);
	for (i = 0; i < n; i++) {
		struct hd_cli *c = cls->p[i];

		if (!c->placed) {
			c->prow = c->row;
			c->pcol = c->col;
			c->prows = c == cn ? orows : c->rows;
			c->pcols = c == cn ? ocols : c->cols;
			c->placed = 1;
		}
		P[4 * i] = c->prow;
		P[4 * i + 1] = c->pcol;
		P[4 * i + 2] = c->prows;
		P[4 * i + 3] = c->pcols;
		cur[2 * i] = c->prow;
		cur[2 * i + 1] = c->pcol;
		sz[2 * i] = c->rows;
		sz[2 * i + 1] = c->cols;
	}
	for (pass = 0; pass < n; pass++)
		for (i = 0; i < n; i++)
			hd_uanchor(n, P, cur, sz, i, 0);
	for (pass = 0; ch && pass < 4 * n * n + 8; pass++) {
		ch = 0;
		for (i = 0; i < n; i++)
			ch |= hd_uanchor(n, P, cur, sz, i, 1);
		for (x = 0; x < n; x++)
			for (y = x + 1; y < n; y++) {
				int a[4], b[4], dr, dc;
				size_t lo, hi, le, ri;

				a[0] = cur[2 * x];
				a[1] = cur[2 * x + 1];
				a[2] = sz[2 * x];
				a[3] = sz[2 * x + 1];
				b[0] = cur[2 * y];
				b[1] = cur[2 * y + 1];
				b[2] = sz[2 * y];
				b[3] = sz[2 * y + 1];
				if (!hd_rmeet(a, b) || hd_rmeet(P + 4 * x, P + 4 * y))
					continue;
				lo = P[4 * x] + P[4 * x + 2] <= P[4 * y] ||
				     P[4 * x] < P[4 * y] ? x : y;
				hi = lo == x ? y : x;
				le = P[4 * x + 1] + P[4 * x + 3] <= P[4 * y + 1] ||
				     P[4 * x + 1] < P[4 * y + 1] ? x : y;
				ri = le == x ? y : x;
				dr = cur[2 * lo] + sz[2 * lo] - cur[2 * hi];
				dc = cur[2 * le + 1] + sz[2 * le + 1] - cur[2 * ri + 1];
				if (dr <= dc)
					cur[2 * hi] += dr;
				else
					cur[2 * ri + 1] += dc;
				ch = 1;
			}
	}
	if (ch)
		lg(HIBR_LERR, "hold: the displays' arrangement did not settle "
			      "after %s's new size; left as it came",
		   cn->name.p ? cn->name.p : "");
	for (i = 0; i < n; i++) {
		struct hd_cli *c = cls->p[i];
		int orow = c->row, ocol = c->col;

		if (cur[2 * i] == orow && cur[2 * i + 1] == ocol)
			continue;
		c->row = cur[2 * i];
		c->col = cur[2 * i + 1];
		free(c->front);
		c->front = 0;
		c->imgen = 0;
		hd_ratemoved(c, orow, ocol);
		lg(HIBR_LDBG, "hold: %s goes to %d,%d after %s's new size",
		   c->name.p ? c->name.p : "", c->row, c->col,
		   cn->name.p ? cn->name.p : "");
		moved++;
	}
	free(P);
	free(cur);
	free(sz);
	return moved;
}

int hd_union(vec *cls, int id, int tid)
{
	int rows, cols, cw = 0, ch = 0, moved, r0 = hd_shiftr, c0 = hd_shiftc;

	if (!cls->n)
		return 0;
	moved = hd_unorm(cls);
	hd_ubox(cls, &rows, &cols);
	hd_cellpx(cls, &cw, &ch);
	if (hd_pty->resizepx)
		hd_pty->resizepx(id, rows, cols, cw * cols, ch * rows);
	else
		hd_pty->resize(id, rows, cols);
	hd_tm->resize(tid, rows, cols);
	/* Every display moved by the same amount to make room above or to the
	   left of them, so what the program last drew moves with them: each
	   display goes on showing its own part of it, where it was, until the
	   program has drawn for the new union. Without this every display
	   looked at the part above or beside its own until then -- an empty
	   screen with the windows on the other display, at every login with
	   displays stacked (the owner's, `displays moved by 49,0`). */
	if (moved)
		hd_tm->shift(tid, hd_shiftr - r0, hd_shiftc - c0);
	if (hd_tm->cellpx)
		hd_tm->cellpx(tid, cw, ch);
	hd_scw = cw;
	hd_sch = ch;
	lg(HIBR_LDBG, "hold: union %dx%d cells, a cell %dx%d pixels", rows,
	   cols, cw, ch);
	return moved;
}

/* Detach every attached client, telling each one why, and empty the list. */
void hd_cclear(vec *cls, const char *why, size_t n)
{
	size_t i;
	struct hd_cli *cn;

	for (i = 0; i < cls->n; i++) {
		cn = cls->p[i];
		hd_send(cn->fd, HD_DETACH, why, n);
		close(cn->fd);
		free(cn->front);
		free(cn->pid);
		free(cn->phash);
		free(cn->plen);
		free(cn->pbase);
		free(cn->ppos);
		free(cn->fsid);
		free(cn->mid);
		free(cn->mat);
		free(cn->fsseq);
		s_free(&cn->mbuf);
		s_free(&cn->name);
		s_free(&cn->title);
		s_free(&cn->ptrsh);
		free(cn);
	}
	cls->n = 0;
}

/* The program gave the pointer back: the display holding it is told now,
   not on its next render -- a display nothing is drawn on, a full-screen
   game's, may never render again, and Blit kept the lock and its signed
   reports went on arriving after the desktop had stopped expecting them,
   typed as text into the focused window (the owner's mini PC). */
void hd_lockgone(vec *cls, int tid)
{
	size_t ci;

	if (!hd_tm->plock || hd_tm->plock(tid))
		return;
	for (ci = 0; ci < cls->n; ci++) {
		struct hd_cli *cn = cls->p[ci];

		if (!cn->plock)
			continue;
		hd_send(cn->fd, HD_DATA, "\033[?7701l", 8);
		cn->plock = 0;
		cn->lockgen = 0;
		lg(HIBR_LDBG, "hold: a display was told to give the pointer back");
	}
}

/* A display not holding the pointer sent a held pointer's report -- an SGR
   report with a signed movement, which a terminal sends only while it
   holds one: it is told to let go, at most twice a second. */
void hd_lockstray(struct hd_cli *cn, const char *p, size_t n)
{
	const char *q = memmem(p, n, "\033[<", 3);
	static long long last;
	struct timespec t;
	long long now;
	size_t i;

	if (!q)
		return;
	for (i = (size_t)(q - p) + 3; i < n && p[i] != 'M' && p[i] != 'm'; i++)
		if (p[i] == '-')
			break;
	if (i >= n || p[i] != '-')
		return;
	clock_gettime(CLOCK_MONOTONIC, &t);
	now = (long long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
	if (now - last < 500)
		return;
	last = now;
	hd_send(cn->fd, HD_DATA, "\033[?7701l", 8);
	lg(HIBR_LWRN, "hold: a display not holding the pointer sent a held "
		      "pointer's report -- told it to let go");
}

/* Handle one new connection: a plain attach takes the session over,
   detaching whoever was there; HD_MATTACH joins alongside them instead.
   Anything else is a one-shot request, answered and closed.

   The attach payload is either 2 ints (rows, cols -- an older client, or one
   with no offset of its own: it sits at 0,0) or 4 (rows, cols, row, col).
   Accepting both means an old client and a new server, or the reverse, still
   attach -- just without a viewport, until whichever side is stale gets
   reinstalled. */
/* The connections frames by dmabuf come in on. */
static int *hd_prods;
static size_t hd_nprod;

/* Whether every display that can take a frame imports dmabufs, and the
   formats all of them take, each one a whole comma-separated token. */
void hd_dmaq(int c, vec *cls)
{
	struct hd_cli *a = 0, *cn;
	str o;
	char *t, *p, *e;
	size_t i, n;
	int any = 0, in;

	for (i = 0; i < cls->n; i++) {
		cn = cls->p[i];
		if (!cn->fdok)
			continue;
		if (!cn->dma) {
			hd_send(c, HD_DMAQ, "0", 1);
			return;
		}
		if (!a)
			a = cn;
	}
	if (!a || !a->dmafmt.p) {
		hd_send(c, HD_DMAQ, "0", 1);
		return;
	}
	s_init(&o);
	s_cat(&o, "1 ");
	t = xs(a->dmafmt.p);
	for (p = t; p && *p; p = e) {
		e = strchr(p, ',');
		if (e)
			*e++ = 0;
		n = strlen(p);
		in = 1;
		for (i = 0; i < cls->n; i++) {
			const char *h;

			cn = cls->p[i];
			if (!cn->fdok || cn == a)
				continue;
			h = cn->dmafmt.p ? strstr(cn->dmafmt.p, p) : 0;
			while (h && !((h == cn->dmafmt.p || h[-1] == ',') &&
				      (h[n] == ',' || !h[n])))
				h = strstr(h + 1, p);
			if (!h)
				in = 0;
		}
		if (in) {
			if (any)
				s_ch(&o, ',');
			s_cat(&o, p);
			any = 1;
		}
	}
	free(t);
	if (any)
		hd_send(c, HD_DMAQ, o.p, o.n);
	else
		hd_send(c, HD_DMAQ, "0", 1);
	s_free(&o);
}

void hd_conn(int c, vec *cls, int id, int tid, int m, int *quit, int *upg)
{
	struct pollfd q;
	str in, o;
	int t = 0, v[4];
	struct hd_cli *cn;

	q.fd = c;
	q.events = POLLIN;
	s_init(&in);
	if (poll(&q, 1, 2000) <= 0 || hd_recv(c, &t, &in) <= 0) {
		close(c);
		s_free(&in);
		return;
	}
	switch (t) {
	case HD_ATTACH:
		hd_cclear(cls, "attached elsewhere", 18);
		/* fall through */
	case HD_MATTACH:
		cn = xm(sizeof *cn);
		memset(cn, 0, sizeof *cn);
		/* Unknown -- sent no picture -- while it has HD_GFXWAITMS to
		   say what it draws, and unasked after that (hd_gfxdue): a
		   current client's HD_GFX follows on the same socket within
		   milliseconds, while one older than the asking never sends
		   one, and was unknown for the whole of its attach where it
		   had been sent pictures before (Gitea #279). Not unasked
		   from the start, because this client is rendered below
		   before its HD_GFX is read. */
		cn->gfxwait = gx_now() + HD_GFXWAITMS;
		s_init(&cn->title);
		cn->fd = c;
		if (in.n >= 4 * sizeof(int)) {
			memcpy(v, in.p, sizeof v);
			cn->rows = v[0];
			cn->cols = v[1];
			cn->row = v[2];
			cn->col = v[3];
			if (in.n > 4 * sizeof(int))
				s_add(&cn->name, in.p + 4 * sizeof(int),
				      in.n - 4 * sizeof(int));
		} else if (in.n == 2 * sizeof(int)) {
			memcpy(v, in.p, 2 * sizeof(int));
			cn->rows = v[0];
			cn->cols = v[1];
		}
		if (!cn->name.n) {
			s_cat(&cn->name, "client-");
			s_num(&cn->name, cn->fd);
		}
		{
			struct hd_slot *sl = hd_slotfind(cn->name.p, cn->name.n);
			struct hd_cli *pc = hd_cprimary(cls);

			/* The primary that went, coming back to a primary
			   that is only primary because it went. */
			if (sl && sl->primary && pc && pc->autop) {
				pc->primary = 0;
				pc->autop = 0;
				cn->primary = 1;
			} else if (!pc) {
				cn->primary = 1;
				cn->autop = hd_slotprim(cn->name.p, cn->name.n);
			}
		}
		v_add(cls, cn);
		hd_place(cls);
		/* A normalised origin moves everyone, so everyone is
		   repainted rather than only the client that arrived. */
		if (hd_union(cls, id, tid)) {
			lg(HIBR_LDBG, "hold: attached at %d,%d size %dx%d (%lu now)",
			   cn->row, cn->col, cn->rows, cn->cols,
			   (unsigned long)cls->n);
			hd_rensend(cls, tid);
			hd_poke(m);
			s_free(&in);
			return;
		}
		lg(HIBR_LDBG, "hold: attached at %d,%d size %dx%d (%lu now)",
		   cn->row, cn->col, cn->rows, cn->cols,
		   (unsigned long)cls->n);
		/* cn may be freed by a failed send below -- nothing after
		   this point may still read it. */
		hd_rensend1(cls, cn, tid);
		hd_poke(m);
		s_free(&in);
		return;
	case HD_DETACH:
		hd_cclear(cls, "detached", 8);
		hd_send(c, HD_DETACH, 0, 0);
		break;
	case HD_KILL:
		*quit = 1;
		hd_send(c, HD_KILL, 0, 0);
		break;
	/* Answered before the exec rather than after it, because after it
	   there is nobody here to answer: the reply is "this is going to
	   happen", and a client that wants to know whether it worked asks
	   the session again afterwards. */
	case HD_UPGRADE:
		*upg = 1;
		hd_send(c, HD_UPGRADE, 0, 0);
		break;
	case HD_INFO: {
		int urows, ucols;

		hd_ubox(cls, &urows, &ucols);
		s_init(&o);
		s_cat(&o, cls->n ? "attached" : "detached");
		s_ch(&o, ' ');
		s_num(&o, hd_pty->pid(id));
		s_ch(&o, ' ');
		s_num(&o, urows);
		s_ch(&o, 'x');
		s_num(&o, ucols);
		hd_send(c, HD_INFO, o.p, o.n);
		s_free(&o);
		break;
	}
	case HD_CLIENTS: {
		size_t ci;

		s_init(&o);
		for (ci = 0; ci < cls->n; ci++) {
			struct hd_cli *cn2 = cls->p[ci];

			if (o.n)
				s_ch(&o, '\n');
			s_cat(&o, cn2->name.p ? cn2->name.p : "");
			s_ch(&o, ' ');
			s_num(&o, cn2->row);
			s_ch(&o, ' ');
			s_num(&o, cn2->col);
			s_ch(&o, ' ');
			s_num(&o, cn2->rows);
			s_ch(&o, ' ');
			s_num(&o, cn2->cols);
			s_ch(&o, ' ');
			s_num(&o, cn2->primary);
		}
		hd_send(c, HD_CLIENTS, o.p, o.n);
		s_free(&o);
		break;
	}
	case HD_BLITLIST: {
		size_t ci;

		s_init(&o);
		for (ci = 0; ci < cls->n; ci++) {
			struct hd_cli *cn2 = cls->p[ci];

			if (o.n)
				s_ch(&o, '\n');
			s_cat(&o, cn2->name.p ? cn2->name.p : "");
			s_cat(&o, cn2->blit == 1 ? " yes" : cn2->blit == 2 ? " no" : " unknown");
		}
		hd_send(c, HD_BLITLIST, o.p, o.n);
		s_free(&o);
		break;
	}
	case HD_KEYLIST: {
		size_t ci;

		s_init(&o);
		for (ci = 0; ci < cls->n; ci++) {
			struct hd_cli *cn2 = cls->p[ci];

			if (o.n)
				s_ch(&o, '\n');
			s_cat(&o, cn2->name.p ? cn2->name.p : "");
			s_cat(&o, cn2->kbd ? " yes" : " no");
		}
		hd_send(c, HD_KEYLIST, o.p, o.n);
		s_free(&o);
		break;
	}
	case HD_SUBST: {
		size_t ci;

		hd_substset(in.p, in.n);
		for (ci = 0; ci < cls->n; ci++) {
			struct hd_cli *cn2 = cls->p[ci];

			if (cn2->blit == 2)
				hd_cstale(cn2);
		}
		hd_send(c, HD_SUBST, "", 0);
		hd_poke(m);
		break;
	}
	case HD_GFXLIST: {
		size_t ci;

		s_init(&o);
		for (ci = 0; ci < cls->n; ci++) {
			struct hd_cli *cn2 = cls->p[ci];

			if (o.n)
				s_ch(&o, '\n');
			s_cat(&o, cn2->name.p ? cn2->name.p : "");
			s_ch(&o, ' ');
			s_cat(&o, gx_name(cn2->gfx));
		}
		hd_send(c, HD_GFXLIST, o.p, o.n);
		s_free(&o);
		break;
	}
	case HD_COLOURS: {
		int v = 0;
		size_t ci;

		if (in.n == sizeof v)
			memcpy(&v, in.p, sizeof v);
		if (v == 0 || v == 24 || v == 256 || v == 16 || v == 8) {
			hd_fdepth = v;
			for (ci = 0; ci < cls->n; ci++) {
				struct hd_cli *cn2 = cls->p[ci];

				free(cn2->front);
				cn2->front = 0;
			}
		}
		hd_send(c, HD_COLOURS, "", 0);
		break;
	}
	case HD_STATS: {
		size_t ci;

		s_init(&o);
		/* Asked with "c": the picture bytes this server has copied
		   out of its emulator since it started, which a dragged
		   window must not add to (Gitea #690). A server from before
		   ignores the ask and answers the displays, which no line of
		   this shape matches. */
		if (in.n == 1 && in.p[0] == 'c') {
			s_cat(&o, "copied ");
			s_num(&o, (long)hd_piccopied);
			hd_send(c, HD_STATS, o.p, o.n);
			s_free(&o);
			break;
		}
		for (ci = 0; ci < cls->n; ci++) {
			struct hd_cli *cn2 = cls->p[ci];

			if (o.n)
				s_ch(&o, '\n');
			s_cat(&o, cn2->name.p ? cn2->name.p : "");
			s_ch(&o, ' ');
			s_num(&o, (long)cn2->sent);
			s_ch(&o, ' ');
			s_num(&o, cn2->frames);
		}
		hd_send(c, HD_STATS, o.p, o.n);
		s_free(&o);
		break;
	}
	case HD_PTRLIST: {
		size_t ci;

		s_init(&o);
		for (ci = 0; ci < cls->n; ci++) {
			struct hd_cli *cn2 = cls->p[ci];

			if (o.n)
				s_ch(&o, '\n');
			s_cat(&o, cn2->name.p ? cn2->name.p : "");
			s_cat(&o, cn2->ptrask == 2 ? " yes" : " no");
		}
		hd_send(c, HD_PTRLIST, o.p, o.n);
		s_free(&o);
		break;
	}
	case HD_LOCKLIST: {
		size_t ci;

		s_init(&o);
		for (ci = 0; ci < cls->n; ci++) {
			struct hd_cli *cn2 = cls->p[ci];

			if (o.n)
				s_ch(&o, '\n');
			s_cat(&o, cn2->name.p ? cn2->name.p : "");
			s_cat(&o, cn2->lockok ? " yes" : " no");
		}
		hd_send(c, HD_LOCKLIST, o.p, o.n);
		s_free(&o);
		break;
	}
	case HD_FRAMES:
		hd_send(c, HD_FRAMES, "yes", 3);
		break;
	case HD_FRMOPEN:
		/* A producer of frames by dmabuf: this connection stays, so
		   what its frames' displays say has somewhere to go. */
		if (hd_frmpeer(c)) {
			hd_prods = xr(hd_prods, (hd_nprod + 1) * sizeof *hd_prods);
			hd_prods[hd_nprod++] = c;
			s_free(&in);
			return;
		}
		break;
	case HD_APPOPEN:
		/* An app's own connection for its pictures (ADR 0050): kept,
		   as a producer's is, and known by its pid. */
		if (hd_frmpeer(c) && hd_appopen(c, cls)) {
			hd_prods = xr(hd_prods, (hd_nprod + 1) * sizeof *hd_prods);
			hd_prods[hd_nprod++] = c;
			s_free(&in);
			return;
		}
		break;
	case HD_APPLIST:
		hd_applist(c);
		break;
	case HD_DMAQ:
		hd_dmaq(c, cls);
		break;
	case HD_FRAME: {
		/* A window picture's newest frame, from the program
		   (Blit ADR 0202): kept, and passed on. */
		int fd = hd_takefd();

		if (fd < 0)
			break;
		if (in.n != BF_HDR || !hd_frmpeer(c)) {
			close(fd);
			break;
		}
		/* An image granted to an app is that app's to write alone:
		   two senders on one id are one image at Blit. */
		if (hd_appowned((unsigned)hd_frmnum((const unsigned char *)in.p + 4, 4))) {
			lg(HIBR_LWRN, "hold: a frame for image %lu, an app's, "
				      "refused from another sender",
			   (unsigned long)hd_frmnum((const unsigned char *)in.p + 4, 4));
			close(fd);
			break;
		}
		hd_frmput((const unsigned char *)in.p, fd);
		hd_frmpush(cls, tid, (const unsigned char *)in.p);
		break;
	}
	case HD_STATUS: {
		/* The performance panel's status, from the program (Blit ADR
		   0203): to each display whose Blit asked. */
		size_t ci;

		if (!hd_frmpeer(c) || in.n > 4096)
			break;
		for (ci = 0; ci < cls->n; ci++) {
			struct hd_cli *cn2 = cls->p[ci];

			if (cn2->hud && cn2->fdok)
				hd_send(cn2->fd, HD_STATUS, in.p, in.n);
		}
		break;
	}
	case HD_HUDQ: {
		size_t ci;
		int on = 0;

		for (ci = 0; ci < cls->n; ci++) {
			struct hd_cli *cn2 = cls->p[ci];

			if (cn2->hud && cn2->fdok)
				on = 1;
		}
		hd_send(c, HD_HUDQ, on ? "on" : "off", on ? 2 : 3);
		break;
	}
	case HD_GLSYNC: {
		size_t ci;

		for (ci = 0; ci < cls->n; ci++) {
			struct hd_cli *cn2 = cls->p[ci];

			if (cn2->fdok)
				hd_send(cn2->fd, HD_GLSYNC, 0, 0);
		}
		hd_send(c, HD_GLSYNC, "", 0);
		break;
	}
	case HD_GLLIST: {
		size_t ci;
		const char *l, *e;

		s_init(&o);
		for (ci = 0; ci < cls->n; ci++) {
			struct hd_cli *cn2 = cls->p[ci];

			for (l = cn2->glrep.p; l && *l; l = e) {
				e = strchr(l, '\n');
				e = e ? e + 1 : l + strlen(l);
				if (o.n)
					s_ch(&o, '\n');
				s_cat(&o, cn2->name.p ? cn2->name.p : "");
				s_ch(&o, ' ');
				s_add(&o, l, (size_t)(e - l) - (e[-1] == '\n'));
			}
		}
		hd_send(c, HD_GLLIST, o.p, o.n);
		s_free(&o);
		break;
	}
	case HD_FDLIST: {
		size_t ci;

		s_init(&o);
		for (ci = 0; ci < cls->n; ci++) {
			struct hd_cli *cn2 = cls->p[ci];

			if (o.n)
				s_ch(&o, '\n');
			s_cat(&o, cn2->name.p ? cn2->name.p : "");
			s_cat(&o, cn2->fdok ? " yes" : " no");
		}
		hd_send(c, HD_FDLIST, o.p, o.n);
		s_free(&o);
		break;
	}
	case HD_EDITLIST: {
		size_t ci;

		s_init(&o);
		for (ci = 0; ci < cls->n; ci++) {
			struct hd_cli *cn2 = cls->p[ci];

			if (o.n)
				s_ch(&o, '\n');
			s_cat(&o, cn2->name.p ? cn2->name.p : "");
			s_cat(&o, cn2->editok ? " yes" : " no");
		}
		hd_send(c, HD_EDITLIST, o.p, o.n);
		s_free(&o);
		break;
	}
	case HD_PIXLIST: {
		size_t ci;

		s_init(&o);
		for (ci = 0; ci < cls->n; ci++) {
			struct hd_cli *cn2 = cls->p[ci];

			if (o.n)
				s_ch(&o, '\n');
			s_cat(&o, cn2->name.p ? cn2->name.p : "");
			s_cat(&o, cn2->mpix ? " yes" : " no");
		}
		hd_send(c, HD_PIXLIST, o.p, o.n);
		s_free(&o);
		break;
	}
	case HD_MOVE: {
		struct hd_cli *cn2 = 0;
		char *sp1, *sp2;
		int nrow = 0, ncol = 0;
		const char *rep;

		sp1 = in.n ? memchr(in.p, ' ', in.n) : 0;
		if (sp1) {
			*sp1 = 0;
			sp2 = strchr(sp1 + 1, ' ');
			if (sp2) {
				*sp2 = 0;
				nrow = atoi(sp1 + 1);
				ncol = atoi(sp2 + 1);
				cn2 = hd_cfindname(cls, in.p);
			}
		}
		if (cn2) {
			struct hd_cli *pc = hd_cprimary(cls);
			int orow = cn2->row, ocol = cn2->col;

			if (pc) {
				nrow += pc->row;
				ncol += pc->col;
			}
			cn2->row = nrow;
			cn2->col = ncol;
			hd_place(cls);
			if (orow != nrow || ocol != ncol)
				hd_ratemoved(cn2, orow, ocol);
			free(cn2->front);
			cn2->front = 0;
			if (hd_union(cls, id, tid))
				hd_rensend(cls, tid);
			else
				/* cn2 may be freed by a failed send. */
				hd_rensend1(cls, cn2, tid);
			/* A moved display may be the primary one: nudge the
			   program to notice, same as a fresh attach does. */
			hd_poke(m);
		}
		rep = cn2 ? "ok" : "no such display";
		hd_send(c, HD_MOVE, rep, strlen(rep));
		break;
	}
	case HD_SLOT: {
		struct hd_slot *sl = in.n ? hd_slotfind(in.p, in.n) : 0;
		struct hd_cli *ci;
		size_t si;
		int sr, sc2;

		/* Not while one by that name is here, and not a place another
		   display has taken since: a -r drops everyone, and two
		   displays on one place would both show the same thing. */
		for (si = 0; sl && si < cls->n; si++) {
			ci = cls->p[si];
			sr = sl->row + hd_shiftr;
			sc2 = sl->col + hd_shiftc;
			if (hd_slotfind(ci->name.p, ci->name.n) == sl ||
			    (sr < ci->row + ci->rows && ci->row < sr + sl->rows &&
			     sc2 < ci->col + ci->cols && ci->col < sc2 + sl->cols))
				sl = 0;
		}
		s_init(&o);
		if (sl) {
			s_num(&o, sl->row + hd_shiftr);
			s_ch(&o, ' ');
			s_num(&o, sl->col + hd_shiftc);
			s_ch(&o, ' ');
			s_num(&o, sl->rows);
			s_ch(&o, ' ');
			s_num(&o, sl->cols);
			s_ch(&o, ' ');
			s_num(&o, sl->primary);
		}
		hd_send(c, HD_SLOT, o.p, o.n);
		s_free(&o);
		break;
	}
	case HD_SHIFT:
		s_init(&o);
		s_num(&o, hd_shiftr);
		s_ch(&o, ' ');
		s_num(&o, hd_shiftc);
		hd_send(c, HD_SHIFT, o.p, o.n);
		s_free(&o);
		break;
	case HD_DROP: {
		struct hd_cli *cn2 = in.n ? hd_cfindname(cls, in.p) : 0;
		int wasp = cn2 ? cn2->primary : 0;
		const char *rep;

		if (cn2) {
			hd_send(cn2->fd, HD_DETACH, "switched off", 12);
			hd_cdrop(cls, cn2->fd);
			hd_union(cls, id, tid);
			if (wasp && cls->n) {
				((struct hd_cli *)cls->p[0])->primary = 1;
				((struct hd_cli *)cls->p[0])->autop = 1;
			}
			/* The union shrank, or the primary changed, or both. */
			hd_poke(m);
		}
		rep = cn2 ? "ok" : "no such display";
		hd_send(c, HD_DROP, rep, strlen(rep));
		break;
	}
	case HD_PRIMARY: {
		struct hd_cli *cn2 = in.n ? hd_cfindname(cls, in.p) : 0;
		const char *rep;
		size_t pi;

		if (cn2) {
			for (pi = 0; pi < cls->n; pi++) {
				((struct hd_cli *)cls->p[pi])->primary = 0;
				((struct hd_cli *)cls->p[pi])->autop = 0;
			}
			for (pi = 0; pi < hd_slots.n; pi++)
				((struct hd_slot *)hd_slots.p[pi])->primary = 0;
			cn2->primary = 1;
			/* Nudge the program to re-read who is primary now. */
			hd_poke(m);
		}
		rep = cn2 ? "ok" : "no such display";
		hd_send(c, HD_PRIMARY, rep, strlen(rep));
		break;
	}
	}
	close(c);
	s_free(&in);
}

/* The session itself: a program on a terminal, and whoever is attached --
   any number at once, all fed the same bytes and all able to type into it.

   This runs in a process of its own that has left the shell's session, so
   a hangup -- a closed terminal, a logout -- reaches only that one client,
   which is dropped from the list, and the server carries on with whoever
   else (if anyone) is still attached.  While nobody is, what the program
   writes is still read into hold's emulator, or it would fill the pty and
   stop, and the next attach is drawn from that emulator's screen. */
void hd_serve(sh *s, const char *path, int rows, int cols, char **av,
	      int ready)
{
	struct sockaddr_un a;
	struct sigaction sa;
	int l, m, id, tid;

	signal(SIGHUP, SIG_IGN);
	signal(SIGPIPE, SIG_IGN);
	signal(SIGINT, SIG_IGN);
	signal(SIGQUIT, SIG_IGN);
	signal(SIGTSTP, SIG_IGN);
	signal(SIGCHLD, SIG_DFL);
	memset(&sa, 0, sizeof sa);
	sa.sa_handler = hd_onterm;
	sigaction(SIGTERM, &sa, 0);
	hd_selftitle("hold", path);

	l = socket(AF_UNIX, SOCK_STREAM, 0);
	hd_cloexec(l);
	memset(&a, 0, sizeof a);
	a.sun_family = AF_UNIX;
	strncpy(a.sun_path, path, sizeof a.sun_path - 1);
	unlink(path);
	if (l < 0 || bind(l, (struct sockaddr *)&a, sizeof a) < 0 ||
	    listen(l, 8) < 0) {
		hd_wall(ready, "0", 1);
		_exit(1);
	}
	chmod(path, 0600);
	setenv("HIBR_HOLD", path, 1);
	/* This server's emulator applies a rectangle copy and replays it, or
	   diffs, for every client (Gitea #337) -- said here, since the
	   program's own questions to it are answered by no one: it has no pty
	   of its own to answer on. A program under an older server is never
	   told, so it never copies, which is what keeps that one correct. */
	setenv("HIBR_HOLDCOPY", "1", 1);
	id = hd_pty->spawn(s, rows, cols, av);
	hd_wall(ready, id ? "1" : "0", 1);
	close(ready);
	if (!id) {
		unlink(path);
		_exit(1);
	}
	m = hd_pty->fd(id);
	tid = hd_tm->new(rows, cols);
	hd_relay(tid);
	{
		vec cls;

		memset(&cls, 0, sizeof cls);
		hd_loop(s, path, l, m, id, tid, &cls);
	}
}

/* The serving loop itself, entered either by hd_serve with a session it has
   just made or by hd_resume with one taken back after an exec (Gitea #198).
   It owns the client list, and never returns: the session ends here. */
void hd_loop(sh *s, const char *path, int l, int m, int id, int tid,
	     vec *clsp)
{
	struct pollfd *q = 0, pm;
	vec cls;
	int quit = 0, st, fed, upg = 0, owed = 0, due;
	long left;
	size_t i, j, nc, np;
	ssize_t k;
	str rb, in, mo, rq;

	cls = *clsp;
	s_init(&rb);
	s_init(&rq);
	s_init(&in);
	s_init(&mo);
	s_grow(&rb, HD_RDCH);
	while (!quit && !hd_term) {
		fed = 0;
		nc = cls.n;
		q = xr(q, sizeof *q * (2 + nc + hd_nprod));
		q[0].fd = l;
		q[0].events = POLLIN;
		q[1].fd = m;
		q[1].events = POLLIN;
		for (i = 0; i < nc; i++) {
			q[2 + i].fd = ((struct hd_cli *)cls.p[i])->fd;
			q[2 + i].events = POLLIN;
		}
		np = hd_nprod;
		for (i = 0; i < np; i++) {
			q[2 + nc + i].fd = hd_prods[i];
			q[2 + nc + i].events = POLLIN;
		}
		/* A render held back for an open frame wakes the loop when
		   that frame's guard runs out, if nothing else does first. */
		due = hd_gfxdue(&cls, m, tid);
		if (owed && (left = hd_tm->syncleft(tid)) >= 0 &&
		    (due < 0 || left + 1 < due))
			due = (int)left + 1;
		if (poll(q, (nfds_t)(2 + nc + np), due) < 0) {
			if (errno == EINTR)
				continue;
			break;
		}
		for (i = 0; i < np; i++) {
			int pf = q[2 + nc + i].fd, nf, fds[BF_MAXFD], t = 0;
			size_t j;

			if (!q[2 + nc + i].revents)
				continue;
			if (hd_recv(pf, &t, &in) <= 0) {
				lg(HIBR_LDBG, "hold: a frame producer went");
				hd_appgone(pf);
				hd_f3prod(pf);
				close(pf);
				for (j = 0; j < hd_nprod; j++)
					if (hd_prods[j] == pf)
						hd_prods[j] = hd_prods[--hd_nprod];
				continue;
			}
			nf = hd_takefds(fds);
			if (hd_appis(pf)) {
				if (hd_appmsg(&cls, tid, pf, t, in.p, in.n, fds, nf))
					owed = 1;
				continue;
			}
			if (t == HD_APPCTL) {
				while (nf > 0)
					close(fds[--nf]);
				if (hd_appctl(&cls, tid, pf, in.p, in.n))
					owed = 1;
				continue;
			}
			if (t == HD_FRM3 && in.n == BF_HDR3 &&
			    hd_appowned((unsigned)hd_frmnum((const unsigned char *)in.p + 4, 4))) {
				lg(HIBR_LWRN, "hold: a dmabuf frame for an app's image "
					      "refused from another sender");
				while (nf > 0)
					close(fds[--nf]);
				hd_appsay(pf, "FRAME error 0 EACCES", 20);
				continue;
			}
			if (t == HD_FRM3 && in.n == BF_HDR3)
				hd_f3put(&cls, tid, pf, (const unsigned char *)in.p,
					 fds, nf);
			else
				while (nf > 0)
					close(fds[--nf]);
			if (t == HD_INPUT && hd_inputput(&cls, pf, in.p, in.n))
				owed = 1;
		}
		if (q[1].revents) {
			size_t got = 0;

			while ((k = read(m, rb.p, rb.cap - 1)) > 0) {
				hd_tm->feed(tid, rb.p, (size_t)k);
				got += (size_t)k;
				if (got >= HD_DRAIN)
					break;
			}
			if (got) {
				rq.n = 0;
				if (hd_tm->reply(tid, &rq))
					hd_wall(m, rq.p, rq.n);
				hd_passsend(&cls, tid);
				hd_lockgone(&cls, tid);
				fed = 1;
			} else if (!(k < 0 && (errno == EAGAIN ||
					       errno == EINTR))) {
				break;
			}
		}
		for (j = 0; j < nc; j++) {
			int fd = q[2 + j].fd, t, r;

			if (!q[2 + j].revents || !hd_chas(&cls, fd))
				continue;
			r = hd_recv(fd, &t, &in);
			if (r <= 0) {
				hd_cdrop(&cls, fd);
			} else if (t == HD_DATA) {
				struct hd_cli *cn = hd_cfind(&cls, fd);

				if (cn) {
					cn->inseq = ++hd_inseq;
					if (cn->lockok && hd_focusin(in.p, in.n))
						hd_lockfd = fd;
					if (!cn->plock)
						hd_lockstray(cn, in.p, in.n);
					if (cn->plock) {
						/* A held pointer's reports are
						   movement, not a place: this
						   display's offset must not be
						   added to them (Gitea #379). */
						if (memmem(in.p, in.n, "\033[?7701;2$y", 11)) {
							cn->plock = 0;
							lg(HIBR_LDBG, "hold: a display gave the pointer back");
						}
						hd_wall(m, in.p, in.n);
					} else {
						mo.n = 0;
						cn->wantpix = hd_tm->mpix(tid);
						hd_mtrans(cn, in.p, in.n, &mo);
						hd_wall(m, mo.p, mo.n);
					}
				}
			} else if (t == HD_SIZE &&
				   (in.n == 2 * sizeof(int) ||
				    in.n == 4 * sizeof(int))) {
				struct hd_cli *cn = hd_cfind(&cls, fd);
				int sz[4];

				/* Two ints is a client from before 0.99.77,
				   which did not say what a cell measures. */
				memset(sz, 0, sizeof sz);
				memcpy(sz, in.p, in.n);
				if (cn) {
					/* Only a real change throws the
					   client's own front away: this
					   arrives once at attach as well,
					   carrying the pixels, and a
					   needless full repaint there swallows
					   whatever small diff came next. */
					int same = cn->rows == sz[0] &&
						   cn->cols == sz[1];
					int orows = cn->rows, ocols = cn->cols;

					cn->rows = sz[0];
					cn->cols = sz[1];
					if (in.n == 4 * sizeof(int)) {
						if (cn->xpix != sz[2] ||
						    cn->ypix != sz[3])
							cn->imgen = 0;
						cn->xpix = sz[2];
						cn->ypix = sz[3];
					}
					if (!same) {
						free(cn->front);
						cn->front = 0;
						cn->imgen = 0;
					}
					if (!same && hd_ufollow(&cls, cn, orows, ocols)) {
						hd_union(&cls, id, tid);
						hd_rensend(&cls, tid);
						hd_poke(m);
					} else
						hd_union(&cls, id, tid);
				}
			} else if (t == HD_GFX && in.n == sizeof(int)) {
				struct hd_cli *cn = hd_cfind(&cls, fd);
				int g;

				memcpy(&g, in.p, sizeof g);
				if (g < GX_UNKNOWN || g > GX_KITTY)
					g = GX_UNKNOWN;
				/* A changed answer may change what this
				   display is sent, and what the program
				   draws for it: send its pictures afresh
				   and have the program read the displays
				   again. */
				int held = cn && cn->gfxwait;

				if (cn)
					cn->gfxwait = 0;
				/* And is wiped again first: an answer
				   of none that a late kitty one then
				   replaces had already counted as the
				   wipe, and the first picture went out
				   with nothing taken off before it --
				   under a gate's load, where the first
				   answer is the one that times out. */
				if (cn && cn->gfx != g) {
					cn->gfx = g;
					cn->imgen = 0;
					cn->kwiped = 0;
					hd_poke(m);
				}
				if (held)
					hd_rensend1(&cls, cn, tid);
			} else if (t == HD_BLIT && in.n == sizeof(int)) {
				struct hd_cli *cn = hd_cfind(&cls, fd);

				if (cn) {
					cn->blit = *(int *)in.p ? 1 : 2;
					hd_cstale(cn);
					hd_poke(m);
				}
			} else if (t == HD_KBD && in.n == sizeof(int)) {
				struct hd_cli *cn = hd_cfind(&cls, fd);

				if (cn)
					cn->kbd = 1;
			} else if (t == HD_COPY && in.n == sizeof(int)) {
				struct hd_cli *cn = hd_cfind(&cls, fd);

				if (cn)
					cn->copy = 1;
			} else if (t == HD_MPIX && in.n == sizeof(int)) {
				struct hd_cli *cn = hd_cfind(&cls, fd);

				if (cn)
					cn->mpix = 1;
			} else if (t == HD_BCE && in.n == sizeof(int)) {
				struct hd_cli *cn = hd_cfind(&cls, fd);

				if (cn)
					cn->bce = 1;
			} else if (t == HD_REP && in.n == sizeof(int)) {
				struct hd_cli *cn = hd_cfind(&cls, fd);

				if (cn)
					cn->rep = 1;
			} else if (t == HD_DEPTH && in.n == sizeof(int)) {
				struct hd_cli *cn = hd_cfind(&cls, fd);
				int v;

				memcpy(&v, in.p, sizeof v);
				if (cn && (v == 24 || v == 256 || v == 16 || v == 8) &&
				    cn->depth != v) {
					/* The frame an attach sends at once went
					   out at 24-bit, before this arrived:
					   repaint it now at the right depth,
					   rather than when the program next
					   writes, which for a quiet one is never. */
					cn->depth = v;
					free(cn->front);
					cn->front = 0;
					lg(HIBR_LDBG, "hold: a display takes %d colours", v);
					hd_rensend1(&cls, cn, tid);
				}
			} else if (t == HD_FRMANS) {
				s_ch(&in, 0);
				if (!hd_inputans(&cls, fd, in.p))
					hd_f3ans(fd, in.p);
			} else if (t == HD_FNTS) {
				struct hd_cli *cn = hd_cfind(&cls, fd);

				if (cn) {
					cn->fnt = 1;
					free(cn->fnts);
					cn->fnts = 0;
					if (in.n) {
						cn->fnts = xm(in.n + 1);
						memcpy(cn->fnts, in.p, in.n);
						cn->fnts[in.n] = 0;
					}
					gx_facereset(&cn->fs);
					hd_cstale(cn);
					hd_poke(m);
					lg(HIBR_LDBG, "hold: a display selects faces: %s",
					   cn->fnts ? cn->fnts : "none listed");
				}
			} else if (t == HD_DMABUF) {
				struct hd_cli *cn = hd_cfind(&cls, fd);

				if (cn) {
					cn->dma = 1;
					s_free(&cn->dmafmt);
					s_init(&cn->dmafmt);
					s_add(&cn->dmafmt, in.p, in.n);
					lg(HIBR_LDBG, "hold: a display imports dmabufs");
				}
			} else if (t == HD_BVER && in.n == sizeof(int)) {
				struct hd_cli *cn = hd_cfind(&cls, fd);

				if (cn) {
					memcpy(&cn->bver, in.p, sizeof cn->bver);
					cn->imgen = 0;
					lg(HIBR_LDBG, "hold: a display's Blit is %d", cn->bver);
				}
			} else if (t == HD_FDCAP && in.n == sizeof(int)) {
				struct hd_cli *cn = hd_cfind(&cls, fd);
				int v;

				memcpy(&v, in.p, sizeof v);
				if (cn) {
					cn->fdok = v != 0;
					if (!v)
						cn->hud = 0;
					/* Its Blit closing let go of every
					   frame it held, whoever sent it:
					   Blit drops a connection's dmabufs
					   with it. */
					if (!v) {
						hd_f3client(fd);
						s_free(&cn->glrep);
					}
					cn->fsn = 0;
					lg(HIBR_LDBG, "hold: a display %s frames by descriptor",
					   v ? "takes" : "no longer takes");
					if (v)
						hd_inreplay(cn);
				}
			} else if (t == HD_GLREP) {
				struct hd_cli *cn = hd_cfind(&cls, fd);

				if (cn) {
					cn->glrep.n = 0;
					s_add(&cn->glrep, in.p ? in.p : "", in.n);
				}
			} else if (t == HD_CARRY && in.n == 2 * sizeof(int)) {
				struct hd_cli *cn = hd_cfind(&cls, fd);
				int cv[2];

				memcpy(cv, in.p, sizeof cv);
				if (cn) {
					cn->cabi = cv[1];
					if (cv[0] == 2) {
						hd_crenew(cn);
						hd_poke(m);
					}
					lg(HIBR_LDBG, "hold: a display %s (abi %d)",
					   cv[0] == 2 ? "renewed itself" :
							"can renew itself", cv[1]);
				}
			} else if (t == HD_HUD && in.n == sizeof(int)) {
				struct hd_cli *cn = hd_cfind(&cls, fd);
				int v;

				memcpy(&v, in.p, sizeof v);
				if (cn) {
					cn->hud = v != 0;
					lg(HIBR_LDBG, "hold: a display's performance "
						      "panel %s status",
					   v ? "asks for" : "no longer asks for");
				}
			} else if (t == HD_EDIT && in.n == sizeof(int)) {
				struct hd_cli *cn = hd_cfind(&cls, fd);
				int v;

				memcpy(&v, in.p, sizeof v);
				if (cn)
					cn->editok = v != 0;
			} else if (t == HD_LOCK && in.n == sizeof(int)) {
				struct hd_cli *cn = hd_cfind(&cls, fd);
				int v;

				memcpy(&v, in.p, sizeof v);
				if (cn)
					cn->lockok = v != 0;
				/* A display that has just joined is the one in use
				   until another says otherwise. */
				if (cn && v)
					hd_lockfd = fd;
			} else if (t == HD_PTR && in.n == sizeof(int)) {
				struct hd_cli *cn = hd_cfind(&cls, fd);
				int v;

				memcpy(&v, in.p, sizeof v);
				if (cn)
					cn->ptrask = v ? 2 : 1;
			} else if (t == HD_DETACH) {
				hd_cdrop(&cls, fd);
			}
		}
		/* A display went this pass, by whatever way: what Displays >
		   Detach has always done, for every way (Gitea #297). */
		if (hd_gone) {
			hd_gone = 0;
			if (cls.n && !hd_anyprimary(&cls)) {
				((struct hd_cli *)cls.p[0])->primary = 1;
				((struct hd_cli *)cls.p[0])->autop = 1;
			}
			if (cls.n && hd_union(&cls, id, tid))
				hd_rensend(&cls, tid);
			hd_poke(m);
		}
		/* Whether apps may send pictures follows the displays. */
		hd_apppic(&cls);
		if (q[0].revents & POLLIN) {
			int c = accept(l, 0, 0);
			if (c >= 0) {
				hd_cloexec(c);
				hd_conn(c, &cls, id, tid, m, &quit, &upg);
			}
			if (upg) {
				/* Only returns when the exec did not
				   happen: nothing was closed and the
				   session is still here, with the pty
				   taken back under the id it answers. */
				id = hd_upgrade(s, path, &cls, id, tid, m,
						l);
				upg = 0;
			}
		}
		/* Render once the pty is drained, and not while the program is
		   inside a synchronized frame: the emulator holds the live grid,
		   so a frame larger than one read would otherwise reach every
		   client half drawn (Gitea #338). It is owed until the frame
		   closes, or until the emulator's one-second guard says the
		   program is not going to close it. */
		if (fed)
			owed = 1;
		if (owed) {
			pm.fd = m;
			pm.events = POLLIN;
			if ((poll(&pm, 1, 0) <= 0 || !(pm.revents & POLLIN)) &&
			    !hd_tm->syncleft(tid)) {
				hd_rensend(&cls, tid);
				owed = 0;
			}
		}
	}
	unlink(path);
	close(l);
	free(q);
	hd_frmclear();
	hd_appclear();
	if (quit || hd_term)
		hd_pty->drop(id);
	for (i = 0; i < 300 && hd_pty->alive(id); i++)
		usleep(10000);
	st = hd_pty->status(id);
	for (i = 0; i < cls.n; i++) {
		struct hd_cli *cn = cls.p[i];

		hd_send(cn->fd, HD_EXIT, (const char *)&st, sizeof st);
		close(cn->fd);
		free(cn->front);
		free(cn->pid);
		free(cn->phash);
		free(cn->plen);
		free(cn->pbase);
		free(cn->ppos);
		free(cn->fsid);
		free(cn->mid);
		free(cn->mat);
		free(cn->fsseq);
		s_free(&cn->mbuf);
		s_free(&cn->name);
		s_free(&cn->title);
		s_free(&cn->ptrsh);
		free(cn);
	}
	v_free(&cls);
	hd_pty->drop(id);
	hd_tm->free(tid);
	s_free(&rb);
	s_free(&rq);
	s_free(&in);
	s_free(&mo);
	_exit(0);
}

/* Let a descriptor through an exec, which is the inverse of hd_cloexec and
   the whole trick behind taking a session back: a pty master, a listening
   socket and a client's connection are all just descriptors, and a process
   that execs keeps the ones it has not marked to close. */
void hd_keepexec(int fd)
{
	int f;

	if (fd < 0)
		return;
	f = fcntl(fd, F_GETFD);
	if (f >= 0)
		fcntl(fd, F_SETFD, f & ~FD_CLOEXEC);
}

/* Where this module's own file is, from our own mappings: the exec has to
   load it again by name, and `need hold` only works when the module path
   happens to name it -- a session started by `mod load ./build/mods/hold.so`
   has no module path at all, and the resumed server would then find no hold
   module and the session would be lost. The same path is deliberate rather
   than merely convenient: after an upgrade it is the new file, which is the
   whole point. The " (deleted)" the kernel appends to a replaced inode is
   dropped, since what is wanted is the name, not the inode. */
int hd_selfmod(const char *name, str *out)
{
	FILE *f = fopen("/proc/self/maps", "r");
	char *line = 0;
	size_t cap = 0;
	int got = 0;

	if (!f)
		return 0;
	while (!got && getline(&line, &cap, f) > 0) {
		char *p = strstr(line, " /");
		char *d;

		if (!p || !strstr(line, name))
			continue;
		p++;
		d = strstr(p, " (deleted)");
		if (d)
			*d = 0;
		for (d = p; *d && *d != '\n'; d++)
			;
		*d = 0;
		s_cat(out, p);
		got = 1;
	}
	free(line);
	fclose(f);
	return got;
}

/* Re-exec this server on the hibr that is on disk now, taking the session
   with it (Gitea #198): a restart re-execs the *desktop* inside this
   process, so it can never replace this process's own modules, and the
   emulator every client is rendered from lives here. What is carried is
   small -- the descriptors, the program's pid, and the emulator written out
   by term's own save, whose format is appended to rather than rearranged so
   a new build reads an old file.
   Returns only when the exec did not happen, and then the session is
   untouched and still serving: nothing here closes anything or ends the
   program. It answers the id to carry on with, which is a new one when the
   exec did not happen and the terminal had to be taken back. */
int hd_upgrade(sh *s, const char *path, vec *cls, int id, int tid, int m,
	       int l)
{
	const char *hibr = hibr_get(s, "HIBR");
	long pid = hd_pty->pid(id);
	int rows = hd_tm->rows(tid), cols = hd_tm->cols(tid), nid;
	str st, rp, cmd, mp;
	FILE *f;
	size_t i;

	if (!hibr || !*hibr) {
		lg(HIBR_LERR, "hold upgrade: $HIBR names no shell to exec");
		return id;
	}
	s_init(&mp);
	s_init(&st);
	s_cat(&st, path);
	s_cat(&st, ".state");
	s_init(&rp);
	s_cat(&rp, path);
	s_cat(&rp, ".resume");
	if (!hd_tm->save(tid, st.p)) {
		lg(HIBR_LERR, "hold upgrade: cannot write %s", st.p);
		goto out;
	}
	f = fopen(rp.p, "w");
	if (!f) {
		lg(HIBR_LERR, "hold upgrade: cannot write %s", rp.p);
		goto out;
	}
	fprintf(f, "listen %d\n", l);
	fprintf(f, "pty %d %ld %d %d\n", m, pid, rows, cols);
	fprintf(f, "state %s\n", st.p);
	/* How far the origin has been normalised, carried across the exec.
	   It is what the program translates its own content by, and the
	   counter is this process's -- so without this line an upgrade
	   answers 0 to a program that was last told 12, and the program
	   moves every window back by twelve rows for a shift that never
	   came undone. A line the older reader does not know is skipped
	   by it, so a new server can still resume an old file and the
	   other way about. */
	fprintf(f, "shift %d %d\n", hd_shiftr, hd_shiftc);
	fprintf(f, "colours %d\n", hd_fdepth);
	for (i = 0; i < cls->n; i++) {
		struct hd_cli *cn = cls->p[i];

		/* front is not carried: a client that comes back is sent the
		   whole screen, which is what an attach already does, and a
		   stale front is the one thing that would leave it wrong. */
		fprintf(f, "client %d %d %d %d %d %d %d %d %s\n", cn->fd,
			cn->row, cn->col, cn->rows, cn->cols, cn->primary,
			cn->xpix, cn->ypix, cn->name.p ? cn->name.p : "");
		/* Its own line, after the client it belongs to: an older
		   reader skips a line it does not know, so both directions of
		   an upgrade still read. A display carried from a server older
		   than this has no line and is GX_UNKNOWN until it attaches
		   again, which draws half blocks rather than black. */
		fprintf(f, "gfx %d %d\n", cn->fd, cn->gfx);
		/* Where it was placed, which its later resizes are worked
		   out from (Gitea #409): its own line, as gfx's is. */
		if (cn->placed)
			fprintf(f, "placed %d %d %d %d %d\n", cn->fd, cn->prow,
				cn->pcol, cn->prows, cn->pcols);
		fprintf(f, "caps %d %d %d %d %d %d %d %d\n", cn->fd, cn->kbd,
			cn->copy, cn->mpix, cn->ptrask, cn->bce, cn->rep,
			cn->depth);
		/* And what it said it can take beyond pictures' kind -- edits
		   in place, holding the pointer, frames by descriptor -- on a
		   line of its own for the same reason. Without it every
		   display read "no" after an upgrade, which Restart Desktop
		   does, so edits stopped and every film's frame went out as a
		   new picture until each display attached again. */
		fprintf(f, "more %d %d %d %d\n", cn->fd, cn->editok, cn->lockok,
			cn->fdok);
		/* Whether it can be renewed, and onto what: the server that
		   resumes tells each one whose shell takes its own modules
		   (Gitea #491). An older reader skips the line, and its
		   clients simply stay on the code they have. */
		if (cn->cabi)
			fprintf(f, "carry %d %d\n", cn->fd, cn->cabi);
		/* And which Blit it said it is (HD_BVER), or a subsurface would
		   be drawn there at its buffer's pixels again after every
		   upgrade, until it attached again. */
		if (cn->bver)
			fprintf(f, "bver %d %d\n", cn->fd, cn->bver);
		hd_keepexec(cn->fd);
	}
	fclose(f);
	hd_keepexec(l);
	hd_keepexec(m);
	/* Let the pty go without ending the program or closing the master:
	   the exec must not take the desktop with it. */
	hd_pty->release(id);
	setenv("HIBR_HOLD_RESUME", rp.p, 1);
	/* All three, by the paths they were loaded from: hold asks for pty
	   and term through hibr_require, which falls back to walking the
	   module path -- and a session started with `mod load ./build/mods/
	   hold.so` has no module path at all, so hold's own init would fail
	   and the session would be lost at the exec. */
	s_init(&cmd);
	for (i = 0; i < 3; i++) {
		static const char *mods[] = { "pty.so", "term.so", "hold.so" };

		mp.n = 0;
		if (mp.p)
			mp.p[0] = 0;
		if (!hd_selfmod(mods[i], &mp))
			continue;
		s_cat(&cmd, "mod load ");
		s_cat(&cmd, mp.p);
		s_cat(&cmd, " || exit 1; ");
	}
	if (!cmd.n)
		s_cat(&cmd, "need hold || exit 1; ");
	s_cat(&cmd, "hold resume");
	execl(hibr, "hibr", "-c", cmd.p, (char *)0);
	lg(HIBR_LERR, "hold upgrade: cannot exec %s: carrying on", hibr);
	unsetenv("HIBR_HOLD_RESUME");
	unlink(st.p);
	unlink(rp.p);
	s_free(&cmd);
	/* Take the terminal back, or carrying on means carrying on without
	   one: the release above has already happened, so this process would
	   go on drawing and relaying a session whose pty it no longer has a
	   record of -- `hold list` answering a pid of -1, no client's size
	   ever reaching the program again, and its exit never noticed. That
	   is worse than either working or stopping, and it is what a $HIBR
	   that is there but not executable used to leave behind. */
	nid = hd_pty->adopt(m, pid, rows, cols);
	if (nid)
		id = nid;
	else
		lg(HIBR_LERR, "hold upgrade: cannot take the terminal back: "
			      "this session can no longer be resized");
out:
	s_free(&st);
	s_free(&rp);
	s_free(&mp);
	return id;
}

/* A client renewed onto new code says again what it can do: what the old
   code said is forgotten first, so a capability the new code does not claim
   is not left on. Its place, size, name and primary stay, and so does what
   its terminal is showing, since the same session goes on there. */
void hd_crenew(struct hd_cli *cn)
{
	cn->kbd = 0;
	cn->copy = 0;
	cn->mpix = 0;
	cn->bce = 0;
	cn->rep = 0;
	cn->ptrask = 0;
	cn->lockok = 0;
	cn->editok = 0;
	cn->fdok = 0;
	cn->dma = 0;
	cn->fnt = 0;
	free(cn->fnts);
	cn->fnts = 0;
	gx_facereset(&cn->fs);
	s_free(&cn->dmafmt);
	s_init(&cn->dmafmt);
	s_free(&cn->glrep);
	cn->hud = 0;
	cn->fsn = 0;
	cn->inrep = 0;
}

/* After an upgrade, every display whose client can renew itself onto the
   modules now on disk is told to (Gitea #491): one whose shell was built
   for another ABI could not load them, and is left on the code it has, as
   is one from before this, which never said it could. */
void hd_renewall(vec *cls)
{
	size_t i;
	int n = 0;

	for (i = 0; i < cls->n; i++) {
		struct hd_cli *cn = cls->p[i];

		if (cn->cabi != HIBR_ABI) {
			if (cn->cabi)
				lg(HIBR_LINF, "hold: %s runs a shell for ABI %d, "
					      "not %d: left as it is",
				   cn->name.p ? cn->name.p : "a display",
				   cn->cabi, HIBR_ABI);
			continue;
		}
		if (hd_send(cn->fd, HD_RENEW, 0, 0))
			n++;
	}
	if (n)
		lg(HIBR_LDBG, "hold: %d display(s) told to renew", n);
}

/* The other side of it: a server that has just been exec'd takes the
   session back. Everything it needs is in the file HIBR_HOLD_RESUME names
   and in the descriptors the exec kept open. */
int hd_resume(sh *s)
{
	const char *rp = hibr_get(s, "HIBR_HOLD_RESUME");
	char *line = 0;
	size_t lcap = 0;
	str name, stpath;
	int l = -1, m = -1, rows = 0, cols = 0, id = 0, tid = 0, at;
	long pid = 0;
	struct sigaction sa;
	vec cls;
	FILE *f;

	if (!rp || !*rp)
		return HIBR_FAIL;
	f = fopen(rp, "r");
	if (!f) {
		lg(HIBR_LERR, "hold resume: cannot read %s", rp);
		return HIBR_FAIL;
	}
	memset(&cls, 0, sizeof cls);
	s_init(&name);
	s_init(&stpath);
	signal(SIGHUP, SIG_IGN);
	signal(SIGPIPE, SIG_IGN);
	signal(SIGINT, SIG_IGN);
	signal(SIGQUIT, SIG_IGN);
	signal(SIGTSTP, SIG_IGN);
	signal(SIGCHLD, SIG_DFL);
	memset(&sa, 0, sizeof sa);
	sa.sa_handler = hd_onterm;
	sigaction(SIGTERM, &sa, 0);
	while (getline(&line, &lcap, f) > 0) {
		int fd, row, col, crows, ccols, prim, xp, yp, shr, shc, a, b, c, pa,
		    pb, pr, pd;

		if (sscanf(line, "listen %d", &l) == 1)
			continue;
		if (sscanf(line, "pty %d %ld %d %d", &m, &pid, &rows,
			   &cols) == 4)
			continue;
		if (!strncmp(line, "state ", 6)) {
			stpath.n = 0;
			s_add(&stpath, line + 6, strcspn(line + 6, " \t\r\n"));
			continue;
		}
		if (sscanf(line, "shift %d %d", &shr, &shc) == 2) {
			hd_shiftr = shr;
			hd_shiftc = shc;
			continue;
		}
		pa = 0;
		pb = 0;
		pr = 0;
		pd = 0;
		if (sscanf(line, "caps %d %d %d %d %d %d %d %d", &fd, &a, &b, &c,
			   &pa, &pb, &pr, &pd) >= 4) {
			struct hd_cli *ck = hd_cfind(&cls, fd);

			if (ck) {
				ck->kbd = !!a;
				ck->copy = !!b;
				ck->mpix = !!c;
				ck->ptrask = pa >= 0 && pa <= 2 ? pa : 0;
				ck->bce = !!pb;
				ck->rep = !!pr;
				ck->depth = pd == 24 || pd == 256 || pd == 16 ||
						    pd == 8 ? pd : 0;
			}
			continue;
		}
		if (sscanf(line, "colours %d", &pa) == 1) {
			hd_fdepth = pa == 24 || pa == 256 || pa == 16 || pa == 8 ?
					    pa : 0;
			continue;
		}
		if (sscanf(line, "more %d %d %d %d", &fd, &pa, &pb, &pr) == 4) {
			struct hd_cli *cm = hd_cfind(&cls, fd);

			if (cm) {
				cm->editok = pa != 0;
				cm->lockok = pb != 0;
				cm->fdok = pr != 0;
			}
			continue;
		}
		if (sscanf(line, "bver %d %d", &fd, &pa) == 2) {
			struct hd_cli *cb = hd_cfind(&cls, fd);

			if (cb)
				cb->bver = pa;
			continue;
		}
		if (sscanf(line, "carry %d %d", &fd, &pa) == 2) {
			struct hd_cli *cc = hd_cfind(&cls, fd);

			if (cc)
				cc->cabi = pa;
			continue;
		}
		if (sscanf(line, "placed %d %d %d %d %d", &fd, &row, &col,
			   &crows, &ccols) == 5) {
			struct hd_cli *cg = hd_cfind(&cls, fd);

			if (cg && crows > 0 && ccols > 0) {
				cg->prow = row;
				cg->pcol = col;
				cg->prows = crows;
				cg->pcols = ccols;
				cg->placed = 1;
			}
			continue;
		}
		if (sscanf(line, "gfx %d %d", &fd, &prim) == 2) {
			struct hd_cli *cg = hd_cfind(&cls, fd);

			if (cg && prim >= GX_UNKNOWN && prim <= GX_UNASKED)
				cg->gfx = prim;
			continue;
		}
		at = 0;
		if (sscanf(line, "client %d %d %d %d %d %d %d %d%n", &fd,
			   &row, &col, &crows, &ccols, &prim, &xp, &yp,
			   &at) == 8 && at > 0) {
			struct hd_cli *cn = xm(sizeof *cn);

			memset(cn, 0, sizeof *cn);
			s_init(&cn->title);
			s_init(&cn->name);
			s_init(&cn->mbuf);
			cn->fd = fd;
			cn->row = row;
			cn->col = col;
			cn->rows = crows;
			cn->cols = ccols;
			cn->primary = prim;
			cn->xpix = xp;
			cn->ypix = yp;
			cn->kwonce = 1;
			/* Unasked until a gfx line below says otherwise: a file
			   from a server older than the asking has none, and its
			   clients go on being sent what they were (Gitea #274). */
			cn->gfx = GX_UNASKED;
			name.n = 0;
			at += (int)strspn(line + at, " \t");
			s_add(&name, line + at, strcspn(line + at, " \t\r\n"));
			s_cat(&cn->name, name.p ? name.p : "");
			v_add(&cls, cn);
		}
	}
	free(line);
	s_free(&name);
	fclose(f);
	unlink(rp);
	unsetenv("HIBR_HOLD_RESUME");
	if (l < 0 || m < 0 || rows <= 0 || cols <= 0) {
		lg(HIBR_LERR, "hold resume: %s does not describe a session",
		   rp);
		s_free(&stpath);
		return HIBR_FAIL;
	}
	hd_selftitle("hold", hibr_get(s, "HIBR_HOLD"));
	id = hd_pty->adopt(m, pid, rows, cols);
	if (!id) {
		lg(HIBR_LERR, "hold resume: cannot take the terminal back");
		s_free(&stpath);
		return HIBR_FAIL;
	}
	tid = hd_tm->new(rows, cols);
	hd_relay(tid);
	if (stpath.n && !hd_tm->load(tid, stpath.p))
		lg(HIBR_LINF, "hold resume: starting from a blank screen");
	if (stpath.n)
		unlink(stpath.p);
	s_free(&stpath);
	/* The arrangement came back out of a file, so it is the first
	   thing this process has that nothing has checked. Normalising
	   runs from hd_union, and hd_union runs when a client attaches,
	   moves, drops or resizes -- none of which an upgrade is. So a
	   session that was already in a negative arrangement when its
	   server was replaced kept it, with the new code sitting there
	   unreached: `hold shift` answered 0 0 while `hold clients` still
	   read `client-6 -66 3`, and the display above the primary went
	   on drawing nothing. The whole point of upgrading a session is
	   to get the fix, so this is where it has to be applied
	   (Gitea #257, found live right after 0.99.220 shipped). */
	hd_union(&cls, id, tid);
	/* Every client is sent the whole screen again rather than a
	   difference from a front this process never had. */
	hd_rensend(&cls, tid);
	hd_renewall(&cls);
	hd_loop(s, hibr_get(s, "HIBR_HOLD"), l, m, id, tid, &cls);
	return HIBR_OK;
}
