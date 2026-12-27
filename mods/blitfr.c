/* blitfr -- picture frames handed to Blit by descriptor (Blit ADR 0202).
 *
 * See blitfr.h for the wire. Every call here answers "no" rather than
 * failing loudly: a frame socket that is not there, refuses us or goes
 * away is a reason to put pictures back on the terminal, not an error a
 * person can do anything about.
 */
#include "blitfr.h"
#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <fcntl.h>
#include <poll.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* Put a 32-bit number into four bytes, little-endian. */
void bf_put32(unsigned char *p, unsigned long v)
{
	p[0] = (unsigned char)(v & 0xff);
	p[1] = (unsigned char)((v >> 8) & 0xff);
	p[2] = (unsigned char)((v >> 16) & 0xff);
	p[3] = (unsigned char)((v >> 24) & 0xff);
}

/* Where a picture's line names its picture: the third word, the one rule
   of the channel's version 5 grammar, or null when it has none. Plain text,
   so on every platform: the console asks it of every answer, and kept in
   the Linux part a Mac's console.so would not load (Gitea #503). */
const char *bf_idat(const char *l)
{
	const char *p = l;
	int w;

	for (w = 0; w < 2; w++) {
		p = strchr(p, ' ');
		if (!p)
			return 0;
		while (*p == ' ')
			p++;
	}
	return *p >= '0' && *p <= '9' ? p : 0;
}

/* Blit's version, as BLIT_VERSION says in every session Blit starts (Blit
   0.2.39), as one number: 3098 for 0.3.98. A process Blit did not start
   is taken to talk to a current one. Plain text, so on every platform:
   the console and hold's client ask it in code every platform has. */
long bf_blitver(void)
{
	static long v = -1;
	const char *e;
	long a = 0, b = 0, c = 0;

	if (v >= 0)
		return v;
	e = getenv("BLIT_VERSION");
	if (!e || sscanf(e, "%ld.%ld.%ld", &a, &b, &c) != 3)
		v = LONG_MAX;
	else
		v = a * 1000000 + b * 1000 + c;
	return v;
}

/* A rectangle as shown, through a view, in its buffer's pixels: each edge
   mapped on its own, so two rectangles that meet as shown meet in the
   buffer too; kept inside the view's own rectangle -- a sub's shown size
   and its view's can disagree for a frame while it is resized -- and
   never less than a pixel. */
void bf_viewrect(const int *v, int x, int y, int w, int h, int *o)
{
	long e[4];
	int k;

	e[0] = v[0] + (long)x * v[2] / v[4];
	e[1] = v[1] + (long)y * v[3] / v[5];
	e[2] = v[0] + (long)(x + w) * v[2] / v[4];
	e[3] = v[1] + (long)(y + h) * v[3] / v[5];
	for (k = 0; k < 4; k++) {
		long lo = v[k & 1], hi = (long)v[k & 1] + v[2 + (k & 1)];

		e[k] = e[k] < lo ? lo : e[k] > hi ? hi : e[k];
	}
	for (k = 0; k < 2; k++) {
		if (e[k] > (long)v[k] + v[2 + k] - 1)
			e[k] = (long)v[k] + v[2 + k] - 1;
		o[k] = (int)e[k];
		o[2 + k] = e[2 + k] - e[k] < 1 ? 1 : (int)(e[2 + k] - e[k]);
	}
}

#ifdef __linux__
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/un.h>
#include <sys/stat.h>
#include <dirent.h>
#include <time.h>

#ifndef BF_FMTMAX
#define BF_FMTMAX 512
#endif
int bf_dmabuf, bf_fence;
char bf_formats[BF_FMTMAX];
void (*bf_answer)(const char *line);

#ifndef MFD_CLOEXEC
#define MFD_CLOEXEC 0x0001U
#endif
#ifndef MFD_ALLOW_SEALING
#define MFD_ALLOW_SEALING 0x0002U
#endif
#ifndef F_ADD_SEALS
#define F_ADD_SEALS 1033
#endif
#ifndef F_SEAL_SHRINK
#define F_SEAL_SHRINK 0x0002
#endif
#ifndef F_SEAL_GROW
#define F_SEAL_GROW 0x0004
#endif
#ifndef F_SEAL_WRITE
#define F_SEAL_WRITE 0x0008
#endif
#ifndef SOCK_CLOEXEC
#define SOCK_CLOEXEC 02000000
#endif
#ifndef MSG_NOSIGNAL
#define MSG_NOSIGNAL 0x4000
#endif


/* Connect to a frame socket and say hello with a token at wire version
   ver. -1 when refused; *inval set when the refusal was EINVAL, which is
   what a Blit older than 0.3.22 says to a version it does not know. */
int bf_hello(const char *sock, const char *tok, int ver, int *inval)
{
	struct sockaddr_un a;
	struct pollfd q;
	size_t sl, tl;
	unsigned char *m;
	char r[1024];
	ssize_t k;
	int fd;

	*inval = 0;
	sl = strlen(sock);
	tl = strlen(tok);
	if (tl > 64 || sl >= sizeof a.sun_path)
		return -1;
	fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0);
	if (fd < 0)
		return -1;
	memset(&a, 0, sizeof a);
	a.sun_family = AF_UNIX;
	memcpy(a.sun_path, sock, sl);
	if (sock[0] == '@')
		a.sun_path[0] = 0;
	if (connect(fd, (struct sockaddr *)&a,
		    (socklen_t)(offsetof(struct sockaddr_un, sun_path) + sl)) < 0) {
		lg(HIBR_LDBG, "frames: %s: %s", sock, strerror(errno));
		close(fd);
		return -1;
	}
	m = xm(16 + tl);
	memcpy(m, "BLITFRM1", 8);
	bf_put32(m + 8, (unsigned long)ver);
	bf_put32(m + 12, (unsigned long)tl);
	memcpy(m + 16, tok, tl);
	k = send(fd, m, 16 + tl, MSG_NOSIGNAL);
	free(m);
	if (k != (ssize_t)(16 + tl)) {
		close(fd);
		return -1;
	}
	q.fd = fd;
	q.events = POLLIN;
	k = poll(&q, 1, 2000) == 1 ? recv(fd, r, sizeof r - 1, 0) : -1;
	if (k >= 3 && ver >= 3 && !memcmp(r, "OK ", 3)) {
		char *p;

		r[k] = 0;
		bf_dmabuf = strstr(r, "dmabuf=1") != 0;
		bf_fence = strstr(r, "fence=1") != 0;
		bf_formats[0] = 0;
		p = strstr(r, "formats=");
		if (p) {
			size_t n = strcspn(p + 8, " \n");

			if (n >= BF_FMTMAX)
				n = BF_FMTMAX - 1;
			memcpy(bf_formats, p + 8, n);
			bf_formats[n] = 0;
		}
		lg(HIBR_LDBG, "frames: %s open at version %d, dmabuf %d", sock, ver, bf_dmabuf);
		return fd;
	}
	if (k < 3 || memcmp(r, "OK\n", 3)) {
		if (k > 0) {
			r[k] = 0;
			*inval = strstr(r, "EINVAL") != 0;
		}
		lg(HIBR_LDBG, "frames: %s refused a version %d hello", sock, ver);
		close(fd);
		return -1;
	}
	lg(HIBR_LDBG, "frames: %s open at version %d", sock, ver);
	return fd;
}

/* Connect to a frame socket and say hello with a token: at version 6,
   version 5 and the glyph sets' lines (Blit 0.3.141, ADR 0245), and again
   at 5 when the far side refuses 6 with EINVAL, as a Blit older than that
   does. 5 is the channel's one grammar since Blit 0.3.74 (a picture's line
   is WORD VERB ID ..., its id the third word), which this hibr and that
   Blit only ever speak together -- each package Breaks the other's older
   one -- so nothing older than 5 is tried. A new connection starts its
   glyph sets afresh (bf_glreset): what was asked on the last one is gone
   with it. */
int bf_dial(const char *sock, const char *tok)
{
	int inval, fd;

	if (!sock || !*sock || !tok || !*tok)
		return -1;
	bf_dmabuf = bf_fence = 0;
	bf_formats[0] = 0;
	bf_ver = 6;
	fd = bf_hello(sock, tok, 6, &inval);
	if (fd < 0 && inval) {
		lg(HIBR_LDBG, "frames: %s does not speak version 6; version 5, "
			      "without glyph sets", sock);
		bf_ver = 5;
		fd = bf_hello(sock, tok, 5, &inval);
	}
	bf_glreset(fd);
	return fd;
}


/* Connect to the frame socket this environment names. */
int bf_open(void)
{
	return bf_dial(getenv("BLIT_FRAME_SOCKET"), getenv("BLIT_FRAME_TOKEN"));
}

/* A sealed memfd of n bytes. Unmapped before it is sealed against writing,
   which the kernel refuses while a writable mapping is live -- written with
   write(), so there is none. */
int bf_memfd(const unsigned char *p, size_t n)
{
	int fd = (int)syscall(SYS_memfd_create, "hibr-frame",
			      MFD_CLOEXEC | MFD_ALLOW_SEALING);
	size_t o = 0;
	ssize_t k;

	if (fd < 0)
		return -1;
	while (o < n) {
		k = write(fd, p + o, n - o);
		if (k < 0 && errno == EINTR)
			continue;
		if (k <= 0) {
			close(fd);
			return -1;
		}
		o += (size_t)k;
	}
	if (fcntl(fd, F_ADD_SEALS, F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_WRITE) < 0) {
		close(fd);
		return -1;
	}
	return fd;
}

/* A whole frame's header. */
void bf_hdr(unsigned char *h, unsigned id, unsigned long long seq, int w,
	    int ht)
{
	memset(h, 0, BF_HDR);
	memcpy(h, "FRM1", 4);
	bf_put32(h + 4, id);
	bf_put32(h + 8, (unsigned long)(seq & 0xffffffffULL));
	bf_put32(h + 12, (unsigned long)(seq >> 32));
	bf_put32(h + 16, (unsigned long)w);
	bf_put32(h + 20, (unsigned long)ht);
	bf_put32(h + 24, 24);
	bf_put32(h + 28, (unsigned long)w * 3);
}

/* One frame by dmabuf, a header and its descriptors, in one message. A full
   socket drops it, newest wins, as bf_send does. */
int bf_send3(int fd, const unsigned char *h, const int *fds, int n)
{
	struct msghdr m;
	struct iovec v;
	struct cmsghdr *c;
	union {
		char b[CMSG_SPACE(sizeof(int) * BF_MAXFD)];
		struct cmsghdr align;
	} u;
	ssize_t k;

	if (fd < 0 || n < 1 || n > BF_MAXFD)
		return 0;
	memset(&m, 0, sizeof m);
	memset(&u, 0, sizeof u);
	v.iov_base = (void *)h;
	v.iov_len = BF_HDR3;
	m.msg_iov = &v;
	m.msg_iovlen = 1;
	m.msg_control = u.b;
	m.msg_controllen = CMSG_SPACE(sizeof(int) * (size_t)n);
	c = CMSG_FIRSTHDR(&m);
	c->cmsg_level = SOL_SOCKET;
	c->cmsg_type = SCM_RIGHTS;
	c->cmsg_len = CMSG_LEN(sizeof(int) * (size_t)n);
	memcpy(CMSG_DATA(c), fds, sizeof(int) * (size_t)n);
	do
		k = sendmsg(fd, &m, MSG_NOSIGNAL | MSG_DONTWAIT);
	while (k < 0 && errno == EINTR);
	if (k < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
		lg(HIBR_LDBG, "frames: the socket is full, a dmabuf frame dropped");
		return 1;
	}
	return k == BF_HDR3;
}

/* One header and one descriptor, in one message. */
int bf_send(int fd, const unsigned char *h, int mfd)
{
	struct msghdr m;
	struct iovec v;
	struct cmsghdr *c;
	union {
		char b[CMSG_SPACE(sizeof(int))];
		struct cmsghdr align;
	} u;
	ssize_t k;

	if (fd < 0 || mfd < 0)
		return 0;
	memset(&m, 0, sizeof m);
	memset(&u, 0, sizeof u);
	v.iov_base = (void *)h;
	v.iov_len = BF_HDR;
	m.msg_iov = &v;
	m.msg_iovlen = 1;
	m.msg_control = u.b;
	m.msg_controllen = sizeof u.b;
	c = CMSG_FIRSTHDR(&m);
	c->cmsg_level = SOL_SOCKET;
	c->cmsg_type = SCM_RIGHTS;
	c->cmsg_len = CMSG_LEN(sizeof(int));
	memcpy(CMSG_DATA(c), &mfd, sizeof mfd);
	do
		k = sendmsg(fd, &m, MSG_NOSIGNAL | MSG_DONTWAIT);
	while (k < 0 && errno == EINTR);
	if (k < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
		struct pollfd q;

		q.fd = fd;
		q.events = POLLOUT;
		if (poll(&q, 1, 100) == 1)
			do
				k = sendmsg(fd, &m, MSG_NOSIGNAL | MSG_DONTWAIT);
			while (k < 0 && errno == EINTR);
		if (k < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
			lg(HIBR_LDBG, "frames: the socket stayed full, a frame dropped");
			return 1;
		}
	}
	return k == BF_HDR;
}

/* One line the far side said: HUD1 into *hud, anything else into the
   log. -1 for EACCES. */
int bf_line(const char *l, int *hud)
{
	if (!strncmp(l, "HUD1 ", 5)) {
		if (hud)
			*hud = !strcmp(l + 5, "on");
		lg(HIBR_LDBG, "frames: the performance panel %s status",
		   strcmp(l + 5, "on") ? "no longer wants" : "wants");
		return 0;
	}
	/* What came of an input route (Blit 0.3.64, Gitea #486): an answer
	   about one picture's route, never about the connection, so an EACCES
	   here -- an EIS socket somebody else owns -- closes nothing. */
	if (!strncmp(l, "INPUT ok ", 9) || !strncmp(l, "INPUT error ", 12)) {
		if (bf_answer)
			bf_answer(l);
		else
			lg(HIBR_LDBG, "frames: %s", l);
		return 0;
	}
	/* The keyboards Blit has and which is current (Blit 0.3.94, Gitea
	   #529), on a connection that asked with `KEYBOARD list`; and the
	   display's refresh rate (Blit 0.3.98, Gitea #534), on one that asked
	   with `DISPLAY rate`. */
	if (!strncmp(l, "KEYBOARD ", 9) || !strncmp(l, "DISPLAY ", 8)) {
		if (bf_answer)
			bf_answer(l);
		else
			lg(HIBR_LDBG, "frames: %s", l);
		return 0;
	}
	if (bf_answer && (!strncmp(l, "FRAME release ", 14) ||
			  !strncmp(l, "FRAME error ", 12))) {
		bf_answer(l);
		return strstr(l, "EACCES") ? -1 : 0;
	}
	lg(HIBR_LDBG, "frames: %s", l);
	/* The person this connection was opened for has signed out (Blit
	   0.3.19): it is closed, and pictures go back on the terminal. */
	return strstr(l, "EACCES") ? -1 : 0;
}

/* One line of the wire's text -- an INPUT request (Blit 0.3.64) -- as a
   message of its own. 1 when it went. */
int bf_say(int fd, const char *line)
{
	size_t n = strlen(line);
	ssize_t k;

	if (fd < 0 || !n)
		return 0;
	/* A line an older Blit does not know is read by it as a malformed
	   frame and counted as one refused: `KEYBOARD` before 0.3.94,
	   `DISPLAY` before 0.3.98; and `INPUT view` (Blit #159) is refused
	   before 0.3.125, its answer an error the compositor would log as a
	   route ended, and `INPUT warp` (hibr #750) before 0.3.156 the same.
	   Not sent, and taken as said. */
	if ((!strncmp(line, "KEYBOARD ", 9) && bf_blitver() < 3094) ||
	    (!strncmp(line, "DISPLAY ", 8) && bf_blitver() < 3098) ||
	    (!strncmp(line, "INPUT warp ", 11) && bf_blitver() < 3156) ||
	    (!strncmp(line, "INPUT view ", 11) && bf_blitver() < 3125)) {
		lg(HIBR_LDBG, "frames: Blit %ld does not know \"%s\"", bf_blitver(), line);
		return 1;
	}
	do
		k = send(fd, line, n, MSG_NOSIGNAL | MSG_DONTWAIT);
	while (k < 0 && errno == EINTR);
	return k == (ssize_t)n;
}

/* What the far side has said since: errors into the log, HUD1 into
   *hud when that is not null. Each message is read whole, at the size it
   is: a glyph set's answer is one message of up to 192 kB (Blit ADR 0245),
   where every other is a line or a few, and a message cut to a buffer of
   ours would lose its end on a SOCK_SEQPACKET socket for good. A GLYPHS
   message is the glyph sets' (bf_glmsg), taken by its first word before
   any line is split; anything else is lines. */
int bf_drain(int fd, int *hud)
{
	char *l, *e;
	ssize_t k, want;
	str m;
	int bad = 0, r = 0;

	if (fd < 0)
		return -1;
	s_init(&m);
	for (;;) {
		want = recv(fd, 0, 0, MSG_PEEK | MSG_TRUNC | MSG_DONTWAIT);
		if (want < 0 && errno == EINTR)
			continue;
		if (want < 0) {
			r = errno == EAGAIN || errno == EWOULDBLOCK ? 0 : -1;
			break;
		}
		m.n = 0;
		s_grow(&m, (size_t)want + 1);
		do
			k = recv(fd, m.p, (size_t)want + 1, MSG_DONTWAIT);
		while (k < 0 && errno == EINTR);
		if (k <= 0) {
			r = k == 0 || (errno != EAGAIN && errno != EWOULDBLOCK) ? -1 : 0;
			break;
		}
		m.n = (size_t)k;
		m.p[m.n] = 0;
		if (!strncmp(m.p, "GLYPHS ", 7)) {
			bf_glmsg(m.p, m.n);
			continue;
		}
		for (l = m.p; *l; l = e) {
			e = strchr(l, '\n');
			if (e)
				*e++ = 0;
			else
				e = l + strlen(l);
			if (*l && bf_line(l, hud) < 0)
				bad = 1;
		}
		if (bad) {
			r = -1;
			break;
		}
	}
	s_free(&m);
	return r;
}

/* The longest prefix of p, at most max bytes, that ends on a character. */
size_t bf_cut(const char *p, size_t n, size_t max)
{
	if (n <= max)
		return n;
	n = max;
	while (n && ((unsigned char)p[n] & 0xc0) == 0x80)
		n--;
	return n;
}

/* Send the panel its status (Blit ADR 0202 version 2): the lines of the
   n bytes at p, at most BF_STLINES of them and each cut to BF_STBYTES on a
   character, a control character made a space, an empty line skipped. 1
   when it went, or when the socket was full and it was dropped -- the next
   second's replaces it; 0 when there was nothing to send or it has gone. */
int bf_status(int fd, const char *p, size_t n)
{
	str m;
	size_t i, j, ll;
	unsigned long cnt = 0;
	ssize_t k;
	unsigned char c;

	if (fd < 0)
		return 0;
	s_init(&m);
	s_add(&m, "STA1\0\0\0\0", 8);
	for (i = 0; i < n && cnt < BF_STLINES; i = j + 1) {
		for (j = i; j < n && p[j] != '\n'; j++)
			;
		ll = bf_cut(p + i, j - i, BF_STBYTES);
		if (!ll)
			continue;
		for (k = 0; (size_t)k < ll; k++) {
			c = (unsigned char)p[i + k];
			s_ch(&m, c < 0x20 || c == 0x7f ? ' ' : (char)c);
		}
		s_ch(&m, '\n');
		cnt++;
	}
	if (!cnt) {
		s_free(&m);
		return 0;
	}
	bf_put32((unsigned char *)m.p + 4, cnt);
	do
		k = send(fd, m.p, m.n, MSG_NOSIGNAL | MSG_DONTWAIT);
	while (k < 0 && errno == EINTR);
	s_free(&m);
	if (k < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
		lg(HIBR_LDBG, "frames: the socket was full, a status dropped");
		return 1;
	}
	return k > 0;
}

/* ---- Glyph sets over the frame channel (Blit ADR 0245 phase 2c) ----

   A version 6 connection keeps the display's Blit holding the person's own
   glyph sets: the catalogue places each, at user scope, as the five files
   of $XDG_DATA_HOME/hibr/glyphs/<name>/, and this is the one thing that
   hands them to Blit -- hold's attaching client for its display, or the
   console where nothing is between it and Blit. A sync is: `rescan` when
   asked for (the system sources, which root's catalogue placed), then the
   view a page at a time (`sets`), then one import or removal at a time --
   what the folder has and the view lacks, or holds at another release, is
   imported as five sealed memfds; what a session imported (via frame) that
   the folder no longer has is removed -- and the view read once more, which
   is what the display reports (bf_glrep). Every step answers on the socket
   and is taken up by bf_glmsg from the caller's own drain, so nothing here
   waits. A 409 (one import at a time, server-wide) is tried again on the
   next `GLYPHS changed`, or after BF_GLRETRYMS where no change ever comes
   (another uid's import, or one that failed, sends none). Nothing is
   imported twice at one release on one connection, refused or not, so a
   release Blit reads differently cannot loop. */

#ifndef BF_GLPAGE
#define BF_GLPAGE 128
#endif
#ifndef BF_GLRETRYMS
#define BF_GLRETRYMS 5000
#endif
/* Blit's limits on each part (ADR 0245 section 10), in the order a frame
   import carries them. */
static const char *const bf_glpart[5] = {
	"glyphs.manifest", "glyphs.sig", "names", "font", "licence"
};
static const long bf_glmax[5] = {
	512L, 64L, 4L << 20, 16L << 20, 256L << 10
};

enum { BG_IDLE, BG_RESCAN, BG_SETS, BG_ACT, BG_HOLD, BG_DEAD };

int bf_ver;
void (*bf_glrep)(const char *rep);
static int bg_fd = -1, bg_step = BG_DEAD, bg_again, bg_acted, bg_hasgen;
static unsigned long bg_req, bg_want, bg_gen, bg_seen;
static long long bg_due;
/* The view as read (a set a line: id version scope via state release), the
   last whole one reported, the paging cursor, the actions left, the action
   awaiting its answer, what was tried on this connection, and what failed
   with why. */
static str bg_view, bg_rep, bg_after, bg_plan, bg_cur, bg_tried, bg_fail;

/* Monotonic milliseconds. */
long long bg_now(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return (long long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

/* Empty a string, its text with it. */
void bg_clear(str *s)
{
	s->n = 0;
	if (s->p)
		s->p[0] = 0;
}

/* A new connection, or none: everything asked on the last one is gone. */
void bf_glreset(int fd)
{
	bg_fd = fd;
	bg_step = fd >= 0 && bf_ver >= 6 ? BG_IDLE : BG_DEAD;
	bg_again = bg_acted = bg_hasgen = 0;
	bg_want = bg_gen = bg_seen = 0;
	bg_due = 0;
	bg_clear(&bg_view);
	bg_clear(&bg_rep);
	bg_clear(&bg_after);
	bg_clear(&bg_plan);
	bg_clear(&bg_cur);
	bg_clear(&bg_tried);
	bg_clear(&bg_fail);
}

/* What the display's Blit was last read to hold, a set a line, and what
   failed to reach it: "" before the first read. */
const char *bf_glreport(void)
{
	return bg_rep.p ? bg_rep.p : "";
}

/* Past one JSON value at p, or null on anything malformed. */
const char *bj_skip(const char *p)
{
	int d = 0;

	p = hibr_jws(p);
	if (*p != '{' && *p != '[' && *p != '"') {
		while (*p && !strchr(",}] \t\r\n", *p))
			p++;
		return p;
	}
	do {
		if (!*p)
			return 0;
		if (*p == '"') {
			for (p++; *p && *p != '"'; p++)
				if (*p == '\\' && p[1])
					p++;
			if (!*p)
				return 0;
		} else if (*p == '{' || *p == '[') {
			d++;
		} else if (*p == '}' || *p == ']') {
			d--;
		}
		p++;
	} while (d > 0);
	return p;
}

/* The value of key k in the JSON object at p, or null. */
const char *bj_get(const char *p, const char *k)
{
	str t;
	int hit;

	p = hibr_jws(p);
	if (*p != '{')
		return 0;
	s_init(&t);
	p = hibr_jws(p + 1);
	while (*p == '"') {
		p = hibr_jstr(p, &t);
		if (!p)
			break;
		p = hibr_jws(p);
		if (*p != ':')
			break;
		p = hibr_jws(p + 1);
		hit = t.p && !strcmp(t.p, k);
		if (hit) {
			s_free(&t);
			return p;
		}
		p = bj_skip(p);
		if (!p)
			break;
		p = hibr_jws(p);
		if (*p != ',')
			break;
		p = hibr_jws(p + 1);
	}
	s_free(&t);
	return 0;
}

/* The string under key k of the object at p into o as one word -- "-"
   where there is none, or it holds anything but a word's characters. */
void bj_word(const char *p, const char *k, str *o)
{
	const char *v = p ? bj_get(p, k) : 0;
	size_t i;

	o->n = 0;
	if (v && hibr_jstr(v, o) && o->n) {
		for (i = 0; i < o->n; i++)
			if ((unsigned char)o->p[i] <= ' ' || o->p[i] == 0x7f)
				break;
		if (i == o->n)
			return;
	}
	o->n = 0;
	s_cat(o, "-");
}

/* Word w (from 0) of a line, into o. */
void bg_word(const char *l, int w, str *o)
{
	const char *e;

	o->n = 0;
	for (; w > 0 && l; w--) {
		l = strchr(l, ' ');
		if (l)
			l++;
	}
	if (!l) {
		s_add(o, "", 0);
		return;
	}
	e = l + strcspn(l, " \n");
	s_add(o, l, (size_t)(e - l));
}

/* Whether a list of lines holds line l exactly. */
int bg_has(const str *s, const char *l)
{
	const char *p = s->p;
	size_t n = strlen(l);

	while (p && *p) {
		if (!strncmp(p, l, n) && (p[n] == '\n' || !p[n]))
			return 1;
		p = strchr(p, '\n');
		if (p)
			p++;
	}
	return 0;
}

/* A set's name as an installed set's id takes it (x-<name>, ADR 0245
   section 4): 1-30 of a-z 0-9 _ -, the characters the frame socket's
   words take. */
int bg_nameok(const char *n, size_t l)
{
	size_t i;

	if (!l || l > 30)
		return 0;
	for (i = 0; i < l; i++)
		if (!((n[i] >= 'a' && n[i] <= 'z') || (n[i] >= '0' && n[i] <= '9') ||
		      n[i] == '-' || n[i] == '_'))
			return 0;
	return 1;
}

/* Send one GLYPHS request, with descriptors when it is an import. A
   socket full of frames is given a moment; a request is never dropped
   unsaid as a frame may be, so one that cannot go puts the sync on hold to
   be tried again whole. */
int bg_send(const char *line, const int *fds, int n)
{
	struct msghdr m;
	struct iovec v;
	struct cmsghdr *c;
	struct pollfd q;
	union {
		char b[CMSG_SPACE(sizeof(int) * 5)];
		struct cmsghdr align;
	} u;
	ssize_t k;
	int tries;

	memset(&m, 0, sizeof m);
	memset(&u, 0, sizeof u);
	v.iov_base = (void *)line;
	v.iov_len = strlen(line);
	m.msg_iov = &v;
	m.msg_iovlen = 1;
	if (n > 0) {
		m.msg_control = u.b;
		m.msg_controllen = CMSG_SPACE(sizeof(int) * (size_t)n);
		c = CMSG_FIRSTHDR(&m);
		c->cmsg_level = SOL_SOCKET;
		c->cmsg_type = SCM_RIGHTS;
		c->cmsg_len = CMSG_LEN(sizeof(int) * (size_t)n);
		memcpy(CMSG_DATA(c), fds, sizeof(int) * (size_t)n);
	}
	for (tries = 0; tries < 2; tries++) {
		do
			k = sendmsg(bg_fd, &m, MSG_NOSIGNAL | MSG_DONTWAIT);
		while (k < 0 && errno == EINTR);
		if (k == (ssize_t)v.iov_len)
			return 1;
		if (k >= 0 || (errno != EAGAIN && errno != EWOULDBLOCK))
			return 0;
		q.fd = bg_fd;
		q.events = POLLOUT;
		if (poll(&q, 1, 200) != 1)
			return 0;
	}
	return 0;
}

/* Hold the sync, to be begun again on the next change or BF_GLRETRYMS
   from now. */
void bg_hold(void)
{
	bg_step = BG_HOLD;
	bg_due = bg_now() + BF_GLRETRYMS;
	bg_clear(&bg_plan);
	lg(HIBR_LDBG, "glyphs: waiting for Blit, then again");
}

/* Ask: GLYPHS <verb> <req> [arg], the step it leaves the sync in. */
void bg_ask(const char *verb, const char *arg, const int *fds, int n, int step)
{
	str l;

	s_init(&l);
	s_cat(&l, "GLYPHS ");
	s_cat(&l, verb);
	s_ch(&l, ' ');
	bg_want = ++bg_req % 1000000000UL;
	if (!bg_want)
		bg_want = bg_req = 1;
	s_num(&l, (long)bg_want);
	if (arg) {
		s_ch(&l, ' ');
		s_cat(&l, arg);
	}
	if (bg_send(l.p, fds, n))
		bg_step = step;
	else
		bg_hold();
	s_free(&l);
}

/* The next page of the view, after the cursor. */
void bg_page(void)
{
	str a;

	s_init(&a);
	if (bg_after.n) {
		s_cat(&a, "after=");
		s_cat(&a, bg_after.p);
		s_ch(&a, ' ');
	}
	s_cat(&a, "limit=");
	s_num(&a, BF_GLPAGE);
	bg_ask("sets", a.p, 0, 0, BG_SETS);
	s_free(&a);
}

/* Begin a sync: with a rescan first when rescan is 1. One already going
   takes the ask as another after it. */
void bg_start(int rescan)
{
	if (bg_step == BG_DEAD || bg_fd < 0)
		return;
	if (bg_step == BG_RESCAN || bg_step == BG_SETS || bg_step == BG_ACT) {
		bg_again |= rescan ? 2 : 1;
		return;
	}
	bg_due = 0;
	bg_acted = 0;
	bg_clear(&bg_view);
	bg_clear(&bg_after);
	if (rescan)
		bg_ask("rescan", 0, 0, 0, BG_RESCAN);
	else
		bg_page();
}

/* Bring the display's Blit up to date with the person's glyph sets: at
   attach, and when the catalogue has placed or taken away a set (the
   desktop's rescan, relayed); rescan 1 asks Blit to read its system
   sources again first. Nothing on a connection that is not version 6. */
void bf_glsync(int rescan)
{
	bg_start(rescan);
}

/* How long until a held sync is due again, in ms; -1 when none is. */
long bf_glwait(void)
{
	long long d;

	if (bg_step != BG_HOLD)
		return -1;
	d = bg_due - bg_now();
	return d < 0 ? 0 : (long)d;
}

/* Begin a held sync again once it is due. */
void bf_gltick(void)
{
	if (bg_step == BG_HOLD && bg_now() >= bg_due) {
		bg_step = BG_IDLE;
		bg_start(0);
	}
}

/* Where the person's own glyph sets are: the catalogue's user scope. */
void bg_dir(str *o)
{
	const char *x = getenv("XDG_DATA_HOME"), *h = getenv("HOME");

	o->n = 0;
	if (x && *x == '/') {
		s_cat(o, x);
	} else {
		s_cat(o, h ? h : "");
		s_cat(o, "/.local/share");
	}
	s_cat(o, "/hibr/glyphs");
}

/* The release a set's manifest states, its second line `set <name>
   <version>`, for the set in folder dfd named name; 0 when it does not
   read as one. */
int bg_release(int dfd, const char *name, str *rel)
{
	str b;
	ssize_t k;
	int fd;
	char *l, *e;
	size_t nl = strlen(name);

	rel->n = 0;
	fd = openat(dfd, "glyphs.manifest", O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
	if (fd < 0)
		return 0;
	s_init(&b);
	s_grow(&b, (size_t)bf_glmax[0] + 1);
	do
		k = read(fd, b.p, (size_t)bf_glmax[0] + 1);
	while (k < 0 && errno == EINTR);
	close(fd);
	if (k <= 0 || k > bf_glmax[0]) {
		s_free(&b);
		return 0;
	}
	b.p[k] = 0;
	l = strchr(b.p, '\n');
	if (!l || strncmp(l + 1, "set ", 4) || strncmp(l + 5, name, nl) ||
	    l[5 + nl] != ' ') {
		s_free(&b);
		return 0;
	}
	l += 6 + nl;
	e = strchr(l, '\n');
	if (!e || e == l || !(*l >= '0' && *l <= '9')) {
		s_free(&b);
		return 0;
	}
	s_add(rel, l, (size_t)(e - l));
	s_free(&b);
	return !strpbrk(rel->p, " \t\r");
}

/* The sets in the folder, "name release" a line, into o; 0 when the
   folder could not be opened, which is not the same as holding none. */
int bg_local(str *o)
{
	str d, rel;
	DIR *dp;
	struct dirent *de;
	int dfd;

	o->n = 0;
	s_add(o, "", 0);
	s_init(&d);
	bg_dir(&d);
	dp = opendir(d.p);
	s_init(&rel);
	while (dp && (de = readdir(dp))) {
		if (!bg_nameok(de->d_name, strlen(de->d_name)))
			continue;
		dfd = openat(dirfd(dp), de->d_name,
			     O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
		if (dfd < 0)
			continue;
		if (bg_release(dfd, de->d_name, &rel)) {
			s_cat(o, de->d_name);
			s_ch(o, ' ');
			s_cat(o, rel.p);
			s_ch(o, '\n');
		} else {
			lg(HIBR_LDBG, "glyphs: %s/%s has no manifest to read", d.p, de->d_name);
		}
		close(dfd);
	}
	if (!dp) {
		lg(HIBR_LDBG, "glyphs: %s cannot be read: %s", d.p, strerror(errno));
		s_free(&rel);
		s_free(&d);
		return errno == ENOENT;
	}
	closedir(dp);
	s_free(&rel);
	s_free(&d);
	return 1;
}

/* Take every line of s that begins with pre out of it. */
void bg_drop(str *s, const char *pre)
{
	size_t i = 0, n = strlen(pre), e;

	while (s->p && i < s->n) {
		e = i;
		while (e < s->n && s->p[e] != '\n')
			e++;
		if (e < s->n)
			e++;
		if (e - i >= n && !strncmp(s->p + i, pre, n)) {
			memmove(s->p + i, s->p + e, s->n - e + 1);
			s->n -= e - i;
		} else {
			i = e;
		}
	}
}

/* A part of a set as a sealed memfd, or -1: a regular file, not a link,
   within Blit's limit for it, copied whole. */
int bg_part(int dfd, int i)
{
	struct stat st;
	str b;
	ssize_t k;
	int fd, mfd = -1;

	fd = openat(dfd, bf_glpart[i], O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
	if (fd < 0)
		return -1;
	if (fstat(fd, &st) < 0 || !S_ISREG(st.st_mode) || st.st_size <= 0 ||
	    st.st_size > bf_glmax[i]) {
		close(fd);
		return -1;
	}
	s_init(&b);
	s_grow(&b, (size_t)st.st_size);
	while (b.n < (size_t)st.st_size) {
		k = read(fd, b.p + b.n, (size_t)st.st_size - b.n);
		if (k < 0 && errno == EINTR)
			continue;
		if (k <= 0)
			break;
		b.n += (size_t)k;
	}
	close(fd);
	if (b.n == (size_t)st.st_size)
		mfd = bf_memfd((const unsigned char *)b.p, b.n);
	s_free(&b);
	return mfd;
}

/* Note that an action failed and why, for the report. */
void bg_failed(const char *id, const char *why)
{
	s_cat(&bg_fail, id);
	s_ch(&bg_fail, ' ');
	s_cat(&bg_fail, why);
	s_ch(&bg_fail, '\n');
	lg(HIBR_LDBG, "glyphs: %s did not reach this display's Blit: %s", id, why);
}

/* The view read, the actions are done: the report, and whatever was asked
   meanwhile. */
void bg_done(void)
{
	int a = bg_again;

	bg_clear(&bg_rep);
	s_add(&bg_rep, bg_view.p ? bg_view.p : "", bg_view.n);
	if (bg_fail.n) {
		const char *p = bg_fail.p, *e;

		while (*p) {
			e = strchr(p, '\n');
			if (!e)
				break;
			s_add(&bg_rep, p, (size_t)(strchr(p, ' ') - p));
			s_cat(&bg_rep, " - user frame failed");
			s_add(&bg_rep, strchr(p, ' '), (size_t)(e + 1 - strchr(p, ' ')));
			p = e + 1;
		}
	}
	bg_step = BG_IDLE;
	bg_again = 0;
	if (bf_glrep)
		bf_glrep(bg_rep.p);
	if (a & 2)
		bg_start(1);
	else if ((a & 1) && bg_seen != bg_gen)
		bg_start(0);
}

/* The next action of the plan, or the end of the sync. An action done
   means the view is read once more, which plans nothing it has tried. */
void bg_next(void)
{
	str l, id, rel, d;
	const char *e;
	int fds[5], i, dfd, n = 0;

	for (;;) {
		if (!bg_plan.n) {
			if (bg_acted) {
				bg_acted = 0;
				bg_clear(&bg_view);
				bg_clear(&bg_after);
				bg_page();
			} else {
				bg_done();
			}
			return;
		}
		e = strchr(bg_plan.p, '\n');
		s_init(&l);
		s_add(&l, bg_plan.p, (size_t)(e - bg_plan.p));
		memmove(bg_plan.p, e + 1, bg_plan.n - (size_t)(e + 1 - bg_plan.p) + 1);
		bg_plan.n -= (size_t)(e + 1 - bg_plan.p);
		bg_cur.n = 0;
		s_add(&bg_cur, l.p, l.n);
		s_add(&bg_tried, l.p, l.n);
		s_ch(&bg_tried, '\n');
		s_init(&id);
		bg_word(l.p, 1, &id);
		if (l.p[0] == 'r') {
			bg_acted = 1;
			bg_ask("remove", id.p, 0, 0, BG_ACT);
			s_free(&id);
			s_free(&l);
			return;
		}
		s_init(&rel);
		s_init(&d);
		bg_dir(&d);
		s_ch(&d, '/');
		s_cat(&d, id.p + 2);
		dfd = open(d.p, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
		for (i = 0; dfd >= 0 && i < 5; i++) {
			fds[i] = bg_part(dfd, i);
			if (fds[i] < 0)
				break;
			n++;
		}
		if (dfd >= 0)
			close(dfd);
		if (n == 5) {
			bg_acted = 1;
			bg_ask("import", id.p, fds, 5, BG_ACT);
		} else {
			s_init(&rel);
			s_cat(&rel, "local:");
			s_cat(&rel, n < 5 ? bf_glpart[n] : "?");
			bg_failed(id.p, rel.p);
		}
		while (n > 0)
			close(fds[--n]);
		s_free(&rel);
		s_free(&d);
		s_free(&id);
		s_free(&l);
		if (bg_step == BG_ACT || bg_step == BG_HOLD)
			return;
	}
}

/* The view is whole: what to import and what to remove. A set of the
   folder the view lacks at user scope, or holds there at another release
   or refused, is imported; a set a session imported (user scope, via
   frame) that the folder lacks is removed. Neither twice at one release
   on one connection. */
void bg_planit(void)
{
	str loc, nm, rel, a, w;
	const char *p, *e;
	int have, read;

	s_init(&loc);
	s_init(&nm);
	s_init(&rel);
	s_init(&a);
	s_init(&w);
	read = bg_local(&loc);
	bg_clear(&bg_plan);
	for (p = loc.p; p && *p; p = e + 1) {
		e = strchr(p, '\n');
		bg_word(p, 0, &nm);
		bg_word(p, 1, &rel);
		a.n = 0;
		s_cat(&a, "x-");
		s_cat(&a, nm.p);
		have = 0;
		{
			const char *v = bg_view.p, *ve;

			for (; v && *v; v = ve + 1) {
				ve = strchr(v, '\n');
				bg_word(v, 0, &w);
				if (strcmp(w.p, a.p))
					continue;
				bg_word(v, 2, &w);
				if (strcmp(w.p, "user"))
					continue;
				bg_word(v, 4, &w);
				if (strcmp(w.p, "loaded"))
					continue;
				bg_word(v, 5, &w);
				if (!strcmp(w.p, rel.p))
					have = 1;
			}
		}
		if (have)
			continue;
		w.n = 0;
		s_cat(&w, "i ");
		s_cat(&w, a.p);
		s_ch(&w, ' ');
		s_cat(&w, rel.p);
		if (bg_has(&bg_tried, w.p))
			continue;
		s_cat(&bg_plan, w.p);
		s_ch(&bg_plan, '\n');
	}
	for (p = read ? bg_view.p : 0; p && *p; p = e + 1) {
		e = strchr(p, '\n');
		bg_word(p, 2, &w);
		if (strcmp(w.p, "user"))
			continue;
		bg_word(p, 3, &w);
		if (strcmp(w.p, "frame"))
			continue;
		bg_word(p, 0, &nm);
		if (strncmp(nm.p, "x-", 2))
			continue;
		a.n = 0;
		s_cat(&a, "\n");
		s_cat(&a, nm.p + 2);
		s_ch(&a, ' ');
		if ((loc.n && !strncmp(loc.p, a.p + 1, a.n - 1)) || strstr(loc.p, a.p))
			continue;
		w.n = 0;
		s_cat(&w, "r ");
		s_cat(&w, nm.p);
		if (bg_has(&bg_tried, w.p))
			continue;
		s_cat(&bg_plan, w.p);
		s_ch(&bg_plan, '\n');
	}
	s_free(&loc);
	s_free(&nm);
	s_free(&rel);
	s_free(&a);
	s_free(&w);
}

/* One page of the view: its sets into the view, the generation, and the
   next page or the plan. */
void bg_sets(const char *b)
{
	const char *p = bj_get(b, "generation"), *in;
	str id, f;
	int more;

	if (p) {
		bg_gen = strtoul(p, 0, 10);
		bg_hasgen = 1;
		if (!bg_seen)
			bg_seen = bg_gen;
	}
	s_init(&id);
	s_init(&f);
	p = bj_get(b, "sets");
	if (p && *p == '[') {
		p = hibr_jws(p + 1);
		while (p && *p == '{') {
			bj_word(p, "id", &id);
			if (strcmp(id.p, "-")) {
				in = bj_get(p, "install");
				s_add(&bg_view, id.p, id.n);
				bj_word(p, "version", &f);
				s_ch(&bg_view, ' ');
				s_add(&bg_view, f.p, f.n);
				if (in) {
					bj_word(in, "scope", &f);
				} else {
					f.n = 0;
					s_cat(&f, "shipped");
				}
				s_ch(&bg_view, ' ');
				s_add(&bg_view, f.p, f.n);
				bj_word(in, "via", &f);
				s_ch(&bg_view, ' ');
				s_add(&bg_view, f.p, f.n);
				bj_word(in, "state", &f);
				s_ch(&bg_view, ' ');
				s_add(&bg_view, f.p, f.n);
				bj_word(in, "release", &f);
				s_ch(&bg_view, ' ');
				s_add(&bg_view, f.p, f.n);
				s_ch(&bg_view, '\n');
				bg_after.n = 0;
				s_add(&bg_after, id.p, id.n);
			}
			p = bj_skip(p);
			p = p ? hibr_jws(p) : 0;
			if (p && *p == ',')
				p = hibr_jws(p + 1);
		}
	}
	p = bj_get(b, "more");
	more = p && !strncmp(p, "true", 4);
	s_free(&id);
	s_free(&f);
	if (more && bg_after.n) {
		bg_page();
		return;
	}
	bg_planit();
	bg_next();
}

/* One GLYPHS message from Blit: an answer to the step awaiting one, a
   change to the view, or a refusal of the line. */
void bf_glmsg(const char *m, size_t n)
{
	str w, code;
	const char *b;
	unsigned long req, len;
	int st;

	s_init(&w);
	bg_word(m, 1, &w);
	if (!strcmp(w.p, "changed")) {
		bg_word(m, 3, &w);
		bg_seen = strtoul(w.p, 0, 10);
		lg(HIBR_LDBG, "glyphs: Blit's sets changed, generation %lu", bg_seen);
		if (bg_step == BG_HOLD) {
			bg_step = BG_IDLE;
			bg_start(0);
		} else if (bg_step == BG_IDLE && (!bg_hasgen || bg_seen != bg_gen)) {
			bg_start(0);
		} else if (bg_step != BG_IDLE && bg_step != BG_DEAD) {
			bg_again |= 1;
		}
		s_free(&w);
		return;
	}
	if (!strcmp(w.p, "error")) {
		lg(HIBR_LDBG, "glyphs: Blit refused a line: %.*s", (int)strcspn(m, "\n"), m);
		bg_step = BG_DEAD;
		s_free(&w);
		return;
	}
	if (strcmp(w.p, "reply")) {
		lg(HIBR_LDBG, "glyphs: %.*s", (int)strcspn(m, "\n"), m);
		s_free(&w);
		return;
	}
	bg_word(m, 2, &w);
	req = strtoul(w.p, 0, 10);
	bg_word(m, 3, &w);
	st = atoi(w.p);
	bg_word(m, 4, &w);
	len = strtoul(w.p, 0, 10);
	s_free(&w);
	b = memchr(m, '\n', n);
	if (!b || req != bg_want ||
	    (bg_step != BG_RESCAN && bg_step != BG_SETS && bg_step != BG_ACT)) {
		lg(HIBR_LDBG, "glyphs: an answer nothing waits for, %lu", req);
		return;
	}
	b++;
	if ((size_t)(b - m) + len != n) {
		lg(HIBR_LDBG, "glyphs: an answer of %lu bytes came as %lu",
		   len, (unsigned long)(n - (size_t)(b - m)));
		bg_step = BG_DEAD;
		return;
	}
	s_init(&code);
	bj_word(b, "code", &code);
	switch (bg_step) {
	case BG_RESCAN:
		if (st != 200)
			lg(HIBR_LDBG, "glyphs: Blit's rescan answered %d %s", st, code.p);
		bg_page();
		break;
	case BG_SETS:
		if (st == 200) {
			bg_sets(b);
		} else {
			lg(HIBR_LDBG, "glyphs: Blit's sets answered %d %s", st, code.p);
			bg_step = BG_IDLE;
		}
		break;
	case BG_ACT:
		bg_word(bg_cur.p, 1, &w);
		if (st == 409 && !strcmp(code.p, "glyph_import_active")) {
			bg_tried.n -= bg_cur.n + 1;
			bg_tried.p[bg_tried.n] = 0;
			bg_hold();
		} else if (st == 200 || st == 201) {
			lg(HIBR_LDBG, "glyphs: %s %s this display's Blit", w.p,
			   bg_cur.p[0] == 'r' ? "taken off" : "imported into");
			code.n = 0;
			s_cat(&code, bg_cur.p[0] == 'r' ? "i " : "r ");
			s_cat(&code, w.p);
			s_ch(&code, bg_cur.p[0] == 'r' ? ' ' : '\n');
			bg_drop(&bg_tried, code.p);
			code.n = 0;
			s_cat(&code, w.p);
			s_ch(&code, ' ');
			bg_drop(&bg_fail, code.p);
			bg_next();
		} else {
			s_cat(&code, ":");
			s_num(&code, st);
			bg_failed(w.p, code.p);
			bg_next();
		}
		s_free(&w);
		break;
	}
	s_free(&code);
}

#else

/* Not Linux: no frame socket, so never connected. */
int bf_dial(const char *sock, const char *tok)
{
	(void)sock;
	(void)tok;
	return -1;
}

/* Not Linux: no frame socket. */
int bf_open(void)
{
	return -1;
}

/* Not Linux: no dmabufs either. */
int bf_dmabuf, bf_fence;
char bf_formats[1];
void (*bf_answer)(const char *line);
int bf_send3(int fd, const unsigned char *h, const int *fds, int n)
{
	(void)fd; (void)h; (void)fds; (void)n;
	return 0;
}

/* Not Linux: no memfd. */
int bf_memfd(const unsigned char *p, size_t n)
{
	(void)p;
	(void)n;
	return -1;
}

/* Not Linux: a header nobody will read. */
void bf_hdr(unsigned char *h, unsigned id, unsigned long long seq, int w,
	    int ht)
{
	(void)id;
	(void)seq;
	(void)w;
	(void)ht;
	memset(h, 0, BF_HDR);
}

/* Not Linux: never sent. */
int bf_send(int fd, const unsigned char *h, int mfd)
{
	(void)fd;
	(void)h;
	(void)mfd;
	return 0;
}

/* Not Linux: never sent. */
int bf_say(int fd, const char *line)
{
	(void)fd;
	(void)line;
	return 0;
}

/* Not Linux: never connected. */
int bf_drain(int fd, int *hud)
{
	(void)fd;
	(void)hud;
	return -1;
}

/* Not Linux: never sent. */
int bf_status(int fd, const char *p, size_t n)
{
	(void)fd;
	(void)p;
	(void)n;
	return 0;
}

/* Not Linux: no frame socket, so no glyph sets either. */
int bf_ver;
void (*bf_glrep)(const char *rep);
void bf_glreset(int fd)
{
	(void)fd;
}

/* Not Linux: never anything to sync. */
void bf_glsync(int rescan)
{
	(void)rescan;
}

/* Not Linux: never waiting. */
long bf_glwait(void)
{
	return -1;
}

/* Not Linux: nothing due. */
void bf_gltick(void)
{
}

/* Not Linux: nothing read. */
const char *bf_glreport(void)
{
	return "";
}

#endif
