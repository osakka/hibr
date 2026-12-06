#include "ws.h"
#include "../sha256.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

/* A new token: 16 bytes from the kernel's random source, as 32 hex digits. */
int ws_token(str *o)
{
	static const char d[] = "0123456789abcdef";
	/* A token is 16 bytes, 128 bits, as the interface promises. */
	unsigned char rb[16];
	size_t got = 0;
	ssize_t k;
	int i, fd = open("/dev/urandom", O_RDONLY | O_CLOEXEC);

	while (fd >= 0 && got < sizeof rb) {
		k = read(fd, rb + got, sizeof rb - got);
		if (k < 0 && errno == EINTR)
			continue;
		if (k <= 0)
			break;
		got += (size_t)k;
	}
	if (fd >= 0)
		close(fd);
	if (got < sizeof rb) {
		lg(HIBR_LERR, "webserve: /dev/urandom cannot be read");
		return 0;
	}
	for (i = 0; i < (int)sizeof rb; i++) {
		s_ch(o, d[rb[i] >> 4]);
		s_ch(o, d[rb[i] & 15]);
	}
	return 1;
}

/* Whether two strings are equal, in a time that depends on their lengths alone. */
int ws_ctequal(const char *a, const char *b)
{
	size_t na = strlen(a), nb = strlen(b), i;
	unsigned char x = 0;

	if (na != nb || !na)
		return 0;
	for (i = 0; i < na; i++)
		x |= (unsigned char)a[i] ^ (unsigned char)b[i];
	return x == 0;
}

/* Whether a token has the shape ws_token gives: 32 lower-case hex digits. */
int ws_tokok(const char *t)
{
	size_t i;

	for (i = 0; t[i]; i++)
		if (!((t[i] >= '0' && t[i] <= '9') || (t[i] >= 'a' && t[i] <= 'f')))
			return 0;
	return i == 32;
}

/* The file a session with this token lives in, under the sessions folder. */
void ws_sfile(const char *tok, str *o)
{
	s_cat(o, ws_sdir);
	s_cat(o, "/s-");
	sha256_hex((const unsigned char *)tok, strlen(tok), o);
}

/* Free what a session record holds. */
void ws_sfree(ws_sess *e)
{
	size_t i;

	free(e->user);
	free(e->csrf);
	free(e->file);
	for (i = 0; i < e->groups.n; i++)
		free(e->groups.p[i]);
	v_free(&e->groups);
	memset(e, 0, sizeof *e);
}

/* Read the session a token names: 1 if it is there and not expired, 0 otherwise (an expired one is removed). */
int ws_sload(ws_sess *e, const char *tok)
{
	str f, t;
	char *p, *nl, *tab;
	long now = (long)time(0);
	struct stat st;

	memset(e, 0, sizeof *e);
	if (!ws_sdir || !ws_tokok(tok))
		return 0;
	s_init(&f);
	ws_sfile(tok, &f);
	s_init(&t);
	if (hibr_slurp(f.p, &t) != HIBR_OK || !t.p) {
		s_free(&f);
		s_free(&t);
		return 0;
	}
	for (p = t.p; *p; p = nl + 1) {
		nl = strchr(p, '\n');
		if (!nl)
			break;
		*nl = 0;
		tab = strchr(p, '\t');
		if (!tab)
			continue;
		*tab++ = 0;
		if (!strcmp(p, "user") && !e->user)
			e->user = xs(tab);
		else if (!strcmp(p, "csrf") && !e->csrf)
			e->csrf = xs(tab);
		else if (!strcmp(p, "made"))
			e->made = atol(tab);
		else if (!strcmp(p, "group"))
			v_add(&e->groups, xs(tab));
	}
	s_free(&t);
	if (stat(f.p, &st) == 0)
		e->seen = (long)st.st_mtime;
	e->file = xs(f.p);
	s_free(&f);
	if (!e->user || !e->csrf || now - e->seen > ws_lim[4] ||
	    now - e->made > ws_lim[5]) {
		lg(HIBR_LDBG, "webserve: a session expired or was not whole");
		ws_sdrop(e);
		return 0;
	}
	return 1;
}

/* Write a session's file whole, then put it in place: 0600, never half written. */
int ws_ssave(ws_sess *e)
{
	str o, tmp;
	size_t i;
	int fd, ok;

	s_init(&o);
	s_fmt(&o, "user\t%s\ncsrf\t%s\nmade\t%ld\n", e->user, e->csrf,
	      e->made);
	for (i = 0; i < e->groups.n; i++)
		s_fmt(&o, "group\t%s\n", (char *)e->groups.p[i]);
	s_init(&tmp);
	s_fmt(&tmp, "%s.%ld", e->file, (long)getpid());
	fd = open(tmp.p, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
	ok = fd >= 0 && hibr_wrall(fd, o.p, o.n) >= 0;
	if (fd >= 0 && close(fd) < 0)
		ok = 0;
	if (ok && rename(tmp.p, e->file) < 0)
		ok = 0;
	if (!ok) {
		lg(HIBR_LERR, "webserve: a session cannot be kept in %s: %s",
		   ws_sdir, strerror(errno));
		unlink(tmp.p);
	}
	s_free(&o);
	s_free(&tmp);
	return ok;
}

/* Remove a session's file. */
void ws_sdrop(ws_sess *e)
{
	if (e->file)
		unlink(e->file);
}

/* Make room under the cap: expired sessions go, then the oldest, until fewer than the cap are left. */
void ws_sprune(void)
{
	DIR *d = opendir(ws_sdir);
	struct dirent *de;
	struct stat st;
	str p, old;
	long now = (long)time(0), oldt;
	size_t live;

	if (!d)
		return;
	for (;;) {
		live = 0;
		oldt = 0;
		s_init(&old);
		rewinddir(d);
		while ((de = readdir(d))) {
			if (!strncmp(de->d_name, "f-", 2) && !strchr(de->d_name, '.')) {
				s_init(&p);
				s_fmt(&p, "%s/%s", ws_sdir, de->d_name);
				if (stat(p.p, &st) == 0 && now - (long)st.st_mtime > ws_lim[8])
					unlink(p.p);
				s_free(&p);
				continue;
			}
			if (strncmp(de->d_name, "s-", 2) || strchr(de->d_name, '.'))
				continue;
			s_init(&p);
			s_fmt(&p, "%s/%s", ws_sdir, de->d_name);
			if (stat(p.p, &st) == 0) {
				if (now - (long)st.st_mtime > ws_lim[4]) {
					unlink(p.p);
				} else {
					live++;
					if (!oldt || (long)st.st_mtime < oldt) {
						oldt = (long)st.st_mtime;
						old.n = 0;
						s_cat(&old, p.p);
					}
				}
			}
			s_free(&p);
		}
		if (live < (size_t)ws_lim[6] || !old.n) {
			s_free(&old);
			break;
		}
		lg(HIBR_LINF, "webserve: %lu sessions, the cap; the oldest ends",
		   (unsigned long)live);
		unlink(old.p);
		s_free(&old);
	}
	closedir(d);
}

/* A new session for a user who has just logged in, with a token of its own handed back in tok. */
int ws_snew(ws_sess *e, const char *user, vec *groups, str *tok)
{
	str c;
	size_t i;

	memset(e, 0, sizeof *e);
	ws_sprune();
	s_init(&c);
	if (!ws_token(tok) || !ws_token(&c)) {
		s_free(&c);
		return 0;
	}
	e->user = xs(user);
	e->csrf = xs(c.p);
	s_free(&c);
	e->made = e->seen = (long)time(0);
	for (i = 0; i < groups->n; i++)
		v_add(&e->groups, xs((char *)groups->p[i]));
	s_init(&c);
	ws_sfile(tok->p, &c);
	e->file = xs(c.p);
	s_free(&c);
	return ws_ssave(e);
}
