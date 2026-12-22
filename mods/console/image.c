/* image -- a picture on the cell grid, as pixels the terminal paints.
 *
 * A bitmap is not cells: it is laid over a rectangle, and the grid knows
 * nothing about it. Drawing one straight at the screen is what this module's
 * own README forbids -- it corrupts whatever the diff writes next -- so a
 * picture is a *region* the console owns, and the ordinary diff is what
 * keeps it honest:
 *
 *   - A region is placed by cn_image: the pixels are encoded once and the
 *     bytes kept, with a hash of the cells underneath it as it was placed.
 *   - A flush emits a region's bytes only when they are new, so a still
 *     picture costs nothing a frame.
 *   - A flush skips the cells a live region covers, and leaves the front
 *     grid's idea of them alone, so a window clearing its own face every
 *     frame (which every window does, before drawing the picture again)
 *     does not paint over it.
 *   - When the cells underneath stop matching that hash -- the window moved,
 *     closed, another window came over it -- the region is dropped and its
 *     cells are invalidated, so the next flush paints the text that belongs
 *     there. Nothing has to tell the console a picture has gone.
 *
 * There are two encoders, and the difference between them is the one thing
 * a reader has to hold on to. A sixel (sixel.c) is paint: once it has gone
 * out the terminal has forgotten where it came from, and writing over those
 * cells is what removes it. A kitty picture (kitty.c) is an object with an
 * id: it stays above the text until it is deleted, so every region carries
 * its id and every path that drops or forgets one owes the terminal a
 * delete, which is what cn_kdel collects and cn_imgdels sends -- before the
 * diff, so the text underneath is painted in the same frame.
 *
 * A backend that could place pixels itself (a framebuffer, Blit) would
 * implement the same dp_api entry and never come here.
 */
#include "../boxscale.h"
#include "cn.h"
#include "../blitfr.h"
#include <unistd.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef struct cn_img {
	int row, col, h, w;	/* where it is, in screen cells, cropped to them */
	int wrow, wcol, wh, ww;	/* what the caller asked for, which may hang off the screen */
	unsigned sum;		/* of the pixels, so an unchanged frame is not re-encoded */
	unsigned under;		/* of the cells it covers, as they were when it was placed */
	int sent;		/* 0 until its bytes have gone out */
	int over;		/* text is drawn over this one, so it owns no cells */
	int lo;			/* a window's picture below the cells (Gitea #374) */
	int al;			/* RGBA over the cells, which keep their own colours */
	long z;			/* its kitty layer, 0 over the text */
	int live;		/* placed again this frame (an `over` one only) */
	long long orph;		/* when it stopped being placed, kept until a new one is sent */
	unsigned above;		/* of the cells over it, as they were when sent */
	unsigned id;		/* the kitty image's own id; 0 for a sixel */
	str data;		/* the encoded picture */
	unsigned *cell;		/* one averaged colour per cell, under-text only */
	char *pane;		/* the pane it was placed through, or null */
	int plive;		/* placed again since the last check */
	int moved;		/* on the terminal, and its pane moved since */
	/* A window's kitty picture keeps the pixels it was last sent as, at
	   the size they went out, so the next frame in the same rectangle can
	   be sent as the part that changed (Gitea #404). */
	unsigned char *prev;
	int piw, pih, psx, psy, psw, psh, ptw, pth;
	unsigned pgen;		/* the resize generation it was kept at */
	str edit;		/* edits not yet sent */
	size_t editb;		/* bytes of edits sent since the whole picture */
	int edited;		/* an edit has gone since it went out whole */
	/* Its pixels go by descriptor (Blit ADR 0202) and the terminal is
	   given only the placement: the frame number its last went as. */
	int fd;
	unsigned long long seq;
	/* The stream whose frames another program sends (Gitea #486): its
	   picture keeps this id for life and is placed again, never
	   replaced, when it moves. 0 for every other picture. */
	unsigned dma;
	/* A program window's subsurface (Gitea #496): drawn at its own size,
	   the sw by sh pixels at sx, sy of it, ox, oy into its first cell --
	   those as it is shown, and through its view v (Blit #159) where vset,
	   the buffer's own rectangle drawn at that size. */
	int sub, sx, sy, sw, sh, ox, oy;
	int vset, v[6];
} cn_img;

int cn_dsubv(unsigned sid, int *v);

static cn_img *cn_imgs;
static size_t cn_nimg, cn_imgcap;
static str cn_kdel;
static str cn_kdlate;

/* A kitty picture that has gone owes the terminal a delete. */
void cn_imgowe(unsigned id)
{
	if (!id)
		return;
	kt_del(&cn_kdel, id);
}

/* And one a *newer* picture has taken the place of owes one too -- but
   after the new one has gone out, never before it.
   
   The protocol's own words: "When re-transmitting image data for a
   specific id, the existing image and all its placements must be
   deleted. The new data replaces the old image data but is not
   actually displayed until a placement for it is created." So
   re-using an id for a changing picture is not the cheap replacement
   this file used to claim it was -- it is a delete and a place, with
   the delete first and the terminal showing whatever is under the
   cells in between. At one frame it is invisible; at a video's rate it
   is a flicker on every frame, reported as "we blank then draw, every
   frame ... only in pixel mode" (Gitea #199).
   
   So a replacement takes a new id and the old one is deleted behind
   it: there is never an instant with no placement. The cost is one
   extra escape of about thirty bytes a frame, against a payload of
   hundreds of kilobytes, and at most two images live for a region
   rather than one. */
void cn_imgowelate(unsigned id)
{
	if (!id)
		return;
	kt_del(&cn_kdlate, id);
}

/* The deletes owed by pictures that have been superseded this frame. */
size_t cn_imgdlate(str *b)
{
	size_t n = cn_kdlate.n;

	if (n)
		s_add(b, cn_kdlate.p, n);
	cn_kdlate.n = 0;
	return n;
}

/* FNV-1a, for "is this the same picture" and "are the cells under it still
   the ones it was placed over". Nothing keeps one of these across processes,
   so what it mixes is free to change -- which is why the big case reads eight
   bytes at a time and the small one does not.
 *
 * A screenful of pixels at 232x71 with an 8x16 cell is 6.03 MB, and a byte at
 * a time under tcc is 14.9 ms of it; the 64-bit form over whole words is
 * 3.45 ms (Gitea #113). But the same change made a four-byte call 10.2 ns
 * instead of 13.1, and cn_imgunder makes one per field per cell -- 49,416 of
 * them a frame for a full-screen sixel wallpaper -- so a word at a time
 * everywhere would have bought 11 ms on a placement, which the keep has made
 * rare, and paid 0.15 ms on every frame, which is a fifth of the desktop's
 * whole frame budget. Hence CN_HASHWORD: under it, byte for byte the code
 * that was there. Measure the small calls as well as the big one before
 * touching this again. */
#define CN_HASHWORD 64

unsigned cn_hash(const void *p, size_t n, unsigned h)
{
	const unsigned char *b = p;
	unsigned long long g;

	if (n < CN_HASHWORD) {
		while (n--) {
			h ^= *b++;
			h *= 16777619u;
		}
		return h;
	}
	g = h;
	while ((uintptr_t)b & 7) {
		g ^= *b++;
		g *= 1099511628211ull;
		n--;
	}
	/* Four words a pass into four running values, folded at the end: tcc
	   keeps every local in memory, so the loop's own bookkeeping was most
	   of the cost of one word a pass -- 21 instructions a word, 17 million
	   for a 1914x1078 frame, which a film at a dozen frames a second pays
	   on every one. */
	{
		unsigned long long g1 = g ^ 0x9e3779b97f4a7c15ull,
				   g2 = g ^ 0xc2b2ae3d27d4eb4full,
				   g3 = g ^ 0x165667b19e3779f9ull;
		const unsigned long long *w = (const unsigned long long *)b;

		while (n >= 32) {
			g = (g ^ w[0]) * 1099511628211ull;
			g1 = (g1 ^ w[1]) * 1099511628211ull;
			g2 = (g2 ^ w[2]) * 1099511628211ull;
			g3 = (g3 ^ w[3]) * 1099511628211ull;
			w += 4;
			n -= 32;
		}
		b = (const unsigned char *)w;
		g = ((g * 31 + g1) * 31 + g2) * 31 + g3;
	}
	while (n >= 8) {
		g ^= *(const unsigned long long *)b;
		g *= 1099511628211ull;
		b += 8;
		n -= 8;
	}
	while (n--) {
		g ^= *b++;
		g *= 1099511628211ull;
	}
	return (unsigned)(g ^ (g >> 32));
}

/* What the cells a region covers come to now. */
unsigned cn_imgunder(const cn_img *im)
{
	unsigned h = 2166136261u;
	int r, c;

	for (r = im->row; r < im->row + im->h && r < cn_back.rows; r++)
		for (c = im->col; c < im->col + im->w && c < cn_back.cols; c++) {
			cn_cell *k = &cn_back.c[r * cn_back.cols + c];
			unsigned v[3];

			/* The three in one call rather than one call each:
			   a cn_cell has a pointer between cp and fg, so they
			   are not a contiguous run to hash in place, and three
			   calls of four bytes cost 30.6 ns against this one
			   of twelve at 22. Per cell, every frame, for every
			   region that owns its cells. */
			v[0] = k->cp;
			v[1] = k->fg;
			v[2] = k->bg;
			h = cn_hash(v, sizeof v, h);
		}
	return h;
}

/* Make the front grid forget a region's cells, so the next flush paints the
   text that is really there. */
void cn_imgforget(const cn_img *im)
{
	int r, c;

	for (r = im->row; r < im->row + im->h && r < cn_front.rows; r++)
		for (c = im->col; c < im->col + im->w && c < cn_front.cols; c++)
			cn_front.c[r * cn_front.cols + c].cp = 0xFFFFFFFFu;
}

/* A stream's picture out of view keeps its id for when it comes back
   (Gitea #499): its input route at Blit is keyed by that id, and a picture
   placed again under a new one left the route on an id nothing drew -- a
   Firefox minimized and raised, or seen from another workspace, took no
   keys and no clicks. Only the placements go meanwhile; the stream ending
   deletes the image (cn_imgdmadrop). */
static unsigned *cn_parksid, *cn_parkid;
static size_t cn_nparked, cn_parkcap;
static int cn_imgending;

/* Remember a stream's id while its picture is out of view. */
void cn_imgpark(unsigned sid, unsigned id)
{
	size_t i;

	for (i = 0; i < cn_nparked; i++)
		if (cn_parksid[i] == sid) {
			cn_parkid[i] = id;
			return;
		}
	if (cn_nparked == cn_parkcap) {
		cn_parkcap = cn_parkcap ? cn_parkcap * 2 : 8;
		cn_parksid = xr(cn_parksid, cn_parkcap * sizeof *cn_parksid);
		cn_parkid = xr(cn_parkid, cn_parkcap * sizeof *cn_parkid);
	}
	cn_parksid[cn_nparked] = sid;
	cn_parkid[cn_nparked++] = id;
}

/* The id a stream's picture had before it went out of view, taken back:
   0 when it had none. */
unsigned cn_imgunpark(unsigned sid)
{
	size_t i;
	unsigned id;

	for (i = 0; i < cn_nparked; i++)
		if (cn_parksid[i] == sid) {
			id = cn_parkid[i];
			cn_parksid[i] = cn_parksid[--cn_nparked];
			cn_parkid[i] = cn_parkid[cn_nparked];
			return id;
		}
	return 0;
}

/* Drop region i. */
void cn_imgdrop(size_t i)
{
	if (i >= cn_nimg)
		return;
	cn_imgforget(&cn_imgs[i]);
	if (cn_imgs[i].dma && !cn_imgending) {
		kt_delp(&cn_kdel, cn_imgs[i].id);
		cn_imgpark(cn_imgs[i].dma, cn_imgs[i].id);
	} else {
		cn_imgowe(cn_imgs[i].id);
	}
	free(cn_imgs[i].cell);
	free(cn_imgs[i].pane);
	free(cn_imgs[i].prev);
	s_free(&cn_imgs[i].edit);
	s_free(&cn_imgs[i].data);
	cn_imgs[i] = cn_imgs[cn_nimg - 1];
	cn_nimg--;
}

/* Drop every region that has had an edit sent since it last went out
   whole: edits stopping (a display that cannot apply one has joined, Gitea
   #404) leaves hold keeping those pictures as a whole picture and the
   edits after it, which such a display would show as the picture before
   them. Dropped, the next placement is a whole picture again. */
void cn_imgunedit(void)
{
	size_t i = cn_nimg;

	while (i--)
		if (cn_imgs[i].edited)
			cn_imgdrop(i);
}

/* Window pictures by descriptor (Blit ADR 0202): -1, auto, straight to the
   frame socket of the Blit session this environment names, only where
   nothing is between the console and it; 1 through hold's server, which a
   desktop says from `hold descriptors` when every display can take them;
   0 never. The wallpaper never goes this way: it is placed rarely and
   kept, so there is nothing to win. */
int cn_imgfd = -1;
static int cn_bfd = -1, cn_bfdtried, cn_hud;
static const hf_api *cn_hf;

/* The frame socket of the Blit session this environment names, opened on
   first use for whichever needs it -- pictures, or the performance
   panel's status (Blit ADR 0203) -- and only where nothing is between. */
int cn_bfconn(void)
{
	const char *h = getenv("HIBR_HOLD");

	if (h && *h)
		return -1;
	if (!cn_bfdtried) {
		cn_bfdtried = 1;
		cn_bfd = bf_open();
	}
	return cn_bfd;
}

/* What hold offers for frames and status, asked for once. A module names
   one interface in its descriptor, and hold's is "hold", so "holdframes"
   cannot be found before hold is loaded: hold is asked for first. */
const hf_api *cn_hold(sh *s)
{
	if (!cn_hf && hibr_require(s, "hold", 1u))
		cn_hf = (const hf_api *)hibr_require(s, "holdframes", HF_API_VER);
	return cn_hf;
}

/* Whether Blit's performance panel wants this desktop's status: asked of
   hold's server in a held session, which knows each display's answer,
   and read off the frame socket where nothing is between. */
int cn_hudon(sh *s)
{
	const char *h = getenv("HIBR_HOLD");
	const hf_api *hf;

	if (h && *h) {
		hf = cn_hold(s);
		return hf && hf->hud(s);
	}
	if (cn_bfconn() < 0)
		return 0;
	if (bf_drain(cn_bfd, &cn_hud) < 0)
		cn_fdfail();
	return cn_bfd >= 0 && cn_hud;
}

/* Hand the panel its status, the n bytes at p, a line each -- only while
   it asks, which a Blit that speaks only version 1 never does. 1 when it
   went. */
int cn_status(sh *s, const char *p, size_t n)
{
	const char *h = getenv("HIBR_HOLD");
	const hf_api *hf;

	if (h && *h) {
		hf = cn_hold(s);
		return hf && hf->hud(s) && hf->status(s, p, n);
	}
	if (!cn_hudon(s))
		return 0;
	return bf_status(cn_bfd, p, n);
}

/* Drop every region whose pixels went by descriptor, so each is placed
   again whole on the terminal: frames have stopped -- turned off, a display
   that cannot take them joined, or the socket went away. */
void cn_imgfddrop(void)
{
	size_t i = cn_nimg;

	while (i--)
		if (cn_imgs[i].fd)
			cn_imgdrop(i);
}

/* Whether a window's picture may go by descriptor now. */
int cn_fdon(sh *s)
{
	const char *h;

	/* An app's own console sends on its own connection to hold. */
	if (cn_hl)
		return cw_picon();
	if (cn_imgfd == 0)
		return 0;
	if (cn_imgfd == 1)
		return cn_hold(s) != 0;
	h = getenv("HIBR_HOLD");
	if (h && *h)
		return 0;
	return cn_bfconn() >= 0;
}

/* Frames stopped going: back to the terminal for good in this mode, every
   picture that went this way placed again whole. */
void cn_fdfail(void)
{
	lg(HIBR_LDBG, "image: frames by descriptor stopped; pictures go on "
		      "the terminal again");
	if (cn_bfd >= 0)
		close(cn_bfd);
	cn_bfd = -1;
	bf_glreset(-1);
	cn_hud = 0;
	cn_imgfd = 0;
	cn_imgfddrop();
}

/* Send one whole frame, w by h pixels of RGB, for an image. 1 when it went;
   on a failure frames are off from here on. */
int cn_frsend(sh *s, unsigned id, unsigned long long seq,
	      const unsigned char *px, int w, int h)
{
	unsigned char hd[BF_HDR];
	int mfd, ok;

	mfd = bf_memfd(px, (size_t)w * h * 3);
	if (mfd < 0) {
		cn_fdfail();
		return 0;
	}
	bf_hdr(hd, id, seq, w, h);
	if (cn_imgfd == 1)
		ok = cn_hf && cn_hf->frame(s, hd, mfd);
	else
		ok = cn_bfd >= 0 && bf_drain(cn_bfd, &cn_hud) >= 0 &&
		     bf_send(cn_bfd, hd, mfd);
	close(mfd);
	if (!ok)
		cn_fdfail();
	return ok;
}

/* The next frame of a picture already placed by descriptor, in the same
   rectangle: only the frame goes, and the terminal hears nothing. 0 when it
   has to be placed again -- the size moved, or frames stopped. */
int cn_imgfdnext(sh *s, cn_img *im, const unsigned char *rgb, int iw, int ih,
		 unsigned sum)
{
	unsigned char *nb;
	int ok;

	if (!im->fd || im->piw != iw || im->pih != ih ||
	    im->pgen != (unsigned)cn_wgen || !cn_fdon(s))
		return 0;
	nb = cn_imgbuild(rgb, iw, ih, im->psx, im->psy, im->psw, im->psh,
			 im->ptw, im->pth);
	ok = cn_frsend(s, im->id, im->seq + 1, nb, im->ptw, im->pth);
	free(nb);
	if (!ok)
		return 0;
	im->seq++;
	im->sum = sum;
	im->under = cn_imgunder(im);
	im->plive = 1;
	return 1;
}

/* Read what the console's own frame socket has said, a line each, when
   nothing is between it and Blit: a RELEASE or an ERROR goes to bf_answer,
   the panel's request to cn_hud. -1 when the socket has gone, and frames
   by descriptor stop. */
int cn_bfdrain(void)
{
	if (cn_bfd < 0)
		return -1;
	if (bf_drain(cn_bfd, &cn_hud) < 0) {
		cn_fdfail();
		return -1;
	}
	return 0;
}

/* Place the picture of a stream whose frames another program sends (Gitea
   #486) in a pane's rectangle, below its cells as any window's picture on
   kitty is. A stream keeps one kitty id and one placement for as long as
   the region lasts: where the rectangle or the layer has changed the same
   placement is sent again where it now is, which Blit moves in place, since
   a new id would end a game's input route and let go of every held key. 1
   with the id in *cid; 0 when frames by descriptor cannot go here. */
/* Every stream's placement sent again at the next flush. A stream's picture
   is placed once for life and moved in place, so a hold server that has
   been replaced -- `hold upgrade`, whose emulator does not carry pictures
   across its exec -- would never learn where any game is, and forwarded
   none of its frames: the picture froze at the upgrade (Gitea #491). */
void cn_imgdmaresend(void)
{
	size_t i;

	for (i = 0; i < cn_nimg; i++)
		if (cn_imgs[i].dma)
			cn_imgs[i].sent = 0;
}

int cn_imgdma(sh *s, const char *pane, int row, int col, int h, int w,
	      unsigned sid, unsigned *cid)
{
	return cn_imgdmas(s, pane, row, col, h, w, sid, cid, 0);
}

/* The placement a stream's picture goes out as: its whole box, or a
   subsurface's own pixels -- through its view, the part of its buffer
   behind what it shows, drawn at the size it shows it. */
void cn_imgdmaput(cn_img *im)
{
	int b[4];

	if (im->sub == 2) {
		kt_placepc(im->w, im->h, im->id, 1, im->z, im->sx, im->sy,
			   im->sw, im->sh, &im->data);
	} else if (im->sub && im->vset) {
		bf_viewrect(im->v, im->sx, im->sy, im->sw, im->sh, b);
		kt_placesub(im->id, 1, b[0], b[1], b[2], b[3], im->ox, im->oy,
			    im->sw, im->sh, im->z, &im->data);
	} else if (im->sub) {
		kt_placesub(im->id, 1, im->sx, im->sy, im->sw, im->sh, im->ox,
			    im->oy, 0, 0, im->z, &im->data);
	} else {
		kt_placep(im->w, im->h, im->id, 1, im->z, &im->data);
	}
}

/* A stream's view has changed (Blit #159): a subsurface's placement made
   again through the view it is drawn through now, sent at the next flush. */
void cn_imgdmaview(unsigned sid)
{
	int v[6], vs;
	size_t i;
	cn_img *im;

	for (i = 0; i < cn_nimg; i++)
		if (cn_imgs[i].dma == sid && cn_imgs[i].sub == 1)
			break;
	if (i == cn_nimg)
		return;
	im = &cn_imgs[i];
	memset(v, 0, sizeof v);
	vs = cn_dsubv(sid, v);
	if (vs == im->vset && (!vs || !memcmp(v, im->v, sizeof v)))
		return;
	im->vset = vs;
	memcpy(im->v, v, sizeof v);
	im->data.n = 0;
	cn_imgdmaput(im);
	im->sent = 0;
	lg(HIBR_LDBG, "image: stream %u drawn %s its view", sid,
	   vs ? "through" : "without");
}

/* cn_imgdma, or a subsurface's picture placed within its window's body
   (Gitea #496) when sr is given. */
int cn_imgdmas(sh *s, const char *pane, int row, int col, int h, int w,
	       unsigned sid, unsigned *cid, const cn_dsubr *sr)
{
	int prow = 0, pcol = 0, ph = 0, pw = 0;
	int sx = 0, sy = 0, sw = 0, sh = 0, ox = 0, oy = 0, vs = 0, v[6];
	size_t i, j;
	cn_pane *pp;
	cn_img *im;
	long z;

	cn_wrote++;
	if (cn_hl)
		return cw_imgdma(pane, row, col, h, w, sid, cid, sr != 0);
	if (!cn_isopen() || !sid || !pane || h < 1 || w < 1)
		return 0;
	if (cn_gfx(s) != CN_GFX_KITTY || !cn_gfxsure(s) || !cn_fdon(s))
		return 0;
	if (!cn_prect(pane, &prow, &pcol, &ph, &pw))
		return 0;
	if (row < 0 || col < 0 || row + h > ph || col + w > pw)
		return 0;
	z = cn_imgz(pane, 1, 0);
	if (sr && sr->crop) {
		if (sr->pw < 1 || sr->ph < 1)
			return 0;
		sx = sr->px;
		sy = sr->py;
		sw = sr->pw;
		sh = sr->ph;
	} else if (sr && !cn_imgsubbox(sr, &row, &col, &h, &w, &sx, &sy, &sw,
				       &sh, &ox, &oy, &z)) {
		return 0;
	}
	memset(v, 0, sizeof v);
	if (sr && !sr->crop)
		vs = cn_dsubv(sid, v);
	row += prow;
	col += pcol;
	if (row < 0 || col < 0 || row + h > cn_back.rows ||
	    col + w > cn_back.cols)
		return 0;
	if ((pp = cn_pfind(pane)))
		pp->drawn = 1;
	cn_imgblank(row, col, h, w);
	for (i = 0; i < cn_nimg; i++)
		if (cn_imgs[i].dma == sid)
			break;
	if (i < cn_nimg) {
		im = &cn_imgs[i];
		im->plive = 1;
		*cid = im->id;
		if (im->row == row && im->col == col && im->h == h &&
		    im->w == w && im->z == z && im->pane &&
		    !strcmp(im->pane, pane) &&
		    im->sub == (sr ? (sr->crop ? 2 : 1) : 0) &&
		    (!sr || (im->sx == sx && im->sy == sy && im->sw == sw &&
			     im->sh == sh && im->ox == ox && im->oy == oy)) &&
		    im->vset == vs && !memcmp(im->v, v, sizeof v))
			return 1;
		lg(HIBR_LDBG, "image: stream %u moved to %d,%d %dx%d", sid,
		   row, col, w, h);
		cn_imgforget(im);
		free(im->pane);
		im->pane = xs(pane);
		im->row = im->wrow = row;
		im->col = im->wcol = col;
		im->h = im->wh = h;
		im->w = im->ww = w;
		im->z = z;
		im->sub = sr ? (sr->crop ? 2 : 1) : 0;
		im->sx = sx;
		im->sy = sy;
		im->sw = sw;
		im->sh = sh;
		im->ox = ox;
		im->oy = oy;
		im->vset = vs;
		memcpy(im->v, v, sizeof v);
		im->data.n = 0;
		cn_imgdmaput(im);
		im->sent = 0;
		return 1;
	}
	j = 0;
	while (j < cn_nimg) {
		cn_img *o = &cn_imgs[j];

		if (!o->over && !o->lo && o->row < row + h &&
		    row < o->row + o->h && o->col < col + w &&
		    col < o->col + o->w) {
			lg(HIBR_LDBG, "image: dropped, a stream was placed "
				      "over it");
			cn_imgdrop(j);
			continue;
		}
		j++;
	}
	if (cn_nimg == cn_imgcap) {
		size_t nc = cn_imgcap ? cn_imgcap * 2 : 4;
		cn_img *na = xm(nc * sizeof *na);

		memset(na, 0, nc * sizeof *na);
		if (cn_nimg)
			memcpy(na, cn_imgs, cn_nimg * sizeof *na);
		free(cn_imgs);
		cn_imgs = na;
		cn_imgcap = nc;
	}
	im = &cn_imgs[cn_nimg++];
	memset(im, 0, sizeof *im);
	im->row = im->wrow = row;
	im->col = im->wcol = col;
	im->h = im->wh = h;
	im->w = im->ww = w;
	im->lo = 1;
	im->z = z;
	im->pane = xs(pane);
	im->plive = 1;
	im->fd = 1;
	im->dma = sid;
	im->id = cn_imgunpark(sid);
	if (!im->id)
		im->id = kt_id();
	else
		lg(HIBR_LDBG, "image: stream %u back in view under %u", sid, im->id);
	im->sub = sr ? (sr->crop ? 2 : 1) : 0;
	im->sx = sx;
	im->sy = sy;
	im->sw = sw;
	im->sh = sh;
	im->ox = ox;
	im->oy = oy;
	im->vset = vs;
	memcpy(im->v, v, sizeof v);
	s_init(&im->data);
	cn_imgdmaput(im);
	*cid = im->id;
	lg(HIBR_LDBG, "image: stream %u placed as %u at %d,%d %dx%d", sid,
	   im->id, row, col, w, h);
	return 1;
}

/* The boxes a pane's own pictures under the cells fill, in screen cells, into
   *box -- row, column, height and width each -- which the caller frees; how
   many. Pictures that overlap share one: a program's window and its
   subsurfaces are drawn over each other, and are one thing to look at. */
size_t cn_imgboxes(const char *pane, int **box)
{
	size_t i, k, n = 0;
	int *b = 0, r, c, r1, c1;

	for (i = 0; i < cn_nimg; i++) {
		cn_img *im = &cn_imgs[i];

		if (!im->lo || im->al || !im->id || im->h < 1 || im->w < 1 ||
		    !im->pane || strcmp(im->pane, pane))
			continue;
		r = im->row;
		c = im->col;
		r1 = r + im->h;
		c1 = c + im->w;
		for (k = 0; k < n;) {
			int *q = b + k * 4;

			if (q[0] >= r1 || r >= q[0] + q[2] || q[1] >= c1 ||
			    c >= q[1] + q[3]) {
				k++;
				continue;
			}
			/* Taken in, and those before it looked at again: the
			   box has grown. */
			if (q[0] + q[2] > r1)
				r1 = q[0] + q[2];
			if (q[1] + q[3] > c1)
				c1 = q[1] + q[3];
			if (q[0] < r)
				r = q[0];
			if (q[1] < c)
				c = q[1];
			n--;
			memmove(q, q + 4, (n - k) * 4 * sizeof *b);
			k = 0;
		}
		b = xr(b, (n + 1) * 4 * sizeof *b);
		b[n * 4] = r;
		b[n * 4 + 1] = c;
		b[n * 4 + 2] = r1 - r;
		b[n * 4 + 3] = c1 - c;
		n++;
	}
	*box = b;
	return n;
}

/* The picture under a kitty id has n new frames. */
void cn_imgframes(unsigned id, int n)
{
	size_t i;

	for (i = 0; i < cn_nimg; i++)
		if (id && cn_imgs[i].id == id && cn_imgs[i].pane) {
			cn_tintframe(cn_imgs[i].pane, n);
			return;
		}
}

/* The kitty id a stream's picture has now, or 0 when it has none. */
unsigned cn_imgdmaid(unsigned sid)
{
	size_t i;

	if (cn_hl)
		return cw_dmaslot(sid);
	for (i = 0; i < cn_nimg; i++)
		if (cn_imgs[i].dma == sid)
			return cn_imgs[i].id;
	return 0;
}

/* Drop a stream's picture, if it has one. */
void cn_imgdmadrop(unsigned sid)
{
	size_t i;
	unsigned id;

	if (cn_hl) {
		cw_dmadrop(sid);
		return;
	}
	id = cn_imgunpark(sid);
	for (i = 0; i < cn_nimg; i++)
		if (cn_imgs[i].dma == sid) {
			cn_imgending = 1;
			cn_imgdrop(i);
			cn_imgending = 0;
			return;
		}
	if (id)
		cn_imgowe(id);
}

/* Drop every region: the screen is being left, or cleared outright. */
void cn_imgclear(void)
{
	cn_tintclear();
	while (cn_nimg)
		cn_imgdrop(cn_nimg - 1);
}

/* One averaged colour per cell of a picture drawn under the text, kept with
   the region (Gitea #184). A cell has no alpha, so "the shadow darkens the
   wallpaper" and "this window is translucent over it" are both a colour that
   has to be *computed*: the picture's own colour under that cell, scaled.
   Only for an under-text picture -- one that owns its cells has nothing
   drawn over it to darken -- and it rides along with the pass that already
   walks these pixels to hash them. About 49 kB for a full screen, and it
   dies with the region, so a keep (ADR 0037) costs nothing. */
static void cn_imgcells(cn_img *im, const unsigned char *rgb, int iw,
			int sx, int sy, int sw, int sh)
{
	int r, c;
	size_t n = (size_t)im->h * im->w;

	if (n < 1 || !rgb)
		return;
	im->cell = xm(n * sizeof *im->cell);
	for (r = 0; r < im->h; r++) {
		int y0 = sy + (int)((long long)r * sh / im->h);
		int y1 = sy + (int)((long long)(r + 1) * sh / im->h);

		if (y1 <= y0)
			y1 = y0 + 1;
		if (y1 > sy + sh)
			y1 = sy + sh;
		for (c = 0; c < im->w; c++) {
			int x0 = sx + (int)((long long)c * sw / im->w);
			int x1 = sx + (int)((long long)(c + 1) * sw / im->w);
			unsigned long tr = 0, tg = 0, tb = 0, cnt = 0;
			int x, y;

			if (x1 <= x0)
				x1 = x0 + 1;
			if (x1 > sx + sw)
				x1 = sx + sw;
			for (y = y0; y < y1; y++)
				for (x = x0; x < x1; x++) {
					const unsigned char *p =
						rgb + ((size_t)y * iw + x) * 3;

					tr += p[0];
					tg += p[1];
					tb += p[2];
					cnt++;
				}
			im->cell[(size_t)r * im->w + c] = cnt ?
				(DP_RGB | ((unsigned)(tr / cnt) << 16) |
				 ((unsigned)(tg / cnt) << 8) |
				 (unsigned)(tb / cnt)) : DP_DEFAULT;
		}
	}
}

/* Whether a picture drawn under the text covers this cell, with no
   interest in its colour there. */
int cn_imgunderat(int row, int col)
{
	size_t i;

	for (i = 0; i < cn_nimg; i++) {
		cn_img *im = &cn_imgs[i];

		if ((!im->over && !im->lo) || im->al)
			continue;
		if (row >= im->row && row < im->row + im->h &&
		    col >= im->col && col < im->col + im->w)
			return 1;
	}
	return 0;
}

/* The cells a window's picture shows through, made the terminal's own: a
   picture below the cells shows only where a cell has no background of its
   own, and every window fills its face in a colour before placing one. What
   the window draws after it, and every window above it, covers it as cells
   do, which is the point (Gitea #374). */
void cn_imgblank(int row, int col, int h, int w)
{
	int r, c;
	cn_cell *k;

	for (r = row; r < row + h && r < cn_back.rows; r++) {
		cn_split(r, col);
		if (col + w < cn_back.cols)
			cn_split(r, col + w);
		for (c = col; c < col + w && c < cn_back.cols; c++) {
			k = &cn_back.c[(size_t)r * cn_back.cols + c];
			cn_cellset(k, ' ', 0, 0);
			k->fg = DP_DEFAULT;
			k->bg = DP_DEFAULT;
			k->attr = 0;
			k->link = 0;
			k->w = 1;
			k->cont = 0;
		}
	}
}

/* The picture's own colour at a cell, for anything that has to paint over
   an under-text picture in a colour that looks like the picture. 0 when no
   such picture covers it, which is every cell on a desktop whose wallpaper
   is glyphs rather than pixels. */
int cn_imgcellat(int row, int col, unsigned *out)
{
	size_t i;

	for (i = 0; i < cn_nimg; i++) {
		cn_img *im = &cn_imgs[i];

		if (!im->over || !im->cell)
			continue;
		if (row < im->row || row >= im->row + im->h ||
		    col < im->col || col >= im->col + im->w)
			continue;
		*out = im->cell[(size_t)(row - im->row) * im->w +
				(col - im->col)];
		return *out != DP_DEFAULT;
	}
	return 0;
}

/* Whether a cell is inside a region that owns it, so the diff leaves it
   alone. A picture drawn under text owns nothing: the text has to go out. */
int cn_imgat(int row, int col)
{
	size_t i;

	for (i = 0; i < cn_nimg; i++)
		if (!cn_imgs[i].over && !cn_imgs[i].lo &&
		    row >= cn_imgs[i].row && row < cn_imgs[i].row + cn_imgs[i].h &&
		    col >= cn_imgs[i].col && col < cn_imgs[i].col + cn_imgs[i].w)
			return 1;
	return 0;
}

/* Whether any cell of a rectangle is inside a picture that owns its
   cells: cn_imgat asked of the whole rectangle at once, one test a region
   rather than one walk of them all a cell. */
int cn_imgrect(int row, int col, int h, int w)
{
	size_t i;

	for (i = 0; i < cn_nimg; i++)
		if (!cn_imgs[i].over && !cn_imgs[i].lo &&
		    row < cn_imgs[i].row + cn_imgs[i].h &&
		    cn_imgs[i].row < row + h &&
		    col < cn_imgs[i].col + cn_imgs[i].w &&
		    cn_imgs[i].col < col + w)
			return 1;
	return 0;
}

/* Box-filter a rectangle of an RGBA bitmap into w by h pixels, as
   cn_imgscalesrc does RGB: each colour weighted by its own alpha, so a
   transparent pixel's colour -- whatever the file left there -- never
   darkens or tints the edge it is averaged into. */
void cn_imgscalea(const unsigned char *in, int iw, int rx, int ry, int rw,
		  int rh, unsigned char *out, int w, int h)
{
	int x, y, sx, sy, x0, x1, y0, y1;

	for (y = 0; y < h; y++) {
		y0 = ry + (int)((long long)y * rh / h);
		y1 = ry + (int)((long long)(y + 1) * rh / h);
		if (y1 <= y0)
			y1 = y0 + 1;
		for (x = 0; x < w; x++) {
			unsigned long long r = 0, g = 0, b = 0, a = 0, n = 0;
			unsigned char *o = out + ((size_t)y * w + x) * 4;

			x0 = rx + (int)((long long)x * rw / w);
			x1 = rx + (int)((long long)(x + 1) * rw / w);
			if (x1 <= x0)
				x1 = x0 + 1;
			for (sy = y0; sy < y1; sy++)
				for (sx = x0; sx < x1; sx++) {
					const unsigned char *p =
						in + ((size_t)sy * iw + sx) * 4;

					r += (unsigned long long)p[0] * p[3];
					g += (unsigned long long)p[1] * p[3];
					b += (unsigned long long)p[2] * p[3];
					a += p[3];
					n++;
				}
			o[0] = a ? (unsigned char)(r / a) : 0;
			o[1] = a ? (unsigned char)(g / a) : 0;
			o[2] = a ? (unsigned char)(b / a) : 0;
			o[3] = (unsigned char)(a / n);
		}
	}
}

/* Box-filter a rectangle of a bitmap into w by h pixels. iw is the whole
   bitmap's width, which is its stride, and rx,ry,rw,rh is the part to take:
   the source rectangle is what lets a picture be *cropped* to the screen
   rather than squashed into it, which is what a zoom or a center wallpaper
   means (Gitea #117). The backend scales, not the caller: only the backend
   knows what a cell measures, and four modules had otherwise each grown a
   scaler of their own. */
void cn_imgscalesrc(const unsigned char *in, int iw, int ih,
		    int rx, int ry, int rw, int rh,
		    unsigned char *out, int w, int h)
{
	(void)ih;
	bx_scale(in, iw, rx, ry, rw, rh, out, w, h);
}

/* The kitty layer a picture goes in: the wallpaper's at the bottom, a
   window's picture above it by where its pane is in the stack, counted from
   the bottom so that opening a window moves nobody else's, and 0 -- over the
   text -- for anything else. Two windows' pictures that overlap are then
   drawn in the windows' order: at one z the terminal orders them by image
   id, and a playing film takes a new id every frame, so it would be drawn
   over whatever window was in front of it (Gitea #382). The topmost of a
   long stack stops at CN_ZUNDER, the band's top. */
long cn_imgz(const char *pane, int lo, unsigned flags)
{
	size_t i;

	if (flags & DP_IMG_UNDER)
		return CN_ZWALL;
	if (!lo)
		return 0;
	for (i = 0; i < cn_panes.n; i++)
		if (!strcmp(((cn_pane *)cn_panes.p[i])->nm, pane))
			break;
	if ((long)CN_ZWALL + 1 + ((long)i + 1) * CN_ZBAND > (long)CN_ZUNDER)
		return (long)CN_ZUNDER - CN_ZBAND / 2;
	return (long)CN_ZWALL + 1 + (long)i * CN_ZBAND + CN_ZBAND / 2;
}

/* Where a subsurface goes (Gitea #496): from its window body's h by w cells
   at *row, *col of the pane and its place in the body's own pixels, the
   cells it covers -- into *row, *col, *h, *w -- the part of it inside the
   body as a source rectangle, its offset into the first of those cells, and
   its layer, its slot from the window's own. 0 when none of it is in the
   body, or a cell's size is not known. */
int cn_imgsubbox(const cn_dsubr *sr, int *row, int *col, int *h, int *w,
		 int *sx, int *sy, int *sw, int *sh, int *ox, int *oy, long *z)
{
	int cw = 0, ch = 0, x0, y0, x1, y1, slot = sr->slot;

	cn_cellpx(&cw, &ch);
	if (cw < 2 || ch < 2 || sr->pw < 1 || sr->ph < 1)
		return 0;
	x0 = sr->px > 0 ? sr->px : 0;
	y0 = sr->py > 0 ? sr->py : 0;
	x1 = sr->px + sr->pw < *w * cw ? sr->px + sr->pw : *w * cw;
	y1 = sr->py + sr->ph < *h * ch ? sr->py + sr->ph : *h * ch;
	if (x1 <= x0 || y1 <= y0)
		return 0;
	*sx = x0 - sr->px;
	*sy = y0 - sr->py;
	*sw = x1 - x0;
	*sh = y1 - y0;
	*ox = x0 % cw;
	*oy = y0 % ch;
	*row += y0 / ch;
	*col += x0 / cw;
	*w = (*ox + *sw + cw - 1) / cw;
	*h = (*oy + *sh + ch - 1) / ch;
	if (slot >= CN_ZBAND / 2)
		slot = CN_ZBAND / 2 - 1;
	if (slot <= -CN_ZBAND / 2)
		slot = -(CN_ZBAND / 2 - 1);
	*z += slot;
	return 1;
}

/* The pixels a kitty picture goes out as: the sx, sy, sw by sh of the iw by
   ih source, at tw by th -- a copy per row where that is the size it is
   wanted at, a box filter otherwise. Always a buffer of its own. */
unsigned char *cn_imgbuild(const unsigned char *rgb, int iw, int ih, int sx,
			   int sy, int sw, int sh, int tw, int th)
{
	unsigned char *px = xm((size_t)tw * th * 3);
	int y;

	if (tw == sw && th == sh)
		for (y = 0; y < th; y++)
			memcpy(px + (size_t)y * tw * 3,
			       rgb + ((size_t)(sy + y) * iw + sx) * 3,
			       (size_t)tw * 3);
	else
		cn_imgscalesrc(rgb, iw, ih, sx, sy, sw, sh, px, tw, th);
	return px;
}

/* Send a window's changed picture as the part that changed (Gitea #404):
   the rectangle bounding every pixel that differs from what was last sent,
   edited into the image already on the terminal with kitty's a=f,r=1. 1
   when that was done -- or nothing had changed -- and 0 when the picture
   has to go out whole: a terminal that cannot edit, a size that moved, a
   change over most of it, or edits adding up to more than one whole
   picture since the last, which keeps what hold has to carry bounded.
   Where the terminal takes an edit of the whole picture in place
   (cn_canwhole) those last two go as exactly that, into the same image:
   a film's every frame was a new image and the old one deleted behind
   it, which on Blit is a new texture and a placement torn down per
   frame. An edit of all of it starts the count again, because hold's
   emulator keeps it in place of the edits before it. */
int cn_imgtry(cn_img *im, const unsigned char *rgb, int iw, int ih,
	      unsigned sum)
{
	unsigned char *nb, *sub;
	const unsigned char *a, *b;
	int x0, y0, x1 = -1, y1 = -1, x, y, bw, bh, whole = 0;
	size_t full, n, row;

	if (!cn_canedit() || !im->id || im->over || !im->prev || !im->sent ||
	    im->piw != iw || im->pih != ih || im->pgen != (unsigned)cn_wgen)
		return 0;
	nb = cn_imgbuild(rgb, iw, ih, im->psx, im->psy, im->psw, im->psh,
			 im->ptw, im->pth);
	row = (size_t)im->ptw * 3;
	x0 = im->ptw;
	y0 = im->pth;
	for (y = 0; y < im->pth; y++) {
		a = im->prev + (size_t)y * row;
		b = nb + (size_t)y * row;
		if (!memcmp(a, b, row))
			continue;
		if (y < y0)
			y0 = y;
		y1 = y;
		for (x = 0; x < x0; x++)
			if (memcmp(a + x * 3, b + x * 3, 3)) {
				x0 = x;
				break;
			}
		for (x = im->ptw - 1; x > x1; x--)
			if (memcmp(a + x * 3, b + x * 3, 3)) {
				x1 = x;
				break;
			}
	}
	if (y1 >= 0) {
		bw = x1 - x0 + 1;
		bh = y1 - y0 + 1;
		full = (size_t)im->ptw * im->pth * 4;
		if ((long long)bw * bh * 10 > (long long)im->ptw * im->pth * 6 ||
		    im->editb + (size_t)bw * bh * 4 > full) {
			if (!cn_canwhole()) {
				free(nb);
				return 0;
			}
			whole = 1;
			x0 = y0 = 0;
			bw = im->ptw;
			bh = im->pth;
		}
		if (whole) {
			sub = nb;
		} else {
			sub = xm((size_t)bw * bh * 3);
			for (y = 0; y < bh; y++)
				memcpy(sub + (size_t)y * bw * 3,
				       nb + ((size_t)(y0 + y) * im->ptw + x0) * 3,
				       (size_t)bw * 3);
		}
		if (whole)
			im->edit.n = 0;
		n = im->edit.n;
		kt_edit(sub, bw, bh, x0, y0, im->id, &im->edit);
		im->editb = whole ? 0 : im->editb + (im->edit.n - n);
		im->edited = 1;
		if (!whole)
			free(sub);
		lg(HIBR_LDBG, "image: %d,%d edited, %dx%d of %dx%d pixels, %zu bytes",
		   im->row, im->col, bw, bh, im->ptw, im->pth, im->edit.n - n);
	}
	free(im->prev);
	im->prev = nb;
	im->sum = sum;
	im->under = cn_imgunder(im);
	im->plive = 1;
	return 1;
}

/* Place a picture: w by h cells at row, col, from iw by ih pixels of RGB.
   With a pane, row and col are the pane's own, and anything past its edge is
   refused rather than drawn outside it -- the same discipline cn_pput gives
   text. 0 when this terminal cannot paint pixels, so the caller falls back
   to its own cells; 1 once the region is the console's to keep. */
int cn_image(sh *s, const char *pane, int row, int col, int h, int w,
	     const unsigned char *rgb, int iw, int ih, unsigned flags)
{
	int prow = 0, pcol = 0, ph = 0, pw = 0, cw = 0, chh = 0, tw, th, k;
	int wrow, wcol, wh, ww, vr0, vc0, vr1, vc1, sx, sy, sw, sh, comp, lo, al, bpp;
	long z;
	unsigned char *px = 0;
	unsigned sum, reuse = 0;
	size_t i;
	cn_img *im;

	cn_wrote++;

	/* An app's own console has no terminal: its pictures go to the
	   session's server itself, and the desktop places them (ADR 0050). */
	if (cn_hl)
		return rgb ? cw_image(pane, row, col, h, w, rgb, iw, ih, flags) : 0;
	if (!cn_isopen() || !rgb || h < 1 || w < 1 || iw < 1 || ih < 1)
		return 0;
	k = cn_gfx(s);
	if (k != CN_GFX_SIXEL && k != CN_GFX_KITTY)
		return 0;
	/* And only when that is known rather than guessed from a name
	   (Gitea #249). A bitmap committed on a guess claims its cells and
	   is dropped by the terminal, which leaves a black rectangle no
	   repaint reaches; the caller falls back to cells for the frame or
	   two until the terminal has answered, which costs nothing. */
	if (!cn_gfxsure(s))
		return 0;
	/* A picture with its own transparency is laid over a pane's cells and
	   blended onto them by the terminal, which only one that keeps
	   pictures as objects can do: a sixel is paint and has no alpha, so
	   the caller lays it over a colour of its own instead. */
	al = (flags & CN_IMG_ALPHA) ? 1 : 0;
	if (al && (k != CN_GFX_KITTY || !pane))
		return 0;
	bpp = al ? 4 : 3;
	/* A window's picture on a terminal that keeps pictures as objects goes
	   below the cells (Gitea #374), where a window over part of it covers
	   that part. Over the text, as before, it had to be dropped whole the
	   moment anything was drawn inside it -- every frame, while anything
	   overlapped it -- which is a blank window. A sixel is paint and has no
	   layers, so it stays over the text. */
	lo = (pane && k == CN_GFX_KITTY && !(flags & DP_IMG_UNDER)) || al;
	cn_cellpx(&cw, &chh);
	if (cw < 2 || chh < 2)
		return 0;
	if (pane) {
		cn_pane *pp;

		if (!cn_prect(pane, &prow, &pcol, &ph, &pw))
			return 0;
		if (row < 0 || col < 0 || row + h > ph || col + w > pw)
			return 0;
		row += prow;
		col += pcol;
		/* Placing a picture through a pane is drawing that pane, so its
		   pictures not placed again this frame go at the flush. Only
		   cell writes said so, and a full-screen game draws no cells:
		   moved to another display, its old picture stayed on the
		   first for good. */
		if ((pp = cn_pfind(pane)))
			pp->drawn = 1;
	}
	/* A top pane -- the desktop's menu bar -- is above every picture, and
	   a bitmap cannot leave a hole for it: a window in pixels dragged over
	   the bar would cover it. So a picture that owns its cells is placed
	   as the parts on either side of the pane's rows, each a picture of
	   its own rows of the bitmap, which a row of RGB already is at an
	   offset into the buffer. A picture under the text is left whole,
	   since the pane's own cells cover it by construction. */
	if (!(flags & DP_IMG_UNDER) && !lo) {
		cn_pane *tp = cn_ptopin(row, col, h, w);

		if (tp) {
			int a = 0, b = 0, th = tp->row - row;
			int bh = row + h - (tp->row + tp->h);
			int py;

			if (th > 0) {
				py = (int)((long long)th * ih / h);
				if (py > 0)
					a = cn_image(s, 0, row, col, th, w, rgb,
						     iw, py, flags);
			}
			if (bh > 0) {
				py = (int)((long long)(h - bh) * ih / h);
				if (py < ih)
					b = cn_image(s, 0, tp->row + tp->h, col,
						     bh, w,
						     rgb + (size_t)py * iw * 3,
						     iw, ih - py, flags);
			}
			lg(HIBR_LDBG, "picture at %d,%d cut around top pane %s",
			   row, col, tp->nm);
			return a || b;
		}
	}
	/* What the caller asked for, before the screen's edges are allowed to
	   crop it: that rectangle is what names this region from one frame to
	   the next, so the identity checks below and cn_imgkeep compare it
	   rather than where the picture actually ended up. Comparing the
	   cropped one instead would make a zoom wallpaper a new region every
	   frame -- a fresh kitty id, a delete owed for the old one, and all
	   6.3 MB of it hashed and encoded again. */
	wrow = row;
	wcol = col;
	wh = h;
	ww = w;
	/* The screen's own edges crop rather than refuse. A zoom or a center
	   wallpaper is *meant* to hang off the screen -- dt_wallfit gives a
	   negative row or column for it on purpose -- and until 0.99.95 this
	   returned 0, so img fell back to half-block cells and neither mode
	   had ever been pixels on any terminal (Gitea #117). Cropping is what
	   those two modes mean; squashing the picture into the visible
	   rectangle is the other thing that could be done here and is not
	   what they promise. A *pane's* edge still refuses, which is a
	   different contract: a window's picture must not spill, and a caller
	   computing a rectangle larger than its own pane has a bug worth
	   seeing as a fallback to cells. */
	vr0 = row < 0 ? 0 : row;
	vc0 = col < 0 ? 0 : col;
	vr1 = row + h > cn_back.rows ? cn_back.rows : row + h;
	vc1 = col + w > cn_back.cols ? cn_back.cols : col + w;
	if (vr1 <= vr0 || vc1 <= vc0)
		return 0;
	/* Which part of the bitmap that leaves, as the difference of two
	   rounded offsets rather than a product of the visible width: the
	   difference cannot land past the end of the buffer where iw is not a
	   whole multiple of w, and a product can. */
	sx = (int)((long long)(vc0 - col) * iw / w);
	sy = (int)((long long)(vr0 - row) * ih / h);
	sw = (int)((long long)(vc1 - col) * iw / w) - sx;
	sh = (int)((long long)(vr1 - row) * ih / h) - sy;
	if (sw < 1)
		sw = 1;
	if (sh < 1)
		sh = 1;
	if (sx + sw > iw)
		sw = iw - sx;
	if (sy + sh > ih)
		sh = ih - sy;
	if (sw < 1 || sh < 1)
		return 0;
	row = vr0;
	col = vc0;
	h = vr1 - vr0;
	w = vc1 - vc0;
	/* A window's picture shows through blanked cells from below; one with
	   its own transparency is over the cells as they are, which is the
	   whole of what it is for. */
	if (lo && !al)
		cn_imgblank(row, col, h, w);
	z = al ? CN_ZOVER : cn_imgz(pane, lo, flags);
	sum = cn_hash(rgb, (size_t)iw * ih * bpp, 2166136261u);
	sum = cn_hash(&flags, sizeof flags, sum);
	for (i = 0; i < cn_nimg; i++) {
		im = &cn_imgs[i];
		if (im->dma || im->wrow != wrow || im->wcol != wcol ||
		    im->wh != wh || im->ww != ww)
			continue;
		/* The same rectangle is not the same region when one is the
		   wallpaper under the text and the other a window's picture:
		   a full-screen window's picture has exactly the display's
		   rectangle, and so does a wallpaper drawn to fill it, and
		   each took the other for its own older self and dropped it
		   -- the wallpaper placed whole again on every repaint, and
		   never kept between (Gitea #418). */
		if (im->over != ((flags & DP_IMG_UNDER) ? 1 : 0) || im->lo != lo ||
		    im->al != al)
			continue;
		/* Its window moved in the stack: the same picture at another
		   layer, which the terminal takes as a new placement. */
		if (im->sum == sum && im->z == z) {
			/* The same picture in the same place: it is already on
			   screen. One that owns its cells takes whatever this
			   frame has drawn as its own again; one drawn under
			   text is simply still wanted, which is what keeps it
			   (a caller that stops placing it is what makes it
			   go). */
			if (im->over) {
				im->live = 1;
				im->orph = 0;
			} else {
				im->under = cn_imgunder(im);
				im->plive = 1;
			}
			return 1;
		}
		if (lo && im->sum != sum)
			cn_tintframe(pane, 1);
		/* A different picture in the same rectangle takes a **new**
		   id, and the one it replaces is deleted after it has gone
		   out (cn_imgowelate). Keeping the id was tried first and
		   is what the protocol calls a re-transmission, which it
		   requires the terminal to serve by deleting the existing
		   image and all its placements before the new data is even
		   complete -- a blank frame every frame, at a video's rate.
		   Placing first and deleting behind leaves no such gap. */
		/* Or the part of it that changed, where the terminal can
		   edit a picture in place (Gitea #404). */
		if (!al && im->z == z && cn_imgfdnext(s, im, rgb, iw, ih, sum))
			return 1;
		if (!al && im->z == z && cn_imgtry(im, rgb, iw, ih, sum))
			return 1;
		reuse = im->id;
		im->id = 0;
		cn_imgdrop(i);
		break;
	}
	/* A picture placed over another has superseded it, and that has to be
	 * said here rather than left to the cell hash (Gitea #172).
	 *
	 * The hash answers "have the cells I was placed over been drawn
	 * through", which catches every case where the covering thing is
	 * *cells* -- and cannot catch a covering *bitmap*, since a bitmap
	 * writes no cells at all. Worse, it cannot even catch cells rewritten
	 * to the value they already had: the wallpaper picker clears its
	 * preview box to spaces every frame and centres a picture in it, so a
	 * region hashed over blank cells finds them blank again next frame and
	 * looks untouched for ever. Two live placements were the result -- one
	 * wide preview and one tall, both on screen.
	 *
	 * Not between two windows' pictures below the cells, either, which
	 * own no cells and are told apart by their layers: a window in pixels
	 * over part of another dropped the one underneath whole, every frame
	 * (Gitea #382), where the terminal would have drawn each below its own
	 * window's cells and the one in front over the one behind.
	 *
	 * Only between two that own their cells. A picture drawn under the
	 * text is *below* these by construction (z=-1), so a window's picture
	 * placed over part of the wallpaper must leave the wallpaper alone, or
	 * the first window to show a picture would undo Gitea #165.
	 *
	 * The placed rectangle, not the requested one: the request can be
	 * clipped to the screen, and what overlaps is what is on it.
	 */
	if (!(flags & DP_IMG_UNDER) && !al) {
		size_t j = 0;

		while (j < cn_nimg) {
			cn_img *o = &cn_imgs[j];

			if (!o->over && !(lo && o->lo) &&
			    o->row < row + h && row < o->row + o->h &&
			    o->col < col + w && col < o->col + o->w) {
				lg(HIBR_LDBG, "image: dropped, a picture was "
					      "placed over it");
				cn_imgdrop(j);
				continue;
			}
			j++;
		}
	}
	if (cn_nimg == cn_imgcap) {
		size_t nc = cn_imgcap ? cn_imgcap * 2 : 4;
		cn_img *na = xm(nc * sizeof *na);

		memset(na, 0, nc * sizeof *na);
		if (cn_nimg)
			memcpy(na, cn_imgs, cn_nimg * sizeof *na);
		free(cn_imgs);
		cn_imgs = na;
		cn_imgcap = nc;
	}
	im = &cn_imgs[cn_nimg++];
	memset(im, 0, sizeof *im);
	im->row = row;
	im->col = col;
	im->h = h;
	im->w = w;
	im->wrow = wrow;
	im->wcol = wcol;
	im->wh = wh;
	im->ww = ww;
	im->sum = sum;
	im->over = (flags & DP_IMG_UNDER) ? 1 : 0;
	im->lo = lo;
	im->al = al;
	im->z = z;
	im->live = im->over;
	if (pane && !im->over) {
		im->pane = xs(pane);
		im->plive = 1;
	}
	if (im->over)
		cn_imgcells(im, rgb, iw, sx, sy, sw, sh);
	im->id = k == CN_GFX_KITTY ? kt_id() : 0;
	if (reuse)
		cn_imgowelate(reuse);
	s_init(&im->data);
	/* The rectangle in pixels is what a sixel will paint 1:1, so the bitmap
	   is scaled to exactly that: a cell short either way and the picture
	   spills into its neighbours or leaves a gap. The kitty protocol is
	   given the rectangle in cells and scales for itself, which is what
	   makes a film affordable there: its cost is bytes, not encoding -- a
	   frame of 100 by 34 cells is half a megabyte of base64 at full
	   resolution -- so a film's frame (DP_IMG_FILM) can be sent at half
	   the pixels in each direction for the terminal to scale back up,
	   though only when asked (`console filmdetail half`): halving every
	   picture that was not a still is what made a video read as blocks
	   (Gitea #228).

	   A picture under the text is halved for the same reason and a
	   stronger one: it is the wallpaper, every byte of it goes to every
	   client that attaches, and at 232x71 with an 8x16 cell full
	   resolution is 1856x1136x3 raw -- 8.04 MB of base64, which is free on
	   a local terminal and thirteen seconds of an ssh session at 5 Mbit/s
	   (Gitea #129). Halved it is 2.01 MB, and what the terminal scales
	   back up sits behind text as a background rather than being looked
	   at. `console imgdetail full` turns that off for anyone who would
	   rather have the pixels. Only ever for kitty: a sixel paints 1:1, so
	   its rectangle has to be exactly the cells it covers. */
	tw = w * cw;
	th = h * chh;
	if (im->id && !al && tw > 2 && th > 2 &&
	    (cn_imghalf == CN_DETAIL_HALF ||
	     (cn_imghalf == CN_DETAIL_AUTO && im->over) ||
	     (cn_filmhalf && (flags & DP_IMG_FILM)))) {
		tw /= 2;
		th /= 2;
	}
	/* And never larger than the source. The kitty protocol is given the
	   rectangle in cells and scales a picture into it, so magnifying one
	   here first adds no detail whatever and costs the magnification in
	   bytes -- every one of them down a pty, through `hold`, and out to
	   each attached client. A 640x360 video in a 150x30 window is 1.7 MB
	   a frame scaled up to the rectangle and 691 kB sent as it is, for
	   the same picture on screen; a player paying that per frame is a
	   player the wire cannot keep up with, measured at 1.5 frames a
	   second against 14 in half blocks (Gitea #199).

	   Sixel is left alone on purpose: it paints 1:1 and has no rectangle
	   to scale into, so a cell short either way spills or leaves a gap --
	   which is what the paragraph above is about. `im->id` is the one
	   flag that tells the two apart. */
	if (im->id) {
		if (tw > sw)
			tw = sw;
		if (th > sh)
			th = sh;
	}
	if (sx || sy || sw != iw || sh != ih || tw != sw || th != sh) {
		px = xm((size_t)tw * th * bpp);
		if (tw == sw && th == sh) {
			/* A crop that lands on a cell boundary -- which is
			   every picture img hands over, having already scaled
			   it to exactly w*cw by h*chh -- is a sub-rectangle at
			   the resolution it is wanted at, so it is a copy per
			   row and not a box filter over every output pixel.
			   The first version of this went through the filter
			   regardless and paid 81 ms for a screenful at 232x71
			   to resample a picture into itself. */
			int y;

			for (y = 0; y < th; y++)
				memcpy(px + (size_t)y * tw * bpp,
				       rgb + ((size_t)(sy + y) * iw + sx) * bpp,
				       (size_t)tw * bpp);
		} else if (al) {
			cn_imgscalea(rgb, iw, sx, sy, sw, sh, px, tw, th);
		} else {
			cn_imgscalesrc(rgb, iw, ih, sx, sy, sw, sh,
				       px, tw, th);
		}
	}
	/* Compressed only for a picture *under the text*, which is the
	   wallpaper and nothing else. Gitea #129.
	   
	   The first version of this also compressed a still -- one a palette
	   was chosen from, which is what that flag means -- reasoning that a
	   still is placed rarely. That is false for two of the three callers
	   that set it: the browser hands over its page on every frame it
	   draws (mods/web/draw.c) and the image viewer re-places on every
	   zoom and pan, so "a still" there means "a different picture most
	   frames" exactly as a film does. The release gate found it as one
	   web check failing under the sanitizers, where everything is four
	   times slower, and the arithmetic says why: a page at 800x544 is
	   1.3 MB and deflating it is about 100 ms, against a 0.7 ms frame
	   budget.
	   
	   The wallpaper is the one picture that is both placed rarely -- the
	   keep of 0.99.96 makes a repeat placement free -- and re-sent to
	   every client that attaches, which is what the ticket is about. A
	   still photograph in the Image Viewer therefore goes out
	   uncompressed, and that is a real thing given up: it would help a
	   remote session, and it cannot be had until something distinguishes
	   "a picture that will not change" from "a picture with a palette". */
	comp = im->over ? cn_imgcomp : CN_COMP_NONE;
	/* A window's picture by descriptor where it can go that way: the
	   frame now, the placement with the cells. */
	if (im->id && !im->over && !al && cn_fdon(s) &&
	    cn_frsend(s, im->id, 1, px ? px : rgb, tw, th)) {
		im->fd = 1;
		im->seq = 1;
		kt_place(w, h, im->id, im->z, &im->data);
		im->piw = iw;
		im->pih = ih;
		im->psx = sx;
		im->psy = sy;
		im->psw = sw;
		im->psh = sh;
		im->ptw = tw;
		im->pth = th;
		im->pgen = (unsigned)cn_wgen;
	} else if (im->id)
		kt_encode(px ? px : rgb, tw, th, w, h, im->id, im->z, comp, al,
			  &im->data);
	else
		six_encode(px ? px : rgb, tw, th,
			   (flags & DP_IMG_CHOSEN) ? 1 : 0, &im->data);
	/* Kept for the next frame's edit, where one can be made. */
	if (im->id && !im->over && !al && !im->fd && cn_canedit()) {
		im->prev = px ? px : cn_imgbuild(rgb, iw, ih, sx, sy, sw, sh,
						 tw, th);
		px = 0;
		im->piw = iw;
		im->pih = ih;
		im->psx = sx;
		im->psy = sy;
		im->psw = sw;
		im->psh = sh;
		im->ptw = tw;
		im->pth = th;
		im->pgen = (unsigned)cn_wgen;
		im->editb = 0;
		im->edited = 0;
	}
	free(px);
	im->under = cn_imgunder(im);
	im->sent = 0;
	lg(HIBR_LDBG, "image: %s, %dx%d cells at %d,%d from %dx%d of %dx%d "
	   "pixels, %zu bytes%s%s%s", cn_gfxname(k), w, h, row, col, sw, sh,
	   iw, ih, im->data.n,
	   (flags & DP_IMG_CHOSEN) ? ", chosen palette" : "",
	   im->over ? ", under text" : al ? ", over the cells, with alpha" : "",
	   (wh != h || ww != w) ? ", cropped to the screen" : "");
	return 1;
}

/* A picture with its own transparency over a pane's cells: dpover's one
   entry. 0 where the terminal cannot blend one (cn_image says why). */
int cn_over(sh *s, const char *pane, int row, int col, int h, int w,
	    const unsigned char *rgba, int iw, int ih)
{
	return cn_image(s, pane, row, col, h, w, rgba, iw, ih, CN_IMG_ALPHA);
}

/* What a cell measures for a picture over the cells: the terminal's own
   while it is known to speak kitty's protocol, 0 by 0 otherwise -- the
   same gate cn_image keeps. An app's own console answers the desktop's. */
void cn_overpx(sh *s, int *w, int *h)
{
	*w = 0;
	*h = 0;
	if (cn_hl) {
		cw_overpx(w, h);
		return;
	}
	if (!cn_isopen() || cn_gfx(s) != CN_GFX_KITTY || !cn_gfxsure(s))
		return;
	cn_cellpx(w, h);
	if (*w < 2 || *h < 2) {
		*w = 0;
		*h = 0;
	}
}

/* An under-text picture already placed at exactly this rectangle is still
   wanted, without being handed its pixels again: 1 when there was one. What
   keeps such a picture is its caller placing it, and a placement hashes every
   pixel to learn whether it is the one already there -- 6.3 MB and 19.6 ms for
   a screenful -- which a caller that knows the answer should not pay. A frame
   that paints nothing can therefore keep a wallpaper on screen, and a frame
   that paints can place the same one for nothing. */
int cn_imgkeep(sh *s, int row, int col, int h, int w)
{
	size_t i;

	(void)s;
	cn_wrote++;
	for (i = 0; i < cn_nimg; i++) {
		if (!cn_imgs[i].over || cn_imgs[i].wrow != row ||
		    cn_imgs[i].wcol != col || cn_imgs[i].wh != h ||
		    cn_imgs[i].ww != w)
			continue;
		cn_imgs[i].live = 1;
		cn_imgs[i].orph = 0;
		return 1;
	}
	return 0;
}

/* Before the diff: a region whose cells are no longer the ones it was placed
   over has been drawn through, so it goes and they are painted again.

   `again` says this flush had nothing drawn since the last one -- the same
   frame flushed twice -- and then it retires nothing. What keeps a picture
   under the text is the caller placing it again, so a second flush with no
   drawing in between would read "nobody wants it" from a frame that never
   happened: `wm/shot.hibr`'s own `dt_draw; console flush` took every
   screenshot with the wallpaper deleted from the terminal (Gitea #118). A
   region that owns its cells cannot have been drawn through either, since
   nothing wrote, so there is nothing for this pass to find. */
void cn_imgcheck(int again)
{
	size_t i = 0;

	if (again)
		return;
	while (i < cn_nimg) {
		/* One drawn under text claims no cells, so the hash below says
		   nothing about it. What keeps it is the caller placing it
		   again: a frame that did not is a caller that has stopped
		   wanting it (the wallpaper turned off, a window closed), and
		   then it goes -- with a delete, for a protocol that keeps
		   pictures. A sixel is paint, so any cell written over it has
		   destroyed that much of it and the bytes go again; a kitty
		   picture is below the text (z=-1) and the terminal composites
		   it, so nothing has to be re-sent at all. That difference is
		   the whole cost of a wallpaper: one escape when it changes,
		   against the bitmap again whenever anything above it moves. */
		if (cn_imgs[i].over) {
			/* Not placed this frame: kept on the terminal for now, and
			   deleted behind the first new picture under the text, in
			   the frame that sends it whole (cn_imgsend) -- or after
			   CN_ORPHMS when none comes, the wallpaper turned off. A
			   layout change redraws the wallpaper a frame or more after
			   the frame that stopped placing the old one, and deleting
			   that at once left every display without a wallpaper for
			   the frames between (Gitea #559, Blit's recorder). */
			if (!cn_imgs[i].live && cn_imgs[i].sent && cn_imgs[i].id &&
			    (!cn_imgs[i].orph || cn_wms() - cn_imgs[i].orph < CN_ORPHMS)) {
				if (!cn_imgs[i].orph)
					cn_imgs[i].orph = cn_wms();
				i++;
				continue;
			}
			if (!cn_imgs[i].live) {
				cn_imgowe(cn_imgs[i].id);
				free(cn_imgs[i].cell);
				free(cn_imgs[i].pane);
				s_free(&cn_imgs[i].data);
				cn_imgs[i] = cn_imgs[cn_nimg - 1];
				cn_nimg--;
				continue;
			}
			if (!cn_imgs[i].id && cn_imgs[i].sent &&
			    cn_imgunder(&cn_imgs[i]) != cn_imgs[i].above)
				cn_imgs[i].sent = 0;
			cn_imgs[i].live = 0;
			i++;
			continue;
		}
		if (!cn_imgs[i].lo &&
		    cn_imgunder(&cn_imgs[i]) != cn_imgs[i].under) {
			lg(HIBR_LDBG, "image: dropped, its cells were drawn through");
			cn_imgdrop(i);
			continue;
		}
		/* One placed through a pane belongs to that pane's drawing: on
		   a frame the pane was drawn, a picture of its that was not
		   placed again has gone, and a pane that has gone takes its
		   pictures with it (Gitea #346). The cell hash cannot say so
		   when the window's own blank face lands back where the
		   picture was -- a cover moved by a reflow, or by a move of
		   less than the window's width -- since the cells look exactly
		   as they did, and kitty keeps a picture until it is told. */
		if (cn_imgs[i].pane) {
			cn_pane *p = cn_pfind(cn_imgs[i].pane);

			if (!p || (p->drawn && !cn_imgs[i].plive)) {
				lg(HIBR_LDBG, "image: dropped, its pane %s drew "
					      "without it", cn_imgs[i].pane);
				cn_imgdrop(i);
				continue;
			}
			cn_imgs[i].plive = 0;
		}
		i++;
	}
	for (i = 0; i < cn_panes.n; i++)
		((cn_pane *)cn_panes.p[i])->drawn = 0;
}

/* The deletes owed for pictures that have gone: a kitty placement stays until
   it is told to go, so this is what makes a window that closed, moved or was
   covered stop showing its picture. Sent before the diff, which then paints
   the text that was underneath. Nothing is owed on a terminal drawing sixel,
   where writing over the cells is what removes the paint. */
size_t cn_imgdels(str *b)
{
	size_t n = cn_kdel.n;

	if (!n)
		return 0;
	s_add(b, cn_kdel.p, n);
	cn_kdel.n = 0;
	return n;
}

/* The bytes of every region that has not had them yet, each at its own
   corner: with over set, the ones text is about to be drawn over, which go
   out before the diff; otherwise the ones that own their cells, which go out
   after it. Returns how many bytes that was. A picture moves the cursor
   itself, which is why the caller forgets where it was. */
size_t cn_imgsend(str *b, int over)
{
	size_t i, n = 0;

	for (i = 0; i < cn_nimg; i++) {
		/* An edit goes out with the pictures that own their cells: it
		   moves nothing and needs no cursor. */
		if (!over && cn_imgs[i].sent && cn_imgs[i].edit.n) {
			s_add(b, cn_imgs[i].edit.p, cn_imgs[i].edit.n);
			n += cn_imgs[i].edit.n;
			cn_imgs[i].edit.n = 0;
		}
		/* One already on the terminal whose pane moved goes as its
		   placement alone, at the new place: the same image and
		   placement, which the terminal moves in place (Gitea #559). */
		if (cn_imgs[i].sent && cn_imgs[i].moved &&
		    !cn_imgs[i].over == !over) {
			size_t was = b->n;

			s_cat(b, "\033[");
			s_num(b, cn_imgs[i].row + 1);
			s_ch(b, ';');
			s_num(b, cn_imgs[i].col + 1);
			s_ch(b, 'H');
			kt_placep(cn_imgs[i].w, cn_imgs[i].h, cn_imgs[i].id,
				  CN_KPLACE, cn_imgs[i].z, b);
			cn_imgs[i].moved = 0;
			n += b->n - was;
		}
		if (cn_imgs[i].sent || !cn_imgs[i].data.n)
			continue;
		if (!cn_imgs[i].over != !over)
			continue;
		s_cat(b, "\033[");
		s_num(b, cn_imgs[i].row + 1);
		s_ch(b, ';');
		s_num(b, cn_imgs[i].col + 1);
		s_ch(b, 'H');
		s_add(b, cn_imgs[i].data.p, cn_imgs[i].data.n);
		cn_imgs[i].sent = 1;
		if (cn_imgs[i].over)
			cn_imgs[i].above = cn_imgunder(&cn_imgs[i]);
		n += cn_imgs[i].data.n;
	}
	/* A new picture under the text has gone out whole: the ones no longer
	   placed go now, behind it, with the deletes owed after everything
	   this frame sent (cn_imgdlate) -- so there is no frame between with
	   neither on the terminal. */
	if (over && n)
		for (i = 0; i < cn_nimg;) {
			if (cn_imgs[i].over && cn_imgs[i].orph) {
				cn_imgowelate(cn_imgs[i].id);
				free(cn_imgs[i].cell);
				free(cn_imgs[i].pane);
				s_free(&cn_imgs[i].data);
				cn_imgs[i] = cn_imgs[cn_nimg - 1];
				cn_nimg--;
				continue;
			}
			i++;
		}
	return n;
}

/* A pane that moved with its size kept takes its pictures with it: each
   it placed that fits where it now is moves by dr rows and dc columns and
   is placed again there under its own image and placement, so nothing is
   deleted and nothing is sent again (Gitea #559). Re-sent, a window's
   picture was a new image of up to a megabyte on every step of a drag, to
   every display, and a terminal that had deleted the old one before the
   new one had arrived showed the desktop through the window. A picture cut
   to the screen or around the bar, a stream's and one by descriptor are
   left to go as before, unless placed again. */
void cn_imgmove(const char *pane, int dr, int dc)
{
	size_t i;
	cn_img *im;

	if (!dr && !dc)
		return;
	for (i = 0; i < cn_nimg; i++) {
		im = &cn_imgs[i];
		if (!im->pane || strcmp(im->pane, pane) || !im->id || im->over ||
		    im->dma || im->sub || im->fd)
			continue;
		if (im->row != im->wrow || im->col != im->wcol ||
		    im->h != im->wh || im->w != im->ww)
			continue;
		if (im->row + dr < 0 || im->col + dc < 0 ||
		    im->row + dr + im->h > cn_back.rows ||
		    im->col + dc + im->w > cn_back.cols ||
		    cn_ptopinx(im->row + dr, im->col + dc, im->h, im->w, cn_pfind(pane)))
			continue;
		im->row += dr;
		im->col += dc;
		im->wrow += dr;
		im->wcol += dc;
		im->plive = 1;
		if (im->sent)
			im->moved = 1;
		lg(HIBR_LDBG, "console: picture %u moved with pane %s to %d,%d",
		   im->id, pane, im->row, im->col);
	}
}

/* Whether any region is being kept, for `console gfx`. */
size_t cn_imgn(void)
{
	return cn_nimg;
}
