#include "pg.h"
#include <dlfcn.h>
#include <errno.h>
#include <poll.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

pq_conn *(*pq_start)(const char *const *, const char *const *, int);
int (*pq_poll)(pq_conn *);
int (*pq_status)(const pq_conn *);
int (*pq_socket)(const pq_conn *);
char *(*pq_errmsg)(const pq_conn *);
void (*pq_finish)(pq_conn *);
int (*pq_nonblock)(pq_conn *, int);
int (*pq_flush)(pq_conn *);
int (*pq_consume)(pq_conn *);
int (*pq_busy)(pq_conn *);
int (*pq_send)(pq_conn *, const char *, int, const unsigned *, const char *const *, const int *, const int *, int);
pq_res *(*pq_result)(pq_conn *);
int (*pq_rstatus)(const pq_res *);
char *(*pq_rfield)(const pq_res *, int);
void (*pq_clear)(pq_res *);
int (*pq_ntuples)(const pq_res *);
int (*pq_nfields)(const pq_res *);
char *(*pq_fname)(const pq_res *, int);
unsigned (*pq_ftype)(const pq_res *, int);
char *(*pq_value)(const pq_res *, int, int);
int (*pq_isnull)(const pq_res *, int, int);
char *(*pq_cmdrows)(pq_res *);
int (*pq_txn)(const pq_conn *);
pq_note *(*pq_notifies)(pq_conn *);
char *(*pq_escident)(pq_conn *, const char *, size_t);
void (*pq_freemem)(void *);
void (*pq_noticeproc)(pq_conn *, void (*)(void *, const char *), void *);

static void *pg_so;

/* Open libpq on first use and find every function the module calls; a failure names what is missing. */
int pg_lib(sh *s)
{
	static const char *names[] = { "libpq.so.5", "libpq.5.dylib",
		"/opt/homebrew/opt/libpq/lib/libpq.5.dylib",
		"/usr/local/opt/libpq/lib/libpq.5.dylib", "libpq.so", 0 };
	static const struct { const char *nm; void **at; } fns[] = {
		{ "PQconnectStartParams", (void **)&pq_start },
		{ "PQconnectPoll", (void **)&pq_poll },
		{ "PQstatus", (void **)&pq_status },
		{ "PQsocket", (void **)&pq_socket },
		{ "PQerrorMessage", (void **)&pq_errmsg },
		{ "PQfinish", (void **)&pq_finish },
		{ "PQsetnonblocking", (void **)&pq_nonblock },
		{ "PQflush", (void **)&pq_flush },
		{ "PQconsumeInput", (void **)&pq_consume },
		{ "PQisBusy", (void **)&pq_busy },
		{ "PQsendQueryParams", (void **)&pq_send },
		{ "PQgetResult", (void **)&pq_result },
		{ "PQresultStatus", (void **)&pq_rstatus },
		{ "PQresultErrorField", (void **)&pq_rfield },
		{ "PQclear", (void **)&pq_clear },
		{ "PQntuples", (void **)&pq_ntuples },
		{ "PQnfields", (void **)&pq_nfields },
		{ "PQfname", (void **)&pq_fname },
		{ "PQftype", (void **)&pq_ftype },
		{ "PQgetvalue", (void **)&pq_value },
		{ "PQgetisnull", (void **)&pq_isnull },
		{ "PQcmdTuples", (void **)&pq_cmdrows },
		{ "PQtransactionStatus", (void **)&pq_txn },
		{ "PQnotifies", (void **)&pq_notifies },
		{ "PQescapeIdentifier", (void **)&pq_escident },
		{ "PQfreemem", (void **)&pq_freemem },
		{ "PQsetNoticeProcessor", (void **)&pq_noticeproc },
		{ 0, 0 }
	};
	int i;

	if (pg_so)
		return HIBR_OK;
	for (i = 0; names[i] && !pg_so; i++)
		pg_so = dlopen(names[i], RTLD_NOW | RTLD_LOCAL);
	if (!pg_so)
		return pg_err(s, "08001", "libpq, PostgreSQL's client library, is not installed");
	for (i = 0; fns[i].nm; i++) {
		*fns[i].at = dlsym(pg_so, fns[i].nm);
		if (*fns[i].at)
			continue;
		dlclose(pg_so);
		pg_so = 0;
		return pg_err(s, "08001", "this libpq has no %s", fns[i].nm);
	}
	return HIBR_OK;
}

/* Milliseconds on a clock nothing sets back. */
long pg_now(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return (long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

/* Wait for the connection to be readable, or writable too with wr, until end (negative: for ever): 1 ready, 0 out of time, -1 a trap is waiting and trap asked to be told, which is looked at once a second as well, for a signal that came just before the wait. */
int pg_wait(pq_conn *c, int wr, long end, int trap)
{
	struct pollfd p;
	long left;
	int r;

	p.fd = pq_socket(c);
	p.events = (short)(POLLIN | (wr ? POLLOUT : 0));
	if (p.fd < 0)
		return 1;
	for (;;) {
		if (trap && tr_pending())
			return -1;
		left = end < 0 ? -1 : end - pg_now();
		if (end >= 0 && left < 0)
			left = 0;
		if (left < 0 || left > 1000)
			left = trap ? 1000 : left > 60000 ? 60000 : left;
		r = poll(&p, 1, (int)left);
		if (r > 0)
			return 1;
		if (r < 0 && errno != EINTR)
			return 1;
		if (end >= 0 && pg_now() >= end)
			return 0;
	}
}

/* Say a command worked: no error, and how many rows it returned or changed. */
void pg_ok(sh *s, const char *rows)
{
	hibr_set(s, "PG_STATE", "00000", 0);
	hibr_set(s, "PG_ERROR", "", 0);
	hibr_set(s, "PG_ROWS", rows && *rows ? rows : "0", 0);
}

/* Report a failure: its SQLSTATE and message in PG_STATE and PG_ERROR, and on standard error. */
int pg_err(sh *s, const char *state, const char *f, ...)
{
	va_list ap;
	char *m;
	int n;

	va_start(ap, f);
	n = vsnprintf(0, 0, f, ap);
	va_end(ap);
	m = xm((size_t)n + 1);
	va_start(ap, f);
	vsnprintf(m, (size_t)n + 1, f, ap);
	va_end(ap);
	while (n > 0 && (m[n - 1] == '\n' || m[n - 1] == ' '))
		m[--n] = 0;
	hibr_set(s, "PG_STATE", state, 0);
	hibr_set(s, "PG_ERROR", m, 0);
	hibr_set(s, "PG_ROWS", "0", 0);
	lg(HIBR_LERR, "pg: %s: %s", state, m);
	free(m);
	return HIBR_FAIL;
}
