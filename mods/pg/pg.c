#include "pg.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

var *v_findr(sh *s, const char **nm);
long pg_ms(const char *t);

static vec pg_all;

/* The connection a handle names, for use by the process that opened it. */
pg_cx *pg_get(sh *s, const char *h)
{
	char *e;
	long n = strtol(h, &e, 10);
	pg_cx *x;

	if (!*h || *e || n < 1 || (size_t)n > pg_all.n) {
		pg_err(s, "08003", "no connection %s", *h ? h : "(empty)");
		return 0;
	}
	x = pg_all.p[n - 1];
	if (x && x->pid != getpid()) {
		pg_err(s, "08003", "connection %s belongs to the process that opened it: a subshell, $( ) or a pipeline stage opens its own (r := pg query ... needs none)", h);
		return 0;
	}
	if (!x || x->dead) {
		pg_err(s, "08003", "connection %s is closed", h);
		return 0;
	}
	return x;
}

/* A short answer: into the result slot, or a line on standard output. */
void pg_say(sh *s, long n)
{
	str o;

	s_init(&o);
	s_num(&o, n);
	s_ch(&o, 0);
	if (s->bind)
		hibr_ret(s, o.p);
	else
		printf("%s\n", o.p);
	s_free(&o);
}

/* Make the parameters a -z list names, such as 2,5, NULL. */
int pg_nulls(sh *s, const char *t, int n, const char **vals)
{
	char *e;
	long k;

	while (*t) {
		k = strtol(t, &e, 10);
		if (e == t || (*e && *e != ',') || (*e == ',' && !e[1]) || k < 1 || k > n)
			return pg_err(s, "07001", "-z names parameters by number, such as 2,5, and there are %d", n);
		vals[k - 1] = 0;
		t = *e ? e + 1 : e;
	}
	return HIBR_OK;
}

/* pg query [-z N,N...] [-p ARRAY] HANDLE SQL [value...]. */
int pg_cmdquery(sh *s, int ac, char **av)
{
	const char *nul = 0, *arr = 0, *sql;
	const char **vals;
	pg_cx *x;
	var *v = 0;
	ent *e;
	int i = 0, n, st;

	while (i + 1 < ac && (!strcmp(av[i], "-z") || !strcmp(av[i], "-p"))) {
		if (av[i][1] == 'z')
			nul = av[i + 1];
		else
			arr = av[i + 1];
		i += 2;
	}
	if (ac - i < 2)
		return pg_err(s, "42601", "usage: pg query [-z N,N...] [-p ARRAY] HANDLE SQL [value...]");
	x = pg_get(s, av[i]);
	if (!x)
		return HIBR_FAIL;
	sql = av[i + 1];
	i += 2;
	n = ac - i;
	if (arr) {
		if (n || nul)
			return pg_err(s, "07001", "with -p every parameter comes from the array");
		v = v_findr(s, &arr);
		if (!v)
			return pg_err(s, "07001", "no array %s", arr);
		n = 0;
		for (e = v->map; e; e = e->nx)
			n++;
	}
	if (n > 65535)
		return pg_err(s, "54023", "%d parameters, and a statement takes 65535", n);
	vals = xm(sizeof *vals * (size_t)(n + 1));
	if (arr) {
		for (n = 0, e = v->map; e; e = e->nx) {
			if (e->map) {
				free(vals);
				return pg_err(s, "07001", "%s[%s] is an array, not a value", arr, e->k);
			}
			vals[n++] = e->ty == J_NULL ? 0 : e->s ? e->s : "";
		}
	} else
		memcpy(vals, av + i, sizeof *vals * (size_t)n);
	st = nul ? pg_nulls(s, nul, n, vals) : HIBR_OK;
	if (st == HIBR_OK)
		st = pg_query(s, x, sql, n, vals);
	free(vals);
	return st;
}

/* pg notice HANDLE [-t MS]. */
int pg_cmdnotice(sh *s, int ac, char **av)
{
	long ms = -1;
	pg_cx *x;

	if (ac == 3 && !strcmp(av[1], "-t")) {
		ms = !strcmp(av[2], "0") ? 0 : pg_ms(av[2]);
		if (!ms && strcmp(av[2], "0"))
			return pg_err(s, "42601", "-t is a whole number of milliseconds");
	} else if (ac != 1)
		return pg_err(s, "42601", "usage: pg notice HANDLE [-t MS]");
	x = pg_get(s, av[0]);
	return x ? pg_notice(s, x, ms) : HIBR_FAIL;
}

/* The pg command. */
int m_pg(sh *s, int ac, char **av)
{
	const char *v = ac > 1 ? av[1] : "";
	pg_cx *x;
	long h;

	if (!strcmp(v, "connect")) {
		x = pg_connect(s, ac - 2, av + 2);
		if (!x)
			return HIBR_FAIL;
		v_add(&pg_all, x);
		pg_ok(s, 0);
		pg_say(s, (long)pg_all.n);
		return HIBR_OK;
	}
	if (!strcmp(v, "query"))
		return pg_cmdquery(s, ac - 2, av + 2);
	if (!strcmp(v, "notice") && ac > 2)
		return pg_cmdnotice(s, ac - 2, av + 2);
	if (!strcmp(v, "close") && ac == 3) {
		h = strtol(av[2], 0, 10);
		x = h > 0 && (size_t)h <= pg_all.n ? pg_all.p[h - 1] : 0;
		if (!x)
			return pg_get(s, av[2]) ? HIBR_OK : HIBR_FAIL;
		pg_drop(x);
		free(x);
		pg_all.p[h - 1] = 0;
		pg_ok(s, 0);
		return HIBR_OK;
	}
	if ((!strcmp(v, "begin") || !strcmp(v, "commit") || !strcmp(v, "rollback") || !strcmp(v, "fd")) && ac == 3) {
		x = pg_get(s, av[2]);
		if (!x)
			return HIBR_FAIL;
		if (*v != 'f')
			return pg_verb(s, x, v);
		pg_say(s, pq_socket(x->c));
		return HIBR_OK;
	}
	if (!strcmp(v, "listen") && ac == 4) {
		x = pg_get(s, av[2]);
		return x ? pg_listen(s, x, av[3]) : HIBR_FAIL;
	}
	lg(HIBR_LERR, "usage: pg connect -h HOST -d DB -u USER -w PASSFILE -c CAFILE [-p PORT] [-n] [-t MS] [-T MS] | query [-z N,N...] [-p ARRAY] H SQL [value...] | begin|commit|rollback H | listen H CHANNEL | notice H [-t MS] | fd H | close H");
	return 2;
}

/* Make the status variables exist, so a script under strict vars may read them and have them set. */
int pg_ini(sh *s)
{
	pg_ok(s, 0);
	return HIBR_OK;
}

/* Close what is left open when the module is dropped. */
void pg_fini(sh *s)
{
	size_t i;

	(void)s;
	for (i = 0; i < pg_all.n; i++) {
		if (!pg_all.p[i])
			continue;
		pg_drop(pg_all.p[i]);
		free(pg_all.p[i]);
	}
	v_free(&pg_all);
}

const hibr_bi pg_bi[] = {
	{ "pg", m_pg, "a PostgreSQL client: connect, query, begin, commit, rollback, listen, notice" },
	HIBR_BI_END
};

HIBR_MODULE("pg", "0.1", "a PostgreSQL client over libpq", pg_bi, pg_ini, pg_fini);
