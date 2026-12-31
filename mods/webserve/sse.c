#include "ws.h"
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include <dirent.h>
#ifdef __linux__
#include <sys/inotify.h>
#endif
#ifndef MSG_NOSIGNAL
#define MSG_NOSIGNAL 0
#endif

char *ws_edir;
long ws_srvpid, ws_testms = -1;
ws_req *ws_curq;
ws_sess *ws_cure;

/* A path in the events folder. */
void ws_epath(str *o, const char *leaf)
{
	s_init(o);
	s_fmt(o, "%s/%s", ws_edir, leaf);
}

/* Take the events folder's lock: its descriptor, or -1. */
int ws_elock(void)
{
	str p;
	int fd;

	ws_epath(&p, "lock");
	fd = open(p.p, O_RDWR | O_CREAT | O_CLOEXEC, 0600);
	s_free(&p);
	if (fd < 0)
		return -1;
	if (flock(fd, LOCK_EX) < 0) {
		close(fd);
		return -1;
	}
	return fd;
}

/* The number written in the folder's epoch file, 0 when there is none. */
long ws_epoch(void)
{
	str p, t;
	long v = 0;

	ws_epath(&p, "epoch");
	s_init(&t);
	if (hibr_slurp(p.p, &t) == HIBR_OK && t.p)
		v = atol(t.p);
	s_free(&t);
	s_free(&p);
	return v;
}

/* webserve events DIR: where events are kept and streams counted, a folder of this user's (0700). */
int ws_events(int ac, char **av)
{
	struct stat st;
	str p;

	if (ac != 3) {
		lg(HIBR_LERR, "usage: webserve events DIR");
		return 2;
	}
	if (mkdir(av[2], 0700) < 0 && errno != EEXIST) {
		lg(HIBR_LERR, "webserve events: %s: %s", av[2], strerror(errno));
		return HIBR_FAIL;
	}
	if (stat(av[2], &st) < 0 || !S_ISDIR(st.st_mode) ||
	    st.st_uid != geteuid() || (st.st_mode & 077)) {
		lg(HIBR_LERR, "webserve events: %s must be a folder of this user's that nobody else may read (0700)",
		   av[2]);
		return HIBR_FAIL;
	}
	ws_keep(&ws_edir, av[2]);
	ws_srvpid = (long)getpid();
	ws_epath(&p, "streams");
	if (mkdir(p.p, 0700) < 0 && errno != EEXIST) {
		lg(HIBR_LERR, "webserve events: %s: %s", p.p, strerror(errno));
		s_free(&p);
		return HIBR_FAIL;
	}
	s_free(&p);
	return HIBR_OK;
}

/* Put text in an event's record: a backslash, a tab and a newline escaped, so a record is one line. */
void ws_eesc(str *o, const char *t)
{
	for (; *t; t++) {
		if (*t == '\\')
			s_cat(o, "\\\\");
		else if (*t == '\n')
			s_cat(o, "\\n");
		else if (*t == '\t')
			s_cat(o, "\\t");
		else if (*t != '\r')
			s_ch(o, *t);
	}
}

/* A log's generation, from its first line: a turnover starts the next, so an id names one log however its inode is reused. 0 when it has none. */
long ws_egen(int fd)
{
	char b[HIBR_IOCH];
	ssize_t r;

	r = pread(fd, b, sizeof b - 1, 0);
	if (r < 2 || b[0] != '#')
		return 0;
	b[r] = 0;
	return atol(b + 1);
}

/* Open the log to append to, starting a new one -- the next generation -- when there is none or it has passed its bound: the descriptor, or -1. A new log is written with its generation and then renamed into place, so no reader sees one without it. Called under the folder's lock. */
int ws_eappend(void)
{
	str p, old, hd, nw;
	struct stat st;
	long g = 0;
	int fd, of;

	ws_epath(&p, "log");
	ws_epath(&old, "log.old");
	fd = open(p.p, O_RDWR | O_APPEND | O_CLOEXEC);
	if (fd >= 0 && fstat(fd, &st) == 0 && st.st_size >= ws_lim[WS_LEVLOG]) {
		g = ws_egen(fd) + 1;
		close(fd);
		fd = -1;
		if (rename(p.p, old.p) < 0) {
			lg(HIBR_LERR, "webserve event: the log could not be turned over: %s", strerror(errno));
			s_free(&p);
			s_free(&old);
			return -1;
		}
		lg(HIBR_LDBG, "webserve event: the log turned over at %ld bytes, to generation %ld", (long)st.st_size, g);
	}
	if (fd < 0) {
		if (!g) {
			of = open(old.p, O_RDONLY | O_CLOEXEC);
			g = (of >= 0 ? ws_egen(of) : 0) + 1;
			if (of >= 0)
				close(of);
		}
		ws_epath(&nw, "log.new");
		fd = open(nw.p, O_RDWR | O_APPEND | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
		s_init(&hd);
		s_fmt(&hd, "#%ld\n", g);
		if (fd >= 0 && (hibr_wrall(fd, hd.p, hd.n) < 0 || rename(nw.p, p.p) < 0)) {
			close(fd);
			unlink(nw.p);
			fd = -1;
		}
		s_free(&hd);
		s_free(&nw);
	}
	if (fd < 0)
		lg(HIBR_LERR, "webserve event: %s: %s", p.p, strerror(errno));
	s_free(&p);
	s_free(&old);
	return fd;
}

/* webserve event NAME DATA [-g GROUP] [-u USER]: append it to the log every open stream follows; its id is bound and said. */
int ws_event(sh *s, int ac, char **av)
{
	const char *grp = "", *usr = "";
	str rec, id;
	struct stat st;
	int i, lk, fd, r = HIBR_OK;

	if (ac < 4) {
		lg(HIBR_LERR, "usage: webserve event NAME DATA [-g GROUP] [-u USER]");
		return 2;
	}
	for (i = 4; i < ac; i++) {
		if (!strcmp(av[i], "-g") && i + 1 < ac)
			grp = av[++i];
		else if (!strcmp(av[i], "-u") && i + 1 < ac)
			usr = av[++i];
		else {
			lg(HIBR_LERR, "webserve event: %s is not an option here", av[i]);
			return 2;
		}
	}
	if (!ws_edir) {
		lg(HIBR_LERR, "webserve event: no events folder: webserve events DIR first");
		return HIBR_FAIL;
	}
	if (!*av[2] || av[2][0] == '#' || strpbrk(av[2], " \t\r\n:") || strpbrk(grp, "\t\r\n") ||
	    strpbrk(usr, "\t\r\n")) {
		lg(HIBR_LERR, "webserve event: a name is one word with no colon, and a group or user one line");
		return 2;
	}
	lk = ws_elock();
	if (lk < 0) {
		lg(HIBR_LERR, "webserve event: the events folder cannot be locked: %s", strerror(errno));
		return HIBR_FAIL;
	}
	fd = ws_eappend();
	s_init(&rec);
	s_init(&id);
	s_cat(&rec, av[2]);
	s_ch(&rec, '\t');
	s_cat(&rec, grp);
	s_ch(&rec, '\t');
	s_cat(&rec, usr);
	s_ch(&rec, '\t');
	ws_eesc(&rec, av[3]);
	s_ch(&rec, '\n');
	if (fd < 0 || fstat(fd, &st) < 0 || hibr_wrall(fd, rec.p, rec.n) < 0) {
		if (fd >= 0)
			lg(HIBR_LERR, "webserve event: the log: %s", strerror(errno));
		r = HIBR_FAIL;
	} else
		s_fmt(&id, "%ld.%ld", ws_egen(fd), (long)st.st_size + (long)rec.n);
	if (fd >= 0)
		close(fd);
	close(lk);
	if (r == HIBR_OK) {
		hibr_ret(s, id.p);
		if (!s->bind)
			printf("%s\n", id.p);
	}
	s_free(&id);
	s_free(&rec);
	return r;
}

/* webserve streams end: every open stream ends, so the pages reconnect -- what a restarted app calls before listen. */
int ws_streams(int ac, char **av)
{
	str p, v;
	int lk, i, r = HIBR_OK;

	if (ac != 3 || strcmp(av[2], "end")) {
		lg(HIBR_LERR, "usage: webserve streams end");
		return 2;
	}
	if (!ws_edir) {
		lg(HIBR_LERR, "webserve streams: no events folder: webserve events DIR first");
		return HIBR_FAIL;
	}
	lk = ws_elock();
	if (lk < 0)
		return HIBR_FAIL;
	ws_epath(&p, "epoch");
	s_init(&v);
	s_fmt(&v, "%ld\n", ws_epoch() + 1);
	i = open(p.p, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
	if (i < 0 || hibr_wrall(i, v.p, v.n) < 0) {
		lg(HIBR_LERR, "webserve streams: %s: %s", p.p, strerror(errno));
		r = HIBR_FAIL;
	}
	if (i >= 0)
		close(i);
	close(lk);
	s_free(&v);
	s_free(&p);
	return r;
}

/* Count the open streams, all and this session's, taking away the marks of any that ended without saying so. */
void ws_scount(const char *sid, long *all, long *mine)
{
	str d, f;
	DIR *dp;
	struct dirent *de;
	int fd;
	size_t n = strlen(sid);

	*all = *mine = 0;
	ws_epath(&d, "streams");
	dp = opendir(d.p);
	while (dp && (de = readdir(dp))) {
		if (de->d_name[0] == '.')
			continue;
		s_init(&f);
		s_fmt(&f, "%s/%s", d.p, de->d_name);
		fd = open(f.p, O_RDONLY | O_CLOEXEC);
		if (fd >= 0 && flock(fd, LOCK_SH | LOCK_NB) == 0) {
			lg(HIBR_LDBG, "webserve: a stream's mark outlived it: %s", de->d_name);
			unlink(f.p);
		} else if (fd >= 0) {
			(*all)++;
			if (!strncmp(de->d_name, sid, n) && de->d_name[n] == '.')
				(*mine)++;
		}
		if (fd >= 0)
			close(fd);
		s_free(&f);
	}
	if (dp)
		closedir(dp);
	s_free(&d);
}

/* Write all of a piece to the reader, waiting for it no longer than the slow-reader bound: 0, or -1 when it is gone or too slow. */
int ws_sput(const char *p, size_t n)
{
	long end = ws_ms() + ws_lim[WS_LSLOW];
	struct pollfd pf;
	ssize_t w;
	long left;

	while (n) {
		w = send(ws_out, p, n, MSG_NOSIGNAL | MSG_DONTWAIT);
		if (w > 0) {
			p += w;
			n -= (size_t)w;
			continue;
		}
		if (w < 0 && errno == EINTR)
			continue;
		if (w < 0 && errno == ENOTSOCK) {
			if (hibr_wrall(ws_out, p, n) < 0)
				return -1;
			return 0;
		}
		if (w < 0 && errno != EAGAIN && errno != EWOULDBLOCK)
			return -1;
		left = end - ws_ms();
		if (left <= 0) {
			lg(HIBR_LWRN, "webserve: a stream's reader took more than %ld ms, dropped", ws_lim[WS_LSLOW]);
			return -1;
		}
		pf.fd = ws_out;
		pf.events = POLLOUT;
		poll(&pf, 1, (int)left);
	}
	return 0;
}

/* Undo ws_eesc in place. */
void ws_eunesc(char *t)
{
	char *o = t;

	for (; *t; t++) {
		if (*t == '\\' && t[1]) {
			t++;
			*o++ = *t == 'n' ? '\n' : *t == 't' ? '\t' : *t;
		} else
			*o++ = *t;
	}
	*o = 0;
}

/* Whether a record's group and user let this session see it. */
int ws_eseen(const char *grp, const char *usr)
{
	size_t i;

	if (*usr && (!ws_cure || !ws_cure->user || strcmp(usr, ws_cure->user)))
		return 0;
	if (!*grp)
		return 1;
	if (!ws_cure)
		return 0;
	for (i = 0; i < ws_cure->groups.n; i++)
		if (!strcmp(ws_cure->groups.p[i], grp))
			return 1;
	return 0;
}

/* One record, a line of the log ending at end, sent as an event when names and the session allow it: 0, or -1 when the reader went. */
int ws_erec(char *line, long gen, long end, vec *names)
{
	char *f[4], *nl;
	int i, keep;
	size_t k;
	str o;

	if (line[0] == '#')
		return 0;
	f[0] = line;
	for (i = 1; i < 4; i++) {
		f[i] = f[i - 1] ? strchr(f[i - 1], '\t') : 0;
		if (f[i])
			*f[i]++ = 0;
	}
	if (!f[3])
		return 0;
	keep = !names->n;
	for (k = 0; k < names->n; k++)
		if (!strcmp(names->p[k], f[0]))
			keep = 1;
	if (!keep || !ws_eseen(f[1], f[2]))
		return 0;
	ws_eunesc(f[3]);
	s_init(&o);
	s_fmt(&o, "id: %ld.%ld\nevent: %s\n", gen, end, f[0]);
	for (line = f[3];; line = nl + 1) {
		nl = strchr(line, '\n');
		s_cat(&o, "data: ");
		if (nl)
			s_add(&o, line, (size_t)(nl - line));
		else
			s_cat(&o, line);
		s_ch(&o, '\n');
		if (!nl)
			break;
	}
	s_ch(&o, '\n');
	i = ws_sput(o.p, o.n);
	s_free(&o);
	return i;
}

/* Send the whole records of fd from *off on, moving *off past each; a record still being written waits for the next call. */
int ws_esend(int fd, long gen, long *off, vec *names)
{
	char b[HIBR_IOCH];
	ssize_t r;
	str part, line;
	char *nl;
	size_t at = 0, len;

	if (lseek(fd, *off, SEEK_SET) < 0)
		return 0;
	s_init(&part);
	while ((r = read(fd, b, sizeof b)) > 0)
		s_add(&part, b, (size_t)r);
	if (ws_testms < 0)
		ws_testms = getenv("HIBR_WSTESTMS") ? atol(getenv("HIBR_WSTESTMS")) : 0;
	if (ws_testms > 0 && part.n) {
		lg(HIBR_LDBG, "webserve: HIBR_WSTESTMS holds a read batch %ld ms before it is sent", ws_testms);
		usleep((useconds_t)ws_testms * 1000);
	}
	while (part.p && at < part.n && (nl = memchr(part.p + at, '\n', part.n - at))) {
		len = (size_t)(nl - (part.p + at));
		s_init(&line);
		s_add(&line, part.p + at, len);
		*off += (long)len + 1;
		r = ws_erec(line.p, gen, *off, names);
		s_free(&line);
		if (r < 0) {
			s_free(&part);
			return -1;
		}
		at += len + 1;
	}
	s_free(&part);
	return 0;
}

/* Whether the session the stream was opened under is still one: not logged out, not idle or old past its limits. */
int ws_salive(void)
{
	struct stat st;
	long now = (long)time(0);

	if (!ws_cure)
		return 1;
	if (!ws_cure->file || stat(ws_cure->file, &st) < 0)
		return 0;
	return now - (long)st.st_mtime <= ws_lim[4] && now - ws_cure->made <= ws_lim[5];
}

/* Open a log by its leaf: the descriptor, or -1, with its generation and size. */
int ws_eopen(const char *leaf, long *gen, long *size)
{
	str p;
	struct stat st;
	int fd;

	ws_epath(&p, leaf);
	fd = open(p.p, O_RDONLY | O_CLOEXEC);
	s_free(&p);
	if (fd < 0)
		return -1;
	if (fstat(fd, &st) < 0) {
		close(fd);
		return -1;
	}
	*gen = ws_egen(fd);
	*size = (long)st.st_size;
	return fd;
}

/* The log a stream follows: which, how far it has read, and what it may send. */
typedef struct ws_flw ws_flw;
struct ws_flw {
	int fd;
	long gen, off;
	vec *names;
};

/* Read on to the end of what the log holds, across a turnover: 0, or -1 when the reader went. A gap the old log cannot cover is a reset. */
int ws_follow(ws_flw *w)
{
	long ng, ns, og, os, oo;
	int nf, of, r;

	if (w->fd >= 0 && ws_esend(w->fd, w->gen, &w->off, w->names) < 0)
		return -1;
	nf = ws_eopen("log", &ng, &ns);
	if (nf < 0 || ng == w->gen) {
		if (nf >= 0 && w->fd < 0) {
			w->fd = nf;
			return ws_follow(w);
		}
		if (nf >= 0)
			close(nf);
		return 0;
	}
	r = 0;
	if (w->fd >= 0 && ws_esend(w->fd, w->gen, &w->off, w->names) < 0) {
		close(nf);
		return -1;
	}
	if (w->fd >= 0 && ng > w->gen + 1) {
		of = ws_eopen("log.old", &og, &os);
		oo = 0;
		if (of >= 0 && og == w->gen + 1)
			r = ws_esend(of, og, &oo, w->names);
		else {
			lg(HIBR_LINF, "webserve: a stream fell more than a log behind; it is told to start again");
			r = ws_sput("event: reset\ndata: \n\n", strlen("event: reset\ndata: \n\n"));
		}
		if (of >= 0)
			close(of);
	}
	if (w->fd >= 0)
		close(w->fd);
	w->fd = nf;
	w->gen = ng;
	w->off = 0;
	if (r < 0)
		return -1;
	return ws_esend(w->fd, w->gen, &w->off, w->names);
}

/* Where a stream coming back with Last-Event-ID starts: in the log or the one before, or 1 for a reset from the end. */
int ws_resume(ws_flw *w, const char *lid)
{
	long g, o, cg, cs, og, os;
	char *dot;
	int cf, of;

	cf = ws_eopen("log", &cg, &cs);
	w->fd = cf;
	w->gen = cf >= 0 ? cg : 0;
	w->off = cf >= 0 ? cs : 0;
	if (!lid || !*lid)
		return 0;
	g = strtol(lid, &dot, 10);
	o = *dot == '.' ? strtol(dot + 1, &dot, 10) : -1;
	if (*dot || o < 0)
		return 1;
	if (cf >= 0 && g == cg && o <= cs) {
		w->off = o;
		return 0;
	}
	if (cf >= 0 && g == cg - 1) {
		of = ws_eopen("log.old", &og, &os);
		if (of >= 0 && og == g && o <= os) {
			close(cf);
			w->fd = of;
			w->gen = og;
			w->off = o;
			return 0;
		}
		if (of >= 0)
			close(of);
	}
	lg(HIBR_LINF, "webserve: a stream came back from an event no longer kept; it is told to start again");
	return 1;
}

/* Take a stream's place: the events folder locked, the streams counted for KEY (the session's, else the app's, else "open"), and this one's mark made and held. The lock's descriptor, for the caller to close; -1 when it failed, -2 when it was refused; both answered. */
int ws_sslot(sh *s, const char *verb, const char *key, str *mark, int *mk, long *ep)
{
	const char *sid;
	long all, mine;
	int lk;

	*mk = -1;
	if (!ws_curq || ws_sent) {
		lg(HIBR_LERR, "webserve %s: only a route's function answers with a stream, once", verb);
		return -1;
	}
	if (!ws_edir) {
		lg(HIBR_LERR, "webserve %s: no events folder: webserve events DIR first", verb);
		ws_fail(s, 500, "no events here", 0);
		return -1;
	}
	sid = ws_cure && ws_cure->file ? strrchr(ws_cure->file, '/') : 0;
	sid = sid ? sid + 1 : key ? key : "open";
	lk = ws_elock();
	if (lk < 0) {
		ws_fail(s, 503, "the events folder cannot be locked", 0);
		return -1;
	}
	ws_scount(sid, &all, &mine);
	if (all >= ws_lim[WS_LSTREAMS] || mine >= ws_lim[WS_LSESSSTREAMS]) {
		close(lk);
		lg(HIBR_LINF, "webserve: a stream refused, %ld open in all and %ld for %s", all, mine, sid);
		ws_fail(s, all >= ws_lim[WS_LSTREAMS] ? 503 : 429, "too many streams are open", 0);
		return -2;
	}
	ws_epath(mark, "streams");
	s_fmt(mark, "/%s.%ld", sid, (long)getpid());
	*mk = open(mark->p, O_RDWR | O_CREAT | O_CLOEXEC, 0600);
	if (*mk >= 0)
		flock(*mk, LOCK_EX);
	*ep = ws_epoch();
	return lk;
}

/* Send a stream's head, with the route's own headers and a reset event when asked: whether the reader is already gone, or the request was a HEAD. */
int ws_shead(const char *extra, int reset)
{
	str hd;
	int gone;
#ifdef SO_NOSIGPIPE
	int one = 1;
#endif

	fflush(stdout);
	ws_sent = 1;
	ws_shut = 1;
	s_init(&hd);
	s_cat(&hd, "HTTP/1.1 200 OK\r\n"
		   "Content-Type: text/event-stream; charset=utf-8\r\n"
		   "Cache-Control: no-store\r\n"
		   "X-Accel-Buffering: no\r\n"
		   "X-Content-Type-Options: nosniff\r\n"
		   "Connection: close\r\n");
	if (extra)
		s_cat(&hd, extra);
	s_cat(&hd, "\r\n");
	if (!ws_head) {
		s_fmt(&hd, "retry: %ld\n\n", (long)WS_RETRYMS);
		if (reset)
			s_cat(&hd, "event: reset\ndata: \n\n");
	}
#ifdef SO_NOSIGPIPE
	setsockopt(ws_out, SOL_SOCKET, SO_NOSIGPIPE, &one, sizeof one);
#endif
	gone = ws_sput(hd.p, hd.n) < 0 || ws_head;
	s_free(&hd);
	return gone;
}

/* Whether a stream has to end now: told to by webserve streams end, its session over (said first with an expired event), or the server that opened it gone. */
int ws_sover(long ep)
{
	if (ws_epoch() != ep) {
		lg(HIBR_LINF, "webserve: the streams were told to end; this one goes");
		return 1;
	}
	if (!ws_salive()) {
		lg(HIBR_LINF, "webserve: a stream's session ended, and so does the stream");
		ws_sput("event: expired\ndata: \n\n", strlen("event: expired\ndata: \n\n"));
		return 1;
	}
	if (ws_srvpid && kill((pid_t)ws_srvpid, 0) < 0 && errno == ESRCH) {
		lg(HIBR_LINF, "webserve: the server that opened this stream has gone; so does the stream");
		return 1;
	}
	return 0;
}

int ws_omk = -1, ws_oopen, ws_ogone;
long ws_oep, ws_olast;
str ws_omark;

/* Whether a stream key may name a mark file: letters, digits, dash and underscore, up to 64 -- no dot, which ends a mark's key. */
int ws_keyok(const char *k)
{
	const char *p;

	if (!*k || strlen(k) > 64)
		return 0;
	for (p = k; *p; p++)
		if (!(isalnum((unsigned char)*p) || *p == '-' || *p == '_'))
			return 0;
	return 1;
}

/* webserve open [-H header]... [-k KEY]: answer the route's request with a stream its function feeds with webserve send. */
int ws_open(sh *s, int ac, char **av)
{
	str ex, kk;
	const char *key = 0;
	int i, lk;

	s_init(&ex);
	s_init(&kk);
	for (i = 2; i < ac; i += 2) {
		if (i + 1 >= ac || (strcmp(av[i], "-H") && strcmp(av[i], "-k"))) {
			lg(HIBR_LERR, "usage: webserve open [-H header]... [-k KEY]");
			s_free(&ex);
			return 2;
		}
		if (!strcmp(av[i], "-k")) {
			if (!ws_keyok(av[i + 1])) {
				lg(HIBR_LERR, "webserve open: a key is letters, digits, '-' and '_', up to 64: %s", av[i + 1]);
				s_free(&ex);
				s_free(&kk);
				return 2;
			}
			s_free(&kk);
			s_init(&kk);
			s_fmt(&kk, "k-%s", av[i + 1]);
			key = kk.p;
		} else if (ws_hadd(&ex, av[i + 1], 1) < 0) {
			s_free(&ex);
			s_free(&kk);
			return 2;
		}
	}
	s_init(&ws_omark);
	lk = ws_sslot(s, "open", key, &ws_omark, &ws_omk, &ws_oep);
	s_free(&kk);
	if (lk < 0) {
		s_free(&ex);
		s_free(&ws_omark);
		return HIBR_FAIL;
	}
	close(lk);
	ws_oopen = 1;
	ws_ogone = ws_shead(ex.p, 0);
	ws_olast = ws_ms();
	s_free(&ex);
	lg(HIBR_LDBG, "webserve: a stream opened for the app to feed%s", ws_ogone ? ", and is over already" : "");
	return ws_ogone ? HIBR_FAIL : HIBR_OK;
}

/* Let go of the stream a function fed, once its request is answered. */
void ws_oclose(void)
{
	if (!ws_oopen)
		return;
	if (ws_omk >= 0) {
		unlink(ws_omark.p);
		close(ws_omk);
	}
	s_free(&ws_omark);
	ws_omk = -1;
	ws_oopen = ws_ogone = 0;
}

/* Whether a field's value may be sent: no line break, which would start another field. */
int ws_fieldok(const char *p)
{
	return !strpbrk(p, "\r\n");
}

/* webserve send [-i ID] [-e NAME] DATA: one event on the stream this function opened: 0, or 1 once the stream is over. */
int ws_ssend(int ac, char **av)
{
	const char *id = 0, *nm = 0, *d, *e;
	str o;
	int i;

	for (i = 2; i + 1 < ac && av[i][0] == '-'; i += 2) {
		if (!strcmp(av[i], "-i"))
			id = av[i + 1];
		else if (!strcmp(av[i], "-e"))
			nm = av[i + 1];
		else
			break;
	}
	if (i + 1 != ac) {
		lg(HIBR_LERR, "usage: webserve send [-i ID] [-e NAME] DATA");
		return 2;
	}
	if ((id && !ws_fieldok(id)) || (nm && (!*nm || strpbrk(nm, " \t\r\n")))) {
		lg(HIBR_LERR, "webserve send: an id holds no line break, and a name is one word");
		return 2;
	}
	if (!ws_oopen) {
		lg(HIBR_LERR, "webserve send: no stream is open: webserve open first, in the route's function");
		return 2;
	}
	if (ws_ogone || ws_head || ws_sover(ws_oep)) {
		ws_ogone = 1;
		return HIBR_FAIL;
	}
	s_init(&o);
	if (id)
		s_fmt(&o, "id: %s\n", id);
	if (nm)
		s_fmt(&o, "event: %s\n", nm);
	for (d = av[i];; d = e + (e[0] == '\r' && e[1] == '\n' ? 2 : 1)) {
		e = d + strcspn(d, "\r\n");
		s_cat(&o, "data: ");
		s_add(&o, d, (size_t)(e - d));
		s_ch(&o, '\n');
		if (!*e)
			break;
	}
	s_ch(&o, '\n');
	if (ws_sput(o.p, o.n) < 0)
		ws_ogone = 1;
	else
		ws_olast = ws_ms();
	s_free(&o);
	return ws_ogone ? HIBR_FAIL : HIBR_OK;
}

/* webserve wait SECONDS [-f FD]: wait on the stream this function opened, sending a beat when one is due: 0 when the time is up or FD can be read, 1 once the stream is over. */
int ws_swait(int ac, char **av)
{
	struct pollfd pf[2];
	long end, now, left, beat;
	char *x;
	int fd = -1, pr, n;
	char b[HIBR_IOCH];
	ssize_t got;

	if ((ac != 3 && ac != 5) || (ac == 5 && strcmp(av[3], "-f"))) {
		lg(HIBR_LERR, "usage: webserve wait SECONDS [-f FD]");
		return 2;
	}
	end = strtol(av[2], &x, 10);
	if (*x || end < 0) {
		lg(HIBR_LERR, "webserve wait: %s is not a number of seconds", av[2]);
		return 2;
	}
	if (ac == 5) {
		fd = (int)strtol(av[4], &x, 10);
		if (*x || fd < 0 || fcntl(fd, F_GETFD) < 0) {
			lg(HIBR_LERR, "webserve wait: %s is not an open descriptor", av[4]);
			return 2;
		}
	}
	if (!ws_oopen) {
		lg(HIBR_LERR, "webserve wait: no stream is open: webserve open first, in the route's function");
		return 2;
	}
	end = ws_ms() + end * 1000;
	beat = ws_lim[WS_LBEAT] * 1000;
	while (!ws_ogone && !ws_head) {
		if (ws_sover(ws_oep)) {
			ws_ogone = 1;
			break;
		}
		now = ws_ms();
		if (now - ws_olast >= beat) {
			if (ws_sput(": \n\n", strlen(": \n\n")) < 0) {
				ws_ogone = 1;
				break;
			}
			ws_olast = now;
		}
		if (now >= end)
			return HIBR_OK;
		left = end - now;
		if (left > ws_olast + beat - now)
			left = ws_olast + beat - now;
		if (left > 1000)
			left = 1000;
		pf[0].fd = ws_in;
		pf[0].events = POLLIN;
		pf[1].fd = fd;
		pf[1].events = POLLIN;
		n = fd >= 0 ? 2 : 1;
		pr = poll(pf, n, (int)(left > 0 ? left : 0));
		if (pr < 0 && errno != EINTR)
			break;
		if (pr > 0 && (pf[0].revents & (POLLIN | POLLHUP | POLLERR))) {
			got = recv(ws_in, b, sizeof b, MSG_DONTWAIT);
			if (got == 0 || (got < 0 && errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR)) {
				lg(HIBR_LDBG, "webserve: a fed stream's reader went away");
				ws_ogone = 1;
				break;
			}
		}
		if (n == 2 && pr > 0 && (pf[1].revents & POLLNVAL)) {
			lg(HIBR_LERR, "webserve wait: descriptor %d was closed while it was waited on", fd);
			return 2;
		}
		if (n == 2 && pr > 0 && (pf[1].revents & (POLLIN | POLLHUP | POLLERR)))
			return HIBR_OK;
	}
	ws_ogone = 1;
	return HIBR_FAIL;
}

/* webserve stream [-e NAME]...: answer this request with an event stream that stays open, sending each event the log gets that this session may see. */
int ws_stream(sh *s, int ac, char **av)
{
	vec names = { 0, 0, 0 };
	str mark;
	ws_flw w;
	long ep, last;
	int i, lk, mk = -1, nfy = -1, gone = 0, pr, reset;
	char b[HIBR_IOCH];
	struct pollfd pf[2];
	ssize_t got;

	for (i = 2; i < ac; i++) {
		if (!strcmp(av[i], "-e") && i + 1 < ac)
			v_add(&names, av[++i]);
		else {
			lg(HIBR_LERR, "usage: webserve stream [-e NAME]...");
			v_free(&names);
			return 2;
		}
	}
	lk = ws_sslot(s, "stream", 0, &mark, &mk, &ep);
	if (lk < 0) {
		v_free(&names);
		return lk == -2 ? HIBR_OK : HIBR_FAIL;
	}
	w.names = &names;
	reset = ws_resume(&w, ws_hdr(ws_curq, "last-event-id"));
	close(lk);
	gone = ws_shead(0, reset);
#ifdef __linux__
	if (!gone)
		nfy = inotify_init1(IN_CLOEXEC | IN_NONBLOCK);
	if (!gone && nfy < 0)
		lg(HIBR_LWRN, "webserve: a stream cannot watch the events folder (%s); it looks once a second instead",
		   strerror(errno));
	if (nfy >= 0) {
		inotify_add_watch(nfy, ws_edir, IN_MODIFY | IN_CREATE | IN_MOVED_TO | IN_CLOSE_WRITE);
		if (ws_sdir && ws_cure)
			inotify_add_watch(nfy, ws_sdir, IN_DELETE | IN_MOVED_FROM);
	}
#endif
	lg(HIBR_LDBG, "webserve: a stream opened, from %ld.%ld", w.gen, w.off);
	last = ws_ms();
	while (!gone) {
		if (ws_follow(&w) < 0)
			break;
		pf[0].fd = ws_in;
		pf[0].events = POLLIN;
		pf[1].fd = nfy;
		pf[1].events = POLLIN;
		pr = poll(pf, nfy >= 0 ? 2 : 1, nfy >= 0 ? (int)(ws_lim[WS_LBEAT] * 1000) : 1000);
		if (pr < 0 && errno != EINTR)
			break;
		if (pr > 0 && (pf[0].revents & (POLLIN | POLLHUP | POLLERR))) {
			got = recv(ws_in, b, sizeof b, MSG_DONTWAIT);
			if (got == 0 || (got < 0 && errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR)) {
				lg(HIBR_LDBG, "webserve: a stream's reader went away");
				break;
			}
		}
		if (nfy >= 0 && pr > 0 && (pf[1].revents & POLLIN))
			while (read(nfy, b, sizeof b) > 0)
				;
		if (ws_sover(ep))
			break;
		if (ws_ms() - last >= ws_lim[WS_LBEAT] * 1000) {
			if (ws_sput(": \n\n", strlen(": \n\n")) < 0)
				break;
			last = ws_ms();
		}
	}
	if (nfy >= 0)
		close(nfy);
	if (w.fd >= 0)
		close(w.fd);
	if (mk >= 0) {
		unlink(mark.p);
		close(mk);
	}
	s_free(&mark);
	v_free(&names);
	return HIBR_OK;
}
