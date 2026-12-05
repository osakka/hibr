#include "ws.h"
#include <stdlib.h>
#include <string.h>

vec ws_routes;

/* Split a path at its slashes into seg, each piece its own copy; the empty pieces of a doubled or trailing slash are dropped. */
void ws_split(const char *p, vec *seg)
{
	const char *e;

	while (*p) {
		while (*p == '/')
			p++;
		if (!*p)
			break;
		e = strchr(p, '/');
		if (!e)
			e = p + strlen(p);
		{
			char *c = xm((size_t)(e - p) + 1);

			memcpy(c, p, (size_t)(e - p));
			c[e - p] = 0;
			v_add(seg, c);
		}
		p = e;
	}
}

/* Free a split path's pieces. */
void ws_segfree(vec *seg)
{
	size_t i;

	for (i = 0; i < seg->n; i++)
		free(seg->p[i]);
	v_free(seg);
}

/* Take a route's method and pattern apart: 1, or 0 for a pattern webserve cannot match. */
int ws_rparse(ws_route *r, const char *meth, const char *pat)
{
	size_t i, n;
	char *g;

	if (pat[0] != '/')
		return 0;
	r->meth = xs(meth);
	r->pat = xs(pat);
	ws_split(pat, &r->seg);
	for (i = 0; i < r->seg.n; i++) {
		g = r->seg.p[i];
		n = strlen(g);
		if ((g[0] == '{') != (n > 1 && g[n - 1] == '}'))
			return 0;
		if (g[0] == '{' && n < 3)
			return 0;
	}
	return 1;
}

/* Whether a split path matches a route's segments, the parameters' names and values added to pn and pv when it does. */
int ws_segmatch(ws_route *r, vec *seg, vec *pn, vec *pv)
{
	size_t i, n;
	char *g;

	if (r->seg.n != seg->n)
		return 0;
	for (i = 0; i < seg->n; i++) {
		g = r->seg.p[i];
		if (g[0] != '{' && strcmp(g, (char *)seg->p[i]))
			return 0;
	}
	for (i = 0; i < seg->n; i++) {
		g = r->seg.p[i];
		if (g[0] != '{')
			continue;
		n = strlen(g);
		{
			char *k = xm(n - 1);

			memcpy(k, g + 1, n - 2);
			k[n - 2] = 0;
			v_add(pn, k);
			v_add(pv, xs((char *)seg->p[i]));
		}
	}
	return 1;
}

/* The route for a method and a decoded path, with its parameters, or 0; other says the path matched under some other method. */
ws_route *ws_match(const char *meth, const char *path, vec *pn, vec *pv,
		   int *other)
{
	vec seg = { 0, 0, 0 }, xn = { 0, 0, 0 }, xv = { 0, 0, 0 };
	ws_route *r, *hit = 0;
	size_t i;

	*other = 0;
	ws_split(path, &seg);
	for (i = 0; i < ws_routes.n && !hit; i++) {
		r = ws_routes.p[i];
		if (!ws_segmatch(r, &seg, &xn, &xv))
			continue;
		if (!strcmp(r->meth, meth) ||
		    (!strcmp(meth, "HEAD") && !strcmp(r->meth, "GET"))) {
			hit = r;
			*pn = xn;
			*pv = xv;
			xn.p = xv.p = 0;
			xn.n = xv.n = xn.cap = xv.cap = 0;
		} else {
			*other = 1;
			ws_segfree(&xn);
			ws_segfree(&xv);
		}
	}
	ws_segfree(&xn);
	ws_segfree(&xv);
	ws_segfree(&seg);
	return hit;
}
