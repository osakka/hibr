#define _GNU_SOURCE

#include "hd.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

const py_api *hd_pty;
const tm_api *hd_tm;

/* Hand a value back through the result slot, printing it only when nobody
   asked for it. */
void hd_ret(sh *s, const char *t)
{
	hibr_ret(s, t);
	if (!s->bind && *t)
		printf("%s\n", t);
}

/* Close every descriptor the shell had open except the one kept, so the
   server holds nothing of the terminal it was started from.  /dev/fd is
   /proc/self/fd's older, more portable name -- a symlink to it on Linux,
   its own filesystem on macOS and the BSDs, which have no /proc at all. */
void hd_shed(int keep)
{
	DIR *d = opendir("/dev/fd");
	struct dirent *e;
	vec fds;
	size_t i;
	long fd;

	if (!d)
		d = opendir("/proc/self/fd");
	if (!d)
		return;
	memset(&fds, 0, sizeof fds);
	while ((e = readdir(d))) {
		fd = strtol(e->d_name, 0, 10);
		if (e->d_name[0] >= '0' && e->d_name[0] <= '9' && fd > 2 &&
		    fd != keep && fd != dirfd(d))
			v_add(&fds, (void *)fd);
	}
	closedir(d);
	for (i = 0; i < fds.n; i++)
		close((int)(long)fds.p[i]);
	v_free(&fds);
}

/* Start a program in a session of its own, and attach to it unless -d. */
int hd_new(sh *s, int ac, char **av)
{
	int i = 2, det = 0, pp[2], sz[2] = { 24, 80 }, fd;
	struct winsize w;
	const char *name;
	pid_t pid;
	char ok = '0';
	str path;

	if (i < ac && !strcmp(av[i], "-d")) {
		det = 1;
		i++;
	}
	if (i + 1 >= ac) {
		lg(HIBR_LERR, "usage: hold new [-d] name command [args...]");
		return 2;
	}
	name = av[i++];
	s_init(&path);
	if (!hd_path(name, &path)) {
		s_free(&path);
		return 2;
	}
	fd = hd_dial(path.p);
	if (fd >= 0) {
		close(fd);
		lg(HIBR_LERR, "hold: %s: already running", name);
		s_free(&path);
		return HIBR_FAIL;
	}
	/* A socket that is listening and not accepting is a session in
	   trouble, never a free name: hd_serve unlinks the path before it
	   binds, so starting here would take a live server's socket away
	   and leave it running and unreachable. */
	if (errno == ETIMEDOUT) {
		lg(HIBR_LERR, "hold: %s: a session is there and not answering",
		   name);
		s_free(&path);
		return HIBR_FAIL;
	}
	if (ioctl(0, TIOCGWINSZ, &w) == 0 && w.ws_row && w.ws_col) {
		sz[0] = w.ws_row;
		sz[1] = w.ws_col;
	}
	if (pipe(pp) < 0) {
		lg(HIBR_LERR, "hold: %s", strerror(errno));
		s_free(&path);
		return HIBR_FAIL;
	}
	hd_cloexec(pp[0]);
	hd_cloexec(pp[1]);
	fflush(0);
	pid = fork();
	if (pid < 0) {
		lg(HIBR_LERR, "hold: fork: %s", strerror(errno));
		close(pp[0]);
		close(pp[1]);
		s_free(&path);
		return HIBR_FAIL;
	}
	if (!pid) {
		setsid();
		if (fork())
			_exit(0);
		close(pp[0]);
		fd = open("/dev/null", O_RDWR);
		if (fd >= 0) {
			dup2(fd, 0);
			dup2(fd, 1);
			dup2(fd, 2);
			if (fd > 2)
				close(fd);
		}
		hd_shed(pp[1]);
		hd_serve(s, path.p, sz[0], sz[1], av + i, pp[1]);
		_exit(1);
	}
	close(pp[1]);
	waitpid(pid, 0, 0);
	if (hd_rall(pp[0], &ok, 1) <= 0)
		ok = '0';
	close(pp[0]);
	if (ok != '1') {
		lg(HIBR_LERR, "hold: %s: could not start %s", name, av[i]);
		s_free(&path);
		return HIBR_FAIL;
	}
	lg(HIBR_LDBG, "hold: %s is %s", name, path.p);
	if (det) {
		s_free(&path);
		return HIBR_OK;
	}
	i = hd_attach(name, path.p, 0, 0, 0, 0, 0, -1);
	s_free(&path);
	return i;
}

/* Every live session, one per line with whether it is attached and the
   program's pid.  A socket nobody answers on is left from a session that
   died without cleaning up, and is removed. */
int hd_list(sh *s)
{
	struct dirent *e;
	struct stat st;
	str dir, p, r, o;
	DIR *d;

	s_init(&dir);
	s_init(&o);
	if (!hd_dir(&dir)) {
		s_free(&dir);
		return HIBR_FAIL;
	}
	d = opendir(dir.p);
	while (d && (e = readdir(d))) {
		if (!hd_nameok(e->d_name))
			continue;
		s_init(&p);
		s_init(&r);
		s_cat(&p, dir.p);
		s_ch(&p, '/');
		s_cat(&p, e->d_name);
		if (lstat(p.p, &st) == 0 && S_ISSOCK(st.st_mode)) {
			int fd = hd_dial(p.p);

			if (fd >= 0) {
				if (hd_askfd(fd, HD_INFO, 0, 0, &r)) {
					if (o.n)
						s_ch(&o, '\n');
					s_cat(&o, e->d_name);
					s_ch(&o, ' ');
					s_cat(&o, r.p ? r.p : "");
				} else {
					lg(HIBR_LDBG, "hold: %s: accepted and "
					   "did not answer", p.p);
				}
				close(fd);
			} else if (errno == ETIMEDOUT) {
				/* Listening, not accepting: alive and in
				   trouble. Removing its socket would be
				   removing a running session's only name. */
				lg(HIBR_LDBG, "hold: %s: not answering, left "
				   "alone", p.p);
			} else {
				unlink(p.p);
				lg(HIBR_LDBG, "hold: removed stale %s", p.p);
			}
		}
		s_free(&p);
		s_free(&r);
	}
	if (d)
		closedir(d);
	hd_ret(s, o.p ? o.p : "");
	s_free(&o);
	s_free(&dir);
	return HIBR_OK;
}

/* The session a request is for: named, or the one this shell runs in. */
int hd_which(const char *name, str *path)
{
	const char *h = getenv("HIBR_HOLD");

	if (name)
		return hd_path(name, path);
	if (!h || !*h) {
		lg(HIBR_LERR, "hold: not in a session; name one");
		return 0;
	}
	s_cat(path, h);
	return 1;
}

/* Every attached client of a session, one per line: name row col rows cols
   primary -- what the control panel draws its rectangles from. */
int hd_clients(sh *s, int ac, char **av)
{
	str path, r;
	int ok;

	s_init(&path);
	if (!hd_which(ac > 2 ? av[2] : 0, &path)) {
		s_free(&path);
		return 2;
	}
	s_init(&r);
	ok = hd_ask(path.p, HD_CLIENTS, &r);
	s_free(&path);
	if (!ok) {
		s_free(&r);
		lg(HIBR_LERR, "hold: no such session");
		return HIBR_FAIL;
	}
	hd_ret(s, r.p ? r.p : "");
	s_free(&r);
	return HIBR_OK;
}

/* What each attached display's own terminal draws, one per line: name, then
   kitty, sixel, none or unknown -- asked by each client of its own terminal
   before it joined, and what decides whether a picture is sent to it
   (Gitea #258). A session whose server predates it answers nothing, and
   this fails quietly, which a caller reads as every display unknown. */
int hd_gfxlist(sh *s, int ac, char **av)
{
	str path, r;
	int ok;

	s_init(&path);
	if (!hd_which(ac > 2 ? av[2] : 0, &path)) {
		s_free(&path);
		return 2;
	}
	s_init(&r);
	ok = hd_ask(path.p, HD_GFXLIST, &r);
	s_free(&path);
	if (!ok) {
		s_free(&r);
		return HIBR_FAIL;
	}
	hd_ret(s, r.p ? r.p : "");
	s_free(&r);
	return HIBR_OK;
}

/* One line a display, asked of the server with request t. A server too old
   to answer fails quietly. */
static int hd_perdisp(sh *s, int ac, char **av, int t)
{
	str path, r;
	int ok;

	s_init(&path);
	if (!hd_which(ac > 2 ? av[2] : 0, &path)) {
		s_free(&path);
		return 2;
	}
	s_init(&r);
	ok = hd_ask(path.p, t, &r);
	s_free(&path);
	if (!ok) {
		s_free(&r);
		return HIBR_FAIL;
	}
	hd_ret(s, r.p ? r.p : "");
	s_free(&r);
	return HIBR_OK;
}

/* Which displays are Blit, name and yes, no or unknown a line (Gitea #476). */
int hd_blitlist(sh *s, int ac, char **av)
{
	return hd_perdisp(s, ac, av, HD_BLITLIST);
}

/* Which displays can say the Super key, name and yes or no a line: those
   whose terminal speaks the kitty keyboard protocol. */
int hd_keylist(sh *s, int ac, char **av)
{
	return hd_perdisp(s, ac, av, HD_KEYLIST);
}

/* Tell a session what a display that is not Blit gets for Blit's glyphs. */
int hd_substcmd(sh *s, int ac, char **av)
{
	str path, r;
	int ok;

	if (ac < 3) {
		lg(HIBR_LERR, "usage: hold subst TABLE [session]");
		return 2;
	}
	s_init(&path);
	if (!hd_which(ac > 3 ? av[3] : 0, &path)) {
		s_free(&path);
		return 2;
	}
	s_init(&r);
	ok = hd_askp(path.p, HD_SUBST, av[2], strlen(av[2]), &r);
	s_free(&path);
	s_free(&r);
	return ok ? HIBR_OK : HIBR_FAIL;
}

/* What each display's own terminal said about reporting the mouse in
   pixels, name and yes or no a line (Gitea #370). A server too old to
   answer fails quietly, which a caller reads as no display that does. */
int hd_pixlist(sh *s, int ac, char **av)
{
	str path, r;
	int ok;

	s_init(&path);
	if (!hd_which(ac > 2 ? av[2] : 0, &path)) {
		s_free(&path);
		return 2;
	}
	s_init(&r);
	ok = hd_ask(path.p, HD_PIXLIST, &r);
	s_free(&path);
	if (!ok) {
		s_free(&r);
		return HIBR_FAIL;
	}
	hd_ret(s, r.p ? r.p : "");
	s_free(&r);
	return HIBR_OK;
}

/* What each display's own terminal said about hiding its pointer, name and
   yes or no a line (Gitea #373). A server too old to answer fails quietly,
   which a caller reads as no display that can. */
int hd_ptrlist(sh *s, int ac, char **av)
{
	str path, r;
	int ok;

	s_init(&path);
	if (!hd_which(ac > 2 ? av[2] : 0, &path)) {
		s_free(&path);
		return 2;
	}
	s_init(&r);
	ok = hd_ask(path.p, HD_PTRLIST, &r);
	s_free(&path);
	if (!ok) {
		s_free(&r);
		return HIBR_FAIL;
	}
	hd_ret(s, r.p ? r.p : "");
	s_free(&r);
	return HIBR_OK;
}

/* Whether each display's own terminal can hold the pointer, name and yes or
   no a line (Gitea #379). A server too old to answer fails quietly,
   which a caller reads as no display that can. */
int hd_locklist(sh *s, int ac, char **av)
{
	str path, r;
	int ok;

	s_init(&path);
	if (!hd_which(ac > 2 ? av[2] : 0, &path)) {
		s_free(&path);
		return 2;
	}
	s_init(&r);
	ok = hd_ask(path.p, HD_LOCKLIST, &r);
	s_free(&path);
	if (!ok) {
		s_free(&r);
		return HIBR_FAIL;
	}
	hd_ret(s, r.p ? r.p : "");
	s_free(&r);
	return HIBR_OK;
}

/* Whether each display of a session edits pictures in place, a line each:
   hold edits [name] (Gitea #404). */
int hd_editlist(sh *s, int ac, char **av)
{
	str path, r;
	int ok;

	s_init(&path);
	if (!hd_which(ac > 2 ? av[2] : 0, &path)) {
		s_free(&path);
		return 2;
	}
	s_init(&r);
	ok = hd_ask(path.p, HD_EDITLIST, &r);
	s_free(&path);
	if (!ok) {
		s_free(&r);
		return HIBR_FAIL;
	}
	hd_ret(s, r.p ? r.p : "");
	s_free(&r);
	return HIBR_OK;
}

/* Whether each display of a session can be sent frames by descriptor, a
   line each: hold descriptors [name] (Blit ADR 0202). */
int hd_fdlist(sh *s, int ac, char **av)
{
	str path, r;
	int ok;

	s_init(&path);
	if (!hd_which(ac > 2 ? av[2] : 0, &path)) {
		s_free(&path);
		return 2;
	}
	s_init(&r);
	ok = hd_ask(path.p, HD_FDLIST, &r);
	s_free(&path);
	if (!ok) {
		s_free(&r);
		return HIBR_FAIL;
	}
	hd_ret(s, r.p ? r.p : "");
	s_free(&r);
	return HIBR_OK;
}

/* The glyph sets each display's Blit holds, its name and then
   "id version scope via state release" a line: hold glyphs [name]. With
   sync, every display brings its Blit up to date with the person's own
   sets first asking it to read its system sources again (Blit ADR 0245):
   hold glyphs sync [name], what the desktop does on a rescan. */
int hd_glyphs(sh *s, int ac, char **av)
{
	int sync = ac > 2 && !strcmp(av[2], "sync"), ok;
	str path, r;

	s_init(&path);
	if (!hd_which(ac > 2 + sync ? av[2 + sync] : 0, &path)) {
		s_free(&path);
		return 2;
	}
	s_init(&r);
	ok = sync ? hd_askp(path.p, HD_GLSYNC, 0, 0, &r)
		  : hd_ask(path.p, HD_GLLIST, &r);
	s_free(&path);
	if (ok && !sync)
		hd_ret(s, r.p ? r.p : "");
	s_free(&r);
	return ok ? HIBR_OK : HIBR_FAIL;
}

/* Hand the server of the session this program is in one frame, on a
   connection of its own: what the console calls through "holdframes". */
int hd_frame(sh *s, const unsigned char *h, int mfd)
{
	const char *hp = getenv("HIBR_HOLD");
	int fd, ok;

	(void)s;
	if (!hp || !*hp)
		return 0;
	fd = hd_dial(hp);
	if (fd < 0)
		return 0;
	ok = hd_sendfd(fd, HD_FRAME, (const char *)h, BF_HDR, mfd);
	close(fd);
	return ok;
}

/* Hand the server of the session this program is in the performance
   panel's status, for every display whose Blit asked (Blit ADR 0203). */
int hd_status(sh *s, const char *p, size_t n)
{
	const char *hp = getenv("HIBR_HOLD");

	(void)s;
	if (!hp || !*hp)
		return 0;
	return hd_askp(hp, HD_STATUS, p, n, 0);
}

/* Whether any display of the session this program is in has a Blit whose
   performance panel asks for status. */
int hd_hudq(sh *s)
{
	const char *hp = getenv("HIBR_HOLD");
	str r;
	int on;

	(void)s;
	if (!hp || !*hp)
		return 0;
	s_init(&r);
	on = hd_askp(hp, HD_HUDQ, 0, 0, &r) && r.p && !strcmp(r.p, "on");
	s_free(&r);
	return on;
}

/* A connection of its own for frames by dmabuf, or -1. */
int hd_open3(sh *s)
{
	const char *hp = getenv("HIBR_HOLD");
	int fd;

	(void)s;
	if (!hp || !*hp)
		return -1;
	fd = hd_dial(hp);
	if (fd < 0)
		return -1;
	if (!hd_send(fd, HD_FRMOPEN, "", 0)) {
		close(fd);
		return -1;
	}
	return fd;
}

/* One frame by dmabuf on that connection. */
int hd_frame3(int fd, const unsigned char *h, const int *fds, int n)
{
	return hd_sendfds(fd, HD_FRM3, (const char *)h, BF_HDR3, fds, n);
}

/* The next line a producer's frames came back with: 1 with it in o, 0 with
   none yet, -1 when the connection has gone. */
int hd_answer(int fd, str *o)
{
	struct pollfd q;
	int t = 0;

	q.fd = fd;
	q.events = POLLIN;
	if (poll(&q, 1, 0) <= 0)
		return 0;
	o->n = 0;
	if (hd_recv(fd, &t, o) <= 0)
		return -1;
	return t == HD_FRMANS;
}

/* Whether every display imports dmabufs: 1 with the formats in o. */
int hd_dmabuf(sh *s, str *o)
{
	const char *hp = getenv("HIBR_HOLD");

	(void)s;
	if (!hp || !*hp || !hd_askp(hp, HD_DMAQ, 0, 0, o) || !o->p)
		return 0;
	if (o->p[0] != '1' || o->n < 3)
		return 0;
	memmove(o->p, o->p + 2, o->n - 2);
	o->n -= 2;
	o->p[o->n] = 0;
	return 1;
}

/* An input route's line, on a producer's own connection to the server. */
int hd_input(int fd, const char *line)
{
	return fd >= 0 && hd_send(fd, HD_INPUT, line, strlen(line));
}

/* A connection of an app's own for its pictures (ADR 0050), or -1. */
int hd_appconn(sh *s)
{
	const char *hp = getenv("HIBR_HOLD");
	int fd;

	(void)s;
	if (!hp || !*hp)
		return -1;
	fd = hd_dial(hp);
	if (fd < 0)
		return -1;
	if (!hd_send(fd, HD_APPOPEN, "", 0)) {
		close(fd);
		return -1;
	}
	return fd;
}

/* One memfd frame on an app's own connection. */
int hd_appframe(int fd, const unsigned char *h, int mfd)
{
	return fd >= 0 && hd_sendfd(fd, HD_FRAME, (const char *)h, BF_HDR, mfd);
}

/* The desktop's line about its apps' pictures, on its frames connection. */
int hd_appline(int fd, const char *line)
{
	return fd >= 0 && hd_send(fd, HD_APPCTL, line, strlen(line));
}

static const hf_api hd_hfapi = { hd_frame, hd_status, hd_hudq, hd_open3,
				 hd_frame3, hd_answer, hd_dmabuf, hd_input,
				 hd_appconn, hd_appframe, hd_appline };

/* Every app's pictures in a session, `pid slots frames refused bytes
   early` a line: hold apps [name]. */
int hd_appsv(sh *s, int ac, char **av)
{
	str path, r;
	int ok;

	s_init(&path);
	if (!hd_which(ac > 2 ? av[2] : 0, &path)) {
		s_free(&path);
		return 2;
	}
	s_init(&r);
	ok = hd_ask(path.p, HD_APPLIST, &r);
	s_free(&path);
	if (!ok) {
		s_free(&r);
		return HIBR_FAIL;
	}
	hd_ret(s, r.p ? r.p : "");
	s_free(&r);
	return HIBR_OK;
}

/* Whether a session's server keeps an edit of a whole picture in place of
   the edits before it, "yes": hold frames [name]. Fails against a server
   too old to say, which keeps them all. */
int hd_frames(sh *s, int ac, char **av)
{
	str path, r;
	int ok;

	s_init(&path);
	if (!hd_which(ac > 2 ? av[2] : 0, &path)) {
		s_free(&path);
		return 2;
	}
	s_init(&r);
	ok = hd_ask(path.p, HD_FRAMES, &r);
	s_free(&path);
	if (!ok) {
		s_free(&r);
		return HIBR_FAIL;
	}
	hd_ret(s, r.p ? r.p : "");
	s_free(&r);
	return HIBR_OK;
}

/* Send every display of a session this many colours whatever it said, or
   auto (0) for what each said: hold colours [name] N (Gitea #353). */
int hd_colours(sh *s, int ac, char **av)
{
	str path, r;
	const char *m = ac > 3 ? av[3] : ac > 2 ? av[2] : "";
	int v, ok;

	v = !strcmp(m, "auto") ? 0 : atoi(m);
	if (!*m || (v != 0 && v != 24 && v != 256 && v != 16 && v != 8)) {
		lg(HIBR_LERR, "usage: hold colours [session] auto|24|256|16|8");
		return 2;
	}
	s_init(&path);
	if (!hd_which(ac > 3 ? av[2] : 0, &path)) {
		s_free(&path);
		return 2;
	}
	s_init(&r);
	ok = hd_askp(path.p, HD_COLOURS, (const char *)&v, sizeof v, &r);
	s_free(&path);
	s_free(&r);
	return ok ? HIBR_OK : HIBR_FAIL;
}

/* What each display has been sent since it attached, name, bytes and
   frames a line (Gitea #353). A server too old to answer fails quietly. */
int hd_statlist(sh *s, int ac, char **av)
{
	str path, r;
	int ok, cp = ac > 2 && !strcmp(av[2], "-c");

	s_init(&path);
	if (!hd_which(ac > 2 + cp ? av[2 + cp] : 0, &path)) {
		s_free(&path);
		return 2;
	}
	s_init(&r);
	ok = cp ? hd_askp(path.p, HD_STATS, "c", 1, &r) : hd_ask(path.p, HD_STATS, &r);
	s_free(&path);
	if (!ok) {
		s_free(&r);
		return HIBR_FAIL;
	}
	hd_ret(s, r.p ? r.p : "");
	s_free(&r);
	return HIBR_OK;
}

/* How far this session's origin has been normalised since the server
   started, as "row col".

   A program drawing on a union needs this because a display put above
   or to the left of the others moves *every* display, the program's
   own content included -- and nothing the program can read tells it
   apart from an ordinary rearrangement. Asking where the primary is
   cannot: switching which display is primary moves that answer by a
   whole display's width with nothing having moved at all, which is
   exactly what made the desktop slide every window 80 columns sideways
   the first time this was inferred rather than asked. Asking how far
   one client moved cannot either: the client being *dragged* is the
   one that moved for a different reason (Gitea #257). */
int hd_shift(sh *s, int ac, char **av)
{
	str path, r;
	int ok;

	s_init(&path);
	if (!hd_which(ac > 2 ? av[2] : 0, &path)) {
		s_free(&path);
		return 2;
	}
	s_init(&r);
	ok = hd_ask(path.p, HD_SHIFT, &r);
	s_free(&path);
	if (!ok) {
		s_free(&r);
		lg(HIBR_LERR, "hold: no such session");
		return HIBR_FAIL;
	}
	hd_ret(s, r.p ? r.p : "0 0");
	s_free(&r);
	return HIBR_OK;
}

/* Turn a request-with-a-name's own reply into a builtin's status: the
   session answers "ok" or names the problem, and hd_askp itself failing
   means it never answered at all. */
int hd_okreply(int ok, str *r)
{
	if (ok && r->p && !strcmp(r->p, "ok"))
		return HIBR_OK;
	lg(HIBR_LERR, "hold: %s", r->p && *r->p ? r->p : "no such session");
	return HIBR_FAIL;
}

/* Where a named display was when it last went, as "row col rows cols
   primary", or nothing and status 1: none remembered, one by that name is
   attached, or a server from before 0.99.256 that does not know to say
   (Gitea #297). Quiet either way, since nothing is not a fault here. */
int hd_slot(sh *s, int ac, char **av)
{
	str path, r;
	int ok, ret;

	if (ac < 4) {
		lg(HIBR_LERR, "usage: hold slot session display");
		return 2;
	}
	s_init(&path);
	if (!hd_which(av[2], &path)) {
		s_free(&path);
		return 2;
	}
	s_init(&r);
	ok = hd_askp(path.p, HD_SLOT, av[3], strlen(av[3]), &r);
	s_free(&path);
	ret = ok && r.n ? HIBR_OK : HIBR_FAIL;
	hd_ret(s, ret == HIBR_OK ? r.p : "");
	s_free(&r);
	return ret;
}

/* Reposition a named display, relative to where the primary display is. */
int hd_move(sh *s, int ac, char **av)
{
	str path, req, r;
	int ok, ret;

	(void)s;
	if (ac < 6) {
		lg(HIBR_LERR, "usage: hold move session display row col");
		return 2;
	}
	s_init(&path);
	if (!hd_which(av[2], &path)) {
		s_free(&path);
		return 2;
	}
	s_init(&req);
	s_cat(&req, av[3]);
	s_ch(&req, ' ');
	s_cat(&req, av[4]);
	s_ch(&req, ' ');
	s_cat(&req, av[5]);
	s_init(&r);
	ok = hd_askp(path.p, HD_MOVE, req.p, req.n, &r);
	s_free(&path);
	s_free(&req);
	ret = hd_okreply(ok, &r);
	s_free(&r);
	return ret;
}

/* Detach a named display, server-side -- "switch it off" from the panel. */
int hd_drop(sh *s, int ac, char **av)
{
	str path, r;
	int ok, ret;

	(void)s;
	if (ac < 4) {
		lg(HIBR_LERR, "usage: hold drop session display");
		return 2;
	}
	s_init(&path);
	if (!hd_which(av[2], &path)) {
		s_free(&path);
		return 2;
	}
	s_init(&r);
	ok = hd_askp(path.p, HD_DROP, av[3], strlen(av[3]), &r);
	s_free(&path);
	ret = hd_okreply(ok, &r);
	s_free(&r);
	return ret;
}

/* Make a named display the session's primary one. */
int hd_primary(sh *s, int ac, char **av)
{
	str path, r;
	int ok, ret;

	(void)s;
	if (ac < 4) {
		lg(HIBR_LERR, "usage: hold primary session display");
		return 2;
	}
	s_init(&path);
	if (!hd_which(av[2], &path)) {
		s_free(&path);
		return 2;
	}
	s_init(&r);
	ok = hd_askp(path.p, HD_PRIMARY, av[3], strlen(av[3]), &r);
	s_free(&path);
	ret = hd_okreply(ok, &r);
	s_free(&r);
	return ret;
}

/* Why an attach came back, for the script: HOLD_WHY always, and with
   renew, what the code taking over needs -- HOLD_CARRY for `hold attach
   -R` and HOLD_RENEW, the modules to load again (Gitea #491). */
void hd_why(sh *s)
{
	int rn = hd_endwhy.p && !strcmp(hd_endwhy.p, "renew");

	hibr_set(s, "HOLD_WHY", hd_endwhy.p ? hd_endwhy.p : "", 0);
	hibr_set(s, "HOLD_CARRY", rn && hd_carry.p ? hd_carry.p : "", 0);
	hibr_set(s, "HOLD_RENEW", rn && hd_carrymods.p ? hd_carrymods.p : "", 0);
}

/* The next field of a tab-separated carry, into o; the rest after it. */
const char *hd_cfield(const char *p, str *o)
{
	size_t n = strcspn(p, "\t");

	o->n = 0;
	s_add(o, p, n);
	s_ch(o, 0);
	o->n = n;
	return p[n] ? p + n + 1 : p + n;
}

/* `hold attach -R`: take over a client the server renewed, from what the
   code before this left in HOLD_CARRY -- the connection still open, where
   the display is placed and what it is called. Nothing is dialled and
   nothing attaches again: the server already has this display. */
int hd_reattach(sh *s)
{
	const char *c = hibr_get(s, "HOLD_CARRY");
	int fd, multi, row, col, r;
	str f, path, name, dname;

	if (!c || !*c) {
		lg(HIBR_LERR, "hold attach -R: nothing was carried");
		hd_endwhy.n = 0;
		s_cat(&hd_endwhy, "lost the session");
		hd_why(s);
		return 2;
	}
	s_init(&f);
	s_init(&path);
	s_init(&name);
	s_init(&dname);
	c = hd_cfield(c, &f);
	fd = atoi(f.p);
	c = hd_cfield(c, &f);
	multi = atoi(f.p);
	c = hd_cfield(c, &f);
	row = atoi(f.p);
	c = hd_cfield(c, &f);
	col = atoi(f.p);
	c = hd_cfield(c, &path);
	c = hd_cfield(c, &name);
	hd_cfield(c, &dname);
	hibr_set(s, "HOLD_CARRY", "", 0);
	if (fd < 0 || fcntl(fd, F_GETFD) < 0 || !path.n) {
		lg(HIBR_LERR, "hold attach -R: the carried connection is gone");
		hd_endwhy.n = 0;
		s_cat(&hd_endwhy, "lost the session");
		hd_why(s);
		r = 1;
	} else {
		r = hd_attach(name.p ? name.p : "", path.p, multi, row, col,
			      dname.n ? dname.p : 0,
			      HD_AT_CARRY | HD_AT_RESUME, fd);
		hd_why(s);
	}
	s_free(&f);
	s_free(&path);
	s_free(&name);
	s_free(&dname);
	return r;
}

/* Keep a program running on a terminal nobody has to stay attached to. */
int m_hold(sh *s, int ac, char **av)
{
	const char *sub = ac > 1 ? av[1] : "";
	str path;
	int r;

	if (!hd_pty) {
		lg(HIBR_LERR, "hold: no pty module");
		return HIBR_FAIL;
	}
	if (!strcmp(sub, "new"))
		return hd_new(s, ac, av);
	if (!strcmp(sub, "list"))
		return hd_list(s);
	if (!strcmp(sub, "clients"))
		return hd_clients(s, ac, av);
	if (!strcmp(sub, "gfx"))
		return hd_gfxlist(s, ac, av);
	if (!strcmp(sub, "blit"))
		return hd_blitlist(s, ac, av);
	if (!strcmp(sub, "keys"))
		return hd_keylist(s, ac, av);
	if (!strcmp(sub, "subst"))
		return hd_substcmd(s, ac, av);
	if (!strcmp(sub, "pixels"))
		return hd_pixlist(s, ac, av);
	if (!strcmp(sub, "pointers"))
		return hd_ptrlist(s, ac, av);
	if (!strcmp(sub, "locks"))
		return hd_locklist(s, ac, av);
	if (!strcmp(sub, "edits"))
		return hd_editlist(s, ac, av);
	if (!strcmp(sub, "frames"))
		return hd_frames(s, ac, av);
	if (!strcmp(sub, "descriptors"))
		return hd_fdlist(s, ac, av);
	if (!strcmp(sub, "glyphs"))
		return hd_glyphs(s, ac, av);
	if (!strcmp(sub, "apps"))
		return hd_appsv(s, ac, av);
	if (!strcmp(sub, "stats"))
		return hd_statlist(s, ac, av);
	if (!strcmp(sub, "colours"))
		return hd_colours(s, ac, av);
	if (!strcmp(sub, "shift"))
		return hd_shift(s, ac, av);
	if (!strcmp(sub, "move"))
		return hd_move(s, ac, av);
	if (!strcmp(sub, "slot"))
		return hd_slot(s, ac, av);
	if (!strcmp(sub, "drop"))
		return hd_drop(s, ac, av);
	if (!strcmp(sub, "primary"))
		return hd_primary(s, ac, av);
	s_init(&path);
	if (!strcmp(sub, "attach")) {
		int multi = 0, ai = 2, row = 0, col = 0, fl = 0;
		const char *nm, *dname = 0;

		while (ai < ac) {
			if (!strcmp(av[ai], "-m")) {
				multi = 1;
				ai++;
			} else if (!strcmp(av[ai], "-C")) {
				fl |= HD_AT_CARRY;
				ai++;
			} else if (!strcmp(av[ai], "-R")) {
				s_free(&path);
				return hd_reattach(s);
			} else if (!strcmp(av[ai], "-n") && ai + 1 < ac) {
				dname = av[ai + 1];
				ai += 2;
			} else {
				break;
			}
		}
		if (ai >= ac || !hd_path(av[ai], &path)) {
			if (ai >= ac)
				lg(HIBR_LERR, "usage: hold attach [-m] [-C] "
				   "[-n display] name [row col] | hold attach -R");
			s_free(&path);
			return 2;
		}
		nm = av[ai++];
		if (ai + 1 < ac) {
			row = atoi(av[ai]);
			col = atoi(av[ai + 1]);
		}
		r = hd_attach(nm, path.p, multi, row, col, dname, fl, -1);
		hd_why(s);
		s_free(&path);
		return r;
	}
	if (!strcmp(sub, "detach") || !strcmp(sub, "kill")) {
		if (!hd_which(ac > 2 ? av[2] : 0, &path)) {
			s_free(&path);
			return 2;
		}
		r = hd_ask(path.p, sub[0] == 'd' ? HD_DETACH : HD_KILL, 0);
		if (!r)
			lg(HIBR_LERR, "hold: %s: no such session",
			   ac > 2 ? av[2] : path.p);
		s_free(&path);
		return r ? HIBR_OK : HIBR_FAIL;
	}
	/* Take the session onto the hibr that is on disk now, without ending
	   it: the program on the pty and every attached display stay exactly
	   where they are, and what changes is the code rendering them
	   (Gitea #198). Restart Desktop cannot do this, because it re-execs
	   the desktop *inside* the server this replaces. */
	if (!strcmp(sub, "upgrade")) {
		str rep;

		if (!hd_which(ac > 2 ? av[2] : 0, &path)) {
			s_free(&path);
			return 2;
		}
		s_init(&rep);
		r = hd_ask(path.p, HD_UPGRADE, &rep);
		/* A reply is asked for so that the two refusals can be told
		   apart, and they are different things to be told: a server
		   from before this verb has no case for the request and
		   closes without answering, where a session that is not
		   there cannot be dialled at all. One is a session that has
		   to be ended once, the other is a typo. HD_INFO is the
		   probe, being the oldest question in this protocol -- and
		   the owner's own session predated the verb by a day, so
		   this is the first thing it will say to anybody. */
		if (!r) {
			if (hd_ask(path.p, HD_INFO, &rep))
				lg(HIBR_LERR,
				   "hold: %s: this session's server is older "
				   "than `hold upgrade` and cannot take "
				   "itself onto a new hibr: end this session "
				   "once and the next one can",
				   ac > 2 ? av[2] : path.p);
			else
				lg(HIBR_LERR, "hold: %s: no such session",
				   ac > 2 ? av[2] : path.p);
		}
		s_free(&rep);
		s_free(&path);
		return r ? HIBR_OK : HIBR_FAIL;
	}
	/* The other side of upgrade, run by the exec and by nothing else: a
	   session is taken back from the descriptors the exec kept open and
	   the file HIBR_HOLD_RESUME names. It never returns. */
	if (!strcmp(sub, "resume")) {
		s_free(&path);
		return hd_resume(s);
	}
	s_free(&path);
	lg(HIBR_LERR,
	   "usage: hold new|attach|detach|list|kill|clients|gfx|keys|pixels|pointers|locks|edits|frames|descriptors|apps|stats|colours|shift|move|slot|drop|primary|upgrade ...");
	return 2;
}

int hd_ini(sh *s)
{
	hd_pty = (const py_api *)hibr_require(s, "pty", PY_API_VER);
	if (!hd_pty) {
		lg(HIBR_LERR, "hold: needs the pty module");
		return HIBR_FAIL;
	}
	hd_tm = (const tm_api *)hibr_require(s, "terminal", TM_API_VER);
	if (!hd_tm) {
		lg(HIBR_LERR, "hold: needs the term module");
		return HIBR_FAIL;
	}
	hibr_provide(s, "holdframes", HF_API_VER, (void *)&hd_hfapi);
	return hibr_provide(s, "hold", 1u, (void *)&m_hold);
}

void hd_fini(sh *s)
{
	hibr_unprovide(s, "holdframes");
	hibr_unprovide(s, "hold");
}

const hibr_bi hold_bi[] = {
	{ "hold", m_hold, "keep a program on a terminal you can detach from" },
	HIBR_BI_END
};

HIBR_MODULE_P("hold", "1.0",
	      "sessions that outlive the terminal they were started on",
	      hold_bi, hd_ini, hd_fini, "hold");
