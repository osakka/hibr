#include "ws.h"
#include "../sha256.h"
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

/* A name as the directory most likely compares it: blanks at either end dropped and ASCII letters lowered, so Greta and greta are one count (Gitea #694). */
void ws_rname(const char *u, str *o)
{
	size_t n = strlen(u), i;

	while (n && u[n - 1] == ' ')
		n--;
	while (n && *u == ' ') {
		u++;
		n--;
	}
	for (i = 0; i < n; i++)
		s_ch(o, u[i] >= 'A' && u[i] <= 'Z' ? (char)(u[i] + 32) : u[i]);
}

/* The client's address from $REMOTE: host:port less its port, a Unix socket's uid:N whole, and one shared bucket for none. */
void ws_raddr(const char *r, str *o)
{
	const char *c = r ? strrchr(r, ':') : 0;

	if (!r || !*r || !strcmp(r, "unknown"))
		s_cat(o, "unknown");
	else if (!strncmp(r, "uid:", 4) || !c)
		s_cat(o, r);
	else
		s_add(o, r, (size_t)(c - r));
}

/* The file a count lives in: f- and the SHA-256 of its kind and key, so no name is kept in the clear. */
void ws_rfile(char kind, const char *key, str *o)
{
	str k;

	s_init(&k);
	s_ch(&k, kind);
	s_ch(&k, ':');
	s_cat(&k, key);
	s_cat(o, ws_sdir);
	s_cat(o, "/f-");
	sha256_hex((const unsigned char *)k.p, k.n, o);
	s_free(&k);
}

/* A count and when its window began: 0 and now for none, or a window that is over. */
long ws_rread(const char *path, long now, long *start)
{
	FILE *f = fopen(path, "r");
	long st = 0, n = 0;

	*start = now;
	if (!f)
		return 0;
	if (fscanf(f, "%ld %ld", &st, &n) != 2 || st > now || now - st >= ws_lim[8] || n < 0)
		n = 0, st = now;
	fclose(f);
	*start = st;
	return n;
}

/* Write a count, or take its file away at none. */
void ws_rwrite(const char *path, long start, long n)
{
	str b;
	int fd;

	if (n <= 0) {
		unlink(path);
		return;
	}
	fd = open(path, O_WRONLY | O_CREAT | O_TRUNC | O_NOFOLLOW | O_CLOEXEC, 0600);
	if (fd < 0) {
		lg(HIBR_LERR, "webserve: a login count cannot be kept: %s", strerror(errno));
		return;
	}
	s_init(&b);
	s_fmt(&b, "%ld %ld\n", start, n);
	if (write(fd, b.p, b.n) != (ssize_t)b.n)
		lg(HIBR_LERR, "webserve: a login count was not written whole");
	close(fd);
	s_free(&b);
}

/* The lock every connection's child takes around the counts, or -1. */
int ws_rlock(void)
{
	str p;
	int fd;

	s_init(&p);
	s_cat(&p, ws_sdir);
	s_cat(&p, "/.lock");
	fd = open(p.p, O_RDWR | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0600);
	s_free(&p);
	if (fd < 0)
		return -1;
	while (flock(fd, LOCK_EX) < 0)
		if (errno != EINTR) {
			close(fd);
			return -1;
		}
	return fd;
}

/* Count a login attempt before the directory is asked, under the lock, so attempts made at once cannot pass together: 0 counted, 1 refused with the seconds until it may be tried in retry. A refused attempt changes nothing. */
int ws_rtake(const char *user, const char *remote, long *retry)
{
	str nm, ad, fn, fa;
	long now = (long)time(0), sn, sa, cn, ca;
	int fd, r = 0;

	*retry = 0;
	if (!ws_sdir)
		return 0;
	s_init(&nm);
	s_init(&ad);
	s_init(&fn);
	s_init(&fa);
	ws_rname(user, &nm);
	ws_raddr(remote, &ad);
	ws_rfile('n', nm.p ? nm.p : "", &fn);
	ws_rfile('a', ad.p, &fa);
	fd = ws_rlock();
	if (fd < 0) {
		lg(HIBR_LERR, "webserve: the login counts cannot be locked, so this login is refused");
		*retry = 1;
		r = 1;
		goto out;
	}
	cn = ws_rread(fn.p, now, &sn);
	ca = ws_rread(fa.p, now, &sa);
	if (cn >= ws_lim[7] || ca >= ws_lim[9]) {
		long wn = cn >= ws_lim[7] ? sn + ws_lim[8] - now : 0;
		long wa = ca >= ws_lim[9] ? sa + ws_lim[8] - now : 0;

		*retry = wn > wa ? wn : wa;
		if (*retry < 1)
			*retry = 1;
		r = 1;
	} else {
		ws_rwrite(fn.p, sn, cn + 1);
		ws_rwrite(fa.p, sa, ca + 1);
	}
	close(fd);
out:
	s_free(&nm);
	s_free(&ad);
	s_free(&fn);
	s_free(&fa);
	return r;
}

/* After the directory answered: a success clears the name and takes its own attempt off the address, a directory that could not be asked takes it off both, a wrong password leaves both. */
void ws_rgive(const char *user, const char *remote, int how)
{
	str nm, ad, fn, fa;
	long now = (long)time(0), sn, sa, cn, ca;
	int fd;

	if (!ws_sdir || how == 1)
		return;
	s_init(&nm);
	s_init(&ad);
	s_init(&fn);
	s_init(&fa);
	ws_rname(user, &nm);
	ws_raddr(remote, &ad);
	ws_rfile('n', nm.p ? nm.p : "", &fn);
	ws_rfile('a', ad.p, &fa);
	fd = ws_rlock();
	if (fd >= 0) {
		cn = ws_rread(fn.p, now, &sn);
		ca = ws_rread(fa.p, now, &sa);
		ws_rwrite(fn.p, sn, how == 0 ? 0 : cn - 1);
		ws_rwrite(fa.p, sa, ca - 1);
		close(fd);
	}
	s_free(&nm);
	s_free(&ad);
	s_free(&fn);
	s_free(&fa);
}
