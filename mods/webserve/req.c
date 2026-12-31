#include "ws.h"
#include <ctype.h>
#include <errno.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <time.h>
#include <unistd.h>

/* Milliseconds on the monotonic clock. */
long ws_ms(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return (long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

/* Read what fd has into b, waiting at most until q->end: 1 for bytes, 0 at the end, -1 for the deadline or an error. */
int ws_more(ws_req *q, str *b, int fd)
{
	struct pollfd p;
	long left;
	ssize_t n;

	for (;;) {
		left = q->end - ws_ms();
		if (left <= 0)
			return -1;
		p.fd = fd;
		p.events = POLLIN;
		p.revents = 0;
		if (poll(&p, 1, (int)left) < 0) {
			if (errno == EINTR)
				continue;
			return -1;
		}
		if (!p.revents)
			continue;
		s_grow(b, 4096);
		n = read(fd, b->p + b->n, 4096);
		if (n < 0) {
			if (errno == EINTR || errno == EAGAIN)
				continue;
			return -1;
		}
		if (n == 0)
			return 0;
		b->n += (size_t)n;
		b->p[b->n] = 0;
		return 1;
	}
}

/* The end of the head in raw, past its blank line, or 0 while it has not come. */
size_t ws_headend(const str *r)
{
	size_t i;

	for (i = 0; i + 1 < r->n; i++) {
		if (r->p[i] != '\n')
			continue;
		if (r->p[i + 1] == '\n')
			return i + 2;
		if (r->p[i + 1] == '\r' && i + 2 < r->n && r->p[i + 2] == '\n')
			return i + 3;
	}
	return 0;
}

/* Whether a method is a token of upper-case letters, as every method a browser sends is. */
int ws_methok(const char *m)
{
	if (!*m || strlen(m) > 16)
		return 0;
	for (; *m; m++)
		if (*m < 'A' || *m > 'Z')
			return 0;
	return 1;
}

/* Read one request from fd and take it apart: 0, or the status to refuse it with. */
int ws_read(ws_req *q, int fd)
{
	size_t he = 0, ln;
	char *p, *e, *nl, *c, *v, *sp;
	const char *cl, *te;
	long blen;
	int r, nh = 0;

	memset(q, 0, sizeof *q);
	s_init(&q->raw);
	q->end = ws_ms() + ws_lim[3] * 1000;
	while (!(he = ws_headend(&q->raw))) {
		if (q->raw.n > (size_t)ws_lim[0])
			return 431;
		r = ws_more(q, &q->raw, fd);
		if (r < 0)
			return 408;
		if (r == 0)
			return q->raw.n ? 400 : -1;
	}
	if (he > (size_t)ws_lim[0])
		return 431;
	p = q->raw.p;
	nl = memchr(p, '\n', he);
	ln = (size_t)(nl - p);
	if (ln && p[ln - 1] == '\r')
		p[ln - 1] = 0;
	*nl = 0;
	sp = strchr(p, ' ');
	if (!sp)
		return 400;
	*sp = 0;
	q->meth = p;
	q->target = sp + 1;
	sp = strchr(q->target, ' ');
	if (!sp || strncmp(sp + 1, "HTTP/1.", 7))
		return 400;
	q->minor = sp[8] && sp[8] != '0';
	*sp = 0;
	if (!ws_methok(q->meth) || q->target[0] != '/')
		return 400;
	for (c = nl + 1; c < q->raw.p + he; c = e + 1) {
		e = memchr(c, '\n', (size_t)(q->raw.p + he - c));
		if (!e)
			break;
		*e = 0;
		if (e > c && e[-1] == '\r')
			e[-1] = 0;
		if (!*c)
			break;
		if (*c == ' ' || *c == '\t')
			return 400;
		v = strchr(c, ':');
		if (!v || v == c)
			return 400;
		*v++ = 0;
		for (sp = c; *sp; sp++) {
			if (*sp <= ' ' || *sp >= 127)
				return 400;
			*sp = (char)tolower((unsigned char)*sp);
		}
		while (*v == ' ' || *v == '\t')
			v++;
		sp = v + strlen(v);
		while (sp > v && (sp[-1] == ' ' || sp[-1] == '\t'))
			*--sp = 0;
		if (++nh > ws_lim[1])
			return 431;
		v_add(&q->hn, c);
		v_add(&q->hv, v);
	}
	q->path = q->target;
	q->target = xs(q->target);
	sp = strchr(q->path, '?');
	if (sp) {
		*sp = 0;
		q->query = sp + 1;
	} else
		q->query = "";
	/* What came with the head starts the body, in a buffer of its own:
	   growing raw would move every field above out from under it. */
	s_init(&q->bd);
	s_add(&q->bd, q->raw.p + he, q->raw.n - he);
	/* Two lengths, or two encodings, are two ideas of where this request
	   ends (RFC 9112 6.3); a proxy before us may have the other one. */
	if (ws_hdrn(q, "content-length") > 1 || ws_hdrn(q, "transfer-encoding") > 1)
		return 400;
	te = ws_hdr(q, "transfer-encoding");
	if (te) {
		if (strcasecmp(te, "chunked"))
			return 501;
		if (ws_hdr(q, "content-length"))
			return 400;
		r = ws_chunked(q, fd);
		if (r)
			return r;
		q->body = q->bd.p ? q->bd.p : "";
		q->blen = q->bd.n;
		return 0;
	}
	cl = ws_hdr(q, "content-length");
	blen = 0;
	if (cl) {
		for (sp = (char *)cl; *sp; sp++)
			if (*sp < '0' || *sp > '9')
				return 400;
		if (!*cl || strlen(cl) > 12)
			return 413;
		blen = atol(cl);
	}
	if (blen > ws_lim[2])
		return 413;
	while (q->bd.n < (size_t)blen) {
		r = ws_more(q, &q->bd, fd);
		if (r < 0)
			return 408;
		if (r == 0)
			return 400;
	}
	q->left = q->bd.n - (size_t)blen;
	if (q->bd.p) {
		q->bd.n = (size_t)blen;
		q->bd.p[q->bd.n] = 0;
	}
	q->body = q->bd.p ? q->bd.p : "";
	q->blen = (size_t)blen;
	return 0;
}

/* A line of in from *pos, read until it is whole: its end (at the CR or LF), or -1 with the status in *st. */
long ws_cline(ws_req *q, str *in, size_t *pos, int fd, int *st)
{
	char *nl;
	int r;

	for (;;) {
		nl = in->n > *pos ? memchr(in->p + *pos, '\n', in->n - *pos) : 0;
		if (nl)
			break;
		if (in->n - *pos > 4096) {
			*st = 400;
			return -1;
		}
		r = ws_more(q, in, fd);
		if (r <= 0) {
			*st = r < 0 ? 408 : 400;
			return -1;
		}
	}
	return (long)(nl - in->p);
}

/* A chunked body (RFC 9112 7.1), decoded into q->bd and held to the body limit: 0, or the status to refuse it with. */
int ws_chunked(ws_req *q, int fd)
{
	str in, out;
	size_t pos = 0, sz;
	long e;
	char *p;
	int st = 0, r, dig;

	in = q->bd;
	s_init(&q->bd);
	s_init(&out);
	for (;;) {
		e = ws_cline(q, &in, &pos, fd, &st);
		if (e < 0)
			break;
		sz = 0;
		dig = 0;
		for (p = in.p + pos; p < in.p + e && isxdigit((unsigned char)*p); p++, dig++) {
			if (sz > (size_t)ws_lim[2]) {
				st = 413;
				break;
			}
			sz = sz * 16 + (size_t)(isdigit((unsigned char)*p) ? *p - '0' : (tolower((unsigned char)*p) - 'a' + 10));
		}
		if (st)
			break;
		if (!dig || (p < in.p + e && *p != ';' && *p != '\r' && *p != ' ' && *p != '\t')) {
			st = 400;
			break;
		}
		pos = (size_t)e + 1;
		if (!sz) {
			/* Trailers, read and dropped, to the blank line. */
			for (;;) {
				e = ws_cline(q, &in, &pos, fd, &st);
				if (e < 0)
					break;
				if ((size_t)e == pos || ((size_t)e == pos + 1 && in.p[pos] == '\r')) {
					pos = (size_t)e + 1;
					break;
				}
				pos = (size_t)e + 1;
			}
			break;
		}
		if (out.n + sz > (size_t)ws_lim[2]) {
			st = 413;
			break;
		}
		while (in.n < pos + sz + 2) {
			r = ws_more(q, &in, fd);
			if (r <= 0) {
				st = r < 0 ? 408 : 400;
				break;
			}
		}
		if (st)
			break;
		s_add(&out, in.p + pos, sz);
		pos += sz;
		if (in.p[pos] == '\r')
			pos++;
		if (in.p[pos] != '\n') {
			st = 400;
			break;
		}
		pos++;
	}
	q->left = in.n > pos ? in.n - pos : 0;
	s_free(&in);
	q->bd = out;
	return st;
}

/* Free what a request holds; all but its target are in its raw text. */
void ws_reqfree(ws_req *q)
{
	if (q->path && q->target != q->path)
		free(q->target);
	s_free(&q->raw);
	s_free(&q->bd);
	v_free(&q->hn);
	v_free(&q->hv);
}

/* How many times a header came. */
int ws_hdrn(ws_req *q, const char *name)
{
	size_t i;
	int n = 0;

	for (i = 0; i < q->hn.n; i++)
		n += !strcmp(q->hn.p[i], name);
	return n;
}

/* The value of a header by its lower-case name, the first if it came twice, or 0. */
const char *ws_hdr(ws_req *q, const char *name)
{
	size_t i;

	for (i = 0; i < q->hn.n; i++)
		if (!strcmp((char *)q->hn.p[i], name))
			return (char *)q->hv.p[i];
	return 0;
}

/* The value of one hex digit, or -1. */
int ws_hexv(int c)
{
	if (c >= '0' && c <= '9')
		return c - '0';
	if (c >= 'a' && c <= 'f')
		return c - 'a' + 10;
	if (c >= 'A' && c <= 'F')
		return c - 'A' + 10;
	return -1;
}

/* Percent-decode n bytes at p into o; plus is a space where the form encoding says so. A NUL decoded is dropped. */
void ws_pctdec(const char *p, size_t n, int plus, str *o)
{
	size_t i;
	int a, b, c;

	for (i = 0; i < n; i++) {
		c = (unsigned char)p[i];
		if (c == '%' && i + 2 < n && (a = ws_hexv(p[i + 1])) >= 0 &&
		    (b = ws_hexv(p[i + 2])) >= 0) {
			c = a * 16 + b;
			i += 2;
		} else if (c == '+' && plus)
			c = ' ';
		if (c)
			s_ch(o, c);
	}
	if (!o->p)
		s_cat(o, "");
}

/* A cookie the request carries, by name, into o: 1 if it was there. */
int ws_cookie(ws_req *q, const char *name, str *o)
{
	size_t i, nl = strlen(name);
	const char *p, *e;

	for (i = 0; i < q->hn.n; i++) {
		if (strcmp((char *)q->hn.p[i], "cookie"))
			continue;
		for (p = (char *)q->hv.p[i]; *p; p = *e ? e + 1 : e) {
			while (*p == ' ')
				p++;
			e = strchr(p, ';');
			if (!e)
				e = p + strlen(p);
			if ((size_t)(e - p) > nl && !strncmp(p, name, nl) &&
			    p[nl] == '=') {
				s_add(o, p + nl + 1, (size_t)(e - p - nl - 1));
				if (!o->p)
					s_cat(o, "");
				return 1;
			}
		}
	}
	return 0;
}

/* Fields of a query or a urlencoded form into WS[key][name], each name and value decoded. */
void ws_fields(sh *s, const char *p, size_t n, const char *key)
{
	const char *e, *eq, *end = p + n;
	str k, v;
	char *ks[2];

	while (p < end) {
		e = memchr(p, '&', (size_t)(end - p));
		if (!e)
			e = end;
		eq = memchr(p, '=', (size_t)(e - p));
		if (e > p) {
			s_init(&k);
			s_init(&v);
			ws_pctdec(p, (size_t)((eq ? eq : e) - p), 1, &k);
			if (eq)
				ws_pctdec(eq + 1, (size_t)(e - eq - 1), 1, &v);
			else
				s_cat(&v, "");
			if (k.n) {
				ks[0] = (char *)key;
				ks[1] = k.p;
				hibr_setp(s, "WS", ks, 2, v.p);
			}
			s_free(&k);
			s_free(&v);
		}
		p = e + 1;
	}
}
