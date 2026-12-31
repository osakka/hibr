#include "ws.h"
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

int b_json(sh *s, int ac, char **av);

char *ws_sdir, *ws_lgpath, *ws_lgnext, *ws_lopath,
	*ws_lgtmpl;
long ws_lim[WS_NLIM] = { WS_HEADMAX, WS_HEADN, WS_BODYMAX, WS_SECS, WS_IDLE,
			 WS_LIFE, WS_SESSN, WS_LOGINS, WS_LOGINSECS, WS_LOGINADDRS,
			 WS_STREAMS, WS_SESSSTREAMS, WS_SLOW, WS_BEAT, WS_EVLOG,
			 0, WS_KEPT, WS_KEEPN };

static const char *ws_limnm[] = { "head", "headers", "body", "secs", "idle",
				  "life", "sessions", "logins", "loginsecs",
				  "loginaddrs", "streams", "sessionstreams", "slow",
				  "beat", "eventlog", "keep", "kept", 0 };

/* The login page when the script names none: a form, its token, and what went wrong. */
static const char ws_lgdef[] =
	"<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\">"
	"<meta name=\"viewport\" content=\"width=device-width\">"
	"<title>Log in</title></head><body>\n"
	"<form method=\"post\">\n"
	"{{#error}}<p role=\"alert\">{{error}}</p>{{/error}}\n"
	"<p><label>User <input name=\"user\" autocomplete=\"username\" required></label></p>\n"
	"<p><label>Password <input name=\"password\" type=\"password\" "
	"autocomplete=\"current-password\" required></label></p>\n"
	"<input type=\"hidden\" name=\"csrf\" value=\"{{csrf}}\">\n"
	"<p><button>Log in</button></p>\n</form>\n</body></html>\n";

/* Whether a name is one a function or a variable may have. */
int ws_ident(const char *p)
{
	if (!((*p >= 'a' && *p <= 'z') || (*p >= 'A' && *p <= 'Z') || *p == '_'))
		return 0;
	for (p++; *p; p++)
		if (!((*p >= 'a' && *p <= 'z') || (*p >= 'A' && *p <= 'Z') ||
		      (*p >= '0' && *p <= '9') || *p == '_'))
			return 0;
	return 1;
}

/* Whether a value may stand in a header: no line break and no other control character. */
int ws_hdrok(const char *p)
{
	for (; *p; p++)
		if ((unsigned char)*p < 0x20 && *p != '\t')
			return 0;
	return 1;
}

/* Add one "Name: value" a route asked for with -H to a block of header lines, its value trimmed: 0, or -1 for one that cannot be sent or that webserve writes itself (a stream's Cache-Control too). */
int ws_hadd(str *ex, const char *h, int stream)
{
	static const char *own[] = { "content-length", "content-type", "location",
				     "connection", "transfer-encoding", "set-cookie",
				     "x-content-type-options", "x-frame-options",
				     "referrer-policy", "cache-control", "x-accel-buffering", 0 };
	const char *c = strchr(h, ':'), *v, *p, *e;
	size_t n;
	int i;

	if (!c || c == h) {
		lg(HIBR_LERR, "webserve: -H takes Name: value, not %s", h);
		return -1;
	}
	n = (size_t)(c - h);
	for (p = h; p < c; p++)
		if (!(isalnum((unsigned char)*p) || strchr("!#$%&'*+-.^_`|~", *p))) {
			lg(HIBR_LERR, "webserve: -H: %.*s is not a header name", (int)n, h);
			return -1;
		}
	for (i = 0; own[i]; i++)
		if (strlen(own[i]) == n && !strncasecmp(h, own[i], n) && (stream || i < 9)) {
			lg(HIBR_LERR, "webserve: -H: %.*s is written by webserve itself%s", (int)n, h,
			   i == 1 ? "; -t sets it" : i == 2 ? "; -l sets it" : "");
			return -1;
		}
	v = c + 1;
	while (*v == ' ' || *v == '\t')
		v++;
	if (!ws_hdrok(v)) {
		lg(HIBR_LERR, "webserve: -H: the value of %.*s holds a line break or a control character", (int)n, h);
		return -1;
	}
	e = v + strlen(v);
	while (e > v && (e[-1] == ' ' || e[-1] == '\t'))
		e--;
	s_add(ex, h, n);
	s_cat(ex, ": ");
	s_add(ex, v, (size_t)(e - v));
	s_cat(ex, "\r\n");
	return 0;
}

/* Replace a setting's string with a copy of v. */
void ws_keep(char **at, const char *v)
{
	free(*at);
	*at = v ? xs(v) : 0;
}

/* Whether the current request came to a route marked -a. */
int ws_isapi(sh *s)
{
	char *k = "api";
	const char *v = hibr_getp(s, "WS", &k, 1);

	return v && !strcmp(v, "1");
}

/* Answer a request with an error: JSON on an API route, a small page otherwise. */
int ws_fail(sh *s, int status, const char *text, const char *extra)
{
	str o;
	int r;

	s_init(&o);
	if (ws_isapi(s)) {
		s_cat(&o, "{\"error\":");
		{
			str q;

			s_init(&q);
			s_ch(&q, '"');
			for (; *text; text++) {
				unsigned char c = (unsigned char)*text;

				if (c == '"' || c == '\\') {
					s_ch(&q, '\\');
					s_ch(&q, c);
				} else if (c < 0x20)
					s_fmt(&q, "\\u%04x", c);
				else
					s_ch(&q, c);
			}
			s_ch(&q, '"');
			s_add(&o, q.p, q.n);
			s_free(&q);
		}
		s_cat(&o, "}\n");
		r = ws_send(status, "application/json", o.p, o.n, extra);
	} else {
		s_fmt(&o, "<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\">"
			  "<title>%d %s</title></head><body>\n<h1>%d %s</h1>\n<p>",
		      status, ws_why(status), status, ws_why(status));
		ws_esc(&o, text);
		s_cat(&o, "</p>\n</body></html>\n");
		r = ws_send(status, "text/html; charset=utf-8", o.p, o.n, extra);
	}
	s_free(&o);
	return r;
}

/* Set WS[k] to v. */
void ws_set1(sh *s, const char *k, const char *v)
{
	char *ks = (char *)k;

	hibr_setp(s, "WS", &ks, 1, v ? v : "");
}

/* Set WS[k][j] to v. */
void ws_set2(sh *s, const char *k, const char *j, const char *v)
{
	char *ks[2];

	ks[0] = (char *)k;
	ks[1] = (char *)j;
	hibr_setp(s, "WS", ks, 2, v ? v : "");
}

/* The Set-Cookie line for a cookie that lasts max seconds; 0 ends it. */
void ws_setcookie(str *o, const char *nm, const char *v, long max)
{
	s_fmt(o, "Set-Cookie: %s=%s; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=%ld\r\n",
	      nm, v, max);
}

/* The type of a static file, from its name. */
const char *ws_type(const char *p)
{
	static const char *map[] = { ".css", "text/css; charset=utf-8",
		".js", "text/javascript; charset=utf-8", ".html",
		"text/html; charset=utf-8", ".svg", "image/svg+xml", ".png",
		"image/png", ".jpg", "image/jpeg", ".ico", "image/x-icon",
		".txt", "text/plain; charset=utf-8", ".json", "application/json",
		".woff2", "font/woff2", 0 };
	const char *dot = strrchr(p, '.');
	int i;

	for (i = 0; dot && map[i]; i += 2)
		if (!strcmp(dot, map[i]))
			return map[i + 1];
	return "application/octet-stream";
}

/* The static folders, each under a prefix of its own. */
typedef struct ws_fold {
	char *pre, *dir;
} ws_fold;

static vec ws_folds;

/* Serve dir under pre, in place of what pre had. One pair was kept for all of them, and a second folder took the first one away without a word. */
void ws_stadd(const char *pre, const char *dir)
{
	size_t i, n = strlen(pre);
	ws_fold *f;

	while (n > 1 && pre[n - 1] == '/')
		n--;
	for (i = 0; i < ws_folds.n; i++) {
		f = ws_folds.p[i];
		if (strlen(f->pre) == n && !strncmp(f->pre, pre, n)) {
			ws_keep(&f->dir, dir);
			return;
		}
	}
	f = xm(sizeof *f);
	memset(f, 0, sizeof *f);
	ws_keep(&f->pre, pre);
	f->pre[n] = 0;
	ws_keep(&f->dir, dir);
	v_add(&ws_folds, f);
}

/* The folder a path is under and how long its prefix is, the longest of those that fit, or 0. */
ws_fold *ws_stfind(const char *path, size_t *pl)
{
	size_t i, n;
	ws_fold *f, *hit = 0;

	for (i = 0; i < ws_folds.n; i++) {
		f = ws_folds.p[i];
		n = strlen(f->pre);
		if (n == 1)
			n = 0;
		if (strncmp(path, f->pre, n) || path[n] != '/' || (hit && n < *pl))
			continue;
		hit = f;
		*pl = n;
	}
	return hit;
}

/* Forget every static folder. */
void ws_stfree(void)
{
	size_t i;

	for (i = 0; i < ws_folds.n; i++) {
		ws_fold *f = ws_folds.p[i];

		free(f->pre);
		free(f->dir);
		free(f);
	}
	v_free(&ws_folds);
}

/* Serve a file under a static folder, dir: the path after its prefix, decoded, each piece checked, and the real path still under the root. */
int ws_static(const char *dir, const char *rest)
{
	str dec, full, body;
	char *real = 0, *root = 0;
	const char *p, *e;
	struct stat st;
	size_t rl;
	int r;

	s_init(&dec);
	ws_pctdec(rest, strlen(rest), 0, &dec);
	for (p = dec.p; *p; p = *e ? e + 1 : e) {
		e = strchr(p, '/');
		if (!e)
			e = p + strlen(p);
		if (e == p || (e - p == 1 && *p == '.') ||
		    (e - p == 2 && p[0] == '.' && p[1] == '.') || *p == '.') {
			s_free(&dec);
			return ws_send(404, "text/plain", "not found\n", 10, 0);
		}
	}
	s_init(&full);
	s_fmt(&full, "%s/%s", dir, dec.p);
	s_free(&dec);
	root = realpath(dir, 0);
	real = realpath(full.p, 0);
	s_free(&full);
	rl = root ? strlen(root) : 0;
	if (!root || !real || strncmp(real, root, rl) || real[rl] != '/' ||
	    stat(real, &st) < 0 || !S_ISREG(st.st_mode)) {
		free(root);
		free(real);
		return ws_send(404, "text/plain", "not found\n", 10, 0);
	}
	s_init(&body);
	if (hibr_slurp(real, &body) != HIBR_OK) {
		free(root);
		free(real);
		s_free(&body);
		return ws_send(404, "text/plain", "not found\n", 10, 0);
	}
	r = ws_send(200, ws_type(real), body.p ? body.p : "", body.n,
		    "Cache-Control: max-age=300\r\n");
	free(root);
	free(real);
	s_free(&body);
	return r;
}

/* Send the login page: the script's template or the plain one, with the token the form carries and what went wrong. */
int ws_lgpage(sh *s, const char *pre, int newpre, const char *err, long retry)
{
	str t, o, why, ex;
	int r;

	s_init(&t);
	if (ws_lgtmpl && hibr_slurp(ws_lgtmpl, &t) != HIBR_OK) {
		lg(HIBR_LERR, "webserve: the login page %s cannot be read",
		   ws_lgtmpl);
		s_free(&t);
		s_init(&t);
	}
	if (!t.p)
		s_cat(&t, ws_lgdef);
	ws_set1(s, "error", err ? err : "");
	s_init(&o);
	s_init(&why);
	if (ws_render(s, t.p, t.n, "WS", pre, &o, &why) < 0) {
		lg(HIBR_LERR, "webserve: the login page: %s", why.p);
		s_free(&t);
		s_free(&o);
		s_free(&why);
		return ws_fail(s, 500, "the login page is broken", 0);
	}
	s_init(&ex);
	if (newpre)
		ws_setcookie(&ex, WS_PRE, pre, 3600);
	if (retry > 0)
		s_fmt(&ex, "Retry-After: %ld\r\n", retry);
	r = ws_send(retry > 0 ? 429 : err && *err ? 401 : 200,
		    "text/html; charset=utf-8", o.p, o.n, ex.p);
	s_free(&t);
	s_free(&o);
	s_free(&why);
	s_free(&ex);
	return r;
}

/* The login path: GET shows the form, POST checks it against the directory and starts a session. */
int ws_login(sh *s, ws_req *q)
{
	str pre, tok, why, ex;
	char *k[2];
	const char *user, *pw, *sent, *remote;
	vec groups = { 0, 0, 0 };
	ws_sess e;
	size_t i;
	int newpre = 0, r;
	long retry;

	s_init(&pre);
	if (!ws_cookie(q, WS_PRE, &pre) || strlen(pre.p) != 32) {
		pre.n = 0;
		if (!ws_token(&pre)) {
			s_free(&pre);
			return ws_fail(s, 500, "no token could be made", 0);
		}
		newpre = 1;
	}
	if (!strcmp(q->meth, "GET") || !strcmp(q->meth, "HEAD")) {
		r = ws_lgpage(s, pre.p, newpre, 0, 0);
		s_free(&pre);
		return r;
	}
	if (strcmp(q->meth, "POST")) {
		s_free(&pre);
		return ws_fail(s, 405, "the login page takes GET and POST", 0);
	}
	k[0] = "form";
	k[1] = "csrf";
	sent = hibr_getp(s, "WS", k, 2);
	if (newpre || !sent || !ws_ctequal(sent, pre.p)) {
		lg(HIBR_LWRN, "webserve: a login without its form's token was refused");
		r = ws_lgpage(s, pre.p, newpre, "Please try again.", 0);
		s_free(&pre);
		return r;
	}
	k[1] = "user";
	user = hibr_getp(s, "WS", k, 2);
	k[1] = "password";
	pw = hibr_getp(s, "WS", k, 2);
	remote = hibr_get(s, "REMOTE");
	/* Counted before the directory is asked, so attempts made at once
	   cannot all pass the check together (Gitea #694). */
	if (ws_rtake(user ? user : "", remote, &retry)) {
		lg(HIBR_LWRN, "webserve: a login as %s from %s refused: too many failed attempts, %ld s to wait",
		   user && ws_userok(user) ? user : "(not a user name)",
		   remote ? remote : "(unknown)", retry);
		r = ws_lgpage(s, pre.p, 0, "Too many failed logins. Please try again later.", retry);
		s_free(&pre);
		return r;
	}
	s_init(&why);
	r = ws_ldcheck(user ? user : "", pw ? pw : "", &groups, &why);
	ws_rgive(user ? user : "", remote, r);
	if (r) {
		lg(r == 1 ? HIBR_LINF : HIBR_LERR, "webserve: login as %s refused: %s",
		   user && ws_userok(user) ? user : "(not a user name)", why.p);
		r = ws_lgpage(s, pre.p, 0, r == 1 ? "The user name or password is wrong."
						  : "The directory cannot be reached.", 0);
		s_free(&why);
		s_free(&pre);
		for (i = 0; i < groups.n; i++)
			free(groups.p[i]);
		v_free(&groups);
		return r;
	}
	s_free(&why);
	s_init(&tok);
	if (!ws_sdir || !ws_snew(&e, user, &groups, &tok)) {
		for (i = 0; i < groups.n; i++)
			free(groups.p[i]);
		v_free(&groups);
		s_free(&tok);
		s_free(&pre);
		return ws_fail(s, 500, "no session could be kept", 0);
	}
	lg(HIBR_LINF, "webserve: %s logged in", user);
	s_init(&ex);
	ws_setcookie(&ex, WS_SID, tok.p, ws_lim[5]);
	ws_setcookie(&ex, WS_PRE, "", 0);
	s_fmt(&ex, "Location: %s\r\n", ws_lgnext ? ws_lgnext : "/");
	r = ws_send(303, "text/plain", "", 0, ex.p);
	s_free(&ex);
	s_free(&tok);
	s_free(&pre);
	ws_sfree(&e);
	for (i = 0; i < groups.n; i++)
		free(groups.p[i]);
	v_free(&groups);
	return r;
}

/* Whether a request that changes something carries the session's CSRF token, in its form or in X-CSRF-Token. */
int ws_csrfok(sh *s, ws_req *q, ws_sess *e)
{
	char *k[2];
	const char *t;

	k[0] = "form";
	k[1] = "csrf";
	t = hibr_getp(s, "WS", k, 2);
	if (!t || !*t)
		t = ws_hdr(q, "x-csrf-token");
	return t && e->csrf && ws_ctequal(t, e->csrf);
}

/* Whether a session's user is in a group. */
int ws_ingroup(ws_sess *e, const char *g)
{
	size_t i;

	for (i = 0; i < e->groups.n; i++)
		if (!strcmp((char *)e->groups.p[i], g))
			return 1;
	return 0;
}

/* Fill WS from a request: everything a route function reads. */
void ws_fill(sh *s, ws_req *q)
{
	str dp;
	const char *ct;
	size_t i;

	hibr_run(s, "unset WS; declare -gA WS");
	s_init(&dp);
	ws_pctdec(q->path, strlen(q->path), 0, &dp);
	ws_set1(s, "method", q->meth);
	ws_set1(s, "path", dp.p);
	ws_set1(s, "target", q->target);
	s_free(&dp);
	for (i = 0; i < q->hn.n; i++)
		ws_set2(s, "header", q->hn.p[i], q->hv.p[i]);
	ws_fields(s, q->query, strlen(q->query), "query");
	ct = ws_hdr(q, "content-type");
	if (ct && !strncmp(ct, "application/x-www-form-urlencoded", 33))
		ws_fields(s, q->body, q->blen, "form");
	{
		str b;

		s_init(&b);
		s_add(&b, q->body ? q->body : "", q->blen);
		if (!b.p)
			s_cat(&b, "");
		ws_set1(s, "body", b.p);
		s_free(&b);
	}
}

/* Read one request and answer it, through a route or the module's own pages: 0 when none came. */
int ws_serve1(sh *s)
{
	ws_req q;
	ws_sess e;
	ws_route *r;
	vec pn = { 0, 0, 0 }, pv = { 0, 0, 0 };
	str tok, num, dv;
	int st, other = 0, have;
	size_t i, pl = 0;
	ws_fold *fold;
	char *k;

	ws_sent = 0;
	ws_head = 0;
	st = ws_read(&q, ws_in);
	if (st < 0) {
		ws_reqfree(&q);
		return 0;
	}
	if (st || !ws_kreq(&q))
		ws_shut = 1;
	if (st) {
		lg(HIBR_LINF, "webserve: a request refused, %d %s", st, ws_why(st));
		ws_fail(s, st, ws_why(st), 0);
		ws_reqfree(&q);
		return 1;
	}
	ws_head = !strcmp(q.meth, "HEAD");
	ws_fill(s, &q);
	if ((!strcmp(q.meth, "GET") || !strcmp(q.meth, "HEAD")) &&
	    (fold = ws_stfind(q.path, &pl))) {
		ws_static(fold->dir, q.path + pl + 1);
		ws_reqfree(&q);
		return 1;
	}
	memset(&e, 0, sizeof e);
	s_init(&tok);
	have = ws_cookie(&q, WS_SID, &tok) && ws_sload(&e, tok.p);
	s_free(&tok);
	if (ws_lgpath && !strcmp(q.path, ws_lgpath)) {
		ws_login(s, &q);
		goto done;
	}
	if (ws_lopath && !strcmp(q.path, ws_lopath)) {
		if (strcmp(q.meth, "POST"))
			ws_fail(s, 405, "log out with a POST", 0);
		else if (have && !ws_csrfok(s, &q, &e))
			ws_fail(s, 403, "the form's token does not match", 0);
		else {
			str ex;

			if (have)
				ws_sdrop(&e);
			s_init(&ex);
			ws_setcookie(&ex, WS_SID, "", 0);
			s_fmt(&ex, "Location: %s\r\n", ws_lgpath ? ws_lgpath : "/");
			ws_send(303, "text/plain", "", 0, ex.p);
			s_free(&ex);
		}
		goto done;
	}
	r = ws_match(q.meth, q.path, &pn, &pv, &other);
	if (!r) {
		ws_fail(s, other ? 405 : 404, other ? "that method is not taken here"
						    : "nothing is here", 0);
		goto done;
	}
	if (r->api)
		ws_set1(s, "api", "1");
	if (!r->open && !have) {
		if (r->api || !ws_lgpath)
			ws_fail(s, 401, "log in first", 0);
		else {
			str ex;

			s_init(&ex);
			s_fmt(&ex, "Location: %s\r\n", ws_lgpath);
			ws_send(303, "text/plain", "", 0, ex.p);
			s_free(&ex);
		}
		goto done;
	}
	if (r->grp && (!have || !ws_ingroup(&e, r->grp))) {
		ws_fail(s, 403, "this needs a group you are not in", 0);
		goto done;
	}
	if (have && strcmp(q.meth, "GET") && strcmp(q.meth, "HEAD") &&
	    strcmp(q.meth, "OPTIONS") && !ws_csrfok(s, &q, &e)) {
		lg(HIBR_LWRN, "webserve: %s %s without the session's token, refused",
		   q.meth, q.path);
		ws_fail(s, 403, "the form's token does not match", 0);
		goto done;
	}
	for (i = 0; i < pn.n; i++) {
		s_init(&dv);
		ws_pctdec(pv.p[i], strlen(pv.p[i]), 0, &dv);
		ws_set2(s, "param", pn.p[i], dv.p);
		s_free(&dv);
	}
	if (have) {
		ws_set1(s, "user", e.user);
		ws_set1(s, "csrf", e.csrf);
		for (i = 0; i < e.groups.n; i++) {
			s_init(&num);
			s_num(&num, (long)i);
			ws_set2(s, "groups", num.p, e.groups.p[i]);
			s_free(&num);
		}
		if (utimensat(AT_FDCWD, e.file, 0, 0) < 0)
			lg(HIBR_LDBG, "webserve: the session ended while this request ran");
	}
	k = r->fn;
	ws_curq = &q;
	ws_cure = have ? &e : 0;
	hibr_run(s, k);
	ws_oclose();
	ws_curq = 0;
	ws_cure = 0;
	if (!ws_sent) {
		lg(HIBR_LERR, "webserve: %s answered nothing for %s %s", r->fn,
		   q.meth, q.path);
		ws_shut = 1;
		ws_fail(s, 500, "the page answered nothing", 0);
	}
done:
	for (i = 0; i < pn.n; i++) {
		free(pn.p[i]);
		free(pv.p[i]);
	}
	v_free(&pn);
	v_free(&pv);
	ws_sfree(&e);
	ws_reqfree(&q);
	return 1;
}

/* webserve serve: answer the request on standard input, and those that follow it on a connection that is kept. WS is taken away after each, so a request that cannot be read is not answered as the one before it was. */
int ws_serve(sh *s)
{
	long n;

	if (!ws_kbegin()) {
		ws_shut = 1;
		ws_serve1(s);
		return HIBR_OK;
	}
	for (n = 1;; n++) {
		ws_shut = n >= ws_lim[WS_LKEEPN];
		if (!ws_serve1(s) || ws_shut || s->quit)
			break;
		fflush(stdout);
		hibr_run(s, "unset WS");
		if (!ws_kwait())
			break;
	}
	lg(HIBR_LDBG, "webserve: a connection ends after %ld request(s)", n);
	ws_kdone();
	return HIBR_OK;
}

/* webserve on METHOD PATTERN FUNCTION [-g group] [-a] [-o]. */
int ws_on(sh *s, int ac, char **av)
{
	ws_route *r;
	int i;

	(void)s;
	if (ac < 5) {
		lg(HIBR_LERR, "usage: webserve on METHOD /path/{param} function [-g group] [-a] [-o]");
		return 2;
	}
	if (!ws_ident(av[4])) {
		lg(HIBR_LERR, "webserve on: %s is not a function's name", av[4]);
		return 2;
	}
	r = xm(sizeof *r);
	memset(r, 0, sizeof *r);
	if (!ws_rparse(r, av[2], av[3])) {
		lg(HIBR_LERR, "webserve on: %s is not a pattern webserve matches", av[3]);
		free(r);
		return 2;
	}
	r->fn = xs(av[4]);
	for (i = 5; i < ac; i++) {
		if (!strcmp(av[i], "-g") && i + 1 < ac)
			r->grp = xs(av[++i]);
		else if (!strcmp(av[i], "-a"))
			r->api = 1;
		else if (!strcmp(av[i], "-o"))
			r->open = 1;
		else {
			lg(HIBR_LERR, "webserve on: %s is not an option", av[i]);
			return 2;
		}
	}
	v_add(&ws_routes, r);
	return HIBR_OK;
}

/* webserve sessions DIR: where sessions are kept, made 0700 and refused if anyone else may read it. */
int ws_sessions(int ac, char **av)
{
	struct stat st;

	if (ac < 3) {
		lg(HIBR_LERR, "usage: webserve sessions DIR");
		return 2;
	}
	if (mkdir(av[2], 0700) < 0 && errno != EEXIST) {
		lg(HIBR_LERR, "webserve sessions: %s: %s", av[2], strerror(errno));
		return HIBR_FAIL;
	}
	if (stat(av[2], &st) < 0 || !S_ISDIR(st.st_mode) ||
	    st.st_uid != geteuid() || (st.st_mode & 077)) {
		lg(HIBR_LERR, "webserve sessions: %s must be a folder of this user's that nobody else may read (0700)",
		   av[2]);
		return HIBR_FAIL;
	}
	ws_keep(&ws_sdir, av[2]);
	return HIBR_OK;
}

/* Whether an address begins with this scheme and host and nothing more of a host name: a port, a path or the end follows. */
int ws_hostis(const char *u, const char *pre)
{
	size_t n = strlen(pre);

	return !strncmp(u, pre, n) && (!u[n] || u[n] == ':' || u[n] == '/');
}

/* Whether a template takes the user's name once, as %s, and has no other %. */
int ws_onepct(const char *f)
{
	const char *pct = strstr(f, "%s");

	return pct && !strstr(pct + 2, "%s") && strchr(f, '%') == pct;
}

/* The service account's password, from a file of this user's that nobody else may read: one line, its newline taken off. Never logged. */
char *ws_svcpw(const char *path)
{
	struct stat st;
	char *b;
	ssize_t n;
	int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);

	if (fd < 0) {
		lg(HIBR_LERR, "webserve ldap: %s: %s", path, strerror(errno));
		return 0;
	}
	if (fstat(fd, &st) < 0 || !S_ISREG(st.st_mode) || st.st_uid != geteuid() ||
	    (st.st_mode & 077) || st.st_size > 4096) {
		lg(HIBR_LERR, "webserve ldap: %s must be a file of this user's that nobody else may read (0600)",
		   path);
		close(fd);
		return 0;
	}
	b = xm((size_t)st.st_size + 1);
	while ((n = read(fd, b, (size_t)st.st_size)) < 0 && errno == EINTR)
		;
	close(fd);
	if (n < 0)
		n = 0;
	b[n] = 0;
	if (n && b[n - 1] == '\n')
		b[--n] = 0;
	if (n && b[n - 1] == '\r')
		b[--n] = 0;
	if (!n || memchr(b, '\n', (size_t)n) || strlen(b) != (size_t)n) {
		lg(HIBR_LERR, "webserve ldap: %s must hold one password, one line, not empty: an empty one binds as nobody",
		   path);
		memset(b, 0, (size_t)st.st_size + 1);
		free(b);
		return 0;
	}
	return b;
}

/* webserve ldap url URL (user 'cn=%s,...' | find BASE filter '(uid=%s)' as BINDDN passfile FILE) [group BASE]: the directory logins are checked against. */
int ws_ldap(int ac, char **av)
{
	int i;
	const char *u = 0, *f = 0, *g = 0, *fb = 0, *ff = 0, *as = 0, *pf = 0;
	char *pw = 0;

	for (i = 2; i + 1 < ac; i += 2) {
		if (!strcmp(av[i], "url"))
			u = av[i + 1];
		else if (!strcmp(av[i], "user"))
			f = av[i + 1];
		else if (!strcmp(av[i], "group"))
			g = av[i + 1];
		else if (!strcmp(av[i], "find"))
			fb = av[i + 1];
		else if (!strcmp(av[i], "filter"))
			ff = av[i + 1];
		else if (!strcmp(av[i], "as"))
			as = av[i + 1];
		else if (!strcmp(av[i], "passfile"))
			pf = av[i + 1];
		else {
			lg(HIBR_LERR, "webserve ldap: %s is not a setting (url, user, find, filter, as, passfile, group)", av[i]);
			return 2;
		}
	}
	if (i != ac || !u || (!f == !fb) || (fb && (!ff || !as || !pf)) ||
	    (!fb && (ff || as || pf))) {
		lg(HIBR_LERR, "usage: webserve ldap url URL user 'cn=%%s,ou=...' [group BASE], or url URL find BASE filter '(uid=%%s)' as BINDDN passfile FILE [group BASE]");
		return 2;
	}
	if (!ws_onepct(f ? f : ff)) {
		lg(HIBR_LERR, "webserve ldap: the user's name goes in once, as %%s");
		return 2;
	}
	if (fb && (!*fb || !*as)) {
		lg(HIBR_LERR, "webserve ldap: the search base and the account searched as must not be empty: an empty account binds as nobody");
		return 2;
	}
	if (strncmp(u, "ldaps://", 8) && strncmp(u, "ldapi://", 8) &&
	    !ws_hostis(u, "ldap://127.0.0.1") && !ws_hostis(u, "ldap://localhost") &&
	    !ws_hostis(u, "ldap://[::1]")) {
		lg(HIBR_LERR, "webserve ldap: %s would send passwords in the clear; use ldaps://, or ldap:// to this machine",
		   u);
		return 2;
	}
	if (pf && !(pw = ws_svcpw(pf)))
		return HIBR_FAIL;
	ws_keep(&ws_lurl, u);
	ws_keep(&ws_luser, f);
	ws_keep(&ws_lgbase, g);
	ws_keep(&ws_lfind, fb);
	ws_keep(&ws_lfilter, ff);
	ws_keep(&ws_lsvc, as);
	ws_svcforget();
	ws_lsvcpw = pw;
	lg(HIBR_LDBG, "webserve: logins %s", fb ? "found by a search as the service account, then bound" : "bound by the name template");
	return HIBR_OK;
}

/* webserve limit NAME VALUE. */
int ws_limit(int ac, char **av)
{
	int i;
	char *e;
	long v, n = 0;

	if (ac == 5 && !strcmp(av[2], "keep")) {
		n = strtol(av[4], &e, 10);
		if (*e || n < 1) {
			lg(HIBR_LERR, "webserve limit: %s is not a positive number", av[4]);
			return 2;
		}
	} else if (ac != 4) {
		lg(HIBR_LERR, "usage: webserve limit head|headers|body|secs|idle|life|sessions|logins|loginsecs|loginaddrs|streams|sessionstreams|slow|beat|eventlog|kept VALUE, or keep SECONDS [COUNT]");
		return 2;
	}
	v = strtol(av[3], &e, 10);
	if (!av[3][0] || *e || v < (strcmp(av[2], "keep") ? 1 : 0)) {
		lg(HIBR_LERR, "webserve limit: %s is not a positive number", av[3]);
		return 2;
	}
	if (!strcmp(av[2], "keep") && v && ws_ksetup() != HIBR_OK)
		return HIBR_FAIL;
	if (n)
		ws_lim[WS_LKEEPN] = n;
	for (i = 0; ws_limnm[i]; i++)
		if (!strcmp(ws_limnm[i], av[2])) {
			ws_lim[i] = v;
			return HIBR_OK;
		}
	lg(HIBR_LERR, "webserve limit: %s is not a limit", av[2]);
	return 2;
}

/* Read -s STATUS -l LOCATION -t TYPE and each -H HEADER from av at i onwards, the headers into ex: 0, or 2 for a bad option. */
int ws_opts(char **av, int ac, int i, int *status, const char **loc,
	    const char **type, str *ex)
{
	for (; i < ac; i++) {
		if (!strcmp(av[i], "-s") && i + 1 < ac)
			*status = atoi(av[++i]);
		else if (!strcmp(av[i], "-l") && i + 1 < ac)
			*loc = av[++i];
		else if (!strcmp(av[i], "-t") && i + 1 < ac)
			*type = av[++i];
		else if (!strcmp(av[i], "-H") && i + 1 < ac) {
			if (ws_hadd(ex, av[++i], 0) < 0)
				return 2;
		} else {
			lg(HIBR_LERR, "webserve: %s is not an option here", av[i]);
			return 2;
		}
	}
	if (*status < 100 || *status > 599 || (*loc && !ws_hdrok(*loc)) ||
	    (*type && !ws_hdrok(*type))) {
		lg(HIBR_LERR, "webserve: a status, location or type that cannot be sent");
		return 2;
	}
	return 0;
}

/* webserve page TEMPLATE MAP [-s status]. */
int ws_page(sh *s, int ac, char **av)
{
	str t, o, why;
	char *k = "csrf";
	int status = 200, r;
	const char *loc = 0, *type = 0;

	str ex;

	if (ac < 4 || !ws_ident(av[3])) {
		lg(HIBR_LERR, "usage: webserve page TEMPLATE MAP [-s status] [-t type] [-H header]...");
		return 2;
	}
	s_init(&ex);
	if (ws_opts(av, ac, 4, &status, &loc, &type, &ex)) {
		s_free(&ex);
		return 2;
	}
	s_init(&t);
	if (hibr_slurp(av[2], &t) != HIBR_OK) {
		lg(HIBR_LERR, "webserve page: %s cannot be read", av[2]);
		s_free(&t);
		ws_fail(s, 500, "a page is missing", 0);
		return HIBR_FAIL;
	}
	s_init(&o);
	s_init(&why);
	if (ws_render(s, t.p ? t.p : "", t.n, av[3], hibr_getp(s, "WS", &k, 1),
		      &o, &why) < 0) {
		lg(HIBR_LERR, "webserve page: %s: %s", av[2], why.p);
		ws_fail(s, 500, "a page is broken", 0);
		r = HIBR_FAIL;
	} else
		r = ws_send(status, type ? type : "text/html; charset=utf-8", o.p,
			    o.n, ex.p) < 0 ? HIBR_FAIL : HIBR_OK;
	s_free(&ex);
	s_free(&t);
	s_free(&o);
	s_free(&why);
	return r;
}

/* webserve json MAP [-s status]: the map as JSON, through the shell's own json emit, so its types are kept. */
int ws_json(sh *s, int ac, char **av)
{
	char *jv[3];
	int status = 200, ob, r;
	const char *loc = 0, *type = 0, *v;
	str o;

	str ex;

	if (ac < 3 || !ws_ident(av[2])) {
		lg(HIBR_LERR, "usage: webserve json MAP [-s status] [-H header]...");
		return 2;
	}
	s_init(&ex);
	if (ws_opts(av, ac, 3, &status, &loc, &type, &ex)) {
		s_free(&ex);
		return 2;
	}
	jv[0] = "json";
	jv[1] = "emit";
	jv[2] = av[2];
	ob = s->bind;
	s->bind = 1;
	r = b_json(s, 3, jv);
	s->bind = ob;
	if (r != HIBR_OK) {
		s_free(&ex);
		ws_fail(s, 500, "an answer could not be made", 0);
		return HIBR_FAIL;
	}
	v = hibr_get(s, "RET");
	s_init(&o);
	s_cat(&o, v ? v : "null");
	s_ch(&o, '\n');
	r = ws_send(status, "application/json", o.p, o.n, ex.p) < 0 ? HIBR_FAIL : HIBR_OK;
	s_free(&o);
	s_free(&ex);
	return r;
}

/* webserve reply STATUS BODY [-l location] [-t type]. */
int ws_reply(int ac, char **av)
{
	int status;
	const char *loc = 0, *type = 0;
	str ex;
	int r;

	if (ac < 4) {
		lg(HIBR_LERR, "usage: webserve reply STATUS BODY [-l location] [-t type] [-H header]...");
		return 2;
	}
	status = atoi(av[2]);
	s_init(&ex);
	if (ws_opts(av, ac, 4, &status, &loc, &type, &ex)) {
		s_free(&ex);
		return 2;
	}
	if (loc)
		s_fmt(&ex, "Location: %s\r\n", loc);
	r = ws_send(status, type ? type : "text/plain; charset=utf-8", av[3],
		    strlen(av[3]), ex.p) < 0 ? HIBR_FAIL : HIBR_OK;
	s_free(&ex);
	return r;
}

/* webserve error STATUS TEXT [-H header]...: a small page, or JSON on an -a route. */
int ws_errverb(sh *s, int ac, char **av)
{
	str ex;
	int i, r;

	if (ac < 4) {
		lg(HIBR_LERR, "usage: webserve error STATUS TEXT [-H header]...");
		return 2;
	}
	s_init(&ex);
	for (i = 4; i < ac; i += 2) {
		if (strcmp(av[i], "-H") || i + 1 >= ac) {
			lg(HIBR_LERR, "usage: webserve error STATUS TEXT [-H header]...");
			s_free(&ex);
			return 2;
		}
		if (ws_hadd(&ex, av[i + 1], 0) < 0) {
			s_free(&ex);
			return 2;
		}
	}
	r = ws_fail(s, atoi(av[2]) >= 100 && atoi(av[2]) <= 599 ? atoi(av[2]) : 500,
		    av[3], ex.p) < 0 ? HIBR_FAIL : HIBR_OK;
	s_free(&ex);
	return r;
}

/* The module's one command. */
int ws_bi(sh *s, int ac, char **av)
{
	const char *sub = ac > 1 ? av[1] : "";
	str o;

	if (!strcmp(sub, "serve"))
		return ws_serve(s);
	if (!strcmp(sub, "on"))
		return ws_on(s, ac, av);
	if (!strcmp(sub, "page"))
		return ws_page(s, ac, av);
	if (!strcmp(sub, "json"))
		return ws_json(s, ac, av);
	if (!strcmp(sub, "reply"))
		return ws_reply(ac, av);
	if (!strcmp(sub, "error"))
		return ws_errverb(s, ac, av);
	if (!strcmp(sub, "escape")) {
		if (ac != 3) {
			lg(HIBR_LERR, "usage: webserve escape TEXT");
			return 2;
		}
		s_init(&o);
		ws_esc(&o, av[2]);
		hibr_ret(s, o.p);
		if (!s->bind)
			printf("%s\n", o.p);
		s_free(&o);
		return HIBR_OK;
	}
	if (!strcmp(sub, "static")) {
		if (ac != 4 || av[2][0] != '/') {
			lg(HIBR_LERR, "usage: webserve static /PREFIX DIR");
			return 2;
		}
		ws_stadd(av[2], av[3]);
		return HIBR_OK;
	}
	if (!strcmp(sub, "login")) {
		if (ac < 4 || av[2][0] != '/' || av[3][0] != '/' || !ws_hdrok(av[3]) ||
		    (ac != 4 && (ac != 6 || strcmp(av[4], "-t")))) {
			lg(HIBR_LERR, "usage: webserve login /PATH /NEXT [-t TEMPLATE]");
			return 2;
		}
		ws_keep(&ws_lgpath, av[2]);
		ws_keep(&ws_lgnext, av[3]);
		ws_keep(&ws_lgtmpl, ac == 6 ? av[5] : 0);
		return HIBR_OK;
	}
	if (!strcmp(sub, "logout")) {
		if (ac != 3 || av[2][0] != '/') {
			lg(HIBR_LERR, "usage: webserve logout /PATH");
			return 2;
		}
		ws_keep(&ws_lopath, av[2]);
		return HIBR_OK;
	}
	if (!strcmp(sub, "sessions"))
		return ws_sessions(ac, av);
	if (!strcmp(sub, "ldap"))
		return ws_ldap(ac, av);
	if (!strcmp(sub, "limit"))
		return ws_limit(ac, av);
	if (!strcmp(sub, "events"))
		return ws_events(ac, av);
	if (!strcmp(sub, "event"))
		return ws_event(s, ac, av);
	if (!strcmp(sub, "stream"))
		return ws_stream(s, ac, av);
	if (!strcmp(sub, "streams"))
		return ws_streams(ac, av);
	if (!strcmp(sub, "open"))
		return ws_open(s, ac, av);
	if (!strcmp(sub, "send"))
		return ws_ssend(ac, av);
	if (!strcmp(sub, "wait"))
		return ws_swait(ac, av);
	lg(HIBR_LERR, "usage: webserve on|static|login|logout|sessions|ldap|limit|serve|page|json|reply|error|escape|events|event|stream|streams|open|send|wait");
	return 2;
}

/* Let go of everything the module holds. */
void ws_fini(sh *s)
{
	size_t i, j;
	ws_route *r;

	(void)s;
	for (i = 0; i < ws_routes.n; i++) {
		r = ws_routes.p[i];
		for (j = 0; j < r->seg.n; j++)
			free(r->seg.p[j]);
		v_free(&r->seg);
		free(r->meth);
		free(r->pat);
		free(r->fn);
		free(r->grp);
		free(r);
	}
	v_free(&ws_routes);
	ws_keep(&ws_sdir, 0);
	ws_keep(&ws_edir, 0);
	ws_stfree();
	ws_keep(&ws_lgpath, 0);
	ws_keep(&ws_lgnext, 0);
	ws_keep(&ws_lopath, 0);
	ws_keep(&ws_lgtmpl, 0);
	ws_keep(&ws_lurl, 0);
	ws_keep(&ws_luser, 0);
	ws_keep(&ws_lgbase, 0);
	ws_keep(&ws_lfind, 0);
	ws_keep(&ws_lfilter, 0);
	ws_keep(&ws_lsvc, 0);
	ws_svcforget();
	ws_kend();
}

const hibr_bi ws_bis[] = {
	{ "webserve", ws_bi, "serve a small web app from a listen -f handler: routes, sessions, LDAP login, templates" },
	HIBR_BI_END
};

HIBR_MODULE("webserve", "0.1", "the verbs a listen -f handler serves a web app with",
	    ws_bis, 0, ws_fini);
