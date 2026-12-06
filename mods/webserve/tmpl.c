#include "ws.h"
#include <stdlib.h>
#include <string.h>

/* How deep lists may nest, and how many keys a name may reach through. */
#ifndef WS_TDEPTH
#define WS_TDEPTH 2
#define WS_TKEYS 16
#endif

typedef struct ws_tc ws_tc;
struct ws_tc {
	sh *s;
	const char *map, *csrf;
	str *why;
	int depth;
};

/* Whether a tag's name is made of what a name may hold: letters, digits, _ - and dots. */
int ws_tname(const char *p, size_t n)
{
	size_t i;

	if (!n)
		return 0;
	for (i = 0; i < n; i++)
		if (!((p[i] >= 'a' && p[i] <= 'z') || (p[i] >= 'A' && p[i] <= 'Z') ||
		      (p[i] >= '0' && p[i] <= '9') || p[i] == '_' || p[i] == '-' ||
		      p[i] == '.'))
			return 0;
	return 1;
}

/* A name split at its dots after the keys of the context: how many keys in all, or -1 past the bound. The pieces are written into buf, which they point into. */
int ws_tkeys(const char *nm, size_t n, char **ctx, int nc, char **ks, char *buf)
{
	int k = 0;
	size_t i;
	char *b = buf;

	if (nc >= WS_TKEYS)
		return -1;
	for (k = 0; k < nc; k++)
		ks[k] = ctx[k];
	if (n == 1 && nm[0] == '.')
		return k;
	memcpy(b, nm, n);
	b[n] = 0;
	ks[k++] = b;
	for (i = 0; i < n; i++)
		if (b[i] == '.') {
			b[i] = 0;
			if (k >= WS_TKEYS)
				return -1;
			ks[k++] = b + i + 1;
		}
	return k;
}

/* The value a name has, looked for in the context first and then at the top: the value, or 0. An entry in the context that holds a list is found there, though it has no value of its own (Gitea #688). */
const char *ws_tval(ws_tc *c, const char *nm, size_t n, char **ctx, int nc,
		    char **ks, int *nk, char *buf)
{
	const char *v;
	vec kids = { 0, 0, 0 };
	int has;

	*nk = ws_tkeys(nm, n, ctx, nc, ks, buf);
	if (*nk < 0)
		return 0;
	v = *nk ? hibr_getp(c->s, c->map, ks, *nk) : hibr_get(c->s, c->map);
	if (v || !nc || (n == 1 && nm[0] == '.'))
		return v;
	hibr_list(c->s, c->map, ks, *nk, &kids, 1);
	has = kids.n > 0;
	v_free(&kids);
	if (has)
		return 0;
	*nk = ws_tkeys(nm, n, 0, 0, ks, buf);
	if (*nk < 0)
		return 0;
	return hibr_getp(c->s, c->map, ks, *nk);
}

/* Whether the name between p and e, blanks either side dropped, is the n bytes at nm. */
int ws_tsame(const char *p, const char *e, const char *nm, size_t n)
{
	while (p < e && *p == ' ')
		p++;
	while (e > p && e[-1] == ' ')
		e--;
	return (size_t)(e - p) == n && !strncmp(p, nm, n);
}

/* Where a section's closing tag starts, its own nesting counted, or 0 when it never closes. */
const char *ws_tclose(const char *p, const char *end, const char *nm, size_t n,
		      const char **after)
{
	int lvl = 0;
	const char *q, *e;

	for (q = p; q + 4 < end; q++) {
		if (q[0] != '{' || q[1] != '{')
			continue;
		e = strstr(q + 2, "}}");
		if (!e || e >= end)
			return 0;
		if ((q[2] == '#' || q[2] == '^') && ws_tsame(q + 3, e, nm, n))
			lvl++;
		else if (q[2] == '/' && ws_tsame(q + 3, e, nm, n)) {
			if (!lvl) {
				*after = e + 2;
				return q;
			}
			lvl--;
		}
		q = e + 1;
	}
	return 0;
}

/* Render n bytes of template at p into o, names under the context keys: 0, or -1 with why. */
int ws_trend(ws_tc *c, const char *p, size_t n, char **ctx, int nc, str *o)
{
	const char *end = p + n, *q, *e, *v, *nm, *in, *after;
	char **ks = xm((WS_TKEYS + 1) * sizeof *ks);
	char **sub = xm((WS_TKEYS + 1) * sizeof *sub);
	char *buf;
	size_t nl, i;
	int raw, nk, r = 0, kind;
	vec keys = { 0, 0, 0 };

	while (p < end) {
		q = strstr(p, "{{");
		if (!q || q >= end) {
			s_add(o, p, (size_t)(end - p));
			break;
		}
		s_add(o, p, (size_t)(q - p));
		raw = q[2] == '{';
		e = strstr(q + 2 + raw, raw ? "}}}" : "}}");
		if (!e || e >= end) {
			s_cat(c->why, "a tag that never closes");
			r = -1;
			break;
		}
		nm = q + 2 + raw;
		nl = (size_t)(e - nm);
		p = e + 2 + raw;
		kind = raw ? 0 : *nm;
		if (kind == '!')
			continue;
		if (kind == '#' || kind == '^' || kind == '/') {
			nm++;
			nl--;
		} else
			kind = 0;
		while (nl && nm[0] == ' ') {
			nm++;
			nl--;
		}
		while (nl && nm[nl - 1] == ' ')
			nl--;
		if (!ws_tname(nm, nl)) {
			s_fmt(c->why, "not a name in a tag: %.*s", (int)nl, nm);
			r = -1;
			break;
		}
		if (kind == '/') {
			s_fmt(c->why, "{{/%.*s}} closes nothing", (int)nl, nm);
			r = -1;
			break;
		}
		buf = xm(nl + 1);
		if (!kind) {
			if (nl == 4 && !strncmp(nm, "csrf", 4) && c->csrf)
				v = c->csrf;
			else
				v = ws_tval(c, nm, nl, ctx, nc, ks, &nk, buf);
			if (!v)
				lg(HIBR_LDBG, "webserve: no value for {{%.*s}}", (int)nl, nm);
			else if (raw)
				s_cat(o, v);
			else
				ws_esc(o, v);
			free(buf);
			continue;
		}
		in = p;
		e = ws_tclose(p, end, nm, nl, &after);
		if (!e) {
			s_fmt(c->why, "{{%c%.*s}} is never closed", kind, (int)nl, nm);
			free(buf);
			r = -1;
			break;
		}
		p = after;
		v = ws_tval(c, nm, nl, ctx, nc, ks, &nk, buf);
		if (nk < 0) {
			s_cat(c->why, "a name with too many dots");
			free(buf);
			r = -1;
			break;
		}
		keys.n = 0;
		hibr_list(c->s, c->map, ks, nk, &keys, 1);
		if (kind == '^') {
			if (!keys.n && (!v || !*v))
				r = ws_trend(c, in, (size_t)(e - in), ctx, nc, o);
		} else if (keys.n) {
			if (c->depth >= WS_TDEPTH) {
				s_cat(c->why, "lists nested deeper than two");
				r = -1;
			}
			if (!r && nk >= WS_TKEYS) {
				s_cat(c->why, "a name with too many dots");
				r = -1;
			}
			for (i = 0; !r && i < keys.n; i++) {
				memcpy(sub, ks, (size_t)nk * sizeof *sub);
				sub[nk] = (char *)keys.p[i];
				c->depth++;
				r = ws_trend(c, in, (size_t)(e - in), sub, nk + 1, o);
				c->depth--;
			}
		} else if (v && *v)
			r = ws_trend(c, in, (size_t)(e - in), ctx, nc, o);
		free(buf);
		if (r)
			break;
	}
	v_free(&keys);
	free(ks);
	free(sub);
	return r;
}

/* Render a template from the map named map into o: 0, or -1 with why. */
int ws_render(sh *s, const char *tp, size_t n, const char *map,
	      const char *csrf, str *o, str *why)
{
	ws_tc c;

	c.s = s;
	c.map = map;
	c.csrf = csrf;
	c.why = why;
	c.depth = 0;
	if (!o->p)
		s_cat(o, "");
	return ws_trend(&c, tp, n, 0, 0, o);
}
