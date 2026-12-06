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
	long end;	/* the deadline, in ms of CLOCK_MONOTONIC */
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
extern char *ws_sdir, *ws_stpre, *ws_stroot, *ws_lgpath, *ws_lgnext,
	*ws_lopath, *ws_lgtmpl;
extern char *ws_lurl, *ws_luser, *ws_lgbase, *ws_lfind, *ws_lfilter, *ws_lsvc, *ws_lsvcpw;
void ws_svcforget(void);
extern long ws_lim[10];
int ws_rtake(const char *user, const char *remote, long *retry);
void ws_rgive(const char *user, const char *remote, int how);
extern int ws_sent, ws_head;

/* req.c */
long ws_ms(void);
int ws_read(ws_req *q, int fd);
void ws_reqfree(ws_req *q);
const char *ws_hdr(ws_req *q, const char *name);
void ws_pctdec(const char *p, size_t n, int plus, str *o);
int ws_cookie(ws_req *q, const char *name, str *o);
void ws_fields(sh *s, const char *p, size_t n, const char *key);

/* out.c */
void ws_esc(str *o, const char *p);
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
