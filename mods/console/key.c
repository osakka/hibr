#define _GNU_SOURCE

#include "cn.h"
#include "../blitfr.h"
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/select.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

extern int cn_fd;
extern int cn_on;
extern volatile sig_atomic_t cn_wgen;

static sig_atomic_t cn_wseen;

str cn_pend;
int cn_pendo;

static int *cn_wfd;
static size_t cn_wn;

/* Per watched descriptor, in step with cn_wfd: whether it is a pipe, the
   bytes waiting on it when the last wait began, whether it was readable
   then, since when it has stayed readable with what waits never going down,
   whether it is muted; and
   whether it is input -- `console watch -i`, or an app's cells channel
   between a key told to it and the frame that answers it (cn_watchin) --
   which ends even a quiet wait, as a key does. */
typedef struct {
	int fifo;
	long av;
	int ready;
	long long since;
	int mute;
	int woke;
	int in, tin;
} cn_wst;
/* How many watched descriptors are input now, so a quiet wait with none
   looks at none of them, as it always has. */
static int cn_win;
static cn_wst *cn_ws;

/* The ready-and-never-drained span after which a watched pipe stops waking
   the wait. */
#ifndef CN_WSTUCK
#define CN_WSTUCK 2000
#endif

long long cn_wms(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return (long long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

/* Watch an extra descriptor -- a terminal's own pty master -- alongside key
   input, so a caller blocked in cn_key wakes the instant it has real output
   to show, rather than only finding out on its next scheduled redraw. */
void cn_watchadd(int fd)
{
	size_t i;

	if (fd < 0)
		return;
	struct stat st;

	for (i = 0; i < cn_wn; i++)
		if (cn_wfd[i] == fd)
			return;
	cn_wfd = xr(cn_wfd, (cn_wn + 1) * sizeof *cn_wfd);
	cn_ws = xr(cn_ws, (cn_wn + 1) * sizeof *cn_ws);
	memset(&cn_ws[cn_wn], 0, sizeof *cn_ws);
	cn_ws[cn_wn].av = -1;
	cn_ws[cn_wn].fifo = fstat(fd, &st) == 0 && S_ISFIFO(st.st_mode);
	cn_wfd[cn_wn++] = fd;
}

/* Make a watched descriptor input or not -- for good (tmp 0, `console
   watch -i`) or until the frame it is waited on for has come (tmp 1) --
   watching it first when it is not. */
void cn_watchin(int fd, int on, int tmp)
{
	size_t i;
	int was;

	if (on)
		cn_watchadd(fd);
	for (i = 0; i < cn_wn; i++) {
		if (cn_wfd[i] != fd)
			continue;
		was = cn_ws[i].in || cn_ws[i].tin;
		if (tmp)
			cn_ws[i].tin = on;
		else
			cn_ws[i].in = on;
		cn_win += (cn_ws[i].in || cn_ws[i].tin) - was;
		return;
	}
}

/* Whether watched descriptor i is waited on now: every one that is not
   muted, and in a quiet wait only those that are input. */
int cn_wis(size_t i)
{
	return !cn_ws[i].mute && (!cn_quiet || cn_ws[i].in || cn_ws[i].tin);
}

/* Stop watching it -- called once a terminal's own pty is closed, so a
   descriptor number the kernel reuses next is never mistaken for a live
   one still worth waking for. */
void cn_watchdel(int fd)
{
	size_t i;

	for (i = 0; i < cn_wn; i++) {
		if (cn_wfd[i] != fd)
			continue;
		cn_win -= cn_ws[i].in || cn_ws[i].tin;
		memmove(cn_wfd + i, cn_wfd + i + 1,
			(cn_wn - i - 1) * sizeof *cn_wfd);
		memmove(cn_ws + i, cn_ws + i + 1,
			(cn_wn - i - 1) * sizeof *cn_ws);
		cn_wn--;
		return;
	}
}

/* Drop whichever watched descriptors the kernel no longer recognises -- a
   caller that forgot to unwatch one before closing it, most likely -- so
   one stale terminal can never take key input down for the whole desktop
   over a single EBADF. Returns whether it found one. */
static int cn_watchprune(void)
{
	int i, found = 0;

	for (i = (int)cn_wn - 1; i >= 0; i--) {
		if (fcntl(cn_wfd[i], F_GETFD) >= 0)
			continue;
		lg(HIBR_LDBG, "console: dropped a stale watched descriptor");
		cn_watchdel(cn_wfd[i]);
		found = 1;
	}
	return found;
}

/* How many bytes of input have been turned into keys since the start -- a
   test harness compares it with how many it has sent. */
size_t cn_eaten;

/* Drop the bytes already turned into keys, keeping the buffer small. */
void cn_eat(size_t n)
{
	cn_eaten += n;
	cn_pendo += (int)n;
	if ((size_t)cn_pendo >= cn_pend.n) {
		cn_pend.n = 0;
		cn_pendo = 0;
		if (cn_pend.p)
			cn_pend.p[0] = 0;
	}
}

/* Whether input is already waiting: decoded bytes not yet handed out, or the terminal readable right now. */
int cn_waiting(void)
{
	struct timeval tv = { 0, 0 };
	fd_set r;

	if (cn_pend.p && (size_t)cn_pendo < cn_pend.n)
		return 1;
	if (cn_fd < 0)
		return 0;
	FD_ZERO(&r);
	FD_SET(cn_fd, &r);
	return select(cn_fd + 1, &r, 0, 0, &tv) > 0;
}

/* Wait for the terminal to have something to say, or for a watched
   descriptor to. 1 means cn_fd itself is readable, the only case a caller
   should act on directly; 2 means only a watched one is -- wake up and let
   whoever owns it (term.hibr's own poll) notice, but there is nothing here
   to read from cn_fd. */
/* Wait without listening to the watched descriptors. A frame the output cap
   is holding back should end on a person -- a key, a click, a resize -- or on
   the clock, and never on a program writing: one writing a hundred times a
   second otherwise wakes the desktop a hundred times for a frame it has
   already decided to hold. Its bytes keep in the pty's own buffer, which is
   what a buffer is for, and one drain at the end of the wait takes the lot. */
int cn_quiet;
/* Whether input taken that means nothing ends the wait too (console key -e). */
int cn_ends;
/* Set for a wait that leaves the terminal out: in a process that did not
   open the console -- an app's own process, with no display (ADR 0050), or
   a child forked while it was open, which must never read the keys its
   parent is waiting for -- `console key` waits on the watched descriptors
   and the time alone. */
int cn_nofd;

/* Whether a descriptor is readable this instant. */
int cn_wready(int fd)
{
	struct timeval tv = { 0, 0 };
	fd_set r;

	FD_ZERO(&r);
	FD_SET(fd, &r);
	return select(fd + 1, &r, 0, 0, &tv) > 0;
}

/* A watched pipe that stays ready while nothing reads it -- what it holds
   never going down from one wait to the next, end of file included, which
   stays ready at nothing -- would end every wait at once for ever: a desktop
   whose sound watcher's pipe was no longer drained went round its frame loop
   1,200 times a second at 82% of a core (Gitea #323). After CN_WSTUCK of
   that it stops waking the wait, and says which, and is woken for again
   once somebody has read from it. Only pipes: a terminal's pty is drained
   a share at a time and may stay full while it is being read, which is busy
   rather than stuck. Looked at as every wait begins, a quiet one too: the
   reading is done between two waits, so a look taken only before the
   listening ones -- each after a quiet hold the writer spent filling the
   pipe again -- sees the same few bytes every time from a pipe read empty
   every pass, and a program's process writing seventy frames a second was
   muted after two seconds and left undrawn until something else woke it.
   A quiet look (q) only clears: what is waited out quietly is not listened
   to, so a pipe left unread through a quiet stretch -- an app waiting for
   a restarted desktop -- is not called stuck for it. */
void cn_wguard(int q)
{
	long long now = cn_wms();
	int i, n;
	long av;

	for (i = 0; i < (int)cn_wn; i++) {
		cn_wst *w = &cn_ws[i];

		if (!w->fifo)
			continue;
		if (ioctl(cn_wfd[i], FIONREAD, &n) < 0)
			continue;
		av = n;
		if (w->mute) {
			if (!cn_wready(cn_wfd[i]) || av < w->av) {
				w->mute = 0;
				w->since = 0;
				w->ready = 0;
				lg(HIBR_LWRN, "console: watched descriptor %d is being read again; waking for it",
				   cn_wfd[i]);
			}
			w->av = av;
			continue;
		}
		n = av > 0 || cn_wready(cn_wfd[i]);
		if (!n || !w->ready || av < w->av) {
			w->since = 0;
		} else if (!q) {
			if (!w->since)
				w->since = now;
			else if (now - w->since >= CN_WSTUCK) {
				w->mute = 1;
				lg(HIBR_LERR, "console: watched descriptor %d has been ready for %lld ms with nothing reading it (%ld bytes waiting); no longer waking for it",
				   cn_wfd[i], now - w->since, av);
			}
		}
		w->ready = n;
		w->av = av;
	}
}

/* Whether watched descriptor i is muted, for `console watching`. */
int cn_wmuted(int fd)
{
	size_t i;

	for (i = 0; i < cn_wn; i++)
		if (cn_wfd[i] == fd)
			return cn_ws[i].mute;
	return 0;
}

/* Which of the n descriptors named in fds a wait found readable since it
   was last asked, for `console woke`; each is cleared as it is told, and
   one not named is left for whoever asks about it. */
void cn_woke(str *o, int n, char **fds)
{
	size_t i;
	int j, fd;

	for (j = 0; j < n; j++) {
		fd = atoi(fds[j]);
		for (i = 0; i < cn_wn; i++) {
			if (cn_wfd[i] != fd || !cn_ws[i].woke)
				continue;
			cn_ws[i].woke = 0;
			s_fmt(o, "%s%d", o->n ? " " : "", fd);
		}
	}
}

/* The watched descriptors, for `console watching`: how many, and each. */
size_t cn_wlist(int **fds)
{
	*fds = cn_wfd;
	return cn_wn;
}

int cn_wait1(int ms);

/* Wait, servicing hooked descriptors (Gitea #486) on the way without
   returning: a frame or a RELEASE passing through is no reason to wake the
   script, so the wait carries on with whatever time is left. */
int cn_wait(int ms)
{
	struct timespec t0, t1;
	long left = ms;
	int r;

	if (!cn_fdhookn())
		return cn_wait1(ms);
	clock_gettime(CLOCK_MONOTONIC, &t0);
	for (;;) {
		r = cn_wait1((int)left);
		if (r != 3)
			return r;
		if (ms < 0)
			continue;
		clock_gettime(CLOCK_MONOTONIC, &t1);
		left = ms - ((t1.tv_sec - t0.tv_sec) * 1000L +
			     (t1.tv_nsec - t0.tv_nsec) / 1000000L);
		if (left <= 0)
			return 0;
	}
}

/* One wait: as cn_wait, and 3 when only a hook was readable and none of
   them asked for the script to wake. */
int cn_wait1(int ms)
{
	fd_set r;
	struct timespec ts;
	sigset_t blk, old;
	int k, mx, i, e, w;
	long gw;

	sigemptyset(&blk);
	sigaddset(&blk, SIGWINCH);
	sigprocmask(SIG_BLOCK, &blk, &old);
	if (cn_wgen != cn_wseen) {
		cn_wseen = cn_wgen;
		sigprocmask(SIG_SETMASK, &old, 0);
		lg(HIBR_LDBG, "console: a resize arrived before the wait began");
		return 0;
	}
	cn_wguard(cn_quiet);
	FD_ZERO(&r);
	mx = -1;
	if (!cn_nofd) {
		FD_SET(cn_fd, &r);
		mx = cn_fd;
	}
	for (i = 0; (!cn_quiet || cn_win) && i < (int)cn_wn; i++) {
		if (!cn_wis((size_t)i))
			continue;
		FD_SET(cn_wfd[i], &r);
		if (cn_wfd[i] > mx)
			mx = cn_wfd[i];
	}
	mx = cn_fdhookset(&r, mx);
	gw = bf_glwait();
	if (gw >= 0 && (ms < 0 || gw < ms))
		ms = (int)gw;
	else
		gw = -1;
	ts.tv_sec = ms / 1000;
	ts.tv_nsec = (long)(ms % 1000) * 1000000L;
	k = pselect(mx + 1, &r, 0, 0, ms < 0 ? 0 : &ts, &old);
	e = errno;
	cn_wseen = cn_wgen;
	sigprocmask(SIG_SETMASK, &old, 0);
	errno = e;
	if (k > 0) {
		for (i = 0; (!cn_quiet || cn_win) && i < (int)cn_wn; i++)
			if (cn_wis((size_t)i) && FD_ISSET(cn_wfd[i], &r))
				cn_ws[i].woke = 1;
		w = cn_fdhookrun(&r);
		if (!cn_nofd && FD_ISSET(cn_fd, &r))
			return 1;
		for (i = 0; (!cn_quiet || cn_win) && i < (int)cn_wn; i++)
			if (cn_wis((size_t)i) && FD_ISSET(cn_wfd[i], &r))
				return 2;
		return w ? 2 : 3;
	}
	if (k == 0 && gw >= 0) {
		bf_gltick();
		return 3;
	}
	if (k == 0)
		return 0;
	if (errno == EBADF) {
		e = cn_fdhookprune();
		return (cn_watchprune() || e) ? 0 : -1;
	}
	if (errno == EINTR) {
		lg(HIBR_LDBG, "console: wait interrupted, probably a resize");
		return 0;
	}
	return -1;
}

/* Let the watched descriptors' list go, at the module's end: it was kept
   for the life of the process and never freed, which no leak check saw
   until a recorded test watched a descriptor. The descriptors themselves
   are their owners'. */
void cn_watchfree(void)
{
	free(cn_wfd);
	free(cn_ws);
	cn_wfd = 0;
	cn_ws = 0;
	cn_wn = 0;
	cn_win = 0;
}

/* Whether this process holds the terminal: it opened the console. A child
   forked while it was open inherits the flag and the descriptor, and is
   not the one reading. */
int cn_mine(void)
{
	return cn_on && cn_fd >= 0 && getpid() == cn_pid;
}

/* Wait with the terminal left out (cn_nofd): on the watched descriptors,
   hooks included, and the time -- 2 when a watched one has something, 0
   when the time ran out, -1 when there is nothing to wait for at all, which
   would otherwise be a wait for ever. */
int cn_bare(int ms)
{
	int r;

	if (ms < 0 && (cn_quiet ? !cn_win : !cn_wn) && !cn_fdhookn())
		return -1;
	cn_nofd = 1;
	r = cn_wait(ms);
	cn_nofd = 0;
	lg(HIBR_LDBG, "console: a wait with no terminal of this process's own, %d ms: %d", ms, r);
	return r;
}

/* Read whatever is waiting onto the pending buffer. */
int cn_rdfill(void)
{
	ssize_t k;

	s_grow(&cn_pend, HIBR_IOCH);
	k = read(cn_fd, cn_pend.p + cn_pend.n, cn_pend.cap - cn_pend.n - 1);
	if (k > 0) {
		cn_pend.n += (size_t)k;
		cn_pend.p[cn_pend.n] = 0;
		return 1;
	}
	if (k < 0 && (errno == EINTR || errno == EAGAIN))
		return 0;
	return -1;
}

/* Name the modifier bits xterm packs into a CSI parameter: shift 1, alt 2,
   ctrl 4, and super 8, which only the kitty keyboard protocol ever sends
   (Gitea #326). Hyper, meta, caps lock and num lock (16 to 128) are left
   out, so a key reads the same with caps lock on as off. */
void cn_mods(str *o, int m)
{
	int b = m > 0 ? m - 1 : 0;

	if (b & 8)
		s_cat(o, "super-");
	if (b & 4)
		s_cat(o, "ctrl-");
	if (b & 2)
		s_cat(o, "alt-");
	if (b & 1)
		s_cat(o, "shift-");
}

/* The name of a tilde-terminated CSI key, or null. */
const char *cn_tilde(int n)
{
	switch (n) {
	case 1:
	case 7:
		return "home";
	case 2:
		return "insert";
	case 3:
		return "delete";
	case 4:
	case 8:
		return "end";
	case 5:
		return "pageup";
	case 6:
		return "pagedown";
	case 11:
		return "f1";
	case 12:
		return "f2";
	case 13:
		return "f3";
	case 14:
		return "f4";
	case 15:
		return "f5";
	case 17:
		return "f6";
	case 18:
		return "f7";
	case 19:
		return "f8";
	case 20:
		return "f9";
	case 21:
		return "f10";
	case 23:
		return "f11";
	case 24:
		return "f12";
	}
	return 0;
}

/* The name of a letter-terminated CSI or SS3 key, or null. */
const char *cn_final(char c)
{
	switch (c) {
	case 'A':
		return "up";
	case 'B':
		return "down";
	case 'C':
		return "right";
	case 'D':
		return "left";
	case 'H':
		return "home";
	case 'F':
		return "end";
	case 'P':
		return "f1";
	case 'Q':
		return "f2";
	case 'R':
		return "f3";
	case 'S':
		return "f4";
	case 'E':
		return "begin";
	}
	return 0;
}

/* Name a control byte the way a key map would want to see it. */
void cn_ctrl(str *o, unsigned char c)
{
	if (c == 9) {
		s_cat(o, "tab");
	} else if (c == 13 || c == 10) {
		s_cat(o, "enter");
	} else if (c == 127 || c == 8) {
		s_cat(o, "backspace");
	} else if (c == 0) {
		s_cat(o, "ctrl-space");
	} else if (c < 27) {
		s_cat(o, "ctrl-");
		s_ch(o, (char)('a' + c - 1));
	} else {
		s_cat(o, "ctrl-");
		s_ch(o, (char)('@' + c));
	}
}

/* A signed number at p[*i], or 0 when there is none -- the deltas a held
   pointer reports. *ok is 0 when what is there is not one. */
long cn_signed(const char *p, int n, int *i, int *ok)
{
	long v = 0;
	int neg = 0, any = 0;

	if (*i < n && p[*i] == '-') {
		neg = 1;
		(*i)++;
	}
	for (; *i < n && p[*i] >= '0' && p[*i] <= '9'; (*i)++) {
		v = v * 10 + (p[*i] - '0');
		any = 1;
	}
	*ok = any;
	return neg ? -v : v;
}

/* Whether Super is held, as the modifiers of the last key event said (Gitea
   #415). A mouse report has no bit for it, so a click or a drag made with
   it down carries `super-` from here; any key event, its own press and
   release among them, says again, so a release lost elsewhere heals at the
   next key. */
int cn_supdown;

/* Append which button a report's number names: left, middle, right, none, or
   with 128 set a mouse's own extra buttons, button8 to button11, as xterm
   numbers them -- 128 read as left before, so a back button clicked. */
void cn_mbtn(str *o, int b)
{
	static const char *const base[] = { " left", " middle", " right", " none" };

	if (b & 128) {
		s_cat(o, " button");
		s_num(o, 8 + (b & 3));
		return;
	}
	s_cat(o, base[b & 3]);
}

/* One report while the pointer is held (Gitea #379, Blit's ?7701): the
   same SGR form with the position replaced by the movement since the last
   report, signed, in the terminal's raw counts. Every one of them reads
   `mouse rel ACT BTN DX DY` -- motion is `move none`, motion with a
   button held `drag`, and a press, a release and the wheel carry whatever
   movement came with them -- so a program reading a held pointer has one
   shape to take apart. */
int cn_mrel(const char *p, size_t n, str *o, size_t *used)
{
	int b = 0, i = 3, ok, done;
	long dx, dy;

	for (; i < (int)n && p[i] >= '0' && p[i] <= '9'; i++)
		b = b * 10 + (p[i] - '0');
	if (i >= (int)n)
		return 0;
	if (p[i] != ';')
		return -1;
	i++;
	dx = cn_signed(p, (int)n, &i, &ok);
	if (i >= (int)n)
		return 0;
	if (!ok || p[i] != ';')
		return -1;
	i++;
	dy = cn_signed(p, (int)n, &i, &ok);
	if (i >= (int)n)
		return 0;
	if (!ok || (p[i] != 'M' && p[i] != 'm'))
		return -1;
	done = p[i] == 'm';
	s_cat(o, "mouse rel ");
	if (cn_supdown)
		s_cat(o, "super-");
	if (b & 16)
		s_cat(o, "ctrl-");
	if (b & 8)
		s_cat(o, "alt-");
	if (b & 4)
		s_cat(o, "shift-");
	if (b & 64) {
		static const char *wh[] = { "wheelup", "wheeldown", "wheelleft",
					    "wheelright" };

		s_cat(o, wh[b & 3]);
		s_cat(o, " none");
	} else {
		if (done)
			s_cat(o, "release");
		else if (b & 32)
			s_cat(o, (b & 3) == 3 && !(b & 128) ? "move" : "drag");
		else
			s_cat(o, "press");
		cn_mbtn(o, b);
	}
	s_ch(o, ' ');
	s_num(o, dx);
	s_ch(o, ' ');
	s_num(o, dy);
	*used = (size_t)i + 1;
	return 1;
}

/* Decode one mouse report in SGR form: \e[<b;col;rowM for a press or a drag,
   the same with a trailing m for a release. The button number carries the
   modifiers and whether it is a drag or the wheel. */
int cn_mouse(const char *p, size_t n, str *o, size_t *used)
{
	int b = 0, x = 0, y = 0, i = 3, rel;

	if (cn_locked)
		return cn_mrel(p, n, o, used);
	/* A report with a signed movement while nothing is held: the
	   terminal still holds the pointer for us, or reports from a lock
	   just given back were still on their way. It is never a position,
	   and it is never typing -- skipped a byte at a time it became the
	   text `[<35;-5;-5M`, hundreds of times, typed into whatever window
	   had the focus (a terminal running a program, on the owner's
	   machine). It is dropped whole, and the terminal told again that
	   nothing is held. */
	for (; i < (int)n && ((p[i] >= '0' && p[i] <= '9') || p[i] == ';' ||
			      p[i] == '-'); i++)
		;
	if (i >= (int)n)
		return 0;
	if ((p[i] == 'M' || p[i] == 'm') && memchr(p + 3, '-', (size_t)i - 3)) {
		*used = (size_t)i + 1;
		cn_lockstray();
		return 2;
	}
	i = 3;
	if (n < 9)
		return 0;
	for (; i < (int)n && p[i] >= '0' && p[i] <= '9'; i++)
		b = b * 10 + (p[i] - '0');
	if (i >= (int)n || p[i] != ';')
		return i >= (int)n ? 0 : -1;
	for (i++; i < (int)n && p[i] >= '0' && p[i] <= '9'; i++)
		x = x * 10 + (p[i] - '0');
	if (i >= (int)n || p[i] != ';')
		return i >= (int)n ? 0 : -1;
	for (i++; i < (int)n && p[i] >= '0' && p[i] <= '9'; i++)
		y = y * 10 + (p[i] - '0');
	if (i >= (int)n)
		return 0;
	if (p[i] != 'M' && p[i] != 'm')
		return -1;
	rel = p[i] == 'm';
	s_cat(o, "mouse ");
	if (cn_supdown)
		s_cat(o, "super-");
	if (b & 16)
		s_cat(o, "ctrl-");
	if (b & 8)
		s_cat(o, "alt-");
	if (b & 4)
		s_cat(o, "shift-");
	if (b & 64) {
		/* 64 up, 65 down, 66 left, 67 right: a terminal reports a
		   sideways wheel or a trackpad's horizontal swipe with the
		   last two, and testing only bit 0 made 66 read as wheelup
		   and 67 as wheeldown -- so a sideways scroll moved a list
		   up and down instead, which reads as a wild mouse. */
		switch (b & 3) {
		case 0:
			s_cat(o, "wheelup");
			break;
		case 1:
			s_cat(o, "wheeldown");
			break;
		case 2:
			s_cat(o, "wheelleft");
			break;
		default:
			s_cat(o, "wheelright");
			break;
		}
	} else {
		s_cat(o, rel ? "release" : (b & 32 ? "drag" : "press"));
		cn_mbtn(o, b);
	}
	/* Row then column, both counted from zero like everything else here.
	   In pixels (1016) the report's own position is the pixel, and the
	   cell is worked out from it; the pixel then follows as x,y, also from
	   zero, for a program that asked for it -- and `-` when it asked and
	   the terminal cannot, so what it reads has one shape either way. */
	if (cn_pixon) {
		int cw, ch;

		cn_cellpx(&cw, &ch);
		if (cw < 2 || ch < 2) {
			cw = 8;
			ch = 16;
		}
		s_ch(o, ' ');
		s_num(o, (long)(y - 1) / ch);
		s_ch(o, ' ');
		s_num(o, (long)(x - 1) / cw);
		s_ch(o, ' ');
		s_num(o, (long)x - 1);
		s_ch(o, ',');
		s_num(o, (long)y - 1);
	} else {
		s_ch(o, ' ');
		s_num(o, (long)y - 1);
		s_ch(o, ' ');
		s_num(o, (long)x - 1);
		if (cn_pixwant)
			s_cat(o, " -");
	}
	*used = (size_t)i + 1;
	return 1;
}

/* Collect a bracketed paste up to its terminator. */
int cn_paste(const char *p, size_t n, str *o, size_t *used)
{
	size_t i;

	for (i = 6; i + 5 < n + 1; i++)
		if (i + 6 <= n && !memcmp(p + i, "\033[201~", 6)) {
			s_cat(o, "paste ");
			s_add(o, p + 6, i - 6);
			*used = i + 6;
			return 1;
		}
	return 0;
}

/* One component of an `rgb:` colour specification: one to four hex digits,
   scaled to eight bits the way xterm's own parser does, so `f` and `ffff`
   are both white. */
static int cn_hexpart(const char *p, size_t n, size_t *i, unsigned *out)
{
	unsigned v = 0, d, w = 0;

	while (*i < n && w < 4) {
		d = (unsigned char)p[*i];
		if (d >= '0' && d <= '9')
			d -= '0';
		else if (d >= 'a' && d <= 'f')
			d = d - 'a' + 10;
		else if (d >= 'A' && d <= 'F')
			d = d - 'A' + 10;
		else
			break;
		v = v * 16 + d;
		w++;
		(*i)++;
	}
	if (!w)
		return 0;
	while (w < 4) {
		v = v * 16 + (v & 15);
		w++;
	}
	*out = v >> 8;
	return 1;
}

/* An operating system command arriving as *input* is an answer to
   something this display asked: the terminal's own background (OSC 11) or
   one of its palette entries (OSC 4), each as `rgb:RRRR/GGGG/BBBB`. It is
   consumed and reported, never handed on as a key -- before this, every
   such reply was decoded as `alt-]` followed by its own text typed into
   whatever had focus, which is the reason the display never asked anything
   (Gitea #215).

   2 means "taken, and no key to report". An OSC that has not finished yet
   is 0 even once the Alt window has run out, as long as it still looks
   like one and is shorter than any reply could be -- a reply split across
   two reads over a slow link would otherwise be typed in as text -- and
   anything longer or holding an escape of its own is refused as unknown.*/
static int cn_osc(const char *p, size_t n, size_t *used)
{
	size_t i = 2, end = 0, skip = 0;
	long which, idx = -1;
	unsigned r, g, b;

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
		return n < CN_OSCMAX ? 0 : -1;
	*used = end + skip;
	i = 2;
	which = 0;
	while (i < end && p[i] >= '0' && p[i] <= '9')
		which = which * 10 + (p[i++] - '0');
	if (i >= end || p[i] != ';')
		return 2;
	i++;
	if (which == 22) {
		cn_gotptr(i < end && p[i] == '1');
		return 2;
	}
	if (which == 4) {
		idx = 0;
		while (i < end && p[i] >= '0' && p[i] <= '9')
			idx = idx * 10 + (p[i++] - '0');
		if (i >= end || p[i] != ';')
			return 2;
		i++;
	}
	if (end - i > 4 && !memcmp(p + i, "rgb:", 4))
		i += 4;
	else if (end - i > 5 && !memcmp(p + i, "rgba:", 5))
		i += 5;
	else if (i < end && p[i] == '#')
		i++;
	else
		return 2;
	if (!cn_hexpart(p, end, &i, &r))
		return 2;
	if (i < end && p[i] == '/')
		i++;
	if (!cn_hexpart(p, end, &i, &g))
		return 2;
	if (i < end && p[i] == '/')
		i++;
	if (!cn_hexpart(p, end, &i, &b))
		return 2;
	cn_gotcolour((int)which, (int)idx, (r << 16) | (g << 8) | b);
	return 2;
}

/* Where a string sequence -- DCS, SOS, PM, OSC, APC -- ends: the offset
   just past its BEL or ST, or 0 while neither has arrived. */
size_t cn_strend(const char *p, size_t n)
{
	size_t i;

	for (i = 2; i < n; i++) {
		if ((unsigned char)p[i] == 7)
			return i + 1;
		if ((unsigned char)p[i] == 27 && i + 1 < n && p[i + 1] == '\\')
			return i + 2;
	}
	return 0;
}

/* A device control string, a privacy message or a start of string that no
   answer of ours is shaped like, arriving as input: a terminal's, never a
   person's, so it is taken whole and nothing of it is typed -- decoded as a
   key it came out as `alt-P` and then its text. One still arriving is waited
   for while the bytes keep coming; once they stop, ESC and one character is
   the Alt combination it looks like, and anything longer with no end is
   dropped by cn_seqlen as the unknown sequence it is. */
static int cn_str(const char *p, size_t n, size_t *used, int last)
{
	size_t e = cn_strend(p, n);

	if (e) {
		*used = e;
		lg(HIBR_LDBG, "console: a string sequence of %zu bytes taken", e);
		return 2;
	}
	if (!last && n < CN_STRMAX)
		return 0;
	return n <= 3 ? -2 : -1;
}

/* An application programming command arriving as *input* is an answer
   too: the kitty graphics protocol replies `Gi=<id>;OK` to a query of its
   own, which is how a terminal that speaks it says so rather than being
   recognised by name (Gitea #216). Taken and reported, never a key -- an
   APC decoded as one came out as `alt-_` and then its text. */
static int cn_apc(const char *p, size_t n, size_t *used)
{
	int kit, r = gx_apc(p, n, CN_OSCMAX, used, &kit);

	if (r == 2 && kit == 1)
		cn_gotcap(CN_GFX_KITTY, 1);
	if (r == 2 && kit == 2)
		cn_editoks++;
	return r;
}

/* A control sequence with the private `?` prefix arriving as input is a
   report, never a key -- every key the decoder knows arrives without one.
   Primary device attributes (final `c`) is the one being asked for: a
   reply carrying 4 among its parameters says the terminal draws sixels,
   and one without it says it does not, which is the only negative answer
   either capability query can give (Gitea #216). */
static int cn_report(const char *p, size_t n, str *o, size_t *used)
{
	int da, sixel, kbd, copy, mpix, lock, r = gx_report(p, n, CN_OSCMAX, used,
							     &da, &sixel, &kbd,
							     &copy, &mpix, &lock);

	if (r == 2 && mpix >= 0)
		cn_gotmpix(mpix);
	/* The pointer lock's state (Gitea #379): a `2` while one is held --
	   refused, or taken back by the terminal -- is the one report that is
	   news to the program, so it is handed over as an event of its own. */
	if (r == 2 && lock >= 0 && cn_gotlock(lock)) {
		s_cat(o, "pointer unlocked");
		return 1;
	}
	if (r == 2 && da) {
		cn_gotcap(CN_GFX_SIXEL, sixel);
		cn_da28 = copy;
		if (cn_pixok < 0)
			cn_gotmpix(0);
	}
	if (r == 2 && kbd)
		cn_gotkbd();
	return r;
}

int cn_dec(const char *p, size_t n, str *o, size_t *used, int last);

/* XTVERSION's answer, DCS > | text ST, taken rather than typed in: which
   emulator this is, and whether it copies rectangles itself (Gitea #337).
   Only hibr's own names itself hibr-term. 0 for one not finished yet, -1
   for something that is not one. */
static int cn_dcs(const char *p, size_t n, size_t *used)
{
	size_t i;

	for (i = 4; i + 1 < n; i++)
		if ((unsigned char)p[i] == 27 && p[i + 1] == '\\') {
			*used = i + 2;
			if (memmem(p, i, "hibr-term", 9)) {
				cn_hterm = 1;
				cn_bce = 1;
				cn_rep = 1;
				cn_vouch = memmem(p, i, "deccra", 6) != 0;
				lg(HIBR_LDBG, "console: hibr's emulator %s rectangles",
				   cn_vouch ? "copies" : "does not copy");
			}
			return 2;
		}
	return n < CN_OSCMAX ? 0 : -1;
}

/* A code point as UTF-8 into e, which has room for four bytes; how many. */
size_t cn_u8put(char *e, unsigned c)
{
	if (c < 0x80) {
		e[0] = (char)c;
		return 1;
	}
	if (c < 0x800) {
		e[0] = (char)(0xC0 | (c >> 6));
		e[1] = (char)(0x80 | (c & 0x3F));
		return 2;
	}
	if (c < 0x10000) {
		e[0] = (char)(0xE0 | (c >> 12));
		e[1] = (char)(0x80 | ((c >> 6) & 0x3F));
		e[2] = (char)(0x80 | (c & 0x3F));
		return 3;
	}
	e[0] = (char)(0xF0 | (c >> 18));
	e[1] = (char)(0x80 | ((c >> 12) & 0x3F));
	e[2] = (char)(0x80 | ((c >> 6) & 0x3F));
	e[3] = (char)(0x80 | (c & 0x3F));
	return 4;
}

/* What a US keyboard types with shift held: the kitty keyboard protocol
   reports the unshifted key and the shift beside it, and the shifted
   character only with a flag (4) not every terminal has -- so for
   punctuation this is a guess at the layout, and says so. */
unsigned cn_ushift(unsigned c)
{
	static const char from[] = "`1234567890-=[]\\;',./";
	static const char to[] = "~!@#$%^&*()_+{}|:\"<>?";
	const char *f;

	if (c >= 'a' && c <= 'z')
		return c - 32;
	if (c < 128 && c && (f = strchr(from, (int)c)))
		return (unsigned char)to[f - from];
	return c;
}


/* What a window that asked for phases is told about the key just decoded
   (Gitea #485): 1 press, 2 repeat, 3 release; the key's own code, 0 for one
   that came by its legacy form; and the base-layout key where the terminal
   gives one. */
int cn_phases, cn_kev = 1;
unsigned cn_kcode, cn_kbase, cn_kmods;
/* A Super key pressed with nothing after it yet, by its code (left 57444,
   right 57450): its release with nothing in between is a tap, `super`,
   which the desktop opens its menu on (Gitea #516). Any other key or a
   click in between makes it a chord's modifier instead. */
unsigned cn_suptap;
/* The modifiers held now, as the kitty protocol's events say them (shift 1,
   alt 2, ctrl 4, super 8, hyper 16, meta 32), and those a caller watches
   for letting go (`console modwatch`): the window switcher, which chooses
   the moment the modifier it was opened with goes up (Gitea #391). */
unsigned cn_modsnow, cn_modwatch;
/* Whether this terminal has sent a modifier key's own event: only then is
   a release known to come, so only then is one worth waiting for. */
int cn_modseen;
/* The text a key's event carries, kitty's flag 16: what it types on this
   layout, AltGr's characters, a capital under caps lock, a keypad digit. */
unsigned cn_ktext[4];
int cn_ktn;

/* A key in the kitty keyboard protocol's own form, `CSI code ; mods u`,
   named exactly as the bytes a terminal without the protocol would have
   sent for it are named -- so a binding, an app's key handler and a program
   in a terminal window see what they saw before (Gitea #326). The legacy
   bytes are rebuilt and decoded by cn_dec: escape, alt as an ESC in front,
   ctrl folded into a control byte, shift into the character. What has no
   legacy form is put in front: `super-`. A code past the Unicode
   private-use start is a key with no character -- a lone modifier, a
   media key -- and is taken with nothing to report. */
/* The kitty modifier bit of a modifier key's own code, left or right. */
unsigned cn_modbit(unsigned code)
{
	static const unsigned bit[] = { 1, 4, 2, 8, 16, 32 };

	return code >= 57441 && code <= 57452 ? bit[(code - 57441) % 6] : 0;
}

int cn_csiu(unsigned code, int m, str *o)
{
	static const char *const mods[] = { "left-shift", "left-ctrl", "left-alt",
		"left-super", "left-hyper", "left-meta", "right-shift",
		"right-ctrl", "right-alt", "right-super", "right-hyper",
		"right-meta" };
	int b = m > 0 ? (m - 1) & 15 : 0;
	char e[8];
	size_t n = 0, used = 0;
	unsigned c = code;
	int k;

	/* The key's own text (flag 16), with no ctrl, alt or super held: what
	   it types is what the layout says, not a guess from a US table. */
	if (cn_ktn > 0 && !(b & 14)) {
		for (k = 0; k < cn_ktn; k++) {
			n = cn_u8put(e, cn_ktext[k]);
			s_add(o, e, n);
		}
		return 1;
	}
	if (cn_phases && code >= 57441 && code <= 57452) {
		s_cat(o, mods[code - 57441]);
		return 1;
	}
	/* The keypad's keys with no text, and F13 to F24, as kitty's report-all
	   sends them: named as the keys they stand for. Dropped with the rest of
	   the private-use codes, keypad Enter and the keypad's arrows did
	   nothing once the console asked for every key (0.99.504). */
	if (code >= 57414 && code <= 57426 && code != 57415 && code != 57416) {
		static const char *const kp[] = { "enter", "", "", "left", "right",
			"up", "down", "pageup", "pagedown", "home", "end", "insert",
			"delete" };

		cn_mods(o, m);
		s_cat(o, kp[code - 57414]);
		return 1;
	}
	if (code >= 57376 && code <= 57387) {
		cn_mods(o, m);
		s_cat(o, "f");
		s_num(o, (long)(code - 57376 + 13));
		return 1;
	}
	/* The Menu key, which only the kitty protocol can say (Gitea #520). */
	if (code == 57363) {
		if (b & 8)
			s_cat(o, "super-");
		s_cat(o, "menukey");
		return 1;
	}
	if ((code >= 57344 && code <= 63743) || code > 0x10FFFF) {
		lg(HIBR_LDBG, "console: key %u has no name here, dropped", code);
		return 2;
	}
	if (b & 8)
		s_cat(o, "super-");
	switch (code) {
	case 9:
		s_cat(o, b & 2 ? "alt-" : "");
		s_cat(o, b & 1 ? "shift-tab" : "tab");
		return 1;
	case 13:
	case 27:
	case 127:
	case 8:
		s_cat(o, b & 2 ? "alt-" : "");
		s_cat(o, code == 13 ? "enter" : code == 27 ? "escape" :
			 "backspace");
		return 1;
	}
	if (b & 1)
		c = cn_ushift(c);
	if (b & 4) {
		if ((c >= '@' && c <= '_') || (c >= 'a' && c <= 'z'))
			c &= 0x1f;
		else if (c == ' ' || c == '2')
			c = 0;
		else if (c == '?' || c == '8')
			c = 127;
		else if (c >= '3' && c <= '7')
			c = c - '3' + 27;
		else if (c == '/')
			c = 31;
		else
			s_cat(o, "ctrl-");
	}
	if (b & 2)
		e[n++] = 27;
	n += cn_u8put(e + n, c);
	if (cn_dec(e, n, o, &used, 1) != 1) {
		lg(HIBR_LDBG, "console: key %u could not be named", code);
		return 2;
	}
	return 1;
}

/* Whether a sequence taken with nothing to report was the terminal's
   answer to a question rather than something typed -- an OSC, an APC, a
   DCS or a private report. consumed counts what was typed, so a harness
   comparing it with what it sent is not put ahead by the answers. */
int cn_isans(const char *p, size_t n)
{
	if (n < 3 || p[0] != 27)
		return 0;
	if (p[1] == ']' || p[1] == '_' || p[1] == 'P' || p[1] == '^' ||
	    p[1] == 'X')
		return 1;
	return p[1] == '[' && p[2] == '?';
}

/* Turn the front of the buffer into one key name; 0 means need more bytes. */
int cn_dec(const char *p, size_t n, str *o, size_t *used, int last)
{
	unsigned cp;
	int l, np = 0, par[4], i, sub = 0, ev = 0, ki = 0;
	unsigned kc;
	long ks[3] = { 0, 0, 0 };
	const char *nm;

	if (!n)
		return 0;
	cn_kev = 1;
	cn_kcode = 0;
	cn_kbase = 0;
	cn_kmods = 0;
	cn_ktn = 0;
	if ((unsigned char)p[0] != 27) {
		if ((unsigned char)p[0] < 32 || (unsigned char)p[0] == 127) {
			cn_ctrl(o, (unsigned char)p[0]);
			*used = 1;
			return 1;
		}
		l = u8dec(p, n, &cp);
		if ((unsigned char)p[0] >= 0xC0 && (size_t)l > n)
			return 0;
		s_add(o, p, (size_t)l);
		*used = (size_t)l;
		return 1;
	}
	if (n == 1)
		return last ? (s_cat(o, "escape"), *used = 1, 1) : 0;
	if ((unsigned char)p[1] == 27 && n > 2) {
		lg(HIBR_LDBG, "console: an escape held back and sent with what followed");
		s_cat(o, "escape");
		*used = 1;
		return 1;
	}
	if (p[1] == '[' && n >= 3 && p[2] == '<')
		return cn_mouse(p, n, o, used);
	if (p[1] == '[' && n >= 6 && !memcmp(p + 2, "200~", 4))
		return cn_paste(p, n, o, used);
	if (p[1] == ']')
		return cn_osc(p, n, used);
	if (p[1] == '_')
		return cn_apc(p, n, used);
	if (p[1] == 'P' && n >= 4 && p[2] == '>' && p[3] == '|')
		return cn_dcs(p, n, used);
	if (p[1] == 'P' && n >= 4 && (p[2] == '0' || p[2] == '1') &&
	    p[3] == '+') {
		gx_tcap tc;
		int r;

		gx_tcinit(&tc);
		r = gx_dcs(p, n, GX_STRMAX, used, &tc);
		if (r == 2)
			cn_gottcap(&tc);
		gx_tcfree(&tc);
		return r;
	}
	if (p[1] == 'P' && n == 3 && (p[2] == '0' || p[2] == '1'))
		return 0;
	if (p[1] == 'P' && n == 3 && p[2] == '>')
		return 0;
	if ((p[1] == 'P' || p[1] == '^' || p[1] == 'X') && n >= 3) {
		int r = cn_str(p, n, used, last);

		if (r != -2)
			return r;
	}
	if (p[1] == '[' && n >= 3 && p[2] == '?')
		return cn_report(p, n, o, used);
	/* Focus reports, asked for with phases on: the terminal gave the
	   keyboard away, so what is held has gone up (Gitea #485). */
	if (p[1] == '[' && n >= 3 && (p[2] == 'I' || p[2] == 'O')) {
		*used = 3;
		if (p[2] == 'O')
			cn_supdown = 0;
		if (p[2] == 'I' || !cn_phases)
			return 2;
		s_cat(o, "focus out");
		return 1;
	}
	if (p[1] == 'O' || p[1] == '[') {
		for (i = 0; i < 4; i++)
			par[i] = 0;
		i = 2;
		if (p[1] == '[' && i < (int)n && p[i] == '?')
			i++;
		while (i < (int)n) {
			if (p[i] >= '0' && p[i] <= '9') {
				if (sub && np == 1)
					ev = ev * 10 + (p[i] - '0');
				else if (sub && np == 0)
					ks[ki] = ks[ki] * 10 + (p[i] - '0');
				else if ((!sub || np == 2) && np < 4)
					par[np] = par[np] * 10 + (p[i] - '0');
				i++;
				continue;
			}
			if (p[i] == ';') {
				if (++np > 3)
					np = 3;
				sub = 0;
				i++;
				continue;
			}
			if (p[i] == ':') {
				sub = 1;
				if (np == 0 && ki < 2)
					ki++;
				if (np == 2 && cn_ktn < 4)
					cn_ktext[cn_ktn++] = (unsigned)par[2];
				if (np == 2)
					par[2] = 0;
				i++;
				continue;
			}
			break;
		}
		if (i >= (int)n)
			return 0;
		np++;
		if (p[i] == 'u' || p[i] == 'Z' || cn_final(p[i]) ||
		    (p[i] == '~' && cn_tilde(par[0])))
			cn_supdown = np > 1 && par[1] > 0 && ((par[1] - 1) & 8);
		if (p[i] == 'u' || p[i] == 'Z' || cn_final(p[i]) ||
		    (p[i] == '~' && cn_tilde(par[0]))) {
			unsigned was = cn_modsnow;

			cn_modsnow = np > 1 && par[1] > 0 ? (unsigned)(par[1] - 1) & 63 : 0;
			if (p[i] == 'u' && par[0] >= 57441 && par[0] <= 57452) {
				unsigned mb = cn_modbit((unsigned)par[0]);

				cn_modseen = 1;
				if (ev == 3)
					cn_modsnow &= ~mb;
				else
					cn_modsnow |= mb;
				/* The watched modifier let go: one report, and the
				   watch is over. */
				if (cn_modwatch && (was & cn_modwatch) &&
				    !(cn_modsnow & cn_modwatch)) {
					*used = (size_t)i + 1;
					cn_modwatch = 0;
					cn_suptap = 0;
					s_cat(o, "modup");
					return 1;
				}
			}
		}
		/* Super pressed and let go with nothing between: a tap. Its
		   press and a repeat are held, its release says `super`. */
		if (!cn_phases && p[1] == '[' && p[i] == 'u' &&
		    (par[0] == 57444 || par[0] == 57450)) {
			*used = (size_t)i + 1;
			if (ev == 3) {
				if (cn_suptap == (unsigned)par[0]) {
					cn_suptap = 0;
					s_cat(o, "super");
					return 1;
				}
				return 2;
			}
			if (ev != 2)
				cn_suptap = (unsigned)par[0];
			return 2;
		}
		/* Another modifier pressed with it: a chord, not a tap. */
		if (p[1] == '[' && p[i] == 'u' && par[0] >= 57441 &&
		    par[0] <= 57452 && ev != 3)
			cn_suptap = 0;
		/* A key's release, which only a terminal asked for event
		   types sends (kitty flag 2), is nothing to report unless a
		   window asked for phases (Gitea #485). */
		if (ev == 3 && !cn_phases) {
			*used = (size_t)i + 1;
			return 2;
		}
		if (p[1] == '[' && p[i] == 'u') {
			*used = (size_t)i + 1;
			if (np > 2 && par[2] > 0 && cn_ktn < 4)
				cn_ktext[cn_ktn++] = (unsigned)par[2];
			/* A chord is named by its base key (kitty flag 4) where
			   the terminal gives one: on an Arabic layout Ctrl+C
			   arrives as the layout's own letter, and only the base
			   says it is the C key, so a shortcut is the same in
			   every layout. Text is still the key's own. */
			kc = (unsigned)par[0];
			if (np > 1 && par[1] > 0 && ((par[1] - 1) & 14) && ks[2] > 0)
				kc = (unsigned)ks[2];
			l = cn_csiu(kc, np > 1 ? par[1] : 0, o);
			cn_ktn = 0;
			cn_kcode = (unsigned)par[0];
			cn_kbase = (unsigned)ks[2];
			cn_kev = ev ? ev : 1;
			cn_kmods = np > 1 && par[1] > 0 ? (unsigned)par[1] - 1 : 0;
			return l;
		}
		cn_kev = ev ? ev : 1;
		cn_kmods = np > 1 && par[1] > 0 ? (unsigned)par[1] - 1 : 0;
		if (p[i] == '~') {
			nm = cn_tilde(par[0]);
			if (!nm)
				return -1;
			cn_mods(o, np > 1 ? par[1] : 0);
			s_cat(o, nm);
			*used = (size_t)i + 1;
			return 1;
		}
		/* Back-tab carries its modifiers like any other key, xterm's
		   CSI 1 ; m Z: shift is in the name already, so only the
		   others are added -- alt-shift-tab, which Cycle Windows Back
		   is by default, read as plain shift-tab (Gitea #391). */
		if (p[i] == 'Z') {
			if (np > 1 && par[1] > 1)
				cn_mods(o, ((par[1] - 1) & ~1) + 1);
			s_cat(o, "shift-tab");
			*used = (size_t)i + 1;
			return 1;
		}
		nm = cn_final(p[i]);
		if (!nm)
			return -1;
		cn_mods(o, np > 1 ? par[1] : 0);
		s_cat(o, nm);
		*used = (size_t)i + 1;
		return 1;
	}
	s_cat(o, "alt-");
	if ((unsigned char)p[1] < 32 || (unsigned char)p[1] == 127) {
		cn_ctrl(o, (unsigned char)p[1]);
		*used = 2;
		return 1;
	}
	l = u8dec(p + 1, n - 1, &cp);
	if ((unsigned char)p[1] >= 0xC0 && (size_t)l > n - 1)
		return 0;
	s_add(o, p + 1, (size_t)l);
	*used = 1 + (size_t)l;
	return 1;
}

/* Read one key, waiting at most ms milliseconds; 0 means nothing arrived. */
/* Whether a decoded event is the pointer moving with no button held -- a
   hover, `mouse [mod-]drag none ROW COL ...`. A relative report under the
   pointer lock (`mouse rel ...`) is a step, not a place, and never is. */
static int cn_ishover(const char *p, size_t n)
{
	const char *a, *e;

	if (n < 6 || strncmp(p, "mouse ", 6))
		return 0;
	a = p + 6;
	e = memchr(a, ' ', n - 6);
	if (!e || e - a < 4 || strncmp(e - 4, "drag", 4))
		return 0;
	return (size_t)(e + 6 - p) <= n && !strncmp(e, " none ", 6);
}

/* Whether the next whole event already read is a hover too, so the one
   just decoded is a place the pointer has already left. */
static int cn_hovernext(void)
{
	str nx;
	size_t used = 0;
	int r, h;
	unsigned tap, mnow, mw;
	int sup;

	if (cn_pend.n <= (size_t)cn_pendo)
		return 0;
	s_init(&nx);
	tap = cn_suptap;
	sup = cn_supdown;
	mnow = cn_modsnow;
	mw = cn_modwatch;
	r = cn_dec(cn_pend.p + cn_pendo, cn_pend.n - (size_t)cn_pendo, &nx,
		   &used, 0);
	cn_suptap = tap;
	cn_supdown = sup;
	cn_modsnow = mnow;
	cn_modwatch = mw;
	h = r == 1 && cn_ishover(nx.p, nx.n);
	s_free(&nx);
	return h;
}

/* How many bytes an escape sequence nothing decodes takes, so it can be
   skipped whole: a CSI (ESC [) runs to its final byte, 0x40 to 0x7e; any
   other escape is the escape and the one byte after it. Only bytes already
   read are counted, and never fewer than one. */
size_t cn_seqlen(const char *p, size_t n)
{
	size_t i;

	if (n < 2 || (unsigned char)p[0] != 27)
		return 1;
	if (p[1] == 'P' || p[1] == '^' || p[1] == 'X' || p[1] == ']' ||
	    p[1] == '_') {
		i = cn_strend(p, n);
		return i ? i : n;
	}
	if (p[1] != '[')
		return 2;
	for (i = 2; i < n; i++)
		if ((unsigned char)p[i] >= 0x40 && (unsigned char)p[i] <= 0x7e)
			return i + 1;
	return 1;
}

int cn_key(int ms, str *out)
{
	size_t used = 0;
	int r, waited = 0, armed = 0, quiet;
	struct timespec deadline, now;
	long remain;

	if (!cn_on) {
		lg(HIBR_LERR, "console: not open");
		return -1;
	}
	/* Asked here as well as at a flush, since a program that only waits
	   for keys never flushes: either way the terminal is asked again
	   once a resize says it may not be the one that was asked before. */
	cn_askmaybe();
	for (;;) {
		if (cn_pend.n > (size_t)cn_pendo) {
			r = cn_dec(cn_pend.p + cn_pendo,
				   cn_pend.n - (size_t)cn_pendo, out, &used,
				   waited);
			if (r == 1) {
				cn_eat(used);
				/* A key or a click after a Super press makes it a
				   chord's; the pointer only moving does not. */
				if (cn_suptap && !cn_ishover(out->p, out->n) &&
				    !(out->n == 5 && !memcmp(out->p, "super", 5)))
					cn_suptap = 0;
				/* A run of hovers already read is one: only where
				   the pointer ends up is news, and a terminal that
				   reports in pixels sends one for every pixel
				   moved, each a wake and a pass of whatever waits
				   on this. */
				if (cn_ishover(out->p, out->n) && cn_hovernext()) {
					out->n = 0;
					if (out->p)
						out->p[0] = 0;
					continue;
				}
				return 1;
			}
			if (r == 2) {
				quiet = !cn_isans(cn_pend.p + cn_pendo, used);
				if (!quiet)
					cn_eaten -= used;
				cn_eat(used);
				out->n = 0;
				if (out->p)
					out->p[0] = 0;
				armed = 0;
				/* Typed and meaning nothing, a key let go: the wait
				   ends for a caller that says what it consumed. */
				if (quiet && cn_ends &&
				    cn_pend.n <= (size_t)cn_pendo)
					return 0;
				continue;
			}
			if (r < 0) {
				/* Skip the whole of a sequence nothing decodes,
				   through its final byte, never just its escape:
				   what follows the escape would otherwise be
				   read as keys, and typed into a window. */
				used = cn_seqlen(cn_pend.p + cn_pendo,
						 cn_pend.n - (size_t)cn_pendo);
				lg(HIBR_LDBG, "console: unknown sequence, "
					      "skipping %zu bytes", used);
				cn_eat(used);
				out->n = 0;
				if (out->p)
					out->p[0] = 0;
				armed = 0;
				continue;
			}
			if (waited)
				return 0;
			/* A real deadline, not a single retry: a watched
			   pty's own output becoming ready (cn_wait's 2) must
			   never cut this window short, or a busy terminal
			   window turns a real Alt-combination into a lone
			   Escape every time. */
			if (!armed) {
				clock_gettime(CLOCK_MONOTONIC, &deadline);
				deadline.tv_nsec += 50000000L;
				if (deadline.tv_nsec >= 1000000000L) {
					deadline.tv_sec++;
					deadline.tv_nsec -= 1000000000L;
				}
				armed = 1;
			}
			clock_gettime(CLOCK_MONOTONIC, &now);
			remain = (deadline.tv_sec - now.tv_sec) * 1000 +
				 (deadline.tv_nsec - now.tv_nsec) / 1000000;
			if (remain < 0)
				remain = 0;
			r = cn_wait((int)remain);
			if (r == 1) {
				if (cn_rdfill() < 0)
					return -1;
				continue;
			}
			if (r < 0)
				return -1;
			if (remain == 0)
				waited = 1;
			continue;
		}
		r = cn_wait(ms);
		if (r == 0 || r == 2)
			return 0;
		if (r < 0)
			return -1;
		if (cn_rdfill() < 0)
			return -1;
		waited = 0;
		armed = 0;
	}
}
