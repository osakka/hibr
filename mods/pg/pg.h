#ifndef HIBR_PG_H
#define HIBR_PG_H
#include "hibr.h"
#include <sys/types.h>

#ifndef PQ_BAD
#define PQ_BAD 1
#define PQ_PFAILED 0
#define PQ_PREAD 1
#define PQ_PWRITE 2
#define PQ_POK 3
#define PQ_RCOMMAND 1
#define PQ_RTUPLES 2
#define PQ_RCOPYOUT 3
#define PQ_RCOPYIN 4
#define PQ_RCOPYBOTH 8
#define PQ_TIDLE 0
#define PQ_TINTRANS 2
#define PQ_TINERROR 3
#define PQ_DSTATE 'C'
#define PQ_DMESSAGE 'M'
#define PQ_DDETAIL 'D'
#endif

/* The type numbers a result column is given a JSON type by; PostgreSQL fixes them for good. */
#ifndef PG_OBOOL
#define PG_OBOOL 16
#define PG_OINT8 20
#define PG_OINT2 21
#define PG_OINT4 23
#define PG_OOID 26
#define PG_OFLOAT4 700
#define PG_OFLOAT8 701
#define PG_ONUMERIC 1700
#endif

#ifndef PG_CONNMS
#define PG_CONNMS 10000
#endif
#ifndef PG_STMTMS
#define PG_STMTMS 30000
#endif
#ifndef PG_GRACEMS
#define PG_GRACEMS 2000
#endif
#ifndef PG_TIMEDOUT
#define PG_TIMEDOUT 142
#endif

typedef void pq_conn;
typedef void pq_res;
typedef struct pq_note { char *relname; int be_pid; char *extra; struct pq_note *next; } pq_note;

/* One connection: the process that opened it, how long a statement may take, whether a transaction of its was rolled back and not yet acknowledged, and whether it is gone. */
typedef struct pg_cx { pq_conn *c; pid_t pid; long ms; int failed, dead; } pg_cx;

extern pq_conn *(*pq_start)(const char *const *, const char *const *, int);
extern int (*pq_poll)(pq_conn *);
extern int (*pq_status)(const pq_conn *);
extern int (*pq_socket)(const pq_conn *);
extern char *(*pq_errmsg)(const pq_conn *);
extern void (*pq_finish)(pq_conn *);
extern int (*pq_nonblock)(pq_conn *, int);
extern int (*pq_flush)(pq_conn *);
extern int (*pq_consume)(pq_conn *);
extern int (*pq_busy)(pq_conn *);
extern int (*pq_send)(pq_conn *, const char *, int, const unsigned *, const char *const *, const int *, const int *, int);
extern pq_res *(*pq_result)(pq_conn *);
extern int (*pq_rstatus)(const pq_res *);
extern char *(*pq_rfield)(const pq_res *, int);
extern void (*pq_clear)(pq_res *);
extern int (*pq_ntuples)(const pq_res *);
extern int (*pq_nfields)(const pq_res *);
extern char *(*pq_fname)(const pq_res *, int);
extern unsigned (*pq_ftype)(const pq_res *, int);
extern char *(*pq_value)(const pq_res *, int, int);
extern int (*pq_isnull)(const pq_res *, int, int);
extern char *(*pq_cmdtag)(pq_res *);
extern char *(*pq_cmdrows)(pq_res *);
extern int (*pq_txn)(const pq_conn *);
extern pq_note *(*pq_notifies)(pq_conn *);
extern char *(*pq_escident)(pq_conn *, const char *, size_t);
extern void (*pq_freemem)(void *);
extern void (*pq_noticeproc)(pq_conn *, void (*)(void *, const char *), void *);

int pg_lib(sh *s);
long pg_now(void);
int pg_wait(pq_conn *c, int wr, long end, int trap);
void pg_ok(sh *s, const char *rows);
int pg_err(sh *s, const char *state, const char *f, ...);
void pg_drop(pg_cx *x);
pg_cx *pg_connect(sh *s, int ac, char **av);
pq_res *pg_exec(sh *s, pg_cx *x, const char *sql, int n, const char *const *vals);
int pg_query(sh *s, pg_cx *x, const char *sql, int n, const char *const *vals);
int pg_verb(sh *s, pg_cx *x, const char *verb);
int pg_listen(sh *s, pg_cx *x, const char *chan);
int pg_notice(sh *s, pg_cx *x, long ms);
int tr_pending(void);
#endif
