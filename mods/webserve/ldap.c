#include "ws.h"
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>

char *ws_lurl, *ws_luser, *ws_lgbase, *ws_lfind, *ws_lfilter, *ws_lsvc, *ws_lsvcpw;

/* libldap's own shapes, declared here so the module needs no headers to build: a counted value, and the handles it hands out. */
typedef struct ws_bv { unsigned long len; char *val; } ws_bv;
typedef void ws_ld;
typedef void ws_lm;

#ifndef WS_LDOPT
#define WS_LDOPT_PROTO 0x0011
#define WS_LDOPT_NETTIME 0x5005
#define WS_LDOPT_TIME 0x5002
#define WS_LDBADCRED 49
#define WS_LDSUBTREE 2
#define WS_LDOPT_REQCERT 0x6006
#define WS_LDOPT_NEWCTX 0x600f
#define WS_LDTLS_DEMAND 2
#define WS_LDSIZELIMIT 4
#endif

static void *ws_ldh;
static int (*ld_init)(ws_ld **, const char *);
static int (*ld_set)(ws_ld *, int, const void *);
static int (*ld_bind)(ws_ld *, const char *, const char *, ws_bv *, void **,
		      void **, ws_bv **);
static int (*ld_search)(ws_ld *, const char *, int, const char *, char **,
			int, void **, void **, struct timeval *, int, ws_lm **);
static ws_lm *(*ld_first)(ws_ld *, ws_lm *);
static ws_lm *(*ld_next)(ws_ld *, ws_lm *);
static ws_bv **(*ld_vals)(ws_ld *, ws_lm *, const char *);
static void (*ld_valfree)(ws_bv **);
static int (*ld_msgfree)(ws_lm *);
static int (*ld_unbind)(ws_ld *, void **, void **);
static char *(*ld_err)(int);
static char *(*ld_getdn)(ws_ld *, ws_lm *);
static void (*ld_memfree)(void *);

/* Forget the service account's password, its bytes cleared first. */
void ws_svcforget(void)
{
	if (!ws_lsvcpw)
		return;
	memset(ws_lsvcpw, 0, strlen(ws_lsvcpw));
	free(ws_lsvcpw);
	ws_lsvcpw = 0;
}

/* Open libldap on first use: 1 when every function it needs was found. */
int ws_ldopen(str *why)
{
	static const char *names[] = { "libldap.so.2", "libldap-2.5.so.0",
		"libldap-2.4.so.2", "libldap.dylib", "libldap.so", 0 };
	int i;

	if (ld_bind)
		return 1;
	for (i = 0; names[i] && !ws_ldh; i++)
		ws_ldh = dlopen(names[i], RTLD_NOW | RTLD_LOCAL);
	if (!ws_ldh) {
		s_cat(why, "libldap is not installed");
		return 0;
	}
	*(void **)&ld_init = dlsym(ws_ldh, "ldap_initialize");
	*(void **)&ld_set = dlsym(ws_ldh, "ldap_set_option");
	*(void **)&ld_bind = dlsym(ws_ldh, "ldap_sasl_bind_s");
	*(void **)&ld_search = dlsym(ws_ldh, "ldap_search_ext_s");
	*(void **)&ld_first = dlsym(ws_ldh, "ldap_first_entry");
	*(void **)&ld_next = dlsym(ws_ldh, "ldap_next_entry");
	*(void **)&ld_vals = dlsym(ws_ldh, "ldap_get_values_len");
	*(void **)&ld_valfree = dlsym(ws_ldh, "ldap_value_free_len");
	*(void **)&ld_msgfree = dlsym(ws_ldh, "ldap_msgfree");
	*(void **)&ld_unbind = dlsym(ws_ldh, "ldap_unbind_ext_s");
	*(void **)&ld_err = dlsym(ws_ldh, "ldap_err2string");
	*(void **)&ld_getdn = dlsym(ws_ldh, "ldap_get_dn");
	*(void **)&ld_memfree = dlsym(ws_ldh, "ldap_memfree");
	if (!ld_init || !ld_set || !ld_search || !ld_first || !ld_next ||
	    !ld_vals || !ld_valfree || !ld_msgfree || !ld_unbind || !ld_err ||
	    !ld_getdn || !ld_memfree ||
	    !dlsym(ws_ldh, "ldap_sasl_bind_s")) {
		ld_bind = 0;
		s_cat(why, "libldap lacks a function webserve needs");
		return 0;
	}
	return 1;
}

/* A value escaped for a distinguished name's attribute (RFC 4514). */
void ws_dnesc(str *o, const char *p)
{
	size_t i, n = strlen(p);

	for (i = 0; i < n; i++) {
		unsigned char c = (unsigned char)p[i];

		if (strchr(",+\"\\<>;=", c) || (i == 0 && (c == ' ' || c == '#')) ||
		    (i == n - 1 && c == ' '))
			s_fmt(o, "\\%02x", c);
		else if (c < 0x20)
			s_fmt(o, "\\%02x", c);
		else
			s_ch(o, c);
	}
}

/* A value escaped for a search filter (RFC 4515). */
void ws_fesc(str *o, const char *p)
{
	for (; *p; p++) {
		unsigned char c = (unsigned char)*p;

		if (c == '*' || c == '(' || c == ')' || c == '\\' || c < 0x20)
			s_fmt(o, "\\%02x", c);
		else
			s_ch(o, c);
	}
}

/* Whether a user name is one webserve will try: not empty, not too long, no control characters. */
int ws_userok(const char *u)
{
	size_t n = strlen(u);

	if (!n || n > 256)
		return 0;
	for (; *u; u++)
		if ((unsigned char)*u < 0x20 || *u == 0x7f)
			return 0;
	return 1;
}

/* The user's DN found by a search as the service account (Gitea #687): bound as it, the filter given the escaped name, and exactly one entry taken. 0 found, 1 nobody, 2 when it cannot be told -- several entries, or the directory refusing the account. */
int ws_ldfind(ws_ld *ld, const char *user, struct timeval *tv, str *dn, str *why)
{
	ws_lm *res = 0, *e;
	ws_bv cred;
	str f;
	char *attrs[2], *d;
	const char *pct = strstr(ws_lfilter, "%s");
	int r, n = 0;

	cred.val = ws_lsvcpw;
	cred.len = strlen(ws_lsvcpw);
	r = ld_bind(ld, ws_lsvc, 0, &cred, 0, 0, 0);
	if (r) {
		s_fmt(why, "the directory refused webserve's own account: %s", ld_err(r));
		return 2;
	}
	s_init(&f);
	s_add(&f, ws_lfilter, (size_t)(pct - ws_lfilter));
	ws_fesc(&f, user);
	s_cat(&f, pct + 2);
	attrs[0] = "1.1";
	attrs[1] = 0;
	r = ld_search(ld, ws_lfind, WS_LDSUBTREE, f.p, attrs, 0, 0, 0, tv, 2, &res);
	s_free(&f);
	if (r && r != WS_LDSIZELIMIT) {
		s_fmt(why, "the directory could not be searched: %s", ld_err(r));
		if (res)
			ld_msgfree(res);
		return 2;
	}
	for (e = res ? ld_first(ld, res) : 0; e; e = ld_next(ld, e))
		n++;
	if (n == 1 && r == 0) {
		d = ld_getdn(ld, ld_first(ld, res));
		if (d && *d)
			s_cat(dn, d);
		if (d)
			ld_memfree(d);
	}
	if (res)
		ld_msgfree(res);
	if (!n) {
		s_cat(why, "the user name or password is wrong");
		lg(HIBR_LDBG, "webserve: no entry is %s", user);
		return 1;
	}
	if (n > 1 || r) {
		s_cat(why, "the user name names more than one entry");
		lg(HIBR_LWRN, "webserve: %s names more than one entry under %s; nobody is logged in as it", user, ws_lfind);
		return 2;
	}
	if (!dn->n) {
		s_cat(why, "the directory gave the user no name");
		return 2;
	}
	lg(HIBR_LDBG, "webserve: %s is %s", user, dn->p);
	return 0;
}

/* A group entry with no cn is named by its own first RDN's value -- glauth's ou=staff,ou=groups (Gitea #687). Only a plain value is taken; one with an escape in it is skipped rather than half read. */
void ws_rdnname(ws_ld *ld, ws_lm *e, vec *groups)
{
	char *d = ld_getdn(ld, e), *eq, *end;

	if (!d)
		return;
	eq = strchr(d, '=');
	end = eq ? eq + strcspn(eq, ",+\\") : 0;
	if (eq && end > eq + 1 && (!*end || *end == ',')) {
		char *g = xm((size_t)(end - eq));

		memcpy(g, eq + 1, (size_t)(end - eq - 1));
		g[end - eq - 1] = 0;
		v_add(groups, g);
	}
	ld_memfree(d);
}

/* Check a user's password with a bind as that user, and read their groups: 0 yes, 1 no, 2 when the directory cannot be asked. */
int ws_ldcheck(const char *user, const char *pw, vec *groups, str *why)
{
	ws_ld *ld = 0;
	ws_lm *res = 0, *e;
	ws_bv cred, **cn;
	str dn, f;
	struct timeval tv;
	int r, v3 = 3, k, demand = WS_LDTLS_DEMAND, zero = 0;
	char *attrs[2];
	const char *pct;

	if (!ws_lurl || (!ws_luser && !(ws_lfind && ws_lsvcpw))) {
		s_cat(why, "no directory: webserve ldap url ... user ... first");
		return 2;
	}
	if (!pw || !*pw) {
		s_cat(why, "a password is required");
		return 1;
	}
	if (!ws_userok(user)) {
		s_cat(why, "not a user name");
		return 1;
	}
	if (!ws_ldopen(why))
		return 2;
	s_init(&dn);
	if (ws_luser) {
		pct = strstr(ws_luser, "%s");
		s_add(&dn, ws_luser, (size_t)(pct - ws_luser));
		ws_dnesc(&dn, user);
		s_cat(&dn, pct + 2);
	}
	if (ld_set(0, WS_LDOPT_REQCERT, &demand) || ld_set(0, WS_LDOPT_NEWCTX, &zero)) {
		s_cat(why, "libldap would not promise to check the directory's certificate");
		s_free(&dn);
		return 2;
	}
	lg(HIBR_LDBG, "webserve: the directory's certificate is demanded, whatever ldap.conf says");
	r = ld_init(&ld, ws_lurl);
	if (r || !ld) {
		s_fmt(why, "the directory address is not usable: %s", ld_err(r));
		s_free(&dn);
		return 2;
	}
	tv.tv_sec = ws_lim[3];
	tv.tv_usec = 0;
	ld_set(ld, WS_LDOPT_PROTO, &v3);
	ld_set(ld, WS_LDOPT_NETTIME, &tv);
	ld_set(ld, WS_LDOPT_TIME, &tv);
	if (ws_lfind && (r = ws_ldfind(ld, user, &tv, &dn, why))) {
		ld_unbind(ld, 0, 0);
		s_free(&dn);
		return r;
	}
	cred.val = (char *)pw;
	cred.len = strlen(pw);
	r = ld_bind(ld, dn.p, 0, &cred, 0, 0, 0);
	if (r) {
		s_cat(why, r == WS_LDBADCRED ? "the user name or password is wrong"
					     : ld_err(r));
		ld_unbind(ld, 0, 0);
		s_free(&dn);
		return r == WS_LDBADCRED ? 1 : 2;
	}
	if (ws_lgbase) {
		s_init(&f);
		s_cat(&f, "(|(memberUid=");
		ws_fesc(&f, user);
		s_cat(&f, ")(member=");
		ws_fesc(&f, dn.p);
		s_cat(&f, ")(uniqueMember=");
		ws_fesc(&f, dn.p);
		s_cat(&f, "))");
		attrs[0] = "cn";
		attrs[1] = 0;
		r = ld_search(ld, ws_lgbase, WS_LDSUBTREE, f.p, attrs, 0, 0, 0,
			      &tv, 1000, &res);
		if (r)
			lg(HIBR_LWRN, "webserve: the groups of %s cannot be read: %s",
			   user, ld_err(r));
		for (e = r ? 0 : ld_first(ld, res); e; e = ld_next(ld, e)) {
			cn = ld_vals(ld, e, "cn");
			for (k = 0; cn && cn[k]; k++) {
				char *g = xm(cn[k]->len + 1);

				memcpy(g, cn[k]->val, cn[k]->len);
				g[cn[k]->len] = 0;
				v_add(groups, g);
			}
			if (cn)
				ld_valfree(cn);
			else
				ws_rdnname(ld, e, groups);
		}
		if (res)
			ld_msgfree(res);
		s_free(&f);
	}
	ld_unbind(ld, 0, 0);
	s_free(&dn);
	return 0;
}
