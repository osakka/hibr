#ifndef HIBR_WS_H
#define HIBR_WS_H

#include "hibr.h"
#include <stddef.h>

/* webserve: the verbs a `listen -f` handler calls to serve a small web app
   -- one request read and bounded, a route matched, a session checked, a
   page or JSON written. listen stays the server; see mods/webserve/README.md. */

/* The bounds every request is held to; `webserve limit` changes them. */
#ifndef WS_HEADMAX
#define WS_HEADMAX 16384
#define WS_HEADN 100
#define WS_BODYMAX 1048576
#define WS_SECS 10
#define WS_IDLE 43200
#define WS_LIFE 604800
#define WS_SESSN 64
#define WS_LOGINS 10
#define WS_LOGINSECS 900
#define WS_LOGINADDRS 50
#endif

/* An event stream's bounds, after the request's in ws_lim: streams open in
   all, for one session, how long a slow reader is waited for (ms), the
   beat (s), and how large the event log grows before it turns over. */
#ifndef WS_LSTREAMS
#define WS_LSTREAMS 10
#define WS_LSESSSTREAMS 11
#define WS_LSLOW 12
#define WS_LBEAT 13
#define WS_LEVLOG 14
#define WS_LKEEP 15	/* how long a kept connection waits, s; 0 keeps none */
#define WS_LKEPT 16	/* how many connections are kept at once */
#define WS_LKEEPN 17	/* requests on one of them, keep's second number */
#define WS_NLIM 18
#define WS_KEPT 24
#define WS_KEEPN 100
#define WS_STREAMS 200
#define WS_SESSSTREAMS 8
#define WS_SLOW 5000
#define WS_BEAT 25
#define WS_EVLOG 1048576
#define WS_RETRYMS 3000
#endif

/* The cookies webserve sets: the session, and the token a login form
   carries before there is a session. */
#ifndef WS_SID
#define WS_SID "ws_sid"
#define WS_PRE "ws_pre"
#endif

typedef struct ws_route ws_route;
struct ws_route {
	char *meth;	/* GET, POST, ... */
	char *pat;	/* as given: /members/{handle} */
	vec seg;	/* its segments, each a char *; {x} a parameter */
	char *fn;	/* the function called */
	char *grp;	/* the group required, or 0 */
	int api;	/* -a: answers 401 and JSON errors */
	int open;	/* -o: no login needed */
};

typedef struct ws_req ws_req;
struct ws_req {
	str raw;	/* everything read */
	char *meth, *target, *path, *query;
	vec hn, hv;	/* header names (lower-cased) and values */
	char *body;
	size_t blen;
	str bd;	/* the body, in a buffer of its own: raw is never grown once
		   the head is taken apart, since every field points into it */
	long end;	/* the deadline, in ms of CLOCK_MONOTONIC */
	int minor;	/* HTTP/1.1, or 0 for 1.0 */
	size_t left;	/* bytes that came past the end of the request */
};

typedef struct ws_sess ws_sess;
struct ws_sess {
	char *user;
	vec groups;
	char *csrf;
	long made, seen;
	char *file;	/* its file, named by the token's hash */
};

/* What the module holds, set up before listen forks and inherited. */
extern vec ws_routes;
extern char *ws_sdir, *ws_lgpath, *ws_lgnext,
	*ws_lopath, *ws_lgtmpl;
extern char *ws_lurl, *ws_luser, *ws_lgbase, *ws_lfind, *ws_lfilter, *ws_lsvc, *ws_lsvcpw;
void ws_svcforget(void);
extern long ws_lim[WS_NLIM];
extern char *ws_edir;
extern ws_req *ws_curq;
extern ws_sess *ws_cure;
int ws_events(int ac, char **av);
int ws_event(sh *s, int ac, char **av);
int ws_streams(int ac, char **av);
int ws_stream(sh *s, int ac, char **av);
void ws_keep(char **at, const char *v);
int ws_fail(sh *s, int status, const char *text, const char *extra);
int ws_rtake(const char *user, const char *remote, long *retry);
void ws_rgive(const char *user, const char *remote, int how);
extern int ws_sent, ws_head;

/* keep.c: the connection's descriptors, and whether it closes after this answer */
extern int ws_in, ws_out, ws_shut;
int ws_ksetup(void);
void ws_kend(void);
int ws_kbegin(void);
void ws_kdone(void);
int ws_ktake(void);
int ws_kwait(void);
int ws_kreq(ws_req *q);

/* req.c */
long ws_ms(void);
int ws_read(ws_req *q, int fd);
int ws_chunked(ws_req *q, int fd);
long ws_cline(ws_req *q, str *in, size_t *pos, int fd, int *st);
int ws_more(ws_req *q, str *b, int fd);
void ws_reqfree(ws_req *q);
const char *ws_hdr(ws_req *q, const char *name);
int ws_hdrn(ws_req *q, const char *name);
void ws_pctdec(const char *p, size_t n, int plus, str *o);
int ws_cookie(ws_req *q, const char *name, str *o);
void ws_fields(sh *s, const char *p, size_t n, const char *key);

/* out.c */
void ws_esc(str *o, const char *p);
int ws_hashdr(const char *extra, const char *name);
int ws_sslot(sh *s, const char *verb, const char *key, str *mark, int *mk, long *ep);
int ws_shead(const char *extra, int reset);
int ws_sover(long ep);
int ws_open(sh *s, int ac, char **av);
int ws_ssend(int ac, char **av);
int ws_swait(int ac, char **av);
void ws_oclose(void);
int ws_hadd(str *ex, const char *h, int stream);
int ws_send(int status, const char *type, const char *body, size_t n,
	    const char *extra);
const char *ws_why(int status);

/* sess.c */
int ws_token(str *o);
int ws_ctequal(const char *a, const char *b);
int ws_sload(ws_sess *e, const char *tok);
int ws_ssave(ws_sess *e);
int ws_snew(ws_sess *e, const char *user, vec *groups, str *tok);
void ws_sdrop(ws_sess *e);
void ws_sfree(ws_sess *e);

/* ldap.c */
int ws_ldcheck(const char *user, const char *pw, vec *groups, str *why);
int ws_userok(const char *u);

/* tmpl.c */
int ws_render(sh *s, const char *tp, size_t n, const char *map,
	      const char *csrf, str *o, str *why);

/* route.c */
int ws_rparse(ws_route *r, const char *meth, const char *pat);
ws_route *ws_match(const char *meth, const char *path, vec *pn, vec *pv,
		   int *other);

#endif
