#include "pg.h"
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

var *v_find(sh *s, const char *k);
ent *mp_add(ent **m, unsigned *n, const char *k);
ent *mp_find(ent *m, const char *k);
void mp_free(ent *m);
void j_out(str *o, ent *m, size_t n, const char *sc, short ty, int pretty, int depth);

/* Send one statement and read all of its answer by end: 1 with the last result, or the first failed one, in *out; 0 out of time; -1 the connection broke; -2 the statement wanted COPY. */
int pg_round(pg_cx *x, const char *sql, int n, const char *const *vals, long end, pq_res **out)
{
	pq_res *r;
	int st, f;

	*out = 0;
	if (!pq_send(x->c, sql, n, 0, vals, 0, 0, 0))
		return -1;
	while ((f = pq_flush(x->c)) > 0) {
		if (!pg_wait(x->c, 1, end, 0))
			return 0;
		if (!pq_consume(x->c))
			return -1;
	}
	if (f < 0 && pq_status(x->c) == PQ_BAD && !pq_consume(x->c) && pq_busy(x->c))
		return -1;
	for (;;) {
		while (pq_busy(x->c)) {
			if (!pg_wait(x->c, 0, end, 0))
				return 0;
			if (!pq_consume(x->c) && pq_busy(x->c))
				return -1;
		}
		r = pq_result(x->c);
		if (!r)
			return *out ? 1 : -1;
		st = pq_rstatus(r);
		if (st == PQ_RCOPYIN || st == PQ_RCOPYOUT || st == PQ_RCOPYBOTH) {
			pq_clear(r);
			return -2;
		}
		if (*out && pq_rstatus(*out) != PQ_RCOMMAND && pq_rstatus(*out) != PQ_RTUPLES) {
			pq_clear(r);
			continue;
		}
		if (*out)
			pq_clear(*out);
		*out = r;
	}
}

/* Give a connection up for good: every later use of it is refused. */
void pg_lose(pg_cx *x)
{
	x->dead = 1;
	pg_drop(x);
}

/* Undo the open transaction here and now, so its locks go, and refuse more until the script has said so too. */
void pg_undo(pg_cx *x)
{
	pq_res *b = 0;

	if (pg_round(x, "rollback", 0, 0, pg_now() + x->ms + PG_GRACEMS, &b) == 1 && pq_txn(x->c) == PQ_TIDLE)
		x->failed = 1;
	else
		pg_lose(x);
	if (b)
		pq_clear(b);
}

/* Run one statement and answer its result, or 0 with the failure reported. A failure inside a transaction rolls it back here and now, and the connection refuses more until the script has said so too. */
pq_res *pg_exec(sh *s, pg_cx *x, const char *sql, int n, const char *const *vals)
{
	pq_res *r = 0;
	const char *q, *m, *d;
	str why;
	int k;

	if (x->failed) {
		pg_err(s, "25P02", "the transaction failed and was rolled back: pg rollback before anything else");
		return 0;
	}
	k = pg_round(x, sql, n, vals, pg_now() + x->ms + PG_GRACEMS, &r);
	if (k == 1 && (pq_rstatus(r) == PQ_RCOMMAND || pq_rstatus(r) == PQ_RTUPLES))
		return r;
	if (k == 0) {
		if (r)
			pq_clear(r);
		pg_lose(x);
		pg_err(s, "08007", "no answer within %ld ms; the connection is closed and the statement may have run", x->ms + PG_GRACEMS);
		return 0;
	}
	if (k == -2) {
		if (r)
			pq_clear(r);
		pg_lose(x);
		pg_err(s, "0A000", "COPY to or from the client is not supported; the connection is closed");
		return 0;
	}
	q = r ? pq_rfield(r, PQ_DSTATE) : 0;
	if (!q) {
		s_init(&why);
		s_cat(&why, pq_errmsg(x->c));
		why.p[strcspn(why.p, "\n")] = 0;
		k = pq_status(x->c) == PQ_BAD;
		if (r)
			pq_clear(r);
		if (k) {
			pg_lose(x);
			pg_err(s, "08007", "the connection was lost and the statement may have run: %s", why.p);
		} else
			pg_err(s, "HY000", "%s", *why.p ? why.p : "the statement was not sent");
		s_free(&why);
		return 0;
	}
	m = pq_rfield(r, PQ_DMESSAGE);
	d = pq_rfield(r, PQ_DDETAIL);
	if (d)
		lg(HIBR_LDBG, "pg: %s: %s", q, d);
	if (pq_status(x->c) == PQ_BAD)
		pg_lose(x);
	else if (pq_txn(x->c) == PQ_TINERROR)
		pg_undo(x);
	pg_err(s, q, "%s", m ? m : "the statement failed");
	pq_clear(r);
	return 0;
}

/* Whether a number PostgreSQL printed is one JSON can hold: NaN and Infinity are not. */
int pg_isnum(const char *t)
{
	if (*t == '-')
		t++;
	return isdigit((unsigned char)*t) != 0;
}

/* The name two of a result's columns share, or 0: a map can hold only one of them. */
const char *pg_twice(pq_res *r)
{
	const char *t = 0;
	ent *m = 0;
	unsigned n = 0;
	int i, nf = pq_nfields(r);

	for (i = 0; i < nf && !t; i++) {
		if (mp_find(m, pq_fname(r, i)))
			t = pq_fname(r, i);
		else
			mp_add(&m, &n, pq_fname(r, i));
	}
	mp_free(m);
	return t;
}

/* One row as a map of its columns, each value typed. */
ent *pg_row(pq_res *r, int row, unsigned *n)
{
	ent *m = 0, *e;
	const char *v;
	int i, nf = pq_nfields(r);

	*n = 0;
	for (i = 0; i < nf; i++) {
		e = mp_add(&m, n, pq_fname(r, i));
		if (pq_isnull(r, row, i)) {
			e->s = xs("");
			e->ty = J_NULL;
			continue;
		}
		v = pq_value(r, row, i);
		e->ty = J_STR;
		switch (pq_ftype(r, i)) {
		case PG_OBOOL:
			v = *v == 't' ? "true" : "false";
			e->ty = J_BOOL;
			break;
		case PG_OINT2: case PG_OINT4: case PG_OINT8: case PG_OOID:
		case PG_OFLOAT4: case PG_OFLOAT8: case PG_ONUMERIC:
			if (pg_isnum(v))
				e->ty = J_NUM;
		}
		e->s = xs(v);
	}
	return m;
}

/* pg query: run the statement, and put its rows in $RET, or print each as a line of JSON. */
int pg_query(sh *s, pg_cx *x, const char *sql, int n, const char *const *vals)
{
	pq_res *r = pg_exec(s, x, sql, n, vals);
	const char *two;
	unsigned rn;
	int i, nt;
	ent *m, *e;
	var *v = 0;
	str o;

	if (!r)
		return HIBR_FAIL;
	two = pg_twice(r);
	if (two) {
		if (pq_txn(x->c) == PQ_TINTRANS)
			pg_undo(x);
		pg_err(s, "42701", "two columns are named %s: give one another name with AS (the statement did run)", two);
		pq_clear(r);
		return HIBR_FAIL;
	}
	nt = pq_ntuples(r);
	if (s->bind) {
		hibr_retn(s, 0, 0);
		v = v_find(s, "RET");
		if (!v) {
			pq_clear(r);
			return HIBR_FAIL;
		}
		v->am = 1;
		v->ty = J_ARR;
	}
	s_init(&o);
	for (i = 0; i < nt; i++) {
		m = pg_row(r, i, &rn);
		o.n = 0;
		if (v) {
			s_num(&o, i);
			s_ch(&o, 0);
			e = mp_add(&v->map, &v->n, o.p);
			e->map = m;
			e->n = rn;
			e->ty = J_OBJ;
			continue;
		}
		j_out(&o, m, rn, 0, J_OBJ, 0, 0);
		s_ch(&o, '\n');
		fwrite(o.p, 1, o.n, stdout);
		mp_free(m);
	}
	s_free(&o);
	pg_ok(s, pq_cmdrows(r));
	pq_clear(r);
	return HIBR_OK;
}

/* pg begin, commit and rollback. */
int pg_verb(sh *s, pg_cx *x, const char *verb)
{
	int t = pq_txn(x->c);
	pq_res *r;

	if (!strcmp(verb, "begin")) {
		if (t == PQ_TINTRANS)
			return pg_err(s, "25001", "a transaction is already open");
	} else if (x->failed) {
		x->failed = 0;
		if (!strcmp(verb, "commit"))
			return pg_err(s, "25P02", "nothing was committed: the transaction had failed and was rolled back");
		pg_ok(s, 0);
		return HIBR_OK;
	} else if (t == PQ_TIDLE) {
		if (!strcmp(verb, "commit"))
			return pg_err(s, "25P01", "no transaction is open");
		pg_ok(s, 0);
		return HIBR_OK;
	}
	r = pg_exec(s, x, verb, 0, 0);
	if (!r)
		return HIBR_FAIL;
	pq_clear(r);
	pg_ok(s, 0);
	return HIBR_OK;
}

/* pg listen: hear a channel's notices from now on. The name is the one identifier the module quotes. */
int pg_listen(sh *s, pg_cx *x, const char *chan)
{
	char *q = pq_escident(x->c, chan, strlen(chan));
	pq_res *r;
	str o;

	if (!q || !*chan) {
		if (q)
			pq_freemem(q);
		return pg_err(s, "42602", "not a channel name");
	}
	s_init(&o);
	s_fmt(&o, "listen %s", q);
	pq_freemem(q);
	r = pg_exec(s, x, o.p, 0, 0);
	s_free(&o);
	if (!r)
		return HIBR_FAIL;
	pq_clear(r);
	pg_ok(s, 0);
	return HIBR_OK;
}

/* Hand one notice over: channel, payload and the server process that sent it. */
void pg_tell(sh *s, pq_note *w)
{
	char *k = "channel";
	ent *m = 0, *e;
	unsigned n = 0;
	var *v;
	str o;

	s_init(&o);
	e = mp_add(&m, &n, k);
	e->s = xs(w->relname);
	e = mp_add(&m, &n, "payload");
	e->s = xs(w->extra ? w->extra : "");
	e = mp_add(&m, &n, "pid");
	s_num(&o, w->be_pid);
	s_ch(&o, 0);
	e->s = xs(o.p);
	e->ty = J_NUM;
	o.n = 0;
	if (s->bind) {
		hibr_retn(s, 0, 0);
		v = v_find(s, "RET");
		if (v) {
			v->am = 1;
			v->ty = J_OBJ;
			v->map = m;
			v->n = n;
			m = 0;
		}
	} else {
		j_out(&o, m, n, 0, J_OBJ, 0, 0);
		s_ch(&o, '\n');
		fwrite(o.p, 1, o.n, stdout);
	}
	if (m)
		mp_free(m);
	s_free(&o);
	pg_ok(s, "1");
}

/* pg notice: the next notice, one already here first. Nothing within ms, or a trap waiting to run, is PG_TIMEDOUT; a lost connection is a failure like any other. */
int pg_notice(sh *s, pg_cx *x, long ms)
{
	long end = ms < 0 ? -1 : pg_now() + ms;
	pq_note *w;
	str why;

	for (;;) {
		w = pq_notifies(x->c);
		if (w) {
			pg_tell(s, w);
			pq_freemem(w);
			return HIBR_OK;
		}
		if (pq_status(x->c) == PQ_BAD)
			break;
		if (pg_wait(x->c, 0, end, 1) < 1) {
			pg_ok(s, 0);
			return PG_TIMEDOUT;
		}
		if (!pq_consume(x->c)) {
			w = pq_notifies(x->c);
			if (w) {
				pg_tell(s, w);
				pq_freemem(w);
				return HIBR_OK;
			}
			break;
		}
	}
	s_init(&why);
	s_cat(&why, pq_errmsg(x->c));
	why.p[strcspn(why.p, "\n")] = 0;
	pg_lose(x);
	pg_err(s, "08006", "the connection was lost: %s", why.p);
	s_free(&why);
	return HIBR_FAIL;
}
