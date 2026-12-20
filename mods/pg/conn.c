#include "pg.h"
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

extern char **environ;

/* Take every PG* variable out of the environment and keep it in v: libpq lets one decide whatever it was not told, at any point until the connection is up. */
void pg_envout(vec *v)
{
	char **e, *c, *q;
	size_t i;

	for (e = environ; e && *e; e++)
		if (!strncmp(*e, "PG", 2) && strchr(*e, '='))
			v_add(v, xs(*e));
	for (i = 0; i < v->n; i++) {
		c = v->p[i];
		q = strchr(c, '=');
		*q = 0;
		unsetenv(c);
		*q = '=';
	}
}

/* Put back what pg_envout took. */
void pg_envback(vec *v)
{
	char *c, *q;
	size_t i;

	for (i = 0; i < v->n; i++) {
		c = v->p[i];
		q = strchr(c, '=');
		*q = 0;
		setenv(c, q + 1, 1);
		free(c);
	}
	v_free(v);
}

/* A server's own notice, such as "relation already exists, skipping": for the log, not the screen. */
void pg_said(void *arg, const char *m)
{
	(void)arg;
	lg(HIBR_LINF, "pg: %.*s", (int)strcspn(m, "\n"), m);
}

/* The first line of a password file nobody else can read, into o. */
int pg_pass(sh *s, const char *path, str *o)
{
	struct stat st;
	char *q;
	int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK), r;

	if (fd < 0)
		return pg_err(s, "08001", "cannot read the password file %s: %s", path, strerror(errno));
	if (fstat(fd, &st) < 0 || !S_ISREG(st.st_mode)) {
		close(fd);
		return pg_err(s, "08001", "the password file %s is not a file", path);
	}
	if (st.st_mode & 077) {
		close(fd);
		return pg_err(s, "08001", "the password file %s can be read by others: chmod 600 it", path);
	}
	r = hibr_rdfd(fd, o);
	close(fd);
	s_ch(o, 0);
	if (r < 0)
		return pg_err(s, "08001", "cannot read the password file %s", path);
	q = o->p + strcspn(o->p, "\r\n");
	*q = 0;
	if (!*o->p)
		return pg_err(s, "08001", "the password file %s is empty", path);
	return HIBR_OK;
}

/* Close a connection. Only its own process says goodbye; a child just lets go of its copy of the socket. */
void pg_drop(pg_cx *x)
{
	int fd;

	if (!x->c)
		return;
	fd = pq_socket(x->c);
	if (x->pid != getpid()) {
		if (fd >= 0)
			close(fd);
	} else {
		if (x->dead && fd >= 0)
			shutdown(fd, SHUT_RDWR);
		pq_finish(x->c);
	}
	x->c = 0;
	x->dead = 1;
}

/* A whole number of milliseconds above nothing, or 0. */
long pg_ms(const char *t)
{
	char *e;
	long n = strtol(t, &e, 10);

	return *t && !*e && n > 0 && n <= 2000000000L ? n : 0;
}

/* Drive a started connection until it is up, refused or out of time. */
int pg_dial(sh *s, pq_conn *c, const char *host, long ms)
{
	long end = pg_now() + ms;
	int st = PQ_PWRITE;

	while (pq_status(c) != PQ_BAD) {
		if (st == PQ_POK)
			return HIBR_OK;
		if (st == PQ_PFAILED)
			break;
		if (!pg_wait(c, st == PQ_PWRITE, end, 0))
			return pg_err(s, "08001", "no connection to %s within %ld ms", host, ms);
		st = pq_poll(c);
	}
	return pg_err(s, "08001", "%s", pq_errmsg(c));
}

/* pg connect: read the options, refuse what would leave the connection unproven, and open it. */
pg_cx *pg_connect(sh *s, int ac, char **av)
{
	const char *host = 0, *port = "5432", *db = 0, *user = 0, *pwf = 0, *ca = 0;
	long cms = PG_CONNMS, sms = PG_STMTMS;
	int i, plain = 0, sock, ok;
	pq_conn *c;
	pg_cx *x;
	vec env = { 0, 0, 0 }, k = { 0, 0, 0 }, v = { 0, 0, 0 };
	str pw, opt;

	for (i = 0; i < ac; i++) {
		const char *o = av[i];

		if (!strcmp(o, "-n")) {
			plain = 1;
			continue;
		}
		if (o[0] != '-' || !o[1] || o[2] || !strchr("hpduwctT", o[1]) || i + 1 >= ac) {
			pg_err(s, "08001", "usage: pg connect -h HOST [-p PORT] -d DB -u USER -w PASSFILE -c CAFILE [-n] [-t MS] [-T MS]");
			return 0;
		}
		i++;
		switch (o[1]) {
		case 'h': host = av[i]; break;
		case 'p': port = av[i]; break;
		case 'd': db = av[i]; break;
		case 'u': user = av[i]; break;
		case 'w': pwf = av[i]; break;
		case 'c': ca = av[i]; break;
		case 't': cms = pg_ms(av[i]); break;
		case 'T': sms = pg_ms(av[i]); break;
		}
	}
	if (!host || !*host || !db || !*db || !user || !*user || !*port) {
		pg_err(s, "08001", "connect needs a host (-h), a database (-d) and a user (-u)");
		return 0;
	}
	if (!cms || !sms) {
		pg_err(s, "08001", "a timeout is a whole number of milliseconds, more than 0");
		return 0;
	}
	sock = *host == '/';
	if (strchr(host, ',') || strchr(port, ',')) {
		pg_err(s, "08001", "one host and one port");
		return 0;
	}
	if (!sock && !pwf) {
		pg_err(s, "08001", "a connection over the network needs a password file (-w)");
		return 0;
	}
	if (!sock && !plain && !ca) {
		pg_err(s, "08001", "name the CA the server's certificate is checked against (-c), or -n for no TLS at all");
		return 0;
	}
	if (ca && !sock && !plain && access(ca, R_OK) < 0) {
		pg_err(s, "08001", "cannot read the CA file %s: %s", ca, strerror(errno));
		return 0;
	}
	if (pg_lib(s) != HIBR_OK)
		return 0;
	s_init(&pw);
	s_init(&opt);
	if (pwf && pg_pass(s, pwf, &pw) != HIBR_OK) {
		s_free(&pw);
		return 0;
	}
	s_fmt(&opt, "-c statement_timeout=%ld", sms);
#define PG_OPT(a, b) (v_add(&k, (void *)(a)), v_add(&v, (void *)(b)))
	PG_OPT("host", host);
	PG_OPT("port", port);
	PG_OPT("dbname", db);
	PG_OPT("user", user);
	if (pwf)
		PG_OPT("password", pw.p);
	PG_OPT("passfile", "/nonexistent/hibr-pg");
	PG_OPT("sslmode", plain ? "disable" : "verify-full");
	PG_OPT("sslrootcert", ca && !plain ? ca : "/nonexistent/hibr-pg");
	PG_OPT("sslcert", "/nonexistent/hibr-pg");
	PG_OPT("sslkey", "/nonexistent/hibr-pg");
	PG_OPT("sslcrl", "/nonexistent/hibr-pg");
	PG_OPT("gssencmode", "disable");
	PG_OPT("client_encoding", "UTF8");
	PG_OPT("application_name", "hibr");
	PG_OPT("options", opt.p);
	PG_OPT("keepalives", "1");
	PG_OPT("keepalives_idle", "30");
	PG_OPT("keepalives_interval", "10");
	PG_OPT("keepalives_count", "3");
	PG_OPT("tcp_user_timeout", "60000");
	PG_OPT(0, 0);
#undef PG_OPT
	pg_envout(&env);
	c = pq_start((const char *const *)k.p, (const char *const *)v.p, 0);
	ok = c && pg_dial(s, c, host, cms) == HIBR_OK;
	pg_envback(&env);
	v_free(&k);
	v_free(&v);
	if (pw.p)
		memset(pw.p, 0, pw.n);
	s_free(&pw);
	s_free(&opt);
	if (!c)
		pg_err(s, "08001", "out of memory");
	if (!ok) {
		if (c)
			pq_finish(c);
		return 0;
	}
	pq_nonblock(c, 1);
	pq_noticeproc(c, pg_said, 0);
	x = xm(sizeof *x);
	memset(x, 0, sizeof *x);
	x->c = c;
	x->pid = getpid();
	x->ms = sms;
	lg(HIBR_LDBG, "pg: connected to %s as %s", host, user);
	return x;
}
